"""Схема картотеки: DDL, миграции, версия схемы; `init` открывает файл и доводит схему, `close` закрывает."""
from __future__ import annotations

import re

import aiosqlite

from .. import db
from .conn import _execute, _fetch, _fetchval, _script, _utcnow_iso, log, Store
from .events import _backfill_activity
from .slots import (
    _slot_guard_apply, _slot_guard_startup, UQ_GUARD_STEP, UQ_ROOM_STEP,
)
from .patients import _digits, _doctor_now, _fold, phone_key
from .pimport import IMPORT_DDL
from .plink import PLINK_DDL
from .notices import NOTICE_DDL
from .waitlist import WAITLIST_DDL
from .cereri import CERERI_DDL
from .porunci import PORUNCI_DDL
from .app_people import APP_PEOPLE_DDL
from .app_phones import APP_PHONES_DDL
from .copie import COPIE_DDL, copy_unhook
from .schedule import seed
from .teeth import TEETH_HIST_SINCE


# шаги применяются по одному и пишутся в schema_meta: по базе видно, докуда она домигрирована;
# шаг без поднятия версии — мёртвый
SCHEMA_VERSION = 22


# прикус: одна запись на пациента, графа раздела 4 формы 043/e; пусто — «не записано», не «норма».
# Тот же текст — в SQLITE_CARD_SCHEMA, оба обязаны совпадать
OCLUZIE_DDL = """CREATE TABLE IF NOT EXISTS ocluzie(
  patient_id INTEGER PRIMARY KEY REFERENCES patients(id),
  angle_dr TEXT NOT NULL DEFAULT '',
  angle_st TEXT NOT NULL DEFAULT '',
  overjet TEXT NOT NULL DEFAULT '',
  overbite TEXT NOT NULL DEFAULT '',
  incrucisata TEXT NOT NULL DEFAULT '',
  deschisa TEXT NOT NULL DEFAULT '',
  mediana_mm TEXT NOT NULL DEFAULT '',
  mediana_spre TEXT NOT NULL DEFAULT '',
  nota TEXT NOT NULL DEFAULT '',
  doctor TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT
)"""

# «Rechemări»: журнал отметок обзвона по паре (пациент, услуга), только дописывается (recall.md).
# Тот же текст — в SQLITE_CARD_SCHEMA, оба обязаны совпадать
RECALL_DDL = """CREATE TABLE IF NOT EXISTS recall_marks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  service_id TEXT NOT NULL,
  cycle_appt_id INTEGER,
  result TEXT NOT NULL,
  until_date TEXT,
  actor TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
)"""
RECALL_IDX_DDL = ("CREATE INDEX IF NOT EXISTS ix_recall_pat "
                  "ON recall_marks(patient_id, service_id, id)")

# «Registre»: санитарные регистры 257/e, 502/e, 501/e без пациентов — стирание по 195 их не касается;
# журналы только дописываются, исправление — новой строкой (registre.md)
SAN_DDL = [
    """CREATE TABLE IF NOT EXISTS san_equipment(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  nr TEXT NOT NULL DEFAULT '',
  room TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL DEFAULT '{}',
  active INTEGER NOT NULL DEFAULT 1,
  sort INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS san_cycles(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ster_id INTEGER,
  ster TEXT NOT NULL,
  program TEXT NOT NULL DEFAULT '',
  pressure TEXT NOT NULL DEFAULT '',
  temp TEXT NOT NULL DEFAULT '',
  arts TEXT NOT NULL DEFAULT '[]',
  started_at TEXT NOT NULL,
  ended_at TEXT,
  chem TEXT NOT NULL DEFAULT '',
  term TEXT NOT NULL DEFAULT '',
  bio TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL,
  actor_id TEXT NOT NULL DEFAULT '',
  end_actor TEXT NOT NULL DEFAULT '',
  bio_actor TEXT NOT NULL DEFAULT '',
  bio_at TEXT,
  fixes INTEGER,
  why TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  deleted_at TEXT,
  deleted_by TEXT NOT NULL DEFAULT ''
)""",
    """CREATE TABLE IF NOT EXISTS san_cleanings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  room_id INTEGER,
  room TEXT NOT NULL,
  plan_date TEXT NOT NULL DEFAULT '',
  done_date TEXT NOT NULL,
  solution TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL,
  actor_id TEXT NOT NULL DEFAULT '',
  sup_actor TEXT NOT NULL DEFAULT '',
  sup_id TEXT NOT NULL DEFAULT '',
  sup_at TEXT,
  fixes INTEGER,
  why TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  deleted_at TEXT,
  deleted_by TEXT NOT NULL DEFAULT ''
)""",
    """CREATE TABLE IF NOT EXISTS san_uv(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lamp_id INTEGER,
  lamp TEXT NOT NULL,
  room TEXT NOT NULL DEFAULT '',
  cond TEXT NOT NULL DEFAULT '',
  on_at TEXT NOT NULL,
  off_at TEXT,
  minutes INTEGER,
  rest_hours INTEGER,
  actor TEXT NOT NULL,
  actor_id TEXT NOT NULL DEFAULT '',
  off_actor TEXT NOT NULL DEFAULT '',
  fixes INTEGER,
  why TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  deleted_at TEXT,
  deleted_by TEXT NOT NULL DEFAULT ''
)""",
    "CREATE INDEX IF NOT EXISTS ix_san_cycles_at ON san_cycles(started_at)",
    "CREATE INDEX IF NOT EXISTS ix_san_clean_at ON san_cleanings(done_date)",
    "CREATE INDEX IF NOT EXISTS ix_san_uv_at ON san_uv(lamp_id, on_at)",
]

# шаг 10: кто сделал — человек клиники (каталог «Personal»), не учётка: учётка в клинике одна на всех;
# колонки только добавляются, у старых строк '' — «cont (înreg. veche)»
SAN_PEOPLE_DDL = [
    "ALTER TABLE san_cycles ADD COLUMN doer TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE san_cycles ADD COLUMN end_doer TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE san_cleanings ADD COLUMN doer TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE san_cleanings ADD COLUMN sup_by TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE san_uv ADD COLUMN doer TEXT NOT NULL DEFAULT ''",
]

