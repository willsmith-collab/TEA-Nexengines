# 2026-11 Savings held in ...1403 + Payday float move
- Resident Savings Held liability = platform_settings `savings_held_1403` (seeded 2296.76, SA-editable in System Console > Savings held) + net savings fin_transactions created after its as_of. `all_total` = all accounts. Usable ...1403 = balance − held.
- Startup `move_floats_to_petty` moves any payroll_float / payroll_float_reversal / "Payday float" memo rows on ...1403 to Petty Cash Clearing, fixes balances + balance_after, audits `payday_float_moved`. Idempotent.
- Tested: iteration_300 (all pass).
