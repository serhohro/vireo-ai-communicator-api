"""Ed25519 helpers. Demo endpoints: they generate or accept private keys over HTTP."""

from flask import Blueprint, jsonify

from api.auth import demo_only
from api._common import json_body, message_bytes
from core.crypto.blake2b import blake2b_256
from core.crypto.ed25519 import generate_keypair, sign_vireo_message, verify_vireo_message
from core.identity.trust_bootstrap import get_trust_bootstrap


bp = Blueprint("crypto", __name__)


@bp.route("/api/crypto/generate_keys", methods=["POST"])
@demo_only
def generate_keys():
    kp = generate_keypair()
    return jsonify({
        "status": "ok",
        "private_key_hex": kp["private_key_hex"],
        "public_key_hex": kp["public_key_hex"],
        "warning": "Store the private key securely. It will NOT be shown again.",
    })


@bp.route("/api/crypto/sign", methods=["POST"])
@demo_only
def sign_message():
    """
    Sign a message using a provided private key.

    IMPORTANT: private_key_hex must be provided in the request.
    This endpoint does NOT generate a new keypair.
    """
    data = json_body()
    private_key_hex = data.get("private_key_hex")
    message = data.get("message")

    if not private_key_hex:
        return jsonify({"error": "missing 'private_key_hex'"}), 400
    if not message:
        return jsonify({"error": "missing 'message'"}), 400

    try:
        msg_bytes = message_bytes(message)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    try:
        signature = sign_vireo_message(private_key_hex, msg_bytes)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    return jsonify({
        "status": "signed",
        "signature": signature,
        "hash": blake2b_256(msg_bytes).hex(),
    })


@bp.route("/api/crypto/verify", methods=["POST"])
def verify_signature():
    """
    Real Ed25519 verification.
    Replaces the previous mock that returned valid: True unconditionally.
    """
    data = json_body()
    public_key_hex = data.get("public_key_hex")
    message = data.get("message")
    signature = data.get("signature")

    if not all([public_key_hex, message, signature]):
        return jsonify({
            "valid": False,
            "error": "missing public_key_hex/message/signature",
        }), 400

    try:
        msg_bytes = message_bytes(message)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    valid, err = verify_vireo_message(public_key_hex, msg_bytes, signature)
    status = 200 if valid else 401
    return jsonify({
        "valid": valid,
        "error": err,
        "message": (
            "Signature verified successfully"
            if valid
            else "Signature verification failed"
        ),
    }), status


@bp.route("/api/crypto/test_trust", methods=["POST"])
@demo_only
def test_trust():
    """Convenience: full challenge-response round-trip in one call."""
    data = json_body()
    initiator_did = data.get("initiator_did")
    responder_did = data.get("responder_did")
    responder_private_key_hex = data.get("responder_private_key_hex")

    if not all([initiator_did, responder_did, responder_private_key_hex]):
        return jsonify({"error": "missing required fields"}), 400

    tb = get_trust_bootstrap()
    challenge = tb.create_challenge(initiator_did, responder_did)
    challenge_bytes = bytes.fromhex(challenge["challenge_hex"])
    signature = sign_vireo_message(responder_private_key_hex, challenge_bytes)
    result = tb.respond_to_challenge(
        challenge["challenge_hex"], responder_did, signature
    )
    return jsonify(result)
