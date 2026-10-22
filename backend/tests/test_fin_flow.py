# Finance flow report (iteration 174): months, overview, categories, txn detail, fixes (void/fix/move), attention, review, reports pdf/csv
import os
import uuid
from datetime import date, datetime, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
MONTH = "2026-09"
CUR = date.today().strftime("%Y-%m")
CATS = ["paychecks", "fees", "savings", "loans", "penalties", "accounts", "payouts", "archive"]


def _sign(identifier, pin, group):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin, "group": group})
    assert r.status_code == 200, r.text
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810", "staff")


@pytest.fixture(scope="module")
def partner():
    return _sign("qa.partner@theexchangealliance.org", "123456", "partner")


@pytest.fixture(scope="module")
def residents():
    ts = datetime.now(timezone.utc).isoformat()
    ids = []
    for ln in ("Flowtest", "Flowtest2"):
        rid = str(uuid.uuid4())
        db.re_residents.insert_one({"id": rid, "first_name": "QA", "last_name": ln, "email": None, "status": "active", "current_phase": "I",
                                    "intake_date": ts[:10], "housing": {}, "intake_status": "not_started", "created_at": ts, "updated_at": ts})
        ids.append(rid)
    yield ids
    db.fin_transactions.delete_many({"resident_id": {"$in": ids}})
    db.re_residents.delete_many({"id": {"$in": ids}})


def _post(sa, rid, amount=25.0, bucket="checking", direction="credit", typ="deposit"):
    r = sa.post(f"{BASE_URL}/api/fin/transactions", json={"resident_id": rid, "type": typ, "bucket": bucket, "amount": amount,
                                                          "direction": direction, "description": "TEST_flow row"})
    assert r.status_code == 201, r.text
    return r.json()


def _bal(sa, rid):
    r = sa.get(f"{BASE_URL}/api/fin/residents/{rid}/balances")
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("balances", d)


class TestAccess:
    @pytest.mark.parametrize("path", ["/api/fin/flow/months", f"/api/fin/flow?month={MONTH}", f"/api/fin/flow/attention?month={MONTH}",
                                      f"/api/fin/flow/category/savings?month={MONTH}"])
    def test_partner_403(self, partner, path):
        assert partner.get(f"{BASE_URL}{path}").status_code == 403

    def test_partner_review_403(self, partner):
        assert partner.post(f"{BASE_URL}/api/fin/flow/review", json={"key": "x"}).status_code == 403


class TestOverview:
    def test_months(self, sa):
        m = sa.get(f"{BASE_URL}/api/fin/flow/months").json()["months"]
        assert m[0] == "2026-05" and m[-1] == CUR, m

    def test_bad_month(self, sa):
        assert sa.get(f"{BASE_URL}/api/fin/flow?month=bad").status_code == 422
        assert sa.get(f"{BASE_URL}/api/fin/flow?month=2026-13").status_code == 422

    def test_overview_shape_and_category_sums(self, sa):
        d = sa.get(f"{BASE_URL}/api/fin/flow?month={MONTH}").json()
        for k in ("in", "out", "held", "loans_out", "held_by_bucket"):
            assert k in d["summary"]
        assert "in" in d["previous"] and isinstance(d["attention"], int)
        assert [c["key"] for c in d["categories"]] == CATS
        for c in d["categories"]:
            rows = sa.get(f"{BASE_URL}/api/fin/flow/category/{c['key']}?month={MONTH}").json()["transactions"]
            tin = round(sum(x["amount"] for x in rows if x["direction"] == "credit"), 2)
            tout = round(sum(x["amount"] for x in rows if x["direction"] == "debit"), 2)
            assert (tin, tout, len(rows)) == (c["in"], c["out"], c["count"]), c

    def test_unknown_category(self, sa):
        assert sa.get(f"{BASE_URL}/api/fin/flow/category/nope?month={MONTH}").status_code == 404

    def test_txn_detail_with_source(self, sa):
        rows = sa.get(f"{BASE_URL}/api/fin/flow/category/paychecks?month={MONTH}").json()["transactions"]
        ref = next((x for x in rows if x.get("reference_id")), None)
        if not ref:
            pytest.skip("no paycheck row with reference")
        d = sa.get(f"{BASE_URL}/api/fin/flow/txn/{ref['id']}").json()
        for k in ("transaction", "source", "related", "can_fix", "types", "buckets"):
            assert k in d
        print("source:", d["source"] and d["source"].get("collection"))

    def test_txn_404(self, sa):
        assert sa.get(f"{BASE_URL}/api/fin/flow/txn/nope").status_code == 404


