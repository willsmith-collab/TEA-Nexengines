"""Iter341: Document Template Builder (draft upload -> who signs -> fields w/ order -> save goes live), multi-group docs, initials stamping, PMC-only perms.
Run: pytest tests/test_docs_template_builder_iter341.py -p no:xdist -o addopts=''
Cleanup: TEST docs archived, then their doc_library rows + doc_requests deleted by id; temp non-PMC user deleted."""
import asyncio
import io
import os
import uuid

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from pypdf import PdfReader
from reportlab.pdfgen import canvas

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
BASE = BASE.rstrip("/") + "/api"
CREATED = []
NONPMC = {"id": "test-tplb-staff-0001", "email": "test.tplb.staff@theexchangealliance.org", "pin": "975311"}
STATE = {}


def _db():
    load_dotenv("/app/backend/.env")
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def run(coro_fn):
    async def go():
        return await coro_fn(_db())
    return asyncio.run(go())


def pdf_bytes():
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(72, 720, "TEST template builder document. Please ignore.")
    c.save()
    return b.getvalue()


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def nonpmc():
    h = bcrypt.hashpw(NONPMC["pin"].encode(), bcrypt.gensalt()).decode()

    async def mk(db):
        await db.users.update_one({"id": NONPMC["id"]}, {"$set": {"id": NONPMC["id"], "email": NONPMC["email"], "name": "TEST_TplB Staff", "role": "staff",
                                                                 "staff_permissions": [], "status": "active", "pin_hash": h, "is_test": True}}, upsert=True)
    run(mk)
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": NONPMC["email"], "pin": NONPMC["pin"]}, timeout=30)
    assert r.status_code == 200, r.text
    yield {"Authorization": f"Bearer {r.json()['token']}"}

    async def rm(db):
        await db.users.delete_one({"id": NONPMC["id"]})
        await db.doc_requests.delete_many({"person_id": NONPMC["id"]})
    run(rm)


@pytest.fixture(scope="module", autouse=True)
def cleanup(sa):
    yield
    for lid in CREATED:
        requests.post(f"{BASE}/docs/library/{lid}/archive", json={"reason": "TEST cleanup"}, headers=sa, timeout=30)

    async def purge(db):
        await db.doc_requests.delete_many({"library_id": {"$in": CREATED}})
        await db.doc_library.delete_many({"id": {"$in": CREATED}})
    if CREATED:
        run(purge)


def reqs(lid):
    async def go(db):
        return await db.doc_requests.find({"library_id": lid}, {"_id": 0}).to_list(500)
    return run(go)


def upload(h, title, audience="staff", people="[]"):
    return requests.post(f"{BASE}/docs/library", headers=h, timeout=60, data={"title": title, "audience": audience, "kind": "sign", "required": "true", "people_json": people},
                         files={"file": ("t.pdf", pdf_bytes(), "application/pdf")})


# Draft upload + nothing sent
class TestDraft:
    def test_upload_is_draft(self, sa):
        r = upload(sa, "TEST_TplBuilder Multi")
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        STATE["lid"] = d["id"]
        assert d["ready"] is False and d["sent"] == 0 and d["also_audiences"] == []
        assert reqs(d["id"]) == []

    def test_send_one_draft_409(self, sa):
        r = requests.post(f"{BASE}/docs/requests", headers=sa, json={"library_id": STATE["lid"], "person_id": "293dc85d-6327-46de-923c-db55950ff745"}, timeout=30)
        assert r.status_code == 409 and "Map" in r.json()["detail"]

    def test_patch_who_still_draft(self, sa):
        ppl = requests.get(f"{BASE}/docs/people", headers=sa, timeout=30).json()["people"]
        res = next(p for p in ppl if p["type"] == "resident")
        STATE["res"] = res
        r = requests.patch(f"{BASE}/docs/library/{STATE['lid']}", headers=sa, timeout=30,
                           json={"audience": "staff", "also_audiences": ["contract_vendor", "staff"], "required": True, "extra_people": [{"type": "resident", "id": res["id"]}]})
        assert r.status_code == 200, r.text
        assert r.json()["also_audiences"] == ["contract_vendor"]  # main group de-duplicated
        assert reqs(STATE["lid"]) == []
        lay = requests.get(f"{BASE}/docs/library/{STATE['lid']}/layout", headers=sa, timeout=30).json()
        assert lay["audience"] == "staff" and lay["also_audiences"] == ["contract_vendor"] and lay["ready"] is False

    def test_patch_bad_group_422(self, sa):
        r = requests.patch(f"{BASE}/docs/library/{STATE['lid']}", headers=sa, json={"also_audiences": ["aliens"]}, timeout=30)
        assert r.status_code == 422


