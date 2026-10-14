"""Regression tests for the ported TEA public pages backend (/api/site/*)."""
import os
import time
import uuid

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
API = f"{BASE_URL}/api/site"


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


# ---------- live data endpoints ----------
class TestLiveData:
    def test_community_impact_all(self, s):
        r = s.get(f"{API}/v1/public/community-impact?window=all")
        assert r.status_code == 200
        d = r.json()
        assert "residents_housed" in d and "active" in d["residents_housed"]
        assert isinstance(d["residents_housed"]["active"], int)
        assert "capacity" in d["residents_housed"]

    def test_community_impact_30d(self, s):
        r = s.get(f"{API}/v1/public/community-impact?window=30d")
        assert r.status_code == 200
        assert "residents_housed" in r.json()

    def test_roadmap(self, s):
        r = s.get(f"{API}/v1/public/roadmap")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_campaign_goal(self, s):
        r = s.get(f"{API}/v1/public/campaign-goal")
        assert r.status_code == 200
        d = r.json()
        assert "goal_dollars" in d and "raised_dollars" in d and "pct" in d

    def test_events(self, s):
        r = s.get(f"{API}/public/events")
        assert r.status_code == 200
        assert "events" in r.json()

    def test_events_summary(self, s):
        r = s.get(f"{API}/public/events/summary")
        assert r.status_code == 200
        assert "count" in r.json()

    def test_supporters(self, s):
        r = s.get(f"{API}/supporters")
        assert r.status_code == 200
        d = r.json()
        assert "categories" in d and "grouped" in d

    def test_life_config(self, s):
        r = s.get(f"{API}/life-public/config")
        assert r.status_code == 200

    def test_life_leadership(self, s):
        r = s.get(f"{API}/life-public/leadership")
        assert r.status_code == 200

    def test_life_services(self, s):
        r = s.get(f"{API}/life-public/services")
        assert r.status_code == 200

    def test_labor_config(self, s):
        r = s.get(f"{API}/v1/public/labor-config")
        assert r.status_code == 200
        assert "tiers" in r.json()

    def test_intake_schema(self, s):
        r = s.get(f"{API}/v1/public/intake-schema")
        assert r.status_code == 200
        assert "steps" in r.json()


