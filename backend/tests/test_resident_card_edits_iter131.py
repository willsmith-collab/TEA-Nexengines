# Iter131: Campus Resident card Edit buttons — backend PATCH endpoints (vocation, phase, notes, check-ins, reviews, documents, baseline answers)
# Run: cd /app/backend && REACT_APP_BACKEND_URL=... python -m pytest tests/test_resident_card_edits_iter131.py -n0 -v
import os
import copy
import uuid
import asyncio
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/re"
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"  # Z-WILL SMITH
DOC_ID = "09eb1ecc-1dfe-4d58-8db1-b8f9af7dc8fd"


def mongo(coro_fn):
    async def run():
        cli = AsyncIOMotorClient(os.environ["MONGO_URL"])
        try:
            return await coro_fn(cli[os.environ["DB_NAME"]])
        finally:
            cli.close()
    return asyncio.run(run())


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ses = requests.Session()
    ses.headers.update({"Authorization": f"Bearer {tok}"})
    return ses


# ---------- Vocation ----------
def test_vocation_edit_and_restore(s):
    orig = mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "vocation": 1}))["vocation"]
    try:
        r = s.patch(f"{API}/residents/{RID}/vocation", json={"employer": "TEST_Employer", "trade_track": "TEST_track", "certifications": ["OSHA 10", " ", "Forklift "],
                                                              "verified_career_placement": True, "readiness_status": "work_ready", "readiness_notes": "TEST notes"})
        assert r.status_code == 200, r.text
        v = r.json()["vocation"]
        assert v["employer"] == "TEST_Employer" and v["trade_track"] == "TEST_track"
        assert v["certifications"] == ["OSHA 10", "Forklift"]
        assert v["verified_career_placement"] is True
        assert v["readiness"]["status"] == "work_ready" and v["readiness"]["notes"] == "TEST notes"
        assert len(v["edits"]) >= 1 and "employer" in v["edits"][-1]["changes"]
        g = s.get(f"{API}/residents/{RID}").json()
        assert g["vocation"]["employer"] == "TEST_Employer"
        # no-op save should not add a new edit entry (except readiness timestamps)
        n = len(v["edits"])
        r2 = s.patch(f"{API}/residents/{RID}/vocation", json={"employer": "TEST_Employer"})
        assert len(r2.json()["vocation"]["edits"]) == n
    finally:
        mongo(lambda db: db.re_residents.update_one({"id": RID}, {"$set": {"vocation": orig}}))
    after = mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "vocation": 1}))["vocation"]
    assert after == orig


def test_vocation_unchanged_readiness_logs_change(s):
    """Frontend always sends readiness_status/notes; check whether an unchanged readiness creates a spurious edit."""
    orig = mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "vocation": 1}))["vocation"]
    try:
        rd = orig.get("readiness") or {}
        r = s.patch(f"{API}/residents/{RID}/vocation", json={"employer": orig.get("employer"), "readiness_status": rd.get("status"), "readiness_notes": rd.get("notes")})
        v = r.json()["vocation"]
        spurious = len(v.get("edits") or []) > len(orig.get("edits") or [])
        print("SPURIOUS readiness edit logged on unchanged save:", spurious, (v.get("edits") or [{}])[-1] if spurious else "")
        assert not spurious, "Unchanged save logged an edit and overwrote readiness.updated_by/updated_at"
    finally:
        mongo(lambda db: db.re_residents.update_one({"id": RID}, {"$set": {"vocation": orig}}))


# ---------- Phase ----------
def test_phase_transition_and_revert(s):
    orig = mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "current_phase": 1, "updated_at": 1, "history": 1}))
    before_ids = {h["id"] for h in s.get(f"{API}/phase-history", params={"resident_id": RID}).json()["history"]}
    to = "II" if orig["current_phase"] != "II" else "III"
    try:
        r = s.post(f"{API}/phase-history", json={"resident_id": RID, "to_phase": to, "reason": "TEST iter131"})
        assert r.status_code in (200, 201), r.text
        assert s.get(f"{API}/residents/{RID}").json()["current_phase"] == to
        r = s.post(f"{API}/phase-history", json={"resident_id": RID, "to_phase": orig["current_phase"], "reason": "TEST iter131 revert"})
        assert r.status_code in (200, 201), r.text
        assert s.get(f"{API}/residents/{RID}").json()["current_phase"] == orig["current_phase"]
    finally:
        async def clean(db):
            await db.re_phase_history.delete_many({"resident_id": RID, "id": {"$nin": list(before_ids)}})
            await db.re_residents.update_one({"id": RID}, {"$set": orig})
        mongo(clean)


