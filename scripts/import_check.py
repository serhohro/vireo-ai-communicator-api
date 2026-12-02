#!/usr/bin/env python3
"""
Import every Python module of the given top-level packages and report failures.

    python scripts/import_check.py                    # default package set
    python scripts/import_check.py core api protocol  # specific packages

Used as a gate for the src/vireo migration (docs/MIGRATION_SRC_VIREO.md):
the number of failing modules must never go up.
"""

import contextlib
import importlib
import io
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT = ["core", "protocol", "api", "adapters", "sdk", "src", "runtime",
           "language", "extensions", "integrations", "edge"]
SKIP_PARTS = {".venv", "node_modules", "target", ".git", "vireo-research", "__pycache__"}


def main(argv):
    packages = argv or DEFAULT
    sys.path.insert(0, str(ROOT))
    ok = failed = 0
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if SKIP_PARTS & set(rel.parts) or rel.parts[0] not in packages:
            continue
        if " " in str(rel) or "-" in rel.stem:
            print(f"BADNAME {rel}")
            failed += 1
            continue
        module = ".".join(rel.with_suffix("").parts).replace(".__init__", "")
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                importlib.import_module(module)
            ok += 1
        except BaseException as e:            # SystemExit, DLL errors, ... all count
            failed += 1
            print(f"FAIL {module}: {type(e).__name__}: {str(e)[:140]}")
    print(f"ok {ok} fail {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
