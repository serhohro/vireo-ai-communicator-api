"""
Vireo Transport Package

Transport layer adapters for agent communication.

Provides:
- Redis transport (pub/sub, queue)       — requires ``redis``
- WebSocket transport (bidirectional)    — requires ``websockets``
- gRPC transport (high-performance RPC)  — requires ``grpcio``
- HTTP transport (REST API)              — requires ``aiohttp``

Each transport is imported lazily on first attribute access, so a missing
optional dependency only affects the transport that needs it.
"""

from importlib import import_module

_LAZY = {
    "RedisTransport": ".redis",
    "RedisConfig": ".redis",
    "WebSocketTransport": ".websocket",
    "WebSocketConfig": ".websocket",
    "GRPCTransport": ".grpc",
    "GRPCConfig": ".grpc",
    "HTTPTransport": ".http",
    "HTTPConfig": ".http",
}

__all__ = list(_LAZY)


def __getattr__(name: str):
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module, __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
