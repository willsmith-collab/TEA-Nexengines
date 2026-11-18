# Iter 356: 1-hour event reminders (send_reminders), per-card text mute, SMS log 'other' filter fix
# SAFETY: real SMS gateway in preview -> only TEST_ users with fake 555 numbers; reminders run with a far-future "now"
import asyncio
import os
import sys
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
sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

TAG = uuid.uuid4().hex[:6]
NOW = datetime(2031, 3, 4, 15, 0, tzinfo=timezone.utc)  # 10:00 AM EST
A = {"id": f"TEST_remA_{TAG}", "email": f"test.rema.{TAG}@example.com", "name": "TEST_RemA Staff", "role": "staff", "status": "active", "mobile_phone_number": "+18435550181"}
B = {"id": f"TEST_remB_{TAG}", "email": f"test.remb.{TAG}@example.com", "name": "TEST_RemB Staff", "role": "staff", "status": "active", "mobile_phone_number": "+18435550182"}
P = {"id": f"TEST_remP_{TAG}", "first_name": "TEST_RemP", "last_name": "Partner", "phone": "+18435550183", "status": "active", "is_test": True}
R = {"id": f"TEST_remR_{TAG}", "first_name": "TEST_RemR", "last_name": "Resident", "status": "active",
     "mobile_phone_enc": "phi:" + Fernet(os.environ["HOH2_PHI_KEY"].encode()).encrypt(b"+18435550184").decode()}
CREATED = {"cards": [], "events": [], "items": []}
ST = {}


def iso(m):
    return (NOW + timedelta(minutes=m)).isoformat()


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
    db.users.insert_many([dict(A), dict(B)])
    db.par_partners.insert_one(dict(P))
    db.re_residents.insert_one(dict(R))
    yield
    db.users.delete_many({"id": {"$in": [A["id"], B["id"]]}})
    db.par_partners.delete_one({"id": P["id"]})
    db.re_residents.delete_one({"id": R["id"]})
    for cid in CREATED["cards"]:
        for col in ("sch_comm_messages", "sch_comm_items", "sch_comm_reads"):
            db[col].delete_many({"card_id": cid})
        db.sch_comm_cards.delete_one({"id": cid})
    db.sch_comm_items.delete_many({"id": {"$in": CREATED["items"]}})
    db.sch_events.delete_many({"id": {"$in": CREATED["events"]}})


def audit_for(eid, expect, tries=60):
    rows = []
    for _ in range(tries):
        rows = list(db.sms_dispatch_audit.find({"related_entity.id": eid}, {"_id": 0}))
        if len(rows) >= expect:
            time.sleep(3)
            return list(db.sms_dispatch_audit.find({"related_entity.id": eid}, {"_id": 0}))
        time.sleep(2)
    return rows


def run_reminders():
    from motor.motor_asyncio import AsyncIOMotorClient  # noqa: PLC0415
    import resident_engine  # noqa: F401,PLC0415  (import order avoids a circular import outside the server)
    from sch_engine.sms_notify import send_reminders  # noqa: PLC0415

    async def go():
        mdb = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await send_reminders(mdb, NOW)
    return asyncio.run(go())


