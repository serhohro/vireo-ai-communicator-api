"""Contract lifecycle: propose -> execute -> verify, enforced by VireoStateMachine."""

import json
import time

from flask import Blueprint, jsonify

from api.auth import protect
from api._common import json_body
from api.state import CONTRACTS, locked, SESSIONS
from core.crypto.blake2b import blake2b_256
from core.protocol.state import IllegalTransitionError, ProtocolState, VireoStateMachine


bp = Blueprint("contracts", __name__)

_PATH_TO_EXECUTE = {
    ProtocolState.PROPOSE: (ProtocolState.NEGOTIATE, ProtocolState.COMMIT, ProtocolState.EXECUTE),
    ProtocolState.NEGOTIATE: (ProtocolState.COMMIT, ProtocolState.EXECUTE),
    ProtocolState.COMMIT: (ProtocolState.EXECUTE,),
}


@bp.route("/api/v3/propose", methods=["POST"])
@protect
@locked
def propose_contract():
    data = json_body()
    contract_id = data.get("contract_id")
    if not contract_id:
        return jsonify({"error": "missing 'contract_id'"}), 400

    parties = data.get("parties", [])
    terms = data.get("terms", {})

    if not isinstance(parties, list) or len(parties) < 2:
        return jsonify({"error": "at least 2 parties required"}), 400

    if contract_id in CONTRACTS:
        return jsonify({"error": "contract_id already exists"}), 409

    CONTRACTS[contract_id] = {
        "contract_id": contract_id,
        "parties": parties,
        "terms": terms,
        "state": ProtocolState.PROPOSE.value,
        "created_at": int(time.time() * 1000),
        "evidence": None,
        "verification": None,
    }
    SESSIONS[contract_id] = VireoStateMachine(ProtocolState.PROPOSE)

    return jsonify({
        "status": "proposed",
        "contract": CONTRACTS[contract_id],
    }), 201


@bp.route("/api/v3/execute", methods=["POST"])
@protect
@locked
def execute_contract():
    data = json_body()
    contract_id = data.get("contract_id")
    if not contract_id:
        return jsonify({"error": "missing 'contract_id'"}), 400

    contract = CONTRACTS.get(contract_id)
    if not contract:
        return jsonify({"error": "contract not found"}), 404

    sm = SESSIONS.get(contract_id)
    if sm is None:
        sm = VireoStateMachine(ProtocolState.PROPOSE)
        SESSIONS[contract_id] = sm

    # Walk from wherever the contract is (PROPOSE for /propose, COMMIT after an
    # autonomous negotiation) to EXECUTE; anything else is refused by the
    # state machine (e.g. executing twice).
    path = _PATH_TO_EXECUTE.get(sm.state, (ProtocolState.EXECUTE,))
    try:
        for step in path:
            sm.transition(step)
    except IllegalTransitionError as e:
        return jsonify({
            "error": str(e),
            "current": sm.state.value,
        }), 409

    output = data.get("result", {})
    evidence = {
        "executed_at": int(time.time() * 1000),
        "executor": data.get("executor", "unknown"),
        "result_hash": blake2b_256(
            json.dumps(output, sort_keys=True).encode()
        ).hex(),
        "output": output,
    }
    contract["state"] = ProtocolState.EXECUTE.value
    contract["evidence"] = evidence

    return jsonify({
        "status": "executed",
        "contract_id": contract_id,
        "state": contract["state"],
        "evidence": evidence,
    })


@bp.route("/api/v3/verify", methods=["POST"])
@protect
@locked
def verify_contract():
    """
    Real verification:
    1. Contract must be in EXECUTE state.
    2. Evidence must exist.
    3. Contract terms must be evaluated.
    4. Transition to VERIFY → DONE or VERIFY → ESCALATED.
    """
    data = json_body()
    contract_id = data.get("contract_id")
    if not contract_id:
        return jsonify({"error": "missing 'contract_id'"}), 400

    contract = CONTRACTS.get(contract_id)
    if not contract:
        return jsonify({"error": "contract not found"}), 404

    evidence = contract.get("evidence")
    if not evidence:
        return jsonify({
            "error": "no evidence to verify",
            "hint": "call /api/v3/execute first",
        }), 400

    terms = contract.get("terms", {})
    checks = []
    all_passed = True

    if "max_tokens" in terms:
        actual = evidence.get("output", {}).get("tokens_used", 0)
        passed = actual <= terms["max_tokens"]
        checks.append({
            "check": "max_tokens",
            "expected": terms["max_tokens"],
            "actual": actual,
            "passed": passed,
        })
        all_passed &= passed

    if "timeout_sec" in terms:
        elapsed = (evidence["executed_at"] - contract["created_at"]) / 1000
        passed = elapsed <= terms["timeout_sec"]
        checks.append({
            "check": "timeout_sec",
            "expected": terms["timeout_sec"],
            "actual": elapsed,
            "passed": passed,
        })
        all_passed &= passed

    if "result_hash" in terms:
        passed = evidence["result_hash"] == terms["result_hash"]
        checks.append({
            "check": "result_hash",
            "expected": terms["result_hash"],
            "actual": evidence["result_hash"],
            "passed": passed,
        })
        all_passed &= passed

    sm = SESSIONS.get(contract_id)
    if sm is None or sm.state != ProtocolState.EXECUTE:
        return jsonify({
            "error": "contract not in EXECUTE state",
            "current": sm.state.value if sm else "unknown",
        }), 409

    try:
        sm.transition(ProtocolState.VERIFY)
        if all_passed:
            sm.transition(ProtocolState.DONE)
        else:
            sm.transition(ProtocolState.ESCALATED)
    except IllegalTransitionError as e:
        return jsonify({"error": str(e)}), 409

    verification = {
        "verified": all_passed,
        "checks": checks,
        "verified_at": int(time.time() * 1000),
        "final_state": sm.state.value,
    }
    contract["verification"] = verification
    contract["state"] = sm.state.value

    return jsonify({
        "success": True,
        "verified": all_passed,
        "contract_id": contract_id,
        "state": contract["state"],
        "checks": checks,
    })
