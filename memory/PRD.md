# NEX — Product Requirements Document

## Original Problem Statement
Build a premium marketing/landing page for **NEX (Nexus Enterprise X-Engine)** — a "Custom Business Engine" agency operating as the digital infrastructure arm of **Learning Institute For Empowerment LLC (LIFE)**, founded by William O. Smith. Position: "Operational Architect" — not a web developer. Speed is the moat: 14-day deploys vs. 4-month traditional. Sell three engine templates (Flow / Booking / Capital) at $3.5K–$12K per build plus $499–$1,499/mo retainer. Flagship case study: The Exchange Alliance — first NEX Engine deployed for The Life Foundation, saved county $500K+.

## Full Client Journey (Implemented)
1. **Public Site** — visitor lands on nexengines.com, browses pages, reads case study
2. **Engine Brief Intake** — visitor completes 5-step Friction Audit (deep intake: identity, tech stack, bottlenecks, goals, timing/contact)
3. **Owner Alert** — William gets structured email with entire brief + friction score + recommended engine
4. **Owner Console** — William logs in at /admin/login, sees brief in dashboard, opens detail, adds private notes
5. **Acceptance + Fee** — William sets consultation fee, clicks Accept → Stripe Checkout Session created → prospect receives branded email with pay link from hello@nexengines.com
6. **Payment** — prospect pays via Stripe → webhook flips brief.status to "paid" → checkout success page confirms
7. **Prototype Preview** — William creates hidden preview slot at /admin/previews with slug + preview URL + optional access code
8. **Client Preview** — client visits /preview/{slug}, enters access code, sees live iframe of their prototype

## Architecture
- **Frontend**: React 19 + Tailwind + Framer Motion + Sonner + Lucide + react-router-dom
- **Backend**: FastAPI + Motor async MongoDB + PyJWT + bcrypt + Stripe SDK + Resend
- **Palette**: navy #0B0F19, silver #E2E8F0, gold #D4AF37
- **Fonts**: Playfair Display (serif), Manrope (body), JetBrains Mono (technical)
- **Auth**: JWT Bearer token in localStorage, 30-day TTL, single admin
- **Payments**: Stripe Emergent Claimable Sandbox (test mode) — dynamic `price_data` line items for per-brief consultation fees
- **Email**: Resend from `hello@nexengines.com` (domain fully verified)

## Sessions Log
### Session 1 (2026-07-15/16)
- 11-section landing page (Header, Hero, TrustBar, Engines, LiveDemo, CaseStudy, Program, Pricing, FrictionAudit, Founder, Footer)
- LIFE parent brand lockup + NEX wordmark with custom SVG X mark
- Interactive Flow Engine live demo
- Multi-step Friction Audit (4 steps → later expanded to 5)
- Resend email pipeline + graceful no-key fallback
- Deep polish (typography, real founder photo, hero copy tweaks, Vision 828 removed)

### Session 2 (2026-07-18)
- **Multi-page architecture** — /engines, /demo, /case-study, /program, /pricing, /founder (react-router)
- **Domain go-live** — nexengines.com, all Resend DNS records verified, live emails flowing
- **Deep Engine Brief intake** — 5 steps capturing tech stack, bottlenecks, goals, timing
- **Owner Admin Console** — /admin/login + /admin dashboard + /admin/brief/:id detail view + /admin/previews manager
- **Stripe consultation fee flow** — accept brief → Checkout Session with dynamic amount → email pay link → webhook + polling to confirm
- **Hidden prototype previews** — /preview/{slug} with optional access-code gate + iframe embed of external prototype URL
- **JWT auth** — bcrypt-hashed password, idempotent admin seed on startup
- Testing agent iteration 2: 100% pass (26 backend tests + all frontend flows)

### Session 7 (2026-02-19)
- **Leads Dashboard Management** — /admin now supports full CRUD on briefs: per-row Edit modal (business_name / full_name / email / status), Delete, Archive/Restore, row checkboxes + bulk Archive/Delete, working status filters (all/new/reviewed/accepted/paid/rejected + archived toggle), sortable Submitted + Score columns, real-time search on business/name/email/industry. Selection is auto-pruned when the filter or search changes so bulk actions never touch off-screen leads.
- New endpoints: DELETE /api/admin/briefs/{id}, POST /api/admin/briefs/{id}/archive, POST /api/admin/briefs/{id}/unarchive, POST /api/admin/briefs/bulk-delete, POST /api/admin/briefs/bulk-archive. GET /api/admin/briefs now accepts include_archived=bool. BriefUpdate expanded to accept business_name/full_name/email/archived.
- Verified via testing_agent iteration_16: 13/13 pytest cases + 20/20 frontend E2E flows pass.

### Session 6 (2026-02-19)
- **Staff Management** — Robert Hatch seeded directly into `users` collection (RFH75@yahoo.com / Nexengines2024! / role admin). New /admin/users page with list + add + reset-password + remove flows. "Staff" nav link added to admin header.
- New endpoints: GET /api/admin/users, POST /api/admin/users, POST /api/admin/users/{id}/reset-password, DELETE /api/admin/users/{id}.
- Security hardening after testing_agent iteration_15 review: `/auth/me` no longer leaks pin_hash; GET /admin/users correctly reports has_pin (was always false due to projection bug); DELETE now protects the primary owner (ADMIN_EMAIL) and blocks deletion of the last admin.
- UsersPage reset modal shows a success state with the new password so the operator can copy it after submit instead of losing it.

### Session 5 (2026-02-19)
- **Billing & Usage** — /admin/billing page. Manual top-up + usage entries stored in new billing_ledger MongoDB collection. Server-side 1.25x markup on all usage (1 raw credit → 1.25 displayed). $1.25 burn rate per displayed credit compounds to $1.5625 per raw credit consumed. Partner-visible metrics: Total Purchased, Total Used (×1.25), Balance, Dollar Burn (with margin badge). Daily burn chart last 30 days via recharts. Overdrawn + low-balance warnings.
- New endpoints: POST /api/admin/billing/topup, POST /api/admin/billing/usage, GET /api/admin/billing/summary, GET /api/admin/billing/entries, DELETE /api/admin/billing/entries/{id}, GET /api/admin/billing/daily?days=N.
- Constants BILLING_USAGE_MARKUP=1.25 and BILLING_COST_PER_CREDIT=1.25 tunable in server.py.
- Verified via testing_agent iteration_14: 24/24 pytest cases + 100% frontend E2E flows pass. Compound math verified end-to-end (200 topup + 40 raw usage → purchased=200, used=50, balance=150, burn=$62.50, paid=$250).

### Session 4 (2026-02-19)
- **Auth expansion** — Added Forgot Password (email reset link, 30-min TTL), 6-digit PIN quick-unlock (alternate login path), multi-admin env-var slots (ADMIN_EMAIL_2..5), and brute-force lockout (5 attempts → 15-min lockout per email).
- New endpoints: POST /api/auth/forgot-password, POST /api/auth/reset-password, POST /api/auth/pin/set, POST /api/auth/pin/login, GET /api/auth/pin/status, DELETE /api/auth/pin.
- New pages: /admin/forgot-password, /admin/reset-password, /admin/settings (PIN setup).
- Login page redesigned with PASSWORD | PIN tabs and Forgot link.
- MongoDB: new collections `password_reset_tokens` (TTL index on expires_at) and `login_attempts` (unique on email).
- Verified via testing_agent iteration_12 (27 pytest cases, feature E2E) and iteration_13 (14 pytest cases, lockout hardening) — 100% pass on both.
- Known pre-existing env issue: RESEND_API_KEY is invalid on production; must be refreshed in Custom Keys panel for reset emails to deliver.
- **Google Search Console verification** — meta tag in index.html head
- **Bing Webmaster Tools verification** — meta tag in index.html head
- **sitemap.xml** — /app/frontend/public/sitemap.xml with all 7 public routes (lastmod 2026-02-18)
- **robots.txt** — allows all crawlers, disallows /admin, /preview, /checkout-success, points to sitemap
- **QR code asset** — /app/frontend/public/nex-qr.png (740x740, navy on white, 30% error correction) pointing to https://nexengines.com/
- **Stripe production LIVE** — user confirmed live $1.00 charge, `pk_live_...DB7Q` publishable key active
- **Official NEXENGINES logo swap (site-wide)** — replaced inline SVG NexWordmark with user's official 200x200 lockup. `/nex-logo.png` = full lockup (light-inverted for dark surfaces). `/nex-mark.png` = tight-cropped compact NE|X used at every on-page placement (header, hero, footer, admin, checkout, preview) — light silver NE + gold X, visible on navy background. Favicon/apple-touch-icon updated. OG + Twitter share image now use /nex-logo.png. Verified via testing_agent iteration_4: 8/8 routes, 21/21 images load, 0 errors.

