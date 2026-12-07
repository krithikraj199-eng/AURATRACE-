# AURA TRACE — Administrator Management & Stakeholder Approval Guide

## 1. Administrator Routes (`app/routes/admin.py`)

Every route under `/admin` is protected by `@admin_required` (`app/auth/decorators.py`), ensuring unauthenticated visitors are redirected (`302`) to `/login` and non-administrator authenticated users receive **HTTP `403`**. State-changing routes accept `POST` only (`GET` returns `405`) and validate `Flask-WTF` CSRF tokens.
*(Ella admin routes-um server-side `@admin_required` + `POST` CSRF protection-oda thaan work aagum; browser-la irundhu directly URL adichu data maatha mudiyadhu.)*

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/admin/users` | Searchable, filterable, allowlist-sorted, paginated stakeholder directory |
| `GET` | `/admin/approvals` | Focused queue of newly registered stakeholders awaiting review |
| `GET` | `/admin/users/<int:user_id>` | Stakeholder detail, wallet-link indicator, governance controls, audit trail |
| `POST` | `/admin/users/<int:user_id>/approve` | Approve pending (or reviewed rejected) stakeholder account |
| `POST` | `/admin/users/<int:user_id>/reject` | Reject pending registration with required reason (`5–500` chars) |
| `POST` | `/admin/users/<int:user_id>/suspend` | Suspend active approved stakeholder (`is_active=0`) with required reason |
| `POST` | `/admin/users/<int:user_id>/reactivate` | Reactivate suspended account only if `approval_status='approved'` |
| `GET` | `/admin/audit-logs` | Paginated administrative audit log viewer filtered by action, actor, date |
| `GET` | `/admin/blockchain` | Deployment identity verification, node reset detection, wallet/event KPIs |
| `GET` | `/admin/blockchain/wallets` | Stakeholder wallet governance queue (`Sync`, `Authorize`, `Revoke`) |
| `GET` | `/admin/blockchain/events` | Operational blockchain event queue with unified search, status chips, and pagination |
| `GET` | `/admin/blockchain/events/<uuid>` | Event prerequisite, canonical re-hash, simulation, 14-point confirmation & reconciliation |
| `POST` | `/admin/blockchain/scan-receipts` | Audit confirmed operational records for the active deployment against live Hardhat receipts |

---

## 2. Separated Account State Machine (`app/services/admin_service.py`)

AURA TRACE strictly separates **approval status** (`users.approval_status`) from **activation status** (`users.is_active`) so moderation decisions never overwrite prior operational history:
*(Approval status-aiyum Active status-aiyum thani-thaniya vechirukkom, adhanala suspended user-ah thirumba approve panna kooda auto-activate aagaama safer-ah irukkum.)*

| Account State Key | `approval_status` | `is_active` | Login Allowed | Badge Style (Icon + Text) |
| --- | --- | --- | --- | --- |
| `pending` | `pending` | `1` or `0` | No (`403`) | Amber (`Pending Review`) |
| `approved_active` | `approved` | `1` | Yes | Green (`Approved & Active`) |
| `rejected` | `rejected` | `1` or `0` | No (`403`) | Red (`Rejected`) |
| `suspended` | `approved` | `0` | No (`403`) | Neutral Grey (`Suspended`) |

### Enforced State Transitions & Concurrency Safety
- All writes lock the target `users` row inside `with db_transaction(dictionary=True)` using `SELECT ... FOR UPDATE`, apply conditional `WHERE` guards (`rowcount == 1`), and write the corresponding `audit_logs` record inside the **same SQL transaction** (if audit logging fails, the status update rolls back cleanly).
- **Approve (`USER_APPROVED`):** Permitted from `pending` (initial approval) or `rejected` (formal reconsideration). Refuses duplicate approval (`409`) and refuses approving a `suspended` account (`409`) so suspension cannot be bypassed.
- **Reject (`USER_REJECTED`):** Permitted only from `pending`; requires a `5–500` character reason; preserves all database rows without deleting accounts.
- **Suspend (`USER_SUSPENDED`):** Permitted only when `approval_status='approved'` and `is_active=1`; requires a `5–500` character reason; preserves all batches, transfers, products, and audit records.
- **Reactivate (`USER_REACTIVATED`):** Permitted only when `approval_status='approved'` and `is_active=0`; never bypasses `pending` or `rejected`.

---

## 3. Security & Safeguard Controls

- **Administrator Lockout & Self-Harm Guards:** Administrators cannot self-suspend (`400`), non-stakeholder (`administrator`) targets are blocked on stakeholder endpoints (`403`), and `_ensure_not_last_active_admin_tx` enforces leaving at least one active approved administrator (`409`).
- **Suspended Wallet Revocation Flag:** When an Admin suspends an account with an active on-chain authorized wallet, `suspend_stakeholder` atomically marks `wallet_governance_state = 'revocation_pending'` and inserts a `wallet_governance_events` row so the Admin Blockchain Console highlights the pending on-chain `revokeAccount` step.
- **Role & Wallet Immutability:** Admin moderation forms (`approve`/`reject`/`suspend`/`reactivate`) never update `users.role` or arbitrary `users.wallet_address`. Wallet linking requires stakeholder EIP-191 ownership proof (`/wallet`), followed by explicit Admin `registerAccount` execution (`/admin/blockchain/wallets`). See [BLOCKCHAIN_INTEGRATION.md](BLOCKCHAIN_INTEGRATION.md).
- **Per-Request Session Revocation:** On every authenticated request, `load_logged_in_user()` in `app/__init__.py` re-reads MySQL `users`. As soon as a user is suspended or no longer `approved`, any active session is cleared (`session.clear()`) and redirected to `/login`.
- **XSS & Secret Exclusion:** All admin remarks/reasons are rendered via Jinja2 autoescaping (`{{ ... }}`), and SQL projections (`SAFE_USER_SELECT_COLUMNS`) strictly exclude `password_hash`, private keys, and secrets.
- **Audit History:** Written append-only by the application (`USER_APPROVED`, `USER_REJECTED`, `USER_SUSPENDED`, `USER_REACTIVATED`, storing `actor_user_id`, `target_user_id`, `previous_state`, `new_state`, `reason`, `ip_address`, `created_at`). Note: MySQL table permissions govern database-level immutability outside the Flask app; the application itself exposes zero edit/delete endpoints for `audit_logs`.

---

## 4. Database Reuse & Initial Administrator Provisioning

- **No Schema Reset or Destructive Changes:** Day 8 reuses existing `users` columns (`approval_status`, `approved_by`, `approved_at`, `is_active`, `wallet_address`) and `audit_logs` (`details_json`, `actor_user_id`, `entity_type`, `entity_id`, `ip_address`, `created_at`). No `DROP TABLE` or migration reset was needed.
- **Interactive CLI Provisioning (`create-admin`):**
  ```powershell
  .\venv\Scripts\flask.exe --app run.py create-admin
  ```
  Refuses to create duplicate administrators if one already exists and never logs passwords.

---

## 5. Web vs Blockchain Authorization

- Approving a stakeholder grants **web platform authentication only** (`MySQL users.approval_status = 'approved'`). It does **not** certify real-world botanical credentials, generate Ethereum private keys, or call `registerAccount` on `AuraTraceRegistry.sol`.
- Suspending a web account blocks Flask sessions and login; on-chain role revocation requires an explicit signed smart-contract transaction in a later blockchain integration milestone.

---

## 6. Known Limitations

- Login rate limiting (`app/auth/rate_limit.py`) stores attempts in single-process memory (not shared across multi-worker Gunicorn/WSGI deployments).
- Two-hour session expiration (`PERMANENT_SESSION_LIFETIME = timedelta(hours=2)`) uses client-signed Flask cookies re-validated against MySQL `is_active` and `approval_status`; server-side session storage or token blocklists are not yet used.
- Wallet linking (`users.wallet_address`) is display-only in Day 8 until on-chain identity synchronization is implemented in later milestones.
