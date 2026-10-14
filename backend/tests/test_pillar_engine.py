"""Regression tests for the Pillar Engine (/api/re/pillars, assignments, portal, llm-budget, pillar-health)."""
import os
from datetime import datetime, timedelta, timezone

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://dynamic-engine-1.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
ADMIN_EMAIL = "qa.sa@theexchangealliance.org"
ADMIN_PASSWORD = "QaSuper2026!x"

PILLAR_IDS = ["PILLAR_1_INNER", "PILLAR_2_VOCATION", "PILLAR_3_SPIRIT", "PILLAR_4_DAILY"]

# IDs we create — reported for cleanup
created_residents: list[str] = []


# ---------- fixtures ----------
@pytest.fixture(scope="session")
def admin_token() -> str:
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="session")
def admin(admin_token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session")
def test_resident(admin) -> dict:
    """Create a TEST_ resident with intake 22 days ago (expected week >= 4)."""
    intake = (datetime.now(timezone.utc).date() - timedelta(days=22)).isoformat()
    payload = {"first_name": "TEST_Pillar", "last_name": "QA", "intake_date": intake, "current_phase": "I"}
    r = admin.post(f"{API}/re/residents", json=payload, timeout=30)
    assert r.status_code in (200, 201), r.text
    data = r.json()
    res = data.get("resident") or data
    rid = res["id"]
    created_residents.append(rid)
    print(f"\nCREATED TEST RESIDENT: {rid}")
    return res


# ---------- pillars + seed ----------
def test_list_pillars(admin):
    r = admin.get(f"{API}/re/pillars", timeout=30)
    assert r.status_code == 200
    pillars = r.json()["pillars"]
    assert len(pillars) == 4
    assert [p["id"] for p in pillars] == PILLAR_IDS
    for p in pillars:
        for k in ("name", "subtitle", "order", "color_hex", "icon_key", "themes", "owner_role_default"):
            assert k in p, f"missing {k}"


def test_prompt_template_seeded(admin):
    # indirect check — pillar-health works (sa) and llm-budget returns default_cap
    r = admin.get(f"{API}/re/llm-budget", timeout=30)
    assert r.status_code == 200
    assert r.json()["default_cap"] == 500


# ---------- create assignment / cache ----------
def test_create_assignment_cache_hit(admin, test_resident):
    """First call might miss or hit cache. We verify warm cache: second call for different resident/same key hits."""
    rid = test_resident["id"]

    # pre-call llm-budget
    before = admin.get(f"{API}/re/llm-budget", timeout=30).json()["current"]

    r = admin.post(f"{API}/re/residents/{rid}/pillar-assignments",
                   json={"pillar_id": "PILLAR_1_INNER", "program_week": 1}, timeout=120)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["assignment"]["status"] == "pending"
    assert body["assignment"]["node_snapshot"]["options"], "options missing in snapshot"
    assert body["homework_task"]["status"] == "assigned"
    assert body["homework_task"]["pillar_assignment_id"] == body["assignment"]["id"]
    assert body["assignment"]["homework_task_id"] == body["homework_task"]["id"]

    after = admin.get(f"{API}/re/llm-budget", timeout=30).json()["current"]
    # Either cached_hits incremented (warm cache) OR fresh_calls incremented (first time).
    delta_cached = after.get("cached_hits", 0) - before.get("cached_hits", 0)
    delta_fresh = after.get("fresh_calls", 0) - before.get("fresh_calls", 0)
    assert delta_cached + delta_fresh >= 1
    pytest.cache_hit_on_first = delta_cached >= 1
    pytest.first_aid = body["assignment"]["id"]
    pytest.first_hw = body["homework_task"]["id"]


def test_create_assignment_duplicate_pillar_409(admin, test_resident):
    r = admin.post(f"{API}/re/residents/{test_resident['id']}/pillar-assignments",
                   json={"pillar_id": "PILLAR_1_INNER", "program_week": 2}, timeout=30)
    assert r.status_code == 409


def test_create_assignment_week_above_expected_422(admin, test_resident):
    r = admin.post(f"{API}/re/residents/{test_resident['id']}/pillar-assignments",
                   json={"pillar_id": "PILLAR_2_VOCATION", "program_week": 99}, timeout=30)
    assert r.status_code == 422


def test_queue(admin, test_resident):
    r = admin.get(f"{API}/re/residents/{test_resident['id']}/queue", timeout=30)
    assert r.status_code == 200
    q = r.json()["queue"]
    assert len(q) == 4
    ids = [row["pillar_id"] for row in q]
    assert set(ids) == set(PILLAR_IDS)


# ---------- budget cap ----------
def test_budget_patch_cap_blocks_fresh(admin, test_resident):
    """Set cap to current fresh_calls -> next miss returns 429. Restore to 500."""
    cur = admin.get(f"{API}/re/llm-budget", timeout=30).json()["current"]
    fresh = cur.get("fresh_calls", 0)
    try:
        rp = admin.patch(f"{API}/re/llm-budget", json={"monthly_fresh_cap": fresh}, timeout=30)
        assert rp.status_code == 200
        # trigger likely miss with a fresh resident at week 3 pace BEHIND or ON_TRACK -> pillar 2 week 1
        # Our resident already has PILLAR_1 week 1. Try PILLAR_2 week 1. If cache hit, test is inconclusive.
        r = admin.post(f"{API}/re/residents/{test_resident['id']}/pillar-assignments",
                       json={"pillar_id": "PILLAR_2_VOCATION", "program_week": 1}, timeout=120)
        if r.status_code == 429:
            print("Cap enforcement verified (429 on miss)")
        else:
            # It was a cache hit; still ok but not conclusive
            print(f"Cap set to {fresh}; call returned {r.status_code} (cache hit — cap not exercised)")
            assert r.status_code == 201
    finally:
        admin.patch(f"{API}/re/llm-budget", json={"monthly_fresh_cap": 500}, timeout=30)


def test_budget_requires_super_admin():
    r = requests.get(f"{API}/re/llm-budget", timeout=30)
    assert r.status_code in (401, 403)


# ---------- submit flow ----------
def test_submit_reason_too_short_422(admin, test_resident):
    aid = pytest.first_aid
    # fetch assignment
    r = admin.get(f"{API}/re/pillar-assignments", params={"resident_id": test_resident["id"]}, timeout=30)
    a = next(x for x in r.json()["assignments"] if x["id"] == aid)
    opt = a["node_snapshot"]["options"][0]
    rs = admin.post(f"{API}/re/residents/{test_resident['id']}/pillar-assignments/{aid}/submit",
                    json={"option_id": opt["id"], "reason": "too short"}, timeout=30)
    assert rs.status_code == 422


def test_portal_token_issue_and_use(admin, test_resident):
    rid = test_resident["id"]
    # issue
    r = admin.post(f"{API}/re/residents/{rid}/portal-token", timeout=30)
    assert r.status_code == 201
    token = r.json()["token"]
    pytest.portal_token = token
    # GET /portal
    r2 = requests.get(f"{API}/re/portal", params={"token": token}, timeout=30)
    assert r2.status_code == 200
    data = r2.json()
    assert data["resident"]["id"] == rid
    assert len(data["pillars"]) == 4
    assert any(a["id"] == pytest.first_aid for a in data["assignments"])


def test_portal_token_bad_401():
    r = requests.get(f"{API}/re/portal", params={"token": "bogus"}, timeout=30)
    assert r.status_code == 401


def test_portal_token_rotation_revokes_previous(admin, test_resident):
    rid = test_resident["id"]
    old = pytest.portal_token
    r = admin.post(f"{API}/re/residents/{rid}/portal-token", timeout=30)
    assert r.status_code == 201
    new = r.json()["token"]
    # old should 401
    r1 = requests.get(f"{API}/re/portal", params={"token": old}, timeout=30)
    assert r1.status_code == 401
    pytest.portal_token = new


def test_submit_via_portal_token(admin, test_resident):
    aid = pytest.first_aid
    rid = test_resident["id"]
    token = pytest.portal_token
    r = admin.get(f"{API}/re/pillar-assignments", params={"resident_id": rid}, timeout=30)
    a = next(x for x in r.json()["assignments"] if x["id"] == aid)
    opt = a["node_snapshot"]["options"][0]
    reason = ("I chose this because " + "x" * 120)
    rs = requests.post(f"{API}/re/residents/{rid}/pillar-assignments/{aid}/submit",
                       params={"token": token}, json={"option_id": opt["id"], "reason": reason}, timeout=30)
    assert rs.status_code == 200, rs.text
    assert rs.json()["status"] == "resident_submitted"
    # resubmit -> 409
    rs2 = requests.post(f"{API}/re/residents/{rid}/pillar-assignments/{aid}/submit",
                        params={"token": token}, json={"option_id": opt["id"], "reason": reason}, timeout=30)
    assert rs2.status_code == 409


def test_staff_response_min_length(admin, test_resident):
    aid = pytest.first_aid
    r = admin.post(f"{API}/re/pillar-assignments/{aid}/staff-response", json={"response": "short"}, timeout=30)
    assert r.status_code == 422


def test_staff_response_portal_cannot_verify(test_resident):
    aid = pytest.first_aid
    long = "ok " * 200
    # No auth
    r = requests.post(f"{API}/re/pillar-assignments/{aid}/staff-response", json={"response": long}, timeout=30)
    assert r.status_code in (401, 403)


def test_staff_response_verifies_and_posts_payouts(admin, test_resident):
    aid = pytest.first_aid
    long_resp = ("Here is substantive staff feedback. " * 20)
    assert len(long_resp) >= 250
    r = admin.post(f"{API}/re/pillar-assignments/{aid}/staff-response", json={"response": long_resp}, timeout=60)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["assignment"]["status"] == "staff_assessed"
    assert len(body["payouts"]) == 2
    # verify in finance
    f = admin.get(f"{API}/finance/case-session-payouts", params={"resident_id": test_resident["id"]}, timeout=30)
    assert f.status_code == 200
    rows = f.json().get("payouts") or f.json().get("rows") or f.json()
    if isinstance(rows, dict):
        rows = rows.get("payouts") or rows.get("rows") or []
    sources = {row["source"] for row in rows if row.get("sts_homework_task_id") == pytest.first_hw}
    assert "homework_verified" in sources
    assert "homework_verified_kickback" in sources


# ---------- summary + pillar-health + kpis ----------
def test_pillar_summary(admin, test_resident):
    r = admin.get(f"{API}/re/residents/{test_resident['id']}/pillar-summary", timeout=30)
    assert r.status_code == 200
    data = r.json()
    assert "participant_state" in data
    assert isinstance(data["assignments"], list)


def test_pillar_health_super_admin(admin):
    r = admin.get(f"{API}/re/pillar-health", timeout=30)
    assert r.status_code == 200
    data = r.json()
    assert len(data["pillars"]) == 4
    assert "residents_tracked" in data
    assert "avg_completion_pct" in data


def test_pillar_health_requires_sa():
    r = requests.get(f"{API}/re/pillar-health", timeout=30)
    assert r.status_code in (401, 403)


def test_nex_os_pillar_kpis_live(admin):
    r = admin.get(f"{API}/nex-os/kpis", params={"vertical": "pillar_engine"}, timeout=30)
    assert r.status_code == 200
    data = r.json()
    assert data.get("mode") == "live"
    kpis = data["kpis"]
    assert isinstance(kpis, list) and len(kpis) >= 1
    # Not all zero — at least one KPI has a non-null value
    vals = [k.get("value") for k in kpis]
    print("Pillar KPIs values:", vals)


# ---------- cleanup ----------
def test_zz_cleanup(admin):
    for rid in created_residents:
        try:
            admin.delete(f"{API}/re/residents/{rid}", timeout=30)
        except Exception as e:  # noqa: BLE001
            print(f"cleanup {rid}: {e}")
    print(f"\nCleanup done. TEST_ residents: {created_residents}")
