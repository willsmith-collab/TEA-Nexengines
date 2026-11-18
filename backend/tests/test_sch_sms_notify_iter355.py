# Iter 355: SMS Log card + heads-up texts from Communications board and Calendar (tasks/events)
# SAFETY: real SMS gateway in preview -> only TEST_ users with fake 555 numbers are members/assignees.
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

TAG = uuid.uuid4().hex[:6]
STAFF_A = {"id": f"TEST_smsA_{TAG}", "email": f"test.smsa.{TAG}@example.com", "name": "TEST_SmsA Staff", "role": "staff", "status": "active", "mobile_phone_number": "+18435550191"}
STAFF_B = {"id": f"TEST_smsB_{TAG}", "email": f"test.smsb.{TAG}@example.com", "name": "TEST_SmsB Staff", "role": "staff", "status": "active", "mobile_phone_number": "+18435550192"}
PARTNER = {"id": f"TEST_smsP_{TAG}", "first_name": "TEST_SmsP", "last_name": "Partner", "phone": "+18435550193", "status": "active", "is_test": True}
RES = {"id": f"TEST_smsR_{TAG}", "first_name": "TEST_SmsR", "last_name": "Resident", "status": "active",
       "mobile_phone_enc": "phi:" + Fernet(os.environ["HOH2_PHI_KEY"].encode()).encrypt(b"+18435550194").decode()}
CREATED = {"cards": [], "tasks": [], "events": []}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    s.me = r.json()["user"]
    return s


@pytest.fixture(scope="module", autouse=True)
def seed():
    db.users.insert_many([dict(STAFF_A), dict(STAFF_B)])
    db.par_partners.insert_one(dict(PARTNER))
    db.re_residents.insert_one(dict(RES))
    yield
    db.users.delete_many({"id": {"$in": [STAFF_A["id"], STAFF_B["id"]]}})
    db.par_partners.delete_one({"id": PARTNER["id"]})
    db.re_residents.delete_one({"id": RES["id"]})
    for cid in CREATED["cards"]:
        db.sch_comm_cards.delete_one({"id": cid})
        db.sch_comm_messages.delete_many({"card_id": cid})
        db.sch_comm_items.delete_many({"card_id": cid})
        db.sch_comm_reads.delete_many({"card_id": cid})
    for tid in CREATED["tasks"]:
        db.sch_tasks.delete_one({"id": tid})
    for eid in CREATED["events"]:
        db.sch_events.delete_many({"$or": [{"id": eid}, {"series_id": eid}]})


def rows_for(entity_id, expect, tries=90):
    # sms_engine spaces sends ~10s apart globally, so wait for the queue to drain
    rows = []
    for _ in range(tries):
        rows = list(db.sms_dispatch_audit.find({"related_entity.id": entity_id}, {"_id": 0}))
        if len(rows) >= expect:
            time.sleep(2)
            return list(db.sms_dispatch_audit.find({"related_entity.id": entity_id}, {"_id": 0}))
        time.sleep(2)
    return rows


# --- SMS Log card / access
class TestSmsLogCard:
    def test_cap_in_schema(self, sa):
        r = sa.get(f"{BASE_URL}/api/admin/nex-os/schema")
        assert r.status_code == 200, r.text
        txt = r.text
        assert "cap_sms_log" in txt and '"sms_log"' in txt

    def test_log_delivered_filter(self, sa):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"status": "delivered"})
        assert r.status_code == 200, r.text
        assert all(x["raw_status"] == "delivered" for x in r.json()["rows"])

    @pytest.mark.parametrize("st", ["", "sent", "failed", "skipped"])
    def test_log_other_filters(self, sa, st):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"status": st})
        assert r.status_code == 200, r.text
        assert isinstance(r.json()["rows"], list)

    def test_log_unauth(self):
        assert requests.get(f"{BASE_URL}/api/sms/log").status_code in (401, 403)


