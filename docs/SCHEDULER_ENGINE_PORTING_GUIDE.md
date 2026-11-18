# TEA Scheduler Engine: Porting Guide

How to rebuild the **Scheduler Engine** (every card and everything inside it) in a different Emergent app (React + FastAPI + MongoDB), reusing the code from this TEA app.

To get the files: use **Download Code** or **Save to GitHub** on this app, then copy the folders listed below into the new app (or upload them to its chat).

---

## 1. What the Scheduler Engine is (the cards)

| Card (board tile) | Card id | Window key | What it does |
|---|---|---|---|
| **Calendar** | `cap_sch_01` | `sch_calendar` | Month / week / day views and a list view. Create, edit, cancel or complete events. Recurring series. Double-booking check. Day tasks bar. Resident grid. |
| **Conflicts & Overrides** | `cap_sch_02` | `sch_conflicts` | Every double-booking that staff overrode, with who, when and why. |
| **Scheduler Audit Log** | `cap_sch_03` | `sch_audit` | Permanent create/edit/cancel/override trail that can never be changed. |
| **Availability** | `cap_sch_04` | `sch_availability` | Who's free by day, week or month in 30-minute slots (residents and staff), built from events + work schedules. |
| **Communications** | `cap_sch_05` | `sch_comm` | PMC project cards, each with members, a message thread, timed or all-day action items, unread counts, archive/restore, and a per-member "Mute texts" switch. |

Pieces that live inside those cards:
- **Day tasks** (no clock time): staff and partners. Done / missed / move to another day / reopen.
- **Portals**:
  - Residents see their schedule and book or cancel open sessions.
  - Partners see their events and tasks and can book.
  - A **public booking page** (no login) takes bookings with an email cancel link.
- **Case-session payouts**: each booked case-management session writes one payout row per event + resident. Removing a resident or cancelling writes a *reversal* row. Rows are never edited or deleted.
- **Texts (SMS)**:
  - A heads-up goes out when a Communications message or action item is posted (to every member except the writer and anyone who muted the card).
  - A heads-up goes out when a calendar event or task is created (to its assignees).
  - A **reminder about 1 hour before** each event or timed action item.
- **Work Schedule** (resident job shifts): this lives in the Resident Engine, but the Scheduler reads it for Availability and the Resident Grid (see §6).

---

## 2. Files to copy

### Backend: `/app/backend/sch_engine/` (copy the whole folder)
| File | Purpose |
|---|---|
| `__init__.py` | Exports `build_sch_router`, `build_sch_portals`, `startup(db)` (indexes on `sch_tasks`, `sch_public_bookings`). |
| `common.py` | Constants (CATEGORIES, EVENT_TYPES, VISIBILITY, STATUSES, `TZ="America/New_York"`), `to_utc`, `is_admin`, `is_group`, the permanent `audit()` writer. |
| `logic.py` | Pure recurrence + conflict maths (`expand`, `evaluate`, `overlaps`). No database, so it's safe to copy as-is. |
| `events.py` | `/api/sch/*`: meta, events CRUD, cancel/complete, audit, stats. It mounts the availability, grid and tasks sub-routers. |
| `availability.py`, `avail_grid.py` | Availability by person / full roster grid. |
| `tasks.py` | Staff day tasks + partner-portal task routes. |
| `comm.py` | Communications board (`/api/sch/comm/*`), including mute. |
| `grid.py` | Resident picker + merged resident grid (events + work shifts + resident calendar). |
| `portals.py` | Resident portal, partner portal, public booking + cancel. |
| `payouts.py` | Case-session payout + reversal rows. |
| `sms_notify.py` | Heads-up texts (`text_people`) and 1-hour reminders (`send_reminders`). |

