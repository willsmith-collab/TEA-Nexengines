# Funding backfill "needs review" list + SA override decisions survive dry run / real backfill (iteration 252)
# DATA CARE: overrides exactly ONE TEST_Video QA row (TXN below). Main agent cleans up fin_funding_events with override:true for it.
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
BASE_URL = BASE_URL.rstrip("/")
RID = "test-video-qa-0001"
TXN = "36032097-3c21-446b-ae4b-84af4a08defe"  # TEST_Video QA rent row 175.00
S = {}


def login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=60)
    if r.status_code != 200:
        pytest.skip(f"login failed {ident}: {r.status_code}")
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def sa():
    return login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return login("qa.partner@theexchangealliance.org", "123456")


def dry(sa):
    r = sa.get(f"{BASE_URL}/api/fin/funding/backfill", timeout=180)
    assert r.status_code == 200, r.text
    return r.json()


class TestFundingReview:
    def test_01_non_sa_forbidden(self, partner):
        assert partner.get(f"{BASE_URL}/api/fin/funding/backfill", timeout=60).status_code == 403
        assert partner.post(f"{BASE_URL}/api/fin/funding/override", json={"txn_id": TXN, "status": "received", "note": "partner try"}, timeout=60).status_code == 403

    def test_02_dry_run_shape(self, sa):
        d = dry(sa)
        S["d0"] = d
        assert d["dry_run"] is True and isinstance(d["would_change"], int)
        assert set(d["totals"]) == {"received", "pending_employer", "not_applicable"}
        assert d["needs_review_count"] == len(d["needs_review"]) and d["needs_review_count"] >= 1
        for x in d["needs_review"]:
            for k in ("resident", "txn_id", "bucket", "amount", "reason", "resident_id"):
                assert k in x
            assert x["bucket"] in ("escrow", "program_fee")
            assert x["resident"] and x["resident"] != "—"
        assert TXN in [x["txn_id"] for x in d["needs_review"]], "chosen TEST row no longer in review list"
        print("count", d["needs_review_count"], "totals", d["totals"])

    def test_03_override_validation(self, sa):
        u = f"{BASE_URL}/api/fin/funding/override"
        assert sa.post(u, json={"txn_id": TXN, "status": "bogus", "note": "valid note"}, timeout=60).status_code == 422
        assert sa.post(u, json={"txn_id": TXN, "status": "received", "note": "ab 12 cd"}, timeout=60).status_code == 422
        assert sa.post(u, json={"txn_id": "nope-not-a-txn", "status": "received", "note": "valid note"}, timeout=60).status_code == 404

    def test_04_override_appends_event(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/funding/override", json={"txn_id": TXN, "status": "received", "note": "TEST QA iteration 252 decision"}, timeout=60)
        assert r.status_code == 200, r.text
        e = r.json()
        assert e["override"] is True and e["status"] == "received" and e["txn_id"] == TXN and "_id" not in e
        print("from", e["from"])
        S["from"] = e["from"]

    def test_05_dry_run_after_override(self, sa):
        d = dry(sa)
        ids = [x["txn_id"] for x in d["needs_review"]]
        assert TXN not in ids
        assert d["needs_review_count"] == S["d0"]["needs_review_count"] - 1
        t0, t1 = S["d0"]["totals"], d["totals"]
        assert t1["received"]["rows"] == t0["received"]["rows"] + 1
        assert abs(t1["received"]["amount"] - t0["received"]["amount"] - 175.0) < 0.01
        if S["from"] == "pending_employer":
            assert t1["pending_employer"]["rows"] == t0["pending_employer"]["rows"] - 1
        assert d["would_change"] == S["d0"]["would_change"], "override row must not count as a would-change"

    def test_06_real_backfill_keeps_override(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/funding/backfill", timeout=180)
        assert r.status_code == 200, r.text
        print("changed", r.json()["changed"])
        rows = sa.get(f"{BASE_URL}/api/fin/funding/rows/{RID}", timeout=60).json()["rows"]
        mine = next(x for x in rows if x["txn_id"] == TXN)
        assert mine["override"] is True and mine["status"] == "received", mine
        d = dry(sa)
        assert TXN not in [x["txn_id"] for x in d["needs_review"]]
        assert d["would_change"] == 0
