"""LLM providers, chat, and autonomous negotiation (LLM-backed with policy fallback)."""

import time

from flask import Blueprint, jsonify

from api._common import json_body
from api.auth import protect
from api.state import AGENTS, CONTRACTS, LOCK, SESSIONS, custody
from core.config import config
from core.errors import CanonicalizationError
from core.identity.key_manager import KeyStoreLockedError
from protocol.agent import Agent
from protocol.llm_providers import PROVIDERS, LLMUnavailable, complete, describe, is_configured
from protocol.negotiation import NegotiationError, llm_decider, run_negotiation


bp = Blueprint("llm", __name__)


@bp.route("/api/providers", methods=["GET"])
def list_providers():
    out = [describe(pid) for pid in PROVIDERS]
    return jsonify({"providers": out, "count": len(out)})


@bp.route("/api/chat", methods=["POST"])
@protect
def chat():
    """
    Real provider call through protocol.llm_providers.

    - Provider not configured -> {"status": "mock"} (honest, no call made).
    - Provider configured     -> real completion; upstream failure -> 502.
    """
    data = json_body()
    model = data.get("model", "ollama")
    message = data.get("message", "")

    if not message or not isinstance(message, str):
        return jsonify({"error": "missing 'message'"}), 400
    if model not in PROVIDERS:
        return jsonify({"error": f"unknown model: {model}"}), 400

    spec = PROVIDERS[model]
    if not is_configured(model):
        hint = f"Set {spec.key_env} to enable real calls." if spec.key_env else \
            f"Start Ollama at {config.OLLAMA_URL} and pull a model."
        if spec.kind == "ollama":
            # Local provider: report the outage instead of a mock answer.
            return jsonify({"status": "error", "model": model,
                            "error": f"Ollama not reachable or no model installed. {hint}"}), 502
        return jsonify({
            "status": "mock",
            "model": model,
            "response": f"[mock] Provider '{model}' not configured. {hint}",
            "note": "This is NOT a real LLM call. Configure the API key to enable.",
        })

    try:
        result = complete(model, "You are a concise assistant for the Vireo AI-to-AI protocol.", message)
    except LLMUnavailable as e:
        return jsonify({"status": "error", "model": model, "error": str(e)}), 502
    return jsonify({
        "status": "ok",
        "model": model,
        "provider_model": result.model,
        "response": result.text,
        "usage": {"input_tokens": result.input_tokens, "output_tokens": result.output_tokens},
        "latency_ms": result.latency_ms,
    })


@bp.route("/api/llm/agent/<agent_id>/auto_negotiate", methods=["POST"])
@protect
def auto_negotiate(agent_id: str):
    """
    Autonomous negotiation between two registered agents, as real signed
    Vireo messages (see ``protocol.negotiation``): every step is Ed25519-signed
    by the sender and verified by the receiver (signature, sender-DID binding,
    nonce replay store, state machine). A committed negotiation creates a
    contract that can be executed/verified via /api/v3/execute and /api/v3/verify.

    Decision: hard limits (VIREO_MAX_COST_USD / VIREO_MAX_TOKENS_LIMIT) first;
    then the selected LLM provider if it is configured (accept / reject /
    counter, schema-validated); otherwise — or if the LLM fails — the
    deterministic policy. The response says which one decided and why.
    """
    data = json_body()
    recipient = data.get("recipient")
    task = data.get("task")
    terms = data.get("terms", {"max_tokens": 1000, "timeout_sec": 30})
    provider_id = data.get("provider")

    # Read the store under the lock; the (possibly slow) LLM call runs outside it.
    with LOCK:
        agent = AGENTS.get(agent_id)
        if not agent:
            return jsonify({"error": "agent not found"}), 404
        if not recipient or not task:
            return jsonify({"error": "missing 'recipient' and/or 'task'"}), 400
        if not isinstance(task, str) or not isinstance(terms, dict):
            return jsonify({"error": "'task' must be a string and 'terms' an object"}), 400
        if provider_id is not None and provider_id not in PROVIDERS:
            return jsonify({"error": f"unknown provider: {provider_id}"}), 400
        if recipient not in AGENTS:
            return jsonify({"error": f"recipient '{recipient}' not registered"}), 404
        if recipient == agent_id:
            return jsonify({"error": "an agent cannot negotiate with itself"}), 400
        records = {aid: dict(AGENTS[aid]) for aid in (agent_id, recipient)}

    parties = []
    for aid, record in records.items():
        try:
            held = custody().get(aid)
        except KeyStoreLockedError as e:
            return jsonify({"error": str(e)}), 503
        if not held or held["public_key_hex"] != record["public_key_hex"]:
            return jsonify({
                "error": f"agent '{aid}' holds its own private key; the server cannot sign for it",
                "hint": "register it without public_key_hex to use autonomous mode",
            }), 409
        parties.append(Agent(aid, held["private_key_hex"], held["public_key_hex"],
                             name=record["name"], did=record["did"]))
    proposer, executor = parties

    configured = bool(provider_id) and is_configured(provider_id)
    decider = llm_decider(provider_id) if configured else None
    try:
        result = run_negotiation(proposer, executor, task, terms, decider=decider)
    except CanonicalizationError as e:
        return jsonify({"error": f"terms cannot be canonicalized: {e}"}), 400
    except NegotiationError as e:
        return jsonify({"error": str(e), "transcript": e.transcript}), 409

    session_id = f"{agent_id}->{recipient}-{int(time.time() * 1000)}"
    contract = None
    with LOCK:
        SESSIONS[session_id] = proposer.sm
        if result["outcome"] == "committed":
            contract = {
                "contract_id": result["contract_id"],
                "parties": [agent_id, recipient],
                "terms": result["final_terms"],
                "task": task,
                "state": executor.sm.state.value,
                "created_at": int(time.time() * 1000),
                "negotiation": session_id,
                "decided_by": result["decision_source"],
                "evidence": None,
                "verification": None,
            }
            CONTRACTS[result["contract_id"]] = contract
            SESSIONS[result["contract_id"]] = executor.sm

    llm_info = {
        "provider": provider_id,
        "configured": configured,
        "used_for_decision": result["decision_source"] == "llm",
        **result["llm"],
    }
    if not provider_id:
        llm_info["note"] = "no provider selected: deterministic policy decided"
    elif not configured:
        spec = PROVIDERS[provider_id]
        llm_info["note"] = (f"provider not configured ({'set ' + spec.key_env if spec.key_env else 'Ollama unreachable'}): "
                            f"deterministic policy decided")
    llm_info["limits"] = {"max_cost_usd": config.MAX_COST_USD, "max_tokens": config.MAX_TOKENS_LIMIT}

    return jsonify({
        "session_id": session_id,
        "initiator": agent_id,
        "recipient": recipient,
        "task": task,
        "terms": terms,
        "decision": "commit" if result["outcome"] == "committed" else "reject",
        "executor_decision": result["decision"],
        "decision_source": result["decision_source"],
        "reason": result["reason"],
        "counter_terms": result["counter_terms"],
        "final_terms": result["final_terms"],
        "final_state": proposer.sm.state.value,
        "history": [s.value for s in proposer.sm.history],
        "outcome": result["outcome"],
        "contract_id": result["contract_id"],
        "contract": contract,
        "transcript": result["transcript"],
        "replay_check": result["replay_check"],
        "final_states": result["final_states"],
        "llm": llm_info,
    })
