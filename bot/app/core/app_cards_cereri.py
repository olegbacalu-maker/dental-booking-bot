"""Карточка заявок пациентов для телефонов стойки и директора: открытые и закрытые, которые программа ещё держит."""
from __future__ import annotations

import json
import zlib

from .. import db
from . import app_cards as cards

CERERI = "cereri"
FIT = 60_000                        # байт после сжатия: предел шифровки — 64 КиБ с меткой и дополнением

_ROWS = ("id", "rev", "nume", "tel", "key", "zi", "parte", "motiv", "fost", "limba", "src", "at", "st", "incercari")
_ROWS_SQL = ("SELECT id, rev, nume, tel, tel_key, zi, parte, motiv, a_mai_fost, limba, src, at, state, tries FROM cereri "
             "ORDER BY shut_at IS NOT NULL, COALESCE(shut_at, at) DESC, id")
# семья делит один номер: живые фиши раньше архивных, как в списке программы
_FISE_SQL = ("SELECT p.tel_key, p.id FROM patients p WHERE p.tel_key IN (SELECT c.tel_key FROM cereri c WHERE c.tel_key <> '') "
             "ORDER BY p.archived, p.id")


def _heavy(rows: list[dict]) -> bool:
    raw = json.dumps(rows, ensure_ascii=False).encode("utf-8", "replace")
    return len(raw) > FIT and len(zlib.compress(raw)) > FIT


def _row(r: dict, fise: dict[str, list[int]]) -> dict:
    key = r.pop("key")
    fost = None if r["fost"] is None else bool(r["fost"])
    return cards.full({**r, "fost": fost, "at": cards.ms(r["at"]), "fise": fise.get(key, [])})


def _cereri(con, _imya: str, _predmet: str) -> dict:
    """Открытые, потом закрытые, свежие первыми. Заявок нет — карточка пустая: телефон отличает «нет» от «не прислали»."""
    fise: dict[str, list[int]] = {}
    for key, pid in con.execute(_FISE_SQL):
        fise.setdefault(key, []).append(pid)
    rows = [_row(dict(zip(_ROWS, r, strict=True)), fise) for r in con.execute(_ROWS_SQL)]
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
