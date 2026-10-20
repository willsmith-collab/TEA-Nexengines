# Resident Labor Invoice (per-line pay/bill rates), PDF hides pay, draft delete vs void guards. Voids/deletes everything it creates.
import io
import os
import re

import pytest
import requests
from pypdf import PdfReader

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
VID = "ef7a3519-0916-496c-a8f2-35897b324b44"
LEGACY = "a22c1bd0-9cba-461e-8587-892b3203026e"
CREATED, DRAFTS = [], []


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    yield ss
    for iid in CREATED:
        print("void", iid, ss.patch(f"{API}/fin/invoices/{iid}/void", json={"void_reason": "qa test"}, timeout=30).status_code)
    for iid in DRAFTS:
        print("del", iid, ss.delete(f"{API}/fin/invoices/{iid}", timeout=30).status_code)
    vend = ss.get(f"{API}/fin/vendors/{VID}", timeout=30).json()
    if vend.get("bill_rate") != 14 or vend.get("pay_rate") != 12.5:
        ss.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": 14, "pay_rate": 12.5}, timeout=30)


@pytest.fixture(scope="module")
def rids(s):
    d = s.get(f"{API}/fin/residents", params={"status": "active"}, timeout=30).json()
    return [x["id"] for x in d["residents"][:2]]


def _body(rids, lines=None, **kw):
    b = {"vendor_id": VID, "period_start": "2026-01-04", "period_end": "2026-01-10", "invoice_date": "2026-01-10",
         "lines": lines or [{"resident_id": rids[0], "reg_hours": 40, "ot_hours": 2, "pay_rate": 12.5, "bill_rate": 14}]}
    b.update(kw)
    return b


def _draft(s):
    r = s.post(f"{API}/fin/invoices", json={"vendor_id": VID, "invoice_date": "2026-01-10", "period_start": "2026-01-04", "period_end": "2026-01-10",
                                            "lines": [{"description": "TEST_ line", "quantity": 1, "unit_amount": 10, "bucket": "overhead"}]}, timeout=30)
    assert r.status_code == 201, r.text
    return r.json()


