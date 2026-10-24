# Ally OS (SA-only assistant + shared Build List) regression tests
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SCREEN = {"kind": "finance-report", "title": "Finance Report", "path": "/admin",
          "text": "Finance Report Week view Money in $1,240 Money out $980 Contact jane@x.com 555-123-4567 SSN 123-45-6789"}


def _tok(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code} {r.text[:200]}")
    return r.json()["token"]


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.sa@theexchangealliance.org', '246810')}"
    return s


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.partner@theexchangealliance.org', '123456')}"
    return s


created = []


@pytest.fixture(scope="module", autouse=True)
def cleanup(sa):
    yield
    for i in created:
        sa.delete(f"{BASE_URL}/api/ally/build-list/{i}")


# --- RBAC
class TestRBAC:
    @pytest.mark.parametrize("method,path", [("post", "/api/ally/chat"), ("post", "/api/ally/prompt"), ("get", "/api/ally/build-list"),
                                             ("post", "/api/ally/build-list"), ("post", "/api/ally/build-list/combine"),
                                             ("put", "/api/ally/build-list/order"), ("delete", "/api/ally/build-list/x")])
    def test_partner_forbidden(self, partner, method, path):
        body = {"mode": "ask", "screen": SCREEN, "messages": [{"role": "user", "content": "hi"}]} if path.endswith("chat") else \
            {"ids": []} if path.endswith("order") else \
            {"screen": SCREEN, "problem": "p", "option": {}, "prompt": "x"}
        r = getattr(partner, method)(f"{BASE_URL}{path}", json=body)
        assert r.status_code == 403, r.text

    def test_unauth(self):
        r = requests.get(f"{BASE_URL}/api/ally/build-list")
        assert r.status_code in (401, 403)


# --- AI chat + prompt
class TestAI:
    def test_fix(self, sa):
        r = sa.post(f"{BASE_URL}/api/ally/chat", timeout=90, json={"mode": "fix", "screen": SCREEN,
                    "messages": [{"role": "user", "content": "The Money in / Money out numbers are hard to compare week to week. Add a comparison."}]})
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("reply", "question", "options", "recommended", "why", "engine"):
            assert k in d
        assert len(d["options"]) <= 3
        if d["options"]:
            assert all({"id", "title", "how", "tradeoff"} <= set(o) for o in d["options"])
            assert d["recommended"] in [o["id"] for o in d["options"]]
        pytest.fix = d

    def test_ask(self, sa):
        r = sa.post(f"{BASE_URL}/api/ally/chat", timeout=90, json={"mode": "ask", "screen": SCREEN,
                    "messages": [{"role": "user", "content": "How much money came in this week according to the screen?"}]})
        assert r.status_code == 200, r.text
        a = r.json()["answer"]
        assert isinstance(a, str) and len(a) > 10
        assert "1,240" in a or "1240" in a, a

    def test_bad_mode(self, sa):
        r = sa.post(f"{BASE_URL}/api/ally/chat", json={"mode": "zzz", "screen": SCREEN, "messages": []})
        assert r.status_code == 422

    def test_prompt(self, sa):
        r = sa.post(f"{BASE_URL}/api/ally/prompt", timeout=90, json={"screen": SCREEN, "problem": "Hard to compare weeks",
                    "option": {"id": "a", "title": "Add week-over-week delta", "how": "Show +/- vs last week", "tradeoff": "More clutter"}})
        assert r.status_code == 200, r.text
        assert len(r.json()["prompt"]) > 50


# --- Build list CRUD/order/combine
class TestBuildList:
    def _save(self, sa, n, engine="Finance Engine"):
        r = sa.post(f"{BASE_URL}/api/ally/build-list", json={"screen": SCREEN, "engine": engine, "problem": f"TEST_problem {n}",
                    "option": {"id": "a", "title": f"TEST opt {n}"}, "prompt": f"TEST prompt {n}"})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["done"] is False and d["problem"] == f"TEST_problem {n}" and "_id" not in d
        assert "text" not in d["screen"]
        created.append(d["id"])
        return d

    # Validation: problem min 3, prompt min 10 (iteration_208)
    @pytest.mark.parametrize("problem,prompt", [("", "TEST prompt long enough"), ("ab", "TEST prompt long enough"), ("TEST_ok", "short"), ("TEST_ok", "")])
    def test_save_validation_422(self, sa, problem, prompt):
        r = sa.post(f"{BASE_URL}/api/ally/build-list", json={"screen": SCREEN, "engine": "Platform", "problem": problem,
                    "option": {"id": "a", "title": "TEST"}, "prompt": prompt})
        assert r.status_code == 422, r.text
        if r.status_code == 201:
            created.append(r.json()["id"])


    def test_crud_order(self, sa):
        a = self._save(sa, 1)
        b = self._save(sa, 2, "Resident Engine")
        items = sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"]
        ids = [x["id"] for x in items]
        assert a["id"] in ids and b["id"] in ids
        assert ids.index(b["id"]) < ids.index(a["id"])  # newest first
        openids = [x["id"] for x in items if not x["done"]]
        i, j = openids.index(a["id"]), openids.index(b["id"])
        openids[i], openids[j] = openids[j], openids[i]
        assert sa.put(f"{BASE_URL}/api/ally/build-list/order", json={"ids": openids}).status_code == 200
        ids2 = [x["id"] for x in sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"]]
        assert ids2.index(a["id"]) < ids2.index(b["id"])
        # done
        assert sa.patch(f"{BASE_URL}/api/ally/build-list/{a['id']}", json={"done": True}).status_code == 200
        it = next(x for x in sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"] if x["id"] == a["id"])
        assert it["done"] is True and it["done_at"]
        assert sa.patch(f"{BASE_URL}/api/ally/build-list/{a['id']}", json={"done": False}).status_code == 200
        assert sa.patch(f"{BASE_URL}/api/ally/build-list/{a['id']}", json={}).status_code == 422
        assert sa.patch(f"{BASE_URL}/api/ally/build-list/nope", json={"done": True}).status_code == 404
        # combine
        r = sa.post(f"{BASE_URL}/api/ally/build-list/combine", timeout=120)
        assert r.status_code == 200, r.text
        assert r.json()["count"] >= 2 and len(r.json()["prompt"]) > 50
        # delete
        assert sa.delete(f"{BASE_URL}/api/ally/build-list/{b['id']}").status_code == 200
        assert sa.delete(f"{BASE_URL}/api/ally/build-list/{b['id']}").status_code == 404
        assert b["id"] not in [x["id"] for x in sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"]]

    def test_combine_409_when_none_open(self, sa):
        items = sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"]
        open_ = [x["id"] for x in items if not x["done"] and x["id"] not in created]
        if open_:
            pytest.skip("Non-test open items exist; not toggling shared data")
        for i in created:
            sa.patch(f"{BASE_URL}/api/ally/build-list/{i}", json={"done": True})
        r = sa.post(f"{BASE_URL}/api/ally/build-list/combine")
        assert r.status_code == 409
