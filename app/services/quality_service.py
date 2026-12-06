"""Laboratory quality inspection, contamination validation, SHA-256 hashing, and manufacturer gating service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from typing import Any
import uuid

from app.db import db_transaction, fetch_all, fetch_one
from app.services.custody_service import build_batch_custody_timeline
from app.services.hashing import (
    QUALITY_EVENT_TYPE,
    QUALITY_SCHEMA_VERSION_V1_1,
    hash_quality_event,
    verify_persisted_quality_hash,
)
from app.services.upload_security import (
    UploadValidationError,
    delete_photo_file,
    sanitize_and_prepare_photo,
    write_prepared_photo,
)

ALLOWED_QA_VERDICTS = ("passed", "failed")
ALLOWED_QA_FILTER_STATUSES = ("all", "passed", "failed")
ALLOWED_QUEUE_SORT_COLUMNS = {
    "updated_at": "hb.updated_at",
    "batch_code": "hb.batch_code",
    "herb_name": "h.herb_name",
    "quantity": "hb.remaining_quantity",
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
    min_val: Decimal,
    max_val: Decimal,
    max_scale: int = 2,
    required: bool = True,
) -> tuple[Decimal | None, str | None]:
    """Validate finite Decimal bounds and scale strictly without inventing defaults."""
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

    if dec < min_val or dec > max_val:
        return None, f"{label} must be between {min_val} and {max_val}."

    return dec, None


def _parse_pass_flag(raw: Any, label: str) -> tuple[bool | None, str | None]:
    """Parse explicit pass/fail selection strictly without defaulting missing inputs to pass."""
    val = (str(raw).strip().lower() if raw is not None else "")
    if val in ("pass", "passed", "1", "true", "yes"):
        return True, None
    if val in ("fail", "failed", "0", "false", "no"):
        return False, None
    return None, f"Select Pass or Fail for {label}."


def _parse_tested_at(raw: Any) -> tuple[datetime | None, str | None]:
    """Parse laboratory inspection timestamp cleanly into UTC naive datetime."""
    text = (str(raw).strip() if raw is not None else "")
    if not text:
        return None, "Laboratory test timestamp (UTC) is required."

    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None, "Laboratory test timestamp must be a valid date and time."

    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)
    else:
        dt = dt.replace(microsecond=0)

    if dt > _now_utc_naive() + timedelta(minutes=5):
        return None, "Laboratory test timestamp cannot be far in the future (UTC)."
    return dt, None


def _generate_unique_report_code(cursor) -> str:
    """Generate unique AT-QA-YYYYMMDD-XXXXXX identifier."""
    day_str = _now_utc_naive().strftime("%Y%m%d")
    for _ in range(10):
        suffix = uuid.uuid4().hex[:6].upper()
        candidate = f"AT-QA-{day_str}-{suffix}"
        cursor.execute("SELECT 1 FROM quality_reports WHERE report_code = %s", (candidate,))
        if cursor.fetchone() is None:
            return candidate
    raise RuntimeError("Unable to allocate unique QA report code.")


def list_qa_pending_queue(
    *,
    search: str = "",
    sort_by: str = "updated_at",
    sort_dir: str = "asc",
    page: int = 1,
    per_page: int = 12,
) -> dict[str, Any]:
    """List processed batches currently awaiting laboratory QA inspection (`qa_pending`)."""
    clauses = [
        "hb.batch_status = 'qa_pending'",
        "hb.remaining_quantity > 0",
        "EXISTS (SELECT 1 FROM processing_records pr_req WHERE pr_req.batch_id = hb.batch_id)",
        "NOT EXISTS (SELECT 1 FROM custody_transfers ct_u WHERE ct_u.batch_id = hb.batch_id AND ct_u.transfer_status IN ('initiated', 'in_transit', 'disputed'))",
        "NOT EXISTS (SELECT 1 FROM quality_reports qr_done WHERE qr_done.batch_id = hb.batch_id AND qr_done.overall_status IN ('passed', 'failed'))",
    ]
    params: list[Any] = []

    clean_search = (search or "").strip()
    if clean_search:
        esc = f"%{_escape_like(clean_search)}%"
        clauses.append("(hb.batch_code LIKE %s OR h.herb_name LIKE %s OR h.botanical_name LIKE %s OR u_cust.full_name LIKE %s)")
        params.extend([esc, esc, esc, esc])

    where_sql = f"WHERE {' AND '.join(clauses)}"
    sort_col = ALLOWED_QUEUE_SORT_COLUMNS.get(sort_by, "hb.updated_at")
    safe_dir = "DESC" if (sort_dir or "").lower() == "desc" else "ASC"

    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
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
            hb.updated_at,
            h.herb_name,
            h.botanical_name,
            u_cust.full_name AS custodian_name,
            pr.processing_id,
            pr.process_type,
            pr.yield_pct,
            pr.facility_location,
            pr.processed_at
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        JOIN processing_records pr ON pr.batch_id = hb.batch_id
        {where_sql}
        ORDER BY {sort_col} {safe_dir}, hb.batch_id ASC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    return {
        "batches": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def list_eligible_batches_for_qa() -> list[dict[str, Any]]:
    """Return processed qa_pending batches eligible for Day 13 QA report submission."""
    return list_qa_pending_queue(page=1, per_page=50)["batches"]


def record_quality_inspection(
    inspector_id: int,
    form_data: dict[str, Any],
    cert_file=None,
) -> tuple[dict[str, Any] | None, list[str], int]:
    """Validate laboratory results and atomically transition batch to `qa_passed` or `qa_failed`."""
    errors: list[str] = []

    raw_batch_id = (form_data.get("batch_id") or "").strip()
    try:
        batch_id = int(raw_batch_id)
        if batch_id <= 0:
            raise ValueError
    except ValueError:
        errors.append("Select a valid processed batch awaiting quality inspection.")
        batch_id = 0

    laboratory_name = (form_data.get("laboratory_name") or "").strip()
    if len(laboratory_name) < 3 or len(laboratory_name) > 160:
        errors.append("Testing laboratory name / reference must be between 3 and 160 characters.")

    specification_reference = (form_data.get("specification_reference") or "").strip()
    if len(specification_reference) < 5 or len(specification_reference) > 160:
        errors.append("Applicable quality specification & version reference (5–160 chars) is required.")

    acceptance_criteria = (form_data.get("acceptance_criteria") or "").strip()
    if len(acceptance_criteria) < 5 or len(acceptance_criteria) > 255:
        errors.append("Documented laboratory acceptance criteria note (5–255 chars) is required.")

    overall_status = (form_data.get("overall_status") or "").strip().lower()
    if overall_status not in ALLOWED_QA_VERDICTS:
        errors.append("Select a final inspection verdict: Passed or Failed.")

    tested_at, dt_err = _parse_tested_at(form_data.get("tested_at"))
    if dt_err:
        errors.append(dt_err)

    moisture_pct, m_err = _parse_decimal(
        form_data.get("moisture_pct"),
        "Measured moisture (%)",
        min_val=Decimal("0"),
        max_val=Decimal("100"),
        max_scale=2,
        required=True,
    )
    if m_err:
        errors.append(m_err)

    ash_pct, a_err = _parse_decimal(
        form_data.get("ash_content_pct"),
        "Total ash content (%)",
        min_val=Decimal("0"),
        max_val=Decimal("100"),
        max_scale=2,
        required=True,
    )
    if a_err:
        errors.append(a_err)

    heavy_metals_ppm, hm_err = _parse_decimal(
        form_data.get("heavy_metals_ppm"),
        "Heavy metals concentration (ppm)",
        min_val=Decimal("0"),
        max_val=Decimal("10000"),
        max_scale=3,
        required=True,
    )
    if hm_err:
        errors.append(hm_err)

    foreign_matter_pct, fm_err = _parse_decimal(
        form_data.get("foreign_matter_pct"),
        "Foreign matter (%)",
        min_val=Decimal("0"),
        max_val=Decimal("100"),
        max_scale=2,
        required=False,
    )
    if fm_err:
        errors.append(fm_err)

    pesticide_pass, p_err = _parse_pass_flag(form_data.get("pesticide_residue_pass"), "pesticide residue screening")
    microbial_pass, mic_err = _parse_pass_flag(form_data.get("microbial_pass"), "microbial contamination screening")
    visual_pass, vis_err = _parse_pass_flag(form_data.get("visual_adulteration_pass"), "visual & adulteration screening")
    for err in (p_err, mic_err, vis_err):
        if err:
            errors.append(err)

    if (
        overall_status == "passed"
        and pesticide_pass is not None
        and microbial_pass is not None
        and visual_pass is not None
        and (not pesticide_pass or not microbial_pass or not visual_pass)
    ):
        errors.append(
            "Inconsistent verdict blocked: cannot issue PASSED when pesticide residue, microbial, or visual/adulteration screening failed."
        )

    remarks = (form_data.get("remarks") or "").strip()
    if overall_status == "failed" and len(remarks) < 5:
        errors.append("Inspection failure remarks (at least 5 characters) are required when rejecting a batch.")
    if len(remarks) > 1000:
        errors.append("Inspection remarks cannot exceed 1000 characters.")

    confirmed = str(form_data.get("qa_confirmed") or "").strip().lower()
    if confirmed not in ("1", "true", "yes", "on"):
        errors.append("Confirm the laboratory measurements and verdict before submitting.")

    prepared_cert = None
    if cert_file is not None and getattr(cert_file, "filename", ""):
        try:
            prepared_cert = sanitize_and_prepare_photo(cert_file, subdir="certificates", allow_pdf=True)
        except UploadValidationError as exc:
            errors.append(exc.message)
    elif overall_status == "passed":
        errors.append("Supporting laboratory Certificate of Analysis (PDF) or microscopy image (JPEG/PNG) is required for a PASSED verdict.")

    if errors:
        return None, errors, 400

    assert tested_at is not None and moisture_pct is not None and ash_pct is not None and heavy_metals_ppm is not None
    assert pesticide_pass is not None and microbial_pass is not None and visual_pass is not None

    written_path: str | None = None
    try:
        if prepared_cert is not None:
            write_prepared_photo(prepared_cert)
            written_path = prepared_cert.relative_path

        with db_transaction(dictionary=True) as (_, cursor):
            # 1. Revalidate active approved quality_inspector account
            cursor.execute(
                "SELECT user_id, role, is_active, approval_status, full_name FROM users WHERE user_id = %s",
                (inspector_id,),
            )
            insp = cursor.fetchone()
            if (
                not insp
                or insp["role"] != "quality_inspector"
                or not insp["is_active"]
                or insp["approval_status"] != "approved"
            ):
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Inspector account is inactive, unapproved, or lacks quality_inspector role."], 403

            # 2. Lock herb_batches FOR UPDATE in consistent order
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

            # 3. Verify qa_pending and positive usable stock
            if batch["batch_status"] != "qa_pending":
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Batch {batch['batch_code']} is in '{batch['batch_status']}' state; only processed 'qa_pending' batches can be inspected."
                ], 409

            if Decimal(str(batch["remaining_quantity"])) <= 0:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Batch has zero usable stock and cannot undergo QA inspection."], 409

            # 4. Block if unresolved custody transfer exists
            cursor.execute(
                """
                SELECT transfer_id FROM custody_transfers
                WHERE batch_id = %s
                  AND transfer_status IN ('initiated', 'in_transit', 'disputed')
                FOR UPDATE
                """,
                (batch_id,),
            )
            if cursor.fetchone() is not None:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Batch has an unresolved custody transfer and cannot be inspected yet."], 409

            # 5. Require completed processing record & verify tested_at >= processed_at
            cursor.execute(
                """
                SELECT processing_id, processed_at
                FROM processing_records
                WHERE batch_id = %s
                ORDER BY processed_at DESC, processing_id DESC
                LIMIT 1
                """,
                (batch_id,),
            )
            proc_row = cursor.fetchone()
            if not proc_row:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, ["Batch must complete botanical processing before laboratory QA inspection."], 409

            if tested_at < proc_row["processed_at"]:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Laboratory test time ({tested_at} UTC) cannot precede processing completion ({proc_row['processed_at']} UTC)."
                ], 400

            # 6. Prevent duplicate finalized QA reports on same batch
            cursor.execute(
                """
                SELECT report_id, overall_status
                FROM quality_reports
                WHERE batch_id = %s
                  AND overall_status IN ('passed', 'failed')
                FOR UPDATE
                """,
                (batch_id,),
            )
            existing_qa = cursor.fetchone()
            if existing_qa is not None:
                if written_path:
                    delete_photo_file(written_path)
                    written_path = None
                return None, [
                    f"Batch {batch['batch_code']} already has a finalized QA report (#{existing_qa['report_id']}, '{existing_qa['overall_status']}')."
                ], 409

            report_code = _generate_unique_report_code(cursor)
            event_uuid = str(uuid.uuid4())
            m_q = moisture_pct.quantize(Decimal("0.01"))
            a_q = ash_pct.quantize(Decimal("0.01"))
            hm_q = heavy_metals_ppm.quantize(Decimal("0.001"))
            fm_q = foreign_matter_pct.quantize(Decimal("0.01")) if foreign_matter_pct is not None else None
            cert_digest = prepared_cert.sha256_hex if prepared_cert is not None else None

            cursor.execute(
                """
                INSERT INTO quality_reports (
                    batch_id, event_uuid, inspector_id, report_code, laboratory_name,
                    specification_reference, acceptance_criteria,
                    moisture_pct, ash_content_pct, heavy_metals_ppm, foreign_matter_pct,
                    pesticide_residue_pass, microbial_pass, visual_adulteration_pass,
                    overall_status, certificate_path, certificate_sha256,
                    tested_at, remarks, record_hash, hash_schema_version
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, NULL, %s
                )
                """,
                (
                    batch_id,
                    event_uuid,
                    inspector_id,
                    report_code,
                    laboratory_name,
                    specification_reference,
                    acceptance_criteria,
                    m_q,
                    a_q,
                    hm_q,
                    fm_q,
                    1 if pesticide_pass else 0,
                    1 if microbial_pass else 0,
                    1 if visual_pass else 0,
                    overall_status,
                    written_path,
                    cert_digest,
                    tested_at,
                    remarks or None,
                    QUALITY_SCHEMA_VERSION_V1_1,
                ),
            )
            report_id = int(cursor.lastrowid)

            canonical_json, data_hash = hash_quality_event(
                event_uuid=event_uuid,
                batch_code=batch["batch_code"],
                report_id=report_id,
                report_code=report_code,
                inspector_id=inspector_id,
                laboratory_name=laboratory_name,
                tested_at=tested_at,
                moisture_pct=m_q,
                ash_content_pct=a_q,
                heavy_metals_ppm=hm_q,
                foreign_matter_pct=fm_q,
                pesticide_residue_pass=pesticide_pass,
                microbial_pass=microbial_pass,
                visual_adulteration_pass=visual_pass,
                overall_status=overall_status,
                remarks=remarks or None,
                certificate_sha256=cert_digest,
                specification_reference=specification_reference,
                acceptance_criteria=acceptance_criteria,
                schema_version=QUALITY_SCHEMA_VERSION_V1_1,
            )

            cursor.execute(
                "UPDATE quality_reports SET record_hash = %s WHERE report_id = %s",
                (data_hash, report_id),
            )

            new_batch_status = "qa_passed" if overall_status == "passed" else "qa_failed"
            # Preserve original_quantity, processed_quantity, remaining_quantity, and current_custodian_id
            cursor.execute(
                "UPDATE herb_batches SET batch_status = %s WHERE batch_id = %s",
                (new_batch_status, batch_id),
            )

            # Queue pending blockchain event (confirmed tx fields stay NULL until Days 15-16)
            cursor.execute(
                """
                INSERT INTO blockchain_transactions (
                    event_uuid, entity_type, entity_id, batch_code, event_type,
                    data_hash, tx_hash, tx_status
                )
                VALUES (%s, 'quality_report', %s, %s, %s, %s, NULL, 'pending')
                """,
                (
                    event_uuid,
                    report_id,
                    batch["batch_code"],
                    QUALITY_EVENT_TYPE,
                    data_hash,
                ),
            )

            audit_action = "QUALITY_REPORT_PASSED" if overall_status == "passed" else "QUALITY_REPORT_FAILED"
            _audit_cursor(
                cursor,
                actor_user_id=inspector_id,
                action=audit_action,
                entity_type="quality_report",
                entity_id=report_id,
                details={
                    "batch_id": batch_id,
                    "batch_code": batch["batch_code"],
                    "report_code": report_code,
                    "event_uuid": event_uuid,
                    "overall_status": overall_status,
                    "new_batch_status": new_batch_status,
                    "data_hash": data_hash,
                    "canonical_bytes": len(canonical_json.encode("utf-8")),
                },
            )

        return {
            "report_id": report_id,
            "report_code": report_code,
            "event_uuid": event_uuid,
            "batch_id": batch_id,
            "batch_code": batch["batch_code"],
            "overall_status": overall_status,
            "new_batch_status": new_batch_status,
            "data_hash": data_hash,
        }, [], 201
    except Exception:
        if written_path:
            delete_photo_file(written_path)
        raise


def list_quality_reports_for_viewer(
    viewer_user_id: int,
    viewer_role: str,
    *,
    status_filter: str = "all",
    search: str = "",
    page: int = 1,
    per_page: int = 15,
) -> dict[str, Any]:
    """List QA reports strictly scoped to issuing inspector (or read-only all for administrator)."""
    clauses: list[str] = []
    params: list[Any] = []

    if viewer_role != "administrator":
        clauses.append("qr.inspector_id = %s")
        params.append(viewer_user_id)

    clean_status = (status_filter or "all").strip().lower()
    if clean_status in ALLOWED_QA_VERDICTS:
        clauses.append("qr.overall_status = %s")
        params.append(clean_status)

    clean_search = (search or "").strip()
    if clean_search:
        esc = f"%{_escape_like(clean_search)}%"
        clauses.append(
            "(qr.report_code LIKE %s OR hb.batch_code LIKE %s OR h.herb_name LIKE %s OR COALESCE(qr.laboratory_name, '') LIKE %s)"
        )
        params.extend([esc, esc, esc, esc])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    per_page = max(1, min(int(per_page), 50))
    page = max(1, int(page))

    count_row = fetch_one(
        f"""
        SELECT COUNT(*) AS cnt
        FROM quality_reports qr
        JOIN herb_batches hb ON hb.batch_id = qr.batch_id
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
            qr.*,
            hb.batch_code,
            hb.batch_status,
            hb.remaining_quantity,
            hb.unit,
            h.herb_name,
            h.botanical_name,
            u_insp.full_name AS inspector_name,
            bt.tx_status AS blockchain_status
        FROM quality_reports qr
        JOIN herb_batches hb ON hb.batch_id = qr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_insp ON u_insp.user_id = qr.inspector_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'quality_report'
              AND bt.entity_id = qr.report_id
        {where_sql}
        ORDER BY qr.tested_at DESC, qr.report_id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params) + (per_page, offset),
    )

    return {
        "reports": rows,
        "total_items": total_items,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
    }


