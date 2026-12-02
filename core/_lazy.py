"""
PEP 562 lazy re-exports for package ``__init__`` modules.

Importing a single leaf module (e.g. ``core.crypto.blake2b``) must not drag in
PyNaCl, sqlite3 and the whole protocol stack just because a parent package's
``__init__`` re-exports them. Names listed in ``exports`` are imported on
first attribute access; unknown names fall back to importing a submodule of
the same name, so ``core.protocol.state`` keeps working after
``import core.protocol``.
"""

from importlib import import_module


def lazy_exports(package: str, exports: dict, namespace: dict):
    """Return ``(__getattr__, __dir__)`` for a package exposing ``exports`` lazily.

    ``exports`` maps public name -> absolute module path that defines it.
    """
    def __getattr__(name: str):
        module = exports.get(name)
        if module is not None:
            value = getattr(import_module(module), name)
        else:
            try:
                value = import_module(f"{package}.{name}")
            except ModuleNotFoundError as e:
                if e.name != f"{package}.{name}":
                    raise
                raise AttributeError(f"module {package!r} has no attribute {name!r}") from None
        namespace[name] = value
        return value

    def __dir__():
        return sorted(set(namespace) | set(exports))

    return __getattr__, __dir__
