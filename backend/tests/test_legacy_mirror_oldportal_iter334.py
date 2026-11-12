# Old-portal sync (legacy mirror): status/permissions, PDF parse, preview, apply, 409 guards, undo round-trip (Robert Smith Jr.)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "856289bf-a21d-477a-9850-b9c61459bfe6"
PDF = "/app/memory/samples/robert_old_portal.pdf"
CUT = "2026-10-31"
API = f"{BASE_URL}/api/fin/legacy-mirror/{RID}"
BUCKETS = ("checking", "savings", "loan", "escrow", "program_fee")


def _login(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        return None
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    t = _login("qa.sa@theexchangealliance.org", "246810")
    if not t:
        pytest.skip("SA login failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {t}"})
    return s


STATE = {}


def _bal(sa):
    return sa.get(f"{BASE_URL}/api/fin/residents/{RID}/balances").json()["balances"]


def _board(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues/{RID}")
    assert r.status_code == 200, r.text
    return {w["week_ending"]: w for w in r.json()["weeks_detail"]}


class TestLegacyMirror:
    # status + permissions
    def test_status_sa(self, sa):
        r = sa.get(API)
        assert r.status_code == 200
        d = r.json()
        assert d["allowed"] is True and d["mirror"] is None and isinstance(d["history"], list)

    def test_status_plain_staff_403(self):
        t = _login("test.commstaff@theexchangealliance.org", "975310")
        if not t:
            pytest.skip("plain staff not available")
        r = requests.get(API, headers={"Authorization": f"Bearer {t}"})
        assert r.status_code == 403, r.text
        r = requests.post(f"{API}/preview", json={"weeks": [], "cutover": CUT}, headers={"Authorization": f"Bearer {t}"})
        assert r.status_code == 403

    # parse
    def test_parse(self, sa):
        with open(PDF, "rb") as f:
            r = sa.post(f"{API}/parse", files={"file": ("robert_old_portal.pdf", f, "application/pdf")})
        assert r.status_code == 200, r.text
        d = r.json()
        STATE["doc"] = d
        assert d["resident_name"] == "Robert Jefferson Smith Jr."
        assert d["name_matches"] is True
        wk = [w["week"] for w in d["weeks"]]
        assert len(wk) == 18 and wk[0] == "2026-07-10" and wk[-1] == "2026-11-06"
        m = {w["week"]: w for w in d["weeks"]}
        w = m["2026-07-17"]
        assert (w["gross"], w["cm"], w["rent"]) == (188.38, 125.0, 63.38)
        assert m["2026-09-25"]["status"] == "awaiting" and m["2026-09-25"]["pending"] is True
        for k in ("2026-07-10", "2026-10-30", "2026-11-06"):
            assert m[k]["status"] == "arrears" and m[k]["gross"] == 0 and m[k]["cash"] == 0

    def test_parse_bad_file_422(self, sa):
        r = sa.post(f"{API}/parse", files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
        assert r.status_code == 422

    # preview
    def test_preview(self, sa):
        r = sa.post(f"{API}/preview", json={"weeks": STATE["doc"]["weeks"], "cutover": CUT})
        assert r.status_code == 200, r.text
        d = r.json()
        STATE["preview"] = d
        print("counts", d["counts"], "now", d["balances_now"], "after", d["balances_after"])
        assert d["counts"] == {"match": 14, "create": 1, "void": 0, "retire": 2, "leave": 1, "unfix": 19}
        assert isinstance(d["weeks"], list) and len(d["weeks"]) > 0
        assert "balances_now" in d and "balances_after" in d

    def test_preview_bad_cutover_and_non_friday(self, sa):
        r = sa.post(f"{API}/preview", json={"weeks": STATE["doc"]["weeks"], "cutover": "garbage"})
        assert r.status_code == 422
        r = sa.post(f"{API}/preview", json={"weeks": [{"week": "2026-07-16", "invoices": []}], "cutover": CUT})
        assert r.status_code == 422

    def test_apply_short_note_422(self, sa):
        r = sa.post(f"{API}/apply", json={"weeks": STATE["doc"]["weeks"], "cutover": CUT, "note": "ab 12"})
        assert r.status_code == 422

    # apply
    def test_apply(self, sa):
        STATE["bal_before"] = _bal(sa)
        STATE["board_before"] = _board(sa)
        print("before", STATE["bal_before"])
        d = STATE["doc"]
        r = sa.post(f"{API}/apply", json={"weeks": d["weeks"], "cutover": CUT, "note": "test sync robert", "filename": d["filename"],
                                         "header": {"totals": d["totals"], "resident_name": d["resident_name"]}, "match_totals": True})
        assert r.status_code == 200, r.text
        out = r.json()
        STATE["applied"] = True
        assert out["ok"] is True and out["mirror_id"]
        print("apply", out)

    def test_board_after_apply(self, sa):
        b = _board(sa)
        w = b["2026-07-24"]
        print("07-24", {k: w.get(k) for k in ("paycheck_logged", "rent_paid", "cm_paid", "savings_week", "cash_in_hand", "old_portal")})
        assert w["paycheck_logged"] == 803.75 and w["rent_paid"] == 175 and w["cm_paid"] == 125
        assert w["savings_week"] == 303.75 and w["cash_in_hand"] == 200 and w.get("old_portal") is True
        w = b["2026-10-16"]
        print("10-16", {k: w.get(k) for k in ("rent_pending", "cm_pending", "cash_in_hand", "old_portal")})
        assert w["rent_pending"] == 175 and w["cm_pending"] == 125 and w["cash_in_hand"] == 100.38 and w.get("old_portal") is True
        # every old week <= cutover is flagged + gross matches the PDF
        bad = []
        for o in STATE["doc"]["weeks"]:
            if o["week"] > CUT:
                continue
            n = b.get(o["week"]) or {}
            if not n.get("old_portal") or abs((n.get("paycheck_logged") or 0) - o["gross"]) > 0.005 or abs((n.get("cash_in_hand") or 0) - o["cash"]) > 0.005 \
                    or abs((n.get("savings_week") or 0) - o["savings"]) > 0.005:
                bad.append((o["week"], o["gross"], n.get("paycheck_logged"), o["cash"], n.get("cash_in_hand"), n.get("old_portal")))
        assert not bad, bad

    def test_balances_after_apply(self, sa):
        b = _bal(sa)
        print("after", b)
        assert b["checking"] == 2706.57 and b["savings"] == 1238.93

    def test_status_active_and_409s(self, sa):
        d = sa.get(API).json()
        assert d["mirror"] and d["mirror"]["cutover"] == CUT and "posted_txn_ids" not in d["mirror"]
        doc = STATE["doc"]
        r = sa.post(f"{API}/apply", json={"weeks": doc["weeks"], "cutover": CUT, "note": "second apply try"})
        assert r.status_code == 409
        r = sa.post(f"{API}/preview", json={"weeks": doc["weeks"], "cutover": CUT})
        assert r.status_code == 409

    # undo
    def test_undo_short_note_422(self, sa):
        r = sa.post(f"{API}/undo", json={"note": "no"})
        assert r.status_code == 422

    def test_undo_restores(self, sa):
        r = sa.post(f"{API}/undo", json={"note": "testing undo now"})
        assert r.status_code == 200, r.text
        STATE["applied"] = False
        b = _bal(sa)
        print("after undo", b)
        for k in BUCKETS:
            assert abs(b[k] - STATE["bal_before"][k]) < 0.005, (k, b[k], STATE["bal_before"][k])
        now = _board(sa)
        diffs = []
        for wk, w0 in STATE["board_before"].items():
            w1 = now.get(wk) or {}
            for k in ("paycheck_logged", "rent_paid", "cm_paid", "rent_pending", "cm_pending", "savings_week", "cash_in_hand", "loc_owed"):
                if abs((w0.get(k) or 0) - (w1.get(k) or 0)) > 0.005:
                    diffs.append((wk, k, w0.get(k), w1.get(k)))
        assert not diffs, diffs
        assert sa.get(API).json()["mirror"] is None

    def test_undo_again_404(self, sa):
        r = sa.post(f"{API}/undo", json={"note": "testing undo again"})
        assert r.status_code == 404


@pytest.fixture(scope="module", autouse=True)
def _safety_undo(sa):
    yield
    if STATE.get("applied"):
        sa.post(f"{API}/undo", json={"note": "safety undo after failed test"})