def get_quality_report_detail_for_viewer(
    report_id: int,
    viewer_user_id: int,
    viewer_role: str,
) -> tuple[dict[str, Any] | None, int]:
    """Fetch complete QA report, deterministic SHA-256 verification, and batch timeline with strict ACL."""
    rec = fetch_one(
        """
        SELECT
            qr.*,
            hb.batch_code,
            hb.batch_status,
            hb.original_quantity,
            hb.processed_quantity,
            hb.remaining_quantity,
            hb.unit,
            hb.created_at AS batch_created_at,
            h.herb_name,
            h.botanical_name,
            u_insp.full_name AS inspector_name,
            u_insp.organization_name AS inspector_org,
            u_cust.full_name AS current_custodian_name,
            cr.collection_type,
            cr.collection_region,
            bt.tx_record_id,
            bt.event_uuid AS bt_event_uuid,
            bt.data_hash AS bt_data_hash,
            bt.tx_hash,
            bt.block_number,
            bt.tx_status AS blockchain_status
        FROM quality_reports qr
        JOIN herb_batches hb ON hb.batch_id = qr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_insp ON u_insp.user_id = qr.inspector_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'quality_report'
              AND bt.entity_id = qr.report_id
        WHERE qr.report_id = %s
        """,
        (report_id,),
    )
    if rec is None:
        return None, 404

    if viewer_role != "administrator" and int(rec["inspector_id"]) != int(viewer_user_id):
        return None, 403

    hash_verified, recomputed_hash, canonical_json = verify_persisted_quality_hash(
        batch_code=rec["batch_code"],
        report_row=rec,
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

    return {
        "report": rec,
        "hash_verified": hash_verified,
        "recomputed_hash": recomputed_hash,
        "canonical_json": canonical_json,
        "timeline": timeline,
        "is_admin_readonly": viewer_role == "administrator",
        "cert_is_pdf": bool(rec.get("certificate_path") and str(rec["certificate_path"]).endswith(".pdf")),
    }, 200


def verify_batch_quality_clearance(cursor, batch_id: int) -> tuple[dict[str, Any] | None, str | None]:
    """Enforce complete Day 13 QA safeguard checks before custody transfer to manufacturer or manufacturing."""
    cursor.execute(
        """
        SELECT *
        FROM quality_reports
        WHERE batch_id = %s
        ORDER BY tested_at DESC, report_id DESC
        LIMIT 1
        FOR UPDATE
        """,
        (batch_id,),
    )
    qr = cursor.fetchone()
    if qr is None:
        return None, "Batch has not completed a laboratory quality inspection report."
    if qr["overall_status"] != "passed":
        return None, (
            f"Batch failed or has an unapproved quality verdict ({qr['report_code']}: '{qr['overall_status']}')."
        )
    if (
        qr.get("moisture_pct") is None
        or qr.get("ash_content_pct") is None
        or qr.get("heavy_metals_ppm") is None
        or not qr.get("laboratory_name")
    ):
        return None, f"Quality report {qr['report_code']} is missing required quantitative laboratory findings."
    if (
        not qr.get("pesticide_residue_pass")
        or not qr.get("microbial_pass")
        or not qr.get("visual_adulteration_pass")
    ):
        return None, f"Quality report {qr['report_code']} shows failed contamination/adulteration screening."
    if not qr.get("specification_reference") or not qr.get("acceptance_criteria"):
        return None, (
            f"Quality report {qr['report_code']} lacks documented quality specification and acceptance criteria."
        )
    if not qr.get("certificate_path") or not qr.get("certificate_sha256"):
        return None, (
            f"Quality report {qr['report_code']} lacks a verified supporting laboratory certificate digest."
        )
    if not qr.get("record_hash") or not qr.get("event_uuid"):
        return None, f"Quality report {qr['report_code']} lacks a canonical SHA-256 fingerprint."
    return qr, None
