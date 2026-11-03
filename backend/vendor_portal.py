"""Contract Vendors — employers who hire TEA residents. Own portal (/vendor), phone + 6-digit PIN sign-in through the shared
/api/auth/sign-in, residents assigned by staff, required Contract Vendor agreements before any resident data, hours / invoices
for staff review, and memos to their workers (texted by default)."""
import re
import secrets
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from resident_engine.access import has
from resident_engine.common import decrypt, encrypt, new_id
from resident_engine.lifepass_pin import e164, phone_hash
from resident_engine.portal import _hash

V, SESS, HOURS, INV = "cv_vendors", "cv_sessions", "cv_hours", "cv_invoices"
AUD = "contract_vendor"
PERM = "manage_contract_vendors"
PORTAL_CARDS = {"workers": "My workers", "hours": "Hours", "invoices": "Invoices", "messages": "Memos", "docs": "Agreements"}
PORTAL_DEFAULT = ["workers", "docs"]


def portal_cards(v: dict) -> list:
    cards = v["portal_cards"] if v.get("portal_cards") is not None else list(PORTAL_DEFAULT)
    return [*cards, "timesheets"] if "timesheets" not in cards else cards  # Submit Hours is on for every vendor


def staff_guard(get_user):
    async def dep(user=Depends(get_user)):
        if user.get("role") in ("partner_user", "resident") or not has(user, PERM):
            raise HTTPException(status_code=403, detail="You don't have permission to manage contract vendors")
        return user
    return dep


def need(v: dict, *cards: str) -> None:
    if not set(cards) & set(portal_cards(v)):
        raise HTTPException(status_code=403, detail="This card isn't turned on for your account")
SAFE_RES = {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "current_phase": 1, "intake_date": 1,
            "email": 1, "mobile_phone_enc": 1, "housing": 1, "case_manager": 1, "platform_id": 1}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def rname(x: dict) -> str:
    return f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()


def fmt_phone(p: Optional[str]) -> str:
    d = re.sub(r"\D", "", p or "")[-10:]
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else (p or "")


async def vendor_session(db, v: dict) -> dict:
    token = f"cv_{secrets.token_urlsafe(32)}"
    await db[SESS].insert_one({"id": new_id(), "vendor_id": v["id"], "token_hash": _hash(token), "created_at": _now(), "revoked_at": None})
    await db[V].update_one({"id": v["id"]}, {"$set": {"last_login_at": _now()}})
    return {"kind": AUD, "token": token, "vendor": {"id": v["id"], "name": v.get("name"), "company": v.get("company")}}


async def vendor_for_token(db, token: str, request=None) -> dict:
    if not token.startswith("cv_"):
        raise HTTPException(status_code=401, detail="Sign in again")
    s = await db[SESS].find_one({"token_hash": _hash(token), "revoked_at": None}, {"_id": 0})
    v = await db[V].find_one({"id": s["vendor_id"]}, {"_id": 0, "pin_hash": 0}) if s else None
    if not v or v.get("status") != "active":
        raise HTTPException(status_code=401, detail="Sign in again")
    if s.get("login_as"):
        from login_as import active, tag  # noqa: PLC0415
        la = await active(db, s["login_as"])
        tag(request, la)
        v = {**v, "login_as_by": la["by"]}
    return v


def vendor_dep(db):
    async def dep(request: Request, authorization: str = Header(""), token: str = ""):
        return await vendor_for_token(db, (authorization.split(" ", 1)[1] if authorization.lower().startswith("bearer ") else "") or token, request)
    return dep


async def docs_waiting(db, vid: str) -> int:
    from doc_engine.packs import LIB, REQ, ensure  # noqa: PLC0415
    await ensure(db, AUD, vid)
    live = [d["id"] async for d in db[LIB].find({"status": "active", "audience": AUD}, {"_id": 0, "id": 1})]
    return await db[REQ].count_documents({"person_type": AUD, "person_id": vid, "status": "pending", "library_id": {"$in": live}}) if live else 0


def chip(v: dict, waiting: int) -> str:
    if v.get("status") != "active":
        return "Inactive"
    if waiting:
        return "Needs documents"
    if not v.get("resident_ids"):
        return "No residents assigned"
    return "Can sign in"


class InviteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    company: str = Field(min_length=1, max_length=160)
    phone: str
    email: str = ""
    pin: str
    pin_confirm: str
    resident_ids: List[str] = []
    portal_url: str


class EditIn(BaseModel):
    name: Optional[str] = None
    company: Optional[str] = None
    email: Optional[str] = None
    status: Optional[str] = None
    resident_ids: Optional[List[str]] = None
    portal_cards: Optional[List[str]] = None


class ReviewIn(BaseModel):
    action: str
    note: str = ""


class OnboardIn(BaseModel):
    company: str = Field(min_length=1, max_length=160)
    contact_name: str = Field(min_length=1, max_length=120)
    phone: str
    email: str
    address: str = Field(min_length=3, max_length=300)
    payment_method: str = "check"
    tax_id: str = ""


class HoursIn(BaseModel):
    resident_id: str
    date: str
    hours: float = Field(gt=0, le=24)
    notes: str = Field("", max_length=500)


class InvoiceIn(BaseModel):
    resident_id: str
    period_start: str
    period_end: str
    amount: float = Field(gt=0, le=100000)
    description: str = Field("", max_length=1000)


class MemoIn(BaseModel):
    resident_id: str
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    send_text: bool = True


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    send_text: bool = True


def build(db, get_user, sms, login_pin) -> APIRouter:
    r = APIRouter(prefix="/cv", tags=["contract-vendors"])
    me_dep = vendor_dep(db)

    def staff_ok(user: dict) -> dict:
        if user.get("role") in ("partner_user", "resident") or not has(user, PERM):
            raise HTTPException(status_code=403, detail="You don't have permission to manage contract vendors")
        return user

    async def staff(user=Depends(get_user)):
        return staff_ok(user)

    async def names(ids: list) -> dict:
        return {x["id"]: f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
                async for x in db.re_residents.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})}

    async def text(phone: Optional[str], body: str, who: str, category: str, redact: Optional[str] = None) -> str:
        if not phone:
            return "no_phone"
        try:
            out = await sms.send(recipient_phone=e164(phone), recipient_name=who, message_body=body, category=category, actor_email="system", redact=redact)
            return (out or {}).get("status", "sent")
        except Exception:  # noqa: BLE001
            return "error"

    async def row(v: dict) -> dict:
        from login_pin import pin_status  # noqa: PLC0415
        waiting = await docs_waiting(db, v["id"])
        nm = await names(v.get("resident_ids") or [])
        return {**{k: x for k, x in v.items() if k not in ("pin_hash", "mobile_phone_enc", "mobile_phone_hash")}, **pin_status(AUD, v),
                "phone": decrypt(v["mobile_phone_enc"]) if v.get("mobile_phone_enc") else None,
                "residents": [{"id": i, "name": nm.get(i, "Removed resident")} for i in v.get("resident_ids") or []],
                "docs_waiting": waiting, "chip": chip(v, waiting), "portal_cards": portal_cards(v)}

    async def clean_residents(ids: list) -> list:
        ids = list(dict.fromkeys(ids))
        ok = {x["id"] async for x in db.re_residents.find({"id": {"$in": ids}, "status": {"$nin": ["archived", "exited"]}}, {"_id": 0, "id": 1})}
        bad = [i for i in ids if i not in ok]
        if bad:
            raise HTTPException(status_code=422, detail="Only current residents can be assigned")
        return ids

    # ── Staff ──
    @r.get("/admin/vendors")
    async def list_vendors(user=Depends(staff)):
        return {"vendors": [await row(v) async for v in db[V].find({}, {"_id": 0}).sort("created_at", -1)]}

    @r.get("/admin/residents")
    async def resident_picker(user=Depends(staff)):
        return {"residents": [{"id": x["id"], "name": f"{x.get('preferred_name') or x['first_name']} {x['last_name']}".strip(), "status": x["status"]}
                              async for x in db.re_residents.find({"status": {"$nin": ["archived", "exited"]}, "first_name": {"$not": {"$regex": "^TEST", "$options": "i"}}},
                                                                  {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1}).sort("last_name", 1)]}

    @r.post("/admin/vendors", status_code=201)
    async def invite(body: InviteIn, user=Depends(staff)):
        phone = e164(body.phone)
        if not (body.pin.isdigit() and len(body.pin) == 6) or body.pin != body.pin_confirm:
            raise HTTPException(status_code=422, detail="PIN must be 6 digits and both PINs must match")
        if await login_pin.login_taken(phone, AUD, ""):
            raise HTTPException(status_code=409, detail="That mobile number is already used by another account")
        if not re.match(r"^https?://", body.portal_url):
            raise HTTPException(status_code=422, detail="Bad portal address")
        email = body.email.strip().lower()
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise HTTPException(status_code=422, detail="Enter a valid email or leave it blank")
        vid, ts = new_id(), _now()
        rids = await clean_residents(body.resident_ids)
        who = {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")}
        await db[V].insert_one({"id": vid, "name": body.name.strip(), "company": body.company.strip(), "email": email, "status": "active",
                                "resident_ids": rids, "fin_vendor_id": None, "onboarded_at": None,
                                "created_at": ts, "created_by": who, "updated_at": ts})
        try:
            await login_pin.apply_for(AUD, vid, phone, body.pin, body.pin_confirm, "vendor_invite", user)
        except HTTPException:
            await db[V].update_one({"id": vid}, {"$set": {"status": "inactive", "invite_failed": True}})
            raise
        url = body.portal_url.rstrip("/") + "/vendor/login"
        st = await text(phone, f"TEA: Hi {body.name.split()[0]}, you're set up as a Contract Vendor. Sign in at {url} · Mobile number: {fmt_phone(phone)} · PIN: {body.pin}. "
                               f"First time in, you'll add your business details and sign your agreements.", body.name, "vendor_invite", redact=body.pin)
        return {**await row(await db[V].find_one({"id": vid}, {"_id": 0})), "sms_status": st}

    @r.patch("/admin/vendors/{vid}")
    async def edit(vid: str, body: EditIn, user=Depends(staff)):
        v = await db[V].find_one({"id": vid}, {"_id": 0})
        if not v:
            raise HTTPException(status_code=404, detail="Vendor not found")
        upd = {k: x.strip() for k, x in body.model_dump(exclude_unset=True).items() if isinstance(x, str) and x is not None}
        if any(k in upd and not upd[k] for k in ("name", "company")):
            raise HTTPException(status_code=422, detail="Name and company can't be blank")
        if "status" in upd and upd["status"] not in ("active", "inactive"):
            raise HTTPException(status_code=422, detail="Status must be active or inactive")
        if "email" in upd:
            upd["email"] = upd["email"].lower()
        if body.resident_ids is not None:
            upd["resident_ids"] = await clean_residents(body.resident_ids)
        if body.portal_cards is not None:
            if user.get("role") != "super_admin":
                raise HTTPException(status_code=403, detail="Only a Super Admin can change a vendor's cards")
            bad = [c for c in body.portal_cards if c not in PORTAL_CARDS]
            if bad:
                raise HTTPException(status_code=422, detail=f"Unknown card: {bad[0]}")
            upd["portal_cards"] = [c for c in PORTAL_CARDS if c in body.portal_cards]
        if "status" in upd:
            await db.users.update_one({"id": f"cv-{vid}"}, {"$set": {"status": "active" if upd["status"] == "active" else "disabled"}})
        if upd.get("status") == "inactive":
            await db[SESS].update_many({"vendor_id": vid, "revoked_at": None}, {"$set": {"revoked_at": _now()}})
        await db[V].update_one({"id": vid}, {"$set": {**upd, "updated_at": _now()}})
        await db.sys_console_audit.insert_one({"id": new_id(), "at": _now(), "actor": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")},
                                               "target_kind": AUD, "target_id": vid, "target_label": v.get("name"), "action": "updated",
                                               "changes": {k: {"from": v.get(k), "to": upd[k]} for k in upd if v.get(k) != upd[k]}})
        return await row(await db[V].find_one({"id": vid}, {"_id": 0}))

    @r.get("/admin/submissions")
    async def submissions(status: str = "submitted", user=Depends(staff)):
        flt = {} if status == "all" else {"status": status}
        hrs = await db[HOURS].find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)
        inv = await db[INV].find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)
        return {"hours": hrs, "invoices": inv}

    @r.post("/admin/{kind}/{sid}/review")
    async def review(kind: str, sid: str, body: ReviewIn, user=Depends(staff)):
        coll = {"hours": HOURS, "invoices": INV}.get(kind)
        if not coll or body.action not in ("approve", "return"):
            raise HTTPException(status_code=422, detail="Approve or return an hours entry or invoice")
        if body.action == "return" and not body.note.strip():
            raise HTTPException(status_code=422, detail="Say why you're sending it back")
        res = await db[coll].update_one({"id": sid, "status": "submitted"}, {"$set": {"status": "approved" if body.action == "approve" else "returned",
                                                                                     "review_note": body.note.strip(), "reviewed_at": _now(),
                                                                                     "reviewed_by": {"id": user.get("id"), "name": user.get("name")}}})
        if not res.modified_count:
            if not await db[coll].find_one({"id": sid}, {"_id": 1}):
                raise HTTPException(status_code=404, detail="Not found")
            raise HTTPException(status_code=409, detail="Already reviewed")
        return await db[coll].find_one({"id": sid}, {"_id": 0})

    # ── Vendor portal ──
    async def gate(v: dict) -> None:
        if not v.get("onboarded_at"):
            raise HTTPException(status_code=403, detail="Add your business details first")
        if await docs_waiting(db, v["id"]):
            raise HTTPException(status_code=403, detail="Sign your Contract Vendor agreements first")

    async def mine(v: dict, rid: str) -> dict:
        await gate(v)
        fresh = await db[V].find_one({"id": v["id"]}, {"_id": 0, "resident_ids": 1}) or {}
        if rid not in (fresh.get("resident_ids") or []):
            raise HTTPException(status_code=404, detail="Resident not found")
        res = await db.re_residents.find_one({"id": rid}, SAFE_RES)
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        return res

    async def card(x: dict) -> dict:
        from doc_engine.profiles import resident_info  # noqa: PLC0415
        info = await resident_info(db, x["id"])
        return {"id": x["id"], "name": f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip(), "first_name": x.get("first_name"),
                "preferred_name": x.get("preferred_name"), "last_name": x.get("last_name"), "status": x.get("status"), "phase": x.get("current_phase"),
                "phone": decrypt(x["mobile_phone_enc"]) if x.get("mobile_phone_enc") else None, "email": x.get("email"),
                "house": info.get("house"), "room": info.get("room"), "case_manager": info.get("case_manager"), "platform_id": info.get("platform_id"),
                "dob": info.get("dob"), "emergency_contact": info.get("emergency_contact"), "move_in": info.get("move_in")}

    @r.get("/portal/me")
    async def me(v=Depends(me_dep)):
        waiting = await docs_waiting(db, v["id"])
        return {"vendor": {k: v.get(k) for k in ("id", "name", "company", "email", "fin_vendor_id", "onboarded_at")}, "login_as_by": v.get("login_as_by"),
                "onboarded": bool(v.get("onboarded_at")), "docs_waiting": waiting, "residents": len(v.get("resident_ids") or []),
                "ready": bool(v.get("onboarded_at")) and not waiting, "portal_cards": portal_cards(v), "platform_cards": await platform_cards(v)}

    async def platform_cards(v: dict) -> list:
        import card_access as ca  # noqa: PLC0415
        from roles import vendor_access  # noqa: PLC0415
        u = await db.users.find_one({"id": f"cv-{v['id']}"}, {"_id": 0, "card_access": 1}) or {}
        access = vendor_access(u)
        return [{"id": c["id"], "label": c["label"], "level": access[c["id"]]} for c in await ca.all_cards(db) if c["id"] in access]

    @r.post("/portal/desk")
    async def desk(v=Depends(me_dep)):
        """Sign the vendor into the TEA desktop, where they see only the platform cards a super admin granted them."""
        from roles import vendor_desk_user  # noqa: PLC0415
        from server import create_access_token  # noqa: PLC0415
        await gate(v)
        if not await platform_cards(v):
            raise HTTPException(status_code=403, detail="No platform cards are turned on for your account")
        u = await vendor_desk_user(db, v)
        return {"token": create_access_token(u["id"], u["email"])}

    @r.post("/portal/onboard")
    async def onboard(body: OnboardIn, v=Depends(me_dep)):
        from doc_engine.profiles import save_profile  # noqa: PLC0415
        from finance_engine.vendors import PAYMENT_METHODS  # noqa: PLC0415
        if body.payment_method not in PAYMENT_METHODS:
            raise HTTPException(status_code=422, detail="Pick check, ACH or wire")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", body.email.strip()):
            raise HTTPException(status_code=422, detail="Enter a valid email")
        phone, ts = e164(body.phone), _now()
        fin = {"name": body.company.strip(), "type": "labor", "contact_name": body.contact_name.strip(), "email": body.email.strip().lower(), "phone": phone,
               "address": body.address.strip(), "payment_method": body.payment_method, "bank_last4": "", "notes": "Added by the vendor on first sign-in (Contract Vendor portal)",
               "active": True, "tax_id": encrypt(body.tax_id.strip()) if body.tax_id.strip() else "", "bill_rate": None, "pay_rate": None,
               "contract_vendor_id": v["id"], "updated_at": ts}
        if v.get("fin_vendor_id"):
            await db.fin_vendors.update_one({"id": v["fin_vendor_id"]}, {"$set": fin})
            fid = v["fin_vendor_id"]
        else:
            fid = new_id()
            await db.fin_vendors.insert_one({"id": fid, **fin, "engine_recommendation": "contract_vendor_portal", "created_at": ts})
        await db[V].update_one({"id": v["id"]}, {"$set": {"fin_vendor_id": fid, "onboarded_at": v.get("onboarded_at") or ts, "company": body.company.strip(),
                                                          "email": body.email.strip().lower(), "updated_at": ts}})
        await save_profile(db, AUD, v["id"], {"legal_name": body.contact_name, "phone": phone, "email": body.email, "organization": body.company, "address": body.address},
                           {"id": v["id"], "name": body.contact_name, "self": True})
        return await me(await db[V].find_one({"id": v["id"]}, {"_id": 0, "pin_hash": 0}))

    @r.get("/portal/residents")
    async def my_residents(v=Depends(me_dep)):
        need(v, "workers", "hours", "invoices", "messages", "timesheets")
        await gate(v)
        ids = (await db[V].find_one({"id": v["id"]}, {"_id": 0, "resident_ids": 1}) or {}).get("resident_ids") or []
        return {"residents": [await card(x) async for x in db.re_residents.find({"id": {"$in": ids}}, SAFE_RES).sort("last_name", 1)]}

    @r.get("/portal/residents/{rid}")
    async def one_resident(rid: str, v=Depends(me_dep)):
        need(v, "workers")
        x = await mine(v, rid)
        v2 = await db.re_intake.find_one({"resident_id": rid, "schema_version": 2}, {"_id": 0, "sections.personal": 1, "sections.employment": 1}) or {}
        per = (v2.get("sections") or {}).get("personal") or {}
        keep = ("gender", "emergency_contact_relationship")
        return {**await card(x), **{k: per.get(k) for k in keep}, "employment": (v2.get("sections") or {}).get("employment") or {}}

    @r.get("/portal/hours")
    async def my_hours(v=Depends(me_dep)):
        need(v, "hours")
        await gate(v)
        return {"hours": await db[HOURS].find({"vendor_id": v["id"]}, {"_id": 0}).sort("date", -1).to_list(500)}

    @r.post("/portal/hours", status_code=201)
    async def log_hours(body: HoursIn, v=Depends(me_dep)):
        need(v, "hours")
        res = await mine(v, body.resident_id)
        doc = {"id": new_id(), "vendor_id": v["id"], "vendor_name": v.get("name"), "company": v.get("company"), "resident_id": res["id"], "resident_name": rname(res),
               "date": body.date[:10], "hours": round(body.hours, 2), "notes": body.notes.strip(), "status": "submitted", "created_at": _now()}
        await db[HOURS].insert_one(dict(doc))
        return doc

    @r.get("/portal/invoices")
    async def my_invoices(v=Depends(me_dep)):
        need(v, "invoices")
        await gate(v)
        return {"invoices": await db[INV].find({"vendor_id": v["id"]}, {"_id": 0}).sort("created_at", -1).to_list(500)}

    @r.post("/portal/invoices", status_code=201)
    async def submit_invoice(body: InvoiceIn, v=Depends(me_dep)):
        need(v, "invoices")
        res = await mine(v, body.resident_id)
        if body.period_end[:10] < body.period_start[:10]:
            raise HTTPException(status_code=422, detail="The period ends before it starts")
        doc = {"id": new_id(), "vendor_id": v["id"], "vendor_name": v.get("name"), "company": v.get("company"), "fin_vendor_id": v.get("fin_vendor_id"),
               "resident_id": res["id"], "resident_name": rname(res), "period_start": body.period_start[:10], "period_end": body.period_end[:10],
               "amount": round(body.amount, 2), "description": body.description.strip(), "status": "submitted", "created_at": _now()}
        await db[INV].insert_one(dict(doc))
        return doc

    # ── Memos with their workers (same resident Memo Board; texted by default) ──
    async def text_resident(res: dict, v: dict, subject: str) -> str:
        phone = decrypt(res["mobile_phone_enc"]) if res.get("mobile_phone_enc") else None
        return await text(phone, f"TEA memo from {v.get('company') or v.get('name')}: {subject[:80]} · open your PACT Life Pass to read and reply.", rname(res), "vendor_memo")

    @r.get("/portal/memos")
    async def my_memos(resident_id: str = "", v=Depends(me_dep)):
        need(v, "messages")
        await gate(v)
        flt = {"vendor.id": v["id"], "status": "open", **({"resident_id": resident_id} if resident_id else {})}
        return {"memos": await db.re_memos.find(flt, {"_id": 0, "sms": 0, "staff_seen": 0}).sort("created_at", -1).to_list(200)}

    @r.post("/portal/memos", status_code=201)
    async def new_memo(body: MemoIn, v=Depends(me_dep)):
        need(v, "messages")
        res = await mine(v, body.resident_id)
        ts = _now()
        author = {"id": v["id"], "name": f"{v.get('name')} ({v.get('company')})"}
        doc = {"id": new_id(), "resident_id": res["id"], "subject": body.subject.strip(), "body": body.body.strip(), "author": author, "from_kind": "vendor",
               "vendor": {"id": v["id"], "name": v.get("name"), "company": v.get("company")}, "to_staff": None, "status": "open", "replies": [],
               "created_at": ts, "last_reply_at": None, "last_reply_by_kind": "vendor", "tracked_from": ""}
        doc["sms"] = {"status": await text_resident(res, v, doc["subject"]) if body.send_text else "not_requested"}
        await db.re_memos.insert_one(dict(doc))
        return {k: x for k, x in doc.items() if k != "_id"}

    @r.post("/portal/memos/{mid}/replies", status_code=201)
    async def reply(mid: str, body: ReplyIn, v=Depends(me_dep)):
        need(v, "messages")
        m = await db.re_memos.find_one({"id": mid, "vendor.id": v["id"]}, {"_id": 0})
        if not m:
            raise HTTPException(status_code=404, detail="Memo not found")
        res = await mine(v, m["resident_id"])
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is archived")
        rep = {"id": new_id(), "at": _now(), "by_kind": "vendor", "author": {"id": v["id"], "name": f"{v.get('name')} ({v.get('company')})"}, "body": body.body.strip()}
        await db.re_memos.update_one({"id": mid}, {"$push": {"replies": rep}, "$set": {"last_reply_at": rep["at"], "last_reply_by_kind": "vendor"}})
        st = await text_resident(res, v, f"Re: {m['subject']}") if body.send_text else "not_requested"
        return {"ok": True, "reply": rep, "sms_status": st}

    async def text_vendor(vid: str, msg: str) -> None:
        v = await db[V].find_one({"id": vid, "status": "active"}, {"_id": 0, "mobile_phone_enc": 1, "name": 1})
        if v and v.get("mobile_phone_enc"):
            await text(decrypt(v["mobile_phone_enc"]), msg, v.get("name"), "vendor_memo_reply")

    from resident_engine import memos as _memos  # noqa: PLC0415
    _memos._HOOKS["text_vendor"] = text_vendor
    return r


async def startup(db) -> None:
    await db[V].create_index("id", unique=True)
    await db[V].create_index("mobile_phone_hash")
    await db[SESS].create_index("token_hash")
    await db[HOURS].create_index([("vendor_id", 1), ("date", -1)])
    await db[INV].create_index([("vendor_id", 1), ("created_at", -1)])
