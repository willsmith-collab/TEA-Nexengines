# Money archive (paycheck / ledger row archive moves money out of balances) + Resident archive -> Archived Funds + resident-scoped archive kinds
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
STAFF = {"email": "heather@theexchangealliance.org", "password": "TeaHeather#2026"}


def _login(creds):
    r = requests.post(f"{API}/auth/login", json=creds)
    if r.status_code != 200:
        pytest.skip(f"login failed {creds['email']}: {r.status_code}")
    return r.json().get("token") or r.json().get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {_login(SA)}"})
    return s


@pytest.fixture(scope="module")
def staff():
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {_login(STAFF)}"})
    return s


@pytest.fixture(scope="module")
def mdb():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


CREATED = []


def _mk(sa):
    r = sa.post(f"{API}/re/residents", json={"first_name": "TEST_MA", "last_name": uuid.uuid4().hex[:6]})
    assert r.status_code in (200, 201), r.text
    rid = r.json()["id"]
    CREATED.append(rid)
    pc = sa.post(f"{API}/fin/paychecks", json={"resident_id": rid, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-14",
                                              "employer": "TEST", "gross_amount": 100, "split": {"savings": 40, "checking": 60}})
    assert pc.status_code == 201, pc.text
    pid = pc.json()["id"]
    v = sa.patch(f"{API}/fin/paychecks/{pid}/verify")
    assert v.status_code == 200, v.text
    return rid, pid


def _bal(sa, rid):
    r = sa.get(f"{API}/fin/residents/{rid}/balances")
    assert r.status_code == 200, r.text
    b = r.json()["balances"]
    return b.get("checking", 0), b.get("savings", 0)


def _bal_list(sa, rid):
    r = sa.get(f"{API}/fin/residents", params={"status": "all"})
    row = next(x for x in r.json()["residents"] if x["id"] == rid)
    return row["balances"].get("checking", 0), row["balances"].get("savings", 0)


@pytest.fixture(scope="module", autouse=True)
def cleanup(sa, mdb):
    yield
    for rid in CREATED:
        if mdb.re_residents.find_one({"id": rid}):
            sa.post(f"{API}/archive/items/residents/archive", json={"ids": [rid], "reason": "left_voluntarily"})
            sa.post(f"{API}/archive/items/residents/delete", json={"ids": [rid]})
        mdb.fin_transactions.delete_many({"resident_id": rid})
        mdb.fin_archived_funds.delete_many({"resident_id": rid})


class TestMoneyArchive:
    def test_paycheck_archive_cycle(self, sa):
        rid, pid = _mk(sa)
        assert _bal_list(sa, rid) == (60, 40)
        r = sa.post(f"{API}/archive/items/paychecks/archive", json={"ids": [pid]})
        assert r.status_code == 200, r.text
        assert r.json()["ledger_rows_excluded"] == 2
        assert _bal_list(sa, rid) == (0, 0)
        assert _bal(sa, rid) == (0, 0)
        pcs = sa.get(f"{API}/fin/paychecks", params={"resident_id": rid}).json()["paychecks"]
        assert pid not in [p["id"] for p in pcs]
        led = sa.get(f"{API}/fin/residents/{rid}/ledger").json()
        assert all(x.get("reference_id") != pid for x in led["items"])
        u = sa.post(f"{API}/archive/items/paychecks/unarchive", json={"ids": [pid]})
        assert u.status_code == 200 and u.json()["ledger_rows_restored"] == 2, u.text
        assert _bal_list(sa, rid) == (60, 40)
        assert pid in [p["id"] for p in sa.get(f"{API}/fin/paychecks", params={"resident_id": rid}).json()["paychecks"]]
        led = sa.get(f"{API}/fin/residents/{rid}/ledger").json()
        assert len([x for x in led["items"] if x.get("reference_id") == pid]) == 2

    def test_ledger_row_archive_cycle(self, sa):
        rid, pid = _mk(sa)
        led = sa.get(f"{API}/fin/residents/{rid}/ledger").json()["items"]
        row = next(x for x in led if x["bucket"] == "checking")
        r = sa.post(f"{API}/archive/items/ledger/archive", json={"ids": [row["id"]]})
        assert r.status_code == 200 and r.json()["ledger_rows_excluded"] == 1, r.text
        assert _bal(sa, rid) == (0, 40)
        assert row["id"] not in [x["id"] for x in sa.get(f"{API}/fin/residents/{rid}/ledger").json()["items"]]
        u = sa.post(f"{API}/archive/items/ledger/unarchive", json={"ids": [row["id"]]})
        assert u.status_code == 200 and u.json()["ledger_rows_restored"] == 1
        assert _bal(sa, rid) == (60, 40)

    def test_resident_kinds_scoped(self, sa):
        rid = CREATED[0]
        r = sa.get(f"{API}/archive/kinds", params={"resident_id": rid})
        assert r.status_code == 200
        ks = r.json()["kinds"]
        groups = {k["group"] for k in ks}
        assert groups <= {"Resident records", "Money", "Schedule"}
        kinds = {k["kind"] for k in ks}
        assert "residents" not in kinds and "vendors" not in kinds and "partners" not in kinds and "tasks" not in kinds
        pc = next(k for k in ks if k["kind"] == "paychecks")
        assert pc["all"] == 1 and pc["active"] == 1
        led = next(k for k in ks if k["kind"] == "ledger")
        assert led["all"] == 2
        it = sa.get(f"{API}/archive/items/paychecks", params={"resident_id": rid, "view": "all"}).json()
        assert it["total"] == 1


