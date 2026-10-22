# Finance Report: Rent & case management dues (iter 175, rules updated iter 176: pay-as-you-earn — charged weeks = weeks with a verified paycheck by received date ET)
import os
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import math

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
MONTH = "2026-10"
ET = ZoneInfo("America/New_York")
DUSTIN = "bf5c9736-ad98-49d0-a828-4be093142b67"


def _sign(identifier, pin, group):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin, "group": group})
    assert r.status_code == 200, r.text
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810", "staff")


@pytest.fixture(scope="module")
def partner():
    return _sign("qa.partner@theexchangealliance.org", "123456", "partner")


@pytest.fixture(scope="module")
def dues(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH})
    assert r.status_code == 200, r.text
    return r.json()


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _fri(d):
    return d + timedelta(days=(4 - d.weekday()) % 7)


def _recv(p):
    # legacy imports use pay_period_end (mirrors flow.received_on)
    if p.get("legacy_import") and p.get("pay_period_end"):
        return _d(p["pay_period_end"])
    ts = p.get("self_reported_at") or p.get("created_at")
    try:
        return datetime.fromisoformat(ts).astimezone(ET).date()
    except (TypeError, ValueError):
        return _d(p.get("pay_period_end"))


def _paid_weeks(rid):
    out = defaultdict(lambda: {"rent": 0.0, "cm": 0.0})
    for p in db.fin_paychecks.find({"resident_id": rid, "status": "verified", "archived": {"$ne": True}}):
        d = _recv(p)
        if d:
            s = p.get("split") or {}
            out[_fri(d)]["rent"] += s.get("rent", 0) or 0
            out[_fri(d)]["cm"] += s.get("case_management", 0) or 0
    return out


def _all_weeks(rid):
    # iter 179 rule: every Friday-ending week from move-in through this week
    r = db.re_residents.find_one({"id": rid}, {"_id": 0})
    today = date.today()
    mi = _d(r.get("intake_date")) or _d(r.get("created_at")) or today
    until = min(today, _d(r.get("archived_at")) or today) if r.get("status") == "archived" else today
    out, f = [], _fri(mi)
    while f <= _fri(until):
        out.append(f)
        f += timedelta(days=7)
    return out


def _deferred(rid):
    ks = [d["kind"] for d in db.fin_dues_deferrals.find({"resident_id": rid}, {"_id": 0, "kind": 1})]
    return ks.count("rent"), ks.count("cm")


def _expected(rid):
    pw = _paid_weeks(rid)
    return len(_all_weeks(rid)), sum(v["rent"] for v in pw.values()), sum(v["cm"] for v in pw.values())


class TestDuesAccess:
    def test_partner_forbidden(self, partner):
        assert partner.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH}).status_code == 403

    def test_partner_forbidden_resident(self, partner, dues):
        rid = dues["residents"][0]["id"]
        assert partner.get(f"{BASE_URL}/api/fin/flow/dues/{rid}").status_code == 403

    @pytest.mark.parametrize("m", ["abc", "2026-13", "2026"])
    def test_bad_month(self, sa, m):
        assert sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": m}).status_code == 422

    def test_unknown_resident_404(self, sa):
        assert sa.get(f"{BASE_URL}/api/fin/flow/dues/nope-xyz").status_code == 404


class TestDuesShape:
    def test_structure(self, dues):
        assert set(dues["month_totals"]) >= {"rent_expected", "rent_collected", "cm_expected", "cm_collected"}
        assert set(dues["to_date"]) >= {"rent_collected", "landlord_paid", "owed_to_landlord", "cm_collected"}
        assert set(dues["counts"]) >= {"active", "rent_unpaid", "cm_unpaid"}
        assert dues["rates"] == {"rent": 175.0, "cm": 125.0}

    def test_active_only_and_counts(self, dues):
        active = db.re_residents.count_documents({"status": "active"})
        assert dues["counts"]["active"] == len(dues["residents"]) == active
        assert all(x["status"] == "active" for x in dues["residents"])
        assert dues["counts"]["rent_unpaid"] == sum(1 for x in dues["residents"] if x["rent_weeks_behind"] >= 1)
        assert dues["counts"]["cm_unpaid"] == sum(1 for x in dues["residents"] if x["cm_weeks_behind"] >= 1)

    def test_sorted_most_behind(self, dues):
        # iter 180: sorted by line_of_credit desc
        tot = [x["line_of_credit"] for x in dues["residents"]]
        assert tot == sorted(tot, reverse=True)

    def test_owed_to_landlord(self, dues):
        t = dues["to_date"]
        assert round(t["rent_collected"] - t["landlord_paid"], 2) == t["owed_to_landlord"]

    def test_month_expected_multiple_of_rates(self, dues):
        m = dues["month_totals"]
        assert m["rent_expected"] % 175 == 0 and m["cm_expected"] % 125 == 0
        assert (m["rent_expected"] + m["rent_deferred"]) / 175 == (m["cm_expected"] + m["cm_deferred"]) / 125

    def test_month_switch_changes(self, sa, dues):
        r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-09"})
        assert r.status_code == 200
        assert r.json()["counts"] == dues["counts"]  # to-date counts independent of month


