"""Clear-as-mistake (super admin): /api/re/mistakes list / preview / clear (records + 7-day override) / restore, dashboard pills + session areas.
Every clear created here is restored at the end of each test. The 38 migration clears are never touched."""
import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
AMBER = "1cfca123-2931-4e58-aa8c-b5077754e48f"
AMBER_ROW = "fc3b581a-21c7-424e-9dcc-878da7a1e20f"
TMP_EMAIL = "test_nonsa_mistakes@example.com"
CREATED = []


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json=SA, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    yield ss
    for cid in CREATED:  # safety net
        ss.post(f"{API}/re/mistakes/clears/{cid}/restore", timeout=30)


def dash(s):
    r = s.get(f"{API}/re/resident-dashboard", timeout=60)
    assert r.status_code == 200
    return {c["key"]: c for c in r.json()["cards"]}


def pill(s, key, rid):
    c = dash(s)[key]
    for side in ("need", "done"):
        for p in c[side]:
            if p["id"] == rid:
                return side, p["text"]
    return None, None


def first_need(s, key):
    need = dash(s)[key]["need"]
    if not need:
        pytest.skip(f"nobody in need for {key}")
    return need[0]["id"]


def do_clear(s, rid, key, ids, reason="TEST_ clear by QA"):
    r = s.post(f"{API}/re/mistakes/{rid}/{key}", json={"ids": ids, "reason": reason}, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    CREATED.append(d["id"])
    return d


def restore(s, cid):
    r = s.post(f"{API}/re/mistakes/clears/{cid}/restore", timeout=60)
    assert r.status_code == 200, r.text
    if cid in CREATED:
        CREATED.remove(cid)


# ---- list + migration ----
class TestListAndMigration:
    def test_list_has_migration_clears(self, s):
        r = s.get(f"{API}/re/mistakes", timeout=30)
        assert r.status_code == 200
        rows = r.json()["clears"]
        mig = [c for c in rows if c["reason"].startswith("Rent period starts before move-in") and not c["restored_at"]]
        assert len(mig) >= 30
        n = sum(len(c["records"]) for c in rows if c["key"] == "rent" and not c["restored_at"])
        assert n >= 38, n
        assert all("resident_name" in c and "_id" not in c for c in rows)

    def test_rent_card_need_zero(self, s):
        assert dash(s)["rent"]["need_count"] == 0

    def test_amber_rent_preview(self, s):
        r = s.get(f"{API}/re/mistakes/{AMBER}/rent", timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["override_days"] == 7
        assert AMBER_ROW not in [x["id"] for x in d["records"]]
        assert any(AMBER_ROW in [x["id"] for x in c["records"]] and not c["restored_at"] for c in d["history"])


# ---- validation ----
class TestValidation:
    def test_short_reason_422(self, s):
        r = s.post(f"{API}/re/mistakes/{AMBER}/schedule", json={"ids": [], "reason": "abc "}, timeout=30)
        assert r.status_code == 422

    def test_unknown_ids_409(self, s):
        r = s.post(f"{API}/re/mistakes/{AMBER}/rent", json={"ids": ["nope-id"], "reason": "TEST_ unknown"}, timeout=30)
        assert r.status_code == 409

    def test_unknown_resident_404(self, s):
        r = s.post(f"{API}/re/mistakes/not-a-resident/schedule", json={"ids": [], "reason": "TEST_ unknown"}, timeout=30)
        assert r.status_code == 404

    def test_restore_unknown_404(self, s):
        assert s.post(f"{API}/re/mistakes/clears/nope/restore", timeout=30).status_code == 404

    def test_no_auth(self):
        assert requests.get(f"{API}/re/mistakes", timeout=30).status_code in (401, 403)

    def test_non_sa_403(self, s):
        r = s.post(f"{API}/admin/users", json={"name": "TEST NonSA", "email": TMP_EMAIL, "password": "TestNonSa2026!x"}, timeout=30)
        if r.status_code not in (200, 201):
            pytest.skip(f"cannot create staff: {r.status_code} {r.text[:200]}")
        uid = (r.json().get("user") or r.json()).get("id")
        try:
            lr = requests.post(f"{API}/auth/login", json={"email": TMP_EMAIL, "password": "TestNonSa2026!x"}, timeout=30)
            if lr.status_code != 200:
                pytest.skip(f"temp login failed {lr.status_code}")
            h = {"Authorization": f"Bearer {lr.json()['token']}"}
            role = lr.json()["user"].get("role")
            assert role != "super_admin"
            assert requests.get(f"{API}/re/mistakes", headers=h, timeout=30).status_code == 403
            assert requests.get(f"{API}/re/mistakes/{AMBER}/rent", headers=h, timeout=30).status_code == 403
            assert requests.post(f"{API}/re/mistakes/{AMBER}/schedule", headers=h, json={"ids": [], "reason": "TEST_ nonsa"}, timeout=30).status_code == 403
            assert requests.post(f"{API}/re/mistakes/clears/nope/restore", headers=h, timeout=30).status_code == 403
        finally:
            s.delete(f"{API}/admin/users/{uid}", timeout=30)


# ---- override (record-less) keys ----
@pytest.mark.parametrize("key", ["schedule", "room", "review", "portal", "weekly_checkin"])
def test_override_roundtrip(s, key):
    rid = first_need(s, key)
    before = pill(s, key, rid)
    assert before[0] == "need"
    d = do_clear(s, rid, key, [], reason=f"TEST_ override {key}")
    assert d["override"] is True and d["expires_at"] and d["records"] == []
    side, text = pill(s, key, rid)
    assert side == "done" and text.startswith("Cleared as mistake · TEST_ override"), (side, text)
    restore(s, d["id"])
    assert pill(s, key, rid)[0] == "need"
    assert s.post(f"{API}/re/mistakes/clears/{d['id']}/restore", timeout=30).status_code == 404


# ---- record-based keys ----
def _count_text(t):
    return int(t.split()[0])


def test_incidents_records(s):
    rid = first_need(s, "incidents")
    recs = s.get(f"{API}/re/mistakes/{rid}/incidents", timeout=30).json()["records"]
    assert recs
    n0 = _count_text(pill(s, "incidents", rid)[1])
    d = do_clear(s, rid, "incidents", [recs[0]["id"]])
    assert d["override"] is False and len(d["records"]) == 1
    left = s.get(f"{API}/re/mistakes/{rid}/incidents", timeout=30).json()["records"]
    assert recs[0]["id"] not in [x["id"] for x in left]
    side, t = pill(s, "incidents", rid)
    assert (side == "done") if n0 == 1 else _count_text(t) == n0 - 1
    restore(s, d["id"])
    assert _count_text(pill(s, "incidents", rid)[1]) == n0


def test_memos_records(s):
    rid = first_need(s, "memos")
    recs = s.get(f"{API}/re/mistakes/{rid}/memos", timeout=30).json()["records"]
    assert recs
    d = do_clear(s, rid, "memos", [x["id"] for x in recs])
    assert pill(s, "memos", rid)[0] == "done"
    restore(s, d["id"])
    assert pill(s, "memos", rid)[0] == "need"


def test_money_records(s):
    rid = first_need(s, "money")
    recs = s.get(f"{API}/re/mistakes/{rid}/money", timeout=30).json()["records"]
    assert recs and all(r["kind"] == "owed_line" for r in recs)
    n0 = _count_text(pill(s, "money", rid)[1])
    d = do_clear(s, rid, "money", [recs[0]["id"]])
    side, t = pill(s, "money", rid)
    assert (side == "done") if n0 == 1 else _count_text(t) == n0 - 1, t
    restore(s, d["id"])
    assert _count_text(pill(s, "money", rid)[1]) == n0


def test_intake_records(s):
    rid = first_need(s, "intake")
    recs = s.get(f"{API}/re/mistakes/{rid}/intake", timeout=30).json()["records"]
    assert recs
    t0 = pill(s, "intake", rid)[1]
    d = do_clear(s, rid, "intake", [x["id"] for x in recs])
    assert pill(s, "intake", rid)[0] == "done"
    restore(s, d["id"])
    assert pill(s, "intake", rid) == ("need", t0)


def test_pillars_records(s):
    """Voiding pillar assignments as a mistake: the pillar pill should not turn into a NEW red alert."""
    rows = [p for p in dash(s)["pillar_assignment"]["done"]]
    rid = None
    for p in rows + dash(s)["case_mgmt"]["need"]:
        recs = s.get(f"{API}/re/mistakes/{p['id']}/case_mgmt", timeout=30).json()["records"]
        if recs:
            rid = p["id"]
            break
    if not rid:
        pytest.skip("no resident with pillar assignments")
    before = {k: pill(s, k, rid) for k in ("case_mgmt", "pillar_assignment")}
    d = do_clear(s, rid, "case_mgmt", [x["id"] for x in recs])
    after = {k: pill(s, k, rid) for k in ("case_mgmt", "pillar_assignment")}
    restore(s, d["id"])
    assert {k: pill(s, k, rid) for k in before} == before
    print("PILLAR before", before, "after", after)
    assert after["case_mgmt"][0] == "done", f"case_mgmt still red after clearing its records: {after}"


# ---- session areas ----
def test_session_areas_questions_override(s):
    r = s.get(f"{API}/re/checkins", timeout=30)
    rec = next((c for c in r.json()["records"] if c["status"] == "draft"), None)
    if not rec:
        pytest.skip("no draft check-in")
    cid, rid = rec["id"], rec["resident_id"]
    areas = {a["key"]: a for a in s.get(f"{API}/re/checkins/{cid}/areas", timeout=60).json()["areas"]}
    for key in ("questions", "schedule"):
        if areas[key]["ok"]:
            continue
        d = do_clear(s, rid, key, [], reason=f"TEST_ session {key}")
        a = {x["key"]: x for x in s.get(f"{API}/re/checkins/{cid}/areas", timeout=60).json()["areas"]}[key]
        restore(s, d["id"])
        assert a["ok"] is True and "Cleared as mistake" in a["text"], a
        b = {x["key"]: x for x in s.get(f"{API}/re/checkins/{cid}/areas", timeout=60).json()["areas"]}[key]
        assert b["ok"] is False
