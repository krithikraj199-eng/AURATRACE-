"""Administrator-only stakeholder management, approval queue, and audit log routes."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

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
from app.services.blockchain_service import (
    EVENT_FUNCTION_MAP,
    VALID_TX_STATUSES,
    BlockchainIntegrationError,
    get_blockchain_event_detail,
    get_blockchain_overview,
    list_blockchain_events,
    prepare_blockchain_event_tx,
    reconcile_blockchain_event,
    record_client_tx_error,
    scan_confirmed_transactions_against_chain,
    submit_or_confirm_blockchain_event,
)
from app.services.integrity_service import (
    INTEGRITY_STATUS_META,
    get_integrity_centre_overview,
    run_admin_integrity_scan,
    verify_herb_batch_integrity,
    verify_operational_event_integrity,
    verify_product_integrity,
)
from app.services.tamper_demo_service import (
    TamperDemoGuardError,
    run_synthetic_tamper_showcase,
)
from app.services.qr_service import list_qrs_for_admin
from app.db import db_transaction
from app.services.wallet_service import (
    WALLET_STATE_LABELS,
    WalletGovernanceError,
    list_wallet_governance_users,
    prepare_role_governance_tx,
    submit_or_confirm_governance_tx,
    sync_user_onchain_role,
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


def _wants_json() -> bool:
    if request.is_json:
        return True
    accept = request.headers.get("Accept", "")
    return "application/json" in accept and "text/html" not in accept


@admin_bp.route("/blockchain", methods=["GET"])
@admin_required
def blockchain_overview():
    """Administrator Web3 deployment verification, node health, and event pipeline overview."""
    overview = get_blockchain_overview()
    wallet_data = list_wallet_governance_users(page=1, per_page=5)
    return render_template(
        "admin/blockchain_overview.html",
        overview=overview,
        wallet_summary=wallet_data["summary"],
        pending_count=_pending_badge_count(),
        admin_section="blockchain_overview",
    )


@admin_bp.route("/blockchain/wallets", methods=["GET"])
@admin_required
def blockchain_wallets():
    """Manage stakeholder wallet verification state and on-chain registerAccount/revokeAccount actions."""
    filter_state = (request.args.get("state") or "").strip()
    page = _safe_int(request.args.get("page"), 1)
    result = list_wallet_governance_users(filter_state=filter_state, page=page, per_page=20)
    overview = get_blockchain_overview()
    return render_template(
        "admin/blockchain_wallets.html",
        result=result,
        filter_state=filter_state,
        wallet_state_labels=WALLET_STATE_LABELS,
        role_labels=ROLE_LABELS,
        deployment=overview["deployment"],
        pending_count=_pending_badge_count(),
        admin_section="blockchain_wallets",
    )


@admin_bp.route("/blockchain/wallets/<int:user_id>/sync", methods=["POST"])
@admin_required
def admin_sync_wallet(user_id: int):
    """Read live getAccountRole from AuraTraceRegistry for a stakeholder and reconcile DB state."""
    try:
        res = sync_user_onchain_role(user_id, actor_user_id=int(g.current_user["user_id"]))
    except WalletGovernanceError as err:
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_wallets"))

    flash(
        f"Synchronized user #{user_id} wallet state: {WALLET_STATE_LABELS.get(res['wallet_governance_state'], res['wallet_governance_state'])}.",
        "info",
    )
    return redirect(url_for("admin.blockchain_wallets"))


@admin_bp.route("/blockchain/wallets/<int:user_id>/authorize", methods=["POST"])
@admin_required
def admin_authorize_wallet(user_id: int):
    """Prepare and simulate registerAccount(wallet, role) tx for MetaMask/raw admin signing."""
    payload = request.get_json(silent=True) or request.form
    admin_wallet = (payload.get("admin_wallet_address") or g.current_user.get("wallet_address") or "").strip()

    try:
        prepared = prepare_role_governance_tx(
            action="grant",
            target_user_id=user_id,
            admin_user_id=int(g.current_user["user_id"]),
            admin_wallet_address=admin_wallet,
            ip_address=_client_ip(),
        )
    except WalletGovernanceError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_wallets"))

    if _wants_json():
        return jsonify({"ok": True, "prepared": prepared}), 200

    flash(
        f"Prepared registerAccount({prepared['target_wallet']}, {prepared['target_role']}) [gov={prepared['governance_event_uuid']}]. Confirm tx hash or raw tx below.",
        "info",
    )
    return redirect(url_for("admin.blockchain_wallets", prepared_gov=prepared["governance_event_uuid"]))


@admin_bp.route("/blockchain/wallets/<int:user_id>/revoke", methods=["POST"])
@admin_required
def admin_revoke_wallet(user_id: int):
    """Prepare and simulate revokeAccount(wallet) tx for suspended or revoked stakeholders."""
    payload = request.get_json(silent=True) or request.form
    admin_wallet = (payload.get("admin_wallet_address") or g.current_user.get("wallet_address") or "").strip()
    wallet_override = (payload.get("wallet_address") or "").strip() or None

    try:
        prepared = prepare_role_governance_tx(
            action="revoke",
            target_user_id=user_id,
            admin_user_id=int(g.current_user["user_id"]),
            admin_wallet_address=admin_wallet,
            wallet_override=wallet_override,
            ip_address=_client_ip(),
        )
    except WalletGovernanceError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_wallets"))

    if _wants_json():
        return jsonify({"ok": True, "prepared": prepared}), 200

    flash(
        f"Prepared revokeAccount({prepared['target_wallet']}) [gov={prepared['governance_event_uuid']}]. Confirm tx hash or raw tx below.",
        "warning",
    )
    return redirect(url_for("admin.blockchain_wallets", prepared_gov=prepared["governance_event_uuid"]))


@admin_bp.route("/blockchain/governance/<gov_uuid>/confirm", methods=["POST"])
@admin_required
def admin_confirm_governance_tx(gov_uuid: str):
    """Submit signed raw governance tx or confirm MetaMask tx_hash receipt & sync getAccountRole."""
    payload = request.get_json(silent=True) or request.form
    tx_hash = (payload.get("tx_hash") or "").strip() or None
    raw_tx_hex = (payload.get("raw_tx_hex") or "").strip() or None

    try:
        confirmed = submit_or_confirm_governance_tx(
            governance_event_uuid=gov_uuid,
            admin_user_id=int(g.current_user["user_id"]),
            tx_hash=tx_hash,
            raw_tx_hex=raw_tx_hex,
            ip_address=_client_ip(),
        )
    except WalletGovernanceError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_wallets"))

    if _wants_json():
        return jsonify({"ok": True, "confirmed": confirmed}), 200

    flash(
        f"On-chain role governance confirmed in block #{confirmed['block_number']} (role={confirmed['onchain_role_name']}, auth={confirmed['onchain_role_authorized']}).",
        "success",
    )
    return redirect(url_for("admin.blockchain_wallets"))


@admin_bp.route("/blockchain/scan-receipts", methods=["POST"])
@admin_required
def admin_scan_receipts():
    """Verify confirmed DB events against active chain receipts and flag missing ones for reconciliation."""
    try:
        scan_res = scan_confirmed_transactions_against_chain(actor_user_id=int(g.current_user["user_id"]))
    except BlockchainIntegrationError as err:
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_overview"))
    if scan_res["missing_count"] > 0:
        flash(
            f"Scanned {scan_res['checked']} confirmed events: {scan_res['missing_count']} missing receipt(s) flagged reconciliation_required.",
            "warning",
        )
    else:
        flash(f"Scanned {scan_res['checked']} confirmed events: all receipts verified live on-chain.", "success")
    return redirect(url_for("admin.blockchain_overview"))


@admin_bp.route("/blockchain/events", methods=["GET"])
@admin_required
def blockchain_events_queue():
    """Filterable queue of pending, blocked, awaiting-signature, submitted, and confirmed events."""
    tx_status = (request.args.get("tx_status") or "").strip()
    event_type = (request.args.get("event_type") or "").strip()
    search = (request.args.get("search") or request.args.get("batch_code") or "").strip()
    page = _safe_int(request.args.get("page"), 1)

    result = list_blockchain_events(
        tx_status=tx_status,
        event_type=event_type,
        search=search,
        page=page,
        per_page=20,
    )
    overview = get_blockchain_overview()
    return render_template(
        "admin/blockchain_events.html",
        result=result,
        overview=overview,
        valid_tx_statuses=VALID_TX_STATUSES,
        event_function_map=EVENT_FUNCTION_MAP,
        filters={"tx_status": tx_status, "event_type": event_type, "search": search, "batch_code": search},
        pending_count=_pending_badge_count(),
        admin_section="blockchain_events",
    )


@admin_bp.route("/blockchain/events/<event_uuid>", methods=["GET"])
@admin_required
def blockchain_event_detail(event_uuid: str):
    """Detailed prerequisite, canonical re-hash, dependency, and tx payload inspection for one event."""
    detail = get_blockchain_event_detail(event_uuid)
    if not detail:
        abort(404)
    return render_template(
        "admin/blockchain_event_detail.html",
        detail=detail,
        role_labels=ROLE_LABELS,
        pending_count=_pending_badge_count(),
        admin_section="blockchain_events",
    )


@admin_bp.route("/blockchain/events/<event_uuid>/prepare", methods=["POST"])
@admin_required
def admin_prepare_event(event_uuid: str):
    """Run integrity + dependency checks, simulate Solidity call, and prepare unsigned tx payload."""
    try:
        prepared = prepare_blockchain_event_tx(
            event_uuid=event_uuid,
            requesting_user_id=int(g.current_user["user_id"]),
            ip_address=_client_ip(),
        )
    except BlockchainIntegrationError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message, "blockers": err.blockers}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_event_detail", event_uuid=event_uuid))

    if _wants_json():
        return jsonify({"ok": True, "prepared": prepared}), 200

    flash(
        f"Simulated and prepared {prepared['target_function']} for signer {prepared['signer_address']}.",
        "success",
    )
    return redirect(url_for("admin.blockchain_event_detail", event_uuid=event_uuid))


@admin_bp.route("/blockchain/events/<event_uuid>/confirm", methods=["POST"])
@admin_required
def admin_confirm_event(event_uuid: str):
    """Broadcast signed raw tx or confirm submitted tx_hash receipt for an event."""
    payload = request.get_json(silent=True) or request.form
    tx_hash = (payload.get("tx_hash") or "").strip() or None
    raw_tx_hex = (payload.get("raw_tx_hex") or "").strip() or None

    try:
        confirmed = submit_or_confirm_blockchain_event(
            event_uuid=event_uuid,
            actor_user_id=int(g.current_user["user_id"]),
            tx_hash=tx_hash,
            raw_tx_hex=raw_tx_hex,
            ip_address=_client_ip(),
        )
    except BlockchainIntegrationError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_event_detail", event_uuid=event_uuid))

    if _wants_json():
        return jsonify({"ok": True, "confirmed": confirmed}), 200

    flash(
        f"Event anchored on-chain in block #{confirmed['block_number']} (gas={confirmed['gas_used']}).",
        "success",
    )
    return redirect(url_for("admin.blockchain_event_detail", event_uuid=event_uuid))


@admin_bp.route("/blockchain/events/<event_uuid>/reconcile", methods=["POST"])
@admin_required
def admin_reconcile_event(event_uuid: str):
    """Reconcile a submitted, failed, or interrupted transaction against live Ethereum chain state."""
    try:
        res = reconcile_blockchain_event(
            event_uuid=event_uuid,
            actor_user_id=int(g.current_user["user_id"]),
            ip_address=_client_ip(),
        )
    except BlockchainIntegrationError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("admin.blockchain_event_detail", event_uuid=event_uuid))

    if _wants_json():
        return jsonify({"ok": True, "reconciliation": res}), 200

    flash(f"Reconciliation completed: tx_status={res['tx_status']} ({res.get('message', 'updated')}).", "info")
    return redirect(url_for("admin.blockchain_event_detail", event_uuid=event_uuid))


@admin_bp.route("/blockchain/events/<event_uuid>/client-error", methods=["POST"])
@admin_required
def admin_client_error_event(event_uuid: str):
    """Record client wallet signature cancellation/error cleanly without breaking tx state."""
    payload = request.get_json(silent=True) or request.form
    try:
        res = record_client_tx_error(
            event_uuid=event_uuid,
            actor_user_id=int(g.current_user["user_id"]),
            error_code=str(payload.get("error_code") or ""),
            error_message=str(payload.get("error_message") or ""),
        )
    except BlockchainIntegrationError as err:
        return jsonify({"ok": False, "error": err.message}), err.status_code
    return jsonify({"ok": True, "result": res}), 200


# ---------------------------------------------------------------------------
# Day 17: Administrator Integrity Centre
# ---------------------------------------------------------------------------


@admin_bp.route("/integrity", methods=["GET"])
@admin_required
def integrity_overview():
    """Display Administrator Data Integrity Centre KPIs, product proofs, and scan controls."""
    search = request.args.get("search", "").strip()
    event_type = request.args.get("event_type", "").strip()
    tx_status = request.args.get("tx_status", "").strip()
    page = _safe_int(request.args.get("page"), 1)
    centre = get_integrity_centre_overview(
        search=search,
        event_type=event_type,
        tx_status=tx_status,
        page=page,
        per_page=25,
    )
    return render_template(
        "admin/integrity_overview.html",
        centre=centre,
        status_meta=INTEGRITY_STATUS_META,
        event_types=sorted(EVENT_FUNCTION_MAP.keys()),
        tx_statuses=VALID_TX_STATUSES,
        pending_count=_pending_badge_count(),
        admin_section="integrity",
    )


@admin_bp.route("/integrity/events", methods=["GET"])
@admin_required
def integrity_events():
    """Search, filter, and inspect bounded live integrity verification across operational events."""
    search = request.args.get("search", "").strip()
    event_type = request.args.get("event_type", "").strip()
    tx_status = request.args.get("tx_status", "").strip()
    page = _safe_int(request.args.get("page"), 1)
    centre = get_integrity_centre_overview(
        search=search,
        event_type=event_type,
        tx_status=tx_status,
        page=page,
        per_page=25,
    )
    return render_template(
        "admin/integrity_events.html",
        centre=centre,
        status_meta=INTEGRITY_STATUS_META,
        event_types=sorted(EVENT_FUNCTION_MAP.keys()),
        tx_statuses=VALID_TX_STATUSES,
        pending_count=_pending_badge_count(),
        admin_section="integrity",
    )


@admin_bp.route("/integrity/events/<event_uuid>", methods=["GET"])
@admin_required
def integrity_event_detail(event_uuid: str):
    """Display detailed three-way hash comparison, evidence check, and on-chain proof for one event."""
    report = verify_operational_event_integrity(event_uuid)
    if report["status"] == "verification_error" and "not found" in (report.get("explanation") or "").lower():
        abort(404)
    return render_template(
        "admin/integrity_event_detail.html",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        pending_count=_pending_badge_count(),
        admin_section="integrity",
    )


@admin_bp.route("/integrity/batches/<batch_code>", methods=["GET"])
@admin_required
def integrity_batch_detail(batch_code: str):
    """Display complete herb batch chronological lineage, inventory consistency, and QA separation."""
    report = verify_herb_batch_integrity(batch_code)
    if not report.get("found"):
        abort(404)
    return render_template(
        "admin/integrity_batch_detail.html",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        pending_count=_pending_badge_count(),
        admin_section="integrity",
    )


@admin_bp.route("/integrity/products/<product_code>", methods=["GET"])
@admin_required
def integrity_product_detail(product_code: str):
    """Display multi-ingredient finished product lineage integrity and independent on-chain proofs."""
    report = verify_product_integrity(product_code)
    if not report.get("found"):
        abort(404)
    return render_template(
        "admin/integrity_product_detail.html",
        report=report,
        status_meta=INTEGRITY_STATUS_META,
        pending_count=_pending_badge_count(),
        admin_section="integrity",
    )


@admin_bp.route("/integrity/scan", methods=["POST"])
@admin_required
def admin_integrity_scan():
    """Execute bounded CSRF-protected administrative integrity verification scan."""
    payload = request.get_json(silent=True) or request.form
    limit = _safe_int(str(payload.get("limit") or "50"), 50)
    limit = min(limit, 100)
    search = (payload.get("search") or "").strip()
    event_type = (payload.get("event_type") or "").strip()
    tx_status = (payload.get("tx_status") or "").strip()

    scan = run_admin_integrity_scan(
        actor_user_id=int(g.current_user["user_id"]),
        limit=limit,
        event_type=event_type,
        tx_status=tx_status,
        search=search,
        ip_address=_client_ip(),
    )

    if _wants_json():
        return jsonify({"ok": True, "scan": scan}), 200

    c = scan["counts"]
    flash(
        f"Integrity scan #{scan['verification_uuid'][:8]} completed ({scan['verified_at']}): "
        f"scanned {c['scanned']} event(s) — {c['verified_match']} verified, "
        f"{c['integrity_mismatch']} mismatch(es), {c['evidence_issue']} evidence issue(s), "
        f"{c['pending_anchor']} pending, {c['unavailable']} unavailable.",
        "success" if scan["overall_status"] == "verified_match" else "warning",
    )
    return redirect(url_for("admin.integrity_overview", search=search, event_type=event_type, tx_status=tx_status))


@admin_bp.route("/integrity/demonstration", methods=["GET"])
@admin_required
def integrity_demonstration():
    """Display the strictly isolated synthetic tamper-detection demonstration console."""
    return render_template(
        "admin/integrity_demonstration.html",
        showcase=None,
        pending_count=_pending_badge_count(),
        admin_section="integrity",
    )


@admin_bp.route("/integrity/demonstration/run", methods=["POST"])
@admin_required
def integrity_demonstration_run():
    """Execute self-cleaning isolated synthetic tamper verification showcase (zero retained data impact)."""
    actor_id = int(g.current_user["user_id"])
    try:
        showcase = run_synthetic_tamper_showcase()
    except TamperDemoGuardError as err:
        flash(str(err), "error")
        return redirect(url_for("admin.integrity_demonstration"))
    except Exception:
        current_app.logger.exception("Isolated tamper demonstration failed")
        flash("Isolated tamper demonstration could not complete due to an internal error.", "error")
        return redirect(url_for("admin.integrity_demonstration"))

    import json as _json
    with db_transaction(dictionary=True) as (_c, cursor):
        cursor.execute(
            """
            INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details_json, ip_address)
            VALUES (%s, 'INTEGRITY_SYNTHETIC_DEMO_EXECUTED', 'integrity_demonstration', NULL, %s, %s)
            """,
            (
                actor_id,
                _json.dumps({
                    "run_tag": showcase["run_tag"],
                    "isolated_contract_address": showcase["isolated_contract_address"],
                    "primary_registry_counts_unchanged": showcase["primary_registry_counts_unchanged"],
                    "scenario_count": len(showcase["scenarios"]),
                }, sort_keys=True),
                _client_ip(),
            ),
        )

    flash(
        f"Isolated tamper showcase ({showcase['run_tag']}) verified {len(showcase['scenarios'])} scenarios "
        "with zero retained-data or active-registry changes.",
        "success",
    )
    return render_template(
        "admin/integrity_demonstration.html",
        showcase=showcase,
        pending_count=_pending_badge_count(),
        admin_section="integrity",
    )


@admin_bp.route("/qr-codes", methods=["GET"])
@admin_required
def admin_qr_codes():
    """Read-only Administrator monitoring of issued and revoked consumer QR codes."""
    status_filter = (request.args.get("status") or "all").strip().lower()
    if status_filter not in ("all", "active", "revoked"):
        status_filter = "all"
    search = (request.args.get("search") or "").strip()
    page = _safe_int(request.args.get("page"), 1)
    listing = list_qrs_for_admin(
        status_filter=status_filter,
        search=search,
        page=page,
        per_page=15,
    )
    return render_template(
        "admin/qr_codes.html",
        listing=listing,
        status_filter=status_filter,
        search=search,
        pending_count=_pending_badge_count(),
        admin_section="qr_codes",
    )
