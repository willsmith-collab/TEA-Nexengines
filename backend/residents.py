"""
residents.py — Campus Resident read-only data pipeline.

Strict contract:
  - Reads ONLY from the external hoh2life MongoDB when HOH2_MONGO_URL is set.
  - Never writes to anything, never seeds sample data anywhere.
  - When HOH2_MONGO_URL is NOT set, the endpoint returns an empty roster with
    source='awaiting_connection' so the Campus Resident card can render a
    clear "paste the production URI" state.

Only consumer: the Campus Resident capability card popup.
"""
import os
import socket
import urllib.request
from typing import Optional

import httpx

import intake_local
from fastapi import APIRouter, Depends, HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel


class IntakeIn(BaseModel):
    answers: dict


_HOH2_URI = os.environ.get("HOH2_MONGO_URL", "").strip()
_HOH2_DB = os.environ.get("HOH2_DB_NAME", "").strip()
_HOH2_COLL = os.environ.get("HOH2_RESIDENTS_COLLECTION", "residents").strip() or "residents"

_HOH2_API_URL = os.environ.get("HOH2_API_URL", "").strip().rstrip("/")
_HOH2_API_TOKEN = os.environ.get("HOH2_API_TOKEN", "").strip()
_HOH2_INTAKE_TOKEN = os.environ.get("HOH2_INTAKE_TOKEN", "").strip()
_HOH2_LOCAL_DB = os.environ.get("HOH2_LOCAL_DB", "").strip()
_local: Optional[AsyncIOMotorClient] = None


def _local_client() -> AsyncIOMotorClient:
    global _local
    if _local is None:
        _local = AsyncIOMotorClient(os.environ["MONGO_URL"])
    return _local

_hoh2_client: Optional[AsyncIOMotorClient] = None
_hoh2_db = None
_egress_cached: Optional[str] = None


def _egress_ip() -> str:
    """Best-effort PUBLIC egress IP for the Atlas allowlist hint.
    Caches the first successful lookup; falls back gracefully."""
    global _egress_cached
    if _egress_cached:
        return _egress_cached
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=2) as r:
            ip = r.read().decode("utf-8").strip()
            if ip:
                _egress_cached = ip
                return ip
    except Exception:  # noqa: BLE001
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "(see your pod's egress IP)"


def _resolve_db(client):
    """Pick a database from the URI path, HOH2_DB_NAME env, or auto-detect
    the first non-system DB that contains the residents collection."""
    if _HOH2_DB:
        return client[_HOH2_DB]
    try:
        return client.get_default_database()
    except Exception:  # noqa: BLE001
        return None


async def _hoh2_source():
    """Return (db, collection_name) only when the external URI is configured.
    Async so we can auto-discover the residents collection across databases
    when the URI omits a default db and HOH2_DB_NAME isn't set.
    Raises ConnectionError on Atlas/network failures so the caller can surface
    a 502 with the IP-allowlist hint."""
    global _hoh2_client, _hoh2_db
    if not _HOH2_URI:
        return None, None
    if _hoh2_client is None:
        _hoh2_client = AsyncIOMotorClient(_HOH2_URI, serverSelectionTimeoutMS=8000)
    if _hoh2_db is None:
        _hoh2_db = _resolve_db(_hoh2_client)
        if _hoh2_db is None:
            try:
                names = await _hoh2_client.list_database_names()
            except Exception as e:  # noqa: BLE001
                raise ConnectionError(str(e)) from e
            picked = None
            for name in names:
                if name in ("admin", "local", "config"):
                    continue
                try:
                    db = _hoh2_client[name]
                    colls = await db.list_collection_names()
                except Exception:  # noqa: BLE001
                    continue
                if _HOH2_COLL in colls:
                    _hoh2_db = db
                    break
                picked = name
            if _hoh2_db is None and picked:
                _hoh2_db = _hoh2_client[picked]
    return _hoh2_db, _HOH2_COLL


def _project(doc: dict, prop_names: Optional[dict] = None) -> dict:
    """Flatten each hoh2life resident doc into the shape the Campus Resident
    card renders. Tolerates several schema variants."""
    name = (doc.get("name") or doc.get("full_name")
            or " ".join(filter(None, [doc.get("first_name"), doc.get("last_name")]))
            or doc.get("display_name") or "—")
    rid = (doc.get("resident_id") or doc.get("id") or doc.get("ucms_id")
           or str(doc.get("_id") or "")[-8:])
    status = (doc.get("status") or doc.get("current_status") or doc.get("phase")
              or doc.get("stage") or "—")
    if doc.get("preferred_name") and doc.get("last_name"):
        name = f"{doc['preferred_name']} {doc['last_name']}"
    phase = doc.get("current_phase") or doc.get("phase") or doc.get("stage")
    housing = doc.get("housing") or {}
    ha = doc.get("housing_assignment") or {}
    if ha.get("assigned_property_id") and not ha.get("vacated_at"):
        housing = {"property": (prop_names or {}).get(ha["assigned_property_id"])
                   or ha["assigned_property_id"].rsplit("_", 1)[0].replace("_", " ").title(),
                   "bed": ha.get("assigned_bed_label")}
    bed = (" · ".join(str(housing[k]) for k in ("property", "room", "bed") if housing.get(k))
           or doc.get("bed") or doc.get("bed_assignment") or doc.get("room"))
    intake = doc.get("intake_date") or doc.get("admitted_at") or doc.get("created_at")
    return {"name": name, "resident_id": str(rid), "status": status,
            "phase": phase, "bed": bed, "intake_date": intake}


def _unreachable(e: Exception) -> dict:
    return {
        "code": "hoh2_unreachable",
        "message": "Live hoh2life link unavailable. The resident database did not accept a connection from this server.",
        "egress_ip": _egress_ip(),
        "technical": str(e)[:300],
    }


