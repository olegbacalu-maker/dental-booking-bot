"""SMS-пакет: очередь напоминаний `sms_log` и выключатель SMS пациента."""
from __future__ import annotations

from datetime import datetime

from .conn import _execute, _fetch, _fetchval, _iso, _utcnow_iso
from .patients import ERASED_SQL, _patient_ids_by_digits, manual_key, patient_id_by_key
from .plink import _CANT_SQL


# «кому и когда» решает core/sms_loop.py; здесь только выборки и записи
SMS_QUEUED, SMS_SENT, SMS_DELIVERED = "queued", "sent", "delivered"
SMS_UNDELIVERED, SMS_FAILED, SMS_EXPIRED = "undelivered", "failed", "expired"
SMS_STATES = (SMS_QUEUED, SMS_SENT, SMS_DELIVERED, SMS_UNDELIVERED, SMS_FAILED, SMS_EXPIRED)
# недоставленная колокольчик не зажигает: пациент её не видел, стойке лучше позвонить
_SMS_REMINDED_SQL = "('sent','delivered')"


async def sms_candidates(now: datetime, horizon: datetime, moved_prefix: str) -> list:
    """Визиты `confirmed` в окне с телефоном, без отказа от SMS и без «Nu pot veni»; `moved_id` — на этот час встал по SMS."""
    return await _fetch(
        f"""SELECT a.id, a.starts_at, a.created_at, a.patient_id,
                  p.phone, p.lang, p.session_key,
                  w.id AS moved_id, w.settled_at, s.state AS moved_sms, s.created_at AS moved_sms_at
           FROM appointments a JOIN patients p ON p.id = a.patient_id
                LEFT JOIN slot_invites w ON w.id = (
                     SELECT MAX(i.id) FROM slot_invites i JOIN slot_offers o ON o.id = i.offer_id
                      WHERE i.appt_id = a.id AND i.state = 'won' AND i.wave > 0 AND o.slot_at = a.starts_at)
                LEFT JOIN sms_log s ON s.idem = ? || w.id
           WHERE a.status = 'confirmed' AND a.source <> 'note'
             AND COALESCE(a.sms_skip, 0) = 0
             AND a.starts_at > ? AND a.starts_at < ?
             AND p.phone IS NOT NULL AND p.phone <> ''
             AND COALESCE(p.archived, 0) = 0 AND COALESCE(p.sms_off, 0) = 0
             AND NOT {_CANT_SQL}
           ORDER BY a.starts_at, a.id""",
        moved_prefix, _iso(now), _iso(horizon))


async def sms_known_idems(now: datetime, horizon: datetime) -> set:
    """Ключи повтора, по которым строка уже есть, — для визитов окна."""
    rows = await _fetch(
        """SELECT s.idem FROM sms_log s JOIN appointments a ON a.id = s.appt_id
           WHERE a.starts_at > ? AND a.starts_at < ?""", _iso(now), _iso(horizon))
    return {r["idem"] for r in rows}


# пока SMS уходила, пациента могли обезличить: номер и текст вернулись бы после стирания
_NOT_ERASED = f"NOT EXISTS(SELECT 1 FROM patients WHERE id = ? AND {ERASED_SQL})"


async def sms_enqueue(appt_id: int, patient_id: int, kind: str, phone: str, text: str,
                      segments: int, idem: str, until_at: datetime) -> bool:
    """Поставить напоминание в очередь; повтор ключа — молча нет (второй проход цикла строку не удвоит)."""
    n = await _execute(
        f"""INSERT OR IGNORE INTO sms_log(appt_id, patient_id, kind, phone, text, segments,
                                       idem, state, until_at, created_at, state_at)
           SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE {_NOT_ERASED}""",
        appt_id, patient_id, kind, phone, text, segments, idem, SMS_QUEUED,
        _iso(until_at), _utcnow_iso(), _utcnow_iso(), patient_id)
    return n > 0


async def sms_queue(limit: int = 50, only: int | None = None) -> list:
    """Очередь на отправку (`only` — одна её строка) — с визитом и пациентом, какими они стали к моменту отправки, а не постановки."""
    return await _fetch(
        f"""SELECT s.*, a.status AS appt_status, a.starts_at AS visit_at, {_CANT_SQL} AS cant,
                  COALESCE(p.sms_off, 0) AS sms_off, COALESCE(p.archived, 0) AS archived
           FROM sms_log s JOIN appointments a ON a.id = s.appt_id
                JOIN patients p ON p.id = s.patient_id
           WHERE s.state = ? AND (? IS NULL OR s.id = ?) ORDER BY s.created_at, s.id LIMIT ?""",
        SMS_QUEUED, only, only, limit)


async def sms_set(sms_id: int, **cols) -> bool:
    """Обновить строку: состояние, id сервера, ошибка; `state_at` — при смене состояния. False — строки нет."""
    if "state" in cols:
        cols.setdefault("state_at", _utcnow_iso())
    sets = ", ".join(f"{k} = ?" for k in cols)
    return await _execute(f"UPDATE sms_log SET {sets} WHERE id = ?", *cols.values(), sms_id) > 0


async def sms_delete(sms_id: int) -> None:
    """Снять строку, которая ещё не уходила; летописи у неё не было."""
    await _execute("DELETE FROM sms_log WHERE id = ? AND state = ?", sms_id, SMS_QUEUED)


async def sms_drop_kind(kind: str) -> int:
    """Событие выключили в настройках — его очередь снимается целиком."""
    return await _execute("DELETE FROM sms_log WHERE kind = ? AND state = ?", kind, SMS_QUEUED)


