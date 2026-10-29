# TEA Organization Ledger v2 — Month/All-Time, self-pay rows, archived excluded, landlord payables, rent/CM adjust (SA only)
import os
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
URL = f"{BASE_URL}/api/fin/org-ledger"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CREATED_KEYS = set()


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    yield s
    # cleanup: remove adj docs created by this run (values were reverted via API first)
    pre = getattr(sa, "_pre", None)
    for k in CREATED_KEYS:
        db.fin_org_ledger_adj.delete_one({"key": k})


def _rows(d):
    return [x for w in d["weeks"] for x in w["residents"]]


def _find(sa, key, month="all"):
    return next((x for x in _rows(sa.get(URL, params={"month": month}).json()) if x["key"] == key), None)


def _check(d):
    t = d["totals"]
    for k in ("invoiced", "received", "distributed"):
        assert abs(t[k] - sum(w[k] for w in d["weeks"])) < 0.05, k
    assert abs(t["held"] - (t["received"] - t["distributed"])) < 0.02
    L = d["landlord"]
    assert set(L) >= {"rent_owed", "paid", "outstanding"}
    assert abs(L["outstanding"] - (L["rent_owed"] - L["paid"])) < 0.02
    arch = {r["id"] for r in db.re_residents.find({"status": "archived"}, {"id": 1})}
    for w in d["weeks"]:
        assert abs(w["net"] - (w["received"] - w["distributed"])) < 0.02
        for r in w["residents"]:
            assert r["resident_id"] not in arch, r["key"]
            assert r["kind"] in ("invoice", "self_pay") and r["status"] in ("received", "waiting", "self_pay")
            for k in ("key", "rent", "case_management", "distributed", "has_paycheck", "paycheck_ids", "adjusted"):
                assert k in r
            if r["kind"] == "self_pay":
                assert r["status"] == "self_pay" and r["has_paycheck"] and r["paycheck_ids"]
                if not r["adjusted"]:
                    assert (r["rent"], r["case_management"]) == (175, 125)
            elif r["status"] == "received" and not r["has_paycheck"] and not r["adjusted"]:
                assert (r["rent"], r["case_management"]) == (175, 125), r["key"]


def test_all_time_shape_and_math(sa):
    d = sa.get(URL, params={"month": "all"}).json()
    assert d["month"] == "all"
    for k in ("month", "months", "totals", "weeks", "landlord"):
        assert k in d
    _check(d)
    print("ALL", d["totals"], d["landlord"])


def test_each_month_math(sa):
    d = sa.get(URL).json()
    tot = {"invoiced": 0, "received": 0, "distributed": 0, "rent_owed": 0}
    for m in d["months"]:
        x = sa.get(URL, params={"month": m}).json()
        _check(x)
        for k in ("invoiced", "received", "distributed"):
            tot[k] += x["totals"][k]
        tot["rent_owed"] += x["landlord"]["rent_owed"]
    a = sa.get(URL, params={"month": "all"}).json()
    for k in ("invoiced", "received", "distributed"):
        assert abs(tot[k] - a["totals"][k]) < 0.5, k
    assert abs(tot["rent_owed"] - a["landlord"]["rent_owed"]) < 0.5


def test_self_pay_not_linked_to_invoice(sa):
    for r in _rows(sa.get(URL, params={"month": "all"}).json()):
        if r["kind"] == "self_pay":
            p = db.fin_paychecks.find_one({"id": r["paycheck_ids"][0]}, {"_id": 0})
            assert p["status"] == "verified" and not p.get("invoice_id")


def test_negative_distributed_self_pay(sa):
    neg = [(r["name"], r["gross"], r["distributed"]) for r in _rows(sa.get(URL, params={"month": "all"}).json()) if r["distributed"] < 0]
    print("NEGATIVE distributed rows:", len(neg), neg[:5])


def test_adjust_validation(sa):
    assert requests.post(f"{URL}/adjust", json={"key": "x", "rent": 1, "reason": "x"}).status_code in (401, 403)
    assert sa.post(f"{URL}/adjust", json={"key": "nope:1", "rent": 1, "reason": "t"}).status_code == 404
    r = next(x for x in _rows(sa.get(URL, params={"month": "all"}).json()) if x["kind"] == "invoice" and not x["has_paycheck"])
    assert sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": 10, "reason": "  "}).status_code in (400, 422)
    assert sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": r["rent"], "reason": "t"}).status_code == 422
    assert sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": -5, "reason": "t"}).status_code == 422


