"""
Database Manager · super-admin data hygiene tool.

Exposes a safe read + archive + hard-delete surface over the operational
collections (briefs, contacts, timeline, ledger, projects, step records,
documents, sms, mail).  Auth/config collections (`users`, `admin_users`,
`nexos_schema`, `nexos_labels`, etc.) are intentionally NOT whitelisted so
a stray click can never lock the operator out or wipe the console layout.

Factory pattern mirrors roi.py — server.py wires it as:

    from db_manager import build_db_router
    api.include_router(build_db_router(db=db, get_current_user=get_current_user))
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel


SUPER_ADMIN_EMAILS = {"hello@theexchangealliance.org", "william@theexchangealliance.org", "will.s@theexchangealliance.com"}


def _s(v: Any) -> str:
    return str(v) if v is not None else ""

def _fmt_brief(d: dict) -> Dict[str, Any]:
    return {"primary":   _s(d.get("full_name")) or _s(d.get("email")) or "(no name)",
            "secondary": _s(d.get("email")),
            "tag":       f"score {d.get('friction_score','?')} · {_s(d.get('recommended_engine'))}"}

def _fmt_contact(d: dict) -> Dict[str, Any]:
    return {"primary":   _s(d.get("full_name")) or _s(d.get("email")) or "(no name)",
            "secondary": _s(d.get("email")),
            "tag":       f"stage: {_s(d.get('stage'))} · src: {_s(d.get('source'))}"}

def _fmt_timeline(d: dict) -> Dict[str, Any]:
    payload = d.get("payload") or {}
    return {"primary":   _s(d.get("kind")),
            "secondary": _s(d.get("summary")) or _s(payload.get("summary")),
            "tag":       f"actor: {_s(d.get('actor') or d.get('author'))}"}

def _fmt_ledger(d: dict) -> Dict[str, Any]:
    return {"primary":   f"{_s(d.get('type')).upper()} · {d.get('actual_credits',0)} cr",
            "secondary": _s(d.get("note")),
            "tag":       f"proj: {_s(d.get('project_name')) or '—'} · by {_s(d.get('created_by'))}"}

def _fmt_project(d: dict) -> Dict[str, Any]:
    return {"primary":   _s(d.get("name")),
            "secondary": f"job_id: {_s(d.get('job_id'))}",
            "tag":       f"fee ${d.get('monthly_fee', 0)}"}

def _fmt_burn(d: dict) -> Dict[str, Any]:
    return {"primary":   f"{d.get('raw_credits', 0)} cr",
            "secondary": _s(d.get("date")),
            "tag":       f"proj: {_s(d.get('project_id'))[:8]} · src: {_s(d.get('source'))}"}

def _fmt_step(d: dict) -> Dict[str, Any]:
    return {"primary":   _s(d.get("name")),
            "secondary": f"{_s(d.get('vertical_id'))} · {_s(d.get('step_id'))}",
            "tag":       f"kind: {_s(d.get('kind'))}"}

def _fmt_doc(d: dict) -> Dict[str, Any]:
    return {"primary":   _s(d.get("title")) or _s(d.get("original_filename")) or "(untitled)",
            "secondary": _s(d.get("original_filename")),
            "tag":       f"by {_s(d.get('uploaded_by') or d.get('uploader_email'))}"}

def _fmt_generic(d: dict) -> Dict[str, Any]:
    return {"primary":   _s(d.get("subject") or d.get("to") or d.get("phone") or d.get("kind") or d.get("id", "")[:8]),
            "secondary": _s(d.get("body") or d.get("message"))[:80],
            "tag":       _s(d.get("status") or d.get("provider") or "")}


COLLECTIONS: Dict[str, Dict[str, Any]] = {
    "friction_audits":     {"label": "Engine Briefs",       "fmt": _fmt_brief,    "sort": "created_at"},
    "crm_contacts":        {"label": "CRM Contacts",        "fmt": _fmt_contact,  "sort": "created_at"},
    "crm_timeline_events": {"label": "Timeline Events",     "fmt": _fmt_timeline, "sort": "created_at"},
    "billing_ledger":      {"label": "Credits Ledger",      "fmt": _fmt_ledger,   "sort": "occurred_at"},
    "roi_projects":        {"label": "Projects",            "fmt": _fmt_project,  "sort": "created_at"},
    "roi_burn_entries":    {"label": "ROI Burn Entries",    "fmt": _fmt_burn,     "sort": "created_at"},
    "nexos_step_records":  {"label": "Step Records",        "fmt": _fmt_step,     "sort": "created_at"},
    "documents":           {"label": "Documents",           "fmt": _fmt_doc,      "sort": "created_at"},
    "sms_log":             {"label": "SMS Log",             "fmt": _fmt_generic,  "sort": "created_at"},
    "mail_log":            {"label": "Mail Log",            "fmt": _fmt_generic,  "sort": "created_at"},
}


class BulkOp(BaseModel):
    ids: List[str]


class RowEdit(BaseModel):
    fields: Dict[str, Any]


LOCKED_FIELDS = {"_id", "id", "archived", "archived_at", "archived_by", "password_hash", "pin_hash"}


def build_db_router(*, db, get_current_user):

    def _require_super_admin(user=Depends(get_current_user)):
        email = (user.get("email") or "").lower()
        if email not in SUPER_ADMIN_EMAILS:
            raise HTTPException(status_code=403, detail="Super admin only")
        return user

    async def _cascade_delete(collection: str, doc: dict) -> None:
        """Side effects when a hard delete happens. Kept in one place so
        any future collection can register its own cleanup."""
        if collection == "billing_ledger":
            # Ledger rows spawn mirror rows in `roi_burn_entries` when
            # tagged to a project. Delete both together.
            await db.roi_burn_entries.delete_many({"billing_entry_id": doc.get("id")})

    r = APIRouter(prefix="/admin/db", tags=["admin-db"], dependencies=[Depends(_require_super_admin)])

    @r.get("/collections")
    async def list_collections():
        out = []
        for coll, meta in COLLECTIONS.items():
            total    = await db[coll].count_documents({})
            archived = await db[coll].count_documents({"archived": True})
            out.append({"collection": coll, "label": meta["label"],
                        "total": total, "archived": archived, "active": total - archived})
        return {"collections": out}

    @r.get("/collections/{collection}")
    async def list_rows(collection: str, limit: int = 200,
                        include_archived: bool = False, q: Optional[str] = None):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        meta = COLLECTIONS[collection]
        limit = max(1, min(limit, 500))

        match: Dict[str, Any] = {} if include_archived else {"archived": {"$ne": True}}
        docs = await db[collection].find(match, {"_id": 0}).sort(meta["sort"], -1).to_list(limit)

        fmt: Callable[[dict], Dict[str, Any]] = meta["fmt"]
        rows: List[Dict[str, Any]] = []
        ql = (q or "").strip().lower()
        for d in docs:
            summary = fmt(d)
            if ql:
                blob = " ".join([summary.get("primary") or "", summary.get("secondary") or "",
                                 summary.get("tag") or "", str(d.get("id") or "")]).lower()
                if ql not in blob:
                    continue
            rows.append({
                "id":          d.get("id") or "",
                "archived":    bool(d.get("archived")),
                "archived_at": d.get("archived_at"),
                "created_at":  d.get("created_at") or d.get("occurred_at"),
                "primary":     summary["primary"],
                "secondary":   summary["secondary"],
                "tag":         summary["tag"],
            })
        return {"collection": collection, "rows": rows, "count": len(rows)}

    @r.post("/collections/{collection}/{doc_id}/archive")
    async def archive_row(collection: str, doc_id: str, user=Depends(get_current_user)):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        res = await db[collection].update_one(
            {"id": doc_id},
            {"$set": {"archived": True,
                      "archived_at": datetime.now(timezone.utc).isoformat(),
                      "archived_by": user["email"]}},
        )
        if res.matched_count == 0:
            raise HTTPException(status_code=404, detail="Row not found")
        return {"success": True}

    @r.post("/collections/{collection}/{doc_id}/restore")
    async def restore_row(collection: str, doc_id: str):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        res = await db[collection].update_one(
            {"id": doc_id},
            {"$set": {"archived": False}, "$unset": {"archived_at": "", "archived_by": ""}},
        )
        if res.matched_count == 0:
            raise HTTPException(status_code=404, detail="Row not found")
        return {"success": True}

    @r.delete("/collections/{collection}/{doc_id}")
    async def hard_delete_row(collection: str, doc_id: str):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        doc = await db[collection].find_one({"id": doc_id})
        if not doc:
            raise HTTPException(status_code=404, detail="Row not found")
        await _cascade_delete(collection, doc)
        await db[collection].delete_one({"id": doc_id})
        return {"success": True}

    @r.get("/collections/{collection}/{doc_id}/raw")
    async def raw_row(collection: str, doc_id: str):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        doc = await db[collection].find_one({"id": doc_id}, {"_id": 0, "password_hash": 0, "pin_hash": 0, "pin_enc": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Row not found")
        return {"row": doc, "locked_fields": sorted(LOCKED_FIELDS)}

    @r.patch("/collections/{collection}/{doc_id}")
    async def edit_row(collection: str, doc_id: str, payload: RowEdit, user=Depends(get_current_user)):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        locked = sorted(set(payload.fields) & LOCKED_FIELDS)
        if locked:
            raise HTTPException(status_code=422, detail=f"These fields can't be edited here: {', '.join(locked)}")
        doc = await db[collection].find_one({"id": doc_id}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Row not found")
        changes = {k: {"from": doc.get(k), "to": v} for k, v in payload.fields.items() if doc.get(k) != v}
        if not changes:
            raise HTTPException(status_code=400, detail="Nothing changed")
        ts = datetime.now(timezone.utc).isoformat()
        await db[collection].update_one({"id": doc_id}, {"$set": {**payload.fields, "updated_at": ts}})
        await db.sys_console_audit.insert_one({
            "id": str(uuid.uuid4()), "at": ts, "actor": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")},
            "target_kind": f"db:{collection}", "target_id": doc_id, "target_label": COLLECTIONS[collection]["label"],
            "action": "record_edited", "changes": changes})
        return {"row": await db[collection].find_one({"id": doc_id}, {"_id": 0, "password_hash": 0, "pin_hash": 0, "pin_enc": 0})}

    @r.post("/collections/{collection}/bulk-archive")
    async def bulk_archive(collection: str, payload: BulkOp, user=Depends(get_current_user)):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        if not payload.ids:
            return {"success": True, "archived": 0}
        res = await db[collection].update_many(
            {"id": {"$in": payload.ids}},
            {"$set": {"archived": True,
                      "archived_at": datetime.now(timezone.utc).isoformat(),
                      "archived_by": user["email"]}},
        )
        return {"success": True, "archived": res.modified_count}

    @r.post("/collections/{collection}/bulk-delete")
    async def bulk_delete(collection: str, payload: BulkOp):
        if collection not in COLLECTIONS:
            raise HTTPException(status_code=404, detail="Unknown collection")
        if not payload.ids:
            return {"success": True, "deleted": 0}
        async for doc in db[collection].find({"id": {"$in": payload.ids}}):
            await _cascade_delete(collection, doc)
        res = await db[collection].delete_many({"id": {"$in": payload.ids}})
        return {"success": True, "deleted": res.deleted_count}

    return r
