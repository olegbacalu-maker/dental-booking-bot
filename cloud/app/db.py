"""База сервера: SQLite в WAL, соединение на запрос (обработчики идут в пуле потоков, sqlite3 не любит чужих)."""
from __future__ import annotations

import contextlib
import logging
import sqlite3
from datetime import datetime, timezone

from . import config

# новый шаг MIGRATIONS — только с подъёмом версии: цикл идёт до SCHEMA_VERSION и шаг за ней не исполнит
SCHEMA_VERSION = 37
TS = "%Y-%m-%dT%H:%M:%SZ"
log = logging.getLogger("cloud.db")


def _hash_idem(con: sqlite3.Connection) -> None:
    """Шаг 19: `sms_messages.idem` хешем — ключ программы нёс время приёма, а тексты обещают только идентификатор."""
    # дедупликация по тому же столбцу — хешируются и старые строки; 64 hex не трогаются: шаг переживает повтор
    import hashlib
    rows = con.execute("SELECT id, idem FROM sms_messages").fetchall()
    for mid, idem in rows:
        if len(idem) == 64 and all(ch in "0123456789abcdef" for ch in idem):
            continue
        con.execute("UPDATE sms_messages SET idem=? WHERE id=?",
                    (hashlib.sha256(idem.encode("utf-8")).hexdigest(), mid))

def _add_asked_by(con: sqlite3.Connection) -> None:
    """Шаг 21: `activation_codes.asked_by`; функцией — ADD COLUMN второй раз ошибка, а шаг переживает повтор."""
    if "asked_by" not in {r[1] for r in con.execute("PRAGMA table_info(activation_codes)")}:
        con.execute("ALTER TABLE activation_codes ADD COLUMN asked_by TEXT NOT NULL DEFAULT ''")



def _add_revoked(con: sqlite3.Connection) -> None:
    """Шаг 22: отзыв лицензии (revoke.py) — когда, кто, почему и номер файла отзыва; функцией, как шаг 21."""
    have = {r[1] for r in con.execute("PRAGMA table_info(clinics)")}
    for col, ddl in (("revoked_at", "TEXT"), ("revoked_by", "TEXT NOT NULL DEFAULT ''"),
                     ("revoked_reason", "TEXT NOT NULL DEFAULT ''"), ("revoked_seq", "INTEGER")):
        if col not in have:
            con.execute(f"ALTER TABLE clinics ADD COLUMN {col} {ddl}")


def _add_people(con: sqlite3.Connection) -> None:
    """Шаг 35: чей телефон, чем он отключён, его связка ключей и счёт фиш; у копии — выбор «кто остаётся» и ожидание полного списка."""
    text = "TEXT NOT NULL DEFAULT ''"
    new = {"phones": (("om", text), ("why", text), ("mutat_at", "TEXT"), ("pin_at", "TEXT"), ("chei_seq", "INTEGER NOT NULL DEFAULT 0"),
                      ("chei_s", "INTEGER NOT NULL DEFAULT 0"), ("chei_enc", text), ("chei_ct", text), ("fise_zi", text),
                      ("fise_n", "INTEGER NOT NULL DEFAULT 0")),
           "phone_links": (("om", text),),
           "copii": (("peste_la", "TEXT"), ("verif", "INTEGER NOT NULL DEFAULT 0"))}
    for table, cols in new.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        for col, ddl in cols:
            if col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def _rebuild(con: sqlite3.Connection, table: str, has: str, body: str, cols: str, index: str) -> None:
    """Пересобрать таблицу с новым CHECK, строки — поимённо и с прежним rowid; `has` — слово, по которому видно, что уже сделано."""
    # CHECK в SQLite меняет только пересборка таблицы
    if has in con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]:
        return
    con.execute(f"CREATE TABLE {table}_new({body})")
    con.execute(f"INSERT INTO {table}_new({cols}) SELECT {cols} FROM {table} ORDER BY rowid")
    lost = con.execute(f"SELECT count(*) FROM (SELECT {cols} FROM {table} EXCEPT SELECT {cols} FROM {table}_new)").fetchone()[0]
    if lost:
        raise RuntimeError(f"{table}: {lost} rows not copied")
    con.execute(f"DROP TABLE {table}")
    con.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
    con.execute(index)


def _acts(con: sqlite3.Connection, sources: str, has: str) -> None:
    # rowid копируется тоже: им `terms.of_clinic` различает акты одной секунды
    _rebuild(con, "terms_acceptances", has, f"""
            id TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            version TEXT NOT NULL, actor TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
            ip TEXT NOT NULL DEFAULT '', device TEXT NOT NULL DEFAULT '', app_version TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL CHECK(source IN ({sources})),
            terms_sha256 TEXT NOT NULL DEFAULT ''""",
             "rowid, id, clinic_id, version, actor, at, ip, device, app_version, source, terms_sha256",
             "CREATE INDEX ix_terms_acceptances_clinic ON terms_acceptances(clinic_id, at)")


def _acts_from_card(con: sqlite3.Connection) -> None:
    """Шаг 29: `terms_acceptances.source` принимает и 'card'."""
    _acts(con, "'trial','verify','pay','program','card'", "'card'")


