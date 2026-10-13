# Auth testing notes
## Staff (existing)
POST /api/auth/login {email,password} -> {token}; Bearer token in localStorage `nex_token`. JWT type "access".
## Partner (Partner Engine, separate)
- Accounts live ONLY in `par_partners` (bcrypt `password_hash`, never returned by any API).
- Super Admin creates partner: POST /api/par/partners; invite: POST /api/par/partners/{id}/invite -> {invite_url, expires_at, email_sent}. Resend key is invalid so email_sent=false; use invite_url.
- GET /api/par/auth/invite?token=... -> {email, first_name}; POST /api/par/auth/set-password {token,password>=8} -> {token, partner}; token single-use, sha256-hashed in par_invite_tokens, 72h expiry, resending supersedes older tokens.
- POST /api/par/auth/login {email,password} -> {token}; 5 failures per ip:email -> 429 for 15 min (par_login_attempts).
- Partner JWT type "partner_access" (12h). Staff endpoints reject it (401); /api/par/portal/* and /api/par/auth/me reject staff tokens (401).
- Frontend: /partner/login, /partner/set-password?token=..., /partner (portal). Token stored in localStorage `tea_partner_token`.
