"""Фиша пациента: поиск по ключу и телефону, поля, предупреждения.

`_fold`/`_digits` — та же свёртка диакритики и те же «только цифры», что
регистрирует в SQLite `schema.init` для серверного списка."""
from __future__ import annotations

import secrets

from .. import db
from .conn import _execute, _fetch, _fetchval, _utcnow_iso
from .events import log_event


# обезличенная фиша (`anonymize_patient`): писать в неё нельзя ни одной дверью
ERASED_KEY = "anon:"
ERASED_SQL = f"session_key LIKE '{ERASED_KEY}%'"


def is_erased(p) -> bool:
    return str((p or {}).get("session_key") or "").startswith(ERASED_KEY)


async def patient_gone(pid: int) -> bool:
    p = await get_patient(pid)
    return p is None or is_erased(p)


async def kept_text(pid: int | None, text: str) -> str:
    """Свободный текст рядом с пациентом: у обезличенного не хранится — в нём вернулось бы имя."""
    return "" if text and pid is not None and is_erased(await get_patient(pid)) else text


async def patients_total() -> int:
    """Пуста ли картотека — вопрос лицензии; не `patients_count`: то имя у счётчика отфильтрованного списка."""
    n = await _fetchval("SELECT count(*) FROM patients")
    return int(n or 0)


# ---------- пациенты и записи ----------

def phone_key(phone) -> str:
    """Номер для сравнения: `+373…`, `00373…`, `069…` и без нуля — один и тот
    же `069123456`. Хранимое не переписывается."""
    d = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("373") and len(d) in (11, 12):
        d = d[3:].lstrip("0") if len(d) == 12 else d[3:]
    if len(d) == 8 and d[0] in "2567":
        return "0" + d
    return d


CREATED_EVENT = {
    "new": "Fișă creată",
    "appt": "Fișă creată la programarea din registru",
    "import": "Fișă creată prin import din fișier „{}”",
    "gcal": "Fișă creată la mutarea din Google Calendar",
}


async def _upsert_patient(session_key: str, name: str, phone: str,
                          lang: str, birth_year: int | None,
                          origin: str = "appt", origin_arg: str = "") -> int:
    existed = await _fetchval(
        "SELECT id FROM patients WHERE session_key = ?", session_key)
    # Пустой телефон — NULL, и нормализация именно ЗДЕСЬ, в единственной точке
    # записи: строка '' прошла бы фильтр phone IS NOT NULL и совпала бы по
    # цифрам с любым другим безтелефонным (см. _patient_ids_by_digits)
    phone = phone or None
    await db._CONN.execute(
        """INSERT INTO patients(session_key, name, phone, lang, birth_year, created_at)
           VALUES(?, ?, ?, ?, ?, ?)
           ON CONFLICT(session_key) DO UPDATE
             SET name = excluded.name, phone = excluded.phone, lang = excluded.lang,
                 birth_year = COALESCE(excluded.birth_year, patients.birth_year)""",
        (session_key, name, phone, lang, birth_year, _utcnow_iso()),
    )
    await db._CONN.commit()
    cur = await db._CONN.execute(
        "SELECT id FROM patients WHERE session_key = ?", (session_key,))
    row = await cur.fetchone()
    await cur.close()
    if existed is None and origin in CREATED_EVENT:
        await log_event(row[0], "created", CREATED_EVENT[origin].format(origin_arg))
    return row[0]


def manual_key(digits: str) -> str:
    """Ключ пациента с рецепции — единственное место сборки: с цифрами — по номеру, без — уникальный `manual:`."""
    digits = phone_key(digits)
    # пустые цифры дали бы один ключ всем безтелефонным: второй склеился бы с первым и переписал ему имя
    return f"manual:{digits}" if digits else f"manual:c{secrets.token_hex(5)}"


async def _patient_ids_by_digits(digits: str) -> list[int]:
    """Пациенты с тем же номером по цифрам, как бы ни были заведены; семья делит номер — решает вызывающий."""
    want = phone_key(digits)
    # одна строка с phone='' — и по пустым цифрам совпали бы все безтелефонные
    if not want:
        return []
    rows = await _fetch(
        "SELECT id, phone FROM patients WHERE phone IS NOT NULL")
    return [r["id"] for r in rows if phone_key(r["phone"]) == want]


async def patient_name_by_phone(phone: str) -> str | None:
    """Имя единственного пациента с этим номером (None — ноль или несколько): журнал называет чужую карточку."""
    digits = "".join(ch for ch in phone if ch.isdigit())
    if not digits:
        return None
    ids = await _patient_ids_by_digits(digits)
    if len(ids) != 1:
        return None
    rows = await _fetch("SELECT name FROM patients WHERE id = ?", ids[0])
    return rows[0]["name"] if rows else None



# ---------- выбор фиши в окне записи журнала ----------

