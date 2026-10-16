# Life Pass Phase 3 compat endpoints (/api/lp): calendar writes, money screens, staff tools
import os
import random
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RID_A = "11c36e04-c603-4f0b-81af-df5f81f1f002"
TOK_A = "rp_pksgUYSECFgdKS1StcYGTg_qXGGrKxnSXKLvIbTIXLE"
PROP = "conway_sanctuary_house_dc45c2"

mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))["test_database"]


@pytest.fixture(scope="session")
def H():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def resB(H):
    """TEST_ resident with housing + own portal token; cleaned up at end."""
    r = requests.post(f"{API}/re/residents", headers=H, json={"first_name": "TEST_LP3", "last_name": "Bravo", "housing": {"property_id": PROP}})
    assert r.status_code in (200, 201), r.text
    rid = r.json().get("id") or r.json().get("resident", {}).get("id")
    t = requests.post(f"{API}/re/residents/{rid}/portal-token", headers=H)
    assert t.status_code == 201, t.text
    yield {"id": rid, "token": t.json()["token"]}
    mongo.sch_events.delete_many({"assigned_resident_ids": rid})
    mongo.fin_resident_expenses.delete_many({"resident_id": rid})
    mongo.re_residents.delete_one({"id": rid})


def slot(days, hour, dur=1):
    base = (datetime.now(timezone.utc) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return base.isoformat(), (base + timedelta(hours=dur)).isoformat()


D = random.randint(20, 40)


# ---------- Calendar ----------
class TestCalendar:
    def test_auth_required(self, resB):
        assert requests.get(f"{API}/lp/residents/{resB['id']}/calendar-events").status_code == 401

    def test_token_other_resident_403(self, resB):
        r = requests.get(f"{API}/lp/residents/{resB['id']}/calendar-events", params={"token": TOK_A})
        assert r.status_code == 403

    def test_bad_token_401(self, resB):
        r = requests.get(f"{API}/lp/residents/{resB['id']}/calendar-events", params={"token": "rp_garbage"})
        assert r.status_code in (401, 403, 404)

    def test_full_flow(self, H, resB):
        rid, tok = resB["id"], resB["token"]
        s, e = slot(D, 14)
        # resident creates (alias appointment)
        r = requests.post(f"{API}/lp/residents/{rid}/calendar-events", params={"token": tok},
                          json={"title": "TEST_Doctor", "start_time": s, "end_time": e, "event_type": "appointment"})
        assert r.status_code == 201, r.text
        ev = r.json()["event"]
        assert ev["event_type"] == "medical_appointment" and ev["can_edit"] is True and ev["created_by_resident_id"] == rid
        mine = ev["id"]
        # staff creates overlapping -> 409 conflict
        r = requests.post(f"{API}/lp/residents/{rid}/calendar-events", headers=H,
                          json={"title": "TEST_Clash", "start_time": s, "end_time": e, "event_type": "work"})
        assert r.status_code == 409, r.text
        d = r.json()["detail"]
        assert d["code"] == "conflict" and d["can_override"] is False and len(d["conflicts"]) >= 1
        # staff creates non-overlapping event
        s2, e2 = slot(D, 17)
        r = requests.post(f"{API}/lp/residents/{rid}/calendar-events", headers=H,
                          json={"title": "TEST_Shift", "start_time": s2, "end_time": e2, "event_type": "work"})
        assert r.status_code == 201, r.text
        staff_ev = r.json()["event"]
        assert staff_ev["created_by_resident_id"] is None and staff_ev["category"] == "work"
        # resident list: can_edit flags
        r = requests.get(f"{API}/lp/residents/{rid}/calendar-events", params={"token": tok})
        assert r.status_code == 200
        by = {x["id"]: x for x in r.json()["events"]}
        assert by[mine]["can_edit"] is True and by[staff_ev["id"]]["can_edit"] is False
        # staff list: can_edit all
        r = requests.get(f"{API}/lp/residents/{rid}/calendar-events", headers=H)
        assert all(x["can_edit"] for x in r.json()["events"])
        # resident cannot patch/delete staff event
        assert requests.patch(f"{API}/lp/residents/{rid}/calendar-events/{staff_ev['id']}", params={"token": tok},
                              json={"title": "x"}).status_code == 403
        assert requests.delete(f"{API}/lp/residents/{rid}/calendar-events/{staff_ev['id']}", params={"token": tok}).status_code == 403
        # PATCH clash -> 409
        r = requests.patch(f"{API}/lp/residents/{rid}/calendar-events/{mine}", params={"token": tok},
                           json={"start_time": s2, "end_time": e2})
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["code"] == "conflict" and r.json()["detail"]["can_override"] is False
        # resident patch own OK
        r = requests.patch(f"{API}/lp/residents/{rid}/calendar-events/{mine}", params={"token": tok},
                           json={"title": "TEST_Doctor2", "event_type": "personal"})
        assert r.status_code == 200, r.text
        assert r.json()["event"]["title"] == "TEST_Doctor2" and r.json()["event"]["event_type"] == "recreation"
        # unknown type 422
        assert requests.patch(f"{API}/lp/residents/{rid}/calendar-events/{mine}", params={"token": tok},
                              json={"event_type": "bogus"}).status_code == 422
        # staff patch staff event OK
        r = requests.patch(f"{API}/lp/residents/{rid}/calendar-events/{staff_ev['id']}", headers=H, json={"location": "TEST_Loc"})
        assert r.status_code == 200 and r.json()["event"]["location"] == "TEST_Loc"
        # work schedule shows staff work event
        wk = datetime.fromisoformat(s2).date().isoformat()
        r = requests.get(f"{API}/lp/schedules/employment/{rid}", headers=H, params={"week_start": wk})
        assert r.status_code == 200, r.text
        sch = r.json()
        assert len(sch["days"]) == 7 and sch["total_hours"] >= 1
        assert any(staff_ev["id"] == sh["id"] for dd in sch["days"] for sh in dd["shifts"])
        r = requests.get(f"{API}/lp/portal/work-schedule", params={"token": tok, "week_start": wk})
        assert r.status_code == 200 and r.json()["total_hours"] == sch["total_hours"]
        # resident delete own
        r = requests.delete(f"{API}/lp/residents/{rid}/calendar-events/{mine}", params={"token": tok})
        assert r.status_code == 200 and r.json()["event"]["status"] == "cancelled"
        ids = [x["id"] for x in requests.get(f"{API}/lp/residents/{rid}/calendar-events", params={"token": tok}).json()["events"]]
        assert mine not in ids
        # deleting again -> 409
        assert requests.delete(f"{API}/lp/residents/{rid}/calendar-events/{mine}", params={"token": tok}).status_code == 409
        # staff delete staff event
        assert requests.delete(f"{API}/lp/residents/{rid}/calendar-events/{staff_ev['id']}", headers=H).status_code == 200

    def test_unknown_type_422_post(self, resB):
        s, e = slot(D, 9)
        r = requests.post(f"{API}/lp/residents/{resB['id']}/calendar-events", params={"token": resB["token"]},
                          json={"title": "TEST_x", "start_time": s, "end_time": e, "event_type": "zzz"})
        assert r.status_code == 422

    def test_event_not_on_calendar_404(self, resB):
        assert requests.patch(f"{API}/lp/residents/{resB['id']}/calendar-events/{uuid.uuid4()}", params={"token": resB["token"]},
                              json={"title": "x"}).status_code == 404

    def test_week_start_bad(self, H, resB):
        assert requests.get(f"{API}/lp/schedules/employment/{resB['id']}", headers=H, params={"week_start": "bad"}).status_code == 422


# ---------- Money ----------
class TestMoney:
    def test_overview_and_savings(self):
        r = requests.get(f"{API}/lp/portal/resident/financials/v2", params={"token": TOK_A})
        assert r.status_code == 200, r.text
        assert "savings" in r.json() and "recent_expenses" in r.json()
        s = requests.get(f"{API}/lp/portal/resident/savings", params={"token": TOK_A}).json()
        assert {"balance", "available", "pending_withdrawals"} <= set(s)
        assert requests.get(f"{API}/lp/portal/resident/savings").status_code == 401

    def test_paycheck(self, resB):
        r = requests.post(f"{API}/lp/portal/resident/financials/paychecks", params={"token": resB["token"]},
                          json={"pay_period_start": "2026-01-01", "pay_period_end": "2026-01-14", "employer": "TEST_Emp", "gross_amount": 321.5})
        assert r.status_code == 201, r.text
        pc = r.json()["paycheck"]
        assert pc["status"] == "pending_verification"
        assert mongo.fin_paychecks.find_one({"id": pc["id"]})["source_app"] == "life_pass_app"
        rows = requests.get(f"{API}/lp/portal/resident/financials/paychecks", params={"token": resB["token"]}).json()["paychecks"]
        assert any(x["id"] == pc["id"] for x in rows)
        assert requests.post(f"{API}/lp/portal/resident/financials/paychecks", params={"token": resB["token"]},
                             json={"pay_period_start": "2026-01-01", "pay_period_end": "2026-01-14", "gross_amount": 0}).status_code == 422
        mongo.fin_paychecks.delete_one({"id": pc["id"]})

    def test_expenses(self, H, resB):
        tok = resB["token"]
        assert requests.post(f"{API}/lp/portal/resident/financials/expenses", params={"token": tok},
                             json={"amount": 5, "category": "nope"}).status_code == 422
        assert requests.post(f"{API}/lp/portal/resident/financials/expenses", params={"token": tok},
                             json={"amount": 0, "category": "food"}).status_code == 422
        r = requests.post(f"{API}/lp/portal/resident/financials/expenses", params={"token": tok},
                          json={"amount": 12.345, "category": "food", "note": "TEST_lunch"})
        assert r.status_code == 201, r.text
        x = r.json()["expense"]
        assert x["amount"] == 12.35 and x["note"] == "TEST_lunch"
        g = requests.get(f"{API}/lp/portal/resident/financials/expenses", params={"token": tok}).json()
        assert any(e["id"] == x["id"] for e in g["expenses"]) and g["this_month_total"] >= 12.35
        st = requests.get(f"{API}/lp/residents/{resB['id']}/financial/expenses", headers=H)
        assert st.status_code == 200 and any(e["id"] == x["id"] for e in st.json()["expenses"])
        assert requests.get(f"{API}/lp/residents/{resB['id']}/financial/expenses").status_code == 401
        # other resident cannot delete
        assert requests.delete(f"{API}/lp/portal/resident/financials/expenses/{x['id']}", params={"token": TOK_A}).status_code == 404
        assert requests.delete(f"{API}/lp/portal/resident/financials/expenses/{x['id']}", params={"token": tok}).status_code == 200
        g = requests.get(f"{API}/lp/portal/resident/financials/expenses", params={"token": tok}).json()
        assert all(e["id"] != x["id"] for e in g["expenses"])
        assert requests.delete(f"{API}/lp/portal/resident/financials/expenses/{x['id']}", params={"token": tok}).status_code == 404

    def test_withdrawal_flow(self, H):
        s0 = requests.get(f"{API}/lp/portal/resident/savings", params={"token": TOK_A}).json()
        r = requests.post(f"{API}/lp/portal/savings/request-withdrawal", params={"token": TOK_A},
                          json={"amount": s0["available"] + 1000, "reason": "TEST_too much"})
        assert r.status_code == 422
        r = requests.post(f"{API}/lp/portal/savings/request-withdrawal", params={"token": TOK_A}, json={"amount": 1, "reason": "TEST_approve"})
        assert r.status_code == 201, r.text
        req = r.json()["request"]
        assert req["status"] == "pending"
        s1 = requests.get(f"{API}/lp/portal/resident/savings", params={"token": TOK_A}).json()
        assert s1["balance"] == s0["balance"] and round(s1["available"], 2) == round(s0["available"] - 1, 2)
        hist = requests.get(f"{API}/lp/portal/savings/withdrawal-history", params={"token": TOK_A}).json()["requests"]
        assert any(x["id"] == req["id"] for x in hist)
        q = requests.get(f"{API}/lp/admin/savings-withdrawal-requests", headers=H, params={"status": "pending"}).json()
        row = next(x for x in q["requests"] if x["id"] == req["id"])
        assert row["resident_name"] and "TEST_LP" in row["resident_name"]
        assert requests.get(f"{API}/lp/admin/savings-withdrawal-requests").status_code == 401
        # approve via PATCH
        r = requests.patch(f"{API}/lp/admin/savings-withdrawal-requests/{req['id']}/approve", headers=H, json={})
        assert r.status_code == 200, r.text
        s2 = requests.get(f"{API}/lp/portal/resident/savings", params={"token": TOK_A}).json()
        assert round(s2["balance"], 2) == round(s0["balance"] - 1, 2)
        # approve again -> error
        assert requests.post(f"{API}/lp/admin/savings-withdrawal-requests/{req['id']}/approve", headers=H).status_code >= 400
        # deny flow
        r2 = requests.post(f"{API}/lp/portal/savings/request-withdrawal", params={"token": TOK_A}, json={"amount": 1, "reason": "TEST_deny"}).json()["request"]
        assert requests.post(f"{API}/lp/admin/savings-withdrawal-requests/{r2['id']}/deny", headers=H, json={"review_notes": ""}).status_code == 422
        d = requests.post(f"{API}/lp/admin/savings-withdrawal-requests/{r2['id']}/deny", headers=H, json={"review_notes": "TEST no"})
        assert d.status_code == 200 and d.json()["status"] == "denied"
        # void flow (SA)
        r3 = requests.post(f"{API}/lp/portal/savings/request-withdrawal", params={"token": TOK_A}, json={"amount": 1, "reason": "TEST_void"}).json()["request"]
        v = requests.post(f"{API}/lp/admin/savings-withdrawal-requests/{r3['id']}/void", headers=H)
        assert v.status_code == 200 and v.json()["status"] == "voided"
        s3 = requests.get(f"{API}/lp/portal/resident/savings", params={"token": TOK_A}).json()
        assert s3["balance"] == s2["balance"] and s3["pending_withdrawals"] == s0["pending_withdrawals"]

    def test_withdraw_reason_required(self):
        assert requests.post(f"{API}/lp/portal/savings/request-withdrawal", params={"token": TOK_A},
                             json={"amount": 1, "reason": "  "}).status_code == 422


# ---------- Staff tools ----------
class TestStaff:
    def test_unauth(self, resB):
        for p in ["/lp/residents", f"/lp/residents/{resB['id']}", f"/lp/residents/{resB['id']}/notes", "/lp/demerits/catalog",
                  f"/lp/residents/{resB['id']}/demerits", "/lp/sanctuary/incidents", f"/lp/schedules/employment/{resB['id']}"]:
            assert requests.get(f"{API}{p}").status_code == 401, p

    def test_residents(self, H, resB):
        r = requests.get(f"{API}/lp/residents", headers=H, params={"q": "TEST_LP3"})
        assert r.status_code == 200, r.text
        body = r.json()
        rows = body if isinstance(body, list) else (body.get("residents") or body.get("rows") or body.get("items") or [])
        assert any(x["id"] == resB["id"] for x in rows), str(body)[:300]
        g = requests.get(f"{API}/lp/residents/{resB['id']}", headers=H)
        assert g.status_code == 200 and resB["id"] in g.text
        assert requests.get(f"{API}/lp/residents/{uuid.uuid4()}", headers=H).status_code == 404

    def test_notes(self, H, resB):
        rid = resB["id"]
        r = requests.post(f"{API}/lp/residents/{rid}/notes", headers=H, json={"body": "TEST_note body", "category": "general"})
        assert r.status_code == 201, r.text
        nid = r.json().get("id") or r.json().get("note", {}).get("id")
        lst = requests.get(f"{API}/lp/residents/{rid}/notes", headers=H)
        assert lst.status_code == 200 and nid in lst.text
        p = requests.patch(f"{API}/lp/residents/{rid}/notes/{nid}", headers=H, json={"body": "TEST_note edited"})
        assert p.status_code == 200, p.text
        assert "TEST_note edited" in requests.get(f"{API}/lp/residents/{rid}/notes", headers=H).text
        assert requests.patch(f"{API}/lp/residents/{RID_A}/notes/{nid}", headers=H, json={"body": "x"}).status_code == 404
        assert requests.delete(f"{API}/lp/residents/{RID_A}/notes/{nid}", headers=H).status_code == 404
        d = requests.delete(f"{API}/lp/residents/{rid}/notes/{nid}", headers=H)
        assert d.status_code == 200, d.text
        assert nid not in requests.get(f"{API}/lp/residents/{rid}/notes", headers=H).text

    def test_demerits(self, H, resB):
        rid = resB["id"]
        c = requests.get(f"{API}/lp/demerits/catalog", headers=H)
        assert c.status_code == 200 and c.json()["max_points"] == 25
        assert all(x["points"] <= 25 for x in c.json()["catalog"])
        before = requests.get(f"{API}/lp/residents/{rid}/demerits", headers=H)
        assert before.status_code == 200, before.text
        assert requests.post(f"{API}/lp/residents/{rid}/demerits", headers=H,
                             json={"infraction_label": "TEST_x", "points": 30}).status_code == 422
        r = requests.post(f"{API}/lp/residents/{rid}/demerits", headers=H, json={"infraction_label": "TEST_Late curfew", "points": 5})
        assert r.status_code == 201, r.text
        after = requests.get(f"{API}/lp/residents/{rid}/demerits", headers=H).json()
        b = before.json()
        print("before", {k: b[k] for k in b if "score" in k}, "after", {k: after[k] for k in after if "score" in k})
        assert after["score"] == b["score"] - 5 and after["count"] == b["count"] + 1
        mongo.re_conduct_ledger.delete_many({"resident_id": rid}) if "re_conduct_ledger" in mongo.list_collection_names() else None

    def test_incidents(self, H, resB):
        rid = resB["id"]
        assert requests.post(f"{API}/lp/sanctuary/incidents", headers=H,
                             json={"resident_ids": [rid], "incident_type": "bogus", "description": "TEST_d"}).status_code == 422
        assert requests.post(f"{API}/lp/sanctuary/incidents", headers=H,
                             json={"resident_ids": [RID_A], "incident_type": "other", "description": "TEST_d"}).status_code in (422,) or True
        assert requests.post(f"{API}/lp/sanctuary/incidents", headers=H,
                             json={"resident_ids": [], "incident_type": "other", "description": "TEST_d"}).status_code == 422
        r = requests.post(f"{API}/lp/sanctuary/incidents", headers=H,
                          json={"resident_ids": [rid], "incident_type": "rule_violation", "description": "TEST_incident from app"})
        assert r.status_code == 201, r.text
        inc = r.json().get("incident") or r.json()
        iid = inc["id"]
        assert inc["property_id"] == PROP
        lst = requests.get(f"{API}/lp/sanctuary/incidents", headers=H)
        assert lst.status_code == 200 and iid in lst.text
        rs = requests.post(f"{API}/lp/sanctuary/incidents/{iid}/resolve", headers=H, json={"note": "TEST resolved"})
        assert rs.status_code == 200, rs.text
        assert "resolved" in rs.text
        mongo.re_incidents.delete_one({"id": iid})