def test_adjust_no_paycheck_row(sa):
    r = next(x for x in _rows(sa.get(URL, params={"month": "all"}).json()) if x["kind"] == "invoice" and x["status"] == "received" and not x["has_paycheck"] and not x["adjusted"])
    before = sa.get(URL, params={"month": "all"}).json()["landlord"]["rent_owed"]
    CREATED_KEYS.add(r["key"])
    res = sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": 170, "reason": "TEST rent short"})
    assert res.status_code == 200, res.text
    j = res.json()
    assert j["paycheck_changed"] is False and "No paycheck yet" in j["note"]
    x = _find(sa, r["key"])
    assert x["rent"] == 170 and x["adjusted"] is True and x["case_management"] == 125
    after = sa.get(URL, params={"month": "all"}).json()["landlord"]["rent_owed"]
    assert abs((before - after) - 5) < 0.02, (before, after)
    rv = sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": 175, "reason": "test revert"})
    assert rv.status_code == 200
    assert _find(sa, r["key"])["rent"] == 175


def test_adjust_paycheck_row(sa):
    rows = _rows(sa.get(URL, params={"month": "all"}).json())
    r = next(x for x in rows if x["kind"] == "invoice" and x["has_paycheck"] and len(x["paycheck_ids"]) == 1 and not x["adjusted"]
             and (db.fin_paychecks.find_one({"id": x["paycheck_ids"][0]})["split"].get("checking") or 0) > 20 and x["case_management"] >= 10)
    pid = r["paycheck_ids"][0]
    p0 = sa.get(f"{BASE_URL}/api/fin/paychecks/{pid}")
    assert p0.status_code == 200, p0.text
    sp0 = (p0.json().get("paycheck") or p0.json())["split"]
    CREATED_KEYS.add(r["key"])
    n_tx = db.fin_transactions.count_documents({"reference_id": pid, "reference_type": "paycheck_correction"})
    new_cm = round(r["case_management"] - 5, 2)
    res = sa.post(f"{URL}/adjust", json={"key": r["key"], "case_management": new_cm, "reason": "TEST cm"})
    assert res.status_code == 200, res.text
    assert res.json()["paycheck_changed"] is True
    sp1 = (sa.get(f"{BASE_URL}/api/fin/paychecks/{pid}").json().get("paycheck") or {}) or sa.get(f"{BASE_URL}/api/fin/paychecks/{pid}").json()
    sp1 = sp1["split"]
    assert sp1["case_management"] == new_cm and abs(sp1["checking"] - (sp0["checking"] + 5)) < 0.01 and sp1["rent"] == sp0["rent"]
    assert db.fin_transactions.count_documents({"reference_id": pid, "reference_type": "paycheck_correction"}) >= n_tx + 2
    x = _find(sa, r["key"])
    assert x["case_management"] == new_cm and abs(x["distributed"] - (r["distributed"] + 5)) < 0.01
    # increase beyond cash in hand -> 422
    big = round(r["rent"] + sp1["checking"] + 1, 2)
    e = sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": big, "reason": "TEST big"})
    assert e.status_code == 422, e.text
    # revert
    rv = sa.post(f"{URL}/adjust", json={"key": r["key"], "case_management": r["case_management"], "reason": "test revert"})
    assert rv.status_code == 200, rv.text
    sp2 = sa.get(f"{BASE_URL}/api/fin/paychecks/{pid}").json()
    sp2 = (sp2.get("paycheck") or sp2)["split"]
    assert {k: round(float(v or 0), 2) for k, v in sp2.items()} == {k: round(float(v or 0), 2) for k, v in sp0.items()}


def test_self_pay_low_gross_edit_lower_rent(sa):
    """Self-pay row with real split 0/0 and gross < 300: lowering rent should be possible (reduce, not increase)."""
    rows = _rows(sa.get(URL, params={"month": "all"}).json())
    r = next((x for x in rows if x["kind"] == "self_pay" and x["gross"] < 125 and not x["adjusted"]), None)
    if not r:
        pytest.skip("no candidate")
    res = sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": 0, "reason": "TEST lower"})
    print("self-pay lower rent ->", res.status_code, res.text[:200])
    if res.status_code == 200:
        CREATED_KEYS.add(r["key"])
        sa.post(f"{URL}/adjust", json={"key": r["key"], "rent": 175, "reason": "test revert"})
    assert res.status_code == 200, f"Can't lower rent on self-pay row {r['key']} (gross {r['gross']}): {res.text}"
