# Self-log undo (Part A) + guards (Part B) regression tests — iteration 253
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TINA = "9423e474-7a2c-4974-a78d-39e6d84e2e75"
NOINV = "fc1cb169-600e-4e6c-81be-ff4899cac3d8"  # Jeffrey Duane Childers: active, no invoice lines
CREATED = []


def _tok(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    return r.json().get("token") if r.status_code == 200 else None


@pytest.fixture(scope="module")
def sa():
    t = _tok("qa.sa@theexchangealliance.org", "246810")
    if not t:
        pytest.skip("SA sign-in failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {t}"})
    yield s
    for pid in CREATED:
        r = s.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/void", json={"notes": "QA cleanup test"})
        print("void", pid, r.status_code)


@pytest.fixture(scope="module")
def partner():
    t = _tok("qa.partner@theexchangealliance.org", "123456")
    if not t:
        pytest.skip("partner sign-in failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {t}"})
    return s


def week(s, rid, wk):
    d = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}").json()
    return next(w for w in d["weeks_detail"] if w["week_ending"] == wk)


# Part A: Tina already undone
def test_tina_oct16_relinked(sa):
    w = week(sa, TINA, "2026-10-16")
    assert w["rent_paid"] == 0 and w["cm_paid"] == 0
    assert w["rent_pending"] == 175 and w["cm_pending"] == 125
    assert w["paycheck_logged"] == 0 and all(p.get("pending") for p in w["paychecks_went"])  # only the invoice's own pay, awaiting employer
    assert w["ledger"] is True
    assert w["invoices"][0]["number"] == "18D28435" and w["invoices"][0]["settled"] is False


def test_tina_fixlog_originals_kept(sa):
    w = week(sa, TINA, "2026-10-16")
    notes = [(f.get("note"), (f.get("by") or {}).get("name")) for f in w.get("fixes", [])]
    print(notes)
    assert ("Paid CM", "William O. Smith") in notes
    assert ("Paid Rent", "William O. Smith") in notes


def test_reundo_409(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TINA}/undo-selflog",
                json={"week": "2026-10-16", "paycheck_id": "002a62bb-dc05-45a7-b788-c9d08aa836c0", "note": "QA re-undo idempotency"})
    print(r.text)
    assert r.status_code == 409 and "Already undone" in r.json()["detail"]


def test_preview_paid_invoice_409(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TINA}/undo-selflog/preview",
                json={"week": "2026-10-02", "paycheck_id": "8f60c207-1e2d-4e12-8368-5b4af2ec1b1d"})
    print(r.text)
    assert r.status_code == 409 and "Invoice #9F50001F is already paid" in r.json()["detail"]


def test_preview_non_sa_403(partner):
    r = partner.post(f"{BASE_URL}/api/fin/flow/dues/{TINA}/undo-selflog/preview",
                     json={"week": "2026-10-02", "paycheck_id": "8f60c207-1e2d-4e12-8368-5b4af2ec1b1d"})
    print(r.status_code, r.text[:200])
    assert r.status_code == 403
    r = partner.post(f"{BASE_URL}/api/fin/flow/dues/{TINA}/undo-selflog",
                     json={"week": "2026-10-16", "paycheck_id": "x", "note": "QA nonsa test"})
    assert r.status_code == 403


def test_confirm_requires_reason(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TINA}/undo-selflog", json={"week": "2026-10-02", "paycheck_id": "8f60c207-1e2d-4e12-8368-5b4af2ec1b1d", "note": "ab"})
    assert r.status_code == 422 and "reason" in r.json()["detail"]


# Part B1: self-log on unpaid invoice blocked; SA override logs audit
B1 = {"resident_id": TINA, "pay_period_start": "2026-10-18", "pay_period_end": "2026-10-24", "gross_amount": 497.75,
      "split": {"case_management": 125, "rent": 175, "checking": 197.75}}


def test_b1_block(sa):
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=B1)
    print(r.text)
    assert r.status_code == 422
    assert "This week is on invoice #6FFF9F54 and not paid yet" in r.json()["detail"]


def test_b1_override(sa):
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json={**B1, "override_reason": "QA override test reason"})
    print(r.status_code, r.text[:300])
    assert r.status_code == 201
    d = r.json()
    CREATED.append(d["id"])
    assert d["invoice_override"]["invoice_number"] == "6FFF9F54"


# Part B2: typed rent fix on unpaid invoice week blocked
def test_b2_fix_guard(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TINA}/fix", json={"action": "adjust", "week": "2026-10-23", "field": "rent_paid", "target": 999, "note": "QA guard test"})
    print(r.text)
    assert r.status_code == 422 and ("8218BA10" in r.json()["detail"] or "reads only the ledger" in r.json()["detail"])


# Part B3: waterfall enforcement
def test_b3_bad_split(sa):
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": NOINV, "pay_period_start": "2026-10-18", "pay_period_end": "2026-10-24", "gross_amount": 300,
                                                         "split": {"checking": 300}})
    print(r.text)
    if r.status_code == 201:
        CREATED.append(r.json()["id"])
    assert r.status_code == 422 and "This split skips the payment order" in r.json()["detail"]


def test_b3_good_split(sa):
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": NOINV, "pay_period_start": "2026-10-18", "pay_period_end": "2026-10-24", "gross_amount": 300,
                                                         "split": {"case_management": 125, "rent": 175}})
    print(r.status_code, r.text[:400])
    if r.status_code == 201:
        CREATED.append(r.json()["id"])
    assert r.status_code == 201


# Part B4: problems
def test_b4_problems(sa):
    r = sa.get(f"{BASE_URL}/api/problems")
    assert r.status_code == 200
    d = r.json()
    items = d.get("problems", d) if isinstance(d, dict) else d
    sl = [p for p in items if p.get("code") == "selflog_unpaid_invoice"]
    print(len(sl), sl[:2])
    assert sl
    for p in sl:
        for k in ("week", "paycheckId", "invoiceNumber", "exactMatch"):
            assert k in p["ctx"], (k, p["ctx"])
    assert not [p for p in sl if p.get("ctx", {}).get("week") == "2026-10-16" and TINA in str(p)]


def test_board_loads(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"})
    assert r.status_code == 200
