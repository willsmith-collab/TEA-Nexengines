"""People profiles for everyone who isn't a resident: staff, partners and contract vendors (PMC + super admins only)."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from doc_engine.common import actor, new_id, now, require_pmc
from doc_engine.profiles import get_profile, save_profile
from resident_engine.common import decrypt

KINDS = ("staff", "partner", "contract_vendor")
KINDS_LABEL = {"staff": "Staff", "partner": "Partner", "contract_vendor": "Contract Vendor"}
NOTES, LOG = "people_notes", "people_log"


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ReasonIn(BaseModel):
    reason: str = Field("", max_length=500)


class ProfileIn(BaseModel):
    values: dict


def _rname(r: dict) -> str:
    return f"{r.get('preferred_name') or r.get('first_name', '')} {r.get('last_name', '')}".strip()


def build(db, get_user, owner_email: str) -> APIRouter:
    r = APIRouter(prefix="/people", tags=["people"])

    def pmc(user=Depends(get_user)):
        require_pmc(user, "open staff, partner and vendor profiles")
        return user

    def check_kind(kind: str):
        if kind not in KINDS:
            raise HTTPException(status_code=404, detail="Unknown kind of person")

    def row(kind: str, x: dict) -> dict:
        if kind == "staff":
            return {"kind": kind, "id": x["id"], "name": x.get("name") or x["email"], "email": x.get("email"), "phone": x.get("mobile_phone_number") or "",
                    "subtitle": x.get("title") or ("Super Admin" if x.get("role") == "super_admin" else "Staff"), "role": x.get("role"),
                    "archived": x.get("status") == "disabled", "status": x.get("status") or "active", "permissions": x.get("staff_permissions") or [],
                    "is_owner": (x.get("email") or "").lower() == owner_email, "created_at": x.get("created_at"), "_links": x.get("linked_accounts") or []}
        if kind == "partner":
            return {"kind": kind, "id": x["id"], "name": f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() or x.get("organization") or "Partner",
                    "email": x.get("email"), "phone": x.get("phone") or "", "subtitle": x.get("organization") or (x.get("type") or "").replace("_", " ").title(),
                    "partner_type": x.get("type"), "archived": x.get("status") == "inactive", "status": x.get("status") or "active", "created_at": x.get("created_at"),
                    "_links": x.get("linked_accounts") or []}
        return {"kind": kind, "id": x["id"], "name": x.get("name") or "Contract Vendor", "email": x.get("email"),
                "phone": decrypt(x["mobile_phone_enc"]) if x.get("mobile_phone_enc") else "", "subtitle": x.get("company") or "Contract Vendor",
                "archived": x.get("status") == "inactive", "status": x.get("status") or "active", "created_at": x.get("created_at"), "_links": x.get("linked_accounts") or []}

    async def source(kind: str, flt: dict) -> list:
        if kind == "staff":
            return [row(kind, u) async for u in db.users.find({"role": {"$in": ["staff", "super_admin"]}, **flt}, {"_id": 0, "password_hash": 0, "pin_hash": 0})]
        coll = db.par_partners if kind == "partner" else db.cv_vendors
        return [row(kind, x) async for x in coll.find(flt, {"_id": 0, "password_hash": 0, "pin_hash": 0, "history": 0})]

    async def one(kind: str, pid: str) -> dict:
        check_kind(kind)
        found = await source(kind, {"id": pid})
        if not found:
            raise HTTPException(status_code=404, detail="Person not found")
        return {k: v for k, v in found[0].items() if k != "_links"}

    async def clusters() -> tuple:
        """Active people grouped into one person each (shared email or linked records). PMC partner records fold into their staff card."""
        live = [p for k in KINDS for p in await source(k, {}) if not p["archived"]]
        at = {(p["kind"], p["id"]): i for i, p in enumerate(live)}
        root = list(range(len(live)))

        def find(i):
            while root[i] != i:
                root[i] = root[root[i]]
                i = root[i]
            return i
        by_mail = {}
        for i, p in enumerate(live):
            for ln in p["_links"]:
                if (j := at.get((ln.get("kind"), ln.get("id")))) is not None:
                    root[find(i)] = find(j)
            em = (p.get("email") or "").strip().lower()
            if em and not em.endswith("@partner.desk"):
                if em in by_mail:
                    root[find(i)] = find(by_mail[em])
                by_mail.setdefault(em, i)
        groups = {}
        for i, p in enumerate(live):
            groups.setdefault(find(i), []).append(p)
        return [g for g in groups.values() if len(g) > 1]

    def fold(g: list) -> tuple:
        """(PMC partner rows folded into a staff card, the rest that still clash)."""
        staff = [p for p in g if p["kind"] == "staff"]
        pmc_rows = [p for p in g if p["kind"] == "partner" and p.get("partner_type") == "pmc_lead"] if staff else []
        rest = [p for p in g if p not in pmc_rows]
        return pmc_rows, rest

    @r.get("")
    async def roster(kind: str = "", q: str = "", status: str = "active", _=Depends(pmc)):
        kinds = [kind] if kind in KINDS else list(KINDS)
        rows = [p for k in kinds for p in await source(k, {})]
        hide, extra = set(), {}
        for g in await clusters():
            pmc_rows, rest = fold(g)
            staff_id = next(p["id"] for p in g if p["kind"] == "staff") if pmc_rows else None
            for p in pmc_rows:
                hide.add(("partner", p["id"]))
                extra.setdefault(("staff", staff_id), {}).setdefault("linked", []).append({"kind": "partner", "id": p["id"], "name": p["name"], "label": "PMC partner record"})
            if len(rest) > 1:
                for p in rest:
                    extra.setdefault((p["kind"], p["id"]), {})["also_in"] = [{"kind": o["kind"], "id": o["id"], "name": o["name"], "subtitle": o["subtitle"]} for o in rest if o is not p]
        rows = [{**{k: v for k, v in p.items() if k != "_links"}, **extra.get((p["kind"], p["id"]), {})} for p in rows if (p["kind"], p["id"]) not in hide]
        if status in ("active", "archived"):
            rows = [p for p in rows if p["archived"] == (status == "archived")]
        if q.strip():
            s = q.strip().lower()
            rows = [p for p in rows if s in f"{p['name']} {p.get('email') or ''} {p['subtitle']}".lower()]
        counts = {}
        async for x in db.doc_requests.aggregate([{"$match": {"person_type": {"$in": kinds}, "status": {"$in": ["pending", "signed"]}}},
                                                  {"$group": {"_id": {"t": "$person_type", "p": "$person_id", "s": "$status"}, "n": {"$sum": 1}}}]):
            counts.setdefault((x["_id"]["t"], x["_id"]["p"]), {})[x["_id"]["s"]] = x["n"]
        rows = [{**p, "waiting": counts.get((p["kind"], p["id"]), {}).get("pending", 0), "signed": counts.get((p["kind"], p["id"]), {}).get("signed", 0)} for p in rows]
        return {"people": sorted(rows, key=lambda p: p["name"].lower())}

    @r.get("/{kind}/{pid}")
    async def detail(kind: str, pid: str, _=Depends(pmc)):
        p = await one(kind, pid)
        notes = await db[NOTES].count_documents({"kind": kind, "person_id": pid, "deleted_at": None})
        docs = {s: await db.doc_requests.count_documents({"person_type": kind, "person_id": pid, "status": s}) for s in ("pending", "signed")}
        log = await db[LOG].find({"kind": kind, "person_id": pid}, {"_id": 0}).sort("at", -1).to_list(50)
        return {"person": p, "profile": await get_profile(db, kind, pid), "counts": {"notes": notes, "waiting": docs["pending"], "signed": docs["signed"],
                "residents": len(await linked(kind, pid))}, "log": log}

    @r.put("/{kind}/{pid}/profile")
    async def edit_profile(kind: str, pid: str, body: ProfileIn, user=Depends(pmc)):
        await one(kind, pid)
        return await save_profile(db, kind, pid, body.values, actor(user))

    @r.get("/{kind}/{pid}/documents")
    async def documents(kind: str, pid: str, _=Depends(pmc)):
        if kind == "resident":
            if not await db.re_residents.find_one({"id": pid}, {"_id": 1}):
                raise HTTPException(status_code=404, detail="Resident not found")
        else:
            await one(kind, pid)
        rows = await db.doc_requests.find({"person_type": kind, "person_id": pid}, {"_id": 0, "reminders": 0, "signed_path": 0}).sort("sent_at", -1).to_list(500)
        lib = [d async for d in db.doc_library.find({"status": "active", "draft": {"$ne": True}, "$or": [{"audience": kind}, {"also_audiences": kind}]},
                                                     {"_id": 0, "id": 1, "title": 1, "kind": 1})]
        return {"documents": rows, "library": sorted(lib, key=lambda d: d["title"].lower())}

    @r.get("/{kind}/{pid}/notes")
    async def notes(kind: str, pid: str, _=Depends(pmc)):
        await one(kind, pid)
        return {"notes": await db[NOTES].find({"kind": kind, "person_id": pid, "deleted_at": None}, {"_id": 0}).sort("at", -1).to_list(500)}

    @r.post("/{kind}/{pid}/notes", status_code=201)
    async def add_note(kind: str, pid: str, body: NoteIn, user=Depends(pmc)):
        await one(kind, pid)
        if not body.text.strip():
            raise HTTPException(status_code=422, detail="Write the note first")
        n = {"id": new_id(), "kind": kind, "person_id": pid, "text": body.text.strip(), "by": actor(user), "at": now(), "deleted_at": None}
        await db[NOTES].insert_one(dict(n))
        return n

    @r.delete("/notes/{nid}")
    async def delete_note(nid: str, user=Depends(pmc)):
        n = await db[NOTES].find_one({"id": nid, "deleted_at": None}, {"_id": 0})
        if not n:
            raise HTTPException(status_code=404, detail="Note not found")
        if n["by"].get("id") != user["id"] and user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only the person who wrote it or a Super Admin can delete a note")
        await db[NOTES].update_one({"id": nid}, {"$set": {"deleted_at": now(), "deleted_by": actor(user)}})
        return {"ok": True}

    async def linked(kind: str, pid: str) -> list:
        if kind == "staff":
            u = await db.users.find_one({"id": pid}, {"_id": 0, "email": 1}) or {}
            em = (u.get("email") or "").lower()
            flt = {"$or": [{"case_manager_id": pid}, *([{"case_manager.email": {"$regex": f"^{re.escape(em)}$", "$options": "i"}}] if em else [])]}
            how = "Case manager"
        elif kind == "partner":
            ids = await db.par_assignments.distinct("resident_id", {"partner_id": pid, "status": "active"})
            flt, how = {"id": {"$in": [i for i in ids if i]}}, "Assigned partner"
        else:
            v = await db.cv_vendors.find_one({"id": pid}, {"_id": 0, "resident_ids": 1}) or {}
            flt, how = {"id": {"$in": v.get("resident_ids") or []}}, "Vendor works with"
        return [{"id": x["id"], "name": _rname(x), "status": x.get("status"), "phase": x.get("current_phase"), "link": how}
                async for x in db.re_residents.find(flt, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "current_phase": 1}).sort("last_name", 1)]

    @r.get("/{kind}/{pid}/residents")
    async def residents(kind: str, pid: str, _=Depends(pmc)):
        await one(kind, pid)
        return {"residents": await linked(kind, pid)}

    async def set_archived(kind: str, pid: str, on: bool, reason: str, user: dict) -> dict:
        p = await one(kind, pid)
        if p["archived"] == on:
            raise HTTPException(status_code=409, detail="Already archived" if on else "Already active")
        if on and not reason.strip():
            raise HTTPException(status_code=422, detail="Give a reason for archiving")
        if kind == "staff":
            if on and pid == user["id"]:
                raise HTTPException(status_code=403, detail="You can't archive yourself")
            if p["role"] == "super_admin" or p["is_owner"]:  # owner and super admins are only managed in SA Controls
                raise HTTPException(status_code=403, detail="Super Admins are archived from SA Controls, not here")
            await db.users.update_one({"id": pid}, {"$set": {"status": "disabled" if on else "active"}})
        elif kind == "partner":
            await db.par_partners.update_one({"id": pid}, {"$set": {"status": "inactive" if on else "active"}})
            await db.users.update_many({"partner_id": pid, "role": "partner_user"}, {"$set": {"status": "disabled" if on else "active"}})
        else:
            await db.cv_vendors.update_one({"id": pid}, {"$set": {"status": "inactive" if on else "active", "updated_at": now()}})
            await db.users.update_one({"id": f"cv-{pid}"}, {"$set": {"status": "disabled" if on else "active"}})
            if on:
                await db.cv_sessions.update_many({"vendor_id": pid, "revoked_at": None}, {"$set": {"revoked_at": now()}})
        if on:  # nothing left waiting for someone who's gone
            await db.doc_requests.update_many({"person_type": kind, "person_id": pid, "status": "pending"},
                                              {"$set": {"status": "voided", "voided_at": now(), "void_reason": "Person archived"}})
        if not on:  # back in: required documents go out again right away
            from doc_engine.packs import ensure  # noqa: PLC0415
            await ensure(db, kind, pid)
        await db[LOG].insert_one({"id": new_id(), "kind": kind, "person_id": pid, "action": "archived" if on else "restored", "reason": reason.strip(), "by": actor(user), "at": now()})
        return await one(kind, pid)

    class KeepIn(BaseModel):
        kind: str
        id: str

    @r.post("/keep-one")
    async def keep_one(body: KeepIn, user=Depends(pmc)):
        """Someone shows in two groups: keep this record, archive the others (they stay linked)."""
        from people_moves import retire  # noqa: PLC0415
        g = next((g for g in await clusters() if any(p["kind"] == body.kind and p["id"] == body.id for p in g)), None)
        if not g:
            raise HTTPException(status_code=404, detail="They're only in one group already")
        _, rest = fold(g)
        drop = [p for p in rest if not (p["kind"] == body.kind and p["id"] == body.id)]
        for p in drop:
            if p["kind"] == "staff" and (p["role"] == "super_admin" or p["is_owner"] or p["id"] == user["id"]):
                raise HTTPException(status_code=403, detail=f"{p['name']} is a Super Admin or you · keep their Staff record instead")
        keep = await one(body.kind, body.id)
        for p in drop:
            await retire(db, p["kind"], p["id"], f"Kept as {KINDS_LABEL[body.kind]} only", actor(user))
        return {"kept": keep, "archived": [{"kind": p["kind"], "id": p["id"], "name": p["name"]} for p in drop]}

    @r.post("/{kind}/{pid}/archive")
    async def archive(kind: str, pid: str, body: ReasonIn, user=Depends(pmc)):
        return await set_archived(kind, pid, True, body.reason, user)

    @r.post("/{kind}/{pid}/restore")
    async def restore(kind: str, pid: str, body: Optional[ReasonIn] = None, user=Depends(pmc)):
        return await set_archived(kind, pid, False, (body.reason if body else ""), user)

    return r
