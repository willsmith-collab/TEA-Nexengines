# Iteration 210: /api/ally/chat ask mode should not 502 (ask_json retries up to 3x)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SCREEN = {"kind": "desk", "title": "TEA Desktop", "path": "/admin", "text": "Finance Engine Money in Money out Live KPIs"}


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    tok = r.json().get("token") or r.json().get("access_token")
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.mark.parametrize("q", ["What am I looking at?", "What does Money in mean?", "Why could Money out be higher than last week?"])
def test_ask_no_502(sa, q):
    r = sa.post(f"{BASE_URL}/api/ally/chat", timeout=200, json={"mode": "ask", "screen": SCREEN, "messages": [{"role": "user", "content": q}]})
    assert r.status_code == 200, r.text
    assert isinstance(r.json().get("answer"), str) and len(r.json()["answer"]) > 5
