"""
Vireo crypto: RFC 8785 canonicalization + wire encoding, BLAKE2b-256, Ed25519.

Public names are imported lazily (see ``core._lazy``).
"""

from core._lazy import lazy_exports
from core.version import __version__  # noqa: F401

_EXPORTS = {
    # core.crypto.canonical
    "jcs_serialize": "core.crypto.canonical",
    "canonical_wire_bytes": "core.crypto.canonical",
    "parse_wire_bytes": "core.crypto.canonical",
    "format_number": "core.crypto.canonical",
    "INTENT": "core.crypto.canonical",
    "REVERSE_INTENT": "core.crypto.canonical",
    "WIRE_MAGIC": "core.crypto.canonical",
    "WIRE_VERSION": "core.crypto.canonical",
    "HEADER_SIZE": "core.crypto.canonical",
    # core.crypto.blake2b
    "DIGEST_SIZE": "core.crypto.blake2b",
    "blake2b_256": "core.crypto.blake2b",
    "payload_hash": "core.crypto.blake2b",
    "wire_hash": "core.crypto.blake2b",
    "did_hash": "core.crypto.blake2b",
    # core.crypto.ed25519
    "generate_keypair": "core.crypto.ed25519",
    "sign_vireo_message": "core.crypto.ed25519",
    "verify_vireo_message": "core.crypto.ed25519",
    "clear_key_cache": "core.crypto.ed25519",
}

__all__ = list(_EXPORTS)
__getattr__, __dir__ = lazy_exports(__name__, _EXPORTS, globals())
