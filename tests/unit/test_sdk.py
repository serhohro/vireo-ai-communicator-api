"""Unit tests for the Python SDK (sdk.python)."""

import asyncio
import uuid

import pytest

from core.errors import CryptoError, IllegalTransitionError
from core.protocol.state import ProtocolState as S
from sdk.python import AgentSDK, AsyncVireoClient, VireoClient


def _name(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def pair():
    return VireoClient.create(_name("alice")), VireoClient.create(_name("bob"))


class TestVireoClient:
    def test_full_lifecycle_both_sides(self, pair):
        alice, bob = pair
        steps = [
            (alice, bob, lambda c, to: c.propose(to, {"price": 100}), S.PROPOSE),
            (bob, alice, lambda c, to: c.negotiate(to, {"price": 90}), S.NEGOTIATE),
            (alice, bob, lambda c, to: c.commit(to, "p1"), S.COMMIT),
            (bob, alice, lambda c, to: c.execute(to, "p1"), S.EXECUTE),
            (bob, alice, lambda c, to: c.verify(to, "p1", {"ok": True}), S.VERIFY),
            (alice, bob, lambda c, to: c.done(to, "p1"), S.DONE),
        ]
        for sender, receiver, action, expected in steps:
            msg = action(sender, receiver.did)
            assert sender.state == expected
            assert receiver.receive(msg) == expected

    def test_reject(self, pair):
        alice, bob = pair
        bob.receive(alice.propose(bob.did, {}))
        assert alice.receive(bob.reject(alice.did, "no")) == S.REJECTED

    def test_escalate(self, pair):
        alice, bob = pair
        for step in ("propose", "negotiate", "commit", "execute"):
            arg = {} if step in ("propose", "negotiate") else "p1"
            bob.receive(getattr(alice, step)(bob.did, arg))
        bob.receive(alice.verify(bob.did, "p1", {"ok": False}))
        assert bob.receive(alice.escalate(bob.did, "p1", "mismatch")) == S.ESCALATED

    def test_illegal_send_produces_no_message(self, pair):
        alice, bob = pair
        with pytest.raises(IllegalTransitionError):
            alice.done(bob.did, "p1")
        assert alice.state == S.DISCOVER

    def test_tampered_message(self, pair):
        alice, bob = pair
        msg = alice.propose(bob.did, {"price": 100})
        msg.payload["price"] = 1
        with pytest.raises(CryptoError, match="signature"):
            bob.receive(msg)
        assert bob.state == S.DISCOVER

    def test_unregistered_sender(self):
        ghost = VireoClient.create(_name("ghost"), register=False)
        bob = VireoClient.create(_name("bob"))
        with pytest.raises(CryptoError, match="resolve"):
            bob.receive(ghost.propose(bob.did, {}))


class TestAsyncClient:
    def test_async_roundtrip(self):
        async def run():
            alice = AsyncVireoClient.create(_name("alice"))
            bob = AsyncVireoClient.create(_name("bob"))
            msg = await alice.async_propose(bob.did, {"x": 1})
            return await bob.async_receive(msg)

        assert asyncio.run(run()) == S.PROPOSE


class TestAgentSDK:
    def test_propose_receive(self):
        alice = AgentSDK.create(_name("alice"), capabilities=["chat", "chat"])
        bob = AgentSDK.create(_name("bob"))
        assert alice.agent.capabilities == ["chat"]
        res = bob.receive(alice.propose(bob.did, {"price": 1}, "task"))
        assert res["accepted"] and bob.get_state() == "PROPOSE"
