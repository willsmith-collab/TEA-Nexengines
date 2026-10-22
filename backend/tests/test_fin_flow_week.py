# Finance flow report — Week mode (iteration 177): months+weeks list, ?week= overview/category/attention/dues, effective dates, short type labels
import os
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
ET = ZoneInfo("America/New_York")
WEEK = "2026-10-16"
MONTH = "2026-10"
CATS = ["paychecks", "fees", "savings", "loans", "penalties", "accounts", "payouts", "archive"]
LONG_LABEL_HINTS = ("splits into", "intake", "bucket rows")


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


def _et(ts):
    try:
        return datetime.fromisoformat(ts).astimezone(ET).date()
    except (TypeError, ValueError):
        return date.fromisoformat(ts[:10])


def _fri(d):
    return d + timedelta(days=(4 - d.weekday()) % 7)


def _recv():
    return {p["id"]: _et(p.get("self_reported_at") or p["created_at"]) for p in db.fin_paychecks.find({}, {"_id": 0, "id": 1, "self_reported_at": 1, "created_at": 1})}


# ── period list ──
class TestPeriods:
    def test_months_and_weeks(self, sa):
        d = sa.get(f"{BASE_URL}/api/fin/flow/months").json()
        assert d["months"] and d["weeks"]
        ws = [date.fromisoformat(w) for w in d["weeks"]]
        assert all(w.weekday() == 4 for w in ws)
        assert all((b - a).days == 7 for a, b in zip(ws, ws[1:]))
        assert ws[-1] == _fri(date.today())
        assert WEEK in d["weeks"]

    @pytest.mark.parametrize("path", ["/api/fin/flow?week=2026-10-16", "/api/fin/flow/category/paychecks?week=2026-10-16",
                                      "/api/fin/flow/attention?week=2026-10-16", "/api/fin/flow/dues?week=2026-10-16"])
    def test_partner_403(self, partner, path):
        assert partner.get(f"{BASE_URL}{path}").status_code == 403

    @pytest.mark.parametrize("q", ["week=bad", "week=2026-13-01", "week=2026-10-32", ""])
    def test_bad_or_missing(self, sa, q):
        for p in ("/api/fin/flow", "/api/fin/flow/category/paychecks", "/api/fin/flow/attention", "/api/fin/flow/dues"):
            r = sa.get(f"{BASE_URL}{p}?{q}")
            assert r.status_code == 422, (p, q, r.status_code, r.text[:200])


# ── overview ──
class TestOverviewWeek:
    def test_shape(self, sa):
        d = sa.get(f"{BASE_URL}/api/fin/flow?week={WEEK}").json()
        assert d["kind"] == "week" and d["date_from"] == "2026-10-10" and d["date_to"] == "2026-10-16" and d["week"] == WEEK
        assert [c["key"] for c in d["categories"]] == CATS
        assert {"in", "out", "held", "loans_out"} <= set(d["summary"]) and {"in", "out", "held"} <= set(d["previous"])
        assert isinstance(d["attention"], int)

    @pytest.mark.parametrize("anyday", ["2026-10-10", "2026-10-12", "2026-10-15", "2026-10-16"])
    def test_any_day_maps_to_friday(self, sa, anyday):
        d = sa.get(f"{BASE_URL}/api/fin/flow?week={anyday}").json()
        assert d["date_to"] == WEEK and d["date_from"] == "2026-10-10"

    def test_previous_is_prior_week(self, sa):
        d = sa.get(f"{BASE_URL}/api/fin/flow?week={WEEK}").json()
        p = sa.get(f"{BASE_URL}/api/fin/flow?week=2026-10-09").json()
        assert d["previous"]["in"] == p["summary"]["in"] and d["previous"]["out"] == p["summary"]["out"]
        assert d["previous"]["held"] == p["summary"]["held"]

    def test_month_mode_still_works(self, sa):
        d = sa.get(f"{BASE_URL}/api/fin/flow?month={MONTH}").json()
        assert d["kind"] == "month" and d["date_from"] == "2026-10-01" and d["date_to"] == "2026-10-31" and d["week"] is None


