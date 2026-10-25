"""Live → preview data sync. The live app exposes a read-only, super-admin export; the preview app pulls from it.
Modes: "add" inserts only missing records; "mirror" also updates changed records and removes preview records that
live doesn't have, so preview matches live exactly. Never writes to live. A nightly cron runs the mirror when enabled."""
import asyncio
import hmac
import logging
import os
import uuid
from datetime import datetime, timezone

import httpx
from bson import json_util
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel
from pymongo import ReplaceOne
from pymongo.errors import BulkWriteError

log = logging.getLogger("data_sync")
RUNS, META, SETTINGS = "sys_data_sync_runs", "sys_data_sync_meta", "sys_data_sync_settings"
CONTROL = {RUNS, META, SETTINGS}  # never copied, never mirrored away
PAGE = 500
KEEP_USERS = {"email": {"$regex": r"^qa\.", "$options": "i"}}  # preview QA logins survive a mirror


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def norm_url(u: str) -> str:
    """'floating-windows-hub.emergent.host.' → 'https://floating-windows-hub.emergent.host'"""
    u = (u or "").strip().rstrip("/").rstrip(".").rstrip("/")
    if u.startswith("http://"):
        u = "https://" + u[7:]
    return u if u.startswith("https://") else f"https://{u}"


async def instance_id(db) -> str:
    d = await db[META].find_one({"key": "instance"})
    if not d:
        await db[META].update_one({"key": "instance"}, {"$setOnInsert": {"key": "instance", "id": uuid.uuid4().hex, "at": _now()}}, upsert=True)
        d = await db[META].find_one({"key": "instance"})
    return d["id"]


async def settings(db) -> dict:
    return await db[SETTINGS].find_one({"key": "nightly"}, {"_id": 0}) or {"key": "nightly", "enabled": False}


async def mirror_on(db) -> bool:
    """True on a preview that mirrors live nightly — it then skips posting its own Monday charges."""
    return bool((await settings(db)).get("enabled"))


async def _insert_missing(db, name: str, docs: list) -> tuple:
    coll = db[name]
    with_id = [d for d in docs if d.get("id") is not None]
    no_id = [d for d in docs if d.get("id") is None]
    have = set(await coll.distinct("id", {"id": {"$in": [d["id"] for d in with_id]}})) if with_id else set()
    have_oid = set(await coll.distinct("_id", {"_id": {"$in": [d["_id"] for d in no_id]}})) if no_id else set()
    new = [d for d in with_id if d["id"] not in have] + [d for d in no_id if d["_id"] not in have_oid]
    if not new:
        return 0, 0, len(docs)
    inserted = len(new)
    try:
        await coll.insert_many(new, ordered=False)
    except BulkWriteError as e:
        errs = e.details.get("writeErrors", [])
        inserted -= len(errs)
        for d in (w["op"] for w in errs if w.get("code") == 11000 and w["op"].get("id") is not None):
            if not await coll.find_one({"id": d["id"]}, {"_id": 1}):
                await coll.insert_one({k: v for k, v in d.items() if k != "_id"})  # _id clash with another preview record
                inserted += 1
    return inserted, 0, len(docs) - inserted


async def _mirror_batch(db, name: str, docs: list) -> tuple:
    """Upsert every live doc: match by `id` (keeping preview's _id) or by `_id` when there's no `id`."""
    ops = [ReplaceOne({"id": d["id"]}, {k: v for k, v in d.items() if k != "_id"}, upsert=True) if d.get("id") is not None
           else ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs]
    try:
        res = await db[name].bulk_write(ops, ordered=False)
        ins, upd = res.upserted_count, res.modified_count
    except BulkWriteError as e:
        ins, upd = e.details.get("nUpserted", 0), e.details.get("nModified", 0)
        log.warning("mirror %s: %d write errors", name, len(e.details.get("writeErrors", [])))
    return ins, upd, len(docs) - ins - upd


async def _remove_extra(db, name: str, ids: set, oids: set) -> int:
    keep = [KEEP_USERS] if name == "users" else []
    q1 = {"$and": [{"id": {"$ne": None}}, {"id": {"$nin": list(ids)}}, *[{"$nor": [k]} for k in keep]]}
    q2 = {"$and": [{"id": None}, {"_id": {"$nin": list(oids)}}, *[{"$nor": [k]} for k in keep]]}
    return (await db[name].delete_many(q1)).deleted_count + (await db[name].delete_many(q2)).deleted_count


