# Contract Vendors: phone+PIN sign-in (group contract_vendor), portal gate & resident scope, CV agreements (doc engine),
# hours / invoices / memos + staff review, permissions (andrew.m, partner_user), invite validation, shared login-pin for vendors.
import asyncio
import io
import os
import sys
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

BASE = (os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]).rstrip("/")
API = BASE + "/api"
VPHONE, VPIN = "(843) 555-0177", "445566"
VID = "36ac21d9-eb26-42bb-b8a8-11a05e759629"
WORKER = "5ce83c84-1d8b-4ac1-9df5-59031d1645f6"
ANDREW_ID = "073dc3c9-1f35-4593-82c6-c030ea0b349d"
PARTNER_USER_ID = "par-4b3f276e-d9d7-4a11-bed4-6cd243102a70"
S = {"hours": [], "invoices": [], "memos": [], "vendors": [], "lib": []}


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


def mdb():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def H(t):
    return {"Authorization": f"Bearer {t}"}


def _jwt(uid, email):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(now.timestamp()), "exp": now + timedelta(hours=1)},
                      os.environ["JWT_SECRET"].strip('"'), algorithm="HS256")


def vendor_sign_in():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": VPHONE, "pin": VPIN, "group": "contract_vendor"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "staff"
    return r.json()["token"]


@pytest.fixture(scope="module")
def vtok():
    return vendor_sign_in()["token"]


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    async def go():
        db = mdb()
        if S["hours"]:
            await db.cv_hours.delete_many({"id": {"$in": S["hours"]}})
        if S["invoices"]:
            await db.cv_invoices.delete_many({"id": {"$in": S["invoices"]}})
        if S["memos"]:
            await db.re_memos.delete_many({"id": {"$in": S["memos"]}})
        for vid in S["vendors"]:
            await db.cv_vendors.delete_one({"id": vid})
            await db.cv_sessions.delete_many({"vendor_id": vid})
        await db.cv_vendors.update_one({"id": VID}, {"$set": {"resident_ids": [WORKER], "status": "active"}})
    run(go())
    for lid in S["lib"]:
        requests.post(f"{API}/docs/library/{lid}/archive", headers=H(S["sa"]), json={"reason": "TEST cleanup"})


class TestSignIn:
    def test_vendor_sign_in(self):
        d = vendor_sign_in()
        assert d["kind"] == "contract_vendor" and d["token"].startswith("cv_")
        assert d["vendor"]["id"] == VID

    def test_wrong_pin_401(self):
        r = requests.post(f"{API}/auth/sign-in", json={"identifier": VPHONE, "pin": "000001", "group": "contract_vendor"})
        assert r.status_code == 401
        requests.post(f"{API}/auth/sign-in", json={"identifier": VPHONE, "pin": VPIN, "group": "contract_vendor"})  # clear attempts

    def test_staff_sign_in_still_works(self, sa):
        S["sa"] = sa
        assert requests.get(f"{API}/auth/me", headers=H(sa)).status_code == 200

    def test_cv_token_rejected_by_staff_api(self, vtok):
        assert requests.get(f"{API}/re/residents", headers=H(vtok)).status_code == 401


class TestPortal:
    def test_me(self, vtok):
        d = requests.get(f"{API}/cv/portal/me", headers=H(vtok)).json()
        assert d["onboarded"] is True and d["docs_waiting"] == 0 and d["ready"] is True

    def test_residents_only_assigned(self, vtok):
        r = requests.get(f"{API}/cv/portal/residents", headers=H(vtok))
        assert r.status_code == 200, r.text
        rs = r.json()["residents"]
        assert [x["id"] for x in rs] == [WORKER]
        bad = {"ssn", "medical", "health", "id_number", "drivers_license", "medications", "mobile_phone_enc"}
        assert not (bad & set(rs[0].keys()))

    def test_worker_detail(self, vtok):
        r = requests.get(f"{API}/cv/portal/residents/{WORKER}", headers=H(vtok))
        assert r.status_code == 200, r.text
        assert r.json()["id"] == WORKER and "employment" in r.json()

    def test_other_resident_404(self, vtok):
        r = requests.get(f"{API}/cv/portal/residents/test-video-qa-0001", headers=H(vtok))
        assert r.status_code == 404


