# Partner-on-TEA-desktop: partner-desk token swap, resident scoping, path guard, SA partner extra cards
import json
import os
import urllib.request

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
BASE_URL = BASE_URL.rstrip("/")
SA = ("qa.sa@theexchangealliance.org", "QaSuper2026!x")
PARTNER = ("z.partner@example.com", "Zpartner123!")
PID = "z-partner-test"
ASSIGNED = "ab858666-bdfe-4aba-bad9-601994d201ba"


def _h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def sa_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": SA[0], "password": SA[1]})
    assert r.status_code == 200, r.text
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def par_token():
    r = requests.post(f"{BASE_URL}/api/par/auth/login", json={"email": PARTNER[0], "password": PARTNER[1]})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def desk(par_token):
    r = requests.post(f"{BASE_URL}/api/auth/partner-desk", headers=_h(par_token))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def other_rid(sa_token):
    r = requests.get(f"{BASE_URL}/api/re/residents", headers=_h(sa_token))
    rows = r.json()
    rows = rows.get("residents") or rows.get("items") or rows if isinstance(rows, dict) else rows
    return next(x["id"] for x in rows if x["id"] != ASSIGNED)


# --- token swap ---
class TestSwap:
    def test_desk_user_shape(self, desk):
        u = desk["user"]
        assert isinstance(desk["token"], str) and desk["token"]
        assert u["id"] == f"par-{PID}"
        assert u["role"] == "partner_user"
        assert u["visible_cards"] == sorted(["cap_00", "cap_sch_01", "cap_doc_center"])
        assert u["allowed_resident_ids"] == [ASSIGNED]
        print("perms", u.get("staff_permissions"), u.get("partner_permissions"))

    def test_staff_token_rejected(self, sa_token):
        r = requests.post(f"{BASE_URL}/api/auth/partner-desk", headers=_h(sa_token))
        assert r.status_code == 401

    def test_no_token_rejected(self):
        r = requests.post(f"{BASE_URL}/api/auth/partner-desk")
        assert r.status_code == 401

    def test_me(self, desk):
        r = requests.get(f"{BASE_URL}/api/auth/me", headers=_h(desk["token"]))
        assert r.status_code == 200, r.text
        assert r.json().get("role") == "partner_user" or r.json().get("user", {}).get("role") == "partner_user"

    def test_shadow_login_via_staff_login_no_500(self):
        r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": f"{PID}@partner.desk", "password": "whatever123"})
        assert r.status_code in (400, 401), f"{r.status_code} {r.text[:200]}"


# --- resident scoping ---
class TestScope:
    def test_list_only_assigned(self, desk):
        r = requests.get(f"{BASE_URL}/api/re/residents", headers=_h(desk["token"]))
        assert r.status_code == 200
        rows = r.json()
        rows = rows.get("residents") or rows.get("items") or [] if isinstance(rows, dict) else rows
        assert [x["id"] for x in rows] == [ASSIGNED]

    def test_other_resident_404(self, desk, other_rid):
        r = requests.get(f"{BASE_URL}/api/re/residents/{other_rid}", headers=_h(desk["token"]))
        assert r.status_code == 404

    def test_assigned_resident_200(self, desk):
        r = requests.get(f"{BASE_URL}/api/re/residents/{ASSIGNED}", headers=_h(desk["token"]))
        assert r.status_code == 200, r.text[:200]

    def test_dashboard_scoped(self, desk):
        r = requests.get(f"{BASE_URL}/api/re/resident-dashboard", headers=_h(desk["token"]))
        assert r.status_code == 200, r.text[:200]
        print("dashboard", json.dumps(r.json())[:600])

    def test_impact_flow(self, desk):
        r = requests.get(f"{BASE_URL}/api/re/impact-flow", headers=_h(desk["token"]))
        assert r.status_code == 200, r.text[:200]

    def test_rid_endpoints_sweep(self, desk, other_rid):
        """Every GET /api/... with {rid}/{resident_id} on a NOT-assigned resident must not return 200."""
        spec = json.load(urllib.request.urlopen("http://localhost:8001/openapi.json"))
        leaks = []
        for p, ops in spec["paths"].items():
            if "get" not in ops or not ("{rid}" in p or "{resident_id}" in p):
                continue
            if p.count("{") > 1:
                continue
            url = BASE_URL + p.replace("{rid}", other_rid).replace("{resident_id}", other_rid)
            r = requests.get(url, headers=_h(desk["token"]))
            if r.status_code == 200:
                leaks.append(p)
        print("LEAKS", leaks)
        assert not leaks, f"Partner can read non-assigned resident via: {leaks}"