class TestArchivedFunds:
    def test_resident_archive_sweeps_and_redirect(self, sa, staff):
        rid, pid = _mk(sa)
        r = sa.post(f"{API}/re/residents/{rid}/archive", json={"reason": "lost_contact"})
        assert r.status_code == 200, r.text
        assert r.json()["closed"]["moved_to_archived_funds"] == {"checking": 60, "savings": 40}
        assert _bal(sa, rid) == (0, 0)
        b = sa.get(f"{API}/fin/residents/{rid}/balances").json()
        assert b["total"] == 0
        f = sa.get(f"{API}/fin/archived-funds").json()
        mine = [x for x in f["funds"] if x["resident_id"] == rid]
        assert len(mine) == 2 and all(x["status"] == "held" for x in mine)
        assert "held_total" in f and "owed_total" in f
        ids = [x["id"] for x in mine]
        assert staff.post(f"{API}/fin/archived-funds/redirect", json={"ids": ids, "to": "program_fee"}).status_code == 403
        assert sa.post(f"{API}/fin/archived-funds/redirect", json={"ids": ids, "to": "bogus"}).status_code == 422
        pf_before = sa.get(f"{API}/fin/residents/{rid}/balances").json()["balances"].get("program_fee", 0)
        d = sa.post(f"{API}/fin/archived-funds/redirect", json={"ids": ids, "to": "program_fee"})
        assert d.status_code == 200 and d.json()["done"] == 2, d.text
        allf = [x for x in sa.get(f"{API}/fin/archived-funds", params={"status": "all"}).json()["funds"] if x["resident_id"] == rid]
        assert all(x["status"] == "redirected" for x in allf)
        pf_after = sa.get(f"{API}/fin/residents/{rid}/balances").json()["balances"].get("program_fee", 0)
        print("program_fee before/after", pf_before, pf_after)
        assert round(pf_after - pf_before, 2) == 100
        # unarchive after redirect returns nothing
        u = sa.post(f"{API}/re/residents/{rid}/unarchive")
        assert u.status_code == 200
        assert _bal(sa, rid) == (0, 0)

    def test_archive_then_unarchive_restores(self, sa):
        rid, pid = _mk(sa)
        assert sa.post(f"{API}/re/residents/{rid}/archive", json={"reason": "lost_contact"}).status_code == 200
        assert _bal(sa, rid) == (0, 0)
        u = sa.post(f"{API}/re/residents/{rid}/unarchive")
        assert u.status_code == 200, u.text
        assert _bal(sa, rid) == (60, 40)
        allf = [x for x in sa.get(f"{API}/fin/archived-funds", params={"status": "all"}).json()["funds"] if x["resident_id"] == rid]
        assert len(allf) == 2 and all(x["status"] == "returned" for x in allf)
        # second archive cycle sweeps again
        r = sa.post(f"{API}/re/residents/{rid}/archive", json={"reason": "lost_contact"})
        assert r.json()["closed"]["moved_to_archived_funds"] == {"checking": 60, "savings": 40}
        assert _bal(sa, rid) == (0, 0)
        assert sa.post(f"{API}/re/residents/{rid}/unarchive").status_code == 200
        assert _bal(sa, rid) == (60, 40)

    def test_archived_resident_paycheck_archive_edge(self, sa):
        """Archive resident (funds swept) then archive paycheck -> balance goes negative? report value."""
        rid, pid = _mk(sa)
        sa.post(f"{API}/re/residents/{rid}/archive", json={"reason": "lost_contact"})
        sa.post(f"{API}/archive/items/paychecks/archive", json={"ids": [pid]})
        print("balances after resident+paycheck archive:", _bal(sa, rid))
        sa.post(f"{API}/re/residents/{rid}/unarchive")
        print("balances after resident unarchive (paycheck still archived):", _bal(sa, rid))
        sa.post(f"{API}/archive/items/paychecks/unarchive", json={"ids": [pid]})
        print("balances after paycheck unarchive:", _bal(sa, rid))
        assert _bal(sa, rid) == (60, 40)
