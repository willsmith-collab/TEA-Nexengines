"""Resident Engine Round 2 Part A — staff access, intake v2 PHI, weekly check-ins, documents, SA controls. Self-cleaning."""
import asyncio
import os
import sys
import uuid
from datetime import date, timedelta

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"testre{uuid.uuid4().hex[:6]}"
PW = "ResTest#2026"
START = (date.today() - timedelta(days=30)).isoformat()


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def call(c, who, method, path, body=None, **kw):
    return getattr(requests, method)(f"{API}{path}", headers=c[who], json=body, timeout=60, **kw)


@pytest.fixture(scope="module")
def c():
    sa = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    ctx = {"sa": sa}
    for who, perms in (("plain", []), ("cm", ["case_manager"]), ("cmphi", ["case_manager", "view_resident_phi"])):
        email = f"{TAG}_{who}@example.com"
        u = requests.post(f"{API}/admin/users", headers=sa, timeout=30,
                          json={"email": email, "password": PW, "name": f"TEST_RE {who}"}).json()["user"]
        for k in perms:
            assert call(ctx, "sa", "put", f"/re/sa/staff/{u['id']}/permissions", {"key": k, "granted": True}).status_code == 200
        ctx[who], ctx[f"{who}_id"] = _login(email, PW), u["id"]
    for n in ("A", "B", "C"):
        r = call(ctx, "sa", "post", "/re/residents", {"first_name": TAG, "last_name": n, "intake_date": START})
        ctx[f"r{n}"] = r.json()["id"]
    for rid, cm in ((ctx["rA"], ctx["cm_id"]), (ctx["rB"], ctx["cmphi_id"])):
        assert call(ctx, "sa", "put", f"/re/sa/residents/{rid}/case-manager", {"user_id": cm}).status_code == 200
    yield ctx

    async def cleanup(db):
        rids = await db.re_residents.distinct("id", {"first_name": TAG})
        for coll in ("re_checkins", "re_documents", "re_intake", "re_phase_history", "re_portal_tokens",
                     "re_participant_state", "re_case_notes", "re_check_ins"):
            await db[coll].delete_many({"resident_id": {"$in": rids}})
        await db.re_residents.delete_many({"id": {"$in": rids}})
        await db.users.delete_many({"email": {"$regex": f"^{TAG}"}})
    _db(cleanup)


# ── Staff access ───────────────────────────────────────────────────────────

def test_staff_access_controls(c):
    assert call(c, "cm", "get", "/re/sa/staff").status_code == 403
    staff = call(c, "sa", "get", "/re/sa/staff").json()
    assert set(staff["permissions"]) == {"view_resident_phi", "case_manager", "house_manager", "cao"}
    me = next(u for u in staff["staff"] if u["id"] == c["cmphi_id"])
    assert sorted(me["staff_permissions"]) == ["case_manager", "view_resident_phi"]
    assert call(c, "sa", "put", f"/re/sa/staff/{c['plain_id']}/permissions", {"key": "bogus", "granted": True}).status_code == 422
    sa_id = next(u["id"] for u in staff["staff"] if u["role"] == "super_admin")
    assert call(c, "sa", "put", f"/re/sa/staff/{sa_id}/permissions", {"key": "cao", "granted": False}).status_code == 409
    g = call(c, "sa", "put", f"/re/sa/staff/{c['plain_id']}/permissions", {"key": "cao", "granted": True}).json()
    assert g["staff_permissions"] == ["cao"]
    assert call(c, "sa", "put", f"/re/sa/staff/{c['plain_id']}/permissions", {"key": "cao", "granted": False}).json()["staff_permissions"] == []


