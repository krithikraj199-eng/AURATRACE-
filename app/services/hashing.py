"""Canonical JSON serialization and SHA-256 fingerprinting utilities (v1.0 & v1.1)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Any

COLLECTION_SCHEMA_VERSION_V1_0 = "1.0"
COLLECTION_SCHEMA_VERSION = "1.1"
COLLECTION_EVENT_TYPE = "BATCH_REGISTERED"

TRANSFER_SCHEMA_VERSION = "1.0"
TRANSFER_EVENT_TYPE = "CUSTODY_TRANSFERRED"

PROCESSING_SCHEMA_VERSION = "1.0"
PROCESSING_EVENT_TYPE = "PROCESSING_RECORDED"

QUALITY_SCHEMA_VERSION = "1.0"
QUALITY_SCHEMA_VERSION_V1_1 = "1.1"
QUALITY_EVENT_TYPE = "QUALITY_INSPECTED"

PRODUCT_SCHEMA_VERSION = "1.0"
PRODUCT_EVENT_TYPE = "PRODUCT_MANUFACTURED"


def format_utc_iso_z(dt: datetime) -> str:
    """Normalize a naive-UTC or tz-aware datetime to 'YYYY-MM-DDTHH:MM:SSZ'."""
    if dt.tzinfo is not None:
        dt_utc = dt.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    else:
        dt_utc = dt.replace(microsecond=0)
    return f"{dt_utc.strftime('%Y-%m-%dT%H:%M:%S')}Z"


def format_fixed_decimal(value: Decimal | str | int, scale: int) -> str:
    """Serialize numeric Decimals at exact MySQL column scale without floating-point drift."""
    quant = Decimal(10) ** (-scale)
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError("Non-finite Decimal cannot be canonicalized.")
    return f"{dec.quantize(quant):f}"


def canonicalize_json(payload: dict[str, Any]) -> str:
    """Produce compact, sorted-key UTF-8 canonical JSON per BLOCKCHAIN_ARCHITECTURE.md."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_sha256_hex(raw_bytes: bytes) -> str:
    """Compute lowercase 64-character SHA-256 hex digest (distinct from Ethereum Keccak-256)."""
    return hashlib.sha256(raw_bytes).hexdigest()


def build_canonical_collection_payload(
    *,
    event_uuid: str,
    batch_code: str,
    botanical_id: int,
    botanical_name: str,
    collector_id: int,
    collection_type: str,
    collection_timestamp: datetime,
    quantity: Decimal,
    unit: str,
    latitude: Decimal,
    longitude: Decimal,
    location_capture_method: str,
    collection_region: str,
    photo_sha256: str | None = None,
    location_accuracy_m: Decimal | None = None,
    location_captured_at: datetime | None = None,
    notes: str | None = None,
    schema_version: str = COLLECTION_SCHEMA_VERSION,
) -> dict[str, Any]:
    """Construct immutable canonical collection payload for schema v1.0 or v1.1."""
    ts_z = format_utc_iso_z(collection_timestamp)
    payload: dict[str, Any] = {
        "botanical_id": int(botanical_id),
        "botanical_name": botanical_name.strip(),
        "collection_type": collection_type.strip(),
        "collection_timestamp_utc": ts_z,
        "quantity": format_fixed_decimal(quantity, 3),
        "unit": unit.strip(),
        "latitude": format_fixed_decimal(latitude, 7),
        "longitude": format_fixed_decimal(longitude, 7),
        "location_capture_method": location_capture_method.strip(),
        "collection_region": collection_region.strip(),
        "photo_sha256": photo_sha256.strip().lower() if photo_sha256 else None,
    }

    if schema_version == COLLECTION_SCHEMA_VERSION_V1_0:
        pass
    elif schema_version == COLLECTION_SCHEMA_VERSION:
        payload["location_accuracy_m"] = (
            format_fixed_decimal(location_accuracy_m, 2)
            if location_accuracy_m is not None
            else None
        )
        payload["location_captured_at_utc"] = (
            format_utc_iso_z(location_captured_at)
            if location_captured_at is not None
            else None
        )
        clean_notes = (notes or "").strip()
        payload["notes"] = clean_notes or None
    else:
        raise ValueError(f"Unsupported canonical collection schema version: {schema_version}")

    return {
        "schema_version": schema_version,
        "event_type": COLLECTION_EVENT_TYPE,
        "event_uuid": str(event_uuid).strip().lower(),
        "batch_code": batch_code.strip(),
        "actor_id": int(collector_id),
        "timestamp_utc": ts_z,
        "payload": payload,
    }


