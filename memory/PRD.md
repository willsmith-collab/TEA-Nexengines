# PRD — The Exchange Alliance (formerly NEX / NexEngines)
> Newer work: see CHANGELOG.md (implemented, dated) and ROADMAP.md (backlog). Latest: Partner Memos (2026-06). 2026-06: Multi-recipient memo compose — checkbox list of partners + staff (search, All partners/All staff), POST /api/par/memos/bulk creates one individual memo per recipient (attachments cloned per memo). Tested iteration_268. 2026-06: Finance Report Paychecks — resident status strip (On list/Active/Archived + No file when present; distinct-resident counts following current period/filters; "Showing X of Y rows"), row chips (Active/Archived/No file; non-active statuses = Archived), totals ignore status filter. Read-only batched lookup `resident_status` on /api/fin/flow/category/paychecks. Super admin only. Tested iterations 269-270.
2026-06 (not deployed yet — user asked to deploy everything together later):
- Memo upgrades: letter-style auto-growing staff reply (Hi <first>, … Warmly, name/title), AI "Draft reply" (Claude Sonnet 5.5, perm memo_ai_draft) with guardrails, crisis block (resident-authored text), [STAFF: confirm] send block, audit rows in sys_console_audit; "Also text the resident" disabled with reason. resident_engine/memo_draft.py, MemoReply.jsx. iter 271.
- Resident file intake details (SA only): resident_engine/profile_details.py GET/PUT /api/re/residents/{rid}/details; writes back to intake v2 sections / legacy answers / resident phone+phase. IntakeDetails.jsx. iter 272.
- Set login & PIN: backend/login_pin.py POST /api/accounts/login-pin (staff/partner/resident), perm set_login_pin, console Users tabs + Profile row (LoginPin.jsx, LoginPinRow.jsx), window event accounts:login-pin-changed. Resident PIN keeps existing encrypted pin_enc copy (readable via view_resident_pin). iter 273-274.
- Assign to partner from resident file (Profile card 'Partners' row, PartnersRow.jsx): /api/par/resident-partners/{rid} GET/POST, /{aid}/end — reuses assignments._create/_end_fields; perm assign_partners; archived/exited blocked. iter 275. Not deployed yet.
- Archived leftover TEST_LoginPin residents (4) via archive endpoint (reason lost_contact).
- Staff Remove (DELETE /api/console/users/{uid}) now also clears case_manager + case_manager_id on residents they managed (match by id or email, case-insensitive), adds resident history 'case_manager_cleared', audit notes count. Past records keep names. Not deployed yet.
- Contract Vendors (2026-10, NOT deployed): backend/vendor_portal.py (/api/cv/admin/* perm manage_contract_vendors; /api/cv/portal/* cv_ token; collections cv_vendors, cv_sessions, cv_hours, cv_invoices). Sign-in via shared /api/auth/sign-in (group contract_vendor, phone branch). Set login & PIN kind contract_vendor (login_pin.apply_for/login_taken). Doc Engine audience contract_vendor ("Contract Vendor agreements"), /api/docs/vendor* signing. First sign-in onboarding creates fin_vendors (type labor, contract_vendor_id). Vendor memos live in re_memos (from_kind vendor, vendor{}), count as unread for residents; resident replies text the vendor. SMS invite redacts PIN in sms audit preview (sms_engine.send redact=). Frontend: /vendor/login, /vendor, console tab 'Contract Vendors', /admin/contract-vendors (System Console card). iter 276.
- Resident welcome on public homepage (2026-10, NOT deployed): "/" renders legacy/pages/Landing.jsx (LegacySite), not pages/HomePage.jsx. Added ResidentWelcomeButton (components/ResidentWelcomeButton.jsx → ProspectWelcome site mode) next to Watch the Platform in legacy/components/Hero.jsx, and legacy/components/WelcomeVideoSection.jsx after the hero. Public endpoints GET /api/prospect-welcome/site + /site/audio/{i} (no login, nothing recorded). Questionnaire WelcomeBar untouched.

## Original Problem Statement
Evolve the "NEX — Custom Business Engines" product into a fully customizable "Dynamic Engine" CRM. Convert the first VEROOGLE build into a reusable demo-template engine, launch "The Exchange Alliance" demo from scratch using that template system, build an automated ElevenLabs voice tour for the Exchange Alliance, and build out the internal Admin OS (NexOS) with dynamic capability grids, quick-action popups, document vaults, and a message center.

## Current Direction (Feb 2026)
The platform has been fully rebranded from **NEX / NexEngines** to **The Exchange Alliance (TEA)**. The Veroogle demo and all its specific components have been retired. Exchange Alliance is now the only client demo template and the master platform brand.

## Latest Session (Feb 12, 2026) — Rebrand & Veroogle Removal
- Deleted every Veroogle-specific file from the frontend (`VerooglePage.jsx`, Phase 1-6 cards, intro/outro cinematic components, Veroogle tour script, Veroogle icons, scoring utils) and backend (`veroogle_seed.json`, 5 veroogle test files).
- Removed Veroogle references from shared files: `ClientDemoPage.jsx`, `demoBrand.jsx`, `DemoDirectoryManagerPage.jsx`, `DemoTemplateSettings.jsx`, `TemplateDemoCreator.jsx`, `index.css`; renamed every `veroogle-*` data-testid to `demo-*` in the shared tour / intro components; stripped the Veroogle-only tour-action table from `TourActionRunner.jsx`.
- In `backend/server.py`: removed `_VEROOGLE_SAMPLE_AUDIT`, `_ensure_veroogle_audit_linked`, `TEMPLATE_KEY`, `_VEROOGLE_TOUR_LINES`, `_VEROOGLE_DEFAULT_CARDS`, `_default_card_docs`, `_migrate_template_collections`, the Veroogle seed loader, and the legacy voice-settings collection. The generic `/api/demos/{slug}/*` endpoints are untouched; `EXCHANGE_KEY` and `_EXCHANGE_TOUR_LINES` remain the master template.
- Collection rename: `veroogle_tour_settings` → `demo_tour_settings`. Env var rename: `ELEVENLABS_VEROOGLE_VOICE_ID` → `ELEVENLABS_VOICE_ID`.
- Rebranded every user-facing string across the stack from NEX / NexEngines / Nexengines → **The Exchange Alliance**: email templates, subjects, signatures, password-reset copy, Stripe checkout product name, sandbox share emails, SMS alerts, finance expense emails, CRM broadcast links, admin-user placeholders, Footer, NexWordmark, NexEnginesCoreLayout, NdsHeader, Hero copy, demo page copy, login/forgot-password placeholders, privacy page, public response pages, nex_os header.
- Env rewrite: `SENDER_EMAIL`, `OWNER_EMAIL`, `ADMIN_EMAIL`, `ADMIN_ALERT_EMAILS`, `CAL_COM_URL`, `SMS_SENDER_LABEL`, `REACT_APP_CAL_COM_URL` all moved to the `theexchangealliance.org` domain. Seeded admin `r.hatch@nexengines.com` → `r.hatch@theexchangealliance.org`; owner `william@nexengines.com` → `william@theexchangealliance.org`. Legacy fallback origin `https://nexengines.com` → `https://theexchangealliance.org`.
- `public/index.html` meta tags, `og:*`, `twitter:*`, canonical, title; `sitemap.xml` and `robots.txt` — all updated to the TEA domain.
- Generated placeholder TEA-branded logo assets at `public/tea-logo.png`, `tea-mark.png`, `tea-favicon.png`, `tea-qr.png`, `apple-touch-icon.png`, `favicon.ico`, plus the `/public/logo/` folder. Legacy `nex-*.png` filenames kept pointing at the same TEA artwork so no stale asset references crash.
- MongoDB cleanup: dropped `veroogle_tour_settings`, `veroogle_tour_lines`, `veroogle_tour_cards`; deleted the `veroogle` row in `demo_directory`; migrated any lingering `template: "veroogle"` rows to `template: "exchange"`.
- Exchange Alliance demo (`/demo/exchange-alliance/preview`) and all `components/clientDemo/exchange/*` files were **not touched** per instruction.

## Backlog / Next Up
- Fix large MP4 video buffering on marketing pages (recurring P1 — needs transcoding/faststart).
- Wire greyed-out "SOON" capability cards to their target `/admin/*` routes once modules exist.
- Sync "Custom Picks" to backend (`nex_user_prefs`) instead of localStorage.
- Replace sample stats on Beat 07, Churches, Commerce cards with real client numbers.
- Content CMS for marketing pages (Homepage, Pricing, Engines, Footer, Emails editable at `/admin/content`).
- Credibility pack: client logos on TrustBar, testimonials with headshots, live stat counters.
- Plaid production activation once secret provided.
- Real ACH payments via Increase or Dwolla on "Pay Bill".
- Server-side video transcoding + multi-resolution renditions.
- Data extraction from uploaded docs (python-docx, openpyxl).
- Valid Resend API key required for real email dispatch.

## Known Health
- Backend running on supervisor, hot-reload clean after refactor.
- Frontend compiles after Veroogle deletions.
- Legacy Veroogle test files remain in `/app/backend/tests/` — not deleted this round because the user only listed five explicit test files; CI should prune the rest if desired.
- Shared tour/intro files preserved for forward reuse; only Veroogle text + data-testid prefixes were removed.

## 2026-06 Update (fork)
- Campus Resident: 424 now returns structured detail {code,message,egress_ip,technical}; window shows clean "Live link unavailable" notice + Retry + collapsible technical details; badge shows "hoh2life · offline".
- Atlas still blocks pod IP 35.184.53.215 after user added it. Host is Emergent-managed `customer-apps.zxojs3` cluster, so the user's own Atlas allowlist may not apply. Options: deploy TEA (prod network) or add a read-only token-protected export API to hoh2life.
- Video buffering FIXED: intro (73MB) and flow demo (108MB) MP4s had moov atom at end. Transcoded to 720p H.264 +faststart → /frontend/public/media/tea-intro.mp4 (13.8MB), flow-demo.mp4 (9.3MB). Demo player preload=metadata.
- Resident roster now reads via hoh2life export API when HOH2_API_URL + HOH2_API_TOKEN set (X-Export-Token header, GET {url}/api/export/residents). Snippet for hoh2life job: /app/memory/hoh2life_export_snippet.py (EXPORT_TOKEN must match HOH2_API_TOKEN). Currently 404 until user adds snippet to hoh2life and redeploys. Direct Mongo path kept as fallback when API vars unset.
- LIVE: hoh2life prod export API deployed; TEA Campus Resident shows 119 residents (37 active, 82 archived) via https://hoh2life.com/api/export/residents. _project maps preferred_name, current_phase, housing{property,room,bed}.
- Campus Resident roster: Active(default)/Inactive/All chips with counts + sort (Name A–Z/Z–A, newest/oldest intake, status); choices saved in localStorage (tea_residents_view, tea_residents_sort).
- Resident Intake card (cap_16, user renamed from Timeline Audit Trail) → modal_kind resident_intake → ResidentIntakeContent.jsx: renders hoh2life form (GET /api/admin/residents/intake-form proxy → hoh2life GET /api/export/intake-form, EXPORT token) as steps, required validation, submit via POST /api/admin/residents/intake → hoh2life POST /api/intake/residents (HOH2_INTAKE_TOKEN, create-only). Success → opens Campus Resident. Brief for hoh2life job: /app/memory/hoh2life_intake_brief.md. PENDING: hoh2life must build both endpoints (currently 404). UI verified with simulated form.
- PENDING: hoh2life full DB import (186 colls / 130,460 docs claimed). Zip never arrived. Importer ready: `python backend/scripts/import_hoh2life.py <zip path|URL> hoh2life` → separate `hoh2life` DB (TEA DB untouched), supports .bson/.bson.gz/.json, prints counts. After import set HOH2_LOCAL_DB=hoh2life in backend/.env + restart → Campus Resident reads local snapshot (user approved). Check residents field names/deleted flag after import.
- DONE 2026-10-12: hoh2life PRODUCTION export imported into separate local DB `hoh2life` (186 colls / 130,460 docs, every count matches MANIFEST). TEA DB (test_database, 46 colls) untouched. HOH2_LOCAL_DB=hoh2life → Campus Resident reads the snapshot (excludes deleted_at != null → 119 residents; housing from housing_assignment.assigned_property_id). Badge "hoh2life · snapshot". Resident Intake still targets live hoh2life API.
- Resident Intake now built from imported snapshot (backend/intake_local.py, active when HOH2_LOCAL_DB set): 4 steps Identity (name + mirrored custom fields) → Program & Housing (intake date, phase, property→room→free-bed picker) → Intake Questions (remaining active custom_fields with real options) → Big Four. Saves to hoh2life.residents (intake_source "tea"), claims bed atomically in properties (409 if taken), PHI fields (substance, suicidality, medication, mental health, SSN) Fernet-encrypted "phi:" with HOH2_PHI_KEY (TEA key; hoh2life can't decrypt with its own key). Roster shows real property_name.

## 2026-10-13 · Resident Engine (clean 7-collection architecture) — DONE, tested (iteration_58: 100% BE/FE)
- Collections in TEA DB: re_residents, re_intake, re_case_notes, re_check_ins, re_phase_history, re_documents, re_properties.
- Backend package backend/resident_engine/ (one router per collection, 29 endpoints under /api/re/*). Old backend/residents.py + intake_local.py and /api/admin/residents* REMOVED.
- Migration: `cd backend && python3 resident_engine/migrate.py` (wipes + rebuilds re_* from local `hoh2life` snapshot DB). Migrated: 36 active residents, 36 intakes (schema hoh2life-import, approved), 102 case notes (resident_memos), 1,492 check-ins (488 room_ready + 1,004 schedule), 36 phase_history, 233 signed PDFs → object storage, 6 properties. Archived vault versions skipped. Bed occupancy derived from re_residents.housing (no dual write).
- SSN encrypted in government_ids.ssn (HOH2_PHI_KEY); API returns ssn_last4 only. Sensitive intake answers encrypted; migrated hoh2life "phi:" values are under hoh2life's key (show as "encrypted").
- Frontend: Campus Resident window = Resident List + Resident Detail (Profile/Notes/Check-ins/Phase/Documents tabs) in components/nds/windows/resident/*. Resident Intake card → /api/re/intake/schema + /submit.
- Regression tests: backend/tests/test_resident_engine.py.
- Backlog: Google Sheets export hook for re_case_notes (user to supply sheet + service account); doc delete leaves storage blob (no hard delete in Emergent storage); Pillar Engine phase configuration.

## 2026-10-13 · Pillar Engine (STS DACE mirror) — DONE, tested (iteration_59: 21/21 BE, FE 100%)
- New re_ collections: re_pillars (4 seeded, upsert on startup), re_prompt_templates (TEMPLATE_v1, body in resident_engine/prompt_template_v1.txt), re_question_nodes (cache-first, SHA-256 key template|pillar|week|profile_slice; slice = {pace_status}), re_llm_budget (per-month counters + {month:"config", monthly_fresh_cap} default 500, 429 at cap), re_pillar_assignments, re_homework_tasks, re_participant_state, re_portal_tokens (sha256 hashed, valid until revoked).
- Startup order (resident_engine.startup): seed_pillars → seed_templates → ensure_indexes.
- Gemini 2.5 Flash via emergentintegrations LlmChat + EMERGENT_LLM_KEY (pillar_llm.py).
- 198 hoh2life nodes imported via `python3 resident_engine/migrate_nodes.py` (keyed pace ON_TRACK → 52 keys). BEHIND-pace residents generate fresh nodes (then cached).
- Verify → finance.post_case_session_payout: $75 homework_verified (31.25 resident / 43.75 TEA) + $15 kickback into case_session_payouts; GET /api/finance/case-session-payouts.
- Phase auto-advance: all 4 pillars staff_assessed for a week → next phase (once per week, capped at III), reason pillar_completion.
- UI: Resident Detail "Pillars" tab; public portal /portal/resident?token= (bareRoute in App.js); System menu → Pillar Health (/admin/pillar-health, SA only) with AI budget + cap editor. Pillar Engine card KPIs live (nex_os._pillar_kpis).
- Tests: backend/tests/test_pillar_engine.py.
- NOTE to confirm with user: as specified, phase advances every time a full week completes (week 1 done → Phase II, week 2 → Phase III). Pillar Engine phase rules may need a weeks-per-phase threshold.
- 2026-10-13: Pillar UI moved out of Resident Detail (Pillars tab removed). When the "Pillar Engine" vertical pill is selected, NexEnginesCoreLayout shows PillarBoard (components/nds/PillarBoard.jsx) under Tier 1 KPIs: 4 pillar cards (icon, name, subtitle, counts total/pending/submitted/assessed, tabs Assigned · Review · Not assigned with resident rows). Row click opens floating window `pillar_resident` → PillarResidentPanel (resident-scoped: progress, current homework, new assignment preselected to pillar, portal link, history filterable by pillar, staff verify). Backend GET /api/re/pillar-board. Portal unchanged.
- 2026-10-13: Pillar Engine rebuilt to the Universal Engine Card Standard (see memory/ENGINE_CARD_STANDARD.md). Pillar Engine vertical pill REMOVED (nex_os default schema + boot migration strips stored pillar_engine vertical); capability card cap_26 "Pillar Engine" (modal_kind pillar_engine, icon layers) with live tile metric "N OPEN · N REVIEW". Window kind pillar_engine (900x760) → PillarEngineContent (4 pillar cards from /re/pillars + /re/pillar-assignments; assign picker) → in-place PillarResidentDetail (tabs assignments/homework/progress) in windows/pillar/. lib/pillarApi.js. Removed PillarBoard, PillarResidentPanel, /re/pillar-board, nex_os _pillar_kpis. floatingWindows clamps new windows inside the viewport.

## 2026-06 — Pillar Engine restored as standalone vertical
- `pillar_engine` vertical tab is back (after Resident Engine), and it shows ONLY 4 tiles: cap_p1..cap_p4 (modal_kinds pillar_1_inner / pillar_2_vocation / pillar_3_spirit / pillar_4_daily). Caps carry `vertical: "pillar_engine"`, and `_caps_for` filters on it.
- cap_26 (single Pillar Engine card) removed from all verticals. Live pillar KPIs restored for the pillar_engine vertical.
- Frontend: Pillar{1..4}*Content.jsx wrap pillar/SinglePillarContent.jsx; registered in KIND_MAP + DEFAULT_SIZE (640x720).
- No pillar logic, endpoints or collections were changed. Campus Resident is unchanged. Tested in iteration_60.
- 2026-06: Each pillar window now has a collapsible "Residents" panel (pillar/PillarResidentDropdown.jsx). It lists active residents with a search box, status filter chips, and a chip showing their latest assignment for that pillar: Not Started (grey), Pending (yellow), Submitted (blue), Assessed (green). Clicking a row opens the resident detail. UI only; the join happens in the browser.
- 2026-06: Every capability now carries a `vertical_id` (resident_engine: cap_00, cap_16 | pillar_engine: cap_p1-p4 | finance_engine: cap_04/05/17/18/19/25 | partner_engine: cap_01/02/03/06/13/15/20 | the rest: all_engines). `_caps_for` returns everything for all_engines and filters by `vertical_id` for every other vertical. Boot migration force-syncs `vertical_id`. Note: William's saved board layout (`nex_user_layouts`) hides 24 cards, so only the visible ones render for him.

## 2026-06 — Finance Engine · Card 1: Resident Ledger & Balances
- Migration (`finance_engine/migrate.py`, runs on boot and is idempotent): finance_transactions→fin_bank_transactions (Plaid feed), finance_expenses→fin_expenses, finance_reserve_movements→fin_reserve_movements, finance_distributions→fin_distributions. finance.py and the server.py indexes are repointed.
- `backend/finance_engine/` (common, migrate, transactions) is mounted via `build_finance_engine` at /api/fin/*. `fin_transactions` is append-only, and balances are folded per bucket (checking, savings, loan, escrow, program_fee, payout). Corrections are super_admin only. Every row carries engine_recommendation "Finance Engine", feeding the finance vertical KPIs (`_fin_kpis`) and the live feed.
- Endpoints: GET /fin/residents?status=, GET /fin/residents/{rid}/ledger, GET /fin/residents/{rid}/balances, GET|POST /fin/transactions.
- UI: cap_fin_01 → fin_ledger window (FinLedgerContent → finance/FinLedgerDetail with LedgerTab and BalancesTab), using lib/financeApi.js (tea_finance_* keys).
- The 6 legacy finance caps are repointed to the modal_kinds fin_distributions / fin_invoicing / fin_stripe_payments / fin_bank_ledger / fin_forecast / fin_credit_billing. Their windows aren't built yet; WindowLayer falls back to the Open Module deep-link.
- Tested in iteration_61 (35/35 backend tests plus the UI). Test rows were purged.
- NEXT: Finance cards 2+ (transaction-posting cards), then Finance Reports & Recap last.

## 2026-06 — Finance foundation: taxonomy and schema (no new cards)
- common.py now has 16 types (deposit … recoupment) and 9 buckets (adds penalty, payroll, overhead). Rows also carry reason, original_txn_id, void_of, and voided (default false).
- Voiding: a correction or adjustment row with void_of reverses the original row. The original only gets the label voided:true plus voided_by_txn. Every row still counts in the balance math, so the ledger stays purely append-only.
- Rules: corrections are super_admin only and need a reason plus original_txn_id. Adjustments need a reason.
- `derive_balances(resident_id, db)` is the ONLY balance function, used by the ledger, balances and residents endpoints.
- Indexes: (resident_id, created_at desc), (resident_id, bucket, created_at desc), (type, created_at desc), (reference_type, reference_id).
- POLICY comment: no PDF or image bytes in fin_* collections, only file_url.
- Plaid removed: PlaidGate, the /finance/plaid/* routes, plaid-python and react-plaid-link, the PLAID_* env keys, and the plaid_items collection (dropped by the startup migration). The Plaid buttons are gone from the finance Overview and Transactions pages. cap_17 is now "Bank Ledger" (fin_bank_ledger, finance_engine) as a tile only.
- Smoke test backend/tests/test_fin_derive_balances.py passes and cleans up after itself.
- NEXT: Round 2 — Paycheck Intake & Savings.

## 2026-06 — Finance Engine Round 2: Paycheck Intake + Savings & Withdrawals
- `finance_engine/paychecks.py` handles fin_paychecks. Verify posts one credit row per non-zero split: rent→escrow, case_management→program_fee, savings, checking. Type is paycheck_split, or outside_income for outside income. Tithe is recorded only and never posts a ledger row.
- `finance_engine/savings.py` handles fin_savings_requests. Approve debits savings only down to $0.00; any shortfall posts as loan_taken (loan bucket, debit). A transfer also posts a checking credit (type transfer) for the full amount. Deny needs review notes. Void is super_admin only and works on pending requests only. Neither deny nor void posts anything.
- common.post_row is the single insert path into fin_transactions (balance_after comes from derive_balances).
- UI: cap_fin_02 → FinPaycheckContent (tabs paychecks / split / outside_income). cap_fin_03 → FinSavingsContent (tabs balance / requests). Shared pieces live in finance/parts.jsx (FinRoster, DetailShell, Chip, useLoad).
- Staff enter submissions on residents' behalf; resident portal submission comes later.
- iteration_62: 24/24 backend tests passed plus the UI. All test data purged.
- NEXT: Round 3 — Penalties.

## 2026-06 — Finance Engine Round 3: Penalties
- `finance_engine/penalties.py` handles fin_penalties.
  - Issue posts penalty/penalty/debit.
  - Waive (staff, notes required) and void (super_admin, notes required) post a correction credit with void_of = the original row; the original gets voided:true.
  - Pay (staff) posts payment/penalty/credit.
  - Only issued penalties can be acted on. /summary is super_admin only.
- UI: cap_fin_04 → FinPenaltiesContent (roster chips: N open, plus $ owed = max(-penalty balance, 0), red when > 0) → finance/FinPenaltiesDetail with a penalties tab (issue form, Pay / Waive / Void with notes) and a history tab (penalty-bucket audit trail).
- iteration_63: 23/23 backend tests passed plus the UI. Test data and the test staff user were purged.
- NEXT: Round 4 — Landlord Invoicing.
- 2026-06 BUGFIX: The "cards disappeared" report was caused by the category filter chip saved in localStorage (`nex_os_cap_filter_v1`, e.g. "system"). Once each engine tab had only its own cards, that saved filter left tabs blank. CapabilityRoadmap now resets the filter to All when you switch engine tabs, and falls back to All when the saved filter matches 0 cards. Confirmed fixed by the user.

## 2026-06 — Finance Engine Round 4: Landlord & Labor Invoicing
- `finance_engine/vendors.py` (fin_vendors) and `finance_engine/invoices.py` (fin_invoices + fin_invoice_lines). `pay_friday()` in common.py is the only Friday-snapping rule. `require_super()` helper added.
- Flow: draft → submitted (staff) → approved (super) → paid (super). Partial payments keep the invoice approved until the balance is $0. Void (super, reason required) reverses every payment with correction rows.
- Payment ledger rows are org-level (resident_id null) when no residents are linked; otherwise split evenly per linked resident, in the dominant line bucket.
- Documents upload to object storage via POST /fin/invoices/{id}/document; only document_url is stored.
- Legacy cap_05 "Automated Invoicing" removed; cap_fin_05 "Landlord Invoicing" (fin_invoicing) replaces it. /fin/transactions now also filters by reference_type and reference_id.
- UI: FinInvoicingContent with Invoices/Vendors views → finance/FinInvoiceDetail (details / lines / history) and FinVendorDetail (profile / invoices).
- iteration_64: 33/33 backend tests passed plus the UI, including the verified category-filter bug fix. All test data purged.
- NEXT: Round 5.

## 2026-06 — Finance Engine Round 5: Session Payouts, Rent Roll, Program Fees
- `session_payouts.py` (fin_session_payouts): draft → approved → paid, or voided. Pay posts an org-level disbursement / payroll debit with staff_id on the row (reference_type session_payout); void reverses it.
- `obligations.py` is a shared factory used by `rent_roll.py` (payment / escrow, reference_type rent_roll) and `program_fees.py` (fee / program_fee, reference_type program_fee, plus fee_type).
  - Generate (SA) is idempotent. PATCH /amount works only before any payment.
  - Payments go through POST /{id}/payments. amount_paid and balance_due are derived from fin_transactions.
  - Overdue sweeps automatically on load (history actor "system").
  - Waive posts an org-level overhead adjustment debit. Void reverses payments and any waive.
- Every record keeps a history array. docs.py handles object-storage documents for all three collections.
- common.post_row now accepts **extra fields; added reverse_row, history_entry and require_note.
- UI: FinSessionPayoutsContent and FinRentRollContent / FinProgramFeesContent (shared finance/ObligationContent, ObligationDetail, ObligationActions; recordParts has DocAttach, HistoryList, RefLedger, InlineAction). Summary chips are blue for payouts, red for rent overdue, orange for open fees.
- Tests: backend/tests/test_finance_engine_r5.py (11, self-cleaning) plus iteration_65 UI, all green. Test data purged.
- NEXT: Round 6 / Finance Reports & Recap card (after all posting cards).

## 2026-06 — Finance Engine Round 6: Staff Expenses, Director Credits, Fund Requests, Payroll
- `finance_engine/workflow.py` is a generic status-workflow router factory. It provides transitions with SA gates, required notes, extra fields, ledger posts, and a void that reverses all rows; history arrays; owner scoping; SA-only collections; document upload; and summaries. common.reverse_row now handles both directions.
- Modules:
  - staff_expenses.py: overhead disbursement with staff_id; receipt_url.
  - director_credits.py: adjustment credit to the resident bucket; case_management → program_fee.
  - fund_requests.py: org-level overhead disbursement with resident_ref; approve takes an optional amount.
  - payroll.py: pay_date defaults from pay_friday; PATCH edits lines and pay date while in draft; pay posts one payroll debit per line.
- UI: finance/WorkflowContent + WorkflowParts (config-driven form, actions, detail with details / history / ledger tabs), PayrollLines editor, and 4 thin Fin*Content configs. cap_fin_09..12.
- Tests: backend/tests/test_finance_engine_r6.py (6, self-cleaning) plus iteration_66 UI, all green. All fin data and test users purged.
- NEXT: Finance Reports & Recap card (now that all posting cards are built).


## 2026-06 — Finance Engine Round 7: Clearinghouse + Agency Distributions
- agency_distributions.py (cap_fin_14, SA-only): pending → processed → voided. Process posts an org-level overhead row: inbound = deposit/credit, outbound = disbursement/debit. Each row carries flow, resident_ref (resident balances untouched) and effective_date = distribution_date. Void reverses via a correction.
- clearinghouse.py (cap_fin_13, SA-only): open ⇄ flagged → reconciled, or voided. total_expected = sum of line expected amounts. A ref line's received amount = abs(net) of ledger rows for that reference inside the period (by effective_date, else created_at), with corrections netted by void_of. Manual lines keep the amount entered. Reconcile needs ≥1 line and zero variance. Flag (from open only) and void (from open/flagged) both need a reason. Reconciled and voided periods are read-only (409). PATCH edits lines while open or flagged. GET /{id}/candidates lists processed agency distributions in the period that aren't linked yet.
- workflow.py: added an `enrich` hook (live re-derivation for open/flagged periods). _names only maps staff on lines that have a staff_id.
- UI: FinClearinghouseContent + finance/ClearinghouseLines (line editor, Add from ledger, red/green variance), FinAgencyDistributionsContent. Summary chip tone can be a function; SUMMARY_TONE now has grey.
- Tests: backend/tests/test_finance_engine_r7.py (17, self-cleaning) plus iteration_67 UI (30/30), all green. Test data purged.
- NEXT: Finance Reports & Recap card.

## 2026-06 — Finance Engine Round 8 (final): Reports, Recap, Manual Bank Ledger
- reports.py (cap_fin_15, SA-only, no writes): GET /api/fin/reports/{name}?date_from&date_to[&resident_id] and /{name}/csv. All 9 reports return {columns, rows(_subtotal/_tone), totals}:
  - period_summary
  - resident_ledger: opening/closing balances plus a running bucket balance; resident_ref rows show as "org (ref)"
  - staff_payroll: payroll runs overlapping the range plus session payouts by session_date, non-voided, subtotaled per staff
  - penalties: issued shown as "open"
  - invoice_aging: submitted/approved, as of today, >30 days in red
  - rent_roll / program_fees: overlapping periods, balances derived from the ledger
  - agency_distributions: non-voided, grouped by agency × direction
  - clearinghouse: all periods, flagged rows in red
- Ledger reports filter on created_at.
- recap.py (cap_fin_16): GET /api/fin/recap returns:
  - balances per bucket, org-level and all rows
  - weekly 30-day trend (Mon-start weeks, clipped)
  - 7 open items, each with a window kind for quick links
  - the last 20 transactions
- bank_ledger.py (cap_fin_17, fin_bank_ledger): built on the workflow router; never posts to fin_transactions. Flow: unreconciled → reconciled (read-only, doc upload locked), or voided (soft delete with a reason, unreconciled only). PATCH edits while unreconciled. The summary excludes voided entries.
- workflow.py gained a doc_locked param. Legacy cap_17 "Bank Ledger" retired, along with its Plaid migration shim.
- UI: FinReportsContent + finance/ReportTable (date range, 9 tabs, CSV download; prefs under tea_finance_reports_*), FinRecapContent (recharts bar chart; open items open their windows), FinBankLedgerContent (edit form). WorkflowContent has cfg.noLedger / cfg.docLocked.
- Tests: backend/tests/test_finance_engine_r8.py (16, seeds 2031-dated rows, self-cleaning) plus iteration_68 UI, all green. Test data purged, including R4 residue.
- Known: test_finance_engine_r4.py leaves invoices/vendors/lines behind (no cleanup; its class-based tests are split across xdist workers, so a module fixture races). r5 and r6 race on the first resident's program_fee balance when run in parallel; each passes on its own.
- Finance Engine COMPLETE: 17 cards (cap_fin_01..17).

## 2026-06 — Partner Engine (standalone vertical; cap_par_01..05)
- The Partner Engine tab now holds only cap_par_01..05. The 7 legacy cards (cap_01, 02, 03, 06, 13, 15, 20) moved to All Engines.
- backend/partner_engine:
  - common: PERMISSIONS dict (extensible) + TYPE_DEFAULTS; effective_permissions (a par_permissions override beats the type default).
  - auth: partner-only JWT type "partner_access" that staff endpoints reject. Login, invite check and set-password live at /api/par/auth/*. Invite tokens are sha256-hashed, single use, expire after 72h, and resending supersedes the old one. Lockout after 5 failures per email.
  - partners: invite returns invite_url + email_sent.
  - assignments: mentor/caseworker → a resident; ambassador → program-wide only.
  - referrals: review/accept/decline/withdraw, plus convert → resident_engine.create_resident with contact {phone,email} and referral_id.
  - sponsorships: complete/cancel; doc upload to object storage.
  - stats: aggregate only.
  - portal: /api/par/portal/*. Every route is permission-gated, and resident routes are scoped to active assignments unless access_all_residents.
- finance_engine/workflow.py is now generic: collection, hidden, engine, tag; partner_id filter; create returns enriched names. docs.attach/download accept a collection override.
- UI:
  - Par{Directory,Assignments,Referrals,Sponsorships,ProgramStats}Content reuse WorkflowContent, which gained cfg.client, pref, extraTabs, tabLabels and noDocs, plus partner form fields.
  - partner/PartnerTabs (InviteBox, Assignments tab, Permissions tab with Switch toggles + reset).
  - Portal pages /partner/login, /partner/set-password, /partner (components/partner/*). App.js bareRoute includes /partner.
  - lib/partnerApi (parApi uses the staff token; portalApi uses tea_partner_token; prefs under tea_partner_*).
- Tests: backend/tests/test_partner_engine.py (21, self-cleaning) plus iteration_69 UI, all green. Test data purged. /app/auth_testing.md documents partner auth.
- Backlog: send invite emails for real once Resend is fixed; partner password reset ("forgot password") flow; partner-visible case notes if needed.

## 2026-06 — Card Placement (Move to Engine / System Console) — DONE
- SA-only (`role == super_admin`) "Move to…" button on each card in Arrange mode → picker of all engine tabs + System Console.
- System Console now lists built-in links (`sys_*` ids, defined in `frontend/src/lib/placement.jsx`) + any cards moved there; SA gets Move-to-Engine and Delete (AlertDialog confirm) per row.
- Placement stored globally in `nex_card_configs` (`vertical_id`, `placed_at`, `placed_by`; soft delete `deleted_at`, `deleted_by`). Endpoints: `PUT/DELETE /api/admin/ops/placement/{cap_id}` (ops_forms.py).
- Moved cards go to the bottom of the destination (placed_at newer than user's layout `updated_at`). All Engines = aggregate of every engine card (excludes console + deleted).
- Verified by manual Playwright click-through of all 4 actions; test data restored afterwards.

## 2026-06 — Document Engine (Round 1) — DONE
- New vertical `document_engine` (nex_os SCHEMA_VERSION 8) with cards cap_doc_01..05 (doc_template_library, doc_generator, doc_assignments, doc_signatures, doc_vault).
- Backend package `/app/backend/doc_engine/` (/api/doc/*): templates + SA-extensible types (doc_config), AI drafts via Claude `claude-sonnet-5-5` (Emergent key) with TEA org identity/program rules, PMC edit/finalize → reportlab PDF → object storage (path in pdf_url), SA void w/ reason, assignments (resident/partner/staff/public) with 72h `ds_` tokens (reusable until signed/acknowledged), SA refresh/void/copy link, typed-name e-signature (Great Vibes script, static/fonts) → signed PDF w/ signature page, vault + stats. History arrays on every record.
- PMC = `pmc` in users.staff_permissions (added to STAFF_PERMS; William flagged; SA implicitly PMC). Heather/Andrew to be invited later via Users & Roles.
- Recipient UIs: public `/doc/sign?token=`, staff "My Documents" tab in Assignments card, partner portal "Documents" section, resident portal "Your documents".
- Tests: `/app/backend/tests/test_doc_engine.py` (10/10, self-cleaning); frontend iteration_72 100%.
- Note: public signer cannot re-download the signed PDF after signing (token closes). Backlog: email signed copy to signer.

## 2026-06 — Document Engine Round 2 — DONE
- Signed-copy email: after adoption, background task emails the signed PDF as an attachment (Resend `attachments`, base64); result stored on assignment `signed_copy_email_status`.
- 24h reminders: `.emergent/crons.yml` hourly `doc-sign-reminders` → `POST /api/cron/doc-reminders` (Bearer WEBHOOK_CRON_SECRET, idempotent by run id in doc_config). Emails once per link (`reminder_sent_at`, reset on refresh). Email only.
- Starter templates seeded idempotently by `seed_key`: Resident Program Agreement, Partner MOU, Resident Reference Letter (all reference $300 = $175 + $125 fee and $500 cap).
- PMC leads Heather + Andrew created as staff with `pmc` (placeholder emails, temp passwords in test_credentials.md). `/auth/me` now returns `staff_permissions` + `title`.
- KNOWN: RESEND_API_KEY in backend/.env is rejected ("API key is invalid") → no emails actually deliver until a valid key is set.
- Tests: test_doc_engine.py 14/14.

## 2026-06 — TEA logo
- TEA seal (from user upload 'TEA (2400 x 2400 px) LOGO.webp', circle-masked transparent PNGs in frontend/public/brand/tea-logo-{128,512}.png) via components/TeaLogo.jsx: admin NdsHeader (replaces Cpu tile), partner login + portal, resident portal, public /doc/sign.

## 2026-06 — Branding + mobile header
- Mobile (<768px) admin header: logo + title on one row, other controls in a ⋯ menu (nds-mobile-menu-toggle/panel); System Console dropdown goes full-width on phones.
- TEA-branded emails (doc_engine.common.brand_email; seal loaded from <origin>/brand/tea-logo-128.png) for assignment, reminder and signed-copy emails.
- PDF letterhead now includes the seal (backend/static/brand/tea-logo.png).
- Favicon/apple-touch/manifest icons replaced with TEA seal (public/favicon.ico, tea-favicon.png, apple-touch-icon.png, manifest.json).

## 2026-06 — Central Scheduler Engine (Round 1) — DONE
- Vertical `scheduler_engine` (nex_os SCHEMA_VERSION 9): cap_sch_01 Calendar (sch_calendar), cap_sch_02 Conflicts & Overrides (sch_conflicts), cap_sch_03 Scheduler Audit Log (sch_audit).
- Backend `/app/backend/sch_engine/` (/api/sch/*): sch_events (one doc per occurrence, series_id, 26-week/until horizon, America/New_York DST-safe expansion), insert-only sch_audit_log (create/update/cancel/complete/override/warning_confirmed with before/after).
- Rules: resident overlap = hard block (any location); staff overlap = warning on group types, hard block on individual types (mandatory_individual + intake_interview); capacity overflow on additions = hard block. Overrides: role super_admin/admin only. 409 detail {code: hard_block|warning, blocks, warnings, can_override}; resubmit with override / confirm_warnings. Accepted exceptions stored in event.conflicts + has_conflicts.
- Tests: tests/test_sch_engine.py 10/10; frontend iteration_73 100%.
- Backlog: resident/partner/public self-scheduling (capacity block applies), reminders/SMS for mandatory events, drag-to-reschedule.

## 2026-06 — Central Scheduler Round 2 — DONE
- `/app/backend/sch_engine/portals.py`: resident self-scheduling (/sch/portal/resident/* via resident magic-link token; open = non-mandatory, internal, group type, future, not full; hard block no override; cancel own `self_booked_resident_ids` only), partner calendar (/sch/portal/partner/*: visibility=partner AND (partner_id==me OR shared_program), never mandatory_individual; booking = agency_caseworker or new `book_resident_sessions` permission, own assigned residents only; `partner_bookings`), public booking (/sch/public/*: sch_public_bookings, atomic capacity with public_count counted in current_enrollment, duplicate email soft warning, branded confirmation email + cancel token /schedule/cancel).
- Event fields added: shared_program, public_count, self_booked_resident_ids, partner_bookings. Audit actions: self_book, self_cancel, partner_book, partner_cancel, public_book, public_cancel (actor.kind resident/partner/public/staff).
- UI: resident portal My schedule + Available sessions + 7-day strip; partner portal Schedule section + Upcoming card; public /schedule + /schedule/cancel; admin ResidentDetail 7-day widget → EventDetail dialog; EventForm shared checkbox; EventDetail public bookings list.
- Tests: test_sch_engine_r2.py 6/6 + R1 10/10; frontend iteration_74 100%.
## 2026-06 — Legacy Data Migration (preview run) — DONE
- Read-only pull from the old app's export API; 42 approved collections appended under their original names with identical _id/timestamps. 23,161 written, 1,863 skipped (already imported), 41 unmatched (5 resident IDs). Blobs moved to Object Storage. Logs in sys_migration_log + sys_migration_exceptions. Details: /app/memory/MIGRATION.md
- Pending: production run; decide whether to map the 90 legacy-only `residents` into re_residents so they appear in the Resident Engine.
## 2026-06 — System Console · Accounts (edit everything) — DONE
- `/app/backend/console_admin.py` → `/api/console/*` (Super Admin only): staff users (create w/ temp password, edit name/email/title/role/status active|disabled/phone/SMS/staff_permissions, reset password, clear PIN, remove), partner portal accounts (all profile fields, type, status, per-permission overrides/reset-to-default, set-password link), resident portal (names, status w/ required reason via shared `apply_status_change`, issue/revoke magic link). Guards: no self role/status/removal, owner (ADMIN_EMAIL) protected, last active SA protected.
- Disabled staff: blocked at /auth/login, PIN login, Google exchange and on every request (get_current_user → 401).
- Insert-only audit log `sys_console_audit` (passwords never stored); Audit tab in UI.
- Database Manager: per-record JSON edit (`GET .../raw`, `PATCH /admin/db/collections/{c}/{id}`), locked fields blocked, audited.
- Legacy /api/admin/users write endpoints now SA-only. UI: `/admin/users` → ConsoleAccountsPage (tabs Staff/Partners/Residents/Audit); old UsersPage removed.
- Tests: backend/tests/test_system_console.py 28/28; iteration_75 frontend pass.
## 2026-06 — Legacy Public Site Port — DONE
- Source recovered from the old app's public JS/CSS source maps (read-only). 21 public pages ported 1:1 into `/app/frontend/src/legacy/` (pages, components, ui, lib, hooks, brand.js) and mounted by `LegacySite.jsx` via `isLegacyPath()` in App.js. Styles are in `legacy/legacy.css`, scoped to `.tea-legacy`; fonts are injected as <link> tags.
- Routes: /home (old `/`), /four-pillars, /roadmap, /impact, /donate, /intake, /employers, /labor, /alliances, /alliances/verified, /events, /supporters, /life-empowerment/*, /universal-case-management, /legal/{privacy,terms,security,hipaa,baa}, /sms/{subscribe,terms,privacy}. The existing `/` and `/privacy` are untouched.
- Backend `/app/backend/public_site.py` → `/api/site/*`. Content is seeded into `site_content` from `public_site_seed/*.json` (legacy snapshot). Impact totals are a snapshot except live resident/bed counts. Forms → site_newsletter, site_inquiries, site_labor_leads, site_intake_submissions, site_baa_requests, site_sms_optins, site_life_partnership_leads, site_life_intakes (file in Object Storage). Owner email alerts go to ADMIN_ALERT_EMAILS. Events (site_events) and supporters (site_supporters) are empty, same as on the old site.
- Donations: Stripe Checkout using a fresh claimable sandbox (expired one deleted 2026-10-14; .env STRIPE_* updated), no tax handling, `site_donations`, status polled on return.
- Tests: backend/tests/test_public_site.py 32/32; iteration_76 frontend 27/27 routes.
- Backlog: admin inbox for site_* form submissions; event/supporter editors; Stripe webhook for site donations.


## 2026-06 — Metallic TEA Wordmark — DONE
- `components/TeaWordmark.jsx` + `.tea-gold-live` / `.tea-teal-live` in index.css: polished gold with embossed bevel, warm glow and a light sweep every ~6.5s (static when the device has reduced motion turned on). variant "gold" for top headers (NdsHeader, portal/login/schedule/doc headers, legacy Header); "tri" (gold · glossy teal · gold) for the legacy hero/footer via MetalWordmark.

## 2026-06 — Owner login + password self-service — DONE
- Owner login is now will.s@theexchangealliance.com (moved once on startup from ADMIN_EMAIL_PREVIOUS, same account). The temporary ADMIN_PASSWORD forces a change at first sign-in. Seeding no longer overwrites passwords.
- POST /api/auth/change-password (ChangePasswordCard on /admin/settings). Tokens carry iat; any token issued before password_updated_at gets 401 (signs out other devices). ProtectedRoute redirects must_change_password users to /admin/settings.
- Console create/reset now sets must_change_password and emails sign-in details (`email_sent` flag). Resend API key is INVALID, so emails are not delivered yet; share the temporary password manually.
- 2026-06: When must_change_password is true, /auth/change-password no longer needs current_password (e.g. after Google sign-in). Each startup syncs the owner temp password from ADMIN_PASSWORD and clears the owner lockout while must_change_password is true.

## 2026-06 — Legacy finance → Finance Engine (PREVIEW) — DONE
- scripts/legacy_fin_import.py run fin_20261014T194924Z_6dcbc0: 44 legacy-only residents → re_residents (status exited, legacy_import, no housing) + re_intake; 3,287 financial_transactions → fin_transactions (legacy_import true, original id/created_at/amount kept, full original under `legacy`, legacy_type/bucket/kind). 739 rows count toward balances; 2,548 have excluded_from_balance (deleted_on_legacy 1484, attribution_only 837, income_mirror 164, no_amount_summary 63). 0 unmatched, 0 skipped. Logged in sys_migration_log.
- Finance Engine sums (derive_balances, recap, reports) now ignore excluded_from_balance rows.
- FINDING: summing the live legacy rows gives some negative savings (e.g. Quashawn Burgess -$823.12), so the old app did not derive balances from this ledger alone. Needs reconciliation against the old app balances before production.
- Backend tests now log in as qa.sa@ (owner email moved). Stale pre-existing failures: bucket list, cap_05, correction 422, derive test password.
- Production NOT touched yet.

## 2026-06 — Legacy finance balance fix (PREVIEW) — DONE
- Balance After was $0.00 because the import stored balance_after=null. scripts/legacy_fin_running_balance.py now fills a running balance per resident/bucket over counted rows (3,287 rows).
- Negative savings: the old app computes savings in its allocation engine (paychecks minus approved withdrawals; portal `savings_bucket_balance`), not from ledger rows. scripts/legacy_fin_reconcile.py read the old portal /portal/resident/savings (read-only GET; may log a portal visit) and appended 44 labeled adjustment rows (legacy_reconciliation, reference_type legacy:balance_reconciliation). Snapshot: backend/legacy_cache/old_portal_balances.json. Kenneth Brown savings = 696.38 (exact), loan -10.
- 45 residents unreconciled (43 exited, plus active Justin Oneil Baker and Z-Tim Boatright): portal link expired (410) or missing. Logged in sys_migration_exceptions type=unreconciled.
- Tests: tests/test_fin_legacy_reconciliation.py 9/9; iteration_77 UI pass. Production untouched.

## 2026-06 — Quashawn Vocation tab fixes (PREVIEW) — DONE, awaiting user approval
- scripts/legacy_resident_vocation.py: employer IDs are resolved through legacy labor_invoice_vendors (cached at backend/legacy_cache/labor_invoice_vendors.json); 04a53adc… = HILTON GROUNDS. Unknown IDs show "Employer not found", are listed in vocation.unresolved_employer_ids and get a FLAG printout.
- A SPELLING map (KIINGSTON-HILTON → KINGSTON-HILTON) is applied to the whole vocation snapshot. The raw legacy `vocational_placements` copy is left as-is.
- vocation.schedules = 17 weeks of scheduled days (start, end, employer, hours). The tab shows the count, and a toggle expands the times. latest_schedule was removed.
- Verified in the browser (Campus Resident POP → Quashawn → Vocation). NEXT: Roadmap tab, only after the user approves.

## 2026-06 — Vocation APPROVED. Quashawn Roadmap tab (PREVIEW) — built, awaiting user approval
- scripts/legacy_resident_roadmap.py builds re_residents.roadmap = {stabilization[] (from stabilization_roadmap + intake_flows), baseline (latest non-superseded c2c_baseline_records: pillar_summary + 30 scores), milestones[] (resident_milestones by phase/order)}. Appends a history entry and a sys_migration_log row.
- RoadmapTab.jsx is a new read-only tab after Vocation. Milestones are grouped by phase and collapsed (tap to expand: narrative, success criteria, action steps); then the self-assessment summary and 30 scores; then the stabilization stages with each question's answer status.
- Verified in the browser. NEXT: Calendar tab, only after the user approves Roadmap.

## STANDING RULE (user, 2026-06): the resident profile is DISPLAY ONLY
- No work is done on the resident profile tabs. All actions, updates and entries happen in their own engines (Pillar, Finance, Scheduler, Life Skills, etc.), and the results feed back to the profile cards automatically. This applies to every tab from Calendar onward.
- Roadmap: treated as approved (user said "move to Calendar").

## 2026-06 — Quashawn Calendar (PREVIEW) — written, awaiting user review
- scripts/legacy_resident_calendar.py copies the 11 live resident_calendar_events into sch_events (legacy_import=true, legacy{source_id, original_title/category/times, timezone_assumed America/New_York, staff, created_by_email}). The 3 deleted events are skipped. Typos fixed (maintenenca/Maintenence/counceling). Re-running adds nothing (dedup on legacy.source_id). Writes sch_audit_log create rows and a sys_migration_log row.
- Type mapping: medical → case_management; employment → partner_work_assignment; life_skills → life_skills; "Spiritual counseling" → NEW spiritual_counseling type (sch_engine/common.py, category pillar); "Case Management: Life Skills" → life_skills.
- CalendarTab.jsx is read-only. It lists the Scheduler events for the resident (GET /api/sch/events?resident_id&status=active,completed,cancelled), newest first, with an Imported badge; tap a row to see notes and staff.

## 2026-06 — Calendar: all 11 legacy events marked completed (system actor plus audit rows). The script now marks past events completed on import.
## 2026-06 — Quashawn Life Skills (PREVIEW) — written, awaiting user review
- scripts/legacy_resident_lifeskills.py: sts_homework_tasks → re_homework_tasks (legacy_import, pillar_assignment_id None, statuses kept as-is, reflection/staff notes kept). 18 written, 4 deleted skipped. life_skills_progress → NEW re_life_skills_progress (pillar_id PILLAR_2_VOCATION); Quashawn has 0. Deleted records are skipped and re-running adds nothing.
- New GET /api/re/residents/{rid}/life-skills. LifeSkillsTab.jsx is read-only: Scheduler life_skills sessions, curriculum progress, and Pillar homework (from pillar-summary; tap to expand).
- Pillar progress % is unchanged: it is computed from re_pillar_assignments, not homework.

## 2026-06 — Life Skills approved. Quashawn Financial (PREVIEW) — written, tested (iteration_78: 16/16 backend, frontend pass)
- scripts/legacy_resident_financial.py (records only, NO ledger rows): 23 live paychecks → fin_paychecks (21 verified + ledger_already_posted = locked; the duplicate 10/9 $500 and future 10/23 are flagged); 4 savings_withdrawal_requests → fin_savings_requests (approved); 28 case_session_payouts → NEW fin_legacy_session_payouts (history only, payable false); gross gap → NEW fin_legacy_summaries (gap $1,767.71). Re-running adds nothing.
- Finance Engine paychecks: NEW PATCH /api/fin/paychecks/{id} (edit pending/flagged; reason required; balanced split; history with changes from→to) and PATCH /{id}/void (notes; nothing posted). Verify now requires a balanced split. Every status change is recorded in history[]. Verified/voided paychecks are locked (409). UI: Approve/Edit/Void plus a "money trail" in PaychecksTab (PaycheckEdit.jsx).
- NEW GET /api/fin/residents/{rid}/legacy. FinancialTab.jsx is read-only: balances, gross-gap card, paychecks, savings requests, ledger (latest 200), legacy payouts.
- The 1 budget-log expense (8/8 $66.88) was not imported.

## 2026-06 — Paycheck source tracing and re-flag (Quashawn, PREVIEW)
- Legacy paychecks came from: labor invoices (labor_invoice_slices → landlord_labor_invoices, via sa_paycheck_id = slice.paycheck_id): 13; timecards (life_timecards.linked_paycheck_id): 2; mirror records with no invoice: 3; typed in by staff: 5. Only the staff-typed paychecks have ledger rows (financial_transactions.linked_paycheck_id); invoice-made ones posted nothing.
- fin_paychecks.source_info {kind, label, invoice/work week/hours/line_pay, ledger_linked} is set by sources() in legacy_resident_financial.py and shown in PaychecksTab and FinancialTab.
- Flagged (user choice): invoice-made 10/9 and 10/23 (likely replaced by typed-in 10/2 and 10/9; never posted) and typed-in 9/11 (ledger_already_posted).
- Safeguard: if ledger_already_posted, verify means "Keep" (re-lock, nothing posted), and edit/void return 409 until a ledger correction is posted. The UI shows a Keep button plus a note.
- TODO for rollout: replace the naive flags() (same-Friday/future) with matching invoice work weeks against typed-in paychecks. The imported pay_period_start is a guess (end − 6 days).

## 2026-06 — Demo embed fix
- DemoPreviewPage PREVIEW_DEMOS["exchange-alliance"] now allows theexchangealliance.com AND nexengines.com (subdomains included). Other sites still see the "can only be embedded on…" notice. This must be deployed to take effect on the live nexengines.com.

## 2026-06 — Quashawn Documents (PREVIEW) — written, awaiting user review
- DOC_TYPES gains signed_agreement, demerit_writeup and paystub. scripts/legacy_resident_documents.py relabels the bulk-imported re_documents (label from file name, proper type; originals kept in legacy_original plus history): 10 agreements, 5 demerits, 2 parsed timesheets. It imports the 7 distinct resident_pdf_vault files (13 records, deduplicated by sha256) as archived paystub docs that reuse the existing object-storage path (legacy.source_ids/paycheck_ids). Re-running adds nothing.
- The profile DocumentsTab is now read-only (open file plus a show-archived filter). Upload and archive live only in the ReDocumentsContent window (manage prop). Card cap_re_docs is renamed "Resident Files" and moved to the Document Engine vertical by a one-time non-destructive schema migration ("re_docs_to_doc_engine"); the user's saved schema edits are kept.
- TODO: the Non-Compliance tab should link to the 5 demerit write-ups.

## 2026-06 — Four items (tested iteration_79: backend 12/13 → note-wording fixed; frontend 100%)
- Duplicate check: scripts/legacy_paycheck_dupes.py work-week matching (invoice/timecard dates; typed-in = the 7 days before payday; ≥4-day overlap; invoice-vs-invoice only when the employer matches). It flags the non-typed copy when paired with a typed one. legacy_resident_financial.flags() uses it. Report: /app/memory/paycheck_duplicate_report.md (13 flagged across 8 residents).
- Ledger correction: GET /api/fin/paychecks/{id}/ledger (linked rows, excluding excluded_from_balance) and POST /{id}/corrections (super admin only; free-form entries bucket/direction/amount/optional original_txn_id; posts type=correction rows, ledger_corrected=true, history). After a correction, void and edit are allowed on ledger_already_posted paychecks. UI: PaycheckCorrection.jsx.
- Conduct: a STANDALONE Resident Engine card (cap_re_conduct → re_conduct window, ReConductContent.jsx), not a profile tab (user's instruction). resident_engine/conduct.py: re_conduct_ledger, score = 100 − live points, record demerit (case manager), void (super admin plus reason). Quashawn imported via scripts/legacy_resident_conduct.py: 17 demerits (score 25; 5 signed and linked to write-up docs; 12 not_required) and 21 incidents → re_incidents (archived → resolved, no SMS, one per incident group). The card is added by the non-destructive schema migration "add_cap_re_conduct".
- The Documents tab has type filter chips. Profile tabs now wrap.

## 2026-06 — Quashawn Case Notes (PREVIEW) — written, self-tested (curl + browser)
- scripts/legacy_resident_notes.py: the legacy residents.notes[] (155) → re_case_notes. The 148 non-memo notes are kept (memo_archive goes to the Memo Board; the 7 memos already exist). Categories: incident 32, operations 43, case_session 27, general 33 (incl. 32 SA column overrides), housing 7, intake 6. The old label is kept in `label`; follow-ups and the legacy edit_history are kept. Incident notes are linked to re_incidents (incident_id; 32/32). Read receipts were skipped (user choice). Re-running adds nothing.
- case_notes.py: new categories operations and intake. Delete is now archive-only (PATCH /{id}/archive {reason}; DELETE requires ?reason= and archives). Notes are never erased. Lists hide archived unless include_archived=true. Edits push a history entry with from→to. Archived notes can't be edited (409).
- The NotesTab profile view is read-only (category chips, show-archived, follow-ups, an "Incident on Conduct card" link that opens re_conduct preselected). New Case Notes card (cap_re_notes → re_case_notes window, ReCaseNotesContent) holds add/archive; added by schema migration "add_cap_re_notes".

## 2026-06 — Memo Board, Note Search, Paycheck Review (tested iteration_80: backend 12/12, frontend pass; polish fixed)
- resident_engine/memos.py → re_memos: staff POST /api/re/memos (SMS attempt via send_sms using encrypted re_residents.mobile_phone_enc; with no SMSGate the status is no_gateway), staff replies, archive with a reason (409 after). Portal: GET /api/re/portal/memos?token and POST /portal/memos/{id}/replies?token (by_kind resident). public_resident hides mobile_phone_enc and exposes mobile_phone_last4. Quashawn's mobile number was stored encrypted from legacy data (the Profile mapping had not brought phones over; rollout should do the same).
- UI: Memo Board card (cap_re_memos → re_memos window) to post/reply/archive; read-only profile tab "Memo Board"; portal section "Messages from staff" (components/portal/PortalMemos.jsx). Quashawn's 7 old memos stay as case notes (user choice).
- Notes search (NotesTab): multi-word match on body/label/title/author/follow-ups; chip counts follow the search.
- Paycheck Review card (cap_fin_review → fin_paycheck_review, PaycheckReviewContent) lists flagged paychecks across residents (Likely duplicates 13 / All flagged 14), reusing PaycheckRow. Paychecks for the 7 other dup residents were imported records-only (legacy_resident_financial.py --paychecks-only).
- Schema migrations added: add_cap_re_memos, add_cap_fin_review.


## 2026-06 · Tracking-bucket backfill (PREVIEW DB only)
- Script: `backend/scripts/legacy_resident_fee_buckets.py <rid...>` (idempotent, reference_type `legacy:paycheck_backfill`).
- From VERIFIED legacy paychecks only (flagged duplicates skipped until reviewed; re-run after review picks them up):
  payroll = gross (credit) · program_fee = case management taken from check (credit) · penalty = cm_arrears still owed (debit)
  · overhead = labor invoice line_bill − line_pay (credit). Checking/Savings/Loan/Escrow untouched.
- Ran for 8 residents (Quashawn + 7). Quashawn: payroll $9,408.53, program fee $2,500, overhead $441.61, penalty $0 (never short on CM).
- Balances "Net across buckets" now excludes program_fee/payroll/overhead (TRACKING_BUCKETS in finance_engine/common.py).

## 2026-06 · Landlord / vendor legacy import (PREVIEW DB only)
- Script `backend/scripts/legacy_landlord.py [--purge-test]` (idempotent). Purged 27 test invoices. Imported 46 vendors + landlord vendor
  "Kingston Plantation / Hilton Myrtle Beach Resort", 127 labor invoices (flow=receivable) w/ 103 receipts, 5 rent invoices (flow=payable,
  reimbursable credits as negative lines), 7 reimbursables -> fin_landlord_reimbursables, 198 escrow entries -> fin_landlord_escrow (history only).
  All 132 original PDFs in object storage. Legacy invoices are read-only (API 409). Properties (6) were already imported earlier and match.
- Source caches: legacy_cache/*.json + *.bson.json (landlord_invoices, landlord_reimbursables, escrow_landlord_ledger). Must re-run on PROD later.
- UI: landlord vendor has Escrow + Reimbursables tabs; invoices list flow filter. Tested iteration_81 (18/18 backend).
- 2026-06: Landlord Invoicing card now has status tabs (All / Awaiting payment / Paid / Archived-voided / Drafts) with count, total and due
  (or "overpaid"), plus search (vendor/invoice #), month (cycle) and labor-vs-rent filters. File: finance/InvoiceTabs.jsx. 3 legacy invoices
  (68C62473, B424DD66, 4A9CDD75) were receipted twice on the old platform → show as overpaid.
- 2026-06: Employer payments: POST /api/fin/invoices/{id}/receive (super, receivable+approved, full amount, date/method/ref, no ledger rows);
  POST /api/fin/invoices/{id}/payments/{idx}/reverse (super, note required, recomputes paid/pay_date). UI finance/InvoicePayments.jsx. Tested iter 82 + fixes.
- 2026-06: Pillar import for Quashawn: scripts/legacy_resident_pillars.py <rid> → re_pillar_assignments (13 live; 4 deleted on old platform skipped),
  homework linked, sts_touchpoint_sessions → re_touchpoint_sessions (5) shown in new Touchpoints tab (PillarResidentDetail). Question text from
  legacy_cache/sts_question_nodes.bson.json. Pace recomputed by new formula (BEHIND; expected wk 22). Pending: other 46 residents.
- 2026-06: Pillar Board card (cap_pillar_board, modal_kind pillar_board; nex_os migration add_cap_pillar_board). GET /api/re/pillar-board
  (resident_engine/pillar_board.py): per active resident × pillar state review/overdue/waiting/not_started/assign_next/up_to_date, weeks behind,
  touchpoint due weekly (7d). UI pillar/PillarBoardContent.jsx + boardParts.jsx: queue buttons, My residents (lead email), search, cell click
  opens that pillar card focused on the resident (SinglePillarContent `focus` prop).
- 2026-06: Weekly Review = touchpoint. resident_engine/reviews.py: POST /re/residents/{rid}/reviews/generate {days 3/7/14/30} (Claude sonnet 5.5,
  90s timeout, no save), POST /re/residents/{rid}/reviews (server recomputes counts), GET history. Collection re_resident_reviews (3 legacy imported via
  scripts/legacy_resident_reviews.py). Pillar Board touchpoint_due = no review in 7 days; Review button per row → pillar/ReviewPanel.jsx.
  Resident profile Reviews tab (display only). Tested iteration_83.
- 2026-06: Review now covers everything (resident_engine/review_data.py): profile/vocation, work schedule (vocation.schedules), appointments
  (sch_events), paychecks + splits, labor hours billed, ledger money in/out per bucket, balances, savings requests, check-ins, notes, demerits,
  incidents, pillar answers, homework, memos, documents (uploaded_at), phase changes. Six AI sections incl. "Work & schedule", "Money & savings".
  Removed 9 QA test memos + 1 test case note from Quashawn.
- 2026-06: Answer quality in reviews: score_answers() (Claude) scores each pillar answer + homework reflection in the window → relevance 0-100,
  effort (real reflection / short but on topic / filler), follow_up + why; staff-only; new "Answer quality:" section; stored as answer_scores.
  Generate is now a background job: POST .../reviews/generate → {job_id}; poll GET /api/re/review-jobs/{id} (re_review_jobs) — avoids 60s proxy timeout.
- 2026-06: ALL legacy residents migrated on PREVIEW (refresh + bulk; see MIGRATION.md). 128 residents (38 active / 90 exited). Tested iteration_84
  (read-only regression, all pass). Fixed Resident Ledger "Archived" filter (uses status=inactive) and Pillar Board card metric (active only).
  NEXT: production cutover = legacy_refresh.py → legacy_bulk_residents.py all → legacy_landlord.py on PROD DB.
- 2026-06: Life Pass phase 1: resident_engine/lifepass.py compat API under /api/lp (auth login/me, portal me, campus-status, leaving/return,
  admin recent/board/history), re_campus_checkouts (1,430 imported, scripts/legacy_lifepass.py; 67 active old portal tokens carried over hashed),
  staff card cap_re_lifepass (LifePassContent.jsx). Full app contract + remaining phases: /app/memory/LIFEPASS_CONTRACT.md.
  Cutover: Life Pass job secrets API_BASE_URL/EXPO_PUBLIC_API_URL → https://<new-live>/api/lp (exchange-landing.emergent.host can't move).
- 2026-06: Life Pass phase 2: resident screens (homework, pillar answers, memos, roadmap/milestones, agenda, calendar read), room-ready +
  weekly ambassador/spiritual check-ins, staff "Close pass" for never-closed passes (time + note), overdue flags vs "back by". See LIFEPASS_CONTRACT.md.

## 2026-06 · Life Pass Phase 3 — calendar writes, money screens, staff tools (tested iteration_85: backend 17/17, frontend pass; minor fixes applied)
- Calendar: POST/PATCH/DELETE /api/lp/residents/{rid}/calendar-events — runs the Central Scheduler's create/update/cancel; any clash is blocked (409 code=conflict, no override). Residents change only events they created; staff can change any.
- Money: resident balances/savings/paychecks (self-report → pending verification)/expenses (fin_resident_expenses, amount+note, no photos)/withdrawal requests (≤ available; money moves only on staff approve). Staff approval queue /api/lp/admin/savings-withdrawal-requests. Staff Financial tab shows app-logged expenses (display only).
- Staff tools: residents, notes, demerits (+catalog from conduct history), incidents (+resolve), weekly work schedule from work-category scheduler events. Case managers scoped to their caseload.
- Full endpoint list: /app/memory/LIFEPASS_CONTRACT.md (Phase 3). Not built: PIN login, budget baseline, pay-down-arrears, work-schedule bulk edits (copy last week).
- Backlog unchanged: production migration on switch-over day, point hoh2life.com, Resend/SMSGate keys, Google Sheets case_notes sync.

## 2026-06 · Life Pass PIN sign-in (tested iteration_86: backend 22/22, frontend 100%; follow-ups fixed)
- Residents sign in to the app with mobile number + 6-digit PIN set by staff (Pillar resident detail → "Life Pass PIN sign-in" box). 5 wrong → 15-min lock.
- Staff with a PIN (own Settings, or old-site PIN imported) can sign in with email/phone + PIN.
- Preview: 66 old-site resident phones imported. Old staff PINs: owner already had one; tim.b, andrew.m, rfh75@yahoo.com, bruce@alexanderinsuranceassociates.com have no account on the new site.
- Known trade-off: lock is per phone/email (no per-IP throttle).

## 2026-06 · Phone & tablet window handling (tested iteration_87: frontend 100%)
- Phones + tablets (<1280px or touch-first): cards open full screen, one at a time, Back returns to previous; open-screens switcher when 2+ (switch/close/close all). Landscape tablets (≥1024 landscape): right-hand side panel, board visible. No dragging in compact mode. (lib/compactLayout.js, windows/CompactWindow.jsx, WindowLayer compact branch)
- Every window has "Open in its own tab" → /admin/w/:kind (pages/WindowTabPage.jsx; payload handed over via localStorage → sessionStorage so refresh works). Desktop floating windows unchanged.
- Fixed: Google callback crash (ScrollToTop querySelector on #session_id=…); tablet-portrait header overflow (NdsHeader rail now wraps).

## 2026-06 · Group meetings + day tasks (tested iteration_88: backend 9/9, frontend all flows; follow-ups fixed)
- Group meetings: bigger people pickers with chips (residents + staff); availability strip (30-min slots 6am–10pm ET, green free / red busy, names on hover, tap to set time; GET /api/sch/availability). Clashes block and list who (admins keep existing override on web; app never overrides). Click empty half-hour in week/day view → new event at that time.
- Life Pass app: GET /api/lp/calendar/people, /api/lp/calendar/availability, POST /api/lp/calendar/group-events.
- Day tasks (sch_tasks): to-dos on a day without a time, for staff and partners. Check off, move to another day (history + moves count), mark missed (reason), edit/delete; open past tasks show as overdue on today. Scheduler: "New task" button, to-do bar on day/week views, month shows x/y done. Partner portal "My tasks" (check off / move). APIs /api/sch/tasks*, /api/sch/portal/partner/tasks*, /api/lp/calendar/tasks*.
- Note: tests/test_sch_engine.py uses outdated login creds (pre-existing, unrelated).

## 2026-06 · Scheduler pop-ups as their own windows (tested iteration_89) + window height fix
- New event / edit event / event detail / new & edit task / resident 7-day widget event → own windows (kinds sch_event_form, sch_event_detail, sch_task_form; windows/sch/SchWindows.jsx). Save closes the window; "sch:changed" (same tab + other tabs via localStorage) refreshes calendars/widgets. In a popped-out tab, save closes the tab (or returns to /admin). Pop-out closes the original window.
- Fixed: desktop floating windows ran past the bottom of short screens (Create event button unreachable) — height now limited to the space below the window's top, and new windows open higher when needed.

## 2026-06 · Website Portal Login (Staff / Resident / Partner)
- /login (pages/PortalLoginPage.jsx): website "Portal Login" (header + mobile menu) → choose Staff (/admin/login), Resident (phone + 6-digit PIN on the same page), Partner (/partner/login).
- Residents stay signed in on that device (localStorage tea_resident_token = rp_ PIN session) → /portal/resident; Sign out button revokes the session (POST /api/lp/auth/logout-pin?token=). Magic links (?token=) keep working unchanged. Expired/revoked session → back to /login?as=resident.
- Self-tested via screenshots (choice page, wrong PIN error, sign-in, reload persistence, sign-out, no-token redirect).

## 2026-06 · Forgot PIN + resident Home Screen app (tested iteration_90: backend 13/13 + 22/22, frontend 100%)
- /login?as=forgot → POST /api/lp/auth/forgot-pin (same message always; one open request per resident in lp_pin_reset_requests; texts case manager — SMS MOCKED until SMSGate keys). Admin: Life Pass window "Forgot PIN requests" list (GET /api/re/pin-reset-requests, dismiss); Pillar LifePassPin box shows "forgot PIN" pill; setting a PIN closes the request.
- Resident portal installable: /resident-manifest.json ("The Exchange Alliance", start /portal/resident), iOS meta tags, /resident-sw.js (scope /portal/), "Add to Home Screen" tip (Android one-tap, iPhone Share steps), dismissable.
- Where staff set PINs today: Pillar Engine → open a pillar card → click resident → "Life Pass PIN sign-in" box.

## 2026-06 · Resident website portal = Life Pass app (tested iteration_91: 100% flows; polish fixes applied)
- /portal/resident now has the app's tabs: Home (greeting, Add-to-Home-Screen tip, Life Pass leave/return, Room ready, memos, schedule) · Money (balances, savings + withdrawal request/history, paychecks report/list, expenses add/remove) · Calendar (work week, add/edit/remove own events, clash shown and blocked) · Program (pillar progress + tasks, homework reflections, roadmap) · More (profile, documents, sign out). Bottom bar on phones, top tabs on desktop; ?tab= persists. Works with PIN sign-in and magic links.
- Files: pages/ResidentPortalPage.jsx, components/portal/lp/{lpApi,MoneyTab,CalendarTab,ProgramTab,HomeCards}.

## 2026-06 · Board → own screen pattern + Log paycheck with resident split (tested iteration_92: 100%; polish fixed)
- Resident portal: every board is a tile that opens its own full screen with Back (components/portal/lp/PortalScreen.jsx). Home tiles: My schedule (add/edit/remove own events + "Add work shift"), Book a session, Memos, Log paycheck. Money tiles: Log paycheck, Savings, Expenses, My paychecks. Program tiles: Pillar tasks, Homework, Roadmap.
- Resident Log paycheck: total + split (tithe/rent/case management/savings/checking); must place every dollar ("left to place" / "over" indicator, "Put the rest in checking"); saved pending verification with the resident's split.
- Staff: Finance → Paycheck Intake rows have "Log paycheck" → own window fin_paycheck_form; save closes it and refreshes the list.
- Known low: after saving on mobile staff compact window, Paycheck Intake search box resets.

## 2026-06 · Simple work week, My Roadmap button, no duplicate Home tiles (tested iteration_93; fixes applied)
- Calendar → "Set my work week" / tap "My work week" card → one screen: 7 day toggles + start/end times, "Copy last week", "Mon hours → Tue–Fri", one Save (PUT /api/lp/portal/work-schedule {week_start, days[]}: one resident shift per day, untouched days cleared, overnight OK, per-day clashes reported, others saved). Times always New York time.
- Program tab: "My Roadmap" tile opens its own screen (pillar progress + milestones); Pillar tasks, Homework tiles.
- Home tab: removed My schedule + Log paycheck tiles (they duplicated Calendar/Money tabs); keeps Life Pass, Room ready, Book a session, Memos.

## 2026-06 · Homework = interactive pillar lessons (tested iteration_94 + 95: backend 23/23, frontend 100%)
- Each open pillar question (pillar_assignments, status pending) is LOCKED (question + options hidden in /api/re/portal and /api/lp/portal/resident/sts-assignments; submit 403) until the resident passes its homework lesson: 5 parts (~2 min each), Claude-written once per pillar node from approved pillar content (pillar_lessons, shared), narrated with OpenAI TTS tts-1 "coral" (cached mp3 in object storage, Range/206 support), animated beats (headline/point/symbol/compare/quote/list, gold focus word + arrow, fade-ins), true/false check after each part. Score ≥4/5 unlocks; below stays locked → staff review in Pillar resident detail ("Homework lessons" score row, Redo button).
- Lessons + narration are pre-generated in the background when a pillar question is assigned; first open of older questions shows "Preparing your lesson" (~1 min).
- Files: resident_engine/lessons.py, portal.py (_gate), pillars.py (gate + warm); frontend components/portal/lp/{LessonPlayer,LessonGate}.jsx, pillar/LessonResults.jsx. Uses EMERGENT_LLM_KEY (Claude + TTS).

## 2026-06 — Lesson narration switched to ElevenLabs
- lessons.py `_speak`: ElevenLabs "Sarah" (EXAVITQu4vr4xnSDxMaL, eleven_multilingual_v2) via ELEVENLABS_API_KEY; falls back to OpenAI tts-1 "coral" on error.
- Per-part `audio_voice` on pillar_lessons; audio recorded in another voice is re-recorded on next play/warm. Existing lesson re-recorded. Frontend audio URL has ?v=sarah cache-buster.

## 2026-06 — Cash in Hand + Log paycheck on Review
- "Checking" bucket labeled "Cash in Hand" across admin + portal (key unchanged); AI review prompt notes it.
- Paycheck Review: toolbar Log paycheck (resident picker) + per-row Log paycheck next to Edit/Keep; same fin_paycheck_form window + fin:paycheck-logged refresh. Paycheck Intake card can be removed.

## 2026-06 — Lesson Voice panel + credit banner
- /admin/lesson-voice (System Console, SA only): credits panel, 3 voices (Sarah v2, Sarah Flash v2.5, OpenAI tts-1-hd coral) with cached samples (first lesson part 0) and "Use this voice" (app_settings.lesson_voice). Lessons re-record in the new voice on next play.
- Backend resident_engine/lesson_voice.py: /api/re/lesson-voice GET/PUT, /credits, /sample/{key}. Fallback to openai:coral with a 30-min cool-off.
- LessonCreditBanner under NdsHeader for SAs when ElevenLabs credits <20%.

## 2026-06 — Resident archiving (Phase 1)
- resident_engine/archive.py: POST /api/re/residents/{rid}/archive {reason,notes} + /unarchive, GET /archive/reasons; perm archive_records (STAFF_PERMS). Cascade: housing→previous_housing, room_assignments ended, future solo sch_events cancelled, pulled from group events, open homework closed. Money untouched. Portal/PIN blocked (require active).
- status "archived" (exited→archived startup migration with legacy reasons; legacy scripts write archived). SA status change cannot set/leave archived.
- view_filter(active|archived|all); /fin/residents + /pillar-board?view. Frontend ArchiveView.jsx chips on Campus Residents, FinRoster cards, Ledger, Pillar Board, SA Controls, ResidentPicker; ArchivePanel in ResidentDetail.
- NEXT: Phase 2 records (notes, check-ins, conduct, memos, documents, paychecks, penalties, savings, ledger entries, pillar work, appointments, tasks), Phase 3 everything else.

## 2026-06 — Archive Center + group archive + SA hard delete
- backend/archive_center.py: /api/archive/kinds, /items/{kind}?view&q&skip, /items/{kind}/archive|unarchive|delete {ids,reason,notes}. 25 kinds (residents, resident records, money, schedule, everything else). Flag mode archived bool; status mode (memos, documents) keeps pre_archive_status. Delete = SA only, archived only; residents purge every collection with resident_id, pull from resident_ids/events, delete solo events; logged in sys_deletion_log.
- Normal card list endpoints filter archived != True (balances/aggregates untouched).
- Frontend: /admin/archive-center (System Console), BulkArchiveBar (simple yes/no delete dialog), Campus Residents checkboxes + group archive/unarchive/SA delete.
- Note: stored files in object storage are not removed on hard delete.

## 2026-06 — Campus Residents as source of truth + money archive
- Archiving money (paychecks, penalties, savings, invoices, rent roll, ledger rows) sets excluded_from_balance + archive_excluded on linked fin_transactions (reference_id / paycheck ledger_txn_ids) → balances, reports, recap drop; unarchive restores. Hard delete of money kinds removes those rows.
- Resident archive sweeps non-tracking bucket balances into fin_archived_funds (archive_sweep txns); unarchive returns held funds (archive_return); startup migrate_archived sweeps previously archived residents (funds_swept_at). /admin/archived-funds (SA): redirect held funds to program_fee / overhead (archive_redirect) or write off.
- Resident detail has an Archive tab (ResidentArchiveTab → Archive Center Items with resident_id): per type views, group archive/unarchive, SA delete. Archive Center page now only shows non-resident kinds (partners, vendors, properties, templates, generated docs, tasks).
- Per-item archive buttons removed from Notes/Memo/Documents tabs (standalone cards). Paycheck Edit outside Campus opens a new Campus Residents window focused on resident → Financial → "Editing paycheck".
- TODO: checkboxes directly inside each resident tab list (currently via the Archive tab); edit redirect for other record types as their edit flows are added.

## 2026-06 — How to fix (flags & warnings)
- frontend/src/lib/fixGuides.js (written numbered steps + optional go target) + components/nds/HowToFix.jsx (toggle, steps, Take me there, Explain this case → POST /api/fix/explain, Claude via reviews.MODEL, cached in sys_fix_explanations).
- Attached: paycheck flagged/duplicate (PaycheckRow), gross gap (FinancialTab), invoice overpaid, clearinghouse flagged, SA agreement unsigned, Life Pass no PIN, conduct score<50, Life Pass overdue check-out, scheduler ConflictPrompt, Pillar Board queue (overdue/review/touchpoint).

## 2026-06 — Problems Inbox
- backend/problems.py GET /api/problems: live collect() of flagged/duplicate paychecks, flagged clearinghouse, overpaid invoices, overdue check-outs, homework to review/overdue, conduct <50, unsigned agreement, no PIN (active residents only); sorted by urgency then date; open_count cached 60s for card metric.
- Desktop card cap_ops_problems (nex_os migration add_cap_ops_problems) → window ops_problems (OpsProblemsContent: chips, search, HowToFix per row). Header ProblemsBadge. Pillar Board accepts payload.queue. Campus Residents profile now shows Life Pass PIN panel.
- Known gaps: agreement Take me there opens generic Assignments; invoice_overpaid has no Take me there.

## 2026-06 — Fix it with me (duplicates)
- GET /api/problems/duplicate/{pid}: finds matches by overlap>=4d / same gross, plus the flag-note hint ("as the DATE paycheck ($X)") for legacy shifted work weeks; recommendation {remove_id, keep_id, method void|archive, why}. All 11 real duplicate flags now resolve.
- FixDuplicateContent (window fix_duplicate): Compare (swap) → Remove (void/archive with note) → Keep (approve) → Check balance (+ confirms problem cleared). Launched from HowToFix "Fix it with me" (FIX_GUIDES.guide).
- NEXT: guided fixes for other problem types (flagged paycheck, gross gap, unsigned agreement, no PIN, overdue check-out, homework review, conduct low, invoice overpaid).

## 2026-06 — Invoice paychecks take precedence
- Rule: a paycheck backed by a labor invoice (source_info.kind invoice, invoice_short_id in fin_invoices not voided) beats any hand-entered/employer/timecard paycheck for the same work week. problems.duplicate() recommends keeping the invoice one; FixDuplicate swap warning skipped when keep is invoice.
- scripts/invoice_precedence.py (dry run / --apply): applied on preview 2026-06 — 10 hand-entered duplicates archived (money excluded), 7 flagged invoice paychecks re-noted "Source of truth: labor invoice … Approve to post" (left for staff approval per user). RUN AGAIN ON PRODUCTION after the legacy migration.

## 2026-06 — Guided "Fix it with me" for every Problems Inbox type
- Every inbox problem now has a "Fix it with me" wizard (window `fix_guided`, flows in `frontend/src/lib/fixFlows.js`): step-by-step, action buttons that really do the change, each change needs Confirm, final "Check it's fixed".
- "Ask AI" box on every step (POST /api/fix/ask, Claude, conversation kept within the guide); also added to the Duplicate Paycheck wizard.
- New backend: GET /api/problems/item/{id} (problem + context), POST /api/problems/homework/{hid}/extend, POST /api/problems/agreement/{rid}/mark-signed (SA, paper copy). Signed doc-engine "agreement" assignments now clear the unsigned flag.
- Inbox auto-refreshes after a guided fix. Tested: iteration_106 (backend 17/17, all UI flows).

## 2026-06 — Simplified Documents (replaces 5 old doc cards)
- One "Documents" card (window `docs_center`): To sign · Who's missing what · Library · Signed copies. Old cards cap_doc_01..05 removed via `docs_simplify` migration.
- Backend `doc_engine/packs.py` (/api/docs): library upload (PDF exact, .docx → text PDF, 15 MB, object storage, sha256), versions (optional re-sign), required packs per audience auto-sent (ensure() on read + on resident create), typed-name signing with certificate page + tamper seal (409 on mismatch), remind, SA excuse for staff docs, signed copies search.
- Recipients: Resident Portal More tab, Partner Portal Documents tab, staff "To sign" tab.
- Signing all REQUIRED resident docs sets program_agreement_signed_at; Problems Inbox shows "Required documents not signed" when a resident pack exists.
- User choices: auto-send, typed-name signatures, leadership(=Super Admin) can excuse staff docs. Old site reference data saved in /app/memory/old_docs/.
- Tested: iteration_107 + fixes (tests/test_docs_simple.py 23/23).
- NEXT: user uploads their 15 documents.

## 2026-06 — Documents phase 2: Profile first + auto-filled documents
- My Profile (doc_profiles): staff (legal/preferred name, phone, email, job title), partners (+organization, role; Ambassador → "Name, Ambassador of Org"); residents confirm values pulled from records + intake (DOB, phone, emergency contact, house/room/bed, case manager, Platform ID TEA-XXXXXX). Signing blocked until profile complete.
- Blanks: upload auto-detects blanks (underscore lines + label above, "Signature of…", "Date Signed", PMC names) → `doc_engine/layout.py`. Docs with blanks are ready=false (not sent) until admin checks them in "Set up blanks" window (docs_fields: drag to add/move/resize, choose what fills each box) and saves.
- Signer sees filled page images; yellow boxes for "fill" blanks + any auto blank with no data; PMC sign-offs stamped in script (William Smith, Heather Alexander, Andrew McDonald), no countersign. Signed PDF = stamped original + certificate; fills stored encrypted.
- User's 5 PDFs verified: 9 blanks detected each. User will upload them (5 at a time; 15 total).
- Tested: iteration_108 + tests/test_docs_fields.py & test_docs_simple.py (42/42).
- 2026-06: Second batch of 5 PDFs checked (Employer Apprenticeship, Financial Escrow, Governance Charter, MOU, Media Release). Detection improved: abs font size, heading lines excluded from labels, "… Signature" labels, inline "Date: ____", PMC names without a PMC heading, new key intake_phase, partner/employer/representative name mappings, worksite/supervisor → fill. All 10 docs detect 6–9 blanks correctly.
- Open question for user: docs meant for several groups (Digital Platform Terms, Media Release) — single-audience today.
- 2026-06: Third batch (Property Waiver, Grievance, Program Terms, Staff Code/NDA, Vehicle Safety) checked; mapping rewritten (ordered rules), new keys dob_ssn4 (masked SSN last 4 from resident record) and platform_site; uppercase ARTICLE headings no longer read as signatures. 15 docs all detect correctly; 1 more doc coming from user.
- 2026-06: 16th doc (Volunteer & Mentor Release) checked; PMC name detection limited to short labels. All 16 docs ready to upload.
- 2026-06: 16th doc (Volunteer & Mentor Release) checked; PMC name detection limited to short labels (body text mentioning Andrew McDonald was misread). All 16 docs detect correctly; ready for upload.

## 2026-06 — Homework AI review (old-platform parity)
- `resident_engine/hw_ai.py` (OpenAI gpt-6-luna, Emergent key): on resident submit (pillar answer, or Life Pass homework reflection — reflection can now be updated while awaiting verification) a background review grades relevance (verdict + score), authenticity (+ verify questions), summary, and drafts a ~250-300 word reply.
- 5 styles: Pastoral, Mentor, Tough Love, Brotherly Advice, Congratulatory. Defaults by pillar: Spirit=Pastoral, Vocation=Mentor, Daily=Tough Love, Inner=Brotherly. Redraft in any style (POST /api/re/pillar-assignments/{aid}/ai-review). Stale pending (>2 min) re-kicks.
- UI: AIReview box above the staff response on Assignment cards; draft auto-fills the editable textarea; "Verify & send to resident".
- Open Resident button (OpenResidentButton) added to every resident row/header across cards (icon-only on phones).
- Tested: iteration_109, iteration_110 + tests/test_hw_ai_review.py 8/8.

## 2026-06 — Roadmap rebuild, Phase 1: C2C Baseline (30 questions)
- Old site (invoice-lag-rule preview) was asleep; built from migrated data (27 legacy c2c_baseline_records give the 30 titles/pillars). Prompts written by agent — user may edit wording.
- `resident_engine/baseline.py` (/api/re): questions, portal GET/draft PUT/submit (all 30: now 1-10, target ≥ now, why ≥ 20 chars), staff GET /residents/{rid}/baseline (current, history, in_progress). Record → c2c_baseline_records + re_residents.roadmap.baseline + baseline_completed_at.
- Web Resident Portal is GATED until baseline done (BaselineGate: intro → 30 questions → review → done summary). 14 of 38 active residents currently gated. Expo Life Pass app NOT gated yet.
- Staff Roadmap tab shows pillar averages, now→target (gap), why text, and in-progress count.
- Next phases: 1b narrated welcome tour (user to provide script, same guided-tour feel as live demo; AI can draft from resident tabs) → 2 AI roadmap milestones from gaps → 3 30-Day Stabilization + rules → 4 re-baseline.
- Tested: iteration_111 + tests/test_c2c_baseline.py 13/13.

## 2026-10-18 — Resident Welcome Tour (DONE, tested iteration_112)
- backend/resident_engine/welcome.py: 16-step ~4:15 narrated script (OpenAI tts-1-hd "coral", cached in object storage nex-engines/welcome/w1/*). Endpoints: GET /api/re/portal/resident/welcome, GET .../audio/{i}, POST .../seen (re_residents.welcome_seen_at).
- Frontend: components/portal/welcome/WelcomeTour.jsx + MockPortal.jsx. Shown before Baseline/portal to every resident until seen once; first run unskippable (Next unlocks after narration), tap-to-start; replay anytime from More tab.
- Wording: "Commitment to Career" (never "Cradle to Career").

## 2026-10-18 — 10-Step Impact Flow (DONE, tested iteration_113)
- Replaced the business "10-Step Revenue Flow" on /admin (Tier 2) with "10-Step Impact Flow · Resident lifecycle" (demo page keeps the business flow).
- backend/resident_engine/impact_flow.py: GET /api/re/impact-flow (staff), PUT /api/re/impact-flow/daily-cost (super admin; app_settings key impact_flow).
- Placement = first unmet gate: 03 room/bed, 04 docs signed + welcome tour watched, 05 rent/billing set, 06 Baseline, 07 Phase I, 08 Phase II, 09 Phase III, 10 graduated; referrals 01/02 (par_referrals). Money: cost to serve = days × daily cost (user must set), earnings (fin_paychecks), savings (fin_transactions savings bucket).
- Backlog: alumni follow-ups (30/90/365) for step 10; sponsor/grant funding data for step 05.

## 2026-10-18 — Go-live prep (preview DB)
- Refreshed all data from the old site (legacy_refresh → bulk residents → landlord). Purged 60 TEST-marked records via scripts/purge_test_data.py (re-run at cutover). See MIGRATION.md cutover order.
- Pending user review: invoice_precedence duplicates (3), "john doe" archived resident (likely test), Z-WILL SMITH shows as "WILLTEST SMITHTEST" on old-site records (kept per user choice).

## 2026-10-18 — Archived residents hidden from staff work (DONE, iteration_114)
- Helper resident_engine/archive.py archived_ids()/not_archived(). Applied to: pillar-assignments, pillar-health, NEX-OS pillar KPIs, paychecks (not view=archived), savings requests (fin + lp admin queue), rent-roll/program-fees, campus checkout board/recent/history + counts, scheduler events (all-archived residents), Problems (already). Per-resident (resident_id=) calls still return history.
- Impact Flow step 10 graduates have no "next" task.

## 2026-10-18 — Weekly review moved to Weekly Check-In
- Removed per-row REVIEW button from Pillar Board. Weekly Check-In header now has a REVIEW button (re-ck-review-btn) next to "awaiting review"; it lights up once a resident is picked in the new check-in form and opens the same ReviewPanel (3/7/14/30-day AI review, save as touchpoint). Generic hooks: WorkflowContent cfg.HeaderAction, WorkflowForm onPick.

## 2026-10-18 — Weekly Check-In auto-fill, review gate, counting & cost (DONE, iteration_115 + fixes)
- GET /api/re/checkins/prefill: income/savings from latest non-voided paycheck (hours typed by case manager specialist), review status, last counted / counts-from.
- Submit requires a saved weekly review (re_resident_reviews) dated within the 7 days up to the check-in date.
- Counted = no other counted check-in within 7 days either side. Each counted check-in: $30 program cost = $15 case-manager pay (fin_session_payouts draft, source weekly_checkin → SA approve → pay) + $15 in-kind. Voiding the payout un-counts the check-in. Check-in date locked after submit.
- Finance card cap_fin_06 shows check-ins counted, cost and in-kind totals.

## 2026-10-18 — Check-In Board + resident weekly questions (DONE, iteration_116)
- backend/resident_engine/checkin_board.py: 10 multiple-choice reflection questions (2 per pillar + 2 trajectory, scored 4..1 → 0-100), resident GET/POST /api/re/portal/resident/weekly-questions (once per 7 days, re_checkin_answers), staff GET /api/re/checkin-board (tiles + rows, active only).
- Weekly Check-In window: Board tab (default, CheckinBoard.jsx) + Check-ins tab; row "Check in" opens the form prefilled for that resident. Portal Home card WeeklyQuestions.jsx.

## 2026-10-18 — Full test-data scrub (549 records)
- scripts/purge_test_data.py deep scan (see MIGRATION.md). Ledger balances rebuilt (e.g. Adam Watts). QA SA login kept; doc_library uploads relabelled "TEA Admin". Testing agents must clean up after themselves; re-run the purge after test runs.

## 2026-10-18 — Check-in questions in staff form + Rent/Case management paid
- New check-in form shows the 10 multiple-choice questions (CheckinQuestions.jsx, GET /api/re/checkin-questions); specialist asks the resident and taps answers; saved on the check-in (answers, answers_score) and as that week's re_checkin_answers (source staff). Pre-selects the resident's own portal answers from the last 7 days.
- Rent paid / Case management paid fields auto-fill from the latest paycheck split (rent, case_management).
- Not yet: answering questions when editing an existing draft (only on create).

## 2026-10-18 — Impact Flow v2 (user's own 10 steps) + Triage questionnaire (DONE, iteration_117)
- Steps: 01 Referral In · 02 Triage Review (3 PMCs: will.s@, andrew.m@, heather@ — triage.py PMC_EMAILS) · 03 Intake & Placement · 04 Documents & Portal · 05 Vocation Readiness · 06 On the Job (first non-outside-income paycheck + PMC job_signoff) · 07 Phase II · 08 Phase III · 09 Career Focus (staff mark career_ready) · 10 Own Place & Leadership (staff mark moving_out + graduates).
- re_triage_assessments (8 MC questions + recommendation + notes, one per PMC per referral). Endpoints /api/re/triage/*, /api/re/impact-flow/residents/{rid}/mark/{job_signoff|career_ready|moving_out} (POST/DELETE).
- Tests needing PMC auth: mint JWT via server.create_access_token(id, email) — never use their passwords.

## 2026-10-18 — Tier 3 placeholder + resident money-line admin (DONE, iteration_118)
- /admin: new Tier 3 "10-Step Flow · Labels coming" (TenStepPlaceholder.jsx, 10 empty cards) — WAITING ON USER LABELS; Modular Capabilities is now Tier 4.
- finance_engine/row_admin.py: SA-only PATCH/archive/unarchive/DELETE(confirm=DELETE) /api/fin/rows/{ledger|savings|expense}/{id}; archive excludes from balances, balance_after rebuilt; deletes logged to sys_deletion_log. Financial tab shows Active/Archived/All chips + Edit/Archive/Delete per line (RowTools.jsx).

## 2026-10-18 — Tier 3 Resident Dashboard (DONE, iteration_119)
- resident_engine/resident_dashboard.py GET /api/re/resident-dashboard: 18 Sanctuary pills (Pillars: verification, assignment, 4 pillars, weekly review · Finance: rent, money dashboard · Schedule: next-week schedule, weekly check-in · Campus: room, on property, room ready today, intake, incidents, memos, portal) with need/done lists + Needs Help score; ResidentDashboard.jsx cards by engine, side sheet with Open Resident + Go to engine.
- Gaps vs old spec: no Staff Memo data in new platform (pill omitted), Room Ready sweep on/off switch not built (pill always shown), Money Dashboard red rule (missed self-reported payday) not built — yellow rule only, Work-Ready checkbox + C2C roll call not included.

## 2026-10-18 — Bulk money-line actions + slim engine bar (DONE, iteration_121)
- POST /api/fin/rows/{kind}/bulk-archive & /bulk-delete (SA, DELETE confirm); BulkBar in RowTools.jsx with per-line checkboxes on ledger/savings/expenses.
- VerticalSelector: slim fixed engine bar (nds-vertical-slim) appears under the header once the selector scrolls out of view.
- Dashboard Memos card now reads re_memos (Memo Board), not legacy resident_memos (iteration_120).

- 2026-10-18: Resident Finance tab — bulk bar moved inside expanded Ledger/Expense lists; Archive/Unarchive act only on ticked rows (counts shown); new POST /api/fin/rows/{kind}/bulk-unarchive. Restored 6 Amy Cook loan lines archived by mistake. Tested iteration_122.
- 2026-10-18: CONFIRMED by user — Tier 4 = the existing Modular Capabilities cards. Nothing to build; removed "Build Tier 4" from backlog.
- 2026-10-18: Scheduler calendar defaults to "My schedule" (only events/tasks I am assigned to). Filters Staff/Residents are now multi-pick chips (+ Add…) to overlay others; people reset to me on every open; /api/sch/events staff_id & resident_id accept CSV (OR union), /api/sch/tasks staff_id CSV. Tested iteration_123.
- 2026-10-18: Mobile no-sideways rule (pilot on Scheduler New event/New task): CompactWindow body overflow-x hidden + pan-y only; fields 16px on phone screens (stops iPhone zoom-on-tap drift); date/time fields capped to width; viewport-fit=cover. Awaiting user phone check before rolling the "split crowded screens into own sub-screens with Back/Complete" rule to other screens.
- 2026-10-18: Mobile no-sideways rule app-wide: global @media(max-width:1279px),(pointer:coarse) CSS in index.css (overflow-x clip, 16px fields, dialogs capped to screen width), PortalScreen phone-screen, campus roster row fix, previews/NDS/ROI headers wrap, engine slim bar = dropdown on phones, SA/invoice/finance tab strips wrap, arrange grip moved bottom-right, activity date no clipping. Audit iteration_124. REMAINING: ~12 data tables still swipe sideways inside their own box on phones (Life Pass log, Fin reports/recap, Docs, Pillar board, Weekly check-in, users, sms, transactions, pillar-health) — awaiting user decision to convert to stacked cards.
- 2026-10-18: Phone/tablet pack: (1) Swipe-from-left-edge back + Esc via lib/backStack.js (CompactWindow, PortalScreen, SubScreen). (2) Tablets always full screen (compactLayout panel=false). (3) SubScreen/PhoneMenu/PhoneSections (components/nds/SubScreen.jsx), usePhone (<768px): Resident file tab menu, Financial tab section menu, Event/Task form picker tiles w/ Complete, Check-in questions one-per-screen + review screen, Landlord invoicing filter screen/new invoice screen/detail menu. (4) lib/phoneTables.js + CSS: all thead tables -> stacked cards on phones, key cols visible, More/Less strip. Tested iteration_125 + fixes (td width auto, invoice line grid, KEY regex, first-cell wrap, Back inline, review close hidden).
- 2026-10-19: REVERTED the phone/tablet pack (swipe back, tablet full screen, split sub-screens, phone table cards) at user request ("too split, too much work to get places"). Restored files to commit 3607c69; deleted SubScreen.jsx, backStack.js, phoneTables.js. Kept: no-sideways rule (global CSS) + InvoiceForm line-row wrap. USER RULE: on phones only stop left-right drift; do NOT split screens into sub-menus.
- 2026-10-19: Resident file on phones/tablets (compact layout): tab strip replaced by 13 home-style colour cards (ResidentCards.jsx) with live status from GET /api/re/residents/{rid}/cards (resident_engine/card_summary.py, scoped via resident_for). Tap card -> tab content unchanged, in same window, "All cards" link back (scroll position restored). Desktop unchanged. Tested iteration_126 (+tz fix, scope, future check-ins ignored). NEXT: user wants this card style across the whole app on mobile, one screen at a time.
- 2026-10-19: Tabs->cards on phones/tablets extended via shared components/nds/TabCards.jsx (useCardTabs, CardDeck, CardsBack; 1 col phone / 2 col tablet): Pillar resident (4 cards w/ live counts), finance DetailShell (savings/penalties/paychecks/vendor), payout, invoice, ledger detail, SA Controls, Docs Center, Doc assignments, Console accounts, Card settings, Quick forms. Filter tabs untouched. Desktop unchanged. Fixed Pillar "All pillars" reopening focused resident (SinglePillarContent focus applied once). Tested iteration_127.
- 2026-10-19: Documents > Who's missing what redesigned (all devices): one card per document (waiting count, X of N done bar, amber/green bar); tap card -> list of people still needing it (Show everyone toggle), tap a name -> inline Remind/Excuse/Send/View panel. No wide table. GridTab.jsx.
- 2026-10-19: Calendar on phones/tablets opens on 7 cards (5 event categories w/ this-week counts -> type checklists; My schedule -> people/location/from/to; My calendar -> normal calendar w/o sidebar). Desktop unchanged. Filters.jsx split into TypeChecklist/ScheduleFields. Tested iteration_128 (+local-date today fix, week error state).
- 2026-10-19: Resident Engine card "Resident Portal" (cap_re_portal_as -> window re_portal_as, RePortalAsContent.jsx): any staff picks an active resident -> POST /api/re/residents/{rid}/portal-session mints rs_ token (source staff_session, 4h expiry, does not revoke resident links; magic-link reissue skips it) -> live portal in iframe with gold "Viewing as" bar + Exit (DELETE /api/re/portal-session, also on pagehide keepalive). Writes recorded as staff: ACTING contextvar set by middleware (server.py _portal_staff_audit) -> every non-GET logged in re_portal_staff_actions; resident_actor/portal_who, memo portal_reply, Life Pass leave/return, expenses, room-ready, weekly answers, finance actor (kind+on_behalf_of), doc signing (signed_on_behalf_by) stamp staff. Staff views skip resident side effects (homework assigned->pending, welcome seen). Tested iteration_129/130 + lp memo fix verified by curl.
- 2026-10-19: Staff portal view bypasses the welcome tour (GET welcome returns seen=true for staff sessions) without marking it seen; residents still get it on first open. Verified by curl.
- 2026-10-19: Resident file: removed Next 7 days banner; Edit buttons (EditToggle in ui.jsx) on Vocation (PATCH /re/residents/{rid}/vocation, edits log), Phase (form hidden until Edit), Notes (PATCH case-notes w/ history), Check-ins (PATCH check-ins), Reviews (new PATCH /re/residents/{rid}/reviews/{id}), Documents (new PATCH /re/documents/{id}, PHI types force is_phi), Roadmap answers (new PATCH /re/residents/{rid}/baseline/answers; edits C2C record + roadmap.baseline snapshot, or legacy snapshot). No Edit on Calendar/Life Skills/Memo/Financial/Archive. Tested iteration_131/132.
- 2026-10-19: Resident file Calendar tab now embeds the Scheduler calendar (SchCalendarContent residentId=..., locked: no filters/cards/tasks, month/week/day + New event prefilled with the resident via openEventForm residentIds). Self-tested desktop+phone.
- 2026-10-19: LIVE messaging ON: new Resend key + SENDER_EMAIL notifications@theexchangealliance.com (domain verified; test email 200), SMSGate cloud creds (device samsung/a17xsq online; test SMS sent to owner). iteration_133 backend 7/7. Open: ADMIN_ALERT_EMAILS still will.smith@hoh2life.com.
- 2026-10-19: Brand separation (TEA vs Next Engines): sandbox re-themed into TEA Partnership Demo (presets government/faith_nonprofit/business, 6-step impact flows, TEA coaching/tiles, header), share email copy = Partnership Walkthrough; NexEngines funnel routes (/demo,/demos,/new-brief,/engines,/program,/pricing,/founder) redirect to /sandbox; home demo links -> /sandbox; NEX wording renamed across privacy, checkout, response/micro-landing, CRM defaults, finance PDFs/filenames (TEA-*), SMS/email subjects; single "Technology by Next Engines" credit (home footer + privacy). Tested iteration_134 + copy fixes. OPEN: tax package cover letter still describes "two-member LLC 50/50" (Next Engines facts) — confirm with owner; ADMIN_ALERT_EMAILS still hoh2life.

- 2026-10-19: Partner Demo (/sandbox, /admin/sandbox, backend sandbox.py, /api/admin/sandbox/share email/SMS, share card in Previews, tests) DELETED. Home page "Live Demo"/"See it live"/"See it Live" restored to https://nexengines.com/demo/exchange-alliance/preview (new tab). Old /sandbox, /demo, /demos, /new-brief, /engines, /program, /pricing, /founder and unknown public URLs now redirect to /. Other TEA renames kept.

- 2026-10-19: Admin alerts -> will.s@theexchangealliance.com. Tax cover letter: removed "two-member LLC 50/50" + "50/50 split" text (entity details pending from user). Live Demo tap counter: POST /api/track/demo-click {source: menu|hero|footer} (public), GET /api/admin/demo-clicks/stats (auth), DemoClicksCard on /admin Tier 1. NEXT: user will paste full website spec to recreate old site exactly (hoh2life names/emails -> theexchangealliance).

- 2026-10-19: Public site = legacy old-site source (frontend/src/legacy). "/" now renders legacy Landing (isLegacyPath includes "/"), /home -> /. All hoh2life.com refs -> theexchangealliance.com (will.smith -> will.s), Rob Hatch/NEXENGINES line removed, Security page "NEXENGINES" removed, audit panel URL theexchangealliance.com/admin/audit-mode. Hero wordmark tri-colour per spec. Header nav nowrap + hamburger below xl. Footer anchors #journey/#alliance added, Become an Employer -> /employers. UCMS panel mobile overflow fixed. Demo click beacon in legacy Header/Hero; 30s per-IP throttle. Spec saved at /app/memory/PUBLIC_SITE_SPEC.md. Tested iteration_135. Old new-design HomePage.jsx is unused.

- 2026-10-19: Footer + Privacy/Terms/HIPAA address = 7433 Springside Drive, Myrtle Beach, SC 29588 · EIN 43-2209994 (from IRS CP575, THE EXCHANGE ALLIANCE, Form 1120). Tax package PDF rewritten for TEA corporation (no K-1/partner wording). Final old-site data refresh done (see MIGRATION.md). qa.sa@ test login still exists — remove at cutover if user agrees.

- 2026-10-19: Resident Life Pass PIN visible to staff with new permission view_resident_pin (Users & roles toggle; SA has all). PIN stored as pin_hash + pin_enc (AES) from now on; PINs set before this show "reset it to see it here". GET /api/re/residents/{rid}/lifepass-pin returns can_view_pin + pin. UI LifePassPin.jsx data-testid lifepass-pin-value / lifepass-pin-unknown.

- 2026-10-19: Vocation Track (resident_engine/vocation_track.py): 25 tracks/7 categories + 4 phases (from user text). Portal Program tab tiles Vocation Track + Study Work (placeholder until track content is built "in parts"). Pick saves vocation.track_id + trade_track (+edits/history, entered_by_staff when viewing-as). Staff VocationTrackPanel in Vocation card: select + phase checkboxes. My Roadmap shows track phases. Manual trade_track edit clears track_id. Tested iteration_136. NEXT: build each track roadmap content + Study Work in parts with user.

- 2026-10-19: Bulk Resolve/Close for incidents (SA): generic WorkflowBulk.jsx (cfg.actions bulk:true) wired in WorkflowContent (row checkboxes, select-all for current filter, selection clears on filter change, confirm >20). Added GET /api/re/sanctuary/incidents/{iid} (detail view was 404). Tested iteration_137.

- 2026-10-19: Library signing pop-up SignWizard.jsx (blanks deduped by label across all pending docs, one at a time; adopt script signature once; signs all). Auto-opens in SignList; Home banner home-docs-banner. PMC signatures always: certificate page adds PMC block for any of the 3 missing on a doc. PMC script stamp size 22pt max. Website Portal Login links (header/mobile/footer gateway/UCMS) -> /login chooser (Staff/Resident/Partner). Tested iteration_138/139.

- 2026-10-19: Resident docs never auto-sent because all library docs had ready=False (auto-detected fields never "Saved"). Removed ready gate from ensure/required_ids/send, so every active required resident-audience library doc (10) appears in each resident portal on visit. Blanks labelled "(If ...)" are optional in the wizard.

- 2026-10-19: Resident weekly check-in questions are read-only in portal (POST 403 unless staff viewing-as; staff record answers in staff check-in). SignWizard adds a Read step per document (must scroll to "End of document" sentinel after pages load, IntersectionObserver) before Adopt signature. Tested iteration_140 + self-check.

- 2026-10-19: Resident->staff memos: portal "Write to a staff member" (all staff dropdown, QA excluded), POST /api/re/portal/memos, GET /api/re/portal/memo-staff; staff texted (users.mobile_phone_number) on new memo and on resident replies (both /re/portal and /lp portal reply paths via notify_staff_of_reply). Tier 3 "Who needs what" sheet: per-resident "Fix here" opens the exact part of the file inline (ResidentFixPanel.jsx). Recent Activity moved below Tier 4. Tested iteration_141. When testing memos, rename staff mobile_phone_number to _bak_mobile first (SMS live).

- 2026-10-19: Pillar cards Fix here now uses PillarFixPanel.jsx: per pillar shows plain state + ONE action (Assign next week via POST /re/residents/{rid}/pillar-assignments when never assigned or verified >14d; Verify via POST /re/pillar-assignments/{aid}/staff-response with 250-char counter when resident_submitted; waiting note when pending). pillar_verification/assignment show all 4; case_mgmt etc show that pillar.

## 2026-06 Pillar dashboard waiting logic
- Pending (assigned, awaiting resident) pillars are hidden from Pillar Verification and per-pillar cards; resurface as "Overdue" after 7 days (WAIT_DAYS in resident_dashboard.py). Resident submissions return to Need Action for staff review.
- Dashboard card sheet now refreshes live after a Fix Panel action.
- Pillar Verification card = only resident_submitted (awaiting staff reply); stale >14d moved to Pillar Assignment; overdue only on per-pillar cards. PillarFixPanel filters rows by card mode. selected_option object render crash fixed (iteration_142).
- Dashboard PillarFixPanel verify rows now include AIReview (5 styles, auto draft, redraft) — tested iteration_143.

## 2026-10-20 Resident Labor Invoice (old-platform parity)
- backend/finance_engine/labor_invoice.py: GET /api/fin/labor-invoices/prefill?vendor_id (vendor bill_rate or last line rate + suggested residents), POST /api/fin/labor-invoices (reg/OT hrs per resident, OT 1.5x, status approved, flow receivable, kind resident_labor, 8-hex number, due +15d, reportlab 2-page PDF matching #90B32E31 incl. fixed Billed-by block, tamper seal) stored as invoice document. Invoice only (no paychecks), no email.
- Vendors: bill_rate + tax_id fields (editable in Vendor profile). Core Linen rate auto-saved 14 on first invoice.
- UI: Invoices list "Resident labor invoice" button -> LaborInvoiceForm.jsx. Tested iteration_144.
- 2026-10-20: Invoices: Delete for drafts (DELETE /api/fin/invoices/{id}), Void only for non-drafts. Labor invoice lines added by selecting a resident (no suggestions); each line reg/OT hrs + pay rate + bill rate (vendor defaults bill_rate/pay_rate); line_pay/agency_overhead + invoice total_pay/agency_margin shown to staff only, never on PDF. Tested iteration_145.
- 2026-10-20: Paycheck Review default tab "Owed from invoices" (finance_engine/paychecks_owed.py: GET /api/fin/paychecks-owed, POST /{line_id}, POST /bulk/create-all, POST /{line_id}/dismiss). Owed = invoice line with line_pay, active resident, no non-voided paycheck (line.paycheck_id); legacy lines matched to existing paychecks (invoice #, same amount within 30d, or week overlap>=4d; line-linked paychecks excluded). Default split rent 175 / CM 125 / rest checking. OwedPaychecks.jsx. Tested iteration_146 + legacy match fix.
- 2026-10-20: Weekly check-in fix: dashboard Weekly Check-In side panel now opens the WEEKLY check-in workflow (re_checkins, filtered to the resident) instead of the daily tracker (root cause of "2 check-ins not registered" — confirmed in prod they went to re_check_ins). Card shows latest check-in + state. New rule: submit requires all 9 profile areas (Pillars, Weekly Review, Schedule, Paychecks owed, Rent, Incidents, Memos, Room, Intake) complete OR noted (>=5 chars); GET /api/re/checkins/{id}/areas, PATCH /area-notes; snapshot area_review on submit. compute_pills() extracted in resident_dashboard.py; money pill now uses owed_rows. Tested iteration_147.
- 2026-10-20: Check-in draft screen = Questions (DraftQuestions, edit 10 answers) -> "Still to do" (CheckinAreas: 10 areas incl. questions; each incomplete area has "Complete it" inline fix via AreaFix.jsx [pillars/review/schedule/paychecks/rent/incidents/memos/room/intake] or a note, notes auto-save on blur and are flushed before Submit via action.before) -> Submit -> DraftExtras (cfg.After). Completed areas collapsed. Tested iteration_148/149.
- 2026-10-20: Dashboard Weekly Check-In Fix here -> WeeklyCheckinFix.jsx: opens resident draft directly, else shows last check-in + "Start this week's check-in" + Still-to-do preview (GET /api/re/checkins/areas-preview). Draft now has employment/mood selects. Tested iteration_150.
- 2026-10-20: Sit-Down Session (window kind re_session, windows/session/SessionContent.jsx; StartSessionButton on dashboard sheet rows, Campus Residents rows, resident profile header). Steps: Conversation (employment, mood, 10 questions) -> Money (paychecks, rent) -> Work schedule -> Pillars -> Life (incidents, memos, room+intake) -> Weekly review -> Submit. All steps always shown; each area inline fix (AreaFix) or note; reuses/creates the week draft (idempotent). Dashboard cards kept. Tested iteration_151/152.
- 2026-10-20: Session Money step has StaffLogPaycheck (same as portal Log paycheck; POST /fin/paychecks then PATCH verify = counts right away). Resident Ledger shows LEDGER_BUCKETS only: Payroll, Rent(escrow), Case Management(program_fee), Loan, Cash in Hand, Savings, NCN(penalty); payout/overhead hidden (data kept). Labels renamed app-wide via BUCKET_LABEL. Tested iteration_153.
- 2026-10-21: TimeRangePicker (sch/TimeRangePicker.jsx, tap start+end or drag, touch-pan-y) used in Scheduler event form (AvailabilityStrip always visible) and WorkWeekEditor (portal + staff mode). Session Work step = staff WorkWeekEditor next week -> PUT /api/lp/residents/{rid}/work-schedule; saves re_work_weeks marker; dashboard schedule pill reads re_work_weeks too (legacy collection had no writer = old glitch). Session items: Fix with me (POST /api/re/checkins/{id}/areas/{key}/help) + Is this a glitch? (/diagnose; complete items short-circuit; glitch -> sys_glitch_reports -> Problems Inbox system_glitch, resolve POST /api/problems/glitch/{gid}/resolve). Fixed _review_ok ET window. Tested iteration_154.
- 2026-10-21: Live "Reconcile with me" (finance_engine/reconcile.py GET /api/fin/residents/{rid}/reconcile + POST /explain; ReconcilePanel.jsx in Financial tab replaces stale migration Gap box). Compares paychecks/balances as of old-portal snapshot (legacy, created before portal_fetched_at, or legacy_backfill), loan as owed; all-null old_portal -> no panel. Duplicates (keep verified/invoice-backed), pending, Log missing paycheck (backfill), all paychecks edit. Must reach $0.00. 19 real mismatches remain. Tested iteration_155.
- 2026-10-21: New pillar structure: startup migration legacy_pillars_reset_v1 archived all 557 pillar assignments + 913 pillar homework (archived, legacy, archive_reason legacy_pillars), everyone restarts at Week 1; all pillar queries exclude archived; archived legacy pillars cannot be submitted/verified; Archive Center shows Legacy badge. Session Pillars step: Assign all 4 (POST /api/re/residents/{rid}/pillar-assignments/assign-all, only when all 4 free). Tested iteration_156.

## 2026-06 · Clear as mistake (super admin)
- `resident_engine/mistakes.py` + `/api/re/mistakes*`: SA-only "Clear as mistake" on every alert (Resident Dashboard Need/Done rows, every Sit-Down Session area). Voids the records behind it (rent rows archived + out of balances, owed invoice lines dismissed, incidents/memos/intake archived) with a required reason; record-less alerts (and pillars) get a 7-day override. All clears are logged in `re_mistake_clears` and restorable (panel history + Archive Center "Cleared mistakes").
- Migration `pre_movein_rent_clear_v1`: voided all 38 rent rows whose period started before the resident's move-in date (the 2026-05-01 batch). Rent generation now skips residents who move in after the period ends.
- Tested: iteration_157 (backend 19/20 → pillar bug fixed: pillar clears now use the override, not archiving assignments).

## 2026-06 · Ledger correction (Edit layout) + session Loans
- Ledger correction on verified paychecks opens inline in the same form as Edit (dates, employer, gross, split). Only the bucket differences post as correction rows (`POST /api/fin/paychecks/{id}/correct-split`, SA only, verified only).
- Loans (`finance_engine/loans.py`, `/api/fin/loans/{rid}`): add to the loan or record a repayment with a note, ONLY inside an open sit-down session (draft check-in id required). SA, or staff given the new `manage_loans` permission on the permissions board. The loan row sits in the correction form (SA); staff with the permission get a "Loan" button on verified paycheck cards. There's no loan history in the session.
- The Financial tab loan tile shows "$X owed". Tested: iterations 158–160.

## 2026-06 · Session ledger = money that moves
- `/api/fin/residents/{rid}/ledger?scope=` session|ledger|fees|all. Session ledger shows only paycheck splits, savings, loan and penalties (no program-fee breakdown rows, nothing excluded from balances). The Financial tab outside a session has a separate "Program fees" section.
- Penalties to verify (Session Money step): penalty-bucket charges get added to the loan (or waived) with a note, inside a session (`/api/fin/loans/{rid}/pending`). Needs manage_loans or SA.
- Migration `purge_legacy_deleted_v1` deleted 1,574 rows the old platform had already deleted. `scripts/legacy_fin_import.py` now skips deleted docs. Tested: iteration_161.

## 2026-06 · Loan lines on paychecks
- Loans added or repaid from a paycheck (in a session) store `paycheck_id` and push a money-trail entry. GET /api/fin/paychecks returns `loan_lines`, and each card shows "Loan +$X added · note · who · date".
- Startup link: 19 legacy "Paycheck arrears · pay period X" loan rows are tied to the paycheck whose period ends on X. Tested: iteration_162.

## 2026-06 · No staff sign-in lockout
- POST /api/auth/login no longer locks accounts after wrong passwords (the user asked for no lockout at all). A correct password always works. Disabled accounts are still blocked.
- A successful password reset (email link) now clears any old lock record. All existing lock records were cleared.
- The 4-digit quick-PIN sign-in still has its 5-try / 15-minute limit. It never blocks password sign-in.

## 2026-06 · All staff see all residents
- Owner decision: staff with the case_manager permission see every resident, not just ones assigned to them. Before this, 0 of 126 residents had a case manager assigned, so Heather and Andrew saw an empty list. `resident_scope` returns {}, `scoped_ids` returns None, and the list_residents / staff_resident filters were removed.

## 2026-06 · Search/sort on resident lists + NCN
- `components/nds/ListTools.jsx`: name search and sort tabs (Most urgent default, Name A–Z/Z–A, Newest/Oldest when the list has dates, Most owed on money lists). Used on Resident Dashboard sheets, Check-ins board, Pillar board, finance rosters, Rent roll / Program fees, and the Problems inbox. Each list always opens on Most urgent.
- NCN on incident reports: `POST /api/re/sanctuary/incidents/{iid}/ncn` charges a $10 restitution per resident. The charge waits in "Penalties to verify", then goes to the loan at the next session. Scoped by inc_scope; the panel only shows for SA or case managers.
- "Demerit" is renamed "NCN" everywhere staff see it (the data key stays `demerit`). Recording an NCN in Conduct also charges $10 restitution; voiding it removes the $10 if it hasn't reached the loan yet. Tested: iteration_163 plus a curl check.

## 2026-06 · Reconcile snapshot fix + savings repair
- reconcile.py: compares only paychecks created on or before the old-portal snapshot, plus legacy_backfill ones. Before this, legacy paychecks imported after the snapshot were counted in gross/rent/CM but not in savings or loan.
- Migration `savings_repair_v1` (runs on startup): reverses repeated legacy auto-savings fanout deposits created after each resident's snapshot (12 in preview), and posts missing split savings for post-snapshot legacy paychecks (1 in preview, Jeffrey Childers +$60).

## 2026-06 · Custom roles + partner portal gating
- `backend/roles.py` + `/api/roles` (SA only): create a role (title, for staff or partners), pick its permissions (and, for staff, which desktop cards they see), and assign people. Staff role permissions merge into staff_permissions in get_current_user and every login payload; visible_cards filters usePlacedItems. Restricted users also lose empty engine tabs and the Tier 1/Tier 2 money KPIs. Partner roles replace the partner-type defaults (SA overrides still win).
- A "Leadership" staff role is seeded with all staff permissions. New staff permissions: ledger_corrections, clear_mistakes, void_ncn (previously SA only).
- Partner portal: new permissions view_schedule, view_tasks, view_documents (on by default) gate the Schedule, Upcoming, Tasks and Documents sections and their endpoints (perm_dep).
- UI: SA Controls window → Roles tab (RolesBoard.jsx). Tested: iterations 164–165.

## 2026-06 · People moves + partners on the TEA desktop
- `people_moves.py` (/api/people): "Move to…" adds a staff member, partner or resident as another type. Both records stay active and linked (linked_accounts is transitive). Staff and partners get an SA-typed temp password (staff must change it); residents get a mobile number and a 6-digit PIN. Allowed for SA or the move_people permission. The Roles board can assign many people at once.
- Partner desk: /partner/login → POST /api/auth/partner-desk swaps the partner token for a desktop JWT on a shadow users doc `par-<id>` (role partner_user), then routes to /admin. The old /partner portal now redirects to /admin.
- Partner cards = partner role cards (default cap_00, cap_sch_01, cap_doc_center) + per-partner extra_cards (Console Partners → "Cards"). view_resident_profile → case_manager; access is limited to assigned residents (par_assignments).
- Enforcement in get_current_user: partner_path_ok blocks admin/money/problems/intake/properties APIs (finance only with a cap_fin card). partner_resident_ok rejects any unassigned resident id in the path, query or JSON body. resident_scope now uses $and. Resident lists, the dashboard, check-in board, pillar board, impact flow, scheduler meta/events and calendar people are scoped.
- Known: entity-id routes (e.g. a note id) aren't cross-checked against the resident. Card counters and Tier 1 are org-wide. Tested: iterations 166–168.

## 2026-06 · Passwords retired → email/phone + 6-digit PIN or Google
- `pin_auth.py`: POST /api/auth/sign-in (email → staff → partner desk → resident; mobile → resident → staff) with a 1-minute wait after 5 wrong PINs. Keys use the normalized number. POST /api/auth/pin-code/request|verify sets the PIN on every account with that email (60s resend limit; SMS to resident phones too).
- Google exchange now also signs in partners and residents (emails already on file only).
- 410 for /auth/login, /par/auth/login, /auth/forgot-password, /auth/reset-password, /auth/pin/login. Console "reset" clears the PIN and emails set-up instructions; new-staff invites explain the PIN set-up. People moves no longer need a temp password.
- UI: SignInPage on /login, /admin/login, /partner/login. Removed the must_change_password redirect and ChangePasswordCard. Tested: iteration_169 + curl re-check of the phone-format fix.

## 2026-06 — Partner assignments + Partner Welcome
- Partner Directory > Assignments tab: "Assign residents" (search + multi-select picker of unassigned active residents), "Unassign" per active row, "Assign program-wide" for org ambassadors. Uses /api/par/assignments (POST, PATCH /{id}/end).
- Partner Welcome: 12-step narrated (OpenAI TTS nova, cached in object storage) sales-style tour from user's script (Demerit -> NCN). Backend partner_engine/welcome.py (/api/partner-welcome, /audio/{i}, /seen -> par_partners.welcome_seen_at). Frontend components/nds/partnerWelcome/*; blocking gate in NexEnginesCoreLayout for partner_user on first sign-in (must hear every step); replay via header "Welcome" button.
- Tested: iteration_170 (100%).
- Pending: partner counters program-wide, hide card edit tools for partners, ID-based scoping leaks, Partner Preview for SA, assign from resident profile, partners currently see Tier-1 Live KPIs/LIVE-SANDBOX toggle (confirm intended).

## 2026-06 — Partner Document Library
- Documents card for partner_user: new "Document library" tab (PartnerLibrary.jsx): partner's own signed docs (view/download) + resident docs (signed + awaiting) for assigned and referred residents (chips Assigned / Your referral / Program-wide access), sorted by resident, search.
- Backend packs.py: /api/docs/me now maps partner_user -> partner-kind requests (partners can sign partner docs on the desk); new /api/docs/partner-desk/residents and /{qid}/file (scoped). Tested iteration_171 (100%).

## 2026-06 — Referral Questionnaire (partner intake)
- Intake Form card: tabs "Intake (staff)" + "Referral questionnaire" (partners see only the questionnaire; cap_re_intake added to DEFAULT_PARTNER_CARDS; agency_caseworker now has submit_referrals by default).
- 8 sections from the user's PDF (partner_engine/questionnaire_schema.py); Demerit -> NCN. PHI (sections 2-4, SSN last4, license #) Fernet-encrypted. Drafts; editable until referral leaves "submitted".
- Submit creates/updates par_referrals; referring official types signature; applicant gets SMS link -> public /consent/:token (14-day TTL). Section 8: 3 PMC leads approve/reject with typed signature + final notes (SA/PMC).
- Convert referral -> resident copies answers into re_intake v2 (personal + encrypted health), links questionnaire.
- Tested iteration_172 (backend 17/17; consent route fix by tester). Post-test: value validation, token TTL, mobile step select, status labels.

## 2026-06 — Prospective-resident welcome (partner desk)
- 14-step narrated tour (partner_engine/prospect_welcome.py, OpenAI TTS nova cached) from user's script; 100-Point -> NCN; added "What we expect" step (fees, savings, One-Hour Rule, 6-to-10, NCN $10, testing, records consent).
- Frontend: generic NarratedTour (PartnerWelcome.jsx), ProspectScenes.jsx, ProspectWelcome.jsx; questionnaire WelcomeBar (Play for applicant -> records in_person; Text link -> SMS /welcome/:token public page, 30-day TTL, records own_phone); list "Resident welcome" preview + "Watched welcome" chip.
- Tested iteration_173 (100%). Post-test fixes: bad-link message, compact expect scene on mobile, copy.
- Known: SMS/consent links built from request Origin (CORS is "*"); consider PUBLIC_APP_URL env at deploy.

## 2026-06 — Sign-in opens on 3 choices
- /login, /admin/login, /partner/login all start on Staff · Partner/Referring agency · Resident. Staff/Partner: email + PIN or Google; Resident: mobile number + PIN (+ email code, + resident-help link). Backend /api/auth/sign-in takes optional `group` and only matches that account type.

## 2026-06 — Invites use PIN (no passwords)
- Partner invite / reset links -> /partner/set-pin?token= (old /partner/set-password links also open it). POST /api/par/auth/set-pin {token, pin} sets pin_hash + activates; page then signs in via /api/auth/sign-in (group partner) to /admin. Email copy updated.
- Staff create no longer makes a temporary password; email explains Get-a-code PIN setup. Console labels changed to PIN.

## 2026-06 — Finance Report rebuilt as monthly card flow
- fin_reports window -> FinFlowContent (components/nds/windows/finance/flow/*): month stepper May→now; stat cards Money in / out / Held / Loans outstanding (vs last month); Needs attention card; Pull a report card; 8 category cards (paychecks, fees, savings, loans, NCN, cash & escrow, payouts, archive) -> entry cards -> entry detail (where it came from: source record, linked entries) + SA fixes.
- Backend finance_engine/flow.py (/api/fin/flow, /months, /category/{key}, /txn/{id}, /txn/{id}/void|fix|move, /attention, /review -> fin_flow_reviews). Fixes post reversal + replacement rows (corrected_from / moved_from); reversals and mirror rows not fixable; can't move to archived residents; type/bucket home check. Category totals exclude void pairs.
- Reports: new "category" report + PDF export for every report (/fin/reports/{name}/pdf, reportlab).
- nex_os migration fin_report_flow refreshes cap_fin_15 label. TYPES correction label -> "Correction / reversal".
- Tested iteration_174 (backend 26/26, frontend after 2 tester fixes). Post-test fixes self-verified via curl.

## 2026-06 — Rent & case management dues (Finance Report card)
- finance_engine/dues.py: /api/fin/flow/dues?month= and /dues/{rid}. Owed = $175 rent + $125 CM per Friday-ending week from intake_date (to today/archive); paid = verified non-archived paycheck split.rent / split.case_management. Owed to landlord = rent collected − landlord-vendor invoice payments.
- Frontend Dues.jsx: home DuesCard, DuesView (totals, counts behind, resident cards, filters), DuesResident weekly cards. Tested iteration_175 (100% backend; minor UI fixes applied after).
- 2026-06: Org ambassadors can now also be assigned individual residents (backend restriction removed; Assignments tab shows "Assign residents" for every type plus "Assign program-wide" for ambassadors).
- 2026-06: Dues rule changed to pay-as-you-earn: only weeks with a verified (non-archived) paycheck are charged $175 + $125; paycheck counts in week received (self_reported_at ET → Friday). Any shortfall = behind (ceil weeks). Weeks with no paycheck show "No paycheck · not charged". Fixed date display off-by-one (day() parses YYYY-MM-DD as local). Tested iteration_176.

## 2026-06 — Finance Report Month / Week switch
- /api/fin/flow, /category, /attention, /dues accept ?month=YYYY-MM or ?week=<any date> (Sat→Fri week). /months also returns weeks (Fridays).
- Entries placed by effective date: paycheck rows → paycheck received date (self_reported_at ET; legacy imports use pay_period_end); others → created_at ET. Same rule in dues. Verified every live row lands in exactly one month and one week (1,749 rows).
- Frontend PeriodBar Month/Week toggle (persisted), "vs last week", short type labels (SHORT map), cards show effective date. Tested iteration_177 (critical lost-rows bug fixed after; coverage self-verified).


## 2026-10-22 — Landlord owed fix + weekly dues / Line of Credit
- Owed to landlord = rent collected from verified paychecks − all landlord checks (fin_landlord_escrow debits, incl. old portal), running balance to period end; expandable check list.
- Dues: rent $175 + CM $125 charged EVERY week from move-in to leave (incl. current week), regardless of paycheck.
- Deferrals: fin_dues_deferrals {resident_id, week, kind rent|cm}; POST /api/fin/flow/dues/{rid}/defer. Access: super admin or staff perm `defer_dues` (Roles builder).
- Weekly dues + defer toggles also on the resident profile Financial tab.
- "Loan/arrears/behind" renamed "Line of Credit" in UI and new ledger descriptions (old stored row descriptions unchanged). Ledger loan bucket labelled "Line of Credit · ledger"; dues-based total "Rent & CM Line of Credit".
- Tested: iteration_178, iteration_179.

## 2026-10-22 — Dues match old Invoice-Driven Ledger
- Dues source: employer labor invoices first (Friday after work week = friday(period_end+7); CM $125 first then rent $175, biggest line first; paid=settled else pending). Verified paychecks fill only weeks with no invoice and outside invoiced work periods. Non-zero old-site overrides set that week's amount.
- 169 old-site $0 overrides imported as deferrals (sys_migrations dues_overrides_as_deferrals_v1, source old_site_override) = 85 resident-weeks.
- Line of Credit = unpaid weeks (excl. pending/deferred) + loan-ledger rows other than arrears/reconciliation rows. Dustin Culberth = $720.66 (matches old site).
- Owed to landlord now uses settled rent from this model: $17,145.10 (was $13,815.61 on paycheck rent).
- Tested: iteration_180 (backend 56/56).

## 2026-10-22 — Inline paycheck edit + Needs-attention tools
- Entry detail paycheck card: "Edit paycheck" opens inline split editor (tithe, rent, CM, savings, cash) + Line of Credit add/repay; SA can change line of credit without an open session.
- Legacy paychecks whose old split never matched gross can be corrected as long as the unsplit leftover is unchanged.
- Needs attention: Edit / Archive / Delete on alerts (ledger lines, paychecks, invoices via archive center); old rent-roll "Rent overdue" alerts removed; archived records skipped.
- Tested: iteration_181 (+ follow-up fixes self-tested via curl).

## 2026-10-22 — First week free
- Move-in week rent + CM auto-deferred for every resident (fin_dues_deferrals source first_week_free; fin_dues_first_week marks seeded so an untick sticks). 104 residents affected (27 active), 207 deferrals added.
- Removed 10 zero-sum TEST correction/line-of-credit rows from testing; balances rebuilt.

## 2026-10-23 — Monthly statement check (PDF = source of truth)
- Finance Report > "Monthly statement check": SA uploads the old-site "TEA Monthly Financial Statement" PDF (stored in object storage). pypdf text + Claude (Emergent key, per page, background) extracts every itemized line; section line counts/totals cross-checked (warnings).
- Matching: reference (#8-hex = id / legacy.source_id prefix) first, then resident + date + amount. Paycheck groups (gross + rent/CM withheld + savings overflow + payout). Movements (loan taken/repaid, deposits, withdrawals) vs fin_transactions; landlord checks vs fin_landlord_escrow; envelope/staff/program spending vs new fin_program_spend.
- Actions per line: Use PDF amounts (paychecks via paychecks.apply_correction), Add to app, Archive / Delete (archive center for paychecks/ledger; own for landlord/spend), Keep as is / Reopen. Log kept on fin_statements.
- Endpoints: POST/GET /api/fin/statements, GET /api/fin/statements/{id}, POST /api/fin/statements/{id}/act, GET /api/fin/statements/spending, DELETE /api/fin/statements/{id}.
- May 2026 sample: 119 lines, 0 warnings; 27 match, 14 different, 42 missing in app (mostly envelope spend), 9 not in PDF.
- Tested: iteration_182 (UI 100%, backend 12/14 -> malformed-PDF 500 fixed to 422).
- 2026-10-23: Statement review bulk checkboxes + one-click bulk actions (Use PDF/Add/Archive/Delete/Keep); staff payroll at $15/hr excluded. Tested iteration_183.
- 2026-10-23: Statement check can archive/delete app-only paychecks & ledger lines for ARCHIVED residents (statements._remove + archived_funds.resweep folds leftovers into held Archived Funds). Found: room-ready NCN cron still charges archived residents (Mark Nesbitt $10 on 10-18) — not fixed yet.
- 2026-10-23: Needs attention fixes — duplicate Archive/Delete now act only on the repeat(s); paychecks/ledger removal goes through POST /api/fin/statements/records/remove (works for archived residents, resweeps Archived Funds); Balance below $0 alerts now list their entries (Entry buttons) so they can be opened and fixed. Archived Latifah Wright's repeat CM fee (dbaa2500) at user's request.
- 2026-10-23: Locked statements: POST /api/fin/statements/{id}/lock|unlock. Finance Report cards (month & week) for a locked month come from statement lines (flow.card_rows); new cards Rent, Resident payouts (renamed), Program & staff spending; unlocked months add landlord checks + program spending. May 2026 locked; cards equal PDF. Paychecks whose gross isn't in May's PDF drop out of May and appear when their month's statement is locked. Tested iteration_184 (100%).
- 2026-10-23: Finance Recap: All time / Month / Week filter (GET /api/fin/recap?month|week), balances as of period end, trend per month/week/day, period totals; removed old rent-roll overdue item. Tested iteration_185 (100%).
- 2026-10-23: Locked months drive EVERYTHING: Recap totals/trend/recent (flow.FLOW card_rows), bucket balances (flow.bucket_balances: ledger minus locked days + statement rows by ledger_bucket), held_at, dues rent/CM (statements.statement_paid) and landlord checks (statement_checks). May: recap = report = 5708.21/8585.54; dues rent 1925 / CM 1286; owed to landlord May-end 0. useLoad now ignores stale responses. Tested iteration_186.
- 2026-10-23: Statement Replace (POST /api/fin/statements/{id}/replace, same month only, old deleted, locked month unlocks) and hard Delete (DELETE /api/fin/statements/{id}, logged in sys_deletion_log); UI buttons in review. Tested iteration_187.
- 2026-10-23: Statement fixes: Add now matches what it creates (statement_ref on paychecks/rows, row dated to PDF date) — no more repeat adds; voided originals are un-voided instead of duplicated; added paychecks infer rent/CM/savings from payout (infer_split); landlord lines sharing a rent-invoice ref are grouped into one check; compare only fields the PDF states; Section 6 (reference-only, cash in another month) excluded from cards. Cleanup on corrected May PDF a1f2d339: 4 duplicate withdrawals deleted + 2 originals un-voided (George), 7 added paychecks re-split, 7 extra $175 landlord checks deleted and the $1,925 check restored. Review now 76 match / 4 kept; May NOT locked (replace unlocked it).
- 2026-10-23: CASH-ONLY Money In/Out (user choice): flow.summary in = employer pay received; out = resident payouts + landlord checks + program & staff spending INCLUDING staff payroll (statement_rows(cards=True) counts every PDF line incl. payroll/test lines; balances still exclude them). New "Internal moves" card (flow.internal(): rent, CM, saved, savings withdrawn, LOC extended/repaid, account deposits/withdrawals, NCN) on Finance Report + Recap totals.internal. May = 5168.45 / 16027.61 / 6374.32 = PDF exactly. Statement badge on report when month locked.
- 2026-10-23: Rent & CM vs PDF check (GET /api/fin/flow/dues-check?month, POST /act archive|delete|keep|reopen) — dues._paid now records source refs (paycheck/invoice/old-site override). UI DuesCheck.jsx from Rent & case management view (month mode). May: app 2275/1536 vs PDF 1925/1286 → 4 old-site override entries (Brian Williams O W21, Quashawn Burgess W22) for user to archive. Tested iteration_188 (100%).
- Open: production showed Rent & CM Line of Credit $1,273,603.31 (preview shows ~$28k) — verify after republish. Partner P0s (counters, edit tools, ID scoping) still pending per user (finance first).
- 2026-10-23: Any uploaded+read statement drives its month (statements.locked(): locked one preferred, else newest ready); lock now just closes the month. Every Finance Report card follows the selected period: dues LOC/counts/residents/owed-to-landlord as of period end (dues.cut/in_stay, _other_credit upto, /fin/flow/dues/{rid}?month|week), Recap open items created by period end. Bad move-in dates (>365d before created_at or future) fall back to created date; startup fix_bad_intake rewrites them (keeps intake_date_was) — fixes prod Jason Batchelor 1978 / Joshua Vaught 1995. Tested iteration_189 (100%). Republished.
- 2026-10-23: Statement review split/picker: lines naming several residents (or no exact match) get needs_pick + suggest[] (comma/&/and split, prefix match for truncated names); "Add to app · pick resident" opens SplitAdd.jsx (search, even split, editable amounts, must add up). Backend act add with allocations → one ledger row / paycheck per resident (paycheck fields scaled by gross share, payout absorbs rounding, all parts validated before any write), saved in statement.splits so the line shows as a match "Split between …". Tested iteration_190 (rounding/orphan bug, case-insensitive "and", split label and picker search all fixed after).
- 2026-10-23: Statement review fixes from live June review: (a) "Use PDF amounts" on payout-only paycheck diffs now applies PDF rent/CM/savings (gross grows if parts don't fit, else leftover → tithe) — previously "Nothing changed". (b) Combined multi-resident Section-6 gross lines whose reference = a non-voided labor invoice_number now MATCH that invoice when its per-resident fin_invoice_lines sum to the PDF amount (app.kind 'invoice', label lists each resident's amount; diff if not; use_pdf hidden/422 for invoices). Tested iteration_191.
- 2026-10-23: Tracking-only statement lines: statements.TRACK regex (cm allocation / slice of $X CM / allocated to verified homework / homework verified / kickback / owed / awaiting payment / not yet received) → line kind "track" (kind_of for new uploads; startup reclassify_tracking() rewrites ALL saved statements May–Aug and archives any fin_program_spend added from such lines). Track lines: hidden from review, excluded from Money Out and balances, counted in Internal moves as "Tracking only" (flow CATS 'tracking'). Prod Aug had ~$32k of these mis-tagged as spend. Self-tested with fixture; May still 5168.45/16027.61/6374.32.
- 2026-10-23: Money In/Out breakdown dropdowns (summary.out_parts / in_parts; "Where it went" / "Where it came from" on Stat cards, rows open the category). Tested iteration_192.
- 2026-10-23: USER CORRECTION: staff payroll ("Payroll … h × $15/hr") is NOT cash — just hours tracked. Those statement lines / program-spend docs now go to category "hours" (CATS "Staff hours tracked · no cash"), excluded from Money Out, shown in Internal moves as "Staff hours tracked ($15/hr)". May now: in 5168.45, out 6787.61 (payouts 2584.08 + landlord 1925 + program 2278.53), internal 15614.32. Money Out no longer equals the PDF "Cash Out" total by design.
- 2026-10-23: Landlord owed (user: pass-through of all resident rent, paid weekly/biweekly, less Wi-Fi & out-of-pocket costs; count from May 2026): dues.LANDLORD_START=2026-05-01 for rent collected + checks; escrow debits whose notes match DEDUCT (wifi/internet/utility/repair/expense…) shown as "Deducted" and subtracted; to_date adds deducted, since. UI math line "Rent collected − checks − Wi-Fi & costs paid first".
- 2026-10-23: EMPLOYER INVOICE REPORT CHECK (phase 1). Landlord Portal Full Ledger PDF = source of truth for labor invoices. finance_engine/portal_read.py parses deterministically (no AI): §1 invoices + resident lines, §2 receipts, header totals (sample: 132 inv, billed 118,661.86, received 91,177.71 — exact). portal_check.py router /api/fin/portal-reports (upload/list/review/act/bulk/delete), collection fin_portal_reports. Match by invoice_number; states diff/report_only/app_only/lines/match; voided-wins; 1-day date gaps (TZ) & blank report periods ignored; Use report fixes total/status/dates/cycle/vendor only (history pushed), resident line diffs flagged only; Add creates invoice+lines(+vendor); app-only (in range, not voided) void/archive; keep/reopen. UI PortalCheck.jsx (card on Finance Report home). Tested iteration_193; minor fixes after (dedupe bulk keys, clear opposite status fields, block duplicate add, history on void/archive). Phase 2 pending: §3 Kingston rent invoices, §4 landlord payments, §5 reimbursables, §6 vendor details.
- 2026-10-23: Stuck "Reading…" statements: background read dies on restart/republish. statements.resume_reading() on startup re-opens every status=reading PDF from storage and re-reads; POST /api/fin/statements/{sid}/reread + "Read it again" button (failed, or reading > 6 min).
- 2026-10-23: Statement combined lines where the invoice # isn't in the app: (1) suggest() also splits on "·" so names after "Invoice X · issued … ·" are found; (2) invoice_split falls back to an app invoice with the same total whose resident names all appear on the line → MATCH ("Labor invoice #E694E994 (the PDF calls it #90B32E31)"); (3) else report_split pre-fills each resident's amount from the latest employer invoice report + note. Portal check pairs report-only/app-only invoices with same total, period end and resident amounts into one "Different" item (Invoice # diff); Use report renames the app invoice number.
- 2026-10-23: LANDLORD PART 2: portal_read parses §4 landlord payments (13 = $24,471.06) + §5 reimbursables (7 applied = $1,497) exactly; stored on report (old reports back-filled from stored PDF on first read). dues.report_checks(): latest report = source of truth for landlord payments + reimbursable credits (deductions) through its range_end; app checks after that still count. Review panel "Landlord payments & Wi-Fi credits" (in app / not in app / app-only). §3 rent invoices not parsed (not needed for owed).
- 2026-10-23: RESIDENT LINE FIXES: portal review flagged line diffs have per-line "Use report line" / "Add line" / "Remove from app" (action fix_line + line index) → updates fin_invoice_lines, invoice resident_ids + history.
- 2026-10-23: PARTNER SECURITY (P0s DONE): GET /api/desk/metrics (partner-scoped card counters; nexOs uses it for partner_user, skips program KPIs/feed/step counts); Tier-1 KPI section hidden for partners; edit chip, pencils, configure, right-click quick-edit, Arrange cards and tier pricing hidden for partners; roles.partner_resident_ok now also resolves record ids (RESIDENT_RECORDS collections) to their resident and 404s unassigned. Tested iteration_194 (all pass).












## 2026-06 — Staff paycheck logging on resident Financial board
- Resident > Financial tab: "Log paycheck" (staff only, hidden for partners and inside sessions) reuses the Session paycheck form; adds Pay date, Hours worked, Note; auto-verified, posts to ledger.
- Line of Credit payback spot in the split (session + Financial board): posts a loan_repaid credit tied to the paycheck; can't exceed what's owed (422 + inline note).
- Backend: PaycheckIn.pay_date, hours; Split.loan; SPLIT_BUCKET loan->loan.
- Tested: iteration_195, iteration_196 (100%).

## 2026-06 — Move money + uniform resident cards
- Resident Financial page "Move money" (staff permission `move_money`, SA always): bucket transfers, pay down / add to Line of Credit, hand cash to resident (counts as Resident payouts in Money Out), pay a bill on the resident's behalf (debits their bucket or LOC AND writes fin_program_spend so it shows in TEA Program spending — no double entry). Reason required. API POST /api/fin/moves/{rid} (finance_engine/moves.py). Tested iteration_197.
- Resident file always opens on the card grid (desktop + mobile), cards open full width with "All cards" back; tab bar removed; focused links also land on cards first.
- Partners: cards filtered by partner permissions (PARTNER_CARD_PERM in resident_engine/access.py, mirrored in ResidentDetail.jsx); notes/memos/archive staff-only; /re/residents/{rid}/cards filtered server-side; read-only PartnerFinance via /re/residents/{rid}/partner-finance. Tested iteration_198/199.
- Known: money moved into Rent/CM via transfer does not count toward weekly dues paid (dues read paycheck splits).

- 2026-06: Resident file Notes card now has the Add note box (write note + type) for staff, not just read/edit.

## 2026-06 — Finance Report: period-only cards + in-card actions
- Week/Month view: dues `period` block (finance_engine/dues.py _in_period, paid_by sources invoice/outside/statement/override); cards show period activity with running totals underneath; resident cards show late/up to date for the period; statement/portal lists filtered to the period (Show all). Money in dropdown lists rent & CM paid by employer invoices vs residents' outside work. Tested iteration_200.
- In-card actions: resident cards on the dues board have "Pay history & fixes" → ResidentMoneyPanel (side sheet with full FinancialTab). Resident week view has Log paycheck, Move money, Full Financial page; week cards let SA mark employer invoices paid (whole invoice). Verified paychecks can be voided (POST /api/fin/paychecks/{id}/void-posted reverses ledger rows; ledger_corrections perm). Escape inside a sheet no longer closes the floating window. Tested iteration_201 + curl.

## 2026-10 — RWS Source-of-Truth directive (ledger & pillar economics)
- Paycheck waterfall (finance_engine/waterfall.py): CM (past due + this week, from dues board) → Rent → LOC (non-arrears) → Cash in Hand. Staff Log paycheck auto-fills, staff can change; paycheck stores `waterfall` {needs, expected, breaks}; Problems Inbox `waterfall_break` (rent_before_cm, released_with_deficit) cleared via Mark reviewed. Savings & tithe: user said do NOT build.
- Post Resident Advance (Move money kind `advance`): category list + required note, debits LOC immediately (reference_type resident_advance, staff_id). Problems `advance_missing_info` + /problems/advance/{id}/fix.
- Weekly assessments (finance_engine/assessments.py): cron `weekly-dues` Mon 00:01 America/New_York → /api/cron/weekly-dues; posts $125 CM (program_fee) + $175 Rent (escrow) debits, type `assessment`; first run per resident posts an opening set aligning the ledger LOC with the dues board; each Monday rolls negative CM/Rent to LOC (`assessment_roll`, "Accrued weekly arrears…" so dues board ignores it); paycheck verify settles rolled arrears. Non-cash: excluded from Finance Report flow and desk activity feed. SA manual run POST /api/fin/assessments/run.
- Subsidized Service Delivery (service_value.py): $75/verified pillar ($37.50 program / $37.50 resident), computed live from re_pillar_assignments; resident Impact card + Finance Report card.
- NCN $10 + points: already existed.
- Tested iteration_202 (100%).

## 2026-10 — Card layout everywhere
- Resident Financial page: KPI-pulse style balance tiles + section cards (weeks, log paycheck, move money, paychecks, savings, expenses, ledger, fees, old payouts) with live stats; same in sessions/side panel. Tested iteration_203.
- Main desk tiers 1–3 sit side by side when folded; open tier takes the full row (CSS :has in NexEnginesCoreLayout).
- ArrangeBoard (components/nds/ArrangeBoard.jsx) + /api/card-layouts/{board} (backend/card_layouts.py, collection nex_card_layouts): one SA-set order + hidden cards for everyone. Used by resident_file, resident_financial, finance_report, resident_dashboard and every CardDeck (board = testid). Last card can't be hidden. Tested iteration_204/205.

## 2026-10 — Ally OS (super admin AI assistant)
- Floating "Ally OS" launcher on every desk screen + popped-out tab pages (SA only). Reads the top window / open sheet / tab page (title + visible text, SSN/phone/email/DOB redacted) — components/ally/screen.js.
- Modes: Fix or improve (≤3 options w/ tradeoffs + recommended → exact agent prompt, copy, Save to build list) and Ask (plain answers). Backend backend/ally.py (/api/ally/chat, /prompt, /build-list CRUD, /order, /combine) using Claude Sonnet 5.5 via resident_engine.session_help.ask_json (now retries once + logs).
- Shared Build List (collection ally_build_list) grouped by engine; done/reopen, delete, reorder, Combine into one session.
- Sheets (components/ui/sheet.jsx) don't dismiss when clicking Ally. Memo Board: staff Close memo with reason (status archived shown as "closed").
- Tested iteration_207/208 + manual modal check.

## 2026-10 — Five-section build (iteration 209/210, tested)
- Welcome tour tracking (the "welcome video" = narrated Welcome Tour, 16 mp3 steps from our storage, HTML5 audio; no hosting change). backend/resident_engine/welcome_video.py + welcome.py POST /re/portal/resident/welcome/progress: per-step played seconds (seeks/muted/hidden don't count), server caps by wall-clock, watched at ≥90% (welcome_video_watched_at set once), resume position, version history + SA "require re-watch" setting (re_settings key welcome_video, default off), manual mark POST /re/welcome-video/{rid}/mark (5+ letters, staff who can Fix here; partners 403), audit log re_welcome_video_events. Portal Access rows: chip + video filter (tab counts follow filter) — components/nds/PortalVideo.jsx. No backfill (existing welcome_seen_at ignored).
- Ally OS mounted once in App.js (AllyContextProvider lib/allyContext.jsx; windows publish from WindowLayer; Session step + Finance Report view via useAllyDetail). SA only, hidden on sign-in/print, non-modal panel, threads kept in sessionStorage ally_threads. ask_json gains plain-prose fallback.
- Tier 1 ticker: components/nds/LiveTicker.jsx (replaces LiveSystemFeed side rail on the desk; DemoPage still uses old feed). Ledger click → fin_ledger window with highlight (FinLedgerContent/LedgerTab).
- Finance Engine vertical KPIs: MONEY IN / MONEY OUT / INTERNAL / LEDGER ROWS / RESIDENTS W/ ACTIVITY, trailing 30 ET days, from flow.py FLOW["totals"] (shared with the Finance Report; /fin/flow accepts start&end). Test: backend/tests/test_desk_finance_kpis.py.
- Grants row + Grant report window (backend/grants_kpis.py, /api/grants/outcomes[/key]); Partners row = header + empty container (tiles await owner pick).
- Test resident TEST_Video QA (test-video-qa-0001) is ACTIVE for video checks — archive when done.

## Backlog (next)
- P0: Press "Connect delivery reports" in SMS window on live; Partner Preview (SA sees desk as a partner); Assign-to-partner from resident profile.
- P1: Life Pass custom domain; Google Sheets sync for case_notes; service_value.py counts status "verified" only — real verified status is "staff_assessed" (Grants tile uses both).
- P2: Custom Picks server sync; Credibility Pack; real ACH.



## 2026-10 — Tier 1 desk pulse (iteration 211, tested 100%)
- Old-platform tiles removed from the desk (data untouched). On All/Resident/Partner engine tabs the top block is "// RESIDENT AND PROGRAM PULSE" (Check-ins to review, Pillars verified this week, Phase advances 30d, Residents on track); Finance/Pillar/Document/Scheduler tabs keep their own rows. Second block "// MONEY AND OPERATIONS" (Cash in Hand from ops-kpis, Dues collected vs charged from the Rent & case management board via finance_engine.dues.DUES["board"], Line of Credit owed from loan bucket, Open incidents, Open Problems Inbox). DemoPage keeps the old OpsKpiBar.
- backend/desk_pulse.py: GET /api/desk/pulse/program|money (staff only). Shared on_track(db, rids) + ON_TRACK_RULE. grants_kpis.housed_ids shared.
- Frontend components/nds/DeskPulse.jsx (ArrangeBoard boards desk_program_pulse, desk_money_ops). FinFlowContent accepts payload {week, view}.

## 2026-10 — Live → preview data sync (repeatable)
- backend/data_sync.py: live side GET /api/admin/data-sync/collections + /export/{name} (SA only, read-only, bson json_util pages of 500). Preview side POST /api/admin/data-sync/pull {live_url, identifier, pin} signs into live as SA, copies every collection inserting only records missing by `id` (else `_id`); never updates/deletes; run log in sys_data_sync_runs; GET /runs. UI: /admin/db "Copy live data into preview" panel (components/console/DataSyncPanel.jsx). Verified: self-sync inserted 0 / skipped 74,551; unit check: existing kept, missing added, _id clash re-inserted with fresh _id, rerun idempotent.
- Needs the live app redeployed with this code before the first real pull.


- Mirror + nightly (2026-10): modes add|mirror (mirror = upsert changed + remove preview-only records, QA `qa.*` users kept, control collections sys_data_sync_* never touched). Same-app guard via /admin/data-sync/whoami instance id (sys_data_sync_meta). Nightly cron `live-mirror` 2:00 AM ET → POST /api/cron/live-mirror (no-op unless toggled on in preview; toggle refuses on live). Secrets LIVE_APP_URL / LIVE_SYNC_EMAIL / LIVE_SYNC_PIN. When nightly is on, preview's weekly-dues cron skips posting (assessments.py).

## 2026-10 — "Fix this week" on the resident dues week board (iteration 212, tested)
- backend/finance_engine/week_fixes.py: POST /api/fin/flow/dues/{rid}/fix (SA only) actions move | waive | reopen; 5+ letter note; log in fin_dues_week_fixes (before/after/changed_weeks); net-zero memo ledger pairs type dues_week_move/waive/reopen (excluded_from_balance, exclusion_reason week_fix_memo, hidden from live ticker). GET /{rid}/fixes. Moving into a deferred week removes the deferral (owed + paid). Waive = deferral status "waived" (not owed); only on deferred weeks.
- dues.py: apply_moves() after statement_paid (weeks_for + board); ledger_loc() = loan bucket owed (ET as-of) → _line line_of_credit (old computed value kept as week_line_of_credit); week rows gain loc_owed/loc_paid/loc_balance, rent_waived/cm_waived, refs, fixes. Board LOC total now equals desk LOC tile.
- Quashawn Burgess fix applied: May 29 → May 22 $175 rent/$125 CM; 24 later weeks shifted (+$175 rent / +$125 CM credit-to-date), LOC (ledger) stays $60.00.
- Frontend FixWeek.jsx (dialog + FixLog), Dues.jsx WeekCard LOC columns, ReconcilePanel lists week fixes.



## 2026-10 — Expected paychecks, paycheck split edit, Active partners tile (iteration 213 + fixes)
- Expected paychecks (finance_engine/expected_paychecks.py): non-draft labor invoice → one fin_expected_paychecks entry per active resident line; status derived on read (invoice voided/archived → cancelled); lock/unlock/posted guard double posting; Log Paycheck lists them ("Confirm paycheck"). Voiding a posted paycheck (void-posted) reopens its expected entry.
- Edit on a paycheck ledger line (RowTools → StaffLogPaycheck editTxnId) → "Edit paycheck split"; POST /api/fin/paycheck-lines/{txn}/resplit OVERWRITES in place (old placement lines deleted, new lines keep original created_at, fin_paychecks.split updated; owner chose no restore). Voided paychecks → 409 and no Edit button. GET returns net Cash in Hand + tithe separately.
- Tithe = Cash in Hand money out: checking credit incl. tithe + "tithe" debit from checking (verify and resplit). Never Rent/CM.
- Desk Partners row: one owner-confirmed tile "Active partners" (par_partners status active, with or without placements) via GET /api/desk/pulse/partners.

## 2026-10 — Old / New portal marker on the Resident Financial ledger (iteration 214)
- GET /api/fin/residents/{rid}/ledger?source=all|old|new; each item gets origin old|new (old = legacy_import or reference_type "legacy:*"); response source_counts {old,new}.
- FinancialTab.jsx Ledger card: OriginTag on every line (Old portal amber / New portal blue), SourceChips All/Old/New with counts. Finance ledger window intentionally unchanged.

## 2026-10 — Main desk: cash cards, pulse period toggle, SMS panel (iterations 215–216, tested)
- Money and Operations row (SA, board desk_money_cash): Total Cash Collected (= Finance Report Money in via FLOW totals), Rent Collected / CM Collected / LOC Paid (FLOW["collected"]: same card_rows as the report, voids + reversals drop out, archive_*/fee/assessment rows excluded, LOC = loan_repaid credits only), Cash in Hand · now. Old 4 tiles default to the "Hidden tiles" tray (ArrangeBoard defaultHidden + Add back → end of row + Hide pill). Week/Month/All toggle (pref desk.money_period, default week). GET /api/desk/pulse/cash?period&only=; /desk/pulse/money?only= (hidden tiles don't query). Non-SA keep old board desk_money_ops.
- Pulse (Finance Engine vertical): Week | Month | All time (pref desk.pulse_period, default month), range label, Open in Finance Report. flow.named_range(week|month|all|30d) reuses period(); period(month="all") = 2000-01-01→today ET. /nex-os/kpis & /live-feed take period; non-30d requires SA token. Feed filtered to range.
- Finance Report: All time mode (month=all); statement & invoice checks show "Pick a week or month to run this check".
- Per-user prefs: backend/user_prefs.py GET/PUT /api/me/prefs (nex_user_prefs); frontend lib/userPrefs.js useServerPref.
- Live refresh: finApi post/patch/del dispatch "fin:ledger-changed"; nexOs + money cards reload ~0.4s later; request sequence guards stop stale responses.
- SMS panel (cap_sms → window sms_panel; backend/sms_panel.py /api/sms/*): Sent log (sms_dispatch_audit, backfilled, filters, CSV, status history), Who gets SMS (sms_recipients keyed by E.164 phone; STOP/START; switch saves who/when), When to send rules (dues_reminder, checkin_due, sitdown_session, ncn_notice[event from conduct.record]; quiet hours 9PM–8AM ET unless urgent; preview). Engine send() checks switch first → "skipped_sms_off". Message Center: "N texts sent, M skipped (SMS off)"; Recent activity rewritten after the job with real sent count. Delivery/STOP callbacks: POST /api/sms/webhook/{token}; SA "Connect delivery reports" registers sms:delivered/failed/received with SMSGate (must be pressed on LIVE after deploy). Cron sms-rules every 15 min → /api/sms/cron/sms-rules. RBAC perms sms_view_log, sms_manage.

## 2026-10-25 — Live→preview copy no longer stops on duplicate unique values (data_sync.py)
- _insert_missing / _mirror_batch: case-insensitive trimmed email pre-check for collections with a unique email index; unordered writes; code 11000 on a non-_id/id unique index → row skipped (untouched) and recorded {collection, name, field, value, live_id, preview_id}; any other write error fails the run with "<collection>: couldn't copy a record (...)". _id clash retry kept.
- Run doc: dup_skipped, skips (≤1000 rows; only the newest 20 runs keep skips); status "done_with_skips" (amber "finished with skips"). Nightly cron uses the same _pull.
- DataSyncPanel: "Skipped (duplicate email)" + "Skipped (other duplicate)" counts, collapsible plain-words list with Copy list.
- 2026-10-25 re-run "Add missing only" from live: 1,087 added, 22 skipped (2 partners, 1 login_attempts, 1 re_checkins, 18 re_participant_state); second run: 1 added, same 22 skipped.

## 2026-10-25 — Active-only resident count, shared desk period with arrows, Finance Report opens on desk period (iteration 217)
- flow.active_residents_with_activity(db,f,t): distinct resident_id with a ledger row created in ET days f..t, minus archived_ids (status "archived" = Archive card rule; only statuses are active/archived so it equals the Dashboard/Housed "active"). Used by /nex-os/kpis residents tile and /fin/flow overview `residents_active` (Finance Report "Residents w/ activity · Active residents only").
- flow.named_range(p, at): at = any date / YYYY-MM; bad or future → today. Returns prev/next/current/switch (Week→Month = month of week start; Month→Week = first Sat→Fri week starting in the month, capped at the current week). et_bounds() for created_at ranges. kpis/live-feed/desk cash accept `at`.
- Frontend: nexOs `desk` {view, at} from URL (?view=&start=), default current week; DeskPeriodBar (toggle + ◀ ▶ + Back to current) on Pulse and Money row; per-user period prefs removed (frontend userPrefs.js deleted; /api/me/prefs left unused).
- floatingWindows.openWindow("fin_reports") reuses an open Finance Report (payload + nonce); FinFlowContent re-applies period on nonce.

## 2026-06 — Finance Report: Rent escrow / Case management views, savings withdrawals moved to Savings (iteration 219, tested)
- Cash & rent escrow category: toggle Rent escrow (escrow bucket only, default) | Cash in hand. Program fees: Case management (program_fee only) | Overhead. Totals sum visible rows only.
- Statement lines whose category/from_to mention savings (e.g. "Resident savings withdrawal paid") now show only in Savings.
- Check amount tag: rent line or resident Friday-week net total > $175; CM > $125 (statement rows grouped by pay-period earned date). Logic: flow.py PARTS/tag_parts.
- Next: Partner Preview (P0), Assign partner from resident profile (P0).

## 2026-06 — Check against sources (read-only diagnostic) + white popup borders (iterations 220–221, tested)
- GET /api/fin/flow/source-check?tab=rent|cm|cash|overhead&month|week|start/end (super admin). backend/finance_engine/source_check.py. Headline = Rent & CM board (dues _paid+statement_paid+apply_moves), ledger = FLOW category_rows for the tab, statement = dues_check._statement lines (unlocked → warning, not tie-breaker), invoice report = latest fin_portal_reports paid invoices waterfall CM125/Rent175 (partial coverage → warning). Verdict + 6 "why they might differ" checks; entries capped 200. Audit row in fin_audit_log (finance_report_source_check). No ledger writes.
- UI: SourceCheck.jsx; button next to period toggle on Cash & rent escrow and Program fees categories; panel only on click. Category view now stays open when switching period.
- Finding (not fixed, diagnosis only): Oct 2026 rent $12,515.87 headline = (unlocked) Oct statement rent lines, which land in the "Rent" step (category rent, escrow bucket), not in the Cash & rent escrow tab → tab shows $0.
- Floating windows, compact panel, dialogs and alert dialogs now have border-white/70.

## 2026-06 — Rent escrow tab shows statement rent lines (locked or not)
- flow.py category_rows: accounts category also includes from_statement rows of type "rent" (they remain on the Rent card). Oct 2026 Rent escrow In = $12,515.87 (73 lines) = headline = statement. CM already matched ($10,049). Verified via curl + source-check.

## 2026-06 — Rent/CM cards: possible duplicates, origin, pay period, paid/waiting, remove from pop-up (iteration 222 + self-test)
- flow.py tag_parts: dup {week, ids} when a resident has 2+ rent/CM credit lines in the same pay week (Friday of pay period). origin_of: Labor invoice attached / Self-logged by resident / Employer paycheck. pay_status(): invoice status > paycheck vendor_status > statement gross/payout line (any statement, same #ref).
- line_remove.py: GET /api/fin/flow/line?id=stmt:..., POST /remove {id, reason, paycheck keep|archive|delete} marks every statement line of the same #reference removed (skipped everywhere), POST /restore. Audit in fin_audit_log.
- UI: LineDialog.jsx pop-up from statement rent/CM cards; toast Undo.

## 2026-06 — Vendor invoice ↔ employer paycheck matching (iteration 223, tested)
- invoice_match.py: exact line_pay == gross, same resident, invoice period_end within 7 days, single clear match → paycheck.invoice_id/invoice_line_id/invoice_link + line.paycheck_id. Runs at finance startup and via POST /api/fin/flow/invoice-match (button "Match vendor invoices" on Rent/CM tabs). 127 linked, 9 ties for review.
- Rent/CM tab totals (and source-check ledger number) exclude rows whose invoice is not paid (pay_status waiting); amber note shows the waiting amount. Oct 2026 rent In $11,503.62 + $1,012.25 waiting.

## 2026-06 — Card dates + desk Rent/CM cash-out lines (self-tested: curl + screenshot)
- TxnCard: pay period ending leads; "moved <date> per statement" small with tooltip (statement PDF Date moved column = day the old portal booked it; Oct 6 batch of 130 lines).
- desk_pulse /desk/pulse/cash: rent_paid.lines = paid to landlord (Money-out landlord part), due to landlord (period + running since 2026-05-01); cm_paid.lines = ops paid out (all cash out except rent, split resident payouts vs program spending), Left/Overdrawn (period + running). Oct 2026: landlord $3,500, due $9,015.87; CM ops $3,314.12 (all resident payouts), left $6,734.88; running CM overdrawn $116,409.98 because resident net-wage payouts are counted per user choice.

## 2026-06 — Desk Rent/CM lines follow the period only
- Removed "running since" lines; landlord paid/due and CM ops/left now computed strictly for the selected Week/Month/All time range. Cash in Hand tile = bank account balances now (no history) — sub text says so.

## 2026-06 — Pay landlord (iteration 224 + fix self-tested)
- landlord_pay.py: GET/POST /api/fin/landlord/pay, POST /{id}/void. Stores fin_landlord_escrow debit source "pay_landlord" (method, check_number, vendor, payee, covers_from/to, resident_ids, memo). Owed = dues board to_date.owed_to_landlord.
- Fix: pay_landlord payments always count even inside statement-covered months (statement_checks keep flag, card_rows extra_rows), excluded from statement reconciliation pool. Rent escrow tab now also lists landlord payments (statement + app) as Out.
- UI PayLandlord.jsx: chip on desk Rent Collected tile + button on Rent escrow tab.
- PENDING: user will upload May 1–now landlord list → compare line by line vs statement landlord lines (user decides each).

## 2026-06 — Owed to landlord from money received
- landlord_pay.owed(): owed_received = board to_date.owed_to_landlord − rent on Rent-escrow lines whose invoice/vendor check is waiting (rent_waiting helper). Pay owed fills owed_received ($16,024.67 vs $18,306.92 incl. unpaid).
- Desk Rent tile lines now use the board figures for the period (paid, reimbursed costs) minus waiting rent: all-time due = $16,024.67, same as Pay landlord.
- Deductions are costs TEA paid that the landlord reimburses by taking them off rent (Wi-Fi) — user confirmed $25,968.06 total comes off owed.

## 2026-06 — Needs attention clean-up (Finance Report, all time 454 → 186)
- Script /app/memory/dupfix.py (plan / --apply via /fin/flow/txn/{id}/void and /fin/flow/review). User approved: voided 176 exact extra copies ($17,004.15; 123 statement-import copies of legacy rows, 52 legacy rows imported twice, 1 savings repair twice), kept the original (legacy first, else earliest). Marked 112 "It's fine" (different items same day). Log: /app/memory/attention_cleanup_2026-06*.json. txns 4017→4193 (reversal rows), voided 50→226.
- Left for user: 14 duplicates (archive sweeps twice ×8, two paychecks same week ×6 incl QA test data), 140 money-on-archived-resident (58 new-portal paycheck splits posted 2026-10-23 for archived residents, 29 legacy CM fees, 21 legacy demerit loans…), 10 split mismatches, 8 negative balances, 13 invoices unpaid >30 days, 1 vendor check $10 difference.

## 2026-06 — Needs attention clean-up runs once on publish
- finance_engine/attention_cleanup.py: same rules as the approved preview clean-up; started in background from finance startup; marker sys_migrations id attention_cleanup_2026_06 (reruns only if failed); result + voids logged in fin_audit_log (action attention_cleanup_2026_06). FLOW now exposes attention_items and void_row.
- Self-test (/app/memory/cleanup_selftest.py seed/check/clean) on preview: voided 1 synthetic copy, marked 1 fine; synthetic rows removed. Preview marker = done.

## 2026-06 — Needs attention: bulk select + Group similar sort (iteration 225)
- AttentionList.jsx: per-item checkbox, BulkBar (Select all shown, Archive / Delete / It's fine selected; duplicates keep 1 copy), Sort Biggest first | Group similar (kind + first part of detail, dates/amounts stripped) with per-group select. Fix: vendor check difference (vc:) items now disappear after It's fine.
- Note: preview data is replaced by the nightly Live→Preview data sync; review work should be done on live.

## 2026-06 — LIFE LLC account (invoice margin)
- New bucket life_llc (common.BUCKETS) + Finance Report category "LIFE LLC". finance_engine/life_llc.py sync(): one org credit row (type life_llc_margin, ref fin_invoice_lines) per receivable invoice line = agency_overhead (or line_total − line_pay), dated invoice_date, from 2026-05-01; voided/changed invoices reversed. Runs at startup, after labor invoice create and invoice void. Preview: 258 rows $11,964.93 (Jun 1,335.86 · Jul 2,715.35 · Aug 3,025.73 · Sep 3,361.43 · Oct 1,526.56).
- Statement spend lines to "LIFE LLC" get ledger_bucket life_llc → LIFE LLC Out (Aug $3,341.18); still counted once in Money out (program spending). Sept $941.18 is "Bill Pay payable" (not paid) so not counted.
- life_llc ledger rows always count even in statement-covered months.

## 2026-06 — Invoice is source of truth + Fronted by TEA (iteration 226)
- invoice_truth.py: self-logged paychecks (employer Self-Reported/Resident Portal, no invoice_id) with an employer invoice line for same resident within 3 days of work-week end → deleted via statements._remove (ledger reversed, deletion log); matching self-reported statement line groups marked removed. Runs at startup + after labor invoice create. Preview: 7 paychecks ($3,464.44 gross) + 22 statement groups ($10,849.98 gross) → all-time Money in 159,875.95 → 149,025.97 (expected).
- New Finance Report card "Fronted by TEA" (category fronted): payouts / cash-in-hand rows on paychecks whose invoice is waiting. All time $2,131.84 (25), Oct $876.63.
- life_llc_margin excluded from duplicate detection.

## 2026-06 — Resident Ledger tab filters (iteration 227)
- LedgerTab.jsx: Date row first (This week / This month / All dates, New York dates) + from/to; combinable chips Rent & CM, Savings deposit & withdraw, NCNs, Corrections. Backend transactions.py GROUPS + groups= param on /fin/residents/{rid}/ledger.

## 2026-06 — Ledger filters moved + deferred weeks add no Line of Credit (iteration 228)
- Filters moved to Resident profile > Financial > Ledger (shared LedgerFilters.jsx; combine with Active/Archived + Old/New portal chips). Removed from Finance window LedgerTab.
- finance_engine/defer_loc.py: deferring a week books a "Deferred week" loan correction (reference_type defer_reversal) that takes back that pay period's arrears (only deferred kind, parsed from 'Rent short $X · CM short $Y'); un-deferring voids it. Hooked into POST /fin/flow/dues/{rid}/defer. One-time sweep defer_loc_sweep_v1 (only Amber Furr affected: 2 x $175 for pay period 2026-08-07, LOC 1241.88 -> 891.88).
- dues._loc_weeks: arrears shown under their pay-period week, voided pairs skipped, defer reversals net against owed. ARREARS_ROWS includes 'Deferred week'.
- Backlog: LedgerTab hidden date filter when opened from ticker highlight (no way to clear) — LOW.

## 2026-06 — Weekly Line of Credit engine (iterations 229–230)
- finance_engine/week_loc.py owns rent/CM LOC: per week shortfall (charge − paid that week, deferred = 0) posted as 'Weekly LOC' loan debit dated Monday 12:01 AM ET; surplus = repayment dated in arrival week. Synced on every resident week-board GET (per-resident lock) + every 10 min for active residents. Old arrears lines (Auto/Partial/Paycheck arrears, legacy reconciliation, sit-down 'Loan/Penalty added … rent/case management', defer reversals, weekly_assessment rolls) are voided on their own date. Weeks charged by the Monday weekly-dues job get a balanced Rent/CM bucket pair (pair_of); deferring voids that week's Monday charge, un-deferring re-books it.
- assessments.py: Monday job only posts charges now; rolls + settle() retired.
- dues.weeks_for: loc pieces per week (week_rent_owed, week_cm_owed, loc_ncn, loc_behalf), paycheck_logged, cash_in_hand; ledger_loc(upto) counts by week and skips voided pairs so past periods match the week board.
- Fix this week: new 'Move money between buckets' (week_fixes action 'bucket', preview → OK, balanced pair dated in the week, note ≥5 letters, earlier weeks guarded).
- NCN: new NCNs go straight to LOC in their week (loans.straight_to_loc). ncn_backfill.py (Amber Furr only, approved): 19 × $10 NCN + $20 demerit → Amber LOC $2,643.44.
- Switch-over log in sys_migrations key week_loc_v1 (40 active residents changed; total 21,309.00 → 42,772.10 at switch).
- Known: case manager gets 404 assigning NCN on incidents they didn't file (inc_scope) — pre-existing. Other residents may also be missing NCN fees (user chose Amber only for now).

## 2026-06 — Fix this week = Log paycheck → Move money (iterations 231–232)
- FixWeek.jsx: super-admin 2-step dialog. Step 1 reuses StaffLogPaycheck (new optional props week, onSaved; prefill period Sat→Fri, for_week sent) with week select, resident name, summary, deferred and already-logged notes, 'No paycheck this week, just move money'. Step 2 FixMoves.jsx: week numbers, suggested Cash in Hand → CM then → Rent rows, editable/add/remove, per-row errors, 'Move more than owed?' tick, Apply (all or nothing) / Skip; 'This week is covered.' state. Closing refreshes the week board and FinancialTab (event fin:money-changed).
- Old Fix this week options (move payment between weeks, waive/re-open deferral) were replaced per user request; backend /fix still supports them.
- waterfall.needs(rid, week): week-first (that week's CM, then Rent, then LOC) — applies to Log Paycheck everywhere (user: 'always current first then LOC').
- paychecks: for_week → self_reported_at in that week; dues.apply_moves adds for_week paychecks after statement overrides (they settle the picked week even in statement months).
- week_fixes: POST /fin/flow/dues/{rid}/fix/moves batch (validates all with running balances, rolls back on failure); Rent/CM as source can give back what was paid toward that week.

## 2026-06 — Paycheck 'went to' + placement on paycheck week (iteration 233)
- finance_engine/pc_place.py: went_to (per paycheck parts from its ledger lines + tithe, Unplaced shown), scan/dry_run/approve/resolve for old-site statement Rent/CM lines (fin_pc_placement). Rule (user): invoice/vendor-check/old-portal-backed paycheck = auto; self-logged = needs approval; no match = Problems Inbox 'Paycheck placement unclear' (flow.attention_items kind placement); paycheck week deferred = stays on posted week. statements.statement_paid(placed=) moves lines; source_check passes placed={} (PDF compares by posting date).
- Week box: 'Paycheck went to' line, Savings to date before Balance. PlacementPanel.jsx (dry run → Approve) above the week board.
- Amber: 6 placements approved (Sep 11 CM 41.56 → Aug 28, etc.); totals unchanged (LOC 2643.44, rent behind 1575, CM behind 858.44). Other residents: dry run only (12 checked, totals unchanged).
- Tests: backend/tests/test_paycheck_placement.py (7).

## 2026-06 — Cash in Hand explainer + week-board toolbar (iteration 234)
- GET /api/fin/flow/placement/{rid}/cash/{week}: lines behind the week's Cash in Hand figure (paycheck-linked checking rows, same mapping as dues._week_cash_map), other checking lines that week, Unplaced remainders, total/unexplained. CashExplain.jsx under each week's Cash in Hand (tap row → RowTools for super admins).
- Week board toolbar: 'Log paycheck' and 'Move money' buttons (FixWeek with label/first/testid) so everything is done from 'Every week of the stay'.

## 2026-06 — Week card hand-typed amounts (iteration 235)
- Super admin pencil on Rent settled, CM settled, Cash in Hand, LOC owed, LOC paid, Savings (WeekEdit.jsx). Saves POST /fin/flow/dues/{rid}/fix action 'adjust' → one dated correction line (reference_type dues_week_adjust, dues_week, adj_field) for the difference; Rent/CM count as paid that week (apply_moves); LOC typed lines classify by adj_field (_loc_weeks, piece 'Typed on card'); Cash in Hand typed lines count in the week figure. week_loc._void now copies dues_week/adj_field.
- Paycheck logged is not typeable (it's the paycheck record, not a money line).


## 2026-06 update
- DONE: Resident Contact List export in SA Controls (see CHANGELOG.md). Backlog unchanged (see ROADMAP.md).
- DONE: Per-person Access matrix + server card enforcement (see CHANGELOG.md).
- DONE: Duplicate Records card with hard delete (see CHANGELOG.md).
- DONE: Funding status Received vs Awaiting employer (see CHANGELOG.md).
- Production: run the funding backfill dry run + confirm in prod (POST /api/fin/funding/backfill) — no UI button yet.

## 2026-10-28 · Funding Status finished
- Backfill review list: rows the backfill can't match to an invoice are held as Awaiting employer and listed for the super admin, who decides each one (Received / Awaiting employer, note required) through POST /api/fin/funding/override.
- Decisions are never replaced by later backfills or automatic checks. Rows that cancel a decided row take the same status.
- After each decision the totals refresh. Board: 1 column on mobile, dense grid on tablet, and the floating labels say "on this period's paychecks".
- Tested in iteration_252 (backend 100%, UI 100%). QA override events were removed afterwards.

## 2026-10-28 · Undo early self-log + source guards (Finance Engine)
- Part A: `finance_engine/selflog_undo.py` with routes POST /api/fin/flow/dues/{rid}/undo-selflog/preview and POST /api/fin/flow/dues/{rid}/undo-selflog (super admins only), GET .../options and POST /api/fin/flow/dues/undo-selflog/repair. The preview comes first. Confirm voids the self-log and posts counter-rows (reference_type selflog_undo). It reverts typed Rent/CM fixes with new fix rows (action "revert"; the originals are marked undone). Fixes that only lowered an over-count are not reverted by default. It reverses only the funded part of a Cash in Hand or Savings move. It takes out the self-log's statement lines and the invoice line's own paycheck statement lines (restorable). The re-link is stored in fin_selflog_undo with a unique paycheck_id, and apply_pins adds that line as pending (or settled once the invoice is paid). A shortfall below $0 asks the admin to leave it on the LOC or cancel. Every step is in fin_audit_log (selflog_undo.*).
- UI: UndoSelfLog.jsx + UndoPreview.jsx on each WeekCard. The Problems code selflog_unpaid_invoice ("Fix it with me") opens the dialog through focus.undoWeek/undoPaycheckId.
- Part B: invoice_block in paychecks.py (submit + verify; a super admin can override with override_reason, which is audited). The week_fixes adjust guard blocks typed paid on an unpaid-invoice week. Splits that break the waterfall order now get a 422 unless a super admin overrides. Root cause of "Unplaced": the legacy paycheck backfill posted only the CM fee, and the split was advisory.
- Preview DB was mirrored from live, then the undo ran there: Tina Oct 16 and Oct 23, plus 14 exact-match items for other residents. Sep 18, Sep 25 and Oct 2 were stopped because those invoices are paid. 5 amount-mismatch items were left in the Problems Inbox for review. With the corrected shortfall rule, none needed a shortfall choice. NOT YET RUN ON LIVE: it needs a redeploy, then `backend/scripts/undo_selflogs.py --run` against live.
- Tests: iteration_253 plus backend/tests/test_selflog_undo_guards.py (12 passed).

## 2026-10-28 · Week board reads only the ledger from Oct 1, 2026 (Option A + cutover)
- `finance_engine/ledger_weeks.py`: ledger_map/ledger_override are applied inside dues.apply_moves, which is shared by the resident week board, the Finance Report board and source_check. Weeks ending on/after the 2026-10-01 cutover use only fin_transactions, with Mon–Mon ET weeks labelled by Friday. Not counted as money: weekly_assessment, week_loc, week_loc_pair and dues_week_adjust rows. Voided rows and their counters both drop out. Invoice-backed paycheck rows land in the invoice pay week; rows with funding status pending_employer count as pending. An unpaid invoice line with no money reads Awaiting employer. Paychecks already counted by pre-cutover statements are skipped.
- Board loads never write: weeks_for(sync=False) by default. Only sync_all (10-minute loop and cron) and write actions (fix, undo, ledger-diff decide) sync the LOC. Amounts the old board showed but the ledger lacks are HELD in the LOC plan (signed hold = old − ledger) until a super admin decides them. scripts/loc_plan_check.py showed the LOC plan is identical before and after the change for all 43 active residents.
- Difference report: GET /api/fin/ledger-diff and POST /api/fin/ledger-diff/decide (post | leave; tick rows, confirm once). "Post" adds ledger_catchup credits with dues_week set. Decisions are stored in fin_ledger_diff (unique resident+week) and in fin_audit_log ledger_diff.*. UI: LedgerDiff.jsx on the Finance Report Rent & CM board.
- Typed adjust/move fixes are blocked (422) for ledger weeks; Move money (balanced rows) is still allowed. Ledger weeks have no inline edit. Week cards show "Typed fix not in ledger" and old-vs-ledger notes, "Credit $X" for negative behind, and the Partly covered and Awaiting employer chips.
- Tests: iteration_254 and backend/tests/test_ledger_week_board.py + test_selflog_undo_guards.py (27 passed).
- NOT YET ON LIVE: needs a redeploy. The live ledger had 5021 rows on 2026-10-28.

## 2026-10-28 · Invoice Funding & Landlord Payables card (cap_fin_18, kind fin_landlord_payables)
- Backend `finance_engine/landlord_payables.py`, GET /api/fin/landlord-payables?checks_from&checks_to (read-only, card-gated cap_fin_18, SA_ONLY for partners). It shows: (1) open receivable invoices grouped by employer, with residents, amount awaiting and days open; (2) the rent share of linked paystubs (fin_paychecks.split.rent through fin_invoice_lines.paycheck_id); lines with no paystub count $0 and are flagged; (3) landlord checks, i.e. fin_landlord_escrow debits not voided, Kingston vendor, default window May 1 – Oct 28 2026; (4) reimbursements, i.e. fin_landlord_reimbursables not applied; (5) funding log of paid invoice payments with the running net due, and Write check, which opens the Pay landlord dialog with the net amount and the landlord pre-filled (PayLandlordButton prefill/label props).
- All rent goes to the one landlord (Kingston Plantation / Hilton). Frontend: FinLandlordPayablesContent.jsx + finance/payables/Parts1/Parts2. Registered in WindowLayer KIND_MAP and nex_os (migration add_cap_fin_18).
- 2026-10-28: Resident Ledger list (FinLedgerContent) has a new column "Rent · awaiting inv.", fed by GET /api/fin/rent-awaiting-invoice (per resident: rent on unpaid open employer invoice lines, paystub rent or else expected rent; hover shows the invoice numbers). The landlord payables card counts expected rent when no paystub is linked. Note: the card's gross covers only invoice rent; self-logged rent from non-invoiced residents (e.g. Amber Furr) isn't in it.
- 2026-10-28: Resident Ledger has a second column "Rent · to landlord" plus two totals boxes at the top, fed by GET /api/fin/rent-to-landlord. It shows rent received since LANDLORD_START from the same board math (paid invoices, self-logs, statements), minus checks naming the resident; a check naming several residents is split evenly. The total takes off all landlord checks and equals the Finance Report / Pay landlord "owed to landlord" ($6,021.60 on preview). No existing landlord check names residents.
- 2026-10-28: Rent passed to landlord (Option B). fin_landlord_passthrough stores {key:"paid_through", date default 2026-09-01, history} and per-week ticks {key:"tick", resident_id, week, checked}. Endpoints (super admins only): POST /api/fin/landlord-passthrough/paid-through and /tick; a tick is refused for weeks on/before paid-through or with no rent received. weeks_for rows carry landlord_paid/landlord_through. The weekly card has a LandlordTick checkbox at the bottom. /fin/rent-to-landlord now returns owed = rent received − rent in passed weeks, plus check_gap (rent marked passed − landlord checks written). The Resident Ledger totals box has a paid-through date picker.

### 2026-06 update
- Statement Rent/CM now placed on the paycheck's pay-period week (capped $175/$125 per week). See CHANGELOG.md.
- 2026-06: GED Pathway module in Life Pass (opt-in per resident by super admin). See CHANGELOG.md.
- 2026-06: Platform Showcase (SA Controls) — cinematic narrated 12-segment presentation. See CHANGELOG.md.

## 2026-06 · Paycheck logging on unpaid invoices
- Removed the "invoice must be paid" block on paycheck submit and verify (`finance_engine/paychecks.py`). A paycheck on an unpaid invoice line now gets an `invoice_pending` tag, an audit row (`paycheck_on_unpaid_invoice`), and returns `notice` "Invoice not yet paid — paycheck logged as pending vendor payment." This is shown as a toast in StaffLogPaycheck and PaycheckForm.
- These tagged paychecks are left out of the "Self-log on unpaid invoice" problem list (`selflog_undo.candidates`). Existing records are unchanged. NOT redeployed yet.
- Next: Partner Preview (view-only, super admin views the desktop as a partner).

## 2026-10-30 · Nov 1 2026 financial cutover (one-click, super admin)
- `backend/cutover.py`: GET /api/fin/cutover/2026-11 (status) · POST /api/fin/cutover/2026-11/run (safe to re-run). UI card on /admin/finance/bills (`pages/admin/finance/Cutover.jsx`).
- New bank account `acct-tea-first-reliance-1403` (TEA-First Reliance, First Reliance Bank ...1403). Opened 2026-10-28; the $1,875 opening deposit is recorded as its starting balance, not as income. `primary_from` 2026-11-01: `apply_scheduled_primary` switches primary on GET bank-accounts once, and later manual changes stick. Citizens is tagged `retained_for` "Reconciliation of pending transfers".
- PMC partners: par_partners type `pmc_lead` (new type) linked to the existing staff users via linked_user_id/linked_accounts. No PIN of their own, so staff sign-in is unchanged.
- fin_settings `pmc_distributions` (start 2026-11-01, kinds equity/draw/operational). /finance/distributions/paid accepts PMC partner emails plus `kind`. The 2026+ summary includes the PMC partners.
- `fin_debts` registry (15 items; Exhibit A = 10 founding loans incl. FNBO; Exhibit B = Marriott Amex, Corporate Line, TD Bank, Best Egg Card ...6311, Capital One ...5397). Best Egg Card and Capital One are $0, flagged "amount needed". Mid-month due date = the 15th.
- `ensure_debt_bills` (runs on GET /finance/bills) keeps one pending bill per debt per month from Nov 2026 through next month. Bill ids `debt-{key}-{YYYY-MM}`, category `debt_service`, `excluded_from_program_overhead`. Paying one writes a bank transaction with category `debt_service`.
- Preview: cutover already run. Live: publish, then press "Run cutover setup" on the Bills page.
- 2026-10-31 · Debt schedule v2 (`cutover.VERSION = 2`): the 15 approved debts are final (Exhibit B: Best Egg Card ...6311 $54.78 due 22nd manual, Capital One ...0842 $41 due 15th, Marriott ...41005, Corporate Line, TD Bank; Exhibit A: 10 loans incl. Best Egg Loan ...6617 auto-pay on, balance $23,585.63). Registry stores current_balance + autopay. Re-running applies registry changes to pending bills; debts not on the list are deactivated and their unpaid bills are archived (soft) as cancelled. Old Capital One ...5397 has been removed. The card shows "Apply updated debt schedule" when the saved version is older.
- 2026-10-31 · v3: all 15 debts now have principal balances (Exhibit A $141,997.59 + Exhibit B $22,038.16 = $164,035.75). Discover renamed 'Discover Personal Loan'; Amex ...51001 auto-pay on. The Bills page card shows balance totals.

## 2026-10-31 · Month-end close-out (October 2026 locked in preview)
- `backend/closeout.py`: GET /api/fin/closeout/{YYYY-MM} (locked snapshot, or a live preview if not locked) and POST /{month}/lock (super admin, once per month). Stored in `fin_month_closeouts`.
- Figures come from the Finance Report calculation (`DUES["board"]`), settled money only: CM pool $2,805.00, split 25% to each of the 3 PMC partners (rounded down to the cent) with the remainder to the Retained Operating Reserve. Rent $930.55 is locked to Landlord Escrow. Pending invoices are carried as receivables: CM $3,860.25 → Nov close-out (Dec 1), Rent $5,434.75.
- Opening ledger is computed on read: $1,875 deposit + $2,805 − $2,103.75 = $2,576.25 operating cash; escrow $930.55; receivables $9,295.00; November debt service $7,268.04 (info).
- UI: `pages/admin/finance/Closeout.jsx` card at the top of /admin/finance/distributions. No fin_distributions rows have been written; distributions are scheduled, not yet recorded as paid.
- Live: after publishing, press "Lock October figures". Live numbers may differ from preview.
- 2026-10-31 · Desktop access: two super-admin cards in the FINANCE ENGINE tab ('Debt Schedule & Bank Accounts' → /admin/finance/bills, 'Month-End Close-out & Distributions' → /admin/finance/distributions) via CONSOLE_LINKS in lib/placement.jsx (6th tuple element = vertical). FULL opens the page in a new tab; POP shows an 'Open live module' button.

## 2026-10-31 · Cash ledger connected to TEA-First Reliance ...1403 (see memory/CASH_FLOW_ARCHITECTURE.md)
- `finance_engine/cash_ledger.py`: `fin_cash_register` (unique `key` = account|kind|ref; the row is inserted before the balance $inc). Every posting moves `bank_accounts.balance`.
- Automatic from 2026-11-01 ET (skipped before then):
  - Self-pay paycheck verify → 1403 +gross (check_deposit) and Petty −cash-back (checking + tithe).
  - Invoiced-week paycheck verify (source_info invoice / invoice_pending / matching invoice line) → 1403 −net (payroll_float).
  - Employer receivable payment (pay_invoice / receive_payment) → +.
  - Landlord pay → −.
  - Voids and reversals post opposite rows.
- Always posted: bill payments and manual deposits (any account), PMC payouts, petty replenish, close-out funding.
- Petty Cash Clearing (`acct-petty-cash-clearing`), $2,000 imprest, created by cutover v4. Replenish = transfer from 1403, capped at the float; deposits into petty are blocked. Ledger accounts can't be deleted.
- Safety floor (`floor_split`): if G − (rent + CM due) < 30% G → 35% / 35% / 30%; a full week is exactly 35% even if CM goes above $125. Used by waterfall.allocate/breaks, paychecks_owed.default_split and the StaffLogPaycheck auto-fill. Short-week shortfall stays owed on the dues board (Line of Credit).
- Close-out payout: POST /api/fin/closeout/{month}/payout/{partner_id}. The first payout moves the pool ($2,805) from Citizens into 1403 once. Each payout: 1403 −701.25, a fin_distributions row (kind operational), share marked paid; the claim is rolled back on failure.
- UI: CashLedger.jsx card (registers + Replenish + $350/$600 samples) on the Bills page; Record payout buttons on the Closeout card. iteration_277: 100%.

## 2026-10-31 · Recurring Operating Overhead / Fleet & Facilities (12 items, $2,673.76/mo)
- `backend/recurring.py`: registry `fin_recurring_overhead`; bills `opx-{key}-{YYYY-MM}`, category `operating_overhead`, autopay, from ...1403. Due days are clamped to the end of the month. Excluded list (Santee Cooper, Mini Storage C, Monday.com, Walmart+, Grand Strand Water & Sewer, Netflix) is stored in fin_settings `overhead_schedule`.
- `refresh()` (called on GET bills / bank-accounts / cash register / calendar) creates the bills and auto-drafts any pending overhead bill whose due date (ET) ≥ 2026-11-01 has arrived, via `finance.settle_bill` (shared with pay_bill). It is lazy: postings are dated the due date.
- POST /api/fin/recurring/reimburse {bill_id | amount+payee, date}: posts the legacy draft out of Citizens (if the bill was auto-drafted from 1403, that is reversed first), then transfers 1403 → Citizens for the same amount. Once per bill.
- GET /api/fin/recurring/calendar?month=2026-11 → Nov total $9,941.80 (debt $7,268.04 + overhead $2,673.76). UI: OutflowCalendar.jsx + "Record as Operating Reimbursement" button on recurring bill rows. Cutover VERSION 5 also syncs overhead.
- The Citizens account in the data shows last4 7891, not 5039 (user said ...5039) — not changed.
- 2026-10-31 · Verified opening balances locked as of 2026-11-01 (cutover VERSION 6, `cash_ledger.set_opening`, runs once per account): Citizens set to last4 5039 (owner confirmed 7891 was WRONG), legal_name "Learning Institute FE LLC", $4,900.00; Petty Cash $1,082.00 (replenish target still $2,000 imprest). TEA-First Reliance ...1403 stays at $1,875.00. Starting total $7,857.00. PATCH balance on ledger accounts is blocked (409). The Cash ledger card shows all 3 registers.
- 2026-10-31 · Opening balances restated clean: set_opening now starts the register fresh (one +opening row). Earlier rows and bills paid from the account before the opening date are soft-archived; register GET hides archived rows. Citizens ...5039 = $4,900.00 (the old $14,750.50 is gone from screens; kept only in sys_console_audit 'replaced_balance'). Old 'Office Supplies Inc $249.50' bill archived. Petty also restated clean at $1,082.00.
- 2026-10-31 · Citizens ...5039 opening restated to $175.00 (bank $4,900.00 less the uncleared Oct rent check $4,725.00, stored in opening_balance.detail). set_opening now re-runs only when the figure or detail changes. Cutover VERSION 7. WARNING: the first PMC payout would move the $2,805 close-out pool out of Citizens → about −$2,630. Funding source still to be confirmed with the owner.
- 2026-10-31 · Double-count guard: landlord_pay.claim_outstanding_check — a landlord payment equal to an unrecorded outstanding check in a locked opening (Citizens $4,725 Oct rent) is matched to it: escrow record kept, NO cash posting, check marked recorded. Voiding the payment unmarks it. The set_opening re-run guard compares amount + note only, so the recorded marker survives. Tested in preview (test payment voided).
- 2026-10-31 · Preview: recorded the Oct rent check $4,725.00 to Kingston Plantation/Hilton (Pay Landlord, dated 2026-10-31, covers Oct 1–31, check number 'not provided'). It matched the Citizens outstanding check, so there was no cash deduction. Escrow owed to the landlord since May went 10,360.60 → 5,635.60. October alone: landlord paid $7,925 vs settled rent $930.55. The close-out is unchanged ($2,805 / 4 × $701.25). Live must repeat: Apply cutover → Pay Landlord $4,725.
- 2026-10-31 · Finance Report landlord payables synced with the TEA Organization Ledger: dues.py period owed_to_landlord / safe / paid_ahead now use org_ledger.rent_escrow_received (cash basis: employer payment date or self-pay pay date). Oct: 8,225 received = 8,225 paid → 0.00 on both. The work-week rent_collected ($930.55) stays for per-resident dues and is relabelled 'Rent dues settled · weeks worked'. The running total since May stays work-week based (owed 5,635.60), because the org ledger doesn't see the May–Aug imported history. Close-out opening-ledger escrow line is now cash basis (Oct = $0.00); CM pool unchanged.
- 2026-10-31 · Org Ledger self-pay rows now read Rent/CM from the logged paycheck split (they used to assume 175/125). Distributed = gross − rent − CM (cash + LoC + savings + tithe); every row balances, and the "distributed shown as $0" state is removed. Oct cash-basis escrow received is now 7,585.55 vs 8,225 paid → $639.45 paid ahead (7 self-pay checks had logged rent ≠ 175; shown on both Org Ledger and Finance Report).
- Safety floor is gated: `cash_ledger.floor_on(rid)` = ET date ≥ 2026-11-01 OR rid in FLOOR_EARLY (Kelsea Housand 337a37cc…). Waterfall needs carry `floor`; default_split takes rid. No October paychecks were re-split, per the owner. Kelsea has no live paycheck in preview (her $419.50 was undone Oct 28); logging it now gives 146.82/146.82/125.86.
- October re-analysis: a fresh Finance Report matches the locked close-out exactly (CM 2,805 / pending 3,860.25; rent 930.55 / pending 5,434.75). Shares unchanged. Opening-ledger escrow line is now −639.45.
- Noticed: future-dated weekly LOC rows (created_at 2026-11-02) exist for Kelsea — pre-existing scheduler behaviour, not investigated.
- 2026-10-31 · PMC payouts now come straight from TEA-First Reliance ...1403 (owner's decision). The closeout_funding transfer from Citizens was removed. The opening ledger no longer adds the $2,805 pool: 1403 = 1,875 − 2,103.75 = −228.75 after payouts. Owner confirmed Amber Furr $235.55 and David Esser $350 rent are correct. Kelsea's $419.50 is a November week (the floor applies then anyway).
- 2026-10-31 · Preview: Angela Davis Kinkle's $247 Shift smat paycheck (wk ending 10-23, id 3d9e608a) was voided as logged under the wrong resident and re-logged for Kelsea Housand (d2f0642a), split 86.45 rent / 86.45 CM / 74.10 cash, verified. Oct escrow received is now 7,672.00 vs 8,225 paid → 553.00 paid ahead (both screens). The locked close-out is unaffected (CM 2,805). Payouts stay as cards; the owner pays them in the app later. LIVE must repeat the void + re-log.

## 2026-06 · Bank & Debt cards as grantable permissions
- Split the old "Debt Schedule & Bank Accounts" console card into two Finance Engine cards: **Bank** (sys_admin_finance_bank → /admin/finance/bank) and **Debt** (sys_admin_finance_debt → /admin/finance/debt).
- Super admins always have them. Nobody else gets them automatically (card_access.GRANT_ONLY, kept out of derive()/"All cards").
- A super admin grants them as See + Edit through the Roles board ("Bank & Debt access" switches → role.special_cards, staff and partner roles) or per person in the Access matrix.
- Server gating (card_access.ROUTES): Bank covers /api/finance/bank-accounts and /api/fin/cash/register|petty; Debt covers /api/fin/cutover, /api/fin/recurring and /api/finance/bills (Debt can also read bank accounts so bills can be paid). Removed the hardcoded SA-only checks in cutover/cash_ledger/recurring.
- Tests: backend/tests/test_bank_debt_cards.py, iteration_278 (all passed). Redeploy queued.

## 2026-06 · Owner Distributions full view for Andrew & Heather
- Staff with Owner Distributions (cap_18) — Andrew McDonald, Heather Alexander — now see the full Distributions page incl. the October close-out (4-way 25% split + opening ledger) and archived history, read-only. Lock / Record payout / record distributions stay super admin (or legacy partner) only.
- Andrew's partner sign-in removed: par_partners.desk_login=false (pin_auth.accounts skips it; apply_partner_desk rejects), his partner desk user disabled. PMC partner record stays active for the distribution split. One-time startup migration `andrew_staff_only_2026_10` in server.py.
- Bank card description now leads with Citizens ...5039 (primary).

## 2026-11-01 · Privacy copy, PACT rebrand, Friday charge timing (NOT deployed yet)
- Privacy-first public copy: UCMS/Alliances/Employers/Home/DemoPreview pages, demo tour lines (server.py _EXCHANGE_TOUR_LINES), Platform Showcase script + LLM expansion guidance (showcase.py EXPAND). Wording "residents may choose who can see their records". No in-app per-agency consent/revoke control exists yet. Doc templates had no platform descriptions to change; signed consent wording left unchanged (user choice).
- Rebrand: UCMS → PACT (Personal Advancement and Career Training); Life Pass → PACT Life Pass; $125 Case Management fee/bucket labels → "PACT Fee" (CM abbreviations in finance UI too); staff case-management services, scheduler event type and Pillar 1 name unchanged. Public route /universal-case-management → /personal-advancement-career-training (old removed). One-time DB config migration backend/rebrand_pact.py (nex_os_schema, doc_templates, demo_directory). New assessment rows read "Weekly PACT Fee · week of …"; old ledger descriptions untouched.
- Tour narration now uses the Showcase OpenAI voice (server.py _active_voice_id/_synth_tour_audio_sync) — ElevenLabs account had a failed payment. Tour re-rendered for exchange-alliance + acme-payments.
- Charges: weekly-dues cron now Friday 12:01 AM ET (.emergent/crons.yml) + one-time Mon Nov 2 05:01Z run for the week ending Nov 6. week_loc.FRIDAY_FROM = 2026-11-13: LOC shortfall rows for weeks ≥ Nov 13 are stamped Friday 12:01 AM ET and only book once that time arrives. First charge = first Friday on/after check-in (unchanged); first week stays free (user choice).
- Incident: an intermediate edit voided 78 not-yet-due week-of-Nov-6 LOC rows; the sync re-posted 76 identical rows (same amount/date) seconds later. Kelsea Housand's 2 rows were re-posted at her correct current amounts ($88.55 rent / $38.55 PACT Fee) reflecting her $247 safety-floor paycheck. Net balances unchanged; void + re-post audit rows remain.
- Tests: iteration_279 (frontend rebrand/copy) passed; leftover CM labels fixed after.

## 2026-11-01 · Out-of-order paycheck logging (NOT deployed)
- Hard stops (always block): split ≠ total, negative/non-numeric, duplicate (same resident + week ending + employer + amount, voided/archived ignored → 409), ledger always double-entry. Double-click guard: client_token (unique partial index on fin_paychecks) + frontend ref lock.
- Soft warning: PACT Fee/Rent below due while money went to a later step (rent_before_cm, loc_before_dues, released_with_deficit). Deferred weeks = not owed. Small in-order paychecks no warning. Safety floor respected.
- Staff must give a ≥5-letter reason (finance_engine/waterfall.letters) to log out of order; super admins may skip it (then waterfall.reviewed=None → stays a real waterfall_break Problems Inbox item). Verify (Paycheck Review Approve) needs a note for non-SA when breaks exist and no reason yet.
- record_skip(): sets waterfall.order_skipped/note/skipped_by/reviewed on the paycheck, upserts fin_pc_placement {row_id: "order:<pid>", status: "order_note"} and writes fin_audit_log action paycheck_logged_out_of_order (placement, normal_order, week_ending, staff, note). Ledger rows post exactly as placed; never edits old rows.
- pc_truth excludes order_skipped paychecks (no paycheck_superseded on this path). Week board WentTo shows "Logged out of order by X · reason". Problems GET returns `notices` (low priority, not counted, last 30 days). Note hidden from resident Life Pass (_paychecks projection drops waterfall), partner reads of /fin/paychecks and /fin/flow/dues.
- UI: session/OrderWarning.jsx (amber box, You placed vs Normal order, Use normal order / Log anyway + note counter).
- Tests: backend/tests/test_paycheck_out_of_order.py (2 passed); iteration_280 frontend 7/7. Test residents test-ooo-* are flagged is_test. Older waterfall tests that reuse identical TEST_WF paychecks now hit the new duplicate rule / required note by design.

## 2026-11-01 · 2-minute animated commercial
- Hero "See it live" (legacy Hero.jsx + HomePage.jsx) replaced by "Watch the commercial" → inline player (components/commercial/CommercialCta.jsx, CommercialPlayer.jsx, timeline.js, commercial.css). Footer link → #commercial (opens it).
- Fully self-contained: 13 AI-painted scenes in frontend/public/commercial/*.jpg, one mixed soundtrack frontend/public/commercial/soundtrack.mp3 (120.5s). Visuals = timeline-synced Ken Burns cuts, kinetic type, flashes/shake on SFX hits, captions, TEA logo + PACT Life Pass.
- Soundtrack built once by backend/scripts/commercial_build.py: fal-ai/elevenlabs/music (composition plan, 6 sections, instrumental hip-hop/R&B, starts 0:05, 1s silence at 0:19) + fal-ai/elevenlabs/sound-effects/v2 (13 SFX) via Universal Key, OpenAI tts-1-hd "onyx" voiceover, ffmpeg mix (music ducked under VO). Re-run `python -m scripts.commercial_build mix` after editing VO/SFX timing (also update timeline.js CAPTIONS).
- Script lines adjusted to privacy wording (user choice): "one secure bridge", "coordinated in real time", "One network. Three pillars. Zero silos."
- 2026-11-01 update: user rejected the painted pictures. Commercial now uses motion-graphic scenes in the live demo tour's visual language (components/commercial/MotionScenes.jsx reusing Medallion/Motes/SunBurst/TypedTitle, IntakeQueueCard, LifePassCard, ProfileBedCard, PreCertCard, PlacementCard, CampusPulseCard, EarningsCard, RosterCard + custom rejected stamp, food line, ringing phone, partner network, milestone journey). 1280×720 stage scaled to the player; same soundtrack/script. Painted jpgs removed.
- 2026-11-01: Commercial opens FULL-SCREEN (portal overlay + requestFullscreen, like Watch the Platform), closes on end / X / Esc / leaving fullscreen and returns to the page. Legacy footer Engage column has "Watch the commercial" (/#commercial).
- Per-video voices (backend/media_voices.py, UI showcase/MediaVoices.jsx in the Platform Showcase window): media_voices collection {key: commercial|tour, voice, ready}. Commercial re-records only VO (scripts/commercial_build.render_voice → object storage nex-engines/commercial/soundtrack-<voice>.mp3, served at /api/public/commercial/soundtrack.mp3; default onyx = static /commercial/soundtrack.mp3). Tour voice now independent of the Showcase (server._active_voice_id → media_voices 'tour', seeded from the Showcase voice = sage). Showcase narrator unchanged. Failed render reverts to last good voice. Tests: iteration_281.


## 2026-06 — Commercial layout pass
- Removed voice-synced captions (CAPTIONS) from the commercial; visuals + music + voiceover only. Scene tags, pillar titles, PACT Life Pass title, proof slams and closing line kept.
- Visuals now render inside a measured safe area (Fit box) below the title band and above the player controls (--cm-safe scales with player size), so cards never overlap titles or run off screen on desktop or phone. Proof scene split: text left, network right. Network nodes centered correctly.
- Not redeployed (per user).

## 2026-06 — Commercial pacing pass
- Re-timed all scenes by visual density (sparse scenes shorter, card-heavy scenes longer; proof scene 20s -> 14s). Total still 2:00.
- Voiceover lines and SFX moved with their scenes in scripts/commercial_build.py (VO, SFX_AT); soundtrack re-mixed from cached recordings (no regeneration). timeline.js SCENES/HITS and proof slam times updated to match.
- Any custom (non-default) commercial voice already stored in production must be re-selected after the next deploy so it is re-mixed with the new timing.
- Call scene (105-114.8s): big FUND / HIRE / SERVE words pulse in and out in time with each spoken line (CALL_WORDS in MotionScenes.jsx); heart icon fades out while a word is showing and back in between lines.

## 2026-06 — Live Users + per-vendor cards
- Live Users (/admin/live-users, System Console link, SA only): every account with a PIN (staff, partners, residents, contract vendors); Online/Offline, page + section (top desktop window title / portal tab), session time, last seen; auto-refresh 5s. Backend presence.py: POST /api/presence/ping (staff JWT, cv_ vendor, rp_ resident; staff "view as resident" tokens ignored), GET /api/presence/live (require_super_admin). Collection sys_presence. Frontend lib/presence.js PresencePinger (20s + route/visibility/section change).
- Vendor cards: cv_vendors.portal_cards (workers/hours/invoices/messages/docs; default workers+docs, enforced server-side via need()). Platform cards granted per vendor via PUT /api/access/person/vendor/{id} onto ghost desk user cv-<vid> (role partner_user + vendor_id, partner-level restrictions, roles.apply_vendor_desk). Vendor portal Platform tab -> POST /api/cv/portal/desk -> desk JWT -> /admin with only granted cards. Vendor desk blocked from /api/re/* unless a granted card covers the route. SA_ONLY now also covers SA console cards (roi, pillar health, lesson voice, archived funds, database). Editing UI: VendorDialog (SA only) + Access Matrix "Contract Vendors" group. Agreements toggle hides the tab only; first-time agreement signing gate still applies.
- Tested: iteration_282 (all pass; minor findings fixed).

## 2026-06 — Commercial mix + emblem; self-log fixes
- Commercial: music lowered (0.6 normal, 0.22 under voiceover) and remixed; network scene center circle replaced with the TEA emblem.
- ledger_map(): paycheck rows filed under pc_week() (fallback: earliest ledger row) so the weekly board, Fix it with me link and undo-selflog plan() agree.
- Self-log root cause: Paychecks Owed (invoice line -> paycheck) never set invoice_id, so invoice-made paychecks looked like self-logs. Now sets invoice_id + invoice_line_id; startup link_invoice_paychecks() backfills existing ones from source_info; selflog_undo.hand_logged() excludes invoice-made and statement-imported paychecks from candidates/plan.

## 2026-06 — Memo Assist (talk + AI wording fix)
- Every memo box (staff Memo Board compose + reply, Partner Memos compose + thread reply, vendor Memos compose + reply, resident portal new memo + reply) has Talk (mic -> OpenAI whisper-1 -> text appended) and Fix wording (Claude, grammar/wording only, facts kept) with a Use it / Keep mine preview.
- Backend memo_assist.py: POST /api/memo-assist/transcribe (multipart audio), POST /api/memo-assist/polish; auth via presence.identify (desk JWT, cv_, rp_); 200 calls/person/day; log in sys_memo_assist. Frontend components/memo/MemoAssist.jsx.
- Tested: iteration_283 (backend 100%; resident link-mode token + portal reply box fixed after).

## 2026-06 — Distributions page
- Removed the October close-out / PMC 25% partner-splits tile + opening ledger (frontend Closeout.jsx deleted, removed from DistributionsPage). Per-Partner Share, Record Distribution Paid, Distribution History and Active Cash Management untouched. Backend /api/fin/closeout endpoints (closeout.py) left in place per user (investigating).
- Removed the Per-Partner Share table from DistributionsPage (user: "just remove the bottom partner share"). Record Distribution Paid form, Distribution History, Tax Package distributions section, close-out payout backend and saved fin_distributions records all kept as is.

## 2026-06 — Resident Leader role
- SA elevates a resident (PUT /api/access/leader/{rid} {on}) from the resident profile header or Accounts > Resident portal (badge, Make/Remove leader, Cards dialog). re_residents.resident_leader + leader_since/by. Desk ghost user rl-<rid> (role partner_user + resident_leader_id; partner-level restrictions); cards via PUT /api/access/person/leader/{rid} (also Access Matrix "Resident Leaders" group). Starts with no cards; removal wipes cards and the desk token stops working.
- Same phone + PIN: resident sign-in (/api/auth/sign-in and /api/lp/auth/login-pin) returns desk_token for leaders -> frontend goes straight to /admin with a Resident Leader bar (Open my resident portal · Sign out). Leaders see all residents except themselves (allowed_resident_ids = all ids minus own, cached 60s).
- Tested: iteration_284 (backend 13/14 -> re-elevation reset fixed; plurals, sign-out, SA-only message fixed; /login/* routing fix by testing agent).

## 2026-06 — Preview as staff/partner + TEA Phone tag
- SA "Preview" button on Accounts Staff and Partners rows -> POST /api/access/preview/{staff|partner}/{id} -> 1h JWT with ro + preview_by -> new tab /preview-start#token (sessionStorage nex_preview_token) -> /admin as that person with gold read-only banner + Exit. Backend get_current_user rejects every non-GET for ro tokens. lib/previewGuard.js (imported first in index.js) makes localStorage nex_token reads return the preview token in that tab and blocks set/remove, so all API helpers use the preview identity and the SA session is never touched. Audit action preview_as.
- TEA Phone: re_residents.tea_phone via PUT /api/access/tea-phone/{rid} (SA); toggle in resident profile header; tag in profile pills, Campus Residents list and Accounts > Resident portal.
- Tested: iteration_285 (backend 17/17; Campus list import crash fixed by tester; token-bypass issue fixed with previewGuard and verified: all requests in preview tab carry the preview token).
- Record Distribution Paid dropdown: only the 3 active PMC partners (par_partners type pmc_lead, by pmc_order) + Retained Operating Reserve (payee id "retained-operating-reserve"), from summary.payees; backend /finance/distributions/paid accepts only those. Lisa Borrelli (users role partner) no longer listed.
- 2026-06: Deleted test expense 3ee22af1 (Test Vendor, $275.50, 2026-08-26, william@nexengines.com) from fin_expenses in preview; on the live site delete it with the Delete button on Finance > Expenses (existing DELETE /api/finance/expenses/{id}, partner/SA); no startup deletion.
- 2026-06: Date fields (default today, max today, any past date) on Finance > Transactions add/edit, Bills > Deposit and Bills > Pay; backend _past_date() rejects future/invalid dates on create/edit transaction, deposit and bill pay; super_admin may now change transaction amount/direction/date (was partner-only).
- 2026-06: "Print / Download PDF" button (fin-inv-pdf) on the invoice Details tab (shared by landlord + labor invoices) -> GET /api/fin/invoices/{iid}/pdf (finance_engine/invoice_pdf.py, reportlab): vendor, number, invoice date, period, linked residents, status, total/paid/balance due.

## 2026-06 — Forecast Report (Program Stats)
- backend/forecast.py: GET /api/forecast?horizon=eom|eonm|eoy|3y|5y and /api/forecast/pdf (reportlab). Access: super_admin or any partner desk user (partner_user + partner_id); partners always get the Program Stats card (cap_par_05) via apply_partner_desk. Sections: Residents (occupancy simulated with weekly exit rate), Rent & PACT Fee, Line of Credit, Paychecks, Employer/Landlord Invoices (approved/paid/outstanding pipeline; paid capped at outstanding+billed), Expenses & Distributions, Bills Due, Cash Position (test accounts excluded). Projection = 12-week avg + damped full-history trend (phi 0.98, capped 3x best week) + pipeline. Gaps list in JSON + PDF.
- Frontend: components/nds/windows/partner/ForecastReport.jsx at top of Program Stats window (SA also sees old stats below; partners see the forecast).
- Tested: iteration_286 (backend 15/15, frontend 100%); paid>billed and cash LOC fixes after.

## 2026-11-02 Forecast Rent & PACT Fee fix
- Rent/PACT charged & collected now read from weekly dues board (finance_engine/dues.py: _residents/_paid/_deferred + statement_paid + apply_moves); excludes legacy attribution-only cm_allocation rows, LOC transfers, Oct-26 catch-up lumps.
- Charged projection = projected occupancy per week x $175/$125 x non-deferred share; collected projection = charged x recent 12-wk collection rate (settled + pending). Complete weeks only (through last Friday).
- Not redeployed (user asked to hold).
- Landlord section (now 'Landlord Rent'): paid = fin_landlord_escrow debit checks since LANDLORD_START (same as /fin/rent-to-landlord totals.checks = $31,218.06); billed = rent charged ($175 x residents/week); projected paid = rent collected not yet paid out + projected rent collected. Cash projection subtracts projected landlord pay. Not redeployed.
- 2026-11-02 Forecast resident sections (backend/resident_forecast.py): Homework, Phase Progression (flip-flop corrections <=1 day dropped), Portal Logins (re_portal_tokens source=pin_login), Milestones, Case Sessions & Touchpoints, Case Notes, Room Checks & Schedule Confirmations, Incidents & Conduct. New row kinds: flow (count to-date/avg/trend/projected, whole numbers), pct with weekly_avg+trend+projected. Resident flows/rates floor at 50% of recent avg; averages use complete weeks only. Tests: iteration_287, tests/test_forecast_report.py 15/15. Not redeployed.
- 2026-11-02 Signed docs: 'Download PDF' button (SignList.jsx DownloadPdf, docsApi.download) on each signed row (icon-only on mobile) and inside an opened signed doc (replaces Open full screen). Residents/staff/partners. Tested iteration_288. Redeploy queued incl. all Forecast fixes.
- 2026-11-02 Staff read access to resident documents: any staff (role != partner_user) can list/open/download a resident's uploaded files (PHI included, owner decision) and signed doc_requests from the profile Documents tab (SignedDocs.jsx; /api/re/documents/signed + /signed/{qid}/file). Upload/edit/archive unchanged (case_manager/SA). Edit toggle hidden unless can_edit. Tested iteration_289 + tests/test_staff_resident_documents.py 19/19. Redeploy queued.
- 2026-11-02 Replace signed resident document: SA/case manager → Documents tab → Replace → fix first/last/preferred name, email, DOB + reason → signed row hard-deleted (file overwritten empty; storage has no delete), all pending requests get corrected name, same library doc re-sent pending (replaces=<old id>), audit in doc_replacements. Tests: iteration_290, tests/test_replace_signed_docs.py. Not deployed yet.
- 2026-11-02 Invoice remit-to: platform_settings key remit_to (defaults from L.I.F.E. invoices: 7433 Springside Drive, Myrtle Beach SC 29588, EIN 92-1652917, (843) 424-2655, will.smith@hoh2life.com), GET/PUT /api/platform-settings/remit-to (SA edit, audit), Console /admin/users tab 'Invoice remit-to' (RemitToTab.jsx). invoice_pdf.py: TEA medallion logo (backend/brand), legal entity under heading, REMIT PAYMENT TO box (fits above footer). labor_invoice.py BILLED BY/REMITTANCE from settings. Tests iteration_291 + tests/test_remit_to_settings.py. Deploy queued (also includes Replace signed docs).
- 2026-11-02 Archived residents on invoices: LaborInvoiceForm/InvoiceForm/PaycheckFormWindow load /fin/residents?status=all (byStatus/isArchived in financeApi.js), archived grouped last + tagged; selected chips always shown. expected_paychecks.create_for_invoice no longer requires active status (last check). Tested iteration_292 + API check. Deploy queued.
- 2026-11-02 SA-only Show full SSN: POST /api/re/residents/{id}/ssn/reveal (no-store, logs sys_console_audit target_kind resident_ssn action viewed_full_ssn), GET /ssn/views; SsnRow.jsx confirm dialog + 30s auto-hide + views list on profile. TEST_Leader QA has test SSN 900-12-3456. Tested iteration_293. Deploy queued.
- 2026-11-03 Invoice per-resident breakdown: GET /api/fin/invoices/{id} adds resident_breakdown (invoice_pdf.resident_rows: hours reg+OT from line or parsed from legacy desc, bill rate or total/(reg+1.5*OT), total). PDF table RESIDENTS|HOURS|COST/HOUR|TOTAL + Total hours, multi-page with 'continued' label. Details tab ResidentBreakdown.jsx. Tested iteration_294. Not deployed yet.
- 2026-11-03 Finance Transactions (/admin/finance/transactions, fin_bank_transactions): SA-only edit (click row; description, amount, source, category + date/direction/notes/account), SA-only void; partners/staff 403. Custom categories fin_tx_categories (Income/Expense) via POST /api/finance/transaction-categories; GET returns category_groups + sources. Every edit/void/category-create logged to sys_console_audit (labels for category). Reserve hold follows amount/direction (Decimal half-up). Tests iteration_295 + tests/test_tx_edit_categories.py 9/9. Not deployed.
- 2026-11-03 PaycheckForm Outside income auto-fill: standardSplit ($175/$125 from $428.57 gross, else 35% each), manual edits kept, cleared when gross empty / employer source, split-rule label + LOC shortfall hint. Tested iteration_296. Not deployed. OPEN QUESTION from user: 'Invoice paychecks should never be self-logged unless correction by PMC Member' — not implemented, needs clarification.
- 2026-11-03 Bug fix: resident Financial tab LOC tile now uses dues.weeks_for line_of_credit (GET /fin/residents/{rid}/balances.line_of_credit_total) — same as week board 'Line of Credit · total'; label renamed. Ledger loan bucket can differ when weekly LOC lines are out of sync with the plan. Tested iteration_297. Not deployed.
- 2026-11-03 Distributions summary now from fin_cash_register (...1403 + Petty cash_back) YTD: revenue=deposits/employer payments, COGS=payroll_float+landlord_escrow+cash_back, reserve=10% revenue, opex=bill_payment+other outflows; transfers/opening/pmc_payout skipped. Bills & Banking cash ledger: Resident Savings Held liability line (GET /api/fin/cash/resident-savings, active non-TEST residents' savings), 60s refresh. Tested iteration_298. Not deployed.
- 2026-11-03 35% rule: dues.floor_week/due — weeks paid under the safety floor (gross<428.57, rent=cm=35%) owe exactly the prorated amounts (no short, no LOC); used in plan charge, _line, _in_period, board expected, forecast; ledger_weeks sets v.gross. Payday float now posts to Petty Cash drawer (cash_ledger.on_paycheck_verified). Edit Transaction: Account dropdown of bank_accounts (posts manual_tx to that account's register via _ledger_sync, reversal on edit/void), Source fixed list TX_SOURCES. Tested iteration_299. Not deployed.

## 2026-11 update
- Resident Savings Held liability shows only the ...1403 amount (SA-set, seeded $2,296.76, auto-adjusted by later savings activity; System Console > Savings held). Usable ...1403 balance subtracts it.
- All existing Payday Float rows on ...1403 moved to Petty Cash Clearing via startup migration.

## 2026-11 Resident Leader card permissions fixed
- RLs work granted cards like staff: View = open residents, memos, documents, impact, financial (read-only); Edit = post/reply. Own file stays hidden; console/finance admin stays blocked.
- Memo Board controls follow Edit on cap_re_memos; Start session needs Edit on check-ins or a pillar card. Tested iterations 301-303.

## 2026-11 Vendor timesheets (NOT deployed yet)
- Vendor portal "Submit Hours" card (always on): pick an assigned resident, week, hours per day, hourly wage, tips. Collection cv_timesheets.
- Hours show on the scheduler Resident grid as green Vendor hours items (from 9 AM) unless sent back.
- Staff: /admin/contract-vendors -> Vendor timesheets: Start review / Approve / Send back; Create invoice (approved only) opens the invoice form prefilled; saving marks Invoiced. Split preview uses floor_split; tips go to Cash in hand and are never split. No paycheck posting.
- Statuses: submitted, under_review, approved, invoiced, returned. Tested iteration 304.

## 2026-11 Login As (partners + vendors)
- SA-only Login As button on Partners and Contract Vendors rows (staff + partners keep read-only Preview). Opens new tab, full acting session, no time limit; banner "Logged in as [Name] — Exit".
- sys_login_as sessions; partner JWT claim las; vendor cv_session.login_as. Every write audited as login_as_action "Done by SA as Name"; start/exit audited. Exit/sign-out ends server session.
- Tested iterations 305-306.

## 2026-11 Undo Replenish (NOT deployed)
- Super admin "Undo replenish" on Petty Cash drawer register rows: POST /api/fin/cash/petty/replenish/{ref}/undo archives both rows (drawer + ...1403), restores both balances, recomputes balance_after, audits petty_replenish_undone. Blocked if drawer holds less than the amount.
- Also removed the all-accounts savings sub-line (deployed).

## 2026-11 Mission video music levels (2nd report, NOT deployed)
- Root cause: voiceover stems are ~-26 LUFS, music -12 LUFS; old fixed gains (VO x1.6, music x0.22 ducked) left voice only ~3 dB above music.
- scripts/commercial_build.py mix() now sets gains from measured loudness: voice -16 LUFS, music -40 under voice (+0.35s pad) / -33 between lines, ambience -36, sfx -27. Verify with scripts/commercial_levels.py (voice 20-60 dB above music in every line).
- media_voices MIX_V=2: custom-voice renders re-made on startup; default static soundtrack.mp3 re-mixed; player cache-bust v=voice-first.

## 2026-11 Mission video: music from 0s + no stutter at ~15s (NOT deployed)
- Mix: music no longer delayed 5s and no 1s pause; MUSIC_CHAIN skips the track silent lead-in (atrim 2.5s), atempo 0.95 to cover the 2 min, 0.3s fade-in. MIX_V=3.
- Player: hit shake moved to an inner wrapper (it overrode the stage scale and made the frame jump); phone ring in "No answer" scene now continuous (no 0.25s holds).
- Verified: music present from 0.3s, no gaps until natural end ~113s; voice 19-83 dB over music; audio/scene time advances smoothly 13.5-17.5s.

## 2026-11 Mission video spoken opening (NOT deployed)
- 6 new VO lines over 0:01-0:19 (cracks, shelter, rejected, foodline, unanswered, alone) so "What if one secure bridge changed all of that?" follows. _vo(only_missing=True) records just new lines. MIX_V=4. Verified by transcription of first 27s.

## 2026-11 Invoice margin instead of overpaid (NOT deployed)
- invoice_overpaid problem removed; paid above total shows neutrally as "Margin · overhead retained" (details, list "$X margin", PDF balance due floored at $0). Whole check stays in the ...1403 deposit; no separate posting. Tested iteration 307.

## 2026-11 Landlord paid-through auto (NOT deployed)
- passthrough(): paid-through = max(manual date, latest landlord rent payment covers_to / rent-month end from fin_landlord_escrow debits source pay_landlord|landlord_payout|landlord_payout_backfill). Per-week ticks still override.
- passed(): negative (moved) rent weeks now net into "already paid to landlord" so owed never goes negative.
- Resident Ledger date input re-syncs after reload. Preview now 2026-10-31.

## 2026-11 Historical correction (no cash) + Remove correction entry + Nov 4 cleanup (NOT deployed)
- Paycheck no_cash flag (SA only) on Log paycheck form (ss-pc-no-cash) and Approve (fin-paycheck-no-cash-<id>); on_paycheck_verified skips cash posting.
- POST /api/fin/cash/register/{row_id}/remove-correction (SA): archives automatic row + its reversal, rebuilds balance, audits correction_entry_removed with triggered_by. reverse() ignores archived rows.
- Startup one-time drop_correction_postings (sys_migrations drop_correction_postings_20261104): prod had 18 auto paycheck rows on 2026-11-04 by will.s (Fix this week, Oct periods); live impact bank +1150 / petty -250 to be backed out.
- Tested iteration 308 + fix (10/10).

## 2026-11 Vendor checks: self-pay only (NOT deployed)
- finance_engine/vendor_checks.py billed_ids(): paychecks whose resident has an active (non-voided, receivable) invoice with a vendor matching the paycheck employer, or is_invoiced(pc), are hidden from Record vendor check / waiting list / waiting summary and rejected (409) on POST.

## 2026-11 Add transaction: Account dropdown (NOT deployed)
- Transactions Add form has tx-account select (bank accounts incl. Petty Cash Clearing, or "No bank account — record only"); POST /api/finance/transactions with account = bank id posts into that cash ledger via _ledger_sync. Open to anyone who can add transactions. Verified: petty 2000 -> 1995 on add, back on delete.

## 2026-11 Bank Report PDF (deployed)
- finance_engine/bank_report.py GET /api/fin/bank-report/pdf?date_from&date_to (SA only): cover, cash flow summary, ...1403 + Petty Cash balances/history, payroll & vendor payments, income by source, liabilities (fin_debts, savings held, residents LOC via weeks_for). Page X of Y. Finance Report → Reports → "Bank Report" tile (PullReport.jsx). Tested iteration 309.

## 2026-06 Bank Report test-record filter
- Bank Report PDF now excludes register rows tied to test residents (is_test / TEST names) or TEST-labelled memos (e.g. "TEST Employer", "TEST_dep"). Verified: 0 test rows in 2026 report. Needs redeploy to reach production.

## 2026-06 Locked-month paychecks count (Rent/CM settled)
- statements.statement_paid: in locked statement months, Rent/CM settled for a week = what that week's verified paychecks actually posted to escrow/program_fee (pc_place.placed_weeks, same week as "Paycheck went to"). Statement rent/cm lines only fill weeks with no paycheck placement, and lines whose #ref matches a logged paycheck are skipped (no double count).
- One-time startup repair finance_engine.repair_rent_escrow (sys_migrations key rent_escrow_repair_v1): posts the missing Rent share (escrow credit, resident ledger only, no bank/petty cash) for verified paychecks whose split.rent never reached the ledger, capped at unplaced. Preview: 204 paychecks, $31,654.57. Runs in production on next deploy.
- Many tests in tests/test_fin_dues*.py were already failing before (stale fixtures); same failure count after change.

## 2026-06 Invoiced paychecks one week late (board week)
- Root cause: board placed invoice pay with friday(period_end+7) (selflog_undo.pay_week, dues._paid) instead of the pay-date rule pay_friday (period_end + 3 business days → Friday). Weeks ending Sat/Sun/Fri landed one week late.
- Fix: invoices store board_week (= pay_friday) at creation (invoices.py, labor_invoice.py, portal_check.py); pay_week uses board_week; startup finance_engine.invoice_board_weeks backfills unsettled receivable invoices only (paid/partly paid keep legacy week). Payment reversal now restores pay_date to the pay Friday instead of period_end (that bug left EE614318/0B966825 pay_date = period_end).
- NOT yet deployed (user asked not to redeploy).

## 2026-06 Locked week corrections + savings slot
- New finance_engine/week_locks.py (fin_dues_week_locks): SA "Type the correct numbers and lock this week" saves rent_paid, cm_paid, rent_due, cm_due, paycheck_logged, cash_in_hand, savings_week, loc_owed, loc_paid exactly; apply_locks runs last in apply_moves (after ledger_override) so weeks_for, Rent & CM board, KPIs, landlord payables all read it. Posts dues_week_adjust correction rows (week_lock=True) to resident buckets, never bank/petty cash. LOC correction computed after Rent/CM roll. Blocked (409) when a live invoice is tied to the week (tied_invoice). Unlock voids corrections. Locked weeks block /fix, /defer, for_week paycheck logs; UI hides pencils/defer.
- Savings slot on every week card (SavingsSlot): shows savings_week, SA "+ Assign to savings" posts bucket move checking→savings for that week.
- Tests: iteration_310 + 311 all pass. Not deployed.

## 2026-06 Robert/James live board fixes (after prod RCA)
- invoice_match.scan: a paycheck naming its invoice (source_info.invoice_short_id) only matches that invoice line (bug: f9d2460d EE614318 auto-linked to 93B0C913 by amount/date).
- invoice_match.relink_by_number (startup, before link_exact): re-points mis-linked paychecks on unpaid invoices to their own invoice line; audit fin_audit_log action invoice_paycheck_relink.
- pc_truth.plan: honors fin_pay_source_pins self_logs (self-logs outrank invoice-backed); a paycheck only supersedes another from the same job (employer word overlap, generic words ignored; blank/self-reported employer matches any) — two jobs in one week both count.
- rent_escrow_repair_v1 sys_migrations upsert (no duplicate docs).
- Not deployed yet.

## 2026-06 Auto-log invoice paychecks
- Cause: EE614318 had an imported verified paycheck linked to its line; 93B0C913/547D944A/0B966825 had none. 0B966825 hidden from Paychecks owed because owed_rows legacy matcher accepted archived or other-invoice paychecks (dc57e0e3) — now excluded.
- paychecks_owed.autolog_pending (startup, once, sys_migrations invoice_autolog_v1): for every unpaid invoice line with no paycheck, creates a verified invoice paycheck (split Rent 175 then CM 125, rest unplaced, like EE614318), no_cash, posts escrow/program_fee rows, funding.evaluate → pending employer. Preview: 25 paychecks, 11 residents, 0 cash register rows.
- ledger_weeks.ledger_map: Paycheck logged now counts verified paychecks even while awaiting the employer (settled stays pending).
- Not deployed. test_ledger_week_board::test_tina_oct16_pending expects old logged=0 behavior.

## 2026-06 Resident Leaders: intakes + add residents
- Leader with Edit on Intake card (cap_re_intake) can POST /api/re/residents (roles.partner_resident_ok; card_access rule ^/api/re/residents/?$ write [cap_re_intake, cap_00]); others get 403 "Adding residents needs Edit on the Intake card".
- Such leaders get view_resident_phi (full intake incl. Health & Legal) and see Intake (staff) tab + New resident (ReIntakeFormContent uses role_title Resident Leader).
- New residents store added_by {name, role Resident Leader, resident_id}; Profile shows Added by. Leader allowed ids include residents created in last 3 min (multi-worker).
- IntakeEditor no longer wipes typed draft on a repeated load.
- iteration_312 passed.

## 2026-06 Life Pass Homework Send answer fix
- Root cause: Homework "Send answer" = 30-Day Stabilization Roadmap (re_residents.roadmap.stabilization), not re_homework_tasks. Counting was correct (trimmed chars) but min 60 and an AI reviewer (needs_more) blocked acceptance -> "Add a little more, then send it again" (16/54 answers turned back).
- Now: resident_engine/answer_rule.py MIN_ANSWER_CHARS=5, answer_len (trim, collapse whitespace, all chars); client mirrors via min_chars. 5+ always saved accepted, status submitted, needs_review; AI runs after as advisory note for staff (RoadmapTab "AI note for staff"), never shown to resident. Rejects logged with counted length. Atomic double-tap guard. Edit allowed until roadmap completes.
- Pillar question 100-char rule unchanged; pillar verify/$75 spend untouched. pillar_overdue (homework due dates) not affected by this flow: preview 7 before/after.
- Tests: tests/test_lp_roadmap_answer.py, test_roadmap_min5_iter.py, test_stabilization_roadmap.py updated. iteration_313.

## 2026-11-06 Live→Preview mirror re-enabled
- Nightly mirror turned ON (sys_data_sync_settings nightly enabled). Manual mirror run 7337fd28: inserted 11,341 · updated 52,004 · removed 6,502 · dup_skipped 16 (done_with_skips). Live source LIVE_APP_URL https://floating-windows-hub.emergent.host. Preview weekly-dues cron skips while nightly is on. Preview-only test records may be removed by mirror (qa.* users kept).

## 2026-11-06 Rent roll Record payment no longer moves week board
- ledger_weeks.NOT_MONEY += "rent_roll": Rent roll bill payments (escrow debit, reference_type rent_roll) only update the bill status and resident escrow balance; week board Rent settled unchanged. Verified on James Shaw ($1 pay → escrow -1, settled unchanged; voided). No existing rent_roll payment rows, so no history changed. Not deployed.

## 2026-11-06 Landlord owed by month (Rent escrow tab)
- GET /api/fin/landlord/pay/by-month (SA): per month rent received by when money arrived (org_ledger.rent_escrow_received: invoice payment date or self-pay paycheck pay date) minus landlord checks and reimbursed costs that month; waiting = Rent escrow tab invoice-waiting rows for the month; running total. LandlordByMonth.jsx panel on Finance Report > Cash & rent escrow > Rent escrow.
- Pay landlord owed() uses the same money-arrived basis (owed_received = received − paid − deducted; owed_to_landlord adds waiting). Toast uses owed_received.
- Preview: Nov 2026 owed 1,654.75, waiting 3,244.50; all months −3,195.12 (old-portal months suspect per user). iteration_314 tested the panel (before basis switch). Not deployed.
- 2026-11-06: added "Pay this month" (ll-month-pay) prefilling Pay landlord (amount, covers month, memo); months use Eastern date. iteration_315 passed. Deploy dispatched.

## 2026-11-06 Labor invoice exact resident pay
- HoursIn.exact_pay (optional): replaces hours × pay rate for line_pay; hours may be 0; pay_rate optional when exact given; line stores exact_pay flag; vendor default pay_rate not saved as 0. Bill stays hours × bill rate. LaborInvoiceForm: "Exact pay $ (optional)" column, pay rate disabled when exact typed. Curl-verified + voided test invoice. Not deployed.

## 2026-11-07 Ministry Card (…4933)
- finance_engine/ministry_card.py: fin_ministry_card (seed last4 4933, limit 2700, opening 1801.38 as of 2026-11-07, statement $0 due 11/22, 470.42 available) + fin_ministry_card_tx. Charges (date, amount, merchant, category, required person from residents/staff/PMC/partners), "Charge the resident" posts loan_taken debit to resident LOC (reference_type ministry_card). Payments post −amount on …1403 register (kind ministry_card_payment). Void reverses LOC/register. Gate: super_admin or staff perm pmc (Heather, Andrew); card_access enforce skips the path. UI MinistryCard.jsx under Cash ledger on Bills & Banking. iteration_316 passed; fixes: PATCH validated, no future dates, hide voided toggle. Not deployed.

- 2026-06: Rent Roll / Program Fees "Hide period" view-only filter (localStorage per browser, nothing deleted). Tested iteration_317.

- 2026-06: Paycheck Intake filters: Paycheck this week (Sat-Fri pay week, excludes outside income) + manual Employed checkbox (re_residents.fin_employed, PATCH /api/fin/residents/{rid}/employed). Tested iteration_318.

- 2026-06: Paycheck Intake week nav (Sat-Fri, prev/next/this week, stops at current) — past-week Log paycheck prefills dates, for_week=Friday, matching invoice pay (picker when several). Resident Actions back arrow on child card windows (payload.fromFolder). Tested iterations 319-320.

- 2026-06: PAYCHECK INTAKE IS THE ONLY ENTRY POINT. POST /fin/paychecks and /fin/paychecks-owed/{line} require entry="paycheck_intake" (staff only); create-all, week lock, Life Pass self-report, statement add-paycheck return 410. Session/Financial tab/Finance Report/FixWeek log-paycheck UI removed; Paychecks Owed create buttons removed. SA logging on a hand-locked week auto-releases the lock (audit week_lock_released). One-time migration week_locks_release_v1 unlocks all locks on startup. Intake form logs invoice lines (picker, per-line week_invoices). Tested iteration_321.

- 2026-06: GET /fin/paychecks sorted by pay week (for_week or pay_period_end) desc instead of created_at, so late-logged past-week paychecks sit in date order. Verified via curl.

- 2026-06: SA "Hand out cash" on auto-logged (no_cash) verified paychecks: POST /fin/paychecks/{id}/hand-out-cash posts unplaced remainder to Cash in Hand + Petty Cash payroll_float. Typed employer paycheck on a Sat-Fri week with invoice pay → 409 (no bypass). Paycheck list sorted by pay week. Tested iteration_322.

- 2026-06: Paycheck Intake "Missing from old portal" (SA): legacy invoice lines with no paycheck grouped by resident; type split → Add (pending via paychecks-owed/{line} entry), Hide via dismiss note, full paycheck list per resident with Hide voided. Tested iteration_323 (block-unmount bug fixed after).

- 2026-06: SA paycheck Archive (void+reverse money, archived), Restore, Delete (reverse, audit snapshot, unlink invoice lines) — POST /fin/paychecks/{id}/archive|unarchive|delete. Paychecks tab hides voided by default + Archived view. Tested iteration_324.

- 2026-06: Expected-paycheck banners on resident Financial tab now open Paycheck Intake at that week + auto-open the Log paycheck form; expected entries with a linked non-voided paycheck read as posted; owed_rows include_archived for intake/picker. Tested iterations 325-326.

- 2026-06: Resident 5 boxes now paycheck-only (finance_engine/box_truth.py paycheck_boxes/display_balances): Rent/PACT Fee = total paid from verified paychecks; Savings/Cash = paychecks − withdrawals; LOC = uncovered stay weeks ($300) + borrowed − repaid. Used by /fin/residents/{rid}/balances, roster, Life Pass, card summary, partner portal, review data, paycheck LOC payback cap. Ledger-based validations (Move money, savings approval) still use derive_balances. Tested iteration_327.

- 2026-06: LOC fix — box_truth now uses TOTAL charged for the stay (weeks via dues.move_in..friday(today), $175+$125, minus fin_dues_deferrals waived/deferred weeks) − total Rent+PACT Fee paid by verified non-archived paychecks (no per-week matching, which mis-mapped Sun→Sat pay periods). Verified via curl (Tina preview: 14 wks, 4 waived, 3000 charged).

- 2026-06: Hand out cash now also works for ANY approved paycheck with no Petty Cash register row (cash_registered flag on GET /fin/paychecks); posts only the Petty Cash row (payroll_float/cash_back), never a bank deposit; pre-Nov-1 approvals warn. Mirror sync fix: unique-key clash in mirror mode → live row wins (preview-only clashing row deleted). Verified via curl.

- 2026-06: Paycheck Intake source "cash_payment" (resident hands cash): form auto-splits Rent→PACT Fee→Savings (no Cash in Hand/tithe, 422 otherwise); auto-verified on save; Petty Cash +gross (cash_receipt, reversed on void/archive/delete); counts in paycheck-only boxes. Verified via curl end-to-end + cleanup.

- LEARNING: when using search_replace near route decorators, never include the next @r.get line in old_str without re-adding it (caused prod 405 on GET /fin/paychecks).

- 2026-06: Old-portal sweep (SA, Invoices card): GET /api/fin/legacy-sweep lists old-site landlord_labor_invoices not imported (by legacy.source_id), POST /import imports with lines/PDF/receipts (ported from scripts/legacy_landlord.py). Root cause of missing 90B32E31: created on old site Oct 20, after Oct 16 import. Sweep found only that 1 of 132 labor invoices missing. Old-site paychecks: 494 vs 315 imported (179 not imported, many mirror/dup rows — not yet analyzed). Tested iteration_328.

- 2026-11: Missing Week Alerts inside the Invoices "Old-portal sweep" panel: GET /fin/legacy-sweep now returns gaps (Sun–Sat weeks a regular vendor — 3+ invoiced weeks in a row — skipped while still invoicing ≥2 of the prior 3 weeks, through last finished week), with on_old_site hint; "No work that week" → POST /fin/legacy-sweep/gaps/dismiss (fin_invoice_gap_dismissals).
- 2026-11: Old-portal paycheck sweep (Paycheck Intake, SA): GET /fin/legacy-sweep/paychecks (494 old · 167 deleted on old · 315 here · 16 not brought over · 13 really missing on preview; already_here match ±3 days same gross; invoice hint) and POST /fin/legacy-sweep/paychecks/import → pending_verification paycheck (legacy.collection resident_financial_literacy.paychecks), split balanced to gross. Tested iteration_329 (split-over-gross bug fixed after).
- 2026-11: Auto-drafts removed (recurring.py): no bill is auto-paid anymore (autopay_due gone, autopay False on bills/registries, auto-draft/auto-pay labels dropped). Every bill the system auto-paid (auto_paid True) is put back to unpaid on calendar load (bank posting reversed, bank txn removed, audit bill_marked_unpaid). Outflow calendar rows show paid/unpaid with Mark paid (POST /api/finance/bills/{id}/pay from ...1403) and Mark unpaid (POST /api/fin/recurring/bills/{id}/unpay, SA). Verified via curl round trip (net $0).
- 2026-11: FIX bank vs bill mismatch: marking a bill unpaid now REMOVES its payment from the bank (register rows bill_payment + any reversal archived with key renamed so re-pay posts again, balance given back, fin_bank_transactions by bill_id removed) — recurring.clear_bank_rows. undo_auto_drafts also cleans any unpaid bill still showing on the bank. Verified via curl pay→unpay round trip (balance back, 0 rows).
- 2026-11: REVERTED money changes per user ("only remove the auto draft, don't move money"). recurring.restore_auto_drafts (one-time, fin_settings auto_draft_restore_v1) restores archived register rows, undoes system reversals, un-removes bank txns, puts auto-paid bills back to paid; match_bank keeps bill = bank. Unpay endpoint + Mark paid/unpaid buttons removed. Kept: no future auto-pay, no auto-draft labels. Simulated deploy1→deploy2→fix on a DB copy: balance & every bill status identical to start.
- LEARNING: user asks to "remove" a label/feature → never change money/balances or paid status without explicit confirmation.
- 2026-11: FIX invoiced paychecks not registering (Quashawn Burgess + all residents). Root cause: old-portal paychecks imported without (or with one-week-off) links to their invoice lines; owed_rows hid those lines with a loose "same amount within 30 days" match that never linked. New finance_engine/invoice_pc_sync.py (runs at startup, on GET /fin/flow/dues/{rid}, GET /fin/paychecks-owed): relink_by_name (paycheck's old invoice # wins), link by name/amount+date, auto-log verified no_cash paycheck when no paycheck is near (auto_logged_by_sync), review (left in Invoice Paychecks) when another-amount paycheck sits in that week, drop_orphans voids+reverses superseded sync auto-logs, stamps paychecks.invoice_week. Owner rule: invoice paycheck counts in friday(period_end + 1 day) (selflog_undo.pay_week; staff pins win); pc_week/_paid/_week_cash_map honor invoice_week. Preview: 49 linked, 53 auto-logged (18 active residents), 4 re-linked, 1 duplicate voided. iteration_330 + self-verify.
- 2026-11: Scheduler · Communications (NOT deployed yet per user). backend/sch_engine/comm.py (/api/sch/comm/*; collections sch_comm_cards, sch_comm_messages, sch_comm_items, sch_comm_reads). PMC = super_admin or will.s/heather.a/andrew.m emails: create/edit/archive/restore cards, add/edit/done/soft-delete action items. Members only (staff + partner desk users) see/post. Action items read straight into GET /api/sch/events as 'comm-<id>' (members: detail; non-members: timed items as bare "Busy"; all-day hidden) — never copied to sch_events. Unread badge + Resend email to other members (background task). card_access exempts /api/sch/comm/. UI: Scheduler header "Communications" button + deck card → sch_comm window (CommCenter/CardForm/CardView/ActionItems). Tested iteration_331 + fixes (18/18 pytest).
- 2026-11: "How the resident paid us" on Paycheck Intake (NOT deployed). PaycheckIn/PaycheckPatch.received {check, cash}; required (check+cash = gross) on every intake paycheck that isn't invoice-backed, a legacy backfill or a no-cash correction. On verify (cash_ledger.on_paycheck_verified): check → bank ...1403 (check_deposit); Cash in Hand comes out of the resident's cash first → Petty Cash gets cash − cash-in-hand (cash_receipt) or, if their cash is short, Petty Cash pays the rest (cash_back). Old paychecks without `received` keep the old posting. Form: PaycheckForm Received box (fin-paycheck-form-received-check/-cash); rows show "Paid by check … + cash …". Self-tested via curl (3 cases + void reversals net 0) + screenshot.
- 2026-11: Communications now a Scheduler Engine tile (cap_sch_05 → window sch_comm; nex_os migration add_cap_sch_05; anyone with Calendar access gets it as view; partner default cards). Previously only reachable from the calendar header.
- 2026-11: Communications project cards restyled to the signature capability-tile design (tone top bar, icon chip, serif title, mono stat line; 2-col grid) + card header panel.
- 2026-11: "Remove — Correction" on EVERY bank / Petty Cash / Citizens register line (super admin only, reason required; opening balance & imprest excluded). finance_engine/register_remove.py via POST /api/fin/cash/register/{id}/remove-correction {reason}: archives the line + reversal + sibling lines of the same event (paycheck deposit & cash lines, transfers), rebuilds balances, and undoes the source (owner's choice): paycheck → back to pending approval with resident ledger reversed; bill → unpaid; employer invoice payment → reversed; manual transaction → removed; landlord payment → voided. Audit action register_entry_removed.
- FIX: every bill payment / manual deposit shared ONE Transactions row (external_id None, overwritten each time). Now bill:{id} / deposit:{ref}; recurring.backfill_bill_txns (one-time, fin_settings bill_txn_backfill_v1) gave each paid bill its own row (11 on preview). Old overwritten deposit rows NOT rebuilt (would trigger 10% reserve holds).
- 2026-11: Log paycheck form now has a 'Pay off LOC' split box (backend Split.loan already existed, posts loan_repaid; capped at LOC owed). Shows 'Owes $X · pay all' from GET /fin/residents/{rid}/balances line_of_credit_total. SPLIT_KEYS gained loan, so edit/legacy/owed/split views show it too.
- 2026-11: Owner rule: an APPROVED paycheck settles the resident's Rent/PACT week even while the employer invoice is unpaid (dues._paid, apply_moves, ledger_weeks.ledger_map no longer split into *_pending). Landlord owed still waits for received money (rent_escrow_received unchanged).
- 2026-11: Register lines show 'Resident · name' (cash_ledger._with_residents: paycheck ref → resident, employer_payment ref → invoice line residents, bill.resident_id, or manual tag). SA can '+ Tag resident' / change / clear on any line: POST /api/fin/cash/register/{id}/residents {resident_ids} (reference only, no money). GET /api/fin/cash/residents-list.

## 2026-06 Comm cards PMC fix
- sch_engine/comm.py is_pmc: super_admin, 3 named lead emails (Will, Heather, Andrew), plus Andrew McDonald partner_user account (PMC_PARTNER_NAMES). staff_permissions pmc intentionally NOT used (user choice).

## 2026-06 Ministry Card charge edit
- PUT /api/fin/ministry-card/{tid} edits all charge fields (PMC/SA via _leader). Line of Credit: old LOC txn voided, new one posted if charge_resident. No reason/history (user choice). UI: Edit button per charge row opens inline ChargeForm (testids mc-edit-{id}, mc-edit-{id}-charge-save/cancel).

## 2026-06 Move money fixes
- moves.py validates against display_balances (paycheck boxes) — fixes "Cash in Hand only has $0" mismatch.
- loan_repay requires deposit_to petty|bank → cash_ledger post kind loc_repayment tagged resident_id.
- box_truth counts staff_money_move transfers on checking/savings (past + future).

## 2026-06 Comm chip + outside-employment week
- Comm board: NEW MESSAGE chip (comm-card-unread-{id}); /sch/comm/cards sorts unread cards first.
- box_truth: outside_employment(rid) (pin self_logs, or no invoice lines) → current in-progress week not charged to LOC until its Friday passes. User chose: paycheck covers the week worked.
- Jeffrey Childers preview: LOC 600→300; remaining 300 = week ending 2026-08-07 has no paycheck. Production data check sent to deployer (pending).
- Live check (deployer RCA): Jeffrey paycheck d3c26371 (11-06) was counted in week 11-13 because self-logged paychecks used the logged date. Fixed: pc_week uses friday(pay_period_end) when no for_week/invoice_week/received vendor check; dues.py lines ~192 and _week_cash_map use pc_week; weeks_for skips charging the in-progress week for outside-employment residents (wait_wk). Iteration 332 passed 20/20. Known: Jeffrey LOC differs between screens ($300 balance card vs $66.07/$366.07 weekly board) — pre-existing; not fixed.

## 2026-06 Recurring bills + register date order
- recurring.py: fin_recurring_overhead is now editable (flag fin_settings overhead_editable_v1 stops sync_overhead from resetting). Endpoints GET/POST /api/fin/recurring/items, PATCH /items/{id}, POST /items/{id}/stop (cancels unpaid future bills), POST /from-bill/{bill_id}. PMC/SA only. Monthly on a day; creates unpaid bills (no autopay) through next month.
- UI: BillsPage "Recurring bills" button (RecurringBills.jsx panel), Repeat icon make-recurring-{id} per bill, RecurringPill.
- cash_ledger register list + rebalance sort by (date, at); running balance computed by register date.
- Note: preview ...1403 register sum 4886.19 != bank_accounts balance 2800.69 (pre-existing, not changed).

## 2026-06 Spending Report
- backend finance_engine/spend_report.py: /api/fin/spend-report/data|categories|budgets(POST)|pdf (ai=true → Claude Sonnet 5.5 notes). Sources: register (...1403 + Petty) + fin_ministry_card_tx charges. Transfers (petty_replenish, ministry card payments) excluded from in/out. Budgets in fin_spend_budgets (monthly; scaled by days/30.4375). Access: card_access route → Bank card (SA always).
- UI: SpendReport.jsx on /admin/finance/bank (bank-spend-report-card) and Pull Report tile "Spending Report". Week = Sat→Fri.
- Iteration 333: 100% backend+frontend. Known pre-existing: preview has 2 bills with same id opx-google-workspace-2026-12 (duplicate pending, double counts $230.21).

## 2026-06 Resident Leader impersonation
- POST /api/access/preview/leader/{rid} (read-only 1h) and POST /api/access/login-as/leader/{rid} (acting, audited) via access_matrix.leader_target → rl-<rid> desk user. Buttons preview-as-leader-{rid} / login-as-leader-{rid} on SA Console Residents tab for active leaders. TEST_Leader QA resident no longer exists on preview; real leaders: Charisse Farris, Susan Horton.

## 2026-06 PMC leads see all PHI
- resident_engine/access.py phi_lead(user)=sch_engine.comm.is_pmc (SA + 3 named PMC emails + Andrew partner acct). can_phi includes phi_lead. SSN reveal/views + GET /residents/{id}/details use require_phi_lead. Intake EDIT stays SA-only. /auth/me returns phi_lead; ProfileTab shows SSN reveal + full intake for phi_lead.

## 2026-06 Register reconcile checkbox
- POST /api/fin/cash/register/{id}/cleared {cleared} (Bank card access via card_access route). Register GET returns reconcile {cleared_balance, not_cleared_total, not_cleared_count}; opening rows auto-cleared. UI checkbox register-cleared-{id}, totals {testid}-reconcile.

## 2026-06 Re-week staff money moves
- Cause (live, Christopher Scott Hyder c279cedd): savings→Rent $175 + savings→PACT $125 staff moves on 11/11 landed on week 11/13 (week = created_at). Move-between-weeks only scans statement rent/cm lines.
- Fix: fin_transactions.dues_week honored for staff moves (ledger_weeks already did; dues.py savings list now too). POST /api/fin/moves/{rid}/week {txn_ids, week} re-weeks a move (logs week_history). weeks_detail rows carry staff_moves[]; UI StaffMoves (LockWeek.jsx) "Count in week… → Move" (testids flow-duesr-staff-move-*). MoveMoney transfer has optional "Counts in week ending" (for_week). New moves get move_id.

## 2026-06 Week picker everywhere
- WeekPick.jsx (this week + next + last 16 Fridays) on Move Money (all kinds → for_week → dues_week on every row) and Savings request Approve (ReviewIn.for_week). dues._loc_weeks + _other_loan honor dues_week.

## 2026-06 Invoice line assign
- Live INV-20261106-3E08 (Darrin Long b8998e68): $600 escrow line had no resident; generic invoices have no flow → pc sync skips. POST /api/fin/invoices/{iid}/lines/{lid}/assign {resident_id,pay_amount?} → line becomes payroll w/ line_pay, invoice flow=receivable kind=resident_labor, runs invoice_pc_sync.sync(rid). Approve now 422 if a header resident has no pay line. UI: ResidentBreakdown AssignLine (fin-inv-assign-*).

## 2026-06 Financial Statement PDF (banker/investor)
- GET /api/fin/flow/statement-pdf?month=YYYY-MM|all&week=&ai= (SA). finance_engine/statement_pdf.py: cover, AI exec summary (Claude Sonnet 5.5), key figures vs previous period, statement of activities (spend_report gather on registers), program activity (flow overview categories), cash position (register balance at period end, Ministry Card, trust buckets, LOC), notes. No resident names. UI StatementTile on Finance Report home (flow-statement-pdf).
- Note: program figures mirror Finance Report overview (Nov 2026 preview shows $0 employer pay in; escrow held $59k) — verify those numbers with user.

## 2026-06 Wage figures fix
- Cause: flow.vendor_rows only counted paychecks with vendor_check_id/waiting; invoice-generated paychecks (invoice_id, no ledger payroll row) were never "money in". Now counted on invoice paid_at date when invoice status=paid, skipped on locked-statement days (May–Oct locked) and when unpaid. Locked months unchanged (Sep 45,745.99 / Oct 31,188.95). Nov preview 0→3,361.94.
- Statement PDF: new row Wages earned (verified paychecks by pay_period_end) + Employer pay received (cash in).
- OPEN: held-in-trust escrow jumps to $59k in Nov from 212 escrow "correction" credits (reference_type paycheck_correction, $32.8k) created in Nov — needs investigation before statement goes to a bank.

## 2026-06 Statement PDF: PACT Fee
- Key figures now list Rent collected, PACT Fee (case management fee) collected, Resident payouts, Landlord rent checks. PACT = flow internal cm + old-portal locked-statement "cm allocation" lines (not removed). Oct preview: 5,699 + 2,968.75 = 8,667.75. Old portal raw Oct cm retained 10,049 includes 4,350 lines staff REMOVED in statement review.

## 2026-06 Trust funds fix (statement PDF)
- Cause: 2026-11-05 "System · rent share repair" posted 212 escrow correction credits ($32.8k) backfilling missing rent splits of May–Oct paychecks; raw escrow bucket (credits − weekly assessments) never matches cash held. Statement now: held = savings bucket + (all rent withheld to date − all landlord checks to date) via month_cats(2000-01-01, t); cash in hand excluded. Nov preview 64,259 → 19,971; Oct 21,043. Finance Report card itself still shows raw buckets.


## 2026-06 Old Portal Sync (per resident, SA + PMC)
- finance_engine/legacy_mirror.py · /api/fin/legacy-mirror/{rid}: GET status, POST parse (old-portal "Invoice-Driven Ledger" PDF, pypdf deterministic parser), POST preview {weeks, cutover}, POST apply {weeks, cutover, note, header, match_totals}, POST undo {note}. Collection fin_legacy_mirrors (one active per resident).
- Apply (weeks <= switch-over date): matched paychecks get for_week = old Friday + old split (+ ledger correction rows, reference_type legacy_mirror); missing ones logged (source_info.kind old_portal); unlinked extras voided; auto-superseded dupes closed; staff week fixes (dues_week_adjust/dues_week_bucket) counter-booked; optional Cash/Savings set to old totals via withdrawal / savings_withdrawal rows; LOC re-synced. Board overlay: dues.apply_moves -> apply_mirror (after locks) shows old figures; rows flagged old_portal.
- Undo: deletes only the sync's own posted rows + created paychecks (copied to fin_audit_log), restores paycheck fields/statuses. Verified exact round-trip.
- UI: Financial tab card "Old portal sync" (OldPortalSync/Grid/Preview.jsx). Robert Smith tested in preview and left UNDONE for the user. Sample PDF /app/memory/samples/robert_old_portal.pdf.
- Note: balance tiles (box_truth.paycheck_boxes), board LOC and ledger loan are 3 different LOC numbers (pre-existing).
- 2026-06 follow-up: default switch-over = last PDF Friday with pay; preview `warnings` (weeks where new portal has pay the old portal doesn't). POST /api/fin/legacy-mirror/{rid}/cutover {cutover, note}: re-runs the active sync with an earlier date from stored weeks (no re-upload); mirror stores match_totals. Bug fixed: matched paychecks get supersede_override=keep, which made pc_truth restore their set-aside duplicates on restart; pc_truth now skips weeks <= an active sync's cutover (legacy_mirror.frozen) and undo re-hides any paycheck restored while the sync was on. Live Robert: sync 1579c77d cutover 2026-11-06 -> user should use "Change switch-over date" to 2026-10-23.
- 2026-06: Invoice "Move to week" — fin_invoices.pay_week_override (Friday) honored by selflog_undo.pay_week (board _paid, ledger_map, invoice_pc_sync invoice_week). POST /api/fin/invoice-week/{iid} {week|null, note} (SA/PMC), re-syncs paycheck invoice_week + LOC for every resident on the invoice. UI: InvoiceWeek.jsx in each week card (hidden on old-portal weeks). Robert live: #0C2C155F (Oct 30–Nov 5) overlaps #547D944A (Oct 25–31), both land Nov 6 → move #0C2C155F to Nov 13.
- 2026-06: Invoice paychecks — (a) rest of gross after Rent $175 + PACT $125 goes to Cash in Hand (invoice_pc_sync make + paychecks_owed autolog split; one-time-per-paycheck backfill invoice_pc_sync.rest_to_cash() for auto-logged invoice paychecks, guarded by rest_to_cash_at; runs inside sync). (b) Owner rule change: rent/PACT from a paycheck whose employer invoice is unpaid now show as PENDING ("Awaiting employer") in ledger weeks (ledger_weeks.ledger_map `waiting`), settle when invoice marked paid; LOC not charged while pending. invoice-week moves limited to Fridays CUTOVER..today+21d; UI "Back to automatic week". Tested iteration_335.
- 2026-06: Savings/Rent/PACT → Line of Credit moves are ledger-only (moves.py: deposit_to only for Cash in Hand).
- 2026-06: Life Pass roadmap answers (re_residents.roadmap.stabilization[].questions[].answer.needs_review) now feed Pillar Board "Needs review" (pillar_board rows.roadmap_review, counts.review) + POST /api/re/residents/{rid}/roadmap/{stage}/questions/{i}/review {decision approve|more, note}; 'more' returns it to the resident's Life Pass with staff_feedback. Amy Cook's old legacy pillar answer left archived (owner choice).
- 2026-06: Paycheck Intake employer: re_residents.fin_employer_id/fin_employer_name; PATCH /api/fin/residents/{rid}/employer; Employed requires employer (422); dropdown of ALL fin_vendors + add new (type labor) next to name (FinRoster nameExtra); pre-fills Log Paycheck.
- 2026-06: Resident Files: DocPreview.jsx in-app viewer (pdf iframe / image / download / open in new tab); click name or Open. Tested iteration_336.
- 2026-06: Financial Admin — staff perm `financial_admin` + seeded sys_roles "Financial Admin" (cards ['cap_fin_20']); card cap_fin_20 "Financial Admin" (modal fin_admin, FinAdminContent.jsx). finance_engine/fin_admin.py: GET /api/fin/fin-admin (12 Fridays: paid/unpaid, earns = $15 × min(cm_paid,125)/125 (cm_pending = "waiting on employer", earns once invoice paid; owner Jun 2026), potential, missed, payout); POST /pay {week, account bank|petty} posts fin_cash_register kind fin_admin_pay (unique live payout per week index), POST /unpay reverses. card_access rule for /api/fin/fin-admin. Tested iteration_337.
- 2026-06: Financial Admin Friday text — sms_panel TRIGGERS "fin_admin_friday" (Fri 17:00 ET, runs via existing sms-rules cron; audience = Financial Admin role holders + super admins; message "{recap}" from fin_admin.friday_text). Seeded enabled on first boot (DISABLED in preview DB to avoid real texts from preview data). Monthly statement PDF GET /api/fin/fin-admin/statement.pdf?month=YYYY-MM (reportlab) + "Download PDF" on the card.
- 2026-06: Nightly live→preview mirror was not landing since Nov 9: preview webhook-crons still target the OLD preview host (ee5f6ec3…preview.emergentagent.com); cron reconcile API unreachable from pod. Fix: data_sync.catch_up() startup loop (every 10 min; after 2:30 AM ET starts the mirror if no nightly run since 2 AM; claim key catchup:<date>). Ran a manual mirror 2026-11-14. sms-rules + doc-reminders crons now no-op when mirror_on (preview mirroring live) to avoid duplicate texts/emails.
- 2026-06: Docs "Lock access until signed" — doc_library.lock_access (PATCH /api/docs/library/{lid}); mine() returns documents[].locks_access + locked count (SA always 0). SignWall.jsx full-screen overlay (reuses SignList: profile step + blanks + wizard) mounted in ProtectedRoute (staff/partners on desk, skipped for SA and login-as), partner portal, resident Life Pass portal. index.css lifts Radix dialogs above the wall. Tested iteration_338/339.

## 2026-11-14
- SMS rule `pact_owed`: Wednesdays 1 PM ET, texts residents with unpaid PACT for the coming Friday (incl. pending invoice). Adrienne Battle (a.b.battleconsulting@gmail.com) given `financial_admin` permission + mobile via startup migration; Friday recap audience includes holders of that permission. Published.
- Documents: "Only specific people" audience + "Also needs to sign" picker (anyone: residents/staff/partners/vendors, multi). Stored as `doc_library.extra_people`; `ensure_picked` sends; PATCH `extra_people` edits (removed picks voided). GET /api/docs/people. Tested iteration_340.
- Backlog: show picked-people docs in "Who's missing what" grid.
- Document Template Builder (2026-11-14, NOT deployed per user): new uploads are drafts (`doc_library.draft=true`) and open a 4-step builder (Who signs: any mix of groups + specific people + auto-send; Fields: Name/Date/Signature/Initials/Custom text tools; Order; Save). Save = PATCH who + PUT fields (with `order`) -> live and sent. `also_audiences` for combinations; `initials` key stamped in script. One signer per copy; PMC signatures automatic. PMC permission/super admin only. Legacy docs (ready=false, no draft flag) remain live. Tested iteration_341/342.
- 2026-11-14: Builder palette adds PMC · Will/Heather/Andrew tools (auto-sign); 'Signature' renamed Signer's signature. Save template accepts resign=true -> signed copies set to 'replaced' + fresh pending for same person. Not yet deployed.
- 2026-11-14: People card (cap_people, /api/people, people_engine.py): roster of staff/partners/vendors + profile card (Profile, Documents w/ signed View/Download + send + remind, Notes people_notes, Linked residents, Archive/restore people_log). PMC/SA only. Super admins can't be archived from People (SA Controls only). Tested iteration_343.
- 2026-11-14: Paycheck Intake row 'Invoice' button (fin-paycheck-invoice-{rid}) opens fin_labor_invoice window: LaborInvoiceForm prefilled w/ main employer, Sun→Sat work week paid on roster Friday, single resident line; different employer = '2nd job' tag + line.second_job; main employer unchanged. Backend 409 if same resident+employer+pay week already invoiced (non-voided, non-archived). Tested iteration_344. Not deployed.
- 2026-11-14: Accounts page (Staff/Partners/Residents/Vendors tabs): Documents button per row (modal reuses PersonDocs; /api/people/resident/{rid}/documents) + Archive/Restore (never super admins/self) + Show archived toggle. Archived staff hidden from sch staff, SA staff picker, memo staff + memo send; resident archive now voids pending doc_requests. Tested iteration_345. Not deployed.
- 2026-11-16: Safety Floor for short invoice paychecks (< $300 Rent+PACT, pay weeks from Nov 1): board invoice path (dues._paid) and split_line use 35%/35% paid in full; invoice_pc_sync auto-logs short lines at floor split, rest Cash in Hand. floor_fix() ledger-corrects short verified paychecks (skips hand-edited); one-time startup migration floor_fix_long_v1 applies it only to Darrin Long (owner fixes others manually). Deployed.
- 2026-11-16: Reimbursement Batch on ...1403 register (fin_cash_batches; /api/fin/cash/batches create/undo/cleared, SA only for create/undo). Grouping only: rows get batch_id, balance unchanged; transfers (petty_replenish, cash_back, etc.) can't be batched; remove-correction/undo_replenish blocked on batched rows. UI: CashLedger.jsx Row/Register + RegisterBatch.jsx (BatchLine expandable, BatchForm memo+check#+date). Tested iteration_346. NOT deployed.
- 2026-11-16: Deposit batches added (batch kind 'deposit' for money-in lines, memo + deposit slip #); separate '+ Deposit batch' button (register-deposit-batch-start). Self-tested (API + screenshot). NOT deployed.
- 2026-11-17: Paycheck Intake schedule pill (fin-paycheck-schedule-{rid}): green 'Schedule · Nh' if work shifts in board Sat→Fri week, red 'No schedule' if employed w/o shifts. /api/fin/residents returns work_hours. Tested iteration_347. Not deployed.
- 2026-11-17: Schedule pill is now a button opening res_work_schedule window (WorkScheduleWindow.jsx -> WorkWeekEditor staff mode, startWeek = Monday after board Saturday); save refreshes intake board. Self-tested via screenshot. Not deployed.
- 2026-11-17: NCN board C2C pills (C2CPills.jsx; GET /api/fin/penalties/c2c?rids=): Employed, Schedule, Paycheck, Rent & PACT, Check-in (7d), CM session (re_checkins 7d), Docs, Baseline, No NCN; SMS pill -> POST /api/fin/penalties/c2c/{rid}/text (SmsNotificationEngine, honours STOP). Pills hidden < md. Self-tested; real send not tested. Not deployed.
- 2026-11-17: NCN C2C pills now open the area to fix (employed->Paycheck Intake, schedule->work week editor, paycheck->Log paycheck, rent->resident Financial tab, check-in->Check-ins tab, CM session->Sit-Down Session, docs->Documents tab, baseline->Roadmap tab, NCN->penalties detail); board refreshes on focus/events. CM session counts only submitted/reviewed check-ins.
- 2026-11-17: NCN SMS dialog can copy staff (GET /api/fin/penalties/c2c/staff; cc_staff_ids on text -> each staff gets 'Copy · X texted Y: msg'). Self-tested UI; real send not tested. Not deployed.
- 2026-11-17: NCN C2C pills only open if user has the target card (CARDS map in C2CPills.jsx: employed/paycheck cap_fin_02; schedule/rent/baseline cap_00; checkin/session cap_re_checkin|cap_00; docs cap_re_docs|cap_doc_center|cap_00; ncn cap_fin_04); otherwise color shown, locked. Verified with a temp staff (cap_fin_04 only): 392 locked, NCN pill opens.
- 2026-11-17: Every paycheck must come from an invoice: POST /fin/paychecks 422 for employer_paycheck/outside_income (cash_payment & legacy_backfill allowed); resident portal log already 410. PaycheckForm: loads owed + week invoices when opened bare; if week already logged -> 'already logged' panel + 'Add a 2nd-job invoice'; else NeedInvoice -> LaborInvoiceForm prefilled (Sun→Sat work week paid on that Friday; hint LIFE LLC / OUTSIDE SOURCE INCOME). labor-invoices create runs invoice_pc_sync for its residents (paycheck auto-logged). drop_orphans voids auto-logged paychecks of voided invoices. StaffLogPaycheck non-backfill opens fin_paycheck_form. Outside income option removed. Tested iteration_348/349 + self-check. Not deployed.

## 2026-11-17 — Invoice preview, portal pill, SMS NCN, exact-amount invoices
- Paycheck "Invoice-backed" pill opens a read-only invoice preview (InvoicePreview.jsx, GET /api/fin/invoices/{id}).
- NCN board: "Portal Nh ago" pill per resident (from sys_presence), red when >24h or never; days shown past 48h. API: /fin/penalties/c2c returns areas[rid].portal_seen.
- NCN board SMS: "Give an NCN" checkbox → $10 restitution straight to LOC (SA/case manager only). If the text fails, 422 and nothing is charged.
- Labor invoices with an exact amount: bill = resident pay = exact amount, agency share $0; hours/rates stored as 0; PDFs show "Exact".
- Tested: iteration_350, iteration_351 (502→422 fix and generic PDF "Exact" applied after).

## 2026-11-17 — AI weekly check-in questions + NCN pill filter
- Sit-Down Session "Conversation": 10 tap-answer questions (2 per group, 4 options best→worst) are AI-written (Claude Sonnet 5.5) per check-in from the resident's last weekly review; week 1 uses the C2C intake baseline; else standard. Stored on re_checkins.question_set (GET /api/re/checkins/{cid}/questions, POST /{cid}/questions/ai to swap a draft's standard set). Answers validated against the set and store short/prompt.
- NCN board: removed open/owed chips; "Show" dropdown multi-select filter of pills (saved in localStorage).
- Tested: iteration_352 (100%); minor follow-ups applied after.

## 2026-11-17 — NCN board sort
- "Worst to best" (most red pills first, counting only pills shown by the filter; ties A–Z) replaces "Most urgent" on the NCN board and is the default. Tested iteration_353.

## 2026-11-17 — One place at a time (People)
- Moves (people_moves.py) now retire the old staff/partner record (archived, linked); moving an active resident needs Archive first; Super Admins cannot be moved.
- Startup catch-up retire_past_moves retires sources of earlier moves (fixes Carrie Bolden on prod after deploy).
- People directory: PMC partner rows fold into the staff card (PMC partner record pill); other clashes flagged "Also X · pick one" → POST /api/people/keep-one archives the others.
- Tested iteration_354 (backend 14/15, frontend 100
## 2026-11-17 — One place at a time (People)
- Moves (people_moves.py) now retire the old staff/partner record (archived, linked); moving an active resident needs Archive first; Super Admins cannot be moved.
- Startup catch-up retire_past_moves retires sources of earlier moves (fixes Carrie Bolden on prod after deploy).
- People directory: PMC partner rows fold into the staff card ("PMC partner record" pill); other clashes flagged "Also X · pick one" → POST /api/people/keep-one archives the others.
- Tested iteration_354 (backend 14/15, frontend 100%). Open minor: move back to a retired kind blocked by email check; email-only keep-one doesn't write linked_accounts; dialog offers keeping a non-SA record vs a Super Admin (403 after save); pmc_lead keep-one via API.

## 2026-11-18 — SMS Log card + Scheduler heads-up texts
- New board card "SMS Log" (cap_sms_log → window sms_log): SentLog defaulting to Delivered, filters for sent/failed/skipped; SA-only (sms_view_log).
- backend/sch_engine/sms_notify.py: fire-and-forget heads-up texts (no message body). Comm board new message / action item → all card members except writer. Calendar tasks → staff/partner assignees; events → assigned staff, residents, partner (one text per series).
- Prod: SMSGate delivery webhook never registered → 0 delivered rows. SA must click "Connect delivery reports" in SMS Log/SMS window on the live site.
- Tested iteration_355 (13/14). Open minor: "Other" trigger filter also includes comm/calendar texts (TRIGGER_OF in sms_panel.py).

## 2026-11-18 — Reminders, card mute, Other filter
- 1-hour reminder texts (send_reminders in sch_engine/sms_notify.py, run by the existing 15-min sms-rules cron): calendar events (staff, residents, partner) + timed comm action items (card members minus muted); one per item via reminder_sent_at.
- Per-card text mute: POST /api/sch/comm/cards/{cid}/mute; CardView "Mute texts" button; muted members skipped for message/item/reminder texts.
- SMS log "Other" filter excludes comm/calendar/reminder categories (TRIGGER_OF).
- Tested iteration_356 (100%). Open minor: rescheduled events don't re-arm reminder; /api/sms/log triggers list missing new triggers.

## 2026-11-18 — Board PDFs
- "Download PDF" on Invoice Funding & Landlord Payables (GET /api/fin/landlord-payables/pdf, all-time checks/funding) and TEA Organization Ledger (GET /api/fin/org-ledger/pdf, all-time summary: totals, per-week lines, landlord escrow). finance_engine/board_pdf.py (reportlab, landscape). Self-tested via curl + PDF review.

## 2026-11-18 — Removed old $1,000 rules
- Expenses of any amount save as approved; bills of any amount can be paid by anyone with access (no partner-only rule). One sign-off clears an expense still held from the old rule. (backend/finance.py, BillsPage.jsx, OverviewPage.jsx)

## 2026-11-18 — James Shaw fixes / one source for Savings + LOC
- invoice_pc_sync: new invoice paychecks always use default_split (Safety Floor 35/35/30 under $428.57; was skipped for $300–$428.56). Old paychecks untouched (owner choice).
- PaycheckForm: invoice paychecks already logged in the last 14 days show "already logged from invoice #…" instead of "create an invoice".
- box_truth.paycheck_boxes savings = full savings ledger (owner choice) → header matches week card.
- Owner rule: LOC charges every stay week since move-in (header). dues.since_move_in() adds the gap as loc_opening carry on GET /fin/flow/dues/{rid} so week-card Balance + LOC total = header. Locked old-portal savings_week shifts can still make card savings differ (e.g. Robert Jefferson Smith).

## 2026-11-18 — Add partner + no cards for new people
- System Console · Accounts · Partners: "+ Add partner" (POST /api/console/partners) creates an active partner, a partner desk login and a PIN setup link.
- New staff (POST /api/console/users, non-SA) and new partners start with card_access {} + cards_pending (no cards, no Program Stats) until a SA saves cards in SA Controls · Access or assigns a role (both clear cards_pending).

## 2026-11-18 — Access Matrix = one source of truth
- Staff Access tab removed from SA Controls. Access Matrix shows every card (See/Edit) + "Actions on this card" switches (staff_permissions / partner portal permissions; homes in card_access.STAFF_ACTION_HOME / PARTNER_ACTION_HOME). PUT /api/access/person/{kind}/{id} saves card_access + actions.
- Removed other editors: Console staff/partner/vendor dialogs, Partner Directory Permissions tab. Old write endpoints return 410.
- Roles = quick-fill: staff role assign copies cards + switches; staff role perms no longer merge live. Migration access_one_source_v1 copied role perms onto staff.
- Tested iteration_357 (backend 12/12, frontend all flows). Open: partner role defaults still live; actions tickable on No-access cards; switching person drops unsaved changes; "staff access" wording in cap_re_sa subtitle.

## 2026-11-18 — Resident ID upload
- Portal More → Your documents: State ID / driver licence card (camera or file, image/PDF ≤10MB). /api/lp/portal/resident/id-document (GET/POST, /file). New upload replaces: old row deleted, old file emptied.
- Staff: shows in resident Documents only with view_resident_phi (list filtered, file 403 otherwise). Tested iteration_358 (100%).

## 2026-11-18 — NCN Compliance Analysis (Resident Actions)
- New card cap_fin_ncn_trend (window fin_ncn_trend) inside Resident Actions. finance_engine/c2c_trend.py: daily snapshot of all 9 NCN-board pills per resident in fin_c2c_daily; 6 AM ET via the 15-min sms-rules cron (morning()); 30 days rebuilt from history (employed/rent_pact null on rebuilt days); migration c2c_trend_v2 rebuilt after Docs-pill fix.
- GET /api/fin/c2c-trend?days=2|7|30&resident_id → series, today/yesterday, trend arrow (shared known pills only), flips (turned red/green), residents worst first. POST /snapshot (SA). UI: Day/Week/Month, program or one resident, recharts line chart.
- Tested iteration_359 (backend 18/18, UI 100%); fixed Docs pill (sent_at), ET day end, fair trend arrows.

## 2026-11-18 — People board actions
- People board: "+ Add" (tab-aware: staff/partner/vendor dialogs; Everyone → menu), row actions Access (embedded Access Matrix via fixed prop — same single source), Move (staff/partner → any group), Archive/Restore. SA only; SA/owner/self rows protected. Tested iteration_360 (100% after NEW_USER fix).

## 2026-11-18 · People board polish + PMC full access
- Ledger / Landlord Payables PDFs confirmed working (they use reportlab; the "fitz" error came from an old preview script only)
- Esc closes only the open dialog/menu; the floating window closes on the next Esc (window-capture listener, top window only)
- Welcome SMS on add (staff → /login link, partner → PIN setup link), logged in SMS Log (category "welcome"); mobile number now REQUIRED to add staff/partner (vendors already required)
- Vendors can be moved to Staff/Partner/Resident (people_moves contract_vendor)
- People rows: Access / Move / Delete in a "⋯" menu; mobile hides pills so names show
- PMC (staff with "pmc" permission, partners type pmc_lead) are never read-only: roles.resolve_access upgrades every card they hold to Edit; pmc_lead partner desk gets "pmc" permission and skips partner path blocks except console/roles/cv admin/re sa
- Backlog: partner type labels in Move dialog are raw keys (e.g. "pmc lead"); Partner Tile suggestions; Sheets sync for case_notes; Custom Picks to backend; ACH payments

## 2026-11-18 · Communications PDF attachments
- Every Communications card thread: paperclip attaches up to 5 PDFs (20 MB each) to a note; stored in Emergent Object Storage (nex-engines/comm/{card}/{file}.pdf)
- POST /api/sch/comm/cards/{cid}/messages/files (multipart body + files), GET /api/sch/comm/cards/{cid}/files/{fid} (members only, PDF magic-byte check)
- Email/SMS heads-up mention the attachment

## 2026-11-19 · NCN board compliance warnings
- NCN board (Active tab): tick residents (or "Select all with red pills") → "Send compliance warning" with a Fix-by date → each gets ONE text: their red pills + how to fix each, green pills ("Doing well"), warning of $10 NCN filing fee per infraction
- fin_c2c_warnings (pending/replaced/charged/cleared/error); enforce() runs in the 15-min SMS cron: after the deadline day (ET) one $10 restitution NCN per still-red pill (open-NCN pill never charged) → LOC, and ONE summary text with all infractions + total
- SMS dialog "View history": last board text, past warnings, recent NCNs (GET /api/fin/penalties/c2c/{rid}/history)
- Tests: backend/tests/test_c2c_warn.py (run with -n0, tests are order-dependent)
- Backlog: NCN board row overflow at 860px; clear ticks on tab switch; long warning texts (~7 SMS segments)
- 2026-11-19: SMS dialog 'Preview warning text' pill (GET /api/fin/penalties/c2c/{rid}/warn-preview?deadline=) shows the exact warning for that resident with an editable fix-by date; nothing is sent

## 2026-11-19 · Compliance notices move to the resident portal
- Warning SMS is now short ("open your portal… fix by <date>"); full notice (red items + fixes, doing well, $10/infraction) shows on portal Home with "I acknowledge"
- After ack: notice moves to More tab + red deadline banner on Home; after deadline NCN notice (items + total) on Home with acknowledge, then gone; NCN SMS also short
- NCN board SMS pill: red = sent & not acknowledged, green = acknowledged in last 24h, blue = otherwise (grey while loading)
- APIs: GET /api/lp/portal/resident/compliance, POST /api/lp/portal/resident/compliance/{id}/ack?kind=warning|ncn; c2c route returns sms_state
- Open question: SignWall (lock-until-signed docs) hides the notice on Home

## 2026-11-19 · NCN board Staff Review pill
- "Staff review" pill before Open resident: dropdown of all 10 pills with checkboxes (green ticked / red unticked, shows who + when); ticked pill shows green on the board and counts green for warnings and automatic NCNs (no $10)
- fin_c2c_reviews keyed by program week (Sat→Fri ET): ticks clear by themselves at Friday midnight into Saturday; untick is soft (removed_at/removed_by)
- Only users with role staff/super_admin can tick; POST /api/fin/penalties/c2c/{rid}/review {pill, checked}; c2c route returns areas[rid].review
- 2026-11-19: Paycheck pill = green unless resident is employed (fin_employed + employer) AND has no paycheck/invoice line paid in the week ending the previous Friday (Fri looks back a full week); never uses LOC. Shared helper c2c_trend.paid_prev_friday used by board, warnings/NCNs and daily snapshots
- 2026-11-19 fix: paycheck pill now counts outside-income paychecks and matches the week by pay day, invoice_week or pay_period_end; invoices match by pay_date, pay_week_override or period_end (Charisse Farris case: invoice paid Nov 19 for week ending Nov 13)
- 2026-11-19: NCN trend self-heal: c2c_trend.heal() fills any missing day of the last 30 (startup + after the 6 AM snapshot); rebuild only fills days with no snapshot. Cause of empty history: preview mirrors live nightly (live had only today). Preview rebuilt: 31 days
- 2026-11-19: Rent & PACT pill = green unless employed AND last Friday's week (weeks_detail row) rent+CM not covered (paid/pending/deferred/waived); Paycheck pill now reads the same dues week row (paycheck/invoices/logged), fallback paid_prev_friday uses invoice_week first
- 2026-11-19: LOC pill (after Rent & PACT): green unless employed AND LOC balance > 0 AND no repayment (weeks_detail loc_paid) in last Friday's week; in Staff Review, warnings/NCN (chargeable), trend snapshots (live days only)
- 2026-11-19: NCN board rows fit on one line: pill abbreviations EMP SCH PAY R&P LOC CHK CM DOC BASE NCN, PRT <age>, Rev, icon-only Open resident; full names in hover titles
- 2026-11-19 fix: Paycheck pill green if ledger week row has paycheck/invoice OR paid_prev_friday (paycheck/invoice whose pay day, invoice_week, pay_week_override or period_end falls in last Friday's week) — e.g. C. Scott Hyder invoice for work ending Nov 13 paid Nov 20
- 2026-11-19: DOC pill hover lists the waiting doc titles (compliance returns docs_waiting). Note: Campus Residents Documents tab shows uploads only; signing requests live in Document Engine grid + resident portal
- 2026-11-19: Resident Documents tab: agreements waiting to sign now listed in red above the signed (green) ones (GET /api/re/documents/signed returns waiting)

## 2026-11-20 · Ministry Work paycheck type
- Invoice flag `ministry` (InvoiceForm checkbox "Ministry Work (internal pay)"); assigning a line auto-creates paycheck source `ministry_work` (35% floor, rent+PACT ledger rows "covered by ministry", net "net pay · cash disbursed")
- Approve on a ministry invoice → status paid (method ministry), no bank/employer payment; /receive blocked
- Net pay disbursed via hand-out-cash {from_account: petty|bank} → fin_cash_register kind `ministry_payout` (only real money)
- Covered rent excluded from Landlord Payables card and rent-to-landlord (dues ministry_rent, carried through ledger_override)
- Invoice detail + PDF show Ministry breakdown; Paychecks tab chip + Petty Cash / Bank payout buttons
- Tests: backend/tests/test_fin_ministry_work_iter364.py (run -n0)

## 2026-11-20 · Access Matrix = single source of truth (platform sweep)
- Backend: card_access.grant_for() → get_current_user sets user["card_grant"] when the Access Matrix gives the person the card owning the route; require_super / require_sa / require_pmc / pillars / lesson_voice / roi / console require_sa / server require_super_admin + sanctuary, fin_admin, dupes, sms checks honour it. Partner path blocks skipped when granted. Writes still need Edit (enforce)
- Frontend: CardAccessGate provides CardLevelContext; useIsSuper() true inside a window the user holds; /admin/w/:kind tab now gated; read-only guard covers more verbs
- Sweep script: every staff/partner × held-card GET → no 403s

## 2026-06 · Communications card dates
- Creating a card now needs both a Start Date and a Resolve By date (real dates, and Resolve By can't be before Start). Start Date can't be changed later.
- The card front and the card header show Created · Start · Resolve By. Older cards use their created date as Start, and "Not set" for Resolve By.
- Resolve By can only be changed while adding a note (JSON or PDF note), and only by card members. Each change is recorded in card.resolve_history and tagged on the message (resolve_change).
- A dropdown on Resolve By lists past changes as dates only. Tested in iteration_366.

## 2026-06 · Supporters page: Staff section (PMC tier)
- Collection `site_staff` (soft delete). The 3 PMC people are seeded once (seed pmc_v1) with the headshots from the old 4 Pillars page (Will = marble photo, Heather = stone wall, Andrew = green shirt), titles from the PMC partner records, and drafted excerpts.
- Public: GET /api/site/staff, plus /api/site/staff/{id}/photo for uploaded photos. StaffSection sits at the top of /supporters.
- Desk card cap_site_staff "Website Staff" (modal site_staff, SiteStaffContent) on routes /api/site-admin/staff*: edit, reorder, show/hide, add, remove, photo upload. Tested in iteration_367.
- Photo framing per person (photo_fit cover/contain, photo_zoom, photo_y), set once by the framing pmc_v1 migration (Will 1.8×, Heather 1.12×, Andrew whole photo with blurred edges). It can be adjusted in the desk card with sliders. A new upload resets the framing.
- 2026-06: Will's original photo is the size guide (cover, as-is). Heather's and Andrew's tight crops were extended around their untouched original faces (AI filled only the surroundings, then the original pixels were pasted back) and saved at frontend/public/staff/*.jpg. The framing pmc_v3 migration uses place mode (Heather 0.97/8%, Andrew 0.84/15%) so heads match Will's.
- 2026-06 (v4): the blur is gone. Heather's and Andrew's photos were re-extended into full 4:5 card photos with their real wall carried to the edges (original faces pasted back): /staff/heather-alexander-card.jpg and /staff/andrew-mcdonald-card.jpg. All three use cover at 1×; migration pmc_v4.
- 2026-06: the staff headshots now sit inside the "Residents & Staff" category on /supporters, and the filter counts include staff. Sponsors, Donors and Supporters stay for other entries in site_supporters.

## 2026-06 · Communications "Who is to resolve"
- Each card has a resolver_id, required at creation and limited to card members. Any card member can switch it with PUT /api/sch/comm/cards/{cid}/resolver, and the new person gets a text (SMS category comm_resolver). Removing the resolver from the members clears it.
- A dropdown sits under the Resolve By date on the tile and in the card header; on mobile it gets its own full-width "To resolve" row. Tested in iteration_368.

## 2026-11 · Paychecks: reconcile without Petty Cash + "This week" filter
- POST /api/fin/paychecks/clear-cash {ids, note}: sets cash_cleared {by, at, note} and a history entry, with NO register entry. After that, hand-out-cash returns 409. UI (CashClear.jsx): a Reconciled pill next to Hand Out Cash, a checkbox on each row plus check-all, and a "Mark all checked reconciled" bar (PaychecksTab and Campus Residents > Financial).
- Residents get fin_pay_schedule (weekly default / biweekly) and fin_pay_on_week (a Saturday on-week): PATCH /api/fin/residents/{rid}/pay-schedule. Per-week skips live in fin_paycheck_skips (POST and DELETE /api/fin/residents/{rid}/skip-week; the week must be a Saturday).
- GET /fin/residents adds pay_schedule, pay_due_week and week_skip. On the roster (PayWeek.jsx), the "This week" filter has Due · not reconciled / Reconciled / Off week-skipped. Reconciled = any paycheck this week; Due = work logged (invoice or schedule), on-week and not skipped.
- FinRoster rows now wrap the actions onto a second line instead of overlapping. Tested in iteration_369.

## 2026-11 · Merge duplicate employers/vendors
- finance_engine/vendor_merge.py: GET /api/fin/vendors/duplicates groups vendors by normalized name with reference counts. POST /api/fin/vendors/merge-duplicates starts a background job (fin_vendor_merges); poll GET .../merge-duplicates/{id}. Keeper = most references → active → labor → oldest.
- The merge deep-replaces old ids in every collection except sys_*, audit and logs. Extras are archived with merged_into, the keeper is set active and becomes type labor if any copy was labor. An audit row records it (vendors_merged).
- UI: VendorDuplicates banner in Vendors with a "Merge all duplicates" button. Preview has been merged (Taco Bell, Pizza Hut, JW Masonry, Ocean Drive → employer). Production: press the button after deploying.
- 2026-11 fix: "Reconciled" in the This-week filter = a paycheck for this week OR cash_handed_at / cash_cleared.at falling inside the pay week (Eastern), even when the paycheck is for an earlier work week. Field reconciled_week on GET /fin/residents (paycheck_this_week is unchanged for the other filters).
- 2026-11: reconciled_by on GET /fin/residents lists the paychecks behind "Reconciled" with their invoice short ids. The UI shows those invoice chips next to the Reconciled pill, or a red "No invoice" chip when a reconciling paycheck has no invoice.
- 2026-11: POST /api/fin/paychecks/{pid}/receive {method: check|digital|cash}, for non-invoice-backed paychecks only. Check: bank +gross (check_deposit) and Petty −Cash in Hand. Digital: bank +amount due (gross − Cash in Hand, kind digital_payment), Petty unchanged. Cash: Petty +(gross − Cash in Hand). Sets received / received_at; the void reversal includes digital_payment. The Reconciled pill opens a panel with Check / Zelle-Cash App / Cash / Old portal; invoice-backed paychecks only get Old portal. A different amount → Ledger Correction first (the 35% rule re-splits).
- 2026-11: the "This week" filter now treats Employed residents as expected even before an invoice or schedule is logged (Demell Pipkin case).

## 2026-11 · 2-week checks (split an invoice line across 2 pay weeks)
- finance_engine/two_weeks.py: POST /api/fin/invoice-lines/{lid}/split-two-weeks halves the line. The original becomes "week 1 of 2" (covers_week = invoice pay week − 7) and a new "week 2 of 2" line gets covers_week = the invoice pay week. The old paycheck is voided with its ledger reversed; sync then logs two half-paychecks (default split/35% rule, invoice_week per half). If cash had already moved on the original, both halves get cash_cleared ("Cash handled on the original 2-week paycheck"). Audit row: invoice_line_split_two_weeks.
- covers_week is honored through lines_for (pay_week_override per line) and dues._paid.
- UI: a "Covers 2 weeks" checkbox per resident on the Labor Invoice form (two_weeks on HoursIn), a "Split into 2 weeks" button on invoice-backed paycheck rows, and a "Half of a 2-week check" chip. Curl-tested on TEST_ data (cleaned up).

## 2026-11 · Ledger-gap Fix (per resident/week) — replaces the cancelled one-time clean-up
- POST /api/fin/ledger-diff/fix {resident_id, week, confirm}. A preview (temporary decision, then removed) returns the gap plus before/after rent_behind, cm_behind and line_of_credit. Confirm inserts the "leave" decision (note "Ledger value accepted as correct · old-portal gap cleared") and runs weeks_for(sync=True). UI: a Fix button in the week card's ledger note (flow/GapFix.jsx). The auto-run gap_accept.py was removed and the preview decisions it made were undone.

## 2026-11 · Invoice payment method
- PATCH /fin/invoices/{id}/pay accepts method cash|check|ach|other (default check). POST /receive allows cash|check|ach|other(|wire legacy). Stored on payments[].method and inv.paid_method; the ledger row description says "· Method".
- cash_ledger.on_invoice_payment: cash → Petty Cash (+ receivable / − payable, kind invoice_cash_payment); otherwise receivable → bank (employer_payment) as before. Reverse/remove handles invoice_cash_payment, and the bank and spend reports label it.

## 2026-06 Fix
- Register "Remove — Correction" now works for payments on already-voided invoices (bank + Petty Cash): only the register line is cleared, invoice stays voided, payment marked reversed (`register_remove.py`).
- Log Paycheck "How the resident paid us" now has a 3rd field "Kept in resident's account" (received.kept): Bank + Petty Cash + Kept = gross; kept never posts; kept covers Cash in Hand first, reducing Petty Cash payout (`paychecks.py _received`, `cash_ledger.py on_paycheck_verified`, `PaycheckForm.jsx`).
- Financial Admin board (Nov 2026): PACT counted by the Friday the money was received (Sat→Fri midnight ET, per payment); 2-week checks count both PACT Fees in the received week; board starts Fri Nov 13 2026 (she started Nov 7); new "Total admin waiting" tile + list = admin pay waiting on unpaid employer invoices across all weeks (work from Nov 7 on). Weeks settled or covered by a 2-week check are not listed as "didn't pay". Files: `fin_admin_collect.py` (new), `fin_admin.py board()`, `FinAdminContent.jsx`. Stale test: backend/tests/test_fin_admin_iter337.py expects 12 weeks / pact<=125.
- Fix (Nov 2026): Financial Admin counts ONLY PACT actually collected = paycheck split.case_management linked to each paid invoice line (by source_info.line_id, else invoice+resident); ledger rule only as fallback when no paycheck. Cash in Hand/Rent/LOC never count. Board + money start Fri Nov 6 2026 (START/FIRST in fin_admin_collect.py).
- Cash payment rule: Cash in Hand + tithe allowed up to received.kept (paychecks.py submit_paycheck).
- TEA Stipend (Nov 2026): button "TEA Stipend" (fin-inv-new-stipend, super admin) on Invoicing → TeaStipendForm (resident, week ending Friday, amount, live waterfall preview GET /api/fin/tea-stipend/preview). POST /api/fin/tea-stipend creates invoice (kind tea_stipend, stipend+ministry True, vendor "The Exchange Alliance (TEA)" tea_internal, status paid, no money in), line + verified ministry_work paycheck (stipend True, split from waterfall.allocate incl LOC) + ledger rows "TEA Stipend · Rent/PACT covered by TEA". Cash in Hand paid later via Hand Out Cash (bank or petty → ministry_payout). Excluded from admin board (fin_admin_collect), invoice_truth; landlord payables excluded via ministry.
- Admin board: employer invoices count only if paid on/after 2026-11-13 (INV_START); cash collected (self-logged/cash paychecks) counts from 2026-11-06 (START).
- Admin board: employer invoices CREATED before 2026-11-13 never count (earned or waiting), even if paid later (fin_admin_collect.py).
- Financial Admin Hand Out Cash (Nov 2026): "Cash to hand out · Petty Cash" panel on her board (FinAdminCashDue.jsx, GET /api/fin/fin-admin/cash-due, POST /api/fin/fin-admin/hand-out/{pid} forces Petty Cash). Needs EDIT on cap_fin_20 in Access Matrix (or super admin). Shared logic paychecks.hand_out(); /fin/paychecks/{pid}/hand-out-cash stays super-admin only.
- TEA Stipend update: staff enter the split themselves (empty boxes: PACT, Rent, LOC, Savings, Cash in Hand; must equal amount) and pick Petty Cash or Bank on the form; Cash in Hand is paid out at creation via paychecks.hand_out().
- Financial Admin board: active residents only (board, totals, cash list). Cash-to-hand-out list only paychecks whose invoice (or self-logged paycheck) was created on/after Nov 13 and work ending on/after Nov 6.
- Bills board debt balances (Nov 2026): Balance column (BalanceCell, DebtBalance.jsx) + Total debt pill; per-creditor record in fin_debt_balances (key=normalized vendor_name; balance, as_of, apr, per_diem, history). GET/PUT /api/fin/recurring/debt, DELETE soft-archives. finance.settle_bill → debt_balances.on_bill_paid: interest (per diem or APR*bal/365 × days since as_of) first, rest principal; idempotent per bill.
- People board sync (Nov 2026): people_sync.sync_partner_logins creates a par_partners record (type org_ambassador, login_user_id) for any users.role=="partner" login without one; runs at startup + after console create/edit user. No new login/cards created. New logins start with no cards (cards_pending) — owner chose not to reset existing people.
- Paycheck Intake (employment overview) board: "Memo · SMS" pill per resident row (MemoSmsPill.jsx) posts to the resident Memo Board via POST /api/re/memos with optional text (compose-info decides if texting is available).
- Transportation card (Nov 2026, cap_sch_06, window sch_transport): sch_engine/transport.py. Runs from sch_events work shifts (am = by start, pm = by end, ET). Stops = job address (event.location or resident fin_employer -> fin_vendors.address). Van base dropdown (2 DEPOTS). Optimize = Google Routes API computeRoutes optimizeWaypointOrder per 90-min wave; geocode cache sch_transport_geocache; runs state sch_transport_runs (depot, excluded "event:resident", route). Roster sch_transport_coordinators (PMC only, staff/partner/resident). Portal /api/sch/portal/transport (view, join w/ 4h cutoff -> 409 + coordinators, override-request SMS). Resident portal tile "Van route". Key GOOGLE_MAPS_API_KEY (backend, also served to browser via /api/sch/transport/maps-key).
- Transportation add-ons (Nov 2026): inline "Type the job address" on manifest for stops without a mapped address -> POST /api/sch/transport/employer-address saves to the resident employer (fin_vendors.address). Texts via existing 15-min sms-rules cron -> transport.tick(): 5:00 AM ET manifest + Google link to on-duty coordinators; 7:00 PM ET rider heads-up for tomorrow (stop N of M, address, time). Once per day via sch_transport_sends. PMC manual send: POST /api/sch/transport/{day}/texts/{driver|riders}. Portal shows Google map per run (maps_key in portal payload); resident on the roster that day sees rider names.
- Per-person action checkboxes (Nov 2026): new STAFF_PERMS keys (resident_engine/access.py) shown under their card in Access Matrix (card_access.STAFF_ACTION_HOME): start_checkin_session, review_checkins (weekly_checkins.py), hand_out_cash, paycheck_corrections, paycheck_take_down (paychecks.py), tea_stipend, reverse_vendor_check, transport_roster, transport_texts, sch_pmc_cards (comm.is_pmc). Gates use has(user,key) (super admin always yes). One-time grant (people_sync.grant_new_actions, sys_migrations actions_nov2026) kept check-in start/review for staff who had it. Owner wants individual (not role-blanket) permissions.

## 2026-11-25
- Total Debt is clickable: lists every saved balance, flags ones with no visible bill ("not in this list"), soft Remove. Prod RCA: 3 stale old-name balances (Best Egg, Upstart, Discover = $59,714.27), which the owner is removing by hand.
- Bill/recurring-bill rename moves the saved debt balance to the new name (debt_balances.rename_balance).
- Communications: super_admin sees every card and can do everything on it (list, open, edit, archive, calendar details) without being added as a member. Unread count covers all cards for super admins.
- Owner chose NOT to move the 9 archived landlord invoices.
- 2026-11-26: Public /impact page has a new "Campus Wide Good Samaritan Feast" visual story (legacy/pages/FeastStory.jsx + feastStory.js): 33 photos from the owner's Drive folder in label order (HEIC converted to webp, stored in frontend/public/impact/feast/01-33.webp), 5 chapters with AI-written captions, full-screen viewer with prev/next.
- 2026-11-27: "Date of birth, SSN & ID photo" per-person checkbox (view_ssn_dob, staff + partners, under Campus Resident card in Access Matrix). Without it: DOB year only (••/••/1985) everywhere (resident list/get, intake, profile details, contacts export, doc replace); no SSN/ID. With it: tap Show (30s) for DOB/SSN; every reveal + every ID-photo open logged in sys_console_audit (resident_dob/resident_ssn/resident_id_photo), history on the profile. Portal-uploaded photo ID shown on profile (View ID pop-up; HEIC converted to JPEG). 3 PMC leads auto-ticked (migration ssn_dob_nov2026). Open: vendor portal still shows worker DOB to contract vendors.
- 2026-11-27: Paycheck board pay timing per resident (fin_pay_timing this_week|next_week; finance_engine/pay_timing.py). Rows show only invoices whose ledger pay week (selflog_undo.pay_week) is the viewed week; next_invoices for next-week residents; wrong_week pill + Move (invoice-week override). Blocks: manual paycheck (current/future week) and paycheck-from-invoice on the wrong week; new invoices get pay_week_override automatically when all residents share a timing. Open: entry points without for_week for last-week periods are not blocked; mixed-timing invoices get no override/warning; wrong_week only checks invoices created in the viewed week.
- 2026-11-28: Scheduler · Smart Dispatch card (cap_sch_07, sch_engine/dispatch.py, windows/SmartDispatchContent.jsx + sch/dispatch/*). PDF drop (pypdf) or dictation (whisper-1, owner's OPENAI_API_KEY) → gpt-5.4 classify → confirm type → clean/structure + proposed events & staff-only note cards → staging (2 columns, edit/delete/add) → Approve: audit PDF saved first (reportlab, object storage sch_dispatch/), events via /api/sch/events create (type 'meeting', texts people), cards into sch_comm_cards (dispatch_id, staff_only, about_resident). Failed events can be retried (status partial); approve locked against double-click. Resident Leaders: always see Communications (cap_sch_05 view) and appear in comm people pickers. Open: event conflict warnings auto-accepted (confirm_warnings=True).
- 2026-11-28: Smart Dispatch note cards are living drafts (sch_engine/comm_notes.py, comm/NoteDraft.jsx): any member edits the note, adds/edits entries (who/when/edited by); "Generate PDF" locks the card (finalized_at) and stores sch_comm_notes/{id}.pdf; locked cards refuse note/entry/card edits.
- 2026-11-28: Smart Dispatch: one note card per topic (prompt rule + second AI consolidation pass _consolidate in dispatch.py before staging).
- 2026-11-28: Desk cards: POP/FULL buttons removed (CapabilityRoadmap CapabilityTile); a single click (or Enter) on the card opens its popup; right-click still edits.
- 2026-11-28: Scheduler Calendar: my own schedule always on at open (staff_ids [me]); sidebar 'Meetings this month/week/day' summary (sch/MeetingSummary.jsx) with total + people list with counts, multi-select filters the calendar. Counts every active/completed event in range (incl. work shifts).
- 2026-11-28: Meeting summary counts only meeting types (case_management, house_meeting, life_skills, program_milestone, meeting, intake_interview, volunteer_orientation). PMCs (is_pmc / 'PMC' checkbox sch_pmc_cards) see, open, edit, add entries to and finalize EVERY Smart Dispatch note card (comm.card_scope/can_open); plain project cards stay members-only.
- 2026-11-28: PIN system: only Super Admins + PMCs assign PINs (/accounts/login-pin, login_pin.can_assign); blank PIN = random 6 digits; PIN stored hashed + encrypted (pin_enc) and texted to the person (sms_engine, redacted in log); View PIN button (GET /accounts/pin/{kind}/{id}, audited 'pin_viewed'); users see their own PIN read-only (/auth/pin/status), only PMCs change their own (/auth/pin/set); forgot-PIN code flow + partner invite set-pin blocked for non-PMCs. Old PINs keep working, show 'Set before · not viewable'. The old 'set_login_pin' checkbox no longer grants PIN assignment.
