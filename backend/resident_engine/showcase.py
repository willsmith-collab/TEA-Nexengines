"""Platform Showcase (SA only): live platform numbers + a model resident (Marcus Webb) built from real resident averages,
the 12-segment script, and Coral narration cached in object storage."""
import asyncio
import hashlib
import logging
import statistics
import time
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from finance_engine.common import derive_balances

from .access import require_sa
from .showcase_script import SEGMENTS
from .welcome import narrate

log = logging.getLogger("showcase")
VOICES = ["coral", "sage", "alloy", "nova", "shimmer"]
SAMPLE = "Every person who walks through our doors carries a story. The Exchange Alliance turns that story into a plan, and that plan into lasting independence."
_cache: dict = {}


async def voice_of(db) -> str:
    v = await db.showcase_settings.find_one({"key": "voice"}, {"_id": 0, "voice": 1})
    return (v or {}).get("voice") or "coral"


async def speak(db, text: str, voice: str | None = None) -> bytes:
    v = voice or await voice_of(db)
    return await narrate(_path(text, v), f"openai_hd:{v}", f"openai:{v}", text)


def _d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


async def live(db) -> dict:
    hit = _cache.get("live")
    if hit and hit[1] > time.time():
        return hit[0]
    R = db.re_residents
    res = await R.find({}, {"_id": 0, "id": 1, "status": 1, "intake_date": 1, "archived_at": 1, "exit_reason": 1, "current_phase": 1, "vocation": 1}).to_list(5000)
    active = [r for r in res if r.get("status") == "active"]
    employed = [r for r in active if (r.get("vocation") or {}).get("employer") or any(p.get("status") == "working" for p in (r.get("vocation") or {}).get("placements") or [])]
    today = date.today()
    stays = [((_d(r.get("archived_at")) or today) - _d(r["intake_date"])).days / 7 for r in res if _d(r.get("intake_date"))]
    bals = [await derive_balances(r["id"], db) for r in active]
    pcs = await db.fin_paychecks.find({"gross_amount": {"$gt": 0}}, {"_id": 0, "resident_id": 1, "gross_amount": 1, "pay_period_end": 1}).to_list(20000)
    first = {}
    for p in pcs:
        if p["resident_id"] not in first or (p.get("pay_period_end") or "") < (first[p["resident_id"]].get("pay_period_end") or ""):
            first[p["resident_id"]] = p
    intake = {r["id"]: _d(r.get("intake_date")) for r in res}
    lag = [(_d(p.get("pay_period_end")) - intake[k]).days / 7 for k, p in first.items() if intake.get(k) and _d(p.get("pay_period_end")) and _d(p.get("pay_period_end")) >= intake[k]]
    loans = {}
    async for t in db.fin_transactions.find({"type": "loan_taken", "bucket": "loan"}, {"_id": 0, "resident_id": 1, "amount": 1}):
        loans[t["resident_id"]] = loans.get(t["resident_id"], 0) + abs(t.get("amount") or 0)
    pv = await db.re_pillar_assignments.count_documents({"status": "staff_assessed"})
    per = {}
    async for a in db.re_pillar_assignments.find({"status": "staff_assessed"}, {"_id": 0, "resident_id": 1}):
        per[a["resident_id"]] = per.get(a["resident_id"], 0) + 1
    stay_of = {r["id"]: ((_d(r.get("archived_at")) or today) - _d(r["intake_date"])).days / 7 for r in res if _d(r.get("intake_date"))}
    rates = [per.get(k, 0) / w for k, w in stay_of.items() if w >= 8]
    reached2 = len({h["resident_id"] async for h in db.re_phase_history.find({"to_phase": {"$in": ["II", "III", "IV"]}}, {"_id": 0, "resident_id": 1})})
    med = lambda xs, dflt: round(statistics.median(xs), 1) if xs else dflt  # noqa: E731
    weeks_all = sum(stays) or 1
    d = {
        "served": len(res), "active": len(active), "employed": len(employed), "employed_pct": round(100 * len(employed) / max(len(active), 1)),
        "savings_total": round(sum(max(b.get("savings", 0), 0) for b in bals)), "pillars_verified": pv, "paychecks": len(pcs),
        "docs_signed": await db.document_signatures.estimated_document_count(), "documents": await db.re_documents.count_documents({}),
        "sessions": await db.sch_events.count_documents({}), "partners": await db.par_partners.count_documents({}),
        "employers": len({p.get("employer") for p in await db.fin_paychecks.find({}, {"_id": 0, "employer": 1}).to_list(20000) if p.get("employer")}),
        "phase_advanced": reached2, "graduates": sum(1 for r in res if r.get("exit_reason") == "program_graduation"),
        "weeks_housed": round(weeks_all), "avg_stay_weeks": med(stays, 16), "first_pay_weeks": max(1, round(med(lag, 3))),
        "avg_gross": round(med([p["gross_amount"] for p in pcs], 450)),
        "p75_gross": round(statistics.quantiles([p["gross_amount"] for p in pcs], n=4)[2]) if len(pcs) > 4 else 600,
        "long_stay_weeks": round(statistics.quantiles([x for x in stays if x >= 8], n=4)[2]) if len([x for x in stays if x >= 8]) > 4 else 30, "avg_loc_peak": round(med([v for v in loans.values() if v > 0], 900)),
        "pillars_per_week": round(pv / weeks_all, 2) if weeks_all else 1, "pillar_rate": round(statistics.median(rates), 2) if rates else 0.6,
    }
    d["marcus"] = marcus(d)
    _cache["live"] = (d, time.time() + 6 * 3600)
    return d


