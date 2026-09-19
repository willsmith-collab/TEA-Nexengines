"""
NexEngines Operating System (NDS-1) — schema-driven core layout backend.

Locks in the trademarked 4-tier structural model. The three verticals map
1-to-1 to the real NexEngines product taxonomy:

    Flow Engine     ↔ Trades, Construction, HVAC, Logistics
    Booking Engine  ↔ Service, Hospitality, Clinics, Wellness
    Capital Engine  ↔ Retail, B2B, Wholesale, Prop Services

Two data modes:

    mode=live     (default) — KPI cards, step badges, and live feed compute
                              from `friction_audits` + `crm_timeline_events`
                              (real business data Will & Rob see today).
    mode=sandbox  — curated pitch data from the seeded schema doc, for demos.

Collections
-----------
  nex_os_schema      — single doc, labels/tags/coaching/capabilities template.
  friction_audits    — real briefs (source of truth for LIVE mode).
  crm_timeline_events — activity stream (source of truth for LIVE feed).

Routes
------
  Public (mode=live|sandbox):
    GET /api/nex-os/schema
    GET /api/nex-os/kpis?vertical=<id>&mode=<live|sandbox>
    GET /api/nex-os/live-feed?vertical=<id>&mode=<live|sandbox>
    GET /api/nex-os/step-records?vertical=&step=&mode=<live|sandbox>

  Admin (partner writes):
    GET  /api/admin/nex-os/schema
    PUT  /api/admin/nex-os/schema
    POST /api/admin/nex-os/schema/reset
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field


# Bump on any shape change to _default_schema() to force a reseed.
SCHEMA_VERSION = 5


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Map internal vertical id → real `engine_recommendation` string in Mongo.
ENGINE_NAME = {
    "flow_engine":    "Flow Engine",
    "booking_engine": "Booking Engine",
    "capital_engine": "Capital Engine",
}


# ============================================================
# DEFAULT SCHEMA — labels/tags/coaching (values come from Mongo in LIVE)
# ============================================================
def _default_schema() -> Dict[str, Any]:
    """Schema template — LIVE mode ignores the numeric values and uses these
    only as labels/tags/coaching content. SANDBOX mode returns the values
    as-is so the pitch view still looks great empty."""

    kpi_labels = [
        {"id": "revenue",   "label": "REVENUE BOOKED", "icon": "dollar",    "format": "currency"},
        {"id": "volume",    "label": "NEW BRIEFS",     "icon": "briefcase", "format": "int"},
        {"id": "capacity",  "label": "ACCEPTED",       "icon": "users",     "format": "int"},
        {"id": "unit_econ", "label": "AVG SCORE",      "icon": "receipt",   "format": "int"},
    ]

    step_defs = [
        {"id": "01", "title": "Inbound Brief",       "coaching": "Every intake form lands here. Route to owner within 60 seconds. + New Brief button creates records directly from the OS.",           "score": 10},
        {"id": "02", "title": "Owner Review",        "coaching": "Will or Rob reviews the brief, checks the friction score, and either accepts or requests more info before pricing.",                  "score": 10},
        {"id": "03", "title": "Score & Route",       "coaching": "Friction score ≥ 80 = fast-track. Assign to the right engine specialist and open the estimate flow.",                                  "score": 10},
        {"id": "04", "title": "Estimate Sent",       "coaching": "Digital estimate emailed with Stripe checkout. Prospect sees a branded quote inside the client micro-landing.",                        "score": 10},
        {"id": "05", "title": "Payment Capture",     "coaching": "Consultation fee captured via Stripe. Webhook auto-flips brief to PAID and triggers onboarding.",                                       "score": 10},
        {"id": "06", "title": "Kickoff Scheduled",   "coaching": "Auto-book the discovery call. Prospect gets a calendar invite; ops gets a task in the pipeline.",                                       "score": 10},
        {"id": "07", "title": "Friction Audit",      "coaching": "48-hour discovery. Team runs the actual audit inside the CRM and delivers a working prototype spec.",                                    "score": 10},
        {"id": "08", "title": "48-Hour Prototype",   "coaching": "Prototype built, previewed on a client-branded micro-landing at /preview/{slug}. Client approves before build starts.",                  "score": 10},
        {"id": "09", "title": "14-Day Deploy",       "coaching": "Engine goes live. Team trained. Micro-landing goes public. Everything logged in the timeline for audit.",                                "score": 10},
        {"id": "10", "title": "Retention & Rebook",  "coaching": "Automated CSAT + upsell sequences. Recurring engine revenue captured for months post-deploy.",                                            "score": 10},
    ]

    # ── Flow Engine ─────────────────────────────────────────
    flow_engine = {
        "id": "flow_engine",
        "label": "FLOW ENGINE",
        "tagline": "Trades · Construction · HVAC · Logistics",
        "accent": "gold",
        "kpis": [
            {**kpi_labels[0], "value": 0},   # revenue booked (sandbox demo)
            {**kpi_labels[1], "value": 1},
            {**kpi_labels[2], "value": 0},
            {**kpi_labels[3], "value": 98},
        ],
        "steps": [
            {**s, "status_badge": bd} for s, bd in zip(step_defs, [
                "1 New", "1 Pending", "1 High-Score", "Ready", "Awaiting", "—", "—", "—", "—", "—",
            ])
        ],
        "live_feed_events": [
            {"time": "JUST NOW", "event": "Brief Submitted", "details": "joes — Rob Hatch · Trades / HVAC · score 98/100",       "status": "success"},
            {"time": "1H AGO",   "event": "Intake Viewed",     "details": "Owner opened the joes brief in the console",             "status": "info"},
        ],
    }
    # ── Booking Engine ───────────────────────────────────────
    booking_engine = {
        "id": "booking_engine",
        "label": "BOOKING ENGINE",
        "tagline": "Service · Hospitality · Clinics · Wellness",
        "accent": "gold",
        "kpis": [
            {**kpi_labels[0], "value": 0},
            {**kpi_labels[1], "value": 0},
            {**kpi_labels[2], "value": 0},
            {**kpi_labels[3], "value": 0},
        ],
        "steps": [
            {**s, "status_badge": bd} for s, bd in zip(step_defs, [
                "0 New", "—", "—", "—", "—", "—", "—", "—", "—", "—",
            ])
        ],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Booking Engine leads will stream here as they arrive.", "status": "info"},
        ],
    }
    # ── Capital Engine ───────────────────────────────────────
    capital_engine = {
        "id": "capital_engine",
        "label": "CAPITAL ENGINE",
        "tagline": "Retail · B2B · Wholesale · Prop Services",
        "accent": "gold",
        "kpis": [
            {**kpi_labels[0], "value": 0},
            {**kpi_labels[1], "value": 0},
            {**kpi_labels[2], "value": 0},
            {**kpi_labels[3], "value": 0},
        ],
        "steps": [
            {**s, "status_badge": bd} for s, bd in zip(step_defs, [
                "0 New", "—", "—", "—", "—", "—", "—", "—", "—", "—",
            ])
        ],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Capital Engine leads will stream here as they arrive.", "status": "info"},
        ],
    }

    return {
        "version": 1,
        "schema_version": SCHEMA_VERSION,
        "brand": {
            "name": "NexEngines",
            "status": "LIVE",
            "environment": "production",
            "wordmark": "NEX//",
        },
        "verticals": [flow_engine, booking_engine, capital_engine],
        "capabilities_template": _capabilities_template(),
        "updated_at": _now_iso(),
        "updated_by": "system",
    }


def _capabilities_template() -> List[Dict[str, Any]]:
    pairs = [
        ("Engine Briefs",              "LIVE",              "live"),
        ("Dynamic Intake",             "FORM → CRM IN OS",  "live"),
        ("Stripe Payments",            "LIVE IN SESSION",   "live"),
        ("Client Micro-Landings",      "LIVE",              "live"),
        ("Automated Invoicing",        "LIVE",              "live"),
        ("Real-Time Analytics",        "STREAMING",         "live"),
        ("Workflow Logic",             "SCHEMA-DRIVEN",     "live"),
        ("Natural-Language UI Mods",   "WIP",               "wip"),
        ("Role-Based Access",          "PARTNER / STAFF",   "live"),
        ("Custom Schema (NDS-1)",      "EDITABLE",          "live"),
        ("Inventory Catalog",          "QUEUED",            "queued"),
        ("SMS Dispatch",               "LIVE IN SESSION",   "live"),
        ("Document Center",            "LIVE",              "live"),
        ("CRM Contacts & Notes",       "LIVE",              "live"),
        ("Timeline Audit Trail",       "LIVE",              "live"),
        ("Finance Ledger (Plaid)",     "SANDBOX",           "wip"),
        ("Owner Distributions",        "LIVE",              "live"),
        ("Forecast Engine",            "QUEUED",            "queued"),
        ("Automated Rebooking",        "QUEUED",            "queued"),
        ("Retention Loops",            "WIP",               "wip"),
    ]
    return [
        {"id": f"cap_{i+1:02d}", "label": lbl, "status": st, "tone": t}
        for i, (lbl, st, t) in enumerate(pairs)
    ]


def _caps_for(vertical: Dict[str, Any], template: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return vertical.get("capabilities") or template or []


# ============================================================
# PYDANTIC
# ============================================================
class SchemaIn(BaseModel):
    schema_: Dict[str, Any] = Field(alias="schema")

    class Config:
        populate_by_name = True


# ============================================================
# LIVE-MODE AGGREGATORS
# ============================================================
async def _live_kpis(db, engine_name: str, template_kpis: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compute the 4 KPI values for an engine directly from `friction_audits`.

    KPI slots (positional, matches schema template):
      revenue  = sum(consultation_fee) where status="paid" & engine matches
      volume   = count(status="new"      & !archived & engine matches)
      capacity = count(status="accepted" & !archived & engine matches)
      unit_econ= avg(friction_score) for all non-archived briefs for engine
    """
    base = {"engine_recommendation": engine_name, "archived": {"$ne": True}}

    revenue_pipeline = [
        {"$match": {**base, "status": "paid"}},
        {"$group": {"_id": None, "total": {"$sum": {"$ifNull": ["$consultation_fee", 0]}}}},
    ]
    revenue_docs = await db.friction_audits.aggregate(revenue_pipeline).to_list(1)
    revenue = float(revenue_docs[0]["total"]) if revenue_docs else 0.0

    new_count = await db.friction_audits.count_documents({**base, "status": "new"})
    accepted_count = await db.friction_audits.count_documents({**base, "status": "accepted"})

    score_pipeline = [
        {"$match": base},
        {"$group": {"_id": None, "avg": {"$avg": "$friction_score"}, "n": {"$sum": 1}}},
    ]
    score_docs = await db.friction_audits.aggregate(score_pipeline).to_list(1)
    avg_score = int(round(score_docs[0]["avg"])) if score_docs and score_docs[0].get("avg") else 0

    values_by_id = {
        "revenue":   revenue,
        "volume":    new_count,
        "capacity":  accepted_count,
        "unit_econ": avg_score,
    }
    out: List[Dict[str, Any]] = []
    for k in template_kpis:
        out.append({
            "id":      k["id"],
            "label":   k.get("label", ""),
            "icon":    k.get("icon", "dot"),
            "format":  k.get("format", "int"),
            "value":   values_by_id.get(k["id"], 0),
            "delta":   None,
            "tone":    "up",
            "is_live": True,
        })
    return out


