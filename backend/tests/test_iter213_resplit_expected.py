# Iteration 213: paycheck resplit (overwrite in place), tithe out of Cash in Hand, expected paychecks from labor invoices, desk partners tile
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RID = "test-video-qa-0001"
VENDOR = "c8a908ff-f2a1-46fc-b2b6-980fd1f5f43a"  # Avista Resorts (labor)


def _mongo():
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line)
    c = MongoClient(env["MONGO_URL"].strip('"'))
    return c[env["DB_NAME"].strip('"')]


def _tok(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        return None
    return r.json()["token"]


@pytest.fixture(scope="module")
def sa():
    t = _tok("qa.sa@theexchangealliance.org", "246810")
    if not t:
        pytest.skip("SA sign-in failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {t}"})
    return s


@pytest.fixture(scope="module")
def partner():
    t = _tok("qa.partner@theexchangealliance.org", "123456")
    if not t:
        pytest.skip("partner sign-in failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {t}"})
    return s


@pytest.fixture(scope="module")
def cleanup(sa):
    made = {"paychecks": [], "invoices": []}
    yield made
    for pid in made["paychecks"]:
        sa.post(f"{API}/fin/paychecks/{pid}/void-posted", json={"notes": "TEST cleanup iteration 213"})
    for iid in made["invoices"]:
        sa.patch(f"{API}/fin/invoices/{iid}/void", json={"void_reason": "TEST cleanup iteration 213"})


def _bal(sa):
    return sa.get(f"{API}/fin/residents/{RID}/balances").json()["balances"]


def _new_paycheck(sa, cleanup, split, gross, employer="TEST_QA213", ps="2025-11-01", pe="2025-11-07"):
    r = sa.post(f"{API}/fin/paychecks", json={"resident_id": RID, "pay_period_start": ps, "pay_period_end": pe, "employer": employer,
                                             "gross_amount": gross, "split": split, "notes": "TEST iteration 213"})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    cleanup["paychecks"].append(pid)
    v = sa.patch(f"{API}/fin/paychecks/{pid}/verify")
    assert v.status_code == 200, v.text
    return v.json()


# Verify posts tithe inside checking credit + tithe debit
class TestVerifyTithe:
    def test_verify_with_tithe(self, sa, cleanup):
        b0 = _bal(sa)
        pc = _new_paycheck(sa, cleanup, {"case_management": 125, "rent": 175, "checking": 80, "tithe": 20, "savings": 0, "loan": 0}, 400)
        rows = list(_mongo().fin_transactions.find({"reference_id": pc["id"]}, {"_id": 0}))
        chk_cr = [x for x in rows if x["bucket"] == "checking" and x["direction"] == "credit"]
        tithe = [x for x in rows if x.get("type") == "tithe"]
        assert len(chk_cr) == 1 and chk_cr[0]["amount"] == 100
        assert len(tithe) == 1 and tithe[0]["amount"] == 20 and tithe[0]["direction"] == "debit" and tithe[0]["bucket"] == "checking"
        assert not any(x["bucket"] in ("escrow", "program_fee") and x.get("type") == "tithe" for x in rows)
        b1 = _bal(sa)
        assert round(b1["checking"] - b0["checking"], 2) == 80
        assert round(b1["escrow"] - b0["escrow"], 2) == 175
        assert round(b1["program_fee"] - b0["program_fee"], 2) == 125
        pytest.pc = pc


