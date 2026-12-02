"""
Vireo Envelope Validator v3.1.
"""

from core.crypto.canonical import INTENT


BINARY_FIELDS = ("nonce", "sender_did_hash", "recipient_did_hash")

REQUIRED_FIELDS = (
    "intent", "timestamp_ms", "nonce",
    "sender_did_hash", "recipient_did_hash", "payload",
)


def validate_envelope(envelope: dict) -> tuple[bool, str | None]:
    """Basic structural validation before canonicalization."""
    if not isinstance(envelope, dict):
        return False, "envelope must be a dict"

    for f in REQUIRED_FIELDS:
        if f not in envelope:
            return False, f"missing field: {f}"

    if not isinstance(envelope["intent"], str):
        return False, "intent must be str"
    if envelope["intent"] not in INTENT:
        return False, f"unknown intent: {envelope['intent']}"

    ts = envelope["timestamp_ms"]
    if not isinstance(ts, int) or isinstance(ts, bool) or ts < 0:
        return False, "timestamp_ms must be a non-negative int"

    nonce = envelope["nonce"]
    if not isinstance(nonce, (bytes, bytearray)) or len(nonce) != 16:
        return False, f"nonce must be 16 bytes, got {len(nonce) if hasattr(nonce, '__len__') else type(nonce)}"

    for f in ("sender_did_hash", "recipient_did_hash"):
        if not isinstance(envelope[f], (bytes, bytearray)) or len(envelope[f]) != 32:
            return False, f"{f} must be 32 bytes"

    if not isinstance(envelope["payload"], dict):
        return False, "payload must be dict"

    return True, None


def decode_envelope(envelope: dict) -> dict:
    """
    Return a copy of ``envelope`` with hex-encoded binary fields decoded.

    The JSON form of an envelope (as produced by ``Agent.send`` or
    ``VireoMessage.to_dict``) carries ``nonce`` and the DID hashes as hex
    strings; canonicalization needs raw bytes. Already-binary fields are left
    untouched, so this is safe to call on either form.

    Raises:
        ValueError: if a string field is not valid hex.
    """
    if not isinstance(envelope, dict):
        return envelope
    out = dict(envelope)
    for f in BINARY_FIELDS:
        v = out.get(f)
        if isinstance(v, str):
            try:
                out[f] = bytes.fromhex(v)
            except ValueError:
                raise ValueError(f"{f} is not valid hex") from None
    return out
