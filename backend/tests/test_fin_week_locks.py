# Week lock ("Type the correct numbers and lock this week") — check / lock / fix-409 / merge / unlock / 403 (iteration 310)
import os
import pytest
import requests
from pymongo import MongoClient

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
JAMES, JWK = "ab858666-bdfe-4aba-bad9-601994d201ba", "2026-07-10"
ROB, RWK = "856289bf-a21d-477a-9850-b9c61459bfe6", "2026-11-06"
F = ["rent_paid", "cm_paid", "rent_due", "cm_due", "paycheck_logged", "cash_in_hand", "loc_owed", "loc_paid"]
NOTE = "TEST_ week lock regression"

db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def sign(ident, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": ident, "pin": pin})
    r.raise_for_status()
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def h():
    return sign("qa.sa@theexchangealliance.org", "246810")


def row(h, rid, wk):
    d = requests.get(f"{BASE}/fin/flow/dues/{rid}", headers=h, timeout=60).json()
    return next(w for w in d["weeks_detail"] if w["week_ending"] == wk)


def bal(h, rid):
    return requests.get(f"{BASE}/fin/residents/{rid}/balances", headers=h, timeout=60).json()["balances"]


def board(h, wk):
    return requests.get(f"{BASE}/fin/flow/dues", params={"week": wk}, headers=h, timeout=90).json()


def money_regs():
    cols = [c for c in db.list_collection_names() if "petty" in c or c in ("fin_cash_register", "bank_accounts", "bank_transactions")]
    return {c: db[c].count_documents({}) for c in cols}, [(a.get("id"), a.get("balance"), a.get("current_balance")) for a in db.bank_accounts.find({}, {"_id": 0})]


def unlock(h, rid, wk):
    return requests.post(f"{BASE}/fin/flow/dues/{rid}/lock/{wk}/unlock", json={"note": "TEST_ cleanup unlock"}, headers=h, timeout=90)


# check endpoint / invoiced week block
def test_check_james_invoice(h):
    r = requests.get(f"{BASE}/fin/flow/dues/{JAMES}/lock/{JWK}/check", headers=h)
    assert r.status_code == 200
    assert r.json()["invoice"] == "CF344D1D"


def test_check_robert_no_invoice(h):
    r = requests.get(f"{BASE}/fin/flow/dues/{ROB}/lock/{RWK}/check", headers=h)
    assert r.status_code == 200 and r.json()["invoice"] is None


def test_lock_invoiced_week_409(h):
    r = requests.post(f"{BASE}/fin/flow/dues/{JAMES}/lock", headers=h, json={"week": JWK, "values": {"rent_paid": 1}, "note": NOTE})
    assert r.status_code == 409, r.text
    assert "void invoice #CF344D1D first" in r.json()["detail"]
    assert not db.fin_dues_week_locks.find_one({"resident_id": JAMES, "week": JWK, "active": True})


def test_lock_validation(h):
    assert requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=h, json={"week": RWK, "values": {"rent_paid": 1}, "note": "ab"}).status_code == 422
    assert requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=h, json={"week": RWK, "values": {}, "note": NOTE}).status_code == 422
    assert requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=h, json={"week": RWK, "values": {"bogus": 1}, "note": NOTE}).status_code == 422
    assert requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=h, json={"week": RWK, "values": {"rent_paid": -5}, "note": NOTE}).status_code == 422


def test_non_super_admin_403():
    hs = sign("test.staffdocs@theexchangealliance.org", "975310")
    assert requests.get(f"{BASE}/fin/flow/dues/{ROB}/lock/{RWK}/check", headers=hs).status_code == 403
    assert requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=hs, json={"week": RWK, "values": {"rent_paid": 1}, "note": NOTE}).status_code == 403
    assert requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock/{RWK}/unlock", headers=hs, json={"note": NOTE}).status_code == 403


