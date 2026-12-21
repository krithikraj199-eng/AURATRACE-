# AURA TRACE — Final Project Presentation Content (11 Slides)

> *Note: Slide content is concise, factual, and formatted ready to transfer into any official V.S.B College of Engineering Technical Campus template.*

---

## Slide 1 — Title Slide
- **Title:** **AURA TRACE** — Blockchain-Based Botanical Traceability of Ayurvedic Herbs
- **Tagline:** *From Roots to Remedies — Every Step, Verified.*
- **Department:** Artificial Intelligence and Data Science
- **Institution:** V.S.B College of Engineering Technical Campus, Coimbatore
- **Team & Guide:** `[Student Name(s) / Roll Number(s)]` | Guided by `[Guide Name, Designation]` | `[Academic Year]`
- **Visual Asset:** [Homepage Hero (`04-after-homepage-1440.png`)](../screenshots/day23/04-after-homepage-1440.png)

---

## Slide 2 — Agenda
1. Introduction & Supply-Chain Motivation
2. Literature Survey & Research Gaps
3. Problem Statement & Core Objectives
4. Proposed Hybrid Methodology
5. System Architecture & 16-Table Schema
6. Core Supply-Chain & Integrity Modules
7. Technology Stack
8. Implementation Results, Device Tests & Performance Benchmarks
9. Conclusion, Scope Boundaries & Future Work

---

## Slide 3 — Abstract
- Ayurvedic formulations face substitution, retrospective data tampering, unverified quality claims, and harvest location privacy risks.
- **AURA TRACE** pairs a **16-table MySQL 8.4 relational ledger** (`Decimal` stock accounting, private EXIF-stripped uploads) with an immutable **Solidity (`AuraTraceRegistry`) smart contract** storing canonical **SHA-256** fingerprints.
- Non-custodial **MetaMask (EIP-191)** stakeholder signing enforces custody continuity and quality gates (`qa_failed` blocked from manufacturing).
- Public **QR verification (`ATQR-...`)** exposes 10-stage provenance timelines and ~14 km / ~22 km regional centroids without login, crypto wallets, or raw GPS exposure.

---

## Slide 4 — Introduction & Motivation
- **WHO GACP (2003):** Botanical efficacy and safety rely on accurate species identity, origin tracking, moisture control, and contaminant testing.
- **Pain Points in Traditional Herb Chains:**
  - Disconnected paper logs allow silent retroactive alterations.
  - Database-only hashes fail if an attacker rewrites both SQL row + hash column together.
  - Over-allocation of batch stock or false drying yields corrupt product lineage.
  - Exposing raw wild-harvest GPS threatens endangered medicinal habitats.
