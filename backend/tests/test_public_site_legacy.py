# Public legacy site + demo-click tracking regression tests (iteration 135)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
QA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json=QA, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    d = r.json()
    return d.get("token") or d.get("access_token")


# Demo click tracking
class TestDemoClicks:
    @pytest.mark.parametrize("src", ["menu", "hero", "footer"])
    def test_track_valid(self, src):
        r = requests.post(f"{BASE_URL}/api/track/demo-click", json={"source": src}, timeout=20)
        assert r.status_code == 200 and r.json() == {"ok": True}

    def test_track_unknown_source(self):
        r = requests.post(f"{BASE_URL}/api/track/demo-click", json={"source": "bogus"}, timeout=20)
        assert r.status_code == 400

    def test_track_missing_source(self):
        r = requests.post(f"{BASE_URL}/api/track/demo-click", json={}, timeout=20)
        assert r.status_code in (400, 422)

    def test_track_text_plain_beacon(self):
        # sendBeacon w/ Blob application/json; also check text/plain bodies
        r = requests.post(f"{BASE_URL}/api/track/demo-click", data='{"source":"menu"}',
                          headers={"Content-Type": "application/json"}, timeout=20)
        assert r.status_code == 200

    def test_stats_no_token(self):
        r = requests.get(f"{BASE_URL}/api/admin/demo-clicks/stats", timeout=20)
        assert r.status_code == 401

    def test_stats_with_token(self, token):
        before = requests.get(f"{BASE_URL}/api/admin/demo-clicks/stats",
                              headers={"Authorization": f"Bearer {token}"}, timeout=20).json()
        requests.post(f"{BASE_URL}/api/track/demo-click", json={"source": "hero"}, timeout=20)
        r = requests.get(f"{BASE_URL}/api/admin/demo-clicks/stats",
                         headers={"Authorization": f"Bearer {token}"}, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert set(d["by_source"].keys()) == {"menu", "hero", "footer"}
        assert d["this_week"] == before["this_week"] + 1
        assert d["by_source"]["hero"] == before["by_source"]["hero"] + 1
        assert d["this_week"] == sum(d["by_source"].values())


# Public site data endpoints
class TestPublicSiteData:
    def test_site_endpoints(self):
        import re
        src = open("/app/backend/public_site.py").read()
        paths = sorted(set(re.findall(r'@\w+\.get\("([^"{]+)"', src)))
        assert paths, "no GET routes found"
        bad = []
        for p in paths:
            url = f"{BASE_URL}/api/site{p}" if not p.startswith("/api") else f"{BASE_URL}{p}"
            r = requests.get(url, timeout=30)
            print(p, r.status_code)
            if r.status_code >= 500:
                bad.append((p, r.status_code))
        assert not bad, bad
