"""Provider selection from non-secret configuration."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable

from .base import Message, ModelProvider, ProviderError, StreamChunk
from .mock import MockProvider
from .openai_compatible import create_provider

PROVIDER_ENV = "AGENT_PROVIDER"
DEFAULT_PROVIDER = "openai"

FallbackNotice = Callable[[str, str, str], None]


def _selected_runtime(workload: str) -> str:
    """Which runtime a workload uses, accounting for hybrid mode."""
    from personal_agent.preferences import get_local_model

    local = get_local_model()
    if local.mode == "local":
        return "local"
    if local.mode == "hybrid":
        return local.workloads.get(workload, "cloud")
    return "cloud"


def get_runtime(workload: str = "conversation") -> str:
    """Public helper for activity events ("local" or "cloud")."""
    return _selected_runtime(workload)


def _build(
    runtime: str,
    model: str | None,
    allow_paid: bool,
    workload: str,
    reasoning_effort: str = "",
) -> ModelProvider:
    if runtime == "local":
        # The gateway reasoning hint is not part of Ollama/LM Studio's
        # OpenAI-compatible API, so local requests stay plain.
        return create_local_provider(workload=workload)
    return create_provider(
        model=model, allow_paid=allow_paid, reasoning_effort=reasoning_effort
    )


def get_provider(
    model: str | None = None,
    allow_paid: bool = False,
    workload: str = "conversation",
    reasoning_effort: str = "",
) -> ModelProvider:
    """Return the configured provider. Unknown values fail closed."""
    name = os.environ.get(PROVIDER_ENV, DEFAULT_PROVIDER).strip().lower()
    if name == "mock":
        return MockProvider()
    if name == "local":
        return _build("local", model, allow_paid, workload, reasoning_effort)
    if name != "openai":
        raise ProviderError(f"unknown provider: {name!r}")
    return _build(
        _selected_runtime(workload), model, allow_paid, workload, reasoning_effort
    )


def get_fallback_provider(
    workload: str = "conversation",
    model: str | None = None,
    allow_paid: bool = False,
    reasoning_effort: str = "",
) -> ModelProvider | None:
    """The other runtime in hybrid mode, or None when fallback is disabled."""
    from personal_agent.preferences import get_local_model

    if get_local_model().mode != "hybrid":
        return None
    chosen = _selected_runtime(workload)
    other = "cloud" if chosen == "local" else "local"
    return _build(other, model, allow_paid, workload, reasoning_effort)


class FallbackProvider:
    """Try one runtime, then the other, announcing the switch.

    Used only in hybrid mode. A cloud routing id is never sent to the local
    endpoint and vice versa: each provider is built from its own runtime.
    """

    def __init__(
        self,
        primary: ModelProvider,
        fallback: ModelProvider,
        primary_name: str,
        fallback_name: str,
        on_fallback: FallbackNotice | None = None,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._primary_name = primary_name
        self._fallback_name = fallback_name
        self._on_fallback = on_fallback

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, object]] | None = None,
    ) -> AsyncIterator[StreamChunk]:
        try:
            async for chunk in self._primary.stream(messages, tools):
                yield chunk
            return
        except Exception as exc:
            if self._on_fallback:
                self._on_fallback(self._primary_name, self._fallback_name, str(exc))

        async for chunk in self._fallback.stream(messages, tools):
            yield chunk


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
