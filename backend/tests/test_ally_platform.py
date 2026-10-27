# Ally OS · Platform mode (scope toggle, trace, platform prompt, build-list trace persistence) regression tests
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "test-video-qa-0001"
SCREEN = {"kind": "resident-file", "title": "Resident file · Financial", "path": "/admin",
          "text": "Financial card. Line of Credit $210. Weekly rent charged even though resident is on leave.",
          "context": {"resident_id": RID, "kind": "resident-file", "title": "Resident file"}}
MSGS = [{"role": "user", "content": "This resident is still getting weekly rent charges even though they are on leave. Fix it."}]
TRACE = {"appears_on": "Resident file · Financial card", "root_cause": {"engine": "Resident Engine", "where": "re_residents.status", "why": "status gate"},
         "connected": [{"engine": "Finance Engine", "how": "weekly charges"}, {"engine": "Partner Engine", "how": "visibility"}], "junk": "x"}
created = []
state = {}


def _tok(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code}")
    return r.json()["token"]


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.sa@theexchangealliance.org', '246810')}"
    yield s
    for i in created:
        s.delete(f"{BASE_URL}/api/ally/build-list/{i}")


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.partner@theexchangealliance.org', '123456')}"
    return s


# --- RBAC
@pytest.mark.parametrize("path", ["/api/ally/chat", "/api/ally/prompt", "/api/ally/build-list"])
def test_partner_forbidden_platform(partner, path):
    body = {"mode": "fix", "scope": "platform", "screen": SCREEN, "messages": MSGS} if path.endswith("chat") else \
        {"screen": SCREEN, "problem": "ppp", "option": {}, "prompt": "xxxxxxxxxxxx", "scope": "platform", "trace": TRACE}
    r = partner.post(f"{BASE_URL}{path}", json=body)
    assert r.status_code == 403, r.text


