"""Day 4 Web3.py connectivity, ABI loading, bytecode, and controlled demo tx tests."""

from __future__ import annotations

import hashlib
import unittest

from app import create_app
from app.blockchain import (
    BlockchainError,
    check_blockchain_health,
    get_registry_contract,
    get_web3_client,
    load_registry_abi,
    verify_contract_bytecode,
)


class Day4Web3Tests(unittest.TestCase):
    """Verify deployed AuraTraceRegistry contract via Web3.py on Hardhat localhost:8545."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_app()
        cls.ctx = cls.app.app_context()
        cls.ctx.push()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.ctx.pop()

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

    def test_03_read_only_call_and_controlled_demo_transaction(self) -> None:
        w3 = get_web3_client()
        contract = get_registry_contract(w3)

        admin_addr = contract.functions.admin().call()
        self.assertEqual(admin_addr, w3.eth.accounts[0])

        role, is_auth = contract.functions.getAccountRole(admin_addr).call()
        self.assertEqual(role, 1)  # Role.Administrator
        self.assertTrue(is_auth)

        # Controlled demonstration transaction using unlocked local Hardhat accounts
        farmer_addr = w3.eth.accounts[1]
        tx_reg = contract.functions.registerAccount(farmer_addr, 2).transact(
            {"from": admin_addr}
        )
        receipt_reg = w3.eth.wait_for_transaction_receipt(tx_reg)
        self.assertEqual(receipt_reg.status, 1)

        batch_id = f"WEB3-DEMO-{receipt_reg.blockNumber}"
        event_id = f"WEB3-EV-{receipt_reg.blockNumber}"
        digest = hashlib.sha256(f"{batch_id}|Withania somnifera".encode("utf-8")).digest()

        tx_batch = contract.functions.registerHerbBatch(
            batch_id, event_id, "ASHWAGANDHA", digest
        ).transact({"from": farmer_addr})
        receipt_batch = w3.eth.wait_for_transaction_receipt(tx_batch)
        self.assertEqual(receipt_batch.status, 1)

        matches, committed = contract.functions.verifyBatchLatestHash(
            batch_id, digest
        ).call()
        self.assertTrue(matches)
        self.assertEqual(committed, digest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
