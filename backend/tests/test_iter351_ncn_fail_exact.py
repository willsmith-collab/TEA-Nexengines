# Iter 351: SMS NCN blocked when text not delivered (502, nothing charged), ncn:false still 200;
# labor invoice exact_pay line stores reg/ot/bill/pay = 0 even if non-zero sent, PDF Bill Rate reads 'Exact'. Temp TEST_ data, deleted after.
import io
import os
import sys
import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "7e57ead0-0000-4000-8000-00000000a351"
VID = "7e57ead0-0000-4000-8000-0000000v0351"
T = 120


def _db():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


def _login(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=60)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    s = requests.Session()
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    s.cookies.update(r.cookies)
    return s


@pytest.fixture(scope="module")
def env():
    from dotenv import load_dotenv
    load_dotenv("/app/backend/.env")
    from resident_engine.common import encrypt
    db = _db()
    ts = "2026-01-01T00:00:00+00:00"
    db.re_residents.insert_one({"id": RID, "first_name": "TEST_NCN", "last_name": "QA351", "status": "active", "current_phase": "I",
                                "intake_date": "2026-01-01", "intake_status": "not_started", "fin_employed": True, "government_ids": {}, "history": [],
                                "mobile_phone_enc": encrypt("843-555-0189"), "created_at": ts, "updated_at": ts})
    db.fin_vendors.insert_one({"id": VID, "name": "TEST_Vendor QA351", "status": "active", "active": True, "type": "labor", "bill_rate": 20, "pay_rate": 15, "created_at": ts, "updated_at": ts})
    d = {"invs": [], "db": db}
    yield d
    sa = _login("qa.sa@theexchangealliance.org", "246810")
    for iid in d["invs"]:
        sa.patch(f"{BASE_URL}/api/fin/invoices/{iid}/void", json={"void_reason": "TEST_ iter351 cleanup"}, timeout=T)
    for c in db.list_collection_names():
        if c.startswith("fin_") or c.startswith("sms_"):
            db[c].delete_many({"$or": [{"resident_id": RID}, {"recipient_user_id": RID}]})
    db.fin_invoice_lines.delete_many({"invoice_id": {"$in": d["invs"]}})
    db.fin_invoices.delete_many({"id": {"$in": d["invs"]}})
    db.re_residents.delete_one({"id": RID})
    db.fin_vendors.delete_one({"id": VID})


@pytest.fixture(scope="module")
def sa(env):
    return _login("qa.sa@theexchangealliance.org", "246810")