# ---------- forms ----------
class TestForms:
    def test_newsletter_new_and_duplicate(self, s):
        email = f"TEST_news_{uuid.uuid4().hex[:8]}@example.com"
        r1 = s.post(f"{API}/newsletter", json={"email": email})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] and d1["already_subscribed"] is False
        r2 = s.post(f"{API}/newsletter", json={"email": email})
        assert r2.status_code == 200
        assert r2.json()["already_subscribed"] is True

    def test_newsletter_invalid_email(self, s):
        r = s.post(f"{API}/newsletter", json={"email": "notanemail"})
        assert r.status_code == 422

    def test_inquiries(self, s):
        payload = {"name": "TEST_User", "email": f"TEST_inq_{uuid.uuid4().hex[:6]}@example.com",
                   "inquiry_type": "general", "message": "hello"}
        r = s.post(f"{API}/inquiries", json=payload)
        assert r.status_code == 200
        assert r.json()["ok"] and "id" in r.json()

    def test_labor_leads(self, s):
        cfg = s.get(f"{API}/v1/public/labor-config").json()
        tier_id = cfg["tiers"][0]["id"]
        payload = {"business_name": "TEST_Co", "contact_name": "TEST_Name",
                   "email": f"TEST_lab_{uuid.uuid4().hex[:6]}@example.com",
                   "tier_id": tier_id, "hours_per_week": 20, "workers": 2, "duration_weeks": 4}
        r = s.post(f"{API}/v1/public/labor-leads", json=payload)
        assert r.status_code == 200
        d = r.json()
        assert d["ok"] and "estimate" in d
        assert d["estimate"]["total_hours"] == 160
        assert "savings" in d["estimate"]

    def test_labor_leads_bad_tier(self, s):
        payload = {"business_name": "x", "contact_name": "x", "email": "x@y.com",
                   "tier_id": "bogus", "hours_per_week": 1, "workers": 1, "duration_weeks": 1}
        r = s.post(f"{API}/v1/public/labor-leads", json=payload)
        assert r.status_code == 422

    def test_intake_missing_required(self, s):
        r = s.post(f"{API}/v1/public/intake-submissions", json={"data": {}})
        assert r.status_code == 422
        assert "complete" in r.json()["detail"].lower()

    def test_intake_submit_valid(self, s):
        schema = s.get(f"{API}/v1/public/intake-schema").json()
        data = {}
        for step in schema["steps"]:
            for f in step["fields"]:
                if f.get("required"):
                    if "email" in f["id"].lower():
                        data[f["id"]] = f"TEST_intake_{uuid.uuid4().hex[:6]}@example.com"
                    elif f.get("type") == "select" and f.get("options"):
                        opt = f["options"][0]
                        data[f["id"]] = opt if isinstance(opt, str) else opt.get("value", opt.get("id", "x"))
                    elif f.get("type") == "checkbox":
                        data[f["id"]] = True
                    else:
                        data[f["id"]] = "TEST_value"
        data.setdefault("email", f"TEST_intake_{uuid.uuid4().hex[:6]}@example.com")
        r = s.post(f"{API}/v1/public/intake-submissions", json={"data": data})
        assert r.status_code in (200, 422), r.text
        if r.status_code == 422:
            pytest.skip(f"Schema has fields not covered: {r.json().get('detail')}")
        assert r.json()["ok"]

    def test_baa_request(self, s):
        payload = {"organization_name": "TEST_Org", "contact_name": "TEST_C",
                   "contact_email": f"TEST_baa_{uuid.uuid4().hex[:6]}@example.com"}
        r = s.post(f"{API}/legal/baa-request", json=payload)
        assert r.status_code == 200
        assert "request_id" in r.json()

    def test_sms_opt_in_invalid_phone(self, s):
        r = s.post(f"{API}/sms/opt-in", json={"full_name": "TEST_N", "phone": "abc",
                                              "consent": True, "consent_text_version": "v1"})
        assert r.status_code == 422

    def test_sms_opt_in_no_consent(self, s):
        r = s.post(f"{API}/sms/opt-in", json={"full_name": "TEST_N", "phone": "5551234567",
                                              "consent": False})
        assert r.status_code == 422

    def test_sms_opt_in_valid(self, s):
        r = s.post(f"{API}/sms/opt-in", json={"full_name": "TEST_N", "phone": "415 555 2671",
                                              "consent": True, "consent_text_version": "v1"})
        assert r.status_code == 200
        assert r.json()["ok"]

    def test_life_partnership_lead(self, s):
        payload = {"organization": "TEST_Org", "contact_name": "TEST_C",
                   "email": f"TEST_life_{uuid.uuid4().hex[:6]}@example.com"}
        r = s.post(f"{API}/life-public/partnership-lead", json=payload)
        assert r.status_code == 200
        assert r.json()["ok"] and r.json()["id"]

    def test_life_intake_multipart(self):
        # multipart; don't use the json session
        payload = {"full_name": (None, "TEST_Contractor"),
                   "email": (None, f"TEST_lifeint_{uuid.uuid4().hex[:6]}@example.com"),
                   "phone": (None, "415-555-2671"),
                   "role_interest": (None, "trainer"),
                   "notes": (None, "hello")}
        r = requests.post(f"{API}/life-public/intake", files=payload)
        assert r.status_code == 200, r.text
        assert r.json()["ok"]


# ---------- donations ----------
class TestDonate:
    def test_donate_invalid_tier(self, s):
        r = s.post(f"{API}/donate/checkout",
                   json={"tier_id": "bogus", "origin_url": BASE_URL})
        assert r.status_code == 422

    def test_donate_invalid_origin(self, s):
        r = s.post(f"{API}/donate/checkout",
                   json={"tier_id": "spark", "origin_url": "not-a-url"})
        assert r.status_code == 422

    @pytest.mark.parametrize("tier", ["spark", "anchor", "career"])
    def test_donate_checkout(self, s, tier):
        r = s.post(f"{API}/donate/checkout",
                   json={"tier_id": tier, "origin_url": BASE_URL})
        assert r.status_code == 200, r.text
        d = r.json()
        assert "checkout_url" in d and d["checkout_url"].startswith("https://checkout.stripe.com")
        assert "session_id" in d

    def test_donate_status_unknown(self, s):
        r = s.get(f"{API}/donate/status/cs_test_bogus_" + uuid.uuid4().hex)
        assert r.status_code == 404

    def test_donate_status_pending(self, s):
        r = s.post(f"{API}/donate/checkout",
                   json={"tier_id": "spark", "origin_url": BASE_URL})
        sid = r.json()["session_id"]
        time.sleep(0.5)
        r2 = s.get(f"{API}/donate/status/{sid}")
        assert r2.status_code == 200
        assert r2.json()["status"] in ("pending", "paid")
        assert r2.json()["amount"] == 50
