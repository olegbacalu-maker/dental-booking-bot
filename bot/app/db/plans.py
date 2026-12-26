"""План лечения: позиции и их статусы."""
from __future__ import annotations

from .conn import _execute, _fetch, _fetchval, _utcnow_iso
from .events import log_event
from .patients import kept_text


# ---------- рабочие списки регистратуры на главной (schedule/desk) ----------

async def plan_open_summary() -> list:
    """Активный план по пациенту: сколько позиций, на какую сумму и с какого дня — список «Plan fără programare»."""
    sql = ("SELECT patient_id, COUNT(*) AS n, COALESCE(SUM(price_mdl), 0) AS total, "
           "MIN(created_at) AS created_at FROM plan_items "
           "WHERE status IN ('planificat', 'in_lucru') GROUP BY patient_id")
    return await _fetch(sql)


PLAN_ACTIVE = ("planificat", "in_lucru")
# закрытые: у них проставлен done_at и они не ждут работы
PLAN_CLOSED = ("finalizat", "refuzat")
# править позицию можно, только пока её не начали: с «Începe» она медзапись
PLAN_EDITABLE = ("planificat",)


async def plan_items(pid: int) -> list:
    # visit_doctor — врач визита, где позицию выполнили; запланированный остаётся в `doctor` (его вернёт
    # «Redeschide»); подзапрос, а не JOIN: doctor/status/id/created_at есть в обеих таблицах
    return await _fetch(
        """SELECT id, tooth, procedure, doctor, status, price_mdl, due_date,
                  service_id, doctor_id,
                  done_at, appointment_id, refuz_motiv, created_at, edited_at,
                  (SELECT a.doctor FROM appointments a
                    WHERE a.id = plan_items.appointment_id) AS visit_doctor
           FROM plan_items WHERE patient_id = ? ORDER BY id""", pid)


async def last_events(pid: int, kinds: tuple) -> dict:
    """Последнее событие каждого вида — статусы бланков фиши; лента режется 60 строками, давняя печать выпала бы."""
    if not kinds:
        return {}
    lite = ",".join("?" for _ in kinds)
    rows = await _fetch(
        f"""SELECT kind, MAX(at) AS at FROM activity
            WHERE patient_id = ? AND kind IN ({lite}) GROUP BY kind""",
        pid, *kinds)
    return {r["kind"]: r["at"] for r in rows}


async def plan_item_status(item_id: int, pid: int) -> str | None:
    """Текущий статус позиции — для проверки, что переход допустим. Стрелки
    статусов НАПРАВЛЕННЫЕ (см. _PLAN_EDGES в модуле пациентов), и охрана
    обязана смотреть на «откуда», а не только на «куда»."""
    return await _fetchval(
        "SELECT status FROM plan_items WHERE id = ? AND patient_id = ?",
        item_id, pid)