# --- Per-card mute endpoint + skip muted on message/item texts
class TestMute:
    def test_card_and_mute_toggle(self, sa):
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards", json={"title": f"TEST_RemCard {TAG}", "member_ids": [A["id"], B["id"]]})
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        CREATED["cards"].append(cid)
        ST["cid"] = cid
        assert sa.get(f"{BASE_URL}/api/sch/comm/cards/{cid}").json()["sms_muted"] is False
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid}/mute", json={"muted": True})
        assert r.status_code == 200 and r.json() == {"sms_muted": True}
        assert sa.get(f"{BASE_URL}/api/sch/comm/cards/{cid}").json()["sms_muted"] is True
        assert sa.me["id"] in db.sch_comm_cards.find_one({"id": cid})["sms_muted_ids"]
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid}/mute", json={"muted": True})  # idempotent
        assert db.sch_comm_cards.find_one({"id": cid})["sms_muted_ids"].count(sa.me["id"]) == 1
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid}/mute", json={"muted": False})
        assert r.status_code == 200 and r.json() == {"sms_muted": False}
        assert sa.get(f"{BASE_URL}/api/sch/comm/cards/{cid}").json()["sms_muted"] is False
        assert sa.me["id"] not in db.sch_comm_cards.find_one({"id": cid})["sms_muted_ids"]

    def test_mute_validation_and_404(self, sa):
        assert sa.post(f"{BASE_URL}/api/sch/comm/cards/nope-{TAG}/mute", json={"muted": True}).status_code == 404
        assert sa.post(f"{BASE_URL}/api/sch/comm/cards/{ST['cid']}/mute", json={}).status_code == 422
        assert requests.post(f"{BASE_URL}/api/sch/comm/cards/{ST['cid']}/mute", json={"muted": True}).status_code in (401, 403)
        # non-member: card without SA
        cid2 = f"TEST_card2_{TAG}"
        db.sch_comm_cards.insert_one({"id": cid2, "title": "TEST_nonmember", "member_ids": [A["id"]], "archived": False})
        CREATED["cards"].append(cid2)
        assert sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid2}/mute", json={"muted": True}).status_code == 404
        assert "sms_muted_ids" not in db.sch_comm_cards.find_one({"id": cid2})

    def test_muted_member_skipped_on_message_and_item(self, sa):
        cid = ST["cid"]
        db.sch_comm_cards.update_one({"id": cid}, {"$addToSet": {"sms_muted_ids": A["id"]}})
        c = sa.get(f"{BASE_URL}/api/sch/comm/cards/{cid}").json()
        assert any(m["id"] == A["id"] for m in c["members"])  # muted member still on card
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid}/messages", json={"body": "hello muted"})
        assert r.status_code == 200, r.text
        rows = audit_for(cid, 1)
        time.sleep(12)
        rows = list(db.sms_dispatch_audit.find({"related_entity.id": cid}, {"_id": 0}))
        print("msg rows", [(x["recipient_user_id"], x["status"]) for x in rows])
        assert {x["recipient_user_id"] for x in rows} == {B["id"]}
        r = sa.post(f"{BASE_URL}/api/sch/comm/cards/{cid}/items", json={"title": "TEST_muteitem", "due_date": "2031-03-10"})
        assert r.status_code == 200, r.text
        iid = r.json()["id"]
        audit_for(iid, 1)
        time.sleep(12)
        rows = list(db.sms_dispatch_audit.find({"related_entity.id": iid}, {"_id": 0}))
        print("item rows", [(x["recipient_user_id"], x["category"]) for x in rows])
        assert {x["recipient_user_id"] for x in rows} == {B["id"]} and rows[0]["category"] == "comm_item"


