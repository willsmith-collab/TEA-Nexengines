# Finance Report dues — iter 179: charge every week from move-in, Line of Credit, leadership deferrals (defer_dues perm)
import os
import uuid
from datetime import date, datetime, timedelta, timezone

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
MONTH = "2026-10"
TEST_EMAIL = "test_dues_staff@theexchangealliance.org"
TEST_PIN = "135791"


def _sign(identifier, pin, group="staff"):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin, "group": group})
    assert r.status_code == 200, r.text
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


def _fri(d):
    return d + timedelta(days=(4 - d.weekday()) % 7)


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _weeks(r):
    today = date.today()
    mi = _d(r.get("intake_date")) or _d(r.get("created_at")) or today
    out, f = [], _fri(mi)
    while f <= _fri(today):
        out.append(f)
        f += timedelta(days=7)
    return out


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff_user():
    uid = str(uuid.uuid4())
    db.users.delete_many({"email": TEST_EMAIL})
    db.users.insert_one({"id": uid, "email": TEST_EMAIL, "name": "TEST Dues Staff", "role": "staff", "staff_permissions": ["case_manager"],
                         "pin_hash": bcrypt.hashpw(TEST_PIN.encode(), bcrypt.gensalt()).decode(), "created_at": datetime.now(timezone.utc).isoformat(),
                         "must_change_password": False})
    yield uid
    db.users.delete_many({"email": TEST_EMAIL})
    db.sys_roles.delete_many({"title": {"$regex": "^TEST_"}})


@pytest.fixture(scope="module")
def dues(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def cleanup_deferrals():
    before = {(d["resident_id"], d["week"], d["kind"]) for d in db.fin_dues_deferrals.find({}, {"_id": 0})}
    yield
    for d in list(db.fin_dues_deferrals.find({}, {"_id": 0})):
        if (d["resident_id"], d["week"], d["kind"]) not in before:
            db.fin_dues_deferrals.delete_one({"resident_id": d["resident_id"], "week": d["week"], "kind": d["kind"]})


class TestEveryWeek:
    def test_weeks_every_friday_from_move_in(self, dues):
        res = {r["id"]: r for r in db.re_residents.find({"status": "active"}, {"_id": 0})}
        dfr = {}
        for d in db.fin_dues_deferrals.find({}, {"_id": 0}):
            dfr.setdefault(d["resident_id"], []).append(d["kind"])
        for x in dues["residents"]:
            n = len(_weeks(res[x["id"]]))
            assert x["weeks"] == n, (x["name"], x["weeks"], n)
            dr = dfr.get(x["id"], []).count("rent")
            dc = dfr.get(x["id"], []).count("cm")
            assert x["rent_owed"] == (n - dr) * 175
            assert x["cm_owed"] == (n - dc) * 125
            assert abs(x["line_of_credit"] - (x["rent_behind"] + x["cm_behind"] + x["other_credit"])) < 0.01  # iter 180 adds loan ledger

    def test_top_level_loc_and_month_totals(self, dues):
        assert abs(dues["line_of_credit"] - sum(x["line_of_credit"] for x in dues["residents"])) < 0.02
        assert {"rent_deferred", "cm_deferred"} <= set(dues["month_totals"])

    def test_owed_to_landlord_unchanged(self, dues):
        t = dues["to_date"]  # iter 180: settled rent from invoice-first model
        assert t["owed_to_landlord"] == round(t["rent_collected"] - t["landlord_paid"], 2)

    def test_month_expected_every_week(self, dues):
        f, t = date(2026, 10, 1), date(2026, 10, 31)
        today = date.today()
        n = 0
        for r in db.re_residents.find({}, {"_id": 0}):
            ws = _weeks(r)
            if r.get("status") == "archived":
                until = min(today, _d(r.get("archived_at")) or today)
                ws = [w for w in ws if w <= _fri(until)]
            n += sum(1 for w in ws if f <= w <= t)
        m = dues["month_totals"]
        assert m["rent_expected"] + m["rent_deferred"] == n * 175
        assert m["cm_expected"] + m["cm_deferred"] == n * 125


class TestDetail:
    def test_weeks_detail_flags_and_nopay_weeks_increase(self, sa, dues):
        found_nopay = False
        for x in dues["residents"][:5]:
            d = sa.get(f"{BASE_URL}/api/fin/flow/dues/{x['id']}").json()
            rows = d["weeks_detail"][::-1]
            pr = pc = 0.0
            for w in rows:
                assert {"paycheck", "rent_deferred", "cm_deferred", "due"} <= set(w)
                if w["due"] and not w["paycheck"]:
                    found_nopay = True
                    exp_r = pr + (0 if w["rent_deferred"] else 175)
                    exp_c = pc + (0 if w["cm_deferred"] else 125)
                    assert abs(w["rent_balance"] - exp_r) < 0.01 and abs(w["cm_balance"] - exp_c) < 0.01
                pr, pc = w["rent_balance"], w["cm_balance"]
            assert sum(1 for w in rows if w["due"]) == d["weeks"] == x["weeks"]
        assert found_nopay


class TestDefer:
    def _pick(self, sa, dues):
        x = dues["residents"][0]
        d = sa.get(f"{BASE_URL}/api/fin/flow/dues/{x['id']}").json()
        w = next(w for w in d["weeks_detail"] if w["due"] and not w["rent_deferred"] and not w["cm_deferred"])
        return x["id"], w["week_ending"], d

    def test_defer_and_undo_rent_and_cm(self, sa, dues):
        rid, wk, before = self._pick(sa, dues)
        tot0 = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH}).json()
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk, "kind": "rent", "deferred": True})
        assert r.status_code == 200, r.text
        a = r.json()
        assert a["rent_owed"] == before["rent_owed"] - 175 and a["rent_deferred"] == before["rent_deferred"] + 175
        assert next(w for w in a["weeks_detail"] if w["week_ending"] == wk)["rent_deferred"] is True
        assert a["line_of_credit"] <= before["line_of_credit"]
        # idempotent
        assert sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk, "kind": "rent", "deferred": True}).json()["rent_owed"] == a["rent_owed"]
        b = sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk, "kind": "cm", "deferred": True}).json()
        assert b["cm_owed"] == before["cm_owed"] - 125 and b["cm_deferred"] == before["cm_deferred"] + 125
        tot1 = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH}).json()
        if before["rent_behind"] >= 175 and before["cm_behind"] >= 125:
            assert abs(b["line_of_credit"] - (before["line_of_credit"] - 300)) < 0.01
            assert abs(tot1["line_of_credit"] - (tot0["line_of_credit"] - 300)) < 0.02
        if wk.startswith(MONTH):
            assert tot1["month_totals"]["rent_deferred"] == tot0["month_totals"]["rent_deferred"] + 175
            assert tot1["month_totals"]["rent_expected"] == tot0["month_totals"]["rent_expected"] - 175
        # undo
        for k in ("rent", "cm"):
            u = sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk, "kind": k, "deferred": False})
            assert u.status_code == 200
        u = u.json()
        assert u["rent_owed"] == before["rent_owed"] and u["cm_owed"] == before["cm_owed"] and u["line_of_credit"] == before["line_of_credit"]
        assert db.fin_dues_deferrals.count_documents({"resident_id": rid, "week": wk}) == 0

    def test_non_friday_422(self, sa, dues):
        rid = dues["residents"][0]["id"]
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": "2026-10-14", "kind": "rent", "deferred": True})
        assert r.status_code == 422

    def test_week_outside_stay_404(self, sa, dues):
        rid = dues["residents"][0]["id"]
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": "2020-01-03", "kind": "rent", "deferred": True})
        assert r.status_code == 404
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": "2030-01-04", "kind": "rent", "deferred": True})
        assert r.status_code == 404

    def test_bad_kind_and_bad_date(self, sa, dues):
        rid = dues["residents"][0]["id"]
        assert sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": "2026-10-16", "kind": "loan", "deferred": True}).status_code == 422
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": "notadate", "kind": "rent", "deferred": True})
        assert r.status_code in (400, 422), f"invalid date gives {r.status_code}"


