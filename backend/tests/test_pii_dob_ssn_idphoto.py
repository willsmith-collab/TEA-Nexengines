# PII gating: DOB / SSN / portal ID photo behind the view_ssn_dob checkbox (Access Matrix), with audit trail
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
JAMES = "ab858666-bdfe-4aba-bad9-601994d201ba"
ID_RES = "688e54a1-6216-43d9-8d27-9c94351d5b23"
TEMP = "test-pii-staff-0001"


def _sign(i, p):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": i, "pin": p}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {i}")
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def temp_person(sa):
    d = requests.get(f"{API}/access/person/staff/{TEMP}", headers=sa).json()
    orig = list(d.get("actions") or [])
    yield d
    requests.put(f"{API}/access/person/staff/{TEMP}", headers=sa, json={"card_access": d["card_access"], "actions": orig})


def _set(sa, person, on):
    acts = set(person.get("actions") or [])
    acts.add("view_ssn_dob") if on else acts.discard("view_ssn_dob")
    r = requests.put(f"{API}/access/person/staff/{TEMP}", headers=sa, json={"card_access": person["card_access"], "actions": sorted(acts)})
    assert r.status_code == 200, r.text
    g = requests.get(f"{API}/access/person/staff/{TEMP}", headers=sa).json()
    assert ("view_ssn_dob" in g["actions"]) == on
    return _sign("test.piistaff@theexchangealliance.org", "246810")


# Catalog exposes the checkbox on cap_00 for staff and partners
def test_catalog_has_action(sa):
    c = requests.get(f"{API}/access/catalog", headers=sa).json()
    for aud in ("staff", "partner"):
        a = [x for x in c["actions"][aud] if x["key"] == "view_ssn_dob"]
        assert a and a[0]["card"] == "cap_00", aud


# Super admin: full DOB, reveal DOB/SSN, audit rows
def test_sa_dob_ssn_reveal_and_views(sa):
    r = requests.get(f"{API}/re/residents/{JAMES}", headers=sa).json()
    assert (r.get("dob") or r.get("date_of_birth")) == "1985-03-12"
    before = requests.get(f"{API}/re/residents/{JAMES}/ssn/views", headers=sa).json()["total"]
    d = requests.post(f"{API}/re/residents/{JAMES}/dob/reveal", headers=sa)
    assert d.status_code == 200 and d.json()["dob"] == "1985-03-12"
    assert "no-store" in d.headers.get("cache-control", "")
    s = requests.post(f"{API}/re/residents/{JAMES}/ssn/reveal", headers=sa)
    assert s.status_code in (200, 404)
    if s.status_code == 200:
        assert re.match(r"^\d{3}-\d{2}-\d{4}$", s.json()["ssn"])
    v = requests.get(f"{API}/re/residents/{JAMES}/ssn/views", headers=sa).json()
    assert v["total"] == before + (2 if s.status_code == 200 else 1)
    assert v["views"][0]["action"] in ("viewed_full_dob", "viewed_full_ssn")


# SA: ID photo info + file + audit
def test_sa_id_photo(sa):
    i = requests.get(f"{API}/re/documents/resident-id/{ID_RES}", headers=sa).json()
    assert i["has_id"] and i["can_view"] and i["document"]["id"]
    before = requests.get(f"{API}/re/residents/{ID_RES}/ssn/views", headers=sa).json()["total"]
    f = requests.get(f"{API}/re/documents/{i['document']['id']}/file", headers=sa)
    assert f.status_code == 200 and f.headers["content-type"].startswith(("image/", "application/pdf"))
    v = requests.get(f"{API}/re/residents/{ID_RES}/ssn/views", headers=sa).json()
    assert v["total"] == before + 1 and v["views"][0]["action"] == "viewed_id_photo"
    n = requests.get(f"{API}/re/documents/resident-id/{JAMES}", headers=sa).json()
    assert n["has_id"] is False


# Temp staff WITHOUT the box: year-only, 403s, locked ID
def test_staff_without(sa, temp_person):
    st = _set(sa, temp_person, False)
    me = requests.get(f"{API}/auth/me", headers=st).json()
    assert me["can_ssn_dob"] is False
    r = requests.get(f"{API}/re/residents/{JAMES}", headers=st).json()
    assert (r.get("dob") or r.get("date_of_birth")) == "••/••/1985"
    lst = requests.get(f"{API}/re/residents", headers=st).json()["residents"]
    j = [x for x in lst if x["id"] == JAMES]
    if j:
        assert "03-12" not in str(j[0].get("dob") or "")
    assert requests.post(f"{API}/re/residents/{JAMES}/dob/reveal", headers=st).status_code == 403
    assert requests.post(f"{API}/re/residents/{JAMES}/ssn/reveal", headers=st).status_code == 403
    assert requests.get(f"{API}/re/residents/{JAMES}/ssn/views", headers=st).status_code == 403
    i = requests.get(f"{API}/re/documents/resident-id/{ID_RES}", headers=st).json()
    assert i == {"has_id": True, "can_view": False, "document": None}
    doc_id = requests.get(f"{API}/re/documents/resident-id/{ID_RES}", headers=sa).json()["document"]["id"]
    assert requests.get(f"{API}/re/documents/{doc_id}/file", headers=st).status_code == 403
    docs = requests.get(f"{API}/re/documents", params={"resident_id": ID_RES}, headers=st)
    if docs.status_code == 200:
        assert all(d.get("source") != "resident_portal_id" for d in docs.json()["documents"])


# Temp staff WITH the box: full values + audit with their name
def test_staff_with(sa, temp_person):
    st = _set(sa, temp_person, True)
    assert requests.get(f"{API}/auth/me", headers=st).json()["can_ssn_dob"] is True
    r = requests.get(f"{API}/re/residents/{JAMES}", headers=st).json()
    assert (r.get("dob") or r.get("date_of_birth")) == "1985-03-12"
    d = requests.post(f"{API}/re/residents/{JAMES}/dob/reveal", headers=st)
    assert d.status_code == 200, d.text
    v = requests.get(f"{API}/re/residents/{JAMES}/ssn/views", headers=st).json()
    assert v["views"][0]["action"] == "viewed_full_dob" and v["views"][0]["actor"]["email"] == "test.piistaff@theexchangealliance.org"
    i = requests.get(f"{API}/re/documents/resident-id/{ID_RES}", headers=st).json()
    assert i["can_view"] is True
    f = requests.get(f"{API}/re/documents/{i['document']['id']}/file", headers=st)
    assert f.status_code == 200


# Masked DOB PATCH from a non-holder never overwrites the real one
def test_masked_patch_no_overwrite(sa, temp_person):
    st = _set(sa, temp_person, False)
    p = requests.patch(f"{API}/re/residents/{JAMES}", headers=st, json={"dob": "••/••/1985"})
    assert p.status_code in (200, 403)
    r = requests.get(f"{API}/re/residents/{JAMES}", headers=sa).json()
    assert (r.get("dob") or r.get("date_of_birth")) == "1985-03-12"
