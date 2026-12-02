"""
Hot-path micro-benchmark: canonical encode/parse, Ed25519 sign/verify,
full envelope verification, nonce store, and cold import time.

Uses only long-standing public APIs so the same script can be run against an
older checkout for before/after comparisons:

    python -m benches.wire_perf.bench_hotpath                 # this tree
    python benches/wire_perf/bench_hotpath.py --json out.json # machine-readable
    (cd /path/to/old/checkout && python /path/to/bench_hotpath.py)

Reported numbers are the minimum over ``--repeat`` runs of the per-operation
mean, in microseconds (min is the least noise-sensitive estimator for
micro-benchmarks; see the ``timeit`` docs). Import times are medians in ms.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import timeit

_TMP = tempfile.mkdtemp(prefix="vireo-bench-")
os.environ["VIREO_NONCE_DB"] = os.path.join(_TMP, "nonces.db")
os.environ["VIREO_DID_REGISTRY"] = os.path.join(_TMP, "did_registry.json")
sys.path.insert(0, os.getcwd())

from core.crypto.blake2b import did_hash  # noqa: E402
from core.crypto.canonical import canonical_wire_bytes, parse_wire_bytes  # noqa: E402
from core.crypto.ed25519 import sign_vireo_message, verify_vireo_message  # noqa: E402
from core.identity.did import register_did  # noqa: E402
from core.protocol.nonce_manager import NonceManager  # noqa: E402
from core.protocol.verification import verify_vireo_signature  # noqa: E402

SK = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
PK = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
SENDER = "did:vireo:bench-alice"


def _env(payload):
    return {
        "intent": "PROPOSE",
        "timestamp_ms": 1773168000000,
        "nonce": bytes(range(16)),
        "sender_did_hash": did_hash(SENDER),
        "recipient_did_hash": did_hash("did:vireo:bench-bob"),
        "payload": payload,
    }


PAYLOADS = {
    "small": {"ok": True},
    "medium": {
        "task": "analyze_data",
        "contract": {"max_tokens": 1000, "timeout_sec": 30, "price": 12.5, "currency": "USD"},
        "capabilities": ["translate", "summarize", "classify"],
        "note": "Привіт, Vireo — café",
    },
    "large": {
        "rows": [
            {"id": i, "name": f"item-{i}", "score": i * 0.25, "tags": ["a", "b", "c"], "ok": i % 2 == 0}
            for i in range(1000)
        ]
    },
}


def bench(fn, number, repeat):
    runs = timeit.repeat(fn, number=number, repeat=repeat)
    return min(runs) / number * 1e6   # µs per op


def import_time(module, repeat):
    code = f"import {module}"
    base, mod = [], []
    for _ in range(repeat):
        for target, sink in (("pass", base), (code, mod)):
            t = time.perf_counter()
            subprocess.run([sys.executable, "-c", target], check=True, cwd=os.getcwd(),
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            sink.append(time.perf_counter() - t)
    return (statistics.median(mod) - statistics.median(base)) * 1e3   # ms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=7)
    ap.add_argument("--json", help="write results to this file")
    ap.add_argument("--skip-imports", action="store_true")
    args = ap.parse_args()
    r = args.repeat
    results = {}

    for name, payload in PAYLOADS.items():
        env = _env(payload)
        wire = canonical_wire_bytes(env)
        n = 20 if name == "large" else 5000
        results[f"encode_{name}"] = bench(lambda: canonical_wire_bytes(env), n, r)
        results[f"parse_{name}"] = bench(lambda: parse_wire_bytes(wire), n, r)

    wire = canonical_wire_bytes(_env(PAYLOADS["medium"]))
    sig = sign_vireo_message(SK, wire)
    results["sign"] = bench(lambda: sign_vireo_message(SK, wire), 2000, r)
    results["verify"] = bench(lambda: verify_vireo_message(PK, wire, sig), 2000, r)

    register_did(SENDER, PK, name="bench")
    env = _env(PAYLOADS["medium"])
    request = {"envelope": env, "signature": sign_vireo_message(SK, canonical_wire_bytes(env)),
               "sender_did": SENDER}
    assert verify_vireo_signature(request)["valid"]
    results["verify_envelope"] = bench(lambda: verify_vireo_signature(request), 2000, r)

    nm = NonceManager(os.path.join(_TMP, "bench-nonces.db"))
    sender = did_hash(SENDER)
    counter = iter(range(10**9))

    def store():
        nonce = next(counter).to_bytes(16, "big")
        ok, _ = nm.check_and_store(nonce, sender, int(time.time() * 1000))
        assert ok
    results["nonce_store"] = bench(store, 500, r)
    nm.close()

    if not args.skip_imports:
        for module in ("core", "api"):
            try:
                results[f"import_{module}_ms"] = import_time(module, r)
            except subprocess.CalledProcessError:
                results[f"import_{module}_ms"] = None

    width = max(map(len, results))
    for k, v in results.items():
        unit = "ms" if k.endswith("_ms") else "µs"
        print(f"{k:<{width}}  {'n/a' if v is None else f'{v:10.2f}'} {unit}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)


if __name__ == "__main__":
    try:
        main()
    finally:
        import shutil
        shutil.rmtree(_TMP, ignore_errors=True)
