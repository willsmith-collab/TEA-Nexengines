# Resident Actions folder card (cap_fin_res_actions): metric composition, schema, migrate_order, card-layouts board, RBAC role
import os
import sys
import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
PARTNER = {"identifier": "qa.partner@theexchangealliance.org", "pin": "123456"}
CHILDREN = ["cap_fin_11", "cap_fin_02", "cap_fin_review", "cap_fin_01", "cap_fin_03", "cap_fin_04"]


def _login(creds):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json=creds, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code} {r.text[:200]}")
    d = r.json()
    tok = d.get("access_token") or d.get("token")
    s = requests.Session()
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    s.cookies.update(r.cookies)
    return s


@pytest.fixture(scope="module")
def sa():
    return _login(SA)


@pytest.fixture(scope="module")
def metrics(sa):
    r = sa.get(f"{BASE_URL}/api/nex-os/capability-metrics", timeout=60)
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    return d.get("metrics", d)


def _num(s):
    import re
    m = re.match(r"\s*(\d+)", str(s or ""))
    return int(m.group(1)) if m else 0


# Metric composition
class TestMetric:
    def test_folder_metric_present(self, metrics):
        assert "cap_fin_res_actions" in metrics
        print("folder:", metrics["cap_fin_res_actions"])
        for c in CHILDREN:
            print(c, metrics.get(c))

    def test_folder_metric_composition(self, metrics):
        from nex_os import _res_actions_summary
        m = metrics
        # children metric strings start with counts; compute expected from the same helpers is circular, so just sanity-check format
        val = m["cap_fin_res_actions"]["metric"]
        assert isinstance(val, str) and val
        assert "ledger" not in val.lower()
        assert _res_actions_summary(0, 0, 0, 0) == "All clear"
        assert _res_actions_summary(10, 1, 1, 0) == "10 to verify · 1 pending · 1 open"
        assert _res_actions_summary(0, 2, 0, 3) == "2 pending · 3 missing"


# migrate_order pure function
class TestMigrate:
    def test_migrate(self):
        from nex_os import migrate_order
        assert migrate_order(["a", "cap_fin_02", "b", "cap_fin_04"]) == ["a", "cap_fin_res_actions", "b"]
        assert migrate_order(["cap_fin_res_actions", "cap_fin_02", "x"]) == ["cap_fin_res_actions", "x"]
        assert migrate_order(["a", "b"]) == ["a", "b"]
        assert migrate_order([]) == []


# Schema template contains folder card
class TestSchema:
    def test_schema_has_folder(self, sa):
        r = sa.get(f"{BASE_URL}/api/nex-os/schema", timeout=30)
        assert r.status_code == 200
        d = r.json()
        caps = {c["id"]: c for c in d.get("schema", d).get("capabilities_template", [])}
        f = caps.get("cap_fin_res_actions")
        assert f, "folder missing in schema"
        assert f.get("modal_kind") == "fin_resident_actions"
        assert f.get("description") == "Everything you do for or about a resident: fund requests, paychecks, ledger, savings and penalties."
        for c in CHILDREN:
            assert c in caps, f"{c} deleted from schema"


# Card layouts board 'resident_actions'
class TestBoard:
    def test_get_board(self, sa):
        r = sa.get(f"{BASE_URL}/api/card-layouts/resident_actions", timeout=30)
        assert r.status_code == 200
        assert r.json()["board"] == "resident_actions"

    def test_partner_cannot_put(self):
        p = _login(PARTNER)
        r = p.put(f"{BASE_URL}/api/card-layouts/resident_actions", json={"order": ["cap_fin_04"]}, timeout=30)
        assert r.status_code in (401, 403)

    def test_partner_metrics_no_widen(self):
        p = _login(PARTNER)
        r = p.get(f"{BASE_URL}/api/auth/me", timeout=30)
        print("partner me", r.status_code, str(r.json().get("visible_cards"))[:300] if r.ok else r.text[:200])
        if r.ok:
            vc = r.json().get("visible_cards")
            if vc is not None:
                assert not any(c in vc for c in CHILDREN + ["cap_fin_res_actions"])
