"""Merge vendors / employers that were entered twice (same name). Every reference moves to the kept record; extras are archived, never deleted."""
import asyncio
import re
from collections import defaultdict

from fastapi import Depends, HTTPException

from .common import C, actor, new_id, now

JOBS = "fin_vendor_merges"
SKIP = re.compile(r"^(sys_|fin_vendors$|fin_vendor_merges$)|audit|_log$|_logs$")
FILL = ("contact_name", "email", "phone", "address", "tax_id", "bill_rate", "pay_rate", "bank_last4", "notes")


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _swap(o, ids: dict):
    """Deep copy with every string equal to an old vendor id replaced by its keeper; returns (new, changed)."""
    if isinstance(o, dict):
        out, ch = {}, False
        for k, v in o.items():
            out[k], c = _swap(v, ids)
            ch |= c
        return out, ch
    if isinstance(o, list):
        res = [_swap(v, ids) for v in o]
        return [r[0] for r in res], any(r[1] for r in res)
    if isinstance(o, str) and o in ids:
        return ids[o], True
    return o, False


def _hits(o, ids: set, acc: dict):
    if isinstance(o, dict):
        for v in o.values():
            _hits(v, ids, acc)
    elif isinstance(o, list):
        for v in o:
            _hits(v, ids, acc)
    elif isinstance(o, str) and o in ids:
        acc[o] += 1


def register(r, db, get_user):
    async def _collections():
        return [c for c in await db.list_collection_names() if not SKIP.search(c)]

    async def groups():
        g = defaultdict(list)
        async for v in db[C["vendors"]].find({"archived": {"$ne": True}}, {"_id": 0}):
            g[_key(v["name"])].append(v)
        dups = [v for v in g.values() if len(v) > 1]
        ids = {x["id"] for grp in dups for x in grp}
        refs = defaultdict(int)
        if ids:
            for c in await _collections():
                async for d in db[c].find({}, {"_id": 0}):
                    _hits(d, ids, refs)
        out = []
        for grp in dups:
            grp.sort(key=lambda v: (-refs[v["id"]], not v.get("active", True), v.get("type") != "labor", v.get("created_at") or ""))
            out.append({"name": grp[0]["name"], "keep": grp[0]["id"],
                        "records": [{"id": v["id"], "name": v["name"], "type": v.get("type"), "active": v.get("active", True), "refs": refs[v["id"]]} for v in grp]})
        return out

    async def run(job_id: str, user: dict):
        try:
            plan = await groups()
            swap = {rec["id"]: g["keep"] for g in plan for rec in g["records"] if rec["id"] != g["keep"]}
            moved = 0
            if swap:
                for c in await _collections():
                    async for d in db[c].find({}):
                        new, ch = _swap({k: v for k, v in d.items() if k != "_id"}, swap)
                        if ch:
                            await db[c].replace_one({"_id": d["_id"]}, new)
                            moved += 1
            for g in plan:
                vs = {v["id"]: v async for v in db[C["vendors"]].find({"id": {"$in": [x["id"] for x in g["records"]]}}, {"_id": 0})}
                keep = vs[g["keep"]]
                patch = {k: next((vs[x["id"]].get(k) for x in g["records"] if vs[x["id"]].get(k)), None) for k in FILL if not keep.get(k)}
                types = {x["type"] for x in g["records"]}
                await db[C["vendors"]].update_one({"id": keep["id"]}, {"$set": {**{k: v for k, v in patch.items() if v}, "active": True, "updated_at": now(),
                                                                               **({"type": "labor"} if "labor" in types else {})}})
                await db[C["vendors"]].update_many({"id": {"$in": [x["id"] for x in g["records"] if x["id"] != keep["id"]]}},
                                                   {"$set": {"archived": True, "active": False, "merged_into": keep["id"], "merged_at": now(), "merged_by": actor(user)}})
            await db.fin_audit_log.insert_one({"id": new_id(), "action": "vendors_merged", "by": actor(user), "at": now(), "groups": plan, "docs_updated": moved})
            await db[JOBS].update_one({"id": job_id}, {"$set": {"status": "done", "groups": plan, "docs_updated": moved, "finished_at": now()}})
        except Exception as e:  # noqa: BLE001
            await db[JOBS].update_one({"id": job_id}, {"$set": {"status": "failed", "error": str(e)[:300], "finished_at": now()}})

    @r.get("/duplicates")
    async def list_duplicates(user=Depends(get_user)):  # noqa: ARG001
        return {"groups": await groups()}

    @r.post("/merge-duplicates")
    async def merge_duplicates(user=Depends(get_user)):
        if await db[JOBS].find_one({"status": "running"}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="A merge is already running")
        job = {"id": new_id(), "status": "running", "by": actor(user), "started_at": now()}
        await db[JOBS].insert_one({**job})
        asyncio.create_task(run(job["id"], user))
        return job

    @r.get("/merge-duplicates/{job_id}")
    async def merge_status(job_id: str, user=Depends(get_user)):  # noqa: ARG001
        j = await db[JOBS].find_one({"id": job_id}, {"_id": 0})
        if not j:
            raise HTTPException(status_code=404, detail="Not found")
        return j
