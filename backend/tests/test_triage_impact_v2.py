# Impact Flow v2: triage questionnaire (/api/re/triage), referral placement 01/02/03, resident marks (job_signoff/career_ready/moving_out)
import os
import subprocess
import uuid
from datetime import datetime, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/re"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
Z_WILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"
Z_TIM = "74490b99-3db6-46ea-b815-2989fe133349"
PMCS = {"will": ("c43d67f2-541c-4e14-a861-73f9eccd7587", "will.s@theexchangealliance.com"),
        "andrew": ("073dc3c9-1f35-4593-82c6-c030ea0b349d", "andrew.m@theexchangealliance.com"),
        "heather": ("34b698b8-6cfc-4315-878b-fcc251d7c31c", "heather@theexchangealliance.com")}
MARK_FIELDS = ["job_signoff", "career_ready", "moving_out", "current_phase"]
H = {}
REF = "TEST_REF_" + uuid.uuid4().hex[:8]
REF2 = "TEST_REF2_" + uuid.uuid4().hex[:8]
PAY = "TEST_PAY_" + uuid.uuid4().hex[:8]


def tok(uid, email):
    out = subprocess.run(["python3", "-c", f"from server import create_access_token; print(create_access_token('{uid}','{email}'))"],
                         cwd="/app/backend", capture_output=True, text=True).stdout.strip().splitlines()[-1]
    return {"Authorization": f"Bearer {out}"}


@pytest.fixture(scope="module", autouse=True)
def setup():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    assert r.status_code == 200, r.text
    H["sa"] = {"Authorization": f"Bearer {r.json()['token']}"}
    for k, (uid, em) in PMCS.items():
        H[k] = tok(uid, em)
    backup = {rid: db.re_residents.find_one({"id": rid}, {"_id": 0, **{f: 1 for f in MARK_FIELDS}}) for rid in (Z_WILL, Z_TIM)}
    now = datetime.now(timezone.utc).isoformat()
    for rid in (REF, REF2):
        db.par_referrals.insert_one({"id": rid, "first_name": "TEST_Ref", "last_name": rid[-4:], "situation_summary": "TEST triage", "status": "submitted",
                                     "resident_id": None, "referral_date": now})
    yield
    db.par_referrals.delete_many({"id": {"$in": [REF, REF2]}})
    db.re_triage_assessments.delete_many({"referral_id": {"$in": [REF, REF2]}})
    db.fin_paychecks.delete_many({"id": PAY})
    for rid, b in backup.items():
        unset = {f: 1 for f in MARK_FIELDS if f not in b}
        upd = {"$set": {f: b[f] for f in MARK_FIELDS if f in b}}
        if unset:
            upd["$unset"] = unset
        db.re_residents.update_one({"id": rid}, upd)


def flow(h=None):
    r = requests.get(f"{API}/impact-flow", headers=h or H["sa"])
    assert r.status_code == 200, r.text
    return r.json()


def step_of(d, pid):
    for s in d["steps"]:
        for p in s["people"]:
            if p["id"] == pid:
                return s["id"], p
    return None, None


def answers(opt="a"):
    return [{"no": n, "option": opt} for n in range(1, 9)]


# Step titles
def test_step_titles():
    d = flow()
    assert [s["title"] for s in d["steps"]] == ["Referral In", "Triage Review", "Intake & Placement", "Documents & Portal", "Vocation Readiness",
                                                 "On the Job", "Phase II · Stabilized", "Phase III · Structure", "Career Focus", "Own Place & Leadership"]
    assert d["me_pmc"] is False
    assert flow(H["will"])["me_pmc"] is True


# Questions
def test_questions():
    r = requests.get(f"{API}/triage/questions", headers=H["sa"])
    assert r.status_code == 200
    d = r.json()
    assert len(d["questions"]) == 8 and all(len(q["options"]) == 4 for q in d["questions"])
    assert set(d["recommendations"]) == {"accept", "conditions", "hold", "decline"}
    assert len(d["pmcs"]) == 3 and d["me_pmc"] is False and d["me_email"] == "qa.sa@theexchangealliance.org"
    d2 = requests.get(f"{API}/triage/questions", headers=H["andrew"]).json()
    assert d2["me_pmc"] is True and d2["me_email"] == "andrew.m@theexchangealliance.com"


def test_questions_requires_auth():
    assert requests.get(f"{API}/triage/questions").status_code in (401, 403)


# Referral placement + triage saves
def test_referral_starts_on_01():
    s, p = step_of(flow(), REF)
    assert s == "01" and p["kind"] == "referral"


def test_triage_non_pmc_403():
    r = requests.put(f"{API}/triage/{REF}", headers=H["sa"], json={"answers": answers(), "recommendation": "accept"})
    assert r.status_code == 403


@pytest.mark.parametrize("body", [
    {"answers": answers()[:7], "recommendation": "accept"},
    {"answers": answers(), "recommendation": "maybe"},
    {"answers": answers("z"), "recommendation": "accept"},
    {"answers": answers()[:7] + [{"no": 1, "option": "b"}], "recommendation": "accept"},
])
def test_triage_validation_422(body):
    r = requests.put(f"{API}/triage/{REF}", headers=H["will"], json=body)
    assert r.status_code == 422, r.text


def test_triage_unknown_referral_404():
    r = requests.put(f"{API}/triage/nope-{uuid.uuid4()}", headers=H["will"], json={"answers": answers(), "recommendation": "accept"})
    assert r.status_code == 404
    assert requests.get(f"{API}/triage/nope-x", headers=H["sa"]).status_code == 404