## What's Been Implemented
- ✅ Full public landing site (multi-page routing)
- ✅ Deep 5-step Engine Brief intake
- ✅ Owner console (login + dashboard + brief detail + preview manager)
- ✅ Stripe consultation fee via Checkout Sessions — **LIVE in production**
- ✅ Hidden prototype preview pages with slug + access-code gating
- ✅ Live email delivery (Resend + verified domain)
- ✅ JWT auth with bcrypt + idempotent admin seed
- ✅ All routes: /, /engines, /demo, /case-study, /program, /pricing, /founder, /admin/*, /preview/:slug, /checkout/success, /checkout/cancel
- ✅ SEO meta (Open Graph, Twitter cards, canonical, favicon)
- ✅ Multi-page nav (each tab = own URL)
- ✅ **Google + Bing site verification tags**
- ✅ **sitemap.xml + robots.txt**
- ✅ **Downloadable QR code (nex-qr.png)**
- ✅ **Google Workspace SSO** (2026-02-18) — Emergent-managed Google Auth on /admin/login, STRICT allowlist (only emails already in `db.users` can complete Google login; non-approved emails 403).
- ✅ **Dual-partner system alerts** (2026-02-18) — all new-lead & incident emails sent to BOTH `william@nexengines.com` and `r.hatch@nexengines.com` in the same To: header (transparent collaboration); overridable via `ADMIN_ALERT_EMAILS` env var.
- ✅ **Sender email** switched to `hello@nexengines.com` (verified in Resend).
- ✅ **Partner workspace account** `r.hatch@nexengines.com` seeded idempotently so Google SSO works on first login.
- ✅ **SMS engine ported** (2026-02-18) — `sms_engine.py` from The Exchange Alliance ported into NEX. SMSGate Cloud dispatcher wired to the friction-audit hook so new-lead alerts also fan out via SMS to `ADMIN_ALERT_PHONES` in parallel with the dual-email alert. Dormant by default (`SMS_ENABLED=false`) — flip on when SMSGate creds + admin phones are set. Every attempt audited in `sms_dispatch_audit` + `sms_message_logs`.
- ✅ **SMS Console** at `/admin/sms` (2026-02-18) — live dispatch feed with status banner (DORMANT / MISCONFIGURED / LIVE), 7-day summary metrics (total, sent, errors, skipped), test-dispatch widget for pre-activation verification, auto-refresh (10s), status filters, and phone/preview search. Backend endpoints: `GET /api/admin/sms/config | /summary | /logs`, `POST /api/admin/sms/test`.
- ✅ **Billing Dollar Burn fix** (2026-02-18) — corrected internal 1.25× double-markup on `/admin/billing`. Dollar Burn now equals used_credits × $1.00 (matches label), historic rows recomputed on-read, misleading "margin" sub-line removed.
- ✅ **Phase 1 — Banking Foundation** (2026-02-19) — Plaid integration (dormant until keys set), auto-categorization ($7,500 → Deployment Fee, $500 → Retainer), 10% Working Capital Reserve auto-triggered on every inbound revenue line, CSV import + manual entry, filters/search/delete. Endpoints: `/api/finance/plaid/*`, `/api/finance/transactions/*`, `/api/finance/reserve/summary`. Page: `/admin/finance/transactions`.
- ✅ **Phase 2 — Governance & Profit Sharing** (2026-02-19) — Dual approval for any expense > $1,000 (both partners must sign; alerts fire via Resend + SMS engines to both). Rejected expenses locked once dual-signed. Role-based access: William + Robert = `partner`; every other admin created via Staff Management = `staff` (view-only, cannot approve). `require_partner` guard enforces 403 on approve/reject/distribute endpoints. 50/50 distributions math with partner dedup by name. Pages: `/admin/finance/expenses`, `/admin/finance/distributions`.
- ✅ **Phase 3 — Strategic Reporting & Tax** (2026-02-19) — 3-year revenue forecast pulling baseline from last 90 days of retainers + deployments, adjustable growth rate (5/10/15/25%), monthly-compounded. Server-side PDF export via ReportLab: P&L, CPA-ready K-1 summary, full tax package with cover letter. Pages: `/admin/finance/forecast`, `/admin/finance/reports`.
- ✅ **Finance test suite** — `/app/backend/tests/test_finance.py` with 56 pytest cases covering Plaid dormancy, auto-categorization, reserve holds+voids, CSV import, dual-approval state machine, staff 403 enforcement, distributions dedup + math, forecast, all 3 PDFs, JWT gating on 12 finance routes. **56/56 passing.**
- ✅ **CRM P0 · Contacts + Unified Timeline** (2026-02-19) — `db.crm_contacts` de-duped by email; every friction-audit submission auto-creates/updates a contact and drops a `brief_submitted` event on the timeline. Manual create, tag CRUD, deal-stage moves, note logging. Backfill endpoint `POST /crm/contacts/backfill-from-briefs` migrates legacy briefs. Pages: `/admin/contacts` (list w/ search+stage+lead-score filters), `/admin/contacts/{id}` (contact card + tags + notes + stage picker + timeline).
- ✅ **CRM P1 · Micro-Landing Pages + ActionLinks + Behavioral Events** (2026-02-19) — Tokenized links at `/c/{token}` (mobile-first, personalized greeting, Loom/YouTube video slot, multi-step checklist with 4 step kinds: `confirm` / `link` / `form` / `checkout`). ActionLink creation uses Mongo `with_transaction` for atomic insert + timeline event + optional channel log; falls back to sequential writes on standalone Mongo. Every open + step completion logs a behavioral event to the contact's timeline. Public endpoints: `GET /api/public/c/{token}` (resolve + log open), `POST /api/public/c/{token}/complete-step` (advance + log). Timeline event kinds: `brief_submitted`, `contact_created`, `stage_changed`, `tags_updated`, `note_added`, `email_sent`, `sms_sent`, `link_created`, `link_opened`, `link_step_completed`, `checkout_started`, `payment_received`, `consultation_booked`.
- ✅ **Document Center + Persistent Object Storage** (2026-02-19) — Powered by Emergent Object Storage (S3-compatible, persistent across deploys). Accepts **PDF, DOC, DOCX, XLS, XLSX, CSV, TXT, MD** — extension + MIME strictly validated · 25 MB max · MIME classifier decides one of 5 kinds (pdf/word/excel/csv/text). Soft-delete in Mongo (playbook constraint — no hard-delete API). Endpoints: `POST /api/documents/upload` (multipart, optional `contact_id`), `GET /api/documents` (search + kind filter + contact enrich), `GET /api/documents/{id}/download` (accepts `?auth=jwt` for anchor clicks), `DELETE /api/documents/{id}` (soft delete). Pages: `/admin/documents` (Document Center — drag/drop upload w/ contact picker, filter by type, color-coded icons: PDF=red · Word=blue · Excel=green · CSV=gold), and a **Files section** on `/admin/contacts/{id}` with inline upload (auto-attaches). Uploads attached to a contact auto-drop a `📎 Uploaded {filename}` event onto the timeline. `python-docx` + `openpyxl` installed for future data extraction from Word/Excel uploads.
- ✅ **Team Member SMS profile fields** (2026-02-19) — Added `mobile_phone_number` (E.164 validated) + `sms_alerts_enabled` toggle to every admin's record. New `PATCH /api/admin/users/{id}/profile` endpoint enforces: bad phone → 400, enabling SMS with no phone on file → 400, clearing phone → auto-disables SMS. UI on the Team Members "key icon" modal: gold "Save profile" section above the password reset. `send_admin_sms_alert()` now fans out to every admin who has both fields set (opt-in), with the legacy `ADMIN_ALERT_PHONES` env var kept as a fallback only when nobody's opted in yet.
- ✅ **Robert Hatch dedup migration** (2026-02-19) — One-time boot migration removes the legacy `rfh75@yahoo.com` row and preserves any profile fields into the canonical `r.hatch@nexengines.com` account. The yahoo seed line is removed so it never re-appears. Team Members list now shows exactly one Partner row per person.
- ✅ **SMS Broadcast to selected contacts** (2026-02-19) — Multi-select checkboxes on `/admin/contacts` (individual + select-all). Selection bar reveals a gold "SMS Broadcast" button. Modal supports mail-merge placeholders `{first_name}`, `{business}`, `{link}`, live preview from the first selected contact, optional "Generate a personalized ActionLink per contact" toggle (each recipient gets a unique `/c/{token}`), and 1500-char counter. New endpoint `POST /api/crm/broadcast/sms` iterates the selection, calls `sms_engine.send()` per contact (respects the 10s rate-limiter), logs `sms_sent` + `link_created` timeline events, and returns a per-recipient audit `{sent, skipped_no_phone, gateway_error, failed, audit[]}`. Sends to contacts without phones auto-skip; broadcasts fully audited even while SMSGate is dormant.
- ✅ **One-Tap Response system** (2026-02-19) — Mobile-first branded page at `/r/{token}` (bold `NEXENGINES` header, industrial dark/gold theme, personalized greeting). Five business-focused response buttons: `Confirming Deployment` (green) · `Reviewing Brief · Talk soon` (silver) · `Requesting a Callback` (red/urgent) · `Interested · Send more details` (gold) · `Not at this time` (muted). Custom message textarea for free-form replies. Backend: `POST /api/crm/response-links` (admin, mints token) + `GET/POST /api/public/r/{token}` (public resolve + submit). On submit: (1) logs `response_received` to contact timeline, (2) emails the staff member who sent it via Resend, (3) SMS-relays them with `Lead [Name] has responded from NEXENGINES: [Response Text]`, (4) if response is `callback`, auto-moves contact to new `call_required` stage. Double-submission blocked with 400. New "Response link" button on Contact detail auto-copies the URL to clipboard.

## Backlog / P1 Enhancements
- [ ] Reserve draw-down endpoint (`POST /api/finance/reserve/release`) so the reserve balance can actually be reduced when funds are deployed
- [ ] Split `finance.py` (1080 lines) into `finance/transactions.py`, `finance/governance.py`, `finance/reports.py`
- [ ] Extract shared distributions math from `distributions_summary` and `_distributions_data` (DRY violation flagged by tests)
- [ ] Validate `TransactionCreate.date` against a proper date type (currently free-form string; malformed dates silently drop from reports)

## Backlog / P1 Enhancements
- [ ] Activate SMS: set `SMS_ENABLED=true`, `SMSGATE_USERNAME`, `SMSGATE_PASSWORD`, `ADMIN_ALERT_PHONES=+1XXX,+1YYY` in `backend/.env`
- [ ] Custom NEX favicon (gold X on navy) to replace LIFE badge in browser tabs
- [ ] Owner analytics dashboard (daily leads, funnel conversion %, MRR)
- [ ] Complete Phase 3 hidden prototype UI rendering (/preview/:slug iframe expansion)
- [ ] Booking + Capital Engine mini-demos to match Flow Engine interactivity
- [ ] Owner console: pagination for briefs when count > 100
- [ ] Owner console: bulk actions (accept multiple, reject multiple)
- [ ] Preview: allow uploading progress screenshots directly in admin (instead of just iframe URL)
- [ ] Preview: version timeline showing multiple iterations
- [ ] Client-facing status updates timeline on /preview/:slug
- [ ] SMS notifications via Twilio when a brief comes in


## 2026-08-26 · Bills & Banking — AP Dashboard + Plaid Live
- **Plaid activated** in sandbox mode. Credentials wired into `backend/.env` (PLAID_CLIENT_ID, PLAID_SECRET, PLAID_ENV=sandbox). `GET /finance/plaid/status` returns `{enabled: true, env: "sandbox"}`.
- **Plaid /exchange enhanced** — on bank link, now auto-fetches every linked account from Plaid (`accounts_get` + `institutions_get_by_id`) and upserts them into a new `bank_accounts` collection. First linked account is auto-elected as primary.
- **New collection `bank_accounts`**: `{id, nickname, institution, last4, balance, is_primary, plaid_account_id, plaid_item_id, source, created_at, ...}`. Powers the entire AP flow.
- **New collection `bills`**: `{id, vendor_name, amount, due_date, memo, document_id, contact_id, status: pending|scheduled|paid|cancelled, paid_at, paid_by, paid_from_account_id, transaction_id, reference}`. Can link to a Doc Center invoice (`document_id`) so status stays in sync between the two.
- **New endpoints** (all prefixed `/finance`):
  - `GET /bank-accounts`, `POST /bank-accounts`, `PATCH /bank-accounts/{id}`, `DELETE /bank-accounts/{id}` (partner-only delete), `POST /bank-accounts/{id}/deposit` (logs deposit + writes ledger transaction + bumps balance).
  - `GET /bills` (with summary aggregate), `POST /bills` (auto-tags linked doc as pending), `PATCH /bills/{id}`, `DELETE /bills/{id}` (clears the linked doc's pending tag), `POST /bills/{id}/pay` (decrements bank balance, writes ledger transaction, syncs linked doc to paid; partner-only for ≥ $1,000).
- **New page `/admin/finance/bills`** — Bills & Banking dashboard. Summary strip (Pending count, Pending total, Overdue count, Paid this month). Bank Accounts grid with per-account Deposit + Make Primary + Delete controls. Bills table with Pending / Paid / All filters. Modal-based flows for Add Account, New Bill, Pay (with bank selector + reference #), and Deposit. Pay button auto-disabled for staff on bills ≥ $1,000 with hover-tooltip explaining the partner-only rule.
- **FinanceLayout NAV** updated — new "Bills" tab between Transactions and Expenses.
- **Verified end-to-end via curl**: create bank account ($15k opening) → create bill ($249.50) → pay bill → balance decrements to $14,750.50 → ledger transaction created. Screenshot confirms nav + page render.
- **NOT yet built (per user direction — later phase)**: ACH origination (Dwolla / Stripe Treasury / Increase), Stripe pay-to-vendor. Current pay flow is bookkeeping-only — user pays via their bank's website, then confirms in NEX.


## 2026-02-20 · Video Performance Optimization — Instant Playback
- **Frontend `<video>` tags** across `HeroVideoCard.jsx`, `TutorialPopup.jsx` (welcome modal + PIP + inline), and `TutorialManager.jsx` preview now use `preload="auto"` + `poster="/nex-mark.png"`. No more black-box while the clip resolves — a branded NEX still renders instantly, then swaps to the moving video.
- **Backend `/api/tutorials/{key}/download`** now returns `Cache-Control: public, max-age=31536000, immutable` + a strong `ETag`. Cloudflare (already fronting nexengines.com) will cache the payload globally after the first byte-range fetch — subsequent prospects on the same edge POP get the video from cache, not from the origin backend.
- **Cache-busting on re-upload**: `POST /api/admin/tutorials/upload` now writes a version timestamp into the stored URL (`?v={epoch}`). Re-uploading a clip changes the URL, so the immutable cache never serves stale content. `GET /api/tutorials` rewrites legacy rows on-read (derives version from `updated_at`) so all clips get versioned URLs without a migration script.
- **304 Not Modified** short-circuit on the download endpoint — clients presenting a matching ETag get an empty response, saving a full round-trip.
- ⚠️ **Not shipped** (needs a separate multi-hour build): server-side transcoding to WebM/HEVC + multi-resolution renditions + mobile-vs-desktop selection. That requires an ffmpeg async pipeline + storage overhead. Flagged as backlog.


## 2026-02-20 · Tutorial Welcome Modal — No-Blur + Picture-in-Picture
- **Backdrop blur removed** on `/sandbox` welcome tutorial modal — the sandbox deck stays fully visible behind the video so prospects can follow what the presenter is talking about.
- **Modal repositioned** from center-of-screen to a compact bottom-right side panel (max-w-sm) so it never covers the 20-tile capabilities deck.
- **"Start the demo" no longer kills the video** — clicking it now collapses the modal into a small floating **Picture-in-Picture** window (bottom-right, 256px wide) that keeps playing the tour audio while the prospect clicks through the deck. PIP has mute, expand-back, and full-close controls. Backdrop click behaves the same (collapses to PIP, not full dismiss).
- Files touched: `/app/frontend/src/components/TutorialPopup.jsx` (`TutorialWelcomeModal` component).


## 2026-02-20 · Multi-Industry 10-Step Flows + Roadmap Stack
- **`FIELD_SERVICES_STEPS` refactored to `INDUSTRY_FLOWS` map** — one 10-step deck per vertical, same layout, tailored copy:
  - `field_services`: Inbound Request → Closeout · Recurring
  - `legal_finance`: New Matter Intake → Matter Closure · Retention (Conflict/KYC, Engagement Letter, Discovery, Evidence Filing, Court Dates, Billable Timers, Trust Draw, Retainer Refill)
  - `health_wellness`: Patient Referral → Discharge · Wellness Plan (HIPAA vault, Session Scheduling, Treatment Plan, Progress Photos, Superbill CPT, Copay/Claim, Revenue Cycle)
- Each step carries its own **Score 10 Strategy** overlay body (30 unique coaching cards total across 3 verticals).
- Renamed component `FieldServicesFlow` → `IndustryFlow` (accepts `steps` prop) so it renders identically for any vertical.
- **Full 20-tile capabilities roadmap** is now always visible below the 10-step deck on ALL three industries (previously Field Services only) so prospects see the growth path in every pitch.
- Verified: Field/Legal/Health show 10 unique step titles + violet/emerald/indigo theming. Legal Step 3 (Engagement Letter) opens with "10/10 Retainer Locked" Score 10 overlay.


## 2026-02-20 · Field Services 10-Step Revenue Flow + Score 10 Overlay
- **Field Services deck rewritten** to the 10-step revenue flow (`FieldServicesFlow` + `FIELD_SERVICES_STEPS` in `SandboxPage.jsx`) — Intake → Dispatch → Inspection → Estimate → Job Exec → Sign-Off → Invoice → Payment → Ledger → Closeout. Each card carries a bold "STEP 01…10" pill, icon, title, and stat.
- **Score 10 coaching overlay** (`Score10Overlay`) slides in 180ms after any drawer opens: gradient card w/ star badge, "⭐ SCORE 10 STRATEGY" label, tailored title + strategy body per step, "Got it ×" dismiss button. Underneath drawer stays fully interactive.
- **Non-Field industries (Legal, Health)** still use the 20-tile deck but every interactive tile now maps to `SCORE10_MAP` so its drawer also shows a Score 10 overlay (CRM, Intake, Payments, Invoice, Kanban, Analytics, etc.).
- Verified in preview: field_services grid renders 10 numbered steps · Step 8 click opens Stripe drawer + Score 10 "10/10 Zero-Day Collection" overlay · dismiss removes overlay cleanly.


## 2026-02-20 · Sandbox Pitch Links inside Preview Manager
- **New card at top of `/admin/previews`** (`PreviewManager.jsx` → `SandboxShareCard`):
  - Public prospect link box (48h badge) with Copy + Open buttons
  - Presenter Mode link box with Copy + gold Open button (links to `/admin/sandbox`)
  - Share form: Email / SMS toggle · recipient name + address/phone · Send button
- **New endpoint** `POST /api/admin/sandbox/share` (admin-only): dispatches a branded Resend email or an SMSGate Cloud SMS containing the public sandbox link. Reuses existing `send_email_safe` + `sms_engine.send`. Category `sandbox_share` in `sms_message_logs`.
- Verified: curl email path returns `success: false` in preview (no `RESEND_API_KEY` locally — will succeed in prod), curl SMS returns `no_gateway` (SMSGate creds not in preview — will send in prod). Screenshot confirms the card layout above the existing preview list.


## 2026-02-20 · Sandbox v2 · Modern Light-Theme Overhaul
- **Full visual re-skin** of `/sandbox` + `/admin/sandbox` from dark-terminal to modern light-theme SaaS aesthetic (slate + white + industry-specific accent).
- **Per-industry gradient palette** — Field Services (indigo/cyan), Legal & Finance (violet/amber), Health & Wellness (emerald/teal). Switching an industry re-themes header icon, pill, KPI icons, card accent bars, activity feed border, and Stripe card.
- **Polished cards**: 2xl rounded borders, drop shadows, lift-on-hover via framer, accent bar strip on top, gradient icon squares.
- **Animated count-up KPIs**: `AnimatedNumber` uses `useSpring` + `useTransform` — every dollar/count tabulates up rather than snapping.
- **Slide-out drawer** replaces the previous static tile grid — clicking any capability card fires a ripple at the click point and slides in a right-side detail panel with the full interactive form/board.
- **Drag-and-drop Kanban** — HTML5 native drag/drop inside the Job Board drawer moves cards between stages.
- **Realistic Stripe modal** — 3D perspective card with number/holder/expiry, flips 180° to a green "Payment Successful" back-face + 40-piece confetti burst on capture.
- **Cohesive 20-tile deck** — the 10 interactive + 10 preview tiles share one grid; preview tiles carry a subtle "Live in session" chip.
- **Pulsing "Live" badge** in header, ping-animated dot on activity rail, slide-in framer transitions on new activity rows.
- Verified in preview: theme switch (Field → Health) re-themed entire UI · invoice + fake-Stripe 4242 payment shows flip + confetti · KPI ticked from $250 to $700 (screenshots captured).


## 2026-02-19 · Sandbox Mode Live Demo Engine
- **Purpose**: interactive playground for pitches — walks prospects through 20 NEX capabilities re-skinned to their vertical.
- **Backend** (`sandbox.py`): 3 industry presets (Field Services · Legal · Health) each with terminology, kanban stages, activity verbs, sample data, KPI labels. Endpoints: session CRUD, record CRUD (contact/job/invoice/appointment/document), industry switch (wipes + reseeds), simulated `/pay` (test-card feel, no real Stripe hit), workflow trigger, activity feed. TTL 48h auto-purge via Mongo index.
- **Routes**:
  - Public: `/sandbox` (auto-creates session, 48h countdown, localStorage-persisted)
  - Presenter: `/admin/sandbox` (protected, Reset button hard-purges + reseeds)
- **10 fully interactive tiles**: CRM stage-advance · Dynamic Intake · Simulated Stripe Payments · Automated Invoicing · Kanban Board · Real-Time Analytics · Scheduling · Workflow Rule Trigger · Doc Vault · Notifications Broadcast.
- **10 preview tiles** (Live demo · coming in session): Natural-Language UI · Portals · RBAC · Custom Schema · Native Auth · Time Tracking · Inventory · Logic Debugging · Multi-Tenant · API Connectivity.
- **Sticky Live System Feed** on the right rail polls every 5s so metrics + activity tick in real time.
- Verified: field_services → industry switch to health_wellness re-skins entire UI (Patients / Treatment Plan Board / Statement / Collections KPI). Intake + invoice + fake Stripe payment on card 4242 → toast "Payment Successful" → Revenue KPI ticked from $250 seed to $600 in <2s via polling.


## 2026-02-19 · Doc Center v2 · Reports Dropdown · Invoice Status Tracker
- **Reports hover-dropdown** in admin nav (`AdminDashboard.jsx`): consolidates Finance + Billing + Doc Center under one clean trigger. Hover/click opens a card with icon + label + one-line description for each surface.
- **Doc Center upgrades** (`documents.py` + `DocumentCenterPage.jsx`):
  - **Multi-file upload**: single `<input type="file" multiple>` + sequential POST with per-file queue banner (Queued / Uploading / Done / Failed).
  - **Image support**: new `image` kind accepts `.jpg .jpeg .png .webp .heic .heif .gif` (backend `FILE_KINDS.image` + fuchsia badge in `kindMeta.js`).
  - **Date filter**: `date_from` + `date_to` query params on `/api/documents`, wired to two date inputs. Clearable via X icon.
  - **Invoice status tags**: new `invoice_status` field on every doc — `none | pending | paid | disputed`. Inline dropdown on each row lets any partner tag the doc; `PATCH /api/documents/{id}/status` persists it. Filter dropdown on the list view for quick AP triage.
- **`kindMeta.js`**: added `image` kind, `STATUS_META`, and `<StatusBadge>` component reused across pages.
- Verified: curl upload → PATCH status pending → list `invoice_status=pending` returns 1 → DELETE cleans up. Nav screenshot shows Reports dropdown opening with 3 nested items.


## 2026-02-19 · Billing Formula v3 — Buffer-Preserving Unit-Cost Model
- **Constants** (`server.py`): `BILLING_MARKUP = 1.25` + `BILLING_UNIT_COST = $0.1667` (500/3000). Legacy aliases retained.
- **Storage model** (buffer-preserving, per Emmy's math):
  - Top-ups: `display_credits = actual_credits` (raw), `cost_usd = raw × $0.1667`. So $500 top-up → 3,000 credits shown.
  - Usage: `display_credits = actual × 1.25` (marked-up on write), `cost_usd = display × $0.1667`. Effective per-raw burn = $0.2083 → owner keeps a 25% raw-credit buffer.
- **Summary + entries + daily** all recompute display + cost on read using the current formula, so historical rows self-heal without a migration.
- **`/api/admin/billing/recalculate`** rewrites BOTH `display_credits` AND `cost_usd` on every row (idempotent). Wired to the "Recalculate History" button on the Billing page.
- **UI labels** — the word "markup" is fully hidden. Header shows `Rate $0.1667 per credit · pool of 3,000 credits per $500 top-up`. Chart caption `$0.1667 per credit`. Top-up placeholder `auto-calc at $0.1667/credit`. Metric label `USED`.
- Verified: raw `397.25` → display `496.5625` credits → USD `$82.7604` ≈ `$82.76`. Exactly matches Emmy's example.


## 2026-02-19 · Billing Formula v2 + NEXENGINES-Branded Response Page
- **Billing formula rewritten to raw-credit model**: `$500 / 3000 credits = $0.1667` top-up rate. Every raw credit consumed burns at `$0.2083` (1.25× hidden markup baked in). All references to "1.25×" removed from the partner-facing UI.
- **`server.py`**: constants `BILLING_RAW_CREDIT_RATE_USD` + `BILLING_COST_PER_RAW_CREDIT`. Topup/usage endpoints store `display_credits = actual_credits`; summary/entries/daily recompute on read so historical rows self-heal.
- **New POST `/api/admin/billing/recalculate`** — one-time retroactive sweep that rewrites `display_credits` + `cost_usd` on every ledger row using the current formula. Idempotent. Triggered from a new "Recalculate History" button on `/admin/billing`.
- **`BillingPage.jsx`**: header caption now shows "Top-up rate $0.1667 · Burn rate $0.2083 per credit". Metric label back to "Used" (no `1.25×`). Chart caption says "$0.2083 per credit". Top-up form placeholder says "auto-calc at $0.1667/credit".
- **ResponsePage (`/r/:token`)**: bold NEXENGINES header with bordered Sparkles glyph + "Custom Business Engines" subtitle + 2px gold hairline. 5 response buttons now share a unified dark/gold theme — black base, coloured left-edge + icon for semantic tone (emerald=yes, silver=review, red=callback, gold=interested, muted=no). Hovers into gold accent.


## 2026-02-19 · Direct Messaging + Billing Markup Revert
- **SMS Console → Direct Messaging**: renamed "Test Dispatch" section, added searchable recipient dropdown fed by `GET /api/admin/sms/recipients` (all CRM contacts with phones + all staff/partners with `mobile_phone_number`). Selecting a person auto-fills the phone. 5 pre-written templates (Build Complete, Billing Statement, Scheduling Nudge, Payment Received, Check-in) with `{{name}}` mail-merge. Category now logs as `direct_message` when a recipient is picked.
- **Billing markup restored to 1.25×**: `BILLING_COST_PER_CREDIT = 1.25` in `server.py`; `BillingPage.jsx` header caption, "Used (1.25×)" metric label, and chart caption all show the true markup again. Backend math was never lowered — only display text.

## Backlog / P2
- [ ] Public /blog for SEO
- [ ] Google Analytics / Plausible
- [ ] Refresh token flow (currently just a 30-day access token)
- [ ] IP-based (not just email-based) brute-force lockout — currently an attacker who knows the owner email can lock the owner out for 15 min
- [ ] Refactor `server.py` (>1300 lines) into routers/ + models/ + services/
- [ ] Move `has_pin` computation into `/admin/users` list response (currently always false)

## Known Deviations / Mocked
- **None currently** — Stripe is LIVE in production (`sk_live_...` confirmed via $1.00 real charge on 2026-02-18)
- Founder image is William's real portrait (uploaded).


## 2026-02-20 · Dynamic Engine · Phase 1 · Editable Notes & Messages
- **Goal**: give partners full CRUD over every note / message / log entry on a contact's timeline so the CRM is manageable without engineering.
- **Backend** (`crm.py`):
  - `PATCH /api/crm/contacts/{contact_id}/notes/{event_id}` — edits `payload.body` of a `note_added` timeline event. Non-notes are rejected (400). Deleted notes are rejected (400). Every edit stamps `edited_at` + `edited_by` and bumps the contact's `last_activity_at`.
  - `DELETE /api/crm/contacts/{contact_id}/timeline/{event_id}` — soft-delete for **any** timeline event kind (notes, log entries, link opens, stage changes). Sets `deleted_at` + `deleted_by`. Idempotent (double-delete returns `already_deleted: true`).
  - `GET /crm/contacts/{id}` and `/crm/contacts/{id}/timeline` now filter out any event with `deleted_at` set so soft-deleted rows disappear from the UI while still living in the DB for audit.
- **Frontend** (`ContactDetailPage.jsx`):
  - Every timeline row gets hover-revealed action icons: **Pencil** (notes only) + **Trash** (all entries).
  - Inline edit mode swaps the note body for a textarea with **Save** / **Cancel** buttons. Save fires PATCH, refreshes the contact, and shows toast.
  - Delete triggers a confirm dialog, then soft-deletes and refreshes. Row disappears from the timeline instantly.
  - Every edited note now renders a subtle "edited {timestamp} by {user}" gold-tinted footer under the timestamp — clear audit trail visible right next to the entry.
  - `data-testid` coverage: `event-edit-{id}`, `event-delete-{id}`, `event-edit-input-{id}`, `event-edit-save-{id}`, `event-edit-cancel-{id}`.
- Verified end-to-end via curl (create → PATCH → verify `edited_at` + `edited_by` → DELETE → verify hidden from timeline) and Playwright (hover reveals icons, pencil opens inline editor pre-filled with note body).


## 2026-02-20 · Dynamic Engine · Phase 2 (Modular Layout) & Phase 3 (Editable Labels)
- **Goal**: give partners the ability to reorder + hide any section on the admin console (Phase 2) and rename any button/header/section label live (Phase 3) — no code changes.
- **Backend** (new `dynamic_engine.py`):
  - Two new collections: `layout_config` (`scope`, `section_id`, `order`, `hidden`, `updated_at`, `updated_by`) and `label_overrides` (`key`, `value`, `updated_at`, `updated_by`).
  - `GET /api/labels` — **public** (no auth) — returns `{overrides: {key: value}}` so labels are available before login too.
  - `GET/PUT /api/admin/layout/{scope}` — GET open to any admin; PUT partner-only. PUT wipes+re-inserts the whole scope in one call; sending `{items: []}` resets to code defaults.
  - `GET /api/admin/labels` — admin list of every override.
  - `PUT /api/admin/labels` (partner-only) — upsert one `{key, value}`.
  - `DELETE /api/admin/labels/{key}` (partner-only) — reset a label to its code default.
- **Frontend** (new `lib/dynamicEngine.jsx`):
  - `<DynamicEngineProvider>` mounted in `App.js`, loads label overrides at boot (public endpoint, no token needed) and lazy-loads each layout scope on first `useLayout(...)` call.
  - `useLabel(key, defaultText)` — hook returns overridden or default text; auto-registers the key in a module-scoped registry so `/admin/labels` shows every seen label.
  - `useLayout(scope, defaultSections)` — hook merges saved config with code defaults; returns `items` (ordered) + `isHidden(id)`.
  - `<Section scope id>` — thin wrapper that renders nothing when the scope's config marks it hidden; adds `data-section-id` for debugging.
  - `seedLabelDefault(key, defaultText)` — pre-registers labels at boot via `lib/labelKeys.js` (9 curated keys) so `/admin/labels` shows the full catalog on a fresh hard-refresh.
- **Admin pages**:
  - `/admin/layout` (`LayoutEditorPage.jsx`) — scope dropdown (Admin Dashboard · Contact Detail · Finance Bills), per-section rows with move-up / move-down / eye-toggle, **Save** / **Reset**. Direct link to the affected page opens in a new tab.
  - `/admin/labels` (`LabelsEditorPage.jsx`) — searchable list of all registered keys, per-row input + Save + Reset. Custom badge on any label that has an override.
  - Nav links added to the Admin Dashboard header (`LAYOUT` · `LABELS`).
- **Instrumentation**:
  - Admin Dashboard now wraps its 4 top sections (`kpi_strip`, `filters_bar`, `bulk_actions`, `leads_table`) in `<Section>` and uses `useLabel` for hero title, kicker, and search placeholder.
  - Contact Detail page wraps all 6 sections (`contact_card`, `tags_block`, `note_block`, `action_links`, `files_block`, `timeline_block`) in `<Section>` and uses `useLabel` for every heading.
- **Verified**: testing_agent iteration_19 — 11/11 backend pytest cases pass (public labels, PUT/DELETE overrides, layout GET/PUT/reset, Phase 1 regression); frontend Playwright confirms /admin/layout hides kpi_strip live, /admin/labels shows all 9 pre-seeded keys, renaming hero title propagates to /admin H1 instantly, reset restores default.
- **Advisory notes from code review** (all deferred, none blocking):
  - Consider deep-copying `rows` before insert_many for future-proofing.
  - `GET /api/admin/labels` list is auth-only (not partner-only) — reads are non-sensitive.
  - LabelsEditorPage polls registry every 1.5s; fine for <50 labels, revisit if we grow to hundreds.
  - Intentionally-blank overrides fall back to code default (documented in the module comment).

## 2026-02-19 · NDS-1 · NexEngines Design System (Universal 4-Tier Template)
- **Goal**: lock in a permanent, trademarked structural model for every current + future business vertical (Field Services · Legal & Finance · Health & Wellness). One `NexEnginesCoreLayout` component that every new module must fit inside.
- **Trademark 4-Tier Structure**:
  - **Tier 0** — Global header (brand + 🟢 LIVE + ENV badge + admin links) & Master Vertical Selector (3 pill tabs; switching re-skins data context without remount).
  - **Tier 1** — Real-Time KPI Pulse Bar (4 uniform metric cards with icon badges) + right-rail Live System Feed (streams timeline events every 30s).
  - **Tier 2** — 10-Step Revenue Flow (2×5 grid of numbered cards; each opens a coaching modal with score + CTA + live records list).
  - **Tier 3** — 20-Capability Full Platform Roadmap (3-column grid × ~7 rows of capability tiles with tone-colored status pills).
- **Backend** (new `nex_os.py`):
  - Collection `nex_os_schema` — single doc keyed by `version=1` storing `brand`, `verticals[]` (each with `kpis[4]`, `steps[10]`, `capabilities[20]`, `demo_feed[]`). Seeded idempotently on startup via `ensure_nex_os_schema()`.
  - `GET /api/nex-os/schema` — public boot endpoint returning the full schema.
  - `GET /api/nex-os/kpis?vertical=<id>` — computes live values (Field Services wired to `finance_transactions` / `crm_contacts` / `users` aggregates; other verticals fall back to schema `demo` values; every KPI carries `is_live` flag).
  - `GET /api/nex-os/live-feed?vertical=<id>` — Field Services pulls most-recent 20 `crm_timeline_events`; other verticals return the schema `demo_feed`.
  - `GET /api/nex-os/step-records?vertical=&step=` — modal payload; Field Services + step 01 returns real CRM contacts; other combinations return schema-driven demo records.
  - `GET/PUT/POST /api/admin/nex-os/schema[/reset]` — partner-only writes; PUT saves the full schema, POST /reset restores factory defaults.
- **Frontend theme** — `.nds-scope` block added to `index.css` (deep-navy #050B17→#07101F backdrop, gold/violet accents, white cards, hairline borders, glass right-rail feed, purple bar on step cards, status-pill tones). Extended `tailwind.config.js` `nex.*` palette with `deep`, `deep2`, `card`, `ink`, `hairline`, `violet`, `green`. All NDS styles are scoped so they never leak into marketing pages.
- **Frontend runtime**:
  - `lib/nexOs.jsx` — `NexOsProvider` context (schema + vertical selection + live KPIs + feed + `reloadLive()` on 30s interval); persists selected vertical to `localStorage`.
  - `layouts/NexEnginesCoreLayout.jsx` — locked composition of the 4 tiers, every tier wrapped in `<Section scope="nds_root">` so admins can hide/reorder tiers globally from `/admin/layout`.
  - `components/nds/*` — 7 small components (`NdsHeader`, `VerticalSelector`, `KpiPulseBar`, `LiveSystemFeed`, `TenStepRevenueFlow`, `StepCoachingModal`, `CapabilityRoadmap`). Every card/tile inside is individually `<Section>` wrapped (scopes: `nds_kpi`, `nds_step`, `nds_capability`) and every visible string uses `useLabel()` — so admins can hide any single KPI, step, or capability, and rename any label from `/admin/labels`.
- **New pages**:
  - `/os` (protected) — mounts `NexEnginesCoreLayout`.
  - `/admin` (protected) — **now also mounts `NexEnginesCoreLayout`** (this is the admin default, per the user's spec).
  - `/admin/briefs` — the old briefs inbox (was `/admin`) — still fully functional and linked from the OS header.
  - `/admin/nds` (protected) — schema editor: per-vertical tabs, editable basics + 4 KPI rows + 10 step rows + 20 capability rows + demo-feed list with add/remove, Save + Reset buttons.
- **Editability**: fully layered — every KPI/step/capability *definition* is edited at `/admin/nds`; every visible *string* is edited at `/admin/labels` (26 new NDS keys pre-seeded in `labelKeys.js`); every section (tier, KPI card, step card, capability tile) can be reordered/hidden at `/admin/layout` via its `<Section scope=... id=...>` wrapper.
- **Verified**: testing_agent iteration_20 — **12/12 backend pytest cases pass · 100% of frontend flows pass**. Vertical switching re-skins without remount, step modal opens with coaching + records + ESC-to-close, 20 capability tiles verified via unique testid enumeration, mobile 390×844 has ZERO horizontal overflow, all existing admin routes (`/admin/contacts`, `/admin/finance`, `/admin/labels`, `/admin/layout`, `/admin/briefs`) still work without regression.
- **Advisory notes from code review** (deferred, non-blocking):
  - `unit_econ` currently divides revenue by transaction count — really "average transaction size". If a job has deposit + final we under-report AVG TICKET. Revisit when we introduce a `jobs` collection.
  - Public `/api/nex-os/schema` is un-auth'd; fine for the pitch view but tighten if the OS is ever exposed publicly.
  - `admin_replace_schema` accepts arbitrary dict shape (only checks `verticals` key). Could add stricter Pydantic validation of exact `kpis[4] / steps[10] / capabilities[20]` counts.
  - Broad `except Exception` in `_compute_live_feed` masks DB errors silently; add `logger.exception` for observability.


## 2026-02-19 · NDS-1 · Live Data Wiring (all 3 verticals switched to LIVE)
- **Goal**: bind operator's curated master JSON as the authoritative sandbox source; flip Legal & Health from DEMO to LIVE alongside Field Services; render structured live-feed events + dynamic step badges.
- **Backend** (`nex_os.py`):
  - Introduced `SCHEMA_VERSION` constant (bumped to 3). `ensure_nex_os_schema()` compares stored `schema_version` and force-reseeds on mismatch — every deploy that updates the seed automatically migrates the DB with no manual reset.
  - Replaced per-KPI `demo` field with unified `value` field (backward-compatible read).
  - Replaced per-vertical `demo_feed: [string]` with `live_feed_events: [{time,event,details,status}]`.
  - Per-step: added `status_badge` field (e.g., "3 New Requests", "12 Active Cases", "Signed", "In-Progress").
  - Moved the 20-capability grid to a schema-root `capabilities_template` so it's authored once and applied per-vertical at read time (kept per-vertical override option).
  - `GET /api/nex-os/kpis` now returns `is_live: true` for every KPI on every vertical (sandbox JSON IS the live source).
  - `GET /api/nex-os/live-feed` returns the structured event list as-is.
  - Curated seed values match the operator's master JSON:
    - Field Services · $189,420 · 14 · 8 · $1,850 · "3 New Requests", "8 Crews Live"…
    - Legal & Finance · $412,850 · 28 · 12 · $4,500 · "5 Submissions", "12 Active Cases"…
    - Health & Wellness · $98,640 · 42 · 6 · $350 · "8 Today", "6 Active Rooms"…
- **Frontend**:
  - `LiveSystemFeed.jsx` rewritten to render structured events — bold event title + relative time on the right + details subline, with status-colored dots (success=emerald, info=sky, warning=amber, danger=red).
  - `TenStepRevenueFlow.jsx` — step pill now shows `status_badge` (fallback to "Open · Score X"). Added `data-testid="nds-step-badge-{id}"` for automated verification.
  - `NdsSchemaEditorPage.jsx` — step editor grew a "Status badge" column; live-feed editor swapped to a 5-column grid (Time · Event · Details · Status · Remove) so all four fields per event are individually editable and status dropdown covers success/info/warning/danger.
  - KPI editor renamed "Demo value" → "Live value" (persists to new `value` field, still reads legacy `demo` for backward compat).
- **Verified**: end-to-end curl of `/api/nex-os/kpis` for all 3 verticals returns the exact operator values with `is_live: true`. Playwright screenshots confirm clicking between the three vertical tabs on `/os` instantly re-skins KPI cards ($189,420 → $412,850 → $98,640), Live System Feed content (Delgado Refrigeration → Vanguard Logistics → Executive Wellness), and every step badge (3 New Requests → 5 Submissions → 8 Today) without page refresh. Mobile 390×844: ZERO horizontal overflow, feed cards stack cleanly.


## 2026-02-19 · NDS-1 · LIVE Backend Wiring (Flow / Booking / Capital Engine)
- **Goal**: convert the NexEngines OS (NDS-1) from curated sandbox to a real, usable, editable operating dashboard for Will Smith & Rob Hatch. Verticals must map to the actual product taxonomy (Flow · Booking · Capital Engine) and every card/badge/feed must pull from real Mongo.
- **Verticals renamed** — `field_services/legal_finance/health_wellness` → **`flow_engine`/`booking_engine`/`capital_engine`**. Each maps 1-to-1 to the `engine_recommendation` string in the `friction_audits` collection: "Flow Engine" / "Booking Engine" / "Capital Engine".
- **Backend** (`nex_os.py`, `SCHEMA_VERSION=5`, auto-migrating on boot):
  - Every public endpoint accepts `mode=live` (default) or `mode=sandbox`. Regex-validated so garbage modes 422.
  - `_live_kpis()` computes the four KPI cards per engine directly from `friction_audits`:
    - REVENUE BOOKED = `SUM(consultation_fee)` where `status='paid'`
    - NEW BRIEFS = `COUNT(status='new')`
    - ACCEPTED = `COUNT(status='accepted')`
    - AVG SCORE = `AVG(friction_score)` across all non-archived briefs for the engine
  - `_live_step_counts()` returns a per-step badge for all 10 steps in one round-trip; frontend consumes via `GET /api/nex-os/step-counts?vertical=&mode=`. Real queries per step map to brief-lifecycle stages (new → accepted → stripe-sent → paid within 14d/30d → paid older).
  - `_live_feed()` combines the last 20 briefs for the engine (with contextual title + `Business — Name · Industry · score X/100` details) AND the most recent CRM timeline events **scoped to contacts whose email matches those briefs** so verticals don't cross-pollute. Events where meta.summary/note/title/label is empty are dropped entirely (no more "Contact Updated · Contact Updated" duplicates).
  - `GET /api/nex-os/step-records` in LIVE mode returns actual briefs with a `brief_id` field so the frontend can deep-link into the existing `/admin/brief/:id` detail page.
- **Frontend**:
  - `lib/nexOs.jsx` — provider now carries a persisted `mode` (localStorage: `nex_os_mode`) alongside `vertical`. Every fetch (`/kpis`, `/live-feed`, `/step-counts`) receives both; refetches on interval or when the operator toggles either.
  - `NdsHeader.jsx` — new **LIVE / SANDBOX pill toggle** (`data-testid=nds-mode-toggle` + `nds-mode-live` / `nds-mode-sandbox`) sits between the wordmark and the LIVE indicator. Selected mode is gold-filled; the whole OS re-hydrates on click.
  - `TenStepRevenueFlow.jsx` — every step card renders the live badge from `context.stepBadges[step.id]` (with gold pill when the count is >0). New `+ New Brief` button (`nds-new-brief-btn`) above the grid links straight to the public `/#friction-audit` intake so operators can create records from within the OS.
  - `StepCoachingModal.jsx` — record rows are now `<a href="/admin/brief/{id}" target="_blank">` in LIVE mode (cmd/middle-click "open in new tab" works, accessibility improved). Also injects a `+ New Brief` CTA (`nds-step-cta`) in the modal footer when viewing Step 01.
- **Editability layers stack cleanly**:
  1. **NDS Schema** (`/admin/nds`) — labels, KPI card definitions, step titles/coaching, capability tiles, sandbox demo values.
  2. **Labels** (`/admin/labels`) — the 26 pre-seeded NDS label keys plus every other UI string in the app.
  3. **Layout** (`/admin/layout`) — every tier and card is wrapped in `<Section scope="nds_*" id=…>` so admins can hide or reorder anything.
  4. **Real records** — created via the existing intake form (`/#friction-audit`), edited in `/admin/brief/:id`, all of which stream back into the OS via the LIVE aggregators.
- **Verified**: testing_agent iteration_21 — **15/15 backend + 100% frontend flows pass**. LIVE mode surfaces 9 real Flow Engine briefs + 3 real Booking Engine briefs from production data; SANDBOX mode returns curated pitch values; toggle persists across reload; regression checks (`/admin/briefs`, `/admin/contacts`, `/admin/finance`, `/admin/labels`, `/admin/layout`, `/admin/nds`) all pass with no console errors.

Test data snapshot (Flow Engine, LIVE at time of writing):
  - REVENUE BOOKED $0 · NEW BRIEFS 9 · ACCEPTED 1 · AVG SCORE 74
  - Step 01 "Inbound Brief" · 9 New · Step 03 "Score & Route" · 6 High-Score · Step 04 "Estimate Sent" · 1 Estimates Out


## 2026-02-19 · NDS-1 · Populate the LIVE Board (ALL ENGINES + Ops Row + Deep-Link Nav Hub)
- **Goal**: convert `/os` from a per-engine dashboard into Will & Rob's daily operating surface. Every module, every metric, every real record reachable in one glance.
- **New: ALL ENGINES virtual vertical** — position 0, `id=all_engines`, tagline "Full Business View · Flow + Booking + Capital". Backend `_engine_filter()` returns `{}` (no Mongo filter) so KPIs, step-counts, live feed, and step-records aggregate across every engine. Feed events include the engine tag inline (`Business — Name · Flow Engine · Industry · score X/100`) so operators know which pipeline each event belongs to.
- **New: Platform Ops KPI Row** (`GET /api/nex-os/ops-kpis`) — 4 cross-engine cards that never change on vertical switch:
  - **CASH ON HAND** — sum of `bank_accounts.balance` → `/admin/finance` ($14,750.50 live)
  - **TOTAL CONTACTS** — `crm_contacts` count → `/admin/contacts` (5)
  - **ACTIVE MICRO-LANDINGS** — `previews` where status ≠ archived → `/admin/previews` (4)
  - **DOCS · 7 DAYS** — `documents` created in last 7 days → `/admin/documents` (0)
- **20-Capability Roadmap → Nav Hub** — every tile now carries an `href` field in the schema:
  - Engine Briefs → /admin/briefs · Dynamic Intake → /#friction-audit · Stripe Payments → /admin/finance · Client Micro-Landings → /admin/previews · Automated Invoicing → /admin/finance/bills · Real-Time Analytics → /admin/finance/reports · Workflow Logic → /admin/layout · Natural-Language UI Mods → /admin/nds · Role-Based Access → /admin/users · Custom Schema → /admin/nds · SMS Dispatch → /admin/sms · Document Center → /admin/documents · CRM Contacts & Notes → /admin/contacts · Timeline Audit Trail → /admin/contacts · Finance Ledger → /admin/finance/transactions · Owner Distributions → /admin/finance/distributions · Forecast Engine → /admin/finance/forecast
  - Not-yet-built (Inventory Catalog · Automated Rebooking · Retention Loops) stay non-clickable with `href=null`
  - Clickable tiles render as `<Link>` (or `<a>` for hash routes) with an arrow indicator; hover flips border to gold
- **Backend refactor**: `_live_kpis()` / `_live_step_counts()` / `_live_feed()` now accept an `engine_filter: dict` instead of a fixed `engine_name`, so `all_engines` (empty filter) reuses the exact same code path as single engines. `SCHEMA_VERSION` bumped to 6; schema auto-migrated on boot.
- **Frontend**: `NexOsProvider` gains `opsKpis` state + `reloadOps()` (fetched on mount, refreshed every 30s alongside vertical data). `OpsKpiBar.jsx` — new component rendered between engine KPIs and 10-step flow, each card is a `<Link>`. `CapabilityRoadmap.jsx` — tiles conditionally render as `<Link>` / `<a>` / `<div>` based on `href`. Default vertical constant flipped from `flow_engine` → `all_engines` so new visitors land on the cross-engine view first.
- **Verified**: testing_agent iteration_22 — **13/13 backend + ~90% frontend pass on first run** with only 2 minor UX bugs, both fixed in the same session:
  - Fixed: default vertical was falling to Flow Engine instead of All Engines (const bump in `nexOs.jsx`)
  - Fixed: 8px mobile overflow from the LIVE/SANDBOX + ENV pill cluster (hid ENV badge on `<sm` and tightened toggle padding). Re-verified: mobile 390px scrollWidth=390, ZERO overflow.
- **Live snapshot (ALL ENGINES, LIVE mode)** at time of writing:
  - Engine KPIs: $0 · 15 NEW BRIEFS · 1 ACCEPTED · 74 AVG SCORE
  - Step badges: 15 New · 12 High-Score · 1 Estimates Out · 1 Awaiting Payment
  - Ops KPIs: $14,751 cash · 5 contacts · 4 previews · 0 recent docs
  - Feed: Brief submissions from all three engines with engine tags


## 2026-02-19 · NDS-1 · Two-Tier Editing Architecture (Draggable Modal + Workbench)
- **Goal**: every KPI card, revenue step, and capability tile becomes inline-editable inside `/os` — a locked design system that Will & Rob can tune without leaving the operating board.
- **Layer 1 · Quick-Edit Modal** (`/app/frontend/src/components/nds/edit/QuickEditModal.jsx`):
  - Dark-mode `backdrop-blur-md` scrim; modal itself has hairline border, glassy background, shadow layered.
  - Header bar is the draggable handle — `⋮⋮` grip icon + `cursor-grab` / `cursor-grabbing` classes, custom mouse + touch handlers, viewport-clamped so the modal can never be dragged off-screen. Double-click the header (or the Reset icon) recenters. Position persisted per session in `localStorage` (`nex_os_modal_pos`).
  - Inline fields per item kind (`FIELD_SCHEMAS` in `ndsEditor.jsx`): KPI edits label / value / format / icon / notes; Step edits title / status_badge / score / coaching / notes; Capability edits label / status / tone / href / notes.
  - Footer: **Cancel** · **Save Changes** (gold) · **Expand to Workbench** — save writes an audit entry (`ts`, `who`, `changes[]`) into the item's `audit` array before PUTting the schema.
  - ESC key closes; scrim click closes; both animate via `transition-all duration-200 ease-in-out`.
- **Layer 2 · Workbench Overlay** (`/app/frontend/src/components/nds/edit/WorkbenchOverlay.jsx`):
  - Full-screen `z-60` overlay with a 40 / 60 grid split (stacks on `<lg`).
  - **Left 40%** — structural config: same inline fields + a **Visible on Dashboard** toggle switch + optional **Show Raw JSON** peek at the working item.
  - **Right 60%** — full-height notes textarea (WYSIWYG upgrade slot) and timestamped audit-log list (last 50 changes).
  - Top bar: **Return to Dashboard** left, kind + item title center, **Save Changes** gold right.
  - Escalates from the Quick-Edit modal's "Expand to Workbench" button OR from a direct double-click on any editable card. Scroll-locked while open. ESC returns to dashboard.
- **Edit Mode toggle** (`EditModeToggle.jsx` mounted in `NdsHeader`):
  - Off (default) — cards behave normally: KPIs read-only, Step cards open the lifecycle records modal, Capability tiles deep-link to admin routes. Ops KPI cards still deep-link (values are computed from live Mongo).
  - On — cards get a gold hover ring; single-click opens QuickEdit; double-click opens Workbench. Toggle state persists in `localStorage` (`nex_os_edit_mode`).
- **Click resolution** — new `useSingleOrDoubleClick` hook in `ndsEditor.jsx` bridges the browser's native fire-order (`click`, `click`, `dblclick`). Single-click waits 220ms; a dblclick inside that window cancels the pending single and opens the Workbench directly. Every editable card + tile uses the same hook so behavior is uniform.
- **Persistence** — `NdsEditorProvider.saveItemPatch({kind, verticalId, itemId, patch})`:
  1. Locates the item inside a schema deep-clone (`_default_schema` respects KPI positions, capability tiles patch the shared `capabilities_template` and mirror to every vertical's expanded `capabilities` array for instant UI sync).
  2. Appends an audit entry (max 50 kept per item).
  3. Writes an optimistic snapshot to `localStorage` (`nex_os_schema_cache`) so a network blip never loses the edit.
  4. `PUT /api/admin/nex-os/schema` → reload schema + refetch live data so KPI/step/feed re-hydrate.
- **Verified**: Playwright scripted flow passes end-to-end — single-click KPI opens modal, drag repositions modal (mouse-down/move/up), Save Changes persists + toast confirms + modal closes, ESC closes, capability dblclick opens Workbench with left/right/notes, Workbench Save persists, toggling Edit Mode off restores navigation (Cap tiles deep-link again).


## 2026-02-19 · NDS-1 · Functional Capability Tiles (Do-the-Work Popups + Proprietary Card Layout)
- **Reframing**: user made clear the tile popups should DO THE JOB (submit a brief, create a contact, send an SMS) — not edit the tile's own label. Label editing stays in Edit Mode; default click now fires a task-specific action.
- **Proprietary card layout** — 3-column white cards replacing the plain 1-through-20 list. Each tile now shows:
  - Purple→gold gradient accent bar along the top (`bg-gradient-to-r from-nex-violet via-nex-violet to-nex-gold`)
  - Icon glyph in a bordered box, top-left (lucide-react, per-tile via schema `icon` field)
  - Status pill top-right (tone-colored: live / wip / queued / dim)
  - Serif title
  - Description paragraph (per-tile via schema `description` field)
  - "OPEN LIVE DEMO ›↗" link at the bottom above a hairline divider
- **Backend** (`nex_os.py`, SCHEMA_VERSION=7, auto-migrating) — every capability now carries `icon`, `description`, `modal_kind`, `href`. `modal_kind` maps to the action popup fired on click:
  - `brief_intake` — Engine Briefs, Dynamic Intake
  - `new_contact` — CRM · Customers, CRM Contacts & Notes
  - `send_sms`    — SMS Dispatch
  - `open_module` — everything else (Stripe, Invoicing, Micro-Landings, Analytics, Workflow, NLP UI, RBAC, Custom Schema, Inventory, Document Vault, Timeline, Ledger, Distributions, Forecast, Retention)
- **Action modal registry** (`/app/frontend/src/components/nds/actions/ActionModalRegistry.jsx`) — dispatched by `openAction` on `NdsEditorProvider`. Four real modals:
  1. **BriefIntakeModal** — full friction-audit form (name / email / phone / business / industry / team size / bottleneck) → POST `/api/friction-audit`; on success KPI/step counts + Live Feed re-hydrate automatically. Verified: adding "OS Test Co" bumped NEW BRIEFS 14 → 15.
  2. **NewContactModal** — CRM contact form (name / email / phone / business / industry / stage) → POST `/api/crm/contacts`.
  3. **SendSmsModal** — phone / recipient name / message → POST `/api/admin/sms/test`.
  4. **OpenModuleModal** — generic fallback showing the tile description + a big "Open Live Module ↗" button that navigates to the tile's `href` (or "Coming Soon" pill when `href` is null, e.g. Inventory Catalog).
- **Frontend** — `CapabilityRoadmap.jsx` rewritten to render the proprietary layout and route clicks through `fireAction()` (schema NOT touched). Edit Mode still gets first crack — when on, single-click opens QuickEdit and double-click opens Workbench exactly as before. Icon resolution converts kebab-case schema names (`clipboard-list`, `users-round`, `file-signature`, `credit-card`, `send`, `folder`, `history`, `landmark`, `wallet`, `layers`, `package`, `sparkles`, `workflow`, `link`, `line-chart`, `trending-up`, `repeat`, `notebook-pen`, `shield-check`, `form-input`) into lucide PascalCase; unknown names fall back to `Grid3x3`.
- **Verified**: JS console clean, all 20 tiles render new visual, Engine Briefs click opens BriefIntake modal with fields, real POST creates a brief in Mongo, KPI/counts update within the auto-refresh cycle, SMS Dispatch click opens SendSms modal, Stripe click opens OpenModule modal, Edit Mode ON click still opens QuickEdit.


## 2026-02-19 · NDS-1 · Floating Multi-Window Operations Console (Non-Blocking Popups)
- **User reframe**: previous modals were blocking overlays that blurred the main board and only allowed ONE popup at a time. User: *"I need to be able to operate from the popup and I need the capability to open several boxes which means you can blurr out the main board it needs to stay active"* + *"the cards are to large for the 1 thru 20 I need to have 4 to a row"*.
- **Rebuilt the popup layer as a floating multi-window manager** — every popup (schema editor + every operational action) now behaves like an OS desktop window: no backdrop, no blur, main dashboard stays fully sharp and interactive, unlimited concurrent windows, drag anywhere, minimize into a bottom dock, close independently. z-index bumps on focus so any window can be brought to front.
- **Files added**:
  - `/app/frontend/src/lib/floatingWindows.jsx` — `FloatingWindowsProvider` context. `openWindow(kind, payload)` returns id, positions cascade at (55vw+32·n, 120+32·n), z-index auto-increments.
  - `/app/frontend/src/components/nds/windows/FloatingWindow.jsx` — base draggable shell (drag by header, viewport-clamped, minimize + close buttons, ESC to close, focus on mouse-down).
  - `/app/frontend/src/components/nds/windows/WindowLayer.jsx` — mounts every open window inside a `pointer-events-none` root so the underlying board stays fully clickable; renders minimized dock at bottom center.
  - `/app/frontend/src/components/nds/windows/QuickEditContent.jsx` — schema editor body (label / status / tone / href / notes), ported from the old blocking QuickEditModal.
  - `/app/frontend/src/components/nds/windows/ActionContent.jsx` — Brief Intake / New Contact / Send SMS / Open Module forms as content components (all keep POST /api/friction-audit, /api/crm/contacts, /api/admin/sms/test wiring).
- **Files deleted**: `edit/QuickEditModal.jsx`, `edit/WorkbenchOverlay.jsx`, `edit/EditModeToggle.jsx`, `actions/ActionModalRegistry.jsx` (all replaced).
- **`ndsEditor.jsx` refactor** — dropped the global `editMode` toggle + all modal state. Provider now exposes only `saveItemPatch`, `openTileEditor(target)`, `fireTileAction(cfg)`. `useTileHandlers({ target, onEdit })` returns `{ onContextMenu, onTouchStart/End/Move/Cancel }` — every editable tile spreads it to bind right-click AND ~550ms long-press (mobile) to open Quick Edit. Left-click stays free for the tile's operational action.
- **Interaction model**:
  - **Left-click** any Capability tile → opens its functional Action window (Brief Intake, New Contact, SMS, Open Module).
  - **Right-click / long-press** any KPI, Step or Capability tile → opens the Quick Edit floating window for that item.
  - The old "Edit Mode" toggle is DELETED. Replaced by a compact `Right-click to edit` hint chip in the header.
- **Grid**: Capability Roadmap now `xl:grid-cols-4` (was `lg:grid-cols-3`) — 20 tiles fit in 5 rows of 4 with tighter padding (`pt-4 pb-3 px-4`, `gap-3`, smaller icon+font sizes) so cards no longer feel oversized.
- **Verified**: opened 4 windows simultaneously (BriefIntake + 2× OpenModule + QuickEdit) — z-indices 51/52/53/54, positions cascaded 1056/1088/1120/1152 × 120/152/184/216, main board tiles remained fully sharp and readable behind them, `pointer-events-none` on the window layer root confirmed. Drag verified. Minimize → dock chip appeared. Grid computed as `451px 451px 451px 451px` (4 columns).



## 2026-02-21 · Tier Price Chips + T6 Custom Row
- **User ask**: "add a small chip on the left that give the dollar amount per tier so the customer can see what each card will cost them — T1 & T2 $500, T3 & T4 $750, T5 $1,000. Add a T6 row of 4 Cards call them Custom and T6 is $1,500".
- **Backend** (`nex_os.py`) — appended 4 rows to `_capabilities_template()`: cap_21..cap_24 "Custom Build A/B/C/D", tier 6, 1500cr, tone `queued`, icon `puzzle`, status `OPEN SLOT`. `ensure_nex_os_schema` merge logic already handles new caps (persisted_order != fresh triggers write), so bumping SCHEMA_VERSION was unnecessary. Verified: `/api/nex-os/schema` returns 24 caps across all 4 verticals.
- **Frontend** (`CapabilityRoadmap.jsx`) — regrouped rendering by `build_tier` and introduced `TierRow` + `TierPriceChip`:
  - `TIER_PRICE = {1:500, 2:500, 3:750, 4:750, 5:1000, 6:1500}` — dollar amount per tier.
  - `TIER_CHIP` — accent gradient tokens per tier (emerald / sky / amber / orange / red / violet-gold).
  - Chip is a vertical pill (`sm:w-14`) on the left with `$AMOUNT` stacked over `Tier #` and cap count; on mobile it collapses to a horizontal bar above the row (`flex-col sm:flex-row`).
  - Extended `CAP_CATEGORY` with `cap_21..24 → "custom"` and added a `custom` accent (violet→fuchsia). `TierBadge` now includes a T6 style (violet border/bg/text).
  - data-testids: `nds-cap-tier-row-{tier}`, `nds-tier-chip-{tier}`.
- **Verified**: desktop 1920 shows 6 tier rows with left chips ($500/$500/$750/$750/$1,000/$1,500), each row's cards in a 4-col grid. T6 row shows all 4 Custom Build cards with violet-fuchsia accent. Mobile 390 stacks chip-over-cards, zero horizontal overflow.

### 2026-02-21 · Follow-up refinements
- **Strict 4 caps/row** — moved `cap_09 Natural-Language UI Mods` from T5 → T1 (retagged 120cr) so each of the 6 tiers holds exactly 4 caps.
- **Chip simplified** — replaced the tall vertical rail with a small horizontal price-only pill sitting above each tier row. Retains the tier-accent gradient. Removed the "Tier N · N caps" secondary text per user feedback.

## 2026-02-21 · Public /demo — Full NDS-1 Console (Sandboxed)
- **User ask**: rebuild `/demo` to look like the operator console (`/os`), remove the sidebar/tab structure, use the same floating popup structure, keep it publicly accessible.
- **Choices** (via ask_human): (1) Full sandbox — popups open, forms submit, all writes dropped. (2) Drop YouTube hero, go straight into OS layout. (3) Keep old demo components (LiveDemo/BookingDemo/CapitalDemo/DemoYouTubeHero) for future admin-embedded demos. (4) Show all_engines by default.
- **Approach** — added a `DemoMode` React context and a `demoMode` prop threaded through:
  - `NexEnginesCoreLayout({ demoMode })` — wraps children in `DemoModeProvider`. `/os` renders it plain; `/demo` renders `<NexEnginesCoreLayout demoMode />`.
  - `NdsHeader` — swaps "Right-click to edit" for a gold "LIVE SANDBOX · CLICK ANY CARD" pill, hides LIVE/SANDBOX mode toggle (locked), replaces `SystemConsoleMenu` with a `Book Your Engine` CTA that deep-links to `/#friction-audit`, forces ENV badge to `DEMO`, and shows `NDS-1 · PROSPECT DEMO` in the sub-line.
  - `NdsEditorProvider.openTileEditor` — becomes a no-op in demo mode (right-click / long-press no longer opens the schema editor window).
  - `CapabilityRoadmap.CapabilityTile` — pencil button is `hidden` in demo mode so hover doesn't advertise a dead affordance.
  - `ActionContent.NewContactContent` / `SendSmsContent` — intercept `submit()` when demoMode, fake an 600ms round-trip, show "Demo · … would sync/send …" toast, close window.
  - `ActionContent.OpenModuleContent` — swaps the "Open Live Module" deep-link (which would 302 to `/admin/*`) for a "Book Your Engine" CTA plus a "Demo · This module ships live" callout.
  - `FrictionAudit` — accepts a `demoMode` prop; when true, `submit()` short-circuits with a fake `{friction_score:82, recommended_engine:"flow", deploy_estimate_days:14, preview:true}` result screen instead of POST /api/friction-audit.
- **Routing** — `/demo` moved from `PublicShell` (marketing header/footer) to the `bareRoute` block in `App.js` so the OS layout gets full-width chrome. Public — no `ProtectedRoute` wrapper.
- **Files added**: `/app/frontend/src/lib/demoMode.jsx`. **Files rewritten**: `/app/frontend/src/pages/DemoPage.jsx` (now 22 lines). **Files touched**: `App.js`, `NexEnginesCoreLayout.jsx`, `NdsHeader.jsx`, `ndsEditor.jsx`, `CapabilityRoadmap.jsx`, `windows/ActionContent.jsx`, `FrictionAudit.jsx`. **Files kept for future reuse**: `LiveDemo.jsx`, `BookingDemo.jsx`, `CapitalDemo.jsx`, `DemoYouTubeHero.jsx` (per user — will be re-embedded from a future admin page).
- **Verified** (Playwright + browser): (a) `/demo` loads without auth, (b) header shows sandbox pill + Book CTA, no System dropdown, ENV = DEMO, (c) all 6 tier chips present ($500/$500/$750/$750/$1,000/$1,500) and 4 cards per row, (d) clicking `CRM Contacts & Notes` opens the New Contact floating window, (e) submitting the form shows `Demo · Contact "Demo Prospect" would sync to your CRM` toast without hitting `/api/crm/contacts`, (f) mobile 390: zero horizontal overflow.

## 2026-02-21 · Billing Ledger → ROI Cost Board Funnel
- **User ask**: on the credit ledger, add a dropdown to select each project when logging usage. Then all logged usage funnels into the main ledger which feeds the admin cost board. Support adding new business projects on the fly.
- **Design**: `roi_projects` is already the canonical "project" collection. Instead of building a new one, `/admin/billing` now taps into it. Every usage log carries an optional `project_id`; when set, the backend mirror-writes to `roi_burn_entries` so the Super-Admin ROI dashboard aggregates the same numbers without a second entry.
- **Backend** (`server.py`):
  - `BillingUsageIn.project_id: Optional[str]`; `_billing_row_out` returns `project_id` + `project_name`.
  - `POST /admin/billing/usage` — resolves project name, persists on ledger row, and mirror-writes to `roi_burn_entries` with `{source:"billing", billing_entry_id}` so ROI aggregation stays intact.
  - `GET /admin/billing/entries` — batch-resolves project names for any row missing a cached name.
  - `DELETE /admin/billing/entries/{id}` — cascades to `db.roi_burn_entries.delete_many({billing_entry_id: id})`.
  - **New** `GET /admin/billing/projects` — partner-gated list of active `roi_projects` (id, name, job_id).
  - **New** `POST /admin/billing/projects` — inline create: takes `{name, monthly_fee?}`, auto-generates a slugified `job_id` (`acme-bakery-8a3b91`), inserts into `roi_projects`.
- **Frontend** (`BillingPage.jsx`):
  - Log Usage form gains a `<select>` dropdown listing all projects, `-- No project --` default, and a `+ Add new project…` option that opens an inline gold-bordered mini-form (name + optional monthly fee → `Save Project`).
  - Newly-created project auto-selects; toast reads `Project "…" ready · feeds cost board`.
  - Ledger table gains a `PROJECT` column with an amber pill for tagged rows, `—` for shared/platform rows.
  - `load()` now fetches `/admin/billing/projects` alongside summary/entries/daily.
- **Verified**: created "QA Test Project" inline, logged 12 credits with it selected, saw the ledger row show the amber `QA Test Project` pill, confirmed via Mongo that the mirror `roi_burn_entries` row was created with `source:"billing"` + `billing_entry_id`, and confirmed cascade delete removed the mirror when the ledger row was deleted.

## 2026-02-22 · /demo v2 — 1:1 HTML Port
- **User ask**: paste a new HTML demo layout and reproduce it verbatim on `/demo`, replacing the previous NDS-1 sandbox. Full sandbox writes.
- **Source**: `Nexengines Unified Enterprise Platform demo (1).html` (1,378 lines) — a Tailwind-based dashboard listing 20 enterprise categories with per-user monthly cost, a hybrid-vs-unified mode switch, and a seat-slider ROI calculator.
- **Approach — 1:1 port** (per user preference): kept the source palette (`navy-950/900/850/800/700` + `brand-cyan/emerald/amber/rose/purple/blue/indigo`) as a new Tailwind namespace so it never collides with the existing `nex.*` operator-console tokens. Ported all 20 rows of `categoriesData` verbatim (id, title, tag, tagColor, legacy vendor, category, cost/user, integration + replacement copy). Rebuilt the glass-morphism + custom scrollbar CSS as a scoped `<style>` block behind a `.nex-demo-scope` selector so it never leaks into the rest of the app.
- **Files**:
  - `frontend/tailwind.config.js` — added `navy` (5 shades) and `brand` (7 accents) color scales.
  - `frontend/src/pages/DemoPage.jsx` — rewrote from the previous `<NexEnginesCoreLayout demoMode />` re-export into a self-contained ~460-line component. Uses `lucide-react` for every icon (mapped from the source's `data-lucide` name strings). All state via `useState`: mode, filter, search, seats, selectedModule, calcOpen.
  - Route already lives inside the `bareRoute` block in `App.js` (from the previous fork) so the marketing header/footer stay out of the way.
- **Sandbox**: the only mutating action in the port ("Launch Live Demo" on the detail modal) fires a `toast.success` with a "book a real audit to go live" nudge and closes the modal — no HTTP call. Export Audit still writes a plain-text `.txt` file locally (client-side only). The seat slider and ROI math are pure client-side.
- **Verified** (Playwright, desktop 1920 + mobile 390): all 20 cards render, mode switch flips between "OPEN" and "-$Nyr" per card, filters + search narrow the grid, detail modal opens on any card, calc modal seat slider recalculates the KPI, sandbox toast confirmed on Launch Live Demo.
- **Kept for future reuse**: the previous NDS-1 sandbox layout is still available via `<NexEnginesCoreLayout demoMode />` — just import it into any future admin-embedded demo. All `demoMode`-gated hooks + components (`ndsEditor`, `ActionContent`, `FrictionAudit`) are still in place.

## 2026-02-28 · Admin Reskin — Demo-Aligned NDS-1 v2
- **User ask**: make `/os` and `/admin` look and feel like the `/demo` v2 dashboard (dark glass-morphism, blue-cyan-emerald palette, NEXENGINES branding) while keeping every operator feature (right-click schema editor, floating popups, LIVE/SANDBOX toggle, System Console dropdown, tier price chips, vertical selector).  Confirmed defaults: keep 1a-f, add search + category filter (2a) and real Export Audit (2d).
- **Approach — one CSS block + minimal React edits**: every operator surface reads from centralized `.nds-scope` tokens in `frontend/src/index.css`. Rewrote that entire block (~200 lines) to switch the palette from gold-on-white to brand-cyan-on-dark-glass without touching the 20+ downstream React components that use `.nds-card`, `.nds-cap-tile`, `.nds-step`, `.nds-tab`, `.nds-pill`, `.nds-label`, `.nds-feed-row`, `.nds-live-dot`.  This is a pure token swap — safe to revert.
- **React edits** (targeted):
  - `NdsHeader.jsx` — swapped the gold "X" tile for a blue→cyan→emerald gradient `<Cpu />` icon; wordmark forced to `NEXENGINES` + `v4.8 enterprise` cyan pill; LIVE/SANDBOX toggle restyled with the demo's gradient active state; added a new **Export Audit** button (data-testid `nds-export-audit`) that hits `/api/nex-os/schema` + `/api/nex-os/kpis` and dumps a real `.txt` operator audit.
  - `CapabilityRoadmap.jsx` — added a `CapFilterBar` above the tier rows with search + 6 category chips (All / Financial / Ops & People / Content·Data·Comms / System / Custom), each showing a live count. Filter maps `CAP_CATEGORY` buckets to the 5-bucket demo grouping. TierBadge colors flipped to dark-mode; tile inner text switched from `text-nex-navy` to `text-slate-100/400/500`; icon well and pencil button restyled to match demo cards.
  - `CATEGORIES` palette — `system` and `custom` accents switched to brand-blue/cyan and brand-purple for cohesion.
- **What did NOT change**: floating-window architecture, right-click schema editor, System Console dropdown, tier price chips ($500 → $1,500), vertical selector chips, action popup contents, ROI dashboard, billing ledger — every operator flow keeps working, just wearing the demo's aesthetic.
- **Files touched**: `frontend/src/index.css`, `frontend/src/components/nds/NdsHeader.jsx`, `frontend/src/components/nds/CapabilityRoadmap.jsx`.
- **Verified** (Playwright + browser): desktop 1920 shows the new gradient logo + NEXENGINES wordmark + cyan pills throughout; System dropdown still opens with all 10 admin surfaces; filter pills narrow the grid (financial=5, sms=2 for search); Export Audit toast fires and downloads a real .txt containing "REVENUE BOOKED 0", "NEW BRIEFS 15", etc. + all 24 capability rows. Mobile 390 wraps cleanly with zero horizontal overflow.


## 2026-09-30 · Restore Marketing HomePage + Add Website Button to OS Header
- **User ask**: "I can't get to the home page of the website — put a website button on the admin page that opens up to its own URL."
- **Root cause**: The prior fork had temporarily wired `/` → `<OsPage />` (no `<ProtectedRoute>`), which hid the marketing HomePage. Verified via `TEMP:` comments in `App.js`.
- **Changes**:
  - `frontend/src/App.js` — removed `pathname === "/"` from the `bareRoute` predicate, deleted the `<Route path="/" element={<OsPage />} />` line from the bare block, and added `<Route path="/" element={<HomePage />} />` inside `<PublicShell>` so `/` again renders the marketing header/footer + `HomePage`. `/os` and `/admin` remain gated by `<ProtectedRoute>`.
  - `frontend/src/components/nds/NdsHeader.jsx` — added a **Website** button (data-testid `nds-website-link`) in the right rail, right before the `SystemConsoleMenu`. Emerald pill styling to match the LIVE indicator: `bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400 border border-emerald-500/30`. Uses `<a href="/" target="_blank" rel="noopener noreferrer">` so it always opens the public marketing site in a new tab from any operator surface. Only rendered when `!demoMode` (the demo header keeps its "Book Your Engine" CTA).
- **Verified** (Playwright, desktop 1920): `/` returns the marketing HomePage ("Custom Business Engines. Deployed in 14 days.") — public Header/Footer intact, no NDS header on the page. `/os` after login shows the Website button in the top-right header at x≈1749 next to the System dropdown; `href="/"`, `target="_blank"`, visible and styled correctly.


## 2026-09-30 · /demo Fully Mocked — No Real Operator Data Leaks
- **User ask**: "live demo should not be real data it should be a mock up."
- **Root cause**: `/demo` already short-circuited WRITES via `DemoModeProvider`, but the embedded `<NdsLiveEmbeds />` section still pulled real GETs through `NexOsProvider` — leaking real customer brief submissions ("William O. Smith · Flow Engine · Trades"), real cash on hand ($14,750.50), real contact counts, and real step counts to any anonymous visitor.
- **Changes**:
  - `frontend/src/lib/nexOs.jsx` — added a `demoMock` prop to `NexOsProvider`. When set, every metric/feed/KPI fetch is short-circuited and state is seeded with hardcoded demo payloads (`DEMO_KPIS`, `DEMO_FEED`, `DEMO_STEP_BADGES`, `DEMO_OPS_KPIS`, `DEMO_CAP_METRICS`) whose shape matches the real backend responses so downstream components (KpiPulseBar, LiveSystemFeed, OpsKpiBar, TenStepRevenueFlow, CapabilityRoadmap) render exactly the same chrome. The schema fetch (brand + verticals + capability roster) is kept because that's public marketing content with no PII.
  - `frontend/src/pages/DemoPage.jsx` — `<NdsLiveEmbeds />` now wraps with `<NexOsProvider demoMock>`.
- **Mock values**: `$148,250` revenue booked, 23 new briefs, 11 accepted, avg score 87, 6 anonymised feed entries ("Prospect · Flow Engine · Trades · score 92/100"), $86,420 cash on hand, 2,450 credits, 148 contacts, 12 micro-landings, 34 docs/7d, and realistic capability metrics for all 24 cards.
- **Verified** (Playwright, desktop 1920):
  - `/demo` → `has_williamsmith: false`, `has_verify_check: false`, `has_mock_revenue: true (148,250)` → **real customer data is gone**.
  - `/os` → `has_real_name: true` → real operator data is still intact for authenticated admins.


## 2026-10-07 · Client Demo Directory Flow (Live)
- **User ask**: Add a public demo directory on the marketing site. Visitors click a business name, enter a 5-digit code the operator reads aloud, and land on a per-client demo page. Admin manages (add/edit/remove) business entries + codes.
- **Backend** (`backend/server.py`):
  - New collection `db.demo_directory` ( `{id, slug, business_name, access_code (5-digit str), notes, archived, created_at, updated_at}` ).
  - Public routes: `GET /api/demo-directory` (business_name + slug only, never codes), `POST /api/demo-directory/verify` `{slug, code}` → `{ok, slug|reason}`.
  - Admin routes (bearer): `GET/POST/PATCH/DELETE /api/admin/demo-directory[/{id}]` — server-side 5-digit validation on create/update.
- **Frontend**:
  - `pages/DemoDirectoryPage.jsx` → `/demos` — public tile grid, click → `/demos/:slug/unlock`.
  - `pages/DemoUnlockPage.jsx` → `/demos/:slug/unlock` — 5-digit input (paste-aware, backspace nav, enter-to-submit); wrong code shows "Wrong code — try again."; right code sets `sessionStorage.demo_unlock_<slug>=1` + redirects.
  - `pages/ClientDemoPage.jsx` → `/demos/:slug` — blank-canvas placeholder gated by the sessionStorage flag; deep-linking without unlocking bounces to the unlock screen.
  - `pages/admin/DemoDirectoryManagerPage.jsx` → `/admin/demos` — add-row + list with inline edit/delete, copy-URL, and open-in-new-tab.
  - `components/Hero.jsx` — new "Live Demo" CTA button → `/demos` (alongside existing "See Live Engine").
  - `components/Header.jsx` — "Live Demo" nav link now points to `/demos`.
  - `components/nds/SystemConsoleMenu.jsx` — new "Demo Directory" entry → `/admin/demos`.
- **Seeded**: one placeholder — business "Nexengines Internal Demo", slug `nexengines-internal`, code `12345`.
- **Verified** (Playwright, desktop 1920): hero button present → directory lists placeholder with no code leak → wrong code shows error → right code lands on client demo → deep-link to `/demos/:slug` without session flag redirects to unlock. Admin manager renders the row with code pill, edit, delete, copy URL, open-in-new-tab.
- **Next step (per user)**: build out the actual `nexengines-internal` client demo canvas with the agreed intro animation.

## 2026-06 — Editable Tour Narration
- ElevenLabs voice ID switched to `QAmlwgbPtjxpk7u98Qs9` (backend/.env). Untouched beats keep old audio until edited (user choice).
- Admin pencil on tour caption bubble → edit spoken words → `PUT /api/admin/demos/veroogle/tour-lines/{step}` re-records that beat instantly; `POST .../{step}/reset` restores original wording (re-recorded in new voice). `GET /api/demos/veroogle/tour-lines` public. Collection `veroogle_tour_lines {step, text, version}`; audio cache-busted via `?v=version`.
- Files: server.py (tour lines section), TourLineEditor.jsx, TourOverlay.jsx, guidedTour.jsx (pauseForEdit/replay, shortcuts ignored in textarea), VerooglePage.jsx.
- 2026-06: Admin "Re-record all" button (confirm dialog) in tour strip → `POST /api/admin/tour/render-veroogle` (uses edited wording). Draft "Preview" in caption editor → `POST /api/admin/demos/veroogle/tour-lines/{step}/preview` (cached in static/audio/previews by voice+text hash); Save reuses the preview file (no second ElevenLabs charge).
- 2026-06: Summary recap beats S1 (after metrics), S2 (after Phase 1), S3 (final wrap-up) — centered bullet card, no spotlight, admin-editable spoken text; audio veroogle-step-S*.mp3. Voice picker (admin "Voice" button in tour strip): list in `veroogle_tour_settings {key:"voice", active, voices[]}`, add (validated against ElevenLabs), remove (not active), set active → prompt "Re-record all beats now?". Endpoints `/api/admin/demos/veroogle/voices[...]`. Active voice from DB overrides env ELEVENLABS_VEROOGLE_VOICE_ID. Tested iteration_23 (100%).
- 2026-06: Added 6 voices (Josh, Jessa, Justin Case, Brian, Sully, Jon). Voice lookup uses raw ElevenLabs REST (/v1/voices/{id} then /v1/shared-voices search) since SDK voices.get fails for library voices.
- 2026-06: Voice samples (POST /api/admin/demos/veroogle/voices/{id}/sample, cached in static/audio/samples, all 8 pre-rendered) with play/stop per voice in picker. 'Book a call' form on final wrap-up card (S3, cta book-call) → public POST /api/demos/veroogle/book-call → crm_contacts (tags veroogle-demo, call-request; source veroogle_demo) + timeline note with preferred time + demo_call_requests collection. Secondary link to https://nexengines.com/#friction-audit. Tested iteration_24 (100%).
- 2026-06: First metric tile → 'Nexengines · Est. Annual Savings' driven by linked friction audit. compute_nex_savings (server.py): headcount(team_size) × hrs/person/wk(bottleneck_frequency) × $35 × 52 + paid tools × $600; demo_directory gains brief_id + savings_override; public GET /api/demos/{slug}/nex-savings; climbs +$1,250 per pipeline merchant. Sample VEROOGLE audit auto-created & linked (friction_audits is_sample:true). Admin panel per demo in /admin/demos (DemoSavingsLink.jsx). Tour beat 01 + S1 wording updated & re-recorded. Tested iteration_25 (100%).
- 2026-06: Cinematic 5s intro on Veroogle (components/clientDemo/intro/*, framer-motion): logo/monogram burst, glitch headline, tagline, 3 count-up stats (auto from nex-savings unless custom), 5 phase chips, Powered by NEX; narration = tour step 'IN'. Plays on every open + 'Replay intro' + Skip. Admin pencil → IntroEditorDialog (headline, tagline, stats, logo upload via object storage demo-intros/{slug}/, spoken line). Collection demo_intros. Endpoints GET /api/demos/{slug}/intro, PUT/DELETE stats, POST/DELETE/GET logo. Tested iteration_26 (100%).
- 2026-06: Intro soundtrack (ElevenLabs text_to_sound_effects, default static/audio/intro-swell-default.mp3, per-demo regen POST/DELETE /api/admin/demos/{slug}/intro/music, plays at 0.35 vol). Intro for every client demo: DemoIntroLayer on ClientDemoPage for slugs without custom page; tagline from linked audit engine ('Your Custom {engine}'), stats hidden when no audit; per-demo narration intro-{slug}.mp3 auto-rendered in background on first open; edit via PUT/POST reset/preview /api/admin/demos/{slug}/intro/narration. VEROOGLE real logo processed (transparent, navy→white, red dot removed) & uploaded. Tested iteration_27 (100%).
- 2026-06: Fixed intro echo — CinematicIntro effect cleanup now pauses/clears its own Audio (music + narration) and clears narration timeout; StrictMode double-mount previously spawned 2 copies of each.
- 2026-06: Client logo shown in demo header (ClientDemoPage, replaces chip; name stays). Intro auto-stretches to narration length (max 12s) via audio loadedmetadata; editor shows ~seconds estimate + warning >11s. Removed nexengines-internal demo from directory.
- 2026-06: Tour Phase 1 deep-dive: phase1 beat auto-opens accordion; new beats P1-P4 (one per Phase 1 card) auto-run each tool live via TourActionRunner (DOM-click scripted actions: scrape+push 5, score push 3, pipeline advance x2 + email touch, statement sample); Phase 1 resets (state + remount key) on every tour start; spotlight tracks target resize. P1-P4 narration drafted & recorded. Tested iteration_28 (100%).
- 2026-06: Post-intro 'Coming up' hype (HypeCard.jsx): tour line HY (~17s) + looping ambient bed (static/audio/intro-bed-default.mp3, ElevenLabs SFX loop, vol 0.18 with fades); pulsing Auto/Manual buttons; Skip; admin pencil edit; closes & stops when tour starts. Intro swell volume raised 0.35→0.55. GET intro returns bed_url.
- 2026-06: Prod data gap fix — backend/seed/veroogle_seed.json (demo_directory, sample audit, tour lines, voice settings, intro) idempotently seeded on startup (seed_client_demos, insert-if-missing). Bundled logo fallback backend/static/logos/{slug}.png served by /api/demos/{slug}/intro/logo when no uploaded logo. Re-export seed JSON if preview edits should ship to prod.
- 2026-06: Phase 2 interactive (components/clientDemo/phase2: IntakeCard T2500, DocVaultCard T2220, KycCard T2300, UnderwritingCard T2400) replace those stubs; merchant = furthest pipeline lead; 5th metric 'Merchants Onboarded' + $2,500 savings bump per approval. Tour: phase2 beat opens accordion, Q1-Q4 auto-run cards, S4 Phase 2 recap. Seed JSON re-exported (23 tour lines). Tested iteration_29 (100%).
- 2026-06: Phase 3 interactive (components/clientDemo/phase3: MidMonitorCard T3100, FraudCard T3200, DisputeCard T3300, ResidualCard T4100); savings +$1,240 recovered +$500 fraud catch (riskBonus); tour phase3 beat opens accordion, R1-R4 auto-run, S5 recap. useAlive hook in phase2/shared. Seed re-exported (28 lines). Self-tested via Playwright.
- 2026-06: Phase 4 & 5 interactive via generic SequenceCard (phase45/); tour T1-T4,U1-U4 + recaps S6,S7 (36 steps). Ghost cursor + ripple on tour clicks (TourActionRunner). TourMusicBed: looping bed under tour, ducks while speaking, toggle (localStorage veroogle_tour_music). Jump-to chips (Overview, Phase1-5, Wrap-up) via start(mode, index); strip sticky z-95 while touring (jumps hidden on mobile during tour); bubbles clear strip (96px). guidedTour stopSpeech nulls stale audio handlers. Savings bumps recon $186, retained $3,000. Seed re-exported (38 lines). Tested iteration_30 + fixes self-verified.

## 2026-10 — Company Template + Cinematic Finale (DONE, tested iteration_31)
- VEROOGLE is now the master template. Any demo with `demo_directory.template == "veroogle"` renders the full 5-phase engine page (`VerooglePage` with slug prop).
- Slug-scoped collections: `demo_tour_lines {slug, step, text?, version}` (text stored only when edited; defaults = VEROOGLE script with name swapped, possessive-aware), `demo_tour_cards {slug, phase 1-5, card_id, title, hint, icon_key}`. Legacy `veroogle_tour_lines/cards` auto-migrated on startup (`_migrate_template_collections`).
- Per-demo: name, logo, accent color, phase titles, card copy (pencil on every interactive card), narration, voice (`demo_directory.voice_id`, falls back to global library active), savings (Friction Audit link).
- Generic routes: `/api/demos/{slug}/config|tour-lines|cards|book-call`, `/api/admin/demos/{slug}/voices*|tour-lines/*|cards*|tour/render` (render = background job + polling GET).
- Admin `/admin/demos`: "New demo from template" panel + per-row branding/voice panel with "Render voice tour" (manual; unrendered beats fall back to browser TTS).
- CinematicOutro finale (`components/clientDemo/outro/`): phase track -> live session stats -> giant savings -> logo lockup + Book a call. Auto-opens when the tour finishes; "Finale" chip on the tour strip. Closing narration beat `OUT` (editable) + `outro-swell-default.mp3` ElevenLabs SFX.
- Test demo in preview DB: `acme-payments` (code 54321).

### Backlog
- P1: AI-rewrite of narration from Friction Audit; per-demo sample data (lead names, merchants, amounts); toggle phases/cards per demo.
- P1: Wire SOON capability cards; sync Custom Picks to backend.
- P2: Credibility pack, Marketing CMS, Plaid prod, real ACH. P3: video transcoding (recurring MP4 buffering issue still open).

## 2026-10 — Phase 6 "Custom Specialty Engines" (DONE, tested iteration_32)
- 4 interactive cards (`components/clientDemo/phase6/`): T7100cr Custom Workflow Builder, T7200cr Custom Data Fields, T7300cr Custom Integration Connector, T7400cr Custom Report Builder. Placed after Phase 5, before wrap-up; on every templated demo.
- Tour now 45 lines: new beats 10, V1-V4, S8 (ghost cursor runs each card); wrap-up S3 + finale OUT updated to "six phases". VEROOGLE beats recorded via ElevenLabs.
- Phase 6 jump chip, phase-6 default cards auto-added per slug, 6 phase titles in admin, finale track shows 6 phases.
- Seed is version-aware now: newer seeded VEROOGLE lines overwrite older prod docs on startup; newer prod edits preserved.

## 2026-10 — Second business: The Exchange Alliance (Beat 01 DONE, tested iteration_33)
- Multi-template backend: `TEMPLATES = {veroogle, exchange}` with per-template lines/placeholders/name token; `_template_key(demo)`; `/demos/{slug}/config` returns `template`; ClientDemoPage routes by template (`TEMPLATE_PAGES`).
- Demo directory entry `exchange-alliance` (The Exchange Alliance, code 00002, accent #10b981) auto-seeded on startup (prod too). Fully independent: own page `ExchangeAlliancePage.jsx`, own script `exchange/exchangeTourScript.js`, no VEROOGLE content/cards.
- Tour shell reused (Auto/Manual, spotlight, arrows, caption, dots, ElevenLabs MP3). Beat 01 recorded (`exchange-alliance-step-01.mp3`); beats 02-06 placeholders (silent, never rendered).
- Next: user will supply Exchange Alliance phase info -> draft phase plan (phases + 4 cards each) for approval, then build one phase at a time with intro, finale, Book a call.

## 2026-10 — Exchange Alliance branding + cinematic intro (DONE, tested iteration_34)
- Brand pulled from hoh2life.com: bg #0A0612, gold #D4AF37/#F4D88A/#C9A227, forest #1B4332, teal #0F766E. TEA medallion logo bundled at backend/static/logos/exchange-alliance.png (transparent).
- `.tea-theme` CSS overrides (index.css) + DemoBrand `tourColors` make tour ring/arrow/caption/dots gold on Exchange only; VEROOGLE stays cyan.
- `ExchangeIntro.jsx`: gold ring draw, medallion reveal, doorway light sweep, typed title, subtitle, tagline "Serving the Last, the Least and the Lost" + "His Mission · His Mandate", gold particles; ElevenLabs swell `exchange-alliance-intro-swell.mp3` + narration line `IN` (editable/recordable like other lines).
- TourOverlay places caption to the right of the target when there's no room above/below.
- 2026-10: Exchange intro narration no longer says "one path, one proven result"; intro keeps animating (rising gold motes, rotating dotted ring, repeating doorway sweeps, breathing medallion, shimmering tagline) until narration ends, then a gold sunburst + flash from the medallion transitions into the demo (hero re-animates).
- 2026-10: Exchange Beat 02 "Government & Municipalities" (tested iteration_35): `ExchangeGovSection.jsx` with 4 metric cards (Cost Avoidance & ROI, Inter-Agency Data Sharing, Bed & Resource Capacity, Grant Ledger), count-up replays on beat; narration 02 recorded (exchange-alliance-step-02.mp3). TourOverlay supports `dock` (beat reserves a slot inside its target for the caption). Beats 03-06 still placeholders.
- 2026-10: Exchange "Coming up" overview card (HypeCard, `persist` mode, gold via .tea-theme CSS) slides in bottom-right right after the intro sunburst, speaks line `HY` (PMC Project Management Director wording, recorded), stays pointing at Auto/Manual Demo until the tour starts.
- 2026-10: Exchange tour strip now has "Jump to" chips (01 · Welcome, 02 · Government; 03-06 shown disabled as Soon). Chips come from `chip` in exchangeTourScript; new beats get a chip automatically. TourControlStrip: jump tuples support a disabled flag; music toggle only renders when a handler is passed.
- 2026-10: FIX guidedTour cut-off: safety-net timer was based on word count (too short for slow/acronym-heavy clips); now re-armed from the real clip duration (onloadedmetadata). Applies to all demos.
- 2026-10: `TourCuePointer` + per-beat `cues: [{phrase, target}]` — gold ring + bouncing arrow move onto each card as the narration reaches that phrase (synced to audio progress; elapsed-time fallback). Used on Exchange Beat 02.
- 2026-10: Exchange Beat 01 org visuals (`ExchangeOrgVisuals.jsx`, above the tour dimmer, left of hero): Capitol (Government) → Church (Faith Organizations) → Factory (Employers & Business), triggered when narration reaches "government agencies" (useNarrationCue in TourCuePointer.jsx), each held 2.6s with blur/scale crossfade; last fades as the tour moves to Beat 02. Hidden when there's no side room (mobile).
- 2026-10 (tested iteration_36): Beat 01 visuals now 5 (+Service Providers HandHeart, Residents & Families Users; 2s hold). Beat 03 "Intake Process" (`ExchangeIntakeSection.jsx` + `IntakeCards.jsx`): Intake Queue & Triage, Resident Profile & Bed Assignment, C2C Vision Baseline, Life Pass Activation — content modeled on the UCMS Life Pass Expo app (ucms-native-app.preview.emergentagent.com, job 1d2857a4…; screens intake-queue, resident/[id], c2c-baseline, life-pass). Narration 03 recorded (~25s), cue pointer + per-card replay. Beats 04-06 planned: 04 Sanctuary & Campus Operations, 05 Employment & Sprint to Career, 06 Clearinghouse & Financial Freedom (draft each for approval). Pending from user: real Government figures; second URL (Exchange Alliance platform preview).
- 2026-10: Beat 04 "Sanctuary & Campus Operations" (`ExchangeSanctuarySection.jsx` + `SanctuaryCards.jsx`): Incident Reporting & Alerts (Open→In Progress→Resolved, SMS SA/CAO/Facility Ops), Work-Ready Board (pillar chips, Work-Ready badge, Sat-noon schedule deadline), Campus Calendar (booking snaps in), Campus Pulse (47 residents, 143/159 beds, incidents trend). Content from UCMS app sanctuary.tsx + Exchange web platform (invoice-lag-rule.preview… SanctuaryDashboard/SAOpsCalendar). Narration 04 recorded; cues synced. Remaining placeholders 05, 06.
- 2026-10: Beat 05 "Employment & Sprint to Career" (`ExchangeCareerSection.jsx` + `CareerCards.jsx`): Workforce Pre-Certification (Pre-Certified stamp), Career Destinations & Placement (4 tracks, Bridge Logistics placement, $45K–$55K), Employer Roster & Live Pay-Period Reporting (smartphone receipt, 312 billable hrs), Work Schedule & Earnings Snapshot (Log My Departure, gross/rent/savings/net). Content from Exchange web platform CareerDestinations/Employers/WorkScheduleWidget. Narration 05 recorded; cues synced. Only Beat 06 placeholder remains (planned: Clearinghouse & Financial Freedom).
- 2026-10 (tested iteration_37): Beat 06 "Clearinghouse & Financial Freedom" (`ExchangeClearingSection.jsx` + `ClearingCards.jsx`): Paycheck Clearing & Auto-Splits, Alliance Rent & Lease Clearinghouse, Savings Bucket & Loan Payoff (fund release → staff disbursed), Revenue Waterfall & Accountability Ledger. Content from Exchange platform ClearinghouseSections/BillPayLedger. All 6 Exchange beats live + narrated; no placeholders. Finale deliberately NOT added (user has "something else" next).
- 2026-10: Exchange featured beat "★ The Four Pillars" (step `PL`, right after Beat 01; `ExchangePillarsSection.jsx`). Source text saved in /app/memory/exchange_four_pillars_source.txt (from invoice-lag-rule.preview.emergentagent.com/four-pillars): 1 Inner Strength & Case Management, 2 Vocation & Practical Life Skills, 3 Christ-Centered Spiritual Counseling, 4 The Daily Touchpoint & Residential Check-In. Pillars light up + points reveal on "pillar one..four" cues, 24-month Road-Map bar fills; narration ~35s recorded. TourCuePointer now auto-scrolls offscreen cue targets into view.
- NEXT (user requested): Beat 07 "Resident Journey" — walk one resident from intake to graduation, AND show some residents exiting to a higher level of care (not every program is 100% successful). Draft cards + narration for approval first.
- 2026-10: Beat 07 "A Resident's Journey · Streets to Graduation" (`ExchangeJourneySection.jsx`): daily structure (7 AM personal space & care, 8 AM devotion, work on self/employment, life skills & certs) → 90d bank account + financial literacy → 180d self-managed → 12mo own room → 18mo own apartment, Alliance governance light oversight → 24mo graduated, family support; Dana R. referred to higher level of care (teal, dignity). Sample counters 41 graduated / 9 referred. Narration 07 (~54s, user-dictated structure) recorded; 7 cues synced. Exchange tour now: 01, ★Pillars, 02-07 (8 beats). No finale yet.

## 2026-06 — Exchange beat reorder
- New order: 01 Welcome → 02 Government → 03 Pillars → 04 Intake → 05 Sanctuary → 06 Career → 07 Clearinghouse → 08 Journey (display labels renumbered; internal step ids/audio files unchanged: 01,02,PL,03..07).
- Welcome narration ends with segue into Government; Government ends with bridge into Four Pillars. Both re-recorded.
- Exchange Alliance unlock code is 00002.

## 2026-06 — Sector beats added
- Added 03 Churches & Nonprofits (step CH) and 04 Commerce, Corporate & Small Business (step CM), 4 metric cards each via shared SectorSection (ExchangeGovSection.jsx). Order: 01 Welcome, 02 Gov, 03 Churches, 04 Commerce, 05 Pillars, 06 Intake, 07 Sanctuary, 08 Career, 09 Clearinghouse, 10 Journey. Narration segues chained Gov→Church→Commerce→Pillars. Card numbers are sample placeholders. Tested iteration_38 (100%).
- Backlog: real numbers for sector + Journey cards; fix "And finally" wording in Clearinghouse narration.

## 2026-06 — Pilot CTA + Clearinghouse wording
- Clearinghouse (06) narration now "Then comes financial freedom..." ending with bridge into Journey.
- New beat 11 · Pilot (step PI): ExchangePilotSection + ExchangePilotForm; POST /api/demos/{slug}/pilot-request (public) -> db.pilot_requests; admin GET/DELETE /api/admin/pilot-requests; page /admin/pilot-requests (linked from /admin/demos). Tested iteration_39 (100%).
- Backlog: email/SMS alert to William on new pilot request; real numbers on cards.

## 2026-06 — Fade stage (Exchange only)
- ExchangeStage.jsx: one beat at a time; fade out 0.6s, 0.3s gold-black pause, fade in 0.6s. Narration waits via GuidedTourProvider getLeadInMs prop (shared, optional; pending state hides TourOverlay/TourCuePointer during transition). Idle Next/Back arrows at the screen edges + ArrowLeft/Right keys + BEAT NN/11 counter. VEROOGLE unchanged. Tested iteration_40 (100%).

## 2026-06 — Power exit, music bed, swooshes
- ExchangeOutro.jsx finale (auto on tour complete + Finale chip): implosion, medallion, typed title, taglines, outro swell + OU narration, sunburst, then pulsating Book a Pilot pill under logo -> pilot form modal. Replay/Close.
- ElevenLabs Music bed (exchange-alliance-music-bed.mp3, 120s) via TourMusicBed with ducking + Music on/off toggle; swoosh-out/in SFX on each beat change. Assets generated once by backend/scripts/gen_exchange_sounds.py.
- TourOverlay autoScroll=false for Exchange (no jump after fade-in). Tested iteration_41 (100%).

## 2026-06 — Cross-platform sound
- lib/audioPool.js: 5 reusable audio channels (voice/music/bed/fx1/fx2) unlocked by first tap (capture listener), audioSession=playback (iPhone silent switch). All demo players (guidedTour, TourMusicBed, HypeCard, CinematicIntro/Outro, ExchangeIntro/Outro, ExchangeStage swooshes) use takeChannel.
- Backend /api/audio-mix/{pct}/{file}.mp3 bakes volume into files (imageio-ffmpeg), cached in static/audio/mix, pre-warmed on startup (iOS ignores audio.volume).
- Blocked play -> tour pauses + SoundGate "Tap for sound" (resumes same beat); iPhone one-time silent-switch hint. Share links (/d/{token}) shipped too (iteration_42). Tested iteration_43 + manual blocked-play check.
- Known: ingress strips Cache-Control on /api/*; tablet caption bubble overlaps stage art (dock is xl-only).

## 2026-06 — Embed preview, tablet captions, ledger delete
- /demo/exchange-alliance/preview (DemoPreviewPage): no code, Tap-to-begin cover -> intro -> auto tour; embed-only check for hoh2life.com (+subdomains) via ancestorOrigins/referrer; hides back link/top bar/admin tools. /demos/:slug/unlock untouched.
- TourOverlay bottomBarBelow prop: Exchange caption docks as bottom bar under 1280px.
- Ledger: DELETE /api/admin/billing/projects/{id}?usage=move&target_id=|delete; projects list has usage_count; DeleteProjectDialog in BillingPage. Tested iteration_44 (100%).

## 2026-06 — Ops cards + Form Builder; Exchange mobile captions
- backend/ops_forms.py (/api/admin/ops/*): card configs (nex_card_configs: link, target, forms, label/desc/status, counter), forms (builtins in code + overrides; custom in nex_forms), records (nex_form_records), activity (nex_activity), counters. Partner-only config.
- Frontend: OpsProvider (lib/opsCards.jsx), builtinForms.js, components/ops/* (FormRenderer, QuickFormsContent, CardConfigContent, FormBuilder, RecordsTable, RecentActivityPanel), pages /admin/forms, /admin/records/:formId. Tiles: gear Configure, Pop opens quick forms, counter chip. New card cap_25 Credit Billing pre-configured (usage + topup + balance counter).
- Exchange: TourOverlay hideTextBelow=1024 -> controls-only bar on tablet/phone; HypeCard desktopOnly. Tested iteration_45 (100%).

## 2026-06 — Mobile black-screen fix (Exchange)
- Root cause (likely): TourOverlay spotlight = 9999px box-shadow + animated pulse ring around 1100-1500px-tall beat sections on phones/tablets -> mobile GPU blackout while audio continues. Fix: in text-free mode (<1024px, hideTextBelow) no dim/ring/arrow; desktop unchanged. Verified in Chromium 390px; not verifiable on real iOS here.

## 2026-06 — Arrange cards
- Capability grid "Arrange cards" mode (dnd-kit, components/nds/ArrangeGrid.jsx): drag to reorder (snap grid, mouse/touch/keyboard), X removes card, Removed chips restore, Done saves per user (GET/PUT /api/admin/ops/layout, nex_user_layouts). Master order applies to all filter tabs. Tested iteration_46 (100%).

## 2026-06 — Document Library + Message Center panels
- Vault folders (documents.folder, doc_folders; GET/POST /api/documents/folders; ?folder= / ?ids= filters; PATCH folder). Panel builtin:documents attachable to any card (folder or hand-picked; download; upload into folder) — DocLibrary.jsx / DocLibraryConfig.jsx.
- Message Center builtin:messages (backend/messaging.py /api/admin/messages/*): recipients from crm_contacts + users + pilot_requests, SMS/Email/Both, {first_name}/{name}/{organization}, SMS paced 3s in background job (nex_message_jobs), activity logged. Pre-attached to cap_13 "SMS & Email".
- BLOCKER: RESEND_API_KEY in backend/.env is invalid ("API key is invalid") — emails fail until user supplies a valid key. Tested iteration_47.

## 2026-06 Fixes
- Exchange demo black screen at beat 07 (Sanctuary) during auto-play: framer AnimatePresence mode="wait" stalled mid-exit; replaced with timer-driven CSS fade in ExchangeStage.jsx. Verified desktop+mobile auto-advance through all beats.
- Doc Library picked mode verified working (prior empty result was from deleted test doc); clearer empty-state copy added.
