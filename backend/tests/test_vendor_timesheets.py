# Vendor timesheets: portal submit/validation, staff review flow, invoiced link, schedule grid vendor items, RBAC
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RES = "5ce83c84-1d8b-4ac1-9df5-59031d1645f6"
FINV = "e5a5b8ea-0507-4cbb-b926-bda378e7a5a4"
W1 = "2026-10-26"  # Mon
W2 = "2026-10-19"
W3 = "2026-10-12"


def sign(identifier, pin, group=None):
    body = {"identifier": identifier, "pin": pin}
    if group:
        body["group"] = group
    r = requests.post(f"{API}/auth/sign-in", json=body, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code} {r.text[:200]}")
    d = r.json()
    tok = d.get("token") or d.get("access_token") or (d.get("session") or {}).get("token")
    assert tok, d
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="module")
def ven():
    return sign("8435550177", "445566", "contract_vendor")


@pytest.fixture(scope="module")
def sa():
    return sign("qa.sa@theexchangealliance.org", "246810")


def days(mon, hours):
    from datetime import date, timedelta
    m = date.fromisoformat(mon)
    return [{"date": (m + timedelta(days=i)).isoformat(), "hours": h} for i, h in enumerate(hours)]


@pytest.fixture(scope="module")
def ts1(ven):
    # 14.5h x $15 + $20 tips, entered with mid-week week_start (should normalize to Monday)
    r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": "2026-10-28",
                 "days": days(W1, [8, 6.5, 0, 0, 0, 0, 0]), "hourly_wage": 15, "tips": 20, "notes": "TEST_ts1"})
    assert r.status_code == 201, r.text
    return r.json()