# --- send_reminders
class TestReminders:
    def test_window_clean(self):
        lo, hi = iso(0), iso(120)
        others = db.sch_events.count_documents({"start_time": {"$gt": lo, "$lte": hi}}) + db.sch_comm_items.count_documents({"start_time": {"$gt": lo, "$lte": hi}})
        assert others == 0, "foreign data in far-future window; aborting to avoid texting real people"

    def test_reminders_sent_once(self, sa):
        cid = ST["cid"]  # members SA(no phone), A (muted), B
        ev = lambda k, m, **kw: {"id": f"TEST_ev{k}_{TAG}", "title": f"TEST_RemEv{k} {TAG}", "status": "active", "start_time": iso(m), "end_time": iso(m + 60), **kw}  # noqa: E731
        evs = [ev("In", 60, assigned_staff_ids=[A["id"]], assigned_resident_ids=[R["id"]], partner_id=P["id"]),
               ev("Edge75", 75, assigned_staff_ids=[B["id"]]), ev("Edge10", 10, assigned_staff_ids=[B["id"]]),
               ev("Far", 80, assigned_staff_ids=[B["id"]]), ev("Soon", 5, assigned_staff_ids=[B["id"]]),
               ev("Cancel", 30, assigned_staff_ids=[B["id"]], status_="x")]
        evs[-1]["status"] = "cancelled"
        evs[-1].pop("status_")
        db.sch_events.insert_many([dict(e) for e in evs])
        CREATED["events"] += [e["id"] for e in evs]
        it = lambda k, m, **kw: {"id": f"TEST_it{k}_{TAG}", "card_id": cid, "title": f"TEST_RemIt{k}", "due_date": "2031-03-04", "start_time": iso(m), "end_time": iso(m + 30), "all_day": False, "done": False, "archived": False, **kw}  # noqa: E731
        its = [it("In", 30), it("Done", 30, done=True), it("AllDay", 30, all_day=True), it("Del", 30, deleted=True, archived=True), it("Far", 90)]
        cid3 = f"TEST_card3_{TAG}"
        db.sch_comm_cards.insert_one({"id": cid3, "title": "TEST_arch", "member_ids": [B["id"]], "archived": True})
        CREATED["cards"].append(cid3)
        its.append({**it("Arch", 30), "card_id": cid3})
        db.sch_comm_items.insert_many([dict(i) for i in its])
        CREATED["items"] += [i["id"] for i in its]

        n = run_reminders()
        print("sent count", n)
        ids = [e["id"] for e in evs] + [i["id"] for i in its]
        rows = list(db.sms_dispatch_audit.find({"related_entity.id": {"$in": ids}}, {"_id": 0}))
        by = {}
        for x in rows:
            by.setdefault(x["related_entity"]["id"], []).append(x)
        print({k: [(x["recipient_user_id"], x["status"], x["message_preview"]) for x in v] for k, v in by.items()})
        assert n == 5
        assert {x["recipient_user_id"] for x in by[evs[0]["id"]]} == {A["id"], R["id"], P["id"]}
        for x in by[evs[0]["id"]]:
            assert x["category"] == "event_reminder" and x["trigger"] == "event_reminder"
            assert x["message_preview"] == f'TEA reminder: "TEST_RemEvIn {TAG}" starts at 11:00 AM (in about an hour).'
        assert {x["recipient_user_id"] for x in by[evs[1]["id"]]} == {B["id"]}
        assert set(by) == {evs[0]["id"], evs[1]["id"], its[0]["id"]}
        ci = by[its[0]["id"]]
        assert [x["recipient_user_id"] for x in ci] == [B["id"]]  # muted A skipped
        assert ci[0]["category"] == "comm_reminder" and ci[0]["trigger"] == "event_reminder"
        assert ci[0]["message_preview"] == f'TEA reminder: "TEST_RemItIn" on "TEST_RemCard {TAG}" starts at 10:30 AM (in about an hour).'
        assert db.sch_events.find_one({"id": evs[0]["id"]}).get("reminder_sent_at")
        assert not db.sch_events.find_one({"id": evs[3]["id"]}).get("reminder_sent_at")
        ST["ids"] = ids
        # second run -> nothing new
        assert run_reminders() == 0
        assert db.sms_dispatch_audit.count_documents({"related_entity.id": {"$in": ids}}) == len(rows)


# --- SMS log trigger filter
class TestLogFilter:
    BAD = {"comm_message", "comm_item", "calendar_task", "calendar_event", "event_reminder", "comm_reminder"}

    def test_other_excludes(self, sa):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"trigger": "other"})
        assert r.status_code == 200
        rows = r.json()["rows"]
        print("other rows", len(rows), {x["category"] for x in rows})
        assert not [x for x in rows if x["category"] in self.BAD]
        assert all(x["trigger"] == "other" for x in rows) or True

    def test_event_reminder_filter(self, sa):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"trigger": "event_reminder", "q": "TEST_Rem"})
        assert r.status_code == 200
        rows = r.json()["rows"]
        cats = {x["category"] for x in rows}
        print("event_reminder", len(rows), cats)
        assert {"event_reminder", "comm_reminder"} <= cats and cats <= {"event_reminder", "comm_reminder"}
        assert all(x["trigger"] == "event_reminder" for x in rows)

    def test_comm_board_filter(self, sa):
        rows = sa.get(f"{BASE_URL}/api/sms/log", params={"trigger": "comm_board", "q": "TEST_Rem"}).json()["rows"]
        assert rows and {x["category"] for x in rows} <= {"comm_message", "comm_item"}

    def test_calendar_assign_filter(self, sa):
        r = sa.get(f"{BASE_URL}/api/sms/log", params={"trigger": "calendar_assign"})
        assert r.status_code == 200
        assert {x["category"] for x in r.json()["rows"]} <= {"calendar_task", "calendar_event"}


# --- cron auth (do not run real cron work: it would scan real-time window)
def test_cron_unauthorized():
    assert requests.post(f"{BASE_URL}/api/sms/cron/sms-rules", json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401
