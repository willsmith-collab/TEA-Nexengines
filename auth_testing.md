# Auth-Gated App Testing Playbook (Emergent Google Auth)

## Overview
NEX uses Emergent-managed Google Auth for `@nexengines.com` workspace users, ALONGSIDE existing JWT password/PIN auth. On successful Google auth, backend exchanges the `session_id` for a JWT (compatible with existing password flow — same Bearer token, same `/api/auth/me`).

**STRICT ACCESS:** Only emails already existing in `db.users` collection (seeded admins or created via Staff Management) can complete Google login. All other emails receive 403.

## Endpoints
- `POST /api/auth/google/exchange` — Header `X-Session-ID: <session_id>` → returns `{token, user{id,email,name,role,has_pin}}` or 403 if email not in admin allowlist.

## Frontend Flow
1. User clicks "Sign in with Google" on `/admin/login`
2. Redirects to `https://auth.emergentagent.com/?redirect=<origin>/admin/auth/callback`
3. Google returns to `/admin/auth/callback#session_id=<sid>`
4. AuthCallback reads hash, POSTs to `/api/auth/google/exchange` with `X-Session-ID` header
5. Stores returned JWT in localStorage (same key as password login), redirects to `/admin`

## Testing Approved Google Account
Approved emails (must exist in `db.users`):
- `william@nexengines.com` (Owner)
- `r.hatch@nexengines.com` (Partner — seeded at startup)
- `rfh75@yahoo.com` (Partner secondary)

## Manual Backend Test (bypasses Google — simulates a valid session)
Since Emergent Auth `session_id` is real-only, direct backend test is not possible without a real Google login. Test via the frontend flow OR simulate by directly calling `/api/auth/login` with password (fallback works).

## Testing Rejected Access
1. Ensure a non-`@nexengines.com` Google account is NOT in `db.users`
2. Attempt Google login → expect 403 "Access denied"
3. Verify user is bounced back to `/admin/login` with error toast

## Playwright Test (approved account)
```javascript
// After Google returns to /admin/auth/callback#session_id=xxx
// Verify localStorage.nex_token is set and page redirects to /admin
await page.goto("https://flow-enterprise-1.preview.emergentagent.com/admin/auth/callback#session_id=TEST");
// Backend will 401 since TEST is invalid; check error toast
```

## Debug
```bash
# Check who's in admin DB
mongosh --eval "use('test_database'); db.users.find({}, {email:1, role:1, _id:0}).pretty();"

# Check recent login attempts
mongosh --eval "use('test_database'); db.login_attempts.find().pretty();"
```

## Success Indicators
- ✅ `POST /api/auth/google/exchange` returns 200 for approved emails
- ✅ 403 for non-approved emails
- ✅ Frontend stores token in `localStorage.nex_token`
- ✅ ProtectedRoute allows access after Google login
- ✅ Existing password/PIN flows still work unchanged

## Failure Indicators
- ❌ Non-approved email gets in → security breach
- ❌ Approved email gets 403 → check seed logic
- ❌ session_id fragment not preserved across redirect