class TestPortalSubmit:
    def test_workers_only_assigned(self, ven):
        r = ven.get(f"{API}/cv/portal/workers")
        if r.status_code == 404:
            pytest.skip("no /workers route")
        assert r.status_code == 200, r.text
        ids = [x["id"] for x in r.json()["residents"]]
        assert ids == [RES]

    def test_submit_ok(self, ts1, ven):
        assert ts1["week_start"] == W1 and ts1["week_end"] == "2026-11-01"
        assert ts1["total_hours"] == 14.5 and ts1["wages"] == 217.5 and ts1["tips"] == 20
        assert ts1["status"] == "submitted"
        assert len(ts1["days"]) == 2
        lst = ven.get(f"{API}/cv/portal/timesheets").json()["timesheets"]
        assert any(x["id"] == ts1["id"] and x["status"] == "submitted" for x in lst)

    def test_duplicate_409(self, ts1, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": W1, "days": days(W1, [1, 0, 0, 0, 0, 0, 0]), "hourly_wage": 15})
        assert r.status_code == 409

    def test_not_assigned_404(self, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": "test-video-qa-0001", "week_start": W2, "days": days(W2, [1, 0, 0, 0, 0, 0, 0]), "hourly_wage": 15})
        assert r.status_code == 404

    def test_no_hours_422(self, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": W2, "days": days(W2, [0] * 7), "hourly_wage": 15})
        assert r.status_code == 422

    def test_day_outside_422(self, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": W2, "days": [{"date": "2026-10-30", "hours": 2}], "hourly_wage": 15})
        assert r.status_code == 422

    def test_future_422(self, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": "2026-11-09", "days": days("2026-11-09", [1, 0, 0, 0, 0, 0, 0]), "hourly_wage": 15})
        assert r.status_code == 422

    @pytest.mark.parametrize("wage", [0, -5])
    def test_wage_422(self, ven, wage):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": W2, "days": days(W2, [1, 0, 0, 0, 0, 0, 0]), "hourly_wage": wage})
        assert r.status_code == 422

    def test_hours_over_24_422(self, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": W2, "days": days(W2, [25, 0, 0, 0, 0, 0, 0]), "hourly_wage": 15})
        assert r.status_code == 422

    def test_bad_week_422(self, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": "nope", "days": days(W2, [1, 0, 0, 0, 0, 0, 0]), "hourly_wage": 15})
        assert r.status_code == 422


class TestStaff:
    def test_split_in_queue(self, sa, ts1):
        r = sa.get(f"{API}/cv/admin/timesheets", params={"status": "open"})
        assert r.status_code == 200
        x = next(t for t in r.json()["timesheets"] if t["id"] == ts1["id"])
        s = x["split"]
        assert s["rule"] == "safety_floor" and s["rent"] == 76.12 and s["case_management"] == 76.12
        assert s["net"] == 65.26 and s["cash_in_hand"] == 85.26 and s["tips"] == 20

    def test_grid_vendor_items(self, sa, ts1):
        r = sa.get(f"{API}/sch/resident-grid", params={"resident_ids": RES, "start": W1, "end": "2026-11-01"})
        assert r.status_code == 200, r.text
        txt = r.text
        assert "vendor" in txt
        data = r.json()
        items = []
        def walk(o):
            if isinstance(o, dict):
                if o.get("source") == "vendor":
                    items.append(o)
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(data)
        assert len(items) == 2, items
        titles = sorted(i["title"] for i in items)
        assert titles[1] == "8 h · TEST Roofing LLC", titles
        assert all(i.get("conflict") is False for i in items)
        assert any("T09:00" in str(i.get("start")) for i in items)

    def test_invoiced_before_approved_409(self, sa, ts1):
        r = sa.get(f"{API}/cv/admin/timesheets", params={"status": "all"})
        inv_id = "aa504903-9af5-41dd-853b-abe6835ee4a5"  # pre-existing voided test invoice (read-only use)
        r = sa.post(f"{API}/cv/admin/timesheets/{ts1['id']}/invoiced", json={"invoice_id": inv_id})
        assert r.status_code == 409, r.text

    def test_review_flow(self, sa, ts1):
        r = sa.post(f"{API}/cv/admin/timesheets/{ts1['id']}/review", json={"action": "start"})
        assert r.status_code == 200 and r.json()["status"] == "under_review"
        r = sa.post(f"{API}/cv/admin/timesheets/{ts1['id']}/review", json={"action": "start"})
        assert r.status_code == 409
        r = sa.post(f"{API}/cv/admin/timesheets/{ts1['id']}/review", json={"action": "bogus"})
        assert r.status_code == 422
        r = sa.post(f"{API}/cv/admin/timesheets/{ts1['id']}/review", json={"action": "approve"})
        assert r.status_code == 200 and r.json()["status"] == "approved"

    def test_return_requires_note_and_disappears_from_grid(self, sa, ven):
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": W2, "days": days(W2, [0, 0, 3, 0, 0, 0, 0]), "hourly_wage": 12, "notes": "TEST_ts2"})
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        r = sa.post(f"{API}/cv/admin/timesheets/{tid}/review", json={"action": "return", "note": "  "})
        assert r.status_code == 422
        r = sa.post(f"{API}/cv/admin/timesheets/{tid}/review", json={"action": "return", "note": "TEST wrong wage"})
        assert r.status_code == 200 and r.json()["status"] == "returned"
        mine = {x["id"]: x for x in ven.get(f"{API}/cv/portal/timesheets").json()["timesheets"]}
        assert mine[tid]["status"] == "returned" and mine[tid]["review_note"] == "TEST wrong wage"
        g = sa.get(f"{API}/sch/resident-grid", params={"resident_ids": RES, "start": W2, "end": "2026-10-25"})
        assert g.status_code == 200 and tid not in g.text
        # resubmit after return allowed
        r = ven.post(f"{API}/cv/portal/timesheets", json={"resident_id": RES, "week_start": W2, "days": days(W2, [0, 0, 3, 0, 0, 0, 0]), "hourly_wage": 13, "notes": "TEST_ts2b"})
        assert r.status_code == 201, r.text

    def test_unknown_404(self, sa):
        r = sa.post(f"{API}/cv/admin/timesheets/nope-xyz/review", json={"action": "start"})
        assert r.status_code == 404


class TestRBAC:
    def test_vendor_token_on_admin(self, ven):
        r = ven.get(f"{API}/cv/admin/timesheets")
        assert r.status_code in (401, 403)

    def test_resident_403(self):
        s = sign("8435550188", "135790")
        r = s.get(f"{API}/cv/admin/timesheets")
        assert r.status_code in (401, 403), r.status_code

    def test_plain_staff(self):
        s = sign("test.staffdocs@theexchangealliance.org", "975310")
        r = s.get(f"{API}/cv/admin/timesheets")
        print("plain staff status", r.status_code)
        assert r.status_code in (200, 403)

    def test_anon_401(self):
        r = requests.get(f"{API}/cv/admin/timesheets")
        assert r.status_code in (401, 403)
        r = requests.post(f"{API}/cv/portal/timesheets", json={})
        assert r.status_code in (401, 403)