# Save fields w/ order -> live, sent to all groups + picks
class TestSaveLive:
    def test_save_fields_order_and_send(self, sa):
        f = [
            {"id": "fa", "page": 0, "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.03, "key": "fill", "label": "TEST Question A", "order": 1},
            {"id": "fb", "page": 0, "x": 0.1, "y": 0.5, "w": 0.3, "h": 0.03, "key": "fill", "label": "TEST Question B", "order": 0},
            {"id": "fn", "page": 0, "x": 0.1, "y": 0.6, "w": 0.3, "h": 0.03, "key": "full_name", "label": "", "order": 2},
            {"id": "fi", "page": 0, "x": 0.1, "y": 0.7, "w": 0.1, "h": 0.04, "key": "initials", "label": "", "order": 3},
            {"id": "fs", "page": 0, "x": 0.1, "y": 0.8, "w": 0.4, "h": 0.05, "key": "signature", "label": "", "order": 4},
            {"id": "fd", "page": 0, "x": 0.6, "y": 0.8, "w": 0.2, "h": 0.03, "key": "date_signed", "label": "", "order": 5},
        ]
        r = requests.put(f"{BASE}/docs/library/{STATE['lid']}/fields", headers=sa, json={"fields": f}, timeout=60)
        assert r.status_code == 200, r.text
        body = r.json()
        assert [x["id"] for x in body["fields"]] == ["fb", "fa", "fn", "fi", "fs", "fd"]
        assert [x["order"] for x in body["fields"]] == list(range(6))
        rows = reqs(STATE["lid"])
        types = {}
        for x in rows:
            types[x["person_type"]] = types.get(x["person_type"], 0) + 1

        async def counts(db):
            s = await db.users.count_documents({"status": {"$ne": "disabled"}, "role": {"$in": ["staff", "super_admin"]}})
            v = await db.cv_vendors.count_documents({"status": "active"})
            return s, v
        s, v = run(counts)
        assert types.get("staff") == s and types.get("contract_vendor") == v and types.get("resident") == 1, types
        assert body["sent"] == len(rows) == s + v + 1

    def test_library_row_groups(self, sa):
        d = next(x for x in requests.get(f"{BASE}/docs/library", headers=sa, timeout=30).json()["documents"] if x["id"] == STATE["lid"])
        assert d["ready"] is True and d["also_audiences"] == ["contract_vendor"] and d["counts"].get("pending", 0) >= 2

    def test_grid_also_audience(self, sa):
        g = requests.get(f"{BASE}/docs/grid", headers=sa, params={"audience": "contract_vendor"}, timeout=30).json()
        assert STATE["lid"] in [d["id"] for d in g["documents"]]
        g2 = requests.get(f"{BASE}/docs/grid", headers=sa, params={"audience": "staff"}, timeout=30).json()
        assert STATE["lid"] in [d["id"] for d in g2["documents"]]

    def test_send_one_also_group(self, sa):
        rows = [x for x in reqs(STATE["lid"]) if x["person_type"] == "contract_vendor"]
        assert rows
        vid = rows[0]["person_id"]
        c = requests.post(f"{BASE}/docs/requests/{rows[0]['id']}/cancel", headers=sa, json={"reason": "TEST"}, timeout=30)
        assert c.status_code == 200
        r = requests.post(f"{BASE}/docs/requests", headers=sa, json={"library_id": STATE["lid"], "person_id": vid}, timeout=30)
        assert r.status_code == 201, r.text
        assert r.json()["person_type"] == "contract_vendor"
        again = requests.post(f"{BASE}/docs/requests", headers=sa, json={"library_id": STATE["lid"], "person_id": vid}, timeout=30)
        assert again.status_code == 409


# Signing as an assigned staff signer
class TestSign:
    def test_form_sorted_and_sign(self, sa):
        me = requests.get(f"{BASE}/docs/me", headers=sa, timeout=30).json()
        q = next(x for x in me["documents"] if x["library_id"] == STATE["lid"] and x["status"] == "pending")
        STATE["qid"] = q["id"]
        form = requests.get(f"{BASE}/docs/me/{q['id']}/form", headers=sa, timeout=30).json()
        assert [f["id"] for f in form["fields"]] == ["fb", "fa", "fn", "fi", "fs", "fd"]
        assert [f["label"] for f in form["fields"] if f["editable"]][:2] == ["TEST Question B", "TEST Question A"]
        prof = requests.get(f"{BASE}/docs/me-profile", headers=sa, timeout=30).json()
        if not prof["complete"]:
            vals = {**prof["values"], "phone": prof["values"].get("phone") or "8435550100", "job_title": prof["values"].get("job_title") or "QA"}
            p = requests.put(f"{BASE}/docs/me-profile", headers=sa, json={"values": vals}, timeout=30)
            assert p.status_code == 200, p.text
        fills = {f["id"]: f"TEST answer {f['id']}" for f in form["fields"] if f["editable"]}
        r = requests.post(f"{BASE}/docs/me/{q['id']}/sign", headers=sa, json={"typed_name": "Quinn Sam Adams", "agree": True, "fills": fills}, timeout=60)
        assert r.status_code == 200, r.text
        pdf = requests.get(f"{BASE}/docs/me/{q['id']}/file", headers=sa, timeout=60)
        assert pdf.status_code == 200
        text = " ".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf.content)).pages)
        assert "QSA" in text, text[:500]
        assert "Quinn Sam Adams" in text and "TEST answer fb" in text


