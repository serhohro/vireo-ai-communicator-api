"""Unit tests for core crypto primitives (BLAKE2b-256, Ed25519, JCS hashing)."""

import pytest

from core.crypto.blake2b import DIGEST_SIZE, blake2b_256, did_hash
from core.crypto.canonical import jcs_serialize
from core.crypto.ed25519 import (
    generate_keypair,
    sign_vireo_message,
    verify_vireo_message,
)

# RFC 8032 test vector 1 key pair (also used by the conformance vector).
RFC8032_SK = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
RFC8032_PK = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"


def hash_message(obj):
    return blake2b_256(jcs_serialize(obj))


class TestBlake2b:
    def test_digest_size(self):
        assert len(blake2b_256(b"test")) == DIGEST_SIZE == 32

    def test_deterministic(self):
        assert blake2b_256(b"test") == blake2b_256(b"test")

    def test_different_data(self):
        assert blake2b_256(b"test1") != blake2b_256(b"test2")

    def test_rejects_str(self):
        with pytest.raises(TypeError):
            blake2b_256("not bytes")

    def test_did_hash_rejects_bytes(self):
        with pytest.raises(TypeError):
            did_hash(b"did:vireo:alice")


class TestEd25519:
    def test_signature_is_deterministic(self):
        sig1 = sign_vireo_message(RFC8032_SK, b"payload")
        sig2 = sign_vireo_message(RFC8032_SK, b"payload")
        assert sig1 == sig2
        assert len(bytes.fromhex(sig1)) == 64

    def test_sign_verify_roundtrip(self):
        kp = generate_keypair()
        sig = sign_vireo_message(kp["private_key_hex"], b"data")
        assert verify_vireo_message(kp["public_key_hex"], b"data", sig) == (True, None)

    def test_wrong_key_fails(self):
        sig = sign_vireo_message(RFC8032_SK, b"data")
        other = generate_keypair()["public_key_hex"]
        ok, err = verify_vireo_message(other, b"data", sig)
        assert not ok and err

    def test_tampered_data_fails(self):
        sig = sign_vireo_message(RFC8032_SK, b"data")
        ok, _ = verify_vireo_message(RFC8032_PK, b"datA", sig)
        assert not ok

    @pytest.mark.parametrize("pk,sig,expected", [
        ("", "00" * 64, "Missing public key"),
        (RFC8032_PK, "", "Missing signature"),
        (RFC8032_PK, "zz", "Invalid signature hex"),
        (RFC8032_PK, "00" * 10, "must be 64 bytes"),
    ])
    def test_malformed_inputs(self, pk, sig, expected):
        ok, err = verify_vireo_message(pk, b"data", sig)
        assert not ok and expected in err

    def test_invalid_private_key(self):
        with pytest.raises(ValueError):
            sign_vireo_message("not-hex", b"data")


class TestCanonicalHash:
    def test_equal_messages_hash_equal(self):
        assert hash_message({"type": "COMMIT", "data": {"a": 1}}) == hash_message(
            {"type": "COMMIT", "data": {"a": 1}}
        )

    def test_key_order_irrelevant(self):
        assert hash_message({"a": 1, "b": 2}) == hash_message({"b": 2, "a": 1})
