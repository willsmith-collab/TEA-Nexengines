"""Duplicate Records (SA Controls): find records entered twice and hard delete one copy (and everything linked to it). Every delete is audited."""
import re
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from doc_engine.profiles import contact_fields

PERM = "hard_delete_duplicates"
KINDS = ("resident", "document", "note", "checkin", "staff", "partner")
CHECKIN_COLLS = ("re_checkins", "re_check_ins", "re_weekly_checkins")
KEEP_COLLS = {"sys_console_audit", "sys_migrations"}
ARRAY_COLLS = ("fin_invoices", "fin_landlord_escrow", "fin_session_payouts", "re_incidents", "sch_events")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def can_delete(user: dict) -> bool:
    return user.get("role") == "super_admin" or bool(user.get("card_grant")) or (user.get("role") != "partner_user" and PERM in (user.get("staff_permissions") or []))


def _groups(items: list, keys) -> list:
    """items: [(record, [(key_type, key_value)])] → groups of 2+ sharing a key, each record listed once per group."""
    buckets = defaultdict(list)
    for rec, ks in items:
        for kt, kv in ks:
            if kv:
                buckets[(kt, kv)].append(rec)
    seen, out = set(), []
    for (kt, kv), recs in buckets.items():
        ids = tuple(sorted({r["id"] for r in recs}))
        if len(ids) < 2 or ids in seen:
            continue
        seen.add(ids)
        out.append({"match": kt, "value": kv, "records": sorted({r["id"]: r for r in recs}.values(), key=lambda r: r.get("created_at") or "")})
    return sorted(out, key=lambda g: g["records"][0].get("created_at") or "")


async def _names(raw) -> dict:
    return {r["id"]: f"{r.get('first_name', '')} {r.get('last_name', '')}".strip() async for r in raw.re_residents.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}


async def find(raw, kind: str) -> list:
    if kind == "resident":
        intakes = {}
        async for i in raw.re_intake.find({}, {"_id": 0}).sort("created_at", 1):
            intakes[i["resident_id"]] = i
        items = []
        async for r in raw.re_residents.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1, "created_at": 1, "is_test": 1, "mobile_phone_enc": 1, "mobile_phone_hash": 1, "dob": 1}):
            cf = contact_fields(r, intakes.get(r["id"]))
            name = norm(f"{r.get('first_name')} {r.get('last_name')}")
            phone = re.sub(r"\D", "", cf["phone"])[-10:]
            rec = {"id": r["id"], "name": f"{r.get('first_name', '')} {r.get('last_name', '')}".strip(), "status": r.get("status"), "dob": cf["dob"],
                   "phone": f"…{phone[-4:]}" if phone else "", "created_at": r.get("created_at"), "is_test": bool(r.get("is_test"))}
            items.append((rec, [("same name", name), ("same phone", phone if len(phone) == 10 else ""), ("same name + date of birth", f"{name}|{cf['dob']}" if cf["dob"] else "")]))
        return _groups(items, None)
    if kind == "document":
        names = await _names(raw)
        items = [({"id": d["id"], "resident_id": d.get("resident_id"), "resident": names.get(d.get("resident_id"), "—"), "file_name": d.get("file_name"), "label": d.get("label"),
                   "size_bytes": d.get("size_bytes"), "status": d.get("status"), "created_at": d.get("uploaded_at") or d.get("created_at")},
                  [("same file for the same resident", f"{d.get('resident_id')}|{norm(d.get('file_name'))}|{d.get('size_bytes')}" if d.get("file_name") and d.get("size_bytes") else "")])
                 async for d in raw.re_documents.find({}, {"_id": 0, "id": 1, "resident_id": 1, "file_name": 1, "label": 1, "size_bytes": 1, "status": 1, "uploaded_at": 1, "created_at": 1})]
        return _groups(items, None)
    if kind == "note":
        names = await _names(raw)
        items = [({"id": n["id"], "resident_id": n.get("resident_id"), "resident": names.get(n.get("resident_id"), "—"), "category": n.get("category"), "author": (n.get("author") or {}).get("name"),
                   "preview": str(n.get("body") or "")[:140], "created_at": n.get("created_at")},
                  [("same text, same day", f"{n.get('resident_id')}|{str(n.get('created_at'))[:10]}|{norm(n.get('body'))}" if norm(n.get("body")) else "")])
                 async for n in raw.re_case_notes.find({}, {"_id": 0, "id": 1, "resident_id": 1, "category": 1, "author": 1, "body": 1, "created_at": 1})]
        return _groups(items, None)
    if kind == "checkin":
        names = await _names(raw)
        items = []
        for coll in CHECKIN_COLLS:
            async for c in raw[coll].find({}, {"_id": 0, "id": 1, "resident_id": 1, "checkin_date": 1, "occurred_at": 1, "type": 1, "kind": 1, "program_week": 1, "status": 1, "created_at": 1, "submitted_at": 1, "payout_id": 1, "week_number": 1}):
                day = c.get("checkin_date") or str(c.get("occurred_at") or c.get("submitted_at") or c.get("created_at") or "")[:10]
                sub = c.get("type") or c.get("kind") or "weekly"
                when = {"re_weekly_checkins": c.get("program_week"), "re_checkins": c.get("week_number"), "re_check_ins": str(c.get("occurred_at") or "")[:16]}[coll]
                key = f"{coll}|{c.get('resident_id')}|{sub}|{c.get('status')}|{when}" if when else ""
                items.append(({"id": f"{coll}:{c['id']}", "resident_id": c.get("resident_id"), "resident": names.get(c.get("resident_id"), "—"), "type": sub.replace("_", " "),
                               "date": day, "status": c.get("status"), "paid": bool(c.get("payout_id")), "created_at": c.get("created_at") or c.get("submitted_at")},
                              [("same check-in entered twice", key if c.get("resident_id") else "")]))
        return _groups(items, None)
    if kind == "staff":
        items = [({"id": u["id"], "name": u.get("name"), "email": u.get("email"), "role": u.get("role"), "status": u.get("status"), "created_at": u.get("created_at")},
                  [("same name", norm(u.get("name"))), ("same email", (u.get("email") or "").strip().lower())])
                 async for u in raw.users.find({"role": {"$ne": "partner_user"}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "status": 1, "created_at": 1})]
        return _groups(items, None)
    items = [({"id": p["id"], "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "email": p.get("email"), "type": p.get("type"), "status": p.get("status"),
               "organization": p.get("organization"), "created_at": p.get("created_at")},
              [("same name", norm(f"{p.get('first_name')} {p.get('last_name')}")), ("same email", (p.get("email") or "").strip().lower())])
             async for p in raw.par_partners.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "email": 1, "type": 1, "status": 1, "organization": 1, "created_at": 1})]
    return _groups(items, None)


