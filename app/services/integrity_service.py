"""Central read-only Blockchain Data Integrity Verification service for AURA TRACE (Day 17)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from typing import Any
import uuid

from flask import current_app
from web3 import Web3

from app.blockchain import (
    ROLE_ENUM_MAP,
    BlockchainError,
    compute_abi_sha256,
    compute_runtime_bytecode_hash,
    decode_registry_receipt,
    get_web3_client,
    load_deployment_metadata,
    load_registry_abi,
    sha256_hex_to_bytes32,
    validate_and_checksum_address,
    verify_contract_bytecode,
)
from app.db import db_transaction, fetch_all, fetch_one
from app.services.blockchain_service import (
    EVENT_EXPECTED_LOG_MAP,
    EVENT_FUNCTION_MAP,
    _load_event_context,
)
from app.services.hashing import (
    COLLECTION_SCHEMA_VERSION,
    COLLECTION_SCHEMA_VERSION_V1_0,
    PROCESSING_SCHEMA_VERSION,
    PRODUCT_SCHEMA_VERSION,
    QUALITY_SCHEMA_VERSION,
    QUALITY_SCHEMA_VERSION_V1_1,
    TRANSFER_SCHEMA_VERSION,
    verify_persisted_collection_hash,
    verify_persisted_processing_hash,
    verify_persisted_product_hash,
    verify_persisted_quality_hash,
    verify_persisted_transfer_hash,
)
from app.services.upload_security import SAFE_PHOTO_REF_RE, get_uploads_root

SUPPORTED_SCHEMA_VERSIONS: dict[str, tuple[str, ...]] = {
    "BATCH_REGISTERED": (COLLECTION_SCHEMA_VERSION_V1_0, COLLECTION_SCHEMA_VERSION),
    "CUSTODY_TRANSFERRED": (TRANSFER_SCHEMA_VERSION,),
    "PROCESSING_RECORDED": (PROCESSING_SCHEMA_VERSION,),
    "QUALITY_INSPECTED": (QUALITY_SCHEMA_VERSION, QUALITY_SCHEMA_VERSION_V1_1),
    "PRODUCT_MANUFACTURED": (PRODUCT_SCHEMA_VERSION,),
}

INTEGRITY_STATUS_META: dict[str, dict[str, str]] = {
    "verified_match": {
        "label": "Verified Match",
        "badge": "success",
        "summary": "Recalculated SHA-256, persisted hashes, supporting evidence, and independent on-chain proof all match.",
    },
    "integrity_mismatch": {
        "label": "Integrity Mismatch",
        "badge": "danger",
        "summary": "Off-chain record data, stored hashes, transaction calldata, signer, or anchored smart-contract digest do not match.",
    },
    "evidence_missing": {
        "label": "Evidence Missing",
        "badge": "danger",
        "summary": "Expected private supporting photograph or laboratory certificate is missing, unreadable, or outside safe storage.",
    },
    "evidence_mismatch": {
        "label": "Evidence Mismatch",
        "badge": "danger",
        "summary": "Stored supporting photograph or laboratory certificate bytes do not match their recorded SHA-256 digest.",
    },
    "pending_anchor": {
        "label": "Pending Anchor",
        "badge": "warning",
        "summary": "Operational data is valid locally, but the blockchain transaction has not yet been confirmed on-chain.",
    },
    "blockchain_unavailable": {
        "label": "Blockchain Unavailable",
        "badge": "secondary",
        "summary": "Local Ethereum RPC node is unreachable or timed out; local checks remain visible without fabricating on-chain proof.",
    },
    "deployment_mismatch": {
        "label": "Deployment Mismatch",
        "badge": "danger",
        "summary": "Active chain ID, contract address, bytecode fingerprint, or deployment identity differs from the recorded deployment.",
    },
    "incomplete_lineage": {
        "label": "Incomplete Lineage",
        "badge": "warning",
        "summary": "One or more required supply chain stages, dependency links, or ingredient proofs are incomplete or unconfirmed.",
    },
    "reconciliation_required": {
        "label": "Reconciliation Required",
        "badge": "warning",
        "summary": "Database expects confirmation, but transaction receipt or event proof is missing on the active blockchain state.",
    },
    "verification_error": {
        "label": "Verification Error",
        "badge": "danger",
        "summary": "Verification could not proceed due to missing operational metadata or an unsupported canonical schema version.",
    },
}

CUSTODY_STAGE_LABELS = {
    "collection_to_transport": "Farmer/Collector -> Transporter",
    "transport_to_processor": "Transporter -> Processor",
    "processor_to_manufacturer": "Processor -> Manufacturer",
}


def _utc_now() -> datetime:
    return datetime.utcnow().replace(microsecond=0)


def _format_utc_z(dt: datetime | None) -> str | None:
    if not dt:
        return None
    return dt.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_hex(raw: Any) -> str | None:
    if raw is None:
        return None
    if hasattr(raw, "hex"):
        val = raw.hex()
    else:
        val = str(raw).strip()
    if not val:
        return None
    return val if val.startswith("0x") else "0x" + val


def _bytes32_to_hex(raw_bytes32: Any) -> str | None:
    if raw_bytes32 is None:
        return None
    if isinstance(raw_bytes32, (bytes, bytearray)):
        return bytes(raw_bytes32).hex().lower()
    val = str(raw_bytes32).strip().lower()
    if val.startswith("0x"):
        val = val[2:]
    return val or None


def _has_symlink_component(target: Path, root: Path) -> bool:
    try:
        rel_parts = target.relative_to(root).parts
    except ValueError:
        return True
    cur = root
    if cur.is_symlink():
        return True
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def verify_evidence_integrity(
    *,
    rel_path: str | None,
    expected_sha256: str | None = None,
    required: bool = False,
) -> dict[str, Any]:
    """Read-only SHA-256 verification of protected evidence under uploads/ with symlink/traversal safety."""
    clean_rel = (rel_path or "").strip()
    clean_expected = (expected_sha256 or "").strip().lower() or None

    if not clean_rel:
        if clean_expected:
            return {
                "status": "evidence_missing",
                "ok": False,
                "required": True,
                "present": False,
                "expected_sha256": clean_expected,
                "disk_sha256": None,
                "detail": "Evidence SHA-256 exists in database, but relative file path is missing.",
            }
        if required:
            return {
                "status": "evidence_missing",
                "ok": False,
                "required": True,
                "present": False,
                "expected_sha256": None,
                "disk_sha256": None,
                "detail": "Required supporting document or certificate is missing.",
            }
        return {
            "status": "optional_absent",
            "ok": True,
            "required": False,
            "present": False,
            "expected_sha256": None,
            "disk_sha256": None,
            "detail": "Optional supporting photograph not provided.",
        }

    if not SAFE_PHOTO_REF_RE.match(clean_rel):
        return {
            "status": "evidence_missing",
            "ok": False,
            "required": required or bool(clean_expected),
            "present": False,
            "expected_sha256": clean_expected,
            "disk_sha256": None,
            "detail": "Unsafe or invalid private evidence reference blocked by path validation.",
        }

    uploads_root = get_uploads_root()
    uploads_resolved = uploads_root.resolve()
    raw_target = uploads_root / clean_rel
    if _has_symlink_component(raw_target, uploads_root):
        return {
            "status": "evidence_missing",
            "ok": False,
            "required": True,
            "present": False,
            "expected_sha256": clean_expected,
            "disk_sha256": None,
            "detail": "Symlink escape or unsafe link detected in evidence path.",
        }

    target = raw_target.resolve()
    if not target.is_relative_to(uploads_resolved) or not target.is_file():
        return {
            "status": "evidence_missing",
            "ok": False,
            "required": True,
            "present": False,
            "expected_sha256": clean_expected,
            "disk_sha256": None,
            "detail": f"Supporting evidence file missing on disk ({clean_rel}).",
        }

    try:
        disk_bytes = target.read_bytes()
    except OSError as exc:
        return {
            "status": "evidence_missing",
            "ok": False,
            "required": True,
            "present": False,
            "expected_sha256": clean_expected,
            "disk_sha256": None,
            "detail": f"Supporting evidence file could not be read: {exc}",
        }

    disk_sha = hashlib.sha256(disk_bytes).hexdigest().lower()
    if clean_expected and disk_sha != clean_expected:
        return {
            "status": "evidence_mismatch",
            "ok": False,
            "required": True,
            "present": True,
            "expected_sha256": clean_expected,
            "disk_sha256": disk_sha,
            "detail": (
                f"Evidence digest mismatch: disk SHA-256 ({disk_sha[:12]}...) "
                f"!= recorded ({clean_expected[:12]}...)."
            ),
        }

    return {
        "status": "verified",
        "ok": True,
        "required": required or bool(clean_expected),
        "present": True,
        "expected_sha256": clean_expected or disk_sha,
        "disk_sha256": disk_sha,
        "byte_size": len(disk_bytes),
        "detail": "Supporting evidence file verified against SHA-256 digest.",
    }


def _resolve_active_deployment_context() -> dict[str, Any]:
    """Inspect Ethereum RPC and active contract deployment cleanly without throwing on outage."""
    rpc_url = current_app.config["ETH_RPC_URL"]
    raw_addr = (current_app.config.get("CONTRACT_ADDRESS") or "").strip()
    meta = load_deployment_metadata()
    try:
        abi_sha = compute_abi_sha256()
    except Exception:
        abi_sha = None

    try:
        w3 = get_web3_client()
        connected = bool(w3.is_connected())
    except Exception as exc:
        return {
            "available": False,
            "reason": f"Ethereum RPC connection error: {exc}",
            "rpc_url": rpc_url,
            "contract_address": raw_addr or None,
        }

    if not connected:
        return {
            "available": False,
            "reason": "Local Ethereum RPC node is unreachable.",
            "rpc_url": rpc_url,
            "contract_address": raw_addr or None,
        }

    try:
        chain_id = int(w3.eth.chain_id)
        latest_block = int(w3.eth.block_number)
    except Exception as exc:
        return {
            "available": False,
            "reason": f"Ethereum RPC query timed out or failed: {exc}",
            "rpc_url": rpc_url,
            "contract_address": raw_addr or None,
        }

    if not raw_addr or not Web3.is_address(raw_addr):
        return {
            "available": False,
            "deployment_mismatch": True,
            "reason": "Configured CONTRACT_ADDRESS is unset or invalid.",
            "rpc_url": rpc_url,
            "chain_id": chain_id,
            "contract_address": raw_addr or None,
        }

    contract_addr = validate_and_checksum_address(raw_addr)
    try:
        code_bytes = bytes(w3.eth.get_code(contract_addr))
    except Exception:
        code_bytes = b""
    bytecode_len = len(code_bytes)
    deployed = bytecode_len > 0
    if not deployed:
        return {
            "available": True,
            "contract_deployed": False,
            "deployment_mismatch": True,
            "reason": "No bytecode found at configured CONTRACT_ADDRESS (node restarted or contract not deployed).",
            "rpc_url": rpc_url,
            "chain_id": chain_id,
            "latest_block": latest_block,
            "contract_address": contract_addr,
            "abi_sha256": abi_sha,
            "runtime_bytecode_hash": None,
            "deployment_block_hash": None,
        }

    runtime_hash = hashlib.sha256(code_bytes).hexdigest()
    deploy_block_hash: str | None = None
    if meta and str(meta.get("contractAddress", "")).lower() == contract_addr.lower():
        cand_tx = meta.get("deploymentTxHash")
        if cand_tx:
            try:
                rcpt = w3.eth.get_transaction_receipt(cand_tx)
                if rcpt and str(rcpt.get("contractAddress", "")).lower() == contract_addr.lower():
                    deploy_block_hash = _normalize_hex(rcpt["blockHash"])
            except Exception:
                deploy_block_hash = None
    if deploy_block_hash is None:
        try:
            deploy_block_hash = _normalize_hex(w3.eth.get_block(0)["hash"])
        except Exception:
            deploy_block_hash = None

    abi = load_registry_abi()
    contract = w3.eth.contract(address=contract_addr, abi=abi)

    return {
        "available": True,
        "contract_deployed": True,
        "deployment_mismatch": False,
        "w3": w3,
        "contract": contract,
        "rpc_url": rpc_url,
        "chain_id": chain_id,
        "latest_block": latest_block,
        "contract_address": contract_addr,
        "runtime_bytecode_hash": runtime_hash,
        "bytecode_bytes": bytecode_len,
        "abi_sha256": abi_sha,
        "deployment_block_hash": deploy_block_hash,
        # Request-local in-memory dedupe stores (only live inside this call/request context).
        "_ev_cache": {},
        "_batch_cache": {},
        "_block_cache": {},
        "_receipt_cache": {},
        "_tx_cache": {},
        "_supply_ev_cache": {},
    }


def _reconstruct_local_event(btx: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct canonical digest and verify evidence from persisted MySQL + disk bytes (read-only)."""
    entity_type = btx["entity_type"]
    entity_id = int(btx["entity_id"])
    event_type = btx["event_type"]
    event_uuid = str(btx["event_uuid"]).strip().lower()
    queue_hash = (btx.get("data_hash") or "").strip().lower() or None

    base = {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "event_type": event_type,
        "event_uuid": event_uuid,
        "queue_data_hash": queue_hash,
        "operational_record_hash": None,
        "recomputed_hash": None,
        "schema_version": None,
        "entity_code": None,
        "missing_operational_record": False,
        "unsupported_schema": False,
        "evidence": {"status": "not_applicable", "ok": True, "detail": "Not applicable."},
        "canonical_preview_redacted": None,
    }

    supported_versions = SUPPORTED_SCHEMA_VERSIONS.get(event_type)
    if not supported_versions:
        base["unsupported_schema"] = True
        base["error"] = f"Unsupported event_type '{event_type}'."
        return base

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
            base["missing_operational_record"] = True
            base["error"] = "Underlying herb_batches or collection_records row is missing."
            return base

        version = str(col.get("hash_schema_version") or COLLECTION_SCHEMA_VERSION_V1_0)
        base["entity_code"] = batch["batch_code"]
        base["schema_version"] = version
        base["operational_record_hash"] = (col.get("record_hash") or "").strip().lower() or None
        if version not in supported_versions:
            base["unsupported_schema"] = True
            base["error"] = f"Unsupported collection canonical schema version '{version}'."
            return base

        ev = verify_evidence_integrity(rel_path=col.get("photo_path"), expected_sha256=None, required=False)
        base["evidence"] = ev
        if not ev["ok"]:
            return base

        hash_ok, recomputed, canonical_str = verify_persisted_collection_hash(
            batch_row=batch,
            collection_row=col,
            botanical_name=batch["botanical_name"],
            event_uuid=event_uuid,
            photo_sha256=ev.get("disk_sha256"),
        )
        base["recomputed_hash"] = recomputed or None
        base["local_hash_ok"] = hash_ok
        base["canonical_preview_redacted"] = {
            "schema_version": version,
            "event_type": event_type,
            "batch_code": batch["batch_code"],
            "herb_name": batch["herb_name"],
            "botanical_name": batch["botanical_name"],
            "collection_type": col["collection_type"],
            "collection_region": col["collection_region"],
            "photo_present": bool(ev.get("present")),
        }
        return base

    if entity_type == "custody_transfer":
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
            base["missing_operational_record"] = True
            base["error"] = "Underlying custody_transfers row is missing."
            return base

        version = str(row.get("hash_schema_version") or TRANSFER_SCHEMA_VERSION)
        base["entity_code"] = row["batch_code"]
        base["schema_version"] = version
        base["operational_record_hash"] = (row.get("record_hash") or "").strip().lower() or None
        if version not in supported_versions:
            base["unsupported_schema"] = True
            base["error"] = f"Unsupported custody canonical schema version '{version}'."
            return base

        if row.get("transfer_status") != "received":
            base["error"] = f"Custody transfer #{entity_id} is '{row.get('transfer_status')}', awaiting completion."
            return base

        hash_ok, recomputed, _ = verify_persisted_transfer_hash(batch_code=row["batch_code"], transfer_row=row)
        base["recomputed_hash"] = recomputed or None
        base["local_hash_ok"] = hash_ok
        base["canonical_preview_redacted"] = {
            "schema_version": version,
            "event_type": event_type,
            "batch_code": row["batch_code"],
            "transfer_stage": row["transfer_stage"],
            "handover_region": row.get("handover_region"),
        }
        return base

    if entity_type == "processing_record":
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
            base["missing_operational_record"] = True
            base["error"] = "Underlying processing_records row is missing."
            return base

        version = str(row.get("hash_schema_version") or PROCESSING_SCHEMA_VERSION)
        base["entity_code"] = row["batch_code"]
        base["schema_version"] = version
        base["operational_record_hash"] = (row.get("record_hash") or "").strip().lower() or None
        if version not in supported_versions:
            base["unsupported_schema"] = True
            base["error"] = f"Unsupported processing canonical schema version '{version}'."
            return base

        ev = verify_evidence_integrity(
            rel_path=row.get("photo_path"),
            expected_sha256=row.get("photo_sha256"),
            required=False,
        )
        base["evidence"] = ev
        if not ev["ok"]:
            return base

        hash_ok, recomputed, _ = verify_persisted_processing_hash(batch_code=row["batch_code"], processing_row=row)
        base["recomputed_hash"] = recomputed or None
        base["local_hash_ok"] = hash_ok
        base["canonical_preview_redacted"] = {
            "schema_version": version,
            "event_type": event_type,
            "batch_code": row["batch_code"],
            "process_type": row["process_type"],
            "facility_location": row["facility_location"],
        }
        return base

    if entity_type == "quality_report":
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
            base["missing_operational_record"] = True
            base["error"] = "Underlying quality_reports row is missing."
            return base

        version = str(row.get("hash_schema_version") or QUALITY_SCHEMA_VERSION)
        base["entity_code"] = row["batch_code"]
        base["schema_version"] = version
        base["operational_record_hash"] = (row.get("record_hash") or "").strip().lower() or None
        if version not in supported_versions:
            base["unsupported_schema"] = True
            base["error"] = f"Unsupported quality canonical schema version '{version}'."
            return base

        # Day 14 (v1.1) requires supporting laboratory COA; v1.0 treats COA as optional unless sha256/path stored
        cert_required = (version == QUALITY_SCHEMA_VERSION_V1_1) or bool(row.get("certificate_sha256"))
        ev = verify_evidence_integrity(
            rel_path=row.get("certificate_path"),
            expected_sha256=row.get("certificate_sha256"),
            required=cert_required,
        )
        base["evidence"] = ev
        if not ev["ok"]:
            return base

        hash_ok, recomputed, _ = verify_persisted_quality_hash(batch_code=row["batch_code"], report_row=row)
        base["recomputed_hash"] = recomputed or None
        base["local_hash_ok"] = hash_ok
        base["canonical_preview_redacted"] = {
            "schema_version": version,
            "event_type": event_type,
            "batch_code": row["batch_code"],
            "report_code": row["report_code"],
            "overall_status": row["overall_status"],
            "laboratory_name": row.get("laboratory_name"),
        }
        return base

    if entity_type == "product":
        row = fetch_one("SELECT * FROM products WHERE product_id = %s", (entity_id,))
        if not row:
            base["missing_operational_record"] = True
            base["error"] = "Underlying products row is missing."
            return base

        version = str(row.get("hash_schema_version") or PRODUCT_SCHEMA_VERSION)
        base["entity_code"] = row["product_code"]
        base["schema_version"] = version
        base["operational_record_hash"] = (row.get("record_hash") or "").strip().lower() or None
        if version not in supported_versions:
            base["unsupported_schema"] = True
            base["error"] = f"Unsupported product canonical schema version '{version}'."
            return base

        ev = verify_evidence_integrity(
            rel_path=row.get("photo_path"),
            expected_sha256=row.get("photo_sha256"),
            required=False,
        )
        base["evidence"] = ev
        if not ev["ok"]:
            return base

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
        base["recomputed_hash"] = recomputed or None
        base["local_hash_ok"] = hash_ok
        base["canonical_preview_redacted"] = {
            "schema_version": version,
            "event_type": event_type,
            "product_code": row["product_code"],
            "product_name": row["product_name"],
            "ingredient_count": len(ingredients),
        }
        return base

    base["unsupported_schema"] = True
    base["error"] = f"Unsupported entity_type '{entity_type}'."
    return base


