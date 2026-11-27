"""Super-admin edit of every intake field on a resident file. Each value is written back where intake stored it
(structured intake v2 sections, legacy intake answers, or the resident record for phone/phase) — nothing else changes."""
import json
import re
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import can_phi, can_ssn_dob, history_entry, log_resident, require_phi_lead, require_sa
from .common import C, PHASES, actor, decrypt, encrypt, get_or_404, hide_dob, is_masked, new_id, now
from .intake import QUESTIONS, SENSITIVE
from .intake_v2 import SECTIONS
from .lifepass_pin import e164, phone_hash

V2 = {s["key"]: s for s in SECTIONS}
EC_LEGACY = "emergency_contact__name___phone_162545"
REF_LEGACY = "referring_agency_26d54b"
PHONE_RE = re.compile(r"\+?1?[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}")
GENDER = next(f[2] for f in V2["personal"]["fields"] if f[0] == "gender")
# key, label, type, options, v2 personal field, legacy answer key
PERSONAL = [("dob", "Date of birth", "date", None, "date_of_birth", "dob"),
            ("gender", "Gender", "select", GENDER, "gender", None),
            ("race_ethnicity", "Race / ethnicity", "text", None, "race_ethnicity", None),
            ("phone", "Phone number", "phone", None, "phone", "phone"),
            ("email", "Email", "email", None, "email", "email"),
            ("emergency_contact_name", "Emergency contact name", "text", None, "emergency_contact_name", None),
            ("emergency_contact_phone", "Emergency contact phone", "phone", None, "emergency_contact_phone", None),
            ("emergency_contact_relationship", "Emergency contact relationship", "text", None, "emergency_contact_relationship", None),
            ("referral_source", "Referral source", "text", None, None, REF_LEGACY)]


class DetailsIn(BaseModel):
    values: Dict[str, Any]


def _v2_field(f) -> dict:
    return {"type": f[2] if isinstance(f[2], str) else "select", "options": f[2] if isinstance(f[2], list) else None}


def _split_ec(raw) -> tuple:
    s = str(raw or "").strip()
    m = PHONE_RE.search(s)
    if not m:
        return s, ""
    return re.sub(r"[\s,;·\-–—()]+$|^[\s,;·\-–—()]+", "", (s[:m.start()] + s[m.end():]).strip()), m.group(0).strip()


