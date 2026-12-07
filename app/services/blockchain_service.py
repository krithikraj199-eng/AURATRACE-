"""AURA TRACE Web3 event anchoring, integrity verification, dependency ordering, and reconciliation service."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Any

from flask import current_app
from web3 import Web3

from app.blockchain import (
    ROLE_ENUM_MAP,
    BlockchainError,
    compute_abi_sha256,
    compute_runtime_bytecode_hash,
    decode_registry_receipt,
    get_onchain_account_role,
    get_registry_contract,
    get_web3_client,
    load_deployment_metadata,
    sha256_hex_to_bytes32,
    simulate_and_build_contract_tx,
    validate_and_checksum_address,
    verify_contract_bytecode,
)
from app.db import db_transaction, fetch_all, fetch_one
from app.services.hashing import (
    verify_persisted_collection_hash,
    verify_persisted_processing_hash,
    verify_persisted_product_hash,
    verify_persisted_quality_hash,
    verify_persisted_transfer_hash,
)
from app.services.upload_security import SAFE_PHOTO_REF_RE, UPLOADS_ROOT

EVENT_FUNCTION_MAP = {
    "BATCH_REGISTERED": "registerHerbBatch",
    "CUSTODY_TRANSFERRED": "recordCustodyTransfer",
    "PROCESSING_RECORDED": "recordProcessing",
    "QUALITY_INSPECTED": "recordQualityInspection",
    "PRODUCT_MANUFACTURED": "registerProduct",
}

VALID_TX_STATUSES = (
    "pending",
    "blocked_prerequisites",
    "awaiting_signature",
    "submitted",
    "confirmed",
    "failed",
    "reconciliation_required",
)


class BlockchainIntegrationError(Exception):
    """Domain exception carrying structured diagnostic blockers and HTTP status."""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        blockers: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.blockers = blockers or []


def _utc_now() -> datetime:
    return datetime.utcnow().replace(microsecond=0)


def _audit_tx(
    cursor,
    *,
    actor_user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | None,
    details: dict[str, Any],
    ip_address: str | None = None,
) -> int:
    cursor.execute(
        """
        INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (actor_user_id, action, entity_type, entity_id, json.dumps(details), ip_address),
    )
    return int(cursor.lastrowid)


# ---------------------------------------------------------------------------
# Step 2 & 9: Deployment Identity & Ephemeral Chain Reset Detection
# ---------------------------------------------------------------------------


