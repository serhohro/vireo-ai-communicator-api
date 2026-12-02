"""
Signed frame: a transport-agnostic container for a signed Vireo message.

The v3.1 wire format (96-byte header + JCS payload) has no signature field,
and adding one would change every canonical byte string and break the
cross-language conformance vectors. Instead the signature travels *next to*
the unchanged canonical bytes:

* HTTP binding: ``X-Vireo-Signature`` / ``X-Vireo-Sender-DID`` headers on a
  ``application/octet-stream`` body (the canonical bytes).
* Any transport (Redis, WebSocket, files, ...): a signed frame, media type
  ``application/vnd.vireo.signed-frame``::

      "VSIG"            4 B   magic
      frame version     1 B   = 1
      DID length        2 B   uint16 BE (1..1024)
      sender DID        var   UTF-8
      signature        64 B   Ed25519 over BLAKE2b-256(canonical bytes)
      canonical bytes   var   the v3.1 wire message, byte-for-byte

Both bindings are verified by the same function,
``core.protocol.verification.verify_wire_message``.
"""

import struct

from core.errors import WireFormatError

FRAME_MAGIC = b"VSIG"
FRAME_VERSION = 1
FRAME_MEDIA_TYPE = "application/vnd.vireo.signed-frame"
MAX_DID_BYTES = 1024
_SIG_BYTES = 64
_PREFIX = struct.Struct(">4sBH")


def encode_signed_frame(canonical: bytes, sender_did: str, signature_hex: str) -> bytes:
    did = sender_did.encode("utf-8")
    if not 0 < len(did) <= MAX_DID_BYTES:
        raise ValueError(f"sender DID must be 1..{MAX_DID_BYTES} bytes of UTF-8")
    sig = bytes.fromhex(signature_hex)
    if len(sig) != _SIG_BYTES:
        raise ValueError("signature must be 64 bytes")
    return _PREFIX.pack(FRAME_MAGIC, FRAME_VERSION, len(did)) + did + sig + bytes(canonical)


def decode_signed_frame(data: bytes) -> tuple[bytes, str, str]:
    """Return (canonical_bytes, sender_did, signature_hex). Does NOT verify."""
    data = bytes(data)
    if len(data) < _PREFIX.size:
        raise WireFormatError("signed frame too short")
    magic, version, did_len = _PREFIX.unpack_from(data)
    if magic != FRAME_MAGIC:
        raise WireFormatError(f"bad signed-frame magic: {magic!r}")
    if version != FRAME_VERSION:
        raise WireFormatError(f"unsupported signed-frame version: {version}")
    if not 0 < did_len <= MAX_DID_BYTES:
        raise WireFormatError("invalid sender DID length")
    start = _PREFIX.size
    did_end = start + did_len
    sig_end = did_end + _SIG_BYTES
    if len(data) < sig_end:
        raise WireFormatError("truncated signed frame")
    try:
        did = data[start:did_end].decode("utf-8")
    except UnicodeDecodeError:
        raise WireFormatError("sender DID is not UTF-8") from None
    return data[sig_end:], did, data[did_end:sig_end].hex()
