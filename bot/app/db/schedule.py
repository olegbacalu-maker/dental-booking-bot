"""Визиты и журнал: запись, заметки, день и дни, звонки, перенос, статус."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .. import db
from .conn import _execute, _fetch, _fetchval, _iso, _script, _utcnow_iso, log
from .events import _actor_now, log_clinic_event, log_event
from .slots import (
    _ACT_SQL, _book, _book_locked, _conflicts, _hold_refusal, _lane, _patient_busy,
    _patient_busy_at, _pick_room, _room_label, _slot_lock, ACTIVE_STATUSES,
    CONTROL_LANE, HOLD_REFUSALS, MAIN_NAME, _HOLD_LIVE, _plan_now,
)
from .patients import (
    ERASED_SQL, _patient_ids_by_digits, _upsert_patient, manual_key, patient_id_by_key, set_birth_year,
)
from .sms import _SMS_REMINDED_SQL
from .plans import PLAN_ACTIVE
from .plink import plink_no_at
from .waitlist import EARLIER_EVENT, invite_won_sql

# кто отменил визит (`appointments.cancel_by`); NULL — не сообщали: отмены старше колонки и без выбора
CANCEL_PATIENT, CANCEL_CLINIC = "pacient", "clinica"
CANCEL_BY = (CANCEL_PATIENT, CANCEL_CLINIC)
# поздняя отмена пациента — меньше суток между «клиника узнала» и началом визита
LATE_CANCEL = timedelta(hours=24)


async def backfill_ids(doc_map: dict, svc_map: dict) -> None:
    """doctor_id/service_id старым записям по нынешнему конфигу; трогает только NULL, идемпотентно."""
    for name, did in doc_map.items():
        try:
            await _execute(
                "UPDATE appointments SET doctor_id = ? WHERE doctor_id IS NULL AND doctor = ?",
                did, name,
            )
        except Exception as e:  # noqa: BLE001 — конфликт uq_doctor_slot_id на патологии
            log.warning("backfill doctor_id failed for %r: %r", name, e)
            await db._CONN.rollback()
    for label, sid_ in svc_map.items():
        try:
            await _execute(
                """UPDATE appointments SET service_id = ?
                   WHERE service_id IS NULL AND service = ? AND source != 'note'""",
                sid_, label,
            )
        except Exception as e:  # noqa: BLE001
            log.warning("backfill service_id failed for %r: %r", label, e)
            await db._CONN.rollback()


async def relink_doctor(old_name: str, doctor_id: str) -> int:
    """Сиротские строки (без doctor_id, старое имя) — к врачу: иначе их брони не видит проверка занятости."""
    try:
        return await _execute(
            "UPDATE appointments SET doctor_id = ? WHERE doctor_id IS NULL AND doctor = ?",
            doctor_id, old_name,
        )
    except Exception as e:  # noqa: BLE001 — конфликт uq_doctor_slot_id (двойник часа)
        log.warning("relink %r -> %s failed: %r", old_name, doctor_id, e)
        await db._CONN.rollback()
        return -1


async def seed(rows: list | None) -> None:
    """Демо-записи (из конфига клиники) — только в пустую БД."""
    if not rows:
        return
    n = await _fetchval("SELECT count(*) FROM appointments")
    if n:
        return
    for row in rows:
        # по именам: позиционная распаковка через границу модуля разъезжается молча
        await admin_add(**row)


async def create_appointment(
    session_key: str, name: str, phone: str, lang: str,
    service: str, doctor: str, starts_at: datetime,
    source: str = "manual", birth_year: int | None = None,
    doctor_id: str | None = None, service_id: str | None = None,
    duration_min: int = 60,
    rooms: dict | None = None, room: str | None = None, origin: str = "appt",
    hold: int | None = None, was: dict | None = None,
) -> int | str | None:
    """id записи; None — интервал занят у врача; 'dup' — у пациента своя запись на это время; HOLD_REFUSALS."""
    async with _slot_lock():
        # раньше фиши: отказ обещает, что ничего не сохранено
        if hold is not None and (code := await _hold_refusal(hold, was)):
            return code
        if await patient_id_by_key(session_key) is None:
            # нового не заводим, пока слот не подтверждён: иначе отказ оставил бы карточку-сироту;
            # существующему имя и телефон обновятся и при отказе — он сам их продиктовал
            if await _conflicts(doctor_id, doctor, starts_at, duration_min,
                                exclude_id=hold, rooms=rooms, room=room):
                return None
        pid = await _upsert_patient(session_key, name, phone, lang, birth_year,
                                    origin=origin)
        return await _book_locked(pid, service, doctor, starts_at, source,
                                  doctor_id, service_id, duration_min,
                                  rooms=rooms, room=room, hold=hold, was=was)


async def admin_add(
    name: str, phone: str, service: str, doctor: str, starts_at: datetime,
    birth_year: int | None = None, birth_date: str | None = None,
    doctor_id: str | None = None, service_id: str | None = None,
    duration_min: int = 60, duration_set: bool = False,
    rooms: dict | None = None, room: str | None = None, origin: str = "appt",
    hold: int | None = None, was: dict | None = None,
) -> int | str | None:
    """Ручная запись из журнала; пациент — по телефону; `duration_set` — длительность выбрана руками."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    # по номеру среди всех, не по ключу manual: у фиши из бота ключ tg:… — визит ушёл бы двойнику; одно совпадение —
    # визит по id (имя не переписываем), ноль — новый, несколько (семейный номер) — склейка по ключу
    ids = await _patient_ids_by_digits(digits)
    key = manual_key(digits)
    existing_name, has_bd = None, False
    if len(ids) == 1:
        pid = ids[0]
        rows_p = await _fetch(
            "SELECT name, birth_date FROM patients WHERE id = ?", pid)
        if rows_p:
            existing_name = rows_p[0]["name"]
            has_bd = bool(rows_p[0]["birth_date"])
        r = await _book(pid, service, doctor, starts_at, "manual",
                        doctor_id, service_id, duration_min,
                        rooms=rooms, room=room, hold=hold, was=was)
    else:
        r = await create_appointment(
            key, name, phone, "ro", service, doctor, starts_at,
            source="manual", birth_year=birth_year,
            doctor_id=doctor_id, service_id=service_id, duration_min=duration_min,
            rooms=rooms, room=room, origin=origin, hold=hold, was=was,
        )
        pid = await patient_id_by_key(key)
    if r in HOLD_REFUSALS or r == "pick_gone":
        return r
    # дату пишем и при отказе — пациент тот же; но не поверх чужой: на семейном номере визит ребёнка уходит
    # родителю, и его дату затёрла бы детская — принимает карточка без даты или с совпавшим именем
    same_person = (not name) or not existing_name or \
        existing_name.strip().lower() == name.strip().lower()
    if pid is not None:
        if birth_date and (same_person or not has_bd):
            await _execute(
                f"UPDATE patients SET birth_date = ?, birth_year = ? WHERE id = ? AND NOT {ERASED_SQL}",
                birth_date, birth_year, pid)
        elif birth_year and len(ids) == 1:
            await set_birth_year(pid, birth_year)
    if duration_set and isinstance(r, int):
        # признак — отдельной строкой после брони: общую вставку `_book_locked` зовут и другие пути
        await _execute("UPDATE appointments SET duration_set = 1 WHERE id = ?", r)
    return r


