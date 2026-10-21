"""Clear as mistake (super admin): void the records behind any alert even when the AI says it's real, or clear an alert with no records
for 7 days. Every clear keeps the records (archived, $0 owed, out of balances) and can be restored."""
from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from finance_engine.paychecks_owed import owed_rows
from .access import require_sa
from .common import actor, new_id, now
from .weekly_checkins import AREAS

PILLAR_OF = {"case_mgmt": "PILLAR_1_INNER", "life_skills": "PILLAR_2_VOCATION", "spiritual": "PILLAR_3_SPIRIT", "checkin_pillar": "PILLAR_4_DAILY"}
PILLAR_KEYS = {"pillars", "pillar_verification", "pillar_assignment", *PILLAR_OF}
OPEN_RENT = ["overdue", "unpaid", "partial", "open", "current"]
COLL = {"rent_roll": "fin_rent_roll", "pillar_work": "re_pillar_assignments", "incidents": "re_incidents", "memos": "re_memos", "intake": "intake_flows"}
OVERRIDE_DAYS = 7
MIN_REASON = 5


class ClearIn(BaseModel):
    ids: List[str] = []
    reason: str


def scope(key: str) -> List[str]:
    """Every area / dashboard pill key one clear covers (e.g. 'paychecks' area = 'money' pill)."""
    out = {key}
    for area, _, pk in AREAS:
        if area == key:
            out |= set(pk)
        if key in pk:
            out.add(area)
    return sorted(out)


async def active_overrides(db, rids: List[str]) -> dict:
    """{resident_id: {key: reason}} for alerts cleared without records that haven't expired or been restored."""
    out = {}
    async for c in db.re_mistake_clears.find({"resident_id": {"$in": rids}, "override": True, "restored_at": None, "expires_at": {"$gt": now()}}, {"_id": 0}):
        for k in c["keys"]:
            out.setdefault(c["resident_id"], {})[k] = c["reason"]
    return out


async def records(db, rid: str, key: str) -> List[dict]:
    q = {"resident_id": rid, "archived": {"$ne": True}}
    if key == "rent":
        return [{"kind": "rent_roll", "id": x["id"], "title": f"Rent {x['period_start']} → {x['period_end']} · ${x.get('amount_due', 0):,.2f} · {x['status']}"}
                async for x in db.fin_rent_roll.find({**q, "status": {"$in": OPEN_RENT}}, {"_id": 0})]
    if key in ("money", "paychecks"):
        return [{"kind": "owed_line", "id": o["line_id"], "title": f"Invoice {o.get('invoice_number') or '—'} · {o.get('period_start')} → {o.get('period_end')} · ${o.get('line_pay', 0):,.2f} owed"}
                for o in await owed_rows(db, [rid])]
    if key in PILLAR_KEYS:
        f = {**q, **({"pillar_id": PILLAR_OF[key]} if key in PILLAR_OF else {})}
        return [{"kind": "pillar_work", "id": x["id"], "title": f"{x['pillar_id']} · week {x.get('week_number') or x.get('program_week') or '—'} · {x['status'].replace('_', ' ')}"}
                async for x in db.re_pillar_assignments.find(f, {"_id": 0})]
    if key == "incidents":
        return [{"kind": "incidents", "id": x["id"], "title": f"{x.get('title') or x.get('incident_type') or 'Incident'} · {x['status']}"}
                async for x in db.re_incidents.find({"resident_ids": rid, "archived": {"$ne": True}, "status": {"$in": ["open", "in_progress"]}}, {"_id": 0})]
    if key == "memos":
        return [{"kind": "memos", "id": x["id"], "title": x.get("subject") or "Memo"} async for x in db.re_memos.find({**q, "status": "open"}, {"_id": 0})]
    if key == "intake":
        return [{"kind": "intake", "id": x["id"], "title": f"{x.get('title') or 'Intake'} · {x['status'].replace('_', ' ')}"}
                async for x in db.intake_flows.find({**q, "status": {"$in": ["sent", "in_progress", "awaiting_staff"]}}, {"_id": 0})]
    return []


async def void_records(db, picked: List[dict], reason: str, cid: str, user) -> None:
    from archive_center import money_out  # noqa: PLC0415
    who, ts = actor(user) if user else {"name": "System · pre-move-in rent clear"}, now()
    for kind in {p["kind"] for p in picked}:
        ids = [p["id"] for p in picked if p["kind"] == kind]
        if kind == "owed_line":
            await db.fin_invoice_lines.update_many({"id": {"$in": ids}}, {"$set": {"paycheck_dismissed": True, "paycheck_dismissed_note": f"Cleared as mistake: {reason}",
                                                                                     "paycheck_dismissed_by": who, "paycheck_dismissed_at": ts, "cleared_as_mistake": cid}})
            continue
        coll = db[COLL[kind]]
        if kind == "memos":
            async for m in coll.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "status": 1}):
                await coll.update_one({"id": m["id"]}, {"$set": {"cleared_prev_status": m["status"], "status": "archived"}})
        await coll.update_many({"id": {"$in": ids}}, {"$set": {"archived": True, "archived_at": ts, "archived_by": who, "archive_reason": "cleared_as_mistake",
                                                               "archive_note": f"Cleared as mistake: {reason}", "cleared_as_mistake": cid}})
        if kind == "rent_roll":
            await money_out(db, "rent_roll", ids, user or {"name": who["name"]})


