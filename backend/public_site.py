"""Public marketing site API (/api/site/*) backing the pages ported from the legacy TEA site.
Static content is seeded from the legacy platform's public responses; every form writes to this database."""
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import stripe
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

SEED_DIR = Path(__file__).parent / "public_site_seed"
SEEDS = ("intake_schema", "labor_config", "roadmap", "life_config", "life_leadership", "life_services",
         "impact_all", "impact_30d", "campaign_goal")
DONATION_TIERS = {"spark": (50, "The Spark — one night of stability"),
                  "anchor": (150, "The Anchor — one week of case management"),
                  "career": (500, "The Career — one industry certification")}
UPLOAD_TYPES = {"application/pdf", "application/msword", "image/png", "image/jpeg",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Inquiry(BaseModel):
    model_config = {"extra": "allow"}
    name: Optional[str] = None
    email: str
    inquiry_type: Optional[str] = None
    message: Optional[str] = None


class Newsletter(BaseModel):
    email: str


class LaborLead(BaseModel):
    business_name: str
    contact_name: str
    email: str
    phone: Optional[str] = None
    tier_id: str
    hours_per_week: float
    workers: int
    duration_weeks: int
    start_date: Optional[str] = None
    project_scope: Optional[str] = None
    referrer: Optional[str] = None


class IntakeSubmission(BaseModel):
    data: dict


class BaaRequest(BaseModel):
    model_config = {"extra": "allow"}
    organization_name: str
    contact_name: str
    contact_email: str


class SmsOptIn(BaseModel):
    full_name: str
    phone: str
    relationship: Optional[str] = ""
    consent: bool
    consent_text_version: str = "v1"
    hp: Optional[str] = ""


class PartnershipLead(BaseModel):
    model_config = {"extra": "allow"}
    organization: str
    contact_name: str
    email: str
    hp: Optional[str] = ""


class DonateIn(BaseModel):
    tier_id: str
    origin_url: str


def _email_ok(e: str) -> str:
    e = (e or "").strip().lower()
    if "@" not in e or "." not in e.split("@")[-1]:
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    return e


async def startup(db) -> None:
    for name in SEEDS:
        if not await db.site_content.find_one({"key": name}, {"_id": 1}):
            await db.site_content.insert_one({"key": name, "value": json.loads((SEED_DIR / f"{name}.json").read_text()),
                                              "source": "legacy exchange-landing snapshot", "seeded_at": now()})


def build(db, send_email, normalize_phone, put_object, owner_email: str) -> APIRouter:
    r = APIRouter(prefix="/site", tags=["public-site"])

    async def content(key: str) -> dict:
        doc = await db.site_content.find_one({"key": key}, {"_id": 0, "value": 1})
        if not doc:
            raise HTTPException(status_code=404, detail="Not found")
        return doc["value"]

    async def save(coll: str, doc: dict, alert: Optional[str] = None) -> dict:
        doc = {"id": str(uuid.uuid4()), "created_at": now(), "status": "new", **doc}
        await db[coll].insert_one(dict(doc))
        if alert and owner_email:
            rows = "".join(f"<tr><td><b>{k}</b></td><td>{v}</td></tr>" for k, v in doc.items() if k not in ("id",))
            await send_email(owner_email, alert, f"<p>{alert}</p><table>{rows}</table>")
        return doc

    # ---------- live data ----------
    async def live_residents() -> tuple:
        active = await db.re_residents.count_documents({"status": "active"})
        beds = 0
        async for p in db.re_properties.find({}, {"_id": 0, "rooms": 1}):
            beds += sum(len(rm.get("beds") or []) for rm in p.get("rooms") or [])
        return active, beds

    @r.get("/v1/public/community-impact")
    async def community_impact(window: str = "all"):
        data = dict(await content("impact_30d" if window == "30d" else "impact_all"))
        active, beds = await live_residents()
        data["residents_housed"] = {"active": active, "capacity": beds}
        data["workforce_pipeline"] = {"active_pipeline": active}
        w = dict(data.get("ucms_wireframe") or {})
        w.update(active_residents=active, bed_capacity=beds, occupancy_pct=round(active * 100 / beds) if beds else 0)
        data.update(ucms_wireframe=w, as_of=now(), cached=False)
        return data

    @r.get("/v1/public/roadmap")
    async def roadmap():
        return await content("roadmap")

    @r.get("/v1/public/campaign-goal")
    async def campaign_goal():
        goal = dict(await content("campaign_goal"))
        paid = [d async for d in db.site_donations.find({"status": "paid"}, {"_id": 0, "amount": 1})]
        gifts = [g async for g in db.site_gifts.find({"deleted": {"$ne": True}}, {"_id": 0, "amount": 1})]
        raised = goal.get("raised_dollars", 0) + sum(d["amount"] for d in paid) + round(sum(g["amount"] for g in gifts))
        goal.update(raised_dollars=raised, pct=round(raised * 100 / goal["goal_dollars"]) if goal.get("goal_dollars") else 0,
                    as_of=now())
        return goal

    @r.get("/public/events")
    async def events():
        rows = await db.site_events.find({"published": True}, {"_id": 0}).sort("starts_at", 1).to_list(200)
        return {"events": rows}

    @r.get("/public/events/summary")
    async def events_summary():
        upcoming = await db.site_events.find({"published": True, "starts_at": {"$gte": now()}}, {"_id": 0, "starts_at": 1}
                                             ).sort("starts_at", 1).to_list(200)
        return {"count": len(upcoming), "next_event_at": upcoming[0]["starts_at"] if upcoming else None}

    @r.get("/supporters")
    async def supporters():
        cats = [{"key": "sponsors", "label": "Sponsors"}, {"key": "donors", "label": "Donors"},
                {"key": "supporters", "label": "Supporters"}, {"key": "residents_staff", "label": "Residents & Staff"}]
        rows = await db.site_supporters.find({"published": True}, {"_id": 0}).sort("display_order", 1).to_list(500)
        grouped = {c["key"]: [x for x in rows if x.get("category") == c["key"]] for c in cats}
        return {"categories": cats, "grouped": grouped, "count": len(rows)}

    # ---------- forms ----------
    @r.post("/newsletter")
    async def newsletter(body: Newsletter):
        email = _email_ok(body.email)
        if await db.site_newsletter.find_one({"email": email}, {"_id": 1}):
            return {"ok": True, "already_subscribed": True}
        await save("site_newsletter", {"email": email})
        return {"ok": True, "already_subscribed": False}

    @r.post("/inquiries")
    async def inquiries(body: Inquiry):
        data = body.model_dump()
        data["email"] = _email_ok(body.email)
        doc = await save("site_inquiries", data, f"New website inquiry ({body.inquiry_type or 'general'})")
        return {"ok": True, "id": doc["id"]}

    @r.get("/v1/public/labor-config")
    async def labor_config():
        return await content("labor_config")

    @r.post("/v1/public/labor-leads")
    async def labor_leads(body: LaborLead):
        cfg = await content("labor_config")
        tier = next((t for t in cfg["tiers"] if t["id"] == body.tier_id), None)
        if not tier:
            raise HTTPException(status_code=422, detail="Unknown labor tier")
        hours = body.hours_per_week * body.workers * body.duration_weeks
        est = {"total_hours": hours, "tea_cost": round(hours * tier["tea_rate"], 2),
               "market_cost": round(hours * tier["market_rate"] * cfg.get("employer_overhead_multiplier", 1), 2)}
        est["savings"] = round(est["market_cost"] - est["tea_cost"], 2)
        doc = await save("site_labor_leads", {**body.model_dump(), "email": _email_ok(body.email), "estimate": est},
                         f"New labor calculator lead · {body.business_name}")
        return {"ok": True, "id": doc["id"], "estimate": est}

    @r.get("/v1/public/intake-schema")
    async def intake_schema():
        return await content("intake_schema")

    @r.post("/v1/public/intake-submissions")
    async def intake_submissions(body: IntakeSubmission):
        schema = await content("intake_schema")
        missing = [f["label"] for s in schema["steps"] for f in s["fields"]
                   if f.get("required") and not str(body.data.get(f["id"], "")).strip()]
        if missing:
            raise HTTPException(status_code=422, detail=f"Please complete: {', '.join(missing)}")
        doc = await save("site_intake_submissions", {"data": body.data, "email": _email_ok(body.data.get("email", ""))},
                         "New public intake submission")
        return {"ok": True, "id": doc["id"], "submitted_at": doc["created_at"]}

    @r.post("/legal/baa-request")
    async def baa_request(body: BaaRequest):
        doc = await save("site_baa_requests", {**body.model_dump(), "contact_email": _email_ok(body.contact_email)},
                         f"New BAA request · {body.organization_name}")
        return {"ok": True, "request_id": doc["id"]}

    @r.post("/sms/opt-in")
    async def sms_opt_in(body: SmsOptIn):
        if body.hp:
            return {"ok": True}
        if not body.consent:
            raise HTTPException(status_code=422, detail="Consent is required to subscribe.")
        phone = normalize_phone(body.phone)
        if not phone:
            raise HTTPException(status_code=422, detail="Please enter a valid U.S. mobile number.")
        await save("site_sms_optins", {"full_name": body.full_name.strip(), "phone": phone,
                                       "relationship": body.relationship, "consent": True,
                                       "consent_text_version": body.consent_text_version})
        return {"ok": True}

    # ---------- L.I.F.E. Empowerment ----------
    @r.get("/life-public/config")
    async def life_config():
        return await content("life_config")

    @r.get("/life-public/leadership")
    async def life_leadership():
        return await content("life_leadership")

    @r.get("/life-public/services")
    async def life_services():
        return await content("life_services")

    @r.post("/life-public/partnership-lead")
    async def partnership_lead(body: PartnershipLead):
        if body.hp:
            return {"ok": True, "id": None}
        doc = await save("site_life_partnership_leads", {**body.model_dump(exclude={"hp"}), "email": _email_ok(body.email)},
                         f"New L.I.F.E. partnership lead · {body.organization}")
        return {"ok": True, "id": doc["id"]}

    @r.post("/life-public/intake")
    async def life_intake(full_name: str = Form(...), email: str = Form(...), phone: str = Form(""),
                          role_interest: str = Form(""), notes: str = Form(""), hp: str = Form(""),
                          file: Optional[UploadFile] = File(None)):
        if hp:
            return {"ok": True, "id": None}
        rec = {"full_name": full_name.strip(), "email": _email_ok(email), "phone": phone, "role_interest": role_interest,
               "notes": notes, "file": None}
        if file and file.filename:
            data = await file.read()
            if len(data) > 10 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="File must be 10 MB or smaller.")
            if file.content_type not in UPLOAD_TYPES:
                raise HTTPException(status_code=415, detail="Upload a PDF, Word document or image.")
            path = f"nex-engines/site/life-intake/{uuid.uuid4().hex}-{Path(file.filename).name}"
            put_object(path, data, file.content_type)
            rec["file"] = {"storage_path": path, "filename": file.filename, "content_type": file.content_type,
                           "size_bytes": len(data)}
        doc = await save("site_life_intakes", rec, f"New L.I.F.E. contractor intake · {full_name}")
        return {"ok": True, "id": doc["id"]}

    # ---------- donations (Stripe Checkout, test mode key from env) ----------
    @r.post("/donate/checkout")
    async def donate_checkout(body: DonateIn):
        if body.tier_id not in DONATION_TIERS:
            raise HTTPException(status_code=422, detail="Unknown donation tier")
        amount, label = DONATION_TIERS[body.tier_id]
        origin = body.origin_url.rstrip("/")
        if not origin.startswith(("https://", "http://")):
            raise HTTPException(status_code=422, detail="Invalid origin_url")
        stripe.api_key = os.environ["STRIPE_SECRET_KEY"]
        try:
            s = stripe.checkout.Session.create(
                mode="payment",
                line_items=[{"price_data": {"currency": "usd", "unit_amount": amount * 100,
                                            "product_data": {"name": f"Donation · {label}"}}, "quantity": 1}],
                success_url=f"{origin}/donate?thankyou=1&session_id={{CHECKOUT_SESSION_ID}}",
                cancel_url=f"{origin}/donate", metadata={"kind": "site_donation", "tier_id": body.tier_id})
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=424, detail="Checkout is temporarily unavailable.") from e
        await save("site_donations", {"session_id": s.id, "tier_id": body.tier_id, "amount": amount, "status": "pending"})
        return {"checkout_url": s.url, "session_id": s.id}

    @r.get("/donate/status/{session_id}")
    async def donate_status(session_id: str):
        don = await db.site_donations.find_one({"session_id": session_id}, {"_id": 0})
        if not don:
            raise HTTPException(status_code=404, detail="Donation not found")
        if don["status"] != "paid":
            stripe.api_key = os.environ["STRIPE_SECRET_KEY"]
            s = stripe.checkout.Session.retrieve(session_id)
            if s.payment_status == "paid":
                await db.site_donations.update_one({"session_id": session_id, "status": {"$ne": "paid"}},
                                                   {"$set": {"status": "paid", "paid_at": now()}})
                don["status"] = "paid"
        return {"status": don["status"], "amount": don["amount"]}

    return r