def _add_optiune(con: sqlite3.Connection) -> None:
    """Шаг 37: число людей опции «телефон сотрудника» в подписке и нотах; акт и экземпляр приложения о копии."""
    n = "INTEGER NOT NULL DEFAULT 0"
    new = {"subscriptions": (("copie", n), ("copie_rest", "TEXT NOT NULL DEFAULT '[]'"), ("copie_gratie", n)),
           "payments": (("copie", n), ("copie_to", "TEXT")),
           "payment_lines": (("copie", n),)}
    for table, cols in new.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        for col, ddl in cols:
            if col not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    _acts(con, "'trial','verify','pay','program','card','copie'", "'copie'")
    # номер строки — имя файла экземпляра на диске; строки не удаляются, поэтому счётчик после пересборки тот же
    _rebuild(con, "clinic_contracts", "'copie'", """
            id INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            doc TEXT NOT NULL CHECK(doc IN ('contract','dpa','copie')), version TEXT NOT NULL DEFAULT '',
            file TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
            uploaded_at TEXT NOT NULL, who TEXT NOT NULL""",
             "id, clinic_id, doc, version, file, sha256, size, uploaded_at, who",
             "CREATE INDEX ix_clinic_contracts_clinic ON clinic_contracts(clinic_id, id)")


def _add_archived(con: sqlite3.Connection) -> None:
    """Шаг 23: архив клиник (archive.py) — когда, кто, почему; функцией, как шаг 21."""
    have = {r[1] for r in con.execute("PRAGMA table_info(clinics)")}
    for col, ddl in (("archived_at", "TEXT"), ("archived_by", "TEXT NOT NULL DEFAULT ''"),
                     ("archived_reason", "TEXT NOT NULL DEFAULT ''")):
        if col not in have:
            con.execute(f"ALTER TABLE clinics ADD COLUMN {col} {ddl}")


def _add_gdoc_until(con: sqlite3.Connection) -> None:
    """Шаг 24: `subscriptions.gdoc_until`. Функцией, как шаги 21–23: переживает повтор."""
    if "gdoc_until" not in {r[1] for r in con.execute("PRAGMA table_info(subscriptions)")}:
        con.execute("ALTER TABLE subscriptions ADD COLUMN gdoc_until TEXT")


def _add_name_free(con: sqlite3.Connection) -> None:
    """Шаг 25: `subscriptions.name_free_until` — конец оплаченного года Premium (имя отправителя в подарок)."""
    if "name_free_until" not in {r[1] for r in con.execute("PRAGMA table_info(subscriptions)")}:
        con.execute("ALTER TABLE subscriptions ADD COLUMN name_free_until TEXT")


def _add_offer(con: sqlite3.Connection) -> None:
    """Шаг 26: `links.slot_at` — начало места у кода `offer`; `offer_*_off` — стоп-кран у клиники (пусто — работает)."""
    if "slot_at" not in {r[1] for r in con.execute("PRAGMA table_info(links)")}:
        con.execute("ALTER TABLE links ADD COLUMN slot_at TEXT")
    have = {r[1] for r in con.execute("PRAGMA table_info(sms_accounts)")}
    for col in ("offer_sms_off", "offer_auto_off"):
        if col not in have:
            con.execute(f"ALTER TABLE sms_accounts ADD COLUMN {col} TEXT")


def _add_cereri(con: sqlite3.Connection) -> None:
    """Шаг 30: отметки карточки — «галочка заявок добавлена подпискам» и свой стоп-кран."""
    have = {r[1] for r in con.execute("PRAGMA table_info(clinic_cards)")}
    for col in ("cereri_push_at", "cereri_stop_at"):
        if col not in have:
            con.execute(f"ALTER TABLE clinic_cards ADD COLUMN {col} TEXT")


def _add_pauza(con: sqlite3.Connection) -> None:
    """Шаг 31: перерыв дня — своей колонкой: внутри `hours` прежний код отвечал бы 500 на странице заявки."""
    if "pauza" not in {r[1] for r in con.execute("PRAGMA table_info(clinic_cards)")}:
        con.execute("ALTER TABLE clinic_cards ADD COLUMN pauza TEXT NOT NULL DEFAULT '[]'")


def _add_vizite(con: sqlite3.Connection) -> None:
    """Шаг 33: у кода `visit` — когда включён вопрос, «Cum ajung», минуты опоздания, номер телефона и меняли ли начало."""
    have = {r[1] for r in con.execute("PRAGMA table_info(links)")}
    for col, ddl in (("ask_at", "TEXT NOT NULL DEFAULT ''"), ("way", "INTEGER NOT NULL DEFAULT 0"),
                     ("late", "INTEGER NOT NULL DEFAULT 0"), ("nr", "TEXT NOT NULL DEFAULT ''"),
                     ("moved", "INTEGER NOT NULL DEFAULT 0")):
        if col not in have:
            con.execute(f"ALTER TABLE links ADD COLUMN {col} {ddl}")


