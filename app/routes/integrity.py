"""Ownership-gated stakeholder data integrity verification routes (Day 17)."""

from __future__ import annotations

from flask import Blueprint, abort, g, render_template

from app.auth.decorators import login_required
from app.db import fetch_one
from app.services.integrity_service import (
    INTEGRITY_STATUS_META,
    verify_herb_batch_integrity,
    verify_operational_event_integrity,
    verify_product_integrity,
)

integrity_bp = Blueprint("integrity", __name__, url_prefix="/integrity")

_BACK_URL_BY_ROLE = {
    "administrator": "admin.integrity_overview",
    "farmer_collector": "farmer.batches_directory",
    "transporter": "custody.transfers_list",
    "processor": "processor.processing_history",
    "quality_inspector": "quality.reports_list",
    "manufacturer": "manufacturer.products_list",
}


def _stakeholder_has_batch_access(batch_id: int, user_id: int, role: str) -> bool:
    if role == "administrator":
        return True
    batch = fetch_one(
        "SELECT collector_id, current_custodian_id FROM herb_batches WHERE batch_id = %s",
        (batch_id,),
    )
    if not batch:
        return False
    if int(batch["collector_id"]) == user_id or int(batch["current_custodian_id"]) == user_id:
        return True
    if fetch_one(
        "SELECT transfer_id FROM custody_transfers WHERE batch_id = %s AND (from_user_id = %s OR to_user_id = %s) LIMIT 1",
        (batch_id, user_id, user_id),
    ):
        return True
    if fetch_one(
        "SELECT processing_id FROM processing_records WHERE batch_id = %s AND processor_id = %s LIMIT 1",
        (batch_id, user_id),
    ):
        return True
    if fetch_one(
        "SELECT report_id FROM quality_reports WHERE batch_id = %s AND inspector_id = %s LIMIT 1",
        (batch_id, user_id),
    ):
        return True
    return False


@integrity_bp.route("/events/<event_uuid>", methods=["GET"])
@login_required
def verify_event_view(event_uuid: str):
    """Allow historical event actor or read-only admin to verify a single operational anchor."""
    user_id = int(g.current_user["user_id"])
    role = g.current_user["role"]

    btx = fetch_one(
        "SELECT tx_record_id, entity_type, entity_id, signer_user_id FROM blockchain_transactions WHERE event_uuid = %s",
        (event_uuid.strip().lower(),),
    )
    if not btx:
        abort(404)

    allowed = (role == "administrator") or (int(btx.get("signer_user_id") or 0) == user_id)
    if not allowed:
        if btx["entity_type"] == "herb_batch":
            allowed = _stakeholder_has_batch_access(int(btx["entity_id"]), user_id, role)
        elif btx["entity_type"] == "custody_transfer":
            tr = fetch_one(
                "SELECT from_user_id, to_user_id FROM custody_transfers WHERE transfer_id = %s",
                (int(btx["entity_id"]),),
            )
            allowed = bool(tr and user_id in (int(tr["from_user_id"]), int(tr["to_user_id"])))
        elif btx["entity_type"] == "processing_record":
            pr = fetch_one("SELECT processor_id FROM processing_records WHERE processing_id = %s", (int(btx["entity_id"]),))
            allowed = bool(pr and int(pr["processor_id"]) == user_id)
        elif btx["entity_type"] == "quality_report":
            qa = fetch_one("SELECT inspector_id FROM quality_reports WHERE report_id = %s", (int(btx["entity_id"]),))
            allowed = bool(qa and int(qa["inspector_id"]) == user_id)
        elif btx["entity_type"] == "product":
            prod = fetch_one("SELECT manufacturer_id FROM products WHERE product_id = %s", (int(btx["entity_id"]),))
            allowed = bool(prod and int(prod["manufacturer_id"]) == user_id)

    if not allowed:
        abort(403)

    report = verify_operational_event_integrity(event_uuid)
    return render_template(
        "integrity/report.html",
        mode="event",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        back_endpoint=_BACK_URL_BY_ROLE.get(role, "dashboard.index"),
    )


