"""
Base LLM client interface.
"""

import json
from abc import ABC, abstractmethod
from typing import Dict, Optional, Type

from loguru import logger
from pydantic import BaseModel, ValidationError

JSON_INSTRUCTION = (
    "\n\nYou MUST respond with valid JSON only. No markdown, no explanation, just pure JSON."
)


def parse_json(text: str):
    """Parse JSON from an LLM reply, stripping ```json fences if present."""
    text = text.strip()
    if text.startswith("```json"):
        text = text[7:]
    if text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return json.loads(text.strip())


class BaseLLMClient(ABC):
    """Abstract base class for LLM clients."""

    @abstractmethod
    def complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 2000,
        **kwargs
    ) -> str:
        """
        Generate completion from prompt.

        Args:
            prompt: User prompt
            system_prompt: System prompt (instructions)
            temperature: Sampling temperature (0-1)
            max_tokens: Maximum tokens to generate
            **kwargs: Additional provider-specific parameters

        Returns:
            Generated text
        """
        pass

    def complete_json(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 2000,
        schema: Optional[Type[BaseModel]] = None,
        **kwargs
    ) -> Dict:
        """
        Generate a JSON completion, validated against `schema` if given.

        Retries once with the parse/validation error appended, then raises ValueError.
        """
        system_prompt = (
            system_prompt or "You are a helpful assistant that responds in JSON format."
        ) + JSON_INSTRUCTION

        for attempt in range(2):
            text = self.complete(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                **kwargs,
            )
            try:
                data = parse_json(text)
                if schema is not None:
                    schema.model_validate(data)
                return data
            except (json.JSONDecodeError, ValidationError) as e:
                if attempt:
                    logger.error(f"Invalid JSON from LLM after retry: {e}")
                    logger.error(f"Response text: {text[:500]}")
                    raise ValueError(f"Invalid JSON response from LLM: {e}") from e
                logger.warning(f"Invalid JSON from LLM, retrying once: {e}")
                prompt = (
                    f"{prompt}\n\nYour previous reply was invalid:\n{e}\n"
                    "Reply again with corrected, valid JSON only."
                )

    @abstractmethod
    def is_available(self) -> bool:
        """Check if LLM service is available."""
        pass
