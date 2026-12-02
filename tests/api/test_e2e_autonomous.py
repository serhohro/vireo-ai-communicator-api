"""
End-to-end: the web UI's "Autonomous AI-to-AI Communication" scenario and the
UI <-> API contract.

The HTTP calls below are exactly the ones web/index.html makes (register both
agents, then POST /api/llm/agent/<a>/auto_negotiate), followed by the
Contracts tab (execute, verify). Assertions check that the result is backed by
real signed messages, the nonce store and the state machine.
"""

import re
import uuid
from pathlib import Path

import pytest

from api import create_app
from core.crypto.blake2b import did_hash, wire_hash
from core.crypto.canonical import canonical_wire_bytes
from core.crypto.ed25519 import verify_vireo_message
from core.identity.did import resolve_public_key

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "web" / "index.html"


@pytest.fixture
def client():
    from api import middleware, state

    state.reset()
    middleware._rate_limit_store.clear()
    return create_app().test_client()


def _ids():
    tag = uuid.uuid4().hex[:6]
    return f"agent-vision-{tag}", f"agent-training-{tag}"


def _ui_start_negotiation(client, a, b, task="Create a neural network for MNIST", terms=None,
                          provider="mistral"):
    """Replicates startAutonomous() in web/index.html."""
    for agent in (a, b):
        r = client.post("/api/v3/agent/register", json={"id": agent, "name": agent})
        assert r.status_code in (201, 409)
    body = {"recipient": b, "task": task, "provider": provider}
    if terms is not None:
        body["terms"] = terms
    return client.post(f"/api/llm/agent/{a}/auto_negotiate", json=body)


def _envelope(step, sender, recipient):
    """Rebuild the envelope the transcript step describes (for independent checks)."""
    return {
        "intent": step["intent"],
        "timestamp_ms": step["timestamp_ms"],
        "nonce": bytes.fromhex(step["nonce"]),
        "sender_did_hash": did_hash(sender),
        "recipient_did_hash": did_hash(recipient),
        "payload": step["payload"],
    }


class TestAutonomousCommit:
    def test_accepting_negotiation_is_real_signed_exchange(self, client):
        a, b = _ids()
        r = _ui_start_negotiation(client, a, b, terms={"max_tokens": 1000, "cost_usd": 2.5})
        assert r.status_code == 200, r.get_json()
        res = r.get_json()

        assert res["outcome"] == "committed" and res["decision"] == "commit"
        assert [s["intent"] for s in res["transcript"]] == ["PROPOSE", "NEGOTIATE", "COMMIT"]
        assert [(s["from"], s["to"]) for s in res["transcript"]] == [(a, b), (b, a), (a, b)]
        assert all(s["verified"] for s in res["transcript"])
        assert res["final_states"] == {a: "COMMIT", b: "COMMIT"}
        assert res["final_state"] == "COMMIT"            # legacy field the UI reads

        # Distinct 16-byte nonces and 64-byte signatures on every message.
        nonces = [s["nonce"] for s in res["transcript"]]
        assert len(set(nonces)) == 3 and all(len(bytes.fromhex(n)) == 16 for n in nonces)
        assert all(len(bytes.fromhex(s["signature"])) == 64 for s in res["transcript"])

        # Replaying the first message is refused by the nonce store.
        assert res["replay_check"] == {"redelivered_step": 1, "accepted": False,
                                       "error": "nonce replay detected"}

    def test_signatures_verify_independently(self, client):
        # Rebuild each message from the transcript alone and verify it with the
        # sender's registered public key: the UI shows real signatures.
        a, b = _ids()
        res = _ui_start_negotiation(client, a, b).get_json()
        agents = {x["id"]: x for x in client.get("/api/v3/agents").get_json()["agents"]}
        for step in res["transcript"]:
            sender, recipient = agents[step["from"]], agents[step["to"]]
            wire = canonical_wire_bytes(_envelope(step, sender["did"], recipient["did"]))
            assert wire_hash(wire).hex() == step["wire_hash"]
            pub = resolve_public_key(sender["did"])
            assert pub == sender["public_key_hex"]
            assert verify_vireo_message(pub, wire, step["signature"]) == (True, None)

    def test_contract_created_then_executed_and_verified(self, client):
        a, b = _ids()
        res = _ui_start_negotiation(client, a, b, terms={"max_tokens": 1000}).get_json()
        cid = res["contract_id"]
        assert res["contract"]["state"] == "COMMIT" and res["contract"]["parties"] == [a, b]

        r = client.post("/api/v3/execute", json={"contract_id": cid, "result": {"tokens_used": 500}})
        assert r.status_code == 200 and r.get_json()["state"] == "EXECUTE"
        r = client.post("/api/v3/verify", json={"contract_id": cid})
        body = r.get_json()
        assert body["verified"] and body["state"] == "DONE"
        assert client.post("/api/v3/execute", json={"contract_id": cid}).status_code == 409

    def test_over_budget_execution_escalates(self, client):
        a, b = _ids()
        cid = _ui_start_negotiation(client, a, b, terms={"max_tokens": 100}).get_json()["contract_id"]
        client.post("/api/v3/execute", json={"contract_id": cid, "result": {"tokens_used": 500}})
        body = client.post("/api/v3/verify", json={"contract_id": cid}).get_json()
        assert not body["verified"] and body["state"] == "ESCALATED"

    def test_repeat_runs_use_fresh_conversations(self, client):
        a, b = _ids()
        first = _ui_start_negotiation(client, a, b).get_json()
        second = _ui_start_negotiation(client, a, b).get_json()
        assert first["outcome"] == second["outcome"] == "committed"
        assert first["contract_id"] != second["contract_id"]


