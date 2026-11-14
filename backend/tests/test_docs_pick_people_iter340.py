"""Iter340: Documents 'Only specific people' audience + extra picked people (people_json / extra_people).
Run: pytest tests/test_docs_pick_people_iter340.py -p no:xdist -o addopts=''
Cleanup: every TEST doc created is archived, then its doc_library row + doc_requests are deleted by id."""
import asyncio
import io
import json
import os

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from reportlab.pdfgen import canvas

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
BASE = BASE.rstrip("/") + "/api"
CREATED = []


def pdf_bytes():
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(72, 720, "TEST document for pick-people QA. Please ignore.")
    c.save()
    return b.getvalue()


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def everyone(sa):
    r = requests.get(f"{BASE}/docs/people", headers=sa, timeout=30)
    assert r.status_code == 200
    return r.json()["people"]


def pick(everyone, t, n=0):
    return [p for p in everyone if p["type"] == t][n]


async def _purge(ids):
    load_dotenv("/app/backend/.env")
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    await db.doc_requests.delete_many({"library_id": {"$in": ids}})
    await db.doc_library.delete_many({"id": {"$in": ids}})


@pytest.fixture(scope="module", autouse=True)
def cleanup(sa):
    yield
    for lid in CREATED:
        requests.post(f"{BASE}/docs/library/{lid}/archive", json={"reason": "TEST cleanup"}, headers=sa, timeout=30)
    if CREATED:
        asyncio.run(_purge(list(CREATED)))


def upload(sa, title, audience, people, required=True):
    r = requests.post(f"{BASE}/docs/library", headers=sa, timeout=60,
                      data={"title": title, "audience": audience, "kind": "sign", "required": str(required).lower(), "people_json": json.dumps(people)},
                      files={"file": ("t.pdf", pdf_bytes(), "application/pdf")})
    if r.status_code == 201:
        CREATED.append(r.json()["id"])
    return r


def reqs(lid):
    async def go():
        load_dotenv("/app/backend/.env")
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await db.doc_requests.find({"library_id": lid}, {"_id": 0}).to_list(500)
    return asyncio.run(go())


def row(sa, lid):
    d = requests.get(f"{BASE}/docs/library", headers=sa, timeout=30).json()["documents"]
    return next(x for x in d if x["id"] == lid)


# GET /docs/people lists everyone with a type
def test_people_list(everyone):
    types = {p["type"] for p in everyone}
    assert {"resident", "staff", "partner"} <= types
    assert all(set(p) == {"type", "id", "name"} for p in everyone)


def test_people_requires_auth():
    assert requests.get(f"{BASE}/docs/people", timeout=30).status_code in (401, 403)


# audience=people needs at least one valid pick
def test_people_empty_422(sa):
    r = upload(sa, "TEST_pp empty", "people", [])
    assert r.status_code == 422 and "at least one" in r.json()["detail"]


def test_people_unknown_ids_422(sa):
    r = upload(sa, "TEST_pp bogus", "people", [{"type": "resident", "id": "nope"}, {"type": "alien", "id": "x"}])
    assert r.status_code == 422


def test_bad_people_json_422(sa):
    r = upload(sa, "TEST_pp badjson", "people", "x")  # json.dumps("x") -> '"x"' (a string, not a list)
    assert r.status_code == 422, r.text


# Only specific people: exactly the picks get requests with their own person_type
def test_only_people_upload(sa, everyone):
    res, par = pick(everyone, "resident"), pick(everyone, "partner")
    r = upload(sa, "TEST_pp only", "people", [{"type": "resident", "id": res["id"]}, {"type": "partner", "id": par["id"]}, {"type": "resident", "id": res["id"]}])
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["sent"] == 2 and d["audience"] == "people"
    assert [(p["type"], p["id"], p["name"]) for p in d["extra_people"]] == [("resident", res["id"], res["name"]), ("partner", par["id"], par["name"])]
    rq = reqs(d["id"])
    assert sorted((x["person_type"], x["person_id"]) for x in rq) == sorted([("resident", res["id"]), ("partner", par["id"])])
    assert all(x["status"] == "pending" and x["sent_by"] == "picked" for x in rq)
    lr = row(sa, d["id"])
    assert lr["counts"].get("pending") == 2 and len(lr["extra_people"]) == 2


# Remove a pick via PATCH -> pending voided; adding one -> new pending; empty -> 422
def test_patch_people(sa, everyone):
    lid = CREATED[-1]
    res, par, cv = pick(everyone, "resident"), pick(everyone, "partner"), pick(everyone, "contract_vendor")
    r = requests.patch(f"{BASE}/docs/library/{lid}", json={"extra_people": [{"type": "partner", "id": par["id"]}, {"type": "contract_vendor", "id": cv["id"]}]}, headers=sa, timeout=30)
    assert r.status_code == 200, r.text
    assert [p["id"] for p in r.json()["extra_people"]] == [par["id"], cv["id"]]
    st = {(x["person_type"], x["person_id"]): x["status"] for x in reqs(lid)}
    assert st[("resident", res["id"])] == "voided"
    assert st[("partner", par["id"])] == "pending" and st[("contract_vendor", cv["id"])] == "pending"
    assert len(row(sa, lid)["extra_people"]) == 2
    r = requests.patch(f"{BASE}/docs/library/{lid}", json={"extra_people": []}, headers=sa, timeout=30)
    assert r.status_code == 422


# Group + extra person: group not required here (avoid spamming staff); extra resident still gets it
def test_group_plus_extra(sa, everyone):
    res = pick(everyone, "resident", 1)
    r = upload(sa, "TEST_pp staff+extra", "staff", [{"type": "resident", "id": res["id"]}], required=False)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["sent"] == 1 and d["extra_people"][0]["type"] == "resident"
    rq = reqs(d["id"])
    assert [(x["person_type"], x["person_id"]) for x in rq] == [("resident", res["id"])]


# Archive voids picked pending; restore re-sends to picks
def test_archive_restore_picked(sa):
    lid = CREATED[-1]
    a = requests.post(f"{BASE}/docs/library/{lid}/archive", json={"reason": "TEST"}, headers=sa, timeout=30)
    assert a.status_code == 200 and a.json()["cancelled"] == 1
    r = requests.post(f"{BASE}/docs/library/{lid}/restore", headers=sa, timeout=30)
    assert r.status_code == 200
    assert sum(1 for x in reqs(lid) if x["status"] == "pending") == 1
