"""par_questionnaires — the Resident Intake & Referral Questionnaire a referring partner fills on the TEA desk.
draft → submitted (creates the par_referral). Editable until staff start reviewing. Applicant signs consent from a texted link;
the 3 PMC leads approve/reject (section 8). On convert, answers flow into the new resident's intake (PHI encrypted)."""
import hashlib
import json
import secrets
from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from finance_engine.common import actor, now
from resident_engine.access import can_phi
from resident_engine.common import decrypt, encrypt, new_id
from resident_engine.triage import is_pmc

from .common import C, has_perm
from .questionnaire_schema import CONSENT, FIELDS, PMC, SECTIONS, is_phi, label, missing

COL = "par_questionnaires"
_sha = lambda t: hashlib.sha256(t.encode()).hexdigest()  # noqa: E731


class SaveIn(BaseModel):
    answers: Dict[str, Dict[str, Any]]


class NewIn(BaseModel):
    partner_id: Optional[str] = None


class SubmitIn(BaseModel):
    referrer_typed_name: str
    agree: bool


class PmcIn(BaseModel):
    decision: str
    typed_name: str
    notes: str = ""


class NotesIn(BaseModel):
    notes: str


class ConsentIn(BaseModel):
    typed_name: str
    agree: bool


def _enc(sec, key, v):
    return encrypt(json.dumps(v)) if is_phi(sec, key) and v not in (None, "", []) else v


def _dec(v):
    if isinstance(v, str) and v.startswith("phi:"):
        raw = decrypt(v)
        return json.loads(raw) if raw is not None else None
    return v


def _check(f: dict, v) -> None:
    if v in (None, "", []):
        return
    opts = {o[0] for o in f["options"] or []}
    ok = (all(x in opts for x in v) if isinstance(v, list) else False) if f["type"] == "multi" else v in opts if opts else isinstance(v, (str, int, float))
    if ok and f["type"] == "date":
        try:
            date.fromisoformat(v)
        except (TypeError, ValueError):
            ok = False
    if not ok:
        raise HTTPException(status_code=422, detail=f"{f['label']}: that answer isn't valid")


def plain(q: dict) -> dict:
    return {s: {k: _dec(v) for k, v in (vals or {}).items()} for s, vals in (q.get("answers") or {}).items()}


