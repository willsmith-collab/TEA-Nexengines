from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import os
import re
import uuid
import logging
import asyncio
import json
import secrets
from datetime import datetime, timezone, timedelta
from typing import List, Optional

import bcrypt
import httpx
import jwt
import stripe
from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, Header, Body, Form, File, UploadFile
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, EmailStr, ConfigDict

# ============================================================
# CONFIG
# ============================================================
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "hello@theexchangealliance.org")
OWNER_EMAIL = os.environ.get("OWNER_EMAIL", "william@theexchangealliance.org")

# Comma-separated list of admin emails that receive ALL system alerts
# (new leads, incidents, financial notifications).
ADMIN_ALERT_EMAILS = [
    e.strip().lower() for e in os.environ.get(
        "ADMIN_ALERT_EMAILS",
        "william@theexchangealliance.org",
    ).split(",") if e.strip()
]

# Comma-separated list of admin phones (E.164) that receive the same alerts
# via SMS. Silent no-op if empty or SMS_ENABLED is false — SMS engine handles
# all gating internally.
ADMIN_ALERT_PHONES = [
    p.strip() for p in os.environ.get("ADMIN_ALERT_PHONES", "").split(",") if p.strip()
]

# Emergent Auth endpoint (Google SSO — validated per playbook)
EMERGENT_AUTH_SESSION_URL = "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data"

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
from test_accounts import FilteredDB  # noqa: E402
db = FilteredDB(client[os.environ["DB_NAME"]])  # test residents (re_residents.is_test) are filtered out of every read, in one place

# SMS engine (SMSGate Cloud) — silent no-op until SMS_ENABLED=true and creds present
from sms_engine import SmsNotificationEngine, template_new_lead_alert, normalize_e164
sms_engine = SmsNotificationEngine(db)

# Logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# ============================================================
# APP
# ============================================================
app = FastAPI(title="The Exchange Alliance API")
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


def create_access_token(user_id: str, email: str, extra: Optional[dict] = None, ttl: Optional[timedelta] = None) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "type": "access",
        "iat": int(datetime.now(timezone.utc).timestamp()),
        "exp": datetime.now(timezone.utc) + (ttl or timedelta(days=ACCESS_TTL_DAYS)),
        **(extra or {}),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)


async def get_current_user(authorization: Optional[str] = Header(None), request: Request = None) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization[7:]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        if payload.get("ro") and request is not None and request.method not in ("GET", "HEAD", "OPTIONS"):
            raise HTTPException(status_code=403, detail="This is a read-only preview — nothing can be changed here")
        user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        if user.get("status") == "disabled":
            raise HTTPException(status_code=401, detail="This account has been disabled")
        pw_ts = user.get("password_updated_at")
        if pw_ts and payload.get("iat", 0) < int(datetime.fromisoformat(pw_ts).timestamp()):
            raise HTTPException(status_code=401, detail="Your password was changed. Please sign in again.")
        from roles import apply_staff_role, partner_path_ok  # noqa: PLC0415
        user = await apply_staff_role(db, user)
        if payload.get("ro"):
            user = {**user, "preview_by": payload.get("preview_by")}
        if payload.get("las"):
            from login_as import active, tag  # noqa: PLC0415
            s = await active(db, payload["las"])
            tag(request, s)
            user = {**user, "login_as_by": s["by"], "login_as_name": s["target_label"]}
        import card_access as _ca  # noqa: PLC0415
        grant = _ca.grant_for(user, request)
        if user.get("role") == "partner_user" and request is not None:
            from roles import partner_resident_ok  # noqa: PLC0415
            if request.url.path.startswith("/api/re/contacts"):
                from resident_contacts import audit as _contacts_audit  # noqa: PLC0415
                await _contacts_audit(db, user, "denied", filters={"path": request.url.path})
                raise HTTPException(status_code=403, detail="Not available for partner accounts")
            if not grant and not partner_path_ok(request.url.path, user, request.method):
                raise HTTPException(status_code=403, detail="Not available for partner accounts")
            if user.get("allowed_resident_ids") is not None and not await partner_resident_ok(db, request, user):
                if request.method == "POST" and request.url.path.rstrip("/") == "/api/re/residents":
                    raise HTTPException(status_code=403, detail="Adding residents needs Edit on the Intake card")
                raise HTTPException(status_code=404, detail="Resident not found")
        await _ca.enforce(db, user, request)
        return {**user, "card_grant": grant} if grant else user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


def assert_enabled(user: dict) -> None:
    if user.get("status") == "disabled":
        raise HTTPException(status_code=403, detail="This account has been disabled. Contact a Super Admin.")


def require_super_admin(current=Depends(get_current_user)) -> dict:
    if current.get("role") != "super_admin" and not current.get("card_grant"):
        raise HTTPException(status_code=403, detail="Only a Super Admin can manage users.")
    return current


def require_partner(current=Depends(get_current_user)) -> dict:
    """Partner-only endpoints (dual approval, distributions). William is
    seeded as role='super_admin' which is treated as partner-plus."""
    if current.get("role") not in ("partner", "super_admin"):
        raise HTTPException(
            status_code=403,
            detail="Partner access required. Only Partners can approve expenses or record distributions.",
        )
    return current


def require_role(role: str):
    """Factory: returns a FastAPI dependency that gates an endpoint behind a role."""
    async def _dep(current=Depends(get_current_user)) -> dict:
        if current.get("role") != role:
            raise HTTPException(status_code=403, detail=f"{role.replace('_',' ').title()} access required.")
        return current
    return _dep


# ============================================================
# MODELS
# ============================================================
class LoginIn(BaseModel):
    email: EmailStr
    password: str


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str
    new_password: str


class ChangePasswordIn(BaseModel):
    current_password: str = ""
    new_password: str


class PinSetIn(BaseModel):
    pin: str  # 6 digits


class PinLoginIn(BaseModel):
    email: EmailStr
    pin: str


class UserCreateIn(BaseModel):
    name: str
    email: EmailStr
    password: str


class ResetUserPasswordIn(BaseModel):
    new_password: str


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
    business_name: Optional[str] = None
    full_name: Optional[str] = None
    email: Optional[EmailStr] = None
    archived: Optional[bool] = None


class BriefIds(BaseModel):
    ids: List[str]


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


class DemoDirectoryCreate(BaseModel):
    business_name: str
    access_code: str
    slug: Optional[str] = None
    notes: Optional[str] = ""
    template: Optional[str] = None
    accent_color: Optional[str] = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    brief_id: Optional[str] = None


class DemoDirectoryUpdate(BaseModel):
    business_name: Optional[str] = None
    access_code: Optional[str] = None
    notes: Optional[str] = None
    brief_id: Optional[str] = None
    savings_override: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    accent_color: Optional[str] = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    phase_titles: Optional[List[str]] = Field(default=None, max_length=6)


class DemoDirectoryVerify(BaseModel):
    slug: str
    code: str


class VerooglCardCreate(BaseModel):
    phase: int   # 1-5
    card_id: Optional[str] = None  # e.g. "T2500cr"
    title: str
    hint: Optional[str] = ""
    icon_key: Optional[str] = "radio"
    position: Optional[int] = None


class VerooglCardUpdate(BaseModel):
    phase: Optional[int] = None
    card_id: Optional[str] = None
    title: Optional[str] = None
    hint: Optional[str] = None
    icon_key: Optional[str] = None
    position: Optional[int] = None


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


def send_email_safe_sync(to, subject: str, html: str, attachments: Optional[list] = None) -> Optional[str]:
    """Send an email via Resend. `to` may be a string (single) or a list (multi-recipient To:)."""
    recipients = [to] if isinstance(to, str) else list(to)
    recipients = [r for r in recipients if r]
    if not recipients:
        return None
    if not resend:
        logger.info(f"[EMAIL SKIPPED — no RESEND key] to={recipients} subj={subject}")
        return None
    try:
        params = {"from": SENDER_EMAIL, "to": recipients, "subject": subject, "html": html}
        if attachments:
            params["attachments"] = attachments
        result = resend.Emails.send(params)
        return result.get("id") if isinstance(result, dict) else None
    except Exception as e:
        logger.error(f"Resend failed to {recipients}: {e}")
        return None


async def send_email_safe(to, subject: str, html: str, attachments: Optional[list] = None) -> Optional[str]:
    return await asyncio.to_thread(send_email_safe_sync, to, subject, html, attachments)


async def send_admin_sms_alert(body: str, category: str = "general") -> None:
    """Fan out an SMS alert to every admin who has both a mobile_phone_number set
    AND sms_alerts_enabled=true in the users collection. Falls back to the legacy
    ADMIN_ALERT_PHONES env-var list only when NO opted-in admins exist yet.
    Silent no-op when SMS_ENABLED is false or no recipients resolve.
    Every attempt is audited by the SMS engine — this helper never raises."""
    # Preferred: per-user opt-ins from the users collection
    recipients: list[tuple[str, str, bool]] = []  # (user_id, phone, enabled)
    try:
        async for u in db.users.find(
            {"mobile_phone_number": {"$exists": True, "$ne": ""}, "sms_alerts_enabled": True},
            {"_id": 0, "id": 1, "mobile_phone_number": 1, "name": 1, "sms_alerts_enabled": 1},
        ):
            recipients.append((u["id"], u["mobile_phone_number"], True))
    except Exception as _e:  # noqa: BLE001
        logger.warning(f"[sms] failed to resolve user opt-ins: {_e}")

    # Legacy fallback for setups where nobody has opted in yet.
    if not recipients and ADMIN_ALERT_PHONES:
        recipients = [(None, p, True) for p in ADMIN_ALERT_PHONES]
    if not recipients:
        return
    try:
        await asyncio.gather(*[
            sms_engine.send(
                recipient_phone=phone,
                recipient_name=None,
                recipient_user_id=uid,
                recipient_kind="admin",
                message_body=body,
                category=category,
                sms_alerts_enabled=enabled,
            )
            for (uid, phone, enabled) in recipients
        ], return_exceptions=True)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[sms] admin fan-out failed: {e}")


