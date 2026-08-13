"""Iteration 16: Admin brief management (delete/archive/bulk/edit) endpoint tests.

NOTE: run this file SERIALLY (pytest -o addopts="" tests/test_brief_management.py).
Under xdist the per-worker module cleanup fixture can delete QA- briefs that another
worker still has in flight (false failure in TestArchive).
"""
import os
import uuid

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = f"{BASE_URL}/api"

EMAIL = "william@nexengines.com"
PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module")
def auth(client):
    r = client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"login failed {r.status_code}: {r.text[:300]}")
    token = r.json().get("token")
    assert token
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    return s


def make_brief(client, suffix="1"):
    payload = {
        "business_name": f"QA-Delete-Test-{suffix}-{uuid.uuid4().hex[:6]}",
        "industry": "QA Testing",
        "team_size": "1-5",
        "comms_tools": ["email"],
        "bottleneck": "manual data entry",
        "timeline": "asap",
        "full_name": "QA Person",
        "email": f"qa-delete-{uuid.uuid4().hex[:6]}@test.example",
    }
    r = client.post(f"{API}/friction-audit", json=payload, timeout=60)
    assert r.status_code in (200, 201), f"create failed {r.status_code}: {r.text[:300]}"
    data = r.json()
    bid = data.get("id") or (data.get("brief") or {}).get("id")
    assert bid, f"no id in create response: {data}"
    return bid, payload


def list_ids(auth_client, include_archived=False):
    r = auth_client.get(f"{API}/admin/briefs?include_archived={str(include_archived).lower()}", timeout=30)
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert "items" in body and "count" in body
    assert all("_id" not in it for it in body["items"]), "MongoDB _id leaked"
    return [it["id"] for it in body["items"]], body["items"]


created = []


@pytest.fixture(scope="module", autouse=True)
def cleanup(auth):
    yield
    # remove any QA- briefs left behind
    _, items = list_ids(auth, include_archived=True)
    for it in items:
        if str(it.get("business_name", "")).startswith("QA-"):
            auth.delete(f"{API}/admin/briefs/{it['id']}", timeout=30)


class TestAuthGuards:
    def test_no_token_rejected(self, client):
        fake = str(uuid.uuid4())
        checks = [
            ("get", f"{API}/admin/briefs", None),
            ("delete", f"{API}/admin/briefs/{fake}", None),
            ("post", f"{API}/admin/briefs/{fake}/archive", {}),
            ("post", f"{API}/admin/briefs/{fake}/unarchive", {}),
            ("post", f"{API}/admin/briefs/bulk-delete", {"ids": [fake]}),
            ("post", f"{API}/admin/briefs/bulk-archive", {"ids": [fake]}),
            ("patch", f"{API}/admin/briefs/{fake}", {"status": "reviewed"}),
        ]
        for method, url, body in checks:
            r = getattr(client, method)(url, json=body, timeout=30) if body is not None else getattr(client, method)(url, timeout=30)
            assert r.status_code in (401, 403), f"{method} {url} -> {r.status_code}"


class TestDelete:
    def test_create_list_delete(self, client, auth):
        bid, payload = make_brief(client, "del")
        ids, items = list_ids(auth)
        assert bid in ids
        row = next(i for i in items if i["id"] == bid)
        assert row["business_name"] == payload["business_name"]

        r = auth.delete(f"{API}/admin/briefs/{bid}", timeout=30)
        assert r.status_code == 200, r.text[:300]
        assert r.json() == {"success": True}

        ids_after, _ = list_ids(auth, include_archived=True)
        assert bid not in ids_after

    def test_delete_nonexistent_404(self, auth):
        r = auth.delete(f"{API}/admin/briefs/{uuid.uuid4()}", timeout=30)
        assert r.status_code == 404


