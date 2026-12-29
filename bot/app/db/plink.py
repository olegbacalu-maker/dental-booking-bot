"""Ответ пациента ссылкой из SMS: коды визитов к их началу, ответы и закрытие на сервере."""
from __future__ import annotations

import re
from datetime import datetime

from .conn import _execute, _fetch, _fetchval, _iso, _script, _utcnow_iso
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
CREATE TABLE IF NOT EXISTS visit_codes(
  code TEXT PRIMARY KEY,
  appt_id INTEGER NOT NULL,
  patient_id INTEGER NOT NULL,
  ask TEXT NOT NULL DEFAULT '',
  way INTEGER NOT NULL DEFAULT 0,
  nr TEXT NOT NULL DEFAULT '',
  pressed_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_visit_codes_appt ON visit_codes(appt_id);
CREATE TABLE IF NOT EXISTS visit_phones(
  patient_id INTEGER NOT NULL,
  appt_id INTEGER NOT NULL DEFAULT 0,
  nr TEXT NOT NULL,
  at TEXT NOT NULL,
  PRIMARY KEY(patient_id, appt_id)
);
CREATE TABLE IF NOT EXISTS visit_late(
  appt_id INTEGER NOT NULL,
  patient_id INTEGER NOT NULL,
  starts_key TEXT NOT NULL,
  minutes INTEGER NOT NULL,
  at TEXT NOT NULL,
  shut_at TEXT,
  PRIMARY KEY(appt_id, starts_key)
);
CREATE TABLE IF NOT EXISTS cereri_phones(
  id TEXT PRIMARY KEY,
  nr TEXT NOT NULL,
  pid INTEGER
);
"""

LINK_OPEN, LINK_YES, LINK_NO, LINK_CLOSED = "open", "yes", "no", "closed"
LINK_WANT, LINK_STOP, LINK_MOVED, LINK_TAKEN, LINK_MOVING = "want", "stop", "moved", "taken", "moving"
LINK_CONFIRM, LINK_OFFER, LINK_VISIT = "confirm", "offer", "visit"
# виды, где пациент отвечает о самом визите, а не о месте
_ANSWER_KINDS_SQL = "('confirm','visit')"
# код ещё ждёт ответа или может его сменить; `stop` — последний ответ пациента
LINK_LIVE = (LINK_OPEN, LINK_YES, LINK_NO, LINK_WANT)
_LIVE_SQL = "('open','yes','no','want')"
# итог программы по коду предложения — уходит серверу, пока он его не принял
LINK_RESULTS = (LINK_MOVED, LINK_TAKEN)
PLINK_CLOSE_META = "plink_close"           # коды стёртых пациентов, которые ещё не закрыты на сервере
SMS_SILENT = "sms_silent"                  # причина в `sms_log`: оператор промолчал, SMS могла уйти
VISIT_DROP_META = "visit_drop"             # номера телефонов стёртых пациентов: сервер их ещё не стёр
_CODE = re.compile(r"^[A-HJ-NP-Z2-9]{6}$")
_NR = re.compile(r"^[A-Za-z0-9_-]{22}$")
# начало визита строкой ключа — та же, что `sms_plan.idem` и выборка дня `db/schedule.py`
_STARTS_SQL = "strftime('%Y-%m-%dT%H:%M:%SZ', a.starts_at)"


# пациент ответил «Nu pot veni» про нынешнее начало визита `a`, и отметка стоит: звонок стойки, новый ответ и
# перенос её снимают
_CANT_SQL = f"""EXISTS(SELECT 1 FROM appt_calls ac JOIN sms_links l ON l.appt_id = ac.appointment_id
                WHERE ac.appointment_id = a.id AND ac.result = 'cant'
                  AND l.kind IN {_ANSWER_KINDS_SQL} AND l.state = 'no' AND l.starts_key = {_STARTS_SQL})"""


async def plink_codes_for(appt_ids: list[int], kind: str = LINK_CONFIRM) -> dict:
    """Живые коды вида `kind` при нынешнем начале визита; код места в напоминании ответил бы «хочу место»."""
    if kind not in (LINK_CONFIRM, LINK_VISIT):
        raise ValueError(kind)
    if not appt_ids:
        return {}
    lite = ",".join("?" for _ in appt_ids)
    rows = await _fetch(
        f"""SELECT l.appt_id, l.code FROM sms_links l JOIN appointments a ON a.id = l.appt_id
            WHERE l.appt_id IN ({lite}) AND l.kind = ? AND l.state IN {_LIVE_SQL}
              AND l.starts_key = {_STARTS_SQL}
            ORDER BY l.created_at""", *appt_ids, kind)
    return {r["appt_id"]: r["code"] for r in rows}


async def plink_no_at(appt_id: int) -> datetime | None:
    """Самый ранний ответ «nu vin» ссылкой на нынешнее начало визита; None — пациент ссылкой не отказывался."""
    rows = await _fetch(
        f"""SELECT MIN(l.answer_at) AS answer_at FROM sms_links l JOIN appointments a ON a.id = l.appt_id
            WHERE l.appt_id = ? AND l.kind IN {_ANSWER_KINDS_SQL} AND l.state = 'no'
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
    """Сколько кодов из SMS ещё ждут ответа или могут его сменить; коды визитов живут месяцами — у них `visit_pace`."""
    return int(await _fetchval(
        f"SELECT COUNT(*) FROM sms_links WHERE kind <> 'visit' AND state IN {_LIVE_SQL} AND until_at > ?", _iso(now)) or 0)


async def plink_last_no(since: datetime) -> int:
    """Номер последней перемены «не приду» после `since` (0 — нет); отказ от места сюда не входит."""
    return int(await _fetchval(
        f"SELECT COALESCE(MAX(seq), 0) FROM sms_links WHERE kind IN {_ANSWER_KINDS_SQL} AND state = 'no' AND answer_at > ?",
        _iso(since)) or 0)


async def plink_last_want(since: datetime) -> int:
    """Номер последней перемены «хочу место» после `since`, ещё ждущей стойку (0 — нет)."""
    return int(await _fetchval(
        "SELECT COALESCE(MAX(seq), 0) FROM sms_links WHERE kind = 'offer' AND state = 'want' AND answer_at > ?",
        _iso(since)) or 0)


async def plink_stale(far: datetime, page: bool = True) -> list[str]:
    """Живые коды визитов, которых больше нет в прежнем виде: иначе пациент ответил бы на несуществующее."""
    # код визита переживает перенос и отказ от SMS: на него ведёт SMS, которая уже у пациента. Закрывается, когда новый
    # час серверу не сказать: страница выключена или визит дальше `far`
    rows = await _fetch(
        f"""SELECT l.code FROM sms_links l
                 LEFT JOIN appointments a ON a.id = l.appt_id
                 LEFT JOIN patients p ON p.id = l.patient_id
            WHERE l.state IN {_LIVE_SQL}
              AND (a.id IS NULL OR a.status = 'cancelled' OR p.id IS NULL OR COALESCE(p.archived, 0) = 1
                   OR (l.kind <> 'visit' AND (l.starts_key <> {_STARTS_SQL} OR COALESCE(p.sms_off, 0) = 1))
                   OR (l.kind = 'visit' AND (a.patient_id IS NOT l.patient_id OR a.starts_at >= ?
                                             OR (? = 0 AND l.starts_key <> {_STARTS_SQL}))))
            ORDER BY l.created_at""", _iso(far), int(page))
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


def _owed_sql(key: str, good: list[str]) -> str:
    return (f"INSERT INTO schema_meta(key, value) VALUES('{key}', '{','.join(good)}') "
            "ON CONFLICT(key) DO UPDATE SET value = CASE WHEN value = '' THEN excluded.value "
            "ELSE value || ',' || excluded.value END;") if good else ""


def _plink_forget_sql(codes: list[str]) -> str:
    """Оператор «закрыть коды на сервере» для стирания; коды — текстом, поэтому только по правилу кода."""
    return _owed_sql(PLINK_CLOSE_META, [c for c in codes if _CODE.match(c)])


async def plink_close_later(codes: list[str]) -> None:
    """Код, которого у программы нет (ответ на выдачу потерялся или пациента стёрли), — закрыть на сервере."""
    sql = _plink_forget_sql(codes)
    if sql:
        await _execute(sql)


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


# ---------- визиты на телефоне пациента ----------

# в `visit_codes` — то, что сервер уже принял (час — в `sms_links.starts_key`); есть строка — сервер код знает
_VISIT_NR_SQL = """COALESCE((SELECT f.nr FROM visit_phones f WHERE f.patient_id = a.patient_id AND f.appt_id = a.id),
                            (SELECT f.nr FROM visit_phones f WHERE f.patient_id = a.patient_id AND f.appt_id = 0), '')"""
# вопрос включает SMS о НЫНЕШНЕМ часе с этим кодом в тексте: журнал SMS помнит её и после переноса туда и обратно
_VISIT_ASK_SQL = f"""COALESCE((SELECT strftime('%Y-%m-%dT%H:%M:%SZ', MIN(s.created_at)) FROM sms_log s
                      WHERE s.appt_id = a.id AND s.kind = 'day_before'
                        AND (s.state IN ('sent','delivered','undelivered') OR s.error = '{SMS_SILENT}')
                        AND s.idem = 'appt:' || a.id || ':day_before:' || {_STARTS_SQL}
                        AND instr(s.text, '/' || l.code) > 0), '')"""
_VISIT_OPEN_SQL = "a.status <> 'cancelled' AND a.source <> 'note' AND COALESCE(p.archived, 0) = 0"


def _only(ids: list[int] | None, col: str = "a.id") -> tuple[str, list]:
    return ("", []) if ids is None else (f" AND {col} IN ({','.join('?' * len(ids))})", list(ids))


async def visit_rows(now: datetime, far: datetime, ids: list[int] | None = None) -> list[dict]:
    """Будущие визиты с кодом: что принял сервер (`starts_key`, `ask`, `way`, `nr`) и что должно быть (`want_*`)."""
    # CROSS JOIN держит порядок обхода от кодов: иначе ради ORDER BY читаются все прошлые визиты клиники
    more, args = _only(ids, "v.appt_id")
    return await _fetch(
        f"""SELECT l.code, l.state, l.starts_key, v.ask, v.way, v.nr, a.id AS appt_id, a.starts_at,
                   {_STARTS_SQL} AS want_key, {_VISIT_NR_SQL} AS want_nr, {_VISIT_ASK_SQL} AS want_ask
            FROM visit_codes v CROSS JOIN sms_links l ON l.code = v.code
                 CROSS JOIN appointments a ON a.id = l.appt_id AND a.patient_id = l.patient_id
                 JOIN patients p ON p.id = a.patient_id
            WHERE {_VISIT_OPEN_SQL} AND (a.starts_at > ? OR l.until_at > ?) AND a.starts_at < ?{more}
            ORDER BY a.starts_at, l.code""", _iso(now), _iso(now), _iso(far), *args)


async def visit_fresh(soon: datetime, far: datetime, limit: int, ids: list[int] | None = None) -> list[dict]:
    """Визиты без кода, которым он нужен: `ids` — названные вызывающим, без них — у кого есть номер телефона."""
    more, args = _only(ids)
    return await _fetch(
        f"""SELECT a.id, a.patient_id, a.starts_at, p.lang, {_STARTS_SQL} AS want_key, {_VISIT_NR_SQL} AS want_nr
            FROM appointments a JOIN patients p ON p.id = a.patient_id
            WHERE a.status = 'confirmed' AND {_VISIT_OPEN_SQL} AND a.starts_at > ? AND a.starts_at < ?{more}
              AND (? OR EXISTS(SELECT 1 FROM visit_phones f WHERE f.patient_id = a.patient_id AND f.appt_id IN (0, a.id)))
              AND NOT EXISTS(SELECT 1 FROM visit_codes v WHERE v.appt_id = a.id AND v.patient_id = a.patient_id)
            ORDER BY a.starts_at, a.id LIMIT ?""", _iso(soon), _iso(far), *args, int(ids is not None), limit)


async def visit_add(code: str, r: dict, way: bool, nr: str) -> bool:
    """Код, выданный сервером визиту `r` из `visit_fresh`; False — пациента успели стереть, код надо закрыть."""
    live = f"WHERE EXISTS(SELECT 1 FROM patients WHERE id = ? AND NOT {ERASED_SQL})"
    await _script([
        (f"""INSERT OR IGNORE INTO sms_links(code, kind, appt_id, patient_id, starts_key, state, until_at, created_at)
             SELECT ?, 'visit', ?, ?, ?, 'open', ?, ? {live}""",
         (code, r["id"], r["patient_id"], r["want_key"], _iso(r["starts_at"]), _utcnow_iso(), r["patient_id"])),
        (f"INSERT OR IGNORE INTO visit_codes(code, appt_id, patient_id, way, nr) SELECT ?, ?, ?, ?, ? {live}",
         (code, r["id"], r["patient_id"], int(way), nr, r["patient_id"]))])
    return bool(await _fetchval("SELECT 1 FROM visit_codes WHERE code = ?", code))


async def visit_accept(rows: list[dict], way: bool) -> None:
    """Сервер принял `want_*` этих строк `visit_rows`: новый час и открытый заново код стирают ответ и у нас."""
    cmds = []
    for r in rows:
        if r["starts_key"] != r["want_key"] or r["state"] == LINK_CLOSED:
            cmds += _visit_reset(r["code"], r["want_key"], r["starts_at"])
        ask = r["want_ask"] if r["starts_key"] != r["want_key"] else (r["want_ask"] or r["ask"])
        cmds.append(("UPDATE visit_codes SET ask = ?, way = ?, nr = ? WHERE code = ?",
                     (ask, int(way), r["want_nr"] or r["nr"], r["code"])))
    if cmds:
        await _script(cmds)


def _visit_reset(code: str, key: str, starts_at: datetime) -> list[tuple]:
    return [("""UPDATE sms_links SET starts_key = ?, until_at = ?, state = 'open', answer_at = NULL, shut_at = NULL
                WHERE code = ? AND kind = 'visit'""", (key, _iso(starts_at), code)),
            ("DELETE FROM visit_late WHERE appt_id = (SELECT appt_id FROM visit_codes WHERE code = ?)", (code,))]


async def visit_reset(code: str, key: str, starts_at: datetime) -> None:
    """Сервер уже знает новый час, а подтверждение до нас не дошло."""
    await _script(_visit_reset(code, key, starts_at))


async def visit_gone(codes: list[str]) -> None:
    """Сервер этих кодов не знает: закрывать нечего, визиту нужен новый."""
    now = _utcnow_iso()
    for code in codes:
        await _script([("UPDATE sms_links SET state = 'closed', shut_at = ? WHERE code = ? AND kind = 'visit'", (now, code)),
                       ("DELETE FROM visit_codes WHERE code = ?", (code,))])


async def visit_undo(codes: list[str]) -> None:
    """Код выдан ради телефона, который от визитов уже отказался: закрыть и больше не открывать."""
    for code in codes:
        await _script([("UPDATE sms_links SET state = 'closed' WHERE code = ? AND kind = 'visit'", (code,)),
                       ("DELETE FROM visit_codes WHERE code = ?", (code,))])


async def visit_get(code: str) -> dict | None:
    """Код визита с нынешним началом (`now_key`, пусто — визита больше нет) и минутами «Întârzie»."""
    rows = await _fetch(
        f"""SELECT l.*, v.nr, v.pressed_at, a.starts_at, COALESCE({_STARTS_SQL}, '') AS now_key,
                   COALESCE((SELECT minutes FROM visit_late t WHERE t.appt_id = l.appt_id AND t.starts_key = l.starts_key), 0) AS late
            FROM sms_links l JOIN visit_codes v ON v.code = l.code
                 LEFT JOIN appointments a ON a.id = l.appt_id AND a.patient_id = l.patient_id
            WHERE l.code = ?""", code)
    return rows[0] if rows else None


async def visit_shown(code: str) -> None:
    """QR этого визита показали у стойки."""
    await _execute("UPDATE visit_codes SET pressed_at = ? WHERE code = ?", _utcnow_iso(), code)


async def visit_pace(now: datetime, near: datetime, young: datetime) -> int:
    """Как часто спрашивать ответы: 0 — кодов визитов нет, 1 — все далёкие, 2 — визит до `near` или код новее `young`."""
    rows = await _fetch(
        f"""SELECT COUNT(*) AS n, COALESCE(SUM(l.until_at < ? OR l.created_at > ? OR COALESCE(v.pressed_at, '') > ?), 0) AS hot
            FROM visit_codes v CROSS JOIN sms_links l ON l.code = v.code
            WHERE l.state IN {_LIVE_SQL} AND l.until_at > ?""", _iso(near), _iso(young), _iso(young), _iso(now))
    return 0 if not rows[0]["n"] else 2 if rows[0]["hot"] else 1


# ---------- номер телефона пациента ----------


async def visit_phone_of(pid: int) -> str:
    """Номер телефона, который видит все будущие визиты пациента, или пусто."""
    return await _fetchval("SELECT nr FROM visit_phones WHERE patient_id = ? AND appt_id = 0", pid) or ""


def _visit_phone_cmd(pid: int, appt_id: int, nr: str) -> tuple:
    return (f"""INSERT INTO visit_phones(patient_id, appt_id, nr, at)
                SELECT ?, ?, ?, ? WHERE EXISTS(SELECT 1 FROM patients WHERE id = ? AND NOT {ERASED_SQL})
                ON CONFLICT(patient_id, appt_id) DO UPDATE SET nr = excluded.nr, at = excluded.at""",
            (pid, appt_id, nr, _utcnow_iso(), pid))


async def visit_phone_one(pid: int, appt_id: int, nr: str) -> None:
    """Этот телефон видит только этот визит."""
    await _script([_visit_phone_cmd(pid, appt_id, nr)])


async def visit_phone_all(pid: int, appt_id: int, nr: str) -> None:
    """Этот телефон видит все будущие визиты; сменил прежний — забирает и отданные другим."""
    await _script([
        ("""DELETE FROM visit_phones WHERE patient_id = ? AND appt_id <> 0 AND (appt_id = ? OR EXISTS(
              SELECT 1 FROM visit_phones f WHERE f.patient_id = ? AND f.appt_id = 0 AND f.nr <> ?))""", (pid, appt_id, pid, nr)),
        _visit_phone_cmd(pid, 0, nr)])


async def visit_nr_seen(code: str, nr: str) -> None:
    await _execute("UPDATE visit_codes SET nr = ? WHERE code = ?", nr, code)


async def visit_phone_gone(nrs: list[str]) -> None:
    """Пациент отказался от хранения: номера нет ни у фиш, ни у заявок; визиты и коды остаются."""
    for nr in nrs:
        await _script([("DELETE FROM visit_phones WHERE nr = ?", (nr,)), ("DELETE FROM cereri_phones WHERE nr = ?", (nr,)),
                       ("UPDATE visit_codes SET nr = '' WHERE nr = ?", (nr,))])


async def cerere_phone_add(id: str, nr: str) -> None:
    """Номер из заявки ждёт рядом с ней; нет заявки — нет и номера."""
    await _execute("INSERT OR IGNORE INTO cereri_phones(id, nr) SELECT ?, ? WHERE EXISTS(SELECT 1 FROM cereri WHERE id = ?)",
                   id, nr, id)


async def cerere_phone(id: str) -> dict | None:
    rows = await _fetch("SELECT nr, pid FROM cereri_phones WHERE id = ?", id)
    return rows[0] if rows else None


async def cerere_phone_bound(id: str, pid: int) -> None:
    await _execute("UPDATE cereri_phones SET pid = ? WHERE id = ?", pid, id)


async def visit_phone_release(pid: int, nr: str) -> None:
    """Заявку записали не тому пациенту: его визиты этому телефону больше не показывать."""
    rows = await _fetch("SELECT code FROM visit_codes WHERE patient_id = ? AND nr = ?", pid, nr)
    await _execute("DELETE FROM visit_phones WHERE patient_id = ? AND nr = ?", pid, nr)
    await visit_undo([r["code"] for r in rows])


async def cereri_phones_prune() -> None:
    """Заявка ушла по сроку — её номер вместе с ней."""
    await _execute("DELETE FROM cereri_phones WHERE id NOT IN (SELECT id FROM cereri)")


# ---------- «Întârzie» ----------


async def visit_late_set(appt_id: int, pid: int, key: str, minutes: int, at: datetime) -> None:
    """Пациент предупредил, что опоздает к началу `key`; 0 — передумал."""
    if not minutes:
        await _execute("DELETE FROM visit_late WHERE appt_id = ? AND starts_key = ?", appt_id, key)
        return
    await _execute(
        f"""INSERT INTO visit_late(appt_id, patient_id, starts_key, minutes, at)
            SELECT ?, ?, ?, ?, ? WHERE EXISTS(SELECT 1 FROM patients WHERE id = ? AND NOT {ERASED_SQL})
            ON CONFLICT(appt_id, starts_key) DO UPDATE SET minutes = excluded.minutes, at = excluded.at, shut_at = NULL""",
        appt_id, pid, key, int(minutes), _iso(at), pid)


async def visit_late_open(appt_ids: list[int]) -> dict:
    """{визит: {minutes, at}} — предупреждения о нынешнем часе, которых стойка не закрыла."""
    if not appt_ids:
        return {}
    rows = await _fetch(
        f"""SELECT t.appt_id, t.minutes, t.at FROM visit_late t JOIN appointments a ON a.id = t.appt_id
            WHERE t.appt_id IN ({','.join('?' * len(appt_ids))}) AND t.starts_key = {_STARTS_SQL}
              AND t.shut_at IS NULL AND a.status = 'confirmed'""", *appt_ids)
    return {r["appt_id"]: {"minutes": r["minutes"], "at": r["at"]} for r in rows}


async def visit_late_shut(appt_id: int, minutes: int) -> bool:
    """Крестик стойки на «Întârzie» с минутами, что были на экране; False — закрывать нечего или пациент уже назвал другие."""
    return await _execute("UPDATE visit_late SET shut_at = ? WHERE appt_id = ? AND minutes = ? AND shut_at IS NULL",
                          _utcnow_iso(), appt_id, minutes) > 0


# ---------- выгрузка и стирание ----------


async def visit_patient_rows(pid: int) -> dict:
    """Телефоны, коды и «Întârzie» пациента — его выгрузке; самого номера нет: по нему открывается список визитов."""
    return {
        "telefoane": await _fetch("SELECT appt_id, at FROM visit_phones WHERE patient_id = ? ORDER BY at", pid),
        "coduri": await _fetch("SELECT code, appt_id, way, nr <> '' AS pe_telefon FROM visit_codes WHERE patient_id = ? ORDER BY appt_id", pid),
        "intarzieri": await _fetch(
            "SELECT appt_id, starts_key, minutes, at, shut_at FROM visit_late WHERE patient_id = ? ORDER BY at", pid)}


async def visit_forget_sql(pid: int, cereri: list[str]) -> list[str]:
    """Стирание номеров пациента и его заявок `cereri` — готовыми операторами; номер, общий с другим пациентом, у сервера остаётся."""
    pid, ids = int(pid), [i for i in cereri if _NR.match(i)]
    mine = "id IN (" + ",".join(f"'{i}'" for i in ids) + ")" if ids else "0"
    rows = await _fetch(
        f"""SELECT DISTINCT nr FROM (SELECT nr FROM visit_phones WHERE patient_id = ? UNION SELECT nr FROM visit_codes WHERE patient_id = ?
                                     UNION SELECT nr FROM cereri_phones WHERE pid = ? OR {mine})
            WHERE nr <> '' AND nr NOT IN (SELECT nr FROM visit_phones WHERE patient_id <> ? UNION SELECT nr FROM visit_codes WHERE patient_id <> ?
                                          UNION SELECT nr FROM cereri_phones WHERE pid IS NOT ? AND NOT {mine})""",
        pid, pid, pid, pid, pid, pid)
    owed = _owed_sql(VISIT_DROP_META, [r["nr"] for r in rows if _NR.match(r["nr"])])
    return ([owed] if owed else []) + [f"DELETE FROM cereri_phones WHERE pid = {pid} OR {mine};"]


async def visit_forget(pid: int, cereri: list[str]) -> None:
    for sql in await visit_forget_sql(pid, cereri):
        await _execute(sql)
    for sql in ("DELETE FROM visit_codes WHERE patient_id = ?", "DELETE FROM visit_phones WHERE patient_id = ?",
                "DELETE FROM visit_late WHERE patient_id = ?"):
        await _execute(sql, pid)
