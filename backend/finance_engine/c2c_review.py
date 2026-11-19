"""NCN board Staff Review: staff tick a pill to mark it reviewed (green) for the current program week. Checks overrule the pill colour and
block the automatic $10 NCN for that pill. The week runs Sat→Fri (ET), so every check clears by itself at Friday midnight going into Saturday."""
from datetime import datetime, timedelta

from fastapi import HTTPException

from .c2c_compliance import ET

REVIEW = "fin_c2c_reviews"
PILLS = ("employed", "schedule", "paycheck", "rent_pact", "loc", "checkin", "session", "documents", "baseline", "ncn", "portal")


def week_start() -> str:
    d = datetime.now(ET).date()
    return (d - timedelta(days=(d.weekday() - 5) % 7)).isoformat()  # this week's Saturday


async def overrides(db, rids: list) -> dict:
    """{rid: {pill: {by, at}}} for this week only."""
    out: dict = {}
    async for x in db[REVIEW].find({"resident_id": {"$in": rids}, "week": week_start(), "removed_at": None}, {"_id": 0}):
        out.setdefault(x["resident_id"], {})[x["pill"]] = {"by": x["by"], "at": x["at"]}
    return out


async def set_review(db, user: dict, rid: str, pill: str, checked: bool) -> dict:
    if user.get("role") not in ("staff", "super_admin"):
        raise HTTPException(status_code=403, detail="Only people listed as Staff can review pills")
    if pill not in PILLS:
        raise HTTPException(status_code=422, detail="Unknown pill")
    if not await db["re_residents"].find_one({"id": rid}, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Resident not found")
    q = {"resident_id": rid, "week": week_start(), "pill": pill}
    who, ts = {"id": user.get("id"), "name": user.get("name") or user.get("email")}, datetime.now(ET).isoformat()
    if checked:
        await db[REVIEW].update_one({**q, "removed_at": None}, {"$setOnInsert": {**q, "by": who, "at": ts, "removed_at": None}}, upsert=True)
    else:  # kept as a record of who unticked it
        await db[REVIEW].update_many({**q, "removed_at": None}, {"$set": {"removed_at": ts, "removed_by": who}})
    return (await overrides(db, [rid])).get(rid, {})
