"""
NEX CRM Engine — Contacts, Unified Timeline, ActionLinks & Micro-Landing Pages.

Public surface (all admin routes prefixed /api/crm, JWT-protected; public routes
under /api/public/c/*):

  Contacts:
    GET    /contacts?search=&stage=&tag=&min_score=
    POST   /contacts
    GET    /contacts/{id}                — full detail + timeline
    PATCH  /contacts/{id}
    DELETE /contacts/{id}
    POST   /contacts/{id}/notes          — add note (also logs to timeline)
    POST   /contacts/{id}/tags           — {tags: [...]} replace
    POST   /contacts/{id}/stage          — {stage: "..."}
    POST   /contacts/backfill-from-briefs — one-time migration of legacy briefs

  Timeline (read-only convenience):
    GET    /contacts/{id}/timeline

  ActionLinks (tokenized micro-landing pages):
    GET    /action-links?contact_id=
    POST   /action-links                 — atomic create + timeline event
    GET    /action-links/{id}
    PATCH  /action-links/{id}
    DELETE /action-links/{id}

  Public (no auth):
    GET    /public/c/{token}             — resolve link, logs an OPEN event
    POST   /public/c/{token}/complete-step {step_index} — mark step done + advance

Deal stages: new, audit_submitted, proposal_sent, proposal_viewed,
             consultation_booked, deployment_signed, retainer_active, lost.
"""
from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field

log = logging.getLogger("crm")


# ============================================================
# CONSTANTS
# ============================================================
DEAL_STAGES = [
    "new",
    "audit_submitted",
    "proposal_sent",
    "proposal_viewed",
    "call_required",           # auto-set when contact taps "Requesting a Callback" on /r/:token
    "consultation_booked",
    "deployment_signed",
    "retainer_active",
    "lost",
]

# Preset one-tap responses (business-ready). If a client taps "Requesting a Callback",
# their deal stage is auto-moved to `call_required` so nothing slips.
QUICK_RESPONSES = [
    {"key": "confirming_deployment", "label": "Confirming Deployment",         "tone": "success"},
    {"key": "reviewing_brief",       "label": "Reviewing Brief · Talk soon",   "tone": "neutral"},
    {"key": "callback",              "label": "Requesting a Callback",         "tone": "urgent"},
    {"key": "interested_more",       "label": "Interested · Send more details", "tone": "gold"},
    {"key": "not_now",               "label": "Not at this time",               "tone": "muted"},
]

TIMELINE_KINDS = {
    # inbound / lifecycle
    "brief_submitted":      "Engine Brief submitted",
    "contact_created":      "Contact created",
    "stage_changed":        "Deal stage changed",
    "tags_updated":         "Tags updated",
    "note_added":           "Note added",
    # outbound
    "email_sent":           "Email sent",
    "sms_sent":             "SMS sent",
    # link engagement
    "link_created":         "ActionLink created",
    "link_opened":          "Link opened",
    "link_step_completed":  "Onboarding step completed",
    "response_received":    "Response received",
    # commerce
    "checkout_started":     "Checkout started",
    "payment_received":     "Payment received",
    "consultation_booked":  "Consultation booked",
}

# Action link step kinds — what a step actually does on the landing page
STEP_KINDS = ["confirm", "link", "checkout", "form"]


# ============================================================
# MODELS
# ============================================================
class ContactCreate(BaseModel):
    full_name: str
    email: EmailStr
    business_name: Optional[str] = None
    phone: Optional[str] = None
    industry: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    notes: Optional[str] = None
    source: Optional[str] = "manual"
    stage: str = "new"
    lead_score: Optional[int] = 0


class ContactUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    business_name: Optional[str] = None
    phone: Optional[str] = None
    industry: Optional[str] = None
    tags: Optional[List[str]] = None
    stage: Optional[str] = None
    lead_score: Optional[int] = None


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class NoteUpdate(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class TagsIn(BaseModel):
    tags: List[str] = Field(default_factory=list)


class StageIn(BaseModel):
    stage: str


class ActionLinkStep(BaseModel):
    title: str
    kind: str = "confirm"     # confirm | link | checkout | form
    href: Optional[str] = None   # for kind=link
    prompt: Optional[str] = None # for kind=form
    completed_at: Optional[str] = None
    payload: Optional[dict] = None  # e.g., form submission value


class ActionLinkCreate(BaseModel):
    contact_id: str
    title: str
    subtitle: Optional[str] = ""
    kind: str = "onboarding"     # proposal | onboarding | checkout | custom
    steps: List[ActionLinkStep] = Field(default_factory=list)
    video_url: Optional[str] = None   # Loom / YouTube embed URL
    body_md: Optional[str] = ""       # short markdown greeting
    also_log_channel: Optional[str] = None  # "email" | "sms" — logs an outbound event too
    expires_at: Optional[str] = None


class ActionLinkUpdate(BaseModel):
    title: Optional[str] = None
    subtitle: Optional[str] = None
    steps: Optional[List[ActionLinkStep]] = None
    video_url: Optional[str] = None
    body_md: Optional[str] = None
    expires_at: Optional[str] = None


class CompleteStepIn(BaseModel):
    step_index: int
    payload: Optional[dict] = None


class BroadcastSmsIn(BaseModel):
    """Fan-out SMS to N selected contacts. Supports simple mail-merge placeholders:
      {first_name}  — first token of contact.full_name
      {business}    — contact.business_name (or "" if unset)
      {link}        — theexchangealliance.org/c/<token> (only when generate_link=True)
    """
    contact_ids: List[str] = Field(..., min_length=1, max_length=500)
    message: str = Field(..., min_length=1, max_length=1500)
    generate_link: bool = False
    link_title: Optional[str] = "Your Exchange Alliance update"


class ResponseLinkCreate(BaseModel):
    contact_id: str
    prompt: Optional[str] = "Please tap the response that best fits."


class ResponseLinkReply(BaseModel):
    response_key: Optional[str] = None    # one of QUICK_RESPONSES keys
    custom_text: Optional[str] = None     # free-form fallback


# ============================================================
# HELPERS
# ============================================================
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _norm(s: Optional[str]) -> str:
    return (s or "").strip().lower()


def _clean_out(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k != "_id"}


def _new_token(length: int = 8) -> str:
    """URL-safe token like `x89z2ab7`."""
    return secrets.token_urlsafe(6)[:length].replace("_", "a").replace("-", "b").lower()


# ============================================================
# TIMELINE ENGINE — shared by all producers (auto-logging hooks)
# ============================================================
async def log_timeline_event(db, contact_id: str, *, kind: str, payload: dict = None,
                             actor: Optional[str] = None, at: Optional[str] = None) -> dict:
    """Insert a timeline event and bump the contact's last_activity_at.
    Silent-fail on missing contact so upstream callers (friction-audit intake)
    never crash on a CRM error."""
    if kind not in TIMELINE_KINDS:
        # unknown kind — allow but log warning so we notice
        log.warning(f"[crm] unknown timeline kind: {kind}")
    event = {
        "id": str(uuid.uuid4()),
        "contact_id": contact_id,
        "kind": kind,
        "label": TIMELINE_KINDS.get(kind, kind),
        "payload": payload or {},
        "actor": actor,
        "at": at or _now_iso(),
    }
    try:
        await db.crm_timeline_events.insert_one({**event})
        await db.crm_contacts.update_one(
            {"id": contact_id},
            {"$set": {"last_activity_at": event["at"]}},
        )
    except Exception as e:  # noqa: BLE001
        log.exception(f"[crm] log_timeline_event failed: {e}")
    return event


async def upsert_contact_from_brief(db, brief: dict) -> str:
    """Find-or-create a contact from a friction-audit brief. Returns contact_id.
    Used by the intake hook AND the backfill migration."""
    email = _norm(brief.get("email"))
    if not email:
        return ""
    existing = await db.crm_contacts.find_one({"email": email})
    if existing:
        # Refresh recent fields; don't clobber stage/lead_score set manually
        updates = {"last_activity_at": _now_iso()}
        if brief.get("phone") and not existing.get("phone"):
            updates["phone"] = brief["phone"]
        if brief.get("business_name") and not existing.get("business_name"):
            updates["business_name"] = brief["business_name"]
        await db.crm_contacts.update_one({"id": existing["id"]}, {"$set": updates})
        return existing["id"]

    doc = {
        "id": str(uuid.uuid4()),
        "email": email,
        "full_name": brief.get("full_name") or brief.get("contact_name") or email,
        "business_name": brief.get("business_name") or "",
        "phone": brief.get("phone") or "",
        "industry": brief.get("industry") or "",
        "tags": [],
        "stage": "audit_submitted",
        "lead_score": int(brief.get("friction_score", 0) or 0),
        "source": "friction_audit",
        "source_brief_id": brief.get("id"),
        "created_at": brief.get("submitted_at") or _now_iso(),
        "last_activity_at": brief.get("submitted_at") or _now_iso(),
    }
    await db.crm_contacts.insert_one({**doc})
    await log_timeline_event(db, doc["id"], kind="contact_created", payload={"source": "friction_audit"})
    await log_timeline_event(db, doc["id"], kind="brief_submitted", payload={
        "brief_id": brief.get("id"),
        "business_name": doc["business_name"],
        "friction_score": doc["lead_score"],
        "engine_recommendation": brief.get("engine_recommendation"),
    })
    return doc["id"]


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_crm_router(*, db, get_current_user, sms_engine=None, send_email_safe=None):
    router = APIRouter(prefix="/crm", tags=["crm"])
    public = APIRouter(prefix="/public/c", tags=["public"])
    response_public = APIRouter(prefix="/public/r", tags=["response"])

    # ─── CONTACTS ────────────────────────────────────────────
    @router.get("/contacts")
    async def list_contacts(
        search: Optional[str] = None,
        stage: Optional[str] = None,
        tag: Optional[str] = None,
        min_score: int = 0,
        limit: int = Query(200, ge=1, le=500),
        _=Depends(get_current_user),
    ):
        q: dict = {}
        if stage: q["stage"] = stage
        if tag:   q["tags"] = tag
        if min_score: q["lead_score"] = {"$gte": min_score}
        if search:
            import re as _re
            rx = _re.escape(search.strip())
            q["$or"] = [
                {"email":         {"$regex": rx, "$options": "i"}},
                {"full_name":     {"$regex": rx, "$options": "i"}},
                {"business_name": {"$regex": rx, "$options": "i"}},
                {"phone":         {"$regex": rx, "$options": "i"}},
            ]
        docs = await db.crm_contacts.find(q, {"_id": 0}).sort("last_activity_at", -1).to_list(length=limit)
        return {"count": len(docs), "items": docs, "stages": DEAL_STAGES}

    @router.post("/contacts")
    async def create_contact(payload: ContactCreate, current=Depends(get_current_user)):
        email = _norm(payload.email)
        existing = await db.crm_contacts.find_one({"email": email})
        if existing:
            raise HTTPException(status_code=409, detail=f"Contact {email} already exists")
        if payload.stage not in DEAL_STAGES:
            raise HTTPException(status_code=400, detail=f"Invalid stage. Must be one of: {', '.join(DEAL_STAGES)}")
        doc = {
            "id": str(uuid.uuid4()),
            "email": email,
            "full_name": payload.full_name.strip(),
            "business_name": (payload.business_name or "").strip(),
            "phone": (payload.phone or "").strip(),
            "industry": (payload.industry or "").strip(),
            "tags": list({(t or "").strip() for t in payload.tags if t and t.strip()}),
            "stage": payload.stage,
            "lead_score": int(payload.lead_score or 0),
            "source": payload.source or "manual",
            "created_at": _now_iso(),
            "last_activity_at": _now_iso(),
        }
        await db.crm_contacts.insert_one({**doc})
        await log_timeline_event(db, doc["id"], kind="contact_created",
                                 payload={"source": doc["source"]}, actor=current["email"])
        if payload.notes:
            await _add_note(db, doc["id"], payload.notes, current["email"])
        return {"success": True, "contact": _clean_out(doc)}

    @router.get("/contacts/{contact_id}")
    async def get_contact(contact_id: str, _=Depends(get_current_user)):
        doc = await db.crm_contacts.find_one({"id": contact_id}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Contact not found")
        events = await db.crm_timeline_events.find(
            {"contact_id": contact_id, "$or": [
                {"deleted_at": {"$exists": False}},
                {"deleted_at": None},
            ]}, {"_id": 0},
        ).sort("at", -1).to_list(length=500)
        links = await db.crm_action_links.find(
            {"contact_id": contact_id}, {"_id": 0},
        ).sort("created_at", -1).to_list(length=100)
        return {"contact": doc, "timeline": events, "action_links": links, "stages": DEAL_STAGES}

    @router.patch("/contacts/{contact_id}")
    async def update_contact(contact_id: str, payload: ContactUpdate, current=Depends(get_current_user)):
        existing = await db.crm_contacts.find_one({"id": contact_id})
        if not existing:
            raise HTTPException(status_code=404, detail="Contact not found")
        patch = {k: v for k, v in payload.model_dump().items() if v is not None}
        if "stage" in patch and patch["stage"] not in DEAL_STAGES:
            raise HTTPException(status_code=400, detail="Invalid stage")
        if patch:
            patch["last_activity_at"] = _now_iso()
            await db.crm_contacts.update_one({"id": contact_id}, {"$set": patch})
        # Log stage change specifically so it appears prominently on the timeline
        if "stage" in patch and patch["stage"] != existing.get("stage"):
            await log_timeline_event(db, contact_id, kind="stage_changed", payload={
                "from": existing.get("stage"), "to": patch["stage"],
            }, actor=current["email"])
        if "tags" in patch and set(patch["tags"]) != set(existing.get("tags", [])):
            await log_timeline_event(db, contact_id, kind="tags_updated",
                                     payload={"tags": patch["tags"]}, actor=current["email"])
        # Log field edits on the timeline for audit trail (excluding stage/tags,
        # which have their own dedicated log events above).
        edited_fields = [
            k for k in ("full_name", "email", "business_name", "phone", "industry", "lead_score")
            if k in patch and patch[k] != existing.get(k)
        ]
        if edited_fields:
            await log_timeline_event(db, contact_id, kind="contact_updated", payload={
                "fields": edited_fields,
                "changes": {f: {"from": existing.get(f), "to": patch[f]} for f in edited_fields},
            }, actor=current["email"])
        doc = await db.crm_contacts.find_one({"id": contact_id}, {"_id": 0})
        return {"success": True, "contact": doc}

    @router.delete("/contacts/{contact_id}")
    async def delete_contact(contact_id: str, _=Depends(get_current_user)):
        r = await db.crm_contacts.delete_one({"id": contact_id})
        if r.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Contact not found")
        # Cascade: clean up timeline events + action links so we don't leak orphans
        await db.crm_timeline_events.delete_many({"contact_id": contact_id})
        await db.crm_action_links.delete_many({"contact_id": contact_id})
        return {"success": True}

    @router.post("/contacts/{contact_id}/notes")
    async def add_note(contact_id: str, payload: NoteIn, current=Depends(get_current_user)):
        c = await db.crm_contacts.find_one({"id": contact_id})
        if not c:
            raise HTTPException(status_code=404, detail="Contact not found")
        event = await _add_note(db, contact_id, payload.body, current["email"])
        return {"success": True, "event": event}

    @router.post("/contacts/{contact_id}/tags")
    async def set_tags(contact_id: str, payload: TagsIn, current=Depends(get_current_user)):
        c = await db.crm_contacts.find_one({"id": contact_id})
        if not c:
            raise HTTPException(status_code=404, detail="Contact not found")
        cleaned = sorted({(t or "").strip() for t in payload.tags if t and t.strip()})
        await db.crm_contacts.update_one({"id": contact_id}, {"$set": {
            "tags": cleaned, "last_activity_at": _now_iso(),
        }})
        await log_timeline_event(db, contact_id, kind="tags_updated",
                                 payload={"tags": cleaned}, actor=current["email"])
        return {"success": True, "tags": cleaned}

    @router.post("/contacts/{contact_id}/stage")
    async def set_stage(contact_id: str, payload: StageIn, current=Depends(get_current_user)):
        c = await db.crm_contacts.find_one({"id": contact_id})
        if not c:
            raise HTTPException(status_code=404, detail="Contact not found")
        if payload.stage not in DEAL_STAGES:
            raise HTTPException(status_code=400, detail="Invalid stage")
        prev = c.get("stage")
        await db.crm_contacts.update_one({"id": contact_id}, {"$set": {
            "stage": payload.stage, "last_activity_at": _now_iso(),
        }})
        if prev != payload.stage:
            await log_timeline_event(db, contact_id, kind="stage_changed",
                                     payload={"from": prev, "to": payload.stage},
                                     actor=current["email"])
        return {"success": True, "stage": payload.stage}

    @router.get("/contacts/{contact_id}/timeline")
    async def contact_timeline(contact_id: str, limit: int = 500, _=Depends(get_current_user)):
        events = await db.crm_timeline_events.find(
            {"contact_id": contact_id, "$or": [
                {"deleted_at": {"$exists": False}},
                {"deleted_at": None},
            ]}, {"_id": 0},
        ).sort("at", -1).to_list(length=limit)
        return {"count": len(events), "items": events}

    @router.patch("/contacts/{contact_id}/notes/{event_id}")
    async def edit_note(contact_id: str, event_id: str, payload: NoteUpdate, current=Depends(get_current_user)):
        """Edit a note timeline event body. Only note_added events are editable."""
        event = await db.crm_timeline_events.find_one({"id": event_id, "contact_id": contact_id})
        if not event:
            raise HTTPException(status_code=404, detail="Note not found")
        if event.get("kind") != "note_added":
            raise HTTPException(status_code=400, detail="Only notes are editable")
        if event.get("deleted_at"):
            raise HTTPException(status_code=400, detail="Cannot edit a deleted note")
        new_body = payload.body.strip()
        if not new_body:
            raise HTTPException(status_code=400, detail="Body cannot be empty")
        await db.crm_timeline_events.update_one(
            {"id": event_id},
            {"$set": {
                "payload.body": new_body,
                "edited_at": _now_iso(),
                "edited_by": current["email"],
            }},
        )
        await db.crm_contacts.update_one(
            {"id": contact_id}, {"$set": {"last_activity_at": _now_iso()}},
        )
        updated = await db.crm_timeline_events.find_one({"id": event_id}, {"_id": 0})
        return {"success": True, "event": updated}

    @router.delete("/contacts/{contact_id}/timeline/{event_id}")
    async def delete_timeline_event(contact_id: str, event_id: str, current=Depends(get_current_user)):
        """Soft-delete any timeline event (note, log, message). Retained for audit."""
        event = await db.crm_timeline_events.find_one({"id": event_id, "contact_id": contact_id})
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        if event.get("deleted_at"):
            return {"success": True, "already_deleted": True}
        await db.crm_timeline_events.update_one(
            {"id": event_id},
            {"$set": {
                "deleted_at": _now_iso(),
                "deleted_by": current["email"],
            }},
        )
        return {"success": True}

    @router.post("/contacts/backfill-from-briefs")
    async def backfill_from_briefs(_=Depends(get_current_user)):
        """One-time migration: convert every friction_audits row into a Contact.
        Idempotent — safe to run more than once. Existing contacts are preserved."""
        created, matched = 0, 0
        cursor = db.friction_audits.find({}, {"_id": 0})
        async for brief in cursor:
            existing = await db.crm_contacts.find_one({"email": _norm(brief.get("email"))})
            was_existing = existing is not None
            cid = await upsert_contact_from_brief(db, brief)
            if not cid:
                continue
            if was_existing:
                matched += 1
            else:
                created += 1
        return {"created": created, "already_existed": matched}

    # ─── SMS BROADCAST ───────────────────────────────────────
    @router.post("/broadcast/sms")
    async def broadcast_sms(payload: BroadcastSmsIn, current=Depends(get_current_user)):
        """Fan-out SMS to selected contacts. Every attempt lands in the SMS
        audit log AND drops an `sms_sent` event on the recipient's timeline
        so it appears in their unified feed alongside emails and link opens."""
        if sms_engine is None:
            raise HTTPException(status_code=503, detail="SMS engine not wired.")

        contacts = await db.crm_contacts.find(
            {"id": {"$in": payload.contact_ids}}, {"_id": 0},
        ).to_list(length=len(payload.contact_ids))
        if not contacts:
            raise HTTPException(status_code=404, detail="No contacts found for those ids.")

        results = {"sent": 0, "skipped_no_phone": 0, "gateway_error": 0, "failed": 0, "audit": []}
        for c in contacts:
            phone = (c.get("phone") or "").strip()
            if not phone:
                results["skipped_no_phone"] += 1
                results["audit"].append({"contact_id": c["id"], "name": c.get("full_name"), "status": "skipped_no_phone"})
                continue

            first = (c.get("full_name") or "").split(" ")[0]
            business = c.get("business_name") or ""

            # Optionally mint a personalized ActionLink per contact
            link_url = ""
            link_token = None
            if payload.generate_link:
                for _ in range(5):
                    tok = _new_token()
                    if not await db.crm_action_links.find_one({"token": tok}):
                        link_token = tok
                        break
                if link_token:
                    await db.crm_action_links.insert_one({
                        "id": str(uuid.uuid4()),
                        "token": link_token,
                        "contact_id": c["id"],
                        "title": payload.link_title or "Your Exchange Alliance update",
                        "subtitle": "",
                        "kind": "broadcast",
                        "steps": [{"title": "Acknowledge", "kind": "confirm", "completed_at": None}],
                        "current_step_index": 0,
                        "video_url": None,
                        "body_md": payload.message,
                        "click_count": 0,
                        "first_seen_at": None, "last_seen_at": None,
                        "created_at": _now_iso(),
                        "created_by": current["email"],
                    })
                    link_url = f"https://theexchangealliance.org/c/{link_token}"
                    await log_timeline_event(db, c["id"], kind="link_created",
                                             payload={"token": link_token, "title": payload.link_title or "Your Exchange Alliance update", "kind": "broadcast"},
                                             actor=current["email"])

            body = (payload.message
                    .replace("{first_name}", first)
                    .replace("{business}", business)
                    .replace("{link}", link_url))

            try:
                r = await sms_engine.send(
                    recipient_phone=phone,
                    recipient_name=c.get("full_name"),
                    recipient_kind="contact",
                    message_body=body,
                    category="broadcast",
                    sms_alerts_enabled=True,
                    related_entity={"kind": "contact", "id": c["id"]},
                    actor_email=current["email"],
                )
                status = r.get("status", "failed")
            except Exception as e:  # noqa: BLE001
                log.exception("Broadcast send failed")
                status = "failed"
                r = {"status": "failed", "error": str(e)[:200]}

            if status == "sent":
                results["sent"] += 1
                await log_timeline_event(db, c["id"], kind="sms_sent", payload={
                    "channel": "sms", "category": "broadcast",
                    "body_preview": body[:200],
                    "link_token": link_token,
                    "provider_message_id": r.get("provider_message_id"),
                }, actor=current["email"])
            elif status.startswith("skipped") or status in ("no_gateway", "invalid_phone", "gateway_error"):
                # Still log the attempt so partners see it was tried
                results["gateway_error" if status in ("gateway_error", "no_gateway") else "skipped_no_phone"] += 1
                await log_timeline_event(db, c["id"], kind="sms_sent", payload={
                    "channel": "sms", "category": "broadcast",
                    "body_preview": body[:200], "status": status,
                    "error": r.get("error"),
                }, actor=current["email"])
            else:
                results["failed"] += 1

            results["audit"].append({
                "contact_id": c["id"], "name": c.get("full_name"), "phone": phone,
                "status": status, "error": r.get("error"),
            })

        return results

    # ─── ACTION LINKS ────────────────────────────────────────
    @router.get("/action-links")
    async def list_links(contact_id: Optional[str] = None, _=Depends(get_current_user)):
        q = {"contact_id": contact_id} if contact_id else {}
        docs = await db.crm_action_links.find(q, {"_id": 0}).sort("created_at", -1).to_list(length=300)
        return {"count": len(docs), "items": docs}

    @router.post("/action-links")
    async def create_link(payload: ActionLinkCreate, current=Depends(get_current_user)):
        """Atomic ActionLink creation: within a Mongo transaction where available,
        we (1) insert the link, (2) log a `link_created` timeline event, and
        (3) optionally log an outbound channel send. Falls back to sequential ops
        if the deployment's Mongo doesn't support multi-document transactions
        (e.g., standalone dev instances)."""
        contact = await db.crm_contacts.find_one({"id": payload.contact_id})
        if not contact:
            raise HTTPException(status_code=404, detail="Contact not found")

        # Uniqueness on token — retry-once loop.
        token = None
        for _ in range(5):
            candidate = _new_token()
            if not await db.crm_action_links.find_one({"token": candidate}):
                token = candidate
                break
        if not token:
            raise HTTPException(status_code=500, detail="Could not allocate a link token")

        # Validate step kinds
        steps = []
        for s in payload.steps:
            if s.kind not in STEP_KINDS:
                raise HTTPException(status_code=400, detail=f"Invalid step kind '{s.kind}' — allowed: {', '.join(STEP_KINDS)}")
            steps.append({**s.model_dump(), "completed_at": None})

        link_doc = {
            "id": str(uuid.uuid4()),
            "token": token,
            "contact_id": payload.contact_id,
            "title": payload.title.strip(),
            "subtitle": (payload.subtitle or "").strip(),
            "kind": payload.kind,
            "steps": steps,
            "current_step_index": 0,
            "video_url": (payload.video_url or "").strip() or None,
            "body_md": (payload.body_md or "").strip(),
            "expires_at": payload.expires_at,
            "click_count": 0,
            "first_seen_at": None,
            "last_seen_at": None,
            "created_at": _now_iso(),
            "created_by": current["email"],
        }

        # Attempt atomic transaction; fall back to sequential writes if unsupported.
        supports_tx = True
        try:
            async with await db.client.start_session() as session:
                async with session.start_transaction():
                    await db.crm_action_links.insert_one({**link_doc}, session=session)
                    await db.crm_timeline_events.insert_one({
                        "id": str(uuid.uuid4()),
                        "contact_id": payload.contact_id,
                        "kind": "link_created",
                        "label": TIMELINE_KINDS["link_created"],
                        "payload": {"token": token, "title": link_doc["title"], "kind": link_doc["kind"]},
                        "actor": current["email"],
                        "at": _now_iso(),
                    }, session=session)
                    if payload.also_log_channel in ("email", "sms"):
                        await db.crm_timeline_events.insert_one({
                            "id": str(uuid.uuid4()),
                            "contact_id": payload.contact_id,
                            "kind": f"{payload.also_log_channel}_sent",
                            "label": TIMELINE_KINDS[f"{payload.also_log_channel}_sent"],
                            "payload": {"token": token, "channel": payload.also_log_channel},
                            "actor": current["email"],
                            "at": _now_iso(),
                        }, session=session)
                    await db.crm_contacts.update_one(
                        {"id": payload.contact_id},
                        {"$set": {"last_activity_at": _now_iso()}},
                        session=session,
                    )
        except Exception as e:  # noqa: BLE001
            # Standalone Mongo (no replica set) → transactions unavailable. Fall back.
            log.info(f"[crm] Transaction unavailable, using sequential writes: {e}")
            supports_tx = False
            await db.crm_action_links.insert_one({**link_doc})
            await log_timeline_event(db, payload.contact_id, kind="link_created",
                                     payload={"token": token, "title": link_doc["title"], "kind": link_doc["kind"]},
                                     actor=current["email"])
            if payload.also_log_channel in ("email", "sms"):
                await log_timeline_event(db, payload.contact_id,
                                         kind=f"{payload.also_log_channel}_sent",
                                         payload={"token": token, "channel": payload.also_log_channel},
                                         actor=current["email"])

        return {"success": True, "link": _clean_out(link_doc), "atomic": supports_tx}

    @router.get("/action-links/{link_id}")
    async def get_link(link_id: str, _=Depends(get_current_user)):
        doc = await db.crm_action_links.find_one({"id": link_id}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Link not found")
        return doc

    @router.patch("/action-links/{link_id}")
    async def update_link(link_id: str, payload: ActionLinkUpdate, _=Depends(get_current_user)):
        patch = {k: v for k, v in payload.model_dump().items() if v is not None}
        if not patch:
            raise HTTPException(status_code=400, detail="No fields to update")
        if "steps" in patch:
            for s in patch["steps"]:
                if s.get("kind") and s["kind"] not in STEP_KINDS:
                    raise HTTPException(status_code=400, detail=f"Invalid step kind '{s['kind']}'")
        patch["updated_at"] = _now_iso()
        r = await db.crm_action_links.update_one({"id": link_id}, {"$set": patch})
        if r.matched_count == 0:
            raise HTTPException(status_code=404, detail="Link not found")
        return await db.crm_action_links.find_one({"id": link_id}, {"_id": 0})

    @router.delete("/action-links/{link_id}")
    async def delete_link(link_id: str, _=Depends(get_current_user)):
        r = await db.crm_action_links.delete_one({"id": link_id})
        if r.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Link not found")
        return {"success": True}

    # ─── PUBLIC (no auth) ────────────────────────────────────
    @public.get("/{token}")
    async def resolve_link(token: str, request: Request):
        """Client-facing endpoint. Every hit logs a link_opened event on the
        contact's timeline. Returns only what the micro-landing page needs
        (never leaks internal fields like lead_score or admin notes)."""
        link = await db.crm_action_links.find_one({"token": token})
        if not link:
            raise HTTPException(status_code=404, detail="This link is invalid or expired.")
        if link.get("expires_at"):
            try:
                if datetime.fromisoformat(link["expires_at"].replace("Z", "+00:00")) < datetime.now(timezone.utc):
                    raise HTTPException(status_code=410, detail="This link has expired.")
            except Exception:
                pass

        contact = await db.crm_contacts.find_one({"id": link["contact_id"]}, {"_id": 0}) or {}

        # Log the open — first_seen_at set once, last_seen_at + click_count bumped every visit
        now = _now_iso()
        first_open = link.get("first_seen_at") is None
        client_ip = request.client.host if request.client else None
        user_agent = request.headers.get("user-agent", "")[:200]
        await db.crm_action_links.update_one(
            {"id": link["id"]},
            {
                "$set": {"last_seen_at": now, **({"first_seen_at": now} if first_open else {})},
                "$inc": {"click_count": 1},
            },
        )
        await log_timeline_event(db, link["contact_id"], kind="link_opened", payload={
            "token": token,
            "link_id": link["id"],
            "title": link.get("title"),
            "first_open": first_open,
            "client_ip": client_ip,
            "user_agent": user_agent,
        })

        return {
            "token": token,
            "title": link.get("title"),
            "subtitle": link.get("subtitle"),
            "kind": link.get("kind"),
            "video_url": link.get("video_url"),
            "body_md": link.get("body_md"),
            "steps": link.get("steps", []),
            "current_step_index": link.get("current_step_index", 0),
            "contact": {
                "first_name": (contact.get("full_name") or "").split(" ")[0],
                "business_name": contact.get("business_name"),
            },
        }

    @public.post("/{token}/complete-step")
    async def complete_step(token: str, payload: CompleteStepIn):
        link = await db.crm_action_links.find_one({"token": token})
        if not link:
            raise HTTPException(status_code=404, detail="Invalid link")
        steps: list = list(link.get("steps", []))
        idx = int(payload.step_index)
        if idx < 0 or idx >= len(steps):
            raise HTTPException(status_code=400, detail="Invalid step index")
        if steps[idx].get("completed_at"):
            return {"success": True, "already_completed": True, "current_step_index": link.get("current_step_index", 0)}
        steps[idx]["completed_at"] = _now_iso()
        if payload.payload:
            steps[idx]["payload"] = payload.payload
        # Advance pointer to next incomplete step
        next_idx = idx + 1
        while next_idx < len(steps) and steps[next_idx].get("completed_at"):
            next_idx += 1
        await db.crm_action_links.update_one(
            {"id": link["id"]},
            {"$set": {"steps": steps, "current_step_index": next_idx, "last_seen_at": _now_iso()}},
        )
        await log_timeline_event(db, link["contact_id"], kind="link_step_completed", payload={
            "token": token, "step_index": idx, "step_title": steps[idx].get("title"),
            "step_kind": steps[idx].get("kind"), "advanced_to": next_idx,
        })
        all_done = next_idx >= len(steps)
        return {"success": True, "current_step_index": next_idx, "all_completed": all_done}

    return router, public


# ============================================================
# Response Links Router — built separately and mounted at /public/r/
# ============================================================
def build_response_router(*, db, get_current_user, sms_engine=None, send_email_safe=None):
    """/api/crm/response-links (admin) + /api/public/r/{token} (client) endpoints."""
    admin = APIRouter(prefix="/crm", tags=["response-links"])
    public = APIRouter(prefix="/public/r", tags=["response-public"])

    @admin.get("/quick-responses")
    async def list_quick_responses(_=Depends(get_current_user)):
        return {"presets": QUICK_RESPONSES}

    @admin.post("/response-links")
    async def create_response_link(payload: ResponseLinkCreate, current=Depends(get_current_user)):
        c = await db.crm_contacts.find_one({"id": payload.contact_id})
        if not c:
            raise HTTPException(status_code=404, detail="Contact not found")
        token = None
        for _ in range(5):
            candidate = _new_token()
            if not await db.crm_response_links.find_one({"token": candidate}):
                token = candidate; break
        if not token:
            raise HTTPException(status_code=500, detail="Could not allocate a token")
        doc = {
            "id": str(uuid.uuid4()),
            "token": token,
            "contact_id": payload.contact_id,
            "prompt": (payload.prompt or "").strip() or "Please tap the response that best fits.",
            "sender_email": current["email"],
            "sender_name": current.get("name") or current["email"],
            "responded": False,
            "response_at": None,
            "response_key": None,
            "response_label": None,
            "response_custom": None,
            "click_count": 0,
            "created_at": _now_iso(),
        }
        await db.crm_response_links.insert_one({**doc})
        await log_timeline_event(db, payload.contact_id, kind="link_created", payload={
            "token": token, "kind": "quick_response", "title": "One-tap response request",
        }, actor=current["email"])
        return {"success": True, "link": _clean_out(doc), "url": f"https://theexchangealliance.org/r/{token}"}

    @public.get("/{token}")
    async def resolve_response_link(token: str):
        link = await db.crm_response_links.find_one({"token": token})
        if not link:
            raise HTTPException(status_code=404, detail="This link is invalid or expired.")
        contact = await db.crm_contacts.find_one({"id": link["contact_id"]}, {"_id": 0}) or {}
        await db.crm_response_links.update_one({"id": link["id"]}, {"$inc": {"click_count": 1}, "$set": {"last_seen_at": _now_iso()}})
        await log_timeline_event(db, link["contact_id"], kind="link_opened", payload={
            "token": token, "kind": "quick_response",
        })
        return {
            "token": token,
            "prompt": link["prompt"],
            "responded": link.get("responded", False),
            "response_label": link.get("response_label"),
            "response_custom": link.get("response_custom"),
            "contact": {
                "first_name": (contact.get("full_name") or "").split(" ")[0],
                "business_name": contact.get("business_name"),
            },
            "presets": QUICK_RESPONSES,
        }

    @public.post("/{token}/respond")
    async def submit_response(token: str, payload: ResponseLinkReply):
        link = await db.crm_response_links.find_one({"token": token})
        if not link:
            raise HTTPException(status_code=404, detail="Invalid link")
        if link.get("responded"):
            raise HTTPException(status_code=400, detail="This response has already been submitted.")

        preset = None
        if payload.response_key:
            preset = next((r for r in QUICK_RESPONSES if r["key"] == payload.response_key), None)
            if not preset:
                raise HTTPException(status_code=400, detail="Unknown response key.")
        custom_text = (payload.custom_text or "").strip()
        if not preset and not custom_text:
            raise HTTPException(status_code=400, detail="Pick a response or type a message.")

        response_label = preset["label"] if preset else "Custom message"
        response_summary = response_label + (f" — {custom_text}" if custom_text else "")

        await db.crm_response_links.update_one({"id": link["id"]}, {"$set": {
            "responded": True,
            "response_at": _now_iso(),
            "response_key": preset["key"] if preset else None,
            "response_label": response_label,
            "response_custom": custom_text or None,
        }})

        # Log timeline event
        await log_timeline_event(db, link["contact_id"], kind="response_received", payload={
            "token": token,
            "response_key": preset["key"] if preset else None,
            "response_label": response_label,
            "response_custom": custom_text or None,
            "summary": response_summary,
        })

        # Auto-move stage on "Requesting a Callback"
        if preset and preset["key"] == "callback":
            existing = await db.crm_contacts.find_one({"id": link["contact_id"]})
            if existing and existing.get("stage") != "call_required":
                await db.crm_contacts.update_one({"id": link["contact_id"]}, {"$set": {
                    "stage": "call_required", "last_activity_at": _now_iso(),
                }})
                await log_timeline_event(db, link["contact_id"], kind="stage_changed", payload={
                    "from": existing.get("stage"), "to": "call_required", "reason": "auto_from_response",
                })

        # Relay to the staff member who sent it — email + SMS
        contact = await db.crm_contacts.find_one({"id": link["contact_id"]}, {"_id": 0}) or {}
        staff_email = link["sender_email"]
        contact_name = contact.get("full_name") or "Contact"

        if send_email_safe:
            subject = f"[TEA] {contact_name} responded — {response_label}"
            html = f"""
            <div style="font-family:Georgia,serif;background:#0B0F19;color:#E2E8F0;padding:32px;max-width:520px;margin:0 auto">
              <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">
                NEX // ONE-TAP RESPONSE
              </div>
              <h1 style="color:#F8FAFC;margin:12px 0 20px;font-size:22px;">{contact_name} responded</h1>
              <div style="border-left:3px solid #D4AF37;padding:12px 16px;background:#111827;margin:20px 0">
                <div style="color:#D4AF37;font-weight:bold">{response_label}</div>
                {f'<div style="color:#94A3B8;margin-top:8px;white-space:pre-wrap">{custom_text}</div>' if custom_text else ''}
              </div>
              <p style="color:#64748B;font-size:11px">Business: {contact.get('business_name') or '—'} · Phone: {contact.get('phone') or '—'}</p>
              <p><a href="https://theexchangealliance.org/admin/contacts/{link['contact_id']}"
                 style="background:#D4AF37;color:#0B0F19;padding:12px 24px;text-decoration:none;font-weight:bold">OPEN CONTACT →</a></p>
            </div>
            """
            try:
                await send_email_safe(staff_email, subject, html)
            except Exception as e:  # noqa: BLE001
                log.warning(f"[response] email relay failed: {e}")

        if sms_engine:
            # Look up staff phone from users collection
            staff = await db.users.find_one({"email": staff_email})
            if staff and staff.get("mobile_phone_number") and staff.get("sms_alerts_enabled"):
                try:
                    await sms_engine.send(
                        recipient_phone=staff["mobile_phone_number"],
                        recipient_name=staff.get("name"),
                        recipient_user_id=staff["id"],
                        recipient_kind="admin",
                        message_body=f"Lead {contact_name} has responded to The Exchange Alliance: {response_summary[:200]}",
                        category="response_relay",
                        sms_alerts_enabled=True,
                    )
                except Exception as e:  # noqa: BLE001
                    log.warning(f"[response] sms relay failed: {e}")

        return {"success": True, "response_label": response_label, "moved_to_call_required": preset and preset["key"] == "callback"}

    return admin, public


# ============================================================
# Internal helpers
# ============================================================
async def _add_note(db, contact_id: str, body: str, actor: Optional[str]) -> dict:
    return await log_timeline_event(db, contact_id, kind="note_added",
                                    payload={"body": body}, actor=actor)