class TestArchive:
    def test_archive_unarchive_cycle(self, client, auth):
        bid, _ = make_brief(client, "arch")
        r = auth.post(f"{API}/admin/briefs/{bid}/archive", timeout=30)
        assert r.status_code == 200, r.text[:300]
        assert r.json() == {"success": True, "archived": True}

        default_ids, _ = list_ids(auth, False)
        assert bid not in default_ids, "archived brief still in default list"

        arch_ids, items = list_ids(auth, True)
        assert bid in arch_ids
        assert next(i for i in items if i["id"] == bid)["archived"] is True

        r = auth.post(f"{API}/admin/briefs/{bid}/unarchive", timeout=30)
        assert r.status_code == 200
        assert r.json() == {"success": True, "archived": False}
        default_ids, _ = list_ids(auth, False)
        assert bid in default_ids

        auth.delete(f"{API}/admin/briefs/{bid}", timeout=30)

    def test_archive_nonexistent_404(self, auth):
        r = auth.post(f"{API}/admin/briefs/{uuid.uuid4()}/archive", timeout=30)
        assert r.status_code == 404


class TestBulk:
    def test_bulk_delete_three(self, client, auth):
        ids = [make_brief(client, f"bd{i}")[0] for i in range(3)]
        r = auth.post(f"{API}/admin/briefs/bulk-delete", json={"ids": ids}, timeout=60)
        assert r.status_code == 200, r.text[:300]
        assert r.json() == {"success": True, "deleted": 3}
        remaining, _ = list_ids(auth, True)
        for i in ids:
            assert i not in remaining

    def test_bulk_archive(self, client, auth):
        ids = [make_brief(client, f"ba{i}")[0] for i in range(2)]
        r = auth.post(f"{API}/admin/briefs/bulk-archive", json={"ids": ids}, timeout=60)
        assert r.status_code == 200, r.text[:300]
        body = r.json()
        assert body["success"] is True
        assert body["archived"] == 2
        default_ids, _ = list_ids(auth, False)
        for i in ids:
            assert i not in default_ids
        all_ids, _ = list_ids(auth, True)
        for i in ids:
            assert i in all_ids
        auth.post(f"{API}/admin/briefs/bulk-delete", json={"ids": ids}, timeout=60)

    def test_bulk_delete_empty_400(self, auth):
        r = auth.post(f"{API}/admin/briefs/bulk-delete", json={"ids": []}, timeout=30)
        assert r.status_code == 400, f"{r.status_code}: {r.text[:200]}"

    def test_bulk_archive_empty_400(self, auth):
        r = auth.post(f"{API}/admin/briefs/bulk-archive", json={"ids": []}, timeout=30)
        assert r.status_code == 400


class TestPatch:
    def test_patch_all_fields_persist(self, client, auth):
        bid, _ = make_brief(client, "patch")
        upd = {
            "business_name": "QA-Updated Name",
            "full_name": "New Person",
            "email": "new@test.example",
            "status": "reviewed",
        }
        r = auth.patch(f"{API}/admin/briefs/{bid}", json=upd, timeout=30)
        assert r.status_code == 200, r.text[:300]
        doc = r.json()
        for k, v in upd.items():
            assert doc[k] == v, f"{k} not updated: {doc.get(k)}"

        g = auth.get(f"{API}/admin/briefs/{bid}", timeout=30)
        assert g.status_code == 200
        got = g.json()
        assert "_id" not in got
        for k, v in upd.items():
            assert got[k] == v

        auth.delete(f"{API}/admin/briefs/{bid}", timeout=30)

    def test_patch_invalid_email_422(self, client, auth):
        bid, _ = make_brief(client, "bademail")
        r = auth.patch(f"{API}/admin/briefs/{bid}", json={"email": "not-an-email"}, timeout=30)
        assert r.status_code == 422, f"{r.status_code}: {r.text[:200]}"
        auth.delete(f"{API}/admin/briefs/{bid}", timeout=30)

    def test_patch_unarchive_via_patch(self, client, auth):
        bid, _ = make_brief(client, "patcharch")
        auth.post(f"{API}/admin/briefs/{bid}/archive", timeout=30)
        r = auth.patch(f"{API}/admin/briefs/{bid}", json={"archived": False}, timeout=30)
        assert r.status_code == 200, r.text[:300]
        assert r.json().get("archived") is False, "archived:false dropped by PATCH filter"
        auth.delete(f"{API}/admin/briefs/{bid}", timeout=30)

    def test_patch_nonexistent_404(self, auth):
        r = auth.patch(f"{API}/admin/briefs/{uuid.uuid4()}", json={"status": "reviewed"}, timeout=30)
        assert r.status_code == 404
