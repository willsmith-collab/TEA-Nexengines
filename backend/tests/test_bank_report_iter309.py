# Bank Report PDF export (GET /api/fin/bank-report/pdf) - auth, validation, content
import io
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
EP = f"{BASE_URL}/api/fin/bank-report/pdf"


def _tok(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code} {r.text[:200]}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": f"Bearer {_tok('qa.sa@theexchangealliance.org', '246810')}"}


@pytest.fixture(scope="module")
def staff():
    return {"Authorization": f"Bearer {_tok('test.staffdocs@theexchangealliance.org', '975310')}"}


def test_unauth_rejected():
    r = requests.get(EP, params={"date_from": "2026-10-01", "date_to": "2026-11-30"}, timeout=30)
    assert r.status_code in (401, 403)


def test_staff_forbidden(staff):
    r = requests.get(EP, params={"date_from": "2026-10-01", "date_to": "2026-11-30"}, headers=staff, timeout=30)
    assert r.status_code == 403, r.text


def test_reversed_range_422(sa):
    r = requests.get(EP, params={"date_from": "2026-11-30", "date_to": "2026-10-01"}, headers=sa, timeout=30)
    assert r.status_code == 422, r.text


def test_bad_format_422(sa):
    r = requests.get(EP, params={"date_from": "2026/10/01", "date_to": "2026-11-30"}, headers=sa, timeout=30)
    assert r.status_code == 422
    r = requests.get(EP, params={"date_from": "2026-10-01"}, headers=sa, timeout=30)
    assert r.status_code == 422


def test_valid_pdf(sa):
    r = requests.get(EP, params={"date_from": "2026-10-01", "date_to": "2026-11-30"}, headers=sa, timeout=90)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"].startswith("application/pdf")
    assert "TEA_Bank_Report_2026-10-01_to_2026-11-30.pdf" in r.headers.get("content-disposition", "")
    assert r.content[:4] == b"%PDF"
    from pypdf import PdfReader
    rd = PdfReader(io.BytesIO(r.content))
    n = len(rd.pages)
    print("pages", n)
    assert n == 6
    texts = [p.extract_text() for p in rd.pages]
    for i, t in enumerate(texts, 1):
        assert f"Page {i} of {n}" in t, f"footer missing on page {i}"
    full = "\n".join(texts)
    for h in ["1. Cash Flow Summary", "2. Bank Account Balances", "3. Transaction History", "4. Payroll", "5. Income by Source", "6. Liabilities", "6a.", "6b.", "6c."]:
        assert h in full, h
    if "TEST" in full:
        print("WARNING: TEST rows present in real registers (prior test residue)")


def test_single_day_and_empty_range(sa):
    r = requests.get(EP, params={"date_from": "2020-01-01", "date_to": "2020-01-01"}, headers=sa, timeout=90)
    assert r.status_code == 200
    assert r.content[:4] == b"%PDF"
