"""
NEX Dynamic Engine — layout config + label overrides.

Powers Phase 2 (Modular Layout) and Phase 3 (Editable UI Labels) of the
Dynamic Engine architecture. Partners (Will/Rob) can:

  • Reorder & hide any registered section on any admin page — no code changes.
  • Rename any registered UI label live (button text, headers, nav items).

Everything is stored server-side so both partners see the same customizations.
Labels are exposed via a *public* GET endpoint (no auth) so the login screen
can display customized copy too.

Collections
-----------
  layout_config       — one doc per (scope, section_id)
                        { scope, section_id, order, hidden, updated_at, updated_by }
  label_overrides     — one doc per label key
                        { key, value, updated_at, updated_by }

Routes
------
  Public (no auth):
    GET  /api/labels                    → { overrides: { key: value, ... } }

  Admin-authed:
    GET  /api/admin/layout/{scope}      → { scope, items: [{section_id,order,hidden}], updated_at }
    PUT  /api/admin/layout/{scope}      body { items: [...] } — partner-only

    GET  /api/admin/labels              → { overrides: {...}, updated_by, updated_at }
    PUT  /api/admin/labels              body { key, value }   — partner-only
    DELETE /api/admin/labels/{key}      → reset a label       — partner-only
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# MODELS
# ============================================================
class LayoutItem(BaseModel):
    section_id: str
    order: int = 0
    hidden: bool = False


class LayoutIn(BaseModel):
    items: List[LayoutItem] = Field(default_factory=list)


class LabelIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=0, max_length=500)


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_dynamic_engine_router(*, db, get_current_user, require_partner):
    """Returns (public_router, admin_router). Both are already prefixed;
    caller just mounts them on the shared /api router."""
    public = APIRouter(tags=["dynamic-engine"])
    admin = APIRouter(prefix="/admin", tags=["dynamic-engine"])

    # ─── LABELS ──────────────────────────────────────────────
    @public.get("/labels")
    async def public_labels():
        """Zero-auth read so the frontend can bootstrap labels before login.
        Returns a flat { key: value } map. Missing keys fall back to the
        code-defined default on the client."""
        cursor = db.label_overrides.find({}, {"_id": 0, "key": 1, "value": 1})
        overrides = {}
        async for row in cursor:
            overrides[row["key"]] = row["value"]
        return {"overrides": overrides}

    @admin.get("/labels")
    async def admin_list_labels(_=Depends(get_current_user)):
        docs = await db.label_overrides.find({}, {"_id": 0}).sort("key", 1).to_list(length=2000)
        return {"count": len(docs), "items": docs}

    @admin.put("/labels")
    async def admin_upsert_label(payload: LabelIn, current=Depends(require_partner)):
        key = payload.key.strip()
        if not key:
            raise HTTPException(status_code=400, detail="Key required")
        value = payload.value  # allow empty string to blank a label intentionally
        doc = {
            "key": key,
            "value": value,
            "updated_at": _now_iso(),
            "updated_by": current["email"],
        }
        await db.label_overrides.update_one({"key": key}, {"$set": doc}, upsert=True)
        return {"success": True, "label": doc}

    @admin.delete("/labels/{key}")
    async def admin_reset_label(key: str, _=Depends(require_partner)):
        r = await db.label_overrides.delete_one({"key": key})
        return {"success": True, "removed": r.deleted_count}

    # ─── LAYOUT ──────────────────────────────────────────────
    @admin.get("/layout/{scope}")
    async def admin_get_layout(scope: str, _=Depends(get_current_user)):
        docs = await db.layout_config.find(
            {"scope": scope}, {"_id": 0},
        ).sort("order", 1).to_list(length=200)
        return {"scope": scope, "items": docs}

    @admin.put("/layout/{scope}")
    async def admin_set_layout(scope: str, payload: LayoutIn, current=Depends(require_partner)):
        scope = scope.strip()
        if not scope:
            raise HTTPException(status_code=400, detail="Scope required")

        # Replace the layout for this scope atomically-ish (delete + bulk insert).
        # Small collection (< 50 rows per scope), no need for a transaction.
        await db.layout_config.delete_many({"scope": scope})
        now = _now_iso()
        rows = []
        for it in payload.items:
            sid = (it.section_id or "").strip()
            if not sid:
                continue
            rows.append({
                "scope": scope,
                "section_id": sid,
                "order": int(it.order or 0),
                "hidden": bool(it.hidden),
                "updated_at": now,
                "updated_by": current["email"],
            })
        if rows:
            await db.layout_config.insert_many([dict(r) for r in rows])
        # strip _id in case insert_many mutated the dicts
        for r in rows:
            r.pop("_id", None)
        return {"scope": scope, "count": len(rows), "items": rows}

    return public, admin
