"""Day 15 automated tests for Web3 integration, wallet governance, EIP-191 proof, dependency ordering, integrity verification, and local Ethereum transactions."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
import re
import unittest

from eth_account import Account
from eth_account.messages import encode_defunct
from PIL import Image
from werkzeug.datastructures import FileStorage
from web3 import Web3

from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app
from app.auth.rate_limit import login_rate_limiter
from app.blockchain import (
    FALLBACK_ARTIFACT_PATH,
    ROLE_ENUM_MAP,
    get_onchain_account_role,
    get_web3_client,
    sha256_hex_to_bytes32,
)
from app.db import db_transaction, execute_statement, fetch_all, fetch_one, init_database_schema
from app.models import create_user
from app.services.admin_service import suspend_stakeholder
from app.services.blockchain_service import (
    BlockchainIntegrationError,
    evaluate_event_prerequisites,
    get_blockchain_event_detail,
    get_blockchain_overview,
    prepare_blockchain_event_tx,
    reconcile_blockchain_event,
    submit_or_confirm_blockchain_event,
    verify_and_record_deployment,
)
from app.services.catalog_service import seed_botanical_catalog
from app.services.collection_service import register_herb_collection
from app.services.custody_service import accept_custody_transfer, initiate_custody_transfer
from app.services.manufacturing_service import record_manufactured_product
from app.services.processing_service import record_botanical_processing
from app.services.quality_service import record_quality_inspection
from app.services.upload_security import get_uploads_root, resolve_safe_photo_path
from app.services.wallet_service import (
    WalletGovernanceError,
    create_wallet_challenge,
    prepare_role_governance_tx,
    submit_or_confirm_governance_tx,
    sync_user_onchain_role,
    unlink_user_wallet,
    verify_wallet_challenge,
)

TEST_PREFIX = "test_day15_"
TEST_PASSWORD = "Web3Gov!Strong2026"
CSRF_RE = re.compile(rb'name="csrf_token"[^>]*value="([^"]+)"')
CSRF_META_RE = re.compile(rb'<meta name="csrf-token" content="([^"]+)"')


def _extract_csrf(html: bytes) -> str:
    m = CSRF_RE.search(html) or CSRF_META_RE.search(html)
    if not m:
        raise AssertionError("Missing CSRF token in rendered HTML.")
    return m.group(1).decode("utf-8")


def _make_jpeg_bytes() -> bytes:
    img = Image.new("RGB", (64, 64), color=(25, 78, 48))
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _make_valid_pdf_bytes() -> bytes:
    return (
        "%PDF-1.4\n"
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        "2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        "3 0 obj\n<< /Type /Page /Parent 2 0 R >>\nendobj\n"
        "%%EOF\n"
    ).encode("ascii")


def _sign_unsigned_tx(acct, unsigned_tx: dict) -> str:
    """Sign server-prepared unsigned tx locally in test memory (zero keys in DB/HTTP)."""
    tx_dict = {
        "to": unsigned_tx["to"],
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
    signed = acct.sign_transaction(tx_dict)
    raw = signed.raw_transaction.hex()
    return raw if raw.startswith("0x") else "0x" + raw


def _cleanup_test_day15_data(isolated_contract_addr: str | None = None) -> None:
    """Remove clearly marked test_day15_ DB records and temporary test uploads."""
    # Collect uploaded paths before deleting rows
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
            "DELETE bt FROM blockchain_transactions bt "
            "JOIN herb_batches hb ON hb.batch_code = bt.batch_code "
            "JOIN users u ON u.user_id = hb.collector_id "
            "WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE bt FROM blockchain_transactions bt "
            "JOIN products p ON p.product_code = bt.batch_code "
            "JOIN users u ON u.user_id = p.manufacturer_id "
            "WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE pi FROM product_ingredients pi "
            "JOIN products p ON p.product_id = pi.product_id "
            "JOIN users u ON u.user_id = p.manufacturer_id "
            "WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE p FROM products p JOIN users u ON u.user_id = p.manufacturer_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE qr FROM quality_reports qr "
            "JOIN herb_batches hb ON hb.batch_id = qr.batch_id "
            "JOIN users u ON u.user_id = hb.collector_id "
            "WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE pr FROM processing_records pr "
            "JOIN herb_batches hb ON hb.batch_id = pr.batch_id "
            "JOIN users u ON u.user_id = hb.collector_id "
            "WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE ct FROM custody_transfers ct "
            "JOIN herb_batches hb ON hb.batch_id = ct.batch_id "
            "JOIN users u ON u.user_id = hb.collector_id "
            "WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE cr FROM collection_records cr "
            "JOIN herb_batches hb ON hb.batch_id = cr.batch_id "
            "JOIN users u ON u.user_id = hb.collector_id "
            "WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE hb FROM herb_batches hb JOIN users u ON u.user_id = hb.collector_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE wge FROM wallet_governance_events wge JOIN users u ON u.user_id = wge.user_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE wc FROM wallet_challenges wc JOIN users u ON u.user_id = wc.user_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute(
            "DELETE al FROM audit_logs al JOIN users u ON u.user_id = al.actor_user_id WHERE u.email LIKE %s",
            (f"{TEST_PREFIX}%",),
        )
        cur.execute("DELETE FROM users WHERE email LIKE %s", (f"{TEST_PREFIX}%",))
        cur.execute("DELETE FROM blockchain_deployments WHERE notes LIKE %s", ("%test%",))
        if isolated_contract_addr:
            cur.execute("DELETE FROM blockchain_deployments WHERE contract_address = %s", (isolated_contract_addr,))


class Day15BlockchainIntegrationTests(unittest.TestCase):
    """End-to-end verification of Day 15 Web3 governance, EIP-191 signatures, and live chain anchoring."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_isolated_test_app()
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        init_database_schema(allow_test_db=True)
        seed_botanical_catalog()
        cls.orig_contract_addr = cls.app.config["CONTRACT_ADDRESS"]
        cls.orig_rpc_url = cls.app.config["ETH_RPC_URL"]
        prev_active = fetch_one("SELECT deployment_id FROM blockchain_deployments WHERE is_active = 1 ORDER BY deployment_id DESC LIMIT 1")
        cls.orig_active_deployment_id = int(prev_active["deployment_id"]) if prev_active else None
        max_dep = fetch_one("SELECT COALESCE(MAX(deployment_id), 0) AS mx FROM blockchain_deployments")
        cls.orig_max_deployment_id = int(max_dep["mx"]) if max_dep else 0

        _cleanup_test_day15_data()
        login_rate_limiter._attempts.clear()

        # Boot a dedicated ephemeral test Anvil node on a free loopback port so
        # Day 15 tests never write transactions or mutate state on primary 8545.
        from tests.blockchain_test_utils import EphemeralAnvilNode
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        cls.app.config["ETH_RPC_URL"] = cls.ephemeral_rpc.rpc_url
        cls.w3 = cls.ephemeral_rpc.w3
        assert cls.w3 is not None and cls.w3.is_connected()

        artifact = json.loads(FALLBACK_ARTIFACT_PATH.read_text(encoding="utf-8"))
        # Hardhat default deployer #0 funds ephemeral test wallets created strictly in test memory
        cls.admin_acct = Account.create()
        cls.farmer_acct = Account.create()
        cls.transporter_acct = Account.create()
        cls.processor_acct = Account.create()
        cls.inspector_acct = Account.create()
        cls.manufacturer_acct = Account.create()
        cls.stranger_acct = Account.create()

        funder = cls.w3.eth.accounts[0]
        for acct in (
            cls.admin_acct,
            cls.farmer_acct,
            cls.transporter_acct,
            cls.processor_acct,
            cls.inspector_acct,
            cls.manufacturer_acct,
            cls.stranger_acct,
        ):
            tx_h = cls.w3.eth.send_transaction(
                {"from": funder, "to": acct.address, "value": Web3.to_wei(2, "ether")}
            )
            cls.w3.eth.wait_for_transaction_receipt(tx_h)

        # Deploy isolated contract with cls.admin_acct as on-chain deployer Administrator
        factory = cls.w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
        nonce = cls.w3.eth.get_transaction_count(cls.admin_acct.address)
        deploy_tx = factory.constructor().build_transaction(
            {
                "from": cls.admin_acct.address,
                "chainId": cls.w3.eth.chain_id,
                "nonce": nonce,
                "gas": 4_500_000,
                "maxFeePerGas": cls.w3.eth.gas_price * 2,
                "maxPriorityFeePerGas": cls.w3.eth.gas_price,
            }
        )
        signed_deploy = cls.admin_acct.sign_transaction(deploy_tx)
        dep_hash = cls.w3.eth.send_raw_transaction(signed_deploy.raw_transaction)
        dep_receipt = cls.w3.eth.wait_for_transaction_receipt(dep_hash)
        assert dep_receipt["status"] == 1
        cls.isolated_contract_addr = Web3.to_checksum_address(dep_receipt["contractAddress"])
        cls.app.config["CONTRACT_ADDRESS"] = cls.isolated_contract_addr

        # Create active approved DB stakeholder users for full 6-role pipeline
        cls.admin_id = create_user("Admin Gov", f"{TEST_PREFIX}admin@test.local", "administrator", TEST_PASSWORD, approval_status="approved", is_active=True)
        cls.farmer_id = create_user("Farmer Gov", f"{TEST_PREFIX}farmer@test.local", "farmer_collector", TEST_PASSWORD, approval_status="approved", is_active=True)
        cls.transporter_id = create_user("Transporter Gov", f"{TEST_PREFIX}transporter@test.local", "transporter", TEST_PASSWORD, approval_status="approved", is_active=True)
        cls.processor_id = create_user("Processor Gov", f"{TEST_PREFIX}processor@test.local", "processor", TEST_PASSWORD, approval_status="approved", is_active=True)
        cls.inspector_id = create_user("Inspector Gov", f"{TEST_PREFIX}inspector@test.local", "quality_inspector", TEST_PASSWORD, approval_status="approved", is_active=True)
        cls.mfg_id = create_user("Manufacturer Gov", f"{TEST_PREFIX}mfg@test.local", "manufacturer", TEST_PASSWORD, approval_status="approved", is_active=True)
        cls.pending_user_id = create_user("Pending User", f"{TEST_PREFIX}pending@test.local", "farmer_collector", TEST_PASSWORD, approval_status="pending", is_active=True)

        herb = fetch_one("SELECT herb_id FROM herbs WHERE botanical_name = 'Withania somnifera'")
        cls.herb_id = int(herb["herb_id"])
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls) -> None:
        iso_addr = getattr(cls, "isolated_contract_addr", None)
        cls.app.config["CONTRACT_ADDRESS"] = cls.orig_contract_addr
        cls.app.config["ETH_RPC_URL"] = cls.orig_rpc_url
        _cleanup_test_day15_data(isolated_contract_addr=iso_addr)
        # Restore exact prior active deployment_id cleanly instead of inserting new primary snapshot rows
        with db_transaction(dictionary=False) as (_, cur):
            if getattr(cls, "orig_max_deployment_id", None) is not None:
                cur.execute("DELETE FROM blockchain_deployments WHERE deployment_id > %s", (cls.orig_max_deployment_id,))
            if getattr(cls, "orig_active_deployment_id", None) is not None:
                cur.execute(
                    "UPDATE blockchain_deployments SET is_active = CASE WHEN deployment_id = %s THEN 1 ELSE 0 END",
                    (cls.orig_active_deployment_id,),
                )
        if hasattr(cls, "ephemeral_rpc"):
            cls.ephemeral_rpc.stop()
        cls.ctx.pop()
        cleanup_isolated_test_app(cls.app)

    def _login_as(self, app_obj, email: str):
        login_rate_limiter.clear_all()
        client = app_obj.test_client()
        page = client.get("/login")
        csrf = _extract_csrf(page.data)
        res = client.post(
            "/login",
            data={"csrf_token": csrf, "email": email, "password": TEST_PASSWORD},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302, msg=res.data.decode("utf-8", errors="replace")[:400])
        return client

    def _link_verify_and_authorize(self, user_id: int, acct, expected_role: str) -> None:
        ch = create_wallet_challenge(user_id=user_id, wallet_address=acct.address)
        sig = acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
        verify_wallet_challenge(user_id=user_id, challenge_uuid=ch["challenge_uuid"], signature_hex=sig)
        prep = prepare_role_governance_tx(
            action="grant",
            target_user_id=user_id,
            admin_user_id=self.admin_id,
            admin_wallet_address=self.admin_acct.address,
        )
        raw_tx = _sign_unsigned_tx(self.admin_acct, prep["unsigned_tx"])
        conf = submit_or_confirm_governance_tx(
            governance_event_uuid=prep["governance_event_uuid"],
            admin_user_id=self.admin_id,
            raw_tx_hex=raw_tx,
        )
        self.assertEqual(conf["onchain_role_name"], expected_role)
        self.assertTrue(conf["onchain_role_authorized"])

    def test_01_deployment_identity_and_stale_detection(self) -> None:
        dep = verify_and_record_deployment(record_snapshot=True)
        self.assertTrue(dep["connected"])
        self.assertTrue(dep["contract_deployed"])
        self.assertEqual(dep["chain_id"], 31337)
        self.assertEqual(dep["contract_address"], self.isolated_contract_addr)
        self.assertEqual(dep["onchain_admin"], self.admin_acct.address)
        self.assertGreater(dep["bytecode_bytes"], 5000)
        self.assertEqual(len(dep["runtime_bytecode_hash"]), 64)

        # Simulated wrong/stale address must fail cleanly without claiming deployed
        self.app.config["CONTRACT_ADDRESS"] = "0x000000000000000000000000000000000000dEaD"
        try:
            stale = verify_and_record_deployment(record_snapshot=False)
            self.assertFalse(stale["contract_deployed"])
            self.assertTrue(stale["reset_detected"])
        finally:
            self.app.config["CONTRACT_ADDRESS"] = self.isolated_contract_addr

    def test_02_wallet_validation_uniqueness_and_pending_user_block(self) -> None:
        # Invalid & zero addresses rejected
        with self.assertRaises(WalletGovernanceError):
            create_wallet_challenge(user_id=self.farmer_id, wallet_address="not-an-address")
        with self.assertRaises(WalletGovernanceError):
            create_wallet_challenge(user_id=self.farmer_id, wallet_address="0x0000000000000000000000000000000000000000")

        # Pending account cannot bind wallet
        with self.assertRaises(WalletGovernanceError) as ctx:
            create_wallet_challenge(user_id=self.pending_user_id, wallet_address=self.stranger_acct.address)
        self.assertEqual(ctx.exception.status_code, 403)

        # Bind to farmer, verify duplicate binding to transporter fails cleanly (409)
        ch = create_wallet_challenge(user_id=self.farmer_id, wallet_address=self.farmer_acct.address.lower())
        self.assertEqual(ch["wallet_address"], self.farmer_acct.address)  # Checksummed!
        with self.assertRaises(WalletGovernanceError) as dup_ctx:
            create_wallet_challenge(user_id=self.transporter_id, wallet_address=self.farmer_acct.address)
        self.assertEqual(dup_ctx.exception.status_code, 409)

    def test_03_eip191_challenge_replay_expiry_and_mismatch_protection(self) -> None:
        ch = create_wallet_challenge(user_id=self.farmer_id, wallet_address=self.farmer_acct.address)
        self.assertIn(f"User ID: {self.farmer_id}", ch["message_text"])
        self.assertIn(f"Contract: {self.isolated_contract_addr}", ch["message_text"])
        self.assertIn(f"Nonce: {ch['nonce']}", ch["message_text"])

        # Wrong wallet signature must be rejected (403)
        wrong_sig = self.stranger_acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
        with self.assertRaises(WalletGovernanceError) as bad_sig:
            verify_wallet_challenge(user_id=self.farmer_id, challenge_uuid=ch["challenge_uuid"], signature_hex=wrong_sig)
        self.assertEqual(bad_sig.exception.status_code, 403)

        # Wrong user cannot verify farmer's challenge
        good_sig = self.farmer_acct.sign_message(encode_defunct(text=ch["message_text"])).signature.hex()
        with self.assertRaises(WalletGovernanceError) as wrong_user:
            verify_wallet_challenge(user_id=self.transporter_id, challenge_uuid=ch["challenge_uuid"], signature_hex=good_sig)
        self.assertEqual(wrong_user.exception.status_code, 403)

        # Valid farmer signature promotes to ownership_verified
        ver = verify_wallet_challenge(user_id=self.farmer_id, challenge_uuid=ch["challenge_uuid"], signature_hex=good_sig)
        self.assertEqual(ver["wallet_governance_state"], "ownership_verified")

        # Replay of consumed challenge must fail cleanly (409)
        with self.assertRaises(WalletGovernanceError) as replay_ctx:
            verify_wallet_challenge(user_id=self.farmer_id, challenge_uuid=ch["challenge_uuid"], signature_hex=good_sig)
        self.assertEqual(replay_ctx.exception.status_code, 409)

        # Expired challenge rejected (410)
        ch_exp = create_wallet_challenge(user_id=self.transporter_id, wallet_address=self.transporter_acct.address)
        execute_statement(
            "UPDATE wallet_challenges SET expires_at = %s WHERE challenge_uuid = %s",
            (datetime.utcnow() - timedelta(minutes=1), ch_exp["challenge_uuid"]),
        )
        exp_sig = self.transporter_acct.sign_message(encode_defunct(text=ch_exp["message_text"])).signature.hex()
        with self.assertRaises(WalletGovernanceError) as exp_ctx:
            verify_wallet_challenge(user_id=self.transporter_id, challenge_uuid=ch_exp["challenge_uuid"], signature_hex=exp_sig)
        self.assertEqual(exp_ctx.exception.status_code, 410)
        unlink_user_wallet(user_id=self.transporter_id, actor_user_id=self.transporter_id)

    def test_04_role_governance_requires_verified_ownership_and_supports_revoke_on_suspend(self) -> None:
        # Unverified link cannot be authorized on-chain
        create_wallet_challenge(user_id=self.transporter_id, wallet_address=self.transporter_acct.address)
        with self.assertRaises(WalletGovernanceError) as unv_ctx:
            prepare_role_governance_tx(
                action="grant",
                target_user_id=self.transporter_id,
                admin_user_id=self.admin_id,
                admin_wallet_address=self.admin_acct.address,
            )
        self.assertEqual(unv_ctx.exception.status_code, 409)

        # Non-admin signer rejected (403)
        self._link_verify_and_authorize(self.transporter_id, self.transporter_acct, "transporter")
        with self.assertRaises(WalletGovernanceError) as non_adm:
            prepare_role_governance_tx(
                action="revoke",
                target_user_id=self.transporter_id,
                admin_user_id=self.admin_id,
                admin_wallet_address=self.stranger_acct.address,
            )
        self.assertEqual(non_adm.exception.status_code, 403)

        # Suspending user in Flask automatically flags revocation_pending without crashing
        temp_uid = create_user("Temp Suspend", f"{TEST_PREFIX}temp_susp@test.local", "processor", TEST_PASSWORD, approval_status="approved", is_active=True)
        temp_acct = Account.create()
        tx_h = self.w3.eth.send_transaction({"from": self.w3.eth.accounts[0], "to": temp_acct.address, "value": Web3.to_wei(1, "ether")})
        self.w3.eth.wait_for_transaction_receipt(tx_h)
        self._link_verify_and_authorize(temp_uid, temp_acct, "processor")

        suspend_stakeholder(target_user_id=temp_uid, admin_user_id=self.admin_id, reason="Violation suspension check")
        u_row = fetch_one("SELECT is_active, wallet_governance_state FROM users WHERE user_id = %s", (temp_uid,))
        self.assertEqual(u_row["is_active"], 0)
        self.assertEqual(u_row["wallet_governance_state"], "revocation_pending")

        # Admin prepares & submits revokeAccount -> live getAccountRole becomes unauthorized
        prep_rev = prepare_role_governance_tx(
            action="revoke",
            target_user_id=temp_uid,
            admin_user_id=self.admin_id,
            admin_wallet_address=self.admin_acct.address,
        )
        raw_rev = _sign_unsigned_tx(self.admin_acct, prep_rev["unsigned_tx"])
        conf_rev = submit_or_confirm_governance_tx(
            governance_event_uuid=prep_rev["governance_event_uuid"],
            admin_user_id=self.admin_id,
            raw_tx_hex=raw_rev,
        )
        self.assertFalse(conf_rev["onchain_role_authorized"])
        onchain_chk = get_onchain_account_role(self.w3, self.isolated_contract_addr, temp_acct.address)
        self.assertFalse(onchain_chk["is_authorized"])

    def test_05_full_5_role_anchoring_integrity_dependency_privacy_and_reconciliation(self) -> None:
        # Authorize all 5 supply-chain actors honestly after EIP-191 signature proofs
        self._link_verify_and_authorize(self.farmer_id, self.farmer_acct, "farmer_collector")
        self._link_verify_and_authorize(self.transporter_id, self.transporter_acct, "transporter")
        self._link_verify_and_authorize(self.processor_id, self.processor_acct, "processor")
        self._link_verify_and_authorize(self.inspector_id, self.inspector_acct, "quality_inspector")
        self._link_verify_and_authorize(self.mfg_id, self.manufacturer_acct, "manufacturer")

        # 1. Collection registration with private evidence JPEG (EXIF/GPS kept strictly off-chain)
        photo_fs = FileStorage(stream=BytesIO(_make_jpeg_bytes()), filename="harvest.jpg", content_type="image/jpeg")
        col_res = register_herb_collection(
            collector_id=self.farmer_id,
            form_data={
                "herb_id": str(self.herb_id),
                "collection_type": "cultivated",
                "collection_date": (datetime.utcnow() - timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "25.000",
                "unit": "kg",
                "latitude": "11.1234567",
                "longitude": "76.7654321",
                "location_capture_method": "manual",
                "collection_region": "Erode Secret Valley",
                "notes": "Private collector note phone 9999988888",
                "confirm_accuracy": "on",
            },
            photo_file=photo_fs,
        )
        batch_id = int(col_res["batch_id"])
        batch_code = col_res["batch_code"]
        col_ev_uuid = col_res["event_uuid"]

        # 2. Custody Transfer: Farmer -> Transporter -> Processor
        tr1, tr1_errs, tr1_code = initiate_custody_transfer(
            self.farmer_id,
            "farmer_collector",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(self.transporter_id),
                "handover_region": "Erode Hub",
                "location_capture_method": "manual",
                "transport_vehicle": "TN33AB1234",
            },
        )
        self.assertEqual(tr1_code, 201, msg=str(tr1_errs))
        acc1, acc1_errs, acc1_code = accept_custody_transfer(
            int(tr1["transfer_id"]), self.transporter_id, "transporter", "Sealed bag"
        )
        self.assertEqual(acc1_code, 200, msg=str(acc1_errs))
        tr1_ev_uuid = fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type='custody_transfer' AND entity_id=%s",
            (tr1["transfer_id"],),
        )["event_uuid"]

        # Dependency gate test: tr1 MUST be blocked while collection is unconfirmed!
        with self.assertRaises(BlockchainIntegrationError) as dep_blk:
            prepare_blockchain_event_tx(event_uuid=tr1_ev_uuid, requesting_user_id=self.farmer_id)
        self.assertEqual(dep_blk.exception.status_code, 409)
        self.assertTrue(any(b["type"] == "dependency" for b in dep_blk.exception.blockers))

        # Historical actor boundary: transporter CANNOT prepare farmer's collection event!
        with self.assertRaises(BlockchainIntegrationError) as wrong_signer:
            prepare_blockchain_event_tx(event_uuid=col_ev_uuid, requesting_user_id=self.transporter_id)
        self.assertEqual(wrong_signer.exception.status_code, 403)

        # Anchor Collection event (signed by Farmer)
        prep_col = prepare_blockchain_event_tx(event_uuid=col_ev_uuid, requesting_user_id=self.farmer_id)
        raw_col = _sign_unsigned_tx(self.farmer_acct, prep_col["unsigned_tx"])
        conf_col = submit_or_confirm_blockchain_event(event_uuid=col_ev_uuid, actor_user_id=self.farmer_id, raw_tx_hex=raw_col)
        self.assertEqual(conf_col["tx_status"], "confirmed")

        # Anchor Transfer 1 (historical signer MUST be Farmer from_user_id, not Transporter!)
        prep_tr1 = prepare_blockchain_event_tx(event_uuid=tr1_ev_uuid, requesting_user_id=self.farmer_id)
        self.assertEqual(prep_tr1["signer_address"], self.farmer_acct.address)
        raw_tr1 = _sign_unsigned_tx(self.farmer_acct, prep_tr1["unsigned_tx"])
        submit_or_confirm_blockchain_event(event_uuid=tr1_ev_uuid, actor_user_id=self.farmer_id, raw_tx_hex=raw_tr1)

        # Transfer 2: Transporter -> Processor
        tr2, tr2_errs, tr2_code = initiate_custody_transfer(
            self.transporter_id,
            "transporter",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(self.processor_id),
                "handover_region": "Coimbatore Facility",
                "location_capture_method": "manual",
                "transport_vehicle": "TN33AB1234",
            },
        )
        self.assertEqual(tr2_code, 201, msg=str(tr2_errs))
        acc2, acc2_errs, acc2_code = accept_custody_transfer(
            int(tr2["transfer_id"]), self.processor_id, "processor", "Received plant"
        )
        self.assertEqual(acc2_code, 200, msg=str(acc2_errs))
        tr2_ev_uuid = fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type='custody_transfer' AND entity_id=%s",
            (tr2["transfer_id"],),
        )["event_uuid"]
        prep_tr2 = prepare_blockchain_event_tx(event_uuid=tr2_ev_uuid, requesting_user_id=self.transporter_id)
        raw_tr2 = _sign_unsigned_tx(self.transporter_acct, prep_tr2["unsigned_tx"])
        submit_or_confirm_blockchain_event(event_uuid=tr2_ev_uuid, actor_user_id=self.transporter_id, raw_tx_hex=raw_tr2)

        # 3. Processing recorded by Processor (must occur after accepted custody timestamp)
        p_now = datetime.utcnow().replace(microsecond=0)
        proc_at = p_now + timedelta(seconds=2)
        proc_res, proc_errs, proc_code = record_botanical_processing(
            self.processor_id,
            {
                "batch_id": str(batch_id),
                "process_type": "drying",
                "facility_location": "Coimbatore Unit A",
                "started_at": (p_now + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "processed_at": proc_at.strftime("%Y-%m-%dT%H:%M:%S"),
                "output_quantity": "20.000",
                "moisture_before_pct": "62.00",
                "moisture_after_pct": "9.50",
                "processing_confirmed": "1",
            },
        )
        self.assertEqual(proc_code, 201, msg=str(proc_errs))
        proc_ev_uuid = fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type='processing_record' AND entity_id=%s",
            (proc_res["processing_id"],),
        )["event_uuid"]
        prep_proc = prepare_blockchain_event_tx(event_uuid=proc_ev_uuid, requesting_user_id=self.processor_id)
        raw_proc = _sign_unsigned_tx(self.processor_acct, prep_proc["unsigned_tx"])
        submit_or_confirm_blockchain_event(event_uuid=proc_ev_uuid, actor_user_id=self.processor_id, raw_tx_hex=raw_proc)

        # 4. Quality Inspection Pass with PDF certificate (must occur after processing timestamp)
        tested_at = proc_at + timedelta(seconds=1)
        pdf_fs = FileStorage(stream=BytesIO(_make_valid_pdf_bytes()), filename="coa.pdf", content_type="application/pdf")
        qa_res, qa_errs, qa_code = record_quality_inspection(
            self.inspector_id,
            {
                "batch_id": str(batch_id),
                "laboratory_name": "Aura Lab",
                "specification_reference": "API-v2",
                "acceptance_criteria": "Moisture<=12%",
                "tested_at": tested_at.strftime("%Y-%m-%dT%H:%M:%S"),
                "moisture_pct": "8.40",
                "ash_content_pct": "4.20",
                "heavy_metals_ppm": "0.140",
                "foreign_matter_pct": "0.50",
                "pesticide_residue_pass": "1",
                "microbial_pass": "1",
                "visual_adulteration_pass": "1",
                "overall_status": "passed",
                "remarks": "Verified passed COA.",
                "qa_confirmed": "1",
            },
            cert_file=pdf_fs,
        )
        self.assertEqual(qa_code, 201, msg=str(qa_errs))
        qa_ev_uuid = fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type='quality_report' AND entity_id=%s",
            (qa_res["report_id"],),
        )["event_uuid"]
        prep_qa = prepare_blockchain_event_tx(event_uuid=qa_ev_uuid, requesting_user_id=self.inspector_id)
        raw_qa = _sign_unsigned_tx(self.inspector_acct, prep_qa["unsigned_tx"])
        submit_or_confirm_blockchain_event(event_uuid=qa_ev_uuid, actor_user_id=self.inspector_id, raw_tx_hex=raw_qa)

        # 5. Transfer Processor -> Manufacturer + Partial Manufacturing Products 1 & 2
        tr3, tr3_errs, tr3_code = initiate_custody_transfer(
            self.processor_id,
            "processor",
            {
                "batch_id": str(batch_id),
                "to_user_id": str(self.mfg_id),
                "handover_region": "Madurai Mfg",
                "location_capture_method": "manual",
                "transport_vehicle": "TN33MFG99",
            },
        )
        self.assertEqual(tr3_code, 201, msg=str(tr3_errs))
        acc3, acc3_errs, acc3_code = accept_custody_transfer(
            int(tr3["transfer_id"]), self.mfg_id, "manufacturer", "QA batch received"
        )
        self.assertEqual(acc3_code, 200, msg=str(acc3_errs))
        tr3_ev_uuid = fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type='custody_transfer' AND entity_id=%s",
            (tr3["transfer_id"],),
        )["event_uuid"]
        prep_tr3 = prepare_blockchain_event_tx(event_uuid=tr3_ev_uuid, requesting_user_id=self.processor_id)
        raw_tr3 = _sign_unsigned_tx(self.processor_acct, prep_tr3["unsigned_tx"])
        submit_or_confirm_blockchain_event(event_uuid=tr3_ev_uuid, actor_user_id=self.processor_id, raw_tx_hex=raw_tr3)

        # Manufacture TWO partial products from the SAME batch!
        mfg_dt1 = p_now + timedelta(seconds=5)
        exp_dt = (mfg_dt1.date() + timedelta(days=365)).isoformat()
        prod1, prod1_errs, prod1_code = record_manufactured_product(
            self.mfg_id,
            {
                "product_name": "Ashwagandha Part 1",
                "formulation_type": "Powder",
                "product_description": "Ashwagandha Part 1 standardized herbal powder formulation.",
                "facility_reference": "Madurai Unit",
                "manufactured_at": mfg_dt1.strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": exp_dt,
                "output_quantity": "8.000",
                "output_unit": "kg",
                "mfg_confirmed": "1",
            },
            [{"batch_id": batch_id, "quantity": "8.000", "unit": "kg"}],
        )
        self.assertEqual(prod1_code, 201, msg=str(prod1_errs))
        prod2, prod2_errs, prod2_code = record_manufactured_product(
            self.mfg_id,
            {
                "product_name": "Ashwagandha Part 2",
                "formulation_type": "Powder",
                "product_description": "Ashwagandha Part 2 standardized herbal powder formulation.",
                "facility_reference": "Madurai Unit",
                "manufactured_at": (mfg_dt1 + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "expiry_date": exp_dt,
                "output_quantity": "12.000",
                "output_unit": "kg",
                "mfg_confirmed": "1",
            },
            [{"batch_id": batch_id, "quantity": "12.000", "unit": "kg"}],
        )
        self.assertEqual(prod2_code, 201, msg=str(prod2_errs))

        p1_ev_uuid = fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type='product' AND entity_id=%s",
            (prod1["product_id"],),
        )["event_uuid"]
        p2_ev_uuid = fetch_one(
            "SELECT event_uuid FROM blockchain_transactions WHERE entity_type='product' AND entity_id=%s",
            (prod2["product_id"],),
        )["event_uuid"]

        # Anchor Product 1 + simulate post-commit crash requiring Reconciliation for Product 2!
        prep_p1 = prepare_blockchain_event_tx(event_uuid=p1_ev_uuid, requesting_user_id=self.mfg_id)
        raw_p1 = _sign_unsigned_tx(self.manufacturer_acct, prep_p1["unsigned_tx"])
        submit_or_confirm_blockchain_event(event_uuid=p1_ev_uuid, actor_user_id=self.mfg_id, raw_tx_hex=raw_p1)

        # Simulate DB interruption for Product 2: broadcast directly on chain while DB is marked reconciliation_required
        prep_p2 = prepare_blockchain_event_tx(event_uuid=p2_ev_uuid, requesting_user_id=self.mfg_id)
        raw_p2 = _sign_unsigned_tx(self.manufacturer_acct, prep_p2["unsigned_tx"])
        txh_p2 = self.w3.eth.send_raw_transaction(bytes.fromhex(raw_p2[2:]))
        self.w3.eth.wait_for_transaction_receipt(txh_p2)
        execute_statement(
            "UPDATE blockchain_transactions SET tx_status = 'reconciliation_required', tx_hash = NULL WHERE event_uuid = %s",
            (p2_ev_uuid,),
        )
        rec = reconcile_blockchain_event(event_uuid=p2_ev_uuid, actor_user_id=self.admin_id)
        self.assertEqual(rec["tx_status"], "confirmed")

        # Verify on-chain contract tracked BOTH partial products & zero sensitive PII/GPS leaked on-chain!
        contract = self.w3.eth.contract(
            address=self.isolated_contract_addr,
            abi=json.loads(FALLBACK_ARTIFACT_PATH.read_text(encoding="utf-8"))["abi"],
        )
        linked_prods = contract.functions.getBatchProductIds(batch_code).call()
        self.assertEqual(linked_prods, [prod1["product_code"], prod2["product_code"]])

        onchain_col_ev = contract.functions.getSupplyEvent(col_ev_uuid).call()
        self.assertNotIn("11.1234567", str(onchain_col_ev))
        self.assertNotIn("9999988888", str(onchain_col_ev))
        self.assertNotIn("Erode Secret Valley", str(onchain_col_ev))

        # 6. Pre-submission tampering & evidence-alteration block check (without overwriting stored hashes!)
        tamper_res = register_herb_collection(
            collector_id=self.farmer_id,
            form_data={
                "herb_id": str(self.herb_id),
                "collection_type": "wild_harvested",
                "collection_date": (datetime.utcnow() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"),
                "original_quantity": "10.000",
                "unit": "kg",
                "latitude": "10.5000000",
                "longitude": "77.1000000",
                "location_capture_method": "manual",
                "collection_region": "Silent Valley",
                "confirm_accuracy": "on",
            },
        )
        orig_hash = fetch_one("SELECT data_hash FROM blockchain_transactions WHERE event_uuid = %s", (tamper_res["event_uuid"],))["data_hash"]
        # Tamper off-chain DB quantity AFTER hash computation
        execute_statement("UPDATE collection_records SET collection_quantity = 999.000 WHERE batch_id = %s", (tamper_res["batch_id"],))
        with self.assertRaises(BlockchainIntegrationError) as tamp_err:
            prepare_blockchain_event_tx(event_uuid=tamper_res["event_uuid"], requesting_user_id=self.farmer_id)
        self.assertEqual(tamp_err.exception.status_code, 409)
        btx_after = fetch_one("SELECT tx_status, data_hash FROM blockchain_transactions WHERE event_uuid = %s", (tamper_res["event_uuid"],))
        self.assertEqual(btx_after["data_hash"], orig_hash)
        self.assertEqual(btx_after["tx_status"], "failed")

    def test_06_admin_rbac_csrf_and_stakeholder_wallet_http_routes(self) -> None:
        http_app = create_isolated_test_app(
            rpc_url=self.ephemeral_rpc.rpc_url,
            contract_address=self.isolated_contract_addr,
            uploads_root=self.app.config["UPLOADS_ROOT"],
            deployment_meta_path=self.app.config["DEPLOYMENT_META_PATH"],
        )

        # Anonymous users redirected from /wallet and /admin/blockchain
        anon = http_app.test_client()
        self.assertEqual(anon.get("/wallet").status_code, 302)
        self.assertEqual(anon.get("/admin/blockchain").status_code, 302)

        # Non-admin (farmer) gets 403 on all Admin blockchain routes, 200 on /wallet
        farmer_c = self._login_as(http_app, f"{TEST_PREFIX}farmer@test.local")
        self.assertEqual(farmer_c.get("/wallet").status_code, 200)
        for admin_path in ("/admin/blockchain", "/admin/blockchain/wallets", "/admin/blockchain/events"):
            self.assertEqual(farmer_c.get(admin_path).status_code, 403)

        # CSRF check on POST /wallet/challenge without token -> 400
        self.assertEqual(farmer_c.post("/wallet/challenge", data={"wallet_address": self.farmer_acct.address}).status_code, 400)

        # Admin gets HTTP 200 on overview, wallets, events, and event detail
        admin_c = self._login_as(http_app, f"{TEST_PREFIX}admin@test.local")
        self.assertEqual(admin_c.get("/admin/blockchain").status_code, 200)
        self.assertEqual(admin_c.get("/admin/blockchain/wallets").status_code, 200)
        events_resp = admin_c.get("/admin/blockchain/events")
        self.assertEqual(events_resp.status_code, 200)
        ov = get_blockchain_overview()
        self.assertIn("deployment", ov)
        detail_ev = fetch_one("SELECT event_uuid FROM blockchain_transactions ORDER BY tx_record_id DESC LIMIT 1")
        if detail_ev:
            self.assertEqual(admin_c.get(f"/admin/blockchain/events/{detail_ev['event_uuid']}").status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