# ============================================================
# EMAIL TEMPLATES
# ============================================================
def build_owner_email_html(r: dict) -> str:
    return f"""
    <table width="100%" cellpadding="0" cellspacing="0" style="font-family:-apple-system,sans-serif;background:#0B0F19;padding:24px;">
      <tr><td>
        <table width="640" cellpadding="0" cellspacing="0" align="center" style="background:#0F172A;border:1px solid #334155;">
          <tr><td style="padding:28px;border-bottom:1px solid #334155;">
            <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">THE EXCHANGE ALLIANCE // ENGINE BRIEF · NEW LEAD</div>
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
            <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">THE EXCHANGE ALLIANCE // BRIEF RECEIVED</div>
            <h1 style="color:#F8FAFC;margin:12px 0 0;font-size:28px;font-family:Georgia,serif;">Your Engine Brief is in.</h1>
          </td></tr>
          <tr><td style="padding:24px;color:#E2E8F0;font-size:15px;line-height:1.7;">
            <p>{first},</p>
            <p>We received your Engine Brief for <strong>{r['business_name']}</strong>. Based on your inputs, our engine matcher recommends the <strong style="color:#D4AF37;">{r['engine_recommendation']}</strong>.</p>
            <p><strong>Preliminary friction score:</strong> <span style="color:#D4AF37;font-family:'JetBrains Mono',monospace;font-weight:700;">{r['friction_score']}/100</span></p>
            <p>William O. Smith reviews every brief personally. If it's a fit, you'll receive an acceptance link with the consultation fee within one business day — then we begin your prototype.</p>
            <p style="margin-top:24px;color:#94A3B8;font-size:13px;">— The Exchange Alliance Team<br/>Learning Institute For Empowerment LLC</p>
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
            <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">THE EXCHANGE ALLIANCE // BRIEF ACCEPTED</div>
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
            <p style="margin-top:20px;color:#94A3B8;font-size:13px;">— William O. Smith<br/>The Exchange Alliance · Learning Institute For Empowerment LLC</p>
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
    return {"service": "The Exchange Alliance", "status": "engine online"}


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

    # CRM hook: find-or-create Contact and drop a brief_submitted event on their timeline.
    # Silent-fail so a CRM issue never blocks the public intake form.
    try:
        from crm import upsert_contact_from_brief
        await upsert_contact_from_brief(db, rec)
    except Exception as _e:
        logger.warning(f"[crm] Failed to sync friction-audit into CRM: {_e}")

    # Dual-partner visibility: send new-lead alert to both admin emails in a single To: header
    owner_id = await send_email_safe(
        ADMIN_ALERT_EMAILS or [OWNER_EMAIL],
        f"[The Exchange Alliance] Engine Brief — {rec['business_name']} ({score}/100)",
        build_owner_email_html(rec),
    )
    confirm_id = await send_email_safe(
        rec["email"],
        "Your Exchange Alliance Engine Brief — Received",
        build_confirmation_email_html(rec),
    )

    # Fan out an SMS alert to every configured admin phone (silent no-op if unset).
    await send_admin_sms_alert(
        template_new_lead_alert(
            business_name=rec["business_name"],
            friction_score=score,
            engine=engine,
            contact_name=rec["full_name"],
        ),
        category="new_lead",
    )

    return {
        "success": True,
        "id": rec["id"],
        "engine_recommendation": engine,
        "friction_score": score,
        "email_sent": bool(owner_id or confirm_id),
    }


MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


async def check_lockout(email: str) -> None:
    """Raise 423 if this email is currently locked out from too many failed logins."""
    doc = await db.login_attempts.find_one({"email": email})
    if not doc:
        return
    locked_until = doc.get("locked_until")
    if not locked_until:
        return
    if isinstance(locked_until, str):
        locked_until = datetime.fromisoformat(locked_until)
    if locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if now < locked_until:
        minutes_left = int((locked_until - now).total_seconds() / 60) + 1
        raise HTTPException(
            status_code=423,
            detail=f"Account locked due to too many failed attempts. Try again in {minutes_left} minutes.",
        )


async def record_failed_login(email: str) -> None:
    """Increment failed-login count and lock the account after MAX_LOGIN_ATTEMPTS."""
    doc = await db.login_attempts.find_one({"email": email})
    count = (doc.get("count", 0) if doc else 0) + 1
    update = {"email": email, "count": count, "last_attempt_at": datetime.now(timezone.utc).isoformat()}
    if count >= MAX_LOGIN_ATTEMPTS:
        update["locked_until"] = (datetime.now(timezone.utc) + timedelta(minutes=LOCKOUT_MINUTES)).isoformat()
    await db.login_attempts.update_one({"email": email}, {"$set": update}, upsert=True)


async def reset_login_attempts(email: str) -> None:
    await db.login_attempts.delete_one({"email": email})


# ============================================================
# AUTH ROUTES
# ============================================================
@api.post("/auth/login")
async def login(payload: LoginIn):
    raise HTTPException(status_code=410, detail="Passwords are retired. Sign in with your email and 6-digit PIN, or with Google.")
    email = payload.email.lower()
    user = await db.users.find_one({"email": email})  # no lockout on password sign-in — staff must never be locked out
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    assert_enabled(user)
    await reset_login_attempts(email)
    token = create_access_token(user["id"], user["email"])
    from roles import apply_staff_role  # noqa: PLC0415
    return {"kind": "staff", "token": token, "user": _user_public(await apply_staff_role(db, user))}


api.post("/lp/auth/login")(login)


@api.get("/lp/auth/me")
@api.get("/auth/me")
async def me(current=Depends(get_current_user)):
    # Never leak pin_hash — pass through _user_public which whitelists safe fields.
    return _user_public(current)


@api.post("/auth/forgot-password")
async def forgot_password(payload: ForgotPasswordIn, request: Request):
    raise HTTPException(status_code=410, detail="Passwords are retired. Use 'Get a code' on the sign-in page to set your PIN.")
    """Generate a reset token and email a reset link. Always returns success
    to avoid leaking whether an email is registered."""
    email = payload.email.lower()
    user = await db.users.find_one({"email": email})
    if user:
        # Invalidate any prior unused tokens for this user
        await db.password_reset_tokens.update_many(
            {"user_id": user["id"], "used_at": None},
            {"$set": {"used_at": datetime.now(timezone.utc).isoformat()}},
        )
        token = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(minutes=30)
        await db.password_reset_tokens.insert_one({
            "id": str(uuid.uuid4()),
            "token": token,
            "user_id": user["id"],
            "email": email,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "expires_at": expires,
            "used_at": None,
        })

        # Build reset URL from request Origin (falls back to theexchangealliance.org)
        origin = request.headers.get("Origin") or request.headers.get("Referer") or "https://theexchangealliance.org"
        if origin.endswith("/"):
            origin = origin[:-1]
        reset_url = f"{origin}/admin/reset-password?token={token}"

        html = f"""
        <div style="font-family:Georgia,serif;background:#0B0F19;color:#E2E8F0;padding:40px;max-width:560px;margin:0 auto">
          <h1 style="color:#D4AF37;font-size:22px;margin:0 0 24px">The Exchange Alliance · Password Reset</h1>
          <p style="line-height:1.6;font-size:15px">Hi {user.get('name', 'Admin')},</p>
          <p style="line-height:1.6;font-size:15px">We received a request to reset your Exchange Alliance Owner Console password. Click below to set a new password. This link expires in 30 minutes.</p>
          <p style="margin:32px 0"><a href="{reset_url}" style="background:#D4AF37;color:#0B0F19;padding:14px 28px;text-decoration:none;font-weight:bold;border-radius:2px;letter-spacing:0.05em">RESET PASSWORD</a></p>
          <p style="line-height:1.5;font-size:12px;color:#94A3B8">If the button doesn't work, paste this URL:<br><a href="{reset_url}" style="color:#D4AF37;word-break:break-all">{reset_url}</a></p>
          <p style="line-height:1.5;font-size:12px;color:#94A3B8;margin-top:32px">If you did not request this reset, ignore this email. Your password will remain unchanged.</p>
          <div style="border-top:1px solid #1E293B;margin-top:32px;padding-top:16px;font-size:11px;color:#64748B">The Exchange Alliance · A LIFE LLC Initiative</div>
        </div>
        """
        await send_email_safe(email, "The Exchange Alliance Owner Console · Password reset link", html)
        logger.info(f"Password reset requested for {email}")

    return {"success": True, "message": "If that email is registered, a reset link has been sent."}


@api.post("/auth/reset-password")
async def reset_password(payload: ResetPasswordIn):
    raise HTTPException(status_code=410, detail="Passwords are retired. Use 'Get a code' on the sign-in page to set your PIN.")
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    doc = await db.password_reset_tokens.find_one({"token": payload.token})
    if not doc:
        raise HTTPException(status_code=400, detail="Invalid or expired reset link")
    if doc.get("used_at"):
        raise HTTPException(status_code=400, detail="This reset link has already been used")
    expires_at = doc.get("expires_at")
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        raise HTTPException(status_code=400, detail="This reset link has expired. Request a new one.")

    await db.users.update_one(
        {"id": doc["user_id"]},
        {"$set": {"password_hash": hash_password(payload.new_password), "password_updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    await db.password_reset_tokens.update_one(
        {"token": payload.token},
        {"$set": {"used_at": datetime.now(timezone.utc).isoformat()}},
    )
    await reset_login_attempts(doc["email"])
    logger.info(f"Password reset completed for user {doc['user_id']}")
    return {"success": True, "message": "Password updated. You can now log in."}


@api.post("/auth/change-password")
async def change_password(payload: ChangePasswordIn, current=Depends(get_current_user)):
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    rec = await db.users.find_one({"id": current["id"]}, {"_id": 0, "password_hash": 1, "must_change_password": 1})
    # A signed-in user who is required to pick a new password (e.g. arrived via Google) needn't know the temp one.
    if not rec.get("must_change_password") and not verify_password(payload.current_password, rec.get("password_hash", "")):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=400, detail="New password must be different from the current one")
    ts = datetime.now(timezone.utc).replace(microsecond=0)
    await db.users.update_one({"id": current["id"]}, {"$set": {
        "password_hash": hash_password(payload.new_password), "password_updated_at": ts.isoformat(),
        "must_change_password": False}})
    await db.sys_console_audit.insert_one({
        "id": str(uuid.uuid4()), "at": ts.isoformat(), "actor": {"id": current["id"], "name": current.get("name"), "email": current["email"]},
        "target_kind": "staff", "target_id": current["id"], "target_label": current["email"], "action": "password_changed_by_self",
        "changes": {"password": {"from": "***", "to": "***"}, "other_sessions": {"from": "active", "to": "signed out"}}})
    fresh = await db.users.find_one({"id": current["id"]}, {"_id": 0, "password_hash": 0})
    return {"token": create_access_token(current["id"], current["email"]), "user": _user_public(fresh)}


@api.post("/auth/pin/set")
async def set_pin(payload: PinSetIn, current=Depends(get_current_user)):
    from sch_engine.comm import is_pmc  # noqa: PLC0415
    from resident_engine.common import encrypt as _enc  # noqa: PLC0415
    if not is_pmc(current):
        raise HTTPException(status_code=403, detail="Your PIN is assigned by a Super Admin. Ask them if you need a new one.")
    if not (payload.pin.isdigit() and len(payload.pin) == 6):
        raise HTTPException(status_code=400, detail="PIN must be exactly 6 digits")
    await db.users.update_one(
        {"id": current["id"]},
        {"$set": {"pin_hash": hash_password(payload.pin), "pin_enc": _enc(payload.pin), "pin_assigned": True, "pin_updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"success": True, "has_pin": True}


@api.delete("/auth/pin")
async def remove_pin(current=Depends(get_current_user)):
    from sch_engine.comm import is_pmc  # noqa: PLC0415
    if not is_pmc(current):
        raise HTTPException(status_code=403, detail="Only a Super Admin can change your PIN")
    await db.users.update_one(
        {"id": current["id"]},
        {"$unset": {"pin_hash": "", "pin_updated_at": ""}},
    )
    return {"success": True, "has_pin": False}


@api.get("/auth/pin/status")
async def pin_status(current=Depends(get_current_user)):
    """Your own PIN, read-only (owner, Nov 2026): shown when a Super Admin/PMC assigned it; PMCs may also change theirs."""
    from sch_engine.comm import is_pmc  # noqa: PLC0415
    from resident_engine.common import decrypt as _dec  # noqa: PLC0415
    user = await db.users.find_one({"id": current["id"]}, {"_id": 0, "pin_hash": 1, "pin_enc": 1}) or {}
    return {"has_pin": bool(user.get("pin_hash")), "pin": _dec(user["pin_enc"]) if user.get("pin_enc") else None, "can_change": is_pmc(current)}


@api.post("/auth/pin/login")
async def pin_login(payload: PinLoginIn):
    raise HTTPException(status_code=410, detail="Use the sign-in page: email + 6-digit PIN, or Google.")
    email = payload.email.lower()
    await check_lockout(email)
    if not (payload.pin.isdigit() and len(payload.pin) == 6):
        # Also count malformed PINs as failed attempts (prevents probing)
        await record_failed_login(email)
        raise HTTPException(status_code=401, detail="Invalid PIN or email")
    user = await db.users.find_one({"email": email})
    if not user or not user.get("pin_hash") or not verify_password(payload.pin, user["pin_hash"]):
        await record_failed_login(email)
        raise HTTPException(status_code=401, detail="Invalid PIN or email")
    assert_enabled(user)
    await reset_login_attempts(email)
    token = create_access_token(user["id"], user["email"])
    from roles import apply_staff_role  # noqa: PLC0415
    return {"token": token, "user": _user_public(await apply_staff_role(db, user))}


# REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH
@api.post("/auth/google/exchange")
async def google_exchange(x_session_id: Optional[str] = Header(None, alias="X-Session-ID")):
    """Exchange an Emergent Google OAuth session_id for a NEX JWT.
    STRICT allowlist: only emails already in db.users (seeded admins or created via
    Staff Management) can complete Google login. All other emails receive 403.
    """
    if not x_session_id:
        raise HTTPException(status_code=400, detail="Missing session_id")

    try:
        async with httpx.AsyncClient(timeout=15.0) as c:
            r = await c.get(EMERGENT_AUTH_SESSION_URL, headers={"X-Session-ID": x_session_id})
    except Exception as e:
        logger.error(f"Emergent Auth call failed: {e}")
        raise HTTPException(status_code=502, detail="Auth provider unreachable. Try again.")

    if r.status_code != 200:
        logger.warning(f"Emergent session-data rejected: {r.status_code} {r.text[:120]}")
        raise HTTPException(status_code=401, detail="Invalid or expired Google session")

    data = r.json() or {}
    email = (data.get("email") or "").lower().strip()
    if not email:
        raise HTTPException(status_code=401, detail="Google session missing email")

    # STRICT allowlist: only emails already in the system (staff first, then partner, then resident)
    user = await db.users.find_one({"email": email, "role": {"$ne": "partner_user"}})
    if not user:
        others = [a for a in await pin_auth_router.accounts(email) if a[0] != "staff"]
        if others:
            return await pin_auth_router.session_for(*others[0])
        logger.info(f"Google login denied — not in allowlist: {email}")
        raise HTTPException(
            status_code=403,
            detail=(
                f"{email} is not an authorized admin. "
                "Ask the owner to add you via Staff Management, then try again."
            ),
        )

    assert_enabled(user)
    # Optionally sync Google profile fields (name/picture) if we don't have them yet
    updates = {}
    if data.get("name") and not user.get("name"):
        updates["name"] = data["name"]
    if data.get("picture") and user.get("picture") != data.get("picture"):
        updates["picture"] = data["picture"]
    if updates:
        await db.users.update_one({"id": user["id"]}, {"$set": updates})
        user = {**user, **updates}

    await reset_login_attempts(email)
    token = create_access_token(user["id"], user["email"])
    from roles import apply_staff_role  # noqa: PLC0415
    return {"token": token, "user": _user_public(await apply_staff_role(db, user))}


# ============================================================
# ADMIN ROUTES
# ============================================================
@api.get("/admin/briefs")
async def list_briefs(
    status: Optional[str] = None,
    include_archived: bool = False,
    _=Depends(get_current_user),
):
    q = {}
    if status:
        q["status"] = status
    if not include_archived:
        q["archived"] = {"$ne": True}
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


@api.delete("/admin/briefs/{brief_id}")
async def delete_brief(brief_id: str, _=Depends(get_current_user)):
    r = await db.friction_audits.delete_one({"id": brief_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Brief not found")
    return {"success": True}


@api.post("/admin/briefs/{brief_id}/archive")
async def archive_brief(brief_id: str, _=Depends(get_current_user)):
    r = await db.friction_audits.update_one({"id": brief_id}, {"$set": {"archived": True}})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Brief not found")
    return {"success": True, "archived": True}


@api.post("/admin/briefs/{brief_id}/unarchive")
async def unarchive_brief(brief_id: str, _=Depends(get_current_user)):
    r = await db.friction_audits.update_one({"id": brief_id}, {"$set": {"archived": False}})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Brief not found")
    return {"success": True, "archived": False}


@api.post("/admin/briefs/bulk-delete")
async def bulk_delete_briefs(payload: BriefIds, _=Depends(get_current_user)):
    if not payload.ids:
        raise HTTPException(status_code=400, detail="No IDs provided")
    r = await db.friction_audits.delete_many({"id": {"$in": payload.ids}})
    return {"success": True, "deleted": r.deleted_count}


@api.post("/admin/briefs/bulk-archive")
async def bulk_archive_briefs(payload: BriefIds, _=Depends(get_current_user)):
    if not payload.ids:
        raise HTTPException(status_code=400, detail="No IDs provided")
    r = await db.friction_audits.update_many(
        {"id": {"$in": payload.ids}},
        {"$set": {"archived": True}},
    )
    return {"success": True, "archived": r.modified_count}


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
                            "name": f"The Exchange Alliance Consultation — {brief['business_name']}",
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
        f"The Exchange Alliance — Your Engine Brief is Accepted · {brief['business_name']}",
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
# STAFF / USER MANAGEMENT (admin-only CRUD)
# ============================================================
def _phi_lead(u: dict) -> bool:
    from resident_engine.access import phi_lead  # noqa: PLC0415
    return phi_lead(u)


def _user_public(u: dict) -> dict:
    return {
        "id": u.get("id"),
        "email": u.get("email"),
        "name": u.get("name"),
        "role": u.get("role", "staff"),
        "is_partner": u.get("role") in ("partner", "super_admin"),
        "is_super_admin": u.get("role") == "super_admin",
        "is_pmc": __import__("sch_engine.comm", fromlist=["is_pmc"]).is_pmc(u),
        "phi_lead": _phi_lead(u),
        "can_ssn_dob": u.get("role") == "super_admin" or "view_ssn_dob" in (u.get("staff_permissions") or []),
        "has_pin": bool(u.get("pin_hash")),
        "must_change_password": bool(u.get("must_change_password")),
        "mobile_phone_number": u.get("mobile_phone_number", ""),
        "sms_alerts_enabled": bool(u.get("sms_alerts_enabled", False)),
        "staff_permissions": u.get("staff_permissions") or [],
        "role_id": u.get("role_id"),
        "role_title": u.get("role_title"),
        "preview_by": u.get("preview_by"),
        "login_as_by": u.get("login_as_by"),
        "login_as_name": u.get("login_as_name"),
        "visible_cards": u.get("visible_cards"),
        "card_access": u.get("card_access"),
        "partner_id": u.get("partner_id"),
        "partner_permissions": u.get("partner_permissions"),
        "allowed_resident_ids": u.get("allowed_resident_ids"),
        "title": u.get("title"),
        "status": u.get("status") or "active",
        "created_at": u.get("created_at"),
    }


class UserProfileIn(BaseModel):
    """Editable profile fields on the Staff Management modal.
    Phone must be E.164 (e.g. +15125551234) or empty to clear.
    Email changes are partner-only and check for collision with existing users."""
    name: Optional[str] = None
    email: Optional[str] = None
    mobile_phone_number: Optional[str] = None
    sms_alerts_enabled: Optional[bool] = None


@api.get("/admin/users")
async def list_users(current=Depends(get_current_user)):
    docs = await db.users.find({"role": {"$ne": "partner_user"}}, {"_id": 0, "password_hash": 0}).sort("created_at", 1).to_list(length=200)
    return {"users": [_user_public(d) for d in docs]}


@api.post("/admin/users")
async def create_user(payload: UserCreateIn, current=Depends(require_super_admin)):
    email = payload.email.lower().strip()
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=409, detail=f"A user with email {email} already exists.")
    doc = {
        "id": str(uuid.uuid4()),
        "email": email,
        "password_hash": hash_password(payload.password),
        "name": payload.name.strip(),
        # New admins default to 'staff' (view-only, cannot approve expenses or record distributions).
        # Elevate to 'partner' only via direct DB update — never through this API to keep the
        # dual-approval security guarantee intact.
        "role": "staff",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.users.insert_one(doc)
    return {"success": True, "user": _user_public(doc)}


@api.post("/admin/users/{user_id}/reset-password")
async def admin_reset_user_password(user_id: str, payload: ResetUserPasswordIn, current=Depends(require_super_admin)):
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    res = await db.users.update_one(
        {"id": user_id},
        {"$set": {"password_hash": hash_password(payload.new_password), "password_updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found.")
    # Reset lockout state (fresh start after password reset)
    target = await db.users.find_one({"id": user_id})
    if target:
        await db.login_attempts.delete_one({"email": target["email"]})
    return {"success": True}


@api.patch("/admin/users/{user_id}/profile")
async def admin_update_user_profile(user_id: str, payload: UserProfileIn, current=Depends(require_super_admin)):
    """Update editable profile fields — name, mobile_phone_number, sms_alerts_enabled.
    Phone (if provided) is normalized to strict E.164; empty string clears it and
    also auto-disables sms_alerts_enabled so the SMS engine never tries to text a blank."""
    target = await db.users.find_one({"id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")
    updates: dict = {}
    if payload.name is not None:
        n = payload.name.strip()
        if n:
            updates["name"] = n
    if payload.email is not None:
        # Email edit — partner-only guard + collision check.
        new_email = payload.email.strip().lower()
        if not new_email or "@" not in new_email:
            raise HTTPException(status_code=400, detail="A valid email is required.")
        if new_email != target["email"]:
            collision = await db.users.find_one({"email": new_email, "id": {"$ne": user_id}})
            if collision:
                raise HTTPException(status_code=400, detail=f"{new_email} is already in use.")
            updates["email"] = new_email
    if payload.mobile_phone_number is not None:
        raw = payload.mobile_phone_number.strip()
        if raw:
            from sms_engine import normalize_e164, is_valid_e164
            e164 = normalize_e164(raw)
            if not e164 or not is_valid_e164(e164):
                raise HTTPException(status_code=400, detail="Phone must be a valid number (e.g. +15125551234).")
            updates["mobile_phone_number"] = e164
        else:
            updates["mobile_phone_number"] = ""
            updates["sms_alerts_enabled"] = False  # auto-disable when phone cleared
    if payload.sms_alerts_enabled is not None:
        # Cannot enable alerts without a phone on file
        proposed_phone = updates.get("mobile_phone_number", target.get("mobile_phone_number", ""))
        if payload.sms_alerts_enabled and not proposed_phone:
            raise HTTPException(status_code=400, detail="Add a mobile number before enabling SMS alerts.")
        updates["sms_alerts_enabled"] = bool(payload.sms_alerts_enabled)
    if not updates:
        raise HTTPException(status_code=400, detail="Nothing to update.")
    updates["profile_updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.users.update_one({"id": user_id}, {"$set": updates})
    fresh = await db.users.find_one({"id": user_id})
    return {"success": True, "user": _user_public(fresh)}


@api.delete("/admin/users/{user_id}")
async def delete_user(user_id: str, current=Depends(require_super_admin)):
    if current["id"] == user_id:
        raise HTTPException(status_code=400, detail="You can't remove your own account.")
    target = await db.users.find_one({"id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")
    # Protect the primary owner (the ADMIN_EMAIL env slot) from deletion.
    if target.get("email", "").lower() == ADMIN_EMAIL.lower():
        raise HTTPException(status_code=403, detail="The primary owner account is protected and can't be removed.")
    # Safety net: never allow deleting the last remaining admin.
    total = await db.users.count_documents({})
    if total <= 1:
        raise HTTPException(status_code=400, detail="Can't remove the only remaining admin.")
    await db.users.delete_one({"id": user_id})
    return {"success": True}


# ============================================================
# BILLING LEDGER (credits, topups, usage, partner dashboard)
# ============================================================
# Pricing model — buffer-preserving:
#   $500 top-up = 3,000 raw credits from Emergent → base rate $0.1667/credit
#   Top-ups store display = raw = 3,000 credits.
#   Usage stores display = raw × 1.25 (marked-up) so 25% of every burn
#   is buffered as owner margin, and cost_usd = display × $0.1667.
#   Net effect: every raw credit consumed burns $0.2083 to the partner,
#   preserving a 25% raw-credit buffer against the pool paid for.
# The word "markup" is intentionally never rendered — labels show clean
# per-credit rates only ($0.1667).
BILLING_MARKUP = 1.25                          # applied to usage rows on write
BILLING_UNIT_COST = 500.0 / 3000.0             # $0.16666… per displayed credit
# Legacy aliases retained so existing payload keys keep working.
BILLING_USAGE_MARKUP = BILLING_MARKUP
BILLING_RAW_CREDIT_RATE_USD = BILLING_UNIT_COST
BILLING_COST_PER_RAW_CREDIT = BILLING_MARKUP * BILLING_UNIT_COST  # $0.2083…
BILLING_COST_PER_CREDIT = BILLING_UNIT_COST


class BillingTopupIn(BaseModel):
    credits: float
    cost_usd: Optional[float] = None
    note: Optional[str] = None
    occurred_at: Optional[str] = None  # ISO date; defaults to now


class BillingUsageIn(BaseModel):
    actual_credits: float  # raw credits consumed from Emergent pool
    note: Optional[str] = None
    source_ref: Optional[str] = None
    occurred_at: Optional[str] = None
    project_id: Optional[str] = None  # roi_projects.id — links a usage row to
                                      # a client project so it feeds the ROI
                                      # cost board. Leave blank for internal/
                                      # shared usage (e.g. platform ops).


def _billing_row_out(doc: dict) -> dict:
    return {
        "id": doc.get("id"),
        "type": doc.get("type"),
        "actual_credits": doc.get("actual_credits"),
        "display_credits": doc.get("display_credits"),
        "cost_usd": doc.get("cost_usd"),
        "note": doc.get("note") or "",
        "source_ref": doc.get("source_ref") or "",
        "occurred_at": doc.get("occurred_at"),
        "created_at": doc.get("created_at"),
        "created_by": doc.get("created_by"),
        "project_id": doc.get("project_id"),
        "project_name": doc.get("project_name") or "",
    }


@api.post("/admin/billing/topup")
async def billing_topup(payload: BillingTopupIn, current=Depends(get_current_user)):
    if payload.credits <= 0:
        raise HTTPException(status_code=400, detail="Credits must be greater than zero.")
    now_iso = datetime.now(timezone.utc).isoformat()
    # Top-ups: no markup on display (partner sees the exact credits they paid for)
    raw = float(payload.credits)
    cost_usd = float(payload.cost_usd) if payload.cost_usd is not None else raw * BILLING_UNIT_COST
    doc = {
        "id": str(uuid.uuid4()),
        "type": "topup",
        "actual_credits": raw,
        "display_credits": raw,                 # display = raw for top-ups
        "cost_usd": cost_usd,
        "note": payload.note or "",
        "source_ref": "",
        "occurred_at": payload.occurred_at or now_iso,
        "created_at": now_iso,
        "created_by": current["email"],
    }
    await db.billing_ledger.insert_one(doc)
    return {"success": True, "entry": _billing_row_out(doc)}


@api.post("/admin/billing/usage")
async def billing_usage(payload: BillingUsageIn, current=Depends(get_current_user)):
    if payload.actual_credits <= 0:
        raise HTTPException(status_code=400, detail="Actual credits must be greater than zero.")
    now_dt  = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    raw = float(payload.actual_credits)
    # Usage: display = raw × 1.25 (marked-up), cost = display × $0.1667
    display = raw * BILLING_MARKUP

    # If the operator tagged a project, resolve its name so the ledger row
    # is self-describing and we can mirror the burn into `roi_burn_entries`
    # (the collection the /admin/roi cost board already aggregates from).
    project_id   = (payload.project_id or "").strip() or None
    project_name = None
    if project_id:
        proj = await db.roi_projects.find_one({"id": project_id})
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        project_name = proj.get("name") or ""

    entry_id = str(uuid.uuid4())
    doc = {
        "id": entry_id,
        "type": "usage",
        "actual_credits": raw,
        "display_credits": display,
        "cost_usd": display * BILLING_UNIT_COST,
        "note": payload.note or "",
        "source_ref": payload.source_ref or "",
        "occurred_at": payload.occurred_at or now_iso,
        "created_at": now_iso,
        "created_by": current["email"],
        "project_id": project_id,
        "project_name": project_name,
    }
    await db.billing_ledger.insert_one(doc)

    # Mirror to roi_burn_entries so the Super-Admin cost board picks it up
    # without a second manual entry. `billing_entry_id` is the join key so
    # a later delete/edit on the ledger can cascade cleanly.
    if project_id:
        try:
            occurred_dt = datetime.fromisoformat(doc["occurred_at"].replace("Z", "+00:00"))
        except Exception:
            occurred_dt = now_dt
        await db.roi_burn_entries.insert_one({
            "id":                str(uuid.uuid4()),
            "project_id":        project_id,
            "date":              occurred_dt.strftime("%Y-%m-%d"),
            "raw_credits":       raw,
            "source":            "billing",
            "notes":             payload.note or "",
            "billing_entry_id":  entry_id,
            "created_at":        now_iso,
        })

    return {"success": True, "entry": _billing_row_out(doc)}


# ── Projects dropdown for the Log Usage form ───────────────────────────
# Thin re-exposure of the roi_projects collection scoped for any partner
# so they can tag credit usage against a project without needing the
# super-admin ROI dashboard.
@api.get("/admin/billing/projects")
async def billing_list_projects(current=Depends(get_current_user)):
    rows = await db.roi_projects.find(
        {"archived": {"$ne": True}}, {"_id": 0}
    ).sort("created_at", -1).to_list(500)
    counts = {c["_id"]: c["n"] async for c in db.billing_ledger.aggregate([
        {"$match": {"type": "usage", "project_id": {"$in": [r["id"] for r in rows]}}},
        {"$group": {"_id": "$project_id", "n": {"$sum": 1}}},
    ])}
    return {"projects": [
        {"id": r["id"], "name": r.get("name") or "", "job_id": r.get("job_id") or "", "usage_count": counts.get(r["id"], 0)}
        for r in rows
    ]}


@api.delete("/admin/billing/projects/{pid}")
async def billing_delete_project(pid: str, usage: Optional[str] = None, target_id: Optional[str] = None,
                                 current=Depends(get_current_user)):
    """Remove a project added by accident or as a duplicate. Logged usage is either
    moved into `target_id` (usage=move) or deleted with it (usage=delete)."""
    proj = await db.roi_projects.find_one({"id": pid}, {"_id": 0})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    n = await db.billing_ledger.count_documents({"project_id": pid})
    moved = deleted = 0
    if n:
        if usage == "move":
            target = await db.roi_projects.find_one({"id": target_id, "archived": {"$ne": True}}, {"_id": 0}) if target_id and target_id != pid else None
            if not target:
                raise HTTPException(status_code=400, detail="Choose another project to move the usage into")
            moved = (await db.billing_ledger.update_many(
                {"project_id": pid}, {"$set": {"project_id": target["id"], "project_name": target.get("name") or ""}})).modified_count
            await db.roi_burn_entries.update_many({"project_id": pid}, {"$set": {"project_id": target["id"]}})
        elif usage == "delete":
            deleted = (await db.billing_ledger.delete_many({"project_id": pid})).deleted_count
            await db.roi_burn_entries.delete_many({"project_id": pid})
        else:
            raise HTTPException(status_code=409, detail=f"Project has {n} logged usage entries — move or delete them")
    else:
        await db.roi_burn_entries.delete_many({"project_id": pid})
    await db.roi_projects.delete_one({"id": pid})
    return {"success": True, "moved": moved, "deleted": deleted}


class BillingProjectIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    monthly_fee: Optional[float] = Field(0.0, ge=0)


@api.post("/admin/billing/projects")
async def billing_create_project(payload: BillingProjectIn, current=Depends(get_current_user)):
    """Inline project create so an operator can add a new engagement
    while logging usage (no context switch to the ROI dashboard)."""
    name = payload.name.strip()
    # Auto-generate a job_id from the name so the operator only has to
    # type "Acme Bakery" — never a machine key. Uniqueness enforced with
    # a short suffix.
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32] or "proj"
    job_id = f"{slug}-{uuid.uuid4().hex[:6]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    doc = {
        "id":                    str(uuid.uuid4()),
        "job_id":                job_id,
        "name":                  name,
        "monthly_fee":           float(payload.monthly_fee or 0.0),
        "threshold_24h":         0.0,
        "credit_price_override": None,
        "archived":              False,
        "created_at":            now_iso,
        "updated_at":            now_iso,
    }
    await db.roi_projects.insert_one(dict(doc))
    return {"project": {"id": doc["id"], "name": doc["name"], "job_id": doc["job_id"]}}


@api.get("/admin/billing/summary")
async def billing_summary(
    project_id: Optional[str] = None,
    current=Depends(get_current_user),
):
    """Ledger totals. When `project_id` is supplied, USAGE totals are scoped
    to that project only.  Top-ups + purchased pool remain platform-wide
    (credits are a shared pool — no such thing as a per-project top-up)."""
    async def _sum(match: dict) -> dict:
        pipeline = [{"$match": match}, {"$group": {
            "_id": None,
            "actual_credits":  {"$sum": "$actual_credits"},
            "display_credits": {"$sum": "$display_credits"},
            "cost_usd":        {"$sum": "$cost_usd"},
        }}]
        async for row in db.billing_ledger.aggregate(pipeline):
            return {
                "actual_credits":  row.get("actual_credits",  0) or 0,
                "display_credits": row.get("display_credits", 0) or 0,
                "cost_usd":        row.get("cost_usd",        0) or 0,
            }
        return {"actual_credits": 0, "display_credits": 0, "cost_usd": 0}

    topup_totals = await _sum({"type": "topup"})                                  # pool-wide
    usage_match  = {"type": "usage", **({"project_id": project_id} if project_id else {})}
    usage_totals = await _sum(usage_match)                                        # optionally project-scoped

    total_purchased    = topup_totals["actual_credits"]
    total_used_raw     = usage_totals["actual_credits"]
    total_used_display = total_used_raw * BILLING_MARKUP
    total_burn         = total_used_display * BILLING_UNIT_COST
    total_paid         = topup_totals["actual_credits"] * BILLING_UNIT_COST

    # For project-scoped views, "balance" still reflects the shared pool so
    # operators know real remaining capacity — not a per-project figure.
    if project_id:
        pool_usage = await _sum({"type": "usage"})
        current_balance = total_purchased - (pool_usage["actual_credits"] * BILLING_MARKUP)
    else:
        current_balance = total_purchased - total_used_display

    return {
        "total_purchased_credits": total_purchased,
        "total_used_credits":      total_used_display,
        "current_balance_credits": current_balance,
        "total_burn_usd":          total_burn,
        "total_paid_usd":          total_paid,
        "actual_credits_used":     total_used_raw,
        "cost_per_credit_usd":     BILLING_UNIT_COST,
        "project_id":              project_id,
    }


@api.get("/admin/billing/entries")
async def billing_entries(
    limit: int = 100,
    project_id: Optional[str] = None,
    current=Depends(get_current_user),
):
    limit = max(1, min(limit, 500))  # clamp between 1 and 500
    # When scoping to a project we return only USAGE rows for that project.
    # Top-ups are pool-wide (no project_id) and would visually pollute a
    # per-project ledger view.
    q = {"project_id": project_id, "type": "usage"} if project_id else {}
    docs = await db.billing_ledger.find(q, {"_id": 0}).sort("occurred_at", -1).to_list(length=limit)

    # Resolve project names once (single roundtrip) so we can attach a
    # human-readable label to every row that carries a project_id.
    proj_ids = {d.get("project_id") for d in docs if d.get("project_id")}
    proj_map: dict[str, str] = {}
    if proj_ids:
        async for p in db.roi_projects.find({"id": {"$in": list(proj_ids)}}, {"_id": 0, "id": 1, "name": 1}):
            proj_map[p["id"]] = p.get("name") or ""

    # Recompute display_credits + cost_usd on read so old rows always match
    # the current formula (topup: display=raw, usage: display=raw×1.25).
    normalized = []
    for d in docs:
        raw = float(d.get("actual_credits") or 0)
        d = {**d}
        if d.get("type") == "usage":
            d["display_credits"] = raw * BILLING_MARKUP
            d["cost_usd"] = d["display_credits"] * BILLING_UNIT_COST
        elif d.get("type") == "topup":
            d["display_credits"] = raw
            if not d.get("cost_usd"):
                d["cost_usd"] = raw * BILLING_UNIT_COST
        if d.get("project_id") and not d.get("project_name"):
            d["project_name"] = proj_map.get(d["project_id"], "")
        normalized.append(d)
    return {"entries": [_billing_row_out(d) for d in normalized]}


@api.post("/admin/billing/recalculate")
async def billing_recalculate(current=Depends(get_current_user)):
    """One-time retroactive sweep: rewrite every ledger row's display_credits
    and cost_usd to match the current formula. Idempotent — safe to re-run."""
    updated_usage = 0
    updated_topup = 0
    async for d in db.billing_ledger.find({}):
        raw = float(d.get("actual_credits") or 0)
        if d.get("type") == "usage":
            display = raw * BILLING_MARKUP
            patch = {
                "display_credits": round(display, 6),
                "cost_usd": round(display * BILLING_UNIT_COST, 6),
            }
            await db.billing_ledger.update_one({"id": d["id"]}, {"$set": patch})
            updated_usage += 1
        elif d.get("type") == "topup":
            patch = {
                "display_credits": round(raw, 6),
                "cost_usd": round(raw * BILLING_UNIT_COST, 6),
            }
            await db.billing_ledger.update_one({"id": d["id"]}, {"$set": patch})
            updated_topup += 1
    return {
        "success": True,
        "updated_usage_rows": updated_usage,
        "updated_topup_rows": updated_topup,
        "unit_cost_usd": BILLING_UNIT_COST,
        "markup_multiplier_hidden": BILLING_MARKUP,
    }


@api.delete("/admin/billing/entries/{entry_id}")
async def billing_delete_entry(entry_id: str, current=Depends(get_current_user)):
    res = await db.billing_ledger.delete_one({"id": entry_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Entry not found")
    # Cascade — nuke any roi_burn_entries mirror row created when this
    # ledger entry was logged. Safe to call even if none exists.
    await db.roi_burn_entries.delete_many({"billing_entry_id": entry_id})
    return {"success": True}


class BillingEntryUpdate(BaseModel):
    note: Optional[str] = None
    amount_usd: Optional[float] = None
    actual_credits: Optional[float] = None
    occurred_at: Optional[str] = None
    task_description: Optional[str] = None


@api.patch("/admin/billing/entries/{entry_id}")
async def billing_update_entry(entry_id: str, payload: BillingEntryUpdate, current=Depends(get_current_user)):
    """Partner-only edit of any billing ledger row (note, amount, credits, date, task)."""
    if not (current.get("role") == "partner"):
        raise HTTPException(status_code=403, detail="Only partners can edit billing ledger entries")
    updates = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
    if not updates:
        return {"success": True}
    # If amount or credits change, re-derive the display_credits so the ledger stays consistent.
    if "amount_usd" in updates or "actual_credits" in updates:
        row = await db.billing_ledger.find_one({"id": entry_id})
        actual = float(updates.get("actual_credits", row.get("actual_credits", 0) or 0))
        updates["display_credits"] = round(actual * BILLING_MARKUP, 4)
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    updates["updated_by"] = current["email"]
    r = await db.billing_ledger.update_one({"id": entry_id}, {"$set": updates})
    if not r.matched_count:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"success": True}


@api.get("/admin/billing/daily")
async def billing_daily(
    days: int = 30,
    project_id: Optional[str] = None,
    current=Depends(get_current_user),
):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    match = {"type": "usage", "occurred_at": {"$gte": since}}
    if project_id:
        match["project_id"] = project_id
    pipeline = [
        {"$match": match},
        {"$addFields": {"date": {"$substr": ["$occurred_at", 0, 10]}}},
        {"$group": {
            "_id": "$date",
            "actual_credits": {"$sum": "$actual_credits"},
            "entries": {"$sum": 1},
        }},
        {"$sort": {"_id": 1}},
    ]
    rows = []
    async for r in db.billing_ledger.aggregate(pipeline):
        raw = r.get("actual_credits", 0)
        display = raw * BILLING_MARKUP                       # marked-up credits
        rows.append({
            "date": r["_id"],
            "credits": round(display, 4),
            # Recompute daily $ on read at the current formula so old rows
            # settle correctly without a migration.
            "cost_usd": round(display * BILLING_UNIT_COST, 4),
            "entries": r.get("entries", 0),
        })
    return {"days": days, "series": rows}


# ============================================================
# SMS CONSOLE (dispatch log + status summary + test-send)
# ============================================================
class SmsTestSendIn(BaseModel):
    phone: str
    message: Optional[str] = None
    recipient_name: Optional[str] = None
    recipient_kind: Optional[str] = None  # "contact" | "staff" | "admin"


@api.get("/admin/sms/config")
async def sms_config(_=Depends(get_current_user)):
    """Return SMS engine status so the console can display a live badge."""
    return {
        "enabled": sms_engine.enabled,
        "provider": sms_engine.provider,
        "has_credentials": sms_engine.has_credentials(),
        "sender_label": sms_engine.sender_label if sms_engine.sender_label_enabled else None,
        "admin_phones": ADMIN_ALERT_PHONES,
        "queue_delay_seconds": sms_engine.queue_delay_seconds,
    }


@api.get("/admin/sms/summary")
async def sms_summary(days: int = 7, _=Depends(get_current_user)):
    """Counts by status over the last N days (default 7)."""
    days = max(1, min(days, 90))
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    pipeline = [
        {"$match": {"at": {"$gte": since}}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    counts = {}
    total = 0
    async for row in db.sms_message_logs.aggregate(pipeline):
        counts[row["_id"]] = row["count"]
        total += row["count"]
    return {
        "days": days,
        "since": since,
        "total": total,
        "counts": counts,
        "sent": counts.get("sent", 0),
        "errors": counts.get("gateway_error", 0) + counts.get("failure", 0),
        "skipped": sum(v for k, v in counts.items() if k.startswith("skipped_") or k in ("invalid_phone", "no_gateway")),
    }


@api.get("/admin/sms/logs")
async def sms_logs(
    limit: int = 100,
    status: Optional[str] = None,       # comma-separated allow-list
    hide_disabled: bool = True,         # exclude skipped_disabled from dormant era
    category: Optional[str] = None,
    search: Optional[str] = None,       # matches phone or preview substring
    _=Depends(get_current_user),
):
    limit = max(1, min(limit, 500))
    q: dict = {}
    if status:
        wanted = [s.strip() for s in status.split(",") if s.strip()]
        if wanted:
            q["status"] = {"$in": wanted}
    elif hide_disabled:
        q["status"] = {"$ne": "skipped_disabled"}
    if category:
        q["category"] = category
    if search:
        rx = re.escape(search.strip())
        q["$or"] = [
            {"recipient_phone": {"$regex": rx, "$options": "i"}},
            {"message_preview": {"$regex": rx, "$options": "i"}},
            {"recipient_name": {"$regex": rx, "$options": "i"}},
        ]
    docs = await db.sms_message_logs.find(q, {"_id": 0}).sort("at", -1).to_list(length=limit)
    return {"count": len(docs), "items": docs}


@api.post("/admin/sms/test")
async def sms_test_send(payload: SmsTestSendIn, current=Depends(get_current_user)):
    """Direct Messaging: fire an SMS to a chosen contact/staff or a raw
    phone number. Uses the SMS engine directly so all normal gating
    (enabled flag, credentials, E.164) applies."""
    normalized = normalize_e164(payload.phone) or payload.phone
    body = (payload.message or "").strip() or (
        f"TEA SMS test · {datetime.now(timezone.utc).strftime('%b %d %H:%M UTC')} · "
        f"sent by {current.get('email')}"
    )
    kind = (payload.recipient_kind or "admin").lower()
    if kind not in {"contact", "staff", "admin"}:
        kind = "admin"
    result = await sms_engine.send(
        recipient_phone=normalized,
        recipient_name=(payload.recipient_name or "").strip() or "Direct",
        recipient_kind=kind,
        message_body=body,
        category="direct_message" if payload.recipient_name else "test_send",
        sms_alerts_enabled=True,
        actor_email=current.get("email"),
    )
    return result


# ============================================================
# TUTORIAL VIDEOS — 15-sec capability walkthroughs
# Public read (frontend renders popup), admin write (upload/delete).
# Videos are stored in the same Emergent Object Storage bucket used
# by /documents; metadata lives in the sandbox tutorial_videos collection.
# ============================================================
TUTORIAL_KEYS = {"main.overview"} | {
    f"{industry}.overview" for industry in ("government", "faith_nonprofit", "business")
} | {
    f"{industry}.step_{n}"
    for industry in ("government", "faith_nonprofit", "business")
    for n in range(1, 11)
}


@api.get("/tutorials")
async def list_tutorials():
    """Public: returns all uploaded tutorial clips as { key: {url,title,size} }.
    Frontend TutorialPopup reads this on mount so uploads become instantly live.
    URLs are always rewritten with the current version param so browsers
    honour the aggressive immutable cache without ever serving stale clips."""
    docs = await db.tutorial_videos.find({}, {"_id": 0}).to_list(length=100)
    for d in docs:
        v = d.get("version")
        if not v:
            # Legacy row uploaded before versioning — derive from updated_at
            try:
                v = int(datetime.fromisoformat(d["updated_at"].replace("Z", "+00:00")).timestamp())
            except Exception:
                v = 1
        d["url"] = f"/api/tutorials/{d['key']}/download?v={v}"
        d["version"] = v
    return {"items": {d["key"]: d for d in docs}}


@api.post("/admin/tutorials/upload")
async def upload_tutorial(
    key: str = Form(...),
    title: str = Form(""),
    file: UploadFile = File(...),
    current=Depends(get_current_user),
):
    """Upload a 15-sec mp4/webm clip for a given tutorial slot.
    Overwrites any existing clip on that key so operators can iterate."""
    if key not in TUTORIAL_KEYS:
        raise HTTPException(400, f"Unknown tutorial key. Allowed: {sorted(TUTORIAL_KEYS)}")
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in {"mp4", "webm", "mov"}:
        raise HTTPException(415, "Video must be .mp4, .webm, or .mov")
    content = await file.read()
    if len(content) > 100 * 1024 * 1024:
        raise HTTPException(413, "Video exceeds 100 MB limit")

    from documents import put_object as _put_object
    storage_path = f"tutorials/{key}.{ext}"
    result = _put_object(storage_path, content, file.content_type or f"video/{ext}")

    # Cache-busting version param — every re-upload changes ?v= so
    # browsers + Cloudflare fetch the fresh clip while still caching
    # each unique URL aggressively (max-age=1yr, immutable).
    version_ts = int(datetime.now(timezone.utc).timestamp())
    url = f"/api/tutorials/{key}/download?v={version_ts}"

    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "key": key,
        "title": title.strip() or key.replace("sandbox.", "").upper(),
        "storage_path": result.get("path", storage_path),
        "url": url,
        "version": version_ts,
        "size": len(content),
        "content_type": file.content_type or f"video/{ext}",
        "uploaded_by": current["email"],
        "updated_at": now,
    }
    await db.tutorial_videos.update_one(
        {"key": key},
        {"$set": doc, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    return {"success": True, "tutorial": doc}


@api.delete("/admin/tutorials/{key}")
async def delete_tutorial(key: str, current=Depends(get_current_user)):
    """Remove the clip for a slot so the popup goes back to inert."""
    result = await db.tutorial_videos.delete_one({"key": key})
    return {"success": True, "deleted": result.deleted_count}


@api.get("/tutorials/{key}/download")
async def download_tutorial(key: str, request: Request):
    """Stream the mp4 back to the browser with HTTP Range support so
    <video> tags can seek + auto-play. Aggressive caching (1yr immutable)
    + ETag conditional GETs so Cloudflare and browsers only fetch the
    payload once per re-upload."""
    from documents import get_object as _get_object
    doc = await db.tutorial_videos.find_one({"key": key})
    if not doc:
        raise HTTPException(404, "Tutorial not found")

    # Strong ETag = clip version. If the client already has this exact
    # version cached, return 304 with zero payload — first-frame instant.
    etag = f'W/"{doc.get("version") or doc.get("updated_at") or ""}"'
    if request.headers.get("if-none-match") == etag:
        from fastapi.responses import Response
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "public, max-age=31536000, immutable"})

    content, ctype = _get_object(doc["storage_path"])
    total = len(content)
    range_hdr = request.headers.get("range") or request.headers.get("Range")
    from fastapi.responses import Response
    headers = {
        "Accept-Ranges":  "bytes",
        "Content-Type":   ctype or "video/mp4",
        # 1 year, immutable — safe because upload endpoint bumps the ?v=
        # query on every re-upload, so the URL changes on new content.
        "Cache-Control":  "public, max-age=31536000, immutable",
        "ETag":           etag,
    }
    if range_hdr and range_hdr.startswith("bytes="):
        try:
            spec = range_hdr[6:].split("-", 1)
            start = int(spec[0]) if spec[0] else 0
            end = int(spec[1]) if len(spec) > 1 and spec[1] else total - 1
            end = min(end, total - 1)
            if start > end or start >= total:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
            chunk = content[start:end + 1]
            headers.update({
                "Content-Range":  f"bytes {start}-{end}/{total}",
                "Content-Length": str(len(chunk)),
            })
            return Response(content=chunk, status_code=206, headers=headers, media_type=ctype)
        except Exception:
            pass
    headers["Content-Length"] = str(total)
    return Response(content=content, headers=headers, media_type=ctype)




@api.get("/admin/sms/recipients")
async def sms_recipient_directory(_=Depends(get_current_user)):
    """Unified searchable directory for the Direct Messaging widget:
    every CRM contact with a phone + every staff/partner with a mobile
    number. Frontend renders these in a single dropdown so operators pick
    a person instead of typing raw digits."""
    contact_docs = await db.crm_contacts.find(
        {"phone": {"$exists": True, "$nin": [None, ""]}},
        {"_id": 0, "id": 1, "full_name": 1, "business_name": 1, "phone": 1, "stage": 1},
    ).sort("last_activity_at", -1).to_list(length=500)

    contacts = []
    for c in contact_docs:
        phone = (c.get("phone") or "").strip()
        if not phone:
            continue
        contacts.append({
            "id": c.get("id"),
            "kind": "contact",
            "name": (c.get("full_name") or "").strip() or "(no name)",
            "subtitle": (c.get("business_name") or "").strip() or (c.get("stage") or ""),
            "phone": phone,
        })

    user_docs = await db.users.find(
        {"mobile_phone_number": {"$exists": True, "$nin": [None, ""]}},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "mobile_phone_number": 1, "role": 1},
    ).sort("name", 1).to_list(length=200)

    staff = []
    for u in user_docs:
        phone = (u.get("mobile_phone_number") or "").strip()
        if not phone:
            continue
        role = (u.get("role") or "staff").title()
        staff.append({
            "id": u.get("id"),
            "kind": "staff",
            "name": (u.get("name") or "").strip() or u.get("email", ""),
            "subtitle": f"{role} · {u.get('email', '')}",
            "phone": phone,
        })

    return {
        "contacts": contacts,
        "staff": staff,
        "total": len(contacts) + len(staff),
    }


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
# DEMO DIRECTORY ROUTES — curated client-facing demos gated by a
# 5-digit code the operator reads out loud to the client in person.
# Public list returns business_name + slug only (never the code).
# ============================================================
def _demo_slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.strip().lower()).strip("-")
    return (s or "demo") + "-" + secrets.token_urlsafe(3).lower().replace("_", "").replace("-", "")[:4]


def _bundled_logo(slug: str):
    f = _STATIC_DIR / "logos" / f"{slug}.png"
    return f if f.exists() else None


def _logo_url(slug: str, intro: dict) -> Optional[str]:
    if intro.get("logo_path"):
        return f"/api/demos/{slug}/intro/logo?v={intro.get('logo_version')}"
    if _bundled_logo(slug):
        return f"/api/demos/{slug}/intro/logo?v=bundled"
    return None


async def seed_client_demos():
    """Idempotently seed bundled client-demo data (Exchange Alliance) into a fresh DB."""
    if not await db.demo_directory.find_one({"slug": "exchange-alliance"}):
        now = datetime.now(timezone.utc).isoformat()
        await db.demo_directory.insert_one({
            "id": str(uuid.uuid4()), "slug": "exchange-alliance", "business_name": "The Exchange Alliance",
            "access_code": "00002", "notes": "PACT Life Pass Platform", "archived": False,
            "template": EXCHANGE_KEY, "accent_color": "#D4AF37", "brief_id": None, "phase_titles": [],
            "created_at": now, "updated_at": now,
        })


@api.get("/demo-directory")
async def list_demo_directory_public():
    """Public endpoint — returns business_name + slug only, NO codes."""
    cursor = db.demo_directory.find(
        {"archived": {"$ne": True}},
        {"_id": 0, "business_name": 1, "slug": 1},
    ).sort("business_name", 1)
    items = await cursor.to_list(500)
    intros = {d["slug"]: d async for d in db.demo_intros.find(
        {"slug": {"$in": [i["slug"] for i in items]}}, {"_id": 0, "slug": 1, "logo_path": 1, "logo_version": 1})}
    for i in items:
        i["logo_url"] = _logo_url(i["slug"], intros.get(i["slug"]) or {})
    return {"count": len(items), "items": items}


@api.post("/demo-directory/verify")
async def verify_demo_directory_code(payload: DemoDirectoryVerify):
    """Public endpoint — checks a 5-digit code against a slug."""
    doc = await db.demo_directory.find_one(
        {"slug": payload.slug, "archived": {"$ne": True}},
        {"_id": 0, "access_code": 1, "slug": 1},
    )
    if not doc:
        return {"ok": False, "reason": "not_found"}
    if (payload.code or "").strip() != (doc.get("access_code") or "").strip():
        return {"ok": False, "reason": "invalid_code"}
    return {"ok": True, "slug": doc["slug"]}


@api.get("/admin/demo-directory")
async def list_demo_directory_admin(_=Depends(get_current_user)):
    docs = await db.demo_directory.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)
    return {"count": len(docs), "items": docs}


@api.post("/admin/demo-directory")
async def create_demo_directory(payload: DemoDirectoryCreate, _=Depends(get_current_user)):
    code = (payload.access_code or "").strip()
    if not code.isdigit() or len(code) != 5:
        raise HTTPException(status_code=400, detail="Access code must be exactly 5 digits")
    slug = (payload.slug or "").strip() or _demo_slug(payload.business_name)
    if await db.demo_directory.find_one({"slug": slug}):
        slug = slug + "-" + secrets.token_urlsafe(2).lower().replace("_", "").replace("-", "")[:3]
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "id": str(uuid.uuid4()),
        "slug": slug,
        "business_name": payload.business_name.strip(),
        "access_code": code,
        "notes": payload.notes or "",
        "archived": False,
        "created_at": now,
        "updated_at": now,
    }
    if payload.template:
        if payload.template not in TEMPLATES:
            raise HTTPException(status_code=400, detail="Unknown template")
        doc.update({"template": payload.template, "accent_color": payload.accent_color or DEFAULT_ACCENT,
                    "brief_id": payload.brief_id or None, "phase_titles": []})
    await db.demo_directory.insert_one({**doc})
    return doc


@api.patch("/admin/demo-directory/{demo_id}")
async def update_demo_directory(demo_id: str, upd: DemoDirectoryUpdate, _=Depends(get_current_user)):
    patch = {k: v for k, v in upd.model_dump().items() if v is not None}
    if "access_code" in patch:
        code = (patch["access_code"] or "").strip()
        if not code.isdigit() or len(code) != 5:
            raise HTTPException(status_code=400, detail="Access code must be exactly 5 digits")
        patch["access_code"] = code
    if "business_name" in patch:
        patch["business_name"] = patch["business_name"].strip()
    if "phase_titles" in patch:
        patch["phase_titles"] = [t.strip()[:60] for t in patch["phase_titles"]]
    patch["updated_at"] = datetime.now(timezone.utc).isoformat()
    r = await db.demo_directory.update_one({"id": demo_id}, {"$set": patch})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Demo not found")
    doc = await db.demo_directory.find_one({"id": demo_id}, {"_id": 0})
    return doc


# ---- NEXENGINES savings estimate (derived from the linked friction audit) ----
NEX_LABOR_RATE = 35
NEX_TOOL_COST_YR = 600
_TEAM_HEADCOUNT = {"Solo (1)": 1, "Small (2-5)": 4, "Medium (6-20)": 13, "Growing (21-50)": 35, "Established (50+)": 60}
_FREQ_HOURS_PER_PERSON = {"Daily": 4, "Multiple times per week": 2.5, "Weekly": 1.5, "Monthly": 0.5, "Occasional but painful": 1}
_FREE_TOOLS = {"None", "Other", "Paper calendar", "Paper invoices", "Paper", "Paper / notebook", "None (memory)",
               "None / by feel", "Spreadsheet", "Spreadsheet exports", "Email", "Group text / SMS",
               "Phone calls only", "Accounting software reports"}
_TOOL_FIELDS = ("comms_tools", "scheduling_tools", "invoicing_tools", "crm_tools", "inventory_tools", "reporting_tools")


def compute_nex_savings(audit: dict) -> dict:
    headcount = _TEAM_HEADCOUNT.get(audit.get("team_size"), 4)
    hours_week = round(headcount * _FREQ_HOURS_PER_PERSON.get(audit.get("bottleneck_frequency"), 1.5), 1)
    tools = sorted({t for f in _TOOL_FIELDS for t in (audit.get(f) or []) if t not in _FREE_TOOLS})
    labor = round(hours_week * NEX_LABOR_RATE * 52)
    tools_yr = len(tools) * NEX_TOOL_COST_YR
    return {"hours_per_week": hours_week, "hours_per_year": round(hours_week * 52),
            "labor_annual": labor, "tools_replaced": tools, "tools_annual": tools_yr,
            "computed_annual": labor + tools_yr}


_VEROOGLE_SAMPLE_AUDIT_REMOVED = True


@api.get("/demos/{slug}/nex-savings")
async def demo_nex_savings(slug: str):
    demo = await db.demo_directory.find_one({"slug": slug}, {"_id": 0})
    if not demo:
        raise HTTPException(status_code=404, detail="Demo not found")
    audit = await db.friction_audits.find_one({"id": demo.get("brief_id")}, {"_id": 0}) if demo.get("brief_id") else None
    base = compute_nex_savings(audit) if audit else None
    override = demo.get("savings_override") or None
    annual = override or (base["computed_annual"] if base else 0)
    return {"linked": bool(audit), "annual": annual, "override": override,
            "breakdown": base, "labor_rate": NEX_LABOR_RATE}


# ---- Cinematic intro (per client demo) ----
class IntroStat(BaseModel):
    prefix: str = Field(default="", max_length=4)
    value: int = Field(ge=0, le=1_000_000_000)
    suffix: str = Field(default="", max_length=6)
    label: str = Field(min_length=1, max_length=40)


class DemoIntroUpdate(BaseModel):
    headline: str = Field(min_length=1, max_length=40)
    tagline: str = Field(min_length=1, max_length=80)
    stats: List[IntroStat] = Field(min_length=1, max_length=3)


async def _intro_doc(slug: str) -> dict:
    demo = await db.demo_directory.find_one({"slug": slug}, {"_id": 0})
    if not demo:
        raise HTTPException(status_code=404, detail="Demo not found")
    return demo, (await db.demo_intros.find_one({"slug": slug}, {"_id": 0}) or {})


DEFAULT_SWELL_PROMPT = ("Cinematic 5 second trailer intro: rising synth riser building tension, deep sub-bass boom "
                        "impact hit, then a bright shimmering tail fading out. Modern tech brand logo reveal.")


def _audio_dir():
    d = _STATIC_DIR / "audio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _swell_file(slug: Optional[str]):
    return _audio_dir() / (f"intro-swell-{slug}.mp3" if slug else "intro-swell-default.mp3")


def _gen_swell_sync(prompt: str, target):
    from elevenlabs import ElevenLabs
    client = ElevenLabs(api_key=os.environ.get("ELEVENLABS_API_KEY"))
    audio = b"".join(client.text_to_sound_effects.convert(
        text=prompt, duration_seconds=5.5, prompt_influence=0.6, output_format="mp3_44100_128"))
    target.write_bytes(audio)


def _default_narration(name: str) -> str:
    return f"{name}. Powered by The Exchange Alliance. Let's show you what's possible."


_intro_rendering: set = set()


async def _render_intro_narration(slug: str, text: str):
    voice = await _active_voice_id()
    target = _audio_dir() / f"intro-{slug}.mp3"
    preview = _preview_path(f"intro-{slug}", text, voice)
    if preview.exists():
        preview.replace(target)
    else:
        target.write_bytes(await asyncio.to_thread(_synth_tour_audio_sync, text, voice))
    await db.demo_intros.update_one(
        {"slug": slug},
        {"$set": {"narration_text": text, "narration_version": int(datetime.now(timezone.utc).timestamp())}},
        upsert=True,
    )


async def _bg_first_narration(slug: str, text: str):
    if slug in _intro_rendering:
        return
    _intro_rendering.add(slug)
    try:
        await _render_intro_narration(slug, text)
    except Exception as e:
        logger.warning(f"intro narration render failed for {slug}: {e}")
    finally:
        _intro_rendering.discard(slug)


@api.get("/demos/{slug}/intro")
async def get_demo_intro(slug: str):
    demo, intro = await _intro_doc(slug)
    sav = await demo_nex_savings(slug)
    stats = intro.get("stats")
    if not stats and not sav.get("annual"):
        stats = []
    elif not stats:
        b = sav.get("breakdown") or {}
        stats = [
            {"prefix": "$", "value": int(sav.get("annual") or 0), "suffix": "", "label": "saved every year"},
            {"prefix": "", "value": int(b.get("hours_per_year") or 0), "suffix": "", "label": "hours back"},
            {"prefix": "", "value": len(b.get("tools_replaced") or []), "suffix": "", "label": "tools replaced"},
        ]
    default_tagline = "Your Custom Business Engine"
    if demo.get("brief_id"):
        audit = await db.friction_audits.find_one({"id": demo["brief_id"]}, {"_id": 0, "engine_recommendation": 1})
        eng = (audit or {}).get("engine_recommendation")
        if eng:
            default_tagline = f"Your Custom {eng}"
    headline = intro.get("headline") or demo["business_name"]
    logo_url = _logo_url(slug, intro)
    music_url = (f"/api/static/audio/intro-swell-{slug}.mp3?v={intro.get('music_version')}"
                 if intro.get("music_version") and _swell_file(slug).exists()
                 else ("/api/static/audio/intro-swell-default.mp3" if _swell_file(None).exists() else None))
    narration = None
    if not _is_templated(demo):
        default_text = _default_narration(demo["business_name"])
        text = intro.get("narration_text") or default_text
        url = None
        if intro.get("narration_version") and (_audio_dir() / f"intro-{slug}.mp3").exists():
            url = f"/api/static/audio/intro-{slug}.mp3?v={intro['narration_version']}"
        else:
            asyncio.create_task(_bg_first_narration(slug, text))
        narration = {"text": text, "default_text": default_text, "edited": text != default_text, "url": url}
    return {
        "slug": slug,
        "headline": headline,
        "tagline": intro.get("tagline") or default_tagline,
        "stats": stats,
        "stats_custom": bool(intro.get("stats")),
        "logo_url": logo_url,
        "music_url": music_url,
        "music_prompt": intro.get("music_prompt") or DEFAULT_SWELL_PROMPT,
        "bed_url": "/api/static/audio/intro-bed-default.mp3" if (_audio_dir() / "intro-bed-default.mp3").exists() else None,
        "outro_music_url": "/api/static/audio/outro-swell-default.mp3" if (_audio_dir() / "outro-swell-default.mp3").exists() else None,
        "narration": narration,
    }


class IntroTextReq(BaseModel):
    text: str


class IntroMusicReq(BaseModel):
    prompt: str = Field(min_length=5, max_length=450)


@api.post("/admin/demos/{slug}/intro/music")
async def regen_intro_music(slug: str, payload: IntroMusicReq, _=Depends(get_current_user)):
    await _intro_doc(slug)
    try:
        await asyncio.to_thread(_gen_swell_sync, payload.prompt.strip(), _swell_file(slug))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Music generation failed: {e}")
    await db.demo_intros.update_one(
        {"slug": slug},
        {"$set": {"music_prompt": payload.prompt.strip(), "music_version": int(datetime.now(timezone.utc).timestamp())}},
        upsert=True,
    )
    return await get_demo_intro(slug)


@api.delete("/admin/demos/{slug}/intro/music")
async def reset_intro_music(slug: str, _=Depends(get_current_user)):
    await db.demo_intros.update_one({"slug": slug}, {"$unset": {"music_prompt": "", "music_version": ""}})
    _swell_file(slug).unlink(missing_ok=True)
    return await get_demo_intro(slug)


def _check_narration_text(text: str) -> str:
    text = text.strip()
    if not text or len(text) > 600:
        raise HTTPException(status_code=400, detail="Text must be 1-600 characters")
    return text


@api.put("/admin/demos/{slug}/intro/narration")
async def save_intro_narration(slug: str, payload: IntroTextReq, _=Depends(get_current_user)):
    await _intro_doc(slug)
    try:
        await _render_intro_narration(slug, _check_narration_text(payload.text))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Recording failed: {e}")
    return (await get_demo_intro(slug))["narration"]


@api.post("/admin/demos/{slug}/intro/narration/reset")
async def reset_intro_narration(slug: str, _=Depends(get_current_user)):
    demo, _intro = await _intro_doc(slug)
    try:
        await _render_intro_narration(slug, _default_narration(demo["business_name"]))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Recording failed: {e}")
    return (await get_demo_intro(slug))["narration"]


@api.post("/admin/demos/{slug}/intro/narration/preview")
async def preview_intro_narration(slug: str, payload: IntroTextReq, _=Depends(get_current_user)):
    await _intro_doc(slug)
    text = _check_narration_text(payload.text)
    try:
        url = await asyncio.to_thread(_render_tour_preview_sync, f"intro-{slug}", text, await _active_voice_id())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Preview failed: {e}")
    return {"url": url}


@api.put("/admin/demos/{slug}/intro")
async def update_demo_intro(slug: str, payload: DemoIntroUpdate, _=Depends(get_current_user)):
    await _intro_doc(slug)
    await db.demo_intros.update_one(
        {"slug": slug},
        {"$set": {"headline": payload.headline.strip(), "tagline": payload.tagline.strip(),
                  "stats": [x.model_dump() for x in payload.stats],
                  "updated_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    return await get_demo_intro(slug)


@api.delete("/admin/demos/{slug}/intro/stats")
async def reset_demo_intro_stats(slug: str, _=Depends(get_current_user)):
    await db.demo_intros.update_one({"slug": slug}, {"$unset": {"stats": ""}})
    return await get_demo_intro(slug)


_LOGO_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/svg+xml": "svg"}


@api.post("/admin/demos/{slug}/intro/logo")
async def upload_demo_intro_logo(slug: str, file: UploadFile = File(...), _=Depends(get_current_user)):
    await _intro_doc(slug)
    ext = _LOGO_TYPES.get(file.content_type or "")
    if not ext:
        raise HTTPException(status_code=415, detail="Logo must be PNG, JPG, WEBP or SVG")
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Logo exceeds 5 MB")
    from documents import put_object as _put_object
    path = f"demo-intros/{slug}/logo-{uuid.uuid4().hex[:8]}.{ext}"
    result = await asyncio.to_thread(_put_object, path, content, file.content_type)
    await db.demo_intros.update_one(
        {"slug": slug},
        {"$set": {"logo_path": result.get("path", path), "logo_type": file.content_type,
                  "logo_version": int(datetime.now(timezone.utc).timestamp())}},
        upsert=True,
    )
    return await get_demo_intro(slug)


@api.delete("/admin/demos/{slug}/intro/logo")
async def delete_demo_intro_logo(slug: str, _=Depends(get_current_user)):
    await db.demo_intros.update_one({"slug": slug}, {"$unset": {"logo_path": "", "logo_type": "", "logo_version": ""}})
    return await get_demo_intro(slug)


@api.get("/demos/{slug}/intro/logo")
async def get_demo_intro_logo(slug: str):
    from documents import get_object as _get_object
    from fastapi.responses import Response
    intro = await db.demo_intros.find_one({"slug": slug}, {"_id": 0})
    if not intro or not intro.get("logo_path"):
        bundled = _bundled_logo(slug)
        if not bundled:
            raise HTTPException(status_code=404, detail="No logo")
        return Response(content=bundled.read_bytes(), media_type="image/png",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})
    content, ctype = await asyncio.to_thread(_get_object, intro["logo_path"])
    return Response(content=content, media_type=intro.get("logo_type") or ctype,
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@api.delete("/admin/demo-directory/{demo_id}")
async def delete_demo_directory(demo_id: str, _=Depends(get_current_user)):
    demo = await db.demo_directory.find_one({"id": demo_id}, {"_id": 0, "slug": 1})
    if not demo:
        raise HTTPException(status_code=404, detail="Demo not found")
    await db.demo_directory.delete_one({"id": demo_id})
    await db.demo_tour_lines.delete_many({"slug": demo["slug"]})
    await db.demo_tour_cards.delete_many({"slug": demo["slug"]})
    return {"success": True}


# ============================================================
# CLIENT DEMO TEMPLATE — The Exchange Alliance is the master template.
# Every templated demo (demo_directory.template == "exchange") gets its own
# narration lines, voice, cards and call booking, scoped by slug.
# Audio lands in backend/static/audio/{slug}-step-NN.mp3.
# ============================================================
DEFAULT_ACCENT = "#D4AF37"


# The Exchange Alliance — fully independent template (PACT Life Pass).
EXCHANGE_KEY = "exchange"
_EXCHANGE_TOUR_LINES = [
    ("HY", "Welcome to The Exchange Alliance, powered by the PACT Life Pass. Once a PMC Project Management Director clicks Demo, you'll watch a community network come alive: independent agencies coordinating care, partners collaborating only where a resident has chosen to share, bed availability kept current across facilities, and every grant dollar accounted for. Sit back and watch it work."),
    ("IN", "Serving the last, the least, and the lost. His mission. His mandate. This is The Exchange Alliance. Get ready to see how an entire community rises together."),
    ("01", "The Exchange Alliance is a coordination platform built to help people move from crisis to self-sufficiency. What you are about to see is a secure bridge connecting independent clinics, shelters, and food assistance programs, alongside government agencies, faith organizations, and employers. Participants can choose to link their existing care records across providers. \nThis is the PACT Life Pass: a portable care passport you carry and control when seeking support. And it starts where the stakes are highest — with the government agencies and municipalities who carry the cost of crisis every single day."),
    ("02", "For government and municipalities, the platform delivers cost avoidance reporting, consent-based coordination between independent agencies, current bed availability across regional facilities, and automated HUD-compatible grant compliance reporting. Case managers spend less time on redundant phone calls and more time with people. But government can't do it alone. That's where the church comes in."),
    ("CH", "For churches and nonprofits, the congregation becomes a volunteer network, with volunteer hours logged and mentors matched to residents who ask for one. The donor and tithe ledger shows exactly what each gift accomplishes, down to the cost of a life changed. A shared pantry and clothing closet keeps families supplied, with restock alerts before the shelves run dry, and no one needs the app to receive food or care. And spiritual care and mentorship sessions are coordinated in one calendar, so every milestone is celebrated. And the final partner is the one that turns transformation into a paycheck: commerce."),
    ("CM", "For corporations and small businesses, the talent pipeline delivers pre-certified, work-ready candidates with proven ninety-day retention. Every eligible hire is flagged for WOTC hiring tax credits, with the filings automated. Corporate sponsors see exactly which beds they fund, with ESG impact reports ready for the board. And the local business marketplace keeps resident spending right here in the neighborhood. But numbers only matter when lives change, and every life we touch is built on four pillars."),
    ("PL", "Everything rests on four pillars. Commitment to Career is a twenty-four month, whole-person transformation. Pillar one, Inner Strength: case managers help rebuild identity and celebrate every milestone, because you cannot pour from an empty cup. Pillar two, Vocation: apprenticeships, financial literacy, and real-life skills, because dignity is earned in the doing. Pillar three, Christ-centered spiritual counseling: the anchor that holds them. And pillar four, the Daily Touchpoint: steady encouragement, every single day."),
    ("03", "Every journey starts at intake. Applications land in the Intake Queue, where urgent cases are triaged first. Each resident gets a participant-permissioned profile, where they decide which agencies can collaborate, from their referring agency to their house, room, and bed. The C2C Vision Baseline captures where they are today and where they want to be. And their PACT Life Pass opens, launching Sprint Phase 1 and connecting them with their care team, so they never have to retell their story at every stop."),
    ("04", "Inside the Sanctuary, each campus coordinates from one dashboard. Incidents are filed in seconds, and leadership is alerted by text before the report is even closed. The Work-Ready board shows pillar progress so staff know who needs support. The campus calendar keeps shifts and appointments in one place. And the campus pulse gives directors a current view of houses and open beds."),
    ("05", "Then comes the sprint to career. Every resident is pre-certified before an employer ever meets them. Career destinations in hospitality, logistics, skilled trades, and healthcare match them to real jobs with real wages. Employers get one roster for hours, compliance, and pay periods, with far less paperwork. And every resident watches their own earnings, rent, and savings grow, shift by shift."),
    ("06", "Then comes financial freedom. Every paycheck flows through the Clearinghouse and splits automatically into rent, savings, and cash in hand. Rent is recouped across every property, and landlords are paid on time. Residents watch their savings bucket grow and their loans disappear, until their funds are released for a home of their own. And every dollar is accounted for, from the first grant to the final surplus. But the real proof isn't in the ledger. It's in a single life."),
    ("07", "Now follow one life all the way through. Every day has structure: up at seven for personal space and care, devotion at eight, then work on self, employment, life skills, and certifications. At ninety days, Marcus opens his first bank account and begins financial literacy. At one hundred eighty days, he is managing himself with proficiency. At twelve months, he moves out of shared space and into his own room. At eighteen months, he moves into his own apartment, paying his own bills, supported by the Alliance with very little oversight. And at twenty-four months, he is fully on his own, everything in his control, with a family that keeps supporting him whenever he needs it. But not every path looks the same. When a resident needs more than we can give, like Dana, she is connected to a higher level of care, and with her permission her records go with her, her dignity intact. Every outcome is reported. Every life matters."),
    ("PI", "From crisis to self-sufficiency. That is The Exchange Alliance — independent partners coordinating care, and a portable care passport every resident carries and controls. Now let's prove it in your community. Book a ninety-day pilot, and watch it work."),
    ("OU", "The Exchange Alliance. Serving the last, the least, and the lost. One path. One proven result. His mission. His mandate."),
]

# key -> narration lines, placeholder steps (never recorded), name token swapped for the demo name
TEMPLATES = {
    EXCHANGE_KEY: {"lines": _EXCHANGE_TOUR_LINES, "placeholders": set(), "token": None},
}


def _template_key(demo: dict) -> Optional[str]:
    if demo.get("template") in TEMPLATES:
        return demo["template"]
    return None


def _is_templated(demo: dict) -> bool:
    return _template_key(demo) is not None


async def _template_demo(slug: str) -> dict:
    demo = await db.demo_directory.find_one({"slug": slug}, {"_id": 0})
    if not demo or not _is_templated(demo):
        raise HTTPException(status_code=404, detail="Demo not found")
    return demo


def _tour_steps(demo: dict) -> list:
    return [s for s, _ in TEMPLATES[_template_key(demo)]["lines"]]


def _tour_defaults(demo: dict) -> dict:
    tpl = TEMPLATES[_template_key(demo)]
    token, name = tpl["token"], demo["business_name"]
    if not token:
        return dict(tpl["lines"])
    poss = name + ("'" if name.lower().endswith("s") else "'s")
    return {s: t.replace(f"{token}'s", poss).replace(token, name) for s, t in tpl["lines"]}


async def _active_voice_id(slug: Optional[str] = None) -> str:  # noqa: ARG001
    """Demo tour narration voice — its own setting (Platform Showcase window), independent of the Showcase and the commercial."""
    from media_voices import voice_for  # noqa: PLC0415
    return f"openai_hd:{await voice_for(db, 'tour')}"


def _synth_tour_audio_sync(text: str, voice_id: str) -> bytes:
    from resident_engine.lesson_voice import speak_as  # noqa: PLC0415
    return asyncio.run(speak_as(voice_id, text))


def _step_file(slug: str, step_id: str):
    return _audio_dir() / f"{slug}-step-{step_id}.mp3"


def _preview_path(step_id: str, text: str, voice_id: str, slug: str = EXCHANGE_KEY):
    import hashlib
    key = hashlib.sha1(f"{voice_id}|{text}".encode()).hexdigest()[:16]
    return _STATIC_DIR / "audio" / "previews" / f"{slug}-preview-{step_id}-{key}.mp3"


def _render_tour_step_sync(slug: str, step_id: str, text: str, voice_id: str) -> int:
    target = _step_file(slug, step_id)
    preview = _preview_path(step_id, text, voice_id, slug)
    if preview.exists():
        preview.replace(target)
        return target.stat().st_size
    audio_bytes = _synth_tour_audio_sync(text, voice_id)
    target.write_bytes(audio_bytes)
    return len(audio_bytes)


def _render_tour_preview_sync(step_id: str, text: str, voice_id: str, slug: str = EXCHANGE_KEY) -> str:
    path = _preview_path(step_id, text, voice_id, slug)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob(f"{slug}-preview-{step_id}-*.mp3"):
            old.unlink(missing_ok=True)
        path.write_bytes(_synth_tour_audio_sync(text, voice_id))
    return f"/api/static/audio/previews/{path.name}"


async def _render_tour_step(slug: str, step_id: str, text: str, voice: Optional[str] = None) -> int:
    try:
        return await asyncio.to_thread(_render_tour_step_sync, slug, step_id, text, voice or await _active_voice_id(slug))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Step {step_id} failed: {e}")


async def _line_docs(slug: str) -> dict:
    return {d["step"]: d for d in await db.demo_tour_lines.find({"slug": slug}, {"_id": 0}).to_list(200)}


async def _list_tour_lines(slug: str) -> list:
    demo = await _template_demo(slug)
    defaults = _tour_defaults(demo)
    placeholders = TEMPLATES[_template_key(demo)]["placeholders"]
    docs = await _line_docs(slug)
    items = []
    for step_id in _tour_steps(demo):
        d = docs.get(step_id, {})
        text = d.get("text") or defaults[step_id]
        items.append({"step": step_id, "text": text, "default_text": defaults[step_id],
                      "edited": text != defaults[step_id], "version": d.get("version"),
                      "placeholder": step_id in placeholders and text == defaults[step_id],
                      "rendered": _step_file(slug, step_id).exists()})
    return items


async def _store_line(slug: str, step_id: str, text: str, default_text: str) -> str:
    version = datetime.now(timezone.utc).isoformat()
    upd = {"$set": {"version": version}}
    if text == default_text:
        upd["$unset"] = {"text": ""}
    else:
        upd["$set"]["text"] = text
    await db.demo_tour_lines.update_one({"slug": slug, "step": step_id}, upd, upsert=True)
    return version


_render_jobs: dict = {}


async def _render_all_job(slug: str, demo: dict):
    job = _render_jobs[slug]
    voice = await _active_voice_id(slug)
    sem = asyncio.Semaphore(4)
    lines = [line for line in await _list_tour_lines(slug) if not line["placeholder"]]
    job["total"] = len(lines)

    async def one(line):
        async with sem:
            await _render_tour_step(slug, line["step"], line["text"], voice)
        await _store_line(slug, line["step"], line["text"], line["default_text"])
        job["done"] += 1

    try:
        await asyncio.gather(*(one(line) for line in lines))
        job["state"] = "done"
    except Exception as e:
        job["state"] = "error"
        job["error"] = getattr(e, "detail", None) or str(e)
        logger.warning(f"tour render failed for {slug}: {job['error']}")


@api.post("/admin/demos/{slug}/tour/render")
async def render_demo_tour(slug: str, _=Depends(get_current_user)):
    """Kick off a background render of every narration beat in the demo's voice."""
    demo = await _template_demo(slug)
    job = _render_jobs.get(slug)
    if not job or job["state"] != "running":
        job = {"state": "running", "done": 0, "total": len(_tour_steps(demo)), "error": None}
        _render_jobs[slug] = job
        asyncio.create_task(_render_all_job(slug, demo))
    return dict(job)


