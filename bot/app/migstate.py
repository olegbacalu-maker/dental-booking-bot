"""`migration.json` — граница транзакции переезда: чтение и запись, решения — у `relocate` (`migration-p2.md`)."""
# предзагрузочный слой: файл читает лаунчер до приложения, иначе «какую базу открыть» зависело бы
# от открытой базы
from __future__ import annotations

import json
import os
import pathlib

from . import paths

NAME = "migration.json"
SCHEMA = 1

# ответы человека на экране раздвоения; третьего («объедини») нет: слияние картотек — сверка
# вручную, её делает человек, зная, какая запись верна
CHOICE_OLD = "old"
CHOICE_NEW = "new"


def path(anchor: pathlib.Path | str | None = None) -> pathlib.Path | None:
    """`<ANCHOR>\\migration.json` в корне от лаунчера: файл переживает переустановку и смену места картотеки."""
    root = pathlib.Path(anchor) if anchor is not None else paths.data_root()
    return root / NAME if root is not None else None


def state(anchor: pathlib.Path | str | None = None) -> dict:
    """Что на диске, одним словарём со всеми ключами; нечитаемый или чужой `schema` — `broken`, не «файла нет»."""
    out = {"present": False, "broken": False, "chosen": "",
           "authoritative": "", "old": "", "new": "", "raw": {}}
    p = path(anchor)
    if p is None or not p.exists():
        return out
    out["present"] = True
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        out["broken"] = True
        return out
    if not isinstance(rec, dict) or int(rec.get("schema") or 0) != SCHEMA:
        out["broken"] = True
        return out
    out["raw"] = rec
    for k in ("chosen", "authoritative", "old", "new"):
        v = rec.get(k)
        out[k] = v if isinstance(v, str) else ""
    return out


def settled(anchor: pathlib.Path | str | None = None) -> bool:
    """Отвечал ли человек о раздвоении; битый файл — отвечено: выбор, возможно, сделан и копия начата."""
    st = state(anchor)
    return bool(st["chosen"] or st["authoritative"] or st["broken"])


def record_choice(anchor: pathlib.Path | str, *, old: str, new: str,
                  choice: str, at: str) -> pathlib.Path:
    """Записать ответ человека — только после подтверждения; оба корня всегда: видно и отвергнутый."""
    if choice not in (CHOICE_OLD, CHOICE_NEW):
        raise ValueError(f"ответа {choice!r} на этом экране не существует")
    p = path(anchor)
    if p is None:
        raise RuntimeError("корень не назван — записывать выбор некуда")
    rec = {"schema": SCHEMA, "chosen": choice, "old": old, "new": new,
           "confirmed_at": at}
    # Атомарно, тем же приёмом, что auth.json и счётчик попыток: tmp в ТОЙ ЖЕ
    # папке (os.replace атомарен только в пределах тома), fsync до подмены.
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, indent=1, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    return p
