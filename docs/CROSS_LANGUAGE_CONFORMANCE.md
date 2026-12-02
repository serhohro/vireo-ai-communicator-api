# Cross-language conformance (Python ↔ Rust ↔ TypeScript)

All three SDKs must produce **byte-identical** canonical wire bytes, wire hash
and signature for every vector in `tests/conformance/vectors/`. The Python
implementation (`core/crypto/canonical.py`) is the reference.

| Directory | Meaning | Enforced by CI |
|---|---|---|
| `tests/conformance/vectors/` | all SDKs must pass | yes (Python, Rust, TypeScript jobs) |
| `tests/conformance/vectors_pending/` | Python passes; other SDKs being fixed | informational step only (`continue-on-error`) |

## Status of `vectors_pending/002_jcs_numbers_unicode.json`

The vector exercises the canonical rules in `specification/WIRE_FORMAT_v3.1.md`:
ECMAScript number formatting (`3.0`→`3`, `-0.0`→`0`, `1e21`→`1e+21`,
`1e-7`→`1e-7`), UTF-16 key order with non-BMP keys, and the NFC profile.

| SDK | Before | Change in this tree | Verified |
|---|---|---|---|
| Python | reference | — | ✅ `pytest tests/interop/test_vectors.py` |
| Rust | `BTreeMap` code-point order, `serde_json` number format, no NFC | hand-written RFC 8785 serializer in `sdk/rust/src/wire_format.rs` (`jcs_serialize`, `format_f64`), `unicode-normalization` crate, `serde_json` `float_roundtrip`; unit tests `test_rfc8785_numbers`, `test_jcs_numbers_and_unicode`, `test_jcs_rejects_nfc_duplicates_and_inexact_integers`, `test_jcs_string_escaping` | ❌ **not compiled yet** (see below) |
| TypeScript | `canonicalize` (RFC 8785 order + numbers) but no NFC | `normalizeNfc()` applied before `canonicalize` in `sdk/typescript/src/wire_format.ts`; `tests/conformance_vectors.test.ts` runs every vector | ❌ **not run yet** (see below) |

The expected strings in the new Rust unit tests were checked byte-for-byte
against the Python reference; the Rust code itself still needs a compiler.

### Why it was not run on the development machine

* Rust: the default toolchain is `stable-x86_64-pc-windows-gnu`; its build
  scripts were blocked by Windows Application Control ("an application control
  policy has blocked this file", os error 4551) and `dlltool.exe` is missing.
  The MSVC toolchain is installed but there are no Visual Studio Build Tools
  (no `link.exe`/`cl.exe`).
* Node.js / npm are not installed.

## How to verify and promote (machine with the tools)

Requirements: Rust stable ≥ 1.74 (with a working linker), Node.js ≥ 18,
Python 3.11 with `pip install -r requirements.txt`.

```bash
# 0. Python reference (must stay green)
python -m pytest tests/conformance tests/interop -q

# 1. Rust — unit tests (new JCS tests) + all vectors incl. pending
cd sdk/rust
cargo test --lib                                   # format_f64 / NFC / escaping unit tests
cargo test --test test_vectors -- --nocapture      # vectors/ only (what CI enforces)
VIREO_INCLUDE_PENDING=1 cargo test --test test_vectors -- --nocapture
cd ../..

# 2. TypeScript
cd sdk/typescript
npm ci
npm test                                           # vectors/ only
VIREO_INCLUDE_PENDING=1 npm test -- tests/conformance_vectors.test.ts
npm run typecheck
cd ../..

# 3. Promote once every command above passes
python scripts/promote_vector.py 002_jcs_numbers_unicode                      # dry run, re-checks Python
python scripts/promote_vector.py 002_jcs_numbers_unicode --apply --rust-passed --ts-passed
git commit -m "conformance: promote 002_jcs_numbers_unicode"
```

PowerShell: replace `VIREO_INCLUDE_PENDING=1 cmd` with
`$env:VIREO_INCLUDE_PENDING=1; cmd; Remove-Item Env:VIREO_INCLUDE_PENDING`.

Windows without admin rights: `rustup default stable-x86_64-pc-windows-msvc`
plus "Visual Studio Build Tools — Desktop development with C++" is the
simplest working setup; alternatively build in WSL or rely on the GitHub
Actions jobs (`.github/workflows/conformance.yml`), which run on Ubuntu and
already include the informational "Pending vectors" steps.

### If Rust fails

* `canonical bytes mismatch` — the panic prints both hex strings; decode the
  payload part (after byte 100) to see which key or number differs.
* Number differences come from `format_f64`; it relies on `format!("{:e}")`
  printing the shortest round-trip digits (Rust's `LowerExp` does).
* Failures only on 001 after this change would indicate a regression in the
  new serializer — 001 contains only ASCII keys and safe integers.

### Known limitation (TypeScript)

`JSON.parse` rounds integers beyond ±(2^53−1) before the SDK sees them, so the
TS SDK cannot reject inexact big integers the way Python and Rust do. Send such
values as strings.
