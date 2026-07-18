from fastapi import FastAPI, APIRouter, HTTPException
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import asyncio
import logging
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr, ConfigDict
from typing import List, Optional
import uuid
from datetime import datetime, timezone

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# ---- Resend (optional; graceful fallback if key missing) ----
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '').strip()
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'onboarding@resend.dev')
OWNER_EMAIL = os.environ.get('OWNER_EMAIL', 'william@nexengines.com')

resend = None
if RESEND_API_KEY:
    try:
        import resend as _resend
        _resend.api_key = RESEND_API_KEY
        resend = _resend
    except Exception as _e:
        logging.warning(f"Resend not initialized: {_e}")

# ---- Mongo ----
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# ---- FastAPI ----
app = FastAPI(title="NEX API")
api_router = APIRouter(prefix="/api")


# ============================================================
# MODELS
# ============================================================
class StatusCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_name: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StatusCheckCreate(BaseModel):
    client_name: str


class FrictionAuditCreate(BaseModel):
    # ── Step 1 · Business Identity ──
    business_name: str
    industry: str
    team_size: str
    years_in_business: Optional[str] = ""
    website: Optional[str] = ""
    service_area: Optional[str] = ""

    # ── Step 2 · Current Tech Stack ──
    comms_tools: List[str] = Field(default_factory=list)
    scheduling_tools: List[str] = Field(default_factory=list)
    invoicing_tools: List[str] = Field(default_factory=list)
    crm_tools: List[str] = Field(default_factory=list)
    inventory_tools: List[str] = Field(default_factory=list)
    reporting_tools: List[str] = Field(default_factory=list)
    tech_frustrations: Optional[str] = ""

    # ── Step 3 · Bottlenecks ──
    bottleneck: str
    secondary_bottleneck: Optional[str] = ""
    data_leakage: Optional[str] = ""
    bottleneck_frequency: Optional[str] = ""
    revenue_impact: Optional[str] = ""

    # ── Step 4 · Goals & Vision ──
    success_90_days: Optional[str] = ""
    key_kpis: List[str] = Field(default_factory=list)
    growth_goals_12mo: Optional[str] = ""
    required_integrations: Optional[str] = ""

    # ── Step 5 · Timing, Budget & Contact ──
    timeline: str
    budget_tier: Optional[str] = ""
    preferred_engagement: Optional[str] = ""
    best_call_time: Optional[str] = ""
    full_name: str
    email: EmailStr
    phone: Optional[str] = ""

    # Legacy compatibility
    current_tools: Optional[str] = ""


class FrictionAuditRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))

    business_name: str
    industry: str
    team_size: str
    years_in_business: Optional[str] = ""
    website: Optional[str] = ""
    service_area: Optional[str] = ""

    comms_tools: List[str] = Field(default_factory=list)
    scheduling_tools: List[str] = Field(default_factory=list)
    invoicing_tools: List[str] = Field(default_factory=list)
    crm_tools: List[str] = Field(default_factory=list)
    inventory_tools: List[str] = Field(default_factory=list)
    reporting_tools: List[str] = Field(default_factory=list)
    tech_frustrations: Optional[str] = ""

    bottleneck: str
    secondary_bottleneck: Optional[str] = ""
    data_leakage: Optional[str] = ""
    bottleneck_frequency: Optional[str] = ""
    revenue_impact: Optional[str] = ""

    success_90_days: Optional[str] = ""
    key_kpis: List[str] = Field(default_factory=list)
    growth_goals_12mo: Optional[str] = ""
    required_integrations: Optional[str] = ""

    timeline: str
    budget_tier: Optional[str] = ""
    preferred_engagement: Optional[str] = ""
    best_call_time: Optional[str] = ""
    full_name: str
    email: str
    phone: Optional[str] = ""
    current_tools: Optional[str] = ""

    engine_recommendation: str
    friction_score: int
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ============================================================
# BUSINESS LOGIC
# ============================================================
FLOW_INDUSTRIES = {"trades", "logistics", "construction", "hvac", "landscaping", "manufacturing", "field service"}
BOOKING_INDUSTRIES = {"hospitality", "salon", "clinic", "medical", "wellness", "service", "restaurant"}
CAPITAL_INDUSTRIES = {"retail", "b2b", "ecommerce", "wholesale", "professional services", "consulting"}


def recommend_engine(industry: str, bottleneck: str) -> str:
    text = f"{industry} {bottleneck}".lower()
    if any(k in text for k in FLOW_INDUSTRIES):
        return "Flow Engine"
    if any(k in text for k in BOOKING_INDUSTRIES):
        return "Booking Engine"
    if any(k in text for k in CAPITAL_INDUSTRIES):
        return "Capital Engine"
    # bottleneck-based fallback
    if any(k in text for k in ["inventory", "field", "shop", "supplier", "truck", "route"]):
        return "Flow Engine"
    if any(k in text for k in ["booking", "schedule", "appointment", "client"]):
        return "Booking Engine"
    return "Capital Engine"


