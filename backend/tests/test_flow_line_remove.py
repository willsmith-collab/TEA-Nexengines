# Finance Report: rent/CM duplicate flags, origin/pay period, statement line detail/remove/restore (iteration 222)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/fin"
DUP_ID = "stmt:965ea2d1-8ac7-4096-8bcb-fffde753222f:728"


def _token(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_token('qa.sa@theexchangealliance.org', '246810')}"
    return s


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_token('qa.partner@theexchangealliance.org', '123456')}"
    return s


def _rows(sa, cat, part):
    r = sa.get(f"{API}/flow/category/{cat}", params={"month": "2026-10"}, timeout=60)
    assert r.status_code == 200, r.text
    return [x for x in r.json()["transactions"] if x.get("part") == part]


def _live(rows):
    return [x for x in rows if not x.get("voided") and not x.get("void_of")]


class TestCategory:
    def test_accounts_rent_rows(self, sa):
        rows = _rows(sa, "accounts", "rent")
        live = _live(rows)
        print("rent rows", len(rows), "live", len(live))
        stm = [x for x in rows if x.get("from_statement")]
        assert stm, "no statement rows"
        assert all(x.get("origin") for x in stm)
        assert all(x.get("pay_period_end") for x in stm)
        dups = [x for x in rows if x.get("dup")]
        print("dup rows", len(dups))
        assert len(dups) == 20
        for x in dups:
            assert x["dup"]["week"] and isinstance(x["dup"]["ids"], list) and x["dup"]["ids"]
            assert x["id"] not in x["dup"]["ids"]
        origins = sorted({x.get("origin") for x in rows if x.get("origin")})
        print("origins", origins[:10])
        assert any(x["id"] == DUP_ID and x.get("dup") for x in rows)

    def test_fees_cm_rows(self, sa):
        rows = _rows(sa, "fees", "cm")
        stm = [x for x in rows if x.get("from_statement")]
        print("cm rows", len(rows), "stmt", len(stm), "dups", len([x for x in rows if x.get("dup")]))
        assert stm and all(x.get("origin") for x in stm)


class TestLineDetail:
    def test_detail(self, sa):
        r = sa.get(f"{API}/flow/line", params={"id": DUP_ID}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        print({k: d[k] for k in ("statement", "group", "paycheck")})
        assert d["statement"]["id"] == "965ea2d1-8ac7-4096-8bcb-fffde753222f"
        assert d["line"]["n"] == 728
        assert any(g["n"] == 728 for g in d["group"])
        assert "paycheck" in d

    def test_detail_bad_id(self, sa):
        assert sa.get(f"{API}/flow/line", params={"id": "abc"}, timeout=30).status_code == 422
        assert sa.get(f"{API}/flow/line", params={"id": "stmt:965ea2d1-8ac7-4096-8bcb-fffde753222f:999999"}, timeout=30).status_code == 404

    def test_partner_forbidden(self, partner):
        assert partner.get(f"{API}/flow/line", params={"id": DUP_ID}, timeout=30).status_code == 403
        assert partner.post(f"{API}/flow/line/remove", json={"id": DUP_ID, "reason": "test dup", "paycheck": "keep"}, timeout=30).status_code == 403
        assert partner.post(f"{API}/flow/line/restore", json={"id": DUP_ID}, timeout=30).status_code == 403


class TestRemoveRestore:
    def test_validation(self, sa):
        assert sa.post(f"{API}/flow/line/remove", json={"id": DUP_ID, "reason": "ab", "paycheck": "keep"}, timeout=30).status_code == 422
        assert sa.post(f"{API}/flow/line/remove", json={"id": "led-123", "reason": "abc test", "paycheck": "keep"}, timeout=30).status_code == 422
        assert sa.post(f"{API}/flow/line/remove", json={"id": DUP_ID, "reason": "abc test", "paycheck": "zzz"}, timeout=30).status_code == 422

    def test_remove_restore_cycle(self, sa):
        before = _rows(sa, "accounts", "rent")
        n0 = len(before)
        twin_ids = next(x for x in before if x["id"] == DUP_ID)["dup"]["ids"]
        r = sa.post(f"{API}/flow/line/remove", json={"id": DUP_ID, "reason": "TEST_ duplicate check", "paycheck": "keep"}, timeout=30)
        try:
            assert r.status_code == 200, r.text
            d = r.json()
            print("remove", d)
            assert d["ok"] and 728 in d["removed_lines"] and d["paycheck"] is None and d["can_restore"]
            # second remove -> 409
            assert sa.post(f"{API}/flow/line/remove", json={"id": DUP_ID, "reason": "TEST_ again", "paycheck": "keep"}, timeout=30).status_code == 409
            after = _rows(sa, "accounts", "rent")
            print("rows before", n0, "after", len(after))
            assert not any(x["id"] == DUP_ID for x in after)
            assert len(after) == n0 - 1
            # twin no longer flagged dup (if it was only one twin)
            if len(twin_ids) == 1:
                tw = next((x for x in after if x["id"] == twin_ids[0]), None)
                assert tw is not None and not tw.get("dup"), tw
            det = sa.get(f"{API}/flow/line", params={"id": DUP_ID}, timeout=30).json()
            assert det["line"].get("removed", {}).get("reason") == "TEST_ duplicate check"
        finally:
            rr = sa.post(f"{API}/flow/line/restore", json={"id": DUP_ID}, timeout=30)
            assert rr.status_code == 200, rr.text
            assert 728 in rr.json()["restored_lines"]
        restored = _rows(sa, "accounts", "rent")
        assert len(restored) == n0
        assert any(x["id"] == DUP_ID and x.get("dup") for x in restored)
