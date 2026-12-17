"""Multi-herb Ayurvedic manufacturing, stock deduction, canonical hashing, and product lineage service."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from typing import Any
import uuid

from app.db import db_transaction, fetch_all, fetch_one
from app.services.hashing import (
    PRODUCT_EVENT_TYPE,
    PRODUCT_SCHEMA_VERSION,
    hash_product_event,
    verify_persisted_product_hash,
)
from app.services.quality_service import verify_batch_quality_clearance
from app.services.upload_security import (
    UploadValidationError,
    delete_photo_file,
    sanitize_and_prepare_photo,
    write_prepared_photo,
)

ALLOWED_FORMULATION_TYPES = ("Powder", "Tablet", "Capsule", "Herbal Oil", "Extract", "Other")
ALLOWED_OUTPUT_UNITS = ("kg", "g", "ton", "units", "bottles", "jars", "pouches", "packs")
MASS_UNITS_TO_KG: dict[str, Decimal] = {
    "kg": Decimal("1"),
    "g": Decimal("0.001"),
    "ton": Decimal("1000"),
}
ALLOWED_INV_SORT_COLUMNS = {
    "updated_at": "hb.updated_at",
    "batch_code": "hb.batch_code",
    "herb_name": "h.herb_name",
    "remaining_quantity": "hb.remaining_quantity",
}
ALLOWED_PROD_SORT_COLUMNS = {
    "manufactured_at": "COALESCE(p.manufactured_at, p.created_at)",
    "product_code": "p.product_code",
    "product_name": "p.product_name",
    "output_quantity": "COALESCE(p.output_quantity, p.batch_size)",
}


def _now_utc_naive() -> datetime:
    """Return UTC datetime clipped to seconds without tzinfo for MySQL DATETIME."""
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
    max_scale: int = 3,
    required: bool = True,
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
        return None, f"{label} must be finite (NaN/Infinity rejected)."

    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and (-exp) > max_scale:
        return None, f"{label} may have at most {max_scale} decimal places."

    if min_val is not None and dec < min_val:
        return None, f"{label} must be at least {min_val}."
    if max_val is not None and dec > max_val:
        return None, f"{label} cannot exceed {max_val}."

    return dec, None


def _parse_mfg_datetime(raw: Any) -> tuple[datetime | None, str | None]:
    """Parse manufacturing UTC datetime and prevent unrealistic future timestamps."""
    text = (str(raw).strip() if raw is not None else "")
    if not text:
        return None, "Manufacturing date and time (UTC) is required."
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None, "Manufacturing date and time must be a valid ISO timestamp."

    if parsed.tzinfo is not None:
        dt = parsed.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    else:
        dt = parsed.replace(microsecond=0)

    if dt > (_now_utc_naive() + timedelta(minutes=5)):
        return None, "Manufacturing timestamp cannot be set in the future."

    return dt, None


def _parse_expiry_date(raw: Any, mfg_date: date | None) -> tuple[date | None, str | None]:
    text = (str(raw).strip() if raw is not None else "")
    if not text:
        return None, "Product expiry date is required."
    try:
        exp = date.fromisoformat(text)
    except ValueError:
        return None, "Expiry date must follow YYYY-MM-DD format."
    if mfg_date is not None and exp <= mfg_date:
        return None, "Expiry date must be strictly after the manufacturing date."
    return exp, None


def _generate_unique_product_code(cursor) -> str:
    """Generate a unique AT-PD-YYYYMMDD-XXXXXX product batch identifier verified against MySQL."""
    today_part = _now_utc_naive().strftime("%Y%m%d")
    for _ in range(10):
        suffix = uuid.uuid4().hex[:6].upper()
        candidate = f"AT-PD-{today_part}-{suffix}"
        cursor.execute("SELECT 1 FROM products WHERE product_code = %s", (candidate,))
        if cursor.fetchone() is None:
            return candidate
    raise RuntimeError("Could not generate unique product batch code.")


def extract_ingredient_items(form_data) -> list[dict[str, Any]]:
    """Extract dynamic multi-ingredient allocations from flat form or ImmutableMultiDict."""
    if hasattr(form_data, "getlist"):
        batch_ids = form_data.getlist("ingredient_batch_id[]") or form_data.getlist("ingredient_batch_id")
        quantities = form_data.getlist("ingredient_quantity[]") or form_data.getlist("ingredient_quantity")
        units = form_data.getlist("ingredient_unit[]") or form_data.getlist("ingredient_unit")
    else:
        batch_ids = list(form_data.get("ingredient_batch_id[]") or form_data.get("ingredient_batch_id") or [])
        quantities = list(form_data.get("ingredient_quantity[]") or form_data.get("ingredient_quantity") or [])
        units = list(form_data.get("ingredient_unit[]") or form_data.get("ingredient_unit") or [])

    items: list[dict[str, Any]] = []
    max_len = max(len(batch_ids), len(quantities))
    for idx in range(max_len):
        b_raw = str(batch_ids[idx] if idx < len(batch_ids) else "").strip()
        q_raw = str(quantities[idx] if idx < len(quantities) else "").strip()
        u_raw = str(units[idx] if idx < len(units) else "").strip().lower()
        if not b_raw and not q_raw:
            continue
        items.append({"batch_id": b_raw, "quantity": q_raw, "unit": u_raw})
    return items


def list_eligible_ingredients_for_manufacturer(manufacturer_id: int) -> list[dict[str, Any]]:
    """Return QA-verified processed batches held exclusively in `manufacturer_id` custody."""
    return fetch_all(
        """
        SELECT
            hb.batch_id,
            hb.batch_code,
            hb.herb_id,
            hb.original_quantity,
            hb.processed_quantity,
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            hb.updated_at,
            h.herb_name,
            h.botanical_name,
            pr.processing_id,
            pr.process_type,
            pr.processed_at,
            qr.report_id AS qa_report_id,
            qr.report_code AS qa_report_code,
            qr.laboratory_name AS qa_laboratory_name,
            qr.tested_at AS qa_tested_at,
            (
                SELECT MAX(ct.received_time)
                FROM custody_transfers ct
                WHERE ct.batch_id = hb.batch_id
                  AND ct.to_user_id = %s
                  AND ct.transfer_stage = 'processor_to_manufacturer'
                  AND ct.transfer_status = 'received'
            ) AS manufacturer_received_at
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN processing_records pr ON pr.batch_id = hb.batch_id
        JOIN quality_reports qr ON qr.report_id = (
            SELECT q2.report_id
            FROM quality_reports q2
            WHERE q2.batch_id = hb.batch_id
            ORDER BY q2.tested_at DESC, q2.report_id DESC
            LIMIT 1
        )
        WHERE hb.current_custodian_id = %s
          AND hb.batch_status = 'qa_passed'
          AND hb.remaining_quantity > 0
          AND qr.overall_status = 'passed'
          AND qr.moisture_pct IS NOT NULL
          AND qr.ash_content_pct IS NOT NULL
          AND qr.heavy_metals_ppm IS NOT NULL
          AND qr.pesticide_residue_pass = 1
          AND qr.microbial_pass = 1
          AND qr.visual_adulteration_pass = 1
          AND qr.specification_reference IS NOT NULL
          AND qr.acceptance_criteria IS NOT NULL
          AND qr.certificate_path IS NOT NULL
          AND qr.certificate_sha256 IS NOT NULL
          AND qr.record_hash IS NOT NULL
          AND qr.event_uuid IS NOT NULL
          AND NOT EXISTS (
              SELECT 1
              FROM custody_transfers ct_u
              WHERE ct_u.batch_id = hb.batch_id
                AND ct_u.transfer_status IN ('initiated', 'in_transit', 'disputed')
          )
        ORDER BY h.herb_name ASC, hb.updated_at DESC, hb.batch_id DESC
        """,
        (manufacturer_id, manufacturer_id),
    )


def list_manufacturer_inventory(
    manufacturer_id: int,
    *,
    scope: str = "all",
    search: str = "",
    sort_by: str = "updated_at",
    sort_dir: str = "desc",
    page: int = 1,
    per_page: int = 12,
) -> dict[str, Any]:
    """Return held manufacturing-ready stock separately from QA-passed stock awaiting transfer."""
    sort_col = ALLOWED_INV_SORT_COLUMNS.get(sort_by, "hb.updated_at")
    direction = "ASC" if str(sort_dir).lower() == "asc" else "DESC"

    clauses: list[str] = [
        """
        (
            (hb.current_custodian_id = %s AND hb.batch_status IN ('qa_passed', 'manufactured'))
            OR (hb.batch_status = 'qa_passed' AND hb.remaining_quantity > 0 AND u_cust.role = 'processor')
        )
        """
    ]
    params: list[Any] = [manufacturer_id]

    if scope == "held":
        clauses.append("hb.current_custodian_id = %s AND hb.batch_status = 'qa_passed' AND hb.remaining_quantity > 0")
        params.append(manufacturer_id)
    elif scope == "incoming":
        clauses.append("hb.current_custodian_id <> %s AND hb.batch_status = 'qa_passed' AND hb.remaining_quantity > 0")
        params.append(manufacturer_id)
    elif scope == "exhausted":
        clauses.append("hb.current_custodian_id = %s AND hb.batch_status = 'manufactured'")
        params.append(manufacturer_id)

    clean_search = (search or "").strip()
    if clean_search:
        like = f"%{_escape_like(clean_search)}%"
        clauses.append("(hb.batch_code LIKE %s OR h.herb_name LIKE %s OR h.botanical_name LIKE %s)")
        params.extend([like, like, like])

    where_sql = " WHERE " + " AND ".join(clauses)
    join_sql = """
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        LEFT JOIN processing_records pr ON pr.processing_id = (
            SELECT p2.processing_id
            FROM processing_records p2
            WHERE p2.batch_id = hb.batch_id
            ORDER BY p2.processed_at DESC, p2.processing_id DESC
            LIMIT 1
        )
        LEFT JOIN quality_reports qr ON qr.report_id = (
            SELECT q2.report_id
            FROM quality_reports q2
            WHERE q2.batch_id = hb.batch_id
            ORDER BY q2.tested_at DESC, q2.report_id DESC
            LIMIT 1
        )
    """

    count_row = fetch_one(f"SELECT COUNT(*) AS cnt {join_sql} {where_sql}", tuple(params)) or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT
            hb.batch_id,
            hb.batch_code,
            hb.remaining_quantity,
            hb.processed_quantity,
            hb.original_quantity,
            hb.unit,
            hb.batch_status,
            hb.current_custodian_id,
            hb.updated_at,
            h.herb_name,
            h.botanical_name,
            u_cust.full_name AS custodian_name,
            u_cust.role AS custodian_role,
            pr.process_type,
            qr.report_code AS qa_report_code,
            qr.overall_status AS qa_verdict,
            (
                hb.current_custodian_id = %s
                AND hb.batch_status = 'qa_passed'
                AND hb.remaining_quantity > 0
                AND pr.processing_id IS NOT NULL
                AND qr.overall_status = 'passed'
                AND qr.moisture_pct IS NOT NULL
                AND qr.ash_content_pct IS NOT NULL
                AND qr.heavy_metals_ppm IS NOT NULL
                AND qr.pesticide_residue_pass = 1
                AND qr.microbial_pass = 1
                AND qr.visual_adulteration_pass = 1
                AND qr.specification_reference IS NOT NULL
                AND qr.acceptance_criteria IS NOT NULL
                AND qr.certificate_path IS NOT NULL
                AND qr.certificate_sha256 IS NOT NULL
                AND qr.record_hash IS NOT NULL
                AND NOT EXISTS (
                    SELECT 1 FROM custody_transfers ct_u
                    WHERE ct_u.batch_id = hb.batch_id
                      AND ct_u.transfer_status IN ('initiated', 'in_transit', 'disputed')
                )
            ) AS is_manufacturing_eligible,
            EXISTS (
                SELECT 1 FROM custody_transfers ct_p
                WHERE ct_p.batch_id = hb.batch_id
                  AND ct_p.to_user_id = %s
                  AND ct_p.transfer_status IN ('initiated', 'in_transit')
            ) AS has_pending_incoming
        {join_sql}
        {where_sql}
        ORDER BY {sort_col} {direction}, hb.batch_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple([manufacturer_id, manufacturer_id] + params + [per_page, offset]),
    )

    return {
        "batches": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def record_manufactured_product(
    manufacturer_id: int,
    form_data: dict[str, Any],
    ingredient_items: list[dict[str, Any]],
    photo_file=None,
) -> tuple[dict[str, Any] | None, list[str], int]:
    """Atomically allocate multiple QA-passed held herb batches and create a finished product."""
    errors: list[str] = []

    product_name = (form_data.get("product_name") or "").strip()
    if len(product_name) < 3 or len(product_name) > 160:
        errors.append("Product name must be between 3 and 160 characters.")

    formulation_type = (form_data.get("formulation_type") or "").strip()
    if formulation_type not in ALLOWED_FORMULATION_TYPES:
        errors.append("Select a valid Ayurvedic formulation category.")

    facility_reference = (form_data.get("facility_reference") or "").strip()
    if len(facility_reference) < 3 or len(facility_reference) > 160:
        errors.append("Manufacturing facility name / reference must be between 3 and 160 characters.")

    production_reference = (form_data.get("production_reference") or "").strip()
    if len(production_reference) > 80:
        errors.append("Optional production reference cannot exceed 80 characters.")

    product_description = (form_data.get("product_description") or "").strip()
    if len(product_description) < 10 or len(product_description) > 2000:
        errors.append("Product description (10–2000 characters) is required.")

    manufactured_at, mfg_dt_err = _parse_mfg_datetime(form_data.get("manufactured_at"))
    if mfg_dt_err:
        errors.append(mfg_dt_err)

    mfg_date_only = manufactured_at.date() if manufactured_at is not None else None
    expiry_date_val, exp_err = _parse_expiry_date(form_data.get("expiry_date"), mfg_date_only)
    if exp_err:
        errors.append(exp_err)

    output_qty, out_err = _parse_decimal(
        form_data.get("output_quantity"),
        "Finished product output quantity",
        min_val=Decimal("0.001"),
        max_val=Decimal("999999999"),
        max_scale=3,
        required=True,
    )
    if out_err:
        errors.append(out_err)

    output_unit = (form_data.get("output_unit") or "").strip().lower()
    if output_unit not in ALLOWED_OUTPUT_UNITS:
        errors.append("Select a supported finished output measurement unit.")

    raw_pkg_count = (form_data.get("package_count") or "").strip()
    raw_net_qty = (form_data.get("net_quantity_per_package") or "").strip()
    raw_net_unit = (form_data.get("net_package_unit") or "").strip().lower()
    package_count: int | None = None
    net_qty_per_pkg: Decimal | None = None
    net_pkg_unit: str | None = None

    if raw_pkg_count or raw_net_qty:
        if not raw_pkg_count or not raw_net_qty:
            errors.append("Both package count and net quantity per package must be provided together.")
        else:
            try:
                package_count = int(raw_pkg_count)
                if package_count <= 0 or str(package_count) != raw_pkg_count:
                    raise ValueError
            except ValueError:
                errors.append("Package count must be a positive whole integer.")
            net_qty_per_pkg, nq_err = _parse_decimal(
                raw_net_qty,
                "Net quantity per package",
                min_val=Decimal("0.001"),
                max_val=Decimal("999999"),
                max_scale=3,
                required=True,
            )
            if nq_err:
                errors.append(nq_err)
            if raw_net_unit not in ALLOWED_OUTPUT_UNITS:
                errors.append("Select a supported unit for net quantity per package.")
            else:
                net_pkg_unit = raw_net_unit

    mfg_loss, loss_err = _parse_decimal(
        form_data.get("manufacturing_loss"),
        "Manufacturing loss",
        min_val=Decimal("0"),
        max_val=Decimal("999999999"),
        max_scale=3,
        required=False,
    )
    if loss_err:
        errors.append(loss_err)

    packaging_info = (form_data.get("packaging_info") or "").strip()
    if len(packaging_info) > 255:
        errors.append("Packaging information cannot exceed 255 characters.")

    formulation_notes = (form_data.get("formulation_notes") or "").strip()
    if len(formulation_notes) > 1000:
        errors.append("Production remarks cannot exceed 1000 characters.")

    confirmed = str(form_data.get("mfg_confirmed") or "").strip().lower()
    if confirmed not in ("1", "true", "yes", "on"):
        errors.append("Confirm the manufacturing quantities and declaration before submitting.")

    if not ingredient_items:
        errors.append("Allocate at least one eligible QA-passed herb batch in your custody.")

    normalized_items: list[dict[str, Any]] = []
    seen_batch_ids: set[int] = set()
    for idx, item in enumerate(ingredient_items, start=1):
        try:
            b_id = int(str(item.get("batch_id") or "").strip())
            if b_id <= 0:
                raise ValueError
        except ValueError:
            errors.append(f"Ingredient row #{idx}: select a valid herb batch.")
            continue

        if b_id in seen_batch_ids:
            errors.append(
                f"Duplicate selection of herb batch #{b_id} is blocked; combine it into a single allocation row."
            )
            continue
        seen_batch_ids.add(b_id)

        qty, q_err = _parse_decimal(
            item.get("quantity"),
            f"Ingredient row #{idx} allocated quantity",
            min_val=Decimal("0.001"),
            max_val=Decimal("999999999"),
            max_scale=3,
            required=True,
        )
        if q_err:
            errors.append(q_err)
            continue
        assert qty is not None
        normalized_items.append(
            {
                "batch_id": b_id,
                "quantity_used": qty.quantize(Decimal("0.001")),
                "submitted_unit": (str(item.get("unit") or "").strip().lower() or None),
            }
        )

    prepared_photo = None
    if photo_file is not None and getattr(photo_file, "filename", ""):
        try:
            prepared_photo = sanitize_and_prepare_photo(photo_file, subdir="products", allow_pdf=False)
        except UploadValidationError as exc:
            errors.append(exc.message)

    if errors:
        return None, errors, 400

    assert manufactured_at is not None and expiry_date_val is not None and output_qty is not None

    written_path: str | None = None
    try:
        if prepared_photo is not None:
            write_prepared_photo(prepared_photo)
            written_path = prepared_photo.relative_path

        with db_transaction(dictionary=True) as (_, cursor):
            # 1. Revalidate active approved manufacturer from server identity
            cursor.execute(
                "SELECT user_id, role, is_active, approval_status, full_name FROM users WHERE user_id = %s",
                (manufacturer_id,),
            )
            mfg_user = cursor.fetchone()
            if (
                not mfg_user
                or mfg_user["role"] != "manufacturer"
                or not mfg_user["is_active"]
                or mfg_user["approval_status"] != "approved"
            ):
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Manufacturer account is inactive, unapproved, or lacks manufacturer role."], 403

            # 2. Consistent sorted row lock order across all ingredient batch IDs
            sorted_items = sorted(normalized_items, key=lambda x: x["batch_id"])
            batch_ids = [item["batch_id"] for item in sorted_items]
            placeholders = ", ".join(["%s"] * len(batch_ids))

            cursor.execute(
                f"""
                SELECT hb.*, h.herb_name, h.botanical_name
                FROM herb_batches hb
                JOIN herbs h ON h.herb_id = hb.herb_id
                WHERE hb.batch_id IN ({placeholders})
                ORDER BY hb.batch_id ASC
                FOR UPDATE
                """,
                tuple(batch_ids),
            )
            locked_batches = {int(row["batch_id"]): row for row in cursor.fetchall()}
            if len(locked_batches) != len(batch_ids):
                missing = [bid for bid in batch_ids if bid not in locked_batches]
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [f"Ingredient herb batch(es) not found: {missing}."], 404

            # Lock any open transfers touching selected batches
            cursor.execute(
                f"""
                SELECT batch_id, transfer_id, transfer_status
                FROM custody_transfers
                WHERE batch_id IN ({placeholders})
                  AND transfer_status IN ('initiated', 'in_transit', 'disputed')
                FOR UPDATE
                """,
                tuple(batch_ids),
            )
            open_tx = cursor.fetchone()
            if open_tx is not None:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Batch #{open_tx['batch_id']} has an unresolved custody transfer (#{open_tx['transfer_id']}, '{open_tx['transfer_status']}')."
                ], 409

            ingredient_allocs: list[dict[str, Any]] = []
            total_input_kg = Decimal("0")

            for item in sorted_items:
                bid = item["batch_id"]
                batch = locked_batches[bid]

                if int(batch["current_custodian_id"]) != int(manufacturer_id):
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Custody denied: batch {batch['batch_code']} is not currently held by your manufacturer account."
                    ], 403

                if batch["batch_status"] != "qa_passed":
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Batch {batch['batch_code']} is '{batch['batch_status']}' and ineligible; only 'qa_passed' batches can be formulated."
                    ], 409

                avail = Decimal(str(batch["remaining_quantity"])).quantize(Decimal("0.001"))
                alloc = item["quantity_used"]
                if avail <= 0:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [f"Batch {batch['batch_code']} has zero remaining stock."], 409

                if alloc > avail:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Insufficient stock on batch {batch['batch_code']}: requested {alloc} {batch['unit']}, available {avail} {batch['unit']}."
                    ], 400

                batch_unit = str(batch["unit"]).lower()
                if item["submitted_unit"] and item["submitted_unit"] != batch_unit:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Unit mismatch on batch {batch['batch_code']}: expected '{batch_unit}', got '{item['submitted_unit']}'."
                    ], 400

                # Require completed processing & Day 13 QA clearance & accepted receipt
                cursor.execute(
                    """
                    SELECT processing_id, processed_at
                    FROM processing_records
                    WHERE batch_id = %s
                    ORDER BY processed_at DESC, processing_id DESC
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (bid,),
                )
                proc_row = cursor.fetchone()
                if proc_row is None:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Batch {batch['batch_code']} lacks a completed processing record and cannot enter manufacturing."
                    ], 409

                qa_row, qa_err = verify_batch_quality_clearance(cursor, bid)
                if qa_row is None:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [f"Batch {batch['batch_code']}: {qa_err}"], 409

                cursor.execute(
                    """
                    SELECT transfer_id, received_time
                    FROM custody_transfers
                    WHERE batch_id = %s
                      AND to_user_id = %s
                      AND transfer_stage = 'processor_to_manufacturer'
                      AND transfer_status = 'received'
                    ORDER BY received_time DESC, transfer_id DESC
                    LIMIT 1
                    """,
                    (bid, manufacturer_id),
                )
                mfg_receipt = cursor.fetchone()
                if mfg_receipt is None:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Batch {batch['batch_code']} lacks an accepted Processor-to-Manufacturer custody receipt."
                    ], 409

                earliest_allowed = max(
                    t
                    for t in (proc_row["processed_at"], qa_row["tested_at"], mfg_receipt["received_time"])
                    if t is not None
                )
                if manufactured_at < earliest_allowed:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Manufacturing time ({manufactured_at} UTC) cannot precede processing/QA/receipt completion ({earliest_allowed} UTC) on batch {batch['batch_code']}."
                    ], 400

                alloc_kg = alloc * MASS_UNITS_TO_KG[batch_unit]
                total_input_kg += alloc_kg

                ingredient_allocs.append(
                    {
                        "batch_id": bid,
                        "batch_code": batch["batch_code"],
                        "herb_id": int(batch["herb_id"]),
                        "herb_name": batch["herb_name"],
                        "quantity_used": alloc,
                        "unit": batch_unit,
                        "alloc_kg": alloc_kg,
                        "new_remaining": (avail - alloc).quantize(Decimal("0.001")),
                        "processing_id": int(proc_row["processing_id"]),
                        "quality_report_id": int(qa_row["report_id"]),
                    }
                )

            # Mass balance validation where output or package net quantities represent mass
            out_q = output_qty.quantize(Decimal("0.001"))
            if output_unit in MASS_UNITS_TO_KG:
                out_kg = out_q * MASS_UNITS_TO_KG[output_unit]
                if out_kg > total_input_kg:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Mass balance error: output mass ({out_kg:.3f} kg) cannot exceed total allocated botanical mass ({total_input_kg:.3f} kg)."
                    ], 400
                if mfg_loss is not None:
                    loss_kg = mfg_loss.quantize(Decimal("0.001")) * MASS_UNITS_TO_KG[output_unit]
                    if (out_kg + loss_kg) > (total_input_kg + Decimal("0.001")):
                        if written_path:
                            delete_photo_file(written_path)
                            written_path = None
                        return None, [
                            "Mass balance error: output mass plus manufacturing loss exceeds total allocated botanical mass."
                        ], 400
            elif package_count is not None and net_qty_per_pkg is not None and net_pkg_unit in MASS_UNITS_TO_KG:
                net_total_kg = Decimal(package_count) * net_qty_per_pkg.quantize(Decimal("0.001")) * MASS_UNITS_TO_KG[net_pkg_unit]
                if net_total_kg > total_input_kg:
                    if written_path:
                        delete_photo_file(written_path)
                        written_path = None
                    return None, [
                        f"Mass balance error: total packaged net weight ({net_total_kg:.3f} kg) exceeds total allocated botanical mass ({total_input_kg:.3f} kg)."
                    ], 400

            for alloc_row in ingredient_allocs:
                share = ((alloc_row["alloc_kg"] / total_input_kg) * Decimal("100")).quantize(Decimal("0.01"))
                alloc_row["percentage_share"] = min(share, Decimal("100.00"))

            product_code = _generate_unique_product_code(cursor)
            event_uuid = str(uuid.uuid4())
            compat_batch_unit = output_unit if output_unit in ("kg", "g", "units", "bottles") else "units"
            photo_digest = prepared_photo.sha256_hex if prepared_photo is not None else None
            loss_q = mfg_loss.quantize(Decimal("0.001")) if mfg_loss is not None else None
            net_q = net_qty_per_pkg.quantize(Decimal("0.001")) if net_qty_per_pkg is not None else None

            cursor.execute(
                """
                INSERT INTO products (
                    product_code, event_uuid, product_name, product_description, formulation_type,
                    manufacturer_id, facility_reference, production_reference,
                    batch_size, output_quantity, output_unit, package_count,
                    net_quantity_per_package, net_package_unit, manufacturing_loss, packaging_info,
                    batch_unit, manufacture_date, manufactured_at, expiry_date,
                    product_status, formulation_notes, photo_path, photo_sha256,
                    record_hash, hash_schema_version
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    'manufactured', %s, %s, %s,
                    NULL, %s
                )
                """,
                (
                    product_code,
                    event_uuid,
                    product_name,
                    product_description,
                    formulation_type,
                    manufacturer_id,
                    facility_reference,
                    production_reference or None,
                    out_q,
                    out_q,
                    output_unit,
                    package_count,
                    net_q,
                    net_pkg_unit,
                    loss_q,
                    packaging_info or None,
                    compat_batch_unit,
                    manufactured_at.date(),
                    manufactured_at,
                    expiry_date_val,
                    formulation_notes or None,
                    written_path,
                    photo_digest,
                    PRODUCT_SCHEMA_VERSION,
                ),
            )
            product_id = int(cursor.lastrowid)

            exhausted_batches: list[str] = []
            for alloc_row in ingredient_allocs:
                cursor.execute(
                    """
                    INSERT INTO product_ingredients (
                        product_id, batch_id, quantity_used, unit,
                        processing_id, quality_report_id, percentage_share
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        product_id,
                        alloc_row["batch_id"],
                        alloc_row["quantity_used"],
                        alloc_row["unit"],
                        alloc_row["processing_id"],
                        alloc_row["quality_report_id"],
                        alloc_row["percentage_share"],
                    ),
                )

                new_rem = alloc_row["new_remaining"]
                next_status = "manufactured" if new_rem == Decimal("0.000") else "qa_passed"
                if next_status == "manufactured":
                    exhausted_batches.append(alloc_row["batch_code"])

                # Preserve original_quantity & processed_quantity; deduct strictly from remaining_quantity
                cursor.execute(
                    """
                    UPDATE herb_batches
                    SET remaining_quantity = %s,
                        batch_status = %s
                    WHERE batch_id = %s
                    """,
                    (new_rem, next_status, alloc_row["batch_id"]),
                )

            canonical_json, data_hash = hash_product_event(
                event_uuid=event_uuid,
                product_id=product_id,
                product_code=product_code,
                product_name=product_name,
                formulation_type=formulation_type,
                manufacturer_id=manufacturer_id,
                facility_reference=facility_reference,
                production_reference=production_reference or None,
                manufactured_at=manufactured_at,
                expiry_date_str=expiry_date_val.isoformat(),
                output_quantity=out_q,
                output_unit=output_unit,
                package_count=package_count,
                net_quantity_per_package=net_q,
                net_package_unit=net_pkg_unit,
                manufacturing_loss=loss_q,
                packaging_info=packaging_info or None,
                product_description=product_description,
                formulation_notes=formulation_notes or None,
                photo_sha256=photo_digest,
                ingredients=ingredient_allocs,
                schema_version=PRODUCT_SCHEMA_VERSION,
            )

            cursor.execute(
                "UPDATE products SET record_hash = %s WHERE product_id = %s",
                (data_hash, product_id),
            )

            cursor.execute(
                """
                INSERT INTO blockchain_transactions (
                    event_uuid, entity_type, entity_id, batch_code, event_type,
                    data_hash, tx_hash, tx_status
                )
                VALUES (%s, 'product', %s, %s, %s, %s, NULL, 'pending')
                """,
                (
                    event_uuid,
                    product_id,
                    product_code,
                    PRODUCT_EVENT_TYPE,
                    data_hash,
                ),
            )

            _audit_cursor(
                cursor,
                actor_user_id=manufacturer_id,
                action="PRODUCT_MANUFACTURED",
                entity_type="product",
                entity_id=product_id,
                details={
                    "product_id": product_id,
                    "product_code": product_code,
                    "event_uuid": event_uuid,
                    "output_quantity": str(out_q),
                    "output_unit": output_unit,
                    "total_input_kg": str(total_input_kg.quantize(Decimal("0.001"))),
                    "ingredient_count": len(ingredient_allocs),
                    "exhausted_batches": exhausted_batches,
                    "data_hash": data_hash,
                    "canonical_bytes": len(canonical_json.encode("utf-8")),
                },
            )

        return {
            "product_id": product_id,
            "product_code": product_code,
            "event_uuid": event_uuid,
            "output_quantity": str(out_q),
            "output_unit": output_unit,
            "ingredient_count": len(ingredient_allocs),
            "exhausted_batches": exhausted_batches,
            "data_hash": data_hash,
        }, [], 201
    except Exception:
        if written_path:
            delete_photo_file(written_path)
        raise


def list_products_for_viewer(
    viewer_user_id: int,
    viewer_role: str,
    *,
    search: str = "",
    formulation_type: str = "",
    sort_by: str = "manufactured_at",
    sort_dir: str = "desc",
    page: int = 1,
    per_page: int = 12,
) -> dict[str, Any]:
    """List manufactured Ayurvedic products scoped by manufacturer ownership or read-only admin."""
    sort_col = ALLOWED_PROD_SORT_COLUMNS.get(sort_by, "COALESCE(p.manufactured_at, p.created_at)")
    direction = "ASC" if str(sort_dir).lower() == "asc" else "DESC"

    clauses: list[str] = []
    params: list[Any] = []
    if viewer_role != "administrator":
        clauses.append("p.manufacturer_id = %s")
        params.append(viewer_user_id)

    clean_type = (formulation_type or "").strip()
    if clean_type in ALLOWED_FORMULATION_TYPES:
        clauses.append("p.formulation_type = %s")
        params.append(clean_type)

    clean_search = (search or "").strip()
    if clean_search:
        like = f"%{_escape_like(clean_search)}%"
        clauses.append("(p.product_code LIKE %s OR p.product_name LIKE %s OR COALESCE(p.production_reference, '') LIKE %s)")
        params.extend([like, like, like])

    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""

    count_row = fetch_one(f"SELECT COUNT(*) AS cnt FROM products p {where_sql}", tuple(params)) or {}
    total_items = int(count_row.get("cnt") or 0)
    total_pages = max(1, (total_items + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * per_page

    rows = fetch_all(
        f"""
        SELECT
            p.*,
            u_m.full_name AS manufacturer_name,
            u_m.organization_name AS manufacturer_org,
            (SELECT COUNT(*) FROM product_ingredients pi WHERE pi.product_id = p.product_id) AS ingredient_count,
            bt.tx_status AS blockchain_status,
            bt.tx_hash AS tx_hash,
            (SELECT qr.qr_token FROM qr_codes qr WHERE qr.product_id = p.product_id AND qr.is_active = 1 ORDER BY qr.qr_id DESC LIMIT 1) AS qr_token
        FROM products p
        JOIN users u_m ON u_m.user_id = p.manufacturer_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'product'
              AND bt.entity_id = p.product_id
        {where_sql}
        ORDER BY {sort_col} {direction}, p.product_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params + [per_page, offset]),
    )

    return {
        "products": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def build_product_traceability_tree(product_id: int) -> list[dict[str, Any]]:
    """Build verified multi-ingredient provenance tree (reusable for Day 20 consumer verification)."""
    ingredients = fetch_all(
        """
        SELECT
            pi.*,
            hb.batch_code,
            hb.herb_id,
            hb.original_quantity,
            hb.processed_quantity,
            hb.remaining_quantity,
            hb.unit AS batch_unit,
            hb.batch_status,
            hb.created_at AS batch_created_at,
            h.herb_name,
            h.botanical_name,
            u_col.full_name AS collector_name,
            cr.collection_type,
            cr.collection_date,
            cr.collection_region,
            cr.location_capture_method,
            cr.record_hash AS collection_hash,
            pr.process_type,
            pr.input_quantity AS proc_input_qty,
            pr.output_quantity AS proc_output_qty,
            pr.yield_pct AS proc_yield_pct,
            pr.facility_location AS proc_facility,
            pr.processed_at,
            pr.record_hash AS processing_hash,
            qr.report_code AS qa_report_code,
            qr.laboratory_name AS qa_laboratory_name,
            qr.specification_reference AS qa_spec_ref,
            qr.overall_status AS qa_verdict,
            qr.tested_at AS qa_tested_at,
            qr.record_hash AS quality_hash
        FROM product_ingredients pi
        JOIN herb_batches hb ON hb.batch_id = pi.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_col ON u_col.user_id = hb.collector_id
        LEFT JOIN collection_records cr ON cr.collection_id = (
            SELECT c2.collection_id FROM collection_records c2
            WHERE c2.batch_id = hb.batch_id
            ORDER BY c2.collection_date ASC, c2.collection_id ASC
            LIMIT 1
        )
        LEFT JOIN processing_records pr ON pr.processing_id = COALESCE(
            pi.processing_id,
            (SELECT p2.processing_id FROM processing_records p2 WHERE p2.batch_id = hb.batch_id ORDER BY p2.processed_at DESC LIMIT 1)
        )
        LEFT JOIN quality_reports qr ON qr.report_id = COALESCE(
            pi.quality_report_id,
            (SELECT q2.report_id FROM quality_reports q2 WHERE q2.batch_id = hb.batch_id ORDER BY q2.tested_at DESC LIMIT 1)
        )
        WHERE pi.product_id = %s
        ORDER BY pi.batch_id ASC, pi.ingredient_id ASC
        """,
        (product_id,),
    )

    tree: list[dict[str, Any]] = []
    for ing in ingredients:
        transfers = fetch_all(
            """
            SELECT
                ct.transfer_id,
                ct.transfer_stage,
                ct.transfer_status,
                ct.transferred_quantity,
                ct.unit,
                ct.handover_region,
                ct.dispatch_time,
                ct.received_time,
                u_from.full_name AS from_name,
                u_from.role AS from_role,
                u_to.full_name AS to_name,
                u_to.role AS to_role
            FROM custody_transfers ct
            JOIN users u_from ON u_from.user_id = ct.from_user_id
            JOIN users u_to ON u_to.user_id = ct.to_user_id
            WHERE ct.batch_id = %s
              AND ct.transfer_status = 'received'
            ORDER BY ct.received_time ASC, ct.transfer_id ASC
            """,
            (ing["batch_id"],),
        )
        ing_copy = dict(ing)
        ing_copy["transfers"] = transfers
        tree.append(ing_copy)
    return tree


def get_product_detail_for_viewer(
    product_code: str,
    viewer_user_id: int,
    viewer_role: str,
) -> tuple[dict[str, Any] | None, int]:
    """Fetch complete finished product record, SHA-256 verification, and lineage tree."""
    product = fetch_one(
        """
        SELECT
            p.*,
            u_m.full_name AS manufacturer_name,
            u_m.organization_name AS manufacturer_org,
            bt.tx_status AS blockchain_status,
            bt.tx_hash AS tx_hash,
            bt.block_number AS block_number,
            bt.confirmed_at AS confirmed_at,
            (SELECT qr.qr_token FROM qr_codes qr WHERE qr.product_id = p.product_id AND qr.is_active = 1 ORDER BY qr.qr_id DESC LIMIT 1) AS qr_token
        FROM products p
        JOIN users u_m ON u_m.user_id = p.manufacturer_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'product'
              AND bt.entity_id = p.product_id
        WHERE p.product_code = %s
        """,
        (product_code.strip(),),
    )
    if product is None:
        return None, 404

    if viewer_role != "administrator" and int(product["manufacturer_id"]) != int(viewer_user_id):
        return None, 403

    lineage = build_product_traceability_tree(int(product["product_id"]))
    hash_verified, recomputed_hash, canonical_json = verify_persisted_product_hash(
        product_row=product,
        ingredient_rows=lineage,
    )

    return {
        "product": product,
        "ingredients": lineage,
        "hash_verified": hash_verified,
        "recomputed_hash": recomputed_hash,
        "canonical_json": canonical_json,
        "is_admin_readonly": viewer_role == "administrator",
    }, 200
