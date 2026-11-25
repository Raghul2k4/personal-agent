"""FastAPI application for the local bridge."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from personal_agent.health import probe
from personal_agent.providers.base import Message
from personal_agent.providers.factory import get_provider

from .config import token_matches
from .schemas import ChatRequest, ChatResponse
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


def create_app() -> FastAPI:
    """Build the bridge application.

    `/health` is intentionally unauthenticated so a parent process can wait for
    readiness without holding the token. Chat endpoints require the session token.
    """
    app = FastAPI(title="Personal Agent Bridge", version="0.1.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return probe()

    @app.post("/chat", dependencies=[Depends(verify_token)])
    async def chat(request: ChatRequest) -> ChatResponse:
        """Non-streaming turn: aggregate the provider stream into one reply."""
        try:
            provider = get_provider()
            reply = ""
            async for delta in provider.stream(
                [Message(role="user", content=request.message)]
            ):
                reply += delta
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return ChatResponse(
            reply=reply, conversation_id=request.conversation_id or "default"
        )

    @app.post("/chat/stream", dependencies=[Depends(verify_token)])
    async def chat_stream(request: ChatRequest) -> StreamingResponse:
        """Streaming turn: SSE frames with typed events for the native shell."""
        return StreamingResponse(chat_events(request), media_type="text/event-stream")

    return app
