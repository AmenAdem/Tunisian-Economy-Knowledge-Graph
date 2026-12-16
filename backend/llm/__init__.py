"""
LLM abstraction layer.

Supports multiple LLM providers: Claude, OpenRouter, Ollama, any OpenAI-compatible server.
"""

import importlib
from typing import Any

from backend.config import settings

from .base import BaseLLMClient
from .openrouter_client import OpenRouterClient

# Client class -> (module, uv extra, SDK it imports). Resolved on first access so
# that importing backend.llm doesn't need the anthropic or ollama SDK.
_LAZY = {
    "ClaudeClient": ("claude_client", "claude", "anthropic"),
    "OllamaClient": ("ollama_client", "ollama", "ollama"),
}


def _load(name: str) -> Any:
    module, extra, sdk = _LAZY[name]
    try:
        return getattr(importlib.import_module(f".{module}", __name__), name)
    except ModuleNotFoundError as e:
        if e.name != sdk:
            raise
        raise ImportError(
            f"{name} needs the {sdk!r} package: run `uv sync --extra {extra}`"
        ) from e


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        return _load(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_llm(provider: str | None = None, model: str | None = None) -> BaseLLMClient:
    """Build the LLM client for `provider` (default: settings.llm_provider)."""
    provider = provider or settings.llm_provider
    model = model or settings.llm_model or None

    if provider == "claude":
        return _load("ClaudeClient")(
            api_key=settings.anthropic_api_key or None,
            model=model or settings.anthropic_model,
        )
    if provider == "ollama":
        return _load("OllamaClient")(host=settings.ollama_host, model=model or settings.ollama_model)
    if provider == "openrouter":
        return OpenRouterClient(
            api_key=settings.openrouter_api_key,
            model=model or settings.openrouter_model,
            base_url=settings.openrouter_base_url,
            timeout=settings.openrouter_timeout,
            max_retries=settings.openrouter_max_retries,
        )
    if provider == "openai_compatible":
        # OpenRouter speaks the OpenAI chat-completions API, so point it elsewhere
        return OpenRouterClient(
            api_key=settings.openai_compatible_api_key,
            model=model or settings.openai_compatible_model,
            base_url=settings.openai_compatible_base_url,
            timeout=settings.openrouter_timeout,
            max_retries=settings.openrouter_max_retries,
        )
    raise ValueError(f"Unknown LLM provider: {provider!r}")


__all__ = ["BaseLLMClient", "ClaudeClient", "OpenRouterClient", "OllamaClient", "get_llm"]
