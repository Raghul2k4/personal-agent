"""Screenshot capture on Windows without third-party imaging dependencies.

Uses GDI through ctypes and encodes a minimal PNG with zlib. The resulting
base64 data URL is sent to the configured vision model by ``describe_screen``.
"""

from __future__ import annotations

import base64
import ctypes
import os
import struct
import zlib
from ctypes import wintypes

import httpx

from personal_agent.credentials import get_kilo_key
from personal_agent.preferences import get_models
from personal_agent.providers.openai_compatible import (
    BASE_URL_ENV,
    DEFAULT_BASE_URL,
    FreeModelGuard,
    auth_headers,
)

DEFAULT_PROMPT = (
    "Describe what is visible on this screen. Report the active application, "
    "window titles, visible text, any error messages, and what the user was "
    "doing. Be concise and factual."
)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def encode_png(width: int, height: int, rgb: bytes) -> bytes:
    """Encode raw top-down RGB bytes as a PNG."""
    stride = width * 3
    if len(rgb) != stride * height:
        raise ValueError("rgb buffer does not match dimensions")
    rows = b"".join(b"\x00" + rgb[y * stride : (y + 1) * stride] for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(rows, 6))
        + _chunk(b"IEND", b"")
    )


def _set_argtypes(user32: object, gdi32: object) -> None:
    """Declare explicit 64-bit handle types; ctypes otherwise truncates HDCs.

    Missing functions are skipped so tests can supply a minimal fake DLL.
    """
    specs: list[tuple[object, str, list[object], object]] = [
        (user32, "GetDC", [wintypes.HWND], wintypes.HDC),
        (user32, "ReleaseDC", [wintypes.HWND, wintypes.HDC], ctypes.c_int),
        (user32, "GetSystemMetrics", [ctypes.c_int], ctypes.c_int),
        (user32, "GetWindowRect", [wintypes.HWND, ctypes.POINTER(_RECT)], wintypes.BOOL),
        (user32, "GetWindowDC", [wintypes.HWND], wintypes.HDC),
        (user32, "PrintWindow", [wintypes.HWND, wintypes.HDC, wintypes.UINT], wintypes.BOOL),
        (user32, "IsWindowVisible", [wintypes.HWND], wintypes.BOOL),
        (user32, "GetWindowTextLengthW", [wintypes.HWND], ctypes.c_int),
        (
            user32,
            "GetWindowTextW",
            [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int],
            ctypes.c_int,
        ),
        (
            user32,
            "EnumWindows",
            [
                ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM),
                wintypes.LPARAM,
            ],
            wintypes.BOOL,
        ),
        (gdi32, "CreateCompatibleDC", [wintypes.HDC], wintypes.HDC),
        (
            gdi32,
            "CreateCompatibleBitmap",
            [wintypes.HDC, ctypes.c_int, ctypes.c_int],
            wintypes.HBITMAP,
        ),
        (gdi32, "SelectObject", [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ),
        (gdi32, "DeleteObject", [wintypes.HGDIOBJ], wintypes.BOOL),
        (gdi32, "DeleteDC", [wintypes.HDC], wintypes.BOOL),
        (
            gdi32,
            "BitBlt",
            [
                wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
            ],
            wintypes.BOOL,
        ),
        (
            gdi32,
            "GetDIBits",
            [
                wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                wintypes.LPVOID, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
            ],
            ctypes.c_int,
        ),
    ]
    for module, name, argtypes, restype in specs:
        function = getattr(module, name, None)
        if function is None:
            continue
        try:
            function.argtypes = argtypes
            function.restype = restype
        except (AttributeError, TypeError):
            pass


def _bitmap_png(
    gdi32: object, memory_dc: int, bitmap: int, width: int, height: int, grid: bool = False
) -> bytes:
    """Read a compatible bitmap and encode it as PNG.

    When ``grid`` is set, a 100px reference grid (500px major lines) is drawn on
    the image. Vision models can then report control positions in real screen
    pixels instead of guessing, which makes coordinate clicking reliable.
    """
    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height  # top-down rows
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = 0

    buffer = ctypes.create_string_buffer(width * height * 4)
    result = gdi32.GetDIBits(  # type: ignore[attr-defined]
        memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0
    )
    if result != height:
        raise RuntimeError("could not read window pixels")

    raw = buffer.raw
    rgb = bytearray(width * height * 3)
    for index in range(width * height):
        src = index * 4
        dst = index * 3
        rgb[dst] = raw[src + 2]  # R
        rgb[dst + 1] = raw[src + 1]  # G
        rgb[dst + 2] = raw[src]  # B
        if grid:
            x = index % width
            y = index // width
            if x % 100 == 0 or y % 100 == 0:
                major = x % 500 == 0 or y % 500 == 0
                rgb[dst : dst + 3] = b"\xff\x00\xff" if major else b"\x70\x70\x70"
    return encode_png(width, height, bytes(rgb))


