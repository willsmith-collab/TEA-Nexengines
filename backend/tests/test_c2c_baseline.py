# C2C Baseline (30 questions): questions, portal draft/submit, staff view, roadmap snapshot
import os

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
PHONE, PIN = "8435557701", "482913"
mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def full(cur=4, tgt=8):
    return [{"question_no": n, "current": cur, "target": tgt, "narrative": f"TEST why answer number {n} long enough"} for n in range(1, 31)]


@pytest.fixture(scope="session")
def H():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def res(H):
    r = requests.post(f"{API}/re/residents", headers=H, json={"first_name": "TEST_Base", "last_name": "QA", "intake_date": "2026-06-01"})
    assert r.status_code in (200, 201), r.text
    rid = r.json().get("id") or r.json().get("resident", {}).get("id")
    p = requests.post(f"{API}/re/residents/{rid}/lifepass-pin", headers=H, json={"pin": PIN, "phone": PHONE})
    assert p.status_code == 200, p.text
    lg = requests.post(f"{API}/lp/auth/login-pin", json={"identifier": PHONE, "pin": PIN})
    assert lg.status_code == 200, lg.text
    tok = lg.json()["token"]
    yield {"rid": rid, "token": tok}
    for c in ("c2c_baseline_records", "c2c_baseline_drafts", "re_portal_tokens", "lp_pin_attempts"):
        mongo[c].delete_many({"resident_id": rid})
    mongo.re_residents.delete_one({"id": rid})


class TestQuestions:
    def test_questions(self):
        r = requests.get(f"{API}/re/baseline/questions")
        assert r.status_code == 200
        d = r.json()
        assert d["version"] == "c2c-v1" and len(d["questions"]) == 30 and d["min_why"] == 20
        assert [q["pillar"] for q in d["questions"]].count("health") == 10
        assert d["questions"][10]["pillar"] == "wealth" and d["questions"][20]["pillar"] == "spiritual"
        assert set(d["pillars"]) == {"health", "wealth", "spiritual"}


class TestPortalFlow:
    def test_bad_token(self):
        r = requests.get(f"{API}/re/portal/resident/baseline", params={"token": "rp_bogus"})
        assert r.status_code in (401, 403, 404), r.status_code

    def test_initial_required(self, res):
        r = requests.get(f"{API}/re/portal/resident/baseline", params={"token": res["token"]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["required"] is True and d["record"] is None and d["draft"] == [] and len(d["questions"]) == 30
        assert d["first_name"] == "TEST_Base"

    def test_staff_view_no_draft(self, H, res):
        r = requests.get(f"{API}/re/residents/{res['rid']}/baseline", headers=H)
        assert r.status_code == 200
        d = r.json()
        assert d["current"] is None and d["history"] == [] and d["in_progress"] is None

    def test_staff_view_requires_auth(self, res):
        r = requests.get(f"{API}/re/residents/{res['rid']}/baseline")
        assert r.status_code in (401, 403)

    def test_draft_save_and_progress(self, H, res):
        ans = full()[:5] + [{"question_no": 6, "current": 3, "target": None, "narrative": ""}]
        r = requests.put(f"{API}/re/portal/resident/baseline/draft", params={"token": res["token"]}, json={"answers": ans})
        assert r.status_code == 200 and r.json()["ok"] is True
        g = requests.get(f"{API}/re/portal/resident/baseline", params={"token": res["token"]}).json()
        assert len(g["draft"]) == 6 and g["draft"][5]["current"] == 3 and g["required"] is True
        s = requests.get(f"{API}/re/residents/{res['rid']}/baseline", headers=H).json()
        assert s["in_progress"]["answered"] == 5 and s["in_progress"]["of"] == 30

    def test_draft_validation(self, res):
        r = requests.put(f"{API}/re/portal/resident/baseline/draft", params={"token": res["token"]},
                         json={"answers": [{"question_no": 31, "current": 3}]})
        assert r.status_code == 422
        r = requests.put(f"{API}/re/portal/resident/baseline/draft", params={"token": res["token"]},
                         json={"answers": [{"question_no": 1, "current": 11}]})
        assert r.status_code == 422

    def test_submit_missing(self, res):
        ans = full()[:27]
        ans[0]["narrative"] = "too short"
        r = requests.post(f"{API}/re/portal/resident/baseline", params={"token": res["token"]}, json={"answers": ans})
        assert r.status_code == 422, r.text
        det = r.json()["detail"]
        assert "1" in det and "28" in det and "29" in det and "30" in det, det

    def test_submit_target_below_current(self, res):
        ans = full()
        ans[4]["current"], ans[4]["target"] = 7, 3
        r = requests.post(f"{API}/re/portal/resident/baseline", params={"token": res["token"]}, json={"answers": ans})
        assert r.status_code == 422 and "question 5" in r.json()["detail"], r.text

    def test_submit_success(self, H, res):
        ans = full()
        for a in ans[10:20]:
            a["current"], a["target"] = 2, 9
        ans[20]["current"], ans[20]["target"] = 6, 6
        r = requests.post(f"{API}/re/portal/resident/baseline", params={"token": res["token"]}, json={"answers": ans})
        assert r.status_code == 200, r.text
        rec = r.json()["record"]
        assert rec["version"] == "c2c-v1" and len(rec["answers"]) == 30 and rec["data_points"] == 90
        assert rec["answers"][0]["gap"] == 4 and rec["answers"][20]["gap"] == 0
        ps = rec["pillar_summary"]
        assert ps["health"]["avg_current"] == 4 and ps["health"]["avg_target"] == 8 and ps["health"]["avg_gap"] == 4
        assert ps["wealth"]["avg_gap"] == 7
        assert ps["spiritual"]["avg_current"] == 4.2 and ps["spiritual"]["avg_gap"] == 3.6
        assert "_id" not in rec
        # persisted
        assert mongo.c2c_baseline_records.count_documents({"resident_id": res["rid"]}) == 1
        assert mongo.c2c_baseline_drafts.count_documents({"resident_id": res["rid"]}) == 0

    def test_after_submit(self, H, res):
        g = requests.get(f"{API}/re/portal/resident/baseline", params={"token": res["token"]}).json()
        assert g["required"] is False and g["record"]["version"] == "c2c-v1"
        s = requests.get(f"{API}/re/residents/{res['rid']}/baseline", headers=H).json()
        assert s["current"]["resident_id"] == res["rid"] and len(s["history"]) == 1 and s["in_progress"] is None
        rr = requests.get(f"{API}/re/residents/{res['rid']}", headers=H)
        assert rr.status_code == 200
        body = rr.json()
        resd = body.get("resident", body)
        snap = resd["roadmap"]["baseline"]
        assert snap["version"] == "c2c-v1" and snap["completed_by"] == "resident" and len(snap["answers"]) == 30
        assert resd.get("baseline_completed_at")

    def test_second_submit_409(self, res):
        r = requests.post(f"{API}/re/portal/resident/baseline", params={"token": res["token"]}, json={"answers": full()})
        assert r.status_code == 409


class TestLegacy:
    def test_legacy_residents_not_required(self):
        rids = mongo.c2c_baseline_records.distinct("resident_id", {"superseded_at": None})
        # 27 legacy records cover 24 distinct residents (3 have two records)
        assert len(rids) >= 24, len(rids)