class TestFixes:
    def test_void(self, sa, residents):
        rid = residents[0]
        t = _post(sa, rid, 40)
        assert _bal(sa, rid)["checking"] == 40
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "x"}).status_code == 422
        r = sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "TEST void"})
        assert r.status_code == 200, r.text
        rev = r.json()["reversal"]
        assert rev["type"] == "correction" and rev["void_of"] == t["id"] and rev["direction"] == "debit"
        d = sa.get(f"{BASE_URL}/api/fin/flow/txn/{t['id']}").json()
        assert d["transaction"]["voided"] is True and d["can_fix"] is False
        assert any(x["id"] == rev["id"] for x in d["related"])
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "TEST again"}).status_code == 409
        assert _bal(sa, rid)["checking"] == 0

    def test_fix(self, sa, residents):
        rid = residents[0]
        t = _post(sa, rid, 30)
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/fix", json={"reason": "TEST same", "amount": 30}).status_code == 422
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/fix", json={"reason": "TEST neg", "amount": -5}).status_code == 422
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/fix", json={"reason": "TEST bad", "bucket": "nope"}).status_code == 422
        r = sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/fix", json={"reason": "TEST fix", "amount": 12.5, "bucket": "savings"})
        assert r.status_code == 200, r.text
        new = r.json()["replacement"]
        assert new["corrected_from"] == t["id"] and new["amount"] == 12.5 and new["bucket"] == "savings"
        b = _bal(sa, rid)
        assert b["checking"] == 0 and b["savings"] == 12.5, b
        sa.post(f"{BASE_URL}/api/fin/flow/txn/{new['id']}/void", json={"reason": "TEST cleanup"})
        assert _bal(sa, rid)["savings"] == 0

    def test_fix_type(self, sa, residents):
        rid = residents[0]
        t = _post(sa, rid, 10)
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/fix", json={"reason": "TEST t", "type": "correction"}).status_code == 422
        r = sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/fix", json={"reason": "TEST t", "type": "adjustment"})
        print("fix type adjustment ->", r.status_code, r.text[:200])
        if r.status_code == 200:
            sa.post(f"{BASE_URL}/api/fin/flow/txn/{r.json()['replacement']['id']}/void", json={"reason": "TEST cleanup"})
        else:
            sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "TEST cleanup"})
        assert _bal(sa, rid)["checking"] == 0

    def test_move(self, sa, residents):
        a, b = residents
        t = _post(sa, a, 20)
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/move", json={"reason": "TEST mv", "resident_id": a}).status_code == 422
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/move", json={"reason": "TEST mv", "resident_id": "nope"}).status_code == 404
        r = sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/move", json={"reason": "TEST mv", "resident_id": b})
        assert r.status_code == 200, r.text
        new = r.json()["replacement"]
        assert new["resident_id"] == b and new["moved_from"] == t["id"]
        assert _bal(sa, a)["checking"] == 0 and _bal(sa, b)["checking"] == 20
        sa.post(f"{BASE_URL}/api/fin/flow/txn/{new['id']}/void", json={"reason": "TEST cleanup"})
        assert _bal(sa, b)["checking"] == 0

    def test_mirror_409(self, sa, residents):
        t = _post(sa, residents[0], 5)
        db.fin_transactions.update_one({"id": t["id"]}, {"$set": {"excluded_from_balance": True}})
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "TEST mirror"}).status_code == 409
        assert sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/fix", json={"reason": "TEST mirror", "amount": 3}).status_code == 409

    def test_partner_cannot_fix(self, partner, sa, residents):
        t = _post(sa, residents[0], 7)
        assert partner.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "TEST p"}).status_code == 403
        sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "TEST cleanup"})

    def test_duplicate_flag_current_month(self, sa, residents):
        rid = residents[1]
        t1, t2 = _post(sa, rid, 9.99), _post(sa, rid, 9.99)
        items = sa.get(f"{BASE_URL}/api/fin/flow/attention?month={CUR}").json()["items"]
        assert any(x["kind"] == "duplicate" and set(x["txn_ids"]) == {t1["id"], t2["id"]} for x in items)
        for t in (t1, t2):
            sa.post(f"{BASE_URL}/api/fin/flow/txn/{t['id']}/void", json={"reason": "TEST cleanup"})
        items = sa.get(f"{BASE_URL}/api/fin/flow/attention?month={CUR}").json()["items"]
        assert not any(x["kind"] == "duplicate" and t1["id"] in x["txn_ids"] for x in items)


