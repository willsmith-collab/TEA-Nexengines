"""Ops dashboard — card configs (links + attached quick forms), form builder, records and activity feed."""
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

FIELD_TYPES = ("text", "number", "money", "date", "select", "boolean", "textarea", "email", "phone", "project")

# Built-in actions: base field schema. Submission happens on the frontend against the real endpoint.
BUILTINS: Dict[str, Dict[str, Any]] = {
    "credit_usage": {"name": "Log Credit Usage", "fields": [
        {"key": "project_id", "label": "Project", "type": "project", "required": False},
        {"key": "actual_credits", "label": "Actual credits consumed", "type": "number", "required": True},
        {"key": "note", "label": "Note", "type": "textarea", "required": False},
    ]},
    "credit_topup": {"name": "Purchase Credits", "fields": [
        {"key": "credits", "label": "Credits purchased", "type": "number", "required": True},
        {"key": "cost_usd", "label": "Cost paid (USD)", "type": "money", "required": False},
        {"key": "note", "label": "Note", "type": "textarea", "required": False},
    ]},
    "add_project": {"name": "Add Project", "fields": [
        {"key": "name", "label": "Project name", "type": "text", "required": True},
        {"key": "monthly_fee", "label": "Monthly fee", "type": "money", "required": False},
    ]},
    "add_contact": {"name": "Add Contact", "fields": [
        {"key": "full_name", "label": "Full name", "type": "text", "required": True},
        {"key": "email", "label": "Email", "type": "email", "required": True},
        {"key": "phone", "label": "Phone", "type": "phone", "required": False},
        {"key": "business_name", "label": "Business", "type": "text", "required": False},
        {"key": "industry", "label": "Industry", "type": "text", "required": False},
        {"key": "stage", "label": "Stage", "type": "select", "required": False, "options": ["new", "qualified", "proposal", "won"], "default": "new"},
    ]},
    "send_sms": {"name": "Send SMS", "fields": [
        {"key": "phone", "label": "Phone", "type": "phone", "required": True},
        {"key": "recipient_name", "label": "Recipient name", "type": "text", "required": False},
        {"key": "message", "label": "Message", "type": "textarea", "required": True},
    ]},
    "documents": {"name": "Document Library", "fields": []},
    "messages": {"name": "Message Center", "fields": []},
    "pilot_request": {"name": "Log Pilot Request", "fields": [
        {"key": "full_name", "label": "Full name", "type": "text", "required": True},
        {"key": "organization", "label": "Organization", "type": "text", "required": True},
        {"key": "role", "label": "Role / title", "type": "text", "required": True},
        {"key": "email", "label": "Email", "type": "email", "required": True},
        {"key": "phone", "label": "Phone", "type": "phone", "required": True},
        {"key": "region", "label": "County or region", "type": "text", "required": True},
    ]},
}


class FieldIn(BaseModel):
    key: Optional[str] = Field(default=None, max_length=60)
    label: str = Field(min_length=1, max_length=120)
    type: Literal[FIELD_TYPES] = "text"
    required: bool = False
    options: List[str] = []
    default: Optional[Any] = None
    help: Optional[str] = Field(default="", max_length=300)
    hidden: bool = False
    archived: bool = False


class FormIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(default="", max_length=400)
    fields: List[FieldIn] = []


class CardConfigIn(BaseModel):
    link_href: Optional[str] = Field(default="", max_length=500)
    link_target: Literal["same", "new"] = "new"
    forms: List[str] = []
    label: Optional[str] = Field(default=None, max_length=120)
    description: Optional[str] = Field(default=None, max_length=400)
    status: Optional[str] = Field(default=None, max_length=40)
    counter: Literal["none", "credit_balance", "entries_week"] = "none"
    counter_form: Optional[str] = None
    docs: Optional[Dict[str, Any]] = None  # {"mode": "folder"|"picked", "folder": str, "ids": [str]}


class LayoutIn(BaseModel):
    order: List[str] = Field(default_factory=list, max_length=500)
    hidden: List[str] = Field(default_factory=list, max_length=500)


class PlacementIn(BaseModel):
    target: str = Field(min_length=1, max_length=60)