# GET + resplit
class TestResplit:
    def test_get_check(self, sa):
        pc = pytest.pc
        r = sa.get(f"{API}/fin/paycheck-lines/{pc['ledger_txn_ids'][0]}")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["paycheck_id"] == pc["id"]
        assert d["paid"] == 400 and d["tithe"] == 20
        assert d["split"]["case_management"] == 125 and d["split"]["rent"] == 175
        print("GET split", d["split"], "gross", d["gross"], "overhead", d["agency_overhead"], "loan_owed_now", d["loan_owed_now"])
        for k in ("gross", "agency_overhead", "loan_owed_now"):
            assert k in d

    def test_get_404_non_paycheck(self, sa):
        assert sa.get(f"{API}/fin/paycheck-lines/does-not-exist").status_code == 404

    def test_non_sa_403(self, partner):
        lid = pytest.pc["ledger_txn_ids"][0]
        assert partner.get(f"{API}/fin/paycheck-lines/{lid}").status_code == 403
        r = partner.post(f"{API}/fin/paycheck-lines/{lid}/resplit", json={"split": {"case_management": 125, "rent": 175, "checking": 100}, "tithe": 0})
        assert r.status_code == 403

    def test_total_mismatch_422(self, sa):
        lid = pytest.pc["ledger_txn_ids"][0]
        r = sa.post(f"{API}/fin/paycheck-lines/{lid}/resplit", json={"split": {"case_management": 125, "rent": 175, "checking": 100}, "tithe": 20})
        assert r.status_code == 422, r.text

    def test_short_needs_note(self, sa):
        lid = pytest.pc["ledger_txn_ids"][0]
        body = {"split": {"case_management": 100, "rent": 175, "checking": 125}, "tithe": 0, "note": "ab"}
        assert sa.post(f"{API}/fin/paycheck-lines/{lid}/resplit", json=body).status_code == 422

    def test_loc_over_owed(self, sa):
        lid = pytest.pc["ledger_txn_ids"][0]
        owed = sa.get(f"{API}/fin/paycheck-lines/{lid}").json()["loan_owed_now"]
        body = {"split": {"case_management": 125, "rent": 175 - (owed + 10), "loan": owed + 10, "checking": 100}, "tithe": 0, "note": "testing loc limit"}
        assert sa.post(f"{API}/fin/paycheck-lines/{lid}/resplit", json=body).status_code == 422

    def test_resplit_ok(self, sa):
        pc = pytest.pc
        db = _mongo()
        old = list(db.fin_transactions.find({"reference_id": pc["id"], "reference_type": "fin_paychecks"}, {"_id": 0}))
        old_at = min(x["created_at"] for x in old)
        b0 = _bal(sa)
        body = {"split": {"case_management": 125, "rent": 175, "savings": 30, "checking": 40}, "tithe": 30, "note": "resident asked"}
        r = sa.post(f"{API}/fin/paycheck-lines/{pc['ledger_txn_ids'][0]}/resplit", json=body)
        assert r.status_code == 200, r.text
        out = r.json()
        assert db.fin_transactions.count_documents({"id": {"$in": [x["id"] for x in old]}}) == 0
        new = list(db.fin_transactions.find({"id": {"$in": out["new_lines"]}}, {"_id": 0}))
        assert all(x["created_at"] == old_at for x in new)
        tithe = [x for x in new if x.get("type") == "tithe"]
        assert len(tithe) == 1 and tithe[0]["amount"] == 30 and tithe[0]["bucket"] == "checking" and tithe[0]["direction"] == "debit"
        chk = [x for x in new if x["bucket"] == "checking" and x["direction"] == "credit"][0]
        assert chk["amount"] == 70
        b1 = _bal(sa)
        assert round(b1["checking"] - b0["checking"], 2) == -40  # 80 -> 40
        assert round(b1["savings"] - b0["savings"], 2) == 30
        assert b1["escrow"] == b0["escrow"] and b1["program_fee"] == b0["program_fee"]
        p = sa.get(f"{API}/fin/paychecks/{pc['id']}").json()
        assert p["split"]["savings"] == 30 and p["split"]["tithe"] == 30 and p["split"]["checking"] == 40
        g = sa.get(f"{API}/fin/paycheck-lines/{out['new_lines'][0]}").json()
        assert g["paid"] == 400 and g["tithe"] == 30
        pytest.pc_lines = out["new_lines"]

    def test_old_line_id_404_after_resplit(self, sa):
        assert sa.get(f"{API}/fin/paycheck-lines/{pytest.pc['ledger_txn_ids'][0]}").status_code == 404

    def test_resplit_again_from_get_prefill(self, sa):
        # simulate UI: checking field = split.checking - tithe
        g = sa.get(f"{API}/fin/paycheck-lines/{pytest.pc_lines[0]}").json()
        sp = dict(g["split"])
        sp["checking"] = round(sp["checking"] - g["tithe"], 2)
        r = sa.post(f"{API}/fin/paycheck-lines/{pytest.pc_lines[0]}/resplit", json={"split": sp, "tithe": g["tithe"], "note": ""})
        assert r.status_code == 200, r.text


# Voided (void-posted) paycheck must not be re-splittable (would re-post money already reversed)
class TestVoidedCheck:
    def test_resplit_voided_check_refused(self, sa, cleanup):
        pc = _new_paycheck(sa, cleanup, {"case_management": 125, "rent": 175, "checking": 50}, 350, ps="2025-08-01", pe="2025-08-07")
        v = sa.post(f"{API}/fin/paychecks/{pc['id']}/void-posted", json={"notes": "TEST void iteration 213"})
        assert v.status_code == 200, v.text
        b0 = _bal(sa)
        r = sa.post(f"{API}/fin/paycheck-lines/{pc['ledger_txn_ids'][0]}/resplit", json={"split": {"case_management": 125, "rent": 175, "checking": 50}, "tithe": 0})
        # same split sent on purpose so a (buggy) success is balance-neutral; a different split would create phantom money
        assert r.status_code in (404, 409), f"Resplit of a VOIDED paycheck was accepted ({r.status_code}) — voided lines were replaced by fresh live credits while the reversal corrections remain"


