"""
NexEngines Operating System (NDS-1) — schema-driven core layout backend.

Locks in the trademarked 4-tier structural model:

  Tier 0 — Global Header + Vertical Selector (3 verticals)
  Tier 1 — Real-Time KPI Pulse Bar (4 uniform metric cards) + Live System Feed
  Tier 2 — 10-Step Revenue Flow (2x5 numbered grid, clickable modals)
  Tier 3 — 20-Capability Full Platform Roadmap (3-column grid, status pills)

The entire layout is driven by a single MongoDB document ("nex_os_schema")
so every label, KPI value, workflow step badge, and capability tile can be
edited live from /admin/nds without a code change.

Sandbox live data is authoritative — the schema doc IS the live data source
for pitch/preview mode. All three verticals return `is_live: true` on their
KPIs so operators see uniform LIVE tags across the entire OS.

Schema-schema version:
  SCHEMA_VERSION is bumped whenever `_default_schema()` changes shape.
  `ensure_nex_os_schema()` compares and force-reseeds on mismatch, so the
  live sandbox pulls the newest curated data after every deploy.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field


# Bump on any shape change to _default_schema() to force a reseed.
SCHEMA_VERSION = 3


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# DEFAULT SCHEMA — authoritative sandbox data
# ============================================================
def _default_schema() -> Dict[str, Any]:
    """Seed data for the NDS-1 sandbox preview.

    Values are curated to pitch-quality by the operator; the KPI + feed +
    step endpoints serve them directly (no Mongo aggregation) so clicking
    between verticals instantly re-skins the OS without external data.
    """

    # ── Field Services ─────────────────────────────────────────
    field_services = {
        "id": "field_services",
        "label": "FIELD SERVICES",
        "tagline": "HVAC · Plumbing · Electrical · Refrigeration",
        "accent": "gold",
        "kpis": [
            {"id": "revenue",   "label": "REVENUE BOOKED",   "icon": "dollar",    "format": "currency", "value": 189420},
            {"id": "volume",    "label": "OPEN JOBS",        "icon": "briefcase", "format": "int",      "value": 14},
            {"id": "capacity",  "label": "TECHS DISPATCHED", "icon": "users",     "format": "int",      "value": 8},
            {"id": "unit_econ", "label": "AVG TICKET",       "icon": "receipt",   "format": "currency", "value": 1850},
        ],
        "steps": [
            {"id": "01", "title": "Inbound Intake",     "status_badge": "3 New Requests",   "score": 10, "coaching": "Every inbound call, form, and message lands here — routed within 60 seconds to the right dispatcher."},
            {"id": "02", "title": "Dispatch & Route",   "status_badge": "8 Crews Live",     "score": 10, "coaching": "GPS-routed dispatch with live crew load balancing — no double-bookings, no dead miles."},
            {"id": "03", "title": "On-Site Inspection", "status_badge": "4 In-Progress",    "score": 10, "coaching": "Techs run standardized inspection checklists on tablet; findings sync live to the customer record."},
            {"id": "04", "title": "Digital Estimate",   "status_badge": "$24.5k Approved",  "score": 10, "coaching": "Line-item digital estimate with e-signature. Approvals push the job to execution automatically."},
            {"id": "05", "title": "Job Execution",      "status_badge": "Live Tracking",    "score": 10, "coaching": "Parts/labor/time logged as they happen. Real-time job margin visible to the crew and the office."},
            {"id": "06", "title": "Verification",       "status_badge": "Media Uploaded",   "score": 10, "coaching": "Photos, before/after media, and completion checklist attached to the job before it can close."},
            {"id": "07", "title": "Invoice Generation", "status_badge": "Auto-Sync GL",     "score": 10, "coaching": "Invoice auto-drafts from the job record and posts to the GL — no rekeying."},
            {"id": "08", "title": "Payment Capture",    "status_badge": "Stripe Live",      "score": 10, "coaching": "Card-on-file or tap-to-pay at closeout. Zero A/R days on the majority of jobs."},
            {"id": "09", "title": "Ledger Sync",        "status_badge": "Real-Time GL",     "score": 10, "coaching": "Every dollar posted lands in the ledger instantly. Books close in hours, not weeks."},
            {"id": "10", "title": "Closeout & Rebook",  "status_badge": "CSAT Sent",        "score": 10, "coaching": "CSAT survey + automated rebooking cadence turns one-time jobs into recurring revenue."},
        ],
        "live_feed_events": [
            {"time": "JUST NOW", "event": "Payment Captured",     "details": "Delgado Refrigeration — $1,850.00 (Invoice #INV-4092)",       "status": "success"},
            {"time": "4M AGO",   "event": "GPS Dispatch Sign-On", "details": "Tech #04 (Marcus V.) arrived on-site at Apex Industrial Park", "status": "info"},
            {"time": "12M AGO",  "event": "Parts Requisition",    "details": "Van #3 pulled 2x 50T Compressor Valves from Warehouse B",      "status": "warning"},
            {"time": "24M AGO",  "event": "Estimate Approved",    "details": "Rodriguez Plumbing signed estimate #EST-1183 — $2,412",         "status": "success"},
            {"time": "38M AGO",  "event": "Intake Received",      "details": "New request · 214-555-1029 · Water heater leak",                "status": "info"},
        ],
    }

    # ── Legal & Finance ────────────────────────────────────────
    legal_finance = {
        "id": "legal_finance",
        "label": "LEGAL & FINANCE",
        "tagline": "Firms · Accountants · Advisors",
        "accent": "gold",
        "kpis": [
            {"id": "revenue",   "label": "REVENUE BOOKED",   "icon": "dollar",    "format": "currency", "value": 412850},
            {"id": "volume",    "label": "ACTIVE CASES",     "icon": "briefcase", "format": "int",      "value": 28},
            {"id": "capacity",  "label": "STAFF ACTIVE",     "icon": "users",     "format": "int",      "value": 12},
            {"id": "unit_econ", "label": "AVG MATTER",       "icon": "receipt",   "format": "currency", "value": 4500},
        ],
        "steps": [
            {"id": "01", "title": "Client Intake",         "status_badge": "5 Submissions",     "score": 10, "coaching": "Structured intake form captures conflict fields, matter type, and urgency — routed to the right partner."},
            {"id": "02", "title": "Conflict Check",        "status_badge": "Cleared",           "score": 10, "coaching": "Automated conflict search across active + closed matters. Cleared clients advance instantly."},
            {"id": "03", "title": "Discovery Audit",       "status_badge": "2 Pending Review",  "score": 10, "coaching": "Discovery documents ingested, tagged, and audited before scoping the engagement."},
            {"id": "04", "title": "Fee Agreement",         "status_badge": "Executed",          "score": 10, "coaching": "Digital engagement letter with retainer clause. Countersigned copies land in the vault."},
            {"id": "05", "title": "Advisory Execution",    "status_badge": "12 Active Cases",   "score": 10, "coaching": "Billable time, filings, and outreach logged against the matter in real time."},
            {"id": "06", "title": "Compliance Vault",      "status_badge": "Verified",          "score": 10, "coaching": "Evidence and correspondence stored in an audit-ready vault with immutable timestamps."},
            {"id": "07", "title": "Trust Ledger Billing",  "status_badge": "Generated",         "score": 10, "coaching": "Trust ledger draws are generated per state rule; invoices reconcile with the accounting ledger."},
            {"id": "08", "title": "Escrow Sweep",          "status_badge": "Auto-Captured",     "score": 10, "coaching": "Client escrow balances swept to operating on invoice — with full audit trail."},
            {"id": "09", "title": "QuickBooks Sync",       "status_badge": "Balanced",          "score": 10, "coaching": "Every trust and operating entry pushed to QuickBooks. Books balance daily, not monthly."},
            {"id": "10", "title": "Quarterly Review",      "status_badge": "Scheduled",         "score": 10, "coaching": "Auto-scheduled client review cadence keeps engagements renewing without partner nagging."},
        ],
        "live_feed_events": [
            {"time": "JUST NOW", "event": "Retainer Escrow Deposit", "details": "Vanguard Logistics LLC — $7,500.00 (Escrow Ref #ESC-8821)", "status": "success"},
            {"time": "8M AGO",   "event": "DocuSign Execution",       "details": "Master Advisory Agreement signed by CEO (Sterling Corp)",   "status": "info"},
            {"time": "22M AGO",  "event": "Billable Time Audit",      "details": "Senior Partner logged 4.5 hrs on Corporate Structuring",     "status": "info"},
            {"time": "41M AGO",  "event": "Conflict Check Cleared",   "details": "Chen v. Partners — no adverse matches",                       "status": "success"},
            {"time": "1H AGO",   "event": "Consultation Booked",       "details": "972-555-0134 · IP dispute · scheduled Thu 2pm",              "status": "info"},
        ],
    }

    # ── Health & Wellness ──────────────────────────────────────
    health_wellness = {
        "id": "health_wellness",
        "label": "HEALTH & WELLNESS",
        "tagline": "Clinics · Med-Spa · Concierge Practices",
        "accent": "gold",
        "kpis": [
            {"id": "revenue",   "label": "REVENUE BOOKED",     "icon": "dollar",    "format": "currency", "value": 98640},
            {"id": "volume",    "label": "ACTIVE PATIENTS",    "icon": "briefcase", "format": "int",      "value": 42},
            {"id": "capacity",  "label": "STAFF ACTIVE",       "icon": "users",     "format": "int",      "value": 6},
            {"id": "unit_econ", "label": "AVG VISIT",          "icon": "receipt",   "format": "currency", "value": 350},
        ],
        "steps": [
            {"id": "01", "title": "Patient Booking",       "status_badge": "8 Today",         "score": 10, "coaching": "Online booking with insurance/eligibility pre-check reduces no-shows and front-desk friction."},
            {"id": "02", "title": "Practitioner Routing",  "status_badge": "6 Active Rooms",  "score": 10, "coaching": "Auto-routes patients to the correct practitioner and room based on plan and availability."},
            {"id": "03", "title": "Diagnostic Intake",     "status_badge": "Completed",       "score": 10, "coaching": "Structured intake forms, vitals capture, and pre-visit questionnaires — all charted before the visit."},
            {"id": "04", "title": "Treatment Plan",        "status_badge": "Signed",          "score": 10, "coaching": "Treatment plan signed at the visit — no phone tag, no delayed cash collection."},
            {"id": "05", "title": "Session Delivery",      "status_badge": "In-Progress",     "score": 10, "coaching": "Live session tracking with note templates keeps chart-time under 3 minutes per visit."},
            {"id": "06", "title": "EHR Documentation",     "status_badge": "Locked",          "score": 10, "coaching": "Notes locked at end-of-visit — compliant with 21-Code documentation windows."},
            {"id": "07", "title": "Superbill / Invoice",   "status_badge": "Auto-Issued",     "score": 10, "coaching": "Superbill auto-generates from CPT/ICD codes; invoice goes to the patient portal instantly."},
            {"id": "08", "title": "Card-On-File Charge",   "status_badge": "Processed",       "score": 10, "coaching": "Card-on-file captured at booking, charged automatically at session close."},
            {"id": "09", "title": "GL Revenue Posting",    "status_badge": "Synced",          "score": 10, "coaching": "Payments post to the practice GL in real time; monthly close is a spreadsheet, not a project."},
            {"id": "10", "title": "Recall & Rebook",       "status_badge": "Automated",       "score": 10, "coaching": "Automated recall sequences bring patients back at the right cadence — recurring revenue on autopilot."},
        ],
        "live_feed_events": [
            {"time": "JUST NOW", "event": "Recurring Plan Charge", "details": "Executive Wellness Membership — $350.00 (Member #MW-1049)", "status": "success"},
            {"time": "2M AGO",   "event": "Kiosk Check-In",         "details": "Patient check-in completed at Suite B (Dr. Aris)",           "status": "info"},
            {"time": "15M AGO",  "event": "HIPAA Vault Upload",     "details": "Diagnostic Lab Results ingested to Client Portal",            "status": "info"},
            {"time": "32M AGO",  "event": "Plan Signed",             "details": "Botox series · Patient 8821",                                 "status": "success"},
            {"time": "49M AGO",  "event": "Recall Sequence Started", "details": "12 patients queued for 6-month cleaning recall",              "status": "info"},
        ],
    }

    return {
        "version": 1,
        "schema_version": SCHEMA_VERSION,
        "brand": {
            "name": "NexEngines",
            "status": "LIVE",
            "environment": "sandbox",
            "wordmark": "NEX//",
        },
        "verticals": [field_services, legal_finance, health_wellness],
        "capabilities_template": _capabilities_template(),
        "updated_at": _now_iso(),
        "updated_by": "system",
    }


def _capabilities_template() -> List[Dict[str, Any]]:
    """The 20-tile roadmap is identical across verticals (universal grid).
    Stored once at the schema root, applied per-vertical at read time."""
    pairs = [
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
    return [
        {"id": f"cap_{i+1:02d}", "label": lbl, "status": st, "tone": t}
        for i, (lbl, st, t) in enumerate(pairs)
    ]


def _capabilities_for(vertical: Dict[str, Any], template: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Prefer a vertical-scoped override, else the shared template."""
    return vertical.get("capabilities") or template or []


