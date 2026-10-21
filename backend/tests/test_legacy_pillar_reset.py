# New pillar structure: legacy_pillars_reset_v1 migration, legacy items hidden everywhere, Week-1 single assign, assign-all.
# Writes only on Z- residents; cleans up the assignments it creates.
import asyncio
import os

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
QA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
Z_HEATHER = "988b98c4-307f-495f-bda3-7bdfd2fc0680"  # already has all 4 week-1
Z_ANDREW = "deca1816-c1e9-46b7-8105-fec506831842"   # assign-all target (cleaned up)
Z_WILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"     # single assign target (cleaned up)
PILLARS = ["PILLAR_1_INNER", "PILLAR_2_VOCATION", "PILLAR_3_SPIRIT", "PILLAR_4_DAILY"]


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


def _db():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


async def _cleanup(rid):
    db = _db()
    ids = await db.re_pillar_assignments.distinct("id", {"resident_id": rid, "archived": {"$ne": True}})
    await db.re_pillar_assignments.delete_many({"resident_id": rid, "archived": {"$ne": True}})
    await db.re_homework_tasks.delete_many({"resident_id": rid, "archived": {"$ne": True}})
    return ids


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{BASE}/auth/login", json=QA)
    assert r.status_code == 200, r.text
    t = r.json().get("token") or r.json().get("access_token")
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    for rid in (Z_ANDREW, Z_WILL):
        _run(_cleanup(rid))
    yield
    for rid in (Z_ANDREW, Z_WILL):
        _run(_cleanup(rid))
    for rid in (Z_ANDREW, Z_WILL):  # recompute state through API
        requests.get(f"{BASE}/re/residents/{rid}/pillar-summary", headers=_hdr())


def _hdr():
    t = requests.post(f"{BASE}/auth/login", json=QA).json()
    return {"Authorization": f"Bearer {t.get('token') or t.get('access_token')}"}


# --- migration ---
class TestMigration:
    def test_migration_ran_once(self):
        async def q():
            db = _db()
            return (await db.sys_migrations.count_documents({"key": "legacy_pillars_reset_v1"}),
                    await db.sys_migrations.find_one({"key": "legacy_pillars_reset_v1"}, {"_id": 0}))
        n, doc = _run(q())
        assert n == 1
        assert doc["assignments"] == 557 and doc["homework"] == 913

    def test_all_legacy_tagged(self):
        async def q():
            db = _db()
            out = {}
            for c in ("re_pillar_assignments", "re_homework_tasks"):
                out[c] = await db[c].count_documents({"archived": True, "legacy": True, "archive_reason": "legacy_pillars"})
            out["note"] = await db.re_pillar_assignments.count_documents({"legacy": True, "archive_note": {"$regex": "Legacy"}})
            return out
        o = _run(q())
        assert o["re_pillar_assignments"] == 557
        assert o["re_homework_tasks"] == 913
        assert o["note"] == 557

    def test_active_residents_progress_zeroed_except_new(self):
        async def q():
            db = _db()
            act = await db.re_residents.distinct("id", {"status": "active"})
            bad = []
            async for s in db.re_participant_state.find({"resident_id": {"$in": act}}, {"_id": 0}):
                if s["resident_id"] in (Z_HEATHER, Z_ANDREW, Z_WILL):
                    continue
                if any((v or {}).get("last_week", 0) != 0 for v in (s.get("pillar_progress") or {}).values()):
                    bad.append(s["resident_id"])
            return bad
        assert _run(q()) == []


# --- archive center ---
class TestArchiveCenter:
    @pytest.mark.parametrize("kind,count", [("pillar_work", 557), ("homework", 913)])
    def test_archive_lists_legacy(self, H, kind, count):
        r = requests.get(f"{BASE}/archive/items/{kind}", params={"view": "archived", "limit": 5}, headers=H)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["total"] >= count
        assert d["items"] and all(i["archived"] for i in d["items"])
        assert any("legacy" in (i.get("archived_by") or "").lower() for i in d["items"])
        print("sample item:", d["items"][0])

    def test_archive_item_exposes_legacy_note(self, H):
        r = requests.get(f"{BASE}/archive/items/pillar_work", params={"view": "archived", "limit": 3}, headers=H)
        it = r.json()["items"][0]
        blob = str(it).lower()
        assert "legacy" in blob and ("note" in it or "archive_note" in it or "legacy pillar structure" in blob), it

    def test_kinds_counts(self, H):
        r = requests.get(f"{BASE}/archive/kinds", headers=H)
        k = {x["kind"]: x for x in r.json()["kinds"]}
        assert k["pillar_work"]["archived"] >= 557
        assert k["homework"]["archived"] >= 913


