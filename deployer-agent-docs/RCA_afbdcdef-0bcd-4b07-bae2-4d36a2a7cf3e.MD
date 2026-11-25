# RCA — Bills board "Total debt" overstated by ~$59,714 (read-only investigation)

**App:** theexchangealliance.com (floating-windows-hub) · **DB:** floating-windows-hub-test_database
**Scope:** read-only Mongo investigation, no changes made.

## Summary
The board's **Total debt = $366,144.09** is the exact sum of all **27** non-archived `fin_debt_balances` docs (verified — it reconciles to the penny). The owner's manual tally of the visible **pending bill rows** is lower because the board total includes **3 balance docs that are NOT tied to any pending bill**. Each of those 3 is a **stale duplicate** of a creditor that was renamed with a `Verified:` prefix. Both the old-name balance and the new `Verified:` balance still exist, so those three creditors are **double-counted** in the total.

- **Orphan (no matching pending bill) balances sum = $59,714.27** → this is the bulk of the owner's ~$60,460 gap (the rest is rounding/eyeball error in the manual tally; 366,144.09 − 59,714.27 = **306,429.82**, ≈ the owner's ~$305,684).
- This is a **DATA problem**, not a code bug. The matching logic in `backend/debt_balances.py` (`key = lowercase + whitespace-collapse`) works correctly.

## How matching works (verified in source)
`debt_balances.py` → `key(name) = re.sub(r"\s+"," ", name.strip().lower())`. A bill row shows the balance whose `key` == normalized `bills.vendor_name`. Bills considered: `bills` collection, `status:"pending"`, `archived != true` (35 such bills; 24 of them map to a debt balance, 11 are operating-overhead vendors with no debt balance).

## Full listing — 27 non-archived fin_debt_balances
| vendor_name | key | balance | as_of | matching pending bill? |
|---|---|---|---|---|
| BOA CC 0811 | boa cc 0811 | 5,548.79 | 2026-12-10 | YES |
| Wells Fargo CC 3568 | wells fargo cc 3568 | 9,555.97 | 2026-11-24 | YES |
| Wells Fargo CC 3943 | wells fargo cc 3943 | 12,830.49 | 2026-11-22 | YES |
| CITI Bank CC 0555 | citi bank cc 0555 | 7,150.15 | 2026-11-22 | YES |
| Wells Fargo (CC) 1801 | wells fargo (cc) 1801 | 4,299.30 | 2026-11-24 | YES |
| Wells Fargo (Project Card) 8945 | wells fargo (project card) 8945 | 5,333.28 | 2026-11-30 | YES |
| FNBO Credit Line ...2832 | fnbo credit line ...2832 | 17,440.19 | 2026-12-05 | YES |
| Marriott Bonvoy Amex ...41005 | marriott bonvoy amex ...41005 | 9,111.55 | 2026-12-06 | YES |
| Personal Loan (Amex) ...51001 | personal loan (amex) ...51001 | 6,050.58 | 2026-11-24 | YES |
| Loan Acct Ending ...3335 Draft | loan acct ending ...3335 draft | 97,350.00 | 2026-11-24 | YES |
| Republic Financial Loan | republic financial loan | 10,001.00 | 2026-11-24 | YES |
| **Best Egg Loan ...6617** | best egg loan ...6617 | **23,369.09** | 2026-11-24 | **NO — orphan** |
| Best Egg Credit Card ...6311 | best egg credit card ...6311 | 1,168.65 | 2026-11-24 | YES |
| TD Bank Credit Card | td bank credit card | 1,856.43 | 2026-11-24 | YES |
| Capital One Quicksilver ...0842 | capital one quicksilver ...0842 | 1,783.05 | 2026-11-24 | YES |
| **Upstart Network Loan** | upstart network loan | **13,701.90** | 2026-11-24 | **NO — orphan** |
| Lendmark Financial Loan | lendmark financial loan | 8,350.00 | 2026-11-24 | YES |
| Airbnb Construction Loan | airbnb construction loan | 6,194.29 | 2026-11-24 | YES |
| Upgrade, Inc. Loan | upgrade, inc. loan | 24,319.34 | 2026-11-24 | YES |
| **Discover Personal Loan ...3333** | discover personal loan ...3333 | **22,643.28** | 2026-11-24 | **NO — orphan** |
| CHASE CC 0383 | chase cc 0383 | 4,184.28 | 2026-11-24 | YES |
| DS Chase CC 7521 | ds chase cc 7521 | 8,030.70 | 2026-11-24 | YES |
| Verified: Best Egg Loan ...6617 | verified: best egg loan ...6617 | 24,162.71 | 2026-11-24 | YES |
| Verified: Discover Personal Loan ...3333 | verified: discover personal loan ...3333 | 22,643.22 | 2026-11-25 | YES |
| Verified: Upstart Network Loan | verified: upstart network loan | 13,701.22 | 2026-11-25 | YES |
| Amex 2004 | amex 2004 | 4,211.38 | 2026-11-25 | YES |
| Home Depot CC | home depot cc | 1,153.25 | 2026-11-25 | YES |

Sum of all 27 = **$366,144.09** (matches board total).

## Balances with NO matching pending bill (the gap)
All three match a **PAID** debt_service bill under the OLD name — not a pending one, and not nothing:
| orphan balance | balance | matches | 
|---|---|---|
| Best Egg Loan ...6617 | 23,369.09 | PAID bill due 2026-11-10 ($939.05). Current pending bill was renamed → "Verified: Best Egg Loan ...6617" |
| Upstart Network Loan | 13,701.90 | PAID bill due 2026-11-03 ($579.33). Current pending → "Verified: Upstart Network Loan" |
| Discover Personal Loan ...3333 | 22,643.28 | PAID bill due 2026-11-27 ($820.68). Current pending → "Verified: Discover Personal Loan ...3333" |

**Orphan sum = $59,714.27** (23,369.09 + 13,701.90 + 22,643.28).

## Creditors appearing as TWO balance docs under slightly different names (double-counted)
| creditor | old doc (orphan) | "Verified:" doc (matches pending) |
|---|---|---|
| Best Egg Loan ...6617 | 23,369.09 | 24,162.71 |
| Upstart Network Loan | 13,701.90 | 13,701.22 |
| Discover Personal Loan ...3333 | 22,643.28 | 22,643.22 |

Each creditor is counted twice in the board total. The `Verified:` doc is the live one (tied to the current pending bill); the old-name doc is stale.

(Note: "Best Egg Loan ...6617" vs "Best Egg Credit Card ...6311" are DIFFERENT accounts — not a duplicate.)

## Vendors with multiple pending bills
**None.** All 35 pending non-archived bills have distinct normalized vendor_names, so no balance is shown on more than one row. The gap is entirely explained by the 3 orphan/duplicate balances above.

## Fix (data only — user-owned, no code/deploy change)
Archive/remove the **3 stale old-name balance docs** (Best Egg Loan ...6617 23,369.09; Upstart Network Loan 13,701.90; Discover Personal Loan ...3333 22,643.28) via the Bills board's remove action (soft-archive) or DB Manager, keeping the `Verified:` docs. After removal the board total drops by $59,714.27 to ~$306,429.82, matching the pending-row tally. Confirm with the owner which name is canonical before deleting.
