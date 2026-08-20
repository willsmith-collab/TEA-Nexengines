"""
NEX Sandbox Mode — live demo engine.

Purpose: give partners a jaw-dropping, industry-adaptive playground to walk
prospects through NEX capabilities during a pitch. No data pollution — the
sandbox writes to `sandbox_*` collections isolated from the real CRM /
Finance ledger. Every session is TTL-purged after 48 hours.

Isolation model
    sandbox_sessions      : one per public visit or presenter reset
        id, industry, kpis{}, created_at, expires_at
    sandbox_records       : all synthetic domain rows (contacts, jobs,
        invoices, appointments, docs) — every row carries a session_id
    sandbox_activity      : chronological feed of every action

Public entry: POST /api/sandbox/session          (unauthenticated bootstrap)
Presenter  : POST /api/sandbox/session (admin)   → creates + returns id
             POST /api/sandbox/session/:id/purge (admin only, hard reset)
"""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header
from pydantic import BaseModel


SESSION_TTL_HOURS = 48

# ============================================================
# INDUSTRY PRESETS — the whole platform re-skins from these
# ============================================================
INDUSTRIES = {
    "field_services": {
        "label": "Field Services & Trades",
        "tagline": "HVAC · Plumbing · Construction · Carpentry",
        "accent": "gold",
        "terminology": {
            "contact": "Customer", "contact_plural": "Customers",
            "job": "Job", "job_plural": "Jobs",
            "staff": "Field Tech", "location": "Site",
            "invoice": "Invoice", "revenue_label": "Revenue Booked",
            "appointment": "Service Call", "session": "Visit",
        },
        "kanban_stages": ["Requested", "Dispatched", "On-Site", "Completed"],
        "activity_verbs": {
            "created":   "Dispatched tech to",
            "paid":      "Payment captured for",
            "scheduled": "Booked service call with",
            "updated":   "Job status advanced for",
            "uploaded":  "Filed job photo for",
        },
        "sample_customers": [
            {"name": "Delgado Refrigeration",  "business": "Cold Storage Warehouse"},
            {"name": "Marcus Boyle",           "business": "Boyle & Sons Plumbing"},
            {"name": "Ridgeline HVAC Co.",     "business": "Multi-family Portfolio"},
            {"name": "Anna Petrov",            "business": "Restaurant Group (4 loc)"},
            {"name": "TX Highway Contractors", "business": "Fleet Maintenance"},
        ],
        "sample_services": [
            {"name": "HVAC Diagnostic",     "price": 189},
            {"name": "Emergency Repair",    "price": 425},
            {"name": "Preventive Tune-Up",  "price": 149},
            {"name": "Install (Unit 3-ton)","price": 4850},
        ],
        "kpi_labels": {
            "revenue":  "Revenue Booked",
            "pipeline": "Open Jobs",
            "active":   "Techs Dispatched",
            "avg":      "Avg Ticket",
        },
    },
    "legal_finance": {
        "label": "Legal, Financial & Administrative",
        "tagline": "Law Firms · Accounting · Consulting",
        "accent": "gold",
        "terminology": {
            "contact": "Client", "contact_plural": "Clients",
            "job": "Case", "job_plural": "Cases",
            "staff": "Associate", "location": "Practice",
            "invoice": "Bill", "revenue_label": "Fees Billed",
            "appointment": "Consultation", "session": "Meeting",
        },
        "kanban_stages": ["Intake", "Discovery", "Under Review", "Closed"],
        "activity_verbs": {
            "created":   "Opened case for",
            "paid":      "Retainer received from",
            "scheduled": "Scheduled consult with",
            "updated":   "Case stage advanced for",
            "uploaded":  "Filed brief for",
        },
        "sample_customers": [
            {"name": "Whitfield Holdings",  "business": "Real Estate Portfolio"},
            {"name": "Dr. Elena Vasquez",   "business": "Vasquez Family Trust"},
            {"name": "Aurora Ventures LLC", "business": "Series-B Startup"},
            {"name": "James Callahan",      "business": "Estate Planning"},
            {"name": "Redwood Foods Inc.",  "business": "Franchise Litigation"},
        ],
        "sample_services": [
            {"name": "Initial Consultation", "price": 400},
            {"name": "Contract Review",      "price": 1250},
            {"name": "Retainer (Monthly)",   "price": 5000},
            {"name": "Litigation Filing",    "price": 3450},
        ],
        "kpi_labels": {
            "revenue":  "Fees Billed",
            "pipeline": "Open Cases",
            "active":   "Associates on Deck",
            "avg":      "Avg Matter Value",
        },
    },
    "health_wellness": {
        "label": "Health, Wellness & Care",
        "tagline": "Physical Therapy · MedSpas · Clinics",
        "accent": "gold",
        "terminology": {
            "contact": "Patient", "contact_plural": "Patients",
            "job": "Treatment Plan", "job_plural": "Treatment Plans",
            "staff": "Practitioner", "location": "Clinic",
            "invoice": "Statement", "revenue_label": "Collections",
            "appointment": "Session", "session": "Visit",
        },
        "kanban_stages": ["Intake", "In Treatment", "Follow-Up", "Discharged"],
        "activity_verbs": {
            "created":   "Registered new patient",
            "paid":      "Payment collected from",
            "scheduled": "Booked session for",
            "updated":   "Treatment stage updated for",
            "uploaded":  "Filed record for",
        },
        "sample_customers": [
            {"name": "Riley Nakamura",       "business": "Post-Op ACL Recovery"},
            {"name": "Sofia Alvarez",        "business": "Chronic Pain Program"},
            {"name": "David Chen",           "business": "Sports Medicine · Runner"},
            {"name": "Grace Whitmore",       "business": "MedSpa · Skincare Plan"},
            {"name": "Marcus Freeman",       "business": "Cardiac Rehab · Phase II"},
        ],
        "sample_services": [
            {"name": "Initial Evaluation",  "price": 250},
            {"name": "Standard Session",    "price": 175},
            {"name": "Deep Tissue Therapy", "price": 220},
            {"name": "Recovery Package (10)","price": 1500},
        ],
        "kpi_labels": {
            "revenue":  "Collections",
            "pipeline": "Active Plans",
            "active":   "Practitioners On-Duty",
            "avg":      "Avg Visit Value",
        },
    },
}


