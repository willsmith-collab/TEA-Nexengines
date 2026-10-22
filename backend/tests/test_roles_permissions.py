# Custom roles (SA): /api/roles CRUD + staff role effect (/auth/me, gated endpoints) + partner role effect (portal gates)
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
PARTNER = {"email": "z.partner@example.com", "password": "Zpartner123!"}
STAFF_EMAIL = f"z.test.staff.{uuid.uuid4().hex[:6]}@example.com"
STAFF_PW = "ZTestStaff123!"
PID = "z-partner-test"


def hdr(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def sa_tok():
    r = requests.post(f"{BASE_URL}/auth/login", json=SA)
    if r.status_code != 200:
        pytest.skip("SA login failed")
    return r.json()["token"]


@pytest.fixture(scope="module")
def staff(sa_tok):
    r = requests.post(f"{BASE_URL}/admin/users", json={"name": "Z-TEST Staff", "email": STAFF_EMAIL, "password": STAFF_PW}, headers=hdr(sa_tok))
    assert r.status_code in (200, 201), r.text
    uid = (r.json().get("user") or r.json())["id"]
    tok = requests.post(f"{BASE_URL}/auth/login", json={"email": STAFF_EMAIL, "password": STAFF_PW}).json()["token"]
    yield {"id": uid, "tok": tok}
    requests.delete(f"{BASE_URL}/admin/users/{uid}", headers=hdr(sa_tok))


@pytest.fixture(scope="module")
def created(sa_tok):
    ids = []
    yield ids
    for rid in ids:
        requests.delete(f"{BASE_URL}/roles/{rid}", headers=hdr(sa_tok))


def ptok():
    r = requests.post(f"{BASE_URL}/par/auth/login", json=PARTNER)
    assert r.status_code == 200, r.text
    return r.json()["token"]


# --- Roles API ---
def test_list_roles_and_leadership_seed(sa_tok):
    r = requests.get(f"{BASE_URL}/roles", headers=hdr(sa_tok))
    assert r.status_code == 200
    d = r.json()
    assert set(d["catalog"]) == {"staff", "partner"} and set(d["people"]) == {"staff", "partner"}
    lead = [x for x in d["roles"] if x["title"] == "Leadership" and x["audience"] == "staff"]
    assert len(lead) == 1
    assert set(lead[0]["permissions"]) == set(d["catalog"]["staff"]) and lead[0]["cards"] is None
    for k in ("ledger_corrections", "clear_mistakes", "void_ncn"):
        assert k in d["catalog"]["staff"]
    for k in ("view_schedule", "view_tasks", "view_documents"):
        assert k in d["catalog"]["partner"]
    assert "'_id'" not in str(d)


def test_roles_forbidden_for_staff(staff):
    assert requests.get(f"{BASE_URL}/roles", headers=hdr(staff["tok"])).status_code == 403
    assert requests.post(f"{BASE_URL}/roles", json={"title": "x"}, headers=hdr(staff["tok"])).status_code == 403


def test_create_validation(sa_tok, created):
    assert requests.post(f"{BASE_URL}/roles", json={"title": "   "}, headers=hdr(sa_tok)).status_code == 422
    assert requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST bad", "permissions": ["nope"]}, headers=hdr(sa_tok)).status_code == 422
    assert requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST bad", "audience": "staff", "permissions": ["view_schedule"]}, headers=hdr(sa_tok)).status_code == 422
    assert requests.post(f"{BASE_URL}/roles", json={"title": "leadership", "audience": "staff"}, headers=hdr(sa_tok)).status_code == 409


def test_regex_title_special_chars(sa_tok, created):
    # Titles with regex metacharacters should not 500
    r = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST (Lead+)", "audience": "staff"}, headers=hdr(sa_tok))
    assert r.status_code == 201, r.text
    created.append(r.json()["id"])
    r2 = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST (Lead+)", "audience": "staff"}, headers=hdr(sa_tok))
    if r2.status_code == 201:
        created.append(r2.json()["id"])
    r3 = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST [bad", "audience": "staff"}, headers=hdr(sa_tok))
    if r3.status_code == 201:
        created.append(r3.json()["id"])
    assert r3.status_code == 201, f"title with '[' returned {r3.status_code}"
    assert r2.status_code == 409, f"duplicate with special chars returned {r2.status_code}"


def test_staff_role_crud_and_effect(sa_tok, staff, created):
    # Before: no gated perms
    me = requests.get(f"{BASE_URL}/auth/me", headers=hdr(staff["tok"])).json()
    me = me.get("user", me)
    assert "ledger_corrections" not in (me.get("staff_permissions") or [])
    assert requests.get(f"{BASE_URL}/re/mistakes", headers=hdr(staff["tok"])).status_code == 403
    assert requests.patch(f"{BASE_URL}/re/conduct/nonexistent/void", json={"reason": "Z-TEST reason"}, headers=hdr(staff["tok"])).status_code == 403
    assert requests.post(f"{BASE_URL}/fin/paychecks/nonexistent/correct-split", json={"reason": "Z-TEST reason"}, headers=hdr(staff["tok"])).status_code == 403

    r = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST Staff Role", "audience": "staff",
                                                 "permissions": ["clear_mistakes", "void_ncn", "ledger_corrections"], "cards": ["card-a", "card-b"]}, headers=hdr(sa_tok))
    assert r.status_code == 201, r.text
    role = r.json()
    created.append(role["id"])
    assert role["cards"] == ["card-a", "card-b"] and "_id" not in role

    a = requests.post(f"{BASE_URL}/roles/{role['id']}/assign", json={"member_ids": [staff["id"]]}, headers=hdr(sa_tok))
    assert a.status_code == 200 and a.json()["assigned"] == 1

    me = requests.get(f"{BASE_URL}/auth/me", headers=hdr(staff["tok"])).json()
    me = me.get("user", me)
    assert {"clear_mistakes", "void_ncn", "ledger_corrections"} <= set(me["staff_permissions"])
    assert me["role_title"] == "Z-TEST Staff Role"
    assert me["visible_cards"] == ["card-a", "card-b"]
    assert requests.get(f"{BASE_URL}/re/mistakes", headers=hdr(staff["tok"])).status_code == 200
    assert requests.patch(f"{BASE_URL}/re/conduct/nonexistent/void", json={"reason": "Z-TEST reason"}, headers=hdr(staff["tok"])).status_code != 403
    assert requests.post(f"{BASE_URL}/fin/paychecks/nonexistent/correct-split", json={"reason": "Z-TEST reason"}, headers=hdr(staff["tok"])).status_code != 403

    # PATCH: title + all_cards
    p = requests.patch(f"{BASE_URL}/roles/{role['id']}", json={"title": "Z-TEST Staff Role 2", "all_cards": True}, headers=hdr(sa_tok))
    assert p.status_code == 200 and p.json()["title"] == "Z-TEST Staff Role 2" and p.json()["cards"] is None
    assert requests.patch(f"{BASE_URL}/roles/{role['id']}", json={"title": "  "}, headers=hdr(sa_tok)).status_code == 422
    assert requests.patch(f"{BASE_URL}/roles/{role['id']}", json={"permissions": ["bogus"]}, headers=hdr(sa_tok)).status_code == 422
    me = requests.get(f"{BASE_URL}/auth/me", headers=hdr(staff["tok"])).json()
    me = me.get("user", me)
    assert me["visible_cards"] is None and me["role_title"] == "Z-TEST Staff Role 2"

    # Unassign
    u = requests.post(f"{BASE_URL}/roles/{role['id']}/unassign", json={"member_ids": [staff["id"]]}, headers=hdr(sa_tok))
    assert u.status_code == 200 and u.json()["removed"] == 1
    assert requests.get(f"{BASE_URL}/re/mistakes", headers=hdr(staff["tok"])).status_code == 403

    # Delete unassigns
    requests.post(f"{BASE_URL}/roles/{role['id']}/assign", json={"member_ids": [staff["id"]]}, headers=hdr(sa_tok))
    d = requests.delete(f"{BASE_URL}/roles/{role['id']}", headers=hdr(sa_tok))
    assert d.status_code == 200
    created.remove(role["id"])
    lst = requests.get(f"{BASE_URL}/roles", headers=hdr(sa_tok)).json()
    assert role["id"] not in [x["id"] for x in lst["roles"]]
    person = [p for p in lst["people"]["staff"] if p["id"] == staff["id"]][0]
    assert person["role_id"] is None
    me = requests.get(f"{BASE_URL}/auth/me", headers=hdr(staff["tok"])).json()
    me = me.get("user", me)
    assert me.get("role_title") is None
    assert requests.get(f"{BASE_URL}/roles/{role['id']}", headers=hdr(sa_tok)).status_code in (404, 405)
    assert requests.patch(f"{BASE_URL}/roles/{role['id']}", json={"title": "x"}, headers=hdr(sa_tok)).status_code == 404