# вкладка «Google Calendar»: ключ события уникален по всей таблице — переименованный календарь вернул
# бы перенесённые события новыми; время без округления: от него считается `stamp`
GCAL_DDL = [
    """CREATE TABLE IF NOT EXISTS gcal_sources(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL DEFAULT 'ics',
  name TEXT NOT NULL DEFAULT '',
  ext_id TEXT NOT NULL DEFAULT '',
  settings TEXT NOT NULL DEFAULT '',
  loaded_at TEXT,
  loaded_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS gcal_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id INTEGER NOT NULL REFERENCES gcal_sources(id),
  ext_key TEXT NOT NULL,
  starts_at TEXT,
  minutes INTEGER NOT NULL DEFAULT 0,
  title TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  series INTEGER NOT NULL DEFAULT 0,
  gstatus TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'nou',
  why TEXT NOT NULL DEFAULT '',
  by_hand INTEGER NOT NULL DEFAULT 0,
  stamp TEXT NOT NULL DEFAULT '',
  stamp_moved TEXT NOT NULL DEFAULT '',
  appt_id INTEGER REFERENCES appointments(id),
  moved_at TEXT,
  moved_by TEXT NOT NULL DEFAULT '',
  seen_at TEXT NOT NULL,
  created_at TEXT NOT NULL
)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_gcal_key ON gcal_events(ext_key)",
    "CREATE INDEX IF NOT EXISTS ix_gcal_state ON gcal_events(state, starts_at)",
    "CREATE INDEX IF NOT EXISTS ix_gcal_appt ON gcal_events(appt_id)",
]

# заказы в лабораторию: не удаляются (только `anulat`), `nr` сквозной; `lab_events` только
# дописывается, статус и даты шапки — копия из истории (`core/lab.replay`)
LAB_DDL = [
    """CREATE TABLE IF NOT EXISTS labs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  phone TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  contact TEXT NOT NULL DEFAULT '',
  days INTEGER NOT NULL DEFAULT 7,
  workdays TEXT NOT NULL DEFAULT '12345',
  data TEXT NOT NULL DEFAULT '{}',
  active INTEGER NOT NULL DEFAULT 1,
  sort INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS lab_orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nr INTEGER NOT NULL,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  doctor_id TEXT NOT NULL DEFAULT '',
  doctor TEXT NOT NULL DEFAULT '',
  lab_id INTEGER REFERENCES labs(id),
  lab TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'trimis',
  stage INTEGER NOT NULL DEFAULT 1,
  sent_on TEXT,
  due_on TEXT,
  received_on TEXT,
  done_on TEXT,
  appointment_id INTEGER,
  urgent INTEGER NOT NULL DEFAULT 0,
  impression TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  cur TEXT NOT NULL DEFAULT '',
  cur_amount INTEGER,
  rate TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL DEFAULT '{}',
  actor TEXT NOT NULL DEFAULT '',
  actor_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS lab_order_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL REFERENCES lab_orders(id),
  sort INTEGER NOT NULL DEFAULT 0,
  plan_item_id INTEGER,
  service_id TEXT,
  work TEXT NOT NULL,
  material TEXT NOT NULL DEFAULT '',
  shade TEXT NOT NULL DEFAULT '',
  teeth TEXT NOT NULL DEFAULT '',
  qty INTEGER NOT NULL DEFAULT 1,
  grp INTEGER,
  price_bani INTEGER,
  status TEXT
)""",
    """CREATE TABLE IF NOT EXISTS lab_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL REFERENCES lab_orders(id),
  item_id INTEGER,
  kind TEXT NOT NULL,
  on_date TEXT,
  due_on TEXT,
  cause TEXT NOT NULL DEFAULT '',
  payer TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL DEFAULT '{}',
  actor TEXT NOT NULL DEFAULT '',
  actor_id TEXT NOT NULL DEFAULT '',
  doer TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_lab_nr ON lab_orders(nr)",
    "CREATE INDEX IF NOT EXISTS ix_lab_patient ON lab_orders(patient_id)",
    "CREATE INDEX IF NOT EXISTS ix_lab_status ON lab_orders(status, due_on)",
    "CREATE INDEX IF NOT EXISTS ix_lab_items_order ON lab_order_items(order_id)",
    "CREATE INDEX IF NOT EXISTS ix_lab_items_plan ON lab_order_items(plan_item_id)",
    "CREATE INDEX IF NOT EXISTS ix_lab_events_order ON lab_events(order_id, at)",
]

