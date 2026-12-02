"""
Security modes (demo vs secure), API-key authentication, private-key handling,
encrypted server key store, and the signed binary bindings.
"""

import json
import uuid

import pytest

from api import create_app
from core.config import config
from core.crypto.ed25519 import generate_keypair
from core.identity.key_manager import KeyManager, KeyStoreError, KeyStoreLockedError
from core.protocol.message import VireoMessage
from core.protocol.signed_frame import FRAME_MEDIA_TYPE, decode_signed_frame, encode_signed_frame


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    from api import middleware, state

    monkeypatch.setattr(config, "API_KEYS_PATH", str(tmp_path / "api_keys.json"))
    monkeypatch.setattr(config, "KEY_STORE_PATH", str(tmp_path / "keys.json"))
    monkeypatch.setattr(config, "KEYSTORE_PASSPHRASE", "")
    state.reset()
    state.reset_custody()
    middleware._rate_limit_store.clear()
    yield tmp_path
    state.reset_custody()


@pytest.fixture
def secure(isolated, monkeypatch):
    monkeypatch.setattr(config, "SECURITY_MODE", "secure")
    monkeypatch.setattr(config, "KEYSTORE_PASSPHRASE", "correct horse battery staple")
    return isolated


@pytest.fixture
def client():
    return create_app().test_client()


@pytest.fixture
def api_key(secure):
    from api.auth import create_api_key

    return create_api_key("test-admin")["api_key"]


