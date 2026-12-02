"""
Vireo Signature Verification v3.1.

Replaces mock `valid: True` with real Ed25519 verification.
"""

import hmac

from core.crypto.blake2b import did_hash
from core.crypto.canonical import canonical_wire_bytes
from core.crypto.ed25519 import verify_vireo_message
from core.identity.did import resolve_public_key
from core.protocol.validator import decode_envelope, validate_envelope


def verify_vireo_signature(request_data: dict) -> dict:
    """
    Verify a signed Vireo envelope.

    request_data:
        {
            "envelope": dict,   # binary fields as bytes or hex strings
            "signature": hex str,
            "sender_did": str
        }

    Returns:
        {"valid": bool, "error": str | None, "sender_did": str | None}
    """
    signature_hex = request_data.get("signature")
    if not signature_hex:
        return {"valid": False, "error": "Missing signature", "sender_did": None}

    envelope = request_data.get("envelope")
    if not envelope:
        return {"valid": False, "error": "Missing envelope", "sender_did": None}

    sender_did = request_data.get("sender_did")
    if not sender_did:
        return {"valid": False, "error": "Missing sender_did", "sender_did": None}

    try:
        envelope = decode_envelope(envelope)
    except ValueError as e:
        return {"valid": False, "error": f"Invalid envelope: {e}", "sender_did": sender_did}

    ok, err = validate_envelope(envelope)
    if not ok:
        return {"valid": False, "error": f"Invalid envelope: {err}", "sender_did": sender_did}

    # The signed header names the sender by hash; it must match the DID whose
    # key we verify against, otherwise a valid signer could claim to be anyone.
    if not hmac.compare_digest(did_hash(sender_did), bytes(envelope["sender_did_hash"])):
        return {
            "valid": False,
            "error": "sender_did does not match envelope sender_did_hash",
            "sender_did": sender_did,
        }

    public_key_hex = resolve_public_key(sender_did)
    if not public_key_hex:
        return {
            "valid": False,
            "error": f"Cannot resolve public key for {sender_did}",
            "sender_did": sender_did,
        }

    try:
        canonical_bytes = canonical_wire_bytes(envelope)
    except (ValueError, TypeError) as e:
        return {
            "valid": False,
            "error": f"Canonical encoding failed: {e}",
            "sender_did": sender_did,
        }

    valid, verr = verify_vireo_message(public_key_hex, canonical_bytes, signature_hex)
    return {"valid": valid, "error": verr, "sender_did": sender_did}

def verify_wire_message(data: bytes, signature_hex: str, sender_did: str) -> dict:
    """
    Verify signed canonical wire bytes (any binding: HTTP headers, signed frame).

    Order matters: parse -> canonical-form check -> signature/DID binding.
    Nothing is recorded here; callers record the nonce only after success, so
    unauthenticated input can never consume another agent's nonce.

    Returns:
        {"valid": True, "envelope": {...}, "sender_did": did}  or
        {"valid": False, "error": str, "status": 400|401}
    """
    from core.crypto.canonical import parse_wire_bytes

    try:
        envelope = parse_wire_bytes(data)
    except ValueError as e:
        return {"valid": False, "error": f"malformed wire: {e}", "status": 400}
    if not signature_hex or not sender_did:
        return {"valid": False, "error": "missing signature or sender DID", "status": 401}
    try:
        canonical = canonical_wire_bytes(envelope)
    except ValueError as e:
        return {"valid": False, "error": f"payload not canonicalizable: {e}", "status": 400}
    if canonical != bytes(data):
        # The signature covers the exact bytes; requiring canonical form keeps
        # the JSON and binary bindings accepting exactly the same messages.
        return {"valid": False, "error": "wire bytes are not in canonical form", "status": 400}
    result = verify_vireo_signature({"envelope": envelope, "signature": signature_hex, "sender_did": sender_did})
    if not result["valid"]:
        return {"valid": False, "error": result["error"], "status": 401}
    return {"valid": True, "envelope": envelope, "sender_did": sender_did}
