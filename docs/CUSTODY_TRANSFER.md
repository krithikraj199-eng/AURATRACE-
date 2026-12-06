# AURA TRACE — Supply Chain Custody Transfer & Handover Architecture (Day 11)

## 1. Two-Party Handover State Machine (`app/services/custody_service.py`)

Day 11 activates verified, whole-batch physical handover tracking across active supply chain roles while preserving separation between off-chain server custody and on-chain wallet transaction anchoring.

### Allowed Stage Transitions
| Sender Role | Target Role | `transfer_stage` | Required Batch Status |
|---|---|---|---|
| `farmer_collector` | `transporter` | `collection_to_transport` | `collected` |
| `transporter` | `processor` | `transport_to_processor` | `in_transit` |
| `processor` | `manufacturer` | `processor_to_manufacturer` | `qa_passed` (with Day 13 QA clearance) |

> **Whole-Batch Transfer Policy:** Transfers remain whole-batch handovers (`transferred_quantity` equals `herb_batches.remaining_quantity` and `unit` matches). For `processor_to_manufacturer`, recipient acceptance transfers `current_custodian_id` to `manufacturer` while preserving `batch_status = 'qa_passed'`, `original_quantity`, `processed_quantity`, and `remaining_quantity`.

### Transfer Status Lifecycle (`custody_transfers.transfer_status`)
1. **`initiated`** — Sender creates handover request; `herb_batches.current_custodian_id` and `batch_status` **do not change**, `record_hash` remains `NULL`, and **no** `blockchain_transactions` row is created.
2. **`received`** (Accepted) — Only the designated `to_user_id` may accept; atomically shifts `herb_batches.current_custodian_id` to `to_user_id`, preserves `batch_status = 'qa_passed'` on `processor_to_manufacturer` (or sets `'in_transit'` on collector/transporter stages), records canonical SHA-256 transfer hash (`hash_schema_version = '1.0'`), inserts a `pending` `blockchain_transactions` row (`entity_type = 'custody_transfer'`, `event_type = 'CUSTODY_TRANSFERRED'`, `tx_hash = NULL`), and appends `CUSTODY_TRANSFER_ACCEPTED` to `audit_logs`.
3. **`disputed`** — Only the designated `to_user_id` may dispute with a mandatory reason (`decision_reason`, `decided_by`, `decided_at`). Custody and quantities remain completely untouched; no blockchain transaction is queued.
4. **`cancelled`** — Only the initiating `from_user_id` may cancel an `initiated`, `in_transit`, or `disputed` transfer with a mandatory reason, preserving the audit trail while unlocking the batch for a corrected dispatch.

*(Any batch with an unresolved transfer in `initiated`, `in_transit`, or `disputed` cannot initiate another concurrent transfer — returning `409 Conflict`.)*

---

## 2. Database Concurrency, Locking & Rollback Protection

- **Consistent Row Lock Ordering:** All write transactions lock **`herb_batches` (`FOR UPDATE`) before `custody_transfers` (`FOR UPDATE`)** to prevent deadlocks and duplicate race conditions under simultaneous multi-connection calls.
- **Unique Deduplication:** `custody_transfers.event_uuid` enforces uniqueness alongside `blockchain_transactions.event_uuid`.
- **Single-Use Replay Guard:** `/custody/transfers/new` requires a single-use `submission_token` stored in the Flask session alongside `Flask-WTF` CSRF protection.
- **Transactional Rollback:** Failures at any point before commit roll back `custody_transfers`, `herb_batches`, `blockchain_transactions`, and `audit_logs` cleanly.

---

## 3. Canonical Custody Transfer Hash Schema (`v1.0`, `app/services/hashing.py`)

When accepted, `hash_custody_transfer_event(...)` serializes UTF-8 compact sorted-key JSON (`schema_version = "1.0"`, `event_type = "CUSTODY_TRANSFERRED"`, `event_uuid`, `batch_code`, `actor_id = to_user_id`, `timestamp_utc = received_time_utc`, and nested immutable `payload` containing `from_user_id`, `to_user_id`, `transfer_stage`, fixed-scale `transferred_quantity`, `unit`, `handover_region`, optional fixed-scale `transfer_latitude`/`transfer_longitude`, `location_capture_method`, `location_accuracy_m`, `location_captured_at_utc`, `transport_vehicle`, `dispatch_time_utc`, `received_time_utc`, and `remarks`). `verify_persisted_transfer_hash(...)` deterministically recomputes and verifies stored digests.

---

## 4. Access Control & Wild-Harvest Privacy

- Routes in `app/routes/custody.py`:
  - `GET /custody/transfers`, `/incoming`, `/outgoing` (participant-scoped; `administrator` gets read-only oversight).
  - `GET/POST /custody/transfers/new` (`farmer_collector`, `transporter`, and `processor` only; `qa_inspector`, `manufacturer`, and `administrator` receive `403`).
  - `GET /custody/transfers/<int:transfer_id>` (strictly `from_user_id`, `to_user_id`, or read-only `administrator`; all others receive `403`).
  - `POST /custody/transfers/<int:transfer_id>/accept`, `/dispute`, `/cancel` (designated recipient/sender checks + CSRF + `409` on finalized state; supports `transporter`, `processor`, and `manufacturer` receipt).
- **Wild-Harvest Coordinate Privacy:** Transfer pages never expose raw `collection_records` origin coordinates, and handover maps for `wild_harvested` batches remain gated (`data-sensitive-wild="true"`) until explicit user click before requesting OpenStreetMap tiles.
