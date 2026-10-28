# Ledger-only week board from the Oct 1, 2026 cutover + Old board vs ledger difference report — iteration 254
import os
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ENV = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
ENV = {k: v.strip('"') for k, v in ENV.items()}
DB = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
AMBER = "1cfca123-2931-4e58-aa8c-b5077754e48f"
TINA = "9423e474-7a2c-4974-a78d-39e6d84e2e75"
NOINV = "fc1cb169-600e-4e6c-81be-ff4899cac3d8"  # Jeffrey Duane Childers: active, no invoice lines
ANDREW = ("073dc3c9-1f35-4593-82c6-c030ea0b349d", "andrew.m@theexchangealliance.com")  # staff (non-SA)


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return s


@pytest.fixture(scope="module")
def staff():
    t = jwt.encode({"sub": ANDREW[0], "email": ANDREW[1], "type": "access", "iat": int(datetime.now(timezone.utc).timestamp()),
                    "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, ENV["JWT_SECRET"], algorithm=ENV.get("JWT_ALGO", "HS256"))
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {t}"})
    return s


def board(s, rid):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}")
    assert r.status_code == 200, r.text[:300]
    return r.json()


def week(s, rid, wk):
    return next((w for w in board(s, rid)["weeks_detail"] if w["week_ending"] == wk), None)


def posted():
    return DB.fin_ledger_diff.find_one({"resident_id": AMBER, "week": "2026-10-16"}) is not None


# Amber Furr: ledger weeks
def test_amber_oct16(sa):
    w = week(sa, AMBER, "2026-10-16")
    assert w["ledger"] is True
    if posted():
        assert w["rent_paid"] == 175 and w["cm_paid"] == 125 and w["hold_rent"] == 0 and w["hold_cm"] == 0
    else:
        assert (w["rent_paid"], w["cm_paid"], w["rent_pending"], w["cm_pending"], w["paycheck_logged"]) == (0, 0, 0, 0, 0)
        assert w["hold_rent"] == 175 and w["hold_cm"] == 125 and w["invoices"] == [] and not w["awaiting"]


def test_amber_oct23_and_oct02(sa):
    d = board(sa, AMBER)
    w = {x["week_ending"]: x for x in d["weeks_detail"]}
    a = w["2026-10-23"]
    assert (a["rent_paid"], a["cm_paid"], a["cash_in_hand"]) == (235.55, 250, 287.45)
    assert a["paychecks_went"] and all(abs(p["unplaced"]) < 0.005 for p in a["paychecks_went"])
    assert a["paychecks_went"][0]["parts"] == {"Cash in Hand": 287.45, "Case management": 250.0, "Rent": 235.55}
    assert w["2026-10-02"]["cm_paid"] == 125 and w["2026-10-02"]["ledger"] is True
    pre = w["2026-09-25"]
    assert pre["ledger"] is False and pre["source"] == "statement"


# Tina Mills: invoice-backed pay pending employer
def test_tina_oct16_pending(sa):
    w = week(sa, TINA, "2026-10-16")
    assert w["ledger"] is True
    assert (w["rent_paid"], w["rent_pending"], w["cm_paid"], w["cm_pending"], w["paycheck_logged"]) == (0, 175, 0, 125, 0)
    assert w["paychecks_went"] and w["paychecks_went"][0]["pending"] is True


# Board loads never write fin_transactions
def test_board_loads_write_nothing(sa):
    res = [x["resident_id"] if "resident_id" in x else x.get("id") for x in sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"}).json()["residents"]][:3]
    before = (DB.fin_transactions.count_documents({}), DB.fin_ledger_diff.count_documents({}))
    for rid in [AMBER, TINA, NOINV] + [r for r in res if r]:
        board(sa, rid)
    assert sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"}).status_code == 200
    sa.get(f"{BASE_URL}/api/fin/ledger-diff")
    after = (DB.fin_transactions.count_documents({}), DB.fin_ledger_diff.count_documents({}))
    assert before == after, (before, after)


# Typed fixes blocked on ledger weeks
def test_adjust_blocked(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{AMBER}/fix", json={"action": "adjust", "week": "2026-10-16", "field": "rent_paid", "target": 175, "note": "QA guard test"})
    assert r.status_code == 422 and "From Oct 1, 2026 the week board reads only the ledger" in r.json()["detail"], r.text


def test_move_blocked(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{AMBER}/fix", json={"action": "move", "source_week": "2026-10-23", "target_week": "2026-10-16", "rent": 50, "note": "QA guard test"})
    assert r.status_code == 422 and "reads only the ledger" in r.json()["detail"], r.text
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{AMBER}/fix", json={"action": "move", "source_week": "2026-09-25", "target_week": "2026-10-02", "rent": 50, "note": "QA guard test"})
    assert r.status_code == 422 and "reads only the ledger" in r.json()["detail"], r.text


def test_adjust_pre_cutover_preview_allowed(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{AMBER}/fix", json={"action": "adjust", "week": "2026-09-25", "field": "rent_paid", "target": 0, "note": "QA guard test", "preview": True})
    print(r.status_code, r.text[:300])
    assert "reads only the ledger" not in r.text


# Difference report
def test_diff_report_sa(sa):
    r = sa.get(f"{BASE_URL}/api/fin/ledger-diff")
    assert r.status_code == 200
    d = r.json()
    print("open", d["open"], d["open_rent_gap"], d["open_cm_gap"], "rows", len(d["rows"]))
    assert d["cutover"] == "2026-10-01" and d["open"] > 0
    row = next((x for x in d["rows"] if x["resident_id"] == AMBER and x["week"] == "2026-10-16"), None)
    if posted():  # a decided 'post' row must stay visible as Posted (currently it vanishes once old == ledger)
        assert row is not None and row["decision"]["decision"] == "post", "posted row missing from report"
        return
    assert row["old_rent"] == 175 and row["old_cm"] == 125 and row["new_rent"] == 0 and row["new_cm"] == 0
    for k in ("old_rent", "old_cm", "new_rent", "new_cm", "rent_gap", "cm_gap", "resident", "decision"):
        assert k in d["rows"][0]


def test_diff_report_staff_403(staff):
    assert staff.get(f"{BASE_URL}/api/fin/ledger-diff").status_code == 403
    r = staff.post(f"{BASE_URL}/api/fin/ledger-diff/decide", json={"rows": [{"resident_id": AMBER, "week": "2026-10-16"}], "decision": "post", "note": "QA staff test", "confirm": False})
    assert r.status_code == 403


def test_decide_validation(sa):
    body = {"rows": [{"resident_id": AMBER, "week": "2026-10-16"}], "decision": "post", "confirm": False}
    assert sa.post(f"{BASE_URL}/api/fin/ledger-diff/decide", json={**body, "note": "ab"}).status_code == 422
    assert sa.post(f"{BASE_URL}/api/fin/ledger-diff/decide", json={**body, "note": "QA preview test", "decision": "maybe"}).status_code == 422


def test_decide_preview(sa):
    before = DB.fin_transactions.count_documents({})
    r = sa.post(f"{BASE_URL}/api/fin/ledger-diff/decide", json={"rows": [{"resident_id": AMBER, "week": "2026-10-16"}], "decision": "post", "note": "QA preview test", "confirm": False})
    assert r.status_code == 200
    d = r.json()
    if posted():
        assert d["rows"] == 0
    else:
        assert d == {"preview": True, "rows": 1, "rent": 175.0, "cm": 125.0}
    assert DB.fin_transactions.count_documents({}) == before


# Void/counter drops the money out of the week immediately
def test_paycheck_void_drops_out(sa):
    wk = "2026-10-30"
    b = week(sa, NOINV, wk) or {"rent_paid": 0, "cm_paid": 0, "rent_pending": 0, "cm_pending": 0, "paycheck_logged": 0}
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": NOINV, "pay_period_start": "2026-10-25", "pay_period_end": "2026-10-31", "gross_amount": 300,
                                                       "split": {"case_management": 125, "rent": 175}})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    print("created paycheck", pid, r.json().get("status"))
    try:
        if r.json().get("status") != "verified":
            v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/verify")
            assert v.status_code == 200, v.text
        m = week(sa, NOINV, wk)
        print("mid", m["rent_paid"], m["cm_paid"], m["paycheck_logged"], m["paychecks_went"])
        # SA-logged employer paycheck with vendor check not received -> funding pending_employer -> shows as pending, not logged
        assert round(m["rent_paid"] + m["rent_pending"] - b["rent_paid"] - b.get("rent_pending", 0), 2) == 175
        assert round(m["cm_paid"] + m["cm_pending"] - b["cm_paid"] - b.get("cm_pending", 0), 2) == 125
        assert any(p["paycheck_id"] == pid for p in m["paychecks_went"])
    finally:
        vr = sa.post(f"{BASE_URL}/api/fin/paychecks/{pid}/void-posted", json={"notes": "QA cleanup test"})
        if vr.status_code != 200:
            vr = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/void", json={"notes": "QA cleanup test"})
        print("void", vr.status_code, vr.text[:200])
    a = week(sa, NOINV, wk) or {"rent_paid": 0, "cm_paid": 0, "rent_pending": 0, "cm_pending": 0, "paycheck_logged": 0, "paychecks_went": []}
    k = ("rent_paid", "cm_paid", "rent_pending", "cm_pending", "paycheck_logged")
    assert tuple(a[x] for x in k) == tuple(b.get(x, 0) for x in k)
    assert not any(p["paycheck_id"] == pid for p in a.get("paychecks_went", []))


# Regression
def test_problems_unchanged_by_loads(sa):
    def counts():
        d = sa.get(f"{BASE_URL}/api/problems").json()
        items = d.get("problems", d) if isinstance(d, dict) else d
        return {c: sum(1 for p in items if p.get("code") == c) for c in ("waterfall_break", "invoice_overpaid")}
    c1 = counts()
    board(sa, AMBER)
    board(sa, TINA)
    sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"})
    print(c1)
    assert counts() == c1


def test_undo_selflog_preview(sa):
    r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TINA}/undo-selflog/preview", json={"week": "2026-10-02", "paycheck_id": "8f60c207-1e2d-4e12-8368-5b4af2ec1b1d"})
    print(r.status_code, r.text[:200])
    assert r.status_code in (200, 409) and "detail" in r.json() or r.status_code == 200


def test_board_month(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"})
    assert r.status_code == 200 and len(r.json()["residents"]) > 0
