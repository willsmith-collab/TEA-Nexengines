# Funding status (received | pending_employer | not_applicable) for Rent / CM ledger rows: backfill, hooks, override, guards, board
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]

R1, R2, R3 = "TEST_FUND_R1", "TEST_FUND_R2", "TEST_FUND_R3"
INV1, INV2 = "TEST_FUND_INV1", "TEST_FUND_INV2"
S = {}  # shared state across ordered tests


def login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=60)
    assert r.status_code == 200, r.text
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def sa():
    return login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return login("qa.partner@theexchangealliance.org", "123456")


def ledger():
    agg = {a["_id"]: (a["n"], round(a["s"], 2)) for a in db.fin_transactions.aggregate([{"$group": {"_id": "$direction", "s": {"$sum": "$amount"}, "n": {"$sum": 1}}}])}
    return db.fin_transactions.count_documents({}), agg


def board(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"}, timeout=120)
    assert r.status_code == 200, r.text
    return r.json()


def board_key(d):
    p = d["period"]
    return (round(p["rent_collected"] + p["rent_pending"], 2), round(p["cm_collected"] + p["cm_pending"], 2), d["counts"]["rent_unpaid"], d["counts"]["cm_unpaid"],
            p["rent_late"], p["cm_late"], d["line_of_credit"])


def cleanup():
    pcs = [p["id"] for p in db.fin_paychecks.find({"resident_id": {"$in": [R1, R2, R3]}}, {"id": 1})]
    db.fin_vendor_checks.delete_many({"paycheck_ids": {"$in": pcs}}) if pcs else None
    db.fin_paychecks.delete_many({"resident_id": {"$in": [R1, R2, R3]}})
    db.fin_transactions.delete_many({"resident_id": {"$in": [R1, R2, R3]}})
    db.fin_funding_events.delete_many({"resident_id": {"$in": [R1, R2, R3]}})
    db.fin_invoices.delete_many({"id": {"$in": [INV1, INV2]}})
    db.fin_invoice_lines.delete_many({"invoice_id": {"$in": [INV1, INV2]}})
    db.re_residents.delete_many({"id": {"$in": [R1, R2, R3]}})
    db.fin_pay_source_pins.delete_many({"resident_id": {"$in": [R1, R2, R3]}})
    db.fin_audit_log.delete_many({"resident_id": {"$in": [R1, R2, R3]}})
    db.fin_dues_week_fixes.delete_many({"resident_id": {"$in": [R1, R2, R3]}})


def mk_invoice(iid, num, ps, pe, rid, total=300.0):
    db.fin_invoices.insert_one({"id": iid, "flow": "receivable", "status": "approved", "voided": False, "resident_ids": [rid], "invoice_number": num, "invoice_date": pe,
                                "period_start": ps, "period_end": pe, "pay_date": None, "total_amount": total, "paid_amount": 0.0, "payments": [], "created_at": "2026-10-20T00:00:00+00:00",
                                "updated_at": "2026-10-20T00:00:00+00:00", "vendor_id": None, "cycle": "Oct 2026"})
    db.fin_invoice_lines.insert_one({"id": f"{iid}_L1", "invoice_id": iid, "resident_id": rid, "resident_name": "TEST_Fund Flow", "description": "TEST hours", "quantity": 1,
                                     "unit_amount": total, "line_total": total, "line_pay": total, "bucket": "payroll", "created_at": "2026-10-20T00:00:00+00:00"})


def paycheck(sa, rid, ps, pe, gross=400.0, checking=100.0):
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": rid, "pay_period_start": ps, "pay_period_end": pe, "employer": "TEST Fund Employer", "gross_amount": gross,
                                                      "split": {"rent": 175, "case_management": 125, "checking": checking}}, timeout=60)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/verify", timeout=60)
    assert v.status_code == 200, v.text
    return pid


