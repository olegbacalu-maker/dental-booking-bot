"""Заявки пациентов из приложения: строка живёт от забора до 30 дней после закрытия; решения — `core/cereri.py`."""
from __future__ import annotations

import re
from datetime import datetime

from .conn import _execute, _fetch, _fetchval, _iso, _utcnow_iso, get_meta
from .patients import _fold

CERERI_DDL = [
    """CREATE TABLE IF NOT EXISTS cereri(
  id TEXT PRIMARY KEY,
  nume TEXT NOT NULL,
  tel TEXT NOT NULL,
  tel_key TEXT NOT NULL,
  zi TEXT NOT NULL DEFAULT '',
  parte TEXT NOT NULL DEFAULT '',
  motiv TEXT NOT NULL DEFAULT '',
  a_mai_fost INTEGER,
  limba TEXT NOT NULL DEFAULT 'ro',
  src TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'noua',
  tries INTEGER NOT NULL DEFAULT 0,
  state_at TEXT,
  was TEXT NOT NULL DEFAULT '',
  was_at TEXT,
  rev INTEGER NOT NULL DEFAULT 0,
  at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  shut_at TEXT,
  closed_by TEXT NOT NULL DEFAULT '',
  appt_id INTEGER,
  sent TEXT NOT NULL DEFAULT '',
  blocked INTEGER NOT NULL DEFAULT 0
)""",
    "CREATE INDEX IF NOT EXISTS ix_cereri_state ON cereri(state, at)",
    "CREATE INDEX IF NOT EXISTS ix_cereri_tel ON cereri(tel_key)",
    "CREATE INDEX IF NOT EXISTS ix_cereri_appt ON cereri(appt_id) WHERE appt_id IS NOT NULL",
]

CERERE_NOUA, CERERE_SUNAT, CERERE_NU_RASPUNDE = "noua", "sunat", "nu_raspunde"
CERERE_PROGRAMAT, CERERE_REFUZAT, CERERE_FALS = "programat", "refuzat", "fals"
CERERE_OPEN = (CERERE_NOUA, CERERE_SUNAT, CERERE_NU_RASPUNDE)
CERERE_CLOSED = (CERERE_PROGRAMAT, CERERE_REFUZAT, CERERE_FALS)
_CERERE_OPEN_SQL = "('noua','sunat','nu_raspunde')"
# что должен знать сервер о заявке в этом состоянии; `sent` — что он уже подтвердил
_CERERE_ST_SQL = "CASE state WHEN 'programat' THEN 'booked' WHEN 'refuzat' THEN 'closed' WHEN 'fals' THEN 'closed' ELSE 'open' END"
CERERE_GONE = "gone"                    # сервер строку стёр: слать ему больше нечего
# `blocked`: запрет телефона не просили · сервер подтвердил · пора снять · запрос ушёл, ответа ещё нет
_CERERE_FREE, _CERERE_HELD, _CERERE_LIFT, _CERERE_ASKED = 0, 1, 2, 3
CERERI_CLOSE_META = "cereri_close"      # номера стёртых заявок, пока сервер не подтвердил закрытие
_CERERE_ID = re.compile(r"[A-Za-z0-9_-]{22}")
_CERERE_COLS = ("id, nume, tel, tel_key, zi, parte, motiv, a_mai_fost, limba, src, state, tries, state_at, was, "
                "rev, at, created_at, shut_at, closed_by, appt_id")
# вкладка списка (закрытые — True) и фиши по номерам: те же запросы читает карточка заявок для телефонов
CERERI_ROWS_SQL = {closed: f"SELECT {_CERERE_COLS} FROM cereri WHERE state {'NOT ' if closed else ''}IN {_CERERE_OPEN_SQL} "
                           f"ORDER BY {'shut_at' if closed else 'at'} DESC, id" for closed in (False, True)}
PHONE_FISE_SQL = """SELECT id, name, file_no, archived, tel_key FROM patients
                    WHERE tel_key IN ({keys})
                    ORDER BY archived, id"""


