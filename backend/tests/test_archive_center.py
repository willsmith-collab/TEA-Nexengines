# Archive Center: kinds, items views, group archive/unarchive (flag + status + resident kinds), SA hard delete + resident purge
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
A = f"{BASE_URL}/api/archive"
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
STAFF = {"email": "heather@theexchangealliance.org", "password": "TeaHeather#2026"}
PROTECTED = "11c36e04-c603-4f0b-81af-df5f81f1f002"


def _login(creds):
    r = requests.post(f"{BASE_URL}/api/auth/login", json=creds)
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


@pytest.fixture(scope="module")
def meta(sa):
    r = sa.get(f"{A}/kinds")
    assert r.status_code == 200, r.text
    return r.json()


def _mk_resident(sa, tag):
    r = sa.post(f"{BASE_URL}/api/re/residents", json={"first_name": f"TEST_AC{tag}", "last_name": uuid.uuid4().hex[:6]})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def res(sa, mdb):
    rid = _mk_resident(sa, "Main")
    yield rid
    # cleanup in case delete test did not run
    if mdb.re_residents.find_one({"id": rid}):
        sa.post(f"{A}/items/residents/archive", json={"ids": [rid], "reason": "left_voluntarily"})
        sa.post(f"{A}/items/residents/delete", json={"ids": [rid]})


# --- kinds ---
class TestKinds:
    def test_kinds_sa(self, meta):
        assert len(meta["kinds"]) == 25
        assert meta["can_delete"] is True
        assert len(meta["reasons"]) >= 5
        for k in meta["kinds"]:
            assert {"kind", "label", "group", "archived", "active", "all"} <= set(k)
            assert k["active"] + k["archived"] == k["all"] or k["active"] == 0

    def test_kinds_staff_403(self, staff):
        assert staff.get(f"{A}/kinds").status_code == 403
        assert staff.get(f"{A}/items/paychecks").status_code == 403
        assert staff.post(f"{A}/items/paychecks/archive", json={"ids": ["x"]}).status_code == 403

    def test_unknown_kind_404(self, sa):
        assert sa.get(f"{A}/items/bogus").status_code == 404
        assert sa.post(f"{A}/items/bogus/archive", json={"ids": ["x"]}).status_code == 404

    def test_items_views(self, sa):
        for v in ("active", "archived", "all"):
            r = sa.get(f"{A}/items/residents", params={"view": v, "limit": 5})
            assert r.status_code == 200
            d = r.json()
            assert "total" in d and isinstance(d["items"], list)
            for it in d["items"]:
                assert {"id", "title", "subtitle", "date", "resident", "archived", "archived_at"} <= set(it)
                if v == "active":
                    assert it["archived"] is False
                if v == "archived":
                    assert it["archived"] is True

    def test_items_search(self, sa, res):
        r = sa.get(f"{A}/items/residents", params={"view": "all", "q": "TEST_ACMain"})
        assert r.status_code == 200
        assert any(x["id"] == res for x in r.json()["items"])

    def test_empty_ids_422(self, sa):
        assert sa.post(f"{A}/items/paychecks/archive", json={"ids": []}).status_code == 422


