# AURA TRACE — 25-Day Development Plan

## Phase 1: Setup & Foundation (Days 1–4)
- **Day 1:** Environment inspection (Python 3.11, Node 24, Git, MySQL 8.4 compatibility).
- **Day 2:** Project initialization (folder structure, venv, Flask skeleton, MySQL `auratrace` DB, Hardhat 3, `.env`, Git, docs).
- **Day 3:** Database schema creation (`database/schema.sql`) & authentication roles (Farmer/Collector, Lab/QA, Manufacturer, Admin).
- **Day 4:** Smart contract design (`AuraTraceRegistry.sol`), compilation, unit tests, and local deployment script.

## Phase 2: Core Supply Chain & Geo-Tagging (Days 5–12)
- **Days 5–6:** User authentication, session handling, role-based dashboards.
- **Days 7–8:** Herb harvest registration with GPS geo-tagging (`Leaflet.js` + OpenStreetMap) & on-chain batch hash recording.
- **Days 9–10:** Supply chain custody transfers & transport checkpoints (MySQL + Web3 event logging).
- **Days 11–12:** Quality assurance / lab test verification records & tamper-evident hash anchoring.

## Phase 3: Manufacturing, QR & Consumer Portal (Days 13–19)
- **Days 13–14:** Manufacturing batch processing & herbal formulation linkage.
- **Days 15–16:** Python `qrcode` generation for finished batches & printable labels.
- **Days 17–19:** Public QR consumer verification portal (full farm-to-shelf timeline, GPS harvest map, on-chain proof check).

## Phase 4: Hardening, Testing & Delivery (Days 20–25)
- **Days 20–21:** Input validation, error handling, SQL/Web3 failure guards, UI polish.
- **Days 22–23:** End-to-end integration tests (harvest -> QA -> manufacture -> QR scan -> blockchain verify).
- **Day 24:** Documentation, demo seed data, and deployment/runbook check.
- **Day 25:** Final review, demo walkthrough, and viva/project presentation prep.
