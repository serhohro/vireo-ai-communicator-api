"""Unit tests for protocol.contract (resource-invariant contracts)."""

import pytest

from protocol.contract import (
    Contract,
    Proposal,
    create_contract_with_limits,
    create_default_contract,
    create_multisig_contract,
)


class TestContract:
    def test_defaults(self):
        c = Contract()
        assert c.max_tokens is None
        assert c.required_approvals == 1
        assert c.contract_id.startswith("contract-")
        assert c.validate({"tokens": 10**9}) == (True, None)

    @pytest.mark.parametrize("field,limit,key,value,msg", [
        ("max_tokens", 100, "tokens", 101, "Token limit"),
        ("max_cost_usd", 1.0, "cost", 1.5, "Cost limit"),
        ("timeout_sec", 30, "estimated_time_sec", 31, "Time limit"),
        ("max_rounds", 3, "rounds", 4, "Round limit"),
        ("max_memory_mb", 512, "memory_mb", 513, "Memory limit"),
    ])
    def test_limits(self, field, limit, key, value, msg):
        c = Contract(**{field: limit})
        assert c.validate({key: limit}) == (True, None)
        ok, err = c.validate({key: value})
        assert not ok and msg in err

    def test_zero_limit_is_enforced(self):
        ok, _ = Contract(max_tokens=0).validate({"tokens": 1})
        assert not ok

    def test_allowed_actions(self):
        c = Contract(allowed_actions=["predict"])
        assert c.validate({"action": "predict"})[0]
        assert not c.validate({"action": "rm -rf"})[0]

    def test_multisig(self):
        c = Contract(required_approvals=2)
        assert not c.validate({"approvals": 1})[0]
        assert c.validate({"approvals": 2})[0]
        c.sign("alice", "sig-a")
        assert c.is_signed_by("alice") and not c.is_fully_signed()
        c.sign("bob", "sig-b")
        assert c.get_signed_count() == 2 and c.is_fully_signed()

    def test_json_roundtrip(self):
        c = Contract(max_tokens=10, allowed_actions=["a"], condition="x > 1")
        c.sign("alice", "sig")
        restored = Contract.from_json(c.to_json())
        assert restored.to_dict() == c.to_dict()


class TestProposal:
    def test_validates_against_contract(self):
        p = Proposal(
            id="p1", sender="a", recipient="b", task="predict cats",
            code="x" * 40, reasoning="", contract=create_default_contract(),
        )
        assert p.to_proposal_dict()["action"] == "predict"
        assert p.is_valid()

    def test_disallowed_action(self):
        p = Proposal(
            id="p1", sender="a", recipient="b", task="delete everything",
            code="", reasoning="", contract=create_default_contract(),
        )
        assert not p.is_valid()


class TestFactories:
    def test_with_limits(self):
        c = create_contract_with_limits(max_tokens=5, allowed_actions=["x"])
        assert c.max_tokens == 5 and c.allowed_actions == ["x"]

    def test_multisig_factory(self):
        assert create_multisig_contract(required_approvals=3).required_approvals == 3