def test_triage_flow_to_03():
    r = requests.put(f"{API}/triage/{REF}", headers=H["will"], json={"answers": answers("b"), "recommendation": "conditions", "notes": " TEST note "})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["assessments"]) == 1 and d["complete"] is False
    a = d["assessments"][0]
    assert a["pmc"]["email"] == PMCS["will"][1] and a["recommendation"] == "conditions" and a["notes"] == "TEST note" and len(a["answers"]) == 8
    assert a["score"] == 67  # all 'b' (3) -> (24-8)/24
    assert db.par_referrals.find_one({"id": REF})["status"] == "reviewing"
    s, p = step_of(flow(), REF)
    assert s == "02" and p["next"] == "Triage: 1 of 3 PMCs done"
    # upsert same PMC
    r = requests.put(f"{API}/triage/{REF}", headers=H["will"], json={"answers": answers("a"), "recommendation": "accept"})
    assert len(r.json()["assessments"]) == 1 and r.json()["assessments"][0]["score"] == 100
    requests.put(f"{API}/triage/{REF}", headers=H["andrew"], json={"answers": answers("d"), "recommendation": "hold"})
    s, p = step_of(flow(), REF)
    assert s == "02" and p["next"] == "Triage: 2 of 3 PMCs done" and len(p["triage"]) == 2
    r = requests.put(f"{API}/triage/{REF}", headers=H["heather"], json={"answers": answers("c"), "recommendation": "decline"})
    assert r.json()["complete"] is True and len(r.json()["assessments"]) == 3
    g = requests.get(f"{API}/triage/{REF}", headers=H["sa"]).json()
    assert g["complete"] is True and {a["pmc"]["email"] for a in g["assessments"]} == {e for _, e in PMCS.values()}
    assert "_id" not in g["assessments"][0]
    s, p = step_of(flow(), REF)
    assert s == "03" and p["next"] == "Admit as a resident and place them"


def test_reviewing_no_assessments_is_02_and_accepted_is_03():
    db.par_referrals.update_one({"id": REF2}, {"$set": {"status": "reviewing"}})
    assert step_of(flow(), REF2)[0] == "02"
    db.par_referrals.update_one({"id": REF2}, {"$set": {"status": "accepted"}})
    assert step_of(flow(), REF2)[0] == "03"
    db.par_referrals.update_one({"id": REF2}, {"$set": {"resident_id": "x-converted"}})
    assert step_of(flow(), REF2)[0] is None


# Marks
def test_job_signoff_flow():
    assert step_of(flow(), Z_WILL)[0] == "05"
    assert requests.post(f"{API}/impact-flow/residents/{Z_WILL}/mark/job_signoff", headers=H["sa"], json={}).status_code == 403
    assert requests.post(f"{API}/impact-flow/residents/{Z_TIM}/mark/job_signoff", headers=H["will"], json={}).status_code == 422
    assert requests.post(f"{API}/impact-flow/residents/{Z_WILL}/mark/bogus", headers=H["will"], json={}).status_code == 404
    r = requests.post(f"{API}/impact-flow/residents/{Z_WILL}/mark/job_signoff", headers=H["heather"], json={"note": "TEST"})
    assert r.status_code == 200 and r.json()["job_signoff"]["by"]["name"]
    s, p = step_of(flow(), Z_WILL)
    assert s == "06" and "job_signoff" in p["marks"]
    assert requests.delete(f"{API}/impact-flow/residents/{Z_WILL}/mark/job_signoff", headers=H["sa"]).status_code == 403
    assert requests.delete(f"{API}/impact-flow/residents/{Z_WILL}/mark/job_signoff", headers=H["heather"]).status_code == 200
    assert step_of(flow(), Z_WILL)[0] == "05"


def test_job_signoff_with_inserted_paycheck():
    db.fin_paychecks.insert_one({"id": PAY, "resident_id": Z_TIM, "gross_amount": 1.0, "status": "verified", "source": "employer_paycheck"})
    r = requests.post(f"{API}/impact-flow/residents/{Z_TIM}/mark/job_signoff", headers=H["andrew"], json={})
    assert r.status_code == 200
    db.fin_paychecks.update_one({"id": PAY}, {"$set": {"status": "voided"}})
    assert requests.post(f"{API}/impact-flow/residents/{Z_TIM}/mark/job_signoff", headers=H["andrew"], json={}).status_code == 422
    requests.delete(f"{API}/impact-flow/residents/{Z_TIM}/mark/job_signoff", headers=H["andrew"])
    db.fin_paychecks.delete_one({"id": PAY})


def test_phase3_career_and_moving_out():
    db.re_residents.update_one({"id": Z_WILL}, {"$set": {"current_phase": "III"}})
    assert step_of(flow(), Z_WILL)[0] == "08"
    assert requests.post(f"{API}/impact-flow/residents/{Z_WILL}/mark/career_ready", headers=H["sa"], json={}).status_code == 200
    assert step_of(flow(), Z_WILL)[0] == "09"
    assert requests.post(f"{API}/impact-flow/residents/{Z_WILL}/mark/moving_out", headers=H["sa"], json={}).status_code == 200
    s, p = step_of(flow(), Z_WILL)
    assert s == "10" and set(p["marks"]) == {"career_ready", "moving_out"}
    assert requests.delete(f"{API}/impact-flow/residents/{Z_WILL}/mark/moving_out", headers=H["sa"]).status_code == 200
    assert step_of(flow(), Z_WILL)[0] == "09"
    assert requests.delete(f"{API}/impact-flow/residents/{Z_WILL}/mark/career_ready", headers=H["sa"]).status_code == 200
    assert step_of(flow(), Z_WILL)[0] == "08"


def test_mark_unknown_resident_404():
    assert requests.post(f"{API}/impact-flow/residents/nope-{uuid.uuid4()}/mark/career_ready", headers=H["sa"], json={}).status_code == 404
