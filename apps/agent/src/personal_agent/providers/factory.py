"""Provider selection from non-secret configuration."""

from __future__ import annotations

import os

from .base import ModelProvider, ProviderError
from .mock import MockProvider
from .openai_compatible import create_provider

PROVIDER_ENV = "AGENT_PROVIDER"
DEFAULT_PROVIDER = "openai"


def get_provider(
    model: str | None = None,
    allow_paid: bool = False,
    workload: str = "conversation",
) -> ModelProvider:
    """Return the configured provider. Unknown values fail closed."""
    name = os.environ.get(PROVIDER_ENV, DEFAULT_PROVIDER).strip().lower()
    if name == "mock":
        return MockProvider()
    if name == "local":
        # An explicit model here would normally be a cloud routing id from
        # ModelRouting. Never send those to a local endpoint.
        return create_local_provider(workload=workload)
    if name == "openai":
        from personal_agent.preferences import get_local_model

        local = get_local_model()
        if local.enabled:
            return create_local_provider(workload=workload)
        return create_provider(model=model, allow_paid=allow_paid)
    raise ProviderError(f"unknown provider: {name!r}")


def create_local_provider(
    model: str | None = None, workload: str = "conversation"
) -> ModelProvider:
    """Build a provider for a local Ollama/LM Studio OpenAI-compatible endpoint."""
    from personal_agent.local_models import resolve_local_model
    from personal_agent.preferences import get_local_model
    from personal_agent.providers.openai_compatible import OpenAICompatibleProvider

    local = get_local_model()
    selected = model or str(getattr(local, workload, local.conversation))
    resolved = resolve_local_model(selected)
    return OpenAICompatibleProvider(
        base_url=local.base_url.rstrip("/"),
        model=resolved,
        api_key="local",
        allow_paid=True,  # local models have no gateway pricing metadata
        local=True,
    )