def capture_screen_base64() -> str:
    """Capture the primary monitor and return a base64 PNG data URL."""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    _set_argtypes(user32, gdi32)
    width = user32.GetSystemMetrics(0)
    height = user32.GetSystemMetrics(1)
    if width <= 0 or height <= 0:
        raise RuntimeError("could not determine screen size")

    screen_dc = user32.GetDC(0)
    if not screen_dc:
        raise RuntimeError("could not open screen device context")
    memory_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    gdi32.SelectObject(memory_dc, bitmap)
    if not gdi32.BitBlt(
        memory_dc, 0, 0, width, height, screen_dc, 0, 0, 0x00CC0020
    ):  # SRCCOPY
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(0, screen_dc)
        raise RuntimeError("screen capture failed")
    try:
        png = _bitmap_png(gdi32, memory_dc, bitmap, width, height)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(0, screen_dc)
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def find_window_handle(title: str) -> int:
    """Return the first visible top-level window whose title contains ``title``."""
    user32 = ctypes.windll.user32
    _set_argtypes(user32, ctypes.windll.gdi32)
    wanted = title.strip().lower()
    if not wanted:
        raise RuntimeError("a window title is required")
    found: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(hwnd: int, _param: int) -> bool:  # type: ignore[arg-type]
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0 or not user32.IsWindowVisible(hwnd):
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if wanted in buffer.value.lower():
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        raise RuntimeError(f"No visible window matches '{title}'")
    return found[0]


def window_rect(title: str) -> tuple[int, int, int, int]:
    """Return (left, top, width, height) for a visible window."""
    user32 = ctypes.windll.user32
    _set_argtypes(user32, ctypes.windll.gdi32)
    hwnd = find_window_handle(title)
    rect = _RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (
        int(rect.left),
        int(rect.top),
        int(rect.right - rect.left),
        int(rect.bottom - rect.top),
    )


def capture_window_base64(title: str) -> str:
    """Capture one window (not the whole desktop) as a base64 PNG data URL.

    ``PrintWindow`` is tried first so occluded windows still render; if the app
    does not support it (common for GPU-accelerated surfaces) the visible
    pixels are copied from the screen instead.
    """
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    _set_argtypes(user32, gdi32)
    hwnd = find_window_handle(title)
    rect = _RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width = int(rect.right - rect.left)
    height = int(rect.bottom - rect.top)
    if width <= 0 or height <= 0:
        raise RuntimeError(
            f"'{title}' is minimized; focus or restore it before capturing"
        )
    window_dc = user32.GetWindowDC(hwnd)
    if not window_dc:
        raise RuntimeError("could not open the window device context")
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    gdi32.SelectObject(memory_dc, bitmap)
    try:
        printed = bool(user32.PrintWindow(hwnd, memory_dc, 2))  # PW_RENDERFULLCONTENT
        if not printed and not gdi32.BitBlt(
            memory_dc, 0, 0, width, height, window_dc, 0, 0, 0x00CC0020
        ):
            raise RuntimeError("window capture failed")
        png = _bitmap_png(gdi32, memory_dc, bitmap, width, height, grid=True)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


async def describe_screen(prompt: str = DEFAULT_PROMPT, window: str = "") -> str:
    """Capture the screen (or one window) and ask the vision model what it shows."""
    key = get_kilo_key()
    if not key:
        raise RuntimeError("Gateway key is not configured")
    routing = get_models()
    if window:
        data_url = capture_window_base64(window)
        try:
            left, top, _, _ = window_rect(window)
        except Exception:
            left = top = 0
        prompt = (
            f"{prompt}\n\nThe image is the window {window!r}. Its top-left corner "
            f"is at screen ({left}, {top}). A 100px grid is drawn (magenta every "
            "500px). Report each control's position as SCREEN coordinates "
            "(grid position + origin), e.g. (left+x, top+y)."
        )
    else:
        data_url = capture_screen_base64()
    base_url = os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL)
    headers = {**auth_headers(key), "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=120) as client:
        if not routing.allow_paid:
            await FreeModelGuard(
                base_url, client, auth_headers(key)
            ).ensure_free(routing.vision)

        def body(text: str, tokens: int) -> dict[str, object]:
            return {
                "model": routing.vision,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": text},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
                "max_tokens": tokens,
            }

        response = await client.post(
            f"{base_url}/chat/completions", headers=headers, json=body(prompt, 1200)
        )
        if response.status_code != 200:
            raise RuntimeError(f"Vision model returned {response.status_code}")
        content = response.json()["choices"][0]["message"].get("content")
        if not content:
            # Reasoning models sometimes spend the whole budget on reasoning and
            # return a null content field. Retry once with a shorter prompt and
            # a larger budget instead of feeding the literal "None" to the agent.
            short = prompt[:300] + "\nAnswer with only the requested description."
            response = await client.post(
                f"{base_url}/chat/completions", headers=headers, json=body(short, 2000)
            )
            if response.status_code != 200:
                raise RuntimeError(f"Vision model returned {response.status_code}")
            content = response.json()["choices"][0]["message"].get("content")
    if not content:
        raise RuntimeError("Vision model returned no description; try again")
    return str(content)