def _verify_onchain_event_independent(
    *,
    btx: dict[str, Any],
    deploy_ctx: dict[str, Any],
    event_ctx: dict[str, Any] | None,
) -> dict[str, Any]:
    """Verify receipt, tx destination, historical signer, calldata, logs, and immutable contract view state."""
    result: dict[str, Any] = {
        "checked": False,
        "available": bool(deploy_ctx.get("available")),
        "status": "pending_anchor",
        "onchain_hash": None,
        "tx_hash": btx.get("tx_hash"),
        "block_number": btx.get("block_number"),
        "transaction_index": None,
        "block_hash": None,
        "signer_address": None,
        "expected_signer": None,
        "checks": {},
        "detail": "",
    }

    tx_status = btx.get("tx_status")
    tx_hash = (btx.get("tx_hash") or "").strip()
    event_uuid = str(btx["event_uuid"]).strip().lower()

    if not tx_hash and tx_status in ("pending", "blocked_prerequisites", "awaiting_signature"):
        result["status"] = "pending_anchor"
        result["detail"] = f"Awaiting stakeholder wallet signature and confirmation (queue status: {tx_status})."
        return result

    if not deploy_ctx.get("available"):
        result["status"] = "blockchain_unavailable"
        result["detail"] = deploy_ctx.get("reason") or "Ethereum RPC node unreachable."
        return result

    if not deploy_ctx.get("contract_deployed"):
        result["status"] = "deployment_mismatch"
        result["detail"] = deploy_ctx.get("reason") or "AuraTraceRegistry contract missing at active address."
        return result

    w3: Web3 = deploy_ctx["w3"]
    contract = deploy_ctx["contract"]
    active_addr = deploy_ctx["contract_address"]
    active_chain = int(deploy_ctx["chain_id"])

    # Check deployment context mismatches recorded on transaction
    if btx.get("chain_id") is not None and int(btx["chain_id"]) != active_chain:
        result["status"] = "deployment_mismatch"
        result["detail"] = f"Transaction recorded on chain ID {btx['chain_id']}, active chain ID is {active_chain}."
        return result

    if btx.get("contract_address") and str(btx["contract_address"]).lower() != active_addr.lower():
        result["status"] = "deployment_mismatch"
        result["detail"] = f"Transaction belongs to contract {btx['contract_address']}, active registry is {active_addr}."
        return result

    if (
        btx.get("deployment_block_hash")
        and deploy_ctx.get("deployment_block_hash")
        and str(btx["deployment_block_hash"]).lower() != str(deploy_ctx["deployment_block_hash"]).lower()
    ):
        result["status"] = (
            "reconciliation_required"
            if tx_status in ("confirmed", "reconciliation_required")
            else "deployment_mismatch"
        )
        result["detail"] = "Deployment block hash changed (Hardhat node restarted or redeployed)."
        return result

    if not tx_hash:
        if tx_status == "reconciliation_required":
            result["status"] = "reconciliation_required"
            result["detail"] = "Transaction marked reconciliation_required without mined tx hash."
        else:
            result["status"] = "pending_anchor"
            result["detail"] = f"No transaction hash mined yet (status: {tx_status})."
        return result

    if not tx_hash.startswith("0x") or len(tx_hash) != 66:
        result["status"] = "integrity_mismatch"
        result["detail"] = "Stored transaction hash format is invalid."
        return result

    # 1. Fetch receipt & transaction independently from RPC (deduped within active deploy_ctx)
    rcpt_cache = deploy_ctx.get("_receipt_cache")
    if isinstance(rcpt_cache, dict) and tx_hash in rcpt_cache:
        receipt = rcpt_cache[tx_hash]
    else:
        try:
            receipt = w3.eth.get_transaction_receipt(tx_hash)
        except Exception:
            receipt = None
        if isinstance(rcpt_cache, dict) and receipt is not None:
            rcpt_cache[tx_hash] = receipt

    if not receipt:
        if tx_status == "submitted":
            result["status"] = "pending_anchor"
            result["detail"] = "Transaction submitted and awaiting block mining confirmation."
        else:
            result["status"] = "reconciliation_required"
            result["detail"] = "Transaction receipt missing on active blockchain node (possible Hardhat reset or unmined tx)."
        return result

    tx_cache = deploy_ctx.get("_tx_cache")
    block_cache = deploy_ctx.get("_block_cache")
    blk_num = int(receipt["blockNumber"])
    try:
        if isinstance(tx_cache, dict) and tx_hash in tx_cache:
            tx_obj = tx_cache[tx_hash]
        else:
            tx_obj = w3.eth.get_transaction(tx_hash)
            if isinstance(tx_cache, dict) and tx_obj is not None:
                tx_cache[tx_hash] = tx_obj

        if isinstance(block_cache, dict) and blk_num in block_cache:
            live_block = block_cache[blk_num]
        else:
            live_block = w3.eth.get_block(blk_num)
            if isinstance(block_cache, dict) and live_block is not None:
                block_cache[blk_num] = live_block
    except Exception as exc:
        result["status"] = "blockchain_unavailable"
        result["detail"] = f"Failed reading transaction or block from RPC: {exc}"
        return result

    result["checked"] = True
    result["block_number"] = int(receipt["blockNumber"])
    result["transaction_index"] = int(receipt.get("transactionIndex", 0))
    rcpt_block_hash = _normalize_hex(receipt.get("blockHash"))
    live_block_hash = _normalize_hex(live_block.get("hash")) if live_block else None
    result["block_hash"] = rcpt_block_hash

    tx_to = validate_and_checksum_address(tx_obj["to"]) if tx_obj.get("to") else None
    rcpt_to = validate_and_checksum_address(receipt["to"]) if receipt.get("to") else None
    tx_from = validate_and_checksum_address(tx_obj["from"]) if tx_obj.get("from") else None
    result["signer_address"] = tx_from

    expected_signer = None
    if btx.get("signer_address"):
        expected_signer = validate_and_checksum_address(btx["signer_address"])
    elif event_ctx:
        signer_row = fetch_one("SELECT wallet_address FROM users WHERE user_id = %s", (event_ctx["historical_signer_id"],))
        if signer_row and signer_row.get("wallet_address"):
            expected_signer = validate_and_checksum_address(signer_row["wallet_address"])
    result["expected_signer"] = expected_signer

    checks: dict[str, bool] = {}
    checks["receipt_status_ok"] = int(receipt.get("status", 0)) == 1
    checks["destination_contract_match"] = (
        tx_to is not None
        and rcpt_to is not None
        and tx_to.lower() == active_addr.lower()
        and rcpt_to.lower() == active_addr.lower()
    )
    checks["block_hash_verified"] = bool(rcpt_block_hash and live_block_hash and rcpt_block_hash.lower() == live_block_hash.lower())
    if btx.get("block_hash"):
        checks["block_hash_verified"] = checks["block_hash_verified"] and (
            rcpt_block_hash.lower() == str(btx["block_hash"]).strip().lower()
        )
    checks["historical_signer_match"] = bool(
        tx_from and expected_signer and tx_from.lower() == expected_signer.lower()
    )

    # Decode calldata independently
    expected_fn = EVENT_FUNCTION_MAP.get(btx["event_type"])
    calldata_ok = False
    decoded_fn_name = None
    decoded_args: dict[str, Any] = {}
    try:
        fn_obj, fn_args = contract.decode_function_input(tx_obj["input"])
        decoded_fn_name = getattr(fn_obj, "fn_name", None)
        decoded_args = dict(fn_args or {})
        if decoded_fn_name == expected_fn and str(decoded_args.get("eventId", "")).lower() == event_uuid:
            if event_ctx:
                if btx["entity_type"] == "product":
                    calldata_ok = str(decoded_args.get("productId", "")) == event_ctx["product_code"]
                else:
                    calldata_ok = str(decoded_args.get("batchId", "")) == event_ctx["batch_code"]
            else:
                calldata_ok = True
    except Exception:
        calldata_ok = False
    checks["calldata_decoded_match"] = calldata_ok

    # Decode contract-originated events independently
    decoded_rcpt = decode_registry_receipt(contract, receipt)
    decoded_logs = [
        ev
        for ev in decoded_rcpt.get("events", [])
        if (ev.get("address") or "").lower() == active_addr.lower()
    ]
    anchor_events = [
        ev for ev in decoded_logs
        if ev["event"] == "RecordHashAnchored"
        and str(ev["args"].get("eventId", "")).lower() == event_uuid
    ]
    domain_name = EVENT_EXPECTED_LOG_MAP.get(btx["event_type"])
    domain_events = [
        ev for ev in decoded_logs
        if ev["event"] == domain_name
        and str(ev["args"].get("eventId", "")).lower() == event_uuid
    ]
    checks["record_hash_anchored_log"] = len(anchor_events) == 1
    checks["domain_event_log"] = len(domain_events) == 1

    log_onchain_hash = None
    if anchor_events:
        log_onchain_hash = _bytes32_to_hex(anchor_events[0]["args"].get("dataHash"))

    # Query contract state directly using event UUID view (historical event integrity, NOT batch.latestHash!)
    view_onchain_hash = None
    view_event_id_match = False
    view_entity_match = False
    view_actor_match = False
    try:
        ev_tuple = contract.functions.getSupplyEvent(event_uuid).call()
        on_ev_id, on_entity_id, _ev_type, on_actor, _rel, on_data_hash, _prev, _ts, _note = ev_tuple
        view_onchain_hash = _bytes32_to_hex(on_data_hash)
        view_event_id_match = str(on_ev_id).lower() == event_uuid
        if event_ctx:
            expected_ent = event_ctx["product_code"] if btx["entity_type"] == "product" else event_ctx["batch_code"]
            view_entity_match = str(on_entity_id) == str(expected_ent)
        else:
            view_entity_match = True
        view_actor_match = bool(expected_signer and str(on_actor).lower() == expected_signer.lower())
    except Exception:
        view_onchain_hash = None

    checks["contract_event_present"] = bool(view_onchain_hash and view_event_id_match and view_entity_match)
    checks["contract_actor_match"] = view_actor_match
    result["onchain_hash"] = view_onchain_hash or log_onchain_hash
    checks["log_and_view_hash_agree"] = bool(
        view_onchain_hash and log_onchain_hash and view_onchain_hash == log_onchain_hash
    )
    result["checks"] = checks

    # Determine on-chain check classification
    if not checks["destination_contract_match"] or not checks["receipt_status_ok"] or not checks["block_hash_verified"]:
        result["status"] = "integrity_mismatch"
        failed_names = [k for k, v in checks.items() if not v]
        result["detail"] = f"Receipt / contract origin / block check failed ({', '.join(failed_names)})."
        return result

    if not checks["contract_event_present"] or not checks["record_hash_anchored_log"] or not checks["domain_event_log"]:
        result["status"] = "integrity_mismatch"
        failed_names = [k for k, v in checks.items() if not v]
        result["detail"] = f"On-chain event UUID or domain event missing/mismatched ({', '.join(failed_names)})."
        return result

    if not checks["historical_signer_match"] or not checks["contract_actor_match"] or not checks["calldata_decoded_match"]:
        result["status"] = "integrity_mismatch"
        failed_names = [k for k, v in checks.items() if not v]
        result["detail"] = f"Historical signer or calldata verification failed ({', '.join(failed_names)})."
        return result

    result["status"] = "verified_match"
    result["detail"] = "Independent transaction receipt, block hash, signer, calldata, logs, and contract state verified."
    return result


