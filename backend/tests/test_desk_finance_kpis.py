"""Desk Money in / out / internal must equal the Finance Report for the same trailing 30 days (one shared helper)."""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

API = os.environ.get("TEST_API", "http://localhost:8001/api")


def _token():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    d = r.json()
    return d.get("token") or d.get("access_token")


def test_desk_matches_finance_report():
    t = datetime.now(ZoneInfo("America/New_York")).date()
    f = (t - timedelta(days=29)).isoformat()
    desk = {k["id"]: k for k in requests.get(f"{API}/nex-os/kpis", params={"vertical": "finance_engine"}, timeout=60).json()["kpis"]}
    rep = requests.get(f"{API}/fin/flow", params={"start": f, "end": t.isoformat()}, headers={"Authorization": f"Bearer {_token()}"}, timeout=60).json()["summary"]
    assert desk["money_in"]["range"] == {"from": f, "to": t.isoformat()}
    assert round(desk["money_in"]["value"], 2) == rep["in"]
    assert round(desk["money_out"]["value"], 2) == rep["out"]
    assert round(desk["internal"]["value"], 2) == rep["internal"]
    assert "credits" not in desk and "debits" not in desk


def test_helper_same_totals_as_report_month():
    """FLOW['totals'] on a full month returns exactly the overview summary for that month."""
    import asyncio

    from motor.motor_asyncio import AsyncIOMotorClient

    from finance_engine import flow
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    flow.build(db, None)
    month = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m")
    f, t = flow.month_range(month)
    helper = asyncio.get_event_loop().run_until_complete(flow.FLOW["totals"](f, t))
    rep = requests.get(f"{API}/fin/flow", params={"month": month}, headers={"Authorization": f"Bearer {_token()}"}, timeout=60).json()["summary"]
    assert {k: helper[k] for k in ("in", "out", "internal")} == {k: rep[k] for k in ("in", "out", "internal")}