# Expected paychecks from labor invoices
class TestExpected:
    def _inv(self, sa, cleanup, ps, pe):
        r = sa.post(f"{API}/fin/labor-invoices", json={"vendor_id": VENDOR, "period_start": ps, "period_end": pe, "invoice_date": pe,
                                                       "lines": [{"resident_id": RID, "reg_hours": 10, "ot_hours": 0, "pay_rate": 15, "bill_rate": 20}]})
        assert r.status_code == 201, r.text
        inv = r.json()
        cleanup["invoices"].append(inv["id"])
        assert inv["expected_paychecks"]["created"] == 1
        return inv

    def _entry(self, sa, iid, status="expected"):
        es = sa.get(f"{API}/fin/expected-paychecks", params={"resident_id": RID, "status": status}).json()["entries"]
        return [e for e in es if e["invoice_id"] == iid]

    def test_create_lock_post_no_double(self, sa, cleanup):
        inv = self._inv(sa, cleanup, "2025-10-01", "2025-10-07")
        es = self._entry(sa, inv["id"])
        assert len(es) == 1 and es[0]["amount"] == 150 and es[0]["status"] == "expected" and es[0]["vendor_name"] == "Avista Resorts"
        eid = es[0]["id"]
        assert sa.post(f"{API}/fin/expected-paychecks/{eid}/lock").status_code == 200
        assert sa.post(f"{API}/fin/expected-paychecks/{eid}/lock").status_code == 409
        assert sa.post(f"{API}/fin/expected-paychecks/{eid}/unlock").status_code == 200
        assert sa.post(f"{API}/fin/expected-paychecks/{eid}/lock").status_code == 200
        # ledger untouched before confirm
        assert _mongo().fin_transactions.count_documents({"resident_id": RID, "voided": {"$ne": True}, "reference_type": "fin_paychecks", "description": {"$regex": "2025-10-01→2025-10-07"}}) == 0
        pc = _new_paycheck(sa, cleanup, {"case_management": 0, "rent": 0, "checking": 150}, 150, employer="Avista Resorts", ps="2025-10-01", pe="2025-10-07")
        r = sa.post(f"{API}/fin/expected-paychecks/{eid}/posted", json={"paycheck_id": pc["id"], "amount": 150})
        assert r.status_code == 200, r.text
        assert sa.post(f"{API}/fin/expected-paychecks/{eid}/posted", json={"paycheck_id": pc["id"], "amount": 150}).status_code == 409
        assert sa.post(f"{API}/fin/expected-paychecks/{eid}/lock").status_code == 409
        assert self._entry(sa, inv["id"]) == []
        assert self._entry(sa, inv["id"], "posted")[0]["paycheck_id"] == pc["id"]
        fi = sa.get(f"{API}/fin/invoices/{inv['id']}/expected-paychecks").json()
        assert fi["posted"] == 1 and fi["total"] == 1

    def test_void_cancels(self, sa, cleanup):
        inv = self._inv(sa, cleanup, "2025-09-01", "2025-09-07")
        assert len(self._entry(sa, inv["id"])) == 1
        r = sa.patch(f"{API}/fin/invoices/{inv['id']}/void", json={"void_reason": "TEST void iteration 213"})
        assert r.status_code == 200, r.text
        assert self._entry(sa, inv["id"]) == []
        c = self._entry(sa, inv["id"], "cancelled")
        assert len(c) == 1 and c[0]["status"] == "cancelled"
        eid = c[0]["id"]
        assert sa.post(f"{API}/fin/expected-paychecks/{eid}/lock").status_code == 409

    def test_partner_forbidden(self, partner):
        assert partner.get(f"{API}/fin/expected-paychecks", params={"resident_id": RID}).status_code == 403


# Desk partners tile
class TestDeskPartners:
    def test_active_partners(self, sa):
        r = sa.get(f"{API}/desk/pulse/partners")
        assert r.status_code == 200
        n = _mongo().par_partners.count_documents({"status": "active"})
        assert r.json()["tiles"]["active_partners"]["value"] == n == 2
