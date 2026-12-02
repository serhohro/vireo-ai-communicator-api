"""
In-memory API state (demo only — replace with a real store in production).

Kept in one module so route handlers share it and tests can reset it.
Containers are mutated in place; never rebind them.
"""

import functools
import threading
import time

from core.config import config
from core.identity.key_manager import KeyManager, KeyStoreLockedError
from core.protocol.state import VireoStateMachine

AGENTS: dict[str, dict] = {}
CONTRACTS: dict[str, dict] = {}
SESSIONS: dict[str, VireoStateMachine] = {}
START_TIME = time.time()

_custody: KeyManager | None = None


def custody() -> KeyManager:
    """
    Private keys of agents whose keypair this server generated, so the server
    can sign on their behalf (autonomous negotiation). Persisted to
    ``config.KEY_STORE_PATH`` so agents survive a restart (their DIDs do too).

    Encrypted at rest when VIREO_KEYSTORE_PASSPHRASE is set (required in
    secure mode); plaintext JSON with owner-only permissions in demo mode.

    Raises:
        KeyStoreLockedError: secure mode without a passphrase, an encrypted
            store without a passphrase, or a wrong passphrase.
    """
    global _custody
    if _custody is None:
        if config.secure and not config.KEYSTORE_PASSPHRASE:
            raise KeyStoreLockedError(
                "server key custody is disabled in secure mode until VIREO_KEYSTORE_PASSPHRASE is set")
        _custody = KeyManager(config.KEY_STORE_PATH, passphrase=config.KEYSTORE_PASSPHRASE or None)
    return _custody


def reset_custody() -> None:
    """Forget the cached key store (tests, or after changing the passphrase)."""
    global _custody
    _custody = None


# Guards multi-step read-modify-write sequences on the containers above
# (Flask may serve requests from several threads).
LOCK = threading.RLock()


def uptime_sec() -> int:
    return int(time.time() - START_TIME)


def reset() -> None:
    with LOCK:
        AGENTS.clear()
        CONTRACTS.clear()
        SESSIONS.clear()


def locked(view):
    """Run a view while holding LOCK (for handlers doing check-then-act on the store)."""
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        with LOCK:
            return view(*args, **kwargs)
    return wrapper
