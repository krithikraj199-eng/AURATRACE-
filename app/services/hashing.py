"""Canonical JSON serialization and SHA-256 fingerprinting utilities (not Keccak-256)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Any

COLLECTION_SCHEMA_VERSION = "1.0"
COLLECTION_EVENT_TYPE = "BATCH_REGISTERED"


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
) -> dict[str, Any]:
    """Construct immutable canonical collection payload matching persisted MySQL precision."""
    ts_z = format_utc_iso_z(collection_timestamp)
    return {
        "schema_version": COLLECTION_SCHEMA_VERSION,
        "event_type": COLLECTION_EVENT_TYPE,
        "event_uuid": str(event_uuid).strip().lower(),
        "batch_code": batch_code.strip(),
        "actor_id": int(collector_id),
        "timestamp_utc": ts_z,
        "payload": {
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
        },
    }


def hash_collection_event(**kwargs: Any) -> tuple[str, str]:
    """Return (canonical_json_str, sha256_64char_hex) for an immutable herb collection event."""
    payload = build_canonical_collection_payload(**kwargs)
    canonical_str = canonicalize_json(payload)
    digest_hex = compute_sha256_hex(canonical_str.encode("utf-8"))
    return canonical_str, digest_hex
