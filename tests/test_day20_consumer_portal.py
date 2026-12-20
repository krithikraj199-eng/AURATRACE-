"""Day 20: Public Consumer Verification Portal, Interactive Timeline & Privacy-Preserving Origin Map Tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch
import uuid

from eth_account import Account
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.blockchain import ROLE_ENUM_MAP, load_registry_abi, sha256_hex_to_bytes32
from app.config import Config
from app.db import db_transaction, fetch_all, fetch_one
from app.models.users import create_user
from app.services.collection_service import register_herb_collection
from app.services.consumer_portal_service import public_verify_rate_limiter, sanitize_public_region
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.qr_service import generate_product_qr, resolve_safe_qr_path, revoke_product_qr
from app.services.tamper_demo_service import _anchor_isolated_event, deploy_isolated_demo_contract
from app.services.upload_security import get_uploads_root, resolve_safe_photo_path
from tests.blockchain_test_utils import EphemeralAnvilNode, make_w3_for_rpc
from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app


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


class Day20ConsumerPortalTests(unittest.TestCase):
    """Comprehensive tests covering all 25 Day 20 consumer portal, privacy, security, and isolation scenarios."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        cls.app = create_isolated_test_app(rpc_url=cls.ephemeral_rpc.rpc_url)
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

        cls.orig_rpc_url = cls.app.config["ETH_RPC_URL"]
        cls.orig_contract_addr = cls.app.config["CONTRACT_ADDRESS"]
        cls.primary_w3 = make_w3_for_rpc(Config.ETH_RPC_URL)
        cls.primary_contract = (
            cls.primary_w3.eth.contract(address=Config.CONTRACT_ADDRESS, abi=load_registry_abi())
            if cls.primary_w3.is_connected() and Config.CONTRACT_ADDRESS
            else None
        )
        cls.primary_counts_before = list(cls.primary_contract.functions.getTotalCounts().call()) if cls.primary_contract else None
        cls.primary_block_before = int(cls.primary_w3.eth.block_number) if cls.primary_contract else None
        cls.max_dep_before = int((fetch_one("SELECT COALESCE(MAX(deployment_id),0) mx FROM blockchain_deployments") or {})["mx"])

        cls.retained_batches_before = fetch_all(
            "SELECT batch_code, batch_status, remaining_quantity FROM herb_batches "
            "WHERE batch_code LIKE 'AT-HB-20261207-%' ORDER BY batch_code"
        )
        cls.retained_btx_before = fetch_all(
            "SELECT tx_record_id, tx_status, data_hash FROM blockchain_transactions "
            "WHERE batch_code LIKE 'AT-HB-20261207-%' OR batch_code LIKE 'AT-PD-20261207-%' ORDER BY tx_record_id"
        )

        # Isolated ephemeral RPC node so zero transactions hit primary 8545 state
        cls.w3 = cls.ephemeral_rpc.w3
        assert cls.w3 is not None

        cls.run_tag = uuid.uuid4().hex[:8].upper()
        cls.prefix = f"test_day20_{cls.run_tag.lower()}"
        cls.password = f"D20Test!{cls.run_tag}#Pass12"
        cls.created_user_ids: list[int] = []
        cls.created_batch_ids: list[int] = []
        cls.created_product_ids: list[int] = []
        cls.created_files: list[Path] = []

        cls.contract, cls.iso_deploy = deploy_isolated_demo_contract(cls.w3, cls.w3.eth.accounts[0])
        # Match integrity_service._resolve_active_deployment_context() fallback for non-manifest isolated contracts
        gen_hex = cls.w3.eth.get_block(0)["hash"].hex()
        cls.iso_deploy["deployment_block_hash"] = gen_hex if gen_hex.startswith("0x") else "0x" + gen_hex
        cls.app.config["CONTRACT_ADDRESS"] = cls.iso_deploy["contract_address"]
        cls.admin_addr = cls.w3.eth.accounts[0]

        cls.herbs = fetch_all("SELECT herb_id, herb_name, botanical_name FROM herbs ORDER BY herb_id ASC LIMIT 3")
        assert len(cls.herbs) >= 2

        #Clean any interrupted earlier test_day20_ synthetic records
        with db_transaction() as (_c, cur):
            cur.execute("DELETE qr FROM qr_codes qr JOIN products p ON p.product_id = qr.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE bt FROM blockchain_transactions bt JOIN products p ON bt.entity_type = 'product' AND bt.entity_id = p.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE pi FROM product_ingredients pi JOIN products p ON p.product_id = pi.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE p FROM products p JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE bt FROM blockchain_transactions bt JOIN herb_batches hb ON bt.batch_code = hb.batch_code JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE qr FROM quality_reports qr JOIN users u ON u.user_id = qr.inspector_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE pr FROM processing_records pr JOIN users u ON u.user_id = pr.processor_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE ct FROM custody_transfers ct JOIN users u ON u.user_id = ct.from_user_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE cr FROM collection_records cr JOIN users u ON u.user_id = cr.collector_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE hb FROM herb_batches hb JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE al FROM audit_logs al JOIN users u ON u.user_id = al.actor_user_id WHERE u.email LIKE 'test_day20_%'")
            cur.execute("DELETE FROM users WHERE email LIKE 'test_day20_%'")

        cls.actors: dict[str, dict] = {}
        for role_key in ("administrator", "farmer_collector", "transporter", "processor", "quality_inspector", "manufacturer"):
            acct = Account.create()
            cls.w3.eth.wait_for_transaction_receipt(
                cls.w3.eth.send_transaction({"from": cls.admin_addr, "to": acct.address, "value": cls.w3.to_wei(3, "ether")})
            )
            cls.w3.eth.wait_for_transaction_receipt(
                cls.contract.functions.registerAccount(acct.address, ROLE_ENUM_MAP[role_key]).transact({"from": cls.admin_addr})
            )
            uid = create_user(
                full_name=f"D20 {role_key} {cls.run_tag}",
                email=f"{cls.prefix}_{role_key}@synthetic.local",
                role=role_key,
                plain_password=cls.password,
                organization_name=f"D20 Botanical Org ({role_key})",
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

        # Build two full verified batches:
        # Batch 1: Cultivated Ashwagandha in Erode District (exact coords 11.8881234, 76.1114567 kept private)
        # Batch 2: Wild-harvested Tulsi in Nilgiri District (exact coords 11.0168123, 76.9558456 kept private)
        cls.batch_1 = cls._build_full_batch(
            herb=cls.herbs[0],
            collection_type="cultivated",
            region="Erode Cultivation Valley",
            lat="11.8881234",
            lng="76.1114567",
            qty="40.000",
            out_qty="30.000",
            days_ago=4,
            tag="B1",
        )
        cls.batch_2 = cls._build_full_batch(
            herb=cls.herbs[1],
            collection_type="wild_harvested",
            region="Nilgiri Biosphere Sanctuary Sector-9",
            lat="11.0168123",
            lng="76.9558456",
            qty="25.000",
            out_qty="20.000",
            days_ago=3,
            tag="B2",
        )

        # Product 1: Multi-herb fully verified product (also embeds benign XSS string in name/description for escaping checks)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        p_multi, errs_pm, _ = record_manufactured_product(
            cls.actors["manufacturer"]["user_id"],
            {
                "product_name": f"Ashwa-Tulsi Wellness <script>alert('xss')</script> {cls.run_tag}",
                "formulation_type": "Powder",
                "facility_reference": "D20-GMP-LINE-1",
                "product_description": "Synthetic Day 20 multi-herb formula <img src=x onerror=alert(1)>.",
                "manufactured_at": (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
                "expiry_date": (now + timedelta(days=365)).date().isoformat(),
                "output_quantity": "14.500",
                "output_unit": "kg",
                "package_count": "29",
                "net_quantity_per_package": "0.500",
                "net_package_unit": "kg",
                "mfg_confirmed": "on",
            },
            ingredient_items=[
                {"batch_id": str(cls.batch_1["batch_id"]), "quantity": "10.000", "unit": "kg"},
                {"batch_id": str(cls.batch_2["batch_id"]), "quantity": "5.000", "unit": "kg"},
            ],
            photo_file=_jpeg_upload(f"d20_prod_multi_{cls.run_tag}.jpg", (120, 140, 60)),
        )
        assert p_multi and not errs_pm, errs_pm
        cls.prod_multi = cls._anchor_and_qr(p_multi, [cls.batch_1["batch_code"], cls.batch_2["batch_code"]])

        # Product 2: Single-herb verified product used for revocation/recalled/tamper scenarios
        p_single, errs_ps, _ = record_manufactured_product(
            cls.actors["manufacturer"]["user_id"],
            {
                "product_name": f"Single Herb Extract {cls.run_tag}",
                "formulation_type": "Capsule",
                "facility_reference": "D20-GMP-LINE-2",
                "product_description": "Synthetic single-herb formulation for revocation & tamper testing.",
                "manufactured_at": (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
                "expiry_date": (now + timedelta(days=365)).date().isoformat(),
                "output_quantity": "4.800",
                "output_unit": "kg",
                "package_count": "48",
                "net_quantity_per_package": "0.100",
                "net_package_unit": "kg",
                "mfg_confirmed": "on",
            },
            ingredient_items=[{"batch_id": str(cls.batch_1["batch_id"]), "quantity": "5.000", "unit": "kg"}],
            photo_file=_jpeg_upload(f"d20_prod_single_{cls.run_tag}.jpg", (100, 130, 50)),
        )
        assert p_single and not errs_ps, errs_ps
        cls.prod_single = cls._anchor_and_qr(p_single, [cls.batch_1["batch_code"]])

        # Build an incomplete-custody batch -> Product 3 (skip Farmer->Transporter anchor/custody via direct DB pending or unanchored steps)
        col_inc = register_herb_collection(
            collector_id=cls.actors["farmer_collector"]["user_id"],
            form_data={
                "herb_id": str(cls.herbs[0]["herb_id"]),
                "collection_type": "wild_harvested",
                "collection_date": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                "original_quantity": "15.000",
                "unit": "kg",
                "location_capture_method": "manual",
                "latitude": "11.5000000",
                "longitude": "76.5000000",
                "collection_region": "Unknown Himalayan Ridge Alpha",  # unmapped region text!
                "notes": "Incomplete timeline batch.",
                "confirm_accuracy": "on",
            },
        )
        inc_bid = int(col_inc["batch_id"])
        cls.created_batch_ids.append(inc_bid)
        if col_inc.get("photo_path"):
            cls.created_files.append(get_uploads_root() / col_inc["photo_path"])
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=col_inc["event_uuid"],
            fn_name="registerHerbBatch",
            args=(col_inc["batch_code"], col_inc["event_uuid"], cls.herbs[0]["herb_name"], sha256_hex_to_bytes32(col_inc["data_hash"])),
            signer_addr=cls.actors["farmer_collector"]["address"], private_key=cls.actors["farmer_collector"]["key"],
            signer_user_id=cls.actors["farmer_collector"]["user_id"],
        )
        with db_transaction() as (_c, cur):
            # Intentionally create a product referencing inc_bid without full custody/proc/qa anchors
            cur.execute("UPDATE herb_batches SET current_custodian_id = %s, batch_status = 'qa_passed', processed_quantity = 15.000, remaining_quantity = 10.000 WHERE batch_id = %s", (cls.actors["manufacturer"]["user_id"], inc_bid))
            cur.execute(
                """
                INSERT INTO products (product_code, product_name, formulation_type, manufacturer_id, batch_size, output_quantity, output_unit, batch_unit, manufacture_date, manufactured_at, expiry_date, product_status)
                VALUES (%s, %s, 'Powder', %s, 5.000, 5.000, 'kg', 'kg', %s, %s, %s, 'manufactured')
                """,
                (f"AT-PD-INC-{cls.run_tag}", f"Incomplete Lineage Item {cls.run_tag}", cls.actors["manufacturer"]["user_id"], now.date(), now.replace(tzinfo=None), (now + timedelta(days=180)).date()),
            )
            inc_pid = int(cur.lastrowid)
            cls.created_product_ids.append(inc_pid)
            cur.execute("INSERT INTO product_ingredients (product_id, batch_id, quantity_used, unit) VALUES (%s, %s, 5.000, 'kg')", (inc_pid, inc_bid))
        cls.qr_inc = generate_product_qr(product_code=f"AT-PD-INC-{cls.run_tag}", manufacturer_user_id=cls.actors["manufacturer"]["user_id"])

    @classmethod
    def _build_full_batch(
        cls,
        *,
        herb: dict,
        collection_type: str,
        region: str,
        lat: str,
        lng: str,
        qty: str,
        out_qty: str,
        days_ago: int,
        tag: str,
    ) -> dict:
        now = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=days_ago)
        col = register_herb_collection(
            collector_id=cls.actors["farmer_collector"]["user_id"],
            form_data={
                "herb_id": str(herb["herb_id"]),
                "collection_type": collection_type,
                "collection_date": now.strftime("%Y-%m-%dT%H:%M"),
                "original_quantity": qty,
                "unit": "kg",
                "location_capture_method": "gps",
                "location_accuracy_m": "12.50",
                "location_captured_at": now.strftime("%Y-%m-%dT%H:%M"),
                "confirm_gps_origin": "on",
                "latitude": lat,
                "longitude": lng,
                "collection_region": region,
                "notes": f"Synthetic Day 20 {tag} collection.",
                "confirm_accuracy": "on",
            },
            photo_file=_jpeg_upload(f"d20_col_{tag}_{cls.run_tag}.jpg", (30, 100, 50)),
        )
        bid = int(col["batch_id"])
        bcode = col["batch_code"]
        cls.created_batch_ids.append(bid)
        if col.get("photo_path"):
            cls.created_files.append(get_uploads_root() / col["photo_path"])

        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=col["event_uuid"],
            fn_name="registerHerbBatch",
            args=(bcode, col["event_uuid"], herb["herb_name"], sha256_hex_to_bytes32(col["data_hash"])),
            signer_addr=cls.actors["farmer_collector"]["address"], private_key=cls.actors["farmer_collector"]["key"],
            signer_user_id=cls.actors["farmer_collector"]["user_id"],
        )

        tr1, _, _ = initiate_custody_transfer(
            cls.actors["farmer_collector"]["user_id"], "farmer_collector",
            {"batch_id": str(bid), "to_user_id": str(cls.actors["transporter"]["user_id"]), "transport_vehicle": f"D20-T1-{tag}", "handover_region": "Coimbatore Regional Hub", "location_capture_method": "manual", "transferred_quantity": qty, "unit": "kg"},
        )
        tr1_acc, _, _ = accept_custody_transfer(tr1["transfer_id"], cls.actors["transporter"]["user_id"], "transporter")
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr1_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr1_acc["event_uuid"], cls.actors["transporter"]["address"], sha256_hex_to_bytes32(_event_hash(tr1_acc["event_uuid"])), "f2t"),
            signer_addr=cls.actors["farmer_collector"]["address"], private_key=cls.actors["farmer_collector"]["key"],
            signer_user_id=cls.actors["farmer_collector"]["user_id"],
        )

        tr2, _, _ = initiate_custody_transfer(
            cls.actors["transporter"]["user_id"], "transporter",
            {"batch_id": str(bid), "to_user_id": str(cls.actors["processor"]["user_id"]), "transport_vehicle": f"D20-T2-{tag}", "handover_region": "Erode Processing Gate", "location_capture_method": "manual", "transferred_quantity": qty, "unit": "kg"},
        )
        tr2_acc, _, _ = accept_custody_transfer(tr2["transfer_id"], cls.actors["processor"]["user_id"], "processor")
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr2_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr2_acc["event_uuid"], cls.actors["processor"]["address"], sha256_hex_to_bytes32(_event_hash(tr2_acc["event_uuid"])), "t2p"),
            signer_addr=cls.actors["transporter"]["address"], private_key=cls.actors["transporter"]["key"],
            signer_user_id=cls.actors["transporter"]["user_id"],
        )

        t_stage = datetime.now(timezone.utc).replace(microsecond=0)
        proc, ep, _ = record_botanical_processing(
            cls.actors["processor"]["user_id"],
            {
                "batch_id": str(bid),
                "process_type": "drying",
                "facility_location": "D20 Botanical Processing Unit",
                "started_at": (t_stage + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
                "processed_at": (t_stage + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M"),
                "input_quantity": qty,
                "output_quantity": out_qty,
                "unit": "kg",
                "processing_confirmed": "on",
            },
            photo_file=_jpeg_upload(f"d20_proc_{tag}_{cls.run_tag}.jpg", (80, 90, 40)),
        )
        assert proc and not ep, ep
        pr_row = fetch_one("SELECT photo_path FROM processing_records WHERE batch_id = %s", (bid,))
        if pr_row and pr_row.get("photo_path"):
            cls.created_files.append(get_uploads_root() / pr_row["photo_path"])
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=proc["event_uuid"],
            fn_name="recordProcessing",
            args=(bcode, proc["event_uuid"], "drying", sha256_hex_to_bytes32(_event_hash(proc["event_uuid"])), "drying"),
            signer_addr=cls.actors["processor"]["address"], private_key=cls.actors["processor"]["key"],
            signer_user_id=cls.actors["processor"]["user_id"],
        )

        qa, eq, _ = record_quality_inspection(
            cls.actors["quality_inspector"]["user_id"],
            {
                "batch_id": str(bid),
                "laboratory_name": f"D20 Ayush Analytical Lab ({tag})",
                "specification_reference": "API-PART-1-D20-SYNTH",
                "acceptance_criteria": "Moisture <= 12%, Metals <= 10 ppm (Synthetic)",
                "overall_status": "passed",
                "tested_at": (t_stage + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M"),
                "moisture_pct": "7.80",
                "ash_content_pct": "4.10",
                "heavy_metals_ppm": "0.250",
                "foreign_matter_pct": "0.10",
                "pesticide_residue_pass": "1",
                "microbial_pass": "1",
                "visual_adulteration_pass": "1",
                "remarks": "CONFIDENTIAL-LAB-INTERNAL-REMARK-D20",
                "qa_confirmed": "on",
            },
            cert_file=_pdf_upload(f"d20_coa_{tag}_{cls.run_tag}.pdf", f"D20-{tag}".encode()),
        )
        assert qa and not eq, eq
        qr_row = fetch_one("SELECT report_id, certificate_path FROM quality_reports WHERE batch_id = %s", (bid,))
        if qr_row and qr_row.get("certificate_path"):
            cls.created_files.append(get_uploads_root() / qr_row["certificate_path"])
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=qa["event_uuid"],
            fn_name="recordQualityInspection",
            args=(bcode, qa["event_uuid"], True, sha256_hex_to_bytes32(_event_hash(qa["event_uuid"])), "passed"),
            signer_addr=cls.actors["quality_inspector"]["address"], private_key=cls.actors["quality_inspector"]["key"],
            signer_user_id=cls.actors["quality_inspector"]["user_id"],
        )

        tr3, _, _ = initiate_custody_transfer(
            cls.actors["processor"]["user_id"], "processor",
            {"batch_id": str(bid), "to_user_id": str(cls.actors["manufacturer"]["user_id"]), "transport_vehicle": f"D20-T3-{tag}", "handover_region": "Madurai Formulation Dock", "location_capture_method": "manual", "transferred_quantity": out_qty, "unit": "kg"},
        )
        tr3_acc, _, _ = accept_custody_transfer(tr3["transfer_id"], cls.actors["manufacturer"]["user_id"], "manufacturer")
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr3_acc["event_uuid"],
            fn_name="recordCustodyTransfer",
            args=(bcode, tr3_acc["event_uuid"], cls.actors["manufacturer"]["address"], sha256_hex_to_bytes32(_event_hash(tr3_acc["event_uuid"])), "p2m"),
            signer_addr=cls.actors["processor"]["address"], private_key=cls.actors["processor"]["key"],
            signer_user_id=cls.actors["processor"]["user_id"],
        )
        return {"batch_id": bid, "batch_code": bcode, "qa_report_id": int(qr_row["report_id"]), "cert_path": qr_row.get("certificate_path")}

    @classmethod
    def _anchor_and_qr(cls, p: dict, source_codes: list[str]) -> dict:
        pid = int(p["product_id"])
        cls.created_product_ids.append(pid)
        prow = fetch_one("SELECT photo_path FROM products WHERE product_id = %s", (pid,))
        if prow and prow.get("photo_path"):
            cls.created_files.append(get_uploads_root() / prow["photo_path"])
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=p["event_uuid"],
            fn_name="registerProduct",
            args=(p["product_code"], p["event_uuid"], source_codes, sha256_hex_to_bytes32(_event_hash(p["event_uuid"]))),
            signer_addr=cls.actors["manufacturer"]["address"], private_key=cls.actors["manufacturer"]["key"],
            signer_user_id=cls.actors["manufacturer"]["user_id"],
        )
        qr_res = generate_product_qr(product_code=p["product_code"], manufacturer_user_id=cls.actors["manufacturer"]["user_id"])
        return {**p, **qr_res}

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            public_verify_rate_limiter.clear_all()
            with db_transaction() as (_c, cur):
                if cls.created_product_ids:
                    ph = ",".join(["%s"] * len(cls.created_product_ids))
                    for r in fetch_all(f"SELECT qr_image_path, qr_svg_path FROM qr_codes WHERE product_id IN ({ph})", tuple(cls.created_product_ids)):
                        for k in ("qr_image_path", "qr_svg_path"):
                            qp = resolve_safe_qr_path(r.get(k))
                            if qp:
                                cls.created_files.append(qp)
                    cur.execute(f"DELETE FROM qr_codes WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM product_ingredients WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                    cur.execute(f"DELETE FROM products WHERE product_id IN ({ph})", tuple(cls.created_product_ids))
                if cls.created_batch_ids:
                    ph = ",".join(["%s"] * len(cls.created_batch_ids))
                    cur.execute(f"DELETE bt FROM blockchain_transactions bt JOIN custody_transfers ct ON bt.entity_type = 'custody_transfer' AND bt.entity_id = ct.transfer_id WHERE ct.batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE bt FROM blockchain_transactions bt JOIN processing_records pr ON bt.entity_type = 'processing_record' AND bt.entity_id = pr.processing_id WHERE pr.batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE bt FROM blockchain_transactions bt JOIN quality_reports qr ON bt.entity_type = 'quality_report' AND bt.entity_id = qr.report_id WHERE qr.batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE entity_type = 'herb_batch' AND entity_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM quality_reports WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM processing_records WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM custody_transfers WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM collection_records WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                    cur.execute(f"DELETE FROM herb_batches WHERE batch_id IN ({ph})", tuple(cls.created_batch_ids))
                if cls.created_user_ids:
                    ph = ",".join(["%s"] * len(cls.created_user_ids))
                    cur.execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM users WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
            for fp in cls.created_files:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass
        finally:
            cls.app.config["ETH_RPC_URL"] = cls.orig_rpc_url
            cls.app.config["CONTRACT_ADDRESS"] = cls.orig_contract_addr
            cls.ephemeral_rpc.stop()
            cls.ctx.pop()
            cleanup_isolated_test_app(cls.app)

    def setUp(self) -> None:
        public_verify_rate_limiter.clear_all()

    # Tests 1, 2, 6, 7, 9, 10, 17, 18, 19, 20, 23: Full Multi-Ingredient Portal, Security & Privacy
    def test_01_multi_ingredient_portal_timeline_qa_privacy_xss_and_scans(self) -> None:
        anon = self.app.test_client()
        r_lookup = anon.get("/verify", follow_redirects=False)
        self.assertEqual(r_lookup.status_code, 200)

        tok = self.prod_multi["qr_token"]
        # Redirect via /verify?token=... must NOT pre-increment scan_count (check 23)
        r_redir = anon.get(f"/verify?token={tok}", follow_redirects=False)
        self.assertEqual(r_redir.status_code, 302)
        self.assertEqual(fetch_one("SELECT scan_count FROM qr_codes WHERE qr_token = %s", (tok,))["scan_count"], 0)

        # Single active QR GET resolution without login (tests 1, 2, 10)
        r = anon.get(f"/verify/qr/{tok}")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertEqual(fetch_one("SELECT scan_count FROM qr_codes WHERE qr_token = %s", (tok,))["scan_count"], 1)

        # Verified status & both herb batches cleanly rendered in separate panels (tests 6, 7, 10)
        self.assertIn("Blockchain Integrity Verified", html)
        self.assertIn("Blockchain Verified", html)
        self.assertNotIn("Not Recorded", html)
        self.assertIn(self.batch_1["batch_code"], html)
        self.assertIn(self.batch_2["batch_code"], html)
        self.assertIn("1. Herb Collection", html)
        self.assertIn("2. Geo-Tagged Origin Recording", html)
        self.assertIn("3. Farmer-to-Transporter Custody", html)
        self.assertIn("4. Transporter-to-Processor Custody", html)
        self.assertIn("5. Botanical Processing", html)
        self.assertIn("6. Laboratory Quality Inspection", html)
        self.assertIn("7. Manufacturer Custody", html)
        self.assertIn("8. Ayurvedic Formulation", html)
        self.assertIn("9. Blockchain Recording", html)
        self.assertIn("10. QR Label Generation", html)

        # Accurate QA status & evidence digest pass badge (test 9)
        self.assertIn("QA Verdict: Passed", html)
        self.assertIn("Supporting Certificate Digest Passed", html)
        self.assertIn("D20 Ayush Analytical Lab", html)

        # Strict Privacy: exact lat/lng, collector/inspector PII, internal remarks, and private certificate paths NEVER exposed (tests 17, 18, 19)
        for forbidden in (
            "11.8881234", "76.1114567", "11.0168123", "76.9558456",
            self.actors["farmer_collector"]["email"],
            self.actors["quality_inspector"]["email"],
            "CONFIDENTIAL-LAB-INTERNAL-REMARK-D20",
            self.batch_1["cert_path"] or "certificates/",
            "uploads/",
            ".pdf",
        ):
            self.assertNotIn(forbidden, html)

        # Wild-harvest district protection & centroid separation (test 19)
        self.assertIn("Protected Wild-Harvest Zone", html)
        self.assertIn("Erode Cultivation Valley", html)
        map_match = re.search(r'<script id="consumerMapRegionsJson" type="application/json">(.*?)</script>', html, re.S)
        self.assertIsNotNone(map_match)
        regions_json = json.loads(map_match.group(1))
        self.assertEqual(len(regions_json), 2)
        for item in regions_json:
            self.assertNotEqual(item["approx_lat"], 11.8881234)
            self.assertNotEqual(item["approx_lat"], 11.0168123)
        # Unresolved wild region never fabricates coordinates
        unresolved = sanitize_public_region("Secret Unmapped Hamlet 11.12345", "wild_harvested")
        self.assertFalse(unresolved["mappable"])
        self.assertIsNone(unresolved["approx_lat"])
        self.assertNotIn("11.12345", unresolved["display_region"])

        # Stored XSS escaped cleanly (test 20)
        self.assertNotIn("<script>alert('xss')</script>", html)
        self.assertIn("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)

        # Private certificate download remains strictly blocked for anonymous user (test 18)
        self.assertEqual(anon.get(f"/quality/reports/{self.batch_1['qa_report_id']}/certificate").status_code, 302)

    # Tests 3, 5, 8, 20 (reflected XSS), 21 (rate limit), 24 (recalled): Error, Missing, Incomplete & Throttled States
    def test_02_invalid_unknown_incomplete_xss_recalled_and_throttling(self) -> None:
        anon = self.app.test_client()

        # Reflected XSS / invalid token -> 404 safely escaped (tests 3, 20)
        r_bad = anon.get("/verify/qr/<script>alert(9)</script>")
        self.assertEqual(r_bad.status_code, 404)
        self.assertNotIn("<script>alert(9)</script>", r_bad.get_data(as_text=True))

        # Unknown token -> 404 (test 5)
        r_unk = anon.get("/verify/qr/ATQR-" + ("E" * 24))
        self.assertEqual(r_unk.status_code, 404)
        self.assertIn("QR Verification Token Not Found", r_unk.get_data(as_text=True))

        # Incomplete lineage product & unmapped origin region -> absent stages marked "Not Recorded", no false green verified badge (test 8, 16)
        r_inc = anon.get(f"/verify/qr/{self.qr_inc['qr_token']}")
        self.assertEqual(r_inc.status_code, 200)
        inc_html = r_inc.get_data(as_text=True)
        self.assertIn("Incomplete Traceability", inc_html)
        self.assertIn("Not Recorded", inc_html)
        self.assertNotIn("Blockchain Integrity Verified", inc_html)
        self.assertIn("Map centroid is unavailable or protected", inc_html)

        # Recalled product blocks active green status cleanly (test 24)
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE products SET product_status = 'recalled' WHERE product_id = %s", (self.prod_single["product_id"],))
        try:
            r_rec = anon.get(f"/verify/qr/{self.prod_single['qr_token']}")
            self.assertEqual(r_rec.status_code, 200)
            rec_html = r_rec.get_data(as_text=True)
            self.assertIn("Manufacturer Product Recall Active", rec_html)
            self.assertIn("Recalled Product", rec_html)
            self.assertNotIn("Active QR Verification Token", rec_html)
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE products SET product_status = 'manufactured' WHERE product_id = %s", (self.prod_single["product_id"],))

        # Public rate-limiting enforcement returns 429 (test 21)
        public_verify_rate_limiter.clear_all()
        orig_lim = self.app.config.get("PUBLIC_VERIFY_MAX_ATTEMPTS")
        self.app.config["PUBLIC_VERIFY_MAX_ATTEMPTS"] = 3
        try:
            for _ in range(3):
                self.assertIn(anon.get("/verify").status_code, (200, 404))
            self.assertEqual(anon.get("/verify").status_code, 429)
        finally:
            if orig_lim is None:
                self.app.config.pop("PUBLIC_VERIFY_MAX_ATTEMPTS", None)
            else:
                self.app.config["PUBLIC_VERIFY_MAX_ATTEMPTS"] = orig_lim
            public_verify_rate_limiter.clear_all()

    # Tests 4, 22, 23: Revoked QR HTTP 410, Preservation of History, and Replacement Non-Disclosure
    def test_03_revoked_qr_410_preserves_history_and_hides_replacement(self) -> None:
        anon = self.app.test_client()
        old_tok = self.prod_single["qr_token"]
        rot = revoke_product_qr(
            product_code=self.prod_single["product_code"],
            manufacturer_user_id=self.actors["manufacturer"]["user_id"],
            reason="Day 20 label damage replacement check",
            replace=True,
        )
        new_tok = rot["new_token"]
        self.assertNotEqual(old_tok, new_tok)

        scans_before = fetch_one("SELECT scan_count FROM qr_codes WHERE qr_token = %s", (old_tok,))["scan_count"]
        r_rev = anon.get(f"/verify/qr/{old_tok}")
        self.assertEqual(r_rev.status_code, 410)
        rev_html = r_rev.get_data(as_text=True)
        self.assertIn("Revoked QR Verification Label", rev_html)
        self.assertIn("Day 20 label damage replacement check", rev_html)
        self.assertNotIn(new_tok, rev_html)  # Never expose replacement token on revoked QR page!
        self.assertEqual(fetch_one("SELECT scan_count FROM qr_codes WHERE qr_token = %s", (old_tok,))["scan_count"], scans_before)

        # Replacement active QR works & preserves old revoked history in DB (test 22)
        self.assertEqual(anon.get(f"/verify/qr/{new_tok}").status_code, 200)
        self.assertEqual(fetch_one("SELECT COUNT(*) cnt FROM qr_codes WHERE product_id = %s", (self.prod_single["product_id"],))["cnt"], 2)

    # Tests 11, 12, 13, 14, 15, 16: Reconciliation, RPC Outage, Deployment Mismatch, Tamper, Evidence Mismatch & Partial Ingredient Block
    def test_04_reconciliation_unavailable_mismatch_tamper_evidence_and_no_false_verified(self) -> None:
        anon = self.app.test_client()
        tok_multi = self.prod_multi["qr_token"]

        # Test 12: Blockchain RPC unavailable
        class _DownW3:
            def is_connected(self):
                return False

        with patch("app.services.integrity_service.get_web3_client", return_value=_DownW3()):
            r_down = anon.get(f"/verify/qr/{tok_multi}")
            self.assertEqual(r_down.status_code, 200)
            down_html = r_down.get_data(as_text=True)
            self.assertIn("Blockchain Temporarily Unavailable", down_html)
            self.assertNotIn("Blockchain Integrity Verified", down_html)

        # Test 13: Deployment identity mismatch
        orig_addr = self.app.config["CONTRACT_ADDRESS"]
        self.app.config["CONTRACT_ADDRESS"] = "0x000000000000000000000000000000000000dEaD"
        try:
            r_dep = anon.get(f"/verify/qr/{tok_multi}")
            dep_html = r_dep.get_data(as_text=True)
            self.assertIn("Blockchain Deployment Mismatch", dep_html)
            self.assertNotIn("Blockchain Integrity Verified", dep_html)
        finally:
            self.app.config["CONTRACT_ADDRESS"] = orig_addr

        # Test 11: Historical reconciliation_required status
        pid_m = int(self.prod_multi["product_id"])
        orig_btx = fetch_one("SELECT tx_record_id, tx_status, contract_address, deployment_block_hash FROM blockchain_transactions WHERE entity_type = 'product' AND entity_id = %s", (pid_m,))
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE blockchain_transactions SET tx_status = 'reconciliation_required', deployment_block_hash = %s WHERE tx_record_id = %s", ("0x" + ("11" * 32), orig_btx["tx_record_id"]))
        try:
            r_rec = anon.get(f"/verify/qr/{tok_multi}")
            rec_html = r_rec.get_data(as_text=True)
            self.assertIn("Historical Anchor Recorded — Chain Reconciliation Required", rec_html)
            self.assertNotIn("Blockchain Integrity Verified", rec_html)
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE blockchain_transactions SET tx_status = %s, deployment_block_hash = %s WHERE tx_record_id = %s", (orig_btx["tx_status"], orig_btx["deployment_block_hash"], orig_btx["tx_record_id"]))

        # Test 14 & 16: Altering ONE ingredient's collection quantity catches data tamper & blocks overall green badge!
        orig_col = fetch_one("SELECT collection_quantity FROM collection_records WHERE batch_id = %s", (self.batch_2["batch_id"],))
        with db_transaction() as (_c, cur):
            cur.execute("UPDATE collection_records SET collection_quantity = 99.000 WHERE batch_id = %s", (self.batch_2["batch_id"],))
        try:
            r_tamp = anon.get(f"/verify/qr/{tok_multi}")
            tamp_html = r_tamp.get_data(as_text=True)
            self.assertIn("Data Integrity Mismatch", tamp_html)
            self.assertNotIn("Blockchain Integrity Verified", tamp_html)
        finally:
            with db_transaction() as (_c, cur):
                cur.execute("UPDATE collection_records SET collection_quantity = %s WHERE batch_id = %s", (orig_col["collection_quantity"], self.batch_2["batch_id"]))

        # Test 15 & 16: Modified supporting laboratory COA file detects evidence mismatch & blocks overall green badge!
        coa_file = resolve_safe_photo_path(self.batch_2["cert_path"])
        assert coa_file and coa_file.exists()
        orig_bytes = coa_file.read_bytes()
        coa_file.write_bytes(orig_bytes + b"%TAMPER")
        try:
            r_ev = anon.get(f"/verify/qr/{tok_multi}")
            ev_html = r_ev.get_data(as_text=True)
            self.assertIn("Missing or Modified Supporting Evidence", ev_html)
            self.assertIn("Certificate Integrity Mismatch Detected", ev_html)
            self.assertNotIn("Blockchain Integrity Verified", ev_html)
        finally:
            coa_file.write_bytes(orig_bytes)

        # Clean baseline restored -> green verified badge returns!
        r_ok = anon.get(f"/verify/qr/{tok_multi}")
        self.assertIn("Blockchain Integrity Verified", r_ok.get_data(as_text=True))

    # Test 25: Retained records & Primary 8545 isolation verification
    def test_05_retained_database_and_primary_node_preserved(self) -> None:
        self.assertEqual(
            fetch_all("SELECT batch_code, batch_status, remaining_quantity FROM herb_batches WHERE batch_code LIKE 'AT-HB-20261207-%' ORDER BY batch_code"),
            self.retained_batches_before,
        )
        self.assertEqual(
            fetch_all("SELECT tx_record_id, tx_status, data_hash FROM blockchain_transactions WHERE batch_code LIKE 'AT-HB-20261207-%' OR batch_code LIKE 'AT-PD-20261207-%' ORDER BY tx_record_id"),
            self.retained_btx_before,
        )
        if self.primary_contract is not None:
            self.assertEqual(list(self.primary_contract.functions.getTotalCounts().call()), self.primary_counts_before)
            self.assertEqual(int(self.primary_w3.eth.block_number), self.primary_block_before)
        self.assertEqual(
            int((fetch_one("SELECT COALESCE(MAX(deployment_id),0) mx FROM blockchain_deployments") or {})["mx"]),
            self.max_dep_before,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