- **Visual Cue:** Farm-to-Consumer 6-Role Supply Chain Flowchart ([Diagram 05](diagrams/README.md#5-farm-to-consumer-supply-chain-workflow))

---

## Slide 5 — Literature Survey
| Paper / Reference | Core Focus | Limitation / Opportunity Addressed |
|---|---|---|
| **Uniyal et al. (2024)**, *IEEE ISCS* (`10.1109/ISCS61804.2024.10581263`) | Blockchain + DL transparency for Indian herbal products | Need lightweight relational stock precision + enforceable QA gates |
| **Yao & Zhang (2022)**, *Sensors* (`10.3390/s22093388`) | Ethereum dual storage (on-chain hashes + off-chain payloads) | Add multi-herb partial batch lineage & double-hash tamper checks |
| **Prashar et al. (2020)**, *Sustainability* (`10.3390/su12083497`) | Indian agri stakeholder coordination via Ethereum | Add wild-harvest coordinate buffering & non-bypassable COA PDF checks |
| **WHO GACP (2003) & EIP-191 (2016/2021)** | Botanical collection practices & human-readable wallet signing | Direct blueprint for harvest provenance & wallet governance |

---

## Slide 6 — Problem Statement & Objectives
- **Problem Statement:** Build a tamper-evident, privacy-preserving herbal traceability system tracking raw harvest through multi-herb products without expensive on-chain file storage or compromising wild-harvest GPS coordinates.
- **Five Measurable Objectives:**
  1. Role-Based Access Control across 6 stakeholder roles + admin approval & `scrypt` security.
  2. Exact `Decimal` stock, custody `FOR UPDATE` locking, and solids-conserving drying mass-balance checks.
  3. On-chain Solidity enforcement of roles, custody continuity, and QA pass clearance (`AuraTraceRegistry.sol`).
  4. Three-way SHA-256 verification defeating double-hash database tampering.
  5. Accessible, fast consumer QR portal (`ATQR-...`) with responsive mobile/desktop UX.

---

## Slide 7 — Proposed System & Methodology
- **Dual-Layer Integrity Model:**
  - **Off-Chain (MySQL 8.4 + Private Vault):** Heavy relational data, coordinates, `photo_sha256`, PDF `certificate_sha256`, exact stocks.
  - **On-Chain (Solidity on Persistent Anvil):** Compact `bytes32` SHA-256 digests (`Collection v1.0/v1.1`, `Custody v1.0`, `Processing v1.0`, `Quality v1.0/v1.1`, `Product v1.0`).
- **Four-Check Security & Quality Pipeline:**
  - Admin Account Approval -> EIP-191 Wallet Challenge -> 14-Point Receipt Verification -> Lab QA Gate (`qa_failed` blocked) -> Three-Way Integrity Audit.
- **Visual:** Three-Way SHA-256 Integrity Verification ([Diagram 09](diagrams/README.md#9-three-way-sha-256-integrity-verification-flow))

---

## Slide 8 — System Architecture
- **Four Tiers:** Browser/MetaMask -> Flask 3.1 (11 Blueprints, Security Middleware, Connection Pool) -> MySQL 8.4 (`16` Tables, Migrations `001`–`012`) & Private `uploads/` -> Persistent Foundry Anvil (`8545`, `chainId 31337`).
- **Visual Assets:**
  - System Architecture ([Diagram 01](diagrams/README.md#1-overall-system-architecture))
  - Complete 16-Table ER Overview ([Diagram 03](diagrams/README.md#3-entity-relationship-diagram-all-16-mysql-tables))
  - Admin Integrity Centre ([`11-after-admin-integrity-1440.png`](../screenshots/day23/11-after-admin-integrity-1440.png))

---

## Slide 9 — Modules & Technology Stack
- **6 Stakeholder Workflows:** Collector Registration & Leaflet Geo-Tagging -> Two-Party Custody Handoffs -> Drying/Processing Yield Tracking -> Lab QA & Hardened PDF COAs -> Multi-Herb Formulation -> Cryptographic PNG/SVG QR Labels & Tamper Showcase.
- **Fixed Open Stack:** Python `3.11`, Flask, Jinja2, Bootstrap `5`, JavaScript, MySQL `8.4`, Solidity `0.8.39`, Hardhat `3`, Foundry Anvil `v1.11.0`, Web3.py `8.0`, MetaMask, SHA-256, Leaflet `1.9.4`, OpenStreetMap, `qrcode`, Playwright, Git/GitHub.
- **Visual Assets:** Admin Dashboard ([`06-after-admin-dashboard-1440.png`](../screenshots/day23/06-after-admin-dashboard-1440.png)) & Consumer Portal ([`05-after-consumer-portal-1440.png`](../screenshots/day23/05-after-consumer-portal-1440.png))

---

## Slide 10 — Implementation Results & Verification
- **Automated Testing:** **`171/171` Passing** (`142` Python tests across isolated `auratrace_test` + `29` Hardhat contract tests).
- **Retained Demonstration Proof:** Corrected Harmony Blend `AT-PD-20261220-4C7170` achieves `verified_match`; failed batch (`3F21E6`) blocked; superseded product (`3C2BC3`, `qr_id = 163`) properly returns `HTTP 410`.
- **Day 22 Device Tests (Isolated):** Live MetaMask tx (`580,182` gas, block `#5`), Android geolocation (`±32 m`, unpersisted), and physical camera scan of screen QR (`HTTP 200`, `verified_match`).
- **Day 23 Performance Gains (`n = 15`/route):**
  - `/verify/qr/<token>`: `4,567.97 ms -> 306.52 ms` (**-93.3% / 14.9x**)
  - `/admin/integrity`: `7,300.69 ms -> 617.92 ms` (**-91.5% / 11.8x**)
  - Image Payload: `6.20 MB -> 0.66 MB` (**-89.3%**); 6 viewports (`1920px`–`360px`) passed with `0` overflow/console errors.
- **Visual Assets:** Mobile Responsive Portal ([`10-responsive-portal-360.png`](../screenshots/day23/10-responsive-portal-360.png))

---

## Slide 11 — Conclusion, Scope Boundaries & Future Scope
- **Conclusion:** Delivers verifiable herb provenance, tamper detection even under double-hash SQL attacks, privacy-safe regional mapping, and sub-second interactive verification.
- **Honest Limitations:** Confirms post-anchoring digital integrity rather than physical herb DNA or accredited lab authenticity; screen QR tested (printed durability pending); localhost Anvil + Werkzeug prototype ([DEPLOYMENT_READINESS.md](../DEPLOYMENT_READINESS.md)).
- **Future Enhancements:** Multi-worker Gunicorn/Waitress behind HTTPS + Redis rate limiting, consortium EVM deployment, certified lab API signatures, and ClamAV upload scanning.
- **References:** Uniyal et al. (2024), Yao & Zhang (2022), Prashar et al. (2020), WHO GACP (2003), Swende & Johnson EIP-191, NIST FIPS 180-4, W3C WCAG 2.2.
