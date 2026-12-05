# AURA TRACE

Blockchain-based botanical traceability web application for Ayurvedic herbs with GPS geo-tagging, supply chain tracking, quality verification, manufacturing records, and QR-based consumer verification.

## Technology Stack

- **Backend:** Python 3.11, Flask, Web3.py, Python `qrcode`
- **Frontend:** HTML5, CSS3, JavaScript, Bootstrap 5, Jinja2, Leaflet.js + OpenStreetMap
- **Database:** MySQL 8.4 LTS (port `3307`, database `auratrace`)
- **Blockchain:** Solidity, Hardhat 3, Node.js (`v24.x`), npm
- **Version Control:** Git & GitHub

## Project Structure

```text
D:\PROJECTS\AURA TRACE
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── db.py
│   ├── blockchain.py
│   ├── routes/
│   ├── services/
│   ├── templates/
│   └── static/
│       ├── css/
│       ├── js/
│       ├── images/
│       └── qrcodes/
├── blockchain/
│   ├── contracts/
│   ├── scripts/
│   └── test/
├── database/
│   └── schema.sql
├── docs/
│   ├── PROJECT_PLAN_25_DAYS.md
│   ├── ARCHITECTURE.md
│   ├── DATABASE_SCHEMA.md
│   └── PROGRESS.md
├── .env.example
├── .gitignore
├── AGENTS.md
├── README.md
├── requirements.txt
└── run.py
```

## Setup Overview

1. Activate the Python 3.11 virtual environment:
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```
2. Configure `.env` from `.env.example` with your local MySQL 8.4 (`port 3307`) credentials and Flask secret key.
3. Start the local Hardhat Ethereum node inside `blockchain/`:
   ```powershell
   npx hardhat node
   ```
4. Run the Flask server:
   ```powershell
   python run.py
   ```
