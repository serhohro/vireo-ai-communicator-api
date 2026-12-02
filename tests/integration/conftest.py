"""
Integration tests talk to real services (Redis, WebSocket/gRPC servers,
HTTP endpoints on localhost). They are opt-in:

    VIREO_INTEGRATION=1 pytest tests/integration
"""

import os

collect_ignore_glob = [] if os.getenv("VIREO_INTEGRATION") == "1" else ["test_*.py"]


def pytest_report_header(config):
    if collect_ignore_glob:
        return "integration tests: disabled (set VIREO_INTEGRATION=1 to enable)"
    return "integration tests: enabled"
