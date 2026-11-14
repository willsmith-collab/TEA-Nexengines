"""PDF layout helpers for the simple Documents library: auto-detect blanks, render page images, stamp filled values."""
import io
import re
import threading
import uuid

from pypdf import PdfReader, PdfWriter

PMC = {"pmc_william": ("William Smith", "smith"), "pmc_heather": ("Heather Alexander", "alexander"), "pmc_andrew": ("Andrew McDonald", "mcdonald")}
SCRIPT = {"signature", "initials", "pmc_william", "pmc_heather", "pmc_andrew"}

# (pattern in the label, key). First match wins.
LABEL_KEYS = [
    (r"WORKSITE|SUPERVISOR|RELATIONSHIP|RELATIVE|PROPERTY CONTACT|TRANSIT|CLINICAL|PROVIDER|PROBATION|REFERRING|PLACEMENT", "fill"),
    (r"USER ROLE", "person_role"),
    (r"(?=.*PHONE)(?=.*E-?MAIL)", "email_phone"), (r"FULL NAME|LEGAL NAME|FULL LEGAL", "full_name"),
    (r"(AMBASSADOR|REPRESENTATIVE) NAME", "name_title"), (r"INTAKE DATE|PROGRAM PHASE", "intake_phase"),
    (r"(PARTNER|EMPLOYER|COMPANY|BUSINESS) NAME|ORGANI[SZ]ATION|AGENCY", "organization"),
    (r"DATE OF BIRTH.*SOCIAL|SOCIAL SECURITY|\bSSN\b", "dob_ssn4"), (r"DATE OF BIRTH\s*/\s*PLATFORM", "dob_platform_id"),
    (r"PLATFORM ID\s*/\s*ROOM|ROOM ALLOCATION", "platform_room"), (r"PLATFORM ID\s*/\s*(ASSIGNED )?SITE", "platform_site"),
    (r"CASE MANAGER", "case_manager"), (r"EMERGENCY CONTACT", "emergency_contact"), (r"RESIDENTIAL FACILITY|HOUSE|RESIDENCE LOCATION", "house"),
    (r"POSITION|TITLE|ACCESS LEVEL|DIVISION", "role_detail"), (r"^ROLE", "person_role"),
    (r"USERNAME|E-?MAIL", "email"), (r"PHONE", "phone"), (r"DATE OF BIRTH|\bDOB\b", "dob"),
    (r"ADDRESS", "address"), (r"PLATFORM.*\bID\b|ACCOUNT ID", "platform_id"), (r"^NAME$|PARTICIPANT NAME|RESIDENT NAME", "full_name"),
]


def _key_for(label: str) -> str:
    up = label.upper()
    return next((k for pat, k in LABEL_KEYS if re.search(pat, up)), "fill")


def _items(page) -> list:
    out = []

    def v(text, cm, tm, _fd, fs):
        t = (text or "").strip()
        if t:
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            out.append({"t": t, "x": x, "y": y, "fs": abs((fs or 9) * (tm[3] or 1))})
    page.extract_text(visitor_text=v)
    return out


def c_w(text: str, fs: float) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth  # noqa: PLC0415
    return stringWidth(text, "Times-Roman", fs)


def _box(page_w, page_h, x, top, w, h, page, key, label, required=True):
    return {"id": uuid.uuid4().hex[:10], "page": page, "x": round(x / page_w, 4), "y": round((page_h - top) / page_h, 4),
            "w": round(w / page_w, 4), "h": round(h / page_h, 4), "key": key, "label": label, "required": required, "auto": True}


