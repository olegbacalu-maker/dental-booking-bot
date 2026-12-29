"""Закон 195: что можно стереть, полное удаление и обезличивание."""
from __future__ import annotations

import os

from .. import db
from .cereri import _cereri_forget_sql, cereri_forget, cereri_of
from .conn import _execute, _fetch, _fetchval, _utcnow_iso, log
from .gcal import _gcal_erase_sql, gcal_erase, gcal_ids_with_phone, gcal_menu_refresh
from .patients import ERASED_KEY
from .pimport import _touched_sql, import_untouched
from .plink import _plink_forget_sql, plink_codes_of, plink_forget, visit_forget, visit_forget_sql
from .porunci import _porunci_forget_sql, porunci_ale, porunci_forget
from .schedule import CANCEL_CLINIC
from .slots import _ACT_SQL, _slot_lock
from .waitlist import waitlist_forget


# лечение и касса: строка пациента в любой из них держит фишу от физического стирания. Опросник, прикус и осмотр —
# медзаписи; заказ в лабораторию, и отменённый, — назначение; расход склада без пациента переписал бы остаток
_TREATED = ("payments", "teeth", "plan_items", "documents", "visit_records", "anamneza", "bridges", "perio_exams", "ocluzie",
            "lab_orders", "stock_moves")


def _treated_sql(pid: int) -> str:
    """Вопрос «есть ли что хранить» текстом: его задаёт и транзакция удаления."""
    pid, now = int(pid), _utcnow_iso()
    rows = " OR ".join(f"EXISTS (SELECT 1 FROM {t} WHERE patient_id = {pid})" for t in _TREATED)
    # подтверждённый в прошлом не отменён и не «не пришёл» — приём, скорее всего, состоялся
    return f"""SELECT {rows} OR EXISTS (SELECT 1 FROM appointments WHERE patient_id = {pid}
               AND (status IN ('done','arrived','waiting') OR (status = 'confirmed' AND starts_at < '{now}')))"""


async def erasure_kind(pid: int) -> str:
    """'delete' — стереть физически, 'anon' — только обезличить: лечение и платежи задним числом не вычёркиваются."""
    return "anon" if await _fetchval(_treated_sql(pid)) else "delete"


# в порядке удаления: дети раньше родителя (дневники приёмов — раньше визитов: FK на appointments);
# состав — как у export.py: обе стороны отвечают «где в базе лежит этот человек»
_PATIENT_CHILD_TABLES = ("payments", "activity", "patient_alerts", "teeth",
                         "teeth_history", "plan_items", "documents", "anamneza",
                         "ocluzie", "bridges", "bridges_removed", "recall_marks",
                         "perio_exams", "lab_orders", "stock_moves", "visit_records", "sms_log", "sms_links",
                         "visit_codes", "visit_phones", "visit_late", "slot_invites", "appointments")

# внуки висят на записи пациента, не на нём; удаляются первыми. На каскад FK не полагаемся:
# PRAGMA foreign_keys — свойство соединения, на чужом строки пережили бы стирание молча
_PATIENT_GRAND_CHILDREN = (("perio_teeth", "exam_id", "perio_exams"),
                           ("appt_calls", "appointment_id", "appointments"),
                           ("lab_order_items", "order_id", "lab_orders"),
                           ("lab_events", "order_id", "lab_orders"),
                           ("stock_plan_marks", "plan_item_id", "plan_items"))


async def _patient_phone(pid: int) -> str:
    return await _fetchval("SELECT phone FROM patients WHERE id = ?", pid) or ""


async def erase_patient(pid: int) -> str:
    """Право на стирание: 'delete' или 'anon' — что сделано; файлы удалённой фиши — вызывающий, после ответа."""
    # вид читается под замком стирания: визит, состоявшийся после вопроса, уже лечение
    async with _slot_lock():
        if await erasure_kind(pid) == "delete" and await _delete(pid, _treated_sql(pid)):
            return "delete"
        await _anonymize(pid)
    return "anon"


async def delete_untouched(pid: int) -> bool:
    """Снять фишу, которую завела отменяемая пачка; False — с ней уже работали, она остаётся как есть."""
    async with _slot_lock():
        if await erasure_kind(pid) != "delete" or not await import_untouched(pid):
            return False
        return await _delete(pid, _treated_sql(pid), _touched_sql(pid))


async def delete_patient_fully(pid: int) -> None:
    """Физическое удаление без вопроса о виде; двери программы — `erase_patient` и `delete_untouched`."""
    async with _slot_lock():
        await _delete(pid)


