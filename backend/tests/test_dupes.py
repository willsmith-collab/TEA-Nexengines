# Duplicate Records (SA Controls) — /api/dupes find / linked / hard delete / RBAC / audit. Only synthetic TEST_Dupe data is deleted.
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

FE = dotenv_values("/app/frontend/.env")
BE = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or FE["REACT_APP_BACKEND_URL"]).rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(BE["MONGO_URL"])[BE["DB_NAME"]]
TAG = uuid.uuid4().hex[:6]
NOW = datetime.now(timezone.utc)
ISO = NOW.isoformat()

R1, R2 = f"TEST_dupe_res_a_{TAG}", f"TEST_dupe_res_b_{TAG}"
NOTE_RES = f"TEST_dupe_res_n_{TAG}"
N1, N2 = f"TEST_dupe_note_a_{TAG}", f"TEST_dupe_note_b_{TAG}"
D1, D2 = f"TEST_dupe_doc_a_{TAG}", f"TEST_dupe_doc_b_{TAG}"
C1, C2 = f"TEST_dupe_chk_a_{TAG}", f"TEST_dupe_chk_b_{TAG}"
P1, P2 = f"TEST_dupe_par_a_{TAG}", f"TEST_dupe_par_b_{TAG}"
S1, S2 = f"TEST_dupe_stf_a_{TAG}", f"TEST_dupe_stf_b_{TAG}"
TMP = f"TEST_dupe_tmp_{TAG}"
TX1, TX2, TXN = f"TEST_dupe_tx1_{TAG}", f"TEST_dupe_tx2_{TAG}", f"TEST_dupe_txn_{TAG}"
PAYOUT = f"TEST_dupe_payout_{TAG}"


def sign_in(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def mint(uid, email):
    return jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(NOW.timestamp()) - 5, "exp": NOW + timedelta(days=1)},
                      BE["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module", autouse=True)
def seed():
    name = ("TEST_Dupe", f"Res{TAG}")
    for rid, t in ((R1, ISO), (R2, (NOW + timedelta(seconds=5)).isoformat())):
        db.re_residents.insert_one({"id": rid, "first_name": name[0], "last_name": name[1], "status": "active", "is_test": True, "created_at": t})
    db.re_residents.insert_one({"id": NOTE_RES, "first_name": "TEST_Dupe", "last_name": f"Notes{TAG}", "status": "active", "is_test": True, "created_at": ISO})
    db.fin_transactions.insert_many([{"id": TX1, "resident_id": R2, "amount": 10, "created_at": ISO},
                                     {"id": TXN, "resident_id": NOTE_RES, "reference_id": N2, "amount": 5, "created_at": ISO}])
    db.re_case_notes.insert_many([{"id": n, "resident_id": NOTE_RES, "body": "TEST dupe note, same text!", "category": "general", "created_at": ISO} for n in (N1, N2)])
    db.re_documents.insert_many([{"id": d, "resident_id": NOTE_RES, "file_name": f"test_dupe_{TAG}.pdf", "size_bytes": 1234, "status": "active", "uploaded_at": ISO} for d in (D1, D2)])
    db.re_check_ins.insert_many([{"id": C1, "resident_id": NOTE_RES, "occurred_at": ISO, "type": "test_dupe", "status": "pass", "created_at": ISO},
                                 {"id": C2, "resident_id": NOTE_RES, "occurred_at": ISO, "type": "test_dupe", "status": "pass", "created_at": ISO, "payout_id": PAYOUT}])
    db.fin_session_payouts.insert_one({"id": PAYOUT, "amount": 1, "created_at": ISO})
    db.fin_transactions.insert_one({"id": TX2, "reference_id": PAYOUT, "amount": 1, "created_at": ISO})
    db.par_partners.insert_many([{"id": p, "first_name": "TEST_Dupe", "last_name": f"Par{TAG}", "email": f"{p.lower()}@test.local", "status": "pending", "created_at": ISO} for p in (P1, P2)])
    db.users.insert_one({"id": f"par-{P2}", "email": f"test_dupe_par2_{TAG}@test.local", "name": "TEST_Dupe par", "role": "partner_user", "status": "active"})
    db.par_assignments.insert_one({"id": f"TEST_dupe_asg_{TAG}", "partner_id": P2})
    for s in (S1, S2):
        db.users.insert_one({"id": s, "email": f"{s.lower()}@test.local", "name": f"TEST_Dupe Staff{TAG}", "role": "staff", "status": "active", "created_at": ISO})
    db.users.insert_one({"id": TMP, "email": f"{TMP.lower()}@test.local", "name": "TEST Dupe Tmp", "role": "staff", "status": "active",
                         "staff_permissions": [], "card_access": {"cap_re_sa": "edit"}, "visible_cards": ["cap_re_sa"], "created_at": ISO})
    yield
    ids = [R1, R2, NOTE_RES]
    for c in db.list_collection_names():
        if c not in ("sys_console_audit",):
            db[c].delete_many({"resident_id": {"$in": ids}})
    db.re_residents.delete_many({"id": {"$in": ids}})
    db.fin_transactions.delete_many({"id": {"$in": [TX1, TX2, TXN]}})
    db.fin_session_payouts.delete_many({"id": PAYOUT})
    db.par_partners.delete_many({"id": {"$in": [P1, P2]}})
    db.par_assignments.delete_many({"partner_id": {"$in": [P1, P2]}})
    db.users.delete_many({"id": {"$in": [S1, S2, TMP, f"par-{P1}", f"par-{P2}"]}})
    db.sys_console_audit.delete_many({"actor.id": TMP})
    db.sys_console_audit.delete_many({"target_id": {"$in": [R2, N2, D2, f"re_check_ins:{C2}", P2, S2]}})


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": "Bearer " + sign_in("qa.sa@theexchangealliance.org", "246810")["token"]}


