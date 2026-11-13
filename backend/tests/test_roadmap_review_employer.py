# Roadmap review queue (Pillar Board + review endpoint) and Paycheck Intake employer (fin employed/employer) regression tests
import copy
import hashlib
import os
import secrets
import time

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
AMY = "fe967af7-786c-4841-a74e-0e26fe042fcf"
QI = 2
ANSWER = ("TEST_ This week I noticed my roommate looked tired and quiet after work, so I asked if she was okay "
          "and made her some tea. She said she was stressed about money and felt alone.")


def _mongo():
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line and not line.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss.headers.update({"Authorization": f"Bearer {tok}"})
    return ss


# ---------- A: Pillar Board roadmap review (read-only) ----------
class TestPillarBoardRead:
    def test_rows_have_roadmap_review_and_counts(self, s):
        r = s.get(f"{BASE_URL}/api/re/pillar-board")
        assert r.status_code == 200
        d = r.json()
        assert all("roadmap_review" in x for x in d["rows"])
        rr = sum(len(x["roadmap_review"]) for x in d["rows"])
        cell_review = sum(1 for x in d["rows"] for c in x["cells"] if c["state"] == "review")
        assert d["counts"]["review"] == cell_review + rr
        kb = [x for x in d["rows"] if x["name"] == "Kenneth Brown"]
        if kb:
            assert len(kb[0]["roadmap_review"]) >= 1
            it = kb[0]["roadmap_review"][0]
            for k in ("stage", "title", "index", "label", "prompt", "answer", "answered_at"):
                assert k in it

    def test_review_validation(self, s):
        u = f"{BASE_URL}/api/re/residents/{AMY}/roadmap/day30/questions/{QI}/review"
        assert s.post(u, json={"decision": "nope"}).status_code == 422
        assert s.post(u, json={"decision": "more", "note": "abc"}).status_code == 422
        assert s.post(u, json={"decision": "approve"}).status_code == 409  # q2 has no answer
        assert s.post(f"{BASE_URL}/api/re/residents/nope-xyz/roadmap/day30/questions/0/review", json={"decision": "approve"}).status_code == 404
        assert s.post(f"{BASE_URL}/api/re/residents/{AMY}/roadmap/day99/questions/0/review", json={"decision": "approve"}).status_code == 404
        assert s.post(f"{BASE_URL}/api/re/residents/{AMY}/roadmap/day30/questions/42/review", json={"decision": "approve"}).status_code == 404

    def test_review_requires_auth(self):
        r = requests.post(f"{BASE_URL}/api/re/residents/{AMY}/roadmap/day30/questions/{QI}/review", json={"decision": "approve"})
        assert r.status_code in (401, 403)


