# AURA TRACE — Authentication & Access Control Architecture

## 1. Registration Workflow (`GET/POST /register`)

Stakeholders self-register through `/register` in [app/routes/auth.py](../app/routes/auth.py).
*(Pudhu stakeholders `/register` vazhiya register pannumbodhu, admin approve panra varaikum account `pending`-la irukkum — direct-ah login panna mudiyadhu.)*

- **Allowed Public Roles (`PUBLIC_REGISTRATION_ROLES`):**
  `farmer_collector`, `transporter`, `processor`, `quality_inspector`, `manufacturer`.
- **Administrator Self-Signup Blocked:** Submitting `role=administrator` via form or tampered HTTP POST is rejected with **HTTP `403`** and never inserts an account.
- **Validation:**
  - Full name (`2–120` chars)
  - Normalized lowercase email (`regex` format check + duplicate email check -> HTTP `409`)
  - Optional organization name (`<= 160` chars)
  - Password length (`8–128` chars, supporting long password-manager passwords) with uppercase, lowercase, digit, and special character requirements + confirmation match
- **Initial Account State:** Stored in MySQL `users` with `approval_status='pending'` and `is_active=1`.

---

## 2. Password Security

- **Algorithm:** Salted `scrypt` via `werkzeug.security.generate_password_hash(..., method="scrypt")` and `check_password_hash(...)` (`scrypt:32768:8:1`). *(Passwords plain-text-la store aagadhu; salted `scrypt` hash-ah thaan MySQL-la save panrom. Blockchain record hashing-ku mattum thaniya SHA-256 use aagum.)*
- Plaintext passwords are never stored, printed, logged, or placed into sessions.
- MD5 and unsalted/plain SHA-256 are never used for password storage.

---

## 3. Login, Rate Limiting & Logout (`POST /login`, `POST /logout`)

- **Timing-Safe Verification:** Always invokes `check_password_hash` (using a precomputed dummy hash for nonexistent emails) and returns a generic `401` failure message (`"Invalid email or password, or your account is not currently eligible to sign in."`) so attackers cannot enumerate registered emails.
- **Account Eligibility Gates:** Blocks login for wrong passwords (`401`), nonexistent accounts (`401`), `pending` accounts (`403`), `rejected` accounts (`403`), and disabled accounts (`is_active=0`, `403`).
- **Rate Limiting (`app/auth/rate_limit.py`):** Sliding-window limiter (`LOGIN_MAX_ATTEMPTS=5`, `LOGIN_WINDOW_SECONDS=300`) keyed by `(client_ip, email)` and `client_ip` returns **HTTP `429`** on excess failures and clears on valid login.
- **Safe Redirects (`is_safe_redirect_url`):** Rejects external URLs, protocol-relative (`//`), and backslash (`/\\`) redirect targets; redirects valid users to their role dashboard foundation.
- **Secure Logout (`POST /logout`):** Strictly `POST`-only with CSRF validation (`GET /logout` returns `405`). Calls `session.clear()`, logs `USER_LOGOUT` in `audit_logs`, and redirects to `/login`.

---

## 4. Session & CSRF Protection

- **Flask Sessions (`app/config.py`):**
  - `session.clear()` before setting `session["user_id"]` (prevents session fixation)
  - Stores **only** `user_id` in the signed cookie (never password, hash, role override, or Ethereum keys)
  - `SESSION_COOKIE_HTTPONLY = True`
  - `SESSION_COOKIE_SAMESITE = "Lax"`
  - `SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"` (`0` for local HTTP development, `1` for HTTPS production)
  - `PERMANENT_SESSION_LIFETIME = timedelta(hours=2)`
- **Per-Request DB Re-Verification (`@app.before_request`):** On every request, `load_logged_in_user()` fetches the current row from MySQL `users`. If the account is missing, disabled (`is_active=0`), or no longer `approved`, the session is immediately cleared (`session.clear()`).
- **CSRF Protection:** `Flask-WTF` `CSRFProtect` is enabled globally on all state-changing forms (`/register`, `/login`, `/logout`, and future admin approval forms).

---

## 5. Role-Based Access Control (RBAC) & Approval Workflow

- Reusable decorators in `app/auth/decorators.py`:
  - `@login_required`: redirects unauthenticated visitors to `/login?next=<path>`
  - `@role_required(*roles)`: enforces DB-backed role on server routes and returns custom `403` (`errors/403.html`) on insufficient privileges
  - `@admin_required`: restricts routes to `administrator`
- Public pages (`/`, `/about`, `/how-it-works`, `/verify`, `/help`) remain accessible without login.
- `/status` diagnostics are restricted to local development/testing loopback mode or authenticated administrators; `/health` redacts `mysql`/`blockchain` metadata when `DEBUG=False` and `TESTING=False`.
- Full administrator approval UI will be implemented in Day 8; until then, `users.approval_status` (`pending` / `approved` / `rejected`) tracks approval state.

---

## 6. Initial Administrator Setup CLI

Provision the first administrator securely from the project root (interactive hidden prompt via `getpass`, prevents duplicate admins):

```powershell
.\venv\Scripts\flask.exe --app run.py create-admin
```

---

## 7. Blockchain Account Mapping Plan

- `users.wallet_address` (`VARCHAR(42)`) stores the future Ethereum address associated with an approved stakeholder.
- Public registration does **not** assign Hardhat private keys or call `registerAccount` automatically.
- In upcoming blockchain integration milestones, an administrator will explicitly link and authorize approved stakeholders' public wallet addresses in `AuraTraceRegistry.sol`.

---

## 8. Known Limitations & Day 22 Security Hardening

- **Day 22 Hardening (`app/__init__.py`, `app/config.py`, `app/routes/wallet.py`):**
  - Enforces per-request CSP nonces (`script-src 'self' 'nonce-...'` with zero `'unsafe-inline'` script execution), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, conditional HSTS, authenticated HTML `Cache-Control: no-store`, `TRUSTED_HOSTS` validation, and unsolicited `X-Forwarded-Host` blocking.
  - Added `ProductionConfig` (`DEBUG=False`, `SESSION_COOKIE_SECURE=True`, `PREFERRED_URL_SCHEME='https'`) with fail-closed startup guards rejecting placeholder/weak `SECRET_KEY` values, disabled CSRF, or missing DB credentials.
  - Added `EndpointRateLimiter` (`wallet_rate_limiter`) throttling `/wallet/challenge` (`20/60s`) and `/wallet/verify` (`30/60s`).
- Role/administrator workflows from Days 7–21 remain active; in-process rate limiters suit single-process development (multi-worker deployments require shared storage such as Redis).
