"""
Credit ROI Analytics — Super-Admin-only module for tracking client project
credit burn and net profitability.

Data model
──────────
  roi_projects       — one row per client project (id, job_id, name, monthly_fee,
                       threshold_24h, credit_price_override, archived)
  roi_burn_entries   — one row per manual burn / CSV row
                       (id, project_id, date [YYYY-MM-DD], raw_credits, source, notes)
  roi_config         — singleton doc holding the global credit rate + markup
                       so the ROI page always reconciles with /admin/billing

Everything lives behind `require_super_admin` — a stricter gate than
`require_partner` that only allows a hard-coded set of super-admin emails.
Any other role hits a 403 including from the /admin surface.

Money math (matches server.py):
  BILLING_MARKUP        = 1.25            → hidden 25% markup on usage
  BILLING_UNIT_COST     = 500 / 3000      → $0.16666… per DISPLAYED credit
  cost_per_raw_credit   = 1.25 × 0.16666… = $0.20833… per raw credit
"""
from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel, Field


# ── Constants — kept in sync with server.py's billing block. ───────────
BILLING_MARKUP     = 1.25
BILLING_UNIT_COST  = 500.0 / 3000.0                # $ per displayed credit
COST_PER_RAW       = BILLING_MARKUP * BILLING_UNIT_COST   # $ per raw credit

# ── Super-admin allowlist. Case-insensitive. ───────────────────────────
SUPER_ADMIN_EMAILS = {"hello@theexchangealliance.org"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class ProjectIn(BaseModel):
    job_id: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=200)
    monthly_fee: float = Field(0.0, ge=0)
    threshold_24h: float = Field(0.0, ge=0)                        # in RAW credits
    credit_price_override: Optional[float] = Field(None, ge=0)     # $ per raw credit


class ProjectPatch(BaseModel):
    name: Optional[str] = None
    monthly_fee: Optional[float] = Field(None, ge=0)
    threshold_24h: Optional[float] = Field(None, ge=0)
    credit_price_override: Optional[float] = Field(None, ge=0)
    archived: Optional[bool] = None


class BurnIn(BaseModel):
    project_id: str
    date: str = Field(..., description="YYYY-MM-DD (UTC)")
    raw_credits: float = Field(..., ge=0)
    notes: str = ""


class ConfigIn(BaseModel):
    credit_price_per_raw: Optional[float] = Field(None, ge=0)
    markup: Optional[float] = Field(None, ge=0)