# --- flag kinds on TEST data ---
class TestFlagKinds:
    def _cycle(self, sa, kind, iid, list_fn):
        assert iid in list_fn(), f"{kind}: item not in normal list before archive"
        r = sa.post(f"{A}/items/{kind}/archive", json={"ids": [iid]})
        assert r.status_code == 200 and r.json()["archived"] == 1, r.text
        assert iid not in list_fn(), f"{kind}: archived item still in normal list"
        arch = sa.get(f"{A}/items/{kind}", params={"view": "archived", "limit": 200}).json()["items"]
        assert any(x["id"] == iid and x["archived"] for x in arch)
        r = sa.post(f"{A}/items/{kind}/archive", json={"ids": [iid]})
        assert r.json()["archived"] == 0  # already archived → skipped
        r = sa.post(f"{A}/items/{kind}/unarchive", json={"ids": [iid]})
        assert r.status_code == 200 and r.json()["unarchived"] == 1
        assert iid in list_fn(), f"{kind}: item not back after unarchive"

    def test_case_note(self, sa, res):
        n = sa.post(f"{BASE_URL}/api/re/case-notes", json={"resident_id": res, "body": "TEST_ note", "category": "general"})
        if n.status_code not in (200, 201):
            cats = sa.get(f"{BASE_URL}/api/re/case-notes", params={"resident_id": res}).json()["categories"]
            n = sa.post(f"{BASE_URL}/api/re/case-notes", json={"resident_id": res, "body": "TEST_ note", "category": cats[0]})
        assert n.status_code in (200, 201), n.text
        nid = n.json()["id"]
        self._cycle(sa, "case_notes", nid, lambda: [x["id"] for x in sa.get(f"{BASE_URL}/api/re/case-notes", params={"resident_id": res}).json()["notes"]])

    def test_paycheck(self, sa, res):
        p = sa.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": res, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                                                            "employer": "TEST_Employer", "gross_amount": 100, "split": {"checking": 100}})
        assert p.status_code in (200, 201), p.text
        self._cycle(sa, "paychecks", p.json()["id"], lambda: [x["id"] for x in sa.get(f"{BASE_URL}/api/fin/paychecks", params={"resident_id": res}).json()["paychecks"]])

    def test_event(self, sa, res):
        start = datetime.now(timezone.utc) + timedelta(days=9, hours=2)
        e = sa.post(f"{BASE_URL}/api/sch/events", json={"title": "TEST_ACEvent", "event_type": "case_management", "start_time": start.isoformat(),
                                                       "end_time": (start + timedelta(hours=1)).isoformat(), "assigned_resident_ids": [res],
                                                       "override": True, "confirm_warnings": True})
        assert e.status_code in (200, 201), e.text
        eid = e.json()["events"][0]["id"]
        self._cycle(sa, "events", eid, lambda: [x["id"] for x in sa.get(f"{BASE_URL}/api/sch/events", params={"resident_id": res}).json()["events"]])

    def test_vendor_real_restored(self, sa):
        vs = sa.get(f"{BASE_URL}/api/fin/vendors").json()
        vs = vs.get("vendors", vs) if isinstance(vs, dict) else vs
        if not vs:
            pytest.skip("no vendors")
        vid = vs[0]["id"]
        self._cycle(sa, "vendors", vid, lambda: [x["id"] for x in (lambda d: d.get("vendors", d) if isinstance(d, dict) else d)(sa.get(f"{BASE_URL}/api/fin/vendors").json())])

    def test_ledger_archive_keeps_balance(self, sa):
        rows = sa.get(f"{BASE_URL}/api/fin/transactions", params={"page_size": 5}).json()["items"]
        rows = [x for x in rows if x.get("resident_id") and x["resident_id"] != PROTECTED]
        if not rows:
            pytest.skip("no ledger rows")
        t = rows[0]
        rid = t["resident_id"]
        bal = lambda: sa.get(f"{BASE_URL}/api/fin/residents/{rid}/balances").json()["balances"]
        allb = lambda: {x["id"]: x["balances"] for x in sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "all"}).json()["residents"]}[rid]
        b0, a0 = bal(), allb()
        ledger = lambda: [x["id"] for x in sa.get(f"{BASE_URL}/api/fin/residents/{rid}/ledger", params={"page_size": 200}).json()["items"]]
        try:
            self._cycle_ledger = None
            r = sa.post(f"{A}/items/ledger/archive", json={"ids": [t["id"]]})
            assert r.json()["archived"] == 1
            assert t["id"] not in ledger()
            # New rule (iteration 100): archiving money DOES change balances; it must come back on unarchive
            assert r.json().get("ledger_rows_excluded") in (0, 1)
        finally:
            sa.post(f"{A}/items/ledger/unarchive", json={"ids": [t["id"]]})
        assert t["id"] in ledger()
        assert bal() == b0


# --- status kinds (memos/documents) on real records, restored ---
class TestStatusKinds:
    @pytest.mark.parametrize("kind,restore", [("memos", "open"), ("documents", "active")])
    def test_status_cycle(self, sa, mdb, kind, restore):
        coll = {"memos": "re_memos", "documents": "re_documents"}[kind]
        doc = mdb[coll].find_one({"status": restore, "archived": {"$ne": True}}, {"_id": 0, "id": 1})
        if not doc:
            pytest.skip(f"no {restore} {kind}")
        iid = doc["id"]
        try:
            r = sa.post(f"{A}/items/{kind}/archive", json={"ids": [iid]})
            assert r.json()["archived"] == 1
            d = mdb[coll].find_one({"id": iid})
            assert d["status"] == "archived" and d["archived"] is True
            act = [x["id"] for x in sa.get(f"{A}/items/{kind}", params={"view": "active", "limit": 200}).json()["items"]]
            assert iid not in act
        finally:
            r = sa.post(f"{A}/items/{kind}/unarchive", json={"ids": [iid]})
        assert r.json()["unarchived"] == 1
        d = mdb[coll].find_one({"id": iid})
        assert d["status"] == restore and d["archived"] is False