def marcus(d: dict) -> dict:
    """A model resident on the real medians: first-paycheck lag, typical gross (rising to the 75th percentile), long-stay length and pillar rate.
    LOC covers $300/week until pay starts; after rent + CM, the rest splits 50% LOC / 25% savings / 25% checking, then 50 / 50 once the LOC is clear."""
    weeks = int(min(max(d["long_stay_weeks"], 26), 40))
    fp = d["first_pay_weeks"]
    gross, top = d["avg_gross"], max(d["p75_gross"], d["avg_gross"])
    loc, sav, pil = [], [], []
    bal, s, acc = 0.0, 0.0, 0.0
    paid_off, first = None, None
    for w in range(1, weeks + 1):
        if w <= fp:
            bal += 300
        else:
            g = gross + (top - gross) * min(1.0, (w - fp - 1) / max(weeks / 2 - fp, 1))
            r = max(g - 300, 0)
            pay = min(bal, round(r * 0.5)) if bal else 0
            save = round(r * 0.25) if bal else round((r - pay) * 0.5)
            first = first or {"gross": round(g), "repay": round(pay), "save0": round(save), "checking": round(r - pay - save)}
            bal = round(bal - pay, 2)
            s += save
            if bal <= 0 and paid_off is None:
                paid_off = w
        loc.append(round(bal))
        sav.append(round(s))
        acc += d["pillar_rate"]
        pil.append(int(acc) - sum(pil))
    first = first or {"gross": gross, "repay": 0, "save0": 0, "checking": 0}
    return {"weeks": weeks, "first_pay_week": fp + 1, **first, "rent": 175, "cm": 125, "top_gross": round(top), "loc_peak": max(loc),
            "loc_paid_week": paid_off or weeks, "savings_end": round(s), "pillars_total": sum(pil),
            "phase2_week": round(weeks * 0.33), "phase3_week": round(weeks * 0.66), "loc": loc, "savings": sav, "pillars": pil}


def fmt(d: dict) -> dict:
    m = d["marcus"]
    money = lambda v: f"${v:,.0f}"  # noqa: E731
    return {**{k: (f"{v:,}" if isinstance(v, int) else v) for k, v in d.items() if k != "marcus"},
            "savings_total": money(d["savings_total"]), "avg_gross": money(d["avg_gross"]),
            **{f"m_{k}": (money(v) if k in ("gross", "loc_peak", "savings_end", "checking", "repay", "top_gross", "save0") else v) for k, v in m.items() if not isinstance(v, list)}}


def _fill(x, f):
    if isinstance(x, str):
        return x.format_map(f) if "{" in x else x
    if isinstance(x, list):
        return [_fill(i, f) for i in x]
    if isinstance(x, dict):
        return {k: _fill(v, f) for k, v in x.items()}
    return x


