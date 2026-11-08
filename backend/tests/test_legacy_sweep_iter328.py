# Old-portal sweep (finance_engine/legacy_sweep.py) + imported invoice 90B32E31 checks
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
IMPORTED = "90b32e31-0699-4eb1-ad82-2bfd14f99862"


def _tok(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code} {r.text[:200]}")
    d = r.json()
    t = d.get("token") or d.get("access_token")
    s = requests.Session()
    if t:
        s.headers["Authorization"] = f"Bearer {t}"
    s.cookies.update(r.cookies)
    return s


@pytest.fixture(scope="module")
def sa():
    return _tok("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff():
    return _tok("test.t1sweep@theexchangealliance.org", "975310")


@pytest.fixture(scope="module")
def sweep(sa):
    r = sa.get(f"{API}/fin/legacy-sweep", timeout=120)
    assert r.status_code == 200, r.text
    return r.json()


# Sweep list
def test_sweep_sa(sweep):
    assert sweep["old_total"] == 132
    assert sweep["missing"] == []


def test_sweep_non_sa_403(staff):
    r = staff.get(f"{API}/fin/legacy-sweep", timeout=60)
    assert r.status_code == 403, r.text


def test_sweep_unauth(sa):
    r = requests.get(f"{API}/fin/legacy-sweep", timeout=60)
    assert r.status_code in (401, 403)


def test_import_non_sa_403(staff):
    r = staff.post(f"{API}/fin/legacy-sweep/import", json={"ids": [IMPORTED]}, timeout=60)
    assert r.status_code == 403


# Import: already present -> 409, no duplicates
def test_import_already_here_409(sa):
    before = [i for i in sa.get(f"{API}/fin/invoices", timeout=60).json()["invoices"] if i.get("invoice_number") == "90B32E31"]
    r = sa.post(f"{API}/fin/legacy-sweep/import", json={"ids": [IMPORTED]}, timeout=120)
    assert r.status_code == 409, r.text
    assert "already here" in r.json()["detail"]
    after = [i for i in sa.get(f"{API}/fin/invoices", timeout=60).json()["invoices"] if i.get("invoice_number") == "90B32E31"]
    assert len(after) == len(before) == 1


def test_import_bogus_id_409(sa):
    r = sa.post(f"{API}/fin/legacy-sweep/import", json={"ids": ["not-a-real-id"]}, timeout=120)
    assert r.status_code == 409


def test_import_bad_body_422(sa):
    r = sa.post(f"{API}/fin/legacy-sweep/import", json={"ids": "x"}, timeout=30)
    assert r.status_code == 422


# Imported invoice
@pytest.fixture(scope="module")
def inv(sa):
    invs = [i for i in sa.get(f"{API}/fin/invoices", timeout=60).json()["invoices"] if i.get("invoice_number") == "90B32E31"]
    assert len(invs) == 1
    return invs[0]


def test_invoice_fields(inv):
    assert inv["status"] == "approved"
    assert round(inv["total_amount"], 2) == 2125.76
    assert inv["vendor_name"] == "Core Linen Services"
    assert inv.get("legacy_import") is True
    print(inv.get("period_start"), inv.get("period_end"), inv.get("pay_date"), inv.get("balance_due"))


def test_invoice_lines(sa, inv):
    r = sa.get(f"{API}/fin/invoices/{inv['id']}", timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    lines = d.get("lines") or (d.get("invoice") or {}).get("lines") or []
    names = sorted(l["resident_name"] for l in lines)
    assert names == sorted(["Angelia Glover", "Holly Marcus", "Tina Mills", "Timothy Downs"]), names
    assert round(sum(l["line_total"] for l in lines), 2) == 2125.76


def test_invoice_document_pdf(sa, inv):
    r = sa.get(f"{API}/fin/invoices/{inv['id']}/document", timeout=60)
    assert r.status_code == 200, r.text[:200]
    assert r.content[:4] == b"%PDF"
