"""
Vireo Key Manager — generation, storage, rotation, revocation of agent keys.

Storage formats
---------------
v1 (legacy, plaintext): ``{agent_id: {"private_key_hex": ..., ...}}``
v2 (encrypted at rest)::

    {"_format": 2,
     "kdf": {"alg": "argon2id", "salt": hex, "opslimit": int, "memlimit": int},
     "keys": {agent_id: {"public_key_hex": ..., "private_key_enc": base64, ...}}}

With a passphrase every private key is sealed with XSalsa20-Poly1305
(PyNaCl SecretBox) under a key derived by Argon2id. Without a passphrase the
file is written in v1 form (demo mode only — see core.config SECURITY_MODE).
A v1 file opened with a passphrase is re-written encrypted on the next save.
"""

import base64
import json
import os
import threading
import time
from pathlib import Path
from typing import Optional

from core.crypto.ed25519 import generate_keypair
from core.errors import VireoError

_FORMAT = 2


class KeyStoreError(VireoError):
    """The key store file is unreadable, corrupt, or cannot be written."""


class KeyStoreLockedError(KeyStoreError):
    """The key store is encrypted and no (or a wrong) passphrase was given."""


class KeyManager:
    def __init__(self, path: str = "keys.json", passphrase: Optional[str] = None):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._keys: dict[str, dict] = {}
        self._passphrase = passphrase or None
        self._box = None
        self._kdf: Optional[dict] = None
        self._load()

    # ───────────── persistence ─────────────

    @property
    def encrypted(self) -> bool:
        return self._passphrase is not None

    def _derive_box(self, kdf: dict):
        from nacl.pwhash import argon2id
        from nacl.secret import SecretBox

        key = argon2id.kdf(SecretBox.KEY_SIZE, self._passphrase.encode("utf-8"),
                           bytes.fromhex(kdf["salt"]), opslimit=kdf["opslimit"], memlimit=kdf["memlimit"])
        return SecretBox(key)

    def _new_kdf(self) -> dict:
        from nacl.pwhash import argon2id
        from nacl.utils import random

        return {"alg": "argon2id", "salt": random(argon2id.SALTBYTES).hex(),
                "opslimit": argon2id.OPSLIMIT_INTERACTIVE, "memlimit": argon2id.MEMLIMIT_INTERACTIVE}

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            # Never fall back to an empty store: the next save would erase every key.
            raise KeyStoreError(f"cannot read key store {self.path}: {e}") from None
        if not isinstance(data, dict):
            raise KeyStoreError(f"key store {self.path} is not a JSON object")
        if data.get("_format") != _FORMAT:
            self._keys = data                     # v1 plaintext
            return
        if not self._passphrase:
            raise KeyStoreLockedError(f"key store {self.path} is encrypted: set VIREO_KEYSTORE_PASSPHRASE")
        from nacl.exceptions import CryptoError

        self._kdf = data["kdf"]
        self._box = self._derive_box(self._kdf)
        keys = {}
        for agent_id, entry in data.get("keys", {}).items():
            entry = dict(entry)
            sealed = entry.pop("private_key_enc", None)
            if sealed is not None:
                try:
                    entry["private_key_hex"] = self._box.decrypt(base64.b64decode(sealed)).decode("ascii")
                except CryptoError:
                    raise KeyStoreLockedError("wrong key store passphrase") from None
            keys[agent_id] = entry
        self._keys = keys

    def _serialize(self) -> dict:
        if not self._passphrase:
            return self._keys
        if self._box is None:
            self._kdf = self._new_kdf()
            self._box = self._derive_box(self._kdf)
        sealed = {}
        for agent_id, entry in self._keys.items():
            entry = dict(entry)
            priv = entry.pop("private_key_hex", None)
            if priv is not None:
                entry["private_key_enc"] = base64.b64encode(self._box.encrypt(priv.encode("ascii"))).decode("ascii")
            sealed[agent_id] = entry
        return {"_format": _FORMAT, "kdf": self._kdf, "keys": sealed}

    def _save(self) -> None:
        # Private keys: owner-only file where the OS supports it; write atomically.
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._serialize(), f, indent=2)
            os.replace(tmp, self.path)
        except OSError as e:
            raise KeyStoreError(f"cannot write key store {self.path}: {e}") from None

    # ───────────── API ─────────────

    def store(self, agent_id: str, keypair: dict) -> dict:
        """Persist an externally generated keypair for ``agent_id``."""
        with self._lock:
            kp = {
                "private_key_hex": keypair["private_key_hex"],
                "public_key_hex": keypair["public_key_hex"],
                "agent_id": agent_id,
                "created_at": int(time.time() * 1000),
                "revoked": False,
            }
            self._keys[agent_id] = kp
            self._save()
            return dict(kp)

    def generate(self, agent_id: str) -> dict:
        with self._lock:
            kp = generate_keypair()
            kp["agent_id"] = agent_id
            kp["created_at"] = int(time.time() * 1000)
            kp["revoked"] = False
            self._keys[agent_id] = kp
            self._save()
            return dict(kp)

    def get(self, agent_id: str) -> Optional[dict]:
        with self._lock:
            kp = self._keys.get(agent_id)
            if kp and not kp.get("revoked"):
                return dict(kp)
            return None

    def revoke(self, agent_id: str) -> bool:
        with self._lock:
            kp = self._keys.get(agent_id)
            if not kp:
                return False
            kp["revoked"] = True
            kp["revoked_at"] = int(time.time() * 1000)
            self._save()
            return True

    def rotate(self, agent_id: str) -> dict:
        with self._lock:
            old = self._keys.get(agent_id)
            if old:
                old["revoked"] = True
                old["revoked_at"] = int(time.time() * 1000)
            new = generate_keypair()
            new["agent_id"] = agent_id
            new["created_at"] = int(time.time() * 1000)
            new["revoked"] = False
            new["rotated_from"] = old.get("created_at") if old else None
            self._keys[agent_id] = new
            self._save()
            return dict(new)

    def list(self) -> list[dict]:
        """Metadata of all entries (private keys are not included)."""
        with self._lock:
            return [{k: v for k, v in kp.items() if k != "private_key_hex"} for kp in self._keys.values()]
