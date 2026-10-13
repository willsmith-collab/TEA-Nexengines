"""Finance Engine Round 8 — reports, recap, manual bank ledger. Seeds 2031-dated rows; self-cleaning."""
import asyncio
import csv
import io
import os
import uuid
from datetime import date, timedelta

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"TEST_FIN_R8_{uuid.uuid4().hex[:6]}"
STAFF_EMAIL = f"test_fin_r8_{uuid.uuid4().hex[:6]}@example.com"
RID = f"{TAG}_res"
MAR = {"date_from": "2031-03-01", "date_to": "2031-03-31"}
SEED = ("fin_penalties", "fin_payroll", "fin_session_payouts", "fin_invoices", "fin_vendors", "fin_rent_roll",
        "fin_program_fees", "fin_agency_distributions", "fin_clearinghouse")


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _tx(n, day, type_, bucket, direction, amount, rid=RID, **kw):
    return {"id": f"{TAG}_t{n}", "resident_id": rid, "type": type_, "bucket": bucket, "direction": direction,
            "amount": amount, "description": f"{TAG} t{n}", "voided": False, "created_at": f"{day}T12:00:00+00:00",
            "reference_type": kw.pop("reference_type", None), "reference_id": kw.pop("reference_id", None), **kw}


def _seed(staff_id):
    old = (date.today() - timedelta(days=40)).isoformat()

    async def run(db):
        await db.re_residents.insert_one({"id": RID, "first_name": "TEST_R8", "last_name": "Resident", "status": "archived"})
        await db.fin_transactions.insert_many([
            _tx(1, "2031-02-20", "deposit", "checking", "credit", 10),
            _tx(2, "2031-03-02", "deposit", "checking", "credit", 100),
            _tx(3, "2031-03-05", "fee", "program_fee", "debit", 30, reference_type="program_fee", reference_id=f"{TAG}_f1"),
            _tx(4, "2031-03-10", "disbursement", "overhead", "debit", 50, rid=None, resident_ref=RID),
            _tx(5, "2031-03-15", "payment", "checking", "debit", 200, reference_type="rent_roll", reference_id=f"{TAG}_rr1"),
            _tx(6, "2031-04-01", "deposit", "checking", "credit", 999)])
        await db.fin_penalties.insert_many([
            {"id": f"{TAG}_p{i}", "resident_id": RID, "penalty_type": t, "status": s, "amount": a, "reason": TAG,
             "issued_at": f"{d}T09:00:00+00:00"} for i, (t, s, a, d) in enumerate([
                ("demerit", "issued", 10, "2031-03-03"), ("demerit", "paid", 20, "2031-03-04"),
                ("forfeiture", "voided", 5, "2031-03-20"), ("demerit", "issued", 77, "2031-05-01")])])
        await db.fin_payroll.insert_many([
            {"id": f"{TAG}_pr1", "period_start": "2031-03-01", "period_end": "2031-03-14", "pay_date": "2031-03-21",
             "status": "paid", "notes": TAG, "line_items": [{"staff_id": staff_id, "role": "cm", "gross": 100, "net": 90}]},
            {"id": f"{TAG}_pr2", "period_start": "2031-03-15", "period_end": "2031-03-28", "pay_date": "2031-04-04",
             "status": "voided", "notes": TAG, "line_items": [{"staff_id": staff_id, "role": "cm", "gross": 500, "net": 500}]}])
        await db.fin_session_payouts.insert_many([
            {"id": f"{TAG}_sp{i}", "staff_id": staff_id, "session_date": d, "session_type": "life_skills",
             "gross_amount": a, "status": s, "notes": TAG} for i, (d, a, s) in enumerate([
                ("2031-03-05", 40, "paid"), ("2031-06-05", 999, "paid")])])
        await db.fin_vendors.insert_one({"id": f"{TAG}_v", "name": f"{TAG} Landlord", "type": "landlord", "notes": TAG})
        await db.fin_invoices.insert_one({"id": f"{TAG}_inv", "vendor_id": f"{TAG}_v", "invoice_number": f"{TAG}-1",
                                          "invoice_date": old, "pay_date": old, "status": "submitted", "notes": TAG,
                                          "total_amount": 300, "paid_amount": 100, "submitted_at": None})
        await db.fin_rent_roll.insert_one({"id": f"{TAG}_rr1", "resident_id": RID, "period_start": "2031-03-01",
                                           "period_end": "2031-03-31", "amount_due": 500, "status": "partial", "notes": TAG})
        await db.fin_program_fees.insert_one({"id": f"{TAG}_f1", "resident_id": RID, "period_start": "2031-03-01",
                                              "period_end": "2031-03-31", "amount_due": 30, "fee_type": "program",
                                              "status": "paid", "notes": TAG})
        await db.fin_agency_distributions.insert_many([
            {"id": f"{TAG}_ad{i}", "agency_name": f"{TAG} County", "direction": dr, "amount": a, "status": s,
             "distribution_date": d, "purpose": TAG} for i, (dr, a, s, d) in enumerate([
                ("inbound", 100, "processed", "2031-03-03"), ("inbound", 50, "pending", "2031-03-04"),
                ("outbound", 20, "processed", "2031-03-05"), ("inbound", 999, "voided", "2031-03-06"),
                ("inbound", 888, "processed", "2031-07-01")])])
        await db.fin_clearinghouse.insert_one({"id": f"{TAG}_ch", "label": f"{TAG} flagged", "period_start": "2031-03-01",
                                               "period_end": "2031-03-07", "status": "flagged", "line_items": [
                                                   {"source": "x", "expected_amount": 50, "received_amount": 20}]})
    _db(run)