def group_with(sa, kind, a, b):
    r = requests.get(f"{API}/dupes/{kind}", headers=sa, timeout=60)
    assert r.status_code == 200, r.text
    return next((g for g in r.json()["groups"] if {a, b} <= {x["id"] for x in g["records"]}), None)


def delete(h, kind, keep, gone, confirm="DELETE"):
    return requests.post(f"{API}/dupes/delete", headers=h, json={"kind": kind, "keep_id": keep, "delete_id": gone, "confirm": confirm}, timeout=60)


class TestFind:
    def test_summary(self, sa):
        r = requests.get(f"{API}/dupes", headers=sa, timeout=90)
        assert r.status_code == 200, r.text
        k = r.json()["kinds"]
        assert set(k) == {"resident", "document", "note", "checkin", "staff", "partner"}
        assert all(isinstance(v, int) for v in k.values())
        assert k["resident"] >= 1 and k["partner"] >= 1 and k["staff"] >= 1

    @pytest.mark.parametrize("kind,a,b,match", [("resident", R1, R2, "same name"), ("note", N1, N2, "same text, same day"),
                                                ("document", D1, D2, "same file for the same resident"),
                                                ("checkin", f"re_check_ins:{C1}", f"re_check_ins:{C2}", "same check-in entered twice"),
                                                ("partner", P1, P2, None), ("staff", S1, S2, "same name")])
    def test_groups(self, sa, kind, a, b, match):
        g = group_with(sa, kind, a, b)
        assert g, f"{kind} synthetic dupes not grouped"
        if match:
            assert g["match"] == match

    def test_bad_kind(self, sa):
        assert requests.get(f"{API}/dupes/bogus", headers=sa).status_code == 422

    def test_linked_resident(self, sa):
        r = requests.get(f"{API}/dupes/resident/linked/{R2}", headers=sa)
        assert r.status_code == 200
        assert r.json()["linked"].get("re_residents") == 1 and r.json()["linked"].get("fin_transactions") == 1

    def test_linked_checkin_payout(self, sa):
        l = requests.get(f"{API}/dupes/checkin/linked/re_check_ins:{C2}", headers=sa).json()["linked"]
        assert l.get("re_check_ins") == 1 and l.get("fin_transactions") == 1 and l.get("fin_session_payouts") == 1


class TestValidation:
    def test_confirm_required(self, sa):
        r = delete(sa, "resident", R1, R2, "delete")
        assert r.status_code == 422 and db.re_residents.count_documents({"id": R2}) == 1

    def test_same_id(self, sa):
        assert delete(sa, "resident", R1, R1).status_code == 422

    def test_not_same_group(self, sa):
        r = delete(sa, "resident", R1, NOTE_RES)
        assert r.status_code == 422 and db.re_residents.count_documents({"id": NOTE_RES}) == 1


