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

## 2026-10-27 — Paycheck Review = Pay Source Board + Life Pass invoice prefill — DONE, tested (iteration_238: BE 8/8 (+1 skipped), FE 95% → focus-tab bug fixed after)
- User asked NOT to create a new card: built into existing `cap_fin_review` Paycheck Review. Card subtitle now "N INVOICED · N SELF-LOGS · N MISSING" (nex_os metric → finance_engine/pay_source.metric).
- New tabs Invoiced / Self-logs / Unassigned (next to Owed / Duplicates / Flagged) + "N missing this week", Missing-only filter, name search.
- Backend finance_engine/pay_source.py: GET /api/fin/pay-source (derived groups from fin_invoices + fin_invoice_lines + fin_paychecks, ET Mon–Sun week, status paid/to_verify/expected/missing/not_expected/none), POST /pins/{rid} {mode auto|invoiced|self_logs} (fin_pay_source_pins, audit in fin_audit_log + sys_console_audit kind pay_source_pin), GET /pins/{rid}/history, POST /{rid}/remind (SMS only, fixed text, once per resident per week, logged to nex_activity "Recent activity").
- Older open invoices only count while that resident's line has no paycheck; legacy-import invoices only if pay date ≥ this week.
- Access: SA; staff whose role cards include cap_fin_review (or no card restriction); partners only with cap_fin_review card + only assigned residents. Pins need staff perm `pay_source_pins` (new in STAFF_PERMS). Pins never touch money.
- Deep links: Landlord Invoicing accepts payload.invoiceId; Paycheck Intake accepts payload.residentId; Campus Residents now honours focus.tab (opens Financial tab).
- Life Pass Log paycheck: GET /api/lp/portal/resident/financials/paycheck-prefill (oldest owed invoice line, reuses paychecks_owed.owed_rows/default_split). POST with line_id locks check amount, Rent, CM (and loan=0); resident may only move Cash in Hand to Savings/Tithe; creates the paycheck through paychecks_owed.create_one (pending verification). "This is a different paycheck" → normal manual form.
- Known minor: card subtitle counts are global (a partner given the card sees global counts in the subtitle; the board itself is scoped).

## 2026-10-27 — Resident Actions folder card — DONE, tested (iteration_239: BE 7/7, FE 100%; 2 low items fixed after)
- New cap `cap_fin_res_actions` (Finance Engine, financial category, modal `fin_resident_actions`) holds cap_fin_11, cap_fin_02, cap_fin_review, cap_fin_01, cap_fin_03, cap_fin_04 (frontend/src/lib/residentActions.js). Children hidden from the main grid via usePlacedItems → groupResidentActions; folder shows only if the viewer may open ≥1 child; folder window (ResidentActionsContent) lists only allowed children in spec order, shared arrange board `resident_actions`.
- Summary: backend `_res_actions_summary` + client `folderSummary` (built only from children the viewer may open): "N to verify · N pending (savings+fund) · N open · N missing", "All clear" when zero; ledger rows never included.
- Saved orders migrated (nex_user_layouts on startup via nex_os.migrate_order; localStorage custom order / picks via migrateOrder client-side).
- Children keep their own windows, routes, permissions and deep links (openWindow direct).

## 2026-10-27 — Problems Inbox "Mark obsolete" — DONE, tested (iteration_240: BE 18/18, FE 100%; 4 minor items fixed after, self-verified)
- backend/problems_obsolete.py + problems.py: POST /api/problems/obsolete {problem_id, reason ≥5 letters, ≤500}, POST /api/problems/obsolete/restore {key}. Collection sys_problem_obsolete (unique key; status cleared|restored|resolved; reason, cleared_by, cleared_at, snapshot, full history). Idempotent for same admin, 409 "Already cleared by NAME" for others. Audit in sys_console_audit (kind problem_obsolete: mark_obsolete / restore_problem).
- Key = problem id (record-specific); agreement_unsigned also hashes the sorted pending document set. Cleared problems whose record gets fixed auto-resolve (status resolved) so a later problem on it shows fresh.
- visible() excludes cleared → GET /problems total/counts, ProblemsBadge, desk pulse tile and open_count metric.
- Permission: SA or new staff perm `problems_obsolete` (System Console / Roles permission list). Partners never.
- UI: MarkObsolete inside HowToFix panel (children slot), money note on paycheck/invoice types, "Cleared as obsolete · N" chip with ClearedRow + Restore; filters/sort work in both views.