# ── categories ──
class TestCategoryWeek:
    def test_rows_in_week_and_sums_match(self, sa):
        ov = sa.get(f"{BASE_URL}/api/fin/flow?week={WEEK}").json()
        for c in ov["categories"]:
            rows = sa.get(f"{BASE_URL}/api/fin/flow/category/{c['key']}?week={WEEK}").json()["transactions"]
            assert all("2026-10-10" <= x["effective_date"] <= WEEK for x in rows), c["key"]
            live = [x for x in rows if not x.get("voided") and not x.get("void_of")]
            ins = round(sum(x["amount"] for x in live if x["direction"] == "credit"), 2)
            outs = round(sum(x["amount"] for x in live if x["direction"] == "debit"), 2)
            assert (ins, outs, len(live)) == (c["in"], c["out"], c["count"]), c["key"]

    def test_paycheck_short_label_and_received_date(self, sa):
        rows = sa.get(f"{BASE_URL}/api/fin/flow/category/paychecks?week={WEEK}").json()["transactions"]
        assert rows, "expected paycheck rows in week 2026-10-16"
        recv = _recv()
        for x in rows:
            assert not any(h in x["type_label"].lower() for h in LONG_LABEL_HINTS), x["type_label"]
            if x["type"] == "paycheck_split":
                assert x["type_label"] == "Paycheck"
            if x.get("reference_id") in recv:
                assert x["effective_date"] == recv[x["reference_id"]].isoformat()

    def test_all_categories_short_labels(self, sa):
        for k in CATS:
            for x in sa.get(f"{BASE_URL}/api/fin/flow/category/{k}?month={MONTH}").json()["transactions"]:
                assert len(x["type_label"]) <= 20 and not any(h in x["type_label"].lower() for h in LONG_LABEL_HINTS), (k, x["type_label"])

    def test_weeks_sum_to_month(self, sa):
        """Rows from the weeks overlapping October, filtered to effective_date in October == month rows."""
        for k in ("paychecks", "fees", "savings"):
            m = sa.get(f"{BASE_URL}/api/fin/flow/category/{k}?month={MONTH}").json()["transactions"]
            ids_w, w = set(), _fri(date(2026, 10, 1))
            while w - timedelta(days=6) <= date(2026, 10, 31):
                for x in sa.get(f"{BASE_URL}/api/fin/flow/category/{k}?week={w.isoformat()}").json()["transactions"]:
                    if x["effective_date"].startswith(MONTH):
                        ids_w.add(x["id"])
                w += timedelta(days=7)
            assert ids_w == {x["id"] for x in m}, (k, len(ids_w), len(m))

    def test_independent_recompute_paychecks(self, sa):
        """Mongo recompute: all non-mirror payroll rows whose effective date (paycheck received ET / created ET) is in the week."""
        recv = _recv()
        exp = set()
        for t in db.fin_transactions.find({"excluded_from_balance": {"$ne": True}, "bucket": "payroll", "type": {"$not": {"$regex": "^archive_"}}}, {"_id": 0, "id": 1, "reference_id": 1, "created_at": 1}):
            d = recv.get(t.get("reference_id")) or _et(t["created_at"])
            if date(2026, 10, 10) <= d <= date(2026, 10, 16):
                exp.add(t["id"])
        got = {x["id"] for x in sa.get(f"{BASE_URL}/api/fin/flow/category/paychecks?week={WEEK}").json()["transactions"]}
        assert got == exp, f"missing={len(exp - got)} extra={len(got - exp)}"


# ── attention & dues ──
class TestAttentionDuesWeek:
    def test_attention_week(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/flow/attention?week={WEEK}")
        assert r.status_code == 200
        items = r.json()["items"]
        ov = sa.get(f"{BASE_URL}/api/fin/flow?week={WEEK}").json()
        assert len(items) == ov["attention"]

    def test_dues_week(self, sa):
        d = sa.get(f"{BASE_URL}/api/fin/flow/dues?week={WEEK}").json()
        assert d["week"] == WEEK and d["month"] is None
        # independent recompute of collected for that Friday
        rent = cm = 0.0
        for p in db.fin_paychecks.find({"status": "verified", "archived": {"$ne": True}}, {"_id": 0}):
            if _fri(_et(p.get("self_reported_at") or p["created_at"])) == date(2026, 10, 16):
                rent += (p.get("split") or {}).get("rent", 0) or 0
                cm += (p.get("split") or {}).get("case_management", 0) or 0
        assert d["month_totals"]["rent_collected"] == round(rent, 2)
        assert d["month_totals"]["cm_collected"] == round(cm, 2)
        assert d["month_totals"]["rent_expected"] % 175 == 0 and d["month_totals"]["cm_expected"] % 125 == 0

    def test_dues_weeks_sum_to_month(self, sa):
        m = sa.get(f"{BASE_URL}/api/fin/flow/dues?month={MONTH}").json()["month_totals"]
        tot = defaultdict(float)
        for w in ("2026-10-02", "2026-10-09", "2026-10-16", "2026-10-23", "2026-10-30"):
            for k, v in sa.get(f"{BASE_URL}/api/fin/flow/dues?week={w}").json()["month_totals"].items():
                tot[k] += v
        assert {k: round(v, 2) for k, v in tot.items()} == m


# ── no row may vanish: every live non-voided row must land in exactly one month (currently FAILS: legacy paycheck rows lost, iteration 177) ──
class TestNoRowsLost:
    def test_all_months_cover_every_payroll_row(self, sa):
        months = sa.get(f"{BASE_URL}/api/fin/flow/months").json()["months"]
        got = 0
        for m in months:
            got += next(c for c in sa.get(f"{BASE_URL}/api/fin/flow?month={m}").json()["categories"] if c["key"] == "paychecks")["count"]
        exp = db.fin_transactions.count_documents({"excluded_from_balance": {"$ne": True}, "bucket": "payroll", "voided": {"$ne": True}, "void_of": None,
                                                    "type": {"$not": {"$regex": "^archive_"}}})
        assert got == exp, f"{exp - got} payroll rows appear in no month"
