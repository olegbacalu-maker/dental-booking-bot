"""Где что лежит — единственное место в пакете, которое это знает: модули переезжают, якорь остаётся."""
from __future__ import annotations

import os
import pathlib
import sys

# Корень пакета. В обычном запуске — папка `app/`. В сборке PyInstaller вшитые
# файлы лежат в `sys._MEIPASS` (у движка папкой — `_internal`), а
# Build-Engine.ps1 кладёт их туда с префиксом `app` (--add-data "…;app"), —
# поэтому в exe корень ресурсов это _MEIPASS/app.
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    PKG_ROOT = pathlib.Path(sys._MEIPASS) / "app"       # noqa: SLF001
else:
    PKG_ROOT = pathlib.Path(__file__).resolve().parent


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource(*parts: str) -> pathlib.Path:
    """Файл, ВШИТЫЙ в сборку: демо-профиль клиники, статика, иконки.

    Только для чтения. В exe это распакованная временная папка — она исчезает
    при выходе, и запись туда теряется молча."""
    return PKG_ROOT.joinpath(*parts)


def data_root() -> pathlib.Path | None:
    """Папка клиники (не рядом с exe) из `$DENTART_DATA_DIR` лаунчера; нет переменной или путь не абсолютный — None."""
    # только окружение процесса, не dental.env: тот лежит внутри этой папки — круг;
    # относительный путь считался бы от текущего каталога, а у службы и ярлыка он разный
    raw = os.environ.get("DENTART_DATA_DIR", "").strip().strip("\"'")
    if not raw:
        return None
    p = pathlib.Path(raw)
    return p if p.is_absolute() else None


def db_dir() -> pathlib.Path | None:
    """Каталог самой базы (`dental.db`, `db.key`, `auth.json`…) — от файла базы, не `data_root()/"data"`: разойдутся."""
    f = db_file()
    return f.parent if f else None


def db_file() -> pathlib.Path | None:
    """Сам файл базы — единственное место разбора `$DATABASE_URL`: чужой разбор открыл бы пустую новую базу."""
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("sqlite"):
        return None
    return pathlib.Path(url.split("///", 1)[1])


CONTRACT_DIR = "contract"


def contract_dir(base: pathlib.Path | None = None) -> pathlib.Path | None:
    """Папка квитанций акцепта условий — вне `dental.db` и её шифра; без `data_root()` — `base`, иначе None."""
    root = data_root() or base
    return root / CONTRACT_DIR if root is not None else None


USER_ENV = "DENTART_USER_DIR"
# FOLDERID_LocalAppData
_LOCAL_APPDATA = "{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}"


def _known_local_appdata() -> pathlib.Path | None:
    """%LOCALAPPDATA% у Windows, а не из окружения (SHGetKnownFolderPath)."""
    if sys.platform != "win32":
        return None
    import ctypes
    import uuid
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD),
                    ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

    u = uuid.UUID(_LOCAL_APPDATA)
    g = _GUID(u.time_low, u.time_mid, u.time_hi_version,
              (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    out = ctypes.c_wchar_p()
    try:
        shell32 = ctypes.windll.shell32
        if shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
            return None
        return pathlib.Path(out.value) if out.value else None
    except OSError:
        return None
    finally:
        if out:
            ctypes.windll.ole32.CoTaskMemFree(out)


def user_dir() -> pathlib.Path | None:
    """Папка этой учётки Windows (`%LOCALAPPDATA%\\DentPilot`): то, что другая учётка ПК подменить не должна."""
    # путь — у Windows, не из окружения: в него влит dental.env из общей папки; отказ — None,
    # а не откат в общую папку; $DENTART_USER_DIR и %LOCALAPPDATA% окружения — только из исходников
    raw = os.environ.get(USER_ENV, "").strip().strip("\"'")
    if raw and not is_frozen() and pathlib.Path(raw).is_absolute():
        return pathlib.Path(raw)
    base = _known_local_appdata()
    if base is None:
        local = os.environ.get("LOCALAPPDATA", "")
        if not local or is_frozen():
            import logging
            logging.getLogger("paths").error(
                "папка учётки Windows (LocalAppData) не получена у Windows")
            return None
        base = pathlib.Path(local)
    return base / "DentPilot"
