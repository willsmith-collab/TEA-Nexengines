# Reimbursement batches on the ...1403 register (iteration 346): create/undo/cleared/guards
import os
import asyncio
import uuid
import bcrypt
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv('/app/backend/.env')
BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
API = f"{BASE_URL}/api"
OP, PETTY = "acct-tea-first-reliance-1403", "acct-petty-cash-clearing"
STAFF_ID, STAFF_EMAIL, STAFF_PIN = "test-batch-staff-0001", "test.batchstaff@theexchangealliance.org", "975311"
CREATED = []
CLEARED_ORIG = {}


def q(fn):
    async def run():
        cli = AsyncIOMotorClient(os.environ['MONGO_URL'])
        try:
            return await fn(cli[os.environ['DB_NAME']])
        finally:
            cli.close()
    return asyncio.run(run())


def sign_in(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code} {r.text[:200]}")
    d = r.json()
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"})
    return s


@pytest.fixture(scope="module")
def sa():
    return sign_in("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff():
    h = bcrypt.hashpw(STAFF_PIN.encode(), bcrypt.gensalt()).decode()
    q(lambda db: db.users.update_one({"id": STAFF_ID}, {"$set": {"id": STAFF_ID, "email": STAFF_EMAIL, "name": "TEST_Batch Staff", "role": "staff",
                                                                 "status": "active", "pin_hash": h}}, upsert=True))
    s = sign_in(STAFF_EMAIL, STAFF_PIN)
    yield s
    q(lambda db: db.users.delete_one({"id": STAFF_ID}))


@pytest.fixture(scope="module")
def reg(sa):
    r = sa.get(f"{API}/fin/cash/register", params={"account_id": OP})
    assert r.status_code == 200
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    s = sign_in("qa.sa@theexchangealliance.org", "246810")
    for bid in CREATED:
        s.delete(f"{API}/fin/cash/batches/{bid}")
    for rid, v in CLEARED_ORIG.items():
        q(lambda db, rid=rid, v=v: db.fin_cash_register.update_one({"id": rid}, {"$set": v}))


def outs(reg, n):
    xs = [x for x in reg["rows"] if x["amount"] < 0 and not x.get("batch_id") and x["kind"] not in ("petty_replenish", "imprest_open", "cash_back", "payroll_float", "closeout_funding", "opening_balance", "opening_deposit")]
    if len(xs) < n:
        pytest.skip("not enough money-out rows")
    return xs[:n]


class TestBatches:
    def test_register_has_batches_key(self, reg):
        assert isinstance(reg.get("batches"), list)

    def test_create_and_get(self, sa, reg):
        rows = outs(reg, 3)
        bal0 = reg["account"]["balance"]
        recon0 = reg["reconcile"]
        for x in rows:
            CLEARED_ORIG[x["id"]] = q(lambda db, i=x["id"]: db.fin_cash_register.find_one({"id": i}, {"_id": 0, "cleared": 1, "cleared_at": 1, "cleared_by": 1})) or {}
            CLEARED_ORIG[x["id"]].setdefault("cleared", False)
        r = sa.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [x["id"] for x in rows], "memo": "TEST_Will reimbursement", "check_number": "9991"})
        assert r.status_code == 201, r.text
        b = r.json()
        CREATED.append(b["id"])
        assert b["count"] == 3 and b["check_number"] == "9991" and b["memo"] == "TEST_Will reimbursement"
        assert abs(b["total"] - round(sum(x["amount"] for x in rows), 2)) < 0.005
        assert b["date"] == max(x["date"] for x in rows)
        assert "_id" not in b
        g = sa.get(f"{API}/fin/cash/register", params={"account_id": OP}).json()
        assert any(x["id"] == b["id"] for x in g["batches"])
        ids = {x["id"] for x in rows}
        assert all(x.get("batch_id") == b["id"] for x in g["rows"] if x["id"] in ids)
        assert g["account"]["balance"] == bal0
        assert g["reconcile"] == recon0
        TestBatches.bid, TestBatches.rows = b["id"], rows

    def test_409_already_batched(self, sa, reg):
        other = [x for x in outs(reg, 5) if x["id"] not in {y["id"] for y in TestBatches.rows}][:1]
        r = sa.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [TestBatches.rows[0]["id"], other[0]["id"]], "memo": "TEST_dup"})
        assert r.status_code == 409, r.text

    def test_remove_correction_guard(self, sa):
        r = sa.post(f"{API}/fin/cash/register/{TestBatches.rows[0]['id']}/remove-correction", json={"reason": "TEST"})
        assert r.status_code == 409 and "Undo the batch first" in r.text

    def test_422_money_in(self, sa, reg):
        inn = [x for x in reg["rows"] if x["amount"] > 0 and not x.get("batch_id")]
        if not inn:
            pytest.skip("no money in row")
        out = [x for x in outs(reg, 6) if x["id"] not in {y["id"] for y in TestBatches.rows}][0]
        r = sa.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [inn[0]["id"], out["id"]], "memo": "TEST_in"})
        assert r.status_code == 422, r.text

    def test_422_other_account(self, sa, reg):
        p = sa.get(f"{API}/fin/cash/register", params={"account_id": PETTY}).json()
        po = [x for x in p["rows"] if x["amount"] < 0]
        out = [x for x in outs(reg, 6) if x["id"] not in {y["id"] for y in TestBatches.rows}][0]
        if not po:
            pytest.skip("no petty out row")
        r = sa.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [po[0]["id"], out["id"]], "memo": "TEST_acct"})
        assert r.status_code == 422, r.text

    def test_422_one_row_and_short_memo_and_dupe_ids(self, sa, reg):
        out = [x for x in outs(reg, 6) if x["id"] not in {y["id"] for y in TestBatches.rows}]
        assert sa.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [out[0]["id"]], "memo": "TEST_one"}).status_code == 422
        assert sa.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [out[0]["id"], out[1]["id"]], "memo": "T"}).status_code == 422
        r = sa.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [out[0]["id"], out[0]["id"]], "memo": "TEST_dupe"})
        print("duplicate ids ->", r.status_code, r.text[:200])
        if r.status_code == 201:
            CREATED.append(r.json()["id"])
        assert r.status_code == 422, "two copies of the same id makes a 1-bill batch"

    def test_403_staff(self, staff, reg):
        out = outs(reg, 6)
        r = staff.post(f"{API}/fin/cash/batches", json={"account_id": OP, "row_ids": [out[-1]["id"], out[-2]["id"]], "memo": "TEST_staff"})
        assert r.status_code == 403, r.text
        assert staff.delete(f"{API}/fin/cash/batches/{TestBatches.bid}").status_code == 403

    def test_cleared_toggle(self, sa):
        for on in (True, False):
            r = sa.post(f"{API}/fin/cash/batches/{TestBatches.bid}/cleared", json={"cleared": on})
            assert r.status_code == 200
            g = sa.get(f"{API}/fin/cash/register", params={"account_id": OP}).json()
            mine = [x for x in g["rows"] if x.get("batch_id") == TestBatches.bid]
            assert len(mine) == 3 and all(bool(x.get("cleared")) == on for x in mine)

    def test_undo(self, sa):
        r = sa.delete(f"{API}/fin/cash/batches/{TestBatches.bid}")
        assert r.status_code == 200 and r.json()["count"] == 3
        CREATED.remove(TestBatches.bid)
        g = sa.get(f"{API}/fin/cash/register", params={"account_id": OP}).json()
        assert not any(b["id"] == TestBatches.bid for b in g["batches"])
        ids = {x["id"] for x in TestBatches.rows}
        assert not any(x.get("batch_id") for x in g["rows"] if x["id"] in ids)
        assert sa.delete(f"{API}/fin/cash/batches/{TestBatches.bid}").status_code == 404
        assert sa.post(f"{API}/fin/cash/batches/{TestBatches.bid}/cleared", json={"cleared": True}).status_code == 404