class TestAutonomousReject:
    @pytest.mark.parametrize("terms,reason", [
        ({"cost_usd": 50}, "cost exceeds"),
        ({"max_tokens": 200_000}, "max_tokens"),
    ])
    def test_policy_rejection(self, client, terms, reason):
        a, b = _ids()
        res = _ui_start_negotiation(client, a, b, terms=terms).get_json()
        assert res["outcome"] == "rejected" and res["decision"] == "reject"
        assert reason in res["reason"]
        assert [s["intent"] for s in res["transcript"]] == ["PROPOSE", "REJECT"]
        assert res["transcript"][1]["verified"]                 # REJECT is signed + accepted too
        assert res["final_states"] == {a: "REJECTED", b: "REJECTED"}
        assert res["contract_id"] is None and res["contract"] is None
        assert res["replay_check"]["accepted"] is False


class TestAutonomousErrors:
    def test_client_held_key_cannot_be_driven(self, client):
        from core.crypto.ed25519 import generate_keypair

        a, b = _ids()
        client.post("/api/v3/agent/register",
                    json={"id": a, "public_key_hex": generate_keypair()["public_key_hex"]})
        client.post("/api/v3/agent/register", json={"id": b})
        r = client.post(f"/api/llm/agent/{a}/auto_negotiate", json={"recipient": b, "task": "t"})
        assert r.status_code == 409 and "own private key" in r.get_json()["error"]

    def test_self_negotiation(self, client):
        a, _ = _ids()
        client.post("/api/v3/agent/register", json={"id": a})
        r = client.post(f"/api/llm/agent/{a}/auto_negotiate", json={"recipient": a, "task": "t"})
        assert r.status_code == 400

    @pytest.mark.parametrize("body", [{"recipient": "x", "task": 5}, {"recipient": "x", "task": "t", "terms": [1]}])
    def test_bad_types(self, client, body):
        a, b = _ids()
        for agent in (a, b):
            client.post("/api/v3/agent/register", json={"id": agent})
        body = dict(body, recipient=b)
        assert client.post(f"/api/llm/agent/{a}/auto_negotiate", json=body).status_code == 400

    def test_uncanonicalizable_terms(self, client):
        a, b = _ids()
        r = _ui_start_negotiation(client, a, b, terms={"price": 2**60})
        assert r.status_code == 400 and "canonical" in r.get_json()["error"]

    def test_llm_provider_is_reported_honestly(self, client, monkeypatch):
        monkeypatch.delenv("MISTRAL_API_KEY", raising=False)
        a, b = _ids()
        res = _ui_start_negotiation(client, a, b, provider="mistral").get_json()
        llm = res["llm"]
        assert llm["provider"] == "mistral" and llm["configured"] is False
        assert llm["used_for_decision"] is False and "MISTRAL_API_KEY" in llm["note"]
        assert res["decision_source"] == "policy"
        assert llm["limits"] == {"max_cost_usd": 10.0, "max_tokens": 100000}


