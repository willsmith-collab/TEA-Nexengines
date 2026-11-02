# Resident Leader role: elevation, access matrix, sign-in desk_token, scoping, removal
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
LEADER = "7e57ead0-0000-4000-8000-00000000a001"
OTHER = "5ce83c84-1d8b-4ac1-9df5-59031d1645f6"
PHONE = "(843) 555-0188"
PIN = "135790"


def _sa_token():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": f"Bearer {_sa_token()}"}


def _leader_signin(url="auth/sign-in"):
    return requests.post(f"{API}/{url}", json={"identifier": PHONE, "pin": PIN})


@pytest.fixture(scope="module", autouse=True)
def restore(sa):
    yield
    requests.put(f"{API}/access/leader/{LEADER}", json={"on": True}, headers=sa)
    requests.put(f"{API}/access/person/leader/{LEADER}", json={"card_access": {"cap_00": "view"}}, headers=sa)


# Elevation + matrix
class TestElevation:
    def test_people_lists_leader(self, sa):
        r = requests.get(f"{API}/access/people", headers=sa)
        assert r.status_code == 200
        assert any(x["id"] == LEADER for x in r.json()["leaders"])

    def test_person_leader(self, sa):
        r = requests.get(f"{API}/access/person/leader/{LEADER}", headers=sa)
        assert r.status_code == 200, r.text
        d = r.json()
        print(d)
        assert d["kind"] == "leader"

    def test_save_cards_and_sa_only_rejected(self, sa):
        r = requests.put(f"{API}/access/person/leader/{LEADER}", json={"card_access": {"cap_00": "view"}}, headers=sa)
        assert r.status_code == 200, r.text
        assert r.json()["card_access"] == {"cap_00": "view"}
        r2 = requests.put(f"{API}/access/person/leader/{LEADER}", json={"card_access": {"cap_00": "view", "cap_re_sa": "edit"}}, headers=sa)
        print("SA-only:", r2.status_code, r2.text[:200])
        assert r2.status_code == 422

    def test_console_residents_field(self, sa):
        r = requests.get(f"{API}/console/residents", headers=sa)
        assert r.status_code == 200
        body = r.json()
        rows = body if isinstance(body, list) else (body.get("residents") or body.get("rows") or [])
        row = next((x for x in rows if x.get("id") == LEADER), None)
        assert row and row.get("resident_leader") is True

    def test_set_leader_404(self, sa):
        r = requests.put(f"{API}/access/leader/does-not-exist", json={"on": True}, headers=sa)
        assert r.status_code == 404


# Sign-in + desk scoping
class TestLeaderDesk:
    @pytest.fixture(scope="class")
    def signin(self):
        r = _leader_signin()
        assert r.status_code == 200, r.text
        return r.json()

    def test_signin_desk_token(self, signin):
        assert signin["kind"] == "resident"
        assert signin.get("desk_token")
        assert signin["resident"]["id"] == LEADER

    def test_portal_login_desk_token(self):
        r = _leader_signin("lp/auth/login-pin")
        assert r.status_code == 200, r.text
        assert r.json().get("desk_token") and r.json()["kind"] == "resident"

    def test_me_cards(self, signin):
        h = {"Authorization": f"Bearer {signin['desk_token']}"}
        r = requests.get(f"{API}/auth/me", headers=h)
        assert r.status_code == 200, r.text
        d = r.json()
        print({k: d.get(k) for k in ("role", "role_title", "visible_cards", "partner_type")})
        assert d.get("visible_cards") == ["cap_00"]

    def test_own_record_blocked(self, signin):
        h = {"Authorization": f"Bearer {signin['desk_token']}"}
        r = requests.get(f"{API}/re/residents/{LEADER}", headers=h)
        assert r.status_code in (403, 404)

    def test_other_record_ok(self, signin):
        h = {"Authorization": f"Bearer {signin['desk_token']}"}
        r = requests.get(f"{API}/re/residents/{OTHER}", headers=h)
        assert r.status_code == 200, r.text[:200]

    def test_list_excludes_self(self, signin):
        h = {"Authorization": f"Bearer {signin['desk_token']}"}
        r = requests.get(f"{API}/re/residents", headers=h)
        print("list", r.status_code)
        if r.status_code == 200:
            body = r.json()
            rows = body if isinstance(body, list) else (body.get("residents") or body.get("items") or [])
            ids = [x.get("id") for x in rows]
            assert LEADER not in ids
            assert len(ids) > 0

    def test_admin_blocked(self, signin):
        h = {"Authorization": f"Bearer {signin['desk_token']}"}
        assert requests.get(f"{API}/console/users", headers=h).status_code == 403
        assert requests.get(f"{API}/access/people", headers=h).status_code == 403
        assert requests.put(f"{API}/access/leader/{OTHER}", json={"on": True}, headers=h).status_code == 403


# Removal + re-elevation
class TestRemoval:
    def test_remove_then_401_then_no_desk(self, sa):
        tok = _leader_signin().json()["desk_token"]
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{API}/auth/me", headers=h).status_code == 200
        r = requests.put(f"{API}/access/leader/{LEADER}", json={"on": False}, headers=sa)
        assert r.status_code == 200 and r.json()["resident_leader"] is False
        assert requests.get(f"{API}/auth/me", headers=h).status_code == 401
        s = _leader_signin().json()
        assert s["kind"] == "resident" and "desk_token" not in s
        r = requests.put(f"{API}/access/person/leader/{LEADER}", json={"card_access": {"cap_00": "view"}}, headers=sa)
        assert r.status_code == 422

    def test_reelevate_starts_with_no_cards(self, sa):
        r = requests.put(f"{API}/access/leader/{LEADER}", json={"on": True}, headers=sa)
        assert r.status_code == 200
        d = requests.get(f"{API}/access/person/leader/{LEADER}", headers=sa).json()
        print("after re-elevation card_access:", d.get("card_access"))
        assert not d.get("card_access"), "re-elevated leader retains previous cards"
