"""Колокольчик в шапке: выборки и отметки «прочитано» (у каждой учётки свои); решения — `core/notices.py`."""
from __future__ import annotations

from datetime import datetime

from .conn import _execute, _fetch, _iso
from .plink import _STARTS_SQL
from .slots import _HOLD_LIVE

NOTICE_DDL = """
CREATE TABLE IF NOT EXISTS notice_reads(
  uid TEXT NOT NULL,
  nid TEXT NOT NULL,
  at TEXT NOT NULL,
  PRIMARY KEY (uid, nid)
);
"""

# uid -> {id повода: когда прочитан}; в памяти, потому что модель оболочки собирается
# синхронно, а число на колокольчике стоит с первого кадра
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


async def notice_lates(since: datetime) -> list:
    """Предупреждения «Întârzii» о нынешнем часе визита после `since`, которых стойка не закрыла."""
    # CROSS JOIN держит порядок обхода: без него SQLite начинает с визитов и на каждом опросе читает все
    return await _fetch(
        f"""SELECT a.id, a.patient_id, a.starts_at, a.doctor, a.doctor_id, p.name, t.minutes, t.at
              FROM visit_late t
              CROSS JOIN appointments a ON a.id = t.appt_id
              LEFT JOIN patients p ON p.id = a.patient_id
             WHERE t.shut_at IS NULL AND t.at > ? AND a.status = 'confirmed' AND t.starts_key = {_STARTS_SQL}
             ORDER BY t.at DESC, a.id DESC""",
        _iso(since))


async def notice_holds() -> list:
    """Брони с телефона, которым не вписали пациента: стоят, пока не впишут или не освободят."""
    # `+` уводит выборку с индекса по времени: ради готового порядка она читала бы все визиты клиники
    return await _fetch(
        f"""SELECT id, starts_at, duration_min, doctor, doctor_id, created_at AS at
              FROM appointments WHERE {_HOLD_LIVE} ORDER BY +starts_at, id""")
