"""Supply chain custody transfer service with strict MySQL locking and two-party consent."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from typing import Any
import uuid

from app.db import db_transaction, fetch_all, fetch_one
from app.models.users import list_users_by_role
from app.services.hashing import (
    TRANSFER_EVENT_TYPE,
    TRANSFER_SCHEMA_VERSION,
    hash_custody_transfer_event,
    verify_persisted_transfer_hash,
)

# Role-based Day 11 whole-batch transfer graph:
# sender_role -> (expected_recipient_role, transfer_stage, required_batch_status)
STAGE_TRANSITIONS: dict[str, tuple[str, str, str]] = {
    "farmer_collector": ("transporter", "collection_to_transport", "collected"),
    "transporter": ("processor", "transport_to_processor", "in_transit"),
    "processor": ("manufacturer", "processor_to_manufacturer", "qa_passed"),
}

ACTIVE_UNRESOLVED_STATUSES = ("initiated", "in_transit", "disputed")
ALLOWED_CAPTURE_METHODS = ("gps", "manual")
ALLOWED_TRANSFER_FILTERS = ("all", "initiated", "in_transit", "received", "disputed", "cancelled")

STAGE_LABELS = {
    "collection_to_transport": "Collector to Transporter",
    "transport_to_processor": "Transporter to Processor",
    "processor_to_manufacturer": "Processor to Manufacturer",
    "processor_to_qa": "Processor to QA Lab",
    "qa_to_manufacturer": "QA to Manufacturer",
    "storage_handoff": "Storage Handoff",
}


def _now_utc_naive() -> datetime:
    """Return current UTC datetime without tzinfo or microseconds for MySQL DATETIME."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _audit_cursor(
    cursor,
    *,
    actor_user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | str | None,
    details: dict[str, Any],
) -> None:
    """Append an audit log row using the active DB transaction cursor."""
    cursor.execute(
        """
        INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (
            actor_user_id,
            action,
            entity_type,
            str(entity_id) if entity_id is not None else None,
            json.dumps(details, ensure_ascii=False, sort_keys=True),
        ),
    )


def _parse_decimal(
    raw: Any,
    label: str,
    *,
    min_val: Decimal | None = None,
    max_val: Decimal | None = None,
    max_scale: int = 7,
    required: bool = False,
) -> tuple[Decimal | None, str | None]:
    """Validate finite Decimal input cleanly without float rounding."""
    text = (str(raw).strip() if raw is not None else "")
    if not text:
        if required:
            return None, f"{label} is required."
        return None, None
    try:
        dec = Decimal(text)
    except (InvalidOperation, ValueError):
        return None, f"{label} must be a valid decimal number."

    if not dec.is_finite():
        return None, f"{label} must be a finite number."

    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and (-exp) > max_scale:
        return None, f"{label} may have at most {max_scale} decimal places."

    if min_val is not None and dec < min_val:
        return None, f"{label} must be at least {min_val}."
    if max_val is not None and dec > max_val:
        return None, f"{label} must be at most {max_val}."

    return dec, None


def _parse_iso_utc_timestamp(raw: Any) -> datetime | None:
    """Parse browser ISO timestamp into naive UTC datetime clipped to seconds."""
    text = (str(raw).strip() if raw is not None else "")
    if not text:
        return None
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    return parsed.replace(microsecond=0)


def get_transfer_rule_for_sender(sender_role: str) -> tuple[str, str, str] | None:
    """Return (recipient_role, transfer_stage, required_batch_status) if role may initiate transfers."""
    return STAGE_TRANSITIONS.get((sender_role or "").strip())


def list_approved_recipients_for_sender(sender_role: str) -> list[dict[str, Any]]:
    """Return approved & active recipient accounts permitted by Day 11 transition rules."""
    rule = get_transfer_rule_for_sender(sender_role)
    if not rule:
        return []
    target_role, _, _ = rule
    return list_users_by_role(target_role)


def list_eligible_batches_for_custodian(user_id: int, sender_role: str) -> list[dict[str, Any]]:
    """Return batches currently held by `user_id` that are eligible for handover initiation."""
    rule = get_transfer_rule_for_sender(sender_role)
    if not rule:
        return []
    _, transfer_stage, required_status = rule
    extra_qa_clause = ""
    if transfer_stage == "processor_to_manufacturer":
        extra_qa_clause = """
          AND EXISTS (
              SELECT 1
              FROM processing_records pr_ok
              WHERE pr_ok.batch_id = hb.batch_id
          )
          AND EXISTS (
              SELECT 1
              FROM quality_reports qr_ok
              WHERE qr_ok.batch_id = hb.batch_id
                AND qr_ok.overall_status = 'passed'
                AND qr_ok.moisture_pct IS NOT NULL
                AND qr_ok.ash_content_pct IS NOT NULL
                AND qr_ok.heavy_metals_ppm IS NOT NULL
                AND qr_ok.pesticide_residue_pass = 1
                AND qr_ok.microbial_pass = 1
                AND qr_ok.visual_adulteration_pass = 1
                AND qr_ok.specification_reference IS NOT NULL
                AND qr_ok.acceptance_criteria IS NOT NULL
                AND qr_ok.certificate_path IS NOT NULL
                AND qr_ok.certificate_sha256 IS NOT NULL
                AND qr_ok.record_hash IS NOT NULL
                AND qr_ok.event_uuid IS NOT NULL
          )
        """
    return fetch_all(
        f"""
        SELECT
            hb.batch_id,
            hb.batch_code,
            hb.herb_id,
            hb.original_quantity,
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            hb.created_at,
            h.herb_name,
            h.botanical_name,
            cr.collection_region,
            cr.collection_type
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
        WHERE hb.current_custodian_id = %s
          AND hb.batch_status = %s
          AND hb.remaining_quantity > 0
          AND NOT EXISTS (
              SELECT 1
              FROM custody_transfers ct
              WHERE ct.batch_id = hb.batch_id
                AND ct.transfer_status IN ('initiated', 'in_transit', 'disputed')
          )
          {extra_qa_clause}
        ORDER BY hb.created_at DESC, hb.batch_id DESC
        """,
        (user_id, required_status),
    )


def _validate_handover_location(form_data: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate Day 10-consistent handover coordinates, accuracy, and capture timestamp."""
    errors: list[str] = []

    region = (form_data.get("handover_region") or "").strip()
    if len(region) < 3 or len(region) > 160:
        errors.append("Handover region / checkpoint location must be between 3 and 160 characters.")

    capture_method = (form_data.get("location_capture_method") or "manual").strip().lower()
    if capture_method not in ALLOWED_CAPTURE_METHODS:
        errors.append("Location capture method must be 'gps' or 'manual'.")
        capture_method = "manual"

    raw_lat = (form_data.get("transfer_latitude") or "").strip()
    raw_lng = (form_data.get("transfer_longitude") or "").strip()

    if bool(raw_lat) != bool(raw_lng):
        errors.append("Both latitude and longitude must be provided together when supplying coordinates.")

    lat_required = capture_method == "gps"
    lat, lat_err = _parse_decimal(
        raw_lat,
        "Handover latitude",
        min_val=Decimal("-90"),
        max_val=Decimal("90"),
        max_scale=7,
        required=lat_required,
    )
    lng, lng_err = _parse_decimal(
        raw_lng,
        "Handover longitude",
        min_val=Decimal("-180"),
        max_val=Decimal("180"),
        max_scale=7,
        required=lat_required,
    )
    if lat_err:
        errors.append(lat_err)
    if lng_err:
        errors.append(lng_err)

    accuracy_m: Decimal | None = None
    captured_at: datetime | None = None
    if capture_method == "gps":
        gps_confirmed = str(form_data.get("gps_confirmed") or "").strip().lower() in ("1", "true", "yes", "on")
        if not gps_confirmed:
            errors.append("Confirm the browser-captured GPS handover point on the map before submitting.")

        accuracy_m, acc_err = _parse_decimal(
            form_data.get("location_accuracy_m"),
            "Estimated GPS accuracy (m)",
            min_val=Decimal("0"),
            max_val=Decimal("100000"),
            max_scale=2,
            required=True,
        )
        if acc_err:
            errors.append(acc_err)

        captured_at = _parse_iso_utc_timestamp(form_data.get("location_captured_at"))
        if captured_at is None:
            errors.append("Device location capture timestamp is required for GPS mode.")

    if errors:
        return None, errors

    return {
        "handover_region": region,
        "capture_method": capture_method,
        "latitude": lat,
        "longitude": lng,
        "accuracy_m": accuracy_m,
        "captured_at": captured_at,
    }, []


def initiate_custody_transfer(
    sender_user_id: int,
    sender_role: str,
    form_data: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str], int]:
    """Create a pending two-party custody transfer request without yet shifting batch custody."""
    rule = get_transfer_rule_for_sender(sender_role)
    if not rule:
        return None, ["Your role is not authorized to initiate custody transfers."], 403

    expected_recipient_role, transfer_stage, required_batch_status = rule
    errors: list[str] = []

    raw_batch_id = (form_data.get("batch_id") or "").strip()
    raw_to_user_id = (form_data.get("to_user_id") or "").strip()
    transport_vehicle = (form_data.get("transport_vehicle") or "").strip()
    remarks = (form_data.get("remarks") or "").strip()

    try:
        batch_id = int(raw_batch_id)
        if batch_id <= 0:
            raise ValueError
    except ValueError:
        errors.append("Select a valid herb batch.")
        batch_id = 0

    try:
        to_user_id = int(raw_to_user_id)
        if to_user_id <= 0:
            raise ValueError
    except ValueError:
        errors.append("Select an approved recipient account.")
        to_user_id = 0

    if to_user_id and to_user_id == int(sender_user_id):
        errors.append("Self-transfer is prohibited; select a distinct recipient.")

    if len(transport_vehicle) < 2 or len(transport_vehicle) > 80:
        errors.append("Transport vehicle / carrier identifier (2–80 chars) is required.")

    if len(remarks) > 500:
        errors.append("Dispatch remarks cannot exceed 500 characters.")

    loc_data, loc_errors = _validate_handover_location(form_data)
    errors.extend(loc_errors)

    raw_qty = (form_data.get("transferred_quantity") or "").strip()
    submitted_qty, qty_err = _parse_decimal(
        raw_qty,
        "Transferred quantity",
        min_val=Decimal("0.001"),
        max_scale=3,
        required=bool(raw_qty),
    )
    if qty_err:
        errors.append(qty_err)

    raw_unit = (form_data.get("unit") or "").strip().lower()

    if errors:
        return None, errors, 400

    with db_transaction(dictionary=True) as (_, cursor):
        # Verify sender account remains active and approved
        cursor.execute(
            "SELECT user_id, role, is_active, approval_status, full_name FROM users WHERE user_id = %s",
            (sender_user_id,),
        )
        sender = cursor.fetchone()
        if not sender or not sender["is_active"] or sender["approval_status"] != "approved":
            return None, ["Sender account is inactive or not approved."], 403

        # Consistent lock order: herb_batches first, then custody_transfers
        cursor.execute(
            """
            SELECT hb.batch_id, hb.batch_code, hb.current_custodian_id, hb.remaining_quantity,
                   hb.unit, hb.batch_status, h.herb_name
            FROM herb_batches hb
            JOIN herbs h ON h.herb_id = hb.herb_id
            WHERE hb.batch_id = %s
            FOR UPDATE
            """,
            (batch_id,),
        )
        batch = cursor.fetchone()
        if not batch:
            return None, ["Herb batch not found."], 404

        if int(batch["current_custodian_id"]) != int(sender_user_id):
            return None, ["Only the current batch custodian may initiate a custody transfer."], 403

        # Lock existing custody transfers on this batch to prevent concurrent duplicate dispatches
        cursor.execute(
            """
            SELECT transfer_id, transfer_status
            FROM custody_transfers
            WHERE batch_id = %s
              AND transfer_status IN ('initiated', 'in_transit', 'disputed')
            FOR UPDATE
            """,
            (batch_id,),
        )
        blocking_transfer = cursor.fetchone()
        if blocking_transfer:
            status_word = blocking_transfer["transfer_status"]
            return None, [
                f"Batch {batch['batch_code']} already has an active or unresolved ({status_word}) transfer "
                f"(#{blocking_transfer['transfer_id']}). Accept, dispute, or close it before initiating another transfer."
            ], 409

        if Decimal(str(batch["remaining_quantity"])) <= 0:
            return None, ["Batch has zero remaining quantity and cannot be transferred."], 409

        if batch["batch_status"] != required_batch_status:
            return None, [
                f"Batch {batch['batch_code']} is in '{batch['batch_status']}' state; "
                f"expected '{required_batch_status}' for stage '{transfer_stage}'."
            ], 409

        if transfer_stage == "processor_to_manufacturer":
            cursor.execute(
                "SELECT processing_id FROM processing_records WHERE batch_id = %s LIMIT 1",
                (batch_id,),
            )
            if cursor.fetchone() is None:
                return None, ["Batch lacks a completed processing record and cannot transfer to manufacturing."], 409
            from app.services.quality_service import verify_batch_quality_clearance

            _, qa_err = verify_batch_quality_clearance(cursor, batch_id)
            if qa_err:
                return None, [qa_err], 409

        batch_qty = Decimal(str(batch["remaining_quantity"])).quantize(Decimal("0.001"))
        if submitted_qty is not None and submitted_qty.quantize(Decimal("0.001")) != batch_qty:
            return None, [
                f"Whole-batch transfer only: quantity must equal current batch quantity ({batch_qty} {batch['unit']})."
            ], 400

        if raw_unit and raw_unit != batch["unit"]:
            return None, [f"Unit must match batch unit ({batch['unit']})."], 400

        cursor.execute(
            """
            SELECT user_id, full_name, role, organization_name, is_active, approval_status
            FROM users
            WHERE user_id = %s
            """,
            (to_user_id,),
        )
        recipient = cursor.fetchone()
        if not recipient:
            return None, ["Selected recipient account does not exist."], 400

        if recipient["role"] != expected_recipient_role:
            return None, [
                f"Invalid role transition: '{sender_role}' may only transfer to '{expected_recipient_role}', "
                f"not '{recipient['role']}'."
            ], 403

        if not recipient["is_active"] or recipient["approval_status"] != "approved":
            return None, ["Selected recipient is inactive, suspended, or not approved."], 403

        event_uuid = str(uuid.uuid4())
        dispatch_time = _now_utc_naive()

        cursor.execute(
            """
            INSERT INTO custody_transfers (
                batch_id, event_uuid, from_user_id, to_user_id, transfer_stage,
                transferred_quantity, unit, handover_region,
                transfer_latitude, transfer_longitude, location_accuracy_m,
                location_capture_method, location_captured_at,
                transport_vehicle, dispatch_time, received_time, transfer_status,
                remarks, decision_reason, decided_by, decided_at,
                record_hash, hash_schema_version
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s,
                %s, %s,
                %s, %s, NULL, 'initiated',
                %s, NULL, NULL, NULL,
                NULL, %s
            )
            """,
            (
                batch_id,
                event_uuid,
                sender_user_id,
                to_user_id,
                transfer_stage,
                batch_qty,
                batch["unit"],
                loc_data["handover_region"],
                loc_data["latitude"],
                loc_data["longitude"],
                loc_data["accuracy_m"],
                loc_data["capture_method"],
                loc_data["captured_at"],
                transport_vehicle,
                dispatch_time,
                remarks or None,
                TRANSFER_SCHEMA_VERSION,
            ),
        )
        transfer_id = int(cursor.lastrowid)

        _audit_cursor(
            cursor,
            actor_user_id=sender_user_id,
            action="CUSTODY_TRANSFER_INITIATED",
            entity_type="custody_transfer",
            entity_id=transfer_id,
            details={
                "batch_id": batch_id,
                "batch_code": batch["batch_code"],
                "event_uuid": event_uuid,
                "from_user_id": int(sender_user_id),
                "to_user_id": int(to_user_id),
                "transfer_stage": transfer_stage,
                "transferred_quantity": str(batch_qty),
                "unit": batch["unit"],
                "handover_region": loc_data["handover_region"],
                "capture_method": loc_data["capture_method"],
            },
        )

    return {
        "transfer_id": transfer_id,
        "event_uuid": event_uuid,
        "batch_code": batch["batch_code"],
        "transfer_stage": transfer_stage,
        "recipient_name": recipient["full_name"],
        "transferred_quantity": str(batch_qty),
        "unit": batch["unit"],
    }, [], 201


