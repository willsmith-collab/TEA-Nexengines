"""Finance flow report: one month at a time — money in / out / held, every ledger row by category,
a 'needs attention' list, and super-admin fixes (void · fix amount/category · move resident · mark reviewed).
Fixes never edit amounts: they post reversing + replacement rows through post_row / reverse_row."""
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .clearinghouse import _enrich as clearinghouse_enrich
from .common import BUCKETS, C, RESIDENTS, TYPES, actor, now, post_row, require_super, resident_or_404, reverse_row
from .obligations import derive as obligation_derive, paid_map

CATS = [
    ("paychecks", "Paychecks", "Earned", "Taken back", "Gross pay reported from residents' paychecks"),
    ("fees", "Program fees", "Charged", "Credited back", "Rent / case management / overhead charged from pay"),
    ("savings", "Savings", "Saved", "Withdrawn", "Residents' protected savings"),
    ("loans", "Loans", "Repaid", "Lent", "Loans given to residents and their repayments"),
    ("penalties", "NCN & penalties", "Cleared", "Charged", "Non-Compliance Notices and other charges"),
    ("accounts", "Cash & rent escrow", "In", "Out", "Cash in hand and rent escrow"),
    ("payouts", "Payouts", "In", "Out", "Session payouts and disbursements"),
    ("archive", "Archive moves", "Returned", "Swept", "Balances moved when a resident is archived or returns"),
]
CAT_KEYS = [c[0] for c in CATS]
BUCKET_CAT = {"payroll": "paychecks", "program_fee": "fees", "overhead": "fees", "savings": "savings", "loan": "loans", "penalty": "penalties",
              "checking": "accounts", "escrow": "accounts", "payout": "payouts"}
HELD = ("savings", "escrow", "checking")
SOURCES = [("paychecks", "Paycheck"), ("penalties", "Penalty / NCN"), ("rent_roll", "Rent roll"), ("program_fees", "Program fee"), ("savings_requests", "Savings request"),
           ("director_credits", "Director credit"), ("fund_requests", "Fund request"), ("session_payouts", "Session payout"), ("payroll", "Payroll run"), ("invoices", "Invoice")]
LIVE = {"excluded_from_balance": {"$ne": True}}
_TYPE_HOME = {"loan_taken": "loan", "loan_repaid": "loan", "savings_deposit": "savings", "savings_withdrawal": "savings", "penalty": "penalty", "paycheck_split": "payroll"}


def cat_of(t: dict) -> str:
    return "archive" if t["type"].startswith("archive_") else BUCKET_CAT.get(t["bucket"], "accounts")


def month_range(month: str) -> tuple:
    try:
        y, m = (int(x) for x in month.split("-"))
        start = date(y, m, 1)
    except ValueError:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM") from None
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _in_month(month: str) -> dict:
    f, t = month_range(month)
    return {"$gte": f, "$lte": f"{t}T23:59:59.999999+00:00"}


def _r(v) -> float:
    return round(v or 0, 2)


class ReasonIn(BaseModel):
    reason: str


class FixIn(BaseModel):
    reason: str
    amount: Optional[float] = None
    type: Optional[str] = None
    bucket: Optional[str] = None


class MoveIn(BaseModel):
    reason: str
    resident_id: str


