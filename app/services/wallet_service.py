"""Stakeholder wallet linking, EIP-191 ownership verification, and Admin on-chain role governance."""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import secrets
from typing import Any
import uuid

from flask import current_app
from web3 import Web3

from app.blockchain import (
    ROLE_ENUM_MAP,
    BlockchainError,
    compute_runtime_bytecode_hash,
    decode_registry_receipt,
    get_onchain_account_role,
    get_onchain_admin,
    get_registry_contract,
    get_web3_client,
    load_deployment_metadata,
    simulate_and_build_contract_tx,
    validate_and_checksum_address,
    verify_contract_bytecode,
    verify_eip191_signature,
)
from app.db import db_transaction, fetch_all, fetch_one

CHALLENGE_TTL_MINUTES = 10

WALLET_STATE_LABELS = {
    "unlinked": "Not Linked",
    "linked_unverified": "Linked (Unverified)",
    "ownership_verified": "Ownership Verified (No On-Chain Role)",
    "role_pending": "On-Chain Role Pending",
    "role_authorized": "On-Chain Role Authorized",
    "revocation_pending": "Suspended / Revocation Pending",
    "revoked_or_mismatched": "Revoked or Role Mismatched",
}


class WalletGovernanceError(Exception):
    """Domain error with explicit HTTP status for wallet & governance operations."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utc_now() -> datetime:
    return datetime.utcnow().replace(microsecond=0)


def _format_utc_z(dt: datetime) -> str:
    return f"{dt.replace(microsecond=0).strftime('%Y-%m-%dT%H:%M:%S')}Z"


def _audit_tx(
    cursor,
    *,
    actor_user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | None,
    details: dict[str, Any],
    ip_address: str | None = None,
) -> int:
    import json

    cursor.execute(
        """
        INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (actor_user_id, action, entity_type, entity_id, json.dumps(details), ip_address),
    )
    return int(cursor.lastrowid)


def _resolve_active_chain_context() -> tuple[int, str, str | None, str]:
    """Return active (chain_id, contract_address, deployment_block_hash, runtime_bytecode_hash)."""
    contract_addr_raw = (current_app.config.get("CONTRACT_ADDRESS") or "").strip()
    contract_addr = validate_and_checksum_address(contract_addr_raw)
    w3 = get_web3_client()
    if not w3.is_connected():
        raise WalletGovernanceError("Local Ethereum node is unreachable; cannot determine active chain context.", 503)
    deployed, _ = verify_contract_bytecode(w3, contract_addr)
    if not deployed:
        raise WalletGovernanceError(
            "No contract bytecode found at CONTRACT_ADDRESS. Deploy AuraTraceRegistry before wallet binding.",
            503,
        )
    runtime_hash, _ = compute_runtime_bytecode_hash(w3, contract_addr)
    deploy_block_hash: str | None = None
    meta = load_deployment_metadata()
    if meta and str(meta.get("contractAddress", "")).lower() == contract_addr.lower():
        cand_tx = meta.get("deploymentTxHash")
        if cand_tx:
            try:
                rcpt = w3.eth.get_transaction_receipt(cand_tx)
                if rcpt and str(rcpt.get("contractAddress", "")).lower() == contract_addr.lower():
                    bhash = rcpt["blockHash"].hex()
                    deploy_block_hash = bhash if bhash.startswith("0x") else "0x" + bhash
            except Exception:
                deploy_block_hash = None
    if deploy_block_hash is None:
        try:
            genesis = w3.eth.get_block(0)
            ghash = genesis["hash"].hex()
            deploy_block_hash = ghash if ghash.startswith("0x") else "0x" + ghash
        except Exception:
            deploy_block_hash = None
    return int(w3.eth.chain_id), contract_addr, deploy_block_hash, runtime_hash


def build_eip191_challenge_message(
    *,
    user_id: int,
    email: str,
    role: str,
    wallet_address: str,
    chain_id: int,
    contract_address: str,
    deployment_block_hash: str | None = None,
    runtime_bytecode_hash: str | None = None,
    challenge_uuid: str,
    nonce: str,
    expires_at: datetime,
) -> str:
    """Construct human-readable EIP-191 personal_sign challenge bound to user, wallet, and active deployment."""
    lines = [
        "AURA TRACE Wallet Ownership Verification",
        f"User ID: {int(user_id)}",
        f"Email: {email.strip().lower()}",
        f"Role: {role.strip()}",
        f"Wallet: {wallet_address}",
        f"Chain ID: {int(chain_id)}",
        f"Contract: {contract_address}",
    ]
    if deployment_block_hash:
        lines.append(f"Deployment Block: {deployment_block_hash}")
    if runtime_bytecode_hash:
        lines.append(f"Runtime Bytecode SHA-256: {runtime_bytecode_hash}")
    lines.extend([
        f"Challenge UUID: {challenge_uuid}",
        f"Nonce: {nonce}",
        f"Expires UTC: {_format_utc_z(expires_at)}",
        "Statement: Sign this one-time message to prove control of your Ethereum wallet for AURA TRACE. "
        "Signing never transmits or stores a private key and does not automatically grant smart-contract roles.",
    ])
    return "\n".join(lines)


