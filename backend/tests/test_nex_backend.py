"""NEX Backend API tests."""
import os
import pytest
import requests

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'https://flow-enterprise-1.preview.emergentagent.com').rstrip('/')
API = f"{BASE_URL}/api"


@pytest.fixture(scope="module")
def s():
    ses = requests.Session()
    ses.headers.update({"Content-Type": "application/json"})
    return ses


def _payload(**over):
    p = {
        "business_name": "TEST_Acme Logistics",
        "industry": "Logistics",
        "team_size": "10-25",
        "bottleneck": "Our field crews lose 2 hours a day tracking inventory across trucks and jobsites.",
        "current_tools": "Excel, WhatsApp",
        "revenue_impact": "$50K/mo",
        "timeline": "ASAP",
        "budget_tier": "$8,500-$12,000",
        "full_name": "Test User",
        "email": "test_user@example.com",
        "phone": "555-1212",
    }
    p.update(over)
    return p


class TestRoot:
    def test_root(self, s):
        r = s.get(f"{API}/")
        assert r.status_code == 200
        assert r.json() == {"service": "NEX", "status": "engine online"}


class TestStatusBackcompat:
    def test_status_create_and_list(self, s):
        r = s.post(f"{API}/status", json={"client_name": "TEST_client"})
        assert r.status_code == 200
        assert r.json()["client_name"] == "TEST_client"
        r2 = s.get(f"{API}/status")
        assert r2.status_code == 200
        assert isinstance(r2.json(), list)


class TestFrictionAudit:
    def test_flow_engine_for_logistics(self, s):
        r = s.post(f"{API}/friction-audit", json=_payload(industry="Logistics"))
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["success"] is True
        assert data["engine_recommendation"] == "Flow Engine"
        assert 40 <= data["friction_score"] <= 98
        assert isinstance(data["email_sent"], bool)

    def test_booking_engine_for_hospitality(self, s):
        r = s.post(f"{API}/friction-audit", json=_payload(industry="Hospitality", bottleneck="We miss appointment bookings all the time it hurts revenue"))
        assert r.status_code == 200
        assert r.json()["engine_recommendation"] == "Booking Engine"

    def test_capital_engine_for_retail(self, s):
        r = s.post(f"{API}/friction-audit", json=_payload(industry="Retail", bottleneck="We need better funding and cashflow across our retail stores nationwide"))
        assert r.status_code == 200
        assert r.json()["engine_recommendation"] == "Capital Engine"

    def test_invalid_email_422(self, s):
        r = s.post(f"{API}/friction-audit", json=_payload(email="not-an-email"))
        assert r.status_code == 422

    def test_score_increases_with_urgency(self, s):
        low = s.post(f"{API}/friction-audit", json=_payload(
            bottleneck="short", revenue_impact="", timeline="6 months", team_size="1-2"
        )).json()["friction_score"]
        high = s.post(f"{API}/friction-audit", json=_payload(
            bottleneck="A very long detailed bottleneck description spanning multiple issues across ops",
            revenue_impact="$100K/mo lost", timeline="ASAP", team_size="10-25"
        )).json()["friction_score"]
        assert high > low
        assert 40 <= low <= 98 and 40 <= high <= 98

    def test_list_and_persistence(self, s):
        r = s.get(f"{API}/friction-audit")
        assert r.status_code == 200
        data = r.json()
        assert "count" in data and "items" in data
        assert data["count"] >= 1
        assert isinstance(data["items"], list)
        # verify no _id leaks
        for it in data["items"][:5]:
            assert "_id" not in it
            assert "engine_recommendation" in it
            assert "friction_score" in it
