from fastapi import APIRouter

from . import assignments, auth, partners, portal, referrals, sponsorships, stats
from .common import C

__all__ = ["build_partner_engine", "startup"]


def build_partner_engine(db, get_current_user, send_email) -> list[APIRouter]:
    get_partner = auth.build_dependency(db)
    return [auth.build(db, get_partner), partners.build(db, get_current_user, send_email),
            assignments.build(db, get_current_user), assignments.build_resident(db, get_current_user), referrals.build(db, get_current_user),
            sponsorships.build(db, get_current_user), stats.build(db, get_current_user), portal.build(db, get_partner)]


async def startup(db) -> None:
    await db[C["partners"]].create_index("id", unique=True)
    await db[C["partners"]].create_index("email", unique=True)
    await db[C["permissions"]].create_index([("partner_id", 1), ("key", 1)], unique=True)
    await db[C["invite_tokens"]].create_index("token_hash", unique=True)
    await db[C["login_attempts"]].create_index("identifier")
    for name in ("assignments", "referrals", "sponsorships"):
        await db[C[name]].create_index("id", unique=True)
        await db[C[name]].create_index("status")
    await db[C["assignments"]].create_index([("partner_id", 1), ("resident_id", 1), ("status", 1)])
    await db[C["referrals"]].create_index("submitted_by")
    await db[C["sponsorships"]].create_index("partner_id")
