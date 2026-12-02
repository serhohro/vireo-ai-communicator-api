# Vireo Wire Format v3.1

Version: 3.1
Wire version: 0x0301
Status: Specification

## Overview

Vireo wire messages are binary, canonical, and deterministic.
The exact same logical message MUST produce the exact same bytes
across Python, Rust, and TypeScript.

## Canonical Binary Layout

### Header (fixed 96 bytes, Big-Endian)

| Offset | Field            | Size | Type     |
|--------|------------------|------|----------|
| 0      | Magic            | 4 B  | bytes    |
| 4      | Version          | 2 B  | uint16   |
| 6      | Intent           | 2 B  | uint16   |
| 8      | Timestamp        | 8 B  | uint64   |
| 16     | Nonce            | 16 B | bytes    |
| 32     | Sender DID hash  | 32 B | bytes    |
| 64     | Recipient hash   | 32 B | bytes    |
| 96     | (end of header)  | -    | -        |

### Payload Section

| Offset | Field          | Size | Type     |
|--------|----------------|------|----------|
| 96     | Payload length | 4 B  | uint32   |
| 100    | Payload        | var  | bytes    |

Payload bytes are RFC 8785 JCS canonical JSON.

## Intent Mapping

| ID | Intent    |
|----|-----------|
| 1  | DISCOVER  |
| 2  | PROPOSE   |
| 3  | NEGOTIATE |
| 4  | COMMIT    |
| 5  | REJECT    |
| 6  | EXECUTE   |
| 7  | VERIFY    |
| 8  | DONE      |
| 9  | ESCALATED |
| 10 | CANCELLED |
| 11 | FAILED    |
| 12 | TIMEOUT   |

## Canonical Rules

Payload bytes are RFC 8785 (JCS) output, with one Vireo-specific profile
rule (2) applied first.

1. All header integers Big-Endian (network byte order).
2. **Vireo profile:** every string — object keys and values — is NFC-normalized
   before serialization. Two keys that become equal after NFC make the payload
   invalid (rejected, never merged).
3. No whitespace outside JSON string values; minimal string escaping
   (RFC 8785 §3.2.2.2).
4. Object members sorted by key compared as **UTF-16 code units**
   (RFC 8785 §3.2.3). This equals code-point order except when a character in
   U+E000–U+FFFF is compared with a character above U+FFFF: UTF-16 puts the
   supplementary character first.
5. Numbers are IEEE-754 doubles formatted per ECMAScript
   `Number.prototype.toString` (RFC 8785 §3.2.2.3): `1.0` → `1`, `-0.0` → `0`,
   `1e21` → `1e+21`, `1e-7` → `1e-7`.
6. No NaN, Infinity, -Infinity.
7. Integers outside ±(2^53 − 1) are valid only if their canonical double text
   denotes exactly the same integer; values that would be rounded are rejected
   (send them as strings).
8. The payload is a JSON object, nested at most 128 levels.
9. No floating-point numbers in header fields.

Parsers MUST reject: trailing bytes after the payload, duplicate object keys,
NaN/Infinity literals, a payload that is not a JSON object, and a payload
length above the implementation limit (Python: 16 MiB).

### Conformance status (Python reference implementation)

`tests/conformance/vectors/` — vectors all SDKs pass.
`tests/conformance/vectors_pending/002_jcs_numbers_unicode.json` exercises
rules 2, 4, 5 and 7. Known gaps before it can be promoted:

| SDK | Released behaviour | Fix in tree (not yet compiled/run) |
|---|---|---|
| Rust | keys sorted by code point (`BTreeMap`), floats formatted by `serde_json` (`1e21`, `3.0`, `-0.0`), no NFC | hand-written RFC 8785 serializer + NFC |
| TypeScript | no NFC (sorting and numbers already follow RFC 8785 via `canonicalize`) | `normalizeNfc()` before `canonicalize` |

Verification and promotion steps: `docs/CROSS_LANGUAGE_CONFORMANCE.md`.

## Signing

    payload_hash = BLAKE2b-256(payload_bytes)
    canonical_bytes = header || payload_length || payload_bytes
    wire_hash = BLAKE2b-256(canonical_bytes)
    signature = Ed25519_Sign(private_key, wire_hash)

## Verification

1. Parse header. Reject if magic or version mismatch.
2. Verify payload length matches actual bytes.
3. Recompute canonical_bytes.
4. Recompute wire_hash.
5. Resolve sender public key via DID.
6. Verify Ed25519 signature.
7. Check nonce not replayed.
8. Check timestamp within +/- 5 min tolerance.

## HTTP binding (reference server)

The wire format has no signature field, so `POST /api/v3/message` with
`Content-Type: application/octet-stream` carries it in headers:

| Header | Value |
|---|---|
| `X-Vireo-Signature` | Ed25519 signature (hex) over BLAKE2b-256 of the body bytes |
| `X-Vireo-Sender-DID` | sender DID; `BLAKE2b-256(did)` must equal the header's sender hash |

The server rejects (401) unsigned bodies, an unresolvable sender, a DID/hash
mismatch or a bad signature, and (400) bodies that are not in canonical form.
The signature is verified **before** the nonce is recorded, so unauthenticated
requests cannot consume another agent's nonces. `VIREO_ALLOW_UNSIGNED_WIRE=1`
restores the legacy unsigned behaviour for local demos.

The JSON form `{envelope, signature, sender_did}` is verified the same way.

## Why not Protobuf?

Custom binary chosen because:

- Zero dependencies (stdlib only)
- Deterministic by default
- Transparent for debugging (hex dump)
- Cross-language: struct.pack / byteorder / DataView

Protobuf can be added in v3.2 as an alternative codec.

## Benchmark

Wire serialization is slower than raw json.dumps() (0.42x-0.90x)
because it performs RFC 8785 canonicalization + BLAKE2b hashing.

Vireo delivers deterministic bytes for cross-language Ed25519 signatures.

See benches/wire_perf/RESULTS.md for measured data.