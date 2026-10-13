"""Partner Engine — auth, permissions, assignment-scoped access, transitions, referral conversion. Self-cleaning."""
import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"testpar{uuid.uuid4().hex[:6]}"
STAFF_EMAIL = f"{TAG}_staff@example.com"
PW = "PartnerPass#2026"


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


def sa(c, method, path, body=None, who="sa"):
    return getattr(requests, method)(f"{API}{path}", headers=c[who], json=body, timeout=60)


def pt(tok, method, path, body=None):
    return getattr(requests, method)(f"{API}{path}", headers=H(tok), json=body, timeout=60)


def make_partner(c, kind, org=""):
    r = sa(c, "post", "/par/partners", {"first_name": "Test", "last_name": f"{TAG} {kind}", "type": kind,
                                         "email": f"{TAG}_{kind}_{uuid.uuid4().hex[:4]}@example.com",
                                         "organization": org})
    assert r.status_code == 201, r.text
    return r.json()


def onboard(c, p):
    inv = sa(c, "post", f"/par/partners/{p['id']}/invite").json()
    token = parse_qs(urlparse(inv["invite_url"]).query)["token"][0]
    r = requests.post(f"{API}/par/auth/set-password", json={"token": token, "password": PW}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def c():
    s = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    requests.post(f"{API}/admin/users", headers=s, timeout=30, json={"email": STAFF_EMAIL, "password": PW, "name": "TEST_PAR staff"})
    ctx = {"sa": s, "staff": _login(STAFF_EMAIL, PW)}
    ctx["r1"], ctx["r2"] = (sa(ctx, "post", "/re/residents", {"first_name": TAG, "last_name": n}).json()["id"]
                            for n in ("One", "Two"))
    for kind in ("volunteer_mentor", "agency_caseworker", "org_ambassador"):
        p = make_partner(ctx, kind, org=f"{TAG} County" if kind == "agency_caseworker" else "")
        ctx[kind], ctx[f"{kind}_tok"] = p, onboard(ctx, p)
    yield ctx

    async def cleanup(db):
        ids = [p["id"] async for p in db.par_partners.find({"email": {"$regex": f"^{TAG}"}}, {"id": 1})]
        for coll, key in (("par_assignments", "partner_id"), ("par_sponsorships", "partner_id"),
                          ("par_permissions", "partner_id"), ("par_invite_tokens", "partner_id"),
                          ("par_referrals", "submitted_by")):
            await db[coll].delete_many({key: {"$in": ids}})
        await db.par_partners.delete_many({"id": {"$in": ids}})
        await db.par_login_attempts.delete_many({"identifier": {"$regex": TAG}})
        await db.fin_agency_distributions.delete_many({"id": {"$regex": f"^{TAG}"}})
        rids = [r["id"] async for r in db.re_residents.find({"$or": [{"first_name": TAG}, {"last_name": {"$regex": TAG}}]}, {"id": 1})]
        for coll in ("re_phase_history", "re_participant_state", "re_intake"):
            await db[coll].delete_many({"resident_id": {"$in": rids}})
        await db.re_residents.delete_many({"id": {"$in": rids}})
        await db.users.delete_many({"email": STAFF_EMAIL})
    _db(cleanup)


# ── Auth ───────────────────────────────────────────────────────────────────

def test_partner_admin_is_super_admin_only(c):
    assert sa(c, "get", "/par/partners", who="staff").status_code == 403
    assert sa(c, "post", "/par/partners", {"first_name": "a", "last_name": "b", "email": f"{TAG}_x@example.com",
                                           "type": "volunteer_mentor"}, who="staff").status_code == 403
    for path in ("/par/assignments", "/par/referrals", "/par/sponsorships", "/par/stats"):
        assert sa(c, "get", path, who="staff").status_code == 403


def test_partner_create_validation(c):
    base = {"first_name": "a", "last_name": "b", "email": f"{TAG}_v@example.com", "type": "volunteer_mentor"}
    assert sa(c, "post", "/par/partners", {**base, "type": "donor"}).status_code == 422
    assert sa(c, "post", "/par/partners", {**base, "email": "nope"}).status_code == 422
    p = make_partner(c, "volunteer_mentor")
    assert p["status"] == "pending" and "password_hash" not in p and p["history"][0]["to_status"] == "pending"
    assert sa(c, "post", "/par/partners", {**base, "email": p["email"].upper()}).status_code == 409
    assert all("password_hash" not in x for x in sa(c, "get", "/par/partners").json()["records"])


def test_invite_set_password_and_login(c):
    p = make_partner(c, "volunteer_mentor")
    s0 = sa(c, "get", "/par/partners/summary").json()["count"]
    first = sa(c, "post", f"/par/partners/{p['id']}/invite").json()
    assert "/partner/set-password?token=" in first["invite_url"] and "email_sent" in first
    inv = sa(c, "post", f"/par/partners/{p['id']}/invite").json()
    old = parse_qs(urlparse(first["invite_url"]).query)["token"][0]
    tok = parse_qs(urlparse(inv["invite_url"]).query)["token"][0]
    assert requests.get(f"{API}/par/auth/invite", params={"token": old}, timeout=30).status_code == 400
    assert requests.get(f"{API}/par/auth/invite", params={"token": tok}, timeout=30).json()["email"] == p["email"]
    rec = sa(c, "get", f"/par/partners/{p['id']}").json()
    assert rec["invite_sent_at"] and "Invite sent" in rec["history"][-1]["note"]
    assert requests.post(f"{API}/par/auth/set-password", json={"token": tok, "password": "short"}, timeout=30).status_code == 422
    r = requests.post(f"{API}/par/auth/set-password", json={"token": tok, "password": PW}, timeout=30)
    assert r.status_code == 200 and r.json()["partner"]["status"] == "active"
    assert requests.post(f"{API}/par/auth/set-password", json={"token": tok, "password": PW}, timeout=30).status_code == 400
    assert sa(c, "get", "/par/partners/summary").json()["count"] == s0 - 1
    assert requests.post(f"{API}/par/auth/login", json={"email": p["email"], "password": "wrong"}, timeout=30).status_code == 401
    ok = requests.post(f"{API}/par/auth/login", json={"email": p["email"].upper(), "password": PW}, timeout=30)
    assert ok.status_code == 200 and "password_hash" not in ok.json()["partner"]
    me = pt(ok.json()["token"], "get", "/par/auth/me").json()
    assert me["partner"]["id"] == p["id"] and me["permissions"]["view_resident_profile"]["granted"]
    assert sa(c, "get", f"/par/partners/{p['id']}").json()["last_login_at"]


def test_expired_invite_rejected(c):
    p = make_partner(c, "volunteer_mentor")
    inv = sa(c, "post", f"/par/partners/{p['id']}/invite").json()
    tok = parse_qs(urlparse(inv["invite_url"]).query)["token"][0]
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    _db(lambda db: db.par_invite_tokens.update_many({"partner_id": p["id"]}, {"$set": {"expires_at": past}}))
    assert requests.post(f"{API}/par/auth/set-password", json={"token": tok, "password": PW}, timeout=30).status_code == 400


def test_token_separation(c):
    tok = c["volunteer_mentor_tok"]
    assert pt(tok, "get", "/auth/me").status_code == 401
    assert pt(tok, "get", "/fin/residents").status_code == 401
    assert pt(tok, "get", "/par/partners").status_code == 401
    assert sa(c, "get", "/par/portal/me").status_code == 401
    assert sa(c, "get", "/par/auth/me").status_code == 401


def test_brute_force_lockout(c):
    p = make_partner(c, "volunteer_mentor")
    onboard(c, p)
    for _ in range(5):
        assert requests.post(f"{API}/par/auth/login", json={"email": p["email"], "password": "bad"}, timeout=30).status_code == 401
    assert requests.post(f"{API}/par/auth/login", json={"email": p["email"], "password": PW}, timeout=30).status_code == 429


def test_deactivate_blocks_access(c):
    p = make_partner(c, "volunteer_mentor")
    tok = onboard(c, p)
    d = sa(c, "patch", f"/par/partners/{p['id']}/deactivate").json()
    assert d["status"] == "inactive" and d["history"][-1]["from_status"] == "active"
    assert pt(tok, "get", "/par/portal/me").status_code == 401
    assert requests.post(f"{API}/par/auth/login", json={"email": p["email"], "password": PW}, timeout=30).status_code == 403
    assert sa(c, "post", f"/par/partners/{p['id']}/invite").status_code == 409
    assert sa(c, "patch", f"/par/partners/{p['id']}/activate").json()["status"] == "active"
    assert pt(tok, "get", "/par/portal/me").status_code == 200
    assert sa(c, "patch", f"/par/partners/{p['id']}/activate").status_code == 409


def test_edit_partner(c):
    p = make_partner(c, "org_ambassador")
    e = sa(c, "patch", f"/par/partners/{p['id']}", {"organization": f"{TAG} Church", "phone": "555"}).json()
    assert e["organization"] == f"{TAG} Church" and "Profile edited" in e["history"][-1]["note"]


# ── Permissions ─────────────────────────────────────────────────────────────

def test_type_defaults(c):
    exp = {"volunteer_mentor": {"view_resident_profile", "view_resident_pillar"},
           "agency_caseworker": {"view_resident_profile", "view_resident_pillar", "view_resident_phi", "view_agency_distributions"},
           "org_ambassador": {"view_program_stats", "submit_referrals", "manage_sponsorships"}}
    for kind, keys in exp.items():
        perms = sa(c, "get", f"/par/partners/{c[kind]['id']}/permissions").json()["permissions"]
        assert {k for k, v in perms.items() if v["granted"]} == keys
        assert all(v["source"] == "type_default" for v in perms.values())
        assert "access_all_residents" in perms


def test_overrides_and_enforcement(c):
    pid, tok = c["volunteer_mentor"]["id"], c["volunteer_mentor_tok"]
    assert pt(tok, "get", "/par/portal/stats").status_code == 403
    assert sa(c, "put", f"/par/partners/{pid}/permissions/bogus", {"granted": True}).status_code == 422
    assert sa(c, "put", f"/par/partners/{pid}/permissions/view_program_stats", {"granted": True}, who="staff").status_code == 403
    g = sa(c, "put", f"/par/partners/{pid}/permissions/view_program_stats", {"granted": True}).json()["permissions"]
    assert g["view_program_stats"] == {**g["view_program_stats"], "granted": True, "source": "override", "default": False}
    assert pt(tok, "get", "/par/portal/stats").status_code == 200
    d = sa(c, "put", f"/par/partners/{pid}/permissions/view_resident_profile", {"granted": False}).json()["permissions"]
    assert d["view_resident_profile"]["granted"] is False and d["view_resident_profile"]["source"] == "override"
    assert pt(tok, "get", "/par/portal/residents").status_code == 403
    for key in ("view_program_stats", "view_resident_profile"):
        sa(c, "put", f"/par/partners/{pid}/permissions/{key}", {"granted": None})
    perms = sa(c, "get", f"/par/partners/{pid}/permissions").json()["permissions"]
    assert perms["view_resident_profile"]["granted"] and perms["view_resident_profile"]["source"] == "type_default"
    assert pt(tok, "get", "/par/portal/stats").status_code == 403
    notes = [h["note"] for h in sa(c, "get", f"/par/partners/{pid}").json()["history"]]
    assert any("granted (override)" in n for n in notes) and any("reset to type default" in n for n in notes)


# ── Assignments + scoped access ───────────────────────────────────────────

def test_assignment_rules(c):
    m, a = c["volunteer_mentor"]["id"], c["org_ambassador"]["id"]
    assert sa(c, "post", "/par/assignments", {"partner_id": m}).status_code == 422
    assert sa(c, "post", "/par/assignments", {"partner_id": a, "resident_id": c["r1"]}).status_code == 422
    assert sa(c, "post", "/par/assignments", {"partner_id": m, "resident_id": "nope"}).status_code == 404
    pw = sa(c, "post", "/par/assignments", {"partner_id": a, "notes": TAG})
    assert pw.status_code == 201 and pw.json()["resident_id"] is None and pw.json()["partner_name"].startswith("Test")
    assert sa(c, "post", "/par/assignments", {"partner_id": a}).status_code == 409


def test_assignment_scoped_access(c):
    m, tok = c["volunteer_mentor"]["id"], c["volunteer_mentor_tok"]
    assert pt(tok, "get", "/par/portal/residents").json()["residents"] == []
    assert pt(tok, "get", f"/par/portal/residents/{c['r1']}").status_code == 404
    s0 = sa(c, "get", "/par/assignments/summary").json()["count"]
    asg = sa(c, "post", "/par/assignments", {"partner_id": m, "resident_id": c["r1"], "notes": TAG}).json()
    assert asg["status"] == "active" and asg["assigned_by"]["email"]
    assert sa(c, "get", "/par/assignments/summary").json()["count"] == s0 + 1
    assert sa(c, "post", "/par/assignments", {"partner_id": m, "resident_id": c["r1"]}).status_code == 409
    rows = pt(tok, "get", "/par/portal/residents").json()["residents"]
    assert [x["id"] for x in rows] == [c["r1"]] and rows[0]["assignment"]
    assert not {"government_ids", "housing", "case_manager"} & set(rows[0])
    prof = pt(tok, "get", f"/par/portal/residents/{c['r1']}").json()
    assert prof["current_phase"] == "I" and prof["assignment"]["id"] == asg["id"]
    assert pt(tok, "get", f"/par/portal/residents/{c['r1']}/pillar").json()["state"]["pillar_progress"]
    assert pt(tok, "get", f"/par/portal/residents/{c['r2']}").status_code == 404
    assert pt(tok, "get", f"/par/portal/residents/{c['r1']}/phi").status_code == 403
    assert pt(tok, "get", f"/par/portal/residents/{c['r1']}/finance").status_code == 403
    sa(c, "put", f"/par/partners/{m}/permissions/access_all_residents", {"granted": True})
    assert c["r2"] in [x["id"] for x in pt(tok, "get", "/par/portal/residents").json()["residents"]]
    assert pt(tok, "get", f"/par/portal/residents/{c['r2']}").status_code == 200
    sa(c, "put", f"/par/partners/{m}/permissions/access_all_residents", {"granted": None})
    e = sa(c, "patch", f"/par/assignments/{asg['id']}/end").json()
    assert e["status"] == "ended" and e["end_date"] and e["history"][-1]["to_status"] == "ended"
    assert sa(c, "patch", f"/par/assignments/{asg['id']}/end").status_code == 409
    assert pt(tok, "get", f"/par/portal/residents/{c['r1']}").status_code == 404


def test_phi_and_finance_gates(c):
    cw, tok = c["agency_caseworker"]["id"], c["agency_caseworker_tok"]
    assert pt(tok, "get", f"/par/portal/residents/{c['r2']}/phi").status_code == 404
    sa(c, "post", "/par/assignments", {"partner_id": cw, "resident_id": c["r2"], "notes": TAG})
    phi = pt(tok, "get", f"/par/portal/residents/{c['r2']}/phi")
    assert phi.status_code == 200 and "answers" in phi.json()
    assert pt(tok, "get", f"/par/portal/residents/{c['r2']}/finance").status_code == 403
    sa(c, "put", f"/par/partners/{cw}/permissions/view_resident_finance", {"granted": True})
    fin = pt(tok, "get", f"/par/portal/residents/{c['r2']}/finance").json()
    assert set(fin["balances"]) >= {"checking", "savings"} and fin["recent"] == []
    sa(c, "put", f"/par/partners/{cw}/permissions/view_resident_phi", {"granted": False})
    assert pt(tok, "get", f"/par/portal/residents/{c['r2']}/phi").status_code == 403


def test_agency_distributions_scoped_to_org(c):
    rows = [{"id": f"{TAG}_ad{i}", "agency_name": n, "direction": "inbound", "amount": 10, "status": "processed",
             "distribution_date": "2026-10-01", "purpose": TAG, "document_path": "x"}
            for i, n in enumerate((f"{TAG} county", f"{TAG} Other"))]
    _db(lambda db: db.fin_agency_distributions.insert_many(rows))
    d = pt(c["agency_caseworker_tok"], "get", "/par/portal/agency-distributions").json()
    assert [x["id"] for x in d["records"]] == [f"{TAG}_ad0"] and "document_path" not in d["records"][0]
    assert pt(c["volunteer_mentor_tok"], "get", "/par/portal/agency-distributions").status_code == 403


# ── Referrals ──────────────────────────────────────────────────────────────

def referral_body(**kw):
    return {"referral_date": "2026-10-10", "first_name": "Ref", "last_name": f"{TAG} Person", "phone": "555-0100",
            "email": f"{TAG}_ref@example.com", "age": 34, "situation_summary": f"{TAG} needs housing", **kw}


def test_referral_submit_permissions(c):
    assert pt(c["volunteer_mentor_tok"], "post", "/par/portal/referrals", referral_body()).status_code == 403
    assert sa(c, "post", "/par/referrals", {**referral_body(), "submitted_by": c["volunteer_mentor"]["id"]}).status_code == 403
    r = pt(c["org_ambassador_tok"], "post", "/par/portal/referrals", referral_body())
    assert r.status_code == 201 and r.json()["status"] == "submitted"
    assert pt(c["org_ambassador_tok"], "post", "/par/portal/referrals", referral_body(first_name=" ")).status_code == 422
    mine = pt(c["org_ambassador_tok"], "get", "/par/portal/referrals").json()["records"]
    assert [x["id"] for x in mine] == [r.json()["id"]]
    on_behalf = sa(c, "post", "/par/referrals", {**referral_body(), "submitted_by": c["org_ambassador"]["id"]})
    assert on_behalf.status_code == 201 and on_behalf.json()["partner_name"].startswith("Test")


def test_referral_transitions_and_convert(c):
    rid = pt(c["org_ambassador_tok"], "post", "/par/portal/referrals", referral_body()).json()["id"]
    s0 = sa(c, "get", "/par/referrals/summary").json()
    assert sa(c, "post", f"/par/referrals/{rid}/convert").status_code == 409
    rv = sa(c, "patch", f"/par/referrals/{rid}/review").json()
    assert rv["status"] == "reviewing" and rv["reviewed_by"]
    s1 = sa(c, "get", "/par/referrals/summary").json()
    assert (s1["submitted"], s1["reviewing"]) == (s0["submitted"] - 1, s0["reviewing"] + 1)
    assert sa(c, "patch", f"/par/referrals/{rid}/review").status_code == 409
    acc = sa(c, "patch", f"/par/referrals/{rid}/accept", {"note": "Good fit"}).json()
    assert acc["status"] == "accepted" and acc["decision_notes"] == "Good fit"
    assert [h["to_status"] for h in acc["history"]] == ["submitted", "reviewing", "accepted"]
    assert sa(c, "patch", f"/par/referrals/{rid}/decline", {"note": "x"}).status_code == 409
    conv = sa(c, "post", f"/par/referrals/{rid}/convert")
    assert conv.status_code == 201, conv.text
    res = conv.json()["resident"]
    assert (res["first_name"], res["last_name"]) == ("Ref", f"{TAG} Person")
    assert res["contact"] == {"phone": "555-0100", "email": f"{TAG}_ref@example.com"}
    assert conv.json()["referral"]["resident_id"] == res["id"]
    doc = sa(c, "get", f"/re/residents/{res['id']}").json()
    assert doc["status"] == "active" and doc["current_phase"] == "I"
    assert sa(c, "post", f"/par/referrals/{rid}/convert").status_code == 409


def test_referral_decline_and_withdraw(c):
    a = pt(c["org_ambassador_tok"], "post", "/par/portal/referrals", referral_body()).json()["id"]
    assert sa(c, "patch", f"/par/referrals/{a}/decline", {"note": " "}).status_code == 422
    d = sa(c, "patch", f"/par/referrals/{a}/decline", {"note": f"{TAG} no beds"}).json()
    assert d["status"] == "declined" and d["decision_notes"] == f"{TAG} no beds"
    assert sa(c, "patch", f"/par/referrals/{a}/withdraw").status_code == 409
    b = pt(c["org_ambassador_tok"], "post", "/par/portal/referrals", referral_body()).json()["id"]
    w = sa(c, "patch", f"/par/referrals/{b}/withdraw", {"note": "moved away"}).json()
    assert w["status"] == "withdrawn" and w["history"][-1]["from_status"] == "submitted"
    assert sa(c, "patch", f"/par/referrals/{b}/accept").status_code == 409


# ── Sponsorships ───────────────────────────────────────────────────────────

def sp(c, **kw):
    body = {"partner_id": c["org_ambassador"]["id"], "sponsorship_type": "monthly", "amount": 250,
            "description": f"{TAG} beds", "start_date": "2026-10-01", **kw}
    return sa(c, "post", "/par/sponsorships", body)


def test_sponsorship_validation(c):
    assert sp(c, partner_id=c["volunteer_mentor"]["id"]).status_code == 422
    assert sp(c, amount=None).status_code == 422
    assert sp(c, sponsorship_type="yearly").status_code == 422
    assert sp(c, end_date="2026-01-01").status_code == 422
    k = sp(c, sponsorship_type="in_kind", amount=99)
    assert k.status_code == 201 and k.json()["amount"] is None


def test_sponsorship_transitions_and_portal(c):
    s0 = sa(c, "get", "/par/sponsorships/summary").json()
    a = sp(c).json()
    s1 = sa(c, "get", "/par/sponsorships/summary").json()
    assert s1["count"] == s0["count"] + 1 and round(s1["monthly"] - s0["monthly"], 2) == 250
    up = requests.post(f"{API}/par/sponsorships/{a['id']}/document", headers=c["sa"], timeout=60,
                       files={"file": ("pledge.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert up.status_code == 201 and up.json()["document_url"] == f"/api/par/sponsorships/{a['id']}/document"
    doc = _db(lambda db: db.par_sponsorships.find_one({"id": a["id"]}))
    assert not any(isinstance(v, (bytes, bytearray)) for v in doc.values()) and doc["document_path"].startswith(
        doc["document_path"].split("/")[0] + "/par/")
    assert sa(c, "patch", f"/par/sponsorships/{a['id']}/cancel", {"note": ""}).status_code == 422
    x = sa(c, "patch", f"/par/sponsorships/{a['id']}/cancel", {"note": f"{TAG} budget"}).json()
    assert x["status"] == "cancelled" and x["cancel_reason"] == f"{TAG} budget"
    assert sa(c, "patch", f"/par/sponsorships/{a['id']}/complete").status_code == 409
    assert requests.post(f"{API}/par/sponsorships/{a['id']}/document", headers=c["sa"], timeout=60,
                         files={"file": ("p.pdf", b"x", "application/pdf")}).status_code == 409
    b = sp(c, sponsorship_type="one_time", amount=500).json()
    assert sa(c, "patch", f"/par/sponsorships/{b['id']}/complete").json()["status"] == "completed"
    mine = pt(c["org_ambassador_tok"], "get", "/par/portal/sponsorships").json()["records"]
    assert {a["id"], b["id"]} <= {x["id"] for x in mine} and all("document_path" not in x for x in mine)
    assert pt(c["volunteer_mentor_tok"], "get", "/par/portal/sponsorships").status_code == 403


# ── Program stats ──────────────────────────────────────────────────────────

def test_program_stats_aggregate_only(c):
    s = sa(c, "get", "/par/stats").json()
    assert set(s) == {"residents", "pillars", "donations", "sponsorships", "partners", "referrals"}
    assert len(s["pillars"]) == 4 and all(0 <= p["completion_pct"] <= 100 for p in s["pillars"])
    assert s["partners"]["by_type"]["org_ambassador"] >= 1
    assert s["referrals"]["accepted"] >= 1 and s["referrals"]["acceptance_rate"] is not None
    p = pt(c["org_ambassador_tok"], "get", "/par/portal/stats")
    assert p.status_code == 200
    blob = p.text
    for leak in (c["r1"], c["r2"], TAG, "first_name", "last_name", "resident_id"):
        assert leak not in blob


def test_capabilities_registered(c):
    m = sa(c, "get", "/nex-os/capability-metrics").json()["metrics"]
    assert {f"cap_par_0{i}" for i in range(1, 6)} <= set(m)
