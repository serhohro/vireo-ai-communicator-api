# Vireo — AI-to-AI Communication Language and Wire Protocol

[![W3C DID Method](https://img.shields.io/badge/W3C-DID%20Method%20Registry-blue)](https://www.w3.org/TR/did-extensions-methods/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![CI](https://github.com/serhohro/vireo-ai-communicator-api/actions/workflows/conformance.yml/badge.svg)](https://github.com/serhohro/vireo-ai-communicator-api/actions/workflows/conformance.yml)

AI-to-AI communication language and wire protocol with built-in Ed25519, DIDs, and contract lifecycle. Byte-identical cross-language wire format (Python <-> Rust <-> TypeScript).

`did:vireo` is registered in the W3C DID Method Registry (W3C Group Note, 26 September 2026).

Standards aren't declared. They're reproduced.

## Why Vireo

Vireo unifies four layers in a single protocol:

| Layer | Vireo provides | Others |
|---|---|---|
| Language | Vireo DSL for agent coordination | FIPA-ACL (1990s) — protocol only |
| Protocol | 96-byte wire + RFC 8785 JCS | A2A — JSON-RPC only |
| Cryptography | Ed25519 + BLAKE2b-256 | MCP — no crypto |
| Identity | DID-based (`did:vireo:...`) | None in A2A/MCP |

No other AI-to-AI protocol combines all four layers — language, wire format, cryptography, and identity — in a single deterministic format.
# Vireo AI Agent System 🌿

An autonomous AI agent framework featuring cryptographic identities, verified wire message signatures, and deterministic state transitions.

## 🎥 Live Demo

[![Vireo v3.1.0 Live Demo](https://img.youtube.com/vi/bp0RAIzArcQ/maxresdefault.jpg)](https://www.youtube.com/watch?v=bp0RAIzArcQ)

> 💡 *Turn on subtitles in the player for the guided walkthrough.*

---

## Key Features
- **Cryptographic Wire & Identity:** Ed25519 signing + BLAKE2b-256 bound to DIDs...

## What makes Vireo different

- Ed25519 built into the wire format — every message is signed
- DIDs as first-class identity — no central authority (`did:vireo`)
- Contract lifecycle enforced — DISCOVER -> PROPOSE -> NEGOTIATE -> COMMIT -> EXECUTE -> VERIFY -> DONE
- Deterministic bytes — identical canonical JSON (RFC 8785 JCS) in Python, Rust, and TypeScript
- Hardened API & LLM Negotiation — dual-mode security (`demo` / `secure`), rate-limited LLM providers, and production WSGI compatibility

## Status: v3.5.0 (Core Refactoring, Security & LLM Bounds)

| Component | Status |
|---|---|
| Wire format (96B header + RFC 8785 JCS) | Implemented (v3.1 Wire Format) |
| Ed25519 signing and verification | Implemented (`core/crypto/ed25519.py`) |
| BLAKE2b-256 hashing | Implemented (`core/crypto/blake2b.py`) |
| State machine (12 states, enforced) | Implemented (`core/protocol/state.py`) |
| Nonce replay protection (SQLite / Redis) | Implemented (`core/protocol/nonce_manager.py`) |
| DID generation + resolution | Implemented (`core/identity/did.py`) |
| Trust bootstrap (challenge-response) | Implemented (`core/identity/trust_bootstrap.py`) |
| Contract-level verification | Implemented (`core/protocol/verification.py`) |
| LLM provider adapters (Ollama, Claude SDK) | Implemented (`protocol/llm_providers.py`) |
| API Auth & Security Modes (`demo` / `secure`) | Implemented (`api/auth.py`, `api/routes/`) |
| Legacy Codebase Clean-up | 37 modules consolidated to `archive/` |
| Cross-language conformance (Python <-> Rust <-> TypeScript) | Implemented (Vector `001_propose_commit` PASS) |
| Rust SDK | Implemented (`sdk/rust/`, `v3.2.0`) |
| TypeScript SDK | Implemented (`sdk/typescript/`, `v3.3.0`) |

Suite Pass Rate: 471 / 471 tests passed (0 failures, 8 skipped, green under `python -O`). All 131 core modules import cleanly.

## Benchmarks (measured, not marketing)

| Metric | Result |
|---|---|
| Wire size (small) | 2.58x smaller than JSON |
| Wire size (medium) | 1.79x smaller |
| BLAKE2b vs SHA-256 | 1.53x faster |
| Ed25519 sign | 39.3 us |
| Ed25519 verify | 66.4 us |
| Serialization speed | 0.42x-0.90x slower than JSON |

Honest note: Vireo trades raw serialization speed for deterministic bytes — required for cross-language Ed25519 signatures.

## Architecture

LLM            = Reasoning Engine
Vireo          = Control Plane
A2A            = Agent Transport / Discovery
MCP            = Tool / Context Interface
HTTP/WS/gRPC   = Transport

## Lifecycle

DISCOVER -> PROPOSE -> NEGOTIATE -> COMMIT -> EXECUTE -> VERIFY -> DONE
               |           |          |         |         |
            REJECTED    REJECTED   CANCELLED  FAILED  ESCALATED
               |           |
            TIMEOUT     TIMEOUT

Illegal transitions are physically forbidden by `VireoStateMachine`.

## Cryptography

- Signature: Ed25519 (RFC 8032)
- Hash: BLAKE2b-256 (RFC 7693)
- Canonical form: RFC 8785 JCS
- DID: `did:vireo:<base64url(BLAKE2b-256("agent:name"))>`

## Implementations

| Language | Path | Version | Status |
|---|---|---|---|
| Python | `core/` + `api/` + `protocol/` | `v3.5.0` | 471 / 471 tests pass |
| Rust | `sdk/rust/` | `v3.2.0` | Unit tests + Vector `001` pass |
| TypeScript | `sdk/typescript/` | `v3.3.0` | Tests + Vector `001` pass |

## Quick Start (Python)

git clone [https://github.com/serhohro/vireo-ai-communicator-api.git](https://github.com/serhohro/vireo-ai-communicator-api.git)
cd vireo-ai-communicator-api
pip install -r requirements.txt
pytest
python -m api.server

Then open `http://localhost:5000/` to access the Web Dashboard (v3.3.0 UI linked with `/api/v3`).

## Conformance (North Star)

"Prove that Vireo can make independently implemented AI agents interoperable."

The proof is a single conformance test vector:
`tests/conformance/vectors/001_propose_commit.json`

When Python, Rust, and TypeScript produce identical `canonical_hex`, `wire_hash_hex`, and `signature_hex` — the North Star is achieved.

Current progress: Python OK | Rust OK | TypeScript OK

Vector `001_propose_commit` details:
- Canonical bytes: 226 B (identical across all languages)
- wire_hash: `011c2182af8206779ae3bc4ff145467a49ae0a2389ee54f940da9de24e7255db`
- Ed25519 signature: Python's signature verifies in Rust and TypeScript.

## License

Apache 2.0