async def _pull(db, run_id: str, live: str, token: str, mode: str) -> None:
    h = {"Authorization": f"Bearer {token}"}
    inc = lambda name, **k: {"$inc": {**{f"collections.{name}.{a}": b for a, b in k.items()}, **k}}  # noqa: E731
    try:
        async with httpx.AsyncClient(base_url=live, headers=h, timeout=120) as c:
            wr = await c.get("/api/admin/data-sync/whoami")
            if wr.status_code == 404:
                raise RuntimeError("The live app doesn't have the copy feature yet — publish (redeploy) it first")
            if wr.raise_for_status().json()["instance"] == await instance_id(db):
                raise RuntimeError("That address is this same app — nothing to copy")
            cols = [x for x in (await c.get("/api/admin/data-sync/collections")).raise_for_status().json()["collections"] if x["name"] not in CONTROL]
            zero = {"inserted": 0, "updated": 0, "skipped": 0, "removed": 0}
            await db[RUNS].update_one({"id": run_id}, {"$set": {"collections": {x["name"]: {"total": x["count"], **zero} for x in cols}}})
            for x in cols:
                name, skip, ids, oids = x["name"], 0, set(), set()
                while True:
                    r = (await c.get(f"/api/admin/data-sync/export/{name}", params={"skip": skip, "limit": PAGE})).raise_for_status()
                    docs = json_util.loads(r.text)["docs"]
                    if docs:
                        for d in docs:
                            (ids.add(d["id"]) if d.get("id") is not None else oids.add(d["_id"]))
                        ins, upd, sk = await (_mirror_batch if mode == "mirror" else _insert_missing)(db, name, docs)
                        await db[RUNS].update_one({"id": run_id}, inc(name, inserted=ins, updated=upd, skipped=sk))
                    skip += len(docs)
                    if len(docs) < PAGE:
                        break
                if mode == "mirror":  # only after the whole collection was read without error
                    gone = await _remove_extra(db, name, ids, oids)
                    await db[RUNS].update_one({"id": run_id}, inc(name, removed=gone))
            if mode == "mirror":
                live_names = {x["name"] for x in cols}
                for name in await db.list_collection_names():
                    if name not in live_names and name not in CONTROL and not name.startswith("system."):
                        gone = await _remove_extra(db, name, set(), set())
                        await db[RUNS].update_one({"id": run_id}, {"$inc": {"removed": gone}})
        await db[RUNS].update_one({"id": run_id}, {"$set": {"status": "done", "finished_at": _now()}})
    except Exception as e:  # noqa: BLE001
        log.exception("data sync failed")
        await db[RUNS].update_one({"id": run_id}, {"$set": {"status": "failed", "error": str(e)[:500], "finished_at": _now()}})


async def start(db, live: str, identifier: str, pin: str, mode: str, by: str) -> str:
    live = norm_url(live)
    if "." not in live[8:]:
        raise HTTPException(status_code=422, detail="Enter the live app address, starting with https://")
    if await db[RUNS].find_one({"status": "running"}):
        raise HTTPException(status_code=409, detail="A sync is already running")
    async with httpx.AsyncClient(timeout=30) as c:
        try:
            res = await c.post(f"{live}/api/auth/sign-in", json={"identifier": identifier.strip(), "pin": pin})
        except httpx.HTTPError:
            raise HTTPException(status_code=502, detail="Couldn't reach the live app at that address") from None
    if res.status_code != 200:
        raise HTTPException(status_code=401, detail="The live app refused that sign-in")
    d = res.json()
    if (d.get("user") or {}).get("role") != "super_admin":
        raise HTTPException(status_code=403, detail="That live account isn't a super admin")
    run_id = str(uuid.uuid4())
    await db[RUNS].insert_one({"id": run_id, "status": "running", "mode": mode, "live_url": live, "by": by, "started_at": _now(),
                               "inserted": 0, "updated": 0, "skipped": 0, "removed": 0, "collections": {}})
    asyncio.create_task(_pull(db, run_id, live, d["token"], mode))
    return run_id


class PullIn(BaseModel):
    live_url: str
    identifier: str
    pin: str
    mode: str = "add"


class NightlyIn(BaseModel):
    enabled: bool


