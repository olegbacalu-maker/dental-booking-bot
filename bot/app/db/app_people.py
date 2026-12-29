"""Люди с телефоном: случайный номер вместо учётки, ключи копии, которые человеку выданы, выбор директора «кто остаётся»."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta

from .conn import _execute, _fetch, _iso, _parse_dt, _script, _utcnow_iso

# drepturi — имена ключей, которые у человека уже есть: по ним их меняют, когда он теряет телефон или право.
# Номер второй раз не используется: вернувшийся сотрудник получает новую строку, а у прежней uid пуст
APP_PEOPLE_DDL = [
    """CREATE TABLE IF NOT EXISTS app_people(
  om TEXT PRIMARY KEY,
  uid TEXT UNIQUE,
  drepturi TEXT NOT NULL DEFAULT '[]',
  ramane INTEGER NOT NULL DEFAULT 0,
  on_at TEXT NOT NULL,
  off_at TEXT
)""",
    "ALTER TABLE app_phones ADD COLUMN om TEXT NOT NULL DEFAULT ''",
]
_APP_PEOPLE_COLS = "om, uid, drepturi, ramane, on_at, off_at"


def _app_person(r: dict) -> dict:
    # не через `_DT_COLS`: журнал ламп пишет своё `on_at` обратно строкой
    return {**r, "drepturi": json.loads(r["drepturi"]), "ramane": bool(r["ramane"]), "on_at": _parse_dt(r["on_at"])}


async def app_people_rows() -> list[dict]:
    return [_app_person(r) for r in await _fetch(f"SELECT {_APP_PEOPLE_COLS} FROM app_people ORDER BY on_at, om")]


async def app_people_add(om: str, uid: str) -> None:
    """Завести человека; прежняя строка той же учётки остаётся без неё и уже отключённой."""
    now = _utcnow_iso()
    await _script([
        ("UPDATE app_people SET uid = NULL, off_at = COALESCE(off_at, ?) WHERE uid = ? AND om <> ?", (now, uid, om)),
        ("INSERT INTO app_people(om, uid, on_at) VALUES(?, ?, ?) ON CONFLICT(om) DO NOTHING", (om, uid, now))])


async def app_people_keys(om: str, imena: list[str]) -> None:
    """Какие ключи у человека теперь есть."""
    await _execute("UPDATE app_people SET drepturi = ? WHERE om = ?", json.dumps(imena), om)


async def app_people_off(om: str) -> None:
    await _execute("UPDATE app_people SET off_at = ?, ramane = 0 WHERE om = ? AND off_at IS NULL", _utcnow_iso(), om)


async def app_people_keep(oms: list[str]) -> None:
    """Кто остаётся, когда мест по тарифу меньше, чем людей."""
    await _script([("UPDATE app_people SET ramane = 0 WHERE ramane = 1", ()),
                   *(("UPDATE app_people SET ramane = 1 WHERE om = ? AND off_at IS NULL", (om,)) for om in oms)])


async def app_people_prune() -> int:
    """Отключённые, чьих телефонов в списке уже нет, стираются."""
    return await _execute("DELETE FROM app_people WHERE off_at IS NOT NULL AND om NOT IN (SELECT om FROM app_phones)")


async def app_people_patients(start: datetime, end: datetime) -> dict[str, int]:
    """Сколько разных пациентов записано к каждому врачу за эти дни; под пустым ключом — ко всем вместе."""
    seen: set[tuple] = set()
    part = timedelta(days=5)        # весь срок одним обращением держал бы зашифрованную базу 70 мс
    while start < end:
        upto = min(start + part, end)
        rows = await _fetch("SELECT DISTINCT doctor_id, patient_id FROM appointments WHERE starts_at >= ? AND starts_at < ?",
                            _iso(start), _iso(upto))
        seen.update((r["doctor_id"], r["patient_id"]) for r in rows if r["patient_id"] is not None)
        start = upto
    return {**Counter(doc for doc, _ in seen if doc is not None), "": len({pid for _, pid in seen})}
