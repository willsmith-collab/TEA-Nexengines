"""Incident NCN (Non Compliance Notice): POST /api/re/sanctuary/incidents/{iid}/ncn -> $10 restitution per resident. Self-cleaning."""
import asyncio
import os
import uuid

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TAG = f"Z-TEST-ncn{uuid.uuid4().hex[:5]}"
PW = "NcnTest#2026"
PIN = "482913"


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pin):
    # passwords retired: PIN sign-in
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": email, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


def call(c, who, method, path, body=None):
    return getattr(requests, method)(f"{BASE}{path}", headers=c[who], json=body, timeout=60)


@pytest.fixture(scope="module")
def c():
    ctx = {"sa": _login("qa.sa@theexchangealliance.org", "246810")}
    for who, perms in (("cm", ["case_manager"]), ("hm", ["house_manager"]), ("plain", [])):
        email = f"{TAG.lower()}_{who}@example.com"
        u = requests.post(f"{BASE}/admin/users", headers=ctx["sa"], timeout=30,
                          json={"email": email, "password": PW, "name": f"TEST_NCN {who}"}).json()["user"]
        for k in perms:
            call(ctx, "sa", "put", f"/re/sa/staff/{u['id']}/permissions", {"key": k, "granted": True})
        h = bcrypt.hashpw(PIN.encode(), bcrypt.gensalt()).decode()
        _db(lambda db, uid=u["id"], h=h: db.users.update_one({"id": uid}, {"$set": {"pin_hash": h, "status": "active"}}))
        ctx[who], ctx[f"{who}_id"] = _login(email, PIN), u["id"]
    ctx["p"] = call(ctx, "sa", "post", "/re/sanctuary/properties", {"property_name": f"{TAG} House", "total_beds": 3}).json()
    for n in ("A", "B", "C"):
        ctx[f"r{n}"] = call(ctx, "sa", "post", "/re/residents", {"first_name": TAG, "last_name": n}).json()["id"]
    inc = call(ctx, "sa", "post", "/re/sanctuary/incidents", {
        "property_id": ctx["p"]["id"], "resident_ids": [ctx["rA"], ctx["rB"]], "incident_date": "2026-01-10",
        "incident_type": "altercation", "description": f"{TAG} test incident", "action_taken": "separated"})
    assert inc.status_code == 201, inc.text
    ctx["iid"] = inc.json()["id"]
    yield ctx

    async def cleanup(db):
        rids = await db.re_residents.distinct("id", {"first_name": TAG})
        uids = await db.users.distinct("id", {"email": {"$regex": f"^{TAG.lower()}"}})
        await db.re_incidents.delete_many({"property_id": ctx["p"]["id"]})
        await db.sms_message_logs.delete_many({"category": "incident", "message_preview": {"$regex": TAG}})
        for coll in ("fin_penalties", "fin_transactions", "re_phase_history", "re_intake", "re_participant_state", "re_room_assignments"):
            await db[coll].delete_many({"resident_id": {"$in": rids}})
        await db.re_residents.delete_many({"id": {"$in": rids}})
        await db.re_properties.delete_many({"id": ctx["p"]["id"]})
        await db.users.delete_many({"id": {"$in": uids}})
    _db(cleanup)


# Permissions
def test_ncn_forbidden_for_non_cm(c):
    for who in ("plain", "hm"):
        r = call(c, who, "post", f"/re/sanctuary/incidents/{c['iid']}/ncn", {"resident_ids": [c["rA"]], "reason": "x"})
        assert r.status_code == 403, (who, r.text)


# Validation
def test_ncn_validation(c):
    p = f"/re/sanctuary/incidents/{c['iid']}/ncn"
    assert call(c, "sa", "post", "/re/sanctuary/incidents/nope/ncn", {"resident_ids": [c["rA"]], "reason": "x"}).status_code == 404
    assert call(c, "sa", "post", p, {"resident_ids": [c["rA"]], "reason": "  "}).status_code == 422
    assert call(c, "sa", "post", p, {"resident_ids": [], "reason": "x"}).status_code == 422
    assert call(c, "sa", "post", p, {"resident_ids": [c["rC"]], "reason": "x"}).status_code == 422
    assert call(c, "sa", "post", p, {"resident_ids": [c["rA"], c["rC"]], "reason": "x"}).status_code == 422
    assert call(c, "sa", "post", p, {"reason": "x"}).status_code == 422
    # nothing written by failed calls
    n = _db(lambda db: db.fin_penalties.count_documents({"reference_id": c["iid"]}))
    assert n == 0