# склад: остаток не хранится — он сумма журнала `stock_moves`, который только дописывается;
# количества — тысячные (`*_milli`), деньги — бани, `cost_bani` NULL — сумма не внесена, не ноль
STOCK_DDL = [
    """CREATE TABLE IF NOT EXISTS stock_suppliers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  idno TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL DEFAULT '{}',
  active INTEGER NOT NULL DEFAULT 1,
  import_doc INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS stock_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL,
  pack_name TEXT NOT NULL DEFAULT '',
  pack_qty_milli INTEGER NOT NULL DEFAULT 1000,
  min_milli INTEGER,
  costly INTEGER NOT NULL DEFAULT 0,
  track_expiry INTEGER NOT NULL DEFAULT 0,
  bulk INTEGER NOT NULL DEFAULT 0,
  supplier_id INTEGER REFERENCES stock_suppliers(id),
  note TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL DEFAULT '{}',
  active INTEGER NOT NULL DEFAULT 1,
  sort INTEGER NOT NULL DEFAULT 0,
  ordered_at TEXT,
  ordered_by TEXT NOT NULL DEFAULT '',
  import_doc INTEGER,
  deleted_at TEXT,
  deleted_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS stock_docs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  nr TEXT NOT NULL DEFAULT '',
  doc_date TEXT,
  supplier_id INTEGER REFERENCES stock_suppliers(id),
  supplier TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'ciorna',
  no_sums INTEGER NOT NULL DEFAULT 0,
  total_bani INTEGER,
  cur TEXT NOT NULL DEFAULT '',
  cur_amount INTEGER,
  rate TEXT NOT NULL DEFAULT '',
  document_id INTEGER,
  fingerprint TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  data TEXT NOT NULL DEFAULT '{}',
  actor TEXT NOT NULL DEFAULT '',
  actor_id TEXT NOT NULL DEFAULT '',
  closed_at TEXT,
  closed_by TEXT NOT NULL DEFAULT '',
  undone_at TEXT,
  undone_by TEXT NOT NULL DEFAULT '',
  why TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS stock_doc_lines(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doc_id INTEGER NOT NULL REFERENCES stock_docs(id),
  sort INTEGER NOT NULL DEFAULT 0,
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  qty_milli INTEGER,
  prog_milli INTEGER,
  cost_bani INTEGER,
  lot TEXT NOT NULL DEFAULT '',
  expiry TEXT,
  note TEXT NOT NULL DEFAULT ''
)""",
    """CREATE TABLE IF NOT EXISTS stock_moves(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  kind TEXT NOT NULL,
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  item_name TEXT NOT NULL,
  qty_milli INTEGER NOT NULL,
  cost_bani INTEGER,
  place TEXT NOT NULL DEFAULT '',
  doc_id INTEGER REFERENCES stock_docs(id),
  line_id INTEGER,
  lot TEXT NOT NULL DEFAULT '',
  expiry TEXT,
  patient_id INTEGER REFERENCES patients(id),
  appointment_id INTEGER,
  plan_item_id INTEGER,
  service_id TEXT,
  doctor_id TEXT NOT NULL DEFAULT '',
  doctor TEXT NOT NULL DEFAULT '',
  supplier TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'manual',
  reason TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL DEFAULT '',
  actor_id TEXT NOT NULL DEFAULT '',
  doer TEXT NOT NULL DEFAULT '',
  fixes INTEGER,
  why TEXT NOT NULL DEFAULT '',
  deleted_at TEXT,
  deleted_by TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
)""",
    # техкарта услуги: ключ — `clinic.json › services[].id`, строка — id материала
    """CREATE TABLE IF NOT EXISTS service_materials(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  service_id TEXT NOT NULL,
  item_id INTEGER NOT NULL REFERENCES stock_items(id),
  qty_milli INTEGER NOT NULL,
  sort INTEGER NOT NULL DEFAULT 0,
  optional INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT
)""",
    # «Fără materiale» у позиции плана — до следующего finalizat; не журнал
    """CREATE TABLE IF NOT EXISTS stock_plan_marks(
  plan_item_id INTEGER PRIMARY KEY REFERENCES plan_items(id),
  state TEXT NOT NULL DEFAULT 'fara',
  marked_at TEXT NOT NULL,
  actor TEXT NOT NULL DEFAULT ''
)""",
    "CREATE INDEX IF NOT EXISTS ix_stock_tc_service ON service_materials(service_id, sort)",
    "CREATE INDEX IF NOT EXISTS ix_stock_tc_item ON service_materials(item_id)",
    "CREATE INDEX IF NOT EXISTS ix_stock_moves_item ON stock_moves(item_id, place)",
    "CREATE INDEX IF NOT EXISTS ix_stock_moves_at ON stock_moves(at)",
    "CREATE INDEX IF NOT EXISTS ix_stock_moves_doc ON stock_moves(doc_id)",
    "CREATE INDEX IF NOT EXISTS ix_stock_moves_fixes ON stock_moves(fixes)",
    "CREATE INDEX IF NOT EXISTS ix_stock_moves_patient ON stock_moves(patient_id)",
    "CREATE INDEX IF NOT EXISTS ix_stock_moves_appt ON stock_moves(appointment_id)",
    "CREATE INDEX IF NOT EXISTS ix_stock_moves_plan ON stock_moves(plan_item_id)",
    "CREATE INDEX IF NOT EXISTS ix_stock_lines_doc ON stock_doc_lines(doc_id)",
    "CREATE INDEX IF NOT EXISTS ix_stock_docs_kind ON stock_docs(kind, status)",
]

# отправленное в календари врачей: строка живёт дольше записи — событие у Google убирает следующая
# сверка, поэтому без ссылки на appointments и не в списках стирания (doctors-gcal-sync.md)
GDOC_DDL = [
    """CREATE TABLE IF NOT EXISTS gdoc_sent(
  doctor_id TEXT NOT NULL,
  appt_id INTEGER NOT NULL,
  event_id TEXT NOT NULL,
  epoch INTEGER NOT NULL DEFAULT 1,
  gen INTEGER NOT NULL DEFAULT 0,
  stamp TEXT NOT NULL DEFAULT '',
  cal_id TEXT NOT NULL DEFAULT '',
  starts_at TEXT,
  sent_at TEXT NOT NULL,
  PRIMARY KEY (doctor_id, appt_id)
)""",
    "CREATE INDEX IF NOT EXISTS ix_gdoc_sent_start ON gdoc_sent(doctor_id, starts_at)",
]

# бронь часа с телефона клиники: номер посылки, учётка и имя сотрудника на тот момент
REZ_DDL = [
    "ALTER TABLE appointments ADD COLUMN rez_id TEXT",
    "ALTER TABLE appointments ADD COLUMN rez_by TEXT",
    "ALTER TABLE appointments ADD COLUMN rez_name TEXT",
    # имя без `uq_`: по нему сторож слотов узнаёт свои индексы
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_appt_rez ON appointments(rez_id) WHERE rez_id IS NOT NULL",
]

# не индекс по `dp_phone(phone)`: копию зашифрованной базы снимает соединение без наших функций
TEL_KEY_DDL = ["ALTER TABLE patients ADD COLUMN tel_key TEXT",
               "CREATE INDEX IF NOT EXISTS ix_patients_tel ON patients(tel_key)"]
# пустой номер — NULL: с '' все фиши без телефона совпали бы между собой
TEL_KEY_FILL = ("UPDATE patients SET tel_key = NULLIF(dp_phone(phone), '') "
                "WHERE tel_key IS NOT NULLIF(dp_phone(phone), '')")
TEL_KEY_TRIGGERS = {name: f"""CREATE TRIGGER {name} AFTER {event} ON patients
WHEN NEW.tel_key IS NOT NULLIF(dp_phone(NEW.phone), '')
BEGIN UPDATE patients SET tel_key = NULLIF(dp_phone(NEW.phone), '') WHERE id = NEW.id; END"""
                    for name, event in (("tr_patients_tel_ins", "INSERT"), ("tr_patients_tel_upd", "UPDATE OF phone"))}