def build(db, require_sa) -> APIRouter:
    r = APIRouter(tags=["data-sync"])
    p = "/admin/data-sync"

    # ---- live side: read-only export ----
    @r.get(f"{p}/whoami")
    async def whoami(user=Depends(require_sa)):
        return {"instance": await instance_id(db)}

    @r.get(f"{p}/collections")
    async def collections(user=Depends(require_sa)):
        names = sorted(n for n in await db.list_collection_names() if not n.startswith("system.") and n not in CONTROL)
        return {"collections": [{"name": n, "count": await db[n].estimated_document_count()} for n in names]}

    @r.get(f"{p}/export/{{name}}")
    async def export(name: str, skip: int = Query(0, ge=0), limit: int = Query(PAGE, ge=1, le=2000), user=Depends(require_sa)):
        if name in CONTROL or name.startswith("system.") or name not in await db.list_collection_names():
            raise HTTPException(status_code=404, detail="Unknown collection")
        docs = await db[name].find({}).sort("_id", 1).skip(skip).limit(limit).to_list(limit)
        return Response(content=json_util.dumps({"docs": docs}), media_type="application/json")

    # ---- preview side ----
    @r.post(f"{p}/pull")
    async def pull(body: PullIn, user=Depends(require_sa)):
        if body.mode not in ("add", "mirror"):
            raise HTTPException(status_code=422, detail="mode must be add or mirror")
        return {"id": await start(db, body.live_url, body.identifier, body.pin, body.mode, user.get("email"))}

    @r.get(f"{p}/runs")
    async def runs(user=Depends(require_sa)):
        s = await settings(db)
        ready = all(os.environ.get(k) for k in ("LIVE_APP_URL", "LIVE_SYNC_EMAIL", "LIVE_SYNC_PIN"))
        return {"runs": await db[RUNS].find({}, {"_id": 0, "collections": 0}).sort("started_at", -1).to_list(10),
                "nightly": {"enabled": bool(s.get("enabled")), "ready": ready, "live_url": norm_url(os.environ["LIVE_APP_URL"]) if ready else None}}

    @r.put(f"{p}/nightly")
    async def nightly(body: NightlyIn, user=Depends(require_sa)):
        if body.enabled:  # only a preview can turn this on: the saved live address must be a different app
            env = [os.environ.get(k) for k in ("LIVE_APP_URL", "LIVE_SYNC_EMAIL", "LIVE_SYNC_PIN")]
            if not all(env):
                raise HTTPException(status_code=409, detail="Save the live address and sign-in first")
            live = norm_url(env[0])
            async with httpx.AsyncClient(timeout=30) as c:
                try:
                    res = await c.post(f"{live}/api/auth/sign-in", json={"identifier": env[1].strip(), "pin": env[2]})
                    res.raise_for_status()
                    wr = await c.get(f"{live}/api/admin/data-sync/whoami", headers={"Authorization": f"Bearer {res.json()['token']}"})
                    if wr.status_code == 404:
                        raise HTTPException(status_code=409, detail="The live app doesn't have the copy feature yet — publish (redeploy) it first")
                    who = wr.raise_for_status().json()
                except (httpx.HTTPError, KeyError, ValueError):
                    raise HTTPException(status_code=502, detail="Couldn't sign in to the live app with the saved details") from None
            if who["instance"] == await instance_id(db):
                raise HTTPException(status_code=409, detail="This is the live app — the nightly mirror can only be turned on in preview")
        await db[SETTINGS].update_one({"key": "nightly"}, {"$set": {"key": "nightly", "enabled": body.enabled, "by": user.get("email"), "at": _now()}}, upsert=True)
        return {"enabled": body.enabled}

    @r.post("/cron/live-mirror", status_code=202)
    async def cron(request: Request, authorization: str = Header(default=""), x_webhook_id: str = Header(default="")):
        # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
        if not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization[7:], os.environ["WEBHOOK_CRON_SECRET"]):
            raise HTTPException(status_code=401, detail="Unauthorized")
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Invalid body")
        run_key = x_webhook_id or body.get("run_id") or _now()
        res = await db[META].update_one({"key": f"cron:{run_key}"}, {"$setOnInsert": {"key": f"cron:{run_key}", "at": _now()}}, upsert=True)
        if res.upserted_id is None:
            return {"accepted": True, "duplicate": True}
        if not await mirror_on(db):
            return {"accepted": True, "skipped": "nightly mirror is off"}

        async def work():
            try:
                await start(db, os.environ["LIVE_APP_URL"], os.environ["LIVE_SYNC_EMAIL"], os.environ["LIVE_SYNC_PIN"], "mirror", "nightly")
            except Exception as e:  # noqa: BLE001
                detail = getattr(e, "detail", None) or str(e)
                log.error("nightly mirror failed to start: %s", detail)
                await db[RUNS].insert_one({"id": str(uuid.uuid4()), "status": "failed", "mode": "mirror", "by": "nightly", "started_at": _now(),
                                           "finished_at": _now(), "error": f"Nightly copy couldn't start: {detail}"[:500],
                                           "inserted": 0, "updated": 0, "skipped": 0, "removed": 0})
        asyncio.create_task(work())
        return {"accepted": True}

    return r