def build_integrity_guidance(report: dict[str, Any]) -> dict[str, Any]:
    """Build accessible plain-English + technical guidance answering the 5 audit questions."""
    status = report.get("status") or "verification_error"
    checks = report.get("checks") or {}
    fp = report.get("fingerprints") or {}
    failed_checks = [k.replace("_", " ").title() for k, v in checks.items() if not v]

    checked_parts = [
        "Canonical SHA-256 recalculation from persisted MySQL columns",
        "Stored operational record_hash vs blockchain_transactions.data_hash",
    ]
    if (report.get("evidence") or {}).get("status") not in ("not_applicable", "optional_absent", None):
        checked_parts.append("Supporting file disk bytes SHA-256 verification")
    if report.get("tx_hash") or status in ("verified_match", "integrity_mismatch", "reconciliation_required"):
        checked_parts.append("Independent Hardhat receipt, block hash, signer, calldata, logs, and getSupplyEvent()")

    anchor_map = {
        "verified_match": "Original on-chain anchor confirmed on active registry deployment.",
        "integrity_mismatch": (
            "Original on-chain anchor preserved on contract and still reflects pre-tamper fingerprint."
            if fp.get("onchain_hash")
            else "Blockchain proof check failed or missing."
        ),
        "evidence_mismatch": "Original operational digest & evidence SHA-256 preserved; disk file diverges.",
        "evidence_missing": "Supporting file missing or unreadable on disk; integrity proof incomplete.",
        "pending_anchor": "Not anchored yet — awaiting stakeholder wallet signature and mining.",
        "blockchain_unavailable": "Cannot inspect on-chain anchor while Ethereum RPC node is offline.",
        "deployment_mismatch": "Transaction belongs to a different chain ID, contract address, or bytecode.",
        "reconciliation_required": (
            "Original historical tx_hash & block metadata preserved in MySQL; prior local Hardhat chain state "
            "is absent after node restart (replacement node running)."
        ),
        "incomplete_lineage": "One or more required supply-chain stages or ingredient anchors are incomplete.",
        "verification_error": "Operational record or supported schema could not be evaluated.",
    }

    investigation_map = {
        "verified_match": (False, "No Investigation Required", "shield-check", "success"),
        "integrity_mismatch": (True, "Immediate Integrity Investigation Required", "shield-alert", "danger"),
        "evidence_mismatch": (True, "Immediate Evidence Tamper Investigation Required", "file-warning", "danger"),
        "evidence_missing": (True, "Evidence Recovery / Audit Required", "file-x", "danger"),
        "deployment_mismatch": (True, "Contract / Deployment Audit Required", "alert-octagon", "danger"),
        "reconciliation_required": (True, "Chain Reconciliation Needed (Post-Restart)", "refresh-cw", "warning"),
        "incomplete_lineage": (True, "Incomplete Supply-Chain Lineage Review", "git-branch", "warning"),
        "pending_anchor": (False, "Awaiting Stakeholder On-Chain Confirmation", "clock", "warning"),
        "blockchain_unavailable": (True, "Restore Ethereum RPC Node & Re-Verify", "wifi-off", "secondary"),
        "verification_error": (True, "Operational Data Lookup Error", "alert-triangle", "danger"),
    }
    inv_req, inv_label, icon_name, tone = investigation_map.get(
        status,
        (True, "Manual Review Required", "alert-triangle", "secondary"),
    )

    source_label = (
        "Earlier Persisted Audit Snapshot"
        if report.get("is_snapshot")
        else "Live Read-Only Verification"
    )

    if status == "verified_match":
        what_failed = "None — all executed local, evidence, and on-chain checks passed."
    elif status in ("blockchain_unavailable", "pending_anchor", "reconciliation_required"):
        what_failed = report.get("explanation") or anchor_map.get(status, "")
    elif failed_checks:
        what_failed = f"{report.get('explanation', '')} (Failed checks: {', '.join(failed_checks)})"
    else:
        what_failed = report.get("explanation") or "Verification check did not pass."

    return {
        "what_checked": "; ".join(checked_parts),
        "what_failed": what_failed,
        "anchor_availability": anchor_map.get(status, "Unknown anchor availability."),
        "investigation_required": inv_req,
        "investigation_label": inv_label,
        "icon_name": icon_name,
        "tone": tone,
        "verification_source": source_label,
        "audit_boundary_note": (
            "Cryptographic verification detects what changed after anchoring, not which account altered MySQL directly. "
            "Audit-log immutability outside Flask relies on MySQL privilege separation."
        ),
    }