def get_user_wallet_status(user_id: int) -> dict[str, Any] | None:
    """Fetch stakeholder wallet verification status, active pending challenge, and governance history."""
    user = fetch_one(
        """
        SELECT user_id, full_name, email, role, organization_name, is_active, approval_status,
               wallet_address, wallet_ownership_verified, wallet_verified_at,
               wallet_governance_state, onchain_role_name, onchain_role_authorized,
               onchain_role_tx_hash, onchain_role_block_number, onchain_role_synced_at, wallet_notes
        FROM users
        WHERE user_id = %s
        """,
        (user_id,),
    )
    if not user:
        return None

    now = _utc_now()
    pending_challenge = fetch_one(
        """
        SELECT challenge_id, challenge_uuid, wallet_address, nonce, chain_id, contract_address,
               message_text, status, expires_at, created_at
        FROM wallet_challenges
        WHERE user_id = %s AND status = 'pending' AND expires_at >= %s
        ORDER BY challenge_id DESC
        LIMIT 1
        """,
        (user_id, now),
    )

    history = fetch_all(
        """
        SELECT governance_event_id, event_uuid, wallet_address, action_type, intended_role,
               contract_address, chain_id, actor_admin_id, tx_hash, block_number,
               tx_status, error_message, created_at
        FROM wallet_governance_events
        WHERE user_id = %s
        ORDER BY governance_event_id DESC
        LIMIT 12
        """,
        (user_id,),
    )

    state = user.get("wallet_governance_state") or "unlinked"
    row = dict(user)
    row["wallet_state_label"] = WALLET_STATE_LABELS.get(state, state)
    row["pending_challenge"] = pending_challenge
    row["governance_history"] = history
    return row