def test_partner_default_portal_basics():
    t = ptok()
    me = requests.get(f"{BASE_URL}/par/portal/me", headers=hdr(t)).json()
    for k in ("view_schedule", "view_tasks", "view_documents"):
        assert me["permissions"][k]["granted"] is True
    assert requests.get(f"{BASE_URL}/sch/portal/partner/events", headers=hdr(t)).status_code == 200
    assert requests.get(f"{BASE_URL}/sch/portal/partner/tasks?start=2026-01-01T00:00:00Z&end=2026-12-31T00:00:00Z", headers=hdr(t)).status_code == 200
    assert requests.get(f"{BASE_URL}/doc/portal/partner/assignments", headers=hdr(t)).status_code == 200
    assert requests.get(f"{BASE_URL}/docs/partner", headers=hdr(t)).status_code == 200


def test_partner_role_effect(sa_tok, created):
    r = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST Partner Role", "audience": "partner", "permissions": ["view_resident_profile"], "cards": ["x"]}, headers=hdr(sa_tok))
    assert r.status_code == 201, r.text
    role = r.json()
    created.append(role["id"])
    assert role["cards"] is None  # partner roles never carry cards
    assert requests.post(f"{BASE_URL}/roles/{role['id']}/assign", json={"member_ids": [PID]}, headers=hdr(sa_tok)).json()["assigned"] == 1
    t = ptok()
    me = requests.get(f"{BASE_URL}/par/portal/me", headers=hdr(t)).json()
    granted = {k for k, v in me["permissions"].items() if v["granted"]}
    assert granted == {"view_resident_profile"}, granted
    assert me["permissions"]["view_schedule"]["source"] == "role"
    for path, code in (("/sch/portal/partner/events", 403), ("/sch/portal/partner/tasks?start=2026-01-01T00:00:00Z&end=2026-12-31T00:00:00Z", 403),
                       ("/doc/portal/partner/assignments", 403), ("/docs/partner", 403)):
        assert requests.get(f"{BASE_URL}{path}", headers=hdr(t)).status_code == code, path
    assert requests.post(f"{BASE_URL}/sch/portal/partner/book/xyz", json={}, headers=hdr(t)).status_code == 403
    assert requests.post(f"{BASE_URL}/sch/portal/partner/tasks/xyz/done", headers=hdr(t)).status_code == 403
    # Residents still works
    rs = requests.get(f"{BASE_URL}/par/portal/residents", headers=hdr(t))
    assert rs.status_code == 200, rs.text
    # Staff member ids can't be assigned to partner role
    assert requests.post(f"{BASE_URL}/roles/{role['id']}/assign", json={"member_ids": ["nonexistent"]}, headers=hdr(sa_tok)).json()["assigned"] == 0