def latest_for(pid):
    rows = {t["id"]: t for t in db.fin_transactions.find({"reference_id": pid, "bucket": {"$in": ["escrow", "program_fee"]}}, {"_id": 0})}
    out = {}
    for tid, t in rows.items():
        e = next(iter(db.fin_funding_events.find({"txn_id": tid}, {"_id": 0}).sort("changed_at", -1).limit(1)), None)
        out[t["bucket"]] = e
    return out


@pytest.fixture(scope="module", autouse=True)
def _setup_teardown():
    cleanup()
    S["ledger0"] = ledger()
    yield
    cleanup()


class TestFunding:
    def test_01_baseline_board(self, sa):
        d = board(sa)
        S["board0"] = board_key(d)
        p = d["period"]
        print("board0", S["board0"])
        assert abs(S["board0"][0] - 9558.75) < 0.01 and abs(S["board0"][1] - 7574.0) < 0.01
        assert abs(d["line_of_credit"] - 41990.66) < 0.01
        for k in ("safe_to_write_check", "paid_ahead_of_funds", "floating_rent", "cm_available_for_operations", "rent_received", "rent_pending"):
            assert k in p
        assert p["safe_to_write_check"] >= 0
        for k in ("rent_pending", "cm_pending", "safe_to_write_check", "paid_ahead_of_funds"):
            assert k in d["to_date"]

    def test_02_partner_forbidden(self, partner):
        for m, u in (("get", "/api/fin/funding/backfill"), ("post", "/api/fin/funding/backfill"), ("get", f"/api/fin/funding/rows/{R1}"), ("get", "/api/fin/flow/dues?month=2026-10")):
            r = getattr(partner, m)(f"{BASE_URL}{u}", timeout=60)
            assert r.status_code == 403, f"{m} {u} -> {r.status_code}"
        r = partner.post(f"{BASE_URL}/api/fin/funding/override", json={"txn_id": "x", "status": "received", "note": "partner tries"}, timeout=60)
        assert r.status_code == 403

    def test_03_backfill_dry_run_and_idempotent(self, sa):
        ev0 = db.fin_funding_events.count_documents({})
        d = sa.get(f"{BASE_URL}/api/fin/funding/backfill", timeout=120).json()
        assert d["dry_run"] is True and d["done"] is True and d["would_change"] == 0
        assert set(d["totals"]) == {"received", "pending_employer", "not_applicable"}
        assert isinstance(d["needs_review"], list) and d["needs_review_count"] >= len(d["needs_review"])
        r = sa.post(f"{BASE_URL}/api/fin/funding/backfill", timeout=120)
        assert r.status_code == 200 and r.json()["changed"] == 0
        assert db.fin_funding_events.count_documents({}) == ev0

    def test_04_paycheck_on_unpaid_invoice_is_pending(self, sa):
        db.re_residents.insert_one({"id": R1, "first_name": "TEST_Fund", "last_name": "Flow", "status": "active", "intake_date": "2026-09-01", "is_test": False, "created_at": "2026-09-01T00:00:00+00:00"})
        db.re_residents.insert_one({"id": R2, "first_name": "TEST_Fund", "last_name": "Selflog", "status": "active", "intake_date": "2026-09-01", "is_test": False, "created_at": "2026-09-01T00:00:00+00:00"})
        mk_invoice(INV1, "TESTFUND1", "2026-10-12", "2026-10-16", R1)
        S["pc1"] = paycheck(sa, R1, "2026-10-12", "2026-10-16")
        lt = latest_for(S["pc1"])
        assert set(lt) == {"escrow", "program_fee"}
        for b, e in lt.items():
            assert e and e["status"] == "pending_employer" and e["invoice_id"] == INV1, (b, e)
        rows = sa.get(f"{BASE_URL}/api/fin/funding/rows/{R1}", timeout=60).json()["rows"]
        assert len(rows) == 2 and all(r["status"] == "pending_employer" for r in rows)

    def test_05_week_fix_guard_cash_in_hand(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{R1}/fix", json={"action": "bucket", "week": "2026-10-23", "from_bucket": "checking", "to_bucket": "escrow", "amount": 50, "note": "TEST move cash"}, timeout=60)
        print(r.status_code, r.text[:300])
        assert r.status_code == 422 and "Cash in Hand" in r.text
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{R1}/fix/moves", json={"week": "2026-10-23", "moves": [{"from_bucket": "checking", "to_bucket": "program_fee", "amount": 20, "note": "TEST move cash"}]}, timeout=60)
        print(r.status_code, r.text[:300])
        assert r.status_code == 422 and "Cash in Hand" in r.text

    def test_06_receive_flips_to_received_and_idempotent(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/invoices/{INV1}/receive", json={"received_on": "2026-10-23", "method": "check", "reference": "TEST1", "note": "TEST paid"}, timeout=60)
        assert r.status_code == 200, r.text
        lt = latest_for(S["pc1"])
        assert all(e["status"] == "received" and e["invoice_id"] == INV1 for e in lt.values()), lt
        assert db.fin_audit_log.find_one({"action": "funding_status", "resident_id": R1, "reason": "employer paid invoice"})
        n = db.fin_funding_events.count_documents({"resident_id": R1})
        r = sa.post(f"{BASE_URL}/api/fin/pay-source/pins/{R1}", json={"mode": "invoiced"}, timeout=60)  # re-evaluate
        assert r.status_code == 200, r.text
        assert db.fin_funding_events.count_documents({"resident_id": R1}) == n, "re-evaluate must append nothing"

    def test_07_pin_change_does_not_downgrade_received(self, sa):
        db.fin_invoices.update_one({"id": INV1}, {"$set": {"status": "approved"}})  # plan would say pending; protect_received keeps received
        try:
            r = sa.post(f"{BASE_URL}/api/fin/pay-source/pins/{R1}", json={"mode": "auto"}, timeout=60)
            assert r.status_code == 200, r.text
            assert all(e["status"] == "received" for e in latest_for(S["pc1"]).values())
        finally:
            db.fin_invoices.update_one({"id": INV1}, {"$set": {"status": "paid"}})

    def test_08_reverse_back_to_pending_then_receive_void(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/invoices/{INV1}/payments/0/reverse", json={"reason": "TEST duplicate receipt"}, timeout=60)
        assert r.status_code == 200, r.text
        assert all(e["status"] == "pending_employer" for e in latest_for(S["pc1"]).values())
        r = sa.post(f"{BASE_URL}/api/fin/invoices/{INV1}/receive", json={"received_on": "2026-10-24", "method": "ach", "reference": "", "note": ""}, timeout=60)
        assert r.status_code == 200, r.text
        assert all(e["status"] == "received" for e in latest_for(S["pc1"]).values())
        r = sa.patch(f"{BASE_URL}/api/fin/invoices/{INV1}/void", json={"void_reason": "TEST void invoice"}, timeout=60)
        assert r.status_code == 200, r.text
        lt = latest_for(S["pc1"])
        print({b: (e["status"], e["reason"]) for b, e in lt.items()})
        assert all(e["status"] == "pending_employer" for e in lt.values())

    def test_09_partial_pay_covers_cm_first(self, sa):
        # leak check: pc1 (its invoice voided) falls back onto any unpaid invoice ending >= pe-14
        db.re_residents.insert_one({"id": R3, "first_name": "TEST_Fund", "last_name": "Partial", "status": "active", "intake_date": "2026-09-01", "is_test": False, "created_at": "2026-09-01T00:00:00+00:00"})
        mk_invoice(INV2, "TESTFUND2", "2026-09-28", "2026-10-02", R3)
        S["pc2"] = paycheck(sa, R3, "2026-09-28", "2026-10-02")
        lt = latest_for(S["pc2"])
        assert all(e["status"] == "pending_employer" and e["invoice_id"] == INV2 for e in lt.values()), lt
        r = sa.patch(f"{BASE_URL}/api/fin/invoices/{INV2}/pay", json={"paid_amount": 125}, timeout=60)
        assert r.status_code == 200, r.text
        lt = latest_for(S["pc2"])
        print({b: (e["status"], e["reason"]) for b, e in lt.items()})
        assert lt["program_fee"]["status"] == "received" and lt["escrow"]["status"] == "pending_employer"

    def test_10_board_and_check_show_pending(self, sa):
        d = board(sa)
        row = next((x for x in d["residents"] if x.get("id") == R3), None)
        print("R3 row", {k: row.get(k) for k in ("rent_paid", "rent_pending", "cm_paid", "cm_pending")}, row.get("period"))
        print("resident row keys", row and list(row.keys())[:40])
        assert row is not None
        dc = sa.get(f"{BASE_URL}/api/fin/flow/dues-check", params={"month": "2026-10"}, timeout=120).json()
        for k in ("app_rent_received", "app_rent_pending", "app_cm_received", "app_cm_pending"):
            assert k in dc["totals"]
        mine = [a for a in dc["awaiting"] if a["resident_id"] == R3]
        print("awaiting mine", mine)
        dp = sa.get(f"{BASE_URL}/api/desk/pulse/money", timeout=120).json()["tiles"]["dues_week"]
        for k in ("rent_received", "cm_received", "rent_pending", "cm_pending"):
            assert k in dp

    def test_11_override(self, sa):
        tid = db.fin_transactions.find_one({"reference_id": S["pc2"], "bucket": "escrow"})["id"]
        r = sa.post(f"{BASE_URL}/api/fin/funding/override", json={"txn_id": tid, "status": "received", "note": "ab cd"}, timeout=60)
        assert r.status_code == 422
        r = sa.post(f"{BASE_URL}/api/fin/funding/override", json={"txn_id": tid, "status": "bogus", "note": "valid note"}, timeout=60)
        assert r.status_code == 422
        r = sa.post(f"{BASE_URL}/api/fin/funding/override", json={"txn_id": "nope", "status": "received", "note": "valid note"}, timeout=60)
        assert r.status_code == 404
        r = sa.post(f"{BASE_URL}/api/fin/funding/override", json={"txn_id": tid, "status": "received", "note": "TEST employer confirmed"}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["override"] is True and r.json()["from"] == "pending_employer" and "_id" not in r.json()
        assert latest_for(S["pc2"])["escrow"]["status"] == "received"
        assert db.fin_audit_log.find_one({"action": "funding_override", "txn_id": tid, "to": "received"})
        db.fin_audit_log.delete_many({"action": "funding_override", "txn_id": tid})

    def test_12_selflog_no_invoice_received(self, sa):
        # A self-log whose employer check hasn't reached TEA yet (vendor_status 'waiting') stays floating until the vendor check is recorded
        S["pc3"] = paycheck(sa, R2, "2026-10-12", "2026-10-16", gross=300.0, checking=0.0)
        lt = latest_for(S["pc3"])
        print("selflog", {b: (e["status"], e["reason"]) for b, e in lt.items()})
        assert all(e["status"] == "pending_employer" and "vendor check" in e["reason"] for e in lt.values()), {b: e["reason"] for b, e in lt.items()}

    def test_13_vendor_check_flips_selflog(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/vendor-checks", json={"amount": 300, "check_date": "2026-10-26", "employer": "TEST Fund Employer", "paycheck_ids": [S["pc3"]],
                                                              "with_difference": True, "note": "TEST vendor check"}, timeout=60)
        assert r.status_code == 200, r.text
        r2 = next((x for x in board(sa)["residents"] if x.get("id") == R2), None)
        print("R2 board after vendor check", (r2 or {}).get("period"))
        lt = latest_for(S["pc3"])
        print("after vendor check", {b: (e["status"], e["reason"]) for b, e in lt.items()})
        assert all(e["status"] == "received" for e in lt.values())

    def test_14_cleanup_restores_ledger_and_board(self, sa):
        cleanup()
        assert ledger() == S["ledger0"]
        assert board_key(board(sa)) == S["board0"]
