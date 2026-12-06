"""Protected role-based dashboard routes backed by real MySQL 8.4 queries."""

from __future__ import annotations

from flask import Blueprint, g, redirect, render_template, url_for

from app.auth.decorators import login_required, role_required
from app.services.dashboard_service import (
    get_admin_dashboard_data,
    get_farmer_dashboard_data,
    get_manufacturer_dashboard_data,
    get_processor_dashboard_data,
    get_quality_dashboard_data,
    get_transporter_dashboard_data,
)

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
    "administrator": (
        "Administrator",
        "Platform governance, stakeholder approval queue overview, audit trail, and infrastructure status.",
    ),
    "farmer_collector": (
        "Farmer / Wild Collector",
        "Raw herb batch registrations, geo-tagging summary, and current custody stock.",
    ),
    "transporter": (
        "Transporter",
        "Incoming custody handoffs, active transport holdings, and transfer logs.",
    ),
    "processor": (
        "Processor",
        "Facility custody holdings, drying/extraction yields, and post-processing moisture logs.",
    ),
    "quality_inspector": (
        "Quality Inspector",
        "Pending laboratory QA queue and issued inspection pass/fail verdicts.",
    ),
    "manufacturer": (
        "Manufacturer",
        "QA-approved herb stock, multi-herb Ayurvedic formulations, and QR scan tracking.",
    ),
}


def _render_role_dashboard(role_key: str, template_name: str, data: dict):
    title, summary = ROLE_DESCRIPTIONS[role_key]
    return render_template(
        template_name,
        role_key=role_key,
        role_title=title,
        role_summary=summary,
        user=g.current_user,
        data=data,
    )


@dashboard_bp.route("", strict_slashes=False)
@dashboard_bp.route("/")
@login_required
def index():
    """Redirect authenticated stakeholder to their role-specific dashboard."""
    endpoint = ROLE_DASHBOARD_ENDPOINTS.get(g.current_user["role"], "main.index")
    return redirect(url_for(endpoint))


@dashboard_bp.route("/admin")
@role_required("administrator")
def admin_home():
    return _render_role_dashboard("administrator", "dashboard/admin.html", get_admin_dashboard_data())


@dashboard_bp.route("/farmer")
@role_required("farmer_collector")
def farmer_home():
    data = get_farmer_dashboard_data(g.current_user["user_id"])
    return _render_role_dashboard("farmer_collector", "dashboard/farmer.html", data)


@dashboard_bp.route("/transporter")
@role_required("transporter")
def transporter_home():
    data = get_transporter_dashboard_data(g.current_user["user_id"])
    return _render_role_dashboard("transporter", "dashboard/transporter.html", data)


@dashboard_bp.route("/processor")
@role_required("processor")
def processor_home():
    data = get_processor_dashboard_data(g.current_user["user_id"])
    return _render_role_dashboard("processor", "dashboard/processor.html", data)


@dashboard_bp.route("/quality-inspector")
@role_required("quality_inspector")
def quality_home():
    data = get_quality_dashboard_data(g.current_user["user_id"])
    return _render_role_dashboard("quality_inspector", "dashboard/quality_inspector.html", data)


@dashboard_bp.route("/manufacturer")
@role_required("manufacturer")
def manufacturer_home():
    data = get_manufacturer_dashboard_data(g.current_user["user_id"])
    return _render_role_dashboard("manufacturer", "dashboard/manufacturer.html", data)
