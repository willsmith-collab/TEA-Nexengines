# NCN board compliance warnings: POST /c2c/warn, enforce() after deadline, GET /c2c/{rid}/history (TEST residents only, fake 555 phones)
import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import jwt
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
RID = f"test-warn-{TAG}"          # red pills, fake phone
RID_NOPHONE = f"test-warn-np-{TAG}"  # red pills, no phone
ET = __import__("zoneinfo").ZoneInfo("America/New_York")
TODAY = datetime.now(ET).date()


def _enc(p):
    from resident_engine.common import encrypt
    return encrypt(p)


def _cleanup(ids, users):
    for rid in ids:
        for c in mongo.list_collection_names():
            if c.startswith("system."):
                continue
            mongo[c].delete_many({"$or": [{"resident_id": rid}, {"recipient_user_id": rid}, {"person_id": rid}]})
        mongo.re_residents.delete_many({"id": rid})
    mongo.users.delete_many({"id": {"$in": users}})


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code} {r.text[:200]}")
    tok = r.json().get("token") or r.json().get("access_token")
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module", autouse=True)
def residents():
    base = {"status": "active", "intake_date": "2026-01-01", "last_name": "QA", "created_at": datetime.now(timezone.utc).isoformat()}
    mongo.re_residents.insert_one({**base, "id": RID, "first_name": "TEST_Warn", "mobile_phone_enc": _enc("+18435550191")})
    mongo.re_residents.insert_one({**base, "id": RID_NOPHONE, "first_name": "TEST_WarnNP"})
    users = [f"test-warn-par-{TAG}", f"test-warn-resu-{TAG}"]
    mongo.users.insert_many([{"id": users[0], "email": f"test.warnpar.{TAG}@example.com", "role": "partner_user", "name": "TEST_Par", "status": "active"},
                             {"id": users[1], "email": f"test.warnres.{TAG}@example.com", "role": "resident", "name": "TEST_Res", "status": "active"}])
    yield users
    import time
    time.sleep(4)  # let background warning sends finish before cleanup
    _cleanup([RID, RID_NOPHONE], users)


def _tok(uid, email):
    return {"Authorization": "Bearer " + jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(datetime.now(timezone.utc).timestamp()),
                                                     "exp": datetime.now(timezone.utc) + timedelta(minutes=10)}, os.environ["JWT_SECRET"], algorithm="HS256")}


def _enforce():
    from motor.motor_asyncio import AsyncIOMotorClient
    from finance_engine.c2c_warn import enforce

    async def go():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await enforce(db, datetime.now(timezone.utc))
    return asyncio.run(go())


class TestWarnSend:
    def test_past_deadline_422(self, H):
        r = requests.post(f"{API}/fin/penalties/c2c/warn", headers=H, json={"resident_ids": [RID], "deadline": (TODAY - timedelta(days=1)).isoformat()})
        assert r.status_code == 422, r.text

    def test_bad_format_and_empty_422(self, H):
        assert requests.post(f"{API}/fin/penalties/c2c/warn", headers=H, json={"resident_ids": [RID], "deadline": "01/02/2026"}).status_code == 422
        assert requests.post(f"{API}/fin/penalties/c2c/warn", headers=H, json={"resident_ids": [], "deadline": TODAY.isoformat()}).status_code == 422

    def test_partner_and_resident_403(self, residents):
        for uid, em in ((residents[0], f"test.warnpar.{TAG}@example.com"), (residents[1], f"test.warnres.{TAG}@example.com")):
            h = _tok(uid, em)
            r = requests.post(f"{API}/fin/penalties/c2c/warn", headers=h, json={"resident_ids": [RID], "deadline": TODAY.isoformat()})
            assert r.status_code in (401, 403), (uid, r.status_code, r.text)
            assert requests.get(f"{API}/fin/penalties/c2c/{RID}/history", headers=h).status_code in (401, 403)
            print(uid, r.status_code, r.text[:80])

    def test_send_statuses(self, H):
        r = requests.post(f"{API}/fin/penalties/c2c/warn", headers=H,
                          json={"resident_ids": [RID, RID_NOPHONE, "does-not-exist-xyz"], "deadline": (TODAY + timedelta(days=3)).isoformat()})
        assert r.status_code == 200, r.text
        d = {x["resident_id"]: x for x in r.json()["results"]}
        assert d[RID]["status"] == "sending" and d[RID]["red"] >= 1
        assert d[RID_NOPHONE]["status"] == "no_phone"
        assert d["does-not-exist-xyz"]["status"] == "not_found"
        assert r.json()["sending"] == 1
        w = mongo.fin_c2c_warnings.find_one({"resident_id": RID, "status": "pending"})
        assert w and w["red"] and "TEA Compliance Notice" in w["message"] and "$10 filing fee" in w["message"]
        assert mongo.fin_c2c_warnings.count_documents({"resident_id": RID_NOPHONE}) == 0
        import time
        for _ in range(20):
            if mongo.sms_dispatch_audit.find_one({"recipient_user_id": RID, "trigger": "ncn_board_warning"}):
                break
            time.sleep(1)
        a = mongo.sms_dispatch_audit.find_one({"recipient_user_id": RID, "trigger": "ncn_board_warning"}, {"_id": 0})
        assert a, "no sms audit row"
        print("audit status:", a.get("status"), "| sms_status:", mongo.fin_c2c_warnings.find_one({"id": w["id"]})["sms_status"])

    def test_second_warning_replaces(self, H):
        old = mongo.fin_c2c_warnings.find_one({"resident_id": RID, "status": "pending"})
        r = requests.post(f"{API}/fin/penalties/c2c/warn", headers=H, json={"resident_ids": [RID, RID], "deadline": TODAY.isoformat()})
        assert r.status_code == 200 and r.json()["sending"] == 1  # duplicates de-duped
        assert mongo.fin_c2c_warnings.find_one({"id": old["id"]})["status"] == "replaced"
        assert mongo.fin_c2c_warnings.count_documents({"resident_id": RID, "status": "pending"}) == 1

    def test_all_green(self, H):
        from finance_engine.c2c_warn import FIX
        # cannot easily make every pill green for a new resident; verify warning_text/all_green logic in-process
        from finance_engine.c2c_warn import warning_text
        txt = warning_text("Amy", {k: True for k in FIX}, TODAY.isoformat())
        assert "Doing well" in txt and "$0.00" in txt


