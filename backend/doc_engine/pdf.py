"""Server-side PDF rendering (reportlab): TEA letterhead, document body, and the e-signature page."""
import html
import io
import os
import re

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable, Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .common import ORG

FONT_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "fonts", "GreatVibes-Regular.ttf")
SCRIPT_FONT = "GreatVibes"
SEAL_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "brand", "tea-logo.png")
pdfmetrics.registerFont(TTFont(SCRIPT_FONT, FONT_PATH))

_ss = getSampleStyleSheet()
NAVY = colors.HexColor("#0B1F3A")
GOLD = colors.HexColor("#B08D3C")
S = {
    "org": ParagraphStyle("org", parent=_ss["Title"], fontSize=15, textColor=NAVY, spaceAfter=2, alignment=TA_CENTER),
    "small": ParagraphStyle("small", parent=_ss["Normal"], fontSize=8, textColor=colors.HexColor("#555555"),
                            alignment=TA_CENTER, leading=10),
    "tag": ParagraphStyle("tag", parent=_ss["Italic"], fontSize=8.5, textColor=GOLD, alignment=TA_CENTER, leading=11),
    "title": ParagraphStyle("title", parent=_ss["Heading1"], fontSize=14, textColor=NAVY, spaceBefore=10, spaceAfter=8),
    "h": ParagraphStyle("h", parent=_ss["Heading3"], fontSize=11, textColor=NAVY, spaceBefore=8, spaceAfter=4),
    "body": ParagraphStyle("body", parent=_ss["Normal"], fontSize=10, leading=14, spaceAfter=6),
    "sig": ParagraphStyle("sig", fontName=SCRIPT_FONT, fontSize=34, leading=40, textColor=NAVY),
}


def _inline(text: str) -> str:
    out = html.escape(text)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)


def _letterhead() -> list:
    return [
        Image(SEAL_PATH, width=0.85 * inch, height=0.85 * inch), Spacer(1, 4),
        Paragraph(html.escape(ORG["name"]), S["org"]),
        Paragraph(html.escape(ORG["classification"]), S["small"]),
        Paragraph(f"Principal Office: {html.escape(ORG['principal_office'])} · Executive Office: "
                  f"{html.escape(ORG['executive_office'])}", S["small"]),
        Paragraph(f"“{html.escape(ORG['tagline'])}” · “{html.escape(ORG['tagline_2'])}”", S["tag"]),
        Spacer(1, 4), HRFlowable(width="100%", thickness=1.2, color=GOLD), Spacer(1, 6),
    ]


def _body(content: str) -> list:
    out, para = [], []

    def flush():
        if para:
            out.append(Paragraph("<br/>".join(_inline(x) for x in para), S["body"]))
            para.clear()
    for raw in (content or "").splitlines():
        line = raw.rstrip()
        m = re.match(r"^#{1,6}\s+(.*)", line)
        if m:
            flush()
            out.append(Paragraph(_inline(m.group(1)), S["h"]))
        elif not line.strip():
            flush()
        elif re.match(r"^\s*[-*]\s+", line):
            flush()
            out.append(Paragraph("• " + _inline(re.sub(r"^\s*[-*]\s+", "", line)), S["body"]))
        else:
            para.append(line)
    flush()
    return out


def _story(title: str, content: str, org_header: bool) -> list:
    return [*(_letterhead() if org_header else []), Paragraph(html.escape(title), S["title"]), *_body(content)]


def _build(story: list, title: str) -> bytes:
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, title=title, author=ORG["name"], leftMargin=0.9 * inch,
                      rightMargin=0.9 * inch, topMargin=0.7 * inch, bottomMargin=0.8 * inch).build(story)
    return buf.getvalue()


def render_document(title: str, content: str, org_header: bool = True) -> bytes:
    return _build(_story(title, content, org_header), title)


def render_signed(title: str, content: str, org_header: bool, sig: dict) -> bytes:
    """Original document + an appended signature page with the adopted script-font signature."""
    rows = [["Signer", sig["recipient_name"]], ["Typed name", sig["typed_name"]], ["Signed at (UTC)", sig["signed_at"]],
            ["IP address", sig.get("ip_address") or "unknown"], ["Assignment", sig["assignment_id"]],
            ["Signature ID", sig["id"]]]
    meta = Table([[Paragraph(f"<b>{html.escape(k)}</b>", S["body"]), Paragraph(html.escape(str(v)), S["body"])]
                  for k, v in rows], colWidths=[1.6 * inch, 4.9 * inch])
    meta.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CCCCCC")),
                              ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    page = [PageBreak(), *(_letterhead() if org_header else []), Paragraph("Electronic Signature Page", S["title"]),
            Paragraph(f"Document: <b>{html.escape(title)}</b>", S["body"]), Spacer(1, 18),
            Paragraph(html.escape(sig["typed_name"]), S["sig"]), HRFlowable(width="60%", thickness=0.8, color=NAVY,
                                                                              hAlign="LEFT"),
            Paragraph(f"{html.escape(sig['typed_name'])} · adopted as legal signature", S["small"]), Spacer(1, 14),
            meta, Spacer(1, 10),
            Paragraph("The signer typed their full name and clicked “I adopt this as my legal signature.” "
                      "This page is a permanent part of the signed record.", S["body"])]
    return _build([*_story(title, content, org_header), *page], f"{title} (signed)")