class TestRBAC:
    def test_partner_403(self):
        d = sign_in("qa.partner@theexchangealliance.org", "123456")
        h = {"Authorization": "Bearer " + d["token"]}
        assert requests.get(f"{API}/dupes", headers=h).status_code == 403
        assert delete(h, "resident", R1, R2).status_code == 403

    def test_staff_without_perm_403_audited(self):
        h = {"Authorization": "Bearer " + mint(TMP, f"{TMP.lower()}@test.local")}
        r = requests.get(f"{API}/dupes", headers=h)
        assert r.status_code == 403, r.text
        assert db.sys_console_audit.count_documents({"actor.id": TMP, "action": "duplicate_hard_delete_denied"}) >= 1

    def test_staff_with_perm_view_only_cannot_post(self):
        db.users.update_one({"id": TMP}, {"$set": {"staff_permissions": ["hard_delete_duplicates"], "card_access": {"cap_re_sa": "view"}}})
        h = {"Authorization": "Bearer " + mint(TMP, f"{TMP.lower()}@test.local")}
        assert requests.get(f"{API}/dupes/staff", headers=h).status_code == 200
        r = delete(h, "staff", S1, S2)
        assert r.status_code == 403, r.text
        assert db.users.count_documents({"id": S2}) == 1

    def test_staff_with_perm_edit_deletes(self):
        db.users.update_one({"id": TMP}, {"$set": {"staff_permissions": ["hard_delete_duplicates"], "card_access": {"cap_re_sa": "edit"}}})
        h = {"Authorization": "Bearer " + mint(TMP, f"{TMP.lower()}@test.local")}
        r = delete(h, "staff", S1, S2)
        assert r.status_code == 200, r.text
        assert db.users.count_documents({"id": S2}) == 0 and db.users.count_documents({"id": S1}) == 1


class TestDelete:
    def test_resident(self, sa):
        r = delete(sa, "resident", R1, R2)
        assert r.status_code == 200, r.text
        assert r.json()["removed"].get("fin_transactions") == 1
        assert db.re_residents.count_documents({"id": R2}) == 0 and db.fin_transactions.count_documents({"id": TX1}) == 0
        assert db.re_residents.count_documents({"id": R1}) == 1
        assert group_with(sa, "resident", R1, R2) is None
        a = db.sys_console_audit.find_one({"action": "duplicate_hard_delete", "target_id": R2})
        assert a and a["changes"]["kept_id"] == R1 and a["changes"]["deleted_id"] == R2 and a["changes"]["removed"]["re_residents"] == 1

    def test_note(self, sa):
        assert delete(sa, "note", N1, N2).status_code == 200
        assert db.re_case_notes.count_documents({"id": N2}) == 0 and db.re_case_notes.count_documents({"id": N1}) == 1
        assert db.fin_transactions.count_documents({"id": TXN}) == 0

    def test_document(self, sa):
        assert delete(sa, "document", D1, D2).status_code == 200
        assert db.re_documents.count_documents({"id": D2}) == 0 and db.re_documents.count_documents({"id": D1}) == 1

    def test_checkin(self, sa):
        assert delete(sa, "checkin", f"re_check_ins:{C1}", f"re_check_ins:{C2}").status_code == 200
        assert db.re_check_ins.count_documents({"id": C2}) == 0 and db.re_check_ins.count_documents({"id": C1}) == 1
        assert db.fin_transactions.count_documents({"id": TX2}) == 0 and db.fin_session_payouts.count_documents({"id": PAYOUT}) == 0

    def test_partner(self, sa):
        r = delete(sa, "partner", P1, P2)
        assert r.status_code == 200, r.text
        assert db.par_partners.count_documents({"id": P2}) == 0 and db.users.count_documents({"id": f"par-{P2}"}) == 0
        assert db.par_assignments.count_documents({"partner_id": P2}) == 0 and db.par_partners.count_documents({"id": P1}) == 1

    def test_recent_log(self, sa):
        r = requests.get(f"{API}/dupes/log/recent", headers=sa)
        assert r.status_code == 200
        ids = {x["changes"]["deleted_id"] for x in r.json()["rows"]}
        assert {R2, N2, D2, P2} <= ids
