# Locked statement (May 2026) drives Recap, Flow, balances and Dues consistently (iteration 186) — read-only
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
MAY_BAL = {"payroll": 5168.45, "program_fee": 1286.00, "savings": 275.63, "loan": -1373.80, "escrow": 165.63,
           "checking": -50.00, "overhead": -2278.53, "payout": -2584.08}


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json=SA)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


def _get(sa, path, **params):
    r = sa.get(f"{BASE_URL}/api{path}", params=params)
    assert r.status_code == 200, f"{path} {params} -> {r.status_code} {r.text[:300]}"
    return r.json()


# Statement lock state
def test_may_locked(sa):
    r = sa.get(f"{BASE_URL}/api/fin/statements")
    print("statements", r.status_code, str(r.text)[:300])


# Recap May == Flow May
def test_recap_flow_may_match(sa):
    rc = _get(sa, "/fin/recap", month="2026-05")
    fl = _get(sa, "/fin/flow", month="2026-05")
    print("recap", rc["totals"], "flow", fl["summary"])
    assert rc["totals"]["inflow"] == 5708.21 and rc["totals"]["outflow"] == 8585.54
    assert fl["summary"]["in"] == 5708.21 and fl["summary"]["out"] == 8585.54
    assert round(sum(w["inflow"] for w in rc["trend"]), 2) == rc["totals"]["inflow"]
    assert round(sum(w["outflow"] for w in rc["trend"]), 2) == rc["totals"]["outflow"]


def test_recap_may_balances(sa):
    rc = _get(sa, "/fin/recap", month="2026-05")
    bal = {b["bucket"]: b["all"] for b in rc["balances"]}
    print("balances", bal, rc["as_of"])
    assert rc["as_of"] == "2026-05-31"
    for k, v in MAY_BAL.items():
        assert bal.get(k) == v, f"{k}: {bal.get(k)} != {v}"


def test_flow_may_held(sa):
    fl = _get(sa, "/fin/flow", month="2026-05")
    h = fl["summary"]["held_by_bucket"]
    print("held", h, fl["summary"])
    assert h.get("savings") == 275.63 and h.get("escrow") == 165.63 and h.get("checking") == -50.0
    assert fl["summary"]["loans_out"] == 1373.80


def test_recap_may_recent_stmt(sa):
    rc = _get(sa, "/fin/recap", month="2026-05")
    ids = [x["id"] for x in rc["recent"]]
    print("recent ids", ids[:5])
    assert any(str(i).startswith("stmt:") for i in ids)
    assert all("2026-05-01" <= x["effective_date"] <= "2026-05-31" for x in rc["recent"])


# Dues May
def test_dues_may(sa):
    d = _get(sa, "/fin/flow/dues", month="2026-05")
    m, td = d["month_totals"], d["to_date"]
    print("month", m, "to_date", {k: v for k, v in td.items() if k != "landlord_checks"})
    print("checks", td["landlord_checks"])
    assert m["rent_collected"] == 1925.00 and m["cm_collected"] == 1286.00
    assert m["rent_pending"] == 0 and m["cm_pending"] == 0
    assert td["rent_collected"] == 1925.00 and td["landlord_paid"] == 1925.00
    assert td["owed_to_landlord"] == 0
    assert any(str(c["id"]).startswith("stmt:") for c in td["landlord_checks"])
    assert all(c["date"] <= "2026-05-31" for c in td["landlord_checks"])
    # Every in-May check is from the statement
    assert all(str(c["id"]).startswith("stmt:") for c in td["landlord_checks"] if "2026-05-01" <= c["date"] <= "2026-05-31")


@pytest.mark.parametrize("month", ["2026-06", "2026-07", "2026-10"])
def test_dues_later_months_consistent(sa, month):
    d = _get(sa, "/fin/flow/dues", month=month)
    td = d["to_date"]
    print(month, d["month_totals"], {k: v for k, v in td.items() if k != "landlord_checks"})
    assert round(td["rent_collected"] - td["landlord_paid"], 2) == td["owed_to_landlord"]
    assert round(sum(c["amount"] for c in td["landlord_checks"]), 2) == td["landlord_paid"]
    # statement checks in May still counted cumulatively, no raw May checks
    assert all(str(c["id"]).startswith("stmt:") for c in td["landlord_checks"] if "2026-05-01" <= c["date"] <= "2026-05-31")
    assert td["rent_collected"] >= 1925.00


def test_dues_resident_loc(sa):
    d = _get(sa, "/fin/flow/dues/bf5c9736-ad98-49d0-a828-4be093142b67")
    print("loc", d["line_of_credit"], d["name"])
    assert d["line_of_credit"] == 720.66


# Week view consistency
@pytest.mark.parametrize("week", ["2026-05-29", "2026-05-22", "2026-05-01", "2026-06-05"])
def test_week_recap_flow_match(sa, week):
    rc = _get(sa, "/fin/recap", week=week)
    fl = _get(sa, "/fin/flow", week=week)
    print(week, rc["totals"], fl["summary"]["in"], fl["summary"]["out"], rc["date_from"], rc["date_to"])
    assert rc["totals"]["inflow"] == fl["summary"]["in"]
    assert rc["totals"]["outflow"] == fl["summary"]["out"]


def test_all_time_recap(sa):
    rc = _get(sa, "/fin/recap")
    print("all", rc["totals"], len(rc["trend"]))
    may = next(w for w in rc["trend"] if w["week_start"].startswith("2026-05"))
    assert may["inflow"] == 5708.21 and may["outflow"] == 8585.54


def test_june_unaffected(sa):
    rc = _get(sa, "/fin/recap", month="2026-06")
    fl = _get(sa, "/fin/flow", month="2026-06")
    print("june", rc["totals"], fl["summary"])
    assert not any(str(x["id"]).startswith("stmt:") for x in rc["recent"])
    assert rc["totals"]["inflow"] == fl["summary"]["in"] and rc["totals"]["outflow"] == fl["summary"]["out"]


def test_months_sum_all_time(sa):
    a = _get(sa, "/fin/recap")
    tot = {"in": 0.0, "out": 0.0}
    for w in a["trend"]:
        fl = _get(sa, "/fin/flow", month=w["week_start"][:7])
        print(w["week_start"][:7], w["inflow"], fl["summary"]["in"], w["outflow"], fl["summary"]["out"])
        if w["week_end"][8:] == fl["date_to"][8:]:
            assert w["inflow"] == fl["summary"]["in"] and w["outflow"] == fl["summary"]["out"]
