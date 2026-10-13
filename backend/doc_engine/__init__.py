"""Document Engine — doc_* collections (/api/doc/*): templates, AI generator, assignments, e-signatures, vault."""
from fastapi import APIRouter

from partner_engine import auth as par_auth

from . import assignments, documents, portals, templates, vault
from .common import C


def build_doc_engine(db, get_current_user, send_email) -> list[APIRouter]:
    get_partner = par_auth.build_dependency(db)
    return [templates.build(db, get_current_user), documents.build(db, get_current_user),
            assignments.build(db, get_current_user, send_email), vault.build(db, get_current_user),
            portals.build(db, get_partner)]


async def startup(db) -> None:
    for coll in ("templates", "documents", "assignments", "signatures"):
        await db[C[coll]].create_index("id", unique=True)
    await db[C["assignments"]].create_index("token", sparse=True)
    await db[C["assignments"]].create_index([("recipient_type", 1), ("recipient_id", 1)])
    await db[C["config"]].create_index("key", unique=True)