# --- Communications board texts
class TestCommTexts:
    def test_message_and_item(self, sa):
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards", json={"title": f"TEST_SmsCard {TAG}", "member_ids": [STAFF_A["id"], STAFF_B["id"]]})
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        CREATED["cards"].append(cid)
        t0 = time.time()
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid}/messages", json={"body": "SECRET_BODY_TEXT hello"})
        assert r.status_code == 200, r.text
        assert time.time() - t0 < 5
        rows = rows_for(cid, 2)
        print("msg rows:", [(x["recipient_user_id"], x["status"], x["message_preview"]) for x in rows])
        assert {x["recipient_user_id"] for x in rows} == {STAFF_A["id"], STAFF_B["id"]}
        assert sa.me["id"] not in {x["recipient_user_id"] for x in rows}
        for x in rows:
            assert x["category"] == "comm_message" and x["trigger"] == "comm_board"
            assert "SECRET_BODY_TEXT" not in x["message_preview"]
            assert "posted a new message on" in x["message_preview"] and f"TEST_SmsCard {TAG}" in x["message_preview"]
            assert not x["message_preview"].startswith("TEA: TEA")
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid}/items", json={"title": "TEST_item", "due_date": "2026-12-01"})
        assert r.status_code == 200, r.text
        iid = r.json()["id"]
        rows = rows_for(iid, 2)
        print("item rows:", [(x["recipient_user_id"], x["status"], x["message_preview"]) for x in rows])
        assert {x["recipient_user_id"] for x in rows} == {STAFF_A["id"], STAFF_B["id"]}
        for x in rows:
            assert x["category"] == "comm_item" and x["trigger"] == "comm_board"
            assert "New action item on" in x["message_preview"] and "due 2026-12-01" in x["message_preview"]

    def test_log_trigger_filter_comm(self, sa):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"trigger": "comm_board", "q": "TEST_Sms"})
        assert r.status_code == 200
        rows = r.json()["rows"]
        print("comm_board rows via API:", len(rows))
        assert any(x["category"] == "comm_message" for x in rows)
        assert all(x["trigger"] == "comm_board" for x in rows)

    def test_log_trigger_other_excludes_comm(self, sa):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"trigger": "other", "q": "TEST_Sms"})
        assert r.status_code == 200
        bad = [x for x in r.json()["rows"] if x["category"] in ("comm_message", "comm_item", "calendar_task", "calendar_event")]
        assert not bad, f"'Other' trigger filter includes {len(bad)} comm/calendar rows"


# --- Calendar texts
class TestCalendarTexts:
    def test_task(self, sa):
        t0 = time.time()
        r = sa.post(f"{BASE_URL}/api/sch/tasks", json={"title": f"TEST_SmsTask {TAG}", "date": "2026-12-02", "staff_ids": [STAFF_A["id"], sa.me["id"]], "partner_ids": [PARTNER["id"]]})
        assert r.status_code == 201, r.text
        assert time.time() - t0 < 5
        tid = r.json()["id"]
        CREATED["tasks"].append(tid)
        rows = rows_for(tid, 2)
        print("task rows:", [(x["recipient_user_id"], x["recipient_kind"], x["status"], x["message_preview"]) for x in rows])
        assert {x["recipient_user_id"] for x in rows} == {STAFF_A["id"], PARTNER["id"]}
        for x in rows:
            assert x["category"] == "calendar_task" and x["trigger"] == "calendar_assign"
            assert "assigned a new task for 2026-12-02" in x["message_preview"]

    def test_event_single(self, sa):
        start = datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
        body = {"title": f"TEST_SmsEvent {TAG}", "event_type": "house_meeting", "start_time": start.isoformat(), "end_time": (start + timedelta(hours=1)).isoformat(),
                "assigned_staff_ids": [STAFF_B["id"]], "assigned_resident_ids": [RES["id"]], "partner_id": PARTNER["id"], "override": True, "confirm_warnings": True, "override_reason": "TEST"}
        r = sa.post(f"{BASE_URL}/api/sch/events", json=body)
        assert r.status_code == 201, r.text
        eid = r.json()["events"][0]["id"]
        CREATED["events"].append(eid)
        rows = rows_for(eid, 3)
        print("event rows:", [(x["recipient_user_id"], x["recipient_kind"], x["status"], x["message_preview"]) for x in rows])
        assert {x["recipient_user_id"] for x in rows} == {STAFF_B["id"], RES["id"], PARTNER["id"]}
        for x in rows:
            assert x["category"] == "calendar_event" and "(repeats)" not in x["message_preview"]

    def test_event_recurring_one_text(self, sa):
        start = datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)
        body = {"title": f"TEST_SmsSeries {TAG}", "event_type": "house_meeting", "start_time": start.isoformat(), "end_time": (start + timedelta(hours=1)).isoformat(),
                "recurring": {"enabled": True, "freq": "weekly", "until": "2026-12-21"}, "assigned_staff_ids": [STAFF_A["id"]], "override": True, "confirm_warnings": True, "override_reason": "TEST"}
        r = sa.post(f"{BASE_URL}/api/sch/events", json=body)
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED["events"].extend([e["id"] for e in d["events"]])
        print("series count:", d["count"])
        rows = []
        for _ in range(45):
            rows = list(db.sms_dispatch_audit.find({"related_entity.id": {"$in": [e["id"] for e in d["events"]]}}, {"_id": 0}))
            if rows:
                time.sleep(15)
                rows = list(db.sms_dispatch_audit.find({"related_entity.id": {"$in": [e["id"] for e in d["events"]]}}, {"_id": 0}))
                break
            time.sleep(2)
        print("series rows:", [(x["recipient_user_id"], x["status"], x["message_preview"]) for x in rows])
        assert len(rows) == 1
        assert "(repeats)" in rows[0]["message_preview"]

    def test_log_trigger_filter_calendar(self, sa):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"trigger": "calendar_assign", "q": "TEST_Sms"})
        assert r.status_code == 200
        rows = r.json()["rows"]
        assert any(x["category"] == "calendar_task" for x in rows) and any(x["category"] == "calendar_event" for x in rows)