def compute_friction_score(payload: FrictionAuditCreate) -> int:
    score = 40
    if len(payload.bottleneck) > 40:
        score += 10
    if payload.secondary_bottleneck:
        score += 5
    if payload.data_leakage:
        score += 5
    if payload.revenue_impact:
        score += 10
    if payload.timeline.lower() in {"asap", "urgent", "this month", "asap (this month)", "immediate"}:
        score += 15
    if int(''.join([c for c in payload.team_size if c.isdigit()]) or 0) >= 5:
        score += 5
    if payload.success_90_days:
        score += 5
    if payload.key_kpis:
        score += 3
    if payload.tech_frustrations:
        score += 2
    return min(score, 98)


def _list(items: List[str]) -> str:
    return ", ".join(items) if items else "—"


def build_owner_email_html(record: FrictionAuditRecord) -> str:
    return f"""
    <table width="100%" cellpadding="0" cellspacing="0" style="font-family:-apple-system,Segoe UI,sans-serif;background:#0B0F19;padding:24px;">
      <tr><td>
        <table width="640" cellpadding="0" cellspacing="0" align="center" style="background:#0F172A;border:1px solid #334155;">
          <tr><td style="padding:28px;border-bottom:1px solid #334155;">
            <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">NEX // ENGINE BRIEF · NEW LEAD</div>
            <h2 style="color:#F8FAFC;margin:10px 0 0;font-size:24px;">{record.business_name}</h2>
            <div style="font-family:'JetBrains Mono',monospace;font-size:12px;color:#94A3B8;margin-top:8px;">
              Friction Score: <span style="color:#D4AF37;font-weight:700;">{record.friction_score}/100</span> ·
              Recommended: <span style="color:#F8FAFC;">{record.engine_recommendation}</span>
            </div>
          </td></tr>

          <!-- Business identity -->
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// BUSINESS IDENTITY</div>
            <strong style="color:#94A3B8;">Industry:</strong> {record.industry} &nbsp;·&nbsp;
            <strong style="color:#94A3B8;">Team:</strong> {record.team_size} &nbsp;·&nbsp;
            <strong style="color:#94A3B8;">Years:</strong> {record.years_in_business or '—'}<br/>
            <strong style="color:#94A3B8;">Service area:</strong> {record.service_area or '—'} &nbsp;·&nbsp;
            <strong style="color:#94A3B8;">Website:</strong> {record.website or '—'}
          </td></tr>

          <!-- Contact -->
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// CONTACT</div>
            <strong style="color:#F8FAFC;">{record.full_name}</strong> · <a href="mailto:{record.email}" style="color:#D4AF37;text-decoration:none;">{record.email}</a> · {record.phone or 'no phone'}<br/>
            <strong style="color:#94A3B8;">Best call time:</strong> {record.best_call_time or '—'}
          </td></tr>

          <!-- Tech Stack -->
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// CURRENT TECH STACK</div>
            <strong style="color:#94A3B8;">Comms:</strong> {_list(record.comms_tools)}<br/>
            <strong style="color:#94A3B8;">Scheduling:</strong> {_list(record.scheduling_tools)}<br/>
            <strong style="color:#94A3B8;">Invoicing / Payments:</strong> {_list(record.invoicing_tools)}<br/>
            <strong style="color:#94A3B8;">CRM / Customer records:</strong> {_list(record.crm_tools)}<br/>
            <strong style="color:#94A3B8;">Inventory / Assets:</strong> {_list(record.inventory_tools)}<br/>
            <strong style="color:#94A3B8;">Reporting / Analytics:</strong> {_list(record.reporting_tools)}<br/>
            <strong style="color:#94A3B8;">Frustrations:</strong> {record.tech_frustrations or '—'}
          </td></tr>

          <!-- Bottlenecks -->
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// BOTTLENECKS</div>
            <strong style="color:#94A3B8;">Primary:</strong><br/>{record.bottleneck}<br/><br/>
            <strong style="color:#94A3B8;">Secondary:</strong> {record.secondary_bottleneck or '—'}<br/>
            <strong style="color:#94A3B8;">Where data slips:</strong> {record.data_leakage or '—'}<br/>
            <strong style="color:#94A3B8;">Frequency:</strong> {record.bottleneck_frequency or '—'} ·
            <strong style="color:#94A3B8;">Revenue impact:</strong> {record.revenue_impact or '—'}
          </td></tr>

          <!-- Goals -->
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// GOALS &amp; VISION</div>
            <strong style="color:#94A3B8;">90-day success:</strong><br/>{record.success_90_days or '—'}<br/><br/>
            <strong style="color:#94A3B8;">Key KPIs:</strong> {_list(record.key_kpis)}<br/>
            <strong style="color:#94A3B8;">12-month growth:</strong> {record.growth_goals_12mo or '—'}<br/>
            <strong style="color:#94A3B8;">Required integrations:</strong> {record.required_integrations or '—'}
          </td></tr>

          <!-- Timing -->
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// TIMING &amp; ENGAGEMENT</div>
            <strong style="color:#94A3B8;">Timeline:</strong> {record.timeline} ·
            <strong style="color:#94A3B8;">Budget tier:</strong> {record.budget_tier or '—'}<br/>
            <strong style="color:#94A3B8;">Preferred engagement:</strong> {record.preferred_engagement or '—'}
          </td></tr>

          <tr><td style="padding:14px 28px;border-top:1px solid #334155;font-family:'JetBrains Mono',monospace;font-size:10px;color:#64748B;letter-spacing:2px;">
            SUBMITTED {record.submitted_at.strftime('%Y-%m-%d %H:%M UTC')} · REF {record.id[:8].upper()}
          </td></tr>
        </table>
      </td></tr>
    </table>
    """


