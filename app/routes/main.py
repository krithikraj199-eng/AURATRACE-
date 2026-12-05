"""Core initialization and health-check routes."""

from flask import Blueprint, jsonify, render_template
from app.db import check_db_health
from app.blockchain import check_blockchain_health

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Render the initial AURA TRACE system status page."""
    db_status = check_db_health()
    chain_status = check_blockchain_health()
    return render_template(
        "index.html",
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
