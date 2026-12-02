"""
Vireo protocol core: state machine, envelope validation and verification,
nonce replay protection, the ``VireoMessage`` wrapper, version constants.

Public names are imported lazily (see ``core._lazy``).
"""

from core._lazy import lazy_exports
from core.version import __version__  # noqa: F401

_EXPORTS = {
    # core.protocol.state
    "ProtocolState": "core.protocol.state",
    "VireoStateMachine": "core.protocol.state",
    "IllegalTransitionError": "core.protocol.state",
    "TERMINAL_STATES": "core.protocol.state",
    "state_for_intent": "core.protocol.state",
    # core.types
    "Intent": "core.types",
    # core.protocol.verification
    "verify_vireo_signature": "core.protocol.verification",
    # core.protocol.nonce_manager
    "NonceManager": "core.protocol.nonce_manager",
    # core.protocol.message
    "VireoMessage": "core.protocol.message",
    # core.protocol.validator
    "validate_envelope": "core.protocol.validator",
    "decode_envelope": "core.protocol.validator",
    # core.version
    "PROTOCOL_VERSION": "core.version",
    "WIRE_VERSION": "core.version",
}

__all__ = list(_EXPORTS)
__getattr__, __dir__ = lazy_exports(__name__, _EXPORTS, globals())