class TestPrefill:
    def test_rates_no_residents(self, s):
        r = s.get(f"{API}/fin/labor-invoices/prefill", params={"vendor_id": VID}, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["bill_rate"] == 14 and d["pay_rate"] == 12.5
        assert "residents" not in d
        assert d["vendor"]["name"].startswith("Core Linen")

    def test_prefill_bad_vendor(self, s):
        assert s.get(f"{API}/fin/labor-invoices/prefill", params={"vendor_id": "nope"}, timeout=30).status_code == 404


class TestCreate:
    def test_example_math_and_pdf(self, s, rids):
        r = s.post(f"{API}/fin/labor-invoices", json=_body(rids), timeout=60)
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        ln = d["lines"][0]
        assert ln["line_bill"] == 602.0 and ln["line_pay"] == 537.5 and ln["agency_overhead"] == 64.5
        assert ln["pay_rate"] == 12.5 and ln["bill_rate"] == 14
        assert d["total_amount"] == 602.0 and d["total_pay"] == 537.5 and d["agency_margin"] == 64.5
        assert d["status"] == "approved" and d["kind"] == "resident_labor" and re.fullmatch(r"[0-9A-F]{8}", d["invoice_number"])
        g = s.get(f"{API}/fin/invoices/{d['id']}", timeout=30).json()
        assert g["total_amount"] == 602.0 and g["total_pay"] == 537.5
        gl = g.get("lines") or []
        assert gl and gl[0]["line_pay"] == 537.5
        p = s.get(f"{API}/fin/invoices/{d['id']}/document", timeout=60)
        assert p.status_code == 200 and "application/pdf" in p.headers.get("content-type", "")
        text = "\n".join(pg.extract_text() for pg in PdfReader(io.BytesIO(p.content)).pages)
        print(text)
        assert "602.00" in text and "14.00" in text
        for bad in ("12.50", "537.50", "64.50", "Pay rate", "Pay Rate", "pay rate"):
            assert bad not in text, f"PDF leaks {bad}"

    def test_multi_line_different_rates(self, s, rids):
        if len(rids) < 2:
            pytest.skip("need 2 residents")
        lines = [{"resident_id": rids[0], "reg_hours": 10, "ot_hours": 0, "pay_rate": 10, "bill_rate": 15},
                 {"resident_id": rids[1], "reg_hours": 0, "ot_hours": 4, "pay_rate": 20, "bill_rate": 25}]
        r = s.post(f"{API}/fin/labor-invoices", json=_body(rids, lines), timeout=60)
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        assert d["total_amount"] == 150 + 150 and d["total_pay"] == 100 + 120 and d["agency_margin"] == 80

    @pytest.mark.parametrize("patch", [{"pay_rate": 0}, {"bill_rate": 0}, {"pay_rate": None}, {"bill_rate": -1}])
    def test_bad_rates_422(self, s, rids, patch):
        ln = {"resident_id": rids[0], "reg_hours": 5, "ot_hours": 0, "pay_rate": 12.5, "bill_rate": 14}
        ln.update(patch)
        ln = {k: v for k, v in ln.items() if v is not None}
        assert s.post(f"{API}/fin/labor-invoices", json=_body(rids, [ln]), timeout=30).status_code == 422

    def test_legacy_invoice_level_rate_rejected(self, s, rids):
        b = _body(rids, [{"resident_id": rids[0], "reg_hours": 5}], bill_rate=14)
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 422

    def test_no_hours_dup_dates_vendor_resident(self, s, rids):
        ln = {"resident_id": rids[0], "reg_hours": 0, "ot_hours": 0, "pay_rate": 12.5, "bill_rate": 14}
        assert s.post(f"{API}/fin/labor-invoices", json=_body(rids, [ln]), timeout=30).status_code == 422
        ln["reg_hours"] = 1
        assert s.post(f"{API}/fin/labor-invoices", json=_body(rids, [ln, ln]), timeout=30).status_code == 422
        assert s.post(f"{API}/fin/labor-invoices", json=_body(rids, period_start="2026-01-12"), timeout=30).status_code == 422
        assert s.post(f"{API}/fin/labor-invoices", json=_body(rids, invoice_date="2026-13-40"), timeout=30).status_code == 422
        assert s.post(f"{API}/fin/labor-invoices", json=_body(rids, vendor_id="nope"), timeout=30).status_code == 404
        assert s.post(f"{API}/fin/labor-invoices", json=_body(["nope"]), timeout=30).status_code == 422

    def test_unauth(self, rids):
        assert requests.post(f"{API}/fin/labor-invoices", json=_body(rids), timeout=30).status_code in (401, 403)


class TestDeleteVoid:
    def test_delete_draft(self, s):
        d = _draft(s)
        r = s.delete(f"{API}/fin/invoices/{d['id']}", timeout=30)
        assert r.status_code == 200 and r.json() == {"deleted": True, "id": d["id"]}
        assert s.get(f"{API}/fin/invoices/{d['id']}", timeout=30).status_code == 404

    def test_void_draft_409(self, s):
        d = _draft(s)
        DRAFTS.append(d["id"])
        r = s.patch(f"{API}/fin/invoices/{d['id']}/void", json={"void_reason": "qa test"}, timeout=30)
        assert r.status_code == 409 and "Drafts are deleted" in r.json()["detail"]

    def test_delete_submitted_409_then_void(self, s):
        d = _draft(s)
        assert s.patch(f"{API}/fin/invoices/{d['id']}/submit", timeout=30).status_code == 200
        r = s.delete(f"{API}/fin/invoices/{d['id']}", timeout=30)
        assert r.status_code == 409
        v = s.patch(f"{API}/fin/invoices/{d['id']}/void", json={"void_reason": "qa test"}, timeout=30)
        assert v.status_code == 200 and v.json()["status"] == "voided"
        assert s.delete(f"{API}/fin/invoices/{d['id']}", timeout=30).status_code == 409

    def test_delete_approved_labor_409(self, s):
        assert CREATED
        assert s.delete(f"{API}/fin/invoices/{CREATED[0]}", timeout=30).status_code == 409

    def test_delete_legacy_409(self, s):
        assert s.delete(f"{API}/fin/invoices/{LEGACY}", timeout=30).status_code == 409

    def test_delete_missing_404(self, s):
        assert s.delete(f"{API}/fin/invoices/nope-nope", timeout=30).status_code == 404

    def test_delete_unauth(self):
        assert requests.delete(f"{API}/fin/invoices/whatever", timeout=30).status_code in (401, 403)


class TestVendorRates:
    def test_patch_pay_and_bill(self, s):
        r = s.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": 15.5, "pay_rate": 13}, timeout=30)
        assert r.status_code == 200 and r.json()["bill_rate"] == 15.5 and r.json()["pay_rate"] == 13
        r = s.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": 14, "pay_rate": 12.5}, timeout=30)
        assert r.status_code == 200
        g = s.get(f"{API}/fin/vendors/{VID}", timeout=30).json()
        assert g["bill_rate"] == 14 and g["pay_rate"] == 12.5
        assert s.patch(f"{API}/fin/vendors/{VID}", json={"pay_rate": -1}, timeout=30).status_code == 422
