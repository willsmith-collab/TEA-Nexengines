# Smart Dispatch (cap_sch_07) regression tests: input (PDF/voice), AI classify/confirm, approve -> events + comm cards + audit PDF, security
import io
import json
import os
import struct
import subprocess

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
TEST_RES = "1f499734-4569-4eea-8a11-2887209172be"  # TEST_Actuals R_0a51a5 (archived test resident, no phone)
PORTAL_RES = "test-dispatch-res-0001"  # temp test resident created by /tmp/dsetup.py
TEST_STAFF = "test-dispatch-staff-0001"  # created by /tmp/dsetup.py (no phone, no cap_sch_07)
LEADER = "rl-ed468d2a-c58d-426b-aadd-e664f4157ccc"  # Resident Leader desk user (read-only checks)
OLD_SESSION = "b5d38689-f348-4cb5-ab93-aac7a5589e1b"
OLD_CARD = "6035df99-4a48-4933-98b0-ac5ca962e06f"
OLD_EVENT = "cbb9518f-6faa-4d65-81ee-7bb9b5ad018d"
STATE = {}
CREATED = {"events": [], "cards": [], "sessions": []}

TRANSCRIPT = (
    "TEST_ Staff meeting minutes, uh, so today we met, me and the team, about house operations. "
    "We decided that we will hold the TEST_Dispatch Quarterly Review next Thursday at 2pm for one hour. "
    "Um also we discussed the kitchen schedule and decided to buy a new fridge, budget five hundred dollars. "
    "Action item: follow up with the vendor about the fridge delivery by Friday. Concern: the back door lock is broken and needs repair."
)


def _pdf_bytes(text):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 750
    for line in [text[i:i + 90] for i in range(0, len(text), 90)]:
        c.drawString(40, y, line)
        y -= 16
    c.save()
    return buf.getvalue()


def _silent_wav(sec=1):
    rate = 16000
    data = b"\x00\x00" * rate * sec
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(data))
    return hdr + data


@pytest.fixture(scope="session")
def tokens():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json=SA)
    assert r.status_code == 200
    out = json.loads(subprocess.check_output(["python3", "/tmp/dsetup.py", "make"]).decode().strip().splitlines()[-1])
    out["sa"] = r.json()["token"]
    out["sa_id"] = r.json()["user"]["id"]
    return out


def H(t):
    return {"Authorization": f"Bearer {t}"}


