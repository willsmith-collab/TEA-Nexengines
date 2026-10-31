# TEA Cash Flow Architecture (confirmed with owner 2026-10-31)

## Revenue streams
**Stream 1 — Resident Self-Pay (settles immediately).** The resident brings in their paper paycheck. TEA cashes it, hands the balance back to the resident in cash, and keeps $300/week:
- $175 → Rent Escrow (Kingston Hilton lease only)
- $125 → Case Management (Vocational Training operating revenue)

The endorsed check is deposited into TEA-First Reliance ...1403.

**Stream 2 — Corporate Labor Invoices (Net 30 + resident float).** TEA bills employers (Kingston Plantation/Hilton, Core Linen, Sandhills Roofing…) on Net 30 terms.
- On weekly payday TEA fronts the resident's net pay out of operating cash, before the employer has paid (the payroll float).
- About 30 days later the employer pays by ACH or check into ...1403. That payment:
  1. repays the operating cash that was fronted;
  2. clears $175/wk/resident into Rent Escrow;
  3. clears $125/wk/resident into Case Management.

Until the employer pays, both the $175 and the $125 are receivable only and can't be distributed.

## Outflows
- **Rent Escrow:** 100% pass-through to the Kingston Hilton lease. Never distributed.
- **Case Management settled pool:** split monthly 25% each to Will Smith, Heather Alexander and Andrew McDonald, J.D.; the last 25% is the Operating Reserve and stays in ...1403.
- **Debt service:** paid out of operating cash on the approved 15-debt schedule (10 Exhibit A, 5 Exhibit B). Not program overhead.

## Ledger accounts (organisation level)
| # | Account | Type |
|---|---|---|
| 1010 | Operating Cash · TEA-First Reliance ...1403 | Asset |
| 1015 | Undeposited checks (self-pay paper checks received, not yet deposited) | Asset |
| 1200 | A/R · Employer labor invoices | Asset |
| 1210 | Payroll Float · net pay fronted to residents, recoverable from 1200 | Asset |
| 2100 | Rent Escrow · settled (owed to Kingston Hilton) | Liability |
| 2105 | Rent Escrow · pending (backed by 1200) | Liability (unsettled) |
| 2150 | Case Management · pending (backed by 1200; NOT distributable) | Deferred revenue |
| 2200 | PMC Distributions Payable | Liability |
| 2300 | Debt service · Exhibit A / Exhibit B | Liability |
| 3100 | Operating Reserve (25% retained) | Equity designation |
| 4100 | Case Management revenue · settled | Revenue |

## Transitions (G = gross pay, N = G − 300 net to resident)
**Stream 1, self-pay week**
1. Check received and cash paid back: Dr 1015 G · Cr 1010 N (cash-back) · Cr 2100 $175 · Cr 4100 $125
2. Check deposited: Dr 1010 G · Cr 1015 G. Net effect on the bank: +$300.

**Stream 2, invoiced week**
1. Payday advance: Dr 1210 N · Cr 1010 N (operating cash goes down by the float)
2. Invoice issued: Dr 1200 (amount billed) · Cr 1210 N · Cr 2105 $175 · Cr 2150 $125 · (bill-rate margin → see open questions)
3. Employer pays (ACH/check into ...1403): Dr 1010 (amount paid) · Cr 1200
4. Settlement reclass, same moment: Dr 2105 → Cr 2100 $175 · Dr 2150 → Cr 4100 $125

**Month-end close (on the 1st)**
- Pool = 4100 settled that month (pending 2150 rolls to the next close-out)
- Dr 4100 pool → Cr 2200 (3 × 25%) + Cr 3100 (25%)
- Payout: Dr 2200 · Cr 1010
- Landlord remittance: Dr 2100 · Cr 1010
- Debt bills: Dr 2300 · Cr 1010

## How this maps to the engine today
- The resident ledger (`fin_transactions`) already splits each paycheck into `escrow` (Rent) and `program_fee` (Case Management) buckets.
- `fin_funding_events` marks each Rent/CM row as `received` or `pending_employer`; this is the settled vs pending split.
- The Finance Report (`/api/fin/flow/dues`) counts "settled" only, as used in the October close-out.
- `fin_landlord_escrow` debits are the 2100 → landlord remittances. The TEA Organization Ledger shows billed / collected / passed on / still held.
- `fin_month_closeouts` locks the monthly 25% split. `fin_debts` + `bills` hold the 15-debt schedule.
- **Not yet built:** the 1010 First Reliance balance is not fed by any of the above. Payroll Float (1210) is not tracked as its own balance. PMC payouts are not recorded as paid.
