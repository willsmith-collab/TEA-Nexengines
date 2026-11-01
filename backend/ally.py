"""Ally OS: super-admin-only assistant that knows the screen being viewed. Fix/improve mode suggests up to 3 options and
writes the agent prompt; Ask mode answers plain-language questions. A shared Build List keeps saved prompts."""
import json
import re
from datetime import datetime, timezone
from typing import List, Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from resident_engine.session_help import ask_json

COLL = "ally_build_list"
PLATFORM = (
    "You are Ally OS, the in-house assistant for super admins of The Exchange Alliance (TEA) platform. TEA runs recovery housing: residents move in, "
    "work, pay weekly dues and grow through 4 weekly pillars toward independence; partners (agencies, churches, employers) refer and support them. "
    "The staff desktop is a card-based OS: a main desk (Tier 1 Live KPIs, Tier 2/3 10-Step Impact Flow + Resident Dashboard, Tier 4 Modular Capabilities "
    "cards) and every card opens a floating window, which itself shows cards (all arrangeable by super admins, one shared order). Engines: Resident "
    "Engine (resident file cards: Profile, Vocation, Roadmap, Calendar, Life Skills, Financial, Notes, Memos, Check-ins, Phase, Documents, Reviews, Impact, "
    "Archive; Sit-Down Session with steps Conversation, Money, Work schedule, Pillars, Life on campus, Weekly review, Submit — every item needs a fix or a "
    "5+ letter note; counted check-ins need 7 days apart and pay $15 + $15 in-kind, $30 program cost), Finance Engine (double-entry ledger with buckets "
    "Cash in Hand/checking, Savings, Line of Credit/loan, Rent/escrow, PACT Fee/program_fee; paycheck waterfall CM $125 → Rent $175 → Line of "
    "Credit → Cash in Hand; Friday 12:01 AM weekly charges (Monday before the Nov 13, 2026 week); unpaid rolls to Line of Credit; Finance Report with Week/Month view, Money in/out/internal, "
    "Rent & case management board, Monthly statement PDF check and Landlord/Employer invoice report check as sources of truth; resident advances; "
    "move money; NCN = $10 penalty + conduct points), Partner Engine (partners see only assigned residents and allowed cards), Doc Engine, Problems Inbox "
    "with 'Fix it with me' guided flows, Custom RBAC roles, PIN / Google sign-in. Subsidized Service Delivery: $75 per verified pillar ($37.50 program / "
    "$37.50 resident), never cash. Changes are built by an AI coding agent from prompts. "
    "STYLE: conversational, direct, brief, practical and specific to the screen. Plain words, no jargon, no markdown headings."
)
FIX_SYS = PLATFORM + (
    " MODE: fix or improve. Given the screen context and the conversation, if the request is too vague to act on, ask ONE short clarifying question. "
    "Otherwise give up to 3 practical options. Reply ONLY JSON: {\"reply\": \"one or two sentences\", \"question\": \"\" or a question, "
    "\"options\": [{\"id\": \"a\", \"title\": \"short\", \"how\": \"what changes, 1-2 sentences\", \"tradeoff\": \"1 sentence\"}], \"recommended\": \"a\"|\"\", "
    "\"why\": \"one sentence on the recommendation\", \"engine\": \"Resident Engine|Finance Engine|Partner Engine|Doc Engine|Main Desk|Platform\"}.")
PROMPT_SYS = PLATFORM + (
    " Write the exact prompt a super admin will paste to the AI coding agent to build the chosen option. Be specific: name the screen/card, the current "
    "behavior, the desired behavior, rules and edge cases, who can see it, what must not break, and how to verify. Plain text, numbered points allowed, "
    "no preamble. Reply ONLY JSON {\"prompt\": \"...\"}.")
ASK_SYS = PLATFORM + (
    " MODE: question. Answer in plain language using the screen context (numbers on screen) and platform knowledge. If the screen doesn't show enough, "
    "say what to open. 2-6 short sentences or a short list. Reply ONLY JSON {\"answer\": \"...\"}.")
COMBINE_SYS = PLATFORM + (
    " Merge these saved build items into ONE structured agent prompt for a single build session: a one-line goal, then numbered sections grouped by engine, "
    "each with screen, problem, root cause (when given), the change to make and how to verify; group items that share a root cause into one fix at the "
    "source and list connected engines to re-check; end with shared 'Do not break' and 'Test' lists. Remove duplicates, keep every "
    "requirement. Reply ONLY JSON {\"prompt\": \"...\"}.")
