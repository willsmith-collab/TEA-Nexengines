"""Resident Engine (/api/re/*) backend tests - iteration 58."""
import os
import io
import pytest
import requests
from pathlib import Path

def _load_env():
    env_path = Path("/app/frontend/.env")
    for line in env_path.read_text().splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            return line.split("=", 1)[1].strip().rstrip("/")
    raise RuntimeError("REACT_APP_BACKEND_URL not set")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or _load_env()
ADMIN_EMAIL = "qa.sa@theexchangealliance.org"
ADMIN_PASSWORD = "QaSuper2026!x"

CREATED = {"residents": [], "notes": [], "check_ins": [], "intakes": [], "documents": []}


@pytest.fixture(scope="session")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="session")
def s(token):
    sess = requests.Session()
    sess.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return sess


# ----- Residents -----
def test_list_residents_active(s):
    r = s.get(f"{BASE_URL}/api/re/residents?status=active")
    assert r.status_code == 200
    data = r.json()
    assert data["count"] == len(data["residents"])
    # Expect ~36 active migrated
    assert data["count"] >= 1
    # No raw ssn / phi strings
    for d in data["residents"]:
        gov = d.get("government_ids") or {}
        assert "ssn" not in gov
        assert "ssn_last4" in gov
        for v in gov.values():
            assert not (isinstance(v, str) and v.startswith("phi:"))
        assert "housing_label" in d


def test_list_all_and_archived(s):
    assert s.get(f"{BASE_URL}/api/re/residents?status=all").status_code == 200
    assert s.get(f"{BASE_URL}/api/re/residents?status=inactive").status_code == 200


def test_create_patch_archive_resident(s):
    body = {"first_name": "TEST_Alpha", "last_name": "QA", "current_phase": "I",
            "government_ids": {"ssn": "123456789"}}
    r = s.post(f"{BASE_URL}/api/re/residents", json=body)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["government_ids"]["ssn_last4"] == "6789"
    assert "ssn" not in doc["government_ids"]
    rid = doc["id"]
    CREATED["residents"].append(rid)

    # GET verify
    g = s.get(f"{BASE_URL}/api/re/residents/{rid}")
    assert g.status_code == 200 and g.json()["first_name"] == "TEST_Alpha"

    # PATCH
    p = s.patch(f"{BASE_URL}/api/re/residents/{rid}", json={"preferred_name": "AlphaP"})
    assert p.status_code == 200
    assert p.json()["preferred_name"] == "AlphaP"

    # Archive (DELETE)
    d = s.delete(f"{BASE_URL}/api/re/residents/{rid}")
    assert d.status_code == 200
    v = s.get(f"{BASE_URL}/api/re/residents/{rid}").json()
    assert v["status"] == "exited"
    assert v["housing"] is None


def test_bad_ssn(s):
    r = s.post(f"{BASE_URL}/api/re/residents",
               json={"first_name": "TEST_SSN", "last_name": "Q", "government_ids": {"ssn": "123"}})
    assert r.status_code == 422


def test_bed_double_booking(s):
    # Find an occupied bed via properties
    props = s.get(f"{BASE_URL}/api/re/properties").json()["properties"]
    occupied = None
    for p in props:
        for rm in p.get("rooms", []):
            for b in rm.get("beds", []):
                if b.get("occupant"):
                    occupied = (p["id"], rm["id"], b["id"])
                    break
            if occupied: break
        if occupied: break
    if not occupied:
        pytest.skip("No occupied bed to test double-booking")
    pid, rid, bid = occupied
    r = s.post(f"{BASE_URL}/api/re/residents", json={
        "first_name": "TEST_Clash", "last_name": "QA",
        "housing": {"property_id": pid, "room_id": rid, "bed_id": bid}})
    assert r.status_code == 409, r.text


# ----- Intake -----
def test_intake_schema(s):
    r = s.get(f"{BASE_URL}/api/re/intake/schema")
    assert r.status_code == 200
    sch = r.json()
    sections = {sec["id"]: sec for sec in sch["sections"]}
    assert set(sections) == {"identity", "program", "questions", "gov"}
    housing_field = next(f for f in sections["program"]["fields"] if f["type"] == "housing")
    assert "properties" in housing_field
    # Beds listed must not be occupied (verify via /api/re/properties occupancy)
    props_occ = s.get(f"{BASE_URL}/api/re/properties").json()["properties"]
    occupied = {b["id"] for p in props_occ for r_ in p["rooms"] for b in r_["beds"] if b.get("occupant")}
    for p in housing_field["properties"]:
        for rm in p["rooms"]:
            for b in rm["beds"]:
                assert b["value"] not in occupied


