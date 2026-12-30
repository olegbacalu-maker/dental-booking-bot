"""Имена пакета `db` значат то же, что в прежнем `db.py`: имя есть, объект тот же, состояние — в `__init__`."""
import ast
import importlib
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone

from harness import BOT, ROOT, Result

sys.path.insert(0, str(BOT))
from app import db  # noqa: E402

PKG = BOT / "app" / "db"
# Переприсваиваемое на ходу: живёт в __init__ и только там (подмодули — через
# пакет, `db._CONN`).
STATE = ("_CONN", "_SQ", "ACTOR_HOOK")

# Что прежний db.py импортировал в шапке — его атрибуты, но не его имена.
_IMPORTED = {"annotations", "datetime", "timezone"}

# имена верхнего уровня прежнего db.py (без импортов); новое имя в db — строка здесь
SNAPSHOT = frozenset((
    "IMPORT_DDL", "IMPORT_FILL", "import_index", "import_open", "import_get", "import_list", "import_count",
    "import_mark", "import_drop", "import_pids", "import_untouched", "import_undone", "fill_patient_blanks",
    "_APPT_SIG", "_APPT_CHILDREN", "import_appt_mark", "import_appts", "import_appt_ids", "import_appt_drop",
    "import_set_notes", "import_visit_exists",
    "phone_key", "CREATED_EVENT",
    # копия для телефонов сотрудников: db/copie.py
    "COPIE_DDL", "_COPY_DAY", "COPY_MARKS", "COPY_OPS", "COPY_ALL", "COPY_MAX", "COPY_HERE", "_COPY_HAS", "copy_triggers",
    "_copy_drops", "copy_unhook", "copy_hook", "copy_forget", "copy_seq", "copy_get", "copy_set", "copy_rows", "copy_put", "copy_release", "reader", "copy_marks",
    # поручения с телефонов: db/porunci.py и соединение стойки в conn.py
    "Order", "_ORDER", "order_now", "Store", "PORUNCI_DDL", "PORUNCI_TEXT", "PORUNCI_ASTEAPTA", "POR_INTRAT", "POR_ASTEAPTA", "POR_INCHIS",
    "POR_RENUNTAT", "_POR_COLS", "OrderBusy", "order_tx", "_undo", "_porunca", "porunca_get", "porunca_pune", "porunca_iar", "porunca_inchide",
    "porunci_lista", "porunci_datorate", "porunci_trimise", "porunci_max", "porunci_ids", "porunci_curata", "viz_semn", "pac_semn", "vazut_pune",
    "porunci_ale", "_in", "porunca_despre", "DESPRE_VIU", "DESPRE_STERS", "DESPRE_NESTIUT", "PORUNCI_RASPUNS", "_porunci_forget_sql", "porunci_forget", "porunci_de_sters", "porunci_sterse_dus", "_opened",
    # заявки пациентов из приложения: db/cereri.py
    "APP_PEOPLE_DDL", "_APP_PEOPLE_COLS", "_app_person", "app_people_rows", "app_people_add", "app_people_keys", "app_people_off",
    "app_people_keep", "app_people_prune", "app_people_patients",
    "APP_PHONES_DDL", "_APP_PHONE_COLS", "app_phone_add", "app_phone_get", "app_phone_rows", "app_phone_off", "app_phone_told",
    "app_phone_ok", "app_phone_used", "app_phones_prune",
    "CERERI_DDL", "CERERE_NOUA", "CERERE_SUNAT", "CERERE_NU_RASPUNDE", "CERERE_PROGRAMAT",
    "CERERE_REFUZAT", "CERERE_FALS", "CERERE_OPEN", "CERERE_CLOSED", "_CERERE_OPEN_SQL",
    "_CERERE_ST_SQL", "CERERE_GONE", "CERERI_CLOSE_META", "_CERERE_ID", "_CERERE_COLS", "CERERI_ROWS_SQL", "PHONE_FISE_SQL", "cerere_add",
    "cerere_again", "cerere_get", "cereri_rows", "cereri_counts", "cereri_while_closed",
    "cereri_same_phone", "patients_by_phone_keys", "cerere_set", "cerere_reopen", "cerere_bind",
    "cereri_owed", "cereri_settled", "cereri_dropped", "cereri_to_block", "cerere_blocking", "cerere_blocked", "cerere_visit",
    "cereri_prune", "cerere_name", "cereri_of", "_cereri_forget_sql", "cereri_forget",
    # Вкладка «Google Calendar»: db/gcal.py + GCAL_DDL
    "GCAL_DDL", "GCAL_NEW", "GCAL_MOVED", "GCAL_SKIPPED", "GCAL_UNPARSED", "GCAL_ERASED",
    "GCAL_STATES", "gcal_menu", "gcal_menu_refresh", "gcal_sources", "gcal_source_put",
    "gcal_source_settings", "gcal_sources_prune", "gcal_events_by_keys", "gcal_source_future",
    "gcal_write", "gcal_rows", "gcal_event", "gcal_set_state", "gcal_mark_moved", "gcal_unmove", "gcal_unlink",
    "gcal_linked",
    "gcal_expire", "gcal_clear", "gcal_journal", "gcal_patients",
    "gcal_phone_keys", "gcal_ids_with_phone", "gcal_erase", "gcal_source_merge",
    # «Registre»: санитарные регистры, db/registre.py + SAN_DDL шага 9
    "SAN_DDL", "SAN_PEOPLE_DDL", "SAN_TABLES", "SAN_KINDS", "san_items", "san_item", "san_item_save", "san_insert",
    "san_close", "san_delete", "san_row", "san_rows", "san_open", "san_bio_wait", "san_fixed_ids", "san_lamp_minutes",
    "san_last_clean", "san_last_cycle",
    # заказы в лабораторию: db/lab.py + LAB_DDL шага 13
    "LAB_DDL", "LAB_OPEN", "LAB_CLOSED", "LAB_STATUSES", "labs_all", "lab_get", "lab_by_name", "lab_save",
    "lab_delete", "lab_order_create", "lab_order_write", "lab_order_head", "lab_orders_rows", "lab_items",
    "lab_events", "lab_order_ids", "lab_last_prices", "lab_next_appts", "lab_day_orders", "lab_appts",
    "lab_patient_appts", "lab_plan_item", "lab_appt_patient",
    # склад материалов: db/stock.py + STOCK_DDL шага 14
    "STOCK_DDL", "STOCK_KINDS", "STOCK_OUT_REASONS", "STOCK_FIX_REASONS", "STOCK_DOC_KINDS", "STOCK_DOC_OPEN",
    "STOCK_DOC_CLOSED", "STOCK_UNDOES", "stock_suppliers", "stock_supplier", "stock_supplier_save",
    "stock_supplier_delete", "stock_items", "stock_item", "stock_item_save", "stock_item_delete", "stock_drafted",
    "stock_order_mark", "stock_order_clear", "stock_move_add", "stock_moves_all", "stock_move",
    "stock_moves_query", "stock_fixed", "stock_actors", "stock_moves_patient", "stock_moves_range", "stock_docs",
    "stock_doc", "stock_doc_lines", "stock_doc_create", "stock_doc_write", "stock_doc_delete", "stock_doc_close",
    "stock_doc_sums", "stock_doc_undo", "stock_import_write", "stock_import_doc_by_print", "stock_import_items",
    "stock_import_suppliers", "stock_import_foreign_moves", "stock_inventory_docs_after", "stock_last_counts",
    # склад, ступень 2: техкарта и списание по позиции плана
    "STOCK_TC_MODES", "stock_tc_rows", "stock_tc_services", "stock_tc_put", "stock_tc_replace", "stock_plan_item",
    "stock_plan_finalized", "stock_moves_plan", "stock_plan_marked", "stock_plan_mark", "stock_plan_unmark",
    "stock_plan_consume",
    # бронь часа с телефона: REZ_DDL шага 16, постановка, отмена и вписывание
    "REZ_DDL", "HOLD_REFUSALS", "_HOLD_LIVE", "hold_row", "_hold_refusal", "_fill_hold", "add_hold", "cancel_hold", "_hold_code", "_hold_was",
    "doctor_future_hold", "hold_in_way", "_hold_known", "_insert_hold", "_HOLD_WHY",
    # календари врачей в Google: db/gpush.py + GDOC_DDL шага 15
    "GDOC_DDL", "GDOC_STATUSES", "gdoc_desired", "gdoc_sent_rows", "gdoc_sent_put", "gdoc_sent_off",
    "gdoc_sent_stale", "gdoc_sent_prune", "gdoc_sent_forget",
    # кабинет у записи: занятость по кабинетам врача, индексы с кабинетом в ключе
    "appt_room_busy", "_doctor_overlaps", "_lane", "_own_room", "_patient_busy", "_pick_room",
    "_retire_old_uq", "room_busy", "_room_label", "set_appt_room", "change_doctor_rooms", "_rooms_plan", "_script", "_insert", "_job", "_yes", "_run", "slot_probe", "_UQ_RETIRED",
    "CONTROL_LANE", "CONTROL_NAME", "MAIN_NAME", "_plan_now", "control_future_count", "set_control_lane", "busy_with",
    "UQ_ROOM_STEP", "_uq_stale", "_UQ_WAS",
    "_ACT_SQL", "ACTIVE_STATUSES", "ACTOR_HOOK", "_actor_now", "add_alert",
    "add_bridge", "add_document", "add_note", "add_payment", "add_plan_item", "add_plan_items",
    "add_recall_mark", "add_visit_for_patient", "admin_add", "all_patients",
    "anamneza", "ANAMNEZA_FIELDS", "anonymize_patient", "_anonymize", "erase_patient", "delete_untouched", "_delete", "_TREATED", "_treated_sql", "_touched_sql", "_apply_uq_indexes",
    "appointment_brief", "appointment_days", "appointments_by_ids", "appt_calls", "appt_patient_id",
    "_backfill_activity", "backfill_ids", "_book", "_BOOK_LOCK", "_book_locked",
    "busy_lanes", "_bridge_words", "bridges", "bridges_at",
    "bridges_removed_rows", "close", "_conflicts", "_CONN", "create_appointment",
    "create_patient", "DATABASE_URL", "day_appointments", "day_patient_facts", "day_patient_forms",
    "del_meta", "delete_alert", "delete_bridge", "delete_document",
    "delete_patient_fully", "delete_payment", "delete_plan_item", "_DIA", "_digits",
    "doctor_future_count", "documents", "documents_with_paths", "_DT_COLS",
    "erasure_kind", "EVENT_TEXT_MAX", "_execute", "_fetch", "_fetchval", "_fold",
    "fold", "get_document", "get_meta", "get_patient", "get_payment", "init",
    "_insert_note", "_iso", "last_events", "log", "_log_booking", "_BOOKER", "booked_by", "log_clinic_event",
    "log_event", "manual_key", "MKT_EVENT", "MKT_SOURCES", "manual_patient_sms_off", "_migrate", "MIGRATIONS",
    "move_appointment", "appt_changed", "DAY_STATUSES", "_CHANGED", "_OF_ERASED", "_NOT_ERASED", "patient_gone", "ocluzie", "OCLUZIE_DDL", "OCLUZIE_FIELDS", "_OLD_ACT_SQL",
    "_parse_dt", "past_by_status", "patient_activity", "patient_alerts", "patient_appointments",
    "_patient_busy_at", "_PATIENT_CHILD_TABLES", "PATIENT_FIELDS", "FINANCE_SQL", "patient_finance",
    "_PATIENT_GRAND_CHILDREN", "patient_id_by_key", "_patient_ids_by_digits",
    "patient_name_by_phone", "patient_visit_records", "patients_archived",
    "patients_count", "patients_counts", "patients_debt", "patients_doctors",
    "patients_origins", "patient_origin", "patient_last_doctor", "rename_primary_doctor", "patients_rows", "patients_total", "patients_visits",
    "pick_rows", "patients_named", "recent_booked", "ERASED_KEY", "ERASED_SQL", "is_erased", "kept_text",
    "PAY_METHODS", "payments", "payments_day", "payments_range", "perio_drop",
    "perio_exam", "perio_exams", "perio_last", "perio_new", "perio_rows", "perio_save",
    "ORIGIN_SQL", "_PL_COLS", "_PL_DEBT", "_PL_DIALECT", "_PL_DOCTOR", "_PL_FROM",
    "_PL_LAST_DOC_OF", "_PL_ORDER", "_PL_VISIT", "NOT_VISIT", "PLAN_ACTIVE", "PLAN_CLOSED", "plan_item_status",
    "plan_item", "edit_plan_item", "PLAN_EDITABLE", "_PLAN_EDIT_COLS",
    "plan_items", "plan_open_summary", "_PLIST_COLS", "_PlQuery", "preview_teeth",
    "_put_tooth", "recall_auto_sent", "recall_bookings_since", "recall_contacts_since",
    "RECALL_DDL", "recall_done_last", "recall_future", "RECALL_IDX_DDL",
    "recall_marks", "recent_activity", "clinic_events", "relink_doctor", "_RO_COUNT", "_rowdict",
    "_same_tooth", "save_anamneza", "save_ocluzie", "save_visit_record",
    "SCHEMA_VERSION", "_schema_version", "seed", "set_appt_call", "set_appt_service", "set_appt_duration",
    "set_archived", "set_birth_year", "set_comment", "set_meta", "set_patient_lang",
    "set_plan_status", "set_mkt", "set_primary_doctor", "_set_schema_version", "set_sms_off",
    "set_status", "set_teeth", "set_tooth", "_slot_conflict_sql", "_slot_conflicts",
    "slot_guard", "_slot_guard_apply", "_slot_guard_clear", "_slot_guard_startup",
    "_slot_guard_verdict", "_slot_lock", "_slot_rows", "sms_by_idem", "sms_candidates",
    "sms_counts", "sms_delete", "SMS_DELIVERED", "sms_drop_kind", "sms_enqueue",
    "SMS_EXPIRED", "SMS_FAILED", "sms_known_idems", "sms_log_sent", "SMS_OFF_EVENT",
    # ответ пациента ссылкой из SMS (Premium)
    "PLINK_DDL", "LINK_OPEN", "LINK_YES", "LINK_NO", "LINK_CLOSED", "LINK_LIVE", "_LIVE_SQL", "PLINK_CLOSE_META",
    "_CODE", "_STARTS_SQL", "_CANT_SQL", "plink_codes_for", "plink_add", "plink_get", "plink_answer", "plink_live_count",
    "plink_last_no", "plink_stale", "plink_mark_closed", "plink_unshut", "plink_shut", "plink_patient_rows",
    "_plink_forget_sql", "plink_codes_of", "plink_forget", "plink_last_want",
    "LINK_WANT", "LINK_STOP", "LINK_MOVED", "LINK_TAKEN", "LINK_MOVING", "LINK_CONFIRM", "LINK_OFFER",
    "LINK_RESULTS", "plink_hold", "plink_unhold", "plink_result", "plink_results_unsent", "plink_results_shut",
    "plink_stop", "plink_no_at",
    # визиты на телефоне пациента: принятое сервером, номера телефонов, «Întârzie»
    "_owed_sql", "plink_close_later", "_only", "visit_rows", "visit_fresh", "visit_add", "visit_accept",
    "_visit_reset", "visit_reset", "visit_gone", "visit_undo", "visit_get", "visit_pace",
    "visit_phone_of", "_visit_phone_cmd", "visit_phone_one", "visit_phone_all", "visit_nr_seen",
    "visit_phone_gone", "cerere_phone_add", "cerere_phone", "cerere_phone_bound", "visit_phone_release",
    "cereri_phones_prune", "visit_late_set", "visit_late_open", "visit_late_shut", "visit_patient_rows",
    "visit_forget_sql", "visit_forget", "LINK_VISIT", "_ANSWER_KINDS_SQL", "SMS_SILENT", "VISIT_DROP_META",
    "_NR", "_VISIT_NR_SQL", "_VISIT_ASK_SQL", "_VISIT_OPEN_SQL",
    # кто отменил визит и поздние отмены пациента
    "CANCEL_PATIENT", "CANCEL_CLINIC", "CANCEL_BY", "LATE_CANCEL", "_misses", "patient_misses",
    # колокольчик в шапке: отметки «прочитано» и ответы пациентов
    "NOTICE_DDL", "_READS", "notice_reads_load", "notice_reads", "notice_read_mark", "notice_cant_answers",
    "notice_holds", "notice_lates",
    "notice_orders", "_INBOX_SQL", "_INBOX_COLS", "_INBOX_ROW", "_inbox_row", "inbox_any", "inbox_waiting", "inbox_entered", "inbox_order",
    "inbox_visits", "inbox_people",
    # «Vrea mai devreme»: места, которые освободились, и переносы на них
    "WAITLIST_DDL", "OFFER_OPEN", "OFFER_FILLED", "OFFER_TAKEN", "OFFER_PASSED", "OFFER_DROPPED", "OFFER_STATES",
    "OFFER_CAUSES", "INVITE_WON", "INVITE_LOST", "MOVED_DESK", "MOVED_AUTO", "WAITLIST_KEEP_DAYS", "_OFFER_COLS",
    "EARLIER_EVENT", "offer_add", "offer_get", "offers_open", "offer_close", "invite_add", "invites_won_since",
    "offers_since", "waitlist_prune", "waitlist_patient_rows", "waitlist_forget", "earlier_set", "earlier_rows",
    "earlier_count", "earlier_appt", "earlier_waiting", "notice_places", "notice_wants", "earlier_between", "lab_waiting",
    "INVITE_SENT", "INVITE_WANT", "INVITE_NO", "INVITE_STATES", "INVITE_LIVE", "_INVITE_LIVE_SQL", "LOST_WHY",
    "_LOST_BY_CLOSE", "OFFER_HOLDS", "_INVITE_COLS", "offer_mark", "_invites_lose", "invite_get", "invite_by_code",
    "invite_live", "invites_of", "invite_answer", "invite_won_sql", "_starts_key", "invites_lose_appt", "offer_sms_since",
    "invited_since", "invites_of_appt", "invite_live_elsewhere", "invites_moved_unsent",
    "_lab_waiting_of", "invites_of_offers", "offers_on_hold", "offer_ack_stats",
    "sms_overdue", "sms_pending", "sms_queue", "SMS_QUEUED", "_SMS_REMINDED_SQL",
    "sms_rows", "SMS_SENT", "sms_set", "SMS_STATES", "sms_states_by_kind", "sms_states_of",
    "SMS_UNDELIVERED", "sms_visits_month", "_SQ", "SQLITE_CARD_SCHEMA",
    "_sqlite_driver", "SQLITE_EXTRA_COLS", "SQLITE_GCAL_COLS", "SQLITE_PATIENT_COLS", "SQLITE_SCHEMA",
    "_teeth_hist_base", "TEETH_HIST_SINCE", "teeth_hist_since", "TEETH_HIST_STEP", "TEL_KEY_DDL", "TEL_KEY_FILL", "TEL_KEY_TRIGGERS", "_bad_text", "_tel_keys",
    "teeth_history_rows", "teeth_map", "teeth_map_at", "tooth_activity", "_tooth_next",
    "tooth_records_since", "update_patient", "_upsert_patient", "_uq_at_least",
    "UQ_BROKEN", "UQ_CLEARED_TEXT", "UQ_COMPLETE_TEXT", "uq_event_text", "_uq_gone",
    "uq_gone_ro", "UQ_GUARD_STEP", "_uq_index_state", "_UQ_LADDER", "_uq_mark_rows",
    "_uq_matches", "UQ_NARROW", "UQ_PENDING_KEY", "UQ_REPAIR_GONE", "UQ_REPAIR_NARROW",
    "UQ_REPAIR_TEXT", "_UQ_RO", "_UQ_SLOT", "UQ_SLOT_COUNT", "_uq_slot_sql",
    "_UQ_STATE", "_uq_statuses", "UQ_UNKNOWN", "_UQ_WORD", "_utcnow_iso",
    "VISIT_FIELDS", "visit_record", "visit_records_map",
))