MIGRATIONS = {
    1: [
        """CREATE TABLE IF NOT EXISTS clinics(
               id TEXT PRIMARY KEY, name TEXT NOT NULL, idno TEXT NOT NULL DEFAULT '',
               contact_name TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
               phone TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
               country TEXT NOT NULL DEFAULT 'MD', created_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS subscriptions(
               clinic_id TEXT PRIMARY KEY REFERENCES clinics(id),
               plan TEXT NOT NULL DEFAULT 'trial', price INTEGER NOT NULL DEFAULT 399,
               currency TEXT NOT NULL DEFAULT 'MDL', valid_until TEXT,
               grace_days INTEGER NOT NULL DEFAULT 14, cancelled_at TEXT,
               updated_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS issues(
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               clinic_id TEXT NOT NULL REFERENCES clinics(id), seq INTEGER NOT NULL,
               kid TEXT NOT NULL, payload TEXT NOT NULL, sig TEXT NOT NULL,
               issued_at TEXT NOT NULL, valid_until TEXT NOT NULL, grace_until TEXT NOT NULL,
               reason TEXT NOT NULL DEFAULT '', UNIQUE(clinic_id, seq))""",
        """CREATE TABLE IF NOT EXISTS payments(
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               clinic_id TEXT NOT NULL REFERENCES clinics(id),
               amount INTEGER NOT NULL, currency TEXT NOT NULL DEFAULT 'MDL',
               method TEXT NOT NULL, status TEXT NOT NULL, reference TEXT NOT NULL UNIQUE,
               months INTEGER NOT NULL DEFAULT 1, provider_id TEXT UNIQUE,
               created_at TEXT NOT NULL, paid_at TEXT, confirmed_by TEXT)""",
        """CREATE TABLE IF NOT EXISTS reminders(
               subscription_id TEXT NOT NULL, kind TEXT NOT NULL, period TEXT NOT NULL,
               sent_at TEXT NOT NULL, PRIMARY KEY(subscription_id, kind, period))""",
        """CREATE TABLE IF NOT EXISTS audit(
               id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, who TEXT NOT NULL,
               what TEXT NOT NULL, clinic_id TEXT, detail TEXT NOT NULL DEFAULT '')""",
    ],
    # автообновление: токен клиники (поле renew файла, рождается с первой выдачей — license.renew_token)
    # и след последнего запроса программы — когда спрашивала и какой seq у неё был
    2: [
        "ALTER TABLE clinics ADD COLUMN renew_token TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE clinics ADD COLUMN renew_at TEXT",
        "ALTER TABLE clinics ADD COLUMN renew_seq INTEGER",
    ],
    # карты: адрес страницы maib и последний статус, который назвал сам maib;
    # `provider_id` (checkoutId Checkout) и его UNIQUE — с первой схемы
    3: [
        "ALTER TABLE payments ADD COLUMN pay_url TEXT",
        "ALTER TABLE payments ADD COLUMN provider_status TEXT NOT NULL DEFAULT ''",
    ],
    # форма пробного периода: откуда клиника (admin | form), когда попросила,
    # когда согласилась с условиями, когда заявку скрыли (пробный не выдан).
    4: [
        "ALTER TABLE clinics ADD COLUMN origin TEXT NOT NULL DEFAULT 'admin'",
        "ALTER TABLE clinics ADD COLUMN requested_at TEXT",
        "ALTER TABLE clinics ADD COLUMN consent_at TEXT",
        "ALTER TABLE clinics ADD COLUMN declined_at TEXT",
    ],
    # Активация на новом компьютере: код на e-mail клиники. `id` — то,
    # что знает программа (verify_id); сам код хранится только хешем.
    5: [
        """CREATE TABLE IF NOT EXISTS activation_codes(
            id TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            code_hash TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, used_at TEXT)""",
        "CREATE INDEX IF NOT EXISTS ix_codes_clinic ON activation_codes(clinic_id, created_at)",
    ],
    # кабинет клиники: учётная запись Google (`subject` = sub из id_token, один навсегда) и её клиника;
    # `clinic_id` пуст, пока вошедший клинику не зарегистрировал; `clinics.origin` получает значение `cont`
    6: [
        """CREATE TABLE IF NOT EXISTS accounts(
            id TEXT PRIMARY KEY, provider TEXT NOT NULL, subject TEXT NOT NULL,
            email TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
            clinic_id TEXT REFERENCES clinics(id),
            created_at TEXT NOT NULL, last_login_at TEXT, UNIQUE(provider, subject))""",
        "CREATE INDEX IF NOT EXISTS ix_accounts_clinic ON accounts(clinic_id)",
    ],
    # флот (fleet.py): компьютеры клиник по заголовкам X-DentPilot-*; `id` — из device.json программы,
    # версия — из User-Agent, `last_seq` — какой файл у программы был при последнем запросе
    7: [
        """CREATE TABLE IF NOT EXISTS devices(
            id TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            version TEXT NOT NULL DEFAULT '', channel TEXT NOT NULL DEFAULT '',
            os TEXT NOT NULL DEFAULT '', first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
            last_seq INTEGER)""",
        "CREATE INDEX IF NOT EXISTS ix_devices_clinic ON devices(clinic_id, last_seen_at)",
    ],
    # вход в кабинет кодом на e-mail (login.py), `canon` — ящик для лимита «кодов на ящик в час»;
    # не activation_codes: тот привязан к клинике, а ящик при входе её может не иметь
    8: [
        """CREATE TABLE IF NOT EXISTS login_codes(
            id TEXT PRIMARY KEY, email TEXT NOT NULL, canon TEXT NOT NULL,
            code_hash TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, used_at TEXT)""",
        "CREATE INDEX IF NOT EXISTS ix_login_codes_canon ON login_codes(canon, created_at)",
    ],
    # Оплата из программы (paylink.py): одноразовая ссылка /plata/<id> на сутки,
    # которую программа получает по своему токену и открывает в браузере.
    9: [
        """CREATE TABLE IF NOT EXISTS pay_links(
            id TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_pay_links_clinic ON pay_links(clinic_id, expires_at)",
    ],
    # anchor_day — число помесячного продления (иначе 31-е навсегда станет 28-м); paid_via — чем ЗАКРЫТА нота
    # (`method` — «card» с момента ссылки maib); оплаченные до шага — переводом: maib тогда не был включён
    10: [
        "ALTER TABLE subscriptions ADD COLUMN anchor_day INTEGER",
        "ALTER TABLE payments ADD COLUMN paid_via TEXT",
        "UPDATE payments SET paid_via='transfer' WHERE status='paid'",
    ],
    # SMS-пакет (docs/dentpilot-2/sms.md › «Сервер»): остаток не хранится — это SUM(delta) `sms_ledger`;
    # колонок номера и текста SMS нет и не будет — они живут только в памяти запроса к sms.md
    11: [
        """CREATE TABLE IF NOT EXISTS sms_accounts(
            clinic_id TEXT PRIMARY KEY REFERENCES clinics(id),
            enabled INTEGER NOT NULL DEFAULT 1,
            sender TEXT NOT NULL DEFAULT '', sender_state TEXT NOT NULL DEFAULT 'none',
            sender_note TEXT NOT NULL DEFAULT '', sender_paper_at TEXT,
            sender_live TEXT NOT NULL DEFAULT '', sender_until TEXT,
            sender_prepaid INTEGER NOT NULL DEFAULT 0,
            pilot INTEGER NOT NULL DEFAULT 0,
            daily_cap INTEGER NOT NULL, updated_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS sms_messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            idem TEXT NOT NULL, provider_id TEXT UNIQUE, kind TEXT NOT NULL,
            sender TEXT NOT NULL, segments INTEGER NOT NULL,
            state TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
            sent_at TEXT NOT NULL, state_at TEXT NOT NULL, checked_at TEXT,
            UNIQUE(clinic_id, idem))""",
        "CREATE INDEX IF NOT EXISTS ix_sms_messages_clinic ON sms_messages(clinic_id, sent_at)",
        "CREATE INDEX IF NOT EXISTS ix_sms_messages_open ON sms_messages(state, sent_at)",
        """CREATE TABLE IF NOT EXISTS sms_ledger(
            id INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            delta INTEGER NOT NULL, reason TEXT NOT NULL,
            payment_id INTEGER REFERENCES payments(id), message_id INTEGER REFERENCES sms_messages(id),
            at TEXT NOT NULL, who TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS ix_sms_ledger_clinic ON sms_ledger(clinic_id, at)",
        "ALTER TABLE payments ADD COLUMN kind TEXT NOT NULL DEFAULT 'license'",
        "ALTER TABLE payments ADD COLUMN sms_units INTEGER",
    ],
    # 12: личный текст клиники по заявке — вписывают в карточке админки, программа получает его
    # в /v1/sms/account вариантом «Textul clinicii»; пусто = нет
    12: [
        "ALTER TABLE sms_accounts ADD COLUMN custom_ro TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE sms_accounts ADD COLUMN custom_ru TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE sms_accounts ADD COLUMN custom_on INTEGER NOT NULL DEFAULT 0",
    ],
    # 13: cont de plată (receipts.py) — снимок оплаченного платежа JSON в `data`, PDF рисуется из него
    # при запросе; номер = reference платежа, одна строка на платёж
    13: [
        """CREATE TABLE IF NOT EXISTS receipts(
            payment_id INTEGER PRIMARY KEY REFERENCES payments(id),
            clinic_id TEXT NOT NULL REFERENCES clinics(id),
            number TEXT NOT NULL UNIQUE, issued_at TEXT NOT NULL, data TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_receipts_clinic ON receipts(clinic_id, issued_at)",
    ],
    # 14: заявление клиники на имя отправителя (sms_paper.py) — в БАЗЕ, чтобы уезжать в ежедневную копию;
    # строки не удаляются (бумага для sms.md), `sender_paper_id` — заявление ТЕКУЩЕЙ заявки
    14: [
        """CREATE TABLE IF NOT EXISTS sms_papers(
            id INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            sender TEXT NOT NULL, body BLOB NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
            filename TEXT NOT NULL DEFAULT '', uploaded_at TEXT NOT NULL, who TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_sms_papers_clinic ON sms_papers(clinic_id, id)",
        "ALTER TABLE sms_accounts ADD COLUMN sender_paper_id INTEGER",
    ],
    # 15: варианты абонемента (tiers.py), всё прежнее — Plus: пробный и единственный тариф включали SMS;
    # `pay_attempts` — КАЖДАЯ ссылка maib ноты: оплата во вкладке со старой ссылкой не должна прийти «не нашей»
    15: [
        "ALTER TABLE subscriptions ADD COLUMN tier TEXT NOT NULL DEFAULT 'plus'",
        "ALTER TABLE subscriptions ADD COLUMN sms_until TEXT",
        "ALTER TABLE payments ADD COLUMN tier TEXT",
        "ALTER TABLE payments ADD COLUMN terms_at TEXT",
        "UPDATE payments SET tier='plus' WHERE kind='license'",
        """CREATE TABLE IF NOT EXISTS pay_attempts(
            provider_id TEXT PRIMARY KEY, payment_id INTEGER NOT NULL REFERENCES payments(id),
            pay_url TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT '', final INTEGER NOT NULL DEFAULT 0,
            counted INTEGER NOT NULL DEFAULT 0)""",
        "CREATE INDEX IF NOT EXISTS ix_pay_attempts_payment ON pay_attempts(payment_id)",
        "CREATE INDEX IF NOT EXISTS ix_pay_attempts_open ON pay_attempts(final, created_at)",
        """INSERT OR IGNORE INTO pay_attempts(provider_id, payment_id, pay_url, created_at, status, final, counted)
           SELECT provider_id, id, COALESCE(pay_url, ''), created_at, provider_status,
                  CASE WHEN paid_via='card' THEN 1 ELSE 0 END, CASE WHEN paid_via='card' THEN 1 ELSE 0 END
           FROM payments WHERE provider_id IS NOT NULL""",
    ],
    # 16: филиал — ещё одна клиника в том же кабинете (cabinet.py); `accounts.clinic_id` остаётся — открытая
    # последней; `cabinet_codes` — 7 цифр: больше поле кода программы не примет (maxlength 7)
    16: [
        """CREATE TABLE IF NOT EXISTS account_clinics(
            account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            clinic_id TEXT NOT NULL REFERENCES clinics(id),
            added_at TEXT NOT NULL, how TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(account_id, clinic_id))""",
        "CREATE INDEX IF NOT EXISTS ix_account_clinics_clinic ON account_clinics(clinic_id)",
        """INSERT OR IGNORE INTO account_clinics(account_id, clinic_id, added_at, how)
           SELECT id, clinic_id, created_at, 'clinica contului' FROM accounts WHERE clinic_id IS NOT NULL""",
        """CREATE TABLE IF NOT EXISTS cabinet_codes(
            id INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            code_hash TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            used_at TEXT, device TEXT NOT NULL DEFAULT '', who TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_cabinet_codes_hash ON cabinet_codes(code_hash, expires_at)",
        "CREATE INDEX IF NOT EXISTS ix_cabinet_codes_clinic ON cabinet_codes(clinic_id, created_at)",
        """CREATE TABLE IF NOT EXISTS payment_lines(
            payment_id INTEGER NOT NULL REFERENCES payments(id), clinic_id TEXT NOT NULL REFERENCES clinics(id),
            tier TEXT NOT NULL, months INTEGER NOT NULL, amount INTEGER NOT NULL,
            PRIMARY KEY(payment_id, clinic_id))""",
        "CREATE INDEX IF NOT EXISTS ix_payment_lines_clinic ON payment_lines(clinic_id)",
    ],
    # 17: подтверждение e-mail (emailconf.py) — на АДРЕС `email`, чтобы старое не подтверждало новый ящик;
    # прежние клиники подтверждены, если журнал знает доказательство ящика (`code_ok` или вход в кабинет)
    17: [
        "ALTER TABLE clinics ADD COLUMN email_confirmed_at TEXT",
        """CREATE TABLE IF NOT EXISTS email_confirms(
            id TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            email TEXT NOT NULL, code_hash TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, used_at TEXT, who TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS ix_email_confirms_clinic ON email_confirms(clinic_id, created_at)",
        """UPDATE clinics SET email_confirmed_at = COALESCE(
               (SELECT MIN(at) FROM audit WHERE what='code_ok' AND audit.clinic_id = clinics.id),
               (SELECT MIN(COALESCE(a.last_login_at, a.created_at)) FROM accounts a
                  JOIN account_clinics ac ON ac.account_id = a.id
                 WHERE ac.clinic_id = clinics.id AND lower(a.email) = lower(clinics.email)))
           WHERE email <> ''""",
        """INSERT INTO audit(at, who, what, clinic_id, detail)
           SELECT email_confirmed_at, 'migration', 'email_confirmed', id,
                  email || ' — din jurnal: cod pe al doilea calculator sau intrare în cont'
           FROM clinics WHERE email_confirmed_at IS NOT NULL""",
    ],
    # 18: вход кнопкой программы (contlink.py) — хеш id одноразовой ссылки (сам id только в ответе программе);
    # адрес — только для журнала: к IP вход не привязан
    18: [
        """CREATE TABLE IF NOT EXISTS cont_links(
            id_hash TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT, used_ip TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS ix_cont_links_clinic ON cont_links(clinic_id, created_at)",
    ],
    # 19: акт акцепта условий (terms.py); тем же шагом `sms_messages.idem` — хешем, функцией:
    # SQLite sha256 не знает
    19: [
        """CREATE TABLE IF NOT EXISTS terms_acceptances(
            id TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            version TEXT NOT NULL, actor TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
            ip TEXT NOT NULL DEFAULT '', device TEXT NOT NULL DEFAULT '', app_version TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL CHECK(source IN ('trial','verify','pay','program')),
            terms_sha256 TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX IF NOT EXISTS ix_terms_acceptances_clinic ON terms_acceptances(clinic_id, at)",
        _hash_idem,
    ],
    # 20: экземпляр договора, подписанный клиникой по желанию (contracts.py); файл — на диске, не в базе:
    # подписанный КЭП PDF — мегабайты, ежедневной копии не место (папку увозит pull-backups.ps1)
    20: [
        """CREATE TABLE IF NOT EXISTS clinic_contracts(
            id INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            doc TEXT NOT NULL CHECK(doc IN ('contract','dpa')), version TEXT NOT NULL DEFAULT '',
            file TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
            uploaded_at TEXT NOT NULL, who TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_clinic_contracts_clinic ON clinic_contracts(clinic_id, id)",
    ],
    # кто просил код (trial.asker): тот же проситель в CODE_REPEAT получает прежний живой код без
    # нового письма — форма, ушедшая дважды, не делает первый код «неверным»
    21: [_add_asked_by],
    # Отзыв лицензии (revoke.py): программа уходит в «только чтение» файлом со сроком «сейчас»;
    # строка клиники помнит, кто, когда и почему отозвал, и номер файла отзыва. Пусто — не отозвана.
    22: [_add_revoked],
    # Архив клиник (archive.py): метка на строке — клиника вне списка, фильтров, цифр и писем ежедневной задачи;
    # удалить навсегда — только из архива и только без денег, SMS и подписанных бумаг. Пусто — не в архиве.
    23: [_add_archived],
    # Третий вариант DentPilot Premium (tiers.py): до какого момента календари врачей в Google работают после
    # ухода с Premium — конец периода, шедшего при уходе (правило модуля SMS и `sms_until`). Пусто — у Premium
    # своё право до конца файла, у остальных права нет.
    24: [_add_gdoc_until],
    # ответ пациента ссылкой (plink.py): в `links` ни телефона, ни имени, ни времени визита — состав колонок
    # держит test_plink.suite_schema; `link_clinics` — подпись и телефон КЛИНИКИ, не пациента
    25: [
        """CREATE TABLE IF NOT EXISTS links(
            code TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id),
            kind TEXT NOT NULL DEFAULT 'confirm', lang TEXT NOT NULL DEFAULT 'ro',
            state TEXT NOT NULL DEFAULT 'open', seq INTEGER NOT NULL DEFAULT 0,
            until TEXT NOT NULL, created_at TEXT NOT NULL, answered_at TEXT)""",
        "CREATE INDEX IF NOT EXISTS ix_links_inbox ON links(clinic_id, seq)",
        "CREATE INDEX IF NOT EXISTS ix_links_created ON links(clinic_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_links_until ON links(until)",
        """CREATE TABLE IF NOT EXISTS link_clinics(
            clinic_id TEXT PRIMARY KEY REFERENCES clinics(id), label TEXT NOT NULL,
            phone TEXT NOT NULL DEFAULT '', seq INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)""",
        _add_name_free,
    ],
    # Premium, SMS «освободилось место» (plink.py, вид кода `offer`). `links.slot_at` — начало места
    # (расписание клиники, без имён; время НЫНЕШНЕЙ записи пациента сервер не получает). Стоп-кран поставщика
    # (offerstop.py): по клинике — две колонки её счёта SMS, общий — строка `offer_stops`; пусто — работает.
    26: [
        _add_offer,
        "CREATE TABLE IF NOT EXISTS offer_stops(which TEXT PRIMARY KEY, at TEXT NOT NULL)",
    ],
    # Кабинет на телефоне (pwa.py). `cont_sessions` — вход в кабинет строкой на сервере: выход и «Deconectează»
    # гасят его здесь, кука без живой строки не пускает; `app` — сессия установленного приложения, её срок
    # продлевается с каждым открытием. `push_subs`/`push_out` — подписки и очередь уведомлений (push.py);
    # таблицы заводит этот же шаг, чтобы схема одной ветки не зависела от порядка посадки другой.
    # Отвязка учётной записи уносит её сессии и подписки каскадом.
    27: [
        """CREATE TABLE IF NOT EXISTS cont_sessions(
            id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            app INTEGER NOT NULL DEFAULT 0, label TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, seen_at TEXT NOT NULL, expires_at TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_cont_sessions_account ON cont_sessions(account_id)",
        "CREATE INDEX IF NOT EXISTS ix_cont_sessions_expires ON cont_sessions(expires_at)",
        """CREATE TABLE IF NOT EXISTS push_subs(
            id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            session_id TEXT, endpoint TEXT NOT NULL UNIQUE, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '', events TEXT NOT NULL,
            created_at TEXT NOT NULL, seen_at TEXT NOT NULL, ok_at TEXT, fails INTEGER NOT NULL DEFAULT 0)""",
        "CREATE INDEX IF NOT EXISTS ix_push_subs_account ON push_subs(account_id)",
        """CREATE TABLE IF NOT EXISTS push_out(
            id INTEGER PRIMARY KEY, sub_id TEXT NOT NULL REFERENCES push_subs(id) ON DELETE CASCADE,
            clinic_id TEXT NOT NULL REFERENCES clinics(id), kind TEXT NOT NULL, key TEXT NOT NULL,
            payload TEXT NOT NULL, created_at TEXT NOT NULL, claimed_at TEXT, sent_at TEXT,
            tries INTEGER NOT NULL DEFAULT 0, result TEXT, UNIQUE(sub_id, kind, key))""",
        "CREATE INDEX IF NOT EXISTS ix_push_out_pending ON push_out(sent_at, created_at)",
    ],
    # Итоги ответов по ссылке за месяц для кабинета клиники (Premium): коды живут LINK_KEEP_DAYS, а месячному итогу
    # нужен весь месяц. `plink.purge` перед стиранием прибавляет коды сюда в той же транзакции — ни кода, ни дня, ни
    # часа: клиника, месяц по Кишинёву от `until`, вид, состояние и число (состав держит test_contstats).
    28: [
        """CREATE TABLE IF NOT EXISTS link_stats(
            clinic_id TEXT NOT NULL REFERENCES clinics(id), month TEXT NOT NULL, kind TEXT NOT NULL,
            state TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(clinic_id, month, kind, state))""",
    ],
    # Карточка клиники в каталоге (catalog.py). Код клиники напечатан на наклейке, поэтому `card_codes` живёт и после
    # удаления клиники: строка держит код занятым, второй клинике он не достанется
    29: [
        """CREATE TABLE IF NOT EXISTS clinic_cards(
            clinic_id TEXT PRIMARY KEY REFERENCES clinics(id),
            name TEXT NOT NULL DEFAULT '', city TEXT NOT NULL DEFAULT '', sector TEXT NOT NULL DEFAULT '',
            addr_ro TEXT NOT NULL DEFAULT '', addr_ru TEXT NOT NULL DEFAULT '', way TEXT NOT NULL DEFAULT '',
            phone TEXT NOT NULL DEFAULT '', langs TEXT NOT NULL DEFAULT '[]', hours TEXT NOT NULL DEFAULT '[]',
            dirs TEXT NOT NULL DEFAULT '[]',
            shown INTEGER NOT NULL DEFAULT 0, shown_at TEXT, cereri_on INTEGER NOT NULL DEFAULT 0,
            edited_at TEXT NOT NULL, edited_by TEXT NOT NULL DEFAULT '',
            review TEXT NOT NULL DEFAULT 'new' CHECK(review IN ('new', 'ok', 'back', 'off')),
            review_at TEXT, review_by TEXT NOT NULL DEFAULT '', review_reason TEXT NOT NULL DEFAULT '',
            approved_at TEXT, changed INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS card_codes(
            code TEXT PRIMARY KEY, clinic_id TEXT UNIQUE REFERENCES clinics(id), created_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS qr_stats(
            clinic_id TEXT NOT NULL REFERENCES clinics(id), month TEXT NOT NULL,
            scans INTEGER NOT NULL DEFAULT 0, cereri INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(clinic_id, month))""",
        _acts_from_card,
    ],
    # Посылки приложения (plicuri.py): сервер держит шифровку до ответа программы и состояние — имени, телефона и
    # причины не видит. `seq` не повторяется и после чистки: по нему уведомление считает новые заявки
    30: [
        """CREATE TABLE IF NOT EXISTS app_keys(
            clinic_id TEXT PRIMARY KEY REFERENCES clinics(id), kid TEXT NOT NULL, pk TEXT NOT NULL,
            kinds TEXT NOT NULL DEFAULT '', device TEXT NOT NULL DEFAULT '', at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS app_in(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
            clinic_id TEXT NOT NULL REFERENCES clinics(id), kind TEXT NOT NULL, v INTEGER NOT NULL DEFAULT 1,
            kid TEXT NOT NULL, phone_id TEXT NOT NULL DEFAULT '', dev TEXT NOT NULL DEFAULT '',
            src TEXT NOT NULL DEFAULT '', enc TEXT NOT NULL, ct TEXT NOT NULL, at TEXT NOT NULL, taken_at TEXT,
            st TEXT NOT NULL DEFAULT 'wait', res TEXT NOT NULL DEFAULT '', a_enc TEXT NOT NULL DEFAULT '',
            a_ct TEXT NOT NULL DEFAULT '', answered_at TEXT)""",
        "CREATE INDEX IF NOT EXISTS ix_app_in_clinic ON app_in(clinic_id, kind, st)",
        "CREATE INDEX IF NOT EXISTS ix_app_in_dev ON app_in(dev, at)",
        """CREATE TABLE IF NOT EXISTS app_blocks(
            clinic_id TEXT NOT NULL REFERENCES clinics(id), dev TEXT NOT NULL, until TEXT NOT NULL,
            PRIMARY KEY(clinic_id, dev))""",
        _add_cereri,
    ],
    31: [_add_pauza],
    # Телефоны брони: имени и почты у строки нет, секрет куки и код подключения — только хешем.
    32: [
        """CREATE TABLE IF NOT EXISTS phones(
            id TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id), secret_hash TEXT NOT NULL,
            role TEXT NOT NULL, label TEXT NOT NULL DEFAULT '', kid TEXT NOT NULL, pk TEXT NOT NULL,
            created_at TEXT NOT NULL, seen_at TEXT NOT NULL, look_at TEXT, off_at TEXT, endpoint TEXT, p256dh TEXT,
            auth TEXT, ok_at TEXT, fails INTEGER NOT NULL DEFAULT 0)""",
        "CREATE INDEX IF NOT EXISTS ix_phones_clinic ON phones(clinic_id, off_at)",
        "CREATE INDEX IF NOT EXISTS ix_phones_secret ON phones(secret_hash)",
        """CREATE TABLE IF NOT EXISTS phone_links(
            lid TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id), code_hash TEXT NOT NULL,
            role TEXT NOT NULL, kid TEXT NOT NULL, key_hash TEXT NOT NULL DEFAULT '',
            cookie_hash TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '', step TEXT NOT NULL,
            pk TEXT NOT NULL DEFAULT '', com TEXT NOT NULL DEFAULT '', nc TEXT NOT NULL DEFAULT '',
            nt TEXT NOT NULL DEFAULT '', yes_phone INTEGER NOT NULL DEFAULT 0, phone_id TEXT NOT NULL DEFAULT '',
            until TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS phone_snaps(
            phone_id TEXT PRIMARY KEY REFERENCES phones(id) ON DELETE CASCADE,
            clinic_id TEXT NOT NULL REFERENCES clinics(id), seq INTEGER NOT NULL, enc TEXT NOT NULL, ct TEXT NOT NULL,
            ok_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS phone_out(
            id INTEGER PRIMARY KEY, phone_id TEXT NOT NULL REFERENCES phones(id) ON DELETE CASCADE,
            clinic_id TEXT NOT NULL REFERENCES clinics(id), kind TEXT NOT NULL, key TEXT NOT NULL,
            payload TEXT NOT NULL, created_at TEXT NOT NULL, claimed_at TEXT, sent_at TEXT,
            tries INTEGER NOT NULL DEFAULT 0, result TEXT, UNIQUE(phone_id, kind, key))""",
        "CREATE INDEX IF NOT EXISTS ix_app_in_phone ON app_in(phone_id, at)",
    ],
    # Визиты на телефоне пациента (vizite.py): номер телефона случайный и свой у каждой клиники, имени у него нет.
    33: [
        _add_vizite,
        """CREATE TABLE IF NOT EXISTS link_phones(
            nr TEXT PRIMARY KEY, clinic_id TEXT NOT NULL REFERENCES clinics(id), at TEXT NOT NULL,
            last_at TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS ix_link_phones_clinic ON link_phones(clinic_id, at)",
        "CREATE INDEX IF NOT EXISTS ix_links_nr ON links(nr) WHERE nr<>''",
    ],
    # Копия клиники для телефонов (copii.py): где файл шифровок, состояние и счётчики; сами карточки — в depozit.py.
    34: [
        """CREATE TABLE IF NOT EXISTS copii(
            clinic_id TEXT PRIMARY KEY REFERENCES clinics(id), loc TEXT NOT NULL DEFAULT '', kid TEXT NOT NULL,
            gen INTEGER NOT NULL DEFAULT 0, v TEXT NOT NULL DEFAULT '{}', stare TEXT NOT NULL,
            n INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0, bytes INTEGER NOT NULL DEFAULT 0,
            cur INTEGER NOT NULL DEFAULT 0, epoca TEXT NOT NULL DEFAULT '', puls INTEGER NOT NULL DEFAULT 0,
            put_at TEXT, gata_at TEXT)""",
    ],
    # Люди с телефоном (oameni.py): случайный номер от программы и метки прав; имени, почты и учётки сервер не знает.
    35: [
        """CREATE TABLE IF NOT EXISTS oameni(
            clinic_id TEXT NOT NULL REFERENCES clinics(id), om TEXT NOT NULL, t TEXT NOT NULL DEFAULT '[]',
            ramane INTEGER NOT NULL DEFAULT 0, lim INTEGER NOT NULL DEFAULT 0, on_at TEXT NOT NULL, off_at TEXT,
            PRIMARY KEY(clinic_id, om))""",
        "CREATE TABLE IF NOT EXISTS copii_meta(id INTEGER PRIMARY KEY CHECK(id=1), pas INTEGER NOT NULL)",
        "INSERT OR IGNORE INTO copii_meta(id, pas) VALUES(1, 0)",
        _add_people,
    ],
    # Поручения с телефонов (porunci.py): шифровка живёт 14 дней и после ответа, номер — 30. Посылок прежнего вида
    # сервер не принимал ни разу, `phone_snaps` пуста и оставлена: её называет код, на который облако могут откатить
    36: [
        """CREATE TABLE IF NOT EXISTS porunci(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, clinic_id TEXT NOT NULL REFERENCES clinics(id), id TEXT NOT NULL,
            phone_id TEXT NOT NULL, om TEXT NOT NULL DEFAULT '', kid TEXT NOT NULL, fel TEXT NOT NULL,
            varsta INTEGER NOT NULL, s INTEGER NOT NULL, enc TEXT NOT NULL, ct TEXT NOT NULL, at TEXT NOT NULL,
            retrage TEXT NOT NULL DEFAULT '', st TEXT NOT NULL DEFAULT '', taken_at TEXT,
            res_enc TEXT NOT NULL DEFAULT '', res_ct TEXT NOT NULL DEFAULT '', res_at TEXT, seen_at TEXT,
            iar INTEGER NOT NULL DEFAULT 0, stie TEXT, oprit_la TEXT, UNIQUE(clinic_id, id))""",
        "CREATE INDEX IF NOT EXISTS ix_porunci_phone ON porunci(phone_id, seq)",
        "CREATE INDEX IF NOT EXISTS ix_porunci_at ON porunci(at)",
        "DELETE FROM app_in WHERE kind='rezervare'",
        "DELETE FROM phone_snaps",
    ],
    # Опция «телефон сотрудника» (optiune.py): право считается из подписки, здесь — акт, первое включение, письмо и стирание
    37: [
        _add_optiune,
        """CREATE TABLE IF NOT EXISTS copie_opt(
            clinic_id TEXT PRIMARY KEY REFERENCES clinics(id), acord_id TEXT NOT NULL DEFAULT '', on_at TEXT,
            warned_at TEXT, sters_at TEXT)""",
    ],
}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime(TS)


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s, TS).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class Con(sqlite3.Connection):
    """Соединение запроса и то, что он просил сделать после COMMIT."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.after: list = []


def after_commit(con: sqlite3.Connection, act) -> None:
    """Исполнить `act()` вне транзакции, когда она закоммитится; откат — не исполнять. Сбой `act` запроса не роняет."""
    if isinstance(con, Con):
        con.after.append(act)


def ocupata(e: BaseException) -> bool:
    """База занята соседом дольше ожидания: запрос цел, его повторят позже."""
    return isinstance(e, sqlite3.OperationalError) and (getattr(e, "sqlite_errorcode", 0) or 0) & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


WAIT = 10                       # сколько секунд ждать соседа, который держит замок записи


@contextlib.contextmanager
def connect(immediate: bool = False):
    """`immediate` — транзакция сразу берёт замок записи: для маршрута, который
    сперва читает, потом пишет по прочитанному (форма пробного — «уже есть?» →
    INSERT); две такие заявки одновременно иначе упирались бы в «database is
    locked» вместо того, чтобы вторая дождалась первой и увидела её строку."""
    con = sqlite3.connect(config.DB_PATH, isolation_level=None, timeout=WAIT, factory=Con)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA secure_delete=ON")      # свойство соединения, а не файла: иначе стёртая строка лежит в свободной странице
    try:
        con.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        yield con
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:      # замка не дождались — откатывать нечего
            con.execute("ROLLBACK")
        raise
    finally:
        con.close()
    for act in con.after:
        try:
            act()
        except Exception as e:  # noqa: BLE001 — запись уже закоммичена, ответ запроса прежний
            log.error("after commit: %s", type(e).__name__)


def checkpoint() -> None:
    """Перенести журнал WAL в базу и обрезать его: стёртое не должно дожидаться там следующей записи."""
    con = sqlite3.connect(config.DB_PATH, isolation_level=None, timeout=2)
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    finally:
        con.close()


def apply_step(con: sqlite3.Connection, step: int) -> None:
    """Один шаг схемы (строка — SQL, функция — шаг сложнее); схему воспроизводят им, не `con.execute` по списку."""
    for sql in MIGRATIONS[step]:
        if callable(sql):
            sql(con)
        else:
            con.execute(sql)


def init() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, isolation_level=None)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE IF NOT EXISTS schema_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        row = con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
        have = int(row[0]) if row else 0
        for step in range(have + 1, SCHEMA_VERSION + 1):
            con.execute("BEGIN")
            apply_step(con, step)
            con.execute("INSERT INTO schema_meta(key, value) VALUES('version', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(step),))
            con.execute("COMMIT")
    finally:
        con.close()
    if SCHEMA_VERSION < 35:         # тесты миграций останавливают базу раньше: сверять ещё нечего
        return
    from . import jumatati      # jumatati → db: наверху файла импорт замкнул бы круг
    with connect(immediate=True) as con:
        jumatati.verifica(con)


def audit(con: sqlite3.Connection, who: str, what: str, clinic_id: str | None = None,
          detail: str = "") -> None:
    con.execute("INSERT INTO audit(at, who, what, clinic_id, detail) VALUES(?,?,?,?,?)",
                (now_iso(), who, what, clinic_id, detail[:500]))