def hash_collection_event(**kwargs: Any) -> tuple[str, str]:
    """Return (canonical_json_str, sha256_64char_hex) for an immutable herb collection event."""
    payload = build_canonical_collection_payload(**kwargs)
    canonical_str = canonicalize_json(payload)
    digest_hex = compute_sha256_hex(canonical_str.encode("utf-8"))
    return canonical_str, digest_hex


def verify_persisted_collection_hash(
    *,
    batch_row: dict[str, Any],
    collection_row: dict[str, Any],
    botanical_name: str,
    event_uuid: str,
    photo_sha256: str | None = None,
) -> tuple[bool, str, str]:
    """Reconstruct canonical payload matching the persisted hash_schema_version and compare."""
    version = str(collection_row.get("hash_schema_version") or COLLECTION_SCHEMA_VERSION_V1_0)
    canonical_str, recomputed = hash_collection_event(
        event_uuid=event_uuid,
        batch_code=batch_row["batch_code"],
        botanical_id=batch_row["herb_id"],
        botanical_name=botanical_name,
        collector_id=collection_row["collector_id"],
        collection_type=collection_row["collection_type"],
        collection_timestamp=collection_row["collection_date"],
        quantity=collection_row["collection_quantity"],
        unit=collection_row["unit"],
        latitude=collection_row["latitude"],
        longitude=collection_row["longitude"],
        location_capture_method=collection_row["location_capture_method"],
        collection_region=collection_row["collection_region"],
        photo_sha256=photo_sha256,
        location_accuracy_m=collection_row.get("location_accuracy_m"),
        location_captured_at=collection_row.get("location_captured_at"),
        notes=collection_row.get("notes"),
        schema_version=version,
    )
    stored = (collection_row.get("record_hash") or "").strip().lower()
    return (bool(stored) and recomputed == stored), recomputed, canonical_str


def build_canonical_transfer_payload(
    *,
    event_uuid: str,
    batch_code: str,
    from_user_id: int,
    to_user_id: int,
    transfer_stage: str,
    transferred_quantity: Decimal | str | int,
    unit: str,
    handover_region: str,
    transfer_latitude: Decimal | str | None = None,
    transfer_longitude: Decimal | str | None = None,
    location_capture_method: str = "manual",
    location_accuracy_m: Decimal | str | None = None,
    location_captured_at: datetime | None = None,
    transport_vehicle: str | None = None,
    dispatch_time: datetime,
    received_time: datetime,
    remarks: str | None = None,
    schema_version: str = TRANSFER_SCHEMA_VERSION,
) -> dict[str, Any]:
    """Construct immutable canonical payload for an accepted Day 11 custody transfer (v1.0)."""
    if schema_version != TRANSFER_SCHEMA_VERSION:
        raise ValueError(f"Unsupported canonical transfer schema version: {schema_version}")

    received_z = format_utc_iso_z(received_time)
    dispatch_z = format_utc_iso_z(dispatch_time)
    clean_vehicle = (transport_vehicle or "").strip() or None
    clean_remarks = (remarks or "").strip() or None

    payload: dict[str, Any] = {
        "from_user_id": int(from_user_id),
        "to_user_id": int(to_user_id),
        "transfer_stage": transfer_stage.strip(),
        "transferred_quantity": format_fixed_decimal(transferred_quantity, 3),
        "unit": unit.strip(),
        "handover_region": handover_region.strip(),
        "transfer_latitude": (
            format_fixed_decimal(transfer_latitude, 7)
            if transfer_latitude is not None
            else None
        ),
        "transfer_longitude": (
            format_fixed_decimal(transfer_longitude, 7)
            if transfer_longitude is not None
            else None
        ),
        "location_capture_method": location_capture_method.strip(),
        "location_accuracy_m": (
            format_fixed_decimal(location_accuracy_m, 2)
            if location_accuracy_m is not None
            else None
        ),
        "location_captured_at_utc": (
            format_utc_iso_z(location_captured_at)
            if location_captured_at is not None
            else None
        ),
        "transport_vehicle": clean_vehicle,
        "dispatch_time_utc": dispatch_z,
        "received_time_utc": received_z,
        "remarks": clean_remarks,
    }

    return {
        "schema_version": schema_version,
        "event_type": TRANSFER_EVENT_TYPE,
        "event_uuid": str(event_uuid).strip().lower(),
        "batch_code": batch_code.strip(),
        "actor_id": int(to_user_id),
        "timestamp_utc": received_z,
        "payload": payload,
    }