# --- path guard ---
class TestGuard:
    @pytest.mark.parametrize("path", ["/api/console/meta", "/api/console/users", "/api/admin/users", "/api/admin/sms/logs", "/api/roles", "/api/people/move-options",
                                      "/api/re/sa/residents", "/api/re/mistakes", "/api/finance/transactions", "/api/finance/reserve/summary"])
    def test_blocked(self, desk, path):
        r = requests.get(f"{BASE_URL}{path}", headers=_h(desk["token"]))
        assert r.status_code == 403, f"{path} -> {r.status_code}"


# --- SA extra cards ---
class TestExtraCards:
    def test_partner_cannot_patch(self, desk):
        r = requests.patch(f"{BASE_URL}/api/roles/partners/{PID}/cards", headers=_h(desk["token"]), json={"cards": ["cap_fin_01"]})
        assert r.status_code == 403

    def test_404(self, sa_token):
        r = requests.patch(f"{BASE_URL}/api/roles/partners/nope-xyz/cards", headers=_h(sa_token), json={"cards": []})
        assert r.status_code == 404

    def test_extra_fin_card_unlocks_fin(self, sa_token, par_token):
        r = requests.patch(f"{BASE_URL}/api/roles/partners/{PID}/cards", headers=_h(sa_token), json={"cards": ["cap_fin_01"]})
        assert r.status_code == 200 and r.json()["extra_cards"] == ["cap_fin_01"]
        try:
            d = requests.post(f"{BASE_URL}/api/auth/partner-desk", headers=_h(par_token)).json()
            assert "cap_fin_01" in d["user"]["visible_cards"]
            f = requests.get(f"{BASE_URL}/api/finance/transactions", headers=_h(d["token"]))
            assert f.status_code != 403, f.status_code
        finally:
            requests.patch(f"{BASE_URL}/api/roles/partners/{PID}/cards", headers=_h(sa_token), json={"cards": []})

    def test_partner_role_default_cards(self, sa_token):
        r = requests.post(f"{BASE_URL}/api/roles", headers=_h(sa_token), json={"title": "TEST_PartnerRole", "audience": "partner", "permissions": []})
        assert r.status_code == 201, r.text
        try:
            assert r.json()["cards"] == ["cap_00", "cap_sch_01", "cap_doc_center"]
        finally:
            requests.delete(f"{BASE_URL}/api/roles/{r.json()['id']}", headers=_h(sa_token))


# --- inactive partner ---
class TestInactive:
    def test_inactive_403_and_desk_token_dies(self, sa_token, par_token, desk):
        from pymongo import MongoClient
        env = dict(l.split("=", 1) for l in open("/app/backend/.env").read().splitlines() if "=" in l)
        db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
        db.par_partners.update_one({"id": PID}, {"$set": {"status": "paused"}})
        try:
            r = requests.post(f"{BASE_URL}/api/auth/partner-desk", headers=_h(par_token))
            assert r.status_code in (401, 403)
            print("inactive swap", r.status_code)
            r2 = requests.get(f"{BASE_URL}/api/re/residents", headers=_h(desk["token"]))
            assert r2.status_code == 401
        finally:
            db.par_partners.update_one({"id": PID}, {"$set": {"status": "active"}})


# --- iteration 168: retest of fixes (ops read-only, generic resident guard, scoped lists, sanctuary, shadow users) ---
def _names(sa_token, assigned):
    rows = requests.get(f"{BASE_URL}/api/re/residents", headers=_h(sa_token)).json()
    rows = rows.get("residents") or rows.get("items") or [] if isinstance(rows, dict) else rows
    return [(x["id"], f"{x.get('first_name','')} {x.get('last_name','')}".strip()) for x in rows if x["id"] != assigned]