def test_case_manager_scope(c):
    ids = [x["id"] for x in call(c, "cm", "get", "/re/residents").json()["residents"]]
    assert ids == [c["rA"]]
    assert call(c, "cm", "get", f"/re/residents/{c['rB']}/intake-form").status_code == 404
    assert call(c, "plain", "get", f"/re/residents/{c['rA']}/intake-form").status_code == 403
    assert call(c, "plain", "get", "/re/checkins").status_code == 403
    assert call(c, "plain", "get", "/re/documents", params={"resident_id": c["rA"]}).status_code == 403
    assert call(c, "sa", "put", f"/re/sa/residents/{c['rC']}/case-manager", {"user_id": c["plain_id"]}).status_code == 422


# ── Intake v2 + PHI ────────────────────────────────────────────────────────

HEALTH = {"current_medications": "Sertraline 50mg", "outstanding_warrants": "no", "legal_history": "2019 misdemeanor"}


def test_intake_flow_and_phi_encryption(c):
    f = call(c, "cm", "get", f"/re/residents/{c['rA']}/intake-form").json()
    assert f["status"] == "not_started" and f["can_view_phi"] is False
    assert "health" not in [s["key"] for s in f["schema"]] and "health" not in f["sections"]
    assert call(c, "cm", "put", f"/re/residents/{c['rA']}/intake-form", {"sections": {"health": HEALTH}}).status_code == 403
    assert call(c, "cm", "put", f"/re/residents/{c['rA']}/intake-form", {"sections": {"personal": {"bogus": 1}}}).status_code == 422
    s = call(c, "cm", "put", f"/re/residents/{c['rA']}/intake-form",
             {"sections": {"personal": {"legal_name": "Alex Test", "date_of_birth": "1990-01-02"}}}).json()
    assert s["status"] == "in_progress" and s["sections"]["personal"]["legal_name"] == "Alex Test"
    assert call(c, "cm", "post", f"/re/residents/{c['rA']}/intake-form/complete").status_code == 422
    a = call(c, "cm", "put", f"/re/residents/{c['rA']}/intake-form", {"sections": {"agreement": {"agreed": True}}}).json()
    assert a["sections"]["agreement"]["agreed"] is True and a["sections"]["agreement"]["agreed_at"]
    done = call(c, "cm", "post", f"/re/residents/{c['rA']}/intake-form/complete")
    assert done.status_code == 200 and done.json()["status"] == "complete"
    assert call(c, "cm", "post", f"/re/residents/{c['rA']}/intake-form/complete").status_code == 409
    res = call(c, "sa", "get", f"/re/residents/{c['rA']}").json()
    assert res["intake_status"] == "complete" and res["program_agreement_signed_at"]
    assert [h["to_status"] for h in res["history"] if h["type"] == "intake"] == ["in_progress", "complete"]


def test_phi_stored_encrypted_and_gated(c):
    r = call(c, "cmphi", "put", f"/re/residents/{c['rB']}/intake-form", {"sections": {"health": HEALTH}})
    assert r.status_code == 200 and r.json()["sections"]["health"] == HEALTH
    raw = _db(lambda db: db.re_intake.find_one({"resident_id": c["rB"], "schema_version": 2}))
    assert all(v.startswith("phi:") and "Sertraline" not in v for v in raw["sections"]["health"].values())
    assert call(c, "sa", "get", f"/re/residents/{c['rB']}/intake-form").json()["sections"]["health"] == HEALTH
    sa_id = c["cmphi_id"]
    call(c, "sa", "put", f"/re/sa/staff/{sa_id}/permissions", {"key": "view_resident_phi", "granted": False})
    c["cmphi_nophi"] = _login(f"{TAG}_cmphi@example.com", PW)
    v = call(c, "cmphi_nophi", "get", f"/re/residents/{c['rB']}/intake-form").json()
    assert "health" not in v["sections"] and v["can_view_phi"] is False
    call(c, "sa", "put", f"/re/sa/staff/{sa_id}/permissions", {"key": "view_resident_phi", "granted": True})


# ── Weekly check-ins ───────────────────────────────────────────────────────

