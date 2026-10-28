"""Rent & case management check: every app entry that counts toward a month's rent / case management collected, side by
side with that month's statement PDF lines, so the super admin sees what's extra or missing and archives / deletes extras."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, now, require_super
from .dues import OVR, _paid
from .flow import friday, month_range
from .statements import COLL, _norm, _refs, _remove, _residents


class ActIn(BaseModel):
    month: str
    key: str
    action: str  # archive | delete | keep | reopen
    note: str = ""


def _r(v) -> float:
    return round(v or 0, 2)


async def _statement(db, month: str) -> Optional[dict]:
    return await db[COLL].find_one({"header.month": month, "status": "ready", "archived": {"$ne": True}}, {"_id": 0}, sort=[("locked", -1), ("created_at", -1)])


def _pdf_groups(st: dict, res: dict) -> list:
    groups = {}
    for x in st["lines"]:
        if x["kind"] not in ("rent", "cm") or x.get("removed"):
            continue
        k = x["reference"] or f"{_norm(x['resident'])}:{x['date_moved'] or x['date_earned']}"
        g = groups.setdefault(k, {"key": k, "ref": x["reference"], "resident": x["resident"], "rid": (res.get(_norm(x["resident"])) or {}).get("id"),
                                  "date": x["date_moved"] or x["date_earned"], "rent": 0.0, "cm": 0.0, "lines": []})
        g[x["kind"]] += x["amount"]
        g["lines"].append(x["n"])
    return list(groups.values())


async def _app_entries(db, f: date, t: date) -> list:
    out = []
    for rid, wk in (await _paid(db)).items():
        for w, v in wk.items():
            if f <= w <= t:
                out += [{**x, "rid": rid, "week": w.isoformat()} for x in v["refs"] if (x.get("rent") or 0) + (x.get("cm") or 0) + (x.get("rent_pending") or 0) + (x.get("cm_pending") or 0) > 0.005]
    out = [x for x in out if (x.get("rent") or 0) + (x.get("cm") or 0) > 0.005] + [{**x, "awaiting_only": True} for x in out if (x.get("rent") or 0) + (x.get("cm") or 0) <= 0.005]
    pcs = {p["id"]: p async for p in db[C["paychecks"]].find({"id": {"$in": [x["id"] for x in out if x["kind"] == "paycheck"]}}, {"_id": 0, "id": 1, "legacy": 1, "statement_ref": 1})}
    for x in out:
        p = pcs.get(x["id"]) or {}
        x["refs"] = _refs(x["id"], (p.get("legacy") or {}).get("source_id"), (p.get("legacy") or {}).get("id")) | ({p["statement_ref"]} if p.get("statement_ref") else set())
    return out


def _fund(e: dict) -> dict:
    return {"funding": e.get("funding") or "received", "invoice_id": e.get("invoice_id"), "rent_pending": _r(e.get("rent_pending") or 0), "cm_pending": _r(e.get("cm_pending") or 0)}


def _amt(e: dict, k: str, st: str) -> float:
    pending = (e.get("funding") or "received") == "pending_employer"
    if st == "received":
        return 0.0 if pending else e.get(k) or 0
    return (e.get(k) or 0) + (e.get(f"{k}_pending") or 0) if pending else 0.0


def _near(e: dict, g: dict) -> bool:
    return bool(g["date"]) and abs((date.fromisoformat(e["week"]) - friday(date.fromisoformat(g["date"]))).days) <= 7


async def check(db, month: str) -> dict:
    fs, ts = month_range(month)
    st = await _statement(db, month)
    if not st:
        return {"month": month, "statement": None, "items": [], "counts": {}, "totals": {}}
    res = await _residents(db)
    name_of = {v["id"]: v["name"] for v in res.values()}
    groups, entries = _pdf_groups(st, res), await _app_entries(db, date.fromisoformat(fs), date.fromisoformat(ts))
    awaiting = [e for e in entries if e.get("awaiting_only")]
    entries = [e for e in entries if not e.get("awaiting_only")]
    used, items = set(), []
    same = lambda e, g: abs(e["rent"] - g["rent"]) < 0.01 and abs(e["cm"] - g["cm"]) < 0.01  # noqa: E731
    for g in groups:
        mine = [e for e in entries if id(e) not in used and e["rid"] == g["rid"]]
        e = next((e for e in mine if g["ref"] and g["ref"] in e["refs"]), None) or next((e for e in mine if same(e, g) and _near(e, g)), None) \
            or next((e for e in mine if _near(e, g)), None)
        it = {"key": f"dues:pdf:{g['key']}", "resident": g["resident"], "resident_id": g["rid"], "date": g["date"], "reference": g["ref"], "lines": g["lines"],
              "pdf": {"rent": _r(g["rent"]), "cm": _r(g["cm"])}}
        if e:
            used.add(id(e))
            diffs = [k for k in ("rent", "cm") if abs(e[k] - g[k]) > 0.005]
            it.update(state="diff" if diffs else "match", diffs=diffs, type=e["kind"], label=e["label"], app={"kind": e["kind"], "id": e["id"], "week": e["week"], "rent": _r(e["rent"]), "cm": _r(e["cm"]), **_fund(e)})
        else:
            it.update(state="pdf_only", type="paycheck", label="Rent / case management withheld from a paycheck")
        items.append(it)
    for e in entries:
        if id(e) not in used:
            items.append({"key": f"dues:app:{e['kind']}:{e['id']}:{e['rid']}", "state": "app_only", "type": e["kind"], "resident": name_of.get(e["rid"], "—"), "resident_id": e["rid"],
                          "date": e["week"], "label": e["label"], "app": {"kind": e["kind"], "id": e["id"], "week": e["week"], "rent": _r(e["rent"]), "cm": _r(e["cm"]), **_fund(e)}})
    resol = st.get("resolutions") or {}
    for it in items:
        if it["key"] in resol:
            it["resolved"] = resol[it["key"]]
    counts = {k: sum(1 for x in items if x["state"] == k and not x.get("resolved")) for k in ("diff", "pdf_only", "app_only", "match")}
    counts["resolved"] = sum(1 for x in items if x.get("resolved"))
    totals = {"pdf_rent": _r(sum(g["rent"] for g in groups)), "pdf_cm": _r(sum(g["cm"] for g in groups)),
              "app_rent": _r(sum(e["rent"] for e in entries)), "app_cm": _r(sum(e["cm"] for e in entries)),
              **{f"app_{k}_{st}": _r(sum(_amt(e, k, st) for e in entries)) for k in ("rent", "cm") for st in ("received", "pending")}}
    for k in ("rent", "cm"):
        totals[f"app_{k}_pending"] = _r(totals[f"app_{k}_pending"] + sum(e.get(f"{k}_pending") or 0 for e in awaiting))
    order = {"app_only": 0, "diff": 1, "pdf_only": 2, "match": 3}
    return {"month": month, "statement": {"id": st["id"], "filename": st.get("filename"), "locked": bool(st.get("locked"))}, "counts": counts, "totals": totals,
            "items": sorted(items, key=lambda x: (order[x["state"]], x["resident"] or "", x["date"] or "")),
            "awaiting": [{"resident": name_of.get(e["rid"], "—"), "resident_id": e["rid"], "week": e["week"], "label": e["label"], "invoice_id": e.get("invoice_id"),
                          "rent_pending": _r(e.get("rent_pending") or 0), "cm_pending": _r(e.get("cm_pending") or 0)} for e in awaiting]}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/dues-check", tags=["finance-flow"])

    @r.get("")
    async def get_check(month: str, user=Depends(get_user)):
        require_super(user, "check rent and case management against the statement")
        return await check(db, month)

    @r.post("/act")
    async def act(body: ActIn, user=Depends(get_user)):
        require_super(user, "fix rent and case management entries")
        d = await check(db, body.month)
        it = next((x for x in d["items"] if x["key"] == body.key), None)
        if not it:
            raise HTTPException(status_code=404, detail="That entry changed — reload the check")
        sid, kind = d["statement"]["id"], (it.get("app") or {}).get("kind")
        if body.action in ("keep", "reopen"):
            op = {"$set": {f"resolutions.{body.key}": {"action": "kept", "note": body.note, "by": actor(user), "at": now()}}} if body.action == "keep" else {"$unset": {f"resolutions.{body.key}": ""}}
            await db[COLL].update_one({"id": sid}, op)
        elif body.action in ("archive", "delete") and kind == "paycheck":
            await _remove(db, user, {"app": {"kind": "paychecks", "id": it["app"]["id"]}}, body.action, body.note or "Rent / case management not in the statement")
        elif body.action in ("archive", "delete") and kind == "override":
            if body.action == "archive":
                await db[OVR].update_one({"id": it["app"]["id"]}, {"$set": {"deleted_at": now(), "deleted_by": actor(user), "delete_reason": body.note or "Not in the statement"}})
            else:
                await db[OVR].delete_one({"id": it["app"]["id"]})
                await db.sys_deletion_log.insert_one({"at": now(), "by": actor(user), "kind": OVR, "count": 1, "items": [{"id": it["app"]["id"]}], "via": "dues_check"})
        elif body.action in ("archive", "delete") and kind == "invoice":
            raise HTTPException(status_code=422, detail="This comes from an employer labor invoice — fix or void it on the invoice")
        else:
            raise HTTPException(status_code=422, detail=f"Can't {body.action} this entry")
        await db[COLL].update_one({"id": sid}, {"$push": {"log": {"key": body.key, "action": body.action, "note": body.note, "by": actor(user), "at": now(), "via": "dues_check"}}})
        return {"ok": True}

    return r
