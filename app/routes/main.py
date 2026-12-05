"""Public website and health-check routes for AURA TRACE."""

from flask import Blueprint, abort, current_app, jsonify, render_template, request
from app.blockchain import check_blockchain_health
from app.db import check_db_health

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


@main_bp.route("/login")
def login():
    """Render the stakeholder login preview page (Day 6 auth pending)."""
    return render_template("login.html")


@main_bp.route("/register")
def register():
    """Render the stakeholder registration preview page (Day 6 auth pending)."""
    return render_template("register.html")


@main_bp.route("/verify")
def verify_product():
    """Render the consumer QR/batch verification interface."""
    return render_template("verify.html")


@main_bp.route("/help")
def help_page():
    """Render the consumer FAQ and verification help page."""
    return render_template("help.html")


@main_bp.route("/status")
def system_status():
    """Render local development diagnostics (restricted to dev/loopback until Day 6 admin RBAC)."""
    is_local = request.remote_addr in ("127.0.0.1", "::1", None)
    if not ((current_app.debug or current_app.testing) and is_local):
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
    """Return JSON health status for Flask, MySQL 8.4, and Web3 RPC."""
    db_status = check_db_health()
    chain_status = check_blockchain_health()
    overall_ok = db_status.get("connected", False) and chain_status.get("connected", False)
    return jsonify(
        {
            "app": "AURA TRACE",
            "status": "ok" if overall_ok else "degraded",
            "mysql": db_status,
            "blockchain": chain_status,
        }
    ), (200 if overall_ok else 503)
