"""Super-admin tools for test accounts: one-time 'Z-' backfill (preview → confirm), flag/unflag a resident, and the before/after counts."""
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import test_accounts as ta

NAME_RX = re.compile(r"^\s*z\s*-", re.I)  # used ONLY by the one-time backfill preview — never for filtering


class FlagIn(BaseModel):
    is_test: bool


class ConfirmIn(BaseModel):
    resident_ids: list


COUNT_SPECS = [
    ("Residents active", "re_residents", {"status": "active"}), ("Residents archived/exited", "re_residents", {"status": {"$in": ["archived", "exited", "graduated"]}}),
    ("Ledger rows", "fin_transactions", {}), ("Paychecks to verify", "fin_paychecks", {"status": "pending_verification"}),
    ("Paychecks flagged", "fin_paychecks", {"status": {"$in": ["flagged", "duplicate"]}}), ("Savings pending", "fin_savings_requests", {"status": "pending"}),
    ("Documents pending signature", "doc_requests", {"status": "pending"}), ("Partner assignments", "par_assignments", {"status": "active"}),
]


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/test-accounts", tags=["test-accounts"])
    raw = db._raw

    def _sa(user):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admins only")
        return {"id": user.get("id"), "name": user.get("name") or user.get("email")}

    async def _audit(who, action, rid, label, changes):
        await raw.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": datetime.now(timezone.utc).isoformat(), "actor": who,
                                                "target_kind": "resident_test_flag", "target_id": rid, "target_label": label, "action": action, "changes": changes})

    async def counts(real_only: bool) -> dict:
        from problems import collect  # noqa: PLC0415
        tok = ta.include_tests(not real_only)
        try:
            out = {lbl: await db[c].count_documents(q) for lbl, c, q in COUNT_SPECS}
            out["Invoices open"] = await raw.fin_invoices.count_documents({"status": {"$in": ["draft", "submitted", "approved"]}})
            for p in await collect(db):
                out[f"Problems · {p['code']}"] = out.get(f"Problems · {p['code']}", 0) + 1
        finally:
            ta._INCLUDE.reset(tok)
        return out

    @r.get("/preview")
    async def preview(user=Depends(get_user)):
        _sa(user)
        rows = []
        async for x in raw.re_residents.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "is_test": 1}):
            if any(NAME_RX.match(str(x.get(k) or "")) for k in ("first_name", "last_name", "preferred_name")):
                rows.append({"id": x["id"], "name": f"{x.get('first_name', '')} {x.get('last_name', '')}".strip(), "status": x.get("status"),
                             "is_test": bool(x.get("is_test")), "ledger_rows": await raw.fin_transactions.count_documents({"resident_id": x["id"]})})
        flagged = await raw.re_residents.count_documents({"is_test": True})
        return {"candidates": rows, "flagged": flagged}

    @r.post("/confirm")
    async def confirm(body: ConfirmIn, user=Depends(get_user)):
        who = _sa(user)
        before = await counts(real_only=False)
        done = []
        for rid in body.resident_ids:
            x = await raw.re_residents.find_one({"id": rid}, {"_id": 0, "first_name": 1, "last_name": 1, "is_test": 1})
            if not x or x.get("is_test"):
                continue
            await raw.re_residents.update_one({"id": rid}, {"$set": {"is_test": True, "is_test_set_by": who, "is_test_set_at": datetime.now(timezone.utc).isoformat()}})
            await _audit(who, "flag_test_backfill", rid, f"{x.get('first_name', '')} {x.get('last_name', '')}".strip(), {"is_test": {"from": False, "to": True}})
            done.append(rid)
        await ta.refresh(db)
        await _obsolete_open_problems(user, done)
        return {"flagged": done, "before": before, "after": await counts(real_only=True)}

    async def _obsolete_open_problems(user, rids):
        """Open problems on newly flagged residents are cleared as obsolete ('test account') so the history explains why they vanished."""
        if not rids:
            return
        from problems import collect  # noqa: PLC0415
        from problems_obsolete import COLL, key_of  # noqa: PLC0415
        tok = ta.include_tests(True)
        try:
            live = [p for p in await collect(db) if p.get("resident_id") in set(rids)]
        finally:
            ta._INCLUDE.reset(tok)
        ts, who = datetime.now(timezone.utc).isoformat(), {"id": user.get("id"), "name": user.get("name") or user.get("email")}
        for p in live:
            snap = {k: p.get(k) for k in ("title", "detail", "resident_name", "resident_id", "since")}
            cur = await raw[COLL].find_one({"key": key_of(p)}, {"_id": 0, "status": 1})
            if (cur or {}).get("status") == "cleared":
                continue  # already hidden — nothing to add
            await raw[COLL].update_one({"key": key_of(p)},
                                       {"$set": {"key": key_of(p), "problem_id": p["id"], "code": p["code"], "status": "cleared", "reason": "test account",
                                                 "cleared_by": who, "cleared_at": ts, "snapshot": snap},
                                        "$push": {"history": {"action": "cleared", "by": who, "at": ts, "reason": "test account"}}}, upsert=True)

    @r.get("/counts")
    async def get_counts(user=Depends(get_user)):
        _sa(user)
        return {"with_tests": await counts(real_only=False), "real_only": await counts(real_only=True), "test_ids": sorted(ta.test_ids())}

    @r.patch("/{rid}")
    async def set_flag(rid: str, body: FlagIn, user=Depends(get_user)):
        who = _sa(user)
        x = await raw.re_residents.find_one({"id": rid}, {"_id": 0, "first_name": 1, "last_name": 1, "is_test": 1})
        if not x:
            raise HTTPException(status_code=404, detail="Resident not found")
        await raw.re_residents.update_one({"id": rid}, {"$set": {"is_test": body.is_test, "is_test_set_by": who, "is_test_set_at": datetime.now(timezone.utc).isoformat()}})
        await _audit(who, "flag_test" if body.is_test else "unflag_test", rid, f"{x.get('first_name', '')} {x.get('last_name', '')}".strip(),
                     {"is_test": {"from": bool(x.get("is_test")), "to": body.is_test}})
        await ta.refresh(db)
        if body.is_test:
            await _obsolete_open_problems(user, [rid])
        else:  # unflagged: its real problems come back (history kept)
            ts = datetime.now(timezone.utc).isoformat()
            await raw.sys_problem_obsolete.update_many({"snapshot.resident_id": rid, "reason": "test account", "status": "cleared"},
                                                       {"$set": {"status": "restored", "restored_by": who, "restored_at": ts},
                                                        "$push": {"history": {"action": "restored", "by": who, "at": ts, "reason": "no longer a test account"}}})
        return {"ok": True, "is_test": body.is_test}

    return r
