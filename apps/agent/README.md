# Personal Agent (Python runtime)

Local AI engine and tool runtime for the desktop companion.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

The runtime binds only to `127.0.0.1`. Secrets are read from the Windows
Credential Manager, never from source files or committed `.env` files.
