# Forecast Report (Program Stats) regression tests: /api/forecast + /api/forecast/pdf, access control, partner cap_par_05
import calendar
import io
from datetime import date, datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values

FE = dotenv_values("/app/frontend/.env")
BE = dotenv_values("/app/backend/.env")
API = FE["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
STAFF_ID = "27026dd8-6d66-47c8-8fd3-f956b62dfee6"
STAFF_EMAIL = "heather.a@theexchangealliance.com"
PARTNERS = {"agency_caseworker": "aab5f6e1-24e0-4625-b83d-e14764439039", "volunteer_mentor": "ea2150cd-fd3d-4744-a679-d752d55b291d",
            "org_ambassador": "355712ac-7a92-4444-89e8-312d0ebeae1d", "pmc_lead": "3459aae1-21a2-4f12-84ef-132ab605b5b1"}
TITLES = ["Residents", "Homework", "Phase Progression", "Portal Logins", "Milestones", "Case Sessions & Touchpoints", "Case Notes", "Room Checks & Schedule Confirmations", "Incidents & Conduct", "Rent & PACT Fee", "Line of Credit", "Paychecks", "Employer Invoices", "Landlord Rent",
          "Operating Expenses & Distributions", "Bills Due", "Cash Position"]
HZ = ["eom", "eonm", "eoy", "3y", "5y"]


def h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def all_h(sa):
    out = {}
    for k in HZ:
        r = requests.get(f"{API}/forecast", params={"horizon": k}, headers=h(sa), timeout=60)
        assert r.status_code == 200, r.text
        out[k] = r.json()
    return out


def expected_end(k, t):
    if k == "eom":
        return t.replace(day=calendar.monthrange(t.year, t.month)[1])
    if k == "eonm":
        y, m = (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)
        return date(y, m, calendar.monthrange(y, m)[1])
    if k == "eoy":
        return date(t.year, 12, 31)
    return t.replace(year=t.year + (3 if k == "3y" else 5))


# --- Forecast JSON ---
class TestForecastJSON:
    def test_sections_and_gaps(self, all_h):
        for k, d in all_h.items():
            assert [s["title"] for s in d["sections"]] == TITLES, k
            assert isinstance(d["gaps"], list) and len(d["gaps"]) > 0
            assert d["horizon"] == k and d["horizon_label"]

    def test_end_dates(self, all_h):
        for k, d in all_h.items():
            t = date.fromisoformat(d["as_of"])
            assert d["end"] == expected_end(k, t).isoformat(), (k, d["end"])
            assert abs(d["weeks_ahead"] - (expected_end(k, t) - t).days / 7) < 0.11

    def test_projections_monotonic_nonnegative(self, all_h):
        prev = None
        for k in HZ:
            proj = {}
            for si, s in enumerate(all_h[k]["sections"]):
                for r in s["rows"]:
                    if r.get("kind") == "money" and r.get("projected") is not None:
                        assert r["projected"] >= 0, (k, r["label"], r["projected"])
                        proj[(si, r["label"])] = r["projected"]
                    if s["title"] != "Cash Position" and r.get("projected_value") is not None:
                        assert r["projected_value"] >= 0, (k, r["label"])
            if prev:
                for key, v in proj.items():
                    assert v >= prev.get(key, 0) - 0.01, (k, key, v, prev.get(key))
            prev = proj

    def test_invalid_horizon(self, sa):
        r = requests.get(f"{API}/forecast", params={"horizon": "10y"}, headers=h(sa), timeout=30)
        assert r.status_code == 422
        r = requests.get(f"{API}/forecast/pdf", params={"horizon": "bad"}, headers=h(sa), timeout=30)
        assert r.status_code == 422

    def test_default_horizon(self, sa):
        r = requests.get(f"{API}/forecast", headers=h(sa), timeout=30)
        assert r.status_code == 200 and r.json()["horizon"] == "eom"


# --- PDF ---
class TestForecastPDF:
    @pytest.mark.parametrize("k", ["eom", "5y"])
    def test_pdf(self, sa, k):
        r = requests.get(f"{API}/forecast/pdf", params={"horizon": k}, headers=h(sa), timeout=90)
        assert r.status_code == 200, r.text[:300]
        assert r.headers["content-type"].startswith("application/pdf")
        assert "attachment" in r.headers.get("content-disposition", "") and f"TEA-Forecast-{k}.pdf" in r.headers["content-disposition"]
        assert r.content[:4] == b"%PDF"
        from pypdf import PdfReader
        txt = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
        for t in TITLES + ["Gaps to fix"]:
            assert t in txt, t


# --- Access control ---
class TestAccess:
    @pytest.mark.parametrize("ptype", list(PARTNERS))
    def test_partner_preview_allowed(self, sa, ptype):
        r = requests.post(f"{API}/access/preview/partner/{PARTNERS[ptype]}", headers=h(sa), timeout=30)
        assert r.status_code == 200, r.text
        tok = r.json()["token"]
        me = requests.get(f"{API}/auth/me", headers=h(tok), timeout=30).json()
        assert me.get("role") == "partner_user" and me.get("partner_id")
        vc = me.get("visible_cards")
        assert vc is None or "cap_par_05" in vc, vc
        f = requests.get(f"{API}/forecast", params={"horizon": "eoy"}, headers=h(tok), timeout=60)
        assert f.status_code == 200, f.text
        assert len(f.json()["sections"]) == len(TITLES)
        p = requests.get(f"{API}/forecast/pdf", params={"horizon": "eom"}, headers=h(tok), timeout=90)
        assert p.status_code == 200 and p.content[:4] == b"%PDF"

    def test_staff_non_sa_forbidden(self):
        now = datetime.now(timezone.utc)
        tok = jwt.encode({"sub": STAFF_ID, "email": STAFF_EMAIL, "type": "access", "iat": int(now.timestamp()) - 5,
                          "exp": now + timedelta(minutes=30)}, BE["JWT_SECRET"], algorithm="HS256")
        r = requests.get(f"{API}/forecast", headers=h(tok), timeout=30)
        assert r.status_code == 403, r.text
        assert requests.get(f"{API}/forecast/pdf", headers=h(tok), timeout=30).status_code == 403

    def test_vendor_forbidden(self):
        r = requests.post(f"{API}/auth/sign-in", json={"identifier": "(843) 555-0177", "pin": "445566", "group": "contract_vendor"}, timeout=30)
        assert r.status_code == 200, r.text
        tok = r.json()["token"]
        assert requests.get(f"{API}/forecast", headers=h(tok), timeout=30).status_code in (401, 403)

    def test_resident_forbidden(self):
        r = requests.post(f"{API}/auth/sign-in", json={"identifier": "(843) 555-0188", "pin": "135790"}, timeout=30)
        if r.status_code != 200:
            pytest.skip(f"resident sign-in failed {r.status_code}")
        tok = r.json().get("token")
        assert requests.get(f"{API}/forecast", headers=h(tok), timeout=30).status_code in (401, 403)

    def test_no_token(self):
        assert requests.get(f"{API}/forecast", timeout=30).status_code in (401, 403)