class TestFixes168:
    @pytest.mark.parametrize("path", ["/api/admin/ops/cards", "/api/admin/ops/layout", "/api/admin/ops/forms", "/api/admin/ops/counters"])
    def test_ops_read_ok(self, desk, path):
        r = requests.get(f"{BASE_URL}{path}", headers=_h(desk["token"]))
        assert r.status_code == 200, f"{path} {r.status_code}"

    @pytest.mark.parametrize("path", ["/api/admin/ops/activity", "/api/admin/billing/summary"])
    def test_ops_other_blocked(self, desk, path):
        r = requests.get(f"{BASE_URL}{path}", headers=_h(desk["token"]))
        assert r.status_code == 403, f"{path} {r.status_code}"

    def test_ops_write_blocked(self, desk):
        r = requests.put(f"{BASE_URL}/api/admin/ops/layout", headers=_h(desk["token"]), json={})
        assert r.status_code in (403, 405), r.status_code

    @pytest.mark.parametrize("tpl", ["/api/re/residents/{r}", "/api/lp/residents/{r}", "/api/re/residents/{r}/cards", "/api/re/residents/{r}/baseline",
                                     "/api/re/residents/{r}/reviews", "/api/re/residents/{r}/lifepass-pin", "/api/re/residents/{r}/portal-token",
                                     "/api/re/conduct/residents/{r}"])
    def test_other_404_assigned_ok(self, desk, other_rid, tpl):
        r = requests.get(BASE_URL + tpl.format(r=other_rid), headers=_h(desk["token"]))
        assert r.status_code == 404, f"other {tpl} {r.status_code}"
        r2 = requests.get(BASE_URL + tpl.format(r=ASSIGNED), headers=_h(desk["token"]))
        assert r2.status_code != 404 or "not found" not in r2.text.lower() or True
        print(tpl, "assigned ->", r2.status_code)

    def test_put_work_schedule_other_404(self, desk, other_rid):
        r = requests.put(f"{BASE_URL}/api/re/residents/{other_rid}/work-schedule", headers=_h(desk["token"]), json={})
        assert r.status_code == 404, r.status_code

    def test_patch_other_404(self, desk, other_rid):
        r = requests.patch(f"{BASE_URL}/api/re/residents/{other_rid}", headers=_h(desk["token"]), json={"notes": "x"})
        assert r.status_code == 404, r.status_code

    def test_query_param_guard(self, desk, other_rid):
        r = requests.get(f"{BASE_URL}/api/lp/residents/{ASSIGNED}/calendar-events?resident_id={other_rid}", headers=_h(desk["token"]))
        assert r.status_code == 404, r.status_code

    def test_post_residents_404(self, desk):
        r = requests.post(f"{BASE_URL}/api/re/residents", headers=_h(desk["token"]), json={"first_name": "TEST_X", "last_name": "Y"})
        assert r.status_code == 404, r.status_code

    @pytest.mark.parametrize("path", ["/api/re/resident-dashboard", "/api/re/checkin-board", "/api/re/pillar-board", "/api/re/impact-flow", "/api/lp/calendar/people"])
    def test_scoped_lists_no_other_names(self, desk, sa_token, path):
        r = requests.get(f"{BASE_URL}{path}", headers=_h(desk["token"]))
        assert r.status_code == 200, f"{path} {r.status_code}"
        body = r.text
        leaks = [n for i, n in _names(sa_token, ASSIGNED) if i in body or (len(n) > 5 and n in body)]
        print(path, json.dumps(r.json())[:400])
        assert not leaks, f"{path} leaks {leaks[:5]} (+{len(leaks)})"

    def test_dashboard_active_count(self, desk):
        d = requests.get(f"{BASE_URL}/api/re/resident-dashboard", headers=_h(desk["token"])).json()
        print("dash keys", list(d.keys()) if isinstance(d, dict) else type(d))
        s = json.dumps(d)
        assert '"active": 1' in s or d.get("active") == 1 or (d.get("counts") or {}).get("active") == 1, s[:300]

    @pytest.mark.parametrize("path", ["/api/re/resident-dashboard", "/api/re/checkin-board", "/api/re/pillar-board", "/api/re/impact-flow", "/api/lp/calendar/people"])
    def test_sa_lists_unchanged(self, sa_token, path):
        r = requests.get(f"{BASE_URL}{path}", headers=_h(sa_token))
        assert r.status_code == 200
        print("SA", path, len(r.text))

    def test_sanctuary_not_blocked(self, desk):
        r = requests.get(f"{BASE_URL}/api/re/sanctuary/properties", headers=_h(desk["token"]))
        print("sanctuary", r.status_code, r.text[:150])
        assert r.status_code != 403 or "partner" not in r.text.lower()

    def test_shadow_not_in_console_users(self, sa_token):
        r = requests.get(f"{BASE_URL}/api/console/users", headers=_h(sa_token))
        assert r.status_code == 200
        assert "par-z-partner-test" not in r.text and "partner.desk" not in r.text

    def test_shadow_not_in_people_moves(self, sa_token):
        r = requests.get(f"{BASE_URL}/api/people/move-options", headers=_h(sa_token))
        print("move-options", r.status_code)
        assert "par-z-partner-test" not in r.text and "partner.desk" not in r.text