def _lock_transfer_and_batch(cursor, transfer_id: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Peek batch_id then lock herb_batches before custody_transfers in fixed order."""
    cursor.execute(
        "SELECT batch_id FROM custody_transfers WHERE transfer_id = %s",
        (transfer_id,),
    )
    peek = cursor.fetchone()
    if not peek:
        return None, None

    cursor.execute(
        """
        SELECT hb.*, h.herb_name
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE hb.batch_id = %s
        FOR UPDATE
        """,
        (peek["batch_id"],),
    )
    batch = cursor.fetchone()

    cursor.execute(
        "SELECT * FROM custody_transfers WHERE transfer_id = %s FOR UPDATE",
        (transfer_id,),
    )
    transfer = cursor.fetchone()
    return transfer, batch


def accept_custody_transfer(
    transfer_id: int,
    actor_user_id: int,
    actor_role: str,
    decision_note: str = "",
) -> tuple[dict[str, Any] | None, list[str], int]:
    """Atomically accept a pending custody transfer, shift custodian, compute hash, and queue pending tx."""
    clean_note = (decision_note or "").strip()
    if len(clean_note) > 500:
        return None, ["Acceptance note cannot exceed 500 characters."], 400

    with db_transaction(dictionary=True) as (_, cursor):
        transfer, batch = _lock_transfer_and_batch(cursor, transfer_id)
        if not transfer or not batch:
            return None, ["Custody transfer record not found."], 404

        if int(transfer["to_user_id"]) != int(actor_user_id):
            return None, ["Only the designated recipient may accept this custody transfer."], 403

        if transfer["transfer_status"] not in ("initiated", "in_transit"):
            return None, [
                f"Transfer #{transfer_id} is already '{transfer['transfer_status']}' and cannot be accepted."
            ], 409

        cursor.execute(
            "SELECT user_id, role, is_active, approval_status FROM users WHERE user_id IN (%s, %s)",
            (transfer["from_user_id"], transfer["to_user_id"]),
        )
        users_map = {int(u["user_id"]): u for u in cursor.fetchall()}
        sender = users_map.get(int(transfer["from_user_id"]))
        recipient = users_map.get(int(transfer["to_user_id"]))

        if not recipient or not recipient["is_active"] or recipient["approval_status"] != "approved":
            return None, ["Recipient account is inactive, suspended, or unapproved."], 403
        if not sender or not sender["is_active"] or sender["approval_status"] != "approved":
            return None, ["Initiating sender account is no longer active or approved."], 403

        sender_rule = get_transfer_rule_for_sender(sender["role"])
        if not sender_rule or sender_rule[0] != actor_role or sender_rule[1] != transfer["transfer_stage"]:
            return None, ["Recipient role no longer matches the permitted handover stage."], 403

        if int(batch["current_custodian_id"]) != int(transfer["from_user_id"]):
            return None, ["Current custodian mismatch; batch ownership has changed unexpectedly."], 409

        batch_qty = Decimal(str(batch["remaining_quantity"])).quantize(Decimal("0.001"))
        tx_qty = Decimal(str(transfer["transferred_quantity"])).quantize(Decimal("0.001"))
        if batch_qty != tx_qty or batch["unit"] != transfer["unit"]:
            return None, ["Whole-batch integrity mismatch between transfer and current batch stock."], 409

        if transfer["transfer_stage"] == "processor_to_manufacturer":
            if batch["batch_status"] != "qa_passed":
                return None, [
                    f"Batch is currently '{batch['batch_status']}'; only 'qa_passed' batches can transfer to a manufacturer."
                ], 409
            from app.services.quality_service import verify_batch_quality_clearance

            _, qa_err = verify_batch_quality_clearance(cursor, int(batch["batch_id"]))
            if qa_err:
                return None, [qa_err], 409
            next_batch_status = "qa_passed"
        else:
            if batch["batch_status"] not in ("collected", "in_transit"):
                return None, [f"Batch is currently '{batch['batch_status']}' and cannot accept transfer."], 409
            next_batch_status = "in_transit"

        received_time = _now_utc_naive()
        event_uuid = transfer["event_uuid"] or str(uuid.uuid4())
        handover_region = transfer.get("handover_region") or "Verified Handover Point"

        canonical_json, data_hash = hash_custody_transfer_event(
            event_uuid=event_uuid,
            batch_code=batch["batch_code"],
            from_user_id=transfer["from_user_id"],
            to_user_id=transfer["to_user_id"],
            transfer_stage=transfer["transfer_stage"],
            transferred_quantity=transfer["transferred_quantity"],
            unit=transfer["unit"],
            handover_region=handover_region,
            transfer_latitude=transfer.get("transfer_latitude"),
            transfer_longitude=transfer.get("transfer_longitude"),
            location_capture_method=transfer.get("location_capture_method") or "manual",
            location_accuracy_m=transfer.get("location_accuracy_m"),
            location_captured_at=transfer.get("location_captured_at"),
            transport_vehicle=transfer.get("transport_vehicle"),
            dispatch_time=transfer["dispatch_time"],
            received_time=received_time,
            remarks=transfer.get("remarks"),
            schema_version=TRANSFER_SCHEMA_VERSION,
        )

        cursor.execute(
            """
            UPDATE custody_transfers
            SET event_uuid = %s,
                handover_region = %s,
                received_time = %s,
                transfer_status = 'received',
                decision_reason = %s,
                decided_by = %s,
                decided_at = %s,
                record_hash = %s,
                hash_schema_version = %s
            WHERE transfer_id = %s
            """,
            (
                event_uuid,
                handover_region,
                received_time,
                clean_note or None,
                actor_user_id,
                received_time,
                data_hash,
                TRANSFER_SCHEMA_VERSION,
                transfer_id,
            ),
        )

        # Preserve qa_passed for processor -> manufacturer handoffs; otherwise advance to in_transit.
        cursor.execute(
            """
            UPDATE herb_batches
            SET current_custodian_id = %s,
                batch_status = %s
            WHERE batch_id = %s
            """,
            (actor_user_id, next_batch_status, batch["batch_id"]),
        )

        cursor.execute(
            """
            INSERT INTO blockchain_transactions (
                event_uuid, entity_type, entity_id, batch_code, event_type,
                data_hash, tx_hash, tx_status
            )
            VALUES (%s, 'custody_transfer', %s, %s, %s, %s, NULL, 'pending')
            """,
            (
                event_uuid,
                transfer_id,
                batch["batch_code"],
                TRANSFER_EVENT_TYPE,
                data_hash,
            ),
        )

        _audit_cursor(
            cursor,
            actor_user_id=actor_user_id,
            action="CUSTODY_TRANSFER_ACCEPTED",
            entity_type="custody_transfer",
            entity_id=transfer_id,
            details={
                "batch_id": int(batch["batch_id"]),
                "batch_code": batch["batch_code"],
                "event_uuid": event_uuid,
                "from_user_id": int(transfer["from_user_id"]),
                "to_user_id": int(actor_user_id),
                "transfer_stage": transfer["transfer_stage"],
                "data_hash": data_hash,
                "new_batch_status": next_batch_status,
                "canonical_bytes": len(canonical_json.encode("utf-8")),
            },
        )

    return {
        "transfer_id": transfer_id,
        "batch_code": batch["batch_code"],
        "event_uuid": event_uuid,
        "data_hash": data_hash,
        "new_custodian_id": int(actor_user_id),
        "new_batch_status": next_batch_status,
    }, [], 200


def dispute_custody_transfer(
    transfer_id: int,
    actor_user_id: int,
    reason: str,
) -> tuple[dict[str, Any] | None, list[str], int]:
    """Recipient disputes a pending custody transfer; custody and quantities remain unchanged."""
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 5 or len(clean_reason) > 500:
        return None, ["Dispute reason must be between 5 and 500 characters."], 400

    with db_transaction(dictionary=True) as (_, cursor):
        transfer, batch = _lock_transfer_and_batch(cursor, transfer_id)
        if not transfer or not batch:
            return None, ["Custody transfer record not found."], 404

        if int(transfer["to_user_id"]) != int(actor_user_id):
            return None, ["Only the designated recipient may dispute this transfer."], 403

        if transfer["transfer_status"] not in ("initiated", "in_transit"):
            return None, [
                f"Transfer #{transfer_id} is '{transfer['transfer_status']}' and cannot be disputed."
            ], 409

        decided_at = _now_utc_naive()
        cursor.execute(
            """
            UPDATE custody_transfers
            SET transfer_status = 'disputed',
                decision_reason = %s,
                decided_by = %s,
                decided_at = %s
            WHERE transfer_id = %s
            """,
            (clean_reason, actor_user_id, decided_at, transfer_id),
        )

        _audit_cursor(
            cursor,
            actor_user_id=actor_user_id,
            action="CUSTODY_TRANSFER_DISPUTED",
            entity_type="custody_transfer",
            entity_id=transfer_id,
            details={
                "batch_id": int(batch["batch_id"]),
                "batch_code": batch["batch_code"],
                "from_user_id": int(transfer["from_user_id"]),
                "to_user_id": int(transfer["to_user_id"]),
                "reason": clean_reason,
            },
        )

    return {
        "transfer_id": transfer_id,
        "batch_code": batch["batch_code"],
        "transfer_status": "disputed",
    }, [], 200


def cancel_custody_transfer(
    transfer_id: int,
    actor_user_id: int,
    reason: str,
) -> tuple[dict[str, Any] | None, list[str], int]:
    """Sender cancels a pending or disputed transfer so the batch can be safely re-dispatched."""
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 5 or len(clean_reason) > 500:
        return None, ["Cancellation reason must be between 5 and 500 characters."], 400

    with db_transaction(dictionary=True) as (_, cursor):
        transfer, batch = _lock_transfer_and_batch(cursor, transfer_id)
        if not transfer or not batch:
            return None, ["Custody transfer record not found."], 404

        if int(transfer["from_user_id"]) != int(actor_user_id):
            return None, ["Only the initiating sender may cancel this custody transfer."], 403

        if transfer["transfer_status"] not in ("initiated", "in_transit", "disputed"):
            return None, [
                f"Transfer #{transfer_id} is already '{transfer['transfer_status']}' and cannot be cancelled."
            ], 409

        decided_at = _now_utc_naive()
        cursor.execute(
            """
            UPDATE custody_transfers
            SET transfer_status = 'cancelled',
                decision_reason = %s,
                decided_by = %s,
                decided_at = %s
            WHERE transfer_id = %s
            """,
            (clean_reason, actor_user_id, decided_at, transfer_id),
        )

        _audit_cursor(
            cursor,
            actor_user_id=actor_user_id,
            action="CUSTODY_TRANSFER_CANCELLED",
            entity_type="custody_transfer",
            entity_id=transfer_id,
            details={
                "batch_id": int(batch["batch_id"]),
                "batch_code": batch["batch_code"],
                "prior_status": transfer["transfer_status"],
                "reason": clean_reason,
            },
        )

    return {
        "transfer_id": transfer_id,
        "batch_code": batch["batch_code"],
        "transfer_status": "cancelled",
    }, [], 200


def list_transfers_for_viewer(
    viewer_user_id: int,
    viewer_role: str,
    *,
    direction: str = "all",
    status_filter: str = "all",
    search: str = "",
    page: int = 1,
    per_page: int = 15,
) -> dict[str, Any]:
    """List custody transfers scoped strictly to participant unless administrator."""
    clauses: list[str] = []
    params: list[Any] = []

    if viewer_role == "administrator":
        if direction == "incoming":
            clauses.append("ct.transfer_status IN ('initiated', 'in_transit')")
        elif direction == "outgoing":
            clauses.append("ct.transfer_status IN ('received', 'disputed', 'cancelled')")
    else:
        if direction == "incoming":
            clauses.append("ct.to_user_id = %s")
            params.append(viewer_user_id)
        elif direction == "outgoing":
            clauses.append("ct.from_user_id = %s")
            params.append(viewer_user_id)
        else:
            clauses.append("(ct.from_user_id = %s OR ct.to_user_id = %s)")
            params.extend([viewer_user_id, viewer_user_id])

    if status_filter in ALLOWED_TRANSFER_FILTERS and status_filter != "all":
        clauses.append("ct.transfer_status = %s")
        params.append(status_filter)

    clean_search = (search or "").strip()
    if clean_search:
        escaped = clean_search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        clauses.append(
            "(hb.batch_code LIKE %s OR h.herb_name LIKE %s OR u_from.full_name LIKE %s "
            "OR u_to.full_name LIKE %s OR COALESCE(ct.handover_region, '') LIKE %s)"
        )
        params.extend([like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        {where_sql}
        """,
        tuple(params),
    ) or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT
            ct.*,
            hb.batch_code,
            hb.batch_status,
            h.herb_name,
            h.botanical_name,
            u_from.full_name AS from_name,
            u_from.role AS from_role,
            u_to.full_name AS to_name,
            u_to.role AS to_role,
            bt.tx_status AS blockchain_status,
            cr.collection_type
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'custody_transfer'
              AND bt.entity_id = ct.transfer_id
        {where_sql}
        ORDER BY ct.dispatch_time DESC, ct.transfer_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    return {
        "transfers": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def build_batch_custody_timeline(batch: dict[str, Any], collection: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return actual chronological custody timeline events plus raw transfer rows for `batch`."""
    transfers = fetch_all(
        """
        SELECT
            ct.*,
            u_from.full_name AS from_name,
            u_from.role AS from_role,
            u_to.full_name AS to_name,
            u_to.role AS to_role,
            u_dec.full_name AS decided_by_name,
            bt.tx_status AS blockchain_status,
            bt.event_uuid AS bt_event_uuid
        FROM custody_transfers ct
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        LEFT JOIN users u_dec ON u_dec.user_id = ct.decided_by
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'custody_transfer'
              AND bt.entity_id = ct.transfer_id
        WHERE ct.batch_id = %s
        ORDER BY ct.dispatch_time ASC, ct.transfer_id ASC
        """,
        (batch["batch_id"],),
    )

    timeline: list[dict[str, Any]] = [
        {
            "stage": "Origin Collection Registered",
            "status": "completed",
            "timestamp": batch["created_at"],
            "details": (
                f"Registered {batch['original_quantity']} {batch['unit']} of {batch['herb_name']} "
                f"({collection['collection_type'].replace('_', ' ') if collection else 'harvest'}) "
                f"from {collection['collection_region'] if collection else 'origin'}."
            ),
        }
    ]

    def _append_transfer_events(rows: list[dict[str, Any]]) -> None:
        for t in rows:
            stage_title = STAGE_LABELS.get(t["transfer_stage"], t["transfer_stage"].replace("_", " ").title())
            region_txt = t.get("handover_region") or "Region recorded"
            vehicle_txt = f" via {t['transport_vehicle']}" if t.get("transport_vehicle") else ""
            timeline.append(
                {
                    "stage": f"Transfer #{t['transfer_id']} Initiated ({stage_title})",
                    "status": "initiated",
                    "timestamp": t["dispatch_time"],
                    "details": (
                        f"{t['from_name']} initiated handover of {t['transferred_quantity']} {t['unit']} "
                        f"to {t['to_name']} at {region_txt}{vehicle_txt}."
                    ),
                }
            )
            if t["transfer_status"] == "received":
                timeline.append(
                    {
                        "stage": f"Transfer #{t['transfer_id']} Accepted",
                        "status": "completed",
                        "timestamp": t.get("received_time") or t.get("decided_at"),
                        "details": (
                            f"{t['to_name']} accepted custody. Current custodian became {t['to_name']}. "
                            f"Pending SHA-256 blockchain anchor prepared."
                        ),
                    }
                )
            elif t["transfer_status"] == "disputed":
                timeline.append(
                    {
                        "stage": f"Transfer #{t['transfer_id']} Disputed",
                        "status": "disputed",
                        "timestamp": t.get("decided_at"),
                        "details": (
                            f"{t.get('decided_by_name') or t['to_name']} disputed handover: "
                            f"{t.get('decision_reason') or 'No reason given'}. Custody unchanged."
                        ),
                    }
                )
            elif t["transfer_status"] == "cancelled":
                timeline.append(
                    {
                        "stage": f"Transfer #{t['transfer_id']} Cancelled",
                        "status": "cancelled",
                        "timestamp": t.get("decided_at"),
                        "details": (
                            f"{t.get('decided_by_name') or t['from_name']} closed handover: "
                            f"{t.get('decision_reason') or 'Cancelled before acceptance'}. Custody unchanged."
                        ),
                    }
                )

    pre_qa_transfers = [t for t in transfers if t["transfer_stage"] != "processor_to_manufacturer"]
    post_qa_transfers = [t for t in transfers if t["transfer_stage"] == "processor_to_manufacturer"]
    _append_transfer_events(pre_qa_transfers)

    proc_records = fetch_all(
        """
        SELECT pr.*, u_p.full_name AS processor_name, bt.tx_status AS blockchain_status
        FROM processing_records pr
        JOIN users u_p ON u_p.user_id = pr.processor_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'processing_record'
              AND bt.entity_id = pr.processing_id
        WHERE pr.batch_id = %s
        ORDER BY pr.processed_at ASC, pr.processing_id ASC
        """,
        (batch["batch_id"],),
    )
    for pr in proc_records:
        yield_txt = f" ({pr['yield_pct']}% yield)" if pr.get("yield_pct") is not None else ""
        timeline.append(
            {
                "stage": f"Processing #{pr['processing_id']} Completed ({pr['process_type'].title()})",
                "status": "completed",
                "timestamp": pr["processed_at"],
                "details": (
                    f"{pr['processor_name']} processed {pr['input_quantity']} {pr['unit']} -> "
                    f"{pr['output_quantity']} {pr['unit']}{yield_txt} at {pr['facility_location']}. "
                    f"Pending SHA-256 blockchain anchor ({pr.get('blockchain_status') or 'pending'})."
                ),
            }
        )

    qa_reports = fetch_all(
        """
        SELECT
            qr.*,
            u_qa.full_name AS inspector_name,
            bt.tx_status AS blockchain_status
        FROM quality_reports qr
        JOIN users u_qa ON u_qa.user_id = qr.inspector_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'quality_report'
              AND bt.entity_id = qr.report_id
        WHERE qr.batch_id = %s
        ORDER BY qr.tested_at ASC, qr.report_id ASC
        """,
        (batch["batch_id"],),
    )
    for qr in qa_reports:
        verdict = qr["overall_status"]
        if verdict == "passed":
            stage_label = f"Quality Inspection Passed ({qr['report_code']})"
            ev_status = "completed"
        elif verdict == "failed":
            stage_label = f"Quality Inspection Failed ({qr['report_code']})"
            ev_status = "qa_failed"
        else:
            stage_label = f"Quality Inspection Recorded ({qr['report_code']})"
            ev_status = "qa_pending"

        details_parts = [f"Inspector {qr['inspector_name']} at {qr.get('laboratory_name') or 'Authorized QA Lab'}"]
        if qr.get("moisture_pct") is not None:
            details_parts.append(f"Moisture {qr['moisture_pct']}%")
        if qr.get("heavy_metals_ppm") is not None:
            details_parts.append(f"Heavy Metals {qr['heavy_metals_ppm']} ppm")
        details_parts.append(
            f"Pesticide {'Pass' if qr.get('pesticide_residue_pass') else 'Fail'} / "
            f"Microbial {'Pass' if qr.get('microbial_pass') else 'Fail'}"
        )
        details_parts.append(
            f"Pending SHA-256 blockchain anchor ({qr.get('blockchain_status') or 'pending'})."
        )
        timeline.append(
            {
                "stage": stage_label,
                "status": ev_status,
                "timestamp": qr["tested_at"],
                "details": " — ".join(details_parts),
            }
        )

    _append_transfer_events(post_qa_transfers)

    product_allocs = fetch_all(
        """
        SELECT
            pi.quantity_used,
            pi.unit,
            pi.percentage_share,
            p.product_code,
            p.product_name,
            p.formulation_type,
            p.manufactured_at,
            p.created_at,
            u_mfg.full_name AS manufacturer_name,
            bt.tx_status AS blockchain_status
        FROM product_ingredients pi
        JOIN products p ON p.product_id = pi.product_id
        JOIN users u_mfg ON u_mfg.user_id = p.manufacturer_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'product'
              AND bt.entity_id = p.product_id
        WHERE pi.batch_id = %s
        ORDER BY COALESCE(p.manufactured_at, p.created_at) ASC, pi.ingredient_id ASC
        """,
        (batch["batch_id"],),
    )
    for alloc in product_allocs:
        share_txt = f" ({alloc['percentage_share']}% of mix)" if alloc.get("percentage_share") is not None else ""
        timeline.append(
            {
                "stage": f"Allocated to Product {alloc['product_code']} ({alloc['product_name']})",
                "status": "completed",
                "timestamp": alloc.get("manufactured_at") or alloc["created_at"],
                "details": (
                    f"{alloc['manufacturer_name']} allocated {alloc['quantity_used']} {alloc['unit']}{share_txt} "
                    f"into {alloc['formulation_type']}. Pending SHA-256 blockchain anchor ({alloc.get('blockchain_status') or 'pending'})."
                ),
            }
        )

    batch_state_row = fetch_one(
        "SELECT batch_status, updated_at FROM herb_batches WHERE batch_id = %s",
        (batch["batch_id"],),
    )
    if batch_state_row and batch_state_row["batch_status"] == "qa_pending":
        timeline.append(
            {
                "stage": "Quality Inspection Pending",
                "status": "qa_pending",
                "timestamp": batch_state_row["updated_at"],
                "details": "Batch is queued in Quality Inspector dashboard awaiting Day 13 laboratory inspection.",
            }
        )

    return timeline, transfers


def get_transfer_detail_for_viewer(
    transfer_id: int,
    viewer_user_id: int,
    viewer_role: str,
) -> tuple[dict[str, Any] | None, int]:
    """Return full transfer details strictly to sender, recipient, or read-only administrator."""
    transfer = fetch_one(
        """
        SELECT
            ct.*,
            hb.batch_code,
            hb.batch_status,
            hb.original_quantity,
            hb.remaining_quantity,
            hb.current_custodian_id,
            hb.created_at AS batch_created_at,
            h.herb_name,
            h.botanical_name,
            u_from.full_name AS from_name,
            u_from.role AS from_role,
            u_from.organization_name AS from_org,
            u_to.full_name AS to_name,
            u_to.role AS to_role,
            u_to.organization_name AS to_org,
            u_cust.full_name AS current_custodian_name,
            u_dec.full_name AS decided_by_name,
            cr.collection_type,
            cr.collection_region,
            bt.tx_record_id,
            bt.event_uuid AS bt_event_uuid,
            bt.data_hash AS bt_data_hash,
            bt.tx_hash,
            bt.block_number,
            bt.tx_status AS blockchain_status
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        LEFT JOIN users u_dec ON u_dec.user_id = ct.decided_by
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'custody_transfer'
              AND bt.entity_id = ct.transfer_id
        WHERE ct.transfer_id = %s
        """,
        (transfer_id,),
    )
    if transfer is None:
        return None, 404

    is_participant = int(viewer_user_id) in (int(transfer["from_user_id"]), int(transfer["to_user_id"]))
    if viewer_role != "administrator" and not is_participant:
        return None, 403

    hash_verified, recomputed_hash, canonical_json = verify_persisted_transfer_hash(
        batch_code=transfer["batch_code"],
        transfer_row=transfer,
    )

    batch_for_timeline = {
        "batch_id": transfer["batch_id"],
        "batch_code": transfer["batch_code"],
        "herb_name": transfer["herb_name"],
        "original_quantity": transfer["original_quantity"],
        "unit": transfer["unit"],
        "created_at": transfer["batch_created_at"],
    }
    collection_stub = {
        "collection_type": transfer.get("collection_type") or "harvest",
        "collection_region": transfer.get("collection_region") or "origin",
    }
    timeline, _ = build_batch_custody_timeline(batch_for_timeline, collection_stub)

    is_admin_readonly = viewer_role == "administrator"
    status_val = transfer["transfer_status"]
    can_accept = (not is_admin_readonly) and int(viewer_user_id) == int(transfer["to_user_id"]) and status_val in ("initiated", "in_transit")
    can_dispute = can_accept
    can_cancel = (not is_admin_readonly) and int(viewer_user_id) == int(transfer["from_user_id"]) and status_val in ("initiated", "in_transit", "disputed")

    return {
        "transfer": transfer,
        "hash_verified": hash_verified,
        "recomputed_hash": recomputed_hash,
        "canonical_json": canonical_json,
        "timeline": timeline,
        "can_accept": can_accept,
        "can_dispute": can_dispute,
        "can_cancel": can_cancel,
        "is_admin_readonly": is_admin_readonly,
        "is_sensitive_wild": transfer.get("collection_type") == "wild_harvested",
        "stage_label": STAGE_LABELS.get(transfer["transfer_stage"], transfer["transfer_stage"]),
    }, 200
