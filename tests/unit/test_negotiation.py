"""Unit tests for protocol.negotiation and the identity changes it relies on."""

import os
import uuid

import pytest

from core.crypto.ed25519 import generate_keypair
from core.errors import DIDError, IllegalTransitionError
from core.identity.did import make_did, register_did, resolve_public_key
from core.identity.key_manager import KeyManager
from protocol.agent import Agent
from protocol.negotiation import NegotiationError, run_negotiation


def _agent(prefix):
    kp = generate_keypair()
    name = f"{prefix}-{uuid.uuid4().hex[:8]}"
    return Agent(name, kp["private_key_hex"], kp["public_key_hex"], name=name)


class TestRunNegotiation:
    def test_commit_path(self):
        a, b = _agent("a"), _agent("b")
        res = run_negotiation(a, b, "task", {"cost_usd": 1})
        assert res["outcome"] == "committed" and res["contract_id"].startswith("contract-")
        assert [s["intent"] for s in res["transcript"]] == ["PROPOSE", "NEGOTIATE", "COMMIT"]
        assert res["history"][a.id] == ["DISCOVER", "PROPOSE", "NEGOTIATE", "COMMIT"]
        assert res["history"][b.id] == ["DISCOVER", "PROPOSE", "NEGOTIATE", "COMMIT"]
        assert res["replay_check"]["accepted"] is False

    def test_reject_path(self):
        a, b = _agent("a"), _agent("b")
        res = run_negotiation(a, b, "task", {"cost_usd": 11})
        assert res["outcome"] == "rejected" and res["contract_id"] is None
        assert res["final_states"] == {a.id: "REJECTED", b.id: "REJECTED"}

    def test_explicit_contract_id(self):
        res = run_negotiation(_agent("a"), _agent("b"), "t", {}, contract_id="c-42")
        assert res["contract_id"] == "c-42"

    def test_sender_cannot_emit_illegal_intent(self):
        a, b = _agent("a"), _agent("b")
        run_negotiation(a, b, "t", {})          # both now at COMMIT
        with pytest.raises(IllegalTransitionError):
            run_negotiation(a, b, "t", {})      # COMMIT -> PROPOSE is illegal for the sender

    def test_receiver_refusal_raises_with_transcript(self):
        a, b = _agent("a"), _agent("b")
        b.sm.transition(b.sm.state.__class__.PROPOSE)   # b is out of sync: PROPOSE -> PROPOSE illegal
        with pytest.raises(NegotiationError) as exc:
            run_negotiation(a, b, "t", {})
        assert exc.value.transcript[-1]["verified"] is False
        assert "transition" in exc.value.transcript[-1]["error"]

    def test_unknown_receiver_key_is_refused(self):
        a, b = _agent("a"), _agent("b")
        a.did = "did:vireo:unregistered-" + uuid.uuid4().hex   # signature can't be resolved
        with pytest.raises(NegotiationError, match="resolve"):
            run_negotiation(a, b, "t", {})


class TestDIDRegistryTakeover:
    def test_same_key_reregistration_allowed(self):
        did = make_did(f"n-{uuid.uuid4().hex}")
        pk = generate_keypair()["public_key_hex"]
        first = register_did(did, pk, name="x")
        second = register_did(did, pk.upper(), name="x", endpoint="https://e")
        assert second["endpoint"] == "https://e"
        assert second["registered_at"] == first["registered_at"]

    def test_different_key_rejected(self):
        did = make_did(f"n-{uuid.uuid4().hex}")
        pk = generate_keypair()["public_key_hex"]
        register_did(did, pk)
        with pytest.raises(DIDError):
            register_did(did, generate_keypair()["public_key_hex"])
        assert resolve_public_key(did) == pk

    def test_explicit_rotation(self):
        did = make_did(f"n-{uuid.uuid4().hex}")
        register_did(did, generate_keypair()["public_key_hex"])
        new = generate_keypair()["public_key_hex"]
        register_did(did, new, replace_key=True)
        assert resolve_public_key(did) == new

    def test_agent_with_explicit_did_does_not_register_name_did(self):
        kp = generate_keypair()
        name = f"named-{uuid.uuid4().hex}"
        custom = f"did:vireo:custom-{uuid.uuid4().hex}"
        agent = Agent(name, kp["private_key_hex"], kp["public_key_hex"], name=name, did=custom)
        assert agent.did == custom and resolve_public_key(custom) == kp["public_key_hex"]
        assert resolve_public_key(make_did(name)) is None


class TestKeyManagerStore:
    def test_store_persists(self, tmp_path):
        path = tmp_path / "sub" / "keys.json"
        KeyManager(str(path)).store("a", {"private_key_hex": "00" * 32, "public_key_hex": "11" * 32})
        assert KeyManager(str(path)).get("a")["public_key_hex"] == "11" * 32

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
    def test_store_file_is_owner_only(self, tmp_path):
        path = tmp_path / "keys.json"
        KeyManager(str(path)).store("a", {"private_key_hex": "00" * 32, "public_key_hex": "11" * 32})
        assert (path.stat().st_mode & 0o077) == 0
