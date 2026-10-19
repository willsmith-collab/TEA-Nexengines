# Iter132: retest of resident card edit fixes (roadmap.baseline sync, vocation no-op/noise, document PHI lock) + regression of iter131
# Run: cd /app/backend && python -m pytest tests/test_resident_card_edits_iter132.py tests/test_resident_card_edits_iter131.py -n0 -v
import os
import asyncio
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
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
    ses = requests.Session()
    ses.headers.update({"Authorization": f"Bearer {r.json().get('token') or r.json().get('access_token')}"})
    return ses


def _voc():
    return mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "vocation": 1})).get("vocation") or {}


def _restore_voc(orig):
    mongo(lambda db: db.re_residents.update_one({"id": RID}, {"$set": {"vocation": orig}}))
    assert _voc() == orig


# ---------- Vocation: no-op save ----------
def test_vocation_noop_full_form_save(s):
    orig = _voc()
    rd = orig.get("readiness") or {}
    try:
        # simulate the frontend form which sends every field
        body = {"employer": orig.get("employer") or "", "trade_track": orig.get("trade_track") or "",
                "certifications": orig.get("certifications") or [], "verified_career_placement": bool(orig.get("verified_career_placement")),
                "readiness_status": rd.get("status") or "", "readiness_notes": rd.get("notes") or ""}
        r = s.patch(f"{API}/residents/{RID}/vocation", json=body)
        assert r.status_code == 200, r.text
        v = _voc()
        assert len(v.get("edits") or []) == len(orig.get("edits") or []), f"no-op save logged edit: {(v.get('edits') or [None])[-1]}"
        assert (v.get("readiness") or {}).get("updated_by") == rd.get("updated_by")
        assert (v.get("readiness") or {}).get("updated_at") == rd.get("updated_at")
        assert v.get("edited_at") == orig.get("edited_at")
    finally:
        _restore_voc(orig)


def test_vocation_employer_only_change(s):
    orig = _voc()
    rd = orig.get("readiness") or {}
    try:
        body = {"employer": "TEST_iter132_Employer", "trade_track": orig.get("trade_track") or "",
                "certifications": orig.get("certifications") or [], "verified_career_placement": bool(orig.get("verified_career_placement")),
                "readiness_status": rd.get("status") or "", "readiness_notes": rd.get("notes") or ""}
        r = s.patch(f"{API}/residents/{RID}/vocation", json=body)
        assert r.status_code == 200, r.text
        v = _voc()
        edits = v.get("edits") or []
        assert len(edits) == len(orig.get("edits") or []) + 1
        assert list(edits[-1]["changes"].keys()) == ["employer"], edits[-1]["changes"]
        assert edits[-1]["changes"]["employer"]["to"] == "TEST_iter132_Employer"
        assert (v.get("readiness") or {}).get("updated_at") == rd.get("updated_at")
    finally:
        _restore_voc(orig)


def test_vocation_none_to_blank_not_logged(s):
    orig = _voc()
    try:
        # force None/missing values then send blanks/false
        async def prep(db):
            await db.re_residents.update_one({"id": RID}, {"$set": {"vocation.employer": None, "vocation.verified_career_placement": None,
                                                                    "vocation.trade_track": None, "vocation.certifications": None}})
        mongo(prep)
        n = len(_voc().get("edits") or [])
        r = s.patch(f"{API}/residents/{RID}/vocation", json={"employer": "", "trade_track": "  ", "certifications": [], "verified_career_placement": False})
        assert r.status_code == 200, r.text
        assert len(_voc().get("edits") or []) == n, f"blank noise logged: {(_voc().get('edits') or [None])[-1]}"
    finally:
        _restore_voc(orig)


