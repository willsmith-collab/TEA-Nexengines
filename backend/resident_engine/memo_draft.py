"""AI letter-style draft for a staff reply on a resident memo (Claude). Never sends; staff review, edit and approve."""
import os
import re
import uuid

from emergentintegrations.llm.chat import LlmChat, UserMessage
from fastapi import HTTPException

from .common import C, now

MODEL = ("anthropic", "claude-sonnet-5-5")
AUDIT = "sys_console_audit"
PLACEHOLDER = re.compile(r"\[STAFF:\s*confirm", re.I)
CRISIS = re.compile(r"(suicid\w*|kill(ing)? myself|end(ing)? (my life|it all)|self[- ]?harm\w*|cut(ting)? myself|hurt(ing)? myself|want to die|don'?t want to (live|be here)|"
                    r"overdos\w*|\bemergency\b|\b911\b|ambulance|chest pain|can'?t breathe|bleeding|unconscious|assault(ed)?|being abused|abusing me|"
                    r"\bgun\b|weapon|in danger|not safe|threaten(ed|ing)? (me|to)|kill (him|her|them|someone))", re.I)
NEEDS = "NEEDS_PERSON"

SYSTEM = (
    "You draft short, warm, letter-style replies from a staff member at The Exchange Alliance (TEA), a residential re-entry and stability program, "
    "to a resident's memo. Plain text only, no markdown. Real line breaks between paragraphs.\n"
    "FORMAT: start exactly with 'Hi {first},' then a blank line, 1-3 short paragraphs, a blank line, 'Warmly,' and the signature lines given. Nothing after the signature.\n"
    "GUARDRAILS (strict):\n"
    "- No medical, mental-health medication, or legal advice. Suggest talking with their case manager or a professional instead.\n"
    "- Never promise or imply money, payments, refunds, loans, rent changes, deferrals, or balances.\n"
    "- Never invent program policy, rules, dates, deadlines or commitments. If the reply needs a fact you were not given, put a placeholder "
    "like [STAFF: confirm the date] inline inside a natural sentence (e.g. 'We can meet on [STAFF: confirm the date].'). Never mention placeholders, "
    "staff instructions, or that you lack information — every sentence must read naturally to the resident once placeholders are filled.\n"
    "- Use only the facts in the thread and resident snapshot. Be encouraging, respectful and brief.\n"
    f"- If the thread mentions an emergency, danger, abuse, self-harm or suicide, output only the single word {NEEDS}."
)


async def audit(db, user: dict, action: str, memo: dict, changes: dict) -> None:
    await db[AUDIT].insert_one({"id": str(uuid.uuid4()), "at": now(), "actor": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email"), "role": user.get("role")},
                                "target_kind": "resident_memo", "target_id": memo["id"], "target_label": memo.get("subject", "")[:120], "action": action,
                                "changes": {"resident_id": memo.get("resident_id"), **changes}})


def signature(user: dict) -> dict:
    return {"name": user.get("name") or user.get("email") or "", "title": (user.get("title") or "").strip()}


def thread_text(m: dict) -> str:
    who = lambda kind: "Resident" if kind == "resident" else "Staff"  # noqa: E731
    lines = [f"{who(m.get('from_kind', 'staff'))} ({(m.get('author') or {}).get('name', '')}) — subject: {m.get('subject', '')}\n{m.get('body', '')}"]
    lines += [f"{who(r.get('by_kind'))} ({(r.get('author') or {}).get('name', '')}):\n{r.get('body', '')}" for r in m.get("replies") or []]
    return "\n\n---\n\n".join(lines)


def is_crisis(m: dict) -> bool:
    """Scan only what the resident wrote (staff notes like 'in an emergency call…' shouldn't block)."""
    parts = [f"{m.get('subject', '')}\n{m.get('body', '')}"] if m.get("from_kind") == "resident" else []
    parts += [r.get("body", "") for r in m.get("replies") or [] if r.get("by_kind") == "resident"]
    return bool(CRISIS.search("\n".join(parts)))


async def snapshot(db, res: dict) -> dict:
    voc = res.get("vocation") or {}
    working = bool(voc.get("employer")) or any((p or {}).get("status") == "working" for p in voc.get("placements") or [])
    pids = await db[C["pillar_assignments"]].distinct("pillar_id", {"resident_id": res["id"], "archived": {"$ne": True}})
    names = [p.get("name") or p["id"] async for p in db[C["pillars"]].find({"id": {"$in": pids}}, {"_id": 0, "id": 1, "name": 1})]
    return {"first_name": res.get("preferred_name") or res.get("first_name") or "", "last_name": res.get("last_name") or "",
            "status": res.get("status"), "phase": res.get("current_phase"), "pillars": names, "has_job": working}


async def draft(m: dict, snap: dict, sig: dict) -> str:
    sig_lines = "\n".join(x for x in (sig["name"], sig["title"]) if x)
    prompt = (f"RESIDENT SNAPSHOT: name {snap['first_name']} {snap['last_name']}; status {snap['status']}; phase {snap['phase']}; "
              f"pillars {', '.join(snap['pillars']) or 'none listed'}; has a job: {'yes' if snap['has_job'] else 'no'}.\n"
              f"SIGNATURE LINES (after 'Warmly,'):\n{sig_lines}\n\nMEMO THREAD (oldest first):\n{thread_text(m)}\n\n"
              f"Write the staff reply now, starting with 'Hi {snap['first_name']},'.")
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"memo-{uuid.uuid4().hex}",
                   system_message=SYSTEM.replace("{first}", snap["first_name"])).with_model(*MODEL)
    try:
        out = (await chat.send_message(UserMessage(text=prompt)) or "").strip()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI draft failed: {e}") from e
    if not out:
        raise HTTPException(status_code=502, detail="AI returned an empty draft")
    return out
