"""Blockchain transaction tracking and immutable audit logging data access."""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from app.db import execute_statement


VALID_BLOCKCHAIN_TX_STATUSES = (
    "pending",
    "blocked_prerequisites",
    "awaiting_signature",
    "submitted",
    "confirmed",
    "failed",
    "reconciliation_required",
)


def create_blockchain_transaction(
    entity_type: str,
    entity_id: int,
    event_type: str,
    data_hash: str,
    batch_code: str | None = None,
    tx_status: str = "pending",
    event_uuid: str | None = None,
) -> int:
    """Record a blockchain-ready event anchor before or during on-chain submission."""
    if tx_status not in VALID_BLOCKCHAIN_TX_STATUSES:
        raise ValueError(f"tx_status must be one of {VALID_BLOCKCHAIN_TX_STATUSES}.")

    ev_id = event_uuid or str(uuid.uuid4())
    query = """
        INSERT INTO blockchain_transactions (
            event_uuid, entity_type, entity_id, batch_code,
            event_type, data_hash, tx_status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """
    return execute_statement(
        query,
        (ev_id, entity_type, entity_id, batch_code, event_type.strip(), data_hash.strip(), tx_status),
    )


def update_blockchain_transaction_status(
    tx_record_id: int,
    tx_status: str,
    tx_hash: str | None = None,
    block_number: int | None = None,
    contract_address: str | None = None,
    confirmed_at: datetime | None = None,
    error_message: str | None = None,
) -> None:
    """Update a blockchain transaction state after genuine submission/confirmation."""
    if tx_status not in VALID_BLOCKCHAIN_TX_STATUSES:
        raise ValueError(f"tx_status must be one of {VALID_BLOCKCHAIN_TX_STATUSES}.")

    query = """
        UPDATE blockchain_transactions
        SET tx_status = %s,
            tx_hash = %s,
            block_number = %s,
            contract_address = %s,
            confirmed_at = %s,
            error_message = %s
        WHERE tx_record_id = %s
    """
    execute_statement(
        query,
        (tx_status, tx_hash, block_number, contract_address, confirmed_at, error_message, tx_record_id),
    )


def log_audit_event(
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    actor_user_id: int | None = None,
    details: dict | None = None,
    ip_address: str | None = None,
) -> int:
    """Append an immutable entry to `audit_logs`."""
    query = """
        INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
        VALUES (%s, %s, %s, %s, %s, %s)
    """
    details_str = json.dumps(details) if details is not None else None
    return execute_statement(
        query,
        (actor_user_id, action.strip(), entity_type.strip(), entity_id, details_str, ip_address),
    )