@pytest.fixture(scope="module")
def c():
    sa = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    u = requests.post(f"{API}/admin/users", headers=sa, timeout=30,
                      json={"email": STAFF_EMAIL, "password": "TestFin#2026", "name": "TEST_FIN R8 Staff"}).json()["user"]
    _seed(u["id"])
    yield {"sa": sa, "staff": _login(STAFF_EMAIL, "TestFin#2026"), "staff_id": u["id"]}

    async def cleanup(db):
        for coll in SEED:
            await db[coll].delete_many({"id": {"$regex": f"^{TAG}"}})
        await db.fin_bank_ledger.delete_many({"description": {"$regex": TAG}})
        await db.fin_transactions.delete_many({"$or": [{"id": {"$regex": f"^{TAG}"}}, {"description": {"$regex": TAG}}]})
        await db.re_residents.delete_many({"id": RID})
        await db.users.delete_many({"email": STAFF_EMAIL})
    _db(cleanup)


def call(c, who, method, path, body=None, params=None):
    return getattr(requests, method)(f"{API}{path}", headers=c[who], json=body, params=params, timeout=60)


def rep(c, name, **params):
    r = call(c, "sa", "get", f"/fin/reports/{name}", params={**MAR, **params})
    assert r.status_code == 200, r.text
    return r.json()


def mine(rows, key, val=TAG):
    return [r for r in rows if val in str(r.get(key, ""))]


# ── Reports ────────────────────────────────────────────────────────────────

def test_reports_guard_and_validation(c):
    assert call(c, "staff", "get", "/fin/reports/period_summary", params=MAR).status_code == 403
    assert call(c, "staff", "get", "/fin/reports/period_summary/csv", params=MAR).status_code == 403
    assert call(c, "staff", "get", "/fin/recap").status_code == 403
    assert call(c, "sa", "get", "/fin/reports/nope", params=MAR).status_code == 404
    assert call(c, "sa", "get", "/fin/reports/period_summary", params={"date_from": "x", "date_to": "2031-01-01"}).status_code == 422
    assert call(c, "sa", "get", "/fin/reports/period_summary", params={"date_from": "2031-04-01", "date_to": "2031-03-01"}).status_code == 422
    assert call(c, "sa", "get", "/fin/reports/resident_ledger", params=MAR).status_code == 422
    assert call(c, "sa", "get", "/fin/reports/resident_ledger", params={**MAR, "resident_id": "nope"}).status_code == 404
    assert len(call(c, "sa", "get", "/fin/reports").json()["reports"]) == 9


