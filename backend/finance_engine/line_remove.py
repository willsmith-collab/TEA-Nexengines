"""Rent / CM line detail and removal from the Finance Report pop-up (super admin). A statement line is taken out of the
report by marking every statement line of the same paycheck (same #reference) as removed — reversible with Restore.
The matching app paycheck, if any, can be archived or deleted at the same time through the statement check's _remove."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, new_id, now, require_super
from .statements import COLL, _remove


class RemoveIn(BaseModel):
    id: str
    reason: str
    paycheck: str = "keep"  # keep | archive | delete


class RestoreIn(BaseModel):
    id: str


def _parse(lid: str) -> tuple:
    m = re.fullmatch(r"stmt:([0-9a-f-]{36}):(\d+)", lid or "")
    if not m:
        raise HTTPException(status_code=422, detail="Only statement lines can be removed here. Open a ledger entry to void it")
    return m.group(1), int(m.group(2))


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/line", tags=["finance-flow"])

    async def _load(lid: str) -> tuple:
        sid, n = _parse(lid)
        st = await db[COLL].find_one({"id": sid}, {"_id": 0})
        line = st and next((x for x in st["lines"] if x["n"] == n), None)
        if not line:
            raise HTTPException(status_code=404, detail="That statement line is gone. Reload the list")
        ref = (line.get("reference") or "").upper()
        group = [x for x in st["lines"] if ref and (x.get("reference") or "").upper() == ref] if ref else [line]
        return st, line, group

    async def _paycheck(ref: str) -> Optional[dict]:
        if not ref:
            return None
        lo = ref.lower()
        return await db[C["paychecks"]].find_one({"$or": [{"statement_ref": ref}, {"id": {"$regex": f"^{lo}"}}, {"legacy.source_id": {"$regex": f"^{lo}"}},
                                                          {"legacy.id": {"$regex": f"^{lo}"}}]},
                                                 {"_id": 0, "id": 1, "employer": 1, "gross_amount": 1, "pay_period_start": 1, "pay_period_end": 1, "status": 1,
                                                  "archived": 1, "invoice_id": 1, "self_reported_by": 1, "created_at": 1})

    @r.get("")
    async def detail(id: str, user=Depends(get_user)):
        require_super(user, "open a statement line")
        st, line, group = await _load(id)
        pc = await _paycheck((line.get("reference") or "").upper())
        return {"id": id, "statement": {"id": st["id"], "month": st["header"]["month"], "locked": bool(st.get("locked")), "filename": st.get("filename")},
                "line": line, "group": [{k: x.get(k) for k in ("n", "kind", "category", "amount", "date_moved", "date_earned", "removed")} for x in group],
                "paycheck": pc}

    @r.post("/remove")
    async def remove(body: RemoveIn, user=Depends(get_user)):
        require_super(user, "remove a rent or case management line")
        reason = (body.reason or "").strip()
        if len(reason) < 3:
            raise HTTPException(status_code=422, detail="Write a short reason (for example: duplicate of the employer paycheck)")
        if body.paycheck not in ("keep", "archive", "delete"):
            raise HTTPException(status_code=422, detail="paycheck must be keep, archive or delete")
        st, line, group = await _load(body.id)
        if line.get("removed"):
            raise HTTPException(status_code=409, detail="This line is already removed")
        ns = {x["n"] for x in group}
        mark = {"at": now(), "by": actor(user), "reason": reason}
        for x in st["lines"]:
            if x["n"] in ns:
                x["removed"] = mark
        await db[COLL].update_one({"id": st["id"]}, {"$set": {"lines": st["lines"]}, "$push": {"log": {"action": "remove_lines", "lines": sorted(ns), "note": reason, "by": actor(user), "at": now(),
                                                                                                         "via": "finance_report"}}})
        pc = await _paycheck((line.get("reference") or "").upper()) if body.paycheck != "keep" else None
        if pc:
            await _remove(db, user, {"app": {"kind": "paychecks", "id": pc["id"]}}, body.paycheck, reason)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "finance_report_remove_line", "by": actor(user), "at": now(),
                                           "statement_id": st["id"], "lines": sorted(ns), "reference": line.get("reference"), "reason": reason,
                                           "paycheck": {"id": pc["id"], "action": body.paycheck} if pc else None})
        return {"ok": True, "removed_lines": sorted(ns), "paycheck": {"id": pc["id"], "action": body.paycheck} if pc else None, "can_restore": body.paycheck != "delete" or not pc}

    @r.post("/restore")
    async def restore(body: RestoreIn, user=Depends(get_user)):
        require_super(user, "restore a removed line")
        st, line, group = await _load(body.id)
        ns = {x["n"] for x in group}
        for x in st["lines"]:
            if x["n"] in ns:
                x.pop("removed", None)
        await db[COLL].update_one({"id": st["id"]}, {"$set": {"lines": st["lines"]}, "$push": {"log": {"action": "restore_lines", "lines": sorted(ns), "by": actor(user), "at": now(),
                                                                                                         "via": "finance_report"}}})
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "finance_report_restore_line", "by": actor(user), "at": now(), "statement_id": st["id"], "lines": sorted(ns)})
        return {"ok": True, "restored_lines": sorted(ns)}

    return r