@api.get("/admin/demos/{slug}/tour/render")
async def render_demo_tour_status(slug: str, _=Depends(get_current_user)):
    lines = [line for line in await _list_tour_lines(slug) if not line["placeholder"]]
    job = _render_jobs.get(slug) or {"state": "idle", "done": 0, "total": len(lines), "error": None}
    return {**job, "rendered": sum(1 for line in lines if line["rendered"])}


@api.get("/demos/{slug}/config")
async def demo_template_config(slug: str):
    demo = await _template_demo(slug)
    return {"slug": slug, "business_name": demo["business_name"], "template": _template_key(demo),
            "accent_color": demo.get("accent_color") or DEFAULT_ACCENT,
            "phase_titles": demo.get("phase_titles") or []}


class TourVoiceAdd(BaseModel):
    voice_id: str
    name: Optional[str] = None


class TourVoiceActive(BaseModel):
    voice_id: str


async def _voice_settings_doc() -> dict:
    doc = await db.demo_tour_settings.find_one({"key": "voice"}, {"_id": 0})
    if doc:
        return doc
    env_voice = os.environ.get("ELEVENLABS_VOICE_ID")
    voices = []
    for vid in dict.fromkeys([env_voice, "jFQ4PlVU9MHGkgX18eAV"]):
        name = await asyncio.to_thread(_lookup_voice_name, vid)
        if name or vid == env_voice:
            voices.append({"voice_id": vid, "name": name or "Default voice"})
    doc = {"key": "voice", "active": env_voice, "voices": voices}
    await db.demo_tour_settings.insert_one({**doc})
    return doc