async def cerere_add(id: str, r: dict, tel_key: str, at: datetime) -> bool:
    """Записать забранную заявку; False — она уже есть или её стёрли вместе с пациентом."""
    # одним запросом: стирание, вставшее между проверкой и вставкой, вернуло бы стёртого человека
    return await _execute(
        """INSERT INTO cereri(id, nume, tel, tel_key, zi, parte, motiv, a_mai_fost, limba, src, at, created_at)
           SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
           WHERE NOT EXISTS (SELECT 1 FROM schema_meta WHERE key = ? AND instr(',' || value || ',', ',' || ? || ',') > 0)
           ON CONFLICT(id) DO NOTHING""",
        id, r["nume"], r["tel"], tel_key, r["zi"], r["parte"], r["motiv"], r["a_mai_fost"], r["limba"], r["src"],
        _iso(at), _utcnow_iso(), CERERI_CLOSE_META, id) > 0


async def cerere_again(id: str) -> None:
    """Сервер прислал посылку ещё раз: ответ ему повторить."""
    await _execute("UPDATE cereri SET sent = '' WHERE id = ?", id)


async def cerere_get(id: str) -> dict | None:
    rows = await _fetch(f"SELECT {_CERERE_COLS} FROM cereri WHERE id = ?", id)
    return rows[0] if rows else None


async def cereri_rows(closed: bool) -> list:
    """Одна вкладка: открытые — новые сверху, закрытые — последняя закрытая сверху."""
    return await _fetch(CERERI_ROWS_SQL[closed])


async def cereri_counts() -> dict:
    """Числа вкладок и меню; `newest` — когда пришла последняя заявка, какой бы она ни стала; `stamp` — менялось ли что-то."""
    r = (await _fetch(f"""SELECT COUNT(CASE WHEN state = 'noua' THEN 1 END) AS noua,
                                 COUNT(CASE WHEN state IN {_CERERE_OPEN_SQL} THEN 1 END) AS deschise,
                                 COUNT(CASE WHEN state NOT IN {_CERERE_OPEN_SQL} THEN 1 END) AS inchise,
                                 MAX(created_at) AS last_at, COUNT(*) AS n, COALESCE(SUM(rev), 0) AS revs FROM cereri"""))[0]
    return {"noua": r["noua"], "deschise": r["deschise"], "inchise": r["inchise"], "newest": r["last_at"],
            "stamp": f"{r['n']}.{r['revs']}.{r['last_at'].timestamp():.0f}" if r["last_at"] else ""}


async def cereri_while_closed(boot: datetime) -> int:
    """Сколько заявок пришло на сервер до пуска программы, забрано после него и ещё не тронуто."""
    return int(await _fetchval("SELECT COUNT(*) FROM cereri WHERE created_at >= ? AND at < ? AND state = 'noua'",
                               _iso(boot), _iso(boot)) or 0)


async def cereri_same_phone(since: datetime) -> dict:
    """Номер → сколько заявок с него пришло с мгновения `since`."""
    rows = await _fetch("SELECT tel_key, COUNT(*) AS n FROM cereri WHERE at >= ? AND tel_key <> '' GROUP BY tel_key",
                        _iso(since))
    return {r["tel_key"]: r["n"] for r in rows}


async def patients_by_phone_keys(keys) -> dict:
    """Номер → фиши с ним (семья делит один номер), живые раньше архивных."""
    keys = sorted({k for k in keys if k})
    out: dict = {}
    for i in range(0, len(keys), 500):
        part = keys[i:i + 500]
        for r in await _fetch(PHONE_FISE_SQL.format(keys=','.join('?' * len(part))), *part):
            out.setdefault(r["tel_key"], []).append(r)
    return out


async def cerere_set(id: str, rev: int, state: str, by: str) -> bool:
    """Новое состояние, если заявку никто не менял с `rev`; False — менял или её нет."""
    now = _utcnow_iso()
    if state in CERERE_OPEN:
        return await _execute(
            f"""UPDATE cereri SET state = ?, state_at = ?, rev = rev + 1, tries = tries + ?
                WHERE id = ? AND rev = ? AND state IN {_CERERE_OPEN_SQL}""",
            state, now, int(state == CERERE_NU_RASPUNDE), id, rev) > 0
    return await _execute(
        f"""UPDATE cereri SET was = state, was_at = state_at, state = ?, state_at = ?, shut_at = ?, closed_by = ?,
                   blocked = CASE WHEN ? = 'fals' AND blocked <> {_CERERE_FREE} THEN {_CERERE_ASKED} ELSE blocked END, rev = rev + 1
            WHERE id = ? AND rev = ? AND state IN {_CERERE_OPEN_SQL}""",
        state, now, now, by, state, id, rev) > 0


