"""Document Engine shared constants, org identity, PMC gate and history helpers."""
from fastapi import HTTPException

from finance_engine.common import actor, history_entry, new_id, now  # noqa: F401

ENGINE = "Document Engine"
C = {n: f"doc_{n}" for n in ("templates", "documents", "assignments", "signatures", "config")}

DEFAULT_TYPES = ["MOU", "Program Agreement", "Intake Summary", "Reference Letter", "Progress Report", "Case Summary",
                 "Incident Summary", "Judicial Proposal", "Financial Agreement", "Offer Letter", "Public Notice", "Other"]
FIELD_TYPES = ("text", "textarea", "number", "date", "email", "phone", "money")
TOKEN_HOURS = 72

ORG = {
    "name": "The Exchange Alliance (TEA)",
    "classification": "South Carolina Public Benefit Non-Profit Corporation, 501(c)(3) Tax-Exempt",
    "tagline": "Serving the Last, the Least, and the Lost. His Mission His Mandate.",
    "tagline_2": "One Life. One Path. One Proven Result.",
    "principal_office": "7433 Springside Drive, Myrtle Beach, SC 29588",
    "executive_office": "215 First Avenue South, North Myrtle Beach, SC 29582",
    "county": "Horry County, South Carolina",
    "bank": "First Reliance Bank",
}
LEADERSHIP = [
    "William (Will) Oscar Smith: Executive Director / President, Senior PMC Lead",
    "Heather Alexander: Vice President, Clinical Oversight and Wellness PMC Lead",
    "Andrew T. McDonald, J.D.: Secretary / Treasurer, Legal Advocacy and Empowerment PMC Lead",
]
PROGRAM_RULES = [
    "Program Fee: $300 flat weekly, split $175 Rent plus $125 PACT Fee",
    "Earnings Cap: $500 weekly; anything above auto-diverts to resident savings",
    "C2C Initiative: post-graduate step-down and career transition track",
    "100-Point Demerit System, One-Hour Rule, 6-to-10 Immersion Protocol",
]
PARTNERS = ["Christian Recovery Centers Inc. (CRCI)", "The Learning Institute for Empowerment LLC (LIFE LLC)",
            "Alexander Insurance Associates", "The Center", "The Life Foundation"]


def is_sa(user: dict) -> bool:
    return user.get("role") == "super_admin"


def is_pmc(user: dict) -> bool:
    return is_sa(user) or "pmc" in (user.get("staff_permissions") or [])


def require_pmc(user: dict, what: str = "do that") -> None:
    if not is_pmc(user) and not user.get("card_grant"):
        raise HTTPException(status_code=403, detail=f"Only a PMC lead or Super Admin can {what}")


def require_sa(user: dict, what: str = "do that") -> None:
    if not is_sa(user) and not user.get("card_grant"):
        raise HTTPException(status_code=403, detail=f"Only a Super Admin can {what}")


def require_reason(reason: str) -> str:
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="A reason is required")
    return reason


async def get_or_404(db, coll: str, rid: str, what: str) -> dict:
    doc = await db[C[coll]].find_one({"id": rid}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail=f"{what} not found")
    return doc


async def transition(db, coll: str, rec: dict, to_status: str, user, note: str = "", extra: dict = None) -> dict:
    """Set status (+extra fields) and append a history entry in one write."""
    patch = {"status": to_status, "updated_at": now(), **(extra or {})}
    await db[C[coll]].update_one({"id": rec["id"]}, {"$set": patch, "$push": {
        "history": history_entry(user, rec.get("status"), to_status, note)}})
    return await db[C[coll]].find_one({"id": rec["id"]}, {"_id": 0})


def brand_email(inner: str, origin: str = "") -> str:
    """Wrap email body with the TEA seal (loaded from the app's public /brand path) and footer."""
    logo = (f'<img src="{origin.rstrip("/")}/brand/tea-logo-128.png" width="72" height="72" alt="The Exchange Alliance" '
            'style="display:block;margin:0 auto 12px;border:0;border-radius:50%">') if origin else ""
    return ('<div style="background:#f4f1ea;padding:24px 12px;font-family:Arial,Helvetica,sans-serif">'
            '<div style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:10px;padding:28px 28px 20px;'
            'border-top:4px solid #B08D3C;color:#1b2433;font-size:15px;line-height:1.55">'
            f'<div style="text-align:center">{logo}<div style="font-weight:700;letter-spacing:.06em;color:#0B1F3A;'
            f'font-size:13px">THE EXCHANGE ALLIANCE</div><div style="color:#B08D3C;font-size:12px;font-style:italic;'
            f'margin:2px 0 18px">{ORG["tagline_2"]}</div></div>{inner}'
            f'<div style="border-top:1px solid #eee;margin-top:22px;padding-top:10px;color:#888;font-size:11px;'
            f'text-align:center">{ORG["name"]} · {ORG["executive_office"]}</div></div></div>')
