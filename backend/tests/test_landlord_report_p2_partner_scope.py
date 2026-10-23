# Iteration 194: Landlord report part 2 (payments/credits, dues math), per-line fix (fixture), partner desk metrics + record-id scoping
import copy
import os
import sys
import uuid

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = open("/tmp/rid").read().strip()
PARTNER_ID = "327abddd-b35e-4ee8-b520-c01962ff7bc4"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def _sign(identifier, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return {"Authorization": f"Bearer {d.get('access_token') or d.get('token')}"}


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def par():
    return _sign("qa.partner@theexchangealliance.org", "123456")


# ---------- Parser ----------
def test_parser_landlord_and_reimb():
    from pypdf import PdfReader
    from finance_engine.portal_read import parse
    g = parse([p.extract_text() or "" for p in PdfReader("/tmp/ll.pdf").pages])
    lp, rb = g["landlord_payments"], g["reimbursables"]
    assert len(lp) == 13 and round(sum(x["amount"] for x in lp), 2) == 24471.06 == g["header"]["landlord_paid"]
    ap = [x for x in rb if x["status"] == "applied"]
    assert len(ap) == 7 and round(sum(x["amount"] for x in ap), 2) == 1497.0 == g["header"]["reimb_applied"]


# ---------- Report review landlord panel ----------
def test_review_landlord(sa):
    r = requests.get(f"{BASE}/fin/portal-reports/{RID}", headers=sa, timeout=60)
    assert r.status_code == 200
    ll = r.json()["landlord"]
    assert len(ll["payments"]) == 13 and all("in_app" in p for p in ll["payments"])
    assert len(ll["reimbursables"]) == 7 and isinstance(ll["app_only"], list)
    assert ll["totals"]["paid"] == 24471.06 and ll["totals"]["credits"] == 1497.0 and "app_checks" in ll["totals"]
    assert not db.fin_portal_reports.find_one({"id": RID})["resolutions"]


def test_backfill_from_pdf(sa):
    src = db.fin_portal_reports.find_one({"id": RID}, {"_id": 0})
    fid = "TEST_" + str(uuid.uuid4())
    doc = {k: v for k, v in src.items() if k not in ("landlord_payments", "reimbursables")} | {"id": fid, "created_at": "2000-01-01T00:00:00+00:00",
                                                                                               "header": {**src["header"], "range_end": "2000-01-01"}}
    db.fin_portal_reports.insert_one(doc)
    try:
        r = requests.get(f"{BASE}/fin/portal-reports/{fid}", headers=sa, timeout=90)
        assert r.status_code == 200, r.text
        assert r.json()["landlord"]["totals"]["paid"] == 24471.06
        got = db.fin_portal_reports.find_one({"id": fid})
        assert len(got["landlord_payments"]) == 13 and len(got["reimbursables"]) == 7
    finally:
        db.fin_portal_reports.delete_one({"id": fid})


# ---------- Dues ----------
def test_dues_oct(sa):
    td = requests.get(f"{BASE}/fin/flow/dues?month=2026-10", headers=sa, timeout=60).json()["to_date"]
    assert td["report"] == {"id": RID, "range_end": "2026-10-23"}
    assert td["landlord_paid"] == 24471.06 and td["deducted"] == 1497.0
    assert abs(td["owed_to_landlord"] - round(td["rent_collected"] - td["landlord_paid"] - td["deducted"], 2)) < 0.01
    lc = td["landlord_checks"]
    rep = [c for c in lc if c.get("from_report")]
    assert len(rep) == 20 and all(c["deduction"] for c in rep if c["id"].startswith("rb:"))
    assert all(c["date"] > "2026-10-23" for c in lc if not c.get("from_report"))


def test_dues_may(sa):
    td = requests.get(f"{BASE}/fin/flow/dues?month=2026-05", headers=sa, timeout=60).json()["to_date"]
    print(td.get("owed_to_landlord"), td.get("rent_collected"), td.get("landlord_paid"), td.get("deducted"))
    assert td["owed_to_landlord"] == 0.0


# ---------- fix_line with fixture ----------
def test_fix_line_three_cases(sa):
    src = db.fin_portal_reports.find_one({"id": RID}, {"_id": 0})
    # pick a matched report invoice whose app invoice has >= 2 lines
    target = None
    for x in src["invoices"]:
        a = db.fin_invoices.find_one({"invoice_number": x["invoice_number"], "flow": "receivable", "archived": {"$ne": True}}, {"_id": 0})
        if a and len(x["lines"]) >= 2 and db.fin_invoice_lines.count_documents({"invoice_id": a["id"]}) == len(x["lines"]):
            target = (x, a)
            break
    assert target, "no suitable invoice"
    x, a = target
    inv_bak = db.fin_invoices.find_one({"id": a["id"]})
    lines_bak = list(db.fin_invoice_lines.find({"invoice_id": a["id"]}))
    fid = "TEST_" + str(uuid.uuid4())
    fx = copy.deepcopy(src) | {"id": fid, "created_at": "2000-01-01T00:00:00+00:00", "resolutions": {}, "log": []}
    fx["header"] = {**fx["header"], "range_end": "2000-01-01"}  # never chosen as the dues report
    fi = next(v for v in fx["invoices"] if v["invoice_number"] == x["invoice_number"])
    removed = fi["lines"].pop()  # -> app-only line
    fi["lines"][0]["billed"] = round(fi["lines"][0]["billed"] + 11.11, 2)  # -> changed line
    fi["lines"][0]["hours"] = round(fi["lines"][0]["hours"] + 1, 2)
    fi["lines"].append({**fi["lines"][0], "resident": "TEST_Fake Resident", "billed": 42.0, "hours": 3.0})  # -> report-only line
    db.fin_portal_reports.insert_one(fx)
    key = f"inv:{x['invoice_number']}"
    del_log_before = db.sys_deletion_log.count_documents({})

    def item():
        its = requests.get(f"{BASE}/fin/portal-reports/{fid}", headers=sa, timeout=60).json()["items"]
        return next(i for i in its if i["key"] == key)

    def act(line):
        return requests.post(f"{BASE}/fin/portal-reports/{fid}/act", headers=sa, json={"key": key, "action": "fix_line", "line": line}, timeout=60)

    try:
        it = item()
        ld = it["line_diffs"]
        assert it["state"] == "lines" and len(ld) == 3, ld
        assert act(None).status_code == 422 and act(99).status_code == 422 and act(-1).status_code == 422
        # case 1: changed line
        n = next(i for i, d in enumerate(ld) if d["report"] is not None and d["app"] is not None)
        lid = ld[n]["app_line_id"]
        assert act(n).status_code == 200
        ln = db.fin_invoice_lines.find_one({"id": lid})
        assert ln["line_total"] == fi["lines"][0]["billed"] and ln["reg_hours"] == fi["lines"][0]["hours"] and ln["bill_rate"] == fi["lines"][0]["bill_rate"]
        # case 2: report-only line
        ld = item()["line_diffs"]
        assert len(ld) == 2
        n = next(i for i, d in enumerate(ld) if d["app"] is None)
        assert act(n).status_code == 200
        assert db.fin_invoice_lines.find_one({"invoice_id": a["id"], "resident_name": "TEST_Fake Resident"})["line_total"] == 42.0
        # case 3: app-only line
        ld = item()["line_diffs"]
        assert len(ld) == 1 and ld[0]["report"] is None
        gone = ld[0]["app_line_id"]
        assert act(0).status_code == 200
        assert db.fin_invoice_lines.find_one({"id": gone}) is None
        assert db.sys_deletion_log.count_documents({}) == del_log_before + 1
        it = item()
        assert it["state"] == "match" and not it.get("line_diffs")
        hist = db.fin_invoices.find_one({"id": a["id"]})["history"]
        assert sum(1 for h in hist if h.get("action") == "fix_line") >= 3
        assert act(0).status_code == 422  # nothing left to fix
    finally:
        db.fin_invoice_lines.delete_many({"invoice_id": a["id"]})
        if lines_bak:
            db.fin_invoice_lines.insert_many(lines_bak)
        db.fin_invoices.replace_one({"id": a["id"]}, inv_bak)
        db.sys_deletion_log.delete_many({"via": "employer_invoice_report", "items.invoice_id": a["id"], "kind": "fin_invoice_lines"})
        db.fin_portal_reports.delete_one({"id": fid})
    assert db.fin_invoices.find_one({"id": a["id"]}) == inv_bak
    assert item_state_real(sa, key) in ("match", "lines", "diff")


def item_state_real(sa, key):
    its = requests.get(f"{BASE}/fin/portal-reports/{RID}", headers=sa, timeout=60).json()["items"]
    return next(i for i in its if i["key"] == key)["state"]


# ---------- Partner desk metrics ----------
def test_desk_metrics_partner(par):
    r = requests.get(f"{BASE}/desk/metrics", headers=par, timeout=30)
    assert r.status_code == 200, r.text
    m = r.json()["metrics"]
    assert set(m) == {"cap_00", "cap_re_intake", "cap_doc_center", "cap_re_docs", "cap_sch_01"}
    print(m)
    assert m["cap_00"]["metric"] == "0 ASSIGNED" and m["cap_re_docs"]["metric"] == "0 FILES"


def test_desk_metrics_non_partner(sa):
    assert requests.get(f"{BASE}/desk/metrics", headers=sa, timeout=30).status_code == 403


# ---------- Partner record-id scoping ----------
def _rec_with_resident(coll):
    return db[coll].find_one({"resident_id": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "resident_id": 1})


def test_partner_unassigned_records_404(par):
    note, doc = _rec_with_resident("re_case_notes"), db.re_documents.find_one({"resident_id": {"$nin": [None, ""]}, "archived": {"$ne": True}}, {"_id": 0, "id": 1, "resident_id": 1})
    assert note and doc
    r = requests.patch(f"{BASE}/re/case-notes/{note['id']}", headers=par, json={"body": "x"}, timeout=30)
    assert r.status_code == 404 and r.json()["detail"] == "Resident not found", r.text
    r = requests.get(f"{BASE}/re/residents/{note['resident_id']}", headers=par, timeout=30)
    assert r.status_code == 404
    r = requests.get(f"{BASE}/re/documents/{doc['id']}/file", headers=par, timeout=30)
    assert r.status_code == 404 and "Resident not found" in r.text


def test_partner_assigned_records_work():
    doc = db.re_documents.find_one({"resident_id": {"$nin": [None, ""]}, "archived": {"$ne": True}, "storage_path": {"$exists": True}}, {"_id": 0, "id": 1, "resident_id": 1})
    rid = doc["resident_id"]
    aid = "TEST_" + str(uuid.uuid4())
    db.par_assignments.insert_one({"id": aid, "partner_id": PARTNER_ID, "resident_id": rid, "status": "active", "assigned_at": "2026-10-23T00:00:00+00:00", "history": []})
    try:
        h = _sign("qa.partner@theexchangealliance.org", "123456")
        r = requests.get(f"{BASE}/re/residents/{rid}", headers=h, timeout=30)
        assert r.status_code == 200, r.text
        r = requests.get(f"{BASE}/re/documents/{doc['id']}/file", headers=h, timeout=30)
        assert r.status_code != 404 or "Resident not found" not in r.text, r.text
        m = requests.get(f"{BASE}/desk/metrics", headers=h, timeout=30).json()["metrics"]
        print(m)
        assert m["cap_re_docs"]["metric"] != "0 FILES"
    finally:
        db.par_assignments.delete_one({"id": aid})