## 2026-10-27 — Bulk Mark obsolete + Resident Actions position fix — DONE, tested (iteration_241: BE 15/15, FE 100%)
- POST /api/problems/obsolete/bulk {problem_ids ≤500, reason} → {cleared, skipped}; per-item same rules/audit as single; already-cleared ids reported as skipped. UI: row checkboxes, "Select all on this filter (N)", bulk bar with shared ReasonBox (money note if any money-type selected).
- Bug: Resident Actions fell to the bottom of William's Finance Engine grid because his saved per-user order (nex_user_layouts) had neither the folder nor the six. migrateOrder (frontend + backend startup) now inserts cap_fin_res_actions right before cap_fin_05 Landlord Invoicing in such orders. William's doc migrated (he has since re-arranged it himself).

## 2026-10-27 — Ally OS Platform mode — DONE, tested (iteration_242: BE 100%, FE 100%)
- backend/ally_platform.py: PLATFORM_MAP (engines → collections → connections, typical cross-engine root causes), live snapshot (key counts, Problems Inbox by type, recent glitches), masked cross-engine resident digest (initials + id prefix; balances, paychecks, invoices, penalties, pillars, docs, partner links, events, conduct).
- backend/ally.py: scope 'screen'|'platform' on /chat, /prompt, /build-list; platform adds trace {appears_on, root_cause{engine,where,why}, connected[]} (root engine filtered out of connected) and option.where; platform prompts start with Appears on / Root cause / Connected engines to check; build list stores scope + trace and engine = root-cause engine; combine groups items sharing a root cause.
- Frontend: Screen/Platform toggle (default Platform) in Fix and Ask (Trace.jsx ScopeToggle/TraceCard), trace card on replies and in Build List items, "Change made in" on options, Platform tag on saved items.

## 2026-10-27 — Schedule card: multi-select residents + side-by-side grid + group booking payouts — DONE, tested (iteration_243 → fixes → iteration_244: BE 17/17, FE 100%)
- backend/sch_engine/grid.py: GET /api/sch/residents-picker (active residents only, server-scoped; quick groups house / case manager (resolved from case_manager_id) / phase), GET /api/sch/resident-grid?resident_ids&start&end (≤31 days, ≤60 residents; merges resident_employment_schedules weekly_template shifts + resident_schedule_confirmations 'unconfirmed', resident_calendar_events (skips ones already imported to sch_events) and sch_events; ET; per-item conflict flag; inactive ids → dropped; partner unassigned → 403/404).
- backend/sch_engine/payouts.py: case_management events sync case_session_payouts — one row per (event,resident) ($75 · 31.25/43.75 from finance.py constants, status pending, unique payout_key, re-add gets :n suffix); removal/cancel → negative counter-row (source sch_case_session_reversal); reschedule creates nothing.
- events.py: partner can't book unassigned residents (403); 25-resident cap on new bookings (422); audit note "group booking · N residents".
- Frontend: ResidentMultiPicker (replaces resident dropdown in calendar filters; selection in sessionStorage tea_sch_residents_<userId>), Grid view (ResidentGrid: Week/Day, sticky names, Work/Calendar/Event colours, Free cells, conflict icon, unconfirmed tag, pick cells/rows → Book opens existing EventForm prefilled, ET start). Locked resident Calendar card never shows Grid.
- Known: EventForm shows browser-local time (staff are in ET); partner real-UUID out-of-scope returns 404 from middleware.

