"""Копия для телефона: таблицы карточек, триггеры-пометки, журнал пометок и состояние."""
from __future__ import annotations

from contextlib import contextmanager

from .conn import _execute, _fetch, _script


# номер пометки не должен повторяться: снимают её по номеру, а новая с прежним номером пропала бы
COPIE_DDL = ["""CREATE TABLE IF NOT EXISTS copy_dirty(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  k TEXT NOT NULL,
  v TEXT NOT NULL
)""", """CREATE TABLE IF NOT EXISTS copy_state(
  key TEXT PRIMARY KEY,
  value TEXT
)"""]

_COPY_DAY = "{r}.starts_at || '|' || COALESCE({r}.doctor_id, '')"

# Таблица → что она задевает: p — пациент, a — день врача, m — день кассы, q — заявки. {r} — OLD или NEW.
# Отсюда же берут таблицы сборщики карточек: читать таблицу, которой здесь нет, им нельзя.
COPY_MARKS: dict[str, tuple[tuple[str, str], ...]] = {
    "patients": (("p", "{r}.id"),),
    "patient_alerts": (("p", "{r}.patient_id"),),
    "anamneza": (("p", "{r}.patient_id"),),
    "teeth": (("p", "{r}.patient_id"),),
    "bridges": (("p", "{r}.patient_id"),),
    "visit_records": (("p", "{r}.patient_id"),),
    "plan_items": (("p", "{r}.patient_id"),),
    "payments": (("p", "{r}.patient_id"), ("m", "{r}.at")),
    "appointments": (("p", "{r}.patient_id"), ("a", _COPY_DAY)),
    "appt_calls": (("a", "(SELECT " + _COPY_DAY.replace("{r}", "x")
                    + " FROM appointments x WHERE x.id = {r}.appointment_id)"),),
    "cereri": (("q", "''"),),
}
COPY_OPS = {"ins": "INSERT", "upd": "UPDATE", "del": "DELETE"}
COPY_ALL = "*"                  # пометка «сверить всё»
COPY_MAX = 50_000
COPY_HERE = "la_server"          # на сервере лежит копия: выключили — её надо стереть и там

_COPY_HAS = "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'copy\\_%' ESCAPE '\\'"


def copy_triggers() -> dict[str, str]:
    """{имя: SQL} — по три на таблицу и предел журнала."""
    out = {}
    for table, marks in COPY_MARKS.items():
        for op, word in COPY_OPS.items():
            body = ""
            for k, expr in marks:
                new, old = expr.format(r="NEW"), expr.format(r="OLD")
                if op != "del":
                    body += f" INSERT INTO copy_dirty(k, v) SELECT '{k}', {new} WHERE {new} IS NOT NULL;"
                if op != "ins":
                    # строка переехала к другому пациенту или дню — помечены оба, осталась на месте — один
                    other = f" AND {old} IS NOT {new}" if op == "upd" else ""
                    body += f" INSERT INTO copy_dirty(k, v) SELECT '{k}', {old} WHERE {old} IS NOT NULL{other};"
            name = f"copy_{table}_{op}"
            out[name] = f"CREATE TRIGGER {name} AFTER {word} ON {table} BEGIN{body} END"
    # предел держит сама база: пометки пишет и прежняя версия программы, которая их не разбирает
    out["copy_dirty_cap"] = (
        f"CREATE TRIGGER copy_dirty_cap AFTER INSERT ON copy_dirty "
        f"WHEN NEW.id - (SELECT MIN(id) FROM copy_dirty) >= {COPY_MAX} "
        f"BEGIN DELETE FROM copy_dirty; INSERT INTO copy_dirty(k, v) VALUES('{COPY_ALL}', ''); END")
    return out


async def _copy_drops() -> list[tuple]:
    return [(f"DROP TRIGGER {r['name']}", ()) for r in await _fetch(_COPY_HAS)]


async def copy_unhook() -> None:
    """Снять все триггеры копии; пометки остаются."""
    # пересборка таблицы шагом схемы молча теряет её триггеры, а чужой триггер на ней роняет старт
    if drops := await _copy_drops():
        await _script(drops)


async def copy_hook() -> None:
    """Поставить триггеры и пометить всё: что изменилось без них, журнал не знает. Прежние пометки остаются."""
    await _script([*await _copy_drops(), *((sql, ()) for sql in copy_triggers().values()),
                   ("INSERT INTO copy_dirty(k, v) VALUES(?, '')", (COPY_ALL,)),
                   ("INSERT INTO copy_state(key, value) VALUES(?, '1') ON CONFLICT(key) DO NOTHING", (COPY_HERE,))])


async def copy_forget(here: bool) -> None:
    """Копия выключена: ни триггеров, ни пометок, ни состояния; `here` — помнить, что на сервере она ещё лежит."""
    await _script([*await _copy_drops(), ("DELETE FROM copy_dirty", ()),
                   ("DELETE FROM copy_state WHERE key <> ?", (COPY_HERE if here else "",))])


async def copy_seq() -> int:
    """Номер последней пометки; снятые его не уменьшают."""
    # `_fetch`: опрос раз в секунду не вправе подтвердить чужую открытую транзакцию
    rows = await _fetch("SELECT seq FROM sqlite_sequence WHERE name = 'copy_dirty'")
    return rows[0]["seq"] if rows else 0


async def copy_get(key: str) -> str | None:
    rows = await _fetch("SELECT value FROM copy_state WHERE key = ?", key)
    return rows[0]["value"] if rows else None


async def copy_set(key: str, value: str) -> None:
    await _execute("INSERT INTO copy_state(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                   key, value)


async def copy_rows(prefix: str) -> dict[str, str]:
    """Строки состояния, чей ключ начинается с `prefix`."""
    rows = await _fetch("SELECT key, value FROM copy_state WHERE substr(key, 1, ?) = ?", len(prefix), prefix)
    return {r["key"]: r["value"] for r in rows}


async def copy_put(rows: dict[str, str | None]) -> None:
    """Записать строки состояния одним куском; None — убрать."""
    if rows:
        await _script([("DELETE FROM copy_state WHERE key = ?", (k,)) if v is None else
                       ("INSERT INTO copy_state(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
                       for k, v in rows.items()])


async def copy_release(ids: list[int]) -> None:
    """Снять пометки: все их карточки приняты сервером."""
    steps = []
    for n in range(0, len(ids), 500):
        part = ids[n:n + 500]
        steps.append((f"DELETE FROM copy_dirty WHERE id IN ({','.join('?' * len(part))})", tuple(part)))
    if steps:
        await _script(steps)


# ---------- отдельное соединение, только чтение ----------


@contextmanager
def reader():
    """Второе соединение с картотекой на один снимок; открывать и читать — в одном и том же потоке."""
    from .. import paths
    from .schema import _sqlite_driver
    con = _sqlite_driver(str(paths.db_file()))[1]()
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        yield con
    finally:
        con.close()


def copy_marks(con, after: int = 0) -> dict[tuple[str, str], list[int]]:
    """Пометки снимка с номером больше `after`: (буква, значение) → номера."""
    out: dict[tuple[str, str], list[int]] = {}
    for i, k, v in con.execute("SELECT id, k, v FROM copy_dirty WHERE id > ? ORDER BY id", (after,)):
        out.setdefault((k, v), []).append(i)
    return out
