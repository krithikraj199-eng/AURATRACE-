"""Isolated Tamper Detection Guard, Alert Guidance, and Synthetic Showcase for AURA TRACE (Day 18).

All tampering simulations operate STRICTLY on disposable, explicitly prefixed fixtures
and isolated smart-contract deployments. Retained demonstration datasets (`AT-HB-20261207-*`,
`AT-PD-20261207-*`, `demo_*`) and the primary active registry are strictly protected against
mutation or re-anchoring.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import io
import json
from pathlib import Path
from typing import Any
import uuid

from eth_account import Account
from flask import current_app
from PIL import Image
from web3 import Web3
from werkzeug.datastructures import FileStorage

from app.blockchain import (
    FALLBACK_ARTIFACT_PATH,
    ROLE_ENUM_MAP,
    compute_abi_sha256,
    compute_runtime_bytecode_hash,
    get_registry_contract,
    get_web3_client,
    sha256_hex_to_bytes32,
)
from app.db import db_transaction, fetch_all, fetch_one
from app.models.users import create_user
from app.services.collection_service import register_herb_collection
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.integrity_service import (
    INTEGRITY_STATUS_META,
    build_integrity_guidance,
    verify_operational_event_integrity,
    verify_product_integrity,
)
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.upload_security import get_uploads_root

PROTECTED_BATCH_PREFIXES: tuple[str, ...] = (
    "AT-HB-20261207-",
    "AT-HB-20261220-4587F0",
    "AT-HB-20261220-B1E9FA",
    "AT-HB-20261220-81214F",
    "AT-HB-20261220-0D4F6B",
)
PROTECTED_PRODUCT_PREFIXES: tuple[str, ...] = (
    "AT-PD-20261207-",
    "AT-PD-20261220-3C2BC3",
    "AT-PD-20261220-4C7170",
)
PROTECTED_EMAIL_PREFIXES: tuple[str, ...] = ("demo_", "day21_", "day21_corr_")
DISPOSABLE_PREFIXES: tuple[str, ...] = ("iso_day18_", "test_day18_")


class TamperDemoGuardError(Exception):
    """Raised whenever a mutation helper detects an unsafe or non-isolated target."""


def assert_isolated_tamper_target(
    *,
    batch_code: str | None = None,
    product_code: str | None = None,
    email: str | None = None,
    require_testing_or_synthetic: bool = True,
) -> None:
    """Block any tampering/mutation helper from touching retained demo or production targets."""
    if require_testing_or_synthetic:
        testing_flag = bool(current_app.config.get("TESTING"))
        is_prefixed_entity = any(
            (val or "").startswith(DISPOSABLE_PREFIXES) or (val or "").startswith("ISO-D18-")
            for val in (batch_code, product_code, email)
        )
        if not (testing_flag or is_prefixed_entity):
            raise TamperDemoGuardError(
                "Refused tamper simulation outside TESTING mode or isolated synthetic prefix."
            )

    db_name = (current_app.config.get("MYSQL_DATABASE") or "").strip().lower()
    if db_name not in ("auratrace", "auratrace_test") and not db_name.startswith("auratrace_"):
        raise TamperDemoGuardError(f"Unexpected database target '{db_name}' rejected by guard.")

    if email and any(email.strip().lower().startswith(p) for p in PROTECTED_EMAIL_PREFIXES):
        raise TamperDemoGuardError(
            f"Protected demonstration stakeholder '{email}' cannot be targeted by tamper simulations."
        )

    if batch_code and any(batch_code.strip().upper().startswith(p) for p in PROTECTED_BATCH_PREFIXES):
        raise TamperDemoGuardError(
            f"Retained demonstration batch '{batch_code}' is protected and cannot be modified."
        )

    if product_code and any(product_code.strip().upper().startswith(p) for p in PROTECTED_PRODUCT_PREFIXES):
        raise TamperDemoGuardError(
            f"Retained demonstration product '{product_code}' is protected and cannot be modified."
        )


def deploy_isolated_demo_contract(
    w3: Web3 | None = None,
    deployer_address: str | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Deploy a fresh disposable AuraTraceRegistry contract and return (contract, deploy_ctx)."""
    client = w3 or get_web3_client()
    if not client.is_connected():
        raise TamperDemoGuardError("Hardhat RPC 127.0.0.1:8545 must be reachable for isolated deployment.")

    artifact = json.loads(FALLBACK_ARTIFACT_PATH.read_text(encoding="utf-8"))
    deployer = deployer_address or client.eth.accounts[0]
    factory = client.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
    tx_hash = factory.constructor().transact({"from": deployer})
    receipt = client.eth.wait_for_transaction_receipt(tx_hash)
    if int(receipt.get("status", 0)) != 1:
        raise TamperDemoGuardError("Isolated AuraTraceRegistry deployment failed.")

    contract_addr = client.to_checksum_address(receipt["contractAddress"])
    contract = client.eth.contract(address=contract_addr, abi=artifact["abi"])
    runtime_hash, code_len = compute_runtime_bytecode_hash(client, contract_addr)
    block_hash = receipt["blockHash"]
    block_hash_hex = "0x" + block_hash.hex() if not str(block_hash).startswith("0x") else str(block_hash)

    deploy_ctx = {
        "available": True,
        "contract_deployed": True,
        "deployment_mismatch": False,
        "w3": client,
        "contract": contract,
        "rpc_url": current_app.config["ETH_RPC_URL"],
        "chain_id": int(client.eth.chain_id),
        "latest_block": int(client.eth.block_number),
        "contract_address": contract_addr,
        "runtime_bytecode_hash": runtime_hash,
        "bytecode_bytes": code_len,
        "abi_sha256": compute_abi_sha256(),
        "deployment_block_hash": block_hash_hex,
    }
    return contract, deploy_ctx