async def _live_step_counts(db, engine_name: str) -> Dict[str, int]:
    """Real per-step counts for the 10-step lifecycle."""
    base = {"engine_recommendation": engine_name, "archived": {"$ne": True}}
    now = datetime.now(timezone.utc)
    since_14 = (now - timedelta(days=14)).isoformat()
    since_30 = (now - timedelta(days=30)).isoformat()

    return {
        "01": await db.friction_audits.count_documents({**base, "status": "new"}),
        "02": await db.friction_audits.count_documents({**base, "status": "new"}),
        "03": await db.friction_audits.count_documents({**base, "status": "new", "friction_score": {"$gte": 80}}),
        "04": await db.friction_audits.count_documents({**base, "status": "accepted", "stripe_session_id": {"$ne": None}}),
        "05": await db.friction_audits.count_documents({**base, "status": "accepted", "payment_status": {"$ne": "paid"}}),
        "06": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$gte": since_14}}),
        "07": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$gte": since_30}}),
        "08": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$lt": since_14}}),
        "09": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$lt": since_30}}),
        "10": 0,  # retention loop — TODO wire when rebook events land
    }


def _format_step_badge(step_id: str, count: int) -> str:
    if count == 0:
        return "0"
    label = {
        "01": "New", "02": "In Review", "03": "High-Score",
        "04": "Estimates Out", "05": "Awaiting Payment",
        "06": "Kicking Off", "07": "In Discovery",
        "08": "In Build", "09": "Live", "10": "Retained",
    }.get(step_id, "Records")
    return f"{count} {label}"


