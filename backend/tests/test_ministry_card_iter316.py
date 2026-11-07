# Ministry Card (PMC leadership credit card …4933) — /api/fin/ministry-card*: summary, charge (+LOC), payment (…1403), void, access gate
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
MC = f"{BASE_URL}/api/fin/ministry-card"
RID = "2cf21d2a-cc4a-4ff2-938f-9eeb471d7637"  # TEST_Fin Resident_d738f4 (archived TEST resident, safe)
CREATED = []


def _sign(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed for {ident}")
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def sa():
    s = _sign("qa.sa@theexchangealliance.org", "246810")
    yield s
    for tid in CREATED:  # void anything left un-voided
        s.post(f"{MC}/{tid}/void", json={"reason": "TEST cleanup void"})


@pytest.fixture(scope="module")
def staff():
    import subprocess, sys  # noqa: E401  temp plain staff (no 'pmc'); test.staffdocs no longer exists in users
    h = os.path.join(os.path.dirname(__file__), "_mc_tmp_staff.py")
    subprocess.run([sys.executable, h, "up"], check=True)
    yield _sign("test.mcstaff316@theexchangealliance.org", "975310")
    subprocess.run([sys.executable, h, "down"], check=True)


def loan(s):
    r = s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances")
    assert r.status_code == 200, r.text
    return r.json()["balances"]["loan"]


def reg1403(s):
    r = s.get(f"{BASE_URL}/api/fin/cash/register")
    assert r.status_code == 200, r.text
    return r.json()


def new_row(before, after):
    ids = {x["id"] for x in before["rows"]}
    return [x for x in after["rows"] if x["id"] not in ids][0]


class TestAccess:
    def test_staff_get_403(self, staff):
        assert staff.get(MC).status_code == 403

    def test_staff_post_403(self, staff):
        assert staff.post(f"{MC}/payment", json={"date": "2026-11-10", "amount": 1}).status_code == 403
        assert staff.post(f"{MC}/charge", json={"date": "2026-11-10", "amount": 1, "merchant": "Shell", "category": "Gas",
                                                "person_type": "resident", "person_id": RID}).status_code == 403
        assert staff.post(f"{MC}/x/void", json={"reason": "whatever"}).status_code == 403
        assert staff.patch(MC, json={"limit": 1}).status_code == 403

    def test_unauth_401(self):
        assert requests.get(MC).status_code in (401, 403)


class TestSummary:
    def test_summary(self, sa):
        d = sa.get(MC).json()
        assert d["last4"] == "4933" and d["limit"] == 2700.0 and d["opening_balance"] == 1801.38
        assert d["owed"] == 1801.38 and d["available"] == 898.62
        groups = {p["group"] for p in d["people"]}
        assert {"PMC leadership", "Residents", "Staff", "Archived residents"} <= groups
        pmc = [p["name"] for p in d["people"] if p["group"] == "PMC leadership"]
        assert len(pmc) == 3
        assert not any(p["name"].lower().startswith(("qa", "test")) for p in d["people"] if p["type"] == "staff")
        assert "Gas" in d["categories"]


class TestValidation:
    def test_bad_person(self, sa):
        r = sa.post(f"{MC}/charge", json={"date": "2026-11-10", "amount": 5, "merchant": "Shell", "category": "Gas", "person_type": "resident", "person_id": "nope"})
        assert r.status_code == 422

    def test_charge_staff_as_resident_rejected(self, sa):
        st = [p for p in sa.get(MC).json()["people"] if p["type"] == "staff"][0]
        r = sa.post(f"{MC}/charge", json={"date": "2026-11-10", "amount": 5, "merchant": "Shell", "category": "Gas", "person_type": "staff",
                                          "person_id": st["id"], "charge_resident": True})
        assert r.status_code == 422

    def test_bad_category_amount(self, sa):
        base = {"date": "2026-11-10", "merchant": "Shell", "person_type": "resident", "person_id": RID}
        assert sa.post(f"{MC}/charge", json={**base, "amount": 5, "category": "Bogus"}).status_code == 422
        assert sa.post(f"{MC}/charge", json={**base, "amount": 0, "category": "Gas"}).status_code == 422
        assert sa.post(f"{MC}/payment", json={"date": "11/10/2026", "amount": 5}).status_code == 422


class TestFlows:
    def test_charge_resident_loc_and_void(self, sa):
        b0, l0 = sa.get(MC).json(), loan(sa)
        r = sa.post(f"{MC}/charge", json={"date": "2026-11-10", "amount": 12.34, "merchant": "TEST_Shell", "category": "Gas", "person_type": "resident",
                                          "person_id": RID, "charge_resident": True, "note": "TEST_ charge"})
        assert r.status_code == 200, r.text
        d = r.json(); row = new_row(b0, d); CREATED.append(row["id"])
        assert d["owed"] == round(b0["owed"] + 12.34, 2) and d["available"] == round(b0["available"] - 12.34, 2)
        assert row["charge_resident"] is True and row.get("loc_txn_id") and row["person"]["id"] == RID
        assert round(loan(sa) - l0, 2) == -12.34
        assert sa.post(f"{MC}/{row['id']}/void", json={"reason": "ab1"}).status_code == 422  # <5 letters
        v = sa.post(f"{MC}/{row['id']}/void", json={"reason": "TEST voiding"})
        assert v.status_code == 200 and v.json()["owed"] == b0["owed"]
        assert round(loan(sa), 2) == round(l0, 2)
        assert sa.post(f"{MC}/{row['id']}/void", json={"reason": "TEST voiding again"}).status_code == 404

    def test_charge_staff_no_resident(self, sa):
        b0, l0 = sa.get(MC).json(), loan(sa)
        st = [p for p in b0["people"] if p["group"] == "PMC leadership"][0]
        r = sa.post(f"{MC}/charge", json={"date": "2026-11-10", "amount": 7.5, "merchant": "TEST_BP", "category": "Gas", "person_type": "staff", "person_id": st["id"]})
        assert r.status_code == 200, r.text
        row = new_row(b0, r.json()); CREATED.append(row["id"])
        assert not row.get("loc_txn_id") and row["charge_resident"] is False
        assert r.json()["owed"] == round(b0["owed"] + 7.5, 2) and loan(sa) == l0
        assert sa.post(f"{MC}/{row['id']}/void", json={"reason": "TEST voiding"}).json()["owed"] == b0["owed"]

    def test_payment_1403_and_void(self, sa):
        b0, g0 = sa.get(MC).json(), reg1403(sa)
        bal0 = g0["account"]["balance"]
        r = sa.post(f"{MC}/payment", json={"date": "2026-11-10", "amount": 3.21, "note": "TEST_ pay"})
        assert r.status_code == 200, r.text
        row = new_row(b0, r.json()); CREATED.append(row["id"])
        assert r.json()["owed"] == round(b0["owed"] - 3.21, 2)
        g1 = reg1403(sa)
        assert round(g1["account"]["balance"] - bal0, 2) == -3.21
        assert any(x.get("ref") == row["id"] and x["amount"] == -3.21 and x["kind"] == "ministry_card_payment" for x in g1.get("rows", []))
        v = sa.post(f"{MC}/{row['id']}/void", json={"reason": "TEST voiding"})
        assert v.status_code == 200 and v.json()["owed"] == b0["owed"]
        assert round(reg1403(sa)["account"]["balance"], 2) == round(bal0, 2)
