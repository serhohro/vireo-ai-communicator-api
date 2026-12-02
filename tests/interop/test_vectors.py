"""
Python against the shared cross-language conformance vectors.

``tests/conformance/vectors/*.json`` is the single source of truth that the
Rust (``sdk/rust/tests/test_vectors.rs``) and TypeScript
(``sdk/typescript/tests/test_vectors.test.ts``) suites also consume. If this
test passes, Python produces the exact bytes those suites expect.

``tests/conformance/vectors_pending/`` holds vectors Python already satisfies
but the other SDKs do not yet (see each vector's description). They are kept
out of ``vectors/`` so the Rust/TS CI jobs stay green until those SDKs are fixed.
"""

import json
from pathlib import Path

import pytest

from core.crypto.blake2b import did_hash, wire_hash
from core.crypto.canonical import canonical_wire_bytes, jcs_serialize, parse_wire_bytes
from core.crypto.ed25519 import sign_vireo_message, verify_vireo_message

CONFORMANCE = Path(__file__).resolve().parents[1] / "conformance"
VECTORS_DIR = CONFORMANCE / "vectors"
VECTORS = sorted(VECTORS_DIR.glob("*.json")) + sorted((CONFORMANCE / "vectors_pending").glob("*.json"))


def _load(path):
    v = json.loads(path.read_text(encoding="utf-8"))
    f = v["input_fields"]
    envelope = {
        "intent": f["intent"],
        "timestamp_ms": f["timestamp_ms"],
        "nonce": bytes.fromhex(f["nonce_hex"]),
        "sender_did_hash": did_hash(f["sender_did"]),
        "recipient_did_hash": did_hash(f["recipient_did"]),
        "payload": f["payload"],
    }
    return v, envelope


def test_vectors_present():
    assert list(VECTORS_DIR.glob("*.json")), f"no conformance vectors in {VECTORS_DIR}"


@pytest.mark.parametrize("path", VECTORS, ids=lambda p: p.stem)
class TestConformanceVector:
    def test_canonical_bytes(self, path):
        v, env = _load(path)
        wire = canonical_wire_bytes(env)
        assert wire.hex() == v["expected_outputs"]["canonical_bytes_hex"]
        assert len(wire) == v["expected_outputs"]["canonical_bytes_len"]

    def test_wire_hash(self, path):
        v, env = _load(path)
        assert wire_hash(canonical_wire_bytes(env)).hex() == v["expected_outputs"]["wire_hash_hex"]

    def test_signature(self, path):
        v, env = _load(path)
        wire = canonical_wire_bytes(env)
        sig = sign_vireo_message(v["keys"]["private_key_hex"], wire)
        assert sig == v["expected_outputs"]["signature_hex"]
        assert verify_vireo_message(v["keys"]["public_key_hex"], wire, sig) == (True, None)

    def test_parse_roundtrip(self, path):
        v, env = _load(path)
        wire = bytes.fromhex(v["expected_outputs"]["canonical_bytes_hex"])
        parsed = parse_wire_bytes(wire)
        # Header is exact; the payload comes back in canonical (NFC, JCS) form.
        assert {k: parsed[k] for k in env if k != "payload"} == {k: env[k] for k in env if k != "payload"}
        assert parsed["payload"] == json.loads(jcs_serialize(env["payload"]))
        assert canonical_wire_bytes(parsed) == wire
