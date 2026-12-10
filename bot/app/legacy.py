"""Где лежала старая установка: кандидата называет источник, содержимое подтверждает (storage.md › «P3-min v1»)."""
from __future__ import annotations

import os
import pathlib
import struct
import sys

from . import paths

# Совпадает с именем ассета обновления и с тем, что кладёт установщик, но это разные знания,
# и связать их импортом нельзя: модуль живёт до сборки приложения.
EXE_NAME = "DentPilot.exe"
LNK_NAME = "DentPilot.lnk"

# Маркеры ДАННЫХ: ими папка доказывает, что картотека лежит В НЕЙ. Только они
# подтверждают старую раскладку.
MARKERS_DATA = ("clinic.json", "dental.env", os.path.join("data", "dental.db"))
# Маркеры ПРОГРАММЫ: их несёт любая установка, включая сегодняшнюю. Полезны
# отчёту человеку («программа там есть, картотеки нет»), но не подтверждают.
MARKERS_PROGRAM = (EXE_NAME, "unins000.dat")
# Ни один из них не НАЗНАЧАЕТ — назначает источник происхождения.
MARKERS = MARKERS_DATA + MARKERS_PROGRAM

ORIGIN_HUMAN = "human"
ORIGIN_SELF = "self"
ORIGIN_SHORTCUT = "shortcut"


def _key(p: pathlib.Path | str) -> str:
    """Один способ сравнивать пути на весь модуль: NTFS регистронезависим, а «..» Windows разворачивает лишь при открытии."""
    return os.path.normcase(os.path.normpath(str(p))).rstrip("\\/")


def shortcut_paths() -> list[pathlib.Path]:
    """Места, где ярлык создаём мы сами: три у текущего пользователя и два общих (storage.md › «P3-min v1»)."""
    out = []
    home = os.environ.get("USERPROFILE", "")
    if home:
        out.append(pathlib.Path(home) / "Desktop" / LNK_NAME)
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        base = pathlib.Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        out += [base / LNK_NAME, base / "Startup" / LNK_NAME]
    # общие пишет установщик от админа; общей автозагрузки нет — туда не пишет никто
    public = os.environ.get("PUBLIC", "")
    if public:
        out.append(pathlib.Path(public) / "Desktop" / LNK_NAME)
    common = os.environ.get("ProgramData", "") or os.environ.get("ALLUSERSPROFILE", "")
    if common:
        out.append(pathlib.Path(common) / "Microsoft" / "Windows" / "Start Menu"
                   / "Programs" / LNK_NAME)
    return out


def running_root() -> pathlib.Path | None:
    """Папка, из которой запущен сам процесс (`self`); из исходников None: папка интерпретатора — не кандидат."""
    if not getattr(sys, "frozen", False):
        return None
    return pathlib.Path(sys.executable).resolve().parent


def anchor_roots() -> list[pathlib.Path]:
    """Папка назначения — кандидатом не бывает: данные рядом с программой дали бы «перенеси из X в X»."""
    root = paths.data_root()
    return [] if root is None else [root]


def shortcut_target(lnk: pathlib.Path) -> pathlib.Path | None:
    """Куда ведёт ярлык — разбор Shell Link без COM и оболочки; неожиданность = None: неверный путь хуже неразобранного."""
    try:
        b = lnk.read_bytes()
    except OSError:
        return None
    if len(b) < 76 or b[:4] != b"\x4c\x00\x00\x00":
        return None
    try:
        flags = struct.unpack("<I", b[20:24])[0]
        off = 76
        if flags & 0x1:                       # HasLinkTargetIDList — пропускаем
            off += 2 + struct.unpack("<H", b[off:off + 2])[0]
        if not flags & 0x2:                   # HasLinkInfo
            return None
        hdr = struct.unpack("<I", b[off + 4:off + 8])[0]
        li_flags = struct.unpack("<I", b[off + 8:off + 12])[0]
        if not li_flags & 0x1:                # VolumeIDAndLocalBasePath
            return None
        if hdr >= 0x24:                       # есть поля в Unicode
            base = _zstr(b, off + struct.unpack("<I", b[off + 28:off + 32])[0], True)
            suffix = _zstr(b, off + struct.unpack("<I", b[off + 32:off + 36])[0], True)
        else:
            base = _zstr(b, off + struct.unpack("<I", b[off + 16:off + 20])[0], False)
            suffix = _zstr(b, off + struct.unpack("<I", b[off + 24:off + 28])[0], False)
    except (struct.error, IndexError):
        return None
    full = (base + suffix).strip("\x00").strip()
    return pathlib.Path(full) if full else None


