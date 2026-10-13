"""Document Engine — templates, AI generation, PDF finalize/storage, assignments, 72h tokens, e-signatures,
portals, vault and all status transitions. Self-cleaning."""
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
TAG = f"testdoc{uuid.uuid4().hex[:6]}"
STAFF_EMAIL = f"{TAG}_staff@example.com"
PW = "DocPass#2026"


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def call(c, method, path, body=None, who="sa"):
    hdr = c[who] if isinstance(who, str) else who
    return getattr(requests, method)(f"{API}{path}", headers=hdr, json=body, timeout=180)


def pub(method, path, body=None):
    return getattr(requests, method)(f"{API}{path}", json=body, timeout=60)


def token_of(a):
    return parse_qs(urlparse(a["link"]).query)["token"][0]


def statuses(rec):
    return [h["to_status"] for h in rec["history"]]


def make_finalized(c, title):
    """Insert a draft directly (no LLM spend) and finalize it through the API."""
    did = f"{TAG}-{uuid.uuid4().hex[:8]}"
    _db(lambda db: db.doc_documents.insert_one({
        "id": did, "template_id": c["tpl"]["id"], "template_name": "t", "document_type": "MOU", "org_header": True,
        "title": f"{TAG} {title}", "variable_values": {}, "ai_draft": "## Terms\nBoth parties agree.\n- Item one",
        "edited_content": None, "final_content": None, "status": "draft", "pdf_url": None, "void_reason": None,
        "created_by": {"id": None, "name": "test"}, "created_at": datetime.now(timezone.utc).isoformat(),
        "history": [{"to_status": "draft"}]}))
    r = call(c, "post", f"/doc/documents/{did}/finalize")
    assert r.status_code == 200, r.text
    return r.json()


def assign(c, doc, **kw):
    body = {"document_id": doc["id"], "recipient_type": "public", "recipient_name": f"{TAG} Public",
            "recipient_email": f"{TAG}_pub@example.com", "assignment_type": "signature_required", **kw}
    r = call(c, "post", "/doc/assignments", body)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def c():
    s = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    requests.post(f"{API}/admin/users", headers=s, timeout=30, json={"email": STAFF_EMAIL, "password": PW, "name": f"{TAG} staff"})
    ctx = {"sa": s, "staff": _login(STAFF_EMAIL, PW)}
    ctx["staff_id"] = requests.get(f"{API}/auth/me", headers=ctx["staff"], timeout=30).json()["id"]
    tpl = call(ctx, "post", "/doc/templates", {
        "template_name": f"{TAG} Reference", "document_type": "Reference Letter", "description": "test",
        "base_prompt": "Write a short (under 120 words) reference letter for the resident named below.",
        "variable_fields": [{"label": "Resident name", "field_type": "text", "required": True},
                            {"label": "Program start", "field_type": "date"}]})
    assert tpl.status_code == 201, tpl.text
    ctx["tpl"] = tpl.json()
    yield ctx

    async def cleanup(db):
        docs = [d["id"] async for d in db.doc_documents.find({"title": {"$regex": f"^{TAG}"}}, {"id": 1})]
        await db.doc_signatures.delete_many({"document_id": {"$in": docs}})
        await db.doc_assignments.delete_many({"document_id": {"$in": docs}})
        await db.doc_documents.delete_many({"id": {"$in": docs}})
        await db.doc_templates.delete_many({"template_name": {"$regex": f"^{TAG}"}})
        await db.doc_config.update_one({"key": "document_types"}, {"$pull": {"values": {"$regex": f"^{TAG}"}}})
        pids = [p["id"] async for p in db.par_partners.find({"email": {"$regex": f"^{TAG}"}}, {"id": 1})]
        for coll in ("par_permissions", "par_invite_tokens", "par_assignments"):
            await db[coll].delete_many({"partner_id": {"$in": pids}})
        await db.par_partners.delete_many({"id": {"$in": pids}})
        await db.par_login_attempts.delete_many({"identifier": {"$regex": TAG}})
        rids = [r["id"] async for r in db.re_residents.find({"first_name": TAG}, {"id": 1})]
        for coll in ("re_phase_history", "re_participant_state", "re_intake", "re_portal_tokens"):
            await db[coll].delete_many({"resident_id": {"$in": rids}})
        await db.re_residents.delete_many({"id": {"$in": rids}})
        await db.users.delete_many({"email": STAFF_EMAIL})
    _db(cleanup)


