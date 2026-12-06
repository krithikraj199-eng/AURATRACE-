"""Quality Inspector QA queue, laboratory inspection submission, report history, and certificate routes."""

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
from app.services.quality_service import (
    ALLOWED_QA_FILTER_STATUSES,
    get_quality_report_detail_for_viewer,
    list_eligible_batches_for_qa,
    list_qa_pending_queue,
    list_quality_reports_for_viewer,
    record_quality_inspection,
)
from app.services.upload_security import resolve_safe_photo_path

quality_bp = Blueprint("quality", __name__, url_prefix="/quality")


def _safe_int(value: str | None, default: int, *, minimum: int = 1) -> int:
    try:
        return max(minimum, int(value or default))
    except (TypeError, ValueError):
        return default


def _issue_quality_token() -> str:
    tokens = list(session.get("quality_tokens") or [])
    new_token = uuid.uuid4().hex
    tokens.append(new_token)
    if len(tokens) > 8:
        tokens = tokens[-8:]
    session["quality_tokens"] = tokens
    return new_token


def _consume_quality_token(candidate: str | None) -> bool:
    clean = (candidate or "").strip()
    if not clean:
        return False
    tokens = list(session.get("quality_tokens") or [])
    if clean not in tokens:
        return False
    tokens.remove(clean)
    session["quality_tokens"] = tokens
    return True


def _dashboard_home_url() -> str:
    if g.current_user["role"] == "administrator":
        return url_for("dashboard.admin_home")
    return url_for("dashboard.quality_home")


@quality_bp.route("/queue", methods=["GET"])
@role_required("quality_inspector")
def qa_queue():
    """Searchable, sortable queue of processed batches awaiting laboratory inspection."""
    search = (request.args.get("search") or "").strip()
    sort_by = (request.args.get("sort_by") or "updated_at").strip()
    sort_dir = (request.args.get("sort_dir") or "asc").strip().lower()
    page = _safe_int(request.args.get("page"), 1)

    listing = list_qa_pending_queue(
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=12,
    )
    return render_template(
        "quality/queue.html",
        listing=listing,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        quality_section="queue",
        dashboard_home_url=_dashboard_home_url(),
    )


@quality_bp.route("/reports", methods=["GET"])
@role_required("quality_inspector", "administrator")
def reports_list():
    """List finalized laboratory quality inspection reports (read-only for admin)."""
    status_filter = (request.args.get("status") or "all").strip().lower()
    if status_filter not in ALLOWED_QA_FILTER_STATUSES:
        status_filter = "all"
    search = (request.args.get("search") or "").strip()
    page = _safe_int(request.args.get("page"), 1)

    listing = list_quality_reports_for_viewer(
        g.current_user["user_id"],
        g.current_user["role"],
        status_filter=status_filter,
        search=search,
        page=page,
        per_page=15,
    )
    return render_template(
        "quality/reports.html",
        listing=listing,
        status_filter=status_filter,
        search=search,
        quality_section="reports",
        dashboard_home_url=_dashboard_home_url(),
    )


@quality_bp.route("/reports/new", methods=["GET", "POST"])
@role_required("quality_inspector")
def new_report():
    """Submit laboratory moisture, ash, heavy metals, contamination screening, and pass/fail verdict."""
    user = g.current_user
    eligible_batches = list_eligible_batches_for_qa()

    if request.method == "GET":
        pre_batch_id = (request.args.get("batch_id") or "").strip()
        pre_batch_code = (request.args.get("batch_code") or "").strip()
        if not pre_batch_id and pre_batch_code:
            for b in eligible_batches:
                if b["batch_code"].lower() == pre_batch_code.lower():
                    pre_batch_id = str(b["batch_id"])
                    break
        default_lab = (user.get("organization_name") or "").strip()
        return render_template(
            "quality/new_report.html",
            eligible_batches=eligible_batches,
            submission_token=_issue_quality_token(),
            form_data={
                "batch_id": pre_batch_id,
                "laboratory_name": default_lab,
            },
            quality_section="new",
            dashboard_home_url=_dashboard_home_url(),
        )

    if not _consume_quality_token(request.form.get("submission_token")):
        flash(
            "Duplicate or expired quality report submission blocked. Please review and submit once.",
            "warning",
        )
        return (
            render_template(
                "quality/new_report.html",
                eligible_batches=eligible_batches,
                submission_token=_issue_quality_token(),
                form_data=request.form,
                quality_section="new",
                dashboard_home_url=_dashboard_home_url(),
            ),
            409,
        )

    outcome, errors, status_code = record_quality_inspection(
        user["user_id"],
        request.form,
        cert_file=request.files.get("certificate_file"),
    )
    if outcome is None:
        for err in errors:
            flash(err, "error")
        eligible_batches = list_eligible_batches_for_qa()
        return (
            render_template(
                "quality/new_report.html",
                eligible_batches=eligible_batches,
                submission_token=_issue_quality_token(),
                form_data=request.form,
                quality_section="new",
                dashboard_home_url=_dashboard_home_url(),
            ),
            status_code,
        )

    verdict_word = "PASSED" if outcome["overall_status"] == "passed" else "FAILED"
    flash(
        f"Quality Report {outcome['report_code']} ({verdict_word}) recorded for batch {outcome['batch_code']}. "
        f"Lifecycle status updated to '{outcome['new_batch_status']}'.",
        "success" if outcome["overall_status"] == "passed" else "warning",
    )
    return redirect(url_for("quality.report_detail", report_id=outcome["report_id"]))


@quality_bp.route("/reports/<int:report_id>", methods=["GET"])
@role_required("quality_inspector", "administrator")
def report_detail(report_id: int):
    """Display immutable QA report, contamination checks, SHA-256 fingerprint, and timeline."""
    detail, status_code = get_quality_report_detail_for_viewer(
        report_id,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    return render_template(
        "quality/detail.html",
        detail=detail,
        quality_section="reports",
        dashboard_home_url=_dashboard_home_url(),
    )


@quality_bp.route("/reports/<int:report_id>/certificate", methods=["GET"])
@role_required("quality_inspector", "administrator")
def report_certificate(report_id: int):
    """Serve private QA certificate image or PDF strictly to authorized inspector or admin."""
    detail, status_code = get_quality_report_detail_for_viewer(
        report_id,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    cert_rel = detail["report"].get("certificate_path")
    target = resolve_safe_photo_path(cert_rel)
    if target is None or not target.exists():
        abort(404)

    if target.suffix.lower() == ".pdf":
        resp = make_response(
            send_file(
                target,
                mimetype="application/pdf",
                as_attachment=True,
                download_name=f"qa-certificate-{report_id}.pdf",
                conditional=True,
                max_age=0,
            )
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return resp

    resp = make_response(send_file(target, conditional=True, max_age=0))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
