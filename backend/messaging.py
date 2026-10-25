"""Message Center — pick people from contacts / staff / pilot requests and send SMS, email or both."""
import asyncio
import html
import uuid
from datetime import datetime, timezone
from typing import List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

SMS_PACE_SECONDS = 3


class SendIn(BaseModel):
    keys: List[str] = Field(min_length=1, max_length=1000)
    channels: List[Literal["sms", "email"]] = Field(min_length=1)
    subject: str = Field(default="", max_length=200)
    message: str = Field(min_length=1, max_length=2000)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fill(text: str, r: dict) -> str:
    return (text.replace("{first_name}", r["first_name"] or "there")
                .replace("{name}", r["name"] or "")
                .replace("{organization}", r["organization"] or "your organization"))


def build_messaging_router(*, db, get_current_user, sms_engine, send_email, normalize_e164):
    r = APIRouter(prefix="/admin/messages", tags=["messages"])

    async def _recipients() -> List[dict]:
        out = []
        def add(group, rid, name, phone, email, org):
            name = (name or "").strip()
            if not (phone or email):
                return
            out.append({"key": f"{group}:{rid}", "group": group, "name": name or email or phone,
                        "first_name": name.split(" ")[0] if name else "", "organization": org or "",
                        "phone": phone or "", "email": (email or "").lower()})
        async for c in db.crm_contacts.find({"archived": {"$ne": True}}, {"_id": 0, "id": 1, "full_name": 1, "phone": 1, "email": 1, "business_name": 1}):
            add("contact", c["id"], c.get("full_name"), c.get("phone"), c.get("email"), c.get("business_name"))
        async for u in db.users.find({}, {"_id": 0, "id": 1, "name": 1, "mobile_phone_number": 1, "email": 1}):
            add("staff", u["id"], u.get("name"), u.get("mobile_phone_number"), u.get("email"), "The Exchange Alliance")
        async for p in db.pilot_requests.find({}, {"_id": 0, "id": 1, "full_name": 1, "phone": 1, "email": 1, "organization": 1}):
            add("pilot", p["id"], p.get("full_name"), p.get("phone"), p.get("email"), p.get("organization"))
        return out

    @r.get("/recipients")
    async def list_recipients(_=Depends(get_current_user)):
        return {"recipients": sorted(await _recipients(), key=lambda x: x["name"].lower())}

    async def _run(job_id: str, targets: List[dict], payload: SendIn, actor: str):
        if "email" in payload.channels:
            for t in [t for t in targets if t["email"]]:
                body = html.escape(_fill(payload.message, t)).replace("\n", "<br>")
                ok = await send_email(t["email"], _fill(payload.subject or "A message from The Exchange Alliance", t),
                                      f"<div style='font-family:Arial,sans-serif;font-size:15px;line-height:1.5'>{body}</div>")
                await db.nex_message_jobs.update_one({"id": job_id}, {"$inc": {"email_sent" if ok else "email_failed": 1}})
        if "sms" in payload.channels:
            sms_targets = [t for t in targets if t["phone"]]
            for i, t in enumerate(sms_targets):
                if i:
                    await asyncio.sleep(SMS_PACE_SECONDS)
                try:
                    res = await sms_engine.send(
                        recipient_phone=normalize_e164(t["phone"]) or t["phone"], recipient_name=t["name"],
                        recipient_kind="staff" if t["group"] == "staff" else "contact",
                        message_body=_fill(payload.message, t), category="direct_message",
                        sms_alerts_enabled=True, actor_email=actor)
                    ok = bool(res) and res.get("status") in ("sent", "queued", "delivered", "accepted", "pending")
                    skip = bool(res) and res.get("status") == "skipped_sms_off"
                except Exception:  # noqa: BLE001
                    ok, skip = False, False
                await db.nex_message_jobs.update_one({"id": job_id}, {"$inc": {"sms_sent" if ok else "sms_skipped" if skip else "sms_failed": 1}})
        job = await db.nex_message_jobs.find_one({"id": job_id}, {"_id": 0})
        parts = [f"{job.get('sms_sent', 0)} SMS" if "sms" in payload.channels else "", f"{job.get('email_sent', 0)} emails" if "email" in payload.channels else ""]
        extra = f" · {job['sms_skipped']} skipped (SMS off)" if job.get("sms_skipped") else ""
        await db.nex_activity.update_one({"id": job.get("activity_id")}, {"$set": {"summary": f"Message to {job['people']} people · {' + '.join(p for p in parts if p)}{extra}"}})
        await db.nex_message_jobs.update_one({"id": job_id}, {"$set": {"status": "done", "finished_at": _now()}})

    @r.post("/send")
    async def send(payload: SendIn, cur=Depends(get_current_user)):
        by_key = {x["key"]: x for x in await _recipients()}
        targets = [by_key[k] for k in dict.fromkeys(payload.keys) if k in by_key]
        if not targets:
            raise HTTPException(status_code=400, detail="None of the selected people could be found")
        want_sms, want_email = "sms" in payload.channels, "email" in payload.channels
        n_sms = sum(1 for t in targets if t["phone"]) if want_sms else 0
        n_email = sum(1 for t in targets if t["email"]) if want_email else 0
        skipped = sum(1 for t in targets if not ((want_sms and t["phone"]) or (want_email and t["email"])))
        job = {"id": str(uuid.uuid4()), "status": "running", "channels": payload.channels, "people": len(targets),
               "sms_total": n_sms, "sms_sent": 0, "sms_failed": 0, "sms_skipped": 0, "email_total": n_email, "email_sent": 0,
               "email_failed": 0, "skipped": skipped, "created_at": _now(), "created_by": cur.get("email"), "activity_id": str(uuid.uuid4())}
        await db.nex_message_jobs.insert_one(dict(job))
        parts = ["sending SMS" if want_sms else "", f"{n_email} emails" if want_email else ""]
        await db.nex_activity.insert_one({"id": job["activity_id"], "form_id": "builtin:messages", "form_name": "Message Center",
                                          "summary": f"Message to {len(targets)} people · {' + '.join(p for p in parts if p)}",
                                          "actor": {"name": cur.get("name") or cur.get("email"), "email": cur.get("email")}, "at": _now()})
        asyncio.create_task(_run(job["id"], targets, payload, cur.get("email")))
        return job

    @r.get("/jobs/{job_id}")
    async def job_status(job_id: str, _=Depends(get_current_user)):
        job = await db.nex_message_jobs.find_one({"id": job_id}, {"_id": 0})
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job

    return r