def _lookup_voice_name(voice_id: str) -> Optional[str]:
    import httpx
    headers = {"xi-api-key": os.environ.get("ELEVENLABS_API_KEY")}
    try:
        r = httpx.get(f"https://api.elevenlabs.io/v1/voices/{voice_id}", headers=headers, timeout=15)
        if r.status_code == 200:
            return r.json().get("name")
        r = httpx.get("https://api.elevenlabs.io/v1/shared-voices", params={"search": voice_id, "page_size": 5}, headers=headers, timeout=15)
        return next((v["name"] for v in r.json().get("voices", []) if v.get("voice_id") == voice_id), None)
    except Exception:
        return None


@api.get("/admin/demos/{slug}/voices")
async def list_tour_voices(slug: str, _=Depends(get_current_user)):
    await _template_demo(slug)
    doc = await _voice_settings_doc()
    return {"active": await _active_voice_id(slug), "voices": doc["voices"]}


@api.post("/admin/demos/{slug}/voices")
async def add_tour_voice(slug: str, payload: TourVoiceAdd, _=Depends(get_current_user)):
    await _template_demo(slug)
    vid = payload.voice_id.strip()
    if not vid or len(vid) > 64:
        raise HTTPException(status_code=400, detail="Invalid voice ID")
    doc = await _voice_settings_doc()
    if any(v["voice_id"] == vid for v in doc["voices"]):
        raise HTTPException(status_code=400, detail="Voice already in the list")
    found = await asyncio.to_thread(_lookup_voice_name, vid)
    if not found:
        raise HTTPException(status_code=400, detail="ElevenLabs couldn't find that voice ID")
    voice = {"voice_id": vid, "name": (payload.name or "").strip() or found}
    await db.demo_tour_settings.update_one({"key": "voice"}, {"$push": {"voices": voice}})
    return voice