def ck(c, who="cm", rid=None, day=None, **kw):
    return call(c, who, "post", "/re/checkins", {"resident_id": rid or c["rA"], "checkin_date": day or START, **kw})


def test_checkin_uniqueness_and_week(c):
    a = ck(c, employment_status="seeking", mood_rating=4, attended_sessions=["life_skills"],
           house_rule_violations=[{"rule": "curfew", "description": "late 20m"}], hours_worked=10.5)
    assert a.status_code == 201 and a.json()["week_number"] == 1 and a.json()["status"] == "draft"
    assert ck(c, day=(date.fromisoformat(START) + timedelta(days=6)).isoformat()).status_code == 409
    b = ck(c, day=(date.fromisoformat(START) + timedelta(days=7)).isoformat())
    assert b.status_code == 201 and b.json()["week_number"] == 2
    assert ck(c, day=(date.fromisoformat(START) - timedelta(days=1)).isoformat()).status_code == 422
    assert ck(c, day=(date.fromisoformat(START) + timedelta(days=14)).isoformat(), mood_rating=6).status_code == 422
    assert ck(c, day=(date.fromisoformat(START) + timedelta(days=14)).isoformat(), attended_sessions=["nap"]).status_code == 422
    assert ck(c, rid=c["rB"]).status_code == 404
    e = call(c, "cm", "patch", f"/re/checkins/{b.json()['id']}",
             {"checkin_date": (date.fromisoformat(START) + timedelta(days=2)).isoformat()})
    assert e.status_code == 409


def test_checkin_submit_review_readonly(c):
    rec = ck(c, rid=c["rB"], who="cmphi", day=(date.fromisoformat(START) + timedelta(days=21)).isoformat()).json()
    cid = rec["id"]
    assert call(c, "cmphi", "patch", f"/re/checkins/{cid}/submit").status_code == 422
    e = call(c, "cmphi", "patch", f"/re/checkins/{cid}", {"employment_status": "employed_part_time", "mood_rating": 3,
                                                           "program_fee_paid": True, "income_this_week": 250}).json()
    assert e["program_fee_paid"] is True and e["week_number"] == 4
    s0 = call(c, "sa", "get", "/re/checkins/summary").json()["count"]
    sub = call(c, "cmphi", "patch", f"/re/checkins/{cid}/submit").json()
    assert sub["status"] == "submitted" and call(c, "sa", "get", "/re/checkins/summary").json()["count"] == s0 + 1
    assert call(c, "cmphi", "patch", f"/re/checkins/{cid}", {"general_notes": "x"}).status_code == 409
    assert call(c, "cmphi", "patch", f"/re/checkins/{cid}/review", {"note": "x"}).status_code == 403
    rv = call(c, "sa", "patch", f"/re/checkins/{cid}/review", {"note": "Great week"}).json()
    assert rv["status"] == "reviewed" and rv["review_notes"] == "Great week" and rv["reviewed_by"]
    assert [h["to_status"] for h in rv["history"]] == ["draft", "draft", "submitted", "reviewed"]
    assert call(c, "sa", "patch", f"/re/checkins/{cid}", {"general_notes": "x"}).status_code == 409
    assert call(c, "sa", "patch", f"/re/checkins/{cid}/review", {"note": "x"}).status_code == 409
    assert [x["resident_id"] for x in call(c, "cm", "get", "/re/checkins").json()["records"]] == [c["rA"]] * 2


# ── Documents ─────────────────────────────────────────────────────────────

def up(c, who, rid, dtype, name="doc.pdf"):
    return requests.post(f"{API}/re/documents/upload", headers=c[who], timeout=60,
                         data={"resident_id": rid, "document_type": dtype, "label": f"{TAG} {dtype}"},
                         files={"file": (name, b"%PDF-1.4 test", "application/pdf")})


