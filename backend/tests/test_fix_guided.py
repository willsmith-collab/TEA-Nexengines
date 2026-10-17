# Guided "Fix it with me": /api/problems ctx ids, /api/problems/item/{id}, homework extend, agreement mark-signed, /api/fix/ask
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient
import sys
sys.path.insert(0, "/app/backend")
from resident_engine.lifepass import TZ  # noqa: E402

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NOW = datetime.now(timezone.utc)
day = lambda n: (NOW + timedelta(days=n)).date().isoformat()  # noqa: E731


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def seed():
    """TEST_ resident with an overdue checkout and overdue homework, inserted directly (removed afterwards)."""
    rid, cid, hid = f"TEST_{uuid.uuid4()}", str(uuid.uuid4()), str(uuid.uuid4())
    db.re_residents.insert_one({"id": rid, "first_name": "TEST_Guided", "last_name": "Fix", "status": "active", "created_at": NOW.isoformat()})
    left = NOW - timedelta(hours=5)
    db.re_campus_checkouts.insert_one({"id": cid, "resident_id": rid, "destination": "TEST_store", "expected_return": (left + timedelta(hours=1)).astimezone(TZ).strftime("%I:%M %p"),
                                       "left_at": left.isoformat(), "returned_at": None, "created_at": left.isoformat()})
    db.re_homework_tasks.insert_one({"id": hid, "resident_id": rid, "title": "TEST_HW", "pillar_id": "PILLAR_1", "status": "overdue",
                                     "due_at": (NOW - timedelta(days=2)).isoformat(), "assigned_at": (NOW - timedelta(days=7)).isoformat()})
    yield {"rid": rid, "cid": cid, "hid": hid}
    db.re_residents.delete_one({"id": rid})
    db.re_campus_checkouts.delete_one({"id": cid})
    db.re_homework_tasks.delete_one({"id": hid})


def problems(H):
    r = requests.get(f"{API}/problems", headers=H)
    assert r.status_code == 200, r.text
    return r.json()["problems"]


class TestCtxAndItem:
    def test_ctx_ids(self, H, seed):
        ps = {p["id"]: p for p in problems(H)}
        assert ps[f"checkout_overdue:{seed['cid']}"]["ctx"]["checkoutId"] == seed["cid"]
        assert ps[f"pillar_overdue:{seed['hid']}"]["ctx"]["homeworkId"] == seed["hid"]
        assert ps[f"no_pin:{seed['rid']}"]["ctx"]["residentId"] == seed["rid"]
        key = {"paycheck_flagged": "paycheckId", "paycheck_duplicate": "paycheckId", "invoice_overpaid": "invoiceId",
               "clearinghouse_flagged": "periodId", "pillar_review": "assignmentId"}
        for p in ps.values():
            if p["code"] in key:
                assert p["ctx"][key[p["code"]]] == p["id"].split(":", 1)[1]

    def test_item_checkout(self, H, seed):
        r = requests.get(f"{API}/problems/item/checkout_overdue:{seed['cid']}", headers=H)
        assert r.status_code == 200
        d = r.json()
        assert d["problem"]["id"] == f"checkout_overdue:{seed['cid']}"
        assert d["context"]["checkout"]["id"] == seed["cid"] and d["context"]["checkout"]["overdue_minutes"] > 0
        assert isinstance(d["context"]["properties"], list)

    def test_item_each_code(self, H):
        first = {}
        for p in problems(H):
            first.setdefault(p["code"], p["id"])
        want = {"paycheck_flagged": "paycheck", "invoice_overpaid": "invoice", "pillar_review": "assignment", "conduct_low": "demerits",
                "agreement_unsigned": "documents", "no_pin": "pin", "clearinghouse_flagged": "period", "pillar_overdue": "homework"}
        for code, pid in first.items():
            r = requests.get(f"{API}/problems/item/{pid}", headers=H)
            assert r.status_code == 200, (pid, r.text)
            if code in want:
                assert want[code] in r.json()["context"], code
            if code == "invoice_overpaid":
                assert isinstance(r.json()["context"]["invoice"]["payments"], list)

    def test_item_unknown_null(self, H):
        r = requests.get(f"{API}/problems/item/checkout_overdue:nope", headers=H)
        assert r.status_code == 200 and r.json()["problem"] is None

    def test_item_requires_auth(self):
        assert requests.get(f"{API}/problems/item/no_pin:x").status_code in (401, 403)


