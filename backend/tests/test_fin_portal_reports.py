# Employer invoice report check (Landlord Portal Full Ledger PDF) — /api/fin/portal-reports
# Real report (id in /tmp/rid) is read-only here; mutating actions run on a fixture copy and every app change is reverted.
import copy
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE = "http://localhost:8001/api"
PDF = "/tmp/ll.pdf"
RID = open("/tmp/rid").read().strip()


def _env(k):
    for ln in open("/app/backend/.env"):
        if ln.startswith(k + "="):
            return ln.split("=", 1)[1].strip().strip('"')


db = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    ses = requests.Session()
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        ses.headers["Authorization"] = f"Bearer {tok}"
    ses.cookies.update(r.cookies)
    return ses


# --- Read / upload ---
def test_auth_required():
    assert requests.get(f"{BASE}/fin/portal-reports").status_code in (401, 403)


def test_upload_parses_and_delete(s):
    with open(PDF, "rb") as f:
        r = s.post(f"{BASE}/fin/portal-reports", files={"file": ("ll.pdf", f, "application/pdf")})
    assert r.status_code == 200, r.text
    d = r.json()
    h = d["header"]
    assert h["range_start"] == "2026-05-01" and h["range_end"] == "2026-10-23"
    assert h["invoices"]["total"] == 132 and h["invoices"]["paid"] == 96 and h["invoices"]["pending"] == 31 and h["invoices"]["void"] == 5
    assert h["billed"] == 118661.86 and h["received"] == 91177.71
    rv = s.get(f"{BASE}/fin/portal-reports/{d['id']}").json()
    assert rv["read"]["invoices"] == 132 and rv["warnings"] == [] and rv["unread"] == []
    assert s.delete(f"{BASE}/fin/portal-reports/{d['id']}").json()["ok"] is True
    assert s.get(f"{BASE}/fin/portal-reports/{d['id']}").status_code == 404


def test_upload_non_pdf_422(s):
    r = s.post(f"{BASE}/fin/portal-reports", files={"file": ("a.txt", b"hello", "text/plain")})
    assert r.status_code == 422 and "PDF" in r.json()["detail"]


def test_upload_non_portal_pdf_422(s):
    from pypdf import PdfWriter
    import io
    w = PdfWriter()
    w.add_blank_page(200, 200)
    b = io.BytesIO()
    w.write(b)
    r = s.post(f"{BASE}/fin/portal-reports", files={"file": ("x.pdf", b.getvalue(), "application/pdf")})
    assert r.status_code == 422, r.text


def test_list(s):
    items = s.get(f"{BASE}/fin/portal-reports").json()["items"]
    assert any(i["id"] == RID for i in items)


def test_review_real(s):
    d = s.get(f"{BASE}/fin/portal-reports/{RID}").json()
    c = d["counts"]
    assert (c["diff"], c["report_only"], c["app_only"], c["lines"], c["match"]) == (3, 1, 1, 0, 128), c
    assert d["read"] == {"invoices": 132, "billed": 118661.86, "received": 91177.71}
    assert d["warnings"] == []
    diffs = [i for i in d["items"] if i["state"] == "diff"]
    assert sorted(i["invoice_number"] for i in diffs) == ["4A9CDD75", "68C62473", "B424DD66"]
    for i in diffs:
        assert [x["field"] for x in i["diffs"]] == ["status"]
        assert i["diffs"][0]["report"] == "voided" and i["diffs"][0]["app"] == "paid"


def test_keep_reopen_real(s):
    d = s.get(f"{BASE}/fin/portal-reports/{RID}").json()
    k = next(i["key"] for i in d["items"] if i["state"] == "diff")
    assert s.post(f"{BASE}/fin/portal-reports/{RID}/act", json={"key": k, "action": "keep", "note": "TEST"}).status_code == 200
    d2 = s.get(f"{BASE}/fin/portal-reports/{RID}").json()
    assert d2["counts"]["diff"] == 2 and d2["counts"]["resolved"] == 1
    assert next(i for i in d2["items"] if i["key"] == k)["resolved"]["note"] == "TEST"
    assert s.post(f"{BASE}/fin/portal-reports/{RID}/act", json={"key": k, "action": "reopen"}).status_code == 200
    d3 = s.get(f"{BASE}/fin/portal-reports/{RID}").json()
    assert d3["counts"]["diff"] == 3 and d3["counts"]["resolved"] == 0


def test_invalid_actions_real(s):
    d = s.get(f"{BASE}/fin/portal-reports/{RID}").json()
    diff = next(i["key"] for i in d["items"] if i["state"] == "diff")
    match = next(i["key"] for i in d["items"] if i["state"] == "match")
    r = s.post(f"{BASE}/fin/portal-reports/{RID}/act", json={"key": diff, "action": "add"})
    assert r.status_code == 422
    assert s.post(f"{BASE}/fin/portal-reports/{RID}/act", json={"key": "inv:NOPE", "action": "keep"}).status_code == 404
    r = s.post(f"{BASE}/fin/portal-reports/{RID}/bulk", json={"keys": [diff, match], "action": "void"}).json()
    assert r["ok"] == 0 and len(r["failed"]) == 2
    assert s.get(f"{BASE}/fin/portal-reports/nope").status_code == 404


