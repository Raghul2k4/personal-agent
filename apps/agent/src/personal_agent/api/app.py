"""FastAPI application for the local bridge."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from personal_agent.health import probe
from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider
from personal_agent.runtime import broker
from personal_agent.security.audit import list_audit
from personal_agent.storage.conversations import (
    append_message,
    create_conversation,
    get_conversation,
    get_messages,
    list_conversations,
)
from personal_agent.storage.database import initialize, open_database

from .config import token_matches
from .schemas import (
    ApprovalDecisionRequest,
    ChatRequest,
    ChatResponse,
    ConversationSummary,
    MessageRecord,
)
from .streaming import chat_events

_bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def verify_token(credentials: Credentials = None) -> None:
    """Reject requests without a valid session token."""
    if credentials is None or not token_matches(credentials.credentials):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid session token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _resolve_conversation(connection: sqlite3.Connection, requested: str | None) -> str:
    """Reuse an existing conversation or create a new one."""
    if requested and get_conversation(connection, requested) is not None:
        return requested
    return create_conversation(connection).id


def create_app() -> FastAPI:
    """Build the bridge application, including local storage migrations."""
    initialize()
    app = FastAPI(title="Personal Agent Bridge", version="0.1.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return probe()

    @app.get("/conversations", dependencies=[Depends(verify_token)])
    def conversations() -> list[ConversationSummary]:
        with open_database() as connection:
            return [
                ConversationSummary(**vars(item))
                for item in list_conversations(connection)
            ]

    @app.get("/conversations/{conversation_id}/messages", dependencies=[Depends(verify_token)])
    def messages(conversation_id: str) -> list[MessageRecord]:
        with open_database() as connection:
            return [
                MessageRecord(**vars(item))
                for item in get_messages(connection, conversation_id)
            ]

    @app.get("/audit", dependencies=[Depends(verify_token)])
    def audit() -> list[dict[str, object]]:
        """Recent tool permission decisions, for the Activity Center."""
        with open_database() as connection:
            return list_audit(connection)

    @app.post("/approvals/{approval_id}/decide", dependencies=[Depends(verify_token)])
    async def decide_approval(
        approval_id: str, decision: ApprovalDecisionRequest
    ) -> dict[str, bool]:
        """Resolve a pending approval and unblock the waiting chat stream."""
        accepted = broker.decide(
            approval_id, decision.approved, decision.remember
        )
        if not accepted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="approval is not pending",
            )
        return {"ok": True}

    @app.post("/chat", dependencies=[Depends(verify_token)])
    async def chat(request: ChatRequest) -> ChatResponse:
        """Non-streaming turn: persist both sides and return the full reply."""
        with open_database() as connection:
            conversation_id = _resolve_conversation(connection, request.conversation_id)
            append_message(connection, conversation_id, "user", request.message)

        try:
            provider = get_provider()
            reply = ""
            async for chunk in provider.stream(
                [Message(role="user", content=request.message)]
            ):
                reply += chunk.text
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        with open_database() as connection:
            append_message(connection, conversation_id, "assistant", reply)
        return ChatResponse(reply=reply, conversation_id=conversation_id)

    @app.post("/chat/stream", dependencies=[Depends(verify_token)])
    async def chat_stream(request: ChatRequest) -> StreamingResponse:
        """Streaming turn: persist the user turn, then stream typed SSE frames."""
        with open_database() as connection:
            conversation_id = _resolve_conversation(connection, request.conversation_id)
            append_message(connection, conversation_id, "user", request.message)
        return StreamingResponse(
            chat_events(request, conversation_id), media_type="text/event-stream"
        )

    return app