def test_period_summary(c):
    d = rep(c, "period_summary")
    got = {(r["type"], r["bucket"]): (r["inflow"], r["outflow"], r["net"]) for r in d["rows"]}
    assert got == {("deposit", "checking"): (100, 0, 100), ("fee", "program_fee"): (0, 30, -30),
                   ("disbursement", "overhead"): (0, 50, -50), ("payment", "checking"): (0, 200, -200)}
    assert (d["totals"]["inflow"], d["totals"]["outflow"], d["totals"]["net"]) == (100, 280, -180)
    narrow = rep(c, "period_summary", date_from="2031-03-01", date_to="2031-03-03")
    assert [(r["type"], r["inflow"]) for r in narrow["rows"]] == [("deposit", 100)]
    assert rep(c, "period_summary", date_from="2031-03-31", date_to="2031-03-31")["rows"] == []


def test_resident_ledger_running_balance(c):
    d = rep(c, "resident_ledger", resident_id=RID)
    assert d["opening"]["checking"] == 10
    assert [(r["type"], r["scope"], r["running_balance"]) for r in d["rows"]] == [
        ("deposit", "resident", 110), ("fee", "resident", -30), ("disbursement", "org (ref)", None),
        ("payment", "resident", -90)]
    assert d["closing"]["checking"] == -90 and d["closing"]["overhead"] == 0


def test_staff_payroll(c):
    rows = [r for r in rep(c, "staff_payroll")["rows"] if r["staff"] == "TEST_FIN R8 Staff"]
    detail = [r for r in rows if not r.get("_subtotal")]
    assert sorted((r["source"], r["gross"]) for r in detail) == [("payroll", 100), ("session payout", 40)]
    [sub] = [r for r in rows if r.get("_subtotal")]
    assert (sub["gross"], sub["net"]) == (140, 130)


def test_penalty_report(c):
    d = rep(c, "penalties")
    pen = [r for r in d["rows"] if r["penalty_type"] in ("demerit", "forfeiture")]
    dem = {r["status"]: (r["count"], r["amount"]) for r in pen if r["penalty_type"] == "demerit"}
    assert dem["open"][1] >= 10 and dem["paid"][1] >= 20 and "issued" not in dem
    mine_only = rep(c, "penalties", date_from="2031-03-01", date_to="2031-03-31")
    assert mine_only["totals"]["amount"] == 35 and mine_only["totals"]["open"] == 10
    assert mine_only["totals"]["voided"] == 5


def test_invoice_aging(c):
    rows = mine(rep(c, "invoice_aging")["rows"], "vendor")
    [inv] = [r for r in rows if not r.get("_subtotal")]
    assert inv["balance_due"] == 200 and inv["days_outstanding"] == 40 and inv["_tone"] == "red"
    assert [r["balance_due"] for r in rows if r.get("_subtotal")] == [200]


def test_rent_and_fee_status(c):
    [rr] = [r for r in rep(c, "rent_roll")["rows"] if r["resident"] == "TEST_R8 Resident"]
    assert (rr["status"], rr["amount_due"], rr["amount_paid"], rr["balance_due"]) == ("partial", 500, 200, 300)
    [pf] = [r for r in rep(c, "program_fees")["rows"] if r["resident"] == "TEST_R8 Resident"]
    assert (pf["status"], pf["fee_type"], pf["amount_paid"], pf["balance_due"]) == ("paid", "program", 30, 0)
    assert not [r for r in rep(c, "rent_roll", date_from="2031-05-01", date_to="2031-05-31")["rows"]
                if r["resident"] == "TEST_R8 Resident"]


def test_agency_summary(c):
    d = rep(c, "agency_distributions")
    got = {r["direction"]: (r["count"], r["processed"], r["pending"], r["total"]) for r in mine(d["rows"], "agency")}
    assert got == {"inbound": (2, 100, 50, 150), "outbound": (1, 20, 0, 20)}
    assert (d["totals"]["inbound"], d["totals"]["outbound"], d["totals"]["net"]) == (150, 20, 130)


def test_clearinghouse_log(c):
    [row] = mine(rep(c, "clearinghouse")["rows"], "label")
    assert row["status"] == "flagged" and row["_tone"] == "red"
    assert (row["total_expected"], row["total_received"], row["total_variance"]) == (50, 20, -30)


