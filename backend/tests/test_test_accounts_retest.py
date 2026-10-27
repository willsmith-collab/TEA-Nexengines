# Retest (iteration 246) of the test-accounts fixes: Recap/statement lines, Problems 'test account' cleared records,
# invoice balance_due with hidden test lines, Room Assignments metric, plus regression counts. Leaves the 4 Z- residents flagged.
import json
import subprocess
from datetime import datetime, timezone

import pytest
import requests
from pymongo import MongoClient

BASE = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
ZIDS = ["a142a15d-3913-4c9c-820c-ed389613c8d9", "deca1816-c1e9-46b7-8105-fec506831842",
        "988b98c4-307f-495f-bda3-7bdfd2fc0680", "74490b99-3db6-46ea-b815-2989fe133349"]
PRE_FLAG_ORG = {"checking": 858.55, "loan": 0.0, "escrow": -23518.06, "program_fee": 0.0, "payout": 0.0, "payroll": 2138.85}
REAL = "0c547673-d675-4bad-baef-79e7475ab106"
VENDOR = "ef7a3519-0916-496c-a8f2-35897b324b44"
IID = "TEST_inv_testlines_0246"


def _env():
    out = {}
    for ln in open("/app/backend/.env"):
        if "=" in ln:
            k, v = ln.strip().split("=", 1)
            out[k] = v.strip('"')
    return out


E = _env()
mdb = MongoClient(E["MONGO_URL"])[E["DB_NAME"]]


def _login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=60)
    assert r.status_code == 200, r.text
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return _login("qa.partner@theexchangealliance.org", "123456")


def test_still_flagged():
    assert mdb.re_residents.count_documents({"id": {"$in": ZIDS}, "is_test": True}) == 4


# --- Recap / statement lines
def test_recap_org_equals_pre_flag(sa):
    r = sa.get(f"{BASE}/api/fin/recap", timeout=120)
    assert r.status_code == 200
    bal = {b["bucket"]: b for b in r.json()["balances"]}
    for k, v in PRE_FLAG_ORG.items():
        assert bal[k]["org"] == pytest.approx(v, abs=0.01), (k, bal[k])
    assert not [x for x in r.json()["recent"] if (x.get("resident_name") or "").upper().startswith("Z-")]
    assert not [x for x in r.json()["recent"] if x.get("resident_id") in ZIDS]


def test_statement_rows_skip_test_lines():
    out = json.loads(subprocess.check_output(["python", "/app/backend/tests/stmt_test_lines_delta.py"], timeout=120))
    assert out["z_lines"] > 0  # there are Z- lines on locked statements
    assert out["real_rows_with_z_name"] == 0  # none of them reach statement_rows
    assert sorted(out["names"]) == ["Z-Andrew McDonald", "Z-Heather Alexander", "Z-Tim Boatright", "Z-WILL SMITH"]


@pytest.mark.parametrize("scope", [None, "month", "week"])
def test_recap_scopes_no_z(sa, scope):
    r = sa.get(f"{BASE}/api/fin/recap", params={"scope": scope} if scope else {}, timeout=120)
    assert r.status_code == 200, r.text
    t = json.dumps(r.json())
    assert "Z-" not in t.upper().replace("Z-A", "ZA") or not any(z in t for z in ZIDS)
    assert not any(z in t for z in ZIDS)