class TestAttention:
    def test_attention_and_review(self, sa):
        items = sa.get(f"{BASE_URL}/api/fin/flow/attention?month={MONTH}").json()["items"]
        kinds = {}
        for x in items:
            kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
            assert x["key"] and x["title"]
            assert x.get("txn_ids") or x.get("source") or x["kind"] == "negative"
        print("attention kinds:", kinds)
        ov = sa.get(f"{BASE_URL}/api/fin/flow?month={MONTH}").json()
        assert ov["attention"] == len(items)
        if not items:
            pytest.skip("no items")
        key = items[-1]["key"]
        try:
            assert sa.post(f"{BASE_URL}/api/fin/flow/review", json={"key": key, "note": "TEST"}).status_code == 200
            after = sa.get(f"{BASE_URL}/api/fin/flow/attention?month={MONTH}").json()["items"]
            assert key not in [x["key"] for x in after] and len(after) == len(items) - 1
        finally:
            db.fin_flow_reviews.delete_one({"key": key})
        assert len(sa.get(f"{BASE_URL}/api/fin/flow/attention?month={MONTH}").json()["items"]) == len(items)


class TestReports:
    P = {"date_from": "2026-09-01", "date_to": "2026-09-30"}

    def test_category_report(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/reports/category", params={**self.P, "category": "savings"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert isinstance(d["rows"], list) and "in" in d["totals"]
        assert sa.get(f"{BASE_URL}/api/fin/reports/category", params=self.P).status_code == 422

    @pytest.mark.parametrize("name,extra", [("period_summary", {}), ("category", {"category": "savings"}), ("staff_payroll", {}), ("resident_ledger", "RID")])
    def test_pdf(self, sa, name, extra):
        if extra == "RID":
            rows = sa.get(f"{BASE_URL}/api/fin/flow/category/savings?month={MONTH}").json()["transactions"]
            extra = {"resident_id": rows[0]["resident_id"]} if rows else {}
        r = sa.get(f"{BASE_URL}/api/fin/reports/{name}/pdf", params={**self.P, **extra})
        assert r.status_code == 200, r.text[:300]
        assert r.headers["content-type"].startswith("application/pdf") and r.content[:4] == b"%PDF"

    def test_csv(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/reports/category/csv", params={**self.P, "category": "savings"})
        assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
        assert r.text.splitlines()[0].startswith("Date,Resident")

    def test_pdf_partner_403(self, partner):
        assert partner.get(f"{BASE_URL}/api/fin/reports/period_summary/pdf", params=self.P).status_code == 403
