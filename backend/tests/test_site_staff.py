# Supporters page · Staff (site_staff): public API, admin CRUD, photo upload, card access (cap_site_staff)
import os
import struct
import zlib
import pytest
import requests
import bcrypt
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
PMC_ORDER = ["Will Smith", "Heather Alexander", "Andrew McDonald, J.D."]
TEMP_USER_ID = "test-sitestaff-nosa-0001"
TEMP_EMAIL = "test.sitestaff.nosa@theexchangealliance.org"


def _png():
    raw = b"\x00\xff\x00\x00"
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


@pytest.fixture(scope="module")
def db():
    c = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    return c[os.environ.get("DB_NAME", "test_database")]


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"SA sign-in failed {r.status_code}")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def created_ids(sa):
    ids = []
    yield ids
    for i in ids:
        sa.delete(f"{BASE_URL}/api/site-admin/staff/{i}")


# Public endpoint
class TestPublic:
    def test_public_no_auth(self):
        r = requests.get(f"{BASE_URL}/api/site/staff")
        assert r.status_code == 200
        d = r.json()
        assert [t["key"] for t in d["tiers"]] == ["pmc", "staff"]
        pmc = [s for s in d["staff"] if s["tier"] == "pmc"]
        assert [s["name"] for s in pmc] == PMC_ORDER
        for s in pmc:
            assert s["title"] and s["excerpt"] and s["photo"]
            assert "photo_path" not in s and "_id" not in s

    def test_pmc_photos_load(self):
        for s in requests.get(f"{BASE_URL}/api/site/staff").json()["staff"][:3]:
            r = requests.get(s["photo"] if s["photo"].startswith("http") else BASE_URL + s["photo"])
            assert r.status_code == 200 and len(r.content) > 1000, s["name"]

    def test_admin_requires_auth(self):
        assert requests.get(f"{BASE_URL}/api/site-admin/staff").status_code == 401
        assert requests.post(f"{BASE_URL}/api/site-admin/staff", json={"name": "x"}).status_code == 401


# Admin CRUD + photo
class TestAdmin:
    def test_list_all(self, sa):
        r = sa.get(f"{BASE_URL}/api/site-admin/staff")
        assert r.status_code == 200
        assert [s["name"] for s in r.json()["staff"] if s["tier"] == "pmc"][:3] == PMC_ORDER

    def test_create_edit_photo_delete(self, sa, created_ids):
        r = sa.post(f"{BASE_URL}/api/site-admin/staff", json={"name": "TEST_Staff Temp", "tier": "staff", "published": False, "display_order": 0})
        assert r.status_code == 200
        sid = r.json()["id"]
        created_ids.append(sid)
        assert r.json()["published"] is False
        pub = requests.get(f"{BASE_URL}/api/site/staff").json()["staff"]
        assert sid not in [s["id"] for s in pub]
        # validation
        assert sa.patch(f"{BASE_URL}/api/site-admin/staff/{sid}", json={"tier": "bogus"}).status_code == 422
        assert sa.patch(f"{BASE_URL}/api/site-admin/staff/{sid}", json={"name": ""}).status_code == 422
        # edit + publish
        r = sa.patch(f"{BASE_URL}/api/site-admin/staff/{sid}", json={"excerpt": "TEST_bio", "published": True})
        assert r.status_code == 200 and r.json()["excerpt"] == "TEST_bio"
        pub = {s["id"]: s for s in requests.get(f"{BASE_URL}/api/site/staff").json()["staff"]}
        assert pub[sid]["excerpt"] == "TEST_bio"
        # photo: wrong type then png
        bad = sa.post(f"{BASE_URL}/api/site-admin/staff/{sid}/photo", files={"file": ("a.txt", b"hello", "text/plain")})
        assert bad.status_code == 415
        r = sa.post(f"{BASE_URL}/api/site-admin/staff/{sid}/photo", files={"file": ("p.png", _png(), "image/png")})
        assert r.status_code == 200, r.text
        photo = r.json()["photo"]
        assert photo.startswith(f"/api/site/staff/{sid}/photo?v=")
        g = requests.get(BASE_URL + photo)
        assert g.status_code == 200 and g.content.startswith(b"\x89PNG")
        assert g.headers["content-type"].startswith("image/png")
        # delete
        assert sa.delete(f"{BASE_URL}/api/site-admin/staff/{sid}").status_code == 200
        assert sa.delete(f"{BASE_URL}/api/site-admin/staff/{sid}").status_code == 404
        assert sid not in [s["id"] for s in sa.get(f"{BASE_URL}/api/site-admin/staff").json()["staff"]]
        assert requests.get(BASE_URL + photo).status_code == 404

    def test_hidden_person_photo_for_admin_thumbnail(self, sa, created_ids):
        """Hidden person with an uploaded photo: desk thumbnail uses the public URL, which requires published."""
        sid = sa.post(f"{BASE_URL}/api/site-admin/staff", json={"name": "TEST_Hidden Photo", "published": False}).json()["id"]
        created_ids.append(sid)
        photo = sa.post(f"{BASE_URL}/api/site-admin/staff/{sid}/photo", files={"file": ("p.png", _png(), "image/png")}).json()["photo"]
        code = requests.get(BASE_URL + photo).status_code
        sa.delete(f"{BASE_URL}/api/site-admin/staff/{sid}")
        assert code == 200, f"hidden person photo returns {code}: desk thumbnail broken until published"

    def test_patch_unknown_404(self, sa):
        assert sa.patch(f"{BASE_URL}/api/site-admin/staff/nope-xyz", json={"excerpt": "a"}).status_code == 404


# Card access matrix
class TestAccess:
    def test_card_in_schema(self, db):
        doc = db.nex_os_schema.find_one({"version": 1}, {"_id": 0, "capabilities_template": 1})
        cap = [c for c in doc["capabilities_template"] if c.get("id") == "cap_site_staff"]
        assert cap, "cap_site_staff missing in schema"
        assert "Website Staff" in str(cap[0])

    def test_non_sa_403(self, db):
        db.users.delete_one({"id": TEMP_USER_ID})
        db.users.insert_one({"id": TEMP_USER_ID, "email": TEMP_EMAIL, "name": "TEST_SiteStaff NoSA", "role": "staff", "status": "active",
                             "pin_hash": bcrypt.hashpw(b"975310", bcrypt.gensalt()).decode(), "card_access": {"cap_00": "view"}, "staff_permissions": []})
        try:
            r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": TEMP_EMAIL, "pin": "975310"})
            assert r.status_code == 200, r.text
            h = {"Authorization": f"Bearer {r.json()['token']}"}
            assert requests.get(f"{BASE_URL}/api/site-admin/staff", headers=h).status_code == 403
            assert requests.post(f"{BASE_URL}/api/site-admin/staff", headers=h, json={"name": "TEST_x"}).status_code == 403
            # granting the card (view) allows read but not write
            db.users.update_one({"id": TEMP_USER_ID}, {"$set": {"card_access": {"cap_00": "view", "cap_site_staff": "view"}}})
            assert requests.get(f"{BASE_URL}/api/site-admin/staff", headers=h).status_code == 200
            assert requests.post(f"{BASE_URL}/api/site-admin/staff", headers=h, json={"name": "TEST_x", "published": False}).status_code == 403
        finally:
            db.users.delete_one({"id": TEMP_USER_ID})
            db.sessions.delete_many({"user_id": TEMP_USER_ID})