def build_confirmation_email_html(record: FrictionAuditRecord) -> str:
    return f"""
    <table width="100%" cellpadding="0" cellspacing="0" style="font-family:-apple-system, sans-serif; background:#0B0F19; padding:24px;">
      <tr><td>
        <table width="600" cellpadding="0" cellspacing="0" align="center" style="background:#0F172A; border:1px solid #334155;">
          <tr><td style="padding:32px 24px; border-bottom:1px solid #334155;">
            <div style="font-family:'JetBrains Mono', monospace; font-size:11px; letter-spacing:3px; color:#D4AF37; text-transform:uppercase;">NEX // AUDIT RECEIVED</div>
            <h1 style="color:#F8FAFC; margin:12px 0 0; font-size:28px; font-family:Georgia, serif;">Your Friction Audit is In.</h1>
          </td></tr>
          <tr><td style="padding:24px; color:#E2E8F0; font-size:15px; line-height:1.7;">
            <p>{record.full_name.split(' ')[0]},</p>
            <p>We received your friction audit for <strong style="color:#F8FAFC;">{record.business_name}</strong>. Based on your inputs, our engine matcher recommends the <strong style="color:#D4AF37;">{record.engine_recommendation}</strong> as your fastest path to relief.</p>
            <p><strong style="color:#94A3B8;">Preliminary friction score:</strong> <span style="color:#D4AF37; font-weight:700; font-family:'JetBrains Mono', monospace;">{record.friction_score}/100</span></p>
            <p>William O. Smith or a NEX Operational Architect will reach out within <strong>one business day</strong> to schedule your 48-hour prototype call.</p>
            <p style="margin-top:24px; color:#94A3B8; font-size:13px;">— The NEX Team<br/>A digital infrastructure initiative by Learning Institute For Empowerment LLC</p>
          </td></tr>
        </table>
      </td></tr>
    </table>
    """


async def send_email_safe(to: str, subject: str, html: str) -> Optional[str]:
    if not resend:
        logger.info(f"[EMAIL SKIPPED — no RESEND key] to={to} subj={subject}")
        return None
    try:
        params = {"from": SENDER_EMAIL, "to": [to], "subject": subject, "html": html}
        result = await asyncio.to_thread(resend.Emails.send, params)
        return result.get("id") if isinstance(result, dict) else None
    except Exception as e:
        logger.error(f"Resend send failed to {to}: {e}")
        return None


# ============================================================
# ROUTES
# ============================================================
@api_router.get("/")
async def root():
    return {"service": "NEX", "status": "engine online"}


@api_router.post("/status", response_model=StatusCheck)
async def create_status_check(input: StatusCheckCreate):
    status_obj = StatusCheck(**input.model_dump())
    doc = status_obj.model_dump()
    doc['timestamp'] = doc['timestamp'].isoformat()
    await db.status_checks.insert_one(doc)
    return status_obj


@api_router.get("/status", response_model=List[StatusCheck])
async def get_status_checks():
    docs = await db.status_checks.find({}, {"_id": 0}).to_list(1000)
    for d in docs:
        if isinstance(d.get('timestamp'), str):
            d['timestamp'] = datetime.fromisoformat(d['timestamp'])
    return docs


@api_router.post("/friction-audit")
async def submit_friction_audit(payload: FrictionAuditCreate):
    engine = recommend_engine(payload.industry, payload.bottleneck)
    score = compute_friction_score(payload)

    record = FrictionAuditRecord(
        **payload.model_dump(),
        engine_recommendation=engine,
        friction_score=score,
    )

    doc = record.model_dump()
    doc['submitted_at'] = doc['submitted_at'].isoformat()
    await db.friction_audits.insert_one(doc)

    # Fire emails (best-effort, non-blocking behavior for user response)
    owner_html = build_owner_email_html(record)
    confirm_html = build_confirmation_email_html(record)

    owner_id = await send_email_safe(OWNER_EMAIL, f"[NEX] Friction Audit — {record.business_name} ({score}/100)", owner_html)
    confirm_id = await send_email_safe(record.email, "Your NEX Friction Audit — Received", confirm_html)

    return {
        "success": True,
        "id": record.id,
        "engine_recommendation": engine,
        "friction_score": score,
        "email_sent": bool(owner_id or confirm_id),
    }


@api_router.get("/friction-audit")
async def list_friction_audits():
    docs = await db.friction_audits.find({}, {"_id": 0}).sort("submitted_at", -1).to_list(500)
    return {"count": len(docs), "items": docs}


# ============================================================
# APP WIRING
# ============================================================
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
