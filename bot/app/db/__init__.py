"""Слой БД: SQLite (aiosqlite), файл картотеки из DATABASE_URL (sqlite:///…).
Даты храним как ISO-строки в UTC — сравнения лексикографичны.

Postgres-издание снято 12.10.2026 (на нём не работало ничего живого: демо
сайта — тот же SQLite); последний код с ним — тег `archive/pg-edition`.

Пакет с 03.11.2026 (до того — один `db.py` на 4 тысячи строк). Для вызывающих
ничего не поменялось: `from . import db` и `db.что-угодно` — здесь
реэкспортировано каждое имя прежнего модуля (снимок держит
`tests/test_db_names.py`). Раскладка снизу вверх, в порядке импорта:

    conn      соединение, выборки, даты, schema_meta как словарь
    events    летопись пациента и клиники, кто за журналом
    slots     ⭐ защита слотов: замок брони, страховочные индексы, бронь
    patients  фиша: поиск, поля, предупреждения, свёртка диакритики
    pimport   импорт пациентов из файла: запись об импорте, метка фиши
    plist     список «Pacienți» одной выборкой
    sms       очередь SMS-напоминаний
    plink     ответ пациента ссылкой из SMS: коды визитов и ответы
    recall    Rechemări
    plans     план лечения
    schedule  визиты и журнал: запись, заметки, день, перенос, статус
    teeth     одонтограмма, история зубов, мосты
    perio     пародонтограмма
    records   дневник визита, анамнез, прикус
    docs      документы пациента
    finance   платежи
    gcal      вкладка «Google Calendar»: источники и события
    gpush     календари врачей в Google: что отправлено и что должно быть
    erasure   закон 195: стирание и обезличивание
    registre  санитарные регистры 257/e, 502/e, 501/e (без пациентов)
    lab       заказы в зуботехническую лабораторию и каталог лабораторий
    stock     склад материалов: каталог, документы, журнал движений
    schema    схема, миграции, init/close

⛔ **Переприсваиваемое состояние живёт ЗДЕСЬ и только здесь** — `_CONN`, `_SQ`,
`ACTOR_HOOK`: это тот объект, который снаружи видят как `db`, и `db.ACTOR_HOOK
= …` из `main.py` должен попасть туда, где его читают. Подмодули берут его
ЧЕРЕЗ ПАКЕТ (`from .. import db` → `db._CONN`), никогда `from . import _CONN`:
импорт заморозил бы `None` до `init()` навсегда (правило CLAUDE.md, держит
`test_structure`)."""
from __future__ import annotations

