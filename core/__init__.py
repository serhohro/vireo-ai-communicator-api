"""
Vireo Core — protocol, crypto, identity, and sandbox.

Public names are imported lazily (see ``core._lazy``): ``import core`` is
cheap, and importing one submodule does not load the others.
"""

from core._lazy import lazy_exports
from core.version import __version__  # noqa: F401

_EXPORTS = {
    # core.config
    "config": "core.config",
    # core.crypto.canonical
    "jcs_serialize": "core.crypto.canonical",
    "canonical_wire_bytes": "core.crypto.canonical",
    "parse_wire_bytes": "core.crypto.canonical",
    # core.crypto.blake2b
    "blake2b_256": "core.crypto.blake2b",
    "payload_hash": "core.crypto.blake2b",
    "wire_hash": "core.crypto.blake2b",
    "did_hash": "core.crypto.blake2b",
    # core.crypto.ed25519
    "generate_keypair": "core.crypto.ed25519",
    "sign_vireo_message": "core.crypto.ed25519",
    "verify_vireo_message": "core.crypto.ed25519",
    # core.protocol.state
    "ProtocolState": "core.protocol.state",
    "VireoStateMachine": "core.protocol.state",
    "IllegalTransitionError": "core.protocol.state",
    "TERMINAL_STATES": "core.protocol.state",
    # core.protocol.verification
    "verify_vireo_signature": "core.protocol.verification",
    # core.protocol.nonce_manager
    "NonceManager": "core.protocol.nonce_manager",
    # core.protocol.message
    "VireoMessage": "core.protocol.message",
    # core.protocol.validator
    "validate_envelope": "core.protocol.validator",
    # core.version
    "PROTOCOL_VERSION": "core.version",
    "WIRE_VERSION": "core.version",
    # core.identity.did
    "make_did": "core.identity.did",
    "resolve_public_key": "core.identity.did",
    "register_did": "core.identity.did",
    "get_did_document": "core.identity.did",
    "list_dids": "core.identity.did",
    # core.identity.key_manager
    "KeyManager": "core.identity.key_manager",
    # core.identity.trust_bootstrap
    "TrustBootstrap": "core.identity.trust_bootstrap",
    # core.identity.reputation
    "Reputation": "core.identity.reputation",
}

__all__ = list(_EXPORTS)
__getattr__, __dir__ = lazy_exports(__name__, _EXPORTS, globals())
