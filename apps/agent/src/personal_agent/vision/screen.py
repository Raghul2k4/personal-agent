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


def capture_screen_base64() -> str:
    """Capture the primary monitor and return a base64 PNG data URL."""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    width = user32.GetSystemMetrics(0)
    height = user32.GetSystemMetrics(1)
    if width <= 0 or height <= 0:
        raise RuntimeError("could not determine screen size")
    # Without explicit 64-bit handle types ctypes truncates HDC/HBITMAP
    # pointers and the capture silently fails.
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.BitBlt.argtypes = [
        wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
    ]
    gdi32.BitBlt.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        wintypes.LPVOID, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int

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

    header = BITMAPINFOHEADER()
    header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    header.biWidth = width
    header.biHeight = -height  # top-down rows
    header.biPlanes = 1
    header.biBitCount = 32
    header.biCompression = 0

    buffer = ctypes.create_string_buffer(width * height * 4)
    result = gdi32.GetDIBits(
        memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0
    )
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory_dc)
    user32.ReleaseDC(0, screen_dc)
    if result != height:
        raise RuntimeError("could not read screen pixels")

    raw = buffer.raw
    rgb = bytearray(width * height * 3)
    for index in range(width * height):
        src = index * 4
        dst = index * 3
        rgb[dst] = raw[src + 2]  # R
        rgb[dst + 1] = raw[src + 1]  # G
        rgb[dst + 2] = raw[src]  # B
    png = encode_png(width, height, bytes(rgb))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


async def describe_screen(prompt: str = DEFAULT_PROMPT) -> str:
    """Capture the screen and ask the configured vision model what it shows."""
    key = get_kilo_key()
    if not key:
        raise RuntimeError("Gateway key is not configured")
    routing = get_models()
    data_url = capture_screen_base64()
    base_url = os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL)
    async with httpx.AsyncClient(timeout=120) as client:
        if not routing.allow_paid:
            await FreeModelGuard(
                base_url, client, auth_headers(key)
            ).ensure_free(routing.vision)
        response = await client.post(
            f"{base_url}/chat/completions",
            headers={**auth_headers(key), "Content-Type": "application/json"},
            json={
                "model": routing.vision,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
                "max_tokens": 800,
            },
        )
    if response.status_code != 200:
        raise RuntimeError(f"Vision model returned {response.status_code}")
    payload = response.json()
    return str(payload["choices"][0]["message"]["content"])
