"""FastAPI application for the local bridge."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from personal_agent.health import probe

from .config import token_matches
from .schemas import ChatRequest, ChatResponse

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
    readiness without holding the token. `/chat` requires the session token.
    """
    app = FastAPI(title="Personal Agent Bridge", version="0.1.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return probe()

    @app.post("/chat", dependencies=[Depends(verify_token)])
    def chat(request: ChatRequest) -> ChatResponse:
        # Slice 1: deterministic echo. Slice 2 replaces this with the model adapter.
        return ChatResponse(
            reply=f"echo: {request.message}",
            conversation_id=request.conversation_id or "default",
        )

    return app