# ---------- Notes ----------
def test_note_edit_keeps_history(s):
    r = s.post(f"{API}/case-notes", json={"resident_id": RID, "body": "TEMP_iter131 original", "category": "general"})
    assert r.status_code in (200, 201), r.text
    nid = r.json()["id"]
    try:
        cats = s.get(f"{API}/case-notes", params={"resident_id": RID}).json()["categories"]
        newcat = next(c for c in cats if c != "general")
        r = s.patch(f"{API}/case-notes/{nid}", json={"body": "TEMP_iter131 edited", "category": newcat})
        assert r.status_code == 200, r.text
        n = r.json()
        assert n["body"] == "TEMP_iter131 edited" and n["category"] == newcat and n.get("edited_at")
        h = n["history"][-1]
        assert h["action"] == "edited" and h["changes"]["body"]["from"] == "TEMP_iter131 original"
        assert s.patch(f"{API}/case-notes/{nid}", json={"body": "  "}).status_code == 422
    finally:
        s.patch(f"{API}/case-notes/{nid}/archive", json={"reason": "TEMP test cleanup"})


# ---------- Check-ins ----------
def test_checkin_edit_and_delete(s):
    r = s.post(f"{API}/check-ins/submit", json={"resident_id": RID, "type": "wellness", "status": "good", "notes": "TEMP_iter131"})
    assert r.status_code in (200, 201), r.text
    cid = r.json()["id"]
    try:
        types = s.get(f"{API}/check-ins", params={"resident_id": RID}).json()["types"]
        st = next(x for x in types["wellness"] if x != "good")
        r = s.patch(f"{API}/check-ins/{cid}", json={"status": st, "notes": "TEMP_iter131 edited"})
        assert r.status_code == 200 and r.json()["status"] == st and r.json()["notes"] == "TEMP_iter131 edited"
        assert s.patch(f"{API}/check-ins/{cid}", json={"status": "bogus"}).status_code == 422
    finally:
        assert s.delete(f"{API}/check-ins/{cid}").status_code == 200


