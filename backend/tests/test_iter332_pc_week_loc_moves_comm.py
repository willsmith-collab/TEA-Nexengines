# Iteration 332: pc_week rule (week worked), Jeffrey Childers LOC/board, outside_employment, loan_repay deposit_to, comm card unread sort
import asyncio
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
JEFF = "fc1cb169-600e-4e6c-81be-ff4899cac3d8"
CLAUDIA = "d41b6e77-9e2a-4693-a9ae-ee4914165b22"
PETTY, OPER = "acct-petty-cash-clearing", "acct-tea-first-reliance-1403"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    j = r.json()
    s.headers["Authorization"] = f"Bearer {j['token']}"
    s.user = j["user"]
    return s


# ---------- Jeffrey: balances / LOC (read-only) ----------
class TestJeffreyBalances:
    def test_loc_is_300(self, sa):
        r = sa.get(f"{API}/fin/residents/{JEFF}/balances", timeout=60)
        assert r.status_code == 200
        j = r.json()
        assert j["balances"]["loan"] == -300.0
        assert j["line_of_credit_total"] == 300.0
        d = j["box_detail"]
        assert d["uncovered"] == 300.0

    def test_stay_weeks_excludes_current_week(self, sa):
        from finance_engine.dues import friday, weeks
        j = sa.get(f"{API}/fin/residents/{JEFF}/balances", timeout=60).json()
        mv = date.fromisoformat("2026-07-20")
        today = datetime.now(timezone(timedelta(hours=-5))).date()
        full = weeks(mv, friday(today))
        assert full[-1] >= today
        assert j["box_detail"]["stay_weeks"] == len(full) - 1


# ---------- Jeffrey: weekly board (read-only) ----------
class TestJeffreyBoard:
    @pytest.fixture(scope="class")
    def board(self, sa):
        r = sa.get(f"{API}/fin/flow/dues/{JEFF}", timeout=90)
        assert r.status_code == 200
        return {w["week_ending"]: w for w in r.json()["weeks_detail"]}

    def test_week_1106_owed_zero(self, board):
        w = board["2026-11-06"]
        assert w["week_rent_owed"] == 0 and w["week_cm_owed"] == 0
        assert w["rent_paid"] == 175.0 and w["cm_paid"] == 125.0

    def test_week_1113_in_progress_owed_zero(self, board):
        w = board["2026-11-13"]
        assert w["week_rent_owed"] == 0 and w["week_cm_owed"] == 0

    def test_only_gap_week_0807(self, board):
        w = board["2026-08-07"]
        assert w["week_rent_owed"] + w["week_cm_owed"] == 300.0

    def test_paycheck_d3c_maps_to_1106(self):
        from finance_engine.pc_place import pc_week
        p = mdb.fin_paychecks.find_one({"id": "d3c26371-952a-458b-987b-d37019ffffff"}, {"_id": 0})
        assert p and pc_week(p) == date(2026, 11, 6)


# ---------- pc_week unit rules ----------
class TestPcWeek:
    def test_no_for_week_no_vendor_uses_period_end_friday(self):
        from finance_engine.pc_place import pc_week
        p = {"pay_period_end": "2026-11-04", "self_reported_at": "2026-11-12T01:00:00+00:00", "created_at": "2026-11-12T01:00:00+00:00", "vendor_status": "waiting"}
        assert pc_week(p) == date(2026, 11, 6)

    def test_for_week_wins(self):
        from finance_engine.pc_place import pc_week
        p = {"pay_period_end": "2026-11-06", "for_week": "2026-11-13", "invoice_week": "2026-10-30", "created_at": "2026-11-08T01:00:00+00:00"}
        assert pc_week(p) == date(2026, 11, 13)

    def test_invoice_week_beats_period_end(self):
        from finance_engine.pc_place import pc_week
        p = {"pay_period_end": "2026-11-06", "invoice_week": "2026-10-30", "created_at": "2026-11-08T01:00:00+00:00"}
        assert pc_week(p) == date(2026, 10, 30)

    def test_received_vendor_check_uses_received_date(self):
        from finance_engine.pc_place import pc_week
        p = {"pay_period_end": "2026-10-30", "vendor_status": "received", "vendor_received_at": "2026-11-10", "created_at": "2026-11-08T01:00:00+00:00"}
        assert pc_week(p) == date(2026, 11, 13)


