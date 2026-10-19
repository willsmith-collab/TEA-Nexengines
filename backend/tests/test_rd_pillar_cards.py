# Resident Dashboard pillar cards: verification only lists answered pillars; assignment = unassigned/stale; per-pillar overdue
import os, re
import pytest, requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
PER = ("case_mgmt", "life_skills", "spiritual", "checkin_pillar")


@pytest.fixture(scope="module")
def dash():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    assert r.status_code == 200, r.text
    tok = r.json().get("token") or r.json().get("access_token")
    d = requests.get(f"{BASE_URL}/api/re/resident-dashboard", headers={"Authorization": f"Bearer {tok}"})
    assert d.status_code == 200, d.text
    return d.json()


def _card(d, key):
    return next(c for c in d["cards"] if c["key"] == key)


def _texts(c, part):
    return [(p.get("text") or p.get("detail") or "") for p in c[part]]


def test_structure(dash):
    keys = [c["key"] for c in dash["cards"]]
    print(keys)
    assert "pillar_verification" in keys and "pillar_assignment" in keys


def test_verification_need_only_answered(dash):
    c = _card(dash, "pillar_verification")
    print("sample need", c["need"][:2])
    for t in _texts(c, "need"):
        assert re.fullmatch(r"\d+ pillar\(s\) answered · needs your reply", t), t


def test_verification_done_text(dash):
    for t in _texts(_card(dash, "pillar_verification"), "done"):
        assert t == "All answers verified", t


def test_verification_no_forbidden_text(dash):
    c = _card(dash, "pillar_verification")
    for t in _texts(c, "need") + _texts(c, "done"):
        assert "Unassigned" not in t and "unassigned" not in t and "Pending response" not in t and "over 14 days" not in t and "14d" not in t


def test_assignment_need_texts(dash):
    c = _card(dash, "pillar_assignment")
    pat = re.compile(r"(\d+ unassigned)?(, )?(\d+ verified over 14d ago · assign next week)?")
    for t in _texts(c, "need"):
        assert t and pat.fullmatch(t), t
    for t in _texts(c, "done"):
        assert t == "All 4 assigned", t


def test_per_pillar_no_pending(dash):
    for k in PER:
        c = next((x for x in dash["cards"] if x["key"] == k), None)
        if not c:
            continue
        for t in _texts(c, "need") + _texts(c, "done"):
            assert "Pending response" not in t, (k, t)
            if t.startswith("Overdue"):
                n = int(re.fullmatch(r"Overdue · no answer in (\d+)d", t).group(1))
                assert n > 7, (k, t)
