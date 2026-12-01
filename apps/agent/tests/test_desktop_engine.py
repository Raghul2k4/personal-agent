"""The desktop engine must keep one STA thread alive and contain failures."""

from __future__ import annotations

import sys
import threading
import types

import pytest

from personal_agent.tools import desktop_engine


@pytest.fixture()
def engine(monkeypatch: pytest.MonkeyPatch) -> desktop_engine.DesktopEngine:
    fake = types.ModuleType("pythoncom")
    fake.CoInitialize = lambda: None  # type: ignore[attr-defined]
    fake.CoUninitialize = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pythoncom", fake)
    monkeypatch.setattr(desktop_engine, "set_dpi_awareness", lambda: True)
    instance = desktop_engine.DesktopEngine()
    yield instance
    instance.shutdown()


def test_initialize_com_security_uses_local_defaults() -> None:
    calls: list[tuple[object, ...]] = []

    class Fake:
        RPC_C_AUTHN_LEVEL_CONNECT = 2
        RPC_C_IMP_LEVEL_IDENTIFY = 2
        EOAC_NONE = 0

        def CoInitializeSecurity(self, *args: object) -> None:
            calls.append(args)

    applied, note = desktop_engine.initialize_com_security(Fake())
    assert applied is True
    assert note == "ok"
    assert calls == [(None, None, None, 2, 2, None, 0, None)]


def test_com_security_failure_is_only_a_note() -> None:
    class Fake:
        RPC_C_AUTHN_LEVEL_CONNECT = 2
        RPC_C_IMP_LEVEL_IDENTIFY = 2
        EOAC_NONE = 0

        def CoInitializeSecurity(self, *args: object) -> None:
            raise RuntimeError("already initialized")

    applied, note = desktop_engine.initialize_com_security(Fake())
    assert applied is False
    assert "already initialized" in note


def test_jobs_run_serially_on_one_thread(engine: desktop_engine.DesktopEngine) -> None:
    def identify() -> int:
        return threading.get_ident()

    ids = [engine.submit(identify) for _ in range(12)]
    assert len(set(ids)) == 1
    assert ids[0] != threading.get_ident()

    order: list[int] = []

    def append(index: int) -> None:
        order.append(index)

    for index in range(30):
        engine.submit(lambda index=index: append(index))
    assert order == list(range(30))


def test_exceptions_propagate_without_killing_the_thread(
    engine: desktop_engine.DesktopEngine,
) -> None:
    def explode() -> None:
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        engine.submit(explode)

    assert engine.submit(lambda: "still alive") == "still alive"


def test_shutdown_is_idempotent_and_blocks_new_work(
    engine: desktop_engine.DesktopEngine,
) -> None:
    engine.shutdown()
    engine.shutdown()
    with pytest.raises(RuntimeError, match="shut down"):
        engine.submit(lambda: "no")
