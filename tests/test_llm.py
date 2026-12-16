"""
Tests for the provider-generic LLM layer (no network).
"""

import subprocess
import sys

import pytest
from pydantic import BaseModel

from backend.config import settings
from backend.llm import (
    BaseLLMClient,
    ClaudeClient,
    OllamaClient,
    OpenRouterClient,
    get_llm,
)


class FakeLLM(BaseLLMClient):
    """Returns canned replies in order and records the prompts it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def complete(self, prompt, system_prompt=None, temperature=0.1, max_tokens=2000, **kwargs):
        self.prompts.append(prompt)
        return self.replies.pop(0)

    def is_available(self):
        return True


class Item(BaseModel):
    name: str
    count: int


def test_strips_json_fences():
    llm = FakeLLM('```json\n{"name": "STB", "count": 2}\n```')
    assert llm.complete_json("p") == {"name": "STB", "count": 2}


def test_validates_against_schema():
    llm = FakeLLM('{"name": "BIAT", "count": 1}')
    assert llm.complete_json("p", schema=Item) == {"name": "BIAT", "count": 1}


def test_retries_once_with_error_then_succeeds():
    llm = FakeLLM('{"name": "BIAT"}', '{"name": "BIAT", "count": 3}')
    assert llm.complete_json("p", schema=Item)["count"] == 3
    assert len(llm.prompts) == 2
    assert "count" in llm.prompts[1]  # validation error is fed back


def test_raises_after_second_invalid_reply():
    llm = FakeLLM("not json", "still not json")
    with pytest.raises(ValueError):
        llm.complete_json("p")
    assert len(llm.prompts) == 2


@pytest.mark.parametrize(
    "provider,cls",
    [
        ("claude", ClaudeClient),
        ("ollama", OllamaClient),
        ("openrouter", OpenRouterClient),
        ("openai_compatible", OpenRouterClient),
    ],
)
def test_get_llm_selects_class(monkeypatch, provider, cls):
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "")
    assert type(get_llm(provider)) is cls


def test_get_llm_model_override_and_openai_compatible_base_url(monkeypatch):
    monkeypatch.setattr(settings, "openai_compatible_base_url", "http://llm.local/v1/")
    llm = get_llm("openai_compatible", model="my-model")
    assert llm.base_url == "http://llm.local/v1"
    assert llm.model == "my-model"


def test_get_llm_unknown_provider():
    with pytest.raises(ValueError):
        get_llm("nope")


def test_import_does_not_load_sdks():
    code = "import sys, backend.llm; print(sorted({'anthropic', 'ollama'} & set(sys.modules)))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


@pytest.mark.parametrize("provider,sdk", [("claude", "anthropic"), ("ollama", "ollama")])
def test_missing_sdk_names_the_extra(monkeypatch, provider, sdk):
    monkeypatch.setitem(sys.modules, sdk, None)  # makes `import <sdk>` fail
    for mod in ("claude_client", "ollama_client"):
        monkeypatch.delitem(sys.modules, f"backend.llm.{mod}", raising=False)
    with pytest.raises(ImportError, match=rf"uv sync --extra {provider}"):
        get_llm(provider)
