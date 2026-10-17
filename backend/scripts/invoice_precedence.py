"""Invoice paychecks win: for every paycheck backed by a labor invoice that exists and isn't voided, any other
(hand-entered / employer / timecard) paycheck for the same resident and work week is a duplicate.
Dry run by default: python -m scripts.invoice_precedence [--apply]"""
import asyncio
import os
import sys
from datetime import date

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
D = lambda v: date.fromisoformat(str(v)[:10])  # noqa: E731


def overlap(a0, a1, b0, b1) -> int:
    return (min(D(a1), D(b1)) - max(D(a0), D(b0))).days + 1


async def find_pairs(db) -> list:
    inv = {i["invoice_number"].upper(): i async for i in db.fin_invoices.find({"status": {"$ne": "voided"}, "archived": {"$ne": True}}, {"_id": 0, "invoice_number": 1, "status": 1})}
    pairs, used = [], set()
    async for p in db.fin_paychecks.find({"source_info.kind": "invoice", "status": {"$ne": "voided"}, "archived": {"$ne": True}}, {"_id": 0}):
        si = p["source_info"]
        if (si.get("invoice_short_id") or "").upper() not in inv:
            continue
        w0, w1 = si.get("work_start") or p["pay_period_start"], si.get("work_end") or p["pay_period_end"]
        async for o in db.fin_paychecks.find({"resident_id": p["resident_id"], "id": {"$ne": p["id"]}, "status": {"$ne": "voided"},
                                              "archived": {"$ne": True}, "source_info.kind": {"$ne": "invoice"}}, {"_id": 0}):
            days = max(overlap(w0, w1, o["pay_period_start"], o["pay_period_end"]), overlap(p["pay_period_start"], p["pay_period_end"], o["pay_period_start"], o["pay_period_end"]))
            if days >= 4 and o["id"] not in used:
                used.add(o["id"])
                pairs.append((p, o, days))
    return pairs


async def main(apply: bool) -> None:
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    names = {r["id"]: f"{r['first_name']} {r['last_name']}" async for r in db.re_residents.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
    pairs = await find_pairs(db)
    for p, o, days in pairs:
        print(f"{names.get(p['resident_id'], p['resident_id'])}: KEEP invoice {p['source_info'].get('invoice_short_id')} {p['pay_period_start']}→{p['pay_period_end']} "
              f"${p['gross_amount']:.2f} [{p['status']}] · ARCHIVE {o.get('source_info', {}).get('kind') or o.get('source')} {o['pay_period_start']}→{o['pay_period_end']} "
              f"${o['gross_amount']:.2f} [{o['status']}] · overlap {days}d")
    print(f"{len(pairs)} duplicate(s); {sum(1 for p, _, _ in pairs if p['status'] != 'verified')} invoice paycheck(s) still need approval")
    if not apply:
        return
    from archive_center import money_out  # noqa: PLC0415
    from resident_engine.common import now  # noqa: PLC0415
    system = {"id": "system", "name": "System · invoice precedence", "email": None}
    for p, o, _ in pairs:
        note = f"Duplicate of invoice {p['source_info'].get('invoice_short_id')} paycheck ({p['pay_period_start']}→{p['pay_period_end']}, ${p['gross_amount']:.2f}). Invoice paychecks take precedence."
        await db.fin_paychecks.update_one({"id": o["id"]}, {"$set": {"archived": True, "archived_at": now(), "archived_by": system, "archive_reason": note}})
        await money_out(db, "paychecks", [o["id"]], system)
    keep_note = "Source of truth: labor invoice — the hand-entered duplicate was archived. Check the split adds up to the gross, then Approve to post it."
    async for p in db.fin_paychecks.find({"source_info.kind": "invoice", "status": "flagged", "notes": {"$regex": "^Likely duplicate"}}, {"_id": 0, "id": 1}):
        await db.fin_paychecks.update_one({"id": p["id"]}, {"$set": {"notes": keep_note}, "$push": {"history": {
            "at": now(), "actor": system, "from_status": "flagged", "to_status": "flagged", "note": "Invoice paychecks take precedence"}}})
    print("applied")


if __name__ == "__main__":
    asyncio.run(main("--apply" in sys.argv))
