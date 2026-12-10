"""Правка dental.env, который клиника правит Блокнотом; пишут двое (лаунчер и настройки) — логика одна."""
from __future__ import annotations

import codecs
import os
import pathlib


def _decode(data: bytes, name: str) -> str:
    """Байты файла -> текст, как их понял бы Блокнот.

    UTF-16 пробуется ТОЛЬКО по BOM: без него почти любой файл чётной длины
    «успешно» декодируется в иероглифы, и все ключи молча пропали бы.
    utf-8-sig покрывает и чистый UTF-8, и UTF-8 c BOM — иначе U+FEFF въезжает
    в имя первого ключа, и ключ перестаёт находиться (грабля BOM из карты).
    Полный провал — OSError: вызывающие уже умеют его ловить, а отдать
    полфайла или молча переписать его было бы хуже честного отказа."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16")
        except UnicodeError:
            raise OSError(f"{name}: fișierul nu poate fi citit (UTF-16 rupt)")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise OSError(f"{name}: fișierul nu poate fi citit (codare necunoscută)")


def read_all(path: pathlib.Path) -> dict[str, str]:
    """Пары ключ=значение; комментарии и пустые строки пропускаются.
    Нечитаемый файл = пустой словарь: у лаунчера на этом пути ещё нет ни
    stderr, ни лога, и падение здесь гасило бы программу без следа."""
    out: dict[str, str] = {}
    try:
        text = _decode(path.read_bytes(), path.name)
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def set_value(path: pathlib.Path, key: str, value: str) -> None:
    """Заменить одно значение, сохранив прочие строки; существующий, но нечитаемый файл — OSError, не перезапись."""
    lines: list[str] = []
    if path.exists():
        lines = _decode(path.read_bytes(), path.name).splitlines()
    out, done = [], False
    for ln in lines:
        # пустые не переносим: у уже раздутых файлов это лечит прошлые сохранения
        if not ln.strip():
            continue
        if ln.strip().startswith(f"{key}="):
            out.append(f"{key}={value}")
            done = True
        else:
            out.append(ln)
    if not done:
        out.append(f"{key}={value}")
    # атомарно: усечённый обрывом питания dental.env неотличим от ненастроенного; только \n — текстовый
    # режим сам пишет \r\n, а явный \r\n стал бы \r\r\n, и splitlines удваивал бы строки на каждом сохранении
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def parse_port(value: str | None) -> int | None:
    """DENTART_PORT -> порт или None: значение правит клиника, «8О88» — ожидаемый ввод; int() принял бы и не-ASCII цифры."""
    s = (value or "").strip()
    if not s.isascii() or not s.isdigit():
        return None
    port = int(s)
    return port if 1 <= port <= 65535 else None
