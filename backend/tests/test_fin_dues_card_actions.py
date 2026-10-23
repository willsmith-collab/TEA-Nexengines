# Finance Report > Rent & CM resident week view: invoices[] fields + Mark paid (receive) then reverse round trip
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "ab858666-bdfe-4aba-bad9-601994d201ba"  # James Shaw


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    x.headers.update({"User-Agent": "Mozilla/5.0 pytest"})
    r = x.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    x.headers.update({"Authorization": f"Bearer {tok}"})
    return x


def _invoices(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{RID}")
    assert r.status_code == 200, r.text
    return [i for w in r.json()["weeks_detail"] for i in w.get("invoices", [])]


def test_invoice_entry_fields(s):
    inv = _invoices(s)
    assert inv, "James Shaw should have invoices"
    for i in inv:
        for k in ("id", "number", "amount", "settled", "can_mark_paid", "balance_due", "invoice_date"):
            assert k in i
        assert isinstance(i["can_mark_paid"], bool)
        if i["can_mark_paid"]:
            assert not i["settled"] and i["balance_due"] > 0
    markable = {i["id"] for i in inv if i["can_mark_paid"]}
    print("markable", len(markable))
    assert len(markable) >= 1


def test_dues_board_requires_auth():
    r = requests.get(f"{BASE_URL}/api/fin/flow/dues/{RID}", headers={"User-Agent": "Mozilla/5.0"})
    assert r.status_code in (401, 403)


def test_receive_then_reverse_roundtrip(s):
    inv = [i for i in _invoices(s) if i["can_mark_paid"]]
    i = inv[0]
    iid = i["id"]
    # bad method rejected
    bad = s.post(f"{BASE_URL}/api/fin/invoices/{iid}/receive", json={"received_on": i["invoice_date"], "method": "bitcoin", "reference": "", "note": ""})
    assert bad.status_code == 422
    r = s.post(f"{BASE_URL}/api/fin/invoices/{iid}/receive", json={"received_on": i["invoice_date"], "method": "check", "reference": "TEST_123", "note": "TEST_ receive"})
    assert r.status_code == 200, r.text
    body = r.json()
    inv_doc = body.get("invoice", body)
    assert inv_doc["status"] == "paid"
    idx = len(inv_doc["payments"]) - 1
    try:
        after = [x for x in _invoices(s) if x["id"] == iid]
        assert after and all(x["settled"] and not x["can_mark_paid"] for x in after)
        again = s.post(f"{BASE_URL}/api/fin/invoices/{iid}/receive", json={"received_on": i["invoice_date"], "method": "check", "reference": "", "note": ""})
        assert again.status_code == 409
    finally:
        rv = s.post(f"{BASE_URL}/api/fin/invoices/{iid}/payments/{idx}/reverse", json={"reason": "TEST_ undo automated receive"})
        assert rv.status_code == 200, rv.text
    back = [x for x in _invoices(s) if x["id"] == iid]
    assert back and all(x["can_mark_paid"] and not x["settled"] for x in back)
    assert back[0]["balance_due"] == i["balance_due"]
