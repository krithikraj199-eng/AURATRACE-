"""Day 3 automated database schema, constraint, transaction, and Flask tests."""

from __future__ import annotations

import json
import socket
import subprocess
import time
import unittest
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app import create_app
from app.db import (
    DatabaseError,
    check_db_health,
    db_transaction,
    fetch_all,
    fetch_one,
    init_database_schema,
)
from app.models import (
    VALID_ROLES,
    add_product_ingredient,
    create_blockchain_transaction,
    create_collection_record,
    create_herb,
    create_herb_batch,
    create_product,
    create_user,
    get_batch_by_code,
    get_product_with_ingredients,
    get_user_by_email,
    log_audit_event,
    record_custody_transfer,
    record_processing,
    record_quality_report,
    register_qr_code,
    verify_user_password,
)

BASE_DIR = Path(__file__).resolve().parent.parent
TEST_PREFIX = "TEST_DAY3_"

EXPECTED_TABLES = {
    "users",
    "herbs",
    "herb_batches",
    "collection_records",
    "custody_transfers",
    "processing_records",
    "quality_reports",
    "products",
    "product_ingredients",
    "blockchain_transactions",
    "qr_codes",
    "audit_logs",
    "wallet_challenges",
    "blockchain_deployments",
    "wallet_governance_events",
    "integrity_verifications",
}


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


