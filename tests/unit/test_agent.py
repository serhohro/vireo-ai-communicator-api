"""Unit tests for protocol.agent.Agent (signing, verification, replay, state)."""

import uuid

import pytest

from core.crypto.blake2b import did_hash
from core.crypto.ed25519 import generate_keypair
from core.protocol.message import VireoMessage
from protocol.agent import Agent


def _agent(prefix="agent"):
    kp = generate_keypair()
    # make_did() derives the DID from the name, so keep names unique per test.
    name = f"{prefix}-{uuid.uuid4().hex[:8]}"
    return Agent(name, kp["private_key_hex"], kp["public_key_hex"], name=name)


@pytest.fixture
def alice():
    return _agent("alice")


@pytest.fixture
def bob():
    return _agent("bob")


class TestAgentBasics:
    def test_creation(self, alice):
        assert alice.did.startswith("did:vireo:")
        assert alice.state_info()["state"] == "DISCOVER"
        assert alice.capabilities == []

    def test_capabilities_deduplicated(self, alice):
        for cap in ("chat", "execute", "chat"):
            alice.add_capability(cap)
        assert alice.capabilities == ["chat", "execute"]

    def test_send_shape(self, alice, bob):
        msg = alice.send("PROPOSE", {"x": 1}, bob.did)
        assert msg["sender_did"] == alice.did
        assert len(bytes.fromhex(msg["signature"])) == 64
        env = msg["envelope"]
        assert env["intent"] == "PROPOSE"
        assert len(bytes.fromhex(env["nonce"])) == 16


class TestAgentExchange:
    def test_receive_propose(self, alice, bob):
        res = bob.receive(alice.propose(bob.did, {"price": 100}, "analyze"))
        assert res["accepted"], res
        assert res["state"] == "PROPOSE"
        assert res["payload"]["terms"] == {"price": 100}

    def test_full_lifecycle(self, alice, bob):
        assert bob.receive(alice.propose(bob.did, {}, "task"))["accepted"]
        for intent in ("NEGOTIATE", "COMMIT", "EXECUTE", "VERIFY", "DONE"):
            res = bob.receive(alice.send(intent, {}, bob.did))
            assert res["accepted"], (intent, res)
            assert res["state"] == intent
        assert bob.state_info()["is_terminal"]

    def test_reject_maps_to_rejected_state(self, alice, bob):
        bob.receive(alice.propose(bob.did, {}, "task"))
        res = bob.receive(alice.send("REJECT", {"reason": "too expensive"}, bob.did))
        assert res["accepted"], res
        assert res["state"] == "REJECTED"

    def test_escalation(self, alice, bob):
        bob.receive(alice.propose(bob.did, {}, "task"))
        for intent in ("NEGOTIATE", "COMMIT", "EXECUTE", "VERIFY", "ESCALATED", "DONE"):
            assert bob.receive(alice.send(intent, {}, bob.did))["accepted"], intent
        assert bob.state_info()["state"] == "DONE"


class TestAgentRejections:
    def test_tampered_payload(self, alice, bob):
        msg = alice.propose(bob.did, {"price": 100}, "task")
        msg["envelope"]["payload"]["terms"]["price"] = 1
        res = bob.receive(msg)
        assert not res["accepted"]
        assert "Signature" in res["error"]
        assert bob.state_info()["state"] == "DISCOVER"

    def test_spoofed_sender_did(self, alice, bob):
        # Mallory signs a header that names Alice as sender: the claimed
        # sender_did (Mallory, valid key) must not override the signed hash.
        mallory = _agent("mallory")
        env = mallory.build_envelope("PROPOSE", {}, bob.did)
        env["sender_did_hash"] = did_hash(alice.did)
        msg = {
            "envelope": {**env, **{k: env[k].hex() for k in ("nonce", "sender_did_hash", "recipient_did_hash")}},
            "signature": mallory.sign_envelope(env),
            "sender_did": mallory.did,
        }
        res = bob.receive(msg)
        assert not res["accepted"] and "sender_did_hash" in res["error"]

    def test_unregistered_sender(self, bob):
        kp = generate_keypair()
        ghost = VireoMessage(
            intent="PROPOSE", payload={},
            sender_did="did:vireo:ghost", recipient_did=bob.did,
        ).sign(kp["private_key_hex"])
        res = bob.receive(ghost.to_dict())
        assert not res["accepted"] and "resolve" in res["error"]

    def test_replay(self, alice, bob):
        msg = alice.propose(bob.did, {}, "task")
        assert bob.receive(msg)["accepted"]
        res = bob.receive(msg)
        assert not res["accepted"] and "replay" in res["error"]

    def test_illegal_transition(self, alice, bob):
        res = bob.receive(alice.send("DONE", {}, bob.did))
        assert not res["accepted"] and "transition" in res["error"]


class TestAgentPolicy:
    @pytest.mark.parametrize("terms,decision", [
        ({"cost_usd": 5}, "accept"),
        ({"cost_usd": 50}, "reject"),
        ({"max_tokens": 200_000}, "reject"),
        ({}, "accept"),
    ])
    def test_evaluate_proposal(self, alice, terms, decision):
        assert alice.evaluate_proposal(terms)[0] == decision

    def test_cleanup_pending(self, alice, bob):
        alice.propose(bob.did, {}, "old")
        alice.propose(bob.did, {}, "new")
        assert alice.cleanup_pending(max_age_sec=3600) == 0
        assert alice.cleanup_pending(max_age_sec=-1) == 2