### Frontend
- `/app/frontend/src/lib/schApi.js`: axios client (base `${REACT_APP_BACKEND_URL}/api/sch`, bearer token), saved preferences, category colours.
- `/app/frontend/src/components/nds/windows/sch/` (whole folder): EventForm, EventDetail, MonthView, TimeGridView, RecurrenceBuilder, TimeRangePicker, Filters, ConflictPrompt, TaskForm/TaskRow/TasksBar, AvailabilityStrip + `avail/`, ResidentGrid, ResidentMultiPicker, PeoplePicker, ScheduleList, ResidentMySchedule, ResidentWeekWidget, PartnerSchedule, PartnerTasks, SchWindows (pop-up event/task windows), `comm/` (Communications UI incl. CardView mute button).
- Window wrappers: `windows/SchCalendarContent.jsx`, `SchConflictsContent.jsx`, `SchAuditContent.jsx`, `SchAvailabilityContent.jsx`.
- Shared helpers they import: `windows/finance/parts.jsx` (Loading, ErrorBox, useLoad). Either copy it, or swap in your own.
- Window registry entries (from `windows/WindowLayer.jsx`) and sizes (from `lib/floatingWindows.jsx`):
  `sch_calendar 1320×860 · sch_event_form 760×820 · sch_event_detail 440×680 · sch_comm 640×780 · sch_task_form 620×640 · sch_conflicts 900×760 · sch_audit 980×780 · sch_availability 1180×820`.
  If the new app has no floating-window system, render each `*Content` component as a normal page or route instead.

---

## 3. Mounting it in the new backend (`server.py`)

```python
from sch_engine import build_sch_portals, build_sch_router, startup as sch_startup
from sch_engine.grid import build as build_sch_grid
from sch_engine.comm import build_comm as build_sch_comm

api.include_router(build_sch_router(db, get_current_user))                     # /api/sch/*
api.include_router(build_sch_comm(db, get_current_user, send_email_safe))      # /api/sch/comm/*
api.include_router(build_sch_grid(db, get_current_user))                       # /api/sch/residents-picker, /resident-grid
api.include_router(build_sch_portals(db, partner_auth_dependency, send_email_safe))  # portals + public booking

@app.on_event("startup")
async def _sch():
    await sch_startup(db)
```
All routes must stay under `/api` (Emergent ingress rule).

---

## 4. What it connects to (the new app must provide these)

The Scheduler imports a few things from other TEA engines. Either copy them too, or write small stand-ins with the same names:

| Needed | Used for | In TEA | Simple stand-in |
|---|---|---|---|
| `get_current_user` (FastAPI dependency) | Every staff route; must return a dict with `id, name, email, role` (`super_admin`/`staff`/…) and optionally `staff_permissions` | `server.py` auth | Your app's JWT / Google login dependency |
| `partner_auth_dependency` | Partner portal routes | `partner_engine/auth.py` | Your partner login dependency, or drop the partner portal |
| `finance_engine.common.actor, new_id, now` | Who did it / uuid / ISO UTC time | `finance_engine/common.py` | `actor=lambda u: {"id":u["id"],"name":u.get("name"),"email":u.get("email")}`, `new_id=lambda: str(uuid4())`, `now=lambda: datetime.now(timezone.utc).isoformat()` |
| `resident_engine.common.decrypt` | Resident phone numbers are stored encrypted (`mobile_phone_enc`) | `resident_engine/common.py` | Copy it (needs the same encryption key env var), or store phones in plain text and return as-is |
| `resident_engine.portal.resident_for_token` | Resident portal login | `resident_engine/portal.py` | Your resident login |
| `partner_engine.common.C, has_perm` | Partner collection names + permission check | `partner_engine/common.py` | `C={"partners":"par_partners"}`; `has_perm` → `True` or your own rule |
| `doc_engine.common.brand_email` | Branded booking/cancel emails | `doc_engine/common.py` | Any function returning HTML |
| `send_email_safe` | Comm board + booking emails | `server.py` (Emergent-managed Resend) | Your email sender (call the integration expert for Resend) |
| `sms_engine.SmsNotificationEngine` | Sending texts + the SMS log | `sms_engine.py` (SMSGate Cloud) | Copy `sms_engine.py` + secrets `SMSGATE_*`, or make `text_people` a no-op |

People data it reads (collections the new app needs, or rename in code):
- `users`: staff/partner logins (`id, name, email, role, status, mobile_phone_number, partner_id`).
- `re_residents`: residents (`id, first_name, last_name, status, mobile_phone_enc`).
- `par_partners`: partners (`id, first_name, last_name, phone, status, type`).
- `resident_employment_schedules` and `resident_calendar_events`: work shifts and resident calendar (see §6).