def verify_and_record_deployment(*, record_snapshot: bool = True) -> dict[str, Any]:
    """Verify RPC connectivity, chain ID, deployed bytecode, ABI match, and detect node resets."""
    w3 = get_web3_client()
    rpc_url = current_app.config["ETH_RPC_URL"]
    raw_addr = (current_app.config.get("CONTRACT_ADDRESS") or "").strip()

    if not w3.is_connected():
        return {
            "connected": False,
            "rpc_url": rpc_url,
            "contract_address": raw_addr or None,
            "contract_deployed": False,
            "reset_detected": False,
            "error": "Ethereum RPC endpoint unreachable.",
        }

    chain_id = int(w3.eth.chain_id)
    latest_block = int(w3.eth.block_number)
    abi_sha256 = compute_abi_sha256()
    meta = load_deployment_metadata()

    if not raw_addr or not Web3.is_address(raw_addr):
        return {
            "connected": True,
            "rpc_url": rpc_url,
            "chain_id": chain_id,
            "block_number": latest_block,
            "contract_address": None,
            "contract_deployed": False,
            "reset_detected": False,
            "error": "CONTRACT_ADDRESS is unset or malformed.",
        }

    contract_addr = validate_and_checksum_address(raw_addr)
    deployed, code_len = verify_contract_bytecode(w3, contract_addr)
    if not deployed:
        # Mark reset if DB previously had an active deployment at this chain/address or confirmed txs
        prior = fetch_one(
            "SELECT deployment_id, deployment_block_hash FROM blockchain_deployments WHERE is_active = 1 ORDER BY deployment_id DESC LIMIT 1"
        )
        reset_flag = bool(prior)
        return {
            "connected": True,
            "rpc_url": rpc_url,
            "chain_id": chain_id,
            "block_number": latest_block,
            "contract_address": contract_addr,
            "contract_deployed": False,
            "bytecode_bytes": 0,
            "runtime_bytecode_hash": "",
            "abi_sha256": abi_sha256,
            "reset_detected": reset_flag,
            "error": "No bytecode found at CONTRACT_ADDRESS (node restarted or contract not deployed).",
        }

    runtime_bytecode_hash, bytecode_bytes = compute_runtime_bytecode_hash(w3, contract_addr)

    # Resolve block hash and deployer/meta alignment if metadata exists and matches contract address
    deploy_tx_hash = None
    deploy_block_number = None
    deploy_block_hash = None
    deployer_address = None
    network_name = "localhost" if chain_id == 31337 else f"chain-{chain_id}"
    notes: list[str] = []

    if meta and str(meta.get("contractAddress", "")).lower() == contract_addr.lower():
        network_name = str(meta.get("network") or network_name)
        deployer_address = meta.get("deployerAddress")
        cand_tx = meta.get("deploymentTxHash")
        cand_blk = meta.get("blockNumber")
        if cand_tx:
            try:
                rcpt = w3.eth.get_transaction_receipt(cand_tx)
                if rcpt and rcpt.get("contractAddress", "").lower() == contract_addr.lower():
                    deploy_tx_hash = cand_tx
                    deploy_block_number = int(rcpt["blockNumber"])
                    bhash = rcpt["blockHash"].hex()
                    deploy_block_hash = bhash if bhash.startswith("0x") else "0x" + bhash
            except Exception:
                notes.append("Metadata deploymentTxHash not found on current chain state.")
        if deploy_block_hash is None and cand_blk is not None:
            try:
                blk = w3.eth.get_block(int(cand_blk))
                if blk:
                    deploy_block_number = int(blk["number"])
                    bhash = blk["hash"].hex()
                    deploy_block_hash = bhash if bhash.startswith("0x") else "0x" + bhash
            except Exception:
                pass
        if meta.get("runtimeBytecodeHash") and meta["runtimeBytecodeHash"] != runtime_bytecode_hash:
            notes.append("Live runtime bytecode hash differs from exported deployment.json.")

    if deploy_block_hash is None:
        # Fallback: record genesis/current verification block hash when tx receipt unavailable
        try:
            genesis = w3.eth.get_block(0)
            ghash = genesis["hash"].hex()
            deploy_block_hash = ghash if ghash.startswith("0x") else "0x" + ghash
            deploy_block_number = 0
        except Exception:
            deploy_block_hash = None

    prior_active = fetch_one(
        """
        SELECT deployment_id, contract_address, chain_id, deployment_block_hash, runtime_bytecode_hash, abi_sha256
        FROM blockchain_deployments
        WHERE is_active = 1
        ORDER BY deployment_id DESC
        LIMIT 1
        """
    )

    reset_detected = False
    if prior_active:
        same_addr = prior_active["contract_address"].lower() == contract_addr.lower()
        same_chain = int(prior_active["chain_id"]) == chain_id
        same_bhash = (not prior_active.get("deployment_block_hash")) or (
            prior_active["deployment_block_hash"] == deploy_block_hash
        )
        same_code = prior_active["runtime_bytecode_hash"] == runtime_bytecode_hash
        if not (same_addr and same_chain and same_bhash and same_code):
            reset_detected = True
            notes.append("Detected deployment change or Hardhat local node reset compared to previous snapshot.")

    confirmed_count_row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM blockchain_transactions WHERE tx_status = 'confirmed'"
    ) or {}
    confirmed_db_count = int(confirmed_count_row.get("cnt") or 0)

    # Read contract counters safely
    contract = get_registry_contract(w3, contract_addr)
    batches_onchain, events_onchain, products_onchain = contract.functions.getTotalCounts().call()
    onchain_admin = Web3.to_checksum_address(contract.functions.admin().call())

    if confirmed_db_count > 0 and int(events_onchain) == 0:
        reset_detected = True
        notes.append(
            f"Database holds {confirmed_db_count} confirmed anchor(s), but contract reports 0 events (ephemeral chain reset)."
        )

    if record_snapshot:
        same_snapshot = bool(
            prior_active
            and prior_active["contract_address"].lower() == contract_addr.lower()
            and int(prior_active["chain_id"]) == chain_id
            and prior_active.get("deployment_block_hash") == deploy_block_hash
            and prior_active["runtime_bytecode_hash"] == runtime_bytecode_hash
            and prior_active["abi_sha256"] == abi_sha256
        )
        if not same_snapshot:
            now = _utc_now()
            with db_transaction(dictionary=True) as (_, cursor):
                cursor.execute("UPDATE blockchain_deployments SET is_active = 0 WHERE is_active = 1")
                cursor.execute(
                    """
                    INSERT INTO blockchain_deployments (
                        network_name, chain_id, contract_name, contract_address,
                        deployer_address, deployment_tx_hash, deployment_block_number,
                        deployment_block_hash, runtime_bytecode_hash, abi_sha256,
                        is_active, reset_detected, verified_at, notes
                    )
                    VALUES (%s, %s, 'AuraTraceRegistry', %s, %s, %s, %s, %s, %s, %s, 1, %s, %s, %s)
                    """,
                    (
                        network_name,
                        chain_id,
                        contract_addr,
                        deployer_address,
                        deploy_tx_hash,
                        deploy_block_number,
                        deploy_block_hash,
                        runtime_bytecode_hash,
                        abi_sha256,
                        1 if reset_detected else 0,
                        now,
                        "; ".join(notes)[:255] if notes else "Verified active deployment.",
                    ),
                )

    return {
        "connected": True,
        "rpc_url": rpc_url,
        "network_name": network_name,
        "chain_id": chain_id,
        "block_number": latest_block,
        "contract_address": contract_addr,
        "contract_deployed": True,
        "onchain_admin": onchain_admin,
        "deployer_address": deployer_address,
        "deployment_tx_hash": deploy_tx_hash,
        "deployment_block_number": deploy_block_number,
        "deployment_block_hash": deploy_block_hash,
        "bytecode_bytes": bytecode_bytes,
        "runtime_bytecode_hash": runtime_bytecode_hash,
        "abi_sha256": abi_sha256,
        "onchain_counts": {
            "batches": int(batches_onchain),
            "events": int(events_onchain),
            "products": int(products_onchain),
        },
        "reset_detected": reset_detected,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Step 12: Canonical Re-Hash & Uploaded Evidence Digest Verification
# ---------------------------------------------------------------------------


def _verify_uploaded_evidence_file(rel_path: str | None, expected_sha256: str | None = None) -> tuple[bool, str | None, str]:
    """Verify safe evidence file exists under uploads/ and matches stored SHA-256 digest if given."""
    clean_rel = (rel_path or "").strip()
    if not clean_rel:
        if expected_sha256:
            return False, None, "Evidence SHA-256 exists in database, but upload file path is missing."
        return True, None, "No external evidence attachment for this record."

    if not SAFE_PHOTO_REF_RE.match(clean_rel):
        return False, None, f"Unsafe or malformed private upload reference: {clean_rel}"

    target = (UPLOADS_ROOT / clean_rel).resolve()
    uploads_resolved = UPLOADS_ROOT.resolve()
    if not target.is_relative_to(uploads_resolved) or not target.is_file():
        return False, None, f"Evidence file missing on disk at {clean_rel}."

    disk_digest = hashlib.sha256(target.read_bytes()).hexdigest().lower()
    if expected_sha256:
        clean_expected = expected_sha256.strip().lower()
        if disk_digest != clean_expected:
            return False, disk_digest, (
                f"Uploaded evidence digest mismatch for {clean_rel}: disk SHA-256 {disk_digest[:12]}... "
                f"!= recorded {clean_expected[:12]}..."
            )
    return True, disk_digest, "Evidence digest verified."


def verify_event_record_integrity(btx_row: dict[str, Any]) -> dict[str, Any]:
    """Recompute canonical SHA-256 and evidence file digests WITHOUT mutating persisted hashes."""
    entity_type = btx_row["entity_type"]
    entity_id = int(btx_row["entity_id"])
    event_uuid = str(btx_row["event_uuid"]).strip().lower()
    stored_btx_hash = (btx_row.get("data_hash") or "").strip().lower()

    if entity_type == "herb_batch":
        batch = fetch_one(
            """
            SELECT hb.*, h.botanical_name, h.herb_name
            FROM herb_batches hb
            JOIN herbs h ON h.herb_id = hb.herb_id
            WHERE hb.batch_id = %s
            """,
            (entity_id,),
        )
        col = fetch_one(
            "SELECT * FROM collection_records WHERE batch_id = %s ORDER BY collection_id ASC LIMIT 1",
            (entity_id,),
        )
        if not batch or not col:
            return {"ok": False, "reason": "Underlying herb_batch or collection_record missing."}

        ev_ok, disk_photo_sha, ev_msg = _verify_uploaded_evidence_file(col.get("photo_path"))
        if not ev_ok:
            return {"ok": False, "reason": ev_msg, "stored_hash": stored_btx_hash}

        hash_ok, recomputed, _ = verify_persisted_collection_hash(
            batch_row=batch,
            collection_row=col,
            botanical_name=batch["botanical_name"],
            event_uuid=event_uuid,
            photo_sha256=disk_photo_sha,
        )
        record_hash = (col.get("record_hash") or "").strip().lower()

    elif entity_type == "custody_transfer":
        row = fetch_one(
            """
            SELECT ct.*, hb.batch_code
            FROM custody_transfers ct
            JOIN herb_batches hb ON hb.batch_id = ct.batch_id
            WHERE ct.transfer_id = %s
            """,
            (entity_id,),
        )
        if not row:
            return {"ok": False, "reason": "Underlying custody_transfers row missing."}
        if row.get("transfer_status") != "received":
            return {"ok": False, "reason": f"Transfer status is '{row.get('transfer_status')}', expected 'received'."}
        hash_ok, recomputed, _ = verify_persisted_transfer_hash(batch_code=row["batch_code"], transfer_row=row)
        record_hash = (row.get("record_hash") or "").strip().lower()

    elif entity_type == "processing_record":
        row = fetch_one(
            """
            SELECT pr.*, hb.batch_code
            FROM processing_records pr
            JOIN herb_batches hb ON hb.batch_id = pr.batch_id
            WHERE pr.processing_id = %s
            """,
            (entity_id,),
        )
        if not row:
            return {"ok": False, "reason": "Underlying processing_records row missing."}
        ev_ok, _, ev_msg = _verify_uploaded_evidence_file(row.get("photo_path"), row.get("photo_sha256"))
        if not ev_ok:
            return {"ok": False, "reason": ev_msg, "stored_hash": stored_btx_hash}
        hash_ok, recomputed, _ = verify_persisted_processing_hash(batch_code=row["batch_code"], processing_row=row)
        record_hash = (row.get("record_hash") or "").strip().lower()

    elif entity_type == "quality_report":
        row = fetch_one(
            """
            SELECT qr.*, hb.batch_code
            FROM quality_reports qr
            JOIN herb_batches hb ON hb.batch_id = qr.batch_id
            WHERE qr.report_id = %s
            """,
            (entity_id,),
        )
        if not row:
            return {"ok": False, "reason": "Underlying quality_reports row missing."}
        ev_ok, _, ev_msg = _verify_uploaded_evidence_file(row.get("certificate_path"), row.get("certificate_sha256"))
        if not ev_ok:
            return {"ok": False, "reason": ev_msg, "stored_hash": stored_btx_hash}
        hash_ok, recomputed, _ = verify_persisted_quality_hash(batch_code=row["batch_code"], report_row=row)
        record_hash = (row.get("record_hash") or "").strip().lower()

    elif entity_type == "product":
        row = fetch_one("SELECT * FROM products WHERE product_id = %s", (entity_id,))
        if not row:
            return {"ok": False, "reason": "Underlying products row missing."}
        ev_ok, _, ev_msg = _verify_uploaded_evidence_file(row.get("photo_path"), row.get("photo_sha256"))
        if not ev_ok:
            return {"ok": False, "reason": ev_msg, "stored_hash": stored_btx_hash}
        ingredients = fetch_all(
            """
            SELECT pi.*, hb.batch_code, hb.herb_id
            FROM product_ingredients pi
            JOIN herb_batches hb ON hb.batch_id = pi.batch_id
            WHERE pi.product_id = %s
            ORDER BY pi.batch_id ASC
            """,
            (entity_id,),
        )
        hash_ok, recomputed, _ = verify_persisted_product_hash(product_row=row, ingredient_rows=ingredients)
        record_hash = (row.get("record_hash") or "").strip().lower()

    else:
        return {"ok": False, "reason": f"Unsupported entity_type '{entity_type}'."}

    matches_all = bool(hash_ok and record_hash and stored_btx_hash == record_hash and recomputed == stored_btx_hash)
    if not matches_all:
        return {
            "ok": False,
            "stored_hash": stored_btx_hash,
            "record_hash": record_hash,
            "recomputed_hash": recomputed,
            "reason": (
                "Integrity mismatch detected: off-chain record or evidence modified after canonical SHA-256 fingerprint generation. "
                "Submission blocked without altering stored hashes."
            ),
        }

    return {
        "ok": True,
        "stored_hash": stored_btx_hash,
        "recomputed_hash": recomputed,
        "reason": "Canonical JSON and uploaded evidence SHA-256 integrity verified.",
    }


# ---------------------------------------------------------------------------
# Step 10, 11, 13, 14, 15: Dependency Check, Historical Actor & Preparation
# ---------------------------------------------------------------------------


def _load_event_context(btx_row: dict[str, Any]) -> dict[str, Any]:
    """Resolve underlying operational entity, historical signer ID, and sanitized on-chain inputs."""
    entity_type = btx_row["entity_type"]
    entity_id = int(btx_row["entity_id"])

    if entity_type == "herb_batch":
        row = fetch_one(
            """
            SELECT hb.batch_id, hb.batch_code, hb.collector_id, h.herb_name, h.botanical_name
            FROM herb_batches hb
            JOIN herbs h ON h.herb_id = hb.herb_id
            WHERE hb.batch_id = %s
            """,
            (entity_id,),
        )
        if not row:
            raise BlockchainIntegrationError("Collection batch not found.", 404)
        return {
            "historical_signer_id": int(row["collector_id"]),
            "expected_role": "farmer_collector",
            "batch_code": row["batch_code"],
            "batch_id": int(row["batch_id"]),
            "herb_code": row["herb_name"].strip().upper()[:40],
        }

    if entity_type == "custody_transfer":
        row = fetch_one(
            """
            SELECT ct.transfer_id, ct.batch_id, ct.from_user_id, ct.to_user_id,
                   ct.transfer_stage, hb.batch_code
            FROM custody_transfers ct
            JOIN herb_batches hb ON hb.batch_id = ct.batch_id
            WHERE ct.transfer_id = %s
            """,
            (entity_id,),
        )
        if not row:
            raise BlockchainIntegrationError("Custody transfer record not found.", 404)
        # Initiating custodian MUST sign recordCustodyTransfer because contract checks currentCustodian == msg.sender
        return {
            "historical_signer_id": int(row["from_user_id"]),
            "expected_role": None,  # Any authorized stakeholder holding current custody
            "recipient_user_id": int(row["to_user_id"]),
            "batch_code": row["batch_code"],
            "batch_id": int(row["batch_id"]),
            "sanitized_note": f"STAGE:{row['transfer_stage']}|TR:{row['transfer_id']}",
        }

    if entity_type == "processing_record":
        row = fetch_one(
            """
            SELECT pr.processing_id, pr.batch_id, pr.processor_id, pr.process_type, hb.batch_code
            FROM processing_records pr
            JOIN herb_batches hb ON hb.batch_id = pr.batch_id
            WHERE pr.processing_id = %s
            """,
            (entity_id,),
        )
        if not row:
            raise BlockchainIntegrationError("Processing record not found.", 404)
        return {
            "historical_signer_id": int(row["processor_id"]),
            "expected_role": "processor",
            "batch_code": row["batch_code"],
            "batch_id": int(row["batch_id"]),
            "process_type": row["process_type"].upper(),
            "sanitized_note": f"PROC:{row['processing_id']}",
        }

    if entity_type == "quality_report":
        row = fetch_one(
            """
            SELECT qr.report_id, qr.batch_id, qr.inspector_id, qr.report_code,
                   qr.overall_status, hb.batch_code
            FROM quality_reports qr
            JOIN herb_batches hb ON hb.batch_id = qr.batch_id
            WHERE qr.report_id = %s
            """,
            (entity_id,),
        )
        if not row:
            raise BlockchainIntegrationError("Quality inspection report not found.", 404)
        if row["overall_status"] not in ("passed", "failed"):
            raise BlockchainIntegrationError(
                f"Quality report status '{row['overall_status']}' cannot be anchored as binary Approved/Rejected verdict.",
                409,
            )
        return {
            "historical_signer_id": int(row["inspector_id"]),
            "expected_role": "quality_inspector",
            "batch_code": row["batch_code"],
            "batch_id": int(row["batch_id"]),
            "approved": row["overall_status"] == "passed",
            "sanitized_note": f"QA:{row['report_code']}|VERDICT:{row['overall_status']}",
        }

    if entity_type == "product":
        row = fetch_one("SELECT product_id, product_code, manufacturer_id FROM products WHERE product_id = %s", (entity_id,))
        if not row:
            raise BlockchainIntegrationError("Product formulation not found.", 404)
        ingredients = fetch_all(
            """
            SELECT pi.batch_id, hb.batch_code
            FROM product_ingredients pi
            JOIN herb_batches hb ON hb.batch_id = pi.batch_id
            WHERE pi.product_id = %s
            ORDER BY hb.batch_code ASC
            """,
            (entity_id,),
        )
        return {
            "historical_signer_id": int(row["manufacturer_id"]),
            "expected_role": "manufacturer",
            "product_code": row["product_code"],
            "product_id": int(row["product_id"]),
            "source_batches": ingredients,
        }

    raise BlockchainIntegrationError(f"Unsupported entity_type '{entity_type}'.", 400)


def _check_wallet_readiness(w3: Web3, contract_addr: str, user_id: int, label: str, required_role: str | None) -> tuple[str | None, list[dict[str, Any]]]:
    blockers: list[dict[str, Any]] = []
    u = fetch_one(
        """
        SELECT user_id, full_name, role, is_active, approval_status,
               wallet_address, wallet_ownership_verified, wallet_governance_state
        FROM users
        WHERE user_id = %s
        """,
        (user_id,),
    )
    if not u:
        blockers.append({"type": "actor_missing", "message": f"{label} user #{user_id} not found."})
        return None, blockers
    if u["approval_status"] != "approved" or not u["is_active"]:
        blockers.append({"type": "actor_inactive", "message": f"{label} ({u['full_name']}) is not approved/active."})
    if not u.get("wallet_address"):
        blockers.append({"type": "wallet_unlinked", "message": f"{label} ({u['full_name']}) has not linked a wallet."})
        return None, blockers
    if not u.get("wallet_ownership_verified"):
        blockers.append({"type": "wallet_unverified", "message": f"{label} wallet has not completed EIP-191 ownership verification."})
        return None, blockers

    wallet = validate_and_checksum_address(u["wallet_address"])
    if required_role and u["role"] != required_role:
        blockers.append({"type": "role_mismatch", "message": f"{label} has DB role '{u['role']}', expected '{required_role}'."})

    try:
        role_info = get_onchain_account_role(w3, contract_addr, wallet)
    except BlockchainError as exc:
        blockers.append({"type": "rpc_error", "message": exc.message})
        return wallet, blockers

    if not role_info["is_authorized"]:
        blockers.append({
            "type": "onchain_unauthorized",
            "message": f"{label} wallet {wallet} is NOT authorized on AuraTraceRegistry.",
        })
    elif required_role and role_info["role_name"] != required_role:
        blockers.append({
            "type": "onchain_role_mismatch",
            "message": f"{label} wallet {wallet} has on-chain role '{role_info['role_name']}', expected '{required_role}'.",
        })
    return wallet, blockers


def evaluate_event_prerequisites(event_uuid: str) -> dict[str, Any]:
    """Evaluate deployment health, canonical hash integrity, dependency order, and actor readiness."""
    btx = fetch_one("SELECT * FROM blockchain_transactions WHERE event_uuid = %s", (event_uuid,))
    if not btx:
        raise BlockchainIntegrationError("Blockchain transaction event not found.", 404)

    target_fn = EVENT_FUNCTION_MAP.get(btx["event_type"])
    if not target_fn:
        raise BlockchainIntegrationError(f"Unsupported event_type '{btx['event_type']}'.", 400)

    deployment = verify_and_record_deployment(record_snapshot=False)
    integrity = verify_event_record_integrity(btx)
    ctx = _load_event_context(btx)
    blockers: list[dict[str, Any]] = []

    if not deployment.get("connected") or not deployment.get("contract_deployed"):
        blockers.append({
            "type": "deployment",
            "message": deployment.get("error") or "Local Ethereum RPC or contract deployment unavailable.",
        })
        return {
            "ready": False,
            "btx": btx,
            "target_function": target_fn,
            "deployment": deployment,
            "integrity": integrity,
            "context": ctx,
            "signer_wallet": None,
            "blockers": blockers,
        }

    if not integrity["ok"]:
        blockers.append({"type": "integrity", "message": integrity["reason"]})

    w3 = get_web3_client()
    contract_addr = deployment["contract_address"]
    contract = get_registry_contract(w3, contract_addr)

    signer_wallet, signer_blockers = _check_wallet_readiness(
        w3, contract_addr, ctx["historical_signer_id"], "Historical Actor", ctx.get("expected_role")
    )
    blockers.extend(signer_blockers)

    to_wallet = None
    if btx["event_type"] == "CUSTODY_TRANSFERRED":
        to_wallet, recip_blockers = _check_wallet_readiness(
            w3, contract_addr, ctx["recipient_user_id"], "Custody Recipient", None
        )
        blockers.extend(recip_blockers)
        ctx["to_wallet"] = to_wallet

    # Dependency checks by event type
    if btx["event_type"] in ("CUSTODY_TRANSFERRED", "PROCESSING_RECORDED", "QUALITY_INSPECTED"):
        prior_rows = fetch_all(
            """
            SELECT event_uuid, event_type, tx_status
            FROM blockchain_transactions
            WHERE batch_code = %s AND tx_record_id < %s
            ORDER BY tx_record_id ASC
            """,
            (ctx["batch_code"], int(btx["tx_record_id"])),
        )
        unconfirmed = [p for p in prior_rows if p["tx_status"] != "confirmed"]
        for u_ev in unconfirmed:
            blockers.append({
                "type": "dependency",
                "event_uuid": u_ev["event_uuid"],
                "message": (
                    f"Prior batch event {u_ev['event_type']} ({u_ev['event_uuid'][:8]}...) "
                    f"must be confirmed on-chain before this event (current status: {u_ev['tx_status']})."
                ),
            })

        # Verify on-chain batch existence and custodian when prior steps appear satisfied
        if not unconfirmed:
            try:
                batch_onchain = contract.functions.getBatch(ctx["batch_code"]).call()
                onchain_custodian = Web3.to_checksum_address(batch_onchain[3])
                onchain_quality = int(batch_onchain[5])
                if btx["event_type"] in ("CUSTODY_TRANSFERRED", "PROCESSING_RECORDED"):
                    if signer_wallet and onchain_custodian.lower() != signer_wallet.lower():
                        blockers.append({
                            "type": "custody_mismatch",
                            "message": (
                                f"On-chain custodian for {ctx['batch_code']} is {onchain_custodian}, "
                                f"expected signer {signer_wallet}."
                            ),
                        })
                if btx["event_type"] == "PROCESSING_RECORDED" and onchain_quality == 2:
                    blockers.append({
                        "type": "quality_rejected",
                        "message": f"Batch {ctx['batch_code']} is marked QualityState.Rejected on-chain.",
                    })
            except Exception as exc:
                blockers.append({
                    "type": "onchain_batch_missing",
                    "message": f"Batch {ctx['batch_code']} cannot be queried on-chain yet: {exc}",
                })

    elif btx["event_type"] == "PRODUCT_MANUFACTURED":
        for sb in ctx.get("source_batches", []):
            sb_code = sb["batch_code"]
            batch_evs = fetch_all(
                """
                SELECT event_uuid, event_type, tx_status
                FROM blockchain_transactions
                WHERE batch_code = %s AND event_type != 'PRODUCT_MANUFACTURED'
                ORDER BY tx_record_id ASC
                """,
                (sb_code,),
            )
            unconf = [p for p in batch_evs if p["tx_status"] != "confirmed"]
            for u_ev in unconf:
                blockers.append({
                    "type": "ingredient_dependency",
                    "event_uuid": u_ev["event_uuid"],
                    "message": (
                        f"Ingredient batch {sb_code} requires prior event {u_ev['event_type']} "
                        f"({u_ev['event_uuid'][:8]}...) to be confirmed first (status: {u_ev['tx_status']})."
                    ),
                })
            if not batch_evs:
                blockers.append({
                    "type": "ingredient_missing_events",
                    "message": f"Ingredient batch {sb_code} has no collection anchor records.",
                })
            elif not unconf:
                try:
                    batch_onchain = contract.functions.getBatch(sb_code).call()
                    onchain_custodian = Web3.to_checksum_address(batch_onchain[3])
                    onchain_quality = int(batch_onchain[5])
                    if onchain_quality != 1:
                        blockers.append({
                            "type": "ingredient_not_approved",
                            "message": f"Ingredient batch {sb_code} is not QualityState.Approved on-chain.",
                        })
                    if signer_wallet and onchain_custodian.lower() != signer_wallet.lower():
                        blockers.append({
                            "type": "ingredient_custody",
                            "message": (
                                f"Manufacturer wallet {signer_wallet} does not hold on-chain custody of {sb_code} "
                                f"(held by {onchain_custodian})."
                            ),
                        })
                except Exception as exc:
                    blockers.append({
                        "type": "ingredient_onchain_error",
                        "message": f"Unable to verify ingredient {sb_code} on-chain: {exc}",
                    })

    return {
        "ready": len(blockers) == 0,
        "btx": btx,
        "target_function": target_fn,
        "deployment": deployment,
        "integrity": integrity,
        "context": ctx,
        "signer_wallet": signer_wallet,
        "blockers": blockers,
    }


def _build_contract_call_for_event(contract, btx: dict[str, Any], ctx: dict[str, Any]):
    event_uuid = str(btx["event_uuid"]).strip().lower()
    data_hash_bytes32 = sha256_hex_to_bytes32(btx["data_hash"])
    ev_type = btx["event_type"]

    if ev_type == "BATCH_REGISTERED":
        return contract.functions.registerHerbBatch(
            ctx["batch_code"],
            event_uuid,
            ctx["herb_code"],
            data_hash_bytes32,
        )
    if ev_type == "CUSTODY_TRANSFERRED":
        return contract.functions.recordCustodyTransfer(
            ctx["batch_code"],
            event_uuid,
            ctx["to_wallet"],
            data_hash_bytes32,
            ctx["sanitized_note"],
        )
    if ev_type == "PROCESSING_RECORDED":
        return contract.functions.recordProcessing(
            ctx["batch_code"],
            event_uuid,
            ctx["process_type"],
            data_hash_bytes32,
            ctx["sanitized_note"],
        )
    if ev_type == "QUALITY_INSPECTED":
        return contract.functions.recordQualityInspection(
            ctx["batch_code"],
            event_uuid,
            bool(ctx["approved"]),
            data_hash_bytes32,
            ctx["sanitized_note"],
        )
    if ev_type == "PRODUCT_MANUFACTURED":
        source_codes = [b["batch_code"] for b in ctx["source_batches"]]
        return contract.functions.registerProduct(
            ctx["product_code"],
            event_uuid,
            source_codes,
            data_hash_bytes32,
        )
    raise BlockchainIntegrationError(f"Unsupported event_type '{ev_type}'.", 400)


def prepare_blockchain_event_tx(
    *,
    event_uuid: str,
    requesting_user_id: int,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Verify integrity/prerequisites, simulate contract call, and prepare unsigned tx payload."""
    clean_uuid = (event_uuid or "").strip().lower()
    eval_res = evaluate_event_prerequisites(clean_uuid)
    btx = eval_res["btx"]

    if btx["tx_status"] == "confirmed":
        raise BlockchainIntegrationError("This event is already confirmed on-chain.", 409)
    if btx["tx_status"] == "submitted":
        raise BlockchainIntegrationError(
            "This event already has a submitted transaction awaiting confirmation/reconciliation.",
            409,
        )

    req_user = fetch_one(
        "SELECT user_id, role, is_active, approval_status FROM users WHERE user_id = %s",
        (requesting_user_id,),
    )
    if not req_user or not req_user["is_active"] or req_user["approval_status"] != "approved":
        raise BlockchainIntegrationError("Active approved user required.", 403)

    historical_signer_id = eval_res["context"]["historical_signer_id"]
    if req_user["role"] != "administrator" and int(req_user["user_id"]) != int(historical_signer_id):
        raise BlockchainIntegrationError(
            "Only the historical responsible actor (or an Administrator preparing the payload for that actor's wallet) may prepare this transaction.",
            403,
        )

    now = _utc_now()
    if not eval_res["ready"]:
        msg = "; ".join(b["message"] for b in eval_res["blockers"])[:500]
        next_status = (
            "failed"
            if any(b["type"] == "integrity" for b in eval_res["blockers"])
            else "blocked_prerequisites"
        )
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE blockchain_transactions
                SET tx_status = %s,
                    target_function = %s,
                    signer_user_id = %s,
                    signer_address = %s,
                    integrity_verified = %s,
                    integrity_checked_at = %s,
                    error_message = %s
                WHERE tx_record_id = %s AND tx_status != 'confirmed'
                """,
                (
                    next_status,
                    eval_res["target_function"],
                    historical_signer_id,
                    eval_res["signer_wallet"],
                    1 if eval_res["integrity"]["ok"] else 0,
                    now,
                    msg,
                    btx["tx_record_id"],
                ),
            )
        raise BlockchainIntegrationError(msg, 409, blockers=eval_res["blockers"])

    w3 = get_web3_client()
    contract_addr = eval_res["deployment"]["contract_address"]
    contract = get_registry_contract(w3, contract_addr)
    contract_fn = _build_contract_call_for_event(contract, btx, eval_res["context"])

    try:
        unsigned_tx = simulate_and_build_contract_tx(
            w3,
            contract_fn,
            eval_res["signer_wallet"],
            chain_id=eval_res["deployment"]["chain_id"],
        )
    except BlockchainError as exc:
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE blockchain_transactions
                SET tx_status = 'failed',
                    integrity_verified = 1,
                    integrity_checked_at = %s,
                    error_message = %s
                WHERE tx_record_id = %s AND tx_status != 'confirmed'
                """,
                (now, exc.message[:500], btx["tx_record_id"]),
            )
        raise BlockchainIntegrationError(exc.message, exc.status_code) from exc

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            UPDATE blockchain_transactions
            SET tx_status = 'awaiting_signature',
                target_function = %s,
                signer_user_id = %s,
                signer_address = %s,
                unsigned_payload_json = %s,
                integrity_verified = 1,
                integrity_checked_at = %s,
                contract_address = %s,
                chain_id = %s,
                deployment_block_hash = %s,
                nonce_used = %s,
                error_message = NULL
            WHERE tx_record_id = %s AND tx_status != 'confirmed'
            """,
            (
                eval_res["target_function"],
                historical_signer_id,
                eval_res["signer_wallet"],
                json.dumps(unsigned_tx),
                now,
                contract_addr,
                eval_res["deployment"]["chain_id"],
                eval_res["deployment"]["deployment_block_hash"],
                unsigned_tx["nonce"],
                btx["tx_record_id"],
            ),
        )
        _audit_tx(
            cursor,
            actor_user_id=requesting_user_id,
            action="BLOCKCHAIN_TX_PREPARED",
            entity_type="blockchain_transaction",
            entity_id=int(btx["tx_record_id"]),
            details={
                "event_uuid": clean_uuid,
                "event_type": btx["event_type"],
                "target_function": eval_res["target_function"],
                "signer_user_id": historical_signer_id,
                "signer_address": eval_res["signer_wallet"],
                "estimated_gas": unsigned_tx["estimatedGas"],
            },
            ip_address=ip_address,
        )

    return {
        "event_uuid": clean_uuid,
        "event_type": btx["event_type"],
        "target_function": eval_res["target_function"],
        "signer_user_id": historical_signer_id,
        "signer_address": eval_res["signer_wallet"],
        "tx_status": "awaiting_signature",
        "unsigned_tx": unsigned_tx,
    }


