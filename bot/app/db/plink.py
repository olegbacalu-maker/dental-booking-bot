"""Ответ пациента ссылкой из SMS: коды визитов к их началу, ответы и закрытие на сервере."""
from __future__ import annotations

import re
from datetime import datetime

from .conn import _execute, _fetch, _fetchval, _iso, _utcnow_iso
from .patients import ERASED_SQL

PLINK_DDL = """
CREATE TABLE IF NOT EXISTS sms_links(
  code TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  appt_id INTEGER NOT NULL,
  patient_id INTEGER NOT NULL,
  starts_key TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'open',
  seq INTEGER NOT NULL DEFAULT 0,
  until_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  answer_at TEXT,
  shut_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_sms_links_appt ON sms_links(appt_id, starts_key);
"""

LINK_OPEN, LINK_YES, LINK_NO, LINK_CLOSED = "open", "yes", "no", "closed"
LINK_WANT, LINK_STOP, LINK_MOVED, LINK_TAKEN, LINK_MOVING = "want", "stop", "moved", "taken", "moving"
LINK_CONFIRM, LINK_OFFER = "confirm", "offer"
# код ещё ждёт ответа или может его сменить; `stop` — последний ответ пациента
LINK_LIVE = (LINK_OPEN, LINK_YES, LINK_NO, LINK_WANT)
_LIVE_SQL = "('open','yes','no','want')"
# итог программы по коду предложения — уходит серверу, пока он его не принял
LINK_RESULTS = (LINK_MOVED, LINK_TAKEN)
PLINK_CLOSE_META = "plink_close"           # коды стёртых пациентов, которые ещё не закрыты на сервере
_CODE = re.compile(r"^[A-HJ-NP-Z2-9]{6}$")
# начало визита строкой ключа — та же, что `sms_plan.idem` и выборка дня `db/schedule.py`
_STARTS_SQL = "strftime('%Y-%m-%dT%H:%M:%SZ', a.starts_at)"


# пациент ответил «Nu pot veni» про нынешнее начало визита `a`, и отметка стоит: звонок стойки, новый ответ и
# перенос её снимают
_CANT_SQL = f"""EXISTS(SELECT 1 FROM appt_calls ac JOIN sms_links l ON l.appt_id = ac.appointment_id
                WHERE ac.appointment_id = a.id AND ac.result = 'cant'
                  AND l.kind = 'confirm' AND l.state = 'no' AND l.starts_key = {_STARTS_SQL})"""


async def plink_codes_for(appt_ids: list[int]) -> dict:
    """Живые коды подтверждения при нынешнем начале визита; код места в напоминании ответил бы «хочу место»."""
    if not appt_ids:
        return {}
    lite = ",".join("?" for _ in appt_ids)
    rows = await _fetch(
        f"""SELECT l.appt_id, l.code FROM sms_links l JOIN appointments a ON a.id = l.appt_id
            WHERE l.appt_id IN ({lite}) AND l.kind = 'confirm' AND l.state IN {_LIVE_SQL}
              AND l.starts_key = {_STARTS_SQL}
            ORDER BY l.created_at""", *appt_ids)
    return {r["appt_id"]: r["code"] for r in rows}


async def plink_no_at(appt_id: int) -> datetime | None:
    """Самый ранний ответ «nu vin» ссылкой на нынешнее начало визита; None — пациент ссылкой не отказывался."""
    rows = await _fetch(
        f"""SELECT MIN(l.answer_at) AS answer_at FROM sms_links l JOIN appointments a ON a.id = l.appt_id
            WHERE l.appt_id = ? AND l.kind = 'confirm' AND l.state = 'no'
              AND l.starts_key = {_STARTS_SQL}""", appt_id)
    return rows[0]["answer_at"] if rows else None


async def plink_add(code: str, kind: str, appt_id: int, patient_id: int, starts_key: str,
                    until_at: datetime) -> bool:
    n = await _execute(
        f"""INSERT OR IGNORE INTO sms_links(code, kind, appt_id, patient_id, starts_key, state,
                                           until_at, created_at)
           SELECT ?, ?, ?, ?, ?, 'open', ?, ?
            WHERE EXISTS(SELECT 1 FROM patients WHERE id = ? AND NOT {ERASED_SQL})""",
        code, kind, appt_id, patient_id, starts_key, _iso(until_at), _utcnow_iso(), patient_id)
    return n > 0


async def plink_get(code: str) -> dict | None:
    rows = await _fetch("SELECT * FROM sms_links WHERE code = ?", code)
    return rows[0] if rows else None


async def plink_answer(code: str, state: str, seq: int, at: datetime) -> bool:
    """Ответ сервера по коду, если перемена новее принятой (`seq`) и код жив; True — показать журналу."""
    n = await _execute(
        f"""UPDATE sms_links SET state = ?, seq = ?, answer_at = ?
            WHERE code = ? AND seq < ? AND state IN {_LIVE_SQL}""",
        state, int(seq), _iso(at), code, int(seq))
    return n > 0


async def plink_stop(code: str, seq: int, at: datetime) -> bool:
    """Отказ от предложений по коду места — из любого состояния, и после `taken`: иначе отказ потерялся бы."""
    n = await _execute(
        """UPDATE sms_links SET state = 'stop', seq = ?, answer_at = ?
            WHERE code = ? AND kind = 'offer' AND state <> 'stop' AND seq < ?""",
        int(seq), _iso(at), code, int(seq))
    return n > 0


async def plink_live_count(now: datetime) -> int:
    """Сколько кодов ещё ждут ответа или могут его сменить (срок не прошёл)."""
    return int(await _fetchval(
        f"SELECT COUNT(*) FROM sms_links WHERE state IN {_LIVE_SQL} AND until_at > ?", _iso(now)) or 0)