def verify_operational_event_integrity(
    event_uuid: str,
    *,
    deploy_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Perform full read-only three-way hash, evidence, and on-chain verification for one event UUID."""
    clean_uuid = (event_uuid or "").strip().lower()
    if deploy_ctx is not None:
        ev_cache = deploy_ctx.get("_ev_cache")
        if isinstance(ev_cache, dict) and clean_uuid in ev_cache:
            return ev_cache[clean_uuid]
    verified_at = _format_utc_z(_utc_now())

    btx = fetch_one("SELECT * FROM blockchain_transactions WHERE event_uuid = %s", (clean_uuid,))
    if not btx:
        return {
            "event_uuid": clean_uuid,
            "status": "verification_error",
            "status_meta": INTEGRITY_STATUS_META["verification_error"],
            "verified_at": verified_at,
            "explanation": "Operational event UUID not found in blockchain_transactions.",
            "checks": {},
        }

    ctx_deploy = deploy_ctx if deploy_ctx is not None else _resolve_active_deployment_context()
    local_res = _reconstruct_local_event(btx)

    try:
        event_ctx = _load_event_context(btx)
    except Exception:
        event_ctx = None

    chain_res = _verify_onchain_event_independent(btx=btx, deploy_ctx=ctx_deploy, event_ctx=event_ctx)

    recomputed = local_res.get("recomputed_hash")
    operational_hash = local_res.get("operational_record_hash")
    queue_hash = local_res.get("queue_data_hash")
    onchain_hash = chain_res.get("onchain_hash")

    three_way = {
        "recomputed_hash": recomputed,
        "operational_record_hash": operational_hash,
        "queue_data_hash": queue_hash,
        "onchain_hash": onchain_hash,
        "operational_matches_recomputed": bool(recomputed and operational_hash and recomputed == operational_hash),
        "queue_matches_operational": bool(operational_hash and queue_hash and operational_hash == queue_hash),
        "recomputed_matches_queue": bool(recomputed and queue_hash and recomputed == queue_hash),
        "onchain_matches_recomputed": bool(onchain_hash and recomputed and onchain_hash == recomputed),
        "onchain_matches_queue": bool(onchain_hash and queue_hash and onchain_hash == queue_hash),
    }

    evidence = local_res["evidence"]
    checks = {
        "operational_record_present": not local_res.get("missing_operational_record"),
        "schema_version_supported": not local_res.get("unsupported_schema"),
        "evidence_ok": bool(evidence.get("ok")),
        "local_three_way_match": (
            three_way["operational_matches_recomputed"]
            and three_way["queue_matches_operational"]
            and three_way["recomputed_matches_queue"]
        ),
        **chain_res.get("checks", {}),
    }

    # Resolve precise overall verification classification (never overwriting mismatched hashes)
    if local_res.get("unsupported_schema"):
        overall_status = "verification_error"
        explanation = local_res.get("error") or "Unsupported canonical schema version."
    elif local_res.get("missing_operational_record"):
        overall_status = "verification_error"
        explanation = local_res.get("error") or "Underlying operational database row missing."
    elif evidence["status"] == "evidence_missing":
        overall_status = "evidence_missing"
        explanation = evidence["detail"]
    elif evidence["status"] == "evidence_mismatch":
        overall_status = "evidence_mismatch"
        explanation = evidence["detail"]
    elif not checks["local_three_way_match"]:
        overall_status = "integrity_mismatch"
        if not three_way["operational_matches_recomputed"]:
            explanation = "Operational record mismatch: freshly recalculated SHA-256 differs from persisted record_hash."
        elif not three_way["queue_matches_operational"]:
            explanation = "Blockchain queue hash mismatch: blockchain_transactions.data_hash differs from operational record_hash."
        else:
            explanation = "Local fingerprint mismatch between operational data and blockchain queue."
    elif chain_res["status"] == "blockchain_unavailable":
        overall_status = "blockchain_unavailable"
        explanation = chain_res["detail"]
    elif chain_res["status"] == "deployment_mismatch":
        overall_status = "deployment_mismatch"
        explanation = chain_res["detail"]
    elif chain_res["status"] == "reconciliation_required":
        overall_status = "reconciliation_required"
        explanation = chain_res["detail"]
    elif chain_res["status"] == "integrity_mismatch":
        overall_status = "integrity_mismatch"
        explanation = chain_res["detail"]
    elif chain_res["status"] == "pending_anchor":
        overall_status = "pending_anchor"
        explanation = chain_res["detail"]
    elif not three_way["onchain_matches_recomputed"] or not three_way["onchain_matches_queue"]:
        overall_status = "integrity_mismatch"
        explanation = "On-chain fingerprint mismatch: smart-contract anchored SHA-256 differs from local record data."
    else:
        overall_status = "verified_match"
        explanation = (
            "Verified Match: recalculated canonical SHA-256, local record & queue digests, "
            "supporting evidence, and independent on-chain proof match identically."
        )

    payload_out = {
        "event_uuid": clean_uuid,
        "tx_record_id": int(btx["tx_record_id"]),
        "entity_type": btx["entity_type"],
        "entity_id": int(btx["entity_id"]),
        "entity_code": local_res.get("entity_code") or btx.get("batch_code"),
        "event_type": btx["event_type"],
        "target_function": btx.get("target_function") or EVENT_FUNCTION_MAP.get(btx["event_type"]),
        "schema_version": local_res.get("schema_version"),
        "tx_status": btx["tx_status"],
        "tx_hash": chain_res.get("tx_hash"),
        "block_number": chain_res.get("block_number"),
        "transaction_index": chain_res.get("transaction_index"),
        "block_hash": chain_res.get("block_hash"),
        "signer_address": chain_res.get("signer_address") or btx.get("signer_address"),
        "expected_signer": chain_res.get("expected_signer"),
        "deployment": {
            "chain_id": ctx_deploy.get("chain_id"),
            "contract_address": ctx_deploy.get("contract_address"),
            "deployment_block_hash": ctx_deploy.get("deployment_block_hash"),
            "runtime_bytecode_hash": ctx_deploy.get("runtime_bytecode_hash"),
        },
        "fingerprints": three_way,
        "evidence": evidence,
        "checks": checks,
        "status": overall_status,
        "status_meta": INTEGRITY_STATUS_META[overall_status],
        "explanation": explanation,
        "verified_at": verified_at,
        "canonical_preview_redacted": local_res.get("canonical_preview_redacted"),
    }
    payload_out["guidance"] = build_integrity_guidance(payload_out)
    if isinstance(ctx_deploy.get("_ev_cache"), dict):
        ctx_deploy["_ev_cache"][clean_uuid] = payload_out
    return payload_out


def _inventory_consistency_for_batch(batch: dict[str, Any]) -> dict[str, Any]:
    """Verify exact Decimal processed minus product allocations equals remaining stock in MySQL."""
    batch_id = int(batch["batch_id"])
    orig_qty = Decimal(str(batch["original_quantity"]))
    proc_qty = Decimal(str(batch["processed_quantity"]))
    rem_qty = Decimal(str(batch["remaining_quantity"]))

    alloc_row = fetch_one(
        """
        SELECT COALESCE(SUM(quantity_used), 0) AS total_allocated, COUNT(*) AS allocation_count
        FROM product_ingredients
        WHERE batch_id = %s
        """,
        (batch_id,),
    ) or {}
    total_allocated = Decimal(str(alloc_row.get("total_allocated") or "0.000"))
    allocation_count = int(alloc_row.get("allocation_count") or 0)

    has_processing = fetch_one(
        "SELECT processing_id, output_quantity FROM processing_records WHERE batch_id = %s ORDER BY processing_id ASC LIMIT 1",
        (batch_id,),
    )
    col_qty_row = fetch_one(
        "SELECT collection_quantity FROM collection_records WHERE batch_id = %s ORDER BY collection_id ASC LIMIT 1",
        (batch_id,),
    )
    origin_matches_collection = True
    if col_qty_row and col_qty_row.get("collection_quantity") is not None:
        origin_matches_collection = Decimal(str(col_qty_row["collection_quantity"])) == orig_qty

    if has_processing:
        proc_out = Decimal(str(has_processing["output_quantity"]))
        expected_remaining = proc_out - total_allocated
        consistent = origin_matches_collection and (proc_qty == proc_out) and (expected_remaining == rem_qty) and (rem_qty >= Decimal("0"))
    else:
        proc_out = proc_qty
        expected_remaining = orig_qty - total_allocated
        consistent = origin_matches_collection and (expected_remaining == rem_qty) and (total_allocated == Decimal("0"))

    return {
        "consistent": bool(consistent),
        "authoritative_ledger": "MySQL 8.4 (auratrace.herb_batches & product_ingredients)",
        "unit": batch["unit"],
        "original_quantity": f"{orig_qty:.3f}",
        "processed_quantity": f"{proc_qty:.3f}",
        "total_allocated_quantity": f"{total_allocated:.3f}",
        "allocation_count": allocation_count,
        "expected_remaining_quantity": f"{expected_remaining:.3f}",
        "actual_remaining_quantity": f"{rem_qty:.3f}",
        "detail": (
            f"{proc_qty:.3f} {batch['unit']} processed - {total_allocated:.3f} {batch['unit']} allocated "
            f"= {rem_qty:.3f} {batch['unit']} remaining."
            if consistent
            else f"Inventory accounting mismatch: expected remaining {expected_remaining:.3f} {batch['unit']}, found {rem_qty:.3f} {batch['unit']}."
        ),
    }


def _chronology_key(stage_ver: dict[str, Any]) -> tuple[int, int] | None:
    bn = stage_ver.get("block_number")
    ti = stage_ver.get("transaction_index")
    if bn is None:
        return None
    return (int(bn), int(ti if ti is not None else 0))


def verify_herb_batch_integrity(
    batch_code: str,
    *,
    deploy_ctx: dict[str, Any] | None = None,
    require_manufacturer_custody: bool = False,
) -> dict[str, Any]:
    """Verify full chronological, custody, evidence, inventory, and on-chain integrity for a herb batch."""
    clean_code = (batch_code or "").strip()
    cache_key = (clean_code, bool(require_manufacturer_custody))
    if deploy_ctx is not None:
        b_cache = deploy_ctx.get("_batch_cache")
        if isinstance(b_cache, dict) and cache_key in b_cache:
            return b_cache[cache_key]
    verified_at = _format_utc_z(_utc_now())
    batch = fetch_one(
        """
        SELECT hb.*, h.herb_name, h.botanical_name, h.ayurvedic_part,
               col_u.full_name AS collector_name, cus_u.full_name AS custodian_name, cus_u.role AS custodian_role
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users col_u ON col_u.user_id = hb.collector_id
        JOIN users cus_u ON cus_u.user_id = hb.current_custodian_id
        WHERE hb.batch_code = %s
        """,
        (clean_code,),
    )
    if not batch:
        return {
            "batch_code": clean_code,
            "found": False,
            "status": "verification_error",
            "status_meta": INTEGRITY_STATUS_META["verification_error"],
            "explanation": "Herb batch not found.",
            "verified_at": verified_at,
        }

    ctx_deploy = deploy_ctx if deploy_ctx is not None else _resolve_active_deployment_context()
    batch_id = int(batch["batch_id"])
    stages: list[dict[str, Any]] = []
    lineage_issues: list[str] = []

    def _inspect_stage(stage_label: str, entity_type: str, entity_id: int, event_uuid: str | None, *, required: bool = True):
        if not event_uuid:
            stages.append({
                "stage": stage_label,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "status": "incomplete_lineage",
                "status_meta": INTEGRITY_STATUS_META["incomplete_lineage"],
                "explanation": "Missing event UUID on operational record.",
            })
            if required:
                lineage_issues.append(f"{stage_label}: missing event_uuid.")
            return None
        ver = verify_operational_event_integrity(event_uuid, deploy_ctx=ctx_deploy)
        ver["stage"] = stage_label
        stages.append(ver)
        return ver

    # 1. Origin collection
    col = fetch_one(
        "SELECT collection_id, collection_type, collection_region, collection_date, location_capture_method FROM collection_records WHERE batch_id = %s ORDER BY collection_id ASC LIMIT 1",
        (batch_id,),
    )
    col_btx = fetch_one(
        "SELECT event_uuid FROM blockchain_transactions WHERE entity_type = 'herb_batch' AND entity_id = %s ORDER BY tx_record_id ASC LIMIT 1",
        (batch_id,),
    )
    if not col or not col_btx:
        lineage_issues.append("Origin collection record or collection blockchain anchor missing.")
        stages.append({
            "stage": "1. Origin Collection",
            "status": "incomplete_lineage",
            "status_meta": INTEGRITY_STATUS_META["incomplete_lineage"],
            "explanation": "Missing collection record or blockchain transaction entry.",
        })
    else:
        v_col = _inspect_stage("1. Origin Collection", "herb_batch", batch_id, col_btx["event_uuid"])
        if v_col is not None:
            v_col["region"] = col["collection_region"]
            v_col["collection_type"] = col["collection_type"]

    # 2. Received Custody Transfers in chronological order
    transfers = fetch_all(
        """
        SELECT ct.*, fu.full_name AS from_name, tu.full_name AS to_name, tu.wallet_address AS to_wallet
        FROM custody_transfers ct
        JOIN users fu ON fu.user_id = ct.from_user_id
        JOIN users tu ON tu.user_id = ct.to_user_id
        WHERE ct.batch_id = %s
        ORDER BY ct.transfer_id ASC
        """,
        (batch_id,),
    )
    received_transfers = [t for t in transfers if t["transfer_status"] == "received"]
    stages_seen = {t["transfer_stage"]: t for t in received_transfers}

    # Check custody continuity from collector onward in strict transfer_id order,
    # placing pre-processing handovers before Processing and processor_to_manufacturer after QA.
    expected_from = int(batch["collector_id"])
    pre_mfg_transfers: list[dict[str, Any]] = []
    post_qa_transfers: list[dict[str, Any]] = []
    for tr in received_transfers:
        if int(tr["from_user_id"]) != expected_from:
            lineage_issues.append(f"Custody continuity break at transfer #{tr['transfer_id']}.")
        expected_from = int(tr["to_user_id"])
        if tr["transfer_stage"] == "processor_to_manufacturer":
            post_qa_transfers.append(tr)
        else:
            pre_mfg_transfers.append(tr)

    if expected_from != int(batch["current_custodian_id"]):
        lineage_issues.append("Current batch custodian does not match end of custody transfer chain.")

    if "collection_to_transport" not in stages_seen:
        lineage_issues.append("Missing received farmer-to-transporter custody transfer.")
    if "transport_to_processor" not in stages_seen:
        lineage_issues.append("Missing received transporter-to-processor custody transfer.")

    for tr in pre_mfg_transfers:
        label = f"Custody ({CUSTODY_STAGE_LABELS.get(tr['transfer_stage'], tr['transfer_stage'])})"
        v_tr = _inspect_stage(label, "custody_transfer", int(tr["transfer_id"]), tr.get("event_uuid"))
        if v_tr is not None:
            v_tr["from_name"] = tr["from_name"]
            v_tr["to_name"] = tr["to_name"]
            v_tr["handover_region"] = tr.get("handover_region")

    # 3. Processing
    proc = fetch_one(
        "SELECT processing_id, process_type, facility_location, processed_at, event_uuid FROM processing_records WHERE batch_id = %s ORDER BY processing_id ASC LIMIT 1",
        (batch_id,),
    )
    if not proc:
        lineage_issues.append("Missing botanical processing record.")
        stages.append({
            "stage": "4. Botanical Processing",
            "status": "incomplete_lineage",
            "status_meta": INTEGRITY_STATUS_META["incomplete_lineage"],
            "explanation": "Botanical processing has not been recorded yet.",
        })
    else:
        _inspect_stage("4. Botanical Processing", "processing_record", int(proc["processing_id"]), proc.get("event_uuid"))

    # 4. Quality Inspection
    qa = fetch_one(
        "SELECT report_id, report_code, laboratory_name, overall_status, tested_at, event_uuid FROM quality_reports WHERE batch_id = %s ORDER BY report_id ASC LIMIT 1",
        (batch_id,),
    )
    if not qa:
        lineage_issues.append("Missing laboratory quality inspection report.")
        stages.append({
            "stage": "5. Laboratory Quality Inspection",
            "status": "incomplete_lineage",
            "status_meta": INTEGRITY_STATUS_META["incomplete_lineage"],
            "explanation": "Quality inspection has not been completed yet.",
        })
    else:
        v_qa = _inspect_stage("5. Laboratory Quality Inspection", "quality_report", int(qa["report_id"]), qa.get("event_uuid"))
        if v_qa is not None:
            v_qa["qa_verdict"] = qa["overall_status"]

    # 5. Manufacturer custody (always placed AFTER Processing & QA chronologically; NOT required if batch legitimately failed QA)
    has_mfg_transfer = len(post_qa_transfers) > 0
    for tr in post_qa_transfers:
        label = f"Custody ({CUSTODY_STAGE_LABELS.get(tr['transfer_stage'], tr['transfer_stage'])})"
        v_tr = _inspect_stage(label, "custody_transfer", int(tr["transfer_id"]), tr.get("event_uuid"))
        if v_tr is not None:
            v_tr["from_name"] = tr["from_name"]
            v_tr["to_name"] = tr["to_name"]
            v_tr["handover_region"] = tr.get("handover_region")
    if require_manufacturer_custody and not has_mfg_transfer:
        lineage_issues.append("Missing received processor-to-manufacturer custody transfer required for manufacturing.")
        stages.append({
            "stage": "6. Manufacturer Custody Handover",
            "status": "incomplete_lineage",
            "status_meta": INTEGRITY_STATUS_META["incomplete_lineage"],
            "explanation": "Processor-to-manufacturer handover has not been completed.",
        })

    # Verify chronological ordering across confirmed stages (using block_number, transaction_index)
    last_pos: tuple[int, int] | None = None
    chronology_ok = True
    for st in stages:
        pos = _chronology_key(st)
        if pos is not None:
            if last_pos is not None and pos < last_pos:
                chronology_ok = False
                lineage_issues.append(f"Chronological block/tx ordering violation at '{st['stage']}'.")
            last_pos = pos

    # Compare current custodian against latest on-chain batch custodian when contract is live
    onchain_custody_match = None
    onchain_quality_state = None
    if ctx_deploy.get("available") and ctx_deploy.get("contract_deployed"):
        try:
            b_chain = ctx_deploy["contract"].functions.getBatch(clean_code).call()
            onchain_custodian = validate_and_checksum_address(b_chain[3])
            onchain_quality_state = int(b_chain[5])
            custodian_user = fetch_one("SELECT wallet_address FROM users WHERE user_id = %s", (batch["current_custodian_id"],))
            if custodian_user and custodian_user.get("wallet_address"):
                onchain_custody_match = onchain_custodian.lower() == custodian_user["wallet_address"].strip().lower()
                if not onchain_custody_match and not any(s.get("status") == "pending_anchor" for s in stages):
                    lineage_issues.append("On-chain batch currentCustodian does not match MySQL current_custodian_id wallet.")
        except Exception:
            onchain_custody_match = None

    # Determine overall batch verification state cleanly
    stage_statuses = [s["status"] for s in stages]
    if "deployment_mismatch" in stage_statuses or ctx_deploy.get("deployment_mismatch"):
        overall_status = "deployment_mismatch"
    elif "evidence_mismatch" in stage_statuses:
        overall_status = "evidence_mismatch"
    elif "evidence_missing" in stage_statuses:
        overall_status = "evidence_missing"
    elif "integrity_mismatch" in stage_statuses:
        overall_status = "integrity_mismatch"
    elif "reconciliation_required" in stage_statuses:
        overall_status = "reconciliation_required"
    elif "verification_error" in stage_statuses:
        overall_status = "verification_error"
    elif "blockchain_unavailable" in stage_statuses:
        overall_status = "blockchain_unavailable"
    elif "pending_anchor" in stage_statuses:
        overall_status = "pending_anchor"
    elif lineage_issues or "incomplete_lineage" in stage_statuses:
        overall_status = "incomplete_lineage"
    else:
        overall_status = "verified_match"

    inventory = _inventory_consistency_for_batch(batch)
    qa_verdict = qa["overall_status"] if qa else batch["batch_status"]
    quality_vs_integrity_note = (
        "Data integrity checks whether operational records & evidence match immutable on-chain fingerprints. "
        "It does NOT alter or override laboratory QA decisions."
    )

    explanation = INTEGRITY_STATUS_META[overall_status]["summary"]
    if lineage_issues:
        explanation = "; ".join(lineage_issues)
    elif qa and qa["overall_status"] == "failed" and overall_status == "verified_match":
        explanation = (
            "Verified Match: Complete audit trail and failed QA verdict are faithfully anchored on-chain "
            "(batch remains blocked from manufacturing)."
        )

    batch_out = {
        "batch_code": clean_code,
        "batch": batch,
        "found": True,
        "status": overall_status,
        "status_meta": INTEGRITY_STATUS_META[overall_status],
        "explanation": explanation,
        "stages": stages,
        "stage_count": len(stages),
        "verified_stage_count": sum(1 for s in stages if s["status"] == "verified_match"),
        "chronology_ok": chronology_ok,
        "onchain_custody_match": onchain_custody_match,
        "onchain_quality_state": onchain_quality_state,
        "lineage_issues": lineage_issues,
        "inventory_consistency": inventory,
        "quality_verdict": qa_verdict,
        "quality_report_code": qa["report_code"] if qa else None,
        "quality_vs_integrity_note": quality_vs_integrity_note,
        "verified_at": verified_at,
    }
    batch_out["guidance"] = build_integrity_guidance(batch_out)
    if isinstance(ctx_deploy.get("_batch_cache"), dict):
        ctx_deploy["_batch_cache"][(clean_code, bool(require_manufacturer_custody))] = batch_out
    return batch_out


def verify_product_integrity(
    product_code: str,
    *,
    deploy_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify finished product anchor, photo digest, source batch lineage, and repeated batch provenance."""
    clean_code = (product_code or "").strip()
    verified_at = _format_utc_z(_utc_now())
    product = fetch_one(
        """
        SELECT p.*, u.full_name AS manufacturer_name, u.organization_name AS manufacturer_org,
               u.wallet_address AS manufacturer_wallet
        FROM products p
        JOIN users u ON u.user_id = p.manufacturer_id
        WHERE p.product_code = %s
        """,
        (clean_code,),
    )
    if not product:
        return {
            "product_code": clean_code,
            "found": False,
            "status": "verification_error",
            "status_meta": INTEGRITY_STATUS_META["verification_error"],
            "explanation": "Product not found.",
            "verified_at": verified_at,
        }

    ctx_deploy = deploy_ctx if deploy_ctx is not None else _resolve_active_deployment_context()
    product_id = int(product["product_id"])
    btx = fetch_one(
        "SELECT event_uuid FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id = %s ORDER BY tx_record_id ASC LIMIT 1",
        (product_id,),
    )
    if btx:
        product_event_ver = verify_operational_event_integrity(btx["event_uuid"], deploy_ctx=ctx_deploy)
    else:
        product_event_ver = {
            "event_uuid": product.get("event_uuid"),
            "status": "incomplete_lineage",
            "status_meta": INTEGRITY_STATUS_META["incomplete_lineage"],
            "explanation": "Missing blockchain_transactions anchor record for finished product.",
            "fingerprints": {},
            "evidence": {"status": "optional_absent", "ok": True},
        }

    ingredients = fetch_all(
        """
        SELECT pi.*, hb.batch_code, hb.herb_id, hb.batch_status, hb.remaining_quantity,
               hb.processed_quantity, hb.original_quantity, hb.unit AS batch_unit,
               h.herb_name, h.botanical_name
        FROM product_ingredients pi
        JOIN herb_batches hb ON hb.batch_id = pi.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE pi.product_id = %s
        ORDER BY pi.batch_id ASC
        """,
        (product_id,),
    )

    lineage_issues: list[str] = []
    if not ingredients:
        lineage_issues.append("Finished product has no recorded source ingredient allocations.")

    ingredient_verifications: list[dict[str, Any]] = []
    onchain_source_batches: list[str] | None = None
    onchain_manufacturer: str | None = None
    onchain_product_hash: str | None = None
    if ctx_deploy.get("available") and ctx_deploy.get("contract_deployed"):
        try:
            p_chain = ctx_deploy["contract"].functions.getProduct(clean_code).call()
            onchain_manufacturer = validate_and_checksum_address(p_chain[2])
            onchain_source_batches = list(p_chain[3])
            onchain_product_hash = _bytes32_to_hex(p_chain[4])
            if product.get("manufacturer_wallet") and onchain_manufacturer.lower() != product["manufacturer_wallet"].strip().lower():
                lineage_issues.append("On-chain product manufacturer address mismatches DB manufacturer wallet.")
            db_batch_codes = sorted(ing["batch_code"] for ing in ingredients)
            if sorted(onchain_source_batches) != db_batch_codes:
                lineage_issues.append("On-chain getProduct().sourceBatchIds differs from persisted product_ingredients.")
        except Exception:
            if product_event_ver["status"] == "verified_match":
                lineage_issues.append("Finished product missing from on-chain getProduct() storage.")

    for ing in ingredients:
        b_ver = verify_herb_batch_integrity(
            ing["batch_code"],
            deploy_ctx=ctx_deploy,
            require_manufacturer_custody=True,
        )
        # Check exact processing_id, quality_report_id, and QA passed
        qa_passed = (b_ver.get("quality_verdict") == "passed")
        if not qa_passed:
            lineage_issues.append(f"Ingredient batch {ing['batch_code']} lacks a passed QA inspection.")

        # Check on-chain reverse lineage link getBatchProductIds(batch_code)
        reverse_linked = None
        if ctx_deploy.get("available") and ctx_deploy.get("contract_deployed"):
            try:
                linked_products = list(ctx_deploy["contract"].functions.getBatchProductIds(ing["batch_code"]).call())
                reverse_linked = clean_code in linked_products
                if not reverse_linked and product_event_ver["status"] == "verified_match":
                    lineage_issues.append(f"On-chain getBatchProductIds({ing['batch_code']}) missing {clean_code}.")
            except Exception:
                reverse_linked = False

        # Check processing_id and quality_report_id foreign key integrity
        proc_row = fetch_one("SELECT processing_id FROM processing_records WHERE batch_id = %s ORDER BY processing_id ASC LIMIT 1", (ing["batch_id"],))
        qa_row = fetch_one("SELECT report_id FROM quality_reports WHERE batch_id = %s ORDER BY report_id ASC LIMIT 1", (ing["batch_id"],))
        if ing.get("processing_id") and (not proc_row or int(proc_row["processing_id"]) != int(ing["processing_id"])):
            lineage_issues.append(f"Ingredient {ing['batch_code']} processing_id reference mismatch.")
        if ing.get("quality_report_id") and (not qa_row or int(qa_row["report_id"]) != int(ing["quality_report_id"])):
            lineage_issues.append(f"Ingredient {ing['batch_code']} quality_report_id reference mismatch.")

        ingredient_verifications.append({
            "batch_code": ing["batch_code"],
            "herb_name": ing["herb_name"],
            "botanical_name": ing["botanical_name"],
            "quantity_used": f"{Decimal(str(ing['quantity_used'])):.3f}",
            "unit": ing["unit"],
            "percentage_share": f"{Decimal(str(ing['percentage_share'])):.2f}" if ing.get("percentage_share") is not None else None,
            "processing_id": ing.get("processing_id"),
            "quality_report_id": ing.get("quality_report_id"),
            "qa_passed": qa_passed,
            "reverse_lineage_onchain": reverse_linked,
            "batch_verification": b_ver,
            "status": b_ver["status"],
            "status_meta": b_ver["status_meta"],
        })

    all_statuses = [product_event_ver["status"]] + [iv["status"] for iv in ingredient_verifications]
    if "deployment_mismatch" in all_statuses or ctx_deploy.get("deployment_mismatch"):
        overall_status = "deployment_mismatch"
    elif "evidence_mismatch" in all_statuses:
        overall_status = "evidence_mismatch"
    elif "evidence_missing" in all_statuses:
        overall_status = "evidence_missing"
    elif "integrity_mismatch" in all_statuses:
        overall_status = "integrity_mismatch"
    elif "reconciliation_required" in all_statuses:
        overall_status = "reconciliation_required"
    elif "verification_error" in all_statuses:
        overall_status = "verification_error"
    elif "blockchain_unavailable" in all_statuses:
        overall_status = "blockchain_unavailable"
    elif "pending_anchor" in all_statuses:
        overall_status = "pending_anchor"
    elif lineage_issues or "incomplete_lineage" in all_statuses:
        overall_status = "incomplete_lineage"
    else:
        overall_status = "verified_match"

    explanation = INTEGRITY_STATUS_META[overall_status]["summary"]
    if product_event_ver["status"] != "verified_match":
        explanation = product_event_ver.get("explanation") or explanation
    elif lineage_issues:
        explanation = "; ".join(lineage_issues)
    elif ingredient_verifications and overall_status == "verified_match":
        explanation = (
            f"Complete Lineage Verified: Product anchor and all {len(ingredient_verifications)} source ingredient "
            "batch histories verified independently against on-chain proofs."
        )

    # Sanitized verification payload safe for future Day 20 consumer verification portal (zero GPS lat/lng or PII)
    sanitized_consumer_summary = {
        "product_code": product["product_code"],
        "product_name": product["product_name"],
        "formulation_type": product["formulation_type"],
        "manufacturer_org": product.get("manufacturer_org") or product.get("manufacturer_name"),
        "manufactured_at_utc": _format_utc_z(product.get("manufactured_at")),
        "expiry_date": str(product["expiry_date"]),
        "overall_integrity_status": overall_status,
        "overall_integrity_label": INTEGRITY_STATUS_META[overall_status]["label"],
        "tx_hash": product_event_ver.get("tx_hash"),
        "block_number": product_event_ver.get("block_number"),
        "verified_at_utc": verified_at,
        "ingredients": [
            {
                "batch_code": iv["batch_code"],
                "herb_name": iv["herb_name"],
                "botanical_name": iv["botanical_name"],
                "quantity_used": iv["quantity_used"],
                "unit": iv["unit"],
                "integrity_status": iv["status"],
                "integrity_label": iv["status_meta"]["label"],
                "collection_region": (iv["batch_verification"]["stages"][0].get("region") if iv["batch_verification"].get("stages") else None),
            }
            for iv in ingredient_verifications
        ],
    }

    prod_out = {
        "product_code": clean_code,
        "product": product,
        "found": True,
        "status": overall_status,
        "status_meta": INTEGRITY_STATUS_META[overall_status],
        "explanation": explanation,
        "product_event": product_event_ver,
        "ingredients": ingredient_verifications,
        "ingredient_count": len(ingredient_verifications),
        "lineage_issues": lineage_issues,
        "onchain_source_batches": onchain_source_batches,
        "onchain_product_hash": onchain_product_hash,
        "sanitized_consumer_summary": sanitized_consumer_summary,
        "verified_at": verified_at,
    }
    prod_out["guidance"] = build_integrity_guidance(prod_out)
    return prod_out


def _deduplicated_batch_statistics(product_codes: list[str], deploy_ctx: dict[str, Any]) -> dict[str, Any]:
    """Verify unique source batches and products once per batch/product without double-counting shared batches."""
    batch_cache: dict[str, dict[str, Any]] = {}
    products_checked: list[dict[str, Any]] = []
    for pcode in product_codes:
        p_ver = verify_product_integrity(pcode, deploy_ctx=deploy_ctx)
        products_checked.append(p_ver)
        for iv in p_ver.get("ingredients", []):
            if iv["batch_code"] not in batch_cache:
                batch_cache[iv["batch_code"]] = iv["batch_verification"]
    return {
        "products": products_checked,
        "unique_batches_checked": len(batch_cache),
        "verified_products_count": sum(1 for p in products_checked if p["status"] == "verified_match"),
    }


def run_admin_integrity_scan(
    *,
    actor_user_id: int,
    limit: int = 50,
    event_type: str = "",
    tx_status: str = "",
    search: str = "",
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Run a bounded read-only administrative integrity scan, logging auditable non-sensitive summary."""
    bounded_limit = max(1, min(int(limit), 100))
    where_clauses: list[str] = []
    params: list[Any] = []
    if event_type and event_type in EVENT_FUNCTION_MAP:
        where_clauses.append("event_type = %s")
        params.append(event_type)
    if tx_status:
        where_clauses.append("tx_status = %s")
        params.append(tx_status)
    if search:
        like = f"%{search.strip()}%"
        where_clauses.append("(batch_code LIKE %s OR event_uuid LIKE %s OR tx_hash LIKE %s)")
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    rows = fetch_all(
        f"""
        SELECT event_uuid, batch_code, event_type, entity_type
        FROM blockchain_transactions
        {where_sql}
        ORDER BY tx_record_id DESC
        LIMIT %s
        """,
        tuple(params + [bounded_limit]),
    )

    deploy_ctx = _resolve_active_deployment_context()
    results = [verify_operational_event_integrity(r["event_uuid"], deploy_ctx=deploy_ctx) for r in rows]

    counts = {
        "scanned": len(results),
        "verified_match": sum(1 for r in results if r["status"] == "verified_match"),
        "integrity_mismatch": sum(1 for r in results if r["status"] == "integrity_mismatch"),
        "evidence_issue": sum(1 for r in results if r["status"] in ("evidence_missing", "evidence_mismatch")),
        "pending_anchor": sum(1 for r in results if r["status"] == "pending_anchor"),
        "unavailable": sum(1 for r in results if r["status"] in ("blockchain_unavailable", "deployment_mismatch", "reconciliation_required")),
        "verification_error": sum(1 for r in results if r["status"] == "verification_error"),
    }

    product_rows = fetch_all("SELECT product_code FROM products ORDER BY product_id DESC LIMIT 20")
    product_stats = _deduplicated_batch_statistics([p["product_code"] for p in product_rows], deploy_ctx)

    overall_status = "verified_match"
    audit_action = "INTEGRITY_SCAN_COMPLETED"
    if counts["integrity_mismatch"] > 0 or counts["evidence_issue"] > 0:
        overall_status = "integrity_mismatch"
        audit_action = "INTEGRITY_MISMATCH_DETECTED"
    elif counts["unavailable"] > 0:
        overall_status = "blockchain_unavailable"
        audit_action = "VERIFICATION_UNAVAILABLE"
    elif counts["pending_anchor"] > 0:
        overall_status = "pending_anchor"

    verification_uuid = str(uuid.uuid4())
    now = _utc_now()
    summary_payload = {
        "counts": counts,
        "verified_products": product_stats["verified_products_count"],
        "total_products_checked": len(product_stats["products"]),
        "unique_batches_in_products": product_stats["unique_batches_checked"],
        "limit": bounded_limit,
        "filters": {"event_type": event_type, "tx_status": tx_status, "search": search},
        "mismatch_uuids": [r["event_uuid"] for r in results if r["status"] in ("integrity_mismatch", "evidence_missing", "evidence_mismatch")][:25],
    }

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            INSERT INTO integrity_verifications (
                verification_uuid, scope_type, target_identifier, actor_user_id,
                chain_id, contract_address, deployment_block_hash, runtime_bytecode_hash,
                overall_status, scanned_count, verified_count, mismatch_count,
                evidence_issue_count, pending_count, unavailable_count,
                summary_json, verified_at
            )
            VALUES (%s, 'scan', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                verification_uuid,
                search.strip() or "bounded_scan",
                actor_user_id,
                deploy_ctx.get("chain_id"),
                deploy_ctx.get("contract_address"),
                deploy_ctx.get("deployment_block_hash"),
                deploy_ctx.get("runtime_bytecode_hash"),
                overall_status,
                counts["scanned"],
                counts["verified_match"],
                counts["integrity_mismatch"],
                counts["evidence_issue"],
                counts["pending_anchor"],
                counts["unavailable"],
                json.dumps(summary_payload),
                now,
            ),
        )
        ver_id = int(cursor.lastrowid)
        cursor.execute(
            """
            INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
            VALUES (%s, %s, 'integrity_verification', %s, %s, %s)
            """,
            (
                actor_user_id,
                audit_action,
                ver_id,
                json.dumps({
                    "verification_uuid": verification_uuid,
                    "overall_status": overall_status,
                    "chain_id": deploy_ctx.get("chain_id"),
                    "contract_address": deploy_ctx.get("contract_address"),
                    "counts": counts,
                }),
                ip_address,
            ),
        )

    return {
        "verification_uuid": verification_uuid,
        "overall_status": overall_status,
        "status_meta": INTEGRITY_STATUS_META[overall_status],
        "verified_at": _format_utc_z(now),
        "deployment": {
            "available": deploy_ctx.get("available"),
            "chain_id": deploy_ctx.get("chain_id"),
            "contract_address": deploy_ctx.get("contract_address"),
            "deployment_block_hash": deploy_ctx.get("deployment_block_hash"),
            "runtime_bytecode_hash": deploy_ctx.get("runtime_bytecode_hash"),
        },
        "counts": counts,
        "product_stats": product_stats,
        "results": results,
    }


def get_integrity_centre_overview(
    *,
    search: str = "",
    event_type: str = "",
    tx_status: str = "",
    page: int = 1,
    per_page: int = 25,
) -> dict[str, Any]:
    """Compute live bounded verification dashboard data plus recent audit scan history."""
    deploy_ctx = _resolve_active_deployment_context()
    safe_page = max(1, int(page))
    safe_per = max(1, min(int(per_page), 50))
    offset = (safe_page - 1) * safe_per

    where_clauses: list[str] = []
    params: list[Any] = []
    if event_type and event_type in EVENT_FUNCTION_MAP:
        where_clauses.append("event_type = %s")
        params.append(event_type)
    if tx_status:
        where_clauses.append("tx_status = %s")
        params.append(tx_status)
    if search:
        like = f"%{search.strip()}%"
        where_clauses.append("(batch_code LIKE %s OR event_uuid LIKE %s OR tx_hash LIKE %s)")
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    total_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM blockchain_transactions {where_sql}", tuple(params)) or {}
    total_events = int(total_row.get("cnt") or 0)
    total_pages = max(1, (total_events + safe_per - 1) // safe_per)
    safe_page = min(safe_page, total_pages)
    offset = (safe_page - 1) * safe_per

    rows = fetch_all(
        f"""
        SELECT event_uuid
        FROM blockchain_transactions
        {where_sql}
        ORDER BY tx_record_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params + [safe_per, offset]),
    )
    verified_rows = [verify_operational_event_integrity(r["event_uuid"], deploy_ctx=deploy_ctx) for r in rows]

    # Live KPI totals across bounded current window / recent batch & product summary
    product_rows = fetch_all("SELECT product_code, product_name FROM products ORDER BY product_id DESC LIMIT 20")
    product_stats = _deduplicated_batch_statistics([p["product_code"] for p in product_rows], deploy_ctx)
    batch_rows = fetch_all(
        "SELECT batch_code, batch_status, remaining_quantity, unit FROM herb_batches ORDER BY batch_id DESC LIMIT 20"
    )

    last_scan = fetch_one(
        """
        SELECT iv.*, u.full_name AS actor_name
        FROM integrity_verifications iv
        LEFT JOIN users u ON u.user_id = iv.actor_user_id
        ORDER BY iv.verification_id DESC
        LIMIT 1
        """
    )
    recent_scans = fetch_all(
        """
        SELECT iv.*, u.full_name AS actor_name
        FROM integrity_verifications iv
        LEFT JOIN users u ON u.user_id = iv.actor_user_id
        ORDER BY iv.verification_id DESC
        LIMIT 10
        """
    )

    live_counts = {
        "scanned": len(verified_rows),
        "total_events": total_events,
        "verified_match": sum(1 for r in verified_rows if r["status"] == "verified_match"),
        "integrity_mismatch": sum(1 for r in verified_rows if r["status"] == "integrity_mismatch"),
        "evidence_missing": sum(1 for r in verified_rows if r["status"] in ("evidence_missing", "evidence_mismatch")),
        "pending_anchor": sum(1 for r in verified_rows if r["status"] == "pending_anchor"),
        "unavailable": sum(1 for r in verified_rows if r["status"] in ("blockchain_unavailable", "deployment_mismatch", "reconciliation_required")),
        "verified_products": product_stats["verified_products_count"],
        "total_products": len(product_stats["products"]),
    }

    return {
        "deployment": deploy_ctx,
        "live_counts": live_counts,
        "events": verified_rows,
        "products": product_stats["products"],
        "batches": batch_rows,
        "last_scan": last_scan,
        "recent_scans": recent_scans,
        "page": safe_page,
        "per_page": safe_per,
        "total": total_events,
        "total_pages": total_pages,
        "filters": {"search": search, "event_type": event_type, "tx_status": tx_status},
    }
