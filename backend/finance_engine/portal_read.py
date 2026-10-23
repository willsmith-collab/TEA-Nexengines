"""Deterministic reader for the Landlord Portal Full Ledger PDF (text from pypdf): labor invoices, receipts, vendors."""
import re

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONEY = re.compile(r"^-?\$-?[\d,]+\.\d\d$")
INV = re.compile(r"^[0-9A-F]{8}$")
FOOT = re.compile(r"^(Landlord Portal Full Ledger · .*|Page \d+)$")
SEC = re.compile(r"^(\d) · ")
INV_HEAD = ["ISSUED", "INVOICE", "EMPLOYER / VENDOR", "CYCLE · PAY PERIOD", "STATUS", "PAID / VOIDED", "ISSUED BY", "TOTAL BILL"]
RES_HEAD = ["RESIDENT", "POSITION", "HOURS", "OT", "PAY RATE", "BILL RATE", "WAGES (PAY)", "OVERHEAD", "BILLED"]
REC_HEAD = ["RECEIVED", "INVOICE", "EMPLOYER / VENDOR", "METHOD", "MEMO", "RECORDED BY", "STATUS", "AMOUNT"]


def money(s: str) -> float:
    return round(float(re.sub(r"[^\d.\-]", "", s.replace("$-", "-$")) or 0), 2)


def num(s: str) -> float:
    s = s.strip()
    return 0.0 if s in ("—", "-", "") else round(float(re.sub(r"[^\d.\-]", "", s) or 0), 2)


def _lines(pages: list) -> list:
    return [ln.strip() for p in pages for ln in (p or "").splitlines() if ln.strip() and not FOOT.match(ln.strip())]


def _sections(lines: list) -> dict:
    out, cur = {0: []}, 0
    for ln in lines:
        m = SEC.match(ln)
        if m and int(m.group(1)) == cur + 1:
            cur = int(m.group(1))
            out[cur] = []
            continue
        out.setdefault(cur, []).append(ln)
    return out


def _blocks(lines: list, head: list) -> list:
    n, out, i = len(head), [], 0
    while i < len(lines):
        if lines[i:i + n] == head:
            j = i + n
            while j < len(lines) and lines[j:j + n] != head:
                j += 1
            out.append(lines[i + n:j])
            i = j
        else:
            i += 1
    return out


def _invoice(b: list) -> dict:
    issued, number = b[0], b[1]
    k = next(i for i, x in enumerate(b) if i > 1 and re.search(r" · (\d{4}-\d{2}-\d{2} )?→", x))
    vendor = " ".join(b[2:k]).strip(" ·")
    email = re.search(r"[\w.+-]+@[\w.-]+", vendor)
    vendor = re.sub(r"\s*·?\s*[\w.+-]+@[\w.-]+\s*$", "", vendor).strip(" ·")
    cyc = re.match(r"(.+?) · (?:(\d{4}-\d{2}-\d{2}) )?→\s*(\d{4}-\d{2}-\d{2})?", b[k])
    s = k + 1
    end = cyc.group(3)
    if not end and cyc.group(2) and DATE.match(b[s]):
        end, s = b[s], s + 1
    status = b[s].upper()
    t = next(i for i in range(s + 1, len(b)) if MONEY.match(b[i]))
    meta = " ".join(b[s + 1:t - 1])
    issued_by = b[t - 1]
    paid = re.search(r"paid (\d{4}-\d{2}-\d{2})", meta)
    void = re.search(r"voided\s+(\d{4}-\d{2}-\d{2})(?: by \S+)?(?:\s*—\s*(.*))?", meta)
    rows, r = [], t + 1 + len(RES_HEAD) if b[t + 1:t + 1 + len(RES_HEAD)] == RES_HEAD else None
    isnum = lambda x: bool(re.match(r"^(—|-?[\d,]+(\.\d+)?)$", x))  # noqa: E731
    while r is not None and r < len(b) and b[r] != "Totals":
        if b[r:r + len(RES_HEAD)] == RES_HEAD:
            r += len(RES_HEAD)
            continue
        j = next(j for j in range(r + 1, len(b) - 7) if isnum(b[j + 1]) and isnum(b[j + 2]) and all(MONEY.match(x) for x in b[j + 3:j + 8]))
        text = [x for x in b[r:j] if not re.match(r"^\d{4}-\d{2}-\d{2}T", x)]
        name = re.sub(r"\s*·\s*(archived|discharged|deleted).*$", "", text[0]).strip()
        pos = " ".join(text[1:] + ([] if b[j] == "—" else [b[j]])) or None
        c = b[j + 1:j + 8]
        rows.append({"resident": name, "position": pos, "hours": num(c[0]), "ot": num(c[1]), "pay_rate": num(c[2]), "bill_rate": num(c[3]),
                     "wages": num(c[4]), "overhead": num(c[5]), "billed": num(c[6]), "archived": "archived" in text[0]})
        r = j + 8
    return {"invoice_number": number, "issued": issued, "vendor": vendor, "vendor_email": email.group(0) if email else None,
            "cycle": cyc.group(1).strip(), "period_start": cyc.group(2), "period_end": end, "portal_status": status,
            "status": "voided" if void or status.startswith("VOID") else "paid" if status.startswith("PAID") else "approved",
            "paid_on": paid.group(1) if paid else None, "voided_on": void.group(1) if void else None,
            "void_reason": (void.group(2) or "").strip() or None if void else None, "issued_by": issued_by, "total": money(b[t]), "lines": rows}