def test_intake_submit_and_review(s):
    # Pick a free bed
    sch = s.get(f"{BASE_URL}/api/re/intake/schema").json()
    hf = next(f for f in next(sec for sec in sch["sections"] if sec["id"] == "program")["fields"] if f["type"] == "housing")
    free = None
    for p in hf["properties"]:
        for rm in p["rooms"]:
            if rm["beds"]:
                free = (p["value"], rm["value"], rm["beds"][0]["value"])
                break
        if free: break
    answers = {
        "first_name": "TEST_Intake", "last_name": "Flow",
        "intake_date": "2026-01-10", "current_phase": "I",
        "ssn": "987654321",
        "gov.ss_card": "in_progress",
        "medications": "none",  # non-profile question key
    }
    if free:
        answers["housing"] = {"property": free[0], "room": free[1], "bed": free[2]}
    r = s.post(f"{BASE_URL}/api/re/intake/submit", json={"answers": answers})
    assert r.status_code == 201, r.text
    out = r.json()
    rid = out["resident"]["id"]
    iid = out["intake"]["id"]
    CREATED["residents"].append(rid)
    CREATED["intakes"].append(iid)
    # intake get: sensitive answers show as "encrypted"
    g = s.get(f"{BASE_URL}/api/re/intake/{iid}").json()
    # medications wasn't declared sensitive in intake_questions.json so may be plain
    for v in g["answers"].values():
        assert not (isinstance(v, str) and v.startswith("phi:"))
    # list by resident
    lst = s.get(f"{BASE_URL}/api/re/intake?resident_id={rid}").json()["intakes"]
    assert any(i["id"] == iid for i in lst)
    # review
    rv = s.patch(f"{BASE_URL}/api/re/intake/{iid}/review", json={"status": "approved"})
    assert rv.status_code == 200
    assert rv.json()["status"] == "approved"
    assert rv.json().get("reviewed_by")


def test_intake_bad_ssn(s):
    r = s.post(f"{BASE_URL}/api/re/intake/submit", json={"answers": {
        "first_name": "TEST_Bad", "last_name": "SSN", "ssn": "12"}})
    assert r.status_code == 422


# ----- Case Notes -----
def test_case_notes_crud(s):
    assert CREATED["residents"], "need test resident"
    rid = CREATED["residents"][0]
    # empty body
    bad = s.post(f"{BASE_URL}/api/re/case-notes", json={"resident_id": rid, "body": "   "})
    assert bad.status_code == 422
    # create
    c = s.post(f"{BASE_URL}/api/re/case-notes",
               json={"resident_id": rid, "body": "TEST note body", "category": "memo"})
    assert c.status_code == 201
    nid = c.json()["id"]
    CREATED["notes"].append(nid)
    # list
    lst = s.get(f"{BASE_URL}/api/re/case-notes?resident_id={rid}").json()
    assert any(n["id"] == nid for n in lst["notes"])
    assert "memo" in lst["categories"]
    # bad category
    assert s.post(f"{BASE_URL}/api/re/case-notes",
                  json={"resident_id": rid, "body": "x", "category": "nope"}).status_code == 422
    # patch
    assert s.patch(f"{BASE_URL}/api/re/case-notes/{nid}",
                   json={"body": "edited"}).status_code == 200
    # delete
    assert s.delete(f"{BASE_URL}/api/re/case-notes/{nid}", params={"reason": "test cleanup"}).status_code == 200


# ----- Check-ins -----
def test_check_ins(s):
    rid = CREATED["residents"][0]
    # bad type (ambassador)
    bad = s.post(f"{BASE_URL}/api/re/check-ins/submit",
                 json={"resident_id": rid, "type": "ambassador", "status": "good"})
    assert bad.status_code == 422
    for t in ("spiritual", "ua"):
        r = s.post(f"{BASE_URL}/api/re/check-ins/submit",
                   json={"resident_id": rid, "type": t, "status": "good"})
        assert r.status_code == 422
    # bad status
    bs = s.post(f"{BASE_URL}/api/re/check-ins/submit",
                json={"resident_id": rid, "type": "wellness", "status": "nope"})
    assert bs.status_code == 422
    # valid wellness
    ok = s.post(f"{BASE_URL}/api/re/check-ins/submit",
                json={"resident_id": rid, "type": "wellness", "status": "good", "notes": "TEST"})
    assert ok.status_code == 201
    cid = ok.json()["id"]
    CREATED["check_ins"].append(cid)
    # valid room_ready
    rr = s.post(f"{BASE_URL}/api/re/check-ins/submit",
                json={"resident_id": rid, "type": "room_ready", "status": "pass"})
    assert rr.status_code == 201
    # list by type
    lst = s.get(f"{BASE_URL}/api/re/check-ins?resident_id={rid}&type=wellness").json()
    assert all(c["type"] == "wellness" for c in lst["check_ins"])
    # patch
    assert s.patch(f"{BASE_URL}/api/re/check-ins/{cid}",
                   json={"status": "fair"}).status_code == 200
    # delete
    assert s.delete(f"{BASE_URL}/api/re/check-ins/{cid}").status_code == 200


