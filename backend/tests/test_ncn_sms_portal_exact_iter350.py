# Iter 350: NCN board portal_seen (sys_presence), SMS text with ncn:true -> $10 restitution straight to LOC, ncn 403 for plain staff,
# labor invoice exact_pay -> bill == pay (agency 0), hours lines still require bill_rate. All data is a temp TEST_ resident/vendor/staff, deleted after.
import os
import sys
import time
import bcrypt
import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "7e57ead0-0000-4000-8000-00000000a350"
VID = "7e57ead0-0000-4000-8000-0000000v0350"
SID = "test-ncn-staff-0350"
SEMAIL = "test.ncnstaff350@theexchangealliance.org"
T = 120


def _db():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


def _login(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=60)
    if r.status_code != 200:
        pytest.skip(f"login failed {ident} {r.status_code} {r.text[:120]}")
    ss = requests.Session()
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        ss.headers["Authorization"] = f"Bearer {tok}"
    ss.cookies.update(r.cookies)
    return ss


@pytest.fixture(scope="module")
def env():
    from dotenv import load_dotenv
    load_dotenv("/app/backend/.env")
    from resident_engine.common import encrypt
    db = _db()
    ts = "2026-01-01T00:00:00+00:00"
    db.re_residents.insert_one({"id": RID, "first_name": "TEST_NCN", "last_name": "QA350", "status": "active", "current_phase": "I",
                                "intake_date": "2026-01-01", "intake_status": "not_started", "fin_employed": True, "government_ids": {}, "history": [],
                                "mobile_phone_enc": encrypt("843-555-0188"), "created_at": ts, "updated_at": ts})
    db.fin_vendors.insert_one({"id": VID, "name": "TEST_Vendor QA350", "status": "active", "bill_rate": 20, "pay_rate": 15, "created_at": ts, "updated_at": ts})
    db.users.insert_one({"id": SID, "email": SEMAIL, "name": "TEST_NCN Staff", "role": "staff", "status": "active", "staff_permissions": [],
                         "pin_hash": bcrypt.hashpw(b"975310", bcrypt.gensalt()).decode(), "created_at": ts})
    d = {"invs": [], "db": db}
    yield d
    sa = _login("qa.sa@theexchangealliance.org", "246810")
    for iid in d["invs"]:
        r = sa.patch(f"{BASE_URL}/api/fin/invoices/{iid}/void", json={"void_reason": "TEST_ iter350 cleanup"}, timeout=T)
        print("void inv", iid, r.status_code)
    for c in db.list_collection_names():  # every derived row for this temp resident only
        if c.startswith("fin_") or c.startswith("sms_"):
            db[c].delete_many({"$or": [{"resident_id": RID}, {"recipient_user_id": RID}]})
    db.fin_invoices.delete_many({"id": {"$in": d["invs"]}})
    db.fin_invoice_lines.delete_many({"invoice_id": {"$in": d["invs"]}})
    db.sys_presence.delete_many({"key": f"resident:{RID}"})
    db.sms_message_logs.delete_many({"recipient_user_id": RID})
    db.re_residents.delete_one({"id": RID})
    db.fin_vendors.delete_one({"id": VID})
    db.users.delete_one({"id": SID})


@pytest.fixture(scope="module")
def sa(env):
    return _login("qa.sa@theexchangealliance.org", "246810")


# --- portal_seen on c2c areas
def test_portal_seen_null_when_never(sa, env):
    r = sa.get(f"{BASE_URL}/api/fin/penalties/c2c", params={"rids": RID}, timeout=T)
    assert r.status_code == 200, r.text[:200]
    assert r.json()["areas"][RID]["portal_seen"] is None


@pytest.mark.parametrize("hours", [5, 30])
def test_portal_seen_iso(sa, env, hours):
    env["db"].sys_presence.update_one({"key": f"resident:{RID}"}, {"$set": {"last_seen": time.time() - hours * 3600, "page": "/portal/resident"}}, upsert=True)
    r = sa.get(f"{BASE_URL}/api/fin/penalties/c2c", params={"rids": RID}, timeout=T)
    seen = r.json()["areas"][RID]["portal_seen"]
    from datetime import datetime, timezone
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(seen)).total_seconds() / 3600
    print(hours, seen, age)
    assert abs(age - hours) < 0.2


# --- SMS + NCN
def test_ncn_forbidden_for_plain_staff(env):
    st = _login(SEMAIL, "975310")
    r = st.post(f"{BASE_URL}/api/fin/penalties/c2c/{RID}/text", json={"message": "TEST_ hi", "ncn": True}, timeout=T)
    print(r.status_code, r.text[:200])
    assert r.status_code == 403
    assert env["db"].fin_penalties.count_documents({"resident_id": RID}) == 0


