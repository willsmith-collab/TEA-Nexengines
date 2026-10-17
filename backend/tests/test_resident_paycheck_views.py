# Iteration 101: resident Financial tab paychecks - view=active|archived|all filter + archive/unarchive/delete effect on balances
import os, uuid, pytest, requests

B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip("SA login failed")
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def seed(H):
    r = requests.post(f"{B}/re/residents", headers=H, json={"first_name": "TEST_PcView", "last_name": uuid.uuid4().hex[:5]}).json()
    rid = r["id"]
    def mk(start, end, amt):
        p = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": start, "pay_period_end": end,
                          "employer": "TEST", "gross_amount": amt, "split": {"checking": amt}})
        assert p.status_code in (200, 201), p.text
        return p.json()["id"]
    v = mk("2026-06-01", "2026-06-07", 100)
    assert requests.patch(f"{B}/fin/paychecks/{v}/verify", headers=H).status_code == 200
    pend = mk("2026-06-08", "2026-06-14", 20)
    yield {"rid": rid, "v": v, "pend": pend}
    requests.post(f"{B}/re/residents/{rid}/archive", headers=H, json={"reason": "lost_contact"})
    requests.post(f"{B}/archive/items/residents/delete", headers=H, json={"ids": [rid]})


def ids(H, rid, view=None):
    p = {"resident_id": rid}
    if view:
        p["view"] = view
    r = requests.get(f"{B}/fin/paychecks", headers=H, params=p)
    assert r.status_code == 200
    return {x["id"]: x for x in r.json()["paychecks"]}


def checking(H, rid):
    return requests.get(f"{B}/fin/residents/{rid}/balances", headers=H).json()["balances"].get("checking", 0)


class TestPaycheckViews:
    def test_default_active_lists_both(self, H, seed):
        a = ids(H, seed["rid"])
        assert set(a) == {seed["v"], seed["pend"]}
        assert set(ids(H, seed["rid"], "active")) == set(a)
        assert ids(H, seed["rid"], "archived") == {}
        assert checking(H, seed["rid"]) == 100

    def test_archive_filters_and_balance(self, H, seed):
        r = requests.post(f"{B}/archive/items/paychecks/archive", headers=H, json={"ids": [seed["v"]]})
        assert r.status_code == 200, r.text
        assert r.json().get("archived") == 1
        assert set(ids(H, seed["rid"], "active")) == {seed["pend"]}
        arch = ids(H, seed["rid"], "archived")
        assert set(arch) == {seed["v"]} and arch[seed["v"]]["archived"] is True
        assert set(ids(H, seed["rid"], "all")) == {seed["v"], seed["pend"]}
        assert checking(H, seed["rid"]) == 0

    def test_unarchive_restores(self, H, seed):
        r = requests.post(f"{B}/archive/items/paychecks/unarchive", headers=H, json={"ids": [seed["v"]]})
        assert r.status_code == 200 and r.json().get("unarchived") == 1
        assert seed["v"] in ids(H, seed["rid"], "active")
        assert checking(H, seed["rid"]) == 100

    def test_bad_view_treated_as_active(self, H, seed):
        assert set(ids(H, seed["rid"], "bogus")) == {seed["v"], seed["pend"]}

    def test_archive_then_delete(self, H, seed):
        requests.post(f"{B}/archive/items/paychecks/archive", headers=H, json={"ids": [seed["pend"]]})
        r = requests.post(f"{B}/archive/items/paychecks/delete", headers=H, json={"ids": [seed["pend"]]})
        assert r.status_code == 200 and r.json().get("deleted") == 1
        assert seed["pend"] not in ids(H, seed["rid"], "all")
        assert requests.get(f"{B}/fin/paychecks/{seed['pend']}", headers=H).status_code == 404
        assert checking(H, seed["rid"]) == 100