@api.delete("/admin/demos/{slug}/voices/{voice_id}")
async def remove_tour_voice(slug: str, voice_id: str, _=Depends(get_current_user)):
    await _template_demo(slug)
    doc = await _voice_settings_doc()
    in_use = voice_id in (doc["active"], await _active_voice_id(slug)) or await db.demo_directory.find_one({"voice_id": voice_id})
    if in_use:
        raise HTTPException(status_code=400, detail="Can't remove a voice that a demo is using")
    await db.demo_tour_settings.update_one({"key": "voice"}, {"$pull": {"voices": {"voice_id": voice_id}}})
    return {"success": True}


_VOICE_SAMPLE_LINE = "This is a quick voice sample for The Exchange Alliance tour narration. Watch it in action."


def _render_voice_sample_sync(voice_id: str) -> str:
    out = _STATIC_DIR / "audio" / "samples" / f"voice-sample-{voice_id}.mp3"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(_synth_tour_audio_sync(_VOICE_SAMPLE_LINE, voice_id))
    return f"/api/static/audio/samples/{out.name}"


@api.post("/admin/demos/{slug}/voices/{voice_id}/sample")
async def sample_tour_voice(slug: str, voice_id: str, _=Depends(get_current_user)):
    doc = await _voice_settings_doc()
    if not any(v["voice_id"] == voice_id for v in doc["voices"]):
        raise HTTPException(status_code=404, detail="Voice not in the list")
    try:
        url = await asyncio.to_thread(_render_voice_sample_sync, voice_id)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Sample failed: {e}")
    return {"voice_id": voice_id, "url": url}