# ---------- outside_employment ----------
class TestOutsideEmployment:
    def _run(self, rid):
        from finance_engine.box_truth import outside_employment

        async def go():
            c = AsyncIOMotorClient(os.environ["MONGO_URL"])
            try:
                return await outside_employment(c[os.environ["DB_NAME"]], rid)
            finally:
                c.close()
        return asyncio.run(go())

    def test_jeffrey_self_logs(self):
        assert self._run(JEFF) is True

    def test_invoiced_pin_false(self):
        pin = mdb.fin_pay_source_pins.find_one({"mode": "invoiced"}, {"_id": 0, "resident_id": 1})
        if not pin:
            pytest.skip("no invoiced pin")
        assert self._run(pin["resident_id"]) is False

    def test_invoice_lines_no_pin_false(self):
        pinned = set(mdb.fin_pay_source_pins.distinct("resident_id"))
        rid = next((r for r in mdb.fin_invoice_lines.distinct("resident_id") if r and r not in pinned), None)
        if not rid:
            pytest.skip("no unpinned invoiced resident")
        assert self._run(rid) is False

    def test_invoiced_resident_stay_includes_current_week(self, sa):
        from finance_engine.dues import friday, move_in, weeks
        pin = mdb.fin_pay_source_pins.find_one({"mode": "invoiced"}, {"_id": 0, "resident_id": 1})
        res = mdb.re_residents.find_one({"id": pin["resident_id"], "status": "active"}, {"_id": 0})
        if not res:
            pytest.skip("invoiced pinned resident not active")
        j = sa.get(f"{API}/fin/residents/{res['id']}/balances", timeout=60).json()
        today = datetime.now(timezone(timedelta(hours=-5))).date()
        assert j["box_detail"]["stay_weeks"] == len(weeks(move_in(res, today), friday(today)))


# ---------- moves loan_repay deposit_to (Claudia, fully reverted) ----------
class TestLoanRepayDeposit:
    def test_missing_deposit_to_422(self, sa):
        r = sa.post(f"{API}/fin/moves/{CLAUDIA}", json={"kind": "loan_repay", "amount": 1, "note": "TEST_qa", "from_bucket": "checking"}, timeout=60)
        assert r.status_code == 422
        assert "Pick where the money goes" in r.text

    def test_bad_deposit_to_422(self, sa):
        r = sa.post(f"{API}/fin/moves/{CLAUDIA}", json={"kind": "loan_repay", "amount": 1, "note": "TEST_qa", "from_bucket": "checking", "deposit_to": "vault"}, timeout=60)
        assert r.status_code == 422

    def test_over_cash_in_hand_422(self, sa):
        r = sa.post(f"{API}/fin/moves/{CLAUDIA}", json={"kind": "loan_repay", "amount": 99999, "note": "TEST_qa", "from_bucket": "checking", "deposit_to": "petty"}, timeout=60)
        assert r.status_code == 422

    @pytest.mark.parametrize("dest,acct", [("petty", PETTY), ("bank", OPER)])
    def test_repay_posts_register_and_reverts(self, sa, dest, acct):
        b0 = sa.get(f"{API}/fin/residents/{CLAUDIA}/balances", timeout=60).json()["balances"]
        if b0["checking"] < 1 or b0["loan"] > -1:
            pytest.skip("Claudia has no cash/LOC")
        bal0 = mdb.bank_accounts.find_one({"id": acct})["balance"]
        t0 = datetime.now(timezone.utc).isoformat()
        rows, reg = [], None
        try:
            r = sa.post(f"{API}/fin/moves/{CLAUDIA}", json={"kind": "loan_repay", "amount": 1, "note": f"TEST_qa iter332 {dest}", "from_bucket": "checking", "deposit_to": dest}, timeout=60)
            assert r.status_code == 201, r.text
            j = r.json()
            rows = [x["id"] for x in j["rows"]]
            assert len(rows) == 2
            reg = mdb.fin_cash_register.find_one({"ref": j["rows"][1]["id"]}, {"_id": 0})
            assert reg and reg["kind"] == "loc_repayment" and reg["account_id"] == acct
            assert reg["resident_id"] == CLAUDIA and reg["amount"] == 1.0
            assert round(mdb.bank_accounts.find_one({"id": acct})["balance"] - bal0, 2) == 1.0
            assert round(j["balances"]["checking"], 2) == round(b0["checking"] - 1, 2)
            assert round(j["balances"]["loan"], 2) == round(b0["loan"] + 1, 2)
        finally:
            if rows:
                mdb.fin_transactions.delete_many({"id": {"$in": rows}})
                mdb.fin_funding_events.delete_many({"txn_id": {"$in": rows}})
                mdb.fin_funding_events.delete_many({"resident_id": CLAUDIA, "changed_at": {"$gte": t0}, "reason": {"$regex": "^money move · loan_repay"}})
                mdb.fin_audit_log.delete_many({"resident_id": CLAUDIA, "action": "funding_status", "at": {"$gte": t0}, "reason": {"$regex": "money move"}})
            if reg:
                mdb.fin_cash_register.delete_one({"id": reg["id"]})
                mdb.bank_accounts.update_one({"id": acct}, {"$inc": {"balance": -reg["amount"]}})
            assert round(mdb.bank_accounts.find_one({"id": acct})["balance"], 2) == round(bal0, 2)
        b1 = sa.get(f"{API}/fin/residents/{CLAUDIA}/balances", timeout=60).json()["balances"]
        assert b1["checking"] == b0["checking"] and b1["loan"] == b0["loan"]