# --- iteration_165: login payloads carry the role merge + PATCH rename duplicate check ---
def test_login_variants_include_role(sa_tok, staff, created):
    r = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST Login Role", "audience": "staff",
                                                 "permissions": ["clear_mistakes"], "cards": ["cap_re_checkin", "cap_fin_02"]}, headers=hdr(sa_tok))
    assert r.status_code == 201, r.text
    role = r.json()
    created.append(role["id"])
    assert requests.post(f"{BASE_URL}/roles/{role['id']}/assign", json={"member_ids": [staff["id"]]}, headers=hdr(sa_tok)).json()["assigned"] == 1

    def check(u, label):
        assert u["role_id"] == role["id"], label
        assert u["role_title"] == "Z-TEST Login Role", label
        assert u["visible_cards"] == ["cap_re_checkin", "cap_fin_02"], label
        assert "clear_mistakes" in u["staff_permissions"], label
        assert "pin_hash" not in u and "password_hash" not in u, label

    lg = requests.post(f"{BASE_URL}/auth/login", json={"email": STAFF_EMAIL, "password": STAFF_PW})
    assert lg.status_code == 200
    check(lg.json()["user"], "/auth/login")
    lp = requests.post(f"{BASE_URL}/lp/auth/login", json={"email": STAFF_EMAIL, "password": STAFF_PW})
    assert lp.status_code == 200
    check(lp.json()["user"], "/lp/auth/login")

    tok = lg.json()["token"]
    ps = requests.post(f"{BASE_URL}/auth/pin/set", json={"pin": "482917"}, headers=hdr(tok))
    assert ps.status_code == 200, ps.text
    pl = requests.post(f"{BASE_URL}/auth/pin/login", json={"email": STAFF_EMAIL, "pin": "482917"})
    assert pl.status_code == 200, pl.text
    check(pl.json()["user"], "/auth/pin/login")
    lpp = requests.post(f"{BASE_URL}/lp/auth/login-pin", json={"identifier": STAFF_EMAIL, "pin": "482917"})
    assert lpp.status_code == 200, lpp.text
    assert lpp.json()["kind"] == "staff"
    check(lpp.json()["user"], "/lp/auth/login-pin")


