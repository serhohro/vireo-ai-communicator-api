"""
Vireo version constants — the single source of truth.

Everything else (package ``__version__``, wire header, HTTP headers, health
endpoints) imports from here. This module must stay dependency-free.

- ``__version__``       Python implementation release (semver).
- ``PROTOCOL_VERSION``  protocol semantics implemented ("major.minor").
- ``WIRE_VERSION``      uint16 written into the wire header. Changing it
                        changes every canonical byte string and breaks
                        cross-language conformance — bump deliberately.
"""

__version__ = "3.1.0"

PROTOCOL_VERSION = "3.1"
WIRE_VERSION = 0x0301
WIRE_VERSION_STRING = "v3.1"
WIRE_VERSION_HEX = f"0x{WIRE_VERSION:04x}"   # "0x0301"
