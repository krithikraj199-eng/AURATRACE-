"""Web3.py Ethereum RPC and AuraTraceRegistry contract helpers for AURA TRACE."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from eth_account import Account
from eth_account.messages import encode_defunct
from flask import current_app, g, has_app_context, has_request_context
import requests
from web3 import Web3
from web3.logs import DISCARD

BASE_DIR = Path(__file__).resolve().parent.parent
PRIMARY_ABI_PATH = BASE_DIR / "app" / "contracts" / "AuraTraceRegistry.abi.json"
DEPLOYMENT_META_PATH = BASE_DIR / "app" / "contracts" / "deployment.json"
FALLBACK_ARTIFACT_PATH = (
    BASE_DIR
    / "blockchain"
    / "artifacts"
    / "contracts"
    / "AuraTraceRegistry.sol"
    / "AuraTraceRegistry.json"
)

ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"

ROLE_ENUM_MAP = {
    "administrator": 1,
    "farmer_collector": 2,
    "transporter": 3,
    "processor": 4,
    "quality_inspector": 5,
    "manufacturer": 6,
}

ROLE_ID_TO_NAME = {
    0: None,
    1: "administrator",
    2: "farmer_collector",
    3: "transporter",
    4: "processor",
    5: "quality_inspector",
    6: "manufacturer",
}

EVENT_NAMES_TO_DECODE = (
    "AccountAuthorizationUpdated",
    "HerbBatchRegistered",
    "CustodyTransferred",
    "ProcessingRecorded",
    "QualityInspected",
    "ProductRegistered",
    "BatchAllocatedToProduct",
    "RecordHashAnchored",
)


class BlockchainError(Exception):
    """Domain wrapper for Web3 / smart-contract verification errors."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


_ABI_FILE_CACHE: dict[str, tuple[int, list[dict], str]] = {}
_DEPLOY_META_CACHE: dict[str, tuple[int, dict[str, Any] | None]] = {}


def get_web3_client() -> Web3:
    """Return a Web3 HTTPProvider client reusing a request-scoped keep-alive HTTP session when inside a request."""
    rpc_url = current_app.config["ETH_RPC_URL"]
    timeout_s = float(current_app.config.get("ETH_RPC_TIMEOUT", 5))
    if has_request_context():
        cache = getattr(g, "_aura_web3_clients", None)
        if cache is None:
            cache = {}
            g._aura_web3_clients = cache
        entry = cache.get(rpc_url)
        if entry is not None:
            return entry[0]
        session = requests.Session()
        w3 = Web3(
            Web3.HTTPProvider(
                rpc_url,
                session=session,
                request_kwargs={"timeout": timeout_s},
            )
        )
        cache[rpc_url] = (w3, session)
        return w3

    session = requests.Session()
    session.headers.update({"Connection": "close"})
    return Web3(
        Web3.HTTPProvider(
            rpc_url,
            session=session,
            request_kwargs={"timeout": timeout_s},
        )
    )


def close_request_web3_sessions(_exc=None) -> None:
    """Close request-scoped Web3 keep-alive HTTP sessions cleanly on request teardown."""
    cache = getattr(g, "_aura_web3_clients", None)
    if cache:
        g._aura_web3_clients = None
        for _w3, sess in cache.values():
            try:
                sess.close()
            except Exception:
                pass