async def add_plan_item(pid: int, tooth: int | None, procedure: str,
                        doctor: str, price_mdl: int | None,
                        due_date: str = "", service_id: str | None = None,
                        doctor_id: str | None = None) -> None:
    await _execute(
        """INSERT INTO plan_items(patient_id, tooth, procedure, doctor, price_mdl,
                                  due_date, service_id, doctor_id, created_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        pid, tooth, procedure, doctor, price_mdl, due_date or None,
        service_id or None, doctor_id or None, _utcnow_iso(),
    )
    await log_event(pid, "plan_add",
                    f"Plan: + {procedure}" + (f" (dinte {tooth})" if tooth else ""),
                    tooth=tooth)


async def add_plan_items(pid: int, rows: list[dict], text: str,
                         tooth: int | None = None) -> int:
    """Набор позиций плана разом (шаблон): все строки или ни одной.

    Один оператор INSERT, а не цикл: у соединения одна очередь, и запись
    другого запроса, вставшая между двумя INSERT, закоммитила бы половину
    набора — откат после неё вернул бы только хвост. Порядок строк — порядок
    id, то есть порядок лечения в плане. Летопись — одной строкой на набор
    и после записи; `tooth` — зуб, которому она принадлежит, если он у набора
    один."""
    if not rows:
        return 0
    now = _utcnow_iso()
    args: list = []
    for r in rows:
        args += [pid, r["tooth"], r["procedure"], r["doctor"], r["price_mdl"],
                 r.get("service_id") or None, r.get("doctor_id") or None, now]
    n = await _execute(
        "INSERT INTO plan_items(patient_id, tooth, procedure, doctor, price_mdl, "
        "service_id, doctor_id, created_at) VALUES "
        + ", ".join("(?, ?, ?, ?, ?, ?, ?, ?)" for _ in rows), *args)
    await log_event(pid, "plan_add", text, tooth=tooth)
    return n


async def plan_item(item_id: int, pid: int) -> dict | None:
    """Позиция плана пациента как есть — правке нужно «что было»."""
    rows = await _fetch(
        """SELECT id, tooth, procedure, doctor, status, price_mdl, due_date,
                  service_id, doctor_id
           FROM plan_items WHERE id = ? AND patient_id = ?""", item_id, pid)
    return rows[0] if rows else None


# колонки, которые меняет правка позиции; статус, даты закрытия и привязка к
# визиту идут только через set_plan_status
_PLAN_EDIT_COLS = ("tooth", "procedure", "doctor", "price_mdl", "due_date",
                   "service_id", "doctor_id")


async def edit_plan_item(item_id: int, pid: int, changes: dict, text: str,
                         tooth: int | None = None) -> bool:
    """Правка позиции, пока её статус в PLAN_EDITABLE: условие стоит в самом
    UPDATE — между проверкой статуса и записью позицию могли начать с другого
    места. Летопись — после UPDATE и только за реально изменённую строку.
    False — позицию уже начали или её нет."""
    cols = [c for c in _PLAN_EDIT_COLS if c in changes]
    if not cols:
        return False
    sets = ", ".join(f"{c} = ?" for c in cols)
    open_ = ", ".join("?" for _ in PLAN_EDITABLE)
    n = await _execute(
        f"""UPDATE plan_items SET {sets}, edited_at = ?
             WHERE id = ? AND patient_id = ? AND status IN ({open_})""",
        *[changes[c] for c in cols], _utcnow_iso(), item_id, pid, *PLAN_EDITABLE)
    if n != 1:
        return False
    await log_event(pid, "plan_edit", text, tooth=tooth)
    return True


async def set_plan_status(item_id: int, pid: int, status: str,
                          appt_id: int | None = None, motiv: str = "") -> None:
    """Статус позиции; `appt_id` — визит, где её выполнили; `done_at` — дата закрытия, её получает и отказ."""
    rows = await _fetch("SELECT procedure, tooth FROM plan_items WHERE id = ? AND patient_id = ?",
                        item_id, pid)
    if rows:
        # причина отказа уходит в летопись ВМЕСТЕ с переходом: лента —
        # единственное место, где видно, кто и когда отказ оформил
        tail = f" ({motiv})" if status == "refuzat" and motiv else ""
        # статус позиции — СЛОВОМ (см. log_event): тем же словарём, каким его
        # называют бумажный бланк 043/e и выгрузка по 195-му
        from ..modules.patients.fisa043 import PLAN_RO
        await log_event(pid, "plan_status",
                        f"Plan: {rows[0]['procedure']} › "
                        f"{PLAN_RO.get(status, status)}{tail}",
                        tooth=rows[0]["tooth"])
    if status in PLAN_CLOSED:
        # к визиту привязывается только ВЫПОЛНЕННОЕ: отказ ни на каком приёме
        # не «сделан», и appointment_id у него обязан остаться пустым
        appt = appt_id if status == "finalizat" else None
        why = motiv if status == "refuzat" else ""
        await _execute(
            """UPDATE plan_items SET status = ?, done_at = ?,
                  appointment_id = ?, refuz_motiv = ?
                WHERE id = ? AND patient_id = ?""",
            status, _utcnow_iso(), appt, why, item_id, pid,
        )
    else:
        await _execute(
            """UPDATE plan_items SET status = ?, done_at = NULL,
                  appointment_id = NULL, refuz_motiv = ''
                WHERE id = ? AND patient_id = ?""",
            status, item_id, pid,
        )


async def delete_plan_item(item_id: int, pid: int) -> bool:
    """Летопись — ПОСЛЕ DELETE и только за реально снятую строку (как у
    `delete_bridge`). False — позиции у пациента нет."""
    rows = await _fetch("SELECT procedure, tooth FROM plan_items WHERE id = ? AND patient_id = ?",
                        item_id, pid)
    if not rows:
        return False
    n = await _execute(
        "DELETE FROM plan_items WHERE id = ? AND patient_id = ?", item_id, pid)
    if n != 1:
        return False
    await log_event(pid, "plan_del", f"Plan: - {await kept_text(pid, rows[0]['procedure'])}",
                    tooth=rows[0]["tooth"])
    return True
