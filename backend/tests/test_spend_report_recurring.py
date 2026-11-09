"""Iter333: Spending Report (/api/fin/spend-report/*) + Recurring bills (/api/fin/recurring/items, from-bill) + access checks."""
import os
import time

import pymongo
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RANGE = {"date_from": "2026-11-01", "date_to": "2026-11-30"}
CREATED_ITEMS, CREATED_BILLS = [], []


def _tok(email, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": email, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return _tok("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def plain():
    return _tok("test.iter333.plain@theexchangealliance.org", "975310")


@pytest.fixture(scope="module")
def bank():
    return _tok("test.iter333.bank@theexchangealliance.org", "975310")


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    keys = [o["key"] for o in mdb.fin_recurring_overhead.find({"id": {"$in": CREATED_ITEMS}}, {"key": 1})]
    mdb.bills.delete_many({"$or": [{"id": {"$in": CREATED_BILLS}}, {"overhead_key": {"$in": keys}}], "vendor_name": {"$regex": "^TEST"}})
    mdb.fin_recurring_overhead.delete_many({"id": {"$in": CREATED_ITEMS}, "vendor": {"$regex": "^TEST"}})


# ---------- Spending report ----------
class TestSpendReport:
    def test_data_summary(self, sa):
        r = requests.get(f"{BASE}/fin/spend-report/data", params=RANGE, headers=sa, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        s, items = d["summary"], d["items"]
        print("items", len(items), "in", s["money_in"], "out", s["money_out"], "net", s["net"], "xfer", s["transfers"])
        assert set(s["by_source"]) == {"Bank ...1403", "Petty Cash", "Ministry Card ...4933"}
        for k in ("income", "categories", "payees", "people", "entered_by"):
            assert isinstance(s[k], list)
        ins = round(sum(x["amount"] for x in items if x["flow"] == "in"), 2)
        outs = round(-sum(x["amount"] for x in items if x["flow"] == "out"), 2)
        assert abs(ins - s["money_in"]) < 0.02 and abs(outs - s["money_out"]) < 0.02
        assert abs(s["net"] - (s["money_in"] - s["money_out"])) < 0.02
        assert 20 <= len(items) <= 80

    def test_transfers_and_exclusions(self, sa):
        items = requests.get(f"{BASE}/fin/spend-report/data", params=RANGE, headers=sa, timeout=60).json()["items"]
        for x in items:
            assert "TEST" not in (x["memo"] or "").split() and not (x["memo"] or "").startswith("TEST_"), x
            assert "opening" not in (x["category"] or "").lower(), x
            if "ministry card payment" in (x["memo"] or "").lower() or "replenish" in (x["category"] or "").lower():
                assert x["flow"] == "transfer", x

    def test_invalid_range(self, sa):
        r = requests.get(f"{BASE}/fin/spend-report/data", params={"date_from": "2026-12-01", "date_to": "2026-11-01"}, headers=sa, timeout=30)
        assert r.status_code == 422
        r = requests.get(f"{BASE}/fin/spend-report/data", params={"date_from": "bad", "date_to": "2026-11-01"}, headers=sa, timeout=30)
        assert r.status_code == 422

    def test_budgets_roundtrip(self, sa):
        r = requests.get(f"{BASE}/fin/spend-report/categories", headers=sa, timeout=60)
        assert r.status_code == 200
        c = r.json()
        assert "Gas" in c["categories"] and isinstance(c["budgets"], dict)
        try:
            r = requests.post(f"{BASE}/fin/spend-report/budgets", json={"budgets": {"Gas": 200}}, headers=sa, timeout=30)
            assert r.status_code == 200 and r.json()["budgets"].get("Gas") == 200
            s = requests.get(f"{BASE}/fin/spend-report/data", params=RANGE, headers=sa, timeout=60).json()["summary"]
            g = next(x for x in s["categories"] if x["category"] == "Gas")
            exp = round(200 * 30 / 30.4375, 2)
            assert abs(g["budget"] - exp) < 0.02, g
            assert abs(g["over"] - round(g["spent"] - exp, 2)) < 0.02, g
        finally:
            r = requests.post(f"{BASE}/fin/spend-report/budgets", json={"budgets": {"Gas": 0}}, headers=sa, timeout=30)
            assert "Gas" not in r.json()["budgets"]
        s = requests.get(f"{BASE}/fin/spend-report/data", params=RANGE, headers=sa, timeout=60).json()["summary"]
        g = [x for x in s["categories"] if x["category"] == "Gas"]
        assert not g or g[0]["budget"] is None

    def test_pdf_no_ai(self, sa):
        t = time.time()
        r = requests.get(f"{BASE}/fin/spend-report/pdf", params={**RANGE, "ai": "false"}, headers=sa, timeout=60)
        print("pdf no-ai secs", round(time.time() - t, 1), len(r.content))
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/pdf") and r.content[:4] == b"%PDF"

    def test_pdf_ai(self, sa):
        t = time.time()
        r = requests.get(f"{BASE}/fin/spend-report/pdf", params=RANGE, headers=sa, timeout=150)
        print("pdf ai secs", round(time.time() - t, 1), len(r.content))
        assert r.status_code == 200 and r.content[:4] == b"%PDF"

    def test_access_plain_staff_403(self, plain):
        for p in ("data", "pdf"):
            r = requests.get(f"{BASE}/fin/spend-report/{p}", params={**RANGE, "ai": "false"}, headers=plain, timeout=30)
            assert r.status_code == 403, (p, r.status_code)
        assert requests.get(f"{BASE}/fin/spend-report/categories", headers=plain, timeout=30).status_code == 403
        assert requests.post(f"{BASE}/fin/spend-report/budgets", json={"budgets": {}}, headers=plain, timeout=30).status_code == 403

    def test_access_bank_staff_ok(self, bank):
        r = requests.get(f"{BASE}/fin/spend-report/data", params=RANGE, headers=bank, timeout=60)
        assert r.status_code == 200


# ---------- Recurring bills ----------
class TestRecurring:
    def test_list_seeded(self, sa):
        r = requests.get(f"{BASE}/fin/recurring/items", headers=sa, timeout=30)
        assert r.status_code == 200
        d = r.json()
        act = [x for x in d["items"] if x.get("active")]
        print("active", len(act), "total", d["monthly_total"])
        assert len(act) == 12 and d["monthly_total"] == 2673.76

    def test_create_edit_stop(self, sa):
        r = requests.post(f"{BASE}/fin/recurring/items", json={"vendor": "TEST_iter333 Water", "amount": 41.5, "due_day": 28, "purpose": "TEST purpose"}, headers=sa, timeout=30)
        assert r.status_code == 200, r.text
        o = r.json()
        CREATED_ITEMS.append(o["id"])
        bills = list(mdb.bills.find({"overhead_key": o["key"]}, {"_id": 0}))
        print("bills", [(b["id"], b["status"], b["due_date"]) for b in bills])
        ids = {b["id"] for b in bills}
        assert f"opx-{o['key']}-2026-11" in ids and f"opx-{o['key']}-2026-12" in ids
        assert all(b["status"] == "pending" for b in bills)
        # list shows it, total up
        d = requests.get(f"{BASE}/fin/recurring/items", headers=sa, timeout=30).json()
        assert abs(d["monthly_total"] - (2673.76 + 41.5)) < 0.01
        # edit
        r = requests.patch(f"{BASE}/fin/recurring/items/{o['id']}", json={"vendor": "TEST_iter333 Water2", "amount": 55, "due_day": 27, "purpose": "x"}, headers=sa, timeout=30)
        assert r.status_code == 200
        bills = list(mdb.bills.find({"overhead_key": o["key"]}, {"_id": 0}))
        assert all(b["amount"] == 55 and b["vendor_name"] == "TEST_iter333 Water2" and b["due_date"].endswith("-27") for b in bills), bills
        # stop
        r = requests.post(f"{BASE}/fin/recurring/items/{o['id']}/stop", headers=sa, timeout=30)
        assert r.status_code == 200 and r.json()["future_bills_cancelled"] == 2, r.json()
        assert requests.post(f"{BASE}/fin/recurring/items/{o['id']}/stop", headers=sa, timeout=30).status_code == 404
        d = requests.get(f"{BASE}/fin/recurring/items", headers=sa, timeout=30).json()
        assert d["monthly_total"] == 2673.76

    def test_validation(self, sa):
        for bad in ({"vendor": "", "amount": 1, "due_day": 1}, {"vendor": "TEST_x", "amount": 0, "due_day": 1}, {"vendor": "TEST_x", "amount": 1, "due_day": 32}):
            assert requests.post(f"{BASE}/fin/recurring/items", json=bad, headers=sa, timeout=30).status_code == 422

    def test_from_bill(self, sa):
        r = requests.post(f"{BASE}/finance/bills", json={"vendor_name": "TEST_iter333 OneOff", "amount": 12.34, "due_date": "2026-11-25", "memo": "TEST one-off"}, headers=sa, timeout=30)
        assert r.status_code in (200, 201), r.text
        bid = r.json()["bill"]["id"]
        CREATED_BILLS.append(bid)
        r = requests.post(f"{BASE}/fin/recurring/from-bill/{bid}", headers=sa, timeout=30)
        assert r.status_code == 200, r.text
        o = r.json()
        CREATED_ITEMS.append(o["id"])
        assert o["due_day"] == 25 and o["amount"] == 12.34
        b = mdb.bills.find_one({"id": bid}, {"_id": 0})
        assert b["overhead_key"] == o["key"] and b["recurring"]["due_day"] == 25
        nxt = mdb.bills.find_one({"id": f"opx-{o['key']}-2026-12"}, {"_id": 0})
        assert nxt and nxt["status"] == "pending" and nxt["amount"] == 12.34
        assert requests.post(f"{BASE}/fin/recurring/from-bill/{bid}", headers=sa, timeout=30).status_code == 409
        assert requests.post(f"{BASE}/fin/recurring/from-bill/nope-xyz", headers=sa, timeout=30).status_code == 404
        requests.post(f"{BASE}/fin/recurring/items/{o['id']}/stop", headers=sa, timeout=30)

    def test_non_pmc_writes_403(self, bank, plain):
        assert requests.get(f"{BASE}/fin/recurring/items", headers=bank, timeout=30).status_code == 200
        r = requests.post(f"{BASE}/fin/recurring/items", json={"vendor": "TEST_iter333 Nope", "amount": 1, "due_day": 5}, headers=bank, timeout=30)
        assert r.status_code == 403, r.text
        any_id = mdb.fin_recurring_overhead.find_one({"active": True}, {"id": 1})["id"]
        assert requests.patch(f"{BASE}/fin/recurring/items/{any_id}", json={"vendor": "TEST_x", "amount": 1, "due_day": 5}, headers=bank, timeout=30).status_code == 403
        assert requests.post(f"{BASE}/fin/recurring/items/{any_id}/stop", headers=bank, timeout=30).status_code == 403
        assert requests.post(f"{BASE}/fin/recurring/from-bill/whatever", headers=bank, timeout=30).status_code == 403
        assert requests.get(f"{BASE}/fin/recurring/items", headers=plain, timeout=30).status_code == 403
