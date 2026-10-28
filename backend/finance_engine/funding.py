"""Funding status for Rent (escrow) and Case Management (program_fee) ledger rows: received | pending_employer | not_applicable.
Append-only fin_funding_events (latest event = current status); the ledger itself is never edited."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, RESIDENTS, actor, new_id, now

EVENTS = "fin_funding_events"
BUCKETS = ("escrow", "program_fee")
STATUSES = ("received", "pending_employer", "not_applicable")
NA_TYPES = {"advance", "penalty", "ncn", "deferral", "charge", "correction_charge"}


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


async def latest(db, txn_ids: list | None = None, extra: dict | None = None) -> dict:
    """txn_id → latest event."""
    m = {**({"txn_id": {"$in": txn_ids}} if txn_ids is not None else {}), **(extra or {})}
    return {e["_id"]: e["e"] async for e in db[EVENTS].aggregate([{"$match": m}, {"$sort": {"changed_at": -1}}, {"$group": {"_id": "$txn_id", "e": {"$first": "$$ROOT"}}},
                                                                   {"$project": {"e._id": 0}}])}


async def _invoices(db, rid: str) -> list:
    lines = await db["fin_invoice_lines"].find({"resident_id": rid}, {"_id": 0, "id": 1, "invoice_id": 1, "line_pay": 1}).to_list(2000)
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines})}, "flow": "receivable", "voided": {"$ne": True}, "status": {"$ne": "voided"}},
                                                              {"_id": 0, "id": 1, "status": 1, "period_start": 1, "period_end": 1, "invoice_date": 1, "invoice_number": 1, "total_amount": 1, "paid_amount": 1})}
    return [{**inv[x["invoice_id"]], "line_id": x["id"]} for x in lines if x["invoice_id"] in inv]


def classify(pc: dict, invs: list, pin: str | None) -> tuple:
    """(status, invoice, reason) for one paycheck's rent/CM rows."""
    pe = _d(pc.get("pay_period_end"))

    def gap(i):
        a, z = _d(i.get("period_start")) or _d(i.get("period_end")), _d(i.get("period_end")) or _d(i.get("invoice_date"))
        return 0 if a and z and a <= pe <= z else min(abs((pe - a).days) if a else 99, abs((pe - z).days) if z else 99)

    near = sorted((i for i in invs if pe and gap(i) <= 6), key=gap)
    hit = near[0] if near else next((i for i in sorted(invs, key=lambda z: z.get("period_end") or "")
                                     if i["status"] != "paid" and pe and _d(i.get("period_end")) and pe <= _d(i["period_end"]) <= pe + timedelta(days=14)), None)
    if hit:
        return ("received", hit, "invoice paid") if hit["status"] == "paid" else ("pending_employer", hit, "employer invoice not paid yet")
    if pc.get("vendor_status") == "waiting":
        return "pending_employer", None, "vendor check not received"
    if pin == "invoiced":
        return "pending_employer", None, "invoiced pay source · no invoice yet"
    return ("received", None, "verified self-log") if pc.get("status") == "verified" else ("pending_employer", None, "needs review")


