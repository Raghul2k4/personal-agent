"""Small local CLI for secret setup."""

from __future__ import annotations

import sys

from .credentials import store_kilo_key


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] != "store-kilo-key":
        raise SystemExit("usage: python -m personal_agent.cli store-kilo-key")
    # Read from stdin so the key never appears in process arguments or shell history.
    store_kilo_key(sys.stdin.read())
    print("Kilo key stored in Windows Credential Manager")


if __name__ == "__main__":
    main()
