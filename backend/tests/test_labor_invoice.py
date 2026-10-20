# Resident Labor Invoice: prefill, create, validation, PDF, vendor bill_rate/tax_id patch. Voids every invoice it creates.
import io
import os
import re

import pytest
import requests
from pypdf import PdfReader

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
VID = "ef7a3519-0916-496c-a8f2-35897b324b44"
CREATED = []


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    yield ss
    for iid in CREATED:
        v = ss.patch(f"{API}/fin/invoices/{iid}/void", json={"void_reason": "qa test"}, timeout=30)
        print("void", iid, v.status_code)
    vend = ss.get(f"{API}/fin/vendors/{VID}", timeout=30).json()
    if vend.get("bill_rate") != 14:
        ss.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": 14}, timeout=30)


@pytest.fixture(scope="module")
def prefill(s):
    r = s.get(f"{API}/fin/labor-invoices/prefill", params={"vendor_id": VID}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _body(rids, **kw):
    b = {"vendor_id": VID, "period_start": "2026-01-04", "period_end": "2026-01-10", "invoice_date": "2026-01-10", "bill_rate": 14,
         "lines": [{"resident_id": rids[0], "reg_hours": 40, "ot_hours": 5}] + ([{"resident_id": rids[1], "reg_hours": 32.5, "ot_hours": 0}] if len(rids) > 1 else [])}
    b.update(kw)
    return b


class TestPrefill:
    def test_rate_and_residents(self, prefill):
        assert prefill["bill_rate"] == 14
        assert prefill["vendor"]["name"].startswith("Core Linen")
        assert isinstance(prefill["residents"], list) and len(prefill["residents"]) > 0
        assert all("id" in x and x["name"] for x in prefill["residents"])
        print("residents", len(prefill["residents"]), [x["name"] for x in prefill["residents"]][:10])

    def test_prefill_bad_vendor(self, s):
        assert s.get(f"{API}/fin/labor-invoices/prefill", params={"vendor_id": "nope"}, timeout=30).status_code == 404


class TestCreate:
    def test_create_math_and_pdf(self, s, prefill):
        rids = [x["id"] for x in prefill["residents"][:2]]
        r = s.post(f"{API}/fin/labor-invoices", json=_body(rids), timeout=60)
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        assert d["status"] == "approved" and d["flow"] == "receivable" and d["kind"] == "resident_labor"
        assert re.fullmatch(r"[0-9A-F]{8}", d["invoice_number"])
        assert d["lines"][0]["line_bill"] == round(40 * 14 + 5 * 14 * 1.5, 2) == 665.0
        exp = 665.0 + (32.5 * 14 if len(rids) > 1 else 0)
        assert d["total_amount"] == exp
        assert d["due_date"] == "2026-01-25"
        assert d["cycle"] == "January 2026"
        # GET persisted
        g = s.get(f"{API}/fin/invoices/{d['id']}", timeout=30)
        assert g.status_code == 200
        assert g.json()["total_amount"] == exp
        # PDF
        p = s.get(f"{API}/fin/invoices/{d['id']}/document", timeout=60)
        assert p.status_code == 200
        assert "application/pdf" in p.headers.get("content-type", "")
        pdf = PdfReader(io.BytesIO(p.content))
        assert len(pdf.pages) == 2
        t1, t2 = pdf.pages[0].extract_text(), pdf.pages[1].extract_text()
        print("PAGE1\n", t1, "\nPAGE2\n", t2)
        assert f"RESIDENT LABOR INVOICE" in t1 and d["invoice_number"] in t1
        assert "EIN #92-1652917" in t1 and "Core Linen" in t1 and "TOTAL" in t1
        assert "AMOUNT DUE" in t2 and "NET 15" in t2 and "REMITTANCE" in t2 and "Tamper-Seal" in t2

    def test_no_hours_422(self, s, prefill):
        rid = prefill["residents"][0]["id"]
        b = _body([rid]); b["lines"] = [{"resident_id": rid, "reg_hours": 0, "ot_hours": 0}]
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 422

    def test_duplicate_422(self, s, prefill):
        rid = prefill["residents"][0]["id"]
        b = _body([rid]); b["lines"] = [{"resident_id": rid, "reg_hours": 1}, {"resident_id": rid, "reg_hours": 2}]
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 422

    def test_start_after_end_422(self, s, prefill):
        b = _body([prefill["residents"][0]["id"]], period_start="2026-01-12")
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 422

    def test_bad_vendor_404(self, s, prefill):
        b = _body([prefill["residents"][0]["id"]], vendor_id="nope")
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 404

    def test_bad_resident_422(self, s):
        b = _body(["no-such-resident"])
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 422

    def test_bad_date_422(self, s, prefill):
        b = _body([prefill["residents"][0]["id"]], invoice_date="2026-13-40")
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 422

    def test_zero_rate_422(self, s, prefill):
        b = _body([prefill["residents"][0]["id"]], bill_rate=0)
        assert s.post(f"{API}/fin/labor-invoices", json=b, timeout=30).status_code == 422

    def test_unauth_401(self, prefill):
        r = requests.post(f"{API}/fin/labor-invoices", json=_body([prefill["residents"][0]["id"]]), timeout=30)
        assert r.status_code in (401, 403)


class TestVendorPatch:
    def test_bill_rate_and_tax_id(self, s):
        orig = s.get(f"{API}/fin/vendors/{VID}", timeout=30).json()
        r = s.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": 15.5, "tax_id": orig.get("tax_id") or ""}, timeout=30)
        assert r.status_code == 200 and r.json()["bill_rate"] == 15.5
        r = s.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": ""}, timeout=30)
        assert r.status_code == 200 and r.json()["bill_rate"] == 15.5  # '' ignored
        r = s.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": 14, "tax_id": "TEST-TAX"}, timeout=30)
        assert r.status_code == 200 and r.json()["bill_rate"] == 14 and r.json()["tax_id"] == "TEST-TAX"
        assert s.get(f"{API}/fin/vendors/{VID}", timeout=30).json()["tax_id"] == "TEST-TAX"
        s.patch(f"{API}/fin/vendors/{VID}", json={"tax_id": orig.get("tax_id") or ""}, timeout=30)
        assert s.patch(f"{API}/fin/vendors/{VID}", json={"bill_rate": -1}, timeout=30).status_code == 422
        assert s.get(f"{API}/fin/vendors/{VID}", timeout=30).json()["bill_rate"] == 14
