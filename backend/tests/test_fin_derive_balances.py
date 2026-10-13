"""Smoke test: deposit + withdrawal through POST /api/fin/transactions, then derive_balances folds checking correctly."""
import asyncio
import os
import sys

import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", ".env"))

from finance_engine.common import derive_balances  # noqa: E402

API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"


def test_derive_balances_checking_equals_deposit_minus_withdrawal():
    tok = requests.post(f"{API}/auth/login", json={"email": "william@theexchangealliance.org",
                                                    "password": os.environ["ADMIN_PASSWORD"]}, timeout=30).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    rid = requests.get(f"{API}/fin/residents", headers=h, timeout=30).json()["residents"][0]["id"]

    async def run():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        before = (await derive_balances(rid, db))["checking"]
        ids = []
        try:
            for typ, amt, direction in (("deposit", 250.00, "credit"), ("withdrawal", 75.25, "debit")):
                r = requests.post(f"{API}/fin/transactions", headers=h, timeout=30, json={
                    "resident_id": rid, "type": typ, "bucket": "checking", "amount": amt, "direction": direction,
                    "description": "TEST_FIN smoke"})
                assert r.status_code == 201, r.text
                row = r.json()
                ids.append(row["id"])
                assert row["engine_recommendation"] == "Finance Engine" and row["voided"] is False
            after = (await derive_balances(rid, db))["checking"]
            assert round(after - before, 2) == round(250.00 - 75.25, 2)
        finally:
            await db.fin_transactions.delete_many({"id": {"$in": ids}})
        assert await db.fin_transactions.count_documents({"id": {"$in": ids}}) == 0

    asyncio.run(run())
