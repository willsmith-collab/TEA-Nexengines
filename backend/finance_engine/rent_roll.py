"""fin_rent_roll — one resident's rent obligation per period. Payments debit the resident's escrow bucket."""
from fastapi import APIRouter

from .obligations import build_obligation_router

CONFIG = dict(coll="rent_roll", prefix="/fin/rent-roll", ref_type="rent_roll", bucket="escrow", txn_type="payment",
              label="Rent")


def build(db, get_user) -> APIRouter:
    return build_obligation_router(db, get_user, **CONFIG)