## 2026-10-27 — Test accounts (re_residents.is_test) excluded everywhere — DONE, tested (iteration_245 → fixes → 246: 55/56 → last bug fixed & self-verified)
- backend/test_accounts.py: server.py wraps the Motor db in FilteredDB. Every find/find_one/count/distinct/aggregate on resident-linked collections (RESIDENT_KEY map + re_residents + sch_events) drops test residents' rows; reads targeting ONE record (string equality on id/resident_id/person_id/assigned_resident_ids) are not filtered so staff can still open/test a Z- account. Helpers: real_residents_filter(), is_test_resident(), test_ids(), include_tests() contextvar. Test ids cached, refreshed every 60s and on flag change. Writes are never filtered/changed.
- IMPORTANT for future work: code that must see test residents (gates, totals stored on records) must use `db._raw` or include_tests(): roles.partner_resident_ok uses db._raw (tester fix); invoices._retotal uses include_tests; statements._residents reads raw so Z- statement lines are LEFT OUT (not booked to org).
- backend/test_accounts_api.py (/api/re/test-accounts): GET preview (name-based 'Z-' candidates, one-time only), POST confirm (flags + sys_console_audit + before/after counts + clears open problems as obsolete with reason 'test account'), PATCH /{rid} flag/unflag (unflag restores those problems), GET counts.
- Invoices: detail + list show real-only total_amount/balance_due and test_lines_hidden ("includes N test lines hidden"); stored totals unchanged.
- case_session_payouts sync skips test residents. Weekly charges/NCN loops read filtered residents → no posts to test residents.
- Frontend: TestAccounts.jsx (TestAccountsBar in Campus Residents: Show test accounts toggle + backfill review/confirm + before/after table; TestAccountBanner + SA switch in ResidentDetail; TEST badge).
- Before → after (4 flagged: Z-WILL SMITH, Z-Andrew McDonald, Z-Heather Alexander, Z-Tim Boatright): active 45→41, archived/exited 89→89, ledger rows 5908→5764, to verify 10→10, flagged 7→7, savings 1→1, docs pending 1211→1138, partner assignments 11→9, invoices open 32→32, agreement_unsigned 44→40, no_pin 37→36, conduct_low 16→15, paycheck_flagged 6→6, invoice_overpaid 3→3, waterfall_break 1→1; Room Assignments 49→45 HOUSED.


## 2026-06 — Resident Contact List (SA Controls)
- backend/resident_contacts.py (/api/re/contacts): GET /residents (non-test only, include_archived), POST /export (CSV UTF-8 BOM + formula guard, or portrait PDF with title/generated by/confidential/page X of Y), GET /recent (last 10). Cap 500. Read-only, generated on demand, nothing stored.
- Shared lookup doc_engine/profiles.py contact_fields() (profile first, intake personal fallback, placeholders like 'none' treated as blank); resident_info uses it.
- New staff permission export_resident_contacts (resident_engine/access.py STAFF_PERMS). Super admin by default; partner_user/residents always 403. Every allowed/denied attempt → sys_console_audit action resident_contact_export (outcome allowed/denied, no DOB/phone). Partner attempts audited in server.get_current_user.
- Frontend: SA Controls tab/card "Resident Contact List" (resident/contacts/ResidentContactList.jsx + ContactTable.jsx). Staff with only the permission see just this list inside SA Controls.
- Tested: iteration_247 (backend 20/20, frontend all flows).


