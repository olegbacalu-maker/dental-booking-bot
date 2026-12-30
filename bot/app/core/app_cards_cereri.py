"""Карточка заявок пациентов для телефонов стойки и директора: открытые и закрытые, которые программа ещё держит."""
from __future__ import annotations

import json
import zlib

from .. import db
from . import app_cards as cards

CERERI = "cereri"
FIT = 60_000                        # байт после сжатия: предел шифровки — 64 КиБ с меткой и дополнением

# столбец списка программы → поле карточки
_FIELDS = {"id": "id", "rev": "rev", "nume": "nume", "tel": "tel", "zi": "zi", "parte": "parte", "motiv": "motiv", "a_mai_fost": "fost",
           "limba": "limba", "src": "src", "at": "at", "state": "st", "tries": "incercari"}
_KEYS = "SELECT tel_key FROM cereri WHERE tel_key <> ''"


def _heavy(rows: list[dict]) -> bool:
    raw = json.dumps(rows, ensure_ascii=False).encode("utf-8", "replace")
    return len(raw) > FIT and len(zlib.compress(raw)) > FIT


def _read(con, sql: str) -> list[dict]:
    cur = con.execute(sql)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r, strict=True)) for r in cur]


def _row(r: dict, fise: dict[str, list[int]]) -> dict:
    fost = None if r["a_mai_fost"] is None else bool(r["a_mai_fost"])
    return cards.full({**{to: r[k] for k, to in _FIELDS.items()}, "fost": fost, "at": cards.ms(r["at"]), "fise": fise.get(r["tel_key"], [])})


def _cereri(con, _imya: str, _predmet: str) -> dict:
    """Открытые, потом закрытые, свежие первыми. Заявок нет — карточка пустая: телефон отличает «нет» от «не прислали»."""
    fise: dict[str, list[int]] = {}
    for p in _read(con, db.PHONE_FISE_SQL.format(keys=_KEYS)):
        fise.setdefault(p["tel_key"], []).append(p["id"])
    rows = [_row(r, fise) for closed in (False, True) for r in _read(con, db.CERERI_ROWS_SQL[closed])]
    total = len(rows)
    while _heavy(rows):
        rows = rows[:len(rows) * 3 // 4]
    return {"rand": rows, **({"tot": total} if total > len(rows) else {})}


def _plan(con, k: str, _v: str) -> list[cards.Item]:
    # прежнего номера пациента пометка не хранит, поэтому любая правка фиши пересобирает карточку, пока заявки есть
    if k in ("q", db.COPY_ALL) or k == "p" and con.execute("SELECT 1 FROM cereri LIMIT 1").fetchone():
        return [(CERERI, CERERI, "")]
    return []


cards.kind(CERERI, _cereri, ("cereri", "patients"), _plan, lambda _p: 5)
