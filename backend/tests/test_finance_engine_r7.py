"""Finance Engine Round 7 — clearinghouse + agency distributions. Self-cleaning."""
import asyncio
import os
import uuid

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"TEST_FIN_R7_{uuid.uuid4().hex[:6]}"
STAFF_EMAIL = f"test_fin_r7_{uuid.uuid4().hex[:6]}@example.com"
COLLS = ("fin_clearinghouse", "fin_agency_distributions")
P0, P1 = "2026-10-01", "2026-10-07"


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def c():
    sa = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    requests.post(f"{API}/admin/users", headers=sa, timeout=30,
                  json={"email": STAFF_EMAIL, "password": "TestFin#2026", "name": "TEST_FIN Staff"})
    res = requests.get(f"{API}/fin/residents", headers=sa, timeout=30).json()["residents"][0]["id"]
    yield {"sa": sa, "staff": _login(STAFF_EMAIL, "TestFin#2026"), "rid": res}

    async def cleanup(db):
        ids = []
        for coll in COLLS:
            q = {"$or": [{"purpose": {"$regex": TAG}}, {"label": {"$regex": TAG}}, {"notes": {"$regex": TAG}}]}
            ids += [d["id"] async for d in db[coll].find(q, {"id": 1})]
            await db[coll].delete_many(q)
        await db.fin_transactions.delete_many({"reference_id": {"$in": ids}})
        await db.users.delete_many({"email": STAFF_EMAIL})
    _db(cleanup)


def call(c, who, method, path, body=None):
    return getattr(requests, method)(f"{API}{path}", headers=c[who], json=body, timeout=60)


def ledger(c, rid):
    return call(c, "sa", "get", f"/fin/transactions?reference_type=agency_distribution&reference_id={rid}").json()["items"]


def bal(c):
    return call(c, "sa", "get", f"/fin/residents/{c['rid']}/balances").json()["balances"]


def hist(rec):
    return [(h["from_status"], h["to_status"]) for h in rec["history"]]


def dist(c, direction="inbound", amount=500.0, **kw):
    body = {"agency_name": "County HHS", "agency_type": "government", "direction": direction,
            "distribution_date": "2026-10-03", "amount": amount, "purpose": f"{TAG} housing grant",
            "ref_number": "CHK-1001", **kw}
    r = call(c, "sa", "post", "/fin/agency-distributions", body)
    assert r.status_code == 201, r.text
    return r.json()


def period(c, lines=None):
    r = call(c, "sa", "post", "/fin/clearinghouse", {"period_start": P0, "period_end": P1, "label": f"{TAG} Oct W1",
                                                      "line_items": lines or []})
    assert r.status_code == 201, r.text
    return r.json()


# ── Agency distributions ────────────────────────────────────────────────────

def test_agency_super_admin_only(c):
    body = {"agency_name": "X", "agency_type": "grant", "direction": "inbound", "distribution_date": P0,
            "amount": 5, "purpose": f"{TAG} x"}
    assert call(c, "staff", "post", "/fin/agency-distributions", body).status_code == 403
    assert call(c, "staff", "get", "/fin/agency-distributions").status_code == 403
    assert call(c, "staff", "get", "/fin/agency-distributions/summary").status_code == 403


def test_agency_validation(c):
    base = {"agency_name": "X", "agency_type": "grant", "direction": "inbound", "distribution_date": P0,
            "amount": 5, "purpose": f"{TAG} x"}
    assert call(c, "sa", "post", "/fin/agency-distributions", {**base, "agency_type": "bank"}).status_code == 422
    assert call(c, "sa", "post", "/fin/agency-distributions", {**base, "direction": "sideways"}).status_code == 422
    assert call(c, "sa", "post", "/fin/agency-distributions", {**base, "amount": 0}).status_code == 422
    assert call(c, "sa", "post", "/fin/agency-distributions", {**base, "resident_id": "nope"}).status_code == 404


def test_agency_inbound_process_posts_org_credit(c):
    before = bal(c)
    d = dist(c, resident_id=c["rid"])
    assert d["status"] == "pending" and d["document_url"] is None and hist(d) == [(None, "pending")]
    assert ledger(c, d["id"]) == []
    p = call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/process").json()
    assert p["status"] == "processed" and p["processed_by"] and p["processed_at"]
    assert hist(p) == [(None, "pending"), ("pending", "processed")]
    [row] = ledger(c, d["id"])
    assert (row["type"], row["direction"], row["bucket"], row["amount"]) == ("deposit", "credit", "overhead", 500.0)
    assert row["resident_id"] is None and row["resident_ref"] == c["rid"] and row["flow"] == "inbound"
    assert row["effective_date"] == "2026-10-03"
    assert bal(c) == before
    assert call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/process").status_code == 409


