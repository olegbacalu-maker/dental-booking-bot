"""Открыть файл программой Windows вне задания оболочки Tauri — через explorer; почему так — `updates.md` карты."""
from __future__ import annotations

import os
import pathlib
import subprocess

BREAKAWAY = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)


def _explorer() -> str:
    """Полный путь, а не имя: CreateProcess ищет имя сперва в папке движка."""
    return str(pathlib.Path(os.environ.get("SystemRoot") or r"C:\Windows") / "explorer.exe")


def open_file(path: pathlib.Path | str) -> None:
    """Открыть файл программой по умолчанию; не ждёт. `OSError` — не запустилось."""
    line = f'"{_explorer()}" "{pathlib.Path(path)}"'
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
              stderr=subprocess.DEVNULL, close_fds=True)
    try:
        subprocess.Popen(line, creationflags=BREAKAWAY, **kw)
    except PermissionError:
        subprocess.Popen(line, **kw)