async def add_visit_for_patient(
    pid: int, service: str, doctor: str, starts_at: datetime,
    doctor_id: str | None = None, service_id: str | None = None,
    duration_min: int = 60, duration_set: bool = False,
    rooms: dict | None = None, room: str | None = None, hold: int | None = None, was: dict | None = None,
) -> int | str | None:
    """Запись по id пациента (`pick_gone` — фиша обезличена): склейка по телефону увела бы визит двойнику или соседу по семейному номеру."""
    r = await _book(pid, service, doctor, starts_at, "manual",
                    doctor_id, service_id, duration_min,
                    rooms=rooms, room=room, hold=hold, was=was)
    if duration_set and isinstance(r, int):
        await _execute("UPDATE appointments SET duration_set = 1 WHERE id = ?", r)
    return r


async def add_note(doctor: str, starts_at: datetime, text: str,
                   doctor_id: str | None = None) -> int | None:
    """Заметка/блокировка слота: без пациента, но занимает слот врача."""
    async with _slot_lock():
        # заметка тоже обязана уважать интервалы (иначе ложится поверх визита)
        if await _conflicts(doctor_id, doctor, starts_at, 60, note=True):
            return None
        return await _insert_note(doctor, starts_at, text, doctor_id)


async def _insert_note(doctor: str, starts_at: datetime, text: str,
                       doctor_id: str | None) -> int | None:
    try:
        cur = await db._CONN.execute(
            """INSERT INTO appointments(patient_id, service, doctor, starts_at,
                                        source, doctor_id, created_at)
               VALUES(NULL, ?, ?, ?, 'note', ?, ?)""",
            (text, doctor, _iso(starts_at), doctor_id, _utcnow_iso()),
        )
        await db._CONN.commit()
        note_id = cur.lastrowid
        await cur.close()
        return note_id
    except db._SQ.IntegrityError:
        await db._CONN.rollback()
        return None


async def add_hold(rez_id: str, uid: str, name: str, doc: str, start: datetime, minutes: int, tel: str = "") -> dict:
    """Бронь часа с телефона клиники: `{code, hold, offers}`; права, лицензию и потолок броней проверяет зовущий."""
    from .. import engine as eng
    from ..core.visits import hold_place
    start = start.astimezone(eng.TZ)
    if (known := await _hold_known(rez_id, uid, tel)) is not None:
        return known
    code, hold = "", None
    if eng.is_past(start):
        code = "past_hour"
    elif not eng.DOCTOR_META.get(doc, {}).get("active", doc in eng.DOCTORS):
        code = "no_doctor"
    elif not eng.dur_ok(minutes):
        code = "bad_dur"
    elif eng.place_refusal(doc, start, minutes):
        code = "closed"
    doctor = eng.DOCTORS.get(doc) or "—"
    if not code:
        async with _slot_lock():
            # та же посылка могла пройти, пока эта ждала замка
            if (known := await _hold_known(rez_id, uid, tel)) is not None:
                return known
            hold = await _insert_hold(rez_id, uid, name, doc, doctor, start, minutes, tel)
            code = "booked" if hold is not None else "busy"
    actor, place = f"{name} · telefon", hold_place(doctor, start, minutes)
    if code == "booked":
        await log_clinic_event("rezervare", f"Oră rezervată de pe telefon: {place}", actor)
    elif code in _HOLD_WHY:
        await log_clinic_event(
            "rezervare", f"Rezervare de pe telefon refuzată ({_HOLD_WHY[code]}): {place}", actor)
    offers = await eng.hold_starts(doc, start, minutes) if code == "busy" else []
    if code == "busy" and not offers:
        code = "busy_none"
    return {"code": code, "hold": hold, "offers": offers}


_HOLD_WHY = {"busy": "ora ocupată", "past_hour": "ora a trecut", "closed": "în afara programului",
             "no_doctor": "medicul nu primește"}


def _hold_code(r: dict) -> str:
    """Что стало с бронью — словом для телефона."""
    if r["source"] != "note":
        return "filled"
    if r["status"] == "confirmed":
        return "booked"
    return "freed" if r["cancel_by"] == CANCEL_CLINIC else "cancelled"


async def _hold_known(rez_id: str, uid: str, tel: str = "") -> dict | None:
    """Ответ по строке, которую эта посылка уже поставила; None — посылка новая."""
    rows = await _fetch(
        "SELECT id, source, status, cancel_by, rez_by, rez_tel FROM appointments WHERE rez_id = ?", rez_id)
    if not rows:
        return None
    r = rows[0]
    if (r["rez_by"], r["rez_tel"]) != (uid, tel):
        return {"code": "no_right", "hold": None, "offers": []}
    return {"code": _hold_code(r), "hold": r["id"], "offers": []}


def _hold_was(doc: str | None, start: datetime) -> str:
    return f"{doc} {_iso(start)}"


async def phone_holds(tel: str, since: datetime, now: datetime) -> list[dict]:
    """Брони одного телефона с `since`: {rez, code, doctor_id, starts_at, duration_min}; к словам ответа — `moved` и `past`."""
    out = []
    for r in await _fetch(
            """SELECT rez_id AS rez, doctor_id, starts_at, duration_min, status, source, cancel_by, rez_was
               FROM appointments WHERE rez_id IS NOT NULL AND rez_tel = ? AND starts_at >= ? ORDER BY starts_at, id""",
            tel, _iso(since)):
        code = _hold_code(r)
        if code == "booked":
            code = ("past" if r["starts_at"] <= now
                    else "moved" if r["rez_was"] != _hold_was(r["doctor_id"], r["starts_at"]) else code)
        out.append({k: r[k] for k in ("rez", "doctor_id", "starts_at", "duration_min")} | {"code": code})
    return out