def test_csv_export(c):
    r = call(c, "sa", "get", "/fin/reports/period_summary/csv", params=MAR)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="tea_period_summary_2031-03-01_2031-03-31.csv"' in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == ["Type", "Bucket", "Rows", "Inflows", "Outflows", "Net"]
    assert len(rows) == 6 and rows[-1][0] == "TOTAL" and rows[-1][3:] == ["100.0", "280.0", "-180.0"]
    led = list(csv.reader(io.StringIO(call(c, "sa", "get", "/fin/reports/resident_ledger/csv",
                                           params={**MAR, "resident_id": RID}).text)))
    assert led[0][-1] == "Running bucket balance" and led[3][-1] == ""
    for name in ("staff_payroll", "penalties", "invoice_aging", "rent_roll", "program_fees", "agency_distributions",
                 "clearinghouse"):
        x = call(c, "sa", "get", f"/fin/reports/{name}/csv", params=MAR)
        assert x.status_code == 200 and x.text.splitlines()[0]


def test_reports_do_not_write(c):
    async def counts(db):
        return [await db.fin_transactions.count_documents({"created_at": {"$gte": "2031"}}),
                *[await db[k].count_documents({"id": {"$regex": f"^{TAG}"}}) for k in SEED]]
    before = _db(counts)
    for name in ("period_summary", "staff_payroll", "penalties", "invoice_aging", "rent_roll", "program_fees",
                 "agency_distributions", "clearinghouse"):
        rep(c, name)
    call(c, "sa", "get", "/fin/recap")
    assert _db(counts) == before


# ── Recap ──────────────────────────────────────────────────────────────────

def test_recap_snapshot(c):
    d0 = call(c, "sa", "get", "/fin/recap").json()
    today = date.today()
    assert d0["trend"][0]["week_start"] == (today - timedelta(days=29)).isoformat()
    assert d0["trend"][-1]["week_end"] == today.isoformat()
    assert {x["key"] for x in d0["open_items"]} == {"penalties", "invoices", "rent_overdue", "program_fees",
                                                    "fund_requests", "staff_expenses", "payroll"}
    assert all(x["window"].startswith("fin_") for x in d0["open_items"])
    assert len(d0["recent"]) <= 20 and len(d0["balances"]) == 9
    stamp = f"{today.isoformat()}T23:59:58+00:00"
    _db(lambda db: db.fin_transactions.insert_many([
        _tx(90, today.isoformat(), "deposit", "overhead", "credit", 7, rid=None, created_at=stamp),
        _tx(91, today.isoformat(), "deposit", "checking", "credit", 3, created_at=stamp)]))
    d1 = call(c, "sa", "get", "/fin/recap").json()
    b0, b1 = ({x["bucket"]: x for x in d["balances"]} for d in (d0, d1))
    assert round(b1["overhead"]["org"] - b0["overhead"]["org"], 2) == 7
    assert round(b1["overhead"]["all"] - b0["overhead"]["all"], 2) == 7
    assert round(b1["checking"]["all"] - b0["checking"]["all"], 2) == 3
    assert b1["checking"]["org"] == b0["checking"]["org"]
    assert round(d1["trend"][-1]["inflow"] - d0["trend"][-1]["inflow"], 2) == 10
    assert {x["id"] for x in d1["recent"][:2]} >= {f"{TAG}_t90", f"{TAG}_t91"} or \
        any(x["id"].startswith(TAG) for x in d1["recent"])
    pen = next(x for x in d1["open_items"] if x["key"] == "penalties")
    assert pen["count"] >= 2 and pen["window"] == "fin_penalties"


# ── Manual bank ledger ─────────────────────────────────────────────────────

def entry(c, **kw):
    body = {"entry_date": "2031-03-02", "bank_account": "operating", "transaction_type": "deposit",
            "description": f"{TAG} deposit", "amount": 250, "ref_number": "DEP-77", **kw}
    r = call(c, "sa", "post", "/fin/bank-ledger", body)
    assert r.status_code == 201, r.text
    return r.json()


