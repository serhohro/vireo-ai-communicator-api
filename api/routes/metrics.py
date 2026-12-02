"""Runtime metrics and live system status."""

import functools
import glob
import json
import os

from flask import Blueprint, current_app, jsonify

from api.auth import has_any_api_key
from api.state import AGENTS, CONTRACTS, SESSIONS, uptime_sec
from core.protocol.nonce_manager import get_nonce_manager
from core.config import config
from core.crypto.blake2b import did_hash, wire_hash
from core.crypto.canonical import canonical_wire_bytes
from core.crypto.ed25519 import sign_vireo_message
from core.version import PROTOCOL_VERSION, WIRE_VERSION, WIRE_VERSION_HEX, __version__


bp = Blueprint("metrics", __name__)


@bp.route("/api/v3/metrics", methods=["GET"])
def metrics():
    nm = get_nonce_manager()
    return jsonify({
        "uptime_sec": uptime_sec(),
        "agents": len(AGENTS),
        "contracts": len(CONTRACTS),
        "sessions": len(SESSIONS),
        "nonces_stored": nm.count(),
        "version": PROTOCOL_VERSION,
        "wire_version": hex(WIRE_VERSION),
    })


# ───────────────────────── /api/v3/status ─────────────────────────

_CONFORMANCE_DIR = os.path.join(config.BASE_DIR, "tests", "conformance")


def _vector_files():
    out = []
    for sub, pending in (("vectors", False), ("vectors_pending", True)):
        for path in sorted(glob.glob(os.path.join(_CONFORMANCE_DIR, sub, "*.json"))):
            out.append((path, os.path.getmtime(path), pending))
    return tuple(out)


@functools.lru_cache(maxsize=4)
def _check_vectors(files):
    """Recompute every vector with this server's core; cached per file set/mtime."""
    results = []
    for path, _mtime, pending in files:
        vid = os.path.splitext(os.path.basename(path))[0]
        try:
            with open(path, encoding="utf-8") as f:
                v = json.load(f)
            fields, expected = v["input_fields"], v["expected_outputs"]
            env = {
                "intent": fields["intent"],
                "timestamp_ms": fields["timestamp_ms"],
                "nonce": bytes.fromhex(fields["nonce_hex"]),
                "sender_did_hash": did_hash(fields["sender_did"]),
                "recipient_did_hash": did_hash(fields["recipient_did"]),
                "payload": fields["payload"],
            }
            wire = canonical_wire_bytes(env)
            ok = (wire.hex() == expected["canonical_bytes_hex"]
                  and wire_hash(wire).hex() == expected["wire_hash_hex"]
                  and sign_vireo_message(v["keys"]["private_key_hex"], wire) == expected["signature_hex"])
            results.append({"id": vid, "pending": pending, "python": "pass" if ok else "fail"})
        except Exception as e:                      # report, never crash the status page
            results.append({"id": vid, "pending": pending, "python": "error", "error": str(e)})
    return results


def _read_test_status():
    try:
        with open(config.TEST_STATUS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


@bp.route("/api/v3/status", methods=["GET"])
def status():
    """
    Live system status for the web UI: nothing here is hard-coded.

    - conformance: every shared vector re-computed by this server's core right
      now. Rust/TypeScript are NOT run here; CI runs them on ``vectors/`` only,
      and ``vectors_pending/`` lists vectors those SDKs are known to fail.
    - tests: summary of the last *full* pytest run on this checkout (written by
      tests/conftest.py), or null if none has been recorded.
    """
    nm = get_nonce_manager()
    vectors = _check_vectors(_vector_files())
    ci_vectors = [v["id"] for v in vectors if not v["pending"]]
    pending = [v["id"] for v in vectors if v["pending"]]
    other_sdk = {
        "run_on_this_server": False,
        "ci_vectors": ci_vectors,
        "known_failing": pending,
        "conformant": not pending,
    }
    return jsonify({
        "server": {
            "version": __version__,
            "protocol": PROTOCOL_VERSION,
            "wire": WIRE_VERSION_HEX,
            "uptime_sec": uptime_sec(),
        },
        "state": {
            "agents": len(AGENTS),
            "contracts": len(CONTRACTS),
            "sessions": len(SESSIONS),
            "nonces_stored": nm.count(),
        },
        "security": {
            "mode": config.SECURITY_MODE,
            "bind_host": config.HOST,
            "api_keys_configured": has_any_api_key(),
            "keystore_encrypted": bool(config.KEYSTORE_PASSPHRASE),
            "demo_endpoints_enabled": not config.secure,
            "nonce_sync": getattr(nm, "sync_mode", None),
            "unsigned_wire_allowed": config.unsigned_wire_allowed(),
            "cors_origins": config.CORS_ORIGINS,
            "max_request_bytes": current_app.config.get("MAX_CONTENT_LENGTH"),
        },
        "conformance": {
            "vectors": vectors,
            "python": {
                "passed": sum(v["python"] == "pass" for v in vectors),
                "total": len(vectors),
            },
            "rust": other_sdk,
            "typescript": other_sdk,
        },
        "tests": _read_test_status(),
    })
