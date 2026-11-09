# Scheduler · Communications (PMC project cards, thread, action items, calendar merge, archive/search)
import os
import uuid
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE}/api"
STAFF_ID = "test-comm-staff-0001"
WEEK = ("2026-11-15T00:00:00Z", "2026-11-22T00:00:00Z")


def _login(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {ident}: {r.status_code} {r.text[:200]}")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff():
    return _login("test.commstaff@theexchangealliance.org", "975310")


@pytest.fixture(scope="module")
def state():
    return {"word": "zq" + uuid.uuid4().hex[:8]}


def _events(s, cid=None):
    r = s.get(f"{API}/sch/events", params={"start": WEEK[0], "end": WEEK[1]}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["events"]


class TestComm:
    def test_people(self, sa, staff):
        r = sa.get(f"{API}/sch/comm/people")
        assert r.status_code == 200
        d = r.json()
        assert d["pmc"] is True
        assert any(p["id"] == STAFF_ID and p["kind"] == "staff" for p in d["people"])
        assert all(p["kind"] in ("staff", "partner") for p in d["people"])
        assert staff.get(f"{API}/sch/comm/people").json()["pmc"] is False

    def test_non_pmc_cannot_create(self, staff):
        r = staff.post(f"{API}/sch/comm/cards", json={"title": "TEST_COMM nope"})
        assert r.status_code == 403

    def test_create_card(self, sa, state):
        r = sa.post(f"{API}/sch/comm/cards", json={"title": "TEST_COMM API card", "description": "api test", "member_ids": []})
        assert r.status_code == 200, r.text
        c = r.json()
        assert c["created_by"]["id"] in c["member_ids"] and len(c["member_ids"]) == 1
        state["cid"], state["me"] = c["id"], c["created_by"]["id"]

    def test_bad_member(self, sa):
        r = sa.post(f"{API}/sch/comm/cards", json={"title": "TEST_COMM bad", "member_ids": ["no-such-user"]})
        assert r.status_code == 400

    def test_non_member_hidden(self, staff, state):
        assert staff.get(f"{API}/sch/comm/cards/{state['cid']}").status_code == 404
        ids = [c["id"] for c in staff.get(f"{API}/sch/comm/cards").json()["cards"]]
        assert state["cid"] not in ids
        assert staff.post(f"{API}/sch/comm/cards/{state['cid']}/messages", json={"body": "x"}).status_code in (403, 404)

    def test_item_validation(self, sa, state):
        u = f"{API}/sch/comm/cards/{state['cid']}/items"
        assert sa.post(u, json={"title": "x", "due_date": "2026-11-17", "start_time": "2026-11-17T15:00:00Z"}).status_code == 400
        assert sa.post(u, json={"title": "x", "due_date": "2026-11-17", "start_time": "2026-11-17T15:00:00Z", "end_time": "2026-11-17T14:00:00Z"}).status_code == 400
        assert sa.post(u, json={"title": "x", "due_date": "11/17/2026"}).status_code == 422

    def test_add_items(self, sa, state):
        u = f"{API}/sch/comm/cards/{state['cid']}/items"
        a = sa.post(u, json={"title": "TEST_COMM allday", "due_date": "2026-11-17"})
        assert a.status_code == 200, a.text
        assert a.json()["all_day"] is True
        t = sa.post(u, json={"title": "TEST_COMM timed", "due_date": "2026-11-18", "start_time": "2026-11-18T15:00:00Z", "end_time": "2026-11-18T16:00:00Z"})
        assert t.status_code == 200, t.text
        assert t.json()["all_day"] is False
        state["a"], state["t"] = a.json()["id"], t.json()["id"]

    def test_calendar_member_vs_nonmember(self, sa, staff, state):
        ev = _events(sa)
        mine = [e for e in ev if e["id"] in (f"comm-{state['a']}", f"comm-{state['t']}")]
        assert len(mine) == 2, mine
        for e in mine:
            assert e["category"] == "comm" and e["comm_card_id"] == state["cid"]
        assert next(e for e in mine if e["id"] == f"comm-{state['a']}")["all_day"] is True
        o = [e for e in _events(staff) if e["id"] in (f"comm-{state['a']}", f"comm-{state['t']}")]
        assert len(o) == 1 and o[0]["id"] == f"comm-{state['t']}"
        assert o[0]["title"] == "Busy" and o[0]["busy"] is True
        assert "comm_card_id" not in o[0] and "comm_card_title" not in o[0] and "location" not in o[0]

    def test_staff_id_filter_leak(self, sa, state):
        # comm entries are merged even when filtering by a specific staff member
        r = sa.get(f"{API}/sch/events", params={"start": WEEK[0], "end": WEEK[1], "staff_id": STAFF_ID}).json()["events"]
        state["staff_filter_has_comm"] = any(e["id"].startswith("comm-") for e in r)
        print("staff_id filter includes comm entries:", state["staff_filter_has_comm"])

    def test_no_sch_events_docs(self, state):
        from pymongo import MongoClient
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")
        db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        assert db.sch_events.count_documents({"$or": [{"id": {"$regex": "^comm-"}}, {"title": {"$regex": "^TEST_COMM"}}]}) == 0

    def test_add_member_and_message(self, sa, staff, state):
        r = sa.patch(f"{API}/sch/comm/cards/{state['cid']}", json={"member_ids": [STAFF_ID], "description": "api test edited"})
        assert r.status_code == 200, r.text
        g = sa.get(f"{API}/sch/comm/cards/{state['cid']}").json()
        assert STAFF_ID in g["member_ids"] and state["me"] in g["member_ids"] and g["description"] == "api test edited"
        # staff now sees full detail
        mine = [e for e in _events(staff) if e["id"] == f"comm-{state['a']}"]
        assert len(mine) == 1 and mine[0]["category"] == "comm"
        # staff cannot PATCH (non-PMC)
        assert staff.patch(f"{API}/sch/comm/cards/{state['cid']}", json={"title": "x"}).status_code == 403
        assert staff.post(f"{API}/sch/comm/cards/{state['cid']}/items", json={"title": "x", "due_date": "2026-11-17"}).status_code == 403
        before = staff.get(f"{API}/sch/comm/unread").json()["unread"]
        m = sa.post(f"{API}/sch/comm/cards/{state['cid']}/messages", json={"body": f"hello {state['word']} team"})
        assert m.status_code == 200
        state["mid"] = m.json()["id"]
        after = staff.get(f"{API}/sch/comm/unread").json()["unread"]
        assert after == before + 1
        row = next(c for c in staff.get(f"{API}/sch/comm/cards").json()["cards"] if c["id"] == state["cid"])
        assert row["unread"] == 1 and row["open_items"] == 2
        staff.get(f"{API}/sch/comm/cards/{state['cid']}")
        assert staff.get(f"{API}/sch/comm/unread").json()["unread"] == before

    def test_view_only_member_can_reply(self, staff, state):
        # a non-PMC member with only 'view' on the Scheduler cards must still be able to participate in the thread
        r = staff.post(f"{API}/sch/comm/cards/{state['cid']}/messages", json={"body": "reply from staff"})
        assert r.status_code == 200, f"member reply blocked: {r.status_code} {r.text}"

    def test_item_done_and_patch(self, sa, state):
        r = sa.patch(f"{API}/sch/comm/items/{state['a']}", json={"done": True})
        assert r.status_code == 200
        e = next(e for e in _events(sa) if e["id"] == f"comm-{state['a']}")
        assert e["status"] == "completed"
        assert sa.patch(f"{API}/sch/comm/items/{state['t']}", json={"start_time": "2026-11-18T15:00:00Z"}).status_code in (200, 400)
        r = sa.patch(f"{API}/sch/comm/items/{state['t']}", json={"due_date": "2026-11-19", "start_time": "2026-11-19T15:00:00Z", "end_time": "2026-11-19T17:00:00Z"})
        assert r.status_code == 200, r.text
        e = next(e for e in _events(sa) if e["id"] == f"comm-{state['t']}")
        assert e["start_time"].startswith("2026-11-19T15") and e["end_time"].startswith("2026-11-19T17")
        n = sum(1 for e in _events(sa) if e["id"] == f"comm-{state['t']}")
        assert n == 1
        row = next(c for c in sa.get(f"{API}/sch/comm/cards").json()["cards"] if c["id"] == state["cid"])
        assert row["open_items"] == 1

    def test_title_null_patch(self, sa, state):
        r = sa.patch(f"{API}/sch/comm/items/{state['t']}", json={"title": None})
        it = next(i for i in sa.get(f"{API}/sch/comm/cards/{state['cid']}").json()["items"] if i["id"] == state["t"])
        print("title null patch:", r.status_code, it.get("title"))
        state["null_title_bug"] = it.get("title") is None
        if state["null_title_bug"]:
            sa.patch(f"{API}/sch/comm/items/{state['t']}", json={"title": "TEST_COMM timed"})
        assert not state["null_title_bug"], "PATCH {title:null} wipes the item title"

    def test_delete_item(self, sa, state):
        assert sa.delete(f"{API}/sch/comm/items/{state['a']}").status_code == 200
        items = [i["id"] for i in sa.get(f"{API}/sch/comm/cards/{state['cid']}").json()["items"]]
        assert state["a"] not in items
        assert not any(e["id"] == f"comm-{state['a']}" for e in _events(sa))
        assert sa.delete(f"{API}/sch/comm/items/{state['a']}").status_code == 404

    def test_regex_search_safe(self, sa):
        r = sa.get(f"{API}/sch/comm/cards", params={"q": "(", "archived": "true"})
        assert r.status_code == 200, f"unescaped regex: {r.status_code}"

    def test_archive_search_restore(self, sa, staff, state):
        assert staff.post(f"{API}/sch/comm/cards/{state['cid']}/archive").status_code == 403
        assert sa.post(f"{API}/sch/comm/cards/{state['cid']}/archive").status_code == 200
        assert state["cid"] not in [c["id"] for c in sa.get(f"{API}/sch/comm/cards").json()["cards"]]
        assert state["cid"] in [c["id"] for c in sa.get(f"{API}/sch/comm/cards", params={"archived": "true"}).json()["cards"]]
        assert not any(e["id"] == f"comm-{state['t']}" for e in _events(sa))
        assert not any(e["id"] == f"comm-{state['t']}" for e in _events(staff))
        assert sa.post(f"{API}/sch/comm/cards/{state['cid']}/messages", json={"body": "x"}).status_code == 409
        hits = [c["id"] for c in sa.get(f"{API}/sch/comm/cards", params={"archived": "true", "q": state["word"]}).json()["cards"]]
        assert hits.count(state["cid"]) == 1
        assert state["cid"] in [c["id"] for c in staff.get(f"{API}/sch/comm/cards", params={"archived": "true", "q": state["word"]}).json()["cards"]]
        # restore → items back
        assert sa.post(f"{API}/sch/comm/cards/{state['cid']}/restore").status_code == 200
        assert any(e["id"] == f"comm-{state['t']}" for e in _events(sa))
        assert not any(e["id"] == f"comm-{state['a']}" for e in _events(sa))  # deleted stays gone
        # final archive (cleanup)
        assert sa.post(f"{API}/sch/comm/cards/{state['cid']}/archive").status_code == 200

    def test_existing_seed_card(self, sa):
        cid = open("/tmp/cid").read().strip()
        g = sa.get(f"{API}/sch/comm/cards/{cid}")
        assert g.status_code == 200
        ids = [f"comm-{i['id']}" for i in g.json()["items"]]
        ev = sa.get(f"{API}/sch/events", params={"start": "2026-11-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"}).json()["events"]
        for i in ids:
            assert sum(1 for e in ev if e["id"] == i) == 1