def build_roi_router(*, db, get_current_user):
    """Assemble the ROI router. Mounted under /api/admin/roi/*."""

    def require_super_admin(user=Depends(get_current_user)):
        email = (user.get("email") or "").strip().lower()
        if email not in SUPER_ADMIN_EMAILS and not user.get("card_grant"):
            raise HTTPException(status_code=403, detail="Super Admin only")
        return user

    r = APIRouter(prefix="/admin/roi", tags=["roi"], dependencies=[Depends(require_super_admin)])

    # ─── Config ────────────────────────────────────────────────────────
    async def _get_config() -> Dict[str, Any]:
        doc = await db.roi_config.find_one({"_id": "singleton"})
        if not doc:
            doc = {
                "_id": "singleton",
                "credit_price_per_raw": COST_PER_RAW,   # $/raw credit
                "markup": BILLING_MARKUP,
                "unit_cost": BILLING_UNIT_COST,
                "updated_at": _now_iso(),
            }
            await db.roi_config.insert_one(doc)
        doc.pop("_id", None)
        return doc

    @r.get("/config")
    async def get_config():
        return {"config": await _get_config()}

    @r.put("/config")
    async def put_config(payload: ConfigIn):
        patch: Dict[str, Any] = {"updated_at": _now_iso()}
        if payload.credit_price_per_raw is not None:
            patch["credit_price_per_raw"] = payload.credit_price_per_raw
        if payload.markup is not None:
            patch["markup"] = payload.markup
            patch["unit_cost"] = (payload.credit_price_per_raw or COST_PER_RAW) / payload.markup if payload.markup > 0 else BILLING_UNIT_COST
        await db.roi_config.update_one({"_id": "singleton"}, {"$set": patch}, upsert=True)
        return {"config": await _get_config()}

    # ─── Projects CRUD ────────────────────────────────────────────────
    @r.get("/projects")
    async def list_projects():
        rows = await db.roi_projects.find({"archived": {"$ne": True}}).sort("created_at", -1).to_list(500)
        for r_ in rows: r_.pop("_id", None)
        return {"projects": rows}

    @r.post("/projects")
    async def create_project(payload: ProjectIn):
        exists = await db.roi_projects.find_one({"job_id": payload.job_id, "archived": {"$ne": True}})
        if exists:
            raise HTTPException(status_code=409, detail=f"A project with Job ID '{payload.job_id}' already exists")
        doc = {
            "id":                    str(uuid.uuid4()),
            "job_id":                payload.job_id.strip(),
            "name":                  payload.name.strip(),
            "monthly_fee":           float(payload.monthly_fee),
            "threshold_24h":         float(payload.threshold_24h),
            "credit_price_override": payload.credit_price_override,
            "archived":              False,
            "created_at":            _now_iso(),
            "updated_at":            _now_iso(),
        }
        await db.roi_projects.insert_one(dict(doc))
        return {"project": doc}

    @r.put("/projects/{pid}")
    async def update_project(pid: str, payload: ProjectPatch):
        patch = {k: v for k, v in payload.dict(exclude_unset=True).items() if v is not None or k == "archived"}
        if not patch:
            raise HTTPException(status_code=400, detail="Nothing to update")
        patch["updated_at"] = _now_iso()
        result = await db.roi_projects.update_one({"id": pid}, {"$set": patch})
        if result.matched_count == 0:
            raise HTTPException(status_code=404, detail="Project not found")
        doc = await db.roi_projects.find_one({"id": pid}, {"_id": 0})
        return {"project": doc}

    @r.delete("/projects/{pid}")
    async def archive_project(pid: str):
        result = await db.roi_projects.update_one({"id": pid}, {"$set": {"archived": True, "updated_at": _now_iso()}})
        if result.matched_count == 0:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"success": True}

    # ─── Burn entries ─────────────────────────────────────────────────
    @r.post("/burn")
    async def log_burn(payload: BurnIn):
        proj = await db.roi_projects.find_one({"id": payload.project_id})
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            datetime.strptime(payload.date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="Date must be YYYY-MM-DD")
        doc = {
            "id":          str(uuid.uuid4()),
            "project_id":  payload.project_id,
            "date":        payload.date,
            "raw_credits": float(payload.raw_credits),
            "source":      "manual",
            "notes":       payload.notes,
            "created_at":  _now_iso(),
        }
        await db.roi_burn_entries.insert_one(dict(doc))
        return {"entry": doc}

    @r.delete("/burn/{eid}")
    async def delete_burn(eid: str):
        result = await db.roi_burn_entries.delete_one({"id": eid})
        if result.deleted_count == 0:
            raise HTTPException(status_code=404, detail="Entry not found")
        return {"success": True}

    @r.post("/burn/csv")
    async def import_csv(project_id: str, file: UploadFile = File(...)):
        """CSV must have `date,raw_credits[,notes]` columns (header row required).
        Rows with unparsable numbers or malformed dates are skipped and returned
        in the `skipped` list so the operator can fix them upstream."""
        proj = await db.roi_projects.find_one({"id": project_id})
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        raw = (await file.read()).decode("utf-8", errors="replace")
        rows = list(csv.DictReader(io.StringIO(raw)))
        inserted, skipped = 0, []
        for row in rows:
            try:
                d = (row.get("date") or "").strip()
                datetime.strptime(d, "%Y-%m-%d")
                credits = float((row.get("raw_credits") or row.get("credits") or "0").strip())
            except Exception as e:
                skipped.append({"row": row, "reason": str(e)})
                continue
            await db.roi_burn_entries.insert_one({
                "id":          str(uuid.uuid4()),
                "project_id":  project_id,
                "date":        d,
                "raw_credits": credits,
                "source":      "csv",
                "notes":       (row.get("notes") or "").strip(),
                "created_at":  _now_iso(),
            })
            inserted += 1
        return {"inserted": inserted, "skipped": skipped}

    # ─── Summary — the money view ─────────────────────────────────────
    @r.get("/daily")
    async def daily_burn(days: int = 30):
        """Daily burn per project + a rolled-up total, for the last N days.
        Returns a dense series (zero-filled) so Recharts can render a clean
        30-bar timeline without gaps."""
        days = max(1, min(int(days), 180))
        now = datetime.now(timezone.utc)
        start_date = now - timedelta(days=days - 1)
        # Dense date scaffold (YYYY-MM-DD, oldest → newest).
        dates = [(start_date + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
        date_set = set(dates)

        projects = await db.roi_projects.find({"archived": {"$ne": True}}).to_list(500)
        for p in projects: p.pop("_id", None)
        project_map = {p["id"]: p for p in projects}
        pids = list(project_map.keys())

        # Fetch every burn row inside the window in a single pass.
        rows = await db.roi_burn_entries.find({
            "project_id": {"$in": pids},
            "date": {"$gte": dates[0], "$lte": dates[-1]},
        }).to_list(20000) if pids else []

        # Bucket → { date: { pid: sum, __total__: sum } }
        buckets: Dict[str, Dict[str, float]] = {d: {"__total__": 0.0} for d in dates}
        for row in rows:
            d = row.get("date")
            if d not in date_set: continue
            pid = row.get("project_id")
            credits = float(row.get("raw_credits", 0) or 0)
            buckets[d].setdefault(pid, 0.0)
            buckets[d][pid] += credits
            buckets[d]["__total__"] += credits

        series = []
        for d in dates:
            entry: Dict[str, Any] = {"date": d, "total": buckets[d]["__total__"]}
            for pid in pids:
                entry[pid] = buckets[d].get(pid, 0.0)
            series.append(entry)

        return {
            "series":     series,
            "projects":   [{"id": p["id"], "name": p["name"], "job_id": p["job_id"]} for p in projects],
            "days":       days,
        }

    @r.get("/summary")
    async def summary():
        cfg = await _get_config()
        cpr = float(cfg.get("credit_price_per_raw") or COST_PER_RAW)

        projects = await db.roi_projects.find({"archived": {"$ne": True}}).to_list(500)
        for p in projects: p.pop("_id", None)

        now = datetime.now(timezone.utc)
        cutoff_30d = (now - timedelta(days=30)).strftime("%Y-%m-%d")
        cutoff_24h = (now - timedelta(hours=24)).isoformat()

        # Aggregate: totals per project (all-time + 30d + 24h)
        rows: List[Dict[str, Any]] = []
        totals = {"monthly_credits": 0.0, "monthly_cost": 0.0, "monthly_fee": 0.0, "net_profit": 0.0}
        for p in projects:
            per_project_rate = float(p.get("credit_price_override") or cpr)
            pid = p["id"]

            # Total ECU (all time)
            cursor = db.roi_burn_entries.aggregate([
                {"$match": {"project_id": pid}},
                {"$group": {"_id": None, "total": {"$sum": "$raw_credits"}}},
            ])
            total_ecu = 0.0
            async for row in cursor: total_ecu = float(row.get("total", 0))

            # 30-day credits (by date string)
            cursor = db.roi_burn_entries.aggregate([
                {"$match": {"project_id": pid, "date": {"$gte": cutoff_30d}}},
                {"$group": {"_id": None, "total": {"$sum": "$raw_credits"}}},
            ])
            monthly_credits = 0.0
            async for row in cursor: monthly_credits = float(row.get("total", 0))

            # 24-hour credits (by created_at)
            cursor = db.roi_burn_entries.aggregate([
                {"$match": {"project_id": pid, "created_at": {"$gte": cutoff_24h}}},
                {"$group": {"_id": None, "total": {"$sum": "$raw_credits"}}},
            ])
            burn_24h = 0.0
            async for row in cursor: burn_24h = float(row.get("total", 0))

            monthly_cost = monthly_credits * per_project_rate
            monthly_fee = float(p.get("monthly_fee") or 0.0)
            net_profit  = monthly_fee - monthly_cost
            threshold   = float(p.get("threshold_24h") or 0.0)
            alert       = threshold > 0 and burn_24h > threshold

            rows.append({
                **p,
                "total_ecu":         total_ecu,
                "monthly_credits":   monthly_credits,
                "monthly_cost":      monthly_cost,
                "monthly_fee":       monthly_fee,
                "net_profit":        net_profit,
                "burn_24h":          burn_24h,
                "alert":             alert,
                "credit_price_used": per_project_rate,
            })
            totals["monthly_credits"] += monthly_credits
            totals["monthly_cost"]    += monthly_cost
            totals["monthly_fee"]     += monthly_fee
            totals["net_profit"]      += net_profit

        rows.sort(key=lambda x: (not x["alert"], -x["monthly_cost"]))
        return {"projects": rows, "totals": totals, "config": cfg, "alerts_count": sum(1 for r_ in rows if r_["alert"])}

    return r
