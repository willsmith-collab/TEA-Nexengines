"""Resident Contact List (SA Controls): read-only name / DOB / phone / property / status export, CSV or PDF, built on demand."""
import csv
import io
import re
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from doc_engine.profiles import TZ, contact_fields
from resident_engine.access import can_ssn_dob
from resident_engine.common import actor, hide_dob, new_id, now

PERM = "export_resident_contacts"
ACTION = "resident_contact_export"
CAP = 500
HIDDEN = ("archived", "exited")
NO_ACCESS = ("partner_user", "partner", "resident")
PROJ = {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "dob": 1, "date_of_birth": 1, "mobile_phone_enc": 1}


def can_export(user: dict) -> bool:
    if user.get("role") in NO_ACCESS:
        return False
    return user.get("role") == "super_admin" or PERM in (user.get("staff_permissions") or [])


def fmt_dob(v: str) -> str:
    s = str(v or "").strip()
    for f in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(s[:10] if f == "%Y-%m-%d" else s, f).strftime("%m/%d/%Y")
        except ValueError:
            continue
    return s


def fmt_phone(v: str) -> str:
    s = str(v or "").strip()
    d = re.sub(r"\D", "", s)
    if len(d) == 11 and d[0] == "1":
        d = d[1:]
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else s


def safe_cell(v: str) -> str:
    s = str(v or "")
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


class ExportIn(BaseModel):
    resident_ids: List[str]
    format: str
    include_archived: bool = False
    filters: Optional[dict] = None


async def contact_rows(db, rids: Optional[list], include_archived: bool) -> tuple:
    """Rows sorted by last name; returns (rows, unreadable_count)."""
    flt = {"is_test": {"$ne": True}}
    if rids is not None:
        flt["id"] = {"$in": rids}
    if not include_archived:
        flt["status"] = {"$nin": list(HIDDEN)}
    res = await db.re_residents.find(flt, PROJ).to_list(5000)
    ids = [r["id"] for r in res]
    intakes = {}
    async for i in db.re_intake.find({"resident_id": {"$in": ids}}, {"_id": 0}).sort("created_at", 1):
        intakes[i["resident_id"]] = i
    ra = {a["resident_id"]: a.get("property_id") async for a in db.re_room_assignments.find({"resident_id": {"$in": ids}, "status": "active"}, {"_id": 0, "resident_id": 1, "property_id": 1})}
    props = {p["id"]: p.get("property_name") or p.get("name") or p["id"] async for p in db.re_properties.find({}, {"_id": 0, "id": 1, "name": 1, "property_name": 1})}
    rows, bad = [], 0
    for r in res:
        try:
            cf = contact_fields(r, intakes.get(r["id"]))
            pid = ra.get(r["id"])
            rows.append({"id": r["id"], "first_name": r.get("first_name") or "", "last_name": r.get("last_name") or "",
                         "name": f"{r.get('first_name') or ''} {r.get('last_name') or ''}".strip(), "status": r.get("status") or "",
                         "dob": fmt_dob(cf["dob"]) if cf["dob"] else "", "phone": fmt_phone(cf["phone"]) if cf["phone"] else "",
                         "property_id": pid or "", "property": props.get(pid, "Unassigned") if pid else "Unassigned"})
        except Exception:  # noqa: BLE001
            bad += 1
    rows.sort(key=lambda x: (x["last_name"].lower(), x["first_name"].lower(), x["id"]))
    return rows, bad


def to_csv(rows: list) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Date of Birth", "Phone", "Property", "Status"])
    for r in rows:
        w.writerow([safe_cell(r[k]) for k in ("name", "dob", "phone", "property")] + [safe_cell(r["status"].replace("_", " ").title())])
    return buf.getvalue().encode("utf-8-sig")