@integrity_bp.route("/batches/<batch_code>", methods=["GET"])
@login_required
def verify_batch_view(batch_code: str):
    """Allow authorized participating stakeholder or admin to verify full herb batch integrity."""
    user_id = int(g.current_user["user_id"])
    role = g.current_user["role"]

    batch = fetch_one("SELECT batch_id, batch_code FROM herb_batches WHERE batch_code = %s", (batch_code.strip(),))
    if not batch:
        abort(404)
    if not _stakeholder_has_batch_access(int(batch["batch_id"]), user_id, role):
        abort(403)

    report = verify_herb_batch_integrity(batch["batch_code"])
    return render_template(
        "integrity/report.html",
        mode="batch",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        back_endpoint=_BACK_URL_BY_ROLE.get(role, "dashboard.index"),
    )


@integrity_bp.route("/transfers/<int:transfer_id>", methods=["GET"])
@login_required
def verify_transfer_view(transfer_id: int):
    """Verify specific custody transfer anchor strictly for involved sender, recipient, or admin."""
    user_id = int(g.current_user["user_id"])
    role = g.current_user["role"]
    tr = fetch_one(
        "SELECT transfer_id, from_user_id, to_user_id, event_uuid FROM custody_transfers WHERE transfer_id = %s",
        (transfer_id,),
    )
    if not tr:
        abort(404)
    if role != "administrator" and user_id not in (int(tr["from_user_id"]), int(tr["to_user_id"])):
        abort(403)
    if not tr.get("event_uuid"):
        abort(404)
    report = verify_operational_event_integrity(tr["event_uuid"])
    return render_template(
        "integrity/report.html",
        mode="event",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        back_endpoint=_BACK_URL_BY_ROLE.get(role, "dashboard.index"),
    )


@integrity_bp.route("/processing/<int:record_id>", methods=["GET"])
@login_required
def verify_processing_view(record_id: int):
    """Verify specific botanical processing record strictly for owner processor or admin."""
    user_id = int(g.current_user["user_id"])
    role = g.current_user["role"]
    pr = fetch_one(
        "SELECT processing_id, processor_id, event_uuid FROM processing_records WHERE processing_id = %s",
        (record_id,),
    )
    if not pr:
        abort(404)
    if role != "administrator" and int(pr["processor_id"]) != user_id:
        abort(403)
    if not pr.get("event_uuid"):
        abort(404)
    report = verify_operational_event_integrity(pr["event_uuid"])
    return render_template(
        "integrity/report.html",
        mode="event",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        back_endpoint=_BACK_URL_BY_ROLE.get(role, "dashboard.index"),
    )


@integrity_bp.route("/quality/<int:report_id>", methods=["GET"])
@login_required
def verify_quality_view(report_id: int):
    """Verify specific laboratory QA report strictly for responsible inspector or admin."""
    user_id = int(g.current_user["user_id"])
    role = g.current_user["role"]
    qa = fetch_one(
        "SELECT report_id, inspector_id, event_uuid FROM quality_reports WHERE report_id = %s",
        (report_id,),
    )
    if not qa:
        abort(404)
    if role != "administrator" and int(qa["inspector_id"]) != user_id:
        abort(403)
    if not qa.get("event_uuid"):
        abort(404)
    report = verify_operational_event_integrity(qa["event_uuid"])
    return render_template(
        "integrity/report.html",
        mode="event",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        back_endpoint=_BACK_URL_BY_ROLE.get(role, "dashboard.index"),
    )


@integrity_bp.route("/products/<product_code>", methods=["GET"])
@login_required
def verify_product_view(product_code: str):
    """Verify finished product + multi-ingredient lineage strictly for owner manufacturer or admin."""
    user_id = int(g.current_user["user_id"])
    role = g.current_user["role"]
    prod = fetch_one("SELECT product_id, product_code, manufacturer_id FROM products WHERE product_code = %s", (product_code.strip(),))
    if not prod:
        abort(404)
    if role != "administrator" and int(prod["manufacturer_id"]) != user_id:
        abort(403)
    report = verify_product_integrity(prod["product_code"])
    return render_template(
        "integrity/report.html",
        mode="product",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        back_endpoint=_BACK_URL_BY_ROLE.get(role, "dashboard.index"),
    )