def hash_custody_transfer_event(**kwargs: Any) -> tuple[str, str]:
    """Return (canonical_json_str, sha256_64char_hex) for an accepted custody transfer."""
    payload = build_canonical_transfer_payload(**kwargs)
    canonical_str = canonicalize_json(payload)
    digest_hex = compute_sha256_hex(canonical_str.encode("utf-8"))
    return canonical_str, digest_hex


def verify_persisted_transfer_hash(
    *,
    batch_code: str,
    transfer_row: dict[str, Any],
) -> tuple[bool, str, str]:
    """Reconstruct canonical transfer JSON for an accepted transfer and verify stored SHA-256."""
    stored = (transfer_row.get("record_hash") or "").strip().lower()
    if (
        not stored
        or not transfer_row.get("event_uuid")
        or transfer_row.get("received_time") is None
    ):
        return False, "", ""

    version = str(transfer_row.get("hash_schema_version") or TRANSFER_SCHEMA_VERSION)
    canonical_str, recomputed = hash_custody_transfer_event(
        event_uuid=transfer_row["event_uuid"],
        batch_code=batch_code,
        from_user_id=transfer_row["from_user_id"],
        to_user_id=transfer_row["to_user_id"],
        transfer_stage=transfer_row["transfer_stage"],
        transferred_quantity=transfer_row["transferred_quantity"],
        unit=transfer_row["unit"],
        handover_region=transfer_row.get("handover_region") or "",
        transfer_latitude=transfer_row.get("transfer_latitude"),
        transfer_longitude=transfer_row.get("transfer_longitude"),
        location_capture_method=transfer_row.get("location_capture_method") or "manual",
        location_accuracy_m=transfer_row.get("location_accuracy_m"),
        location_captured_at=transfer_row.get("location_captured_at"),
        transport_vehicle=transfer_row.get("transport_vehicle"),
        dispatch_time=transfer_row["dispatch_time"],
        received_time=transfer_row["received_time"],
        remarks=transfer_row.get("remarks"),
        schema_version=version,
    )
    return recomputed == stored, recomputed, canonical_str


def build_canonical_processing_payload(
    *,
    event_uuid: str,
    batch_code: str,
    processing_id: int,
    processor_id: int,
    process_type: str,
    facility_location: str,
    started_at: datetime,
    processed_at: datetime,
    input_quantity: Decimal | str | int,
    output_quantity: Decimal | str | int,
    weight_reduction: Decimal | str | int,
    yield_pct: Decimal | str | int,
    unit: str,
    moisture_before_pct: Decimal | str | None = None,
    moisture_after_pct: Decimal | str | None = None,
    loss_reason: str | None = None,
    equipment_notes: str | None = None,
    notes: str | None = None,
    photo_sha256: str | None = None,
    schema_version: str = PROCESSING_SCHEMA_VERSION,
) -> dict[str, Any]:
    """Construct immutable canonical payload for a completed Day 12 processing operation (v1.0)."""
    if schema_version != PROCESSING_SCHEMA_VERSION:
        raise ValueError(f"Unsupported canonical processing schema version: {schema_version}")

    completed_z = format_utc_iso_z(processed_at)
    started_z = format_utc_iso_z(started_at)

    payload: dict[str, Any] = {
        "processing_id": int(processing_id),
        "processor_id": int(processor_id),
        "process_type": process_type.strip(),
        "facility_location": facility_location.strip(),
        "started_at_utc": started_z,
        "completed_at_utc": completed_z,
        "input_quantity": format_fixed_decimal(input_quantity, 3),
        "output_quantity": format_fixed_decimal(output_quantity, 3),
        "weight_reduction": format_fixed_decimal(weight_reduction, 3),
        "yield_pct": format_fixed_decimal(yield_pct, 2),
        "unit": unit.strip(),
        "moisture_before_pct": (
            format_fixed_decimal(moisture_before_pct, 2)
            if moisture_before_pct is not None
            else None
        ),
        "moisture_after_pct": (
            format_fixed_decimal(moisture_after_pct, 2)
            if moisture_after_pct is not None
            else None
        ),
        "loss_reason": (loss_reason or "").strip() or None,
        "equipment_notes": (equipment_notes or "").strip() or None,
        "notes": (notes or "").strip() or None,
        "photo_sha256": photo_sha256.strip().lower() if photo_sha256 else None,
    }

    return {
        "schema_version": schema_version,
        "event_type": PROCESSING_EVENT_TYPE,
        "event_uuid": str(event_uuid).strip().lower(),
        "batch_code": batch_code.strip(),
        "actor_id": int(processor_id),
        "timestamp_utc": completed_z,
        "payload": payload,
    }


