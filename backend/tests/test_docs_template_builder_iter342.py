"""Iter342: Template Builder minor backend fixes: group removal voids pending (picked people kept), send_one on 'Only specific people' doc, grid hides drafts.
Run: pytest tests/test_docs_template_builder_iter342.py -p no:xdist -o addopts=''
Cleanup: TEST docs archived, then their doc_library rows + doc_requests deleted by id; temp non-PMC user deleted. required=false everywhere (no mass-send)."""
import asyncio
import io
import os

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from reportlab.pdfgen import canvas

BASE = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/") + "/api"
CREATED = []
STF = {"id": "test-tplb-staff-0342", "email": "test.tplb.staff342@theexchangealliance.org", "pin": "975312"}
FIELDS = [{"id": "fs", "page": 0, "x": 0.1, "y": 0.8, "w": 0.4, "h": 0.05, "key": "signature", "label": "", "order": 0}]


def run(fn):
    async def go():
        load_dotenv("/app/backend/.env")
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(go())


def pdf():
    b = io.BytesIO(); c = canvas.Canvas(b); c.drawString(72, 720, "TEST iter342 doc. Ignore."); c.save()
    return b.getvalue()


def reqs(lid):
    return run(lambda db: db.doc_requests.find({"library_id": lid}, {"_id": 0}).to_list(500))


def upload(h, title, audience="staff", people="[]"):
    r = requests.post(f"{BASE}/docs/library", headers=h, timeout=60, files={"file": ("t.pdf", pdf(), "application/pdf")},
                      data={"title": title, "audience": audience, "kind": "sign", "required": "false", "people_json": people})
    assert r.status_code == 201, r.text
    CREATED.append(r.json()["id"])
    return r.json()


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa_id(sa):
    return requests.get(f"{BASE}/auth/me", headers=sa, timeout=30).json().get("id") or requests.get(f"{BASE}/auth/me", headers=sa, timeout=30).json()["user"]["id"]


@pytest.fixture(scope="module")
def picks(sa):
    ppl = requests.get(f"{BASE}/docs/people", headers=sa, timeout=30).json()["people"]
    return {t: next(p["id"] for p in ppl if p["type"] == t) for t in ("resident", "contract_vendor")}


@pytest.fixture(scope="module", autouse=True)
def setup_cleanup(sa):
    h = bcrypt.hashpw(STF["pin"].encode(), bcrypt.gensalt()).decode()
    run(lambda db: db.users.update_one({"id": STF["id"]}, {"$set": {"id": STF["id"], "email": STF["email"], "name": "TEST_TplB342 Staff", "role": "staff",
                                                                    "staff_permissions": [], "status": "active", "pin_hash": h, "is_test": True}}, upsert=True))
    yield
    for lid in CREATED:
        requests.post(f"{BASE}/docs/library/{lid}/archive", json={"reason": "TEST cleanup"}, headers=sa, timeout=30)

    async def purge(db):
        await db.doc_requests.delete_many({"library_id": {"$in": CREATED}})
        await db.doc_library.delete_many({"id": {"$in": CREATED}})
        await db.users.delete_one({"id": STF["id"]})
        await db.doc_requests.delete_many({"person_id": STF["id"]})
    run(purge)


# Grid hides draft docs
def test_grid_hides_draft(sa):
    d = upload(sa, "TEST_342 Draft grid")
    assert d["draft"] is True
    g = requests.get(f"{BASE}/docs/grid", headers=sa, params={"audience": "staff"}, timeout=60).json()
    assert d["id"] not in [x["id"] for x in g["documents"]]
    lib = next(x for x in requests.get(f"{BASE}/docs/library", headers=sa, timeout=30).json()["documents"] if x["id"] == d["id"])
    assert lib["draft"] is True


# Legacy live docs are not drafts in the library list
def test_legacy_not_draft(sa):
    docs = requests.get(f"{BASE}/docs/library", headers=sa, timeout=30).json()["documents"]
    real = [x for x in docs if not x["title"].startswith("TEST") and x["status"] == "active"]
    assert real and not [x["title"] for x in real if x.get("draft")]
    titles = [x["title"] for x in real]
    assert any("Digital Platform Terms" in t for t in titles), titles


# send_one for a picked person on an 'Only specific people' doc
def test_send_one_people_doc(sa, picks):
    RES = picks["resident"]
    import json
    d = upload(sa, "TEST_342 People only", audience="people", people=json.dumps([{"type": "resident", "id": RES}]))
    r = requests.put(f"{BASE}/docs/library/{d['id']}/fields", headers=sa, json={"fields": FIELDS}, timeout=60)
    assert r.status_code == 200 and r.json()["sent"] == 1, r.text
    q = reqs(d["id"])[0]
    c = requests.post(f"{BASE}/docs/requests/{q['id']}/cancel", headers=sa, json={"reason": "TEST"}, timeout=30)
    assert c.status_code == 200, c.text
    s = requests.post(f"{BASE}/docs/requests", headers=sa, json={"library_id": d["id"], "person_id": RES}, timeout=30)
    assert s.status_code == 201, s.text
    assert s.json()["person_type"] == "resident"
    no = requests.post(f"{BASE}/docs/requests", headers=sa, json={"library_id": d["id"], "person_id": STF["id"]}, timeout=30)
    assert no.status_code == 404, no.text


# Removing a group from a live template voids its people's pending requests, picked people keep theirs
def test_group_removed_voids(sa, sa_id, picks):
    VENDOR = picks["contract_vendor"]
    d = upload(sa, "TEST_342 Group remove")
    p = requests.patch(f"{BASE}/docs/library/{d['id']}", headers=sa, timeout=30,
                       json={"audience": "staff", "also_audiences": ["contract_vendor"], "required": False,
                             "extra_people": [{"type": "staff", "id": sa_id}, {"type": "contract_vendor", "id": VENDOR}]})
    assert p.status_code == 200, p.text
    assert reqs(d["id"]) == []  # still draft
    r = requests.put(f"{BASE}/docs/library/{d['id']}/fields", headers=sa, json={"fields": FIELDS}, timeout=60)
    assert r.status_code == 200 and r.json()["sent"] == 2, r.text
    s = requests.post(f"{BASE}/docs/requests", headers=sa, json={"library_id": d["id"], "person_id": STF["id"]}, timeout=30)
    assert s.status_code == 201, s.text
    # take staff group off
    p2 = requests.patch(f"{BASE}/docs/library/{d['id']}", headers=sa, timeout=30, json={"audience": "contract_vendor", "also_audiences": []})
    assert p2.status_code == 200, p2.text
    st = {x["person_id"]: x["status"] for x in reqs(d["id"])}
    assert st[STF["id"]] == "voided", st
    assert st[sa_id] == "pending", st
    assert st[VENDOR] == "pending", st
