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
