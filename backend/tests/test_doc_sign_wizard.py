# Doc signing wizard regression: recipient list, form blanks, signed PDF content (script signature, PMC names, blank stamps).
# Pre-req: TESTSIGN_1..3 seeded via tests/_seed_testsign.py and signed via the UI wizard (blank answers below).
import io
import os
import pytest
import requests
from pypdf import PdfReader

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"
PMC = ["William Smith", "Heather Alexander", "Andrew McDonald"]


@pytest.fixture(scope="module")
def rtoken():
    s = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    if s.status_code != 200:
        pytest.skip("staff login failed")
    r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/portal-session", headers={"Authorization": f"Bearer {s.json()['token']}"}, timeout=30)
    assert r.status_code in (200, 201)
    return r.json()["token"]


def pdf_pages(rtoken, qid):
    r = requests.get(f"{BASE_URL}/api/docs/resident/{qid}/file", params={"token": rtoken}, timeout=60)
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"].startswith("application/pdf")
    return [p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages]


# Recipient list: all three TESTSIGN docs signed, waiting 0
def test_list_all_signed(rtoken):
    d = requests.get(f"{BASE_URL}/api/docs/resident", params={"token": rtoken}, timeout=30).json()
    rows = {x["id"]: x for x in d["documents"] if x["id"].startswith("TESTSIGN_")}
    assert set(rows) == {"TESTSIGN_1", "TESTSIGN_2", "TESTSIGN_3"}
    assert all(x["status"] == "signed" for x in rows.values())
    assert all(x["typed_name"] == "Z-Will Smith" for x in rows.values())
    assert d["profile_complete"] is True


# Re-signing a signed doc is rejected
def test_resign_409(rtoken):
    r = requests.post(f"{BASE_URL}/api/docs/resident/TESTSIGN_1/sign", params={"token": rtoken}, json={"typed_name": "Z-Will Smith", "agree": True, "fills": {}}, timeout=30)
    assert r.status_code == 409


@pytest.mark.parametrize("qid,answer", [("TESTSIGN_1", "TESTSIGN Peanut allergy"), ("TESTSIGN_2", "TESTSIGN Dr Clinic"), ("TESTSIGN_3", "TESTSIGN Peanut allergy")])
def test_signed_pdf_contents(rtoken, qid, answer):
    pages = pdf_pages(rtoken, qid)
    cert = pages[-1]
    body = "\n".join(pages[:-1])
    assert "Signature Certificate" in cert
    assert "Z-Will Smith" in cert  # script signature on certificate
    assert answer in body, f"blank answer not stamped in {qid}"
    assert "Z-Will Smith" in body  # signature box stamped on doc page
    if qid == "TESTSIGN_3":  # library copy without pmc_* fields -> PMC fallback on certificate
        assert "Program Management Committee" in cert
        for n in PMC:
            assert n in cert
    else:  # PMC fields present -> names stamped on the pages, no fallback block
        assert "Program Management Committee" not in cert
        for n in PMC:
            assert n in body
