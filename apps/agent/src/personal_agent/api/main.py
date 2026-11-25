"""Entry point: ``python -m personal_agent.api.main``."""

from __future__ import annotations

import uvicorn

from .app import create_app
from .config import get_bind_host, get_bind_port, get_session_token


def main() -> None:
    # Configuration is validated before binding, so an unsafe setup fails closed.
    host = get_bind_host()
    port = get_bind_port()
    get_session_token()  # fail fast if no token was supplied
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
