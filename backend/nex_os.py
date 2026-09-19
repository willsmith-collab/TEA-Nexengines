"""
NexEngines Operating System (NDS-1) — schema-driven core layout backend.

Locks in the trademarked 4-tier structural model:

  Tier 0 — Global Header + Vertical Selector (3 verticals)
  Tier 1 — Real-Time KPI Pulse Bar (4 uniform metric cards) + Live System Feed
  Tier 2 — 10-Step Revenue Flow (2x5 numbered grid, clickable modals)
  Tier 3 — 20-Capability Full Platform Roadmap (3-column grid, status pills)

The entire layout is driven by a single MongoDB document ("nex_os_schema")
so every label, KPI definition, workflow step, and capability tile can be
edited live from /admin/nds without a code change.

Collections
-----------
  nex_os_schema — single document, keyed by version=1
    { version, brand, verticals: [ { id, label, kpis[4], steps[10],
      capabilities[20], demo }, ... ] }

Routes
------
  Public:
    GET  /api/nex-os/schema                       → { schema }
    GET  /api/nex-os/kpis?vertical=<id>           → { vertical, kpis: [{id,value,label,delta,tone}] }
    GET  /api/nex-os/live-feed?vertical=<id>      → { vertical, events: [{id,ts,message,tone}] }
    GET  /api/nex-os/step-records?vertical=&step= → { vertical, step, records: [...] }

  Admin (partner-only writes):
    GET  /api/admin/nex-os/schema                 → returns the current schema
    PUT  /api/admin/nex-os/schema                 → replaces the schema doc
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# DEFAULT SCHEMA — seeded on startup (idempotent)
# ============================================================
def _default_schema() -> Dict[str, Any]:
    """The canonical NDS-1 seed. Every vertical is a full clone of the same
    4-tier layout — only labels, icons and demo values change."""
    def steps(labels: List[str]) -> List[Dict[str, Any]]:
        return [
            {
                "id": f"{i+1:02d}",
                "title": labels[i],
                "score": 10,
                "cta": "Open",
                "coaching": f"{labels[i]} · standardized workflow step in the NexEngines revenue lifecycle.",
            }
            for i in range(10)
        ]

    def caps(pairs: List[tuple]) -> List[Dict[str, Any]]:
        # pairs is a list of (label, status, tone)
        out = []
        for i, (label, status, tone) in enumerate(pairs):
            out.append({
                "id": f"cap_{i+1:02d}",
                "label": label,
                "status": status,
                "tone": tone,  # "live" | "wip" | "queued" | "dim"
            })
        return out

    STEP_LABELS = [
        "Inbound Intake / Request",
        "Dispatch / Scheduling / Routing",
        "On-Site Inspection / Assessment",
        "Digital Estimate / Agreement Sign-Off",
        "Execution & Tracking (Parts/Labor/Time)",
        "Verification & Media Upload",
        "Invoice Generation",
        "Immediate Payment Capture",
        "Ledger & Financial Sync",
        "Closeout, Review & Automated Rebooking",
    ]

    CAPS_20 = [
        ("CRM",                       "LIVE IN SESSION",   "live"),
        ("Dynamic Intake",            "FORM → CRM IN OS",  "live"),
        ("Stripe Payments",           "LIVE IN SESSION",   "live"),
        ("Automated Invoicing",       "LIVE IN SESSION",   "live"),
        ("Job Board",                 "0 BOOKED",          "queued"),
        ("Real-Time Analytics",       "STREAMING",         "live"),
        ("Workflow Logic",            "SCHEMA-DRIVEN",     "live"),
        ("Natural-Language UI Mods",  "WIP",               "wip"),
        ("Role-Based Access",         "PARTNER / STAFF",   "live"),
        ("Custom Schema",             "EDITABLE",          "live"),
        ("Inventory Catalog",         "QUEUED",            "queued"),
        ("SMS Dispatch",              "LIVE IN SESSION",   "live"),
        ("Document Center",           "LIVE IN SESSION",   "live"),
        ("Client Micro-Landings",     "LIVE IN SESSION",   "live"),
        ("Timeline Audit Trail",      "LIVE IN SESSION",   "live"),
        ("Finance Ledger",            "LIVE IN SESSION",   "live"),
        ("Distributions",             "LIVE IN SESSION",   "live"),
        ("Forecast Engine",           "STREAMING",         "live"),
        ("Automated Rebooking",       "QUEUED",            "queued"),
        ("Client Retention Loops",    "WIP",               "wip"),
    ]

    return {
        "version": 1,
        "brand": {
            "name": "NexEngines",
            "status": "LIVE",
            "environment": "sandbox",
            "wordmark": "NEX//",
        },
        "verticals": [
            {
                "id": "field_services",
                "label": "FIELD SERVICES",
                "tagline": "HVAC · Plumbing · Electrical · Refrigeration",
                "accent": "gold",
                "kpis": [
                    {"id": "revenue",   "label": "REVENUE BOOKED",   "icon": "dollar",    "format": "currency", "source": "field_services.revenue",   "demo": 128420},
                    {"id": "volume",    "label": "OPEN JOBS",        "icon": "briefcase", "format": "int",      "source": "field_services.open_jobs", "demo": 47},
                    {"id": "capacity",  "label": "TECHS DISPATCHED", "icon": "users",     "format": "int",      "source": "field_services.techs",     "demo": 12},
                    {"id": "unit_econ", "label": "AVG TICKET",       "icon": "receipt",   "format": "currency", "source": "field_services.avg_ticket","demo": 2732},
                ],
                "steps": steps(STEP_LABELS),
                "capabilities": caps(CAPS_20),
                "demo_feed": [
                    "Payment captured for Delgado Refrigeration — $189",
                    "Tech dispatched to 4421 Ellis Ave — HVAC no-cool",
                    "Estimate signed by Rodriguez Plumbing — $2,412",
                    "Invoice generated · INV-1093 · Alvarez Electrical",
                    "New intake · 214-555-1029 · water heater leak",
                ],
            },
            {
                "id": "legal_finance",
                "label": "LEGAL & FINANCE",
                "tagline": "Firms · Accountants · Advisors",
                "accent": "blue",
                "kpis": [
                    {"id": "revenue",   "label": "BILLABLE YIELD",   "icon": "dollar",    "format": "currency", "source": "legal_finance.revenue",    "demo": 384210},
                    {"id": "volume",    "label": "ACTIVE CASES",     "icon": "briefcase", "format": "int",      "source": "legal_finance.cases",      "demo": 63},
                    {"id": "capacity",  "label": "STAFF ACTIVE",     "icon": "users",     "format": "int",      "source": "legal_finance.staff",      "demo": 8},
                    {"id": "unit_econ", "label": "RETENTION INDEX",  "icon": "receipt",   "format": "percent",  "source": "legal_finance.retention",  "demo": 92},
                ],
                "steps": steps([
                    "Inbound Consultation Request",
                    "Conflict Check & Case Routing",
                    "Discovery & Initial Assessment",
                    "Engagement Letter / E-Sign",
                    "Matter Execution (Hours/Filings)",
                    "Documentation & Evidence Upload",
                    "Invoice / Retainer Draw",
                    "Immediate Payment Capture",
                    "Trust Ledger Reconciliation",
                    "Case Closeout & Referral Loop",
                ]),
                "capabilities": caps(CAPS_20),
                "demo_feed": [
                    "Retainer captured for Whitmore Estate — $5,000",
                    "New matter opened · Corp Restructure · Halcyon Ltd",
                    "Engagement letter signed · Chen v. Partners",
                    "Invoice generated · MAT-2201 · 11.5 billable hrs",
                    "Consultation booked · 972-555-0134 · IP dispute",
                ],
            },
            {
                "id": "health_wellness",
                "label": "HEALTH & WELLNESS",
                "tagline": "Clinics · Med-Spa · Concierge Practices",
                "accent": "gold",
                "kpis": [
                    {"id": "revenue",   "label": "REVENUE CAPTURED", "icon": "dollar",    "format": "currency", "source": "health_wellness.revenue", "demo": 92840},
                    {"id": "volume",    "label": "ACTIVE PATIENTS",  "icon": "briefcase", "format": "int",      "source": "health_wellness.patients","demo": 218},
                    {"id": "capacity",  "label": "STAFF ACTIVE",     "icon": "users",     "format": "int",      "source": "health_wellness.staff",   "demo": 14},
                    {"id": "unit_econ", "label": "AVG VISIT",        "icon": "receipt",   "format": "currency", "source": "health_wellness.avg_visit","demo": 426},
                ],
                "steps": steps([
                    "New Patient Intake / Booking",
                    "Insurance / Eligibility Verification",
                    "Consultation & Assessment",
                    "Treatment Plan Sign-Off",
                    "Procedure / Session Execution",
                    "Chart Notes & Media Upload",
                    "Superbill / Invoice Generation",
                    "Point-of-Care Payment Capture",
                    "Ledger & Insurance Sync",
                    "Follow-Up & Retention Sequence",
                ]),
                "capabilities": caps(CAPS_20),
                "demo_feed": [
                    "Visit charged · Ramos, M. · $340",
                    "New patient booked · 214-555-8802 · consult",
                    "Plan signed · Botox series · Patient 8821",
                    "Superbill created · SB-4501 · $520",
                    "Follow-up sequence started · 12 patients queued",
                ],
            },
        ],
        "updated_at": _now_iso(),
        "updated_by": "system",
    }


# ============================================================
# PYDANTIC MODELS
# ============================================================
class SchemaIn(BaseModel):
    schema_: Dict[str, Any] = Field(alias="schema")

    class Config:
        populate_by_name = True


# ============================================================
# HELPERS — live KPI calculators for the Field Services vertical
# (other verticals fall back to schema `demo` values so admins
# can wire real sources in later without a code change.)
# ============================================================
async def _compute_kpi_values(db, vertical_id: str, kpi_defs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compute live values for each KPI. Falls back to `demo` when a source
    has no data yet, so the pitch view is never empty."""
    out: List[Dict[str, Any]] = []

    # Field Services — wire to real CRM / finance collections when available.
    live_values: Dict[str, Optional[float]] = {}
    if vertical_id == "field_services":
        try:
            since = datetime.now(timezone.utc) - timedelta(days=30)
            since_iso = since.isoformat()
            # Revenue = sum of positive finance_transactions.amount in last 30d
            pipeline = [
                {"$match": {"created_at": {"$gte": since_iso}, "amount": {"$gt": 0}}},
                {"$group": {"_id": None, "total": {"$sum": "$amount"}, "count": {"$sum": 1}}},
            ]
            agg = await db.finance_transactions.aggregate(pipeline).to_list(length=1)
            if agg:
                live_values["revenue"] = float(agg[0].get("total") or 0)
                cnt = int(agg[0].get("count") or 0)
                live_values["unit_econ"] = (live_values["revenue"] / cnt) if cnt else None
            # Open jobs proxy — CRM contacts not marked closed
            live_values["volume"] = await db.crm_contacts.count_documents(
                {"status": {"$nin": ["closed", "lost", "archived"]}}
            )
            # Techs dispatched proxy — distinct staff/partner users
            live_values["capacity"] = await db.users.count_documents(
                {"role": {"$in": ["partner", "staff"]}}
            )
        except Exception:
            pass  # fall through to demo values

    for k in kpi_defs:
        v = live_values.get(k["id"])
        value = v if v is not None else k.get("demo")
        out.append({
            "id": k["id"],
            "label": k.get("label", ""),
            "icon": k.get("icon", "dot"),
            "format": k.get("format", "int"),
            "value": value,
            "delta": None,     # placeholder for future trend arrows
            "tone": "up",
            "is_live": v is not None,
        })
    return out


