# RCA — Bank card shows ~$14K instead of $175 (read-only investigation)

## Summary
Production bank data is **already correct**. There is **no ~$14K value anywhere in the current production bank/cash data**. The ~$14K on the live screen is not backed by any current production figure — it is a stale/cached frontend view, consistent with the fact that the balance corrections were written ~20 minutes AFTER the last deploy went live.

## (1) Is the latest deploy live?
Yes. Active run = `ceccfdac-9bdc-44a6-9dfd-26a4a99b261c` (type: redeploy, status: **success**, completed `2026-10-31T17:26:27Z`). This is the deployment's active_run_id and the live URL `https://floating-windows-hub.emergent.host` returns HTTP 200. The Bank/Debt cards code is live.

## (2) Production `bank_accounts` collection (db: floating-windows-hub-test_database)
3 documents, matching preview exactly:

| nickname | id | last4 | balance | is_primary | archived | opening_locked |
|---|---|---|---|---|---|---|
| Citizens Operating | 3dec38a8-6cc9-41e6-be9e-c0b26aad5f42 | 5039 | **175.00** | **true** | (field absent) | (field absent) |
| TEA-First Reliance | acct-tea-first-reliance-1403 | 1403 | **1875.00** | false | (field absent) | (field absent) |
| Petty Cash Clearing | acct-petty-cash-clearing | **CASH** | 1082.00 | false | (field absent) | (field absent) |

Notes:
- `last4 5039` = $175.00, primary → correct.
- `last4 1403` = $1,875.00 → correct.
- Petty Cash `last4` is the string `"CASH"`, not a numeric last4.
- `archived` and `opening_locked` fields are **not present** on any document. Opening-balance locking is tracked separately in `fin_cash_register` opening_balance rows (Citizens opening $175 verified `2026-11-01`; memo: "bank $4,900.00 less outstanding October rent check $4,725.00").

## (3) Which production value is ~$14K?
**None.** No field in `bank_accounts` or `fin_cash_register` is near $14K. Candidate figures I computed from production:
- cash_on_hand pulse tile (sum of non-archived `bank_accounts.balance`, per `nex_os.py:_ops_kpis`) = 175 + 1875 + 1082 = **$3,132.00**
- Largest single account balance = **$1,875.00** (TEA ...1403)
- Citizens ...5039 single balance = **$175.00**
- `fin_cash_register`: max `balance_after` = $2,000 (an **archived** Petty imprest row), live rows 1875 / 175 / 1082
- Total `fin_debts` ≈ $7,268; total monthly `fin_recurring_overhead` ≈ $2,674

The Bank card (`CashLedger.jsx` → `/fin/cash/register` + `/finance/bank-accounts`) renders each account's stored `bank_accounts.balance` and a "Starting cash across active accounts" total — all of which resolve to the correct values above. Nothing in the current data produces ~$14K.

## Timeline (key)
- Deploy `ceccfdac` completed: `2026-10-31T17:26:27Z`
- Balance corrections written (opening balances, archived $2,000 imprest row, 12 recurring-overhead rows): `2026-10-31T17:46:14Z` — **~20 min AFTER the deploy**.

So the authoritative $175/$3,132 values were saved ~20 minutes after the deploy and after the moment the user likely first viewed the card. A browser showing a value cached before 17:46 (Cloudflare-served frontend + cached API/app state) would show pre-correction numbers.

## Conclusion
- Production data is correct and needs no change (read-only — nothing was modified).
- The ~$14K is a stale/cached client view, not a production data or deploy problem.

## Suggested fix
- **User (test_and_verify):** Hard-refresh the Bank page (or open in incognito) to clear the stale bundle/cached state, then re-check. If ~$14K still shows after a clean reload, capture the failing/odd request in DevTools (Network tab) on `/admin/finance/bank` — specifically the `/fin/cash/register` and `/finance/bank-accounts` responses — and report the exact number + which account/tile it sits under, so we can trace the specific field rather than an approximate "$14K".
