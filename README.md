# AURA TRACE

Blockchain-based botanical traceability web application for Ayurvedic herbs with GPS geo-tagging, supply chain tracking, quality verification, manufacturing records, and QR-based consumer verification.

## Technology Stack

- **Backend:** Python 3.11, Flask, Web3.py, Python `qrcode`
- **Frontend:** HTML5, CSS3, JavaScript, Bootstrap 5, Jinja2, Leaflet.js + OpenStreetMap
- **Database:** MySQL 8.4 LTS (port `3307`, database `auratrace`)
- **Blockchain:** Solidity (`0.8.39`), Hardhat 3 (`3.24.0`), Node.js (`v24.13.0`), npm
- **Version Control:** Git & GitHub

## Project Structure

```text
D:\PROJECTS\AURA TRACE
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── db.py
│   ├── blockchain.py
│   ├── contracts/
│   │   └── AuraTraceRegistry.abi.json
│   ├── models/
│   ├── routes/
│   ├── services/
│   ├── templates/
│   └── static/
├── blockchain/
│   ├── contracts/
│   │   └── AuraTraceRegistry.sol
│   ├── scripts/
│   │   └── deploy.ts
│   ├── test/
│   │   └── AuraTraceRegistry.ts
│   └── hardhat.config.ts
├── database/
│   ├── migrations/
│   ├── init_db.py
│   └── schema.sql
├── docs/
│   ├── ADMINISTRATION.md
│   ├── ARCHITECTURE.md
│   ├── AUTHENTICATION.md
│   ├── BLOCKCHAIN_ARCHITECTURE.md
│   ├── BLOCKCHAIN_INTEGRATION.md
│   ├── BLOCKCHAIN_RECORDING.md
│   ├── CONSUMER_PORTAL.md
│   ├── CUSTODY_TRANSFER.md
│   ├── DASHBOARDS.md
│   ├── DATABASE_SCHEMA.md
│   ├── DEMONSTRATION_GUIDE.md
│   ├── END_TO_END_WORKFLOW.md
│   ├── GEOLOCATION.md
│   ├── HERB_COLLECTION.md
│   ├── INTEGRITY_VERIFICATION.md
│   ├── MANUFACTURING.md
│   ├── PERFORMANCE_REPORT.md
│   ├── PROCESSING.md
│   ├── PROGRESS.md
│   ├── PROJECT_PLAN_25_DAYS.md
│   ├── QR_SYSTEM.md
│   ├── QUALITY_INSPECTION.md
│   ├── ACCESSIBILITY_REPORT.md
│   ├── DEPLOYMENT_READINESS.md
│   ├── SECURITY_AUDIT.md
│   ├── SECURITY_TEST_REPORT.md
│   ├── DEVICE_TESTING_GUIDE.md
│   ├── TAMPER_DETECTION.md
│   ├── TEST_ISOLATION.md
│   └── final/
│       ├── PROJECT_REPORT.md
│       ├── PRESENTATION_CONTENT.md
│       ├── VIVA_QUESTIONS.md
│       ├── DEMONSTRATION_SCRIPT.md
│       ├── TECHNOLOGY_EXPLANATION.md
│       ├── RESULTS_SUMMARY.md
│       └── diagrams/
│           └── README.md
├── tests/
├── .env.example
├── .gitignore
├── AGENTS.md
├── README.md
├── requirements.txt
└── run.py
```

## Setup & Commands

1. Activate Python 3.11 virtual environment:
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```
2. Initialize the MySQL 8.4 schema and migrations (`port 3307`, `auratrace`) and seed the curated botanical catalog:
   ```powershell
   .\venv\Scripts\flask.exe --app run.py init-db --target-database auratrace --allow-primary-local
   .\venv\Scripts\flask.exe --app run.py seed-herbs
   ```
   Optionally provision the initial administrator account interactively:
   ```powershell
   .\venv\Scripts\flask.exe --app run.py create-admin
   ```
3. Compile and test Solidity smart contracts (from `blockchain/`):
   ```powershell
   npx hardhat compile
   npx hardhat test
   ```
4. Start the persistent local Foundry Anvil RPC node (`127.0.0.1:8545`) and deploy `AuraTraceRegistry` via Hardhat (pass `-Bootstrap` ONLY on initial setup):
   ```powershell
   powershell -ExecutionPolicy Bypass -File "blockchain\scripts\start_anvil_primary.ps1" -Bootstrap
   cd blockchain
   npx hardhat run scripts/deploy.ts --network localhost
   ```
   After initial bootstrap, start and stop cleanly with `start_anvil_primary.ps1`, `stop_anvil_primary.ps1`, and `backup_anvil_state.ps1` without losing deployed contracts or on-chain events. Update `CONTRACT_ADDRESS` in `.env` only when deploying a replacement contract.
5. Run the Flask server:
   ```powershell
   .\venv\Scripts\python.exe run.py
   ```
6. Run full Python regression and isolated Day 21 end-to-end tests strictly against the isolated `auratrace_test` schema (`auratrace_test_user` via `TEST_MYSQL_*` in `.env`), isolated ephemeral/temp-persisted Anvil nodes, and isolated temporary upload directories (see [TEST_ISOLATION.md](docs/TEST_ISOLATION.md)):
   ```powershell
   .\venv\Scripts\python.exe -m unittest discover -s tests -p "test_day*.py" -v
   ```