async def plink_last_no(since: datetime) -> int:
    """Номер последней перемены «не приду» после `since` (0 — нет); отказ от места сюда не входит."""
    return int(await _fetchval(
        "SELECT COALESCE(MAX(seq), 0) FROM sms_links WHERE kind = 'confirm' AND state = 'no' AND answer_at > ?",
        _iso(since)) or 0)


async def plink_last_want(since: datetime) -> int:
    """Номер последней перемены «хочу место» после `since`, ещё ждущей стойку (0 — нет)."""
    return int(await _fetchval(
        "SELECT COALESCE(MAX(seq), 0) FROM sms_links WHERE kind = 'offer' AND state = 'want' AND answer_at > ?",
        _iso(since)) or 0)


async def plink_stale() -> list[str]:
    """Живые коды визитов, которых больше нет в прежнем виде: иначе пациент ответил бы на несуществующее."""
    rows = await _fetch(
        f"""SELECT l.code FROM sms_links l
                 LEFT JOIN appointments a ON a.id = l.appt_id
                 LEFT JOIN patients p ON p.id = l.patient_id
            WHERE l.state IN {_LIVE_SQL}
              AND (a.id IS NULL OR a.status = 'cancelled' OR l.starts_key <> {_STARTS_SQL}
                   OR p.id IS NULL OR COALESCE(p.sms_off, 0) = 1 OR COALESCE(p.archived, 0) = 1)
            ORDER BY l.created_at""")
    return [r["code"] for r in rows]


async def plink_mark_closed(codes: list[str]) -> None:
    """Закрыть у себя — сервер узнает следующим проходом (`plink_unshut`)."""
    for code in codes:
        await _execute(f"UPDATE sms_links SET state = 'closed' WHERE code = ? AND state IN {_LIVE_SQL}", code)


async def plink_hold(code: str) -> str | None:
    """`moving` на время переноса, чтобы уборка не закрыла код до итога; → прежнее состояние или None."""
    rows = await _fetch(f"SELECT state FROM sms_links WHERE code = ? AND state IN {_LIVE_SQL}", code)
    if not rows:
        return None
    n = await _execute(f"UPDATE sms_links SET state = 'moving' WHERE code = ? AND state IN {_LIVE_SQL}", code)
    return rows[0]["state"] if n else None


async def plink_unhold(code: str, back: str) -> None:
    """Перенос не удался — код снова живой в прежнем состоянии."""
    if back in LINK_LIVE:
        await _execute("UPDATE sms_links SET state = ? WHERE code = ? AND state = 'moving'", back, code)


async def plink_result(codes: list[str], state: str) -> None:
    """Итог по кодам предложения (`moved` / `taken`) — у себя; сервер узнает проходом цикла."""
    if state not in LINK_RESULTS:
        raise ValueError(state)
    for code in codes:
        await _execute(
            f"""UPDATE sms_links SET state = ?, shut_at = NULL
                WHERE code = ? AND kind = 'offer' AND (state IN {_LIVE_SQL} OR state = 'moving')""",
            state, code)


async def plink_results_unsent(limit: int = 200) -> list[tuple[str, str]]:
    rows = await _fetch(
        "SELECT code, state FROM sms_links WHERE state IN ('moved', 'taken') AND shut_at IS NULL "
        "ORDER BY created_at LIMIT ?", limit)
    return [(r["code"], r["state"]) for r in rows]


async def plink_results_shut(codes: list[str]) -> None:
    now = _utcnow_iso()
    for code in codes:
        await _execute("UPDATE sms_links SET shut_at = ? WHERE code = ? AND state IN ('moved', 'taken')", now, code)


async def plink_unshut(limit: int = 200) -> list[str]:
    rows = await _fetch(
        "SELECT code FROM sms_links WHERE state = 'closed' AND shut_at IS NULL ORDER BY created_at LIMIT ?",
        limit)
    return [r["code"] for r in rows]


async def plink_shut(codes: list[str]) -> None:
    now = _utcnow_iso()
    for code in codes:
        await _execute("UPDATE sms_links SET shut_at = ? WHERE code = ? AND state = 'closed'", now, code)


async def plink_patient_rows(pid: int) -> list:
    """Коды пациента — его выгрузке по 195-му (ответ пациента — его данные)."""
    return await _fetch(
        """SELECT code, kind, appt_id, starts_key, state, until_at, created_at, answer_at
           FROM sms_links WHERE patient_id = ? ORDER BY created_at""", pid)


def _plink_forget_sql(codes: list[str]) -> str:
    """Оператор «закрыть коды на сервере» для стирания; коды — текстом, поэтому только по правилу кода."""
    good = [c for c in codes if _CODE.match(c)]
    if not good:
        return ""
    val = ",".join(good)
    return (f"INSERT INTO schema_meta(key, value) VALUES('{PLINK_CLOSE_META}', '{val}') "
            "ON CONFLICT(key) DO UPDATE SET value = CASE WHEN value = '' THEN excluded.value "
            "ELSE value || ',' || excluded.value END;")


async def plink_codes_of(pid: int) -> list[str]:
    """Коды пациента, которые сервер ещё может открыть (не подтверждённые закрытием)."""
    rows = await _fetch(
        "SELECT code FROM sms_links WHERE patient_id = ? AND shut_at IS NULL", pid)
    return [r["code"] for r in rows]


async def plink_forget(pid: int) -> None:
    """Обезличивание: строки кодов уходят, коды — в список закрытия, отдельной транзакцией."""
    sql = _plink_forget_sql(await plink_codes_of(pid))
    if sql:
        await _execute(sql)
    await _execute("DELETE FROM sms_links WHERE patient_id = ?", pid)