SYSTEM_CONSOLE_ID = "system_console"


class RecordIn(BaseModel):
    values: Dict[str, Any]


class ActivityIn(BaseModel):
    form_id: str = Field(max_length=80)
    summary: str = Field(max_length=300)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "field"


def _actor(cur: dict) -> dict:
    return {"name": cur.get("name") or cur.get("email") or "", "email": cur.get("email") or ""}


def _merge_builtin(action: str, override: Optional[dict]) -> dict:
    base = BUILTINS[action]
    ov = {f["key"]: f for f in (override or {}).get("fields", [])}
    fields = []
    for i, f in enumerate(base["fields"]):
        o = ov.get(f["key"], {})
        merged = {**f, "help": o.get("help", ""), "hidden": bool(o.get("hidden")) and not f["required"],
                  "label": o.get("label") or f["label"], "default": o.get("default", f.get("default")),
                  "order": o.get("order", i)}
        fields.append(merged)
    fields.sort(key=lambda f: f["order"])
    return {"id": f"builtin:{action}", "kind": "builtin", "action": action,
            "name": (override or {}).get("name") or base["name"], "description": "", "fields": fields}


def _clean_fields(fields: List[FieldIn], previous: List[dict]) -> List[dict]:
    keys = {f["key"] for f in previous}
    out, seen = [], set()
    for f in fields:
        key = f.key if f.key in keys else _slug(f.label)
        while key in seen:
            key += "_2"
        seen.add(key)
        d = f.model_dump()
        d["key"] = key
        if d["type"] == "select":
            d["options"] = [o.strip() for o in d["options"] if o.strip()]
            if not d["options"]:
                raise HTTPException(status_code=400, detail=f"Dropdown '{f.label}' needs at least one option")
        out.append(d)
    # Removed fields are archived (kept for old entries), not deleted.
    for p in previous:
        if p["key"] not in seen:
            out.append({**p, "archived": True})
    return out


def _coerce(field: dict, value: Any) -> Any:
    if value in (None, ""):
        return None
    t = field["type"]
    try:
        if t in ("number", "money"):
            return float(value)
        if t == "boolean":
            return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes", "on")
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"'{field['label']}' must be a number")
    if t == "select" and value not in field.get("options", []):
        raise HTTPException(status_code=400, detail=f"'{field['label']}' must be one of the listed options")
    return str(value).strip()