def test_login_sa_no_card_restriction(sa_tok):
    u = requests.post(f"{BASE_URL}/auth/login", json=SA).json()["user"]
    assert u["is_super_admin"] is True
    assert u.get("visible_cards") is None


def test_patch_rename_duplicate_409(sa_tok, created):
    a = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST Rename A", "audience": "staff"}, headers=hdr(sa_tok)).json()
    b = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST Rename B", "audience": "staff"}, headers=hdr(sa_tok)).json()
    pa = requests.post(f"{BASE_URL}/roles", json={"title": "Z-TEST Rename P", "audience": "partner"}, headers=hdr(sa_tok)).json()
    created.extend([a["id"], b["id"], pa["id"]])
    assert requests.patch(f"{BASE_URL}/roles/{b['id']}", json={"title": "z-test rename a"}, headers=hdr(sa_tok)).status_code == 409
    assert requests.patch(f"{BASE_URL}/roles/{b['id']}", json={"title": "LEADERSHIP"}, headers=hdr(sa_tok)).status_code == 409
    # same title as itself (case change) is allowed
    s = requests.patch(f"{BASE_URL}/roles/{b['id']}", json={"title": "  Z-TEST rename b  "}, headers=hdr(sa_tok))
    assert s.status_code == 200 and s.json()["title"] == "Z-TEST rename b"
    # other audience: same title is fine
    o = requests.patch(f"{BASE_URL}/roles/{pa['id']}", json={"title": "Z-TEST Rename A"}, headers=hdr(sa_tok))
    assert o.status_code == 200, o.text
    got = [x for x in requests.get(f"{BASE_URL}/roles", headers=hdr(sa_tok)).json()["roles"] if x["id"] == b["id"]][0]
    assert got["title"] == "Z-TEST rename b"
    lead = [x for x in requests.get(f"{BASE_URL}/roles", headers=hdr(sa_tok)).json()["roles"] if x["title"] == "Leadership"]
    assert len(lead) == 1