async def plan_resident(db, rid: str) -> list:
    """[(txn, status, invoice_id, invoice_line_id, reason)] for every rent/CM row of one resident."""
    rows = await db[C["transactions"]].find({"resident_id": rid, "bucket": {"$in": list(BUCKETS)}}, {"_id": 0}).sort("created_at", 1).to_list(20000)
    if not rows:
        return []
    invs = await _invoices(db, rid)
    pin = (await db["fin_pay_source_pins"].find_one({"resident_id": rid}, {"_id": 0, "mode": 1}) or {}).get("mode")
    pcs = {p["id"]: p async for p in db[C["paychecks"]].find({"id": {"$in": list({t.get("reference_id") for t in rows if t.get("reference_type") == "fin_paychecks"})}}, {"_id": 0})}
    out, by_id, cover = [], {}, {}
    for t in rows:
        if t.get("void_of") and t["void_of"] in by_id:
            o = by_id[t["void_of"]]
            out.append((t, o[1], o[2], o[3], "mirrors the row it cancels"))
        elif t.get("legacy_import") or t.get("legacy"):
            out.append((t, "received", None, None, "legacy"))
        elif t["direction"] != "credit" or (t.get("type") or "") in NA_TYPES:
            out.append((t, "not_applicable", None, None, "not a rent or case management collection"))
        elif t.get("reference_type") == "fin_paychecks" and t.get("reference_id") in pcs:
            st, inv, why = classify(pcs[t["reference_id"]], invs, pin)
            if inv:
                cover.setdefault(inv["id"], (inv, []))[1].append(len(out))
            out.append((t, st, inv and inv["id"], inv and inv["line_id"], why))
        elif t.get("reference_type") in ("fin_invoices", "invoices") or t.get("type") == "payment":
            out.append((t, "received", t.get("reference_id"), None, "invoice payment"))
        else:
            out.append((t, "received", None, None, "cash in hand / staff move"))
        by_id[t["id"]] = out[-1]
    for inv, idx in cover.values():  # partial pay: the paid amount covers case management first, then rent
        if inv["status"] == "paid":
            continue
        left = inv.get("paid_amount") or 0
        for i in sorted(idx, key=lambda j: (out[j][0]["bucket"] != "program_fee", out[j][0]["created_at"])):
            t = out[i][0]
            if left + 0.005 >= t["amount"]:
                left -= t["amount"]
                out[i] = (t, "received", out[i][2], out[i][3], "invoice partly paid · covered")
    return out


async def evaluate(db, user: dict | None, rid: str, reason: str, protect_received: bool = True, write: bool = True) -> dict:
    """Append events where the planned status differs from the latest; idempotent. protect_received: never downgrade 'received'."""
    plan = await plan_resident(db, rid)
    cur = await latest(db, [p[0]["id"] for p in plan])
    who, ts, changed = actor(user) if user else {"id": None, "name": "System"}, now(), []
    eff = {}
    for i, (t, st, iid, lid, why) in enumerate(plan):
        e, o = cur.get(t["id"]) or {}, eff.get(t.get("void_of"))
        if e.get("override"):  # a super admin's decision is never replaced automatically
            plan[i] = (t, e["status"], e.get("invoice_id"), e.get("invoice_line_id"), "decided by super admin")
        elif o and o[4] == "decided by super admin":
            plan[i] = (t, o[1], o[2], o[3], "mirrors the row it cancels")
        eff[t["id"]] = plan[i]
    for t, st, iid, lid, why in plan:
        e = cur.get(t["id"]) or {}
        was = e.get("status")
        if e.get("override"):
            continue
        if was == st or (protect_received and was == "received" and st != "received"):
            continue
        changed.append({"id": new_id(), "txn_id": t["id"], "resident_id": rid, "bucket": t["bucket"], "amount": t["amount"], "reference_id": t.get("reference_id"),
                        "status": st, "from": was, "invoice_id": iid, "invoice_line_id": lid, "changed_at": ts, "changed_by": who, "reason": f"{reason} · {why}"})
    if write and changed:
        await db[EVENTS].insert_many([dict(c) for c in changed])
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "funding_status", "by": who, "at": ts, "resident_id": rid, "reason": reason, "rows": len(changed)})
    return {"plan": plan, "changed": changed}


async def evaluate_invoice(db, user: dict, iid: str, reason: str) -> int:
    rids = await db["fin_invoice_lines"].distinct("resident_id", {"invoice_id": iid, "resident_id": {"$ne": None}})
    return sum([len((await evaluate(db, user, r, reason, protect_received=False))["changed"]) for r in rids])


async def pending_paychecks(db, rid: str | None = None) -> set:
    """Paycheck ids whose rent/CM rows are currently awaiting the employer."""
    cur = await latest(db, None, {"resident_id": rid} if rid else None)
    return {e["reference_id"] for e in cur.values() if e["status"] == "pending_employer" and e.get("reference_id")}