class TestDuesMath:
    def test_per_resident_math(self, dues):
        checked = 0
        for x in dues["residents"][:2] + dues["residents"][-2:]:
            # iter 180: invoice-first; paid = settled + pending (see test_fin_dues_invoices.py for allocation)
            n = len(_all_weeks(x["id"]))
            dr, dc = _deferred(x["id"])
            ro, co = (n - dr) * 175, (n - dc) * 125
            assert x["weeks"] == n, x
            assert x["rent_owed"] == ro
            assert x["cm_owed"] == co
            rent, cm = x["rent_paid"] + x["rent_pending"], x["cm_paid"] + x["cm_pending"]
            assert abs(x["rent_behind"] - max(ro - rent, 0)) < 0.01
            assert x["rent_weeks_behind"] == math.ceil(round(max(ro - rent, 0) / 175, 4))
            assert abs(x["cm_behind"] - max(co - cm, 0)) < 0.01
            assert x["cm_weeks_behind"] == math.ceil(round(max(co - cm, 0) / 125, 4))
            checked += 1
        assert checked >= 2

    def test_resident_weekly_running_balance(self, sa, dues):
        for x in dues["residents"][:2] + dues["residents"][-1:]:
            r = sa.get(f"{BASE_URL}/api/fin/flow/dues/{x['id']}")
            assert r.status_code == 200
            d = r.json()
            assert d["rent_behind"] == x["rent_behind"] and d["cm_behind"] == x["cm_behind"]
            rows = d["weeks_detail"]
            assert sum(1 for w in rows if w["due"]) == d["weeks"]
            assert rows == sorted(rows, key=lambda w: w["week_ending"], reverse=True)
            last = rows[0]
            assert abs(last["rent_balance"] - (d["rent_owed"] - d["rent_paid"] - d["rent_pending"])) < 0.01
            assert abs(last["cm_balance"] - (d["cm_owed"] - d["cm_paid"] - d["cm_pending"])) < 0.01
            if last["rent_balance"] >= 0:
                assert abs(last["rent_balance"] - d["rent_behind"]) < 0.01
            for w in rows:
                assert date.fromisoformat(w["week_ending"]).weekday() == 4


class TestEveryWeekRule:
    # iter 179: rent/cm charged every week from move-in regardless of paycheck (replaces old pay-as-you-earn tests)
    def test_dustin_every_week_due(self, sa):
        d = sa.get(f"{BASE_URL}/api/fin/flow/dues/{DUSTIN}").json()
        due = {w["week_ending"] for w in d["weeks_detail"] if w["due"]}
        assert due == {w.isoformat() for w in _all_weeks(DUSTIN)}
        assert d["weeks"] == d["weeks_in_program"] == len(due)
        assert d["rent_paid"] == 526.74 and d["cm_paid"] == 400.0  # iter 180 invoice-first

    def test_counts_any_shortfall(self, dues):
        assert dues["counts"]["rent_unpaid"] == sum(1 for x in dues["residents"] if x["rent_behind"] > 0)
        assert dues["counts"]["cm_unpaid"] == sum(1 for x in dues["residents"] if x["cm_behind"] > 0)

    def test_month_expected_equals_all_weeks(self, dues):
        f, t = date(2026, 10, 1), date(2026, 10, 31)
        n = sum(1 for r in db.re_residents.find({}, {"_id": 0, "id": 1}) for w in _all_weeks(r["id"]) if f <= w <= t)
        m = dues["month_totals"]
        assert m["rent_expected"] + m["rent_deferred"] == n * 175
        assert m["cm_expected"] + m["cm_deferred"] == n * 125

    def test_all_residents_detail_consistent(self, sa, dues):
        for x in dues["residents"]:
            d = sa.get(f"{BASE_URL}/api/fin/flow/dues/{x['id']}").json()
            assert sum(1 for w in d["weeks_detail"] if w["due"]) == d["weeks"] == x["weeks"]
            assert d["line_of_credit"] == x["line_of_credit"]