def test_agency_outbound_process_posts_org_debit(c):
    d = dist(c, direction="outbound", amount=120.5)
    call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/process")
    [row] = ledger(c, d["id"])
    assert (row["type"], row["direction"], row["amount"], row["flow"]) == ("disbursement", "debit", 120.5, "outbound")
    assert row.get("resident_ref") is None


def test_agency_void_processed_reverses(c):
    d = dist(c, amount=75)
    call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/process")
    assert call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/void", {"note": " "}).status_code == 422
    assert call(c, "staff", "patch", f"/fin/agency-distributions/{d['id']}/void", {"note": "x"}).status_code == 403
    v = call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/void", {"note": f"{TAG} dup"}).json()
    assert v["status"] == "voided" and v["void_reason"] == f"{TAG} dup"
    assert hist(v)[-1] == ("processed", "voided") and v["history"][-1]["note"] == f"{TAG} dup"
    rows = ledger(c, d["id"])
    orig = [x for x in rows if x["type"] != "correction"]
    corr = [x for x in rows if x["type"] == "correction"]
    assert len(orig) == len(corr) == 1 and orig[0]["voided"] and corr[0]["void_of"] == orig[0]["id"]
    assert corr[0]["direction"] == "debit" and corr[0]["amount"] == 75 and corr[0]["reason"] == f"{TAG} dup"
    assert call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/void", {"note": "again"}).status_code == 409
    assert call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/process").status_code == 409


def test_agency_void_pending_no_ledger(c):
    d = dist(c, amount=10)
    v = call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/void", {"note": f"{TAG} typo"}).json()
    assert v["status"] == "voided" and ledger(c, d["id"]) == []


def test_agency_summary_and_filter(c):
    s0 = call(c, "sa", "get", "/fin/agency-distributions/summary").json()
    dist(c, amount=33.25)
    s1 = call(c, "sa", "get", "/fin/agency-distributions/summary").json()
    assert s1["count"] == s0["count"] + 1 and round(s1["amount"] - s0["amount"], 2) == 33.25
    recs = call(c, "sa", "get", "/fin/agency-distributions?status=pending").json()["records"]
    assert recs and all(x["status"] == "pending" for x in recs)
    assert call(c, "sa", "get", "/fin/agency-distributions?status=bogus").status_code == 422


# ── Clearinghouse ──────────────────────────────────────────────────────────

def test_clearinghouse_super_admin_only(c):
    assert call(c, "staff", "get", "/fin/clearinghouse").status_code == 403
    assert call(c, "staff", "post", "/fin/clearinghouse", {"period_start": P0, "period_end": P1,
                                                           "label": f"{TAG} x"}).status_code == 403


def test_clearinghouse_validation(c):
    base = {"period_start": P0, "period_end": P1, "label": f"{TAG} v"}
    assert call(c, "sa", "post", "/fin/clearinghouse", {**base, "period_start": "2026-11-01"}).status_code == 422
    assert call(c, "sa", "post", "/fin/clearinghouse", {**base, "label": " "}).status_code == 422
    bad = [{"source": "x", "expected_amount": 1, "ref_type": "agency_distribution"}]
    assert call(c, "sa", "post", "/fin/clearinghouse", {**base, "line_items": bad}).status_code == 422
    bad = [{"source": "x", "expected_amount": 1, "ref_type": "agency_distribution", "ref_id": "missing"}]
    assert call(c, "sa", "post", "/fin/clearinghouse", {**base, "line_items": bad}).status_code == 422


def test_clearinghouse_variance_manual_lines(c):
    p = period(c, [{"source": "Donation", "expected_amount": 100, "received_amount": 90},
                   {"source": "Rent", "expected_amount": 50, "received_amount": 50}])
    assert p["status"] == "open" and hist(p) == [(None, "open")]
    assert (p["total_expected"], p["total_received"], p["total_variance"]) == (150, 140, -10)
    assert all(not li["derived"] for li in p["line_items"])


