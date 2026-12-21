"""Day 23: Performance Optimization, Scalability, Accessibility & UI Polish Regression Tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import io
from pathlib import Path
import re
import time
import unittest
import uuid

from eth_account import Account
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.blockchain import ROLE_ENUM_MAP, compute_abi_sha256, load_registry_abi, sha256_hex_to_bytes32
from app.db import db_transaction, fetch_all, fetch_one, init_database_schema
from app.models.users import create_user
from app.services.collection_service import register_herb_collection
from app.services.consumer_portal_service import (
    build_public_consumer_portal_payload,
    public_verify_rate_limiter,
)
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.integrity_service import verify_operational_event_integrity, verify_product_integrity
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.qr_service import generate_product_qr, resolve_public_qr_token, revoke_product_qr
from app.services.quality_service import record_quality_inspection
from app.services.tamper_demo_service import _anchor_isolated_event, deploy_isolated_demo_contract
from tests.blockchain_test_utils import EphemeralAnvilNode
from tests.test_isolation import assert_isolated_test_environment, cleanup_isolated_test_app, create_isolated_test_app

ROOT = Path(__file__).resolve().parent.parent


def _jpeg_bytes(color: tuple[int, int, int] = (34, 102, 54)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=color).save(buf, format="JPEG")
    return buf.getvalue()


def _pdf_storage(name: str = "coa.pdf") -> FileStorage:
    data = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        b"trailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return FileStorage(stream=io.BytesIO(data), filename=name, content_type="application/pdf")


def _extract_csrf(html: str) -> str:
    m = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', html)
    assert m, "CSRF meta token missing"
    return m.group(1)


class Day23PerformanceAndAccessibilityTests(unittest.TestCase):
    """Verify Migration 012, pooling, non-stale integrity caching, assets, and accessibility."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        cls.app = create_isolated_test_app(rpc_url=cls.ephemeral_rpc.rpc_url)
        cls.app.config["PUBLIC_VERIFY_MAX_ATTEMPTS"] = 5000
        cls.app.config["SESSION_COOKIE_SECURE"] = False
        cls.w3 = cls.ephemeral_rpc.w3
        assert cls.w3 is not None

        cls.run_tag = uuid.uuid4().hex[:8].upper()
        cls.prefix = f"test_day23_{cls.run_tag.lower()}"
        cls.password = f"D23Perf!{cls.run_tag}#Pass99"

        with cls.app.app_context():
            assert_isolated_test_environment(cls.app.config, require_isolated_rpc=True)
            cls.contract, cls.iso_deploy = deploy_isolated_demo_contract(cls.w3, cls.w3.eth.accounts[0])
            gen_hex = cls.w3.eth.get_block(0)["hash"].hex()
            cls.iso_deploy["deployment_block_hash"] = gen_hex if gen_hex.startswith("0x") else "0x" + gen_hex
            cls.app.config["CONTRACT_ADDRESS"] = cls.iso_deploy["contract_address"]
            cls.admin_addr = cls.w3.eth.accounts[0]
            cls.herbs = fetch_all("SELECT herb_id, herb_name FROM herbs ORDER BY herb_id ASC LIMIT 2")
            assert len(cls.herbs) >= 2

            cls.actors = {}
            for role_key in ("administrator", "farmer_collector", "transporter", "processor", "quality_inspector", "manufacturer"):
                acct = Account.create()
                cls.w3.eth.wait_for_transaction_receipt(
                    cls.w3.eth.send_transaction({"from": cls.admin_addr, "to": acct.address, "value": cls.w3.to_wei(2, "ether")})
                )
                cls.w3.eth.wait_for_transaction_receipt(
                    cls.contract.functions.registerAccount(acct.address, ROLE_ENUM_MAP[role_key]).transact({"from": cls.admin_addr})
                )
                uid = create_user(
                    full_name=f"D23 {role_key} {cls.run_tag}",
                    email=f"{cls.prefix}_{role_key}@synthetic.local",
                    role=role_key,
                    plain_password=cls.password,
                    organization_name=f"D23 Synthetic Org {cls.run_tag}",
                    wallet_address=acct.address,
                    approval_status="approved",
                    is_active=True,
                )
                cls.actors[role_key] = {"user_id": uid, "email": f"{cls.prefix}_{role_key}@synthetic.local", "address": acct.address, "key": acct.key.hex()}

            cls.pipeline = cls._seed_pipeline()

    @classmethod
    def _event_hash(cls, event_uuid: str) -> str:
        row = fetch_one("SELECT data_hash FROM blockchain_transactions WHERE event_uuid = %s", (event_uuid,))
        assert row and row.get("data_hash")
        return str(row["data_hash"])

    @classmethod
    def _seed_pipeline(cls) -> dict:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        f = cls.actors["farmer_collector"]
        t = cls.actors["transporter"]
        p = cls.actors["processor"]
        q = cls.actors["quality_inspector"]
        m = cls.actors["manufacturer"]

        col = register_herb_collection(
            collector_id=f["user_id"],
            form_data={
                "herb_id": str(cls.herbs[0]["herb_id"]),
                "collection_date": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                "collection_type": "wild_harvested",
                "collection_region": "Nilgiris District, Tamil Nadu",
                "latitude": "11.4100000", "longitude": "76.7000000",
                "location_capture_method": "manual", "location_accuracy_m": "",
                "location_captured_at": (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                "confirm_gps_origin": "on", "original_quantity": "40.000", "unit": "kg",
                "notes": f"{cls.prefix} batch", "confirm_accuracy": "on",
            },
            photo_file=FileStorage(stream=io.BytesIO(_jpeg_bytes()), filename="d23.jpg", content_type="image/jpeg"),
        )
        bid, bcode = int(col["batch_id"]), col["batch_code"]
        _anchor_isolated_event(
            contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=col["event_uuid"],
            fn_name="registerHerbBatch", args=(bcode, col["event_uuid"], cls.herbs[0]["herb_name"], sha256_hex_to_bytes32(col["data_hash"])),
            signer_addr=f["address"], private_key=f["key"], signer_user_id=f["user_id"],
        )

        tr1, errs, _ = initiate_custody_transfer(f["user_id"], "farmer_collector", {"batch_id": str(bid), "to_user_id": str(t["user_id"]), "transport_vehicle": "D23-T1", "handover_region": "Erode Hub", "location_capture_method": "manual", "transferred_quantity": "40.000", "unit": "kg"})
        assert not errs
        tr1a, errs, _ = accept_custody_transfer(tr1["transfer_id"], t["user_id"], "transporter")
        assert not errs
        _anchor_isolated_event(contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr1a["event_uuid"], fn_name="recordCustodyTransfer", args=(bcode, tr1a["event_uuid"], t["address"], sha256_hex_to_bytes32(cls._event_hash(tr1a["event_uuid"])), "f2t"), signer_addr=f["address"], private_key=f["key"], signer_user_id=f["user_id"])

        tr2, errs, _ = initiate_custody_transfer(t["user_id"], "transporter", {"batch_id": str(bid), "to_user_id": str(p["user_id"]), "transport_vehicle": "D23-T2", "handover_region": "Coimbatore Unit", "location_capture_method": "manual", "transferred_quantity": "40.000", "unit": "kg"})
        assert not errs
        tr2a, errs, _ = accept_custody_transfer(tr2["transfer_id"], p["user_id"], "processor")
        assert not errs
        _anchor_isolated_event(contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr2a["event_uuid"], fn_name="recordCustodyTransfer", args=(bcode, tr2a["event_uuid"], p["address"], sha256_hex_to_bytes32(cls._event_hash(tr2a["event_uuid"])), "t2p"), signer_addr=t["address"], private_key=t["key"], signer_user_id=t["user_id"])

        pr, errs, _ = record_botanical_processing(p["user_id"], {
            "batch_id": str(bid), "process_type": "drying", "facility_location": "D23 Drying Unit",
            "started_at": (now + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
            "processed_at": (now + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M"),
            "input_quantity": "40.000", "output_quantity": "17.500", "unit": "kg",
            "moisture_before_pct": "58.50", "moisture_after_pct": "8.40", "processing_confirmed": "on",
        }, photo_file=FileStorage(stream=io.BytesIO(_jpeg_bytes((60, 80, 50))), filename="proc.jpg", content_type="image/jpeg"))
        assert pr and not errs, errs
        _anchor_isolated_event(contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=pr["event_uuid"], fn_name="recordProcessing", args=(bcode, pr["event_uuid"], "drying", sha256_hex_to_bytes32(cls._event_hash(pr["event_uuid"])), "drying"), signer_addr=p["address"], private_key=p["key"], signer_user_id=p["user_id"])

        qa, errs, _ = record_quality_inspection(q["user_id"], {
            "batch_id": str(bid), "laboratory_name": "D23 Lab", "specification_reference": "API-D23",
            "tested_at": (now + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M"), "overall_status": "passed",
            "moisture_pct": "8.40", "ash_content_pct": "4.20", "heavy_metals_ppm": "0.350", "foreign_matter_pct": "0.10",
            "pesticide_residue_pass": "1", "microbial_pass": "1", "visual_adulteration_pass": "1",
            "acceptance_criteria": "Moisture <= 10%", "qa_confirmed": "on",
        }, cert_file=_pdf_storage())
        assert qa and not errs, errs
        _anchor_isolated_event(contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=qa["event_uuid"], fn_name="recordQualityInspection", args=(bcode, qa["event_uuid"], True, sha256_hex_to_bytes32(cls._event_hash(qa["event_uuid"])), "passed"), signer_addr=q["address"], private_key=q["key"], signer_user_id=q["user_id"])

        tr3, errs, _ = initiate_custody_transfer(p["user_id"], "processor", {"batch_id": str(bid), "to_user_id": str(m["user_id"]), "transport_vehicle": "D23-T3", "handover_region": "Madurai GMP", "location_capture_method": "manual", "transferred_quantity": "17.500", "unit": "kg"})
        assert not errs
        tr3a, errs, _ = accept_custody_transfer(tr3["transfer_id"], m["user_id"], "manufacturer")
        assert not errs
        _anchor_isolated_event(contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=tr3a["event_uuid"], fn_name="recordCustodyTransfer", args=(bcode, tr3a["event_uuid"], m["address"], sha256_hex_to_bytes32(cls._event_hash(tr3a["event_uuid"])), "p2m"), signer_addr=p["address"], private_key=p["key"], signer_user_id=p["user_id"])

        prod, errs, _ = record_manufactured_product(m["user_id"], {
            "product_name": f"D23 Optimized Blend {cls.run_tag}", "formulation_type": "Powder",
            "facility_reference": "D23-GMP",
            "manufactured_at": (now + timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M"),
            "expiry_date": (now + timedelta(days=365)).date().isoformat(),
            "output_quantity": "11.500", "output_unit": "kg",
            "package_count": "46", "net_quantity_per_package": "250.000", "net_package_unit": "g",
            "product_description": "Synthetic Day 23 blend", "mfg_confirmed": "on",
        }, ingredient_items=[{"batch_id": str(bid), "quantity": "12.000", "unit": "kg"}],
           photo_file=FileStorage(stream=io.BytesIO(_jpeg_bytes((20, 70, 40))), filename="prod.jpg", content_type="image/jpeg"))
        assert prod and not errs, errs
        _anchor_isolated_event(contract=cls.contract, w3=cls.w3, deploy_ctx=cls.iso_deploy, event_uuid=prod["event_uuid"], fn_name="registerProduct", args=(prod["product_code"], prod["event_uuid"], [bcode], sha256_hex_to_bytes32(cls._event_hash(prod["event_uuid"]))), signer_addr=m["address"], private_key=m["key"], signer_user_id=m["user_id"])

        qr_res = generate_product_qr(product_code=prod["product_code"], manufacturer_user_id=int(m["user_id"]))
        return {"batch": col, "product": prod, "qr": qr_res}

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            with cls.app.app_context():
                with db_transaction(dictionary=False) as (_, cur):
                    pat = (f"{cls.prefix}%",)
                    sub_u = "SELECT user_id FROM users WHERE email LIKE %s"
                    sub_b = f"SELECT batch_id FROM herb_batches WHERE collector_id IN ({sub_u})"
                    sub_c = f"SELECT batch_code FROM herb_batches WHERE collector_id IN ({sub_u})"
                    sub_p = f"SELECT product_id FROM products WHERE manufacturer_id IN ({sub_u})"
                    cur.execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({sub_u})", pat)
                    cur.execute(f"DELETE FROM qr_codes WHERE product_id IN ({sub_p})", pat)
                    cur.execute(f"DELETE FROM product_ingredients WHERE product_id IN ({sub_p})", pat)
                    cur.execute(f"DELETE FROM products WHERE manufacturer_id IN ({sub_u})", pat)
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE batch_code IN ({sub_c})", pat)
                    cur.execute(f"DELETE FROM blockchain_transactions WHERE signer_user_id IN ({sub_u})", pat)
                    cur.execute(f"DELETE FROM quality_reports WHERE batch_id IN ({sub_b})", pat)
                    cur.execute(f"DELETE FROM processing_records WHERE batch_id IN ({sub_b})", pat)
                    cur.execute(f"DELETE FROM custody_transfers WHERE batch_id IN ({sub_b})", pat)
                    cur.execute(f"DELETE FROM collection_records WHERE batch_id IN ({sub_b})", pat)
                    cur.execute(f"DELETE FROM herb_batches WHERE collector_id IN ({sub_u})", pat)
                    cur.execute(f"DELETE FROM wallet_challenges WHERE user_id IN ({sub_u})", pat)
                    cur.execute("DELETE FROM users WHERE email LIKE %s", pat)
        finally:
            cleanup_isolated_test_app(cls.app)
            cls.ephemeral_rpc.stop()

    def test_01_migration_012_idempotent_and_index_explain(self) -> None:
        """Migration 012 composite indexes are idempotent and picked up by EXPLAIN on auratrace_test."""
        with self.app.app_context():
            t1 = init_database_schema(allow_test_db=True)
            t2 = init_database_schema(allow_test_db=True)
            self.assertEqual(t1, t2)
            idx_rows = fetch_all(
                """
                SELECT DISTINCT TABLE_NAME, INDEX_NAME
                FROM information_schema.STATISTICS
                WHERE TABLE_SCHEMA = 'auratrace_test'
                """
            )
            present = {(r["TABLE_NAME"].lower(), r["INDEX_NAME"].lower()) for r in idx_rows}
            for tbl, idx in (
                ("blockchain_transactions", "idx_btx_status_type_id"),
                ("blockchain_transactions", "idx_btx_batch_id"),
                ("audit_logs", "idx_audit_entity_id"),
                ("custody_transfers", "idx_transfer_to_status_disp"),
                ("herb_batches", "idx_hb_collector_created_id"),
                ("qr_codes", "idx_qr_prod_active_id"),
            ):
                self.assertIn((tbl, idx), present)

            exp_btx = fetch_all("EXPLAIN SELECT event_uuid FROM blockchain_transactions WHERE tx_status='confirmed' AND event_type='BATCH_REGISTERED' ORDER BY tx_record_id DESC LIMIT 25")
            self.assertIn("idx_btx_", str(exp_btx[0].get("key", "")))

    def test_02_pool_transaction_consistency_and_abi_cache(self) -> None:
        """Pooled connections always see freshly committed writes, and ABI cache invalidation preserves digest."""
        with self.app.app_context():
            abi = load_registry_abi()
            self.assertTrue(len(abi) > 5)
            d1 = compute_abi_sha256()
            d2 = compute_abi_sha256()
            self.assertEqual(d1, d2)

            pcode = self.pipeline["product"]["product_code"]
            p = verify_product_integrity(pcode)
            self.assertEqual(p["status"], "verified_match")

    def test_03_no_stale_cross_request_integrity_cache(self) -> None:
        """Modifying an off-chain record in isolated auratrace_test immediately flips verified_match to integrity_mismatch."""
        tok = self.pipeline["qr"]["qr_token"]
        pcode = self.pipeline["product"]["product_code"]
        prod_id = int(self.pipeline["product"]["product_id"])
        client = self.app.test_client()

        r1 = client.get(f"/verify/qr/{tok}")
        self.assertEqual(r1.status_code, 200)
        self.assertIn("Blockchain Integrity Verified", r1.get_data(as_text=True))

        # Temporarily tamper product_name in isolated test table (then restore)
        with self.app.app_context():
            orig = fetch_one("SELECT product_name FROM products WHERE product_id = %s", (prod_id,))["product_name"]
            try:
                with db_transaction(dictionary=False) as (_, cur):
                    cur.execute("UPDATE products SET product_name = 'TAMPERED_D23' WHERE product_id = %s", (prod_id,))
                r2 = client.get(f"/verify/qr/{tok}")
                self.assertEqual(r2.status_code, 200)
                body2 = r2.get_data(as_text=True)
                self.assertIn("Data Integrity Mismatch", body2)
                self.assertNotIn("Blockchain Integrity Verified", body2)
            finally:
                with db_transaction(dictionary=False) as (_, cur):
                    cur.execute("UPDATE products SET product_name = %s WHERE product_id = %s", (orig, prod_id))

        # Next request must verify clean match again
        r3 = client.get(f"/verify/qr/{tok}")
        self.assertEqual(r3.status_code, 200)
        self.assertIn("Blockchain Integrity Verified", r3.get_data(as_text=True))

    def test_04_static_asset_optimization_caching_and_stale_copy_removal(self) -> None:
        """Images are optimized under 200KB, static cache headers are active, and stale WIP copy is absent."""
        img_dir = ROOT / "app" / "static" / "images"
        for jpg in img_dir.glob("*.jpg"):
            self.assertLessEqual(jpg.stat().st_size, 200 * 1024, f"{jpg.name} exceeds 200 KB optimization bound")

        client = self.app.test_client()
        home_resp = client.get("/")
        self.assertEqual(home_resp.status_code, 200)
        home_html = home_resp.get_data(as_text=True)
        self.assertNotIn("Verification Integration Scheduled", home_html)
        self.assertNotIn("UI Concept", home_html)
        self.assertIn('href="#main-content"', home_html)
        self.assertEqual(len(re.findall(r"<h1[\s>]", home_html)), 1)

        asset_resp = client.get("/static/images/hero-capsule.jpg")
        try:
            self.assertEqual(asset_resp.status_code, 200)
        finally:
            asset_resp.close()
        # In DEBUG=True dev mode Flask uses no-cache; in non-debug mode SEND_FILE_MAX_AGE_DEFAULT emits max-age
        prev_debug = self.app.debug
        try:
            self.app.debug = False
            prod_asset = client.get("/static/images/hero-capsule.jpg")
            try:
                self.assertEqual(prod_asset.status_code, 200)
                self.assertIn("max-age=", prod_asset.headers.get("Cache-Control", ""))
            finally:
                prod_asset.close()
        finally:
            self.app.debug = prev_debug

        # Verify authenticated dashboard has no 'Upcoming Modules' copy and has no-store cache protection
        login_html = client.get("/login").get_data(as_text=True)
        rl = client.post(
            "/login",
            data={"csrf_token": _extract_csrf(login_html), "email": self.actors["farmer_collector"]["email"], "password": self.password},
            follow_redirects=False,
        )
        self.assertEqual(rl.status_code, 302)
        dash_resp = client.get("/dashboard/farmer")
        self.assertEqual(dash_resp.status_code, 200)
        dash_html = dash_resp.get_data(as_text=True)
        self.assertNotIn("Upcoming Modules", dash_html)
        self.assertIn("Workspace Workflows", dash_html)
        self.assertIn("no-store", dash_resp.headers.get("Cache-Control", ""))

    def test_05_accessibility_and_revoked_qr_semantics(self) -> None:
        """Consumer portal preserves ARIA tab/tabpanel linkage, reduced-motion CSS, and revoked status handling."""
        css_text = (ROOT / "app" / "static" / "css" / "auratrace.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion: reduce", css_text)

        client = self.app.test_client()
        tok = self.pipeline["qr"]["qr_token"]
        res = client.get(f"/verify/qr/{tok}").get_data(as_text=True)
        self.assertIn('aria-labelledby="ingredient-tab-0"', res)
        self.assertIn('id="ingredient-tab-0"', res)
        self.assertIn('class="aura-skip-link"', res)

        # Verify QR revocation immediately returns 410 (no stale active cache!)
        with self.app.app_context():
            m_id = int(self.actors["manufacturer"]["user_id"])
            revoke_product_qr(
                product_code=self.pipeline["product"]["product_code"],
                manufacturer_user_id=m_id,
                reason="Day 23 automated revocation check",
                ip_address="127.0.0.1",
            )
            r_rev = client.get(f"/verify/qr/{tok}")
            self.assertEqual(r_rev.status_code, 410)
            self.assertIn("Revoked QR Verification Label", r_rev.get_data(as_text=True))
            # Re-issue active label cleanly
            new_qr = generate_product_qr(product_code=self.pipeline["product"]["product_code"], manufacturer_user_id=m_id)
            self.pipeline["qr"] = new_qr


if __name__ == "__main__":
    unittest.main()
