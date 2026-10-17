"""Generic status-workflow router used by staff expenses, director credits, fund requests and payroll.

Each transition: allowed from-states, target state, super-admin gate, required note, extra fields and an
optional ledger post. "void" reverses every non-voided ledger row referencing the record.
"""
from typing import Callable, Dict, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from . import docs
from .common import C, ENGINE, actor, history_entry, new_id, now, require_note, require_super, reverse_row


class TransitionIn(BaseModel):
    note: str = ""
    amount: Optional[float] = Field(default=None, gt=0)


def is_super(user: dict) -> bool:
    return user.get("role") == "super_admin"


def build_workflow_router(db, get_user, *, coll: str, prefix: str, label: str, ref_type: str, create_model,
                          on_create: Callable, initial: str, transitions: Dict[str, dict], summary: Callable,
                          statuses: tuple, owner_keys: tuple = (), sa_only: bool = False, url_field="document_url",
                          sort=("created_at", -1), enrich: Optional[Callable] = None,
                          doc_locked: tuple = (), collection: Optional[str] = None, hidden: tuple = (),
                          engine: str = ENGINE, tag: str = "finance-engine") -> APIRouter:
    r = APIRouter(prefix=prefix, tags=[tag])
    col = collection or C[coll]
    strip = {"document_path", *hidden}

    def _visible(rec: dict, user: dict) -> bool:
        if is_super(user) or not owner_keys:
            return True
        return any((rec.get(k) if k != "created_by" else (rec.get("created_by") or {}).get("id")) == user.get("id")
                   for k in owner_keys)

    def _scope(user: dict) -> dict:
        if is_super(user) or not owner_keys:
            return {}
        return {"$or": [{"created_by.id" if k == "created_by" else k: user.get("id")} for k in owner_keys]}

    def _view(rec: dict) -> dict:
        return {k: v for k, v in rec.items() if k not in strip}

    async def _load(rid: str, user: dict) -> dict:
        rec = await db[col].find_one({"id": rid}, {"_id": 0})
        if not rec or not _visible(rec, user):
            raise HTTPException(status_code=404, detail=f"{label} not found")
        return rec

    def _gate(user: dict, what: str) -> None:
        if sa_only:
            require_super(user, what)

    r.view = _view
    r.load = _load

    @r.get("/summary")
    async def get_summary(user=Depends(get_user)):
        _gate(user, f"view {label.lower()}s")
        return await summary(db, _scope(user))

    @r.post("", status_code=201)
    async def create(body: create_model, user=Depends(get_user)):  # type: ignore[valid-type]
        _gate(user, f"create {label.lower()}s")
        fields = await on_create(db, body, user)
        doc = {"id": new_id(), **fields, "status": initial, "void_reason": None, url_field: None,
               "history": [history_entry(user, None, initial)], "created_by": actor(user),
               "engine_recommendation": engine, "created_at": now()}
        await db[col].insert_one(dict(doc))
        return (await _names([_view(doc)]))[0]

    @r.get("")
    async def list_records(status: Optional[str] = None, resident_id: Optional[str] = None,
                           staff_id: Optional[str] = None, partner_id: Optional[str] = None, limit: int = Query(2000, ge=1, le=10000),
                           user=Depends(get_user)):
        _gate(user, f"view {label.lower()}s")
        if status and status not in statuses:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(statuses)}")
        flt = {"archived": {"$ne": True}, **_scope(user), **{k: v for k, v in {"status": status, "resident_id": resident_id,
                                                     "staff_id": staff_id, "partner_id": partner_id}.items() if v}}
        rows = await db[col].find(flt, {"_id": 0, **{k: 0 for k in strip}}).sort(*sort).to_list(limit)
        return {"records": await _names(rows)}

    async def _names(rows: list) -> list:
        sids = {x.get("staff_id") for x in rows} | {li.get("staff_id") for x in rows for li in x.get("line_items", []) if li.get("staff_id")}
        rids = {x.get("resident_id") for x in rows if x.get("resident_id")}
        staff = {u["id"]: u.get("name") or u.get("email") async for u in db.users.find(
            {"id": {"$in": [s for s in sids if s]}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}
        res = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db.re_residents.find(
            {"id": {"$in": list(rids)}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        out = []
        for x in rows:
            extra = {}
            if x.get("staff_id"):
                extra["staff_name"] = staff.get(x["staff_id"], "—")
            if x.get("resident_id"):
                extra["resident_name"] = res.get(x["resident_id"], "—")
            if any("staff_id" in li for li in x.get("line_items", [])):
                extra["line_items"] = [{**li, "staff_name": staff.get(li["staff_id"], "—")} for li in x["line_items"]]
            out.append({**x, **extra})
        return await enrich(db, out) if enrich else out

    r.names = _names

    @r.get("/{rid}")
    async def get_record(rid: str, user=Depends(get_user)):
        _gate(user, f"view {label.lower()}s")
        return (await _names([_view(await _load(rid, user))]))[0]

    def _make(name: str, t: dict):
        async def handler(rid: str, body: Optional[TransitionIn] = None, user=Depends(get_user)):
            body = body or TransitionIn()
            if t.get("sa", True):
                require_super(user, f"{name} {label.lower()}s")
            rec = await _load(rid, user)
            if t.get("owner_only") and not is_super(user) and not _visible(rec, user):
                raise HTTPException(status_code=403, detail="Not your record")
            if rec["status"] not in t["frm"]:
                raise HTTPException(status_code=409, detail=f"{label} is {rec['status']}")
            note = require_note(body.note, f"{name} a {label.lower()}") if t.get("note") else body.note.strip()
            extra = await t["fields"](db, rec, body, user) if t.get("fields") else {}
            if t.get("note_field"):
                extra[t["note_field"]] = note
            res = await db[col].update_one({"id": rid, "status": rec["status"]}, {
                "$set": {"status": t["to"], **extra}, "$push": {"history": history_entry(user, rec["status"], t["to"], note)}})
            if not res.modified_count:
                raise HTTPException(status_code=409, detail=f"{label} changed — reload and try again")
            rec = {**rec, **extra, "status": t["to"]}
            if t.get("post"):
                await t["post"](db, rec, user)
            if t.get("reverse"):
                async for txn in db[C["transactions"]].find({"reference_type": ref_type, "reference_id": rid,
                                                             "type": {"$ne": "correction"}, "voided": {"$ne": True}},
                                                            {"_id": 0}):
                    await reverse_row(db, user, txn, note, f"{label} voided")
            return await get_record(rid, user)
        handler.__name__ = f"{coll}_{name}"
        return handler

    for name, t in transitions.items():
        r.add_api_route(f"/{{rid}}/{name}", _make(name, t), methods=["PATCH"])

    @r.post("/{rid}/document", status_code=201)
    async def upload(rid: str, file: UploadFile = File(...), user=Depends(get_user)):
        if (await _load(rid, user))["status"] in doc_locked:
            raise HTTPException(status_code=409, detail=f"{label} is read-only")
        return await docs.attach(db, coll, rid, prefix, file, label, url_field, collection=col)

    @r.get("/{rid}/document")
    async def download(rid: str, user=Depends(get_user)):
        await _load(rid, user)
        return await docs.download(db, coll, rid, label, collection=col)

    return r


async def count_sum(db, coll: str, flt: dict, field: str) -> dict:
    rows = await db[C[coll]].find(flt, {"_id": 0, field: 1}).to_list(20000)
    return {"count": len(rows), "amount": round(sum(x.get(field) or 0 for x in rows), 2)}


def stamp(*keys):
    async def f(db, rec, body, user):
        out = {}
        for k in keys:
            out[k] = actor(user) if k.endswith("_by") else now()
        return out
    return f


def void_transition(frm: tuple) -> dict:
    return {"frm": frm, "to": "voided", "note": True, "note_field": "void_reason", "reverse": True,
            "fields": stamp("voided_by", "voided_at")}