def build(db, get_user, send_sms) -> APIRouter:
    r = APIRouter(tags=["partner-questionnaire"])

    def partner_of(user):
        return user.get("partner_id") if user.get("role") == "partner_user" else None

    async def load(qid: str, user: dict) -> dict:
        q = await db[COL].find_one({"id": qid}, {"_id": 0})
        pid = partner_of(user)
        if not q or (user.get("role") == "partner_user" and q.get("partner_id") != pid):
            raise HTTPException(status_code=404, detail="Questionnaire not found")
        return q

    async def ref_status(q: dict) -> Optional[str]:
        if not q.get("referral_id"):
            return None
        ref = await db[C["referrals"]].find_one({"id": q["referral_id"]}, {"_id": 0, "status": 1})
        return ref and ref["status"]

    async def view(q: dict, user: dict) -> dict:
        rs = await ref_status(q)
        own = user.get("role") == "partner_user"
        phi = own or can_phi(user)
        ans = plain(q)
        if not phi:
            ans = {s: {k: ("•••" if v not in (None, "", []) and is_phi(s, k) else v) for k, v in vals.items()} for s, vals in ans.items()}
        sign = q.get("applicant_sign") or {}
        pmc = q.get("pmc") or {}
        out = {**{k: v for k, v in q.items() if k not in ("answers", "applicant_sign", "pmc", "welcome_link")}, "answers": ans, "phi_hidden": not phi,
               "welcome_link_sent_at": (q.get("welcome_link") or {}).get("sent_at"),
               "referral_status": rs, "editable": q["status"] == "draft" or rs == "submitted",
               "applicant_sign": {k: v for k, v in sign.items() if k in ("status", "sent_at", "signed_at", "signed_at_local", "typed_name", "sms_status")},
               "consent_text": [t.format(name=f"{ans.get('referral', {}).get('applicant_first_name', '')} {ans.get('referral', {}).get('applicant_last_name', '')}".strip() or "________") for t in CONSENT]}
        if not own:
            out["pmc"] = [{"email": e, "name": n, "track": t, **pmc.get(f"p{i}", {})} for i, (e, n, t) in enumerate(PMC)]
            out["can_pmc"] = is_pmc(user)
        return out

    def summary(q: dict) -> dict:
        ref = plain(q).get("referral", {})
        return {"id": q["id"], "status": q["status"], "partner_id": q.get("partner_id"), "partner_name": q.get("partner_name"), "referral_id": q.get("referral_id"),
                "applicant": f"{ref.get('applicant_first_name', '')} {ref.get('applicant_last_name', '')}".strip() or "Unnamed applicant",
                "agency": label("referral", "agency", ref.get("agency")) if ref.get("agency") else "", "updated_at": q.get("updated_at"),
                "submitted_at": q.get("submitted_at"), "consent": (q.get("applicant_sign") or {}).get("status", "not_sent"),
                "pmc_done": sum(1 for v in (q.get("pmc") or {}).values() if v.get("decision")), "resident_id": q.get("resident_id"),
                "watched": bool((q.get("welcome_watched") or {}).get("at"))}

    @r.get("/par/questionnaires/schema")
    async def schema(user=Depends(get_user)):
        return {"sections": SECTIONS, "consent": CONSENT, "pmc": [{"email": e, "name": n, "track": t} for e, n, t in PMC]}

    @r.get("/par/questionnaires")
    async def list_(user=Depends(get_user)):
        pid = partner_of(user)
        rows = await db[COL].find({"partner_id": pid} if user.get("role") == "partner_user" else {}, {"_id": 0}).sort("updated_at", -1).to_list(500)
        out = [summary(q) for q in rows]
        refs = {x["id"]: x["status"] async for x in db[C["referrals"]].find({"id": {"$in": [q["referral_id"] for q in out if q["referral_id"]]}}, {"_id": 0, "id": 1, "status": 1})}
        return {"questionnaires": [{**q, "referral_status": refs.get(q["referral_id"])} for q in out]}

    @r.post("/par/questionnaires", status_code=201)
    async def create(body: NewIn, user=Depends(get_user)):
        pid = partner_of(user) or body.partner_id
        if user.get("role") == "partner_user":
            p = await db[C["partners"]].find_one({"id": pid}, {"_id": 0})
            if not p or not await has_perm(db, p, "submit_referrals"):
                raise HTTPException(status_code=403, detail="Your partner account can't submit referrals yet. Ask TEA staff to turn it on.")
        p = pid and await db[C["partners"]].find_one({"id": pid}, {"_id": 0, "first_name": 1, "last_name": 1, "organization": 1, "email": 1, "phone": 1})
        name = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip() if p else "TEA staff (walk-in)"
        seed = {"agent_name_title": name if p else "", "agent_email": (p or {}).get("email") or "", "agent_phone": (p or {}).get("phone") or ""}
        q = {"id": new_id(), "partner_id": pid, "partner_name": name, "status": "draft", "answers": {"referral": {k: v for k, v in seed.items() if v}},
             "created_by": actor(user), "created_at": now(), "updated_at": now()}
        await db[COL].insert_one(dict(q))
        return await view(q, user)

    @r.get("/par/questionnaires/{qid}")
    async def get_one(qid: str, user=Depends(get_user)):
        return await view(await load(qid, user), user)

    async def _editable(q):
        if q["status"] != "draft" and await ref_status(q) != "submitted":
            raise HTTPException(status_code=409, detail="TEA staff have started reviewing this referral, so it can't be changed now")

    @r.put("/par/questionnaires/{qid}")
    async def save(qid: str, body: SaveIn, user=Depends(get_user)):
        q = await load(qid, user)
        await _editable(q)
        if user.get("role") != "partner_user" and not can_phi(user) and any(is_phi(s, k) for s, vals in body.answers.items() if s in FIELDS for k in vals if k in FIELDS[s]):
            raise HTTPException(status_code=403, detail="view_resident_phi is required to edit private health and legal answers")
        ans = dict(q.get("answers") or {})
        for sec, vals in body.answers.items():
            if sec not in FIELDS or set(vals) - set(FIELDS[sec]):
                raise HTTPException(status_code=422, detail=f"Unknown fields in {sec}")
            for k, v in vals.items():
                _check(FIELDS[sec][k], v)
            ans[sec] = {**(ans.get(sec) or {}), **{k: _enc(sec, k, v.strip() if isinstance(v, str) else v) for k, v in vals.items()}}
        await db[COL].update_one({"id": qid}, {"$set": {"answers": ans, "updated_at": now(), "updated_by": actor(user)}})
        q = {**q, "answers": ans}
        if q.get("referral_id"):
            await _sync_referral(q)
        return await view(q, user)

    async def _sync_referral(q: dict):
        ref = plain(q)["referral"]
        age = None
        try:
            b = date.fromisoformat(ref.get("dob") or "")
            t = date.today()
            age = t.year - b.year - ((t.month, t.day) < (b.month, b.day))
        except ValueError:
            pass
        agency = ref.get("agency_other") if ref.get("agency") == "other_horry" and ref.get("agency_other") else label("referral", "agency", ref.get("agency"))
        fields = {"first_name": ref.get("applicant_first_name", ""), "last_name": ref.get("applicant_last_name", ""), "phone": ref.get("applicant_phone", ""), "age": age,
                  "situation_summary": f"Referral questionnaire from {agency} · agent {ref.get('agent_name_title', '')}".strip(), "questionnaire_id": q["id"]}
        if q.get("referral_id"):
            await db[C["referrals"]].update_one({"id": q["referral_id"]}, {"$set": fields})
            return q["referral_id"]
        rid = new_id()
        await db[C["referrals"]].insert_one({"id": rid, "status": "submitted", "submitted_by": q.get("partner_id"), "referral_date": now()[:10], "email": "",
                                             "reviewed_by": None, "reviewed_at": None, "decision_notes": None, "resident_id": None, "converted_at": None,
                                             "created_at": now(), "created_by": q.get("created_by"),
                                             "history": [], **fields})
        return rid

    async def _send_consent(q: dict, origin: str) -> dict:
        ref = plain(q)["referral"]
        token = secrets.token_urlsafe(24)
        link = f"{origin.rstrip('/')}/consent/{token}"
        res = await send_sms(ref.get("applicant_phone"), f"Hi {ref.get('applicant_first_name', '')}, The Exchange Alliance needs your consent for your referral. "
                                                         f"Please read and sign here: {link}", q["id"])
        sign = {"status": "sent", "token_hash": _sha(token), "sent_at": now(), "sms_status": res.get("status") if isinstance(res, dict) else None}
        await db[COL].update_one({"id": q["id"]}, {"$set": {"applicant_sign": sign}})
        return {**sign, "link": link}

    def _origin(request: Request) -> str:
        return (request.headers.get("Origin") or request.headers.get("Referer") or str(request.base_url)).split("/admin")[0].rstrip("/")

    @r.post("/par/questionnaires/{qid}/submit")
    async def submit(qid: str, body: SubmitIn, request: Request, user=Depends(get_user)):
        q = await load(qid, user)
        await _editable(q)
        miss = missing(plain(q))
        if miss:
            raise HTTPException(status_code=422, detail=f"Please answer: {', '.join(miss[:6])}{' …' if len(miss) > 6 else ''}")
        typed = " ".join(body.referrer_typed_name.split())
        if not body.agree or len(typed) < 2:
            raise HTTPException(status_code=422, detail="Type your full name and tick the box to sign as the referring official")
        rid = await _sync_referral(q)
        first = q["status"] == "draft"
        upd = {"status": "submitted", "referral_id": rid, "updated_at": now(),
               "referrer_sign": {"typed_name": typed, "signed_at": now(), "by": actor(user), "ip": (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()}}
        if first:
            upd["submitted_at"] = now()
        await db[COL].update_one({"id": qid}, {"$set": upd})
        q = {**q, **upd}
        sent = None
        if (q.get("applicant_sign") or {}).get("status") != "signed" and first:
            sent = await _send_consent(q, _origin(request))
            q["applicant_sign"] = sent
        return {**(await view(q, user)), "consent_link": sent and sent["link"]}

    @r.post("/par/questionnaires/{qid}/resend-consent")
    async def resend(qid: str, request: Request, user=Depends(get_user)):
        q = await load(qid, user)
        if q["status"] != "submitted":
            raise HTTPException(status_code=409, detail="Submit the questionnaire first")
        if (q.get("applicant_sign") or {}).get("status") == "signed":
            raise HTTPException(status_code=409, detail="The applicant already signed")
        sent = await _send_consent(q, _origin(request))
        return {"ok": True, "sms_status": sent["sms_status"], "consent_link": sent["link"]}

    @r.put("/par/questionnaires/{qid}/pmc")
    async def pmc(qid: str, body: PmcIn, user=Depends(get_user)):
        if not is_pmc(user):
            raise HTTPException(status_code=403, detail="Only the 3 PMC leads can sign off")
        q = await load(qid, user)
        if q["status"] != "submitted":
            raise HTTPException(status_code=409, detail="The questionnaire hasn't been submitted yet")
        if body.decision not in ("approve", "reject"):
            raise HTTPException(status_code=422, detail="Choose approve or reject")
        typed = " ".join(body.typed_name.split())
        if len(typed) < 2:
            raise HTTPException(status_code=422, detail="Type your full name to sign")
        slot = f"p{[e for e, _, _ in PMC].index(user['email'].lower())}"
        await db[COL].update_one({"id": qid}, {"$set": {f"pmc.{slot}": {"decision": body.decision, "typed_name": typed, "notes": body.notes.strip(), "at": now(), "by": actor(user)}}})
        return await view(await load(qid, user), user)

    @r.put("/par/questionnaires/{qid}/pmc-notes")
    async def pmc_notes(qid: str, body: NotesIn, user=Depends(get_user)):
        if not is_pmc(user) and user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only PMC leads or a super admin can write the final PMC notes")
        await load(qid, user)
        await db[COL].update_one({"id": qid}, {"$set": {"pmc_final_notes": body.notes.strip(), "pmc_final_by": actor(user), "pmc_final_at": now()}})
        return await view(await load(qid, user), user)

    # ── Public consent (applicant, from the texted link) ──
    async def by_token(token: str) -> dict:
        q = await db[COL].find_one({"applicant_sign.token_hash": _sha(token)}, {"_id": 0})
        from datetime import datetime, timedelta, timezone  # noqa: PLC0415
        if q and q["applicant_sign"]["status"] != "signed" and datetime.fromisoformat(q["applicant_sign"]["sent_at"]) < datetime.now(timezone.utc) - timedelta(days=14):
            q = None
        if not q:
            raise HTTPException(status_code=404, detail="This link isn't valid anymore. Ask your referring agent to resend it.")
        return q

    @r.get("/consent/{token}")
    async def consent_view(token: str):
        q = await by_token(token)
        ref = plain(q)["referral"]
        name = f"{ref.get('applicant_first_name', '')} {ref.get('applicant_last_name', '')}".strip()
        s = q["applicant_sign"]
        return {"first_name": ref.get("applicant_first_name"), "name": name, "agency": label("referral", "agency", ref.get("agency")), "agent": ref.get("agent_name_title"),
                "consent_text": [t.format(name=name) for t in CONSENT], "status": s["status"], "signed_at_local": s.get("signed_at_local")}

    @r.post("/consent/{token}")
    async def consent_sign(token: str, body: ConsentIn, request: Request):
        q = await by_token(token)
        if q["applicant_sign"]["status"] == "signed":
            raise HTTPException(status_code=409, detail="You already signed. Thank you!")
        typed = " ".join(body.typed_name.split())
        if not body.agree or len(typed) < 2:
            raise HTTPException(status_code=422, detail="Type your full legal name and tick the box to sign")
        from datetime import datetime, timezone  # noqa: PLC0415
        from zoneinfo import ZoneInfo  # noqa: PLC0415
        ts = datetime.now(timezone.utc)
        upd = {"applicant_sign.status": "signed", "applicant_sign.typed_name": typed, "applicant_sign.signed_at": ts.isoformat(),
               "applicant_sign.signed_at_local": ts.astimezone(ZoneInfo("America/New_York")).strftime("%b %d, %Y %I:%M %p ET"),
               "applicant_sign.ip": (request.headers.get("x-forwarded-for") or "").split(",")[0].strip(), "applicant_sign.user_agent": request.headers.get("user-agent", "")}
        await db[COL].update_one({"id": q["id"]}, {"$set": upd})
        return {"ok": True, "signed_at_local": upd["applicant_sign.signed_at_local"]}

    return r


async def migrate(db, referral_id: str, resident_id: str, user: dict) -> None:
    """Accepted referral → resident: copy questionnaire answers into the resident's intake (v2) and link the questionnaire."""
    q = await db[COL].find_one({"referral_id": referral_id}, {"_id": 0})
    if not q:
        return
    a = plain(q)
    ref, leg, cli, hea = a.get("referral", {}), a.get("legal", {}), a.get("clinical", {}), a.get("health", {})
    L = lambda s, k: label(s, k, a.get(s, {}).get(k))  # noqa: E731
    lines = lambda *pairs: "\n".join(f"{t}: {v}" for t, v in pairs if v not in (None, "", []))  # noqa: E731
    pp = leg.get("legal_status") or []
    health = {
        "current_medications": hea.get("medications") or "",
        "medical_conditions": lines(("Conditions", hea.get("medical_conditions")), ("Restrictions", hea.get("restrictions")), ("Can do 8h trade work", L("health", "work_capable"))),
        "mental_health_history": lines(("Diagnoses", L("health", "mh_diagnoses")), ("Other", hea.get("mh_other")), ("Suicide/self-harm history", L("health", "suicide_history")),
                                       ("Last ideation/attempt", hea.get("last_ideation_date")), ("Psychiatric oversight", L("health", "psych_oversight"))),
        "substance_use_history": lines(("Primary", cli.get("primary_substance")), ("Route", cli.get("route")), ("Secondary", cli.get("secondary_substance")), ("Frequency", cli.get("frequency")),
                                       ("Last use", cli.get("last_use_date")), ("Drug screen", L("clinical", "drug_screen")), ("Detected", cli.get("substances_detected")),
                                       ("Narcan reversals", cli.get("narcan_reversals")), ("Last OD", cli.get("last_od_date")), ("MAT", L("clinical", "mat")), ("Prescriber", cli.get("mat_prescriber")),
                                       ("Recent facility", cli.get("recent_facility"))),
        "legal_history": lines(("Status", L("legal", "legal_status")), ("PO", " · ".join(x for x in (leg.get("po_name"), leg.get("po_phone"), leg.get("po_county")) if x)),
                               ("Next court date", leg.get("next_court_date")), ("Jurisdiction", leg.get("jurisdiction")), ("Violent", L("legal", "violent_history")), ("Violent details", leg.get("violent_details")),
                               ("Sexual offense", L("legal", "sexual_history")), ("Registry", L("legal", "sex_registry")), ("Arson", L("legal", "arson_history"))),
        "outstanding_warrants": leg.get("extradition_warrants") or "",
        "probation_parole_status": "probation" if "probation_parole" in pp else "none",
    }
    personal = {"legal_name": f"{ref.get('applicant_first_name', '')} {ref.get('applicant_last_name', '')}".strip(), "preferred_name": ref.get("alias") or "",
                "date_of_birth": ref.get("dob") or "", "phone": ref.get("applicant_phone") or ""}
    secs = {"personal": {k: v for k, v in personal.items() if v}, "health": {k: encrypt(json.dumps(v)) for k, v in health.items() if v}}
    if not await db.re_intake.find_one({"resident_id": resident_id, "schema_version": 2}, {"_id": 1}):
        await db.re_intake.insert_one({"id": new_id(), "resident_id": resident_id, "schema_version": 2, "status": "in_progress", "sections": secs,
                                       "created_at": now(), "created_by": actor(user), "updated_at": now(), "source": {"kind": "referral_questionnaire", "id": q["id"]}})
        await db.re_residents.update_one({"id": resident_id}, {"$set": {"intake_status": "in_progress"}})
    await db[COL].update_one({"id": q["id"]}, {"$set": {"resident_id": resident_id, "migrated_at": now()}})
    await db.re_residents.update_one({"id": resident_id}, {"$set": {"questionnaire_id": q["id"], **({"preferred_name": ref["alias"]} if ref.get("alias") else {})}})