class TestEnforce:
    def test_not_due_yet_does_nothing(self):
        print("BEFORE", list(mongo.fin_c2c_warnings.find({"resident_id": RID}, {"_id": 0, "status": 1, "deadline": 1})))
        print("ENF", _enforce())
        print("AFTER", list(mongo.fin_c2c_warnings.find({"resident_id": RID}, {"_id": 0, "status": 1, "deadline": 1, "error": 1})))
        assert mongo.fin_c2c_warnings.find_one({"resident_id": RID, "status": "pending"})  # deadline today -> not due

    def test_enforce_charges_once(self, H):
        w = mongo.fin_c2c_warnings.find_one({"resident_id": RID, "status": "pending"})
        mongo.fin_c2c_warnings.update_one({"id": w["id"]}, {"$set": {"deadline": (TODAY - timedelta(days=1)).isoformat()}})
        before = mongo.fin_penalties.count_documents({"resident_id": RID})
        _enforce()
        w2 = mongo.fin_c2c_warnings.find_one({"id": w["id"]})
        assert w2["status"] == "charged", w2["status"]
        n = len(w2["charged"])
        assert "ncn" not in w2["charged"] and n >= 1
        assert w2["total"] == round(10.0 * n, 2)
        pens = list(mongo.fin_penalties.find({"resident_id": RID}))
        assert len(pens) - before == n and all(p["amount"] == 10 and p["penalty_type"] == "restitution" for p in pens)
        assert f"${w2['total']:,.2f}" in w2["ncn_message"]
        assert mongo.sms_dispatch_audit.count_documents({"recipient_user_id": RID, "trigger": "ncn_board_warning_ncn"}) == 1
        # idempotent
        _enforce()
        assert mongo.fin_penalties.count_documents({"resident_id": RID}) == len(pens)
        assert mongo.sms_dispatch_audit.count_documents({"recipient_user_id": RID, "trigger": "ncn_board_warning_ncn"}) == 1

    def test_enforce_cleared(self):
        # baseline made green by a completed baseline record; 'ncn' is never chargeable -> cleared, no charge
        mongo.c2c_baseline_records.insert_one({"id": f"test-bl-{TAG}", "resident_id": RID, "completed_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()})
        wid = f"test-wid-{TAG}"
        mongo.fin_c2c_warnings.insert_one({"id": wid, "resident_id": RID, "resident_name": "TEST_Warn QA", "deadline": (TODAY - timedelta(days=2)).isoformat(),
                                           "sent_at": datetime.now(ET).isoformat(), "sent_by": {"email": "qa.sa@theexchangealliance.org"},
                                           "red": ["baseline", "ncn"], "green": [], "message": "x", "status": "pending"})
        before = mongo.fin_penalties.count_documents({"resident_id": RID})
        _enforce()
        w = mongo.fin_c2c_warnings.find_one({"id": wid})
        docs = list(mongo.doc_requests.find({"person_id": RID}, {"_id": 0, "status": 1, "template_name": 1, "title": 1, "sent_at": 1, "source": 1}))
        assert w["status"] == "cleared" and w["total"] == 0, (w.get("charged"), docs)
        assert mongo.fin_penalties.count_documents({"resident_id": RID}) == before


class TestHistory:
    def test_history(self, H):
        r = requests.get(f"{API}/fin/penalties/c2c/{RID}/history", headers=H)
        assert r.status_code == 200, r.text
        d = r.json()
        assert {"warnings", "last_text", "ncns", "ncn_total"} <= set(d)
        st = {w["status"] for w in d["warnings"]}
        assert {"charged", "replaced", "cleared"} <= st
        ch = next(w for w in d["warnings"] if w["status"] == "charged")
        assert ch["charged_labels"] and ch["red_labels"] and "message" not in ch
        assert d["last_text"] and d["last_text"]["trigger"].startswith("ncn_board")
        assert d["ncn_total"] == len(ch["charged"]) and len(d["ncns"]) == d["ncn_total"]
        assert all("_id" not in n for n in d["ncns"])
