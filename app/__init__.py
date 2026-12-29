"""AURA TRACE Flask application factory, CSRF, session loader, and CLI commands."""

from __future__ import annotations

import getpass
import secrets
from urllib.parse import urlparse

import click
from flask import Flask, abort, g, jsonify, render_template, request, session
from flask_wtf.csrf import CSRFProtect

from app.auth.validators import is_valid_email, normalize_email, validate_password_strength
from app.blockchain import close_request_web3_sessions
from app.config import Config
from app.db import close_request_db_connection, init_database_schema
from app.proxy import configure_proxy_middleware
from app.models import count_administrators, create_user, get_user_by_email, get_user_by_id
from app.routes.admin import admin_bp
from app.routes.auth import auth_bp
from app.routes.custody import custody_bp
from app.routes.dashboard import dashboard_bp
from app.routes.farmer import farmer_bp
from app.routes.integrity import integrity_bp
from app.routes.main import main_bp
from app.routes.manufacturer import manufacturer_bp
from app.routes.processor import processor_bp
from app.routes.quality import quality_bp
from app.routes.wallet import wallet_bp

csrf = CSRFProtect()


def _extract_hostname(raw_host: str | None) -> str | None:
    """Safely extract normalized lowercase hostname without port from Host headers."""
    cleaned = (raw_host or "").strip()
    if not cleaned or any(ch in cleaned for ch in (" ", "\t", ",", "@", "/", "\\")):
        return None
    try:
        parsed = urlparse(f"//{cleaned}")
        return (parsed.hostname or "").lower() or None
    except ValueError:
        return None


def _get_allowed_hosts(app: Flask) -> set[str]:
    """Return allowed lowercase hostnames configured via TRUSTED_HOSTS_RAW and PUBLIC_BASE_URL."""
    raw = str(app.config.get("TRUSTED_HOSTS_RAW") or "127.0.0.1,localhost,::1")
    allowed = {
        h.strip().strip("[]").lower()
        for h in raw.split(",")
        if h.strip()
    }
    extra = app.config.get("TRUSTED_HOSTS") or ()
    if isinstance(extra, (list, tuple, set)):
        for item in extra:
            host = _extract_hostname(str(item))
            if host:
                allowed.add(host)
    pub_raw = str(app.config.get("PUBLIC_BASE_URL") or "").strip()
    if pub_raw:
        pub_host = (urlparse(pub_raw).hostname or "").strip("[]").lower()
        if pub_host:
            allowed.add(pub_host)
    if app.testing:
        allowed.update({"localhost", "127.0.0.1", "testserver"})
    return allowed


def _wants_json_response() -> bool:
    if request.is_json:
        return True
    accept = request.headers.get("Accept", "")
    return "application/json" in accept and "text/html" not in accept


def _render_error_response(template_name: str, status_code: int, message: str):
    if _wants_json_response():
        return jsonify({"ok": False, "error": message}), status_code
    return render_template(template_name), status_code


def _validate_non_dev_configuration(app: Flask) -> None:
    """Fail closed if non-development/non-testing runs with unsafe secret or disabled protections."""
    if app.debug or app.testing:
        return
    secret = str(app.config.get("SECRET_KEY") or "")
    secret_lower = secret.strip().lower()
    if (
        secret_lower in {
            "dev-placeholder-change-in-env",
            "replace-with-random-secret-key",
            "changeme",
            "secret",
        }
        or "replace-with" in secret_lower
        or len(secret) < 32
    ):
        raise RuntimeError(
            "Unsafe SECRET_KEY in non-development mode: set a >=32-character FLASK_SECRET_KEY."
        )
    if not app.config.get("WTF_CSRF_ENABLED", True):
        raise RuntimeError("WTF_CSRF_ENABLED must remain enabled in non-development mode.")
    mysql_pw = str(app.config.get("MYSQL_PASSWORD") or "")
    if not mysql_pw or mysql_pw.strip().lower() in {
        "replace-with-strong-password",
        "replace-with-strong-test-password",
        "changeme",
        "password",
    }:
        raise RuntimeError("MYSQL_PASSWORD must be configured with a non-placeholder password in non-development mode.")


