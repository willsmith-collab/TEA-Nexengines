# Invoice per-resident breakdown (hours, cost/hour, total) on GET /api/fin/invoices/{id} and the /pdf (iteration 294)
import io
import os

import pytest
import requests
from pypdf import PdfReader

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
CORE = "7859f97c-feb3-45f9-8d01-df2554b6410d"
TEST_VENDOR = "e5a5b8ea-0507-4cbb-b926-bda378e7a5a4"
LEADER = "7e57ead0-0000-4000-8000-00000000a001"
TEST_WORKER = "5ce83c84-1d8b-4ac1-9df5-59031d1645f6"


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    d = r.json()
    ss.headers["Authorization"] = f"Bearer {d.get('token') or d.get('access_token')}"
    return ss


@pytest.fixture(scope="module")
def all_invoices(s):
    return s.get(f"{BASE_URL}/api/fin/invoices", params={"limit": 500}).json()["invoices"]


def pdf_text(s, iid):
    r = s.get(f"{BASE_URL}/api/fin/invoices/{iid}/pdf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    rd = PdfReader(io.BytesIO(r.content))
    return rd, [p.extract_text() for p in rd.pages]


# Core Linen invoice: 7 residents, hours parsed from description, sum equals total
def test_core_linen_breakdown(s):
    inv = s.get(f"{BASE_URL}/api/fin/invoices/{CORE}").json()
    rows = inv["resident_breakdown"]
    assert len(rows) == 7
    ag = next(r for r in rows if r["name"] == "Angelia Glover")
    assert ag["reg_hours"] == 40 and ag["ot_hours"] == 2.33 and ag["rate"] == 14.0 and ag["total"] == 608.93
    assert round(sum(r["total"] for r in rows), 2) == inv["total_amount"] == 3682.70
    for r in rows:
        assert set(r) == {"resident_id", "name", "item", "reg_hours", "ot_hours", "rate", "total"}
        assert abs(r["reg_hours"] * r["rate"] + r["ot_hours"] * r["rate"] * 1.5 - r["total"]) < 0.02


def test_core_linen_pdf(s):
    rd, pages = pdf_text(s, CORE)
    t = "\n".join(pages)
    for k in ("RESIDENTS (7)", "HOURS", "COST / HOUR", "TOTAL", "Angelia Glover", "40 + 2.33 OT", "$14.00/hr", "$608.93",
              "Total hours", "249.82 + 8.82 OT", "$3,682.70", "REMIT PAYMENT TO", "Balance due"):
        assert k in t, k
    assert t.index("Total hours") < t.index("REMIT PAYMENT TO")


# Every invoice: breakdown sums to the line totals; each resident_id appears; PDF renders
def test_all_invoices_breakdown_consistent(s, all_invoices):
    bad = []
    for i in all_invoices:
        inv = s.get(f"{BASE_URL}/api/fin/invoices/{i['id']}").json()
        rows = inv["resident_breakdown"]
        lt = round(sum(x["line_total"] for x in inv["lines"]), 2)
        if round(sum(r["total"] or 0 for r in rows), 2) != lt:
            bad.append((i["id"], "sum", lt))
        ids = {r["resident_id"] for r in rows}
        if not set(inv.get("resident_ids") or []) <= ids:
            bad.append((i["id"], "missing ids"))
        for r in rows:
            if r["reg_hours"] is None and (r["rate"] is not None or r["ot_hours"] not in (None, 0)):
                bad.append((i["id"], "no-hours row has rate/ot", r))
            if r["reg_hours"] is not None and r["rate"] is None and r["reg_hours"] > 0:
                bad.append((i["id"], "hours row lacks rate", r))
    assert not bad, bad[:10]


@pytest.mark.parametrize("pick", ["payable_landlord", "receivable_landlord", "largest"])
def test_pdf_kinds(s, all_invoices, pick):
    if pick == "largest":
        i = max(all_invoices, key=lambda x: len(x.get("resident_ids") or []))
    else:
        flow, vt = pick.split("_")
        cands = [x for x in all_invoices if x.get("flow") == flow and x.get("vendor_type") == vt]
        i = max(cands, key=lambda x: len(x.get("resident_ids") or []))
    inv = s.get(f"{BASE_URL}/api/fin/invoices/{i['id']}").json()
    rd, pages = pdf_text(s, i["id"])
    t = "\n".join(pages)
    print(pick, i["id"], len(inv["resident_breakdown"]), len(pages), inv["resident_breakdown"][:3])
    assert f"RESIDENTS ({len({r['resident_id'] for r in inv['resident_breakdown']})})" in t
    assert "REMIT PAYMENT TO" in t and "Balance due" in t
    for r in inv["resident_breakdown"]:
        assert r["name"][:20] in t


# New resident_labor invoice on TEST Roofing LLC: reg_hours/bill_rate stored on lines; hidden test-resident appears as '—'
def test_new_labor_invoice_breakdown_and_void(s):
    body = {"vendor_id": TEST_VENDOR, "period_start": "2026-11-02", "period_end": "2026-11-08", "invoice_date": "2026-11-09",
            "lines": [{"resident_id": LEADER, "reg_hours": 40, "ot_hours": 3.5, "pay_rate": 10, "bill_rate": 12.5},
                      {"resident_id": TEST_WORKER, "reg_hours": 5, "ot_hours": 0, "pay_rate": 10, "bill_rate": 12}]}
    r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    iid = (d.get("invoice") or d).get("id")
    try:
        inv = s.get(f"{BASE_URL}/api/fin/invoices/{iid}").json()
        rows = inv["resident_breakdown"]
        print(rows, inv.get("test_lines_hidden"), inv["total_amount"])
        lr = next(x for x in rows if x["resident_id"] == LEADER)
        assert lr["reg_hours"] == 40 and lr["ot_hours"] == 3.5 and lr["rate"] == 12.5
        assert lr["total"] == round(40 * 12.5 + 3.5 * 12.5 * 1.5, 2)
        assert {x["resident_id"] for x in rows} == {LEADER, TEST_WORKER}
        rd, pages = pdf_text(s, iid)
        t = "\n".join(pages)
        print(t)
        assert "40 + 3.5 OT" in t and "$12.50/hr" in t and "RESIDENTS (2)" in t
    finally:
        v = s.patch(f"{BASE_URL}/api/fin/invoices/{iid}/void", json={"void_reason": "TEST iteration 294 breakdown check"})
        print("void", v.status_code, v.text[:200])
        assert v.status_code == 200
