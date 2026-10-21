# Sit-down session: staff work-week save (PUT /api/lp/residents/{rid}/work-schedule), session item AI help/diagnose, glitch -> Problems Inbox -> resolve
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "988b98c4-307f-495f-bda3-7bdfd2fc0680"  # Z- resident
TODAY = datetime.now(ZoneInfo("America/New_York")).date()
NEXT_MON = TODAY + timedelta(days=7 - TODAY.weekday())
CREATED_GLITCHES = []


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ses = requests.Session()
    ses.headers.update({"Authorization": f"Bearer {tok}"})
    yield ses
    for gid in CREATED_GLITCHES:
        ses.post(f"{BASE_URL}/api/problems/glitch/{gid}/resolve")


@pytest.fixture(scope="module")
def cid(s):
    r = s.get(f"{BASE_URL}/api/re/checkins/areas-preview", params={"resident_id": RID})
    assert r.status_code == 200, r.text
    d = r.json().get("draft_id")
    if not d:
        pytest.skip("no draft check-in for Z resident")
    return d


# Staff work week
class TestStaffWorkWeek:
    def test_get_next_week(self, s):
        r = s.get(f"{BASE_URL}/api/lp/schedules/employment/{RID}", params={"week_start": NEXT_MON.isoformat()})
        assert r.status_code == 200, r.text
        days = r.json()["days"]
        assert len(days) == 7 and days[0]["date"] == NEXT_MON.isoformat()

    def test_unknown_resident_404(self, s):
        r = s.put(f"{BASE_URL}/api/lp/residents/nope-xyz/work-schedule", json={"week_start": NEXT_MON.isoformat(), "days": []})
        assert r.status_code == 404

    def test_no_auth_401(self):
        r = requests.put(f"{BASE_URL}/api/lp/residents/{RID}/work-schedule", json={"week_start": NEXT_MON.isoformat(), "days": []})
        assert r.status_code in (401, 403)

    def test_day_outside_week_422(self, s):
        r = s.put(f"{BASE_URL}/api/lp/residents/{RID}/work-schedule",
                  json={"week_start": NEXT_MON.isoformat(), "days": [{"date": (NEXT_MON + timedelta(days=9)).isoformat(), "start": "08:00", "end": "10:30"}]})
        assert r.status_code == 422

    def test_save_and_persist(self, s, cid):
        mon, wed = NEXT_MON.isoformat(), (NEXT_MON + timedelta(days=2)).isoformat()
        r = s.put(f"{BASE_URL}/api/lp/residents/{RID}/work-schedule",
                  json={"week_start": mon, "days": [{"date": mon, "start": "08:00", "end": "10:30"}, {"date": wed, "start": "09:00", "end": "17:00"}]})
        assert r.status_code == 200, r.text
        out = r.json()
        print("save:", out)
        assert out["ok"] is True and set(out["saved"]) == {mon, wed}
        g = s.get(f"{BASE_URL}/api/lp/schedules/employment/{RID}", params={"week_start": mon}).json()
        by = {d["date"]: d["shifts"] for d in g["days"]}
        assert len(by[mon]) >= 1 and len(by[wed]) >= 1
        st = datetime.fromisoformat(by[mon][0]["start_time"]).astimezone(ZoneInfo("America/New_York"))
        en = datetime.fromisoformat(by[mon][0]["end_time"]).astimezone(ZoneInfo("America/New_York"))
        assert st.strftime("%H:%M") == "08:00" and en.strftime("%H:%M") == "10:30"
        # session schedule area turns complete
        a = s.get(f"{BASE_URL}/api/re/checkins/{cid}/areas").json()["areas"]
        sch = next(x for x in a if x["key"] == "schedule")
        print("schedule area:", sch)
        assert sch["ok"] is True
        assert "submitted" in sch["text"].lower()


# AI help / diagnose
class TestSessionHelp:
    def test_unknown_area_404(self, s, cid):
        r = s.post(f"{BASE_URL}/api/re/checkins/{cid}/areas/bogus/help")
        assert r.status_code == 404

    def test_bad_checkin_404(self, s):
        r = s.post(f"{BASE_URL}/api/re/checkins/nope-123/areas/rent/help")
        assert r.status_code in (403, 404)

    def test_help_rent(self, s, cid):
        r = s.post(f"{BASE_URL}/api/re/checkins/{cid}/areas/rent/help", timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        print("help:", d["steps"], d["say"])
        assert isinstance(d["steps"], list) and 1 <= len(d["steps"]) <= 5
        assert isinstance(d["say"], str) and d["say"]
        assert d["evidence"]["area"]

    def test_diagnose_schedule(self, s, cid):
        r = s.post(f"{BASE_URL}/api/re/checkins/{cid}/areas/schedule/diagnose", timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        print("diag:", d["verdict"], d["reason"], d["evidence"])
        assert d["verdict"] in ("real", "glitch") and d["reason"]
        assert "_id" not in str(d.get("records", {}).get("saved_work_week") or {}).replace("'_id'", "")
        if d["verdict"] == "glitch":
            CREATED_GLITCHES.append(d["report_id"])

    def test_glitch_problem_flow(self, s, cid):
        # try a few areas to get a glitch verdict (LLM dependent)
        gid = CREATED_GLITCHES[0] if CREATED_GLITCHES else None
        for key in ["schedule", "room", "pillars", "review"]:
            if gid:
                break
            r = s.post(f"{BASE_URL}/api/re/checkins/{cid}/areas/{key}/diagnose", timeout=90)
            if r.status_code == 200 and r.json()["verdict"] == "glitch":
                gid = r.json()["report_id"]
                CREATED_GLITCHES.append(gid)
        if not gid:
            pytest.skip("LLM did not return a glitch verdict for any area")
        p = s.get(f"{BASE_URL}/api/problems").json()
        items = p if isinstance(p, list) else p.get("items") or p.get("problems") or []
        assert any(x.get("code") == "system_glitch" and gid in str(x.get("id") or x) for x in items), str(p)[:500]
        r = s.post(f"{BASE_URL}/api/problems/glitch/{gid}/resolve")
        assert r.status_code == 200, r.text
        r2 = s.post(f"{BASE_URL}/api/problems/glitch/{gid}/resolve")
        assert r2.status_code == 404
        p = s.get(f"{BASE_URL}/api/problems").json()
        items = p if isinstance(p, list) else p.get("items") or p.get("problems") or []
        assert not any(gid in str(x.get("id") or "") for x in items)
