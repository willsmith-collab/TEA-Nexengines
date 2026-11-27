# Pay timing per resident (Nov 2026): residents list fields, PATCH pay-timing, paycheck/invoice wrong-week blocks
import os
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "0e9e9d5b-91cc-4368-bbed-c13d31f062bf"  # Adam Watts (no invoices this week); timing reset to null at end
ANGELIA = "a4195c8f-68e3-4dc6-924d-c19a6caef538"
VENDOR = "574f972e-16c9-41cf-a60d-efda276f95e5"  # real vendor, TEST- draft invoices deleted after


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("auth failed")
    d = r.json()
    ss.headers.update({"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"})
    yield ss
    ss.patch(f"{BASE_URL}/api/fin/residents/{RID}/pay-timing", json={"timing": None})


@pytest.fixture(scope="module")
def mdb():
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")
    return MongoClient(env["MONGO_URL"])[env["DB_NAME"]]


def _timing(s, t):
    r = s.patch(f"{BASE_URL}/api/fin/residents/{RID}/pay-timing", json={"timing": t})
    assert r.status_code == 200, r.text
    assert r.json()["pay_timing"] == t


def _row(s, rid, week_start=None):
    q = f"&week_start={week_start}" if week_start else ""
    d = s.get(f"{BASE_URL}/api/fin/residents?status=active{q}").json()
    return d, next(x for x in d["residents"] if x["id"] == rid)


def _pc(gross=99999.0, **kw):
    return {"resident_id": RID, "pay_period_start": "2026-11-21", "pay_period_end": "2026-11-27", "employer": "TEST_Employer",
            "gross_amount": gross, "source": "cash_payment", "split": {"loan": gross}, "notes": "TEST_ timing check", "entry": "paycheck_intake", **kw}


# residents list shape + week filtering
def test_residents_fields_and_week_filter(s):
    d, a = _row(s, ANGELIA)
    we, ws = d["week"]["end"], d["week"]["start"]
    for r in d["residents"]:
        assert r["pay_timing"] in (None, "this_week", "next_week")
        assert isinstance(r["wrong_week"], list) and isinstance(r["next_invoices"], list)
        for i in r["week_invoices"]:
            assert ws <= i["pay_date"] <= we
    assert len({i["invoice_id"] for i in a["week_invoices"]}) == 1, a["week_invoices"]
    for rb in a["reconciled_by"]:
        assert rb["paycheck_id"]


def test_past_week_filter(s):
    d, a = _row(s, ANGELIA, "2026-11-14")
    for r in d["residents"]:
        for i in r["week_invoices"]:
            assert "2026-11-14" <= i["pay_date"] <= "2026-11-20"


# PATCH pay-timing
def test_patch_timing_persist_and_invalid(s):
    _timing(s, "next_week")
    assert _row(s, RID)[1]["pay_timing"] == "next_week"
    _timing(s, "this_week")
    assert _row(s, RID)[1]["pay_timing"] == "this_week"
    r = s.patch(f"{BASE_URL}/api/fin/residents/{RID}/pay-timing", json={"timing": "monthly"})
    assert r.status_code == 422
    _timing(s, None)
    assert _row(s, RID)[1]["pay_timing"] is None
    assert s.patch(f"{BASE_URL}/api/fin/residents/nope-xyz/pay-timing", json={"timing": None}).status_code == 404


# paycheck block (manual/cash)
def test_paycheck_next_week_blocked(s):
    _timing(s, "next_week")
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc())
    assert r.status_code == 409, r.text
    assert "Dec 4" in r.json()["detail"]


def test_paycheck_next_week_for_week_passes_timing(s):
    _timing(s, "next_week")
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(for_week="2026-12-04"))
    # timing check passes -> fails later on line-of-credit payback check (nothing written)
    assert r.status_code != 409 or "has to count toward" not in r.text, r.text
    assert r.status_code == 422, r.text
    assert "Line of credit" in r.text


def test_paycheck_this_week_future_blocked(s):
    _timing(s, "this_week")
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(for_week="2026-12-04"))
    assert r.status_code == 409, r.text
    assert "Nov 27" in r.json()["detail"]


