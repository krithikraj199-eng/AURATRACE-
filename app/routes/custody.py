"""Supply chain custody transfer blueprint (two-party handover, receipt, dispute, cancel)."""

from __future__ import annotations

import uuid

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.auth.decorators import role_required
from app.services.custody_service import (
    ALLOWED_TRANSFER_FILTERS,
    STAGE_LABELS,
    accept_custody_transfer,
    cancel_custody_transfer,
    dispute_custody_transfer,
    get_transfer_detail_for_viewer,
    get_transfer_rule_for_sender,
    initiate_custody_transfer,
    list_approved_recipients_for_sender,
    list_eligible_batches_for_custodian,
    list_transfers_for_viewer,
)

custody_bp = Blueprint("custody", __name__, url_prefix="/custody")

CUSTODY_VIEW_ROLES = ("farmer_collector", "transporter", "processor", "manufacturer", "administrator")
CUSTODY_INITIATE_ROLES = ("farmer_collector", "transporter", "processor")
CUSTODY_DECISION_ROLES = ("transporter", "processor", "manufacturer")


def _safe_int(value: str | None, default: int, *, minimum: int = 1) -> int:
    try:
        return max(minimum, int(value or default))
    except (TypeError, ValueError):
        return default


def _issue_custody_token() -> str:
    tokens = list(session.get("custody_tokens") or [])
    new_token = uuid.uuid4().hex
    tokens.append(new_token)
    if len(tokens) > 8:
        tokens = tokens[-8:]
    session["custody_tokens"] = tokens
    return new_token


def _consume_custody_token(candidate: str | None) -> bool:
    clean = (candidate or "").strip()
    if not clean:
        return False
    tokens = list(session.get("custody_tokens") or [])
    if clean not in tokens:
        return False
    tokens.remove(clean)
    session["custody_tokens"] = tokens
    return True


def _dashboard_endpoint_for_role(role: str) -> str:
    mapping = {
        "farmer_collector": "dashboard.farmer_home",
        "transporter": "dashboard.transporter_home",
        "processor": "dashboard.processor_home",
        "manufacturer": "dashboard.manufacturer_home",
        "administrator": "dashboard.admin_home",
    }
    return mapping.get(role, "dashboard.index")


def _render_transfers_list(direction: str, section_key: str, heading: str, subheading: str):
    status_filter = (request.args.get("status") or "all").strip().lower()
    if status_filter not in ALLOWED_TRANSFER_FILTERS:
        status_filter = "all"
    search = (request.args.get("search") or "").strip()
    page = _safe_int(request.args.get("page"), 1)

    listing = list_transfers_for_viewer(
        g.current_user["user_id"],
        g.current_user["role"],
        direction=direction,
        status_filter=status_filter,
        search=search,
        page=page,
        per_page=15,
    )
    can_initiate = get_transfer_rule_for_sender(g.current_user["role"]) is not None

    return render_template(
        "custody/transfers.html",
        listing=listing,
        direction=direction,
        status_filter=status_filter,
        search=search,
        allowed_statuses=ALLOWED_TRANSFER_FILTERS,
        stage_labels=STAGE_LABELS,
        can_initiate=can_initiate,
        custody_section=section_key,
        custody_heading=heading,
        custody_subheading=subheading,
        dashboard_home_url=url_for(_dashboard_endpoint_for_role(g.current_user["role"])),
    )


@custody_bp.route("/transfers", methods=["GET"])
@role_required(*CUSTODY_VIEW_ROLES)
def transfers_list():
    """List custody transfers visible to the signed-in stakeholder (read-only for admin)."""
    return _render_transfers_list(
        "all",
        "all",
        "Supply Chain Custody Transfers",
        "Two-party batch handover log across collectors, transporters, processors, and manufacturers.",
    )


@custody_bp.route("/transfers/incoming", methods=["GET"])
@role_required(*CUSTODY_VIEW_ROLES)
def incoming_transfers():
    """List transfers awaiting receipt or received by the signed-in recipient."""
    return _render_transfers_list(
        "incoming",
        "incoming",
        "Incoming Custody Transfers",
        "Review dispatched herb batches addressed to your account before accepting custody.",
    )


@custody_bp.route("/transfers/outgoing", methods=["GET"])
@role_required(*CUSTODY_VIEW_ROLES)
def outgoing_transfers():
    """List transfers initiated/dispatched by the signed-in custodian."""
    return _render_transfers_list(
        "outgoing",
        "outgoing",
        "Outgoing Custody Transfers",
        "Track dispatched herb batches, recipient confirmations, disputes, and cancellations.",
    )