# Подмена имени db из тестов и скриптов: `db.X = …`, `appdb.X += …`, `setattr(db, …)` —
# и в коде строк для `python -c`, поэтому текстом, а не деревом.
_ASSIGN = re.compile(r"\b(?:app)?db\.(\w+)\s*[-+]?=(?!=)")
_SETATTR = re.compile(r"\b(?:set|del)attr\(\s*(?:app)?db\b")
# Сторожа сами пишут такие строки: текст правила и мутация, которая его ломает.
_GUARDS = {"test_db_names.py", "test_structure.py", "mutate.py"}
# Часы харнесса (`tests/fakeclock`) подменяют `datetime` в глобалах модулей `app.*`
# ПОСЛЕ исполнения тела: подмодуль, куда часы не дотянулись, жил бы по настоящему
# времени, и набор под `harness.Clock` проверял бы не тот день — зелёным.
_CLOCK_CODE = """
import importlib, pkgutil, datetime as real
from app import db
print('_utcnow_iso', db._utcnow_iso())
for m in sorted(n for _, n, _ in pkgutil.iter_modules(db.__path__)):
    mod = importlib.import_module('app.db.' + m)
    if 'datetime' in vars(mod):
        print(m, mod.datetime.now(real.timezone.utc).isoformat())
"""


