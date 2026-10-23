# Monthly statement check (fin/statements): upload, list, review, act (keep/reopen/add/archive/delete), spending
import os
import time

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/fin/statements"
SID = "6da42c4a-6141-4535-8612-57574ae29cd7"
PDF = "/tmp/stmt.pdf"
DO_UPLOAD = os.environ.get("STMT_UPLOAD") == "1"  # costs AI credits — only run on demand

_db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def _login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"login failed {ident}: {r.status_code} {r.text[:200]}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return _login("qa.partner@theexchangealliance.org", "123456")


def _review(sa):
    r = sa.get(f"{API}/{SID}")
    assert r.status_code == 200, r.text
    return r.json()


def _act(sa, key, action, note=""):
    return sa.post(f"{API}/{SID}/act", json={"key": key, "action": action, "note": note})


# --- list / review ---
def test_list(sa):
    r = sa.get(API)
    assert r.status_code == 200
    items = r.json()["items"]
    assert any(x["id"] == SID for x in items)
    assert all("lines" not in x for x in items)


def test_review_ready(sa):
    d = _review(sa)
    assert d["status"] == "ready"
    assert d["header"]["month"] == "2026-05"
    assert d["line_count"] == 119, d["line_count"]
    assert d["warnings"] == [], d["warnings"]
    states = {it["state"] for it in d["items"]}
    assert states <= {"diff", "pdf_only", "app_only", "match"}
    assert sum(d["counts"].values()) == len(d["items"])
    print("counts", d["counts"])


def test_review_404(sa):
    assert sa.get(f"{API}/nope-not-real").status_code == 404


# --- auth / validation ---
def test_non_sa_forbidden(partner):
    assert partner.get(API).status_code == 403
    assert partner.get(f"{API}/{SID}").status_code == 403
    r = partner.post(API, files={"file": ("a.pdf", open(PDF, "rb"), "application/pdf")})
    assert r.status_code == 403
    assert partner.post(f"{API}/{SID}/act", json={"key": "x", "action": "keep"}).status_code == 403


def test_unauth():
    assert requests.get(API).status_code in (401, 403)


def test_upload_non_pdf(sa):
    r = sa.post(API, files={"file": ("a.txt", b"hello world", "text/plain")})
    assert r.status_code == 422, r.text


def test_upload_pdf_not_statement(sa):
    # a valid tiny PDF without a period -> 422
    minimal = (b"%PDF-1.1\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
               b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 10 10]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF")
    r = sa.post(API, files={"file": ("x.pdf", minimal, "application/pdf")})
    assert r.status_code == 422, f"{r.status_code} {r.text[:200]}"


def test_upload_corrupt_pdf(sa):
    r = sa.post(API, files={"file": ("bad.pdf", b"%PDF-garbage not a real pdf", "application/pdf")})
    print("corrupt pdf ->", r.status_code, r.text[:200])
    assert r.status_code in (400, 422), f"corrupt PDF returned {r.status_code}"


# --- act ---
def test_keep_reopen(sa):
    d = _review(sa)
    it = next(x for x in d["items"] if x["state"] != "match" and not x.get("resolved"))
    before = d["counts"].get("resolved", 0)
    assert _act(sa, it["key"], "keep", "TEST keep").status_code == 200
    d2 = _review(sa)
    got = next(x for x in d2["items"] if x["key"] == it["key"])
    assert got["resolved"]["action"] == "kept" and got["resolved"]["note"] == "TEST keep"
    assert d2["counts"].get("resolved", 0) == before + 1
    assert _act(sa, it["key"], "reopen").status_code == 200
    got = next(x for x in _review(sa)["items"] if x["key"] == it["key"])
    assert not got.get("resolved")


