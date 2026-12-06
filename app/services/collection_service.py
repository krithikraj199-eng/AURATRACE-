"""Farmer/collector validation, atomic herb batch registration, and directory queries."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import secrets
from typing import Any
import uuid

from app.db import db_transaction, fetch_all, fetch_one
from app.services.catalog_service import get_active_herb_by_id
from app.services.hashing import COLLECTION_SCHEMA_VERSION, hash_collection_event
from app.services.upload_security import (
    PreparedPhoto,
    delete_photo_file,
    sanitize_and_prepare_photo,
    write_prepared_photo,
)

ALLOWED_COLLECTION_TYPES = ("cultivated", "wild_harvested")
ALLOWED_UNITS = ("kg", "g", "ton")
ALLOWED_CAPTURE_METHODS = ("gps", "manual")
MAX_DECIMAL_12_3 = Decimal("999999999.999")
MAX_ACCURACY_10_2 = Decimal("99999999.99")

BATCH_SORT_COLUMNS = {
    "created_at": "hb.created_at",
    "collection_date": "cr.collection_date",
    "batch_code": "hb.batch_code",
    "herb_name": "h.herb_name",
    "original_quantity": "hb.original_quantity",
    "batch_status": "hb.batch_status",
}

ALLOWED_BATCH_STATUSES = (
    "collected",
    "in_transit",
    "processing",
    "qa_pending",
    "qa_passed",
    "qa_failed",
    "manufactured",
    "recalled",
)


class CollectionValidationError(Exception):
    """Domain validation error carrying field messages and HTTP status code."""

    def __init__(self, errors: list[str] | str, status_code: int = 400) -> None:
        self.errors = [errors] if isinstance(errors, str) else errors
        super().__init__("; ".join(self.errors))
        self.status_code = status_code


def _parse_decimal(raw: Any, field_label: str, *, scale: int) -> Decimal:
    text = (str(raw) if raw is not None else "").strip()
    if not text:
        raise ValueError(f"{field_label} is required.")
    try:
        val = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_label} must be a valid decimal number.") from exc

    if not val.is_finite():
        raise ValueError(f"{field_label} must be a finite number (NaN and Infinity are rejected).")

    exponent = val.as_tuple().exponent
    if isinstance(exponent, int) and (-exponent) > scale:
        raise ValueError(f"{field_label} cannot have more than {scale} decimal places.")
    return val.quantize(Decimal(10) ** (-scale))


def _parse_collection_datetime(raw: Any) -> datetime:
    text = (str(raw) if raw is not None else "").strip()
    if not text:
        raise ValueError("Collection date and time are required.")

    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("Collection date and time must be a valid ISO timestamp.") from exc

    if parsed.tzinfo is not None:
        parsed_utc = parsed.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    else:
        parsed_utc = parsed.replace(microsecond=0)

    now_utc = datetime.utcnow().replace(microsecond=0)
    if parsed_utc > now_utc + timedelta(minutes=5):
        raise ValueError("Collection timestamp cannot be in the future.")
    if parsed_utc < datetime(2000, 1, 1, 0, 0, 0):
        raise ValueError("Collection timestamp cannot be earlier than year 2000.")
    return parsed_utc


def validate_collection_submission(form_data: Any) -> dict[str, Any]:
    """Validate all submitted herb batch registration fields strictly on the server."""
    errors: list[str] = []

    # 1. Herb selection
    herb_raw = (form_data.get("herb_id") or "").strip()
    herb: dict[str, Any] | None = None
    try:
        herb_id = int(herb_raw)
        if herb_id <= 0:
            raise ValueError
        herb = get_active_herb_by_id(herb_id)
        if herb is None:
            errors.append("Selected medicinal herb was not found in the active catalog.")
    except ValueError:
        errors.append("Please select a valid medicinal herb from the catalog.")

    # 2. Collection type
    collection_type = (form_data.get("collection_type") or "").strip()
    if collection_type not in ALLOWED_COLLECTION_TYPES:
        errors.append("Collection type must be either cultivated or wild harvested.")

    # 3. Collection date/time (UTC)
    collection_dt: datetime | None = None
    try:
        collection_dt = _parse_collection_datetime(form_data.get("collection_date"))
    except ValueError as exc:
        errors.append(str(exc))

    # 4. Quantity & Unit
    unit = (form_data.get("unit") or "").strip()
    if unit not in ALLOWED_UNITS:
        errors.append("Measurement unit must be one of: kg, g, or ton.")

    quantity: Decimal | None = None
    try:
        quantity = _parse_decimal(form_data.get("original_quantity"), "Original quantity", scale=3)
        if quantity <= 0:
            errors.append("Original quantity must be greater than zero.")
        elif quantity > MAX_DECIMAL_12_3:
            errors.append("Original quantity exceeds the supported decimal range.")
    except ValueError as exc:
        errors.append(str(exc))

    # 5. Location Capture Method, Coordinates, Capture Time & Accuracy
    client_method = (form_data.get("location_capture_method") or "manual").strip().lower()
    if client_method not in ALLOWED_CAPTURE_METHODS:
        errors.append("Location capture method must be either 'gps' or 'manual'.")

    lat_raw = (form_data.get("latitude") or "").strip()
    lng_raw = (form_data.get("longitude") or "").strip()
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    if bool(lat_raw) != bool(lng_raw):
        errors.append("Latitude and longitude must both be provided together.")
    else:
        try:
            latitude = _parse_decimal(lat_raw, "Latitude", scale=7)
            if latitude < Decimal("-90") or latitude > Decimal("90"):
                errors.append("Latitude must be between -90.0000000 and 90.0000000.")
        except ValueError as exc:
            errors.append(str(exc))

        try:
            longitude = _parse_decimal(lng_raw, "Longitude", scale=7)
            if longitude < Decimal("-180") or longitude > Decimal("180"):
                errors.append("Longitude must be between -180.0000000 and 180.0000000.")
        except ValueError as exc:
            errors.append(str(exc))

    accuracy_raw = (form_data.get("location_accuracy_m") or "").strip()
    accuracy_m: Decimal | None = None
    if accuracy_raw:
        try:
            accuracy_m = _parse_decimal(accuracy_raw, "Location accuracy", scale=2)
            if accuracy_m < 0 or accuracy_m > MAX_ACCURACY_10_2:
                errors.append("Location accuracy must be zero or positive (within DECIMAL bounds).")
        except ValueError as exc:
            errors.append(str(exc))

    location_captured_at: datetime | None = None
    if client_method == "gps":
        captured_raw = (form_data.get("location_captured_at") or "").strip()
        if not captured_raw:
            errors.append("Browser location capture timestamp is required for device-captured locations.")
        else:
            try:
                location_captured_at = _parse_collection_datetime(captured_raw)
            except ValueError as exc:
                errors.append(f"Location capture timestamp invalid: {exc}")

        gps_origin_ok = (form_data.get("confirm_gps_origin") or "").strip().lower() in ("on", "true", "1", "yes")
        if not gps_origin_ok:
            errors.append(
                "Please confirm that the captured device location corresponds to the actual herb collection origin."
            )
    else:
        # Manual entries / edits must never preserve or fabricate stale device accuracy or capture timestamps
        accuracy_m = None
        location_captured_at = None

    # 6. Region & Optional Locality
    region = (form_data.get("collection_region") or "").strip()
    locality = (form_data.get("locality") or "").strip()
    if len(region) < 3 or len(region) > 120:
        errors.append("Collection region must be between 3 and 120 characters.")
    if len(locality) > 60:
        errors.append("Village or locality must not exceed 60 characters.")
    full_region = f"{region} - {locality}" if (region and locality) else region
    if len(full_region) > 160:
        errors.append("Combined region and locality must not exceed 160 characters.")

    # 7. Notes / Remarks & Accuracy Confirmation
    notes = (form_data.get("notes") or "").strip()
    if len(notes) > 1000:
        errors.append("Harvest notes and remarks must not exceed 1000 characters.")

    confirmed = (form_data.get("confirm_accuracy") or "").strip().lower() in ("on", "true", "1", "yes")
    if not confirmed:
        errors.append("Please confirm that the entered collection information is accurate to your knowledge.")

    if errors:
        raise CollectionValidationError(errors, 400)

    return {
        "herb": herb,
        "collection_type": collection_type,
        "collection_date": collection_dt,
        "original_quantity": quantity,
        "unit": unit,
        "latitude": latitude,
        "longitude": longitude,
        "location_accuracy_m": accuracy_m,
        "location_capture_method": client_method,
        "location_captured_at": location_captured_at,
        "collection_region": full_region,
        "notes": notes or None,
    }


def _generate_candidate_batch_code(now_utc: datetime) -> str:
    return f"AT-HB-{now_utc.strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"


def register_herb_collection(
    *,
    collector_id: int,
    form_data: Any,
    photo_file=None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Validate submission, sanitize optional photo, hash canonically, and commit atomically."""
    cleaned = validate_collection_submission(form_data)
    prepared_photo: PreparedPhoto | None = sanitize_and_prepare_photo(photo_file)

    written_path: str | None = None
    event_uuid = str(uuid.uuid4())
    herb = cleaned["herb"]
    now_utc = datetime.utcnow().replace(microsecond=0)

    try:
        if prepared_photo is not None:
            write_prepared_photo(prepared_photo)
            written_path = prepared_photo.relative_path

        with db_transaction(dictionary=True) as (_, cursor):
            cursor.execute(
                "SELECT user_id, role, is_active, approval_status FROM users WHERE user_id = %s",
                (collector_id,),
            )
            actor = cursor.fetchone()
            if (
                not actor
                or actor.get("role") != "farmer_collector"
                or not actor.get("is_active")
                or actor.get("approval_status") != "approved"
            ):
                raise CollectionValidationError(
                    "Only approved active farmer/collector accounts may register herb batches.",
                    403,
                )

            cursor.execute(
                "SELECT herb_id, herb_name, botanical_name, ayurvedic_part FROM herbs WHERE herb_id = %s AND is_active = 1",
                (herb["herb_id"],),
            )
            locked_herb = cursor.fetchone()
            if not locked_herb:
                raise CollectionValidationError("Selected medicinal herb is unavailable.", 400)

            batch_code = None
            for _ in range(5):
                candidate = _generate_candidate_batch_code(now_utc)
                cursor.execute("SELECT 1 FROM herb_batches WHERE batch_code = %s", (candidate,))
                if cursor.fetchone() is None:
                    batch_code = candidate
                    break
            if batch_code is None:
                raise CollectionValidationError("Could not allocate a unique batch code. Please try again.", 500)

            canonical_json, data_hash = hash_collection_event(
                event_uuid=event_uuid,
                batch_code=batch_code,
                botanical_id=locked_herb["herb_id"],
                botanical_name=locked_herb["botanical_name"],
                collector_id=collector_id,
                collection_type=cleaned["collection_type"],
                collection_timestamp=cleaned["collection_date"],
                quantity=cleaned["original_quantity"],
                unit=cleaned["unit"],
                latitude=cleaned["latitude"],
                longitude=cleaned["longitude"],
                location_capture_method=cleaned["location_capture_method"],
                collection_region=cleaned["collection_region"],
                photo_sha256=prepared_photo.sha256_hex if prepared_photo else None,
                location_accuracy_m=cleaned["location_accuracy_m"],
                location_captured_at=cleaned["location_captured_at"],
                notes=cleaned["notes"],
                schema_version=COLLECTION_SCHEMA_VERSION,
            )

            cursor.execute(
                """
                INSERT INTO herb_batches (
                    batch_code, herb_id, collector_id, current_custodian_id,
                    original_quantity, processed_quantity, remaining_quantity,
                    unit, batch_status
                )
                VALUES (%s, %s, %s, %s, %s, 0.000, %s, %s, 'collected')
                """,
                (
                    batch_code,
                    locked_herb["herb_id"],
                    collector_id,
                    collector_id,
                    cleaned["original_quantity"],
                    cleaned["original_quantity"],
                    cleaned["unit"],
                ),
            )
            batch_id = int(cursor.lastrowid)

            cursor.execute(
                """
                INSERT INTO collection_records (
                    batch_id, collector_id, collection_type, collection_date,
                    collection_quantity, unit, latitude, longitude, location_accuracy_m,
                    location_capture_method, location_captured_at, collection_region,
                    photo_path, notes, record_hash, hash_schema_version
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    batch_id,
                    collector_id,
                    cleaned["collection_type"],
                    cleaned["collection_date"],
                    cleaned["original_quantity"],
                    cleaned["unit"],
                    cleaned["latitude"],
                    cleaned["longitude"],
                    cleaned["location_accuracy_m"],
                    cleaned["location_capture_method"],
                    cleaned["location_captured_at"],
                    cleaned["collection_region"],
                    written_path,
                    cleaned["notes"],
                    data_hash,
                    COLLECTION_SCHEMA_VERSION,
                ),
            )
            collection_id = int(cursor.lastrowid)

            cursor.execute(
                """
                INSERT INTO blockchain_transactions (
                    event_uuid, entity_type, entity_id, batch_code,
                    event_type, data_hash, tx_status
                )
                VALUES (%s, 'herb_batch', %s, %s, 'BATCH_REGISTERED', %s, 'pending')
                """,
                (event_uuid, batch_id, batch_code, data_hash),
            )
            tx_record_id = int(cursor.lastrowid)

            audit_details = {
                "batch_code": batch_code,
                "herb_id": locked_herb["herb_id"],
                "quantity": f"{cleaned['original_quantity']:f}",
                "unit": cleaned["unit"],
                "location_capture_method": cleaned["location_capture_method"],
                "hash_schema_version": COLLECTION_SCHEMA_VERSION,
                "event_uuid": event_uuid,
                "record_hash": data_hash,
                "photo_sha256": prepared_photo.sha256_hex if prepared_photo else None,
            }
            cursor.execute(
                """
                INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
                VALUES (%s, 'HERB_BATCH_REGISTERED', 'herb_batch', %s, %s, %s)
                """,
                (collector_id, batch_id, json.dumps(audit_details), ip_address),
            )

        return {
            "batch_id": batch_id,
            "collection_id": collection_id,
            "tx_record_id": tx_record_id,
            "batch_code": batch_code,
            "event_uuid": event_uuid,
            "data_hash": data_hash,
            "canonical_json": canonical_json,
            "photo_path": written_path,
        }
    except Exception:
        if written_path:
            delete_photo_file(written_path)
        raise


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _valid_iso_date(value: str) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    try:
        datetime.strptime(clean, "%Y-%m-%d")
        return clean
    except ValueError:
        return ""


def list_collector_batches(
    collector_id: int,
    *,
    search: str = "",
    herb_id: int | None = None,
    batch_status: str = "",
    date_from: str = "",
    date_to: str = "",
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    page: int = 1,
    per_page: int = 10,
) -> dict[str, Any]:
    """Return filtered, paginated batches scoped strictly to `collector_id`."""
    clauses = ["hb.collector_id = %s"]
    params: list[Any] = [collector_id]

    clean_search = (search or "").strip()
    if clean_search:
        esc = f"%{_escape_like(clean_search)}%"
        clauses.append("(hb.batch_code LIKE %s OR h.herb_name LIKE %s OR h.botanical_name LIKE %s)")
        params.extend([esc, esc, esc])

    if herb_id is not None and herb_id > 0:
        clauses.append("hb.herb_id = %s")
        params.append(herb_id)

    if batch_status in ALLOWED_BATCH_STATUSES:
        clauses.append("hb.batch_status = %s")
        params.append(batch_status)

    clean_from = _valid_iso_date(date_from)
    if clean_from:
        clauses.append("cr.collection_date >= %s")
        params.append(f"{clean_from} 00:00:00")

    clean_to = _valid_iso_date(date_to)
    if clean_to:
        clauses.append("cr.collection_date <= %s")
        params.append(f"{clean_to} 23:59:59")

    where_sql = f"WHERE {' AND '.join(clauses)}"
    sort_col = BATCH_SORT_COLUMNS.get(sort_by, "hb.created_at")
    safe_dir = "ASC" if (sort_dir or "").lower() == "asc" else "DESC"

    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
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
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            hb.created_at,
            h.herb_name,
            h.botanical_name,
            cr.collection_date,
            cr.collection_region,
            cr.location_capture_method,
            (
                SELECT bt.tx_status
                FROM blockchain_transactions bt
                WHERE bt.batch_code = hb.batch_code
                ORDER BY bt.tx_record_id DESC
                LIMIT 1
            ) AS blockchain_status
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
        {where_sql}
        ORDER BY {sort_col} {safe_dir}, hb.batch_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    unit_totals = fetch_all(
        """
        SELECT
            unit,
            COUNT(*) AS batch_count,
            COALESCE(SUM(original_quantity), 0) AS total_original,
            COALESCE(SUM(remaining_quantity), 0) AS total_remaining
        FROM herb_batches
        WHERE collector_id = %s
        GROUP BY unit
        ORDER BY FIELD(unit, 'kg', 'g', 'ton')
        """,
        (collector_id,),
    )

    return {
        "batches": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "unit_totals": unit_totals,
    }


def list_collector_collections(
    collector_id: int,
    *,
    search: str = "",
    page: int = 1,
    per_page: int = 12,
) -> dict[str, Any]:
    """Return geo-tagged collection records strictly belonging to `collector_id`."""
    clauses = ["cr.collector_id = %s"]
    params: list[Any] = [collector_id]

    clean_search = (search or "").strip()
    if clean_search:
        esc = f"%{_escape_like(clean_search)}%"
        clauses.append("(hb.batch_code LIKE %s OR h.herb_name LIKE %s OR cr.collection_region LIKE %s)")
        params.extend([esc, esc, esc])

    where_sql = f"WHERE {' AND '.join(clauses)}"
    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM collection_records cr
        JOIN herb_batches hb ON hb.batch_id = cr.batch_id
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
            cr.collection_id,
            cr.collection_type,
            cr.collection_date,
            cr.collection_quantity,
            cr.unit,
            cr.latitude,
            cr.longitude,
            cr.location_accuracy_m,
            cr.location_capture_method,
            cr.location_captured_at,
            cr.collection_region,
            cr.photo_path,
            cr.record_hash,
            cr.hash_schema_version,
            hb.batch_code,
            hb.batch_status,
            h.herb_name,
            h.botanical_name
        FROM collection_records cr
        JOIN herb_batches hb ON hb.batch_id = cr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        {where_sql}
        ORDER BY cr.collection_date DESC, cr.collection_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    return {
        "collections": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def list_collector_locations(
    collector_id: int,
    *,
    herb_id: int | None = None,
    collection_type: str = "",
    capture_method: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Return bounded, privacy-aware collection coordinates strictly for `collector_id`."""
    clauses = ["cr.collector_id = %s"]
    params: list[Any] = [collector_id]

    if herb_id is not None and herb_id > 0:
        clauses.append("hb.herb_id = %s")
        params.append(herb_id)

    if collection_type in ALLOWED_COLLECTION_TYPES:
        clauses.append("cr.collection_type = %s")
        params.append(collection_type)

    if capture_method in ALLOWED_CAPTURE_METHODS:
        clauses.append("cr.location_capture_method = %s")
        params.append(capture_method)

    clean_from = _valid_iso_date(date_from)
    if clean_from:
        clauses.append("cr.collection_date >= %s")
        params.append(f"{clean_from} 00:00:00")

    clean_to = _valid_iso_date(date_to)
    if clean_to:
        clauses.append("cr.collection_date <= %s")
        params.append(f"{clean_to} 23:59:59")

    where_sql = f"WHERE {' AND '.join(clauses)}"
    safe_limit = max(1, min(int(limit), 50))

    rows = fetch_all(
        f"""
        SELECT
            cr.collection_id,
            cr.collection_type,
            cr.collection_date,
            cr.collection_quantity,
            cr.unit,
            cr.latitude,
            cr.longitude,
            cr.location_accuracy_m,
            cr.location_capture_method,
            cr.location_captured_at,
            cr.collection_region,
            hb.batch_code,
            hb.batch_status,
            h.herb_id,
            h.herb_name,
            h.botanical_name
        FROM collection_records cr
        JOIN herb_batches hb ON hb.batch_id = cr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        {where_sql}
        ORDER BY cr.collection_date DESC, cr.collection_id DESC
        LIMIT %s
        """,
        tuple(params) + (safe_limit,),
    )

    markers = []
    has_wild_harvest = False
    gps_total = 0
    manual_total = 0
    for row in rows:
        is_wild = row["collection_type"] == "wild_harvested"
        if is_wild:
            has_wild_harvest = True
        if row["location_capture_method"] == "gps":
            gps_total += 1
        else:
            manual_total += 1
        markers.append(
            {
                "batch_code": row["batch_code"],
                "herb_name": row["herb_name"],
                "botanical_name": row["botanical_name"],
                "collection_type": row["collection_type"],
                "collection_date": row["collection_date"].strftime("%Y-%m-%d %H:%M UTC")
                if row.get("collection_date")
                else "",
                "quantity_label": f"{row['collection_quantity']} {row['unit']}",
                "latitude": float(row["latitude"]),
                "longitude": float(row["longitude"]),
                "latitude_str": f"{row['latitude']}",
                "longitude_str": f"{row['longitude']}",
                "accuracy_m": float(row["location_accuracy_m"])
                if row.get("location_accuracy_m") is not None
                else None,
                "capture_method": row["location_capture_method"],
                "captured_at": row["location_captured_at"].strftime("%Y-%m-%d %H:%M UTC")
                if row.get("location_captured_at")
                else None,
                "collection_region": row["collection_region"],
                "is_sensitive_wild": is_wild,
                "batch_status": row["batch_status"],
            }
        )

    return {
        "locations": markers,
        "total_shown": len(markers),
        "gps_total": gps_total,
        "manual_total": manual_total,
        "has_wild_harvest": has_wild_harvest,
    }


def get_collector_batch_detail(batch_code: str, viewer_user_id: int, viewer_role: str) -> tuple[dict[str, Any] | None, int]:
    """Fetch batch + collection + pending blockchain details with strict ownership check."""
    batch = fetch_one(
        """
        SELECT
            hb.*,
            h.herb_name,
            h.botanical_name,
            h.ayurvedic_part,
            u_col.full_name AS collector_name,
            u_col.organization_name AS collector_org,
            u_cust.full_name AS custodian_name
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_col ON u_col.user_id = hb.collector_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        WHERE hb.batch_code = %s
        """,
        (batch_code.strip(),),
    )
    if batch is None:
        return None, 404

    if viewer_role != "administrator" and int(batch["collector_id"]) != int(viewer_user_id):
        return None, 403

    collection = fetch_one(
        """
        SELECT *
        FROM collection_records
        WHERE batch_id = %s
        ORDER BY collection_id ASC
        LIMIT 1
        """,
        (batch["batch_id"],),
    )
    btx = fetch_one(
        """
        SELECT *
        FROM blockchain_transactions
        WHERE batch_code = %s
        ORDER BY tx_record_id DESC
        LIMIT 1
        """,
        (batch["batch_code"],),
    )

    from app.services.custody_service import build_batch_custody_timeline

    timeline, transfers = build_batch_custody_timeline(batch, collection)
    has_open_transfer = any(
        t["transfer_status"] in ("initiated", "in_transit", "disputed")
        for t in transfers
    )
    can_initiate_transfer = (
        viewer_role == "farmer_collector"
        and int(batch["current_custodian_id"]) == int(viewer_user_id)
        and batch["batch_status"] == "collected"
        and float(batch["remaining_quantity"]) > 0
        and not has_open_transfer
    )

    status_now = batch["batch_status"]
    if status_now == "qa_failed":
        planned_stages = [
            ("Batch Quarantined — QA Rejected", "Blocked from Manufacturing"),
        ]
    elif status_now == "manufactured":
        planned_stages = [
            ("On-Chain Anchoring & Consumer QR Verification", "Planned for Days 15–20"),
        ]
    elif status_now == "qa_passed":
        planned_stages = [
            ("Formulation & Product Manufacturing", "Eligible when in Manufacturer Custody (Day 14)"),
            ("On-Chain Anchoring & Consumer QR Verification", "Planned for Days 15–20"),
        ]
    elif status_now == "qa_pending":
        planned_stages = [
            ("Laboratory QA Verdict", "Ready in Quality Queue (Day 13)"),
            ("On-Chain Contract Anchoring & Manufacturing", "Planned for Days 14–16"),
        ]
    else:
        planned_stages = [
            ("Processing & Laboratory QA Inspection", "Planned for Days 12–13"),
            ("On-Chain Contract Anchoring & Manufacturing", "Planned for Days 14–16"),
        ]
    if not transfers and status_now not in ("qa_passed", "qa_failed", "qa_pending"):
        planned_stages.insert(0, ("Custody Handoff & Transport", "Ready to Initiate (Day 11)"))

    return {
        "batch": batch,
        "collection": collection,
        "blockchain_tx": btx,
        "transfers": transfers,
        "can_initiate_transfer": can_initiate_transfer,
        "timeline": timeline,
        "planned_stages": planned_stages,
    }, 200
