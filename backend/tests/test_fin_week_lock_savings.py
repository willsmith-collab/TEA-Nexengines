# Week lock follow-ups (iteration 311): defer/paycheck 409 on locked week, savings_week lock field, savings slot (bucket checking->savings)
import os
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
ROB, RWK = "856289bf-a21d-477a-9850-b9c61459bfe6", "2026-11-06"
NOTE = "TEST_ week lock savings regression"

db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def sign(ident, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": ident, "pin": pin})
    r.raise_for_status()
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def h():
    return sign("qa.sa@theexchangealliance.org", "246810")


def board(h):
    return requests.get(f"{BASE}/fin/flow/dues/{ROB}", headers=h, timeout=90).json()


def row(h, wk=RWK):
    return next(w for w in board(h)["weeks_detail"] if w["week_ending"] == wk)


def bal(h):
    return requests.get(f"{BASE}/fin/residents/{ROB}/balances", headers=h, timeout=60).json()["balances"]


def lock(h, values, note=NOTE):
    return requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=h, json={"week": RWK, "values": values, "note": note}, timeout=120)


def unlock(h):
    return requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock/{RWK}/unlock", json={"note": "TEST_ cleanup unlock"}, headers=h, timeout=120)


def bucket(h, src, dst, amt, wk=RWK, note=NOTE):
    return requests.post(f"{BASE}/fin/flow/dues/{ROB}/fix", headers=h, json={"action": "bucket", "week": wk, "from_bucket": src, "to_bucket": dst, "amount": amt, "note": note}, timeout=120)


@pytest.fixture(scope="module", autouse=True)
def guard():
    if db.fin_dues_week_locks.find_one({"resident_id": ROB, "week": RWK, "active": True}):
        pytest.skip("Robert week already locked")
    yield
    assert not db.fin_dues_week_locks.find_one({"resident_id": ROB, "week": RWK, "active": True}), "lock left behind"


# savings_week appears on every row
def test_rows_have_savings_week(h):
    d = board(h)
    assert all("savings_week" in w and "savings_to_date" in w for w in d["weeks_detail"])