def build_ops_router(*, db, get_current_user):
    r = APIRouter(prefix="/admin/ops", tags=["ops"])

    def require_partner(cur: dict):
        if cur.get("role") != "partner":
            raise HTTPException(status_code=403, detail="Only the owner can configure cards and forms")

    def require_super_admin(cur: dict):
        if cur.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super Admin only")

    async def _form(form_id: str) -> dict:
        if form_id.startswith("builtin:"):
            action = form_id.split(":", 1)[1]
            if action not in BUILTINS:
                raise HTTPException(status_code=404, detail="Form not found")
            return _merge_builtin(action, await db.nex_forms.find_one({"id": form_id}, {"_id": 0}))
        doc = await db.nex_forms.find_one({"id": form_id, "archived": {"$ne": True}}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Form not found")
        return doc

    # ── Forms ──────────────────────────────────────────────
    @r.get("/forms")
    async def list_forms(_=Depends(get_current_user)):
        overrides = {d["id"]: d async for d in db.nex_forms.find({"kind": "builtin"}, {"_id": 0})}
        builtins = [_merge_builtin(a, overrides.get(f"builtin:{a}")) for a in BUILTINS]
        customs = await db.nex_forms.find({"kind": "custom", "archived": {"$ne": True}}, {"_id": 0}).sort("created_at", 1).to_list(500)
        return {"forms": builtins + customs, "field_types": list(FIELD_TYPES)}

    @r.post("/forms")
    async def create_form(payload: FormIn, cur=Depends(get_current_user)):
        require_partner(cur)
        doc = {"id": str(uuid.uuid4()), "kind": "custom", "name": payload.name.strip(),
               "description": (payload.description or "").strip(), "fields": _clean_fields(payload.fields, []),
               "archived": False, "created_at": _now(), "updated_at": _now()}
        await db.nex_forms.insert_one(dict(doc))
        return doc

    @r.put("/forms/{form_id}")
    async def update_form(form_id: str, payload: FormIn, cur=Depends(get_current_user)):
        require_partner(cur)
        current = await _form(form_id)
        if current["kind"] == "builtin":
            base = {f["key"] for f in BUILTINS[current["action"]]["fields"]}
            fields = [{"key": f.key, "label": f.label, "hidden": f.hidden, "default": f.default,
                       "help": f.help or "", "order": i} for i, f in enumerate(payload.fields) if f.key in base]
            await db.nex_forms.update_one({"id": form_id}, {"$set": {
                "id": form_id, "kind": "builtin", "action": current["action"], "name": payload.name.strip(),
                "fields": fields, "updated_at": _now()}}, upsert=True)
            return await _form(form_id)
        await db.nex_forms.update_one({"id": form_id}, {"$set": {
            "name": payload.name.strip(), "description": (payload.description or "").strip(),
            "fields": _clean_fields(payload.fields, current["fields"]), "updated_at": _now()}})
        return await _form(form_id)

    @r.delete("/forms/{form_id}")
    async def delete_form(form_id: str, cur=Depends(get_current_user)):
        require_partner(cur)
        if form_id.startswith("builtin:"):
            await db.nex_forms.delete_one({"id": form_id})
            return {"success": True, "reset": True}
        res = await db.nex_forms.update_one({"id": form_id}, {"$set": {"archived": True, "updated_at": _now()}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Form not found")
        return {"success": True}

    # ── Records (custom forms) ─────────────────────────────
    @r.post("/forms/{form_id}/records")
    async def add_record(form_id: str, payload: RecordIn, cur=Depends(get_current_user)):
        form = await _form(form_id)
        if form["kind"] != "custom":
            raise HTTPException(status_code=400, detail="Built-in forms save to their own module")
        values = {}
        for f in form["fields"]:
            if f.get("archived"):
                continue
            v = _coerce(f, payload.values.get(f["key"]))
            if f.get("required") and v is None:
                raise HTTPException(status_code=400, detail=f"'{f['label']}' is required")
            values[f["key"]] = v
        rec = {"id": str(uuid.uuid4()), "form_id": form_id, "values": values, "created_by": _actor(cur), "created_at": _now()}
        await db.nex_form_records.insert_one(dict(rec))
        first = next((str(v) for v in values.values() if v not in (None, "")), "")
        await db.nex_activity.insert_one({"id": str(uuid.uuid4()), "form_id": form_id, "form_name": form["name"],
                                          "summary": f"{form['name']}: {first}"[:300], "actor": _actor(cur), "at": rec["created_at"]})
        return rec

    @r.get("/forms/{form_id}/records")
    async def list_records(form_id: str, q: Optional[str] = None, date_from: Optional[str] = None,
                           date_to: Optional[str] = None, limit: int = 500, _=Depends(get_current_user)):
        form = await _form(form_id)
        query: Dict[str, Any] = {"form_id": form_id}
        if date_from or date_to:
            query["created_at"] = {**({"$gte": date_from} if date_from else {}), **({"$lte": date_to + "T23:59:59"} if date_to else {})}
        rows = await db.nex_form_records.find(query, {"_id": 0}).sort("created_at", -1).to_list(min(limit, 2000))
        if q:
            ql = q.lower()
            rows = [x for x in rows if ql in " ".join(str(v) for v in x["values"].values()).lower() or ql in x["created_by"]["name"].lower()]
        return {"form": form, "records": rows}

    @r.delete("/records/{record_id}")
    async def delete_record(record_id: str, _=Depends(get_current_user)):
        res = await db.nex_form_records.delete_one({"id": record_id})
        if not res.deleted_count:
            raise HTTPException(status_code=404, detail="Record not found")
        return {"success": True}

    # ── Activity feed + counters ───────────────────────────
    @r.post("/activity")
    async def log_activity(payload: ActivityIn, cur=Depends(get_current_user)):
        form = await _form(payload.form_id)
        doc = {"id": str(uuid.uuid4()), "form_id": payload.form_id, "form_name": form["name"],
               "summary": payload.summary, "actor": _actor(cur), "at": _now()}
        await db.nex_activity.insert_one(dict(doc))
        return doc

    @r.get("/activity")
    async def list_activity(limit: int = 15, _=Depends(get_current_user)):
        return {"items": await db.nex_activity.find({}, {"_id": 0}).sort("at", -1).to_list(min(limit, 100))}

    @r.get("/counters")
    async def counters(_=Depends(get_current_user)):
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        rows = db.nex_form_records.aggregate([{"$match": {"created_at": {"$gte": since}}},
                                              {"$group": {"_id": "$form_id", "n": {"$sum": 1}}}])
        return {"entries_week": {x["_id"]: x["n"] async for x in rows}}

    # ── Per-user board layout (card order + removed cards) ─
    @r.get("/layout")
    async def get_layout(cur=Depends(get_current_user)):
        doc = await db.nex_user_layouts.find_one({"user_id": cur["id"]}, {"_id": 0}) or {}
        return {"order": doc.get("order", []), "hidden": doc.get("hidden", []), "updated_at": doc.get("updated_at")}

    @r.put("/layout")
    async def save_layout(payload: LayoutIn, cur=Depends(get_current_user)):
        doc = {"user_id": cur["id"], "order": payload.order, "hidden": payload.hidden, "updated_at": _now()}
        await db.nex_user_layouts.update_one({"user_id": cur["id"]}, {"$set": doc}, upsert=True)
        return {"order": payload.order, "hidden": payload.hidden, "updated_at": doc["updated_at"]}

    # ── Card placement (engine / System Console) — SA only ─
    @r.put("/placement/{cap_id}")
    async def move_card(cap_id: str, payload: PlacementIn, cur=Depends(get_current_user)):
        require_super_admin(cur)
        schema = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0, "verticals.id": 1}) or {}
        valid = {v["id"] for v in schema.get("verticals", [])} | {SYSTEM_CONSOLE_ID}
        if payload.target not in valid:
            raise HTTPException(status_code=400, detail="Unknown destination")
        await db.nex_card_configs.update_one({"cap_id": cap_id}, {
            "$set": {"cap_id": cap_id, "vertical_id": payload.target, "placed_at": _now(), "placed_by": _actor(cur)},
            "$unset": {"deleted_at": "", "deleted_by": ""}}, upsert=True)
        return {"cap_id": cap_id, "vertical_id": payload.target}

    @r.delete("/placement/{cap_id}")
    async def delete_console_item(cap_id: str, cur=Depends(get_current_user)):
        require_super_admin(cur)
        cfg = await db.nex_card_configs.find_one({"cap_id": cap_id}, {"_id": 0}) or {}
        in_console = cfg.get("vertical_id") == SYSTEM_CONSOLE_ID or (cap_id.startswith("sys_") and not cfg.get("vertical_id"))
        if not in_console:
            raise HTTPException(status_code=400, detail="Only System Console items can be deleted")
        await db.nex_card_configs.update_one({"cap_id": cap_id}, {
            "$set": {"cap_id": cap_id, "deleted_at": _now(), "deleted_by": _actor(cur)}}, upsert=True)
        return {"success": True}

    # ── Card configs ───────────────────────────────────────
    @r.get("/cards")
    async def list_cards(_=Depends(get_current_user)):
        return {"cards": {d["cap_id"]: d for d in await db.nex_card_configs.find({}, {"_id": 0}).to_list(500)}}

    @r.put("/cards/{cap_id}")
    async def save_card(cap_id: str, payload: CardConfigIn, cur=Depends(get_current_user)):
        require_partner(cur)
        href = (payload.link_href or "").strip()
        if href and not (href.startswith("/") or href.startswith("https://") or href.startswith("http://")):
            raise HTTPException(status_code=400, detail="Link must be a system page (/admin/...) or a full https:// URL")
        for fid in payload.forms:
            await _form(fid)
        doc = {"cap_id": cap_id, **payload.model_dump(), "link_href": href, "updated_at": _now(), "updated_by": _actor(cur)}
        await db.nex_card_configs.update_one({"cap_id": cap_id}, {"$set": doc}, upsert=True)
        return doc

    return r
