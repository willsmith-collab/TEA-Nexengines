# Iteration 260: paycheck source of truth (fin_pc_truth) — review API, run idempotency, superseded invariants, keep/reviewed/void hooks, Problems Inbox items
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


db = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


def sign_in(ident, pin):
    r = requests.post(f"{B}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        return None
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def H():
    h = sign_in("qa.sa@theexchangealliance.org", "246810")
    if not h:
        pytest.skip("SA sign-in failed")
    return h


def bal(H, rid):
    r = requests.get(f"{B}/fin/residents/{rid}/balances", headers=H)
    assert r.status_code == 200, r.text
    return r.json()["balances"]


# ---------- Read-only checks on real preview data ----------
class TestReviewApi:
    def test_list_open(self, H):
        r = requests.get(f"{B}/fin/pc-truth", headers=H)
        assert r.status_code == 200
        d = r.json()
        assert isinstance(d["rows"], list) and len(d["rows"]) > 0
        assert d["last_run"]["action"] == "paycheck_source_of_truth"
        x = d["rows"][0]
        assert x["status"] == "open" and x["resident_name"]
        assert {"id", "tier", "source", "gross_amount"} <= set(x["winner"])
        s = x["superseded"][0]
        assert {"id", "tier", "source", "gross_amount", "hidden_rows", "hidden_net"} <= set(s)
        assert s["tier"] > x["winner"]["tier"]

    def test_status_and_resident_filter(self, H):
        all_ = requests.get(f"{B}/fin/pc-truth", headers=H, params={"status": "all"}).json()["rows"]
        rid = all_[0]["resident_id"]
        one = requests.get(f"{B}/fin/pc-truth", headers=H, params={"status": "all", "resident_id": rid}).json()["rows"]
        assert one and all(x["resident_id"] == rid for x in one)
        for st in ("reviewed", "cleared"):
            rr = requests.get(f"{B}/fin/pc-truth", headers=H, params={"status": st})
            assert rr.status_code == 200 and all(x["status"] == st for x in rr.json()["rows"])

    def test_run_idempotent(self, H):
        r = requests.post(f"{B}/fin/pc-truth/run", headers=H)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["weeks_resolved"] == 0 and d["paychecks_superseded"] == 0 and d["restored"] == 0
        assert "active_residents_checked" in d and "open_review_weeks" in d

    def test_run_forbidden_for_non_super(self):
        import time

        import jwt
        u = db.users.find_one({"role": "staff"}, {"_id": 0, "id": 1, "email": 1})
        if not u or not _env("JWT_SECRET"):
            pytest.skip("no staff user / secret")
        t = jwt.encode({"sub": u["id"], "email": u["email"], "type": "access", "iat": int(time.time()), "exp": int(time.time()) + 600}, _env("JWT_SECRET"), algorithm="HS256")
        h = {"Authorization": f"Bearer {t}"}
        r = requests.post(f"{B}/fin/pc-truth/run", headers=h)
        assert r.status_code == 403

    def test_superseded_invariants(self, H):
        rows = requests.get(f"{B}/fin/pc-truth", headers=H, params={"status": "open"}).json()["rows"]
        for c in rows:
            for s in c["superseded"]:
                if s.get("kept"):
                    continue
                p = db.fin_paychecks.find_one({"id": s["id"]}, {"_id": 0})
                assert p["archived"] is True and p["superseded"]["auto"] is True and p["superseded"]["by"] == c["winner"]["id"]
                live = db.fin_transactions.count_documents({"resident_id": p["resident_id"], "$or": [{"reference_id": p["id"]}, {"paycheck_id": p["id"]}],
                                                            "excluded_from_balance": {"$ne": True}})
                assert live == 0, f"paycheck {p['id']} still has live ledger rows"

    def test_superseded_hidden_from_default_list(self, H):
        c = requests.get(f"{B}/fin/pc-truth", headers=H).json()["rows"][0]
        ids = {p["id"] for p in requests.get(f"{B}/fin/paychecks", headers=H, params={"resident_id": c["resident_id"]}).json()["paychecks"]}
        arch = {p["id"] for p in requests.get(f"{B}/fin/paychecks", headers=H, params={"resident_id": c["resident_id"], "view": "archived"}).json()["paychecks"]}
        assert c["winner"]["id"] in ids
        assert c["superseded"][0]["id"] not in ids and c["superseded"][0]["id"] in arch

    def test_problems_items(self, H):
        r = requests.get(f"{B}/problems", headers=H)
        assert r.status_code == 200
        d = r.json()
        ps = [i for i in d["problems"] if i.get("code") == "paycheck_superseded"]
        assert ps, "no paycheck_superseded items"
        assert ps[0]["title"] == "Paycheck week resolved — please review"
        cid = ps[0]["id"].split(":", 1)[1]
        it = requests.get(f"{B}/problems/item/paycheck_superseded:{cid}", headers=H)
        assert it.status_code == 200, it.text
        assert it.json()["context"]["truth"]["id"] == cid


# ---------- Mutating flow on a dedicated TEST resident ----------
@pytest.fixture(scope="module")
def res(H):
    r = requests.post(f"{B}/re/residents", headers=H, json={"first_name": "TEST_PcTruth", "last_name": uuid.uuid4().hex[:5]})
    assert r.status_code in (200, 201), r.text
    rid = r.json()["id"]
    yield rid
    requests.post(f"{B}/re/residents/{rid}/archive", headers=H, json={"reason": "lost_contact"})


def mk(H, rid, start, end, amt, legacy=False):
    p = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": start, "pay_period_end": end, "employer": "TEST",
                                                          "gross_amount": amt, "split": {"checking": amt}, "legacy_backfill": legacy,
                                                          "override_reason": "TEST pc truth"})
    assert p.status_code in (200, 201), p.text
    pid = p.json()["id"]
    v = requests.patch(f"{B}/fin/paychecks/{pid}/verify", headers=H)
    assert v.status_code == 200, v.text
    return pid