async def linked(raw, kind: str, rid: str) -> dict:
    """{collection: rows that a hard delete removes} (arrays that only mention the id are listed as 'unlinked from')."""
    out = {}
    if kind == "resident":
        out["re_residents"] = await raw.re_residents.count_documents({"id": rid})
        for c in await raw.list_collection_names():
            if c in KEEP_COLLS or c == "re_residents":
                continue
            n = await raw[c].count_documents({"resident_id": rid})
            if n:
                out[c] = n
        for c in ARRAY_COLLS:
            n = await raw[c].count_documents({"$or": [{"resident_ids": rid}, {"assigned_resident_ids": rid}]})
            if n:
                out[f"{c} (unlinked from)"] = n
        return out
    if kind == "staff":
        return {"users": await raw.users.count_documents({"id": rid})}
    if kind == "partner":
        out = {"par_partners": await raw.par_partners.count_documents({"id": rid}), "users (desk account)": await raw.users.count_documents({"id": f"par-{rid}"})}
        for c in ("par_assignments", "par_invite_tokens", "par_permissions", "par_questionnaires"):
            n = await raw[c].count_documents({"partner_id": rid})
            if n:
                out[c] = n
        return out
    coll, did = _rec_coll(kind, rid)
    out[coll] = await raw[coll].count_documents({"id": did})
    refs = await _refs(raw, coll, did)
    for c, f in (("fin_transactions", "reference_id"), ("ledger_entries", "reference_id")):
        n = await raw[c].count_documents({f: {"$in": refs}})
        if n:
            out[c] = n
    for c in ("fin_session_payouts", "case_session_payouts"):
        n = await raw[c].count_documents({"id": {"$in": refs[1:]}})
        if n:
            out[c] = n
    return out


def _rec_coll(kind: str, rid: str) -> tuple:
    if kind == "checkin":
        coll, _, did = rid.partition(":")
        if coll not in CHECKIN_COLLS:
            raise HTTPException(status_code=422, detail="Unknown check-in record")
        return coll, did
    return {"document": "re_documents", "note": "re_case_notes"}[kind], rid


async def _refs(raw, coll: str, did: str) -> list:
    d = await raw[coll].find_one({"id": did}, {"_id": 0, "payout_id": 1}) or {}
    return [did, *([d["payout_id"]] if d.get("payout_id") else [])]


