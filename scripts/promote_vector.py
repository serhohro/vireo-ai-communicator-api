#!/usr/bin/env python3
"""
Promote a conformance vector from tests/conformance/vectors_pending/ to
tests/conformance/vectors/ once every SDK reproduces it.

    python scripts/promote_vector.py 002_jcs_numbers_unicode            # dry run
    python scripts/promote_vector.py 002_jcs_numbers_unicode --apply \
        --rust-passed --ts-passed

The script:
  1. recomputes the vector with the Python reference (core.crypto) and checks
     canonical bytes, wire hash and signature against expected_outputs;
  2. refuses to move it unless you confirm the Rust and TypeScript suites
     passed WITH the pending vector included (commands are printed);
  3. strips the "PENDING:" note from the description and moves the file with
     `git mv` (so CI's Rust/TS jobs start enforcing it).

See docs/CROSS_LANGUAGE_CONFORMANCE.md for the full procedure.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.crypto.blake2b import did_hash, wire_hash  # noqa: E402
from core.crypto.canonical import canonical_wire_bytes  # noqa: E402
from core.crypto.ed25519 import sign_vireo_message  # noqa: E402

PENDING = ROOT / "tests" / "conformance" / "vectors_pending"
VECTORS = ROOT / "tests" / "conformance" / "vectors"

COMMANDS = """\
  Rust:        cd sdk/rust && VIREO_INCLUDE_PENDING=1 cargo test            # unit + test_vectors
  TypeScript:  cd sdk/typescript && npm ci && VIREO_INCLUDE_PENDING=1 npm test
  (PowerShell: $env:VIREO_INCLUDE_PENDING=1; cargo test   /   npm test)"""


def check_python(path: Path) -> list[str]:
    v = json.loads(path.read_text(encoding="utf-8"))
    f, exp = v["input_fields"], v["expected_outputs"]
    env = {
        "intent": f["intent"],
        "timestamp_ms": f["timestamp_ms"],
        "nonce": bytes.fromhex(f["nonce_hex"]),
        "sender_did_hash": did_hash(f["sender_did"]),
        "recipient_did_hash": did_hash(f["recipient_did"]),
        "payload": f["payload"],
    }
    wire = canonical_wire_bytes(env)
    problems = []
    if wire.hex() != exp["canonical_bytes_hex"]:
        problems.append("canonical bytes differ")
    if wire_hash(wire).hex() != exp["wire_hash_hex"]:
        problems.append("wire hash differs")
    if sign_vireo_message(v["keys"]["private_key_hex"], wire) != exp["signature_hex"]:
        problems.append("signature differs")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vector_id", help="file stem in vectors_pending/, e.g. 002_jcs_numbers_unicode")
    ap.add_argument("--apply", action="store_true", help="actually move the file (default: dry run)")
    ap.add_argument("--rust-passed", action="store_true", help="Rust suite passed with VIREO_INCLUDE_PENDING=1")
    ap.add_argument("--ts-passed", action="store_true", help="TypeScript suite passed with VIREO_INCLUDE_PENDING=1")
    args = ap.parse_args()

    src = PENDING / f"{args.vector_id}.json"
    dst = VECTORS / src.name
    if not src.exists():
        print(f"not found: {src}", file=sys.stderr)
        return 1
    if dst.exists():
        print(f"already promoted: {dst}", file=sys.stderr)
        return 1

    problems = check_python(src)
    if problems:
        print(f"Python reference does not reproduce {src.name}: {', '.join(problems)}", file=sys.stderr)
        return 1
    print(f"Python reference reproduces {src.name}: OK")

    if not (args.rust_passed and args.ts_passed):
        print("\nBefore promoting, run both SDK suites with the pending vector included:\n" + COMMANDS)
        print("\nthen re-run with --apply --rust-passed --ts-passed")
        return 0 if not args.apply else 2

    if not args.apply:
        print(f"dry run: would move {src.relative_to(ROOT)} -> {dst.relative_to(ROOT)}")
        return 0

    data = json.loads(src.read_text(encoding="utf-8"))
    data["description"] = re.sub(r"\s*PENDING:.*$", "", data.get("description", ""), flags=re.S).strip()
    src.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    subprocess.run(["git", "mv", str(src), str(dst)], cwd=ROOT, check=True)
    print(f"promoted: {dst.relative_to(ROOT)}  (commit it; CI Rust/TS jobs now enforce it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
