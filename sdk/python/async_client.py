"""Vireo async client — runs the synchronous client in a worker thread."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from core.protocol.message import VireoMessage
from core.protocol.state import ProtocolState
from sdk.python.client import VireoClient


class AsyncVireoClient(VireoClient):
    """Async wrappers around :class:`VireoClient` (signing is CPU-bound)."""

    async def async_propose(self, recipient_did: str, contract: Dict[str, Any]) -> VireoMessage:
        return await asyncio.to_thread(self.propose, recipient_did, contract)

    async def async_commit(self, recipient_did: str, proposal_id: str) -> VireoMessage:
        return await asyncio.to_thread(self.commit, recipient_did, proposal_id)

    async def async_execute(self, recipient_did: str, proposal_id: str) -> VireoMessage:
        return await asyncio.to_thread(self.execute, recipient_did, proposal_id)

    async def async_verify(
        self, recipient_did: str, proposal_id: str, result: Dict[str, Any]
    ) -> VireoMessage:
        return await asyncio.to_thread(self.verify, recipient_did, proposal_id, result)

    async def async_receive(self, message: VireoMessage) -> ProtocolState:
        return await asyncio.to_thread(self.receive, message)
