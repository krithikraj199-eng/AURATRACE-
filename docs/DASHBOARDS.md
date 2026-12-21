# AURA TRACE — Role-Based Operational Dashboards

## 1. Protected Dashboard Routes (`app/routes/dashboard.py`)

Every stakeholder role signs in and redirects via `/dashboard/` to its dedicated workspace guarded by `@role_required(...)` (`app/auth/decorators.py`):
*(Login pannina udane role-ku thagundha dashboard-ku secure-ah redirect aagum; vera role dashboard open panna 403 varum.)*

| Role Key | Endpoint | Workspace Purpose |
| --- | --- | --- |
| `farmer_collector` | `/dashboard/farmer` | Harvest batches held/created, GPS vs manual harvest counts, blockchain anchor status |
| `transporter` | `/dashboard/transporter` | Incoming/in-transit custody transfers, active vehicle stock, completed handoffs |
| `processor` | `/dashboard/processor` | Facility custody batches, cumulative input/output yield, avg post-processing moisture |
| `quality_inspector` | `/dashboard/quality-inspector` | Platform `qa_pending` batch queue (`ORDER BY updated_at ASC`) and inspector reports |
| `manufacturer` | `/dashboard/manufacturer` | Approved (`qa_passed`) batches with remaining stock, products, QR scan metrics |
| `administrator` | `/dashboard/admin` | Platform KPIs, MySQL/Hardhat node health, pending approval queue link, recent tx & audit feed |

---

## 2. Parameterized Data Service (`app/services/dashboard_service.py`)

- All dashboard numbers are queried directly from MySQL 8.4 (`127.0.0.1:3307`, `auratrace`) using `%s` parameterized queries — zero fabricated demo counts or synthetic hashes.
- **Per-User Isolation:** Farmer, transporter, processor, quality report, and manufacturer product queries filter strictly by `collector_id`, `from_user_id`/`to_user_id`, `processor_id`, `inspector_id`, or `manufacturer_id`.
- **Queue Visibility Policies:**
  - *Quality Inspector Queue:* Displays platform batches marked `batch_status = 'qa_pending'` so any authorized lab inspector can pick up awaiting batches.
  - *Manufacturer Stock Eligibility:* Displays batches marked `batch_status = 'qa_passed'` with `remaining_quantity > 0`.
- **Unit Aggregation Note:** Batch weight summations currently assume uniform units (`kg` default). Mixing `kg`, `g`, and `ton` across batches will require per-unit grouping or `kg` normalization in Phase 2/3 formulation workflows.

---

## 3. Frontend Components