def hash_processing_event(**kwargs: Any) -> tuple[str, str]:
    """Return (canonical_json_str, sha256_64char_hex) for a botanical processing event."""
    payload = build_canonical_processing_payload(**kwargs)
    canonical_str = canonicalize_json(payload)
    digest_hex = compute_sha256_hex(canonical_str.encode("utf-8"))
    return canonical_str, digest_hex


def verify_persisted_processing_hash(
    *,
    batch_code: str,
    processing_row: dict[str, Any],
) -> tuple[bool, str, str]:
    """Reconstruct canonical JSON from persisted `processing_records` row and compare SHA-256."""
    stored = (processing_row.get("record_hash") or "").strip().lower()
    if (
        not stored
        or not processing_row.get("event_uuid")
        or processing_row.get("started_at") is None
        or processing_row.get("processed_at") is None
    ):
        return False, "", ""

    version = str(processing_row.get("hash_schema_version") or PROCESSING_SCHEMA_VERSION)
    canonical_str, recomputed = hash_processing_event(
        event_uuid=processing_row["event_uuid"],
        batch_code=batch_code,
        processing_id=processing_row["processing_id"],
        processor_id=processing_row["processor_id"],
        process_type=processing_row["process_type"],
        facility_location=processing_row["facility_location"],
        started_at=processing_row["started_at"],
        processed_at=processing_row["processed_at"],
        input_quantity=processing_row["input_quantity"],
        output_quantity=processing_row["output_quantity"],
        weight_reduction=processing_row["weight_reduction"],
        yield_pct=processing_row["yield_pct"],
        unit=processing_row["unit"],
        moisture_before_pct=processing_row.get("moisture_before_pct"),
        moisture_after_pct=processing_row.get("moisture_after_pct"),
        loss_reason=processing_row.get("loss_reason"),
        equipment_notes=processing_row.get("equipment_notes"),
        notes=processing_row.get("notes"),
        photo_sha256=processing_row.get("photo_sha256"),
        schema_version=version,
    )
    return recomputed == stored, recomputed, canonical_str


def build_canonical_quality_payload(
    *,
    event_uuid: str,
    batch_code: str,
    report_id: int,
    report_code: str,
    inspector_id: int,
    laboratory_name: str,
    tested_at: datetime,
    moisture_pct: Decimal | str,
    ash_content_pct: Decimal | str,
    heavy_metals_ppm: Decimal | str,
    foreign_matter_pct: Decimal | str | None = None,
    pesticide_residue_pass: bool,
    microbial_pass: bool,
    visual_adulteration_pass: bool,
    overall_status: str,
    remarks: str | None = None,
    certificate_sha256: str | None = None,
    specification_reference: str | None = None,
    acceptance_criteria: str | None = None,
    schema_version: str = QUALITY_SCHEMA_VERSION_V1_1,
) -> dict[str, Any]:
    """Construct immutable canonical payload for a laboratory quality inspection verdict (v1.0 & v1.1)."""
    if schema_version not in (QUALITY_SCHEMA_VERSION, QUALITY_SCHEMA_VERSION_V1_1):
        raise ValueError(f"Unsupported canonical quality schema version: {schema_version}")

    tested_z = format_utc_iso_z(tested_at)
    payload: dict[str, Any] = {
        "report_id": int(report_id),
        "report_code": report_code.strip(),
        "inspector_id": int(inspector_id),
        "laboratory_name": laboratory_name.strip(),
        "tested_at_utc": tested_z,
        "moisture_pct": format_fixed_decimal(moisture_pct, 2),
        "ash_content_pct": format_fixed_decimal(ash_content_pct, 2),
        "heavy_metals_ppm": format_fixed_decimal(heavy_metals_ppm, 3),
        "foreign_matter_pct": (
            format_fixed_decimal(foreign_matter_pct, 2)
            if foreign_matter_pct is not None
            else None
        ),
        "pesticide_residue_pass": bool(pesticide_residue_pass),
        "microbial_pass": bool(microbial_pass),
        "visual_adulteration_pass": bool(visual_adulteration_pass),
        "overall_status": overall_status.strip().lower(),
        "remarks": (remarks or "").strip() or None,
        "certificate_sha256": certificate_sha256.strip().lower() if certificate_sha256 else None,
    }
    if schema_version == QUALITY_SCHEMA_VERSION_V1_1:
        payload["specification_reference"] = (specification_reference or "").strip() or None
        payload["acceptance_criteria"] = (acceptance_criteria or "").strip() or None

    return {
        "schema_version": schema_version,
        "event_type": QUALITY_EVENT_TYPE,
        "event_uuid": str(event_uuid).strip().lower(),
        "batch_code": batch_code.strip(),
        "actor_id": int(inspector_id),
        "timestamp_utc": tested_z,
        "payload": payload,
    }


