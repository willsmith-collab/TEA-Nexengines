"""Super admin 'Remove — correction' on any bank / Petty Cash register line: the line (with its reversal and, for one event, its sibling
lines on the other account) comes off the register, balances are rebuilt, and the record it came from is undone (owner's call, Nov 2026)."""
import uuid

from fastapi import HTTPException

from .cash_ledger import REG, _now, rebalance

PC_KINDS = ("check_deposit", "cash_back", "cash_receipt", "payroll_float")
FIXED = ("opening_balance", "imprest_open")


def _base(k: str) -> str:
    return k[: -len("_reversal")] if k.endswith("_reversal") else k


async def _undo_paycheck(db, pid: str, user: dict, note: str) -> str:
    from .common import C, history_entry, now, post_row  # noqa: PLC0415
    from .paychecks import truth  # noqa: PLC0415
    pc = await db[C["paychecks"]].find_one({"id": pid}, {"_id": 0})
    if not pc:
        return "no paycheck on file"
    if pc.get("status") != "verified":
        return f"paycheck was already {pc.get('status')}"
    if not (await db[C["paychecks"]].update_one({"id": pid, "status": "verified"}, {"$set": {"status": "pending_verification", "verified_by": None, "verified_at": None, "updated_at": now()},
                                                                                   "$push": {"history": history_entry(user, "verified", "pending_verification", note)}})).modified_count:
        raise HTTPException(status_code=409, detail="The paycheck changed — reload and try again")
    ors = [{"id": {"$in": pc.get("ledger_txn_ids") or []}}, {"reference_id": pid}]
    if (pc.get("legacy") or {}).get("source_id"):
        ors.append({"legacy.linked_paycheck_id": pc["legacy"]["source_id"]})
    for t in await db[C["transactions"]].find({"resident_id": pc["resident_id"], "$or": ors, "excluded_from_balance": {"$ne": True}, "voided": {"$ne": True}, "void_of": None}, {"_id": 0}).to_list(200):
        row = await post_row(db, user, resident_id=t["resident_id"], type="correction", bucket=t["bucket"], amount=t["amount"], direction="credit" if t["direction"] == "debit" else "debit",
                             description=f"Paycheck un-approved · {pc['pay_period_end']} · {note}", reference_id=pid, reference_type="paycheck_correction", reason=note,
                             original_txn_id=t["id"], void_of=t["id"])
        await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": row["id"]}})
    await db.fin_expected_paychecks.update_many({"paycheck_id": pid, "status": "posted"}, {"$set": {"status": "expected", "locked_at": None, "reopened_at": now()},
                                                                                          "$unset": {"paycheck_id": 1, "ledger_txn_ids": 1, "posted_amount": 1, "posted_at": 1}})
    await truth(db, pc["resident_id"])
    return "paycheck set back to waiting for approval"


async def _undo_bill(db, bid: str, user: dict, note: str) -> str:
    b = await db.bills.find_one({"id": bid}, {"_id": 0})
    if not b or b.get("status") != "paid":
        return "bill was not marked paid"
    await db.bills.update_one({"id": bid}, {"$set": {"status": "pending", "auto_paid": False, "updated_at": _now(), "unpaid_at": _now(), "unpaid_by": user.get("email"), "unpaid_reason": note},
                                            "$unset": {"paid_at": "", "paid_by": "", "paid_from_account_id": "", "reference": "", "transaction_id": ""}})
    await db.fin_bank_transactions.update_many({"bill_id": bid, "removed": {"$ne": True}}, {"$set": {"removed": True, "removed_reason": note, "removed_at": _now()}})
    if b.get("document_id"):
        await db.documents.update_one({"id": b["document_id"]}, {"$set": {"invoice_status": "unpaid", "invoice_status_updated_at": _now(), "invoice_status_updated_by": user.get("email")}})
    return "bill marked unpaid"