def create_wallet_challenge(
    *,
    user_id: int,
    wallet_address: str,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Bind/update a stakeholder's wallet address and issue a replay-safe 10-minute EIP-191 challenge."""
    try:
        checksum_wallet = validate_and_checksum_address(wallet_address)
    except BlockchainError as exc:
        raise WalletGovernanceError(exc.message, exc.status_code) from exc

    chain_id, contract_addr, deploy_block_hash, runtime_hash = _resolve_active_chain_context()
    now = _utc_now()
    expires_at = now + timedelta(minutes=CHALLENGE_TTL_MINUTES)
    challenge_uuid = str(uuid.uuid4())
    nonce = secrets.token_hex(24)

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT user_id, email, role, is_active, approval_status, wallet_address
            FROM users
            WHERE user_id = %s
            FOR UPDATE
            """,
            (user_id,),
        )
        user = cursor.fetchone()
        if not user:
            raise WalletGovernanceError("Stakeholder account not found.", 404)
        if user["approval_status"] != "approved" or not user["is_active"]:
            raise WalletGovernanceError(
                "Only approved, active accounts may link or verify an Ethereum wallet.",
                403,
            )

        cursor.execute(
            """
            SELECT user_id, email
            FROM users
            WHERE LOWER(wallet_address) = LOWER(%s) AND user_id != %s
            LIMIT 1
            """,
            (checksum_wallet, user_id),
        )
        existing_owner = cursor.fetchone()
        if existing_owner:
            raise WalletGovernanceError(
                "This Ethereum wallet address is already linked to another stakeholder account.",
                409,
            )

        # Cancel any prior pending challenges for this user
        cursor.execute(
            """
            UPDATE wallet_challenges
            SET status = 'cancelled'
            WHERE user_id = %s AND status = 'pending'
            """,
            (user_id,),
        )

        message_text = build_eip191_challenge_message(
            user_id=user_id,
            email=user["email"],
            role=user["role"],
            wallet_address=checksum_wallet,
            chain_id=chain_id,
            contract_address=contract_addr,
            deployment_block_hash=deploy_block_hash,
            runtime_bytecode_hash=runtime_hash,
            challenge_uuid=challenge_uuid,
            nonce=nonce,
            expires_at=expires_at,
        )
        message_sha256 = hashlib.sha256(message_text.encode("utf-8")).hexdigest()

        cursor.execute(
            """
            INSERT INTO wallet_challenges (
                challenge_uuid, user_id, wallet_address, nonce, chain_id,
                contract_address, deployment_block_hash, runtime_bytecode_hash,
                message_text, message_sha256, status, expires_at, request_ip
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s)
            """,
            (
                challenge_uuid,
                user_id,
                checksum_wallet,
                nonce,
                chain_id,
                contract_addr,
                deploy_block_hash,
                runtime_hash,
                message_text,
                message_sha256,
                expires_at,
                ip_address,
            ),
        )
        challenge_id = int(cursor.lastrowid)

        # Linking/re-challenging marks ownership unverified until challenge is signed and verified
        cursor.execute(
            """
            UPDATE users
            SET wallet_address = %s,
                wallet_ownership_verified = 0,
                wallet_verified_at = NULL,
                wallet_governance_state = 'linked_unverified',
                onchain_role_name = NULL,
                onchain_role_authorized = 0,
                wallet_notes = 'Awaiting EIP-191 personal_sign ownership verification.'
            WHERE user_id = %s
            """,
            (checksum_wallet, user_id),
        )

        gov_uuid = str(uuid.uuid4())
        cursor.execute(
            """
            INSERT INTO wallet_governance_events (
                event_uuid, user_id, wallet_address, action_type, intended_role,
                contract_address, chain_id, tx_status
            )
            VALUES (%s, %s, %s, 'wallet_linked', %s, %s, %s, 'recorded')
            """,
            (gov_uuid, user_id, checksum_wallet, user["role"], contract_addr, chain_id),
        )

        _audit_tx(
            cursor,
            actor_user_id=user_id,
            action="WALLET_CHALLENGE_ISSUED",
            entity_type="wallet_challenge",
            entity_id=challenge_id,
            details={
                "challenge_uuid": challenge_uuid,
                "wallet_address": checksum_wallet,
                "chain_id": chain_id,
                "contract_address": contract_addr,
            },
            ip_address=ip_address,
        )

    return {
        "challenge_id": challenge_id,
        "challenge_uuid": challenge_uuid,
        "wallet_address": checksum_wallet,
        "chain_id": chain_id,
        "contract_address": contract_addr,
        "deployment_block_hash": deploy_block_hash,
        "runtime_bytecode_hash": runtime_hash,
        "nonce": nonce,
        "expires_at": _format_utc_z(expires_at),
        "message_text": message_text,
    }


def verify_wallet_challenge(
    *,
    user_id: int,
    challenge_uuid: str,
    signature_hex: str,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Verify signed EIP-191 personal_sign challenge and promote user wallet to `ownership_verified`."""
    clean_uuid = (challenge_uuid or "").strip().lower()
    if not clean_uuid:
        raise WalletGovernanceError("Challenge UUID is required.", 400)

    now = _utc_now()

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT challenge_id, challenge_uuid, user_id, wallet_address, nonce,
                   chain_id, contract_address, deployment_block_hash, runtime_bytecode_hash,
                   message_text, status, expires_at
            FROM wallet_challenges
            WHERE challenge_uuid = %s
            FOR UPDATE
            """,
            (clean_uuid,),
        )
        challenge = cursor.fetchone()
        if not challenge:
            raise WalletGovernanceError("Wallet verification challenge not found.", 404)
        if int(challenge["user_id"]) != int(user_id):
            raise WalletGovernanceError("This verification challenge belongs to another account.", 403)
        if challenge["status"] != "pending":
            raise WalletGovernanceError(
                f"Challenge cannot be reused (current status: {challenge['status']}). Issue a fresh challenge.",
                409,
            )

        if challenge["expires_at"] < now:
            cursor.execute(
                "UPDATE wallet_challenges SET status = 'expired' WHERE challenge_id = %s",
                (challenge["challenge_id"],),
            )
            raise WalletGovernanceError("Wallet verification challenge expired. Request a new challenge.", 410)

        cursor.execute(
            """
            SELECT user_id, role, is_active, approval_status
            FROM users
            WHERE user_id = %s
            FOR UPDATE
            """,
            (user_id,),
        )
        user = cursor.fetchone()
        if not user or user["approval_status"] != "approved" or not user["is_active"]:
            raise WalletGovernanceError("Only approved, active accounts can complete wallet verification.", 403)

        expected_wallet = validate_and_checksum_address(challenge["wallet_address"])
        active_chain_id, active_contract_addr, active_dep_bhash, active_bytecode = _resolve_active_chain_context()
        block_mismatch = (
            bool(challenge.get("deployment_block_hash"))
            and bool(active_dep_bhash)
            and str(challenge["deployment_block_hash"]).lower() != str(active_dep_bhash).lower()
        )
        code_mismatch = (
            bool(challenge.get("runtime_bytecode_hash"))
            and str(challenge["runtime_bytecode_hash"]).lower() != str(active_bytecode).lower()
        )
        if (
            int(challenge["chain_id"]) != int(active_chain_id)
            or str(challenge["contract_address"]).lower() != active_contract_addr.lower()
            or block_mismatch
            or code_mismatch
        ):
            cursor.execute(
                "UPDATE wallet_challenges SET status = 'cancelled' WHERE challenge_id = %s",
                (challenge["challenge_id"],),
            )
            raise WalletGovernanceError(
                "Active blockchain deployment identity (chain ID, contract, block, or bytecode) changed since this challenge was issued. Request a new challenge.",
                409,
            )

        cursor.execute(
            """
            SELECT user_id FROM users
            WHERE LOWER(wallet_address) = LOWER(%s) AND user_id != %s
            LIMIT 1
            """,
            (expected_wallet, user_id),
        )
        if cursor.fetchone():
            raise WalletGovernanceError("This wallet is already bound to another stakeholder account.", 409)

        try:
            verify_eip191_signature(
                challenge["message_text"],
                signature_hex,
                expected_wallet,
            )
        except BlockchainError as exc:
            raise WalletGovernanceError(exc.message, exc.status_code) from exc

        sig_sha256 = hashlib.sha256((signature_hex or "").strip().encode("utf-8")).hexdigest()

        cursor.execute(
            """
            UPDATE wallet_challenges
            SET status = 'verified', verified_at = %s, signature_sha256 = %s
            WHERE challenge_id = %s AND status = 'pending'
            """,
            (now, sig_sha256, challenge["challenge_id"]),
        )
        if cursor.rowcount != 1:
            raise WalletGovernanceError("Concurrent challenge verification detected.", 409)

        cursor.execute(
            """
            UPDATE users
            SET wallet_address = %s,
                wallet_ownership_verified = 1,
                wallet_verified_at = %s,
                wallet_governance_state = 'ownership_verified',
                wallet_notes = 'Wallet ownership proven by EIP-191 signature; awaiting administrator smart-contract role registration.'
            WHERE user_id = %s
            """,
            (expected_wallet, now, user_id),
        )

        gov_uuid = str(uuid.uuid4())
        cursor.execute(
            """
            INSERT INTO wallet_governance_events (
                event_uuid, user_id, wallet_address, action_type, intended_role,
                contract_address, chain_id, tx_status
            )
            VALUES (%s, %s, %s, 'challenge_verified', %s, %s, %s, 'recorded')
            """,
            (
                gov_uuid,
                user_id,
                expected_wallet,
                user["role"],
                challenge["contract_address"],
                challenge["chain_id"],
            ),
        )

        _audit_tx(
            cursor,
            actor_user_id=user_id,
            action="WALLET_OWNERSHIP_VERIFIED",
            entity_type="wallet_challenge",
            entity_id=int(challenge["challenge_id"]),
            details={
                "challenge_uuid": clean_uuid,
                "wallet_address": expected_wallet,
                "signature_sha256": sig_sha256,
            },
            ip_address=ip_address,
        )

    return {
        "challenge_uuid": clean_uuid,
        "wallet_address": expected_wallet,
        "wallet_ownership_verified": True,
        "wallet_governance_state": "ownership_verified",
        "verified_at": _format_utc_z(now),
    }


def unlink_user_wallet(
    *,
    user_id: int,
    actor_user_id: int,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Unlink stakeholder wallet in MySQL while flagging unresolved on-chain authorization if active."""
    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT user_id, role, wallet_address, onchain_role_authorized, wallet_governance_state
            FROM users
            WHERE user_id = %s
            FOR UPDATE
            """,
            (user_id,),
        )
        user = cursor.fetchone()
        if not user:
            raise WalletGovernanceError("User account not found.", 404)
        prev_wallet = user.get("wallet_address")
        if not prev_wallet:
            raise WalletGovernanceError("No wallet address is currently linked to this account.", 400)

        was_onchain_auth = bool(user.get("onchain_role_authorized"))

        cursor.execute(
            "UPDATE wallet_challenges SET status = 'cancelled' WHERE user_id = %s AND status = 'pending'",
            (user_id,),
        )

        note_text = (
            f"Wallet {prev_wallet} unlinked; on-chain revokeAccount recommended if still authorized."
            if was_onchain_auth
            else f"Wallet {prev_wallet} unlinked by user/admin."
        )
        cursor.execute(
            """
            UPDATE users
            SET wallet_address = NULL,
                wallet_ownership_verified = 0,
                wallet_verified_at = NULL,
                wallet_governance_state = 'unlinked',
                onchain_role_name = NULL,
                onchain_role_authorized = 0,
                wallet_notes = %s
            WHERE user_id = %s
            """,
            (note_text, user_id),
        )

        gov_uuid = str(uuid.uuid4())
        cursor.execute(
            """
            INSERT INTO wallet_governance_events (
                event_uuid, user_id, wallet_address, action_type, intended_role,
                actor_admin_id, tx_status, error_message
            )
            VALUES (%s, %s, %s, 'wallet_unlinked', %s, %s, 'recorded', %s)
            """,
            (
                gov_uuid,
                user_id,
                prev_wallet,
                user["role"],
                actor_user_id if actor_user_id != user_id else None,
                "Previously authorized on-chain; revokeAccount required if still active." if was_onchain_auth else None,
            ),
        )

        _audit_tx(
            cursor,
            actor_user_id=actor_user_id,
            action="WALLET_UNLINKED",
            entity_type="user",
            entity_id=user_id,
            details={"previous_wallet": prev_wallet, "was_onchain_authorized": was_onchain_auth},
            ip_address=ip_address,
        )

    return {
        "user_id": user_id,
        "previous_wallet": prev_wallet,
        "was_onchain_authorized": was_onchain_auth,
        "wallet_governance_state": "unlinked",
    }


def _require_admin_actor(cursor, admin_user_id: int) -> dict[str, Any]:
    cursor.execute(
        """
        SELECT user_id, full_name, role, is_active, approval_status, wallet_address, wallet_ownership_verified
        FROM users
        WHERE user_id = %s
        """,
        (admin_user_id,),
    )
    adm = cursor.fetchone()
    if not adm or adm["role"] != "administrator" or not adm["is_active"] or adm["approval_status"] != "approved":
        raise WalletGovernanceError("Only an active, approved administrator can govern on-chain roles.", 403)
    return adm


def prepare_role_governance_tx(
    *,
    action: str,
    target_user_id: int,
    admin_user_id: int,
    admin_wallet_address: str,
    wallet_override: str | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Prepare and simulate registerAccount or revokeAccount transaction payload for admin signing."""
    if action not in ("grant", "revoke"):
        raise WalletGovernanceError("Governance action must be 'grant' or 'revoke'.", 400)

    try:
        admin_wallet = validate_and_checksum_address(admin_wallet_address)
    except BlockchainError as exc:
        raise WalletGovernanceError(f"Admin signer wallet invalid: {exc.message}", 400) from exc

    w3 = get_web3_client()
    if not w3.is_connected():
        raise WalletGovernanceError("Local Ethereum node is unreachable.", 503)

    contract_addr = validate_and_checksum_address(current_app.config.get("CONTRACT_ADDRESS", ""))
    contract = get_registry_contract(w3, contract_addr)
    active_chain = int(w3.eth.chain_id)

    try:
        admin_role_info = get_onchain_account_role(w3, contract_addr, admin_wallet)
        onchain_primary_admin = get_onchain_admin(w3, contract_addr)
    except BlockchainError as exc:
        raise WalletGovernanceError(exc.message, exc.status_code) from exc

    if not (admin_role_info["is_authorized"] and admin_role_info["role_name"] == "administrator"):
        raise WalletGovernanceError(
            f"Admin signer address {admin_wallet} is not an authorized Role.Administrator on AuraTraceRegistry (primary admin: {onchain_primary_admin}).",
            403,
        )

    with db_transaction(dictionary=True) as (_, cursor):
        _require_admin_actor(cursor, admin_user_id)

        cursor.execute(
            """
            SELECT user_id, full_name, email, role, is_active, approval_status,
                   wallet_address, wallet_ownership_verified, wallet_governance_state
            FROM users
            WHERE user_id = %s
            FOR UPDATE
            """,
            (target_user_id,),
        )
        target = cursor.fetchone()
        if not target:
            raise WalletGovernanceError("Target stakeholder account not found.", 404)

        raw_target_wallet = wallet_override or target.get("wallet_address")
        if not raw_target_wallet:
            raise WalletGovernanceError("Target user has no linked Ethereum wallet address.", 400)
        target_wallet = validate_and_checksum_address(raw_target_wallet)

        if action == "grant":
            if target["approval_status"] != "approved" or not target["is_active"]:
                raise WalletGovernanceError(
                    "Cannot authorize an on-chain role for a pending, rejected, or suspended user.",
                    409,
                )
            if not target.get("wallet_ownership_verified"):
                raise WalletGovernanceError(
                    "Target stakeholder has NOT proven wallet ownership via EIP-191 signature yet.",
                    409,
                )
            role_enum = ROLE_ENUM_MAP.get(target["role"])
            if role_enum is None:
                raise WalletGovernanceError(f"Unsupported stakeholder role '{target['role']}'.", 400)

            contract_fn = contract.functions.registerAccount(target_wallet, role_enum)
            fn_name = "registerAccount"
            ev_action_type = "role_tx_prepared"
            new_user_state = "role_pending"
        else:
            if target_wallet.lower() == onchain_primary_admin.lower():
                raise WalletGovernanceError(
                    "AuraTraceRegistry protects the primary deployer Administrator from self-revocation.",
                    409,
                )
            contract_fn = contract.functions.revokeAccount(target_wallet)
            fn_name = "revokeAccount"
            ev_action_type = "role_revocation_pending"
            new_user_state = "revocation_pending"

        try:
            unsigned_tx = simulate_and_build_contract_tx(w3, contract_fn, admin_wallet, chain_id=active_chain)
        except BlockchainError as exc:
            raise WalletGovernanceError(exc.message, exc.status_code) from exc

        gov_uuid = str(uuid.uuid4())
        cursor.execute(
            """
            INSERT INTO wallet_governance_events (
                event_uuid, user_id, wallet_address, action_type, intended_role,
                contract_address, chain_id, actor_admin_id, tx_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'awaiting_signature')
            """,
            (
                gov_uuid,
                target_user_id,
                target_wallet,
                ev_action_type,
                target["role"],
                contract_addr,
                active_chain,
                admin_user_id,
            ),
        )

        if target.get("wallet_address") and target["wallet_address"].lower() == target_wallet.lower():
            cursor.execute(
                "UPDATE users SET wallet_governance_state = %s WHERE user_id = %s",
                (new_user_state, target_user_id),
            )

        _audit_tx(
            cursor,
            actor_user_id=admin_user_id,
            action="WALLET_ROLE_TX_PREPARED",
            entity_type="user",
            entity_id=target_user_id,
            details={
                "governance_event_uuid": gov_uuid,
                "action": action,
                "function": fn_name,
                "target_wallet": target_wallet,
                "target_role": target["role"],
                "admin_signer": admin_wallet,
            },
            ip_address=ip_address,
        )

    return {
        "governance_event_uuid": gov_uuid,
        "action": action,
        "function_name": fn_name,
        "target_user_id": target_user_id,
        "target_wallet": target_wallet,
        "target_role": target["role"],
        "unsigned_tx": unsigned_tx,
    }


def submit_or_confirm_governance_tx(
    *,
    governance_event_uuid: str,
    admin_user_id: int,
    tx_hash: str | None = None,
    raw_tx_hex: str | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Submit raw signed tx or verify browser-submitted tx_hash receipt and sync on-chain role."""
    clean_uuid = (governance_event_uuid or "").strip().lower()
    if not clean_uuid:
        raise WalletGovernanceError("Governance event UUID is required.", 400)
    if not tx_hash and not raw_tx_hex:
        raise WalletGovernanceError("Provide either a submitted transaction hash or a signed raw transaction.", 400)

    w3 = get_web3_client()
    if not w3.is_connected():
        raise WalletGovernanceError("Ethereum RPC endpoint unreachable.", 503)

    contract_addr = validate_and_checksum_address(current_app.config.get("CONTRACT_ADDRESS", ""))
    contract = get_registry_contract(w3, contract_addr)

    event_row = fetch_one(
        """
        SELECT governance_event_id, event_uuid, user_id, wallet_address, action_type,
               intended_role, contract_address, chain_id, tx_status
        FROM wallet_governance_events
        WHERE event_uuid = %s
        """,
        (clean_uuid,),
    )
    if not event_row:
        raise WalletGovernanceError("Wallet governance event not found.", 404)

    submitted_hash = (tx_hash or "").strip()
    if raw_tx_hex:
        clean_raw = raw_tx_hex.strip()
        if not clean_raw.startswith("0x"):
            clean_raw = "0x" + clean_raw
        try:
            sent_hash = w3.eth.send_raw_transaction(bytes.fromhex(clean_raw[2:]))
            submitted_hash = sent_hash.hex()
            if not submitted_hash.startswith("0x"):
                submitted_hash = "0x" + submitted_hash
        except Exception as exc:
            with db_transaction(dictionary=True) as (_, cursor):
                cursor.execute(
                    """
                    UPDATE wallet_governance_events
                    SET tx_status = 'failed', error_message = %s
                    WHERE governance_event_id = %s
                    """,
                    (str(exc)[:500], event_row["governance_event_id"]),
                )
            raise WalletGovernanceError(f"Governance transaction broadcast failed: {exc}", 409) from exc

    if not submitted_hash.startswith("0x") or len(submitted_hash) != 66:
        raise WalletGovernanceError("Invalid Ethereum transaction hash format.", 400)

    # Mark submitted cleanly before awaiting receipt so failed confirmations can be traced
    with db_transaction(dictionary=True) as (_, cursor):
        _require_admin_actor(cursor, admin_user_id)
        cursor.execute(
            """
            UPDATE wallet_governance_events
            SET tx_hash = %s, tx_status = 'submitted'
            WHERE governance_event_id = %s
            """,
            (submitted_hash, event_row["governance_event_id"]),
        )

    try:
        receipt = w3.eth.wait_for_transaction_receipt(submitted_hash, timeout=30)
    except Exception as exc:
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE wallet_governance_events
                SET tx_status = 'reconciliation_required', error_message = %s
                WHERE governance_event_id = %s
                """,
                (f"Receipt lookup timed out or failed: {exc}"[:500], event_row["governance_event_id"]),
            )
        raise WalletGovernanceError(
            f"Transaction submitted ({submitted_hash}) but receipt confirmation is pending: {exc}",
            504,
        ) from exc

    decoded = decode_registry_receipt(contract, receipt)
    if decoded["to"] and decoded["to"].lower() != contract_addr.lower():
        raise WalletGovernanceError("Transaction recipient does not match configured AuraTraceRegistry address.", 409)

    target_wallet = validate_and_checksum_address(event_row["wallet_address"])
    role_snapshot = get_onchain_account_role(w3, contract_addr, target_wallet)
    now = _utc_now()

    if decoded["status"] != 1:
        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                """
                UPDATE wallet_governance_events
                SET tx_status = 'failed', block_number = %s, block_hash = %s,
                    error_message = 'On-chain transaction reverted (status=0).'
                WHERE governance_event_id = %s
                """,
                (decoded["block_number"], decoded["block_hash"], event_row["governance_event_id"]),
            )
        raise WalletGovernanceError("On-chain governance transaction reverted (receipt status=0).", 409)

    is_grant = event_row["action_type"] == "role_tx_prepared"
    verified_onchain_role = role_snapshot["role_name"]
    verified_onchain_auth = bool(role_snapshot["is_authorized"])

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT user_id, role, is_active, wallet_address, wallet_ownership_verified
            FROM users
            WHERE user_id = %s
            FOR UPDATE
            """,
            (event_row["user_id"],),
        )
        user = cursor.fetchone()
        if not user:
            raise WalletGovernanceError("Target stakeholder account disappeared during confirmation.", 404)

        final_action = "role_authorized" if is_grant else "role_revoked"
        cursor.execute(
            """
            UPDATE wallet_governance_events
            SET action_type = %s, tx_hash = %s, block_number = %s, block_hash = %s,
                tx_status = 'confirmed', error_message = NULL
            WHERE governance_event_id = %s
            """,
            (
                final_action,
                decoded["tx_hash"],
                decoded["block_number"],
                decoded["block_hash"],
                event_row["governance_event_id"],
            ),
        )

        # Update user governance snapshot if the user's current wallet matches this event wallet
        if user.get("wallet_address") and user["wallet_address"].lower() == target_wallet.lower():
            if is_grant and verified_onchain_auth and verified_onchain_role == user["role"] and user["is_active"]:
                new_gov_state = "role_authorized"
                note = f"Authorized on-chain as {verified_onchain_role} in tx {decoded['tx_hash']}."
            elif not is_grant and not verified_onchain_auth:
                new_gov_state = "revoked_or_mismatched"
                note = f"On-chain role revoked in tx {decoded['tx_hash']}."
            else:
                new_gov_state = "revoked_or_mismatched"
                note = "On-chain read-back differs from expected DB role or active state."

            cursor.execute(
                """
                UPDATE users
                SET wallet_governance_state = %s,
                    onchain_role_name = %s,
                    onchain_role_authorized = %s,
                    onchain_role_tx_hash = %s,
                    onchain_role_block_number = %s,
                    onchain_role_synced_at = %s,
                    wallet_notes = %s
                WHERE user_id = %s
                """,
                (
                    new_gov_state,
                    verified_onchain_role,
                    1 if verified_onchain_auth else 0,
                    decoded["tx_hash"],
                    decoded["block_number"],
                    now,
                    note[:255],
                    user["user_id"],
                ),
            )
        else:
            new_gov_state = "unlinked"

        _audit_tx(
            cursor,
            actor_user_id=admin_user_id,
            action="WALLET_ROLE_TX_CONFIRMED",
            entity_type="user",
            entity_id=int(user["user_id"]),
            details={
                "governance_event_uuid": clean_uuid,
                "final_action": final_action,
                "tx_hash": decoded["tx_hash"],
                "block_number": decoded["block_number"],
                "target_wallet": target_wallet,
                "onchain_role": verified_onchain_role,
                "onchain_authorized": verified_onchain_auth,
            },
            ip_address=ip_address,
        )

    return {
        "governance_event_uuid": clean_uuid,
        "tx_hash": decoded["tx_hash"],
        "block_number": decoded["block_number"],
        "block_hash": decoded["block_hash"],
        "onchain_role_name": verified_onchain_role,
        "onchain_role_authorized": verified_onchain_auth,
        "wallet_governance_state": new_gov_state,
        "events": decoded["events"],
    }


def sync_user_onchain_role(target_user_id: int, actor_user_id: int | None = None) -> dict[str, Any]:
    """Read live getAccountRole from AuraTraceRegistry and reconcile DB governance state cleanly."""
    w3 = get_web3_client()
    if not w3.is_connected():
        raise WalletGovernanceError("Ethereum RPC endpoint unreachable.", 503)

    contract_addr = validate_and_checksum_address(current_app.config.get("CONTRACT_ADDRESS", ""))
    user = fetch_one(
        """
        SELECT user_id, role, is_active, approval_status,
               wallet_address, wallet_ownership_verified, wallet_governance_state
        FROM users
        WHERE user_id = %s
        """,
        (target_user_id,),
    )
    if not user:
        raise WalletGovernanceError("User account not found.", 404)
    if not user.get("wallet_address"):
        return {
            "user_id": target_user_id,
            "wallet_address": None,
            "wallet_governance_state": "unlinked",
            "onchain_role_name": None,
            "onchain_role_authorized": False,
        }

    wallet_addr = validate_and_checksum_address(user["wallet_address"])
    role_info = get_onchain_account_role(w3, contract_addr, wallet_addr)
    now = _utc_now()
    is_auth = bool(role_info["is_authorized"])
    onchain_role = role_info["role_name"]

    if not user.get("is_active") and is_auth:
        state = "revocation_pending"
        note = "Platform account suspended while on-chain role remains authorized; revokeAccount required."
    elif is_auth and onchain_role == user["role"] and user["approval_status"] == "approved" and user["wallet_ownership_verified"]:
        state = "role_authorized"
        note = f"Verified on-chain as {onchain_role}."
    elif is_auth and (onchain_role != user["role"] or not user["wallet_ownership_verified"]):
        state = "revoked_or_mismatched"
        note = f"Mismatch: on-chain role={onchain_role}, DB role={user['role']}, ownership_verified={bool(user['wallet_ownership_verified'])}."
    elif user["wallet_governance_state"] in ("role_authorized", "revocation_pending", "revoked_or_mismatched") and not is_auth:
        state = "revoked_or_mismatched"
        note = "Wallet has no active authorization on current contract deployment."
    elif user["wallet_ownership_verified"]:
        state = "ownership_verified"
        note = "Ownership verified; not yet authorized on-chain."
    else:
        state = "linked_unverified"
        note = "Wallet linked; awaiting EIP-191 ownership signature."

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            UPDATE users
            SET wallet_governance_state = %s,
                onchain_role_name = %s,
                onchain_role_authorized = %s,
                onchain_role_synced_at = %s,
                wallet_notes = %s
            WHERE user_id = %s
            """,
            (state, onchain_role, 1 if is_auth else 0, now, note[:255], target_user_id),
        )
        if state == "revoked_or_mismatched":
            cursor.execute(
                """
                INSERT INTO wallet_governance_events (
                    event_uuid, user_id, wallet_address, action_type, intended_role,
                    contract_address, chain_id, actor_admin_id, tx_status, error_message
                )
                VALUES (%s, %s, %s, 'mismatch_detected', %s, %s, %s, %s, 'recorded', %s)
                """,
                (
                    str(uuid.uuid4()),
                    target_user_id,
                    wallet_addr,
                    user["role"],
                    contract_addr,
                    int(w3.eth.chain_id),
                    actor_user_id,
                    note[:255],
                ),
            )

    return {
        "user_id": target_user_id,
        "wallet_address": wallet_addr,
        "wallet_governance_state": state,
        "onchain_role_name": onchain_role,
        "onchain_role_authorized": is_auth,
        "note": note,
    }