# Permissions: non-PMC staff
class TestPerms:
    def test_nonpmc_upload_403(self, nonpmc):
        r = upload(nonpmc, "TEST_TplBuilder Forbidden")
        if r.status_code == 201:
            CREATED.append(r.json()["id"])
        assert r.status_code == 403

    def test_nonpmc_put_fields_403(self, nonpmc):
        r = requests.put(f"{BASE}/docs/library/{STATE['lid']}/fields", headers=nonpmc, json={"fields": []}, timeout=30)
        assert r.status_code == 403

    def test_nonpmc_patch_403(self, nonpmc):
        r = requests.patch(f"{BASE}/docs/library/{STATE['lid']}", headers=nonpmc, json={"title": "TEST hacked"}, timeout=30)
        assert r.status_code == 403


# Regression: existing (pre-builder) library docs must keep auto-sending/sendable
class TestLegacy:
    def test_legacy_docs_still_live(self, sa):
        docs = requests.get(f"{BASE}/docs/library", headers=sa, timeout=30).json()["documents"]
        legacy = [d for d in docs if not d["title"].startswith("TEST") and d["required"] and d.get("draft") and d["counts"].get("pending", 0) + d["counts"].get("signed", 0) > 0]
        # Docs that were already being sent before this change are now treated as drafts (no auto-send to newcomers, send_one 409)
        assert not legacy, f"{len(legacy)} existing live docs now show as Draft/not auto-sent: {[d['title'] for d in legacy][:5]}"
