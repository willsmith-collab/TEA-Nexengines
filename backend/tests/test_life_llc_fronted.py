# LIFE LLC margin card, Fronted by TEA card, invoice-is-source-of-truth cleanup (iteration 226)
import os
import re
from collections import Counter
from datetime import date

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


def _env(k):
    for ln in open("/app/backend/.env"):
        if ln.startswith(k + "="):
            return ln.split("=", 1)[1].strip().strip('"')


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers["Authorization"] = f"Bearer {tok}"
    return ss


@pytest.fixture(scope="module")
def db():
    return MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


def cats(s, **p):
    r = s.get(f"{BASE_URL}/api/fin/flow", params=p, timeout=120)
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    return d, {c["key"]: c for c in d["categories"]}


class TestOverview:
    def test_all_time(self, s):
        d, c = cats(s, month="all")
        print("life_llc", c["life_llc"], "fronted", c["fronted"], "summary", d["summary"]["in"], d["summary"]["out"])
        assert abs(c["life_llc"]["in"] - 11964.93) < 0.02
        assert abs(c["life_llc"]["out"] - 3341.18) < 0.02
        assert abs(c["fronted"]["in"] - 2131.84) < 1.0
        assert c["fronted"]["count"] == 25
        assert abs(d["summary"]["in"] - 159875.95) < 0.02
        assert abs(d["summary"]["out"] - 181577.76) < 0.02

    def test_oct(self, s):
        d, c = cats(s, month="2026-10")
        print("oct life", c["life_llc"], "fronted", c["fronted"])
        assert abs(c["fronted"]["in"] - 876.63) < 0.02 and c["fronted"]["count"] == 6
        assert abs(c["life_llc"]["in"] - 1526.56) < 0.02

    def test_week_differs(self, s):
        m = s.get(f"{BASE_URL}/api/fin/flow/months").json()
        wk = m["weeks"][-1]
        d, c = cats(s, month="2026-10", week=wk)
        print("week", wk, c["life_llc"], c["fronted"])
        assert d["kind"] == "week"


class TestLifeLLCRows:
    def test_aug_rows(self, s):
        r = s.get(f"{BASE_URL}/api/fin/flow/category/life_llc", params={"month": "2026-08"}, timeout=120)
        assert r.status_code == 200
        rows = r.json()["transactions"]
        print("aug rows", len(rows), Counter((x.get("type"), x.get("direction")) for x in rows))
        assert len(rows) == 72
        pat = re.compile(r"^LIFE LLC margin · invoice #\S+ · .+ · billed \$[\d,.]+ − pay \$[\d,.]+$")
        for x in rows:
            if x["direction"] == "credit":
                assert x["type"] == "life_llc_margin", x
                assert pat.match(x["description"]), x["description"]
                assert x["resident_name"] and x["resident_name"] not in ("—", "LIFE LLC")
            else:
                assert x.get("ledger_bucket") == "life_llc" and x.get("from_statement"), x  # statement spend lines with from_to 'LIFE LLC'

    def test_aug_card_matches_rows(self, s):
        _, c = cats(s, month="2026-08")
        rows = s.get(f"{BASE_URL}/api/fin/flow/category/life_llc", params={"month": "2026-08"}, timeout=120).json()["transactions"]
        cin = sum(x["amount"] for x in rows if x["direction"] == "credit")
        cout = sum(x["amount"] for x in rows if x["direction"] == "debit")
        print("card", c["life_llc"], "rows", cin, cout)
        assert abs(cin - c["life_llc"]["in"]) < 0.02 and abs(cout - c["life_llc"]["out"]) < 0.02
        assert c["life_llc"]["count"] == len(rows)

    def test_margins_match_lines(self, db):
        rows = list(db.fin_transactions.find({"type": "life_llc_margin", "voided": {"$ne": True}, "void_of": None}, {"_id": 0}))
        refs = Counter(x["reference_id"] for x in rows)
        assert max(refs.values()) == 1, "duplicate margin rows per line"
        lines = {l["id"]: l for l in db.fin_invoice_lines.find({"id": {"$in": list(refs)}}, {"_id": 0})}
        bad = 0
        for x in rows:
            ln = lines.get(x["reference_id"])
            assert ln, x
            exp = ln.get("agency_overhead") if ln.get("agency_overhead") is not None else (ln.get("line_total") or 0) - (ln.get("line_pay") or 0)
            if abs(exp - x["amount"]) > 0.01:
                bad += 1
            assert x["effective_date"] >= "2026-05-01"
        assert bad == 0
        print("margin rows", len(rows), round(sum(x["amount"] for x in rows), 2))


