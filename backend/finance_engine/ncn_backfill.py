"""One-time, approved for Amber Furr only: book the $10 restitution for each NCN that says 'restitution posted' but never
reached the ledger (dated on the NCN's own day), and move her waiting $20 demerit onto the line of credit on its own date."""
from .common import C, post_row
from .loans import pending_q, straight_to_loc

RESIDENTS = ("1cfca123-2931-4e58-aa8c-b5077754e48f",)
SYS = {"id": None, "name": "System · NCN restitution backfill"}
NCN = 10.0


async def run(db) -> dict:
    n = {"ncn": 0, "penalties": 0}
    for rid in RESIDENTS:
        async for x in db.re_conduct_ledger.find({"resident_id": rid, "voided": {"$ne": True}, "notes": {"$regex": "restitution posted"}}, {"_id": 0}):
            if await db[C["transactions"]].find_one({"resident_id": rid, "reference_type": "ncn_restitution", "reference_id": x["id"]}, {"_id": 1}):
                continue
            await post_row(db, SYS, resident_id=rid, type="loan_taken", bucket="loan", amount=NCN, direction="debit",
                           description=f"NCN · ${NCN:,.0f} restitution · {x.get('infraction_label') or 'Non Compliance Notice'} · {x['incident_at'][:10]}",
                           reason="NCN restitution never booked", reference_id=x["id"], reference_type="ncn_restitution", created_at=x["incident_at"])
            n["ncn"] += 1
        async for t in db[C["transactions"]].find({**pending_q(rid), "reference_type": "fin_penalties"}, {"_id": 0}):
            await straight_to_loc(db, SYS, t, "Penalty onto line of credit (approved)")
            n["penalties"] += 1
    return n


async def startup(db) -> None:
    key = "ncn_backfill_amber_v1"
    if not await db.sys_migrations.find_one({"key": key}):
        await db.sys_migrations.insert_one({"key": key, **(await run(db))})