def _finalize_confirmed_receipt(
    *,
    btx: dict[str, Any],
    decoded: dict[str, Any],
    contract_addr: str,
    chain_id: int,
    actor_user_id: int,
    ip_address: str | None = None,
    reconciled: bool = False,
) -> dict[str, Any]:
    now = _utc_now()
    # Verify emitted RecordHashAnchored or entity event dataHash matches stored data_hash
    expected_bytes32_hex = "0x" + btx["data_hash"].strip().lower()
    matching_anchor = any(
        ev["event"] in ("RecordHashAnchored", "ProductRegistered", "HerbBatchRegistered", "CustodyTransferred", "ProcessingRecorded", "QualityInspected")
        and str(ev["args"].get("dataHash", "")).lower() == expected_bytes32_hex
        for ev in decoded.get("events", [])
    )
    if decoded.get("events") and not matching_anchor:
        raise BlockchainIntegrationError(
            "Emitted transaction event dataHash does not match AURA TRACE canonical record hash.",
            409,
        )

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            UPDATE blockchain_transactions
            SET tx_status = 'confirmed',
                tx_hash = %s,
                block_number = %s,
                block_hash = %s,
                gas_used = %s,
                contract_address = %s,
                chain_id = %s,
                receipt_json = %s,
                confirmed_at = %s,
                reconciled_at = %s,
                error_message = NULL
            WHERE tx_record_id = %s
            """,
            (
                decoded["tx_hash"],
                decoded["block_number"],
                decoded["block_hash"],
                decoded["gas_used"],
                contract_addr,
                chain_id,
                json.dumps(decoded),
                now,
                now if reconciled else None,
                btx["tx_record_id"],
            ),
        )
        _audit_tx(
            cursor,
            actor_user_id=actor_user_id,
            action="BLOCKCHAIN_TX_RECONCILED" if reconciled else "BLOCKCHAIN_TX_CONFIRMED",
            entity_type="blockchain_transaction",
            entity_id=int(btx["tx_record_id"]),
            details={
                "event_uuid": btx["event_uuid"],
                "tx_hash": decoded["tx_hash"],
                "block_number": decoded["block_number"],
                "gas_used": decoded["gas_used"],
                "reconciled": reconciled,
            },
            ip_address=ip_address,
        )

    return {
        "event_uuid": btx["event_uuid"],
        "tx_status": "confirmed",
        "tx_hash": decoded["tx_hash"],
        "block_number": decoded["block_number"],
        "block_hash": decoded["block_hash"],
        "gas_used": decoded["gas_used"],
        "events": decoded["events"],
    }


def submit_or_confirm_blockchain_event(
    *,
    event_uuid: str,
    actor_user_id: int,
    tx_hash: str | None = None,
    raw_tx_hex: str | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Broadcast raw signed tx (or track MetaMask tx_hash), await receipt, and persist verified anchor."""
    clean_uuid = (event_uuid or "").strip().lower()
    if not tx_hash and not raw_tx_hex:
        raise BlockchainIntegrationError("Provide either a transaction hash or signed raw transaction.", 400)

    btx = fetch_one("SELECT * FROM blockchain_transactions WHERE event_uuid = %s", (clean_uuid,))
    if not btx:
        raise BlockchainIntegrationError("Blockchain transaction event not found.", 404)
    if btx["tx_status"] == "confirmed":
        raise BlockchainIntegrationError("Event anchor is already confirmed on-chain.", 409)
    if btx["tx_status"] not in ("awaiting_signature", "submitted", "reconciliation_required"):
        raise BlockchainIntegrationError(
            f"Transaction must be prepared (`awaiting_signature`) before submission (current: {btx['tx_status']}).",
            409,
        )

    actor = fetch_one(
        "SELECT user_id, role, is_active, approval_status FROM users WHERE user_id = %s",
        (actor_user_id,),
    )
    if not actor or not actor["is_active"] or actor["approval_status"] != "approved":
        raise BlockchainIntegrationError("Active approved user required.", 403)
    if actor["role"] != "administrator" and int(btx.get("signer_user_id") or 0) != int(actor_user_id):
        raise BlockchainIntegrationError("Only the assigned signer stakeholder or an Administrator can submit confirmation.", 403)

    w3 = get_web3_client()
    if not w3.is_connected():
        raise BlockchainIntegrationError("Ethereum RPC endpoint unreachable.", 503)
    contract_addr = validate_and_checksum_address(current_app.config.get("CONTRACT_ADDRESS", ""))
    contract = get_registry_contract(w3, contract_addr)
    active_chain = int(w3.eth.chain_id)

    submitted_hash = (tx_hash or "").strip()
    if raw_tx_hex:
        clean_raw = raw_tx_hex.strip()
        if not clean_raw.startswith("0x"):
            clean_raw = "0x" + clean_raw
        try:
            tx_h = w3.eth.send_raw_transaction(bytes.fromhex(clean_raw[2:]))
            submitted_hash = tx_h.hex()
            if not submitted_hash.startswith("0x"):
                submitted_hash = "0x" + submitted_hash
        except Exception as exc:
            with db_transaction(dictionary=True) as (_, cursor):
                cursor.execute(
                    """
                    UPDATE blockchain_transactions
                    SET tx_status = 'failed', retry_count = retry_count + 1, error_message = %s
                    WHERE tx_record_id = %s AND tx_status != 'confirmed'
                    """,
                    (str(exc)[:500], btx["tx_record_id"]),
                )
            raise BlockchainIntegrationError(f"Transaction broadcast rejected by node: {exc}", 409) from exc

    if not submitted_hash.startswith("0x") or len(submitted_hash) != 66:
        raise BlockchainIntegrationError("Invalid Ethereum transaction hash format.", 400)

    now = _utc_now()
    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            UPDATE blockchain_transactions
            SET tx_hash = %s, tx_status = 'submitted', submitted_at = COALESCE(submitted_at, %s),
                contract_address = %s, chain_id = %s
            WHERE tx_record_id = %s AND tx_status != 'confirmed'
            """,
            (submitted_hash, now, contract_addr, active_chain, btx["tx_record_id"]),
        )

    try:
        receipt = w3.eth.wait_for_transaction_receipt(submitted_hash, timeout=30)
    except Exception as exc:
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE blockchain_transactions
                SET tx_status = 'reconciliation_required', error_message = %s
                WHERE tx_record_id = %s AND tx_status != 'confirmed'
                """,
                (f"Pending/timed out awaiting receipt: {exc}"[:500], btx["tx_record_id"]),
            )
        raise BlockchainIntegrationError(
            f"Transaction {submitted_hash} submitted, marked reconciliation_required while awaiting receipt: {exc}",
            504,
        ) from exc

    decoded = decode_registry_receipt(contract, receipt)
    if decoded["to"] and decoded["to"].lower() != contract_addr.lower():
        raise BlockchainIntegrationError("Transaction recipient address does not match AuraTraceRegistry.", 409)

    if decoded["status"] != 1:
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE blockchain_transactions
                SET tx_status = 'failed', block_number = %s, block_hash = %s, gas_used = %s,
                    retry_count = retry_count + 1,
                    error_message = 'On-chain transaction reverted (receipt status=0).'
                WHERE tx_record_id = %s AND tx_status != 'confirmed'
                """,
                (decoded["block_number"], decoded["block_hash"], decoded["gas_used"], btx["tx_record_id"]),
            )
        raise BlockchainIntegrationError("On-chain transaction reverted (receipt status=0).", 409)

    return _finalize_confirmed_receipt(
        btx=btx,
        decoded=decoded,
        contract_addr=contract_addr,
        chain_id=active_chain,
        actor_user_id=actor_user_id,
        ip_address=ip_address,
        reconciled=False,
    )


def reconcile_blockchain_event(
    *,
    event_uuid: str,
    actor_user_id: int,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Recover confirmation state safely when a tx may already have succeeded on-chain."""
    clean_uuid = (event_uuid or "").strip().lower()
    btx = fetch_one("SELECT * FROM blockchain_transactions WHERE event_uuid = %s", (clean_uuid,))
    if not btx:
        raise BlockchainIntegrationError("Blockchain transaction event not found.", 404)
    if btx["tx_status"] == "confirmed":
        return {"event_uuid": clean_uuid, "tx_status": "confirmed", "reconciled": False, "message": "Already confirmed."}

    w3 = get_web3_client()
    if not w3.is_connected():
        raise BlockchainIntegrationError("Ethereum RPC endpoint unreachable.", 503)
    contract_addr = validate_and_checksum_address(current_app.config.get("CONTRACT_ADDRESS", ""))
    contract = get_registry_contract(w3, contract_addr)
    active_chain = int(w3.eth.chain_id)

    # 1. If we already have a tx_hash, inspect receipt directly first
    if btx.get("tx_hash"):
        try:
            receipt = w3.eth.get_transaction_receipt(btx["tx_hash"])
            if receipt:
                decoded = decode_registry_receipt(contract, receipt)
                if decoded["status"] == 1:
                    return _finalize_confirmed_receipt(
                        btx=btx,
                        decoded=decoded,
                        contract_addr=contract_addr,
                        chain_id=active_chain,
                        actor_user_id=actor_user_id,
                        ip_address=ip_address,
                        reconciled=True,
                    )
        except Exception:
            pass

    # 2. Check authoritative on-chain event state by event_uuid (even when tx_hash was lost before DB commit!)
    expected_bytes32 = sha256_hex_to_bytes32(btx["data_hash"])
    try:
        matches, committed_hash = contract.functions.verifyEventHash(clean_uuid, expected_bytes32).call()
    except Exception:
        matches, committed_hash = False, b"\x00" * 32

    if matches:
        # Locate emitted RecordHashAnchored receipt via filtered get_logs scan
        logs = contract.events.RecordHashAnchored().get_logs(from_block=0, to_block="latest")
        matched_receipt = None
        for entry in logs:
            if str(entry["args"].get("eventId", "")).lower() == clean_uuid:
                matched_receipt = w3.eth.get_transaction_receipt(entry["transactionHash"])
                break

        if matched_receipt:
            decoded = decode_registry_receipt(contract, matched_receipt)
            return _finalize_confirmed_receipt(
                btx=btx,
                decoded=decoded,
                contract_addr=contract_addr,
                chain_id=active_chain,
                actor_user_id=actor_user_id,
                ip_address=ip_address,
                reconciled=True,
            )

        # Fallback: event confirmed on-chain even if log scan omitted
        now = _utc_now()
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE blockchain_transactions
                SET tx_status = 'confirmed', contract_address = %s, chain_id = %s,
                    confirmed_at = %s, reconciled_at = %s, error_message = NULL
                WHERE tx_record_id = %s
                """,
                (contract_addr, active_chain, now, now, btx["tx_record_id"]),
            )
        return {
            "event_uuid": clean_uuid,
            "tx_status": "confirmed",
            "reconciled": True,
            "message": f"Recovered via verifyEventHash on {contract_addr}.",
        }

    # Not on-chain yet: reset safely back to pending so it can be cleanly prepared & submitted
    if btx["tx_status"] in ("submitted", "reconciliation_required", "failed"):
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE blockchain_transactions
                SET tx_status = 'pending', error_message = 'Reconciled: event not yet present on current chain state; reset to pending.'
                WHERE tx_record_id = %s AND tx_status != 'confirmed'
                """,
                (btx["tx_record_id"],),
            )
        return {
            "event_uuid": clean_uuid,
            "tx_status": "pending",
            "reconciled": True,
            "message": "Event not found on current chain state; safely reset to pending.",
        }

    return {"event_uuid": clean_uuid, "tx_status": btx["tx_status"], "reconciled": False, "message": "No reconciliation changes needed."}


