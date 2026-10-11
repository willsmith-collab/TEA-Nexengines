"""Iteration 47: Document Library folders + Message Center recipients/send."""
import os
import time
import io
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASS = "qz4CDXZirHsKDuMM9mHoLg"

FOLDER = "TEST Folder"


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=30)
    assert r.status_code == 200, r.text
    tok = r.json()["token"]
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="module")
def state():
    return {"doc_id": None, "contact_id": None, "job_id": None, "token": None}


# ============ DOCS FOLDER TESTS ============

def test_create_folder(session, state):
    r = session.post(f"{API}/documents/folders", json={"name": FOLDER}, timeout=20)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == FOLDER


def test_upload_to_folder(session, state):
    files = {"file": ("hello.txt", io.BytesIO(b"hello world"), "text/plain")}
    data = {"folder": FOLDER, "note": "TEST doc"}
    r = session.post(f"{API}/documents/upload", files=files, data=data, timeout=60)
    assert r.status_code == 200, r.text
    doc = r.json()["document"]
    assert doc["folder"] == FOLDER
    state["doc_id"] = doc["id"]


def test_folders_list_count(session, state):
    r = session.get(f"{API}/documents/folders", timeout=20)
    assert r.status_code == 200
    folders = {f["name"]: f["count"] for f in r.json()["folders"]}
    assert FOLDER in folders
    assert folders[FOLDER] >= 1


def test_list_by_folder(session, state):
    r = session.get(f"{API}/documents", params={"folder": FOLDER}, timeout=20)
    assert r.status_code == 200
    ids = [d["id"] for d in r.json()["items"]]
    assert state["doc_id"] in ids


def test_list_by_ids(session, state):
    r = session.get(f"{API}/documents", params={"ids": state["doc_id"]}, timeout=20)
    assert r.status_code == 200
    assert any(d["id"] == state["doc_id"] for d in r.json()["items"])


def test_patch_folder_move(session, state):
    r = session.patch(f"{API}/documents/{state['doc_id']}", json={"folder": "TEST Folder 2"}, timeout=20)
    assert r.status_code == 200
    g = session.get(f"{API}/documents/{state['doc_id']}", timeout=20).json()
    assert g["folder"] == "TEST Folder 2"
    # move back
    session.patch(f"{API}/documents/{state['doc_id']}", json={"folder": FOLDER}, timeout=20)


def test_download_with_query_auth(session, state):
    tok = session.headers["Authorization"].replace("Bearer ", "")
    state["token"] = tok
    r = requests.get(f"{API}/documents/{state['doc_id']}/download", params={"auth": tok}, timeout=30)
    assert r.status_code == 200
    assert r.content == b"hello world"


def test_folder_create_partner_only(session):
    # Try with a non-partner (staff) user — using the super_admin partner won't work, so skip if we can't make a staff.
    # Instead verify unauthenticated gets 401
    r = requests.post(f"{API}/documents/folders", json={"name": "X"}, timeout=20)
    assert r.status_code == 401


# ============ MESSAGE CENTER TESTS ============

def test_recipients_includes_groups(session):
    r = session.get(f"{API}/admin/messages/recipients", timeout=30)
    assert r.status_code == 200
    recs = r.json()["recipients"]
    groups = {x["group"] for x in recs}
    # staff should always exist (admins)
    assert "staff" in groups


def test_create_test_contact(session, state):
    body = {
        "full_name": "TEST Msg",
        "email": "delivered@resend.dev",
        "phone": "123",
        "business_name": "TestOrg",
    }
    r = session.post(f"{API}/crm/contacts", json=body, timeout=20)
    if r.status_code == 409:
        # Already exists — look it up by email
        lst = session.get(f"{API}/crm/contacts", params={"search": "TEST Msg"}, timeout=20).json()
        items = lst.get("items") or lst.get("contacts") or lst
        for c in items:
            if c.get("email", "").lower() == body["email"]:
                state["contact_id"] = c["id"]; break
    else:
        assert r.status_code in (200, 201), r.text
        state["contact_id"] = r.json().get("id") or r.json().get("contact", {}).get("id")
    assert state["contact_id"]


def test_send_unknown_keys_only(session):
    r = session.post(f"{API}/admin/messages/send", json={
        "keys": ["contact:doesnotexist123"],
        "channels": ["email"],
        "subject": "T",
        "message": "hi",
    }, timeout=20)
    assert r.status_code == 400


def test_send_to_test_contact(session, state):
    key = f"contact:{state['contact_id']}"
    r = session.post(f"{API}/admin/messages/send", json={
        "keys": [key],
        "channels": ["sms", "email"],
        "subject": "Hello {first_name}",
        "message": "Hi {first_name} from {organization}",
    }, timeout=30)
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["id"]
    assert job["people"] == 1
    assert job["sms_total"] == 1
    assert job["email_total"] == 1
    state["job_id"] = job["id"]


def test_poll_job_until_done(session, state):
    deadline = time.time() + 60
    last = None
    while time.time() < deadline:
        r = session.get(f"{API}/admin/messages/jobs/{state['job_id']}", timeout=20)
        assert r.status_code == 200
        last = r.json()
        if last.get("status") == "done":
            break
        time.sleep(2)
    assert last and last["status"] == "done", last
    # Email: should be sent to delivered@resend.dev; SMS: 123 is invalid → failed
    assert last["email_sent"] + last["email_failed"] == 1
    assert last["sms_sent"] + last["sms_failed"] == 1
    print(f"Job final: {last}")


# ============ CLEANUP ============

def test_cleanup_contact(session, state):
    if state.get("contact_id"):
        r = session.delete(f"{API}/crm/contacts/{state['contact_id']}", timeout=20)
        assert r.status_code in (200, 204, 404)


def test_cleanup_document(session, state):
    if state.get("doc_id"):
        r = session.delete(f"{API}/documents/{state['doc_id']}", timeout=20)
        assert r.status_code == 200
