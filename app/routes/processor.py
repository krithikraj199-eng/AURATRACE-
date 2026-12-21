"""Processor received batches, whole-batch processing registration, history, and photo routes."""

from __future__ import annotations

import uuid

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from app.auth.decorators import role_required
from app.services.processing_service import (
    ALLOWED_PROCESS_TYPES,
    PROCESS_TYPE_LABELS,
    get_processing_detail_for_viewer,
    list_eligible_batches_for_processing,
    list_processing_records_for_viewer,
    list_received_batches_for_processor,
    record_botanical_processing,
)
from app.services.upload_security import resolve_safe_photo_path

processor_bp = Blueprint("processor", __name__, url_prefix="/processor")


def _safe_int(value: str | None, default: int, *, minimum: int = 1) -> int:
    try:
        return max(minimum, int(value or default))
    except (TypeError, ValueError):
        return default


def _issue_processing_token() -> str:
    tokens = list(session.get("processing_tokens") or [])
    new_token = uuid.uuid4().hex
    tokens.append(new_token)
    if len(tokens) > 8:
        tokens = tokens[-8:]
    session["processing_tokens"] = tokens
    return new_token


def _consume_processing_token(candidate: str | None) -> bool:
    clean = (candidate or "").strip()
    if not clean:
        return False
    tokens = list(session.get("processing_tokens") or [])
    if clean not in tokens:
        return False
    tokens.remove(clean)
    session["processing_tokens"] = tokens
    return True


def _dashboard_home_url() -> str:
    if g.current_user["role"] == "administrator":
        return url_for("dashboard.admin_home")
    return url_for("dashboard.processor_home")


@processor_bp.route("/batches", methods=["GET"])
@role_required("processor")
def received_batches():
    """Searchable, filterable, sortable directory of batches held by this processor."""
    search = (request.args.get("search") or "").strip()
    eligibility_filter = (request.args.get("eligibility") or "all").strip().lower()
    if eligibility_filter not in ("all", "eligible", "processed"):
        eligibility_filter = "all"
    sort_by = (request.args.get("sort_by") or "received_at").strip()
    sort_dir = (request.args.get("sort_dir") or "desc").strip().lower()
    page = _safe_int(request.args.get("page"), 1)

    listing = list_received_batches_for_processor(
        g.current_user["user_id"],
        search=search,
        eligibility_filter=eligibility_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=12,
    )
    return render_template(
        "processor/batches.html",
        listing=listing,
        search=search,
        eligibility_filter=eligibility_filter,
        sort_by=sort_by,
        sort_dir=sort_dir,
        processor_section="batches",
        dashboard_home_url=_dashboard_home_url(),
    )


@processor_bp.route("/processing", methods=["GET"])
@role_required("processor", "administrator")
def processing_history():
    """Directory of completed botanical processing operations (read-only for admin)."""
    process_type = (request.args.get("process_type") or "").strip().lower()
    search = (request.args.get("search") or "").strip()
    page = _safe_int(request.args.get("page"), 1)

    listing = list_processing_records_for_viewer(
        g.current_user["user_id"],
        g.current_user["role"],
        process_type=process_type,
        search=search,
        page=page,
        per_page=15,
    )
    return render_template(
        "processor/history.html",
        listing=listing,
        process_type=process_type,
        search=search,
        allowed_process_types=ALLOWED_PROCESS_TYPES,
        process_type_labels=PROCESS_TYPE_LABELS,
        processor_section="history",
        dashboard_home_url=_dashboard_home_url(),
    )


@processor_bp.route("/processing/new", methods=["GET", "POST"])
@role_required("processor")
def new_processing():
    """Record a whole-batch processing run, yield, optional moisture, and private photo."""
    user = g.current_user
    eligible_batches = list_eligible_batches_for_processing(user["user_id"])

    if request.method == "GET":
        pre_batch_id = (request.args.get("batch_id") or "").strip()
        pre_batch_code = (request.args.get("batch_code") or "").strip()
        if not pre_batch_id and pre_batch_code:
            for b in eligible_batches:
                if b["batch_code"].lower() == pre_batch_code.lower():
                    pre_batch_id = str(b["batch_id"])
                    break
        default_facility = (user.get("organization_name") or "").strip()
        return render_template(
            "processor/new_processing.html",
            eligible_batches=eligible_batches,
            allowed_process_types=ALLOWED_PROCESS_TYPES,
            process_type_labels=PROCESS_TYPE_LABELS,
            submission_token=_issue_processing_token(),
            form_data={
                "batch_id": pre_batch_id,
                "facility_location": default_facility,
            },
            processor_section="new",
            dashboard_home_url=_dashboard_home_url(),
        )

    if not _consume_processing_token(request.form.get("submission_token")):
        flash(
            "Duplicate or expired processing submission blocked. Please review and submit once.",
            "warning",
        )
        return (
            render_template(
                "processor/new_processing.html",
                eligible_batches=eligible_batches,
                allowed_process_types=ALLOWED_PROCESS_TYPES,
                process_type_labels=PROCESS_TYPE_LABELS,
                submission_token=_issue_processing_token(),
                form_data=request.form,
                processor_section="new",
                dashboard_home_url=_dashboard_home_url(),
            ),
            409,
        )

    outcome, errors, status_code = record_botanical_processing(
        user["user_id"],
        request.form,
        photo_file=request.files.get("processing_photo"),
    )
    if outcome is None:
        for err in errors:
            flash(err, "error")
        eligible_batches = list_eligible_batches_for_processing(user["user_id"])
        return (
            render_template(
                "processor/new_processing.html",
                eligible_batches=eligible_batches,
                allowed_process_types=ALLOWED_PROCESS_TYPES,
                process_type_labels=PROCESS_TYPE_LABELS,
                submission_token=_issue_processing_token(),
                form_data=request.form,
                processor_section="new",
                dashboard_home_url=_dashboard_home_url(),
            ),
            status_code,
        )

    flash(
        f"Processing #{outcome['processing_id']} recorded for batch {outcome['batch_code']} "
        f"(Yield: {outcome['yield_pct']}%, usable stock: {outcome['output_quantity']} {outcome['unit']}). "
        f"Batch queued for Quality Inspection.",
        "success",
    )
    return redirect(url_for("processor.processing_detail", record_id=outcome["processing_id"]))


@processor_bp.route("/processing/<int:record_id>", methods=["GET"])
@role_required("processor", "administrator")
def processing_detail(record_id: int):
    """Display full processing record, yield summary, SHA-256 fingerprint, and batch timeline."""
    detail, status_code = get_processing_detail_for_viewer(
        record_id,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    return render_template(
        "processor/detail.html",
        detail=detail,
        processor_section="history",
        dashboard_home_url=_dashboard_home_url(),
    )


@processor_bp.route("/processing/<int:record_id>/photo", methods=["GET"])
@role_required("processor", "administrator")
def processing_photo(record_id: int):
    """Serve private sanitized processing photograph strictly to authorized viewers."""
    detail, status_code = get_processing_detail_for_viewer(
        record_id,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    photo_rel = detail["record"].get("photo_path")
    target = resolve_safe_photo_path(photo_rel)
    if target is None or not target.exists():
        abort(404)

    resp = make_response(send_file(target, conditional=True, max_age=0))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
