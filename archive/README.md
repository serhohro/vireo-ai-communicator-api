# archive/ — unmaintained code (Step 0 of docs/MIGRATION_SRC_VIREO.md)

Everything here was moved with `git mv` (history preserved) because it could
not be imported and had no tests. Nothing in this directory is imported by the
working code, collected by pytest (`testpaths = tests`), checked by
`scripts/import_check.py`, or copied into Docker images (`.dockerignore`).

| Path | Why it was archived | To bring it back |
|---|---|---|
| `runtime/` (JIT, GPU, WASM, registry, executor) | written for a parent package: `from ..core.errors import VireoRuntimeError, VireoTimeoutError`; those classes do not exist | move into `src/vireo/runtime/` during the package move, add the two error classes to `core/errors.py`, then fix the next import error — the code has never run in this repository |
| `language/` (Vireo DSL: lexer, parser, compiler, stdlib, examples, `.lark` grammars) | `language/__init__.py` imports `.grammar_core`, but only `grammar_core.lark` exists | add a `grammar_core.py` that loads the grammar (requires `lark`), restore, add tests |
| `extensions/compiler.py`, `extensions/semantic.py` | import `extensions.ast`, which does not exist (the AST lives in `language/ast.py`) | restore together with `language/`, importing `language.ast` |
| `edge/` (Raspberry Pi / mobile) | `edge/__init__.py` imports `optimize_for_pi`, which `edge/raspberry_pi.py` does not define | fix the export, restore, add tests |
| `protocol/examples/multi_agent_demo.py`, `protocol/examples/negotiation_demo.py` | import `MasterAgent`, no longer exported by `protocol.agents` | rewrite against `protocol.negotiation.run_negotiation` (see `protocol/examples/crypto_demo.py` for the current style) |
| `protocol/tests/test_agents.py` | imports `ROLES`, no longer exported by `protocol.agents` | rewrite against the current `protocol.agents` API |
| `tests/fuzz/fuzz_parser.py` | fuzzes `language/` | restore with `language/` |
| `tests/performance/benchmark_gpu.py`, `benchmark_jit.py` | benchmark `runtime/` | restore with `runtime/` |

Restoring a file: `git mv archive/<path> <path>`, then make
`python scripts/import_check.py` and `python -m pytest` pass again.