class TestDocs:
    def test_required_library_doc_gates(self, sa, vtok):
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(100, 750, "TEST_ Contract Vendor agreement")
        c.save()
        r = requests.post(f"{API}/docs/library", headers=H(sa), files={"file": ("t.pdf", buf.getvalue(), "application/pdf")},
                          data={"title": "TEST_CV Agreement", "audience": "contract_vendor", "kind": "sign", "required": "true"})
        assert r.status_code == 201, r.text
        lid = r.json()["id"]
        S["lib"].append(lid)
        d = requests.get(f"{API}/docs/vendor", headers=H(vtok)).json()
        S["doc_list"] = d
        pend = [x for x in (d.get("documents") or d.get("pending") or []) if x.get("library_id") == lid and x.get("status") == "pending"]
        assert len(pend) == 1, d
        S["qid"] = pend[0]["id"]
        me = requests.get(f"{API}/cv/portal/me", headers=H(vtok)).json()
        assert me["docs_waiting"] == 1 and me["ready"] is False
        assert requests.get(f"{API}/cv/portal/residents", headers=H(vtok)).status_code == 403
        assert requests.post(f"{API}/cv/portal/hours", headers=H(vtok), json={"resident_id": WORKER, "date": "2026-01-05", "hours": 1}).status_code == 403
        rows = requests.get(f"{API}/cv/admin/vendors", headers=H(sa)).json()["vendors"]
        assert next(v for v in rows if v["id"] == VID)["chip"] == "Needs documents"

    def test_sign_then_open(self, vtok):
        prof = requests.get(f"{API}/docs/vendor-profile", headers=H(vtok)).json()
        if not prof.get("complete"):
            print("profile incomplete:", prof)
        r = requests.post(f"{API}/docs/vendor/{S['qid']}/sign", headers=H(vtok), json={"typed_name": "TEST_Vendor Joe", "agree": True})
        assert r.status_code == 200, r.text
        me = requests.get(f"{API}/cv/portal/me", headers=H(vtok)).json()
        assert me["docs_waiting"] == 0 and me["ready"] is True
        assert requests.get(f"{API}/cv/portal/residents", headers=H(vtok)).status_code == 200

    def test_archive(self, sa):
        r = requests.post(f"{API}/docs/library/{S['lib'][0]}/archive", headers=H(sa), json={"reason": "TEST cleanup"})
        assert r.status_code == 200, r.text
        S["lib"].clear()