PLATFORM_SYS = (
    " SCOPE: PLATFORM. You also get the PLATFORM MAP, a LIVE SNAPSHOT and (when a resident is on screen) a cross-engine digest. Do not stop at what "
    "is visible: trace the problem from the screen where it appears to the engine/record/rule where it is actually caused (e.g. a Finance number that is "
    "wrong because a Resident Engine status, a missing invoice line, a document pack or an RBAC card list is wrong). Prefer fixes at the source over "
    "patches on the screen. Name other engines that the same root cause can affect. Use real collection/card names from the map; if unsure, say 'likely'. "
    "Add to your JSON a \"trace\": {\"appears_on\": \"screen/card where it shows\", \"root_cause\": {\"engine\": \"...\", \"where\": \"card / "
    "collection / rule\", \"why\": \"1-2 sentences\"}, \"connected\": [{\"engine\": \"...\", \"how\": \"1 sentence\"}]}. Every option MUST also carry "
    "\"where\": \"Engine · card/collection/rule where the change is made\" — options are {id, title, how, tradeoff, where}.")
PROMPT_PLATFORM_SYS = (
    " SCOPE: PLATFORM. The prompt must fix the issue AT THE SOURCE. Start with sections: 'Appears on', 'Root cause (engine · where · why)', "
    "'Connected engines to check' and then the change, rules, who can see it, what must not break (include the connected engines) and how to verify in "
    "every connected engine.")
REDACT = [(re.compile(r"\b\d{3}-?\d{2}-?\d{4}\b"), "[SSN]"), (re.compile(r"\b\d{10,11}\b"), "[phone]"),
          (re.compile(r"\b(?:DOB|Date of birth|Born)[:\s]*\S+", re.I), "[DOB]"), (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "[email]"),
          (re.compile(r"(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b"), "[phone]")]


class Screen(BaseModel):
    kind: str = "desk"
    title: str = "Main desk"
    text: str = ""
    path: str = ""
    context: dict = Field(default_factory=dict)


class Msg(BaseModel):
    role: Literal["user", "ally"]
    content: str = Field(max_length=4000)


class ChatIn(BaseModel):
    mode: Literal["fix", "ask"]
    scope: Literal["screen", "platform"] = "screen"
    screen: Screen
    messages: List[Msg]


class PromptIn(BaseModel):
    screen: Screen
    problem: str
    option: dict
    scope: Literal["screen", "platform"] = "screen"
    trace: dict = Field(default_factory=dict)


class SaveIn(BaseModel):
    screen: Screen
    engine: str = Field("Platform", max_length=60)
    problem: str = Field(..., min_length=3, max_length=4000)
    option: dict
    prompt: str = Field(..., min_length=10, max_length=20000)
    scope: Literal["screen", "platform"] = "screen"
    trace: dict = Field(default_factory=dict)


class PatchIn(BaseModel):
    done: Optional[bool] = None


class OrderIn(BaseModel):
    ids: List[str]


def _ctx(s: Screen) -> str:
    text = s.text[:7000]
    for rx, sub in REDACT:
        text = rx.sub(sub, text)
    keep = ("path", "kind", "title", "step", "resident_id", "resident_name", "open_windows")
    ctx = {k: str(v)[:300] for k, v in (s.context or {}).items() if k in keep and v}
    where = "; ".join(f"{k}: {v}" for k, v in ctx.items())
    return f"SCREEN: {s.title} (window kind: {s.kind}; page: {s.path})\nCONTEXT: {where or 'main desk'}\nWHAT'S ON SCREEN:\n{text}"