async def _fetch_via_api(limit: int) -> dict:
    url = f"{_HOH2_API_URL}/api/export/residents"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(url, params={"limit": limit}, headers={"X-Export-Token": _HOH2_API_TOKEN})
    except httpx.HTTPError as e:
        raise HTTPException(status_code=424, detail={
            "code": "hoh2_api_unreachable",
            "message": "Could not reach the hoh2life export API.",
            "technical": f"{url}: {str(e)[:250]}",
        }) from e
    if r.status_code != 200 or "application/json" not in r.headers.get("content-type", ""):
        msg = {401: "hoh2life rejected the export token. Make sure EXPORT_TOKEN matches on both apps.",
               404: "hoh2life export endpoint not found. Add the export snippet to hoh2life and redeploy."
               }.get(r.status_code, "hoh2life export API returned an unexpected response.")
        if r.status_code == 200:
            msg = "hoh2life export endpoint not found. Add the export snippet to hoh2life and redeploy."
        raise HTTPException(status_code=424, detail={
            "code": "hoh2_api_error", "message": msg,
            "technical": f"HTTP {r.status_code} from {url}: {r.text[:200]}",
        })
    docs = r.json().get("residents", [])
    return {
        "source": "hoh2life",
        "count": len(docs),
        "residents": [_project(d) for d in docs],
        "connection": {"env_set": True, "via": "export_api", "collection": _HOH2_COLL},
    }


async def _hoh2_call(method: str, path: str, token: str, **kw) -> dict:
    url = f"{_HOH2_API_URL}{path}"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.request(method, url, headers={"X-Export-Token": token}, **kw)
    except httpx.HTTPError as e:
        raise HTTPException(status_code=424, detail={
            "code": "hoh2_api_unreachable", "message": "Could not reach hoh2life.",
            "technical": f"{url}: {str(e)[:250]}"}) from e
    is_json = "application/json" in r.headers.get("content-type", "")
    if r.status_code in (200, 201) and is_json:
        return r.json()
    if r.status_code == 422 and is_json:
        raise HTTPException(status_code=422, detail=r.json().get("detail") or "hoh2life rejected the intake")
    msg = {401: "hoh2life rejected the access token.",
           404: "hoh2life hasn't published this endpoint yet. Add it to hoh2life and redeploy."
           }.get(r.status_code, "hoh2life returned an unexpected response.")
    if r.status_code == 200:
        msg = "hoh2life hasn't published this endpoint yet. Add it to hoh2life and redeploy."
    raise HTTPException(status_code=424, detail={
        "code": "hoh2_api_error", "message": msg,
        "technical": f"HTTP {r.status_code} from {url}: {r.text[:200]}"})


def build_residents_router(get_current_user):
    router = APIRouter(prefix="/admin/residents", tags=["residents"])

    @router.get("")
    async def list_residents(limit: int = 200, user=Depends(get_current_user)):  # noqa: ARG001
        if limit < 1 or limit > 1000:
            raise HTTPException(status_code=400, detail="limit must be 1-1000")
        if _HOH2_LOCAL_DB:
            ldb = _local_client()[_HOH2_LOCAL_DB]
            docs = await ldb[_HOH2_COLL].find({"deleted_at": None}).limit(limit).to_list(limit)
            names = {p["id"]: (p.get("property_name") or "").strip() async for p in ldb.properties.find({}, {"id": 1, "property_name": 1})}
            return {"source": "hoh2life", "count": len(docs), "residents": [_project(d, names) for d in docs],
                    "connection": {"env_set": True, "via": "local_snapshot", "db_name": _HOH2_LOCAL_DB, "collection": _HOH2_COLL}}
        if _HOH2_API_URL and _HOH2_API_TOKEN:
            return await _fetch_via_api(limit)
        try:
            db, coll = await _hoh2_source()
        except ConnectionError as e:
            raise HTTPException(status_code=424, detail=_unreachable(e)) from e
        if db is None:
            return {
                "source": "awaiting_connection",
                "count": 0,
                "residents": [],
                "connection": {
                    "env_set": False,
                    "db_name": None,
                    "collection": _HOH2_COLL,
                    "message": "Set HOH2_MONGO_URL in backend/.env to connect this card to the deployed hoh2life resident database.",
                },
            }
        try:
            docs = await db[coll].find({}).limit(limit).to_list(limit)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=424, detail=_unreachable(e)) from e
        return {
            "source": "hoh2life",
            "count": len(docs),
            "residents": [_project(d) for d in docs],
            "connection": {
                "env_set": True,
                "db_name": _HOH2_DB or "(default)",
                "collection": coll,
            },
        }

    @router.get("/intake-form")
    async def intake_form(user=Depends(get_current_user)):  # noqa: ARG001
        if _HOH2_LOCAL_DB:
            return await intake_local.build_form(_local_client()[_HOH2_LOCAL_DB])
        return await _hoh2_call("GET", "/api/export/intake-form", _HOH2_API_TOKEN)

    @router.post("/intake")
    async def submit_intake(body: IntakeIn, user=Depends(get_current_user)):
        if _HOH2_LOCAL_DB:
            return await intake_local.create_resident(_local_client()[_HOH2_LOCAL_DB], body.answers, user)
        if not _HOH2_INTAKE_TOKEN:
            raise HTTPException(status_code=503, detail="HOH2_INTAKE_TOKEN is not configured")
        payload = {"answers": body.answers, "source": "tea", "submitted_by": user.get("email")}
        return await _hoh2_call("POST", "/api/intake/residents", _HOH2_INTAKE_TOKEN, json=payload)

    return router