class TestWork:
    def test_hours_and_review(self, sa, vtok):
        r = requests.post(f"{API}/cv/portal/hours", headers=H(vtok), json={"resident_id": WORKER, "date": "2026-01-05", "hours": 7.5, "notes": "TEST_ shift"})
        assert r.status_code == 201, r.text
        hid = r.json()["id"]
        S["hours"].append(hid)
        assert r.json()["status"] == "submitted" and r.json()["resident_name"].startswith("TEST_VendorWorker")
        assert any(x["id"] == hid for x in requests.get(f"{API}/cv/portal/hours", headers=H(vtok)).json()["hours"])
        sub = requests.get(f"{API}/cv/admin/submissions", headers=H(sa)).json()
        assert any(x["id"] == hid for x in sub["hours"])
        r = requests.post(f"{API}/cv/admin/hours/{hid}/review", headers=H(sa), json={"action": "approve"})
        assert r.status_code == 200 and r.json()["status"] == "approved"
        assert requests.post(f"{API}/cv/admin/hours/{hid}/review", headers=H(sa), json={"action": "approve"}).status_code == 409

    def test_hours_validation(self, vtok):
        assert requests.post(f"{API}/cv/portal/hours", headers=H(vtok), json={"resident_id": WORKER, "date": "2026-01-05", "hours": 25}).status_code == 422
        assert requests.post(f"{API}/cv/portal/hours", headers=H(vtok), json={"resident_id": "test-video-qa-0001", "date": "2026-01-05", "hours": 2}).status_code == 404

    def test_invoice_return_needs_note(self, sa, vtok):
        r = requests.post(f"{API}/cv/portal/invoices", headers=H(vtok), json={"resident_id": WORKER, "period_start": "2026-01-01", "period_end": "2026-01-07",
                                                                              "amount": 420.5, "description": "TEST_ invoice"})
        assert r.status_code == 201, r.text
        iid = r.json()["id"]
        S["invoices"].append(iid)
        bad = requests.post(f"{API}/cv/portal/invoices", headers=H(vtok), json={"resident_id": WORKER, "period_start": "2026-01-08", "period_end": "2026-01-01", "amount": 1})
        assert bad.status_code == 422
        assert requests.post(f"{API}/cv/admin/invoices/{iid}/review", headers=H(sa), json={"action": "return"}).status_code == 422
        r = requests.post(f"{API}/cv/admin/invoices/{iid}/review", headers=H(sa), json={"action": "return", "note": "TEST_ wrong amount"})
        assert r.status_code == 200 and r.json()["status"] == "returned" and r.json()["review_note"] == "TEST_ wrong amount"
        assert any(x["id"] == iid and x["status"] == "returned" for x in requests.get(f"{API}/cv/portal/invoices", headers=H(vtok)).json()["invoices"])

    def test_nothing_to_finance(self):
        async def go():
            return await mdb().fin_bills.count_documents({"cv_invoice_id": {"$in": S["invoices"]}}) if S["invoices"] else 0
        assert run(go()) == 0

    def test_memo_and_reply(self, sa, vtok):
        r = requests.post(f"{API}/cv/portal/memos", headers=H(vtok), json={"resident_id": WORKER, "subject": "TEST_ memo", "body": "TEST_ body"})
        assert r.status_code == 201, r.text
        m = r.json()
        S["memos"].append(m["id"])
        assert m["from_kind"] == "vendor" and m["sms"]["status"] != "not_requested"  # texted by default
        board = requests.get(f"{API}/re/memos", headers=H(sa), params={"resident_id": WORKER}).json()["memos"]
        assert any(x["id"] == m["id"] for x in board)
        r = requests.post(f"{API}/cv/portal/memos/{m['id']}/replies", headers=H(vtok), json={"body": "TEST_ reply", "send_text": False})
        assert r.status_code == 201 and r.json()["sms_status"] == "not_requested"
        mine = requests.get(f"{API}/cv/portal/memos", headers=H(vtok), params={"resident_id": WORKER}).json()["memos"]
        got = next(x for x in mine if x["id"] == m["id"])
        assert len(got["replies"]) == 1 and "sms" not in got

    def test_memo_send_text_false(self, vtok):
        r = requests.post(f"{API}/cv/portal/memos", headers=H(vtok), json={"resident_id": WORKER, "subject": "TEST_ memo2", "body": "x", "send_text": False})
        assert r.status_code == 201
        S["memos"].append(r.json()["id"])
        assert r.json()["sms"]["status"] == "not_requested"