MIGRATIONS = {
    # 1: индексы под горячие пути — день, история пациента, свежие записи, карточка
    1: [
        "CREATE INDEX IF NOT EXISTS ix_appt_starts ON appointments(starts_at)",
        "CREATE INDEX IF NOT EXISTS ix_appt_patient ON appointments(patient_id, starts_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_appt_created ON appointments(created_at DESC)",
        "CREATE INDEX IF NOT EXISTS ix_plan_patient ON plan_items(patient_id)",
        "CREATE INDEX IF NOT EXISTS ix_doc_patient ON documents(patient_id)",
    ],
    # 2 и 3 пусты: оба клали уникальные индексы слота и роняли старт на противоречащих им данных —
    # у этих индексов один владелец, _slot_guard_apply. Ключи остаются: версия схемы = последний шаг
    2: [],
    3: [],
    # 4: 'waiting' в предикатах uq-индексов — делает _slot_guard_apply (UQ_GUARD_STEP); список пуст, но
    # исполняется. Ключ — число: сторож раскладки читает ast и видит только литералы
    4: [],
    # 5: «în tratament» из состояния — в отметку (TOOTH_MARKS): иначе такие зубы показались бы «Sănătos»,
    # и на 043/e тоже. Шаг меняет данные — неудача роняет старт
    5: ["UPDATE teeth SET marks = 'tratament', state = 'ok' "
        "WHERE state = 'tratament'"],
    # 6: базовый снимок карты и метка начала истории — делает `_teeth_hist_base`: время — `_utcnow_iso`,
    # как у записей зубов, а SQL-шаг параметров не берёт; список пуст, но исполняется
    6: [],
    # 7: таблица прикуса; тот же DDL — в SQLITE_CARD_SCHEMA, здесь — веха в schema_meta
    7: [OCLUZIE_DDL],
    # 8: журнал обзвона «Rechemări» и индекс по паре; тот же DDL — в SQLITE_CARD_SCHEMA
    8: [RECALL_DDL, RECALL_IDX_DDL],
    # 9: санитарные регистры — каталог и три журнала
    9: SAN_DDL,
    # 10: кто сделал — человек, не учётка
    10: SAN_PEOPLE_DDL,
    # 11: кабинет в ключе индексов врача — делает _slot_guard_apply (UQ_ROOM_STEP), как шаг 4
    11: [],
    # 12: таблицы вкладки «Google Calendar»
    12: GCAL_DDL,
    # 13: заказы в лабораторию
    13: LAB_DDL,
    # 14: склад материалов
    14: STOCK_DDL,
    # 15: отправленное в календари врачей
    15: GDOC_DDL,
    # 16: колонки брони часа и уникальный номер посылки
    16: REZ_DDL,
    # 17: заявки пациентов из приложения
    17: CERERI_DDL,
    # 18: телефоны клиники, с которых бронируют часы
    18: APP_PHONES_DDL,
    19: TEL_KEY_DDL,
    # 20: журнал пометок и состояние копии для телефона; триггеры — не шагом, их ставит core/app_copy
    20: COPIE_DDL,
    # 21: люди с телефоном и чей телефон
    21: APP_PEOPLE_DDL,
    # 22: поручения с телефонов сотрудников
    22: PORUNCI_DDL,
}
# строгий, в отличие от UQ_GUARD_STEP: меняет данные, недописанный снимок версию не пишет
TEETH_HIST_STEP = 6
# карточка пациента: алерты, формула FDI, план лечения, документы и прочие медзаписи
SQLITE_CARD_SCHEMA = """
CREATE TABLE IF NOT EXISTS patient_alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  kind TEXT NOT NULL DEFAULT 'warning',
  text TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS teeth(
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  tooth INTEGER NOT NULL,
  state TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  PRIMARY KEY(patient_id, tooth)
);
CREATE TABLE IF NOT EXISTS plan_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  tooth INTEGER,
  procedure TEXT NOT NULL,
  doctor TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'planificat',
  price_mdl INTEGER,
  created_at TEXT NOT NULL,
  done_at TEXT
);
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  filename TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  size INTEGER NOT NULL,
  mime TEXT NOT NULL DEFAULT '',
  uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER REFERENCES patients(id),
  at TEXT NOT NULL,
  actor TEXT NOT NULL DEFAULT 'recepție',
  kind TEXT NOT NULL,
  tooth INTEGER,
  text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_act_patient ON activity(patient_id, at DESC);
CREATE INDEX IF NOT EXISTS ix_act_tooth ON activity(patient_id, tooth, at DESC);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  amount_mdl INTEGER NOT NULL,
  method TEXT NOT NULL DEFAULT 'numerar',
  note TEXT NOT NULL DEFAULT '',
  taken_by TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_pay_patient ON payments(patient_id, at DESC);
CREATE INDEX IF NOT EXISTS ix_pay_at ON payments(at DESC);
-- Дневник визита (consultația): запись приёма 1:1 к appointments — будущая
-- дневниковая часть формы 043/e. doctor — снапшот имени на момент приёма.
CREATE TABLE IF NOT EXISTS visit_records(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointments(id),
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  doctor TEXT NOT NULL DEFAULT '',
  acuze TEXT NOT NULL DEFAULT '',
  examen TEXT NOT NULL DEFAULT '',
  diagnostic TEXT NOT NULL DEFAULT '',
  tratament TEXT NOT NULL DEFAULT '',
  recomandari TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_visit_patient ON visit_records(patient_id);
-- Анамнез: опросник «до кресла», один на пациента. Заполняет раздел 2 формы
-- 043/e. flags — отмеченные состояния одной строкой ('diabet,hepatita'),
-- чтобы добавление вопроса не требовало миграции у клиники.
CREATE TABLE IF NOT EXISTS anamneza(
  patient_id INTEGER PRIMARY KEY REFERENCES patients(id),
  flags TEXT NOT NULL DEFAULT '',
  boli TEXT NOT NULL DEFAULT '',
  medicamente TEXT NOT NULL DEFAULT '',
  alergii TEXT NOT NULL DEFAULT '',
  anestezie TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT
);
-- Прикус (26.10, «Ocluzia» 043/e): одна запись на пациента, как anamneza.
-- Тот же текст стоит в OCLUZIE_DDL (шаг миграции 7); менять оба.
CREATE TABLE IF NOT EXISTS ocluzie(
  patient_id INTEGER PRIMARY KEY REFERENCES patients(id),
  angle_dr TEXT NOT NULL DEFAULT '',
  angle_st TEXT NOT NULL DEFAULT '',
  overjet TEXT NOT NULL DEFAULT '',
  overbite TEXT NOT NULL DEFAULT '',
  incrucisata TEXT NOT NULL DEFAULT '',
  deschisa TEXT NOT NULL DEFAULT '',
  mediana_mm TEXT NOT NULL DEFAULT '',
  mediana_spre TEXT NOT NULL DEFAULT '',
  nota TEXT NOT NULL DEFAULT '',
  doctor TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT
);
-- «Rechemări» (29.10): журнал отметок обзвона по паре пациент–услуга.
-- Тот же текст стоит в RECALL_DDL / RECALL_IDX_DDL (шаг миграции 8); менять оба.
CREATE TABLE IF NOT EXISTS recall_marks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  service_id TEXT NOT NULL,
  cycle_appt_id INTEGER,
  result TEXT NOT NULL,
  until_date TEXT,
  actor TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_recall_pat ON recall_marks(patient_id, service_id, id);
-- Мост (punte, 08-21, просьба пилота): конструкция ПОВЕРХ зубов, своя строка.
-- teeth — «47:stalp,46:corp,…» в порядке дуги (канон и разбор — teeth_svg,
-- роль у КАЖДОГО зуба: опора бывает и в середине); material — подпись под
-- скобкой («zirconiu» и т.п.); doctor — снапшот имени, как у teeth/plan_items.
CREATE TABLE IF NOT EXISTS bridges(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  teeth TEXT NOT NULL,
  material TEXT NOT NULL DEFAULT '',
  doctor TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
-- История зуба СОСТОЯНИЯМИ («сравнить с визитом», волна 2 одонтограммы, 25.10):
-- строка на каждую запись зуба — каким он стал (`_put_tooth`, тот же `at`, что
-- teeth.updated_at), state NULL — строки зуба нет (здоров). Летопись хранит
-- СЛОВА, по ней прошлую карту не собрать; эта таблица копится с шага 6, а он
-- кладёт базовый снимок (`src` 'base') и метку начала `teeth_hist_since`.
-- Уникальных индексов нет и не надо: таблица только дописывается, и падать
-- на данных клиники ей нечему.
CREATE TABLE IF NOT EXISTS teeth_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  tooth INTEGER NOT NULL,
  at TEXT NOT NULL,
  state TEXT,
  note TEXT NOT NULL DEFAULT '',
  doctor TEXT NOT NULL DEFAULT '',
  surfaces TEXT NOT NULL DEFAULT '',
  surface_states TEXT NOT NULL DEFAULT '',
  marks TEXT NOT NULL DEFAULT '',
  src TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_teeth_hist ON teeth_history(patient_id, at);
-- Снятые мосты (25.10): `delete_bridge` переносит строку сюда, а не теряет —
-- иначе карта «на визит» рисовала бы без моста, который тогда стоял.
-- `bridge_id` — id прежней строки bridges (свой id — чтобы вставке нечему
-- было противоречить).
CREATE TABLE IF NOT EXISTS bridges_removed(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bridge_id INTEGER NOT NULL,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  teeth TEXT NOT NULL,
  material TEXT NOT NULL DEFAULT '',
  doctor TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  removed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_bridges_removed ON bridges_removed(patient_id);
-- Пародонтограмма: ОСМОТР целиком, а не «текущее состояние зуба». Смысл карты
-- пародонта — сравнение во времени (было 5 мм, стало 3), поэтому единица
-- хранения — датированный осмотр, а строки зубов принадлежат ему.
CREATE TABLE IF NOT EXISTS perio_exams(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  doctor TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS perio_teeth(
  exam_id INTEGER NOT NULL REFERENCES perio_exams(id) ON DELETE CASCADE,
  tooth INTEGER NOT NULL,
  pd TEXT NOT NULL DEFAULT '',
  rec TEXT NOT NULL DEFAULT '',
  bop TEXT NOT NULL DEFAULT '000000',
  mob INTEGER NOT NULL DEFAULT 0,
  furc INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (exam_id, tooth)
);
CREATE INDEX IF NOT EXISTS ix_perio_patient ON perio_exams(patient_id, created_at DESC);
-- Звонок-подтверждение визита регистратурой (01.10, список «De confirmat» на
-- главной): одна строка на визит — дозвонились / не отвечает, кто и когда.
CREATE TABLE IF NOT EXISTS appt_calls(
  appointment_id INTEGER PRIMARY KEY REFERENCES appointments(id),
  result TEXT NOT NULL,
  actor TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schema_meta(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
-- SMS-пакет (S5, 16.10; docs/dentpilot-2/sms.md › «Программа»): одно
-- напоминание — одна строка. Номер и текст живут ЗДЕСЬ, у клиники, — сервер
-- их не хранит. `idem` — ключ повтора `appt:{id}:{kind}:{starts_at}`: перенос
-- даёт новый ключ, повтор после обрыва — тот же, и вторую SMS сервер не шлёт.
-- `until_at` — конец окна отправки: текст «maine» после него стал бы неправдой.
-- Флаги Telegram (`reminded_day`/`reminded_2h`) здесь не участвуют.
CREATE TABLE IF NOT EXISTS sms_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  appt_id INTEGER REFERENCES appointments(id),
  patient_id INTEGER REFERENCES patients(id),
  kind TEXT NOT NULL,
  phone TEXT NOT NULL,
  text TEXT NOT NULL,
  segments INTEGER NOT NULL DEFAULT 1,
  idem TEXT NOT NULL UNIQUE,
  cloud_id INTEGER,
  state TEXT NOT NULL,
  error TEXT NOT NULL DEFAULT '',
  until_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  state_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sms_appt ON sms_log(appt_id);
CREATE INDEX IF NOT EXISTS ix_sms_state ON sms_log(state, created_at);
"""

