# NCN board compliance notice → resident portal: short SMS, portal notices (home/more/banner), ack, sms_state red/green/blue, enforce → NCN notice
import asyncio
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mongo = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TAG = uuid.uuid4().hex[:8]
RID = f"test-warn-{TAG}"
RID2 = f"test-warn-b-{TAG}"
ET = __import__("zoneinfo").ZoneInfo("America/New_York")
TODAY = datetime.now(ET).date()
DEADLINE = (TODAY + timedelta(days=3)).isoformat()
S = {}


def _run(coro_fn):
    from motor.motor_asyncio import AsyncIOMotorClient

    async def go():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await coro_fn(db)
    return asyncio.run(go())


def _token(rid):
    from resident_engine.portal import issue_token
    return _run(lambda db: issue_token(db, rid, {"id": "qa", "name": "QA"}))["token"]


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json().get('token') or r.json().get('access_token')}"}


@pytest.fixture(scope="module", autouse=True)
def residents():
    from resident_engine.common import encrypt
    base = {"status": "active", "intake_date": "2026-01-01", "last_name": "QA", "created_at": datetime.now(timezone.utc).isoformat()}
    mongo.re_residents.insert_one({**base, "id": RID, "first_name": "TEST_Warn", "mobile_phone_enc": encrypt("+18435550193")})
    mongo.re_residents.insert_one({**base, "id": RID2, "first_name": "TEST_WarnB", "mobile_phone_enc": encrypt("+18435550194")})
    S["tok"], S["tok2"] = _token(RID), _token(RID2)
    yield
    time.sleep(4)
    for rid in (RID, RID2):
        for c in mongo.list_collection_names():
            if not c.startswith("system."):
                mongo[c].delete_many({"$or": [{"resident_id": rid}, {"recipient_user_id": rid}, {"person_id": rid}]})
        mongo.re_residents.delete_many({"id": rid})


def _state(H, rid=RID):
    r = requests.get(f"{API}/fin/penalties/c2c", headers=H, params={"rids": rid})
    assert r.status_code == 200, r.text
    return r.json()["areas"][rid]["sms_state"]


def _portal(tok=None):
    return requests.get(f"{API}/lp/portal/resident/compliance", params={"token": tok or S["tok"]})


class TestFlow:
    def test_01_blue_before_and_empty_portal(self, H):
        assert _state(H) == "blue"
        r = _portal()
        assert r.status_code == 200 and r.json() == {"home": [], "more": [], "banner": None}

    def test_02_preview_has_sms(self, H):
        r = requests.get(f"{API}/fin/penalties/c2c/{RID}/warn-preview", headers=H, params={"deadline": DEADLINE})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["sms"].startswith("TEA: You have a Compliance Notice") and "TEA Compliance Notice" in d["message"]

    def test_03_send_short_sms(self, H):
        r = requests.post(f"{API}/fin/penalties/c2c/warn", headers=H, json={"resident_ids": [RID, RID2], "deadline": DEADLINE})
        assert r.status_code == 200 and r.json()["sending"] == 2, r.text
        w = mongo.fin_c2c_warnings.find_one({"resident_id": RID, "status": "pending"})
        assert w["acknowledged_at"] is None and w["sms_text"].startswith("TEA: You have a Compliance Notice")
        S["wid"] = w["id"]
        S["wid2"] = mongo.fin_c2c_warnings.find_one({"resident_id": RID2, "status": "pending"})["id"]
        a = None
        for _ in range(20):
            a = mongo.sms_dispatch_audit.find_one({"recipient_user_id": RID, "trigger": "ncn_board_warning"})
            if a:
                break
            time.sleep(1)
        assert a and a["message_preview"].startswith("TEA: You have a Compliance Notice"), a
        print("audit:", a.get("status"), a.get("message_preview"))

    def test_04_red_and_home(self, H):
        assert _state(H) == "red"
        d = _portal().json()
        assert [w["id"] for w in d["home"]] == [S["wid"]] and d["more"] == [] and d["banner"] is None
        w = d["home"][0]
        assert w["red"] and all({"key", "label", "fix"} <= set(x) for x in w["red"]) and w["fee_each"] == 10 and w["ncn"] is None

    def test_05_wrong_token_401_and_foreign_404(self):
        assert _portal("rp_bogus").status_code == 401
        assert requests.post(f"{API}/lp/portal/resident/compliance/{S['wid']}/ack", params={"token": "rp_bogus"}).status_code == 401
        r = requests.post(f"{API}/lp/portal/resident/compliance/{S['wid2']}/ack", params={"token": S["tok"], "kind": "warning"})
        assert r.status_code == 404, r.text
        assert mongo.fin_c2c_warnings.find_one({"id": S["wid2"]})["acknowledged_at"] is None

    def test_06_ack_warning(self, H):
        r = requests.post(f"{API}/lp/portal/resident/compliance/{S['wid']}/ack", params={"token": S["tok"], "kind": "warning"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["home"] == [] and [w["id"] for w in d["more"]] == [S["wid"]]
        assert d["banner"]["deadline"] == DEADLINE and d["banner"]["count"] == len(d["more"][0]["red"]) and d["banner"]["deadline_label"]
        assert _state(H) == "green" and _state(H, RID2) == "red"
        # idempotent re-ack
        assert requests.post(f"{API}/lp/portal/resident/compliance/{S['wid']}/ack", params={"token": S["tok"], "kind": "warning"}).status_code == 200

    def test_07_enforce_ncn_notice(self, H):
        from finance_engine.c2c_warn import enforce
        mongo.fin_c2c_warnings.update_many({"id": {"$in": [S["wid"], S["wid2"]]}}, {"$set": {"deadline": (TODAY - timedelta(days=1)).isoformat()}})
        _run(lambda db: enforce(db, datetime.now(timezone.utc)))
        w = mongo.fin_c2c_warnings.find_one({"id": S["wid"]})
        assert w["status"] == "charged" and w["ncn_acknowledged_at"] is None
        for _ in range(10):
            a = mongo.sms_dispatch_audit.find_one({"recipient_user_id": RID, "trigger": "ncn_board_warning_ncn"})
            if a:
                break
            time.sleep(1)
        assert a and a["message_preview"].startswith("TEA: Your compliance deadline of"), a
        d = _portal().json()
        assert [x["id"] for x in d["home"]] == [S["wid"]] and d["banner"] is None and d["more"] == []
        assert d["home"][0]["ncn"]["total"] == w["total"] > 0
        assert _state(H) == "red"

    def test_08_ack_ncn(self, H):
        # warning-kind ack on a charged notice should 404
        assert requests.post(f"{API}/lp/portal/resident/compliance/{S['wid']}/ack", params={"token": S["tok"], "kind": "warning"}).status_code == 404
        r = requests.post(f"{API}/lp/portal/resident/compliance/{S['wid']}/ack", params={"token": S["tok"], "kind": "ncn"})
        assert r.status_code == 200 and r.json()["home"] == [], r.text
        assert _state(H) == "green"

    def test_09_green_expires_to_blue(self, H):
        old = (datetime.now(ET) - timedelta(hours=25)).isoformat()
        mongo.fin_c2c_warnings.update_one({"id": S["wid"]}, {"$set": {"ncn_acknowledged_at": old, "acknowledged_at": old}})
        assert _state(H) == "blue"