class TestPermission:
    def test_catalog_has_defer_dues(self, sa):
        r = sa.get(f"{BASE_URL}/api/roles")
        assert r.status_code == 200
        assert "defer_dues" in r.json()["catalog"]["staff"]

    def test_staff_without_perm_403(self, staff_user, dues):
        s = _sign(TEST_EMAIL, TEST_PIN)
        rid = dues["residents"][0]["id"]
        assert s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH}).status_code == 403
        assert s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}").status_code == 403
        assert s.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": "2026-10-16", "kind": "rent", "deferred": True}).status_code == 403

    def test_staff_with_perm_direct(self, staff_user, dues):
        db.users.update_one({"id": staff_user}, {"$set": {"staff_permissions": ["case_manager", "defer_dues"]}})
        try:
            s = _sign(TEST_EMAIL, TEST_PIN)
            assert s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH}).status_code == 200
            rid = dues["residents"][0]["id"]
            d = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}").json()
            wk = next(w["week_ending"] for w in d["weeks_detail"] if w["due"] and not w["cm_deferred"])
            r = s.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk, "kind": "cm", "deferred": True})
            assert r.status_code == 200
            doc = db.fin_dues_deferrals.find_one({"resident_id": rid, "week": wk, "kind": "cm"}, {"_id": 0})
            assert doc and doc["by"]["id"] == staff_user
            assert s.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk, "kind": "cm", "deferred": False}).status_code == 200
        finally:
            db.users.update_one({"id": staff_user}, {"$set": {"staff_permissions": ["case_manager"]}})

    def test_staff_with_perm_via_role(self, sa, staff_user):
        r = sa.post(f"{BASE_URL}/api/roles", json={"title": "TEST_Dues Leader", "audience": "staff", "permissions": ["defer_dues"]})
        assert r.status_code == 201, r.text
        role_id = r.json()["id"]
        try:
            db.users.update_one({"id": staff_user}, {"$set": {"role_id": role_id}})
            s = _sign(TEST_EMAIL, TEST_PIN)
            assert s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": MONTH}).status_code == 200
        finally:
            db.users.update_one({"id": staff_user}, {"$unset": {"role_id": ""}})
            sa.delete(f"{BASE_URL}/api/roles/{role_id}")
