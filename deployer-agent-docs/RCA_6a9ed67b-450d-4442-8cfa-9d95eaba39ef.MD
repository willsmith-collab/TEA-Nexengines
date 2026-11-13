# RCA — Amy Cook's Life Pass submission missing from staff review queue

**Deployment:** floating-windows-hub (`9e5b75d7-...`) · active run `6a9ed67b-450d-4442-8cfa-9d95eaba39ef`
**DB:** floating-windows-hub-test_database
**Resident:** Amy Cook — `fe967af7-786c-4841-a74e-0e26fe042fcf`

## One-line
Amy's one submitted pillar assignment was force-archived by the one-time "legacy pillar reset" migration **after** she submitted it, and both staff review views filter out archived rows — so her `resident_submitted` work is invisible (and un-verifiable) to staff.

---

## 1) Amy's resident doc
- **id:** `fe967af7-786c-4841-a74e-0e26fe042fcf`
- **status:** `active` (no `archived`/`status:archived` → she is NOT archived)
- **current_phase:** `I`; intake_date `2026-10-08`; intake_status `not_started`
- **house/program:** housing.property_id `s_wiley_vocational_resident_3d66b9`; case_manager HEATHER; source "legacy exchange-landing"
- **portal fields:** pin_set_at 2026-10-19; welcome_seen_at 2026-10-19; portal sign-in enabled (status active)
- **Life Pass / stabilization:** embedded `stabilization[day30]` roadmap, flow_status `in_progress`; **question 1 answered 2026-11-13T13:58Z with `status:"submitted"`, `needs_review:true`, source `lifepass`** (see item 4).

## 2) All re_pillar_assignments (10), by updated_at desc
| id | pillar | wk | status | submitted_at | archived | updated_at |
|---|---|---|---|---|---|---|
| `a810cd07-9d82-466c-bc97-119a5ee2a9cb` | PILLAR_1_INNER | 2 | **resident_submitted** | 2026-10-19T22:55:41 | **TRUE** (legacy_pillars, 2026-10-21) | 2026-10-19T22:55:41 |
| d37946e7 | PILLAR_1_INNER | 1 | staff_assessed | 2026-10-13 | true | 2026-10-16 |
| 70497972 | PILLAR_2_VOCATION | 1 | staff_assessed | 2026-10-13 | true | 2026-10-16 |
| 82a61129 | PILLAR_3_SPIRIT | 1 | staff_assessed | 2026-10-13 | true | 2026-10-16 |
| ca1e956a | PILLAR_4_DAILY | 1 | staff_assessed | 2026-10-13 | true | 2026-10-16 |
| c59e3da1 | PILLAR_1_INNER | 1 | pending | — | false | — |
| 8a2ec8f2 | PILLAR_2_VOCATION | 1 | pending | — | false | — |
| 7503e031 | PILLAR_2_VOCATION | 2 | pending | — | true | — |
| de4f98fb | PILLAR_3_SPIRIT | 1 | pending | — | false | — |
| d39084be | PILLAR_3_SPIRIT | 2 | pending | — | true | — |

**The only `resident_submitted` assignment (`a810cd07`) is `archived:true`.** Her non-archived (new-structure) assignments are all still `pending` (never submitted). Linked homework `e09d988b` ("Plan One Act of Self-Care") = `awaiting_verification`, `archived:true`.

