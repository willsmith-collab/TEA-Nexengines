"""Simple documents: one Library (uploaded files), required packs per audience (auto-sent), typed-name signing, who's-missing grid."""
import asyncio
import hashlib
import io
import json
import secrets
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from documents import APP_NAME, get_object, put_object
from resident_engine.common import encrypt
from resident_engine.portal import resident_for_token

from . import layout
from .common import actor, is_sa, new_id, now, require_pmc, require_sa
from .profiles import KEYS, get_profile, merge_values, save_profile

LIB, REQ = "doc_library", "doc_requests"
AUDIENCES = ("resident", "staff", "partner", "contract_vendor")
KINDS = ("sign", "read")
MAX_BYTES = 15 * 1024 * 1024
TZ = ZoneInfo("America/New_York")
OPEN = ("pending",)
DONE = ("signed", "excused")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _to_pdf(name: str, data: bytes) -> bytes:
    """PDFs are stored as-is; Word files become a clean text PDF."""
    if data[:4] == b"%PDF":
        return data
    if name.lower().endswith(".docx"):
        import docx  # noqa: PLC0415
        from .pdf import render_document  # noqa: PLC0415
        paras = [p.text for p in docx.Document(io.BytesIO(data)).paragraphs if p.text.strip()]
        return render_document(name.rsplit(".", 1)[0], "\n\n".join(paras) or "(empty document)", org_header=False)
    raise HTTPException(status_code=422, detail="Upload a PDF or a Word (.docx) file")


def _certificate(title: str, version: int, req: dict, sig: dict, pmc_missing: tuple = ()) -> bytes:
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.pdfgen import canvas  # noqa: PLC0415
    from .pdf import GOLD, NAVY, SCRIPT_FONT  # noqa: PLC0415
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    c.setFillColor(NAVY); c.setFont("Helvetica-Bold", 16); c.drawString(60, h - 80, "Signature Certificate")
    c.setFillColor(GOLD); c.setFont("Helvetica", 10); c.drawString(60, h - 98, "The Exchange Alliance (TEA)")
    rows = [("Document", f"{title} (version {version})"), ("Signed by", req["person_name"]), ("Action", "Signed" if req["kind"] == "sign" else "Read and acknowledged"),
            ("Date & time", sig["signed_at_local"]), ("IP address", sig["ip"] or "unknown"), ("Device", (sig["user_agent"] or "unknown")[:90]),
            ("Document fingerprint", sig["file_sha256"][:32] + "…"), ("Tamper seal", sig["seal"][:32] + "…")]
    y = h - 140
    for k, v in rows:
        c.setFillColor(NAVY); c.setFont("Helvetica-Bold", 10); c.drawString(60, y, k)
        c.setFont("Helvetica", 10); c.drawString(200, y, str(v)); y -= 20
    c.setFont(SCRIPT_FONT, 34); c.drawString(60, y - 50, sig["typed_name"])
    c.line(60, y - 58, 360, y - 58)
    c.setFont("Helvetica", 9); c.drawString(60, y - 72, "Typed name adopted as electronic signature (E-SIGN Act / UETA).")
    if pmc_missing:
        y -= 120
        c.setFillColor(NAVY); c.setFont("Helvetica-Bold", 10); c.drawString(60, y, "Program Management Committee")
        for name in pmc_missing:
            y -= 56
            c.setFont(SCRIPT_FONT, 28); c.drawString(60, y, name)
            c.line(60, y - 8, 360, y - 8)
            c.setFont("Helvetica", 9); c.drawString(60, y - 20, f"{name} · PMC · {sig['signed_at_local'][:12].strip()}")
    c.showPage(); c.save()
    return buf.getvalue()


def _merge(original: bytes, cert: bytes) -> bytes:
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415
    out = PdfWriter()
    for src in (original, cert):
        for p in PdfReader(io.BytesIO(src)).pages:
            out.add_page(p)
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


def in_group(aud: str, required: bool = False) -> dict:
    """Live documents for a group: its main group or one of its extra groups; drafts (not mapped yet) are never sent."""
    return {"$or": [{"audience": aud}, {"also_audiences": aud}], "status": "active", "draft": {"$ne": True}, **({"required": True} if required else {})}


def groups(d: dict) -> list:
    return [a for a in [d["audience"], *(d.get("also_audiences") or [])] if a in AUDIENCES]


async def ensure_doc(db, d: dict) -> int:
    """Send one document to everyone it's for: each of its groups (when required) plus the specific people picked."""
    n = 0
    if d.get("required"):
        for a in groups(d):
            n += await ensure(db, a)
    return n + await ensure_picked(db, d)


