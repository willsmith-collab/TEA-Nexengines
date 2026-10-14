# Legacy TEA Migration (old app: https://exchange-landing.emergent.host)

Status (Jun 2026): BLOCKED, waiting on the user to deploy a read-only export endpoint on the old app.

## Findings
- Direct Mongo access (LEGACY_MONGO_URL / LEGACY_DB_NAME=invoice-lag-rule in backend/.env) fails at the network level: the TCP connection to the Atlas shards times out from the preview pod (IP 35.184.53.215). Atlas only allows Emergent prod IPs.
- Audit script: /app/backend/scripts/legacy_audit.py (read-only; direct-Mongo version, not usable from preview).

## Agreed export contract (user is building it on the old app)
- Header `X-Export-Token`; 401 if missing or wrong
- GET /api/legacy-export/collections returns [{name, count}]
- GET /api/legacy-export/{collection}?skip=&limit=500 returns {total, docs}, sorted by _id, bson.json_util RELAXED (keeps ObjectIds and dates)
- PHI is exported still encrypted; check it decrypts with HOH2_PHI_KEY

## Plan once URL and token arrive
1. Audit (read-only): collection checklist with count, key fields and resident ID match rate. Wait for per-collection approval.
2. Migrate approved collections into the PREVIEW DB first: append-only, keep original _id and timestamps, skip and log _id collisions, log unmatched resident IDs.
3. Write one immutable entry per collection to sys_migration_log: run_id, collection, read, written, unmatched, timestamp.
4. Then repeat against production.
5. Remove LEGACY_* keys from .env when done.
