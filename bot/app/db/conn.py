"""Соединение картотеки (одно, `db._CONN`, ставит `schema.init`): выборки, даты, schema_meta как словарь."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from .. import db


DATABASE_URL = os.environ.get("DATABASE_URL", "")

log = logging.getLogger("db")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _utcnow_iso() -> str:
    return _iso(datetime.now(timezone.utc))


def _parse_dt(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


_DT_COLS = {"starts_at", "created_at", "uploaded_at", "updated_at", "at",
            "last_at", "next_at", "done_at", "waiting_at", "arrived_at",
            "state_at", "until_at", "visit_at", "removed_at", "mkt_at",
            "undone_at", "edited_at", "answer_at", "shut_at", "call_at",
            "earlier_at", "slot_at", "moved_from", "settled_at", "wave_at", "send_at",
            "pressed_at", "cancelled_at", "moved_sms_at",
            "linked_at", "ok_at", "used_at", "off_at"}


def _rowdict(row) -> dict:
    d = dict(row)
    for k in _DT_COLS & d.keys():
        if d[k] is not None:
            d[k] = _parse_dt(d[k])
    return d


# ---------- низкоуровневые помощники ----------

async def _fetch(sql: str, *args) -> list[dict]:
    cur = await db._CONN.execute(sql, args)
    rows = await cur.fetchall()
    await cur.close()
    return [_rowdict(r) for r in rows]


async def _fetchval(sql: str, *args):
    cur = await db._CONN.execute(sql, args)
    row = await cur.fetchone()
    await cur.close()
    await db._CONN.commit()
    return row[0] if row else None


async def _execute(sql: str, *args) -> int:
    cur = await db._CONN.execute(sql, args)
    await db._CONN.commit()
    n = cur.rowcount
    await cur.close()
    return n


async def _script(sql: list[tuple]) -> None:
    """Команды `(sql, параметры)` — все или ни одной и одним обращением к потоку базы: между двумя чужая корутина не встанет."""
    con = db._CONN

    def run() -> None:
        raw = con._conn
        # точка сохранения вложена в уже открытую транзакцию, BEGIN и executescript её бы оборвали
        raw.execute("SAVEPOINT dp_script")
        try:
            for cmd, args in sql:
                raw.execute(cmd, args)
            raw.execute("RELEASE dp_script")
        except Exception:
            if raw.in_transaction:
                raw.execute("ROLLBACK TO dp_script")
                raw.execute("RELEASE dp_script")
            raise

    await con._execute(run)
    await con.commit()


# Служебные пары ключ-значение ЖИВУТ В schema_meta намеренно: таблица есть у
# каждой клиники с первой версии, значит новой миграции не нужно. Ключи не
# пересекаются с 'version' — он занят номером схемы.

async def get_meta(key: str) -> str | None:
    try:
        return await _fetchval(
            "SELECT value FROM schema_meta WHERE key = ?", key)
    except Exception as e:  # noqa: BLE001 — служебное значение не роняет старт
        log.warning("get_meta(%s) failed: %r", key, e)
        return None


async def set_meta(key: str, value: str) -> None:
    await _execute(
        """INSERT INTO schema_meta(key, value) VALUES(?, ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
        key, value,
    )


async def del_meta(key: str) -> None:
    await _execute("DELETE FROM schema_meta WHERE key = ?", key)
