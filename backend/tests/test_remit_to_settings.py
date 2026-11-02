# Invoice remit-to platform settings + invoice PDF (iteration 291)
import io
import os
import sys

import pytest
import requests
from pypdf import PdfReader

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
DEFAULTS = {
    "legal_name": "The Learning Institute for Empowerment, LLC", "entity_type": "South Carolina LLC",
    "address": "7433 Springside Drive", "city_state_zip": "Myrtle Beach, SC 29588", "ein": "92-1652917",
    "phone": "(843) 424-2655", "email": "will.smith@hoh2life.com", "managing_member": "William Oscar Smith, Managing Member / Senior Member",
    "instructions": "Make checks payable to The Learning Institute for Empowerment, LLC. ACH / wire details provided upon written request to will.smith@hoh2life.com.",
}


def _login(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {ident}: {r.status_code} {r.text[:200]}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    s = requests.Session()
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    else:
        s.cookies.update(r.cookies)
    return s


@pytest.fixture(scope="module")
def sa():
    s = _login("qa.sa@theexchangealliance.org", "246810")
    yield s
    s.put(f"{API}/platform-settings/remit-to", json=DEFAULTS, timeout=30)  # restore


@pytest.fixture(scope="module")
def staff():
    return _login("test.staffdocs@theexchangealliance.org", "975310")


def _pdf_text(b):
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(b)).pages)


def _any_invoice(sa):
    r = sa.get(f"{API}/fin/invoices", timeout=30)
    assert r.status_code == 200, r.text[:200]
    d = r.json()
    items = d if isinstance(d, list) else (d.get("items") or d.get("invoices") or [])
    if not items:
        pytest.skip("no invoices")
    return items[0]["id"]


class TestRemitGet:
    def test_sa_defaults(self, sa):
        r = sa.get(f"{API}/platform-settings/remit-to", timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["legal_name"] == DEFAULTS["legal_name"]
        assert d["ein"] == "92-1652917"
        assert d["can_edit"] is True
        for k in DEFAULTS:
            assert k in d

    def test_staff_cannot_edit(self, staff):
        r = staff.get(f"{API}/platform-settings/remit-to", timeout=30)
        assert r.status_code == 200
        assert r.json()["can_edit"] is False

    def test_unauth(self):
        r = requests.get(f"{API}/platform-settings/remit-to", timeout=30)
        assert r.status_code in (401, 403)


class TestRemitPut:
    def test_staff_403(self, staff):
        r = staff.put(f"{API}/platform-settings/remit-to", json=DEFAULTS, timeout=30)
        assert r.status_code == 403

    def test_short_name_422(self, sa):
        r = sa.put(f"{API}/platform-settings/remit-to", json={**DEFAULTS, "legal_name": "ab"}, timeout=30)
        assert r.status_code == 422

    def test_whitespace_name_422(self, sa):
        r = sa.put(f"{API}/platform-settings/remit-to", json={**DEFAULTS, "legal_name": "   a   "}, timeout=30)
        assert r.status_code == 422

    def test_missing_name_422(self, sa):
        body = {k: v for k, v in DEFAULTS.items() if k != "legal_name"}
        r = sa.put(f"{API}/platform-settings/remit-to", json=body, timeout=30)
        assert r.status_code == 422

    def test_sa_update_persists_and_pdf(self, sa):
        inv = _any_invoice(sa)
        r = sa.get(f"{API}/fin/invoices/{inv}/pdf", timeout=60)
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/pdf")
        t = _pdf_text(r.content)
        for s in ("The Exchange Alliance", "The Learning Institute for Empowerment, LLC", "REMIT PAYMENT TO",
                  "7433 Springside Drive", "EIN 92-1652917", "Make checks payable to"):
            assert s in t, f"missing {s!r} in PDF text"
        new = {**DEFAULTS, "phone": "(843) 555-0199", "managing_member": "  TEST   Member  "}
        r = sa.put(f"{API}/platform-settings/remit-to", json=new, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["phone"] == "(843) 555-0199"
        assert r.json()["managing_member"] == "TEST Member"  # whitespace collapsed
        g = sa.get(f"{API}/platform-settings/remit-to", timeout=30).json()
        assert g["phone"] == "(843) 555-0199"
        t2 = _pdf_text(sa.get(f"{API}/fin/invoices/{inv}/pdf", timeout=60).content)
        assert "(843) 555-0199" in t2
        assert "(843) 424-2655" not in t2
        # restore
        r = sa.put(f"{API}/platform-settings/remit-to", json=DEFAULTS, timeout=30)
        assert r.status_code == 200 and r.json()["phone"] == DEFAULTS["phone"]

    def test_audit_row(self):
        sys.path.insert(0, "/app/backend")
        import asyncio
        from dotenv import load_dotenv
        from motor.motor_asyncio import AsyncIOMotorClient
        load_dotenv("/app/backend/.env")

        async def q():
            db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
            return await db.sys_console_audit.find_one({"target_id": "remit_to", "changes.phone.to": "(843) 555-0199"}, {"_id": 0}, sort=[("at", -1)])
        row = asyncio.run(q())
        assert row and row["target_kind"] == "platform_setting"
        assert row["actor"]["email"] == "qa.sa@theexchangealliance.org"
        assert "phone" in row["changes"]


class TestLaborPdf:
    def test_labor_pdf_uses_settings(self):
        sys.path.insert(0, "/app/backend")
        from finance_engine.labor_invoice import _pdf
        cfg = {**DEFAULTS, "phone": "(843) 555-0111", "instructions": "TEST pay via ACH routing on request only please."}
        inv = {"invoice_number": "TESTX001", "cycle": "January 2026", "period_start": "2026-01-01", "period_end": "2026-01-07",
               "invoice_date": "2026-01-08", "total_amount": 100.0}
        vendor = {"name": "TEST Vendor", "email": "t@x.com", "address": "1 Main St, Town SC"}
        lines = [{"resident_name": "TEST Res", "reg_hours": 5, "ot_hours": 0, "bill_rate": 20, "line_bill": 100}]
        t = _pdf_text(_pdf(inv, vendor, lines, "abc", "now", cfg))
        for s in ("BILLED BY", "The Learning Institute for Empowerment, LLC", "Phone: (843) 555-0111", "REMIT PAYMENT TO",
                  "PAYMENT INSTRUCTIONS", "TEST pay via ACH", "EIN #92-1652917", "7433 Springside Drive"):
            assert s in t, f"missing {s!r}"
        t0 = _pdf_text(_pdf(inv, vendor, lines, "abc", "now", None))
        assert "REMIT CHECKS TO" in t0
