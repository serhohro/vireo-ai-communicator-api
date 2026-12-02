"""
Vireo core types.

The wire message itself is ``core.protocol.message.VireoMessage``; this module
only holds shared enums so that low-level modules can use them without
importing the protocol package.
"""

from enum import Enum


class Intent(str, Enum):
    """Wire-level intent (state transition request). Values match ``core.crypto.canonical.INTENT``."""
    DISCOVER  = "DISCOVER"
    PROPOSE   = "PROPOSE"
    NEGOTIATE = "NEGOTIATE"
    COMMIT    = "COMMIT"
    REJECT    = "REJECT"
    EXECUTE   = "EXECUTE"
    VERIFY    = "VERIFY"
    DONE      = "DONE"
    ESCALATED = "ESCALATED"
    CANCELLED = "CANCELLED"
    FAILED    = "FAILED"
    TIMEOUT   = "TIMEOUT"
