"""
Claude LLM client (official Anthropic SDK).
"""

from typing import Optional

import anthropic
from loguru import logger

from .base import BaseLLMClient


class ClaudeClient(BaseLLMClient):
    """Anthropic Claude client."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "claude-sonnet-5-5",
        timeout: int = 120,
        max_retries: int = 3,
    ):
        # api_key=None lets the SDK resolve ANTHROPIC_API_KEY / an `ant auth login` profile
        self.client = anthropic.Anthropic(
            api_key=api_key, timeout=timeout, max_retries=max_retries
        )
        self.model = model
        logger.info(f"Claude client initialized with model: {model}")

    def complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 2000,
        **kwargs
    ) -> str:
        """Generate completion from Claude."""
        # temperature is ignored: current Claude models reject non-default sampling params
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system_prompt or anthropic.omit,
            messages=[{"role": "user", "content": prompt}],
            # re-run on a server-chosen model if this one declines for policy reasons
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        logger.debug(
            f"{response.model} tokens: in={response.usage.input_tokens} "
            f"out={response.usage.output_tokens} stop={response.stop_reason}"
        )
        if response.stop_reason == "refusal":
            raise RuntimeError(f"Claude refused the request: {response.stop_details}")
        if response.stop_reason == "max_tokens":
            logger.warning(f"Claude hit max_tokens={max_tokens}; output may be truncated")
        return "".join(b.text for b in response.content if b.type == "text")

    def is_available(self) -> bool:
        """Check if the Anthropic API is reachable with these credentials."""
        try:
            self.client.models.list(limit=1)
            return True
        except Exception as e:
            logger.warning(f"Claude availability check failed: {e}")
            return False
