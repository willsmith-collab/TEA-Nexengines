# Finance Report 'Check against sources' (GET /api/fin/flow/source-check) — read-only diagnostic tests
import os
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
URL = f"{BASE_URL}/api/fin/flow/source-check"


def _login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {ident}: {r.status_code} {r.text[:200]}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def db():
    c = MongoClient(os.environ["MONGO_URL"])
    return c[os.environ["DB_NAME"]]


@pytest.fixture(scope="module")
def oct_rent(sa):
    r = sa.get(URL, params={"tab": "rent", "month": "2026-10"}, timeout=120)
    assert r.status_code == 200, r.text[:300]
    return r.json()


# October rent numbers
class TestOctoberRent:
    def test_headline(self, oct_rent):
        h = oct_rent["numbers"]["headline"]
        assert h["available"] is True and h["amount"] == 12515.87

    def test_ledger_zero(self, oct_rent):
        led = oct_rent["numbers"]["ledger"]
        assert led["amount"] == 0 and led["in"] == 0 and led["out"] == 0 and led["count"] == 0

    def test_statement_unlocked(self, oct_rent):
        st = oct_rent["numbers"]["statement"]
        assert st["available"] and st["amount"] == 12515.87
        assert st["locked"] is False and st["warning"].startswith("Not locked")

    def test_invoice_partial(self, oct_rent):
        ir = oct_rent["numbers"]["invoice_report"]
        assert ir["available"] is True
        assert ir.get("complete") is False and "only covers" in ir.get("warning", "")
        print("invoice_report amount", ir["amount"], ir["warning"])

    def test_verdict(self, oct_rent):
        v = oct_rent["verdict"]
        print("verdict", v)
        assert "Headline matches the statement" in v["text"]
        assert "missing entries" in v["text"]
        assert "Not confirmed" in v["text"] and v["state"].endswith("_unconfirmed")

    def test_reasons(self, oct_rent):
        keys = [x["key"] for x in oct_rent["reasons"]]
        assert keys == ["timezone", "bucket", "flags", "voided", "residents", "other_month"]
        for x in oct_rent["reasons"]:
            assert x["answer"] in ("Yes", "No", "Not checked")

    def test_entries_shape(self, oct_rent):
        e = oct_rent["numbers"]["headline"]["entries"]
        assert e["shown"] <= 200 and e["count"] >= e["shown"]
        assert len(e["rows"]) == e["shown"]
        if e["rows"]:
            assert {"date", "resident", "bucket", "amount", "type", "source_id"} <= set(e["rows"][0])


# Other periods / tabs
class TestPeriodsTabs:
    def test_september_differs(self, sa, oct_rent):
        r = sa.get(URL, params={"tab": "rent", "month": "2026-09"}, timeout=120)
        assert r.status_code == 200
        d = r.json()
        print("sept", d["numbers"]["headline"].get("amount"), d["numbers"]["statement"].get("amount"), d["numbers"]["statement"].get("locked"), d["verdict"])
        assert d["numbers"]["headline"]["amount"] == 11836.13
        assert d["numbers"]["statement"]["locked"] is True
        assert d["numbers"]["statement"]["amount"] == 11836.13
        assert d["verdict"]["text"] != oct_rent["verdict"]["text"]
        assert "Headline matches the statement" in d["verdict"]["text"]

    def test_april_not_available(self, sa):
        r = sa.get(URL, params={"tab": "rent", "month": "2026-04"}, timeout=120)
        assert r.status_code == 200
        n = r.json()["numbers"]
        print("april", n["statement"], {k: v for k, v in n["invoice_report"].items() if k != "entries"})
        assert n["statement"]["available"] is False and "amount" not in n["statement"]
        assert n["statement"]["reason"] == "No monthly statement read yet for Apr 2026"
        assert n["invoice_report"]["available"] is False and "amount" not in n["invoice_report"]

    @pytest.mark.parametrize("params", [{"tab": "cm", "month": "2026-10"}, {"tab": "cash", "month": "2026-10"},
                                        {"tab": "overhead", "month": "2026-10"}, {"tab": "rent", "week": "2026-10-16"},
                                        {"tab": "rent", "month": "all"}])
    def test_other_tabs(self, sa, params):
        r = sa.get(URL, params=params, timeout=180)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert set(d["numbers"]) == {"headline", "ledger", "statement", "invoice_report"}
        for k, n in d["numbers"].items():
            if not n["available"]:
                assert "amount" not in n and n["reason"]
        if params["tab"] in ("cash", "overhead"):
            assert d["numbers"]["headline"]["available"] is False
        print(params, {k: n.get("amount", "NA") for k, n in d["numbers"].items()}, d["verdict"]["state"])

    def test_invalid_tab(self, sa):
        r = sa.get(URL, params={"tab": "bogus", "month": "2026-10"}, timeout=30)
        assert r.status_code == 422


# Auth
class TestAuth:
    def test_partner_forbidden(self):
        p = _login("qa.partner@theexchangealliance.org", "123456")
        r = p.get(URL, params={"tab": "rent", "month": "2026-10"}, timeout=30)
        assert r.status_code == 403

    def test_unauth(self):
        r = requests.get(URL, params={"tab": "rent", "month": "2026-10"}, timeout=30)
        assert r.status_code in (401, 403)


# Read-only: ledger untouched, one audit line per run
class TestReadOnly:
    def test_no_ledger_change_audit_rows(self, sa, db):
        tx0 = db.fin_transactions.count_documents({})
        a0 = db.fin_audit_log.count_documents({"action": "finance_report_source_check"})
        for p in ({"tab": "rent", "month": "2026-10"}, {"tab": "cm", "month": "2026-09"}, {"tab": "cash", "month": "2026-10"}):
            assert sa.get(URL, params=p, timeout=120).status_code == 200
        assert db.fin_transactions.count_documents({}) == tx0
        assert db.fin_audit_log.count_documents({"action": "finance_report_source_check"}) == a0 + 3
        last = db.fin_audit_log.find_one({"action": "finance_report_source_check"}, {"_id": 0}, sort=[("at", -1)])
        assert last["params"]["tab"] == "cash" and last["params"]["from"] == "2026-10-01"