def _trace(t) -> dict:
    t = t if isinstance(t, dict) else {}
    rc = t.get("root_cause") if isinstance(t.get("root_cause"), dict) else {}
    con = [c for c in (t.get("connected") or []) if isinstance(c, dict)
           and str(c.get("engine") or "").strip().lower() != str(rc.get("engine") or "").strip().lower()][:6]
    return {"appears_on": str(t.get("appears_on") or "")[:300],
            "root_cause": {k: str(rc.get(k) or "")[:600] for k in ("engine", "where", "why")},
            "connected": [{"engine": str(c.get("engine") or "")[:60], "how": str(c.get("how") or "")[:300]} for c in con]}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/ally", tags=["ally-os"])

    async def _full(s: Screen, scope: str) -> str:
        if scope != "platform":
            return _ctx(s)
        from ally_platform import platform_context  # noqa: PLC0415
        return f"{_ctx(s)}\n\n{await platform_context(db, str((s.context or {}).get('resident_id') or ''))}"

    async def sa(user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Ally OS is for super admins")
        return user

    @r.post("/chat")
    async def chat(body: ChatIn, user=Depends(sa)):  # noqa: ARG001
        convo = "\n".join(f"{m.role.upper()}: {m.content}" for m in body.messages[-12:])
        plat = body.scope == "platform"
        sys = (FIX_SYS if body.mode == "fix" else ASK_SYS) + (PLATFORM_SYS if plat else "")
        out = await ask_json(sys, f"{await _full(body.screen, body.scope)}\n\nCONVERSATION:\n{convo}", fallback="answer" if body.mode == "ask" else "reply")
        extra = {"scope": body.scope, **({"trace": _trace(out.get("trace"))} if plat else {})}
        if body.mode == "ask":
            return {"answer": str(out.get("answer") or ""), **extra}
        opts = [{"id": str(o.get("id") or i), "title": str(o.get("title") or ""), "how": str(o.get("how") or ""), "tradeoff": str(o.get("tradeoff") or ""),
                 **({"where": str(o.get("where") or "")} if plat else {})}
                for i, o in enumerate((out.get("options") or [])[:3])]
        return {"reply": str(out.get("reply") or ""), "question": str(out.get("question") or ""), "options": opts,
                "recommended": str(out.get("recommended") or ""), "why": str(out.get("why") or ""), "engine": str(out.get("engine") or "Platform"), **extra}

    @r.post("/prompt")
    async def prompt(body: PromptIn, user=Depends(sa)):  # noqa: ARG001
        plat = body.scope == "platform"
        trace = f"\nTRACE: {json.dumps(body.trace)}" if plat and body.trace else ""
        out = await ask_json(PROMPT_SYS + (PROMPT_PLATFORM_SYS if plat else ""), f"{await _full(body.screen, body.scope)}\n\nPROBLEM: {body.problem}\nCHOSEN OPTION: {json.dumps(body.option)}{trace}")
        return {"prompt": str(out.get("prompt") or "").strip()}

    @r.get("/build-list")
    async def list_items(user=Depends(sa)):  # noqa: ARG001
        return {"items": await db[COLL].find({}, {"_id": 0}).sort([("done", 1), ("order", 1), ("created_at", -1)]).to_list(500)}

    @r.post("/build-list", status_code=201)
    async def save(body: SaveIn, user=Depends(sa)):
        first = await db[COLL].find_one({}, {"_id": 0, "order": 1}, sort=[("order", 1)])
        doc = {"id": uuid4().hex, "screen": {"kind": body.screen.kind, "title": body.screen.title, "path": body.screen.path}, "engine": body.engine or "Platform",
               "problem": body.problem.strip(), "option": body.option, "prompt": body.prompt.strip(), "done": False,
               "scope": body.scope, "trace": _trace(body.trace) if body.scope == "platform" else None,
               "order": (first or {}).get("order", 0) - 1, "created_at": datetime.now(timezone.utc).isoformat(), "created_by": user.get("name") or user.get("email")}
        await db[COLL].insert_one(dict(doc))
        return doc

    @r.patch("/build-list/{iid}")
    async def patch(iid: str, body: PatchIn, user=Depends(sa)):
        if body.done is None:
            raise HTTPException(status_code=422, detail="Nothing to change")
        res = await db[COLL].update_one({"id": iid}, {"$set": {"done": body.done, "done_at": datetime.now(timezone.utc).isoformat() if body.done else None,
                                                             "done_by": (user.get("name") or user.get("email")) if body.done else None}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Item not found")
        return {"ok": True}

    @r.delete("/build-list/{iid}")
    async def delete(iid: str, user=Depends(sa)):  # noqa: ARG001
        if not (await db[COLL].delete_one({"id": iid})).deleted_count:
            raise HTTPException(status_code=404, detail="Item not found")
        return {"ok": True}

    @r.put("/build-list/order")
    async def order(body: OrderIn, user=Depends(sa)):  # noqa: ARG001
        for i, iid in enumerate(body.ids):
            await db[COLL].update_one({"id": iid}, {"$set": {"order": i}})
        return {"ok": True}

    @r.post("/build-list/combine")
    async def combine(user=Depends(sa)):  # noqa: ARG001
        items = await db[COLL].find({"done": False}, {"_id": 0}).sort("order", 1).to_list(100)
        if not items:
            raise HTTPException(status_code=409, detail="No open items to combine")
        slim = [{"engine": x["engine"], "screen": x["screen"]["title"], "problem": x["problem"], "option": x["option"].get("title"), "prompt": x["prompt"],
                 **({"root_cause": x["trace"].get("root_cause"), "connected": x["trace"].get("connected")} if x.get("trace") else {})} for x in items]
        out = await ask_json(COMBINE_SYS, json.dumps(slim)[:24000])
        return {"prompt": str(out.get("prompt") or "").strip(), "count": len(items)}

    return r