# --- residents kind + SA hard delete with purge ---
class TestResidentsAndDelete:
    def test_resident_archive_needs_reason(self, sa, res):
        assert sa.post(f"{A}/items/residents/archive", json={"ids": [res]}).status_code == 422
        assert sa.post(f"{A}/items/residents/archive", json={"ids": [res], "reason": "nope"}).status_code == 422

    def test_resident_archive_unarchive(self, sa, meta, mdb):
        rid = _mk_resident(sa, "Cycle")
        try:
            r = sa.post(f"{A}/items/residents/archive", json={"ids": [rid], "reason": meta["reasons"][0]["key"]})
            assert r.status_code == 200 and r.json()["archived"] == 1, r.text
            assert mdb.re_residents.find_one({"id": rid})["status"] == "archived"
            r = sa.post(f"{A}/items/residents/unarchive", json={"ids": [rid]})
            assert r.json()["unarchived"] == 1
            assert mdb.re_residents.find_one({"id": rid})["status"] == "active"
        finally:
            sa.post(f"{A}/items/residents/archive", json={"ids": [rid], "reason": meta["reasons"][0]["key"]})
            sa.post(f"{A}/items/residents/delete", json={"ids": [rid]})
        assert mdb.re_residents.find_one({"id": rid}) is None

    def test_delete_staff_403(self, staff, res):
        assert staff.post(f"{A}/items/residents/delete", json={"ids": [res]}).status_code == 403

    def test_delete_skips_active(self, sa, res, mdb):
        r = sa.post(f"{A}/items/residents/delete", json={"ids": [res]})
        assert r.status_code == 200 and r.json()["deleted"] == 0 and r.json()["skipped"] == 1
        assert mdb.re_residents.find_one({"id": res}) is not None

    def test_delete_resident_purges_linked(self, sa, res, mdb, meta):
        # linked data: case note, paycheck, event (solo) + group event with a buddy
        sa.post(f"{BASE_URL}/api/re/case-notes", json={"resident_id": res, "body": "TEST_ purge", "category": "general"})
        sa.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": res, "pay_period_start": "2026-01-08", "pay_period_end": "2026-01-14",
                                                       "employer": "TEST_Purge", "gross_amount": 50, "split": {"checking": 50}})
        buddy = _mk_resident(sa, "Buddy")
        start = datetime.now(timezone.utc) + timedelta(days=11, hours=4)
        g = sa.post(f"{BASE_URL}/api/sch/events", json={"title": "TEST_ACGroup", "event_type": "house_meeting", "start_time": start.isoformat(),
                                                       "end_time": (start + timedelta(hours=1)).isoformat(), "assigned_resident_ids": [res, buddy],
                                                       "override": True, "confirm_warnings": True})
        gid = g.json()["events"][0]["id"]
        before = {n: mdb[n].count_documents({"resident_id": res}) for n in mdb.list_collection_names()}
        assert before.get("re_case_notes", 0) >= 1 and before.get("fin_paychecks", 0) >= 1
        r = sa.post(f"{A}/items/residents/archive", json={"ids": [res], "reason": meta["reasons"][0]["key"]})
        assert r.json()["archived"] == 1
        log0 = mdb.sys_deletion_log.count_documents({})
        r = sa.post(f"{A}/items/residents/delete", json={"ids": [res]})
        assert r.status_code == 200, r.text
        d = r.json()
        print("delete response", d)
        assert d["deleted"] == 1 and isinstance(d["linked"], dict)
        assert d["linked"].get("re_case_notes", 0) >= 1 and d["linked"].get("fin_paychecks", 0) >= 1
        assert mdb.re_residents.find_one({"id": res}) is None
        left = {n: c for n in mdb.list_collection_names() if n not in ("users", "sys_deletion_log")
                if (c := mdb[n].count_documents({"resident_id": res}))}
        assert not left, f"linked docs left: {left}"
        assert mdb.sch_events.count_documents({"assigned_resident_ids": res}) == 0
        ge = mdb.sch_events.find_one({"id": gid})
        assert ge is not None and buddy in ge["assigned_resident_ids"]
        assert mdb.sys_deletion_log.count_documents({}) == log0 + 1
        lg = mdb.sys_deletion_log.find_one({"kind": "residents", "items.id": res})
        assert lg and lg["count"] == 1
        # cleanup buddy
        sa.post(f"{A}/items/residents/archive", json={"ids": [buddy], "reason": meta["reasons"][0]["key"]})
        assert sa.post(f"{A}/items/residents/delete", json={"ids": [buddy]}).json()["deleted"] == 1
        mdb.sch_events.delete_one({"id": gid, "title": "TEST_ACGroup"})

    def test_delete_flag_kind_only_archived(self, sa, mdb):
        rid = _mk_resident(sa, "Flag")
        p = sa.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": rid, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                                                            "employer": "TEST_Del", "gross_amount": 10, "split": {"checking": 10}}).json()["id"]
        assert sa.post(f"{A}/items/paychecks/delete", json={"ids": [p]}).json()["deleted"] == 0
        sa.post(f"{A}/items/paychecks/archive", json={"ids": [p]})
        assert sa.post(f"{A}/items/paychecks/delete", json={"ids": [p]}).json()["deleted"] == 1
        assert mdb.fin_paychecks.find_one({"id": p}) is None
        sa.post(f"{A}/items/residents/archive", json={"ids": [rid], "reason": "left_voluntarily"})
        r = sa.post(f"{A}/items/residents/delete", json={"ids": [rid]})
        if r.json()["deleted"] != 1:
            reasons = sa.get(f"{A}/kinds").json()["reasons"]
            sa.post(f"{A}/items/residents/archive", json={"ids": [rid], "reason": reasons[0]["key"]})
            sa.post(f"{A}/items/residents/delete", json={"ids": [rid]})
