"""
HTTP-level tests for the Flask API: every registered route is exercised.

These deliberately go through the public URLs only, so they keep passing
across internal restructuring of the ``api`` package.
"""

import uuid

import pytest

from api import create_app
from core.crypto.blake2b import did_hash
from core.crypto.ed25519 import generate_keypair, sign_vireo_message
from core.protocol.message import VireoMessage


@pytest.fixture
def app():
    from api import middleware, state

    state.reset()
    middleware._rate_limit_store.clear()
    return create_app()


@pytest.fixture
def client(app):
    return app.test_client()


def _uid(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _register(client, **extra):
    agent_id = extra.pop("id", _uid("agent"))
    r = client.post("/api/v3/agent/register", json={"id": agent_id, **extra})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


# ───────────────────────── UI / meta ─────────────────────────

class TestMeta:
    def test_home(self, client):
        body = client.get("/").get_json()
        assert body["name"] == "Vireo" and body["status"] == "running"

    def test_health(self, client):
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.get_json()["status"] == "ok"
        assert r.headers["X-Vireo-Version"]

    def test_api_docs_lists_every_route(self, client, app):
        listed = {
            line.split(None, 1)[1].replace("<id>", "<agent_id>")
            for group in client.get("/api/docs").get_json()["endpoints"].values()
            for line in group
        }
        routes = {
            r.rule.replace("<path:did>", "<did>")
            for r in app.url_map.iter_rules() if r.endpoint != "static"
        }
        assert routes == listed

    @pytest.mark.parametrize("path", ["/web", "/docs"])
    def test_html_pages(self, client, path):
        r = client.get(path)
        assert r.status_code == 200 and r.content_type.startswith("text/html")

    def test_root_serves_ui_to_browsers_and_json_to_clients(self, client):
        html = client.get("/", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
        assert html.status_code == 200 and b"Start Negotiation" in html.data
        assert client.get("/").get_json()["name"] == "Vireo"
        assert client.get("/", headers={"Accept": "*/*"}).is_json

    def test_protocol_version(self, client):
        body = client.get("/api/v3/protocol/version").get_json()
        assert body["header_size_bytes"] == 96 and body["signature"] == "Ed25519"

    def test_unknown_route_is_json_404(self, client):
        r = client.get("/nope")
        assert r.status_code == 404 and r.get_json()["error"] == "not found"

    def test_wrong_method_is_json_405(self, client):
        assert client.get("/api/v3/propose").status_code == 405

    def test_metrics(self, client):
        body = client.get("/api/v3/metrics").get_json()
        assert {"agents", "contracts", "sessions", "nonces_stored"} <= body.keys()


# ───────────────────────── Agents ─────────────────────────

class TestAgents:
    def test_register_generates_keys(self, client):
        body = _register(client)
        assert body["did"].startswith("did:vireo:")
        assert "private_key_hex" in body

    def test_register_with_own_key_does_not_echo_private(self, client):
        body = _register(client, public_key_hex=generate_keypair()["public_key_hex"])
        assert "private_key_hex" not in body

    def test_register_requires_id(self, client):
        assert client.post("/api/v3/agent/register", json={}).status_code == 400

    def test_duplicate(self, client):
        _register(client, id="dup")
        assert client.post("/api/v3/agent/register", json={"id": "dup"}).status_code == 409

    def test_list_and_status(self, client):
        a = _register(client)
        assert client.get("/api/v3/agents").get_json()["count"] == 1
        body = client.get(f"/api/v3/agent/{a['agent_id']}/status").get_json()
        assert body["state"] == "DISCOVER"
        assert client.get("/api/v3/agent/ghost/status").status_code == 404

    def test_add_capability(self, client):
        a = _register(client)
        url = f"/api/v3/agent/{a['agent_id']}/capability"
        client.post(url, json={"capability": "chat"})
        body = client.post(url, json={"capability": "chat"}).get_json()
        assert body["capabilities"] == ["chat"]
        assert client.post(url, json={}).status_code == 400
        assert client.post("/api/v3/agent/ghost/capability", json={"capability": "x"}).status_code == 404


# ───────────────────────── Contracts ─────────────────────────

class TestContracts:
    def _propose(self, client, terms=None):
        cid = _uid("c")
        r = client.post("/api/v3/propose", json={
            "contract_id": cid, "parties": ["a", "b"], "terms": terms or {},
        })
        assert r.status_code == 201
        return cid

    def test_propose_validation(self, client):
        assert client.post("/api/v3/propose", json={}).status_code == 400
        assert client.post("/api/v3/propose", json={"contract_id": "x", "parties": ["a"]}).status_code == 400
        cid = self._propose(client)
        assert client.post("/api/v3/propose", json={"contract_id": cid, "parties": ["a", "b"]}).status_code == 409

    def test_full_lifecycle_done(self, client):
        cid = self._propose(client, {"max_tokens": 100})
        r = client.post("/api/v3/execute", json={"contract_id": cid, "result": {"tokens_used": 50}})
        assert r.get_json()["state"] == "EXECUTE"
        body = client.post("/api/v3/verify", json={"contract_id": cid}).get_json()
        assert body["verified"] and body["state"] == "DONE"

    def test_failed_check_escalates(self, client):
        cid = self._propose(client, {"max_tokens": 10})
        client.post("/api/v3/execute", json={"contract_id": cid, "result": {"tokens_used": 50}})
        body = client.post("/api/v3/verify", json={"contract_id": cid}).get_json()
        assert not body["verified"] and body["state"] == "ESCALATED"

    def test_execute_twice_is_conflict(self, client):
        cid = self._propose(client)
        client.post("/api/v3/execute", json={"contract_id": cid})
        assert client.post("/api/v3/execute", json={"contract_id": cid}).status_code == 409

    def test_verify_before_execute(self, client):
        cid = self._propose(client)
        assert client.post("/api/v3/verify", json={"contract_id": cid}).status_code == 400

    @pytest.mark.parametrize("path", ["/api/v3/execute", "/api/v3/verify"])
    def test_unknown_contract(self, client, path):
        assert client.post(path, json={}).status_code == 400
        assert client.post(path, json={"contract_id": "ghost"}).status_code == 404


# ───────────────────────── Wire message ─────────────────────────

class TestMessage:
    def _signed(self, client):
        kp = generate_keypair()
        did = client.post("/api/v3/did/create", json={
            "name": _uid("sender"), "public_key_hex": kp["public_key_hex"],
        }).get_json()["did"]
        msg = VireoMessage(intent="PROPOSE", payload={"x": 1}, sender_did=did,
                           recipient_did="did:vireo:bob").sign(kp["private_key_hex"])
        return msg.to_dict()

    def test_json_verified_then_replay(self, client):
        body = self._signed(client)
        r = client.post("/api/v3/message", json=body)
        assert r.status_code == 200 and r.get_json()["status"] == "verified"
        assert client.post("/api/v3/message", json=body).status_code == 409

    def test_json_bad_signature(self, client):
        body = self._signed(client)
        body["envelope"]["payload"]["x"] = 2
        assert client.post("/api/v3/message", json=body).status_code == 401

    def test_json_spoofed_sender_hash(self, client):
        body = self._signed(client)
        body["envelope"]["sender_did_hash"] = did_hash("did:vireo:someone-else").hex()
        assert client.post("/api/v3/message", json=body).status_code == 401

    def test_json_malformed_hex(self, client):
        body = self._signed(client)
        body["envelope"]["nonce"] = "zz"
        assert client.post("/api/v3/message", json=body).status_code in (400, 401)

    def test_json_missing_fields(self, client):
        assert client.post("/api/v3/message", json={}).status_code == 400

    def _signed_wire(self, client, intent="DISCOVER", payload=None):
        kp = generate_keypair()
        did = client.post("/api/v3/did/create", json={
            "name": _uid("wire"), "public_key_hex": kp["public_key_hex"],
        }).get_json()["did"]
        msg = VireoMessage(intent=intent, payload=payload or {}, sender_did=did,
                           recipient_did="did:vireo:bob").sign(kp["private_key_hex"])
        headers = {"X-Vireo-Signature": msg.signature_hex, "X-Vireo-Sender-DID": did}
        return msg.to_wire(), headers, kp

    def _post_wire(self, client, wire, headers=None):
        return client.post("/api/v3/message", data=wire, headers=headers or {},
                           content_type="application/octet-stream")

    def test_binary_signed_then_replay(self, client):
        wire, headers, _ = self._signed_wire(client, payload={"x": 1})
        r = self._post_wire(client, wire, headers)
        assert r.status_code == 200, r.get_json()
        assert r.get_json()["status"] == "verified" and r.get_json()["payload"] == {"x": 1}
        assert self._post_wire(client, wire, headers).status_code == 409

    def test_binary_unsigned_rejected(self, client):
        wire, _, _ = self._signed_wire(client)
        r = self._post_wire(client, wire)
        assert r.status_code == 401 and "unsigned" in r.get_json()["error"]

    def test_unsigned_request_cannot_burn_a_nonce(self, client):
        # Attacker replays the victim's bytes without a valid signature first:
        # nothing may be recorded, so the genuine delivery still succeeds.
        wire, headers, _ = self._signed_wire(client)
        assert self._post_wire(client, wire).status_code == 401
        bad = dict(headers, **{"X-Vireo-Signature": "00" * 64})
        assert self._post_wire(client, wire, bad).status_code == 401
        assert self._post_wire(client, wire, headers).status_code == 200

    def test_binary_wrong_sender_did(self, client):
        wire, headers, _ = self._signed_wire(client)
        other, _, _ = self._signed_wire(client)
        spoof = dict(headers, **{"X-Vireo-Sender-DID": "did:vireo:someone-else"})
        r = self._post_wire(client, wire, spoof)
        assert r.status_code == 401 and "sender_did_hash" in r.get_json()["error"]

    def test_binary_non_canonical_rejected(self, client):
        wire, headers, _ = self._signed_wire(client, payload={"a": 1})
        # Same JSON value with insignificant whitespace: valid JSON, not canonical.
        body = b'{ "a": 1 }'
        tampered = wire[:96] + len(body).to_bytes(4, "big") + body
        assert self._post_wire(client, tampered, headers).status_code == 400

    def test_binary_unsigned_allowed_only_when_configured(self, client, monkeypatch):
        from core.config import config

        monkeypatch.setattr(config, "ALLOW_UNSIGNED_WIRE", True)
        wire, _, _ = self._signed_wire(client)
        r = self._post_wire(client, wire)
        assert r.status_code == 200 and r.get_json()["status"] == "received-unsigned"

    def test_binary_malformed(self, client):
        r = client.post("/api/v3/message", data=b"junk", content_type="application/octet-stream")
        assert r.status_code == 400


# ───────────────────────── DID / trust / crypto ─────────────────────────

class TestDID:
    def test_create_verify_document(self, client):
        assert client.post("/api/v3/did/create", json={}).status_code == 400
        created = client.post("/api/v3/did/create", json={"name": _uid("n")}).get_json()
        did = created["did"]
        assert client.post("/api/v3/did/verify", json={"did": did}).get_json()["verified"]
        sig = sign_vireo_message(created["private_key_hex"], b"hello")
        body = client.post("/api/v3/did/verify", json={"did": did, "message": "hello", "signature": sig}).get_json()
        assert body["verified"]
        assert client.get(f"/api/v3/did/{did}").get_json()["did"] == did

    def test_unknown(self, client):
        assert client.post("/api/v3/did/verify", json={}).status_code == 400
        assert client.post("/api/v3/did/verify", json={"did": "did:vireo:ghost"}).status_code == 404
        assert client.get("/api/v3/did/did:vireo:ghost").status_code == 404


class TestTrust:
    def _responder(self, client):
        created = client.post("/api/v3/did/create", json={"name": _uid("r")}).get_json()
        return created["did"], created["private_key_hex"]

    @pytest.mark.parametrize("path", ["/api/v3/trust/establish", "/api/v3/trust/challenge"])
    def test_challenge_response(self, client, path):
        did, sk = self._responder(client)
        ch = client.post(path, json={"initiator_did": "did:vireo:i", "responder_did": did}).get_json()["challenge"]
        sig = sign_vireo_message(sk, bytes.fromhex(ch["challenge_hex"]))
        r = client.post("/api/v3/trust/respond", json={
            "challenge_hex": ch["challenge_hex"], "responder_did": did, "signature": sig,
        })
        assert r.status_code == 200 and r.get_json()["trusted"]

    def test_bad_response(self, client):
        did, _ = self._responder(client)
        ch = client.post("/api/v3/trust/establish", json={"initiator_did": "did:vireo:i", "responder_did": did}).get_json()["challenge"]
        r = client.post("/api/v3/trust/respond", json={
            "challenge_hex": ch["challenge_hex"], "responder_did": did, "signature": "00" * 64,
        })
        assert r.status_code == 401

    def test_missing_fields(self, client):
        assert client.post("/api/v3/trust/establish", json={}).status_code == 400
        assert client.post("/api/v3/trust/respond", json={}).status_code == 400

    def test_one_shot(self, client):
        did, sk = self._responder(client)
        r = client.post("/api/crypto/test_trust", json={
            "initiator_did": "did:vireo:i", "responder_did": did, "responder_private_key_hex": sk,
        })
        assert r.get_json()["trusted"]
        assert client.post("/api/crypto/test_trust", json={}).status_code == 400


class TestCrypto:
    def test_generate_sign_verify(self, client):
        kp = client.post("/api/crypto/generate_keys").get_json()
        signed = client.post("/api/crypto/sign", json={"private_key_hex": kp["private_key_hex"], "message": "hi"}).get_json()
        r = client.post("/api/crypto/verify", json={
            "public_key_hex": kp["public_key_hex"], "message": "hi", "signature": signed["signature"],
        })
        assert r.status_code == 200 and r.get_json()["valid"]
        r = client.post("/api/crypto/verify", json={
            "public_key_hex": kp["public_key_hex"], "message": "ho", "signature": signed["signature"],
        })
        assert r.status_code == 401

    def test_sign_validation(self, client):
        assert client.post("/api/crypto/sign", json={"message": "x"}).status_code == 400
        assert client.post("/api/crypto/sign", json={"private_key_hex": "ab"}).status_code == 400
        assert client.post("/api/crypto/sign", json={"private_key_hex": "zz", "message": "x"}).status_code == 400
        assert client.post("/api/crypto/verify", json={}).status_code == 400


# ───────────────────────── LLM ─────────────────────────

class TestLLM:
    def test_providers(self, client):
        body = client.get("/api/providers").get_json()
        assert body["count"] == len(body["providers"]) >= 1

    def test_chat_validation(self, client):
        assert client.post("/api/chat", json={}).status_code == 400
        assert client.post("/api/chat", json={"message": "hi", "model": "nope"}).status_code == 400

    def test_chat_unconfigured_is_mock(self, client, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        body = client.post("/api/chat", json={"message": "hi", "model": "openai"}).get_json()
        assert body["status"] == "mock"

    def test_chat_ollama_unreachable(self, client, monkeypatch):
        from core.config import config
        monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")
        r = client.post("/api/chat", json={"message": "hi", "model": "ollama"})
        assert r.status_code == 502

    @pytest.mark.parametrize("terms,final", [
        ({"cost_usd": 1}, "COMMIT"),
        ({"cost_usd": 100}, "REJECTED"),
    ])
    def test_auto_negotiate(self, client, terms, final):
        a, b = _register(client), _register(client)
        r = client.post(f"/api/llm/agent/{a['agent_id']}/auto_negotiate", json={
            "recipient": b["agent_id"], "task": "t", "terms": terms,
        })
        assert r.get_json()["final_state"] == final

    def test_auto_negotiate_errors(self, client):
        a = _register(client)
        url = f"/api/llm/agent/{a['agent_id']}/auto_negotiate"
        assert client.post(url, json={}).status_code == 400
        assert client.post(url, json={"recipient": "ghost", "task": "t"}).status_code == 404
        assert client.post("/api/llm/agent/ghost/auto_negotiate", json={}).status_code == 404


# ───────────────────────── Robustness ─────────────────────────

class TestRobustness:
    @pytest.mark.parametrize("path,body", [
        ("/api/crypto/sign", {"private_key_hex": "00" * 32, "message": 123}),
        ("/api/crypto/verify", {"public_key_hex": "00" * 32, "message": ["x"], "signature": "00"}),
    ])
    def test_non_string_message_is_400(self, client, path, body):
        assert client.post(path, json=body).status_code == 400

    def test_json_array_body_is_treated_as_empty(self, client):
        assert client.post("/api/v3/agent/register", json=["id"]).status_code == 400

    def test_concurrent_registration_of_same_id(self, app):
        import threading

        codes = []

        def register():
            with app.test_client() as c:
                codes.append(c.post("/api/v3/agent/register", json={"id": "race"}).status_code)

        threads = [threading.Thread(target=register) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(codes) == [201] + [409] * 7