def test_vocation_readiness_change_logged(s):
    orig = _voc()
    rd = orig.get("readiness") or {}
    try:
        r = s.patch(f"{API}/residents/{RID}/vocation", json={"readiness_notes": (rd.get("notes") or "") + " TEST_iter132"})
        assert r.status_code == 200
        v = _voc()
        assert "readiness" in v["edits"][-1]["changes"]
        assert v["readiness"]["updated_at"] != rd.get("updated_at")
    finally:
        _restore_voc(orig)


# ---------- Documents: PHI lock ----------
@pytest.mark.parametrize("ptype", ["medical_record", "court_order"])
def test_document_phi_type_stays_phi(s, ptype):
    orig = mongo(lambda db: db.re_documents.find_one({"id": DOC_ID}, {"_id": 0}))
    try:
        r = s.patch(f"{API}/documents/{DOC_ID}", json={"document_type": ptype})
        assert r.status_code == 200 and r.json()["is_phi"] is True, r.text
        r = s.patch(f"{API}/documents/{DOC_ID}", json={"is_phi": False})
        assert r.status_code == 200, r.text
        assert r.json()["is_phi"] is True and r.json()["document_type"] == ptype
        g = mongo(lambda db: db.re_documents.find_one({"id": DOC_ID}, {"_id": 0, "is_phi": 1}))
        assert g["is_phi"] is True
    finally:
        mongo(lambda db: db.re_documents.replace_one({"id": DOC_ID}, orig))
        assert mongo(lambda db: db.re_documents.find_one({"id": DOC_ID}, {"_id": 0})) == orig


# ---------- Baseline -> roadmap.baseline sync ----------
def test_baseline_edit_syncs_roadmap_snapshot(s):
    orig_rec = mongo(lambda db: db.c2c_baseline_records.find_one({"resident_id": RID, "superseded_at": None}))
    orig_res = mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "roadmap": 1}))
    assert orig_rec
    assert orig_res["roadmap"]["baseline"].get("completed_at") == orig_rec["completed_at"], "snapshot completed_at != C2C record"
    q1 = next(a for a in orig_rec["answers"] if a["question_no"] == 1)
    q2 = next(a for a in orig_rec["answers"] if a["question_no"] == 2)
    newc = 4 if q1["current"] != 4 else 5
    newt = 9 if q2["target"] != 9 else 8
    try:
        r = s.patch(f"{API}/residents/{RID}/baseline/answers", json={"answers": [
            {"question_no": 1, "current": newc, "target": q1["target"]}, {"question_no": 2, "current": q2["current"], "target": newt}]})
        assert r.status_code == 200 and r.json()["changed"] == 2, r.text
        snap = s.get(f"{API}/residents/{RID}").json()["roadmap"]["baseline"]
        a1 = next(a for a in snap["answers"] if a["question_no"] == 1)
        a2 = next(a for a in snap["answers"] if a["question_no"] == 2)
        assert a1["current"] == newc and a1["gap"] == q1["target"] - newc
        assert a2["target"] == newt and a2["gap"] == newt - q2["current"]
        assert snap["pillar_summary"] == r.json()["record"]["pillar_summary"]
        # snapshot keeps its other fields (e.g., completed_at)
        assert snap["completed_at"] == orig_res["roadmap"]["baseline"]["completed_at"]
        print("snapshot keys before:", sorted(orig_res["roadmap"]["baseline"].keys()), "after:", sorted(snap.keys()))
        print("answer keys before:", sorted(orig_res["roadmap"]["baseline"]["answers"][0].keys()), "after:", sorted(snap["answers"][0].keys()))
    finally:
        async def restore(db):
            await db.c2c_baseline_records.replace_one({"_id": orig_rec["_id"]}, orig_rec)
            await db.re_residents.update_one({"id": RID}, {"$set": {"roadmap": orig_res["roadmap"]}})
        mongo(restore)
    assert mongo(lambda db: db.c2c_baseline_records.find_one({"_id": orig_rec["_id"]})) == orig_rec
    assert mongo(lambda db: db.re_residents.find_one({"id": RID}, {"_id": 0, "roadmap": 1})) == orig_res
