# 🔐 Cryptography Guide

All cryptography lives in `core` — there is exactly one implementation of
each primitive. The runnable version of every snippet below is
`python -m protocol.examples.crypto_demo`.

| Concern | Module | Primitive |
|---|---|---|
| Hashing | `core.crypto.blake2b` | BLAKE2b-256 |
| Canonical bytes | `core.crypto.canonical` | 96-byte header + RFC 8785 JCS payload |
| Signatures | `core.crypto.ed25519` | Ed25519 over BLAKE2b-256(canonical bytes) |
| Identity | `core.identity.did` | `did:vireo:<base64url(BLAKE2b-256(name))>` |
| Replay protection | `core.protocol.nonce_manager` | SQLite nonce store with TTL |
| Verification | `core.protocol.verification` | signature + sender-hash binding |

---

## Ed25519 signatures

```python
from core.crypto.ed25519 import generate_keypair, sign_vireo_message, verify_vireo_message

kp = generate_keypair()               # {"private_key_hex", "public_key_hex"}
sig = sign_vireo_message(kp["private_key_hex"], b"hello")
ok, err = verify_vireo_message(kp["public_key_hex"], b"hello", sig)   # (True, None)
```

The signature is over `BLAKE2b-256(data)`, matching the Rust and TypeScript
SDKs byte for byte (see `tests/conformance/vectors/`).

## DIDs

```python
from core.identity.did import make_did, register_did, get_did_document, parse_did

did = make_did("agent:alice")
register_did(did, kp["public_key_hex"], name="alice")
doc = get_did_document(did)           # Ed25519VerificationKey2020
parse_did(did).method                 # "vireo"
```

## Signed messages

```python
from core.protocol.message import VireoMessage
from core.protocol.verification import verify_vireo_signature

msg = VireoMessage(
    intent="PROPOSE",
    payload={"task": "train"},
    sender_did=did,
    recipient_did=make_did("agent:bob"),
).sign(kp["private_key_hex"])

wire = msg.to_wire()                  # canonical bytes (what is signed)
verify_vireo_signature(msg.to_dict()) # {"valid": True, "error": None, ...}
```

`verify_vireo_signature` rejects a message when the signature does not match,
the sender's key cannot be resolved, **or** the signed `sender_did_hash`
does not belong to the claimed `sender_did` (prevents a valid signer from
impersonating another agent).

## Replay protection

```python
from core.protocol.nonce_manager import NonceManager
from core.crypto.blake2b import did_hash

nm = NonceManager("nonces.db")
nm.check_and_store(msg.nonce, did_hash(msg.sender_did), msg.timestamp_ms)  # (True, None)
nm.check_and_store(msg.nonce, did_hash(msg.sender_did), msg.timestamp_ms)  # (False, "nonce replay detected")
```

Timestamps outside ±5 minutes (`config.MAX_CLOCK_SKEW_MS`) are rejected.

## Trust bootstrap (challenge–response)

```python
from core.identity.trust_bootstrap import get_trust_bootstrap

tb = get_trust_bootstrap()
challenge = tb.create_challenge(initiator_did, responder_did)
sig = sign_vireo_message(responder_private_key_hex, bytes.fromhex(challenge["challenge_hex"]))
tb.respond_to_challenge(challenge["challenge_hex"], responder_did, sig)  # {"trusted": True, ...}
```
