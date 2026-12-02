"""
Backward-compatible import path for LLM providers.

The implementation lives in protocol/llm_providers.py (single registry and
call path for every provider; Claude via the official SDK in
protocol/llm_anthropic.py). New code should import from there.
"""

from protocol.llm_providers import (  # noqa: F401
    PROVIDERS,
    LLMResult,
    LLMResult as LLMResponse,
    LLMUnavailable,
    complete,
    create_llm_provider,
    describe,
    is_configured,
)
