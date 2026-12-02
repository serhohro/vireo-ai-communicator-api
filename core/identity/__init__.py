"""
Vireo identity: DIDs, key management, trust bootstrap, reputation.

Public names are imported lazily (see ``core._lazy``).
"""

from core._lazy import lazy_exports
from core.version import __version__  # noqa: F401

_EXPORTS = {
    # core.identity.did
    "make_did": "core.identity.did",
    "parse_did": "core.identity.did",
    "is_vireo_did": "core.identity.did",
    "ParsedDID": "core.identity.did",
    "resolve_public_key": "core.identity.did",
    "register_did": "core.identity.did",
    "get_did_document": "core.identity.did",
    "list_dids": "core.identity.did",
    "DID_REGISTRY": "core.identity.did",
    # core.identity.key_manager
    "KeyManager": "core.identity.key_manager",
    # core.identity.trust_bootstrap
    "TrustBootstrap": "core.identity.trust_bootstrap",
    # core.identity.reputation
    "Reputation": "core.identity.reputation",
}

__all__ = list(_EXPORTS)
__getattr__, __dir__ = lazy_exports(__name__, _EXPORTS, globals())