async def _insert_hold(rez_id: str, uid: str, name: str, doc: str, doctor: str,
                       start: datetime, minutes: int, tel: str) -> int | None:
    """Строка брони под _slot_lock; None — час занят. Держит врача целиком, как заметка."""
    if await _conflicts(doc, doctor, start, minutes, note=True):
        return None
    try:
        cur = await db._CONN.execute(
            """INSERT INTO appointments(patient_id, service, doctor, starts_at, source, doctor_id,
                                        duration_min, created_at, rez_id, rez_by, rez_name, rez_tel, rez_was)
               VALUES(NULL, '', ?, ?, 'note', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (doctor, _iso(start), doc, minutes, _utcnow_iso(), rez_id, uid, name, tel, _hold_was(doc, start)))
        await db._CONN.commit()
        hold = cur.lastrowid
        await cur.close()
        return hold
    except db._SQ.IntegrityError:
        await db._CONN.rollback()
        return None


async def cancel_hold(rez_id: str, uid: str, name: str, tel: str = "") -> tuple[str, dict | None]:
    """Отмена брони с того же телефона: (код, снятая сейчас строка или None)."""
    from ..core.visits import hold_place
    async with _slot_lock():
        known = await _hold_known(rez_id, uid, tel)
        if known is None:
            return "cancelled", None
        if known["code"] != "booked":
            return {"filled": "cancel_filled", "freed": "cancelled"}.get(known["code"], known["code"]), None
        await _execute(
            f"UPDATE appointments SET status = 'cancelled', cancelled_at = ? WHERE id = ? AND {_HOLD_LIVE}",
            _utcnow_iso(), known["hold"])
        r = await db.hold_row(known["hold"])
    await log_clinic_event(
        "rezervare", "Rezervare anulată de pe telefon: "
        + hold_place(r["doctor"], r["starts_at"], r["duration_min"]), f"{name} · telefon")
    return "cancelled", r


async def busy_spans(doctors: dict[str, str], start: datetime, end: datetime) -> dict[str, list]:
    """Когда каждый из врачей занят, одной выборкой: {ключ: [(начало, минуты)]} — визиты, заметки, брони и Control."""
    out: dict[str, list] = {k: [] for k in doctors}
    by_name = {name: k for k, name in doctors.items()}
    for r in await _fetch(
            f"""SELECT doctor_id, doctor, starts_at, duration_min FROM appointments
               WHERE status IN {_ACT_SQL} AND starts_at >= ? AND starts_at < ?""", _iso(start), _iso(end)):
        key = by_name.get(r["doctor"]) if r["doctor_id"] is None else r["doctor_id"]
        if key in out:
            out[key].append((r["starts_at"], int(r["duration_min"] or 60)))
    return out


async def busy_lanes(doctor_key: str, doctor_name: str,
                     start: datetime, end: datetime,
                     rooms: tuple = (), whole: bool = False) -> list[list]:
    """Занятые интервалы врача списком на каждый кабинет: старт свободен, пока свободен хоть один; `whole` — врач целиком."""
    if whole:
        return [(await busy_spans({doctor_key: doctor_name}, start, end))[doctor_key]]
    rows = await _fetch(
        f"""SELECT starts_at, duration_min, room_id, source FROM appointments
           WHERE (doctor_id = ? OR (doctor_id IS NULL AND doctor = ?))
             AND status IN {_ACT_SQL}
             AND starts_at >= ? AND starts_at < ?""",
        doctor_key, doctor_name, _iso(start), _iso(end),
    )
    own = tuple(rooms or ())
    lanes: dict[str, list] = {rid: [] for rid in (own or ("",))}
    for r in rows:
        span = (r["starts_at"], int(r["duration_min"] or 60))
        if r["source"] == "note":
            for lane in lanes.values():
                lane.append(span)
        elif r["room_id"] != CONTROL_LANE:
            # дорожка Control свободное время врача не меняет: свободные старты
            # и «Primul loc liber» — по основным дорожкам
            lanes[_lane(r["room_id"], own)].append(span)
    return list(lanes.values())


async def doctor_future_count(doctor_key: str, doctor_name: str,
                              now: datetime) -> int:
    """Сколько живых записей у врача впереди — замок на архивацию; легаси-строки — по имени."""
    return await _fetchval(
        f"""SELECT COUNT(*) FROM appointments
           WHERE (doctor_id = ? OR (doctor_id IS NULL AND doctor = ?))
             AND status IN {_ACT_SQL} AND starts_at >= ?""",
        doctor_key, doctor_name, _iso(now),
    ) or 0


async def doctor_future_hold(doctor_key: str, now: datetime) -> bool:
    """Есть ли у врача впереди бронь без пациента — отказ архивации называет её, а не визиты."""
    return bool(await _fetchval(
        f"SELECT COUNT(*) FROM appointments WHERE doctor_id = ? AND starts_at >= ? AND {_HOLD_LIVE}",
        doctor_key, _iso(now)))


async def control_future_count(doctor_key: str, now: datetime) -> int:
    """Живые записи впереди в дорожке Control — замок на снятие галочки: без неё легли бы поверх основных."""
    return await _fetchval(
        f"""SELECT COUNT(*) FROM appointments
           WHERE doctor_id = ? AND room_id = ? AND source != 'note'
             AND status IN {_ACT_SQL} AND starts_at >= ?""",
        doctor_key, CONTROL_LANE, _iso(now),
    ) or 0


async def set_control_lane(doctor_id: str, on: bool, now: datetime, save) -> int | None:
    """Галочка Control врача: 0 — сохранено, N — столько будущих записей держат, None — файл не записан."""
    # под замком: запись в полосу, ждавшая замка, не ляжет после снятия галочки
    async with _slot_lock():
        if not on:
            n = await control_future_count(doctor_id, now)
            if n:
                return n
        return None if save() else 0


async def busy_with(doctor_id: str, starts_at: datetime, duration_min: int) -> list:
    """Кто занимает врача в основных дорожках на этот интервал (отказ с именем)."""
    from ..core.visits import HOLD_NAME, is_hold
    from .slots import _doctor_overlaps
    rows = [r for r in await _doctor_overlaps(doctor_id, "", starts_at, duration_min)
            if r["room_id"] != CONTROL_LANE]
    if not rows:
        return []
    names = {r["id"]: HOLD_NAME if is_hold(r) else r["name"] for r in await _fetch(
        f"""SELECT a.id, a.source, a.rez_id, COALESCE(p.name, a.service) AS name FROM appointments a
           LEFT JOIN patients p ON p.id = a.patient_id
           WHERE a.id IN ({",".join("?" * len(rows))})""", *[r["id"] for r in rows])}
    return [{**dict(r), "name": names.get(r["id"], "")} for r in rows]


async def hold_in_way(doctor_id: str, starts_at: datetime, duration_min: int,
                      exclude_id: int | None = None) -> dict | None:
    """Бронь врача, задевающая этот интервал, — отказ «занято» говорит о ней словами."""
    from ..core.visits import is_hold
    from .slots import _doctor_overlaps
    for r in await _doctor_overlaps(doctor_id, "", starts_at, duration_min, exclude_id):
        if r["source"] == "note" and (row := await db.hold_row(r["id"])) and is_hold(row):
            return row
    return None


async def appt_patient_id(appt_id: int) -> int | None:
    """Пациент записи — по её id (окно записи узнаёт, кому досталась запись)."""
    v = await _fetchval("SELECT patient_id FROM appointments WHERE id = ?", appt_id)
    return int(v) if v is not None else None


# ---------- журнал/поиск/статусы ----------

async def day_appointments(day_start: datetime, day_end: datetime) -> list:
    """Строки дня; `sms_sent` — SMS про нынешнее начало визита (ключ строится, как `sms_plan.idem`: менять оба)."""
    # тай-брейк `a.id` несущий: ничья (заметка и визит в одну минуту) достижима, а канва наследует порядок базы —
    # без него два опроса неизменного дня дали бы разное тело, и журнал мигал бы
    return await _fetch(
        """SELECT a.id, a.patient_id, a.service, a.doctor, a.doctor_id, a.service_id,
                  a.starts_at, a.duration_min, a.status, a.source,
                  a.reminded_day, a.comment, a.waiting_at, a.arrived_at, a.done_at,
                  a.cancel_by, a.cancelled_at,
                  a.room_id, a.room, a.earlier_at, a.earlier_by, a.earlier_gone,
                  a.rez_id, a.rez_name, a.created_at,
                  p.name, p.phone, p.birth_year,
                  (vr.id IS NOT NULL) AS has_rec, ac.result AS call_result,
                  ac.via AS call_via, ac.at AS call_at,
                  EXISTS(SELECT 1 FROM sms_log s WHERE s.appt_id = a.id
                         AND s.state IN """ + _SMS_REMINDED_SQL + """
                         AND s.idem = 'appt:' || a.id || ':' || s.kind || ':'
                                      || strftime('%Y-%m-%dT%H:%M:%SZ', a.starts_at)) AS sms_sent
           FROM appointments a LEFT JOIN patients p ON p.id = a.patient_id
                LEFT JOIN visit_records vr ON vr.appointment_id = a.id
                LEFT JOIN appt_calls ac ON ac.appointment_id = a.id
           WHERE a.starts_at >= ? AND a.starts_at < ?
           ORDER BY a.starts_at, a.doctor, a.id""",
        _iso(day_start), _iso(day_end),
    )


async def appointments_by_ids(ids: list[int]) -> list:
    """Визиты по номерам с именем пациента — лотку «De mutat»; порядок по номеру."""
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return await _fetch(
        f"""SELECT a.id, a.patient_id, a.service, a.service_id, a.doctor, a.doctor_id, a.starts_at,
                   a.duration_min, a.status, a.source, a.comment, a.room_id, p.name
              FROM appointments a LEFT JOIN patients p ON p.id = a.patient_id
             WHERE a.id IN ({marks})
             ORDER BY a.id""",
        *ids,
    )


async def past_by_status(start: datetime, end: datetime, statuses: tuple[str, ...]) -> list:
    """Визиты окна в перечисленных статусах — узкая выборка для списков стойки; порядок постоянный для канала."""
    marks = ",".join("?" * len(statuses))
    return await _fetch(
        f"""SELECT a.id, a.patient_id, a.doctor, a.doctor_id, a.starts_at, a.status,
                   p.name, p.phone, ac.result AS call_result, ac.via AS call_via
              FROM appointments a JOIN patients p ON p.id = a.patient_id
                   LEFT JOIN appt_calls ac ON ac.appointment_id = a.id
             WHERE a.starts_at >= ? AND a.starts_at < ? AND a.source <> 'note'
               AND a.status IN ({marks})
             ORDER BY a.starts_at, a.id""",
        _iso(start), _iso(end), *statuses,
    )


async def appointment_days(start: datetime, end: datetime) -> list:
    """Записи окна узкой выборкой — для точек мини-календаря; что считать живой записью, решает вызывающий."""
    return await _fetch(
        """SELECT starts_at, status, source, doctor_id, doctor FROM appointments
           WHERE starts_at >= ? AND starts_at < ?""",
        _iso(start), _iso(end),
    )


async def _misses(pids: list, start: datetime, before: datetime) -> tuple[dict, dict]:
    """Неявки и поздние отмены пациентов со стартом от `start` − 365 дней до `before`, свежие первыми: {pid: [строки]}."""
    lite = ",".join("?" for _ in pids)
    since, until = _iso(start - timedelta(days=365)), _iso(before)
    noshow: dict[int, list] = {}
    for r in await _fetch(
            f"""SELECT id, patient_id, starts_at FROM appointments
                WHERE patient_id IN ({lite}) AND status = 'noshow' AND starts_at >= ? AND starts_at < ?
                ORDER BY starts_at DESC, id DESC""", *pids, since, until):
        noshow.setdefault(r["patient_id"], []).append(r)
    # отмена клиникой и отмена без ответа «кто» пациенту счёт не портят
    late: dict[int, list] = {}
    for r in await _fetch(
            f"""SELECT id, patient_id, starts_at, cancelled_at FROM appointments
                WHERE patient_id IN ({lite}) AND status = 'cancelled' AND cancel_by = ?
                  AND cancelled_at IS NOT NULL AND starts_at >= ? AND starts_at < ?
                ORDER BY starts_at DESC, id DESC""", *pids, CANCEL_PATIENT, since, until):
        if r["starts_at"] - r["cancelled_at"] < LATE_CANCEL:
            late.setdefault(r["patient_id"], []).append(r)
    return noshow, late


async def patient_misses(pid: int, start: datetime, before: datetime) -> dict:
    """Неявки и поздние отмены одного пациента — окну записи: {"noshow": [...], "late": [...]}."""
    noshow, late = await _misses([pid], start, before)
    return {"noshow": noshow.get(pid, []), "late": late.get(pid, [])}


async def day_patient_facts(pids: list, start: datetime, before: datetime) -> dict:
    """Факты карточки визита дня одного врача — семь выборок на весь день, а не запрос на визит."""
    # визиты — только до `before` (конец дня экрана), записи — с `start` (его начала): ответ зависит от данных,
    # а не от часов
    if not pids:
        return {"visits": {}, "alerts": {}, "anam": {}, "plan": {}, "ahead": {}, "noshow": {}, "late": {}}
    lite = ",".join("?" for _ in pids)
    act = ",".join("?" for _ in PLAN_ACTIVE)
    visits: dict[int, list] = {}
    for r in await _fetch(
            f"""SELECT a.id, a.patient_id, a.starts_at, a.service, vr.tratament
                FROM appointments a LEFT JOIN visit_records vr ON vr.appointment_id = a.id
                WHERE a.patient_id IN ({lite}) AND a.starts_at < ?
                  AND a.status NOT IN ('cancelled', 'noshow')
                ORDER BY a.starts_at, a.id""", *pids, _iso(before)):
        visits.setdefault(r["patient_id"], []).append(r)
    alerts: dict[int, list] = {}
    for r in await _fetch(
            f"SELECT patient_id, kind, text FROM patient_alerts WHERE patient_id IN ({lite}) "
            "ORDER BY id", *pids):
        alerts.setdefault(r["patient_id"], []).append(r)
    # created_at/updated_at — дата опроса для «neagă afecțiunile» дня врача
    anam = {r["patient_id"]: r for r in await _fetch(
        f"""SELECT patient_id, flags, boli, medicamente, alergii, anestezie,
                   created_at, updated_at
            FROM anamneza WHERE patient_id IN ({lite})""", *pids)}
    plan: dict[int, list] = {}
    for r in await _fetch(
            f"""SELECT patient_id, tooth, procedure, status FROM plan_items
                WHERE patient_id IN ({lite}) AND status IN ({act}) ORDER BY id""",
            *pids, *PLAN_ACTIVE):
        plan.setdefault(r["patient_id"], []).append(r)
    ahead: dict[int, list] = {}
    for r in await _fetch(
            f"""SELECT id, patient_id, starts_at, service FROM appointments
                WHERE patient_id IN ({lite}) AND starts_at >= ?
                  AND status NOT IN ('cancelled', 'noshow')
                ORDER BY starts_at, id""", *pids, _iso(start)):
        ahead.setdefault(r["patient_id"], []).append(r)
    noshow, late = await _misses(pids, start, before)
    return {"visits": visits, "alerts": alerts, "anam": anam, "plan": plan, "ahead": ahead,
            "noshow": noshow, "late": late}


async def day_patient_forms(pids: list, cats: tuple) -> dict:
    """Что нужно правилу бланков (`core/forms.marks`) о пациентах дня — три выборки на весь день."""
    # как сейчас во вкладке «Documente», не на день экрана: меняет ответ подпись, а не часы; `id DESC` — как у фиши
    if not pids:
        return {"docs": {}, "plan": {}, "anam": {}}
    lite = ",".join("?" for _ in pids)
    docs: dict[int, list] = {}
    for r in await _fetch(
            f"""SELECT id, patient_id, category, uploaded_at FROM documents
                WHERE patient_id IN ({lite}) AND category IN ({",".join("?" for _ in cats)})
                ORDER BY id DESC""", *pids, *cats):
        docs.setdefault(r["patient_id"], []).append(r)
    plan: dict[int, list] = {}
    for r in await _fetch(
            f"""SELECT patient_id, status, created_at, edited_at FROM plan_items
                WHERE patient_id IN ({lite}) AND status IN ({",".join("?" for _ in PLAN_ACTIVE)}) ORDER BY id""",
            *pids, *PLAN_ACTIVE):
        plan.setdefault(r["patient_id"], []).append(r)
    # правилу нужно только «опросник есть»: ответы анкеты здесь не читаются
    anam = {r["patient_id"]: r for r in await _fetch(
        f"SELECT patient_id FROM anamneza WHERE patient_id IN ({lite})", *pids)}
    return {"docs": docs, "plan": plan, "anam": anam}


async def appt_calls(ids: list) -> dict:
    """Отметки звонка-подтверждения по визитам: {appointment_id: строка}."""
    if not ids:
        return {}
    lite = ",".join("?" for _ in ids)
    rows = await _fetch(
        f"SELECT appointment_id, result, actor, at, via FROM appt_calls WHERE appointment_id IN ({lite})",
        *ids)
    return {r["appointment_id"]: r for r in rows}


async def set_appt_call(aid: int, result: str, via: str = "", actor: str | None = None,
                        at: datetime | None = None) -> None:
    """Отметка звонка ok / noanswer / cant (только ссылкой пациента), пусто — снять; `via` 'sms' — ссылка."""
    if not result:
        await _execute("DELETE FROM appt_calls WHERE appointment_id = ?", aid)
        return
    when = at or datetime.now(timezone.utc)
    await _execute(
        """INSERT INTO appt_calls(appointment_id, result, actor, at, via) VALUES(?, ?, ?, ?, ?)
           ON CONFLICT(appointment_id) DO UPDATE SET result = excluded.result,
             actor = excluded.actor, at = excluded.at, via = excluded.via""",
        aid, result, actor if actor is not None else _actor_now(), _iso(when), via)


async def set_comment(appt_id: int, text: str, was: str | None = None) -> str:
    """Комментарий записи: '' — записан; stale — в базе уже не `was`, с которого правили; erased — пациент обезличен."""
    # условия — в самом UPDATE: комментарий пишут без замка, и между чтением и записью фишу могли бы обезличить
    n = await _execute(
        f"""UPDATE appointments SET comment = ? WHERE id = ? AND (? IS NULL OR COALESCE(comment, '') = ?)
             AND (patient_id IS NULL OR patient_id NOT IN (SELECT id FROM patients WHERE {ERASED_SQL}))""",
        text, appt_id, was, was)
    if n:
        return ""
    r = await _fetch(
        f"""SELECT EXISTS(SELECT 1 FROM patients p WHERE p.id = a.patient_id AND {ERASED_SQL}) AS erased
             FROM appointments a WHERE a.id = ?""", appt_id)
    # записи нет — прежняя тихая удача
    return "" if not r else "erased" if r[0]["erased"] else "stale"


# визит обезличенного пациента
_OF_ERASED = f"EXISTS(SELECT 1 FROM patients WHERE patients.id = appointments.patient_id AND {ERASED_SQL})"

# чем визит стал, пока его правили по старому экрану; вернули в «programată» — общее `stale`
_CHANGED = {"cancelled": "cancelled", "waiting": "came", "arrived": "came", "done": "closed", "noshow": "closed"}
# исход дня: визиту будущего дня его не ставят
DAY_STATUSES = ("waiting", "arrived", "done", "noshow")


def appt_changed(r, was: dict | None, to: str | None = None) -> str:
    """Чем визит уже не такой, каким его видели: '', moved, cancelled, came, closed, stale; `to` — статус, который ставят."""
    was = was or {}
    if was.get("status") and r["status"] != was["status"]:
        return _CHANGED.get(r["status"], "stale")
    # пришёл и закончил — правда при любом часе; отменяют и отмечают неявку именно тому часу и врачу
    if to is not None and to not in ("cancelled", "noshow"):
        return ""
    # экран знает минуту, а старт из файла или календаря бывает с секундами
    at, seen = r["starts_at"].replace(second=0, microsecond=0), was.get("starts_at")
    if seen is not None and at != seen.replace(second=0, microsecond=0) or (
            was.get("doctor_id") and r["doctor_id"] and r["doctor_id"] != was["doctor_id"]):
        return "moved"
    return ""


async def move_appointment(appt_id: int, doctor_id: str, doctor: str,
                           starts_at: datetime, when: str = "",
                           rooms: dict | None = None,
                           room: str | None = None, keep_sms_skip: bool = False,
                           minutes: int | None = None, was: dict | None = None,
                           won: dict | None = None) -> str:
    """Перенос; `was` — каким визит видели, `won` — место желающего: '' или conflict, dup, gone, closed, erased, same, код `appt_changed`."""
    from ..core.visits import hold_place, is_hold
    # `when` — новый старт строкой в часах клиники, для летописи: db пояса не знает
    async with _slot_lock():
        rows = await _fetch(
            f"""SELECT patient_id, duration_min, status, service, starts_at,
                      doctor, doctor_id, room_id, earlier_at, source, rez_id, {_OF_ERASED} AS erased
               FROM appointments WHERE id = ?""", appt_id)
        if not rows:
            return "gone"
        r = rows[0]
        if r["erased"]:
            return "erased"
        changed = appt_changed(r, was)
        if r["status"] not in ACTIVE_STATUSES:
            return changed if changed == "cancelled" else "closed"
        old = int(r["duration_min"] or 60)
        dur = minutes or old
        own = tuple((rooms or {}).get("own") or ())
        lane = _lane(r["room_id"], own)
        # уже стоит, где просят: второй раз не пишем ни строки, даже если видели его иначе; без выбора
        # кабинета перенос уводит из Control, и там это не «уже стоит»
        if (r["starts_at"] == starts_at and r["doctor_id"] == doctor_id and dur == old
                and (r["source"] == "note" or (lane == room if room else lane != CONTROL_LANE))):
            if changed and won:
                # визит уже на месте желающего: без отметки пациент о новом часе не узнал бы
                await _script(invite_won_sql(won, appt_id, r["patient_id"], was["starts_at"]))
            return "same"
        if changed:
            return changed
        stay = lane if r["doctor_id"] == doctor_id else None
        # из Control запись без явного выбора уходит в основную дорожку: перенос на
        # основную полосу (или окно без «Control») — это выбор основной
        if stay == CONTROL_LANE:
            stay = None
        # заметка держит врача целиком, кабинета у неё нет — и присланный не пишем
        note = r["source"] == "note"
        lane = await _pick_room(doctor_id, doctor, starts_at, dur, rooms, None if note else room,
                                prefer=stay, exclude_id=appt_id, note=note)
        if lane is None:
            return "conflict"
        if r["patient_id"] and await _patient_busy(
                r["patient_id"], doctor_id, doctor, starts_at, dur,
                exclude_id=appt_id):
            return "dup"
        # перенос времени гасит флаги напоминаний старых визитов: флаг значит «сказали про этот час»,
        # иначе журнал показал бы «Reminder trimis» про прежний час
        moved = r["starts_at"] != starts_at
        sets = {"doctor": doctor, "doctor_id": doctor_id, "starts_at": _iso(starts_at)}
        if moved:
            sets.update(reminded_day=0, reminded_2h=0)
        # перенесённый руками визит из файла дальше обычный — SMS по общим правилам; `keep_sms_skip` —
        # перенос вслед за Google Calendar: это не решение регистратуры о часе
        if (moved or r["doctor_id"] != doctor_id) and not keep_sms_skip:
            sets["sms_skip"] = 0
        # перенос раньше исполняет просьбу «Vrea mai devreme» любой дверью — галочка снимается сама
        gone = None
        if r["earlier_at"] is not None and starts_at < r["starts_at"]:
            gone = json.dumps({"from": _iso(r["starts_at"]), "by": _actor_now(),
                               "at": _utcnow_iso()}, ensure_ascii=False)
            sets.update(earlier_at=None, earlier_gone=gone)
        if dur != old:
            sets.update(duration_min=int(dur), duration_set=1)
        if note:
            sets.update(room_id=None, room="")
        elif rooms is not None:
            sets.update(room_id=lane or None, room=_room_label(rooms, lane))
        sql = [(f"UPDATE appointments SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", (*sets.values(), appt_id))]
        asked = (await appt_calls([appt_id])).get(appt_id) if moved else None
        if moved:
            # отметка звонка — ответ про прежний час; за новый его ещё не спрашивали
            sql.append(("DELETE FROM appt_calls WHERE appointment_id = ?", (appt_id,)))
        if won:
            # тем же шагом: рассылка между двумя увидела бы новый час без «места» и послала бы напоминание
            sql += invite_won_sql(won, appt_id, r["patient_id"], r["starts_at"])
        try:
            await _script(sql)
        except Exception as e:  # noqa: BLE001 — uq_doctor_slot/uq_patient_slot
            if "uq_" in str(e) or "unique" in str(e).lower():
                return "conflict"
            raise
        if r["patient_id"]:
            await log_event(r["patient_id"], "appt_move",
                            f"Vizită mutată: {when} · {doctor} — {r['service']}")
            if asked and asked["result"] == "ok" and not won:
                await log_event(r["patient_id"], "call", "Confirmarea nu mai e valabilă: vizita a fost mutată")
            if dur != old:
                await log_event(r["patient_id"], "appt_duration",
                                f"Durata schimbată: {old} › {dur} min — {r['service']}")
            if gone:
                await log_event(r["patient_id"], "earlier", EARLIER_EVENT["gone"])
        elif is_hold(r) and (moved or r["doctor_id"] != doctor_id):
            await log_clinic_event(
                "rezervare", f"Oră rezervată, mutată la clinică: {hold_place(r['doctor'], r['starts_at'], old)}"
                f" › {hold_place(doctor, starts_at, dur)}", _actor_now())
        return ""


async def set_appt_service(appt_id: int, service_id: str, service: str,
                           duration_min: int, rooms: dict | None = None) -> str:
    """Смена процедуры у стоящей записи; коды — как у переноса; длительность, заданную руками, не трогает."""
    # состояние — перечитанное под замком: вторая вкладка могла завершить визит или поставить соседа вплотную
    async with _slot_lock():
        rows = await _fetch(
            """SELECT patient_id, doctor, doctor_id, starts_at, duration_min,
                      duration_set, status, source, service, service_id, room_id
               FROM appointments WHERE id = ?""", appt_id)
        # у заметки стойки в `service` текст, а не процедура
        if not rows or rows[0]["source"] == "note":
            return "gone"
        r = rows[0]
        if r["status"] not in ACTIVE_STATUSES:
            return "closed"
        if r["service_id"] == service_id:
            return ""
        if r["duration_set"]:
            duration_min = int(r["duration_min"] or 60)
        # сосед — только когда визит длиннее: короче он лежит в своём интервале, и чужая старая ошибка
        # не дала бы даже сократить визит
        if duration_min > int(r["duration_min"] or 60) and await _conflicts(
                r["doctor_id"], r["doctor"], r["starts_at"], duration_min,
                exclude_id=appt_id, rooms=rooms, room=_own_room(r, rooms)):
            return "conflict"
        await _execute(
            """UPDATE appointments SET service = ?, service_id = ?, duration_min = ?
               WHERE id = ? AND source != 'note'""",
            service, service_id, duration_min, appt_id)
        if r["patient_id"]:
            await log_event(r["patient_id"], "appt_service",
                            f"Procedura schimbată: {r['service']} › {service}")
        return ""


async def set_appt_duration(appt_id: int, minutes: int,
                            rooms: dict | None = None) -> str:
    """Длительность стоящей записи руками (ставит `duration_set`); коды и порядок проверок — как у процедуры."""
    async with _slot_lock():
        rows = await _fetch(
            """SELECT patient_id, doctor, doctor_id, starts_at, duration_min,
                      status, source, service, room_id
               FROM appointments WHERE id = ?""", appt_id)
        if not rows or rows[0]["source"] == "note":
            return "gone"
        r = rows[0]
        if r["status"] not in ACTIVE_STATUSES:
            return "closed"
        was = int(r["duration_min"] or 60)
        if minutes == was:
            return ""
        if minutes > was and await _conflicts(
                r["doctor_id"], r["doctor"], r["starts_at"], minutes,
                exclude_id=appt_id, rooms=rooms, room=_own_room(r, rooms)):
            return "conflict"
        await _execute(
            """UPDATE appointments SET duration_min = ?, duration_set = 1
               WHERE id = ? AND source != 'note'""", minutes, appt_id)
        if r["patient_id"]:
            await log_event(r["patient_id"], "appt_duration",
                            f"Durata schimbată: {was} › {minutes} min — {r['service']}")
        return ""


async def set_status(appt_id: int, status: str,
                     rooms: dict | None = None, by: str | None = None, stamp: bool = False,
                     hold: bool = False, was: dict | None = None, day_end: datetime | None = None,
                     at: datetime | None = None) -> str:
    """'' — получилось; conflict — занят врач, dup — пациент, same — уже так, erased, future — не раньше `day_end`, код `appt_changed`; `at` — когда нажали."""
    from ..core.visits import hold_place, is_hold
    when = _iso(at) if at else _utcnow_iso()
    async with _slot_lock():
        rows = await _fetch(
            f"""SELECT patient_id, doctor, doctor_id, starts_at, duration_min,
                      status, room_id, source, rez_id, {_OF_ERASED} AS erased
               FROM appointments WHERE id = ?""", appt_id)
        r = rows[0] if rows else None
        if r and r["erased"]:
            # исход прошлого визита правят, но будущий обезличенному не возвращают, а «кто отменил» — о человеке
            if status in ACTIVE_STATUSES and r["starts_at"] > datetime.now(timezone.utc):
                return "erased"
            by = CANCEL_CLINIC if by else by
        if hold and r and r["source"] != "note":
            return "hold_taken"
        if r and r["status"] == status:
            return "same"
        if r and (changed := appt_changed(r, was, status)):
            return changed
        # под замком: визит могли перенести на завтра, пока его отмечали
        if r and day_end is not None and status in DAY_STATUSES and r["starts_at"] >= day_end:
            return "future"
        if r and status in ACTIVE_STATUSES and r["status"] not in ACTIVE_STATUSES:
            # возврат в активный статус = та же пара проверок, что при новой
            # брони: uq-индексы ловят лишь совпадающие старты
            dur = int(r["duration_min"] or 60)
            # свой кабинет за это время могли занять — тогда в первый свободный
            note = r["source"] == "note"
            lane = await _pick_room(r["doctor_id"], r["doctor"], r["starts_at"],
                                    dur, rooms, prefer=_own_room(r, rooms),
                                    exclude_id=appt_id, note=note)
            if lane is None:
                return "conflict"
            if r["patient_id"] and await _patient_busy(
                    r["patient_id"], r["doctor_id"], r["doctor"],
                    r["starts_at"], dur, exclude_id=appt_id):
                return "dup"
            if rooms is not None and not note and lane != (r["room_id"] or ""):
                await _execute(
                    "UPDATE appointments SET room_id = ?, room = ? WHERE id = ?",
                    lane or None, _room_label(rooms, lane), appt_id)
        try:
            # штампы «пришёл» и «в кабинете» — в самом визите (их разница — ожидание); возврат в confirmed
            # сбрасывает оба, иначе пара от исправленного клика попала бы в среднее
            if status == "waiting":
                await _execute(
                    "UPDATE appointments SET status = ?, waiting_at = ? WHERE id = ?",
                    status, when, appt_id,
                )
            elif status == "arrived":
                await _execute(
                    "UPDATE appointments SET status = ?, arrived_at = ? WHERE id = ?",
                    status, when, appt_id,
                )
            elif status == "confirmed":
                await _execute(
                    """UPDATE appointments SET status = ?, waiting_at = NULL, arrived_at = NULL,
                       done_at = NULL, cancel_by = NULL, cancelled_at = NULL
                       WHERE id = ?""",
                    status, appt_id,
                )
            elif status == "done" and stamp:
                await _execute(
                    "UPDATE appointments SET status = ?, done_at = ? WHERE id = ?",
                    status, when, appt_id,
                )
            elif status == "cancelled":
                # пациент, ответивший «nu vin» ссылкой, отменил тогда, а не когда стойка нажала «Anulează»
                known = await plink_no_at(appt_id) if by == CANCEL_PATIENT else None
                await _execute(
                    "UPDATE appointments SET status = ?, cancel_by = ?, cancelled_at = ? WHERE id = ?",
                    status, by, _iso(known) if known else when, appt_id,
                )
            else:
                await _execute(
                    "UPDATE appointments SET status = ? WHERE id = ?",
                    status, appt_id,
                )
            own = await _fetch(
                "SELECT patient_id, service FROM appointments WHERE id = ?", appt_id)
            if own and own[0]["patient_id"]:
                from ..core.labels import CANCEL_BY_LABEL
                from ..core.layout import STATUS_LABEL
                who = f" {CANCEL_BY_LABEL[by]}" if status == "cancelled" and by in CANCEL_BY_LABEL else ""
                await log_event(own[0]["patient_id"], "appt_status",
                                f"Vizită {STATUS_LABEL.get(status, status)}{who}: "
                                f"{own[0]['service']}")
            elif r and is_hold(r) and status == "cancelled" and r["status"] != status:
                await log_clinic_event(
                    "rezervare", "Oră rezervată, eliberată la clinică: "
                    + hold_place(r["doctor"], r["starts_at"], r["duration_min"]), _actor_now())
            return ""
        except Exception as e:  # noqa: BLE001 — uq_doctor_slot/uq_patient_slot
            if "uq_" in str(e) or "unique" in str(e).lower():
                await db._CONN.rollback()
                # под узкой страховкой (шаг 4 не доложен) сюда доходит и переход между активными статусами
                if r and r["patient_id"] and await _patient_busy_at(
                        r["patient_id"], r["starts_at"], exclude_id=appt_id):
                    return "dup"
                return "conflict"
            raise


def _own_room(r, rooms: dict | None) -> str | None:
    """Кабинет, где запись стоит сейчас; None — у врача кабинетов нет."""
    return _lane(r["room_id"], tuple((rooms or {}).get("own") or ())) or None


async def _rooms_plan(doctor_id: str, was: tuple, ids: tuple, now: datetime) -> dict:
    """Куда встанет каждая будущая запись убираемого кабинета и какие легли бы внахлёст; заметка не переезжает."""
    removed = [r for r in was if r not in ids]
    out: dict = {"moves": [], "clash": [], "by_room": {}}
    if not removed:
        return out
    rows = await _fetch(
        f"""SELECT a.id, a.starts_at, a.duration_min, a.room_id, a.source, p.name
           FROM appointments a LEFT JOIN patients p ON p.id = a.patient_id
           WHERE a.doctor_id = ? AND a.status IN {_ACT_SQL} AND a.starts_at >= ?""",
        doctor_id, _iso(now - timedelta(minutes=240)))

    def end(r):
        return r["starts_at"] + timedelta(minutes=int(r["duration_min"] or 60))

    rows = [r for r in rows if r["source"] != "note" and end(r) > now]
    lane = {r["id"]: _lane(r["room_id"], was) for r in rows}
    placed: dict[str, list] = {}
    for r in rows:
        if lane[r["id"]] not in removed:
            placed.setdefault(lane[r["id"]], []).append(r)
    # новый кабинет в списке — чаще всего переименованный убранный: туда первым
    order = [x for x in ids if x not in was] + [x for x in ids if x in was] or [""]
    for r in sorted((r for r in rows if lane[r["id"]] in removed), key=lambda x: x["starts_at"]):
        rid = lane[r["id"]]
        out["by_room"][rid] = out["by_room"].get(rid, 0) + 1
        target = next((x for x in order if not any(
            o["starts_at"] < end(r) and r["starts_at"] < end(o) for o in placed.get(x, []))), None)
        if target is None:
            out["clash"].append(r)
        else:
            placed.setdefault(target, []).append(r)
            out["moves"].append((r["id"], target))
    return out


async def change_doctor_rooms(doctor_id: str, was: tuple, ids: tuple, labels: dict,
                              now: datetime, save, undo) -> dict:
    """Новый список кабинетов врача одним шагом под замком брони; код ok / rooms_busy / save_err, рядом план."""
    async with _slot_lock():
        plan = await _rooms_plan(doctor_id, was, ids, now)
        if plan["clash"]:
            return {**plan, "code": "rooms_busy"}
        sql = []
        if ids and ids != was:
            keep = was[0] if was else ids[0]
            sql.append(("""UPDATE OR IGNORE appointments SET room_id = ?, room = ?
                            WHERE doctor_id = ? AND room_id IS NULL AND source != 'note'""",
                        (keep, labels.get(keep, ""), doctor_id)))
        for aid, target in plan["moves"]:
            sql.append(("UPDATE appointments SET room_id = ?, room = ? WHERE id = ?",
                        (target or None, labels.get(target, "") if target else "", aid)))
        if save():
            return {**plan, "code": "save_err"}
        if sql:
            try:
                await _script(sql)
            except Exception as e:  # noqa: BLE001 — сохранение отменяется целиком
                undo()
                log.warning("change_doctor_rooms(%s) failed: %r", doctor_id, e)
                return {**plan, "code": "save_err"}
        return {**plan, "code": "ok"}


async def set_appt_room(appt_id: int, room: str, rooms: dict | None) -> str:
    """Перевод стоящей записи в другой кабинет её врача; коды — как у длительности."""
    async with _slot_lock():
        rows = await _fetch(
            """SELECT patient_id, doctor, doctor_id, starts_at, duration_min,
                      status, source, service, room_id
               FROM appointments WHERE id = ?""", appt_id)
        if not rows or rows[0]["source"] == "note":
            return "gone"
        r = rows[0]
        if r["status"] not in ACTIVE_STATUSES:
            return "closed"
        own, ctl = _plan_now(rooms)
        was = _lane(r["room_id"], own)
        # у врача без кабинетов основная дорожка — «»: туда возвращают из Control
        ok = (room in own or (room == CONTROL_LANE and ctl)
              or (room == "" and not own and was == CONTROL_LANE))
        if not ok:
            return "bad_room"
        if was == room:
            return ""
        if await _conflicts(r["doctor_id"], r["doctor"], r["starts_at"],
                            int(r["duration_min"] or 60), exclude_id=appt_id,
                            rooms=rooms, room=room):
            return "conflict"
        await _execute(
            """UPDATE appointments SET room_id = ?, room = ?
               WHERE id = ? AND source != 'note'""",
            room or None, _room_label(rooms, room), appt_id)
        if r["patient_id"]:
            await log_event(
                r["patient_id"], "appt_room",
                f"Cabinet schimbat: {_room_label(rooms, was) or MAIN_NAME} › "
                f"{_room_label(rooms, room) or MAIN_NAME} — {r['service']}")
        return ""
