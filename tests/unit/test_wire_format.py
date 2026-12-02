"""Unit tests for the v3.1 wire format via the high-level VireoMessage."""

import pytest

from core.crypto.canonical import HEADER_SIZE, parse_wire_bytes
from core.protocol.message import VireoMessage


def _msg(intent="PROPOSE", payload=None):
    return VireoMessage(
        intent=intent,
        payload={} if payload is None else payload,
        sender_did="did:vireo:alice",
        recipient_did="did:vireo:bob",
    )


def _roundtrip(msg):
    return parse_wire_bytes(msg.to_wire())


class TestWireFormatUnit:
    def test_empty_payload(self):
        wire = _msg("DISCOVER").to_wire()
        assert len(wire) == HEADER_SIZE + 4 + len(b"{}")
        assert parse_wire_bytes(wire)["intent"] == "DISCOVER"

    def test_large_payload(self):
        payload = {"data": "x" * 1024 * 1024}
        restored = _roundtrip(_msg("EXECUTE", payload))
        assert len(restored["payload"]["data"]) == 1024 * 1024

    def test_unicode_payload(self):
        restored = _roundtrip(_msg("PROPOSE", {"message": "Привіт Vireo 🌿"}))
        assert restored["payload"]["message"] == "Привіт Vireo 🌿"

    def test_header_fields_roundtrip(self):
        msg = _msg("COMMIT", {"a": 1})
        env = _roundtrip(msg)
        assert env["timestamp_ms"] == msg.timestamp_ms
        assert env["nonce"] == msg.nonce
        assert env["sender_did_hash"] == msg.envelope["sender_did_hash"]
        assert env["recipient_did_hash"] == msg.envelope["recipient_did_hash"]

    def test_binary_payload_rejected(self):
        # Payload is RFC 8785 JSON: raw bytes must be encoded (e.g. hex) by
        # the caller, never smuggled through.
        with pytest.raises(TypeError):
            _msg("EXECUTE", {"binary": b"\x00\x01\x02\x03"}).to_wire()

    def test_unknown_intent_rejected(self):
        with pytest.raises(ValueError, match="Unknown intent"):
            _msg("PING").to_wire()

    def test_from_wire(self):
        msg = _msg("VERIFY", {"ok": True})
        restored = VireoMessage.from_wire(msg.to_wire())
        assert restored.intent == "VERIFY"
        assert restored.payload == {"ok": True}
        assert restored.nonce == msg.nonce

    def test_dict_roundtrip_preserves_canonical_bytes(self):
        msg = _msg("PROPOSE", {"k": [1, 2, 3]})
        restored = VireoMessage.from_dict(msg.to_dict())
        assert restored.canonical_bytes() == msg.canonical_bytes()


def test_intent_enum_matches_wire_codes():
    from core.crypto.canonical import INTENT, REVERSE_INTENT
    from core.types import Intent

    assert {i.value for i in Intent} == set(INTENT)
    assert len(REVERSE_INTENT) == len(INTENT)          # wire codes are unique
