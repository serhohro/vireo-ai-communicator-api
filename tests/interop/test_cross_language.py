"""
Run the Rust and TypeScript SDK conformance suites against the shared vectors.

These shell out to ``cargo`` / ``npm`` and take a while, so they are opt-in:

    VIREO_INTEROP=1 pytest tests/interop -m interop

CI runs the same suites directly (.github/workflows/conformance.yml).
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.interop,
    pytest.mark.slow,
    pytest.mark.skipif(os.getenv("VIREO_INTEROP") != "1", reason="set VIREO_INTEROP=1 to run"),
]


def _run(cmd, cwd):
    exe = shutil.which(cmd[0])
    if exe is None:
        pytest.skip(f"{cmd[0]} not installed")
    result = subprocess.run([exe, *cmd[1:]], cwd=cwd, capture_output=True, text=True, timeout=900)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]


def test_rust_conformance():
    _run(["cargo", "test", "--test", "test_vectors"], ROOT / "sdk" / "rust")


def test_typescript_conformance():
    sdk = ROOT / "sdk" / "typescript"
    if not (sdk / "node_modules").exists():
        pytest.skip("run `npm install` in sdk/typescript first")
    _run(["npm", "test", "--silent"], sdk)
