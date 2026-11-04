# Invoice overpayment -> neutral margin (iteration 307): problems feed + PDF balance
import os, io, pytest, requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
INV = "a22c1bd0-9cba-461e-8587-892b3203026e"


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers["Authorization"] = f"Bearer {tok}"
    return ss


def _items(data):
    if isinstance(data, list):
        return data
    for k in ("problems", "items", "rows"):
        if k in data:
            return data[k]
    return []


def test_problems_has_no_invoice_overpaid(s):
    r = s.get(f"{BASE_URL}/api/problems")
    assert r.status_code == 200, r.text[:300]
    items = _items(r.json())
    assert isinstance(items, list)
    assert not [i for i in items if i.get("code") == "invoice_overpaid"]
    assert "invoice_overpaid" not in r.text


def _find_invoice_endpoint(s):
    for path in (f"/api/fin/invoices/{INV}", f"/api/finance/invoices/{INV}"):
        r = s.get(BASE_URL + path)
        if r.status_code == 200:
            return path, r.json()
    pytest.skip("invoice detail endpoint not found")


def test_invoice_has_margin(s):
    path, inv = _find_invoice_endpoint(s)
    inv = inv.get("invoice", inv)
    print(path, inv.get("invoice_number"), inv.get("total_amount"), inv.get("paid_amount"), inv.get("balance_due"), inv.get("legacy_import"))
    assert inv["paid_amount"] > inv["total_amount"]
    assert round(-inv["balance_due"], 2) == 85.00


def test_invoice_pdf_balance_zero(s):
    path, _ = _find_invoice_endpoint(s)
    r = s.get(BASE_URL + path + "/pdf")
    assert r.status_code == 200, r.status_code
    assert r.content[:4] == b"%PDF"
    from pypdf import PdfReader
    text = "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages)
    print(text[-600:])
    assert "-$" not in text and "$-" not in text
    assert "overpaid" not in text.lower()
