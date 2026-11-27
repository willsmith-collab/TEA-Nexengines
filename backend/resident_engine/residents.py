from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fastapi.responses import JSONResponse

from .access import can_ssn_dob, require_ssn_dob, resident_scope, history_entry
from .common import C, GOV_ID_KEYS, GOV_ID_STATUSES, PHASES, RESIDENT_STATUSES, actor, assert_bed_free, \
    decrypt, encrypt, get_or_404, hide_dob, is_masked, new_id, now, public_resident

SSN_AUDIT = "sys_console_audit"


class Housing(BaseModel):
    property_id: Optional[str] = None
    room_id: Optional[str] = None
    bed_id: Optional[str] = None


class CaseManager(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None


class ResidentIn(BaseModel):
    first_name: str
    last_name: str
    preferred_name: Optional[str] = None
    status: str = "active"
    current_phase: str = "I"
    intake_date: Optional[str] = None
    case_manager: Optional[CaseManager] = None
    housing: Optional[Housing] = None
    government_ids: Optional[dict] = None


class ResidentPatch(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    preferred_name: Optional[str] = None
    status: Optional[str] = None
    intake_date: Optional[str] = None
    case_manager: Optional[CaseManager] = None
    housing: Optional[Housing] = None
    government_ids: Optional[dict] = None


def clean_gov_ids(raw: Optional[dict], existing: Optional[dict] = None) -> dict:
    gov = dict(existing or {k: "missing" for k in GOV_ID_KEYS})
    for k, v in (raw or {}).items():
        if k == "ssn":
            digits = "".join(ch for ch in str(v or "") if ch.isdigit())
            if digits and len(digits) != 9:
                raise HTTPException(status_code=422, detail="SSN must be 9 digits")
            if digits:
                gov["ssn"] = encrypt(digits)
        elif k in GOV_ID_KEYS:
            if v not in GOV_ID_STATUSES:
                raise HTTPException(status_code=422, detail=f"Invalid status for {k}")
            gov[k] = v
    return gov


def validate(status: Optional[str] = None, phase: Optional[str] = None) -> None:
    if status is not None and status not in RESIDENT_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status")
    if phase is not None and phase not in PHASES:
        raise HTTPException(status_code=422, detail="Invalid phase")


async def create_resident(db, body: ResidentIn, user: dict) -> dict:
    validate(body.status, body.current_phase)
    if not body.first_name.strip() or not body.last_name.strip():
        raise HTTPException(status_code=422, detail="First and last name are required")
    housing = body.housing.model_dump() if body.housing else None
    await assert_bed_free(db, housing)
    ts = now()
    doc = {
        "id": new_id(), "first_name": body.first_name.strip(), "last_name": body.last_name.strip(),
        "preferred_name": body.preferred_name, "status": body.status, "current_phase": body.current_phase,
        "intake_date": body.intake_date, "case_manager": body.case_manager.model_dump() if body.case_manager else None,
        "housing": housing, "government_ids": clean_gov_ids(body.government_ids),
        "created_at": ts, "updated_at": ts, "created_by": actor(user), "intake_status": "not_started",
        "case_manager_id": user.get("id") if user.get("role") != "super_admin"
        and "case_manager" in (user.get("staff_permissions") or []) else None,
        "history": [history_entry(user, "status", None, body.status, "Resident created")],
    }
    await db[C["residents"]].insert_one(dict(doc))
    await db[C["phase_history"]].insert_one({
        "id": new_id(), "resident_id": doc["id"], "from_phase": None, "to_phase": doc["current_phase"],
        "reason": "Resident created", "changed_by": actor(user), "changed_at": ts, "created_at": ts})
    from doc_engine.packs import ensure  # noqa: PLC0415
    await ensure(db, "resident", doc["id"])
    return doc


PII_KINDS = ("resident_ssn", "resident_dob", "resident_id_photo")


async def pii_log(db, user: dict, doc: dict, kind: str, action: str) -> None:
    """One audit row per full SSN / date of birth / ID photo view: who, which resident, when."""
    name = " ".join(x for x in (doc.get("first_name"), doc.get("last_name")) if x)
    await db[SSN_AUDIT].insert_one({"id": new_id(), "at": now(), "actor": {"id": user.get("id"), "email": user.get("email"), "name": user.get("name")},
                                    "target_kind": kind, "target_id": doc["id"], "target_label": name, "action": action, "changes": {}})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/residents", tags=["resident-engine"])

    class VocationEdit(BaseModel):
        employer: Optional[str] = None
        trade_track: Optional[str] = None
        certifications: Optional[list[str]] = None
        verified_career_placement: Optional[bool] = None
        readiness_status: Optional[str] = None
        readiness_notes: Optional[str] = None

    @r.patch("/{rid}/vocation")
    async def edit_vocation(rid: str, body: VocationEdit, user=Depends(get_user)):
        from .access import resident_for  # noqa: PLC0415
        res = await resident_for(db, user, rid)
        v = dict(res.get("vocation") or {})
        who = actor(user)
        b = body.model_dump(exclude_none=True)
        upd = {k: (b[k].strip() if isinstance(b[k], str) else [c.strip() for c in b[k] if c.strip()] if isinstance(b[k], list) else b[k])
               for k in ("employer", "trade_track", "certifications", "verified_career_placement") if k in b}
        r0 = v.get("readiness") or {}
        if (b.get("readiness_status", r0.get("status")) or None) != (r0.get("status") or None) or (b.get("readiness_notes", r0.get("notes")) or None) != (r0.get("notes") or None):
            upd["readiness"] = {**r0, "status": b.get("readiness_status", r0.get("status")), "notes": b.get("readiness_notes", r0.get("notes")),
                                "updated_by": who.get("name"), "updated_at": now()}
        blank = lambda x: x in (None, "", [], False)  # noqa: E731
        upd = {k: x for k, x in upd.items() if not (blank(v.get(k)) and blank(x)) and v.get(k) != x}
        changes = {k: {"from": v.get(k), "to": x} for k, x in upd.items() if k != "readiness"} | ({"readiness": {"from": {"status": r0.get("status"), "notes": r0.get("notes")}, "to": {"status": upd["readiness"]["status"], "notes": upd["readiness"]["notes"]}}} if "readiness" in upd else {})
        if "trade_track" in upd and v.get("track_id"):
            from .vocation_track import BY_ID  # noqa: PLC0415
            if BY_ID.get(v["track_id"], ("",))[0] != upd["trade_track"]:
                upd.update(track_id=None, track_phases=[], track_selected_at=None)
        if changes:
            await db.re_residents.update_one({"id": rid}, {"$set": {**{f"vocation.{k}": x for k, x in upd.items()}, "vocation.edited_at": now(), "vocation.edited_by": who},
                                                           "$push": {"vocation.edits": {"at": now(), "by": who, "changes": changes}}})
        return {"ok": True, "vocation": (await db.re_residents.find_one({"id": rid}, {"_id": 0, "vocation": 1})).get("vocation")}

    @r.get("")
    async def list_residents(status: str = Query("all"), q: str = "", include_tests: bool = False, user=Depends(get_user)):
        see = can_ssn_dob(user)
        if include_tests and user.get("role") == "super_admin":
            from test_accounts import include_tests as _inc  # noqa: PLC0415
            _inc(True)  # 'Show test accounts' (super admin only) — this request only
        flt = {} if status == "all" else {"status": {"$ne": "active"}} if status == "inactive" else {"status": status}
        flt.update(resident_scope(user))
        docs = await db[C["residents"]].find(flt, {"_id": 0}).sort("last_name", 1).to_list(2000)
        props = {p["id"]: p for p in await db[C["properties"]].find({}, {"_id": 0}).to_list(500)}
        out = []
        for d in docs:
            if q and q.lower() not in f"{d['first_name']} {d['last_name']} {d.get('preferred_name') or ''}".lower():
                continue
            h = d.get("housing") or {}
            p = props.get(h.get("property_id"))
            room = next((x for x in (p or {}).get("rooms", []) if x["id"] == h.get("room_id")), None)
            bed = next((b for b in (room or {}).get("beds", []) if b["id"] == h.get("bed_id")), None)
            d["housing_label"] = " · ".join(x for x in [(p or {}).get("name"), (room or {}).get("name"),
                                                        (bed or {}).get("name")] if x) or None
            out.append(public_resident(d) if see else hide_dob(public_resident(d)))
        return {"count": len(out), "residents": out}

    @r.get("/{resident_id}")
    async def get_resident(resident_id: str, user=Depends(get_user)):
        doc = public_resident(await get_or_404(db, "residents", resident_id, "Resident"))
        return doc if can_ssn_dob(user) else hide_dob(doc)

    @r.post("/{resident_id}/ssn/reveal")
    async def reveal_ssn(resident_id: str, user=Depends(get_user)):
        """People with the 'Date of birth, SSN & ID photo' checkbox: the full SSN, logged every time (who, which resident, when)."""
        require_ssn_dob(user, "view a full SSN")
        doc = await get_or_404(db, "residents", resident_id, "Resident")
        enc = (doc.get("government_ids") or {}).get("ssn")
        plain = decrypt(enc) if enc else None
        if not plain:
            raise HTTPException(status_code=404, detail="No SSN on file for this resident")
        await pii_log(db, user, doc, "resident_ssn", "viewed_full_ssn")
        d = "".join(ch for ch in plain if ch.isdigit())
        return JSONResponse({"ssn": f"{d[:3]}-{d[3:5]}-{d[5:]}" if len(d) == 9 else plain}, headers={"Cache-Control": "no-store"})

    @r.post("/{resident_id}/dob/reveal")
    async def reveal_dob(resident_id: str, user=Depends(get_user)):
        """Full date of birth, logged every time like the SSN."""
        require_ssn_dob(user, "view a full date of birth")
        doc = await get_or_404(db, "residents", resident_id, "Resident")
        dob = doc.get("dob") or doc.get("date_of_birth")
        if not dob:
            intake = await db[C["intake"]].find_one({"resident_id": resident_id, "schema_version": 2}, {"_id": 0, "sections.personal.date_of_birth": 1}) or {}
            dob = ((intake.get("sections") or {}).get("personal") or {}).get("date_of_birth")
        if not dob:
            raise HTTPException(status_code=404, detail="No date of birth on file for this resident")
        await pii_log(db, user, doc, "resident_dob", "viewed_full_dob")
        return JSONResponse({"dob": dob}, headers={"Cache-Control": "no-store"})

    @r.get("/{resident_id}/ssn/views")
    async def ssn_views(resident_id: str, user=Depends(get_user)):
        """Every full SSN, date of birth and ID photo view for this resident."""
        require_ssn_dob(user, "see who viewed a full SSN or date of birth")
        q = {"target_kind": {"$in": list(PII_KINDS)}, "target_id": resident_id}
        rows = await db[SSN_AUDIT].find(q, {"_id": 0, "at": 1, "actor": 1, "action": 1}).sort("at", -1).to_list(20)
        return {"views": rows, "total": await db[SSN_AUDIT].count_documents(q)}

    @r.post("", status_code=201)
    async def post_resident(body: ResidentIn, user=Depends(get_user)):
        doc = await create_resident(db, body, user)
        if user.get("partner_type") == "resident_leader":
            import roles  # noqa: PLC0415
            tag = {"id": user.get("id"), "name": user.get("name"), "role": "Resident Leader", "resident_id": user.get("resident_leader_id"),
                   **({"login_as_by": user["login_as_by"]} if user.get("login_as_by") else {})}
            await db[C["residents"]].update_one({"id": doc["id"]}, {"$set": {"added_by": tag}})
            doc["added_by"] = tag
            roles._RES_IDS["at"] = 0  # the leader can open the new resident right away
        return public_resident(doc) if can_ssn_dob(user) else hide_dob(public_resident(doc))

    @r.patch("/{resident_id}")
    async def patch_resident(resident_id: str, body: ResidentPatch, user=Depends(get_user)):
        cur = await get_or_404(db, "residents", resident_id, "Resident")
        upd = body.model_dump(exclude_unset=True)
        if "status" in upd and upd["status"] != cur.get("status"):
            raise HTTPException(status_code=422, detail="Change resident status from SA Controls (a reason is required)")
        upd.pop("status", None)
        if "housing" in upd:
            await assert_bed_free(db, upd["housing"], resident_id)
        if "government_ids" in upd:
            upd["government_ids"] = clean_gov_ids(upd["government_ids"], cur.get("government_ids"))
        for k in ("first_name", "last_name"):
            if k in upd and not (upd[k] or "").strip():
                raise HTTPException(status_code=422, detail=f"{k} cannot be empty")
        for k in ("dob", "date_of_birth"):
            if is_masked(upd.get(k)):
                upd.pop(k)  # a year-only date of birth coming back from someone without the checkbox never overwrites the real one
        upd.update(updated_at=now(), updated_by=actor(user))
        await db[C["residents"]].update_one({"id": resident_id}, {"$set": upd})
        doc = public_resident(await get_or_404(db, "residents", resident_id, "Resident"))
        return doc if can_ssn_dob(user) else hide_dob(doc)


    return r