def test_clearinghouse_derived_line_and_void_netting(c):
    d = dist(c, amount=400)
    call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/process")
    p = period(c)
    cands = call(c, "sa", "get", f"/fin/clearinghouse/{p['id']}/candidates").json()["candidates"]
    assert d["id"] in [x["id"] for x in cands]
    line = {"source": "County HHS", "expected_amount": 400, "received_amount": 999,
            "ref_type": "agency_distribution", "ref_id": d["id"]}
    e = call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}", {"line_items": [line]}).json()
    assert e["line_items"][0]["derived"] and e["line_items"][0]["received_amount"] == 400
    assert (e["total_expected"], e["total_received"], e["total_variance"]) == (400, 400, 0)
    assert hist(e)[-1] == ("open", "open")
    cands = call(c, "sa", "get", f"/fin/clearinghouse/{p['id']}/candidates").json()["candidates"]
    assert d["id"] not in [x["id"] for x in cands]
    call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/void", {"note": f"{TAG} bounced"})
    g = call(c, "sa", "get", f"/fin/clearinghouse/{p['id']}").json()
    assert (g["total_received"], g["total_variance"]) == (0, -400)


def test_clearinghouse_out_of_period_ref_not_counted(c):
    d = dist(c, amount=60, distribution_date="2026-09-15")
    call(c, "sa", "patch", f"/fin/agency-distributions/{d['id']}/process")
    p = period(c, [{"source": "Sept", "expected_amount": 60, "ref_type": "agency_distribution", "ref_id": d["id"]}])
    assert p["total_received"] == 0 and p["total_variance"] == -60


def test_clearinghouse_flag_edit_reconcile_flow(c):
    p = period(c, [{"source": "Donation", "expected_amount": 100, "received_amount": 80}])
    assert call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/reconcile").status_code == 409
    assert call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/flag", {"note": ""}).status_code == 422
    f = call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/flag", {"note": f"{TAG} short $20"}).json()
    assert f["status"] == "flagged" and f["flag_reason"] == f"{TAG} short $20"
    assert call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/flag", {"note": "x"}).status_code == 409
    e = call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}",
             {"line_items": [{"source": "Donation", "expected_amount": 100, "received_amount": 100}],
              "notes": f"{TAG} late check found"})
    assert e.status_code == 200 and e.json()["total_variance"] == 0 and e.json()["status"] == "flagged"
    r = call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/reconcile").json()
    assert r["status"] == "reconciled" and r["reconciled_by"] and r["reconciled_at"]
    assert hist(r) == [(None, "open"), ("open", "flagged"), ("flagged", "flagged"), ("flagged", "reconciled")]
    for path, body in ((f"/fin/clearinghouse/{p['id']}", {"notes": "x"}), (f"/fin/clearinghouse/{p['id']}/flag", {"note": "x"}),
                       (f"/fin/clearinghouse/{p['id']}/void", {"note": "x"}), (f"/fin/clearinghouse/{p['id']}/reconcile", None)):
        assert call(c, "sa", "patch", path, body).status_code == 409


def test_clearinghouse_reconcile_needs_lines(c):
    p = period(c)
    assert call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/reconcile").status_code == 422


def test_clearinghouse_void_requires_reason_and_freezes(c):
    p = period(c, [{"source": "x", "expected_amount": 5, "received_amount": 5}])
    assert call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/void", {"note": ""}).status_code == 422
    v = call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/void", {"note": f"{TAG} duplicate"}).json()
    assert v["status"] == "voided" and v["void_reason"] == f"{TAG} duplicate"
    assert call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}", {"label": "x"}).status_code == 409
    assert call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/reconcile").status_code == 409


def test_clearinghouse_summary(c):
    s0 = call(c, "sa", "get", "/fin/clearinghouse/summary").json()
    p = period(c)
    call(c, "sa", "patch", f"/fin/clearinghouse/{p['id']}/flag", {"note": f"{TAG} f"})
    s1 = call(c, "sa", "get", "/fin/clearinghouse/summary").json()
    assert s1["flagged"] == s0["flagged"] + 1 and s1["open"] == s0["open"]


def test_capabilities_registered(c):
    caps = call(c, "sa", "get", "/nex-os/capability-metrics").json()["metrics"]
    assert "FLAGGED" in caps["cap_fin_13"]["metric"] and "PENDING" in caps["cap_fin_14"]["metric"]