class TestHomeworkExtend:
    def test_rejects_past(self, H, seed):
        r = requests.post(f"{API}/problems/homework/{seed['hid']}/extend", headers=H, json={"due_on": day(-1), "reason": "x"})
        assert r.status_code == 422

    def test_rejects_today(self, H, seed):
        r = requests.post(f"{API}/problems/homework/{seed['hid']}/extend", headers=H, json={"due_on": day(0), "reason": "x"})
        assert r.status_code == 422

    def test_rejects_empty_reason(self, H, seed):
        r = requests.post(f"{API}/problems/homework/{seed['hid']}/extend", headers=H, json={"due_on": day(3), "reason": "  "})
        assert r.status_code == 422

    def test_404(self, H):
        assert requests.post(f"{API}/problems/homework/nope/extend", headers=H, json={"due_on": day(3), "reason": "x"}).status_code == 404

    def test_extend_ok_then_409(self, H, seed):
        r = requests.post(f"{API}/problems/homework/{seed['hid']}/extend", headers=H, json={"due_on": day(3), "reason": "TEST shift"})
        assert r.status_code == 200, r.text
        h = db.re_homework_tasks.find_one({"id": seed["hid"]})
        assert h["status"] == "assigned" and h["due_at"].startswith(day(3)) and h["history"][-1]["action"] == "extended"
        assert requests.get(f"{API}/problems/item/pillar_overdue:{seed['hid']}", headers=H).json()["problem"] is None
        r2 = requests.post(f"{API}/problems/homework/{seed['hid']}/extend", headers=H, json={"due_on": day(4), "reason": "again"})
        assert r2.status_code == 409


class TestMarkSigned:
    def test_rejects_future(self, H, seed):
        r = requests.post(f"{API}/problems/agreement/{seed['rid']}/mark-signed", headers=H, json={"signed_on": day(2), "note": "file"})
        assert r.status_code == 422

    def test_rejects_empty_note(self, H, seed):
        r = requests.post(f"{API}/problems/agreement/{seed['rid']}/mark-signed", headers=H, json={"signed_on": day(-1), "note": " "})
        assert r.status_code == 422

    def test_404(self, H):
        assert requests.post(f"{API}/problems/agreement/nope/mark-signed", headers=H, json={"signed_on": day(-1), "note": "f"}).status_code == 404

    def test_ok_clears(self, H, seed):
        pid = f"agreement_unsigned:{seed['rid']}"
        assert requests.get(f"{API}/problems/item/{pid}", headers=H).json()["problem"] is not None
        r = requests.post(f"{API}/problems/agreement/{seed['rid']}/mark-signed", headers=H, json={"signed_on": day(-1), "note": "TEST cabinet A"})
        assert r.status_code == 200, r.text
        res = db.re_residents.find_one({"id": seed["rid"]})
        assert res["program_agreement_source"]["kind"] == "paper" and res["program_agreement_signed_at"].startswith(day(-1))
        assert requests.get(f"{API}/problems/item/{pid}", headers=H).json()["problem"] is None


class TestCheckoutCloseClears:
    def test_close_clears(self, H, seed):
        back = (NOW - timedelta(minutes=10)).replace(tzinfo=None).isoformat(timespec="minutes")
        r = requests.post(f"{API}/lp/admin/campus-checkout/{seed['cid']}/close", headers=H, json={"returned_at": (NOW - timedelta(minutes=10)).isoformat(), "note": "TEST back"})
        assert r.status_code == 200, (back, r.text)
        assert requests.get(f"{API}/problems/item/checkout_overdue:{seed['cid']}", headers=H).json()["problem"] is None


class TestAsk:
    def test_empty_question(self, H):
        r = requests.post(f"{API}/fix/ask", headers=H, json={"code": "no_pin", "title": "No PIN", "question": "  "})
        assert r.status_code == 422

    def test_ask_answer(self, H):
        r = requests.post(f"{API}/fix/ask", headers=H, timeout=90, json={
            "code": "checkout_overdue", "title": "Past back-by time", "details": "Went to store, back by 5 PM", "step": "Reach them",
            "question": "They are not answering. What should I do?", "session_id": f"test-{uuid.uuid4().hex}",
            "history": [{"q": "Who do I call?", "a": "Call the resident first."}]})
        assert r.status_code == 200, r.text
        a = r.json()["answer"]
        assert isinstance(a, str) and len(a) > 20
        print("ANSWER:", a[:300])