class TestIdentity:
    def test_did_takeover_blocked(self, client):
        from core.crypto.ed25519 import generate_keypair

        name = f"victim-{uuid.uuid4().hex[:6]}"
        did = client.post("/api/v3/did/create", json={"name": name}).get_json()["did"]
        attacker = generate_keypair()["public_key_hex"]
        r = client.post("/api/v3/did/create", json={"name": name, "public_key_hex": attacker})
        assert r.status_code == 409
        r = client.post("/api/v3/agent/register", json={"id": "x" + name, "did": did,
                                                        "public_key_hex": attacker})
        assert r.status_code == 409
        assert resolve_public_key(did) != attacker

    def test_reregistration_after_restart_reuses_server_key(self, client):
        from api import state

        a, _ = _ids()
        first = client.post("/api/v3/agent/register", json={"id": a}).get_json()
        assert "private_key_hex" in first and first["key_custody"] == "server"
        state.reset()                                   # simulate a restart (in-memory loss)
        again = client.post("/api/v3/agent/register", json={"id": a})
        assert again.status_code == 201
        body = again.get_json()
        assert body["public_key_hex"] == first["public_key_hex"]
        assert "private_key_hex" not in body            # never re-disclosed


class TestStatus:
    def test_status_reflects_live_state(self, client):
        before = client.get("/api/v3/status").get_json()
        a, b = _ids()
        _ui_start_negotiation(client, a, b)
        after = client.get("/api/v3/status").get_json()
        assert after["state"]["agents"] == before["state"]["agents"] + 2
        assert after["state"]["contracts"] == before["state"]["contracts"] + 1
        assert after["state"]["nonces_stored"] >= before["state"]["nonces_stored"] + 3

    def test_status_conformance_is_computed_not_claimed(self, client):
        conf = client.get("/api/v3/status").get_json()["conformance"]
        assert conf["python"]["passed"] == conf["python"]["total"] >= 2
        assert "002_jcs_numbers_unicode" in conf["rust"]["known_failing"]
        assert conf["rust"]["run_on_this_server"] is False
        assert conf["typescript"]["conformant"] is False

    def test_status_security_section(self, client):
        sec = client.get("/api/v3/status").get_json()["security"]
        assert sec["unsigned_wire_allowed"] is False
        assert sec["nonce_sync"] in ("NORMAL", "FULL", "EXTRA")
        assert sec["cors_origins"] == []


class TestSecurityHeaders:
    def test_no_cors_by_default(self, client):
        r = client.get("/api/health", headers={"Origin": "https://evil.example"})
        assert "Access-Control-Allow-Origin" not in r.headers

    def test_oversized_body_is_413_json(self, client):
        from api import create_app as factory

        app = factory()
        app.config["MAX_CONTENT_LENGTH"] = 1024
        r = app.test_client().post("/api/v3/message", data=b"x" * 4096,
                                   content_type="application/octet-stream")
        assert r.status_code == 413 and r.get_json()["error"] == "request body too large"

    def test_default_bind_is_loopback(self):
        from core.config import Config

        assert Config.HOST == __import__("os").getenv("VIREO_HOST", "127.0.0.1")


class TestUIContract:
    """Every API call in web/index.html must hit a route that exists."""

    def _ui_calls(self):
        html = INDEX.read_text(encoding="utf-8")
        calls = set(re.findall(r"(?:apiCall|fetch)\(\s*[`'\"]([^`'\"]+)[`'\"]", html))
        assert calls, "no API calls found in index.html"
        return calls

    def test_every_ui_endpoint_exists(self, client):
        app = client.application
        adapter = app.url_map.bind("localhost")
        missing = []
        for url in self._ui_calls():
            path = re.sub(r"\$\{[^}]+\}", "x", url)          # template params -> placeholder
            try:
                adapter.match(path, method="POST")
            except Exception:
                try:
                    adapter.match(path, method="GET")
                except Exception:
                    missing.append(url)
        assert not missing, missing

    def test_no_hardcoded_test_counts_in_ui(self):
        html = INDEX.read_text(encoding="utf-8")
        assert not re.search(r"\d+/\d+ (Python|Rust|TypeScript)", html)
        assert "/api/v3/status" in html
