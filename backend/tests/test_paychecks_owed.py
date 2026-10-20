# Iteration 146: Paychecks owed from labor invoices - list, create one, 409/422, void restores, dismiss, bulk create-all (1-2 ids)
import os
import pytest
import requests
from pymongo import MongoClient

B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
_env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
MDB = MongoClient(_env["MONGO_URL"].strip('"'))[_env["DB_NAME"].strip('"')]
CREATED, DISMISSED = [], []


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip("SA login failed")
    d = r.json()
    h = {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}
    yield h
    for pid in CREATED:
        requests.patch(f"{B}/fin/paychecks/{pid}/void", headers=h, json={"notes": "qa test"})
    for lid in DISMISSED:
        MDB.fin_invoice_lines.update_one({"id": lid}, {"$unset": {"paycheck_dismissed": 1, "paycheck_dismissed_note": 1, "paycheck_dismissed_by": 1, "paycheck_dismissed_at": 1}})


def owed(H):
    r = requests.get(f"{B}/fin/paychecks-owed", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_unauth():
    assert requests.get(f"{B}/fin/paychecks-owed").status_code in (401, 403)


def test_list_shape_and_split(H):
    d = owed(H)
    assert d["count"] == len(d["owed"]) and d["count"] > 0
    assert abs(d["total"] - round(sum(x["line_pay"] for x in d["owed"]), 2)) < 0.01
    ids = [x["line_id"] for x in d["owed"]]
    assert len(ids) == len(set(ids)), "duplicate line ids"
    for x in d["owed"]:
        for k in ("line_id", "invoice_number", "vendor_name", "resident_name", "period_start", "period_end", "reg_hours", "ot_hours", "pay_rate", "line_pay", "legacy", "split"):
            assert k in x
        g, s = x["line_pay"], x["split"]
        assert g > 0
        assert s["rent"] == round(min(175, g), 2)
        assert s["case_management"] == round(min(125, g - s["rent"]), 2)
        assert abs(sum(s.values()) - g) < 0.01
        # residents active, invoice not voided, no live paycheck
        line = MDB.fin_invoice_lines.find_one({"id": x["line_id"]}, {"_id": 0})
        assert MDB.re_residents.find_one({"id": line["resident_id"]}, {"status": 1}) is None or MDB.re_residents.find_one({"id": line["resident_id"]})["status"] == "active"
        inv = MDB.fin_invoices.find_one({"id": x["invoice_id"]})
        assert inv["status"] != "voided"
        if line.get("paycheck_id"):
            assert MDB.fin_paychecks.find_one({"id": line["paycheck_id"]})["status"] == "voided"


def _pick(H, n=1, skip=()):
    rows = [x for x in owed(H)["owed"] if x["line_id"] not in skip]
    if len(rows) < n:
        pytest.skip("not enough owed lines")
    return rows[:n]


def test_unbalanced_split_422(H):
    row = _pick(H)[0]
    bad = dict(row["split"]); bad["checking"] = bad["checking"] + 5
    r = requests.post(f"{B}/fin/paychecks-owed/{row['line_id']}", headers=H, json={"split": bad})
    assert r.status_code == 422, r.text
    assert row["line_id"] in [x["line_id"] for x in owed(H)["owed"]]


def test_create_conflict_void_restores(H):
    row = _pick(H)[0]
    lid = row["line_id"]
    g = row["line_pay"]
    custom = {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": g}
    r = requests.post(f"{B}/fin/paychecks-owed/{lid}", headers=H, json={"split": custom})
    assert r.status_code == 201, r.text
    pc = r.json(); CREATED.append(pc["id"])
    assert pc["status"] == "pending_verification"
    assert pc["gross_amount"] == round(g, 2)
    assert pc["employer"] == row["vendor_name"]
    assert pc["pay_period_start"] == row["period_start"] and pc["pay_period_end"] == row["period_end"]
    assert pc["source_info"]["kind"] == "invoice" and pc["source_info"]["line_id"] == lid
    assert pc["source_info"]["invoice_short_id"] == row["invoice_number"]
    assert pc["split"]["checking"] == g and pc["split"]["rent"] == 0
    assert "_id" not in pc
    got = requests.get(f"{B}/fin/paychecks/{pc['id']}", headers=H)
    if got.status_code == 200:
        assert got.json()["gross_amount"] == round(g, 2)
    assert lid not in [x["line_id"] for x in owed(H)["owed"]]
    assert requests.post(f"{B}/fin/paychecks-owed/{lid}", headers=H, json={}).status_code == 409
    v = requests.patch(f"{B}/fin/paychecks/{pc['id']}/void", headers=H, json={"notes": "qa test"})
    assert v.status_code == 200, v.text
    again = [x for x in owed(H)["owed"] if x["line_id"] == lid]
    assert again and again[0]["prev_paycheck_id"] == pc["id"]
    # re-create after void works (default split, no body)
    r2 = requests.post(f"{B}/fin/paychecks-owed/{lid}", headers=H)
    assert r2.status_code == 201, r2.text
    CREATED.append(r2.json()["id"])
    assert r2.json()["split"] == row["split"]
    requests.patch(f"{B}/fin/paychecks/{r2.json()['id']}/void", headers=H, json={"notes": "qa test"})
    assert lid in [x["line_id"] for x in owed(H)["owed"]]


def test_dismiss(H):
    row = _pick(H)[0]
    lid = row["line_id"]
    assert requests.post(f"{B}/fin/paychecks-owed/{lid}/dismiss", headers=H, json={"note": "  "}).status_code == 422
    r = requests.post(f"{B}/fin/paychecks-owed/{lid}/dismiss", headers=H, json={"note": "qa test paid old platform"})
    assert r.status_code == 200, r.text
    DISMISSED.append(lid)
    assert lid not in [x["line_id"] for x in owed(H)["owed"]]
    assert requests.post(f"{B}/fin/paychecks-owed/{lid}", headers=H).status_code == 409
    assert requests.post(f"{B}/fin/paychecks-owed/{lid}/dismiss", headers=H, json={"note": "x"}).status_code == 409
    ln = MDB.fin_invoice_lines.find_one({"id": lid})
    assert ln["paycheck_dismissed"] is True and ln["paycheck_dismissed_note"] == "qa test paid old platform"
    # restore
    MDB.fin_invoice_lines.update_one({"id": lid}, {"$unset": {"paycheck_dismissed": 1, "paycheck_dismissed_note": 1, "paycheck_dismissed_by": 1, "paycheck_dismissed_at": 1}})
    assert lid in [x["line_id"] for x in owed(H)["owed"]]


def test_bulk_create_two(H):
    rows = _pick(H, 2)
    ids = [r["line_id"] for r in rows]
    r = requests.post(f"{B}/fin/paychecks-owed/bulk/create-all", headers=H, json={"line_ids": ids + [ids[0], "nonexistent-line"]})
    assert r.status_code == 201, r.text
    d = r.json()
    CREATED.extend(d["paycheck_ids"])
    assert d["created"] == 2 and len(d["paycheck_ids"]) == 2
    assert d["skipped"] == ["nonexistent-line"]
    cur = [x["line_id"] for x in owed(H)["owed"]]
    assert not set(ids) & set(cur)
    for pid in d["paycheck_ids"]:
        assert requests.patch(f"{B}/fin/paychecks/{pid}/void", headers=H, json={"notes": "qa test"}).status_code == 200
    cur = [x["line_id"] for x in owed(H)["owed"]]
    assert set(ids) <= set(cur)


def test_nonexistent_line_409(H):
    assert requests.post(f"{B}/fin/paychecks-owed/nope-123", headers=H).status_code == 409
    assert requests.post(f"{B}/fin/paychecks-owed/nope-123/dismiss", headers=H, json={"note": "x"}).status_code == 409
