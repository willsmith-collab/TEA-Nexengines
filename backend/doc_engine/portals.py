"""Recipient-facing routes: public one-time links (/doc/public/{token}), partner portal and resident portal."""
from fastapi import APIRouter, Depends, HTTPException, Request

from resident_engine.portal import resident_for_token

from . import signing
from .assignments import SignIn
from .common import C


def build(db, get_partner) -> APIRouter:
    from partner_engine.common import perm_dep  # noqa: PLC0415
    get_partner = perm_dep(db, get_partner, "view_documents")
    r = APIRouter(prefix="/doc", tags=["doc-portals"])

    # ── Public one-time link: works until signed/acknowledged or 72h ──
    @r.get("/public/{token}")
    async def public_view(token: str):
        return await signing.view(db, await signing.by_token(db, token))

    @r.get("/public/{token}/pdf")
    async def public_pdf(token: str):
        return await signing.pdf(db, await signing.by_token(db, token))

    @r.post("/public/{token}/sign")
    async def public_sign(token: str, body: SignIn, request: Request):
        return await signing.sign(db, await signing.by_token(db, token), body.typed_name, body.adopted, request)

    @r.post("/public/{token}/acknowledge")
    async def public_ack(token: str):
        return await signing.acknowledge(db, await signing.by_token(db, token))

    # ── Portals: assignments addressed to the signed-in partner / magic-link resident ──
    async def _list(kind: str, rid: str) -> dict:
        await signing.expire_stale(db)
        rows = await db[C["assignments"]].find({"recipient_type": kind, "recipient_id": rid, "status": {"$ne": "voided"}},
                                               {"_id": 0, "token": 0}).sort("created_at", -1).to_list(500)
        titles = {d["id"]: d["title"] async for d in db[C["documents"]].find(
            {"id": {"$in": [x["document_id"] for x in rows]}}, {"_id": 0, "id": 1, "title": 1})}
        return {"assignments": [{**x, "document_title": titles.get(x["document_id"])} for x in rows]}

    async def _one(kind: str, rid: str, aid: str) -> dict:
        a = await db[C["assignments"]].find_one({"id": aid, "recipient_type": kind, "recipient_id": rid}, {"_id": 0})
        if not a or a["status"] == "voided":
            raise HTTPException(status_code=404, detail="Document not found")
        return a

    @r.get("/portal/partner/assignments")
    async def par_list(p=Depends(get_partner)):
        return await _list("partner", p["id"])

    @r.get("/portal/partner/assignments/{aid}")
    async def par_view(aid: str, p=Depends(get_partner)):
        return await signing.view(db, await _one("partner", p["id"], aid))

    @r.get("/portal/partner/assignments/{aid}/pdf")
    async def par_pdf(aid: str, p=Depends(get_partner)):
        return await signing.pdf(db, await _one("partner", p["id"], aid))

    @r.post("/portal/partner/assignments/{aid}/sign")
    async def par_sign(aid: str, body: SignIn, request: Request, p=Depends(get_partner)):
        return await signing.sign(db, await _one("partner", p["id"], aid), body.typed_name, body.adopted, request)

    @r.post("/portal/partner/assignments/{aid}/acknowledge")
    async def par_ack(aid: str, p=Depends(get_partner)):
        return await signing.acknowledge(db, await _one("partner", p["id"], aid))

    @r.get("/portal/resident/assignments")
    async def res_list(token: str):
        return await _list("resident", (await resident_for_token(db, token))["id"])

    @r.get("/portal/resident/assignments/{aid}")
    async def res_view(aid: str, token: str):
        return await signing.view(db, await _one("resident", (await resident_for_token(db, token))["id"], aid))

    @r.get("/portal/resident/assignments/{aid}/pdf")
    async def res_pdf(aid: str, token: str):
        return await signing.pdf(db, await _one("resident", (await resident_for_token(db, token))["id"], aid))

    @r.post("/portal/resident/assignments/{aid}/sign")
    async def res_sign(aid: str, token: str, body: SignIn, request: Request):
        res = await resident_for_token(db, token)
        return await signing.sign(db, await _one("resident", res["id"], aid), body.typed_name, body.adopted, request)

    @r.post("/portal/resident/assignments/{aid}/acknowledge")
    async def res_ack(aid: str, token: str):
        res = await resident_for_token(db, token)
        return await signing.acknowledge(db, await _one("resident", res["id"], aid))

    return r