def hash_quality_event(**kwargs: Any) -> tuple[str, str]:
    """Return (canonical_json_str, sha256_64char_hex) for a laboratory QA inspection report."""
    payload = build_canonical_quality_payload(**kwargs)
    canonical_str = canonicalize_json(payload)
    digest_hex = compute_sha256_hex(canonical_str.encode("utf-8"))
    return canonical_str, digest_hex


def verify_persisted_quality_hash(
    *,
    batch_code: str,
    report_row: dict[str, Any],
) -> tuple[bool, str, str]:
    """Reconstruct canonical JSON from persisted `quality_reports` row and compare SHA-256."""
    stored = (report_row.get("record_hash") or "").strip().lower()
    if (
        not stored
        or not report_row.get("event_uuid")
        or report_row.get("tested_at") is None
        or report_row.get("moisture_pct") is None
        or report_row.get("ash_content_pct") is None
        or report_row.get("heavy_metals_ppm") is None
    ):
        return False, "", ""

    version = str(report_row.get("hash_schema_version") or QUALITY_SCHEMA_VERSION)
    canonical_str, recomputed = hash_quality_event(
        event_uuid=report_row["event_uuid"],
        batch_code=batch_code,
        report_id=report_row["report_id"],
        report_code=report_row["report_code"],
        inspector_id=report_row["inspector_id"],
        laboratory_name=report_row.get("laboratory_name") or "",
        tested_at=report_row["tested_at"],
        moisture_pct=report_row["moisture_pct"],
        ash_content_pct=report_row["ash_content_pct"],
        heavy_metals_ppm=report_row["heavy_metals_ppm"],
        foreign_matter_pct=report_row.get("foreign_matter_pct"),
        pesticide_residue_pass=bool(report_row.get("pesticide_residue_pass")),
        microbial_pass=bool(report_row.get("microbial_pass")),
        visual_adulteration_pass=bool(report_row.get("visual_adulteration_pass", 1)),
        overall_status=report_row["overall_status"],
        remarks=report_row.get("remarks"),
        certificate_sha256=report_row.get("certificate_sha256"),
        specification_reference=report_row.get("specification_reference"),
        acceptance_criteria=report_row.get("acceptance_criteria"),
        schema_version=version,
    )
    return recomputed == stored, recomputed, canonical_str