async def _live_feed(db, engine_name: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Live System Feed for an engine — combines the most-recent briefs for
    that engine with any CRM timeline events on their linked contacts.
    Returns time+event+details+status shape for the frontend feed component."""
    events: List[Dict[str, Any]] = []

    # Recent briefs → structured events
    cursor = db.friction_audits.find(
        {"engine_recommendation": engine_name, "archived": {"$ne": True}},
        {"_id": 0, "id": 1, "business_name": 1, "full_name": 1, "status": 1,
         "friction_score": 1, "industry": 1, "submitted_at": 1, "consultation_fee": 1,
         "payment_status": 1, "email": 1},
    ).sort("submitted_at", -1).limit(limit)
    brief_emails: List[str] = []
    async for row in cursor:
        status_map = {
            "new":      ("Brief Submitted", "info"),
            "accepted": ("Brief Accepted",  "success"),
            "paid":     ("Payment Captured","success"),
            "rejected": ("Brief Rejected",  "warning"),
        }
        title, tone = status_map.get(row.get("status") or "new", ("Brief Activity", "info"))
        biz = row.get("business_name") or "Untitled"
        who = row.get("full_name") or ""
        score = row.get("friction_score")
        details = f"{biz} — {who} · {row.get('industry','')}".strip(" ·")
        if score is not None:
            details += f" · score {score}/100"
        if row.get("status") == "paid" and row.get("consultation_fee"):
            details += f" · ${int(row['consultation_fee']):,}"
        events.append({
            "id":      f"brief_{row.get('id')}",
            "ts":      row.get("submitted_at"),
            "time":    _relative_time(row.get("submitted_at")),
            "event":   title,
            "details": details,
            "status":  tone,
        })
        if row.get("email"):
            brief_emails.append(row["email"])

    # Only include CRM timeline events tied to contacts whose email matches
    # one of this engine's briefs — keeps feeds vertical-scoped.
    tl_kind_labels = {
        "brief_submitted":   ("New Brief in CRM",  "info"),
        "note_added":        ("Note Added",        "info"),
        "contact_updated":   ("Contact Updated",   "info"),
        "link_opened":       ("Micro-Landing Viewed", "success"),
        "contact_created":   ("Contact Created",   "info"),
    }
    try:
        if brief_emails:
            # Fetch matching contacts first, then their timeline events
            contact_ids: List[str] = []
            async for c in db.crm_contacts.find(
                {"email": {"$in": brief_emails}}, {"_id": 0, "id": 1, "name": 1},
            ):
                contact_ids.append(c.get("id"))
            if contact_ids:
                tl_cursor = db.crm_timeline_events.find(
                    {"contact_id": {"$in": contact_ids}},
                    {"_id": 0, "id": 1, "kind": 1, "at": 1, "meta": 1, "contact_id": 1},
                ).sort("at", -1).limit(limit)
                async for row in tl_cursor:
                    kind = row.get("kind") or "event"
                    title, tone = tl_kind_labels.get(kind, (kind.replace("_", " ").title(), "info"))
                    meta = row.get("meta") or {}
                    details = (
                        meta.get("summary")
                        or meta.get("note")
                        or meta.get("title")
                        or meta.get("label")
                        or ""
                    )
                    # Prefer a real summary; otherwise skip the event entirely so we
                    # never render title+details duplicates.
                    if not details:
                        continue
                    events.append({
                        "id":      f"tl_{row.get('id')}",
                        "ts":      row.get("at"),
                        "time":    _relative_time(row.get("at")),
                        "event":   title,
                        "details": details,
                        "status":  tone,
                    })
    except Exception:
        pass

    events.sort(key=lambda e: e.get("ts") or "", reverse=True)
    return events[:limit]


def _relative_time(iso: Optional[str]) -> str:
    if not iso:
        return "—"
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        diff = int((now - then).total_seconds())
        if diff < 60:  return "JUST NOW"
        if diff < 3600: return f"{diff // 60}M AGO"
        if diff < 86400: return f"{diff // 3600}H AGO"
        return f"{diff // 86400}D AGO"
    except Exception:
        return "—"


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_nex_os_router(*, db, get_current_user, require_partner):
    public = APIRouter(prefix="/nex-os", tags=["nex-os"])
    admin = APIRouter(prefix="/admin/nex-os", tags=["nex-os"])

    async def _get_schema() -> Dict[str, Any]:
        doc = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        if not doc or doc.get("schema_version") != SCHEMA_VERSION:
            doc = _default_schema()
            await db.nex_os_schema.replace_one({"version": 1}, doc, upsert=True)
        return doc

    async def _load_vertical(vertical_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        doc = await _get_schema()
        for v in doc.get("verticals", []):
            if v.get("id") == vertical_id:
                return v, doc
        raise HTTPException(status_code=404, detail=f"Vertical '{vertical_id}' not found")

    # ─── Schema ───────────────────────────────────────────────
    @public.get("/schema")
    async def public_schema():
        doc = await _get_schema()
        template = doc.get("capabilities_template", [])
        expanded = [{**v, "capabilities": _caps_for(v, template)} for v in doc.get("verticals", [])]
        return {"schema": {**doc, "verticals": expanded}}

    @admin.get("/schema")
    async def admin_schema(_=Depends(get_current_user)):
        doc = await _get_schema()
        template = doc.get("capabilities_template", [])
        expanded = [{**v, "capabilities": _caps_for(v, template)} for v in doc.get("verticals", [])]
        return {"schema": {**doc, "verticals": expanded}}

    @admin.put("/schema")
    async def admin_replace_schema(payload: SchemaIn, current=Depends(require_partner)):
        incoming = payload.schema_
        if not isinstance(incoming, dict) or "verticals" not in incoming:
            raise HTTPException(status_code=400, detail="Invalid schema payload")
        incoming["version"] = 1
        incoming["schema_version"] = SCHEMA_VERSION
        incoming["updated_at"] = _now_iso()
        incoming["updated_by"] = current["email"]
        await db.nex_os_schema.update_one({"version": 1}, {"$set": incoming}, upsert=True)
        saved = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        return {"success": True, "schema": saved}

    @admin.post("/schema/reset")
    async def admin_reset_schema(current=Depends(require_partner)):
        fresh = _default_schema()
        fresh["updated_by"] = current["email"]
        await db.nex_os_schema.replace_one({"version": 1}, fresh, upsert=True)
        return {"success": True, "schema": fresh}

    # ─── LIVE / SANDBOX data endpoints ────────────────────────
    @public.get("/kpis")
    async def public_kpis(
        vertical: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
    ):
        v, _ = await _load_vertical(vertical)
        if mode == "sandbox":
            kpis = [{
                "id": k["id"], "label": k.get("label", ""), "icon": k.get("icon", "dot"),
                "format": k.get("format", "int"),
                "value": k.get("value") if k.get("value") is not None else k.get("demo"),
                "delta": None, "tone": "up", "is_live": True,
            } for k in v.get("kpis", [])]
            return {"vertical": vertical, "mode": "sandbox", "kpis": kpis}

        engine = ENGINE_NAME.get(vertical)
        if not engine:
            return {"vertical": vertical, "mode": "live", "kpis": []}
        kpis = await _live_kpis(db, engine, v.get("kpis", []))
        return {"vertical": vertical, "mode": "live", "kpis": kpis}

    @public.get("/live-feed")
    async def public_live_feed(
        vertical: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
    ):
        v, _ = await _load_vertical(vertical)
        if mode == "sandbox":
            return {"vertical": vertical, "mode": "sandbox", "events": v.get("live_feed_events", [])}

        engine = ENGINE_NAME.get(vertical)
        if not engine:
            return {"vertical": vertical, "mode": "live", "events": []}
        events = await _live_feed(db, engine)
        if not events:
            events = [{
                "id": f"empty_{vertical}",
                "time": "—",
                "event": "No activity yet",
                "details": f"{v.get('label', vertical)} leads will stream here as they arrive.",
                "status": "info",
            }]
        return {"vertical": vertical, "mode": "live", "events": events}

    @public.get("/step-counts")
    async def public_step_counts(
        vertical: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
    ):
        """Returns the badge for every step at once — cheaper than 10 round-trips."""
        v, _ = await _load_vertical(vertical)
        if mode == "sandbox":
            return {
                "vertical": vertical, "mode": "sandbox",
                "badges": {s["id"]: s.get("status_badge") or "—" for s in v.get("steps", [])},
            }
        engine = ENGINE_NAME.get(vertical)
        if not engine:
            return {"vertical": vertical, "mode": "live", "badges": {s["id"]: "—" for s in v.get("steps", [])}}
        counts = await _live_step_counts(db, engine)
        return {
            "vertical": vertical, "mode": "live",
            "badges": {sid: _format_step_badge(sid, c) for sid, c in counts.items()},
        }

    @public.get("/step-records")
    async def public_step_records(
        vertical: str = Query(...),
        step: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
    ):
        v, _ = await _load_vertical(vertical)
        step_def = next((s for s in v.get("steps", []) if s.get("id") == step), None)
        if not step_def:
            raise HTTPException(status_code=404, detail=f"Step '{step}' not found")

        records: List[Dict[str, Any]] = []
        engine = ENGINE_NAME.get(vertical)

        if mode == "live" and engine:
            # Map each step to the query that yields its records.
            base = {"engine_recommendation": engine, "archived": {"$ne": True}}
            queries = {
                "01": {**base, "status": "new"},
                "02": {**base, "status": "new"},
                "03": {**base, "status": "new", "friction_score": {"$gte": 80}},
                "04": {**base, "status": "accepted", "stripe_session_id": {"$ne": None}},
                "05": {**base, "status": "accepted", "payment_status": {"$ne": "paid"}},
                "06": {**base, "status": "paid"},
                "07": {**base, "status": "paid"},
                "08": {**base, "status": "paid"},
                "09": {**base, "status": "paid"},
                "10": {**base, "status": "paid"},
            }
            q = queries.get(step, {**base})
            try:
                cursor = db.friction_audits.find(q, {
                    "_id": 0, "id": 1, "business_name": 1, "full_name": 1,
                    "email": 1, "industry": 1, "friction_score": 1, "status": 1,
                    "submitted_at": 1,
                }).sort("submitted_at", -1).limit(12)
                async for row in cursor:
                    records.append({
                        "id":    row.get("id"),
                        "label": row.get("business_name") or row.get("full_name") or "Untitled",
                        "sub":   f"{row.get('full_name','')} · {row.get('industry','')} · score {row.get('friction_score','?')}/100",
                        "at":    row.get("submitted_at"),
                        "brief_id": row.get("id"),
                        "status": row.get("status"),
                    })
            except Exception:
                pass

        if not records:
            for i in range(3):
                records.append({
                    "id": f"demo_{vertical}_{step}_{i}",
                    "label": f"{step_def['title']} · Sample {i+1}",
                    "sub":  step_def.get("status_badge") or "Placeholder record",
                    "at":   _now_iso(),
                })

        return {
            "vertical":     vertical,
            "mode":         mode,
            "step":         step,
            "step_title":   step_def.get("title"),
            "status_badge": step_def.get("status_badge"),
            "coaching":     step_def.get("coaching"),
            "score":        step_def.get("score", 10),
            "cta":          step_def.get("cta", "Open"),
            "records":      records,
        }

    return public, admin


# ============================================================
# STARTUP — seed / migrate
# ============================================================
async def ensure_nex_os_schema(db) -> None:
    existing = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
    if not existing or existing.get("schema_version") != SCHEMA_VERSION:
        await db.nex_os_schema.replace_one({"version": 1}, _default_schema(), upsert=True)
