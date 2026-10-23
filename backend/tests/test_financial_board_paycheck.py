# Financial-board "Log paycheck": POST /fin/paychecks with pay_date+hours, verify -> ledger rows, balances; cleanup via archive+delete
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "72362656-6137-4d05-9269-2bb3d551b2c7"  # Kenneth Brown (active)
CREATED = []


def _tok(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.sa@theexchangealliance.org', '246810')}"
    yield s
    if CREATED:
        a = s.post(f"{BASE_URL}/api/archive/items/paychecks/archive", json={"ids": CREATED, "notes": "TEST_ cleanup"})
        print("archive", a.status_code, a.text[:200])
        d = s.post(f"{BASE_URL}/api/archive/items/paychecks/delete", json={"ids": CREATED, "notes": "TEST_ cleanup"})
        print("delete", d.status_code, d.text[:200])


def _bal(s):
    r = s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances")
    assert r.status_code == 200
    return r.json()["balances"]


def _body(**kw):
    b = {"resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-14", "pay_date": "2026-01-16",
         "hours": 32.5, "employer": "TEST_Employer", "gross_amount": 100.0,
         "split": {"tithe": 0, "rent": 30, "case_management": 10, "savings": 20, "checking": 40},
         "notes": "Logged by staff from the Financial board · TEST_"}
    b.update(kw)
    return b


class TestFinancialBoardPaycheck:
    def test_create_with_pay_date_hours_and_verify(self, sa):
        before = _bal(sa)
        r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=_body())
        assert r.status_code == 201, r.text
        pc = r.json()
        CREATED.append(pc["id"])
        assert pc["pay_date"] == "2026-01-16" and pc["hours"] == 32.5 and pc["status"] == "pending_verification"
        g = sa.get(f"{BASE_URL}/api/fin/paychecks/{pc['id']}").json()
        assert g["pay_date"] == "2026-01-16" and g["hours"] == 32.5 and g["employer"] == "TEST_Employer"
        v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/verify")
        assert v.status_code == 200, v.text
        vd = v.json()
        assert vd["status"] == "verified" and len(vd["ledger_txn_ids"]) == 4
        after = _bal(sa)
        print("before", before, "after", after)
        assert round(after.get("savings", 0) - before.get("savings", 0), 2) == 20
        assert round(after.get("checking", 0) - before.get("checking", 0), 2) == 40
        assert round(after.get("escrow", 0) - before.get("escrow", 0), 2) == 30
        assert round(after.get("program_fee", 0) - before.get("program_fee", 0), 2) == 10
        led = sa.get(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/ledger")
        assert led.status_code == 200
        print("ledger", str(led.json())[:400])

    def test_hours_optional_null(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=_body(hours=None, pay_date=""))
        assert r.status_code == 201, r.text
        CREATED.append(r.json()["id"])
        assert r.json()["hours"] is None

    def test_negative_hours_rejected(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=_body(hours=-1))
        assert r.status_code == 422

    def test_unbalanced_split_rejected(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=_body(gross_amount=101))
        assert r.status_code in (400, 422)
        if r.status_code == 201:
            CREATED.append(r.json()["id"])

    def test_list_contains_pay_date_hours(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/paychecks", params={"resident_id": RID})
        pcs = {p["id"]: p for p in r.json()["paychecks"]}
        assert CREATED[0] in pcs and pcs[CREATED[0]]["hours"] == 32.5

    def test_partner_cannot_post_paycheck(self):
        s = requests.Session()
        s.headers["Authorization"] = f"Bearer {_tok('qa.partner@theexchangealliance.org', '123456')}"
        r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_body())
        print("partner POST", r.status_code, r.text[:200])
        if r.status_code == 201:
            CREATED.append(r.json()["id"])
        assert r.status_code in (401, 403, 404)