def build_canonical_product_payload(
    *,
    event_uuid: str,
    product_id: int,
    product_code: str,
    product_name: str,
    formulation_type: str,
    manufacturer_id: int,
    facility_reference: str,
    production_reference: str | None,
    manufactured_at: datetime,
    expiry_date_str: str,
    output_quantity: Decimal | str,
    output_unit: str,
    package_count: int | None = None,
    net_quantity_per_package: Decimal | str | None = None,
    net_package_unit: str | None = None,
    manufacturing_loss: Decimal | str | None = None,
    packaging_info: str | None = None,
    product_description: str | None = None,
    formulation_notes: str | None = None,
    photo_sha256: str | None = None,
    ingredients: list[dict[str, Any]],
    schema_version: str = PRODUCT_SCHEMA_VERSION,
) -> dict[str, Any]:
    """Construct deterministic canonical payload for finished product manufacturing (v1.0)."""
    if schema_version != PRODUCT_SCHEMA_VERSION:
        raise ValueError(f"Unsupported canonical product schema version: {schema_version}")

    mfg_z = format_utc_iso_z(manufactured_at)
    sorted_ingredients = sorted(
        ingredients,
        key=lambda item: (int(item["batch_id"]), str(item["batch_code"]).strip()),
    )
    canonical_ingredients = [
        {
            "batch_id": int(item["batch_id"]),
            "batch_code": str(item["batch_code"]).strip(),
            "herb_id": int(item["herb_id"]),
            "quantity_used": format_fixed_decimal(item["quantity_used"], 3),
            "unit": str(item["unit"]).strip().lower(),
            "percentage_share": (
                format_fixed_decimal(item["percentage_share"], 2)
                if item.get("percentage_share") is not None
                else None
            ),
            "processing_id": int(item["processing_id"]) if item.get("processing_id") is not None else None,
            "quality_report_id": int(item["quality_report_id"]) if item.get("quality_report_id") is not None else None,
        }
        for item in sorted_ingredients
    ]

    payload: dict[str, Any] = {
        "product_id": int(product_id),
        "product_code": product_code.strip(),
        "product_name": product_name.strip(),
        "formulation_type": formulation_type.strip(),
        "manufacturer_id": int(manufacturer_id),
        "facility_reference": facility_reference.strip(),
        "production_reference": (production_reference or "").strip() or None,
        "manufactured_at_utc": mfg_z,
        "expiry_date": expiry_date_str.strip(),
        "output_quantity": format_fixed_decimal(output_quantity, 3),
        "output_unit": output_unit.strip().lower(),
        "package_count": int(package_count) if package_count is not None else None,
        "net_quantity_per_package": (
            format_fixed_decimal(net_quantity_per_package, 3)
            if net_quantity_per_package is not None
            else None
        ),
        "net_package_unit": (net_package_unit or "").strip().lower() or None,
        "manufacturing_loss": (
            format_fixed_decimal(manufacturing_loss, 3)
            if manufacturing_loss is not None
            else None
        ),
        "packaging_info": (packaging_info or "").strip() or None,
        "product_description": (product_description or "").strip() or None,
        "formulation_notes": (formulation_notes or "").strip() or None,
        "photo_sha256": photo_sha256.strip().lower() if photo_sha256 else None,
        "ingredients": canonical_ingredients,
    }

    return {
        "schema_version": schema_version,
        "event_type": PRODUCT_EVENT_TYPE,
        "event_uuid": str(event_uuid).strip().lower(),
        "batch_code": product_code.strip(),
        "actor_id": int(manufacturer_id),
        "timestamp_utc": mfg_z,
        "payload": payload,
    }


def hash_product_event(**kwargs: Any) -> tuple[str, str]:
    """Return (canonical_json_str, sha256_64char_hex) for a finished product formulation."""
    payload = build_canonical_product_payload(**kwargs)
    canonical_str = canonicalize_json(payload)
    digest_hex = compute_sha256_hex(canonical_str.encode("utf-8"))
    return canonical_str, digest_hex


def verify_persisted_product_hash(
    *,
    product_row: dict[str, Any],
    ingredient_rows: list[dict[str, Any]],
) -> tuple[bool, str, str]:
    """Reconstruct canonical JSON from persisted `products` and `product_ingredients` and compare."""
    stored = (product_row.get("record_hash") or "").strip().lower()
    if (
        not stored
        or not product_row.get("event_uuid")
        or product_row.get("manufactured_at") is None
        or not ingredient_rows
    ):
        return False, "", ""

    version = str(product_row.get("hash_schema_version") or PRODUCT_SCHEMA_VERSION)
    canonical_str, recomputed = hash_product_event(
        event_uuid=product_row["event_uuid"],
        product_id=product_row["product_id"],
        product_code=product_row["product_code"],
        product_name=product_row["product_name"],
        formulation_type=product_row["formulation_type"],
        manufacturer_id=product_row["manufacturer_id"],
        facility_reference=product_row.get("facility_reference") or "",
        production_reference=product_row.get("production_reference"),
        manufactured_at=product_row["manufactured_at"],
        expiry_date_str=str(product_row["expiry_date"]),
        output_quantity=(
            product_row["output_quantity"]
            if product_row.get("output_quantity") is not None
            else product_row["batch_size"]
        ),
        output_unit=product_row.get("output_unit") or product_row["batch_unit"],
        package_count=product_row.get("package_count"),
        net_quantity_per_package=product_row.get("net_quantity_per_package"),
        net_package_unit=product_row.get("net_package_unit"),
        manufacturing_loss=product_row.get("manufacturing_loss"),
        packaging_info=product_row.get("packaging_info"),
        product_description=product_row.get("product_description"),
        formulation_notes=product_row.get("formulation_notes"),
        photo_sha256=product_row.get("photo_sha256"),
        ingredients=ingredient_rows,
        schema_version=version,
    )
    return recomputed == stored, recomputed, canonical_str
