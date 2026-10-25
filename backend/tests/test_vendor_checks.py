# Vendor checks (paychecks Received vs Waiting on vendor) — flow Money in / waiting, record/reverse, 409 race, RBAC, reports, dues
import os
import concurrent.futures as cf
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
RID = "test-video-qa-0001"
EMP = "QA Vendor Co"
CHECK_DATE = "2026-10-24"
STATE = {"paychecks": [], "checks": []}


def _tok(ident, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": ident, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture(scope="module")
def sa():
    return _tok("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return _tok("qa.partner@theexchangealliance.org", "123456")


def flow(h, m="2026-10"):
    r = requests.get(f"{BASE}/fin/flow?month={m}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def bal(h):
    return requests.get(f"{BASE}/fin/residents/{RID}/balances", headers=h).json()["balances"]


def mk_paycheck(h):
    r = requests.post(f"{BASE}/fin/paychecks", headers=h, json={
        "resident_id": RID, "pay_period_start": "2026-10-12", "pay_period_end": "2026-10-18", "employer": EMP,
        "gross_amount": 300, "split": {"case_management": 125, "rent": 175}, "notes": "TEST_vendor qa"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["vendor_status"] == "waiting" and d["vendor_check_id"] is None
    STATE["paychecks"].append(d["id"])
    v = requests.patch(f"{BASE}/fin/paychecks/{d['id']}/verify", headers=h)
    assert v.status_code == 200, v.text
    assert v.json()["status"] == "verified" and v.json()["vendor_status"] == "waiting"
    return d["id"]


def record(h, amount, ids, **kw):
    return requests.post(f"{BASE}/fin/vendor-checks", headers=h, json={"amount": amount, "check_date": CHECK_DATE, "employer": EMP,
                                                                       "check_number": "TEST-1", "paycheck_ids": ids, **kw})


class TestVendorChecks:
    def test_01_baseline_and_create_waiting(self, sa):
        b = flow(sa)
        STATE["base_in"], STATE["base_wait"] = b["summary"]["in"], b["waiting"]
        print("baseline", STATE["base_in"], STATE["base_wait"])
        STATE["bal0"] = bal(sa)
        a, c = mk_paycheck(sa), mk_paycheck(sa)
        STATE["a"], STATE["c"] = a, c
        f = flow(sa)
        assert f["summary"]["in"] == STATE["base_in"]
        assert round(f["waiting"]["amount"] - STATE["base_wait"]["amount"], 2) == 600
        assert f["waiting"]["count"] == STATE["base_wait"]["count"] + 2
        w = requests.get(f"{BASE}/fin/vendor-checks/waiting", headers=sa, params={"employer": EMP.lower()}).json()
        ids = {x["id"] for x in w["rows"]}
        assert a in ids and c in ids and all(x["employer"].lower() == EMP.lower() for x in w["rows"])
        STATE["bal1"] = bal(sa)  # after verify (ledger posted), before vendor check

    def test_02_mismatch_and_note_rules(self, sa):
        ids = [STATE["a"], STATE["c"]]
        r = record(sa, 599.99, ids)
        assert r.status_code == 422 and "match" in r.json()["detail"]
        r = record(sa, 610, ids, with_difference=True, note="ab 12")
        assert r.status_code == 422
        r = requests.post(f"{BASE}/fin/vendor-checks", headers=sa, json={"amount": 600, "check_date": "2099-01-01", "employer": EMP, "paycheck_ids": ids})
        assert r.status_code == 422

    def test_03_concurrent_double_record(self, sa):
        ids = [STATE["a"], STATE["c"]]
        with cf.ThreadPoolExecutor(2) as ex:
            res = list(ex.map(lambda _: record(sa, 600, ids), range(2)))
        codes = sorted(r.status_code for r in res)
        print("codes", codes, [r.text[:120] for r in res])
        ok = [r for r in res if r.status_code == 200]
        for r in ok:
            STATE["checks"].append(r.json()["id"])
        assert codes == [200, 409]
        STATE["chk"] = ok[0].json()["id"]
        f = flow(sa)
        assert round(f["summary"]["in"] - STATE["base_in"], 2) == 600
        assert f["waiting"] == STATE["base_wait"]
        assert bal(sa) == STATE["bal1"]  # no ledger posting
        r = record(sa, 600, ids)
        assert r.status_code == 409

    def test_04_reports_and_dues(self, sa):
        r = requests.get(f"{BASE}/fin/reports/category_detail", headers=sa, params={"date_from": "2026-10-01", "date_to": "2026-10-31", "category": "paychecks"})
        if r.status_code == 404:
            lst = requests.get(f"{BASE}/fin/reports", headers=sa).json()["reports"]
            name = next(n for n in lst if "categ" in n)
            r = requests.get(f"{BASE}/fin/reports/{name}", headers=sa, params={"date_from": "2026-10-01", "date_to": "2026-10-31", "category": "paychecks"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert any(c.get("label") == "Vendor status" or c.get("key") == "status" for c in d["columns"])
        assert "Waiting on vendor" in d["totals"]["status"]
        print("cat totals", d["totals"])
        lst = requests.get(f"{BASE}/fin/reports", headers=sa).json()["reports"]
        ps = next(n for n in lst if "period" in n)
        p = requests.get(f"{BASE}/fin/reports/{ps}", headers=sa, params={"date_from": "2026-10-01", "date_to": "2026-10-31"}).json()
        line = [x for x in p["rows"] if str(x.get("type", "")).startswith("Waiting on vendor")]
        assert line and line[0]["inflow"] == STATE["base_wait"]["amount"]

    def test_05_rbac(self, partner, sa):
        assert requests.get(f"{BASE}/fin/vendor-checks/waiting", headers=partner).status_code == 403
        assert requests.get(f"{BASE}/fin/vendor-checks", headers=partner).status_code == 403
        assert record(partner, 300, [STATE["a"]]).status_code == 403
        r = requests.post(f"{BASE}/fin/vendor-checks/{STATE['chk']}/reverse", headers=partner, json={"reason": "partner try"})
        assert r.status_code == 403
        assert requests.get(f"{BASE}/fin/vendor-checks").status_code == 401

    def test_06_reverse(self, sa):
        r = requests.post(f"{BASE}/fin/vendor-checks/{STATE['chk']}/reverse", headers=sa, json={"reason": "ab 1"})
        assert r.status_code == 422
        r = requests.post(f"{BASE}/fin/vendor-checks/{STATE['chk']}/reverse", headers=sa, json={"reason": "QA cleanup reverse"})
        assert r.status_code == 200 and r.json()["returned_to_waiting"] == 2
        f = flow(sa)
        assert f["summary"]["in"] == STATE["base_in"]
        assert round(f["waiting"]["amount"] - STATE["base_wait"]["amount"], 2) == 600
        r = requests.post(f"{BASE}/fin/vendor-checks/{STATE['chk']}/reverse", headers=sa, json={"reason": "QA again reverse"})
        assert r.status_code == 409

    def test_07_partial_and_variance(self, sa):
        r = record(sa, 300, [STATE["a"]])
        assert r.status_code == 200, r.text
        STATE["checks"].append(r.json()["id"])
        f = flow(sa)
        assert round(f["summary"]["in"] - STATE["base_in"], 2) == 300
        assert round(f["waiting"]["amount"] - STATE["base_wait"]["amount"], 2) == 300
        r = record(sa, 310, [STATE["c"]], with_difference=True, note="Bonus from employer")
        assert r.status_code == 200, r.text
        assert r.json()["variance"] == 10.0
        STATE["checks"].append(r.json()["id"])
        att = requests.get(f"{BASE}/fin/flow/attention?month=2026-10", headers=sa).json()
        items = att.get("items", att) if isinstance(att, dict) else att
        assert any(i.get("key") == f"vc:{r.json()['id']}" and i["kind"] == "vendor_variance" for i in items)
        f2 = flow(sa)
        print("in after variance check", f2["summary"]["in"] - STATE["base_in"])
        dues = requests.get(f"{BASE}/fin/flow/dues/{RID}?month=2026-10", headers=sa)
        print("dues", dues.status_code)

    def test_99_cleanup(self, sa):
        for cid in STATE["checks"]:
            requests.post(f"{BASE}/fin/vendor-checks/{cid}/reverse", headers=sa, json={"reason": "QA cleanup reverse"})
        for pid in STATE["paychecks"]:
            r = requests.post(f"{BASE}/fin/paychecks/{pid}/void-posted", headers=sa, json={"notes": "QA cleanup"})
            print("void", pid, r.status_code)
        f = flow(sa)
        assert f["summary"]["in"] == STATE["base_in"]
        assert f["waiting"] == STATE["base_wait"]
        assert bal(sa) == STATE["bal0"]