class TestFronted:
    def test_rows(self, s):
        r = s.get(f"{BASE_URL}/api/fin/flow/category/fronted", params={"month": "all"}, timeout=120)
        assert r.status_code == 200
        rows = r.json()["transactions"]
        print("fronted rows", len(rows), Counter(x.get("pay_status_label") for x in rows))
        assert len(rows) == 25
        for x in rows:
            assert x["pay_status"] == "waiting"
            assert x["type_label"].startswith("Fronted ·")
        assert all(re.match(r"^Invoice #\S+ waiting · ", x["pay_status_label"]) for x in rows)

    def test_oct_rows_match_card(self, s):
        rows = s.get(f"{BASE_URL}/api/fin/flow/category/fronted", params={"month": "2026-10"}, timeout=120).json()["transactions"]
        assert len(rows) == 6 and abs(sum(x["amount"] for x in rows) - 876.63) < 0.02


class TestInvoiceTruth:
    def test_no_self_paychecks_overlap(self, db):
        invs = {i["id"]: i for i in db.fin_invoices.find({"flow": "receivable", "status": {"$ne": "voided"}, "voided": {"$ne": True}}, {"_id": 0})}
        weeks = {}
        for ln in db.fin_invoice_lines.find({"invoice_id": {"$in": list(invs)}, "resident_id": {"$ne": None}}, {"_id": 0}):
            i = invs[ln["invoice_id"]]
            e = str(i.get("period_end") or i.get("invoice_date") or "")[:10]
            if e:
                weeks.setdefault(ln["resident_id"], []).append(date.fromisoformat(e))
        hits = []
        for p in db.fin_paychecks.find({"archived": {"$ne": True}, "invoice_id": {"$in": [None, ""]},
                                        "employer": {"$regex": "self-reported|self reported|resident portal", "$options": "i"}}, {"_id": 0}):
            try:
                d = date.fromisoformat(str(p.get("pay_period_end"))[:10])
            except ValueError:
                continue
            if any(abs((e - d).days) <= 3 for e in weeks.get(p["resident_id"], [])):
                hits.append(p["id"])
        print("overlaps", hits)
        assert hits == []

    def test_audit(self, db):
        a = list(db.fin_audit_log.find({"action": "invoice_truth"}, {"_id": 0, "paychecks": 0, "statement_lines": 0}))
        print(a)
        assert any(x.get("paychecks_deleted") == 7 and x.get("statement_groups_removed") == 22 for x in a)

    def test_deleted_paychecks_gone_and_reversed(self, db):
        a = db.fin_audit_log.find_one({"action": "invoice_truth", "paychecks_deleted": 7}, {"_id": 0})
        ids = [p["paycheck_id"] for p in a["paychecks"]]
        live = db.fin_paychecks.count_documents({"id": {"$in": ids}, "archived": {"$ne": True}})
        led = list(db.fin_transactions.find({"reference_id": {"$in": ids}, "voided": {"$ne": True}, "void_of": None}, {"_id": 0, "id": 1, "type": 1, "amount": 1}))
        # rows with a reversal pointing at them are fine
        rev = set(db.fin_transactions.distinct("void_of", {"void_of": {"$in": [x["id"] for x in led]}}))
        unreversed = [x for x in led if x["id"] not in rev]
        print("live pcs", live, "unreversed", unreversed[:5])
        assert live == 0
        assert unreversed == []

    def test_plan_empty(self):
        import asyncio
        import sys
        sys.path.insert(0, "/app/backend")
        from motor.motor_asyncio import AsyncIOMotorClient
        from finance_engine import invoice_truth

        async def go():
            return await invoice_truth.plan(AsyncIOMotorClient(_env("MONGO_URL"))[_env("DB_NAME")])
        p = asyncio.run(go())
        print("plan", len(p["paychecks"]), len(p["statement_lines"]))
        assert p["paychecks"] == [] and p["statement_lines"] == []


class TestRegression:
    @pytest.mark.parametrize("key", ["accounts", "fees", "paychecks", "spending", "rent", "payouts"])
    def test_categories(self, s, key):
        r = s.get(f"{BASE_URL}/api/fin/flow/category/{key}", params={"month": "2026-10"}, timeout=120)
        assert r.status_code == 200 and isinstance(r.json()["transactions"], list)

    def test_attention_no_false_life_llc_duplicates(self, s):
        # LIFE LLC margin rows have resident_id None, so different residents' margins with the same amount/day must not be flagged
        items = s.get(f"{BASE_URL}/api/fin/flow/attention", params={"month": "all"}, timeout=120).json()["items"]
        bad = [x["key"] for x in items if x.get("kind") == "duplicate" and "life_llc_margin" in x.get("title", "") + x.get("detail", "") + str(x)]
        print("false life_llc dup items", len(bad))
        assert bad == []

    def test_unknown(self, s):
        assert s.get(f"{BASE_URL}/api/fin/flow/category/nope", params={"month": "all"}).status_code == 404
