"""Provider selection from non-secret configuration."""

from __future__ import annotations

import os

from .base import ModelProvider, ProviderError
from .mock import MockProvider
from .openai_compatible import create_provider

PROVIDER_ENV = "AGENT_PROVIDER"
DEFAULT_PROVIDER = "openai"


def get_provider(
    model: str | None = None, allow_paid: bool = False
) -> ModelProvider:
    """Return the configured provider. Unknown values fail closed."""
    name = os.environ.get(PROVIDER_ENV, DEFAULT_PROVIDER).strip().lower()
    if name == "mock":
        return MockProvider()
    if name == "openai":
        return create_provider(model=model, allow_paid=allow_paid)
    raise ProviderError(f"unknown provider: {name!r}")
