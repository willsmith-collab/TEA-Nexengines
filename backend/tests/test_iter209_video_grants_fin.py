# Iteration 209: finance_engine trailing-30d KPIs, grants outcomes, welcome-video tracking + manual mark
import os
import time
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "test-video-qa-0001"


def _sign(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code}")
    return r.json()["token"]


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_sign('qa.sa@theexchangealliance.org', '246810')}"
    return s


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_sign('qa.partner@theexchangealliance.org', '123456')}"
    return s


# --- Finance engine KPIs ---
class TestFinanceKpis:
    def test_ids_and_totals_match_flow(self, sa):
        r = sa.get(f"{BASE_URL}/api/nex-os/kpis", params={"vertical": "finance_engine"}, timeout=60)
        assert r.status_code == 200
        k = {x["id"]: x for x in r.json()["kpis"]}
        assert set(k) == {"money_in", "money_out", "internal", "tx_count", "residents"}
        rng = k["money_in"]["range"]
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("America/New_York")).date()
        assert rng["to"] == today.isoformat() and rng["from"] == (today - timedelta(days=29)).isoformat()
        f = sa.get(f"{BASE_URL}/api/fin/flow", params={"start": rng["from"], "end": rng["to"]}, timeout=60)
        assert f.status_code == 200
        s = f.json()["summary"]
        assert round(k["money_in"]["value"], 2) == round(s["in"], 2)
        assert round(k["money_out"]["value"], 2) == round(s["out"], 2)
        assert round(k["internal"]["value"], 2) == round(s["internal"], 2)
        assert k["money_in"]["action"]["window"] == "fin_reports"

    def test_flow_month_still_works(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-09"}, timeout=60)
        assert r.status_code == 200
        assert "summary" in r.json() and "in" in r.json()["summary"]

    def test_flow_category_custom_range(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/flow/category/paychecks", params={"start": "2026-09-25", "end": "2026-10-24"}, timeout=60)
        assert r.status_code == 200, r.text[:300]

    def test_flow_bad_range(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/flow", params={"start": "2026-10-24", "end": "2026-09-25"}, timeout=60)
        assert r.status_code == 422


# --- Grants outcomes ---
class TestGrants:
    def test_outcomes_tiles(self, sa):
        r = sa.get(f"{BASE_URL}/api/grants/outcomes", timeout=60)
        assert r.status_code == 200
        t = r.json()["tiles"]
        assert set(t) >= {"housed", "employed", "pillars", "subsidized", "conduct"}
        assert round(t["subsidized"]["value"], 2) == round(t["pillars"]["value"] * 75, 2)

    def test_outcomes_range(self, sa):
        r = sa.get(f"{BASE_URL}/api/grants/outcomes", params={"date_from": "2026-01-01", "date_to": "2026-10-24"}, timeout=60)
        assert r.status_code == 200
        d = r.json()
        assert d["date_from"] == "2026-01-01" and d["date_to"] == "2026-10-24"
        assert round(d["tiles"]["subsidized"]["value"], 2) == round(d["tiles"]["pillars"]["value"] * 75, 2)

    def test_outcomes_partner_403(self, partner):
        assert partner.get(f"{BASE_URL}/api/grants/outcomes", timeout=30).status_code == 403

    def test_housed_detail(self, sa):
        r = sa.get(f"{BASE_URL}/api/grants/outcomes/housed", timeout=60)
        assert r.status_code == 200
        assert isinstance(r.json()["rows"], list)


# --- Welcome video tracking ---
class TestWelcomeVideo:
    @pytest.fixture(scope="class")
    def token(self, sa):
        r = sa.post(f"{BASE_URL}/api/re/residents/{RID}/portal-token", timeout=30)
        assert r.status_code in (200, 201)
        return r.json()["token"]

    def test_get_welcome(self, token):
        r = requests.get(f"{BASE_URL}/api/re/portal/resident/welcome", params={"token": token}, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["tracking"] is True
        assert set(d["video"]) >= {"watched_at", "max_progress", "played", "position"}
        assert len(d["steps"]) == 16

    def test_progress_capped(self, token):
        before = requests.get(f"{BASE_URL}/api/re/portal/resident/welcome", params={"token": token}, timeout=30).json()["video"]
        r = requests.post(f"{BASE_URL}/api/re/portal/resident/welcome/progress", params={"token": token},
                          json={"played": {str(i): 9999 for i in range(16)}, "position": {"step": 0, "time": 5}}, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["tracked"] is True
        assert d["counted"] < 15, d
        if not before.get("watched_at"):
            assert d["watched_at"] is None
            assert d["max_progress"] < 90

    def test_client_cannot_set_watched(self, token):
        r = requests.post(f"{BASE_URL}/api/re/portal/resident/welcome/progress", params={"token": token},
                          json={"played": {}, "position": {}, "watched_at": "2020-01-01T00:00:00+00:00", "max_progress": 100}, timeout=30)
        assert r.status_code == 200
        assert r.json()["watched_at"] != "2020-01-01T00:00:00+00:00"

    def test_dashboard_rows_have_video(self, sa):
        r = sa.get(f"{BASE_URL}/api/re/resident-dashboard", timeout=60)
        assert r.status_code == 200
        portal = [c for c in r.json()["cards"] if "portal" in str(c.get("key") or c.get("id") or "").lower()]
        assert portal, "portal card not found"
        rows = (portal[0].get("need") or []) + (portal[0].get("done") or [])
        assert rows and all("video" in x and x["video"]["state"] in ("never", "opened", "watched") for x in rows)

    def test_mark_flow(self, sa, partner):
        assert partner.post(f"{BASE_URL}/api/re/welcome-video/{RID}/mark", json={"note": "Called and confirmed"}, timeout=30).status_code == 403
        assert sa.post(f"{BASE_URL}/api/re/welcome-video/{RID}/mark", json={"note": "abcd"}, timeout=30).status_code == 422
        r = sa.post(f"{BASE_URL}/api/re/welcome-video/{RID}/mark", json={"note": "Called and confirmed"}, timeout=30)
        assert r.status_code in (200, 409), r.text
        assert sa.post(f"{BASE_URL}/api/re/welcome-video/{RID}/mark", json={"note": "Called and confirmed"}, timeout=30).status_code == 409
        cards = sa.get(f"{BASE_URL}/api/re/resident-dashboard", timeout=60).json()["cards"]
        rows = [x for c in cards for k in ("need", "done") for x in (c.get(k) or []) if isinstance(x, dict) and x.get("id") == RID and "video" in x]
        assert rows, "test resident not in portal rows"
        assert rows[0]["video"]["state"] == "watched" and rows[0]["video"]["staff"] is True

    def test_settings_toggle(self, sa, partner):
        g = sa.get(f"{BASE_URL}/api/re/welcome-video/settings", timeout=30)
        assert g.status_code == 200 and g.json()["can_edit"] is True
        assert sa.put(f"{BASE_URL}/api/re/welcome-video/settings", json={"require_rewatch": True}, timeout=30).status_code == 200
        assert sa.get(f"{BASE_URL}/api/re/welcome-video/settings", timeout=30).json()["require_rewatch"] is True
        assert partner.put(f"{BASE_URL}/api/re/welcome-video/settings", json={"require_rewatch": True}, timeout=30).status_code == 403
        assert sa.put(f"{BASE_URL}/api/re/welcome-video/settings", json={"require_rewatch": False}, timeout=30).status_code == 200
        assert sa.get(f"{BASE_URL}/api/re/welcome-video/settings", timeout=30).json()["require_rewatch"] is False
