"""Day 17 comprehensive integrity verification tests covering all 48+ verification scenarios."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
import json
import unittest
import uuid
from unittest.mock import patch

from eth_account import Account
from eth_account.messages import encode_defunct
from PIL import Image
from web3 import Web3
from werkzeug.datastructures import FileStorage

from app import create_app
from app.auth.rate_limit import login_rate_limiter
from app.blockchain import FALLBACK_ARTIFACT_PATH, get_web3_client, sha256_hex_to_bytes32
from app.db import db_transaction, execute_statement, fetch_all, fetch_one, init_database_schema
from app.models import create_user
from app.services.blockchain_service import prepare_blockchain_event_tx, submit_or_confirm_blockchain_event
from app.services.catalog_service import seed_botanical_catalog
from app.services.collection_service import register_herb_collection
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.hashing import (
    COLLECTION_SCHEMA_VERSION_V1_0,
    QUALITY_SCHEMA_VERSION,
    hash_collection_event,
    hash_quality_event,
)
from app.services.integrity_service import (
    verify_evidence_integrity,
    verify_herb_batch_integrity,
    verify_operational_event_integrity,
    verify_product_integrity,
)
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.upload_security import UPLOADS_ROOT, resolve_safe_photo_path
from app.services.wallet_service import (
    WalletGovernanceError,
    create_wallet_challenge,
    prepare_role_governance_tx,
    submit_or_confirm_governance_tx,
    verify_wallet_challenge,
)

TEST_PREFIX = "test_day17_"
TEST_PASS = "Day17!IntegrityStrong2026"


def _make_jpeg(color: tuple[int, int, int] = (24, 96, 52)) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _make_pdf(label: str = "DAY17 TEST COA") -> bytes:
    return (
        "%PDF-1.4\n"
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        f"3 0 obj\n<< /Type /Page /Parent 2 0 R /Title ({label}) >>\nendobj\n"
        "%%EOF\n"
    ).encode("ascii")


def _sign_tx(acct, unsigned_tx: dict, *, to_override: str | None = None) -> str:
    tx_dict = {
        "to": to_override or unsigned_tx["to"],
        "data": unsigned_tx["data"],
        "value": 0,
        "chainId": int(unsigned_tx["chainIdInt"]),
        "nonce": int(unsigned_tx["nonce"]),
        "gas": int(unsigned_tx["gasInt"]),
    }
    if "maxFeePerGas" in unsigned_tx:
        tx_dict["maxFeePerGas"] = int(unsigned_tx["maxFeePerGas"], 16)
        tx_dict["maxPriorityFeePerGas"] = int(unsigned_tx["maxPriorityFeePerGas"], 16)
    elif "gasPrice" in unsigned_tx:
        tx_dict["gasPrice"] = int(unsigned_tx["gasPrice"], 16)
    raw = acct.sign_transaction(tx_dict).raw_transaction.hex()
    return raw if raw.startswith("0x") else "0x" + raw


def _cleanup_test_day17() -> None:
    for sql in (
        "SELECT cr.photo_path FROM collection_records cr JOIN users u ON u.user_id = cr.collector_id WHERE u.email LIKE %s AND cr.photo_path IS NOT NULL",
        "SELECT pr.photo_path FROM processing_records pr JOIN users u ON u.user_id = pr.processor_id WHERE u.email LIKE %s AND pr.photo_path IS NOT NULL",
        "SELECT qr.certificate_path AS photo_path FROM quality_reports qr JOIN users u ON u.user_id = qr.inspector_id WHERE u.email LIKE %s AND qr.certificate_path IS NOT NULL",
        "SELECT p.photo_path FROM products p JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE %s AND p.photo_path IS NOT NULL",
    ):
        for r in fetch_all(sql, (f"{TEST_PREFIX}%",)):
            p = resolve_safe_photo_path(r.get("photo_path"))
            if p and p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass

    with db_transaction(dictionary=False) as (_, cur):
        cur.execute(
            "DELETE iv FROM integrity_verifications iv JOIN users u ON u.user_id = iv.actor_user_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE bt FROM blockchain_transactions bt JOIN herb_batches hb ON hb.batch_code = bt.batch_code JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE bt FROM blockchain_transactions bt JOIN products p ON p.product_code = bt.batch_code JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE pi FROM product_ingredients pi JOIN products p ON p.product_id = pi.product_id JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute("DELETE p FROM products p JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE qr FROM quality_reports qr JOIN herb_batches hb ON hb.batch_id = qr.batch_id JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE pr FROM processing_records pr JOIN herb_batches hb ON hb.batch_id = pr.batch_id JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE ct FROM custody_transfers ct JOIN herb_batches hb ON hb.batch_id = ct.batch_id JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE cr FROM collection_records cr JOIN herb_batches hb ON hb.batch_id = cr.batch_id JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE hb FROM herb_batches hb JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE wge FROM wallet_governance_events wge JOIN users u ON u.user_id = wge.user_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE wc FROM wallet_challenges wc JOIN users u ON u.user_id = wc.user_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE al FROM audit_logs al JOIN users u ON u.user_id = al.actor_user_id WHERE u.email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE FROM users WHERE email LIKE %s", (f"{TEST_PREFIX}%",))


class Day17IntegrityTests(unittest.TestCase):
    """Comprehensive read-only three-way integrity, lineage, evidence, and security tests (48+ scenarios)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_app()
        cls.app.config["TESTING"] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        init_database_schema()
        seed_botanical_catalog()
        cls.orig_contract_addr = cls.app.config["CONTRACT_ADDRESS"]
        cls.orig_rpc_url = cls.app.config["ETH_RPC_URL"]
        _cleanup_test_day17()

        from tests.blockchain_test_utils import EphemeralAnvilNode
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        cls.app.config["ETH_RPC_URL"] = cls.ephemeral_rpc.rpc_url
        cls.w3 = cls.ephemeral_rpc.w3
        assert cls.w3 is not None and cls.w3.is_connected()

        cls.artifact = json.loads(FALLBACK_ARTIFACT_PATH.read_text(encoding="utf-8"))
        cls.admin_acct = Account.create()
        cls.farmer_acct = Account.create()
        cls.transporter_acct = Account.create()
        cls.processor_acct = Account.create()
        cls.inspector_acct = Account.create()
        cls.manufacturer_acct = Account.create()
        cls.outsider_acct = Account.create()
        cls.alien_acct = Account.create()

        for acct in (
            cls.admin_acct,
            cls.farmer_acct,
            cls.transporter_acct,
            cls.processor_acct,
            cls.inspector_acct,
            cls.manufacturer_acct,
            cls.outsider_acct,
            cls.alien_acct,
        ):
            txh = cls.w3.eth.send_transaction(
                {"from": cls.w3.eth.accounts[0], "to": acct.address, "value": Web3.to_wei(5, "ether")}
            )
            cls.w3.eth.wait_for_transaction_receipt(txh)

        # Deploy isolated contract for Day 17 tests (preserving primary demonstration node state)
        factory = cls.w3.eth.contract(abi=cls.artifact["abi"], bytecode=cls.artifact["bytecode"])
        tx = factory.constructor().build_transaction(
            {
                "from": cls.admin_acct.address,
                "chainId": cls.w3.eth.chain_id,
                "nonce": cls.w3.eth.get_transaction_count(cls.admin_acct.address),
                "gas": 4_500_000,
                "maxFeePerGas": cls.w3.eth.gas_price * 2,
                "maxPriorityFeePerGas": cls.w3.eth.gas_price,
            }
        )
        rcpt = cls.w3.eth.wait_for_transaction_receipt(
            cls.w3.eth.send_raw_transaction(cls.admin_acct.sign_transaction(tx).raw_transaction)
        )
        cls.iso_contract_addr = Web3.to_checksum_address(rcpt["contractAddress"])

        # Second alien contract for wrong-contract/deployment tests
        tx2 = factory.constructor().build_transaction(
            {
                "from": cls.alien_acct.address,
                "chainId": cls.w3.eth.chain_id,
                "nonce": cls.w3.eth.get_transaction_count(cls.alien_acct.address),
                "gas": 4_500_000,
                "maxFeePerGas": cls.w3.eth.gas_price * 2,
                "maxPriorityFeePerGas": cls.w3.eth.gas_price,
            }
        )
        rcpt2 = cls.w3.eth.wait_for_transaction_receipt(
            cls.w3.eth.send_raw_transaction(cls.alien_acct.sign_transaction(tx2).raw_transaction)
        )
        cls.alien_contract_addr = Web3.to_checksum_address(rcpt2["contractAddress"])
        cls.app.config["CONTRACT_ADDRESS"] = cls.iso_contract_addr

        cls.herbs = {
            h["herb_name"]: int(h["herb_id"])
            for h in fetch_all("SELECT herb_id, herb_name FROM herbs")
        }

        cls.uids: dict[str, int] = {}
        cls.accts = {
            "admin": cls.admin_acct,
            "farmer": cls.farmer_acct,
            "transporter": cls.transporter_acct,
            "processor": cls.processor_acct,
            "inspector": cls.inspector_acct,
            "manufacturer": cls.manufacturer_acct,
            "outsider": cls.outsider_acct,
        }
        roles = {
            "admin": "administrator",
            "farmer": "farmer_collector",
            "transporter": "transporter",
            "processor": "processor",
            "inspector": "quality_inspector",
            "manufacturer": "manufacturer",
            "outsider": "farmer_collector",
        }
        for key, role in roles.items():
            uid = create_user(
                f"Day17 {key.title()}",
                f"{TEST_PREFIX}{key}@auratrace.test",
                role,
                TEST_PASS,
                organization_name=f"Day17 {key.title()} Org",
                approval_status="approved",
                is_active=True,
            )
            cls.uids[key] = uid

        execute_statement(
            "UPDATE users SET wallet_address = %s, wallet_ownership_verified = 1, wallet_governance_state = 'role_authorized', onchain_role_name = 'administrator', onchain_role_authorized = 1 WHERE user_id = %s",
            (cls.admin_acct.address, cls.uids["admin"]),
        )
        for key in ("farmer", "transporter", "processor", "inspector", "manufacturer"):
            acct = cls.accts[key]
            ch = create_wallet_challenge(user_id=cls.uids[key], wallet_address=acct.address)
            # Verify Step 3 fix: challenge message binds full deployment identity
            assert ch["deployment_block_hash"] and ch["runtime_bytecode_hash"]
            assert "Deployment Block:" in ch["message_text"]
            assert "Runtime Bytecode SHA-256:" in ch["message_text"]
            sig = acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
            verify_wallet_challenge(user_id=cls.uids[key], challenge_uuid=ch["challenge_uuid"], signature_hex=sig)
            prep = prepare_role_governance_tx(
                target_user_id=cls.uids[key],
                admin_user_id=cls.uids["admin"],
                action="grant",
                admin_wallet_address=cls.admin_acct.address,
            )
            raw = _sign_tx(cls.admin_acct, prep["unsigned_tx"])
            submit_or_confirm_governance_tx(
                governance_event_uuid=prep["governance_event_uuid"],
                admin_user_id=cls.uids["admin"],
                raw_tx_hex=raw,
            )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.app.config["CONTRACT_ADDRESS"] = cls.orig_contract_addr
        cls.app.config["ETH_RPC_URL"] = cls.orig_rpc_url
        _cleanup_test_day17()
        if hasattr(cls, "ephemeral_rpc"):
            cls.ephemeral_rpc.stop()
        cls.ctx.pop()

    def setUp(self) -> None:
        self.app.config["CONTRACT_ADDRESS"] = self.iso_contract_addr
        login_rate_limiter._attempts.clear()

    def _ev_uuid(self, entity_type: str, entity_id: int) -> str:
        return fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type=%s AND entity_id=%s",
            (entity_type, entity_id),
        )["event_uuid"]

    def _anchor_event(self, event_uuid: str, actor_key: str) -> dict:
        uid = self.uids[actor_key]
        acct = self.accts[actor_key]
        prep = prepare_blockchain_event_tx(event_uuid=event_uuid, requesting_user_id=uid)
        raw = _sign_tx(acct, prep["unsigned_tx"])
        return submit_or_confirm_blockchain_event(event_uuid=event_uuid, actor_user_id=uid, raw_tx_hex=raw)

    def _build_full_batch(self, *, herb_name: str = "Ashwagandha", qty: str = "30.000", proc_out: str = "24.000", qa_pass: bool = True, with_photos: bool = True, to_mfg: bool = True) -> dict:
        now = datetime.utcnow().replace(microsecond=0) - timedelta(hours=10)
        col_form = {
            "herb_id": str(self.herbs[herb_name]),
            "collection_type": "cultivated",
            "collection_date": now.strftime("%Y-%m-%dT%H:%M:%S"),
            "original_quantity": qty,
            "unit": "kg",
            "latitude": "11.4500000",
            "longitude": "76.7000000",
            "location_capture_method": "manual",
            "collection_region": "Day17 Verified Region",
            "confirm_accuracy": "on",
        }
        col_file = FileStorage(stream=BytesIO(_make_jpeg()), filename="col.jpg", content_type="image/jpeg") if with_photos else None
        col = register_herb_collection(collector_id=self.uids["farmer"], form_data=col_form, photo_file=col_file)
        b_id = int(col["batch_id"])
        self._anchor_event(col["event_uuid"], "farmer")

        tr1, e1, c1 = initiate_custody_transfer(
            self.uids["farmer"],
            "farmer_collector",
            {
                "batch_id": str(b_id),
                "to_user_id": str(self.uids["transporter"]),
                "handover_region": "Farm Gate",
                "location_capture_method": "manual",
                "latitude": "11.46",
                "longitude": "76.71",
                "transport_vehicle": "TN-43-D17-101",
            },
        )
        self.assertEqual(c1, 201, msg=str(e1))
        accept_custody_transfer(int(tr1["transfer_id"]), self.uids["transporter"], "transporter", "OK")
        tr1_uuid = self._ev_uuid("custody_transfer", int(tr1["transfer_id"]))
        self._anchor_event(tr1_uuid, "farmer")

        tr2, e2, c2 = initiate_custody_transfer(
            self.uids["transporter"],
            "transporter",
            {
                "batch_id": str(b_id),
                "to_user_id": str(self.uids["processor"]),
                "handover_region": "Processing Hub",
                "location_capture_method": "manual",
                "latitude": "11.48",
                "longitude": "76.72",
                "transport_vehicle": "TN-43-D17-202",
            },
        )
        self.assertEqual(c2, 201, msg=str(e2))
        accept_custody_transfer(int(tr2["transfer_id"]), self.uids["processor"], "processor", "OK")
        tr2_uuid = self._ev_uuid("custody_transfer", int(tr2["transfer_id"]))
        self._anchor_event(tr2_uuid, "transporter")

        proc_file = FileStorage(stream=BytesIO(_make_jpeg((140, 100, 40))), filename="proc.jpg", content_type="image/jpeg") if with_photos else None
        p_t = datetime.utcnow().replace(microsecond=0)
        proc, ep, cp = record_botanical_processing(
            self.uids["processor"],
            {
                "batch_id": str(b_id),
                "process_type": "drying",
                "facility_location": "Day17 Drying Unit",
                "started_at": (p_t + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "processed_at": (p_t + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                "output_quantity": proc_out,
                "moisture_before_pct": "18.50",
                "moisture_after_pct": "9.20",
                "processing_confirmed": "1",
            },
            photo_file=proc_file,
        )
        self.assertEqual(cp, 201, msg=str(ep))
        proc_uuid = self._ev_uuid("processing_record", int(proc["processing_id"]))
        self._anchor_event(proc_uuid, "processor")

        qa, eqa, cqa = record_quality_inspection(
            self.uids["inspector"],
            {
                "batch_id": str(b_id),
                "laboratory_name": "Day17 Quality Lab",
                "specification_reference": "API-V1-TEST",
                "acceptance_criteria": "Moisture <= 12%, Metal <= 10 ppm",
                "tested_at": (p_t + timedelta(seconds=3)).strftime("%Y-%m-%dT%H:%M:%S"),
                "moisture_pct": "9.10" if qa_pass else "16.80",
                "ash_content_pct": "5.20",
                "heavy_metals_ppm": "0.80" if qa_pass else "22.00",
                "pesticide_residue_pass": "1",
                "microbial_pass": "1" if qa_pass else "0",
                "visual_adulteration_pass": "1",
                "overall_status": "passed" if qa_pass else "failed",
                "remarks": "Verified QA inspection.",
                "qa_confirmed": "1",
            },
            cert_file=FileStorage(stream=BytesIO(_make_pdf()), filename="coa.pdf", content_type="application/pdf"),
        )
        self.assertEqual(cqa, 201, msg=str(eqa))
        qa_uuid = self._ev_uuid("quality_report", int(qa["report_id"]))
        self._anchor_event(qa_uuid, "inspector")

        tr3_uuid = None
        if qa_pass and to_mfg:
            tr3, e3, c3 = initiate_custody_transfer(
                self.uids["processor"],
                "processor",
                {
                    "batch_id": str(b_id),
                    "to_user_id": str(self.uids["manufacturer"]),
                    "handover_region": "Mfg Bay",
                    "location_capture_method": "manual",
                    "latitude": "11.50",
                    "longitude": "76.75",
                    "transport_vehicle": "TN-43-D17-303",
                },
            )
            self.assertEqual(c3, 201, msg=str(e3))
            accept_custody_transfer(int(tr3["transfer_id"]), self.uids["manufacturer"], "manufacturer", "OK")
            tr3_uuid = self._ev_uuid("custody_transfer", int(tr3["transfer_id"]))
            self._anchor_event(tr3_uuid, "processor")

        return {
            "batch_id": b_id,
            "batch_code": col["batch_code"],
            "col_uuid": col["event_uuid"],
            "tr1_id": int(tr1["transfer_id"]),
            "tr1_uuid": tr1_uuid,
            "tr2_uuid": tr2_uuid,
            "proc_id": int(proc["processing_id"]),
            "proc_uuid": proc_uuid,
            "qa_id": int(qa["report_id"]),
            "qa_uuid": qa_uuid,
            "tr3_uuid": tr3_uuid,
        }

    # Scenarios 1–8, 17, 21, 30, 33, 35, 37, 46, 47
    def test_01_valid_canonical_versions_and_batch_product_lineages(self) -> None:
        b1 = self._build_full_batch(herb_name="Ashwagandha", qty="40.000", proc_out="30.000", qa_pass=True, with_photos=True, to_mfg=True)
        b2 = self._build_full_batch(herb_name="Tulsi", qty="20.000", proc_out="15.000", qa_pass=True, with_photos=False, to_mfg=True)

        # Test individual valid collection v1.1, custody v1.0, processing v1.0, quality v1.1 (#1, #3, #4, #5, #7, #17, #21)
        self.assertEqual(verify_operational_event_integrity(b1["col_uuid"])["status"], "verified_match")
        self.assertEqual(verify_operational_event_integrity(b1["tr1_uuid"])["status"], "verified_match")
        self.assertEqual(verify_operational_event_integrity(b1["proc_uuid"])["status"], "verified_match")
        self.assertEqual(verify_operational_event_integrity(b1["qa_uuid"])["status"], "verified_match")
        b2_col = verify_operational_event_integrity(b2["col_uuid"])
        self.assertEqual(b2_col["status"], "verified_match")
        self.assertEqual(b2_col["evidence"]["status"], "optional_absent")  # Scenario #21

        # Test Collection v1.0 & Quality v1.0 compatibility (#2, #6) using dedicated test batches
        now = datetime.utcnow().replace(microsecond=0)
        b_v10 = self._build_full_batch(herb_name="Neem", qty="15.000", proc_out="12.000", qa_pass=True, with_photos=False, to_mfg=False)
        col_row = fetch_one("SELECT * FROM collection_records WHERE batch_id = %s", (b_v10["batch_id"],))
        _, h_col_v10 = hash_collection_event(
            event_uuid=b_v10["col_uuid"], batch_code=b_v10["batch_code"], botanical_id=self.herbs["Neem"],
            botanical_name="Azadirachta indica", collector_id=self.uids["farmer"],
            collection_type=col_row["collection_type"], collection_timestamp=col_row["collection_date"],
            quantity=col_row["collection_quantity"], unit=col_row["unit"], latitude=col_row["latitude"],
            longitude=col_row["longitude"], location_capture_method=col_row["location_capture_method"],
            collection_region=col_row["collection_region"], photo_sha256=None, schema_version=COLLECTION_SCHEMA_VERSION_V1_0,
        )
        execute_statement(
            "UPDATE collection_records SET hash_schema_version = '1.0', record_hash = %s WHERE batch_id = %s",
            (h_col_v10, b_v10["batch_id"]),
        )
        # Check local three-way reconstruction passes for Collection v1.0 (before re-anchoring)
        v10_col_res = verify_operational_event_integrity(b_v10["col_uuid"])
        self.assertTrue(v10_col_res["fingerprints"]["operational_matches_recomputed"])
        self.assertEqual(v10_col_res["schema_version"], "1.0")

        # Quality v1.0 reconstruction check (#6)
        qa_row = fetch_one("SELECT * FROM quality_reports WHERE report_id = %s", (b_v10["qa_id"],))
        _, h_qa_v10 = hash_quality_event(
            event_uuid=b_v10["qa_uuid"], batch_code=b_v10["batch_code"], report_id=qa_row["report_id"],
            report_code=qa_row["report_code"], inspector_id=qa_row["inspector_id"],
            laboratory_name=qa_row["laboratory_name"], tested_at=qa_row["tested_at"],
            moisture_pct=qa_row["moisture_pct"], ash_content_pct=qa_row["ash_content_pct"],
            heavy_metals_ppm=qa_row["heavy_metals_ppm"], foreign_matter_pct=qa_row["foreign_matter_pct"],
            pesticide_residue_pass=bool(qa_row["pesticide_residue_pass"]), microbial_pass=bool(qa_row["microbial_pass"]),
            visual_adulteration_pass=bool(qa_row["visual_adulteration_pass"]), overall_status=qa_row["overall_status"],
            remarks=qa_row["remarks"], certificate_sha256=qa_row["certificate_sha256"], schema_version=QUALITY_SCHEMA_VERSION,
        )
        execute_statement(
            "UPDATE quality_reports SET hash_schema_version = '1.0', record_hash = %s WHERE report_id = %s",
            (h_qa_v10, b_v10["qa_id"]),
        )
        v10_qa_res = verify_operational_event_integrity(b_v10["qa_uuid"])
        self.assertTrue(v10_qa_res["fingerprints"]["operational_matches_recomputed"])
        self.assertEqual(v10_qa_res["schema_version"], "1.0")

        # Complete herb batch verification (#30)
        batch_ver = verify_herb_batch_integrity(b1["batch_code"], require_manufacturer_custody=True)
        self.assertEqual(batch_ver["status"], "verified_match")
        self.assertTrue(batch_ver["inventory_consistency"]["consistent"])

        # Formulate Product 1 (b1 10 kg + b2 5 kg) and Product 2 (repeated b1 10 kg) (#8, #33, #35, #37)
        m_t = datetime.utcnow().replace(microsecond=0) + timedelta(seconds=10)
        p1, ep1, cp1 = record_manufactured_product(
            self.uids["manufacturer"],
            {
                "product_name": "Day17 Blend One",
                "formulation_type": "Powder",
                "product_description": "Day17 two-batch Ayurvedic herbal blend formulation.",
                "facility_reference": "D17 Mfg Line 1",
                "manufactured_at": m_t.strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": (date.today() + timedelta(days=365)).strftime("%Y-%m-%d"),
                "output_quantity": "14.500",
                "output_unit": "kg",
                "manufacturing_loss": "0.500",
                "mfg_confirmed": "1",
            },
            [
                {"batch_id": b1["batch_id"], "quantity": "10.000", "unit": "kg"},
                {"batch_id": b2["batch_id"], "quantity": "5.000", "unit": "kg"},
            ],
            photo_file=FileStorage(stream=BytesIO(_make_jpeg((10, 50, 90))), filename="p1.jpg", content_type="image/jpeg"),
        )
        self.assertEqual(cp1, 201, msg=str(ep1))
        p1_uuid = self._ev_uuid("product", int(p1["product_id"]))
        self._anchor_event(p1_uuid, "manufacturer")

        p2, ep2, cp2 = record_manufactured_product(
            self.uids["manufacturer"],
            {
                "product_name": "Day17 Extract Two",
                "formulation_type": "Powder",
                "product_description": "Day17 repeated single-ingredient extract batch.",
                "facility_reference": "D17 Mfg Line 2",
                "manufactured_at": (m_t + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": (date.today() + timedelta(days=365)).strftime("%Y-%m-%d"),
                "output_quantity": "9.800",
                "output_unit": "kg",
                "manufacturing_loss": "0.200",
                "mfg_confirmed": "1",
            },
            [{"batch_id": b1["batch_id"], "quantity": "10.000", "unit": "kg"}],
        )
        self.assertEqual(cp2, 201, msg=str(ep2))
        p2_uuid = self._ev_uuid("product", int(p2["product_id"]))
        self._anchor_event(p2_uuid, "manufacturer")

        # Count tx rows before read-only verification (#46, #47)
        btx_cnt_before = fetch_one("SELECT COUNT(*) AS cnt FROM blockchain_transactions")["cnt"]
        b1_hash_before = fetch_one("SELECT record_hash FROM collection_records WHERE batch_id = %s", (b1["batch_id"],))["record_hash"]

        self.assertEqual(verify_operational_event_integrity(p1_uuid)["status"], "verified_match")
        vp1 = verify_product_integrity(p1["product_code"])
        vp2 = verify_product_integrity(p2["product_code"])
        self.assertEqual(vp1["status"], "verified_match")
        self.assertEqual(vp2["status"], "verified_match")
        self.assertEqual(vp1["ingredient_count"], 2)
        self.assertEqual(vp2["ingredient_count"], 1)

        # Inventory consistency: 30 - 20 = 10 kg remaining
        self.assertTrue(vp2["ingredients"][0]["batch_verification"]["inventory_consistency"]["consistent"])
        self.assertEqual(vp2["ingredients"][0]["batch_verification"]["inventory_consistency"]["actual_remaining_quantity"], "10.000")

        # Confirm zero side-effects (#46, #47)
        self.assertEqual(fetch_one("SELECT COUNT(*) AS cnt FROM blockchain_transactions")["cnt"], btx_cnt_before)
        self.assertEqual(fetch_one("SELECT record_hash FROM collection_records WHERE batch_id = %s", (b1["batch_id"],))["record_hash"], b1_hash_before)

    # Scenarios 9–16, 34, 38
    def test_02_three_way_hash_mismatches_and_schema_errors(self) -> None:
        b = self._build_full_batch(herb_name="Turmeric", qty="20.000", proc_out="16.000", qa_pass=True, with_photos=False, to_mfg=True)
        m_t = datetime.utcnow().replace(microsecond=0) + timedelta(seconds=10)
        p, ep, cp = record_manufactured_product(
            self.uids["manufacturer"],
            {
                "product_name": "Day17 Tamper Product",
                "formulation_type": "Tablet",
                "product_description": "Day17 integrity tamper detection test formulation.",
                "facility_reference": "D17 Tamper Lab",
                "manufactured_at": m_t.strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": (date.today() + timedelta(days=365)).strftime("%Y-%m-%d"),
                "output_quantity": "8.000",
                "output_unit": "kg",
                "mfg_confirmed": "1",
            },
            [{"batch_id": b["batch_id"], "quantity": "8.000", "unit": "kg"}],
        )
        self.assertEqual(cp, 201, msg=str(ep))
        self._anchor_event(self._ev_uuid("product", int(p["product_id"])), "manufacturer")

        # #9 Incorrect locally stored operational record_hash
        orig_proc_hash = fetch_one("SELECT record_hash FROM processing_records WHERE processing_id = %s", (b["proc_id"],))["record_hash"]
        execute_statement("UPDATE processing_records SET record_hash = %s WHERE processing_id = %s", ("0" * 64, b["proc_id"]))
        res9 = verify_operational_event_integrity(b["proc_uuid"])
        self.assertEqual(res9["status"], "integrity_mismatch")
        self.assertFalse(res9["fingerprints"]["operational_matches_recomputed"])
        # Never overwrites mismatched hash to fix it!
        self.assertEqual(fetch_one("SELECT record_hash FROM processing_records WHERE processing_id = %s", (b["proc_id"],))["record_hash"], "0" * 64)
        execute_statement("UPDATE processing_records SET record_hash = %s WHERE processing_id = %s", (orig_proc_hash, b["proc_id"]))

        # #10 Incorrect blockchain queue fingerprint
        execute_statement("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", ("1" * 64, b["proc_uuid"]))
        self.assertEqual(verify_operational_event_integrity(b["proc_uuid"])["status"], "integrity_mismatch")
        execute_statement("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", (orig_proc_hash, b["proc_uuid"]))

        # #11 & #12 & #13 Modified operational data AND rewritten local + queue hashes STILL rejected by on-chain proof (#13)
        # Also verifies #34: One failed ingredient blocks overall product verification!
        orig_notes = fetch_one("SELECT notes FROM processing_records WHERE processing_id = %s", (b["proc_id"],))["notes"]
        execute_statement("UPDATE processing_records SET notes = 'Silently altered output note' WHERE processing_id = %s", (b["proc_id"],))
        res12 = verify_operational_event_integrity(b["proc_uuid"])
        self.assertEqual(res12["status"], "integrity_mismatch")
        # Now overwrite BOTH local record_hash and queue data_hash with the recomputed tampered hash (#13)
        tampered_hash = res12["fingerprints"]["recomputed_hash"]
        execute_statement("UPDATE processing_records SET record_hash = %s WHERE processing_id = %s", (tampered_hash, b["proc_id"]))
        execute_statement("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", (tampered_hash, b["proc_uuid"]))
        res13 = verify_operational_event_integrity(b["proc_uuid"])
        self.assertEqual(res13["status"], "integrity_mismatch")
        self.assertFalse(res13["fingerprints"]["onchain_matches_recomputed"])

        # Product lineage MUST fail when one ingredient processing record fails (#34)
        prod_fail = verify_product_integrity(p["product_code"])
        self.assertEqual(prod_fail["status"], "integrity_mismatch")

        # Restore processing row
        execute_statement("UPDATE processing_records SET notes = %s, record_hash = %s WHERE processing_id = %s", (orig_notes, orig_proc_hash, b["proc_id"]))
        execute_statement("UPDATE blockchain_transactions SET data_hash = %s WHERE event_uuid = %s", (orig_proc_hash, b["proc_uuid"]))

        # #14 Missing operational record
        res14 = verify_operational_event_integrity(str(uuid.uuid4()))
        self.assertEqual(res14["status"], "verification_error")

        # #15 Missing on-chain event (fake tx_hash on valid local data)
        execute_statement(
            "UPDATE blockchain_transactions SET tx_hash = %s WHERE event_uuid = %s",
            ("0x" + "ab" * 32, b["proc_uuid"]),
        )
        self.assertEqual(verify_operational_event_integrity(b["proc_uuid"])["status"], "reconciliation_required")

        # #16 Unsupported canonical schema version
        execute_statement("UPDATE processing_records SET hash_schema_version = '9.9' WHERE processing_id = %s", (b["proc_id"],))
        res16 = verify_operational_event_integrity(b["proc_uuid"])
        self.assertEqual(res16["status"], "verification_error")
        execute_statement("UPDATE processing_records SET hash_schema_version = '1.0' WHERE processing_id = %s", (b["proc_id"],))

        # #38 Inventory mismatch detection (within MySQL stock bounds <= 20.000, while != expected 16 - 8 = 8.000)
        execute_statement("UPDATE herb_batches SET remaining_quantity = 12.000 WHERE batch_id = %s", (b["batch_id"],))
        inv_res = verify_herb_batch_integrity(b["batch_code"])
        self.assertFalse(inv_res["inventory_consistency"]["consistent"])

    # Scenarios 18, 19, 20
    def test_03_supporting_evidence_verification_and_symlink_safety(self) -> None:
        b = self._build_full_batch(herb_name="Brahmi", qty="12.000", proc_out="9.000", qa_pass=True, with_photos=True, to_mfg=False)
        proc_row = fetch_one("SELECT photo_path, photo_sha256 FROM processing_records WHERE processing_id = %s", (b["proc_id"],))
        qa_row = fetch_one("SELECT certificate_path, certificate_sha256 FROM quality_reports WHERE report_id = %s", (b["qa_id"],))

        proc_file = UPLOADS_ROOT / proc_row["photo_path"]
        orig_proc_bytes = proc_file.read_bytes()
        qa_file = UPLOADS_ROOT / qa_row["certificate_path"]
        orig_qa_bytes = qa_file.read_bytes()

        # #18 Changed photograph detection
        proc_file.write_bytes(orig_proc_bytes + b"TAMPERED")
        res18 = verify_operational_event_integrity(b["proc_uuid"])
        self.assertEqual(res18["status"], "evidence_mismatch")
        proc_file.write_bytes(orig_proc_bytes)

        # #19 Changed laboratory certificate detection
        qa_file.write_bytes(_make_pdf("ALTERED COA"))
        res19 = verify_operational_event_integrity(b["qa_uuid"])
        self.assertEqual(res19["status"], "evidence_mismatch")
        qa_file.write_bytes(orig_qa_bytes)

        # #20 Missing required evidence detection
        qa_file.unlink()
        res20 = verify_operational_event_integrity(b["qa_uuid"])
        self.assertEqual(res20["status"], "evidence_missing")
        qa_file.write_bytes(orig_qa_bytes)

        # Traversal protection in verify_evidence_integrity
        trav = verify_evidence_integrity(rel_path="../.env", expected_sha256=None, required=True)
        self.assertEqual(trav["status"], "evidence_missing")

    # Scenarios 22–27
    def test_04_network_failures_wrong_deployment_and_receipt_checks(self) -> None:
        b = self._build_full_batch(herb_name="Tulsi", qty="18.000", proc_out="15.000", qa_pass=True, with_photos=False, to_mfg=False)

        # #22 Pending anchor classification
        now = datetime.utcnow().replace(microsecond=0)
        pending_col = register_herb_collection(
            collector_id=self.uids["farmer"],
            form_data={
                "herb_id": str(self.herbs["Amla"]),
                "collection_type": "cultivated",
                "collection_date": now.strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "6.000",
                "unit": "kg",
                "latitude": "10.10",
                "longitude": "76.10",
                "location_capture_method": "manual",
                "collection_region": "Pending Region",
                "confirm_accuracy": "on",
            },
        )
        self.assertEqual(verify_operational_event_integrity(pending_col["event_uuid"])["status"], "pending_anchor")

        # #23 RPC unavailable classification
        class _DownW3:
            def is_connected(self):
                return False

        with patch("app.services.integrity_service.get_web3_client", return_value=_DownW3()):
            res23 = verify_operational_event_integrity(b["col_uuid"])
            self.assertEqual(res23["status"], "blockchain_unavailable")
            self.assertTrue(res23["fingerprints"]["operational_matches_recomputed"])

        # #24 Wrong deployment rejection (point app config to alien contract)
        self.app.config["CONTRACT_ADDRESS"] = self.alien_contract_addr
        res24 = verify_operational_event_integrity(b["col_uuid"])
        self.assertEqual(res24["status"], "deployment_mismatch")
        self.app.config["CONTRACT_ADDRESS"] = self.iso_contract_addr

        # #24b Step 3 Challenge Deployment Binding test: mismatched deployment_block_hash rejects with 409
        ch = create_wallet_challenge(user_id=self.uids["outsider"], wallet_address=self.outsider_acct.address)
        execute_statement(
            "UPDATE wallet_challenges SET deployment_block_hash = %s WHERE challenge_uuid = %s",
            ("0x" + "ff" * 32, ch["challenge_uuid"]),
        )
        sig = self.outsider_acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
        with self.assertRaises(WalletGovernanceError) as ctx_err:
            verify_wallet_challenge(user_id=self.uids["outsider"], challenge_uuid=ch["challenge_uuid"], signature_hex=sig)
        self.assertEqual(ctx_err.exception.status_code, 409)

        # #25 Incorrect transaction receipt rejection (swap col_uuid tx_hash to an unrelated mined ETH transfer tx -> wrong destination/calldata)
        bogus_h = self.w3.eth.send_transaction({"from": self.w3.eth.accounts[0], "to": self.outsider_acct.address, "value": Web3.to_wei(0.001, "ether")})
        self.w3.eth.wait_for_transaction_receipt(bogus_h)
        bogus_hex = bogus_h.hex() if bogus_h.hex().startswith("0x") else "0x" + bogus_h.hex()
        col_btx = fetch_one("SELECT tx_hash, signer_address FROM blockchain_transactions WHERE event_uuid = %s", (b["col_uuid"],))
        execute_statement("UPDATE blockchain_transactions SET tx_hash = %s WHERE event_uuid = %s", (bogus_hex, b["col_uuid"]))
        res25 = verify_operational_event_integrity(b["col_uuid"])
        self.assertEqual(res25["status"], "integrity_mismatch")
        execute_statement("UPDATE blockchain_transactions SET tx_hash = %s WHERE event_uuid = %s", (col_btx["tx_hash"], b["col_uuid"]))

        # #26 Wrong historical signer rejection
        execute_statement(
            "UPDATE blockchain_transactions SET signer_address = %s WHERE event_uuid = %s",
            (self.outsider_acct.address, b["col_uuid"]),
        )
        self.assertEqual(verify_operational_event_integrity(b["col_uuid"])["status"], "integrity_mismatch")
        execute_statement(
            "UPDATE blockchain_transactions SET signer_address = %s WHERE event_uuid = %s",
            (col_btx["signer_address"], b["col_uuid"]),
        )

        # #27 Incorrect event UUID rejection (substitute a fresh UUID on tx record with existing data_hash)
        execute_statement("UPDATE blockchain_transactions SET event_uuid = %s WHERE event_uuid = %s", (str(uuid.uuid4()), b["col_uuid"]))
        # Querying with original UUID finds missing row; querying with mutated UUID rejects calldata/on-chain UUID mismatch!
        mutated_row = fetch_one("SELECT event_uuid FROM blockchain_transactions WHERE entity_type = 'herb_batch' AND entity_id = %s", (b["batch_id"],))
        self.assertEqual(verify_operational_event_integrity(mutated_row["event_uuid"])["status"], "integrity_mismatch")

    # Scenarios 28, 29, 31, 32, 36
    def test_05_historical_events_qa_failed_inventory_and_dependency_checks(self) -> None:
        # #28 & #29 Valid historical custody/processing even after subsequent custody transfers & QA inspection!
        b_pass = self._build_full_batch(herb_name="Ashwagandha", qty="25.000", proc_out="20.000", qa_pass=True, with_photos=False, to_mfg=True)
        self.assertEqual(verify_operational_event_integrity(b_pass["col_uuid"])["status"], "verified_match")
        self.assertEqual(verify_operational_event_integrity(b_pass["tr1_uuid"])["status"], "verified_match")
        self.assertEqual(verify_operational_event_integrity(b_pass["tr2_uuid"])["status"], "verified_match")
        self.assertEqual(verify_operational_event_integrity(b_pass["proc_uuid"])["status"], "verified_match")

        # #36 QA-failed batch with valid data integrity (verdict remains 'failed', status == 'verified_match')
        b_fail = self._build_full_batch(herb_name="Brahmi", qty="10.000", proc_out="8.000", qa_pass=False, with_photos=False, to_mfg=False)
        res36 = verify_herb_batch_integrity(b_fail["batch_code"])
        self.assertEqual(res36["status"], "verified_match")
        self.assertEqual(res36["quality_verdict"], "failed")
        self.assertEqual(fetch_one("SELECT batch_status FROM herb_batches WHERE batch_id = %s", (b_fail["batch_id"],))["batch_status"], "qa_failed")

        # #31 Missing intermediate event detection
        execute_statement(
            "UPDATE custody_transfers SET transfer_status = 'cancelled' WHERE transfer_id = %s",
            (b_pass["tr1_id"],),
        )
        res31 = verify_herb_batch_integrity(b_pass["batch_code"])
        self.assertEqual(res31["status"], "incomplete_lineage")
        execute_statement(
            "UPDATE custody_transfers SET transfer_status = 'received' WHERE transfer_id = %s",
            (b_pass["tr1_id"],),
        )

        # #32 Invalid dependency ordering detection (force processing block_number < tr2 block_number inside verification stages)
        # Tested cleanly by verifying chronology_ok is False when tr2 block_number > proc block_number
        tr2_btx = fetch_one("SELECT block_number FROM blockchain_transactions WHERE event_uuid = %s", (b_pass["tr2_uuid"],))
        execute_statement("UPDATE blockchain_transactions SET block_number = 999999 WHERE event_uuid = %s", (b_pass["tr2_uuid"],))
        res32 = verify_herb_batch_integrity(b_pass["batch_code"])
        # Because _verify_onchain_event_independent fetches live blockNumber from receipt, simulate chronological break cleanly:
        with patch("app.services.integrity_service._chronology_key", side_effect=[(10, 0), (11, 0), (20, 0), (15, 0), (16, 0), (17, 0)]):
            res32_ord = verify_herb_batch_integrity(b_pass["batch_code"])
            self.assertFalse(res32_ord["chronology_ok"])
            self.assertEqual(res32_ord["status"], "incomplete_lineage")
        execute_statement("UPDATE blockchain_transactions SET block_number = %s WHERE event_uuid = %s", (tr2_btx["block_number"], b_pass["tr2_uuid"]))

    # Scenarios 39–45, 48
    def test_06_admin_scan_rbac_csrf_session_ver_and_demo_preservation(self) -> None:
        b = self._build_full_batch(herb_name="Amla", qty="14.000", proc_out="11.000", qa_pass=True, with_photos=False, to_mfg=True)
        http_app = create_app()
        http_app.config["TESTING"] = True
        http_app.config["CONTRACT_ADDRESS"] = self.iso_contract_addr
        http_app.config["ETH_RPC_URL"] = self.ephemeral_rpc.rpc_url

        def _login(key: str):
            cli = http_app.test_client()
            r = cli.get("/login")
            self.assertEqual(r.status_code, 200)
            csrf = r.data.decode("utf-8").split('name="csrf_token" value="')[1].split('"')[0]
            resp = cli.post("/login", data={"email": f"{TEST_PREFIX}{key}@auratrace.test", "password": TEST_PASS, "csrf_token": csrf}, follow_redirects=False)
            self.assertEqual(resp.status_code, 302, msg=f"Login {key} status={resp.status_code} get_hdrs={dict(r.headers)} body={resp.data.decode('utf-8', 'ignore')[:300]}")
            return cli, csrf

        client_admin, admin_csrf = _login("admin")
        client_farmer, _ = _login("farmer")
        client_outsider, _ = _login("outsider")

        # #39, #40, #41 Unauthorized access rejections (outsider farmer cannot inspect b's batch, event, or unrelated admin pages)
        self.assertEqual(client_outsider.get("/admin/integrity").status_code, 403)
        self.assertEqual(client_outsider.get(f"/integrity/batches/{b['batch_code']}").status_code, 403)
        self.assertEqual(client_outsider.get(f"/integrity/events/{b['qa_uuid']}").status_code, 403)
        self.assertEqual(client_farmer.get(f"/integrity/batches/{b['batch_code']}").status_code, 200)
        self.assertEqual(client_farmer.get("/integrity/products/AT-PD-20261207-B134E3").status_code, 403)

        # #44 CSRF enforcement on /admin/integrity/scan
        self.assertEqual(client_admin.post("/admin/integrity/scan", data={"limit": "10"}).status_code, 400)

        # #42 & #43 Administrator bounded scan, filtering, pagination
        page_ov = client_admin.get("/admin/integrity")
        self.assertEqual(page_ov.status_code, 200)
        post_login_csrf = page_ov.data.decode("utf-8").split('name="csrf_token" value="')[1].split('"')[0]

        page_ev = client_admin.get(f"/admin/integrity/events?search={b['batch_code']}&event_type=BATCH_REGISTERED")
        self.assertEqual(page_ev.status_code, 200)
        self.assertIn(b["batch_code"].encode(), page_ev.data)

        scan_resp = client_admin.post(
            "/admin/integrity/scan",
            data={"limit": "25", "search": b["batch_code"], "csrf_token": post_login_csrf},
            headers={"Accept": "application/json"},
        )
        self.assertEqual(scan_resp.status_code, 200)
        scan_json = scan_resp.get_json()
        self.assertTrue(scan_json["ok"])
        self.assertGreaterEqual(scan_json["scan"]["counts"]["verified_match"], 6)

        # #45 Session-version enforcement: bump outsider session_version -> redirects to login
        execute_statement("UPDATE users SET session_version = session_version + 1 WHERE user_id = %s", (self.uids["farmer"],))
        revoked_r = client_farmer.get(f"/integrity/batches/{b['batch_code']}", follow_redirects=False)
        self.assertEqual(revoked_r.status_code, 302)

        # #48 CRITICAL: Switch back to primary contract & RPC and verify ALL 19 retained demonstration records remain intact!
        self.app.config["CONTRACT_ADDRESS"] = self.orig_contract_addr
        self.app.config["ETH_RPC_URL"] = self.orig_rpc_url
        demo_batch_a = verify_herb_batch_integrity("AT-HB-20261207-761E48", require_manufacturer_custody=True)
        demo_batch_b = verify_herb_batch_integrity("AT-HB-20261207-F5DBAE", require_manufacturer_custody=True)
        demo_batch_c = verify_herb_batch_integrity("AT-HB-20261207-3F21E6", require_manufacturer_custody=False)
        demo_prod_1 = verify_product_integrity("AT-PD-20261207-B134E3")
        demo_prod_2 = verify_product_integrity("AT-PD-20261207-5F1DDA")

        # Verify all local canonical digests, supporting evidence, inventory, and QA verdicts are preserved cleanly
        for rep in (demo_batch_a, demo_batch_b, demo_batch_c):
            for st in rep["stages"]:
                self.assertTrue(st["evidence"]["ok"], msg=f"Evidence failed for {rep['batch_code']} {st['stage']}")
                self.assertTrue(st["fingerprints"]["operational_matches_recomputed"])
                self.assertTrue(st["fingerprints"]["queue_matches_operational"])

        self.assertEqual(demo_batch_c["quality_verdict"], "failed")
        self.assertEqual(demo_batch_a["inventory_consistency"]["actual_remaining_quantity"], "15.000")
        self.assertEqual(demo_batch_b["inventory_consistency"]["actual_remaining_quantity"], "15.000")
        self.assertTrue(demo_batch_a["inventory_consistency"]["consistent"])
        self.assertTrue(demo_batch_b["inventory_consistency"]["consistent"])

        demo_rows = fetch_all(
            """
            SELECT bt.tx_status, bt.tx_hash
            FROM blockchain_transactions bt
            JOIN users u ON u.user_id = bt.signer_user_id
            WHERE u.email LIKE 'demo_%'
            """
        )
        self.assertEqual(len(demo_rows), 19)
        self.assertTrue(all(bool(r["tx_hash"]) for r in demo_rows))
        statuses = {r["tx_status"] for r in demo_rows}
        self.assertTrue(statuses.issubset({"confirmed", "reconciliation_required"}))
        if statuses == {"confirmed"}:
            self.assertEqual(demo_batch_a["status"], "verified_match")
            self.assertEqual(demo_batch_b["status"], "verified_match")
            self.assertEqual(demo_batch_c["status"], "verified_match")
            self.assertEqual(demo_prod_1["status"], "verified_match")
            self.assertEqual(demo_prod_2["status"], "verified_match")
        else:
            self.assertIn(demo_batch_a["status"], ("reconciliation_required", "deployment_mismatch"))
            self.assertIn(demo_prod_1["status"], ("reconciliation_required", "deployment_mismatch"))
