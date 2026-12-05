"""Supply-chain custody transfer, processing, and quality report data access."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.db import db_transaction, execute_statement


def record_custody_transfer(
    batch_id: int,
    from_user_id: int,
    to_user_id: int,
    transfer_stage: str,
    transferred_quantity: Decimal | float | str,
    dispatch_time: datetime,
    unit: str = "kg",
    transfer_latitude: Decimal | float | str | None = None,
    transfer_longitude: Decimal | float | str | None = None,
    location_capture_method: str = "manual",
    transport_vehicle: str | None = None,
    transfer_status: str = "initiated",
    remarks: str | None = None,
    record_hash: str | None = None,
) -> int:
    """Append a custody transfer record and update batch custodian if received."""
    if from_user_id == to_user_id:
        raise ValueError("from_user_id and to_user_id must be distinct actors.")
    qty = Decimal(str(transferred_quantity))
    lat = Decimal(str(transfer_latitude)) if transfer_latitude is not None else None
    lng = Decimal(str(transfer_longitude)) if transfer_longitude is not None else None

    with db_transaction(dictionary=False) as (_, cursor):
        cursor.execute(
            """
            INSERT INTO custody_transfers (
                batch_id, from_user_id, to_user_id, transfer_stage,
                transferred_quantity, unit, transfer_latitude, transfer_longitude,
                location_capture_method, transport_vehicle, dispatch_time,
                transfer_status, remarks, record_hash
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                batch_id,
                from_user_id,
                to_user_id,
                transfer_stage,
                qty,
                unit,
                lat,
                lng,
                location_capture_method,
                transport_vehicle,
                dispatch_time,
                transfer_status,
                remarks,
                record_hash,
            ),
        )
        transfer_id = cursor.lastrowid
        if transfer_status == "received":
            cursor.execute(
                "UPDATE herb_batches SET current_custodian_id = %s WHERE batch_id = %s",
                (to_user_id, batch_id),
            )
        return transfer_id


def record_processing(
    batch_id: int,
    processor_id: int,
    process_type: str,
    input_quantity: Decimal | float | str,
    output_quantity: Decimal | float | str,
    facility_location: str,
    processed_at: datetime,
    unit: str = "kg",
    moisture_after_pct: Decimal | float | str | None = None,
    notes: str | None = None,
    record_hash: str | None = None,
) -> int:
    """Append a processing event and increment processed_quantity atomically."""
    in_qty = Decimal(str(input_quantity))
    out_qty = Decimal(str(output_quantity))
    moisture = Decimal(str(moisture_after_pct)) if moisture_after_pct is not None else None

    with db_transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT original_quantity, processed_quantity FROM herb_batches WHERE batch_id = %s FOR UPDATE",
            (batch_id,),
        )
        batch = cursor.fetchone()
        if not batch:
            raise ValueError(f"Batch {batch_id} not found.")

        cursor.execute(
            """
            INSERT INTO processing_records (
                batch_id, processor_id, process_type, input_quantity, output_quantity,
                unit, moisture_after_pct, facility_location, processed_at, notes, record_hash
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                batch_id,
                processor_id,
                process_type,
                in_qty,
                out_qty,
                unit,
                moisture,
                facility_location.strip(),
                processed_at,
                notes,
                record_hash,
            ),
        )
        processing_id = cursor.lastrowid
        new_processed = batch["processed_quantity"] + out_qty
        cursor.execute(
            "UPDATE herb_batches SET processed_quantity = %s, batch_status = 'processing' WHERE batch_id = %s",
            (new_processed, batch_id),
        )
        return processing_id


def record_quality_report(
    batch_id: int,
    inspector_id: int,
    report_code: str,
    tested_at: datetime,
    overall_status: str = "pending",
    moisture_pct: Decimal | float | str | None = None,
    ash_content_pct: Decimal | float | str | None = None,
    heavy_metals_ppm: Decimal | float | str | None = None,
    pesticide_residue_pass: bool = True,
    microbial_pass: bool = True,
    certificate_path: str | None = None,
    remarks: str | None = None,
    record_hash: str | None = None,
) -> int:
    """Insert a lab quality inspection report."""
    query = """
        INSERT INTO quality_reports (
            batch_id, inspector_id, report_code, moisture_pct, ash_content_pct,
            heavy_metals_ppm, pesticide_residue_pass, microbial_pass,
            overall_status, certificate_path, tested_at, remarks, record_hash
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    return execute_statement(
        query,
        (
            batch_id,
            inspector_id,
            report_code.strip(),
            Decimal(str(moisture_pct)) if moisture_pct is not None else None,
            Decimal(str(ash_content_pct)) if ash_content_pct is not None else None,
            Decimal(str(heavy_metals_ppm)) if heavy_metals_ppm is not None else None,
            1 if pesticide_residue_pass else 0,
            1 if microbial_pass else 0,
            overall_status,
            certificate_path,
            tested_at,
            remarks,
            record_hash,
        ),
    )
