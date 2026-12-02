"""Wire messages (binary or JSON envelope) and protocol constants."""

from flask import Blueprint, jsonify, request

from api._common import json_body
from core.config import config
from core.crypto.canonical import parse_wire_bytes
from core.protocol.signed_frame import FRAME_MEDIA_TYPE, decode_signed_frame
from core.protocol.nonce_manager import get_nonce_manager
from core.protocol.validator import decode_envelope
from core.protocol.verification import verify_vireo_signature, verify_wire_message
from core.version import PROTOCOL_VERSION, WIRE_VERSION


bp = Blueprint("wire", __name__)


@bp.route("/api/v3/message", methods=["POST"])
def send_message():
    """
    Receive a Vireo message. Three bindings, one verification path
    (core.protocol.verification.verify_wire_message):

      - application/vnd.vireo.signed-frame: signed frame (core.protocol.signed_frame)
      - application/octet-stream: canonical wire bytes, signature in headers
            X-Vireo-Signature:  Ed25519 signature (hex)
            X-Vireo-Sender-DID: sender DID (must hash to the header's sender hash)
      - application/json: {envelope, signature, sender_did}

    The signature is verified BEFORE the nonce is recorded, so unauthenticated
    requests cannot burn another agent's nonces. Unsigned binary messages are
    accepted only in demo mode with VIREO_ALLOW_UNSIGNED_WIRE=1.
    """
    content_type = (request.content_type or "").split(";")[0].strip().lower()

    if content_type in (FRAME_MEDIA_TYPE, "application/octet-stream"):
        data = request.get_data(cache=False)
        if content_type == FRAME_MEDIA_TYPE:
            try:
                data, sender_did, signature = decode_signed_frame(data)
            except ValueError as e:
                return jsonify({"error": f"malformed signed frame: {e}"}), 400
        else:
            signature = request.headers.get("X-Vireo-Signature", "")
            sender_did = request.headers.get("X-Vireo-Sender-DID", "")

        if signature or sender_did:
            result = verify_wire_message(data, signature, sender_did)
            if not result["valid"]:
                return jsonify({"error": result["error"]}), result["status"]
            envelope, verified = result["envelope"], True
        else:
            try:
                envelope = parse_wire_bytes(data)
            except ValueError as e:
                return jsonify({"error": f"malformed wire: {e}"}), 400
            verified = False
        if not verified and not config.unsigned_wire_allowed():
            return jsonify({
                "error": "unsigned wire message",
                "hint": "send X-Vireo-Signature and X-Vireo-Sender-DID headers, "
                        f"or a {FRAME_MEDIA_TYPE} body",
            }), 401

        nm = get_nonce_manager()
        ok, err = nm.check_and_store(
            envelope["nonce"],
            envelope["sender_did_hash"],
            envelope["timestamp_ms"],
        )
        if not ok:
            return jsonify({"error": err}), 409

        return jsonify({
            "status": "verified" if verified else "received-unsigned",
            "binding": "signed-frame" if content_type == FRAME_MEDIA_TYPE else "headers",
            "intent": envelope["intent"],
            "sender_did": sender_did or None,
            "timestamp_ms": envelope["timestamp_ms"],
            "payload": envelope["payload"],
        })

    # JSON fallback
    data = json_body()
    envelope = data.get("envelope")
    signature = data.get("signature")
    sender_did = data.get("sender_did")

    if not envelope or not signature or not sender_did:
        return jsonify({
            "error": "missing envelope/signature/sender_did",
        }), 400

    try:
        env = decode_envelope(envelope)
    except ValueError as e:
        return jsonify({"error": f"malformed envelope: {e}"}), 400

    result = verify_vireo_signature({
        "envelope": env,
        "signature": signature,
        "sender_did": sender_did,
    })

    if not result["valid"]:
        return jsonify({"error": result["error"]}), 401

    nm = get_nonce_manager()
    ok, err = nm.check_and_store(
        env["nonce"],
        env["sender_did_hash"],
        env["timestamp_ms"],
    )
    if not ok:
        return jsonify({"error": err}), 409

    return jsonify({
        "status": "verified",
        "intent": env["intent"],
        "sender_did": sender_did,
    })


@bp.route("/api/v3/protocol/version", methods=["GET"])
def protocol_version():
    return jsonify({
        "protocol": PROTOCOL_VERSION,
        "wire": hex(WIRE_VERSION),
        "wire_format": "Vireo Canonical Binary (RFC 8785 payload + 96B header)",
        "hash": "BLAKE2b-256",
        "signature": "Ed25519",
        "header_size_bytes": 96,
    })
