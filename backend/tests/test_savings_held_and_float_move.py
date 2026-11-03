# Savings held in ...1403 (liability line) + Payday float -> Petty Cash migration (iteration 300)
import os, sys, uuid, asyncio
from datetime import datetime, timezone
import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
OPER, PETTY = "acct-tea-first-reliance-1403", "acct-petty-cash-clearing"


def _db():
    from motor.motor_asyncio import AsyncIOMotorClient
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def run(coro_fn):
    async def w():
        return await coro_fn()
    return asyncio.run(w())


def _tok(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code} {r.text[:200]}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session(); s.headers["Authorization"] = f"Bearer {_tok('qa.sa@theexchangealliance.org', '246810')}"
    yield s
    s.put(f"{BASE_URL}/api/platform-settings/savings-held", json={"amount": 2296.76})


@pytest.fixture(scope="module")
def staff():
    s = requests.Session(); s.headers["Authorization"] = f"Bearer {_tok('test.staffdocs@theexchangealliance.org', '975310')}"
    return s


# --- Resident savings GET
class TestResidentSavings:
    def test_cash_resident_savings(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/cash/resident-savings"); assert r.status_code == 200
        d = r.json()
        for k in ("total", "baseline", "baseline_as_of", "change_since", "all_total", "residents"):
            assert k in d
        assert d["baseline"] == 2296.76
        assert abs(d["total"] - round(max(d["baseline"] + d["change_since"], 0), 2)) < 0.01
        assert d["all_total"] >= 0 and isinstance(d["residents"], int)

    def test_settings_get_sa(self, sa):
        r = sa.get(f"{BASE_URL}/api/platform-settings/savings-held"); assert r.status_code == 200
        d = r.json(); assert d["can_edit"] is True and d["baseline"] == 2296.76
        c = sa.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
        assert c["total"] == d["total"]

    def test_settings_get_staff(self, staff):
        r = staff.get(f"{BASE_URL}/api/platform-settings/savings-held"); assert r.status_code == 200
        assert r.json()["can_edit"] is False

    def test_put_staff_403(self, staff):
        r = staff.put(f"{BASE_URL}/api/platform-settings/savings-held", json={"amount": 1.0}); assert r.status_code == 403

    def test_put_negative_422(self, sa):
        r = sa.put(f"{BASE_URL}/api/platform-settings/savings-held", json={"amount": -5}); assert r.status_code == 422

    def test_put_sa_updates_and_audits(self, sa):
        before = datetime.now(timezone.utc).isoformat()
        r = sa.put(f"{BASE_URL}/api/platform-settings/savings-held", json={"amount": 1234.567}); assert r.status_code == 200
        d = r.json(); assert d["baseline"] == 1234.57 and d["total"] == 1234.57 and d["change_since"] == 0
        assert d["baseline_as_of"] >= before
        g = sa.get(f"{BASE_URL}/api/fin/cash/resident-savings").json(); assert g["baseline"] == 1234.57
        aud = run(lambda: _db().sys_console_audit.find_one({"target_id": "savings_held_1403", "at": {"$gte": before}}, {"_id": 0}))
        assert aud and aud["changes"]["amount"]["to"] == 1234.57
        r = sa.put(f"{BASE_URL}/api/platform-settings/savings-held", json={"amount": 2296.76}); assert r.status_code == 200
        assert r.json()["total"] == 2296.76

    def test_savings_credit_increases_total(self, sa):
        db = _db()
        res = run(lambda: db.re_residents.find_one({"status": "active", "is_test": {"$ne": True}, "first_name": {"$not": {"$regex": "^TEST"}}}, {"_id": 0, "id": 1}))
        assert res
        t0 = sa.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
        tid = f"TEST_{uuid.uuid4()}"
        run(lambda: _db().fin_transactions.insert_one({"id": tid, "resident_id": res["id"], "bucket": "savings", "direction": "credit", "amount": 12.34,
                                                       "type": "TEST", "description": "TEST_ savings held", "created_at": datetime.now(timezone.utc).isoformat()}))
        try:
            t1 = sa.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
            assert round(t1["total"] - t0["total"], 2) == 12.34
            assert round(t1["change_since"] - t0["change_since"], 2) == 12.34
        finally:
            run(lambda: _db().fin_transactions.delete_one({"id": tid}))
        t2 = sa.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
        assert t2["total"] == t0["total"]


# --- Payday float migration
class TestFloatMove:
    def test_move_floats_to_petty(self):
        from finance_engine.cash_ledger import move_floats_to_petty

        async def go():
            db = _db()
            snap = {x["id"]: x.get("balance_after") async for x in db.fin_cash_register.find({"account_id": {"$in": [OPER, PETTY]}}, {"_id": 0, "id": 1, "balance_after": 1})}
            b0 = {a["id"]: a["balance"] async for a in db.bank_accounts.find({"id": {"$in": [OPER, PETTY]}}, {"_id": 0})}
            rid = f"TEST_float_{uuid.uuid4()}"
            await db.fin_cash_register.insert_one({"id": rid, "key": f"{OPER}|payroll_float|{rid}", "account_id": OPER, "account": "TEA-First Reliance", "amount": -20.0,
                                                   "kind": "payroll_float", "ref": rid, "memo": "Payday float · TEST_", "date": "2026-11-03", "balance_after": 0,
                                                   "by": "TEST", "at": datetime.now(timezone.utc).isoformat()})
            await db.bank_accounts.update_one({"id": OPER}, {"$inc": {"balance": -20}})
            out = {}
            try:
                out["n1"] = await move_floats_to_petty(db)
                out["row"] = await db.fin_cash_register.find_one({"id": rid}, {"_id": 0})
                out["b1"] = {a["id"]: a["balance"] async for a in db.bank_accounts.find({"id": {"$in": [OPER, PETTY]}}, {"_id": 0})}
                out["n2"] = await move_floats_to_petty(db)
                out["left"] = await db.fin_cash_register.count_documents({"account_id": OPER, "kind": "payroll_float"})
            finally:
                await db.fin_cash_register.delete_one({"id": rid})
                cur = await db.bank_accounts.find_one({"id": PETTY}, {"_id": 0, "balance": 1})
                if out.get("row", {}).get("account_id") == PETTY:
                    await db.bank_accounts.update_one({"id": PETTY}, {"$inc": {"balance": 20}})
                else:
                    await db.bank_accounts.update_one({"id": OPER}, {"$inc": {"balance": 20}})
                await db.sys_console_audit.delete_many({"action": "payday_float_moved", "changes.moved.id": rid})
                for i, v in snap.items():
                    await db.fin_cash_register.update_one({"id": i}, {"$set": {"balance_after": v}})
                b2 = {a["id"]: round(a["balance"], 2) async for a in db.bank_accounts.find({"id": {"$in": [OPER, PETTY]}}, {"_id": 0})}
                for k in b0:
                    await db.bank_accounts.update_one({"id": k}, {"$set": {"balance": round(b0[k], 2)}})
                out["b2"] = b2
            out["b0"] = b0
            return out

        o = run(go)
        assert o["n1"] >= 1
        assert o["row"]["account_id"] == PETTY and o["row"]["moved_from"] == OPER and o["row"]["account"] == "Petty Cash Clearing"
        assert round(o["b1"][OPER] - o["b0"][OPER], 2) == 0.0  # -20 then moved +20
        assert round(o["b1"][PETTY] - o["b0"][PETTY], 2) == -20.0
        assert o["n2"] == 0 and o["left"] == 0
        assert o["b2"][OPER] == round(o["b0"][OPER], 2) and o["b2"][PETTY] == round(o["b0"][PETTY], 2)
