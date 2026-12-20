"""Botanical processing, Decimal yield accounting, moisture validation, and QA readiness service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from typing import Any
import uuid

from app.db import db_transaction, fetch_all, fetch_one
from app.services.custody_service import build_batch_custody_timeline
from app.services.hashing import (
    PROCESSING_EVENT_TYPE,
    PROCESSING_SCHEMA_VERSION,
    hash_processing_event,
    verify_persisted_processing_hash,
)
from app.services.upload_security import (
    UploadValidationError,
    delete_photo_file,
    sanitize_and_prepare_photo,
    write_prepared_photo,
)

ALLOWED_PROCESS_TYPES = (
    "cleaning",
    "drying",
    "sorting",
    "grading",
    "cutting",
    "grinding",
    "powdering",
    "extraction",
    "packaging",
    "other",
)

# Physical botanical processes that remove moisture/debris without adding external dry solids or excipients.
SOLIDS_CONSERVING_PROCESS_TYPES = (
    "cleaning",
    "drying",
    "sorting",
    "grading",
    "cutting",
    "grinding",
    "powdering",
    "packaging",
)

PROCESS_TYPE_LABELS = {
    "cleaning": "Cleaning & Washing",
    "drying": "Controlled Shade / Thermal Drying",
    "sorting": "Botanical Sorting & De-stoning",
    "grading": "Size & Potency Grading",
    "cutting": "Chopped / Cut Stem & Root Prep",
    "grinding": "Coarse Grinding",
    "powdering": "Fine Churna Powdering",
    "extraction": "Aqueous / Solvent Extraction (Mass-Balanced)",
    "packaging": "Intermediate Bulk Packaging",
    "other": "Other Documented Processing Method",
}

ALLOWED_BATCH_SORT_COLUMNS = {
    "received_at": "received_at",
    "batch_code": "hb.batch_code",
    "herb_name": "h.herb_name",
    "quantity": "hb.remaining_quantity",
    "batch_status": "hb.batch_status",
}


def validate_processing_dry_matter_balance(
    *,
    process_type: str,
    input_qty: Decimal,
    output_qty: Decimal,
    moisture_before: Decimal | None,
    moisture_after: Decimal | None,
    unit: str,
) -> str | None:
    """Enforce dry-matter conservation when pre/post moisture are provided on non-additive methods."""
    if moisture_before is None or moisture_after is None:
        return None
    if process_type not in SOLIDS_CONSERVING_PROCESS_TYPES:
        return None

    mb = moisture_before.quantize(Decimal("0.01"))
    ma = moisture_after.quantize(Decimal("0.01"))

    if process_type == "drying" and ma > (mb + Decimal("0.50")):
        return (
            f"Moisture inconsistency: drying cannot increase moisture content from "
            f"{mb:.2f}% to {ma:.2f}%."
        )

    dm_in = input_qty * (Decimal("1") - (mb / Decimal("100")))
    dm_out = output_qty * (Decimal("1") - (ma / Decimal("100")))
    # Account for scale + moisture analyzer decimal rounding precision
    tolerance = max(Decimal("0.005"), (input_qty * Decimal("0.001")).quantize(Decimal("0.001")))
    if dm_out > (dm_in + tolerance):
        return (
            f"Dry-matter mass-balance inconsistency: implied dry solids output "
            f"({dm_out.quantize(Decimal('0.001'))} {unit}) exceeds dry solids input "
            f"({dm_in.quantize(Decimal('0.001'))} {unit}) for '{process_type}' processing "
            f"(pre-moisture {mb:.2f}%, post-moisture {ma:.2f}%)."
        )
    return None


def _now_utc_naive() -> datetime:
    """Return current UTC datetime without tzinfo or microseconds for MySQL DATETIME."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _audit_cursor(
    cursor,
    *,
    actor_user_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | str | None,
    details: dict[str, Any],
) -> None:
    """Append an immutable audit log entry inside the active MySQL transaction."""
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
    strictly_positive: bool = False,
    max_scale: int = 3,
    required: bool = False,
) -> tuple[Decimal | None, str | None]:
    """Parse finite Decimal values strictly without silent precision loss."""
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
        return None, f"{label} must be a finite number (NaN/Infinity rejected)."

    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and (-exp) > max_scale:
        return None, f"{label} may have at most {max_scale} decimal places."

    if strictly_positive and dec <= 0:
        return None, f"{label} must be strictly positive."
    if min_val is not None and dec < min_val:
        return None, f"{label} must be at least {min_val}."
    if max_val is not None and dec > max_val:
        return None, f"{label} must not exceed {max_val}."

    return dec, None