def _anchor_isolated_event(
    *,
    contract: Any,
    w3: Web3,
    deploy_ctx: dict[str, Any],
    event_uuid: str,
    fn_name: str,
    args: tuple[Any, ...],
    signer_addr: str,
    private_key: str,
    signer_user_id: int | None = None,
) -> dict[str, Any]:
    """Sign and submit a real tx onto the isolated contract and persist its confirmed queue metadata."""
    tx_fn = getattr(contract.functions, fn_name)(*args)
    nonce = w3.eth.get_transaction_count(signer_addr)
    tx_dict = tx_fn.build_transaction(
        {
            "from": signer_addr,
            "nonce": nonce,
            "chainId": int(w3.eth.chain_id),
            "gas": 1_200_000,
            "gasPrice": w3.eth.gas_price,
        }
    )
    signed = Account.sign_transaction(tx_dict, private_key=private_key)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    tx_hash_bytes = w3.eth.send_raw_transaction(raw)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash_bytes)
    assert int(receipt["status"]) == 1, f"{fn_name} failed on isolated contract"

    tx_hash_hex = "0x" + receipt["transactionHash"].hex() if not str(receipt["transactionHash"]).startswith("0x") else str(receipt["transactionHash"])
    block_hash_hex = "0x" + receipt["blockHash"].hex() if not str(receipt["blockHash"]).startswith("0x") else str(receipt["blockHash"])
    block_num = int(receipt["blockNumber"])
    gas_used = int(receipt["gasUsed"])

    with db_transaction() as (_conn, cursor):
        cursor.execute(
            """
            UPDATE blockchain_transactions
            SET tx_hash = %s,
                tx_status = 'confirmed',
                chain_id = %s,
                contract_address = %s,
                deployment_block_hash = %s,
                signer_user_id = COALESCE(%s, signer_user_id),
                signer_address = %s,
                block_number = %s,
                block_hash = %s,
                gas_used = %s,
                integrity_verified = 1,
                integrity_checked_at = NOW(),
                confirmed_at = NOW()
            WHERE event_uuid = %s
            """,
            (
                tx_hash_hex,
                deploy_ctx["chain_id"],
                deploy_ctx["contract_address"],
                deploy_ctx["deployment_block_hash"],
                signer_user_id,
                signer_addr,
                block_num,
                block_hash_hex,
                gas_used,
                event_uuid,
            ),
        )
    return {
        "tx_hash": tx_hash_hex,
        "block_number": block_num,
        "block_hash": block_hash_hex,
    }


