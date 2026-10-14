"""Legacy Vocation tab import for one resident: builds re_residents.vocation (read-only snapshot) from the old
resident record + vocational_placements / resident_jobs / resident_employment_schedules. Usage: python ... <resident_id>"""
import json
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from resident_engine.access import history_entry  # noqa: E402

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
LEGACY = "/app/backend/legacy_cache/residents_export.json"
VENDORS = {v["id"]: v for v in json.load(open("/app/backend/legacy_cache/labor_invoice_vendors.json"))["documents"]}
SPELLING = {"KIINGSTON-HILTON": "KINGSTON-HILTON"}
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
NOT_FOUND = "Employer not found"


def fix(x):
    if isinstance(x, str):
        for bad, good in SPELLING.items():
            x = x.replace(bad, good)
        return x
    if isinstance(x, dict):
        return {k: fix(v) for k, v in x.items()}
    if isinstance(x, list):
        return [fix(v) for v in x]
    return x


def employer(vid, missing):
    if not vid:
        return None
    v = VENDORS.get(vid)
    if not v:
        missing.add(vid)
        return NOT_FOUND
    return v["name"]


def week(s, missing):
    t = s.get("weekly_template") or {}
    days = [{"day": d, "start": t[d].get("start_time"), "end": t[d].get("end_time"),
             "employer": employer(t[d].get("employer_vendor_id"), missing) or s.get("employer_name"),
             "actual_hours": t[d].get("actual_hours")}
            for d in DAYS if (t.get(d) or {}).get("scheduled") and not t[d].get("is_off")]
    return {"week": s.get("week_identifier"), "days": days}


def build(q: dict) -> dict:
    rid = q["id"]
    sprint = dict(q.get("vocational_sprint") or {})
    phases = {k: v for k, v in sprint.items() if k.startswith("phase_") and isinstance(v, dict)}
    sched = list(db.resident_employment_schedules.find({"resident_id": rid}, {"_id": 0}).sort("week_identifier", -1))
    missing = set()
    jobs = [{**{k: j.get(k) for k in ("title", "hourly_rate", "status", "is_primary", "started_at", "ended_at", "notes")},
             "employer_vendor_id": j.get("employer_vendor_id"), "employer": employer(j.get("employer_vendor_id"), missing)}
            for j in db.resident_jobs.find({"resident_id": rid, "deleted_at": None}, {"_id": 0})]
    weeks = [week(s, missing) for s in sched]
    return fix({
        "source": "legacy exchange-landing", "imported_at": datetime.now(timezone.utc).isoformat(),
        "trade_track": q.get("trade_track"), "employer": q.get("employer"), "certifications": q.get("certifications") or [],
        "readiness": {"status": q.get("readiness_status"), "notes": q.get("readiness_notes"),
                      "updated_at": q.get("readiness_updated_at"), "updated_by": q.get("readiness_updated_by_email")},
        "work_ready": {"value": bool(q.get("work_ready")), "note": q.get("work_ready_note") or None,
                       "set_at": q.get("work_ready_set_at"), "set_by": q.get("work_ready_set_by_email")},
        "verified_career_placement": bool(q.get("verified_career_placement")),
        "sprint": {"status": q.get("vocational_sprint_status"), "days_idle": q.get("vocational_sprint_days_idle"),
                   "last_green": q.get("last_vocational_green_stamp"), "phases": phases,
                   "updated_by": sprint.get("updated_by_name") or sprint.get("updated_by_email"), "updated_at": sprint.get("updated_at")},
        "placements": [{k: p.get(k) for k in ("vocational_track", "status", "placement_partner", "start_date", "end_date", "notes")}
                       for p in db.vocational_placements.find({"resident_id": rid, "deleted_at": None}, {"_id": 0})],
        "jobs": jobs, "schedule_records": len(sched), "schedules": weeks,
        "unresolved_employer_ids": sorted(missing),
    })


def main(rid: str) -> None:
    q = next(x for x in json.load(open(LEGACY))["documents"] if x["id"] == rid)
    voc = build(q)
    entry = history_entry({"id": None, "name": "legacy migration", "email": None, "role": "super_admin"}, "profile_edit",
                          None, None, "Legacy migration · Vocation tab imported")
    db.re_residents.update_one({"id": rid}, {"$set": {"vocation": voc}, "$push": {"history": entry}})
    if voc["unresolved_employer_ids"]:
        print("FLAG: employer IDs not found in legacy vendors:", voc["unresolved_employer_ids"])
    db.sys_migration_log.insert_one({"run_id": f"vocation_{rid[:8]}_{voc['imported_at'][:19]}", "collection": "residents (Vocation tab)", "target_collection": "re_residents.vocation",
                                     "records_read": 1 + len(voc["placements"]) + len(voc["jobs"]) + voc["schedule_records"],
                                     "records_written": 1, "unmatched_count": 0, "skipped_count": 0, "timestamp": voc["imported_at"]})
    print(json.dumps(voc, default=str)[:1500])


if __name__ == "__main__":
    main(sys.argv[1])