class ReviewIn(BaseModel):
    key: str
    note: str = ""


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow", tags=["finance-flow"])
    T = db[C["transactions"]]

    def sup(user):
        require_super(user, "use the finance report")

    async def names(ids) -> dict:
        return {x["id"]: {"name": f"{x.get('first_name', '')} {x.get('last_name', '')}".strip(), "status": x.get("status"), "archived_at": x.get("archived_at")}
                async for x in db[RESIDENTS].find({"id": {"$in": list({i for i in ids if i})}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1, "archived_at": 1})}

    async def held_at(end: str) -> dict:
        out = {}
        async for g in T.aggregate([{"$match": {**LIVE, "bucket": {"$in": [*HELD, "loan"]}, "created_at": {"$lte": f"{end}T23:59:59.999999+00:00"}}},
                                    {"$group": {"_id": "$bucket", "s": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]):
            out[g["_id"]] = _r(g["s"])
        return out

    async def month_cats(month: str) -> dict:
        agg = {k: {"in": 0.0, "out": 0.0, "count": 0} for k in CAT_KEYS}
        async for t in T.find({**LIVE, "created_at": _in_month(month), "voided": {"$ne": True}, "void_of": None}, {"_id": 0, "type": 1, "bucket": 1, "amount": 1, "direction": 1}):
            g = agg[cat_of(t)]
            g["in" if t["direction"] == "credit" else "out"] += t["amount"]
            g["count"] += 1
        return agg

    def summary(agg: dict) -> dict:
        money_in = agg["paychecks"]["in"] - agg["paychecks"]["out"] + agg["accounts"]["in"] + agg["loans"]["in"]
        money_out = agg["loans"]["out"] + agg["savings"]["out"] + agg["accounts"]["out"] + agg["payouts"]["out"]
        return {"in": _r(money_in), "out": _r(money_out)}

    @r.get("/months")
    async def months(user=Depends(get_user)):
        sup(user)
        first = await T.find_one(LIVE, {"_id": 0, "created_at": 1}, sort=[("created_at", 1)])
        start = date.fromisoformat((first or {"created_at": date.today().isoformat()})["created_at"][:10]).replace(day=1)
        out, d, today = [], start, date.today().replace(day=1)
        while d <= today:
            out.append(d.strftime("%Y-%m"))
            d = (d + timedelta(days=32)).replace(day=1)
        return {"months": out}

    @r.get("")
    async def overview(month: str, user=Depends(get_user)):
        sup(user)
        f, t = month_range(month)
        prev = (date.fromisoformat(f) - timedelta(days=1)).strftime("%Y-%m")
        agg, pagg = await month_cats(month), await month_cats(prev)
        held, pheld = await held_at(t), await held_at((date.fromisoformat(f) - timedelta(days=1)).isoformat())
        cats = [{"key": k, "label": lbl, "in_label": il, "out_label": ol, "hint": h, "in": _r(agg[k]["in"]), "out": _r(agg[k]["out"]),
                 "net": _r(agg[k]["in"] - agg[k]["out"]), "count": agg[k]["count"]} for k, lbl, il, ol, h in CATS]
        hsum = lambda h: _r(sum(h.get(b, 0) for b in HELD))  # noqa: E731
        return {"month": month, "date_from": f, "date_to": t, "categories": cats,
                "summary": {**summary(agg), "held": hsum(held), "loans_out": _r(-held.get("loan", 0)), "held_by_bucket": {b: held.get(b, 0) for b in HELD}},
                "previous": {**summary(pagg), "held": hsum(pheld), "loans_out": _r(-pheld.get("loan", 0))},
                "attention": len(await attention_items(month))}

    async def rows_view(rows: list) -> list:
        nm = await names([x["resident_id"] for x in rows])
        return [{**x, "category": cat_of(x), "resident_name": nm.get(x["resident_id"], {}).get("name", "—"), "type_label": TYPES.get(x["type"], x["type"])} for x in rows]

    @r.get("/category/{key}")
    async def category(key: str, month: str, user=Depends(get_user)):
        sup(user)
        if key not in CAT_KEYS:
            raise HTTPException(status_code=404, detail="Unknown category")
        flt = {**LIVE, "created_at": _in_month(month)}
        if key == "archive":
            flt["type"] = {"$regex": "^archive_"}
        else:
            flt["bucket"] = {"$in": [b for b, c in BUCKET_CAT.items() if c == key]}
            flt["type"] = {"$not": {"$regex": "^archive_"}}
        rows = await T.find(flt, {"_id": 0}).sort("created_at", -1).to_list(5000)
        return {"category": key, "month": month, "transactions": await rows_view(rows)}

    async def txn_or_404(tid: str) -> dict:
        t = await T.find_one({"id": tid}, {"_id": 0})
        if not t:
            raise HTTPException(status_code=404, detail="Transaction not found")
        return t

    @r.get("/txn/{tid}")
    async def txn_detail(tid: str, user=Depends(get_user)):
        sup(user)
        t = await txn_or_404(tid)
        source = None
        if t.get("reference_id"):
            for coll, label in SOURCES:
                doc = await db[C[coll]].find_one({"id": t["reference_id"]}, {"_id": 0, "history": 0, "legacy": 0})
                if doc:
                    keep = ("status", "gross_amount", "amount", "amount_due", "employer", "pay_period_start", "pay_period_end", "period_start", "period_end",
                            "penalty_type", "fee_type", "notes", "description", "reason", "split", "issued_at", "created_at", "invoice_number", "total_amount")
                    source = {"collection": coll, "label": label, "id": doc["id"], **{k: doc[k] for k in keep if doc.get(k) not in (None, "", {})}}
                    break
        ids = {x for x in (t.get("original_txn_id"), t.get("void_of"), t.get("voided_by_txn"), t.get("corrected_from"), t.get("moved_from")) if x}
        related = await T.find({"$or": [{"id": {"$in": list(ids)}}, {"original_txn_id": tid}, {"void_of": tid}, {"corrected_from": tid}, {"moved_from": tid},
                                        *([{"reference_id": t["reference_id"]}] if t.get("reference_id") else [])], "id": {"$ne": tid}}, {"_id": 0}).sort("created_at", 1).to_list(200)
        res = await db[RESIDENTS].find_one({"id": t["resident_id"]}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1})
        return {"transaction": (await rows_view([t]))[0], "resident": res, "source": source, "related": await rows_view(related),
                "can_fix": not t.get("voided") and not t.get("void_of") and not t.get("excluded_from_balance") and not t["type"].startswith("archive_"),
                "types": TYPES, "buckets": list(BUCKETS)}

    async def fixable(tid: str, reason: str) -> tuple:
        t = await txn_or_404(tid)
        reason = (reason or "").strip()
        if len(reason) < 3:
            raise HTTPException(status_code=422, detail="Write a short reason for this fix")
        if t.get("voided"):
            raise HTTPException(status_code=409, detail="This row is already voided")
        if t.get("void_of"):
            raise HTTPException(status_code=409, detail="This is a reversal entry. Open the original entry to fix it")
        if t.get("excluded_from_balance") or t["type"].startswith("archive_"):
            raise HTTPException(status_code=409, detail="This row is a mirror or archive move and can't be fixed here")
        return t, reason

    @r.post("/txn/{tid}/void")
    async def void(tid: str, body: ReasonIn, user=Depends(get_user)):
        sup(user)
        t, reason = await fixable(tid, body.reason)
        row = await reverse_row(db, user, t, reason, f"Void · {t.get('description') or t['type']}")
        return {"ok": True, "reversal": row}

    @r.post("/txn/{tid}/fix")
    async def fix(tid: str, body: FixIn, user=Depends(get_user)):
        sup(user)
        t, reason = await fixable(tid, body.reason)
        amount = round(body.amount, 2) if body.amount is not None else t["amount"]
        typ, bucket = body.type or t["type"], body.bucket or t["bucket"]
        if amount <= 0:
            raise HTTPException(status_code=422, detail="Amount must be more than $0")
        if typ not in TYPES or typ.startswith("archive_") or typ == "correction":
            raise HTTPException(status_code=422, detail="Pick a valid category type")
        if bucket not in BUCKETS:
            raise HTTPException(status_code=422, detail="Pick a valid bucket")
        home = _TYPE_HOME.get(typ)
        if home and body.bucket is None:
            bucket = home
        if home and bucket != home:
            raise HTTPException(status_code=422, detail=f"{TYPES[typ]} entries belong in the {home.replace('_', ' ')} bucket")
        if (amount, typ, bucket) == (t["amount"], t["type"], t["bucket"]):
            raise HTTPException(status_code=422, detail="Nothing changed")
        rev = await reverse_row(db, user, t, reason, f"Fix · reversing {t.get('description') or t['type']}")
        new = await post_row(db, user, resident_id=t["resident_id"], type=typ, bucket=bucket, amount=amount, direction=t["direction"],
                             description=t.get("description") or "", reference_id=t.get("reference_id"), reference_type=t.get("reference_type"),
                             reason=reason, corrected_from=t["id"], **({"staff_id": t["staff_id"]} if t.get("staff_id") else {}))
        return {"ok": True, "reversal": rev, "replacement": new}

    @r.post("/txn/{tid}/move")
    async def move(tid: str, body: MoveIn, user=Depends(get_user)):
        sup(user)
        t, reason = await fixable(tid, body.reason)
        if body.resident_id == t["resident_id"]:
            raise HTTPException(status_code=422, detail="That's the same resident")
        to = await resident_or_404(db, body.resident_id)
        if to.get("status") == "archived":
            raise HTTPException(status_code=422, detail="That resident is archived. Unarchive them first or pick another resident")
        rev = await reverse_row(db, user, t, reason, f"Moved to {to['first_name']} {to['last_name']} · {t.get('description') or t['type']}")
        new = await post_row(db, user, resident_id=to["id"], type=t["type"], bucket=t["bucket"], amount=t["amount"], direction=t["direction"],
                             description=t.get("description") or "", reference_id=t.get("reference_id"), reference_type=t.get("reference_type"),
                             reason=reason, moved_from=t["id"], **({"staff_id": t["staff_id"]} if t.get("staff_id") else {}))
        return {"ok": True, "reversal": rev, "replacement": new}

    # ── Needs attention ──
    async def attention_items(month: str) -> list:
        f, t = month_range(month)
        rng = _in_month(month)
        items = []
        rows = await T.find({**LIVE, "created_at": rng, "voided": {"$ne": True}, "void_of": None, "type": {"$nin": ["correction"]}}, {"_id": 0}).to_list(20000)
        nm = await names([x["resident_id"] for x in rows])
        groups = defaultdict(list)
        for x in rows:
            groups[(x["resident_id"], x["type"], x["bucket"], x["direction"], x["amount"], x["created_at"][:10])].append(x)
        for k, g in groups.items():
            if len(g) > 1:
                items.append({"key": "dup:" + ",".join(sorted(x["id"] for x in g)), "kind": "duplicate", "title": f"Possible duplicate · {len(g)}× ${k[4]:,.2f}",
                              "detail": f"{TYPES.get(k[1], k[1])} on {k[5]} · {g[0].get('description') or ''}".strip(" ·"), "amount": k[4],
                              "resident_id": k[0], "resident_name": nm.get(k[0], {}).get("name", "—"), "txn_ids": [x["id"] for x in g]})
        for x in rows:
            info = nm.get(x["resident_id"], {})
            if info.get("status") == "archived" and not x["type"].startswith("archive_") and (not info.get("archived_at") or x["created_at"] > info["archived_at"]):
                items.append({"key": f"arch:{x['id']}", "kind": "archived", "title": f"Money on an archived resident · ${x['amount']:,.2f}",
                              "detail": f"{TYPES.get(x['type'], x['type'])} · {x.get('description') or ''} · posted {x['created_at'][:10]}", "amount": x["amount"],
                              "resident_id": x["resident_id"], "resident_name": info.get("name", "—"), "txn_ids": [x["id"]]})
        bal = defaultdict(float)
        async for g in T.aggregate([{"$match": {**LIVE, "bucket": {"$in": list(HELD)}, "created_at": {"$lte": f"{t}T23:59:59.999999+00:00"}}},
                                    {"$group": {"_id": {"r": "$resident_id", "b": "$bucket"}, "s": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]):
            if g["s"] < -0.005:
                bal[(g["_id"]["r"], g["_id"]["b"])] = g["s"]
        nb = await names([k[0] for k in bal])
        for (rid, b), v in bal.items():
            items.append({"key": f"neg:{rid}:{b}:{month}", "kind": "negative", "title": f"Balance below $0 · {b} {v:,.2f}", "detail": f"Month-end {b} balance is negative",
                          "amount": _r(v), "resident_id": rid, "resident_name": nb.get(rid, {}).get("name", "—"), "bucket": b})
        async for p in db[C["paychecks"]].find({"status": {"$ne": "voided"}, "legacy_import": {"$ne": True}, "pay_period_end": {"$gte": f, "$lte": t}}, {"_id": 0}):
            s = sum((p.get("split") or {}).values())
            if abs(s - p["gross_amount"]) > 0.01:
                items.append({"key": f"split:{p['id']}", "kind": "split", "title": f"Paycheck split doesn't add up · ${s:,.2f} of ${p['gross_amount']:,.2f}",
                              "detail": f"{p.get('employer') or 'Paycheck'} · week ending {p['pay_period_end']}", "amount": _r(p["gross_amount"] - s),
                              "resident_id": p["resident_id"], "resident_name": (await names([p["resident_id"]])).get(p["resident_id"], {}).get("name", "—"),
                              "source": {"collection": "paychecks", "id": p["id"]}})
        chs = await clearinghouse_enrich(db, await db[C["clearinghouse"]].find({"status": {"$ne": "voided"}, "period_start": {"$lte": t}, "period_end": {"$gte": f}}, {"_id": 0}).to_list(500))
        for c in chs:
            if abs(c.get("total_variance") or 0) > 0.005:
                items.append({"key": f"ch:{c['id']}", "kind": "clearinghouse", "title": f"Clearinghouse mismatch · {c['total_variance']:+,.2f}",
                              "detail": f"{c.get('label') or 'Period'} · expected ${c['total_expected']:,.2f}, received ${c['total_received']:,.2f}",
                              "amount": c["total_variance"], "source": {"collection": "clearinghouse", "id": c["id"]}})
        for coll, ref, ttype, label in (("rent_roll", "rent_roll", "payment", "Rent"), ("program_fees", "program_fee", "fee", "Program fee")):
            recs = await db[C[coll]].find({"period_start": {"$lte": t}, "period_end": {"$gte": f}}, {"_id": 0}).to_list(20000)
            paid = await paid_map(db, ref, ttype, [x["id"] for x in recs])
            over = [x for x in (obligation_derive(x, paid.get(x["id"], 0.0)) for x in recs) if x["status"] == "overdue"]
            no = await names([x["resident_id"] for x in over])
            items += [{"key": f"od:{coll}:{x['id']}", "kind": "overdue", "title": f"{label} overdue · ${x['balance_due']:,.2f}", "detail": f"Period {x['period_start']} → {x['period_end']}",
                       "amount": x["balance_due"], "resident_id": x["resident_id"], "resident_name": no.get(x["resident_id"], {}).get("name", "—"),
                       "source": {"collection": coll, "id": x["id"]}} for x in over]
        today = date.today()
        async for i in db[C["invoices"]].find({"status": {"$in": ["submitted", "approved"]}, "invoice_date": {"$lte": t}}, {"_id": 0}):
            days = (today - date.fromisoformat((i.get("submitted_at") or i["invoice_date"])[:10])).days
            if days > 30:
                items.append({"key": f"inv:{i['id']}", "kind": "overdue", "title": f"Invoice {i['invoice_number']} unpaid {days} days",
                              "detail": f"Balance due ${i['total_amount'] - i['paid_amount']:,.2f}", "amount": _r(i["total_amount"] - i["paid_amount"]),
                              "source": {"collection": "invoices", "id": i["id"]}})
        reviewed = set(await db.fin_flow_reviews.distinct("key", {"key": {"$in": [x["key"] for x in items]}}))
        return [x for x in items if x["key"] not in reviewed]

    @r.get("/attention")
    async def attention(month: str, user=Depends(get_user)):
        sup(user)
        items = await attention_items(month)
        order = {"duplicate": 0, "split": 1, "negative": 2, "archived": 3, "clearinghouse": 4, "overdue": 5}
        return {"month": month, "items": sorted(items, key=lambda x: (order[x["kind"]], -abs(x.get("amount") or 0)))}

    @r.post("/review")
    async def review(body: ReviewIn, user=Depends(get_user)):
        sup(user)
        await db.fin_flow_reviews.update_one({"key": body.key}, {"$set": {"key": body.key, "note": body.note.strip(), "by": actor(user), "at": now()}}, upsert=True)
        return {"ok": True}

    return r