async def cerere_reopen(id: str, rev: int) -> bool:
    """Открыть заново — с прежним состоянием; запрет телефона, даже неподтверждённый, — снять, визит помнится."""
    return await _execute(
        f"""UPDATE cereri SET state = CASE WHEN was = '' THEN 'noua' ELSE was END, state_at = was_at, was = '',
                   was_at = NULL, shut_at = NULL, closed_by = '',
                   blocked = CASE WHEN blocked = {_CERERE_FREE} THEN {_CERERE_FREE} ELSE {_CERERE_LIFT} END, rev = rev + 1
            WHERE id = ? AND rev = ? AND state NOT IN {_CERERE_OPEN_SQL}""", id, rev) > 0


async def cerere_bind(id: str, appt_id: int, by: str) -> bool:
    """Заявка записана визитом. Без `rev`: визит уже стоит, и отметка коллеги его не отменяет."""
    now = _utcnow_iso()
    return await _execute(
        f"""UPDATE cereri SET was = CASE WHEN state IN {_CERERE_OPEN_SQL} THEN state ELSE was END,
                   was_at = CASE WHEN state IN {_CERERE_OPEN_SQL} THEN state_at ELSE was_at END,
                   state = 'programat', state_at = ?, shut_at = ?, closed_by = ?, appt_id = ?, rev = rev + 1
            WHERE id = ? AND state <> 'programat'""", now, now, by, appt_id, id) > 0


async def cerere_visit(id: str) -> dict | None:
    """Визит, уже записанный по этой заявке: {id, starts_at, doctor}; отменённый и стёртый — не в счёт."""
    rows = await _fetch("""SELECT a.id, a.starts_at, a.doctor FROM cereri c JOIN appointments a ON a.id = c.appt_id
                           WHERE c.id = ? AND a.status <> 'cancelled'""", id)
    return rows[0] if rows else None


# ---------- что должен узнать сервер ----------


async def cereri_owed() -> list[dict]:
    """Ответы, которых сервер ещё не подтвердил: [{id, st}], давние первыми; стёртые заявки — `closed`."""
    # «fals» ждёт, пока сервер закроет устройство: после ответа он его уже не знает
    # запрет сервер снимает по `open`: этот ответ уходит, даже если заявку с тех пор закрыли иначе
    rows = await _fetch(f"""SELECT id, CASE WHEN blocked = {_CERERE_LIFT} THEN 'open' ELSE {_CERERE_ST_SQL} END AS st FROM cereri
                            WHERE sent <> '{CERERE_GONE}' AND (blocked = {_CERERE_LIFT} OR (sent <> {_CERERE_ST_SQL}
                              AND (state <> 'fals' OR blocked = {_CERERE_HELD}))) ORDER BY created_at, id""")
    return [{"id": r["id"], "st": r["st"]} for r in rows] + [{"id": i, "st": "closed"} for i in await cereri_dropped()]


async def cereri_settled(done: list[dict], gone) -> None:
    """Сервер принял ответы `done`; `gone` — строк у него уже нет. Состояние, сменённое за время запроса, уйдёт следом."""
    for a in done:
        await _execute(f"""UPDATE cereri SET sent = ?, blocked = CASE WHEN blocked = {_CERERE_LIFT} AND ? = 'open' THEN {_CERERE_FREE}
                                  ELSE blocked END WHERE id = ?""", a["st"], a["st"], a["id"])
    for i in gone:
        await _execute("UPDATE cereri SET sent = ? WHERE id = ?", CERERE_GONE, i)
    # стёртую за время запроса сервер мог подтвердить открытой — её закрытие ещё впереди
    past = {a["id"] for a in done if a["st"] == "closed"} | set(gone)
    for i in past.intersection(await cereri_dropped()):
        # правкой на месте: стирание могло дописать список уже после чтения
        await _execute("""UPDATE schema_meta SET value = trim(replace(',' || value || ',', ',' || ? || ',', ','), ',')
                          WHERE key = ?""", i, CERERI_CLOSE_META)
    await _execute("DELETE FROM schema_meta WHERE key = ? AND value = ''", CERERI_CLOSE_META)


