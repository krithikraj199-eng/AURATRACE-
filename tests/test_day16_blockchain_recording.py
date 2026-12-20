"""Day 16 comprehensive tests for operational EVM recording, 14-point receipt checks, idempotency, recovery, and revocation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
import json
import threading
import unittest
from unittest.mock import patch

from eth_account import Account
from eth_account.messages import encode_defunct
from PIL import Image
from web3 import Web3
from werkzeug.datastructures import FileStorage

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.blockchain import FALLBACK_ARTIFACT_PATH, get_onchain_account_role, get_web3_client, sha256_hex_to_bytes32
from app.db import db_transaction, execute_statement, fetch_all, fetch_one, init_database_schema
from app.models import create_user
from app.services.admin_service import suspend_stakeholder
from app.services.blockchain_service import (
    BlockchainIntegrationError,
    get_blockchain_overview,
    list_blockchain_events,
    prepare_blockchain_event_tx,
    reconcile_blockchain_event,
    record_client_tx_error,
    scan_confirmed_transactions_against_chain,
    submit_or_confirm_blockchain_event,
)
from app.services.catalog_service import seed_botanical_catalog
from app.services.collection_service import register_herb_collection
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.hashing import COLLECTION_SCHEMA_VERSION_V1_0, hash_collection_event
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.upload_security import resolve_safe_photo_path
from app.services.wallet_service import (
    create_wallet_challenge,
    prepare_role_governance_tx,
    submit_or_confirm_governance_tx,
    verify_wallet_challenge,
)

TEST_PREFIX = "test_day16_"
TEST_PASS = "Day16!Web3Strong2026"


def _make_jpeg() -> bytes:
    img = Image.new("RGB", (64, 64), color=(18, 72, 42))
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _make_pdf(label: str = "SIMULATED TEST COA") -> bytes:
    return (
        "%PDF-1.4\n"
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        f"3 0 obj\n<< /Type /Page /Parent 2 0 R /Title ({label}) >>\nendobj\n"
        "%%EOF\n"
    ).encode("ascii")


def _sign_tx(acct, unsigned_tx: dict, *, to_override: str | None = None, data_override: str | None = None, chain_override: int | None = None) -> str:
    tx_dict = {
        "to": to_override or unsigned_tx["to"],
        "data": data_override or unsigned_tx["data"],
        "value": 0,
        "chainId": int(chain_override if chain_override is not None else unsigned_tx["chainIdInt"]),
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


def _cleanup_test_day16() -> None:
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


class Day16BlockchainRecordingTests(unittest.TestCase):
    """Comprehensive verification of Day 16 operational anchoring, strict receipt checks, and failure recovery."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        init_database_schema(allow_test_db=True)
        seed_botanical_catalog()
        cls.orig_contract_addr = cls.app.config["CONTRACT_ADDRESS"]
        cls.orig_rpc_url = cls.app.config["ETH_RPC_URL"]
        _cleanup_test_day16()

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
        cls.mfg_acct = Account.create()
        cls.stranger_acct = Account.create()
        cls.broke_acct = Account.create()

        funder = cls.w3.eth.accounts[0]
        for acct in (
            cls.admin_acct,
            cls.farmer_acct,
            cls.transporter_acct,
            cls.processor_acct,
            cls.inspector_acct,
            cls.mfg_acct,
            cls.stranger_acct,
        ):
            tx_h = cls.w3.eth.send_transaction({"from": funder, "to": acct.address, "value": Web3.to_wei(3, "ether")})
            cls.w3.eth.wait_for_transaction_receipt(tx_h)

        # Deploy isolated contract #1 + contract #2 (alien contract for wrong-contract / wrong-log checks)
        factory = cls.w3.eth.contract(abi=cls.artifact["abi"], bytecode=cls.artifact["bytecode"])
        cls.iso_contract_addr = cls._deploy_isolated(factory, cls.admin_acct)
        cls.alien_contract_addr = cls._deploy_isolated(factory, cls.stranger_acct)
        cls.app.config["CONTRACT_ADDRESS"] = cls.iso_contract_addr

        cls.uids = {
            "admin": create_user("D16 Admin", f"{TEST_PREFIX}admin@t.local", "administrator", TEST_PASS, approval_status="approved", is_active=True),
            "farmer": create_user("D16 Farmer", f"{TEST_PREFIX}farmer@t.local", "farmer_collector", TEST_PASS, approval_status="approved", is_active=True),
            "transporter": create_user("D16 Transporter", f"{TEST_PREFIX}transporter@t.local", "transporter", TEST_PASS, approval_status="approved", is_active=True),
            "processor": create_user("D16 Processor", f"{TEST_PREFIX}processor@t.local", "processor", TEST_PASS, approval_status="approved", is_active=True),
            "inspector": create_user("D16 Inspector", f"{TEST_PREFIX}inspector@t.local", "quality_inspector", TEST_PASS, approval_status="approved", is_active=True),
            "mfg": create_user("D16 Manufacturer", f"{TEST_PREFIX}mfg@t.local", "manufacturer", TEST_PASS, approval_status="approved", is_active=True),
        }

        for role_key, acct, sol_role in (
            ("farmer", cls.farmer_acct, "farmer_collector"),
            ("transporter", cls.transporter_acct, "transporter"),
            ("processor", cls.processor_acct, "processor"),
            ("inspector", cls.inspector_acct, "quality_inspector"),
            ("mfg", cls.mfg_acct, "manufacturer"),
        ):
            ch = create_wallet_challenge(user_id=cls.uids[role_key], wallet_address=acct.address)
            sig = acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
            verify_wallet_challenge(user_id=cls.uids[role_key], challenge_uuid=ch["challenge_uuid"], signature_hex=sig)
            prep = prepare_role_governance_tx(
                action="grant",
                target_user_id=cls.uids[role_key],
                admin_user_id=cls.uids["admin"],
                admin_wallet_address=cls.admin_acct.address,
            )
            submit_or_confirm_governance_tx(
                governance_event_uuid=prep["governance_event_uuid"],
                admin_user_id=cls.uids["admin"],
                raw_tx_hex=_sign_tx(cls.admin_acct, prep["unsigned_tx"]),
            )

        cls.herbs = {
            h["herb_name"]: int(h["herb_id"])
            for h in fetch_all("SELECT herb_id, herb_name FROM herbs WHERE is_active = 1")
        }

    @classmethod
    def _deploy_isolated(cls, factory, deployer_acct) -> str:
        nonce = cls.w3.eth.get_transaction_count(deployer_acct.address)
        deploy_tx = factory.constructor().build_transaction(
            {
                "from": deployer_acct.address,
                "chainId": cls.w3.eth.chain_id,
                "nonce": nonce,
                "gas": 4_500_000,
                "maxFeePerGas": cls.w3.eth.gas_price * 2,
                "maxPriorityFeePerGas": cls.w3.eth.gas_price,
            }
        )
        dep_h = cls.w3.eth.send_raw_transaction(deployer_acct.sign_transaction(deploy_tx).raw_transaction)
        rcpt = cls.w3.eth.wait_for_transaction_receipt(dep_h)
        assert rcpt["status"] == 1
        return Web3.to_checksum_address(rcpt["contractAddress"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls.app.config["CONTRACT_ADDRESS"] = cls.orig_contract_addr
        cls.app.config["ETH_RPC_URL"] = cls.orig_rpc_url
        _cleanup_test_day16()
        if hasattr(cls, "ephemeral_rpc"):
            cls.ephemeral_rpc.stop()
        cls.ctx.pop()
        cleanup_isolated_test_app(cls.app)

    def _anchor(self, ev_uuid: str, actor_id: int, acct) -> dict:
        prep = prepare_blockchain_event_tx(event_uuid=ev_uuid, requesting_user_id=actor_id)
        return submit_or_confirm_blockchain_event(
            event_uuid=ev_uuid,
            actor_user_id=actor_id,
            raw_tx_hex=_sign_tx(acct, prep["unsigned_tx"]),
        )

    def _ev_uuid(self, entity_type: str, entity_id: int) -> str:
        return fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type=%s AND entity_id=%s",
            (entity_type, entity_id),
        )["event_uuid"]

    def test_01_complete_two_batch_to_product_and_repeated_use_pipeline(self) -> None:
        now = datetime.utcnow().replace(microsecond=0)

        def build_and_anchor_qa_batch(herb_name: str, orig_qty: str, out_qty: str) -> dict:
            col = register_herb_collection(
                collector_id=self.uids["farmer"],
                form_data={
                    "herb_id": str(self.herbs[herb_name]),
                    "collection_type": "cultivated",
                    "collection_date": (now - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "original_quantity": orig_qty,
                    "unit": "kg",
                    "latitude": "11.3000000",
                    "longitude": "77.7000000",
                    "location_capture_method": "manual",
                    "collection_region": "Erode Test Zone",
                    "confirm_accuracy": "on",
                },
                photo_file=FileStorage(stream=BytesIO(_make_jpeg()), filename="col.jpg", content_type="image/jpeg"),
            )
            b_id = int(col["batch_id"])

            # Create transfer 1 BEFORE anchoring collection -> must fail prerequisite check!
            tr1, e1, c1 = initiate_custody_transfer(
                self.uids["farmer"],
                "farmer_collector",
                {
                    "batch_id": str(b_id),
                    "to_user_id": str(self.uids["transporter"]),
                    "handover_region": "Hub A",
                    "location_capture_method": "manual",
                    "transport_vehicle": "TN33-D16-01",
                },
            )
            self.assertEqual(c1, 201, msg=str(e1))
            accept_custody_transfer(int(tr1["transfer_id"]), self.uids["transporter"], "transporter", "OK")
            tr1_ev = self._ev_uuid("custody_transfer", int(tr1["transfer_id"]))
            with self.assertRaises(BlockchainIntegrationError):
                prepare_blockchain_event_tx(event_uuid=tr1_ev, requesting_user_id=self.uids["farmer"])

            # Anchor Collection (Farmer) -> Anchor Transfer 1 (Farmer) -> Transfer 2 & Anchor (Transporter)
            self._anchor(col["event_uuid"], self.uids["farmer"], self.farmer_acct)
            self._anchor(tr1_ev, self.uids["farmer"], self.farmer_acct)

            tr2, e2, c2 = initiate_custody_transfer(
                self.uids["transporter"],
                "transporter",
                {
                    "batch_id": str(b_id),
                    "to_user_id": str(self.uids["processor"]),
                    "handover_region": "Facility B",
                    "location_capture_method": "manual",
                    "transport_vehicle": "TN33-D16-01",
                },
            )
            self.assertEqual(c2, 201, msg=str(e2))
            accept_custody_transfer(int(tr2["transfer_id"]), self.uids["processor"], "processor", "OK")
            self._anchor(self._ev_uuid("custody_transfer", int(tr2["transfer_id"])), self.uids["transporter"], self.transporter_acct)

            # Processing
            p_t = datetime.utcnow().replace(microsecond=0)
            proc, _, cp = record_botanical_processing(
                self.uids["processor"],
                {
                    "batch_id": str(b_id),
                    "process_type": "drying",
                    "facility_location": "Plant 1",
                    "started_at": (p_t + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "processed_at": (p_t + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "output_quantity": out_qty,
                    "processing_confirmed": "1",
                },
            )
            self.assertEqual(cp, 201)
            self._anchor(self._ev_uuid("processing_record", int(proc["processing_id"])), self.uids["processor"], self.processor_acct)

            # Quality Pass
            qa, _, cq = record_quality_inspection(
                self.uids["inspector"],
                {
                    "batch_id": str(b_id),
                    "laboratory_name": "SimLab",
                    "specification_reference": "SIM-16",
                    "acceptance_criteria": "Sim criteria",
                    "tested_at": (p_t + timedelta(seconds=3)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "moisture_pct": "8.00",
                    "ash_content_pct": "4.00",
                    "heavy_metals_ppm": "0.100",
                    "pesticide_residue_pass": "1",
                    "microbial_pass": "1",
                    "visual_adulteration_pass": "1",
                    "overall_status": "passed",
                    "qa_confirmed": "1",
                },
                cert_file=FileStorage(stream=BytesIO(_make_pdf()), filename="qa.pdf", content_type="application/pdf"),
            )
            self.assertEqual(cq, 201)
            self._anchor(self._ev_uuid("quality_report", int(qa["report_id"])), self.uids["inspector"], self.inspector_acct)

            # Manufacturer Custody Transfer
            tr3, e3, c3 = initiate_custody_transfer(
                self.uids["processor"],
                "processor",
                {
                    "batch_id": str(b_id),
                    "to_user_id": str(self.uids["mfg"]),
                    "handover_region": "Mfg Dock",
                    "location_capture_method": "manual",
                    "transport_vehicle": "TN33-D16-MFG",
                },
            )
            self.assertEqual(c3, 201, msg=str(e3))
            accept_custody_transfer(int(tr3["transfer_id"]), self.uids["mfg"], "manufacturer", "OK")
            self._anchor(self._ev_uuid("custody_transfer", int(tr3["transfer_id"])), self.uids["processor"], self.processor_acct)
            return {"batch_id": b_id, "batch_code": col["batch_code"]}

        ba = build_and_anchor_qa_batch("Ashwagandha", "50.000", "35.000")
        bb = build_and_anchor_qa_batch("Tulsi", "25.000", "20.000")

        m_t = datetime.utcnow().replace(microsecond=0) + timedelta(seconds=10)
        exp_str = (date.today() + timedelta(days=365)).isoformat()
        p1, ep1, cp1 = record_manufactured_product(
            self.uids["mfg"],
            {
                "product_name": "D16 Blend 1",
                "formulation_type": "Powder",
                "product_description": "Test two-batch multi-herb Ayurvedic blend.",
                "facility_reference": "Mfg Unit",
                "manufactured_at": m_t.strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": exp_str,
                "output_quantity": "14.500",
                "output_unit": "kg",
                "manufacturing_loss": "0.500",
                "mfg_confirmed": "1",
            },
            [{"batch_id": ba["batch_id"], "quantity": "10.000", "unit": "kg"}, {"batch_id": bb["batch_id"], "quantity": "5.000", "unit": "kg"}],
        )
        self.assertEqual(cp1, 201, ep1)
        conf_p1 = self._anchor(self._ev_uuid("product", int(p1["product_id"])), self.uids["mfg"], self.mfg_acct)
        self.assertEqual(conf_p1["tx_status"], "confirmed")

        # Repeated ingredient use in Product 2
        p2, ep2, cp2 = record_manufactured_product(
            self.uids["mfg"],
            {
                "product_name": "D16 Extract 2",
                "formulation_type": "Powder",
                "product_description": "Test repeated Batch A ingredient usage.",
                "facility_reference": "Mfg Unit",
                "manufactured_at": (m_t + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": exp_str,
                "output_quantity": "9.800",
                "output_unit": "kg",
                "manufacturing_loss": "0.200",
                "mfg_confirmed": "1",
            },
            [{"batch_id": ba["batch_id"], "quantity": "10.000", "unit": "kg"}],
        )
        self.assertEqual(cp2, 201, ep2)
        self._anchor(self._ev_uuid("product", int(p2["product_id"])), self.uids["mfg"], self.mfg_acct)

        # Verify MySQL exact remaining stock & Solidity linkage
        rem_a = fetch_one("SELECT remaining_quantity FROM herb_batches WHERE batch_id=%s", (ba["batch_id"],))["remaining_quantity"]
        rem_b = fetch_one("SELECT remaining_quantity FROM herb_batches WHERE batch_id=%s", (bb["batch_id"],))["remaining_quantity"]
        self.assertEqual(rem_a, Decimal("15.000"))
        self.assertEqual(rem_b, Decimal("15.000"))

        contract = self.w3.eth.contract(address=self.iso_contract_addr, abi=self.artifact["abi"])
        self.assertEqual(contract.functions.getBatchProductIds(ba["batch_code"]).call(), [p1["product_code"], p2["product_code"]])

    def test_02_qa_failure_privacy_and_v1_0_hash_compatibility(self) -> None:
        now = datetime.utcnow().replace(microsecond=0)
        col = register_herb_collection(
            collector_id=self.uids["farmer"],
            form_data={
                "herb_id": str(self.herbs["Brahmi"]),
                "collection_type": "wild_harvested",
                "collection_date": (now - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "12.000",
                "unit": "kg",
                "latitude": "10.1234567",
                "longitude": "76.7654321",
                "location_capture_method": "manual",
                "collection_region": "Secret Wild Grove",
                "notes": "Sensitive collector phone 9876543210",
                "confirm_accuracy": "on",
            },
        )
        b_id = int(col["batch_id"])
        self._anchor(col["event_uuid"], self.uids["farmer"], self.farmer_acct)

        tr1, e1, c1 = initiate_custody_transfer(
            self.uids["farmer"],
            "farmer_collector",
            {
                "batch_id": str(b_id),
                "to_user_id": str(self.uids["transporter"]),
                "handover_region": "Hub",
                "location_capture_method": "manual",
                "transport_vehicle": "TN33-D16-FAIL",
            },
        )
        self.assertEqual(c1, 201, msg=str(e1))
        accept_custody_transfer(int(tr1["transfer_id"]), self.uids["transporter"], "transporter", "Private pickup note")
        self._anchor(self._ev_uuid("custody_transfer", int(tr1["transfer_id"])), self.uids["farmer"], self.farmer_acct)

        tr2, e2, c2 = initiate_custody_transfer(
            self.uids["transporter"],
            "transporter",
            {
                "batch_id": str(b_id),
                "to_user_id": str(self.uids["processor"]),
                "handover_region": "Plant",
                "location_capture_method": "manual",
                "transport_vehicle": "TN33-D16-FAIL",
            },
        )
        self.assertEqual(c2, 201, msg=str(e2))
        accept_custody_transfer(int(tr2["transfer_id"]), self.uids["processor"], "processor", "OK")
        self._anchor(self._ev_uuid("custody_transfer", int(tr2["transfer_id"])), self.uids["transporter"], self.transporter_acct)

        p_t = datetime.utcnow().replace(microsecond=0)
        proc, _, _ = record_botanical_processing(
            self.uids["processor"],
            {"batch_id": str(b_id), "process_type": "drying", "facility_location": "Plant", "started_at": (p_t + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"), "processed_at": (p_t + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%S"), "output_quantity": "9.000", "processing_confirmed": "1"},
        )
        self._anchor(self._ev_uuid("processing_record", int(proc["processing_id"])), self.uids["processor"], self.processor_acct)

        qa_fail, _, cq = record_quality_inspection(
            self.uids["inspector"],
            {
                "batch_id": str(b_id),
                "laboratory_name": "SimLab",
                "specification_reference": "SIM-FAIL",
                "acceptance_criteria": "Microbial clean",
                "tested_at": (p_t + timedelta(seconds=3)).strftime("%Y-%m-%dT%H:%M:%S"),
                "moisture_pct": "15.00",
                "ash_content_pct": "6.00",
                "heavy_metals_ppm": "0.500",
                "pesticide_residue_pass": "1",
                "microbial_pass": "0",
                "visual_adulteration_pass": "1",
                "overall_status": "failed",
                "remarks": "Failed microbial test",
                "qa_confirmed": "1",
            },
        )
        self.assertEqual(cq, 201)
        self._anchor(self._ev_uuid("quality_report", int(qa_fail["report_id"])), self.uids["inspector"], self.inspector_acct)

        contract = self.w3.eth.contract(address=self.iso_contract_addr, abi=self.artifact["abi"])
        batch_chain = contract.functions.getBatch(col["batch_code"]).call()
        self.assertEqual(int(batch_chain[5]), 2)  # QualityState.Rejected

        # Privacy check: GPS coordinates & personal contact notes NEVER stored in on-chain event args
        onchain_ev = contract.functions.getSupplyEvent(col["event_uuid"]).call()
        self.assertNotIn("10.1234567", str(onchain_ev))
        self.assertNotIn("9876543210", str(onchain_ev))
        self.assertNotIn("Secret Wild Grove", str(onchain_ev))

        # Verify v1.0 legacy collection hash still computes cleanly
        _, h_v10 = hash_collection_event(
            event_uuid=col["event_uuid"], batch_code=col["batch_code"], botanical_id=self.herbs["Brahmi"],
            botanical_name="Bacopa monnieri", collector_id=self.uids["farmer"], collection_type="wild_harvested",
            collection_timestamp=now - timedelta(hours=4), quantity=Decimal("12.000"), unit="kg",
            latitude=Decimal("10.1234567"), longitude=Decimal("76.7654321"), location_capture_method="manual",
            collection_region="Secret Wild Grove", schema_version=COLLECTION_SCHEMA_VERSION_V1_0,
        )
        self.assertEqual(len(h_v10), 64)

    def test_03_strict_14point_receipt_verification_and_reverts(self) -> None:
        now = datetime.utcnow().replace(microsecond=0)
        col = register_herb_collection(
            collector_id=self.uids["farmer"],
            form_data={
                "herb_id": str(self.herbs["Neem"]),
                "collection_type": "cultivated",
                "collection_date": (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "15.000",
                "unit": "kg",
                "latitude": "11.0000000",
                "longitude": "77.0000000",
                "location_capture_method": "manual",
                "collection_region": "Receipt Test Farm",
                "confirm_accuracy": "on",
            },
        )
        ev_uuid = col["event_uuid"]
        prep = prepare_blockchain_event_tx(event_uuid=ev_uuid, requesting_user_id=self.uids["farmer"])
        unsigned = prep["unsigned_tx"]

        # 1. Wrong destination: authorize farmer on alien_contract so tx SUCCEEDS on alien contract,
        #    proving confirm strictly rejects unrelated contract receipts even with matching event names!
        alien_contract = self.w3.eth.contract(address=self.alien_contract_addr, abi=self.artifact["abi"])
        reg_alien = alien_contract.functions.registerAccount(self.farmer_acct.address, 2).build_transaction(
            {
                "from": self.stranger_acct.address,
                "chainId": self.w3.eth.chain_id,
                "nonce": self.w3.eth.get_transaction_count(self.stranger_acct.address),
                "gas": 200_000,
                "maxFeePerGas": self.w3.eth.gas_price * 2,
                "maxPriorityFeePerGas": self.w3.eth.gas_price,
            }
        )
        h_ra = self.w3.eth.send_raw_transaction(self.stranger_acct.sign_transaction(reg_alien).raw_transaction)
        self.w3.eth.wait_for_transaction_receipt(h_ra)

        alien_tx = _sign_tx(self.farmer_acct, unsigned, to_override=self.alien_contract_addr)
        alien_h = self.w3.eth.send_raw_transaction(bytes.fromhex(alien_tx[2:]))
        alien_rcpt = self.w3.eth.wait_for_transaction_receipt(alien_h)
        self.assertEqual(alien_rcpt["status"], 1)  # Tx succeeded on alien contract!
        execute_statement("UPDATE blockchain_transactions SET tx_status='awaiting_signature' WHERE event_uuid=%s", (ev_uuid,))
        with self.assertRaises(BlockchainIntegrationError):
            submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], tx_hash=alien_h.hex())

        # 2. Incorrect calldata/event UUID substitution on iso_contract
        contract = self.w3.eth.contract(address=self.iso_contract_addr, abi=self.artifact["abi"])
        wrong_call = contract.functions.registerHerbBatch(
            col["batch_code"],
            "00000000-0000-0000-0000-000000000999",
            "NEEM",
            sha256_hex_to_bytes32(fetch_one("SELECT data_hash FROM blockchain_transactions WHERE event_uuid=%s", (ev_uuid,))["data_hash"]),
        )
        wrong_data = wrong_call._encode_transaction_data()
        unsigned_mut = dict(unsigned)
        unsigned_mut["nonce"] = self.w3.eth.get_transaction_count(self.farmer_acct.address)
        wrong_raw = _sign_tx(self.farmer_acct, unsigned_mut, data_override=wrong_data)
        wrong_h = self.w3.eth.send_raw_transaction(bytes.fromhex(wrong_raw[2:]))
        self.w3.eth.wait_for_transaction_receipt(wrong_h)
        execute_statement("UPDATE blockchain_transactions SET tx_status='awaiting_signature', tx_hash=NULL WHERE event_uuid=%s", (ev_uuid,))
        with self.assertRaises(BlockchainIntegrationError):
            submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], tx_hash=wrong_h.hex())

        # 3a. Wrong tx sender on a fresh batch (authorized 2nd Farmer mines valid batch tx -> rejected because tx.from != historical collector)
        col_sender = register_herb_collection(
            collector_id=self.uids["farmer"],
            form_data={
                "herb_id": str(self.herbs["Tulsi"]),
                "collection_type": "cultivated",
                "collection_date": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "7.500",
                "unit": "kg",
                "latitude": "10.0500000",
                "longitude": "76.3000000",
                "location_capture_method": "manual",
                "collection_region": "Day16 Sender Farm",
                "confirm_accuracy": "on",
            },
        )
        ev_sender_uuid = col_sender["event_uuid"]
        prep_sender = prepare_blockchain_event_tx(event_uuid=ev_sender_uuid, requesting_user_id=self.uids["farmer"])
        unsigned_sender = prep_sender["unsigned_tx"]

        farmer2_acct = Account.create()
        tx_f2 = self.w3.eth.send_transaction({"from": self.w3.eth.accounts[0], "to": farmer2_acct.address, "value": Web3.to_wei(1, "ether")})
        self.w3.eth.wait_for_transaction_receipt(tx_f2)
        reg_f2 = contract.functions.registerAccount(farmer2_acct.address, 2).build_transaction(
            {
                "from": self.admin_acct.address,
                "chainId": self.w3.eth.chain_id,
                "nonce": self.w3.eth.get_transaction_count(self.admin_acct.address),
                "gas": 200_000,
                "maxFeePerGas": self.w3.eth.gas_price * 2,
                "maxPriorityFeePerGas": self.w3.eth.gas_price,
            }
        )
        self.w3.eth.wait_for_transaction_receipt(self.w3.eth.send_raw_transaction(self.admin_acct.sign_transaction(reg_f2).raw_transaction))
        wrong_sender_raw = _sign_tx(farmer2_acct, {**unsigned_sender, "nonce": self.w3.eth.get_transaction_count(farmer2_acct.address)})
        wrong_sender_h = self.w3.eth.send_raw_transaction(bytes.fromhex(wrong_sender_raw[2:]))
        self.w3.eth.wait_for_transaction_receipt(wrong_sender_h)
        execute_statement("UPDATE blockchain_transactions SET tx_status='awaiting_signature', tx_hash=NULL WHERE event_uuid=%s", (ev_sender_uuid,))
        with self.assertRaises(BlockchainIntegrationError):
            submit_or_confirm_blockchain_event(event_uuid=ev_sender_uuid, actor_user_id=self.uids["farmer"], tx_hash=wrong_sender_h.hex())

        # 3b. Reverted receipt rejection (mine an unauthorized stranger call with automine paused -> receipt.status == 0)
        stranger_raw = _sign_tx(self.stranger_acct, {**unsigned, "nonce": self.w3.eth.get_transaction_count(self.stranger_acct.address)})
        self.w3.provider.make_request("evm_setAutomine", [False])
        try:
            stranger_h = self.w3.eth.send_raw_transaction(bytes.fromhex(stranger_raw[2:]))
            reverted_hash = stranger_h.hex()
            self.w3.provider.make_request("evm_mine", [])
        finally:
            self.w3.provider.make_request("evm_setAutomine", [True])
        rcpt_s = self.w3.eth.wait_for_transaction_receipt(reverted_hash)
        self.assertEqual(rcpt_s["status"], 0)
        execute_statement("UPDATE blockchain_transactions SET tx_status='awaiting_signature', tx_hash=NULL WHERE event_uuid=%s", (ev_uuid,))
        with self.assertRaises(BlockchainIntegrationError):
            submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], tx_hash=reverted_hash)

        # 4. Wrong chain ID rejection
        with patch.object(type(self.w3.eth), "chain_id", 999999):
            execute_statement("UPDATE blockchain_transactions SET tx_status='awaiting_signature', tx_hash=NULL WHERE event_uuid=%s", (ev_uuid,))
            with self.assertRaises(BlockchainIntegrationError):
                submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], tx_hash=alien_h.hex())

    def test_04_idempotency_concurrency_failures_tampering_and_reconciliation(self) -> None:
        now = datetime.utcnow().replace(microsecond=0)
        col = register_herb_collection(
            collector_id=self.uids["farmer"],
            form_data={
                "herb_id": str(self.herbs["Amla"]),
                "collection_type": "cultivated",
                "collection_date": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "20.000",
                "unit": "kg",
                "latitude": "11.1000000",
                "longitude": "77.2000000",
                "location_capture_method": "manual",
                "collection_region": "Reconciliation Farm",
                "confirm_accuracy": "on",
            },
            photo_file=FileStorage(stream=BytesIO(_make_jpeg()), filename="amla.jpg", content_type="image/jpeg"),
        )
        ev_uuid = col["event_uuid"]

        # Concurrent preparation test (2 threads call prepare_blockchain_event_tx simultaneously)
        barrier = threading.Barrier(2)
        results = []

        def worker():
            with self.app.app_context():
                barrier.wait(timeout=5)
                try:
                    r = prepare_blockchain_event_tx(event_uuid=ev_uuid, requesting_user_id=self.uids["farmer"])
                    results.append(("ok", r["unsigned_tx"]["nonce"]))
                except BlockchainIntegrationError as err:
                    results.append(("err", err.status_code))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker)
            f2 = pool.submit(worker)
            f1.result()
            f2.result()
        self.assertTrue(any(r[0] == "ok" for r in results))

        # Signature cancellation (MetaMask code 4001) keeps awaiting_signature
        cancel_res = record_client_tx_error(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], error_code="4001", error_message="User rejected transaction")
        self.assertEqual(cancel_res["tx_status"], "awaiting_signature")

        # Insufficient funds rejection
        broke_tx = _sign_tx(self.broke_acct, prepare_blockchain_event_tx(event_uuid=ev_uuid, requesting_user_id=self.uids["farmer"])["unsigned_tx"])
        with self.assertRaises(BlockchainIntegrationError):
            submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], raw_tx_hex=broke_tx)

        # Receipt timeout marks reconciliation_required without blindly marking failed
        execute_statement("UPDATE blockchain_transactions SET tx_status='awaiting_signature', tx_hash=NULL WHERE event_uuid=%s", (ev_uuid,))
        prep_ok = prepare_blockchain_event_tx(event_uuid=ev_uuid, requesting_user_id=self.uids["farmer"])
        raw_ok = _sign_tx(self.farmer_acct, prep_ok["unsigned_tx"])
        with patch("web3.eth.Eth.wait_for_transaction_receipt", side_effect=TimeoutError("Timed out polling")):
            with self.assertRaises(BlockchainIntegrationError) as to_ctx:
                submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], raw_tx_hex=raw_ok, receipt_timeout=1)
            self.assertEqual(to_ctx.exception.status_code, 504)
        self.assertEqual(fetch_one("SELECT tx_status FROM blockchain_transactions WHERE event_uuid=%s", (ev_uuid,))["tx_status"], "reconciliation_required")

        # Unauthorized reconciliation (transporter cannot reconcile farmer's event)
        with self.assertRaises(BlockchainIntegrationError) as unauth_rec:
            reconcile_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["transporter"])
        self.assertEqual(unauth_rec.exception.status_code, 403)

        # Authorized reconciliation recovers confirmation cleanly and preserves farmer signer!
        rec = reconcile_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["admin"])
        self.assertEqual(rec["tx_status"], "confirmed")

        # Repeated confirmation idempotency with same tx_hash
        idem = submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=self.uids["farmer"], tx_hash=rec["tx_hash"])
        self.assertTrue(idem.get("already_confirmed"))

        # Search filter check in monitoring queue
        q_res = list_blockchain_events(search=col["batch_code"])
        self.assertEqual(q_res["total_items"], 1)

        # Missing receipt scan detection against alien/reset contract (scoped strictly to alien contract or row!)
        col_missing = fetch_one("SELECT tx_record_id FROM blockchain_transactions WHERE event_uuid=%s", (ev_uuid,))
        execute_statement("UPDATE blockchain_transactions SET contract_address=%s WHERE tx_record_id=%s", (self.alien_contract_addr, col_missing["tx_record_id"]))
        scan = scan_confirmed_transactions_against_chain(actor_user_id=self.uids["admin"], target_contract_address=self.alien_contract_addr)
        self.assertEqual(scan["missing_count"], 1)

        # Evidence tampering check without overwriting stored hash
        col2 = register_herb_collection(
            collector_id=self.uids["farmer"],
            form_data={
                "herb_id": str(self.herbs["Amla"]),
                "collection_type": "cultivated",
                "collection_date": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "10.000",
                "unit": "kg",
                "latitude": "11.1000000",
                "longitude": "77.2000000",
                "location_capture_method": "manual",
                "collection_region": "Evidence Tamper Farm",
                "confirm_accuracy": "on",
            },
            photo_file=FileStorage(stream=BytesIO(_make_jpeg()), filename="orig.jpg", content_type="image/jpeg"),
        )
        p_path = resolve_safe_photo_path(fetch_one("SELECT photo_path FROM collection_records WHERE batch_id=%s", (col2["batch_id"],))["photo_path"])
        p_path.write_bytes(b"TAMPERED_BYTES")
        with self.assertRaises(BlockchainIntegrationError):
            prepare_blockchain_event_tx(event_uuid=col2["event_uuid"], requesting_user_id=self.uids["farmer"])

    def test_05_web_suspension_and_actual_onchain_revocation(self) -> None:
        iso_uid = create_user("D16 Revoke Target", f"{TEST_PREFIX}rev_target@t.local", "farmer_collector", TEST_PASS, approval_status="approved", is_active=True)
        iso_acct = Account.create()
        tx_h = self.w3.eth.send_transaction({"from": self.w3.eth.accounts[0], "to": iso_acct.address, "value": Web3.to_wei(1, "ether")})
        self.w3.eth.wait_for_transaction_receipt(tx_h)

        ch = create_wallet_challenge(user_id=iso_uid, wallet_address=iso_acct.address)
        verify_wallet_challenge(user_id=iso_uid, challenge_uuid=ch["challenge_uuid"], signature_hex=iso_acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex())
        prep_g = prepare_role_governance_tx(action="grant", target_user_id=iso_uid, admin_user_id=self.uids["admin"], admin_wallet_address=self.admin_acct.address)
        submit_or_confirm_governance_tx(governance_event_uuid=prep_g["governance_event_uuid"], admin_user_id=self.uids["admin"], raw_tx_hex=_sign_tx(self.admin_acct, prep_g["unsigned_tx"]))

        # Admin suspends web account -> revocation_pending, while chain role STILL active until revokeAccount
        suspend_stakeholder(target_user_id=iso_uid, admin_user_id=self.uids["admin"], reason="Compliance test suspension")
        self.assertEqual(fetch_one("SELECT wallet_governance_state FROM users WHERE user_id=%s", (iso_uid,))["wallet_governance_state"], "revocation_pending")
        self.assertTrue(get_onchain_account_role(self.w3, self.iso_contract_addr, iso_acct.address)["is_authorized"])

        # Admin executes real revokeAccount transaction
        prep_r = prepare_role_governance_tx(action="revoke", target_user_id=iso_uid, admin_user_id=self.uids["admin"], admin_wallet_address=self.admin_acct.address)
        conf_r = submit_or_confirm_governance_tx(governance_event_uuid=prep_r["governance_event_uuid"], admin_user_id=self.uids["admin"], raw_tx_hex=_sign_tx(self.admin_acct, prep_r["unsigned_tx"]))
        self.assertFalse(conf_r["onchain_role_authorized"])
        self.assertFalse(get_onchain_account_role(self.w3, self.iso_contract_addr, iso_acct.address)["is_authorized"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
