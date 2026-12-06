# AURA TRACE — 25-Day Development Plan

*(Updated Day 4: Blockchain foundation moved ahead of frontend development to de-risk smart-contract integration while preserving the 25-day timeline.)*

## Phase 1: Core Infrastructure, Database & Blockchain Foundation (Days 1–4)
- **Day 1 (Completed):** Environment inspection (Python 3.11, Node 24, Git, MySQL 8.4 compatibility).
- **Day 2 (Completed):** Project initialization (folder structure, venv, Flask skeleton, MySQL `auratrace` DB, Hardhat 3, `.env`, Git, docs).
- **Day 3 (Completed):** Normalized 12-table MySQL 8.4 schema (`database/schema.sql`) and parameterized Python data-access layer (`app/db.py`, `app/models/`).
- **Day 4 (Completed):** Solidity smart contract (`AuraTraceRegistry.sol`), 20+ automated Hardhat tests, local deployment on port `8545`, and Web3.py contract verification.

## Phase 2: Authentication, Frontend Foundation & Core Supply Chain (Days 5–12)
- **Days 5–6:** Frontend base layout (`Bootstrap 5` + Jinja2), stakeholder registration/login (`Flask` sessions + RBAC), and role dashboards.
- **Days 7–8:** Herb harvest registration with GPS geo-tagging (`Leaflet.js` + OpenStreetMap), canonical SHA-256 hashing, and on-chain `registerHerbBatch` integration.
- **Days 9–10:** Supply chain custody transfers (`recordCustodyTransfer`), processing logs (`recordProcessing`), and MySQL-to-blockchain `tx_hash` confirmation tracking.
- **Days 11–12:** Quality assurance / lab test verification UI (`recordQualityInspection`) and batch approval/rejection gating.

## Phase 3: Manufacturing, Blockchain Integration, Verification & Consumer Portal (Days 13–22)
- **Day 13 (Completed):** Laboratory quality inspection, contaminant screening, and manufacturer gating (`recordQualityInspection`).
- **Day 14 (Completed):** Ayurvedic product formulation linking multiple QA-approved held batches (`products` + `product_ingredients` + `processor_to_manufacturer` custody).
- **Day 15:** Flask-to-blockchain integration and stakeholder wallet mapping.
- **Day 16:** Authorized blockchain event recording (`registerHerbBatch`, `recordCustodyTransfer`, `recordProcessing`, `recordQualityInspection`, `registerProduct`).
- **Day 17:** Data integrity verification (MySQL vs. Solidity SHA-256 verification).
- **Day 18:** Tampering detection demonstration.
- **Day 19:** Python `qrcode` generation for finished batches & printable product labels.
- **Day 20:** Public consumer verification portal (`/verify` farm-to-shelf timeline & district-level map).
- **Days 21–22:** End-to-end, physical smartphone GPS (HTTPS field check), and security testing.

## Phase 4: Hardening, Final Review & Delivery (Days 23–25)
- **Day 23:** Full regression, edge-case hardening, and UI polish.
- **Day 24:** Documentation finalization, clean demo seed data, and deployment runbook check.
- **Day 25:** Final review, demo walkthrough, and project presentation prep.
