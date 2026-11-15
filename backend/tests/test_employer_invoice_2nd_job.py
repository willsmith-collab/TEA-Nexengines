# Paycheck Intake employer invoice: duplicate same employer/week 409, 2nd job (different employer) allowed, second_job flag
import os
import asyncio
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "test-empinv-0001"
MAIN = "04a53adc-2de2-424f-b4d7-31adbe248916"   # HILTON GROUNDS (13.5 / 12.5)
OTHER = "ef7a3519-0916-496c-a8f2-35897b324b44"  # Core Linen Services (14 / 12.5)
P = {"period_start": "2026-11-08", "period_end": "2026-11-14", "invoice_date": "2026-11-14"}
CREATED = []


def _db():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


@pytest.fixture(scope="module")
def s():
    async def mk():
        await _db().re_residents.update_one({"id": RID}, {"$setOnInsert": {"id": RID, "first_name": "TEST_EmpInv", "last_name": "QA", "status": "active",
                                                                           "fin_employed": True, "fin_employer_id": MAIN, "fin_employer_name": "HILTON GROUNDS"}}, upsert=True)
    _run(mk())
    ses = requests.Session()
    r = ses.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    d = r.json()
    ses.headers.update({"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"})
    yield ses
    for iid in CREATED:
        ses.patch(f"{BASE_URL}/api/fin/invoices/{iid}/void", json={"void_reason": "TEST cleanup"})

    async def rm():  # temp TEST resident off the roster; its voided invoices stay as audit trail
        await _db().fin_expected_paychecks.delete_many({"resident_id": RID})
        await _db().re_residents.delete_one({"id": RID})
    _run(rm())


def _line(**k):
    return {"resident_id": RID, "reg_hours": 10, "ot_hours": 0, "pay_rate": 12.5, "bill_rate": 13.5, **k}


class TestEmployerInvoice:
    def test_prefill_rates(self, s):
        r = s.get(f"{BASE_URL}/api/fin/labor-invoices/prefill", params={"vendor_id": MAIN})
        assert r.status_code == 200
        assert r.json()["bill_rate"] == 13.5 and r.json()["pay_rate"] == 12.5

    def test_main_employer_invoice(self, s):
        r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json={**P, "vendor_id": MAIN, "lines": [_line()]})
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        assert d["pay_date"] == "2026-11-20"
        assert d["total_amount"] == 135.0
        assert d["lines"][0]["second_job"] is False

    def test_same_employer_same_week_409(self, s):
        r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json={**P, "vendor_id": MAIN, "lines": [_line(reg_hours=3)]})
        assert r.status_code == 409, r.text
        assert "2nd job" in r.json()["detail"]

    def test_same_employer_shifted_period_same_payweek_409(self, s):
        # period ending Sun 11-15 also pays Fri 11-20 -> still blocked
        r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json={"period_start": "2026-11-09", "period_end": "2026-11-15", "invoice_date": "2026-11-15",
                                                               "vendor_id": MAIN, "lines": [_line(reg_hours=3)]})
        print("shifted:", r.status_code, r.text[:200])
        assert r.status_code == 409

    def test_second_job_different_employer(self, s):
        r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json={**P, "vendor_id": OTHER, "lines": [_line(bill_rate=14)]})
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED.append(d["id"])
        assert d["lines"][0]["second_job"] is True
        assert d["pay_date"] == "2026-11-20"

    def test_main_employer_unchanged(self, s):
        r = s.get(f"{BASE_URL}/api/fin/residents", params={"status": "active", "week_start": "2026-11-14"})
        me = next(x for x in r.json()["residents"] if x["id"] == RID)
        assert me["employer"]["id"] == MAIN
        print("week_invoices:", me.get("week_invoices"))
        assert len(me.get("week_invoices") or []) >= 2

    def test_next_week_same_employer_ok(self, s):
        r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json={"period_start": "2026-11-15", "period_end": "2026-11-21", "invoice_date": "2026-11-21",
                                                               "vendor_id": MAIN, "lines": [_line()]})
        assert r.status_code == 201, r.text
        CREATED.append(r.json()["id"])

    def test_void_then_recreate_allowed(self, s):
        v = s.patch(f"{BASE_URL}/api/fin/invoices/{CREATED[0]}/void", json={"void_reason": "TEST void"})
        assert v.status_code == 200, v.text
        r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json={**P, "vendor_id": MAIN, "lines": [_line()]})
        assert r.status_code == 201, r.text
        CREATED.append(r.json()["id"])

    def test_no_main_employer_no_second_job(self, s):
        async def clr():
            await _db().re_residents.update_one({"id": RID}, {"$unset": {"fin_employer_id": "", "fin_employer_name": ""}})
        _run(clr())
        try:
            r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json={"period_start": "2026-11-22", "period_end": "2026-11-28", "invoice_date": "2026-11-28",
                                                                   "vendor_id": OTHER, "lines": [_line(bill_rate=14)]})
            assert r.status_code == 201, r.text
            CREATED.append(r.json()["id"])
            assert r.json()["lines"][0]["second_job"] is False
        finally:
            async def rs():
                await _db().re_residents.update_one({"id": RID}, {"$set": {"fin_employer_id": MAIN, "fin_employer_name": "HILTON GROUNDS"}})
            _run(rs())