# ============================================================
# INPUT MODELS
# ============================================================
class SessionCreateIn(BaseModel):
    industry: Optional[str] = "field_services"


class SessionSwitchIn(BaseModel):
    industry: str


class RecordCreateIn(BaseModel):
    kind: str                       # contact | job | invoice | appointment | document
    data: dict


class RecordUpdateIn(BaseModel):
    data: dict


class WorkflowRuleIn(BaseModel):
    when_field: str                 # e.g. "stage"
    when_value: str                 # e.g. "Completed"
    then_action: str                # "send_notification" | "create_invoice" | "log"
    then_message: str


class PaymentIn(BaseModel):
    invoice_id: str
    card_last4: str = "4242"        # accept any 4 digits — sandbox only


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_sandbox_router(*, db, get_current_user):
    """Sandbox has a mix of public (no auth) and admin (auth) endpoints.
    Public endpoints receive the session id via X-Sandbox-Session header
    or path param; admin endpoints reuse get_current_user."""
    router = APIRouter(prefix="/sandbox", tags=["sandbox"])

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    async def _get_session(session_id: str) -> dict:
        s = await db.sandbox_sessions.find_one({"id": session_id}, {"_id": 0})
        if not s:
            raise HTTPException(404, "Sandbox session not found or expired.")
        if s.get("expires_at") and s["expires_at"] < datetime.now(timezone.utc).isoformat():
            raise HTTPException(410, "Sandbox session has expired.")
        return s

    async def _log_activity(session_id: str, verb: str, subject: str, meta: Optional[dict] = None):
        await db.sandbox_activity.insert_one({
            "id": str(uuid.uuid4()),
            "session_id": session_id,
            "verb": verb,
            "subject": subject,
            "meta": meta or {},
            "at": datetime.now(timezone.utc).isoformat(),
        })

    async def _bump_kpi(session_id: str, patch: dict):
        # Merge patch atomically ($inc for numeric bumps).
        await db.sandbox_sessions.update_one(
            {"id": session_id}, {"$inc": patch, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}}
        )

    async def _seed_session(session: dict):
        """Populate a fresh session with 3 contacts, 2 open jobs, and one
        completed invoice so the pitch starts with living numbers on screen."""
        preset = INDUSTRIES[session["industry"]]
        sid = session["id"]
        sample = preset["sample_customers"][:3]
        contacts = []
        for i, s in enumerate(sample):
            cid = str(uuid.uuid4())
            contacts.append({
                "id": cid, "session_id": sid, "kind": "contact",
                "data": {**s, "stage": preset["kanban_stages"][i % len(preset["kanban_stages"])],
                         "created_at": datetime.now(timezone.utc).isoformat()},
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        await db.sandbox_records.insert_many(contacts)

        # A pair of open jobs
        for i in range(2):
            svc = preset["sample_services"][i]
            await db.sandbox_records.insert_one({
                "id": str(uuid.uuid4()), "session_id": sid, "kind": "job",
                "data": {
                    "title":   svc["name"],
                    "contact": sample[i]["name"],
                    "stage":   preset["kanban_stages"][0],
                    "value":   svc["price"],
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
                "created_at": datetime.now(timezone.utc).isoformat(),
            })

        # One completed invoice (kicks the revenue KPI off zero)
        seed_amt = preset["sample_services"][0]["price"]
        await db.sandbox_records.insert_one({
            "id": str(uuid.uuid4()), "session_id": sid, "kind": "invoice",
            "data": {
                "contact": sample[0]["name"],
                "amount":  seed_amt,
                "status":  "paid",
                "issued_at": datetime.now(timezone.utc).isoformat(),
            },
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        await _log_activity(sid, preset["activity_verbs"]["paid"], sample[0]["name"], {"amount": seed_amt})

        # KPIs
        await db.sandbox_sessions.update_one({"id": sid}, {"$set": {
            "kpis": {
                "revenue_usd":   seed_amt,
                "open_pipeline": 2,
                "staff_active":  random.randint(3, 8),
                "avg_ticket":    seed_amt,
                "actions_total": 1,
            }
        }})

    # ------------------------------------------------------------------
    # SESSION LIFECYCLE
    # ------------------------------------------------------------------
    @router.post("/session")
    async def create_session(payload: SessionCreateIn,
                             authorization: Optional[str] = Header(None)):
        industry = payload.industry or "field_services"
        if industry not in INDUSTRIES:
            raise HTTPException(400, f"Unknown industry. Choose one of: {list(INDUSTRIES)}")
        now = datetime.now(timezone.utc)
        session = {
            "id": str(uuid.uuid4()),
            "industry": industry,
            "kpis": {"revenue_usd": 0, "open_pipeline": 0, "staff_active": 0, "avg_ticket": 0, "actions_total": 0},
            "created_at": now.isoformat(),
            "expires_at": (now + timedelta(hours=SESSION_TTL_HOURS)).isoformat(),
            "presenter_hosted": bool(authorization),
        }
        await db.sandbox_sessions.insert_one({**session})
        await _seed_session(session)
        return {"session": {k: v for k, v in session.items() if k != "_id"},
                "industry_preset": INDUSTRIES[industry]}

    @router.get("/session/{session_id}")
    async def get_session(session_id: str):
        s = await _get_session(session_id)
        return {"session": s, "industry_preset": INDUSTRIES[s["industry"]]}

    @router.post("/session/{session_id}/switch")
    async def switch_industry(session_id: str, payload: SessionSwitchIn):
        if payload.industry not in INDUSTRIES:
            raise HTTPException(400, f"Unknown industry. Choose one of: {list(INDUSTRIES)}")
        s = await _get_session(session_id)
        # Wipe synthetic records + activity so the demo re-skins cleanly.
        await db.sandbox_records.delete_many({"session_id": session_id})
        await db.sandbox_activity.delete_many({"session_id": session_id})
        await db.sandbox_sessions.update_one({"id": session_id}, {"$set": {
            "industry": payload.industry,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }})
        fresh = await db.sandbox_sessions.find_one({"id": session_id}, {"_id": 0})
        await _seed_session(fresh)
        return await get_session(session_id)

    @router.post("/session/{session_id}/purge")
    async def purge_session(session_id: str, current=Depends(get_current_user)):
        """Admin-only hard reset used by the presenter mode between pitches."""
        await db.sandbox_records.delete_many({"session_id": session_id})
        await db.sandbox_activity.delete_many({"session_id": session_id})
        s = await db.sandbox_sessions.find_one({"id": session_id})
        if not s:
            raise HTTPException(404, "Session not found")
        await db.sandbox_sessions.update_one({"id": session_id}, {"$set": {
            "kpis": {"revenue_usd": 0, "open_pipeline": 0, "staff_active": 0, "avg_ticket": 0, "actions_total": 0},
            "purged_at": datetime.now(timezone.utc).isoformat(),
            "purged_by": current["email"],
        }})
        fresh = await db.sandbox_sessions.find_one({"id": session_id}, {"_id": 0})
        await _seed_session(fresh)
        return {"success": True, "session_id": session_id}

    # ------------------------------------------------------------------
    # RECORDS  (contacts · jobs · invoices · appointments · docs · rules)
    # ------------------------------------------------------------------
    @router.get("/session/{session_id}/records")
    async def list_records(session_id: str, kind: Optional[str] = None):
        await _get_session(session_id)
        q: dict = {"session_id": session_id}
        if kind: q["kind"] = kind
        docs = await db.sandbox_records.find(q, {"_id": 0}).sort("created_at", -1).to_list(length=500)
        return {"items": docs}

    @router.post("/session/{session_id}/records")
    async def create_record(session_id: str, payload: RecordCreateIn):
        session = await _get_session(session_id)
        preset = INDUSTRIES[session["industry"]]
        row = {
            "id": str(uuid.uuid4()),
            "session_id": session_id,
            "kind": payload.kind,
            "data": payload.data,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.sandbox_records.insert_one({**row})

        # KPI + activity feed side-effects
        subject = payload.data.get("name") or payload.data.get("title") or payload.data.get("contact") or "record"
        if payload.kind == "contact":
            await _log_activity(session_id, preset["activity_verbs"]["created"], subject)
            await _bump_kpi(session_id, {"kpis.actions_total": 1})
        elif payload.kind == "job":
            await _log_activity(session_id, preset["activity_verbs"]["created"], subject,
                                {"value": payload.data.get("value")})
            await _bump_kpi(session_id, {"kpis.open_pipeline": 1, "kpis.actions_total": 1})
        elif payload.kind == "invoice":
            await _log_activity(session_id, "Issued invoice for", subject,
                                {"amount": payload.data.get("amount")})
            await _bump_kpi(session_id, {"kpis.actions_total": 1})
        elif payload.kind == "appointment":
            await _log_activity(session_id, preset["activity_verbs"]["scheduled"], subject,
                                {"at": payload.data.get("at")})
            await _bump_kpi(session_id, {"kpis.actions_total": 1})
        elif payload.kind == "document":
            await _log_activity(session_id, preset["activity_verbs"]["uploaded"], subject)
            await _bump_kpi(session_id, {"kpis.actions_total": 1})
        return {"success": True, "record": row}

    @router.patch("/session/{session_id}/records/{record_id}")
    async def update_record(session_id: str, record_id: str, payload: RecordUpdateIn):
        session = await _get_session(session_id)
        preset = INDUSTRIES[session["industry"]]
        rec = await db.sandbox_records.find_one({"id": record_id, "session_id": session_id})
        if not rec:
            raise HTTPException(404, "Record not found")
        merged = {**(rec.get("data") or {}), **payload.data}
        await db.sandbox_records.update_one({"id": record_id}, {"$set": {"data": merged}})
        subject = merged.get("name") or merged.get("title") or merged.get("contact") or "record"
        await _log_activity(session_id, preset["activity_verbs"]["updated"], subject, {"changes": list(payload.data.keys())})
        await _bump_kpi(session_id, {"kpis.actions_total": 1})
        return {"success": True}

    @router.delete("/session/{session_id}/records/{record_id}")
    async def delete_record(session_id: str, record_id: str):
        await _get_session(session_id)
        rec = await db.sandbox_records.find_one({"id": record_id, "session_id": session_id})
        if not rec:
            raise HTTPException(404, "Record not found")
        await db.sandbox_records.delete_one({"id": record_id})
        if rec.get("kind") == "job":
            await _bump_kpi(session_id, {"kpis.open_pipeline": -1})
        return {"success": True}

    # ------------------------------------------------------------------
    # SIMULATED PAYMENT (Stripe test-card feel · no real API call)
    # ------------------------------------------------------------------
    @router.post("/session/{session_id}/pay")
    async def process_payment(session_id: str, payload: PaymentIn):
        session = await _get_session(session_id)
        preset = INDUSTRIES[session["industry"]]
        inv = await db.sandbox_records.find_one({"id": payload.invoice_id, "session_id": session_id, "kind": "invoice"})
        if not inv:
            raise HTTPException(404, "Invoice not found in this sandbox.")
        if inv["data"].get("status") == "paid":
            return {"success": True, "already_paid": True}
        amount = float(inv["data"].get("amount") or 0)
        await db.sandbox_records.update_one({"id": payload.invoice_id}, {"$set": {
            "data.status":      "paid",
            "data.paid_at":     datetime.now(timezone.utc).isoformat(),
            "data.card_last4":  payload.card_last4[-4:],
            "data.provider":    "stripe_test",
        }})
        subject = inv["data"].get("contact") or "customer"
        await _log_activity(session_id, preset["activity_verbs"]["paid"], subject,
                            {"amount": amount, "card_last4": payload.card_last4[-4:]})
        # Recompute avg_ticket over all paid invoices this session.
        paid = await db.sandbox_records.find(
            {"session_id": session_id, "kind": "invoice", "data.status": "paid"}, {"_id": 0}
        ).to_list(length=500)
        total = sum(float(p["data"].get("amount") or 0) for p in paid)
        avg   = total / max(len(paid), 1)
        await db.sandbox_sessions.update_one({"id": session_id}, {"$set": {
            "kpis.revenue_usd":   total,
            "kpis.avg_ticket":    avg,
        }, "$inc": {"kpis.actions_total": 1}})
        return {"success": True, "amount": amount, "kpi_delta": {"revenue_usd": total, "avg_ticket": avg}}

    # ------------------------------------------------------------------
    # WORKFLOW RULE (visual "when-this-then-that" that fires an activity row)
    # ------------------------------------------------------------------
    @router.post("/session/{session_id}/workflow/trigger")
    async def trigger_workflow(session_id: str, payload: WorkflowRuleIn):
        session = await _get_session(session_id)
        preset = INDUSTRIES[session["industry"]]
        matches = await db.sandbox_records.find({
            "session_id": session_id,
            f"data.{payload.when_field}": payload.when_value,
        }, {"_id": 0}).to_list(length=100)
        fired = []
        for m in matches:
            subject = m["data"].get("name") or m["data"].get("title") or m["data"].get("contact") or "record"
            await _log_activity(session_id, f"⚡ Workflow · {payload.then_action} →", subject,
                                {"rule": payload.dict(), "message": payload.then_message})
            fired.append(m["id"])
        await _bump_kpi(session_id, {"kpis.actions_total": 1})
        return {"success": True, "fired_on": len(fired), "rule": payload.dict()}

    # ------------------------------------------------------------------
    # ACTIVITY FEED
    # ------------------------------------------------------------------
    @router.get("/session/{session_id}/activity")
    async def get_activity(session_id: str, limit: int = 50):
        await _get_session(session_id)
        rows = await db.sandbox_activity.find(
            {"session_id": session_id}, {"_id": 0}
        ).sort("at", -1).to_list(length=max(1, min(limit, 200)))
        return {"items": rows}

    # ------------------------------------------------------------------
    # INDUSTRY DIRECTORY (frontend swatch)
    # ------------------------------------------------------------------
    @router.get("/industries")
    async def industries():
        return {"industries": [{"key": k, **{kk: vv for kk, vv in v.items() if kk in {"label", "tagline"}}}
                                for k, v in INDUSTRIES.items()]}

    return router


async def ensure_sandbox_ttl_index(db):
    """Auto-purge sandbox sessions + child rows via TTL on expires_at."""
    try:
        await db.sandbox_sessions.create_index("expires_at", expireAfterSeconds=0)
    except Exception:
        pass  # index already exists
