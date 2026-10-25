"""Live → preview data sync. The live app exposes a read-only, super-admin export; the preview app pulls from it and
inserts only records it doesn't already have (matched by `id`, else `_id`). Never updates or deletes, never writes to live."""
import asyncio
import logging
import uuid
from datetime import datetime, timezone

import httpx
from bson import json_util
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from pymongo.errors import BulkWriteError

log = logging.getLogger("data_sync")
RUNS = "sys_data_sync_runs"
SKIP = {RUNS}
PAGE = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _insert_missing(db, name: str, docs: list) -> tuple:
    coll = db[name]
    with_id = [d for d in docs if d.get("id") is not None]
    no_id = [d for d in docs if d.get("id") is None]
    have = set(await coll.distinct("id", {"id": {"$in": [d["id"] for d in with_id]}})) if with_id else set()
    have_oid = set(await coll.distinct("_id", {"_id": {"$in": [d["_id"] for d in no_id]}})) if no_id else set()
    new = [d for d in with_id if d["id"] not in have] + [d for d in no_id if d["_id"] not in have_oid]
    if not new:
        return 0, len(docs)
    inserted = len(new)
    try:
        await coll.insert_many(new, ordered=False)
    except BulkWriteError as e:
        dup = [w["op"] for w in e.details.get("writeErrors", []) if w.get("code") == 11000]
        inserted -= len(e.details.get("writeErrors", []))
        # same _id already used by a different preview record: insert the live record under a fresh _id (only for id-keyed docs)
        retry = [{k: v for k, v in d.items() if k != "_id"} for d in dup if d.get("id") is not None]
        for d in retry:
            if not await coll.find_one({"id": d["id"]}, {"_id": 1}):
                try:
                    await coll.insert_one(d)
                    inserted += 1
                except Exception as ex:  # noqa: BLE001
                    log.warning("sync %s: could not insert %s: %s", name, d.get("id"), ex)
    return inserted, len(docs) - inserted


async def _pull(db, run_id: str, live: str, token: str) -> None:
    h = {"Authorization": f"Bearer {token}"}
    try:
        async with httpx.AsyncClient(base_url=live, headers=h, timeout=120) as c:
            cols = (await c.get("/api/admin/data-sync/collections")).raise_for_status().json()["collections"]
            await db[RUNS].update_one({"id": run_id}, {"$set": {"collections": {x["name"]: {"total": x["count"], "inserted": 0, "skipped": 0} for x in cols}}})
            for x in cols:
                name, skip = x["name"], 0
                if name in SKIP:
                    continue
                while True:
                    r = (await c.get(f"/api/admin/data-sync/export/{name}", params={"skip": skip, "limit": PAGE})).raise_for_status()
                    docs = json_util.loads(r.text)["docs"]
                    if not docs:
                        break
                    ins, sk = await _insert_missing(db, name, docs)
                    await db[RUNS].update_one({"id": run_id}, {"$inc": {f"collections.{name}.inserted": ins, f"collections.{name}.skipped": sk, "inserted": ins, "skipped": sk}})
                    skip += len(docs)
                    if len(docs) < PAGE:
                        break
        await db[RUNS].update_one({"id": run_id}, {"$set": {"status": "done", "finished_at": _now()}})
    except Exception as e:  # noqa: BLE001
        log.exception("data sync failed")
        await db[RUNS].update_one({"id": run_id}, {"$set": {"status": "failed", "error": str(e)[:500], "finished_at": _now()}})


class PullIn(BaseModel):
    live_url: str
    identifier: str
    pin: str


def build(db, require_sa) -> APIRouter:
    r = APIRouter(prefix="/admin/data-sync", tags=["data-sync"])

    # ---- live side: read-only export ----
    @r.get("/collections")
    async def collections(user=Depends(require_sa)):
        names = sorted(n for n in await db.list_collection_names() if not n.startswith("system.") and n not in SKIP)
        return {"collections": [{"name": n, "count": await db[n].estimated_document_count()} for n in names]}

    @r.get("/export/{name}")
    async def export(name: str, skip: int = Query(0, ge=0), limit: int = Query(PAGE, ge=1, le=2000), user=Depends(require_sa)):
        if name in SKIP or name.startswith("system.") or name not in await db.list_collection_names():
            raise HTTPException(status_code=404, detail="Unknown collection")
        docs = await db[name].find({}).sort("_id", 1).skip(skip).limit(limit).to_list(limit)
        return Response(content=json_util.dumps({"docs": docs}), media_type="application/json")

    # ---- preview side: pull & insert missing ----
    @r.post("/pull")
    async def pull(body: PullIn, user=Depends(require_sa)):
        live = body.live_url.strip().rstrip("/")
        if not live.startswith("https://"):
            raise HTTPException(status_code=422, detail="Enter the live app address, starting with https://")
        if await db[RUNS].find_one({"status": "running"}):
            raise HTTPException(status_code=409, detail="A sync is already running")
        async with httpx.AsyncClient(timeout=30) as c:
            try:
                res = await c.post(f"{live}/api/auth/sign-in", json={"identifier": body.identifier.strip(), "pin": body.pin})
            except httpx.HTTPError:
                raise HTTPException(status_code=502, detail="Couldn't reach the live app at that address") from None
        if res.status_code != 200:
            raise HTTPException(status_code=401, detail="The live app refused that sign-in")
        d = res.json()
        token = d.get("token") or d.get("access_token")
        if (d.get("user") or {}).get("role") not in (None, "super_admin"):
            raise HTTPException(status_code=403, detail="That live account isn't a super admin")
        run_id = str(uuid.uuid4())
        await db[RUNS].insert_one({"id": run_id, "status": "running", "live_url": live, "by": user.get("email"), "started_at": _now(), "inserted": 0, "skipped": 0, "collections": {}})
        asyncio.create_task(_pull(db, run_id, live, token))
        return {"id": run_id}

    @r.get("/runs")
    async def runs(user=Depends(require_sa)):
        return {"runs": await db[RUNS].find({}, {"_id": 0}).sort("started_at", -1).to_list(10)}

    return r
