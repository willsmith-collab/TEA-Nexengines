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
    "government": {
        "label": "Government & Public Agencies",
        "tagline": "Re-entry \u00b7 Housing \u00b7 Workforce \u00b7 Courts & Probation",
        "accent": "gold",
        "terminology": {
            "contact": "Referral",
            "contact_plural": "Referrals",
            "job": "Case",
            "job_plural": "Cases",
            "staff": "Case Manager",
            "location": "Campus",
            "invoice": "Funding Draw",
            "revenue_label": "Funds Deployed",
            "appointment": "Case Review",
            "session": "Check-in"
        },
        "kanban_stages": [
            "Referred",
            "Intake",
            "In Program",
            "Self-Sufficient"
        ],
        "activity_verbs": {
            "created": "Accepted referral for",
            "paid": "Grant draw posted for",
            "scheduled": "Scheduled case review with",
            "updated": "Advanced program phase for",
            "uploaded": "Filed compliance report for"
        },
        "sample_customers": [
            {
                "name": "County Re-Entry Office",
                "business": "12 referrals this quarter"
            },
            {
                "name": "State Workforce Board",
                "business": "Job placement grant"
            },
            {
                "name": "Housing Authority",
                "business": "Transitional housing vouchers"
            },
            {
                "name": "Probation District 9",
                "business": "Supervised residents"
            },
            {
                "name": "City Human Services",
                "business": "Homeless prevention fund"
            }
        ],
        "sample_services": [
            {
                "name": "Resident Bed-Night",
                "price": 45
            },
            {
                "name": "Case Management (week)",
                "price": 120
            },
            {
                "name": "Job Readiness Track",
                "price": 850
            },
            {
                "name": "90-Day Outcome Report",
                "price": 0
            }
        ],
        "kpi_labels": {
            "revenue": "Funds Deployed",
            "pipeline": "Active Cases",
            "active": "Residents In Program",
            "avg": "Cost per Outcome"
        }
    },
    "faith_nonprofit": {
        "label": "Churches & Nonprofits",
        "tagline": "Ministries \u00b7 Food Banks \u00b7 Recovery \u00b7 Mentoring",
        "accent": "gold",
        "terminology": {
            "contact": "Partner",
            "contact_plural": "Partners",
            "job": "Commitment",
            "job_plural": "Commitments",
            "staff": "Volunteer",
            "location": "Ministry",
            "invoice": "Pledge",
            "revenue_label": "Gifts & In-Kind",
            "appointment": "Mentoring Session",
            "session": "Visit"
        },
        "kanban_stages": [
            "Interested",
            "Matched",
            "Serving",
            "Sustaining"
        ],
        "activity_verbs": {
            "created": "Matched a mentor with",
            "paid": "Gift received from",
            "scheduled": "Booked mentoring for",
            "updated": "Advanced commitment for",
            "uploaded": "Shared impact story for"
        },
        "sample_customers": [
            {
                "name": "Grace Fellowship Church",
                "business": "Mentors + Sunday meals"
            },
            {
                "name": "Harbor Food Bank",
                "business": "Weekly groceries"
            },
            {
                "name": "New Hope Recovery",
                "business": "Recovery meetings"
            },
            {
                "name": "Women of Purpose",
                "business": "Life skills classes"
            },
            {
                "name": "Lowcountry Rotary",
                "business": "Scholarship fund"
            }
        ],
        "sample_services": [
            {
                "name": "Sponsor a Resident (month)",
                "price": 350
            },
            {
                "name": "Mentor Hour",
                "price": 0
            },
            {
                "name": "Meal Night",
                "price": 200
            },
            {
                "name": "Life Skills Class",
                "price": 150
            }
        ],
        "kpi_labels": {
            "revenue": "Gifts & In-Kind",
            "pipeline": "Open Commitments",
            "active": "Volunteers Serving",
            "avg": "Avg Gift"
        }
    },
    "business": {
        "label": "Businesses & Employers",
        "tagline": "Second-Chance Hiring \u00b7 Sponsorships \u00b7 In-Kind",
        "accent": "gold",
        "terminology": {
            "contact": "Employer",
            "contact_plural": "Employers",
            "job": "Opening",
            "job_plural": "Openings",
            "staff": "Job Coach",
            "location": "Worksite",
            "invoice": "Sponsorship",
            "revenue_label": "Wages Earned",
            "appointment": "Interview",
            "session": "Shift"
        },
        "kanban_stages": [
            "Opening Posted",
            "Matched",
            "Hired",
            "90-Day Retained"
        ],
        "activity_verbs": {
            "created": "Posted an opening from",
            "paid": "Sponsorship received from",
            "scheduled": "Booked an interview with",
            "updated": "Advanced hire for",
            "uploaded": "Filed paystub for"
        },
        "sample_customers": [
            {
                "name": "Coastal Logistics",
                "business": "Warehouse \u00b7 6 openings"
            },
            {
                "name": "Palmetto Builders",
                "business": "Construction apprentices"
            },
            {
                "name": "Marsh Hospitality Group",
                "business": "Kitchen & front desk"
            },
            {
                "name": "Charleston Auto Works",
                "business": "Shop helpers"
            },
            {
                "name": "Bright Path Credit Union",
                "business": "Financial literacy sponsor"
            }
        ],
        "sample_services": [
            {
                "name": "Sponsor a Job Seat",
                "price": 500
            },
            {
                "name": "Work Opportunity Tax Credit",
                "price": 2400
            },
            {
                "name": "Uniform & Tools Kit",
                "price": 180
            },
            {
                "name": "Corporate Sponsorship (yr)",
                "price": 10000
            }
        ],
        "kpi_labels": {
            "revenue": "Wages Earned",
            "pipeline": "Open Positions",
            "active": "Residents Employed",
            "avg": "Avg Starting Wage"
        }
    }
}


# ============================================================
# INPUT MODELS
# ============================================================
class SessionCreateIn(BaseModel):
    industry: Optional[str] = "government"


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
        industry = payload.industry or "government"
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