- **Shared Shell & Macros:** [layout.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/layout.html) and [dashboard_macros.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/components/dashboard_macros.html) (`kpi_card`, `empty_table_state`, `tx_status_pill`, `batch_status_pill`, `account_state_pill`).
- **Administrator Integration:** [admin.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/admin.html) connects directly to `/admin/approvals`, `/admin/users`, `/admin/users/<id>`, `/admin/audit-logs`, `/admin/blockchain`, `/admin/blockchain/wallets`, `/admin/blockchain/events`, read-only `/custody/transfers`, read-only `/processor/processing`, read-only `/quality/reports`, and read-only `/manufacturer/products`.
- **Day 15 Stakeholder Wallet Portal:** All stakeholder sidebars in [layout.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/layout.html) surface live wallet governance status badges (`Role Authorized`, `Ownership Verified`, `Linked Unverified`, `Not linked yet`) and connect directly to `/wallet` for EIP-191 verification and personal event anchoring.
- **Day 11 Custody & Day 14 Processor Handoff:** [farmer.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/farmer.html), [transporter.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/transporter.html), [processor.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/processor.html), and [manufacturer.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/manufacturer.html) connect directly to `/custody/transfers`, `/custody/transfers/incoming`, `/custody/transfers/new`, and `/custody/transfers/<transfer_id>` for live two-party acceptance, dispute, cancellation, and `processor_to_manufacturer` delivery.
- **Day 12 Processing Integration:** [processor.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/processor.html) connects to `/processor/batches`, `/processor/processing/new`, `/processor/processing`, and `/processor/processing/<record_id>`, showing unit-grouped input/output yield metrics plus `qa_passed` dispatch links.
- **Day 13 Quality Inspection Integration:** [quality_inspector.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/quality_inspector.html) connects directly to `/quality/queue`, `/quality/reports/new`, `/quality/reports`, and `/quality/reports/<report_id>`.
- **Day 14 Manufacturing Integration:** [manufacturer.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/dashboard/manufacturer.html) activates incoming custody alerts, held QA-passed inventory (`/manufacturer/ingredients`), multi-herb formulation builder (`/manufacturer/products/new`), product directory & traceability tree (`/manufacturer/products/<product_code>`), unit-grouped allocated ingredient metrics, and pending blockchain event counters, connected to Day 19 QR label governance (`/manufacturer/qr`).
- **Day 16 On-Chain Transaction Status Visibility:** `tx_status_pill(tx_status, tx_hash=None, block_number=None)` ([dashboard_macros.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/components/dashboard_macros.html)) and [dashboard_service.py](file:///d:/PROJECTS/AURA%20TRACE/app/services/dashboard_service.py) surface live confirmed transaction hashes, block numbers, and pending/blocked states directly across the Farmer, Transporter, Processor, Quality Inspector, and Manufacturer dashboards. See [BLOCKCHAIN_RECORDING.md](BLOCKCHAIN_RECORDING.md).
- **Day 17 Data Integrity Centre & Stakeholder Verification Actions:** Administrator Integrity Centre (`/admin/integrity`, `/admin/integrity/events`, `/admin/integrity/batches/<batch_code>`, `/admin/integrity/products/<product_code>`) and ownership-gated stakeholder **Verify Integrity** routes (`/integrity/...` linked across Farmer batch detail, Custody transfer detail, Processor record detail, QA report detail, and enhanced Manufacturer product detail) provide read-only three-way SHA-256 verification and inventory consistency checks. See [INTEGRITY_VERIFICATION.md](INTEGRITY_VERIFICATION.md).
- **Day 18 Isolated Tamper Showcase & Audit Breakdown Cards:** Added structured five-part **Integrity Audit Breakdown** panels (`What Was Checked`, `What Failed`, `Original On-Chain Anchor Availability`, `Investigation Status`, and `Verification Source` + scope boundary disclaimer) across [_integrity_event_panel.html](file:///d:/PROJECTS/AURA%20TRACE/app/templates/components/_integrity_event_panel.html), plus the strictly isolated Administrator **Isolated Tamper Showcase** console (`/admin/integrity/demonstration`). See [TAMPER_DETECTION.md](TAMPER_DETECTION.md).
- **Day 19 Product QR Generation, Packaging Labels & Admin Monitoring:** Activated **QR Labels & Tokens** (`/manufacturer/qr`, `/manufacturer/products/<product_code>` QR governance card, PNG/SVG downloads, printable label `/manufacturer/products/<product_code>/qr/label`), consumer landing (`/verify/qr/<qr_token>`), and read-only Administrator **QR Monitoring** (`/admin/qr-codes`). See [QR_SYSTEM.md](QR_SYSTEM.md).
- **Day 23 Performance, Accessibility & UI Refinement:** Unified sidebar labeling under **Workspace Workflows** across all six dashboards, replaced remaining Day 5 lookup placeholders with live `/verify` lookup, added WCAG 2.2 AA contrast (`#4A564A` `--aura-muted`), touch-target, reduced-motion, and ARIA keyboard improvements, and optimized dashboard SQL + MySQL pooling. See [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md) and [ACCESSIBILITY_REPORT.md](ACCESSIBILITY_REPORT.md).
