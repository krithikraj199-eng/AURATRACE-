# AURA TRACE — Deployment & Production Readiness Guide (Day 23–24)

## 1. Current Operational Scope & Entry Points

- **Local Development Startup (Preserved):** [run.py](../run.py) loads `Config` and runs the Flask development server on `127.0.0.1:5000`.
- **Production WSGI Entry Point:** [wsgi.py](../wsgi.py) exposes `wsgi:application` (and alias `wsgi:app` / `wsgi:create_wsgi_app()`), explicitly loads [ProductionConfig](../app/config.py) regardless of `FLASK_ENV`, forces `DEBUG = False` and `TESTING = False`, validates required production settings fail-closed via `validate_production_configuration()`, and never runs automatic schema initialization or seeding on startup.

---

## 2. Dependency Installation

Python 3.11 dependencies (including pinned WSGI servers in [requirements.txt](../requirements.txt)):

```powershell
# Windows (installs Waitress 3.0.2; Gunicorn marker skips Windows cleanly)
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

```bash
# Linux (installs Waitress 3.0.2 and Gunicorn 27.0.1)
python3.11 -m venv venv
./venv/bin/pip install -r requirements.txt
```

Pinned WSGI server packages:
- `waitress==3.0.2` (pure-Python WSGI server for Windows production testing)
- `gunicorn==27.0.1; sys_platform != "win32"` (Linux/POSIX WSGI server)

---

## 3. Required Production Environment Variables (No Real Secrets)

`wsgi.py` fails closed unless every variable below is explicitly set with non-placeholder, non-primary-local values:

| Variable | Requirement & Purpose | Example / Placeholder Value |
|---|---|---|
| `FLASK_SECRET_KEY` | Random cryptographic secret, `>= 32` characters, non-placeholder | `replace-with-64-char-random-hex-secret` |
| `MYSQL_HOST` | Explicit MySQL 8.4 hostname (no silent localhost fallback) | `db.internal.example.org` |
| `MYSQL_PORT` | Explicit valid port `1–65535` (supports standard `3306`, custom cloud ports, or local `3307`; blocks primary local `127.0.0.1:3307/auratrace`) | `3306` |
| `MYSQL_DATABASE` | Pre-provisioned non-system MySQL schema identifier | `auratrace_prod` |
| `MYSQL_USER` | Least-privilege MySQL user scoped to `<db_name>.*` (`SELECT, INSERT, UPDATE, DELETE` at runtime) | `auratrace_prod_user` |
| `MYSQL_PASSWORD` | Strong non-placeholder MySQL password | `replace-with-strong-prod-db-password` |
| `MYSQL_SSL_CA` | Path to provider PEM CA bundle for remote MySQL TLS (`ssl_verify_cert=True` enforced; defaults to `certifi` CA store on remote hosts when omitted) | `/etc/ssl/certs/mysql-ca.pem` |
| `MYSQL_SSL_VERIFY_IDENTITY` | Enforce hostname SAN verification (`True` enforced for remote production; disabling rejected) | `1` |
| `MYSQL_EXPECTED_SERVER_PORT` | Optional explicit backend `@@port` when managed cloud MySQL proxies external `MYSQL_PORT` (e.g. `MYSQL_PORT=25060` -> backend `3306`) | `3306` |
| `ETH_RPC_URL` | Hosted/isolated EVM JSON-RPC URL (`http://127.0.0.1:8545` rejected) | `https://sepolia.example.org/v3/project-id` |
| `CONTRACT_ADDRESS` | Checksummed deployed `AuraTraceRegistry` address (`0x000...` rejected) | `0x1234567890abcdef1234567890abcdef12345678` |
| `PUBLIC_BASE_URL` | Public `https://` origin for consumer QR URLs (non-local HTTPS required) | `https://trace.example.org` |
| `TRUSTED_HOSTS` | Comma-separated allowed `Host` header hostnames (`*` rejected) | `trace.example.org,127.0.0.1` |

Optional proxy configuration (disabled by default; enable only behind a verified TLS reverse proxy):
- `TRUST_PROXY_HEADERS=0` (`1` enables IP-allowlisted `TrustedProxyMiddleware` + `ProxyFix`)
- `TRUSTED_PROXY_IPS=` (required when `TRUST_PROXY_HEADERS=1`, e.g. `127.0.0.1,::1` or proxy subnet CIDR; rejects `*`, `0.0.0.0/0`, `::/0`)
- `REQUIRE_TRUSTED_PROXY=0` (`1` rejects any direct HTTP origin request not arriving from `TRUSTED_PROXY_IPS` with `403`)
- `PROXY_FIX_X_FOR=1`, `PROXY_FIX_X_PROTO=1` (hop counts `0..5`; `PROXY_FIX_X_HOST=0`, `PROXY_FIX_X_PORT=0`, `PROXY_FIX_X_PREFIX=0` disabled by default)

