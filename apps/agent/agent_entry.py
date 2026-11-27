"""PyInstaller entry point for the bundled agent runtime.

The agent is built with --windowed, so Windows gives it no console and both
stdout/stderr are None. Uvicorn's log formatter calls ``isatty()`` on stderr,
which crashes the process unless we replace the missing streams. We send logs
to a file in the temp directory so failures remain diagnosable.
"""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path


class _NullStream(io.TextIOBase):
    def write(self, text: str) -> int:
        return len(text)

    def isatty(self) -> bool:
        return False


def _prepare_streams() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log = Path(tempfile.gettempdir()) / "personal-agent-agent.log"
        stream = log.open("a", encoding="utf-8")
    except OSError:
        stream = _NullStream()  # type: ignore[assignment]
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


if __name__ == "__main__":
    _prepare_streams()
    from personal_agent.api.main import main

    main()
