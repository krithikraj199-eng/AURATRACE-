"""Stakeholder wallet linking, EIP-191 ownership proof, and personal anchoring routes."""

from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app.auth.decorators import login_required
from app.auth.rate_limit import wallet_rate_limiter
from app.services.blockchain_service import (
    BlockchainIntegrationError,
    list_stakeholder_wallet_events,
    prepare_blockchain_event_tx,
    record_client_tx_error,
    submit_or_confirm_blockchain_event,
    verify_and_record_deployment,
)
from app.services.wallet_service import (
    WALLET_STATE_LABELS,
    WalletGovernanceError,
    create_wallet_challenge,
    get_user_wallet_status,
    sync_user_onchain_role,
    unlink_user_wallet,
    verify_wallet_challenge,
)

wallet_bp = Blueprint("wallet", __name__, url_prefix="/wallet")


def _client_ip() -> str:
    return request.remote_addr or "127.0.0.1"


def _wants_json() -> bool:
    if request.is_json:
        return True
    accept = request.headers.get("Accept", "")
    return "application/json" in accept and "text/html" not in accept


def _enforce_wallet_rate_limit(action: str, max_attempts: int = 20) -> None:
    user_id = int(g.current_user["user_id"])
    key = f"wallet:{action}:{user_id}:{_client_ip()}"
    if not wallet_rate_limiter.is_allowed(key, max_attempts=max_attempts, window_seconds=60):
        abort(429)


@wallet_bp.route("", strict_slashes=False, methods=["GET"])
@wallet_bp.route("/", methods=["GET"])
@login_required
def wallet_portal():
    """Render stakeholder wallet verification, governance state, and personal event signing queue."""
    user_id = int(g.current_user["user_id"])
    wallet_info = get_user_wallet_status(user_id)
    if not wallet_info:
        abort(404)

    deployment = verify_and_record_deployment(record_snapshot=False)
    personal_events = list_stakeholder_wallet_events(user_id, limit=20)

    return render_template(
        "wallet/index.html",
        user=g.current_user,
        wallet_info=wallet_info,
        wallet_state_labels=WALLET_STATE_LABELS,
        deployment=deployment,
        personal_events=personal_events,
    )


@wallet_bp.route("/challenge", methods=["POST"])
@login_required
def issue_challenge():
    """Bind wallet address and issue a 10-minute one-time EIP-191 signature challenge."""
    _enforce_wallet_rate_limit("challenge", max_attempts=20)
    payload = request.get_json(silent=True) or request.form
    wallet_address = (payload.get("wallet_address") or "").strip()
    try:
        challenge = create_wallet_challenge(
            user_id=int(g.current_user["user_id"]),
            wallet_address=wallet_address,
            ip_address=_client_ip(),
        )
    except WalletGovernanceError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("wallet.wallet_portal")), 302

    if _wants_json():
        return jsonify({"ok": True, "challenge": challenge}), 201

    flash(
        f"Wallet {challenge['wallet_address']} linked (unverified). Sign the one-time EIP-191 challenge before {challenge['expires_at']}.",
        "info",
    )
    return redirect(url_for("wallet.wallet_portal"))


@wallet_bp.route("/verify", methods=["POST"])
@login_required
def verify_signature():
    """Verify signed EIP-191 personal_sign proof of wallet ownership."""
    _enforce_wallet_rate_limit("verify", max_attempts=30)
    payload = request.get_json(silent=True) or request.form
    challenge_uuid = (payload.get("challenge_uuid") or "").strip()
    signature_hex = (payload.get("signature_hex") or payload.get("signature") or "").strip()

    try:
        outcome = verify_wallet_challenge(
            user_id=int(g.current_user["user_id"]),
            challenge_uuid=challenge_uuid,
            signature_hex=signature_hex,
            ip_address=_client_ip(),
        )
    except WalletGovernanceError as err:
        if _wants_json():
            return jsonify({"ok": False, "error": err.message}), err.status_code
        flash(err.message, "error")
        return redirect(url_for("wallet.wallet_portal")), 302

    if _wants_json():
        return jsonify({"ok": True, "verification": outcome}), 200

    flash(
        f"Wallet ownership cryptographically verified for {outcome['wallet_address']}. Awaiting administrator smart-contract role authorization.",
        "success",
    )
    return redirect(url_for("wallet.wallet_portal"))


@wallet_bp.route("/sync", methods=["POST"])
@login_required
def sync_own_wallet():
    """Read live getAccountRole state from AuraTraceRegistry for the current user."""
    user_id = int(g.current_user["user_id"])
    try:
        res = sync_user_onchain_role(user_id, actor_user_id=user_id)
    except WalletGovernanceError as err:
        flash(err.message, "error")
        return redirect(url_for("wallet.wallet_portal"))

    flash(f"Synchronized on-chain wallet state: {WALLET_STATE_LABELS.get(res['wallet_governance_state'], res['wallet_governance_state'])}.", "info")
    return redirect(url_for("wallet.wallet_portal"))


@wallet_bp.route("/unlink", methods=["POST"])
@login_required
def unlink_wallet():
    """Unlink user's wallet address in MySQL."""
    user_id = int(g.current_user["user_id"])
    try:
        res = unlink_user_wallet(
            user_id=user_id,
            actor_user_id=user_id,
            ip_address=_client_ip(),
        )
    except WalletGovernanceError as err:
        flash(err.message, "error")
        return redirect(url_for("wallet.wallet_portal"))

    msg = f"Unlinked wallet {res['previous_wallet']}."
    if res["was_onchain_authorized"]:
        msg += " Notice: on-chain role was previously authorized; administrator revocation recommended."
    flash(msg, "warning")
    return redirect(url_for("wallet.wallet_portal"))


@wallet_bp.route("/events/<event_uuid>/prepare", methods=["POST"])
@login_required
def prepare_personal_event(event_uuid: str):
    """Prepare and simulate a blockchain anchor tx assigned to the authenticated historical actor."""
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
        return redirect(url_for("wallet.wallet_portal"))

    if _wants_json():
        return jsonify({"ok": True, "prepared": prepared}), 200

    flash(
        f"Prepared {prepared['target_function']} payload for signer {prepared['signer_address']}.",
        "info",
    )
    return redirect(url_for("wallet.wallet_portal"))


@wallet_bp.route("/events/<event_uuid>/confirm", methods=["POST"])
@login_required
def confirm_personal_event(event_uuid: str):
    """Broadcast signed raw tx or confirm browser MetaMask tx_hash for stakeholder's own event."""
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
        return redirect(url_for("wallet.wallet_portal"))

    if _wants_json():
        return jsonify({"ok": True, "confirmed": confirmed}), 200

    flash(
        f"Anchored on-chain in block #{confirmed['block_number']} (tx {confirmed['tx_hash'][:14]}...).",
        "success",
    )
    return redirect(url_for("wallet.wallet_portal"))


@wallet_bp.route("/events/<event_uuid>/client-error", methods=["POST"])
@login_required
def client_error_personal_event(event_uuid: str):
    """Record client-side wallet rejection/cancellation cleanly without corrupting tx state."""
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
