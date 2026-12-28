"""Платежи пациента и выборки денег по дням."""
from __future__ import annotations

from datetime import datetime

from .conn import _execute, _fetch, _iso, _utcnow_iso
from .events import _actor_now, log_event


async def payments_day(start: datetime, end: datetime) -> list:
    """Платежи за окно с именем пациента — для печатного отчёта кассы; `at` в UTC, в `eng.TZ` — у вызывающего."""
    sql = ("SELECT pm.amount_mdl, pm.method, pm.at, pm.note, pm.taken_by, "
           "       pm.patient_id, p.name AS patient "
           "FROM payments pm LEFT JOIN patients p ON p.id = pm.patient_id "
           "WHERE pm.at >= {0} AND pm.at < {1} ORDER BY pm.at")
    return await _fetch(
        sql.format("?", "?"),
        _iso(start), _iso(end),
    )


# ---------- платежи ----------
# платёж — сумма на пациента, без привязки к процедуре: наличные так не делятся

PAY_METHODS = ("numerar", "card", "transfer")


async def payments(pid: int) -> list:
    return await _fetch(
        """SELECT id, amount_mdl, method, note, taken_by, at
           FROM payments WHERE patient_id = ? ORDER BY at DESC, id DESC""", pid)


async def add_payment(pid: int, amount: int, method: str, note: str) -> None:
    actor = _actor_now()
    await _execute(
        """INSERT INTO payments(patient_id, amount_mdl, method, note, taken_by, at)
           VALUES(?, ?, ?, ?, ?, ?)""",
        pid, amount, method, note, actor, _utcnow_iso(),
    )
    verb = "Plată" if amount > 0 else "Restituire"
    await log_event(pid, "pay", f"{verb} {abs(amount)} MDL ({method})"
                    + (f" — {note}" if note else ""))


async def get_payment(pay_id: int, pid: int) -> dict | None:
    rows = await _fetch(
        """SELECT id, amount_mdl, method, note FROM payments
           WHERE id = ? AND patient_id = ?""", pay_id, pid)
    return rows[0] if rows else None


async def delete_payment(pay_id: int, pid: int) -> bool:
    """Удаление платежа — исправление ошибки ввода, не бухгалтерская операция.
    Право на него только у директора (маршрут), а след остаётся в летописи —
    ПОСЛЕ DELETE и только за реально снятую строку (как у `delete_bridge`)."""
    p = await get_payment(pay_id, pid)
    if p is None:
        return False
    n = await _execute("DELETE FROM payments WHERE id = ? AND patient_id = ?",
                       pay_id, pid)
    if n != 1:
        return False
    await log_event(pid, "pay_del",
                    f"Plată ștearsă: {p['amount_mdl']} MDL ({p['method']})")
    return True


# тот же текст на своём соединении исполняет карточка телефона: второй запрос разошёлся бы с фишей молча
FINANCE_SQL = ("SELECT (SELECT COALESCE(SUM(price_mdl), 0) FROM plan_items WHERE patient_id = ?1 AND status = 'finalizat') AS charged, "
               "(SELECT COALESCE(SUM(amount_mdl), 0) FROM payments WHERE patient_id = ?1) AS paid")


async def patient_finance(pid: int) -> dict:
    """Начислено (завершённые позиции плана с ценой) и оплачено. Долг считает
    вызывающий: charged − paid; минус = аванс."""
    r = (await _fetch(FINANCE_SQL, pid))[0]
    return {"charged": int(r["charged"] or 0), "paid": int(r["paid"] or 0)}


async def payments_range(start: datetime, end: datetime) -> list:
    """Платежи за окно времени — для «Încasări» в статистике."""
    return await _fetch(
        """SELECT amount_mdl, method, at FROM payments
           WHERE at >= ? AND at < ?""",
        _iso(start), _iso(end),
    )
