"""Staff money moves from a resident's Financial page: bucket transfers, line of credit add / pay down, cash handed to the
resident, and bills TEA pays on the resident's behalf (also recorded as TEA spending so it isn't entered twice)."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from resident_engine.access import has
from .common import actor, derive_balances, new_id, now, post_row, require_note, resident_or_404

PERM = "move_money"
HOLD = ("checking", "savings", "escrow", "program_fee")
LABEL = {"checking": "Cash in Hand", "savings": "Savings", "escrow": "Rent", "program_fee": "PACT Fee", "loan": "Line of Credit"}
SPEND = "fin_program_spend"
ADVANCE_CATS = ("Work supplies", "Prescription co-pay", "Transportation", "Clothing", "Food", "Phone", "Other")


class MoveIn(BaseModel):
    kind: Literal["transfer", "loan_repay", "loan_add", "advance", "withdraw", "pay_for"]
    amount: float = Field(gt=0)
    note: str
    from_bucket: Optional[str] = None
    to_bucket: Optional[str] = None
    payee: str = ""
    category: str = ""
    date: Optional[str] = None
    deposit_to: Optional[Literal["petty", "bank"]] = None


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/moves", tags=["finance-engine"])

    @r.post("/{rid}", status_code=201)
    async def move(rid: str, body: MoveIn, user=Depends(get_user)):
        if not has(user, PERM):
            raise HTTPException(status_code=403, detail="Only a super admin or staff with the Move money permission can move a resident's money")
        note = require_note(body.note, "move money")
        res = await resident_or_404(db, rid)
        amt, src, dst = round(body.amount, 2), body.from_bucket, body.to_bucket
        from .box_truth import display_balances  # noqa: PLC0415
        bal = await display_balances(rid, db)
        owed = round(-bal["loan"], 2)
        allowed = {"transfer": HOLD, "loan_repay": HOLD, "withdraw": ("checking", "savings"), "pay_for": (*HOLD, "loan"), "loan_add": (None,), "advance": (None,)}[body.kind]
        if src not in allowed:
            raise HTTPException(status_code=422, detail="Pick where the money comes from")
        if src in HOLD and amt > round(bal[src], 2) + 0.005:
            raise HTTPException(status_code=422, detail=f"{LABEL[src]} only has ${max(bal[src], 0):,.2f}")
        if body.kind == "transfer" and (dst not in HOLD or dst == src):
            raise HTTPException(status_code=422, detail="Pick a different bucket to move the money into")
        if body.kind == "loan_repay" and amt > owed + 0.005:
            raise HTTPException(status_code=422, detail=f"That's more than the line of credit owed (${max(owed, 0):,.2f})")
        if body.kind == "loan_repay" and not body.deposit_to:
            raise HTTPException(status_code=422, detail="Pick where the money goes: Petty Cash or the bank")
        if body.kind == "pay_for" and not body.payee.strip():
            raise HTTPException(status_code=422, detail="Say who was paid")
        kw = {"reason": note, "reference_type": "staff_money_move"}
        row = lambda **a: post_row(db, user, resident_id=rid, amount=amt, **{**kw, **a})  # noqa: E731
        rows = []
        if body.kind == "transfer":
            rows += [await row(type="transfer", bucket=src, direction="debit", description=f"Moved to {LABEL[dst]} · {note}"),
                     await row(type="transfer", bucket=dst, direction="credit", description=f"Moved from {LABEL[src]} · {note}")]
        elif body.kind == "loan_repay":
            rows += [await row(type="transfer", bucket=src, direction="debit", description=f"Paid toward line of credit · {note}"),
                     await row(type="loan_repaid", bucket="loan", direction="credit", description=f"Line of credit repayment from {LABEL[src]} · {note}")]
            from . import cash_ledger as cl  # noqa: PLC0415
            name = f"{res.get('first_name', '')} {res.get('last_name', '')}".strip()
            await cl.post(db, cl.PETTY if body.deposit_to == "petty" else cl.OPERATING, amt, "loc_repayment", rows[1]["id"],
                          f"Line of credit repayment · {name} · {note}", actor(user).get("name") or "", auto=False, extra={"resident_id": rid})
        elif body.kind == "advance":
            cat = body.category.strip()
            if cat and cat not in ADVANCE_CATS:
                raise HTTPException(status_code=422, detail=f"Category must be one of {', '.join(ADVANCE_CATS)}")
            rows.append(await row(type="loan_taken", bucket="loan", direction="debit", category=cat, advance=True, reference_type="resident_advance", staff_id=user.get("id"),
                                  description=f"Resident advance · {cat or 'no category'} · {note}"))
        elif body.kind == "loan_add":
            rows.append(await row(type="loan_taken", bucket="loan", direction="debit", description=f"Line of credit added · {note}"))
        else:
            name = f"{res.get('first_name', '')} {res.get('last_name', '')}".strip()
            what = "Cash handed to resident" if body.kind == "withdraw" else f"Paid {body.payee.strip()} for resident"
            typ = "loan_taken" if src == "loan" else "savings_withdrawal" if src == "savings" else "withdrawal" if body.kind == "withdraw" else "payment"
            rows.append(await row(type=typ, bucket=src, direction="debit", description=f"{what} · {body.category + ' · ' if body.category else ''}{note}"))
            day = body.date or now()[:10]
            await db[SPEND].insert_one({"id": new_id(), "date": day, "earned": day, "category": "Resident cash withdrawal" if body.kind == "withdraw" else f"Paid for resident · {body.category or 'Other'}",
                                        "from_to": body.payee.strip() or name, "description": f"{what} · {name} · {note}", "amount": amt, "status": "paid",
                                        "resident_id": rid, "resident_move": body.kind, "txn_id": rows[0]["id"], "source": "resident_financial_page",
                                        "created_at": now(), "created_by": actor(user)})
        from .funding import evaluate  # noqa: PLC0415
        await evaluate(db, user, rid, f"money move · {body.kind}")
        return {"rows": rows, "balances": await display_balances(rid, db)}

    return r

