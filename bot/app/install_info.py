"""`install.json` рядом с программой — что решил установщик: режим развёртывания и намерение канала (`deployment-modes.md`)."""
# не в clinic.json (уезжает с бэкапом на чужую машину) и не в dental.env (его правит любая учётка);
# канал здесь — намерение: лаунчер берёт его, только создавая dental.env впервые
from __future__ import annotations

import json
import pathlib

NAME = "install.json"

MODE_DEFAULT = "standalone"
CHANNEL_DEFAULT = "stable"

# Режимы развёртывания — перечисление, а не флаги (см. deployment-modes.md).
MODES = ("standalone", "shared_pc", "clinic_server", "clinic_client")
CHANNELS = ("stable", "beta", "draft")


class InstallInfoError(Exception):
    """`install.json` есть, но не читается; умолчание вместо отказа — тихий откат канарейки и чужой режим."""


def path(install_root: pathlib.Path) -> pathlib.Path:
    return install_root / NAME


def read(install_root: pathlib.Path) -> dict | None:
    """`{"mode", "channel"}`; None — файла нет (исходники, прогон), битый файл — отказ, не умолчание."""
    p = path(install_root)
    if not p.exists():
        return None
    try:
        # utf-8-sig: Блокнот молча добавляет BOM, и разбор упал бы на первом символе
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise InstallInfoError(f"{p}: {e}") from e
    if not isinstance(raw, dict):
        raise InstallInfoError(f"{p}: ожидался объект, получен {type(raw).__name__}")

    mode = raw.get("mode", MODE_DEFAULT)
    channel = raw.get("channel", CHANNEL_DEFAULT)
    # неизвестное значение — тоже отказ: опечатка в канале видна сразу, а не через неделю
    if mode not in MODES:
        raise InstallInfoError(f"{p}: режим {mode!r} не из {MODES}")
    if channel not in CHANNELS:
        raise InstallInfoError(f"{p}: канал {channel!r} не из {CHANNELS}")
    return {"mode": mode, "channel": channel}


# отдельной функцией, а не строками в лаунчере: его тело прогон не исполняет, решение осталось бы без проверки
def channel_line(info: dict | None) -> str:
    """Строка канала для только что созданного `dental.env`; "" — оставить как есть (`stable` — умолчание, не пишем)."""
    if not info or info.get("channel", CHANNEL_DEFAULT) == CHANNEL_DEFAULT:
        return ""
    return ("# Canal de actualizare (pus de instalator):\n"
            f"DENTART_CHANNEL={info['channel']}\n")
