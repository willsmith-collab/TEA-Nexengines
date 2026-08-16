"""
NEX Finance Engine — backend regression suite (iteration 18).

Covers: partner roles, Plaid dormancy gate, transactions + auto-categorization,
10% working-capital reserve, CSV import, dual-approval expenses, require_partner
governance enforcement, distributions, forecast, PDF reports, auth gating.
"""
import io
import os
import uuid

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = f"{BASE_URL}/api"

W_EMAIL = "william@nexengines.com"
W_PASS = "qz4CDXZirHsKDuMM9mHoLg"
R_EMAIL = "r.hatch@nexengines.com"
R_PASS = "Nexengines2024!"
R_ALT_EMAIL = "rfh75@yahoo.com"

TAG = "TEST_QA18"


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"Login failed for {email}: {r.status_code} {r.text[:300]}")
    return r.json()


def _hdr(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def william():
    return _login(W_EMAIL, W_PASS)


@pytest.fixture(scope="module")
def robert():
    return _login(R_EMAIL, R_PASS)


@pytest.fixture(scope="module")
def wtok(william):
    return _hdr(william["token"])


@pytest.fixture(scope="module")
def rtok(robert):
    return _hdr(robert["token"])


# ============================================================
# MODULE: auth / roles
# ============================================================
class TestPartnerRoles:
    def test_william_is_partner(self):
        data = _login(W_EMAIL, W_PASS)
        assert data["user"]["role"] == "partner", data["user"]
        assert data["user"]["is_partner"] is True

    def test_robert_workspace_is_partner(self):
        data = _login(R_EMAIL, R_PASS)
        assert data["user"]["role"] == "partner", data["user"]
        assert data["user"]["is_partner"] is True

    def test_robert_alt_is_partner(self):
        data = _login(R_ALT_EMAIL, R_PASS)
        assert data["user"]["role"] == "partner", data["user"]
        assert data["user"]["is_partner"] is True

    def test_auth_me_returns_partner(self, wtok):
        r = requests.get(f"{API}/auth/me", headers=wtok, timeout=30)
        assert r.status_code == 200
        assert r.json()["role"] == "partner"
        assert r.json()["is_partner"] is True

    def test_admin_users_list_shows_partner(self, wtok):
        r = requests.get(f"{API}/admin/users", headers=wtok, timeout=30)
        assert r.status_code == 200
        users = r.json()["users"]
        assert all("_id" not in u for u in users)
        w = [u for u in users if u["email"] == W_EMAIL]
        assert w and w[0]["role"] == "partner" and w[0]["is_partner"] is True


# ============================================================
# MODULE: Plaid dormancy gate
# ============================================================
class TestPlaidDormant:
    def test_status_disabled(self, wtok):
        r = requests.get(f"{API}/finance/plaid/status", headers=wtok, timeout=30)
        assert r.status_code == 200
        assert r.json() == {"enabled": False, "env": "sandbox"}

    def test_link_token_503(self, wtok):
        r = requests.post(f"{API}/finance/plaid/link-token", headers=wtok, timeout=30)
        assert r.status_code == 503, r.text[:300]
        assert "PLAID_CLIENT_ID" in r.json()["detail"]

    def test_exchange_503(self, wtok):
        r = requests.post(f"{API}/finance/plaid/exchange", headers=wtok,
                          json={"public_token": "public-sandbox-fake"}, timeout=30)
        assert r.status_code == 503, r.text[:300]

    def test_sync_503(self, wtok):
        r = requests.post(f"{API}/finance/plaid/sync", headers=wtok, timeout=30)
        assert r.status_code == 503, r.text[:300]


# ============================================================
# MODULE: transactions + auto-categorization + reserve
# ============================================================
class TestTransactionsAndReserve:
    created = []

    def _reserve(self, wtok):
        r = requests.get(f"{API}/finance/reserve/summary", headers=wtok, timeout=30)
        assert r.status_code == 200, r.text[:300]
        return r.json()

    def test_deployment_fee_autocat_and_reserve(self, wtok):
        before = self._reserve(wtok)
        payload = {"amount": 7500, "direction": "in", "date": "2026-07-01",
                   "name": f"{TAG} Deployment for Client X"}
        r = requests.post(f"{API}/finance/transactions", headers=wtok, json=payload, timeout=30)
        assert r.status_code == 200, r.text[:400]
        tx = r.json()["transaction"]
        assert tx["category"] == "deployment_fee"
        assert "_id" not in tx
        assert tx["amount"] == 7500
        TestTransactionsAndReserve.created.append(tx["id"])

        after = self._reserve(wtok)
        assert round(after["total_held"] - before["total_held"], 2) == 750.0, (before, after)
        assert round(after["balance"] - before["balance"], 2) == 750.0
        mv = [m for m in after["recent_movements"] if m.get("source_tx_id") == tx["id"]]
        assert mv and mv[0]["amount"] == 750.0 and mv[0]["type"] == "hold"

    def test_retainer_autocat_and_reserve(self, wtok):
        before = self._reserve(wtok)
        r = requests.post(f"{API}/finance/transactions", headers=wtok, json={
            "amount": 500, "direction": "in", "date": "2026-07-02",
            "name": f"{TAG} Monthly retainer"}, timeout=30)
        assert r.status_code == 200, r.text[:400]
        tx = r.json()["transaction"]
        assert tx["category"] == "retainer"
        TestTransactionsAndReserve.created.append(tx["id"])
        after = self._reserve(wtok)
        assert round(after["total_held"] - before["total_held"], 2) == 50.0

    def test_expense_tx_autocat_software_no_reserve(self, wtok):
        before = self._reserve(wtok)
        r = requests.post(f"{API}/finance/transactions", headers=wtok, json={
            "amount": 100, "direction": "out", "date": "2026-07-03",
            "name": f"{TAG} AWS"}, timeout=30)
        assert r.status_code == 200, r.text[:400]
        tx = r.json()["transaction"]
        assert tx["category"] == "software"
        TestTransactionsAndReserve.created.append(tx["id"])
        after = self._reserve(wtok)
        assert round(after["total_held"] - before["total_held"], 2) == 0.0
        assert after["reserve_rate"] == 0.10

    def test_invalid_direction_rejected(self, wtok):
        r = requests.post(f"{API}/finance/transactions", headers=wtok, json={
            "amount": 10, "direction": "sideways", "date": "2026-07-03",
            "name": f"{TAG} bad"}, timeout=30)
        assert r.status_code in (400, 422), r.text[:300]

    def test_negative_amount_rejected(self, wtok):
        r = requests.post(f"{API}/finance/transactions", headers=wtok, json={
            "amount": -50, "direction": "in", "date": "2026-07-03",
            "name": f"{TAG} negative"}, timeout=30)
        assert r.status_code == 422, r.text[:300]

    def test_list_with_filters(self, wtok):
        r = requests.get(f"{API}/finance/transactions",
                         params={"direction": "in", "category": "deployment_fee", "search": "Client"},
                         headers=wtok, timeout=30)
        assert r.status_code == 200, r.text[:300]
        body = r.json()
        assert "categories" in body and body["categories"]["deployment_fee"] == "Deployment Fee"
        assert body["count"] >= 1
        for it in body["items"]:
            assert it["direction"] == "in"
            assert it["category"] == "deployment_fee"
            assert "_id" not in it

    def test_patch_transaction(self, wtok):
        tx_id = TestTransactionsAndReserve.created[-1]
        r = requests.patch(f"{API}/finance/transactions/{tx_id}", headers=wtok,
                           json={"notes": f"{TAG} edited"}, timeout=30)
        assert r.status_code == 200, r.text[:300]
        assert r.json()["notes"] == f"{TAG} edited"
        # verify persisted
        g = requests.get(f"{API}/finance/transactions", params={"search": f"{TAG} edited"},
                         headers=wtok, timeout=30)
        assert any(i["id"] == tx_id for i in g.json()["items"])

    def test_patch_missing_tx_404(self, wtok):
        r = requests.patch(f"{API}/finance/transactions/{uuid.uuid4()}", headers=wtok,
                           json={"notes": "x"}, timeout=30)
        assert r.status_code == 404

    def test_csv_import_autocategorizes(self, wtok):
        csv_body = (
            "date,name,amount,direction\n"
            f"2026-07-05,{TAG} CSV Deployment fee,7500,in\n"
            f"2026-07-06,{TAG} CSV Retainer,500,in\n"
            f"2026-07-07,{TAG} CSV Vercel software,42.50,out\n"
        )
        files = {"file": ("test.csv", io.BytesIO(csv_body.encode()), "text/csv")}
        r = requests.post(f"{API}/finance/transactions/import-csv",
                          headers={"Authorization": wtok["Authorization"]},
                          files=files, timeout=60)
        assert r.status_code == 200, r.text[:400]
        body = r.json()
        assert body["imported"] == 3, body
        assert body["errors"] == []
        g = requests.get(f"{API}/finance/transactions", params={"search": f"{TAG} CSV"},
                         headers=wtok, timeout=30).json()
        cats = {i["name"]: i["category"] for i in g["items"]}
        TestTransactionsAndReserve.created.extend(
            i["id"] for i in g["items"] if i["name"].startswith(f"{TAG} CSV"))
        assert cats[f"{TAG} CSV Deployment fee"] == "deployment_fee"
        assert cats[f"{TAG} CSV Retainer"] == "retainer"
        assert cats[f"{TAG} CSV Vercel software"] == "software"

    def test_csv_non_csv_rejected(self, wtok):
        files = {"file": ("test.txt", io.BytesIO(b"nope"), "text/plain")}
        r = requests.post(f"{API}/finance/transactions/import-csv",
                          headers={"Authorization": wtok["Authorization"]}, files=files, timeout=30)
        assert r.status_code == 400

    def test_delete_income_tx_voids_reserve(self, wtok):
        # create dedicated income tx
        r = requests.post(f"{API}/finance/transactions", headers=wtok, json={
            "amount": 1000, "direction": "in", "date": "2026-07-08",
            "name": f"{TAG} Void Check Retainer-less income"}, timeout=30)
        assert r.status_code == 200
        tx = r.json()["transaction"]
        before = self._reserve(wtok)
        d = requests.delete(f"{API}/finance/transactions/{tx['id']}", headers=wtok, timeout=30)
        assert d.status_code == 200, d.text[:300]
        after = self._reserve(wtok)
        assert round(before["total_held"] - after["total_held"], 2) == 100.0, (before, after)
        assert not [m for m in after["recent_movements"] if m.get("source_tx_id") == tx["id"]]
        # not returned in listings anymore
        g = requests.get(f"{API}/finance/transactions", params={"search": f"{TAG} Void Check"},
                         headers=wtok, timeout=30).json()
        assert all(i["id"] != tx["id"] for i in g["items"])

    def test_delete_missing_tx_404(self, wtok):
        r = requests.delete(f"{API}/finance/transactions/{uuid.uuid4()}", headers=wtok, timeout=30)
        assert r.status_code == 404


# ============================================================
# MODULE: expenses + dual approval governance
# ============================================================
class TestExpensesDualApproval:
    def test_below_threshold_auto_approved(self, wtok):
        r = requests.post(f"{API}/finance/expenses", headers=wtok, json={
            "amount": 500, "vendor": f"{TAG} SmallVendor", "description": "below threshold",
            "category": "software", "incurred_at": "2026-07-01"}, timeout=30)
        assert r.status_code == 200, r.text[:400]
        exp = r.json()["expense"]
        assert exp["status"] == "approved", exp
        assert exp["approvals"] == []

    def test_dual_approval_full_flow(self, wtok, rtok):
        r = requests.post(f"{API}/finance/expenses", headers=wtok, json={
            "amount": 2500, "vendor": f"{TAG} BigVendor", "description": "above threshold",
            "category": "contractor", "incurred_at": "2026-07-01"}, timeout=60)
        assert r.status_code == 200, r.text[:400]
        exp = r.json()["expense"]
        assert exp["status"] == "pending_dual_approval", exp
        eid = exp["id"]

        # 1st partner approval
        a1 = requests.post(f"{API}/finance/expenses/{eid}/approve", headers=wtok, timeout=30)
        assert a1.status_code == 200, a1.text[:300]
        assert a1.json()["status"] == "pending_dual_approval"
        assert len(a1.json()["approvals"]) == 1

        # same partner again -> 400
        a1b = requests.post(f"{API}/finance/expenses/{eid}/approve", headers=wtok, timeout=30)
        assert a1b.status_code == 400, a1b.text[:300]
        assert "already approved" in a1b.json()["detail"].lower()

        # 2nd partner approval -> approved
        a2 = requests.post(f"{API}/finance/expenses/{eid}/approve", headers=rtok, timeout=30)
        assert a2.status_code == 200, a2.text[:300]
        assert a2.json()["status"] == "approved"
        assert len(a2.json()["approvals"]) == 2

        # approving finalized expense -> 400
        a3 = requests.post(f"{API}/finance/expenses/{eid}/approve", headers=rtok, timeout=30)
        assert a3.status_code == 400, a3.text[:300]

        # approved expense is audit-locked
        d = requests.delete(f"{API}/finance/expenses/{eid}", headers=wtok, timeout=30)
        assert d.status_code == 400, d.text[:300]

    def test_reject_flow(self, wtok, rtok):
        r = requests.post(f"{API}/finance/expenses", headers=wtok, json={
            "amount": 3000, "vendor": f"{TAG} RejectVendor", "incurred_at": "2026-07-01"}, timeout=60)
        eid = r.json()["expense"]["id"]
        rej = requests.post(f"{API}/finance/expenses/{eid}/reject", headers=rtok, timeout=30)
        assert rej.status_code == 200, rej.text[:300]
        lst = requests.get(f"{API}/finance/expenses", params={"status": "rejected"},
                           headers=wtok, timeout=30).json()
        found = [e for e in lst["items"] if e["id"] == eid]
        assert found and found[0]["status"] == "rejected"
        assert found[0]["rejected_by"] == R_EMAIL
        # cleanup (rejected is deletable by submitter)
        requests.delete(f"{API}/finance/expenses/{eid}", headers=wtok, timeout=30)

    def test_approve_missing_expense_404(self, wtok):
        r = requests.post(f"{API}/finance/expenses/{uuid.uuid4()}/approve", headers=wtok, timeout=30)
        assert r.status_code == 404

    def test_list_expenses_metadata(self, wtok):
        r = requests.get(f"{API}/finance/expenses", headers=wtok, timeout=30)
        assert r.status_code == 200
        body = r.json()
        assert body["threshold_usd"] == 1000.0
        assert isinstance(body["pending_dual_approval"], int)
        assert all("_id" not in e for e in body["items"])


# ============================================================
# MODULE: require_partner governance enforcement (SECURITY)
# ============================================================
class TestPartnerOnlyEnforcement:
    staff_email = f"qa18.staff.{uuid.uuid4().hex[:8]}@example.com"
    staff_pass = "StaffPass12345!"
    staff_id = None
    staff_token = None

    def test_create_staff_user_defaults_to_staff_role(self, wtok):
        r = requests.post(f"{API}/admin/users", headers=wtok, json={
            "name": "QA18 Temp Staff", "email": self.staff_email,
            "password": self.staff_pass}, timeout=30)
        assert r.status_code == 200, r.text[:400]
        u = r.json()["user"]
        TestPartnerOnlyEnforcement.staff_id = u["id"]
        assert u["is_partner"] is False, u
        assert u["role"] == "staff", f"New users must default to role='staff', got {u['role']}"

    def test_staff_login(self):
        data = _login(self.staff_email, self.staff_pass)
        TestPartnerOnlyEnforcement.staff_token = _hdr(data["token"])
        assert data["user"]["is_partner"] is False

    def test_staff_cannot_approve_expense(self, wtok):
        e = requests.post(f"{API}/finance/expenses", headers=wtok, json={
            "amount": 1500, "vendor": f"{TAG} StaffSecVendor", "incurred_at": "2026-07-01"}, timeout=60)
        eid = e.json()["expense"]["id"]
        r = requests.post(f"{API}/finance/expenses/{eid}/approve",
                          headers=self.staff_token, timeout=30)
        assert r.status_code == 403, f"Expected 403, got {r.status_code}: {r.text[:300]}"
        assert "partner" in r.json()["detail"].lower()
        # cleanup: still pending, submitter deletes
        requests.delete(f"{API}/finance/expenses/{eid}", headers=wtok, timeout=30)

    def test_staff_cannot_reject_expense(self, wtok):
        e = requests.post(f"{API}/finance/expenses", headers=wtok, json={
            "amount": 1600, "vendor": f"{TAG} StaffSecVendor2", "incurred_at": "2026-07-01"}, timeout=60)
        eid = e.json()["expense"]["id"]
        r = requests.post(f"{API}/finance/expenses/{eid}/reject", headers=self.staff_token, timeout=30)
        assert r.status_code == 403, r.text[:300]
        requests.delete(f"{API}/finance/expenses/{eid}", headers=wtok, timeout=30)

    def test_staff_cannot_record_distribution(self):
        r = requests.post(f"{API}/finance/distributions/paid", headers=self.staff_token, json={
            "partner_email": W_EMAIL, "amount": 1.0, "note": f"{TAG} should fail"}, timeout=30)
        assert r.status_code == 403, r.text[:300]

    def test_cleanup_staff_user(self, wtok):
        if TestPartnerOnlyEnforcement.staff_id:
            r = requests.delete(f"{API}/admin/users/{TestPartnerOnlyEnforcement.staff_id}",
                                headers=wtok, timeout=30)
            assert r.status_code in (200, 404), r.text[:300]


# ============================================================
# MODULE: distributions
# ============================================================
class TestDistributions:
    def test_summary_math_and_partner_dedup(self, wtok):
        r = requests.get(f"{API}/finance/distributions/summary", headers=wtok, timeout=30)
        assert r.status_code == 200, r.text[:400]
        b = r.json()
        assert b["cogs_rate"] == 0.20 and b["reserve_rate"] == 0.10
        assert round(b["cogs"], 2) == round(b["revenue"] * 0.20, 2)
        assert round(b["reserve"], 2) == round(b["revenue"] * 0.10, 2)
        expected_net = max(0.0, b["revenue"] - b["cogs"] - b["reserve"] - b["expenses"])
        assert round(b["net_distributable"], 2) == round(expected_net, 2)
        names = [p["name"] for p in b["partners"]]
        assert len(names) == 2, f"Expected 2 deduped partners, got {names}"
        assert len(set(n.lower() for n in names)) == 2
        robert = [p for p in b["partners"] if "robert" in p["name"].lower()]
        assert len(robert) == 1, names
        assert len(robert[0]["emails"]) == 2, robert[0]
        assert round(b["per_partner_share"], 2) == round(b["net_distributable"] / 2, 2)
        for p in b["partners"]:
            assert round(p["share"], 2) == round(b["per_partner_share"], 2)
            assert round(p["remaining"], 2) == round(p["share"] - p["paid"], 2)

    def test_partner_can_record_distribution(self, wtok):
        r = requests.post(f"{API}/finance/distributions/paid", headers=wtok, json={
            "partner_email": W_EMAIL, "amount": 123.45, "paid_at": "2026-07-01",
            "note": f"{TAG} distribution"}, timeout=30)
        assert r.status_code == 200, r.text[:400]
        d = r.json()["distribution"]
        assert d["amount"] == 123.45 and d["partner_email"] == W_EMAIL
        assert "_id" not in d
        s = requests.get(f"{API}/finance/distributions/summary", headers=wtok, timeout=30).json()
        w = [p for p in s["partners"] if W_EMAIL in p["emails"]][0]
        assert w["paid"] >= 123.45, w


# ============================================================
# MODULE: forecast
# ============================================================
class TestForecast:
    def test_forecast_36_months(self, wtok):
        r = requests.get(f"{API}/finance/forecast", params={"months": 36, "growth_rate": 0.10},
                         headers=wtok, timeout=30)
        assert r.status_code == 200, r.text[:400]
        b = r.json()
        assert b["months"] == 36 and len(b["series"]) == 36
        assert round(b["baseline_monthly"], 2) == round(
            b["baseline_retainer_monthly"] + b["baseline_deployment_monthly"], 2)
        s0, s1 = b["series"][0], b["series"][1]
        monthly = 1.10 ** (1 / 12)
        if s0["revenue"] > 0:
            assert abs(s1["revenue"] - s0["revenue"] * monthly) < 0.5, (s0, s1)
        for s in b["series"][:3]:
            assert round(s["cogs"], 2) == round(s["revenue"] * 0.20, 2)
            assert round(s["reserve"], 2) == round(s["revenue"] * 0.10, 2)
            assert round(s["net"], 2) == round(s["revenue"] - s["cogs"] - s["reserve"], 2)
        months = [s["month"] for s in b["series"]]
        assert len(set(months)) == 36, "duplicate/skipped months in series"
        assert months == sorted(months)

    def test_forecast_bounds_validation(self, wtok):
        assert requests.get(f"{API}/finance/forecast", params={"months": 500},
                            headers=wtok, timeout=30).status_code == 422
        assert requests.get(f"{API}/finance/forecast", params={"growth_rate": 5},
                            headers=wtok, timeout=30).status_code == 422


# ============================================================
# MODULE: PDF reports
# ============================================================
class TestReports:
    @pytest.mark.parametrize("path", ["pl.pdf", "k1-summary.pdf", "tax-package.pdf"])
    def test_pdf_reports(self, wtok, path):
        r = requests.get(f"{API}/finance/reports/{path}", headers=wtok, timeout=90)
        assert r.status_code == 200, r.text[:300]
        assert r.headers.get("content-type", "").startswith("application/pdf"), r.headers
        assert r.content[:5] == b"%PDF-", r.content[:20]
        assert len(r.content) > 1000
        assert "attachment" in r.headers.get("content-disposition", "")


# ============================================================
# MODULE: auth gating on finance routes
# ============================================================
class TestFinanceAuthGate:
    @pytest.mark.parametrize("method,path", [
        ("get", "finance/transactions"),
        ("post", "finance/transactions"),
        ("get", "finance/reserve/summary"),
        ("get", "finance/expenses"),
        ("post", "finance/expenses"),
        ("get", "finance/distributions/summary"),
        ("post", "finance/distributions/paid"),
        ("get", "finance/forecast"),
        ("get", "finance/plaid/status"),
        ("get", "finance/reports/pl.pdf"),
        ("get", "finance/reports/k1-summary.pdf"),
        ("get", "finance/reports/tax-package.pdf"),
    ])
    def test_no_token_401(self, method, path):
        r = getattr(requests, method)(f"{API}/{path}", json={}, timeout=30)
        assert r.status_code == 401, f"{method} {path} -> {r.status_code}"

    def test_invalid_token_401(self):
        r = requests.get(f"{API}/finance/transactions",
                         headers={"Authorization": "Bearer garbage.token.value"}, timeout=30)
        assert r.status_code == 401


# ============================================================
# MODULE: regression — pre-existing endpoints with role='partner'
# ============================================================
class TestRegression:
    def test_friction_audit_submit(self, wtok):
        payload = {
            "business_name": "QA18 Co",
            "industry": "Professional Services",
            "team_size": "2-10",
            "bottleneck": "Manual intake process eating hours every week for the team.",
            "timeline": "ASAP",
            "full_name": "QA18 Tester",
            "email": f"qa18.{uuid.uuid4().hex[:6]}@example.com",
        }
        r = requests.post(f"{API}/friction-audit", json=payload, timeout=90)
        assert r.status_code in (200, 201), r.text[:400]
        body = r.json()
        assert body.get("success") is True or "id" in body

    def test_admin_briefs_list(self, wtok):
        r = requests.get(f"{API}/admin/briefs", headers=wtok, timeout=30)
        assert r.status_code == 200, r.text[:300]
        body = r.json()
        items = body.get("briefs") or body.get("items") or body
        assert isinstance(items, (list, dict))

    def test_sms_config_and_summary(self, wtok):
        assert requests.get(f"{API}/admin/sms/config", headers=wtok, timeout=30).status_code == 200
        assert requests.get(f"{API}/admin/sms/summary", headers=wtok, timeout=30).status_code == 200

    def test_billing_summary_and_entries(self, wtok):
        assert requests.get(f"{API}/admin/billing/summary", headers=wtok, timeout=30).status_code == 200
        assert requests.get(f"{API}/admin/billing/entries", headers=wtok, timeout=30).status_code == 200
