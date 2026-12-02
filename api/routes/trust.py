"""Challenge-response trust bootstrap."""

from flask import Blueprint, jsonify

from api.auth import protect
from api._common import json_body
from core.identity.trust_bootstrap import get_trust_bootstrap


bp = Blueprint("trust", __name__)


@bp.route("/api/v3/trust/establish", methods=["POST"])
@protect
def establish_trust():
    """
    Creates a challenge. Caller must POST to /api/v3/trust/respond
    with a signature over the challenge bytes.
    """
    data = json_body()
    initiator_did = data.get("initiator_did") or data.get("agent_a")
    responder_did = data.get("responder_did") or data.get("agent_b")

    if not initiator_did or not responder_did:
        return jsonify({
            "error": "missing initiator_did/responder_did",
        }), 400

    tb = get_trust_bootstrap()
    challenge = tb.create_challenge(initiator_did, responder_did)
    return jsonify({
        "status": "challenge_created",
        "challenge": challenge,
        "next": "POST /api/v3/trust/respond with signature over challenge bytes",
    })


@bp.route("/api/v3/trust/challenge", methods=["POST"])
@protect
def trust_challenge():
    return establish_trust()


@bp.route("/api/v3/trust/respond", methods=["POST"])
def trust_respond():
    data = json_body()
    challenge_hex = data.get("challenge_hex")
    responder_did = data.get("responder_did")
    signature_hex = data.get("signature")

    if not all([challenge_hex, responder_did, signature_hex]):
        return jsonify({
            "error": "missing challenge_hex/responder_did/signature",
        }), 400

    tb = get_trust_bootstrap()
    result = tb.respond_to_challenge(challenge_hex, responder_did, signature_hex)
    status = 200 if result.get("trusted") else 401
    return jsonify(result), status