async def _delete(pid: int, *stop: str) -> bool:
    """Пациент и всё, что на него ссылается, одной транзакцией; False — вопрос из `stop` ответил «да», ничего не стёрто."""
    pid = int(pid)
    # События календаря — раньше записей (перенесённое ссылается на запись);
    # номер читается до скрипта, пока он ещё в фише.
    loose = await gcal_ids_with_phone(await _patient_phone(pid))
    # коды — на закрытие тем же скриптом: страница пациента не должна пережить стирание
    forget = _plink_forget_sql(await plink_codes_of(pid))
    asked = await cereri_of(pid)
    cereri = _cereri_forget_sql(asked) + _porunci_forget_sql(await porunci_ale(pid))
    phones = await visit_forget_sql(pid, [r["id"] for r in asked])
    gcal = [_gcal_erase_sql("appt_id IN (SELECT id FROM appointments "
                            f"WHERE patient_id = {pid})")]
    if loose:
        gcal.append(_gcal_erase_sql("id IN (" + ",".join(str(i) for i in loose) + ")"))
    script = (gcal + ([forget] if forget else []) + phones + cereri
              + [f"DELETE FROM {t} WHERE {key} IN (SELECT id FROM {parent} WHERE patient_id = {pid})"
                 for t, key, parent in _PATIENT_GRAND_CHILDREN]
              + [f"DELETE FROM {t} WHERE patient_id = {pid}" for t in _PATIENT_CHILD_TABLES]
              + [f"DELETE FROM patients WHERE id = {pid}"])
    con = db._CONN
    if con.own_tx:
        raise RuntimeError("erasure inside an order")       # подтвердило бы её транзакцию
    raw = con._conn

    def run() -> bool:
        if raw.in_transaction:
            raw.commit()
        raw.execute("BEGIN IMMEDIATE")
        try:
            # платёж, план и запись приёма замка часов не берут: последний вопрос — в самой транзакции
            if any(raw.execute(q).fetchall()[0][0] for q in stop):
                raw.execute("ROLLBACK")
                return False
            for sql in script:
                raw.execute(sql)
            raw.execute("COMMIT")
        except Exception:
            if raw.in_transaction:
                raw.execute("ROLLBACK")
            raise
        return True

    if not await con._execute(run):
        return False
    await gcal_menu_refresh()
    log.warning("patient %s deleted (erasure request, no medical records)", pid)
    return True


async def anonymize_patient(pid: int) -> None:
    """Обезличивание: стереть, КТО это, оставив, ЧТО лечили; дневник приёма — та запись, ради которой фиша хранится."""
    # под замком: запись, начатая до стирания, легла бы после отмены его будущих визитов
    async with _slot_lock():
        await _anonymize(pid)


async def _anonymize(pid: int) -> None:
    # события и заявки с его номером — первыми: следующий шаг стирает телефон
    await gcal_erase(await gcal_ids_with_phone(await _patient_phone(pid)))
    await visit_forget(pid, [r["id"] for r in await cereri_of(pid)])
    await cereri_forget(pid)
    await porunci_forget(pid)
    # session_key UNIQUE NOT NULL, а прежний несёт телефон или tg-id — сам по себе личность
    await _execute(
        """UPDATE patients SET name = ?, phone = NULL, email = NULL,
             birth_date = NULL, birth_year = NULL, gender = NULL, idnp = NULL,
             address = NULL, insurance = NULL, notes = NULL,
             mkt_ok = NULL, mkt_at = NULL, mkt_src = NULL,
             session_key = ?, archived = 1 WHERE id = ?""",
        f"Pacient anonimizat #{pid}", f"{ERASED_KEY}{pid}", pid)
    # платежи остаются (касса под номером фиши); заметки платежей и визитов — свободный текст
    # рецепции («сестра Иона Попеску»), то есть личность
    await _execute("UPDATE payments SET note = '' WHERE patient_id = ?", pid)
    # «кто отменил и когда» — его поведение, а не лечение
    await _execute(
        "UPDATE appointments SET comment = '', cancel_by = NULL, cancelled_at = NULL WHERE patient_id = ?", pid)
    # будущие живые записи отменяются: звонить некому, а час врача висел бы занятым в
    # «De confirmat — sunați»; прошлое — медицинская история под номером
    now = _utcnow_iso()
    await _execute(
        f"""UPDATE appointments SET status = 'cancelled', cancel_by = ?, cancelled_at = ?
            WHERE patient_id = ? AND status IN {_ACT_SQL} AND starts_at > ?""",
        CANCEL_CLINIC, now, pid, now)
    # летопись эхом хранит тот же свободный текст (заметку платежа, имя файла) — строки пациента
    # уходят целиком; событие «erase» вызывающий пишет после, след стирания остаётся
    await _execute("DELETE FROM activity WHERE patient_id = ?", pid)
    # журнал SMS — номер и день визита: личность без лечения, уходит целиком
    await _execute("DELETE FROM sms_log WHERE patient_id = ?", pid)
    # ответы ссылкой — тоже его данные; коды уходят в список закрытия на сервере
    await plink_forget(pid)
    # приглашения на освободившиеся места — его запись и время; место остаётся остальным
    await waitlist_forget(pid)
    # имя документа дал человек («radiografie-popescu.png»), снимок остаётся; расширение
    # сохраняем: по нему работает белый список открытия (_OPEN_EXT)
    for d in await _fetch(
            "SELECT id, stored_path FROM documents WHERE patient_id = ?", pid):
        neutral = f"document-{d['id']}{os.path.splitext(d['stored_path'])[1]}"
        await _execute(
            "UPDATE documents SET filename = ? WHERE id = ?",
            neutral, d["id"])
    log.warning("patient %s anonymized (erasure request, has medical records)", pid)
