"""Request/response shapes mirrored from `packages/contracts`."""

from __future__ import annotations

from pydantic import AliasGenerator, BaseModel, ConfigDict, Field


def to_camel(name: str) -> str:
    """Convert snake_case field names to the camelCase used by the TS contract."""
    head, *tail = name.split("_")
    return head + "".join(part.capitalize() for part in tail)


class ContractModel(BaseModel):
    """Base model that accepts and emits camelCase names."""

    model_config = ConfigDict(
        alias_generator=AliasGenerator(
            validation_alias=to_camel,
            serialization_alias=to_camel,
        ),
        populate_by_name=True,
    )


class ChatRequest(ContractModel):
    """Input to a chat turn."""

    message: str = Field(min_length=1)
    conversation_id: str | None = None


class ChatResponse(ContractModel):
    """Output of a chat turn."""

    reply: str
    conversation_id: str
