"""Day 4 Web3.py connectivity, ABI loading, bytecode, and controlled demo tx tests."""

from __future__ import annotations

import hashlib
import json
import unittest

from app.blockchain import (
    FALLBACK_ARTIFACT_PATH,
    BlockchainError,
    check_blockchain_health,
    get_registry_contract,
    get_web3_client,
    load_registry_abi,
    verify_contract_bytecode,
)
from app.config import Config
from tests.blockchain_test_utils import EphemeralAnvilNode, make_w3_for_rpc
from tests.test_isolation import cleanup_isolated_test_app, create_isolated_test_app


class Day4Web3Tests(unittest.TestCase):
    """Verify AuraTraceRegistry contract via Web3.py cleanly on isolated ephemeral RPC."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ephemeral_rpc = EphemeralAnvilNode().start()
        iso_w3 = cls.ephemeral_rpc.w3
        iso_admin = iso_w3.eth.accounts[1]
        artifact = json.loads(FALLBACK_ARTIFACT_PATH.read_text(encoding="utf-8"))
        factory = iso_w3.eth.contract(abi=artifact["abi"], bytecode=artifact["bytecode"])
        receipt = iso_w3.eth.wait_for_transaction_receipt(factory.constructor().transact({"from": iso_admin}))
        cls.iso_contract_addr = receipt.contractAddress
        cls.app = create_isolated_test_app(
            rpc_url=cls.ephemeral_rpc.rpc_url,
            contract_address=cls.iso_contract_addr,
        )
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ephemeral_rpc.stop()
        cls.ctx.pop()
        cleanup_isolated_test_app(cls.app)

    def test_01_rpc_chain_id_abi_and_bytecode(self) -> None:
        w3 = get_web3_client()
        self.assertTrue(w3.is_connected(), "Hardhat RPC 127.0.0.1:8545 must be running")
        self.assertEqual(w3.eth.chain_id, 31337)

        abi = load_registry_abi()
        self.assertGreater(len(abi), 10)

        addr = self.app.config["CONTRACT_ADDRESS"]
        self.assertTrue(addr.startswith("0x") and len(addr) == 42)

        deployed, code_len = verify_contract_bytecode(w3, addr)
        self.assertTrue(deployed)
        self.assertGreater(code_len, 1000)

        health = check_blockchain_health()
        self.assertTrue(health["connected"])
        self.assertTrue(health["contract_deployed"])

    def test_02_stale_address_detection(self) -> None:
        w3 = get_web3_client()
        deployed, code_len = verify_contract_bytecode(
            w3, "0x000000000000000000000000000000000000dEaD"
        )
        self.assertFalse(deployed)
        self.assertEqual(code_len, 0)

    def test_03_read_only_call_and_isolated_smoke_transaction(self) -> None:
        # Read-only baseline of primary 8545 if running (never mutated)
        primary_counts_before = None
        primary_block_before = None
        primary_w3 = make_w3_for_rpc(Config.ETH_RPC_URL)
        primary_contract = None
        if primary_w3.is_connected() and Config.CONTRACT_ADDRESS:
            abi = load_registry_abi()
            primary_contract = primary_w3.eth.contract(address=Config.CONTRACT_ADDRESS, abi=abi)
            primary_counts_before = list(primary_contract.functions.getTotalCounts().call())
            primary_block_before = int(primary_w3.eth.block_number)

        w3 = get_web3_client()
        isolated = get_registry_contract(w3)
        admin_addr = isolated.functions.admin().call()
        self.assertEqual(admin_addr, w3.eth.accounts[1])
        role, is_auth = isolated.functions.getAccountRole(admin_addr).call()
        self.assertEqual(role, 1)  # Role.Administrator
        self.assertTrue(is_auth)

        # Controlled smoke transaction on the isolated ephemeral deployment
        farmer_addr = w3.eth.accounts[2]
        tx_reg = isolated.functions.registerAccount(farmer_addr, 2).transact(
            {"from": admin_addr}
        )
        receipt_reg = w3.eth.wait_for_transaction_receipt(tx_reg)
        self.assertEqual(receipt_reg.status, 1)

        batch_id = f"WEB3-ISO-{receipt_reg.blockNumber}"
        event_id = f"WEB3-EV-{receipt_reg.blockNumber}"
        digest = hashlib.sha256(f"{batch_id}|Withania somnifera".encode("utf-8")).digest()

        tx_batch = isolated.functions.registerHerbBatch(
            batch_id, event_id, "ASHWAGANDHA", digest
        ).transact({"from": farmer_addr})
        receipt_batch = w3.eth.wait_for_transaction_receipt(tx_batch)
        self.assertEqual(receipt_batch.status, 1)

        matches, committed = isolated.functions.verifyBatchLatestHash(
            batch_id, digest
        ).call()
        self.assertTrue(matches)
        self.assertEqual(committed, digest)

        # Primary application registry counters AND block height must remain unchanged
        if primary_contract is not None:
            self.assertEqual(list(primary_contract.functions.getTotalCounts().call()), primary_counts_before)
            self.assertEqual(int(primary_w3.eth.block_number), primary_block_before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
