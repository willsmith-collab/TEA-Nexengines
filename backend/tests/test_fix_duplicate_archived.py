# Fix-it-with-me (iteration 105): archived_match when the real copy was archived, plus UI seed pairs (swap warning, approve failure)
import json
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
API = BASE.rstrip("/") + "/api"
IDS_FILE = "/tmp/dup105_ids.json"
NOTE = "Likely duplicate: overlaps work week as the 2026-05-10 paycheck (typed in by staff, $300.00)."


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return ss


def _res(s, last):
    r = s.post(f"{API}/re/residents", json={"first_name": "TEST_DUP105", "last_name": last}, timeout=30)
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _pc(s, rid, gross=300, split=None):
    r = s.post(f"{API}/fin/paychecks", json={"resident_id": rid, "pay_period_start": "2026-05-04", "pay_period_end": "2026-05-10",
                                              "employer": "TEST Co", "gross_amount": gross, "split": split or {"checking": gross}}, timeout=30)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _cash(s, rid):
    return s.get(f"{API}/fin/residents/{rid}/balances", timeout=30).json()["balances"].get("checking", 0)


def _save(**kw):
    d = json.load(open(IDS_FILE)) if os.path.exists(IDS_FILE) else {}
    d.update(kw)
    json.dump(d, open(IDS_FILE, "w"))


# Archived real copy -> archived_match returned (UI restore test uses this pair)
class TestArchivedMatch:
    def test_archived_match(self, s):
        rid = _res(s, "Archived")
        a = _pc(s, rid)
        assert s.patch(f"{API}/fin/paychecks/{a}/verify", timeout=30).status_code == 200
        b = _pc(s, rid)
        r = s.patch(f"{API}/fin/paychecks/{b}/flag", json={"notes": NOTE}, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "flagged"
        assert _cash(s, rid) == 300
        r = s.post(f"{API}/archive/items/paychecks/archive", json={"ids": [a], "notes": "TEST swapped archive"}, timeout=30)
        assert r.status_code == 200 and r.json()["archived"] == 1, r.text
        assert _cash(s, rid) == 0
        d = s.get(f"{API}/problems/duplicate/{b}", timeout=30).json()
        assert d["recommendation"] is None
        assert d["matches"] == []
        am = d["archived_match"]
        assert am and am["id"] == a and am["archived"] is True and am["posted"] is True and am["overlap_days"] == 7
        assert "_id" not in am and am.get("archived_at")
        print("archived_by:", am.get("archived_by"), "reason:", am.get("archive_reason"))
        _save(rid_arch=rid, a=a, b=b)

    def test_active_match_wins_no_archived_match(self, s):
        # when an active match exists, archived_match must be None
        rid = _res(s, "ActiveWins")
        x, y, z = _pc(s, rid), _pc(s, rid), _pc(s, rid)
        s.patch(f"{API}/fin/paychecks/{x}/verify", timeout=30)
        s.patch(f"{API}/fin/paychecks/{y}/verify", timeout=30)
        s.post(f"{API}/archive/items/paychecks/archive", json={"ids": [y], "notes": "TEST"}, timeout=30)
        s.patch(f"{API}/fin/paychecks/{z}/flag", json={"notes": NOTE}, timeout=30)
        d = s.get(f"{API}/problems/duplicate/{z}", timeout=30).json()
        assert d["recommendation"]["keep_id"] == x and d["recommendation"]["remove_id"] == z
        assert d["archived_match"] is None
        s.post(f"{API}/archive/items/residents/archive", json={"ids": [rid], "reason": "left_voluntarily"}, timeout=30)
        assert s.post(f"{API}/archive/items/residents/delete", json={"ids": [rid]}, timeout=30).status_code == 200


# Seed pairs for UI: swap warning (C verified, D flagged) and approve failure (E pending with unbalanced split, F flagged)
class TestSeedUI:
    def test_swap_pair(self, s):
        rid = _res(s, "Swap")
        c = _pc(s, rid)
        assert s.patch(f"{API}/fin/paychecks/{c}/verify", timeout=30).status_code == 200
        d = _pc(s, rid)
        assert s.patch(f"{API}/fin/paychecks/{d}/flag", json={"notes": NOTE}, timeout=30).status_code == 200
        rec = s.get(f"{API}/problems/duplicate/{d}", timeout=30).json()["recommendation"]
        assert rec["remove_id"] == d and rec["keep_id"] == c
        _save(rid_swap=rid, c=c, d=d)

    def test_unbalanced_rejected_and_seed(self, s):
        rid = _res(s, "Approve")
        r = s.post(f"{API}/fin/paychecks", json={"resident_id": rid, "pay_period_start": "2026-05-04", "pay_period_end": "2026-05-10",
                                                  "employer": "TEST Co", "gross_amount": 200, "split": {"checking": 150}}, timeout=30)
        assert r.status_code == 422  # API rejects unbalanced split on create
        # Simulate a legacy/imported unbalanced paycheck directly in Mongo (TEST data only)
        e = _pc(s, rid, 200)
        env = dict(l.split("=", 1) for l in open("/app/backend/.env").read().splitlines() if "=" in l)
        db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
        db.fin_paychecks.update_one({"id": e}, {"$set": {"split.checking": 150.0}})
        f = _pc(s, rid, 200)
        assert s.patch(f"{API}/fin/paychecks/{f}/flag", json={"notes": NOTE.replace("$300.00", "$200.00")}, timeout=30).status_code == 200
        rec = s.get(f"{API}/problems/duplicate/{f}", timeout=30).json()["recommendation"]
        assert rec["remove_id"] == f and rec["keep_id"] == e and rec["method"] == "void"
        v = s.patch(f"{API}/fin/paychecks/{e}/verify", timeout=30)
        assert v.status_code in (400, 409, 422), v.text
        print("verify error:", v.json().get("detail"))
        _save(rid_appr=rid, e=e, f=f)
        _ = uuid