@api.put("/admin/demos/{slug}/voices/active")
async def set_active_tour_voice(slug: str, payload: TourVoiceActive, _=Depends(get_current_user)):
    await _template_demo(slug)
    doc = await _voice_settings_doc()
    if not any(v["voice_id"] == payload.voice_id for v in doc["voices"]):
        raise HTTPException(status_code=404, detail="Voice not in the list")
    await db.demo_directory.update_one({"slug": slug}, {"$set": {"voice_id": payload.voice_id}})
    return {"active": payload.voice_id}


class DemoCallRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    phone: str = Field(min_length=7, max_length=30)
    preferred_time: str = Field(min_length=1, max_length=120)
    business_name: Optional[str] = Field(default="", max_length=160)


@api.post("/demos/{slug}/book-call")
async def book_demo_call(slug: str, payload: DemoCallRequest):
    from crm import log_timeline_event
    demo = await _template_demo(slug)
    now = datetime.now(timezone.utc).isoformat()
    email = payload.email.strip().lower()
    tags = [f"{slug}-demo", "call-request"]
    existing = await db.crm_contacts.find_one({"email": email}, {"_id": 0})
    if existing:
        contact_id = existing["id"]
        updates = {"last_activity_at": now}
        if not existing.get("phone"):
            updates["phone"] = payload.phone.strip()
        if payload.business_name and not existing.get("business_name"):
            updates["business_name"] = payload.business_name.strip()
        await db.crm_contacts.update_one({"id": contact_id}, {"$set": updates, "$addToSet": {"tags": {"$each": tags}}})
    else:
        contact_id = str(uuid.uuid4())
        await db.crm_contacts.insert_one({
            "id": contact_id, "email": email, "full_name": payload.full_name.strip(),
            "business_name": (payload.business_name or "").strip(), "phone": payload.phone.strip(),
            "industry": "", "tags": tags, "stage": "new", "lead_score": 0,
            "source": f"{slug}_demo", "created_at": now, "last_activity_at": now,
        })
        await log_timeline_event(db, contact_id, kind="contact_created", payload={"source": f"{slug}_demo"})
    await log_timeline_event(db, contact_id, kind="note_added", payload={
        "body": f"Requested a call from the {demo['business_name']} demo. Preferred time: {payload.preferred_time.strip()}. Phone: {payload.phone.strip()}",
    })
    await db.demo_call_requests.insert_one({
        "id": str(uuid.uuid4()), "demo": slug, "contact_id": contact_id,
        **payload.model_dump(), "email": email, "created_at": now,
    })
    return {"success": True}


class PilotRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    organization: str = Field(min_length=1, max_length=160)
    role: str = Field(min_length=1, max_length=120)
    email: EmailStr
    phone: str = Field(min_length=7, max_length=30)
    region: str = Field(min_length=1, max_length=160)
    share_token: Optional[str] = Field(default=None, max_length=40)


@api.post("/demos/{slug}/pilot-request")
async def create_pilot_request(slug: str, payload: PilotRequest):
    demo = await _template_demo(slug)
    from share_links import mark_pilot_booked
    doc = {k: v.strip() for k, v in payload.model_dump(exclude={"share_token"}).items()}
    link = await mark_pilot_booked(db, payload.share_token)
    if link:
        doc["share_link"] = {"token": link["token"], "director_name": link["director_name"], "organization": link["organization"]}
    doc.update({"id": str(uuid.uuid4()), "demo": slug, "demo_name": demo["business_name"],
                "email": doc["email"].lower(), "created_at": datetime.now(timezone.utc).isoformat()})
    await db.pilot_requests.insert_one(doc)
    return {"success": True, "id": doc["id"]}