# ----- Phase history -----
def test_phase_history(s):
    rid = CREATED["residents"][0]
    hist0 = s.get(f"{BASE_URL}/api/re/phase-history?resident_id={rid}").json()
    assert "phases" in hist0 and hist0["phases"] == ["I", "II", "III"]
    # Append I->II
    cur = s.get(f"{BASE_URL}/api/re/residents/{rid}").json()["current_phase"]
    target = "II" if cur != "II" else "III"
    r = s.post(f"{BASE_URL}/api/re/phase-history",
               json={"resident_id": rid, "to_phase": target, "reason": "TEST"})
    assert r.status_code == 201
    # Same phase -> 409
    r2 = s.post(f"{BASE_URL}/api/re/phase-history",
                json={"resident_id": rid, "to_phase": target, "reason": "dup"})
    assert r2.status_code == 409
    # Verify resident updated
    assert s.get(f"{BASE_URL}/api/re/residents/{rid}").json()["current_phase"] == target
    # Invalid phase
    assert s.post(f"{BASE_URL}/api/re/phase-history",
                  json={"resident_id": rid, "to_phase": "IV"}).status_code == 422


# ----- Documents -----
def test_documents(s, token):
    rid = CREATED["residents"][0]
    pdf = b"%PDF-1.4\n%TEST\n%%EOF"
    files = {"file": ("test.pdf", io.BytesIO(pdf), "application/pdf")}
    r = requests.post(f"{BASE_URL}/api/re/documents/upload",
                      headers={"Authorization": f"Bearer {token}"},
                      data={"resident_id": rid, "document_type": "other"}, files=files)
    assert r.status_code == 201, r.text
    did = r.json()["id"]
    CREATED["documents"].append(did)
    # bad kind
    bad = requests.post(f"{BASE_URL}/api/re/documents/upload",
                       headers={"Authorization": f"Bearer {token}"},
                       data={"resident_id": rid, "document_type": "nope"},
                       files={"file": ("x.pdf", io.BytesIO(pdf), "application/pdf")})
    assert bad.status_code == 422
    # list
    lst = s.get(f"{BASE_URL}/api/re/documents?resident_id={rid}").json()
    assert any(d["id"] == did for d in lst["documents"])
    # download
    f = s.get(f"{BASE_URL}/api/re/documents/{did}/file")
    assert f.status_code == 200
    assert f.headers.get("content-type", "").startswith("application/pdf")
    # delete
    assert s.delete(f"{BASE_URL}/api/re/documents/{did}").status_code == 200


# ----- Properties -----
def test_properties(s):
    r = s.get(f"{BASE_URL}/api/re/properties")
    assert r.status_code == 200
    props = r.json()["properties"]
    assert isinstance(props, list)
    # Each bed has occupant key (may be None)
    for p in props:
        for rm in p.get("rooms", []):
            for b in rm.get("beds", []):
                assert "occupant" in b


# ----- Old endpoints removed -----
def test_old_endpoints_removed(s):
    r1 = s.get(f"{BASE_URL}/api/admin/residents")
    r2 = s.get(f"{BASE_URL}/api/admin/residents/intake")
    assert r1.status_code == 404
    assert r2.status_code == 404


# ----- Auth required -----
def test_auth_required():
    r = requests.get(f"{BASE_URL}/api/re/residents")
    assert r.status_code in (401, 403)


# ----- Teardown: clean up TEST residents by archiving -----
def test_zz_cleanup(s):
    for rid in CREATED["residents"]:
        try:
            s.delete(f"{BASE_URL}/api/re/residents/{rid}")
        except Exception:
            pass
    print("CREATED:", CREATED)
