# CHANGELOG (newest first — PRD.md holds history up to this split)

## 2026-06 — Partner Memos (staff ↔ partner) — DONE, tested (iteration_236: BE 16/16, FE 100%)
- New `par_memos` + `par_memo_files` collections; one role-aware API `/api/par/memos/*` (backend/partner_engine/memos.py).
  Staff (any non-partner role) see all memos; `partner_user` desk accounts see only their own partner's memos.
- Subject-line memos with replies, file/photo attachments (Emergent object storage), optional resident link
  (partners limited to their assigned residents), urgent flag, close (both sides, optional reason) / reopen (staff, flags partner unread).
- Unread per side (`staff_unread` / `partner_unread`), `GET /memos/unread-count` → header pill `memos-badge` (staff + partners).
- SMS: staff→partner texts `par_partners.phone` (toggle, disabled if no phone); partner→staff texts the last staff writer on the thread, else all opted-in admins (`send_admin_sms_alert`).
- Desktop tile `cap_par_06` "Partner Memos" (Partner Engine), window `par_memos` (single window, reused); added to DEFAULT_PARTNER_CARDS.
- Resident Memo Board shows "Partner memos about this resident" (staff only), click opens the thread.

## 2026-06 — Week board (previous fork, tested iterations 228–235)
- Shared ledger filters on Resident Profile ledger tab (LedgerFilters.jsx).
- LOC arrears roll into deferred weeks (defer_loc.py); LOC accounting no longer changed retroactively by later payments (week_loc.py).
- NCNs/penalties booked to weekly LOC (ncn_backfill.py).
- "Fix this week" 2-step flow: Log Paycheck → Move Money (FixWeek.jsx, FixMoves.jsx).
- "Paycheck went to" splits on week cards + backfill (pc_place.py, PlacementPanel.jsx).
- "What makes up this number" expander for Cash in Hand (CashExplain.jsx).
- SA inline hand-typing of any money number on the week board → books a "Moved by staff" adjusting line (WeekEdit.jsx, week_fixes.py adj_field).

## 2026-06 — Partner Memos: staff recipients — DONE, tested (iteration_237: BE 14/14 + 16/16 regression, FE 100%)
- "To" picker: partners choose "Any TEA staff" or a specific staff member (only that person is texted); staff choose a partner or another staff member.
- Staff→staff memos (`kind: "internal"`, no partner, never visible to partners); per-user unread via `read_by` for participants. All staff can still read every memo.
- `GET /api/par/memos/staff` (has_phone flag; QA test SA hidden from partners). Staff list filter: Partners + staff / With partners / Staff only.
- Testing safety: SMS is LIVE in preview — tests must target QA SA (no phone) and use send_text=false. Earlier test runs sent ~9 test texts to Andrew McDonald (+19197371956).