def mark_revocation_pending_on_suspend_tx(cursor, *, target_user_id: int, admin_user_id: int) -> None:
    """Atomic helper invoked during account suspension when a wallet was authorized on-chain."""
    cursor.execute(
        """
        SELECT wallet_address, onchain_role_authorized, wallet_governance_state, role
        FROM users
        WHERE user_id = %s
        """,
        (target_user_id,),
    )
    row = cursor.fetchone()
    if not row or not row.get("wallet_address"):
        return
    if row.get("onchain_role_authorized") or row.get("wallet_governance_state") in ("role_authorized", "role_pending"):
        cursor.execute(
            """
            UPDATE users
            SET wallet_governance_state = 'revocation_pending',
                wallet_notes = 'Account suspended in Flask; on-chain revokeAccount required.'
            WHERE user_id = %s
            """,
            (target_user_id,),
        )
        cursor.execute(
            """
            INSERT INTO wallet_governance_events (
                event_uuid, user_id, wallet_address, action_type, intended_role,
                actor_admin_id, tx_status, error_message
            )
            VALUES (%s, %s, %s, 'role_revocation_pending', %s, %s, 'recorded', %s)
            """,
            (
                str(uuid.uuid4()),
                target_user_id,
                row["wallet_address"],
                row["role"],
                admin_user_id,
                "Stakeholder account suspended; on-chain revokeAccount pending.",
            ),
        )