## 2026-06 — Per-person Access matrix (SA Controls)
- backend/card_access.py: config tables STAFF_PERM_CARDS / STAFF_PERM_VIEW / PARTNER_PERM_CARDS (action permission → owning cards), CARD_SECTIONS, CONSOLE_ITEMS, ROUTES (route → card; first match wins). enforce() runs inside server.get_current_user: reads need view/edit on any listed card, writes need edit on the owning card(s); 403 "Read only on this card" / "You don't have access to this card", logged as sys_console_audit card_access_denied. Super admins bypass. Unlisted routes are not card-checked.
- roles.py: apply_staff_role/apply_partner_desk → resolve_access (own users.card_access > role.card_access > legacy derive); visible_cards = keys. Partners never get SA_ONLY cards (cap_re_sa, cap_10, cap_11, cap_sms, cap_fin_17).
- backend/access_matrix.py (/api/access): catalog, people, person GET/PUT (audit per card change, last changed stamp; SA matrix can't be saved), roles (Save as role), migration report, me, denied. Startup migration card_access_v1 (USER CHOICE: Edit only where a matching action permission exists, otherwise Read only; 'all cards' people got every current card) — report in sys_migrations, nobody lost a visible card.
- Frontend: SA Controls tab "Access matrix" (resident/access/AccessMatrix.jsx, EngineRows.jsx, MigrationReport.jsx incl. MyAccess for non-SA). CardAccessGate wraps every floating window: read-only banner + write-looking buttons disabled; no See → "You don't have access". ResidentDashboard hides tiles for cards without See.
- Tested: iteration_248 (backend 100%, frontend 100% after hoisting an inline component that broke clicks in floating windows).


## 2026-06 — Duplicate Records (SA Controls)
- backend/dupes.py (/api/dupes): possible duplicates for residents (same name / phone / name+DOB), re_documents (same resident+file name+size), re_case_notes (same resident, day, text), check-ins (re_checkins week_number, re_check_ins same type+status+minute, re_weekly_checkins program_week), staff users and par_partners (same name/email). Linked-row preview, POST /delete (type DELETE, both ids must be in the same group) hard deletes the copy and everything linked (USER CHOICE: money rows too). Guards: no self-delete, no last super admin, only SA can delete an SA. Audit duplicate_hard_delete / _denied; GET /log/recent.
- Permission hard_delete_duplicates (grantable) + /api/dupes mapped to cap_re_sa in card_access ROUTES.
- Frontend: SA Controls tab "Duplicate Records" (resident/dupes/DuplicateRecords.jsx + DupeCompare.jsx). Staff with only the permission see it inside SA Controls.
- Tested: iteration_249 (100% both). Run tests/test_dupes.py with -n 0 (random params).

## 2026-06 — Funding status: Received vs Awaiting employer (Finance)
- backend/finance_engine/funding.py: append-only fin_funding_events (txn_id, status received|pending_employer|not_applicable, invoice_id, invoice_line_id, changed_at, changed_by, reason); latest event = current status; ledger never edited. classify(): closest employer invoice (unpaid → pending, paid → received; partial pay covers CM first), vendor check waiting → pending, verified self-log → received; void rows mirror the row they cancel; legacy → received; debits/advances/NCN → not_applicable. evaluate() is idempotent and never downgrades 'received' except on invoice reversal/void or vendor check reversal.
- Hooks: paycheck verify/flag/void, invoice pay/receive/reverse/void, vendor check record/reverse, money moves, pay-source pin change. Week-fix guard: Cash in Hand can't pay a week with an unpaid employer invoice (USER CHOICE).
- /api/fin/funding: GET/POST backfill (SA, dry run then confirm; run locally), POST override (SA, note ≥5 letters → fin_audit_log), GET rows/{rid}.
- Board (dues.py): pending paychecks count as awaiting; period/to_date add safe_to_write_check, paid_ahead_of_funds, floating_rent, cm_available_for_operations. dues_check: per-entry funding + invoice link, received/pending totals, awaiting unpaid-invoice list. Desk pulse dues tile: received + awaiting.
- Frontend: Dues.jsx (Received labels, Safe to write check, Floating rent, Paid ahead), DuesCheck.jsx (badges, filter, awaiting list, Open invoice → fin_invoicing reused window).
- Tested: iteration_250/251 + tests/test_fin_funding_status.py (14/14, run -n 0).

## 2026-06 · Statement rent / CM counted in the pay-period week
- Bug: locked monthly statements (old platform) post many paycheck withholdings on one batch date (e.g. 9/26), so a single week got 4 paychecks of Rent/CM (Angelia Glover wk 9/25: $625.51 / $500) and week_loc booked the excess as fake "LOC repaid".
- Fix (`finance_engine/statements.py` statement_paid): when `fin_settings{key: statement_by_pay_period, on: true}`, each rent/cm row counts in its "pay period ending <date>" week (Sat end → prior Friday, never before move-in week), deduped per paycheck #ref across statements, and capped at $175 rent / $125 CM per week (extra rolls to the next week with room). Rows without a pay period stay on posted date. source_check keeps posting-date (by_period=False).
- Preview/apply script: `backend/scripts/stmt_period_preview.py [--apply]`. Applied with user approval: 15 residents changed, weekly LOC lines re-synced, audit entry `statement_by_pay_period_on`.

## 2026-06 · Landlord tick can be unticked
- `passed()` now: no rent collected that week → never "paid to landlord"; a staff tick/untick (fin_landlord_passthrough key=tick, checked bool, soft `cleared`) overrides; else weeks ≤ paid-through date count. Unticking a week with rent adds it back to "Rent · to landlord" owed. Re-ticking a pre-cutoff week clears the override (soft).
- LandlordTick.jsx: pre-Sept-1 weeks no longer locked; "no rent collected" weeks show unticked and locked.

## 2026-06 · Stabilization Roadmap in the Life Pass (Amy Cook case)
- Root cause: 30/60-Day Stabilization Roadmaps were a frozen import from the old platform (intake_flows → re_residents.roadmap.stabilization); the Life Pass never built a task for them, so the only way in was the old 10/12 text link. Test flag (is_test) is NOT checked by PIN sign-in or single-record reads — not the cause, left unchanged.
- New `backend/resident_engine/stabilization.py`: GET /api/lp/portal/resident/roadmap-tasks, POST /api/lp/portal/resident/roadmap-tasks/{stage}/answer (min chars + AI check gpt-6-luna; writes re_residents.roadmap.stabilization[i].questions[j].answer {value, accepted, attempts, ai}, mirrors intake_flows; all accepted → completed + history), POST /api/re/residents/{rid}/roadmap/{stage}/resend (fresh rp_ token, reminder_count+1, resends[], history roadmap_resent; no SMS).
- Life Pass: home banner (home-roadmap-banner) → Program > Homework shows RoadmapTasks.jsx; Homework tile counts roadmaps.
- Staff RoadmapTab: ansText normalizer fixes '[object Object]' (all 52 saved answers were {value,…}); 'Resend roadmap' button per open stage. 'Edit roadmap answers' unchanged (still baseline scores only).
- Tested: iteration_255 (100% backend + frontend).

## 2026-06 · GED Pathway (Life Pass module)
- Per-resident opt-in: re_residents.ged_enabled (super admin toggle "GED Pathway enabled" on the staff GED Pathway card; history logged). Off → tile hidden, portal endpoints 404.
- Backend `resident_engine/ged.py`: ged_progress (launchpad, scores[], lessons{}, milestones{}, ready), ged_lessons (12 AI lessons, gpt-6-luna, generated on demand + background warm). Endpoints /api/lp/portal/resident/ged[/launchpad/{part}|/scores|/lessons/{lid}|/lessons/{lid}/segment|/audio/{key}] and /api/re/residents/{rid}/ged[/enabled|/scores|/milestones/{n}|/ready]. Ready flag requires a 145+ score (409). Voice: OpenAI tts-1-hd "echo" (soft male), cached in object storage nex-engines/ged/.
- Frontend `components/portal/lp/ged/*`: Launchpad (5 question types, TI-30XS-style calculator on exact fractions, charts/main idea), Baseline (bands red/yellow/green, strongest first), Study Roadmap (5 steps), 5+5+5 lesson player with per-segment save + resume. Staff `resident/GedTab.jsx` + card summary.
- Tested: iteration_256 (all flows pass; fixed: server 145+ ready check, bad lesson id 404, future test date 422, Prove double-tap, saved prove score on reopen, Launchpad busy state, local date default).

## 2026-06 · Platform Showcase (SA Controls)
- New SA Controls tab/card "Platform Showcase" (super admin only): launcher (play all / any of 12 segments, Prepare narration) → full-screen portal player (framer-motion visuals: title, statement, engines, flow, stats, checks, docs, split, ledger, chart, grid, phases, phone, network, calendar), synced captions, exit button always visible, Esc/space/arrows (captured so the SA window doesn't close).
- Backend `resident_engine/showcase.py` + `showcase_script.py`: GET /api/sa/showcase (live numbers cached 6h; refreshed on prepare), GET /api/sa/showcase/audio/{seg}/{scene} (OpenAI tts-1-hd "coral", cached in object storage nex-engines/showcase/), POST /api/sa/showcase/prepare (AI-expands each scene once to ~5 min/segment → collection showcase_narration, then records all 78 clips).
- Marcus Webb = model resident from real medians (first-pay lag, median & p75 gross, long-stay length, pillar rate); LOC $300/wk until pay, then rent+CM, remainder 50% LOC / 25% savings / 25% checking (50/50 after LOC clear). Labelled on screen as a model resident.
- Voice samples in frontend/public/showcase-samples/. Production needs one "Prepare narration" click (narration cache is per database).
- Tested: iteration_257 + fixes (Esc propagation, chart gradient id, pause desync, ledger formats, Marcus math reconciles, negative index 404).
- 2026-06 fix: Showcase phase timeline now highlights each phase as the narration speaks it (phaseSpoken() on the caption clock; current phase glows, earlier stay lit).
- 2026-06: Showcase voice picker (Coral, Sage, Alloy, Nova, Shimmer) with previews; choice saved in showcase_settings{key:"voice"}; PUT /api/sa/showcase/voice/{v}, GET /api/sa/showcase/voice-sample/{v}; audio cache keyed per voice; Prepare narration records in the chosen voice.

## 2026-06 · Scheduler "Availability" card
- New `backend/sch_engine/avail_grid.py`: GET /api/sch/availability-grid?view=day|week|month&date= → columns (30-min slots 6am–10pm ET, or days) × people (active residents + active staff). Free = on property (resident active with housing.property_id; staff always) AND no active sch_event (incl. Life Pass work-week shifts, category work) AND not in the past. Cells carry booked[] (work flag).
- Frontend `sch/avail/AvailabilityCard.jsx` + `QuickBook.jsx` (4 fields: resident, staff, date & time ET, session type → POST /api/sch/events 30-min; soft warnings → "Book anyway"). Entry: new card in the compact scheduler deck + "Availability" toggle in the desktop calendar toolbar. Existing cards untouched.
- Tested: iteration_258 + fixes (desktop entry, error messages, warnings, ET timezone, cell width, past slots, inactive staff).

## 2026-06 — Life Pass paycheck fix + Life Pass card
- Life Pass paychecks (/api/lp/portal/resident/financials/paychecks and /v2 recent_paychecks) now exclude status "voided" and archived paychecks.
- New "Life Pass" card in resident admin file (LifePassTab.jsx): phone-frame iframe of the resident's live Life Pass via staff portal session (rs_ token, 4h). Changes stamped as staff-for-resident; logged in re_portal_staff_actions. Session ends on leaving the card.
- card_access: portal-session open/close allowed for cap_00 (resident file) Edit; magic links (portal-token) still restricted.
- Tested: iteration_259 (100%). Redeploy dispatched.

## 2026-06 — Paycheck source of truth (per resident per week)
- finance_engine/pc_truth.py: tiers 1 invoice-backed (source_info.kind=invoice) > 2 self-logged/staff/statement > 3 old portal import (legacy_import/legacy_backfill/legacy.*). Week = Friday of pay-period midpoint. Winner must be verified.
- Losers: archived=True + superseded{auto,by,week,tier,run_id,hidden_rows,hidden_net}; linked fin_transactions (reference_id/paycheck_id/ledger_txn_ids/correction_txn_ids, not penalty bucket) set excluded_from_balance=True, pc_truth_hidden=True. Never deleted.
- Runs platform-wide on every startup (idempotent) + after verify/void/void-posted/statement add. Winner voided → losers restored. Staff "keep" sets supersede_override=keep.
- Review: fin_pc_truth rows (open/reviewed/cleared, gross_gap flag) → Problems Inbox code paycheck_superseded with Fix-it flow (Looks right / Keep). API: GET /api/fin/pc-truth, POST /run (SA), /{cid}/reviewed, /{cid}/keep/{pid}.
- Preview run: 43 weeks resolved (27 belong to archived residents, shown with "(archived)"). Tested iteration_260 (100%).
- Known: legacy imports often have unlinked savings/checking rows (only linked rows can be hidden).

## 2026-06 — Financial Review toggle
- re_residents.financial_review (+_at/_by, history). Staff toggle at top of resident Financial card (FinancialReviewToggle.jsx) → PUT/GET /api/lp/residents/{rid}/financial-review (partners/residents 403).
- While on: every resident-token money endpoint in lifepass_money.py returns 423 with "Your balance is being reviewed by your case manager. Check back soon."; MoneyTab shows ReviewHold. Staff portal sessions (embedded Life Pass card) bypass and show real figures + staff note. Tested iteration_261 (100%).

## 2026-06 — TEA Organization Ledger (cap_fin_19, window fin_org_ledger, SA only)
- finance_engine/org_ledger.py GET /api/fin/org-ledger?month=YYYY-MM. Read-only. Rows = pay week (Friday of invoice period_end) for receivable invoices (submitted/approved/paid, not voided/archived).
- Invoiced by invoice_date; Received = non-reversed invoice payments by received_on/paid_at; Distributed = verified invoice-linked paychecks gross − rent − CM, dated pay_date or pay_period_end (verified_at is migration date). Net/Held = received − distributed.
- Expanding a week lists residents on its invoices (rent, CM, distributed) with Received/Waiting badge (invoice paid or not). Tested iteration_262 (100%).

## 2026-06 — TEA Organization Ledger v2
- Rows = per resident per pay week (invoice rows key inv:{invoice}:{rid}; self-pay rows key pc:{pid} for verified non-invoice paychecks). Archived residents excluded everywhere. Invoiced = line_bill; received = payments prorated by line share.
- Defaults: received invoice + no paycheck → rent 175 / CM 125; self-pay always 175/125 (unless edited); distributed clamped ≥ 0 with "short" flag.
- Self-pay counts in every total (invoiced = received = gross). Landlord summary (follows Month/All-Time): rent owed (received invoices + self-pay) − fin_landlord_escrow debits = outstanding.
- POST /api/fin/org-ledger/adjust {key, rent|case_management, reason}: invoice/self-pay rows with a paycheck → apply_correction on real split (only edited field; checking absorbs); no paycheck → ledger-only (fin_org_ledger_adj). Returning to the default clears the edit.
- Tested iteration_263 + manual fixes for self-pay edits.

## 2026-06 — Public "Watch the Platform"
- Button (components/WatchPlatformButton.jsx) next to "See it live" in the public hero — live "/" renders legacy/components/Hero.jsx (also added to pages/HomePage.jsx hero). Opens ShowcasePlayer full-screen (all 12 segments) with publicShowApi.
- Backend resident_engine/showcase.py build_public: GET /api/public/showcase, GET /api/public/showcase/audio/{seg}/{scene} — no auth; daily frozen snapshot (db.showcase_public, aggregates only + model resident) so narration is recorded once per day (background pre-record on refresh). Uses the SA-selected voice.

## 2026-06 — Per-segment public showcase links
- /watch/:slug (pages/WatchSegmentPage.jsx; slug = segment title slugified) → start screen with Play (browsers need a tap for full-screen + sound) → single segment → end screen (Replay / Next / Close). /watch → /watch/the-platform. '/watch' added to bareRoute list in App.js.
- Slugs: the-platform, resident-engine, finance-engine, pillar-engine, document-engine, partner-engine, scheduler-engine, life-pass, marcus-arrives, the-first-paycheck, growth-week-by-week, independence.

## 2026-06 — Showcase Segment 1 clip + Watch intro
- Segment 1 clip: user's HEVC upload converted to H.264 mp4 + VP9 webm in frontend/public/media/showcase/segment-1-intro.*; ShowcasePlayer CLIPS map adds a {clip} queue item before Segment 1's title card (every time Segment 1 plays, all players). Not skippable (Next/ArrowRight disabled during clip); pause/exit allowed; onEnded → fades to title card. Source errors: only final webm failure skips.
- Watch the Platform intro (button only, `intro` prop): IntroCard (tea-medallion on dark, ~3.8s) + startPad() Web Audio ambient pad (no file) that fades in, then fades out over 1.8s as the clip starts.

## 2026-06 — Showcase music bed
- Real instrumental track generated once with fal.ai Stable Audio 2.5 (Universal Key), 190s soft piano/strings → frontend/public/media/showcase/music-bed.mp3 (loudnorm, fades). Replaced Web Audio tone.
- Intro.jsx createMusic(): looping Audio with RAF volume fades. ShowcasePlayer levels: intro 0.55 (3.4s swell), clip 0 (1.6s fade out), title cards 0.22, narrated scenes 0.08; pause/resume follow player; created in mount effect (StrictMode-safe). Applies to every showcase player.

## 2026-06 — Availability tile on Scheduler Engine board
- cap_sch_04 "Availability" (window sch_availability → SchAvailabilityContent wraps existing AvailabilityCard), migration add_cap_sch_04 inserts before cap_sch_03. card_access: availability-grid readable with cap_sch_01/04; case_manager gets cap_sch_04. Calendar window's Availability tab unchanged. Tested iteration_265 (100%).

## 2026-06 — Availability select & confirm, memo enforcement, clean music
- Availability (Day view): tap row name/blocks to select (gold), tap again to unselect; floating SelectConfirm (portal, bottom-right, sm:bottom-20 above Ally) books each unbroken run as one case_management session between the signed-in user and the row person; 409 warning → "Book anyway"; booked runs drop from selection. Week/Month: tap a day → Day view. Badge = booked 30-min blocks (avail_grid cell.blocks). Tested iteration_266/267.
- Showcase music: replaced Stable Audio bed (static artifacts) with clean ElevenLabs music (fal-ai/elevenlabs/music, Universal Key) → /media/showcase/music-bed-v2.mp3 (peak -3.2 dB, fades). Tested iteration_267.
- Memos (resident_engine/memos.py): resident_seen_at / staff_seen.{uid} / tracked_from (existing memos backfilled as read). GET /api/re/portal/memos/unread (staff session → []), POST /api/re/portal/memos/{mid}/confirm, GET /api/re/memos/unread-count (memos to/from me with newer resident activity). Staff opening a resident's memo board or replying marks read; resident replying confirms.
- Life Pass MemoGate (portal to body, full-screen, no role=dialog because of global dialog max-height CSS) blocks until each unread memo confirmed. Admin UnreadMemoBanner (red, sticky top) = partner unread + resident memos to me; links open par_memos / re_memos (ReMemosContent accepts payload.residentId).
