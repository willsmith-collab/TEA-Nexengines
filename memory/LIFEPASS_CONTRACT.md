# Life Pass app (Emergent job 1d2857a4-bfc1-4301-93e2-7e20fd929674, Expo) ↔ TEA cutover contract
App base URL today: https://exchange-landing.emergent.host/api (secrets API_BASE_URL / EXPO_PUBLIC_API_URL in the Life Pass job).
NOTE: exchange-landing.emergent.host is an Emergent subdomain → cannot move to the new deployment. Cutover = change those secrets to
https://<new-live-domain>/api/lp (compat layer prefix). hoh2life.com custom domain can also be moved (old web bundle used it).
Auth styles: portal token ?token=rp_… (old tokens imported hashed → still valid) · staff Bearer JWT · service JWT (staff account).

## Phase 1 — DONE (resident_engine/lifepass.py, /api/lp)
POST /lp/auth/login, GET /lp/auth/me · GET /lp/portal/resident/me · GET /lp/portal/resident/campus-status ·
POST /lp/portal/resident/leaving-campus {destination, expected_return, note, lat, lng, geo_accuracy} · POST /lp/portal/resident/return-to-campus ·
GET /lp/admin/campus-checkout/recent?limit= · (+ staff card: /board, /history). Data: re_campus_checkouts (1,430 imported), scripts/legacy_lifepass.py.

## Still to build (compat paths under /api/lp, map onto new engines)
- Auth: POST /auth/login-pin {identifier, pin} (new site has no PIN login) · GET /residents/{rid}/portal-token · GET /partner-invites?mine=true
- Portal reads: /portal/resident/roadmap, /milestones, /weekly-agenda, /investment · GET /residents/{rid}/portal-visits
- C2C baseline: GET/POST /portal/resident/c2c-baseline · GET /c2c/questions · GET /residents/{rid}/milestones · PATCH /milestones/{mid}/step ·
  POST /residents/{rid}/c2c-baseline/generate-goal (Gemini)
- Weekly check-ins: GET /checkin-questions/{week}, /spiritual-questions/{week} · POST+GET /residents/{rid}/ambassador-checkin(s), spiritual-checkin(s)
- Homework/STS: GET /portal/resident/homework · POST …/homework/{id}/submit {reflection_notes} · GET /portal/resident/sts-assignments ·
  POST …/sts-assignments/{id}/submit {selected_option_id, reason} · GET /sts/homework, /sts/pillar-assignments, /sts/pillars,
  /sts/residents/{rid}/queue · POST /sts/residents/{rid}/pillar-assignments · POST /admin/sts/homework/create · POST /sts/homework/{id}/status ·
  DELETE /sts/homework/{id} · POST /sts/pillar-assignments/{id}/staff-response
- Calendar/schedules: GET/POST/PATCH/DELETE /residents/{rid}/calendar-events[/{id}] · GET/POST /portal/work-schedule (+ employer-picklist) ·
  GET /schedules/employment/{rid} · PATCH …/day/{day} · POST …/copy-last-week
- Availability: /availability/people, /week, /candidates, /book, /blocks, /blocks/{id}/remove, /clone-weekly
- Room ready: GET/POST /portal/resident/room-ready · POST /sanctuary/room-ready/{rid}/result
- Finances: /portal/resident/financials/v2, /savings, financials/paychecks|baseline|expenses|pay-down-arrears · /portal/savings/withdrawal-history,
  request-withdrawal · /admin/savings-withdrawal-requests (+approve/deny/void) · /residents/{rid}/financial/invoice-ledger, employment,
  paychecks/{id}/mark-paid|funds-received|dismiss|undismiss, manual-redistribute · /finances/clearinghouse, pending-vendor-checks
- Memos: /portal/resident/memos (+reply) · /admin/residents/{rid}/memos · /admin/resident-memos/feed (+reply/archive) · /admin/staff-memos
- Residents/staff: /residents, /residents/{rid} (PATCH, pillar-lead, readiness, vocational-sprint), notes CRUD, demerits (+catalog, batches sign),
  /users/directory, POST /users, /residents/stats, /dashboard/cards, /admin-feed/events, /intake-submissions, /work-orders
- Sanctuary: /sanctuary/incidents (+resolve, resolution-notes, archive), PATCH /sanctuary/work-ready/{rid}, /properties, /sanctuary/weekly-compliance
- Landlord portal: /landlord-portal/labor-invoices|invoices|reimbursables|labor-invoice-vendors|all-active-residents|labor-invoice-prefill,
  POST labor-invoices, {collection}/{id}/mark-paid, labor-invoices/{id}/void, reimbursables CRUD, {collection}/{id}/pdf

