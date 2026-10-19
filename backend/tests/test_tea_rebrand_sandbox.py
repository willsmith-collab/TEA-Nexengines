# TEA rebrand: sandbox presets (government/faith_nonprofit/business) + finance report filenames
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
QA_EMAIL = "qa.sa@theexchangealliance.org"
QA_PASS = "QaSuper2026!x"
EXPECTED = {
    "government": ("referral", "case", "case manager"),
    "faith_nonprofit": ("partner", "commitment", "volunteer"),
    "business": ("employer", "opening", "job coach"),
}
BANNED = ["hvac", "patient", "attorney", "field services", "legal", "clinic", "nexengines", "next engines"]


@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def session_data(s):
    r = s.post(f"{BASE_URL}/api/sandbox/session", json={})
    assert r.status_code == 200, r.text
    return r.json()


def test_default_industry_government(session_data):
    assert session_data["session"]["industry"] == "government"
    assert "industry_preset" in session_data


def test_industries_list(s):
    r = s.get(f"{BASE_URL}/api/sandbox/industries")
    assert r.status_code == 200, r.text
    txt = r.text.lower()
    for k in EXPECTED:
        assert k in txt
    for old in ["field_services", "legal_finance", "health_wellness"]:
        assert old not in txt


@pytest.mark.parametrize("ind", list(EXPECTED))
def test_switch_industry_and_terms(s, session_data, ind):
    sid = session_data["session"].get("id") or session_data["session"].get("session_id")
    tok = session_data["session"].get("token")
    hdr = {"X-Sandbox-Token": tok} if tok else {}
    r = s.post(f"{BASE_URL}/api/sandbox/session/{sid}/switch", json={"industry": ind}, headers=hdr)
    assert r.status_code == 200, r.text
    body = r.json()
    preset_txt = str(body.get("industry_preset", body)).lower()
    for t in EXPECTED[ind]:
        assert t in preset_txt, f"{ind}: missing {t}"
    for b in BANNED:
        assert b not in preset_txt, f"{ind}: banned word {b}"


def test_old_key_rejected(s, session_data):
    sid = session_data["session"].get("id") or session_data["session"].get("session_id")
    r = s.post(f"{BASE_URL}/api/sandbox/session/{sid}/switch", json={"industry": "field_services"})
    assert r.status_code == 400
    r = s.post(f"{BASE_URL}/api/sandbox/session", json={"industry": "health_wellness"})
    assert r.status_code in (400, 404, 405, 422)


@pytest.fixture(scope="module")
def token(s):
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": QA_EMAIL, "password": QA_PASS})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.mark.parametrize("path,prefix", [
    ("/api/finance/reports/pl.pdf", "TEA-PL-"),
    ("/api/finance/reports/k1-summary.pdf", "TEA-K1-Summary-"),
    ("/api/finance/reports/tax-package.pdf", "TEA-Tax-Package-"),
])
def test_finance_report_filenames(s, token, path, prefix):
    r = s.get(f"{BASE_URL}{path}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text[:300]
    cd = r.headers.get("content-disposition", "")
    assert f'filename="{prefix}' in cd, cd
    assert r.content[:4] == b"%PDF"
