"""
API authentication for the Vireo server.

Security modes (core.config.SECURITY_MODE):

* ``demo``   — local demo: protected endpoints are open, demo-only tools work.
* ``secure`` — every ``@protect`` endpoint requires a valid API key, sent as
  ``X-API-Key: <key>`` or ``Authorization: Bearer <key>``; ``@demo_only``
  endpoints return 403.

API keys are random 256-bit tokens. Only their SHA-256 hashes are stored, in
``config.API_KEYS_PATH`` (JSON). Manage them with the CLI:

    python -m api.auth create --label admin [--expires-days 365]
    python -m api.auth list
    python -m api.auth revoke <key-id>

(Previous versions accepted *any* ``Bearer`` token longer than 20 characters as
a "JWT". That bypass is gone: there are no JWTs, a Bearer value must be an
API key.)
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Dict, List, Optional

from core.config import config

_KEY_PREFIX = "vireo_"
_lock = threading.Lock()


@dataclass
class AuthContext:
    key_id: str
    label: str
    token_type: str = "api_key"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # Backwards-compatible attribute names.
    @property
    def agent_id(self) -> str:
        return self.label


# ───────────────────────── key store ─────────────────────────

def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load() -> Dict[str, Dict[str, Any]]:
    try:
        with open(config.API_KEYS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise RuntimeError(f"cannot read API key store {config.API_KEYS_PATH}: {e}") from None
    return data if isinstance(data, dict) else {}


def _save(data: Dict[str, Dict[str, Any]]) -> None:
    path = config.API_KEYS_PATH
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def create_api_key(label: str, expires_days: Optional[int] = 365) -> Dict[str, Any]:
    """Create a key. The plaintext is returned once and never stored."""
    api_key = _KEY_PREFIX + secrets.token_urlsafe(32)
    key_hash = hash_api_key(api_key)
    record = {
        "key_id": key_hash[:12],
        "label": label,
        "created_at": _now().isoformat(),
        "expires_at": (_now() + timedelta(days=expires_days)).isoformat() if expires_days else None,
        "active": True,
    }
    with _lock:
        data = _load()
        data[key_hash] = record
        _save(data)
    return {"api_key": api_key, **record}


def list_api_keys() -> List[Dict[str, Any]]:
    with _lock:
        return [dict(r) for r in _load().values()]


def revoke_api_key(key_id: str) -> bool:
    with _lock:
        data = _load()
        hits = [h for h, r in data.items() if r.get("key_id") == key_id]
        if len(hits) != 1:
            return False
        data[hits[0]]["active"] = False
        data[hits[0]]["revoked_at"] = _now().isoformat()
        _save(data)
        return True


def verify_api_key(api_key: str) -> Optional[Dict[str, Any]]:
    if not api_key or not isinstance(api_key, str):
        return None
    key_hash = hash_api_key(api_key)
    with _lock:
        data = _load()
    record = None
    for stored_hash, rec in data.items():          # constant-time comparison
        if hmac.compare_digest(stored_hash, key_hash):
            record = rec
    if not record or not record.get("active", True):
        return None
    expires = record.get("expires_at")
    if expires and _now() > datetime.fromisoformat(expires):
        return None
    return record


def has_any_api_key() -> bool:
    return any(r.get("active", True) for r in list_api_keys())


# ───────────────────────── Flask decorators ─────────────────────────

def _presented_key() -> str:
    from flask import request

    key = request.headers.get("X-API-Key", "")
    if not key:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            key = auth[7:].strip()
    return key


def _authenticate():
    """Return (context, None) or (None, error_response)."""
    from flask import jsonify

    key = _presented_key()
    if not key:
        return None, (jsonify({"error": "API key required",
                               "hint": "send X-API-Key: <key> (create one with `python -m api.auth create`)"}), 401)
    record = verify_api_key(key)
    if not record:
        return None, (jsonify({"error": "invalid, revoked or expired API key"}), 401)
    return AuthContext(key_id=record["key_id"], label=record.get("label", "")), None


def protect(view):
    """Require an API key in secure mode; open in demo mode."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        from flask import g

        if config.secure:
            ctx, error = _authenticate()
            if error:
                return error
            g.auth_context, g.auth_type = ctx, "api_key"
        else:
            g.auth_context, g.auth_type = None, "demo-open"
        return view(*args, **kwargs)
    return wrapper


def demo_only(view):
    """Endpoints that handle private keys over HTTP: disabled in secure mode."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        from flask import jsonify

        if config.secure:
            return jsonify({
                "error": "demo endpoint disabled in secure mode",
                "hint": "generate and use keys client-side; see docs/DEPLOYMENT.md",
            }), 403
        return view(*args, **kwargs)
    return wrapper


def require_api_key(view):
    """Always require an API key, whatever the mode."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        from flask import g

        ctx, error = _authenticate()
        if error:
            return error
        g.auth_context, g.auth_type = ctx, "api_key"
        return view(*args, **kwargs)
    return wrapper


# Backwards-compatible names.
require_auth = protect


class AuthManager:
    """Thin object wrapper kept for code importing ``api.AuthManager``."""

    create_api_key = staticmethod(create_api_key)
    verify_api_key = staticmethod(verify_api_key)
    revoke_api_key = staticmethod(revoke_api_key)
    list_api_keys = staticmethod(list_api_keys)


def get_auth_manager() -> AuthManager:
    return AuthManager()


# ───────────────────────── CLI ─────────────────────────

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m api.auth", description="Manage Vireo API keys")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="create a key (printed once)")
    c.add_argument("--label", required=True)
    c.add_argument("--expires-days", type=int, default=365, help="0 = never expires")
    sub.add_parser("list", help="list keys (no secrets)")
    r = sub.add_parser("revoke", help="revoke a key by key_id")
    r.add_argument("key_id")
    args = ap.parse_args(argv)

    if args.cmd == "create":
        rec = create_api_key(args.label, args.expires_days or None)
        print(f"API key (shown once, store it securely):\n  {rec['api_key']}")
        print(f"key_id={rec['key_id']} label={rec['label']} expires_at={rec['expires_at']}")
        print(f"stored hash in {config.API_KEYS_PATH}")
    elif args.cmd == "list":
        for rec in list_api_keys():
            state = "active" if rec.get("active", True) else "revoked"
            print(f"{rec['key_id']}  {state:8}  {rec.get('label', ''):20}  expires {rec.get('expires_at')}")
    elif args.cmd == "revoke":
        if not revoke_api_key(args.key_id):
            print(f"no unique key with key_id {args.key_id}", file=sys.stderr)
            return 1
        print(f"revoked {args.key_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
