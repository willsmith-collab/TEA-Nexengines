"""Edit a whole paycheck's split from any of its ledger lines (super admin). Overwrites the check's placement lines in
place (same spot in history) in one step, rolling back on failure. Tithe comes out of Cash in Hand. Payroll memo,
agency overhead and correction lines are never touched."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, actor, derive_balances, now, post_row, require_super
from .row_admin import rebuild_balances

PLACE = {"case_management": "program_fee", "rent": "escrow", "loan": "loan", "savings": "savings", "checking": "checking"}
CHECK_TYPES = ("fin_paychecks", "legacy:paycheck_backfill")
STD = {"case_management": 125.0, "rent": 175.0}


async def _check(db, txn_id: str) -> dict:
    t = await db[C["transactions"]].find_one({"id": txn_id}, {"_id": 0})
    if not t or t.get("reference_type") not in CHECK_TYPES or not t.get("reference_id"):
        raise HTTPException(status_code=404, detail="This line isn't part of a paycheck")
    pid = t["reference_id"]
    pc = await db[C["paychecks"]].find_one({"id": pid}, {"_id": 0}) or {}
    if pc.get("status") == "voided" or t.get("voided"):
        raise HTTPException(status_code=409, detail="This paycheck was voided — its split can't be edited")
    rows = await db[C["transactions"]].find({"reference_id": pid, "reference_type": {"$in": list(CHECK_TYPES)}}, {"_id": 0}).sort("created_at", 1).to_list(200)
    live = [x for x in rows if not x.get("excluded_from_balance") and not x.get("voided") and x.get("bucket") in PLACE.values()]
    split = {k: round(sum(x["amount"] * (1 if x.get("direction") == "credit" else -1) for x in live if x["bucket"] == b and x.get("type") != "tithe"), 2) for k, b in PLACE.items()}
    tithe = round(sum(x["amount"] for x in live if x.get("type") == "tithe"), 2)
    split["checking"] = round(split["checking"] - tithe, 2)  # net Cash in Hand; tithe is listed on its own
    gross = next((x["amount"] for x in rows if x.get("bucket") == "payroll" and not x.get("excluded_from_balance")), pc.get("gross_amount"))
    over = next((x["amount"] for x in rows if x.get("bucket") == "overhead" and not x.get("excluded_from_balance")), 0)
    matched = await db[C["transactions"]].count_documents({"reference_id": pid, "reference_type": "paycheck_correction", "description": {"$regex": "Matched to uploaded statement", "$options": "i"}})
    return {"paycheck_id": pid, "resident_id": t["resident_id"], "employer": pc.get("employer") or (t.get("description") or "").split(" · ")[-1],
            "pay_period_start": pc.get("pay_period_start"), "pay_period_end": pc.get("pay_period_end"), "gross": gross, "agency_overhead": over,
            "paid": round(sum(split.values()) + tithe, 2), "split": split, "tithe": tithe, "archived": not live and any(x.get("bucket") in PLACE.values() for x in rows),
            "line_ids": [x["id"] for x in live], "matched_statement": matched > 0, "edited_at": pc.get("split_edited_at")}


class ResplitIn(BaseModel):
    split: dict
    loan_payoff: float = Field(0, ge=0)
    tithe: float = Field(0, ge=0)
    note: str = ""


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/paycheck-lines", tags=["finance-engine"])

    @r.get("/{txn_id}")
    async def get(txn_id: str, user=Depends(get_user)):
        require_super(user, "edit a paycheck split")
        d = await _check(db, txn_id)
        b = (await derive_balances(d["resident_id"], db)) or {}
        d["loan_owed_now"] = round(max(-(b.get("loan") or 0), 0) + d["split"]["loan"], 2)  # owed before this check's own loan payment
        return d

    @r.post("/{txn_id}/resplit")
    async def resplit(txn_id: str, body: ResplitIn, user=Depends(get_user)):
        require_super(user, "edit a paycheck split")
        d = await _check(db, txn_id)
        if d["archived"]:
            raise HTTPException(status_code=409, detail="This check is archived — restore it first")
        new = {k: round(float(body.split.get(k) or 0), 2) for k in PLACE}
        if any(v < 0 for v in new.values()):
            raise HTTPException(status_code=422, detail="No negative amounts")
        total = round(sum(new.values()) + body.loan_payoff + body.tithe, 2)
        if total != d["paid"]:
            raise HTTPException(status_code=422, detail=f"Left to place must be $0.00 (placed ${total:,.2f} of ${d['paid']:,.2f})")
        b = (await derive_balances(d["resident_id"], db)) or {}
        owed = round(max(-(b.get("loan") or 0), 0) + d["split"]["loan"], 2)
        if new["loan"] + body.loan_payoff > owed + 0.004:
            raise HTTPException(status_code=422, detail=f"Line of Credit + loan payoff can't be more than the ${owed:,.2f} owed")
        short = [k for k, v in STD.items() if new[k] < v - 0.004]
        if short and len(re.findall(r"[A-Za-z]", body.note)) < 5:
            raise HTTPException(status_code=422, detail="Case management or rent is below the standard — add a note of at least 5 letters")
        who, ts = actor(user), now()
        txc = db[C["transactions"]]
        old = await txc.find({"id": {"$in": d["line_ids"]}}, {"_id": 0}).to_list(200)
        at = min((x["created_at"] for x in old), default=ts)
        posted = []
        try:
            await txc.delete_many({"id": {"$in": d["line_ids"]}})
            desc = f"{d['employer'] or 'Paycheck'} · {{}} · {d['pay_period_start']}→{d['pay_period_end']}"
            common = {"reference_id": d["paycheck_id"], "reference_type": "fin_paychecks", "created_at": at, "edited_at": ts, "edited_by": who}
            for k, bkt in PLACE.items():
                amt = new[k] + (body.loan_payoff if k == "loan" else 0) + (body.tithe if k == "checking" else 0)
                if amt > 0:
                    row = await post_row(db, user, resident_id=d["resident_id"], type="loan_repaid" if k == "loan" else "paycheck_split", bucket=bkt, amount=round(amt, 2),
                                         direction="credit", description=desc.format(k.replace("_", " ")), **common, **({"paycheck_id": d["paycheck_id"]} if k == "loan" else {}))
                    posted.append(row["id"])
            if body.tithe > 0:  # tithe is paid out of Cash in Hand: money out, never rent / CM
                row = await post_row(db, user, resident_id=d["resident_id"], type="tithe", bucket="checking", amount=round(body.tithe, 2), direction="debit",
                                     description=desc.format("tithe given"), tag="tithe", **common)
                posted.append(row["id"])
            split = {**new, "loan": round(new["loan"] + body.loan_payoff, 2), "tithe": round(body.tithe, 2)}
            await db[C["paychecks"]].update_one({"id": d["paycheck_id"]}, {"$set": {"split": split, "ledger_txn_ids": posted, "split_edited_at": ts, "split_edited_by": who,
                                                                                    "split_edit_note": body.note}})
            await db.fin_expected_paychecks.update_many({"paycheck_id": d["paycheck_id"]}, {"$set": {"ledger_txn_ids": posted}})
        except Exception:
            await txc.delete_many({"id": {"$in": posted}})
            if old:
                await txc.insert_many([dict(x) for x in old])
            await rebuild_balances(db, d["resident_id"])
            raise
        await rebuild_balances(db, d["resident_id"])
        return {"ok": True, "new_lines": posted, "check": await _check(db, posted[0]) if posted else None}

    return r
