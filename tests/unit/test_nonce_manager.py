"""Unit tests for NonceManager beyond the conformance basics."""

import threading
import time

import pytest

from core.protocol.nonce_manager import NonceManager


@pytest.fixture
def nm(tmp_path):
    m = NonceManager(str(tmp_path / "nonces.db"))
    yield m
    m.close()


def _now():
    return int(time.time() * 1000)


def test_replay_leaves_no_open_transaction(nm):
    nonce, sender = b"\x01" * 16, b"\x02" * 32
    assert nm.check_and_store(nonce, sender, _now()) == (True, None)
    assert nm.check_and_store(nonce, sender, _now()) == (False, "nonce replay detected")
    assert not nm._conn.in_transaction


def test_same_nonce_different_sender_is_fine(nm):
    nonce = b"\x01" * 16
    assert nm.check_and_store(nonce, b"\x02" * 32, _now())[0]
    assert nm.check_and_store(nonce, b"\x03" * 32, _now())[0]


def test_concurrent_replays_accept_exactly_one(nm):
    nonce, sender = b"\x09" * 16, b"\x08" * 32
    results = []
    ts = _now()

    def worker():
        results.append(nm.check_and_store(nonce, sender, ts)[0])

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1


def test_second_connection_can_write_after_replay(tmp_path):
    path = str(tmp_path / "shared.db")
    a, b = NonceManager(path), NonceManager(path)
    try:
        nonce, sender = b"\x05" * 16, b"\x06" * 32
        assert a.check_and_store(nonce, sender, _now())[0]
        assert not a.check_and_store(nonce, sender, _now())[0]
        # Would raise "database is locked" if `a` still held a write transaction.
        assert b.check_and_store(b"\x07" * 16, sender, _now())[0]
        assert not b.check_and_store(nonce, sender, _now())[0]   # sees a's row
    finally:
        a.close()
        b.close()


def test_sync_mode_validated(tmp_path, monkeypatch):
    monkeypatch.setenv("VIREO_NONCE_SYNC", "OFF; DROP TABLE nonces")
    with pytest.raises(ValueError, match="VIREO_NONCE_SYNC"):
        NonceManager(str(tmp_path / "x.db"))


@pytest.mark.parametrize("mode", ["NORMAL", "FULL"])
def test_sync_modes(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("VIREO_NONCE_SYNC", mode)
    m = NonceManager(str(tmp_path / f"{mode}.db"))
    try:
        level = m._conn.execute("PRAGMA synchronous").fetchone()[0]
        assert level == {"NORMAL": 1, "FULL": 2}[mode]
    finally:
        m.close()


# ----------------------------- VIREO_NONCE_SYNC -----------------------------

@pytest.mark.parametrize("mode,env,expected", [
    ("demo", None, "NORMAL"),
    ("secure", None, "FULL"),
    ("demo", "FULL", "FULL"),        # explicit setting wins in either mode
    ("secure", "NORMAL", "NORMAL"),
    ("demo", "extra", "EXTRA"),
])
def test_sync_default_follows_security_mode(tmp_path, monkeypatch, mode, env, expected):
    from core.config import config

    monkeypatch.setattr(config, "SECURITY_MODE", mode)
    if env is None:
        monkeypatch.delenv("VIREO_NONCE_SYNC", raising=False)
    else:
        monkeypatch.setenv("VIREO_NONCE_SYNC", env)
    m = NonceManager(str(tmp_path / "n.db"))
    try:
        assert m.sync_mode == expected
        level = m._conn.execute("PRAGMA synchronous").fetchone()[0]
        assert level == {"NORMAL": 1, "FULL": 2, "EXTRA": 3}[expected]
        assert m._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        m.close()


_CRASH_SCRIPT = r"""
import os, sys, time
sys.path.insert(0, sys.argv[3])
os.environ["VIREO_NONCE_SYNC"] = sys.argv[2]
from core.protocol.nonce_manager import NonceManager
m = NonceManager(sys.argv[1])
ok, _ = m.check_and_store(b"\x42" * 16, b"\x24" * 32, int(time.time() * 1000))
assert ok
os._exit(0)          # crash: no close(), no interpreter shutdown, no atexit
"""


@pytest.mark.parametrize("sync", ["NORMAL", "FULL"])
def test_committed_nonce_survives_process_crash(tmp_path, sync):
    """
    Documented guarantee: in both modes a nonce accepted by check_and_store is
    durable across a *process* crash (WAL commit). What NORMAL gives up is only
    durability across an OS crash / power loss, which a test cannot simulate.
    """
    import subprocess
    import sys
    from pathlib import Path

    db = str(tmp_path / "crash.db")
    root = str(Path(__file__).resolve().parents[2])
    subprocess.run([sys.executable, "-c", _CRASH_SCRIPT, db, sync, root], check=True, timeout=60)
    m = NonceManager(db)
    try:
        ok, err = m.check_and_store(b"\x42" * 16, b"\x24" * 32, _now())
        assert (ok, err) == (False, "nonce replay detected")
    finally:
        m.close()