# --- people / directories
class TestPeople:
    def test_dispatch_people(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/dispatch/people", headers=H(tokens["sa"]))
        assert r.status_code == 200
        d = r.json()
        kinds = {p["kind"] for p in d["people"]}
        assert "staff" in kinds and "resident_leader" in kinds
        assert isinstance(d["residents"], list) and len(d["residents"]) > 0
        assert all(p["id"] != TEST_RES for p in d["residents"])  # test residents hidden

    def test_comm_people_includes_leaders(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/comm/people", headers=H(tokens["sa"]))
        assert r.status_code == 200
        leaders = [p for p in r.json()["people"] if p["kind"] == "resident_leader"]
        assert len(leaders) >= 3, leaders


# --- input: pdf + voice
class TestInput:
    def test_pdf_extract(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/pdf", headers=H(tokens["sa"]), files={"file": ("t.pdf", _pdf_bytes(TRANSCRIPT), "application/pdf")})
        assert r.status_code == 200, r.text
        assert "Quarterly Review" in r.json()["text"] and r.json()["pages"] == 1

    def test_non_pdf_rejected(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/pdf", headers=H(tokens["sa"]), files={"file": ("t.txt", b"hello world this is not a pdf", "text/plain")})
        assert r.status_code == 400

    def test_empty_pdf_text(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/pdf", headers=H(tokens["sa"]), files={"file": ("t.pdf", _pdf_bytes("hi"), "application/pdf")})
        assert r.status_code == 422

    def test_transcribe_silence(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/transcribe", headers=H(tokens["sa"]), files={"file": ("d.wav", _silent_wav(), "audio/wav")}, timeout=90)
        assert r.status_code == 200, r.text
        assert isinstance(r.json()["text"], str)

    def test_short_text_rejected(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/sessions", headers=H(tokens["sa"]), json={"text": "too short", "source": "typed"})
        assert r.status_code == 422


# --- full AI flow
class TestFlow:
    def test_classify(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/sessions", headers=H(tokens["sa"]), json={"text": TRANSCRIPT, "source": "pdf", "file_name": "TEST_t.pdf"}, timeout=150)
        assert r.status_code == 200, r.text
        d = r.json()
        CREATED["sessions"].append(d["id"])
        STATE["sid"] = d["id"]
        assert d["guess"]["doc_type"] in ("business_meeting", "basic_notes", "agenda", "case_note")
        assert 0 <= d["guess"]["confidence"] <= 100 and d["guess"]["reason"]
        assert "text" not in d
        print("guess", d["guess"])

    def test_approve_before_confirm_409(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/sessions/{STATE['sid']}/approve", headers=H(tokens["sa"]), json={"events": [], "notes": []})
        assert r.status_code == 409 and "Confirm" in r.json()["detail"]

    def test_confirm(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/sessions/{STATE['sid']}/confirm", headers=H(tokens["sa"]), json={"doc_type": "business_meeting"}, timeout=200)
        assert r.status_code == 200, r.text
        d = r.json()
        STATE["confirm"] = d
        assert d["document"]["sections"], d
        assert isinstance(d["events"], list) and isinstance(d["notes"], list)
        print("confirm", json.dumps({"events": d["events"], "notes": d["notes"]})[:1500])

    def test_bad_member_400(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/sessions/{STATE['sid']}/approve", headers=H(tokens["sa"]),
                          json={"events": [], "notes": [{"title": "TEST_x", "content": "y", "member_ids": ["nope-id"]}]})
        assert r.status_code == 400

    def test_other_staff_cannot_see_session(self, tokens):
        # TEST staff lacks cap_sch_07 -> 403 at card gate
        r = requests.get(f"{BASE_URL}/api/sch/dispatch/sessions/{STATE['sid']}/pdf", headers=H(tokens["staff"]))
        assert r.status_code == 403

    def test_approve(self, tokens):
        body = {"events": [{"title": "TEST_Dispatch Quarterly Review", "date": "2026-12-10", "start_time": "14:00", "duration_minutes": 60,
                            "staff_ids": [tokens["sa_id"], TEST_STAFF], "resident_ids": [TEST_RES], "notes": "TEST_ from pytest"}],
                "notes": [{"title": "TEST_Dispatch fridge follow-up", "content": "Follow up with vendor about fridge delivery.", "resident_id": None, "member_ids": [TEST_STAFF, LEADER]}]}
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/sessions/{STATE['sid']}/approve", headers=H(tokens["sa"]), json=body, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert not d["failed_events"], d
        assert len(d["events"]) == 1 and d["events"][0]["id"]
        assert len(d["cards"]) == 1
        CREATED["events"] += [e["id"] for e in d["events"]]
        CREATED["cards"] += [c["id"] for c in d["cards"]]
        STATE["ev"], STATE["card"] = d["events"][0]["id"], d["cards"][0]["id"]

    def test_event_persisted(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/events/{STATE['ev']}", headers=H(tokens["sa"]))
        assert r.status_code == 200
        e = r.json()
        assert e["event_type"] == "meeting" and e["title"] == "TEST_Dispatch Quarterly Review"
        assert set(e["assigned_staff_ids"]) == {tokens["sa_id"], TEST_STAFF} and e["assigned_resident_ids"] == [TEST_RES]
        assert e["start_time"].startswith("2026-12-10T19:00")  # 14:00 ET

    def test_card_persisted(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/comm/cards", headers=H(tokens["sa"]))
        c = next(x for x in r.json()["cards"] if x["id"] == STATE["card"])
        assert c["member_ids"] == [tokens["sa_id"], TEST_STAFF, LEADER]
        assert c["dispatch_id"] == STATE["sid"] and c["staff_only"] is True and c["source"] == "smart_dispatch"

    def test_leader_sees_card(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/comm/cards", headers=H(tokens["leader"]))
        assert r.status_code == 200
        assert STATE["card"] in [c["id"] for c in r.json()["cards"]]

    def test_pdf(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/dispatch/sessions/{STATE['sid']}/pdf", headers=H(tokens["sa"]))
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        from pypdf import PdfReader
        t = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
        assert "dispatched" in t and " ET" in t and STATE["sid"] in t

    def test_approve_twice_409(self, tokens):
        r = requests.post(f"{BASE_URL}/api/sch/dispatch/sessions/{STATE['sid']}/approve", headers=H(tokens["sa"]), json={"events": [], "notes": []})
        assert r.status_code == 409 and r.json()["detail"] == "Already dispatched"

    def test_history(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/dispatch/sessions", headers=H(tokens["sa"]))
        assert STATE["sid"] in [s["id"] for s in r.json()["sessions"]]


# --- security
class TestSecurity:
    def test_staff_without_cap_403(self, tokens):
        for m, p in [("get", "/people"), ("get", "/sessions"), ("post", "/sessions")]:
            r = getattr(requests, m)(f"{BASE_URL}/api/sch/dispatch{p}", headers=H(tokens["staff"]), json={"text": "x" * 30})
            assert r.status_code == 403, (p, r.status_code)

    def test_resident_token_blocked(self, tokens):
        r = requests.post(f"{BASE_URL}/api/re/residents/{PORTAL_RES}/portal-token", headers=H(tokens["sa"]))
        assert r.status_code in (200, 201), r.text
        rt = r.json()["token"]
        for p in ["/api/sch/dispatch/people", "/api/sch/dispatch/sessions", f"/api/sch/dispatch/sessions/{OLD_SESSION}/pdf", "/api/sch/comm/cards"]:
            x = requests.get(f"{BASE_URL}{p}", headers=H(rt))
            assert x.status_code in (401, 403), (p, x.status_code, x.text[:200])

    def test_no_auth(self):
        assert requests.get(f"{BASE_URL}/api/sch/dispatch/people").status_code in (401, 403)

    def test_old_session_pdf(self, tokens):
        r = requests.get(f"{BASE_URL}/api/sch/dispatch/sessions/{OLD_SESSION}/pdf", headers=H(tokens["sa"]))
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
