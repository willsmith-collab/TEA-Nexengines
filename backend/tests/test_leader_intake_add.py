# Resident Leader intake: leaders with Edit on Intake card (cap_re_intake) add residents + see full intake form (incl. Health); added_by tag.
import os
import time
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
LEADER_UID = "rl-7e57ead0-0000-4000-8000-00000000a001"
LEADER_RID = "7e57ead0-0000-4000-8000-00000000a001"
ORIG_ACCESS = {"cap_00": "view", "cap_re_memos": "view"}

_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CREATED = []


def sign_in(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("desk_token") or d.get("token") or d.get("access_token")


def H(t):
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


def set_access(acc):
    _db.users.update_one({"id": LEADER_UID}, {"$set": {"card_access": acc}})
    time.sleep(1)


@pytest.fixture(scope="module", autouse=True)
def restore():
    yield
    set_access(ORIG_ACCESS)
    for rid in CREATED:
        _db.re_residents.delete_one({"id": rid})
        _db.re_intake.delete_many({"resident_id": rid})


@pytest.fixture(scope="module")
def sa():
    return sign_in("qa.sa@theexchangealliance.org", "246810")


class TestLeaderEdit:
    def test_leader_creates_resident_with_added_by(self):
        set_access({**ORIG_ACCESS, "cap_re_intake": "edit"})
        t = sign_in("8435550188", "135790")
        me = requests.get(f"{BASE_URL}/api/auth/me", headers=H(t), timeout=30).json()
        print("ME:", {k: me.get(k) for k in ("role", "role_title", "card_access", "staff_permissions")})
        r = requests.post(f"{BASE_URL}/api/re/residents", headers=H(t), json={"first_name": "TEST_LdrT1", "last_name": "QA", "intake_date": "2026-01-15"}, timeout=30)
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        ab = d.get("added_by") or {}
        assert ab.get("name") == "TEST_Leader QA" and ab.get("role") == "Resident Leader" and ab.get("resident_id") == LEADER_RID, ab
        # persisted + leader can open it right away
        g = requests.get(f"{BASE_URL}/api/re/residents/{d['id']}", headers=H(t), timeout=30)
        assert g.status_code == 200, g.text
        assert g.json().get("added_by", {}).get("name") == "TEST_Leader QA"
        f = requests.get(f"{BASE_URL}/api/re/residents/{d['id']}/intake-form", headers=H(t), timeout=30)
        assert f.status_code == 200, f.text
        fj = f.json()
        print("INTAKE KEYS:", list(fj.keys()))
        assert fj.get("can_view_phi") is True
        assert "health" in str(fj)[:100000].lower()

    def test_leader_intake_save_and_complete(self):
        t = sign_in("8435550188", "135790")
        rid = CREATED[0]
        f = requests.get(f"{BASE_URL}/api/re/residents/{rid}/intake-form", headers=H(t), timeout=30).json()
        keys = [s["key"] for s in f["schema"]]
        assert keys == ["personal", "housing", "employment", "health", "agreement"], keys
        secs = {}
        for s in f["schema"]:
            vals = {}
            for fld in s["fields"]:
                if fld["required"] or s["key"] == "health":
                    vals[fld["key"]] = True if fld["type"] in ("checkbox", "bool", "boolean") else (fld["options"][0][0] if fld.get("options") else ("2000-01-01" if fld["type"] == "date" else "TEST val"))
            secs[s["key"]] = vals
        secs["agreement"] = {k: True for k in secs["agreement"]} or secs["agreement"]
        print("SAVE:", secs)
        r = requests.put(f"{BASE_URL}/api/re/residents/{rid}/intake-form", headers=H(t), json={"sections": secs}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "in_progress"
        assert r.json()["sections"]["health"], r.json()["sections"]
        c = requests.post(f"{BASE_URL}/api/re/residents/{rid}/intake-form/complete", headers=H(t), timeout=30)
        assert c.status_code == 200, c.text
        assert c.json()["status"] == "complete"


class TestLeaderView:
    def test_leader_view_cannot_create(self):
        set_access({**ORIG_ACCESS, "cap_re_intake": "view"})
        t = sign_in("8435550188", "135790")
        r = requests.post(f"{BASE_URL}/api/re/residents", headers=H(t), json={"first_name": "TEST_LdrView", "last_name": "QA"}, timeout=30)
        if r.status_code == 201:
            CREATED.append(r.json()["id"])
        assert r.status_code in (401, 403, 404), r.text  # NOTE: gate returns 404 "Resident not found"

    def test_leader_no_card_cannot_create(self):
        set_access(ORIG_ACCESS)
        t = sign_in("8435550188", "135790")
        r = requests.post(f"{BASE_URL}/api/re/residents", headers=H(t), json={"first_name": "TEST_LdrNone", "last_name": "QA"}, timeout=30)
        if r.status_code == 201:
            CREATED.append(r.json()["id"])
        assert r.status_code in (401, 403, 404), r.text  # NOTE: gate returns 404 "Resident not found"


class TestOthers:
    def test_plain_staff_403(self):
        t = sign_in("test.staffdocs@theexchangealliance.org", "975310")
        r = requests.post(f"{BASE_URL}/api/re/residents", headers=H(t), json={"first_name": "TEST_StaffNo", "last_name": "QA"}, timeout=30)
        if r.status_code == 201:
            CREATED.append(r.json()["id"])
        assert r.status_code == 403, r.text

    def test_sa_creates(self, sa):
        r = requests.post(f"{BASE_URL}/api/re/residents", headers=H(sa), json={"first_name": "TEST_SaAdd", "last_name": "QA"}, timeout=30)
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        assert "added_by" not in d or not d["added_by"]
        g = requests.get(f"{BASE_URL}/api/re/residents/{d['id']}", headers=H(sa), timeout=30).json()
        print("SA created_by:", g.get("created_by"))
        assert g.get("created_by")
