# AURA TRACE — System Architecture

## High-Level Layers

1. **Presentation Layer (Jinja2 + Bootstrap + Leaflet.js):**
   - Server-rendered HTML5/CSS3/JS pages served by Flask.
   - Interactive harvest & supply chain maps rendered with Leaflet.js and OpenStreetMap tiles.
   - Consumer verification view accessed via QR code URLs.

2. **Application Layer (Flask + Python 3.11):**
   - Modular Blueprints in `app/routes/` and business logic in `app/services/`.
   - `app/db.py` manages parameterized MySQL 8.4 queries (`127.0.0.1:3307`).
   - `app/blockchain.py` communicates with the local Hardhat JSON-RPC node (`127.0.0.1:8545`) using `Web3.py`.
   - `qrcode` generates scannable PNG verification codes stored under `app/static/qrcodes/`.

3. **Persistence Layer (MySQL 8.4 LTS):**
   - Stores rich relational records: users, herb batches, GPS coordinates, lab reports, supply chain transfers, manufacturing batches, and QR metadata.
   - Keeps large metadata off-chain while anchoring cryptographic hashes and state transitions on-chain.

4. **Blockchain Layer (Solidity + Hardhat 3):**
   - Smart contract deployed on the local Hardhat Ethereum network.
   - Records immutable batch IDs, SHA-256 data hashes, stage transitions, and timestamps for tamper verification.
