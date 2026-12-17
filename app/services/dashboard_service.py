"""Read-only parameterized MySQL 8.4 dashboard queries for all six stakeholder roles."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.blockchain import check_blockchain_health
from app.db import check_db_health, fetch_all, fetch_one


def _fmt_decimal(val: Any) -> str:
    """Format Decimal/numeric totals cleanly to 2 or 3 decimal places without float drift."""
    if val is None:
        return "0.000"
    if isinstance(val, Decimal):
        return f"{val:.3f}"
    return f"{Decimal(str(val)):.3f}"


def get_farmer_dashboard_data(user_id: int) -> dict[str, Any]:
    """Fetch real collection, batch stock, and geo-tagging stats for a collector."""
    batch_stats = fetch_one(
        """
        SELECT
            COUNT(*) AS total_batches,
            COALESCE(SUM(CASE WHEN current_custodian_id = %s THEN 1 ELSE 0 END), 0) AS in_custody_count,
            COALESCE(SUM(original_quantity), 0) AS total_original_qty,
            COALESCE(SUM(remaining_quantity), 0) AS total_remaining_qty
        FROM herb_batches
        WHERE collector_id = %s
        """,
        (user_id, user_id),
    ) or {}

    unit_rows = fetch_all(
        """
        SELECT
            unit,
            COUNT(*) AS batch_count,
            COALESCE(SUM(original_quantity), 0) AS orig_qty,
            COALESCE(SUM(remaining_quantity), 0) AS rem_qty
        FROM herb_batches
        WHERE collector_id = %s
        GROUP BY unit
        ORDER BY FIELD(unit, 'kg', 'g', 'ton')
        """,
        (user_id,),
    )
    unit_summaries = [
        {
            "unit": r["unit"],
            "batch_count": int(r["batch_count"] or 0),
            "original": _fmt_decimal(r["orig_qty"]),
            "remaining": _fmt_decimal(r["rem_qty"]),
        }
        for r in unit_rows
    ]
    if unit_summaries:
        orig_summary = " | ".join(f"{u['original']} {u['unit']}" for u in unit_summaries)
        rem_summary = " | ".join(f"{u['remaining']} {u['unit']}" for u in unit_summaries)
    else:
        orig_summary = "0.000 kg"
        rem_summary = "0.000 kg"

    geo_stats = fetch_one(
        """
        SELECT
            COUNT(*) AS total_collections,
            COALESCE(SUM(CASE WHEN location_capture_method = 'gps' THEN 1 ELSE 0 END), 0) AS gps_count,
            COALESCE(SUM(CASE WHEN location_capture_method = 'manual' THEN 1 ELSE 0 END), 0) AS manual_count
        FROM collection_records
        WHERE collector_id = %s
        """,
        (user_id,),
    ) or {}

    recent_batches = fetch_all(
        """
        SELECT
            hb.batch_id,
            hb.batch_code,
            h.herb_name,
            h.botanical_name,
            hb.original_quantity,
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            hb.created_at,
            cr.collection_region,
            cr.location_capture_method,
            (
                SELECT bt.tx_status
                FROM blockchain_transactions bt
                WHERE bt.batch_code = hb.batch_code
                ORDER BY bt.tx_record_id DESC
                LIMIT 1
            ) AS blockchain_status,
            (
                SELECT bt.tx_hash
                FROM blockchain_transactions bt
                WHERE bt.batch_code = hb.batch_code AND bt.tx_hash IS NOT NULL
                ORDER BY bt.tx_record_id DESC
                LIMIT 1
            ) AS tx_hash,
            (
                SELECT bt.block_number
                FROM blockchain_transactions bt
                WHERE bt.batch_code = hb.batch_code AND bt.block_number IS NOT NULL
                ORDER BY bt.tx_record_id DESC
                LIMIT 1
            ) AS block_number
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        LEFT JOIN collection_records cr ON cr.batch_id = hb.batch_id
        WHERE hb.collector_id = %s
        ORDER BY hb.created_at DESC, hb.batch_id DESC
        LIMIT 8
        """,
        (user_id,),
    )

    recent_collections = fetch_all(
        """
        SELECT
            cr.collection_id,
            hb.batch_code,
            h.herb_name,
            cr.collection_date,
            cr.collection_region,
            cr.location_capture_method,
            cr.location_accuracy_m,
            cr.collection_type
        FROM collection_records cr
        JOIN herb_batches hb ON hb.batch_id = cr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE cr.collector_id = %s
        ORDER BY cr.collection_date DESC, cr.collection_id DESC
        LIMIT 5
        """,
        (user_id,),
    )

    transfer_stats = fetch_one(
        """
        SELECT
            COALESCE(SUM(CASE WHEN transfer_status IN ('initiated', 'in_transit') THEN 1 ELSE 0 END), 0) AS pending_transfers,
            COALESCE(SUM(CASE WHEN transfer_status = 'disputed' THEN 1 ELSE 0 END), 0) AS disputed_transfers,
            COALESCE(SUM(CASE WHEN transfer_status = 'received' THEN 1 ELSE 0 END), 0) AS completed_transfers
        FROM custody_transfers
        WHERE from_user_id = %s OR to_user_id = %s
        """,
        (user_id, user_id),
    ) or {}

    recent_transfers = fetch_all(
        """
        SELECT
            ct.transfer_id,
            ct.transfer_status,
            ct.transfer_stage,
            ct.transferred_quantity,
            ct.unit,
            ct.handover_region,
            ct.dispatch_time,
            hb.batch_code,
            h.herb_name,
            u_to.full_name AS to_name
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        WHERE ct.from_user_id = %s OR ct.to_user_id = %s
        ORDER BY ct.dispatch_time DESC, ct.transfer_id DESC
        LIMIT 5
        """,
        (user_id, user_id),
    )

    return {
        "kpis": {
            "total_batches": int(batch_stats.get("total_batches") or 0),
            "in_custody_count": int(batch_stats.get("in_custody_count") or 0),
            "total_original_qty": orig_summary,
            "total_remaining_qty": rem_summary,
            "total_collections": int(geo_stats.get("total_collections") or 0),
            "gps_count": int(geo_stats.get("gps_count") or 0),
            "manual_count": int(geo_stats.get("manual_count") or 0),
            "pending_transfers": int(transfer_stats.get("pending_transfers") or 0),
            "disputed_transfers": int(transfer_stats.get("disputed_transfers") or 0),
            "completed_transfers": int(transfer_stats.get("completed_transfers") or 0),
        },
        "unit_summaries": unit_summaries,
        "recent_batches": recent_batches,
        "recent_collections": recent_collections,
        "recent_transfers": recent_transfers,
    }


def get_transporter_dashboard_data(user_id: int) -> dict[str, Any]:
    """Fetch incoming transfers, custody batches, and handoff history for a transporter."""
    transfer_stats = fetch_one(
        """
        SELECT
            COALESCE(SUM(CASE WHEN to_user_id = %s AND transfer_status IN ('initiated', 'in_transit') THEN 1 ELSE 0 END), 0) AS active_incoming,
            COALESCE(SUM(CASE WHEN (from_user_id = %s OR to_user_id = %s) AND transfer_status = 'received' THEN 1 ELSE 0 END), 0) AS completed_handoffs,
            COALESCE(SUM(CASE WHEN (from_user_id = %s OR to_user_id = %s) AND transfer_status = 'disputed' THEN 1 ELSE 0 END), 0) AS disputed_count,
            COALESCE(SUM(CASE WHEN from_user_id = %s THEN 1 ELSE 0 END), 0) AS dispatched_count
        FROM custody_transfers
        WHERE from_user_id = %s OR to_user_id = %s
        """,
        (user_id, user_id, user_id, user_id, user_id, user_id, user_id, user_id),
    ) or {}

    custody_row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM herb_batches WHERE current_custodian_id = %s",
        (user_id,),
    ) or {}

    recent_transfers = fetch_all(
        """
        SELECT
            ct.transfer_id,
            ct.from_user_id,
            ct.to_user_id,
            hb.batch_code,
            h.herb_name,
            ct.transfer_stage,
            ct.transferred_quantity,
            ct.unit,
            ct.handover_region,
            ct.transfer_status,
            ct.transport_vehicle,
            ct.dispatch_time,
            ct.received_time,
            u_from.full_name AS from_name,
            u_to.full_name AS to_name,
            bt.tx_status AS blockchain_status,
            bt.tx_hash,
            bt.block_number
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'custody_transfer' AND bt.entity_id = ct.transfer_id
        WHERE ct.from_user_id = %s OR ct.to_user_id = %s
        ORDER BY ct.dispatch_time DESC, ct.transfer_id DESC
        LIMIT 8
        """,
        (user_id, user_id),
    )

    pending_incoming = fetch_all(
        """
        SELECT
            ct.transfer_id,
            hb.batch_code,
            h.herb_name,
            ct.transferred_quantity,
            ct.unit,
            ct.handover_region,
            ct.transport_vehicle,
            ct.dispatch_time,
            ct.transfer_status,
            u_from.full_name AS from_name
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        WHERE ct.to_user_id = %s
          AND ct.transfer_status IN ('initiated', 'in_transit')
        ORDER BY ct.dispatch_time DESC, ct.transfer_id DESC
        LIMIT 6
        """,
        (user_id,),
    )

    custody_batches = fetch_all(
        """
        SELECT
            hb.batch_id,
            hb.batch_code,
            h.herb_name,
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            EXISTS (
                SELECT 1 FROM custody_transfers ct2
                WHERE ct2.batch_id = hb.batch_id
                  AND ct2.transfer_status IN ('initiated', 'in_transit', 'disputed')
            ) AS has_open_transfer
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        WHERE hb.current_custodian_id = %s
        ORDER BY hb.updated_at DESC
        LIMIT 6
        """,
        (user_id,),
    )

    return {
        "kpis": {
            "active_incoming": int(transfer_stats.get("active_incoming") or 0),
            "custody_batches_count": int(custody_row.get("cnt") or 0),
            "completed_handoffs": int(transfer_stats.get("completed_handoffs") or 0),
            "disputed_count": int(transfer_stats.get("disputed_count") or 0),
        },
        "recent_transfers": recent_transfers,
        "pending_incoming": pending_incoming,
        "custody_batches": custody_batches,
    }


def get_processor_dashboard_data(user_id: int) -> dict[str, Any]:
    """Fetch processing yields, batches in custody, and logs for a processor."""
    proc_stats = fetch_one(
        """
        SELECT
            COUNT(*) AS total_runs,
            COALESCE(SUM(input_quantity), 0) AS total_input_qty,
            COALESCE(SUM(output_quantity), 0) AS total_output_qty,
            AVG(moisture_after_pct) AS avg_moisture
        FROM processing_records
        WHERE processor_id = %s
        """,
        (user_id,),
    ) or {}

    custody_row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM herb_batches WHERE current_custodian_id = %s",
        (user_id,),
    ) or {}

    recent_runs = fetch_all(
        """
        SELECT
            pr.processing_id,
            hb.batch_code,
            h.herb_name,
            pr.process_type,
            pr.input_quantity,
            pr.output_quantity,
            pr.weight_reduction,
            pr.yield_pct,
            pr.unit,
            pr.moisture_after_pct,
            pr.facility_location,
            pr.processed_at,
            bt.tx_status AS blockchain_status,
            bt.tx_hash,
            bt.block_number
        FROM processing_records pr
        JOIN herb_batches hb ON hb.batch_id = pr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'processing_record' AND bt.entity_id = pr.processing_id
        WHERE pr.processor_id = %s
        ORDER BY pr.processed_at DESC, pr.processing_id DESC
        LIMIT 8
        """,
        (user_id,),
    )

    unit_rows = fetch_all(
        """
        SELECT
            unit,
            COUNT(*) AS runs_count,
            COALESCE(SUM(input_quantity), 0) AS total_in,
            COALESCE(SUM(output_quantity), 0) AS total_out
        FROM processing_records
        WHERE processor_id = %s
        GROUP BY unit
        ORDER BY FIELD(unit, 'kg', 'g', 'ton')
        """,
        (user_id,),
    )
    unit_summaries = []
    for ur in unit_rows:
        t_in = Decimal(str(ur["total_in"] or 0))
        t_out = Decimal(str(ur["total_out"] or 0))
        t_red = t_in - t_out
        y_pct = ((t_out / t_in) * Decimal("100")).quantize(Decimal("0.01")) if t_in > 0 else Decimal("0.00")
        unit_summaries.append(
            {
                "unit": ur["unit"],
                "runs_count": int(ur["runs_count"] or 0),
                "input": _fmt_decimal(t_in),
                "output": _fmt_decimal(t_out),
                "reduction": _fmt_decimal(t_red),
                "yield_pct": f"{y_pct:.2f}%",
            }
        )

    if unit_summaries:
        input_summary = " | ".join(f"{u['input']} {u['unit']}" for u in unit_summaries)
        output_summary = " | ".join(f"{u['output']} {u['unit']}" for u in unit_summaries)
        reduction_summary = " | ".join(f"{u['reduction']} {u['unit']}" for u in unit_summaries)
        if len(unit_summaries) == 1:
            weighted_yield_display = unit_summaries[0]["yield_pct"]
        else:
            weighted_yield_display = " | ".join(f"{u['yield_pct']} ({u['unit']})" for u in unit_summaries)
    else:
        input_summary = "0.000 kg"
        output_summary = "0.000 kg"
        reduction_summary = "0.000 kg"
        weighted_yield_display = "N/A"

    elig_row = fetch_one(
        """
        SELECT COUNT(*) AS cnt
        FROM herb_batches hb
        WHERE hb.current_custodian_id = %s
          AND hb.batch_status = 'in_transit'
          AND hb.remaining_quantity > 0
          AND EXISTS (
              SELECT 1 FROM custody_transfers ct_ok
              WHERE ct_ok.batch_id = hb.batch_id
                AND ct_ok.to_user_id = %s
                AND ct_ok.transfer_status = 'received'
          )
          AND NOT EXISTS (
              SELECT 1 FROM custody_transfers ct_u
              WHERE ct_u.batch_id = hb.batch_id
                AND ct_u.transfer_status IN ('initiated', 'in_transit', 'disputed')
          )
          AND NOT EXISTS (
              SELECT 1 FROM processing_records pr_d
              WHERE pr_d.batch_id = hb.batch_id
          )
        """,
        (user_id, user_id),
    ) or {}

    qa_ready_row = fetch_one(
        """
        SELECT COUNT(*) AS cnt
        FROM herb_batches hb
        WHERE hb.current_custodian_id = %s
          AND hb.batch_status = 'qa_pending'
        """,
        (user_id,),
    ) or {}

    custody_batches = fetch_all(
        """
        SELECT
            hb.batch_id,
            hb.batch_code,
            h.herb_name,
            hb.original_quantity,
            hb.processed_quantity,
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            u_col.full_name AS collector_name,
            (
                SELECT pr2.processing_id
                FROM processing_records pr2
                WHERE pr2.batch_id = hb.batch_id
                ORDER BY pr2.processing_id DESC
                LIMIT 1
            ) AS processing_id,
            (
                hb.batch_status = 'in_transit'
                AND hb.remaining_quantity > 0
                AND EXISTS (
                    SELECT 1 FROM custody_transfers ct_ok
                    WHERE ct_ok.batch_id = hb.batch_id
                      AND ct_ok.to_user_id = %s
                      AND ct_ok.transfer_status = 'received'
                )
                AND NOT EXISTS (
                    SELECT 1 FROM custody_transfers ct_u
                    WHERE ct_u.batch_id = hb.batch_id
                      AND ct_u.transfer_status IN ('initiated', 'in_transit', 'disputed')
                )
                AND NOT EXISTS (
                    SELECT 1 FROM processing_records pr_d
                    WHERE pr_d.batch_id = hb.batch_id
                )
            ) AS is_eligible_for_processing
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_col ON u_col.user_id = hb.collector_id
        WHERE hb.current_custodian_id = %s
        ORDER BY hb.updated_at DESC
        LIMIT 6
        """,
        (user_id, user_id),
    )

    pending_incoming = fetch_all(
        """
        SELECT
            ct.transfer_id,
            hb.batch_code,
            h.herb_name,
            ct.transferred_quantity,
            ct.unit,
            ct.handover_region,
            ct.transport_vehicle,
            ct.dispatch_time,
            ct.transfer_status,
            u_from.full_name AS from_name
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        WHERE ct.to_user_id = %s
          AND ct.transfer_status IN ('initiated', 'in_transit')
        ORDER BY ct.dispatch_time DESC, ct.transfer_id DESC
        LIMIT 6
        """,
        (user_id,),
    )

    avg_m = proc_stats.get("avg_moisture")
    return {
        "kpis": {
            "custody_batches_count": int(custody_row.get("cnt") or 0),
            "pending_incoming_count": len(pending_incoming),
            "eligible_batches_count": int(elig_row.get("cnt") or 0),
            "qa_pending_count": int(qa_ready_row.get("cnt") or 0),
            "total_runs": int(proc_stats.get("total_runs") or 0),
            "total_input_qty": _fmt_decimal(proc_stats.get("total_input_qty")),
            "total_output_qty": _fmt_decimal(proc_stats.get("total_output_qty")),
            "input_summary": input_summary,
            "output_summary": output_summary,
            "reduction_summary": reduction_summary,
            "weighted_yield_display": weighted_yield_display,
            "avg_moisture": f"{Decimal(str(avg_m)):.2f}%" if avg_m is not None else "N/A",
        },
        "unit_summaries": unit_summaries,
        "pending_incoming": pending_incoming,
        "recent_runs": recent_runs,
        "custody_batches": custody_batches,
    }


def get_quality_dashboard_data(user_id: int) -> dict[str, Any]:
    """Fetch pending QA queue and lab inspection verdicts for a quality inspector."""
    qa_stats = fetch_one(
        """
        SELECT
            COUNT(*) AS total_reports,
            COALESCE(SUM(CASE WHEN overall_status = 'passed' THEN 1 ELSE 0 END), 0) AS passed_count,
            COALESCE(SUM(CASE WHEN overall_status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_count,
            COALESCE(SUM(CASE WHEN overall_status IN ('pending', 'conditional') THEN 1 ELSE 0 END), 0) AS review_count
        FROM quality_reports
        WHERE inspector_id = %s
        """,
        (user_id,),
    ) or {}

    pending_row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM herb_batches WHERE batch_status = 'qa_pending'"
    ) or {}

    pending_batches = fetch_all(
        """
        SELECT
            hb.batch_code,
            h.herb_name,
            h.botanical_name,
            hb.remaining_quantity,
            hb.unit,
            hb.updated_at,
            u_cust.full_name AS custodian_name,
            pr.processing_id,
            pr.process_type,
            pr.yield_pct
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        LEFT JOIN processing_records pr ON pr.batch_id = hb.batch_id
        WHERE hb.batch_status = 'qa_pending'
        ORDER BY hb.updated_at ASC
        LIMIT 8
        """,
    )

    recent_reports = fetch_all(
        """
        SELECT
            qr.report_id,
            qr.report_code,
            qr.laboratory_name,
            hb.batch_code,
            h.herb_name,
            qr.moisture_pct,
            qr.heavy_metals_ppm,
            qr.pesticide_residue_pass,
            qr.microbial_pass,
            qr.overall_status,
            qr.tested_at,
            bt.tx_status AS blockchain_status,
            bt.tx_hash,
            bt.block_number
        FROM quality_reports qr
        JOIN herb_batches hb ON hb.batch_id = qr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'quality_report' AND bt.entity_id = qr.report_id
        WHERE qr.inspector_id = %s
        ORDER BY qr.tested_at DESC, qr.report_id DESC
        LIMIT 8
        """,
        (user_id,),
    )

    return {
        "kpis": {
            "pending_qa_count": int(pending_row.get("cnt") or 0),
            "total_reports": int(qa_stats.get("total_reports") or 0),
            "passed_count": int(qa_stats.get("passed_count") or 0),
            "failed_count": int(qa_stats.get("failed_count") or 0),
        },
        "pending_batches": pending_batches,
        "recent_reports": recent_reports,
    }


def get_manufacturer_dashboard_data(user_id: int) -> dict[str, Any]:
    """Fetch approved herb stock, formulated products, and QR metrics for a manufacturer."""
    prod_stats = fetch_one(
        """
        SELECT
            COUNT(*) AS total_products,
            COALESCE(SUM(CASE WHEN product_status = 'released' THEN 1 ELSE 0 END), 0) AS released_count
        FROM products
        WHERE manufacturer_id = %s
        """,
        (user_id,),
    ) or {}

    qr_stats = fetch_one(
        """
        SELECT
            COUNT(CASE WHEN qr.is_active = 1 THEN 1 END) AS total_qrs,
            COALESCE(SUM(qr.scan_count), 0) AS total_scans
        FROM qr_codes qr
        JOIN products p ON p.product_id = qr.product_id
        WHERE p.manufacturer_id = %s
        """,
        (user_id,),
    ) or {}

    approved_row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM herb_batches WHERE batch_status = 'qa_passed' AND remaining_quantity > 0"
    ) or {}

    held_row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM herb_batches WHERE current_custodian_id = %s AND batch_status = 'qa_passed' AND remaining_quantity > 0",
        (user_id,),
    ) or {}

    held_units = fetch_all(
        """
        SELECT unit, COALESCE(SUM(remaining_quantity), 0) AS qty
        FROM herb_batches
        WHERE current_custodian_id = %s
          AND batch_status = 'qa_passed'
          AND remaining_quantity > 0
        GROUP BY unit
        ORDER BY FIELD(unit, 'kg', 'g', 'ton')
        """,
        (user_id,),
    )
    held_stock_summary = (
        " | ".join(f"{_fmt_decimal(r['qty'])} {r['unit']}" for r in held_units)
        if held_units
        else "0.000 kg"
    )

    alloc_units = fetch_all(
        """
        SELECT pi.unit, COALESCE(SUM(pi.quantity_used), 0) AS qty
        FROM product_ingredients pi
        JOIN products p ON p.product_id = pi.product_id
        WHERE p.manufacturer_id = %s
        GROUP BY pi.unit
        ORDER BY FIELD(pi.unit, 'kg', 'g', 'ton')
        """,
        (user_id,),
    )
    allocated_summary = (
        " | ".join(f"{_fmt_decimal(r['qty'])} {r['unit']}" for r in alloc_units)
        if alloc_units
        else "0.000 kg"
    )

    pending_btx_row = fetch_one(
        """
        SELECT COUNT(*) AS cnt
        FROM blockchain_transactions bt
        JOIN products p ON p.product_id = bt.entity_id
        WHERE bt.entity_type = 'product'
          AND bt.tx_status = 'pending'
          AND p.manufacturer_id = %s
        """,
        (user_id,),
    ) or {}

    pending_incoming = fetch_all(
        """
        SELECT
            ct.transfer_id,
            hb.batch_code,
            h.herb_name,
            ct.transferred_quantity,
            ct.unit,
            ct.handover_region,
            ct.dispatch_time,
            ct.transfer_status,
            u_from.full_name AS from_name
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        WHERE ct.to_user_id = %s
          AND ct.transfer_status IN ('initiated', 'in_transit')
        ORDER BY ct.dispatch_time DESC, ct.transfer_id DESC
        LIMIT 6
        """,
        (user_id,),
    )

    approved_batches = fetch_all(
        """
        SELECT
            hb.batch_id,
            hb.batch_code,
            hb.current_custodian_id,
            u_cust.full_name AS custodian_name,
            h.herb_name,
            h.botanical_name,
            hb.processed_quantity,
            hb.remaining_quantity,
            hb.unit,
            (
                SELECT qr.report_id
                FROM quality_reports qr
                WHERE qr.batch_id = hb.batch_id AND qr.overall_status = 'passed'
                ORDER BY qr.tested_at DESC, qr.report_id DESC
                LIMIT 1
            ) AS qa_report_id,
            (
                SELECT qr.report_code
                FROM quality_reports qr
                WHERE qr.batch_id = hb.batch_id AND qr.overall_status = 'passed'
                ORDER BY qr.tested_at DESC, qr.report_id DESC
                LIMIT 1
            ) AS qa_report_code,
            (
                SELECT qr.laboratory_name
                FROM quality_reports qr
                WHERE qr.batch_id = hb.batch_id AND qr.overall_status = 'passed'
                ORDER BY qr.tested_at DESC, qr.report_id DESC
                LIMIT 1
            ) AS qa_laboratory_name
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_cust ON u_cust.user_id = hb.current_custodian_id
        WHERE hb.batch_status = 'qa_passed' AND hb.remaining_quantity > 0
        ORDER BY (hb.current_custodian_id = %s) DESC, hb.updated_at DESC
        LIMIT 8
        """,
        (user_id,),
    )

    recent_products = fetch_all(
        """
        SELECT
            p.product_id,
            p.product_code,
            p.product_name,
            p.formulation_type,
            p.batch_size,
            p.batch_unit,
            p.output_quantity,
            p.output_unit,
            p.manufacture_date,
            p.manufactured_at,
            p.expiry_date,
            p.product_status,
            (SELECT COUNT(*) FROM product_ingredients pi WHERE pi.product_id = p.product_id) AS ingredient_count,
            (SELECT qr.qr_token FROM qr_codes qr WHERE qr.product_id = p.product_id AND qr.is_active = 1 ORDER BY qr.qr_id DESC LIMIT 1) AS qr_token,
            bt.tx_status AS blockchain_status,
            bt.tx_hash,
            bt.block_number
        FROM products p
        LEFT JOIN blockchain_transactions bt
               ON bt.entity_type = 'product' AND bt.entity_id = p.product_id
        WHERE p.manufacturer_id = %s
        ORDER BY COALESCE(p.manufactured_at, p.created_at) DESC, p.product_id DESC
        LIMIT 8
        """,
        (user_id,),
    )

    return {
        "kpis": {
            "approved_stock_count": int(approved_row.get("cnt") or 0),
            "held_stock_count": int(held_row.get("cnt") or 0),
            "held_stock_summary": held_stock_summary,
            "allocated_summary": allocated_summary,
            "pending_incoming_count": len(pending_incoming),
            "pending_product_btx": int(pending_btx_row.get("cnt") or 0),
            "total_products": int(prod_stats.get("total_products") or 0),
            "released_count": int(prod_stats.get("released_count") or 0),
            "total_qrs": int(qr_stats.get("total_qrs") or 0),
            "total_scans": int(qr_stats.get("total_scans") or 0),
        },
        "pending_incoming": pending_incoming,
        "approved_batches": approved_batches,
        "recent_products": recent_products,
    }


def get_admin_dashboard_data() -> dict[str, Any]:
    """Fetch platform-wide user, supply-chain, blockchain, and audit summaries (read-only)."""
    user_stats = fetch_one(
        """
        SELECT
            COUNT(*) AS total_users,
            COALESCE(SUM(CASE WHEN approval_status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_users,
            COALESCE(SUM(CASE WHEN approval_status = 'approved' AND is_active = 1 THEN 1 ELSE 0 END), 0) AS active_approved_users,
            COALESCE(SUM(CASE WHEN is_active = 0 OR approval_status = 'rejected' THEN 1 ELSE 0 END), 0) AS inactive_or_rejected
        FROM users
        """
    ) or {}

    supply_stats = fetch_one(
        """
        SELECT
            (SELECT COUNT(*) FROM herbs) AS total_herbs,
            (SELECT COUNT(*) FROM herb_batches) AS total_batches,
            (SELECT COUNT(*) FROM products) AS total_products,
            (SELECT COUNT(*) FROM qr_codes) AS total_qrs
        """
    ) or {}

    chain_tx_stats = fetch_one(
        """
        SELECT
            COALESCE(SUM(CASE WHEN tx_status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_txs,
            COALESCE(SUM(CASE WHEN tx_status = 'confirmed' THEN 1 ELSE 0 END), 0) AS confirmed_txs,
            COALESCE(SUM(CASE WHEN tx_status = 'failed' THEN 1 ELSE 0 END), 0) AS failed_txs
        FROM blockchain_transactions
        """
    ) or {}

    pending_users_list = fetch_all(
        """
        SELECT user_id, full_name, role, organization_name, approval_status, created_at
        FROM users
        WHERE approval_status = 'pending'
        ORDER BY created_at DESC
        LIMIT 8
        """
    )

    recent_audits = fetch_all(
        """
        SELECT
            al.audit_id,
            al.action,
            al.entity_type,
            al.entity_id,
            al.created_at,
            u.full_name AS actor_name,
            u.role AS actor_role
        FROM audit_logs al
        LEFT JOIN users u ON u.user_id = al.actor_user_id
        ORDER BY al.created_at DESC, al.audit_id DESC
        LIMIT 8
        """
    )

    recent_btx = fetch_all(
        """
        SELECT event_uuid, entity_type, batch_code, event_type, tx_status, tx_hash, block_number, created_at
        FROM blockchain_transactions
        ORDER BY created_at DESC, tx_record_id DESC
        LIMIT 6
        """
    )

    recent_batches = fetch_all(
        """
        SELECT
            hb.batch_code,
            h.herb_name,
            u.full_name AS collector_name,
            hb.original_quantity,
            hb.remaining_quantity,
            hb.unit,
            hb.batch_status,
            hb.created_at
        FROM herb_batches hb
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u ON u.user_id = hb.collector_id
        ORDER BY hb.created_at DESC, hb.batch_id DESC
        LIMIT 6
        """
    )

    custody_summary = fetch_one(
        """
        SELECT
            COUNT(*) AS total_transfers,
            COALESCE(SUM(CASE WHEN transfer_status IN ('initiated', 'in_transit') THEN 1 ELSE 0 END), 0) AS initiated_count,
            COALESCE(SUM(CASE WHEN transfer_status = 'received' THEN 1 ELSE 0 END), 0) AS received_count,
            COALESCE(SUM(CASE WHEN transfer_status = 'disputed' THEN 1 ELSE 0 END), 0) AS disputed_count,
            COALESCE(SUM(CASE WHEN transfer_status = 'cancelled' THEN 1 ELSE 0 END), 0) AS cancelled_count
        FROM custody_transfers
        """
    ) or {}

    recent_transfers = fetch_all(
        """
        SELECT
            ct.transfer_id,
            ct.transfer_stage,
            ct.transfer_status,
            ct.transferred_quantity,
            ct.unit,
            ct.dispatch_time,
            hb.batch_code,
            h.herb_name,
            u_from.full_name AS from_name,
            u_to.full_name AS to_name
        FROM custody_transfers ct
        JOIN herb_batches hb ON hb.batch_id = ct.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_from ON u_from.user_id = ct.from_user_id
        JOIN users u_to ON u_to.user_id = ct.to_user_id
        ORDER BY ct.dispatch_time DESC, ct.transfer_id DESC
        LIMIT 6
        """
    )

    proc_summary = fetch_one(
        """
        SELECT
            (SELECT COUNT(*) FROM processing_records) AS total_processing,
            (SELECT COUNT(DISTINCT batch_id) FROM processing_records) AS processed_batches_count,
            (SELECT COUNT(*) FROM herb_batches WHERE batch_status = 'qa_pending') AS qa_pending_count
        """
    ) or {}

    proc_stock_units = fetch_all(
        """
        SELECT unit, COALESCE(SUM(remaining_quantity), 0) AS qty
        FROM herb_batches
        WHERE processed_quantity > 0
          AND remaining_quantity > 0
        GROUP BY unit
        ORDER BY FIELD(unit, 'kg', 'g', 'ton')
        """
    )
    processed_stock_summary = (
        " | ".join(f"{_fmt_decimal(r['qty'])} {r['unit']}" for r in proc_stock_units)
        if proc_stock_units
        else "0.000 kg"
    )

    recent_processing = fetch_all(
        """
        SELECT
            pr.processing_id,
            pr.process_type,
            pr.input_quantity,
            pr.output_quantity,
            pr.yield_pct,
            pr.unit,
            pr.processed_at,
            hb.batch_code,
            h.herb_name,
            u_p.full_name AS processor_name
        FROM processing_records pr
        JOIN herb_batches hb ON hb.batch_id = pr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_p ON u_p.user_id = pr.processor_id
        ORDER BY pr.processed_at DESC, pr.processing_id DESC
        LIMIT 6
        """
    )

    qa_summary = fetch_one(
        """
        SELECT
            COUNT(*) AS total_qa_reports,
            COALESCE(SUM(CASE WHEN overall_status = 'passed' THEN 1 ELSE 0 END), 0) AS qa_passed_count,
            COALESCE(SUM(CASE WHEN overall_status = 'failed' THEN 1 ELSE 0 END), 0) AS qa_failed_count
        FROM quality_reports
        """
    ) or {}

    qa_passed_stock_units = fetch_all(
        """
        SELECT unit, COALESCE(SUM(remaining_quantity), 0) AS qty
        FROM herb_batches
        WHERE batch_status = 'qa_passed'
          AND remaining_quantity > 0
        GROUP BY unit
        ORDER BY FIELD(unit, 'kg', 'g', 'ton')
        """
    )
    qa_passed_stock_summary = (
        " | ".join(f"{_fmt_decimal(r['qty'])} {r['unit']}" for r in qa_passed_stock_units)
        if qa_passed_stock_units
        else "0.000 kg"
    )

    recent_qa_reports = fetch_all(
        """
        SELECT
            qr.report_id,
            qr.report_code,
            qr.overall_status,
            qr.laboratory_name,
            qr.tested_at,
            hb.batch_code,
            h.herb_name,
            u_qa.full_name AS inspector_name
        FROM quality_reports qr
        JOIN herb_batches hb ON hb.batch_id = qr.batch_id
        JOIN herbs h ON h.herb_id = hb.herb_id
        JOIN users u_qa ON u_qa.user_id = qr.inspector_id
        ORDER BY qr.tested_at DESC, qr.report_id DESC
        LIMIT 6
        """
    )

    mfg_summary = fetch_one(
        """
        SELECT
            (SELECT COUNT(*) FROM product_ingredients) AS total_ingredient_allocations,
            (SELECT COUNT(*) FROM herb_batches hb JOIN users u ON u.user_id = hb.current_custodian_id
             WHERE u.role = 'manufacturer' AND hb.batch_status = 'qa_passed' AND hb.remaining_quantity > 0) AS held_mfg_batches_count,
            (SELECT COUNT(*) FROM herb_batches WHERE batch_status = 'manufactured') AS exhausted_batches_count,
            (SELECT COUNT(*) FROM blockchain_transactions WHERE entity_type = 'product' AND tx_status = 'pending') AS pending_product_btx
        """
    ) or {}

    mfg_stock_units = fetch_all(
        """
        SELECT hb.unit, COALESCE(SUM(hb.remaining_quantity), 0) AS qty
        FROM herb_batches hb
        JOIN users u ON u.user_id = hb.current_custodian_id
        WHERE u.role = 'manufacturer'
          AND hb.batch_status = 'qa_passed'
          AND hb.remaining_quantity > 0
        GROUP BY hb.unit
        ORDER BY FIELD(hb.unit, 'kg', 'g', 'ton')
        """
    )
    held_mfg_stock_summary = (
        " | ".join(f"{_fmt_decimal(r['qty'])} {r['unit']}" for r in mfg_stock_units)
        if mfg_stock_units
        else "0.000 kg"
    )

    recent_products = fetch_all(
        """
        SELECT
            p.product_id,
            p.product_code,
            p.product_name,
            p.formulation_type,
            p.batch_size,
            p.batch_unit,
            p.output_quantity,
            p.output_unit,
            p.manufactured_at,
            p.manufacture_date,
            u_m.full_name AS manufacturer_name,
            (SELECT COUNT(*) FROM product_ingredients pi WHERE pi.product_id = p.product_id) AS ingredient_count
        FROM products p
        JOIN users u_m ON u_m.user_id = p.manufacturer_id
        ORDER BY COALESCE(p.manufactured_at, p.created_at) DESC, p.product_id DESC
        LIMIT 6
        """
    )

    return {
        "kpis": {
            "total_users": int(user_stats.get("total_users") or 0),
            "pending_users": int(user_stats.get("pending_users") or 0),
            "active_approved_users": int(user_stats.get("active_approved_users") or 0),
            "inactive_or_rejected": int(user_stats.get("inactive_or_rejected") or 0),
            "total_herbs": int(supply_stats.get("total_herbs") or 0),
            "total_batches": int(supply_stats.get("total_batches") or 0),
            "total_products": int(supply_stats.get("total_products") or 0),
            "total_qrs": int(supply_stats.get("total_qrs") or 0),
            "pending_txs": int(chain_tx_stats.get("pending_txs") or 0),
            "confirmed_txs": int(chain_tx_stats.get("confirmed_txs") or 0),
            "failed_txs": int(chain_tx_stats.get("failed_txs") or 0),
            "total_transfers": int(custody_summary.get("total_transfers") or 0),
            "initiated_transfers": int(custody_summary.get("initiated_count") or 0),
            "received_transfers": int(custody_summary.get("received_count") or 0),
            "disputed_transfers": int(custody_summary.get("disputed_count") or 0),
            "cancelled_transfers": int(custody_summary.get("cancelled_count") or 0),
            "total_processing": int(proc_summary.get("total_processing") or 0),
            "processed_batches_count": int(proc_summary.get("processed_batches_count") or 0),
            "qa_pending_count": int(proc_summary.get("qa_pending_count") or 0),
            "processed_stock_summary": processed_stock_summary,
            "total_qa_reports": int(qa_summary.get("total_qa_reports") or 0),
            "qa_passed_count": int(qa_summary.get("qa_passed_count") or 0),
            "qa_failed_count": int(qa_summary.get("qa_failed_count") or 0),
            "qa_passed_stock_summary": qa_passed_stock_summary,
            "total_ingredient_allocations": int(mfg_summary.get("total_ingredient_allocations") or 0),
            "held_mfg_batches_count": int(mfg_summary.get("held_mfg_batches_count") or 0),
            "exhausted_batches_count": int(mfg_summary.get("exhausted_batches_count") or 0),
            "pending_product_btx": int(mfg_summary.get("pending_product_btx") or 0),
            "held_mfg_stock_summary": held_mfg_stock_summary,
        },
        "pending_users_list": pending_users_list,
        "recent_audits": recent_audits,
        "recent_btx": recent_btx,
        "recent_batches": recent_batches,
        "recent_transfers": recent_transfers,
        "recent_processing": recent_processing,
        "recent_qa_reports": recent_qa_reports,
        "recent_products": recent_products,
        "db_health": check_db_health(),
        "chain_health": check_blockchain_health(),
    }
