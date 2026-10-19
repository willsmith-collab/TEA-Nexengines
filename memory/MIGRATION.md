# Legacy TEA Migration (old app: https://exchange-landing.emergent.host)

## Status: PREVIEW RUN COMPLETE (run_id mig_20261014T144349Z_4e623b). Production run is still pending.

- Source: the old app's read-only export API (`LEGACY_EXPORT_URL` / `LEGACY_EXPORT_TOKEN` in backend/.env). Pages with `?page=&limit=`; the response keys are `documents`, `total` and `has_more`. Direct Atlas access is blocked by network rules.
- Scripts: `scripts/legacy_audit_http.py` (read-only audit) and `scripts/legacy_migrate.py` (append-only; pass a comma-separated collection list as argv[1]; reuse a run via `RUN_ID=`).
- 42 collections, written under their ORIGINAL legacy names with the original _id (ObjectId), id and timestamps byte-identical.
- Totals: read 25,024 · written 23,161 · skipped 1,863 (ID already on this platform from the earlier hoh2life import: residents 36, resident_memos 102, room_ready_checkins 488, resident_schedule_confirmations 1,004, resident_pdf_vault 233) · unmatched 41 records across 5 resident IDs (still written).
- Resident matching is against re_residents.id plus migrated residents.id. The 90 new residents are in `residents`, NOT `re_residents`, so they don't appear in the Resident Engine roster yet.
- Blobs moved to Object Storage under `nex-engines/legacy/{collection}/{id}.{ext}`: pdf_b64 becomes pdf_storage_path (719, all sha256 verified); signature_image_data_url becomes signature_image_storage_path (377); residents.photo_url becomes photo_storage_path (35). 6 signatures are 1×1-pixel placeholder PNGs and were left inline.
- Logs: `sys_migration_log` (one insert-only entry per collection, unique on run_id+collection) and `sys_migration_exceptions` (per-record unmatched/skipped entries).
- Old platform: read-only GET requests only.


## 2026-06 · Tracking-bucket backfill (PREVIEW DB only)
- Script: `backend/scripts/legacy_resident_fee_buckets.py <rid...>` (idempotent, reference_type `legacy:paycheck_backfill`).
- From VERIFIED legacy paychecks only (flagged duplicates skipped until reviewed; re-run after review picks them up):
  payroll = gross (credit) · program_fee = case management taken from check (credit) · penalty = cm_arrears still owed (debit)
  · overhead = labor invoice line_bill − line_pay (credit). Checking/Savings/Loan/Escrow untouched.
- Ran for 8 residents (Quashawn + 7). Quashawn: payroll $9,408.53, program fee $2,500, overhead $441.61, penalty $0 (never short on CM).
- Balances "Net across buckets" now excludes program_fee/payroll/overhead (TRACKING_BUCKETS in finance_engine/common.py).