# locked week: defer 409, paycheck for_week 409, savings_week lock + unlock restore
def test_locked_week_blocks_and_savings_week(h):
    r0, b0 = row(h), bal(h)
    print("BEFORE", {k: r0.get(k) for k in ("savings_week", "savings_to_date", "cash_in_hand", "loc_owed", "loc_paid", "locked")}, b0)
    pc_count0 = db.fin_paychecks.count_documents({"resident_id": ROB}) if "fin_paychecks" in db.list_collection_names() else None
    sw_new = round((r0["savings_week"] or 0) + 6.5, 2)
    cash_new = round((r0["cash_in_hand"] or 0) - 6.5, 2)
    try:
        r = lock(h, {"rent_paid": r0["rent_paid"], "cm_paid": r0["cm_paid"], "rent_due": r0["rent_due"], "cm_due": r0["cm_due"],
                     "paycheck_logged": r0["paycheck_logged"], "cash_in_hand": cash_new, "savings_week": sw_new})
        assert r.status_code == 200, r.text
        r1, b1 = row(h), bal(h)
        print("AFTER", {k: r1.get(k) for k in ("savings_week", "savings_to_date", "cash_in_hand", "loc_owed", "loc_paid", "locked")}, b1)
        assert r1["locked"] is True
        assert r1["savings_week"] == sw_new
        assert round(r1["savings_to_date"] - r0["savings_to_date"], 2) == 6.5
        assert r1["cash_in_hand"] == cash_new
        assert r1["loc_owed"] == r0["loc_owed"] and r1["loc_paid"] == r0["loc_paid"], "LOC not sent but changed"
        lk = db.fin_dues_week_locks.find_one({"resident_id": ROB, "week": RWK, "active": True})
        assert "loc_owed" not in lk["values"] and "loc_paid" not in lk["values"]
        assert round(b1["savings"] - b0["savings"], 2) == 6.5
        assert round(b1["checking"] - b0["checking"], 2) == -6.5
        # later week savings_to_date also shifts
        d = board(h)
        later = [w for w in d["weeks_detail"] if w["week_ending"] > RWK]
        if later:
            l0 = next(w for w in later)
            print("later week", l0["week_ending"], l0["savings_to_date"])
        # defer on locked week -> 409
        for kind in ("rent", "cm"):
            df = requests.post(f"{BASE}/fin/flow/dues/{ROB}/defer", headers=h, json={"week": RWK, "kind": kind, "deferred": True})
            assert df.status_code == 409, df.text
            assert "locked" in df.json()["detail"]
        assert not db.fin_dues_deferrals.find_one({"resident_id": ROB, "week": RWK}) if "fin_dues_deferrals" in db.list_collection_names() else True
        # paycheck for locked week -> 409
        pc = requests.post(f"{BASE}/fin/paychecks", headers=h, json={"resident_id": ROB, "pay_period_start": "2026-10-31", "pay_period_end": "2026-11-06", "employer": "TEST_ Employer",
                                                                  "gross_amount": 11.11, "split": {"checking": 11.11}, "for_week": RWK, "client_token": f"TEST_{uuid.uuid4()}"})
        print("paycheck", pc.status_code, pc.text[:200])
        if pc.status_code in (200, 201):
            pytest.fail(f"Paycheck created on locked week: {pc.json().get('id')}")
        assert pc.status_code == 409 and "locked" in pc.json()["detail"]
        # savings slot bucket on locked week -> 409
        assert bucket(h, "checking", "savings", 1).status_code == 409
    finally:
        u = unlock(h)
        print("unlock", u.status_code)
    assert u.status_code == 200
    r3, b3 = row(h), bal(h)
    for k in ("savings_week", "savings_to_date", "cash_in_hand", "rent_balance", "cm_balance", "loc_balance"):
        assert r3[k] == r0[k], f"{k} {r3[k]} != {r0[k]}"
    for k in ("savings", "checking", "escrow", "program_fee", "loan"):
        assert round(b3.get(k, 0), 2) == round(b0.get(k, 0), 2), k
    if pc_count0 is not None:
        assert db.fin_paychecks.count_documents({"resident_id": ROB}) == pc_count0


# savings slot: bucket checking -> savings raises savings_week; reversed afterwards
def test_savings_slot_assign_and_reverse(h):
    r0, b0 = row(h), bal(h)
    if (b0.get("checking") or 0) < 2:
        pytest.skip(f"checking too low {b0.get('checking')}")
    f = bucket(h, "checking", "savings", 2.25)
    assert f.status_code == 200, f.text
    try:
        r1, b1 = row(h), bal(h)
        print("assign", r0["savings_week"], "->", r1["savings_week"], r0["savings_to_date"], "->", r1["savings_to_date"])
        assert round(r1["savings_week"] - r0["savings_week"], 2) == 2.25
        assert round(r1["savings_to_date"] - r0["savings_to_date"], 2) == 2.25
        assert round(b1["checking"] - b0["checking"], 2) == -2.25
        assert round(b1["savings"] - b0["savings"], 2) == 2.25
    finally:
        rv = bucket(h, "savings", "checking", 2.25, note="TEST_ reverse savings assignment")
        print("reverse", rv.status_code, rv.text[:200])
    assert rv.status_code == 200
    r2, b2 = row(h), bal(h)
    assert r2["savings_week"] == r0["savings_week"] and r2["savings_to_date"] == r0["savings_to_date"]
    assert round(b2["checking"], 2) == round(b0["checking"], 2) and round(b2["savings"], 2) == round(b0["savings"], 2)


def test_staff_cannot_assign_savings():
    hs = sign("test.staffdocs@theexchangealliance.org", "975310")
    assert bucket(hs, "checking", "savings", 1).status_code == 403
