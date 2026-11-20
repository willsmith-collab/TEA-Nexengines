# Ministry Work paycheck type: invoice ministry flag, auto paycheck, approve auto-paid, hand-out-cash bank/petty, breakdown, PDF, landlord exclusion, regression
import os
import uuid
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/backend/.env')
load_dotenv('/app/frontend/.env')
BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
API = f"{BASE_URL}/api"
OPERATING = "acct-tea-first-reliance-1403"
PETTY = "acct-petty-cash-clearing"

mdb = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
TAG = uuid.uuid4().hex[:6]
RA, RB, RC = f"test-mw-{TAG}-a", f"test-mw-{TAG}-b", f"test-mw-{TAG}-c"
ST = {"iids": [], "pids": []}


def _cleanup():
    rids = [RA, RB, RC]
    iids, pids = ST["iids"], ST["pids"]
    for name in mdb.list_collection_names():
        c = mdb[name]
        c.delete_many({"resident_id": {"$in": rids}})
        if iids:
            c.delete_many({"invoice_id": {"$in": iids}})
    if pids:
        mdb.fin_cash_register.delete_many({"ref": {"$in": pids}})
        mdb.fin_paychecks.delete_many({"id": {"$in": pids}})
        mdb.fin_transactions.delete_many({"reference_id": {"$in": pids}})
    if iids:
        mdb.fin_invoices.delete_many({"id": {"$in": iids}})
        mdb.fin_cash_register.delete_many({"ref": {"$regex": "^(" + "|".join(iids) + ")"}})
    mdb.re_residents.delete_many({"id": {"$in": rids}})


@pytest.fixture(scope="module")
def s():
    for rid, ln in ((RA, "Alpha"), (RB, "Bravo"), (RC, "Charlie")):
        mdb.re_residents.insert_one({"id": rid, "first_name": "TEST_Ministry", "last_name": ln, "status": "active", "intake_date": "2026-10-01",
                                     "created_at": "2026-10-01T00:00:00+00:00"})
    ss = requests.Session()
    r = ss.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        ss.headers["Authorization"] = f"Bearer {tok}"
    yield ss
    _cleanup()


@pytest.fixture(scope="module")
def vendor(s):
    vs = s.get(f"{API}/fin/vendors").json()
    vs = vs.get("vendors", vs) if isinstance(vs, dict) else vs
    v = next(x for x in vs if x.get("type") != "landlord" and not x.get("archived"))
    return v["id"]


def _make(s, vendor, rid, amt, ministry=True):
    r = s.post(f"{API}/fin/invoices", json={"vendor_id": vendor, "resident_ids": [rid], "invoice_number": f"TEST_MW-{TAG}-{rid[-1]}-{int(amt)}-{int(ministry)}",
                                            "invoice_date": "2026-11-16", "period_start": "2026-11-09", "period_end": "2026-11-15", "ministry": ministry,
                                            "lines": [{"description": "TEST_ ministry work", "quantity": 1, "unit_amount": amt, "bucket": "payroll"}]})
    assert r.status_code == 201, r.text
    inv = r.json()
    ST["iids"].append(inv["id"])
    assert inv["ministry"] is ministry
    a = s.post(f"{API}/fin/invoices/{inv['id']}/lines/{inv['lines'][0]['id']}/assign", json={"resident_id": rid})
    assert a.status_code == 200, a.text
    assert a.json()["created"] == 1
    pc = mdb.fin_paychecks.find_one({"invoice_id": inv["id"]}, {"_id": 0})
    ST["pids"].append(pc["id"])
    return inv, pc


