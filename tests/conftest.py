"""
Shared pytest setup.

Point the nonce DB and DID registry at a throwaway directory *before* any
test module imports ``core.config`` (which reads these env vars once), so
the test suite never touches ``nonces.db`` / ``did_registry.json`` in the
repository root.
"""

import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="vireo-tests-")
os.environ.setdefault("VIREO_NONCE_DB", os.path.join(_TMP, "nonces.db"))
os.environ.setdefault("VIREO_DID_REGISTRY", os.path.join(_TMP, "did_registry.json"))
os.environ.setdefault("VIREO_KEY_STORE", os.path.join(_TMP, "keys.json"))


def pytest_unconfigure(config):
    try:
        from core.protocol import nonce_manager

        if nonce_manager._default is not None:
            nonce_manager._default.close()
    except Exception:
        pass
    shutil.rmtree(_TMP, ignore_errors=True)


# ----------------------------------------------------------------------------
# Record the outcome of FULL runs for GET /api/v3/status (and the web UI).
# Partial runs (explicit paths, -k, -m) are not recorded, so the UI never shows
# a subset as if it were the whole suite.
# ----------------------------------------------------------------------------

def _is_full_run(config) -> bool:
    import pytest

    return (
        config.args_source == pytest.Config.ArgsSource.TESTPATHS
        and not config.option.keyword
        and not config.option.markexpr
        and not getattr(config.option, "lf", False)
        and not getattr(config.option, "deselect", None)
    )


def _git_revision(root) -> str | None:
    import subprocess

    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                             capture_output=True, text=True, timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root,
                               capture_output=True, text=True, timeout=10).stdout.strip()
        return f"{rev}{'+dirty' if dirty else ''}" if rev else None
    except (OSError, subprocess.SubprocessError):
        return None


def pytest_sessionfinish(session, exitstatus):
    import datetime
    import json
    import platform
    import sys

    config = session.config
    if not _is_full_run(config) or hasattr(config, "workerinput"):
        return
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if reporter is None:
        return
    count = lambda key: len([r for r in reporter.stats.get(key, []) if getattr(r, "when", "call") in ("call", "setup", "collect")])
    summary = {
        "passed": count("passed"),
        "failed": count("failed"),
        "skipped": count("skipped"),
        "errors": count("error"),
        "exit_status": int(exitstatus),
        "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "optimize": sys.flags.optimize,
        "revision": _git_revision(str(config.rootpath)),
        "integration_enabled": os.getenv("VIREO_INTEGRATION") == "1",
        "interop_enabled": os.getenv("VIREO_INTEROP") == "1",
    }
    from core.config import config as vireo_config

    path = vireo_config.TEST_STATUS_PATH
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
    except OSError:
        pass
