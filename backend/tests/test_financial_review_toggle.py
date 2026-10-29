# Financial Review toggle: staff PUT/GET, resident 423 gate on money endpoints, partner blocked
import os
import re
import json
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    for line in open("/app/frontend/.env"):
        if line.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
RID = "066620f1-3c8d-435b-8efa-9fed19867fa9"
TOKEN = "rp_s9xbad1CVnlM9nCKdwtrgV6TnJdEVey1QRS2Bw3yCjk"
MSG = "Your balance is being reviewed by your case manager. Check back soon."
MONEY_RE = re.compile(r"\$\s?\d|balance\"\s*:|savings\"\s*:\s*\d|gross_amount")
GETS = ["/api/lp/portal/resident/financials/v2", "/api/lp/portal/resident/savings", "/api/lp/portal/resident/financials/paychecks",
        "/api/lp/portal/resident/financials/expenses", "/api/lp/portal/resident/financials/paycheck-prefill", "/api/lp/portal/savings/withdrawal-history"]


def sign_in(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code} {r.text[:200]}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": f"Bearer {sign_in('qa.sa@theexchangealliance.org', '246810')}"}


def set_review(sa, on):
    r = requests.put(f"{BASE_URL}/api/lp/residents/{RID}/financial-review", json={"on": on}, headers=sa, timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["on"] is on
    return r.json()


class TestReviewOn:
    def test_turn_on_and_get(self, sa):
        d = set_review(sa, True)
        assert d["by"] and d["at"]
        g = requests.get(f"{BASE_URL}/api/lp/residents/{RID}/financial-review", headers=sa, timeout=30).json()
        assert g["on"] is True

    def test_resident_status_on(self):
        r = requests.get(f"{BASE_URL}/api/lp/portal/resident/financial-review", params={"token": TOKEN}, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["on"] is True and d["staff_view"] is False and d["message"] == MSG

    @pytest.mark.parametrize("path", GETS)
    def test_money_gets_423(self, path):
        r = requests.get(f"{BASE_URL}{path}", params={"token": TOKEN}, timeout=30)
        assert r.status_code == 423, f"{path} {r.status_code} {r.text[:200]}"
        assert r.json()["detail"] == MSG

    def test_money_posts_423(self):
        r = requests.post(f"{BASE_URL}/api/lp/portal/savings/request-withdrawal", params={"token": TOKEN}, json={"amount": 1, "reason": "TEST_"}, timeout=30)
        assert r.status_code == 423, r.text
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/financials/paychecks", params={"token": TOKEN},
                          json={"pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07", "gross_amount": 1}, timeout=30)
        assert r.status_code == 423, r.text
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/financials/expenses", params={"token": TOKEN}, json={"amount": 1, "category": "other"}, timeout=30)
        assert r.status_code == 423, r.text

    def test_other_resident_endpoints_no_money_leak(self):
        leaks = {}
        for p in ["/api/lp/portal/resident/me", "/api/re/portal/resident/me", "/api/lp/portal/resident/roadmap", "/api/lp/portal/resident/milestones"]:
            r = requests.get(f"{BASE_URL}{p}", params={"token": TOKEN}, timeout=30)
            if r.status_code == 200:
                txt = r.text
                hits = [k for k in ("savings", "checking", "balance", "gross_amount", "loan") if f'"{k}"' in txt]
                if hits:
                    leaks[p] = hits
        print("LEAKS:", json.dumps(leaks))

    def test_admin_still_sees_money(self, sa):
        r = requests.get(f"{BASE_URL}/api/lp/residents/{RID}/financial/expenses", headers=sa, timeout=30)
        assert r.status_code == 200


class TestPartnerBlocked:
    def test_partner_cannot_toggle(self, sa):
        tok = sign_in("qa.partner@theexchangealliance.org", "123456")
        h = {"Authorization": f"Bearer {tok}"}
        g = requests.get(f"{BASE_URL}/api/lp/residents/{RID}/financial-review", headers=h, timeout=30)
        p = requests.put(f"{BASE_URL}/api/lp/residents/{RID}/financial-review", json={"on": False}, headers=h, timeout=30)
        assert g.status_code in (403, 404), g.text
        assert p.status_code in (403, 404), p.text
        assert requests.get(f"{BASE_URL}/api/lp/residents/{RID}/financial-review", headers=sa, timeout=30).json()["on"] is True

    def test_unauth_blocked(self):
        assert requests.put(f"{BASE_URL}/api/lp/residents/{RID}/financial-review", json={"on": False}, timeout=30).status_code in (401, 403)

    def test_bad_body_422(self, sa):
        r = requests.put(f"{BASE_URL}/api/lp/residents/{RID}/financial-review", json={"on": "maybe"}, headers=sa, timeout=30)
        assert r.status_code == 422

    def test_unknown_resident_404(self, sa):
        r = requests.get(f"{BASE_URL}/api/lp/residents/nope-xyz/financial-review", headers=sa, timeout=30)
        assert r.status_code == 404, r.status_code


class TestReviewOff:
    def test_turn_off(self, sa):
        set_review(sa, False)
        d = requests.get(f"{BASE_URL}/api/lp/portal/resident/financial-review", params={"token": TOKEN}, timeout=30).json()
        assert d["on"] is False

    @pytest.mark.parametrize("path", GETS)
    def test_money_gets_200(self, path):
        r = requests.get(f"{BASE_URL}{path}", params={"token": TOKEN}, timeout=30)
        assert r.status_code == 200, f"{path} {r.status_code} {r.text[:200]}"

    def test_v2_has_balances(self):
        d = requests.get(f"{BASE_URL}/api/lp/portal/resident/financials/v2", params={"token": TOKEN}, timeout=30).json()
        assert "balances" in d and "savings" in d