@custody_bp.route("/transfers/new", methods=["GET", "POST"])
@role_required(*CUSTODY_INITIATE_ROLES)
def new_transfer():
    """Initiate a two-party whole-batch custody transfer with handover geolocation."""
    user = g.current_user
    role = user["role"]
    rule = get_transfer_rule_for_sender(role)
    if not rule:
        abort(403)
    target_role, transfer_stage, _ = rule

    eligible_batches = list_eligible_batches_for_custodian(user["user_id"], role)
    recipients = list_approved_recipients_for_sender(role)

    if request.method == "GET":
        preselected_batch_id = (request.args.get("batch_id") or "").strip()
        preselected_batch_code = (request.args.get("batch_code") or "").strip()
        if not preselected_batch_id and preselected_batch_code:
            for b in eligible_batches:
                if b["batch_code"].lower() == preselected_batch_code.lower():
                    preselected_batch_id = str(b["batch_id"])
                    break
        form_data = {"batch_id": preselected_batch_id, "location_capture_method": "manual"}
        return render_template(
            "custody/new_transfer.html",
            eligible_batches=eligible_batches,
            recipients=recipients,
            target_role=target_role,
            transfer_stage=transfer_stage,
            stage_label=STAGE_LABELS.get(transfer_stage, transfer_stage),
            submission_token=_issue_custody_token(),
            form_data=form_data,
            custody_section="new",
            dashboard_home_url=url_for(_dashboard_endpoint_for_role(role)),
        )

    if not _consume_custody_token(request.form.get("submission_token")):
        flash(
            "Duplicate or expired transfer submission blocked. Please review and submit once.",
            "warning",
        )
        return (
            render_template(
                "custody/new_transfer.html",
                eligible_batches=eligible_batches,
                recipients=recipients,
                target_role=target_role,
                transfer_stage=transfer_stage,
                stage_label=STAGE_LABELS.get(transfer_stage, transfer_stage),
                submission_token=_issue_custody_token(),
                form_data=request.form,
                custody_section="new",
                dashboard_home_url=url_for(_dashboard_endpoint_for_role(role)),
            ),
            409,
        )

    outcome, errors, status_code = initiate_custody_transfer(
        user["user_id"],
        role,
        request.form,
    )
    if outcome is None:
        for err in errors:
            flash(err, "error")
        eligible_batches = list_eligible_batches_for_custodian(user["user_id"], role)
        return (
            render_template(
                "custody/new_transfer.html",
                eligible_batches=eligible_batches,
                recipients=recipients,
                target_role=target_role,
                transfer_stage=transfer_stage,
                stage_label=STAGE_LABELS.get(transfer_stage, transfer_stage),
                submission_token=_issue_custody_token(),
                form_data=request.form,
                custody_section="new",
                dashboard_home_url=url_for(_dashboard_endpoint_for_role(role)),
            ),
            status_code,
        )

    flash(
        f"Custody transfer #{outcome['transfer_id']} initiated for batch {outcome['batch_code']} "
        f"to {outcome['recipient_name']}. Batch custody updates once accepted.",
        "success",
    )
    return redirect(url_for("custody.transfer_detail", transfer_id=outcome["transfer_id"]))


@custody_bp.route("/transfers/<int:transfer_id>", methods=["GET"])
@role_required(*CUSTODY_VIEW_ROLES)
def transfer_detail(transfer_id: int):
    """Display full transfer metadata, handover map, SHA-256 fingerprint, and decision actions."""
    detail, status_code = get_transfer_detail_for_viewer(
        transfer_id,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if status_code in (403, 404) or detail is None:
        abort(status_code)

    return render_template(
        "custody/detail.html",
        detail=detail,
        stage_labels=STAGE_LABELS,
        custody_section="all",
        dashboard_home_url=url_for(_dashboard_endpoint_for_role(g.current_user["role"])),
    )


def _handle_transfer_decision_error(transfer_id: int, errors: list[str], status_code: int):
    """Abort on authorization/missing errors, or re-render detail with exact conflict/validation HTTP code."""
    if status_code in (403, 404):
        abort(status_code)

    for err in errors:
        flash(err, "error")

    detail, view_status = get_transfer_detail_for_viewer(
        transfer_id,
        g.current_user["user_id"],
        g.current_user["role"],
    )
    if detail is None:
        abort(view_status)

    return (
        render_template(
            "custody/detail.html",
            detail=detail,
            stage_labels=STAGE_LABELS,
            custody_section="all",
            dashboard_home_url=url_for(_dashboard_endpoint_for_role(g.current_user["role"])),
        ),
        status_code,
    )


@custody_bp.route("/transfers/<int:transfer_id>/accept", methods=["POST"])
@role_required(*CUSTODY_DECISION_ROLES)
def accept_transfer(transfer_id: int):
    """Recipient accepts custody, computes canonical SHA-256 hash, and queues pending blockchain tx."""
    outcome, errors, status_code = accept_custody_transfer(
        transfer_id,
        g.current_user["user_id"],
        g.current_user["role"],
        request.form.get("decision_reason", ""),
    )
    if outcome is None:
        return _handle_transfer_decision_error(transfer_id, errors, status_code)

    flash(
        f"Custody accepted for batch {outcome['batch_code']}. Pending SHA-256 anchor prepared "
        f"({outcome['data_hash'][:12]}...).",
        "success",
    )
    return redirect(url_for("custody.transfer_detail", transfer_id=transfer_id))


@custody_bp.route("/transfers/<int:transfer_id>/dispute", methods=["POST"])
@role_required(*CUSTODY_DECISION_ROLES)
def dispute_transfer(transfer_id: int):
    """Recipient disputes transfer with mandatory reason without shifting batch custodian."""
    outcome, errors, status_code = dispute_custody_transfer(
        transfer_id,
        g.current_user["user_id"],
        request.form.get("decision_reason", ""),
    )
    if outcome is None:
        return _handle_transfer_decision_error(transfer_id, errors, status_code)

    flash(
        f"Transfer #{transfer_id} flagged as disputed. Batch custody and quantity remain unchanged.",
        "warning",
    )
    return redirect(url_for("custody.transfer_detail", transfer_id=transfer_id))


@custody_bp.route("/transfers/<int:transfer_id>/cancel", methods=["POST"])
@role_required(*CUSTODY_INITIATE_ROLES)
def cancel_transfer(transfer_id: int):
    """Initiating sender closes an unaccepted or disputed transfer cleanly."""
    outcome, errors, status_code = cancel_custody_transfer(
        transfer_id,
        g.current_user["user_id"],
        request.form.get("decision_reason", ""),
    )
    if outcome is None:
        return _handle_transfer_decision_error(transfer_id, errors, status_code)

    flash(
        f"Transfer #{transfer_id} cancelled cleanly. Batch {outcome['batch_code']} may now be re-dispatched if eligible.",
        "info",
    )
    return redirect(url_for("custody.transfer_detail", transfer_id=transfer_id))