# --- Mutating actions on a fixture copy ---
@pytest.fixture(scope="module")
def fx(s):
    rp = db.fin_portal_reports.find_one({"id": RID}, {"_id": 0})
    d = s.get(f"{BASE}/fin/portal-reports/{RID}").json()
    matches = [i for i in d["items"] if i["state"] == "match" and i["report"]["status"] == "paid"]
    ren, tw = matches[0], matches[1]
    f = copy.deepcopy(rp)
    f["id"] = "TEST_" + str(uuid.uuid4())
    f["resolutions"], f["log"] = {}, []
    for x in f["invoices"]:
        if x["invoice_number"] == ren["invoice_number"]:
            x["invoice_number"] = "ZZ000001"
            x["vendor"] = "TEST_Vendor ZZ"
        if x["invoice_number"] == tw["invoice_number"]:
            x["total"] = round(x["total"] + 1.0, 2)
    db.fin_portal_reports.insert_one(dict(f))
    snaps = {i["app"]["id"]: db.fin_invoices.find_one({"id": i["app"]["id"]}) for i in (ren, tw)}
    yield {"id": f["id"], "ren": ren, "tw": tw}
    # Revert everything
    for iid, doc in snaps.items():
        db.fin_invoices.replace_one({"id": iid}, doc)
    new = db.fin_invoices.find_one({"invoice_number": "ZZ000001"})
    if new:
        db.fin_invoice_lines.delete_many({"invoice_id": new["id"]})
        db.fin_invoices.delete_many({"invoice_number": "ZZ000001"})
    db.fin_vendors.delete_many({"name": "TEST_Vendor ZZ"})
    db.fin_portal_reports.delete_one({"id": f["id"]})


def test_fixture_counts(s, fx):
    d = s.get(f"{BASE}/fin/portal-reports/{fx['id']}").json()
    c = d["counts"]
    assert c["diff"] == 4 and c["report_only"] == 2 and c["app_only"] == 2, c
    tw = next(i for i in d["items"] if i["invoice_number"] == fx["tw"]["invoice_number"])
    assert tw["state"] == "diff" and [x["field"] for x in tw["diffs"]] == ["total"]


def test_use_report(s, fx):
    k = f"inv:{fx['tw']['invoice_number']}"
    before = db.fin_invoices.find_one({"id": fx["tw"]["app"]["id"]}, {"_id": 0})
    r = s.post(f"{BASE}/fin/portal-reports/{fx['id']}/act", json={"key": k, "action": "use_report"})
    assert r.status_code == 200, r.text
    after = db.fin_invoices.find_one({"id": fx["tw"]["app"]["id"]}, {"_id": 0})
    assert round(after["total_amount"], 2) == round(fx["tw"]["report"]["total"] + 1.0, 2)
    assert after["status"] == "paid"
    assert len(after.get("history") or []) == len(before.get("history") or []) + 1
    assert after["history"][-1]["via"] == "employer_invoice_report"
    assert after["history"][-1]["before"]["total_amount"] == before["total_amount"]
    d = s.get(f"{BASE}/fin/portal-reports/{fx['id']}").json()
    assert next(i for i in d["items"] if i["key"] == k)["state"] == "match"


def test_add_report_only(s, fx):
    r = s.post(f"{BASE}/fin/portal-reports/{fx['id']}/bulk", json={"keys": ["inv:ZZ000001"], "action": "add", "note": "TEST"}).json()
    assert r["ok"] == 1 and r["failed"] == []
    inv = db.fin_invoices.find_one({"invoice_number": "ZZ000001"}, {"_id": 0})
    assert inv["flow"] == "receivable" and inv["kind"] == "resident_labor" and inv["source"] == "employer_invoice_report"
    assert inv["status"] == "paid" and round(inv["total_amount"], 2) == fx["ren"]["report"]["total"]
    v = db.fin_vendors.find_one({"id": inv["vendor_id"]})
    assert v["name"] == "TEST_Vendor ZZ"
    nlines = db.fin_invoice_lines.count_documents({"invoice_id": inv["id"]})
    assert nlines == len(fx["ren"]["lines"])
    d = s.get(f"{BASE}/fin/portal-reports/{fx['id']}").json()
    it = next(i for i in d["items"] if i["key"] == "inv:ZZ000001")
    assert it["state"] in ("match", "lines"), it


def test_void_then_archive_app_only(s, fx):
    iid = fx["ren"]["app"]["id"]
    snap = db.fin_invoices.find_one({"id": iid})
    k = f"app:{iid}"
    r = s.post(f"{BASE}/fin/portal-reports/{fx['id']}/act", json={"key": k, "action": "void", "note": "TEST void"})
    assert r.status_code == 200, r.text
    a = db.fin_invoices.find_one({"id": iid})
    assert a["status"] == "voided" and a["voided"] is True and a["void_reason"] == "TEST void"
    db.fin_invoices.replace_one({"id": iid}, snap)
    r = s.post(f"{BASE}/fin/portal-reports/{fx['id']}/act", json={"key": k, "action": "archive"})
    assert r.status_code == 200, r.text
    a = db.fin_invoices.find_one({"id": iid})
    assert a["archived"] is True and a["archive_reason"] == "Not in the employer invoice report"
    db.fin_invoices.replace_one({"id": iid}, snap)
