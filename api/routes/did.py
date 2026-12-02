"""DID creation, verification and documents."""

from flask import Blueprint, jsonify

from api.auth import protect
from api._common import json_body, message_bytes
from core.crypto.ed25519 import generate_keypair, verify_vireo_message
from core.config import config
from core.errors import DIDError
from core.identity.did import get_did_document, make_did, register_did, resolve_public_key


bp = Blueprint("did", __name__)


@bp.route("/api/v3/did/create", methods=["POST"])
@protect
def create_did():
    data = json_body()
    name = data.get("name")
    if not name:
        return jsonify({"error": "missing 'name'"}), 400

    did = make_did(name)

    public_key_hex = data.get("public_key_hex")
    private_key_hex = None
    if not public_key_hex and config.secure:
        return jsonify({
            "error": "secure mode: send your own public_key_hex",
            "hint": "generate the Ed25519 keypair client-side; the server never issues private keys",
        }), 400
    if not public_key_hex:
        kp = generate_keypair()
        public_key_hex = kp["public_key_hex"]
        private_key_hex = kp["private_key_hex"]

    try:
        register_did(did, public_key_hex, name=name, endpoint=data.get("endpoint", ""))
    except DIDError as e:
        return jsonify({"error": str(e)}), 409

    response = {
        "status": "created",
        "did": did,
        "public_key_hex": public_key_hex,
    }
    if private_key_hex:
        response["private_key_hex"] = private_key_hex
    return jsonify(response), 201


@bp.route("/api/v3/did/verify", methods=["POST"])
def verify_did():
    """
    Real DID verification:
    - If only DID given → existence check.
    - If message + signature given → cryptographic verification.
    """
    data = json_body()
    did = data.get("did")
    message = data.get("message")
    signature = data.get("signature")

    if not did:
        return jsonify({"error": "missing 'did'"}), 400

    public_key_hex = resolve_public_key(did)
    if not public_key_hex:
        return jsonify({
            "verified": False,
            "error": "DID not registered",
        }), 404

    if not message or not signature:
        return jsonify({
            "verified": True,
            "did": did,
            "public_key_hex": public_key_hex,
            "note": "existence check only (no signature provided)",
        })

    try:
        msg_bytes = message_bytes(message)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    valid, err = verify_vireo_message(public_key_hex, msg_bytes, signature)
    return jsonify({
        "verified": valid,
        "did": did,
        "error": err,
    })


@bp.route("/api/v3/did/<path:did>", methods=["GET"])
def get_did_doc(did: str):
    doc = get_did_document(did)
    if not doc:
        return jsonify({"error": "DID not found"}), 404
    return jsonify(doc)
