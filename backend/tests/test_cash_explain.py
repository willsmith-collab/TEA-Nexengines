# Week board 'What makes up this number' (Cash in Hand explain) — GET /api/fin/flow/placement/{rid}/cash/{week}
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"  # Amber Furr (real data)


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


def ex(s, wk):
    r = s.get(f"{BASE_URL}/api/fin/flow/placement/{RID}/cash/{wk}")
    assert r.status_code == 200, r.text
    return r.json()


def weeks(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{RID}")
    assert r.status_code == 200, r.text
    d = r.json()
    ws = d["weeks_detail"]
    return {w["week_ending"]: w for w in ws}


def checking(s):
    r = s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances")
    assert r.status_code == 200, r.text
    return r.json()["balances"]["checking"]


def test_auth_required():
    r = requests.get(f"{BASE_URL}/api/fin/flow/placement/{RID}/cash/2026-08-07")
    assert r.status_code in (401, 403)


def test_week_0807(sa):
    d = ex(sa, "2026-08-07")
    labels = sorted((x["label"], x["signed"]) for x in d["lines"])
    print(labels, d["total"], d["figure"], d["unplaced"])
    assert [l for l, _ in labels] == ["Paycheck correction", "Paycheck correction"]
    assert sorted(v for _, v in labels) == [-42.63, 18.63]
    assert d["total"] == -24.0 and d["figure"] == -24.0 and d["unexplained"] == 0
    assert d["unplaced"] and abs(d["unplaced"][0]["unplaced"] - 24.0) < 0.01
    assert weeks(sa)["2026-08-07"]["cash_in_hand"] == -24.0


def test_week_1030_other(sa):
    d = ex(sa, "2026-10-30")
    print([(x["label"], x["signed"], x.get("description")) for x in d["other"]], d["total"], d["figure"])
    assert d["total"] == 0 and d["figure"] == 0
    moved = [x for x in d["other"] if x["label"] == "Moved by staff"]
    assert sorted(abs(x["signed"]) for x in moved) == sorted([1.0, 1.0, 50.0, 50.0]) or len(moved) >= 2
    for x in moved:
        if x["direction"] == "debit":
            assert x["signed"] < 0
        else:
            assert x["signed"] > 0


def test_week_0918_empty(sa):
    d = ex(sa, "2026-09-18")
    assert d["lines"] == [] and d["other"] == [] and d["unplaced"] == []


def test_invalid_week(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/placement/{RID}/cash/notadate")
    print("invalid week ->", r.status_code)
    assert r.status_code in (400, 422)


def test_figure_matches_board_all_weeks(sa):
    ws = weeks(sa)
    bad = []
    for wk, w in list(ws.items()):
        d = ex(sa, wk)
        if abs(d["figure"] - (w.get("cash_in_hand") or 0)) > 0.004 or abs(d["unexplained"]) > 0.004:
            bad.append((wk, d["figure"], w.get("cash_in_hand"), d["unexplained"]))
    print("weeks:", len(ws), "mismatch:", bad)
    assert not bad


def test_archive_unarchive_roundtrip(sa):
    before_w = weeks(sa)
    before_chk = checking(sa)
    d = ex(sa, "2026-08-07")
    line = next(x for x in d["lines"] if x["signed"] == -42.63)
    r = sa.post(f"{BASE_URL}/api/fin/rows/ledger/{line['id']}/archive", json={"reason": "TEST_ cash explain QA"})
    assert r.status_code == 200, r.text
    try:
        d2 = ex(sa, "2026-08-07")
        l2 = next(x for x in d2["lines"] if x["id"] == line["id"])
        assert l2["archived"] is True
        assert d2["total"] == 18.63 and d2["figure"] == 18.63 and d2["unexplained"] == 0
        assert weeks(sa)["2026-08-07"]["cash_in_hand"] == 18.63
        assert round(checking(sa) - before_chk, 2) == 42.63
    finally:
        r = sa.post(f"{BASE_URL}/api/fin/rows/ledger/{line['id']}/unarchive", json={})
        assert r.status_code == 200, r.text
    d3 = ex(sa, "2026-08-07")
    assert d3["total"] == -24.0 and d3["figure"] == -24.0
    assert round(checking(sa), 2) == round(before_chk, 2)
    after_w = weeks(sa)
    keys = ("cash_in_hand", "loc_balance", "rent_balance", "cm_balance")
    diff = [(wk, k) for wk in before_w for k in keys if before_w[wk].get(k) != after_w.get(wk, {}).get(k)]
    assert not diff, diff
