"""
Vireo Python client — thin convenience layer over ``core``.

All protocol logic (wire format, signing, state machine, DIDs) lives in
``core``; this module only wires those pieces together for one agent.

Example:
    alice = VireoClient.create("alice")
    bob = VireoClient.create("bob")

    msg = alice.propose(bob.did, {"price": 100})
    bob.receive(msg)                       # bob: DISCOVER → PROPOSE
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.crypto.ed25519 import generate_keypair, verify_vireo_message
from core.errors import CryptoError
from core.identity.did import make_did, register_did, resolve_public_key
from core.protocol.message import VireoMessage
from core.protocol.state import ProtocolState, VireoStateMachine, state_for_intent
from core.types import Intent


class VireoClient:
    """One agent: identity (DID + Ed25519 keys) plus its lifecycle state."""

    def __init__(
        self,
        agent_id: str,
        private_key_hex: str,
        public_key_hex: str,
        *,
        register: bool = True,
    ):
        self.agent_id = agent_id
        self.private_key_hex = private_key_hex
        self.public_key_hex = public_key_hex
        self.did = make_did(agent_id)
        self.state_machine = VireoStateMachine()
        if register:
            register_did(self.did, public_key_hex, name=agent_id)

    @classmethod
    def create(cls, agent_id: str, **kwargs: Any) -> "VireoClient":
        """Create a client with a freshly generated Ed25519 keypair."""
        kp = generate_keypair()
        return cls(agent_id, kp["private_key_hex"], kp["public_key_hex"], **kwargs)

    # ───────────── State ─────────────

    @property
    def state(self) -> ProtocolState:
        return self.state_machine.state

    # ───────────── Outgoing ─────────────

    def send(
        self,
        intent: Intent | str,
        recipient_did: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> VireoMessage:
        """
        Build and sign a message, advancing the local state machine first.

        The transition is applied before signing so an illegal intent raises
        ``IllegalTransitionError`` without producing a signed message.
        """
        intent_value = Intent(getattr(intent, "value", intent)).value
        self.state_machine.transition(state_for_intent(intent_value))
        msg = VireoMessage(
            intent=intent_value,
            payload=dict(payload or {}),
            sender_did=self.did,
            recipient_did=recipient_did,
        )
        return msg.sign(self.private_key_hex)

    def propose(self, recipient_did: str, contract: Dict[str, Any]) -> VireoMessage:
        return self.send(Intent.PROPOSE, recipient_did, contract)

    def negotiate(self, recipient_did: str, counter: Dict[str, Any]) -> VireoMessage:
        return self.send(Intent.NEGOTIATE, recipient_did, counter)

    def commit(self, recipient_did: str, proposal_id: str) -> VireoMessage:
        return self.send(Intent.COMMIT, recipient_did, {"proposal_id": proposal_id})

    def reject(self, recipient_did: str, reason: str) -> VireoMessage:
        return self.send(Intent.REJECT, recipient_did, {"reason": reason})

    def execute(self, recipient_did: str, proposal_id: str) -> VireoMessage:
        return self.send(Intent.EXECUTE, recipient_did, {"proposal_id": proposal_id})

    def verify(
        self, recipient_did: str, proposal_id: str, result: Dict[str, Any]
    ) -> VireoMessage:
        return self.send(
            Intent.VERIFY, recipient_did, {"proposal_id": proposal_id, "result": result}
        )

    def done(self, recipient_did: str, proposal_id: str) -> VireoMessage:
        return self.send(Intent.DONE, recipient_did, {"proposal_id": proposal_id})

    def escalate(self, recipient_did: str, proposal_id: str, reason: str) -> VireoMessage:
        return self.send(
            Intent.ESCALATED, recipient_did, {"proposal_id": proposal_id, "reason": reason}
        )

    # ───────────── Incoming ─────────────

    def receive(self, message: VireoMessage) -> ProtocolState:
        """
        Verify ``message`` against the sender's registered key and apply its
        intent to the local state machine.

        Raises:
            CryptoError: unknown sender key or bad signature.
            IllegalTransitionError: intent not allowed in the current state.
        """
        public_key_hex = resolve_public_key(message.sender_did)
        if not public_key_hex:
            raise CryptoError(f"Cannot resolve public key for {message.sender_did}")
        ok, err = verify_vireo_message(
            public_key_hex, message.canonical_bytes(), message.signature_hex or ""
        )
        if not ok:
            raise CryptoError(f"Invalid signature: {err}")
        self.state_machine.transition(state_for_intent(message.intent))
        return self.state