Optional tuning variables (with safe defaults):
- `MYSQL_POOL_SIZE=12`
- `LOGIN_MAX_ATTEMPTS=5`, `LOGIN_WINDOW_SECONDS=300`
- `PUBLIC_VERIFY_MAX_ATTEMPTS=120`

---

## 4. Production Server Startup Commands (Single-Worker Policy)

Because login, wallet, and public verification rate limiters (`app/auth/rate_limit.py`, `app/services/consumer_portal_service.py`) currently use in-process `threading.Lock` memory stores until shared Redis rate limiting is implemented, run a **single worker process** with threads:

### Linux (Gunicorn + TLS Reverse Proxy)

```bash
./venv/bin/gunicorn \
  --workers 1 \
  --threads 4 \
  --bind 127.0.0.1:8000 \
  --timeout 60 \
  --access-logfile - \
  --error-logfile - \
  wsgi:application
```

### Windows Production Testing (Waitress)

Configure non-primary environment variables in the current PowerShell session (for example targeting isolated test/staging MySQL `auratrace_test` + non-`8545` RPC + `https://...` `PUBLIC_BASE_URL`), then launch:

```powershell
.\venv\Scripts\waitress-serve.exe `
  --listen=127.0.0.1:8080 `
  --threads=4 `
  wsgi:application
