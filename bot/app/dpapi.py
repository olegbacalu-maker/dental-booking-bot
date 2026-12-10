"""Секреты средствами Windows (DPAPI): унесённый с машины файл мёртв, но от своей учётки секрет не спрятан."""
from __future__ import annotations

import base64
import sys


# Метка шифротекста; значение без неё открытое (без DPAPI или вписано руками) и читается как есть.
PREFIX = "dpapi:"

_WIN = sys.platform == "win32"

if _WIN:
    import ctypes
    import ctypes.wintypes as wt

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _call(fn, data: bytes) -> bytes | None:
        src, dst = _BLOB(), _BLOB()
        # буфер обязан пережить вызов: пока он жив, жива и ссылка в src
        buf = ctypes.create_string_buffer(data, len(data))
        src.cbData = len(data)
        src.pbData = ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))
        ok = fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst))
        if not ok:
            return None
        try:
            return ctypes.string_at(dst.pbData, dst.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(dst.pbData)


def available() -> bool:
    """Есть ли DPAPI. Облачное издание живёт в Linux-контейнере — там нет."""
    return _WIN


def protect(text: str) -> str | None:
    """Открытый текст -> строка для файла. None — зашифровать не вышло."""
    if not text or not _WIN:
        return None
    raw = _call(ctypes.windll.crypt32.CryptProtectData, text.encode("utf-8"))
    return PREFIX + base64.b64encode(raw).decode() if raw else None


def unprotect(stored: str) -> str | None:
    """Строка из файла -> открытый текст.

    "" — значения не было. None — значение ЕСТЬ, но не расшифровывается:
    сменилась учётка или машина. Это разные беды и разные подсказки клинике.
    """
    stored = (stored or "").strip()
    if not stored:
        return ""
    if not stored.startswith(PREFIX):
        return stored                      # открытое значение
    if not _WIN:
        return None
    try:
        raw = base64.b64decode(stored[len(PREFIX):], validate=True)
    except ValueError:                     # binascii.Error — подкласс ValueError
        return None
    out = _call(ctypes.windll.crypt32.CryptUnprotectData, raw)
    return out.decode("utf-8", "replace") if out else None