def _zstr(b: bytes, start: int, unicode: bool) -> str:
    if start <= 0 or start >= len(b):
        return ""
    if unicode:
        end = b.find(b"\x00\x00", start)
        chunk = b[start:end + 1 if end > 0 else len(b)]
        return chunk.decode("utf-16-le", "replace")
    end = b.find(b"\x00", start)
    return b[start:end if end > 0 else len(b)].decode("mbcs", "replace")


def origins(shortcuts: list[pathlib.Path] | None = None,
            named: str | pathlib.Path | None = None,
            self_root: pathlib.Path | None = None) -> list[dict]:
    """Кандидаты `{path, origin, source}`, названные источником, без дублей, по доверию: человек, процесс, ярлыки."""
    seen: set[str] = set()
    out: list[dict] = []
    if named is not None:
        # путь из копипаста; не абсолютный места не называет, как у paths.data_root
        p = pathlib.Path(str(named).strip().strip("\"'"))
        if p.is_absolute():
            seen.add(_key(p))
            out.append({"path": p, "origin": ORIGIN_HUMAN, "source": p})
    mine = running_root() if self_root is None else pathlib.Path(self_root)
    if mine is not None and _key(mine) not in seen:
        seen.add(_key(mine))
        out.append({"path": mine, "origin": ORIGIN_SELF, "source": mine})
    for lnk in (shortcut_paths() if shortcuts is None else shortcuts):
        target = shortcut_target(lnk)
        if target is None or target.name.lower() != EXE_NAME.lower():
            continue
        folder = target.parent
        key = _key(folder)
        if key in seen:
            continue
        seen.add(key)
        out.append({"path": folder, "origin": ORIGIN_SHORTCUT, "source": lnk})
    return out


def confirm(folder: pathlib.Path) -> list[str]:
    """Какие маркеры нашлись в названной папке; искать её не умеет намеренно — по содержимому искать нельзя."""
    try:
        return [m for m in MARKERS if (folder / m).exists()]
    except OSError:
        return []


def carries_data(markers: list[str]) -> bool:
    """Доказывают ли маркеры старую раскладку; маркеры программы — нет: их несёт и установка без данных."""
    return any(m in MARKERS_DATA for m in markers)


def detect(shortcuts: list[pathlib.Path] | None = None,
           named: str | pathlib.Path | None = None,
           exclude: list[pathlib.Path] | None = None,
           self_root: pathlib.Path | None = None) -> dict:
    """Итог `{found, path, origin, source, markers, reason}`: found — номинация, не разрешение; исходы — storage.md."""
    skip = {_key(p) for p in (anchor_roots() if exclude is None else exclude)}
    mine = False
    first: dict | None = None
    for c in origins(shortcuts, named, self_root):
        if _key(c["path"]) in skip:
            mine = True
            continue
        markers = confirm(c["path"])
        if carries_data(markers):
            return {"found": True, "path": c["path"], "origin": c["origin"],
                    "source": c["source"], "markers": markers, "reason": "ok"}
        if first is None:
            first = dict(c, markers=markers)
    if first is not None:
        return {"found": False, "path": None, "origin": first["origin"],
                "source": first["source"], "markers": first["markers"],
                "reason": "unconfirmed"}
    return {"found": False, "path": None, "origin": None, "source": None,
            "markers": [], "reason": "destination" if mine else "no-origin"}
