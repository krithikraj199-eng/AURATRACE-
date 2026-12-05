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

## Phase 3: Manufacturing, QR & Consumer Portal (Days 13–19)
- **Days 13–14:** Manufacturing batch formulation linking multiple quality-approved `herb_batches` (`registerProduct` on-chain + `product_ingredients` off-chain).
- **Days 15–16:** Python `qrcode` generation for finished batches & printable product labels.
- **Days 17–19:** Public QR consumer verification portal (farm-to-shelf timeline, Leaflet harvest map, live SHA-256 vs on-chain proof verification).

## Phase 4: Hardening, Testing & Delivery (Days 20–25)
- **Days 20–21:** Input validation, stale-node/DB error handling, UI polish, and security audit.
- **Days 22–23:** End-to-end integration tests (harvest → custody → processing → QA → manufacture → QR scan → blockchain verify).
- **Day 24:** Documentation finalization, demo seed data, and deployment runbook check.
- **Day 25:** Final review, demo walkthrough, and project presentation prep.
