"""UI and machine-readable API index."""

import re
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_from_directory

from api.state import AGENTS, CONTRACTS, SESSIONS, uptime_sec
from core.config import config
from core.version import PROTOCOL_VERSION, WIRE_VERSION


bp = Blueprint("ui", __name__)

_WEB_DIR = Path(config.BASE_DIR) / "web"


@bp.route("/", methods=["GET"])
def home():
    # Browsers (Accept: text/html) get the web UI; API clients get JSON.
    if request.accept_mimetypes.best_match(["application/json", "text/html"]) == "text/html":
        return web_interface()
    return jsonify({
        "name": "Vireo",
        "version": PROTOCOL_VERSION,
        "wire_version": hex(WIRE_VERSION),
        "status": "running",
        "docs": "/docs",
        "api_docs": "/api/docs",
        "web": "/web",
        "api": "/api/v3/protocol/version",
        "status_url": "/api/v3/status",
    })


@bp.route("/web", methods=["GET"])
def web_interface():
    web_dir = _WEB_DIR
    if (web_dir / "index.html").exists():
        return send_from_directory(web_dir, "index.html")
    return jsonify({
        "error": "web interface not found",
        "expected_path": str(web_dir / "index.html"),
    }), 404


@bp.route("/docs", methods=["GET"])
def docs():
    """Serve beautiful HTML documentation."""
    web_dir = _WEB_DIR
    if (web_dir / "docs.html").exists():
        return send_from_directory(web_dir, "docs.html")
    return jsonify({
        "error": "docs.html not found",
        "expected_path": str(web_dir / "docs.html"),
        "hint": "Create web/docs.html or use /api/docs for JSON spec",
    }), 404


@bp.route("/api/docs", methods=["GET"])
def api_docs():
    """Machine-readable endpoint index, generated from the registered routes."""
    groups: dict[str, list[str]] = {}
    for rule in current_app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        group = rule.endpoint.split(".", 1)[0]
        path = re.sub(r"<(?:[^:<>]+:)?([^<>]+)>", lambda m: f"<{m.group(1)}>", rule.rule)   # drop converters
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            groups.setdefault(group, []).append(f"{method:<4} {path}")
    return jsonify({
        "name": "Vireo API",
        "version": PROTOCOL_VERSION,
        "wire_version": hex(WIRE_VERSION),
        "endpoints": groups,
    })


@bp.route("/api/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "version": PROTOCOL_VERSION,
        "wire_version": hex(WIRE_VERSION),
        "uptime_sec": uptime_sec(),
        "agents": len(AGENTS),
        "contracts": len(CONTRACTS),
        "sessions": len(SESSIONS),
    })
