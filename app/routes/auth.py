"""Authentication routes: registration, login, and CSRF-protected logout."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from app.auth.rate_limit import login_rate_limiter
from app.auth.validators import (
    is_safe_redirect_url,
    is_valid_email,
    normalize_email,
    validate_password_strength,
)
from app.db import DatabaseError
from app.models import (
    PUBLIC_REGISTRATION_ROLES,
    create_user,
    get_user_by_email,
    log_audit_event,
)
from app.routes.dashboard import ROLE_DASHBOARD_ENDPOINTS

auth_bp = Blueprint("auth", __name__)

# Precomputed scrypt hash for constant-time check when email does not exist
_DUMMY_HASH = generate_password_hash("AuraTraceTimingGuard!2026", method="scrypt")

ROLE_LABELS = {
    "farmer_collector": "Farmer / Wild Collector",
    "transporter": "Transporter",
    "processor": "Processor",
    "quality_inspector": "Quality Inspector",
    "manufacturer": "Manufacturer",
    "administrator": "Administrator",
}


def _client_ip() -> str:
    return request.remote_addr or "127.0.0.1"


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Handle stakeholder self-registration (pending administrator approval)."""
    if g.get("current_user") is not None:
        return redirect(url_for("dashboard.index"))

    form_data = {"full_name": "", "email": "", "role": "", "organization_name": ""}
    if request.method == "GET":
        return render_template(
            "register.html",
            form_data=form_data,
            allowed_roles=PUBLIC_REGISTRATION_ROLES,
            role_labels=ROLE_LABELS,
        )

    full_name = (request.form.get("full_name") or "").strip()
    email = normalize_email(request.form.get("email"))
    role = (request.form.get("role") or "").strip()
    organization_name = (request.form.get("organization_name") or "").strip()
    password = request.form.get("password") or ""
    confirm_password = request.form.get("confirm_password") or ""

    form_data = {
        "full_name": full_name,
        "email": email,
        "role": role if role in PUBLIC_REGISTRATION_ROLES else "",
        "organization_name": organization_name,
    }

    errors: list[str] = []
    status_code = 400

    if len(full_name) < 2 or len(full_name) > 120:
        errors.append("Full name must be between 2 and 120 characters.")

    if not is_valid_email(email):
        errors.append("Please enter a valid email address.")

    if role == "administrator":
        errors.append("Administrator accounts cannot be created via public registration.")
        status_code = 403
    elif role not in PUBLIC_REGISTRATION_ROLES:
        errors.append("Please select a valid stakeholder role.")

    if len(organization_name) > 160:
        errors.append("Organization name must not exceed 160 characters.")

    pw_ok, pw_error = validate_password_strength(password)
    if not pw_ok and pw_error:
        errors.append(pw_error)

    if password != confirm_password:
        errors.append("Password and confirmation password do not match.")

    if not errors and get_user_by_email(email) is not None:
        errors.append("An account with this email address is already registered.")
        status_code = 409

    if errors:
        for err in errors:
            flash(err, "error")
        return (
            render_template(
                "register.html",
                form_data=form_data,
                allowed_roles=PUBLIC_REGISTRATION_ROLES,
                role_labels=ROLE_LABELS,
            ),
            status_code,
        )

    try:
        user_id = create_user(
            full_name=full_name,
            email=email,
            role=role,
            plain_password=password,
            organization_name=organization_name or None,
            approval_status="pending",
            is_active=True,
        )
        log_audit_event(
            action="USER_REGISTERED_PENDING",
            entity_type="user",
            entity_id=user_id,
            actor_user_id=None,
            details={"role": role},
            ip_address=_client_ip(),
        )
    except DatabaseError:
        flash("Registration could not be completed. Please try again.", "error")
        return (
            render_template(
                "register.html",
                form_data=form_data,
                allowed_roles=PUBLIC_REGISTRATION_ROLES,
                role_labels=ROLE_LABELS,
            ),
            500,
        )

    flash(
        "Registration submitted successfully. Your account is pending administrator approval before you can sign in.",
        "success",
    )
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an active, approved stakeholder or administrator."""
    if g.get("current_user") is not None:
        return redirect(url_for("dashboard.index"))

    next_url = request.args.get("next") or request.form.get("next") or ""
    if request.method == "GET":
        return render_template("login.html", email="", next_url=next_url)

    email = normalize_email(request.form.get("email"))
    password = request.form.get("password") or ""
    ip_addr = _client_ip()
    max_attempts = current_app.config["LOGIN_MAX_ATTEMPTS"]
    window_seconds = current_app.config["LOGIN_WINDOW_SECONDS"]

    if login_rate_limiter.is_rate_limited(ip_addr, email, max_attempts, window_seconds):
        flash("Too many failed login attempts. Please wait a few minutes before trying again.", "error")
        return render_template("login.html", email=email, next_url=next_url), 429

    if not is_valid_email(email) or not password:
        login_rate_limiter.record_failure(ip_addr, email, window_seconds)
        flash("Please provide a valid email address and password.", "error")
        return render_template("login.html", email=email, next_url=next_url), 400

    user = get_user_by_email(email)
    candidate_hash = user["password_hash"] if user else _DUMMY_HASH
    password_ok = check_password_hash(candidate_hash, password)

    if not user or not password_ok:
        login_rate_limiter.record_failure(ip_addr, email, window_seconds)
        flash(
            "Invalid email or password, or your account is not currently eligible to sign in.",
            "error",
        )
        return render_template("login.html", email=email, next_url=next_url), 401

    if not user.get("is_active") or user.get("approval_status") != "approved":
        login_rate_limiter.record_failure(ip_addr, email, window_seconds)
        if user.get("approval_status") == "pending" and user.get("is_active"):
            flash(
                "Your account is pending administrator approval and cannot sign in yet.",
                "warning",
            )
        else:
            flash(
                "Invalid email or password, or your account is not currently eligible to sign in.",
                "error",
            )
        return render_template("login.html", email=email, next_url=next_url), 403

    # Authentication succeeded: clear failures, wipe any prior session, set minimal user_id + session_version
    login_rate_limiter.reset_account(ip_addr, email)
    session.clear()
    session["user_id"] = user["user_id"]
    session["session_version"] = user.get("session_version", 1)
    session.permanent = True

    log_audit_event(
        action="USER_LOGIN_SUCCESS",
        entity_type="user",
        entity_id=user["user_id"],
        actor_user_id=user["user_id"],
        details={"role": user["role"]},
        ip_address=ip_addr,
    )

    flash(f"Welcome back, {user['full_name']}.", "success")
    if is_safe_redirect_url(next_url, request.host_url):
        return redirect(next_url)

    target_endpoint = ROLE_DASHBOARD_ENDPOINTS.get(user["role"], "dashboard.index")
    return redirect(url_for(target_endpoint))


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Securely terminate the user session via POST with CSRF protection."""
    current = g.get("current_user")
    if current is not None:
        log_audit_event(
            action="USER_LOGOUT",
            entity_type="user",
            entity_id=current["user_id"],
            actor_user_id=current["user_id"],
            ip_address=_client_ip(),
        )
    session.clear()
    flash("You have been signed out securely.", "success")
    return redirect(url_for("auth.login"))