# --- Chat
def test_chat_fix_platform(sa):
    r = sa.post(f"{BASE_URL}/api/ally/chat", json={"mode": "fix", "scope": "platform", "screen": SCREEN, "messages": MSGS}, timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    print(d)
    assert d["scope"] == "platform"
    t = d["trace"]
    assert set(t) == {"appears_on", "root_cause", "connected"}
    assert set(t["root_cause"]) == {"engine", "where", "why"}
    assert t["root_cause"]["engine"], "root cause engine empty"
    assert isinstance(t["connected"], list)
    if d["options"]:
        for o in d["options"]:
            assert "where" in o
        assert any(o["where"] for o in d["options"])
        state["opt"] = d["options"][0]
    state["trace"] = t
    state["engine"] = d["engine"]


def test_chat_fix_screen_no_trace(sa):
    r = sa.post(f"{BASE_URL}/api/ally/chat", json={"mode": "fix", "scope": "screen", "screen": SCREEN, "messages": MSGS}, timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["scope"] == "screen" and "trace" not in d
    assert all("where" not in o for o in d["options"])


def test_chat_default_scope_is_screen(sa):
    r = sa.post(f"{BASE_URL}/api/ally/chat", json={"mode": "ask", "screen": SCREEN, "messages": [{"role": "user", "content": "What is Line of Credit?"}]}, timeout=120)
    assert r.status_code == 200 and r.json()["scope"] == "screen" and "trace" not in r.json()


def test_chat_ask_platform(sa):
    r = sa.post(f"{BASE_URL}/api/ally/chat", json={"mode": "ask", "scope": "platform", "screen": SCREEN,
                                                    "messages": [{"role": "user", "content": "Why would this resident get rent charges while on leave?"}]}, timeout=120)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["answer"] and d["scope"] == "platform" and "trace" in d
    assert set(d["trace"]) == {"appears_on", "root_cause", "connected"}


def test_chat_bad_scope(sa):
    r = sa.post(f"{BASE_URL}/api/ally/chat", json={"mode": "fix", "scope": "galaxy", "screen": SCREEN, "messages": MSGS})
    assert r.status_code == 422


# --- Prompt
def test_prompt_platform_sections(sa):
    opt = state.get("opt") or {"id": "a", "title": "Gate charges on status", "how": "skip non-active", "tradeoff": "none", "where": "Finance Engine · weekly charge job"}
    r = sa.post(f"{BASE_URL}/api/ally/prompt", json={"screen": SCREEN, "problem": MSGS[0]["content"], "option": opt, "scope": "platform",
                                                      "trace": state.get("trace") or TRACE}, timeout=120)
    assert r.status_code == 200, r.text
    p = r.json()["prompt"]
    print(p[:1500])
    low = p.lower()
    assert "appears on" in low and "root cause" in low and "connected engines" in low
    state["prompt"] = p


def test_prompt_screen_scope(sa):
    r = sa.post(f"{BASE_URL}/api/ally/prompt", json={"screen": SCREEN, "problem": "List hard to scan", "option": {"id": "a", "title": "Add zebra rows"}}, timeout=120)
    assert r.status_code == 200 and len(r.json()["prompt"]) > 20


# --- Build list
def test_save_platform_trace_sanitized(sa):
    body = {"screen": SCREEN, "engine": "Resident Engine", "problem": "TEST_platform rent on leave", "option": {"id": "a", "title": "TEST_opt"},
            "prompt": state.get("prompt") or "TEST_ prompt long enough", "scope": "platform", "trace": TRACE}
    r = sa.post(f"{BASE_URL}/api/ally/build-list", json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    created.append(d["id"])
    assert d["scope"] == "platform" and "junk" not in d["trace"]
    assert d["trace"]["root_cause"]["where"] == "re_residents.status" and len(d["trace"]["connected"]) == 2
    items = sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"]
    got = next(x for x in items if x["id"] == d["id"])
    assert got["scope"] == "platform" and got["trace"]["appears_on"] == TRACE["appears_on"]
    assert "_id" not in got


def test_save_screen_trace_null(sa):
    body = {"screen": SCREEN, "problem": "TEST_screen item", "option": {"id": "a", "title": "x"}, "prompt": "TEST_ prompt long enough", "trace": TRACE}
    r = sa.post(f"{BASE_URL}/api/ally/build-list", json=body)
    assert r.status_code == 201
    d = r.json()
    created.append(d["id"])
    assert d["scope"] == "screen" and d["trace"] is None
    got = next(x for x in sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"] if x["id"] == d["id"])
    assert got["trace"] is None


def test_save_platform_garbage_trace(sa):
    body = {"screen": SCREEN, "problem": "TEST_garbage", "option": {}, "prompt": "TEST_ prompt long enough", "scope": "platform",
            "trace": {"root_cause": "string not dict", "connected": ["a", 1, {"engine": "X" * 200}]}}
    r = sa.post(f"{BASE_URL}/api/ally/build-list", json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    created.append(d["id"])
    assert d["trace"]["root_cause"] == {"engine": "", "where": "", "why": ""}
    assert len(d["trace"]["connected"]) == 1 and len(d["trace"]["connected"][0]["engine"]) == 60


def test_patch_done_and_order(sa):
    iid = created[0]
    assert sa.patch(f"{BASE_URL}/api/ally/build-list/{iid}", json={"done": True}).status_code == 200
    got = next(x for x in sa.get(f"{BASE_URL}/api/ally/build-list").json()["items"] if x["id"] == iid)
    assert got["done"] is True
    assert sa.patch(f"{BASE_URL}/api/ally/build-list/{iid}", json={"done": False}).status_code == 200


def test_combine_with_trace(sa):
    r = sa.post(f"{BASE_URL}/api/ally/build-list/combine", timeout=180)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["count"] >= 2 and len(d["prompt"]) > 50


def test_delete_and_404(sa):
    iid = created.pop()
    assert sa.delete(f"{BASE_URL}/api/ally/build-list/{iid}").status_code == 200
    assert sa.delete(f"{BASE_URL}/api/ally/build-list/{iid}").status_code == 404
