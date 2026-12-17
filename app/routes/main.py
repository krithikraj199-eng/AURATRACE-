"""Public website and health-check routes for AURA TRACE."""

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, url_for
from app.blockchain import check_blockchain_health
from app.db import check_db_health
from app.services.qr_service import resolve_public_qr_token

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Render the AURA TRACE landing page."""
    return render_template("index.html")


@main_bp.route("/about")
def about():
    """Render the About AURA TRACE page."""
    return render_template("about.html")


@main_bp.route("/how-it-works")
def how_it_works():
    """Render the 8-step supply-chain and verification walkthrough."""
    return render_template("how_it_works.html")


@main_bp.route("/verify")
def verify_product():
    """Render the public consumer QR/batch lookup landing page (full Day 20 portal next)."""
    submitted = (request.args.get("token") or "").strip()
    if submitted:
        return redirect(url_for("main.verify_qr_token", qr_token=submitted))
    return render_template("verify.html")


@main_bp.route("/verify/qr/<qr_token>", methods=["GET"])
def verify_qr_token(qr_token: str):
    """Basic Day 19 public verification landing page resolving scanned QR tokens."""
    outcome = resolve_public_qr_token(qr_token, increment_scan=True)
    status_code = 200
    if outcome["state"] == "revoked":
        status_code = 410
    elif outcome["state"] in ("not_found", "invalid"):
        status_code = 404
    return render_template("verify_qr_landing.html", outcome=outcome), status_code


@main_bp.route("/help")
def help_page():
    """Render the consumer FAQ and verification help page."""
    return render_template("help.html")


@main_bp.route("/status")
def system_status():
    """Render diagnostics only in local dev/testing or for authenticated admins."""
    from flask import g

    user = g.get("current_user")
    is_admin = user is not None and user.get("role") == "administrator"
    is_local = request.remote_addr in ("127.0.0.1", "::1", None)
    if not (is_admin or ((current_app.debug or current_app.testing) and is_local)):
        abort(403)

    db_status = check_db_health()
    chain_status = check_blockchain_health()
    return render_template(
        "status.html",
        db_status=db_status,
        chain_status=chain_status,
    )


@main_bp.route("/health")
def health():
    """Return JSON health status; redact infrastructure details outside local dev/testing."""
    db_status = check_db_health()
    chain_status = check_blockchain_health()
    overall_ok = db_status.get("connected", False) and chain_status.get("connected", False)
    status_code = 200 if overall_ok else 503

    if not (current_app.debug or current_app.testing):
        return jsonify(
            {
                "app": "AURA TRACE",
                "status": "ok" if overall_ok else "degraded",
            }
        ), status_code

    return jsonify(
        {
            "app": "AURA TRACE",
            "status": "ok" if overall_ok else "degraded",
            "mysql": db_status,
            "blockchain": chain_status,
        }
    ), status_code
