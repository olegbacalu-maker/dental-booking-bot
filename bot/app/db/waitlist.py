"""Список «Vrea mai devreme»: освободившиеся места и переносы на них.

Место (`slot_offers`) — время врача, которое освободила отмена или перенос визита, пока у
этого врача есть желающие прийти раньше; о пациентах в нём ничего. Приглашение
(`slot_invites`) — человек и место: кто, с какого начала на какое, кем перенесён, чем
кончилось. Из приглашений `won` строится список «Mutări».

Таблицы без шага схемы (`WAITLIST_DDL`, как `PLINK_DDL`): `CREATE TABLE IF NOT EXISTS` в
`schema.init`, повтор безвреден, откат на прежнюю версию их не замечает. Колонки SMS о месте
(волна, код ссылки, номер нажатия, почему SMS не идёт) — строками `SQLITE_EXTRA_COLS`:
таблицы создаются раньше, чем исполняется этот список.
Без `REFERENCES`: приглашение пациента убирает стирание по `patient_id`
(`_PATIENT_CHILD_TABLES`), место переживает стирание — счёт «место заполнено» остаётся.

Состояния перечислены: места `open` → `filled` (перенесли сюда желающего), `taken` (место
заняли иначе), `passed` (время прошло), `dropped` (стойка закрыла крестиком). Приглашение
рождается SMS о месте (`sent`), пациент отвечает ссылкой (`want` / `no`, сменить можно), исход
— `won` (перенесён на место) или `lost` (место ушло, запись изменилась, галочку сняли).
Перенос стойкой без SMS пишет сразу `won`. Место закрылось — живые приглашения проиграли тем
же шагом, а их коды получают итог («ocupat») или закрываются.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .. import db
from .conn import _execute, _fetch, _fetchval, _iso, _utcnow_iso
from .events import _actor_now

WAITLIST_DDL = """
CREATE TABLE IF NOT EXISTS slot_offers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doctor_id TEXT NOT NULL,
  doctor TEXT NOT NULL,
  room_id TEXT,
  slot_at TEXT NOT NULL,
  slot_min INTEGER NOT NULL,
  cause TEXT NOT NULL,
  appt_id INTEGER,
  parent_id INTEGER,
  depth INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL DEFAULT 'open',
  closed_by TEXT NOT NULL DEFAULT '',
  n_want INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  state_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_slot_offers_state ON slot_offers(state, slot_at);