def test_text_without_ncn_no_penalty(sa, env):
    r = sa.post(f"{BASE_URL}/api/fin/penalties/c2c/{RID}/text", json={"message": "TEST_ plain text iter350", "ncn": False}, timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code == 200, r.text[:300]
    assert r.json()["ncn_penalty_id"] is None
    assert env["db"].fin_penalties.count_documents({"resident_id": RID}) == 0


def test_text_with_ncn_to_loc(sa, env):
    r = sa.post(f"{BASE_URL}/api/fin/penalties/c2c/{RID}/text", json={"message": "TEST_ missed curfew iter350", "ncn": True}, timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code == 200, r.text[:300]
    pid = r.json()["ncn_penalty_id"]
    assert isinstance(pid, str) and pid
    db = env["db"]
    pen = db.fin_penalties.find_one({"id": pid}, {"_id": 0})
    print({k: pen.get(k) for k in ("amount", "penalty_type", "status", "reason", "reference_type")})
    assert pen["amount"] == 10.0 and pen["penalty_type"] == "restitution" and pen["status"] == "paid"
    loan = list(db.fin_transactions.find({"resident_id": RID, "bucket": "loan", "direction": "debit"}, {"_id": 0}))
    assert len(loan) == 1 and loan[0]["amount"] == 10.0
    lg = db.sms_message_logs.find_one({"recipient_user_id": RID, "trigger": "ncn_board_text"}, {"_id": 0}, sort=[("created_at", -1)])
    print("sms log", {k: str(lg.get(k))[:200] for k in ("status", "message_preview", "message_body", "error")} if lg else None)
    g = sa.get(f"{BASE_URL}/api/fin/loans/{RID}", timeout=T)
    print("loan view", g.status_code, g.text[:200])
    assert g.status_code == 200 and abs(g.json()["balance"] - 10.0) < 0.01


# --- labor invoice exact amount
def _inv(lines, wk=("2026-12-06", "2026-12-12")):
    return {"vendor_id": VID, "period_start": wk[0], "period_end": wk[1], "invoice_date": wk[1], "lines": lines}


def test_exact_amount_all_to_resident(sa, env):
    r = sa.post(f"{BASE_URL}/api/fin/labor-invoices", json=_inv([{"resident_id": RID, "reg_hours": 0, "ot_hours": 0, "pay_rate": 0, "bill_rate": 0, "exact_pay": 400}]), timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code == 201, r.text[:300]
    inv = r.json()
    env["invs"].append(inv["id"])
    ln = inv["lines"][0]
    assert ln["line_bill"] == 400 and ln["line_pay"] == 400 and ln["agency_overhead"] == 0
    assert inv["total_amount"] == 400 and inv["agency_margin"] == 0
    assert ln["description"] == "TEST_NCN QA350 · exact amount"
    g = sa.get(f"{BASE_URL}/api/fin/invoices/{inv['id']}", timeout=T)
    assert g.status_code == 200
    gi = g.json()
    print("GET inv", {k: gi.get(k) for k in ("total_amount", "balance_due", "vendor_name", "status")})
    assert gi["total_amount"] == 400 and gi["lines"][0]["line_pay"] == 400
    env["exact_inv"] = gi


def test_hours_line_needs_bill_rate(sa, env):
    r = sa.post(f"{BASE_URL}/api/fin/labor-invoices", json=_inv([{"resident_id": RID, "reg_hours": 10, "pay_rate": 15, "bill_rate": 0}], ("2026-12-13", "2026-12-19")), timeout=T)
    print(r.status_code, r.text[:200])
    assert r.status_code == 422


def test_hours_line_margin(sa, env):
    r = sa.post(f"{BASE_URL}/api/fin/labor-invoices", json=_inv([{"resident_id": RID, "reg_hours": 10, "ot_hours": 2, "pay_rate": 15, "bill_rate": 20}], ("2026-12-13", "2026-12-19")), timeout=T)
    print(r.status_code, r.text[:200])
    assert r.status_code == 201, r.text[:300]
    inv = r.json()
    env["invs"].append(inv["id"])
    ln = inv["lines"][0]
    assert ln["line_bill"] == 260 and ln["line_pay"] == 195 and ln["agency_overhead"] == 65 and inv["agency_margin"] == 65


def test_paycheck_autolog_for_exact(sa, env):
    gi = env.get("exact_inv") or pytest.skip("no exact invoice")
    ln = env["db"].fin_invoice_lines.find_one({"invoice_id": gi["id"]}, {"_id": 0, "paycheck_id": 1})
    print("line pc", ln)
    assert ln and ln.get("paycheck_id")
    pc = sa.get(f"{BASE_URL}/api/fin/paychecks/{ln['paycheck_id']}", timeout=T).json()
    print({k: pc.get(k) for k in ("gross_amount", "status", "invoice_id")})
    assert abs(pc["gross_amount"] - 400) < 0.01