# ---------- A: write flow on Amy Cook q2 (own answer, restored afterwards) ----------
class TestRoadmapReviewWrite:
    @pytest.fixture(scope="class", autouse=True)
    def amy_snapshot(self):
        db = _mongo()
        res = db.re_residents.find_one({"id": AMY}, {"_id": 0, "roadmap.stabilization": 1, "history": 1})
        flow = db.intake_flows.find_one({"resident_id": AMY, "kind": "roadmap_30"}, {"_id": 0})
        tok = f"rp_{secrets.token_urlsafe(32)}"
        db.re_portal_tokens.insert_one({"resident_id": AMY, "token_hash": hashlib.sha256(tok.encode()).hexdigest(), "source": "TEST_qa",
                                        "created_by": {"name": "TEST_qa"}, "created_at": "2026-01-01T00:00:00+00:00", "revoked_at": None, "last_used_at": None})
        type(self).token = tok
        yield
        time.sleep(1)
        st = res["roadmap"]["stabilization"][0]
        db.re_residents.update_one({"id": AMY}, {"$set": {"roadmap.stabilization.0": st, "history": res.get("history") or []}})
        if flow:
            db.intake_flows.update_one({"id": flow["id"]}, {"$set": {k: v for k, v in flow.items() if k in ("steps", "status", "activity_at", "updated_at", "completed_at")}})
        db.re_portal_tokens.delete_one({"token_hash": hashlib.sha256(tok.encode()).hexdigest()})

    def _answer(self):
        return requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer?token={self.token}", json={"index": QI, "text": ANSWER})

    def _item(self, s):
        d = s.get(f"{BASE_URL}/api/re/pillar-board").json()
        row = next(x for x in d["rows"] if x["resident_id"] == AMY)
        return [i for i in row["roadmap_review"] if i["stage"] == "day30" and i["index"] == QI], d["counts"]["review"]

    def test_flow(self, s):
        before_items, before_count = self._item(s)
        assert before_items == []
        r = self._answer()
        assert r.status_code == 200, r.text
        assert r.json()["accepted"] is True
        items, cnt = self._item(s)
        assert len(items) == 1 and items[0]["answer"] == ANSWER and items[0]["label"] == "Empathy"
        assert cnt == before_count + 1
        u = f"{BASE_URL}/api/re/residents/{AMY}/roadmap/day30/questions/{QI}/review"
        r = s.post(u, json={"decision": "more", "note": "TEST_ Please add what you said to her."})
        assert r.status_code == 200 and r.json()["status"] == "needs_more"
        assert s.post(u, json={"decision": "approve"}).status_code == 409
        t = requests.get(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks?token={self.token}").json()["tasks"]
        q = next(x for x in t if x["stage"] == "day30")["questions"][QI]
        assert q["accepted"] is False
        assert q["feedback"] == "TEST_ Please add what you said to her."
        items, _ = self._item(s)
        assert items == []
        # resubmit (fresh text so double-tap guard doesn't trigger) then approve
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer?token={self.token}", json={"index": QI, "text": ANSWER + " I told her she was not alone."})
        assert r.status_code == 200
        q = next(x for x in r.json()["tasks"] if x["stage"] == "day30")["questions"][QI]
        assert q["accepted"] is True and q["feedback"] == ""
        assert len(self._item(s)[0]) == 1
        r = s.post(u, json={"decision": "approve"})
        assert r.status_code == 200 and r.json()["status"] == "approved"
        assert self._item(s)[0] == []
        assert s.post(u, json={"decision": "more", "note": "again please"}).status_code == 409


# ---------- B: Paycheck Intake employer ----------
class TestEmployer:
    @pytest.fixture(scope="class", autouse=True)
    def pick(self, s):
        db = _mongo()
        rows = s.get(f"{BASE_URL}/api/fin/residents").json()["residents"]
        target = next(x for x in rows if not x["employed"] and not x["employer"])
        orig = db.re_residents.find_one({"id": target["id"]}, {"_id": 0, "fin_employed": 1, "fin_employed_by": 1, "fin_employed_at": 1,
                                                                 "fin_employer_id": 1, "fin_employer_name": 1, "fin_employer_by": 1, "fin_employer_at": 1})
        vendor = db.fin_vendors.find_one({"archived": {"$ne": True}, "active": True}, {"_id": 0, "id": 1, "name": 1})
        type(self).rid, type(self).vendor = target["id"], vendor
        yield
        keys = ("fin_employed", "fin_employed_by", "fin_employed_at", "fin_employer_id", "fin_employer_name", "fin_employer_by", "fin_employer_at")
        upd = {"$set": {k: orig[k] for k in keys if k in orig}}
        unset = {k: "" for k in keys if k not in orig}
        if unset:
            upd["$unset"] = unset
        if not upd["$set"]:
            upd.pop("$set")
        db.re_residents.update_one({"id": target["id"]}, upd)

    def test_employer_flow(self, s):
        rid = self.rid
        r = s.patch(f"{BASE_URL}/api/fin/residents/{rid}/employed", json={"employed": True})
        assert r.status_code == 422 and "employer" in r.json()["detail"].lower()
        assert s.patch(f"{BASE_URL}/api/fin/residents/{rid}/employer", json={"employer_id": "nope-vendor"}).status_code == 404
        r = s.patch(f"{BASE_URL}/api/fin/residents/{rid}/employer", json={"employer_id": self.vendor["id"]})
        assert r.status_code == 200 and r.json()["employed"] is True
        row = next(x for x in s.get(f"{BASE_URL}/api/fin/residents").json()["residents"] if x["id"] == rid)
        assert row["employed"] is True and row["employer"] == {"id": self.vendor["id"], "name": self.vendor["name"]}
        assert not any(k.startswith("fin_employ") for k in row)
        r = s.patch(f"{BASE_URL}/api/fin/residents/{rid}/employer", json={"employer_id": None})
        assert r.status_code == 422
        assert s.patch(f"{BASE_URL}/api/fin/residents/{rid}/employed", json={"employed": False}).status_code == 200
        r = s.patch(f"{BASE_URL}/api/fin/residents/{rid}/employer", json={"employer_id": None})
        assert r.status_code == 200 and r.json()["employer"] is None
        row = next(x for x in s.get(f"{BASE_URL}/api/fin/residents").json()["residents"] if x["id"] == rid)
        assert row["employed"] is False and row["employer"] is None

    def test_employer_requires_auth(self):
        assert requests.patch(f"{BASE_URL}/api/fin/residents/{self.rid}/employer", json={"employer_id": None}).status_code in (401, 403)