def _load_abi_cached() -> tuple[list[dict], str]:
    target = PRIMARY_ABI_PATH if PRIMARY_ABI_PATH.exists() else FALLBACK_ARTIFACT_PATH
    if not target.exists():
        raise BlockchainError("AuraTraceRegistry ABI file not found.", 500)
    key = str(target)
    mtime_ns = target.stat().st_mtime_ns
    cached = _ABI_FILE_CACHE.get(key)
    if cached and cached[0] == mtime_ns:
        return cached[1], cached[2]
    raw_obj = json.loads(target.read_text(encoding="utf-8"))
    abi = raw_obj if target == PRIMARY_ABI_PATH else raw_obj["abi"]
    canonical = json.dumps(abi, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    _ABI_FILE_CACHE[key] = (mtime_ns, abi, digest)
    return abi, digest


def load_registry_abi() -> list[dict]:
    """Load AuraTraceRegistry ABI from exported JSON or Hardhat build artifact (mtime-cached)."""
    abi, _ = _load_abi_cached()
    return abi


def compute_abi_sha256() -> str:
    """Compute SHA-256 hex digest of the canonicalized loaded ABI JSON (mtime-cached)."""
    _, digest = _load_abi_cached()
    return digest


def get_deployment_meta_path() -> Path:
    """Return active deployment manifest path, honoring isolated test overrides when configured."""
    if has_app_context() and current_app.config.get("DEPLOYMENT_META_PATH"):
        return Path(current_app.config["DEPLOYMENT_META_PATH"])
    return DEPLOYMENT_META_PATH


def load_deployment_metadata() -> dict[str, Any] | None:
    """Read exported non-secret contract deployment metadata if present (mtime-cached)."""
    meta_path = get_deployment_meta_path()
    if not meta_path.exists():
        return None
    try:
        mtime_ns = meta_path.stat().st_mtime_ns
        key = str(meta_path)
        cached = _DEPLOY_META_CACHE.get(key)
        if cached and cached[0] == mtime_ns:
            return cached[1]
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        _DEPLOY_META_CACHE[key] = (mtime_ns, data)
        return data
    except (OSError, json.JSONDecodeError):
        return None


def validate_and_checksum_address(raw_address: str | None) -> str:
    """Validate an Ethereum address, reject zero address, and return EIP-55 checksum form."""
    cleaned = (raw_address or "").strip()
    if not cleaned or not Web3.is_address(cleaned):
        raise BlockchainError("Invalid Ethereum wallet or contract address format (expected 0x + 40 hex chars).", 400)
    checksummed = Web3.to_checksum_address(cleaned)
    if checksummed.lower() == ZERO_ADDRESS.lower():
        raise BlockchainError("Ethereum zero address is prohibited.", 400)
    return checksummed


def verify_contract_bytecode(w3: Web3, contract_address: str) -> tuple[bool, int]:
    """Verify non-empty bytecode exists at contract_address (detects stale node resets)."""
    if not contract_address or not Web3.is_address(contract_address):
        return False, 0
    checksum_addr = Web3.to_checksum_address(contract_address)
    code = w3.eth.get_code(checksum_addr)
    return (len(code) > 0), len(code)


def compute_runtime_bytecode_hash(w3: Web3, contract_address: str) -> tuple[str, int]:
    """Compute SHA-256 hex digest and byte length of live deployed contract runtime bytecode."""
    checksum_addr = validate_and_checksum_address(contract_address)
    code_bytes = bytes(w3.eth.get_code(checksum_addr))
    if not code_bytes:
        return "", 0
    return hashlib.sha256(code_bytes).hexdigest(), len(code_bytes)


def get_registry_contract(w3: Web3 | None = None, contract_address: str | None = None):
    """Return a bound Web3 Contract instance after verifying deployed bytecode."""
    client = w3 or get_web3_client()
    if not client.is_connected():
        raise BlockchainError("Ethereum RPC endpoint unreachable.", 503)

    raw_addr = contract_address or current_app.config.get("CONTRACT_ADDRESS", "")
    deployed, _ = verify_contract_bytecode(client, raw_addr)
    if not deployed:
        raise BlockchainError(
            "No contract bytecode at CONTRACT_ADDRESS (contract not deployed or Hardhat node restarted).",
            503,
        )

    abi = load_registry_abi()
    return client.eth.contract(address=Web3.to_checksum_address(raw_addr), abi=abi)


def verify_eip191_signature(
    message_text: str,
    signature_hex: str,
    expected_address: str,
) -> str:
    """Verify EIP-191 personal_sign signature and ensure recovered signer matches expected_address."""
    expected_checksum = validate_and_checksum_address(expected_address)
    clean_sig = (signature_hex or "").strip()
    if not clean_sig:
        raise BlockchainError("Wallet signature is required.", 400)
    if not clean_sig.startswith("0x"):
        clean_sig = "0x" + clean_sig

    try:
        signable = encode_defunct(text=message_text)
        recovered = Account.recover_message(signable, signature=clean_sig)
    except Exception as exc:
        raise BlockchainError(f"Malformed or invalid EIP-191 wallet signature: {exc}", 400) from exc

    recovered_checksum = Web3.to_checksum_address(recovered)
    if recovered_checksum.lower() != expected_checksum.lower():
        raise BlockchainError(
            f"Signature signer mismatch: recovered {recovered_checksum}, expected {expected_checksum}.",
            403,
        )
    return recovered_checksum


def get_onchain_account_role(
    w3: Web3,
    contract_address: str,
    wallet_address: str,
) -> dict[str, Any]:
    """Read authoritative role integer, role name, and authorization bool from AuraTraceRegistry."""
    contract = get_registry_contract(w3, contract_address)
    wallet_checksum = validate_and_checksum_address(wallet_address)
    role_id, is_authorized = contract.functions.getAccountRole(wallet_checksum).call()
    role_id_int = int(role_id)
    return {
        "wallet_address": wallet_checksum,
        "role_id": role_id_int,
        "role_name": ROLE_ID_TO_NAME.get(role_id_int),
        "is_authorized": bool(is_authorized),
    }


def get_onchain_admin(w3: Web3, contract_address: str) -> str:
    """Return checksummed primary on-chain admin address from AuraTraceRegistry."""
    contract = get_registry_contract(w3, contract_address)
    return Web3.to_checksum_address(contract.functions.admin().call())


def sha256_hex_to_bytes32(hex_str: str) -> bytes:
    """Convert 64-char SHA-256 hex digest (optional 0x prefix) to non-zero 32-byte digest."""
    clean = (hex_str or "").strip().lower()
    if clean.startswith("0x"):
        clean = clean[2:]
    if len(clean) != 64:
        raise BlockchainError("Canonical record hash must be a 64-character SHA-256 hex string.", 400)
    try:
        digest = bytes.fromhex(clean)
    except ValueError as exc:
        raise BlockchainError("Canonical record hash contains non-hexadecimal characters.", 400) from exc
    if digest == b"\x00" * 32:
        raise BlockchainError("Zero hash bytes32(0) is rejected by AuraTraceRegistry.", 400)
    return digest


def simulate_and_build_contract_tx(
    w3: Web3,
    contract_fn,
    from_address: str,
    chain_id: int | None = None,
) -> dict[str, Any]:
    """Simulate a contract call with `.call` + `.estimate_gas` and build an unsigned tx dict."""
    sender = validate_and_checksum_address(from_address)
    active_chain = int(chain_id if chain_id is not None else w3.eth.chain_id)

    try:
        contract_fn.call({"from": sender})
    except Exception as exc:
        raise BlockchainError(f"Smart-contract simulation reverted: {exc}", 409) from exc

    try:
        estimated_gas = int(contract_fn.estimate_gas({"from": sender}))
    except Exception as exc:
        raise BlockchainError(f"Gas estimation failed: {exc}", 409) from exc

    gas_limit = int(estimated_gas * 1.2) + 25_000
    nonce = int(w3.eth.get_transaction_count(sender, "pending"))

    tx_params: dict[str, Any] = {
        "from": sender,
        "chainId": active_chain,
        "nonce": nonce,
        "gas": gas_limit,
        "value": 0,
    }
    try:
        built = contract_fn.build_transaction(tx_params)
    except Exception as exc:
        raise BlockchainError(f"Unable to encode contract transaction payload: {exc}", 400) from exc

    # Serialize cleanly into JSON-safe unsigned transaction parameters (zero private keys!)
    safe_payload: dict[str, Any] = {
        "to": Web3.to_checksum_address(built["to"]),
        "from": sender,
        "data": built["data"] if isinstance(built["data"], str) else "0x" + bytes(built["data"]).hex(),
        "value": hex(int(built.get("value", 0))),
        "chainId": hex(active_chain),
        "chainIdInt": active_chain,
        "nonce": int(built["nonce"]),
        "nonceHex": hex(int(built["nonce"])),
        "gas": hex(int(built["gas"])),
        "gasInt": int(built["gas"]),
        "estimatedGas": estimated_gas,
    }
    if "maxFeePerGas" in built:
        safe_payload["maxFeePerGas"] = hex(int(built["maxFeePerGas"]))
    if "maxPriorityFeePerGas" in built:
        safe_payload["maxPriorityFeePerGas"] = hex(int(built["maxPriorityFeePerGas"]))
    if "gasPrice" in built:
        safe_payload["gasPrice"] = hex(int(built["gasPrice"]))
    return safe_payload


def _json_safe_event_args(args: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in args.items():
        if isinstance(val, (bytes, bytearray)):
            out[key] = "0x" + bytes(val).hex()
        elif isinstance(val, (list, tuple)):
            out[key] = [
                ("0x" + bytes(v).hex()) if isinstance(v, (bytes, bytearray)) else str(v) if isinstance(v, int) else v
                for v in val
            ]
        elif isinstance(val, int):
            out[key] = val
        else:
            out[key] = str(val) if not isinstance(val, (str, bool)) else val
    return out


def decode_registry_receipt(contract, receipt) -> dict[str, Any]:
    """Decode emitted AuraTraceRegistry events and normalize receipt metadata."""
    tx_hash_hex = receipt["transactionHash"].hex()
    if not tx_hash_hex.startswith("0x"):
        tx_hash_hex = "0x" + tx_hash_hex

    block_hash_hex = receipt["blockHash"].hex()
    if not block_hash_hex.startswith("0x"):
        block_hash_hex = "0x" + block_hash_hex

    decoded_events: list[dict[str, Any]] = []
    for ev_name in EVENT_NAMES_TO_DECODE:
        ev_factory = getattr(contract.events, ev_name, None)
        if ev_factory is None:
            continue
        try:
            logs = ev_factory().process_receipt(receipt, errors=DISCARD)
        except Exception:
            logs = []
        for entry in logs:
            decoded_events.append(
                {
                    "event": ev_name,
                    "address": Web3.to_checksum_address(entry["address"]) if entry.get("address") else None,
                    "logIndex": int(entry.get("logIndex", 0)),
                    "args": _json_safe_event_args(dict(entry.get("args", {}))),
                }
            )

    return {
        "tx_hash": tx_hash_hex,
        "status": int(receipt["status"]),
        "block_number": int(receipt["blockNumber"]),
        "block_hash": block_hash_hex,
        "gas_used": int(receipt["gasUsed"]),
        "to": Web3.to_checksum_address(receipt["to"]) if receipt.get("to") else None,
        "from": Web3.to_checksum_address(receipt["from"]) if receipt.get("from") else None,
        "events": decoded_events,
    }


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
        contract_deployed = False
        bytecode_bytes = 0
        bytecode_hash = ""
        if contract_addr and Web3.is_address(contract_addr):
            code_bytes = bytes(w3.eth.get_code(Web3.to_checksum_address(contract_addr)))
            bytecode_bytes = len(code_bytes)
            contract_deployed = bytecode_bytes > 0
            if contract_deployed:
                bytecode_hash = hashlib.sha256(code_bytes).hexdigest()
        return {
            "connected": True,
            "rpc_url": current_app.config["ETH_RPC_URL"],
            "chain_id": w3.eth.chain_id,
            "block_number": w3.eth.block_number,
            "contract_address": contract_addr or None,
            "contract_deployed": contract_deployed,
            "contract_bytecode_bytes": bytecode_bytes,
            "runtime_bytecode_hash": bytecode_hash or None,
        }
    except Exception as exc:
        return {
            "connected": False,
            "rpc_url": current_app.config["ETH_RPC_URL"],
            "error": str(exc),
        }
