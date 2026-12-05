"""Web3.py Ethereum RPC and AuraTraceRegistry contract helpers for AURA TRACE."""

from __future__ import annotations

import json
from pathlib import Path

from flask import current_app
from web3 import Web3

BASE_DIR = Path(__file__).resolve().parent.parent
PRIMARY_ABI_PATH = BASE_DIR / "app" / "contracts" / "AuraTraceRegistry.abi.json"
FALLBACK_ARTIFACT_PATH = (
    BASE_DIR
    / "blockchain"
    / "artifacts"
    / "contracts"
    / "AuraTraceRegistry.sol"
    / "AuraTraceRegistry.json"
)


class BlockchainError(Exception):
    """Domain wrapper for Web3 / smart-contract verification errors."""


def get_web3_client() -> Web3:
    """Return a Web3 HTTPProvider client bound to ETH_RPC_URL."""
    rpc_url = current_app.config["ETH_RPC_URL"]
    return Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 5}))


def load_registry_abi() -> list[dict]:
    """Load AuraTraceRegistry ABI from exported JSON or Hardhat build artifact."""
    if PRIMARY_ABI_PATH.exists():
        return json.loads(PRIMARY_ABI_PATH.read_text(encoding="utf-8"))
    if FALLBACK_ARTIFACT_PATH.exists():
        artifact = json.loads(FALLBACK_ARTIFACT_PATH.read_text(encoding="utf-8"))
        return artifact["abi"]
    raise BlockchainError("AuraTraceRegistry ABI file not found.")


def verify_contract_bytecode(w3: Web3, contract_address: str) -> tuple[bool, int]:
    """Verify non-empty bytecode exists at contract_address (detects stale node resets)."""
    if not contract_address or not Web3.is_address(contract_address):
        return False, 0
    checksum_addr = Web3.to_checksum_address(contract_address)
    code = w3.eth.get_code(checksum_addr)
    return (len(code) > 0), len(code)


def get_registry_contract(w3: Web3 | None = None):
    """Return a bound Web3 Contract instance after verifying deployed bytecode."""
    client = w3 or get_web3_client()
    if not client.is_connected():
        raise BlockchainError("Ethereum RPC endpoint unreachable.")

    raw_addr = current_app.config.get("CONTRACT_ADDRESS", "")
    deployed, _ = verify_contract_bytecode(client, raw_addr)
    if not deployed:
        raise BlockchainError(
            "No contract bytecode at CONTRACT_ADDRESS (contract not deployed or Hardhat node restarted)."
        )

    abi = load_registry_abi()
    return client.eth.contract(address=Web3.to_checksum_address(raw_addr), abi=abi)


def check_blockchain_health() -> dict:
    """Verify local Ethereum node connectivity and contract status without exposing keys."""
    try:
        w3 = get_web3_client()
        connected = w3.is_connected()
        if not connected:
            return {
                "connected": False,
                "rpc_url": current_app.config["ETH_RPC_URL"],
                "error": "RPC endpoint unreachable",
            }
        contract_addr = current_app.config.get("CONTRACT_ADDRESS", "")
        contract_deployed, bytecode_bytes = verify_contract_bytecode(w3, contract_addr)
        return {
            "connected": True,
            "rpc_url": current_app.config["ETH_RPC_URL"],
            "chain_id": w3.eth.chain_id,
            "block_number": w3.eth.block_number,
            "contract_address": contract_addr or None,
            "contract_deployed": contract_deployed,
            "contract_bytecode_bytes": bytecode_bytes,
        }
    except Exception as exc:
        return {
            "connected": False,
            "rpc_url": current_app.config["ETH_RPC_URL"],
            "error": str(exc),
        }