async def people(db, aud: str, pid: Optional[str] = None) -> list:
    one = {"id": pid} if pid else {}
    if aud == "people":  # "Only specific people": nobody by group, only the picks
        return []
    if aud == "resident":
        return [{"id": r["id"], "name": f"{r.get('preferred_name') or r['first_name']} {r['last_name']}".strip(), "email": r.get("email")}
                async for r in db.re_residents.find({**one, "status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "email": 1}).sort("last_name", 1)]
    if aud == "staff":
        return [{"id": u["id"], "name": u.get("name") or u["email"], "email": u.get("email")}
                async for u in db.users.find({**one, "status": {"$ne": "disabled"}, "role": {"$in": ["staff", "super_admin"]}}, {"_id": 0, "id": 1, "name": 1, "email": 1}).sort("name", 1)]
    if aud == "contract_vendor":
        return [{"id": v["id"], "name": " · ".join(x for x in (v.get("name"), v.get("company")) if x) or "Contract Vendor", "email": v.get("email")}
                async for v in db.cv_vendors.find({**one, "status": "active"}, {"_id": 0, "id": 1, "name": 1, "company": 1, "email": 1}).sort("name", 1)]
    return [{"id": p["id"], "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip() or p.get("organization") or "Partner", "email": p.get("email")}
            async for p in db.par_partners.find({**one, "status": {"$nin": ["archived", "voided", "inactive"]}, "archived": {"$ne": True}}, {"_id": 0}).sort("last_name", 1)]


async def ensure(db, aud: str, pid: Optional[str] = None) -> int:
    """Auto-send: every required, active library doc gets a pending request for every active person in its audience."""
    docs = await db[LIB].find(in_group(aud, required=True), {"_id": 0}).to_list(200)
    if not docs:
        return 0
    ppl = await people(db, aud, pid)
    mins = {d["id"]: d.get("min_version", 1) for d in docs}
    covered = set()
    async for x in db[REQ].find({"person_type": aud, "library_id": {"$in": list(mins)}, "status": {"$in": [*OPEN, *DONE]}, **({"person_id": pid} if pid else {})},
                                {"_id": 0, "library_id": 1, "person_id": 1, "version": 1, "status": 1}):
        if x["status"] in OPEN or x["version"] >= mins[x["library_id"]]:
            covered.add((x["library_id"], x["person_id"]))
    rows = [{"id": new_id(), "library_id": d["id"], "title": d["title"], "kind": d["kind"], "version": d["version"], "min_version": d.get("min_version", 1),
             "person_type": aud, "person_id": p["id"], "person_name": p["name"], "person_email": p.get("email"),
             "status": "pending", "sent_at": now(), "sent_by": "auto", "reminders": []}
            for d in docs for p in ppl if (d["id"], p["id"]) not in covered]
    if rows:
        await db[REQ].insert_many([dict(r) for r in rows])
    return len(rows)


async def pick_people(db, picks: list) -> list:
    """[{type, id}] -> [{type, id, name, email}] for anyone in the system; unknown ids are dropped."""
    if not isinstance(picks, list) or not all(isinstance(x, dict) for x in picks):
        raise HTTPException(status_code=422, detail="Couldn't read the people you picked")
    out, seen = [], set()
    for x in picks:
        t, pid = x.get("type"), x.get("id")
        if t not in AUDIENCES or not pid or (t, pid) in seen:
            continue
        p = next(iter(await people(db, t, pid)), None)
        if p:
            seen.add((t, pid))
            out.append({"type": t, **p})
    return out


async def ensure_picked(db, d: dict) -> int:
    """Send the document to each specifically-picked person who doesn't already have it waiting or signed."""
    if d.get("status", "active") != "active" or d.get("draft") or not d.get("extra_people"):
        return 0
    n = 0
    for p in d["extra_people"]:
        x = await db[REQ].find_one({"library_id": d["id"], "person_type": p["type"], "person_id": p["id"], "status": {"$in": [*OPEN, *DONE]}}, {"_id": 0, "status": 1, "version": 1})
        if x and (x["status"] in OPEN or x["version"] >= d.get("min_version", 1)):
            continue
        await db[REQ].insert_one({"id": new_id(), "library_id": d["id"], "title": d["title"], "kind": d["kind"], "version": d["version"], "min_version": d.get("min_version", 1),
                                  "person_type": p["type"], "person_id": p["id"], "person_name": p["name"], "person_email": p.get("email"),
                                  "status": "pending", "sent_at": now(), "sent_by": "picked", "reminders": []})
        n += 1
    return n


async def required_ids(db, aud: str) -> list:
    return [d["id"] async for d in db[LIB].find(in_group(aud, required=True), {"_id": 0, "id": 1})]


async def resident_pending(db) -> dict:
    """{resident_id: [titles still waiting]} for required resident docs (used by the Problems Inbox)."""
    ids = await required_ids(db, "resident")
    if not ids:
        return {}
    await ensure(db, "resident")
    out = {}
    async for x in db[REQ].find({"person_type": "resident", "status": "pending", "library_id": {"$in": ids}}, {"_id": 0, "person_id": 1, "title": 1}):
        out.setdefault(x["person_id"], []).append(x["title"])
    return out


class EditIn(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    kind: Optional[str] = None
    required: Optional[bool] = None
    lock_access: Optional[bool] = None
    audience: Optional[str] = None
    also_audiences: Optional[list[str]] = Field(None, max_length=4)
    extra_people: Optional[list[dict]] = Field(None, max_length=300)


class ReasonIn(BaseModel):
    reason: str = Field(max_length=500)


class SendIn(BaseModel):
    library_id: str
    person_id: str


class SignIn(BaseModel):
    typed_name: str = Field(max_length=120)
    agree: bool
    fills: dict[str, str] = {}


class FieldBox(BaseModel):
    id: str = Field(max_length=20)
    page: int = Field(ge=0, le=200)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)
    key: str
    label: str = Field("", max_length=200)
    required: bool = True
    order: Optional[int] = Field(None, ge=0, le=1000)


class FieldsIn(BaseModel):
    fields: list[FieldBox] = Field(max_length=120)
    resign: bool = False


class ProfileIn(BaseModel):
    values: dict[str, str] = {}


SELF_KEYS = ("fill", "signature", "initials", "date_signed")


def _editable(f: dict, vals: dict) -> bool:
    """The signer types into 'fill' blanks, and into any auto-fill blank we have no value for."""
    return f["key"] == "fill" or (f["key"] not in SELF_KEYS and not str(vals.get(f["key"]) or "").strip())


def _lib_view(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in ("_id",)}


def build(db, get_user, get_partner, send_email) -> APIRouter:
    r = APIRouter(prefix="/docs", tags=["documents"])

    async def lib_or_404(lid: str) -> dict:
        d = await db[LIB].find_one({"id": lid}, {"_id": 0})
        if not d:
            raise HTTPException(status_code=404, detail="Document not found")
        return d

    async def store(file: UploadFile, lid: str, version: int) -> dict:
        data = await file.read()
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="File is over 15 MB")
        if not data:
            raise HTTPException(status_code=422, detail="The file is empty")
        pdf = await asyncio.to_thread(_to_pdf, file.filename or "document.pdf", data)
        path = f"{APP_NAME}/docs/library/{lid}/v{version}.pdf"
        await asyncio.to_thread(put_object, path, pdf, "application/pdf")
        try:
            fields = await asyncio.to_thread(layout.detect, pdf)
        except Exception:  # noqa: BLE001
            fields = []
        return {"version": version, "path": path, "file_name": file.filename, "size": len(pdf), "sha256": _sha(pdf), "uploaded_at": now(), "_fields": fields}

    # ── Library ──
    @r.get("/library")
    async def library(audience: str = "", include_archived: bool = False, user=Depends(get_user)):
        require_pmc(user, "manage documents")
        q = {**({"audience": audience} if audience else {}), **({} if include_archived else {"status": "active"})}
        rows = await db[LIB].find(q, {"_id": 0}).sort([("audience", 1), ("title", 1)]).to_list(500)
        counts = {}
        async for x in db[REQ].aggregate([{"$match": {"library_id": {"$in": [d["id"] for d in rows]}}}, {"$group": {"_id": {"l": "$library_id", "s": "$status"}, "n": {"$sum": 1}}}]):
            counts.setdefault(x["_id"]["l"], {})[x["_id"]["s"]] = x["n"]
        return {"documents": [{**_lib_view(d), "counts": counts.get(d["id"], {})} for d in rows]}

    @r.post("/library", status_code=201)
    async def upload(file: UploadFile = File(...), title: str = Form(...), audience: str = Form(...), kind: str = Form("sign"),
                     required: bool = Form(True), people_json: str = Form("[]"), user=Depends(get_user)):
        require_pmc(user, "add documents")
        try:
            picks = await pick_people(db, json.loads(people_json or "[]"))
        except (ValueError, TypeError) as e:
            raise HTTPException(status_code=422, detail="Couldn't read the people you picked") from e
        if audience == "people" and not picks:
            raise HTTPException(status_code=422, detail="Pick at least one person who needs to sign")
        if (audience not in AUDIENCES and audience != "people") or kind not in KINDS:
            raise HTTPException(status_code=422, detail="Pick who it's for and whether it needs a signature")
        if not title.strip():
            raise HTTPException(status_code=422, detail="Give the document a name")
        lid = new_id()
        f = await store(file, lid, 1)
        fields = f.pop("_fields")
        doc = {"id": lid, "title": title.strip(), "audience": audience, "kind": kind, "required": required, "status": "active",
               "version": 1, "min_version": 1, "file": f, "versions": [f], "fields": fields, "ready": False, "draft": True, "extra_people": picks, "also_audiences": [],
               "created_by": actor(user), "created_at": now(), "updated_at": now()}
        await db[LIB].insert_one(dict(doc))
        return {**doc, "sent": 0}

    @r.get("/library/{lid}/file")
    async def lib_file(lid: str, user=Depends(get_user)):
        require_pmc(user, "manage documents")
        d = await lib_or_404(lid)
        data, _ = await asyncio.to_thread(get_object, d["file"]["path"])
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{d["title"]}.pdf"'})

    @r.post("/library/{lid}/version")
    async def new_version(lid: str, file: UploadFile = File(...), resign: bool = Form(False), user=Depends(get_user)):
        require_pmc(user, "replace documents")
        d = await lib_or_404(lid)
        if d["status"] != "active":
            raise HTTPException(status_code=409, detail="Restore the document before replacing it")
        v = d["version"] + 1
        f = await store(file, lid, v)
        fields = f.pop("_fields")
        old_pages = await asyncio.to_thread(layout.page_count, await lib_pdf(d))
        new_pages = await asyncio.to_thread(layout.page_count, (await asyncio.to_thread(get_object, f["path"]))[0])
        keep = d.get("fields") and d.get("ready", True) and old_pages == new_pages
        upd = {"version": v, "file": f, "fields": d["fields"] if keep else fields, "ready": True if keep else not fields, "updated_at": now(), **({"min_version": v} if resign else {})}
        await db[LIB].update_one({"id": lid}, {"$set": upd, "$push": {"versions": f}})
        await db[REQ].update_many({"library_id": lid, "status": "pending"}, {"$set": {"version": v, **({"min_version": v} if resign else {})}})
        if resign:
            await db[REQ].update_many({"library_id": lid, "status": {"$in": list(DONE)}}, {"$set": {"min_version": v}})
        sent = await ensure_doc(db, {**d, **upd})
        return {**d, **upd, "sent": sent}

    async def lib_pdf(d: dict) -> bytes:
        data, _ = await asyncio.to_thread(get_object, d["file"]["path"])
        return data

    def png(data: bytes) -> Response:
        return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})

    @r.get("/keys")
    async def keys(user=Depends(get_user)):  # noqa: ARG001
        return {"keys": [{"key": k, "label": v} for k, v in KEYS.items()]}

    @r.get("/library/{lid}/layout")
    async def lib_layout(lid: str, user=Depends(get_user)):
        require_pmc(user, "set up documents")
        d = await lib_or_404(lid)
        return {"pages": await asyncio.to_thread(layout.page_count, await lib_pdf(d)), "fields": d.get("fields", []), "ready": d.get("ready", True), "draft": bool(d.get("draft")), "title": d["title"], "audience": d["audience"],
                "also_audiences": d.get("also_audiences") or [], "extra_people": d.get("extra_people") or [], "required": d["required"], "kind": d["kind"]}

    @r.get("/library/{lid}/page/{n}")
    async def lib_page(lid: str, n: int, user=Depends(get_user)):
        require_pmc(user, "set up documents")
        d = await lib_or_404(lid)
        try:
            return png(await asyncio.to_thread(layout.render_page, await lib_pdf(d), n))
        except IndexError as e:
            raise HTTPException(status_code=404, detail="No such page") from e

    @r.put("/library/{lid}/fields")
    async def save_fields(lid: str, body: FieldsIn, user=Depends(get_user)):
        require_pmc(user, "set up documents")
        d = await lib_or_404(lid)
        bad = [f.key for f in body.fields if f.key not in KEYS]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown blank type: {bad[0]}")
        if len({f.id for f in body.fields}) != len(body.fields):
            raise HTTPException(status_code=422, detail="Two boxes have the same id")
        pages = len(await asyncio.to_thread(layout.page_count, await lib_pdf(d)))
        if any(f.page >= pages for f in body.fields):
            raise HTTPException(status_code=422, detail="A box is on a page that doesn't exist")
        if any(f.key == "fill" and not f.label.strip() for f in body.fields):
            raise HTTPException(status_code=422, detail="Every 'blank they fill in' needs a question or label")
        if not groups(d) and not d.get("extra_people"):
            raise HTTPException(status_code=422, detail="Pick who needs to sign it first")
        fields = [{**f.model_dump(), "label": f.label.strip() or KEYS[f.key]} for f in body.fields]
        fields = [{**f, "order": i} for i, f in enumerate(sorted(fields, key=lambda f: (f["order"] if f["order"] is not None else 999, f["page"], f["y"], f["x"])))]
        await db[LIB].update_one({"id": lid}, {"$set": {"fields": fields, "ready": True, "draft": False, "fields_by": actor(user), "updated_at": now()}})
        redo = 0
        if body.resign:  # boxes were wrong: retire signed copies (kept on file as "replaced") so everyone signs the corrected one
            async for x in db[REQ].find({"library_id": lid, "status": "signed"}, {"_id": 0}):
                await db[REQ].update_one({"id": x["id"]}, {"$set": {"status": "replaced", "replaced_at": now(), "replaced_by": actor(user)}})
                await db[REQ].insert_one({k: x[k] for k in ("library_id", "title", "kind", "person_type", "person_id", "person_name", "person_email")} | {
                    "id": new_id(), "version": d["version"], "min_version": d.get("min_version", 1), "status": "pending", "sent_at": now(), "sent_by": actor(user), "reminders": []})
                redo += 1
        sent = await ensure_doc(db, {**d, "ready": True, "draft": False})
        return {"ok": True, "fields": fields, "sent": sent + redo, "resent": redo}

    @r.post("/library/{lid}/detect")
    async def redetect(lid: str, user=Depends(get_user)):
        require_pmc(user, "set up documents")
        d = await lib_or_404(lid)
        return {"fields": await asyncio.to_thread(layout.detect, await lib_pdf(d))}

    @r.get("/profiles/{kind}/{pid}")
    async def admin_profile(kind: str, pid: str, user=Depends(get_user)):
        require_pmc(user, "view profiles")
        if kind not in AUDIENCES:
            raise HTTPException(status_code=422, detail="Unknown person type")
        return await get_profile(db, kind, pid)

    @r.put("/profiles/{kind}/{pid}")
    async def admin_save_profile(kind: str, pid: str, body: ProfileIn, user=Depends(get_user)):
        require_pmc(user, "edit profiles")
        if kind not in ("staff", "partner"):
            raise HTTPException(status_code=422, detail="Resident details are edited in Campus Residents")
        return await save_profile(db, kind, pid, body.values, actor(user))

    @r.patch("/library/{lid}")
    async def edit(lid: str, body: EditIn, user=Depends(get_user)):
        require_pmc(user, "edit documents")
        d = await lib_or_404(lid)
        upd = {k: (v.strip() if isinstance(v, str) else v) for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
        if "kind" in upd and upd["kind"] not in KINDS:
            raise HTTPException(status_code=422, detail="kind must be sign or read")
        if upd.get("title") == "":
            raise HTTPException(status_code=422, detail="Give the document a name")
        if "audience" in upd and upd["audience"] not in (*AUDIENCES, "people"):
            raise HTTPException(status_code=422, detail="Unknown group")
        if "also_audiences" in upd:
            if any(a not in AUDIENCES for a in upd["also_audiences"]):
                raise HTTPException(status_code=422, detail="Unknown group")
            upd["also_audiences"] = [a for a in dict.fromkeys(upd["also_audiences"]) if a != upd.get("audience", d["audience"])]
        if "extra_people" in upd:
            upd["extra_people"] = await pick_people(db, upd["extra_people"])
            if upd.get("audience", d["audience"]) == "people" and not upd["extra_people"]:
                raise HTTPException(status_code=422, detail="Keep at least one person, or archive the document")
            keep = {(p["type"], p["id"]) for p in upd["extra_people"]}
            nd = {**d, **upd}
            for p in d.get("extra_people") or []:  # dropped picks outside the groups: cancel what's still waiting
                if (p["type"], p["id"]) not in keep and not (p["type"] in groups(nd) and nd["required"]):
                    await db[REQ].update_many({"library_id": lid, "person_type": p["type"], "person_id": p["id"], "status": "pending"},
                                              {"$set": {"status": "voided", "voided_at": now(), "void_reason": "Removed from who needs to sign"}})
        nd = {**d, **upd}
        picked = {(p["type"], p["id"]) for p in nd.get("extra_people") or []}
        for g in set(groups(d)) - set(groups(nd)):  # a group taken off: cancel its people's waiting copies (picked people keep theirs)
            async for x in db[REQ].find({"library_id": lid, "person_type": g, "status": "pending"}, {"_id": 0, "id": 1, "person_id": 1}):
                if (g, x["person_id"]) not in picked:
                    await db[REQ].update_one({"id": x["id"]}, {"$set": {"status": "voided", "voided_at": now(), "void_reason": "Group removed from who needs to sign"}})
        await db[LIB].update_one({"id": lid}, {"$set": {**upd, "updated_at": now()}})
        if "title" in upd or "kind" in upd:
            await db[REQ].update_many({"library_id": lid, "status": "pending"}, {"$set": {k: upd[k] for k in ("title", "kind") if k in upd}})
        if {"required", "extra_people", "audience", "also_audiences"} & set(upd):
            await ensure_doc(db, {**d, **upd})
        return {**d, **upd}

    @r.post("/library/{lid}/archive")
    async def archive(lid: str, body: ReasonIn, user=Depends(get_user)):
        require_pmc(user, "archive documents")
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="Say why you're archiving it")
        await lib_or_404(lid)
        await db[LIB].update_one({"id": lid}, {"$set": {"status": "archived", "archived_at": now(), "archived_by": actor(user), "archive_reason": body.reason.strip()}})
        n = await db[REQ].update_many({"library_id": lid, "status": "pending"}, {"$set": {"status": "voided", "voided_at": now(), "void_reason": "Document archived"}})
        return {"ok": True, "cancelled": n.modified_count}

    @r.post("/library/{lid}/restore")
    async def restore(lid: str, user=Depends(get_user)):
        require_pmc(user, "restore documents")
        d = await lib_or_404(lid)
        await db[LIB].update_one({"id": lid}, {"$set": {"status": "active"}, "$unset": {"archived_at": "", "archived_by": "", "archive_reason": ""}})
        await ensure_doc(db, {**d, "status": "active"})
        return {"ok": True}

    @r.get("/people")
    async def everyone(user=Depends(get_user)):
        """Everyone who can be picked to sign: residents, staff, partners and contract vendors."""
        require_pmc(user, "manage documents")
        return {"people": [{"type": t, "id": p["id"], "name": p["name"]} for t in AUDIENCES for p in await people(db, t)]}

    # ── Who's missing what ──
    @r.get("/grid")
    async def grid(audience: str = "resident", user=Depends(get_user)):
        require_pmc(user, "manage documents")
        if audience not in AUDIENCES:
            raise HTTPException(status_code=422, detail="Unknown audience")
        await ensure(db, audience)
        docs = await db[LIB].find(in_group(audience), {"_id": 0, "id": 1, "title": 1, "kind": 1, "required": 1}).sort("title", 1).to_list(200)
        cells = {}
        async for x in db[REQ].find({"person_type": audience, "library_id": {"$in": [d["id"] for d in docs]}, "status": {"$ne": "voided"}},
                                    {"_id": 0, "id": 1, "library_id": 1, "person_id": 1, "status": 1, "signed_at": 1, "sent_at": 1, "version": 1, "min_version": 1, "reminders": 1, "excuse": 1}).sort("sent_at", 1):
            if x["status"] in DONE and x["version"] < x.get("min_version", 1):
                x["status"] = "outdated"
            cells.setdefault(x["person_id"], {})[x["library_id"]] = {**x, "reminded": len(x.pop("reminders", []) or [])}
        ppl = [{**p, "cells": cells.get(p["id"], {})} for p in await people(db, audience)]
        for p in ppl:
            p["missing"] = sum(1 for d in docs if d["required"] and p["cells"].get(d["id"], {}).get("status") not in DONE)
        return {"documents": docs, "people": ppl, "can_excuse": is_sa(user) and audience == "staff"}

    @r.post("/requests", status_code=201)
    async def send_one(body: SendIn, user=Depends(get_user)):
        """Send an optional (or re-send a) document to one person."""
        require_pmc(user, "send documents")
        d = await lib_or_404(body.library_id)
        if d["status"] != "active":
            raise HTTPException(status_code=409, detail="This document is archived")
        if d.get("draft"):
            raise HTTPException(status_code=409, detail="Map this document first. It goes live when the template is saved.")
        found = [(a, p) for a in [*groups(d), *{x["type"] for x in d.get("extra_people") or [] if x["id"] == body.person_id}] for p in await people(db, a, body.person_id)]
        aud, p = found[0] if found else (None, None)
        if not p:
            raise HTTPException(status_code=404, detail="Person not found")
        if await db[REQ].find_one({"library_id": d["id"], "person_id": p["id"], "status": "pending"}):
            raise HTTPException(status_code=409, detail="Already waiting for them")
        row = {"id": new_id(), "library_id": d["id"], "title": d["title"], "kind": d["kind"], "version": d["version"], "min_version": d.get("min_version", 1),
               "person_type": aud, "person_id": p["id"], "person_name": p["name"], "person_email": p.get("email"),
               "status": "pending", "sent_at": now(), "sent_by": actor(user), "reminders": []}
        await db[REQ].insert_one(dict(row))
        return row

    async def req_or_404(qid: str) -> dict:
        q = await db[REQ].find_one({"id": qid}, {"_id": 0})
        if not q:
            raise HTTPException(status_code=404, detail="Request not found")
        return q

    @r.post("/requests/{qid}/remind")
    async def remind(qid: str, user=Depends(get_user)):
        require_pmc(user, "manage documents")
        q = await req_or_404(qid)
        if q["status"] != "pending":
            raise HTTPException(status_code=409, detail="Nothing to remind about, it's already done")
        emailed = False
        if q.get("person_email") and q["person_type"] != "resident":
            where = {"partner": "your partner portal", "contract_vendor": "your Contract Vendor portal"}.get(q["person_type"], "the admin site (Documents card → To sign)")
            emailed = bool(await send_email(q["person_email"], f"Please sign: {q['title']}",
                                            f"<p>Hi {q['person_name']},</p><p>The Exchange Alliance needs you to {'sign' if q['kind'] == 'sign' else 'read and acknowledge'} "
                                            f"<b>{q['title']}</b>. Sign in to {where} to do it in under a minute.</p>"))
        await db[REQ].update_one({"id": qid}, {"$push": {"reminders": {"at": now(), "by": actor(user), "emailed": emailed}}})
        return {"ok": True, "emailed": emailed}

    @r.post("/requests/{qid}/excuse")
    async def excuse(qid: str, body: ReasonIn, user=Depends(get_user)):
        require_sa(user, "excuse a staff document")
        q = await req_or_404(qid)
        if q["person_type"] != "staff":
            raise HTTPException(status_code=422, detail="Only staff documents can be excused")
        if q["status"] != "pending":
            raise HTTPException(status_code=409, detail="This document isn't waiting")
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="Write the reason for excusing it")
        upd = {"status": "excused", "excuse": {"reason": body.reason.strip(), "by": actor(user), "at": now()}}
        await db[REQ].update_one({"id": qid, "status": "pending"}, {"$set": upd})
        return {**q, **upd}

    @r.post("/requests/{qid}/cancel")
    async def cancel(qid: str, body: ReasonIn, user=Depends(get_user)):
        require_pmc(user, "cancel a request")
        q = await req_or_404(qid)
        if q["status"] != "pending":
            raise HTTPException(status_code=409, detail="Only waiting requests can be cancelled")
        await db[REQ].update_one({"id": qid}, {"$set": {"status": "voided", "voided_at": now(), "void_reason": body.reason.strip() or "Cancelled"}})
        return {"ok": True}

    # ── Signed copies ──
    @r.get("/signed")
    async def signed(audience: str = "", q: str = "", user=Depends(get_user)):
        require_pmc(user, "manage documents")
        flt = {"status": "signed", **({"person_type": audience} if audience else {})}
        if q.strip():
            import re  # noqa: PLC0415
            rx = {"$regex": re.escape(q.strip()), "$options": "i"}
            flt["$or"] = [{"person_name": rx}, {"title": rx}]
        rows = await db[REQ].find(flt, {"_id": 0, "reminders": 0}).sort("signed_at", -1).to_list(1000)
        return {"signed": rows}

    async def signed_pdf(q: dict) -> Response:
        data, _ = await asyncio.to_thread(get_object, q["signed_path"])
        if _sha(data) != q["signed_sha256"]:
            raise HTTPException(status_code=409, detail="This signed copy doesn't match its tamper seal. Contact a super admin.")
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{q["title"]} - {q["person_name"]} (signed).pdf"'})

    @r.get("/requests/{qid}/signed-pdf")
    async def staff_signed_pdf(qid: str, user=Depends(get_user)):
        require_pmc(user, "manage documents")
        q = await req_or_404(qid)
        if q["status"] != "signed":
            raise HTTPException(status_code=409, detail="Not signed yet")
        return await signed_pdf(q)

    # ── Signing (shared by residents, staff and partners) ──
    async def mine(kind: str, pid: str) -> dict:
        await ensure(db, kind, pid)
        rows = await db[REQ].find({"person_type": kind, "person_id": pid, "status": {"$in": ["pending", "signed", "excused"]}},
                                  {"_id": 0, "reminders": 0, "signed_path": 0, "person_email": 0}).sort("sent_at", 1).to_list(200)
        lib = {d["id"]: d async for d in db[LIB].find({"status": "active"}, {"_id": 0, "id": 1, "lock_access": 1})}
        rows = [{**x, "locks_access": bool((lib.get(x["library_id"]) or {}).get("lock_access"))} for x in rows if x["library_id"] in lib or x["status"] == "signed"]
        prof = await get_profile(db, kind, pid)
        return {"documents": rows, "waiting": sum(1 for x in rows if x["status"] == "pending"), "profile_complete": prof["complete"],
                "locked": sum(1 for x in rows if x["status"] == "pending" and x["locks_access"])}  # pending documents that lock the portal until signed

    async def mine_one(kind: str, pid: str, qid: str) -> dict:
        q = await db[REQ].find_one({"id": qid, "person_type": kind, "person_id": pid}, {"_id": 0})
        if not q or q["status"] == "voided":
            raise HTTPException(status_code=404, detail="Document not found")
        return q

    async def mine_file(q: dict) -> Response:
        if q["status"] == "signed":
            return await signed_pdf(q)
        d = await lib_or_404(q["library_id"])
        data, _ = await asyncio.to_thread(get_object, d["file"]["path"])
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{d["title"]}.pdf"'})

    async def form(q: dict) -> dict:
        d = await lib_or_404(q["library_id"])
        vals = await merge_values(db, q["person_type"], q["person_id"])
        fields = [{**f, "value": "" if f["key"] in SELF_KEYS else vals.get(f["key"], ""), "editable": _editable(f, vals)}
                  for f in sorted(d.get("fields", []), key=lambda f: f.get("order", 0))]
        return {"title": d["title"], "kind": d["kind"], "status": q["status"], "pages": await asyncio.to_thread(layout.page_count, await lib_pdf(d)), "fields": fields}

    async def do_sign(q: dict, body: SignIn, request: Request) -> dict:
        if q["status"] != "pending":
            raise HTTPException(status_code=409, detail="You've already done this one")
        if not (await get_profile(db, q["person_type"], q["person_id"]))["complete"]:
            raise HTTPException(status_code=409, detail="Finish your profile first")
        if not body.agree:
            raise HTTPException(status_code=422, detail="Tick the box to agree")
        typed = " ".join(body.typed_name.split())
        if len(typed) < 2:
            raise HTTPException(status_code=422, detail="Type your full name")
        d = await lib_or_404(q["library_id"])
        if d["status"] != "active":
            raise HTTPException(status_code=409, detail="This document was withdrawn")
        original, _ = await asyncio.to_thread(get_object, d["file"]["path"])
        if _sha(original) != d["file"]["sha256"]:
            raise HTTPException(status_code=409, detail="The document file failed its integrity check. Staff have been asked to re-upload it.")
        fields = d.get("fields") or []
        auto = await merge_values(db, q["person_type"], q["person_id"])
        fills = {f["id"]: " ".join(str(body.fills.get(f["id"]) or "").split())[:300] for f in fields if _editable(f, auto)}
        miss = [f["label"] for f in fields if f["id"] in fills and f.get("required", True) and not fills[f["id"]]]
        if miss:
            raise HTTPException(status_code=422, detail=f"Please fill in: {', '.join(miss)}")
        ts = datetime.now(timezone.utc)
        ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "") or "").split(",")[0].strip()
        ua = request.headers.get("user-agent", "")
        nonce = secrets.token_hex(8)
        seal = _sha(f"{q['person_id']}|{q.get('person_email') or ''}|{q['library_id']}|v{d['version']}|{d['file']['sha256']}|{typed}|{ts.isoformat()}|{ip}|{nonce}".encode())
        sig = {"typed_name": typed, "signed_at": ts.isoformat(), "signed_at_local": ts.astimezone(TZ).strftime("%b %d, %Y %I:%M %p ET"),
               "ip": ip, "user_agent": ua, "file_sha256": d["file"]["sha256"], "seal": seal, "nonce": nonce}
        if fields:
            vals = {**auto, "signature": typed, "initials": "".join(w[0].upper() for w in typed.split() if w[0].isalpha()), "date_signed": sig["signed_at_local"][:12].strip()}
            original = await asyncio.to_thread(layout.stamp, original, fields, {f["id"]: fills[f["id"]] if f["id"] in fills else vals.get(f["key"], "") for f in fields})
        have = {f["key"] for f in fields}
        pmc_missing = tuple(n for k, (n, _) in layout.PMC.items() if k not in have)
        pdf = await asyncio.to_thread(_merge, original, _certificate(d["title"], d["version"], q, sig, pmc_missing))
        path = f"{APP_NAME}/docs/signed/{q['id']}.pdf"
        await asyncio.to_thread(put_object, path, pdf, "application/pdf")
        upd = {"status": "signed", **sig, "version": d["version"], "signed_path": path, "signed_sha256": _sha(pdf),
               **({"fills_enc": encrypt(json.dumps(fills))} if fills else {})}
        res = await db[REQ].update_one({"id": q["id"], "status": "pending"}, {"$set": upd})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="You've already done this one")
        req_ids = await required_ids(db, "resident") if q["person_type"] == "resident" else []
        if req_ids and not await db[REQ].count_documents({"person_type": "resident", "person_id": q["person_id"], "status": "pending", "library_id": {"$in": req_ids}}):
            await db.re_residents.update_one({"id": q["person_id"], "program_agreement_signed_at": {"$in": [None, ""]}},
                                             {"$set": {"program_agreement_signed_at": ts.isoformat(), "program_agreement_source": {"kind": "documents", "at": ts.isoformat()}}})
        return {"ok": True, "signed_at_local": sig["signed_at_local"], "title": q["title"]}

    def recipient_routes(prefix: str, base_kind: str, who):
        def kp(me):  # partners on the TEA desk sign as their partner record
            return ("partner", me["partner_id"]) if me.get("role") == "partner_user" else (base_kind, me["id"])

        @r.get(f"/{prefix}")
        async def _list(me=Depends(who)):
            out = await mine(*kp(me))
            if me.get("role") == "super_admin":  # owner: super admins are never locked out
                out["locked"] = 0
            return out

        @r.get(f"/{prefix}/{{qid}}/file")
        async def _file(qid: str, me=Depends(who)):
            return await mine_file(await mine_one(*kp(me), qid))

        @r.get(f"/{prefix}/{{qid}}/form")
        async def _form(qid: str, me=Depends(who)):
            return await form(await mine_one(*kp(me), qid))

        @r.get(f"/{prefix}/{{qid}}/page/{{n}}")
        async def _page(qid: str, n: int, me=Depends(who)):
            q = await mine_one(*kp(me), qid)
            try:
                return png(await asyncio.to_thread(layout.render_page, await lib_pdf(await lib_or_404(q["library_id"])), n))
            except IndexError as e:
                raise HTTPException(status_code=404, detail="No such page") from e

        @r.get(f"/{prefix}-profile")
        async def _prof(me=Depends(who)):
            return await get_profile(db, *kp(me))

        @r.put(f"/{prefix}-profile")
        async def _save_prof(body: ProfileIn, me=Depends(who)):
            return await save_profile(db, *kp(me), body.values, {"id": me["id"], "name": me.get("name") or me.get("first_name"), "self": True})

        _form.__name__, _page.__name__, _prof.__name__, _save_prof.__name__ = f"{base_kind}_doc_form", f"{base_kind}_doc_page", f"{base_kind}_profile", f"{base_kind}_profile_save"

        @r.post(f"/{prefix}/{{qid}}/sign")
        async def _sign(qid: str, body: SignIn, request: Request, me=Depends(who)):
            return await do_sign(await mine_one(*kp(me), qid), body, request)

        _list.__name__, _file.__name__, _sign.__name__ = f"{base_kind}_docs", f"{base_kind}_doc_file", f"{base_kind}_doc_sign"

    # ── Partner library on the TEA desk: documents of residents assigned to or referred by the partner ──
    async def desk_partner_scope(user: dict) -> dict:
        if user.get("role") != "partner_user":
            raise HTTPException(status_code=403, detail="Partners only")
        referred = {x for x in await db.par_referrals.distinct("resident_id", {"submitted_by": user["partner_id"]}) if x and x != "pending"}
        allowed = user.get("allowed_resident_ids")
        ids = None if allowed is None else set(allowed) | referred
        return {"ids": ids, "referred": referred, "assigned": set(allowed or [])}

    @r.get("/partner-desk/residents")
    async def partner_resident_docs(user=Depends(get_user)):
        sc = await desk_partner_scope(user)
        flt = {"person_type": "resident", "status": {"$in": ["pending", "signed"]}, **({"person_id": {"$in": list(sc["ids"])}} if sc["ids"] is not None else {})}
        rows = await db[REQ].find(flt, {"_id": 0, "reminders": 0, "signed_path": 0, "person_email": 0, "fills_enc": 0, "ip": 0, "user_agent": 0, "nonce": 0}).sort("sent_at", -1).to_list(2000)
        for x in rows:
            x["via"] = "referred" if x["person_id"] in sc["referred"] else "assigned" if x["person_id"] in sc["assigned"] else "program"
        rows.sort(key=lambda x: ((x.get("person_name") or "").lower(), x["title"].lower()))
        return {"documents": rows, "signed": sum(1 for x in rows if x["status"] == "signed"), "waiting": sum(1 for x in rows if x["status"] == "pending")}

    @r.get("/partner-desk/residents/{qid}/file")
    async def partner_resident_doc_file(qid: str, user=Depends(get_user)):
        sc = await desk_partner_scope(user)
        q = await db[REQ].find_one({"id": qid, "person_type": "resident"}, {"_id": 0})
        if not q or (sc["ids"] is not None and q["person_id"] not in sc["ids"]):
            raise HTTPException(status_code=404, detail="Document not found")
        if q["status"] != "signed":
            raise HTTPException(status_code=409, detail="Not signed yet")
        return await signed_pdf(q)

    async def resident_dep(token: str = ""):
        return await resident_for_token(db, token)

    recipient_routes("me", "staff", get_user)
    from partner_engine.common import perm_dep  # noqa: PLC0415
    recipient_routes("partner", "partner", perm_dep(db, get_partner, "view_documents"))
    recipient_routes("resident", "resident", resident_dep)
    from vendor_portal import vendor_dep  # noqa: PLC0415
    recipient_routes("vendor", "contract_vendor", vendor_dep(db))
    return r
