# Invoice paychecks: Rent/PACT pending ("Awaiting employer") until employer pays, rest -> Cash in Hand, and invoice-week move API
import asyncio
import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ROB = "856289bf-a21d-477a-9850-b9c61459bfe6"
INV_0C2C = "0973561d-a79f-48d0-b702-38666b1d4279"
INV_547D = "b6c7d594-536d-4416-9049-65e287ab4387"


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    d = r.json()
    x.headers["Authorization"] = f"Bearer {d.get('token') or d.get('access_token')}"
    return x


def weeks(s, rid=ROB):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}", timeout=120)
    assert r.status_code == 200, r.text
    return {w["week_ending"]: w for w in r.json()["weeks_detail"]}


def inv_ids(w):
    return {i["id"] for i in (w or {}).get("invoices") or []}


# Awaiting employer: rent/cm pending, cash in hand = rest, no LOC
class TestAwaiting:
    def test_oct30(self, s):
        w = weeks(s)["2026-10-30"]
        assert w["rent_paid"] == 0 and w["cm_paid"] == 0
        assert w["rent_pending"] == 175 and w["cm_pending"] == 125
        assert w["awaiting"] is True and w["loc_owed"] == 0
        assert abs(w["cash_in_hand"] - 200) < 0.01

    def test_nov6(self, s):
        w = weeks(s)["2026-11-06"]
        assert w["rent_paid"] == 0 and w["cm_paid"] == 0
        assert w["rent_pending"] == 350 and w["cm_pending"] == 250
        assert w["awaiting"] is True and w["loc_owed"] == 0
        assert abs(w["cash_in_hand"] - 408.06) < 0.01
        assert inv_ids(w) == {INV_0C2C, INV_547D}

    def test_paid_moves_to_settled_readonly(self):
        """Read-only: patch unpaid() -> False and rebuild ledger_map; pending must become settled."""
        import sys
        sys.path.insert(0, "/app/backend")
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")
        from motor.motor_asyncio import AsyncIOMotorClient
        from finance_engine import ledger_weeks, selflog_undo
        from datetime import date

        async def run():
            db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
            before = (await ledger_weeks.ledger_map(db, ROB))[ROB]
            orig = selflog_undo.unpaid
            selflog_undo.unpaid = lambda inv: False
            try:
                after = (await ledger_weeks.ledger_map(db, ROB))[ROB]
            finally:
                selflog_undo.unpaid = orig
            return before, after
        before, after = asyncio.run(run())
        for wk, rent, cm in ((date(2026, 10, 30), 175, 125), (date(2026, 11, 6), 350, 250)):
            b, a = before[wk], after[wk]
            assert b["rent_pending"] == rent and b["rent"] == 0
            assert a["rent"] == rent and a["cm"] == cm, a
            assert a["rent_pending"] == 0 and a["cm_pending"] == 0
            assert not a.get("awaiting")


# Move an invoice to another week (POST /api/fin/invoice-week/{iid})
class TestInvoiceWeekMove:
    def test_validation(self, s):
        r = s.post(f"{BASE_URL}/api/fin/invoice-week/{INV_0C2C}", json={"week": "2026-11-12", "note": "testing move"})
        assert r.status_code == 422 and "Friday" in r.text
        r = s.post(f"{BASE_URL}/api/fin/invoice-week/{INV_0C2C}", json={"week": "2026-11-13", "note": "ab 1"})
        assert r.status_code == 422
        r = s.post(f"{BASE_URL}/api/fin/invoice-week/{INV_0C2C}", json={"week": "bad", "note": "testing move"})
        assert r.status_code == 422
        r = s.post(f"{BASE_URL}/api/fin/invoice-week/nonexistent-id", json={"week": "2026-11-13", "note": "testing move"})
        assert r.status_code == 404
        r = requests.post(f"{BASE_URL}/api/fin/invoice-week/{INV_0C2C}", json={"week": "2026-11-13", "note": "testing move"})
        assert r.status_code in (401, 403)

    def test_move_and_revert(self, s):
        try:
            r = s.post(f"{BASE_URL}/api/fin/invoice-week/{INV_0C2C}", json={"week": "2026-11-13", "note": "TEST_ move for QA"}, timeout=180)
            assert r.status_code == 200, r.text
            assert r.json()["week"] == "2026-11-13" and r.json()["residents"] >= 1
            ws = weeks(s)
            n13, n6 = ws["2026-11-13"], ws["2026-11-06"]
            print("N13", {k: n13.get(k) for k in ("rent_pending", "cm_pending", "cash_in_hand", "loc_owed", "awaiting")})
            print("N6", {k: n6.get(k) for k in ("rent_pending", "cm_pending", "cash_in_hand", "loc_owed", "awaiting")})
            assert inv_ids(n13) == {INV_0C2C}
            assert inv_ids(n6) == {INV_547D}
            assert n13["rent_pending"] == 175 and n13["cm_pending"] == 125 and n13["awaiting"] is True
            assert abs(n13["cash_in_hand"] - 206.56) < 0.01
            assert n13["loc_owed"] == 0
            assert n6["rent_pending"] == 175 and n6["cm_pending"] == 125
            assert abs(n6["cash_in_hand"] - 201.5) < 0.01
        finally:
            r = s.post(f"{BASE_URL}/api/fin/invoice-week/{INV_0C2C}", json={"week": None, "note": "TEST_ revert QA move"}, timeout=180)
            assert r.status_code == 200 and r.json()["week"] is None
        ws = weeks(s)
        assert inv_ids(ws["2026-11-06"]) == {INV_0C2C, INV_547D}
        assert not inv_ids(ws.get("2026-11-13"))
        assert abs(ws["2026-11-06"]["cash_in_hand"] - 408.06) < 0.01
        assert ws["2026-11-06"]["rent_pending"] == 350


# Regression: other residents dues + balances
class TestRegression:
    def test_others(self, s):
        r = s.get(f"{BASE_URL}/api/fin/flow/dues?month=2026-11", timeout=120)
        assert r.status_code == 200
        rows = r.json().get("residents") or r.json().get("rows") or []
        ids = [x["id"] for x in rows if x.get("id") != ROB][:3]
        assert ids, list(r.json().keys())
        for rid in ids:
            d = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}", timeout=120)
            assert d.status_code == 200
            loc = d.json().get("line_of_credit")
            assert loc is None or isinstance(loc, (int, float))
            for w in d.json()["weeks_detail"]:
                assert (w.get("loc_owed") or 0) >= -0.01
            b = s.get(f"{BASE_URL}/api/fin/residents/{rid}/balances")
            assert b.status_code == 200
        assert s.get(f"{BASE_URL}/api/fin/residents/{ROB}/balances").status_code == 200