def detect(pdf: bytes) -> list:
    """Best-guess blanks: underscore lines (label = text just above), 'Signature of…', 'Date …', and the PMC sign-off names."""
    fields = []
    for pi, page in enumerate(PdfReader(io.BytesIO(pdf)).pages):
        pw, ph = float(page.mediabox.width), float(page.mediabox.height)
        items = _items(page)
        for it in items:
            t = it["t"]
            if re.fullmatch(r"_{8,}", t):
                above = sorted([o for o in items if abs(o["x"] - it["x"]) < 12 and 0 < o["y"] - it["y"] < 34 and not o["t"].startswith("_")
                                and o["fs"] <= it["fs"] * 1.15], key=lambda o: o["y"])
                label = " ".join(o["t"] for o in reversed(above)).strip() or "Blank"
                w = min(230.0, pw - it["x"] - 50)
                fields.append(_box(pw, ph, it["x"], it["y"] + 13, w, 13, pi, _key_for(label), label.title()))
            elif m := re.match(r"date:\s*(_{5,})$", t, re.I):
                off = c_w(t[: m.start(1)], it["fs"])
                fields.append(_box(pw, ph, it["x"] + off, it["y"] + 9, min(len(m.group(1)) * it["fs"] * 0.5, 150), 10, pi, "date_signed", "Date"))
            elif (t.lower().startswith("signature of") or t.lower().endswith("signature")) and len(t) < 70 and "pmc" not in t.lower() and not t.isupper():
                fields.append(_box(pw, ph, it["x"], it["y"] + 40, 230, 28, pi, "signature", t))
            elif re.match(r"date (signed|of (designation|signing|signature|execution))", t.lower()):
                fields.append(_box(pw, ph, it["x"], it["y"] + 26, 160, 14, pi, "date_signed", t))
            else:
                key = next((k for k, (n, _) in PMC.items() if t.lower().startswith(n.lower()) and not t.isupper() and len(t) < 40), None)
                if key:
                    fields.append(_box(pw, ph, it["x"], it["y"] + 40, 160, 28, pi, key, f"PMC signature: {PMC[key][0]}", False))
    return fields


def page_count(pdf: bytes) -> list:
    return [{"w": float(p.mediabox.width), "h": float(p.mediabox.height)} for p in PdfReader(io.BytesIO(pdf)).pages]


_PDFIUM_LOCK = threading.Lock()  # pdfium is not thread-safe: concurrent renders crash or drop text (Type3 fonts)


def render_page(pdf: bytes, n: int, scale: float = 1.4) -> bytes:
    import pypdfium2 as pdfium  # noqa: PLC0415
    with _PDFIUM_LOCK:
        doc = pdfium.PdfDocument(pdf)
        try:
            if n < 0 or n >= len(doc):
                raise IndexError(n)
            img = doc[n].render(scale=scale).to_pil()
        finally:
            doc.close()
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _fit(c, text, font, max_size, width):
    size = max_size
    while size > 5 and c.stringWidth(text, font, size) > width:
        size -= 0.5
    return size


def stamp(pdf: bytes, fields: list, values: dict) -> bytes:
    """Draw each field's value inside its box on the original pages (layout untouched)."""
    from reportlab.lib.colors import HexColor  # noqa: PLC0415
    from reportlab.pdfgen import canvas  # noqa: PLC0415
    from .pdf import SCRIPT_FONT  # noqa: PLC0415
    reader = PdfReader(io.BytesIO(pdf))
    out = PdfWriter()
    for pi, page in enumerate(reader.pages):
        mine = [f for f in fields if f["page"] == pi and str(values.get(f["id"]) or "").strip()]
        if mine:
            pw, ph = float(page.mediabox.width), float(page.mediabox.height)
            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(pw, ph))
            for f in mine:
                text = str(values[f["id"]]).strip()
                x, top, w, h = f["x"] * pw, ph - f["y"] * ph, f["w"] * pw, f["h"] * ph
                font = SCRIPT_FONT if f["key"] in SCRIPT else "Helvetica"
                size = _fit(c, text, font, min(h * (0.8 if font == SCRIPT_FONT else 0.72), 22 if font == SCRIPT_FONT else 11), w - 4)
                c.setFillColor(HexColor("#0b1f4d"))
                c.setFont(font, size)
                c.drawString(x + 2, top - h + max(2, (h - size) / 2 + 1), text)
            c.save()
            page.merge_page(PdfReader(io.BytesIO(buf.getvalue())).pages[0])
        out.add_page(page)
    b = io.BytesIO()
    out.write(b)
    return b.getvalue()
