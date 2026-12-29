"""Закон 195: что можно стереть, полное удаление и обезличивание."""
from __future__ import annotations

import os
from datetime import datetime, timezone

from .. import db
from .cereri import _cereri_forget_sql, cereri_forget, cereri_of
from .conn import _execute, _fetch, _fetchval, _iso, _utcnow_iso, log
from .gcal import _gcal_erase_sql, gcal_erase, gcal_ids_with_phone, gcal_menu_refresh
from .patients import ERASED_KEY
from .pimport import import_untouched
from .plink import _plink_forget_sql, plink_codes_of, plink_forget, visit_forget, visit_forget_sql
from .porunci import _porunci_forget_sql, porunci_ale, porunci_forget
from .schedule import CANCEL_CLINIC
from .slots import _ACT_SQL, _slot_lock
from .waitlist import waitlist_forget


async def erasure_kind(pid: int) -> str:
    """'delete' — стереть физически, 'anon' — только обезличить: лечение и платежи задним числом не вычёркиваются."""
    async def _n(sql: str, *a) -> int:
        return int(await _fetchval(sql, *a) or 0)

    pays = await _n("SELECT COUNT(*) FROM payments WHERE patient_id = ?", pid)
    teeth = await _n("SELECT COUNT(*) FROM teeth WHERE patient_id = ?", pid)
    plan = await _n("SELECT COUNT(*) FROM plan_items WHERE patient_id = ?", pid)
    docs = await _n("SELECT COUNT(*) FROM documents WHERE patient_id = ?", pid)
    # запись приёма — лечение по определению, даже если визит формально
    # будущий/отменённый: врач уже вписал клинический текст
    consult = await _n("SELECT COUNT(*) FROM visit_records WHERE patient_id = ?",
                       pid)
    # анамнез — медицинская запись: фиша с одним опросником обезличивается,
    # а не стирается физически
    anam = await _n("SELECT COUNT(*) FROM anamneza WHERE patient_id = ?", pid)
    # мост — протезная работа, то есть лечение: держит фишу от физического
    # стирания наравне с зубами и планом
    punti = await _n("SELECT COUNT(*) FROM bridges WHERE patient_id = ?", pid)
    # пародонтограмма — такая же медицинская запись, как зубы и дневник:
    # осмотр с измерениями держит фишу от физического стирания
    perio = await _n("SELECT COUNT(*) FROM perio_exams WHERE patient_id = ?",
                     pid)
    # прикус — запись объективного осмотра, графа 043/e: медзапись, как анамнез
    occl = await _n("SELECT COUNT(*) FROM ocluzie WHERE patient_id = ?", pid)
    # заказ в лабораторию — назначение изделия на заказ, то есть лечение; отменённый
    # тоже: назначение было выписано
    lab = await _n("SELECT COUNT(*) FROM lab_orders WHERE patient_id = ?", pid)
    # материал, списанный на пациента (имплант и его лот), — медзапись, и строка
    # журнала склада без неё переписала бы остаток задним числом
    stock = await _n("SELECT COUNT(*) FROM stock_moves WHERE patient_id = ?", pid)
    now = datetime.now(timezone.utc)
    # подтверждённый в прошлом не отменён и не «не пришёл» — приём, скорее всего, состоялся
    happened = await _n(
        """SELECT COUNT(*) FROM appointments WHERE patient_id = ?
           AND (status IN ('done','arrived','waiting')
                OR (status = 'confirmed' AND starts_at < ?))""",
        pid, _iso(now))
    return ("anon" if (teeth or plan or docs or happened or pays or consult
                       or anam or punti or perio or occl or lab or stock) else "delete")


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


async def erase_patient(pid: int, files) -> str:
    """Право на стирание: 'delete' или 'anon' — что сделано; `files(pid)` снимает файлы удаляемой фиши."""
    # вид читается под замком стирания: визит, состоявшийся после вопроса, уже лечение
    async with _slot_lock():
        kind = await erasure_kind(pid)
        if kind == "delete":
            # файлы раньше строк: оборвись программа между ними, остались бы файлы, о которых не знает никто
            await files(pid)
            await _delete(pid)
        else:
            await _anonymize(pid)
    return kind


async def delete_untouched(pid: int) -> bool:
    """Снять фишу, которую завела отменяемая пачка; False — с ней уже работали, она остаётся как есть."""
    async with _slot_lock():
        if await erasure_kind(pid) != "delete" or not await import_untouched(pid):
            return False
        await _delete(pid)
    return True


async def delete_patient_fully(pid: int) -> None:
    """Физическое удаление без вопроса о виде; двери программы — `erase_patient` и `delete_untouched`."""
    async with _slot_lock():
        await _delete(pid)


async def _delete(pid: int) -> None:
    """Пациент и всё, что на него ссылается, атомарно. Под _slot_lock: вошедшее после чтения списков пережило бы стирание."""
    # executescript параметров не берёт: pid уходит в текст, int() это закрепляет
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
                            f"WHERE patient_id = {pid})") + ";"]
    if loose:
        gcal.append(_gcal_erase_sql("id IN (" + ",".join(str(i) for i in loose) + ")") + ";")
    script = "BEGIN IMMEDIATE;\n" + "\n".join(
        gcal
        + ([forget] if forget else [])
        + phones
        + [f"{sql};" for sql in cereri]
        + [f"DELETE FROM {t} WHERE {key} IN "
           f"(SELECT id FROM {parent} WHERE patient_id = {pid});"
           for t, key, parent in _PATIENT_GRAND_CHILDREN]
        + [f"DELETE FROM {t} WHERE patient_id = {pid};"
           for t in _PATIENT_CHILD_TABLES]
    ) + f"\nDELETE FROM patients WHERE id = {pid};\nCOMMIT;"
    try:
        await db._CONN.executescript(script)
    except Exception:
        # обрыв оставляет транзакцию открытой — вернуть базу в исходное. Окно, где чужой commit
        # зафиксировал бы полу-удаление, принято: скрипт падает только на уже битой базе
        await db._CONN.rollback()
        raise
    await gcal_menu_refresh()
    log.warning("patient %s deleted (erasure request, no medical records)", pid)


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
