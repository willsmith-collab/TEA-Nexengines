"""Billing & Usage ledger endpoint tests (iteration 14).

Covers: POST /admin/billing/topup, POST /admin/billing/usage,
GET /admin/billing/summary, GET /admin/billing/entries,
DELETE /admin/billing/entries/{id}, GET /admin/billing/daily,
auth enforcement and mongo indexes.

NOTE: the ledger is a single global collection, so these tests are NOT
parallel-safe. Run them serially:
    pytest /app/backend/tests/test_billing.py -n 0
"""
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = f"{BASE_URL}/api"

MARKUP = 1.25
COST = 1.25


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def creds():
    p = Path("/app/memory/test_credentials.md")
    if not p.exists():
        pytest.skip("missing test_credentials.md")
    c = p.read_text()
    e = re.search(r'(?im)^\s*-\s*\*\*Email:\*\*\s*`([^`]+)`', c)
    pw = re.search(r'(?im)^\s*-\s*\*\*Password:\*\*\s*`([^`]+)`', c)
    if not e or not pw:
        pytest.skip("no creds parsed")
    return {"email": e.group(1), "password": pw.group(1)}


@pytest.fixture(scope="module")
def token(creds):
    r = requests.post(f"{API}/auth/login", json=creds, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"login failed {r.status_code}: {r.text[:300]}")
    t = r.json().get("token")
    if not t:
        pytest.fail("no token in login response")
    return t


@pytest.fixture(scope="module")
def client(token):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    return s


@pytest.fixture(scope="module")
def created_ids(client):
    ids = []
    yield ids
    for i in ids:
        client.delete(f"{API}/admin/billing/entries/{i}", timeout=30)


# ---------- auth enforcement ----------
class TestBillingAuth:
    @pytest.mark.parametrize("method,path,body", [
        ("post", "/admin/billing/topup", {"credits": 1}),
        ("post", "/admin/billing/usage", {"actual_credits": 1}),
        ("get", "/admin/billing/summary", None),
        ("get", "/admin/billing/entries", None),
        ("get", "/admin/billing/daily", None),
        ("delete", "/admin/billing/entries/xyz", None),
    ])
    def test_requires_auth(self, method, path, body):
        r = getattr(requests, method)(f"{API}{path}", json=body, timeout=30)
        assert r.status_code in (401, 403), f"{path} -> {r.status_code}"


# ---------- topup ----------
class TestTopup:
    def test_topup_explicit_cost(self, client, created_ids):
        r = client.post(f"{API}/admin/billing/topup",
                        json={"credits": 200, "cost_usd": 250, "note": "TEST_Feb top-up"}, timeout=30)
        assert r.status_code == 200, r.text
        e = r.json()["entry"]
        created_ids.append(e["id"])
        assert e["type"] == "topup"
        assert e["actual_credits"] == 200
        assert e["display_credits"] == 200  # topups NOT marked up
        assert e["cost_usd"] == 250
        assert e["note"] == "TEST_Feb top-up"
        assert isinstance(e["id"], str)
        # persistence
        g = client.get(f"{API}/admin/billing/entries?limit=200", timeout=30)
        assert g.status_code == 200
        assert any(x["id"] == e["id"] and x["cost_usd"] == 250 for x in g.json()["entries"])

    def test_topup_autocalc_cost(self, client, created_ids):
        r = client.post(f"{API}/admin/billing/topup", json={"credits": 200, "note": "TEST_autocalc"}, timeout=30)
        assert r.status_code == 200, r.text
        e = r.json()["entry"]
        created_ids.append(e["id"])
        assert e["cost_usd"] == pytest.approx(200 * COST)

    def test_topup_null_cost_autocalc(self, client, created_ids):
        r = client.post(f"{API}/admin/billing/topup",
                        json={"credits": 80, "cost_usd": None, "note": "TEST_nullcost"}, timeout=30)
        assert r.status_code == 200, r.text
        e = r.json()["entry"]
        created_ids.append(e["id"])
        assert e["cost_usd"] == pytest.approx(100.0)

    @pytest.mark.parametrize("credits", [0, -5])
    def test_topup_non_positive(self, client, credits):
        r = client.post(f"{API}/admin/billing/topup", json={"credits": credits}, timeout=30)
        assert r.status_code == 400, r.text
        assert "greater than zero" in r.json().get("detail", "")

    def test_topup_missing_field_422(self, client):
        r = client.post(f"{API}/admin/billing/topup", json={"note": "TEST_bad"}, timeout=30)
        assert r.status_code == 422