def test_bank_guard_and_validation(c):
    body = {"entry_date": "2031-03-02", "bank_account": "operating", "transaction_type": "deposit",
            "description": f"{TAG} x", "amount": 1}
    assert call(c, "staff", "post", "/fin/bank-ledger", body).status_code == 403
    assert call(c, "staff", "get", "/fin/bank-ledger").status_code == 403
    assert call(c, "sa", "post", "/fin/bank-ledger", {**body, "bank_account": "savings"}).status_code == 422
    assert call(c, "sa", "post", "/fin/bank-ledger", {**body, "transaction_type": "loan"}).status_code == 422
    assert call(c, "sa", "post", "/fin/bank-ledger", {**body, "amount": 0}).status_code == 422
    assert call(c, "sa", "post", "/fin/bank-ledger", {**body, "description": " "}).status_code == 422


def test_bank_create_edit_reconcile(c):
    s0 = call(c, "sa", "get", "/fin/bank-ledger/summary").json()
    e = entry(c)
    assert e["status"] == "unreconciled" and e["reconciled"] is False and e["voided"] is False
    assert e["document_url"] is None and e["history"][0]["to_status"] == "unreconciled"
    s1 = call(c, "sa", "get", "/fin/bank-ledger/summary").json()
    assert s1["count"] == s0["count"] + 1 and round(s1["amount"] - s0["amount"], 2) == 250
    assert call(c, "staff", "patch", f"/fin/bank-ledger/{e['id']}", {"amount": 1}).status_code == 403
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}", {"bank_account": "x"}).status_code == 422
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}", {}).status_code == 422
    ed = call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}", {"amount": 275.5, "bank_account": "reserve"}).json()
    assert ed["amount"] == 275.5 and ed["bank_account"] == "reserve" and "275.5" in ed["history"][-1]["note"]
    up = requests.post(f"{API}/fin/bank-ledger/{e['id']}/document", headers=c["sa"], timeout=60,
                       files={"file": ("stmt.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert up.status_code == 201 and up.json()["document_url"].endswith("/document")
    rec = call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}/reconcile").json()
    assert rec["status"] == "reconciled" and rec["reconciled"] is True and rec["reconciled_by"] and rec["reconciled_at"]
    assert [h["to_status"] for h in rec["history"]] == ["unreconciled", "unreconciled", "reconciled"]
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}", {"amount": 1}).status_code == 409
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}/void", {"note": "x"}).status_code == 409
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}/reconcile").status_code == 409
    assert requests.post(f"{API}/fin/bank-ledger/{e['id']}/document", headers=c["sa"], timeout=60,
                         files={"file": ("s.pdf", b"x", "application/pdf")}).status_code == 409
    doc = _db(lambda db: db.fin_bank_ledger.find_one({"id": e["id"]}))
    assert not any(isinstance(v, (bytes, bytearray)) for v in doc.values())
    assert _db(lambda db: db.fin_transactions.count_documents({"reference_type": "bank_ledger"})) == 0
    assert call(c, "sa", "get", f"/fin/transactions?reference_type=bank_ledger&reference_id={e['id']}").json()["total"] == 0


def test_bank_void(c):
    s0 = call(c, "sa", "get", "/fin/bank-ledger/summary").json()
    e = entry(c, transaction_type="fee", amount=12)
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}/void", {"note": " "}).status_code == 422
    v = call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}/void", {"note": f"{TAG} dup"}).json()
    assert v["status"] == "voided" and v["voided"] is True and v["void_reason"] == f"{TAG} dup"
    assert v["history"][-1]["from_status"] == "unreconciled" and v["history"][-1]["note"] == f"{TAG} dup"
    assert call(c, "sa", "get", "/fin/bank-ledger/summary").json() == s0
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}", {"amount": 1}).status_code == 409
    assert call(c, "sa", "patch", f"/fin/bank-ledger/{e['id']}/reconcile").status_code == 409
    listed = call(c, "sa", "get", "/fin/bank-ledger?status=voided").json()["records"]
    assert e["id"] in [x["id"] for x in listed]


def test_capabilities_registered(c):
    m = call(c, "sa", "get", "/nex-os/capability-metrics").json()["metrics"]
    assert {"cap_fin_15", "cap_fin_16", "cap_fin_17"} <= set(m) and "cap_17" not in m
    assert "UNRECONCILED" in m["cap_fin_17"]["metric"]
