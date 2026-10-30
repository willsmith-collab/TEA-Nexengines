"""Resident file 'all intake details' edit (SA only): GET/PUT /api/re/residents/{rid}/details.
Writes ONLY to archived test resident TEST_Actuals. Other residents are read-only (GET / decrypt for duplicate-phone check)."""
import os
import sys
import time

import jwt
import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
RID = "1f499734-4569-4eea-8a11-2887209172be"
NON_SA_STAFF = "073dc3c9-1f35-4593-82c6-c030ea0b349d"  # andrew.m case_manager


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


os.environ.setdefault("HOH2_PHI_KEY", _env("HOH2_PHI_KEY") or "")
from resident_engine.common import decrypt  # noqa: E402

DB = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def staff_h():
    u = DB.users.find_one({"id": NON_SA_STAFF}, {"_id": 0, "email": 1, "role": 1})
    if not u:
        pytest.skip("no staff user")
    tok = jwt.encode({"sub": NON_SA_STAFF, "email": u["email"], "type": "access", "iat": int(time.time()), "exp": int(time.time()) + 600},
                     _env("JWT_SECRET"), algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _get(h):
    r = requests.get(f"{API}/re/residents/{RID}/details", headers=h, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _put(h, values):
    return requests.put(f"{API}/re/residents/{RID}/details", headers=h, json={"values": values}, timeout=30)


# GET shape
def test_get_details_sa(h):
    d = _get(h)
    keys = [s["key"] for s in d["sections"]]
    print(keys)
    assert keys[:2] == ["personal", "program"]
    for k in ("housing", "employment", "health", "questions"):
        assert k in keys
    assert isinstance(d["values"], dict)
    assert "current_phase" in d["values"]
    pkeys = [f["key"] for s in d["sections"] if s["key"] == "personal" for f in s["fields"]]
    for k in ("dob", "gender", "phone", "email", "emergency_contact_name", "emergency_contact_phone", "emergency_contact_relationship", "referral_source"):
        assert k in pkeys
    q = next(s for s in d["sections"] if s["key"] == "questions")
    assert any(f["phi"] for f in q["fields"])
    assert not any(f["key"] in ("q.emergency_contact__name___phone_162545", "q.referring_agency_26d54b") for f in q["fields"])


# non-SA
def test_non_sa_forbidden(staff_h):
    r = requests.get(f"{API}/re/residents/{RID}/details", headers=staff_h, timeout=30)
    assert r.status_code == 403, r.text
    r = _put(staff_h, {"gender": "male"})
    assert r.status_code == 403, r.text


def test_get_404(h):
    r = requests.get(f"{API}/re/residents/nope-xyz/details", headers=h, timeout=30)
    assert r.status_code == 404


# validation
def test_invalid_option_422(h):
    assert _put(h, {"gender": "martian"}).status_code == 422
    assert _put(h, {"v.employment.employment_status": "astronaut"}).status_code == 422
    assert _put(h, {"current_phase": "ZZ"}).status_code == 422


def test_unknown_key_422(h):
    r = _put(h, {"not_a_field": "x"})
    assert r.status_code == 422
    assert "Unknown" in r.text


# save personal / v2 / legacy fields
def test_put_saves_everything(h):
    before_hist = len(DB.re_residents.find_one({"id": RID}, {"history": 1}).get("history") or [])
    vals = {"gender": "male", "dob": "1990-02-03", "email": "TEST_actuals@example.com",
            "emergency_contact_name": "TEST_Mom", "emergency_contact_phone": "(843) 555-0100", "emergency_contact_relationship": "Mother",
            "referral_source": "TEST_Agency", "v.health.current_medications": "TEST_meds A", "v.employment.employment_status": "part_time",
            "v.housing.prior_shelter_count": 2,
            "q.veteran_status_50b757": "Not a Veteran", "q.currently_on_prescribed_medication_c9132a": True,
            "q.suicidality_screen__last_30_days_1f9070": "No Ideation"}
    r = _put(h, vals)
    assert r.status_code == 200, r.text
    v = r.json()["values"]
    for k, x in vals.items():
        assert v.get(k) == x, (k, v.get(k), x)
    # re-GET persistence
    v = _get(h)["values"]
    for k, x in vals.items():
        assert v.get(k) == x, (k, v.get(k), x)
    # storage: v2 personal + encrypted health; legacy answers (dob, referral, sensitive encrypted)
    v2 = DB.re_intake.find_one({"resident_id": RID, "schema_version": 2}, {"_id": 0})
    assert v2["sections"]["personal"]["gender"] == "male"
    assert v2["sections"]["personal"]["date_of_birth"] == "1990-02-03"
    assert v2["sections"]["health"]["current_medications"].startswith("phi:")
    leg = DB.re_intake.find_one({"resident_id": RID, "schema_version": {"$ne": 2}}, {"_id": 0})
    a = leg["answers"]
    assert a["dob"] == "1990-02-03"
    assert a["referring_agency_26d54b"] == "TEST_Agency"
    assert a["currently_on_prescribed_medication_c9132a"].startswith("phi:")
    assert a["suicidality_screen__last_30_days_1f9070"].startswith("phi:")
    assert a["veteran_status_50b757"] == "Not a Veteran"
    hist = DB.re_residents.find_one({"id": RID}, {"history": 1})["history"]
    assert len(hist) == before_hist + 1 and hist[-1]["type"] == "profile_edit"
    print(hist[-1]["reason"])


def test_intake_v2_reads_same(h):
    r = requests.get(f"{API}/re/residents/{RID}/intake-form", headers=h, timeout=30)
    if r.status_code == 404:
        pytest.skip("intake-v2 path differs")
    assert r.status_code == 200, r.text
    print(str(r.json())[:600])
    assert "TEST_meds A" in str(r.json()) and "TEST_Mom" in str(r.json())


# phase
def test_phase_change_history(h):
    cur = _get(h)["values"]["current_phase"]
    new = "II" if cur != "II" else "I"
    n0 = DB.re_phase_history.count_documents({"resident_id": RID})
    r = _put(h, {"current_phase": new})
    assert r.status_code == 200, r.text
    assert r.json()["values"]["current_phase"] == new
    assert DB.re_residents.find_one({"id": RID})["current_phase"] == new
    assert DB.re_phase_history.count_documents({"resident_id": RID}) == n0 + 1
    r = _put(h, {"current_phase": cur})
    assert r.status_code == 200 and r.json()["values"]["current_phase"] == cur


# phone
def test_phone_sets_lifepass(h):
    r = _put(h, {"phone": "(843) 555-0199"})
    assert r.status_code == 200, r.text
    assert r.json()["values"]["phone"] == "+18435550199"
    lp = requests.get(f"{API}/re/residents/{RID}/lifepass-pin", headers=h, timeout=30).json()
    assert lp["phone_last4"] == "0199" and lp["has_phone"] is True
    res = DB.re_residents.find_one({"id": RID})
    assert res["mobile_phone_hash"] and res["mobile_phone_enc"].startswith("phi:")
    # compose-info sms reason no longer "No mobile number"
    ci = requests.get(f"{API}/re/memos/compose-info", headers=h, params={"resident_id": RID}, timeout=30).json()
    print("compose-info sms", ci.get("sms"))


def test_phone_duplicate_409(h):
    other = DB.re_residents.find_one({"status": "active", "mobile_phone_enc": {"$exists": True}, "id": {"$ne": RID}}, {"_id": 0, "mobile_phone_enc": 1})
    if not other:
        pytest.skip("no active resident with phone")
    r = _put(h, {"phone": decrypt(other["mobile_phone_enc"])})
    assert r.status_code == 409, r.text
    assert DB.re_residents.find_one({"id": RID})["mobile_phone_last4"] == "0199"


def test_phone_clear_422_and_bad_format(h):
    r = _put(h, {"phone": ""})
    assert r.status_code == 422, r.text
    r = _put(h, {"phone": "12345"})
    assert r.status_code == 422, r.text


# existing PATCH unchanged
def test_patch_still_works(h):
    res = requests.get(f"{API}/re/residents/{RID}", headers=h, timeout=30)
    assert res.status_code == 200, res.text
    orig = res.json().get("preferred_name")
    r = requests.patch(f"{API}/re/residents/{RID}", headers=h, json={"preferred_name": "TEST_pref"}, timeout=30)
    assert r.status_code == 200, r.text
    assert requests.get(f"{API}/re/residents/{RID}", headers=h, timeout=30).json()["preferred_name"] == "TEST_pref"
    r = requests.patch(f"{API}/re/residents/{RID}", headers=h, json={"preferred_name": orig}, timeout=30)
    assert r.status_code == 200