def test_invalid_action(sa):
    d = _review(sa)
    m = next(x for x in d["items"] if x["state"] == "match")
    assert _act(sa, m["key"], "add").status_code == 422
    assert _act(sa, m["key"], "bogus").status_code == 422
    po = next((x for x in d["items"] if x["state"] == "pdf_only"), None)
    if po:
        assert _act(sa, po["key"], "use_pdf").status_code == 422
    assert _act(sa, "no-such-key", "keep").status_code == 404


def test_add_spend_line(sa):
    d = _review(sa)
    it = next((x for x in d["items"] if x["state"] == "pdf_only" and x["type"] == "spend" and not x.get("resolved")), None)
    if not it:
        pytest.skip("no pdf_only spend line")
    try:
        r = _act(sa, it["key"], "add")
        assert r.status_code == 200, r.text
        got = next(x for x in _review(sa)["items"] if x["key"] == it["key"])
        assert got["state"] == "match", got
        assert got["app"]["kind"] == "spend" and abs(got["app"]["amount"] - it["pdf"]["amount"]) < 0.01
        sp = sa.get(f"{API}/spending").json()["months"]
        assert any(m["month"] == "2026-05" for m in sp), sp
        # can't add again
        assert _act(sa, it["key"], "add").status_code == 422
    finally:
        _db["fin_program_spend"].delete_many({"statement_id": SID})


def test_app_only_spend_archive_then_delete(sa):
    _db["fin_program_spend"].delete_many({"id": {"$in": ["TEST-spend-1", "TEST-spend-2"]}})
    _db["fin_program_spend"].insert_many([
        {"id": "TEST-spend-1", "date": "2026-05-15", "category": "TEST", "description": "TEST extra", "amount": 12.34},
        {"id": "TEST-spend-2", "date": "2026-05-16", "category": "TEST", "description": "TEST extra2", "amount": 5.00}])
    try:
        d = _review(sa)
        k1, k2 = "app:spend:TEST-spend-1", "app:spend:TEST-spend-2"
        it = next(x for x in d["items"] if x["key"] == k1)
        assert it["state"] == "app_only" and it["type"] == "spend"
        assert _act(sa, k1, "archive", "TEST arch").status_code == 200
        doc = _db["fin_program_spend"].find_one({"id": "TEST-spend-1"})
        assert doc["archived"] is True and doc["archive_note"] == "TEST arch"
        assert all(x["key"] != k1 for x in _review(sa)["items"])
        assert _act(sa, k2, "delete").status_code == 200
        assert _db["fin_program_spend"].find_one({"id": "TEST-spend-2"}) is None
        assert all(x["key"] != k2 for x in _review(sa)["items"])
    finally:
        _db["fin_program_spend"].delete_many({"id": {"$in": ["TEST-spend-1", "TEST-spend-2"]}})


def test_archive_on_pdf_only_rejected(sa):
    d = _review(sa)
    po = next((x for x in d["items"] if x["state"] == "pdf_only"), None)
    if not po:
        pytest.skip("no pdf_only")
    assert _act(sa, po["key"], "archive").status_code == 422


# --- upload + AI read (once) ---
@pytest.mark.skipif(not DO_UPLOAD, reason="set STMT_UPLOAD=1 to run the paid AI upload")
def test_upload_and_read(sa):
    with open(PDF, "rb") as f:
        r = sa.post(API, files={"file": ("TEST_stmt.pdf", f, "application/pdf")})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "reading" and d["header"]["month"] == "2026-05" and d["header"]["sections"]
    sid = d["id"]
    t0 = time.time()
    try:
        while time.time() - t0 < 240:
            g = sa.get(f"{API}/{sid}").json()
            if g["status"] != "reading":
                break
            time.sleep(10)
        print("read took", round(time.time() - t0), "s status", g["status"], "lines", g.get("line_count"), "warnings", g.get("warnings"), g.get("error"))
        assert g["status"] == "ready", g.get("error")
        assert g["line_count"] == 119
        assert g["warnings"] == []
        print("counts", g["counts"])
    finally:
        sa.delete(f"{API}/{sid}")
