"""'Explain this' for flags/warnings: asks Claude for short numbered fix steps written for TEA staff. Answers are cached."""
import asyncio
import hashlib
import json
import os
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

SYSTEM = (
    "You help staff of The Exchange Alliance (TEA), a recovery-housing program, fix a problem shown on a record in their admin platform. "
    "Platform map: Campus Residents card (open a resident → tabs Profile, Financial, Notes, Check-ins, Documents, Calendar, Roadmap, Archive) is where "
    "resident info is edited and archived; Finance cards: Paycheck Review, Paycheck Intake, Resident Ledger, Penalties, Savings; Pillar Board for homework "
    "and weekly reviews; Scheduler for appointments; SA Controls for agreements, PINs and staff permissions. Paychecks: pending or flagged ones can be "
    "edited (employer, gross, split must add up to gross; the split buckets are rent, case management, savings and Cash in Hand — never call it checking) then approved with the Approve button; approved (verified) ones need a super admin Ledger correction. "
    "Reply ONLY with JSON: {\"steps\": [\"...\", ...]} — 3 to 6 short imperative steps in plain English, each naming the exact card/tab/button. "
    "No preamble, no markdown."
)


class ExplainIn(BaseModel):
    code: str = Field(max_length=80)
    title: str = Field(max_length=300)
    details: str = Field("", max_length=2000)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fix", tags=["fix-help"])

    @r.post("/explain")
    async def explain(body: ExplainIn, user=Depends(get_user)):
        from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
        from resident_engine.reviews import MODEL  # noqa: PLC0415
        key = hashlib.sha256(f"{body.code}|{body.title}|{body.details}".encode()).hexdigest()
        hit = await db.sys_fix_explanations.find_one({"key": key}, {"_id": 0, "steps": 1})
        if hit:
            return {"steps": hit["steps"], "cached": True}
        from datetime import datetime, timedelta, timezone  # noqa: PLC0415
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        if await db.sys_fix_explanations.count_documents({"user_id": user.get("id"), "at": {"$gte": since}}) >= 40:
            raise HTTPException(status_code=429, detail="Daily limit reached for AI help. The written steps above still apply.")
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"fix-{uuid.uuid4().hex}", system_message=SYSTEM).with_model(*MODEL)
        text = f"Problem type: {body.code}\nWhat the platform shows: {body.title}\nDetails: {body.details or '—'}"
        try:
            raw = await asyncio.wait_for(chat.send_message(UserMessage(text=text)), timeout=45)
            m = re.search(r"\{.*\}", raw, re.S)
            steps = [str(s).strip() for s in json.loads(m.group(0))["steps"] if str(s).strip()][:6]
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail="Couldn't get help right now. Try again in a minute.") from e
        if not steps:
            raise HTTPException(status_code=502, detail="Couldn't get help right now. Try again in a minute.")
        await db.sys_fix_explanations.insert_one({"key": key, "code": body.code, "title": body.title, "steps": steps, "user_id": user.get("id"),
                                               "at": datetime.now(timezone.utc).isoformat()})
        return {"steps": steps, "cached": False}

    return r