# ---------- comm cards sort ----------
class TestCommSort:
    def test_unread_first_then_activity(self, sa):
        uid, tag = sa.user["id"], f"TEST_QACOMM_{uuid.uuid4().hex[:6]}"
        base = datetime.now(timezone.utc)
        iso = lambda m: (base - timedelta(minutes=m)).isoformat()  # noqa: E731
        cards = [  # (name, activity minutes ago, unread)
            ("A_old_unread", 300, True), ("B_new_read", 1, False), ("C_mid_unread", 100, True), ("D_older_read", 200, False)]
        ids, mids = {}, []
        try:
            for n, m, unread in cards:
                cid = str(uuid.uuid4())
                ids[n] = cid
                mdb.sch_comm_cards.insert_one({"id": cid, "title": f"{tag} {n}", "description": "", "member_ids": [uid, "test-other-user"], "created_by": {"id": uid},
                                               "created_at": iso(m), "updated_at": iso(m), "last_activity_at": iso(m), "archived": False})
                mid = str(uuid.uuid4())
                mids.append(mid)
                mdb.sch_comm_messages.insert_one({"id": mid, "card_id": cid, "body": "TEST msg", "author": {"id": "test-other-user", "name": "TEST other"}, "at": iso(m)})
                if not unread:
                    mdb.sch_comm_reads.insert_one({"card_id": cid, "user_id": uid, "at": iso(0)})
            r = sa.get(f"{API}/sch/comm/cards", params={"q": tag}, timeout=30)
            assert r.status_code == 200
            got = [c["title"].split(" ")[1] for c in r.json()["cards"]]
            assert got == ["C_mid_unread", "A_old_unread", "B_new_read", "D_older_read"], got
            # global invariant on the unfiltered list
            allc = sa.get(f"{API}/sch/comm/cards", timeout=30).json()["cards"]
            flags = [c["unread"] > 0 for c in allc]
            assert flags == sorted(flags, reverse=True)
            for grp in (True, False):
                acts = [c["last_activity_at"] for c in allc if (c["unread"] > 0) == grp]
                assert acts == sorted(acts, reverse=True)
        finally:
            mdb.sch_comm_cards.delete_many({"id": {"$in": list(ids.values())}})
            mdb.sch_comm_messages.delete_many({"id": {"$in": mids}})
            mdb.sch_comm_reads.delete_many({"card_id": {"$in": list(ids.values())}})
