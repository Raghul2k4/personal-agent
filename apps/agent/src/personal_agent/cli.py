"""Small local CLI for secret setup."""

from __future__ import annotations

import sys

from .credentials import store_google_token, store_kilo_key


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in {
        "store-kilo-key",
        "store-google-token",
    }:
        raise SystemExit(
            "usage: python -m personal_agent.cli "
            "[store-kilo-key|store-google-token]"
        )
    # Read from stdin so secrets never appear in process arguments or history.
    if sys.argv[1] == "store-kilo-key":
        store_kilo_key(sys.stdin.read())
        print("Kilo key stored in Windows Credential Manager")
    else:
        store_google_token(sys.stdin.read())
        print("Google token stored in Windows Credential Manager")


if __name__ == "__main__":
    main()
