"""
Vireo cryptography demo — everything goes through ``core``.

    python -m protocol.examples.crypto_demo

Shows: Ed25519 signing, DIDs, a signed wire message with verification,
tamper detection, sender-spoofing detection, and nonce replay protection.
"""

import atexit
import os
import shutil
import tempfile

# Keep the demo from touching the repository's nonce DB / DID registry.
_TMP = tempfile.mkdtemp(prefix="vireo-demo-")
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ.setdefault("VIREO_NONCE_DB", os.path.join(_TMP, "nonces.db"))
os.environ.setdefault("VIREO_DID_REGISTRY", os.path.join(_TMP, "did_registry.json"))

from core.crypto.blake2b import did_hash  # noqa: E402
from core.crypto.ed25519 import (  # noqa: E402
    generate_keypair,
    sign_vireo_message,
    verify_vireo_message,
)
from core.identity.did import get_did_document, make_did, register_did  # noqa: E402
from core.protocol.message import VireoMessage  # noqa: E402
from core.protocol.nonce_manager import NonceManager  # noqa: E402
from core.protocol.verification import verify_vireo_signature  # noqa: E402


def section(title: str) -> None:
    print(f"\n{'=' * 60}\n{title}\n{'=' * 60}")


def ed25519_demo() -> None:
    section("Ed25519 signatures (over BLAKE2b-256 of the bytes)")
    kp = generate_keypair()
    sig = sign_vireo_message(kp["private_key_hex"], b"hello vireo")
    print(f"public key : {kp['public_key_hex']}")
    print(f"signature  : {sig[:32]}...")
    print(f"valid      : {verify_vireo_message(kp['public_key_hex'], b'hello vireo', sig)}")
    print(f"tampered   : {verify_vireo_message(kp['public_key_hex'], b'hello VIREO', sig)}")


def did_demo() -> tuple[str, dict]:
    section("DIDs")
    kp = generate_keypair()
    did = make_did("agent:alice")
    register_did(did, kp["public_key_hex"], name="alice")
    doc = get_did_document(did)
    print(f"DID        : {did}")
    print(f"key type   : {doc['publicKeys'][0]['type']}")
    return did, kp


def signed_message_demo(did: str, kp: dict) -> None:
    section("Signed wire message")
    msg = VireoMessage(
        intent="PROPOSE",
        payload={"task": "train", "price": 100},
        sender_did=did,
        recipient_did=make_did("agent:bob"),
    ).sign(kp["private_key_hex"])
    print(f"wire bytes : {len(msg.to_wire())} (96B header + 4B length + JCS payload)")
    print(f"verified   : {verify_vireo_signature(msg.to_dict())}")

    tampered = msg.to_dict()
    tampered["envelope"]["payload"]["price"] = 1
    print(f"tampered   : {verify_vireo_signature(tampered)}")

    spoofed = msg.to_dict()
    spoofed["envelope"]["sender_did_hash"] = did_hash("did:vireo:someone-else").hex()
    print(f"spoofed    : {verify_vireo_signature(spoofed)}")


def nonce_demo() -> None:
    section("Nonce replay protection")
    nm = NonceManager(os.path.join(_TMP, "replay-demo.db"))
    try:
        msg = VireoMessage(intent="DISCOVER", payload={}, sender_did="did:vireo:a",
                           recipient_did="did:vireo:b")
        sender = did_hash(msg.sender_did)
        print(f"first      : {nm.check_and_store(msg.nonce, sender, msg.timestamp_ms)}")
        print(f"replay     : {nm.check_and_store(msg.nonce, sender, msg.timestamp_ms)}")
    finally:
        nm.close()


def main() -> None:
    ed25519_demo()
    did, kp = did_demo()
    signed_message_demo(did, kp)
    nonce_demo()


if __name__ == "__main__":
    main()