async def hard_delete(raw, kind: str, rid: str) -> dict:
    counts = await linked(raw, kind, rid)
    if kind == "resident":
        for c in list(counts):
            if c.endswith("(unlinked from)"):
                continue
            await raw[c].delete_many({"id": rid} if c == "re_residents" else {"resident_id": rid})
        for c in ARRAY_COLLS:
            await raw[c].update_many({"resident_ids": rid}, {"$pull": {"resident_ids": rid}})
            await raw[c].update_many({"assigned_resident_ids": rid}, {"$pull": {"assigned_resident_ids": rid}})
    elif kind == "staff":
        await raw.users.delete_one({"id": rid})
    elif kind == "partner":
        await raw.par_partners.delete_one({"id": rid})
        await raw.users.delete_one({"id": f"par-{rid}"})
        for c in ("par_assignments", "par_invite_tokens", "par_permissions", "par_questionnaires"):
            await raw[c].delete_many({"partner_id": rid})
        await raw.sch_events.update_many({"partner_id": rid}, {"$unset": {"partner_id": ""}})
    else:
        coll, did = _rec_coll(kind, rid)
        refs = await _refs(raw, coll, did)
        await raw.fin_transactions.delete_many({"reference_id": {"$in": refs}})
        await raw.ledger_entries.delete_many({"reference_id": {"$in": refs}})
        await raw.fin_session_payouts.delete_many({"id": {"$in": refs[1:]}})
        await raw.case_session_payouts.delete_many({"id": {"$in": refs[1:]}})
        await raw[coll].delete_one({"id": did})
    return counts


class DeleteIn(BaseModel):
    kind: Literal["resident", "document", "note", "checkin", "staff", "partner"]
    keep_id: str
    delete_id: str
    confirm: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/dupes", tags=["duplicate-records"])
    raw = getattr(db, "_raw", db)

    async def audit(user, action, changes, target_id=None, label=None):
        await raw.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": now(), "actor": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")},
                                                "target_kind": "duplicate_record", "target_id": target_id, "target_label": label, "action": action, "changes": changes})

    async def guard(user):
        if not can_delete(user):
            await audit(user, "duplicate_hard_delete_denied", {})
            raise HTTPException(status_code=403, detail="Only a Super Admin or someone with the Duplicate Records permission can do this")

    @r.get("")
    async def summary(user=Depends(get_user)):
        await guard(user)
        return {"kinds": {k: len(await find(raw, k)) for k in KINDS}}

    @r.get("/{kind}")
    async def groups(kind: Literal["resident", "document", "note", "checkin", "staff", "partner"], user=Depends(get_user)):
        await guard(user)
        return {"kind": kind, "groups": await find(raw, kind)}

    @r.get("/{kind}/linked/{rid}")
    async def preview(kind: Literal["resident", "document", "note", "checkin", "staff", "partner"], rid: str, user=Depends(get_user)):
        await guard(user)
        return {"id": rid, "linked": await linked(raw, kind, rid)}

    @r.post("/delete")
    async def delete(body: DeleteIn, user=Depends(get_user)):
        await guard(user)
        if body.confirm.strip() != "DELETE":
            raise HTTPException(status_code=422, detail="Type DELETE to confirm")
        if body.keep_id == body.delete_id:
            raise HTTPException(status_code=422, detail="Pick two different records")
        group = next((g for g in await find(raw, body.kind) if {body.keep_id, body.delete_id} <= {x["id"] for x in g["records"]}), None)
        if not group:
            raise HTTPException(status_code=422, detail="These two records aren't listed as duplicates of each other")
        gone = next(x for x in group["records"] if x["id"] == body.delete_id)
        if body.kind == "staff":
            if body.delete_id == user.get("id"):
                raise HTTPException(status_code=422, detail="You can't delete your own account")
            if gone.get("role") == "super_admin" and user.get("role") != "super_admin":
                raise HTTPException(status_code=403, detail="Only a super admin can delete a super admin account")
            if gone.get("role") == "super_admin" and await raw.users.count_documents({"role": "super_admin", "status": {"$ne": "disabled"}}) <= 1:
                raise HTTPException(status_code=422, detail="You can't delete the last super admin")
        counts = await hard_delete(raw, body.kind, body.delete_id)
        label = gone.get("name") or gone.get("file_name") or gone.get("resident") or body.delete_id
        await audit(user, "duplicate_hard_delete", {"kind": body.kind, "kept_id": body.keep_id, "deleted_id": body.delete_id, "match": group["match"], "removed": counts},
                    body.delete_id, label)
        return {"ok": True, "removed": counts}

    @r.get("/log/recent")
    async def recent(user=Depends(get_user)):
        await guard(user)
        return {"rows": await raw.sys_console_audit.find({"action": "duplicate_hard_delete"}, {"_id": 0}).sort("at", -1).to_list(20)}

    return r
