# Platform Showcase (SA Controls) regression tests: data, script, audio, prepare, access control
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
PARTNER = {"identifier": "qa.partner@theexchangealliance.org", "pin": "123456"}


def _token(creds):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json=creds, timeout=30)
    if r.status_code != 200:
        return None
    return r.json().get("token")


@pytest.fixture(scope="module")
def sa():
    t = _token(SA)
    if not t:
        pytest.skip("SA sign-in failed")
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def show(sa):
    r = requests.get(f"{BASE_URL}/api/sa/showcase", headers=sa, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


# Showcase payload structure
class TestShowcaseData:
    def test_top_level(self, show):
        for k in ("data", "segments", "voice", "expanded", "total", "preparing", "recorded"):
            assert k in show
        assert show["voice"] == "Coral"
        assert len(show["segments"]) == 12
        assert show["total"] == sum(len(s["scenes"]) for s in show["segments"])
        assert 0 <= show["expanded"] <= show["total"] + 5

    def test_live_numbers(self, show):
        d = show["data"]
        for k in ("served", "active", "employed_pct", "savings_total", "pillars_verified", "paychecks", "docs_signed",
                  "documents", "sessions", "partners", "employers", "phase_advanced", "weeks_housed"):
            assert isinstance(d[k], (int, float)), k
        assert d["served"] >= d["active"]
        assert 0 <= d["employed_pct"] <= 100

    def test_segments_acts_and_scenes(self, show):
        segs = show["segments"]
        assert [s["n"] for s in segs] == list(range(1, 13))
        assert all(s["act"] == 1 for s in segs[:8]) and all(s["act"] == 2 for s in segs[8:])
        for s in segs:
            assert s["scenes"]
            for sc in s["scenes"]:
                assert {"v", "p", "say"} <= set(sc)
                assert isinstance(sc["say"], str) and len(sc["say"]) > 20

    def test_no_unfilled_placeholders(self, show):
        bad = []
        for s in show["segments"]:
            for i, sc in enumerate(s["scenes"]):
                blob = sc["say"] + " " + str(sc["p"])
                if re.search(r"\{\w+\}", blob) or "None" in sc["say"] or "NaN" in sc["say"]:
                    bad.append((s["n"], i))
        assert not bad, bad

    def test_segment_length_about_5_min(self, show):
        for s in show["segments"]:
            words = sum(len(x["say"].split()) for x in s["scenes"])
            assert words > 300, (s["n"], words)  # expanded narration


# Marcus (model resident) series
class TestMarcus:
    def test_series(self, show):
        m = show["data"]["marcus"]
        n = m["weeks"]
        assert len(m["loc"]) == len(m["savings"]) == len(m["pillars"]) == n
        assert m["loc_paid_week"] < n
        assert 0 in m["loc"] and m["loc"][-1] == 0
        assert m["loc"][m["loc_paid_week"] - 1] == 0
        assert max(m["loc"]) == m["loc_peak"]
        assert m["savings"] == sorted(m["savings"]) and m["savings"][-1] == m["savings_end"]
        assert m["gross"] == m["rent"] + m["cm"] + m["savings_cut"] + m["checking"]


# Audio + prepare
class TestAudioPrepare:
    def test_audio_mpeg(self, sa):
        r = requests.get(f"{BASE_URL}/api/sa/showcase/audio/0/0", headers=sa, timeout=120)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("audio/mpeg")
        assert len(r.content) > 1000

    def test_audio_out_of_range(self, sa):
        r = requests.get(f"{BASE_URL}/api/sa/showcase/audio/99/0", headers=sa, timeout=60)
        assert r.status_code == 404

    def test_prepare(self, sa):
        r = requests.post(f"{BASE_URL}/api/sa/showcase/prepare", headers=sa, timeout=30)
        assert r.status_code == 200 and r.json() == {"ok": True}


# Access control
class TestAccess:
    def test_no_token(self):
        r = requests.get(f"{BASE_URL}/api/sa/showcase", timeout=30)
        assert r.status_code in (401, 403)

    def test_partner_forbidden(self):
        t = _token(PARTNER)
        if not t:
            pytest.skip("partner sign-in failed")
        h = {"Authorization": f"Bearer {t}"}
        assert requests.get(f"{BASE_URL}/api/sa/showcase", headers=h, timeout=30).status_code == 403
        assert requests.get(f"{BASE_URL}/api/sa/showcase/audio/0/0", headers=h, timeout=30).status_code == 403
        assert requests.post(f"{BASE_URL}/api/sa/showcase/prepare", headers=h, timeout=30).status_code == 403