class OverrideIn(BaseModel):
    txn_id: str
    status: str
    note: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/funding", tags=["finance-funding"])

    def sa(user):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can do this")

    async def _all(write: bool, user):
        rids = await db[C["transactions"]].distinct("resident_id", {"bucket": {"$in": list(BUCKETS)}, "resident_id": {"$ne": None}})
        names = {x["id"]: x.get("name") or " ".join(filter(None, [x.get("first_name"), x.get("last_name")])) async for x in db[RESIDENTS].find({"id": {"$in": rids}}, {"_id": 0, "id": 1, "name": 1, "first_name": 1, "last_name": 1})}
        tot, review, changed = {s: {"rows": 0, "amount": 0.0} for s in STATUSES}, [], 0
        for rid in rids:
            res = await evaluate(db, user, rid, "backfill", protect_received=False, write=write)
            changed += len(res["changed"])
            for t, st, iid, _lid, why in res["plan"]:
                sign = 1 if t["direction"] == "credit" else -1
                tot[st]["rows"] += 1
                tot[st]["amount"] = round(tot[st]["amount"] + sign * t["amount"], 2)
                if "needs review" in why or "unassigned" in why:
                    review.append({"txn_id": t["id"], "resident_id": rid, "resident": names.get(rid) or "—", "bucket": t["bucket"], "amount": t["amount"], "created_at": t["created_at"], "reason": why, "invoice_id": iid})
        return {"totals": tot, "needs_review": review[:500], "needs_review_count": len(review), "would_change" if not write else "changed": changed}

    @r.get("/backfill")
    async def dry_run(user=Depends(get_user)):
        sa(user)
        return {"dry_run": True, "done": bool(await db.sys_migrations.find_one({"key": "funding_backfill_v1"})), **await _all(False, user)}

    @r.post("/backfill")
    async def backfill(user=Depends(get_user)):
        sa(user)
        out = await _all(True, user)
        await db.sys_migrations.update_one({"key": "funding_backfill_v1"}, {"$set": {"key": "funding_backfill_v1", "at": now(), "by": actor(user)}}, upsert=True)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "funding_backfill", "by": actor(user), "at": now(), "changed": out["changed"]})
        return out

    @r.post("/override")
    async def override(body: OverrideIn, user=Depends(get_user)):
        sa(user)
        if body.status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(STATUSES)}")
        if sum(ch.isalpha() for ch in body.note) < 5:
            raise HTTPException(status_code=422, detail="Add a note of at least 5 letters")
        t = await db[C["transactions"]].find_one({"id": body.txn_id, "bucket": {"$in": list(BUCKETS)}}, {"_id": 0})
        if not t:
            raise HTTPException(status_code=404, detail="Rent or case management row not found")
        was = (await latest(db, [t["id"]])).get(t["id"], {})
        ev = {"id": new_id(), "txn_id": t["id"], "resident_id": t["resident_id"], "bucket": t["bucket"], "amount": t["amount"], "reference_id": t.get("reference_id"), "status": body.status,
              "from": was.get("status"), "invoice_id": was.get("invoice_id"), "invoice_line_id": was.get("invoice_line_id"), "changed_at": now(), "changed_by": actor(user),
              "reason": f"manual override · {body.note.strip()}", "override": True}
        await db[EVENTS].insert_one(dict(ev))
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "funding_override", "by": actor(user), "at": now(), "txn_id": t["id"], "from": was.get("status"), "to": body.status, "note": body.note.strip()})
        ev.pop("_id", None)
        return ev

    @r.get("/rows/{rid}")
    async def rows(rid: str, user=Depends(get_user)):
        if user.get("role") == "partner_user":
            raise HTTPException(status_code=403, detail="Not available for partner accounts")
        cur = await latest(db, None, {"resident_id": rid})
        return {"rows": sorted(cur.values(), key=lambda e: e["changed_at"], reverse=True)}

    return r