FACTS = ("Platform facts you may use: append-only double-entry ledger (fin_transactions) is the only source of balances; corrections are counter entries with a reason; "
         "paycheck waterfall: rent $175/week, case management $125/week, then savings, then the resident's checking; line of credit covers rent and case management until paychecks arrive; "
         "field-level encryption; role- and card-level permissions; full audit trail; phases I (stabilize), II (build), III (launch); 30-question C2C baseline; 30-day stabilization roadmap answered in the PACT Life Pass and checked by AI; "
         "weekly pillar questions unlocked by a 5-part narrated homework lesson; staff verify pillars; each verified pillar = $75 service value split 50/50 program/resident; "
         "documents signed in-app and stored in secure object storage; partner portal with per-resident permissions; labor invoices to employers; scheduler with sessions assigned to residents; "
         "PACT Life Pass: PIN sign-in, narrated welcome tour, Money tab, Program tab (roadmap, pillar tasks, homework, vocation track, GED Pathway), calendar, documents.")
EXPAND = ("You write narration for a cinematic investor and community-leadership film about The Exchange Alliance platform, read aloud by a warm female narrator. "
          "Rewrite the given scene narration at about {n} words. Keep its sentences, meaning and order, and weave in new sentences that deepen THE SAME POINT: "
          "what it looks and feels like for a resident, a case manager, a funder or a partner, and why it matters. Do not bring in any topic the given narration doesn't mention; "
          "never recap other engines, the ledger, encryption or permissions unless this narration is about them. Tone: confident, clear, mission-driven, warm. "
          "Short spoken sentences, varied rhythm. No headings, lists, emojis or stage directions. Keep every {{placeholder}} in curly braces exactly as written. "
          "Do not invent numbers, statistics, names or features. The facts below are only so you never contradict the platform. "
          "Privacy voice: describe the platform as a secure bridge or switchboard between independent community partners, never a central repository, master record or tracking system; "
          "sharing is the participant's choice (residents may choose who can see their records); never imply care or food depends on using it; it is a coordination utility that cuts paperwork and redundant phone calls. Reply with the narration text only.")
_sem = asyncio.Semaphore(4)


def _key(base: str) -> str:
    return hashlib.sha1(base.encode()).hexdigest()[:20]


async def expand_all(db) -> int:
    """Grow each scene to ~5 minutes per segment once (LLM, cached in showcase_narration); placeholders stay live."""
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    import os  # noqa: PLC0415
    import uuid  # noqa: PLC0415
    have = {x["key"] async for x in db.showcase_narration.find({}, {"_id": 0, "key": 1})}

    async def one(seg, sc):
        base = sc["say"]
        if _key(base) in have:
            return
        n = round(720 / len(seg["scenes"]))
        async with _sem:
            for _ in range(2):
                try:
                    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"show-{uuid.uuid4().hex[:8]}",
                                   system_message=EXPAND.format(n=n) + " " + FACTS).with_model("openai", "gpt-6-luna")
                    out = (await asyncio.wait_for(chat.send_message(UserMessage(text=f"Segment: {seg['title']}\nNarration: {base}")), timeout=120)).strip()
                    if set(_ph(out)) - set(_ph(base)) or len(out.split()) < len(base.split()):
                        raise ValueError("placeholder drift or too short")
                    out.format_map({k: "" for k in _ph(out)})
                    await db.showcase_narration.update_one({"key": _key(base)}, {"$set": {"key": _key(base), "base": base, "text": out, "at": time.time()}}, upsert=True)
                    return
                except Exception as e:  # noqa: BLE001
                    log.warning("showcase expand failed: %s", e)
    await asyncio.gather(*[one(seg, sc) for seg in SEGMENTS for sc in seg["scenes"]])
    return await db.showcase_narration.count_documents({})


def _ph(t: str) -> list:
    import re  # noqa: PLC0415
    return re.findall(r"\{(\w+)\}", t)


async def script(db, d: dict) -> list:
    long = {x["key"]: x["text"] async for x in db.showcase_narration.find({}, {"_id": 0, "key": 1, "text": 1})}
    segs = [{**s, "scenes": [{**sc, "say": long.get(_key(sc["say"]), sc["say"])} for sc in s["scenes"]]} for s in SEGMENTS]
    return _fill(segs, fmt(d))