async def restore_records(db, picked: List[dict]) -> None:
    from archive_center import money_back  # noqa: PLC0415
    for kind in {p["kind"] for p in picked}:
        ids = [p["id"] for p in picked if p["kind"] == kind]
        if kind == "owed_line":
            await db.fin_invoice_lines.update_many({"id": {"$in": ids}}, {"$set": {"paycheck_dismissed": False}, "$unset": {"cleared_as_mistake": ""}})
            continue
        coll = db[COLL[kind]]
        if kind == "memos":
            async for m in coll.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "cleared_prev_status": 1}):
                await coll.update_one({"id": m["id"]}, {"$set": {"status": m.get("cleared_prev_status") or "open"}, "$unset": {"cleared_prev_status": ""}})
        await coll.update_many({"id": {"$in": ids}}, {"$set": {"archived": False, "unarchived_at": now()}, "$unset": {"cleared_as_mistake": "", "archive_reason": "", "archive_note": ""}})
        if kind == "rent_roll":
            await money_back(db, "rent_roll", ids)


async def clear(db, rid: str, key: str, picked: List[dict], reason: str, user) -> dict:
    cid, override = new_id(), not picked
    doc = {"id": cid, "resident_id": rid, "key": key, "keys": scope(key), "reason": reason, "records": picked, "override": override,
           "expires_at": (datetime.now(timezone.utc) + timedelta(days=OVERRIDE_DAYS)).isoformat() if override else None,
           "by": actor(user) if user else {"name": "System"}, "at": now(), "restored_at": None}
    await void_records(db, picked, reason, cid, user)
    await db.re_mistake_clears.insert_one(dict(doc))
    return doc


async def clear_pre_movein_rent(db) -> None:
    """One time: rent rows that start before the resident moved in were never owed — void them all."""
    key = "pre_movein_rent_clear_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    n = 0
    async for r in db.re_residents.find({"intake_date": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "intake_date": 1}):
        rows = await db.fin_rent_roll.find({"resident_id": r["id"], "archived": {"$ne": True}, "status": {"$in": OPEN_RENT}, "period_start": {"$lt": r["intake_date"][:10]}},
                                           {"_id": 0}).to_list(200)
        paid = set(await db.fin_transactions.distinct("reference_id", {"reference_id": {"$in": [x["id"] for x in rows]}, "voided": {"$ne": True}})) if rows else set()
        picked = [{"kind": "rent_roll", "id": x["id"], "title": f"Rent {x['period_start']} → {x['period_end']} · ${x.get('amount_due', 0):,.2f}"} for x in rows if x["id"] not in paid]
        if picked:
            await clear(db, r["id"], "rent", picked, f"Rent period starts before move-in date {r['intake_date'][:10]}", None)
            n += len(picked)
    await db.sys_migrations.insert_one({"key": key, "at": now(), "rows": n})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/mistakes", tags=["resident-mistakes"])

    async def _names(rows: list) -> list:
        names = {x["id"]: f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
                 async for x in db.re_residents.find({"id": {"$in": list({c["resident_id"] for c in rows})}}, {"_id": 0})}
        return [{**c, "resident_name": names.get(c["resident_id"], "—")} for c in rows]

    @r.get("")
    async def list_clears(user=Depends(get_user)):
        require_sa(user, "see cleared mistakes")
        return {"clears": await _names(await db.re_mistake_clears.find({}, {"_id": 0}).sort("at", -1).to_list(300))}

    @r.post("/clears/{cid}/restore")
    async def restore(cid: str, user=Depends(get_user)):
        require_sa(user, "restore a cleared mistake")
        c = await db.re_mistake_clears.find_one({"id": cid, "restored_at": None}, {"_id": 0})
        if not c:
            raise HTTPException(status_code=404, detail="Nothing to restore — it was already restored or doesn't exist")
        await restore_records(db, c["records"])
        await db.re_mistake_clears.update_one({"id": cid}, {"$set": {"restored_at": now(), "restored_by": actor(user)}})
        return {"ok": True}

    @r.get("/{rid}/{key}")
    async def preview(rid: str, key: str, user=Depends(get_user)):
        require_sa(user, "clear mistakes")
        hist = await db.re_mistake_clears.find({"resident_id": rid, "keys": key}, {"_id": 0}).sort("at", -1).to_list(20)
        return {"records": await records(db, rid, key), "history": hist, "override_days": OVERRIDE_DAYS}

    @r.post("/{rid}/{key}")
    async def do_clear(rid: str, key: str, body: ClearIn, user=Depends(get_user)):
        require_sa(user, "clear mistakes")
        reason = body.reason.strip()
        if len(reason) < MIN_REASON:
            raise HTTPException(status_code=422, detail="Write a short reason (5+ letters) so the history shows why this was cleared")
        if not await db.re_residents.find_one({"id": rid}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Resident not found")
        avail = {x["id"]: x for x in await records(db, rid, key)}
        bad = [i for i in body.ids if i not in avail]
        if bad:
            raise HTTPException(status_code=409, detail="Some of those records changed — reload and try again")
        return await clear(db, rid, key, [avail[i] for i in body.ids], reason, user)

    return r
