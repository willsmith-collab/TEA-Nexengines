"""fin_program_fees — one resident's program fee per period. Payments debit the resident's program_fee bucket."""
from fastapi import APIRouter

from .obligations import build_obligation_router

FEE_TYPES = ("program", "life_skills", "employment_services", "other")
CONFIG = dict(coll="program_fees", prefix="/fin/program-fees", ref_type="program_fee", bucket="program_fee",
              txn_type="fee", label="Program fee", type_field="fee_type", type_values=FEE_TYPES)


def build(db, get_user) -> APIRouter:
    return build_obligation_router(db, get_user, **CONFIG)
