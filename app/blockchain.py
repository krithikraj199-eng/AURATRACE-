"""Web3.py Ethereum RPC connectivity helper for AURA TRACE."""

from flask import current_app
from web3 import Web3


def get_web3_client():
    """Return a Web3 HTTPProvider client bound to ETH_RPC_URL."""
    rpc_url = current_app.config["ETH_RPC_URL"]
    return Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 5}))


def check_blockchain_health():
    """Verify local Ethereum node connectivity without exposing private keys."""
    try:
        w3 = get_web3_client()
        connected = w3.is_connected()
        if not connected:
            return {
                "connected": False,
                "rpc_url": current_app.config["ETH_RPC_URL"],
                "error": "RPC endpoint unreachable",
            }
        return {
            "connected": True,
            "rpc_url": current_app.config["ETH_RPC_URL"],
            "chain_id": w3.eth.chain_id,
            "block_number": w3.eth.block_number,
        }
    except Exception as exc:
        return {
            "connected": False,
            "rpc_url": current_app.config["ETH_RPC_URL"],
            "error": str(exc),
        }
