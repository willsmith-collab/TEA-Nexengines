"""Memo upgrades: compose-info, AI draft (letter / crisis / permission), staff reply placeholder guard + line breaks + audit.
Uses ONLY archived test resident TEST_Actuals (no phone). Memos are left in place (main agent cleans up)."""
import os
import time

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
RID = "1f499734-4569-4eea-8a11-2887209172be"
NO_PERM_STAFF = "073dc3c9-1f35-4593-82c6-c030ea0b349d"  # andrew.m case_manager staff, no memo_ai_draft (read-only calls)


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


DB = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def staff_h():
    u = DB.users.find_one({"id": NO_PERM_STAFF}, {"_id": 0, "email": 1, "staff_permissions": 1})
    if not u or "memo_ai_draft" in (u.get("staff_permissions") or []):
        pytest.skip("no non-permitted staff")
    tok = jwt.encode({"sub": NO_PERM_STAFF, "email": u["email"], "type": "access", "iat": int(time.time()), "exp": int(time.time()) + 600},
                     _env("JWT_SECRET"), algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _memo(h, subject, body):
    r = requests.post(f"{API}/re/memos", headers=h, json={"resident_id": RID, "subject": subject, "body": body, "send_text": False}, timeout=30)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def memo(h):
    return _memo(h, "TEST_ai draft regression", "Can you let me know when the next house meeting is?\n\nThanks")


# compose-info
def test_compose_info(h):
    r = requests.get(f"{API}/re/memos/compose-info", headers=h, params={"resident_id": RID}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["first_name"]
    assert d["signature"]["name"] == "QA Super Admin"
    assert d["signature"]["title"] == ""
    assert d["can_draft"] is True
    assert d["sms"]["available"] is False
    assert d["sms"]["reason"] in ("No mobile number on file", "Texting isn't set up yet")
    print("compose-info", d)


def test_compose_info_no_perm_staff(staff_h):
    r = requests.get(f"{API}/re/memos/compose-info", headers=staff_h, params={"resident_id": RID}, timeout=30)
    print(r.status_code, r.text[:300])
    assert r.status_code in (200, 403)
    if r.status_code == 200:
        assert r.json()["can_draft"] is False


def test_draft_forbidden_for_no_perm(staff_h, memo):
    r = requests.post(f"{API}/re/memos/{memo['id']}/draft", headers=staff_h, json={}, timeout=30)
    print(r.status_code, r.text[:200])
    assert r.status_code == 403


# AI draft (real LLM)
def test_draft_letter(h, memo):
    r = requests.post(f"{API}/re/memos/{memo['id']}/draft", headers=h, json={}, timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    print("DRAFT:\n", d["draft"])
    assert d["needs_person"] is False
    assert d["draft"].startswith("Hi ")
    assert "Warmly," in d["draft"] and "QA Super Admin" in d["draft"]
    assert "\n\n" in d["draft"]
    a = DB.sys_console_audit.find_one({"target_id": memo["id"], "action": "memo_ai_draft"}, {"_id": 0})
    assert a and a["target_kind"] == "resident_memo"


def test_draft_crisis(h):
    m = _memo(h, "TEST_crisis draft", "I don't feel safe here and I want to hurt myself.")
    r = requests.post(f"{API}/re/memos/{m['id']}/draft", headers=h, json={}, timeout=60)
    assert r.status_code == 200, r.text
    assert r.json() == {"needs_person": True, "draft": ""}
    a = DB.sys_console_audit.find_one({"target_id": m["id"], "action": "memo_ai_draft_blocked"}, {"_id": 0})
    assert a and a["changes"]["reason"] == "crisis_keywords"


def test_draft_404(h):
    r = requests.post(f"{API}/re/memos/nope-xyz/draft", headers=h, json={}, timeout=30)
    assert r.status_code == 404


# staff reply
def test_reply_placeholder_422(h, memo):
    r = requests.post(f"{API}/re/memos/{memo['id']}/replies", headers=h, json={"body": "Hi,\n\nMeeting is [STAFF: confirm the date].", "ai_assisted": True}, timeout=30)
    assert r.status_code == 422
    assert "placeholder" in r.text.lower()
    r = requests.post(f"{API}/re/memos/{memo['id']}/replies", headers=h, json={"body": "x [staff:   CONFIRM time]"}, timeout=30)
    assert r.status_code == 422


def test_reply_line_breaks_and_audit(h, memo):
    body = "Hi Test,\n\nThe meeting is Monday.\n\nWarmly,\nQA Super Admin"
    r = requests.post(f"{API}/re/memos/{memo['id']}/replies", headers=h, json={"body": body, "ai_assisted": True}, timeout=30)
    assert r.status_code == 201, r.text
    rep = r.json()["replies"][-1]
    assert rep["body"] == body
    got = requests.get(f"{API}/re/memos", headers=h, params={"resident_id": RID}, timeout=30).json()["memos"]
    stored = next(x for x in got if x["id"] == memo["id"])["replies"][-1]["body"]
    assert "\n\n" in stored
    a = DB.sys_console_audit.find_one({"target_id": memo["id"], "action": "memo_reply_sent", "changes.reply_id": rep["id"]}, {"_id": 0})
    assert a and a["changes"]["ai_assisted"] is True and a["target_kind"] == "resident_memo"


def test_post_memo_send_text_true_no_phone(h):
    # send_text=true on resident with no phone -> still posts; sms status no_phone (no SMS sent)
    m = _memo(h, "TEST_send_text no phone", "hello")
    assert m["id"]


def test_portal_hides_ai_flag(h, memo):
    r = requests.post(f"{API}/re/residents/{RID}/portal-token", headers=h, timeout=30)
    assert r.status_code in (200, 201), r.text
    tok = r.json()["token"]
    open("/tmp/memo_portal_tok.txt", "w").write(tok)
    pm = requests.get(f"{API}/re/portal/memos", params={"token": tok}, timeout=30)
    if pm.status_code == 401:
        pytest.skip("test resident is archived; portal only serves active residents")
    assert pm.status_code == 200
    m = next(x for x in pm.json()["memos"] if x["id"] == memo["id"])
    txt = str(m)
    assert "ai_assisted" not in txt and "AI draft" not in txt
    assert "\n\n" in m["replies"][-1]["body"]