```

---

## 5. Production Readiness Checklist & Remaining Gaps

| Control Area | Current State in Codebase | Production / Next-Step Requirement |
|---|---|---|
| **WSGI Server & Entry Point** | Dedicated [wsgi.py](../wsgi.py) (`wsgi:application`), `ProductionConfig`, `waitress==3.0.2`, `gunicorn==27.0.1` | Place behind Nginx / Caddy TLS reverse proxy; increase workers only after Redis rate limiting is wired. |
| **Debug & Startup Fail-Closed Guards** | `DEBUG=False`, `TESTING=False`, `SESSION_COOKIE_SECURE=True`, `WTF_CSRF_ENABLED=True`, `validate_production_configuration()` | Supply real secrets via host secret manager / systemd environment; never run `wsgi.py` with dev `.env` defaults. |
| **Reverse Proxy Headers (`ProxyFix`)** | Conditional IP/CIDR-allowlisted `TrustedProxyMiddleware` (`app/proxy.py`) wrapping Werkzeug `ProxyFix` (`x_for=1, x_proto=1`; host/port/prefix `0`; disabled by default; optional `REQUIRE_TRUSTED_PROXY=1` origin lock) | Deploy Nginx/Caddy TLS terminator on `443` forwarding to private loopback Gunicorn (`127.0.0.1:8000`) with `TRUSTED_PROXY_IPS=127.0.0.1,::1`. |
| **Database Portability (`app/db.py`)** | `ProductionConfig` & `init_database_schema()` support explicit MySQL 8.4 host, ports (`3306`, `3307`, custom), pre-provisioned DBs (no `CREATE DATABASE`), TLS CA verification (`ssl_verify_cert=True`), and `--target-database` authorization | Verify provider CA certificate and least-privilege grants (`SELECT/INSERT/UPDATE/DELETE` runtime vs temporary DDL during `init-db`) before go-live. |
| **Rate Limiting Store** | Process-local `threading.Lock` sliding-window limiters work cleanly with `workers=1` | Add shared Redis backing before scaling beyond 1 WSGI worker process. |
| **Blockchain Node & Keys** | Blocks accidental `127.0.0.1:8545` fallback in `wsgi.py`; Sepolia target stubbed in `hardhat.config.ts` | Deploy `AuraTraceRegistry` to Sepolia/L2 testnet or managed EVM node; manage `admin` via multi-sig/hardware wallet. |
| **Private File Storage (`uploads/`)** | Stored outside `app/static/`, validated by Pillow re-encoding + EXIF strip + PDF directives | Mount encrypted persistent disk volume with off-host backups (plus AV scan if scaled). |
| **Dependency Audit** | Core Python runtime (`Flask 3.1.3`, `Web3.py 8.0.0`, `Waitress 3.0.2`, `Gunicorn 27.0.1`) compatible on Python 3.11 | Run online `pip-audit` in CI before public hosting (`npm audit --omit=dev` for `blockchain/` runtime: `0` issues). |

---

## 6. Cloud MySQL 8.4 TLS, Least-Privilege & Authorized Migration Guide

### Provider-Specific CA Certificate Configuration

AURA TRACE requires `ssl_verify_cert=True` (`ssl_disabled=False`) on verified MySQL TLS connections and rejects `MYSQL_SSL_DISABLED=1` or `MYSQL_SSL_VERIFY_CERT=0` workarounds.

- **AWS RDS / Aurora MySQL 8.4 (Port `3306`):** Download the regional RDS certificate bundle (`global-bundle.pem`), place it read-only at e.g. `/etc/ssl/certs/aws-rds-global-bundle.pem`, and set `MYSQL_SSL_CA=/etc/ssl/certs/aws-rds-global-bundle.pem` with `MYSQL_SSL_VERIFY_IDENTITY=1`.
- **Azure Database for MySQL – Flexible Server (Port `3306`):** Set `MYSQL_SSL_CA` to the DigiCert Global Root G2 / provider PEM bundle recommended by Azure (`DigiCertGlobalRootG2.crt.pem`) and keep `MYSQL_SSL_VERIFY_IDENTITY=1`.
- **Google Cloud SQL (MySQL 8.4):** Mount the instance's `server-ca.pem` as `MYSQL_SSL_CA=/etc/ssl/certs/cloudsql-server-ca.pem` (or connect via Cloud SQL Auth Proxy over local TCP/Unix socket).
- **DigitalOcean / Aiven Managed MySQL (Custom Port e.g. `25060`):** Download the cluster CA certificate PEM (`ca-certificate.crt`) and set `MYSQL_PORT=25060` + `MYSQL_SSL_CA=/etc/ssl/certs/do-mysql-ca.pem`.
- **Providers Using Public Trusted CAs (e.g. Mozilla / DigiCert Root):** Leaving `MYSQL_SSL_CA` unset on a non-local `MYSQL_HOST` automatically uses `certifi.where()` with `ssl_verify_cert=True` and `ssl_verify_identity=True`.

### Pre-Provisioned Schema Initialization & Least Privilege

1. Create the empty database (`CREATE DATABASE auratrace_prod CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;`) via your cloud provider console/admin account without granting `CREATE DATABASE` or `DROP` privileges to the runtime web user.
2. Run idempotent migrations explicitly authorizing the target database name (all migrations `001`–`012` run inside the already-connected schema without `CREATE DATABASE` or `USE`):
   ```bash
   ./venv/bin/flask --app wsgi.py init-db --target-database auratrace_prod
   ./venv/bin/flask --app wsgi.py seed-herbs
   ./venv/bin/flask --app wsgi.py create-admin
   ```
3. Restrict the runtime application account (`MYSQL_USER`) to `SELECT, INSERT, UPDATE, DELETE` on `auratrace_prod.*` (no `DROP`, `ALTER`, or `GRANT` at runtime).
4. Local development on Windows (`127.0.0.1:3307/auratrace`) preserves `Config`, and isolated tests (`auratrace_test`) continue using `tests/test_isolation.py` strictly.

---

## 7. Reverse Proxy Hardening & Private Origin Binding

Bind Gunicorn (`127.0.0.1:8000`) or Waitress (`127.0.0.1:8080`) exclusively to loopback or an isolated private interface, block direct public access to port `8000`/`8080` at the firewall, and expose only ports `80`/`443` through Nginx or Caddy.

- **Proxy Environment Settings (Single Reverse Proxy on Same Host):**
  ```ini
  TRUST_PROXY_HEADERS=1
  TRUSTED_PROXY_IPS=127.0.0.1,::1
  REQUIRE_TRUSTED_PROXY=1
  PROXY_FIX_X_FOR=1
  PROXY_FIX_X_PROTO=1
  PROXY_FIX_X_HOST=0
  PROXY_FIX_X_PORT=0
  PROXY_FIX_X_PREFIX=0
  ```

- **Hardened Nginx Server Block (Overwrites Client Forwarding Headers):**
  ```nginx
  server {
      listen 80;
      listen [::]:80;
      server_name trace.example.org;
      return 301 https://$host$request_uri;
  }

  server {
      listen 443 ssl http2;
      listen [::]:443 ssl http2;
      server_name trace.example.org;

      ssl_certificate     /etc/letsencrypt/live/trace.example.org/fullchain.pem;
      ssl_certificate_key /etc/letsencrypt/live/trace.example.org/privkey.pem;
      client_max_body_size 8M;

      location / {
          proxy_pass http://127.0.0.1:8000;
          proxy_http_version 1.1;

          # Overwrite untrusted client forwarding headers completely
          proxy_set_header Host $host;
          proxy_set_header X-Forwarded-For $remote_addr;
          proxy_set_header X-Forwarded-Proto $scheme;
          proxy_set_header X-Forwarded-Host "";
          proxy_set_header X-Forwarded-Port "";
          proxy_set_header X-Forwarded-Prefix "";
      }
  }
  ```

Local development (`python run.py` / `127.0.0.1:5000`) retains `TRUST_PROXY_HEADERS=0` and requires no reverse proxy.


