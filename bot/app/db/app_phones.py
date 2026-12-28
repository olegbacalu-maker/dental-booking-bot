"""Телефоны клиники, с которых бронируют часы: чей, каким ключом подписывает, когда подключён и убран."""
from __future__ import annotations

from datetime import datetime

from .conn import _execute, _fetch, _iso, _utcnow_iso

# snap_* — последний отправленный телефону снимок часов; pk после записи не меняется никогда
APP_PHONES_DDL = [
    """CREATE TABLE IF NOT EXISTS app_phones(
  id TEXT PRIMARY KEY,
  uid TEXT NOT NULL,
  role TEXT NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  pk TEXT NOT NULL,
  kid TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  linked_at TEXT NOT NULL,
  linked_by TEXT NOT NULL DEFAULT '',
  ok_at TEXT,
  used_at TEXT,
  off_at TEXT,
  off_sent INTEGER NOT NULL DEFAULT 0,
  snap_seq INTEGER NOT NULL DEFAULT 0,
  snap_fp TEXT NOT NULL DEFAULT '',
  snap_at TEXT
)""",
]
_APP_PHONE_COLS = "id, uid, role, name, pk, kid, label, linked_at, linked_by, ok_at, used_at, off_at, off_sent, om"


async def app_phone_add(id: str, *, uid: str, role: str, name: str, pk: str, kid: str, label: str, by: str, om: str) -> bool:
    """Записать подключённый телефон; False — номер занят: чужую строку новым ключом не переписать."""
    return await _execute(
        """INSERT INTO app_phones(id, uid, role, name, pk, kid, label, linked_at, linked_by, om)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
        id, uid, role, name, pk, kid, label, _utcnow_iso(), by, om) > 0


async def app_phone_get(id: str) -> dict | None:
    rows = await _fetch(f"SELECT {_APP_PHONE_COLS} FROM app_phones WHERE id = ?", id)
    return rows[0] if rows else None


async def app_phone_rows() -> list[dict]:
    """Все строки: рабочие первыми, последний подключённый сверху."""
    return await _fetch(f"SELECT {_APP_PHONE_COLS} FROM app_phones ORDER BY off_at IS NOT NULL, linked_at DESC, id")


async def app_phone_off(id: str, *, sent: bool = False) -> bool:
    """Убрать телефон; False — уже убран или его нет. Обратно не включается: только подключить заново."""
    return await _execute("UPDATE app_phones SET off_at = ?, off_sent = ? WHERE id = ? AND off_at IS NULL",
                          _utcnow_iso(), int(sent), id) > 0


async def app_phone_told(id: str) -> None:
    """Сервер узнал, что телефон убран."""
    await _execute("UPDATE app_phones SET off_sent = 1 WHERE id = ? AND off_at IS NOT NULL", id)


async def app_phone_ok(id: str) -> None:
    """Сервер впервые назвал телефон рабочим: человек подтвердил цифры и на нём."""
    await _execute("UPDATE app_phones SET ok_at = ? WHERE id = ? AND ok_at IS NULL", _utcnow_iso(), id)


async def app_phone_used(id: str) -> None:
    """С телефона поставлена бронь."""
    await _execute("UPDATE app_phones SET used_at = ? WHERE id = ?", _utcnow_iso(), id)


async def app_phone_snap(id: str) -> dict:
    """Последний принятый сервером снимок часов: {seq, fp}."""
    rows = await _fetch("SELECT snap_seq AS seq, snap_fp AS fp FROM app_phones WHERE id = ?", id)
    return rows[0] if rows else {"seq": 0, "fp": ""}


async def app_phone_snapped(id: str, seq: int, fp: str) -> None:
    """Сервер принял снимок `seq`: содержимое телефону не посылают снова, пока отпечаток тот же."""
    await _execute("UPDATE app_phones SET snap_seq = ?, snap_fp = ?, snap_at = ? WHERE id = ?", seq, fp, _utcnow_iso(), id)


async def app_phones_prune(before: datetime) -> int:
    """Убранные раньше `before`, о которых сервер уже знает, стираются."""
    return await _execute("DELETE FROM app_phones WHERE off_at < ? AND off_sent = 1", _iso(before))
