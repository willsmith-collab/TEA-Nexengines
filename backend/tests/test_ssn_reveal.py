# SSN reveal (super admin only) + view log tests — iteration 293
import os
import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "7e57ead0-0000-4000-8000-00000000a001"
NO_SSN_RID = "test-ooo-fa004405"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def sign_in(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code} {r.text[:200]}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": f"Bearer {sign_in('qa.sa@theexchangealliance.org', '246810')}"}


@pytest.fixture(scope="module")
def staff():
    return {"Authorization": f"Bearer {sign_in('test.staffdocs@theexchangealliance.org', '975310')}"}


@pytest.fixture(scope="module")
def partner():
    u = db.users.find_one({"role": "partner_user"}, {"_id": 0, "id": 1, "email": 1})
    if not u:
        pytest.skip("no partner_user")
    tok = jwt.encode({"sub": u["id"], "email": u["email"], "type": "access",
                      "iat": int(datetime.now(timezone.utc).timestamp()),
                      "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
                     os.environ["JWT_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def audit_count():
    return db.sys_console_audit.count_documents({"target_kind": "resident_ssn", "target_id": RID})


class TestReveal:
    def test_sa_reveal_logs(self, sa):
        before = audit_count()
        t0 = datetime.now(timezone.utc)
        r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/ssn/reveal", headers=sa)
        assert r.status_code == 200, r.text
        assert r.json() == {"ssn": "900-12-3456"}
        assert "no-store" in r.headers.get("cache-control", "")
        assert audit_count() == before + 1
        row = db.sys_console_audit.find_one({"target_kind": "resident_ssn", "target_id": RID}, sort=[("at", -1)])
        assert row["action"] == "viewed_full_ssn"
        assert row["actor"]["email"] == "qa.sa@theexchangealliance.org"
        assert row["target_label"] == "TEST_Leader QA"
        assert row["at"]
        print("audit row at:", row["at"], type(row["at"]))

    def test_staff_forbidden_no_log(self, staff):
        before = audit_count()
        r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/ssn/reveal", headers=staff)
        assert r.status_code == 403, r.text
        assert "900" not in r.text
        assert audit_count() == before

    def test_partner_forbidden(self, partner):
        r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/ssn/reveal", headers=partner)
        assert r.status_code in (401, 403), r.text
        assert "900-12" not in r.text

    def test_unauth(self):
        r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/ssn/reveal")
        assert r.status_code in (401, 403)

    def test_no_ssn_404(self, sa):
        r = requests.post(f"{BASE_URL}/api/re/residents/{NO_SSN_RID}/ssn/reveal", headers=sa)
        assert r.status_code == 404, r.text

    def test_unknown_resident_404(self, sa):
        r = requests.post(f"{BASE_URL}/api/re/residents/nope-xyz/ssn/reveal", headers=sa)
        assert r.status_code == 404

    def test_get_resident_does_not_leak(self, sa):
        r = requests.get(f"{BASE_URL}/api/re/residents/{RID}", headers=sa)
        assert r.status_code == 200
        assert "900-12-3456" not in r.text and "900123456" not in r.text
        assert r.json()["government_ids"].get("ssn_last4") == "3456"


class TestViews:
    def test_sa_views(self, sa):
        r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/ssn/views", headers=sa)
        assert r.status_code == 200
        d = r.json()
        assert d["total"] == audit_count()
        assert d["views"][0]["actor"]["email"] == "qa.sa@theexchangealliance.org"
        assert "at" in d["views"][0]

    def test_staff_views_403(self, staff):
        r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/ssn/views", headers=staff)
        assert r.status_code == 403

    def test_partner_views_403(self, partner):
        r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/ssn/views", headers=partner)
        assert r.status_code in (401, 403)