class TestTruthFlow:
    def test_supersede_keep_rerun(self, H, res):
        old = mk(H, res, "2026-06-01", "2026-06-07", 100, legacy=True)  # tier 3
        assert bal(H, res)["checking"] == 100
        new = mk(H, res, "2026-06-01", "2026-06-07", 150)  # tier 2 → old superseded
        p = requests.get(f"{B}/fin/paychecks/{old}", headers=H).json()
        assert p["archived"] is True and p["superseded"]["auto"] is True and p["superseded"]["by"] == new
        assert bal(H, res)["checking"] == 150
        tx = list(db.fin_transactions.find({"reference_id": old}, {"_id": 0}))
        assert tx and all(t["excluded_from_balance"] and t["exclusion_reason"] == "superseded_paycheck" for t in tx)
        rows = requests.get(f"{B}/fin/pc-truth", headers=H, params={"resident_id": res}).json()["rows"]
        assert len(rows) == 1 and rows[0]["winner"]["id"] == new and rows[0]["superseded"][0]["id"] == old
        assert rows[0]["superseded"][0]["hidden_net"] == 100
        cid = rows[0]["id"]
        # wrong pid → 404
        assert requests.post(f"{B}/fin/pc-truth/{cid}/keep/{new}", headers=H, json={}).status_code == 404
        k = requests.post(f"{B}/fin/pc-truth/{cid}/keep/{old}", headers=H, json={"note": "TEST real pay"})
        assert k.status_code == 200 and k.json()["restored_rows"] >= 1
        p = requests.get(f"{B}/fin/paychecks/{old}", headers=H).json()
        assert p["archived"] is False and p["supersede_override"] == "keep"
        assert bal(H, res)["checking"] == 250
        c = requests.get(f"{B}/fin/pc-truth", headers=H, params={"resident_id": res, "status": "all"}).json()["rows"][0]
        assert c["status"] == "reviewed" and c["superseded"][0]["kept"] is True
        # rerun must not re-supersede the kept paycheck
        requests.post(f"{B}/fin/pc-truth/run", headers=H)
        p = requests.get(f"{B}/fin/paychecks/{old}", headers=H).json()
        assert p["archived"] is False and bal(H, res)["checking"] == 250

    def test_void_winner_restores_loser(self, H, res):
        before = bal(H, res)["checking"]
        old = mk(H, res, "2026-06-08", "2026-06-14", 40, legacy=True)
        new = mk(H, res, "2026-06-08", "2026-06-14", 60)
        assert bal(H, res)["checking"] == round(before + 60, 2)
        c = [x for x in requests.get(f"{B}/fin/pc-truth", headers=H, params={"resident_id": res}).json()["rows"] if x["winner"]["id"] == new][0]
        v = requests.post(f"{B}/fin/paychecks/{new}/void-posted", headers=H, json={"notes": "TEST void winner"})
        assert v.status_code == 200, v.text
        p = requests.get(f"{B}/fin/paychecks/{old}", headers=H).json()
        assert p["archived"] is False and p["superseded"]["auto"] is False
        assert bal(H, res)["checking"] == round(before + 40, 2)
        c2 = [x for x in requests.get(f"{B}/fin/pc-truth", headers=H, params={"resident_id": res, "status": "all"}).json()["rows"] if x["id"] == c["id"]][0]
        assert c2["status"] == "cleared"

    def test_reviewed_twice(self, H, res):
        mk(H, res, "2026-06-15", "2026-06-21", 30, legacy=True)
        new = mk(H, res, "2026-06-15", "2026-06-21", 35)
        c = [x for x in requests.get(f"{B}/fin/pc-truth", headers=H, params={"resident_id": res}).json()["rows"] if x["winner"]["id"] == new][0]
        assert requests.post(f"{B}/fin/pc-truth/{c['id']}/reviewed", headers=H, json={"note": "TEST ok"}).status_code == 200
        assert requests.post(f"{B}/fin/pc-truth/{c['id']}/reviewed", headers=H, json={}).status_code == 404

    def test_lifepass_hides_superseded(self, H, res):
        old = mk(H, res, "2026-06-22", "2026-06-28", 20, legacy=True)
        mk(H, res, "2026-06-22", "2026-06-28", 25)
        tok = requests.post(f"{B}/re/residents/{res}/portal-token", headers=H).json()["token"]
        r = requests.get(f"{B}/lp/portal/resident/financials/paychecks", params={"token": tok})
        assert r.status_code == 200, r.text
        assert old not in {p["id"] for p in r.json()["paychecks"]}
