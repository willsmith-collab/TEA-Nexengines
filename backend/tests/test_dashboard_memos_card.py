# Tier 3 dashboard Memos card: must read live re_memos (status open), same source as Memo Board tab
import os
import asyncio

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
DASH = f"{BASE_URL}/api/re/resident-dashboard"
ZRID = "a142a15d-3913-4c9c-820c-ed389613c8d9"


def _db():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


async def _open_counts():
    db = _db()
    out = {}
    async for m in db.re_memos.find({"status": "open"}, {"_id": 0, "resident_id": 1}):
        out[m["resident_id"]] = out.get(m["resident_id"], 0) + 1
    return out


async def _cleanup():
    await _db().re_memos.delete_many({"subject": {"$regex": "^TEST_"}})


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    t = r.json().get("token") or r.json().get("access_token")
    yield {"Authorization": f"Bearer {t}"}
    asyncio.run(_cleanup())


def _card(h, key="memos"):
    r = requests.get(DASH, headers=h, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    return d, next(c for c in d["cards"] if c["key"] == key)


def test_memos_card_matches_re_memos(h):
    d, c = _card(h)
    counts = asyncio.run(_open_counts())
    need_ids = {p["id"] for p in c["need"]}
    active_ids = need_ids | {p["id"] for p in c["done"]}
    expected = {rid for rid in counts if rid in active_ids}
    assert need_ids == expected
    for p in c["need"]:
        assert p["text"] == f"{counts[p['id']]} open thread(s)"
    names = [p["name"] for p in c["need"]]
    assert not any("Robert" in n and "Smith" in n for n in names), names
    print("memos need", c["need_count"], "done", c["done_count"], "active", d["active"])


def test_all_cards_need_plus_done_eq_active(h):
    d, _ = _card(h)
    for c in d["cards"]:
        assert c["need_count"] + c["done_count"] == d["active"], c["key"]
        assert c["need_count"] == len(c["need"]) and c["done_count"] == len(c["done"])


def test_create_memo_shows_then_archive_drops(h):
    _, c0 = _card(h)
    in_active = any(p["id"] == ZRID for p in c0["need"] + c0["done"])
    if not in_active:
        pytest.skip("Z- resident not in active dashboard population")
    r = requests.post(f"{BASE_URL}/api/re/memos", headers=h, json={"resident_id": ZRID, "subject": "TEST_memo", "body": "TEST_body", "send_text": False})
    assert r.status_code == 201, r.text
    mid = r.json().get("id") or (r.json().get("memo") or {}).get("id")
    assert mid
    # memo board list
    lst = requests.get(f"{BASE_URL}/api/re/memos", headers=h, params={"resident_id": ZRID}).json()
    rows = lst if isinstance(lst, list) else (lst.get("memos") or lst.get("rows") or [])
    assert any(m["id"] == mid for m in rows), lst
    _, c1 = _card(h)
    z = next((p for p in c1["need"] if p["id"] == ZRID), None)
    assert z is not None and z["text"] == "1 open thread(s)", z
    assert c1["need_count"] == c0["need_count"] + 1
    # archive without reason -> 422
    bad = requests.patch(f"{BASE_URL}/api/re/memos/{mid}/archive", headers=h, json={"reason": ""})
    assert bad.status_code == 422
    a = requests.patch(f"{BASE_URL}/api/re/memos/{mid}/archive", headers=h, json={"reason": "TEST cleanup"})
    assert a.status_code == 200, a.text
    _, c2 = _card(h)
    assert all(p["id"] != ZRID for p in c2["need"])
    assert c2["need_count"] == c0["need_count"]
