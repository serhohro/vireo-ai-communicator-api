"""
Claude provider for Vireo, via the official Anthropic Python SDK.

Kept separate from the HTTP-based providers in protocol/llm_providers.py.
Model: VIREO_CLAUDE_MODEL (default ``claude-opus-5-5``). Credentials are
resolved by the SDK (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, or an
``ant auth login`` profile).

Request shape notes for claude-opus-5-5:
  * thinking is always on (adaptive); depth is set with output_config.effort
    ("low" here: a short, bounded decision);
  * no temperature/top_p (rejected by the API);
  * JSON is enforced with structured outputs (output_config.format);
  * server-side refusal fallbacks are enabled ("default" routing) — if the
    whole chain still refuses, stop_reason == "refusal" and we raise
    LLMUnavailable so Vireo falls back to its deterministic policy.
"""

from __future__ import annotations

from typing import Optional

from protocol.llm_providers import LLMUnavailable

_client = None


def _get_client(timeout: float):
    global _client
    import anthropic

    if _client is None:
        _client = anthropic.Anthropic(max_retries=2)
    return _client.with_options(timeout=timeout)


def claude_complete(model: str, system: str, prompt: str, *, max_tokens: int,
                    json_schema: Optional[dict], timeout: float):
    import anthropic

    output_config: dict = {"effort": "low"}
    if json_schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": json_schema}
    try:
        response = _get_client(timeout).beta.messages.create(
            model=model,
            # Adaptive thinking shares this budget; leave room beyond the answer.
            max_tokens=max(max_tokens, 2048),
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config=output_config,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError:
        raise LLMUnavailable("Claude: authentication failed (check ANTHROPIC_API_KEY)") from None
    except anthropic.RateLimitError:
        raise LLMUnavailable("Claude: rate limited") from None
    except anthropic.APIStatusError as e:
        raise LLMUnavailable(f"Claude: HTTP {e.status_code}: {e.message}") from None
    except anthropic.APIConnectionError:
        raise LLMUnavailable("Claude: connection error") from None

    if response.stop_reason == "refusal":
        category = getattr(response.stop_details, "category", None) if response.stop_details else None
        raise LLMUnavailable(f"Claude refused the request (category: {category})")
    if response.stop_reason == "max_tokens":
        raise LLMUnavailable("Claude: answer truncated (max_tokens)")
    text = next((b.text for b in response.content if b.type == "text"), "")
    usage = response.usage
    raw = {"id": response.id, "model": response.model, "stop_reason": response.stop_reason}
    return text, getattr(usage, "input_tokens", 0), getattr(usage, "output_tokens", 0), raw

