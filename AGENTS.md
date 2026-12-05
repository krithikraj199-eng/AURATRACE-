# AGENTS.md — AURA TRACE Project Guidelines

## Workspace & Environment Rules

- **Workspace root:** `D:\PROJECTS\AURA TRACE`
- **Python runtime:** Always use Python 3.11 (`py -3.11` / `.\venv\Scripts\python.exe`). Do not use Python 3.14 or global `pip`.
- **Database:** MySQL 8.4 LTS (`MySQL84` service) on `127.0.0.1:3307`, database `auratrace`.
  - **CRITICAL:** Do NOT modify, uninstall, or stop the existing `MySQL80` service on port `3306`.
- **Blockchain:** Local Hardhat 3 workspace in `blockchain/` using Node.js `v24.13.0` and Solidity.

## Fixed Technology Stack

- **Allowed:** Python 3.11, Flask, Jinja2, Bootstrap, HTML5, CSS3, JavaScript, Leaflet.js, OpenStreetMap, MySQL 8.4, Solidity, Hardhat, Web3.py, Python `qrcode`, Git/GitHub.
- **Disallowed:** React, MongoDB, Docker, paid external APIs, or unapproved frameworks.

## Security Rules

- Never commit `.env`, private keys, database passwords, or generated secrets.
- Always load secrets via `os.getenv` / `python-dotenv` in `app/config.py`.
- Keep `.env.example` synchronized with placeholder values only.

## Development Workflow

- Follow the 25-day plan in `docs/PROJECT_PLAN_25_DAYS.md`.
- Update `docs/PROGRESS.md` after each verified milestone.
- Verify Flask, MySQL, and Web3 connectivity before marking any phase complete.
