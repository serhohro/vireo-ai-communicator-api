"""
Vireo Agent SDK — JSON-friendly facade over :class:`protocol.agent.Agent`.

Messages are exchanged as the dicts produced by ``Agent.send`` (hex-encoded
envelope + signature + sender DID), which is what the HTTP API accepts.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.crypto.ed25519 import generate_keypair
from protocol.agent import Agent


class AgentSDK:
    def __init__(
        self,
        agent_id: str,
        private_key_hex: str,
        public_key_hex: str,
        name: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
    ):
        self.agent = Agent(agent_id, private_key_hex, public_key_hex, name)
        for cap in capabilities or []:
            self.agent.add_capability(cap)

    @classmethod
    def create(cls, agent_id: str, **kwargs: Any) -> "AgentSDK":
        kp = generate_keypair()
        return cls(agent_id, kp["private_key_hex"], kp["public_key_hex"], **kwargs)

    @property
    def did(self) -> str:
        return self.agent.did

    def propose(self, recipient_did: str, terms: Dict[str, Any], task: str) -> Dict[str, Any]:
        return self.agent.propose(recipient_did, terms, task)

    def send(self, intent: str, recipient_did: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.agent.send(intent, payload, recipient_did)

    def receive(self, message: Dict[str, Any]) -> Dict[str, Any]:
        return self.agent.receive(message)

    def get_state(self) -> str:
        return self.agent.sm.state.value
