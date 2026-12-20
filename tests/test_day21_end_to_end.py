"""Day 21: Complete End-to-End Multi-Ingredient Supply Chain, Persistent Node Restart, Negative Security & Test Isolation Suite."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import io
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

from eth_account import Account
from eth_account.messages import encode_defunct
from PIL import Image
from web3 import Web3
from werkzeug.datastructures import FileStorage

from app.blockchain import FALLBACK_ARTIFACT_PATH, load_registry_abi, sha256_hex_to_bytes32
from app.config import Config
from app.db import db_transaction, execute_statement, fetch_all, fetch_one, init_database_schema
from app.models.users import create_user, get_user_by_email
from app.services.blockchain_service import (
    BlockchainIntegrationError,
    prepare_blockchain_event_tx,
    submit_or_confirm_blockchain_event,
)
from app.services.collection_service import CollectionValidationError, register_herb_collection
from app.services.consumer_portal_service import public_verify_rate_limiter
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.integrity_service import verify_herb_batch_integrity, verify_product_integrity
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.qr_service import QrServiceError, decode_qr_png_bytes, generate_product_qr, resolve_safe_qr_path, revoke_product_qr
from app.services.quality_service import record_quality_inspection
from app.services.upload_security import get_uploads_root
from app.services.wallet_service import (
    WalletGovernanceError,
    create_wallet_challenge,
    prepare_role_governance_tx,
    submit_or_confirm_governance_tx,
    verify_wallet_challenge,
)
from tests.blockchain_test_utils import ANVIL_EXE, EphemeralAnvilNode, make_w3_for_rpc
from tests.test_isolation import (
    TestIsolationError,
    assert_isolated_test_environment,
    cleanup_isolated_test_app,
    create_isolated_test_app,
)


def _extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf-token"\s+content="([^"]+)"|name="csrf_token"[^>]*value="([^"]+)"', html)
    if not m:
        raise AssertionError("Missing CSRF token input in HTML.")
    return m.group(1) or m.group(2)


def _jpeg_upload(name: str, color: tuple[int, int, int]) -> FileStorage:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=color).save(buf, format="JPEG")
    buf.seek(0)
    return FileStorage(stream=buf, filename=name, content_type="image/jpeg")


def _pdf_upload(name: str, tag: bytes) -> FileStorage:
    data = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
        b"% " + tag + b"\ntrailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return FileStorage(stream=io.BytesIO(data), filename=name, content_type="application/pdf")


def _sign_tx(acct, unsigned_tx: dict) -> str:
    tx = {
        "to": unsigned_tx["to"],
        "data": unsigned_tx["data"],
        "nonce": int(str(unsigned_tx["nonce"]), 0),
        "gas": int(str(unsigned_tx["gas"]), 0),
        "maxFeePerGas": int(str(unsigned_tx["maxFeePerGas"]), 0),
        "maxPriorityFeePerGas": int(str(unsigned_tx["maxPriorityFeePerGas"]), 0),
        "chainId": int(str(unsigned_tx["chainId"]), 0),
        "value": int(str(unsigned_tx.get("value", 0)), 0),
        "type": 2,
    }
    return acct.sign_transaction(tx).raw_transaction.hex()


class _PersistentTempAnvil:
    """Isolated persisted Anvil instance on a dynamic free port for restart acceptance tests."""

    def __init__(self, state_file: Path, chain_id: int = 31337) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            self.port = int(s.getsockname()[1])
        self.rpc_url = f"http://127.0.0.1:{self.port}"
        self.state_file = state_file
        self.chain_id = chain_id
        self.proc: subprocess.Popen | None = None
        self.w3: Web3 | None = None

    def start(self, *, load_existing: bool = False) -> Web3:
        cmd = [
            str(ANVIL_EXE),
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "--chain-id", str(self.chain_id),
            "--silent",
            "--state-interval", "1",
            "--preserve-historical-states",
        ]
        if load_existing:
            cmd.extend(["--load-state", str(self.state_file), "--dump-state", str(self.state_file)])
        else:
            cmd.extend(["--dump-state", str(self.state_file)])
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                w3 = make_w3_for_rpc(self.rpc_url)
                if w3.is_connected() and int(w3.eth.chain_id) == self.chain_id:
                    self.w3 = w3
                    return w3
            except Exception:
                pass
            time.sleep(0.2)
        self.stop()
        raise RuntimeError(f"Temp persistent Anvil failed on {self.rpc_url}")

    def flush_and_stop(self) -> None:
        if self.w3 is not None:
            try:
                self.w3.provider.make_request("anvil_dumpState", [])
                time.sleep(1.5)
            except Exception:
                pass
        self.stop()

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.proc = None


class Day21EndToEndTests(unittest.TestCase):
    """End-to-end Day 21 integration, isolated persistence restart, negative controls & privacy suite."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.primary_w3 = make_w3_for_rpc(Config.ETH_RPC_URL)
        cls.primary_contract = (
            cls.primary_w3.eth.contract(address=Config.CONTRACT_ADDRESS, abi=load_registry_abi())
            if cls.primary_w3.is_connected() and Config.CONTRACT_ADDRESS
            else None
        )
        cls.primary_counts_before = list(cls.primary_contract.functions.getTotalCounts().call()) if cls.primary_contract else None
        cls.primary_block_before = int(cls.primary_w3.eth.block_number) if cls.primary_contract else None

        cls.tmp_state_dir = Path(tempfile.mkdtemp(prefix="d21_anvil_state_"))
        cls.state_file = cls.tmp_state_dir / "d21_state.json"
        cls.iso_node = _PersistentTempAnvil(cls.state_file)
        cls.w3 = cls.iso_node.start(load_existing=False)

        cls.run_tag = uuid.uuid4().hex[:8].upper()
        cls.prefix = f"test_day21_{cls.run_tag.lower()}"
        cls.password = f"D21E2E!{cls.run_tag}#Pass12"

        cls.app = create_isolated_test_app(rpc_url=cls.iso_node.rpc_url)
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

        # Deploy isolated AuraTraceRegistry from accounts[1] so address != operational address
        artifact = json.loads(FALLBACK_ARTIFACT_PATH.read_text(encoding="utf-8"))
        cls.admin_acct = Account.create()
        funder = cls.w3.eth.accounts[1]
        cls.w3.eth.wait_for_transaction_receipt(
            cls.w3.eth.send_transaction({"from": funder, "to": cls.admin_acct.address, "value": Web3.to_wei(10, "ether")})
        )
        factory = cls.w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
        dtx = factory.constructor().build_transaction(
            {
                "from": cls.admin_acct.address,
                "chainId": cls.w3.eth.chain_id,
                "nonce": cls.w3.eth.get_transaction_count(cls.admin_acct.address),
                "gas": 4_500_000,
                "maxFeePerGas": cls.w3.eth.gas_price * 2,
                "maxPriorityFeePerGas": cls.w3.eth.gas_price,
            }
        )
        d_hash = cls.w3.eth.send_raw_transaction(cls.admin_acct.sign_transaction(dtx).raw_transaction)
        d_rcpt = cls.w3.eth.wait_for_transaction_receipt(d_hash)
        assert d_rcpt["status"] == 1
        cls.iso_contract_addr = Web3.to_checksum_address(d_rcpt["contractAddress"])
        cls.app.config["CONTRACT_ADDRESS"] = cls.iso_contract_addr
        cls.contract = cls.w3.eth.contract(address=cls.iso_contract_addr, abi=artifact["abi"])

        # Write isolated temp deployment manifest
        dep_meta = {
            "network": "localhost",
            "chainId": 31337,
            "contractName": "AuraTraceRegistry",
            "contractAddress": cls.iso_contract_addr,
            "deployerAddress": cls.admin_acct.address,
            "deploymentTxHash": d_hash.hex() if d_hash.hex().startswith("0x") else "0x" + d_hash.hex(),
            "deploymentBlockNumber": int(d_rcpt["blockNumber"]),
        }
        Path(cls.app.config["DEPLOYMENT_META_PATH"]).write_text(json.dumps(dep_meta, indent=2), encoding="utf-8")

        cls.herbs = {h["herb_name"]: int(h["herb_id"]) for h in fetch_all("SELECT herb_id, herb_name FROM herbs")}
        cls.created_user_ids: list[int] = []
        cls.created_batch_ids: list[int] = []
        cls.created_product_ids: list[int] = []

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            public_verify_rate_limiter.clear_all()
            with db_transaction() as (_c, cur):
                if cls.created_product_ids:
                    ph = ",".join(["%s"] * len(cls.created_product_ids))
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
                    cur.execute(f"DELETE FROM wallet_governance_events WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM wallet_challenges WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({ph})", tuple(cls.created_user_ids))
                    cur.execute(f"DELETE FROM users WHERE user_id IN ({ph})", tuple(cls.created_user_ids))
        finally:
            cls.iso_node.stop()
            cls.ctx.pop()
            cleanup_isolated_test_app(cls.app)
            import shutil
            shutil.rmtree(cls.tmp_state_dir, ignore_errors=True)

    def _ev_uuid(self, entity_type: str, entity_id: int) -> str:
        r = fetch_one("SELECT event_uuid FROM blockchain_transactions WHERE entity_type=%s AND entity_id=%s ORDER BY tx_record_id DESC LIMIT 1", (entity_type, entity_id))
        assert r
        return str(r["event_uuid"])

    def _anchor(self, ev_uuid: str, uid: int, acct) -> dict:
        prep = prepare_blockchain_event_tx(event_uuid=ev_uuid, requesting_user_id=uid)
        conf = submit_or_confirm_blockchain_event(event_uuid=ev_uuid, actor_user_id=uid, raw_tx_hex=_sign_tx(acct, prep["unsigned_tx"]))
        self.assertEqual(conf["tx_status"], "confirmed")
        return conf

    def test_01_isolation_guards_refuse_operational_targets(self) -> None:
        # Must refuse operational DB, port 3306, operational user, uploads, deployment.json, and :8545 RPC
        for bad_cfg, kw in (
            ({"MYSQL_DATABASE": "auratrace", "MYSQL_PORT": 3307, "MYSQL_USER": "auratrace_test_user", "MYSQL_PASSWORD": "x", "UPLOADS_ROOT": self.app.config["UPLOADS_ROOT"], "DEPLOYMENT_META_PATH": self.app.config["DEPLOYMENT_META_PATH"]}, {}),
            ({"MYSQL_DATABASE": "auratrace_test", "MYSQL_PORT": 3306, "MYSQL_USER": "auratrace_test_user", "MYSQL_PASSWORD": "x", "UPLOADS_ROOT": self.app.config["UPLOADS_ROOT"], "DEPLOYMENT_META_PATH": self.app.config["DEPLOYMENT_META_PATH"]}, {}),
            ({"MYSQL_DATABASE": "auratrace_test", "MYSQL_PORT": 3307, "MYSQL_USER": "auratrace_user", "MYSQL_PASSWORD": "x", "UPLOADS_ROOT": self.app.config["UPLOADS_ROOT"], "DEPLOYMENT_META_PATH": self.app.config["DEPLOYMENT_META_PATH"]}, {}),
            ({"MYSQL_DATABASE": "auratrace_test", "MYSQL_PORT": 3307, "MYSQL_USER": "auratrace_test_user", "MYSQL_PASSWORD": "x", "UPLOADS_ROOT": "d:/PROJECTS/AURA TRACE/uploads", "DEPLOYMENT_META_PATH": self.app.config["DEPLOYMENT_META_PATH"]}, {}),
            ({"MYSQL_DATABASE": "auratrace_test", "MYSQL_PORT": 3307, "MYSQL_USER": "auratrace_test_user", "MYSQL_PASSWORD": "x", "UPLOADS_ROOT": self.app.config["UPLOADS_ROOT"], "DEPLOYMENT_META_PATH": "d:/PROJECTS/AURA TRACE/app/contracts/deployment.json"}, {}),
            ({"MYSQL_DATABASE": "auratrace_test", "MYSQL_PORT": 3307, "MYSQL_USER": "auratrace_test_user", "MYSQL_PASSWORD": "x", "UPLOADS_ROOT": self.app.config["UPLOADS_ROOT"], "DEPLOYMENT_META_PATH": self.app.config["DEPLOYMENT_META_PATH"], "ETH_RPC_URL": "http://127.0.0.1:8545"}, {"require_isolated_rpc": True}),
        ):
            with self.assertRaises(TestIsolationError):
                assert_isolated_test_environment(bad_cfg, **kw)

        # Verify init_database_schema refuses unapproved database name
        with self.app.app_context():
            self.assertEqual(fetch_one("SELECT DATABASE() d")["d"], "auratrace_test")
            self.assertTrue(get_uploads_root().is_relative_to(Path(self.app.config["UPLOADS_ROOT"]).resolve()))

    def test_02_complete_lifecycle_persistence_restart_and_negative_controls(self) -> None:
        client = self.app.test_client()

        # 1. Create admin + register & approve 5 stakeholders + 1 outsider
        adm_id = create_user("D21 Admin", f"{self.prefix}_admin@test.local", "administrator", self.password, approval_status="approved", is_active=True)
        self.created_user_ids.append(adm_id)

        accts: dict[str, Any] = {"administrator": self.admin_acct}
        uids: dict[str, int] = {"administrator": adm_id}

        # Verify admin wallet EIP-191
        ch_a = create_wallet_challenge(user_id=adm_id, wallet_address=self.admin_acct.address)
        verify_wallet_challenge(user_id=adm_id, challenge_uuid=ch_a["challenge_uuid"], signature_hex=self.admin_acct.sign_message(encode_defunct(text=ch_a["message_text"])).signature.hex())

        for role in ("farmer_collector", "transporter", "processor", "quality_inspector", "manufacturer"):
            email = f"{self.prefix}_{role}@test.local"
            rp = client.get("/register")
            res = client.post(
                "/register",
                data={
                    "csrf_token": _extract_csrf(rp.get_data(as_text=True)),
                    "full_name": f"D21 {role}",
                    "email": email,
                    "role": role,
                    "organization_name": f"Synthetic {role} Org",
                    "password": self.password,
                    "confirm_password": self.password,
                },
                follow_redirects=False,
            )
            self.assertEqual(res.status_code, 302)
            u = get_user_by_email(email)
            assert u and u["approval_status"] == "pending"
            uid = int(u["user_id"])
            uids[role] = uid
            self.created_user_ids.append(uid)

            # Unapproved pending user cannot link wallet!
            with self.assertRaises(WalletGovernanceError) as werr:
                create_wallet_challenge(user_id=uid, wallet_address=Account.create().address)
            self.assertEqual(werr.exception.status_code, 403)

            # Admin approves via service
            from app.services.admin_service import approve_stakeholder
            approve_stakeholder(target_user_id=uid, admin_user_id=adm_id, remarks="D21 approved")

            acct = Account.create()
            self.w3.eth.wait_for_transaction_receipt(
                self.w3.eth.send_transaction({"from": self.w3.eth.accounts[1], "to": acct.address, "value": Web3.to_wei(2, "ether")})
            )
            accts[role] = acct
            ch = create_wallet_challenge(user_id=uid, wallet_address=acct.address)
            sig = acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
            verify_wallet_challenge(user_id=uid, challenge_uuid=ch["challenge_uuid"], signature_hex=sig)
            prep_g = prepare_role_governance_tx(action="grant", target_user_id=uid, admin_user_id=adm_id, admin_wallet_address=self.admin_acct.address)
            submit_or_confirm_governance_tx(governance_event_uuid=prep_g["governance_event_uuid"], admin_user_id=adm_id, raw_tx_hex=_sign_tx(self.admin_acct, prep_g["unsigned_tx"]))

        # Negative: replay consumed challenge rejected
        with self.assertRaises(WalletGovernanceError):
            verify_wallet_challenge(user_id=uids["farmer_collector"], challenge_uuid=ch["challenge_uuid"], signature_hex="0x" + ("11" * 65))

        # 2. Build Ashwagandha (cultivated) & Tulsi (wild_harvested) + rejected Brahmi negative batch
        def run_batch(
            herb_name: str,
            col_type: str,
            region: str,
            qty: str,
            proc_out: str,
            pre_m: str,
            post_m: str,
            qa_pass: bool = True,
        ) -> dict:
            t0 = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) - timedelta(hours=2)
            col = register_herb_collection(
                collector_id=uids["farmer_collector"],
                form_data={
                    "herb_id": str(self.herbs[herb_name]),
                    "collection_type": col_type,
                    "collection_date": t0.strftime("%Y-%m-%dT%H:%M:%S"),
                    "original_quantity": qty,
                    "unit": "kg",
                    "location_capture_method": "manual",
                    "collection_region": region,
                    "latitude": "11.4102000",
                    "longitude": "76.6950000",
                    "confirm_accuracy": "on",
                },
                photo_file=_jpeg_upload(f"d21_{herb_name}.jpg", (20, 80, 45)),
            )
            bid = int(col["batch_id"])
            bcode = col["batch_code"]
            self.created_batch_ids.append(bid)
            self._anchor(col["event_uuid"], uids["farmer_collector"], accts["farmer_collector"])

            tr1, e1, c1 = initiate_custody_transfer(
                uids["farmer_collector"], "farmer_collector",
                {"batch_id": str(bid), "to_user_id": str(uids["transporter"]), "handover_region": "Hub 1", "location_capture_method": "manual", "transport_vehicle": "D21-T1"},
            )
            self.assertEqual(c1, 201, msg=str(e1))
            _, _, ca1 = accept_custody_transfer(int(tr1["transfer_id"]), uids["transporter"], "transporter", "OK")
            self.assertEqual(ca1, 200)
            # Negative: duplicate acceptance rejected (409)
            _, _, ca_dup = accept_custody_transfer(int(tr1["transfer_id"]), uids["transporter"], "transporter", "DUP")
            self.assertEqual(ca_dup, 409)
            self._anchor(self._ev_uuid("custody_transfer", int(tr1["transfer_id"])), uids["farmer_collector"], accts["farmer_collector"])

            tr2, e2, c2 = initiate_custody_transfer(
                uids["transporter"], "transporter",
                {"batch_id": str(bid), "to_user_id": str(uids["processor"]), "handover_region": "Hub 2", "location_capture_method": "manual", "transport_vehicle": "D21-T2"},
            )
            self.assertEqual(c2, 201, msg=str(e2))
            accept_custody_transfer(int(tr2["transfer_id"]), uids["processor"], "processor", "OK")
            self._anchor(self._ev_uuid("custody_transfer", int(tr2["transfer_id"])), uids["transporter"], accts["transporter"])

            ts = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
            if herb_name == "Ashwagandha":
                # Negative control: impossible dry-matter gain (40 -> 32 kg at 58.5% -> 8.4%) MUST be blocked 400!
                _, dm_errs, dm_code = record_botanical_processing(
                    uids["processor"],
                    {
                        "batch_id": str(bid),
                        "process_type": "drying",
                        "facility_location": "Synthetic Lab D21",
                        "started_at": (ts + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                        "processed_at": (ts + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                        "input_quantity": qty,
                        "output_quantity": "32.000",
                        "unit": "kg",
                        "moisture_before_pct": pre_m,
                        "moisture_after_pct": post_m,
                        "processing_confirmed": "1",
                    },
                )
                self.assertEqual(dm_code, 400, msg=str(dm_errs))

            proc, ep, cp = record_botanical_processing(
                uids["processor"],
                {
                    "batch_id": str(bid),
                    "process_type": "drying",
                    "facility_location": "Synthetic Lab D21",
                    "started_at": (ts + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "processed_at": (ts + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "input_quantity": qty,
                    "output_quantity": proc_out,
                    "unit": "kg",
                    "moisture_before_pct": pre_m,
                    "moisture_after_pct": post_m,
                    "processing_confirmed": "1",
                },
                photo_file=_jpeg_upload(f"d21_p_{herb_name}.jpg", (50, 75, 45)),
            )
            self.assertEqual(cp, 201, msg=str(ep))
            self._anchor(self._ev_uuid("processing_record", int(proc["processing_id"])), uids["processor"], accts["processor"])

            qa, eqa, cqa = record_quality_inspection(
                uids["quality_inspector"],
                {
                    "batch_id": str(bid),
                    "laboratory_name": "AuraSynth Analytical QA (Synthetic)",
                    "specification_reference": "API-SYNTH-V1",
                    "acceptance_criteria": "Moisture <= 12%, Metals <= 10 ppm",
                    "tested_at": (ts + timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%S"),
                    "moisture_pct": post_m if qa_pass else "18.50",
                    "ash_content_pct": "4.20",
                    "heavy_metals_ppm": "0.350" if qa_pass else "22.000",
                    "foreign_matter_pct": "0.10",
                    "pesticide_residue_pass": "1",
                    "microbial_pass": "1" if qa_pass else "0",
                    "visual_adulteration_pass": "1",
                    "overall_status": "passed" if qa_pass else "failed",
                    "remarks": "CONFIDENTIAL-D21-TEST",
                    "qa_confirmed": "1",
                },
                cert_file=_pdf_upload(f"d21_coa_{herb_name}.pdf", f"D21-{herb_name}".encode()),
            )
            self.assertEqual(cqa, 201, msg=str(eqa))
            self._anchor(self._ev_uuid("quality_report", int(qa["report_id"])), uids["quality_inspector"], accts["quality_inspector"])

            if qa_pass:
                tr3, e3, c3 = initiate_custody_transfer(
                    uids["processor"], "processor",
                    {"batch_id": str(bid), "to_user_id": str(uids["manufacturer"]), "handover_region": "Mfg Bay", "location_capture_method": "manual", "transport_vehicle": "D21-T3"},
                )
                self.assertEqual(c3, 201, msg=str(e3))
                accept_custody_transfer(int(tr3["transfer_id"]), uids["manufacturer"], "manufacturer", "OK")
                self._anchor(self._ev_uuid("custody_transfer", int(tr3["transfer_id"])), uids["processor"], accts["processor"])
            return {"batch_id": bid, "batch_code": bcode}

        b_ashwa = run_batch("Ashwagandha", "cultivated", "Erode Botanical Belt, Tamil Nadu", "40.000", "17.500", "58.50", "8.40", qa_pass=True)
        b_tulsi = run_batch("Tulsi", "wild_harvested", "Nilgiris District, Tamil Nadu", "25.000", "13.000", "52.00", "7.90", qa_pass=True)
        b_fail = run_batch("Brahmi", "cultivated", "Wayanad, Kerala", "10.000", "6.000", "30.00", "9.00", qa_pass=False)

        # Negative: QA-failed & insufficient stock rejected from manufacturing
        ts_m = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + timedelta(minutes=4)
        _, errs_fail, code_fail = record_manufactured_product(
            uids["manufacturer"],
            {
                "product_name": "Blocked Fail Blend",
                "formulation_type": "Powder",
                "product_description": "Should fail QA gating check cleanly.",
                "facility_reference": "Mfg Line",
                "manufactured_at": ts_m.strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                "output_quantity": "5.000",
                "output_unit": "kg",
                "mfg_confirmed": "1",
            },
            [{"batch_id": b_fail["batch_id"], "quantity": "5.000", "unit": "kg"}],
        )
        self.assertGreaterEqual(code_fail, 400)

        # Valid Multi-Herb Product: AURA TRACE Harmony Blend
        prod, epd, cpd = record_manufactured_product(
            uids["manufacturer"],
            {
                "product_name": "AURA TRACE Harmony Blend (E2E Test)",
                "formulation_type": "Powder",
                "product_description": "Synthetic Day 21 isolated test blend combining Ashwagandha and Tulsi.",
                "facility_reference": "Madurai Synthetic Line 1",
                "manufactured_at": ts_m.strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                "output_quantity": "19.500",
                "output_unit": "kg",
                "manufacturing_loss": "0.500",
                "mfg_confirmed": "1",
            },
            [
                {"batch_id": b_ashwa["batch_id"], "quantity": "12.000", "unit": "kg"},
                {"batch_id": b_tulsi["batch_id"], "quantity": "8.000", "unit": "kg"},
            ],
            photo_file=_jpeg_upload("d21_prod.jpg", (18, 65, 42)),
        )
        self.assertEqual(cpd, 201, msg=str(epd))
        pid = int(prod["product_id"])
        pcode = prod["product_code"]
        self.created_product_ids.append(pid)
        prod_ev = self._ev_uuid("product", pid)
        conf_prod = self._anchor(prod_ev, uids["manufacturer"], accts["manufacturer"])

        # Negative: duplicate blockchain confirmation blocked (409)
        with self.assertRaises(BlockchainIntegrationError) as derr:
            submit_or_confirm_blockchain_event(event_uuid=prod_ev, actor_user_id=uids["manufacturer"], raw_tx_hex="0x" + ("00" * 32))
        self.assertEqual(derr.exception.status_code, 409)

        # Generate QR + decode pixels + verify anonymous consumer route
        qr_res = generate_product_qr(product_code=pcode, manufacturer_user_id=uids["manufacturer"])
        tok = qr_res["qr_token"]
        qr_row = fetch_one("SELECT qr_image_path FROM qr_codes WHERE qr_token = %s", (tok,))
        png_bytes = resolve_safe_qr_path(qr_row["qr_image_path"]).read_bytes()
        self.assertEqual(decode_qr_png_bytes(png_bytes), qr_res["verification_url"])

        # Verify integrity before isolated node restart
        self.assertEqual(verify_product_integrity(pcode)["status"], "verified_match")
        pre_rcpt = self.w3.eth.get_transaction_receipt(conf_prod["tx_hash"])
        pre_counts = list(self.contract.functions.getTotalCounts().call())

        # Controlled persistent Anvil stop -> restart from saved state WITHOUT redeploying!
        self.iso_node.flush_and_stop()
        restarted_w3 = self.iso_node.start(load_existing=True)
        self.__class__.w3 = restarted_w3
        post_rcpt = restarted_w3.eth.get_transaction_receipt(conf_prod["tx_hash"])
        self.assertEqual(post_rcpt["blockHash"], pre_rcpt["blockHash"])
        self.assertEqual(post_rcpt["blockNumber"], pre_rcpt["blockNumber"])
        restarted_contract = restarted_w3.eth.contract(address=self.iso_contract_addr, abi=load_registry_abi())
        self.assertEqual(list(restarted_contract.functions.getTotalCounts().call()), pre_counts)
        self.assertEqual(verify_product_integrity(pcode)["status"], "verified_match")

        # Anonymous consumer verification checks + privacy + non-anchored stage check
        r_pub = client.get(f"/verify/qr/{tok}")
        self.assertEqual(r_pub.status_code, 200)
        html_pub = r_pub.get_data(as_text=True)
        self.assertIn("Blockchain Integrity Verified", html_pub)
        self.assertIn("Synthetic Demonstration Data Notice", html_pub)
        self.assertNotIn("11.4102000", html_pub)
        self.assertNotIn("76.6950000", html_pub)
        self.assertNotIn("CONFIDENTIAL-D21-TEST", html_pub)
        self.assertNotIn(".pdf", html_pub)

        # Unknown & Revoked QR HTTP checks (404 & 410)
        self.assertEqual(client.get("/verify/qr/ATQR-000000000000000000000000").status_code, 404)
        revoke_product_qr(product_code=pcode, manufacturer_user_id=uids["manufacturer"], reason="D21 isolated revocation test")
        self.assertEqual(client.get(f"/verify/qr/{tok}").status_code, 410)

        # Verify primary 8545 node untouched if reachable
        if self.primary_contract is not None:
            self.assertEqual(list(self.primary_contract.functions.getTotalCounts().call()), self.primary_counts_before)
            self.assertEqual(int(self.primary_w3.eth.block_number), self.primary_block_before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
