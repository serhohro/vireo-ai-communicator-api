"""Unit tests for envelope validation and contract validation."""

import pytest

from core.crypto.blake2b import did_hash
from core.protocol.validator import validate_envelope
from protocol.contract import Contract


def _env(**overrides):
    env = {
        "intent": "PROPOSE",
        "timestamp_ms": 1773168000000,
        "nonce": bytes(16),
        "sender_did_hash": did_hash("did:vireo:alice"),
        "recipient_did_hash": did_hash("did:vireo:bob"),
        "payload": {"contract_id": "123"},
    }
    env.update(overrides)
    return env


class TestEnvelopeValidator:
    def test_valid(self):
        assert validate_envelope(_env()) == (True, None)

    def test_not_a_dict(self):
        ok, err = validate_envelope(["nope"])
        assert not ok and "dict" in err

    @pytest.mark.parametrize("field", [
        "intent", "timestamp_ms", "nonce",
        "sender_did_hash", "recipient_did_hash", "payload",
    ])
    def test_missing_field(self, field):
        env = _env()
        del env[field]
        ok, err = validate_envelope(env)
        assert not ok and field in err

    def test_unknown_intent(self):
        ok, err = validate_envelope(_env(intent="INVALID"))
        assert not ok and "intent" in err

    def test_bool_timestamp_rejected(self):
        ok, err = validate_envelope(_env(timestamp_ms=True))
        assert not ok and "timestamp_ms" in err

    def test_bad_nonce(self):
        ok, err = validate_envelope(_env(nonce=b"short"))
        assert not ok and "nonce" in err

    def test_bad_did_hash(self):
        ok, err = validate_envelope(_env(sender_did_hash=b"\x00" * 31))
        assert not ok and "sender_did_hash" in err

    def test_payload_must_be_object(self):
        ok, err = validate_envelope(_env(payload=[1, 2]))
        assert not ok and "payload" in err


class TestContractValidation:
    def test_within_limits(self):
        contract = Contract(max_tokens=1000, max_cost_usd=1.0)
        assert contract.validate({"tokens": 500, "cost": 0.5}) == (True, None)

    def test_over_limit(self):
        ok, err = Contract(max_tokens=100).validate({"tokens": 101})
        assert not ok and "Token limit" in err