def to_pdf(rows: list, by: str) -> bytes:
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
    from reportlab.lib.units import inch  # noqa: PLC0415
    from reportlab.pdfgen import canvas as rl_canvas  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: PLC0415

    class Numbered(rl_canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._pages = []

        def showPage(self):  # noqa: N802
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self._pages)
            for p in self._pages:
                self.__dict__.update(p)
                self.setFont("Helvetica", 8)
                self.drawRightString(letter[0] - 0.6 * inch, 0.45 * inch, f"Page {self._pageNumber} of {n}")
                self.drawString(0.6 * inch, 0.45 * inch, "Confidential: contains personal information")
                super().showPage()
            super().save()

    ss = getSampleStyleSheet()
    cell = ss["BodyText"].clone("cell", fontSize=8.5, leading=10.5)
    stamp = datetime.now(TZ).strftime("%m/%d/%Y %I:%M %p ET")
    head = [Paragraph("Resident Contact List", ss["Title"]),
            Paragraph(f"Generated {stamp} by {by} · {len(rows)} resident(s)", ss["Normal"]),
            Paragraph("<b>Confidential: contains personal information</b>", ss["Normal"]), Spacer(1, 10)]
    data = [["Name", "Date of Birth", "Phone", "Property", "Status"]] + [
        [Paragraph(r["name"] or "—", cell), r["dob"], r["phone"], Paragraph(r["property"], cell), r["status"].replace("_", " ").title()] for r in rows]
    t = Table(data, colWidths=[2.0 * inch, 1.0 * inch, 1.25 * inch, 2.15 * inch, 0.9 * inch], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b1a33")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f4f8")]),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c8ccd4")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch, topMargin=0.6 * inch, bottomMargin=0.75 * inch,
                      title="Resident Contact List", author=by).build([*head, t], canvasmaker=Numbered)
    return out.getvalue()


async def audit(db, user: dict, outcome: str, fmt: Optional[str] = None, ids: Optional[list] = None, filters: Optional[dict] = None) -> None:
    ids = ids or []
    await db.sys_console_audit.insert_one({"id": new_id(), "at": now(), "actor": actor(user), "target_kind": "resident_contacts", "target_id": None,
                                           "target_label": f"{len(ids)} resident(s)", "action": ACTION, "outcome": outcome,
                                           "format": fmt, "count": len(ids),
                                           "changes": {"format": fmt, "count": len(ids), "resident_ids": ids, "filters": filters or {}}})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/contacts", tags=["resident-contacts"])

    async def guard(user: dict, **kw) -> None:
        if not can_export(user):
            await audit(db, user, "denied", **kw)
            raise HTTPException(status_code=403, detail="You don't have permission to export resident contacts")

    @r.get("/residents")
    async def residents(include_archived: bool = False, user=Depends(get_user)):
        await guard(user)
        rows, bad = await contact_rows(db, None, include_archived)
        if not can_ssn_dob(user):
            rows = [hide_dob(x, ["dob"]) for x in rows]
        return {"residents": rows, "unreadable": bad, "cap": CAP}

    @r.post("/export")
    async def export(body: ExportIn, user=Depends(get_user)):
        fmt = (body.format or "").lower()
        ids = list(dict.fromkeys(body.resident_ids))
        filters = {**(body.filters or {}), "include_archived": body.include_archived}
        await guard(user, fmt=fmt, ids=ids, filters=filters)
        if fmt not in ("csv", "pdf"):
            raise HTTPException(status_code=422, detail="Format must be CSV or PDF")
        if not ids:
            raise HTTPException(status_code=422, detail="Select at least one resident")
        if len(ids) > CAP:
            raise HTTPException(status_code=422, detail=f"One download is capped at {CAP} residents — you selected {len(ids)}")
        rows, bad = await contact_rows(db, ids, body.include_archived)
        if not rows:
            raise HTTPException(status_code=422, detail="None of the selected residents could be read")
        skipped = len(ids) - len(rows)
        full = can_ssn_dob(user)
        if not full:
            rows = [hide_dob(x, ["dob"]) for x in rows]
        await audit(db, user, "allowed", fmt=fmt, ids=[x["id"] for x in rows], filters={**filters, "skipped": skipped, "full_dob": full})
        stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M")
        content = to_csv(rows) if fmt == "csv" else to_pdf(rows, user.get("name") or user.get("email") or "staff")
        media = "text/csv; charset=utf-8" if fmt == "csv" else "application/pdf"
        return Response(content=content, media_type=media, headers={
            "Content-Disposition": f'attachment; filename="resident-contacts-{stamp}.{fmt}"', "Cache-Control": "no-store",
            "X-Skipped-Count": str(skipped), "X-Row-Count": str(len(rows)), "Access-Control-Expose-Headers": "X-Skipped-Count, X-Row-Count, Content-Disposition"})

    @r.get("/recent")
    async def recent(user=Depends(get_user)):
        await guard(user)
        rows = await db.sys_console_audit.find({"action": ACTION, "outcome": "allowed"}, {"_id": 0, "id": 1, "at": 1, "actor": 1, "format": 1, "count": 1}).sort("at", -1).to_list(10)
        return {"downloads": rows}

    return r
