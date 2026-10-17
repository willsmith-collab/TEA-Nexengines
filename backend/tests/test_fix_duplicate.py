# Fix-it-with-me duplicate paycheck: GET /api/problems/duplicate/{pid} + void/archive paths
import json
import os

import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
API = BASE.rstrip("/") + "/api"
IDS_FILE = "/tmp/dup_ids.json"
FLAG_NOTE = "Likely duplicate: overlaps work week as the A paycheck"


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return ss


def _res(s, last):
    r = s.post(f"{API}/re/residents", json={"first_name": "TEST_DUP", "last_name": last}, timeout=30)
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _pc(s, rid, start="2026-05-04", end="2026-05-10", gross=300, employer="TEST Co"):
    r = s.post(f"{API}/fin/paychecks", json={"resident_id": rid, "pay_period_start": start, "pay_period_end": end,
                                              "employer": employer, "gross_amount": gross, "split": {"checking": gross}}, timeout=30)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _cash(s, rid):
    return s.get(f"{API}/fin/residents/{rid}/balances", timeout=30).json()["balances"].get("checking", 0)


# Unposted duplicate (B flagged, A verified) - left in place for the UI wizard test
class TestVoidPath:
    def test_setup_and_recommendation(self, s):
        rid = _res(s, "VoidPath")
        a = _pc(s, rid)
        assert s.patch(f"{API}/fin/paychecks/{a}/verify", timeout=30).status_code == 200
        b = _pc(s, rid)
        r = s.patch(f"{API}/fin/paychecks/{b}/flag", json={"notes": FLAG_NOTE}, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "flagged"
        json.dump({"rid": rid, "a": a, "b": b}, open(IDS_FILE, "w"))
        assert _cash(s, rid) == 300

        probs = s.get(f"{API}/problems", timeout=60).json()["problems"]
        row = [p for p in probs if p["id"] == f"paycheck_duplicate:{b}"]
        assert row and row[0]["ctx"]["paycheckId"] == b and row[0]["resident_id"] == rid

        d = s.get(f"{API}/problems/duplicate/{b}", timeout=30).json()
        assert d["paycheck"]["id"] == b and d["paycheck"]["posted"] is False
        assert [m["id"] for m in d["matches"]] == [a]
        assert d["matches"][0]["posted"] is True and d["matches"][0]["overlap_days"] == 7
        rec = d["recommendation"]
        assert rec["remove_id"] == b and rec["keep_id"] == a and rec["method"] == "void"
        assert len(rec["why"]) == 3 and "flagged as the duplicate" in rec["why"][2]
        assert "_id" not in d["paycheck"]

    def test_from_keep_side(self, s):
        ids = json.load(open(IDS_FILE))
        rec = s.get(f"{API}/problems/duplicate/{ids['a']}", timeout=30).json()["recommendation"]
        assert rec["remove_id"] == ids["b"] and rec["keep_id"] == ids["a"] and rec["method"] == "void"

    def test_no_match_and_404(self, s):
        ids = json.load(open(IDS_FILE))
        e = _pc(s, ids["rid"], "2026-07-01", "2026-07-07", 123)
        d = s.get(f"{API}/problems/duplicate/{e}", timeout=30).json()
        assert d["recommendation"] is None and d["matches"] == []
        s.patch(f"{API}/fin/paychecks/{e}/void", json={"notes": "TEST cleanup"}, timeout=30)
        assert s.get(f"{API}/problems/duplicate/nope-xyz", timeout=30).status_code == 404
        assert requests.get(f"{API}/problems/duplicate/{e}", timeout=30).status_code in (401, 403)

    def test_short_overlap_diff_gross_not_matched(self, s):
        ids = json.load(open(IDS_FILE))
        f = _pc(s, ids["rid"], "2026-05-09", "2026-05-15", 450)  # 2-day overlap, different gross
        d = s.get(f"{API}/problems/duplicate/{f}", timeout=30).json()
        assert d["recommendation"] is None
        s.patch(f"{API}/fin/paychecks/{f}/void", json={"notes": "TEST cleanup"}, timeout=30)


# Posted duplicate (C and D both verified) -> archive path, money leaves balances
class TestArchivePath:
    def test_archive(self, s):
        rid = _res(s, "ArchPath")
        c, d = _pc(s, rid), _pc(s, rid)
        for x in (c, d):
            assert s.patch(f"{API}/fin/paychecks/{x}/verify", timeout=30).status_code == 200
        assert s.patch(f"{API}/fin/paychecks/{d}/flag", json={"notes": FLAG_NOTE}, timeout=30).status_code == 409
        assert _cash(s, rid) == 600
        rec = s.get(f"{API}/problems/duplicate/{d}", timeout=30).json()["recommendation"]
        assert rec["method"] == "archive" and rec["remove_id"] == d and rec["keep_id"] == c
        assert "archiving" in rec["why"][2]
        assert s.patch(f"{API}/fin/paychecks/{d}/void", json={"notes": "x"}, timeout=30).status_code == 409
        r = s.post(f"{API}/archive/items/paychecks/archive", json={"ids": [d], "notes": "TEST dup"}, timeout=30)
        assert r.status_code == 200 and r.json()["archived"] == 1, r.text
        assert _cash(s, rid) == 300
        d2 = s.get(f"{API}/problems/duplicate/{c}", timeout=30).json()
        assert d2["recommendation"] is None  # archived copy excluded
        assert s.post(f"{API}/archive/items/residents/archive", json={"ids": [rid], "reason": "left_voluntarily"}, timeout=30).status_code == 200
        assert s.post(f"{API}/archive/items/residents/delete", json={"ids": [rid]}, timeout=30).status_code == 200
