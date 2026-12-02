# Plan: moving the Python code into `src/vireo/`

Status: **Step 0 done** (broken modules archived; `scripts/import_check.py`: 131 ok, 0 failing). Steps 1–7 not started. Every step below is designed to keep the
full test suite green (`pytest` — currently 420+ tests, plus the opt-in live
LLM / integration / interop suites) and to be reviewable on its own.

## Why

* Top-level packages named `core`, `api`, `protocol`, `runtime`, `language`
  collide with other projects once installed; today they only work because
  `pytest.ini` sets `pythonpath = .` and scripts run from the repo root.
* No `pyproject.toml`: no `pip install`, no optional dependency groups (the
  LLM SDKs, `redis`, `grpcio`, `z3-solver`, `onnx` are all mandatory today).
* Several subsystems were evidently written for a package layout already:
  `runtime/executor.py` does `from ..core.errors import VireoRuntimeError`,
  i.e. it expects `vireo/runtime` and `vireo/core` to be siblings.

## Inventory (import check over `core protocol api adapters sdk src runtime language extensions integrations edge`)

Before Step 0: **138 modules imported, 37 did not.** The 37 fell into five root causes
(decision: archive all five groups — see `archive/README.md`):

| # | Group | Modules | Root cause | Recommendation |
|---|---|---|---|---|
| A | `runtime/*` | 17 | written for a parent package (`from ..core.errors import VireoRuntimeError, VireoTimeoutError`); those error classes do not exist in `core.errors` | **move with the package** (step 3): the relative import resolves inside `vireo/`; add the two error classes to `core/errors.py`. Then fix whatever the next import error is — none of this code has tests. |
| B | `language/*` | 14 | `language/__init__.py` imports `.grammar_core`, but only `grammar_core.lark` exists (a Lark grammar, not a module) | add `language/grammar_core.py` that loads the `.lark` file (needs `lark` in an extra), *or* archive the DSL until it is resumed |
| C | `protocol/agents` demos/tests | 3 | `MasterAgent`, `ROLES` are not exported by `protocol/agents/__init__.py` (the classes were renamed/removed) | archive `multi_agent_demo.py`, `negotiation_demo.py`, `protocol/tests/test_agents.py`; keep `protocol/agents/*` (they import again since `create_llm_provider` was restored) |
| D | `edge/*` | 2 | `edge/__init__.py` imports `optimize_for_pi`, which `edge/raspberry_pi.py` does not define | fix the export or archive `edge/` |
| E | `extensions/{compiler,semantic}` | 2 | import `extensions.ast`, which does not exist (`language/ast.py` does) | point them at `language.ast` together with group B, or archive |

Fixed during the refactoring (for reference): `src` (module named `import`),
`core.identity.did_resolver` (truncated file), adapters/SDK/transports (wrong
`Message` imports), `runtime/context.py` (`List`), `protocol.agents.*`
(`create_llm_provider`).

Also outside Python: two diverging copies of the VS Code extension
(`editors/vscode/` and `vscode-extension/`); keep `vscode-extension/` (complete,
valid manifest) and delete the other once confirmed.

## Steps (each on the branch `refactor/src-vireo`, one PR per step)

Gate after **every** step:

```bash
python -m pytest -q                                     # full suite green
python -O -m pytest -q tests/unit tests/conformance tests/interop
python scripts/import_check.py                          # see step 0; no new failures
VIREO_LLM_TESTS=1 python -m pytest tests/llm            # if a model is available
python -m api.server                                    # UI loads, Autonomous flow works
```

0. ✅ **Done — groups A–E archived** (`git mv` to `archive/`, see `archive/README.md`;
   the stale `scripts/test.sh` / `test.bat` now run the real suite). Original text:
   **Decide groups A–E** (fix vs archive). Archiving = `git mv` to
   `archive/<name>/` with a README; no code under `archive/` is imported or
   packaged. (`scripts/import_check.py`, used for the inventory above, is
   already in the repository.)
1. **Free the name `src`.** The current `src/` is itself a package (`src.transport`,
   `src.onnx`, `src.compiler`, `src.adapters`, plus `.v` example files) and
   `protocol/tests/test_onnx.py` imports `src.onnx`. Move it to
   `vireo_extras/` (or merge into the target packages in step 3 / archive), and
   the `.v` files to `examples/`.
2. **Add `pyproject.toml`** (setuptools, `package-dir = {"" = "src"}`) with
   extras: `[server]` flask, flask-cors · `[llm]` anthropic, requests ·
   `[redis]`, `[grpc]`, `[ml]` onnx, z3 · `[dev]` pytest, hypothesis, ruff.
   Keep `requirements.txt` as `-e .[server,llm,dev]` for existing scripts.
3. **Move packages with `git mv`** into `src/vireo/`: `core`, `protocol`, `api`,
   `adapters`, `sdk/python` → `vireo/sdk`, `runtime` (group A), `language`
   (if kept). Rewrite imports mechanically (`from core.` → `from vireo.core.`,
   `import core` → `import vireo.core`, same for the others) with a codemod
   (libcst, or `ruff check --fix` after adding `vireo` to `known-first-party`),
   then review the diff. 93 files import these packages today.
4. **Temporary compatibility shims** for one release: top-level `core/`,
   `protocol/`, `api/` packages whose `__init__` re-exports `vireo.*` and emits
   a `DeprecationWarning`. External users (and the Rust/TS docs) keep working.
5. **Update entry points**: `python -m vireo.api.server`, `vireo.api.wsgi:app`
   (Dockerfile, compose, `start_vireo.*`, `docs/DEPLOYMENT.md`, Makefile),
   `scripts/*.py` (drop `sys.path.insert(ROOT)`), `pytest.ini`
   (`pythonpath = src`), CI (`pip install -e .[dev]`).
6. **Static data paths**: `core.config.BASE_DIR` currently points at the repo
   root (web UI, conformance vectors, default DB paths). Switch to
   `importlib.resources` for packaged data (`vireo/web/`) and to explicit
   `VIREO_*` paths / a data directory for runtime state.
7. **Remove the shims** in the following minor release.

Rollback: every step is a separate commit; the saved working copy from before
the refactoring stays untouched.