async def _compute_live_feed(db, vertical_id: str, schema_vertical: Dict[str, Any]) -> List[Dict[str, Any]]:
    """For Field Services pull real timeline events (most-recent 20). For
    other verticals use the schema-defined demo feed so the OS always
    streams something."""
    events: List[Dict[str, Any]] = []
    if vertical_id == "field_services":
        try:
            cursor = db.crm_timeline_events.find(
                {}, {"_id": 0, "id": 1, "kind": 1, "at": 1, "actor_email": 1, "meta": 1},
            ).sort("at", -1).limit(20)
            async for row in cursor:
                kind = row.get("kind", "event")
                meta = row.get("meta") or {}
                summary = (
                    meta.get("summary")
                    or meta.get("note")
                    or meta.get("title")
                    or f"{kind.replace('_', ' ').title()}"
                )
                events.append({
                    "id": row.get("id") or f"ev_{len(events)+1}",
                    "ts": row.get("at"),
                    "message": summary,
                    "tone": _tone_for_kind(kind),
                })
        except Exception:
            pass

    if not events:
        demo = schema_vertical.get("demo_feed") or []
        now = datetime.now(timezone.utc)
        for i, msg in enumerate(demo):
            events.append({
                "id": f"demo_{vertical_id}_{i}",
                "ts": (now - timedelta(minutes=i * 3)).isoformat(),
                "message": msg,
                "tone": "info" if i % 2 else "gold",
            })
    return events


