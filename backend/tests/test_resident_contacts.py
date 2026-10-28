# Resident Contact List (SA Controls) — /api/re/contacts: list, export CSV/PDF, caps, audit, RBAC, read-only, data fidelity
import csv
import io
import os
import re
import sys
import uuid
from datetime import datetime

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/re/contacts"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TEMP_EMAIL = "test_contacts_staff@example.com"
TEMP_PIN = "731902"


def sign_in(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        return None
    return r.json()["token"]


def H(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def sa():
    t = sign_in("qa.sa@theexchangealliance.org", "246810")
    if not t:
        pytest.skip("SA sign-in failed")
    return t


@pytest.fixture(scope="module")
def partner():
    t = sign_in("qa.partner@theexchangealliance.org", "123456")
    if not t:
        pytest.skip("partner sign-in failed")
    return t


@pytest.fixture(scope="module")
def temp_staff():
    """Temporary staff user (role staff, no perms) with a PIN; removed after module."""
    uid = "test-contacts-" + uuid.uuid4().hex[:8]
    mdb.users.delete_many({"email": TEMP_EMAIL})
    mdb.users.insert_one({"id": uid, "email": TEMP_EMAIL, "name": "TEST Contacts Staff", "role": "staff", "status": "active",
                          "staff_permissions": [], "pin_hash": bcrypt.hashpw(TEMP_PIN.encode(), bcrypt.gensalt()).decode(),
                          "created_at": datetime.utcnow().isoformat()})
    t = sign_in(TEMP_EMAIL, TEMP_PIN)
    yield {"id": uid, "token": t}
    mdb.users.delete_many({"id": uid})
    mdb.sys_roles.delete_many({"title": {"$regex": "^TEST_Contacts"}})


@pytest.fixture(scope="module")
def listing(sa):
    r = requests.get(f"{API}/residents", headers=H(sa), timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def snapshot():
    return {c: mdb[c].count_documents({}) for c in ("fin_transactions", "ledger_entries", "billing_ledger", "sms_message_logs",
                                                     "sms_dispatch_audit", "sms_recipients", "sms_rules", "sms_settings",
                                                     "re_residents", "re_intake", "re_room_assignments")}


# ---------- list ----------
class TestList:
    def test_list_active_nontest(self, listing):
        rows = listing["residents"]
        assert listing["cap"] == 500
        ids = [r["id"] for r in rows]
        test_ids = {d["id"] for d in mdb.re_residents.find({"is_test": True}, {"id": 1})}
        assert not (set(ids) & test_ids), "test residents leaked"
        expect = mdb.re_residents.count_documents({"is_test": {"$ne": True}, "status": {"$nin": ["archived", "exited"]}})
        assert len(rows) == expect
        print("active rows", len(rows))
        for r in rows:
            assert set(r) >= {"id", "name", "dob", "phone", "property", "status"}
            if r["dob"]:
                assert re.fullmatch(r"\d{2}/\d{2}/\d{4}", r["dob"]), r["dob"]

    def test_sorted_by_last_name(self, listing):
        keys = [(r["last_name"].lower(), r["first_name"].lower()) for r in listing["residents"]]
        assert keys == sorted(keys)

    def test_include_archived(self, sa, listing):
        r = requests.get(f"{API}/residents", params={"include_archived": "true"}, headers=H(sa), timeout=60)
        assert r.status_code == 200
        rows = r.json()["residents"]
        expect = mdb.re_residents.count_documents({"is_test": {"$ne": True}})
        assert len(rows) == expect and len(rows) > len(listing["residents"])
        assert any(x["status"] == "archived" for x in rows)


# ---------- data fidelity ----------
class TestFidelity:
    def test_three_residents_match_profile(self, listing):
        from resident_engine.common import decrypt
        rows = listing["residents"]
        with_phone = [r for r in rows if r["phone"]][:2]
        with_prop = [r for r in rows if r["property"] != "Unassigned"][:1]
        missing = [r for r in rows if not r["phone"] or not r["dob"]][:1]
        picks = {r["id"]: r for r in with_phone + with_prop + missing}
        assert len(picks) >= 3
        for rid, row in picks.items():
            res = mdb.re_residents.find_one({"id": rid})
            intake = mdb.re_intake.find_one({"resident_id": rid}, sort=[("created_at", -1)]) or {}
            pers = {re.sub(r"_[0-9a-f]{6}$", "", k): v for k, v in (intake.get("answers") or {}).items()}
            for sec in (intake.get("sections") or {}).values():
                pers.update(sec or {})
            ph = decrypt(res["mobile_phone_enc"]) if res.get("mobile_phone_enc") else ""
            ph = ph or pers.get("phone") or ""
            if ph and ph.startswith("phi:"):
                ph = decrypt(ph)
            digits = re.sub(r"\D", "", ph or "")[-10:]
            assert re.sub(r"\D", "", row["phone"])[-10:] == digits, (rid, row["phone"], ph)
            dob = res.get("dob") or res.get("date_of_birth") or pers.get("date_of_birth") or pers.get("dob") or ""
            if dob and dob.startswith("phi:"):
                dob = decrypt(dob)
            if dob:
                y, m, d = str(dob)[:10].split("-") if "-" in str(dob)[:5] else (None, None, None)
                if y:
                    assert row["dob"] == f"{m}/{d}/{y}", (rid, row["dob"], dob)
            else:
                assert row["dob"] == ""
            ra = mdb.re_room_assignments.find_one({"resident_id": rid, "status": "active"})
            if ra:
                p = mdb.re_properties.find_one({"id": ra["property_id"]}) or {}
                assert row["property"] == (p.get("property_name") or p.get("name") or ra["property_id"])
            else:
                assert row["property"] == "Unassigned"
            assert row["status"] == res["status"]
            print("OK", row["name"], row["dob"], row["phone"], row["property"], row["status"])


# ---------- export ----------
class TestExport:
    def test_csv(self, sa, listing):
        ids = [r["id"] for r in listing["residents"][:5]]
        before = mdb.sys_console_audit.count_documents({"action": "resident_contact_export"})
        r = requests.post(f"{API}/export", json={"resident_ids": ids, "format": "csv", "filters": {"status": "active"}}, headers=H(sa), timeout=60)
        assert r.status_code == 200, r.text
        assert r.content.startswith(b"\xef\xbb\xbf")
        assert r.headers["X-Skipped-Count"] == "0" and r.headers["X-Row-Count"] == "5"
        assert "attachment" in r.headers["Content-Disposition"]
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        assert rows[0] == ["Name", "Date of Birth", "Phone", "Property", "Status"]
        assert len(rows) == 6
        assert mdb.sys_console_audit.count_documents({"action": "resident_contact_export"}) == before + 1

    def test_pdf(self, sa, listing):
        ids = [r["id"] for r in listing["residents"]]
        r = requests.post(f"{API}/export", json={"resident_ids": ids, "format": "pdf"}, headers=H(sa), timeout=90)
        assert r.status_code == 200, r.text
        assert r.content[:5] == b"%PDF-" and r.headers["content-type"].startswith("application/pdf")
        from pypdf import PdfReader
        pdf = PdfReader(io.BytesIO(r.content))
        txt = "\n".join(p.extract_text() for p in pdf.pages)
        assert "Resident Contact List" in txt and "Confidential: contains personal information" in txt
        assert f"Page 1 of {len(pdf.pages)}" in txt
        box = pdf.pages[0].mediabox
        assert float(box.height) > float(box.width), "not portrait"
        assert "Generated" in txt

    def test_archived_skipped(self, sa, listing):
        arch = mdb.re_residents.find_one({"is_test": {"$ne": True}, "status": "archived"})
        ids = [listing["residents"][0]["id"], arch["id"]]
        r = requests.post(f"{API}/export", json={"resident_ids": ids, "format": "csv", "include_archived": False}, headers=H(sa), timeout=60)
        assert r.status_code == 200
        assert r.headers["X-Skipped-Count"] == "1" and r.headers["X-Row-Count"] == "1"
        r2 = requests.post(f"{API}/export", json={"resident_ids": ids, "format": "csv", "include_archived": True}, headers=H(sa), timeout=60)
        assert r2.headers["X-Skipped-Count"] == "0"

    def test_test_resident_excluded(self, sa, listing):
        t = mdb.re_residents.find_one({"is_test": True})
        if not t:
            pytest.skip("no test resident")
        r = requests.post(f"{API}/export", json={"resident_ids": [listing["residents"][0]["id"], t["id"]], "format": "csv"}, headers=H(sa), timeout=60)
        assert r.headers["X-Skipped-Count"] == "1"
        r = requests.post(f"{API}/export", json={"resident_ids": [t["id"]], "format": "csv"}, headers=H(sa), timeout=60)
        assert r.status_code == 422

    @pytest.mark.parametrize("body", [
        {"resident_ids": [f"x{i}" for i in range(501)], "format": "csv"},
        {"resident_ids": [], "format": "csv"},
        {"resident_ids": ["abc"], "format": "xlsx"},
    ])
    def test_422(self, sa, body):
        r = requests.post(f"{API}/export", json=body, headers=H(sa), timeout=60)
        assert r.status_code == 422, r.text
        print(r.json()["detail"])

    def test_formula_guard(self):
        from resident_contacts import safe_cell, to_csv, fmt_phone, fmt_dob
        assert safe_cell("=SUM(A1)") == "'=SUM(A1)" and safe_cell("+1") == "'+1" and safe_cell("-x") == "'-x" and safe_cell("@x") == "'@x"
        assert fmt_phone("5551234567") == "(555) 123-4567" and fmt_phone("+1 555-123-4567") == "(555) 123-4567"
        assert fmt_phone("+44 20 7946 0958") == "+44 20 7946 0958"
        assert fmt_dob("1990-02-03") == "02/03/1990"
        out = to_csv([{"name": "=cmd", "dob": "", "phone": "", "property": "Unassigned", "status": "active"}]).decode("utf-8-sig")
        assert "'=cmd" in out

    def test_audit_no_pii_and_recent(self, sa, listing):
        doc = mdb.sys_console_audit.find_one({"action": "resident_contact_export", "outcome": "allowed"}, sort=[("at", -1)])
        assert doc and doc["format"] in ("csv", "pdf") and isinstance(doc["changes"]["resident_ids"], list)
        assert doc["count"] == len(doc["changes"]["resident_ids"]) and "filters" in doc["changes"]
        assert doc["actor"] and doc["at"]
        blob = str({k: v for k, v in doc.items() if k != "_id"})
        for r in listing["residents"]:
            if re.sub(r"\D", "", r["phone"]):
                assert r["phone"] not in blob and re.sub(r"\D", "", r["phone"]) not in blob
            if r["dob"]:
                assert r["dob"] not in blob
        rec = requests.get(f"{API}/recent", headers=H(sa), timeout=30)
        assert rec.status_code == 200
        d = rec.json()["downloads"]
        assert 1 <= len(d) <= 10 and d[0]["id"] == doc["id"]


# ---------- read-only ----------
class TestReadOnly:
    def test_no_writes(self, sa, listing):
        b = snapshot()
        pb = requests.get(f"{BASE_URL}/api/problems", headers=H(sa), timeout=90).json()["total"]
        ids = [r["id"] for r in listing["residents"]]
        for f in ("csv", "pdf", "csv"):
            assert requests.post(f"{API}/export", json={"resident_ids": ids, "format": f}, headers=H(sa), timeout=90).status_code == 200
        requests.get(f"{API}/residents", params={"include_archived": "true"}, headers=H(sa), timeout=60)
        assert snapshot() == b
        assert requests.get(f"{BASE_URL}/api/problems", headers=H(sa), timeout=90).json()["total"] == pb


# ---------- RBAC ----------
class TestRBAC:
    def test_partner_403(self, partner):
        assert requests.get(f"{API}/residents", headers=H(partner), timeout=30).status_code == 403
        assert requests.get(f"{API}/recent", headers=H(partner), timeout=30).status_code == 403
        assert requests.post(f"{API}/export", json={"resident_ids": ["a"], "format": "csv"}, headers=H(partner), timeout=30).status_code == 403

    def test_unauth_401(self):
        assert requests.get(f"{API}/residents", timeout=30).status_code == 401

    def test_staff_without_perm_denied_and_logged(self, temp_staff, listing):
        assert temp_staff["token"], "temp staff sign-in failed"
        t = temp_staff["token"]
        before = mdb.sys_console_audit.count_documents({"action": "resident_contact_export", "outcome": "denied", "actor.id": temp_staff["id"]})
        assert requests.get(f"{API}/residents", headers=H(t), timeout=30).status_code == 403
        assert requests.get(f"{API}/recent", headers=H(t), timeout=30).status_code == 403
        r = requests.post(f"{API}/export", json={"resident_ids": [listing["residents"][0]["id"]], "format": "pdf"}, headers=H(t), timeout=30)
        assert r.status_code == 403
        after = mdb.sys_console_audit.count_documents({"action": "resident_contact_export", "outcome": "denied", "actor.id": temp_staff["id"]})
        assert after == before + 3
        d = mdb.sys_console_audit.find_one({"outcome": "denied", "actor.id": temp_staff["id"], "format": "pdf"})
        assert d and d["changes"]["resident_ids"] == [listing["residents"][0]["id"]]

    def test_role_grant_works(self, sa, temp_staff, listing):
        cat = requests.get(f"{BASE_URL}/api/roles", headers=H(sa), timeout=30)
        print("roles list", cat.status_code)
        rr = requests.post(f"{BASE_URL}/api/roles", json={"title": "TEST_Contacts Role", "audience": "staff", "permissions": ["export_resident_contacts"], "cards": ["cap_re_sa"]},
                           headers=H(sa), timeout=30)
        assert rr.status_code == 201, rr.text
        rid = rr.json()["id"]
        a = requests.post(f"{BASE_URL}/api/roles/{rid}/assign", json={"member_ids": [temp_staff["id"]]}, headers=H(sa), timeout=30)
        assert a.status_code == 200, a.text
        t = temp_staff["token"]
        r = requests.get(f"{API}/residents", headers=H(t), timeout=60)
        assert r.status_code == 200 and len(r.json()["residents"]) == len(listing["residents"])
        e = requests.post(f"{API}/export", json={"resident_ids": [listing["residents"][0]["id"]], "format": "csv"}, headers=H(t), timeout=60)
        assert e.status_code == 200
        requests.post(f"{BASE_URL}/api/roles/{rid}/unassign", json={"member_ids": [temp_staff["id"]]}, headers=H(sa), timeout=30)
        requests.delete(f"{BASE_URL}/api/roles/{rid}", headers=H(sa), timeout=30)
        assert requests.get(f"{API}/residents", headers=H(t), timeout=30).status_code == 403

    def test_user_perm_grant_works(self, temp_staff):
        mdb.users.update_one({"id": temp_staff["id"]}, {"$set": {"staff_permissions": ["export_resident_contacts"]}})
        try:
            assert requests.get(f"{API}/recent", headers=H(temp_staff["token"]), timeout=30).status_code == 200
        finally:
            mdb.users.update_one({"id": temp_staff["id"]}, {"$set": {"staff_permissions": []}})

    def test_perm_in_catalog(self, sa):
        r = requests.get(f"{BASE_URL}/api/roles", headers=H(sa), timeout=30)
        assert "export_resident_contacts" in r.text
