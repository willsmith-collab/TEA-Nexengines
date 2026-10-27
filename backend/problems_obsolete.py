"""Problems Inbox · Mark obsolete: a super admin (or a role granted `problems_obsolete`) hides one stale problem for one specific record.
Only a hide flag — never touches money, documents or scores. One doc per problem key with a full clear/restore history; no deletes."""
import hashlib
import uuid
from datetime import datetime, timezone
from typing import List

from fastapi import HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from resident_engine.access import has

COLL = "sys_problem_obsolete"
PERM = "problems_obsolete"
BY_DETAIL = {"agreement_unsigned"}  # resident-level problems tied to a document set: a new set is a fresh problem


class ObsoleteIn(BaseModel):
    problem_id: str
    reason: str = Field(..., max_length=500)


class BulkObsoleteIn(BaseModel):
    problem_ids: List[str] = Field(..., min_length=1, max_length=500)
    reason: str = Field(..., max_length=500)


class RestoreIn(BaseModel):
    key: str


def key_of(p: dict) -> str:
    if p["code"] not in BY_DETAIL:
        return p["id"]
    docs = (p.get("ctx") or {}).get("docs")
    sig = "|".join(docs) if docs else (p.get("detail") or "")
    return f"{p['id']}#{hashlib.sha1(sig.encode()).hexdigest()[:12]}"


def can(user: dict) -> bool:
    return user.get("role") != "partner_user" and has(user, PERM)


def _who(user: dict) -> dict:
    return {"id": user.get("id"), "name": user.get("name") or user.get("email")}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def cleared_keys(db) -> set:
    return set(await db[COLL].distinct("key", {"status": "cleared"}))


async def _audit(db, user: dict, action: str, doc: dict, reason: str = "") -> None:
    await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": _now(), "actor": _who(user), "target_kind": "problem_obsolete",
                                           "target_id": doc["key"], "target_label": f"{doc['snapshot']['title']} · {doc['snapshot'].get('resident_name') or ''}".strip(" ·"),
                                           "action": action, "changes": {"reason": reason} if reason else {}})


def _letters(s: str) -> int:
    return sum(ch.isalpha() for ch in s)


async def clear(db, user: dict, live: list, body: ObsoleteIn) -> dict:
    if not can(user):
        raise HTTPException(status_code=403, detail="Only super admins (or roles granted 'Clear problems as obsolete') can do this")
    reason = body.reason.strip()
    if _letters(reason) < 5:
        raise HTTPException(status_code=422, detail="Reason needs at least 5 letters")
    p = next((x for x in live if x["id"] == body.problem_id), None)
    if not p:
        raise HTTPException(status_code=404, detail="This problem is no longer open")
    key, who, ts = key_of(p), _who(user), _now()
    snap = {k: p.get(k) for k in ("title", "detail", "resident_name", "resident_id", "since")}
    ev = {"action": "cleared", "by": who, "at": ts, "reason": reason}
    try:
        doc = await db[COLL].find_one_and_update(
            {"key": key, "status": {"$ne": "cleared"}},
            {"$set": {"key": key, "problem_id": p["id"], "code": p["code"], "status": "cleared", "reason": reason, "cleared_by": who, "cleared_at": ts,
                      "snapshot": snap, "ctx": p.get("ctx") or {}}, "$push": {"history": ev}},
            upsert=True, return_document=True, projection={"_id": 0})
    except DuplicateKeyError:
        doc = None
    if not doc:
        cur = await db[COLL].find_one({"key": key}, {"_id": 0}) or {}
        if (cur.get("cleared_by") or {}).get("id") == who["id"]:
            return cur  # double click: same admin, already done
        raise HTTPException(status_code=409, detail=f"Already cleared by {(cur.get('cleared_by') or {}).get('name') or 'another admin'}")
    await _audit(db, user, "mark_obsolete", doc, reason)
    return doc


async def clear_many(db, user: dict, live: list, body: BulkObsoleteIn) -> dict:
    """Same rules as one-at-a-time, applied to each ticked problem with one shared reason; bad ones are reported, not fatal."""
    if not can(user):
        raise HTTPException(status_code=403, detail="Only super admins (or roles granted 'Clear problems as obsolete') can do this")
    if _letters(body.reason.strip()) < 5:
        raise HTTPException(status_code=422, detail="Reason needs at least 5 letters")
    cleared, skipped = [], []
    hidden, by_id = await cleared_keys(db), {x["id"]: x for x in live}
    for pid in dict.fromkeys(body.problem_ids):
        if pid in by_id and key_of(by_id[pid]) in hidden:
            skipped.append({"problem_id": pid, "detail": "Already cleared as obsolete"})
            continue
        try:
            await clear(db, user, live, ObsoleteIn(problem_id=pid, reason=body.reason))
            cleared.append(pid)
        except HTTPException as e:
            skipped.append({"problem_id": pid, "detail": e.detail})
    return {"cleared": cleared, "skipped": skipped}


async def restore(db, user: dict, body: RestoreIn) -> dict:
    if not can(user):
        raise HTTPException(status_code=403, detail="Only super admins (or roles granted 'Clear problems as obsolete') can do this")
    who, ts = _who(user), _now()
    doc = await db[COLL].find_one_and_update(
        {"key": body.key, "status": "cleared"},
        {"$set": {"status": "restored", "restored_by": who, "restored_at": ts}, "$push": {"history": {"action": "restored", "by": who, "at": ts}}},
        return_document=True, projection={"_id": 0})
    if not doc:
        cur = await db[COLL].find_one({"key": body.key}, {"_id": 0})
        if not cur:
            raise HTTPException(status_code=404, detail="Cleared problem not found")
        raise HTTPException(status_code=409, detail=f"Already restored by {(cur.get('restored_by') or {}).get('name') or 'another admin'}")
    await _audit(db, user, "restore_problem", doc)
    return doc


async def resolve_fixed(db, live_keys: set) -> None:
    """A cleared problem whose record got fixed resolves normally, so a later new problem on it shows as open again."""
    gone = [k for k in await db[COLL].distinct("key", {"status": "cleared", "reason": {"$ne": "test account"}}) if k not in live_keys]
    if gone:
        ts = _now()
        await db[COLL].update_many({"key": {"$in": gone}, "status": "cleared"},
                                   {"$set": {"status": "resolved", "resolved_at": ts}, "$push": {"history": {"action": "resolved", "by": {"id": None, "name": "system"}, "at": ts}}})


async def cleared_view(db, live_keys: set) -> list:
    """Cleared problems whose record is still a problem (fixed ones resolve normally and drop out)."""
    rows = await db[COLL].find({"status": "cleared"}, {"_id": 0}).sort("cleared_at", -1).to_list(2000)
    return [x for x in rows if x["key"] in live_keys or x.get("reason") == "test account"]


async def startup(db) -> None:
    await db[COLL].create_index("key", unique=True)
