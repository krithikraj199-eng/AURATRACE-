"""Production WSGI entry point for AURA TRACE (Gunicorn on Linux / Waitress on Windows).

Explicitly loads ``ProductionConfig`` without consulting ``FLASK_ENV``, validates
fail-closed configuration guards, disables DEBUG/TESTING, and never initializes
or mutates database schemas during application startup.
"""

from __future__ import annotations

from typing import Mapping

from app import create_app
from app.config import ProductionConfig, validate_production_configuration


def create_wsgi_app(environ: Mapping[str, str] | None = None):
    """Create and validate the hardened production Flask WSGI application."""
    prod_config_cls = ProductionConfig.from_env(environ)
    validate_production_configuration(prod_config_cls)
    flask_app = create_app(prod_config_cls)
    if flask_app.debug or flask_app.testing:
        raise RuntimeError("Production WSGI application must run with DEBUG=False and TESTING=False.")
    return flask_app


application = create_wsgi_app()
app = application