async def pick_rows(ids: list[int]) -> list[dict]:
    """Строки подсказки окна записи — в порядке `ids`: имя, телефон, год рождения, номер дела и
    последний прошедший визит (как «Ultima vizită» списка). Обезличенных нет: выбрать их некому."""
    if not ids:
        return []
    marks = ", ".join("?" * len(ids))
    rows = await _fetch(
        f"""SELECT p.id, p.name, p.phone, p.birth_year, p.birth_date, p.file_no,
                   (SELECT MAX(a.starts_at) FROM appointments a
                     WHERE a.patient_id = p.id AND a.{db._PL_VISIT}
                       AND a.starts_at <= ?) AS last_at
              FROM patients p
             WHERE p.id IN ({marks}) AND NOT {ERASED_SQL}""",
        _utcnow_iso(), *ids)
    by_id = {r["id"]: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


async def patients_named(name: str, limit: int = 5) -> list[int]:
    """Фиши с ТЕМ ЖЕ именем, что набрано: без регистра, диакритики и порядка слов («Popescu Ion» =
    «Ion Popescu»). Подсказка двойника, когда номера нет или он другой; часть имени — не то же имя."""
    words = sorted(_fold(name).split())
    if not words:
        return []
    cond = " AND ".join("instr(dp_fold(name), ?) > 0" for _ in words)
    rows = await _fetch(
        f"SELECT id, name FROM patients WHERE NOT {ERASED_SQL} AND {cond} "
        "ORDER BY id", *words)
    return [r["id"] for r in rows if sorted(_fold(r["name"]).split()) == words][:limit]


async def recent_booked(limit: int = 60) -> list[dict]:
    """Последние записи журнала (новые первыми, по номеру записи — порядок не зависит от часов):
    пациент и врач. Кому из них видно — решает вызывающий по праву (`visits.mine`)."""
    return await _fetch(
        "SELECT id, patient_id, doctor_id, doctor FROM appointments "
        "WHERE patient_id IS NOT NULL AND source <> 'note' ORDER BY id DESC LIMIT ?", limit)

# ---------- список пациентов: поиск, фильтры, порядок и страница — в SQL ----------
# экран «Pacienți» и книга xlsx отбирают одной выборкой: агрегаты — подзапросы, WHERE/ORDER/LIMIT считает база


def _digits(s) -> str:
    """Только цифры — телефон «069-12 34» и «0691234» обязаны совпадать."""
    return "".join(ch for ch in (s or "") if ch.isdigit())


async def patient_id_by_key(session_key: str) -> int | None:
    """Есть ли уже пациент с таким ключом. Нужен до создания карточки вручную:
    `_upsert_patient` при совпадении ПЕРЕЗАПИСАЛ бы имя существующего, и
    «Ion Popescu» тихо стал бы «Ion P.» из-за общего семейного номера."""
    return await _fetchval(
        "SELECT id FROM patients WHERE session_key = ?", session_key)


async def create_patient(session_key: str, name: str, phone: str,
                         birth_year: int | None = None, *,
                         origin: str = "new", origin_arg: str = "") -> int:
    """Карточка без визита: регистратура завела пациента заранее (звонок,
    первичный приём без времени). Остальные поля дописывает update_patient."""
    return await _upsert_patient(session_key, name, phone, "ro", birth_year,
                                 origin, origin_arg)


async def set_archived(pid: int, on: bool) -> None:
    """Архивация пациента: скрывает из списков, историю не трогает."""
    await log_event(pid, "archive",
                    "Pacient arhivat" if on else "Pacient scos din arhivă")
    await _execute(
        "UPDATE patients SET archived = ? WHERE id = ?",
        int(on), pid,
    )


# Диакритика румынского: поиск «Balan» должен находить «Bălan» и наоборот.
_DIA = str.maketrans("ăâîșşțţĂÂÎȘŞȚŢ", "aaissttAAISSTT")


def _fold(s: str) -> str:
    return (s or "").translate(_DIA).lower()


# публичное имя для модулей: таблица диакритики обязана быть ОДНА на программу,
# иначе список пациентов и поиск разойдутся в том, что считать «Bălan»
fold = _fold


async def patient_appointments(patient_id: int, limit: int = 20) -> list:
    """Визиты пациента, свежие первыми. Предел по умолчанию — 20: столько
    хватает боковому предпросмотру списка. Фише нужен ВЕСЬ список (она зовёт с
    limit=1000): на ней стоит цифра «визитов всего», и с двадцаткой она врала
    бы у давнего пациента."""
    return await _fetch(
        """SELECT id, service, doctor, starts_at, status, source, comment, room, cancel_by, cancelled_at,
                  done_at
           FROM appointments WHERE patient_id = ?
           ORDER BY starts_at DESC LIMIT ?""",
        patient_id, limit,
    )


# ---------- карточка пациента ----------

PATIENT_FIELDS = ["name", "phone", "birth_date", "gender", "idnp", "email",
                  "address", "insurance", "primary_doctor", "file_no", "notes"]


async def get_patient(pid: int) -> dict | None:
    cols = ("id, session_key, name, phone, lang, birth_year, created_at, archived, sms_off, "
            "mkt_ok, mkt_at, mkt_src, "
            + ", ".join(PATIENT_FIELDS[2:]))
    rows = await _fetch(
        f"SELECT {cols} FROM patients WHERE id = ?", pid)
    return rows[0] if rows else None


async def update_patient(pid: int, data: dict, *, log: bool = True) -> bool:
    """Обновление профиля: только известные поля, явным списком колонок; False — фишу успели обезличить."""
    # `log=False` — у только что заведённой фиши: «actualizată» читалась бы как правка
    if log:
        await log_event(pid, "profile", "Fișa pacientului a fost actualizată")
    sets_lt =", ".join(f"{f} = ?" for f in PATIENT_FIELDS)
    vals = [data.get(f) for f in PATIENT_FIELDS]
    return await _execute(
        f"UPDATE patients SET {sets_lt} WHERE id = ? AND NOT {ERASED_SQL}",
        *vals, pid,
    ) > 0


def _doctor_now(doctor_id: str | None, name: str | None) -> str | None:
    """Имя врача из нынешнего профиля; врача там нет — снимок из записи (SQL-функция `dp_doctor`)."""
    # импорт отложенный: engine импортирует db
    from .. import engine as eng
    return eng.DOCTORS.get(doctor_id or "") or name


async def rename_primary_doctor(old: str, new: str) -> None:
    """Врача переименовали: медик курант хранится в фише именем и иначе остался бы прежним человеком."""
    await _execute("UPDATE patients SET primary_doctor = ? WHERE primary_doctor = ?", new, old)


async def set_primary_doctor(pid: int, name: str | None) -> None:
    """Медик курант одним полем — мимо `update_patient`: тот пишет все поля профиля; None — снять."""
    await log_event(pid, "profile", f"Medic curant: {name}" if name else "Medic curant scos")
    await _execute("UPDATE patients SET primary_doctor = ? WHERE id = ?", name, pid)


# согласие на маркетинг из листа 195: подпись на экране или отметка регистратуры по бумажному листу;
# строка летописи — одна на оба места
MKT_SOURCES = ("ecran", "manual")
MKT_EVENT = {
    (True, "ecran"): "Acord marketing: DA (foaia Legea 195 semnată pe ecran)",
    (False, "ecran"): "Acord marketing: NU (foaia Legea 195 semnată pe ecran)",
    (True, "manual"): "Acord marketing: DA (marcat manual, foaie pe hârtie)",
    (False, "manual"): "Acord marketing: NU (marcat manual, foaie pe hârtie)",
}


async def set_mkt(pid: int, ok: bool, src: str) -> bool:
    """Ответ о маркетинге (летопись — у маршрута): True — сменился сам ответ, не только дата; снять нельзя."""
    if src not in MKT_SOURCES or not isinstance(ok, bool):
        raise ValueError("mkt")
    changed = await _execute(
        "UPDATE patients SET mkt_ok = ?, mkt_src = ? WHERE id = ? "
        "AND (mkt_ok IS NULL OR mkt_ok <> ? OR COALESCE(mkt_src, '') <> ?)",
        int(ok), src, pid, int(ok), src) > 0
    await _execute("UPDATE patients SET mkt_at = ? WHERE id = ?", _utcnow_iso(), pid)
    return changed


async def set_birth_year(pid: int, year: int | None) -> None:
    """Синк года из birth_date: возраст в поиске/сетке считается по birth_year.
    None стирает год — так очищенная дата рождения забирает с собой и возраст."""
    await _execute(
        f"UPDATE patients SET birth_year = ? WHERE id = ? AND NOT {ERASED_SQL}",
        year, pid,
    )


async def patient_alerts(pid: int) -> list:
    return await _fetch(
        "SELECT id, kind, text FROM patient_alerts WHERE patient_id = ? ORDER BY id", pid)


async def add_alert(pid: int, kind: str, text: str) -> None:
    await log_event(pid, "alert_add", f"Atenționare adăugată: {text}")
    await _execute(
        "INSERT INTO patient_alerts(patient_id, kind, text, created_at) VALUES(?, ?, ?, ?)",
        pid, kind, text, _utcnow_iso(),
    )


async def delete_alert(alert_id: int, pid: int) -> bool:
    """Снять предупреждение; летопись — после DELETE и за реально снятую строку; False — у пациента такого нет."""
    rows = await _fetch(
        "SELECT text FROM patient_alerts WHERE id = ? AND patient_id = ?", alert_id, pid)
    if not rows:
        return False
    n = await _execute(
        "DELETE FROM patient_alerts WHERE id = ? AND patient_id = ?", alert_id, pid)
    if n != 1:
        return False
    text = await kept_text(pid, rows[0]["text"])
    await log_event(pid, "alert_del", "Atenționare ștearsă" + (f": {text}" if text else ""))
    return True