async def cereri_dropped() -> list[str]:
    return [i for i in (await get_meta(CERERI_CLOSE_META) or "").split(",") if i]


async def cereri_to_block() -> list[str]:
    """«Fals», о которых сервер ещё не знает: устройство надо закрыть."""
    return [r["id"] for r in await _fetch(
        f"SELECT id FROM cereri WHERE state = 'fals' AND blocked IN ({_CERERE_FREE}, {_CERERE_ASKED}) ORDER BY shut_at, id")]


async def cerere_blocking(id: str) -> None:
    """Запрос запрета уходит: с этой минуты сервер мог его поставить, и «Redeschide» обязан его снять."""
    await _execute(f"UPDATE cereri SET blocked = {_CERERE_ASKED} WHERE id = ? AND state = 'fals' AND blocked = {_CERERE_FREE}", id)


async def cerere_blocked(id: str) -> None:
    await _execute(f"UPDATE cereri SET blocked = {_CERERE_HELD} WHERE id = ? AND state = 'fals' AND blocked = {_CERERE_ASKED}", id)


# ---------- сроки, стирание, выгрузка ----------


async def cereri_prune(before: datetime) -> int:
    """Закрытые раньше `before` стираются."""
    return await _execute(f"DELETE FROM cereri WHERE state NOT IN {_CERERE_OPEN_SQL} AND shut_at < ?", _iso(before))


def cerere_name(name: str) -> tuple:
    """Имя для сравнения: без диакритики и порядка слов."""
    return tuple(sorted(_fold(name).replace("-", " ").split()))


async def cereri_of(pid: int) -> list[dict]:
    """Заявки пациента — один отбор на стирание и выгрузку: записанные его визитом и незаписанные с его номером."""
    me = await _fetch("SELECT name, tel_key FROM patients WHERE id = ?", pid)
    if not me:
        return []
    key = me[0]["tel_key"] or ""
    rows = await _fetch(
        f"""SELECT {_CERERE_COLS}, sent,
                   (SELECT a.patient_id FROM appointments a WHERE a.id = cereri.appt_id AND cereri.state = 'programat') AS booked_pid
            FROM cereri WHERE (state = 'programat' AND appt_id IN (SELECT id FROM appointments WHERE patient_id = ?))
               OR (tel_key <> '' AND tel_key = ?) ORDER BY at, id""", pid, key)
    # номер семьи общий: незаписанная заявка принадлежит тому, чьё имя в ней стоит
    shared = bool(key) and bool(await _fetchval(
        "SELECT 1 FROM patients WHERE id <> ? AND tel_key = ? LIMIT 1", pid, key))
    mine = cerere_name(me[0]["name"] or "")
    return [r for r in rows if r["booked_pid"] == pid or (
        r["booked_pid"] is None and (not shared or cerere_name(r["nume"]) == mine))]


def _cereri_forget_sql(rows: list[dict]) -> list[str]:
    """Стирание текстом: его исполняет и скрипт, которому параметры недоступны; номера — только годного вида."""
    ids = [r["id"] for r in rows if _CERERE_ID.fullmatch(r["id"])]
    if not ids:
        return []
    # остаются списком: посылка, забранная ещё раз, вернула бы стёртого человека
    owed = [r["id"] for r in rows if r["id"] in ids and r["sent"] not in ("booked", "closed", CERERE_GONE)]
    keep = [f"""INSERT INTO schema_meta(key, value) VALUES('{CERERI_CLOSE_META}', '{",".join(owed)}')
                ON CONFLICT(key) DO UPDATE SET value = value || ',' || excluded.value"""] if owed else []
    return [*keep, "DELETE FROM cereri WHERE id IN (" + ",".join(f"'{i}'" for i in ids) + ")"]


async def cereri_forget(pid: int) -> None:
    for sql in _cereri_forget_sql(await cereri_of(pid)):
        await _execute(sql)