def test_statement_review_skips_test_lines(sa):
    st = mdb.fin_statements.find_one({"status": "ready", "archived": {"$ne": True}, "lines.resident": {"$regex": "^Z-", "$options": "i"}}, {"_id": 0, "id": 1})
    if not st:
        pytest.skip("no statement with Z- lines")
    r = sa.get(f"{BASE}/api/fin/statements/{st['id']}", timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    t = json.dumps(d.get("items", []))
    assert not any(z in t for z in ZIDS)
    assert "Z-WILL" not in t.upper() and "Z-TIM" not in t.upper()


# --- Problems cleared 'test account'
def test_problems_test_account_cleared_stable(sa):
    before = {x["key"]: len(x.get("history") or []) for x in mdb.problems_obsolete.find({"reason": "test account"}, {"_id": 0})} \
        if "problems_obsolete" in mdb.list_collection_names() else None
    coll = None
    for c in mdb.list_collection_names():
        if mdb[c].count_documents({"reason": "test account"}) and mdb[c].find_one({"reason": "test account", "key": {"$exists": True}}):
            coll = c
            break
    assert coll, "no 'test account' obsolete records"
    before = {x["key"]: (x["status"], len(x.get("history") or [])) for x in mdb[coll].find({"reason": "test account"}, {"_id": 0})}
    assert before and all(s == "cleared" for s, _ in before.values()), before
    for _ in range(3):
        r = sa.get(f"{BASE}/api/problems", timeout=120)
        assert r.status_code == 200
    after = {x["key"]: (x["status"], len(x.get("history") or [])) for x in mdb[coll].find({"reason": "test account"}, {"_id": 0})}
    assert after == before
    cl = r.json()["cleared"]
    ta = [x for x in cl if x.get("reason") == "test account"]
    assert len(ta) == len(before) == 6, (len(ta), len(before))
    assert not [p for p in r.json()["problems"] if any(z in json.dumps(p) for z in ZIDS)]


# --- Invoice balance_due with hidden test lines
@pytest.fixture
def test_invoice():
    mdb.fin_invoice_lines.delete_many({"invoice_id": IID})
    mdb.fin_invoices.delete_many({"id": IID})
    ts = datetime.now(timezone.utc).isoformat()
    mdb.fin_invoices.insert_one({"id": IID, "vendor_id": VENDOR, "resident_ids": [ZIDS[0], REAL], "invoice_number": "TEST_INV_246", "invoice_date": "2026-10-20",
                                 "period_start": "2026-10-13", "period_end": "2026-10-19", "pay_date": "2026-10-23", "self_reported": False, "status": "draft",
                                 "total_amount": 150.0, "paid_amount": 30.0, "balance_due": 120.0, "created_at": ts, "updated_at": ts})
    for i, (rid, amt) in enumerate([(ZIDS[0], 50.0), (REAL, 100.0)]):
        mdb.fin_invoice_lines.insert_one({"id": f"TEST_line246_{i}", "invoice_id": IID, "resident_id": rid, "description": f"TEST line {i}", "quantity": 1,
                                          "unit_amount": amt, "line_total": amt, "bucket": "payroll", "created_at": ts})
    yield IID
    mdb.fin_invoice_lines.delete_many({"invoice_id": IID})
    mdb.fin_invoices.delete_many({"id": IID})


def test_invoice_balance_real_only(sa, test_invoice):
    r = sa.get(f"{BASE}/api/fin/invoices/{test_invoice}", timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["test_lines_hidden"] == 1
    assert d["total_amount"] == 100.0
    assert d["balance_due"] == 70.0
    assert d["paid_amount"] == 30.0
    assert mdb.fin_invoices.find_one({"id": IID})["total_amount"] == 150.0  # raw untouched


# --- Capability metric + regression counts
def test_room_assignments_metric(sa):
    r = sa.get(f"{BASE}/api/nex-os/capability-metrics", timeout=120)
    assert r.status_code == 200
    assert r.json()["metrics"]["cap_re_room_assignments"]["metric"] == "45 HOUSED"


def test_case_notes_phase_history_filtered(sa):
    z = mdb.re_case_notes.count_documents({"resident_id": {"$in": ZIDS}}) + mdb.re_phase_history.count_documents({"resident_id": {"$in": ZIDS}})
    import sys
    sys.path.insert(0, "/app/backend")
    import test_accounts as ta
    assert "re_case_notes" in ta.RESIDENT_KEY and "re_phase_history" in ta.RESIDENT_KEY
    print("raw Z rows in case_notes+phase_history:", z)


def test_counts_before_after(sa):
    d = sa.get(f"{BASE}/api/re/test-accounts/counts", timeout=120).json()
    w, r = d["with_tests"], d["real_only"]
    exp = {"Residents active": (45, 41), "Ledger rows": (5908, 5764), "Documents pending signature": (1211, 1138), "Partner assignments": (11, 9),
           "Problems · agreement_unsigned": (44, 40), "Problems · no_pin": (37, 36), "Problems · conduct_low": (16, 15)}
    for k, (a, b) in exp.items():
        assert (w[k], r[k]) == (a, b), k
    assert mdb.fin_transactions.count_documents({}) >= 5908


@pytest.mark.parametrize("zid", ZIDS)
def test_z_file_opens_for_sa(sa, zid):
    r = sa.get(f"{BASE}/api/re/residents/{zid}", timeout=60)
    assert r.status_code == 200 and r.json()["id"] == zid and r.json().get("is_test") is True
    assert sa.get(f"{BASE}/api/fin/residents/{zid}/balances", timeout=60).status_code == 200


@pytest.mark.parametrize("zid", ZIDS)
def test_partner_gate_404(partner, zid):
    assert partner.get(f"{BASE}/api/re/residents/{zid}", timeout=60).status_code == 404


def test_life_pass_real_resident(sa):
    r = sa.post(f"{BASE}/api/re/residents/test-video-qa-0001/portal-token", timeout=60)
    assert r.status_code == 201, r.text
    tok = r.json()["token"]
    me = requests.get(f"{BASE}/api/lp/portal/resident/me", params={"token": tok}, timeout=60)
    assert me.status_code == 200, me.text
    assert me.json()["id"] == "test-video-qa-0001"


def test_paycheck_review_and_picker(sa):
    for p in ("/api/fin/pay-source", "/api/fin/paychecks-owed"):
        assert sa.get(f"{BASE}{p}", timeout=120).status_code == 200, p
    r = sa.get(f"{BASE}/api/fin/paychecks", params={"status": "flagged"}, timeout=60)
    assert r.status_code == 200 and not any(x.get("resident_id") in ZIDS for x in r.json()["paychecks"])
    pk = sa.get(f"{BASE}/api/sch/residents-picker", timeout=60)
    assert pk.status_code == 200 and len(pk.json()["residents"]) == 41


def test_mark_obsolete_and_restore(sa):
    probs = sa.get(f"{BASE}/api/problems", timeout=120).json()["problems"]
    p = next(x for x in probs if x["code"] == "agreement_unsigned")
    r = sa.post(f"{BASE}/api/problems/obsolete", json={"problem_id": p["id"], "reason": "TEST_ retest 246"}, timeout=60)
    assert r.status_code == 200, r.text
    key = r.json()["key"]
    after = sa.get(f"{BASE}/api/problems", timeout=120).json()
    assert p["id"] not in {x["id"] for x in after["problems"]}
    assert key in {x["key"] for x in after["cleared"]}
    rs = sa.post(f"{BASE}/api/problems/obsolete/restore", json={"key": key}, timeout=60)
    assert rs.status_code == 200 and rs.json()["still_open"] is True
    assert p["id"] in {x["id"] for x in sa.get(f"{BASE}/api/problems", timeout=120).json()["problems"]}
