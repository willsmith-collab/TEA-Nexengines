"""Out-of-order paycheck: soft warning + required staff note (5 letters), hard stops (sum, negative, duplicate), audit + week note, staff-only."""
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
API = "http://localhost:8001/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
WEEK = "2026-10-30"


def tok(uid, email):
    return {"Authorization": "Bearer " + jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(time.time()),
                                                     "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, os.environ["JWT_SECRET"], algorithm="HS256")}


def body(rid, gross, split, **kw):
    return {"resident_id": rid, "pay_period_start": "2026-10-24", "pay_period_end": WEEK, "employer": kw.pop("employer", "TEST Employer"), "gross_amount": gross,
            "split": split, "for_week": WEEK, **kw}


def test_out_of_order_flow():
    rid, sid = f"test-ooo-{uuid.uuid4().hex[:8]}", f"test-ooo-staff-{uuid.uuid4().hex[:6]}"
    db.re_residents.insert_one({"id": rid, "first_name": "TEST", "last_name": "OutOfOrder", "status": "active",
                                "intake_date": "2026-10-01", "created_at": "2026-10-01T12:00:00+00:00"})
    db.users.insert_one({"id": sid, "email": f"{sid}@example.com", "name": "TEST Staff", "role": "staff", "status": "active", "staff_permissions": [],
                     "card_access": {c: "edit" for c in ("cap_fin_01", "cap_fin_02", "cap_fin_review", "cap_fin_res_actions", "cap_ops_problems")}})
    ST = tok(sid, f"{sid}@example.com")
    try:
        need = requests.get(f"{API}/fin/waterfall/{rid}", params={"week": WEEK}, headers=ST).json()["needs"]
        assert need["case_management"] == 125 and need["rent"] == 175, need
        # hard stops
        r = requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 400, {"case_management": 125, "rent": 175, "checking": 50}, order_note="whatever reason"))
        assert r.status_code == 422 and "sum" in r.text, r.text
        r = requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 400, {"case_management": -5, "rent": 175, "checking": 230}))
        assert r.status_code == 422
        # out of order, no note -> blocked; 4 letters -> blocked
        bad = {"case_management": 0, "rent": 175, "checking": 225}
        assert requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 400, bad)).status_code == 422
        assert requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 400, bad, order_note="ab  c d 12345")).status_code == 422
        # with note -> saved, flagged, reviewed
        tkn = str(uuid.uuid4())
        r = requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 400, bad, order_note="Resident asked rent first", client_token=tkn))
        assert r.status_code == 201, r.text
        pc = r.json()
        assert pc["waterfall"]["order_skipped"] and pc["waterfall"]["note"] == "Resident asked rent first" and pc["waterfall"]["reviewed"]
        # double click: same token -> same paycheck, no second doc
        again = requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 400, bad, order_note="Resident asked rent first", client_token=tkn)).json()
        assert again["id"] == pc["id"] and db.fin_paychecks.count_documents({"resident_id": rid}) == 1
        # duplicate (same employer + amount + week) without token -> 409; other employer OK later
        assert requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 400, bad, order_note="Resident asked rent first")).status_code == 409
        v = requests.patch(f"{API}/fin/paychecks/{pc['id']}/verify", headers=ST, json={})
        assert v.status_code == 200, v.text
        rows = list(db.fin_transactions.find({"reference_id": pc["id"]}, {"_id": 0, "bucket": 1, "amount": 1, "direction": 1}))
        assert {(x["bucket"], x["amount"]) for x in rows} == {("escrow", 175.0), ("checking", 225.0)}, rows
        a = db.fin_audit_log.find_one({"action": "paycheck_logged_out_of_order", "paycheck_id": pc["id"]})
        assert a and a["order_skipped"] and a["note"] and a["normal_order"] == pc["waterfall"]["expected"] and a["placement"]["rent"] == 175 and a["week_ending"] == WEEK
        assert db.fin_pc_placement.find_one({"row_id": f"order:{pc['id']}", "note": "Resident asked rent first"})
        SA = {"Authorization": "Bearer " + requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]}
        wk = requests.get(f"{API}/fin/flow/dues/{rid}", headers=SA).json()
        went = [p for w in wk["weeks_detail"] if w["week_ending"] == WEEK for p in w.get("paychecks_went") or []]
        assert any(p.get("order_note", {}).get("note") == "Resident asked rent first" for p in went), went
        pr = requests.get(f"{API}/problems", headers=ST).json()
        assert not any(x["id"] == f"waterfall_break:{pc['id']}" for x in pr["problems"])
        assert any(x["id"] == f"paycheck_order_noted:{pc['id']}" for x in pr["notices"])
        assert not db.fin_pc_truth.find_one({"resident_id": rid})
        # in-order small paycheck: no warning
        r = requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 100, {"case_management": 100}, employer="TEST Second"))
        assert r.status_code == 201 and not r.json()["waterfall"]["breaks"], r.text
        # verify rule: an out-of-order paycheck without note (simulate resident self-log) needs a note to approve
        p3 = requests.post(f"{API}/fin/paychecks", headers=ST, json=body(rid, 50, {"checking": 50}, employer="TEST Third", order_note="Testing verify note")).json()
        db.fin_paychecks.update_one({"id": p3["id"]}, {"$set": {"waterfall.reviewed": None, "waterfall.order_skipped": False, "waterfall.note": None}})
        assert requests.patch(f"{API}/fin/paychecks/{p3['id']}/verify", headers=ST, json={}).status_code == 422
        assert requests.patch(f"{API}/fin/paychecks/{p3['id']}/verify", headers=ST, json={"note": "Checked with resident"}).status_code == 200
    finally:
        db.users.delete_one({"id": sid})
        sa = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
        requests.post(f"{API}/re/test-accounts/confirm", headers={"Authorization": f"Bearer {sa}"}, json={"resident_ids": [rid]})  # hide the test resident + its rows from every total


def test_super_admin_no_note_is_real_problem():
    rid = f"test-ooo-{uuid.uuid4().hex[:8]}"
    db.re_residents.insert_one({"id": rid, "first_name": "TEST", "last_name": "OutOfOrderSA", "status": "active", "intake_date": "2026-10-01", "created_at": "2026-10-01T12:00:00+00:00"})
    SA = {"Authorization": "Bearer " + requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]}
    try:
        r = requests.post(f"{API}/fin/paychecks", headers=SA, json=body(rid, 400, {"rent": 175, "checking": 225}, order_note="ab c"))
        assert r.status_code == 201, r.text
        pc = r.json()
        assert pc["waterfall"]["order_skipped"] and pc["waterfall"]["reviewed"] is None
        pr = requests.get(f"{API}/problems", headers=SA).json()
        assert any(x["id"] == f"waterfall_break:{pc['id']}" for x in pr["problems"])
        assert requests.patch(f"{API}/fin/paychecks/{pc['id']}/verify", headers=SA, json={}).status_code == 200
        assert db.fin_audit_log.count_documents({"action": "paycheck_logged_out_of_order", "paycheck_id": pc["id"]}) == 1
    finally:
        requests.post(f"{API}/re/test-accounts/confirm", headers=SA, json={"resident_ids": [rid]})