class TestMinistry:
    def test_create_and_assign_500(self, s, vendor):
        inv, pc = _make(s, vendor, RA, 500)
        ST["a_inv"], ST["a_pc"] = inv["id"], pc["id"]
        assert pc["source"] == "ministry_work" and pc["status"] == "verified" and pc["no_cash"] is True
        sp = pc["split"]
        assert (sp["rent"], sp["case_management"], sp["checking"]) == (175, 125, 200), sp
        tx = list(mdb.fin_transactions.find({"reference_id": pc["id"]}, {"_id": 0}))
        assert tx and all(t["type"] == "ministry_work" for t in tx)
        d = " | ".join(t["description"] for t in tx)
        print(d)
        assert "rent · covered by ministry" in d and "PACT fee · covered by ministry" in d and "net pay · cash disbursed" in d

    def test_assign_300_floor(self, s, vendor):
        inv, pc = _make(s, vendor, RB, 300)
        ST["b_inv"], ST["b_pc"] = inv["id"], pc["id"]
        sp = pc["split"]
        assert (sp["rent"], sp["case_management"], sp["checking"]) == (105, 105, 90), sp

    def test_submit_approve_auto_paid(self, s):
        for iid in (ST["a_inv"], ST["b_inv"]):
            assert s.patch(f"{API}/fin/invoices/{iid}/submit").status_code == 200
            r = s.patch(f"{API}/fin/invoices/{iid}/approve")
            assert r.status_code == 200, r.text
            j = r.json()
            assert j["status"] == "paid" and j["paid_amount"] == j["total_amount"] and j["payments"][0]["method"] == "ministry"
            assert mdb.fin_cash_register.count_documents({"ref": {"$regex": f"^{iid}"}}) == 0
            assert mdb.fin_cash_register.count_documents({"kind": "employer_payment", "ref": {"$regex": iid}}) == 0
        r = s.post(f"{API}/fin/invoices/{ST['a_inv']}/receive", json={"received_on": "2026-11-18", "method": "check"})
        assert r.status_code == 409, r.text

    def test_handout_bank(self, s):
        pid = ST["a_pc"]
        r = s.post(f"{API}/fin/paychecks/{pid}/hand-out-cash", json={"from_account": "bank"})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("disbursed_from") == "bank" and j.get("cash_handed_at")
        rows = list(mdb.fin_cash_register.find({"ref": pid}, {"_id": 0}))
        assert len(rows) == 1 and rows[0]["account_id"] == OPERATING and rows[0]["kind"] == "ministry_payout" and rows[0]["amount"] == -200, rows
        print("history:", [h.get("note") or h for h in j.get("history", [])][-2:])
        r2 = s.post(f"{API}/fin/paychecks/{pid}/hand-out-cash", json={"from_account": "bank"})
        assert r2.status_code == 409
        assert mdb.fin_cash_register.count_documents({"ref": pid}) == 1

    def test_handout_petty(self, s):
        pid = ST["b_pc"]
        r = s.post(f"{API}/fin/paychecks/{pid}/hand-out-cash", json={"from_account": "petty"})
        assert r.status_code == 200, r.text
        assert r.json().get("disbursed_from") == "petty"
        rows = list(mdb.fin_cash_register.find({"ref": pid}, {"_id": 0}))
        assert len(rows) == 1 and rows[0]["account_id"] == PETTY and rows[0]["kind"] == "ministry_payout" and rows[0]["amount"] == -90, rows
        assert s.post(f"{API}/fin/paychecks/{pid}/hand-out-cash", json={"from_account": "petty"}).status_code == 409

    def test_invalid_from_account(self, s):
        r = s.post(f"{API}/fin/paychecks/{ST['a_pc']}/hand-out-cash", json={"from_account": "vault"})
        assert r.status_code == 422

    def test_breakdown_and_pdf(self, s):
        j = s.get(f"{API}/fin/invoices/{ST['a_inv']}").json()
        mb = j["ministry_breakdown"]
        assert len(mb) == 1
        m = mb[0]
        assert (m["rent"], m["pact"], m["cash"], m["disbursed"], m["disbursed_from"]) == (175, 125, 200, True, "the bank"), m
        r = s.get(f"{API}/fin/invoices/{ST['a_inv']}/pdf")
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        try:
            import io
            from pypdf import PdfReader
            txt = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
        except ImportError:
            import zlib, re
            txt = ""
            for st in re.findall(rb"stream\r?\n(.*?)endstream", r.content, re.S):
                try:
                    txt += zlib.decompress(st).decode("latin1")
                except Exception:
                    pass
        print(txt[:1500])
        assert "covered by ministry" in txt and "cash disbursed" in txt

    def test_landlord_exclusion(self, s):
        r = s.get(f"{API}/fin/landlord-payables")
        assert r.status_code == 200
        assert ST["a_inv"] not in r.text and ST["b_inv"] not in r.text
        r = s.get(f"{API}/fin/rent-to-landlord")
        assert r.status_code == 200
        res = r.json()["residents"]
        assert RA not in res and RB not in res, {k: res.get(k) for k in (RA, RB)}

    def test_dues_week_paid(self, s):
        r = s.get(f"{API}/fin/flow/dues/{RA}")
        assert r.status_code == 200, r.text
        j = r.json()
        wk = [w for w in j.get("weeks_detail") or [] if str(w.get("week", w.get("week_ending", ""))).startswith("2026-11-2") or "2026-11-20" in str(w)]
        print("keys:", list(j.keys())[:30])
        print("weeks:", [{k: w.get(k) for k in list(w)[:14]} for w in (j.get("weeks_detail") or [])][-3:])
        assert "175" in str(j) or "175.0" in str(j)

    def test_regression_normal(self, s, vendor):
        inv, pc = _make(s, vendor, RC, 500, ministry=False)
        assert pc["source"] == "employer_paycheck"
        tx = list(mdb.fin_transactions.find({"reference_id": pc["id"]}, {"_id": 0}))
        assert all(t["type"] == "paycheck_split" for t in tx) and not any("ministry" in t["description"] for t in tx)
        r = s.post(f"{API}/fin/paychecks/{pc['id']}/hand-out-cash")
        assert r.status_code == 200, r.text
        rows = list(mdb.fin_cash_register.find({"ref": pc["id"]}, {"_id": 0}))
        assert len(rows) == 1 and rows[0]["account_id"] == PETTY and rows[0]["kind"] == "payroll_float", rows
        g = s.get(f"{API}/fin/invoices/{inv['id']}").json()
        assert g["ministry"] is False and g["ministry_breakdown"] == []