def _make_jpeg_upload(filename: str, color: tuple[int, int, int]) -> FileStorage:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=color).save(buf, format="JPEG")
    buf.seek(0)
    return FileStorage(stream=buf, filename=filename, content_type="image/jpeg")


def _make_pdf_upload(filename: str, seed_tag: bytes) -> FileStorage:
    data = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        b"% " + seed_tag + b"\ntrailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return FileStorage(stream=io.BytesIO(data), filename=filename, content_type="application/pdf")


def _event_hash(event_uuid: str) -> str:
    row = fetch_one("SELECT data_hash FROM blockchain_transactions WHERE event_uuid = %s", (event_uuid,))
    assert row and row.get("data_hash"), f"Missing data_hash for event {event_uuid}"
    return str(row["data_hash"])


def run_synthetic_tamper_showcase() -> dict[str, Any]:
    """Execute a real isolated tamper-detection showcase end-to-end and cleanly remove fixtures.

    Uses disposable prefixed DB users/batches/products + a fresh isolated Hardhat deployment
    (leaving primary `CONTRACT_ADDRESS` counters and retained `AT-HB-20261207-*` data untouched).
    """
    assert_isolated_tamper_target(email="iso_day18_guard", require_testing_or_synthetic=True)

    run_tag = uuid.uuid4().hex[:8].upper()
    prefix = f"iso_day18_{run_tag.lower()}"
    herbs = fetch_all("SELECT herb_id, herb_name, botanical_name FROM herbs ORDER BY herb_id ASC LIMIT 1")
    if not herbs:
        raise TamperDemoGuardError("No active herbs found in catalog.")
    herb_id = int(herbs[0]["herb_id"])
    herb_name = herbs[0]["herb_name"]

    w3 = get_web3_client()
    primary_counts_before = list(get_registry_contract(w3).functions.getTotalCounts().call())

    contract, iso_deploy = deploy_isolated_demo_contract(w3, w3.eth.accounts[0])
    admin_addr = w3.eth.accounts[0]

    roles_needed = [
        ("farmer_collector", "Farmer"),
        ("transporter", "Transporter"),
        ("processor", "Processor"),
        ("quality_inspector", "Inspector"),
        ("manufacturer", "Manufacturer"),
    ]
    created_user_ids: list[int] = []
    created_files: list[Path] = []
    batch_ids: list[int] = []
    product_ids: list[int] = []

    try:
        actors: dict[str, dict[str, Any]] = {}
        for role_key, label in roles_needed:
            acct = Account.create()
            fund_tx = w3.eth.send_transaction({
                "from": admin_addr,
                "to": acct.address,
                "value": w3.to_wei(1, "ether"),
            })
            w3.eth.wait_for_transaction_receipt(fund_tx)
            reg_tx = contract.functions.registerAccount(acct.address, ROLE_ENUM_MAP[role_key]).transact({"from": admin_addr})
            w3.eth.wait_for_transaction_receipt(reg_tx)

            uid = create_user(
                full_name=f"Synthetic {label} {run_tag}",
                email=f"{prefix}_{role_key}@synthetic.local",
                role=role_key,
                plain_password=f"IsoDemo!{run_tag}#Pass12",
                organization_name=f"Isolated Tamper Showcase ({label})",
                wallet_address=acct.address,
                approval_status="approved",
                is_active=True,
            )
            created_user_ids.append(uid)
            actors[role_key] = {"user_id": uid, "address": acct.address, "key": acct.key.hex()}

        now = datetime.now(timezone.utc).replace(microsecond=0)

        # 1. Collection
        col_res = register_herb_collection(
            collector_id=actors["farmer_collector"]["user_id"],
            form_data={
                "herb_id": str(herb_id),
                "collection_type": "cultivated",
                "collection_date": (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M"),
                "original_quantity": "40.000",
                "unit": "kg",
                "location_capture_method": "manual",
                "latitude": "11.0168000",
                "longitude": "76.9558000",
                "collection_region": "Isolated Showcase Region",
                "notes": "Synthetic isolated baseline batch.",
                "confirm_accuracy": "on",
            },
            photo_file=_make_jpeg_upload(f"iso_col_{run_tag}.jpg", (34, 92, 68)),
        )
        batch_id = int(col_res["batch_id"])
        batch_code = col_res["batch_code"]
        batch_ids.append(batch_id)
        if col_res.get("photo_path"):
            created_files.append(get_uploads_root() / col_res["photo_path"])

        _anchor_isolated_event(
            contract=contract,
            w3=w3,
            deploy_ctx=iso_deploy,
            event_uuid=col_res["event_uuid"],
            fn_name="registerHerbBatch",
            args=(batch_code, col_res["event_uuid"], herb_name, sha256_hex_to_bytes32(col_res["data_hash"])),
            signer_addr=actors["farmer_collector"]["address"],
            private_key=actors["farmer_collector"]["key"],
            signer_user_id=actors["farmer_collector"]["user_id"],
        )

        # 2. Farmer -> Transporter
        tr1, errs, _ = initiate_custody_transfer(
            actors["farmer_collector"]["user_id"],
            "farmer_collector",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(actors["transporter"]["user_id"]),
                "transport_vehicle": "ISO-TRK-01",
                "handover_region": "Showcase Transit Hub",
                "location_capture_method": "manual",
                "transferred_quantity": "40.000",
                "unit": "kg",
            },
        )
        assert tr1 and not errs, f"tr1 init failed: {errs}"
        tr1_acc, errs, _ = accept_custody_transfer(tr1["transfer_id"], actors["transporter"]["user_id"], "transporter")
        assert tr1_acc and not errs, f"tr1 accept failed: {errs}"
        _anchor_isolated_event(
            contract=contract,
            w3=w3,
            deploy_ctx=iso_deploy,
            event_uuid=tr1_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(batch_code, tr1_acc["event_uuid"], actors["transporter"]["address"], sha256_hex_to_bytes32(_event_hash(tr1_acc["event_uuid"])), "farmer_to_transporter"),
            signer_addr=actors["farmer_collector"]["address"],
            private_key=actors["farmer_collector"]["key"],
            signer_user_id=actors["farmer_collector"]["user_id"],
        )

        # 3. Transporter -> Processor
        tr2, errs, _ = initiate_custody_transfer(
            actors["transporter"]["user_id"],
            "transporter",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(actors["processor"]["user_id"]),
                "transport_vehicle": "ISO-TRK-02",
                "handover_region": "Showcase Processing Unit",
                "location_capture_method": "manual",
                "transferred_quantity": "40.000",
                "unit": "kg",
            },
        )
        assert tr2 and not errs, f"tr2 init failed: {errs}"
        tr2_acc, errs, _ = accept_custody_transfer(tr2["transfer_id"], actors["processor"]["user_id"], "processor")
        assert tr2_acc and not errs, f"tr2 accept failed: {errs}"
        _anchor_isolated_event(
            contract=contract,
            w3=w3,
            deploy_ctx=iso_deploy,
            event_uuid=tr2_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(batch_code, tr2_acc["event_uuid"], actors["processor"]["address"], sha256_hex_to_bytes32(_event_hash(tr2_acc["event_uuid"])), "transporter_to_processor"),
            signer_addr=actors["transporter"]["address"],
            private_key=actors["transporter"]["key"],
            signer_user_id=actors["transporter"]["user_id"],
        )

        # 4. Processing (use current UTC + 1..4 min within server clock-skew grace so started_at >= tr2.received_time)
        t_stage = datetime.now(timezone.utc).replace(microsecond=0)
        proc_res, errs, _ = record_botanical_processing(
            actors["processor"]["user_id"],
            {
                "batch_id": str(batch_id),
                "process_type": "drying",
                "facility_location": "Isolated Drying Unit",
                "started_at": (t_stage + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
                "processed_at": (t_stage + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M"),
                "input_quantity": "40.000",
                "output_quantity": "30.000",
                "unit": "kg",
                "processing_confirmed": "on",
            },
            photo_file=_make_jpeg_upload(f"iso_proc_{run_tag}.jpg", (92, 74, 44)),
        )
        assert proc_res and not errs, f"proc failed: {errs}"
        if proc_res.get("photo_path"):
            created_files.append(get_uploads_root() / proc_res["photo_path"])
        _anchor_isolated_event(
            contract=contract,
            w3=w3,
            deploy_ctx=iso_deploy,
            event_uuid=proc_res["event_uuid"],
            fn_name="recordProcessing",
            args=(batch_code, proc_res["event_uuid"], "drying", sha256_hex_to_bytes32(_event_hash(proc_res["event_uuid"])), "drying"),
            signer_addr=actors["processor"]["address"],
            private_key=actors["processor"]["key"],
            signer_user_id=actors["processor"]["user_id"],
        )

        # 5. Quality Inspection
        qa_res, errs, _ = record_quality_inspection(
            actors["quality_inspector"]["user_id"],
            {
                "batch_id": str(batch_id),
                "laboratory_name": "Isolated Synthetic QA Lab",
                "specification_reference": "API-PART-1-SYNTHETIC",
                "acceptance_criteria": "Moisture <= 12%, Metals <= 10 ppm (Synthetic fixture)",
                "overall_status": "passed",
                "tested_at": (t_stage + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M"),
                "moisture_pct": "8.20",
                "ash_content_pct": "5.10",
                "heavy_metals_ppm": "0.400",
                "foreign_matter_pct": "0.20",
                "pesticide_residue_pass": "1",
                "microbial_pass": "1",
                "visual_adulteration_pass": "1",
                "qa_confirmed": "on",
            },
            cert_file=_make_pdf_upload(f"iso_coa_{run_tag}.pdf", b"ISO-COA-" + run_tag.encode()),
        )
        assert qa_res and not errs, f"qa failed: {errs}"
        qr_row = fetch_one("SELECT certificate_path FROM quality_reports WHERE batch_id = %s ORDER BY report_id DESC LIMIT 1", (batch_id,))
        coa_rel = qr_row["certificate_path"] if qr_row else None
        if coa_rel:
            created_files.append(get_uploads_root() / coa_rel)
        cr_row = fetch_one("SELECT photo_path FROM collection_records WHERE batch_id = %s ORDER BY collection_id ASC LIMIT 1", (batch_id,))
        if cr_row and cr_row.get("photo_path"):
            created_files.append(get_uploads_root() / cr_row["photo_path"])
        pr_row = fetch_one("SELECT photo_path FROM processing_records WHERE batch_id = %s ORDER BY processing_id ASC LIMIT 1", (batch_id,))
        if pr_row and pr_row.get("photo_path"):
            created_files.append(get_uploads_root() / pr_row["photo_path"])
        _anchor_isolated_event(
            contract=contract,
            w3=w3,
            deploy_ctx=iso_deploy,
            event_uuid=qa_res["event_uuid"],
            fn_name="recordQualityInspection",
            args=(batch_code, qa_res["event_uuid"], True, sha256_hex_to_bytes32(_event_hash(qa_res["event_uuid"])), "passed"),
            signer_addr=actors["quality_inspector"]["address"],
            private_key=actors["quality_inspector"]["key"],
            signer_user_id=actors["quality_inspector"]["user_id"],
        )

        # 6. Processor -> Manufacturer
        tr3, errs, _ = initiate_custody_transfer(
            actors["processor"]["user_id"],
            "processor",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(actors["manufacturer"]["user_id"]),
                "transport_vehicle": "ISO-TRK-03",
                "handover_region": "Showcase Manufacturing Suite",
                "location_capture_method": "manual",
                "transferred_quantity": "30.000",
                "unit": "kg",
            },
        )
        assert tr3 and not errs, f"tr3 init failed: {errs}"
        tr3_acc, errs, _ = accept_custody_transfer(tr3["transfer_id"], actors["manufacturer"]["user_id"], "manufacturer")
        assert tr3_acc and not errs, f"tr3 accept failed: {errs}"
        _anchor_isolated_event(
            contract=contract,
            w3=w3,
            deploy_ctx=iso_deploy,
            event_uuid=tr3_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(batch_code, tr3_acc["event_uuid"], actors["manufacturer"]["address"], sha256_hex_to_bytes32(_event_hash(tr3_acc["event_uuid"])), "processor_to_manufacturer"),
            signer_addr=actors["processor"]["address"],
            private_key=actors["processor"]["key"],
            signer_user_id=actors["processor"]["user_id"],
        )

        # 7. Finished Product
        prod_res, errs, _ = record_manufactured_product(
            actors["manufacturer"]["user_id"],
            {
                "product_name": f"Synthetic Tamper Test Extract {run_tag}",
                "formulation_type": "Powder",
                "facility_reference": "ISO-MFG-LAB",
                "product_description": "Synthetic isolated demonstration formulation used strictly for tamper testing.",
                "manufactured_at": (t_stage + timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M"),
                "expiry_date": (now + timedelta(days=365)).date().isoformat(),
                "output_quantity": "14.500",
                "output_unit": "kg",
                "mfg_confirmed": "on",
            },
            ingredient_items=[{"batch_id": str(batch_id), "quantity": "15.000", "unit": "kg"}],
            photo_file=_make_jpeg_upload(f"iso_prod_{run_tag}.jpg", (180, 150, 80)),
        )
        assert prod_res and not errs, f"product failed: {errs}"
        product_id = int(prod_res["product_id"])
        product_code = prod_res["product_code"]
        product_ids.append(product_id)
        prod_row = fetch_one("SELECT photo_path FROM products WHERE product_id = %s", (product_id,))
        if prod_row and prod_row.get("photo_path"):
            created_files.append(get_uploads_root() / prod_row["photo_path"])

        _anchor_isolated_event(
            contract=contract,
            w3=w3,
            deploy_ctx=iso_deploy,
            event_uuid=prod_res["event_uuid"],
            fn_name="registerProduct",
            args=(product_code, prod_res["event_uuid"], [batch_code], sha256_hex_to_bytes32(_event_hash(prod_res["event_uuid"]))),
            signer_addr=actors["manufacturer"]["address"],
            private_key=actors["manufacturer"]["key"],
            signer_user_id=actors["manufacturer"]["user_id"],
        )

        scenarios: list[dict[str, Any]] = []

        def _capture_step(title: str, action_desc: str, report_obj: dict[str, Any], *, snapshot_note: str) -> None:
            guidance = build_integrity_guidance(report_obj)
            fp = report_obj.get("fingerprints") or {}
            scenarios.append({
                "title": title,
                "action": action_desc,
                "status": report_obj["status"],
                "status_label": INTEGRITY_STATUS_META[report_obj["status"]]["label"],
                "badge": INTEGRITY_STATUS_META[report_obj["status"]]["badge"],
                "explanation": report_obj.get("explanation"),
                "recomputed_hash": fp.get("recomputed_hash"),
                "operational_hash": fp.get("operational_record_hash"),
                "queue_hash": fp.get("queue_data_hash"),
                "onchain_hash": fp.get("onchain_hash"),
                "guidance": guidance,
                "snapshot_note": snapshot_note,
            })

        # Step A: Clean baseline
        clean_prod = verify_product_integrity(product_code, deploy_ctx=iso_deploy)
        _capture_step(
            "1. Verified Isolated Baseline",
            f"End-to-end synthetic workflow anchored cleanly on isolated contract {iso_deploy['contract_address'][:12]}...",
            clean_prod["product_event"],
            snapshot_note=f"Full product lineage status: {clean_prod['status']}.",
        )

        # Step B: Direct SQL tamper on canonical collection_records.collection_quantity
        orig_col_row = fetch_one("SELECT collection_quantity FROM collection_records WHERE batch_id = %s", (batch_id,))
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE collection_records SET collection_quantity = '99.000' WHERE batch_id = %s", (batch_id,))
        tamper_col = verify_operational_event_integrity(col_res["event_uuid"], deploy_ctx=iso_deploy)
        _capture_step(
            "2. Direct SQL Tamper (Harvest Quantity 40.000 -> 99.000 kg)",
            "Modified disposable MySQL collection_records.collection_quantity without touching stored hashes or contract.",
            tamper_col,
            snapshot_note="Recalculated SHA-256 diverged immediately from persisted record_hash & on-chain digest.",
        )

        # Step C: Local Double-Hash Rewrite Bypass Attempt (caught on-chain!)
        tampered_recomputed = tamper_col["fingerprints"]["recomputed_hash"]
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE collection_records SET record_hash = %s WHERE batch_id = %s", (tampered_recomputed, batch_id))
            cur.execute("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", (tampered_recomputed, col_res["event_uuid"]))
        double_rewrite = verify_operational_event_integrity(col_res["event_uuid"], deploy_ctx=iso_deploy)
        _capture_step(
            "3. Three-Way Proof: Attacker Rewrites Both Local MySQL Hashes",
            "Attacker updated both collection_records.record_hash and blockchain_transactions.data_hash to match fake 99.000 kg.",
            double_rewrite,
            snapshot_note="Local hashes agree, yet independent on-chain getSupplyEvent() digest exposes the tamper.",
        )

        # Restore collection row
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE collection_records SET collection_quantity = %s WHERE batch_id = %s", (orig_col_row["collection_quantity"], batch_id))
            cur.execute("UPDATE collection_records SET record_hash = %s WHERE batch_id = %s", (col_res["data_hash"], batch_id))
            cur.execute("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", (col_res["data_hash"], col_res["event_uuid"]))

        # Step D: Lab COA disk byte tampering
        assert coa_rel
        coa_path = get_uploads_root() / coa_rel
        orig_coa_bytes = coa_path.read_bytes()
        coa_path.write_bytes(orig_coa_bytes + b"% ALTERED-COA\n")
        coa_tamper = verify_operational_event_integrity(qa_res["event_uuid"], deploy_ctx=iso_deploy)
        _capture_step(
            "4. Altered Laboratory Certificate Bytes on Disk",
            "Appended bytes to disposable COA PDF without altering MySQL record.",
            coa_tamper,
            snapshot_note="Disk SHA-256 diverged from quality_reports.certificate_sha256 -> evidence_mismatch.",
        )

        # Step E: Missing COA breaks finished product lineage
        coa_path.unlink(missing_ok=True)
        missing_prod = verify_product_integrity(product_code, deploy_ctx=iso_deploy)
        _capture_step(
            "5. Deleted Laboratory Certificate Impact on Product Lineage",
            "Deleted required disposable COA PDF; re-ran complete product lineage verification.",
            missing_prod,
            snapshot_note="Finished product lineage failed cleanly with evidence_missing instead of verified_match.",
        )

        # Restore COA file
        coa_path.write_bytes(orig_coa_bytes)

        # Step F: Simulated RPC outage (distinct from tampering)
        offline_deploy = {
            "available": False,
            "contract_deployed": False,
            "deployment_mismatch": False,
            "reason": "Simulated Hardhat RPC connection timeout for operational demonstration.",
            "rpc_url": iso_deploy["rpc_url"],
            "chain_id": None,
            "contract_address": iso_deploy["contract_address"],
        }
        offline_ver = verify_operational_event_integrity(col_res["event_uuid"], deploy_ctx=offline_deploy)
        _capture_step(
            "6. Ethereum Node Offline (Unavailable vs Tampering)",
            "Simulated unreachable RPC endpoint against untouched operational data.",
            offline_ver,
            snapshot_note="Classified accurately as blockchain_unavailable — never mislabeled as tampering.",
        )

        # Step G: Restored baseline
        restored_prod = verify_product_integrity(product_code, deploy_ctx=iso_deploy)
        _capture_step(
            "7. Clean Baseline Restored",
            "Restored original disposable MySQL values, hashes, and PDF bytes.",
            restored_prod["product_event"],
            snapshot_note=f"Full product lineage restored to {restored_prod['status']}.",
        )

        primary_counts_after = list(get_registry_contract(w3).functions.getTotalCounts().call())

        return {
            "label": "Synthetic Isolated Demonstration Fixture (Zero Production / Retained Data Impact)",
            "run_tag": run_tag,
            "isolated_contract_address": iso_deploy["contract_address"],
            "isolated_deployment_block_hash": iso_deploy["deployment_block_hash"],
            "primary_registry_counts_unchanged": primary_counts_before == primary_counts_after,
            "primary_registry_counts": primary_counts_after,
            "executed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scenarios": scenarios,
        }
    finally:
        with db_transaction() as (_c, cur):
            if product_ids:
                ph = ",".join(["%s"] * len(product_ids))
                cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id IN ({ph})", tuple(product_ids))
                cur.execute(f"DELETE FROM product_ingredients WHERE product_id IN ({ph})", tuple(product_ids))
                cur.execute(f"DELETE FROM products WHERE product_id IN ({ph})", tuple(product_ids))
            if batch_ids:
                ph = ",".join(["%s"] * len(batch_ids))
                cur.execute(
                    f"DELETE bt FROM blockchain_transactions bt "
                    f"JOIN custody_transfers ct ON bt.entity_type = 'custody_transfer' AND bt.entity_id = ct.transfer_id "
                    f"WHERE ct.batch_id IN ({ph})",
                    tuple(batch_ids),
                )
                cur.execute(
                    f"DELETE bt FROM blockchain_transactions bt "
                    f"JOIN processing_records pr ON bt.entity_type = 'processing_record' AND bt.entity_id = pr.processing_id "
                    f"WHERE pr.batch_id IN ({ph})",
                    tuple(batch_ids),
                )
                cur.execute(
                    f"DELETE bt FROM blockchain_transactions bt "
                    f"JOIN quality_reports qr ON bt.entity_type = 'quality_report' AND bt.entity_id = qr.report_id "
                    f"WHERE qr.batch_id IN ({ph})",
                    tuple(batch_ids),
                )
                cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'herb_batch' AND entity_id IN ({ph})", tuple(batch_ids))
                cur.execute(f"DELETE FROM quality_reports WHERE batch_id IN ({ph})", tuple(batch_ids))
                cur.execute(f"DELETE FROM processing_records WHERE batch_id IN ({ph})", tuple(batch_ids))
                cur.execute(f"DELETE FROM custody_transfers WHERE batch_id IN ({ph})", tuple(batch_ids))
                cur.execute(f"DELETE FROM collection_records WHERE batch_id IN ({ph})", tuple(batch_ids))
                cur.execute(f"DELETE FROM herb_batches WHERE batch_id IN ({ph})", tuple(batch_ids))
            if created_user_ids:
                ph = ",".join(["%s"] * len(created_user_ids))
                cur.execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({ph})", tuple(created_user_ids))
                cur.execute(f"DELETE FROM wallet_governance_events WHERE user_id IN ({ph})", tuple(created_user_ids))
                cur.execute(f"DELETE FROM wallet_challenges WHERE user_id IN ({ph})", tuple(created_user_ids))
                cur.execute(f"DELETE FROM users WHERE user_id IN ({ph})", tuple(created_user_ids))
        for fpath in created_files:
            try:
                fpath.unlink(missing_ok=True)
            except Exception:
                pass