# ============================================================
# PYDANTIC MODELS
# ============================================================
class SchemaIn(BaseModel):
    schema_: Dict[str, Any] = Field(alias="schema")

    class Config:
        populate_by_name = True


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_nex_os_router(*, db, get_current_user, require_partner):
    """Returns (public_router, admin_router). Caller mounts both onto /api."""
    public = APIRouter(prefix="/nex-os", tags=["nex-os"])
    admin = APIRouter(prefix="/admin/nex-os", tags=["nex-os"])

    async def _get_schema() -> Dict[str, Any]:
        doc = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        if not doc or doc.get("schema_version") != SCHEMA_VERSION:
            doc = _default_schema()
            await db.nex_os_schema.replace_one({"version": 1}, doc, upsert=True)
        return doc

    async def _load_vertical(vertical_id: str) -> tuple[Dict[str, Any], Dict[str, Any]]:
        doc = await _get_schema()
        for v in doc.get("verticals", []):
            if v.get("id") == vertical_id:
                return v, doc
        raise HTTPException(status_code=404, detail=f"Vertical '{vertical_id}' not found")

    # ─── Schema (public read + admin write) ──────────────────
    @public.get("/schema")
    async def public_schema():
        doc = await _get_schema()
        # Expand capabilities per-vertical from the template for the client.
        template = doc.get("capabilities_template", [])
        expanded_verticals = []
        for v in doc.get("verticals", []):
            v2 = dict(v)
            v2["capabilities"] = _capabilities_for(v, template)
            expanded_verticals.append(v2)
        return {"schema": {**doc, "verticals": expanded_verticals}}

    @admin.get("/schema")
    async def admin_schema(_=Depends(get_current_user)):
        doc = await _get_schema()
        template = doc.get("capabilities_template", [])
        expanded_verticals = []
        for v in doc.get("verticals", []):
            v2 = dict(v)
            v2["capabilities"] = _capabilities_for(v, template)
            expanded_verticals.append(v2)
        return {"schema": {**doc, "verticals": expanded_verticals}}

    @admin.put("/schema")
    async def admin_replace_schema(payload: SchemaIn, current=Depends(require_partner)):
        incoming = payload.schema_
        if not isinstance(incoming, dict) or "verticals" not in incoming:
            raise HTTPException(status_code=400, detail="Invalid schema payload")
        incoming["version"] = 1
        incoming["schema_version"] = SCHEMA_VERSION
        incoming["updated_at"] = _now_iso()
        incoming["updated_by"] = current["email"]
        await db.nex_os_schema.update_one(
            {"version": 1}, {"$set": incoming}, upsert=True,
        )
        saved = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        return {"success": True, "schema": saved}

    @admin.post("/schema/reset")
    async def admin_reset_schema(current=Depends(require_partner)):
        fresh = _default_schema()
        fresh["updated_by"] = current["email"]
        await db.nex_os_schema.replace_one({"version": 1}, fresh, upsert=True)
        return {"success": True, "schema": fresh}

    # ─── Live-data endpoints (public, keyed by vertical) ─────
    @public.get("/kpis")
    async def public_kpis(vertical: str = Query(...)):
        v, _ = await _load_vertical(vertical)
        kpis = []
        for k in v.get("kpis", []):
            # Prefer explicit `value`, fall back to legacy `demo` field.
            val = k.get("value") if k.get("value") is not None else k.get("demo")
            kpis.append({
                "id": k["id"],
                "label": k.get("label", ""),
                "icon": k.get("icon", "dot"),
                "format": k.get("format", "int"),
                "value": val,
                "delta": None,
                "tone": "up",
                "is_live": True,        # sandbox data is authoritative live source
            })
        return {"vertical": vertical, "kpis": kpis}

    @public.get("/live-feed")
    async def public_live_feed(vertical: str = Query(...)):
        v, _ = await _load_vertical(vertical)
        return {"vertical": vertical, "events": v.get("live_feed_events", [])}

    @public.get("/step-records")
    async def public_step_records(vertical: str = Query(...), step: str = Query(...)):
        v, _ = await _load_vertical(vertical)
        step_def = next((s for s in v.get("steps", []) if s.get("id") == step), None)
        if not step_def:
            raise HTTPException(status_code=404, detail=f"Step '{step}' not found")

        # Live records — for Field Services intake step, pull recent CRM contacts.
        records: List[Dict[str, Any]] = []
        if vertical == "field_services" and step == "01":
            try:
                cursor = db.crm_contacts.find(
                    {}, {"_id": 0, "id": 1, "name": 1, "business": 1, "phone": 1, "last_activity_at": 1},
                ).sort("last_activity_at", -1).limit(8)
                async for row in cursor:
                    label = row.get("name") or row.get("business") or "Untitled"
                    sub = row.get("business") or row.get("phone") or ""
                    records.append({
                        "id": row.get("id"),
                        "label": label,
                        "sub": sub,
                        "at": row.get("last_activity_at"),
                    })
            except Exception:
                pass

        if not records:
            # Curated sandbox records so every step modal has content.
            for i in range(3):
                records.append({
                    "id": f"demo_{vertical}_{step}_{i}",
                    "label": f"{step_def['title']} · Sample {i+1}",
                    "sub": step_def.get("status_badge", "In flight"),
                    "at": _now_iso(),
                })

        return {
            "vertical": vertical,
            "step": step,
            "step_title": step_def.get("title"),
            "status_badge": step_def.get("status_badge"),
            "coaching": step_def.get("coaching"),
            "score": step_def.get("score", 10),
            "cta": step_def.get("cta", "Open"),
            "records": records,
        }

    return public, admin


# ============================================================
# STARTUP — seed / migrate
# ============================================================
async def ensure_nex_os_schema(db) -> None:
    """Insert the default schema doc if none exists OR if the stored
    schema_version is behind the current SCHEMA_VERSION. Safe to call on
    every boot; automatically upgrades curated sandbox data after deploys."""
    existing = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
    if not existing or existing.get("schema_version") != SCHEMA_VERSION:
        await db.nex_os_schema.replace_one({"version": 1}, _default_schema(), upsert=True)