# Аддитивные колонки SQLite (нет ADD COLUMN IF NOT EXISTS) — по одной с игнором
# «duplicate column»; всё остальное поднимаем наверх, чтобы не терять молча.
SQLITE_EXTRA_COLS = [
    # чем подтверждён визит: '' — звонок регистратуры, 'sms' — пациент нажал ссылку
    # из напоминания (Premium). Строка на визит одна, действует последняя отметка
    ("appt_calls", "via TEXT NOT NULL DEFAULT ''"),
    ("documents", "category TEXT NOT NULL DEFAULT 'alt'"),
    # стабильные ключи; doctor/service остаются снимками имени на момент записи —
    # история и напоминания показывают то, что называли
    ("appointments", "doctor_id TEXT"),
    ("appointments", "service_id TEXT"),
    # длительность визита в минутах; NULL — легаси-строка = 60
    ("appointments", "duration_min INTEGER"),
    # срок позиции плана (ISO-дата) и врач-автор состояния зуба
    ("plan_items", "due_date TEXT"),
    ("teeth", "doctor TEXT NOT NULL DEFAULT ''"),
    # дневник визита: на каком приёме позиция плана была выполнена
    ("plan_items", "appointment_id INTEGER"),
    # отказ пациента от процедуры: ст.13(5) Legea 263/2005 требует, чтобы отказ
    # ОСТАЛСЯ в меддокументации с указанием возможных последствий, а не исчез
    ("plan_items", "refuz_motiv TEXT NOT NULL DEFAULT ''"),
    # поверхности зуба (M/O/D/V/L) одной строкой: у состояния зуба их может быть
    # несколько сразу («MOD»), но состояние остаётся ОДНО на зуб
    ("teeth", "surfaces TEXT NOT NULL DEFAULT ''"),
    # разные состояния поверхностей («M:carie,O:obturatie»); пустая колонка значит то же, что прежняя
    # пара state+surfaces (teeth_svg.surface_map), — переносить нечего
    ("teeth", "surface_states TEXT NOT NULL DEFAULT ''"),
    # отметки поверх находки (teeth_svg.TOOTH_MARKS) списком в строке; перевод «în tratament» из
    # состояния в отметку — шаг 5
    ("teeth", "marks TEXT NOT NULL DEFAULT ''"),
    # штампы конвейера приёма — «пришёл» и «зашёл в кабинет»; разница — ожидание в приёмной
    ("appointments", "waiting_at TEXT"),
    ("appointments", "arrived_at TEXT"),
    # 1 — длительность задана руками, смена процедуры её не трогает; признак, а не сравнение с услугой:
    # длительность услуги в настройках меняют
    ("appointments", "duration_set INTEGER NOT NULL DEFAULT 0"),
    # Кабинет записи: ключ и снимок имени. NULL = кабинет врача по умолчанию,
    # поэтому старые записи не дозаполняются.
    ("appointments", "room_id TEXT"),
    ("appointments", "room TEXT NOT NULL DEFAULT ''"),
    # Позиция плана: ключ услуги прайса и врача рядом со снимками procedure/doctor.
    # NULL — свободный текст или позиция старше колонки; догадкой не дозаполняются.
    ("plan_items", "service_id TEXT"),
    ("plan_items", "doctor_id TEXT"),
    # Когда позицию плана правили. NULL — не правили; по нему согласие к плану,
    # подписанное раньше правки, перестаёт покрывать план.
    ("plan_items", "edited_at TEXT"),
    # Визит, поставленный импортом пациентов из файла: `patient_imports.id` и отпечаток записи в
    # момент постановки. Отмена импорта убирает только визит, чей отпечаток не изменился (никто
    # не переносил, не менял статус, процедуру, кабинет, комментарий). NULL — поставлен не импортом.
    ("appointments", "import_id INTEGER"),
    ("appointments", "import_sig TEXT"),
    # 1 — без SMS-напоминания: визит из файла, импорт с выключенной галочкой SMS. Согласие самого
    # пациента (`patients.sms_off`) не трогается, его визиты, поставленные руками, напоминание получают.
    ("appointments", "sms_skip INTEGER NOT NULL DEFAULT 0"),
    # Счётчики визитов импорта: поставлено (из них прошлых — в истории), не поставлено, снято отменой.
    ("patient_imports", "visits INTEGER NOT NULL DEFAULT 0"),
    ("patient_imports", "visits_past INTEGER NOT NULL DEFAULT 0"),
    ("patient_imports", "visits_skipped INTEGER NOT NULL DEFAULT 0"),
    ("patient_imports", "visits_removed INTEGER NOT NULL DEFAULT 0"),
    # бронь часа: телефон, с которого поставлена, и «врач час», куда её ставили сначала — по нему видно перенос
    ("appointments", "rez_tel TEXT"),
    ("appointments", "rez_was TEXT"),
    # «Vrea mai devreme»: когда поставили (по нему очередь на место; NULL — не стоит) и кто;
    # `earlier_gone` — как галочка снялась сама при переносе раньше (JSON: с какого начала,
    # кто и когда), чтобы окно визита сказало это словом. Отмена и завершение галочку не
    # стирают: «Redeschide» возвращает её в силу
    ("appointments", "earlier_at TEXT"),
    ("appointments", "earlier_by TEXT NOT NULL DEFAULT ''"),
    ("appointments", "earlier_gone TEXT NOT NULL DEFAULT ''"),
    # кто отменил ('pacient' / 'clinica') и когда клиника узнала; NULL у отмен старше колонок — «неизвестно»,
    # не «клиника»: в счёт поздних отмен идёт только известное
    ("appointments", "cancel_by TEXT"),
    ("appointments", "cancelled_at TEXT"),
    # когда нажали «Finalizat»; NULL — визиты до колонки и визит с бумаги: время закрытия у них неизвестно
    ("appointments", "done_at TEXT"),
    # SMS о месте (Premium): сколько волн ушло и когда последняя, когда шаг таймера пошлёт
    # следующую (пауза, утро рабочего дня, «Trimite acum») и почему SMS по месту не идёт —
    # строка стойке пишет час из сохранённого, а не из «сейчас»
    ("slot_offers", "wave INTEGER NOT NULL DEFAULT 0"),
    ("slot_offers", "wave_at TEXT"),
    ("slot_offers", "send_at TEXT"),
    ("slot_offers", "hold TEXT NOT NULL DEFAULT ''"),
    # приглашение по SMS: волна (0 — без SMS, стойка), код ссылки, номер нажатия сервера (по
    # нему «кто первый») и время нажатия
    ("slot_invites", "wave INTEGER NOT NULL DEFAULT 0"),
    ("slot_invites", "code TEXT"),
    ("slot_invites", "seq INTEGER NOT NULL DEFAULT 0"),
    ("slot_invites", "pressed_at TEXT"),
]

