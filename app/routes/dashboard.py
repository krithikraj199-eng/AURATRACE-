"""Protected role-based dashboard foundation routes (Day 6 stubs for Day 7)."""

from __future__ import annotations

from flask import Blueprint, g, redirect, render_template, url_for

from app.auth.decorators import login_required, role_required

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")

ROLE_DASHBOARD_ENDPOINTS = {
    "administrator": "dashboard.admin_home",
    "farmer_collector": "dashboard.farmer_home",
    "transporter": "dashboard.transporter_home",
    "processor": "dashboard.processor_home",
    "quality_inspector": "dashboard.quality_home",
    "manufacturer": "dashboard.manufacturer_home",
}

ROLE_DESCRIPTIONS = {
    "administrator": ("Administrator", "System governance, stakeholder approvals, and future blockchain account authorization."),
    "farmer_collector": ("Farmer / Wild Collector", "Raw herb batch registration and geo-tagged botanical harvest logging."),
    "transporter": ("Transporter", "Custody handoffs, dispatch timestamps, and transit tracking."),
    "processor": ("Processor", "Herb cleaning, drying, grading, and yield documentation."),
    "quality_inspector": ("Quality Inspector", "Laboratory moisture, heavy-metal, and purity verification verdicts."),
    "manufacturer": ("Manufacturer", "Multi-herb product formulation and consumer QR generation."),
}


def _render_role_foundation(role_key: str):
    title, summary = ROLE_DESCRIPTIONS[role_key]
    return render_template(
        "dashboard/role_home.html",
        role_key=role_key,
        role_title=title,
        role_summary=summary,
        user=g.current_user,
    )


@dashboard_bp.route("", strict_slashes=False)
@dashboard_bp.route("/")
@login_required
def index():
    """Redirect authenticated stakeholder to their role-specific landing page."""
    endpoint = ROLE_DASHBOARD_ENDPOINTS.get(g.current_user["role"], "main.index")
    return redirect(url_for(endpoint))


@dashboard_bp.route("/admin")
@role_required("administrator")
def admin_home():
    return _render_role_foundation("administrator")


@dashboard_bp.route("/farmer")
@role_required("farmer_collector")
def farmer_home():
    return _render_role_foundation("farmer_collector")


@dashboard_bp.route("/transporter")
@role_required("transporter")
def transporter_home():
    return _render_role_foundation("transporter")


@dashboard_bp.route("/processor")
@role_required("processor")
def processor_home():
    return _render_role_foundation("processor")


@dashboard_bp.route("/quality-inspector")
@role_required("quality_inspector")
def quality_home():
    return _render_role_foundation("quality_inspector")


@dashboard_bp.route("/manufacturer")
@role_required("manufacturer")
def manufacturer_home():
    return _render_role_foundation("manufacturer")