**Access (who sees which card):** TEA gates every `/api/sch/...` call in `card_access.py` using the Access Matrix (`cap_sch_01`–`cap_sch_05`, See/Edit). In the new app you can:
1. Copy `card_access.py` + `access_matrix.py` (bigger job), or
2. Start simple: Super Admin = everything, staff = Calendar + Availability + Communications, partners/residents = portals only.

---

## 5. Database collections the Scheduler owns

- `sch_events`: `id, title, event_type, category, visibility, status (active/cancelled/completed), start_time, end_time (UTC ISO), all_day, location, assigned_staff_ids[], assigned_resident_ids[], partner_id, series_id, recurrence, capacity, overrides[], reminder_sent_at, history[]`
- `sch_audit_log`: permanent audit rows (never update or delete).
- `sch_tasks`: `id, date, title, notes, status (open/done/missed), staff_ids[], partner_ids[], history[]`
- `sch_public_bookings`: `event_id, name, email, phone, cancel_token, status`
- `sch_comm_cards`: `id, title, member_ids[], sms_muted_ids[], archived, created_by`
- `sch_comm_items`: `id, card_id, title, due_date, start_time, all_day, done, archived, deleted, reminder_sent_at`
- `sch_comm_messages`: `card_id, author, at, body`; `sch_comm_reads`: `card_id, user_id, at`
- Payout rows (see `payouts.py`): one row per (event_id, resident_id), plus reversal rows.

Times are stored in **UTC**; everything shown to people is **America/New_York** (`common.TZ`).

---

## 6. Work Schedule (resident shifts)

The editor lives outside the Scheduler:
- Backend: `resident_engine/lifepass_staff.py`, which has `GET /api/lp/schedules/employment/{rid}` (staff) and `GET /api/lp/portal/work-schedule` (resident). It uses the `resident_employment_schedules` collection.
- Frontend: `windows/finance/WorkScheduleWindow.jsx`, which wraps `components/portal/lp/WorkWeekEditor`.

The Scheduler only **reads** shifts: `grid.py` for the resident grid and `availability.py` / `avail_grid.py` for busy slots. If you skip this piece, Availability simply shows events only.

---

## 7. The 1-hour reminder schedule

`sms_notify.send_reminders(db, now)` texts everyone on an event (staff, residents, partner), and every unmuted card member for timed action items. It runs for anything starting in 10–75 minutes and marks `reminder_sent_at` so each item gets only one text.

In TEA it runs inside the 15-minute SMS cron. In the new app, add an Emergent platform cron (`.emergent/crons.yml`, ask the agent to use the **scheduled-recurring-tasks** skill):
```yaml
crons:
  - name: sch-reminders
    description: "1-hour event and action-item reminder texts"
    schedule: "*/15 * * * *"
    timezone: "America/New_York"
    path: /api/sch/cron/reminders
```
Then add a small route `POST /api/sch/cron/reminders`. It should check `Authorization: Bearer $WEBHOOK_CRON_SECRET`, start `send_reminders(db, datetime.now(timezone.utc))` in the background, and return `{"accepted": true}` straight away.

---

## 8. Suggested build order in the new app

1. Copy `sch_engine/` and add the stand-ins from §4. Mount the routers (§3). Check `GET /api/sch/meta` and `POST /api/sch/events` with curl.
2. Copy `schApi.js` + the `sch/` UI. Get the **Calendar** card working (month/week/day, create/edit, recurrence, conflict prompt).
3. Add **Day tasks**, then **Availability**, then **Conflicts** and the **Audit Log** (these are read-only lists).
4. Add **Communications** (cards, thread, action items, unread, mute).
5. Add the **portals** (resident, partner, public booking) if the new app has those users.
6. Turn on **texts** (copy `sms_engine.py`, set the `SMSGATE_*` secrets) and the reminder cron (§7).
7. Add payouts only if the new app pays case managers per session.

### Prompt you can paste into the new app's chat
> I'm porting the TEA Scheduler Engine from another Emergent app. I've uploaded `backend/sch_engine/`, `frontend/src/lib/schApi.js` and `frontend/src/components/nds/windows/sch/` plus the Sch*Content windows. Follow `SCHEDULER_ENGINE_PORTING_GUIDE.md`: mount the routers under /api, write the stand-ins listed in section 4 for anything this app doesn't have yet, keep times in UTC with America/New_York display, then build the cards in the order in section 8 and test each step.
