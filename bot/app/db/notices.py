"""Колокольчик в шапке: отметки «прочитано» и события, прочитанные из журнала.

Решения — что показывать, кому и какими словами — живут в `core/notices.py`;
здесь только выборки.

«Прочитано» — у каждого человека своё (`uid` учётки из auth.json): регистратура,
отметившая ответ пациента, не гасит его директору. Отметки держатся и в памяти
процесса (`_READS`): модель оболочки собирается синхронно, а число на колокольчике
должно стоять с первого кадра страницы. Единственный писатель таблицы —
`notice_read_mark`, поэтому память и база не расходятся.

Таблица без шага схемы (как `PLINK_DDL`): `CREATE TABLE IF NOT EXISTS` в
`schema.init`, повтор безвреден, старая версия программы её не замечает. Данных
пациента в ней нет — только `uid` и `id` повода.
"""
from __future__ import annotations

from datetime import datetime

from .conn import _execute, _fetch, _iso

NOTICE_DDL = """
CREATE TABLE IF NOT EXISTS notice_reads(
  uid TEXT NOT NULL,
  nid TEXT NOT NULL,
  at TEXT NOT NULL,
  PRIMARY KEY (uid, nid)
);
"""

# uid -> {id повода: когда прочитан}
_READS: dict = {}


async def notice_reads_load(drop_before: datetime) -> None:
    """При старте: старые отметки стираются, остальные — в память. Повод, живущий
    дольше срока отметки, просто станет снова непрочитанным: это напоминание, а
    не потеря."""
    await _execute("DELETE FROM notice_reads WHERE at < ?", _iso(drop_before))
    _READS.clear()
    for r in await _fetch("SELECT uid, nid, at FROM notice_reads"):
        _READS.setdefault(r["uid"], {})[r["nid"]] = r["at"]


def notice_reads(uid: str) -> frozenset:
    """Какие поводы человек уже прочитал."""
    return frozenset(_READS.get(uid, ()))


async def notice_read_mark(uid: str, ids, at: datetime) -> int:
    """Отметить прочитанными. Возвращает, сколько отметок новых."""
    mine = _READS.setdefault(uid, {})
    fresh = [nid for nid in dict.fromkeys(ids) if nid not in mine]
    for nid in fresh:
        await _execute(
            "INSERT INTO notice_reads(uid, nid, at) VALUES(?, ?, ?) ON CONFLICT(uid, nid) DO NOTHING",
            uid, nid, _iso(at))
        mine[nid] = at
    return len(fresh)


async def notice_cant_answers(since: datetime) -> list:
    """Ответы пациентов «Nu pot veni» ссылкой из SMS после `since`, которые ещё стоят:
    регистратура дозвонилась и поставила свою отметку — строки нет. Визит с
    пациентом, с врачом и временем — по ним строка списка и право журнала."""
    return await _fetch(
        """SELECT a.id, a.patient_id, a.starts_at, a.doctor, a.doctor_id, p.name, ac.at
             FROM appt_calls ac
             JOIN appointments a ON a.id = ac.appointment_id
             LEFT JOIN patients p ON p.id = a.patient_id
            WHERE ac.via = 'sms' AND ac.result = 'cant' AND ac.at > ?
            ORDER BY ac.at DESC, a.id DESC""",
        _iso(since))