class Day3DatabaseTests(unittest.TestCase):
    """Verify AURA TRACE schema constraints, models, transactions, and health endpoints."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_app()
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        cls.run_tag = uuid.uuid4().hex[:8].upper()
        cls._cleanup_test_records()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._cleanup_test_records()
        cls.ctx.pop()

    @classmethod
    def _cleanup_test_records(cls) -> None:
        """Delete clearly marked TEST_DAY3_ rows in reverse foreign-key order."""
        with db_transaction(dictionary=False) as (_, cur):
            cur.execute("DELETE FROM audit_logs WHERE action LIKE %s", (f"{TEST_PREFIX}%",))
            cur.execute("DELETE FROM blockchain_transactions WHERE batch_code LIKE %s", (f"{TEST_PREFIX}%",))
            cur.execute(
                "DELETE qr FROM qr_codes qr "
                "JOIN products p ON p.product_id = qr.product_id "
                "WHERE p.product_code LIKE %s",
                (f"{TEST_PREFIX}%",),
            )
            cur.execute(
                "DELETE pi FROM product_ingredients pi "
                "JOIN products p ON p.product_id = pi.product_id "
                "WHERE p.product_code LIKE %s",
                (f"{TEST_PREFIX}%",),
            )
            cur.execute("DELETE FROM products WHERE product_code LIKE %s", (f"{TEST_PREFIX}%",))
            cur.execute(
                "DELETE qr FROM quality_reports qr "
                "JOIN herb_batches hb ON hb.batch_id = qr.batch_id "
                "WHERE hb.batch_code LIKE %s",
                (f"{TEST_PREFIX}%",),
            )
            cur.execute(
                "DELETE pr FROM processing_records pr "
                "JOIN herb_batches hb ON hb.batch_id = pr.batch_id "
                "WHERE hb.batch_code LIKE %s",
                (f"{TEST_PREFIX}%",),
            )
            cur.execute(
                "DELETE ct FROM custody_transfers ct "
                "JOIN herb_batches hb ON hb.batch_id = ct.batch_id "
                "WHERE hb.batch_code LIKE %s",
                (f"{TEST_PREFIX}%",),
            )
            cur.execute(
                "DELETE cr FROM collection_records cr "
                "JOIN herb_batches hb ON hb.batch_id = cr.batch_id "
                "WHERE hb.batch_code LIKE %s",
                (f"{TEST_PREFIX}%",),
            )
            cur.execute("DELETE FROM herb_batches WHERE batch_code LIKE %s", (f"{TEST_PREFIX}%",))
            cur.execute("DELETE FROM herbs WHERE botanical_name LIKE %s", (f"{TEST_PREFIX}%",))
            cur.execute("DELETE FROM users WHERE email LIKE %s", (f"{TEST_PREFIX.lower()}%",))

    def test_01_database_connection_and_all_tables_present(self) -> None:
        health = check_db_health()
        self.assertTrue(health["connected"])
        self.assertEqual(health["database"], "auratrace")
        self.assertEqual(health["port"], 3307)
        self.assertTrue(str(health["version"]).startswith("8.4"))

        rows = fetch_all("SHOW TABLES")
        actual = {list(r.values())[0] for r in rows}
        self.assertEqual(actual, EXPECTED_TABLES)

    def test_02_user_roles_and_password_hashing(self) -> None:
        created_ids = {}
        for role in VALID_ROLES:
            email = f"{TEST_PREFIX.lower()}{role}_{self.run_tag}@example.test"
            uid = create_user(
                full_name=f"{TEST_PREFIX}{role}",
                email=email,
                role=role,
                plain_password="TestUserPass!99",
                organization_name="AuraTrace Test Org",
            )
            created_ids[role] = uid
            stored = get_user_by_email(email)
            self.assertIsNotNone(stored)
            self.assertNotEqual(stored["password_hash"], "TestUserPass!99")
            self.assertTrue(verify_user_password(email, "TestUserPass!99"))
            self.assertFalse(verify_user_password(email, "WrongPass"))

        with self.assertRaises(ValueError):
            create_user("Bad Role", f"{TEST_PREFIX.lower()}bad@example.test", "consumer", "TestPass!99")

        # Raw SQL ENUM check must also reject invalid role
        with self.assertRaises(DatabaseError):
            with db_transaction() as (_, cur):
                cur.execute(
                    "INSERT INTO users (full_name, email, role, password_hash) VALUES (%s, %s, %s, %s)",
                    ("SQL Bad", f"{TEST_PREFIX.lower()}sqlbad@example.test", "consumer", "hash"),
                )

    def test_03_constraints_pk_fk_unique_and_invalid_quantities(self) -> None:
        farmer_email = f"{TEST_PREFIX.lower()}farmer_c_{self.run_tag}@example.test"
        farmer_id = create_user("Test Farmer", farmer_email, "farmer_collector", "Pass!12345")
        herb_id = create_herb(
            herb_name="Ashwagandha",
            botanical_name=f"{TEST_PREFIX}Withania somnifera {self.run_tag}",
            ayurvedic_part="Root",
        )
        batch_code = f"{TEST_PREFIX}BATCH_{self.run_tag}_1"
        batch_id = create_herb_batch(batch_code, herb_id, farmer_id, Decimal("50.000"))

        # Primary key uniqueness check
        with self.assertRaises(DatabaseError):
            with db_transaction() as (_, cur):
                cur.execute(
                    "INSERT INTO herbs (herb_id, herb_name, botanical_name, ayurvedic_part) VALUES (%s, %s, %s, %s)",
                    (herb_id, "DupPK", f"{TEST_PREFIX}DupPK_{self.run_tag}", "Leaf"),
                )

        # Foreign key rejection check
        with self.assertRaises(DatabaseError):
            create_herb_batch(f"{TEST_PREFIX}BADFK_{self.run_tag}", 999999999, farmer_id, Decimal("10.000"))

        # Unique batch_code check
        with self.assertRaises(DatabaseError):
            create_herb_batch(batch_code, herb_id, farmer_id, Decimal("25.000"))

        # Invalid quantity rejection (Python + SQL CHECK constraint)
        with self.assertRaises(ValueError):
            create_herb_batch(f"{TEST_PREFIX}ZERO_{self.run_tag}", herb_id, farmer_id, Decimal("0.000"))
        with self.assertRaises(DatabaseError):
            with db_transaction() as (_, cur):
                cur.execute(
                    """
                    INSERT INTO herb_batches (
                        batch_code, herb_id, collector_id, current_custodian_id,
                        original_quantity, processed_quantity, remaining_quantity
                    )
                    VALUES (%s, %s, %s, %s, %s, 0, %s)
                    """,
                    (f"{TEST_PREFIX}NEG_{self.run_tag}", herb_id, farmer_id, farmer_id, Decimal("-5.000"), Decimal("-5.000")),
                )

        # Geo-tagged GPS vs manual collection record
        col_id = create_collection_record(
            batch_id=batch_id,
            collector_id=farmer_id,
            collection_type="wild_harvested",
            collection_date=datetime.now(),
            collection_quantity=Decimal("50.000"),
            latitude=Decimal("11.0168445"),
            longitude=Decimal("76.9558321"),
            location_accuracy_m=Decimal("4.50"),
            location_capture_method="gps",
            collection_region="Western Ghats, Tamil Nadu",
            photo_path="uploads/sample_ashwagandha.jpg",
        )
        self.assertGreater(col_id, 0)

    def test_04_supply_chain_multi_batch_product_and_repeatable_init(self) -> None:
        farmer_id = create_user("Farmer M", f"{TEST_PREFIX.lower()}fm_{self.run_tag}@example.test", "farmer_collector", "Pass!123")
        trans_id = create_user("Transporter M", f"{TEST_PREFIX.lower()}tr_{self.run_tag}@example.test", "transporter", "Pass!123")
        proc_id = create_user("Processor M", f"{TEST_PREFIX.lower()}pr_{self.run_tag}@example.test", "processor", "Pass!123")
        qa_id = create_user("Inspector M", f"{TEST_PREFIX.lower()}qa_{self.run_tag}@example.test", "quality_inspector", "Pass!123")
        mfg_id = create_user("Manufacturer M", f"{TEST_PREFIX.lower()}mf_{self.run_tag}@example.test", "manufacturer", "Pass!123")

        herb_a = create_herb("Tulsi", f"{TEST_PREFIX}Ocimum tenuiflorum {self.run_tag}", "Leaf")
        herb_b = create_herb("Brahmi", f"{TEST_PREFIX}Bacopa monnieri {self.run_tag}", "Whole Plant")

        batch_a = create_herb_batch(f"{TEST_PREFIX}B_A_{self.run_tag}", herb_a, farmer_id, Decimal("100.000"))
        batch_b = create_herb_batch(f"{TEST_PREFIX}B_B_{self.run_tag}", herb_b, farmer_id, Decimal("80.000"))

        record_custody_transfer(
            batch_id=batch_a,
            from_user_id=farmer_id,
            to_user_id=trans_id,
            transfer_stage="collection_to_transport",
            transferred_quantity=Decimal("100.000"),
            dispatch_time=datetime.now(),
            transfer_status="received",
        )
        record_processing(
            batch_id=batch_a,
            processor_id=proc_id,
            process_type="drying",
            input_quantity=Decimal("100.000"),
            output_quantity=Decimal("60.000"),
            facility_location="Coimbatore Herbal Processing Unit",
            processed_at=datetime.now(),
            moisture_after_pct=Decimal("8.25"),
        )
        record_quality_report(
            batch_id=batch_a,
            inspector_id=qa_id,
            report_code=f"{TEST_PREFIX}QA_{self.run_tag}",
            tested_at=datetime.now(),
            overall_status="passed",
            moisture_pct=Decimal("8.25"),
            heavy_metals_ppm=Decimal("0.450"),
        )

        product_code = f"{TEST_PREFIX}PROD_{self.run_tag}"
        product_id = create_product(
            product_code=product_code,
            product_name="Immuno Ayurvedic Churna",
            formulation_type="Churna",
            manufacturer_id=mfg_id,
            batch_size=Decimal("500.000"),
            manufacture_date=date.today(),
            expiry_date=date.today() + timedelta(days=365),
        )
        add_product_ingredient(product_id, batch_a, Decimal("30.000"), percentage_share=Decimal("60.00"))
        add_product_ingredient(product_id, batch_b, Decimal("20.000"), percentage_share=Decimal("40.00"))

        product_full = get_product_with_ingredients(product_id)
        self.assertIsNotNone(product_full)
        self.assertEqual(len(product_full["ingredients"]), 2)

        updated_a = get_batch_by_code(f"{TEST_PREFIX}B_A_{self.run_tag}")
        self.assertEqual(updated_a["original_quantity"], Decimal("100.000"))
        self.assertEqual(updated_a["processed_quantity"], Decimal("60.000"))
        self.assertEqual(updated_a["remaining_quantity"], Decimal("70.000"))

        qr_id = register_qr_code(
            product_id=product_id,
            qr_token=f"{TEST_PREFIX}QR_{self.run_tag}",
            verification_url=f"http://127.0.0.1:5000/verify/{TEST_PREFIX}QR_{self.run_tag}",
            qr_image_path=f"static/qrcodes/{TEST_PREFIX}QR_{self.run_tag}.png",
        )
        self.assertGreater(qr_id, 0)

        btx_id = create_blockchain_transaction(
            entity_type="product",
            entity_id=product_id,
            event_type="PRODUCT_REGISTERED",
            data_hash="a" * 64,
            batch_code=f"{TEST_PREFIX}B_A_{self.run_tag}",
            tx_status="pending",
        )
        self.assertGreater(btx_id, 0)
        log_audit_event(action=f"{TEST_PREFIX}PRODUCT_CREATED", entity_type="product", entity_id=product_id)

        # Repeatable schema initialization must NOT destroy existing rows
        tables = init_database_schema()
        self.assertEqual(set(tables), EXPECTED_TABLES)
        still_there = get_product_with_ingredients(product_id)
        self.assertIsNotNone(still_there)
        self.assertEqual(len(still_there["ingredients"]), 2)

    def test_05_transaction_rollback(self) -> None:
        rollback_botanical = f"{TEST_PREFIX}RollbackHerb_{self.run_tag}"
        with self.assertRaises(RuntimeError):
            with db_transaction() as (_, cur):
                cur.execute(
                    "INSERT INTO herbs (herb_name, botanical_name, ayurvedic_part) VALUES (%s, %s, %s)",
                    ("RollbackTest", rollback_botanical, "Root"),
                )
                raise RuntimeError("Simulated mid-transaction failure")

        row = fetch_one("SELECT * FROM herbs WHERE botanical_name = %s", (rollback_botanical,))
        self.assertIsNone(row)

    def test_06_flask_homepage_and_health_http_200(self) -> None:
        client = self.app.test_client()
        root_resp = client.get("/")
        self.assertEqual(root_resp.status_code, 200)

        hardhat_proc = None
        try:
            if not _port_open("127.0.0.1", 8545):
                hardhat_proc = subprocess.Popen(
                    ["cmd.exe", "/c", "npx hardhat node --port 8545"],
                    cwd=str(BASE_DIR / "blockchain"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                for _ in range(30):
                    if _port_open("127.0.0.1", 8545):
                        break
                    time.sleep(0.5)

            health_resp = client.get("/health")
            self.assertEqual(health_resp.status_code, 200)
            payload = health_resp.get_json()
            self.assertEqual(payload["status"], "ok")
            self.assertTrue(payload["mysql"]["connected"])
            self.assertTrue(payload["blockchain"]["connected"])
        finally:
            if hardhat_proc is not None and hardhat_proc.poll() is None:
                subprocess.run(
                    ["taskkill", "/PID", str(hardhat_proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                hardhat_proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