class TestPerms:
    def test_andrew_403(self):
        t = _jwt(ANDREW_ID, "andrew.m@theexchangealliance.com")
        for p in ("/cv/admin/vendors", "/cv/admin/submissions", "/cv/admin/residents"):
            assert requests.get(API + p, headers=H(t)).status_code == 403, p
        assert requests.patch(f"{API}/cv/admin/vendors/{VID}", headers=H(t), json={"resident_ids": []}).status_code == 403

    def test_partner_user_403(self):
        t = _jwt(PARTNER_USER_ID, "x@partner.desk")
        r = requests.get(f"{API}/cv/admin/vendors", headers=H(t))
        assert r.status_code in (401, 403), r.text

    def test_vendor_token_blocked_on_admin(self, vtok):
        assert requests.get(f"{API}/cv/admin/vendors", headers=H(vtok)).status_code == 401

    def _invite(self, sa, **kw):
        body = {"name": "TEST_CV Invitee", "company": "TEST_Co", "phone": "(843) 555-0161", "email": "", "pin": "135790",
                "pin_confirm": "135790", "resident_ids": [], "portal_url": BASE, **kw}
        return requests.post(f"{API}/cv/admin/vendors", headers=H(sa), json=body)

    def test_invite_mismatch_422(self, sa):
        assert self._invite(sa, pin_confirm="135791").status_code == 422

    def test_invite_dup_vendor_and_staff_409(self, sa):
        assert self._invite(sa, phone=VPHONE).status_code == 409
        assert self._invite(sa, phone="+18434242655").status_code == 409  # staff mobile

    def test_invite_dup_resident_409(self, sa):
        async def go():
            from resident_engine.common import decrypt
            x = await mdb().re_residents.find_one({"status": "active", "mobile_phone_enc": {"$nin": [None, ""]}}, {"_id": 0, "mobile_phone_enc": 1})
            return decrypt(x["mobile_phone_enc"]) if x else None
        ph = run(go())
        if not ph:
            pytest.skip("no resident phone")
        assert self._invite(sa, phone=ph).status_code == 409

    def test_invite_ok_and_pin_redacted(self, sa):
        r = self._invite(sa)
        assert r.status_code == 201, r.text
        d = r.json()
        S["vendors"].append(d["id"])
        assert d["chip"] == "No residents assigned" and d["has_pin"] is True and "pin_hash" not in d
        async def go():
            return await mdb().sms_dispatch_audit.find_one({"category": "vendor_invite", "recipient_name": "TEST_CV Invitee"}, {"_id": 0}, sort=[("at", -1)])
        row = run(go())
        assert row, "no SMS audit row"
        assert "135790" not in row["message_preview"] and "••••••" in row["message_preview"], row["message_preview"]
        s = requests.post(f"{API}/auth/sign-in", json={"identifier": "(843) 555-0161", "pin": "135790", "group": "contract_vendor"})
        assert s.status_code == 200 and s.json()["kind"] == "contract_vendor"
        me = requests.get(f"{API}/cv/portal/me", headers=H(s.json()["token"])).json()
        assert me["onboarded"] is False
        assert requests.get(f"{API}/cv/portal/residents", headers=H(s.json()["token"])).status_code == 403

    def test_remove_residents_revokes(self, sa, vtok):
        r = requests.patch(f"{API}/cv/admin/vendors/{VID}", headers=H(sa), json={"resident_ids": []})
        assert r.status_code == 200 and r.json()["chip"] == "No residents assigned"
        assert requests.get(f"{API}/cv/portal/residents", headers=H(vtok)).json()["residents"] == []
        assert requests.get(f"{API}/cv/portal/residents/{WORKER}", headers=H(vtok)).status_code == 404
        r = requests.patch(f"{API}/cv/admin/vendors/{VID}", headers=H(sa), json={"resident_ids": [WORKER]})
        assert r.status_code == 200 and r.json()["chip"] == "Can sign in"

    def test_login_pin_shared(self, sa):
        r = requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "contract_vendor", "id": VID, "login": VPHONE, "pin": VPIN,
                                                                           "pin_confirm": VPIN, "source": "TEST"})
        assert r.status_code == 200, r.text
        assert r.json()["kind"] == "contract_vendor" and r.json()["has_pin"] is True
        assert vendor_sign_in()["kind"] == "contract_vendor"

    def test_login_pin_dup_409(self, sa):
        r = requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "contract_vendor", "id": VID, "login": "+18434242655", "pin": VPIN,
                                                                           "pin_confirm": VPIN, "source": "TEST"})
        assert r.status_code == 409


class TestRegression:
    # resident Life Pass sees the vendor memo as unread (memo gate) and can reply; doc engine library/grid accept the new audience
    def test_resident_sees_vendor_memo_and_replies(self, sa):
        vt = vendor_sign_in()["token"]
        m = requests.post(f"{API}/cv/portal/memos", headers=H(vt), json={"resident_id": WORKER, "subject": "TEST_ gate memo", "body": "x", "send_text": False}).json()
        S["memos"].append(m["id"])
        r = requests.post(f"{API}/re/residents/{WORKER}/portal-token", headers=H(sa))
        assert r.status_code == 201, r.text
        tok = r.json()["token"]
        un = requests.get(f"{API}/re/portal/memos/unread", params={"token": tok})
        assert un.status_code == 200, un.text
        assert any(x["id"] == m["id"] for x in un.json()["memos"]), un.json()
        rp = requests.post(f"{API}/re/lp/portal/resident/memos/{m['id']}/reply", params={"token": tok}, json={"body": "TEST_ resident reply"})
        if rp.status_code == 404:
            rp = requests.post(f"{API}/lp/portal/resident/memos/{m['id']}/reply", params={"token": tok}, json={"body": "TEST_ resident reply"})
        assert rp.status_code == 200, rp.text
        got = next(x for x in requests.get(f"{API}/cv/portal/memos", headers=H(vt)).json()["memos"] if x["id"] == m["id"])
        assert got["replies"][-1]["by_kind"] == "resident"

    def test_doc_engine_audience(self, sa):
        lib = requests.get(f"{API}/docs/library", headers=H(sa), params={"audience": "contract_vendor"})
        assert lib.status_code == 200, lib.text
        g = requests.get(f"{API}/docs/grid", headers=H(sa), params={"audience": "contract_vendor"})
        assert g.status_code == 200, g.text
        assert requests.get(f"{API}/docs/grid", headers=H(sa), params={"audience": "resident"}).status_code == 200
