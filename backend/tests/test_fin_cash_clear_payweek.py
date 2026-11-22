# Cash-clear (Reconciled, no Petty Cash) + pay-week schedule/skip backend tests
import json, os, subprocess
import pytest, requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ST = json.load(open("/tmp/fin_cashclear_seed.json"))
mdb = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]
PETTY = "acct-petty-cash-clearing"


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("sign-in failed")
    x.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
    return x


def _pc(s, pid):
    r = s.get(f"{BASE_URL}/api/fin/paychecks/{pid}")
    assert r.status_code == 200
    return r.json()


# ---- clear-cash ----
class TestClearCash:
    def test_list_flags_needing_cash(self, s):
        r = s.get(f"{BASE_URL}/api/fin/paychecks", params={"resident_id": ST["ra"]})
        assert r.status_code == 200
        ps = {p["id"]: p for p in r.json()["paychecks"]}
        assert ps[ST["pcs"][0]]["cash_registered"] is False

    def test_clear_one_no_register_entry(self, s):
        before_total = mdb.fin_cash_register.count_documents({})
        before_api = len(s.get(f"{BASE_URL}/api/fin/cash/register", params={"account_id": PETTY}).json()["rows"])
        p1 = ST["pcs"][0]
        r = s.post(f"{BASE_URL}/api/fin/paychecks/clear-cash", json={"ids": [p1, "bogus-id-xyz"]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["cleared"] == [p1]
        assert d["skipped"] == ["bogus-id-xyz"]
        assert mdb.fin_cash_register.count_documents({}) == before_total
        assert mdb.fin_cash_register.count_documents({"ref": p1}) == 0
        assert len(s.get(f"{BASE_URL}/api/fin/cash/register", params={"account_id": PETTY}).json()["rows"]) == before_api
        pc = _pc(s, p1)
        assert pc["cash_cleared"]["note"] == "Paid out of the old portal"
        assert pc["cash_cleared"]["by"]["name"]
        assert pc["cash_cleared"]["at"]
        assert "Petty Cash not touched" in pc["history"][-1].get("note", json.dumps(pc["history"][-1]))
        assert pc["status"] == "verified"

    def test_clear_again_is_skipped(self, s):
        p1 = ST["pcs"][0]
        d = s.post(f"{BASE_URL}/api/fin/paychecks/clear-cash", json={"ids": [p1]}).json()
        assert d["cleared"] == [] and d["skipped"] == [p1]
        assert len(_pc(s, p1)["history"]) == 1  # no duplicate history entry

    def test_pending_is_skipped(self, s):
        p4 = ST["pcs"][3]
        d = s.post(f"{BASE_URL}/api/fin/paychecks/clear-cash", json={"ids": [p4]}).json()
        assert d["skipped"] == [p4]
        assert not _pc(s, p4).get("cash_cleared")

    def test_hand_out_after_clear_409(self, s):
        before = mdb.fin_cash_register.count_documents({})
        r = s.post(f"{BASE_URL}/api/fin/paychecks/{ST['pcs'][0]}/hand-out-cash")
        assert r.status_code == 409
        assert mdb.fin_cash_register.count_documents({}) == before

    def test_bulk_clear_two_custom_note(self, s):
        ids = ST["pcs"][1:3]
        d = s.post(f"{BASE_URL}/api/fin/paychecks/clear-cash", json={"ids": ids, "note": "TEST_ bulk note"}).json()
        assert sorted(d["cleared"]) == sorted(ids) and d["skipped"] == []
        for i in ids:
            assert _pc(s, i)["cash_cleared"]["note"] == "TEST_ bulk note"
        assert mdb.fin_cash_register.count_documents({"ref": {"$in": ids}}) == 0

    def test_validation(self, s):
        assert s.post(f"{BASE_URL}/api/fin/paychecks/clear-cash", json={"ids": []}).status_code == 422
        assert s.post(f"{BASE_URL}/api/fin/paychecks/clear-cash", json={"ids": ["x"], "note": "ab"}).status_code == 422

    def test_unauth(self):
        assert requests.post(f"{BASE_URL}/api/fin/paychecks/clear-cash", json={"ids": ["x"]}).status_code in (401, 403)


# ---- pay schedule / skip ----
def _res(s, rid, week=None):
    r = s.get(f"{BASE_URL}/api/fin/residents", params={"status": "active", **({"week_start": week} if week else {})})
    assert r.status_code == 200
    d = r.json()
    return next(x for x in d["residents"] if x["id"] == rid), d["week"]


class TestPayWeek:
    def test_defaults(self, s):
        r, wk = _res(s, ST["rb"])
        assert wk["start"] == "2026-11-21"
        assert r["pay_schedule"] == "weekly" and r["pay_due_week"] is True and r["week_skip"] is None
        assert r["work_hours"] == 6 and r["paycheck_this_week"] is False

    def test_non_saturday_422(self, s):
        r = s.patch(f"{BASE_URL}/api/fin/residents/{ST['rb']}/pay-schedule", json={"schedule": "biweekly", "on_week": "2026-11-20"})
        assert r.status_code == 422
        assert s.patch(f"{BASE_URL}/api/fin/residents/{ST['rb']}/pay-schedule", json={"schedule": "biweekly"}).status_code == 422
        assert s.patch(f"{BASE_URL}/api/fin/residents/{ST['rb']}/pay-schedule", json={"schedule": "monthly"}).status_code == 422

    def test_biweekly_off_then_prev_on(self, s):
        r = s.patch(f"{BASE_URL}/api/fin/residents/{ST['rb']}/pay-schedule", json={"schedule": "biweekly", "on_week": "2026-11-14"})
        assert r.status_code == 200 and r.json()["on_week"] == "2026-11-14"
        cur, _ = _res(s, ST["rb"])
        assert cur["pay_schedule"] == "biweekly" and cur["pay_due_week"] is False
        prev, _ = _res(s, ST["rb"], "2026-11-14")
        assert prev["pay_due_week"] is True
        older, _ = _res(s, ST["rb"], "2026-10-31")
        assert older["pay_due_week"] is True
        assert _res(s, ST["rb"], "2026-11-07")[0]["pay_due_week"] is False
        assert s.patch(f"{BASE_URL}/api/fin/residents/{ST['rb']}/pay-schedule", json={"schedule": "weekly"}).status_code == 200
        back, _ = _res(s, ST["rb"])
        assert back["pay_schedule"] == "weekly" and back["pay_due_week"] is True

    def test_skip_unskip(self, s):
        r = s.post(f"{BASE_URL}/api/fin/residents/{ST['rb']}/skip-week", json={"week_start": "2026-11-21", "note": "TEST_ out sick"})
        assert r.status_code == 200, r.text
        cur, _ = _res(s, ST["rb"])
        assert cur["week_skip"]["note"] == "TEST_ out sick" and cur["week_skip"]["by"]["name"]
        assert _res(s, ST["rb"], "2026-11-14")[0]["week_skip"] is None
        assert s.post(f"{BASE_URL}/api/fin/residents/{ST['rb']}/skip-week", json={"week_start": "2026-11-21", "note": "ab"}).status_code == 422
        d = s.delete(f"{BASE_URL}/api/fin/residents/{ST['rb']}/skip-week/2026-11-21")
        assert d.status_code == 200
        assert _res(s, ST["rb"])[0]["week_skip"] is None

    def test_skip_bad_resident_404(self, s):
        r = s.post(f"{BASE_URL}/api/fin/residents/nope-xyz/skip-week", json={"week_start": "2026-11-21", "note": "TEST_ x"})
        assert r.status_code == 404

    def test_skip_non_saturday_week(self, s):
        # Not in spec as required, recorded for review: is a non-Saturday week_start accepted?
        r = s.post(f"{BASE_URL}/api/fin/residents/{ST['rb']}/skip-week", json={"week_start": "2026-11-22", "note": "TEST_ sunday"})
        s.delete(f"{BASE_URL}/api/fin/residents/{ST['rb']}/skip-week/2026-11-22")
        print("non-saturday skip status", r.status_code)