from .conn import (
    DATABASE_URL, log, _iso, _utcnow_iso, _parse_dt, _DT_COLS, _rowdict, _fetch, _fetchval,
    _execute, get_meta, set_meta, del_meta,
)
from .events import (
    _actor_now, EVENT_TEXT_MAX, log_event, log_clinic_event, _log_booking, _BOOKER, booked_by,
    patient_activity, recent_activity, clinic_events, tooth_activity, tooth_records_since,
    _backfill_activity,
)
from .slots import (
    ACTIVE_STATUSES, _ACT_SQL, _BOOK_LOCK, _slot_lock, _OLD_ACT_SQL, _UQ_LADDER,
    UQ_GUARD_STEP, UQ_ROOM_STEP, UQ_PENDING_KEY, UQ_REPAIR_GONE, UQ_REPAIR_NARROW, UQ_NARROW, UQ_BROKEN,
    UQ_UNKNOWN, _uq_slot_sql, _UQ_SLOT, UQ_SLOT_COUNT, _SLOT_GUARD, slot_guard,
    _slot_conflict_sql, _UQ_STATE, _slot_conflicts, _slot_rows, _uq_index_state, _UQ_WORD,
    _uq_statuses, _uq_matches, _UQ_RO, _uq_gone, uq_gone_ro, _RO_COUNT, uq_event_text,
    UQ_REPAIR_TEXT, UQ_CLEARED_TEXT, UQ_COMPLETE_TEXT, _uq_mark_rows, _uq_at_least,
    _apply_uq_indexes, _slot_guard_apply, _slot_guard_verdict, _slot_guard_clear,
    _slot_guard_startup, _book, _book_locked, _patient_busy_at, _conflicts,
    _UQ_RETIRED, _UQ_WAS, _uq_stale, _retire_old_uq, _patient_busy, _doctor_overlaps,
    _lane, _room_label, _pick_room, room_busy, appt_room_busy, slot_probe,
    CONTROL_LANE, CONTROL_NAME, MAIN_NAME, _plan_now,
)
from .patients import (
    patients_total, _upsert_patient, manual_key, _patient_ids_by_digits,
    patient_name_by_phone, _digits, patient_id_by_key, create_patient, set_archived, _DIA,
    _fold, fold, patient_appointments, PATIENT_FIELDS, get_patient, update_patient,
    set_primary_doctor, set_birth_year, patient_alerts, add_alert, delete_alert,
    MKT_SOURCES, MKT_EVENT, set_mkt, phone_key, CREATED_EVENT,
    pick_rows, patients_named, recent_booked,
)
from .pimport import (
    IMPORT_DDL, IMPORT_FILL, import_index, import_open, import_get, import_list, import_count,
    import_mark, import_drop, import_pids, import_untouched, import_undone, fill_patient_blanks,
    _APPT_SIG, _APPT_CHILDREN, import_appt_mark, import_appts, import_appt_ids, import_appt_drop,
    import_set_notes, import_visit_exists,
)
from .plist import (
    _PLIST_COLS, all_patients, patients_visits, patients_debt, _PL_LAST_DOC_OF, _PL_DOCTOR,
    _PL_DEBT, ORIGIN_SQL, _PL_FROM, _PL_COLS, _PL_ORDER, _PL_DIALECT, _PlQuery,
    patients_count, patients_rows, patients_doctors, patients_archived, patients_origins, patient_origin,
    patients_counts,
)
from .sms import (
    SMS_QUEUED, SMS_SENT, SMS_DELIVERED, SMS_UNDELIVERED, SMS_FAILED, SMS_EXPIRED,
    SMS_STATES, _SMS_REMINDED_SQL, sms_candidates, sms_known_idems, sms_enqueue, sms_queue,
    sms_set, sms_delete, sms_drop_kind, sms_overdue, sms_pending, sms_rows, sms_by_idem,
    sms_log_sent, sms_states_of, sms_states_by_kind, sms_counts, sms_visits_month,
    SMS_OFF_EVENT, set_sms_off, manual_patient_sms_off,
)
from .plink import (
    PLINK_DDL, LINK_OPEN, LINK_YES, LINK_NO, LINK_CLOSED, LINK_LIVE, _LIVE_SQL, PLINK_CLOSE_META, _CODE,
    _STARTS_SQL, plink_codes_for, plink_add, plink_get, plink_answer, plink_live_count, plink_last_no, plink_stale,
    plink_mark_closed, plink_unshut, plink_shut, plink_patient_rows, _plink_forget_sql, plink_codes_of,
    plink_forget, plink_last_want,
    LINK_WANT, LINK_STOP, LINK_MOVED, LINK_TAKEN, LINK_MOVING, LINK_CONFIRM, LINK_OFFER, LINK_RESULTS,
    plink_hold, plink_unhold, plink_result, plink_results_unsent, plink_results_shut, plink_stop,
)
from .notices import (
    NOTICE_DDL, _READS, notice_reads_load, notice_reads, notice_read_mark, notice_cant_answers,
)
from .waitlist import (
    WAITLIST_DDL, OFFER_OPEN, OFFER_FILLED, OFFER_TAKEN, OFFER_PASSED, OFFER_DROPPED, OFFER_STATES,
    OFFER_CAUSES, INVITE_WON, INVITE_LOST, MOVED_DESK, MOVED_AUTO, WAITLIST_KEEP_DAYS, _OFFER_COLS,
    offer_add, offer_get, offers_open, offer_close, invite_add, invites_won_since, offers_since,
    waitlist_prune, waitlist_patient_rows, waitlist_forget, earlier_set, earlier_rows,
    earlier_count, earlier_appt, EARLIER_EVENT, earlier_waiting, notice_places, notice_wants, earlier_between,
    lab_waiting,
    INVITE_SENT, INVITE_WANT, INVITE_NO, INVITE_STATES, INVITE_LIVE, _INVITE_LIVE_SQL, LOST_WHY,
    _LOST_BY_CLOSE, OFFER_HOLDS, _INVITE_COLS, offer_mark, _invites_lose, invite_get, invite_by_code,
    invite_live, invites_of, invite_answer, invite_won, invites_lose_appt, offer_sms_since, invited_since,
    invites_moved_unsent, _lab_waiting_of,
    invites_of_appt, invite_live_elsewhere, invites_of_offers, offers_on_hold, offer_ack_stats,
)
from .recall import (
    recall_done_last, recall_future, recall_marks, recall_contacts_since,
    recall_bookings_since, add_recall_mark, recall_auto_sent,
)
from .plans import (
    plan_open_summary, PLAN_ACTIVE, PLAN_CLOSED, plan_items, last_events, plan_item_status,
    add_plan_item, add_plan_items, set_plan_status, delete_plan_item, plan_item, edit_plan_item,
    PLAN_EDITABLE, _PLAN_EDIT_COLS,
)
from .schedule import (
    backfill_ids, relink_doctor, seed, create_appointment, admin_add,
    add_visit_for_patient, add_note, _insert_note, busy_lanes, doctor_future_count, control_future_count, set_control_lane, busy_with,
    appt_patient_id, day_appointments, past_by_status, appointment_days, day_patient_facts, appt_calls,
    set_appt_call, set_comment, move_appointment, set_appt_service, set_appt_duration,
    set_status, set_appt_room, change_doctor_rooms, _rooms_plan, _sql_text, _own_room,
)
from .teeth import (
    TEETH_HIST_SINCE, teeth_map, teeth_hist_since, teeth_map_at, teeth_history_rows,
    bridges_removed_rows, bridges_at, set_tooth, _put_tooth, set_teeth, _same_tooth,
    preview_teeth, _tooth_next, bridges, _bridge_words, add_bridge, delete_bridge,
)
from .perio import (
    perio_exams, perio_exam, perio_rows, perio_new, perio_save, perio_drop, perio_last,
)
from .records import (
    VISIT_FIELDS, appointment_brief, visit_record, save_visit_record, ANAMNEZA_FIELDS,
    set_patient_lang, anamneza, save_anamneza, OCLUZIE_FIELDS, ocluzie, save_ocluzie,
    visit_records_map, patient_visit_records,
)
from .docs import (
    documents, documents_with_paths, add_document, get_document, delete_document,
)
from .finance import (
    payments_day, PAY_METHODS, payments, add_payment, get_payment, delete_payment,
    patient_finance, payments_range,
)
from .gcal import (
    GCAL_NEW, GCAL_MOVED, GCAL_SKIPPED, GCAL_UNPARSED, GCAL_ERASED, GCAL_STATES, _GCAL_COLS,
    _GCAL_MENU, gcal_menu, gcal_menu_refresh, gcal_sources, gcal_source_put,
    gcal_source_settings, gcal_sources_prune, gcal_source_merge, gcal_events_by_keys, gcal_source_future,
    gcal_write, gcal_rows, gcal_event, gcal_set_state, gcal_mark_moved, gcal_unmove, gcal_linked,
    gcal_expire, gcal_clear, gcal_journal, gcal_patients, gcal_phone_keys,
    _gcal_text_has, gcal_ids_with_phone, _gcal_erase_sql, gcal_erase,
)
from .gpush import (
    GDOC_STATUSES, gdoc_desired, gdoc_sent_rows, gdoc_sent_put, gdoc_sent_off, gdoc_sent_stale, gdoc_sent_prune,
    gdoc_sent_forget,
)
from .erasure import (
    erasure_kind, _PATIENT_CHILD_TABLES, _PATIENT_GRAND_CHILDREN, _patient_phone, delete_patient_fully,
    anonymize_patient,
)
from .registre import (
    SAN_TABLES, SAN_KINDS, san_items, san_item, _san_insert_id, san_item_save, san_insert, san_close,
    san_delete, san_row, san_rows, san_open, san_fixed_ids, san_lamp_minutes, san_last_clean,
    san_last_cycle, _SAN_COLS, _SAN_CLOSE, _SAN_WHEN, _san_table,
)
from .lab import (
    LAB_OPEN, LAB_CLOSED, LAB_STATUSES, _LAB_COLS, _ORDER_COLS, _HEAD_COLS, _ITEM_COLS, _js,
    labs_all, lab_get, lab_by_name, lab_save, lab_delete, lab_order_create, _items_insert,
    _event_insert, lab_order_write, lab_order_head, lab_orders_rows, lab_items, lab_events,
    lab_order_ids, lab_last_prices, lab_next_appts, lab_plan_item, lab_appt_patient,
)
from .stock import (
    STOCK_KINDS, STOCK_OUT_REASONS, STOCK_FIX_REASONS, STOCK_DOC_KINDS, STOCK_DOC_OPEN, STOCK_DOC_CLOSED,
    STOCK_UNDOES, _ST_SUP_COLS, _ST_ITEM_COLS, _ST_DOC_COLS, _ST_LINE_COLS, _ST_MOVE_COLS, _st_js, _st_dump,
    _st_tx, _st_insert, stock_suppliers, stock_supplier, stock_supplier_save, stock_supplier_delete,
    stock_items, stock_item, stock_item_save, stock_item_delete, stock_order_mark, stock_order_clear,
    _stock_move_insert, stock_move_add, stock_moves_all, stock_move, stock_moves_query, stock_fixed,
    stock_actors, stock_moves_patient, stock_moves_range, stock_docs, stock_doc, stock_doc_lines,
    _st_lines_put, stock_doc_create, stock_doc_write, stock_doc_delete, stock_doc_close, stock_doc_sums,
    stock_doc_undo, stock_import_write, stock_import_doc_by_print, stock_import_items, stock_import_suppliers,
    stock_import_foreign_moves, stock_inventory_docs_after,
    STOCK_TC_MODES, _TC_LIVE, stock_tc_rows, stock_tc_services, stock_tc_put, stock_tc_replace,
    stock_plan_item, stock_plan_finalized, stock_moves_plan, stock_plan_marked, stock_plan_mark,
    stock_plan_unmark, stock_plan_consume,
)
from .schema import (
    SCHEMA_VERSION, OCLUZIE_DDL, RECALL_DDL, RECALL_IDX_DDL, SAN_DDL, SAN_PEOPLE_DDL, GCAL_DDL, LAB_DDL,
    STOCK_DDL, GDOC_DDL,
    MIGRATIONS, TEETH_HIST_STEP,
    SQLITE_CARD_SCHEMA, SQLITE_EXTRA_COLS, SQLITE_GCAL_COLS, SQLITE_PATIENT_COLS, SQLITE_SCHEMA,
    _schema_version, _set_schema_version, _teeth_hist_base, _migrate, _ADD_COLUMN, _already_added, _sqlite_driver, init,
    close,
)

_CONN = None         # aiosqlite connection
# Модуль DBAPI, которым ОТКРЫТА картотека: штатный sqlite3 или sqlcipher3.
# ⚠️ Ловить исключения обязательно ЧЕРЕЗ него. У sqlcipher3 своя иерархия, и
# `except sqlite3.IntegrityError` на зашифрованной базе не поймает ничего —
# защита от двойной записи отвалилась бы молча и только у той клиники, которая
# включила шифрование. Ставится в init(), до него значения нет.
_SQ = None


# Кто сейчас за журналом. Ставится приложением при старте (main.py), потому что
# db лежит НИЖЕ слоя доступа и импортировать его не может — иначе получился бы
# круг db → core.auth → db. Без хука всё работает как раньше: «recepție».
ACTOR_HOOK = None