## 3) re_homework_tasks (12)
- 4 new-structure Week-1 tasks: `status:overdue`, not archived (she hasn't submitted them).
- `e09d988b` (linked to the submitted assignment): `awaiting_verification`, **archived:true**.
- Remaining legacy tasks: verified / pending_resident_response / awaiting — all archived:true.

## 4) Other recent submissions (last 14 days) with resident_id = her id
- **re_residents.stabilization (day30 roadmap)** — question 1 answer `status:"submitted"`, **`needs_review:true`**, answered 2026-11-13T13:58Z, source `lifepass`. This is a SEPARATE flow (stabilization.py, embedded in the resident doc) — it does NOT flow through the pillar-board/pillar-assignments review queue, so it would not appear there regardless.
- re_review_jobs: 1 doc, `status:done` (AI draft job — complete, not stuck).
- re_checkin_answers: 1 doc. No other re_* collection showed a pending/awaiting submission tied to her in the window.

## 5) Backend logs (last 1440 min)
All requests for her id returned 200/201 — no 4xx/5xx. Observed: `GET /api/re/pillar-board?view=active 200`, multiple `GET /api/re/pillar-assignments 200`, `POST .../portal-session 201`. **No `.../submit` POST in the window** → no NEW pillar submission happened recently; the stuck item is the 2026-10-19 one.

## 6) Would GET /api/re/pillar-board include her? — Yes as a row, but never with a `review` cell for this submission
`resident_engine/pillar_board.py`:
```python
residents = db[C["residents"]].find({**view_filter(view), **resident_scope(user)}, ...)
...
db[C["pillar_assignments"]].find({"resident_id": {"$in": ids}, "archived": {"$ne": True}}, ...)
```
- `view_filter("active")` = `{"status": {"$ne": "archived"}}` → Amy (status=active) **IS** in the residents query (subject to the viewing staff's `resident_scope`).
- But the assignments sub-query hard-filters **`archived: {$ne: True}`**, so `a810cd07` (archived) is excluded. The `_cell` helper only sets state `"review"` when an assignment has `status=="resident_submitted"` — which is exactly the row being filtered out. Result: her Inner-pillar cell never shows `review`.
- Same filter in `GET /api/re/pillar-assignments` (`pillars.py`): `flt = {"archived": {"$ne": True}, ...}` → `?status=resident_submitted` also excludes it.
- `POST /pillar-assignments/{aid}/staff-response` additionally rejects archived: *"This is an archived legacy pillar and can't be verified"* → even if found, staff can't action it.

---

## ROOT CAUSE (proven)
`resident_engine/__init__.py` → `reset_legacy_pillars()` (one-time migration `legacy_pillars_reset_v1`, ran 2026-10-21T08:28:09Z):
```python
a = await db.re_pillar_assignments.update_many({"archived": {"$ne": True}}, {"$set": tag})  # tag = archived:True, archive_reason:"legacy_pillars"
h = await db.re_homework_tasks.update_many({"archived": {"$ne": True}, "pillar_id": {"$exists": True}}, {"$set": tag})
```
It archives **every** non-archived assignment **regardless of status**, with no exclusion for in-flight work. Amy submitted `a810cd07` on 2026-10-19 (status `resident_submitted`, awaiting staff review); two days later the migration archived it. Because both staff review surfaces filter `archived != True`, her submission disappeared from the review queue and became un-verifiable. (Note the sibling import script `scripts/legacy_resident_pillars.py` documents the intended contract: *"Open assignments stay workable (pending / resident_submitted)"* — the reset violated that.)

**Verification method:** direct read of production data (mongo_query) + inspection of the deployed source in the run's checkout. Not reproduced in a sandbox (data-state/migration bug; sandbox has no DB/secrets).

## SUGGESTED FIX
**A. Code (E1):**
1. Remediate the stranded data: un-archive the pillar assignments (and their linked homework tasks) that were in `resident_submitted` / `awaiting_verification` when `legacy_pillars_reset_v1` ran — scope by `archive_reason:"legacy_pillars"` + the in-flight statuses — so they return to the review queue. (Amy's `a810cd07` / homework `e09d988b` specifically.)
2. Fix `reset_legacy_pillars()` (and any future bulk-archive) to EXCLUDE in-flight submissions, e.g. `update_many({"archived": {"$ne": True}, "status": {"$nin": ["resident_submitted"]}}, ...)`, matching the "open assignments stay workable" contract. If any un-archived assignments remain, confirm `staff-response` accepts them (it currently blocks `archived`).

**B. User:** No secret/tier/domain action. After E1 ships the remediation, staff should re-check the pillar board (view=active) for Amy — her Inner-pillar Week-2 cell should show `review`. Her newer *new-structure* Week-1 pillars are still `pending` (not yet submitted by her) and her 30-day stabilization answer (needs_review) surfaces on her resident profile, not the pillar board.