async def _undo_invoice_payment(db, ref: str, user: dict, note: str) -> str:
    from .common import C, actor, now  # noqa: PLC0415
    iid, _, idx = ref.partition(":")
    inv = await db[C["invoices"]].find_one({"id": iid}, {"_id": 0})
    pays = (inv or {}).get("payments") or []
    if not idx.isdigit() or int(idx) >= len(pays) or pays[int(idx)].get("reversed"):
        return "invoice payment already reversed"
    i, p = int(idx), pays[int(idx)]
    if inv["status"] == "voided":
        await db[C["invoices"]].update_one({"id": iid, f"payments.{i}.reversed": {"$ne": True}}, {"$set": {
            "updated_at": now(), f"payments.{i}.reversed": True, f"payments.{i}.reversed_by": actor(user),
            f"payments.{i}.reversed_at": now(), f"payments.{i}.reverse_reason": note}})
        return f"invoice #{inv.get('invoice_number')} was already voided · payment marked reversed"
    if p.get("txn_ids"):
        raise HTTPException(status_code=409, detail="This invoice payment posted resident ledger rows — void the invoice instead")
    paid = round(inv["paid_amount"] - p["amount"], 2)
    status = "approved" if inv["status"] == "paid" and paid < inv["total_amount"] else inv["status"]
    await db[C["invoices"]].update_one({"id": iid, f"payments.{i}.reversed": {"$ne": True}}, {"$set": {
        "paid_amount": paid, "status": status, "updated_at": now(), f"payments.{i}.reversed": True, f"payments.{i}.reversed_by": actor(user),
        f"payments.{i}.reversed_at": now(), f"payments.{i}.reverse_reason": note}})
    from .funding import evaluate_invoice  # noqa: PLC0415
    await evaluate_invoice(db, user, iid, "invoice payment removed from the bank")
    return f"invoice #{inv.get('invoice_number')} payment reversed" + (" · invoice back to approved" if status != inv["status"] else "")


async def _undo_source(db, kind: str, ref: str, user: dict, note: str) -> str:
    if kind in PC_KINDS:
        return await _undo_paycheck(db, ref, user, note)
    if kind == "bill_payment":
        return await _undo_bill(db, ref, user, note)
    if kind in ("employer_payment", "invoice_cash_payment"):
        return await _undo_invoice_payment(db, ref, user, note)
    if kind == "manual_tx":
        await db.fin_bank_transactions.update_one({"id": ref.split("#")[0]}, {"$set": {"removed": True, "removed_reason": note, "removed_at": _now(), "ledger_ref": None}})
        return "transaction removed"
    if kind == "landlord_escrow":
        from .common import actor, now  # noqa: PLC0415
        await db.fin_landlord_escrow.update_one({"id": ref, "voided": {"$ne": True}}, {"$set": {"voided": True, "void_reason": note, "voided_by": actor(user), "voided_at": now()}})
        return "landlord payment voided"
    return "no linked record"


async def remove_entry(db, row_id: str, user: dict, reason: str) -> dict:
    x = await db[REG].find_one({"id": row_id, "archived": {"$ne": True}}, {"_id": 0})
    if not x:
        raise HTTPException(status_code=404, detail="Entry not found or already removed")
    kind = _base(x["kind"])
    if kind in FIXED:
        raise HTTPException(status_code=409, detail="This is the account's verified starting figure — change it with Set opening balance")
    fam = [*PC_KINDS, *[f"{k}_reversal" for k in PC_KINDS]] if kind in PC_KINDS else [kind, f"{kind}_reversal"]
    rows = await db[REG].find({"ref": x["ref"], "kind": {"$in": fam}, "archived": {"$ne": True}}, {"_id": 0}).to_list(20)
    note = f"Removed from the register · {reason}"
    undone = await _undo_source(db, kind, x["ref"], user, note)
    ts, who = _now(), {"id": user.get("id"), "email": user.get("email"), "name": user.get("name")}
    for y in rows:
        if (await db[REG].update_one({"id": y["id"], "archived": {"$ne": True}}, {"$set": {"archived": True, "archived_at": ts, "archive_reason": note, "removed_by": who,
                                                                                         "key": f"{y['key']}|removed|{y['id']}"}})).modified_count:
            await db.bank_accounts.update_one({"id": y["account_id"]}, {"$inc": {"balance": -y["amount"]}, "$set": {"updated_at": ts}})
    for a in {y["account_id"] for y in rows}:
        await rebalance(db, a)
    await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ts, "actor": who, "target_kind": "bank_account", "target_id": x["account_id"], "target_label": x.get("account"),
                                           "action": "register_entry_removed", "changes": {"reason": reason, "undone": undone,
                                                                                            "rows": [{"id": y["id"], "account": y.get("account"), "kind": y["kind"], "amount": y["amount"], "date": y["date"], "memo": y["memo"]} for y in rows]}})
    return {"removed": len(rows), "amount": round(sum(y["amount"] for y in rows if y["account_id"] == x["account_id"]), 2), "undone": undone,
            "accounts": sorted({y.get("account") or y["account_id"] for y in rows})}