def _uid(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


PROTECTED = [
    ("/api/v3/agent/register", {"id": "x"}),
    ("/api/v3/propose", {"contract_id": "c", "parties": ["a", "b"]}),
    ("/api/v3/execute", {"contract_id": "c"}),
    ("/api/v3/verify", {"contract_id": "c"}),
    ("/api/v3/did/create", {"name": "n"}),
    ("/api/v3/trust/establish", {"initiator_did": "a", "responder_did": "b"}),
    ("/api/chat", {"message": "hi"}),
    ("/api/llm/agent/x/auto_negotiate", {"recipient": "y", "task": "t"}),
]
DEMO_ONLY = ["/api/crypto/generate_keys", "/api/crypto/sign", "/api/crypto/test_trust"]


class TestModeConfig:
    def test_invalid_mode_rejected(self, isolated, monkeypatch):
        monkeypatch.setattr(config, "SECURITY_MODE", "insecure")
        with pytest.raises(ValueError, match="VIREO_SECURITY_MODE"):
            create_app()

    def test_status_reports_mode(self, secure, client):
        sec = client.get("/api/v3/status").get_json()["security"]
        assert sec["mode"] == "secure" and sec["demo_endpoints_enabled"] is False
        assert sec["keystore_encrypted"] is True and sec["api_keys_configured"] is False


class TestSecureModeAuth:
    @pytest.mark.parametrize("path,body", PROTECTED)
    def test_protected_without_key_is_401(self, secure, client, path, body):
        r = client.post(path, json=body)
        assert r.status_code == 401 and "API key" in r.get_json()["error"]

    @pytest.mark.parametrize("header", [
        {"Authorization": "Bearer " + "x" * 40},          # the old fake-JWT bypass
        {"X-API-Key": "vireo_not-a-real-key"},
    ])
    def test_forged_credentials_rejected(self, secure, client, header):
        r = client.post("/api/v3/agent/register", json={"id": "x"}, headers=header)
        assert r.status_code == 401

    @pytest.mark.parametrize("make_header", [
        lambda k: {"X-API-Key": k},
        lambda k: {"Authorization": f"Bearer {k}"},
    ])
    def test_valid_key_accepted(self, client, api_key, make_header):
        r = client.post("/api/v3/agent/register", json={"id": _uid("a")}, headers=make_header(api_key))
        assert r.status_code == 201

    def test_revoked_key_rejected(self, client, api_key):
        from api.auth import list_api_keys, revoke_api_key

        assert revoke_api_key(list_api_keys()[0]["key_id"])
        r = client.post("/api/v3/agent/register", json={"id": "x"}, headers={"X-API-Key": api_key})
        assert r.status_code == 401

    def test_expired_key_rejected(self, client, secure):
        from api import auth

        key = auth.create_api_key("old")["api_key"]
        data = json.loads(open(config.API_KEYS_PATH, encoding="utf-8").read())
        for rec in data.values():
            rec["expires_at"] = "2000-01-01T00:00:00+00:00"
        open(config.API_KEYS_PATH, "w", encoding="utf-8").write(json.dumps(data))
        assert client.post("/api/v3/propose", json={}, headers={"X-API-Key": key}).status_code == 401

    def test_key_store_holds_only_hashes(self, api_key):
        raw = open(config.API_KEYS_PATH, encoding="utf-8").read()
        assert api_key not in raw and api_key[6:] not in raw

    @pytest.mark.parametrize("path", ["/api/health", "/api/v3/status", "/api/v3/agents", "/api/docs"])
    def test_read_only_endpoints_stay_public(self, secure, client, path):
        assert client.get(path).status_code == 200


class TestDemoOnlyEndpoints:
    @pytest.mark.parametrize("path", DEMO_ONLY)
    def test_disabled_in_secure_mode(self, client, api_key, path):
        r = client.post(path, json={}, headers={"X-API-Key": api_key})
        assert r.status_code == 403 and "secure mode" in r.get_json()["error"]

    def test_enabled_in_demo_mode(self, isolated, client):
        assert client.post("/api/crypto/generate_keys").status_code == 200

    def test_verify_signature_stays_available(self, secure, client):
        kp = generate_keypair()
        from core.crypto.ed25519 import sign_vireo_message

        sig = sign_vireo_message(kp["private_key_hex"], b"hi")
        r = client.post("/api/crypto/verify", json={"public_key_hex": kp["public_key_hex"],
                                                    "message": "hi", "signature": sig})
        assert r.status_code == 200


class TestPrivateKeyHandling:
    def test_secure_register_never_returns_private_key(self, client, api_key):
        body = client.post("/api/v3/agent/register", json={"id": _uid("a")},
                           headers={"X-API-Key": api_key}).get_json()
        assert "private_key_hex" not in body and body["key_custody"] == "server"

    def test_secure_custody_requires_passphrase(self, secure, client, api_key, monkeypatch):
        from api import state

        monkeypatch.setattr(config, "KEYSTORE_PASSPHRASE", "")
        state.reset_custody()
        r = client.post("/api/v3/agent/register", json={"id": _uid("a")}, headers={"X-API-Key": api_key})
        assert r.status_code == 503 and "VIREO_KEYSTORE_PASSPHRASE" in r.get_json()["error"]

    def test_secure_register_with_own_key_needs_no_custody(self, secure, client, api_key, monkeypatch):
        from api import state

        monkeypatch.setattr(config, "KEYSTORE_PASSPHRASE", "")
        state.reset_custody()
        r = client.post("/api/v3/agent/register",
                        json={"id": _uid("a"), "public_key_hex": generate_keypair()["public_key_hex"]},
                        headers={"X-API-Key": api_key})
        assert r.status_code == 201 and r.get_json()["key_custody"] == "client"

    def test_secure_did_create_requires_public_key(self, client, api_key):
        r = client.post("/api/v3/did/create", json={"name": _uid("n")}, headers={"X-API-Key": api_key})
        assert r.status_code == 400 and "public_key_hex" in r.get_json()["error"]

    def test_demo_register_returns_key_once(self, isolated, client):
        a = _uid("a")
        first = client.post("/api/v3/agent/register", json={"id": a}).get_json()
        assert "private_key_hex" in first

    def test_secure_custody_file_is_encrypted(self, client, api_key):
        client.post("/api/v3/agent/register", json={"id": _uid("a")}, headers={"X-API-Key": api_key})
        data = json.loads(open(config.KEY_STORE_PATH, encoding="utf-8").read())
        assert data["_format"] == 2 and data["kdf"]["alg"] == "argon2id"
        entry = next(iter(data["keys"].values()))
        assert "private_key_hex" not in entry and "private_key_enc" in entry

    def test_secure_autonomous_flow_end_to_end(self, client, api_key):
        h = {"X-API-Key": api_key}
        a, b = _uid("vision"), _uid("training")
        for agent in (a, b):
            assert client.post("/api/v3/agent/register", json={"id": agent}, headers=h).status_code == 201
        r = client.post(f"/api/llm/agent/{a}/auto_negotiate",
                        json={"recipient": b, "task": "t", "terms": {"cost_usd": 1}}, headers=h)
        assert r.status_code == 200 and r.get_json()["outcome"] == "committed"


class TestKeyStoreEncryption:
    def test_roundtrip_and_wrong_passphrase(self, tmp_path):
        path = str(tmp_path / "k.json")
        km = KeyManager(path, passphrase="pw-1")
        kp = km.generate("agent")
        assert KeyManager(path, passphrase="pw-1").get("agent")["private_key_hex"] == kp["private_key_hex"]
        with pytest.raises(KeyStoreLockedError, match="wrong"):
            KeyManager(path, passphrase="pw-2")
        with pytest.raises(KeyStoreLockedError, match="encrypted"):
            KeyManager(path)
        assert kp["private_key_hex"] not in open(path, encoding="utf-8").read()

    def test_plaintext_store_migrates_to_encrypted(self, tmp_path):
        path = str(tmp_path / "k.json")
        kp = KeyManager(path).generate("old")                   # v1 plaintext
        km = KeyManager(path, passphrase="pw")
        assert km.get("old")["private_key_hex"] == kp["private_key_hex"]
        km.generate("new")                                       # next save encrypts everything
        raw = open(path, encoding="utf-8").read()
        assert kp["private_key_hex"] not in raw and '"_format": 2' in raw

    def test_corrupt_store_is_not_silently_emptied(self, tmp_path):
        path = tmp_path / "k.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(KeyStoreError):
            KeyManager(str(path))
        assert path.read_text(encoding="utf-8") == "{not json"

    def test_list_hides_private_keys(self, tmp_path):
        km = KeyManager(str(tmp_path / "k.json"))
        km.generate("a")
        assert all("private_key_hex" not in e for e in km.list())


class TestApiKeyCLI:
    def test_create_list_revoke(self, isolated, capsys):
        from api.auth import main, verify_api_key

        assert main(["create", "--label", "ops"]) == 0
        out = capsys.readouterr().out
        key = next(w for w in out.split() if w.startswith("vireo_"))
        assert verify_api_key(key)["label"] == "ops"
        main(["list"])
        key_id = capsys.readouterr().out.split()[0]
        assert main(["revoke", key_id]) == 0
        assert verify_api_key(key) is None
        assert main(["revoke", "nope"]) == 1


class TestSignedBindings:
    def _signed(self, client, headers=None):
        kp = generate_keypair()
        did = client.post("/api/v3/did/create", json={
            "name": _uid("wire"), "public_key_hex": kp["public_key_hex"],
        }, headers=headers or {}).get_json()["did"]
        return VireoMessage(intent="DISCOVER", payload={"k": 1}, sender_did=did,
                            recipient_did="did:vireo:bob").sign(kp["private_key_hex"])

    def test_frame_roundtrip(self):
        frame = encode_signed_frame(b"VIRE-bytes", "did:vireo:x", "ab" * 64)
        assert decode_signed_frame(frame) == (b"VIRE-bytes", "did:vireo:x", "ab" * 64)

    @pytest.mark.parametrize("bad", [b"", b"XXXX\x01\x00\x01", b"VSIG\x02\x00\x01x", b"VSIG\x01\x00\x05ab"])
    def test_malformed_frames(self, bad):
        with pytest.raises(ValueError):
            decode_signed_frame(bad)

    def test_frame_accepted_then_replay_rejected(self, isolated, client):
        frame = self._signed(client).to_signed_frame()
        r = client.post("/api/v3/message", data=frame, content_type=FRAME_MEDIA_TYPE)
        assert r.status_code == 200 and r.get_json()["binding"] == "signed-frame"
        assert client.post("/api/v3/message", data=frame, content_type=FRAME_MEDIA_TYPE).status_code == 409

    def test_frame_with_tampered_payload_rejected(self, isolated, client):
        frame = bytearray(self._signed(client).to_signed_frame())
        frame[-2] ^= 0x01                                         # flip a payload byte
        r = client.post("/api/v3/message", data=bytes(frame), content_type=FRAME_MEDIA_TYPE)
        assert r.status_code in (400, 401)

    def test_headers_and_frame_verify_identically(self, isolated, client):
        msg = self._signed(client)
        via_headers = client.post("/api/v3/message", data=msg.to_wire(), content_type="application/octet-stream",
                                  headers={"X-Vireo-Signature": msg.signature_hex, "X-Vireo-Sender-DID": msg.sender_did})
        assert via_headers.status_code == 200
        again = client.post("/api/v3/message", data=msg.to_signed_frame(), content_type=FRAME_MEDIA_TYPE)
        assert again.status_code == 409          # same nonce: one message, two bindings

    def test_unsigned_flag_ignored_in_secure_mode(self, secure, client, api_key, monkeypatch):
        monkeypatch.setattr(config, "ALLOW_UNSIGNED_WIRE", True)
        wire = self._signed(client, headers={"X-API-Key": api_key}).to_wire()
        r = client.post("/api/v3/message", data=wire, content_type="application/octet-stream")
        assert r.status_code == 401
        assert client.get("/api/v3/status").get_json()["security"]["unsigned_wire_allowed"] is False

    def test_message_endpoint_needs_no_api_key(self, secure, client, api_key):
        msg = self._signed(client, headers={"X-API-Key": api_key})
        r = client.post("/api/v3/message", data=msg.to_signed_frame(), content_type=FRAME_MEDIA_TYPE)
        assert r.status_code == 200                 # authenticated by its Ed25519 signature


class TestServerStartupGuard:
    def test_demo_mode_refuses_public_bind(self, isolated, monkeypatch):
        from api import server

        monkeypatch.setattr(config, "HOST", "0.0.0.0")
        monkeypatch.delenv("VIREO_ALLOW_REMOTE_DEMO", raising=False)
        with pytest.raises(SystemExit, match="Refusing to start"):
            server.main()
