"""
Vireo API server entry point.

    python -m api.server

The application is built by ``api.create_app``; routes live in
``api/routes/`` (one blueprint per endpoint group), shared in-memory state in
``api/state.py``.
"""

from core.config import config
from core.version import PROTOCOL_VERSION, WIRE_VERSION_HEX


def main() -> None:
    """Entry point for ``python -m api.server`` and ``vireo-server``."""
    import ipaddress
    import os
    import sys

    from api import create_app
    from api.auth import has_any_api_key

    app = create_app()
    try:
        loopback = ipaddress.ip_address(config.HOST).is_loopback
    except ValueError:
        loopback = config.HOST == "localhost"
    if not config.secure and not loopback and os.getenv("VIREO_ALLOW_REMOTE_DEMO") != "1":
        sys.exit(
            f"Refusing to start: demo mode exposes private-key endpoints and is bound to {config.HOST}. "
            "Use VIREO_SECURITY_MODE=secure for a network-facing server "
            "(or VIREO_ALLOW_REMOTE_DEMO=1 if you really mean it)."
        )
    if config.secure and not has_any_api_key():
        print("WARNING: secure mode but no API keys exist - every protected endpoint will return 401.")
        print("         Create one with: python -m api.auth create --label admin")
    print(f"Vireo {PROTOCOL_VERSION} ({config.SECURITY_MODE} mode) - starting on http://{config.HOST}:{config.PORT}")
    print(f"   Web UI:  http://localhost:{config.PORT}/")
    print(f"   Status:  http://localhost:{config.PORT}/api/v3/status")
    print(f"   Docs:    http://localhost:{config.PORT}/docs")
    print(f"   API:     http://localhost:{config.PORT}/api/docs")
    print(f"   Health:  http://localhost:{config.PORT}/api/health")
    print(f"   Wire:    {WIRE_VERSION_HEX}")
    print("   Crypto:  Ed25519 + BLAKE2b-256")
    # Werkzeug's development server, threaded. For production use api.wsgi:app
    # behind a WSGI server (see api/wsgi.py) with a single worker process.
    app.run(host=config.HOST, port=config.PORT, debug=False, threaded=True)


if __name__ == "__main__":
    main()
