"""Super Admin: import the preview snapshot (scripts/export_snapshot.py) into this site's database.
Upserts every record by _id (nothing is deleted). Users are matched by email and keep this site's password and PIN."""
import asyncio
import gzip
import json
from datetime import datetime, timedelta, timezone

import bson
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

SNAP_PREFIX = "tea/snapshots"
SKIP = {"demo_clicks", "status_checks", "login_attempts", "user_sessions", "sys_snapshot_imports"}
TEST_EMAILS = {"qa.sa@theexchangealliance.org"}
KEEP_LOCAL = ("password_hash", "pin_hash", "pin_updated_at")


class ImportIn(BaseModel):
    confirm: str


def build(db, get_current_user) -> APIRouter:
    from documents import get_object  # noqa: PLC0415
    r = APIRouter(prefix="/admin/snapshot", tags=["snapshot-import"])
    state = {"running": False}

    def sa(user):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super Admin only")

    async def manifest():
        raw, _ = await asyncio.to_thread(get_object, f"{SNAP_PREFIX}/latest.json")
        return json.loads(raw)

    async def fetch(path):
        for attempt in range(5):
            try:
                return (await asyncio.to_thread(get_object, path))[0]
            except Exception:  # noqa: BLE001
                if attempt == 4:
                    raise
                await asyncio.sleep(3 * (attempt + 1))

    async def unique_keys(c):
        idx = await db[c].index_information()
        return [[f for f, _ in v["key"]] for n, v in idx.items() if n != "_id_" and v.get("unique")]

    async def merge_users(docs, out):
        for u in docs:
            if (u.get("email") or "").lower() in TEST_EMAILS:
                continue
            local = await db.users.find_one({"email": u.get("email")})
            if local:
                for k in KEEP_LOCAL:
                    if local.get(k):
                        u[k] = local[k]
                await db.users.delete_many({"email": u["email"], "_id": {"$ne": u["_id"]}})
            await db.users.replace_one({"_id": u["_id"]}, u, upsert=True)
            out["users"] = out.get("users", 0) + 1

    async def run(m, actor):
        out = {}
        try:
            total = len(m["parts"])
            for i, p in enumerate(m["parts"]):
                await db.sys_snapshot_imports.update_one({"stamp": m["stamp"]}, {"$set": {"progress": f"{i}/{total}", "heartbeat": datetime.now(timezone.utc)}})
                raw = await fetch(p["path"])
                docs = bson.decode_all(gzip.decompress(raw))
                c = p["collection"]
                if c == "users":
                    await merge_users(docs, out)
                    continue
                keys = await unique_keys(c)
                for d in docs:
                    try:
                        for k in keys:
                            if all(f in d for f in k):
                                hit = await db[c].find_one({f: d[f] for f in k}, {"_id": 1})
                                if hit:
                                    d["_id"] = hit["_id"]
                                    break
                        await db[c].replace_one({"_id": d["_id"]}, d, upsert=True)
                        out[c] = out.get(c, 0) + 1
                    except Exception as e:  # noqa: BLE001
                        out["skipped"] = out.get("skipped", 0) + 1
                        if len(out.setdefault("skip_notes", [])) < 5:
                            out["skip_notes"].append(f"{c}: {str(e)[:120]}")
            status = "done"
        except Exception as e:  # noqa: BLE001
            out["error"] = str(e)[:300]
            status = "failed"
        await db.sys_snapshot_imports.update_one({"stamp": m["stamp"]}, {"$set": {"status": status, "counts": out, "by": actor, "heartbeat": datetime.now(timezone.utc)}}, upsert=True)
        state["running"] = False

    @r.get("")
    async def info(user=Depends(get_current_user)):
        sa(user)
        try:
            m = await manifest()
        except HTTPException:
            m = None
        last = await db.sys_snapshot_imports.find_one({}, {"_id": 0}, sort=[("_id", -1)])
        live = bool(last and last.get("status") == "running" and last.get("heartbeat")
                    and datetime.now(timezone.utc) - last["heartbeat"].replace(tzinfo=timezone.utc) < timedelta(minutes=3))
        if last and last.get("status") == "running" and not live:
            last["status"] = "stopped — press Import now to resume"
        return {"snapshot": {"stamp": m["stamp"], "created_at": m["created_at"], "counts": m["counts"]} if m else None,
                "last_import": last, "running": state["running"] or live}

    @r.post("/import")
    async def do_import(body: ImportIn, user=Depends(get_current_user)):
        sa(user)
        if body.confirm != "IMPORT":
            raise HTTPException(status_code=422, detail='Type IMPORT to confirm')
        last = await db.sys_snapshot_imports.find_one({"status": "running"}, sort=[("_id", -1)])
        if state["running"] or (last and last.get("heartbeat") and datetime.now(timezone.utc) - last["heartbeat"].replace(tzinfo=timezone.utc) < timedelta(minutes=3)):
            raise HTTPException(status_code=409, detail="An import is already running")
        m = await manifest()
        state["running"] = True
        await db.sys_snapshot_imports.update_one({"stamp": m["stamp"]}, {"$set": {"stamp": m["stamp"], "status": "running", "progress": "0", "heartbeat": datetime.now(timezone.utc), "by": user.get("email")}}, upsert=True)
        asyncio.create_task(run(m, user.get("email")))
        return {"ok": True, "stamp": m["stamp"]}

    return r
