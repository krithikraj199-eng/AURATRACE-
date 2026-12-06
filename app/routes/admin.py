"""Administrator-only stakeholder management, approval queue, and audit log routes."""

from __future__ import annotations

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from app.auth.decorators import admin_required
from app.auth.validators import is_safe_redirect_url
from app.models.users import VALID_APPROVAL_STATUSES, VALID_ROLES
from app.routes.auth import ROLE_LABELS
from app.services.admin_service import (
    AdminActionError,
    approve_stakeholder,
    get_stakeholder_detail,
    list_admin_audit_logs,
    list_admin_users,
    list_pending_approvals,
    reactivate_stakeholder,
    reject_stakeholder,
    suspend_stakeholder,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _safe_int(value: str | None, default: int, *, minimum: int = 1) -> int:
    try:
        parsed = int(value or default)
        return max(minimum, parsed)
    except (TypeError, ValueError):
        return default


def _client_ip() -> str:
    return request.remote_addr or "127.0.0.1"


def _pending_badge_count() -> int:
    return list_pending_approvals(page=1, per_page=1)["total_items"]


def _redirect_after_action(target_user_id: int):
    next_url = request.form.get("next") or ""
    if is_safe_redirect_url(next_url, request.host_url):
        return redirect(next_url)
    return redirect(url_for("admin.user_detail", user_id=target_user_id))


def _render_action_error(target_user_id: int, err: AdminActionError):
    if err.status_code == 404:
        abort(404)
    if err.status_code == 403:
        abort(403)
    flash(err.message, "error")
    detail = get_stakeholder_detail(target_user_id)
    if not detail:
        abort(404)
    return (
        render_template(
            "admin/user_detail.html",
            target=detail,
            role_labels=ROLE_LABELS,
            pending_count=_pending_badge_count(),
            admin_section="users",
        ),
        err.status_code,
    )


@admin_bp.route("/users", methods=["GET"])
@admin_required
def users_list():
    """Searchable, filterable, sortable stakeholder directory."""
    search = (request.args.get("search") or "").strip()
    role = (request.args.get("role") or "").strip()
    approval_status = (request.args.get("approval_status") or "").strip()
    active_status = (request.args.get("active_status") or "").strip()
    sort_by = (request.args.get("sort_by") or "created_at").strip()
    sort_dir = (request.args.get("sort_dir") or "desc").strip().lower()
    page = _safe_int(request.args.get("page"), 1)

    result = list_admin_users(
        search=search,
        role=role,
        approval_status=approval_status,
        active_status=active_status,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=10,
    )

    return render_template(
        "admin/users.html",
        result=result,
        filters={
            "search": search,
            "role": role,
            "approval_status": approval_status,
            "active_status": active_status,
            "sort_by": sort_by,
            "sort_dir": sort_dir if sort_dir in ("asc", "desc") else "desc",
        },
        valid_roles=VALID_ROLES,
        valid_approval_statuses=VALID_APPROVAL_STATUSES,
        role_labels=ROLE_LABELS,
        pending_count=result["counts"]["pending_count"],
        admin_section="users",
    )


@admin_bp.route("/approvals", methods=["GET"])
@admin_required
def approvals_queue():
    """Focused queue of newly registered stakeholders awaiting review."""
    page = _safe_int(request.args.get("page"), 1)
    result = list_pending_approvals(page=page, per_page=10)
    return render_template(
        "admin/approvals.html",
        result=result,
        role_labels=ROLE_LABELS,
        pending_count=result["total_items"],
        admin_section="approvals",
    )


@admin_bp.route("/users/<int:user_id>", methods=["GET"])
@admin_required
def user_detail(user_id: int):
    """Display safe stakeholder account metadata, state controls, and audit trail."""
    detail = get_stakeholder_detail(user_id)
    if detail is None:
        abort(404)
    return render_template(
        "admin/user_detail.html",
        target=detail,
        role_labels=ROLE_LABELS,
        pending_count=_pending_badge_count(),
        admin_section="users",
    )


@admin_bp.route("/users/<int:user_id>/approve", methods=["POST"])
@admin_required
def approve_user(user_id: int):
    """Approve a pending (or reviewed rejected) stakeholder account."""
    remarks = request.form.get("remarks")
    try:
        outcome = approve_stakeholder(
            target_user_id=user_id,
            admin_user_id=g.current_user["user_id"],
            remarks=remarks,
            ip_address=_client_ip(),
        )
    except AdminActionError as err:
        return _render_action_error(user_id, err)

    flash(
        f"Approved account for {outcome['full_name']} (audit #{outcome['audit_id']}).",
        "success",
    )
    return _redirect_after_action(user_id)


@admin_bp.route("/users/<int:user_id>/reject", methods=["POST"])
@admin_required
def reject_user(user_id: int):
    """Reject a pending stakeholder registration with a required written reason."""
    reason = request.form.get("reason")
    try:
        outcome = reject_stakeholder(
            target_user_id=user_id,
            admin_user_id=g.current_user["user_id"],
            reason=reason,
            ip_address=_client_ip(),
        )
    except AdminActionError as err:
        return _render_action_error(user_id, err)

    flash(
        f"Rejected registration for {outcome['full_name']} (audit #{outcome['audit_id']}).",
        "warning",
    )
    return _redirect_after_action(user_id)


@admin_bp.route("/users/<int:user_id>/suspend", methods=["POST"])
@admin_required
def suspend_user(user_id: int):
    """Suspend an active, approved stakeholder account while preserving history."""
    reason = request.form.get("reason")
    try:
        outcome = suspend_stakeholder(
            target_user_id=user_id,
            admin_user_id=g.current_user["user_id"],
            reason=reason,
            ip_address=_client_ip(),
        )
    except AdminActionError as err:
        return _render_action_error(user_id, err)

    flash(
        f"Suspended account for {outcome['full_name']}. Active sessions will be blocked on next request (audit #{outcome['audit_id']}).",
        "warning",
    )
    return _redirect_after_action(user_id)


@admin_bp.route("/users/<int:user_id>/reactivate", methods=["POST"])
@admin_required
def reactivate_user(user_id: int):
    """Reactivate an approved but suspended stakeholder account."""
    remarks = request.form.get("remarks")
    try:
        outcome = reactivate_stakeholder(
            target_user_id=user_id,
            admin_user_id=g.current_user["user_id"],
            remarks=remarks,
            ip_address=_client_ip(),
        )
    except AdminActionError as err:
        return _render_action_error(user_id, err)

    flash(
        f"Reactivated account for {outcome['full_name']} (audit #{outcome['audit_id']}).",
        "success",
    )
    return _redirect_after_action(user_id)


@admin_bp.route("/audit-logs", methods=["GET"])
@admin_required
def audit_logs_list():
    """Paginated, filterable view of administrative and system audit log records."""
    action = (request.args.get("action") or "").strip()
    actor_raw = (request.args.get("actor_user_id") or "").strip()
    actor_user_id = _safe_int(actor_raw, 0, minimum=0) if actor_raw else None
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    page = _safe_int(request.args.get("page"), 1)

    result = list_admin_audit_logs(
        action=action,
        actor_user_id=actor_user_id,
        date_from=date_from,
        date_to=date_to,
        page=page,
        per_page=15,
    )

    return render_template(
        "admin/audit_logs.html",
        result=result,
        filters={
            "action": action,
            "actor_user_id": str(actor_user_id) if actor_user_id else "",
            "date_from": date_from,
            "date_to": date_to,
        },
        role_labels=ROLE_LABELS,
        pending_count=_pending_badge_count(),
        admin_section="audit_logs",
    )
