# AGENTS.md — AURA TRACE Project Guidelines

## Workspace & Environment Rules

- **Workspace root:** `D:\PROJECTS\AURA TRACE`
- **Python runtime:** Always use Python 3.11 (`py -3.11` / `.\venv\Scripts\python.exe`). Do not use Python 3.14 or global `pip`.
- **Database:** MySQL 8.4 LTS (`MySQL84` service) on `127.0.0.1:3307`, database `auratrace`.
  - **CRITICAL:** Do NOT modify, uninstall, or stop the existing `MySQL80` service on port `3306`.
- **Blockchain:** Persistent local Foundry Anvil `v1.11.0` (`127.0.0.1:8545`, `chainId 31337`, state stored privately in `blockchain/anvil_state/primary_state.json` via `--state`, `--state-interval 5`, `--preserve-historical-states`) + Hardhat 3 workspace in `blockchain/` (Node.js `v24.13.0`) for Solidity compilation, deployment scripts (`scripts/deploy.ts`), and automated contract testing.

## Fixed Technology Stack

- **Allowed:** Python 3.11, Flask, Jinja2, Bootstrap, HTML5, CSS3, JavaScript, Leaflet.js, OpenStreetMap, MySQL 8.4, Solidity, Hardhat, Foundry Anvil, Web3.py, Python `qrcode`, Git/GitHub.
- **Disallowed:** React, MongoDB, Docker, paid external APIs, or unapproved frameworks.

## Security Rules

- Never commit or push `.env`, `.env.*` (except `.env.example`), real database passwords, Flask secret keys, GitHub tokens, Ethereum private keys, mnemonics, `blockchain/anvil_state/`, `backups/`, `venv/`, `.venv/`, `node_modules/`, `__pycache__/`, `*.pyc`, logs, sensitive DB dumps, user uploads, or `fix_mysql.py`.
- Always load secrets via `os.getenv` / `python-dotenv` in `app/config.py`.
- Keep `.env.example` synchronized with placeholder values only.
- Never request or expose authentication tokens or passwords in chat.

## Development Workflow

- Follow the 25-day plan in `docs/PROJECT_PLAN_25_DAYS.md`.
- Update `docs/PROGRESS.md` after each verified milestone.
- Verify Flask, MySQL, and Web3 connectivity before marking any phase complete.

---

## GitHub Integration & Permanent Push Workflow

### Repository Configuration

- **Remote name:** `origin`
- **Repository URL:** `https://github.com/krithikraj199-eng/AURATRACE-.git`
- **Primary branch:** `main`
- **Authentication:** Browser-based GitHub auth / Windows Git Credential Manager only (never store or print tokens).

### Trigger Rules

- **Do NOT push automatically without an explicit user push request.**
- When the user asks to push (e.g., *"Push the code to GitHub"*, *"Push the current state"*, *"Push the completed task"*, *"Push today's work"*, *"Update GitHub"*, *"Git push"*, *"Push Day X"*, *"Push the project"*), automatically execute the workflow below without asking the user to repeat the repository URL, remote, or branch.

### Standard Push Workflow

1. Read `AGENTS.md` and `docs/PROGRESS.md`.
2. Identify the latest completed development milestone.
3. Run `git status` and review all modified/untracked files.
4. Run appropriate tests for the modified functionality (stop and report if tests fail).
5. Perform a security/secret scan and confirm `.env`, `venv/`, `node_modules/`, and temporary credential scripts are ignored and untracked.
6. Update `docs/PROGRESS.md` accurately with verified progress.
7. Stage only safe project files (`git add` — never stage `.env` or secret artifacts).
8. Generate an accurate **Conventional Commit** message matching the completed work (commit only if there are staged changes).
9. Fetch from `origin` and safely synchronize with `origin/main` (stop and ask for approval if histories conflict or destructive changes would be needed).
10. Push `main` to `origin` (`git push -u origin main` when upstream is unset).
11. Verify that `origin/main` contains the latest pushed commit hash (`git ls-remote origin refs/heads/main` / `git rev-parse`).
12. Return the **AURA TRACE — GITHUB PUSH REPORT** in simple English with Tanglish explanations in brackets.

### Conventional Commit Message Format

- `chore: initialize project environment`
- `feat(database): implement relational database schema`
- `feat(auth): implement user registration and login`
- `feat(collector): implement herb batch registration`
- `feat(geolocation): integrate GPS capture and Leaflet maps`
- `feat(supply-chain): implement custody transfer tracking`
- `feat(quality): implement batch quality inspection`
- `feat(manufacturing): implement product formulation`
- `feat(blockchain): deploy Solidity traceability contracts`
- `feat(verification): implement blockchain hash verification`
- `feat(qr): implement QR-based consumer portal`
- `fix(database): resolve MySQL authentication issue`
- `style(ui): enhance dashboard design`
- `test: add end-to-end traceability tests`
- `docs: update project documentation`

Never describe unfinished functionality as completed.

### Git Safety Rules

- Never run `git push --force` or `git reset --hard`.
- Never delete remote branches without explicit approval.
- Never overwrite existing remote work or create unnecessary empty commits.
- Never claim a push succeeded unless verified against `origin`.
- Do not make the repository public or alter repository permissions.
- Do not start unrelated development tasks during Git operations.

### Required Push Report Format

Every push response must provide:
- `AURA TRACE — GITHUB PUSH REPORT`
- Repository URL
- Current branch
- Development day / milestone
- Commit message
- Commit hash
- Files added
- Files modified
- Tests performed
- Security check
- Push status
- Remote verification
- Working tree status
- Remaining issues
