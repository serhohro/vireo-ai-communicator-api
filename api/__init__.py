"""
Vireo API Package v3.1

REST API for Vireo AI agents.

App factory pattern:
    from api import create_app
    app = create_app()
    app.run(host="0.0.0.0", port=5000)

Entry point:
    python -m api.server
"""

from flask import Flask
from flask_cors import CORS

from core.config import config

from .routes import register_routes
from .middleware import register_middleware
from .auth import AuthManager, AuthContext, require_auth, require_api_key


def create_app() -> Flask:
    """
    Create and configure the Flask application.

    Returns:
        Configured Flask app with all routes registered.
    """
    config.validate()
    app = Flask(
        __name__,
        static_folder="../web",
        static_url_path="/static",
    )
    # Bound request bodies: the largest legal message plus the 100-byte frame
    # (JSON envelopes are hex/JSON-expanded, hence the factor of 3).
    app.config["MAX_CONTENT_LENGTH"] = 3 * config.MAX_PAYLOAD_SIZE + 4096
    # Cross-origin access only for explicitly configured origins; the bundled
    # UI is same-origin and needs none.
    if config.CORS_ORIGINS:
        CORS(app, origins=config.CORS_ORIGINS)

    register_middleware(app)
    register_routes(app)

    return app


__all__ = [
    "create_app",
    "AuthManager",
    "AuthContext",
    "require_auth",
    "require_api_key",
]

from core.version import __version__  # noqa: E402,F401