# ---------- Reviews ----------
def test_review_edit_temp(s):
    rv = {"id": f"TEST_{uuid.uuid4().hex}", "resident_id": RID, "resident_name": "Z-WILL SMITH", "days": 7, "summary": "TEST summary",
          "counts": {}, "answer_scores": [], "note": None, "reviewed_by": {"name": "t"}, "reviewed_at": "2026-01-01T00:00:00+00:00"}
    mongo(lambda db: db.re_resident_reviews.insert_one(dict(rv)))
    try:
        r = s.patch(f"{API}/residents/{RID}/reviews/{rv['id']}", json={"summary": " TEST summary 2 ", "note": "TEST staff note"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["summary"] == "TEST summary 2" and d["note"] == "TEST staff note" and d.get("edited_at")
        assert d["history"][-1]["changes"]["summary"]["from"] == "TEST summary"
        lst = s.get(f"{API}/residents/{RID}/reviews").json()["reviews"]
        assert any(x["id"] == rv["id"] and x["summary"] == "TEST summary 2" for x in lst)
        assert s.patch(f"{API}/residents/{RID}/reviews/{rv['id']}", json={"summary": "   "}).status_code == 422
        assert s.patch(f"{API}/residents/wrong-rid/reviews/{rv['id']}", json={"summary": "x"}).status_code == 404
    finally:
        mongo(lambda db: db.re_resident_reviews.delete_one({"id": rv["id"]}))


# ---------- Documents ----------
def test_document_edit_and_restore(s):
    orig = mongo(lambda db: db.re_documents.find_one({"id": DOC_ID}, {"_id": 0}))
    try:
        r = s.patch(f"{API}/documents/{DOC_ID}", json={"label": "TEST label", "document_type": "lease", "is_phi": False})
        assert r.status_code == 200, r.text
        assert r.json()["label"] == "TEST label" and r.json()["document_type"] == "lease" and r.json()["is_phi"] is False
        assert "storage_path" not in r.json()
        r = s.patch(f"{API}/documents/{DOC_ID}", json={"document_type": "medical_record", "is_phi": False})
        assert r.status_code == 200 and r.json()["is_phi"] is True, "PHI type must force is_phi"
        assert s.patch(f"{API}/documents/{DOC_ID}", json={"document_type": "bogus"}).status_code == 422
        r = s.patch(f"{API}/documents/{DOC_ID}", json={"label": "   "})
        assert r.json()["label"] == "TEST label"
        # PHI-type doc with is_phi:false and no type change -> should stay PHI
        r = s.patch(f"{API}/documents/{DOC_ID}", json={"is_phi": False})
        print("medical_record after is_phi:false ->", r.json().get("document_type"), r.json().get("is_phi"))
        lst = s.get(f"{API}/documents", params={"resident_id": RID}).json()["documents"]
        assert any(x["id"] == DOC_ID for x in lst)
        assert r.json()["is_phi"] is True, "PHI-type document can be un-flagged via is_phi:false"
    finally:
        mongo(lambda db: db.re_documents.replace_one({"id": DOC_ID}, orig))
        assert mongo(lambda db: db.re_documents.find_one({"id": DOC_ID}, {"_id": 0})) == orig


# ---------- Baseline answers ----------
def _cur_rec(db):
    return db.c2c_baseline_records.find_one({"resident_id": RID, "superseded_at": None}, {"_id": 0})


def test_baseline_staff_edit_and_restore(s):
    orig_rec = mongo(lambda db: db.c2c_baseline_records.find_one({"resident_id": RID, "superseded_at": None}))
    orig_res = mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "roadmap": 1}))
    assert orig_rec, "Z-WILL has no current C2C record"
    q1 = next(a for a in orig_rec["answers"] if a["question_no"] == 1)
    newc = 4 if q1["current"] != 4 else 5
    try:
        r = s.patch(f"{API}/residents/{RID}/baseline/answers", json={"answers": [{"question_no": 1, "current": newc, "target": q1["target"]}]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["changed"] == 1
        a1 = next(a for a in d["record"]["answers"] if a["question_no"] == 1)
        assert a1["current"] == newc and a1["gap"] == q1["target"] - newc
        assert d["record"]["pillar_summary"] != orig_rec["pillar_summary"]
        assert d["record"]["edits"][-1]["changes"][0]["from"]["current"] == q1["current"]
        assert s.patch(f"{API}/residents/{RID}/baseline/answers", json={"answers": [{"question_no": 1, "current": 11, "target": 5}]}).status_code == 422
        # Roadmap tab renders resident.roadmap.baseline — check it is in sync
        snap = s.get(f"{API}/residents/{RID}").json().get("roadmap", {}).get("baseline", {})
        s1 = next((a for a in snap.get("answers", []) if a["question_no"] == 1), {})
        print("roadmap.baseline q1 after C2C edit:", s1.get("current"), "expected", newc)
        assert s1.get("current") == newc, "re_residents.roadmap.baseline snapshot NOT updated -> Roadmap tab shows stale scores"
    finally:
        async def restore(db):
            await db.c2c_baseline_records.replace_one({"_id": orig_rec["_id"]}, orig_rec)
            await db.re_residents.update_one({"id": RID}, {"$set": {"roadmap": orig_res["roadmap"]}})
        mongo(restore)
    after = mongo(lambda db: db.c2c_baseline_records.find_one({"_id": orig_rec["_id"]}))
    assert after == orig_rec


def test_baseline_404_without_baseline(s):
    r = s.patch(f"{API}/residents/nonexistent-rid/baseline/answers", json={"answers": []})
    assert r.status_code == 404