# Happy path: SA assigns 2 NCNs (duplicate id deduped)
def test_ncn_assign_two(c):
    r = call(c, "sa", "post", f"/re/sanctuary/incidents/{c['iid']}/ncn",
             {"resident_ids": [c["rA"], c["rB"], c["rA"]], "reason": f"{TAG} fighting"})
    assert r.status_code == 201, r.text
    inc = r.json()
    assert len(inc["ncns"]) == 2
    assert {x["resident_id"] for x in inc["ncns"]} == {c["rA"], c["rB"]}
    assert all(x["amount"] == 10.0 and x["reason"] == f"{TAG} fighting" for x in inc["ncns"])
    assert "2 NCN(s)" in inc["history"][-1]["note"] and "$20.00" in inc["history"][-1]["note"]
    got = call(c, "sa", "get", f"/re/sanctuary/incidents/{c['iid']}").json()
    assert len(got["ncns"]) == 2 and "_id" not in got
    pens = _db(lambda db: db.fin_penalties.find({"reference_id": c["iid"]}, {"_id": 0}).to_list(10))
    assert len(pens) == 2
    for p in pens:
        assert p["penalty_type"] == "restitution" and p["amount"] == 10.0 and p["reference_type"] == "re_incidents"
        assert p["status"] == "issued" and p["reason"].startswith("NCN")
        t = _db(lambda db, p=p: db.fin_transactions.find_one({"id": p["ledger_txn_id"]}, {"_id": 0}))
        assert t["bucket"] == "penalty" and t["direction"] == "debit" and t["amount"] == 10.0


# New behaviour: NCN goes straight onto the LOC in its week (no 'Penalties to verify' step)
def test_ncn_straight_to_loc(c):
    rows = call(c, "sa", "get", f"/fin/loans/{c['rA']}/pending").json()["rows"]
    assert not any("NCN" in (r.get("description") or "") for r in rows), rows
    pen = call(c, "sa", "get", f"/fin/penalties?resident_id={c['rB']}").json()["penalties"]
    assert len(pen) == 1 and pen[0]["amount"] == 10.0
    for rid in (c["rA"], c["rB"]):
        txs = _db(lambda db, rid=rid: db.fin_transactions.find({"resident_id": rid}, {"_id": 0}).to_list(50))
        orig = [t for t in txs if t["bucket"] == "penalty" and t["direction"] == "debit"]
        assert len(orig) == 1 and orig[0]["to_loan"]["action"] == "add"
        cr = [t for t in txs if t["bucket"] == "penalty" and t["direction"] == "credit"]
        ln = [t for t in txs if t["bucket"] == "loan" and t["direction"] == "debit"]
        assert len(cr) == 1 and cr[0]["amount"] == 10.0 and cr[0]["created_at"] == orig[0]["created_at"]
        assert len(ln) == 1 and ln[0]["amount"] == 10.0 and ln[0]["created_at"] == orig[0]["created_at"]
        assert ln[0]["description"].startswith("Penalty added to line of credit · NCN")
        assert set(orig[0]["to_loan"]["txn_ids"]) == {cr[0]["id"], ln[0]["id"]}
        b = call(c, "sa", "get", f"/fin/residents/{rid}/balances").json()["balances"]
        assert round(b["loan"], 2) == -10.0 and round(b["penalty"], 2) == 0.0, b


# Case manager can assign; appends (second NCN for A)
def test_ncn_case_manager_appends(c):
    r = call(c, "cm", "post", f"/re/sanctuary/incidents/{c['iid']}/ncn", {"resident_ids": [c["rA"]], "reason": "repeat"})
    assert r.status_code == 201, r.text
    assert len(r.json()["ncns"]) == 3
    assert _db(lambda db: db.fin_penalties.count_documents({"reference_id": c["iid"], "resident_id": c["rA"]})) == 2
