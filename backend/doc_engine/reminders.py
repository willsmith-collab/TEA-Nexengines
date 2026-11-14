"""Hourly cron: email pending signers once, ~24h before their 72h link expires (POST /api/cron/doc-reminders)."""
import asyncio
import hmac
import logging
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header, HTTPException, Request

from .assignments import _email_html
from .common import C, history_entry, now
from .signing import OPEN

log = logging.getLogger(__name__)


async def send_due_reminders(db, send_email) -> int:
    cutoff = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
    q = {"status": {"$in": list(OPEN)}, "assignment_type": "signature_required", "reminder_sent_at": None,
         "recipient_email": {"$nin": [None, ""]}, "token": {"$ne": None},
         "token_expires_at": {"$gt": now(), "$lte": cutoff}}
    sent = 0
    async for a in db[C["assignments"]].find(q, {"_id": 0}):
        doc = await db[C["documents"]].find_one({"id": a["document_id"]}, {"_id": 0, "title": 1}) or {}
        link = f"{a.get('link_origin') or ''}/doc/sign?token={a['token']}"
        html = _email_html(a, doc.get("title", "your document"), link).replace(
            "<p>Hello", "<p><b>Reminder:</b> your signing link expires within 24 hours.</p><p>Hello", 1)
        ok = await send_email(a["recipient_email"], f"Reminder: please sign {doc.get('title', 'your document')}", html)
        await db[C["assignments"]].update_one({"id": a["id"], "reminder_sent_at": None}, {
            "$set": {"reminder_sent_at": now(), "reminder_status": "sent" if ok else "failed"},
            "$push": {"history": history_entry(None, a["status"], a["status"],
                                               f"24h reminder email {'sent' if ok else 'failed'}")}})
        sent += 1 if ok else 0
    return sent


def build(db, send_email) -> APIRouter:
    r = APIRouter(prefix="/cron", tags=["doc-cron"])

    @r.post("/doc-reminders", status_code=202)
    async def doc_reminders(request: Request, authorization: str = Header(default=""),
                            x_webhook_id: str = Header(default="")):
        # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
        secret = os.environ["WEBHOOK_CRON_SECRET"]
        if not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization[7:], secret):
            raise HTTPException(status_code=401, detail="Unauthorized")
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Invalid body")
        run_id = x_webhook_id or body.get("run_id") or now()
        res = await db[C["config"]].update_one({"key": f"cron_run:{run_id}"},
                                               {"$setOnInsert": {"key": f"cron_run:{run_id}", "at": now()}}, upsert=True)
        if res.upserted_id is None:
            return {"accepted": True, "duplicate": True}

        async def work():
            from data_sync import mirror_on  # noqa: PLC0415
            if await mirror_on(db):  # mirroring preview: live already emails these signers
                return
            try:
                log.info("doc reminders sent: %s", await send_due_reminders(db, send_email))
            except Exception as e:  # noqa: BLE001
                log.error("doc reminders failed: %s", e)
        asyncio.create_task(work())
        return {"accepted": True}

    return r
