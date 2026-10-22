# Google exchange unit test: mocked Emergent session-data -> staff / partner / resident / 403
import asyncio
import sys
import uuid

import pytest
from fastapi import HTTPException

sys.path.insert(0, "/app/backend")
import server  # noqa: E402

SFX = uuid.uuid4().hex[:6]
P_EMAIL, R_EMAIL = f"ztest.gp.{SFX}@example.com", f"ztest.gr.{SFX}@example.com"


class _Resp:
    def __init__(self, email):
        self.status_code, self._email, self.text = 200, email, ""

    def json(self):
        return {"email": self._email, "name": "Z-TEST G"}


def _client(email):
    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            return _Resp(email)
    return C


async def _run(monkeypatch, email):
    monkeypatch.setattr(server.httpx, "AsyncClient", _client(email))
    return await server.google_exchange(x_session_id="fake")


def test_google_all(monkeypatch):
    async def go():
        db = server.db
        await db.par_partners.insert_one({"id": f"zg-p-{SFX}", "email": P_EMAIL, "first_name": "Z-TEST", "last_name": "GP", "status": "active", "type": "mentor"})
        await db.re_residents.insert_one({"id": f"zg-r-{SFX}", "email": R_EMAIL, "first_name": "Z-TEST", "last_name": "GR", "status": "active"})
        try:
            s = await _run(monkeypatch, "qa.sa@theexchangealliance.org")
            assert s["user"]["email"] == "qa.sa@theexchangealliance.org" and s["token"]
            p = await _run(monkeypatch, P_EMAIL.upper())
            assert p["kind"] == "staff" and p["user"]["role"] == "partner_user"
            r = await _run(monkeypatch, R_EMAIL)
            assert r["kind"] == "resident" and r["token"].startswith("rp_")
            with pytest.raises(HTTPException) as e:
                await _run(monkeypatch, f"ztest.nobody.{SFX}@example.com")
            assert e.value.status_code == 403
        finally:
            await db.par_partners.delete_many({"id": f"zg-p-{SFX}"})
            await db.re_residents.delete_many({"id": f"zg-r-{SFX}"})
            await db.users.delete_many({"id": f"par-zg-p-{SFX}"})
            await db.re_portal_tokens.delete_many({"resident_id": f"zg-r-{SFX}"})
    asyncio.run(go())
