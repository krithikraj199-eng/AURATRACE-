"""AURA TRACE Flask application factory."""

import click
from flask import Flask
from app.config import Config
from app.db import init_database_schema
from app.routes.main import main_bp


def create_app(config_class=Config):
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    app.register_blueprint(main_bp)

    @app.cli.command("init-db")
    def init_db_command():
        """Safely initialize the MySQL 8.4 auratrace schema without destroying data."""
        tables = init_database_schema()
        click.echo(f"Initialized auratrace schema ({len(tables)} tables): {', '.join(tables)}")

    return app