def test_document_permission_gating(c):
    a = up(c, "cm", c["rA"], "id_government")
    assert a.status_code == 201 and a.json()["is_phi"] is False and a.json()["status"] == "active"
    assert up(c, "cm", c["rA"], "medical_record").status_code == 403
    assert up(c, "cm", c["rA"], "selfie").status_code == 422
    assert up(c, "cm", c["rB"], "lease").status_code == 404
    p = up(c, "sa", c["rA"], "medical_record")
    assert p.status_code == 201 and p.json()["is_phi"] is True
    cm_list = call(c, "cm", "get", "/re/documents", params={"resident_id": c["rA"]}).json()
    assert [d["id"] for d in cm_list["documents"]] == [a.json()["id"]] and cm_list["active_count"] == 1
    assert requests.get(f"{API}/re/documents/{p.json()['id']}/file", headers=c["cm"], timeout=30).status_code == 404
    assert requests.get(f"{API}/re/documents/{a.json()['id']}/file", headers=c["cm"], timeout=30).status_code == 200
    sa_list = call(c, "sa", "get", "/re/documents", params={"resident_id": c["rA"]}).json()
    assert len(sa_list["documents"]) == 2 and sa_list["active_count"] == 2
    raw = _db(lambda db: db.re_documents.find_one({"id": p.json()["id"]}))
    assert not any(isinstance(v, (bytes, bytearray)) for v in raw.values()) and raw["file_url"].startswith("/api/re/documents/")


def test_document_archive_restore(c):
    d = up(c, "cm", c["rA"], "lease").json()
    assert call(c, "cm", "patch", f"/re/documents/{d['id']}/archive").status_code == 403
    ar = call(c, "sa", "patch", f"/re/documents/{d['id']}/archive").json()
    assert ar["status"] == "archived" and ar["history"][-1]["to_status"] == "archived"
    assert call(c, "sa", "patch", f"/re/documents/{d['id']}/archive").status_code == 409
    assert call(c, "sa", "patch", f"/re/documents/{d['id']}/restore").json()["status"] == "active"
    assert call(c, "sa", "delete", f"/re/documents/{d['id']}").json()["status"] == "archived"
    assert _db(lambda db: db.re_documents.count_documents({"id": d["id"]})) == 1


# ── SA controls ───────────────────────────────────────────────────────────

def test_sa_controls_guard(c):
    for m, p in (("get", "/re/sa/residents"), ("post", f"/re/sa/residents/{c['rC']}/magic-link")):
        assert call(c, "cm", m, p).status_code == 403
    assert call(c, "cm", "post", f"/re/sa/residents/{c['rC']}/status", {"to": "on_leave", "reason": "x"}).status_code == 403


def test_status_management(c):
    rid = c["rC"]
    assert call(c, "sa", "post", f"/re/sa/residents/{rid}/status", {"to": "on_leave", "reason": " "}).status_code == 422
    assert call(c, "sa", "post", f"/re/sa/residents/{rid}/status", {"to": "archived", "reason": "x"}).status_code == 422
    assert call(c, "sa", "post", f"/re/sa/residents/{rid}/status", {"to": "active", "reason": "x"}).status_code == 409
    s = call(c, "sa", "post", f"/re/sa/residents/{rid}/status", {"to": "on_leave", "reason": f"{TAG} family"}).json()
    assert s["status"] == "on_leave"
    assert call(c, "sa", "patch", f"/re/residents/{rid}", {"status": "active"}).status_code == 422
    call(c, "sa", "post", f"/re/sa/residents/{rid}/status", {"to": "exited", "reason": "left"})
    h = call(c, "sa", "get", f"/re/sa/residents/{rid}/history").json()["history"]
    st = [(x["from_status"], x["to_status"], x["reason"]) for x in h if x["type"] == "status"]
    assert st[:2] == [("on_leave", "exited", "left"), ("active", "on_leave", f"{TAG} family")]
    assert all(x["actor"]["email"] for x in h[:2])
    assert rid in [x["id"] for x in call(c, "sa", "get", "/re/residents", params={"status": "inactive"}).json()["residents"]]
    call(c, "sa", "post", f"/re/sa/residents/{rid}/status", {"to": "active", "reason": "returned"})


