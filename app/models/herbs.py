"""Botanical catalog, herb batch, and geo-tagged collection record data access."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.db import db_transaction, execute_statement, fetch_one


def create_herb(
    herb_name: str,
    botanical_name: str,
    ayurvedic_part: str,
    description: str | None = None,
    standard_unit: str = "kg",
) -> int:
    """Insert a botanical species into the `herbs` catalog."""
    query = """
        INSERT INTO herbs (herb_name, botanical_name, ayurvedic_part, description, standard_unit)
        VALUES (%s, %s, %s, %s, %s)
    """
    return execute_statement(
        query,
        (herb_name.strip(), botanical_name.strip(), ayurvedic_part.strip(), description, standard_unit),
    )


def get_herb_by_id(herb_id: int) -> dict | None:
    """Return a single botanical species row."""
    return fetch_one("SELECT * FROM herbs WHERE herb_id = %s", (herb_id,))


def create_herb_batch(
    batch_code: str,
    herb_id: int,
    collector_id: int,
    original_quantity: Decimal | float | str,
    unit: str = "kg",
    batch_status: str = "collected",
) -> int:
    """Register a new traceable raw herb batch with initial remaining stock."""
    qty = Decimal(str(original_quantity))
    if qty <= 0:
        raise ValueError("Batch quantity must be greater than zero.")

    query = """
        INSERT INTO herb_batches (
            batch_code, herb_id, collector_id, current_custodian_id,
            original_quantity, processed_quantity, remaining_quantity, unit, batch_status
        )
        VALUES (%s, %s, %s, %s, %s, 0.000, %s, %s, %s)
    """
    return execute_statement(
        query,
        (batch_code.strip(), herb_id, collector_id, collector_id, qty, qty, unit, batch_status),
    )


def get_batch_by_id(batch_id: int) -> dict | None:
    """Fetch a herb batch joined with botanical metadata."""
    query = """
        SELECT hb.*, h.herb_name, h.botanical_name, h.ayurvedic_part
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE hb.batch_id = %s
    """
    return fetch_one(query, (batch_id,))


def get_batch_by_code(batch_code: str) -> dict | None:
    """Fetch a herb batch by unique batch_code."""
    query = """
        SELECT hb.*, h.herb_name, h.botanical_name, h.ayurvedic_part
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE hb.batch_code = %s
    """
    return fetch_one(query, (batch_code.strip(),))


def create_collection_record(
    batch_id: int,
    collector_id: int,
    collection_type: str,
    collection_date: datetime,
    collection_quantity: Decimal | float | str,
    latitude: Decimal | float | str,
    longitude: Decimal | float | str,
    location_capture_method: str,
    collection_region: str,
    unit: str = "kg",
    location_accuracy_m: Decimal | float | str | None = None,
    photo_path: str | None = None,
    notes: str | None = None,
    record_hash: str | None = None,
) -> int:
    """Create a geo-tagged harvest/collection record (distinguishing GPS vs manual)."""
    if location_capture_method not in ("gps", "manual"):
        raise ValueError("location_capture_method must be 'gps' or 'manual'.")

    qty = Decimal(str(collection_quantity))
    lat = Decimal(str(latitude))
    lng = Decimal(str(longitude))
    acc = Decimal(str(location_accuracy_m)) if location_accuracy_m is not None else None

    query = """
        INSERT INTO collection_records (
            batch_id, collector_id, collection_type, collection_date,
            collection_quantity, unit, latitude, longitude, location_accuracy_m,
            location_capture_method, collection_region, photo_path, notes, record_hash
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    return execute_statement(
        query,
        (
            batch_id,
            collector_id,
            collection_type,
            collection_date,
            qty,
            unit,
            lat,
            lng,
            acc,
            location_capture_method,
            collection_region.strip(),
            photo_path,
            notes,
            record_hash,
        ),
    )


def update_batch_stock(
    batch_id: int,
    processed_delta: Decimal | float | str = 0,
    consumed_delta: Decimal | float | str = 0,
    new_status: str | None = None,
) -> None:
    """Atomically update processed and remaining stock inside a transaction."""
    proc_d = Decimal(str(processed_delta))
    cons_d = Decimal(str(consumed_delta))
    if proc_d < 0 or cons_d < 0:
        raise ValueError("Stock deltas must be non-negative.")

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT original_quantity, processed_quantity, remaining_quantity, batch_status "
            "FROM herb_batches WHERE batch_id = %s FOR UPDATE",
            (batch_id,),
        )
        row = cursor.fetchone()
        if not row:
            raise ValueError(f"Batch {batch_id} not found.")

        new_processed = row["processed_quantity"] + proc_d
        new_remaining = row["remaining_quantity"] - cons_d
        if new_remaining < 0 or new_processed > row["original_quantity"]:
            raise ValueError("Stock update would violate batch quantity bounds.")

        status = new_status or row["batch_status"]
        cursor.execute(
            """
            UPDATE herb_batches
            SET processed_quantity = %s, remaining_quantity = %s, batch_status = %s
            WHERE batch_id = %s
            """,
            (new_processed, new_remaining, status, batch_id),
        )