async def sms_overdue(now: datetime) -> list:
    """Строки, чьё окно отправки прошло, а SMS не ушла; вызывающий переводит их в `expired` с летописью."""
    return await _fetch(
        """SELECT s.*, a.starts_at AS visit_at FROM sms_log s
           LEFT JOIN appointments a ON a.id = s.appt_id
           WHERE s.state = ? AND s.until_at <= ? ORDER BY s.id""",
        SMS_QUEUED, _iso(now))


async def sms_pending(since: datetime) -> list:
    """Принятые сервером, но без конечного состояния — кого опрашивать."""
    return await _fetch(
        """SELECT s.*, a.starts_at AS visit_at FROM sms_log s
           LEFT JOIN appointments a ON a.id = s.appt_id
           WHERE s.state = ? AND s.cloud_id IS NOT NULL AND s.created_at >= ?
           ORDER BY s.id""", SMS_SENT, _iso(since))


async def sms_rows(appt_id: int) -> list:
    """Строки SMS одного визита — карточке визита и проверкам."""
    return await _fetch(
        "SELECT * FROM sms_log WHERE appt_id = ? ORDER BY id", appt_id)


async def sms_by_idem(idem: str) -> dict | None:
    """Строка по ключу повтора — есть ли уже такая SMS (любое состояние)."""
    rows = await _fetch("SELECT * FROM sms_log WHERE idem = ?", idem)
    return rows[0] if rows else None


async def sms_log_sent(patient_id: int, kind: str, phone: str, text: str, segments: int,
                       idem: str, cloud_id: int | None) -> int | None:
    """SMS, ушедшая мимо очереди: строка сразу `sent`, без визита (колокольчик её не видит); повтор ключа и обезличенный — None."""
    now = _utcnow_iso()
    n = await _execute(
        f"""INSERT OR IGNORE INTO sms_log(appt_id, patient_id, kind, phone, text, segments,
                                       idem, cloud_id, state, until_at, created_at, state_at)
           SELECT NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE {_NOT_ERASED}""",
        patient_id, kind, phone, text, segments, idem, cloud_id, SMS_SENT, now, now, now, patient_id)
    if n <= 0:
        return None
    rows = await _fetch("SELECT id FROM sms_log WHERE idem = ?", idem)
    return int(rows[0]["id"]) if rows else None


async def sms_states_of(idems: list[str]) -> dict:
    """Состояние SMS по ключам повтора: {ключ: состояние}; ключа нет — SMS не было."""
    keys = [str(k) for k in idems]
    if not keys:
        return {}
    rows = await _fetch(f"SELECT idem, state FROM sms_log WHERE idem IN ({','.join('?' * len(keys))})", *keys)
    return {r["idem"]: r["state"] for r in rows}


async def sms_states_by_kind(kind: str, patient_id: int | None = None) -> list:
    """Ключ, состояние и момент состояния всех SMS вида — одной выборкой на картотеку."""
    if patient_id is None:
        return await _fetch("SELECT idem, state, state_at FROM sms_log WHERE kind = ?", kind)
    return await _fetch("SELECT idem, state, state_at FROM sms_log WHERE kind = ? AND patient_id = ?",
                        kind, patient_id)


async def sms_counts(day_start: datetime) -> dict:
    """Цифры экрана Setări › SMS: в очереди; с начала дня ушло, доставлено и не дошло до пациента."""
    row = await _fetch(
        """SELECT SUM(state = 'queued') AS queued,
                  SUM(state IN ('sent','delivered','undelivered') AND created_at >= ?) AS today,
                  SUM(state = 'delivered' AND created_at >= ?) AS delivered,
                  SUM(state IN ('failed','expired','undelivered') AND created_at >= ?) AS failed
           FROM sms_log""", _iso(day_start), _iso(day_start), _iso(day_start))
    r = row[0] if row else {}
    return {k: int(r.get(k) or 0) for k in ("queued", "today", "delivered", "failed")}


async def sms_visits_month(start: datetime, end: datetime) -> int:
    """Сколько визитов с телефоном пациента было в окне — основа прогноза расхода SMS в месяц."""
    v = await _fetchval(
        """SELECT COUNT(*) FROM appointments a JOIN patients p ON p.id = a.patient_id
           WHERE a.status <> 'cancelled' AND a.source <> 'note'
             AND a.starts_at >= ? AND a.starts_at < ?
             AND p.phone IS NOT NULL AND p.phone <> ''
             AND COALESCE(p.archived, 0) = 0 AND COALESCE(p.sms_off, 0) = 0""",
        _iso(start), _iso(end))
    return int(v or 0)


# одна строка летописи на оба места отметки отказа: фишу и галочку окна записи
SMS_OFF_EVENT = {True: "Remindere SMS oprite — la cererea pacientului",
                 False: "Remindere SMS pornite din nou"}


async def set_sms_off(pid: int, on: bool) -> bool:
    """Отказ от SMS в фише; ответ — изменилось ли значение (летопись пишет вызывающий, только на перемене)."""
    return await _execute(
        "UPDATE patients SET sms_off = ? WHERE id = ? AND COALESCE(sms_off, 0) <> ?",
        int(bool(on)), pid, int(bool(on))) > 0


async def manual_patient_sms_off(phone: str) -> bool | None:
    """`sms_off` пациента, в чью карточку ляжет ручная запись с этим номером; None — карточки ещё нет."""
    # выбор — тот же, что у admin_add: одно совпадение по цифрам или ключ manual; разойтись может только показ
    digits = "".join(ch for ch in phone if ch.isdigit())
    if not digits:
        return None
    ids = await _patient_ids_by_digits(digits)
    pid = ids[0] if len(ids) == 1 else await patient_id_by_key(manual_key(digits))
    if pid is None:
        return None
    return bool(await _fetchval(
        "SELECT COALESCE(sms_off, 0) FROM patients WHERE id = ?", pid))