def _parse_utc_datetime(raw: Any, label: str) -> tuple[datetime | None, str | None]:
    """Parse HTML datetime-local or ISO-8601 timestamp into UTC naive datetime."""
    text = (str(raw).strip() if raw is not None else "")
    if not text:
        return None, f"{label} is required."

    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None, f"{label} must be a valid date and time."

    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    else:
        dt = dt.replace(microsecond=0)

    # Allow slight client clock skew (up to 5 minutes ahead of server UTC)
    if dt > _now_utc_naive() + timedelta(minutes=5):
        return None, f"{label} cannot be far in the future (UTC)."
    return dt, None


def list_received_batches_for_processor(
    processor_id: int,
    *,
    search: str = "",
    eligibility_filter: str = "all",
    sort_by: str = "received_at",
    sort_dir: str = "desc",
    page: int = 1,
    per_page: int = 12,
) -> dict[str, Any]:
    """List batches currently in `processor_id` custody received via accepted transfer."""
    clauses = ["hb.current_custodian_id = %s"]
    params: list[Any] = [processor_id]

    if eligibility_filter == "eligible":
        clauses.append("hb.batch_status = 'in_transit'")
        clauses.append("hb.remaining_quantity > 0")
        clauses.append(
            "EXISTS (SELECT 1 FROM custody_transfers ct_ok WHERE ct_ok.batch_id = hb.batch_id "
            "AND ct_ok.to_user_id = %s AND ct_ok.transfer_status = 'received')"
        )
        params.append(processor_id)
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM custody_transfers ct_open WHERE ct_open.batch_id = hb.batch_id "
            "AND ct_open.transfer_status IN ('initiated', 'in_transit', 'disputed'))"
        )
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM processing_records pr_done WHERE pr_done.batch_id = hb.batch_id)"
        )
    elif eligibility_filter == "processed":
        clauses.append(
            "EXISTS (SELECT 1 FROM processing_records pr_done WHERE pr_done.batch_id = hb.batch_id)"
        )

    clean_search = (search or "").strip()
    if clean_search:
        esc = f"%{_escape_like(clean_search)}%"
        clauses.append("(hb.batch_code LIKE %s OR h.herb_name LIKE %s OR h.botanical_name LIKE %s)")
        params.extend([esc, esc, esc])

    where_sql = f"WHERE {' AND '.join(clauses)}"
    sort_col = ALLOWED_BATCH_SORT_COLUMNS.get(sort_by, "received_at")
    safe_dir = "ASC" if (sort_dir or "").lower() == "asc" else "DESC"

    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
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
            hb.batch_id,
            hb.batch_code,
            hb.original_quantity,
            hb.processed_quantity,
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            h.herb_name,
            h.botanical_name,
            (
                SELECT MAX(ct_r.received_time)
                FROM custody_transfers ct_r
                WHERE ct_r.batch_id = hb.batch_id
                  AND ct_r.to_user_id = %s
                  AND ct_r.transfer_status = 'received'
            ) AS received_at,
            (
                SELECT u_prev.full_name
                FROM custody_transfers ct_p
                JOIN users u_prev ON u_prev.user_id = ct_p.from_user_id
                WHERE ct_p.batch_id = hb.batch_id
                  AND ct_p.to_user_id = %s
                  AND ct_p.transfer_status = 'received'
                ORDER BY ct_p.received_time DESC, ct_p.transfer_id DESC
                LIMIT 1
            ) AS previous_custodian,
            (
                SELECT pr.processing_id
                FROM processing_records pr
                WHERE pr.batch_id = hb.batch_id
                ORDER BY pr.processing_id DESC
                LIMIT 1
            ) AS processing_id,
            EXISTS (
                SELECT 1 FROM custody_transfers ct_u
                WHERE ct_u.batch_id = hb.batch_id
                  AND ct_u.transfer_status IN ('initiated', 'in_transit', 'disputed')
            ) AS has_open_transfer
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        {where_sql}
        ORDER BY {sort_col} {safe_dir}, hb.batch_id DESC
        LIMIT %s OFFSET %s
        """,
        (processor_id, processor_id) + tuple(params) + (per_page, offset),
    )

    for row in rows:
        is_eligible = (
            row["batch_status"] == "in_transit"
            and Decimal(str(row["remaining_quantity"])) > 0
            and row["received_at"] is not None
            and row["processing_id"] is None
            and not bool(row["has_open_transfer"])
        )
        row["is_eligible_for_processing"] = is_eligible

    return {
        "batches": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def list_eligible_batches_for_processing(processor_id: int) -> list[dict[str, Any]]:
    """Return unprocessed batches held by `processor_id` with accepted receipt."""
    return list_received_batches_for_processor(
        processor_id,
        eligibility_filter="eligible",
        page=1,
        per_page=50,
    )["batches"]


def record_botanical_processing(
    processor_id: int,
    form_data: dict[str, Any],
    photo_file=None,
) -> tuple[dict[str, Any] | None, list[str], int]:
    """Validate and atomically execute a whole-batch processing event and queue pending anchor."""
    errors: list[str] = []

    raw_batch_id = (form_data.get("batch_id") or "").strip()
    try:
        batch_id = int(raw_batch_id)
        if batch_id <= 0:
            raise ValueError
    except ValueError:
        errors.append("Select a valid received herb batch.")
        batch_id = 0

    process_type = (form_data.get("process_type") or "").strip().lower()
    if process_type not in ALLOWED_PROCESS_TYPES:
        errors.append("Select a valid allowlisted botanical processing method.")

    facility_location = (form_data.get("facility_location") or "").strip()
    if len(facility_location) < 3 or len(facility_location) > 160:
        errors.append("Processing facility name or reference must be between 3 and 160 characters.")

    equipment_notes = (form_data.get("equipment_notes") or "").strip()
    if len(equipment_notes) > 255:
        errors.append("Equipment or method description cannot exceed 255 characters.")

    loss_reason = (form_data.get("loss_reason") or "").strip()
    if len(loss_reason) > 255:
        errors.append("Material or moisture loss reason cannot exceed 255 characters.")

    notes = (form_data.get("notes") or "").strip()
    if len(notes) > 1000:
        errors.append("Processing remarks cannot exceed 1000 characters.")

    started_at, start_err = _parse_utc_datetime(form_data.get("started_at"), "Processing start timestamp")
    completed_at, comp_err = _parse_utc_datetime(form_data.get("processed_at"), "Processing completion timestamp")
    if start_err:
        errors.append(start_err)
    if comp_err:
        errors.append(comp_err)
    if started_at and completed_at and completed_at < started_at:
        errors.append("Processing completion timestamp cannot be earlier than start timestamp.")

    raw_input = (form_data.get("input_quantity") or "").strip()
    submitted_input, in_err = _parse_decimal(
        raw_input,
        "Input quantity",
        strictly_positive=True,
        max_scale=3,
        required=bool(raw_input),
    )
    if in_err:
        errors.append(in_err)

    output_qty, out_err = _parse_decimal(
        form_data.get("output_quantity"),
        "Processed output quantity",
        strictly_positive=True,
        max_scale=3,
        required=True,
    )
    if out_err:
        errors.append(out_err)

    submitted_unit = (form_data.get("unit") or "").strip().lower()

    moisture_before, mb_err = _parse_decimal(
        form_data.get("moisture_before_pct"),
        "Pre-processing moisture (%)",
        min_val=Decimal("0"),
        max_val=Decimal("100"),
        max_scale=2,
        required=False,
    )
    if mb_err:
        errors.append(mb_err)

    moisture_after, ma_err = _parse_decimal(
        form_data.get("moisture_after_pct"),
        "Post-processing moisture (%)",
        min_val=Decimal("0"),
        max_val=Decimal("100"),
        max_scale=2,
        required=False,
    )
    if ma_err:
        errors.append(ma_err)

    confirm_flag = str(form_data.get("processing_confirmed") or "").strip().lower()
    if confirm_flag not in ("1", "true", "yes", "on"):
        errors.append("Confirm the accuracy of the submitted processing record before saving.")

    prepared_photo = None
    if photo_file is not None and getattr(photo_file, "filename", ""):
        try:
            prepared_photo = sanitize_and_prepare_photo(photo_file, subdir="processing")
        except UploadValidationError as exc:
            errors.append(exc.message)

    if errors:
        return None, errors, 400

    assert output_qty is not None and started_at is not None and completed_at is not None

    written_path: str | None = None
    try:
        if prepared_photo is not None:
            write_prepared_photo(prepared_photo)
            written_path = prepared_photo.relative_path

        with db_transaction(dictionary=True) as (_, cursor):
            # 1. Revalidate active approved processor account
            cursor.execute(
                "SELECT user_id, role, is_active, approval_status, full_name FROM users WHERE user_id = %s",
                (processor_id,),
            )
            proc_user = cursor.fetchone()
            if (
                not proc_user
                or proc_user["role"] != "processor"
                or not proc_user["is_active"]
                or proc_user["approval_status"] != "approved"
            ):
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Processor account is inactive, unapproved, or lacks processor role."], 403

            # 2. Lock herb_batches FOR UPDATE before any child queries
            cursor.execute(
                """
                SELECT hb.*, h.herb_name, h.botanical_name
                FROM herb_batches hb
                JOIN herbs h ON h.herb_id = hb.herb_id
                WHERE hb.batch_id = %s
                FOR UPDATE
                """,
                (batch_id,),
            )
            batch = cursor.fetchone()
            if not batch:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Herb batch not found."], 404

            # 3. Verify processor currently holds custody
            if int(batch["current_custodian_id"]) != int(processor_id):
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Only the current custodian processor may record processing for this batch."], 403

            # 4. Lock custody transfers to ensure no open transfer and valid accepted receipt
            cursor.execute(
                """
                SELECT transfer_id, transfer_status, to_user_id, received_time
                FROM custody_transfers
                WHERE batch_id = %s
                FOR UPDATE
                """,
                (batch_id,),
            )
            transfers = cursor.fetchall()
            open_transfers = [
                t for t in transfers if t["transfer_status"] in ("initiated", "in_transit", "disputed")
            ]
            if open_transfers:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Batch has an unresolved custody transfer and cannot be processed yet."], 409

            accepted_receipts = [
                t
                for t in transfers
                if t["transfer_status"] == "received"
                and int(t["to_user_id"]) == int(processor_id)
                and t["received_time"] is not None
            ]
            if not accepted_receipts:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Batch must first have an accepted custody receipt into your facility."], 409

            latest_received_time = max(t["received_time"] for t in accepted_receipts)

            # 5. Verify no existing completed processing operation (prototype whole-batch once rule)
            cursor.execute(
                "SELECT processing_id FROM processing_records WHERE batch_id = %s FOR UPDATE",
                (batch_id,),
            )
            if cursor.fetchone() is not None:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Batch already has a completed processing record and cannot be processed twice."], 409

            # 6. Verify batch lifecycle state & positive available stock
            if batch["batch_status"] != "in_transit":
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Batch {batch['batch_code']} is in '{batch['batch_status']}' status; only received 'in_transit' batches may enter processing."
                ], 409

            trusted_input = Decimal(str(batch["remaining_quantity"])).quantize(Decimal("0.001"))
            if trusted_input <= 0:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Batch has zero remaining stock and cannot be processed."], 409

            if submitted_unit and submitted_unit != batch["unit"]:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [f"Unit mismatch: batch unit is '{batch['unit']}', received '{submitted_unit}'."], 400

            if submitted_input is not None and submitted_input.quantize(Decimal("0.001")) != trusted_input:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Whole-batch processing only: input quantity must equal available batch stock ({trusted_input} {batch['unit']})."
                ], 400

            if output_qty > trusted_input:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Processed output quantity ({output_qty} {batch['unit']}) cannot exceed available input quantity ({trusted_input} {batch['unit']})."
                ], 400

            dm_err = validate_processing_dry_matter_balance(
                process_type=process_type,
                input_qty=trusted_input,
                output_qty=output_qty.quantize(Decimal("0.001")),
                moisture_before=moisture_before,
                moisture_after=moisture_after,
                unit=batch["unit"],
            )
            if dm_err:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [dm_err], 400

            if started_at < latest_received_time:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Processing start time ({started_at} UTC) cannot precede accepted receipt ({latest_received_time} UTC)."
                ], 400

            # Authoritative backend Decimal metrics
            out_quantized = output_qty.quantize(Decimal("0.001"))
            weight_reduction = (trusted_input - out_quantized).quantize(Decimal("0.001"))
            yield_pct = ((out_quantized / trusted_input) * Decimal("100")).quantize(Decimal("0.01"))
            reduction_pct = ((weight_reduction / trusted_input) * Decimal("100")).quantize(Decimal("0.01"))

            event_uuid = str(uuid.uuid4())
            mb_q = moisture_before.quantize(Decimal("0.01")) if moisture_before is not None else None
            ma_q = moisture_after.quantize(Decimal("0.01")) if moisture_after is not None else None
            photo_digest = prepared_photo.sha256_hex if prepared_photo is not None else None

            cursor.execute(
                """
                INSERT INTO processing_records (
                    batch_id, event_uuid, processor_id, process_type,
                    input_quantity, output_quantity, weight_reduction, yield_pct, unit,
                    moisture_before_pct, moisture_after_pct,
                    facility_location, loss_reason, equipment_notes,
                    started_at, processed_at, notes,
                    photo_path, photo_sha256, record_hash, hash_schema_version
                )
                VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, NULL, %s
                )
                """,
                (
                    batch_id,
                    event_uuid,
                    processor_id,
                    process_type,
                    trusted_input,
                    out_quantized,
                    weight_reduction,
                    yield_pct,
                    batch["unit"],
                    mb_q,
                    ma_q,
                    facility_location,
                    loss_reason or None,
                    equipment_notes or None,
                    started_at,
                    completed_at,
                    notes or None,
                    written_path,
                    photo_digest,
                    PROCESSING_SCHEMA_VERSION,
                ),
            )
            processing_id = int(cursor.lastrowid)

            # 10. Generate canonical SHA-256 hash referencing actual processing_id
            canonical_json, data_hash = hash_processing_event(
                event_uuid=event_uuid,
                batch_code=batch["batch_code"],
                processing_id=processing_id,
                processor_id=processor_id,
                process_type=process_type,
                facility_location=facility_location,
                started_at=started_at,
                processed_at=completed_at,
                input_quantity=trusted_input,
                output_quantity=out_quantized,
                weight_reduction=weight_reduction,
                yield_pct=yield_pct,
                unit=batch["unit"],
                moisture_before_pct=mb_q,
                moisture_after_pct=ma_q,
                loss_reason=loss_reason or None,
                equipment_notes=equipment_notes or None,
                notes=notes or None,
                photo_sha256=photo_digest,
                schema_version=PROCESSING_SCHEMA_VERSION,
            )

            cursor.execute(
                "UPDATE processing_records SET record_hash = %s WHERE processing_id = %s",
                (data_hash, processing_id),
            )

            # 8 & 9. Preserve original_quantity; set usable processed stock & transition to qa_pending
            cursor.execute(
                """
                UPDATE herb_batches
                SET processed_quantity = %s,
                    remaining_quantity = %s,
                    batch_status = 'qa_pending'
                WHERE batch_id = %s
                """,
                (out_quantized, out_quantized, batch_id),
            )

            # 11. Pending blockchain event (confirmed tx stays NULL until Days 15-16 wallet signing)
            cursor.execute(
                """
                INSERT INTO blockchain_transactions (
                    event_uuid, entity_type, entity_id, batch_code, event_type,
                    data_hash, tx_hash, tx_status
                )
                VALUES (%s, 'processing_record', %s, %s, %s, %s, NULL, 'pending')
                """,
                (
                    event_uuid,
                    processing_id,
                    batch["batch_code"],
                    PROCESSING_EVENT_TYPE,
                    data_hash,
                ),
            )

            # 12. Immutable audit log
            _audit_cursor(
                cursor,
                actor_user_id=processor_id,
                action="HERB_BATCH_PROCESSED",
                entity_type="processing_record",
                entity_id=processing_id,
                details={
                    "batch_id": batch_id,
                    "batch_code": batch["batch_code"],
                    "event_uuid": event_uuid,
                    "process_type": process_type,
                    "input_quantity": str(trusted_input),
                    "output_quantity": str(out_quantized),
                    "weight_reduction": str(weight_reduction),
                    "yield_pct": str(yield_pct),
                    "reduction_pct": str(reduction_pct),
                    "unit": batch["unit"],
                    "new_batch_status": "qa_pending",
                    "data_hash": data_hash,
                    "canonical_bytes": len(canonical_json.encode("utf-8")),
                },
            )

        return {
            "processing_id": processing_id,
            "event_uuid": event_uuid,
            "batch_id": batch_id,
            "batch_code": batch["batch_code"],
            "process_type": process_type,
            "input_quantity": str(trusted_input),
            "output_quantity": str(out_quantized),
            "weight_reduction": str(weight_reduction),
            "yield_pct": str(yield_pct),
            "reduction_pct": str(reduction_pct),
            "unit": batch["unit"],
            "data_hash": data_hash,
            "new_batch_status": "qa_pending",
        }, [], 201
    except Exception:
        if written_path:
            delete_photo_file(written_path)
        raise


def list_processing_records_for_viewer(
    viewer_user_id: int,
    viewer_role: str,
    *,
    process_type: str = "",
    search: str = "",
    page: int = 1,
    per_page: int = 15,
) -> dict[str, Any]:
    """Return processing history scoped to owning processor (or full read-only list for admin)."""
    clauses: list[str] = []
    params: list[Any] = []

    if viewer_role != "administrator":
        clauses.append("pr.processor_id = %s")
        params.append(viewer_user_id)

    clean_type = (process_type or "").strip().lower()
    if clean_type in ALLOWED_PROCESS_TYPES:
        clauses.append("pr.process_type = %s")
        params.append(clean_type)

    clean_search = (search or "").strip()
    if clean_search:
        esc = f"%{_escape_like(clean_search)}%"
        clauses.append("(hb.batch_code LIKE %s OR h.herb_name LIKE %s OR pr.facility_location LIKE %s)")
        params.extend([esc, esc, esc])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM processing_records pr
        JOIN herb_batches hb ON hb.batch_id = pr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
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
            pr.*,
            hb.batch_code,
            hb.batch_status,
            hb.original_quantity,
            hb.remaining_quantity,
            h.herb_name,
            h.botanical_name,
            u_proc.full_name AS processor_name,
            bt.tx_status AS blockchain_status
        FROM processing_records pr
        JOIN herb_batches hb ON hb.batch_id = pr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_proc ON u_proc.user_id = pr.processor_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'processing_record'
              AND bt.entity_id = pr.processing_id
        {where_sql}
        ORDER BY pr.processed_at DESC, pr.processing_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    return {
        "records": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def get_processing_detail_for_viewer(
    processing_id: int,
    viewer_user_id: int,
    viewer_role: str,
) -> tuple[dict[str, Any] | None, int]:
    """Fetch complete processing record, SHA-256 verification, and batch timeline with strict ACL."""
    rec = fetch_one(
        """
        SELECT
            pr.*,
            hb.batch_code,
            hb.batch_status,
            hb.original_quantity,
            hb.processed_quantity,
            hb.remaining_quantity,
            hb.current_custodian_id,
            hb.created_at AS batch_created_at,
            h.herb_name,
            h.botanical_name,
            u_proc.full_name AS processor_name,
            u_proc.organization_name AS processor_org,
            u_cust.full_name AS current_custodian_name,
            cr.collection_type,
            cr.collection_region,
            bt.tx_record_id,
            bt.event_uuid AS bt_event_uuid,
            bt.data_hash AS bt_data_hash,
            bt.tx_hash,
            bt.block_number,
            bt.tx_status AS blockchain_status
        FROM processing_records pr
        JOIN herb_batches hb ON hb.batch_id = pr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_proc ON u_proc.user_id = pr.processor_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'processing_record'
              AND bt.entity_id = pr.processing_id
        WHERE pr.processing_id = %s
        """,
        (processing_id,),
    )
    if rec is None:
        return None, 404

    if viewer_role != "administrator" and int(rec["processor_id"]) != int(viewer_user_id):
        return None, 403

    hash_verified, recomputed_hash, canonical_json = verify_persisted_processing_hash(
        batch_code=rec["batch_code"],
        processing_row=rec,
    )

    batch_stub = {
        "batch_id": rec["batch_id"],
        "batch_code": rec["batch_code"],
        "herb_name": rec["herb_name"],
        "original_quantity": rec["original_quantity"],
        "unit": rec["unit"],
        "created_at": rec["batch_created_at"],
    }
    collection_stub = {
        "collection_type": rec.get("collection_type") or "harvest",
        "collection_region": rec.get("collection_region") or "origin",
    }
    timeline, _ = build_batch_custody_timeline(batch_stub, collection_stub)

    in_q = Decimal(str(rec["input_quantity"]))
    out_q = Decimal(str(rec["output_quantity"]))
    red_q = Decimal(str(rec["weight_reduction"])) if rec.get("weight_reduction") is not None else (in_q - out_q)
    y_pct = Decimal(str(rec["yield_pct"])) if rec.get("yield_pct") is not None else ((out_q / in_q) * Decimal("100")).quantize(Decimal("0.01"))
    red_pct = ((red_q / in_q) * Decimal("100")).quantize(Decimal("0.01"))

    return {
        "record": rec,
        "weight_reduction": f"{red_q:.3f}",
        "yield_pct": f"{y_pct:.2f}",
        "reduction_pct": f"{red_pct:.2f}",
        "process_label": PROCESS_TYPE_LABELS.get(rec["process_type"], rec["process_type"].title()),
        "hash_verified": hash_verified,
        "recomputed_hash": recomputed_hash,
        "canonical_json": canonical_json,
        "timeline": timeline,
        "is_admin_readonly": viewer_role == "administrator",
    }, 200
