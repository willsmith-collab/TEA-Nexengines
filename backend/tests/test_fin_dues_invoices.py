# Finance Report dues — iter 180: invoice-first payment, pending vs settled, old-site overrides, LOC = unpaid weeks + loan ledger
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
DUSTIN = "bf5c9736-ad98-49d0-a828-4be093142b67"
ET = ZoneInfo("America/New_York")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def dustin(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues/{DUSTIN}")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def oct_dues(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"})
    assert r.status_code == 200, r.text
    return r.json()


def _wk(d, iso):
    return next(w for w in d["weeks_detail"] if w["week_ending"] == iso)


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _fri(d):
    return d + timedelta(days=(4 - d.weekday()) % 7)


# --- Dustin vs the old site ---
class TestDustin:
    def test_totals(self, dustin):
        d = dustin
        assert d["weeks"] == 14 and d["move_in"] == "2026-07-24"
        assert d["cm_paid"] == 400.0 and d["cm_pending"] == 725.0
        assert d["rent_paid"] == 526.74 and d["rent_pending"] == 875.0
        assert d["rent_deferred"] == 525 and d["cm_deferred"] == 375
        assert d["other_credit"] == -52.6
        assert d["line_of_credit"] == 720.66
        assert round(d["rent_behind"] + d["cm_behind"] + d["other_credit"], 2) == d["line_of_credit"]

    @pytest.mark.parametrize("wk", ["2026-07-24", "2026-07-31", "2026-08-07"])
    def test_old_site_zero_weeks_deferred(self, dustin, wk):
        w = _wk(dustin, wk)
        assert w["rent_deferred"] is True and w["cm_deferred"] is True

    def test_sep4_split(self, dustin):
        w = _wk(dustin, "2026-09-04")
        assert w["cm_paid"] == 25 and w["cm_pending"] == 100 and w["rent_paid"] == 164.24 and w["rent_pending"] == 0
        assert w["source"] == "invoice" and len(w["invoices"]) == 3

    def test_aug28(self, dustin):
        w = _wk(dustin, "2026-08-28")
        assert w["cm_paid"] == 125 and w["rent_paid"] == 12.5

    @pytest.mark.parametrize("wk", ["2026-08-14", "2026-08-21"])
    def test_unpaid_weeks(self, dustin, wk):
        w = _wk(dustin, wk)
        assert w["source"] is None and w["invoices"] == [] and not w["rent_deferred"]

    def test_row_fields_and_pending_invoice(self, dustin):
        for w in dustin["weeks_detail"]:
            assert {"source", "invoices", "rent_pending", "cm_pending", "override"} <= set(w)
        w = _wk(dustin, "2026-10-23")
        assert w["invoices"] == [{"number": "3D979F5B", "amount": 498.25, "settled": False}]
        assert w["rent_pending"] == 175 and w["cm_pending"] == 125


# --- Independent recompute of the invoice-first rules from Mongo ---
def _recv(p):
    if p.get("legacy_import") and p.get("pay_period_end"):
        return _d(p["pay_period_end"])
    ts = p.get("self_reported_at") or p.get("created_at")
    try:
        return datetime.fromisoformat(ts).astimezone(ET).date()
    except (TypeError, ValueError):
        return _d(p.get("pay_period_end"))


def _expect(rid):
    out = defaultdict(lambda: {"rent": 0.0, "cm": 0.0, "rent_pending": 0.0, "cm_pending": 0.0, "source": None})
    lines = list(db.fin_invoice_lines.find({"resident_id": rid}, {"_id": 0}))
    invs = {i["id"]: i for i in db.fin_invoices.find({"id": {"$in": [x["invoice_id"] for x in lines]}, "flow": "receivable", "voided": {"$ne": True}, "status": {"$ne": "voided"}}, {"_id": 0})}
    groups, worked = defaultdict(list), []
    for x in lines:
        i = invs.get(x["invoice_id"])
        end = i and (_d(i.get("period_end")) or _d(i.get("invoice_date")))
        if end:
            worked.append((_d(i.get("period_start")) or end, end))
            groups[_fri(end + timedelta(days=7))].append((x.get("line_pay") or 0, i["status"] == "paid"))
    for w, items in groups.items():
        v, need = out[w], {"cm": 125.0, "rent": 175.0}
        v["source"] = "invoice"
        for amt, done in sorted(items, key=lambda z: -z[0]):
            for k in ("cm", "rent"):
                t = min(amt, need[k])
                need[k] -= t
                amt -= t
                v[k if done else f"{k}_pending"] += t
    for p in db.fin_paychecks.find({"resident_id": rid, "status": "verified", "archived": {"$ne": True}}, {"_id": 0}):
        pe, d = _d(p.get("pay_period_end")), _recv(p)
        if pe and any(a <= pe <= b for a, b in worked):
            continue
        if d and out[_fri(d)]["source"] in (None, "paycheck"):
            out[_fri(d)]["source"] = "paycheck"
            out[_fri(d)]["rent"] += (p.get("split") or {}).get("rent", 0) or 0
            out[_fri(d)]["cm"] += (p.get("split") or {}).get("case_management", 0) or 0
    for o in db.resident_weekly_column_overrides.find({"resident_id": rid, "deleted_at": None, "column": {"$in": ["rent_collected", "cm_collected"]}, "value": {"$gt": 0}}, {"_id": 0}):
        y, n = o["iso_week"].split("-W")
        k = "rent" if o["column"] == "rent_collected" else "cm"
        out[date.fromisocalendar(int(y), int(n), 5)][k] = o["value"]
        out[date.fromisocalendar(int(y), int(n), 5)][f"{k}_pending"] = 0.0
    return out