# --- legacy hidden from live views ---
class TestHidden:
    def test_pillar_summary_no_legacy(self, H):
        r = requests.get(f"{BASE}/re/residents/{Z_ANDREW}/pillar-summary", headers=H)
        assert r.status_code == 200
        d = r.json()
        assert d["assignments"] == [] and d["homework"] == []
        assert all(v["last_week"] == 0 for v in d["participant_state"]["pillar_progress"].values())

    def test_pillar_summary_heather_only_week1(self, H):
        d = requests.get(f"{BASE}/re/residents/{Z_HEATHER}/pillar-summary", headers=H).json()
        assert len(d["assignments"]) == 4
        assert {a["program_week"] for a in d["assignments"]} == {1}
        assert not any(a.get("legacy") for a in d["assignments"] + d["homework"])

    def test_pillar_board_no_legacy(self, H):
        r = requests.get(f"{BASE}/re/pillar-board", headers=H)
        assert r.status_code == 200
        txt = r.text
        d = r.json()
        rows = d.get("rows") or d.get("residents") or []
        print("board keys:", list(d.keys())[:10], "rows", len(rows))
        non_z = [x for x in rows if x.get("resident_id") not in (Z_HEATHER, Z_ANDREW, Z_WILL)]
        # any non-Z row must have no pillar work data
        for x in non_z:
            s = str({k: v for k, v in x.items() if k not in ("name", "resident_id", "archived")})
            assert "pending" not in s and "staff_assessed" not in s and "resident_submitted" not in s, x
        assert txt

    def test_problems_no_legacy_pillar(self, H):
        r = requests.get(f"{BASE}/problems", headers=H)
        assert r.status_code == 200
        d = r.json()
        pr = [p for p in d["problems"] if p["code"] in ("pillar_review", "homework_overdue", "overdue_homework", "hw_overdue")]
        print("counts:", d["counts"])
        assert pr == [], pr[:3]

    def test_resident_dashboard_pillar_cards(self, H):
        r = requests.get(f"{BASE}/re/resident-dashboard", headers=H)
        assert r.status_code == 200
        cards = {c["key"]: c for c in r.json().get("cards", [])}
        pv = cards["pillar_verification"]
        assert pv["need_count"] == 0 and pv["done_count"] == 0

    def test_nexos_pillar_kpis_exclude_legacy(self):
        kp = {k["id"]: k["value"] for k in requests.get(f"{BASE}/nex-os/kpis", params={"vertical": "pillar_engine"}).json()["kpis"]}
        assert kp["awaiting"] == 0, kp  # no live submitted assignments exist after the reset
        assert kp["open_tasks"] <= 8, kp

    def test_nexos_capability_pillar_review_excludes_legacy(self):
        m = requests.get(f"{BASE}/nex-os/capability-metrics").json()
        assert str(m).find("'cap_pillar_board': {'metric': '0 TO REVIEW'") >= 0, str(m)[:300]

    def test_card_summary_hw(self, H):
        r = requests.get(f"{BASE}/re/residents/{Z_ANDREW}/cards", headers=H)
        assert r.status_code == 200
        print("cards:", str(r.json())[:400])

    def test_pillar_health_counts_exclude_legacy(self, H):
        r = requests.get(f"{BASE}/re/pillar-health", headers=H)
        assert r.status_code == 200
        per = r.json()["pillars"]
        total = sum(p["pending"] + p["resident_submitted"] + p["staff_assessed"] for p in per)
        print("pillar-health per:", per)
        assert total <= 8, f"pillar-health counts include legacy items: {total}"

    def test_portal_homework_no_legacy(self, H):
        async def mint():
            from resident_engine.portal import issue_token
            return await issue_token(_db(), Z_WILL, {"name": "qa"})
        tok = _run(mint())["token"]
        hw = requests.get(f"{BASE}/lp/portal/resident/homework", params={"token": tok}).json()
        assert hw["tallies"]["total"] == 0
        sts = requests.get(f"{BASE}/lp/portal/resident/sts-assignments", params={"token": tok}).json()
        assert sts["rows"] == []
        p = requests.get(f"{BASE}/re/portal", params={"token": tok})
        assert p.status_code == 200
        print("portal keys", list(p.json().keys()))
        assert not p.json().get("open_assignments") and not p.json().get("assignments")


# --- assign ---
class TestAssign:
    def test_single_assign_week1(self, H):
        r = requests.post(f"{BASE}/re/residents/{Z_WILL}/pillar-assignments", json={"pillar_id": "PILLAR_1_INNER"}, headers=H)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["assignment"]["program_week"] == 1
        assert d["homework_task"]["title"].startswith("Week 1")
        s = requests.get(f"{BASE}/re/residents/{Z_WILL}/pillar-summary", headers=H).json()
        assert len(s["assignments"]) == 1

    def test_assign_all_409_when_open_single(self, H):
        r = requests.post(f"{BASE}/re/residents/{Z_WILL}/pillar-assignments/assign-all", headers=H)
        assert r.status_code == 409
        assert "Still open" in r.json()["detail"]

    def test_assign_all_409_heather(self, H):
        r = requests.post(f"{BASE}/re/residents/{Z_HEATHER}/pillar-assignments/assign-all", headers=H)
        assert r.status_code == 409
        det = r.json()["detail"]
        print(det)
        assert det.count(",") == 3

    def test_assign_all_creates_4_week1(self, H):
        r = requests.post(f"{BASE}/re/residents/{Z_ANDREW}/pillar-assignments/assign-all", headers=H)
        assert r.status_code == 201, r.text
        a = r.json()["assignments"]
        assert len(a) == 4
        assert sorted(x["pillar_id"] for x in a) == PILLARS
        assert all(x["program_week"] == 1 and x["status"] == "pending" for x in a)
        s = requests.get(f"{BASE}/re/residents/{Z_ANDREW}/pillar-summary", headers=H).json()
        assert len(s["assignments"]) == 4 and len(s["homework"]) == 4
        r2 = requests.post(f"{BASE}/re/residents/{Z_ANDREW}/pillar-assignments/assign-all", headers=H)
        assert r2.status_code == 409

    def test_assign_all_unknown_resident(self, H):
        r = requests.post(f"{BASE}/re/residents/does-not-exist/pillar-assignments/assign-all", headers=H)
        assert r.status_code == 404

    def test_assign_all_requires_auth(self):
        r = requests.post(f"{BASE}/re/residents/{Z_ANDREW}/pillar-assignments/assign-all")
        assert r.status_code in (401, 403)
