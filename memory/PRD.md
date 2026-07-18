# NEX — Product Requirements Document

## Original Problem Statement
Build a premium marketing/landing page for **NEX (Nexus Enterprise X-Engine)** — a "Custom Business Engine" agency operating as the digital infrastructure arm of **Learning Institute For Empowerment LLC (LIFE)**, founded by William O. Smith. Position: "Operational Architect" — not a web developer. Speed is the moat: 14-day deploys vs. 4-month traditional. Sell three engine templates (Flow / Booking / Capital) at $3.5K–$12K per build plus $499–$1,499/mo retainer. Flagship case study: The Exchange Alliance — first NEX Engine deployed for The Life Foundation, saved county $500K+.

## Architecture
- **Frontend**: React 19 + Tailwind + Framer Motion + Sonner (toasts) + Lucide icons. Fonts: Playfair Display (serif head) + Manrope (body) + JetBrains Mono (technical). Palette: navy #0B0F19, silver #E2E8F0, gold #D4AF37.
- **Backend**: FastAPI + Motor (async MongoDB). Routes prefixed `/api`.
- **Storage**: MongoDB `friction_audits` collection.
- **Email**: Resend (graceful fallback if `RESEND_API_KEY` empty).

## User Personas
1. **Primary — SMB Owner (Trades / Service / Retail):** Business bleeding money via paper, texts, spreadsheets. Wants a custom engine deployed fast without a $200K SaaS commitment.
2. **Secondary — Partners / Consultants:** Referring peers into the NEX pipeline via LIFE's institutional credibility.
3. **Founder (Admin) — William O. Smith:** Receives lead alerts; needs a low-friction way to convert prospects.

## Core Requirements
- Static branded landing page (11 sections)
- LIFE parent brand lockup (logo + wordmark + "Powered By" line)
- Interactive Flow Engine live demo (inventory ledger + field log + supplier price-check)
- Multi-step Friction Audit (4 steps) with on-screen friction report
- Resend email delivery (owner alert + prospect confirmation)
- Mongo persistence of every audit
- All interactive elements carry `data-testid` attributes

## What's Been Implemented (Session · 2026-01-18)
- ✅ Full 11-section landing page (Header, Hero, TrustBar, EnginesMatrix, LiveDemo, CaseStudy, EmpowermentTimeline, Pricing, FrictionAudit, Founder, Footer)
- ✅ Custom NEX wordmark component with slanted gold "X"
- ✅ Interactive Flow Engine demo (5 SKUs, KPI stats, rotating field log, 4 supplier price-check)
- ✅ Multi-step Friction Audit form with step indicator, validation, Framer Motion transitions
- ✅ Backend `POST /api/friction-audit` — engine recommender + friction score (40–98) + Resend dispatch (graceful no-key fallback) + Mongo persistence
- ✅ Backend `GET /api/friction-audit` — audit list endpoint (for future dashboard)
- ✅ Pricing tiers: $3.5K–$5K / $8.5K–$12K / $499–$1,499/mo retainer
- ✅ Case study: The Exchange Alliance / LIFE Foundation / $500K+ county savings
- ✅ Founder section with William O. Smith full bio, Build/Educate/Recycle philosophy, stat grid
- ✅ Sonner toast + smooth-scroll nav + sticky glassmorphism header
- ✅ 100% pass on backend + frontend testing agent (iteration_1)

## Backlog / Next Actions
### P0 — Ship-critical
- [ ] User provides `RESEND_API_KEY` + verified sender domain to enable live lead emails
- [ ] User provides real `OWNER_EMAIL` (currently placeholder `william@nexengines.com`)

### P1 — High-impact
- [ ] Owner dashboard at `/admin` (authenticated) to view + filter friction audits
- [ ] Booking Engine + Capital Engine mini-demos to match Flow Engine
- [ ] Real Wired SC testimonial + before/after numbers
- [ ] Calendar embed (Cal.com / Calendly) on the result screen for instant booking

### P2 — Enhancements
- [ ] Blog / Case Study index route for SEO
- [ ] `/partners` page for referral program
- [ ] PDF export of the friction report auto-generated post-submit
- [ ] Google Analytics / Plausible + conversion tracking
- [ ] robots.txt + sitemap.xml + Open Graph meta

## Known Deviations / MOCKED Items
- **Resend integration is INSTALLED but INACTIVE** until user provides RESEND_API_KEY. Currently returns `email_sent: false` and logs `[EMAIL SKIPPED]`. Everything else (persistence, engine matching, friction scoring) works live.
- Founder image is a stock photo placeholder — replace with William's real photo when ready.
- Wired SC results in Hero stat grid use the confirmed $500K Exchange Alliance number; real Wired SC-specific numbers TBD.
