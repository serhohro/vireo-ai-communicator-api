"""
One registry and one call path for every LLM provider Vireo can use.

    complete(provider_id, system, prompt, max_tokens=..., json_schema=...) -> LLMResult

Non-Anthropic providers are called over their HTTP APIs with ``requests``;
Claude goes through the official ``anthropic`` SDK (protocol/llm_anthropic.py).
Every failure (no key, unreachable, HTTP error, refusal, empty output) raises
``LLMUnavailable`` so callers can fall back predictably.

Model names default to the values below and can be overridden per provider
with ``VIREO_<PROVIDER>_MODEL`` (e.g. VIREO_OPENAI_MODEL). Provider model
catalogues change often; check the defaults against each provider's docs.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from core.config import config


class LLMUnavailable(Exception):
    """The provider could not produce a usable answer (caller should fall back)."""


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    raw: dict = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    name: str
    country: str
    kind: str                      # ollama | openai_compat | anthropic | gemini | cohere | aleph_alpha
    key_env: Optional[str]         # None = no key needed (local)
    default_model: str
    base_url: str = ""

    @property
    def model(self) -> str:
        return os.getenv(f"VIREO_{self.id.upper()}_MODEL", "") or self.default_model


PROVIDERS: dict[str, ProviderSpec] = {p.id: p for p in [
    ProviderSpec("ollama", "Ollama", "local", "ollama", None, ""),   # model: VIREO_OLLAMA_MODEL or first installed
    ProviderSpec("mistral", "Mistral AI", "FR", "openai_compat", "MISTRAL_API_KEY", "mistral-small-latest",
                 "https://api.mistral.ai/v1"),
    ProviderSpec("aleph_alpha", "Aleph Alpha", "DE", "aleph_alpha", "ALEPH_ALPHA_API_KEY", "luminous-base",
                 "https://api.aleph-alpha.com"),
    ProviderSpec("cohere", "Cohere", "CH", "cohere", "COHERE_API_KEY", "command-r-plus",
                 "https://api.cohere.com/v2"),
    ProviderSpec("qwen", "Qwen AI", "CN", "openai_compat", "QWEN_API_KEY", "qwen-plus",
                 "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"),
    ProviderSpec("openai", "OpenAI GPT", "US", "openai_compat", "OPENAI_API_KEY", "gpt-4o-mini",
                 "https://api.openai.com/v1"),
    ProviderSpec("claude", "Claude", "US", "anthropic", "ANTHROPIC_API_KEY", "claude-opus-5-5"),
    ProviderSpec("gemini", "Gemini", "US", "gemini", "GEMINI_API_KEY", "gemini-2.0-flash",
                 "https://generativelanguage.googleapis.com/v1beta"),
    ProviderSpec("deepseek", "DeepSeek", "CN", "openai_compat", "DEEPSEEK_API_KEY", "deepseek-chat",
                 "https://api.deepseek.com/v1"),
]}


# ───────────────────────── configuration / discovery ─────────────────────────

def _key(spec: ProviderSpec) -> str:
    return os.getenv(spec.key_env, "") if spec.key_env else ""


_ollama_cache: dict[str, Any] = {"at": 0.0, "models": None}


def ollama_models(refresh_sec: float = 30.0) -> list[str]:
    """Installed Ollama models ([] if the server is unreachable). Cached briefly."""
    import requests

    now = time.monotonic()
    if _ollama_cache["models"] is not None and now - _ollama_cache["at"] < refresh_sec:
        return _ollama_cache["models"]
    try:
        r = requests.get(f"{config.OLLAMA_URL}/api/tags", timeout=1.5)
        r.raise_for_status()
        models = [m["name"] for m in r.json().get("models", []) if m.get("name")]
    except Exception:
        models = []
    _ollama_cache.update(at=now, models=models)
    return models


def model_for(provider_id: str) -> str:
    spec = PROVIDERS[provider_id]
    if spec.kind == "ollama":
        explicit = os.getenv("VIREO_OLLAMA_MODEL", "")
        if explicit:
            return explicit
        models = ollama_models()
        return models[0] if models else ""
    return spec.model


def is_configured(provider_id: str) -> bool:
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        return False
    if spec.kind == "ollama":
        return bool(model_for(provider_id))
    if spec.kind == "anthropic":
        # The SDK can also authenticate from ANTHROPIC_AUTH_TOKEN or an
        # `ant auth login` profile; VIREO_CLAUDE_ENABLED=1 opts into those.
        return bool(_key(spec) or os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("VIREO_CLAUDE_ENABLED") == "1")
    return bool(_key(spec))


def describe(provider_id: str) -> dict:
    spec = PROVIDERS[provider_id]
    configured = is_configured(provider_id)
    return {
        "id": spec.id,
        "name": spec.name,
        "country": spec.country,
        "requires_key": spec.key_env is not None,
        "env": spec.key_env,
        "configured": configured,
        "callable": configured,
        "model": model_for(provider_id) if configured or spec.kind != "ollama" else "",
    }


# ───────────────────────── calls ─────────────────────────

def _post(url: str, *, headers: dict, body: dict, timeout: float) -> dict:
    import requests

    try:
        r = requests.post(url, headers=headers, json=body, timeout=timeout)
    except requests.RequestException as e:
        raise LLMUnavailable(f"request failed: {type(e).__name__}: {e}") from None
    if r.status_code >= 400:
        raise LLMUnavailable(f"HTTP {r.status_code}: {r.text[:200]}")
    try:
        return r.json()
    except ValueError:
        raise LLMUnavailable("response is not JSON") from None


def _ollama(spec, model, system, prompt, max_tokens, json_schema, timeout):
    body = {
        "model": model,
        "stream": False,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "options": {"num_predict": max_tokens},
    }
    if json_schema is not None:
        body["format"] = json_schema          # Ollama structured outputs
    data = _post(f"{config.OLLAMA_URL}/api/chat", headers={}, body=body, timeout=timeout)
    return ((data.get("message") or {}).get("content", ""),
            data.get("prompt_eval_count", 0), data.get("eval_count", 0), data)


def _openai_compat(spec, model, system, prompt, max_tokens, json_schema, timeout):
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    if json_schema is not None:
        body["response_format"] = {"type": "json_object"}
    data = _post(f"{spec.base_url}/chat/completions",
                 headers={"Authorization": f"Bearer {_key(spec)}"}, body=body, timeout=timeout)
    try:
        text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise LLMUnavailable("unexpected response shape") from None
    usage = data.get("usage") or {}
    return text, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), data


def _gemini(spec, model, system, prompt, max_tokens, json_schema, timeout):
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": max_tokens},
    }
    if json_schema is not None:
        body["generationConfig"]["responseMimeType"] = "application/json"
    data = _post(f"{spec.base_url}/models/{model}:generateContent",
                 headers={"x-goog-api-key": _key(spec)}, body=body, timeout=timeout)
    try:
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError, TypeError):
        raise LLMUnavailable("unexpected response shape (blocked or empty)") from None
    usage = data.get("usageMetadata") or {}
    return text, usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0), data


def _cohere(spec, model, system, prompt, max_tokens, json_schema, timeout):
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    if json_schema is not None:
        body["response_format"] = {"type": "json_object"}
    data = _post(f"{spec.base_url}/chat", headers={"Authorization": f"Bearer {_key(spec)}"},
                 body=body, timeout=timeout)
    try:
        text = "".join(c.get("text", "") for c in data["message"]["content"])
    except (KeyError, TypeError):
        raise LLMUnavailable("unexpected response shape") from None
    tokens = ((data.get("usage") or {}).get("tokens") or {})
    return text, tokens.get("input_tokens", 0), tokens.get("output_tokens", 0), data


def _aleph_alpha(spec, model, system, prompt, max_tokens, json_schema, timeout):
    body = {"model": model, "prompt": f"{system}\n\n{prompt}\n", "maximum_tokens": max_tokens}
    data = _post(f"{spec.base_url}/complete", headers={"Authorization": f"Bearer {_key(spec)}"},
                 body=body, timeout=timeout)
    try:
        text = data["completions"][0]["completion"]
    except (KeyError, IndexError, TypeError):
        raise LLMUnavailable("unexpected response shape") from None
    return text, data.get("num_tokens_prompt_total", 0), data.get("num_tokens_generated", 0), data


def _anthropic(spec, model, system, prompt, max_tokens, json_schema, timeout):
    from protocol.llm_anthropic import claude_complete

    return claude_complete(model, system, prompt, max_tokens=max_tokens,
                           json_schema=json_schema, timeout=timeout)


_CALLERS: dict[str, Callable] = {
    "ollama": _ollama,
    "openai_compat": _openai_compat,
    "gemini": _gemini,
    "cohere": _cohere,
    "aleph_alpha": _aleph_alpha,
    "anthropic": _anthropic,
}


def complete(
    provider_id: str,
    system: str,
    prompt: str,
    *,
    max_tokens: Optional[int] = None,
    json_schema: Optional[dict] = None,
    timeout: Optional[float] = None,
) -> LLMResult:
    """One completion. Raises LLMUnavailable on any failure."""
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        raise LLMUnavailable(f"unknown provider: {provider_id}")
    if not is_configured(provider_id):
        reason = f"set {spec.key_env}" if spec.key_env else "Ollama not reachable or no model installed"
        raise LLMUnavailable(f"provider '{provider_id}' not configured ({reason})")
    model = model_for(provider_id)
    max_tokens = max_tokens or config.LLM_MAX_TOKENS
    timeout = timeout or config.LLM_TIMEOUT_SEC
    start = time.monotonic()
    text, tin, tout, raw = _CALLERS[spec.kind](spec, model, system, prompt, max_tokens, json_schema, timeout)
    if not (text or "").strip():
        raise LLMUnavailable("empty completion")
    return LLMResult(text=text, provider=provider_id, model=model, input_tokens=int(tin or 0),
                     output_tokens=int(tout or 0), latency_ms=int((time.monotonic() - start) * 1000), raw=raw)


# ───────────────────────── legacy adapter ─────────────────────────

class _ProviderClient:
    """Minimal object for code written against the old ``create_llm_provider`` API."""

    def __init__(self, provider_id: str):
        self.provider_id = provider_id

    @property
    def name(self) -> str:
        return self.provider_id

    def is_configured(self) -> bool:
        return is_configured(self.provider_id)

    def generate(self, prompt: str, system: str = "You are a helpful assistant.", **kwargs) -> LLMResult:
        return complete(self.provider_id, system, prompt, max_tokens=kwargs.get("max_tokens"))


def create_llm_provider(name: str = "ollama") -> _ProviderClient:
    if name not in PROVIDERS:
        raise ValueError(f"unknown provider {name!r}; known: {', '.join(PROVIDERS)}")
    return _ProviderClient(name)
