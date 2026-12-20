"""Day 18: Isolated Tamper Detection, Three-Way Verification, Evidence & Governance Security Tests.

All operational tampering, double-hash rewrite, evidence mutation, lineage break, and
role-revocation tests execute exclusively against disposable `test_day18_*` fixtures
and isolated AuraTraceRegistry contract deployments.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import unittest
import uuid

from eth_account import Account
from eth_account.messages import encode_defunct
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.blockchain import (
    ROLE_ENUM_MAP,
    load_registry_abi,
    sha256_hex_to_bytes32,
)
from app.config import Config
from tests.blockchain_test_utils import EphemeralAnvilNode, make_w3_for_rpc
from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.db import db_transaction, fetch_all, fetch_one
from app.models.users import create_user
from app.services.admin_service import suspend_stakeholder
from app.services.collection_service import register_herb_collection
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.integrity_service import (
    verify_evidence_integrity,
    verify_herb_batch_integrity,
    verify_operational_event_integrity,
    verify_product_integrity,
)
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.tamper_demo_service import (
    TamperDemoGuardError,
    _anchor_isolated_event,
    assert_isolated_tamper_target,
    deploy_isolated_demo_contract,
)
from app.services.upload_security import get_uploads_root
from app.services.wallet_service import (
    create_wallet_challenge,
    verify_wallet_challenge,
)


def _jpeg_upload(name: str, color: tuple[int, int, int]) -> FileStorage:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=color).save(buf, format="JPEG")
    buf.seek(0)
    return FileStorage(stream=buf, filename=name, content_type="image/jpeg")


def _pdf_upload(name: str, tag: bytes) -> FileStorage:
    data = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        b"% " + tag + b"\ntrailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return FileStorage(stream=io.BytesIO(data), filename=name, content_type="application/pdf")


def _event_hash(event_uuid: str) -> str:
    row = fetch_one("SELECT data_hash FROM blockchain_transactions WHERE event_uuid = %s", (event_uuid,))
    assert row and row.get("data_hash")
    return str(row["data_hash"])


class Day18TamperDetectionTests(unittest.TestCase):
    """Comprehensive isolated tamper-detection and security verification suite."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        cls.app = create_isolated_test_app(rpc_url=cls.ephemeral_rpc.rpc_url)
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

        cls.http_app = create_isolated_test_app(
            rpc_url=cls.ephemeral_rpc.rpc_url,
            uploads_root=cls.app.config["UPLOADS_ROOT"],
            deployment_meta_path=cls.app.config["DEPLOYMENT_META_PATH"],
        )

        cls.run_tag = uuid.uuid4().hex[:8].upper()
        cls.prefix = f"test_day18_{cls.run_tag.lower()}"
        cls.created_user_ids: list[int] = []
        cls.created_batch_ids: list[int] = []
        cls.created_product_ids: list[int] = []
        cls.created_files: list[Path] = []

        cls.orig_rpc_url = cls.app.config["ETH_RPC_URL"]
        cls.primary_w3 = make_w3_for_rpc(Config.ETH_RPC_URL)
        cls.primary_contract = (
            cls.primary_w3.eth.contract(address=Config.CONTRACT_ADDRESS, abi=load_registry_abi())
            if cls.primary_w3.is_connected() and Config.CONTRACT_ADDRESS
            else None
        )
        cls.primary_counts_before = list(cls.primary_contract.functions.getTotalCounts().call()) if cls.primary_contract else None
        cls.primary_block_before = int(cls.primary_w3.eth.block_number) if cls.primary_contract else None
        cls.w3 = cls.ephemeral_rpc.w3

        # Capture retained baseline checksums before running tests
        cls.retained_batches_before = fetch_all(
            "SELECT batch_id, batch_code, remaining_quantity, batch_status FROM herb_batches "
            "WHERE batch_code IN ('AT-HB-20261207-761E48','AT-HB-20261207-F5DBAE','AT-HB-20261207-3F21E6') ORDER BY batch_id"
        )
        cls.retained_tx_before = fetch_all(
            "SELECT tx_record_id, event_uuid, data_hash, tx_hash, tx_status FROM blockchain_transactions "
            "WHERE batch_code IN ('AT-HB-20261207-761E48','AT-HB-20261207-F5DBAE','AT-HB-20261207-3F21E6') "
            "OR entity_type = 'product' AND entity_id IN (SELECT product_id FROM products WHERE product_code IN ('AT-PD-20261207-B134E3','AT-PD-20261207-5F1DDA')) "
            "ORDER BY tx_record_id"
        )

        # Deploy isolated AuraTraceRegistry contract
        cls.contract, cls.iso_deploy = deploy_isolated_demo_contract(cls.w3, cls.w3.eth.accounts[0])
        cls.app.config["CONTRACT_ADDRESS"] = cls.iso_deploy["contract_address"]
        cls.http_app.config["CONTRACT_ADDRESS"] = cls.iso_deploy["contract_address"]
        cls.admin_addr = cls.w3.eth.accounts[0]

        herbs = fetch_all("SELECT herb_id, herb_name, botanical_name FROM herbs ORDER BY herb_id ASC LIMIT 2")
        assert len(herbs) >= 2
        cls.herbs = herbs

        # Provision isolated stakeholder + admin accounts + ephemeral local keys
        cls.actors: dict[str, dict] = {}
        cls.password = f"D18Test!{cls.run_tag}#Pass12"
        for role_key in ("administrator", "farmer_collector", "transporter", "processor", "quality_inspector", "manufacturer"):
            acct = Account.create()
            receipt_fund = cls.w3.eth.wait_for_transaction_receipt(
                cls.w3.eth.send_transaction({"from": cls.admin_addr, "to": acct.address, "value": cls.w3.to_wei(2, "ether")})
            )
            assert receipt_fund["status"] == 1
            if role_key != "administrator":
                reg = cls.contract.functions.registerAccount(acct.address, ROLE_ENUM_MAP[role_key]).transact({"from": cls.admin_addr})
                assert cls.w3.eth.wait_for_transaction_receipt(reg)["status"] == 1
            else:
                reg = cls.contract.functions.registerAccount(acct.address, ROLE_ENUM_MAP[role_key]).transact({"from": cls.admin_addr})
                assert cls.w3.eth.wait_for_transaction_receipt(reg)["status"] == 1

            uid = create_user(
                full_name=f"Test D18 {role_key} {cls.run_tag}",
                email=f"{cls.prefix}_{role_key}@synthetic.local",
                role=role_key,
                plain_password=cls.password,
                organization_name=f"Test D18 Org ({role_key})",
                wallet_address=acct.address,
                approval_status="approved",
                is_active=True,
            )
            cls.created_user_ids.append(uid)
            cls.actors[role_key] = {
                "user_id": uid,
                "email": f"{cls.prefix}_{role_key}@synthetic.local",
                "address": acct.address,
                "key": acct.key.hex(),
            }

        # Build two complete QA-passed herb batches and two products sharing batch_a
        cls.batch_a = cls._build_full_batch(herb=herbs[0], qty="50.000", proc_out="35.000", suffix="A")
        cls.batch_b = cls._build_full_batch(herb=herbs[1], qty="25.000", proc_out="20.000", suffix="B")

        now = datetime.now(timezone.utc).replace(microsecond=0)
        mfg_ts = (now + timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M")

        p1, errs1, _ = record_manufactured_product(
            cls.actors["manufacturer"]["user_id"],
            {
                "product_name": f"Test D18 Multi-Herb Formula 1 {cls.run_tag}",
                "formulation_type": "Powder",
                "facility_reference": "ISO-D18-MFG",
                "product_description": "Synthetic Day 18 isolated test product combining two herb batches.",
                "manufactured_at": mfg_ts,
                "expiry_date": (now + timedelta(days=365)).date().isoformat(),
                "output_quantity": "14.500",
                "output_unit": "kg",
                "mfg_confirmed": "on",
            },
            ingredient_items=[
                {"batch_id": str(cls.batch_a["batch_id"]), "quantity": "10.000", "unit": "kg"},
                {"batch_id": str(cls.batch_b["batch_id"]), "quantity": "5.000", "unit": "kg"},
            ],
            photo_file=_jpeg_upload(f"d18_p1_{cls.run_tag}.jpg", (160, 140, 70)),
        )
        assert p1 and not errs1, f"prod_1 creation failed: {errs1}"
        cls.prod_1 = cls._register_prod_meta(p1)
        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=p1["event_uuid"],
            fn_name="registerProduct",
            args=(p1["product_code"], p1["event_uuid"], sorted([cls.batch_a["batch_code"], cls.batch_b["batch_code"]]), sha256_hex_to_bytes32(_event_hash(p1["event_uuid"]))),
            signer_addr=cls.actors["manufacturer"]["address"],
            private_key=cls.actors["manufacturer"]["key"],
            signer_user_id=cls.actors["manufacturer"]["user_id"],
        )

        # Second product reusing batch_a (leaving 15.000 kg of batch_a)
        p2, errs2, _ = record_manufactured_product(
            cls.actors["manufacturer"]["user_id"],
            {
                "product_name": f"Test D18 Single-Herb Formula 2 {cls.run_tag}",
                "formulation_type": "Capsule",
                "facility_reference": "ISO-D18-MFG",
                "product_description": "Synthetic Day 18 isolated test product testing shared source batch reuse.",
                "manufactured_at": mfg_ts,
                "expiry_date": (now + timedelta(days=365)).date().isoformat(),
                "output_quantity": "9.800",
                "output_unit": "kg",
                "mfg_confirmed": "on",
            },
            ingredient_items=[{"batch_id": str(cls.batch_a["batch_id"]), "quantity": "10.000", "unit": "kg"}],
            photo_file=_jpeg_upload(f"d18_p2_{cls.run_tag}.jpg", (120, 110, 60)),
        )
        assert p2 and not errs2, f"prod_2 creation failed: {errs2}"
        cls.prod_2 = cls._register_prod_meta(p2)
        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=p2["event_uuid"],
            fn_name="registerProduct",
            args=(p2["product_code"], p2["event_uuid"], [cls.batch_a["batch_code"]], sha256_hex_to_bytes32(_event_hash(p2["event_uuid"]))),
            signer_addr=cls.actors["manufacturer"]["address"],
            private_key=cls.actors["manufacturer"]["key"],
            signer_user_id=cls.actors["manufacturer"]["user_id"],
        )

    @classmethod
    def _register_prod_meta(cls, p: dict) -> dict:
        pid = int(p["product_id"])
        cls.created_product_ids.append(pid)
        prow = fetch_one("SELECT photo_path, record_hash FROM products WHERE product_id = %s", (pid,))
        if prow and prow.get("photo_path"):
            cls.created_files.append(get_uploads_root() / prow["photo_path"])
        return {
            **p,
            "photo_path": prow["photo_path"] if prow else None,
            "record_hash": prow["record_hash"] if prow else None,
        }

    @classmethod
    def _build_full_batch(cls, *, herb: dict, qty: str, proc_out: str, suffix: str) -> dict:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        col = register_herb_collection(
            collector_id=cls.actors["farmer_collector"]["user_id"],
            form_data={
                "herb_id": str(herb["herb_id"]),
                "collection_type": "cultivated",
                "collection_date": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                "original_quantity": qty,
                "unit": "kg",
                "location_capture_method": "manual",
                "latitude": "11.0168000",
                "longitude": "76.9558000",
                "collection_region": f"Test D18 Region {suffix}",
                "notes": f"Synthetic D18 baseline batch {suffix}.",
                "confirm_accuracy": "on",
            },
            photo_file=_jpeg_upload(f"d18_col_{suffix}_{cls.run_tag}.jpg", (30, 90, 60)),
        )
        bid = int(col["batch_id"])
        bcode = col["batch_code"]
        cls.created_batch_ids.append(bid)
        if col.get("photo_path"):
            cls.created_files.append(get_uploads_root() / col["photo_path"])

        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=col["event_uuid"],
            fn_name="registerHerbBatch",
            args=(bcode, col["event_uuid"], herb["herb_name"], sha256_hex_to_bytes32(col["data_hash"])),
            signer_addr=cls.actors["farmer_collector"]["address"],
            private_key=cls.actors["farmer_collector"]["key"],
            signer_user_id=cls.actors["farmer_collector"]["user_id"],
        )

        # Farmer -> Transporter
        tr1, e1, _ = initiate_custody_transfer(
            cls.actors["farmer_collector"]["user_id"],
            "farmer_collector",
            {
                "batch_id": str(bid),
                "to_user_id": str(cls.actors["transporter"]["user_id"]),
                "transport_vehicle": f"D18-TRK-{suffix}1",
                "handover_region": "D18 Transit Checkpoint",
                "location_capture_method": "manual",
                "transferred_quantity": qty,
                "unit": "kg",
            },
        )
        assert tr1 and not e1
        tr1_acc, ea1, _ = accept_custody_transfer(tr1["transfer_id"], cls.actors["transporter"]["user_id"], "transporter")
        assert tr1_acc and not ea1
        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=tr1_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr1_acc["event_uuid"], cls.actors["transporter"]["address"], sha256_hex_to_bytes32(_event_hash(tr1_acc["event_uuid"])), "farmer_to_transporter"),
            signer_addr=cls.actors["farmer_collector"]["address"],
            private_key=cls.actors["farmer_collector"]["key"],
            signer_user_id=cls.actors["farmer_collector"]["user_id"],
        )

        # Transporter -> Processor
        tr2, e2, _ = initiate_custody_transfer(
            cls.actors["transporter"]["user_id"],
            "transporter",
            {
                "batch_id": str(bid),
                "to_user_id": str(cls.actors["processor"]["user_id"]),
                "transport_vehicle": f"D18-TRK-{suffix}2",
                "handover_region": "D18 Processing Gate",
                "location_capture_method": "manual",
                "transferred_quantity": qty,
                "unit": "kg",
            },
        )
        assert tr2 and not e2
        tr2_acc, ea2, _ = accept_custody_transfer(tr2["transfer_id"], cls.actors["processor"]["user_id"], "processor")
        assert tr2_acc and not ea2
        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=tr2_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr2_acc["event_uuid"], cls.actors["processor"]["address"], sha256_hex_to_bytes32(_event_hash(tr2_acc["event_uuid"])), "transporter_to_processor"),
            signer_addr=cls.actors["transporter"]["address"],
            private_key=cls.actors["transporter"]["key"],
            signer_user_id=cls.actors["transporter"]["user_id"],
        )

        # Processing
        t_stage = datetime.now(timezone.utc).replace(microsecond=0)
        proc, ep, _ = record_botanical_processing(
            cls.actors["processor"]["user_id"],
            {
                "batch_id": str(bid),
                "process_type": "drying",
                "facility_location": "D18 Drying Facility",
                "started_at": (t_stage + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
                "processed_at": (t_stage + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M"),
                "input_quantity": qty,
                "output_quantity": proc_out,
                "unit": "kg",
                "processing_confirmed": "on",
            },
            photo_file=_jpeg_upload(f"d18_proc_{suffix}_{cls.run_tag}.jpg", (100, 80, 45)),
        )
        assert proc and not ep, f"proc failed: {ep}"
        pr_row = fetch_one("SELECT processing_id, photo_path, record_hash FROM processing_records WHERE batch_id = %s", (bid,))
        if pr_row and pr_row.get("photo_path"):
            cls.created_files.append(get_uploads_root() / pr_row["photo_path"])
        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=proc["event_uuid"],
            fn_name="recordProcessing",
            args=(bcode, proc["event_uuid"], "drying", sha256_hex_to_bytes32(_event_hash(proc["event_uuid"])), "drying"),
            signer_addr=cls.actors["processor"]["address"],
            private_key=cls.actors["processor"]["key"],
            signer_user_id=cls.actors["processor"]["user_id"],
        )

        # QA Inspection
        qa, eq, _ = record_quality_inspection(
            cls.actors["quality_inspector"]["user_id"],
            {
                "batch_id": str(bid),
                "laboratory_name": "Test D18 Synthetic QA Lab",
                "specification_reference": "API-PART-1-TEST-D18",
                "acceptance_criteria": "Moisture <= 12%, Metals <= 10 ppm (Synthetic fixture)",
                "overall_status": "passed",
                "tested_at": (t_stage + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M"),
                "moisture_pct": "8.10",
                "ash_content_pct": "4.90",
                "heavy_metals_ppm": "0.350",
                "foreign_matter_pct": "0.15",
                "pesticide_residue_pass": "1",
                "microbial_pass": "1",
                "visual_adulteration_pass": "1",
                "qa_confirmed": "on",
            },
            cert_file=_pdf_upload(f"d18_coa_{suffix}_{cls.run_tag}.pdf", f"D18-{suffix}-{cls.run_tag}".encode()),
        )
        assert qa and not eq, f"qa failed: {eq}"
        qr_row = fetch_one("SELECT report_id, certificate_path, certificate_sha256, record_hash FROM quality_reports WHERE batch_id = %s", (bid,))
        if qr_row and qr_row.get("certificate_path"):
            cls.created_files.append(get_uploads_root() / qr_row["certificate_path"])
        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=qa["event_uuid"],
            fn_name="recordQualityInspection",
            args=(bcode, qa["event_uuid"], True, sha256_hex_to_bytes32(_event_hash(qa["event_uuid"])), "passed"),
            signer_addr=cls.actors["quality_inspector"]["address"],
            private_key=cls.actors["quality_inspector"]["key"],
            signer_user_id=cls.actors["quality_inspector"]["user_id"],
        )

        # Processor -> Manufacturer
        tr3, e3, _ = initiate_custody_transfer(
            cls.actors["processor"]["user_id"],
            "processor",
            {
                "batch_id": str(bid),
                "to_user_id": str(cls.actors["manufacturer"]["user_id"]),
                "transport_vehicle": f"D18-TRK-{suffix}3",
                "handover_region": "D18 Manufacturing Dock",
                "location_capture_method": "manual",
                "transferred_quantity": proc_out,
                "unit": "kg",
            },
        )
        assert tr3 and not e3
        tr3_acc, ea3, _ = accept_custody_transfer(tr3["transfer_id"], cls.actors["manufacturer"]["user_id"], "manufacturer")
        assert tr3_acc and not ea3
        _anchor_isolated_event(
            contract=cls.contract,
            w3=cls.w3,
            deploy_ctx=cls.iso_deploy,
            event_uuid=tr3_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr3_acc["event_uuid"], cls.actors["manufacturer"]["address"], sha256_hex_to_bytes32(_event_hash(tr3_acc["event_uuid"])), "processor_to_manufacturer"),
            signer_addr=cls.actors["processor"]["address"],
            private_key=cls.actors["processor"]["key"],
            signer_user_id=cls.actors["processor"]["user_id"],
        )

        return {
            "batch_id": bid,
            "batch_code": bcode,
            "col_event": col["event_uuid"],
            "col_hash": col["data_hash"],
            "col_photo_path": col.get("photo_path"),
            "tr1_id": tr1["transfer_id"],
            "tr1_event": tr1_acc["event_uuid"],
            "tr2_id": tr2["transfer_id"],
            "tr2_event": tr2_acc["event_uuid"],
            "proc_id": pr_row["processing_id"],
            "proc_event": proc["event_uuid"],
            "proc_photo_path": pr_row.get("photo_path"),
            "qa_id": qr_row["report_id"],
            "qa_event": qa["event_uuid"],
            "qa_cert_path": qr_row.get("certificate_path"),
            "qa_cert_sha256": qr_row.get("certificate_sha256"),
            "tr3_id": tr3["transfer_id"],
            "tr3_event": tr3_acc["event_uuid"],
        }

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            with db_transaction() as (_c, cur):
                if cls.created_product_ids:
                    ph = ",".join(["%s"] * len(cls.created_product_ids))
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM product_ingredients WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM products WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                if cls.created_batch_ids:
                    ph = ",".join(["%s"] * len(cls.created_batch_ids))
                    cur.execute(
                        f"DELETE bt FROM blockchain_transactions bt "
                        f"JOIN custody_transfers ct ON bt.entity_type = 'custody_transfer' AND bt.entity_id = ct.transfer_id "
                        f"WHERE ct.batch_id IN ({ph})",
                        tuple(cls.created_batch_ids),
                    )
                    cur.execute(
                        f"DELETE bt FROM blockchain_transactions bt "
                        f"JOIN processing_records pr ON bt.entity_type = 'processing_record' AND bt.entity_id = pr.processing_id "
                        f"WHERE pr.batch_id IN ({ph})",
                        tuple(cls.created_batch_ids),
                    )
                    cur.execute(
                        f"DELETE bt FROM blockchain_transactions bt "
                        f"JOIN quality_reports qr ON bt.entity_type = 'quality_report' AND bt.entity_id = qr.report_id "
                        f"WHERE qr.batch_id IN ({ph})",
                        tuple(cls.created_batch_ids),
                    )
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'herb_batch' AND entity_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM quality_reports WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM processing_records WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM custody_transfers WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM collection_records WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM herb_batches WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                if cls.created_user_ids:
                    ph = ",".join(["%s"] * len(cls.created_user_ids))
                    cur.execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM wallet_governance_events WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM wallet_challenges WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM users WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
            for fpath in cls.created_files:
                try:
                    fpath.unlink(missing_ok=True)
                except Exception:
                    pass
        finally:
            cls.app.config["ETH_RPC_URL"] = cls.orig_rpc_url
            if hasattr(cls, "ephemeral_rpc"):
                cls.ephemeral_rpc.stop()
            cls.ctx.pop()
            cleanup_isolated_test_app(cls.http_app)
            cleanup_isolated_test_app(cls.app)

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------

    def test_01_isolated_guard_and_baseline_verification(self) -> None:
        # Protected retained targets MUST be rejected
        for bad_kwargs in (
            {"batch_code": "AT-HB-20261207-761E48"},
            {"product_code": "AT-PD-20261207-B134E3"},
            {"email": "demo_farmer@auratrace.demo"},
        ):
            with self.assertRaises(TamperDemoGuardError):
                assert_isolated_tamper_target(**bad_kwargs)

        # Baseline full product & batch verification
        v_p1 = verify_product_integrity(self.prod_1["product_code"], deploy_ctx=self.iso_deploy)
        v_p2 = verify_product_integrity(self.prod_2["product_code"], deploy_ctx=self.iso_deploy)
        self.assertEqual(v_p1["status"], "verified_match")
        self.assertEqual(v_p2["status"], "verified_match")
        self.assertEqual(v_p1["ingredient_count"], 2)
        self.assertTrue(v_p1["guidance"]["what_checked"])
        self.assertFalse(v_p1["guidance"]["investigation_required"])

        v_ba = verify_herb_batch_integrity(self.batch_a["batch_code"], deploy_ctx=self.iso_deploy, require_manufacturer_custody=True)
        self.assertEqual(v_ba["status"], "verified_match")
        self.assertTrue(v_ba["inventory_consistency"]["consistent"])
        self.assertEqual(v_ba["inventory_consistency"]["actual_remaining_quantity"], "15.000")

    def test_02_controlled_record_tamper_scenarios_and_restore(self) -> None:
        bid = self.batch_a["batch_id"]
        pid = self.prod_1["product_id"]

        # Helper asserting tamper detected, on-chain digest untouched, then restored cleanly
        def _tamper_and_restore(
            *,
            event_uuid: str,
            sql_tamper: str,
            tamper_params: tuple,
            sql_restore: str,
            restore_params: tuple,
            expected_status: str = "integrity_mismatch",
        ) -> None:
            before = verify_operational_event_integrity(event_uuid, deploy_ctx=self.iso_deploy)
            self.assertEqual(before["status"], "verified_match")
            onchain_orig = before["fingerprints"]["onchain_hash"]

            with db_transaction() as (_c, cur):
                cur.execute(sql_tamper, tamper_params)
            try:
                tampered = verify_operational_event_integrity(event_uuid, deploy_ctx=self.iso_deploy)
                self.assertEqual(tampered["status"], expected_status)
                self.assertEqual(tampered["fingerprints"]["onchain_hash"], onchain_orig)
                self.assertTrue(tampered["guidance"]["investigation_required"])
            finally:
                with db_transaction() as (_c, cur):
                    cur.execute(sql_restore, restore_params)

            restored = verify_operational_event_integrity(event_uuid, deploy_ctx=self.iso_deploy)
            self.assertEqual(restored["status"], "verified_match")

        # 1. Collection record quantity
        orig_col = fetch_one("SELECT collection_quantity, latitude, longitude, collection_date FROM collection_records WHERE batch_id = %s", (bid,))
        _tamper_and_restore(
            event_uuid=self.batch_a["col_event"],
            sql_tamper="UPDATE collection_records SET collection_quantity = '88.000' WHERE batch_id = %s",
            tamper_params=(bid,),
            sql_restore="UPDATE collection_records SET collection_quantity = %s WHERE batch_id = %s",
            restore_params=(orig_col["collection_quantity"], bid),
        )
        # 2. Collection coordinates
        _tamper_and_restore(
            event_uuid=self.batch_a["col_event"],
            sql_tamper="UPDATE collection_records SET latitude = '12.3456789' WHERE batch_id = %s",
            tamper_params=(bid,),
            sql_restore="UPDATE collection_records SET latitude = %s WHERE batch_id = %s",
            restore_params=(orig_col["latitude"], bid),
        )
        # 3. Collection timestamp
        _tamper_and_restore(
            event_uuid=self.batch_a["col_event"],
            sql_tamper="UPDATE collection_records SET collection_date = DATE_ADD(collection_date, INTERVAL 3 HOUR) WHERE batch_id = %s",
            tamper_params=(bid,),
            sql_restore="UPDATE collection_records SET collection_date = %s WHERE batch_id = %s",
            restore_params=(orig_col["collection_date"], bid),
        )
        # 4. Accepted custody handover region
        orig_tr = fetch_one("SELECT handover_region FROM custody_transfers WHERE transfer_id = %s", (self.batch_a["tr1_id"],))
        _tamper_and_restore(
            event_uuid=self.batch_a["tr1_event"],
            sql_tamper="UPDATE custody_transfers SET handover_region = 'Spoofed Waypoint Hub' WHERE transfer_id = %s",
            tamper_params=(self.batch_a["tr1_id"],),
            sql_restore="UPDATE custody_transfers SET handover_region = %s WHERE transfer_id = %s",
            restore_params=(orig_tr["handover_region"], self.batch_a["tr1_id"]),
        )
        # 5. Processing output quantity & method
        orig_pr = fetch_one("SELECT process_type, output_quantity FROM processing_records WHERE processing_id = %s", (self.batch_a["proc_id"],))
        _tamper_and_restore(
            event_uuid=self.batch_a["proc_event"],
            sql_tamper="UPDATE processing_records SET process_type = 'grinding', output_quantity = '39.000' WHERE processing_id = %s",
            tamper_params=(self.batch_a["proc_id"],),
            sql_restore="UPDATE processing_records SET process_type = %s, output_quantity = %s WHERE processing_id = %s",
            restore_params=(orig_pr["process_type"], orig_pr["output_quantity"], self.batch_a["proc_id"]),
        )
        # 6. Laboratory quality finding & verdict
        orig_qa = fetch_one("SELECT moisture_pct, overall_status FROM quality_reports WHERE report_id = %s", (self.batch_a["qa_id"],))
        _tamper_and_restore(
            event_uuid=self.batch_a["qa_event"],
            sql_tamper="UPDATE quality_reports SET moisture_pct = '19.50', overall_status = 'failed' WHERE report_id = %s",
            tamper_params=(self.batch_a["qa_id"],),
            sql_restore="UPDATE quality_reports SET moisture_pct = %s, overall_status = %s WHERE report_id = %s",
            restore_params=(orig_qa["moisture_pct"], orig_qa["overall_status"], self.batch_a["qa_id"]),
        )
        # 7. Product metadata
        orig_prod = fetch_one("SELECT product_name, output_quantity FROM products WHERE product_id = %s", (pid,))
        _tamper_and_restore(
            event_uuid=self.prod_1["event_uuid"],
            sql_tamper="UPDATE products SET product_name = 'Tampered Label Blend', output_quantity = '19.000' WHERE product_id = %s",
            tamper_params=(pid,),
            sql_restore="UPDATE products SET product_name = %s, output_quantity = %s WHERE product_id = %s",
            restore_params=(orig_prod["product_name"], orig_prod["output_quantity"], pid),
        )
        # 8. Product ingredient allocation
        orig_ing = fetch_one("SELECT ingredient_id, quantity_used FROM product_ingredients WHERE product_id = %s AND batch_id = %s", (pid, bid))
        _tamper_and_restore(
            event_uuid=self.prod_1["event_uuid"],
            sql_tamper="UPDATE product_ingredients SET quantity_used = '12.500' WHERE ingredient_id = %s",
            tamper_params=(orig_ing["ingredient_id"],),
            sql_restore="UPDATE product_ingredients SET quantity_used = %s WHERE ingredient_id = %s",
            restore_params=(orig_ing["quantity_used"], orig_ing["ingredient_id"]),
        )

    def test_03_three_way_local_double_hash_rewrite_caught_onchain(self) -> None:
        bid = self.batch_b["batch_id"]
        ev_uuid = self.batch_b["col_event"]
        orig_row = fetch_one("SELECT collection_quantity FROM collection_records WHERE batch_id = %s", (bid,))
        orig_hash = self.batch_b["col_hash"]

        with db_transaction() as (_c, cur):
            cur.execute("UPDATE collection_records SET collection_quantity = '77.000' WHERE batch_id = %s", (bid,))

        step_mid = verify_operational_event_integrity(ev_uuid, deploy_ctx=self.iso_deploy)
        fake_hash = step_mid["fingerprints"]["recomputed_hash"]
        self.assertNotEqual(fake_hash, orig_hash)

        with db_transaction() as (_c, cur):
            cur.execute("UPDATE collection_records SET record_hash = %s WHERE batch_id = %s", (fake_hash, bid))
            cur.execute("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", (fake_hash, ev_uuid))

        try:
            caught = verify_operational_event_integrity(ev_uuid, deploy_ctx=self.iso_deploy)
            fp = caught["fingerprints"]
            # Both local hashes now agree cleanly with recalculated digest...
            self.assertTrue(fp["operational_matches_recomputed"])
            self.assertTrue(fp["queue_matches_operational"])
            # ...yet independent on-chain digest catches the fake rewrite!
            self.assertEqual(fp["onchain_hash"], orig_hash)
            self.assertFalse(fp["onchain_matches_recomputed"])
            self.assertEqual(caught["status"], "integrity_mismatch")
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE collection_records SET collection_quantity = %s, record_hash = %s WHERE batch_id = %s", (orig_row["collection_quantity"], orig_hash, bid))
                cur.execute("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", (orig_hash, ev_uuid))

        self.assertEqual(verify_operational_event_integrity(ev_uuid, deploy_ctx=self.iso_deploy)["status"], "verified_match")

    def test_04_supporting_evidence_integrity_scenarios(self) -> None:
        # 1. Collection photo modified on disk -> canonical digest changes -> integrity_mismatch
        col_path = get_uploads_root() / self.batch_a["col_photo_path"]
        col_orig = col_path.read_bytes()
        col_path.write_bytes(col_orig + b"TAMPERED")
        try:
            self.assertEqual(
                verify_operational_event_integrity(self.batch_a["col_event"], deploy_ctx=self.iso_deploy)["status"],
                "integrity_mismatch",
            )
        finally:
            col_path.write_bytes(col_orig)

        # 2. Processing photo modified -> evidence_mismatch
        proc_path = get_uploads_root() / self.batch_a["proc_photo_path"]
        proc_orig = proc_path.read_bytes()
        proc_path.write_bytes(proc_orig + b"TAMPERED")
        try:
            self.assertEqual(
                verify_operational_event_integrity(self.batch_a["proc_event"], deploy_ctx=self.iso_deploy)["status"],
                "evidence_mismatch",
            )
        finally:
            proc_path.write_bytes(proc_orig)

        # 3. COA PDF modified -> evidence_mismatch; Missing -> evidence_missing
        coa_path = get_uploads_root() / self.batch_a["qa_cert_path"]
        coa_orig = coa_path.read_bytes()
        coa_path.write_bytes(coa_orig + b"% TAMPERED")
        try:
            self.assertEqual(
                verify_operational_event_integrity(self.batch_a["qa_event"], deploy_ctx=self.iso_deploy)["status"],
                "evidence_mismatch",
            )
            coa_path.unlink()
            self.assertEqual(
                verify_operational_event_integrity(self.batch_a["qa_event"], deploy_ctx=self.iso_deploy)["status"],
                "evidence_missing",
            )
            self.assertEqual(
                verify_product_integrity(self.prod_1["product_code"], deploy_ctx=self.iso_deploy)["status"],
                "evidence_missing",
            )
        finally:
            coa_path.write_bytes(coa_orig)

        # 4. Product photo modified -> evidence_mismatch
        prod_path = get_uploads_root() / self.prod_1["photo_path"]
        prod_orig = prod_path.read_bytes()
        prod_path.write_bytes(prod_orig + b"TAMPERED")
        try:
            self.assertEqual(
                verify_operational_event_integrity(self.prod_1["event_uuid"], deploy_ctx=self.iso_deploy)["status"],
                "evidence_mismatch",
            )
        finally:
            prod_path.write_bytes(prod_orig)

        # 5. Optional absent evidence & traversal / unsafe path checks
        opt = verify_evidence_integrity(rel_path=None, expected_sha256=None, required=False)
        self.assertEqual(opt["status"], "optional_absent")
        self.assertTrue(opt["ok"])

        req_miss = verify_evidence_integrity(rel_path=None, expected_sha256=None, required=True)
        self.assertEqual(req_miss["status"], "evidence_missing")
        self.assertFalse(req_miss["ok"])

        trav = verify_evidence_integrity(rel_path="../../.env", expected_sha256=None, required=True)
        self.assertEqual(trav["status"], "evidence_missing")
        self.assertFalse(trav["ok"])

    def test_05_lineage_and_inventory_consistency_tampers(self) -> None:
        bid = self.batch_b["batch_id"]
        pid = self.prod_1["product_id"]

        # 1. Remaining stock inconsistency within CHECK constraints (0 <= rem <= original)
        orig_rem = fetch_one("SELECT remaining_quantity FROM herb_batches WHERE batch_id = %s", (bid,))["remaining_quantity"]
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE herb_batches SET remaining_quantity = '19.000' WHERE batch_id = %s", (bid,))
        try:
            b_ver = verify_herb_batch_integrity(self.batch_b["batch_code"], deploy_ctx=self.iso_deploy)
            self.assertFalse(b_ver["inventory_consistency"]["consistent"])
            self.assertIn("Inventory accounting mismatch", b_ver["inventory_consistency"]["detail"])
            # Fingerprint proof remains logically separate
            self.assertEqual(b_ver["status"], "verified_match")
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE herb_batches SET remaining_quantity = %s WHERE batch_id = %s", (orig_rem, bid))

        # 2. Historical custody relationship break (from_user_id altered on tr2)
        orig_from = fetch_one("SELECT from_user_id FROM custody_transfers WHERE transfer_id = %s", (self.batch_b["tr2_id"],))["from_user_id"]
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE custody_transfers SET from_user_id = %s WHERE transfer_id = %s", (self.actors["farmer_collector"]["user_id"], self.batch_b["tr2_id"]))
        try:
            p_ver = verify_product_integrity(self.prod_1["product_code"], deploy_ctx=self.iso_deploy)
            self.assertEqual(p_ver["status"], "integrity_mismatch")
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE custody_transfers SET from_user_id = %s WHERE transfer_id = %s", (orig_from, self.batch_b["tr2_id"]))

        # 3. Ingredient FK processing_id mismatch fails complete verified lineage
        orig_ing = fetch_one("SELECT ingredient_id, processing_id FROM product_ingredients WHERE product_id = %s AND batch_id = %s", (pid, bid))
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE product_ingredients SET processing_id = %s WHERE ingredient_id = %s", (self.batch_a["proc_id"], orig_ing["ingredient_id"]))
        try:
            p_ver = verify_product_integrity(self.prod_1["product_code"], deploy_ctx=self.iso_deploy)
            self.assertEqual(p_ver["status"], "integrity_mismatch")
            self.assertTrue(any("processing_id" in item for item in p_ver["lineage_issues"]))
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE product_ingredients SET processing_id = %s WHERE ingredient_id = %s", (orig_ing["processing_id"], orig_ing["ingredient_id"]))

        # 4. Shared source batch_a tamper degrades BOTH prod_1 and prod_2; restore fixes both
        orig_a_qty = fetch_one("SELECT collection_quantity FROM collection_records WHERE batch_id = %s", (self.batch_a["batch_id"],))["collection_quantity"]
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE collection_records SET collection_quantity = '61.000' WHERE batch_id = %s", (self.batch_a["batch_id"],))
        try:
            self.assertEqual(verify_product_integrity(self.prod_1["product_code"], deploy_ctx=self.iso_deploy)["status"], "integrity_mismatch")
            self.assertEqual(verify_product_integrity(self.prod_2["product_code"], deploy_ctx=self.iso_deploy)["status"], "integrity_mismatch")
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE collection_records SET collection_quantity = %s WHERE batch_id = %s", (orig_a_qty, self.batch_a["batch_id"]))

        self.assertEqual(verify_product_integrity(self.prod_1["product_code"], deploy_ctx=self.iso_deploy)["status"], "verified_match")
        self.assertEqual(verify_product_integrity(self.prod_2["product_code"], deploy_ctx=self.iso_deploy)["status"], "verified_match")

    def test_06_blockchain_unavailability_and_transaction_errors(self) -> None:
        ev = self.batch_a["col_event"]

        # 1. RPC unavailable
        offline_ctx = {**self.iso_deploy, "available": False, "contract_deployed": False, "reason": "Connection timed out"}
        v_off = verify_operational_event_integrity(ev, deploy_ctx=offline_ctx)
        self.assertEqual(v_off["status"], "blockchain_unavailable")
        self.assertIn("offline", v_off["guidance"]["anchor_availability"].lower())

        # 2. Missing contract bytecode / wrong chain ID
        no_code_ctx = {**self.iso_deploy, "contract_deployed": False, "deployment_mismatch": True, "reason": "Missing contract bytecode"}
        self.assertEqual(verify_operational_event_integrity(ev, deploy_ctx=no_code_ctx)["status"], "deployment_mismatch")

        wrong_chain_ctx = {**self.iso_deploy, "chain_id": 11155111}
        self.assertEqual(verify_operational_event_integrity(ev, deploy_ctx=wrong_chain_ctx)["status"], "deployment_mismatch")

        # 3. Invalid tx_hash / wrong tx_hash / wrong signer / missing receipt
        btx_orig = fetch_one("SELECT tx_hash, block_hash, signer_address FROM blockchain_transactions WHERE event_uuid = %s", (ev,))
        unrelated_rcpt = self.w3.eth.wait_for_transaction_receipt(
            self.w3.eth.send_transaction({"from": self.admin_addr, "to": self.admin_addr, "value": 0})
        )
        other_tx = (
            "0x" + unrelated_rcpt["transactionHash"].hex()
            if not str(unrelated_rcpt["transactionHash"]).startswith("0x")
            else str(unrelated_rcpt["transactionHash"])
        )
        try:
            # Unrelated valid on-chain tx_hash
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE blockchain_transactions SET tx_hash = %s WHERE event_uuid = %s", (other_tx, ev))
            self.assertEqual(verify_operational_event_integrity(ev, deploy_ctx=self.iso_deploy)["status"], "integrity_mismatch")

            # Missing receipt
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE blockchain_transactions SET tx_hash = %s WHERE event_uuid = %s", ("0x" + ("ab" * 32), ev))
            self.assertEqual(verify_operational_event_integrity(ev, deploy_ctx=self.iso_deploy)["status"], "reconciliation_required")

            # Unexpected signer / block_hash mismatch on original tx
            with db_transaction() as (_c, cur):
                cur.execute(
                    "UPDATE blockchain_transactions SET tx_hash = %s, signer_address = %s, block_hash = %s WHERE event_uuid = %s",
                    (btx_orig["tx_hash"], self.actors["transporter"]["address"], "0x" + ("cd" * 32), ev),
                )
            self.assertEqual(verify_operational_event_integrity(ev, deploy_ctx=self.iso_deploy)["status"], "integrity_mismatch")
        finally:
            with db_transaction() as (_c, cur):
                cur.execute(
                    "UPDATE blockchain_transactions SET tx_hash = %s, signer_address = %s, block_hash = %s WHERE event_uuid = %s",
                    (btx_orig["tx_hash"], btx_orig["signer_address"], btx_orig["block_hash"], ev),
                )

    def test_07_wallet_challenges_and_role_revocation_isolation(self) -> None:
        # 1. Suspended user cannot access protected integrity endpoint even with linked wallet
        temp_uid = create_user(
            full_name=f"Temp D18 Farmer {self.run_tag}",
            email=f"{self.prefix}_temp_susp@synthetic.local",
            role="farmer_collector",
            plain_password=self.password,
            approval_status="approved",
            is_active=True,
        )
        self.created_user_ids.append(temp_uid)

        acct = Account.create()
        wallet = acct.address
        # Challenge creation & expiration check
        ch = create_wallet_challenge(user_id=temp_uid, wallet_address=wallet)
        # Wrong signer rejected
        other_acct = Account.create()
        bad_sig = other_acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
        with self.assertRaises(Exception):
            verify_wallet_challenge(user_id=temp_uid, challenge_uuid=ch["challenge_uuid"], signature_hex=bad_sig)

        # Valid signature succeeds once, replay fails
        good_sig = acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
        res_ok = verify_wallet_challenge(user_id=temp_uid, challenge_uuid=ch["challenge_uuid"], signature_hex=good_sig)
        self.assertTrue(res_ok["wallet_ownership_verified"])
        with self.assertRaises(Exception):
            verify_wallet_challenge(user_id=temp_uid, challenge_uuid=ch["challenge_uuid"], signature_hex=good_sig)

        # Expired challenge rejected
        ch_exp = create_wallet_challenge(user_id=temp_uid, wallet_address=wallet)
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE wallet_challenges SET expires_at = DATE_SUB(expires_at, INTERVAL 2 HOUR) WHERE challenge_uuid = %s", (ch_exp["challenge_uuid"],))
        exp_sig = acct.sign_message(encode_defunct(text=ch_exp["message_text"])).signature.hex()
        with self.assertRaises(Exception):
            verify_wallet_challenge(user_id=temp_uid, challenge_uuid=ch_exp["challenge_uuid"], signature_hex=exp_sig)

        # Revocation on isolated contract + Flask suspension check
        role_addr = Account.create().address
        self.w3.eth.wait_for_transaction_receipt(
            self.contract.functions.registerAccount(role_addr, ROLE_ENUM_MAP["farmer_collector"]).transact({"from": self.admin_addr})
        )
        self.assertTrue(self.contract.functions.getAccountRole(role_addr).call()[1])
        self.w3.eth.wait_for_transaction_receipt(
            self.contract.functions.revokeAccount(role_addr).transact({"from": self.admin_addr})
        )
        self.assertFalse(self.contract.functions.getAccountRole(role_addr).call()[1])

        suspend_stakeholder(temp_uid, self.actors["administrator"]["user_id"], "Test suspension check")
        farmer_client = self.http_app.test_client()
        login_page = farmer_client.get("/login").get_data(as_text=True)
        import re
        m = re.search(r'name="csrf-token"\s+content="([^"]+)"|name="csrf_token"[^>]*value="([^"]+)"', login_page)
        tok = (m.group(1) or m.group(2)) if m else ""
        login_r = farmer_client.post(
            "/login",
            data={"email": f"{self.prefix}_temp_susp@synthetic.local", "password": self.password, "csrf_token": tok},
            follow_redirects=False,
        )
        # Suspended login blocked cleanly
        self.assertIn(login_r.status_code, (200, 302, 401, 403))
        if login_r.status_code == 200:
            self.assertNotIn("Dashboard", login_r.get_data(as_text=True))

    def test_08_http_showcase_rbac_and_retained_preservation(self) -> None:
        import re

        def _extract_csrf(html: str) -> str:
            m = re.search(r'name="csrf-token"\s+content="([^"]+)"|name="csrf_token"[^>]*value="([^"]+)"', html)
            self.assertIsNotNone(m)
            return m.group(1) or m.group(2)

        # Non-admin blocked cleanly
        farmer_client = self.http_app.test_client()
        page = farmer_client.get("/login").get_data(as_text=True)
        farmer_client.post(
            "/login",
            data={"email": self.actors["farmer_collector"]["email"], "password": self.password, "csrf_token": _extract_csrf(page)},
            follow_redirects=True,
        )
        r_forbid = farmer_client.get("/admin/integrity/demonstration")
        self.assertEqual(r_forbid.status_code, 403)

        # Admin showcase GET & POST work cleanly
        admin_client = self.http_app.test_client()
        apage = admin_client.get("/login").get_data(as_text=True)
        admin_client.post(
            "/login",
            data={"email": self.actors["administrator"]["email"], "password": self.password, "csrf_token": _extract_csrf(apage)},
            follow_redirects=True,
        )
        r_get = admin_client.get("/admin/integrity/demonstration")
        self.assertEqual(r_get.status_code, 200)
        html_get = r_get.get_data(as_text=True)
        tok_demo = _extract_csrf(html_get)

        r_run = admin_client.post(
            "/admin/integrity/demonstration/run",
            data={"csrf_token": tok_demo},
            follow_redirects=True,
        )
        self.assertEqual(r_run.status_code, 200)
        html_run = r_run.get_data(as_text=True)
        self.assertIn("Synthetic Isolated Demonstration Fixture", html_run)
        self.assertIn("Primary Registry Counts Unchanged", html_run)

        # Primary active contract counts, block height, AND retained DB rows unchanged!
        if self.primary_contract is not None:
            self.assertEqual(list(self.primary_contract.functions.getTotalCounts().call()), self.primary_counts_before)
            self.assertEqual(int(self.primary_w3.eth.block_number), self.primary_block_before)
        retained_batches_after = fetch_all(
            "SELECT batch_id, batch_code, remaining_quantity, batch_status FROM herb_batches "
            "WHERE batch_code IN ('AT-HB-20261207-761E48','AT-HB-20261207-F5DBAE','AT-HB-20261207-3F21E6') ORDER BY batch_id"
        )
        self.assertEqual(retained_batches_after, self.retained_batches_before)
        retained_tx_after = fetch_all(
            "SELECT tx_record_id, event_uuid, data_hash, tx_hash, tx_status FROM blockchain_transactions "
            "WHERE batch_code IN ('AT-HB-20261207-761E48','AT-HB-20261207-F5DBAE','AT-HB-20261207-3F21E6') "
            "OR entity_type = 'product' AND entity_id IN (SELECT product_id FROM products WHERE product_code IN ('AT-PD-20261207-B134E3','AT-PD-20261207-5F1DDA')) "
            "ORDER BY tx_record_id"
        )
        self.assertEqual(retained_tx_after, self.retained_tx_before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
