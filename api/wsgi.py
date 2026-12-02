"""
WSGI entry point for production servers.

Flask is a WSGI application, so use a WSGI server, e.g.:

    gunicorn --workers 1 --threads 8 --bind 0.0.0.0:8000 api.wsgi:app   # Linux / Docker
    waitress-serve --listen=127.0.0.1:5000 api.wsgi:app                 # Windows

Keep a single worker process: agents, contracts and sessions live in process
memory (api/state.py), so multiple workers would each see a different subset.
(`uvicorn api.server:app` never worked: uvicorn is an ASGI server and
api.server has no `app`.)
"""

import logging

from api import create_app
from core.config import config

app = create_app()
if not config.secure:
    logging.getLogger("vireo.server").warning(
        "api.wsgi running in DEMO mode (private-key endpoints enabled). "
        "Set VIREO_SECURITY_MODE=secure for any network-facing deployment.")
