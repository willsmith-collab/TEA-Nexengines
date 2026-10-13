"""Cache-first DACE question-node generation with a monthly fresh-call cap."""
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone

from emergentintegrations.llm.chat import LlmChat, UserMessage
from fastapi import HTTPException

from .common import C, now

DEFAULT_CAP = 500
MODEL = ("gemini", "gemini-2.5-flash")


def cache_key(template_id: str, pillar_id: str, week: int, profile_slice: dict) -> str:
    raw = f"{template_id}|{pillar_id}|{week}|{json.dumps(profile_slice, sort_keys=True)}"
    return hashlib.sha256(raw.encode()).hexdigest()


def month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


async def get_cap(db) -> int:
    cfg = await db[C["llm_budget"]].find_one({"month": "config"})
    return int((cfg or {}).get("monthly_fresh_cap") or DEFAULT_CAP)


async def _bump(db, **inc) -> None:
    await db[C["llm_budget"]].update_one(
        {"month": month_key()}, {"$inc": {"total_requests": 1, **inc}, "$set": {"updated_at": now()},
                                 "$setOnInsert": {"created_at": now()}}, upsert=True)


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    data = json.loads(m.group(0) if m else text)
    opts = data.get("options") or []
    if not data.get("question_text") or not 2 <= len(opts) <= 5:
        raise ValueError("node missing question_text or 2-5 options")
    for i, o in enumerate(opts):
        o.setdefault("letter", "ABCDE"[i])
        o["id"] = f"opt_{o['letter'].lower()}"
        o.setdefault("urgent_if_selected", False)
        hw = o.setdefault("homework_task", {})
        hw.setdefault("steps", [])
        hw.setdefault("due_days", 5)
    return data


async def _generate(template: dict, pillar: dict, week: int, profile_slice: dict) -> dict:
    prompt = template["prompt_body"].format(
        week=week, pillar_name=pillar["name"], pillar_subtitle=pillar["subtitle"],
        themes_csv=", ".join(pillar.get("themes") or []),
        completed_weeks=max(week - 1, 0), pace_status=profile_slice.get("pace_status", "ON_TRACK"),
        default_due_days=template.get("default_due_days", 5))
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"dace-{uuid.uuid4().hex}",
                   system_message="You output only valid JSON.").with_model(*MODEL)
    return _parse(await chat.send_message(UserMessage(text=prompt)))


async def get_node(db, pillar: dict, week: int, profile_slice: dict, template_id: str = "TEMPLATE_v1") -> dict:
    key = cache_key(template_id, pillar["id"], week, profile_slice)
    coll = db[C["question_nodes"]]
    hit = await coll.find_one_and_update(
        {"cache_key": key, "status": {"$ne": "retired"}}, {"$inc": {"usage_count": 1}},
        projection={"_id": 0}, sort=[("status", 1), ("usage_count", -1)], return_document=True)
    if hit:
        await _bump(db, cached_hits=1)
        return hit
    budget = await db[C["llm_budget"]].find_one({"month": month_key()}) or {}
    if budget.get("fresh_calls", 0) >= await get_cap(db):
        raise HTTPException(status_code=429, detail="Monthly AI generation cap reached. A super admin can raise it.")
    template = await db[C["prompt_templates"]].find_one({"id": template_id}, {"_id": 0})
    try:
        data = await _generate(template, pillar, week, profile_slice)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Question generation failed: {str(e)[:200]}") from e
    await _bump(db, fresh_calls=1)
    node = {"id": f"NODE_{uuid.uuid4().hex}", "cache_key": key, "template_id": template_id,
            "pillar_id": pillar["id"], "program_week": week, "profile_slice": profile_slice, "queue_tier": "routine",
            "educational_prompt": data.get("educational_prompt"), "question_text": data["question_text"],
            "options": data["options"], "generated_by": MODEL[1], "generated_at": now(), "usage_count": 1,
            "status": "draft"}
    await coll.insert_one(dict(node))
    return node