# ---------- usage ----------
class TestUsage:
    def test_usage_markup_math(self, client, created_ids):
        r = client.post(f"{API}/admin/billing/usage",
                        json={"actual_credits": 40, "note": "TEST_GPT test"}, timeout=30)
        assert r.status_code == 200, r.text
        e = r.json()["entry"]
        created_ids.append(e["id"])
        assert e["type"] == "usage"
        assert e["actual_credits"] == 40
        assert e["display_credits"] == pytest.approx(50.0)
        assert e["cost_usd"] == pytest.approx(62.5)

    def test_usage_compound_single_credit(self, client, created_ids):
        r = client.post(f"{API}/admin/billing/usage", json={"actual_credits": 1, "note": "TEST_one"}, timeout=30)
        assert r.status_code == 200, r.text
        e = r.json()["entry"]
        created_ids.append(e["id"])
        assert e["display_credits"] == pytest.approx(1.25)
        assert e["cost_usd"] == pytest.approx(1.5625)

    @pytest.mark.parametrize("credits", [0, -1])
    def test_usage_non_positive(self, client, credits):
        r = client.post(f"{API}/admin/billing/usage", json={"actual_credits": credits}, timeout=30)
        assert r.status_code == 400, r.text


# ---------- summary (delta based, DB may hold pre-existing rows) ----------
class TestSummary:
    def test_summary_delta_math(self, client):
        before = client.get(f"{API}/admin/billing/summary", timeout=30)
        assert before.status_code == 200, before.text
        b = before.json()
        for k in ["total_purchased_credits", "total_used_credits", "current_balance_credits",
                  "total_burn_usd", "total_paid_usd", "profit_margin_usd",
                  "actual_credits_used", "markup", "cost_per_credit_usd"]:
            assert k in b, f"missing {k}"
        assert b["markup"] == 1.25
        assert b["cost_per_credit_usd"] == 1.25

        ids = []
        t = client.post(f"{API}/admin/billing/topup",
                        json={"credits": 200, "cost_usd": 250, "note": "TEST_sum_topup"}, timeout=30)
        assert t.status_code == 200
        ids.append(t.json()["entry"]["id"])
        u = client.post(f"{API}/admin/billing/usage",
                        json={"actual_credits": 40, "note": "TEST_sum_usage"}, timeout=30)
        assert u.status_code == 200
        ids.append(u.json()["entry"]["id"])

        try:
            a = client.get(f"{API}/admin/billing/summary", timeout=30).json()
            entries = client.get(f"{API}/admin/billing/entries?limit=1000", timeout=30).json()["entries"]
            # Independently recompute expected aggregates from the ledger snapshot
            exp_purch = sum(e["display_credits"] for e in entries if e["type"] == "topup")
            exp_used = sum(e["display_credits"] for e in entries if e["type"] == "usage")
            exp_burn = sum(e["cost_usd"] for e in entries if e["type"] == "usage")
            exp_paid = sum(e["cost_usd"] for e in entries if e["type"] == "topup")
            exp_raw = sum(e["actual_credits"] for e in entries if e["type"] == "usage")

            assert a["total_purchased_credits"] == pytest.approx(exp_purch)
            assert a["total_used_credits"] == pytest.approx(exp_used)
            assert a["total_burn_usd"] == pytest.approx(exp_burn)
            assert a["total_paid_usd"] == pytest.approx(exp_paid)
            assert a["actual_credits_used"] == pytest.approx(exp_raw)
            # identities from the spec
            assert a["current_balance_credits"] == pytest.approx(
                a["total_purchased_credits"] - a["total_used_credits"])
            assert a["profit_margin_usd"] == pytest.approx(a["total_burn_usd"] - a["total_paid_usd"])
            assert a["total_used_credits"] == pytest.approx(a["actual_credits_used"] * MARKUP)
            assert a["total_burn_usd"] == pytest.approx(a["total_used_credits"] * COST)
            # our own contributions are reflected
            assert a["total_purchased_credits"] >= b["total_purchased_credits"] + 200 - 1e-6
            assert a["total_used_credits"] >= b["total_used_credits"] + 50 - 1e-6
        finally:
            for i in ids:
                client.delete(f"{API}/admin/billing/entries/{i}", timeout=30)