# --- SMS NCN when gateway fails
def test_ncn_true_failed_send_502_nothing_charged(sa, env):
    db = env["db"]
    r = sa.post(f"{BASE_URL}/api/fin/penalties/c2c/{RID}/text", json={"message": "TEST_ curfew iter351", "ncn": True}, timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code == 502
    assert db.fin_penalties.count_documents({"resident_id": RID}) == 0
    assert db.fin_transactions.count_documents({"resident_id": RID}) == 0
    g = sa.get(f"{BASE_URL}/api/fin/loans/{RID}", timeout=T)
    print("loan", g.status_code, g.text[:200])
    if g.status_code == 200:
        assert abs(g.json().get("balance", 0)) < 0.01


def test_ncn_failed_send_detail_reaches_client(sa, env):
    # Cloudflare in front of the preview replaces 5xx bodies with an HTML page, so the JSON detail is lost
    r = sa.post(f"{BASE_URL}/api/fin/penalties/c2c/{RID}/text", json={"message": "TEST_ curfew2 iter351", "ncn": True}, timeout=T)
    print(r.status_code, r.headers.get("content-type"), r.headers.get("server"))
    assert "application/json" in (r.headers.get("content-type") or ""), "502 body replaced by proxy HTML"
    det = r.json().get("detail", "")
    assert "didn't go through" in det and "no NCN was given and nothing was charged" in det and "invalid phone" in det


def test_ncn_false_failed_send_200(sa, env):
    r = sa.post(f"{BASE_URL}/api/fin/penalties/c2c/{RID}/text", json={"message": "TEST_ plain iter351", "ncn": False}, timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "invalid_phone" and d["ncn_penalty_id"] is None
    assert env["db"].fin_penalties.count_documents({"resident_id": RID}) == 0


# --- exact pay line zeroes hours/rates
def test_exact_line_zeroes_hours_rates_and_pdf(sa, env):
    body = {"vendor_id": VID, "period_start": "2026-12-06", "period_end": "2026-12-12", "invoice_date": "2026-12-12",
            "lines": [{"resident_id": RID, "reg_hours": 10, "ot_hours": 2, "pay_rate": 15, "bill_rate": 20, "exact_pay": 400}]}
    r = sa.post(f"{BASE_URL}/api/fin/labor-invoices", json=body, timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code == 201
    inv = r.json()
    env["invs"].append(inv["id"])
    ln = inv["lines"][0]
    for k in ("reg_hours", "ot_hours", "bill_rate", "pay_rate", "agency_overhead"):
        assert ln[k] == 0, (k, ln[k])
    assert ln["line_bill"] == 400 and ln["line_pay"] == 400 and inv["total_amount"] == 400 and inv["agency_margin"] == 0
    dbl = env["db"].fin_invoice_lines.find_one({"invoice_id": inv["id"]}, {"_id": 0})
    assert dbl["reg_hours"] == 0 and dbl["bill_rate"] == 0 and dbl["pay_rate"] == 0 and dbl["exact_pay"] is True
    # vendor (stored) PDF
    from pypdf import PdfReader
    p = sa.get(f"{BASE_URL}/api/fin/invoices/{inv['id']}/document", timeout=T)
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
    txt = "\n".join(pg.extract_text() for pg in PdfReader(io.BytesIO(p.content)).pages)
    i = txt.find("TEST_NCN QA351")
    print("document PDF:", txt[i - 80:i + 120].replace("\n", " | "))
    assert "Exact" in txt and "$20.00" not in txt
    env["exact_iid"] = inv["id"]
    # vendor didn't get bill_rate overwritten to 0
    v = env["db"].fin_vendors.find_one({"id": VID}, {"_id": 0, "bill_rate": 1, "pay_rate": 1})
    assert v["bill_rate"] == 20 and v["pay_rate"] == 15


def test_generic_invoice_pdf_marks_exact(sa, env):
    # GET /api/fin/invoices/{iid}/pdf (invoice_pdf.py) for an exact line
    iid = env.get("exact_iid") or pytest.skip("no exact invoice")
    from pypdf import PdfReader
    p = sa.get(f"{BASE_URL}/api/fin/invoices/{iid}/pdf", timeout=T)
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
    txt = "\n".join(pg.extract_text() for pg in PdfReader(io.BytesIO(p.content)).pages)
    i = txt.find("TEST_NCN QA351")
    print("generic PDF:", txt[i - 60:i + 80].replace("\n", " | "))
    assert "Exact" in txt or "exact" in txt[i:i + 80], "generic invoice PDF shows 0 hrs · $0.00/hr for an exact line"


def test_hours_line_unchanged(sa, env):
    body = {"vendor_id": VID, "period_start": "2026-12-13", "period_end": "2026-12-19", "invoice_date": "2026-12-19",
            "lines": [{"resident_id": RID, "reg_hours": 10, "ot_hours": 2, "pay_rate": 15, "bill_rate": 20, "exact_pay": None}]}
    r = sa.post(f"{BASE_URL}/api/fin/labor-invoices", json=body, timeout=T)
    assert r.status_code == 201, r.text[:300]
    inv = r.json()
    env["invs"].append(inv["id"])
    ln = inv["lines"][0]
    assert ln["reg_hours"] == 10 and ln["bill_rate"] == 20 and ln["line_bill"] == 260 and ln["line_pay"] == 195