def _path(text: str, voice: str) -> str:
    return f"nex-engines/showcase/{hashlib.sha1((f'openai_hd:{voice}' + text).encode()).hexdigest()[:16]}.mp3"


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/sa/showcase", tags=["platform-showcase"])

    @r.get("")
    async def show(user=Depends(get_user)):
        require_sa(user, "open the Platform Showcase")
        d = await live(db)
        total = sum(len(x["scenes"]) for x in SEGMENTS)
        return {"data": d, "segments": await script(db, d), "voice": (await voice_of(db)).title(), "voice_key": await voice_of(db), "voices": VOICES,
                "expanded": min(await db.showcase_narration.count_documents({}), total), "total": total,
                "preparing": bool(_cache.get("preparing")), "recorded": _cache.get("recorded", 0)}

    @r.put("/voice/{voice}")
    async def set_voice(voice: str, user=Depends(get_user)):
        require_sa(user, "change the Platform Showcase voice")
        if voice not in VOICES:
            raise HTTPException(status_code=422, detail="Unknown voice")
        await db.showcase_settings.update_one({"key": "voice"}, {"$set": {"key": "voice", "voice": voice, "by": user.get("email"), "at": time.time()}}, upsert=True)
        return {"voice": voice}

    @r.get("/voice-sample/{voice}")
    async def sample(voice: str, user=Depends(get_user)):
        require_sa(user, "open the Platform Showcase")
        if voice not in VOICES:
            raise HTTPException(status_code=404, detail="Unknown voice")
        return Response(await speak(db, SAMPLE, voice), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    @r.get("/audio/{seg}/{scene}")
    async def audio(seg: int, scene: int, user=Depends(get_user)):
        require_sa(user, "open the Platform Showcase")
        segs = await script(db, await live(db))
        try:
            if seg < 0 or scene < 0:
                raise IndexError
            text = segs[seg]["scenes"][scene]["say"]
        except IndexError:
            raise HTTPException(status_code=404, detail="No such scene") from None
        return Response(await speak(db, text), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})

    @r.post("/prepare")
    async def prepare(user=Depends(get_user)):
        """Record every scene in the background so playback never waits."""
        require_sa(user, "prepare the Platform Showcase")
        if not _cache.get("preparing"):
            _cache["preparing"] = True
            _cache.pop("live", None)
            _cache["recorded"] = 0

            async def run():
                try:
                    await expand_all(db)
                    segs = await script(db, await live(db))
                    v = await voice_of(db)
                    for s in segs:
                        for sc in s["scenes"]:
                            try:
                                await speak(db, sc["say"], v)
                                _cache["recorded"] = _cache.get("recorded", 0) + 1
                            except Exception as e:  # noqa: BLE001
                                log.warning("showcase narration failed: %s", e)
                finally:
                    _cache["preparing"] = False
            asyncio.get_event_loop().create_task(run())
        return {"ok": True}

    return r


async def public_snapshot(db) -> dict:
    """Once-a-day frozen copy of the numbers and script, so public narration is recorded once and replayed."""
    today = date.today().isoformat()
    snap = await db.showcase_public.find_one({"key": "snapshot"}, {"_id": 0})
    voice = await voice_of(db)
    if snap and snap.get("day") == today and snap.get("voice") == voice:
        return snap
    _cache.pop("live", None)
    d = await live(db)
    snap = {"key": "snapshot", "day": today, "data": d, "segments": await script(db, d), "voice": voice}
    await db.showcase_public.replace_one({"key": "snapshot"}, snap, upsert=True)
    if not _cache.get("public_rec") == f"{today}:{voice}":
        _cache["public_rec"] = f"{today}:{voice}"

        async def rec():
            for s in snap["segments"]:
                for sc in s["scenes"]:
                    try:
                        await speak(db, sc["say"], snap["voice"])
                    except Exception as e:  # noqa: BLE001
                        log.warning("public showcase narration failed: %s", e)
        asyncio.get_event_loop().create_task(rec())
    return snap


def build_public(db) -> APIRouter:
    r = APIRouter(prefix="/public/showcase", tags=["platform-showcase-public"])

    @r.get("")
    async def public_show():
        s = await public_snapshot(db)
        return {"data": s["data"], "segments": s["segments"], "voice": s["voice"].title(), "day": s["day"]}

    @r.get("/audio/{seg}/{scene}")
    async def public_audio(seg: int, scene: int):
        s = await public_snapshot(db)
        try:
            if seg < 0 or scene < 0:
                raise IndexError
            text = s["segments"][seg]["scenes"][scene]["say"]
        except IndexError:
            raise HTTPException(status_code=404, detail="No such scene") from None
        return Response(await speak(db, text, s["voice"]), media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=3600"})

    return r
