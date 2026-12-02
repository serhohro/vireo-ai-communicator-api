"""
Vireo Core Configuration v3.1
"""

import os

from core.version import WIRE_VERSION


class Config:
    # Paths
    # os.path rather than pathlib: this module sits on the import path of every
    # core submodule, and pathlib costs ~10 ms to import.
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    NONCE_DB_PATH = os.getenv("VIREO_NONCE_DB", os.path.join(BASE_DIR, "nonces.db"))
    DID_REGISTRY_PATH = os.getenv("VIREO_DID_REGISTRY", os.path.join(BASE_DIR, "did_registry.json"))
    # Private keys of agents whose keys the API server generated (demo custody).
    KEY_STORE_PATH = os.getenv("VIREO_KEY_STORE", os.path.join(BASE_DIR, "keys.json"))
    # Written by the test suite after a full run; read by GET /api/v3/status.
    TEST_STATUS_PATH = os.getenv("VIREO_TEST_STATUS", os.path.join(BASE_DIR, "var", "test_status.json"))

    # Wire
    WIRE_MAGIC = b"VIRE"
    WIRE_VERSION = WIRE_VERSION
    MAX_PAYLOAD_SIZE = 16 * 1024 * 1024   # 16 MB

    # Nonce
    NONCE_TTL_SEC = 24 * 3600             # 24h
    MAX_CLOCK_SKEW_MS = 5 * 60 * 1000     # ±5 min
    NONCE_BYTES = 16

    # Crypto
    HASH_DIGEST_SIZE = 32                 # BLAKE2b-256
    ED25519_SIG_BYTES = 64

    # Server
    # Loopback by default: the demo API returns and accepts private keys.
    # Set VIREO_HOST=0.0.0.0 explicitly (as docker-compose does) to expose it.
    HOST = os.getenv("VIREO_HOST", "127.0.0.1")
    # Comma-separated origins allowed for cross-origin browser calls. Empty =
    # same-origin only (the bundled web UI is served by this server).
    CORS_ORIGINS = [o.strip() for o in os.getenv("VIREO_CORS_ORIGINS", "").split(",") if o.strip()]
    # Legacy switch: accept binary wire messages without a signature.
    # Honoured ONLY in demo mode (see unsigned_wire_allowed()).
    ALLOW_UNSIGNED_WIRE = os.getenv("VIREO_ALLOW_UNSIGNED_WIRE", "") == "1"
    PORT = int(os.getenv("VIREO_PORT", "5000"))

    # Security mode — see docs/DEPLOYMENT.md "Security modes".
    #   demo   : local demo. No API keys, /api/crypto/* demo tools enabled,
    #            server may return generated private keys once, NORMAL nonce sync.
    #   secure : API key required on every state-changing endpoint, demo tools
    #            disabled, private keys never returned, unsigned wire rejected,
    #            server key store must be encrypted, FULL nonce sync by default.
    SECURITY_MODE = os.getenv("VIREO_SECURITY_MODE", "demo").strip().lower()
    # Hashes (never plaintext) of API keys; managed with `python -m api.auth`.
    API_KEYS_PATH = os.getenv("VIREO_API_KEYS", os.path.join(BASE_DIR, "var", "api_keys.json"))
    # Passphrase that encrypts server-held agent keys at rest (Argon2id + XSalsa20-Poly1305).
    KEYSTORE_PASSPHRASE = os.getenv("VIREO_KEYSTORE_PASSPHRASE", "")

    # Negotiation policy: hard limits enforced on every proposal, whether the
    # decision comes from an LLM or from the deterministic policy.
    MAX_COST_USD = float(os.getenv("VIREO_MAX_COST_USD", "10"))
    MAX_TOKENS_LIMIT = int(os.getenv("VIREO_MAX_TOKENS_LIMIT", "100000"))
    # Budget for one LLM decision call.
    LLM_MAX_TOKENS = int(os.getenv("VIREO_LLM_MAX_TOKENS", "400"))
    LLM_TIMEOUT_SEC = float(os.getenv("VIREO_LLM_TIMEOUT_SEC", "60"))

    @property
    def secure(self) -> bool:
        return self.SECURITY_MODE == "secure"

    def unsigned_wire_allowed(self) -> bool:
        return self.ALLOW_UNSIGNED_WIRE and not self.secure

    def default_nonce_sync(self) -> str:
        """VIREO_NONCE_SYNC if set, else FULL in secure mode and NORMAL in demo mode."""
        explicit = os.getenv("VIREO_NONCE_SYNC", "").strip().upper()
        return explicit or ("FULL" if self.secure else "NORMAL")

    def validate(self) -> None:
        if self.SECURITY_MODE not in ("demo", "secure"):
            raise ValueError(f"VIREO_SECURITY_MODE must be 'demo' or 'secure', got {self.SECURITY_MODE!r}")

    # LLM
    OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
    MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY", "")
    ALEPH_ALPHA_API_KEY = os.getenv("ALEPH_ALPHA_API_KEY", "")
    COHERE_API_KEY = os.getenv("COHERE_API_KEY", "")
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
    ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")
    DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")

    # Compliance
    COMPLIANCE_MODE = os.getenv("VIREO_COMPLIANCE_MODE", "strict")  # strict | dev


config = Config()