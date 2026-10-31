"""Bank / Debt cards: SA by default, nobody else, grantable via Roles (staff + partner) and the person access matrix."""
import os
from datetime import datetime, timedelta, timezone

import jwt
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
API = "http://localhost:8001/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
BANK, DEBT = "sys_admin_finance_bank", "sys_admin_finance_debt"


def tok(uid, email):
    return {"Authorization": "Bearer " + jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(datetime.now(timezone.utc).timestamp()),
                                                     "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, os.environ["JWT_SECRET"], algorithm="HS256")}


def test_flow():
    sa = db.users.find_one({"role": "super_admin"})
    SA = tok(sa["id"], sa["email"])
    uid = "test-bankdebt-staff"
    db.users.delete_one({"id": uid})
    db.users.insert_one({"id": uid, "email": "test.bankdebt@example.com", "name": "TEST_BankDebt", "role": "staff", "status": "active", "staff_permissions": []})
    ST = tok(uid, "test.bankdebt@example.com")
    rid = None
    try:
        for p in ["/finance/bank-accounts", "/fin/cash/register", "/fin/cutover/2026-11", "/fin/recurring/calendar", "/finance/bills"]:
            assert requests.get(API + p, headers=SA).status_code == 200, p
            assert requests.get(API + p, headers=ST).status_code == 403, p
        me = requests.get(API + "/auth/me", headers=ST).json()
        me = me.get("user", me)
        assert BANK not in (me.get("card_access") or {}) and DEBT not in (me.get("card_access") or {})
        roles = requests.get(API + "/roles", headers=SA).json()
        assert {c["id"] for c in roles["special_cards"]} == {BANK, DEBT}
        cat = requests.get(API + "/access/catalog", headers=SA).json()
        fin = [c["id"] for e in cat["engines"] for c in e["cards"] if e["id"] == "finance_engine"]
        assert BANK in fin and DEBT in fin
        r = requests.post(API + "/roles", headers=SA, json={"title": "TEST_BankDebt role", "audience": "staff", "permissions": []}).json()
        rid = r["id"]
        assert requests.post(f"{API}/roles/{rid}/assign", headers=SA, json={"member_ids": [uid]}).status_code == 200
        assert requests.get(API + "/finance/bank-accounts", headers=ST).status_code == 403
        assert requests.patch(f"{API}/roles/{rid}", headers=SA, json={"special_cards": [BANK]}).status_code == 200
        assert requests.get(API + "/finance/bank-accounts", headers=ST).status_code == 200
        assert requests.get(API + "/fin/cash/register", headers=ST).status_code == 200
        assert requests.get(API + "/fin/cutover/2026-11", headers=ST).status_code == 403
        assert requests.patch(f"{API}/roles/{rid}", headers=SA, json={"special_cards": [BANK, DEBT]}).status_code == 200
        for p in ["/fin/cutover/2026-11", "/fin/recurring/calendar", "/finance/bills"]:
            assert requests.get(API + p, headers=ST).status_code == 200, p
        me = requests.get(API + "/auth/me", headers=ST).json()
        me = me.get("user", me)
        assert me["card_access"][BANK] == "edit" and me["card_access"][DEBT] == "edit"
        assert requests.patch(f"{API}/roles/{rid}", headers=SA, json={"special_cards": ["cap_00"]}).status_code == 422
        assert requests.patch(f"{API}/roles/{rid}", headers=SA, json={"special_cards": []}).status_code == 200
        assert requests.get(API + "/finance/bills", headers=ST).status_code == 403
        # person-level matrix grant
        assert requests.put(f"{API}/access/person/staff/{uid}", headers=SA, json={"card_access": {DEBT: "edit"}}).status_code == 200
        assert requests.get(API + "/finance/bills", headers=ST).status_code == 200
        assert requests.get(API + "/fin/cash/register", headers=ST).status_code == 403
    finally:
        db.users.delete_one({"id": uid})
        if rid:
            db.sys_roles.delete_one({"id": rid})