def _defined(path) -> list[str]:
    """Имена верхнего уровня файла — то, что модуль определяет сам."""
    out = []
    for n in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.append(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            out += [x.id for t in targets for x in ast.walk(t) if isinstance(x, ast.Name)]
    return out


def suite(res: Result) -> None:
    subs = sorted(p.stem for p in PKG.glob("*.py") if p.stem != "__init__")
    # Якорь: пустой обход сделал бы все проверки ниже зелёными разом.
    res.ok("исходники пакета db нашлись", (PKG / "__init__.py").exists() and len(subs) >= 10,
           f"в {PKG} подмодулей: {subs}")

    missing = sorted(n for n in SNAPSHOT if not hasattr(db, n))
    res.ok("каждое имя прежнего db.py есть в пакете", not missing,
           "пропали (AttributeError у вызывающего): " + ", ".join(missing))

    extra = sorted(n for n, v in vars(db).items()
                   if not n.startswith("_") and n not in SNAPSHOT and n not in subs
                   and not isinstance(v, types.ModuleType) and n not in _IMPORTED)
    res.ok("у db нет новых публичных имён мимо снимка", not extra,
           "новое имя — строка в SNAPSHOT: " + ", ".join(extra))

    clash = sorted(set(subs) & SNAPSHOT)
    res.ok("имя подмодуля не совпадает с именем db", not clash,
           "подмодуль и функция делят одно имя пакета, одно перекроет другое: "
           + ", ".join(clash))

    stale, owners = [], {}
    for sub in subs:
        mod = importlib.import_module(f"app.db.{sub}")
        for name in _defined(PKG / f"{sub}.py"):
            owners.setdefault(name, []).append(sub)
            if getattr(db, name, None) is not getattr(mod, name):
                stale.append(f"{sub}.{name}")
    res.ok("db.X — тот же объект, что у модуля-владельца", not stale,
           "реэкспорт смотрит не туда: " + ", ".join(stale))
    twice = sorted(f"{n}: {', '.join(o)}" for n, o in owners.items() if len(o) > 1)
    res.ok("у имени db один модуль-владелец", not twice, "; ".join(twice))
    lost = sorted(n for n in SNAPSHOT - set(STATE) if n not in owners)
    res.ok("каждое имя снимка живёт в подмодуле", not lost,
           "имя осталось в __init__ или пропало: " + ", ".join(lost))

    scanned, swapped = 0, []
    for top in ("tests", "scripts", "demo"):
        for f in sorted((ROOT / top).rglob("*.py")):
            if f.name in _GUARDS:
                continue
            scanned += 1
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                hit = [a for a in _ASSIGN.findall(line) if a not in STATE]
                if hit or _SETATTR.search(line):
                    swapped.append(f"{f.relative_to(ROOT).as_posix()}:{i}")
    res.ok("тесты и скрипты не подменяют имена db", scanned > 50 and not swapped,
           f"просмотрено файлов {scanned}; подмена через пакет не дойдёт до вызовов из "
           f"подмодулей — подменять в модуле-владельце: " + ", ".join(swapped))

    shift = tempfile.NamedTemporaryFile("w", suffix=".shift", delete=False)
    shift.write(str(400 * 86400))                        # +400 суток
    shift.close()
    try:
        env = dict(os.environ, PYTHONPATH=str(ROOT / "tests" / "fakeclock"),
                   FAKECLOCK_FILE=shift.name)
        p = subprocess.run([sys.executable, "-c", _CLOCK_CODE], cwd=BOT, env=env,
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
    finally:
        pathlib.Path(shift.name).unlink(missing_ok=True)
    rows = dict(ln.split(" ", 1) for ln in p.stdout.splitlines()
                if ln and not ln.startswith("[fakeclock]"))
    soon = datetime.now(timezone.utc) + timedelta(days=300)
    stuck = sorted(m for m, at in rows.items() if datetime.fromisoformat(at) < soon)
    res.ok("часы харнесса двигают все подмодули db",
           p.returncode == 0 and "_utcnow_iso" in rows and len(rows) >= 6 and not stuck,
           f"код {p.returncode}; подмодули с datetime: {sorted(rows)}; мимо часов: "
           f"{stuck}; {p.stderr[-300:]}")

    leaked = sorted(f"{o}.{n}" for n in STATE for o in owners.get(n, []))
    res.ok("состояние db живёт только в __init__", not leaked and
           all(n in _defined(PKG / "__init__.py") for n in STATE),
           "переприсваиваемое имя завелось в подмодуле — db.X = … его не увидит: "
           + ", ".join(leaked))
