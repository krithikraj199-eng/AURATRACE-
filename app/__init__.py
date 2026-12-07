"""AURA TRACE Flask application factory, CSRF, session loader, and CLI commands."""

from __future__ import annotations

import getpass

import click
from flask import Flask, g, render_template, session
from flask_wtf.csrf import CSRFProtect

from app.auth.validators import is_valid_email, normalize_email, validate_password_strength
from app.config import Config
from app.db import init_database_schema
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


def create_app(config_class=Config):
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)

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
    def load_logged_in_user():
        """Reload authenticated user from MySQL on every request; revoke if inactive or session_version stale."""
        g.current_user = None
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
        return {"current_user": g.get("current_user")}

    @app.errorhandler(403)
    def forbidden_error(_error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def internal_error(_error):
        return render_template("errors/500.html"), 500

    @app.cli.command("init-db")
    def init_db_command():
        """Safely initialize the MySQL 8.4 auratrace schema without destroying data."""
        tables = init_database_schema()
        click.echo(f"Initialized auratrace schema ({len(tables)} tables): {', '.join(tables)}")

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
