# iter133: live notification config (SMSGate cloud SMS + Resend email) — NO real SMS sent, email only to owner.
import os
import re
import subprocess
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
OWNER_EMAIL = "will.s@theexchangealliance.com"
AUDIT_ID = "64488ecb-8a9b-459c-aa9b-6f0e11fe45b1"


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    return {"Authorization": f"Bearer {tok}"}


# Health
def test_health_login_and_me(h):
    r = requests.get(f"{API}/auth/me", headers=h, timeout=30)
    assert r.status_code == 200


# SMS config endpoint
def test_sms_config_reports_configured(h):
    r = requests.get(f"{API}/admin/sms/config", headers=h, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["enabled"] is True
    assert d["provider"] == "smsgate_cloud"
    assert d["has_credentials"] is True
    # no secrets leaked
    assert "password" not in str(d).lower()


# SMS audit row for the E1 test send
def test_sms_audit_row_sent(h):
    r = requests.get(f"{API}/admin/sms/logs", params={"search": "+18434242655", "limit": 50}, headers=h, timeout=30)
    assert r.status_code == 200
    rows = [x for x in r.json()["items"] if x["id"] == AUDIT_ID]
    assert rows, "audit row not found"
    assert rows[0]["status"] == "sent"
    assert rows[0]["provider"] == "smsgate_cloud"


def test_sms_summary(h):
    r = requests.get(f"{API}/admin/sms/summary", params={"days": 7}, headers=h, timeout=30)
    assert r.status_code == 200
    assert r.json()["sent"] >= 1


def test_sms_logs_require_auth():
    assert requests.get(f"{API}/admin/sms/config", timeout=30).status_code in (401, 403)


# Email: route that sends email must not 500 while Resend domain is unverified
def test_sandbox_share_email_graceful(h):
    r = requests.post(f"{API}/admin/sandbox/share", headers=h, timeout=60, json={
        "channel": "email", "to": OWNER_EMAIL, "to_name": "Will (QA iter133)",
        "public_url": f"{BASE_URL}/sandbox"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["channel"] == "email"
    print("SANDBOX_SHARE_RESULT", d)
    time.sleep(2)
    log = subprocess.run("tail -n 400 /var/log/supervisor/backend.err.log /var/log/supervisor/backend.out.log",
                         shell=True, capture_output=True, text=True).stdout
    hits = [ln for ln in log.splitlines() if "Resend failed" in ln and OWNER_EMAIL in ln]
    print("EMAIL_LOG", hits[-1] if hits else "no Resend failure logged")
    if not d["success"]:
        assert hits, "email failed but nothing logged"


# Secrets not hard-coded in code
def test_no_hardcoded_secrets():
    env = dict(ln.split("=", 1) for ln in open("/app/backend/.env").read().splitlines() if "=" in ln)
    secrets = [env[k].strip().strip('"') for k in ("RESEND_API_KEY", "SMSGATE_USERNAME", "SMSGATE_PASSWORD") if env.get(k)]
    assert secrets
    out = subprocess.run(["grep", "-rlF", "--include=*.py", "--include=*.js", "--include=*.jsx", "--include=*.json", "--include=*.md",
                          "--exclude-dir=node_modules", "--exclude-dir=.git", *sum([["-e", s] for s in secrets], []), "/app"],
                         capture_output=True, text=True).stdout.strip()
    assert out == "", f"secret found in: {out}"
    assert not re.search(r"re_[A-Za-z0-9]{8,}_[A-Za-z0-9]{8,}", open("/app/backend/server.py").read())
