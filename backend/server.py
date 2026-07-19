from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import os
import re
import uuid
import logging
import asyncio
import secrets
from datetime import datetime, timezone, timedelta
from typing import List, Optional

import bcrypt
import jwt
import stripe
from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, Header, Body
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, EmailStr, ConfigDict

# ============================================================
# CONFIG
# ============================================================
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "onboarding@resend.dev")
OWNER_EMAIL = os.environ.get("OWNER_EMAIL", "william@nexengines.com")

JWT_SECRET = os.environ.get("JWT_SECRET", secrets.token_hex(32))
JWT_ALGO = "HS256"
ACCESS_TTL_DAYS = 30

ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", OWNER_EMAIL).lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "changeme")

STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "sk_test_emergent")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
STRIPE_MODE = os.environ.get("STRIPE_MODE", "test")
CONSULTATION_FEE_DEFAULT = int(os.environ.get("CONSULTATION_FEE_DEFAULT", "499"))
STRIPE_ONBOARDING_URL = os.environ.get("STRIPE_ONBOARDING_URL", "")
CAL_COM_URL = os.environ.get("CAL_COM_URL", "").strip()

stripe.api_key = STRIPE_SECRET_KEY

# Resend init
resend = None
if RESEND_API_KEY:
    try:
        import resend as _resend
        _resend.api_key = RESEND_API_KEY
        resend = _resend
    except Exception as _e:
        logging.warning(f"Resend init failed: {_e}")

# Mongo
mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]

# Logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# ============================================================
# APP
# ============================================================
app = FastAPI(title="NEX API")
api = APIRouter(prefix="/api")

# ============================================================
# AUTH HELPERS
# ============================================================
def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode("utf-8")[:72], hashed.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(days=ACCESS_TTL_DAYS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)


async def get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization[7:]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


# ============================================================
# MODELS
# ============================================================
class LoginIn(BaseModel):
    email: EmailStr
    password: str


class FrictionAuditCreate(BaseModel):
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
    email: EmailStr
    phone: Optional[str] = ""
    current_tools: Optional[str] = ""