# ── Config + templates ─────────────────────────────────────────────────────

def test_document_types_extensible_by_sa_only(c):
    assert "MOU" in call(c, "get", "/doc/config").json()["document_types"]
    assert call(c, "post", "/doc/config/document-types", {"name": f"{TAG} Grant"}, who="staff").status_code == 403
    r = call(c, "post", "/doc/config/document-types", {"name": f"{TAG} Grant"})
    assert r.status_code == 201 and f"{TAG} Grant" in r.json()["document_types"]
    assert call(c, "post", "/doc/config/document-types", {"name": f"{TAG} grant"}).status_code == 409


def test_template_rules(c):
    t = c["tpl"]
    assert t["status"] == "active" and t["org_header"] is True
    assert [f["field_name"] for f in t["variable_fields"]] == ["resident_name", "program_start"]
    body = {"template_name": f"{TAG} X", "document_type": "MOU", "base_prompt": "x"}
    assert call(c, "post", "/doc/templates", body, who="staff").status_code == 403
    assert call(c, "post", "/doc/templates", {**body, "document_type": "Nope"}).status_code == 400
    x = call(c, "post", "/doc/templates", body).json()
    assert call(c, "put", f"/doc/templates/{x['id']}", {**body, "description": "edited"}).json()["description"] == "edited"
    arch = call(c, "post", f"/doc/templates/{x['id']}/archive").json()
    assert arch["status"] == "archived" and statuses(call(c, "get", f"/doc/templates/{x['id']}").json()) == ["active", "active", "archived"]
    assert call(c, "put", f"/doc/templates/{x['id']}", body).status_code == 400
    r = call(c, "post", "/doc/documents", {"template_id": x["id"], "title": f"{TAG} nope"}, who="staff")
    assert r.status_code == 400 and "Archived" in r.json()["detail"]


# ── AI generation → edit → review → finalize (PDF in object storage) ───────