def list_wallet_governance_users(*, filter_state: str = "", page: int = 1, per_page: int = 20) -> dict[str, Any]:
    """List stakeholders with their wallet binding, ownership verification, and on-chain role status."""
    clauses = []
    params: list[Any] = []
    if filter_state in WALLET_STATE_LABELS:
        clauses.append("wallet_governance_state = %s")
        params.append(filter_state)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))
    total_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM users {where_sql}", tuple(params)) or {}
    total_items = int(total_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    page = min(page, total_pages)
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT user_id, full_name, email, role, organization_name, is_active, approval_status,
               wallet_address, wallet_ownership_verified, wallet_verified_at,
               wallet_governance_state, onchain_role_name, onchain_role_authorized,
               onchain_role_tx_hash, onchain_role_block_number, onchain_role_synced_at, wallet_notes
        FROM users
        {where_sql}
        ORDER BY FIELD(wallet_governance_state,
                       'revocation_pending', 'ownership_verified', 'role_pending',
                       'revoked_or_mismatched', 'linked_unverified', 'role_authorized', 'unlinked'),
                 user_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )
    for r in rows:
        r["wallet_state_label"] = WALLET_STATE_LABELS.get(r.get("wallet_governance_state") or "unlinked", "Unknown")

    summary = fetch_one(
        """
        SELECT
            COUNT(*) AS total_users,
            COALESCE(SUM(CASE WHEN wallet_governance_state = 'unlinked' THEN 1 ELSE 0 END), 0) AS unlinked_count,
            COALESCE(SUM(CASE WHEN wallet_governance_state = 'linked_unverified' THEN 1 ELSE 0 END), 0) AS linked_unverified_count,
            COALESCE(SUM(CASE WHEN wallet_governance_state = 'ownership_verified' THEN 1 ELSE 0 END), 0) AS ownership_verified_count,
            COALESCE(SUM(CASE WHEN wallet_governance_state = 'role_authorized' THEN 1 ELSE 0 END), 0) AS role_authorized_count,
            COALESCE(SUM(CASE WHEN wallet_governance_state = 'revocation_pending' THEN 1 ELSE 0 END), 0) AS revocation_pending_count,
            COALESCE(SUM(CASE WHEN wallet_governance_state = 'revoked_or_mismatched' THEN 1 ELSE 0 END), 0) AS mismatched_count
        FROM users
        """
    ) or {}

    return {
        "items": rows,
        "summary": summary,
        "page": page,
        "per_page": per_page,
        "total_items": total_items,
        "total_pages": total_pages,
    }