# full round trip on a non-invoiced week
def test_lock_roundtrip_robert(h):
    if db.fin_dues_week_locks.find_one({"resident_id": ROB, "week": RWK, "active": True}):
        pytest.skip("Robert week already locked by someone else")
    r0, b0, bd0, m0 = row(h, ROB, RWK), bal(h, ROB), board(h, RWK), money_regs()
    print("BEFORE row", {k: r0.get(k) for k in F + ["rent_balance", "cm_balance", "loc_balance", "source"]})
    print("BEFORE bal", b0, "board", bd0["month_totals"])
    vals = {"rent_paid": round((r0["rent_paid"] or 0) + 17.25, 2), "cm_paid": round((r0["cm_paid"] or 0) + 3.5, 2), "rent_due": 222.22, "cm_due": 33.33,
            "paycheck_logged": 555.55, "cash_in_hand": round((r0["cash_in_hand"] or 0) + 4.0, 2), "loc_owed": 12.34, "loc_paid": 5.67}
    try:
        r = requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=h, json={"week": RWK, "values": vals, "note": NOTE}, timeout=120)
        assert r.status_code == 200, r.text
        r1 = row(h, ROB, RWK)
        print("AFTER row", {k: r1.get(k) for k in F + ["rent_balance", "cm_balance", "loc_balance", "source"]})
        assert r1["locked"] is True and r1["source"] == "manual"
        for k, v in vals.items():
            assert r1[k] == v, f"{k}: {r1[k]} != {v}"
        # running balances flow from the typed numbers
        assert round(r1["rent_balance"] - r0["rent_balance"], 2) == round((222.22 - r0["rent_due"]) - 17.25, 2) if r0["due"] else True
        assert round(r1["cm_balance"] - r0["cm_balance"], 2) == round((33.33 - r0["cm_due"]) - 3.5, 2) if r0["due"] else True
        b1 = bal(h, ROB)
        print("AFTER bal", b1)
        assert round(b1["escrow"] - b0["escrow"], 2) == 17.25
        assert round(b1["program_fee"] - b0["program_fee"], 2) == 3.5
        assert round(b1["checking"] - b0["checking"], 2) == 4.0
        assert money_regs() == m0, "bank / petty cash moved"
        bd1 = board(h, RWK)
        print("AFTER board", bd1["month_totals"])
        assert round(bd1["month_totals"]["rent_collected"] - bd0["month_totals"]["rent_collected"], 2) == 17.25
        assert round(bd1["month_totals"]["cm_collected"] - bd0["month_totals"]["cm_collected"], 2) == 3.5
        # fix on locked week → 409
        fx = requests.post(f"{BASE}/fin/flow/dues/{ROB}/fix", headers=h, json={"action": "bucket", "week": RWK, "from_bucket": "checking", "to_bucket": "savings", "amount": 1, "note": NOTE})
        assert fx.status_code == 409 and "locked" in fx.json()["detail"], fx.text
        # partial re-lock merges
        r = requests.post(f"{BASE}/fin/flow/dues/{ROB}/lock", headers=h, json={"week": RWK, "values": {"rent_paid": round(vals["rent_paid"] + 1, 2)}, "note": NOTE + " partial"}, timeout=120)
        assert r.status_code == 200, r.text
        r2 = row(h, ROB, RWK)
        assert r2["rent_paid"] == round(vals["rent_paid"] + 1, 2)
        for k in F:
            if k != "rent_paid":
                assert r2[k] == vals[k], f"merge lost {k}: {r2[k]} != {vals[k]}"
        assert round(bal(h, ROB)["escrow"] - b0["escrow"], 2) == 18.25
        fl = requests.get(f"{BASE}/fin/flow/dues/{ROB}/fixes", headers=h).json()
        print("fixes type", type(fl))
    finally:
        u = unlock(h, ROB, RWK)
        print("unlock", u.status_code, u.text[:200])
    assert u.status_code == 200
    r3, b3, bd3 = row(h, ROB, RWK), bal(h, ROB), board(h, RWK)
    assert r3["locked"] is False
    for k in F + ["rent_balance", "cm_balance", "loc_balance"]:
        assert r3[k] == r0[k], f"after unlock {k}: {r3[k]} != {r0[k]}"
    for k in ("escrow", "program_fee", "checking", "loan", "savings"):
        assert round(b3.get(k, 0), 2) == round(b0.get(k, 0), 2), f"balance {k} {b3.get(k)} != {b0.get(k)}"
    assert bd3["month_totals"]["rent_collected"] == bd0["month_totals"]["rent_collected"]
    assert money_regs() == m0


def test_unlock_not_locked_404(h):
    assert unlock(h, ROB, RWK).status_code == 404