def test_generation_workflow(c):
    assert call(c, "post", "/doc/documents", {"template_id": c["tpl"]["id"], "title": f"{TAG} Ref"},
                who="staff").status_code == 400  # required field missing
    r = call(c, "post", "/doc/documents", {"template_id": c["tpl"]["id"], "title": f"{TAG} Ref",
                                           "variable_values": {"resident_name": "Jordan Test"}}, who="staff")
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "draft" and len(d["ai_draft"]) > 50 and "Jordan" in d["ai_draft"]
    assert d["edited_content"] is None and d["pdf_url"] is None
    c["gen"] = d
    assert call(c, "put", f"/doc/documents/{d['id']}/content", {"edited_content": "x"}, who="staff").status_code == 403
    e = call(c, "put", f"/doc/documents/{d['id']}/content", {"edited_content": "## Reference\nJordan Test is great."})
    assert e.status_code == 200 and e.json()["edited_content"].startswith("## Reference")
    assert call(c, "post", f"/doc/documents/{d['id']}/review", who="staff").json()["status"] == "review"
    assert call(c, "post", f"/doc/documents/{d['id']}/finalize", who="staff").status_code == 403
    f = call(c, "post", f"/doc/documents/{d['id']}/finalize").json()
    assert f["status"] == "finalized" and f["final_content"] == "## Reference\nJordan Test is great."
    assert f["pdf_url"].endswith(".pdf") and f["finalized_by"]["email"] == "william@theexchangealliance.org"
    pdf = call(c, "get", f"/doc/documents/{d['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF" and pdf.headers["content-type"] == "application/pdf"
    stored = _db(lambda db: db.doc_documents.find_one({"id": d["id"]}))
    assert all(not isinstance(v, (bytes, bytearray)) for v in stored.values())
    assert call(c, "put", f"/doc/documents/{d['id']}/content", {"edited_content": "x"}).status_code == 400
    assert call(c, "post", f"/doc/documents/{d['id']}/finalize").status_code == 400
    assert statuses(call(c, "get", f"/doc/documents/{d['id']}").json()) == ["draft", "draft", "review", "finalized"]


def test_draft_cannot_be_assigned(c):
    did = f"{TAG}-draft"
    _db(lambda db: db.doc_documents.insert_one({"id": did, "title": f"{TAG} draft", "status": "draft", "history": []}))
    r = call(c, "post", "/doc/assignments", {"document_id": did, "recipient_type": "public",
                                             "recipient_name": "x", "recipient_email": "x@example.com"})
    assert r.status_code == 400 and "finalized" in r.json()["detail"]


# ── Public token: view → sign → signed PDF → single use ────────────────────

def test_public_signature_flow(c):
    doc = make_finalized(c, "Public MOU")
    assert call(c, "post", "/doc/assignments", {"document_id": doc["id"], "recipient_type": "public",
                                                "recipient_name": "x", "recipient_email": "x@example.com"},
                who="staff").status_code == 403
    assert call(c, "post", "/doc/assignments", {"document_id": doc["id"], "recipient_type": "public",
                                                "recipient_name": "x"}).status_code == 400
    a = assign(c, doc)
    tok = token_of(a)
    exp = datetime.fromisoformat(a["token_expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(hours=71, minutes=58) < exp <= timedelta(hours=72)
    assert a["status"] == "pending" and "/doc/sign?token=ds_" in a["link"]
    assert call(c, "get", f"/doc/documents/{doc['id']}").json()["status"] == "assigned"
    v = pub("get", f"/doc/public/{tok}").json()
    assert v["assignment"]["status"] == "viewed" and v["document"]["final_content"].startswith("## Terms")
    assert pub("get", f"/doc/public/{tok}").status_code == 200  # reusable until signed
    assert pub("get", f"/doc/public/{tok}/pdf").content[:4] == b"%PDF"
    assert pub("post", f"/doc/public/{tok}/acknowledge").status_code == 400
    assert pub("post", f"/doc/public/{tok}/sign", {"typed_name": "Pat Signer", "adopted": False}).status_code == 400
    assert pub("post", f"/doc/public/{tok}/sign", {"typed_name": " ", "adopted": True}).status_code == 400
    s = pub("post", f"/doc/public/{tok}/sign", {"typed_name": "  Pat   Signer ", "adopted": True})
    assert s.status_code == 200, s.text
    sig = s.json()
    assert sig["typed_name"] == "Pat Signer" and sig["adopted"] is True and sig["signature_font"] == "script"
    assert sig["ip_address"] and sig["user_agent"] and sig["pdf_signed_url"].endswith(".pdf")
    assert pub("get", f"/doc/public/{tok}").status_code == 410
    assert pub("post", f"/doc/public/{tok}/sign", {"typed_name": "Again", "adopted": True}).status_code == 410
    signed = call(c, "get", f"/doc/signatures/{sig['id']}/pdf").content
    original = call(c, "get", f"/doc/documents/{doc['id']}/pdf").content
    assert signed[:4] == b"%PDF" and signed.count(b"/Type /Page\n") + signed.count(b"/Type /Page ") > \
        original.count(b"/Type /Page\n") + original.count(b"/Type /Page ")
    aa = next(x for x in call(c, "get", f"/doc/assignments?document_id={doc['id']}").json()["assignments"])
    assert aa["status"] == "signed" and statuses(aa) == ["pending", "viewed", "signed"]
    d = call(c, "get", f"/doc/documents/{doc['id']}").json()
    assert d["status"] == "signed" and statuses(d)[-3:] == ["finalized", "assigned", "signed"]
    assert call(c, "post", f"/doc/assignments/{a['id']}/void", {"reason": "x"}).status_code == 400
    sigrec = _db(lambda db: db.doc_signatures.find_one({"id": sig["id"]}))
    assert sigrec["history"][0]["to_status"] == "adopted"
    assert all(not isinstance(v, (bytes, bytearray)) for v in sigrec.values())


# ── Expiry + refresh + void ────────────────────────────────────────────────

def test_token_expiry_and_refresh(c):
    doc = make_finalized(c, "Expiring")
    a = assign(c, doc)
    tok = token_of(a)
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    _db(lambda db: db.doc_assignments.update_one({"id": a["id"]}, {"$set": {"token_expires_at": past}}))
    r = pub("get", f"/doc/public/{tok}")
    assert r.status_code == 410 and "expired" in r.json()["detail"]
    row = next(x for x in call(c, "get", f"/doc/assignments?document_id={doc['id']}").json()["assignments"])
    assert row["status"] == "expired"
    assert call(c, "post", f"/doc/assignments/{a['id']}/refresh", who="staff").status_code == 403
    f = call(c, "post", f"/doc/assignments/{a['id']}/refresh").json()
    assert f["status"] == "pending" and token_of(f) != tok
    assert pub("get", f"/doc/public/{tok}").status_code == 404
    assert pub("get", f"/doc/public/{token_of(f)}").status_code == 200
    assert call(c, "post", f"/doc/assignments/{a['id']}/refresh").status_code == 400  # not expired anymore
    assert "token=" in call(c, "get", f"/doc/assignments/{a['id']}/link").json()["link"]
    assert call(c, "post", f"/doc/assignments/{a['id']}/void", {"reason": ""}).status_code == 400
    assert call(c, "post", f"/doc/assignments/{a['id']}/void", {"reason": "x"}, who="staff").status_code == 403
    v = call(c, "post", f"/doc/assignments/{a['id']}/void", {"reason": "Wrong recipient"}).json()
    assert v["status"] == "voided" and v["void_reason"] == "Wrong recipient"
    assert pub("get", f"/doc/public/{token_of(f)}").status_code == 404
    assert statuses(v) == ["pending", "expired", "pending", "viewed", "voided"]


# ── Staff My Documents, partner portal, resident portal ────────────────────

def test_staff_acknowledgment(c):
    doc = make_finalized(c, "Staff Policy")
    a = assign(c, doc, recipient_type="staff", recipient_id=c["staff_id"], assignment_type="acknowledgment_only")
    assert a["recipient_name"] == f"{TAG} staff"
    mine = call(c, "get", "/doc/my/assignments", who="staff").json()["assignments"]
    assert [x["id"] for x in mine] == [a["id"]] and "token" not in mine[0]
    assert call(c, "get", f"/doc/my/assignments/{a['id']}").status_code == 404  # SA is not the recipient
    assert call(c, "get", f"/doc/my/assignments/{a['id']}", who="staff").json()["assignment"]["status"] == "viewed"
    assert call(c, "post", f"/doc/my/assignments/{a['id']}/sign", {"typed_name": "x y", "adopted": True}, who="staff").status_code == 400
    ack = call(c, "post", f"/doc/my/assignments/{a['id']}/acknowledge", who="staff").json()
    assert ack["status"] == "acknowledged"
    assert call(c, "post", f"/doc/my/assignments/{a['id']}/acknowledge", who="staff").status_code == 400


def test_partner_portal_signature(c):
    p = call(c, "post", "/par/partners", {"first_name": "Doc", "last_name": f"{TAG} Partner", "type": "volunteer_mentor",
                                         "email": f"{TAG}_par@example.com"}).json()
    inv = call(c, "post", f"/par/partners/{p['id']}/invite").json()
    ptok = requests.post(f"{API}/par/auth/set-password", json={"token": parse_qs(urlparse(inv["invite_url"]).query)["token"][0],
                                                                 "password": PW}, timeout=30).json()["token"]
    ph = {"Authorization": f"Bearer {ptok}"}
    doc = make_finalized(c, "Partner MOU")
    a = assign(c, doc, recipient_type="partner", recipient_id=p["id"], recipient_email=None)
    assert a["recipient_email"] == f"{TAG}_par@example.com"
    rows = call(c, "get", "/doc/portal/partner/assignments", who=ph).json()["assignments"]
    assert [x["id"] for x in rows] == [a["id"]]
    assert call(c, "get", "/doc/portal/partner/assignments", who="staff").status_code == 401
    assert call(c, "get", f"/doc/portal/partner/assignments/{a['id']}/pdf", who=ph).content[:4] == b"%PDF"
    s = call(c, "post", f"/doc/portal/partner/assignments/{a['id']}/sign", {"typed_name": "Doc Partner", "adopted": True}, who=ph)
    assert s.status_code == 200 and s.json()["recipient_type"] == "partner"
    assert call(c, "get", f"/doc/portal/partner/assignments/{a['id']}/pdf", who=ph).content[:4] == b"%PDF"


def test_resident_portal_for_record(c):
    rid = call(c, "post", "/re/residents", {"first_name": TAG, "last_name": "Resident"}).json()["id"]
    rtok = call(c, "post", f"/re/residents/{rid}/portal-token").json()["token"]
    doc = make_finalized(c, "Resident Agreement")
    a = assign(c, doc, recipient_type="resident", recipient_id=rid, recipient_email=None, assignment_type="for_record")
    rows = pub("get", f"/doc/portal/resident/assignments?token={rtok}").json()["assignments"]
    assert [x["id"] for x in rows] == [a["id"]]
    assert pub("get", f"/doc/portal/resident/assignments?token=bad").status_code == 401
    assert pub("post", f"/doc/portal/resident/assignments/{a['id']}/acknowledge?token={rtok}").json()["status"] == "acknowledged"


# ── Vault, stats, document void ────────────────────────────────────────────

def test_vault_stats_and_void(c):
    sd = make_finalized(c, "Vault Signed")
    pub("post", f"/doc/public/{token_of(assign(c, sd))}/sign", {"typed_name": "Vault Signer", "adopted": True})
    rows = call(c, "get", f"/doc/vault?q={TAG}").json()["rows"]
    assert any(r["signature_id"] and r["has_signed_pdf"] for r in rows)
    signed = next(r for r in rows if r["signature_id"])
    dl = call(c, "get", f"/doc/vault/download?document_id={signed['document_id']}&signature_id={signed['signature_id']}")
    assert dl.status_code == 200 and dl.content[:4] == b"%PDF"
    assert all(r["recipient_type"] == "partner" for r in call(c, "get", f"/doc/vault?q={TAG}&recipient_type=partner").json()["rows"])
    assert all(r["document_status"] == "signed" for r in call(c, "get", f"/doc/vault?q={TAG}&status=signed").json()["rows"])
    assert call(c, "get", f"/doc/vault?q={TAG}&date_to=2000-01-01").json()["rows"] == []
    st = call(c, "get", "/doc/stats").json()
    assert set(st) == {"active_templates", "open_drafts", "pending_assignments", "pending_signatures"} and st["active_templates"] >= 1
    m = requests.get(f"{API}/nex-os/capability-metrics", timeout=30).json()["metrics"]
    assert "ACTIVE TEMPLATES" in m["cap_doc_01"]["metric"]
    doc = make_finalized(c, "To Void")
    a = assign(c, doc)
    assert call(c, "post", f"/doc/documents/{doc['id']}/void", {"reason": "x"}, who="staff").status_code == 403
    assert call(c, "post", f"/doc/documents/{doc['id']}/void", {"reason": ""}).status_code == 400
    v = call(c, "post", f"/doc/documents/{doc['id']}/void", {"reason": "Superseded"}).json()
    assert v["status"] == "voided" and v["void_reason"] == "Superseded"
    assert pub("get", f"/doc/public/{token_of(a)}").status_code == 404
    aa = call(c, "get", f"/doc/assignments?document_id={doc['id']}").json()["assignments"][0]
    assert aa["status"] == "voided"
    assert call(c, "post", f"/doc/documents/{doc['id']}/void", {"reason": "again"}).status_code == 400


# ── Round 2: signed-copy email, 24h reminders cron, starter templates, PMC leads ──

def _wait_for(fn, tries=20):
    import time
    for _ in range(tries):
        v = fn()
        if v:
            return v
        time.sleep(0.5)
    return None


def test_signed_copy_email_recorded(c):
    doc = make_finalized(c, "Signed Copy")
    a = assign(c, doc)
    pub("post", f"/doc/public/{token_of(a)}/sign", {"typed_name": "Copy Signer", "adopted": True})
    rec = _wait_for(lambda: (_db(lambda db: db.doc_assignments.find_one({"id": a["id"]})) or {}).get("signed_copy_email_status"))
    assert rec in ("sent", "failed")


def test_reminder_cron(c):
    url = f"{API}/cron/doc-reminders"
    assert requests.post(url, json={}, timeout=30).status_code == 401
    assert requests.post(url, json={}, headers={"Authorization": "Bearer nope"}, timeout=30).status_code == 401
    doc = make_finalized(c, "Reminder")
    due, later = assign(c, doc), assign(c, doc)
    soon = (datetime.now(timezone.utc) + timedelta(hours=10)).isoformat()
    _db(lambda db: db.doc_assignments.update_one({"id": due["id"]}, {"$set": {"token_expires_at": soon}}))
    hdr = {"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}", "X-Webhook-Id": f"{TAG}-run1"}
    r = requests.post(url, json={"event": "schedule.triggered", "run_id": f"{TAG}-run1", "data": None}, headers=hdr, timeout=30)
    assert r.status_code == 202 and r.json()["accepted"] is True
    got = _wait_for(lambda: _db(lambda db: db.doc_assignments.find_one({"id": due["id"]}))["reminder_sent_at"])
    assert got
    assert _db(lambda db: db.doc_assignments.find_one({"id": later["id"]}))["reminder_sent_at"] is None
    assert requests.post(url, json={}, headers=hdr, timeout=30).json().get("duplicate") is True
    hdr2 = {**hdr, "X-Webhook-Id": f"{TAG}-run2"}
    requests.post(url, json={}, headers=hdr2, timeout=30)
    import time
    time.sleep(1.5)
    notes = [h["note"] for h in _db(lambda db: db.doc_assignments.find_one({"id": due["id"]}))["history"]]
    assert sum("reminder" in n for n in notes) == 1  # sent only once
    _db(lambda db: db.doc_config.delete_many({"key": {"$regex": f"^cron_run:{TAG}"}}))


def test_starter_templates_seeded(c):
    names = {t["template_name"]: t for t in call(c, "get", "/doc/templates").json()["templates"]}
    for n in ("Resident Program Agreement", "Partner Memorandum of Understanding", "Resident Reference Letter"):
        assert n in names and "$300" in names[n]["base_prompt"] and names[n]["seed_key"].startswith("starter_")


def test_pmc_leads_have_pmc_flag(c):
    users = _db(lambda db: db.users.find({"email": {"$in": ["heather@theexchangealliance.org", "andrew@theexchangealliance.org"]}},
                                         {"_id": 0, "staff_permissions": 1, "role": 1}).to_list(5))
    assert len(users) == 2 and all("pmc" in u["staff_permissions"] and u["role"] == "staff" for u in users)
    me = requests.get(f"{API}/auth/me", headers=c["sa"], timeout=30).json()
    assert "staff_permissions" in me