def _receipt(b: list) -> list:
    out, i = [], 0
    while i < len(b):
        if DATE.match(b[i]) and i + 2 < len(b) and INV.match(b[i + 1]):
            t = next((j for j in range(i + 2, len(b)) if MONEY.match(b[j])), None)
            if t is None:
                break
            seg = b[i:t + 1]
            out.append({"received": seg[0], "invoice_number": seg[1], "vendor": seg[2], "method": seg[3], "memo": " ".join(seg[4:-3]),
                        "recorded_by": seg[-3], "status": seg[-2].lower(), "amount": money(seg[-1])})
            i = t + 1
        else:
            i += 1
    return out


def _rows(b: list, first) -> list:
    """Rows that start with a date line and end with an amount line (wrapped cells in between)."""
    out, i = [], 0
    while i < len(b):
        if DATE.match(b[i]) and first(b, i):
            t = next((j for j in range(i + 1, len(b)) if MONEY.match(b[j])), None)
            if t is None:
                break
            out.append(b[i:t + 1])
            i = t + 1
        else:
            i += 1
    return out


def _payments(b: list) -> list:
    """§4 landlord payments: date, cycle, property, memo…, rent invoice, logged by, amount."""
    return [{"date": r[0], "cycle": r[1], "property": None if r[2] == "—" else r[2], "memo": " ".join(r[3:-3]),
             "rent_invoice": None if r[-3] == "—" else r[-3], "logged_by": r[-2], "amount": money(r[-1])}
            for r in _rows(b, lambda b, i: i + 1 < len(b) and re.match(r"^[A-Z][a-z]+ \d{4}$", b[i + 1]))]


def _reimbursables(b: list) -> list:
    """§5 reimbursables (Wi-Fi etc. LIFE fronted, credited on the next rent invoice): date, description, status, applied…, logged by, amount."""
    out = []
    for r in _rows(b, lambda b, i: i + 2 < len(b) and not DATE.match(b[i + 1])):
        k = next((j for j in range(2, len(r)) if r[j] in ("APPLIED", "PENDING", "VOID", "VOIDED")), 2)
        out.append({"date": r[0], "description": " ".join(r[1:k]), "status": r[k].lower(), "applied": " ".join(r[k + 1:-2]) or None,
                    "logged_by": r[-2], "amount": money(r[-1])})
    return out


def _header(lines: list) -> dict:
    full = "\n".join(lines[:80])
    g = lambda pat: (m.group(1) if (m := re.search(pat, full)) else None)  # noqa: E731
    rng = re.search(r"Range: (\d{4}-\d{2}-\d{2}) → (\d{4}-\d{2}-\d{2})", full)
    cnt = re.search(r"Invoices in range\n\s*(\d+) · (\d+) pending · (\d+) paid · (\d+) void", full)
    return {"range_start": rng and rng.group(1), "range_end": rng and rng.group(2),
            "invoices": cnt and {"total": int(cnt.group(1)), "pending": int(cnt.group(2)), "paid": int(cnt.group(3)), "void": int(cnt.group(4))},
            "billed": money(g(r"Billed \(excl\. void\)\n\s*(\$[\d,.]+)") or "0"), "received": money(g(r"Payments received\n\s*(\$[\d,.]+)") or "0"),
            "outstanding": money(g(r"Outstanding \(pending\)\n\s*(\$[\d,.]+)") or "0"), "voided": money(g(r"Voided\n\s*(\$[\d,.]+)") or "0"),
            "landlord_paid": money(g(r"Landlord payments logged \(Clearinghouse\)\n\s*(\$[\d,.]+)") or "0"),
            "reimb_applied": money(g(r"Reimbursables · pending / applied\n\s*\$[\d,.]+ / (\$[\d,.]+)") or "0")}


def parse(pages: list) -> dict:
    lines = _lines(pages)
    if not any("Landlord Portal" in x for x in lines[:5]):
        raise ValueError("This doesn't look like a Landlord Portal Full Ledger")
    sec = _sections(lines)
    invoices, bad = [], []
    for b in _blocks(sec.get(1, []), INV_HEAD):
        try:
            invoices.append(_invoice(b))
        except (StopIteration, IndexError, AttributeError):
            bad.append(" ".join(b[:3]))
    return {"header": _header(lines), "invoices": invoices, "receipts": _receipt(sec.get(2, [])), "unread": bad,
            "landlord_payments": _payments(sec.get(4, [])), "reimbursables": _reimbursables(sec.get(5, []))}