# колонки переноса из Google; таблицу создаёт шаг 12, а SQLITE_EXTRA_COLS идут до шагов —
# поэтому отдельно и после `_migrate`
SQLITE_GCAL_COLS = [
    "moved_how TEXT NOT NULL DEFAULT ''",
    "move_key TEXT NOT NULL DEFAULT ''",
    "move_pid INTEGER",
    "appt_sig TEXT NOT NULL DEFAULT ''",
    "auto_why TEXT NOT NULL DEFAULT ''",
    "ack TEXT NOT NULL DEFAULT ''",
]

# полный профиль пациента, все поля необязательны: клиника может вести только имя и телефон
SQLITE_PATIENT_COLS = [
    "birth_date TEXT", "gender TEXT", "idnp TEXT", "email TEXT", "address TEXT",
    "insurance TEXT", "primary_doctor TEXT", "file_no TEXT", "notes TEXT",
    "archived INTEGER NOT NULL DEFAULT 0",
    # «Fără remindere SMS»: лист на стойке обещает «puteți renunța oricând, la recepție»,
    # цикл SMS такого пациента обходит
    "sms_off INTEGER NOT NULL DEFAULT 0",
    # согласие на маркетинг из листа 195: NULL — не спрашивали, 1 — DA, 0 — NU; `mkt_src` —
    # `ecran` (подпись на экране) или `manual` (бумажный лист)
    "mkt_ok INTEGER", "mkt_at TEXT", "mkt_src TEXT",
    # patient_imports.id; NULL — заведена руками
    "import_id INTEGER",
]

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS patients(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_key TEXT UNIQUE NOT NULL,
  name TEXT,
  phone TEXT,
  lang TEXT NOT NULL DEFAULT 'ro',
  birth_year INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appointments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  patient_id INTEGER REFERENCES patients(id),
  service TEXT NOT NULL,
  doctor TEXT NOT NULL,
  starts_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'confirmed',
  source TEXT NOT NULL DEFAULT 'bot',
  reminded_day INTEGER NOT NULL DEFAULT 0,
  reminded_2h INTEGER NOT NULL DEFAULT 0,
  comment TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
-- ВНИМАНИЕ: уникальных индексов слота здесь НЕТ намеренно (08-16). У них ОДИН
-- владелец — _slot_guard_apply, и он единственный, кто перед CREATE UNIQUE
-- INDEX спрашивает ДАННЫЕ. Эта схема исполняется при КАЖДОМ старте и ДО
-- миграций: оставленный тут CREATE падал бы у клиники с двойной бронью раньше,
-- чем сторож успеет хоть что-то сделать, и программа не открывалась бы вовсе.
"""


# ---------- init ----------

async def _schema_version() -> int:
    try:
        v = await _fetchval("SELECT value FROM schema_meta WHERE key = 'version'")
        return int(v) if v is not None else 0
    except Exception as e:  # noqa: BLE001 — обычно «таблицы ещё нет» = версия 0
        log.warning("schema_meta read failed (treating as v0): %r", e)
        return 0


async def _set_schema_version(v: int) -> None:
    await _execute(
        """INSERT INTO schema_meta(key, value) VALUES('version', ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
        str(v),
    )


async def _teeth_hist_base() -> None:
    """Шаг 6: базовый снимок teeth в teeth_history и метка `teeth_hist_since` одной транзакцией, идемпотентно."""
    # _fetchval, не get_meta: «метки не прочитали» ≠ «метки нет» — второй снимок лёг бы молча
    if await _fetchval("SELECT value FROM schema_meta WHERE key = ?", TEETH_HIST_SINCE):
        return
    at = _utcnow_iso()
    try:
        # датирован последней записью зуба, но не позже метки: строка «из будущего» (часы шагали
        # назад) иначе выпала бы из карты между меткой и своей датой — зуб показался бы здоровым
        await db._CONN.execute(
            """INSERT INTO teeth_history(patient_id, tooth, at, state, note, doctor,
                                         surfaces, surface_states, marks, src)
               SELECT patient_id, tooth, MIN(updated_at, ?), state, note, doctor,
                      surfaces, surface_states, marks, 'base' FROM teeth""", (at,))
        await db._CONN.execute("INSERT INTO schema_meta(key, value) VALUES(?, ?)",
                            (TEETH_HIST_SINCE, at))
        await db._CONN.commit()
    except Exception:
        await db._CONN.rollback()
        raise


_ADD_COLUMN = re.compile(r"\s*ALTER\s+TABLE\s+\S+\s+ADD\s+(?:COLUMN\s+)?\S", re.I)


def _already_added(sql: str, err: BaseException) -> bool:
    """Оператор шага — ADD COLUMN, а отказ — «колонка уже есть». Только это;
    залоченная база, I/O, опечатка в DDL поднимаются как были."""
    return bool(_ADD_COLUMN.match(sql)) and "duplicate column" in str(err).lower()


async def _tel_keys() -> None:
    """Триггеры номера и пересчёт разошедшихся `tel_key` — при каждом старте."""
    # в шаге схемы нельзя: обрыв после записи версии оставил бы фиши без номера навсегда
    have = {r["name"]: r["sql"] for r in await _fetch(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'patients'")}
    steps = [(sql, ()) for name, ddl in TEL_KEY_TRIGGERS.items() if have.get(name) != ddl
             for sql in (f"DROP TRIGGER IF EXISTS {name}", ddl)]
    await _script(steps)
    try:
        await _execute(TEL_KEY_FILL)
    except db._SQ.OperationalError as e:
        if not _bad_text(e):
            raise
        # испорченный текст одной фиши не должен останавливать программу: считаем по одной
        for r in await _fetch("SELECT id FROM patients"):
            try:
                await _execute(f"{TEL_KEY_FILL} AND id = ?", r["id"])
            except db._SQ.OperationalError as err:
                if not _bad_text(err):
                    raise
                log.error("patient %s: phone is unreadable, not found by phone", r["id"])


def _bad_text(err: BaseException) -> bool:
    return "user-defined function" in str(err)


async def _migrate() -> None:
    """Пошаговые миграции: каждый шаг применяется один раз и фиксируется."""
    have = await _schema_version()
    if have >= SCHEMA_VERSION:
        return
    steps = MIGRATIONS
    for v in range(have + 1, SCHEMA_VERSION + 1):
        if v not in steps:
            # забытый список SQL = молчаливый no-op с записанной версией; лучше упасть
            raise RuntimeError(f"missing migration step {v} for "
                               f"{'sqlite'}")
        if v in (UQ_GUARD_STEP, UQ_ROOM_STEP):
            # страховочный индекс упирается в живые записи клиники — этот шаг старт не роняет
            await _slot_guard_apply()
        if v == TEETH_HIST_STEP:
            # строгий: исключение роняет старт, версия остаётся прежней
            await _teeth_hist_base()
        # список исполняется всегда, и у шагов сторожа: пропущенный, он молча не выполнил бы
        # дописанный оператор, а версия записалась бы
        if steps[v]:
            for sql in steps[v]:
                try:
                    await db._CONN.execute(sql)
                except db._SQ.OperationalError as e:
                    if not _already_added(sql, e):
                        raise
            await db._CONN.commit()
        await _set_schema_version(v)
    log.warning("DB migrated %s -> %s", have, SCHEMA_VERSION)


def _sqlite_driver(path: str):
    """(модуль DBAPI, функция открытия) картотеки: sqlcipher3 при ключе, иначе sqlite3 — решает ключ, не флаг."""
    # импорт здесь, а не в шапке: core.storage тянет за собой db, и на уровне
    # модуля это замкнуло бы круг
    from ..core import dbkey

    key = dbkey.load()
    if key is None:
        if dbkey.enabled():
            # Ключ ЕСТЬ, но не читается: чужая учётка Windows или новый ПК.
            # Открывать базу штатным sqlite3 нельзя — он увидит мусор и решит,
            # что файл битый, а «битая база» толкает на восстановление из
            # бэкапа поверх целых данных. Падаем внятно.
            raise RuntimeError(
                "cheia bazei de date nu poate fi citită pe acest cont Windows "
                "— folosiți foaia de recuperare (Setări › Securitate)")
        import sqlite3
        return sqlite3, lambda: sqlite3.connect(path)

    import sqlcipher3.dbapi2 as sqlcipher
    pragma = dbkey.pragma_value(key)

    def _open():
        con = sqlcipher.connect(path)
        # первой операцией соединения: иначе чужой запрос успеет раньше — «file is not a database»
        con.execute(f"PRAGMA key = {pragma}")
        return con

    return sqlcipher, _open


async def _opened(kind, connector):
    """Соединение картотеки: свои функции и внешние ключи — у каждого, иначе одна дверь видела бы две разные базы."""
    con = await kind(connector, 64)
    con.row_factory = db._SQ.Row
    # та же свёртка диакритики и те же цифры, которыми Python разбирает запрос: иначе «Bălan» запроса и картотеки — разные люди
    await con.create_function("dp_fold", 1, _fold, deterministic=True)
    await con.create_function("dp_digits", 1, _digits, deterministic=True)
    # тот же вид номера, по которому запись журнала находит фишу (`_patient_ids_by_digits`)
    await con.create_function("dp_phone", 1, phone_key, deterministic=True)
    await con.create_function("dp_doctor", 2, _doctor_now)
    await con.execute("PRAGMA foreign_keys=ON")
    return con


async def init(seed_rows: list | None = None) -> None:
    from .. import paths            # один разборщик $DATABASE_URL на проект
    path = str(paths.db_file())
    # локальное имя `sqlite3` — не описка: except ниже обязаны смотреть на драйвер,
    # которым база открыта
    sqlite3, connector = _sqlite_driver(path)
    db._SQ = sqlite3
    db._CONN = await _opened(Store, connector)

    async def second():
        con = await _opened(aiosqlite.Connection, connector)
        # транзакцией поручения управляет оно само, а не драйвер
        await con._execute(setattr, con._conn, "isolation_level", None)
        return con
    db._CONN.opener = second
    await db._CONN.execute("PRAGMA journal_mode=WAL")
    # до любого шага схемы; обратно их ставит `app_copy.startup`, если копия включена
    await copy_unhook()
    await db._CONN.executescript(SQLITE_SCHEMA)
    for coldef in SQLITE_PATIENT_COLS:
        try:
            await db._CONN.execute(f"ALTER TABLE patients ADD COLUMN {coldef}")
        except sqlite3.OperationalError as e:
            # «duplicate column» = уже мигрировано; всё прочее (база залочена,
            # I/O) НЕ глотаем — иначе колонка тихо пропадёт и всплывёт позже
            if "duplicate column" not in str(e).lower():
                raise
    await db._CONN.executescript(SQLITE_CARD_SCHEMA)
    await db._CONN.executescript(IMPORT_DDL)
    await db._CONN.executescript(PLINK_DDL)
    await db._CONN.executescript(NOTICE_DDL)
    await db._CONN.executescript(WAITLIST_DDL)
    for table, coldef in SQLITE_EXTRA_COLS:
        try:
            await db._CONN.execute(f"ALTER TABLE {table} ADD COLUMN {coldef}")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e).lower():
                raise
    await db._CONN.commit()
    await _migrate()
    for coldef in SQLITE_GCAL_COLS:
        try:
            await db._CONN.execute(f"ALTER TABLE gcal_events ADD COLUMN {coldef}")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e).lower():
                raise
    await db._CONN.commit()
    await _tel_keys()
    await _slot_guard_startup()
    await _backfill_activity()
    await seed(seed_rows)


async def close() -> None:
    """Закрыть картотеку (`main.shutdown`); повторно и до `init` — ничего не делает."""
    # без этого процесс не выходит: поток aiosqlite не фоновый; закрытие сбрасывает `-wal` в базу
    conn, db._CONN = db._CONN, None
    if conn is not None:
        await conn.close()