## 2026-06 · Refresh + bulk resident import (PREVIEW DB)
- `scripts/legacy_refresh.py [colls]`: upserts every raw collection from live old site (new+changed), blobs → object storage (re-upload only
  when changed, tracked by `_blob_sha`), rewrites legacy_cache/*.json. First refresh: residents 90→128, +1004 schedule confirmations, +527 room-ready, etc.
  old_portal_balances.json NOT refreshed (needs portal tokens; legacy_fin_reconcile.py).
- `scripts/legacy_bulk_residents.py active|exited|all`: creates missing re_residents (active→active, archived→exited; skips deleted/TEST_),
  runs legacy_fin_import.py, then per resident: vocation, roadmap, calendar, lifeskills, pillars, financial, fee_buckets, documents, conduct, notes;
  then reviews. Ran `all`: 124 legacy residents, 0 errors after fixes (paychecks key, vault filename, calendar end_at/legal/chore/'92026' typo).
- Created 44 residents (42 exited + Danny Harris, David Lutey active). Skipped 4 TEST_ deleted. "john doe" (archived) imported as exited — likely test.
- Landlord: re-ran legacy_landlord.py (+4 invoices, +1 vendor); invoice 22734D3F updated to paid (paid on old site after first import).
- CUTOVER: run legacy_refresh.py → legacy_bulk_residents.py all → legacy_landlord.py on PROD right before go-live.

- Cutover step: after all legacy paycheck/invoice imports, run `cd /app/backend && python -m scripts.invoice_precedence` (dry run) then `--apply` (invoice paychecks win over hand-entered duplicates).

## 2026-10-18 · Pre-go-live refresh + test purge (PREVIEW DB)
- Ran legacy_refresh.py (e.g. +147 financial txns, +63 demerits, +72 room-ready, +63 incidents, +1 baseline), legacy_bulk_residents.py all (124 residents, 0 errors), legacy_landlord.py (nothing new).
- `python -m scripts.purge_test_data` (dry run) / `--apply`: removed 60 TEST-marked records (7 TEST_ residents + their data, 3 TEST staff, 3 TEST partners, test site form entries, TEST forms/folder/share link). Keeps qa.sa@ super admin and Z- residents.
- invoice_precedence dry run shows 3 duplicates (Quashawn, Robert Smith Jr., Dustin Culberth) — NOT applied; review before cutover.
- CUTOVER ORDER (PROD): legacy_refresh.py → legacy_bulk_residents.py all → legacy_landlord.py → purge_test_data --apply → invoice_precedence (review, then --apply) → remove qa.sa@ login.
- 2026-10-18 (2nd pass): purge_test_data.py rewritten — deep scan of every collection for test markers (TEST_, QA test, please ignore, example.com, Stripe cs_test_, "SA test", etc.), everything created by the QA super admin, rows referencing removed rows, and orphans of deleted residents; rebuilds fin_transactions balance_after. Removed 549 records. Re-scan = 0. Keep running it after every legacy refresh and at cutover.

## 2026-10-19 · Final pre-publish refresh (PREVIEW DB)
- legacy_refresh.py (+7 raw residents incl. 4 deleted TEST_, +55 fin txns, +57 case sessions, +60 calendar events, +10 vault docs, +12 signatures...), legacy_bulk_residents.py all (124, 0 errors, 0 new re_residents), legacy_landlord.py (nothing new), purge_test_data --apply (207 test rows removed, verified samples were TEST_/SA test/CAO test/sync test), invoice_precedence --apply (3 hand-typed duplicates archived: Quashawn Burgess, Robert J. Smith Jr., Dustin Culberth). Re-run = 0 duplicates.
- Old staff with no account on new site: tim.b@hoh2life.com, rfh75@yahoo.com, bruce@alexanderinsuranceassociates.com.
- Prod: first deploy copies preview DB once; later redeploys do NOT copy data (use Replace + New DB if a deploy already exists).

## 2026-10-19 · Preview -> LIVE data transfer (app route)
- Live site DB (floating-windows-hub-test_database) never got preview data (redeploys skip migration; Replace didnt cut over). Built: scripts/export_snapshot.py (preview DB -> object storage tea/snapshots/<stamp>/*.bson.gz + latest.json, 146 parts, stamp 20261019T113923Z) and data_import.py (SA-only GET /api/admin/snapshot, POST /api/admin/snapshot/import {confirm:"IMPORT"}; upsert by _id, users merged by email keeping live password/pin, qa.sa skipped). UI: /admin/settings card "Bring over preview data". Tested import into preview: done, 124 residents. Re-run export_snapshot before import if preview changes.
- 2026-10-19 fix: prod import failed E11000 on re_pillars.id_1 (unique business key, different _id in prod). data_import now matches existing docs by any unique index before upsert, per-doc errors skipped+noted, progress/heartbeat in sys_snapshot_imports (2 prod replicas -> in-memory flag unreliable). Verified in preview with simulated conflict: done, 124 residents, 0 skipped. User must republish then re-run Import.