class BriefUpdate(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None
    consultation_fee: Optional[int] = None


class AcceptIn(BaseModel):
    consultation_fee: Optional[int] = None
    origin_url: str


class PreviewCreate(BaseModel):
    client_name: str
    business_name: str
    slug: Optional[str] = None
    preview_url: Optional[str] = ""
    access_code: Optional[str] = ""
    status: Optional[str] = "in_progress"
    notes: Optional[str] = ""
    brief_id: Optional[str] = ""


class PreviewUpdate(BaseModel):
    client_name: Optional[str] = None
    business_name: Optional[str] = None
    preview_url: Optional[str] = None
    access_code: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


class CheckoutIn(BaseModel):
    origin_url: str


# ============================================================
# BUSINESS LOGIC
# ============================================================
FLOW = {"trades", "logistics", "construction", "hvac", "landscaping", "manufacturing", "field service"}
BOOK = {"hospitality", "salon", "clinic", "medical", "wellness", "service", "restaurant"}
CAP = {"retail", "b2b", "ecommerce", "wholesale", "professional services", "consulting"}


def recommend_engine(industry: str, bottleneck: str) -> str:
    t = f"{industry} {bottleneck}".lower()
    if any(k in t for k in FLOW):
        return "Flow Engine"
    if any(k in t for k in BOOK):
        return "Booking Engine"
    if any(k in t for k in CAP):
        return "Capital Engine"
    if any(k in t for k in ["inventory", "field", "shop", "supplier", "truck", "route"]):
        return "Flow Engine"
    if any(k in t for k in ["booking", "schedule", "appointment"]):
        return "Booking Engine"
    return "Capital Engine"


def compute_friction_score(p: FrictionAuditCreate) -> int:
    s = 40
    if len(p.bottleneck) > 40: s += 10
    if p.secondary_bottleneck: s += 5
    if p.data_leakage: s += 5
    if p.revenue_impact: s += 10
    if p.timeline.lower() in {"asap", "urgent", "asap (this month)", "this month", "immediate"}: s += 15
    if int("".join([c for c in p.team_size if c.isdigit()]) or 0) >= 5: s += 5
    if p.success_90_days: s += 5
    if p.key_kpis: s += 3
    if p.tech_frustrations: s += 2
    return min(s, 98)


def _list(items: List[str]) -> str:
    return ", ".join(items) if items else "—"


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (s or "preview") + "-" + secrets.token_urlsafe(4).lower().replace("_", "").replace("-", "")[:6]


def send_email_safe_sync(to: str, subject: str, html: str) -> Optional[str]:
    if not resend:
        logger.info(f"[EMAIL SKIPPED — no RESEND key] to={to} subj={subject}")
        return None
    try:
        params = {"from": SENDER_EMAIL, "to": [to], "subject": subject, "html": html}
        result = resend.Emails.send(params)
        return result.get("id") if isinstance(result, dict) else None
    except Exception as e:
        logger.error(f"Resend failed to {to}: {e}")
        return None


async def send_email_safe(to: str, subject: str, html: str) -> Optional[str]:
    return await asyncio.to_thread(send_email_safe_sync, to, subject, html)


# ============================================================
# EMAIL TEMPLATES
# ============================================================
def build_owner_email_html(r: dict) -> str:
    return f"""
    <table width="100%" cellpadding="0" cellspacing="0" style="font-family:-apple-system,sans-serif;background:#0B0F19;padding:24px;">
      <tr><td>
        <table width="640" cellpadding="0" cellspacing="0" align="center" style="background:#0F172A;border:1px solid #334155;">
          <tr><td style="padding:28px;border-bottom:1px solid #334155;">
            <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">NEX // ENGINE BRIEF · NEW LEAD</div>
            <h2 style="color:#F8FAFC;margin:10px 0 0;font-size:24px;">{r['business_name']}</h2>
            <div style="font-family:'JetBrains Mono',monospace;font-size:12px;color:#94A3B8;margin-top:8px;">
              Friction Score: <span style="color:#D4AF37;font-weight:700;">{r['friction_score']}/100</span> ·
              Recommended: <span style="color:#F8FAFC;">{r['engine_recommendation']}</span>
            </div>
          </td></tr>
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// BUSINESS IDENTITY</div>
            <strong>Industry:</strong> {r['industry']} · <strong>Team:</strong> {r['team_size']} · <strong>Years:</strong> {r.get('years_in_business') or '—'}<br/>
            <strong>Service area:</strong> {r.get('service_area') or '—'} · <strong>Website:</strong> {r.get('website') or '—'}
          </td></tr>
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// CONTACT</div>
            <strong>{r['full_name']}</strong> · <a href="mailto:{r['email']}" style="color:#D4AF37;">{r['email']}</a> · {r.get('phone') or 'no phone'}<br/>
            <strong>Best call:</strong> {r.get('best_call_time') or '—'}
          </td></tr>
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// STACK</div>
            <strong>Comms:</strong> {_list(r.get('comms_tools', []))}<br/>
            <strong>Scheduling:</strong> {_list(r.get('scheduling_tools', []))}<br/>
            <strong>Invoicing:</strong> {_list(r.get('invoicing_tools', []))}<br/>
            <strong>CRM:</strong> {_list(r.get('crm_tools', []))}<br/>
            <strong>Inventory:</strong> {_list(r.get('inventory_tools', []))}<br/>
            <strong>Reporting:</strong> {_list(r.get('reporting_tools', []))}<br/>
            <strong>Frustrations:</strong> {r.get('tech_frustrations') or '—'}
          </td></tr>
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// BOTTLENECKS</div>
            <strong>Primary:</strong><br/>{r['bottleneck']}<br/><br/>
            <strong>Secondary:</strong> {r.get('secondary_bottleneck') or '—'}<br/>
            <strong>Where data slips:</strong> {r.get('data_leakage') or '—'}<br/>
            <strong>Frequency:</strong> {r.get('bottleneck_frequency') or '—'} · <strong>Cost:</strong> {r.get('revenue_impact') or '—'}
          </td></tr>
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;border-bottom:1px solid #1E293B;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// GOALS</div>
            <strong>90-day success:</strong><br/>{r.get('success_90_days') or '—'}<br/><br/>
            <strong>KPIs:</strong> {_list(r.get('key_kpis', []))}<br/>
            <strong>12-mo goal:</strong> {r.get('growth_goals_12mo') or '—'}<br/>
            <strong>Integrations:</strong> {r.get('required_integrations') or '—'}
          </td></tr>
          <tr><td style="padding:20px 28px;color:#E2E8F0;font-size:13px;line-height:1.7;">
            <div style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:10px;">// TIMING</div>
            <strong>Timeline:</strong> {r['timeline']} · <strong>Budget:</strong> {r.get('budget_tier') or '—'} · <strong>Engagement:</strong> {r.get('preferred_engagement') or '—'}
          </td></tr>
          <tr><td style="padding:14px 28px;border-top:1px solid #334155;font-family:'JetBrains Mono',monospace;font-size:10px;color:#64748B;letter-spacing:2px;">
            REF {r['id'][:8].upper()} · {r['submitted_at']}
          </td></tr>
        </table>
      </td></tr>
    </table>
    """


def build_confirmation_email_html(r: dict) -> str:
    first = r['full_name'].split(' ')[0]
    return f"""
    <table width="100%" cellpadding="0" cellspacing="0" style="font-family:-apple-system,sans-serif;background:#0B0F19;padding:24px;">
      <tr><td>
        <table width="600" cellpadding="0" cellspacing="0" align="center" style="background:#0F172A;border:1px solid #334155;">
          <tr><td style="padding:32px 24px;border-bottom:1px solid #334155;">
            <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">NEX // BRIEF RECEIVED</div>
            <h1 style="color:#F8FAFC;margin:12px 0 0;font-size:28px;font-family:Georgia,serif;">Your Engine Brief is in.</h1>
          </td></tr>
          <tr><td style="padding:24px;color:#E2E8F0;font-size:15px;line-height:1.7;">
            <p>{first},</p>
            <p>We received your Engine Brief for <strong>{r['business_name']}</strong>. Based on your inputs, our engine matcher recommends the <strong style="color:#D4AF37;">{r['engine_recommendation']}</strong>.</p>
            <p><strong>Preliminary friction score:</strong> <span style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-weight:700;">{r['friction_score']}/100</span></p>
            <p>William O. Smith reviews every brief personally. If it's a fit, you'll receive an acceptance link with the consultation fee within one business day — then we begin your prototype.</p>
            <p style="margin-top:24px;color:#94A3B8;font-size:13px;">— The NEX Team<br/>Learning Institute For Empowerment LLC</p>
          </td></tr>
        </table>
      </td></tr>
    </table>
    """


def build_acceptance_email_html(r: dict, checkout_url: str, fee: int) -> str:
    first = r['full_name'].split(' ')[0]
    cal_block = ""
    if CAL_COM_URL:
        cal_block = f"""
            <div style="margin:24px 0;padding:18px;background:#0B0F19;border:1px solid #334155;text-align:center;">
              <div style="font-family:'JetBrains Mono',monospace;font-size:10px;letter-spacing:2px;color:#94A3B8;margin-bottom:10px;">// OR SCHEDULE YOUR 48-HR KICKOFF CALL FIRST</div>
              <a href="{CAL_COM_URL}" style="display:inline-block;color:#D4AF37;text-decoration:none;font-family:'JetBrains Mono',monospace;font-size:12px;letter-spacing:0.15em;text-transform:uppercase;border:1px solid #D4AF37;padding:10px 20px;">→ Book a Kickoff Call</a>
            </div>
        """
    return f"""
    <table width="100%" cellpadding="0" cellspacing="0" style="font-family:-apple-system,sans-serif;background:#0B0F19;padding:24px;">
      <tr><td>
        <table width="600" cellpadding="0" cellspacing="0" align="center" style="background:#0F172A;border:1px solid #334155;">
          <tr><td style="padding:32px 24px;border-bottom:1px solid #334155;">
            <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">NEX // BRIEF ACCEPTED</div>
            <h1 style="color:#F8FAFC;margin:12px 0 0;font-size:28px;font-family:Georgia,serif;">You&apos;re in, {first}.</h1>
          </td></tr>
          <tr><td style="padding:24px;color:#E2E8F0;font-size:15px;line-height:1.75;">
            <p>William personally reviewed your Engine Brief for <strong>{r['business_name']}</strong> — and it's a fit.</p>
            <p>To secure your <strong>48-hour prototype build</strong>, complete the consultation fee below. Once paid, you'll receive a private preview link within one business day and can watch your engine come to life in real time.</p>
            <div style="margin:28px 0;padding:20px;background:#0B0F19;border:1px solid #D4AF37;">
              <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;">// CONSULTATION FEE</div>
              <div style="font-family:Georgia,serif;font-size:40px;color:#F8FAFC;margin:6px 0;">${fee}<span style="color:#94A3B8;font-size:16px;"> USD</span></div>
              <div style="font-family:'JetBrains Mono',monospace;font-size:11px;color:#94A3B8;">applied toward your total build</div>
            </div>
            <div style="text-align:center;margin:28px 0;">
              <a href="{checkout_url}" style="display:inline-block;background:#D4AF37;color:#0A192F;font-weight:700;padding:16px 36px;text-decoration:none;letter-spacing:0.02em;">Accept &amp; Pay Consultation Fee →</a>
            </div>
            {cal_block}
            <p style="color:#94A3B8;font-size:13px;">This link is unique to you. Secure payment via Stripe.</p>
            <p style="margin-top:20px;color:#94A3B8;font-size:13px;">— William O. Smith<br/>NEX · Learning Institute For Empowerment LLC</p>
          </td></tr>
        </table>
      </td></tr>
    </table>
    """


# ============================================================
# PUBLIC ROUTES
# ============================================================
@api.get("/")
async def root():
    return {"service": "NEX", "status": "engine online"}


@api.post("/friction-audit")
async def submit_friction_audit(payload: FrictionAuditCreate):
    engine = recommend_engine(payload.industry, payload.bottleneck)
    score = compute_friction_score(payload)
    rec = {
        **payload.model_dump(),
        "id": str(uuid.uuid4()),
        "engine_recommendation": engine,
        "friction_score": score,
        "status": "new",
        "notes": "",
        "consultation_fee": CONSULTATION_FEE_DEFAULT,
        "stripe_session_id": None,
        "payment_status": "pending",
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.friction_audits.insert_one({**rec})

    owner_id = await send_email_safe(
        OWNER_EMAIL,
        f"[NEX] Engine Brief — {rec['business_name']} ({score}/100)",
        build_owner_email_html(rec),
    )
    confirm_id = await send_email_safe(
        rec["email"],
        "Your NEX Engine Brief — Received",
        build_confirmation_email_html(rec),
    )

    return {
        "success": True,
        "id": rec["id"],
        "engine_recommendation": engine,
        "friction_score": score,
        "email_sent": bool(owner_id or confirm_id),
    }


# ============================================================
# AUTH ROUTES
# ============================================================
@api.post("/auth/login")
async def login(payload: LoginIn):
    email = payload.email.lower()
    user = await db.users.find_one({"email": email})
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(user["id"], user["email"])
    return {
        "token": token,
        "user": {"id": user["id"], "email": user["email"], "name": user.get("name", "Owner"), "role": user.get("role", "admin")},
    }


@api.get("/auth/me")
async def me(current=Depends(get_current_user)):
    return current


# ============================================================
# ADMIN ROUTES
# ============================================================
@api.get("/admin/briefs")
async def list_briefs(status: Optional[str] = None, _=Depends(get_current_user)):
    q = {"status": status} if status else {}
    docs = await db.friction_audits.find(q, {"_id": 0}).sort("submitted_at", -1).to_list(500)
    return {"count": len(docs), "items": docs}


@api.get("/admin/briefs/{brief_id}")
async def get_brief(brief_id: str, _=Depends(get_current_user)):
    doc = await db.friction_audits.find_one({"id": brief_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Brief not found")
    return doc


@api.patch("/admin/briefs/{brief_id}")
async def update_brief(brief_id: str, upd: BriefUpdate, _=Depends(get_current_user)):
    patch = {k: v for k, v in upd.model_dump().items() if v is not None}
    if not patch:
        raise HTTPException(status_code=400, detail="No fields to update")
    r = await db.friction_audits.update_one({"id": brief_id}, {"$set": patch})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Brief not found")
    doc = await db.friction_audits.find_one({"id": brief_id}, {"_id": 0})
    return doc


@api.post("/admin/briefs/{brief_id}/accept")
async def accept_brief(brief_id: str, body: AcceptIn, _=Depends(get_current_user)):
    brief = await db.friction_audits.find_one({"id": brief_id}, {"_id": 0})
    if not brief:
        raise HTTPException(status_code=404, detail="Brief not found")

    # Idempotency — if we already have a live Stripe session for this brief, reuse it
    existing_sid = brief.get("stripe_session_id")
    if existing_sid and brief.get("payment_status") != "failed":
        try:
            existing = stripe.checkout.Session.retrieve(existing_sid)
            if existing.status in ("open", "complete") and existing.url:
                return {
                    "success": True,
                    "checkout_url": existing.url,
                    "session_id": existing_sid,
                    "email_sent": False,
                    "reused": True,
                }
        except Exception:
            pass  # fall through and create fresh

    fee = body.consultation_fee or brief.get("consultation_fee") or CONSULTATION_FEE_DEFAULT
    origin = body.origin_url.rstrip("/")

    try:
        session = stripe.checkout.Session.create(
            line_items=[
                {
                    "price_data": {
                        "currency": "usd",
                        "unit_amount": int(fee) * 100,
                        "product_data": {
                            "name": f"NEX Consultation — {brief['business_name']}",
                            "description": f"Engine Brief consultation fee — {brief.get('engine_recommendation', 'Custom Engine')}",
                        },
                    },
                    "quantity": 1,
                }
            ],
            mode="payment",
            customer_email=brief["email"],
            success_url=f"{origin}/checkout/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{origin}/checkout/cancel",
            metadata={
                "brief_id": brief_id,
                "business_name": brief["business_name"],
                "consultation_fee": str(fee),
            },
        )
    except Exception as e:
        logger.error(f"Stripe session create failed: {e}")
        raise HTTPException(status_code=500, detail=f"Stripe error: {str(e)[:200]}")

    # Persist txn
    await db.payment_transactions.insert_one({
        "session_id": session.id,
        "brief_id": brief_id,
        "amount": fee,
        "currency": "usd",
        "status": "initiated",
        "payment_status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })

    # Update brief
    await db.friction_audits.update_one(
        {"id": brief_id},
        {"$set": {"status": "accepted", "consultation_fee": fee, "stripe_session_id": session.id}},
    )

    # Email prospect
    email_id = await send_email_safe(
        brief["email"],
        f"NEX — Your Engine Brief is Accepted · {brief['business_name']}",
        build_acceptance_email_html(brief, session.url, fee),
    )

    return {"success": True, "checkout_url": session.url, "session_id": session.id, "email_sent": bool(email_id)}


@api.post("/admin/briefs/{brief_id}/reject")
async def reject_brief(brief_id: str, _=Depends(get_current_user)):
    r = await db.friction_audits.update_one({"id": brief_id}, {"$set": {"status": "rejected"}})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Brief not found")
    return {"success": True}


# ============================================================
# PREVIEW ROUTES
# ============================================================
@api.get("/admin/previews")
async def list_previews(_=Depends(get_current_user)):
    docs = await db.previews.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"count": len(docs), "items": docs}


@api.post("/admin/previews")
async def create_preview(payload: PreviewCreate, _=Depends(get_current_user)):
    slug = payload.slug or slugify(payload.business_name)
    # ensure unique
    exists = await db.previews.find_one({"slug": slug})
    if exists:
        slug = slug + "-" + secrets.token_urlsafe(3)[:5].lower()
    doc = {
        "id": str(uuid.uuid4()),
        "slug": slug,
        "client_name": payload.client_name,
        "business_name": payload.business_name,
        "preview_url": payload.preview_url or "",
        "access_code": payload.access_code or "",
        "status": payload.status or "in_progress",
        "notes": payload.notes or "",
        "brief_id": payload.brief_id or "",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.previews.insert_one({**doc})
    return doc


@api.patch("/admin/previews/{preview_id}")
async def update_preview(preview_id: str, upd: PreviewUpdate, _=Depends(get_current_user)):
    patch = {k: v for k, v in upd.model_dump().items() if v is not None}
    patch["updated_at"] = datetime.now(timezone.utc).isoformat()
    r = await db.previews.update_one({"id": preview_id}, {"$set": patch})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Preview not found")
    doc = await db.previews.find_one({"id": preview_id}, {"_id": 0})
    return doc


@api.delete("/admin/previews/{preview_id}")
async def delete_preview(preview_id: str, _=Depends(get_current_user)):
    r = await db.previews.delete_one({"id": preview_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Preview not found")
    return {"success": True}


@api.get("/previews/{slug}")
async def get_preview_public(slug: str, code: Optional[str] = None):
    doc = await db.previews.find_one({"slug": slug}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Preview not found")
    # If access code is set, require exact match
    if doc.get("access_code"):
        if not code or code != doc["access_code"]:
            return {"slug": slug, "requires_code": True, "business_name": doc.get("business_name", "")}
    return {**doc, "requires_code": False}


# ============================================================
# PAYMENT ROUTES
# ============================================================
@api.get("/payments/status/{session_id}")
async def payment_status(session_id: str):
    record = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0})
    if not record:
        raise HTTPException(status_code=404, detail="Transaction not found")

    # Ask Stripe directly if still pending
    if record.get("payment_status") != "paid":
        try:
            s = stripe.checkout.Session.retrieve(session_id)
            if s.payment_status == "paid" or s.status == "complete":
                now = datetime.now(timezone.utc).isoformat()
                await db.payment_transactions.update_one(
                    {"session_id": session_id, "payment_status": {"$ne": "paid"}},
                    {"$set": {"status": "completed", "payment_status": "paid", "updated_at": now}},
                )
                # flip brief
                if record.get("brief_id"):
                    await db.friction_audits.update_one(
                        {"id": record["brief_id"]}, {"$set": {"status": "paid", "payment_status": "paid"}}
                    )
                record = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0})
        except Exception as e:
            logger.warning(f"Stripe retrieve failed: {e}")

    return {"session_id": session_id, "status": record["status"], "payment_status": record["payment_status"]}


@api.post("/webhook/stripe")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)
    except stripe.error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid signature")
    except Exception as e:
        logger.error(f"Webhook parse error: {e}")
        raise HTTPException(status_code=400, detail="Bad payload")

    obj, t = event["data"]["object"], event["type"]
    now = datetime.now(timezone.utc).isoformat()
    if t == "checkout.session.completed":
        await db.payment_transactions.update_one(
            {"session_id": obj["id"], "payment_status": {"$ne": "paid"}},
            {"$set": {"status": "completed", "payment_status": obj.get("payment_status", "paid"), "updated_at": now}},
        )
        brief_id = (obj.get("metadata") or {}).get("brief_id")
        if brief_id:
            await db.friction_audits.update_one(
                {"id": brief_id}, {"$set": {"status": "paid", "payment_status": "paid"}}
            )
    elif t == "checkout.session.async_payment_failed":
        await db.payment_transactions.update_one(
            {"session_id": obj["id"]}, {"$set": {"status": "failed", "payment_status": "failed", "updated_at": now}}
        )
    return {"status": "ok"}


# ============================================================
# STARTUP
# ============================================================
@app.on_event("startup")
async def startup():
    # Indexes
    try:
        await db.users.create_index("email", unique=True)
        await db.friction_audits.create_index("id", unique=True)
        await db.friction_audits.create_index("submitted_at")
        await db.previews.create_index("slug", unique=True)
        await db.previews.create_index("id", unique=True)
        await db.payment_transactions.create_index("session_id", unique=True)
    except Exception as e:
        logger.warning(f"Index create warn: {e}")

    # Seed admin
    existing = await db.users.find_one({"email": ADMIN_EMAIL})
    if not existing:
        await db.users.insert_one({
            "id": str(uuid.uuid4()),
            "email": ADMIN_EMAIL,
            "password_hash": hash_password(ADMIN_PASSWORD),
            "name": "William O. Smith",
            "role": "admin",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        logger.info(f"Admin seeded: {ADMIN_EMAIL}")
    elif not verify_password(ADMIN_PASSWORD, existing["password_hash"]):
        await db.users.update_one({"email": ADMIN_EMAIL}, {"$set": {"password_hash": hash_password(ADMIN_PASSWORD)}})
        logger.info(f"Admin password refreshed for {ADMIN_EMAIL}")


@app.on_event("shutdown")
async def shutdown():
    client.close()


# ============================================================
# APP WIRING
# ============================================================
app.include_router(api)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