def _tone_for_kind(kind: str) -> str:
    if "payment" in kind or "invoice" in kind:
        return "gold"
    if "contact_created" in kind or "intake" in kind:
        return "info"
    if "note" in kind or "updated" in kind:
        return "dim"
    return "info"


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_nex_os_router(*, db, get_current_user, require_partner):
    """Returns (public_router, admin_router). Caller mounts both onto /api."""
    public = APIRouter(prefix="/nex-os", tags=["nex-os"])
    admin = APIRouter(prefix="/admin/nex-os", tags=["nex-os"])

    # ─── Schema (public read) ────────────────────────────────
    @public.get("/schema")
    async def public_schema():
        doc = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        if not doc:
            doc = _default_schema()
            await db.nex_os_schema.insert_one({**doc})
        return {"schema": doc}

    @admin.get("/schema")
    async def admin_schema(_=Depends(get_current_user)):
        doc = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        if not doc:
            doc = _default_schema()
            await db.nex_os_schema.insert_one({**doc})
        return {"schema": doc}

    @admin.put("/schema")
    async def admin_replace_schema(payload: SchemaIn, current=Depends(require_partner)):
        incoming = payload.schema_
        if not isinstance(incoming, dict) or "verticals" not in incoming:
            raise HTTPException(status_code=400, detail="Invalid schema payload")
        incoming["version"] = 1
        incoming["updated_at"] = _now_iso()
        incoming["updated_by"] = current["email"]
        await db.nex_os_schema.update_one(
            {"version": 1}, {"$set": incoming}, upsert=True,
        )
        saved = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        return {"success": True, "schema": saved}

    @admin.post("/schema/reset")
    async def admin_reset_schema(current=Depends(require_partner)):
        """Nuke-and-reseed for when the schema gets into a bad state."""
        fresh = _default_schema()
        fresh["updated_by"] = current["email"]
        await db.nex_os_schema.replace_one({"version": 1}, fresh, upsert=True)
        return {"success": True, "schema": fresh}

    # ─── Live-data endpoints (public read, keyed by vertical) ─
    async def _load_vertical(vertical_id: str) -> Dict[str, Any]:
        doc = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        if not doc:
            doc = _default_schema()
            await db.nex_os_schema.insert_one({**doc})
        for v in doc.get("verticals", []):
            if v.get("id") == vertical_id:
                return v
        raise HTTPException(status_code=404, detail=f"Vertical '{vertical_id}' not found")

    @public.get("/kpis")
    async def public_kpis(vertical: str = Query(...)):
        v = await _load_vertical(vertical)
        return {"vertical": vertical, "kpis": await _compute_kpi_values(db, vertical, v.get("kpis", []))}

    @public.get("/live-feed")
    async def public_live_feed(vertical: str = Query(...)):
        v = await _load_vertical(vertical)
        return {"vertical": vertical, "events": await _compute_live_feed(db, vertical, v)}

    @public.get("/step-records")
    async def public_step_records(vertical: str = Query(...), step: str = Query(...)):
        v = await _load_vertical(vertical)
        # Find the requested step
        step_def = next((s for s in v.get("steps", []) if s.get("id") == step), None)
        if not step_def:
            raise HTTPException(status_code=404, detail=f"Step '{step}' not found")

        records: List[Dict[str, Any]] = []
        # Field Services + step 01 → pull recent CRM contacts as "intakes"
        if vertical == "field_services" and step == "01":
            try:
                cursor = db.crm_contacts.find(
                    {}, {"_id": 0, "id": 1, "name": 1, "business": 1, "phone": 1, "last_activity_at": 1},
                ).sort("last_activity_at", -1).limit(10)
                async for row in cursor:
                    records.append({
                        "id": row.get("id"),
                        "label": row.get("name") or row.get("business") or "Untitled",
                        "sub": row.get("business") or row.get("phone") or "",
                        "at": row.get("last_activity_at"),
                    })
            except Exception:
                pass

        if not records:
            # Demo fallback so the modal is never blank on the pitch view.
            for i in range(3):
                records.append({
                    "id": f"demo_{step}_{i}",
                    "label": f"{step_def['title'][:32]} · Sample {i+1}",
                    "sub": "Demo record — will populate live once wired",
                    "at": _now_iso(),
                })
        return {
            "vertical": vertical,
            "step": step,
            "step_title": step_def.get("title"),
            "coaching": step_def.get("coaching"),
            "score": step_def.get("score", 10),
            "cta": step_def.get("cta", "Open"),
            "records": records,
        }

    return public, admin


# ============================================================
# STARTUP — idempotent seed
# ============================================================
async def ensure_nex_os_schema(db) -> None:
    """Insert the default schema doc if none exists. Safe to call on every
    boot; no-op when already seeded."""
    existing = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
    if not existing:
        await db.nex_os_schema.insert_one({**_default_schema()})