def test_paycheck_past_week_not_blocked(s):
    _timing(s, "next_week")
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(pay_period_start="2026-11-07", pay_period_end="2026-11-13"))
    assert "has to count toward" not in r.text, r.text
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(for_week="2026-11-20"))
    assert "has to count toward" not in r.text, r.text


def test_paycheck_legacy_nocash_not_blocked(s):
    _timing(s, "next_week")
    for kw in ({"legacy_backfill": True}, {"no_cash": True}):
        r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(**kw))
        assert "has to count toward" not in r.text, (kw, r.text)


# invoice auto pay_week_override
def _mk_inv(s, period_end, created):
    r = s.post(f"{BASE_URL}/api/fin/invoices", json={"vendor_id": VENDOR, "resident_ids": [RID], "invoice_number": f"TEST-{uuid.uuid4().hex[:6]}",
                                                    "invoice_date": period_end, "period_start": "2026-11-14", "period_end": period_end})
    assert r.status_code == 201, r.text
    created.append(r.json()["id"])
    return r.json()


@pytest.fixture(scope="module")
def created(s):
    ids = []
    yield ids
    for i in ids:
        s.delete(f"{BASE_URL}/api/fin/invoices/{i}")


def test_invoice_override_next_week(s, created):
    _timing(s, "next_week")
    inv = _mk_inv(s, "2026-11-20", created)  # rule -> Nov 27, want Dec 4
    assert inv.get("pay_week_override") == "2026-12-04", inv
    assert any(h.get("action") == "pay_week_moved" for h in inv.get("history", []))


def test_invoice_override_this_week(s, created):
    _timing(s, "this_week")
    inv = _mk_inv(s, "2026-11-27", created)  # rule -> Dec 4, want Nov 27
    assert inv.get("pay_week_override") == "2026-11-27", inv
    inv2 = _mk_inv(s, "2026-11-21", created)  # rule -> Nov 27 already right
    assert not inv2.get("pay_week_override"), inv2


def test_invoice_no_timing_no_override(s, created):
    _timing(s, None)
    inv = _mk_inv(s, "2026-11-27", created)
    assert not inv.get("pay_week_override")


# wrong_week + paychecks-owed block (line resident linked directly in DB on a TEST draft invoice)
def test_wrong_week_and_owed_block(s, created, mdb):
    _timing(s, None)
    inv = _mk_inv(s, "2026-11-20", created)  # pays Nov 27, created this week
    lid = f"TEST-line-{uuid.uuid4().hex[:8]}"
    mdb.fin_invoice_lines.insert_one({"id": lid, "invoice_id": inv["id"], "resident_id": RID, "line_pay": 40.0, "line_total": 40.0,
                                      "description": "TEST_ line", "created_at": inv["created_at"]})
    try:
        _timing(s, "next_week")  # now Nov 27 is wrong; should be Dec 4
        row = _row(s, RID)[1]
        ww = [w for w in row["wrong_week"] if w["invoice_id"] == inv["id"]]
        assert ww and ww[0]["pays"] == "2026-11-27" and ww[0]["should"] == "2026-12-04", row["wrong_week"]
        r = s.post(f"{BASE_URL}/api/fin/paychecks-owed/{lid}", json={"entry": "paycheck_intake"})
        assert r.status_code == 409, r.text
        assert "Dec 4" in r.json()["detail"]
        # next_invoices: fix by override in DB to Dec 4 -> it moves to next_invoices, wrong_week clears
        mdb.fin_invoices.update_one({"id": inv["id"]}, {"$set": {"pay_week_override": "2026-12-04"}})
        row = _row(s, RID)[1]
        assert not [w for w in row["wrong_week"] if w["invoice_id"] == inv["id"]]
        assert any(n["invoice_id"] == inv["id"] for n in row["next_invoices"]), row["next_invoices"]
        assert not any(n["invoice_id"] == inv["id"] for n in row["week_invoices"])
    finally:
        mdb.fin_invoice_lines.delete_one({"id": lid})
        assert mdb.fin_paychecks.count_documents({"source_info.line_id": lid}) == 0