@api.get("/admin/pilot-requests")
async def list_pilot_requests(_=Depends(get_current_user)):
    items = await db.pilot_requests.find({}, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return {"items": items}


@api.delete("/admin/pilot-requests/{request_id}")
async def delete_pilot_request(request_id: str, _=Depends(get_current_user)):
    res = await db.pilot_requests.delete_one({"id": request_id})
    if not res.deleted_count:
        raise HTTPException(status_code=404, detail="Pilot request not found")
    return {"success": True}


class TourLineUpdate(BaseModel):
    text: str


def _check_line(text: str) -> str:
    text = text.strip()
    if not text or len(text) > 1500:
        raise HTTPException(status_code=400, detail="Text must be 1-1500 characters")
    return text


@api.get("/demos/{slug}/tour-lines")
async def list_demo_tour_lines(slug: str):
    return {"items": await _list_tour_lines(slug)}


async def _save_tour_line(slug: str, step_id: str, text: Optional[str] = None):
    demo = await _template_demo(slug)
    defaults = _tour_defaults(demo)
    if step_id not in defaults:
        raise HTTPException(status_code=404, detail="Unknown tour step")
    text = _check_line(defaults[step_id] if text is None else text)
    await _render_tour_step(slug, step_id, text)
    version = await _store_line(slug, step_id, text, defaults[step_id])
    return {"step": step_id, "text": text, "default_text": defaults[step_id],
            "edited": text != defaults[step_id], "version": version, "rendered": True}


@api.post("/admin/demos/{slug}/tour-lines/{step_id}/preview")
async def preview_demo_tour_line(slug: str, step_id: str, payload: TourLineUpdate, _=Depends(get_current_user)):
    if step_id not in _tour_steps(await _template_demo(slug)):
        raise HTTPException(status_code=404, detail="Unknown tour step")
    text = _check_line(payload.text)
    try:
        url = await asyncio.to_thread(_render_tour_preview_sync, step_id, text, await _active_voice_id(slug), slug)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Preview failed: {e}")
    return {"step": step_id, "url": url}


@api.put("/admin/demos/{slug}/tour-lines/{step_id}")
async def update_demo_tour_line(slug: str, step_id: str, payload: TourLineUpdate, _=Depends(get_current_user)):
    return await _save_tour_line(slug, step_id, payload.text)


@api.post("/admin/demos/{slug}/tour-lines/{step_id}/reset")
async def reset_demo_tour_line(slug: str, step_id: str, _=Depends(get_current_user)):
    return await _save_tour_line(slug, step_id)


# ---- Editable demo cards (title / hint / icon per card, per demo) ----
async def _ensure_cards_seeded(slug: str, demo: dict):
    """Legacy veroogle default-card seeding removed. Exchange template manages its own
    cards via explicit admin create. Kept as a no-op so the generic /demos/{slug}/cards
    endpoint keeps working for every template."""
    return


@api.get("/demos/{slug}/cards")
async def list_demo_cards_public(slug: str):
    await _ensure_cards_seeded(slug, await _template_demo(slug))
    docs = await db.demo_tour_cards.find(
        {"slug": slug, "archived": {"$ne": True}},
        {"_id": 0},
    ).sort([("phase", 1), ("position", 1), ("created_at", 1)]).to_list(500)
    return {"count": len(docs), "items": docs}


@api.post("/admin/demos/{slug}/cards")
async def create_demo_card(slug: str, payload: VerooglCardCreate, _=Depends(get_current_user)):
    await _template_demo(slug)
    if payload.phase not in (1, 2, 3, 4, 5, 6):
        raise HTTPException(status_code=400, detail="phase must be 1-6")
    now = datetime.now(timezone.utc).isoformat()
    pos = payload.position
    if pos is None:
        last = await db.demo_tour_cards.find({"slug": slug, "phase": payload.phase, "archived": {"$ne": True}}).sort("position", -1).limit(1).to_list(1)
        pos = (last[0]["position"] + 1) if last else 0
    doc = {
        "id": str(uuid.uuid4()),
        "slug": slug,
        "phase": payload.phase,
        "card_id": (payload.card_id or "").strip() or f"TCUST-{secrets.token_hex(2).upper()}",
        "title": payload.title.strip(),
        "hint": (payload.hint or "").strip(),
        "icon_key": payload.icon_key or "radio",
        "position": pos,
        "archived": False,
        "created_at": now,
        "updated_at": now,
    }
    await db.demo_tour_cards.insert_one({**doc})
    return doc


@api.patch("/admin/demos/{slug}/cards/{card_id}")
async def update_demo_card(slug: str, card_id: str, upd: VerooglCardUpdate, _=Depends(get_current_user)):
    patch = {k: v for k, v in upd.model_dump().items() if v is not None}
    if "phase" in patch and patch["phase"] not in (1, 2, 3, 4, 5, 6):
        raise HTTPException(status_code=400, detail="phase must be 1-6")
    if "title" in patch:
        patch["title"] = patch["title"].strip()
    if "hint" in patch:
        patch["hint"] = patch["hint"].strip()
    patch["updated_at"] = datetime.now(timezone.utc).isoformat()
    r = await db.demo_tour_cards.update_one({"id": card_id, "slug": slug}, {"$set": patch})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Card not found")
    return await db.demo_tour_cards.find_one({"id": card_id}, {"_id": 0})


@api.delete("/admin/demos/{slug}/cards/{card_id}")
async def delete_demo_card(slug: str, card_id: str, _=Depends(get_current_user)):
    r = await db.demo_tour_cards.delete_one({"id": card_id, "slug": slug})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Card not found")
    return {"success": True}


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
    from roles import seed_leadership  # noqa: PLC0415
    await seed_leadership(db)
    # Indexes
    try:
        await db.users.create_index("email", unique=True)
        await db.friction_audits.create_index("id", unique=True)
        await db.friction_audits.create_index("submitted_at")
        await db.previews.create_index("slug", unique=True)
        await db.previews.create_index("id", unique=True)
        await db.payment_transactions.create_index("session_id", unique=True)
        await db.password_reset_tokens.create_index("token", unique=True)
        await db.password_reset_tokens.create_index("expires_at", expireAfterSeconds=0)
        await db.login_attempts.create_index("email", unique=True)
        await db.billing_ledger.create_index("occurred_at")
        await db.billing_ledger.create_index("type")
        await db.sms_dispatch_audit.create_index("at")
        await db.sms_dispatch_audit.create_index("category")
        await db.sms_message_logs.create_index("at")
        await db.sms_message_logs.create_index("category")
        # Finance indexes
        await db.fin_bank_transactions.create_index("external_id", unique=True)
        await db.fin_bank_transactions.create_index("date")
        await db.fin_bank_transactions.create_index("category")
        await db.fin_expenses.create_index("id", unique=True)
        await db.fin_expenses.create_index("status")
        await db.fin_reserve_movements.create_index("source_tx_id")
        await db.fin_reserve_movements.create_index("at")
        await db.fin_distributions.create_index("partner_email")
        # CRM indexes
        await db.crm_contacts.create_index("email", unique=True)
        await db.crm_contacts.create_index("last_activity_at")
        await db.crm_contacts.create_index("stage")
        await db.crm_contacts.create_index("tags")
        await db.crm_timeline_events.create_index([("contact_id", 1), ("at", -1)])
        await db.crm_action_links.create_index("token", unique=True)
        await db.crm_action_links.create_index("contact_id")
        # Documents indexes
        await db.documents.create_index("id", unique=True)
        await db.documents.create_index("contact_id")
        await db.documents.create_index("is_deleted")
        await db.documents.create_index("kind")
    except Exception as e:
        logger.warning(f"Index create warn: {e}")

    # Seed admins — reads ADMIN_EMAIL/ADMIN_PASSWORD (primary) and
    # ADMIN_EMAIL_2..5 / ADMIN_PASSWORD_2..5 / ADMIN_NAME_2..5 for additional admins.
    async def seed_admin(email: str, password: str, name: str, role: str = "staff"):
        email = email.lower()
        existing = await db.users.find_one({"email": email})
        if not existing:
            await db.users.insert_one({
                "id": str(uuid.uuid4()),
                "email": email,
                "password_hash": hash_password(password),
                "name": name,
                "role": role,
                "must_change_password": True,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            logger.info(f"Admin seeded: {email} (role={role})")
            return
        updates = {}
        # Passwords are never overwritten on startup — users manage their own via Change Password / SA reset.
        # Upgrade legacy 'admin' role to intended role (partner or staff)
        if existing.get("role") != role:
            updates["role"] = role
        if updates:
            await db.users.update_one({"email": email}, {"$set": updates})
            logger.info(f"Admin refreshed: {email} (role={role}, changes={list(updates.keys())})")

    # Primary admin (partner) — upgraded to super_admin so the owner can edit
    # inline UI copy anywhere on the platform.
    # One-time owner login move (e.g. william@… -> will.s@…): keeps the same account/history, sets the
    # temporary ADMIN_PASSWORD and forces a password change at first sign-in.
    prev_owner = os.environ.get("ADMIN_EMAIL_PREVIOUS", "").strip().lower()
    if prev_owner and prev_owner != ADMIN_EMAIL and not await db.users.find_one({"email": ADMIN_EMAIL}, {"_id": 1}):
        moved = await db.users.update_one({"email": prev_owner}, {"$set": {
            "email": ADMIN_EMAIL, "password_hash": hash_password(ADMIN_PASSWORD), "must_change_password": True,
            "password_updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "previous_email": prev_owner}})
        if moved.modified_count:
            logger.info(f"Owner login moved {prev_owner} -> {ADMIN_EMAIL}")
    await seed_admin(ADMIN_EMAIL, ADMIN_PASSWORD, os.environ.get("ADMIN_NAME", "William O. Smith"), role="super_admin")
    # Until the owner picks their own password, keep it in sync with the ADMIN_PASSWORD secret and clear any lockout.
    owner = await db.users.find_one({"email": ADMIN_EMAIL}, {"_id": 0, "password_hash": 1, "must_change_password": 1})
    if owner and owner.get("must_change_password") and not verify_password(ADMIN_PASSWORD, owner.get("password_hash", "")):
        await db.users.update_one({"email": ADMIN_EMAIL}, {"$set": {"password_hash": hash_password(ADMIN_PASSWORD)}})
        logger.info(f"Owner temporary password synced from ADMIN_PASSWORD for {ADMIN_EMAIL}")
    await db.login_attempts.delete_one({"email": ADMIN_EMAIL})

    # Additional admins (slots 2..5)
    for i in range(2, 6):
        e = os.environ.get(f"ADMIN_EMAIL_{i}", "").strip()
        p = os.environ.get(f"ADMIN_PASSWORD_{i}", "").strip()
        n = os.environ.get(f"ADMIN_NAME_{i}", "").strip() or f"Admin {i}"
        if e and p:
            await seed_admin(e, p, n)


DEMO_CLICK_SOURCES = {"menu", "hero", "footer"}


class DemoClickIn(BaseModel):
    source: str


@api.post("/track/demo-click")
async def track_demo_click(payload: DemoClickIn, request: Request):
    if payload.source not in DEMO_CLICK_SOURCES:
        raise HTTPException(400, "unknown source")
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()
    now = datetime.now(timezone.utc)
    if await db.demo_clicks.find_one({"ip": ip, "at": {"$gte": now - timedelta(seconds=30)}}):
        return {"ok": True, "counted": False}
    await db.demo_clicks.insert_one({"source": payload.source, "ip": ip, "at": now})
    return {"ok": True}


@api.get("/admin/demo-clicks/stats")
async def demo_click_stats(_=Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    last_start = week_start - timedelta(days=7)
    rows = await db.demo_clicks.aggregate([
        {"$match": {"at": {"$gte": last_start}}},
        {"$group": {"_id": {"week": {"$cond": [{"$gte": ["$at", week_start]}, "this", "last"]}, "source": "$source"}, "n": {"$sum": 1}}},
    ]).to_list(20)
    out = {"this_week": 0, "last_week": 0, "by_source": {k: 0 for k in DEMO_CLICK_SOURCES}}
    for r in rows:
        out[f"{r['_id']['week']}_week"] += r["n"]
        if r["_id"]["week"] == "this":
            out["by_source"][r["_id"]["source"]] += r["n"]
    return out


@app.on_event("shutdown")
async def shutdown():
    client.close()


# ============================================================
# APP WIRING
# ============================================================
# Mount finance router into the /api prefix
from finance import build_finance_router
api.include_router(build_finance_router(
    db=db,
    get_current_user=get_current_user,
    require_partner=require_partner,
    send_email_safe=send_email_safe,
    admin_alert_emails=ADMIN_ALERT_EMAILS,
    send_admin_sms_alert=send_admin_sms_alert,
))

# Mount CRM router (admin + public sub-routers)
from crm import build_crm_router, build_response_router, log_timeline_event
_crm_admin, _crm_public = build_crm_router(
    db=db, get_current_user=get_current_user, sms_engine=sms_engine, send_email_safe=send_email_safe,
)
_resp_admin, _resp_public = build_response_router(
    db=db, get_current_user=get_current_user, sms_engine=sms_engine, send_email_safe=send_email_safe,
)
@api.get("/desk/metrics")
async def desk_metrics(user=Depends(get_current_user)):
    """Card counters for a partner on the desk — only their assigned residents and their own paperwork, never program-wide totals."""
    if user.get("role") != "partner_user":
        raise HTTPException(status_code=403, detail="Only for partner accounts")
    ids = user.get("allowed_resident_ids") or []
    pid = user.get("partner_id")
    active = await db.re_residents.count_documents({"id": {"$in": ids}, "status": "active"})
    docs = await db.re_documents.count_documents({"resident_id": {"$in": ids}, "archived": {"$ne": True}})
    sign = await db.doc_requests.count_documents({"status": "pending", "$or": [{"person_id": {"$in": ids + [pid, user["id"]]}}]})
    intakes = await db.re_intake.count_documents({"resident_id": {"$in": ids}, "status": {"$ne": "submitted"}})
    events = await db.sch_events.count_documents({"$or": [{"assigned_resident_ids": {"$in": ids}}, {"partner_id": pid}], "start_time": {"$gte": datetime.now(timezone.utc).isoformat()}})
    m = {"cap_00": f"{active} ASSIGNED", "cap_re_intake": f"{intakes} OPEN", "cap_doc_center": f"{sign} WAITING TO SIGN", "cap_re_docs": f"{docs} FILES",
         "cap_sch_01": f"{events} UPCOMING"}
    return {"metrics": {k: {"metric": v, "is_live": True} for k, v in m.items()}}


api.include_router(_crm_admin)      # /api/crm/*
api.include_router(_crm_public)     # /api/public/c/*
api.include_router(_resp_admin)     # /api/crm/response-links + /api/crm/quick-responses
api.include_router(_resp_public)    # /api/public/r/*

from share_links import build_share_router
from ops_forms import build_ops_router
from messaging import build_messaging_router
api.include_router(build_messaging_router(db=db, get_current_user=get_current_user, sms_engine=sms_engine, send_email=send_email_safe, normalize_e164=normalize_e164))  # /api/admin/messages/*
api.include_router(build_ops_router(db=db, get_current_user=get_current_user))  # /api/admin/ops/*
from cutover import build as build_cutover  # noqa: E402
api.include_router(build_cutover(db, get_current_user))  # /api/fin/cutover/*
from closeout import build as build_closeout  # noqa: E402
api.include_router(build_closeout(db, get_current_user))  # /api/fin/closeout/*
from finance_engine.cash_ledger import build as build_cash  # noqa: E402
from finance_engine.bank_report import build as build_bank_report  # noqa: E402
api.include_router(build_bank_report(db, get_current_user))  # /api/fin/bank-report/pdf
from finance_engine.spend_report import build as build_spend_report  # noqa: E402
api.include_router(build_spend_report(db, get_current_user))  # /api/fin/spend-report/*
api.include_router(build_cash(db, get_current_user))  # /api/fin/cash/*
from finance_engine.cash_batches import build as build_cash_batches  # noqa: E402
api.include_router(build_cash_batches(db, get_current_user))  # /api/fin/cash/batches (reimbursement checks)
from recurring import build as build_recurring  # noqa: E402
api.include_router(build_recurring(db, get_current_user))  # /api/fin/recurring/*
from debt_balances import build as build_debt_balances  # noqa: E402
api.include_router(build_debt_balances(db, get_current_user))  # /api/fin/recurring/debt (Bills board balances)
api.include_router(build_share_router(db=db, get_current_user=get_current_user))  # /api/admin/share-links + /api/share/*

# Mount Documents router (file upload + object storage) — init storage once on load
from documents import build_documents_router, init_storage as _init_storage
try:
    _init_storage()
except Exception as _e:  # noqa: BLE001
    logger.warning(f"[storage] init at boot failed (will retry on first upload): {_e}")
api.include_router(build_documents_router(
    db=db, get_current_user=get_current_user, log_timeline_event=log_timeline_event,
))

from archive_center import build as build_archive_center  # noqa: E402
from pin_auth import build as build_pin_auth  # noqa: E402
pin_auth_router = build_pin_auth(db, create_access_token, _user_public, hash_password, verify_password, send_email_safe, sms_engine)
api.include_router(pin_auth_router)  # /api/auth/sign-in, /api/auth/pin-code/*
from roles import build as build_roles  # noqa: E402
from people_moves import build as build_people_moves  # noqa: E402
api.include_router(build_people_moves(db, get_current_user, hash_password))  # /api/people


@app.on_event("startup")
async def _retire_past_moves():
    from people_moves import retire_past_moves  # noqa: PLC0415
    n = await retire_past_moves(db)
    if n:
        logger.info("people moves: retired %s old records left active by earlier moves", n)
api.include_router(build_roles(db, require_super_admin))  # /api/roles
from roles import build_desk as build_partner_desk  # noqa: E402
api.include_router(build_partner_desk(db, create_access_token, _user_public, require_super_admin))
from partner_engine.welcome import build as build_partner_welcome  # noqa: E402
api.include_router(build_partner_welcome(db, get_current_user))  # /api/partner-welcome
api.include_router(build_archive_center(db, get_current_user))  # /api/archive/*
from fix_help import build as build_fix_help  # noqa: E402
api.include_router(build_fix_help(db, get_current_user))  # /api/fix/explain
from problems import build as build_problems  # noqa: E402
api.include_router(build_problems(db, get_current_user))  # /api/problems
from card_layouts import build as build_card_layouts  # noqa: E402
api.include_router(build_card_layouts(db, get_current_user))  # /api/card-layouts
from ally import build as build_ally  # noqa: E402
api.include_router(build_ally(db, get_current_user))  # /api/ally
from grants_kpis import build as build_grants  # noqa: E402
api.include_router(build_grants(db, get_current_user))  # /api/grants
from desk_pulse import build as build_desk_pulse  # noqa: E402
api.include_router(build_desk_pulse(db, get_current_user))  # /api/desk/pulse
from user_prefs import build as build_user_prefs  # noqa: E402
api.include_router(build_user_prefs(db, get_current_user))  # /api/me/prefs
from sms_panel import build as build_sms_panel  # noqa: E402
api.include_router(build_sms_panel(db, get_current_user, sms_engine))  # /api/sms
from data_sync import build as build_data_sync  # noqa: E402
api.include_router(build_data_sync(db, require_super_admin))  # /api/admin/data-sync


@app.on_event("startup")
async def _people_sync():
    from people_sync import grant_new_actions, grant_ssn_dob, sync_partner_logins  # noqa: PLC0415
    logger.info("People sync: %s partner logins added to the People board", await sync_partner_logins(db))
    logger.info("Action checkboxes: %s people kept their check-in access", await grant_new_actions(db))
    logger.info("Date of birth & SSN checkbox: given to %s PMC lead records", await grant_ssn_dob(db))


@app.on_event("startup")
async def _mirror_catch_up():
    from data_sync import catch_up  # noqa: PLC0415
    asyncio.get_event_loop().create_task(catch_up(db))
from platform_settings import build as build_platform_settings, seed as seed_platform_settings  # noqa: E402
api.include_router(build_platform_settings(db, get_current_user))  # /api/platform-settings

# Mount Dynamic Engine (layout config + label overrides — Phases 2 & 3)
from dynamic_engine import build_dynamic_engine_router
_de_public, _de_admin = build_dynamic_engine_router(
    db=db, get_current_user=get_current_user, require_partner=require_partner,
)
api.include_router(_de_public)   # /api/labels
api.include_router(_de_admin)    # /api/admin/layout/* + /api/admin/labels

# Mount The Exchange Alliance OS (NDS-1 — schema-driven 4-tier universal layout)
from nex_os import build_nex_os_router, ensure_nex_os_schema
_os_public, _os_admin = build_nex_os_router(
    db=db, get_current_user=get_current_user, require_partner=require_partner,
)
api.include_router(_os_public)   # /api/nex-os/*
api.include_router(_os_admin)    # /api/admin/nex-os/*

# Mount ROI dashboard — Super-Admin-only credit analytics + P/L tracker
from roi import build_roi_router
api.include_router(build_roi_router(db=db, get_current_user=get_current_user))  # /api/admin/roi/*
from db_manager import build_db_router
api.include_router(build_db_router(db=db, get_current_user=get_current_user))   # /api/admin/db/*
from sms_engine import is_valid_e164
from data_import import build as build_snapshot_router  # noqa: E402
api.include_router(build_snapshot_router(db, get_current_user))  # /api/admin/snapshot
from console_admin import build as build_console_router
api.include_router(build_console_router(db, get_current_user, hash_password, lambda raw: (lambda e: e if e and is_valid_e164(e) else None)(normalize_e164(raw)), ADMIN_EMAIL.lower(), send_email_safe))  # /api/console/*
from people_engine import build as build_people_router  # noqa: E402
api.include_router(build_people_router(db, get_current_user, ADMIN_EMAIL.lower()))  # /api/people/* (staff, partner, vendor profiles)
from login_pin import build as build_login_pin_router  # noqa: E402
_login_pin_router = build_login_pin_router(db, get_current_user, hash_password, ADMIN_EMAIL.lower(), sms_engine)
api.include_router(_login_pin_router)  # /api/accounts/login-pin
from vendor_portal import build as build_vendor_router, startup as _cv_startup  # noqa: E402
from vendor_portal import staff_guard as _cv_staff  # noqa: E402
from vendor_timesheets import build as build_timesheets, startup as _ts_startup  # noqa: E402
# Timesheets first: vendor_portal's /cv/admin/{kind}/{sid}/review would otherwise swallow /cv/admin/timesheets/{id}/review
api.include_router(build_timesheets(db, _cv_staff(get_current_user)))
from login_as import build as build_login_as, startup as _las_startup  # noqa: E402
api.include_router(build_login_as(db, get_current_user))  # /api/access/login-as/*  # /api/cv/portal/timesheets · /api/cv/admin/timesheets
api.include_router(build_vendor_router(db, get_current_user, sms_engine, _login_pin_router))  # /api/cv/*
from presence import build as build_presence, startup as _presence_startup  # noqa: E402
api.include_router(build_presence(db, get_current_user, require_super_admin))  # /api/presence
from memo_assist import build as build_memo_assist  # noqa: E402
api.include_router(build_memo_assist(db, get_current_user))  # /api/memo-assist
from forecast import build as build_forecast  # noqa: E402
api.include_router(build_forecast(db, get_current_user))  # /api/forecast

# Super-Admin inline content editing (public reads · SA writes)
from content_labels import build_content_router
api.include_router(build_content_router(db=db, require_role=require_role))  # /api/content/labels/*

# Resident Engine — clean 7-collection architecture (re_* collections, /api/re/*)
from resident_engine import build_resident_engine, startup as _re_startup
async def _incident_sms(phone: str, body: str, uid: str) -> dict:
    return await sms_engine.send(recipient_phone=phone, recipient_name=None, recipient_user_id=uid, recipient_kind="admin",
                                 message_body=body, category="incident", sms_alerts_enabled=True)

for _re_router in build_resident_engine(db, get_current_user, _incident_sms):
    api.include_router(_re_router)
from partner_engine import questionnaire as _par_q  # noqa: E402


async def _consent_sms(phone: str, body: str, qid: str) -> dict:
    return await sms_engine.send(recipient_phone=normalize_e164(phone), recipient_name=None, recipient_user_id=None, recipient_kind="applicant",
                                 message_body=body, category="consent", related_entity={"type": "questionnaire", "id": qid}, sms_alerts_enabled=True)
api.include_router(_par_q.build(db, get_current_user, _consent_sms))  # /api/par/questionnaires, /api/consent/{token}
from partner_engine import prospect_welcome as _par_pw  # noqa: E402
api.include_router(_par_pw.build(db, get_current_user, _consent_sms))  # /api/prospect-welcome
from resident_engine import lifepass_pin as _lp_pin  # noqa: E402
api.include_router(_lp_pin.build(db, get_current_user, hash_password, verify_password, create_access_token, _user_public, _incident_sms))  # /api/lp/auth/login-pin

@app.on_event("startup")
async def _resident_engine_startup():
    await _re_startup(db)
    await _cv_startup(db)
    await _ts_startup(db)
    await _las_startup(db)
    await _presence_startup(db)
    from finance_engine.paychecks_owed import link_invoice_paychecks  # noqa: PLC0415
    await link_invoice_paychecks(db)
    from finance_engine.invoice_pc_sync import floor_fix_long  # noqa: PLC0415
    await floor_fix_long(db)
    await seed_platform_settings(db)

# Finance Engine — clean fin_* collections (/api/fin/*)
from finance_engine import build_finance_engine, startup as _fin_startup
for _fin_router in build_finance_engine(db, get_current_user):
    api.include_router(_fin_router)

# Partner Engine — par_* collections (/api/par/*), separate partner auth
from partner_engine import build_partner_engine, startup as _par_startup
for _par_router in build_partner_engine(db, get_current_user, send_email_safe):
    api.include_router(_par_router)
from partner_engine import memos as _par_memos  # noqa: E402


async def _par_memo_sms(phone: str, body: str, uid: str) -> dict:
    return await sms_engine.send(recipient_phone=normalize_e164(phone), recipient_name=None, recipient_user_id=uid, recipient_kind="partner",
                                 message_body=body, category="partner_memo", related_entity={"type": "partner_memo"}, sms_alerts_enabled=True)
api.include_router(_par_memos.build(db, get_current_user, _par_memo_sms, send_admin_sms_alert))  # /api/par/memos


@app.on_event("startup")
async def _test_accounts_startup():
    import asyncio as _aio  # noqa: PLC0415
    import test_accounts as _ta  # noqa: PLC0415
    await _ta.refresh(db)
    await db._raw.re_residents.create_index("is_test")
    _aio.get_event_loop().create_task(_ta.refresher(db))


from test_accounts_api import build as _build_test_accounts  # noqa: E402
api.include_router(_build_test_accounts(db, get_current_user))  # /api/re/test-accounts
from dupes import build as _build_dupes  # noqa: E402
api.include_router(_build_dupes(db, get_current_user))  # /api/dupes
from access_matrix import build as _build_access_matrix, run_migration as _run_access_migration, run_one_source as _run_one_source  # noqa: E402
api.include_router(_build_access_matrix(db, get_current_user))  # /api/access
from media_voices import build as _build_media_voices  # noqa: E402
api.include_router(_build_media_voices(db, get_current_user))  # /api/sa/media-voices, /api/public/commercial


@app.on_event("startup")
async def _commercial_remix():
    from media_voices import remix_if_stale  # noqa: PLC0415
    await remix_if_stale(db)


@app.on_event("startup")
async def _access_matrix_startup():
    await _run_access_migration(db)
    await _run_one_source(db)
    from rebrand_pact import startup as _pact_startup  # noqa: PLC0415
    await _pact_startup(db)
    # Andrew McDonald signs in as staff only — PMC partner record stays (distribution split), partner sign-in removed.
    if not await db.migrations.find_one({"id": "andrew_staff_only_2026_10"}):
        pids = await db.par_partners.distinct("id", {"email": "andrew.m@theexchangealliance.com"})
        await db.par_partners.update_many({"id": {"$in": pids}}, {"$set": {"desk_login": False}})
        await db.users.update_many({"role": "partner_user", "$or": [{"partner_id": {"$in": pids}}, {"name": {"$regex": "^Andrew (T\\. )?McDonald", "$options": "i"}}]},
                                   {"$set": {"status": "disabled", "disabled_reason": "Partner sign-in removed — uses staff sign-in", "disabled_at": datetime.now(timezone.utc).isoformat()}})
        await db.migrations.insert_one({"id": "andrew_staff_only_2026_10", "at": datetime.now(timezone.utc).isoformat()})


from resident_contacts import build as _build_resident_contacts  # noqa: E402
api.include_router(_build_resident_contacts(db, get_current_user))  # /api/re/contacts


@app.on_event("startup")
async def _par_memos_startup():
    await _par_memos.startup(db)
    await _pay_source.startup(db)
    from finance_engine.cash_ledger import startup as _cash_startup  # noqa: PLC0415
    await _cash_startup(db)
    from problems_obsolete import startup as _pob_startup  # noqa: PLC0415
    await _pob_startup(db)


from finance_engine import pay_source as _pay_source  # noqa: E402


async def _pay_source_sms(phone: str, name: str, rid: str, body: str, actor_email) -> dict:
    return await sms_engine.send(recipient_phone=normalize_e164(phone), recipient_name=name, recipient_user_id=rid, recipient_kind="resident",
                                 message_body=body, category="paycheck_reminder", related_entity={"type": "pay_source", "id": rid}, actor_email=actor_email)
api.include_router(_pay_source.build(db, get_current_user, _pay_source_sms))  # /api/fin/pay-source

# Central Scheduler — sch_* collections (/api/sch/*)
from sch_engine import build_sch_portals, build_sch_router, startup as _sch_startup
from sch_engine.grid import build as _build_sch_grid  # noqa: E402
from partner_engine import auth as _par_auth_mod
api.include_router(build_sch_router(db, get_current_user))
from sch_engine.comm import build_comm as _build_sch_comm  # noqa: E402
api.include_router(_build_sch_comm(db, get_current_user, send_email_safe))  # /api/sch/comm/*
from sch_engine.dispatch import build as _build_dispatch  # noqa: E402
from documents import put_object as _dp_put, get_object as _dp_get  # noqa: E402
api.include_router(_build_dispatch(db, get_current_user, _dp_put, _dp_get))  # /api/sch/dispatch/*
from sch_engine.comm_notes import build as _build_comm_notes  # noqa: E402
api.include_router(_build_comm_notes(db, get_current_user, _dp_put, _dp_get))  # /api/sch/comm/notes/* (Smart Dispatch drafts)
from sch_engine.transport import build as _build_transport, build_portal as _build_transport_portal  # noqa: E402
api.include_router(_build_transport(db, get_current_user))  # /api/sch/transport/*
api.include_router(_build_transport_portal(db))  # /api/sch/portal/transport (resident token)
api.include_router(_build_sch_grid(db, get_current_user))  # /api/sch/residents-picker, /api/sch/resident-grid
api.include_router(build_sch_portals(db, _par_auth_mod.build_dependency(db), send_email_safe))

@app.on_event("startup")
async def _sch_engine_startup():
    await _sch_startup(db)

# Public marketing site ported from the legacy TEA platform (/api/site/*)
from public_site import build as build_public_site, startup as _site_startup
from documents import put_object as _site_put_object
api.include_router(build_public_site(db, send_email_safe, lambda raw: (lambda e: e if e and is_valid_e164(e) else None)(normalize_e164(raw)),
                                     _site_put_object, (os.environ.get("ADMIN_ALERT_EMAILS") or "").split(",")[0].strip()))

from site_staff import build as build_site_staff, startup as _site_staff_startup
from documents import get_object as _site_get_object
for _ss in build_site_staff(db, get_current_user, _site_put_object, _site_get_object):
    api.include_router(_ss)

@app.on_event("startup")
async def _public_site_startup():
    await _site_startup(db)
    await _site_staff_startup(db)

# Document Engine — doc_* collections (/api/doc/*)
from doc_engine import build_doc_engine, startup as _doc_startup
for _doc_router in build_doc_engine(db, get_current_user, send_email_safe):
    api.include_router(_doc_router)

@app.on_event("startup")
async def _doc_engine_startup():
    await _doc_startup(db)

@app.on_event("startup")
async def _partner_engine_startup():
    await _par_startup(db)

@app.on_event("startup")
async def _finance_engine_startup():
    await _fin_startup(db)

@app.on_event("startup")
async def _sandbox_startup():
    try:
        await seed_client_demos()
    except Exception as e:
        logger.warning(f"client demo seed failed: {e}")



@app.on_event("startup")
async def _nex_os_seed():
    await ensure_nex_os_schema(db)


@app.on_event("startup")
async def _global_category_mapping_migration():
    """Run the Global Category Mapping migration once on every boot.
    Idempotent — noop when there are no legacy rows left."""
    from finance import migrate_legacy_expense_categories
    result = await migrate_legacy_expense_categories(db)
    if result.get("migrated"):
        logger.info(f"[migration] Expense category mapping: {result['migrated']} row(s) folded into 3 canonical buckets")

app.include_router(api)

# ─── Static assets: pre-rendered ElevenLabs narration MP3s + any other
# built-ahead-of-time demo audio.  Served under /static so the frontend
# can pull them with a plain <audio src="…"> tag.
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse as _FileResponse


# Pre-attenuated copies of music/fx files — iOS ignores audio.volume, so the mix level is baked into the file.
@app.get("/api/audio-mix/{pct}/{filename}")
async def audio_mix(pct: int, filename: str):
    if not 1 <= pct <= 100 or "/" in filename or ".." in filename or not filename.endswith(".mp3"):
        raise HTTPException(status_code=400, detail="Bad mix request")
    src = _STATIC_DIR / "audio" / filename
    if not src.exists():
        raise HTTPException(status_code=404, detail="Audio not found")
    out = await _ensure_mix(pct, src)
    if not out:
        raise HTTPException(status_code=500, detail="Mix failed")
    return _FileResponse(out, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=31536000"})


async def _ensure_mix(pct: int, src):
    import subprocess
    import imageio_ffmpeg
    filename = src.name
    out_dir = _STATIC_DIR / "audio" / "mix"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{pct}-{int(src.stat().st_mtime)}-{filename}"
    if not out.exists():
        tmp = out.with_suffix(".tmp.mp3")
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(src),
               "-filter:a", f"volume={pct / 100:.2f}", "-codec:a", "libmp3lame", "-b:a", "128k", str(tmp)]
        proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True)
        if proc.returncode != 0:
            return None
        tmp.replace(out)
    return out


# Mix levels used by the demo players (see frontend lib/audioPool mixUrl callers).
_MIX_LEVELS = {"intro-swell": (55,), "outro-swell": (50, 60), "bed": (14, 18), "swoosh": (45,)}


@app.on_event("startup")
async def _warm_audio_mixes():
    async def run():
        for src in sorted((_STATIC_DIR / "audio").glob("*.mp3")):
            for key, levels in _MIX_LEVELS.items():
                if key in src.name:
                    for pct in levels:
                        try:
                            await _ensure_mix(pct, src)
                        except Exception as e:  # noqa: BLE001
                            logger.warning(f"[audio-mix] warm {src.name}@{pct} failed: {e}")
    asyncio.create_task(run())


import pathlib as _pl
_STATIC_DIR = _pl.Path(__file__).parent / "static"
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
(_STATIC_DIR / "audio").mkdir(parents=True, exist_ok=True)
app.mount("/api/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

@app.middleware("http")
async def _portal_staff_audit(request, call_next):
    """Staff working inside a resident's portal: every change is logged as theirs."""
    from resident_engine.portal import ACTING  # noqa: PLC0415
    holder = {}
    tok = ACTING.set(holder)
    try:
        response = await call_next(request)
    finally:
        ACTING.reset(tok)
    from login_as import audit_write  # noqa: PLC0415
    await audit_write(db, request, response.status_code)
    if holder.get("staff") and request.method not in ("GET", "HEAD", "OPTIONS"):
        await db.re_portal_staff_actions.insert_one({"id": str(uuid.uuid4()), "resident_id": holder["resident_id"], "staff": holder["staff"],
                                                     "method": request.method, "path": request.url.path, "status_code": response.status_code,
                                                     "at": datetime.now(timezone.utc).isoformat()})
    return response


app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