def _legacy_val(q: dict, v):
    if isinstance(v, str) and v.startswith("phi:"):
        v = decrypt(v)
    if q.get("type") == "boolean" and isinstance(v, str):
        return {"true": True, "false": False}.get(v.lower(), v)
    return v


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/residents", tags=["resident-details"])
    I = db[C["intake"]]

    async def _docs(rid: str):
        v2 = await I.find_one({"resident_id": rid, "schema_version": 2}, {"_id": 0}) or {}
        leg = await I.find_one({"resident_id": rid, "schema_version": {"$ne": 2}}, {"_id": 0}, sort=[("created_at", -1)]) or {}
        return v2, leg

    def _catalog(leg: dict, phi: bool) -> list:
        personal = [{"key": k, "label": l, "type": t, "options": o} for k, l, t, o, *_ in PERSONAL]
        program = [{"key": "current_phase", "label": "Program phase", "type": "select", "options": [[p, f"Phase {p}"] for p in PHASES]}]
        out = [{"key": "personal", "label": "Personal & contact", "fields": personal}, {"key": "program", "label": "Program", "fields": program}]
        for sk in ("housing", "employment", "health"):
            if sk == "health" and not phi:
                continue
            out.append({"key": sk, "label": V2[sk]["label"], "phi": sk == "health",
                        "fields": [{"key": f"v.{sk}.{f[0]}", "label": f[1], **_v2_field(f)} for f in V2[sk]["fields"]]})
        if leg:
            qs = [q for q in QUESTIONS if q["key"] not in (EC_LEGACY, REF_LEGACY) and (phi or q["key"] not in SENSITIVE)]
            out.append({"key": "questions", "label": "Intake questions", "fields": [
                {"key": f"q.{q['key']}", "label": q["label"], "type": q["type"], "phi": q["key"] in SENSITIVE,
                 "options": [[o, o] for o in q.get("options") or []] or None} for q in qs]})
        return out

    def _values(res: dict, v2: dict, leg: dict, phi: bool) -> dict:
        per, ans = (v2.get("sections") or {}).get("personal") or {}, leg.get("answers") or {}
        ec_name, ec_phone = _split_ec(ans.get(EC_LEGACY))
        out = {}
        for k, _, _, _, vk, lk in PERSONAL:
            out[k] = per.get(vk) if vk and per.get(vk) not in (None, "") else ans.get(lk) if lk else None
        out["emergency_contact_name"] = out["emergency_contact_name"] or ec_name or None
        out["emergency_contact_phone"] = out["emergency_contact_phone"] or ec_phone or None
        out["referral_source"] = ans.get(REF_LEGACY) or per.get("referral_source")
        if res.get("mobile_phone_enc"):
            out["phone"] = decrypt(res["mobile_phone_enc"])
        out["current_phase"] = res.get("current_phase")
        for sk in ("housing", "employment", "health"):
            if sk == "health" and not phi:
                continue
            for f, v in ((v2.get("sections") or {}).get(sk) or {}).items():
                if sk == "health" and isinstance(v, str) and v.startswith("phi:"):
                    raw = decrypt(v)
                    v = json.loads(raw) if raw is not None else None
                out[f"v.{sk}.{f}"] = v
        for q in QUESTIONS:
            if q["key"] in ans and q["key"] not in (EC_LEGACY, REF_LEGACY) and (phi or q["key"] not in SENSITIVE):
                out[f"q.{q['key']}"] = _legacy_val(q, ans[q["key"]])
        return out

    @r.get("/{rid}/details")
    async def get_details(rid: str, user=Depends(get_user)):
        require_phi_lead(user, "see the full intake")
        res = await get_or_404(db, "residents", rid, "Resident")
        v2, leg = await _docs(rid)
        phi = can_phi(user)
        vals = _values(res, v2, leg, phi)
        if not can_ssn_dob(user):
            vals = hide_dob(vals, [k for k in vals if k == "dob" or k.endswith((".dob", ".date_of_birth", ".date_of_birth_501746"))])
        return {"sections": _catalog(leg, phi), "values": vals, "has_pin": bool(res.get("pin_hash"))}

    @r.put("/{rid}/details")
    async def put_details(rid: str, body: DetailsIn, user=Depends(get_user)):
        require_sa(user, "edit intake details")
        res = await get_or_404(db, "residents", rid, "Resident")
        v2, leg = await _docs(rid)
        phi = can_phi(user)
        known = {f["key"]: f for s in _catalog(leg, phi) for f in s["fields"]}
        bad = sorted(set(body.values) - set(known))
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown fields: {bad}")
        vals = {k: (v.strip() if isinstance(v, str) else v) for k, v in body.values.items() if not is_masked(v)}
        for k, v in vals.items():
            f = known[k]
            if f.get("options") and v not in (None, "") and v not in [o[0] for o in f["options"]]:
                raise HTTPException(status_code=422, detail=f"{f['label']}: pick one of the listed options")
        res_set, v2_set, leg_set = {}, {}, {}
        if "phone" in vals:
            if not vals["phone"]:
                if res.get("mobile_phone_hash"):
                    raise HTTPException(status_code=422, detail="Phone number can't be removed — they sign in to PACT Life Pass with it")
            else:
                ph = e164(vals["phone"])
                h = phone_hash(ph)
                if h != res.get("mobile_phone_hash"):
                    if await db[C["residents"]].find_one({"mobile_phone_hash": h, "id": {"$ne": rid}, "status": "active"}, {"_id": 1}):
                        raise HTTPException(status_code=409, detail="Another active resident already uses this phone number")
                    res_set.update(mobile_phone_enc=encrypt(ph), mobile_phone_hash=h, mobile_phone_last4=ph[-4:])
                vals["phone"] = ph
        if "current_phase" in vals and vals["current_phase"] != res.get("current_phase"):
            if vals["current_phase"] not in PHASES:
                raise HTTPException(status_code=422, detail="Invalid phase")
            res_set["current_phase"] = vals["current_phase"]
        ans = leg.get("answers") or {}
        for k, _, _, _, vk, lk in PERSONAL:
            if k not in vals:
                continue
            if k == "referral_source":
                if leg:
                    leg_set[f"answers.{REF_LEGACY}"] = vals[k] or None
                else:
                    v2_set["sections.personal.referral_source"] = vals[k] or None
                continue
            v2_set[f"sections.personal.{vk}"] = vals[k] or None
            if lk and lk in ans:
                leg_set[f"answers.{lk}"] = vals[k] or None
        if EC_LEGACY in ans and ({"emergency_contact_name", "emergency_contact_phone"} & set(vals)):
            cur = _values(res, v2, leg, phi)
            name, phone = vals.get("emergency_contact_name", cur["emergency_contact_name"]), vals.get("emergency_contact_phone", cur["emergency_contact_phone"])
            leg_set[f"answers.{EC_LEGACY}"] = " ".join(x for x in (name, phone) if x) or None
        for k, v in vals.items():
            if k.startswith("v."):
                _, sk, fk = k.split(".", 2)
                v2_set[f"sections.{sk}.{fk}"] = (None if v in (None, "") else encrypt(json.dumps(v))) if sk == "health" else v
            elif k.startswith("q."):
                qk = k[2:]
                leg_set[f"answers.{qk}"] = None if v in (None, "") else encrypt(str(v)) if qk in SENSITIVE else v
        who, ts = actor(user), now()
        if v2_set:
            if v2:
                await I.update_one({"id": v2["id"]}, {"$set": {**v2_set, "updated_at": ts, "updated_by": who}})
            else:
                doc = {"id": new_id(), "resident_id": rid, "schema_version": 2, "status": res.get("intake_status") or "not_started",
                       "sections": {}, "created_at": ts, "created_by": who, "updated_at": ts, "updated_by": who}
                await I.insert_one(dict(doc))
                await I.update_one({"id": doc["id"]}, {"$set": v2_set})
        if leg_set:
            await I.update_one({"id": leg["id"]}, {"$set": {**leg_set, "updated_at": ts, "updated_by": who}})
        if "mobile_phone_hash" in res_set:  # same as a PACT Life Pass number change: old sessions out, old lockout cleared
            await db[C["portal_tokens"]].update_many({"resident_id": rid, "source": "pin_login", "revoked_at": None}, {"$set": {"revoked_at": ts, "revoked_by": who}})
            if res.get("mobile_phone_hash"):
                await db["lp_pin_attempts"].update_one({"key": f"phone:{res['mobile_phone_hash']}"}, {"$set": {"count": 0, "locked_until": None, "cleared_at": ts}})
        if "current_phase" in res_set:
            await db[C["phase_history"]].insert_one({"id": new_id(), "resident_id": rid, "from_phase": res.get("current_phase"), "to_phase": res_set["current_phase"],
                                                     "reason": "Edited in resident file", "changed_by": who, "changed_at": ts, "created_at": ts})
        changed = sorted(known[k]["label"] for k in vals)
        if changed:
            await log_resident(db, rid, history_entry(user, "profile_edit", None, None, f"Intake details edited: {', '.join(changed)}"),
                               {**res_set, "updated_at": ts, "updated_by": who})
        return await get_details(rid, user)

    return r