## Phase 2 — DONE (2026-06): resident_engine/lifepass_portal.py + lifepass_house.py (+ close/overdue in lifepass.py)
Resident (token): GET /lp/portal/resident/homework · POST …/homework/{id}/submit · GET …/sts-assignments · POST …/sts-assignments/{id}/submit ·
GET …/memos · POST …/memos/{id}/reply · GET …/roadmap · GET …/milestones · GET …/weekly-agenda · GET/POST …/room-ready
Staff: GET /lp/residents/{rid}/calendar-events (read only) · POST /lp/sanctuary/room-ready/{rid}/result · GET /lp/checkin-questions/{week},
/lp/spiritual-questions/{week} · POST+GET /lp/residents/{rid}/ambassador-checkin(s), spiritual-checkin(s) · POST /lp/admin/campus-checkout/{id}/close
Data: re_room_ready (697 imported), re_weekly_checkins (5), re_weekly_checkin_questions (weeks 1 & 6 from old submissions; other weeks fall back
to week 1), scripts/legacy_lifepass_house.py. Response shapes are best-guess from old data — confirm with the Life Pass job agent.

## Phase 3 — DONE (2026-06): lifepass_calendar.py, lifepass_money.py, lifepass_staff.py (+ lp_common.py helpers)
All writes call the web engines' own route functions (same rules). Mixed auth on calendar: ?token=rp_… (must own rid) OR staff Bearer.
- Calendar: GET/POST /lp/residents/{rid}/calendar-events · PATCH/DELETE …/{eid}. Body {title,start_time,end_time,event_type?,location,notes};
  event_type = scheduler key or alias (appointment, court, work, personal, class, volunteer, church, fitness, other). Clash → 409
  detail {code:"conflict", message, conflicts[], can_override:false} (no override from the app). Residents edit/delete only events with
  created_by_resident_id == rid (each event returns can_edit). DELETE = scheduler cancel.
- Money (token): GET /lp/portal/resident/financials/v2 · GET /lp/portal/resident/savings · GET+POST …/financials/paychecks (self-report →
  pending_verification; no split → all checking, staff fix before verify) · GET+POST+DELETE …/financials/expenses[/{id}] (fin_resident_expenses,
  amount+category+note, no photos) · GET /lp/portal/savings/withdrawal-history · POST /lp/portal/savings/request-withdrawal (≤ available).
  Staff: GET /lp/admin/savings-withdrawal-requests?status= · POST|PATCH …/{id}/approve|deny|void (Finance Engine rules; money moves on approve)
  · GET /lp/residents/{rid}/financial/expenses.
- Staff (Bearer): GET /lp/residents?status=active&q= · GET /lp/residents/{rid} · GET+POST /lp/residents/{rid}/notes · PATCH/DELETE …/notes/{nid}
  · GET /lp/demerits/catalog · GET+POST /lp/residents/{rid}/demerits · GET+POST /lp/sanctuary/incidents · POST|PATCH …/{iid}/resolve (SA)
  · GET /lp/schedules/employment/{rid}?week_start= · GET /lp/portal/work-schedule?token= (work-category scheduler events by day).
Not built: login-pin, baseline, pay-down-arrears, work-schedule writes (PATCH day / copy-last-week) — shifts are added via calendar-events.

## PIN sign-in — DONE (2026-06): resident_engine/lifepass_pin.py
POST /lp/auth/login-pin {identifier, pin}: identifier = mobile phone (any format; residents matched via HMAC mobile_phone_hash) or staff email/phone.
Resident → {kind:"resident", token:"rp_…" (portal_tokens source=pin_login), resident{…}} · Staff → {kind:"staff", token: JWT, user}. Wrong → 401,
5 wrong per identifier → 423 for 15 min (lp_pin_attempts). Staff manage: GET/POST/DELETE /re/residents/{rid}/lifepass-pin {pin(6 digits), phone}.
Setting/removing a PIN signs out PIN sessions; issuing a new magic link no longer signs out PIN sessions; staff "Revoke" link revokes all.
Switch-over: scripts/legacy_lifepass_pins.py (auto-run by legacy_bulk_residents.py) imports old resident phones + old staff PIN hashes (fills gaps only).

## Group meetings + day tasks (2026-06, staff Bearer)
GET /lp/calendar/people · GET /lp/calendar/availability?date=&resident_ids=a,b&staff_ids= · POST /lp/calendar/group-events {title,start_time,end_time,resident_ids[],staff_ids[],event_type?,location?,max_capacity?} (clash → 409 code=conflict, conflicts[].subject_name)
GET /lp/calendar/tasks?start=&end=&mine= · POST /lp/calendar/tasks {title,date,notes,staff_ids[],partner_ids[]} · POST /lp/calendar/tasks/{id}/move {date} | done | missed {note} | reopen