# ---------- entries list + delete ----------
class TestEntries:
    def test_entries_sorted_desc_and_no_mongo_id(self, client, created_ids):
        now = datetime.now(timezone.utc)
        for offset, note in [(3, "TEST_old"), (1, "TEST_new")]:
            r = client.post(f"{API}/admin/billing/usage", json={
                "actual_credits": 4, "note": note,
                "occurred_at": (now - timedelta(days=offset)).isoformat(),
            }, timeout=30)
            assert r.status_code == 200, r.text
            created_ids.append(r.json()["entry"]["id"])

        r = client.get(f"{API}/admin/billing/entries?limit=200", timeout=30)
        assert r.status_code == 200
        entries = r.json()["entries"]
        assert len(entries) >= 2
        assert all("_id" not in e for e in entries), "MongoDB _id leaked"
        dates = [e["occurred_at"] for e in entries]
        assert dates == sorted(dates, reverse=True), "entries not sorted occurred_at DESC"

    def test_delete_entry_removes_it(self, client):
        r = client.post(f"{API}/admin/billing/usage", json={"actual_credits": 7, "note": "TEST_del"}, timeout=30)
        assert r.status_code == 200
        eid = r.json()["entry"]["id"]
        before = len(client.get(f"{API}/admin/billing/entries?limit=200", timeout=30).json()["entries"])
        d = client.delete(f"{API}/admin/billing/entries/{eid}", timeout=30)
        assert d.status_code == 200, d.text
        assert d.json().get("success") is True
        after = client.get(f"{API}/admin/billing/entries?limit=200", timeout=30).json()["entries"]
        assert len(after) == before - 1
        assert all(e["id"] != eid for e in after)

    def test_delete_nonexistent_404(self, client):
        r = client.delete(f"{API}/admin/billing/entries/nonexistent-id", timeout=30)
        assert r.status_code == 404, r.text


# ---------- daily series ----------
class TestDaily:
    def test_daily_aggregates_usage_only(self, client):
        now = datetime.now(timezone.utc)
        ids = []
        # topup should NOT appear in daily series
        t = client.post(f"{API}/admin/billing/topup", json={
            "credits": 500, "cost_usd": 625, "note": "TEST_daily_topup",
            "occurred_at": (now - timedelta(days=5)).isoformat()}, timeout=30)
        assert t.status_code == 200
        ids.append(t.json()["entry"]["id"])
        for off in [5, 4, 3]:
            u = client.post(f"{API}/admin/billing/usage", json={
                "actual_credits": 8, "note": f"TEST_daily_{off}",
                "occurred_at": (now - timedelta(days=off)).isoformat()}, timeout=30)
            assert u.status_code == 200
            ids.append(u.json()["entry"]["id"])
        try:
            r = client.get(f"{API}/admin/billing/daily?days=30", timeout=30)
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["days"] == 30
            series = body["series"]
            assert isinstance(series, list) and len(series) >= 3
            for row in series:
                assert set(["date", "credits", "cost_usd", "entries"]).issubset(row.keys())
                assert re.match(r"^\d{4}-\d{2}-\d{2}$", row["date"])
            d = [row["date"] for row in series]
            assert d == sorted(d), "daily series not ascending"
            # the day of our 8-credit usage must contain 10 display credits & $12.50
            target = (now - timedelta(days=4)).strftime("%Y-%m-%d")
            row = next((x for x in series if x["date"] == target), None)
            assert row is not None, f"missing {target} in {d}"
            assert row["credits"] == pytest.approx(10.0)
            assert row["cost_usd"] == pytest.approx(12.5)
            # topup day: 500 credits must not be counted
            tday = (now - timedelta(days=5)).strftime("%Y-%m-%d")
            trow = next((x for x in series if x["date"] == tday), None)
            assert trow is not None
            assert trow["credits"] == pytest.approx(10.0), "topup leaked into daily series"
        finally:
            for i in ids:
                client.delete(f"{API}/admin/billing/entries/{i}", timeout=30)

    def test_daily_custom_days(self, client):
        r = client.get(f"{API}/admin/billing/daily?days=7", timeout=30)
        assert r.status_code == 200
        assert r.json()["days"] == 7


# ---------- mongo indexes ----------
class TestIndexes:
    def test_billing_ledger_indexes(self):
        import asyncio

        from motor.motor_asyncio import AsyncIOMotorClient
        env = dotenv_values("/app/backend/.env")
        mongo_url = env.get("MONGO_URL")
        db_name = env.get("DB_NAME")
        assert mongo_url and db_name

        async def go():
            c = AsyncIOMotorClient(mongo_url)
            try:
                info = await c[db_name].billing_ledger.index_information()
                return info
            finally:
                c.close()

        info = asyncio.get_event_loop().run_until_complete(go()) if False else asyncio.run(go())
        keys = {tuple(v["key"][0]) for v in info.values() if v.get("key")}
        fields = {k[0] for k in keys}
        assert "occurred_at" in fields, f"missing occurred_at index: {info.keys()}"
        assert "type" in fields, f"missing type index: {info.keys()}"


# ---------- regression: previously existing admin endpoints still ok ----------
class TestRegression:
    def test_core_admin_endpoints(self, client):
        for path in ["/admin/briefs", "/admin/previews", "/auth/me"]:
            r = client.get(f"{API}{path}", timeout=30)
            assert r.status_code == 200, f"{path} -> {r.status_code} {r.text[:200]}"
