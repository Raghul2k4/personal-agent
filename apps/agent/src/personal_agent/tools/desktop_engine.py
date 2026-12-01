"""One dedicated STA thread for all Windows desktop automation.

COM objects and UI Automation elements are apartment-affine: creating them on
one thread and using them on another silently returns empty trees or deadlocks.
This engine owns a single OS thread, initializes COM there once, sets process
security before any COM object (so out-of-proc WMI calls are admitted), sets DPI
awareness before any coordinate work, and serializes every submitted job onto
that thread.

Modelled on `deploymenttheory/windows-mcp-server` `internal/desktop/com.go`
(MIT). See `docs/GITHUB_REFERENCES.md`. Nothing here is a drop-in replacement
for the tool registry: it is only the thread/COM boundary.
"""

from __future__ import annotations

import atexit
import ctypes
import queue
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

T = TypeVar("T")

# DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4. Passing an integer where a
# context handle is expected requires an explicit void-pointer cast on 64-bit.
_DPI_AWARENESS_PER_MONITOR_V2 = ctypes.c_void_p(-4)


def initialize_com_security(pythoncom: Any) -> tuple[bool, str]:
    """Set process-wide COM security on the first STA thread, before objects.

    Without this, out-of-proc COM calls (notably WMI) can fail with
    ``WBEM_E_ACCESS_DENIED``. Pywin32's binding needs the full eight-argument
    form; ``EOAC_NONE`` with Connect/Identify is the standard local default.
    Security is process-wide, so a process that initialized it earlier will
    refuse the second call — that is not a startup failure, only a note.
    """
    try:
        setter = pythoncom.CoInitializeSecurity
        authn = pythoncom.RPC_C_AUTHN_LEVEL_CONNECT
        imp = pythoncom.RPC_C_IMP_LEVEL_IDENTIFY
        capabilities = pythoncom.EOAC_NONE
    except AttributeError as exc:
        return False, f"unavailable: {exc}"
    try:
        setter(None, None, None, authn, imp, None, capabilities, None)
        return True, "ok"
    except Exception as exc:
        return False, str(exc)


def set_dpi_awareness() -> bool:
    """Best-effort per-monitor DPI awareness; must precede any coordinate work.

    Without this Windows virtualizes coordinates on high-DPI displays and every
    click and screenshot is offset. A process that already set a mode is fine —
    the call simply fails and we keep the existing setting.
    """
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
        if bool(user32.SetProcessDpiAwarenessContext(_DPI_AWARENESS_PER_MONITOR_V2)):
            return True
    except Exception:
        pass
    try:
        shcore = ctypes.windll.shcore  # type: ignore[attr-defined]
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        return int(shcore.SetProcessDpiAwareness(2)) == 0  # PER_MONITOR_AWARE
    except Exception:
        return False


@dataclass
class _Job:
    fn: Callable[[], Any] | None
    done: threading.Event = field(default_factory=threading.Event)
    result: Any = None
    error: BaseException | None = None


class DesktopEngine:
    """Serialized COM/UIA execution on one dedicated STA thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queue: queue.Queue[_Job] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._startup_error: str | None = None
        self._security_note: str | None = None
        self._closed = False

    # -- lifecycle ---------------------------------------------------------
    def ensure_started(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            if self._closed:
                raise RuntimeError("desktop engine is shut down")
            self._thread = threading.Thread(
                target=self._loop, name="personal-agent-desktop-sta", daemon=True
            )
            self._thread.start()
        if not self._ready.wait(timeout=15):
            raise RuntimeError("desktop engine did not become ready")
        if self._startup_error:
            raise RuntimeError(self._startup_error)

    def shutdown(self) -> None:
        with self._lock:
            if self._closed or self._thread is None:
                self._closed = True
                return
            self._closed = True
            thread = self._thread
        self._queue.put(_Job(fn=None))
        thread.join(timeout=5)

    # -- work --------------------------------------------------------------
    def submit(self, fn: Callable[[], T]) -> T:
        """Run ``fn`` on the STA thread and return its result."""
        self.ensure_started()
        thread = self._thread
        if thread is None or not thread.is_alive():
            raise RuntimeError("desktop engine thread is not alive")
        job = _Job(fn=fn)  # type: ignore[arg-type]
        self._queue.put(job)
        job.done.wait()
        if job.error is not None:
            # Re-raise the original exception type at the caller.
            raise job.error
        return job.result  # type: ignore[return-value]

    # -- internals ---------------------------------------------------------
    def _loop(self) -> None:
        pythoncom: Any = None
        try:
            set_dpi_awareness()
            if sys.platform == "win32":
                import pythoncom as module

                pythoncom = module
                pythoncom.CoInitialize()
                applied, note = initialize_com_security(pythoncom)
                self._security_note = "ok" if applied else f"not applied: {note}"
        except Exception as exc:
            self._startup_error = f"desktop engine init failed: {exc}"
            self._ready.set()
            return
        self._ready.set()
        try:
            while True:
                job = self._queue.get()
                if job.fn is None:
                    job.done.set()
                    return
                try:
                    job.result = job.fn()
                except BaseException as exc:  # contain failures, keep the thread alive
                    job.error = exc
                finally:
                    job.done.set()
        finally:
            if pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass


DESKTOP_ENGINE = DesktopEngine()
atexit.register(DESKTOP_ENGINE.shutdown)
