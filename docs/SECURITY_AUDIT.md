# AURA TRACE — Application Security Audit & Hardening Record (Day 22)

## 1. Audit Scope & Limitations
- **Scope:** Full Flask application factory (`app/__init__.py`), configuration (`app/config.py`), authentication & session management (`app/routes/auth.py`, `app/auth/*`), RBAC across all 6 roles (`app/routes/*`), upload & evidence security (`app/services/upload_security.py`), wallet & Web3 integration (`app/routes/wallet.py`, `app/services/wallet_service.py`, `app/services/blockchain_service.py`), public consumer verification & QR portal (`app/routes/main.py`, `app/services/qr_service.py`, `app/services/consumer_portal_service.py`), HTTP headers, and Anvil backup/recovery scripts (`blockchain/scripts/*`).
- **Truthful Scope Statement:** Passing automated tests does **not** prove complete immunity against every vulnerability class. Physical trust boundaries (antivirus scanning of uploaded bytes, hardware GPS spoofing, and out-of-band root MySQL server hardening) remain external to the application software layer.

---

## 2. Security Audit Findings & Remediation Register

| ID | Category | Affected Component | Severity | Finding Before Remediation | Remediation Implemented | Retest Result |
|----|----------|--------------------|----------|----------------------------|-------------------------|---------------|
| **SEC-01** | Security Response Headers & Inline Scripts | `app/__init__.py`, `app/templates/**`, `app/static/js/auratrace.js` | **Medium** | No global `Content-Security-Policy`, `X-Frame-Options`, `Referrer-Policy`, or `Permissions-Policy`; 9 executable inline `<script>` blocks lacked nonces and `qr_label.html` used `onclick="window.print()"`. | Added per-request cryptographic `g.csp_nonce`, nonce-enforced `Content-Security-Policy` (no `'unsafe-inline'` or `'unsafe-eval'` in `script-src`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, conditional HSTS, authenticated `Cache-Control: no-store`, nonced all inline `<script>` blocks, and replaced `onclick` with `[data-print-label]`. Preserved stricter `default-src 'none'; sandbox` CSP on PDF downloads. | **Passed** (`test_02_security_response_headers_csp_nonces_and_host_hardening` + Playwright zero CSP console errors) |
| **SEC-02** | Host Header & Proxy Header Trust | `app/__init__.py`, `app/config.py` | **Medium** | Arbitrary `Host` and unsolicited `X-Forwarded-Host` headers were not rejected at request dispatch. | Added configurable `TRUSTED_HOSTS` (plus `PUBLIC_BASE_URL` host) and `TRUST_PROXY_HEADERS=0` default validation in `@app.before_request`, rejecting untrusted `Host` or unsolicited `X-Forwarded-Host` with `400`. | **Passed** (`test_02` + `PUBLIC_BASE_URL` validation in `test_08`) |
| **SEC-03** | Production Config & Request Size Caps | `app/config.py`, `app/__init__.py`, `app/templates/errors/{400,413,429}.html` | **Medium** | No dedicated `ProductionConfig`, no startup fail-closed guard against placeholder `SECRET_KEY` or missing CSRF in non-dev mode, and no HTTP `MAX_CONTENT_LENGTH` cap. | Added `ProductionConfig` (`DEBUG=False`, `SESSION_COOKIE_SECURE=True`, `PREFERRED_URL_SCHEME='https'`), fail-closed startup checks in `create_app()`, `MAX_CONTENT_LENGTH = 8 MiB`, and clean JSON/HTML `400`/`413`/`429`/`500` error responses without tracebacks. | **Passed** (`test_01` & `test_06` HTTP `413`) |
| **SEC-04** | Private Processing Photo Response Headers | `app/routes/processor.py` | **Low-Medium** | `processing_photo` returned `send_file` without explicitly attaching `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`. | Wrapped in `make_response(...)` setting `X-Content-Type-Options: nosniff` and `Cache-Control: private, no-store` consistently with farmer, QA, and manufacturer private endpoints. | **Passed** (`test_04`, `test_06`, & Day 12 regression suite) |
| **SEC-05** | Wallet Challenge Endpoint Throttling | `app/routes/wallet.py`, `app/auth/rate_limit.py` | **Low** | `/wallet/challenge` and `/wallet/verify` lacked sliding-window throttling against challenge flooding. | Added `EndpointRateLimiter` (`wallet_rate_limiter`) enforcing `429` limits (`20/60s` challenges, `30/60s` verifications) per user & IP. | **Passed** (`test_07`) |
| **SEC-06** | Unexpected Exception Detail Flash | `app/routes/admin.py` | **Low** | `integrity_demonstration_run` echoed `{exc}` into flash messaging on unexpected failures. | Replaced with server-side `current_app.logger.exception(...)` and a sanitized user-facing error banner. | **Passed** (verified in code + Playwright run) |
| **SEC-07** | Physical Upload Malware Scanning & Dev Tool Advisories | `app/services/upload_security.py`, `blockchain/package.json` | **Info / Accepted Boundary** | Pillow re-encoding + PDF structural/directive filtering block malformed and active files, but do not perform signature-based antivirus scanning. Hardhat `3.x` dev-only npm graph reports transitive advisories. | Documented external AV scanning boundary; isolated Hardhat `3.x` strictly to offline compilation/testing (`npm audit --omit=dev`: `0` runtime issues). | **Documented** |

---

## 3. Dependency Audit Results
- **Python Environment (`requirements.txt` / `pip list`):**
  - Core pinned packages: `Flask==3.1.3`, `Flask-WTF==1.3.0`, `Werkzeug==3.1.9`, `WTForms==3.3.2`, `web3==8.0.0`, `pillow==13.0.0`, `qrcode==8.2`, `mysql-connector-python==26.10.0`, `python-dotenv==1.2.4`, `requests==2.34.2`, `urllib3==2.8.0`, `pycryptodome==3.24.1`.
  - **Tool Availability:** `pip-audit` is not installed in the offline virtual environment (unable to query external PyPI advisory feeds automatically without installing an audit package or internet CVE feed).
- **Node.js Workspace (`blockchain/package.json`):**
  - `npm audit --omit=dev`: **`0` vulnerabilities** (smart contract artifacts do not execute a Node server at runtime).
  - `npm audit` (devDependencies): **`20` vulnerabilities (`5` moderate, `15` high)** inside Hardhat `3.24.0` / `@nomicfoundation/*` transitive dev dependencies (`zod`, `glob`, `minimatch`, `ws`). Because major upstream version transitions in Hardhat `4.x` / `zod` affect build tooling and these packages never run inside Flask, no breaking upgrade was forced.

---

## 4. Secret, Cookie & Blockchain Boundary Controls
- Cookie policy enforces `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = 'Lax'`, and `SESSION_COOKIE_SECURE = True` under `ProductionConfig` (while keeping `False` for `http://127.0.0.1:5000` local development).
- Login wipes prior session contents (`session.clear()`) before assigning `user_id` and `session_version`, preventing session fixation; administrator suspension immediately increments `session_version` and invalidates active cookies.
- Development database & secret credentials were rotated prior to Day 22 and remain confined to gitignored `.env` (`len(FLASK_SECRET_KEY) = 64`), verified excluded alongside `backups/`, `uploads/`, `venv/`, `blockchain/anvil_state/`, and `fix_mysql.py`.
- `assert_isolated_tamper_target()` protects all Day 16 retained data, Day 21 superseded product (`AT-PD-20261220-3C2BC3`), and Day 21 corrected Harmony Blend (`AT-PD-20261220-4C7170`, batches `AT-HB-20261220-81214F` & `AT-HB-20261220-0D4F6B`).