def create_app(config_class=Config):
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)
    if app.config.get("SEND_FILE_MAX_AGE_DEFAULT") is None:
        app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 3600
    _validate_non_dev_configuration(app)
    configure_proxy_middleware(app)

    csrf.init_app(app)

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(farmer_bp)
    app.register_blueprint(integrity_bp)
    app.register_blueprint(custody_bp)
    app.register_blueprint(processor_bp)
    app.register_blueprint(quality_bp)
    app.register_blueprint(manufacturer_bp)
    app.register_blueprint(wallet_bp)

    @app.before_request
    def prepare_security_and_load_user():
        """Generate per-request CSP nonce, validate Host headers, and reload active DB session."""
        g.csp_nonce = secrets.token_urlsafe(16)
        g.current_user = None

        allowed_hosts = _get_allowed_hosts(app)
        req_host = _extract_hostname(request.headers.get("Host") or request.host)
        if req_host not in allowed_hosts:
            abort(400)

        if not app.config.get("TRUST_PROXY_HEADERS", False) or int(app.config.get("PROXY_FIX_X_HOST") or 0) == 0:
            xf_host = request.headers.get("X-Forwarded-Host")
            if xf_host is not None:
                parsed_xf = _extract_hostname(xf_host)
                if parsed_xf not in allowed_hosts:
                    abort(400)

        user_id = session.get("user_id")
        if user_id is None:
            return
        user = get_user_by_id(user_id)
        if (
            not user
            or not user.get("is_active")
            or user.get("approval_status") != "approved"
            or session.get("session_version") != user.get("session_version", 1)
        ):
            session.clear()
            return
        g.current_user = user

    @app.context_processor
    def inject_auth_context():
        return {
            "current_user": g.get("current_user"),
            "csp_nonce": g.get("csp_nonce") or "",
        }

    @app.after_request
    def apply_security_headers(response):
        """Attach defense-in-depth CSP, framing, MIME, referrer, and caching security headers."""
        nonce = g.get("csp_nonce") or ""
        csp_parts = [
            "default-src 'self'",
            f"script-src 'self' 'nonce-{nonce}'",
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
            "font-src 'self' https://fonts.gstatic.com data:",
            "img-src 'self' data: blob: https://*.tile.openstreetmap.org https://tile.openstreetmap.org",
            "connect-src 'self' http://127.0.0.1:8545 http://localhost:8545",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
        response.headers.setdefault("Content-Security-Policy", "; ".join(csp_parts))
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), payment=(), usb=(), geolocation=(self)",
        )
        if request.is_secure or app.config.get("PREFERRED_URL_SCHEME") == "https":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        if g.get("current_user") is not None and "text/html" in (response.mimetype or ""):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.teardown_request
    def cleanup_per_request_resources(exception=None):
        close_request_db_connection(exception)
        close_request_web3_sessions(exception)

    @app.teardown_appcontext
    def cleanup_request_resources(exception=None):
        close_request_db_connection(exception)
        close_request_web3_sessions(exception)

    @app.errorhandler(400)
    def bad_request_error(_error):
        return _render_error_response("errors/400.html", 400, "Invalid request.")

    @app.errorhandler(403)
    def forbidden_error(_error):
        return _render_error_response("errors/403.html", 403, "Access denied.")

    @app.errorhandler(404)
    def not_found_error(_error):
        return _render_error_response("errors/404.html", 404, "Resource not found.")

    @app.errorhandler(413)
    def payload_too_large_error(_error):
        return _render_error_response("errors/413.html", 413, "Uploaded payload exceeds size limit.")

    @app.errorhandler(429)
    def rate_limit_error(_error):
        return _render_error_response("errors/429.html", 429, "Too many requests. Please slow down.")

    @app.errorhandler(500)
    def internal_error(_error):
        return _render_error_response("errors/500.html", 500, "Unexpected internal server error.")

    @app.cli.command("init-db")
    @click.option(
        "--target-database",
        required=True,
        help="Explicitly confirm the configured MySQL 8.4 database name to initialize/migrate.",
    )
    @click.option(
        "--allow-primary-local",
        is_flag=True,
        default=False,
        help="Explicitly authorize migration on the primary local auratrace (127.0.0.1:3307) database.",
    )
    def init_db_command(target_database: str, allow_primary_local: bool):
        """Safely initialize or migrate the configured MySQL 8.4 schema without destroying data."""
        tables = init_database_schema(
            authorize_production_migration=True,
            expected_database=target_database.strip(),
            allow_primary_local=allow_primary_local,
        )
        click.echo(f"Initialized {target_database.strip()} schema ({len(tables)} tables): {', '.join(tables)}")

    @app.cli.command("seed-herbs")
    def seed_herbs_command():
        """Idempotently seed the 10 curated Ayurvedic medicinal herbs without overwriting data."""
        from app.services.catalog_service import seed_botanical_catalog

        stats = seed_botanical_catalog()
        click.echo(
            f"Botanical catalog ready: inserted={stats['inserted']}, "
            f"existing={stats['existing']}, total_curated={stats['total_curated']}"
        )

    @app.cli.command("create-admin")
    def create_admin_command():
        """Interactively provision the initial approved administrator account."""
        if count_administrators() > 0:
            raise click.ClickException(
                "An administrator account already exists. Aborting to prevent duplicate admin creation."
            )

        full_name = click.prompt("Administrator full name").strip()
        if len(full_name) < 2 or len(full_name) > 120:
            raise click.ClickException("Full name must be between 2 and 120 characters.")

        email = normalize_email(click.prompt("Administrator email"))
        if not is_valid_email(email):
            raise click.ClickException("Invalid email address format.")
        if get_user_by_email(email) is not None:
            raise click.ClickException("That email address is already registered.")

        organization = click.prompt("Organization (optional)", default="", show_default=False).strip()
        password = getpass.getpass("Administrator password (hidden): ")
        confirm = getpass.getpass("Confirm administrator password (hidden): ")

        if password != confirm:
            raise click.ClickException("Passwords do not match.")
        ok, msg = validate_password_strength(password)
        if not ok:
            raise click.ClickException(msg or "Password does not meet strength requirements.")

        user_id = create_user(
            full_name=full_name,
            email=email,
            role="administrator",
            plain_password=password,
            organization_name=organization or None,
            approval_status="approved",
            is_active=True,
        )
        click.echo(f"Administrator account created and approved (user_id={user_id}, email={email}).")

    return app