def test_phase_override(c):
    rid = c["rC"]
    assert call(c, "sa", "post", f"/re/sa/residents/{rid}/phase", {"to": "II", "reason": ""}).status_code == 422
    assert call(c, "sa", "post", f"/re/sa/residents/{rid}/phase", {"to": "IV", "reason": "x"}).status_code == 422
    assert call(c, "sa", "post", f"/re/sa/residents/{rid}/phase", {"to": "I", "reason": "x"}).status_code == 409
    a = call(c, "sa", "post", f"/re/sa/residents/{rid}/phase", {"to": "III", "reason": "fast track"}).json()
    assert (a["from_phase"], a["current_phase"], a["direction"]) == ("I", "III", "advance")
    b = call(c, "sa", "post", f"/re/sa/residents/{rid}/phase", {"to": "II", "reason": "setback"}).json()
    assert b["direction"] == "revert"
    ph = call(c, "sa", "get", "/re/phase-history", params={"resident_id": rid}).json()["history"]
    assert ph[0]["override"] is True and ph[0]["reason"] == "setback"
    h = call(c, "sa", "get", f"/re/sa/residents/{rid}/history").json()["history"]
    assert h[0]["type"] == "phase_override_revert" and h[1]["type"] == "phase_override_advance"


def test_magic_link(c):
    rid = c["rC"]
    one = call(c, "sa", "post", f"/re/sa/residents/{rid}/magic-link").json()
    two = call(c, "sa", "post", f"/re/sa/residents/{rid}/magic-link").json()
    assert one["token"].startswith("rp_") and two["path"] == f"/portal/resident?token={two['token']}"
    assert requests.get(f"{API}/re/portal", params={"token": one["token"]}, timeout=30).status_code == 401
    assert requests.get(f"{API}/re/portal", params={"token": two["token"]}, timeout=30).status_code == 200
    assert call(c, "sa", "get", f"/re/sa/residents/{rid}/history").json()["history"][0]["type"] == "magic_link"


def test_audits(c):
    allr = call(c, "sa", "get", "/re/sa/residents").json()
    mine = {x["id"]: x for x in allr["residents"] if x["first_name"] == TAG}
    assert mine[c["rA"]]["agreement_signed"] is True and mine[c["rC"]]["agreement_signed"] is False
    assert allr["unsigned"] >= 2
    done = [x["id"] for x in call(c, "sa", "get", "/re/sa/residents", params={"intake_status": "complete"}).json()["residents"]]
    ns = [x["id"] for x in call(c, "sa", "get", "/re/sa/residents", params={"intake_status": "not_started"}).json()["residents"]]
    ip = [x["id"] for x in call(c, "sa", "get", "/re/sa/residents", params={"intake_status": "in_progress"}).json()["residents"]]
    assert c["rA"] in done and c["rC"] in ns and c["rB"] in ip


def test_archive_and_migration(c):
    r = call(c, "sa", "post", "/re/residents", {"first_name": TAG, "last_name": "Mig"}).json()
    assert call(c, "sa", "delete", f"/re/residents/{r['id']}").json()["status"] == "exited"
    _db(lambda db: db.re_residents.update_one({"id": r["id"]}, {"$set": {"status": "archived"}}))
    from resident_engine import migrate_round2
    _db(migrate_round2)
    doc = call(c, "sa", "get", f"/re/residents/{r['id']}").json()
    assert doc["status"] == "exited" and doc["history"][-1]["reason"].startswith("Status migration")


def test_caps(c):
    m = call(c, "sa", "get", "/nex-os/capability-metrics").json()["metrics"]
    assert {"cap_re_intake", "cap_re_checkin", "cap_re_docs", "cap_re_sa"} <= set(m) and "cap_16" not in m