class TestRecompute:
    def test_week_rows_match_rules(self, sa, oct_dues):
        rids = [DUSTIN] + [x["id"] for x in oct_dues["residents"][:6]]
        # include residents with positive overrides
        rids += list({o["resident_id"] for o in db.resident_weekly_column_overrides.find({"deleted_at": None, "value": {"$gt": 0}, "column": {"$in": ["rent_collected", "cm_collected"]}}, {"_id": 0, "resident_id": 1})})[:3]
        for rid in set(rids):
            r = sa.get(f"{BASE_URL}/api/fin/flow/dues/{rid}")
            if r.status_code == 404:
                continue
            d, exp = r.json(), _expect(rid)
            for w in d["weeks_detail"]:
                e = exp.get(date.fromisoformat(w["week_ending"]))
                if not e:
                    assert w["rent_paid"] == w["cm_paid"] == w["rent_pending"] == w["cm_pending"] == 0, (rid, w)
                    continue
                for k in ("rent", "cm", "rent_pending", "cm_pending"):
                    api = w[k if "pending" in k else f"{k}_paid"]
                    assert abs(api - e[k]) < 0.01, (rid, w["week_ending"], k, api, e[k])

    def test_no_paycheck_in_invoice_week(self, sa):
        for w in sa.get(f"{BASE_URL}/api/fin/flow/dues/{DUSTIN}").json()["weeks_detail"]:
            assert w["source"] in (None, "invoice", "paycheck")
            if w["source"] == "paycheck":
                assert w["invoices"] == []

    def test_invoice_alloc_caps(self, oct_dues, sa):
        for x in oct_dues["residents"][:10]:
            for w in sa.get(f"{BASE_URL}/api/fin/flow/dues/{x['id']}").json()["weeks_detail"]:
                if w["source"] == "invoice" and not w["override"]:
                    assert w["rent_paid"] + w["rent_pending"] <= 175.001 and w["cm_paid"] + w["cm_pending"] <= 125.001
                    # CM is filled before rent
                    if w["rent_paid"] + w["rent_pending"] > 0:
                        assert abs(w["cm_paid"] + w["cm_pending"] - 125) < 0.01


# --- Migration ---
class TestMigration:
    def test_marker(self):
        m = db.sys_migrations.find_one({"key": "dues_overrides_as_deferrals_v1"})
        assert m and m["imported"] == 169

    def test_deferrals_from_zero_overrides(self):
        assert db.fin_dues_deferrals.count_documents({"source": "old_site_override"}) == 169
        for o in db.resident_weekly_column_overrides.find({"deleted_at": None, "column": {"$in": ["rent_collected", "cm_collected"]}, "value": 0}, {"_id": 0}).limit(40):
            y, n = o["iso_week"].split("-W")
            wk = date.fromisocalendar(int(y), int(n), 5).isoformat()
            k = "rent" if o["column"] == "rent_collected" else "cm"
            assert db.fin_dues_deferrals.find_one({"resident_id": o["resident_id"], "week": wk, "kind": k}), o


# --- List endpoint ---
class TestList:
    def test_month_totals_pending(self, oct_dues):
        m = oct_dues["month_totals"]
        assert {"rent_pending", "cm_pending"} <= set(m)
        assert m["rent_pending"] >= 0 and m["cm_pending"] >= 0

    def test_sorted_by_loc(self, oct_dues):
        loc = [x["line_of_credit"] for x in oct_dues["residents"]]
        assert loc == sorted(loc, reverse=True)

    def test_landlord(self, oct_dues):
        t = oct_dues["to_date"]
        assert t["owed_to_landlord"] == round(t["rent_collected"] - t["landlord_paid"], 2)
        assert abs(t["owed_to_landlord"] - 17145.10) < 1

    def test_dustin_in_list_matches_detail(self, oct_dues, dustin):
        x = next(x for x in oct_dues["residents"] if x["id"] == DUSTIN)
        for k in ("line_of_credit", "rent_paid", "rent_pending", "cm_paid", "cm_pending", "other_credit"):
            assert x[k] == dustin[k], k


# --- Defer toggle on an invoice-era resident (undo restored) ---
class TestDefer:
    def test_defer_unpaid_week_and_undo(self, sa, dustin):
        wk = "2026-08-14"
        a = sa.post(f"{BASE_URL}/api/fin/flow/dues/{DUSTIN}/defer", json={"week": wk, "kind": "rent", "deferred": True})
        try:
            assert a.status_code == 200, a.text
            a = a.json()
            assert a["rent_deferred"] == dustin["rent_deferred"] + 175
            assert round(a["line_of_credit"], 2) == round(dustin["line_of_credit"] - 175, 2)
            assert _wk(a, wk)["rent_deferred"] is True
        finally:
            u = sa.post(f"{BASE_URL}/api/fin/flow/dues/{DUSTIN}/defer", json={"week": wk, "kind": "rent", "deferred": False})
        assert u.status_code == 200 and u.json()["line_of_credit"] == dustin["line_of_credit"]
        assert db.fin_dues_deferrals.count_documents({"resident_id": DUSTIN, "week": wk}) == 0