CREATE TABLE IF NOT EXISTS slot_invites(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  offer_id INTEGER NOT NULL,
  appt_id INTEGER NOT NULL,
  patient_id INTEGER NOT NULL,
  starts_key TEXT NOT NULL,
  state TEXT NOT NULL,
  moved_how TEXT NOT NULL DEFAULT '',
  moved_by TEXT NOT NULL DEFAULT '',
  moved_from TEXT,
  settled_at TEXT,
  lost_why TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_slot_invites_offer ON slot_invites(offer_id);
CREATE INDEX IF NOT EXISTS ix_slot_invites_patient ON slot_invites(patient_id);
"""

OFFER_OPEN, OFFER_FILLED, OFFER_TAKEN, OFFER_PASSED, OFFER_DROPPED = (
    "open", "filled", "taken", "passed", "dropped")
OFFER_STATES = (OFFER_OPEN, OFFER_FILLED, OFFER_TAKEN, OFFER_PASSED, OFFER_DROPPED)
# откуда место: отмена, перенос, прежнее место перенесённого на место (цепочка)
OFFER_CAUSES = ("cancel", "move", "chain")
INVITE_SENT, INVITE_WANT, INVITE_NO, INVITE_WON, INVITE_LOST = "sent", "want", "no", "won", "lost"
INVITE_STATES = (INVITE_SENT, INVITE_WANT, INVITE_NO, INVITE_WON, INVITE_LOST)
# приглашение ещё может кончиться переносом
INVITE_LIVE = (INVITE_SENT, INVITE_WANT, INVITE_NO)
_INVITE_LIVE_SQL = "('sent','want','no')"
# почему проиграло: место ушло другому или занято, время прошло, запись изменилась, место
# закрыла стойка, галочку сняли (стойка или пациент «Nu mai doresc oferte»), нет права,
# перенос отказал
LOST_WHY = ("taken", "late", "gone", "closed", "off", "right", "refused")
_LOST_BY_CLOSE = {"filled": "taken", "taken": "taken", "passed": "late", "dropped": "closed"}
# почему SMS по месту не идёт: мало времени до места, не часы клиники, потолок дня, пакет
# кончился, сервер молчит, стоп-кран поставщика, цепочка длиннее настройки, обе волны ушли,
# никому из желающих SMS о месте не положена
OFFER_HOLDS = ("", "lead", "quiet", "cap", "balance", "offline", "stop", "chain", "done", "none", "refused")
# как перенесён: стойкой кнопкой «Mută»; `auto` оставлен режиму «программа переносит сама»
MOVED_DESK, MOVED_AUTO = "desk", "auto"
# летопись пациента: просьба «прийти раньше» — запись слов пациента, именем вошедшего
EARLIER_EVENT = {True: "Vrea mai devreme: da", False: "Vrea mai devreme: nu",
                 "gone": "Vrea mai devreme: nu — vizita a fost mutată mai devreme",
                 "sms": "Vrea mai devreme: nu — prin SMS"}
# сколько дней после дня места хранятся места и приглашения
WAITLIST_KEEP_DAYS = 90

_OFFER_COLS = ("id, doctor_id, doctor, room_id, slot_at, slot_min, cause, appt_id, parent_id, depth, "
               "state, closed_by, n_want, created_at, state_at, wave, wave_at, send_at, hold")
_INVITE_COLS = ("id, offer_id, appt_id, patient_id, starts_key, state, moved_how, moved_by, moved_from, "
                "settled_at, lost_why, created_at, wave, code, seq, pressed_at")


async def offer_add(doctor_id: str, doctor: str, room_id: str | None, slot_at: datetime,
                    minutes: int, cause: str, appt_id: int | None = None,
                    parent_id: int | None = None) -> int:
    """Новое открытое место; открытое место того же врача на то же начало не дублируется:
    отмена, «Redeschide» и снова отмена — одно место, а не два одинаковых."""
    same = await _fetchval(
        "SELECT id FROM slot_offers WHERE doctor_id = ? AND slot_at = ? AND state = ? ORDER BY id LIMIT 1",
        doctor_id, _iso(slot_at), OFFER_OPEN)
    if same is not None:
        return int(same)
    depth = 0
    if parent_id is not None:
        depth = int(await _fetchval("SELECT depth FROM slot_offers WHERE id = ?", parent_id) or 0) + 1
    now = _utcnow_iso()
    cur = await db._CONN.execute(
        """INSERT INTO slot_offers(doctor_id, doctor, room_id, slot_at, slot_min, cause, appt_id,
                                   parent_id, depth, state, created_at, state_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (doctor_id, doctor, room_id or None, _iso(slot_at), int(minutes), cause, appt_id,
         parent_id, depth, OFFER_OPEN, now, now))
    await db._CONN.commit()
    return int(cur.lastrowid)


async def offer_get(offer_id: int) -> dict | None:
    rows = await _fetch(f"SELECT {_OFFER_COLS} FROM slot_offers WHERE id = ?", offer_id)
    return rows[0] if rows else None


async def offers_open() -> list:
    """Открытые места по времени — порядок постоянный: тело живого канала неподвижно."""
    return await _fetch(
        f"SELECT {_OFFER_COLS} FROM slot_offers WHERE state = ? ORDER BY slot_at, id", OFFER_OPEN)


async def offer_close(offer_id: int, state: str, by: str = "", n_want: int = 0) -> bool:
    """Закрыть открытое место; False — оно уже не открыто (закрыл кто-то раньше). Живые
    приглашения проигрывают тем же шагом: место ушло — «ocupat» на странице пациента (итог
    кода), стойка закрыла — код закрыт, время прошло — код умирает своим сроком."""
    if state not in OFFER_STATES or state == OFFER_OPEN:
        raise ValueError(state)
    done = await _execute(
        """UPDATE slot_offers SET state = ?, closed_by = ?, n_want = ?, state_at = ?
           WHERE id = ? AND state = ?""",
        state, by, int(n_want), _utcnow_iso(), offer_id, OFFER_OPEN) > 0
    if done:
        why = _LOST_BY_CLOSE[state]
        codes = await _invites_lose(f"offer_id = {int(offer_id)}", why)
        if why == "taken":
            await db.plink_result(codes, db.LINK_TAKEN)
        elif why == "closed":
            await db.plink_mark_closed(codes)
    return done


async def offer_mark(offer_id: int, **fields) -> None:
    """Поля SMS у открытого места: `wave`, `wave_at`, `send_at`, `hold`."""
    sets, args = [], []
    for k, v in fields.items():
        if k not in ("wave", "wave_at", "send_at", "hold"):
            raise ValueError(k)
        if k == "hold" and v not in OFFER_HOLDS:
            raise ValueError(v)
        sets.append(f"{k} = ?")
        args.append(_iso(v) if isinstance(v, datetime) else v)
    if sets:
        await _execute(f"UPDATE slot_offers SET {', '.join(sets)} WHERE id = ? AND state = ?",
                       *args, offer_id, OFFER_OPEN)


async def _invites_lose(where: str, why: str) -> list[str]:
    """Живые приглашения под условием → `lost` с причиной; ответ — их коды ссылок."""
    if why not in LOST_WHY:
        raise ValueError(why)
    rows = await _fetch(f"SELECT id, code FROM slot_invites WHERE {where} AND state IN {_INVITE_LIVE_SQL}")
    if not rows:
        return []
    now = _utcnow_iso()
    for r in rows:
        await _execute(f"""UPDATE slot_invites SET state = ?, lost_why = ?, settled_at = ?
                           WHERE id = ? AND state IN {_INVITE_LIVE_SQL}""", INVITE_LOST, why, now, r["id"])
    return [r["code"] for r in rows if r["code"]]


async def invite_add(offer_id: int, appt_id: int, patient_id: int, starts_at: datetime,
                     state: str, *, moved_how: str = "", moved_by: str = "",
                     moved_from: datetime | None = None, lost_why: str = "",
                     wave: int = 0, code: str | None = None) -> int:
    """Строка «человек и место»: `sent` — SMS о месте ушла (волна, код ссылки), `won` /
    `lost` — исход сразу (перенос стойкой без SMS). `starts_key` — начало записи в момент
    приглашения, той же строкой, что ключ повтора SMS: перенесли запись иначе — приглашение
    мёртво."""
    if state not in (INVITE_SENT, INVITE_WON, INVITE_LOST):
        raise ValueError(state)
    now = _utcnow_iso()
    cur = await db._CONN.execute(
        """INSERT INTO slot_invites(offer_id, appt_id, patient_id, starts_key, state, moved_how,
                                    moved_by, moved_from, settled_at, lost_why, created_at, wave, code)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (offer_id, appt_id, patient_id,
         starts_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), state, moved_how,
         moved_by, _iso(moved_from) if moved_from else None,
         None if state == INVITE_SENT else now, lost_why, now, int(wave), code))
    await db._CONN.commit()
    return int(cur.lastrowid)


async def invite_get(invite_id: int) -> dict | None:
    rows = await _fetch(f"SELECT {_INVITE_COLS} FROM slot_invites WHERE id = ?", invite_id)
    return rows[0] if rows else None


async def invite_by_code(code: str) -> dict | None:
    rows = await _fetch(f"SELECT {_INVITE_COLS} FROM slot_invites WHERE code = ? ORDER BY id DESC LIMIT 1", code)
    return rows[0] if rows else None


async def invite_live(offer_id: int, appt_id: int) -> dict | None:
    """Живое приглашение записи на это место (SMS ушла) — его закроет перенос."""
    rows = await _fetch(
        f"""SELECT {_INVITE_COLS} FROM slot_invites
             WHERE offer_id = ? AND appt_id = ? AND state IN {_INVITE_LIVE_SQL} ORDER BY id DESC LIMIT 1""",
        offer_id, appt_id)
    return rows[0] if rows else None


async def invites_of(offer_id: int) -> list:
    """Приглашения места по порядку — кому ушла SMS, что ответил, чем кончилось."""
    return await _fetch(f"SELECT {_INVITE_COLS} FROM slot_invites WHERE offer_id = ? ORDER BY id", offer_id)


async def invites_of_offers(offer_ids: list[int]) -> list:
    """Приглашения нескольких мест одной выборкой — колонке «SMS» экрана мест."""
    ids = [int(x) for x in offer_ids]
    if not ids:
        return []
    return await _fetch(f"SELECT {_INVITE_COLS} FROM slot_invites WHERE offer_id IN ({','.join('?' * len(ids))}) "
                        "ORDER BY offer_id, id", *ids)


async def offers_on_hold(hold: str) -> int:
    """Открытых мест, у которых SMS о месте стоят по причине `hold` — строке стоп-крана экрана SMS."""
    if hold not in OFFER_HOLDS:
        raise ValueError(hold)
    return int(await _fetchval("SELECT COUNT(*) FROM slot_offers WHERE state = ? AND hold = ?",
                               OFFER_OPEN, hold) or 0)


async def offer_ack_stats(since: datetime) -> tuple[int, int, int]:
    """Числа окна «Am citit și accept» с момента `since`: сколько пациентов нажали «Vreau» (ждут
    стойку или перенесены после нажатия), скольких из них перенесла стойка и через сколько минут
    в среднем. Нажатие, после которого место ушло другому, не видно: приглашение хранит только
    последний ответ."""
    rows = await _fetch(
        """SELECT COUNT(*) AS n,
                  SUM(CASE WHEN state = ? AND moved_how = ? THEN 1 ELSE 0 END) AS m,
                  AVG(CASE WHEN state = ? AND moved_how = ?
                           THEN (julianday(settled_at) - julianday(pressed_at)) * 1440 END) AS x
             FROM slot_invites
            WHERE wave > 0 AND pressed_at IS NOT NULL AND pressed_at >= ? AND state IN (?, ?)""",
        INVITE_WON, MOVED_DESK, INVITE_WON, MOVED_DESK, _iso(since), INVITE_WANT, INVITE_WON)
    r = rows[0] if rows else {}
    return int(r.get("n") or 0), int(r.get("m") or 0), max(0, round(float(r.get("x") or 0)))


async def invite_answer(invite_id: int, state: str, seq: int, at: datetime) -> bool:
    """Ответ пациента ссылкой (`want` / `no`): только более новая перемена сервера и только у
    живого приглашения. True — состояние сменилось."""
    if state not in (INVITE_WANT, INVITE_NO):
        raise ValueError(state)
    return await _execute(
        f"""UPDATE slot_invites SET state = ?, seq = ?, pressed_at = ?
             WHERE id = ? AND seq < ? AND state IN {_INVITE_LIVE_SQL}""",
        state, int(seq), _iso(at), invite_id, int(seq)) > 0


async def invite_won(invite_id: int, how: str, by: str, moved_from: datetime) -> bool:
    """Живое приглашение → `won`: запись перенесена на место."""
    now = _utcnow_iso()
    return await _execute(
        f"""UPDATE slot_invites SET state = ?, moved_how = ?, moved_by = ?, moved_from = ?, settled_at = ?
             WHERE id = ? AND state IN {_INVITE_LIVE_SQL}""",
        INVITE_WON, how, by, _iso(moved_from), now, invite_id) > 0


async def invites_lose_appt(appt_id: int, why: str) -> list[str]:
    """Живые приглашения записи проиграли (галочку сняли, запись изменилась): коды закрыть."""
    return await _invites_lose(f"appt_id = {int(appt_id)}", why)


async def offer_sms_since(since: datetime) -> int:
    """SMS о месте с момента `since` — потолок клиники в день."""
    return int(await _fetchval(
        "SELECT COUNT(*) FROM slot_invites WHERE wave > 0 AND created_at >= ?", _iso(since)) or 0)


async def invites_moved_unsent(since: datetime, prefix: str) -> list:
    """Приглашения с SMS о месте (`wave > 0`), выигравшие место после `since`, которым SMS
    «mutată» ещё не ушла (ключ `<prefix><приглашение>` в `sms_log`): с нынешней записью,
    местом и номером пациента — отправителю решать, уходит ли она."""
    return await _fetch(
        """SELECT i.id, i.offer_id, i.appt_id, i.patient_id, a.starts_at, a.status, o.slot_at,
                  p.phone, p.lang, COALESCE(p.sms_off, 0) AS sms_off, COALESCE(p.archived, 0) AS archived
             FROM slot_invites i JOIN slot_offers o ON o.id = i.offer_id
             JOIN appointments a ON a.id = i.appt_id JOIN patients p ON p.id = i.patient_id
            WHERE i.state = 'won' AND i.wave > 0 AND i.settled_at >= ?
              AND NOT EXISTS (SELECT 1 FROM sms_log s WHERE s.idem = ? || i.id)
            ORDER BY i.settled_at, i.id""", _iso(since), prefix)


async def invited_since(patient_id: int, since: datetime) -> int:
    """SMS о месте пациенту с момента `since` — не больше одной в день."""
    return int(await _fetchval(
        "SELECT COUNT(*) FROM slot_invites WHERE patient_id = ? AND wave > 0 AND created_at >= ?",
        patient_id, _iso(since)) or 0)


async def invites_of_appt(appt_id: int) -> int:
    """Сколько раз этой записи предлагали место SMS-ом — потолок на запись."""
    return int(await _fetchval("SELECT COUNT(*) FROM slot_invites WHERE appt_id = ? AND wave > 0", appt_id) or 0)


async def invite_live_elsewhere(appt_id: int, offer_id: int) -> bool:
    """У записи уже есть живое предложение другого места — второе SMS не нужно."""
    return await _fetchval(
        f"""SELECT 1 FROM slot_invites i JOIN slot_offers o ON o.id = i.offer_id
             WHERE i.appt_id = ? AND i.offer_id <> ? AND i.state IN ('sent','want') AND o.state = 'open'
             LIMIT 1""", appt_id, offer_id) is not None


async def invites_won_since(since: datetime, prefix: str) -> list:
    """Переносы на места с момента `since` — строки «Mutări azi»: место, пациент, откуда, кто,
    волна SMS о месте и состояние SMS «mutată» (`sms_log` по ключу `<prefix><приглашение>`).
    Порядок — время переноса, затем номер: тело канала неподвижно при неизменных данных."""
    return await _fetch(
        """SELECT i.id, i.offer_id, i.appt_id, i.patient_id, i.moved_how, i.moved_by, i.moved_from,
                  i.settled_at, i.wave AS won_wave, o.doctor_id, o.doctor, o.slot_at, o.slot_min, p.name,
                  (SELECT s.state FROM sms_log s WHERE s.idem = ? || i.id) AS moved_sms
             FROM slot_invites i JOIN slot_offers o ON o.id = i.offer_id
                  LEFT JOIN patients p ON p.id = i.patient_id
            WHERE i.state = ? AND i.settled_at >= ?
            ORDER BY i.settled_at, i.id""", prefix, INVITE_WON, _iso(since))


async def offers_since(since: datetime, prefix: str) -> list:
    """Места с днём места не раньше `since` — экран «Locuri eliberate»: место и его исход,
    у заполненного — кто перенесён и откуда, волна и состояние SMS «mutată» (как
    `invites_won_since`). Свежие сверху."""
    return await _fetch(
        f"""SELECT o.{_OFFER_COLS.replace(', ', ', o.')},
                   i.id AS invite_id, i.patient_id, i.appt_id AS won_appt, i.moved_how, i.moved_by,
                   i.moved_from, i.settled_at, i.wave AS won_wave, p.name,
                   (SELECT s.state FROM sms_log s WHERE s.idem = ? || i.id) AS moved_sms
              FROM slot_offers o
                   LEFT JOIN slot_invites i ON i.offer_id = o.id AND i.state = ?
                   LEFT JOIN patients p ON p.id = i.patient_id
             WHERE o.slot_at >= ?
             ORDER BY o.slot_at DESC, o.id DESC""", prefix, INVITE_WON, _iso(since))


async def waitlist_prune(now: datetime) -> None:
    """Места и приглашения старше `WAITLIST_KEEP_DAYS` после дня места — прочь. Строка
    «Vizită mutată…» в летописи пациента остаётся навсегда: это его история, а не список."""
    cut = _iso(now - timedelta(days=WAITLIST_KEEP_DAYS))
    await _execute("DELETE FROM slot_invites WHERE offer_id IN "
                   "(SELECT id FROM slot_offers WHERE slot_at < ?)", cut)
    await _execute("DELETE FROM slot_offers WHERE slot_at < ?", cut)


async def waitlist_patient_rows(pid: int) -> list:
    """Приглашения пациента для выгрузки по 195-му: место, SMS о нём (волна, код ссылки), ответ
    пациента и когда нажал, исход, откуда перенесён и кем."""
    return await _fetch(
        """SELECT id, offer_id, appt_id, starts_key, state, moved_how, moved_by, moved_from,
                  settled_at, lost_why, created_at, wave, code, pressed_at,
                  (SELECT o.slot_at FROM slot_offers o WHERE o.id = offer_id) AS slot_at,
                  (SELECT o.doctor FROM slot_offers o WHERE o.id = offer_id) AS doctor
             FROM slot_invites WHERE patient_id = ? ORDER BY id""", pid)


async def waitlist_forget(pid: int) -> None:
    """Обезличивание: приглашения человека уходят, место остаётся остальным."""
    await _execute("DELETE FROM slot_invites WHERE patient_id = ?", pid)


async def earlier_set(appt_id: int, on: bool) -> bool:
    """Галочка «Vrea mai devreme» у записи; False — ничего не поменялось (повтор того же).
    Время постановки — очередь: кто раньше попросил, тот первый. Снятая руками — без слова
    «снялась сама» (`earlier_gone` чистится и при постановке). Снятие тем же шагом гасит
    живые предложения записи: ссылка из SMS иначе перенесла бы того, кто больше не просит."""
    if on:
        n = await _execute(
            """UPDATE appointments SET earlier_at = ?, earlier_by = ?, earlier_gone = ''
               WHERE id = ? AND earlier_at IS NULL""", _utcnow_iso(), _actor_now(), appt_id)
    else:
        n = await _execute(
            """UPDATE appointments SET earlier_at = NULL, earlier_gone = ''
               WHERE id = ? AND earlier_at IS NOT NULL""", appt_id)
        if n:
            await db.plink_mark_closed(await invites_lose_appt(appt_id, "off"))
    return n > 0


async def earlier_rows(doctor_id: str, after: datetime) -> list:
    """Желающие врача `doctor_id` с записью ПОЗЖЕ `after`: «programată» (перечислением), с
    пациентом, не заметка, галочка стоит. Очередь — кто раньше попросил, затем номер записи.
    `lab` — работа из лаборатории к записи не получена (то же условие, что `lab_waiting`)."""
    rows = await _fetch(
        """SELECT a.id, a.patient_id, a.doctor_id, a.doctor, a.starts_at, a.duration_min,
                  a.status, a.source, a.room_id, a.earlier_at, p.name, p.phone, p.lang,
                  COALESCE(p.sms_off, 0) AS sms_off, COALESCE(p.archived, 0) AS archived,
                  COALESCE(a.sms_skip, 0) AS sms_skip
             FROM appointments a JOIN patients p ON p.id = a.patient_id
            WHERE a.doctor_id = ? AND a.status = 'confirmed' AND a.source <> 'note'
              AND a.earlier_at IS NOT NULL AND a.starts_at > ?
            ORDER BY a.earlier_at, a.id""", doctor_id, _iso(after))
    waiting = await _lab_waiting_of([r["id"] for r in rows])
    return [{**r, "lab": r["id"] in waiting} for r in rows]


async def earlier_count(after: datetime, doctor_id: str | None = None) -> int:
    """Сколько записей с галочкой ещё впереди — раздел главной стоит, пока они есть."""
    sql = """SELECT COUNT(*) FROM appointments a
              WHERE a.status = 'confirmed' AND a.source <> 'note' AND a.patient_id IS NOT NULL
                AND a.earlier_at IS NOT NULL AND a.starts_at > ?"""
    if doctor_id is None:
        return int(await _fetchval(sql, _iso(after)) or 0)
    return int(await _fetchval(sql + " AND a.doctor_id = ?", _iso(after), doctor_id) or 0)


async def notice_places(since: datetime) -> list:
    """Повод колокольчика «освободилось место»: открытые места после `since` с желающими —
    `id` места, `at` (когда освободилось, UTC), `doctor_id`, `doctor`, `starts_at`, `minutes`, `n`.
    Правило «кому место подходит» зовёт engine (часы клиники, кабинеты врача) — поэтому оно в
    ядре, а сюда приходит отложенным импортом, как слово статуса у `set_status`."""
    from ..core import waitlist as cw
    return await cw.notice_rows(since)


async def notice_wants(since: datetime) -> list:
    """Повод колокольчика «пациент хочет место»: «Vreau» после `since`, которого ещё не
    перенесли, на открытом месте — `id` приглашения, `at` (нажатие, UTC), врач и начало места,
    имя пациента. Перенос (стойкой или сам) снимает строку: приглашение уже `won`."""
    return await _fetch(
        """SELECT i.id, i.pressed_at AS at, o.doctor_id, o.doctor, o.slot_at AS starts_at, o.slot_min, p.name
             FROM slot_invites i JOIN slot_offers o ON o.id = i.offer_id
                  LEFT JOIN patients p ON p.id = i.patient_id
            WHERE i.state = ? AND o.state = ? AND i.pressed_at > ?
            ORDER BY i.pressed_at DESC, i.id DESC""", INVITE_WANT, OFFER_OPEN, _iso(since))


async def earlier_waiting(after: datetime, limit: int, doctor_id: str | None = None) -> list:
    """Первые желающие клиники (или врача) — кто ждёт места, когда мест нет: имя и врач,
    в очереди «кто раньше попросил»."""
    sql = """SELECT a.id, a.patient_id, a.doctor, p.name FROM appointments a
               JOIN patients p ON p.id = a.patient_id
              WHERE a.status = 'confirmed' AND a.source <> 'note' AND a.earlier_at IS NOT NULL
                AND a.starts_at > ?"""
    args: tuple = (_iso(after),)
    if doctor_id is not None:
        sql += " AND a.doctor_id = ?"
        args += (doctor_id,)
    return await _fetch(sql + " ORDER BY a.earlier_at, a.id LIMIT ?", *args, int(limit))


async def earlier_between(patient_id: int, appt_id: int, after: datetime, before: datetime) -> bool:
    """Есть ли у пациента другой активный визит с началом в [`after`, `before`): место раньше
    него поменяло бы порядок лечения (второй визит встал бы перед первым)."""
    marks = ",".join("?" for _ in db.ACTIVE_STATUSES)
    return await _fetchval(
        f"""SELECT 1 FROM appointments
             WHERE patient_id = ? AND id <> ? AND status IN ({marks}) AND source <> 'note'
               AND starts_at >= ? AND starts_at < ? LIMIT 1""",
        patient_id, appt_id, *db.ACTIVE_STATUSES, _iso(after), _iso(before)) is not None


async def _lab_waiting_of(appt_ids: list[int]) -> set[int]:
    if not appt_ids:
        return set()
    ids = ",".join("?" for _ in appt_ids)
    marks = ",".join("?" for _ in db.LAB_OPEN)
    rows = await _fetch(
        f"""SELECT DISTINCT appointment_id FROM lab_orders
             WHERE appointment_id IN ({ids}) AND status IN ({marks}) AND received_on IS NULL""",
        *appt_ids, *db.LAB_OPEN)
    return {r["appointment_id"] for r in rows}


async def lab_waiting(appt_id: int) -> bool:
    """К записи привязан заказ в лабораторию, работа ещё не получена: звать пациента раньше
    рано — открытый статус перечислением, `received_on` пуст (отправка и переделка его чистят)."""
    return appt_id in await _lab_waiting_of([appt_id])


async def earlier_appt(appt_id: int) -> dict | None:
    """Запись с галочкой и её снятием — для правила переноса и окна визита."""
    rows = await _fetch(
        """SELECT a.id, a.patient_id, a.doctor_id, a.doctor, a.starts_at, a.duration_min,
                  a.status, a.source, a.room_id, a.earlier_at, a.earlier_by, a.earlier_gone
             FROM appointments a WHERE a.id = ?""", appt_id)
    return rows[0] if rows else None