# ---------------------------------------------------------------------------
# Queries & Dashboards for Admin Console and Stakeholders
# ---------------------------------------------------------------------------


def get_blockchain_overview() -> dict[str, Any]:
    """Collect deployment snapshot, event status counts, and wallet governance summary."""
    deployment = verify_and_record_deployment(record_snapshot=True)
    status_counts = fetch_one(
        """
        SELECT
            COUNT(*) AS total_events,
            COALESCE(SUM(CASE WHEN tx_status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_count,
            COALESCE(SUM(CASE WHEN tx_status = 'blocked_prerequisites' THEN 1 ELSE 0 END), 0) AS blocked_count,
            COALESCE(SUM(CASE WHEN tx_status = 'awaiting_signature' THEN 1 ELSE 0 END), 0) AS awaiting_count,
            COALESCE(SUM(CASE WHEN tx_status = 'submitted' THEN 1 ELSE 0 END), 0) AS submitted_count,
            COALESCE(SUM(CASE WHEN tx_status = 'confirmed' THEN 1 ELSE 0 END), 0) AS confirmed_count,
            COALESCE(SUM(CASE WHEN tx_status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_count,
            COALESCE(SUM(CASE WHEN tx_status = 'reconciliation_required' THEN 1 ELSE 0 END), 0) AS reconciliation_count
        FROM blockchain_transactions
        """
    ) or {}
    recent_deployments = fetch_all(
        "SELECT * FROM blockchain_deployments ORDER BY deployment_id DESC LIMIT 5"
    )
    return {
        "deployment": deployment,
        "event_counts": status_counts,
        "recent_deployments": recent_deployments,
    }


