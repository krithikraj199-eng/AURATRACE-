"""Public website and health-check routes for AURA TRACE."""

from flask import Blueprint, abort, current_app, jsonify, make_response, redirect, render_template, request, send_file, url_for
from app.blockchain import check_blockchain_health
from app.db import DatabaseError, check_db_health
from app.services.consumer_portal_service import (
    build_public_consumer_portal_payload,
    public_verify_rate_limiter,
)
from app.services.qr_service import (
    QrServiceError,
    get_public_demo_product_image_file,
    get_public_demo_qr_image_file,
    get_public_demo_qr_showcase,
    resolve_public_qr_token,
)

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


def _enforce_public_verify_limit() -> None:
    max_attempts = int(current_app.config.get("PUBLIC_VERIFY_MAX_ATTEMPTS", 120))
    ip_key = (request.remote_addr or "unknown").strip()
    if not public_verify_rate_limiter.is_allowed(ip_key, max_attempts=max_attempts, window_seconds=60):
        abort(429)


@main_bp.route("/verify")
def verify_product():
    """Render the public consumer QR lookup page or redirect clean submitted tokens."""
    _enforce_public_verify_limit()
    submitted = (request.args.get("token") or "").strip()
    if submitted:
        return redirect(url_for("main.verify_qr_token", qr_token=submitted))
    demo_showcase = None
    try:
        demo_showcase = get_public_demo_qr_showcase()
    except DatabaseError:
        demo_showcase = None
    return render_template("verify.html", demo_showcase=demo_showcase)


@main_bp.route("/verify/demo/qr-image", methods=["GET"])
def verify_demo_qr_image():
    """Serve the existing active scannable QR PNG for the retained demonstration product."""
    _enforce_public_verify_limit()
    try:
        path_obj, mimetype = get_public_demo_qr_image_file()
    except (QrServiceError, DatabaseError):
        abort(404)
    resp = make_response(send_file(path_obj, mimetype=mimetype, max_age=0))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@main_bp.route("/verify/demo/product-image", methods=["GET"])
def verify_demo_product_image():
    """Serve the existing sanitized product photograph for the retained demonstration product."""
    _enforce_public_verify_limit()
    try:
        path_obj, mimetype = get_public_demo_product_image_file()
    except (QrServiceError, DatabaseError):
        abort(404)
    resp = make_response(send_file(path_obj, mimetype=mimetype, max_age=0))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@main_bp.route("/verify/qr/<qr_token>", methods=["GET"])
def verify_qr_token(qr_token: str):
    """Day 20 public consumer traceability portal resolved from packaging QR tokens."""
    _enforce_public_verify_limit()
    outcome = resolve_public_qr_token(qr_token, increment_scan=True, include_integrity_report=True)
    if outcome.get("state") == "active":
        outcome = build_public_consumer_portal_payload(outcome)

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