def list_blockchain_events(
    *,
    tx_status: str = "",
    event_type: str = "",
    batch_code: str = "",
    signer_user_id: int | None = None,
    page: int = 1,
    per_page: int = 20,
) -> dict[str, Any]:
    """List pending and anchored operational events with actor and batch context."""
    clauses = []
    params: list[Any] = []
    if tx_status in VALID_TX_STATUSES:
        clauses.append("bt.tx_status = %s")
        params.append(tx_status)
    if event_type in EVENT_FUNCTION_MAP:
        clauses.append("bt.event_type = %s")
        params.append(event_type)
    if batch_code.strip():
        clauses.append("bt.batch_code LIKE %s")
        params.append(f"%{batch_code.strip()}%")
    if signer_user_id is not None:
        uid = int(signer_user_id)
        clauses.append(
            "("
            "bt.signer_user_id = %s OR ("
            "bt.signer_user_id IS NULL AND ("
            "(bt.entity_type = 'herb_batch' AND EXISTS (SELECT 1 FROM herb_batches hb WHERE hb.batch_id = bt.entity_id AND hb.collector_id = %s)) OR "
            "(bt.entity_type = 'custody_transfer' AND EXISTS (SELECT 1 FROM custody_transfers ct WHERE ct.transfer_id = bt.entity_id AND ct.from_user_id = %s)) OR "
            "(bt.entity_type = 'processing_record' AND EXISTS (SELECT 1 FROM processing_records pr WHERE pr.processing_id = bt.entity_id AND pr.processor_id = %s)) OR "
            "(bt.entity_type = 'quality_report' AND EXISTS (SELECT 1 FROM quality_reports qr WHERE qr.report_id = bt.entity_id AND qr.inspector_id = %s)) OR "
            "(bt.entity_type = 'product' AND EXISTS (SELECT 1 FROM products p WHERE p.product_id = bt.entity_id AND p.manufacturer_id = %s))"
            "))"
            ")"
        )
        params.extend([uid, uid, uid, uid, uid, uid])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    cnt_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM blockchain_transactions bt {where_sql}", tuple(params)) or {}
    total_items = int(cnt_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    page = min(page, total_pages)
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT bt.*, u.full_name AS signer_name, u.role AS signer_role, u.wallet_address AS current_signer_wallet
        FROM blockchain_transactions bt
        LEFT JOIN users u ON u.user_id = bt.signer_user_id
        {where_sql}
        ORDER BY bt.tx_record_id ASC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    return {
        "items": rows,
        "page": page,
        "per_page": per_page,
        "total_items": total_items,
        "total_pages": total_pages,
    }


def get_blockchain_event_detail(event_uuid: str) -> dict[str, Any] | None:
    """Inspect a single operational event with live prerequisite, integrity, and on-chain status."""
    clean_uuid = (event_uuid or "").strip().lower()
    row = fetch_one("SELECT * FROM blockchain_transactions WHERE event_uuid = %s", (clean_uuid,))
    if not row:
        return None
    eval_res = evaluate_event_prerequisites(clean_uuid)
    signer = fetch_one(
        """
        SELECT user_id, full_name, email, role, wallet_address,
               wallet_ownership_verified, wallet_governance_state, onchain_role_authorized
        FROM users
        WHERE user_id = %s
        """,
        (eval_res["context"]["historical_signer_id"],),
    )
    onchain_verified = None
    if eval_res["deployment"].get("contract_deployed"):
        try:
            w3 = get_web3_client()
            contract = get_registry_contract(w3, eval_res["deployment"]["contract_address"])
            digest = sha256_hex_to_bytes32(row["data_hash"])
            matches, committed = contract.functions.verifyEventHash(clean_uuid, digest).call()
            onchain_verified = {"matches": bool(matches), "committed_hash": "0x" + bytes(committed).hex()}
        except Exception:
            onchain_verified = None

    return {
        "btx": row,
        "evaluation": eval_res,
        "signer": signer,
        "onchain_verified": onchain_verified,
    }
