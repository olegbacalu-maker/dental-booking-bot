"""Ежедневная задача (L9): состояние каждой подписки → что сегодня отправить.

cloud.md › «Напоминания». Запуск раз в сутки из cron (README.md) или кнопкой
в админке; в тестах и при разборе — с подставной датой:

    python -m app.jobs daily
    python -m app.jobs daily --at 2026-10-17T06:00:00Z
    python -m app.jobs cards          # раз в час: только оплаты картой моложе суток

Строки таблицы напоминаний здесь — ОКНА дат [с, до), а не точки: если задача
не бежала несколько дней (сервер лежал), она шлёт письмо той строки, в чьём
окне сегодня, а не все пропущенные подряд. Отправленное пишется в `reminders`
с ключом (подписка, kind, period); второй запуск в тот же день — и любой
запуск до следующего окна — ничего не шлёт. Период — дата конца срока:
продление даёт новый период, и напоминания по нему идут заново.

⭐ Каждая подписка — своя транзакция: отказ почты у одной клиники не
откатывает запись об отправленном у другой, а ошибка одной не останавливает
остальных. Состояние по-прежнему не хранится: окна считаются от дат.

⛔ Письмо уходит ПОСЛЕ commit транзакции подписки (06.11): в ней оно только
собирается (`_one` — нота и ссылка страницы оплаты пишутся в базу), отправка и
отметка `reminders` — потом (mail.deliver). Раньше SMTP шёл внутри: у платных —
под замком записи (до 30 с, соседние записи падали через 10), у пробных — до
первой записи, и сосед, записавший за время отправки, ронял отметку: письмо
ушло, отметки нет, назавтра — второе такое же. Порядок «отправить → отметить»:
письмо не теряется (почта отказала или процесс умер до отправки — отметки нет,
следующий проход пришлёт), дважды уходит только при смерти процесса между
ответом почты и отметкой.

Карты (L12; с 23.10): письма периода несут страницу оплаты клиники
(paylink.for_mail) рядом с reference — ссылка maib живёт минуты (maib.PAY_TTL) и рождается
только по клику на этой странице, после галочки условий. Вторая забота задачи —
спросить maib про каждую попытку оплаты картой без окончательного ответа:
callback мог не дойти, а истина всё равно у maib. Ту же часть раз в час
повторяет `cards` для попыток моложе суток (02.11): не дошли ни callback, ни
возврат браузера — лицензия ждёт час, а не до утра.
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from . import (config, db, download, fleet, license, mail, maib, paylink, payments, plink, push, pwa, sms, smsmd,
               terms, tiers)

log = logging.getLogger("cloud.jobs")

INVOICE, EXPIRING, EXPIRED, LAST_WARNING, READONLY = (
    "invoice", "expiring", "expired", "last_warning", "readonly")
KINDS = (INVOICE, EXPIRING, EXPIRED, LAST_WARNING, READONLY)
INVOICE_DAYS = 14      # счёт на следующий период — за 14 дней до конца срока
EXPIRING_DAYS = 3      # «expiră în 3 zile»
READONLY_DAYS = 30     # сколько дней после начала режима чтения письмо о нём ещё уместно
WHO = "daily"


def windows(valid_until: date, grace_until: date, plan: str) -> list[tuple[str, date, date]]:
    """Таблица cloud.md › «Напоминания» как окна [с, до) по датам UTC.
    Счёт — только оплаченным: пробному нечего продлевать, ему предлагают абонемент."""
    d = timedelta
    rows: list[tuple[str, date, date]] = []
    if plan != "trial":
        rows.append((INVOICE, valid_until - d(days=INVOICE_DAYS), valid_until - d(days=EXPIRING_DAYS)))
    rows += [(EXPIRING, valid_until - d(days=EXPIRING_DAYS), valid_until),
             (EXPIRED, valid_until, grace_until - d(days=1)),
             (LAST_WARNING, grace_until - d(days=1), grace_until),
             (READONLY, grace_until, grace_until + d(days=READONLY_DAYS))]
    return rows


def due(valid_until: date, grace_until: date, plan: str, today: date) -> str | None:
    """Какое письмо по расписанию сегодня: ПОСЛЕДНЯЯ строка, в чьём окне сегодня.
    При короткой льготе окна накладываются, и поздняя строка точнее: при льготе 0
    в канун срока — «de mâine regim de citire», а не «expiră în 3 zile»."""
    kind = None
    for k, start, end in windows(valid_until, grace_until, plan):
        if start <= today < end:
            kind = k
    return kind


@dataclass
class Report:
    at: str = ""
    sent: list[tuple[str, str]] = field(default_factory=list)      # (clinic_id, kind)
    skipped: list[tuple[str, str]] = field(default_factory=list)   # (clinic_id, почему)
    failed: list[tuple[str, str]] = field(default_factory=list)    # (clinic_id, ошибка)
    cards: list[tuple[str, str]] = field(default_factory=list)     # (clinic_id, reference) — maib сказал OK
    sms: str = ""                                                   # итог SMS-части (S3) словами
    purged: int = 0                                                 # строк журнала старше срока снято
    links: int = 0                                                  # кодов ссылок ответа старше срока стёрто
    sessions: int = 0                                               # сессий кабинета с истёкшим сроком стёрто
    push_old: int = 0                                               # строк очереди уведомлений старше срока стёрто
    push: str = ""                                                  # итог отправки уведомлений словами
    terms: int = 0                                                  # клиник уведомлено о новой версии условий
    tech: int = 0                                                   # технических уведомлений поставлено

    def line(self) -> str:
        return (f"писем: {len(self.sent)}, пропущено: {len(self.skipped)}, ошибок: {len(self.failed)}, "
                f"картой оплачено: {len(self.cards)}" + (f"; SMS: {self.sms}" if self.sms else "")
                + (f"; журнал: снято {self.purged} строк старше {config.AUDIT_KEEP_DAYS} дн." if self.purged else "")
                + (f"; ссылки ответа: стёрто {self.links}" if self.links else "")
                + (f"; новые условия: {self.terms} клиник" if self.terms else "")
                + (f"; технические: {self.tech}" if self.tech else "")
                + (f"; уведомления: {self.push}" if self.push else "")
                + (f"; очередь уведомлений: стёрто {self.push_old}" if self.push_old else ""))


_SUBS = """SELECT c.*, s.plan, s.price, s.tier, s.sms_until, s.valid_until, s.grace_days
           FROM subscriptions s JOIN clinics c ON c.id = s.clinic_id
           WHERE s.valid_until IS NOT NULL AND s.cancelled_at IS NULL AND c.revoked_at IS NULL AND c.archived_at IS NULL
           ORDER BY c.created_at, c.id"""
# ⛔ отозванной (revoke.py) и архивной (archive.py) клинике — ни письма о сроке, ни ноты периода: «achitați» звало бы платить за
# лицензию, которую оплата не вернёт


def open_payment(con: sqlite3.Connection, clinic: sqlite3.Row, who: str = WHO) -> sqlite3.Row:
    """Открытый платёж клиники — или новый на тот же срок, что оплачивали в последний раз,
    в варианте, в котором идёт подписка (условия § 4.5: «în varianta în curs»; сменить его
    клиника может на странице оплаты — нота заменится). Один reference на всю серию писем
    периода: второго ожидающего платежа задача не заводит. `clinic` — строка _SUBS
    (клиника и её подписка). Цены у варианта нет — ValueError('amount') от create.
    Клиника в открытой общей ноте кабинета (26.10) — эта нота: своей ей не выставляется."""
    p = payments.debt_of(con, clinic["id"])
    if p is not None:
        return p
    last = con.execute("SELECT months FROM payments WHERE clinic_id=? AND status=? AND kind=? "
                       "ORDER BY id DESC LIMIT 1", (clinic["id"], payments.PAID, payments.LICENSE)).fetchone()
    months = int(last["months"]) if last and int(last["months"]) in payments.MONTHS else 1
    tier = tiers.current(clinic)
    return payments.create(con, clinic, months, payments.amount_for(clinic, tier, months), who, tier=tier)


def _one(con: sqlite3.Connection, row: sqlite3.Row, now: datetime, who: str, rep: Report) -> mail.Letter | None:
    """Письмо подписке на сегодня — СОБРАТЬ в её транзакции (нота периода и ссылка страницы
    оплаты пишутся в базу) или None: писать нечего, уже отправлено, некуда. Отправляет `daily`
    после commit; отметка `reminders` и строка журнала — в письме (`remind`, `code`)."""
    valid = db.parse_ts(row["valid_until"])
    if valid is None:
        return None
    grace = valid + timedelta(days=int(row["grace_days"]))
    kind = due(valid.date(), grace.date(), row["plan"], now.date())
    if kind is None:
        return None
    period = row["valid_until"]
    if con.execute("SELECT 1 FROM reminders WHERE subscription_id=? AND kind=? AND period=?",
                   (row["id"], kind, period)).fetchone():
        return None
    if not row["email"]:
        log.warning("напоминание %s клинике %s не отправлено: e-mail не указан", kind, row["id"])
        rep.skipped.append((row["id"], "нет e-mail"))
        return None
    pay = None
    if row["plan"] != "trial":
        p = open_payment(con, row, who)
        # карта — на странице оплаты клиники, кнопкой после галочки условий (23.10): ссылка maib
        # живёт минуты (maib.PAY_TTL) и рождается по клику, поэтому письмо несёт НАШУ страницу, не ссылку maib
        page = paylink.for_mail(con, row, who)
        pay = {"reference": p["reference"], "amount": int(p["amount"]), "months": int(p["months"]),
               "url": page if maib.enabled() else None, "page": page, "tier": p["tier"]}
        if p["kind"] == payments.CABINET:
            # общая нота: письмо называет её всю — сумма за все клиники, клиники поимённо
            lines = payments.lines_of(con, p["id"])
            pay["clinics"] = [ln["name"] for ln in lines]
    _push_term(con, row, kind, valid, grace, period)
    subject, body = mail.reminder_letter(kind, row["name"], row["plan"], valid, grace,
                                         int(row["grace_days"]), pay)
    # строка журнала после отправки: «<kind>, период до <дата>, на <ящик> (<куда>)»
    return mail.Letter(row["email"], subject, body, row["id"], who, f"{kind}, период до {period[:10]},",
                       f"напоминание {kind} клинике {row['id']}", code="reminder",
                       remind=(row["id"], kind, period))


def _push_term(con: sqlite3.Connection, row: sqlite3.Row, kind: str, valid: datetime, grace: datetime,
               period: str) -> None:
    """Уведомление о том же, что письмо дня, — в его транзакции. Ключ с клиникой: у записи с несколькими
    клиниками одно и то же окно наступает у каждой. Повтор письма назавтра (почта отказала) уведомления
    не повторяет."""
    cid, d, g = row["id"], push.day(valid), push.day(grace)
    trial = row["plan"] == "trial"
    if kind == INVOICE:
        push.event(con, cid, "invoice", f"{cid}:{period}", "invoice", "plati", many=push.Many("invoice_n"), d=d)
    elif kind == EXPIRING:
        if trial:
            push.event(con, cid, "expiring", f"{cid}:{period}", "expiring_trial", "plati", d=d)
        elif int(row["grace_days"]) <= 0:
            push.event(con, cid, "expiring", f"{cid}:{period}", "expiring_nograce", "plati", d=d)
        else:
            push.event(con, cid, "expiring", f"{cid}:{period}", "expiring", "plati", d=d, g=g)
    else:
        case = {EXPIRED: "expired_trial" if trial else "expired", LAST_WARNING: "last_warning",
                READONLY: "readonly"}[kind]
        push.event(con, cid, "expired", f"{cid}:{kind}:{period}", case, "plati", g=g)


def terms_pass(now: datetime) -> int:
    """Новые условия (terms.CURRENT): клинике, которая их ещё не приняла, — уведомление раз на версию. Только
    когда программа может их принять: хоть один компьютер клиники на выпуске с этой версией и лицензия идёт
    (как баннер программы, `terms_due`: активна или льгота). → сколько клиник уведомлено."""
    done = 0
    want = terms.version_key(terms.CURRENT)
    many = push.Many("terms_n", (("v", terms.CURRENT),))
    with db.connect(immediate=True) as con:
        for row in con.execute(_SUBS).fetchall():
            cid = row["id"]
            if license.state(db.parse_ts(row["valid_until"]), int(row["grace_days"]), now) not in ("active", "grace"):
                continue
            if terms.version_key(terms.latest(con, cid)) >= want:
                continue
            if not any(terms.carried(d["version"]) for d in fleet.of_clinic(con, cid)):
                continue
            mark = (push.MARK + cid, "terms", terms.CURRENT)
            if con.execute("SELECT 1 FROM reminders WHERE subscription_id=? AND kind=? AND period=?", mark).fetchone():
                continue
            # отметка — только когда уведомление легло: телефон, подключённый позже, его ещё получит
            if push.event(con, cid, "terms", f"{cid}:{terms.CURRENT}", "terms", "documente", many=many,
                          v=terms.CURRENT):
                con.execute("INSERT OR IGNORE INTO reminders(subscription_id, kind, period, sent_at) VALUES(?,?,?,?)",
                            (*mark, db.now_iso()))
                done += 1
    return done


# Группа «Tehnice». Сервер видит только «давно не было запроса»: выключен, без интернета, закрыт — одно и то же.
SILENT_FROM = 3        # переживает выходные: пятница вечером → понедельник утром ≈ 2,6 дня (у флота админки свой)
SILENT_UNTIL = 30      # дольше клиника, видимо, ушла — это видно во флоте админки, директору не напоминаем
LOST_MIN = 3           # 1–2 недоставленных в день — выключенный телефон пациента, обычное дело
LOST_SHARE = 10        # и не меньше этой доли отправленных за сутки, %
OUTDATED_DAYS = 14     # баннер обновления программа показывает сама; 14 дней — его не нажимают


def tech_pass(now: datetime, rel: download.Release | None) -> int:
    """Программа молчит, вчера не дошли SMS, версия старее выпуска → сколько уведомлений поставлено. Только клиникам с
    идущей лицензией: отозванная и архивная вне `_SUBS`, в режиме чтения тревога о компьютере не к месту. `rel` —
    последний выпуск, спрошенный у GitHub до транзакции."""
    added = 0
    yesterday = sms.local(now).date() - timedelta(days=1)
    with db.connect(immediate=True) as con:
        for row in con.execute(_SUBS).fetchall():
            cid = row["id"]
            if license.state(db.parse_ts(row["valid_until"]), int(row["grace_days"]), now) in ("active", "grace"):
                added += _silent(con, cid, now) + _lost(con, cid, yesterday) + _outdated(con, cid, now, rel)
    return added


def _silent(con: sqlite3.Connection, cid: str, now: datetime) -> int:
    """«Программа молчит» — одно уведомление на эпизод: ключ — последний выход на связь, он стоит, пока клиника молчит."""
    last = fleet.last_seen(con, cid)
    if last is None:
        return 0
    n = (now - last).days
    if not SILENT_FROM <= n <= SILENT_UNTIL:
        return 0
    case = "silent_sms" if _sms_waits(con, cid, last, now) else "silent"
    return push.event(con, cid, "silent", f"{cid}:{last.strftime(db.TS)}", case, "licenta", z=push.days(n))


def _sms_waits(con: sqlite3.Connection, cid: str, last: datetime, now: datetime) -> bool:
    """«Memento-urile SMS nu pleacă» — правда, только если модуль клиники открыт и SMS шли до молчания."""
    if sms.blocked(con, cid, sms.account(con, cid), now):
        return False
    since = (last - timedelta(days=SILENT_UNTIL)).strftime(db.TS)
    return con.execute("SELECT 1 FROM sms_messages WHERE clinic_id=? AND sent_at>=? LIMIT 1",
                       (cid, since)).fetchone() is not None


def _lost(con: sqlite3.Connection, cid: str, day: date) -> int:
    """«SMS не дошли» — по SMS, отправленным за сутки `day` по Кишинёву."""
    lost, sent = sms.lost_on(con, cid, day)
    if lost < LOST_MIN or lost * 100 < sent * LOST_SHARE:
        return 0
    return push.event(con, cid, "sms_lost", f"{cid}:{day.isoformat()}", "sms_lost", "sms", n=lost, u=sent)


def _outdated(con: sqlite3.Connection, cid: str, now: datetime, rel: download.Release | None) -> int:
    """«Старая версия» — компьютеры, выходившие на связь и не молчащие, старее выпуска, которому OUTDATED_DAYS.
    Ключ — выпуск: очередь помнит его push.KEEP_DAYS, тянущийся эпизод напомнит раз в месяц."""
    if rel is None or rel.published is None:
        return 0
    age = (now - rel.published).days
    if age < OUTDATED_DAYS:
        return 0
    old = fleet.outdated(con, cid, rel.version, now - timedelta(days=SILENT_FROM))
    key = f"{cid}:{rel.version}"
    if len(old) == 1:
        return push.event(con, cid, "outdated", key, "outdated", "licenta", o=old[0], r=rel.version, z=push.days(age))
    if old:
        return push.event(con, cid, "outdated", key, "outdated_n", "licenta", n=len(old), r=rel.version,
                          z=push.days(age))
    return 0


ATTEMPT_DAYS = 30      # попытку без окончательного ответа maib спрашивают не дольше месяца
CARDS_HOURS = 24       # ежечасный проход (cards) — только свежие попытки; старше — забота daily
CARDS_WHO = "cards"


def settle_cards(who: str, rep: Report, max_age: timedelta = timedelta(days=ATTEMPT_DAYS)) -> None:
    """Каждая попытка оплаты картой без окончательного ответа maib (pay_attempts.final = 0):
    спросить статус checkout (maib.info) и применить (payments.settle). Callback мог не дойти; истина у maib
    и без него. Окончательный ответ (OK, FAILED, TIMEOUT протухшей ссылки) закрывает
    попытку — назавтра её не спрашивают, и «card_failed» не пишется каждый день (23.10).
    Оплачено — файл письмом, как из админки. maib не ответил — в отчёт, не в
    падение задачи: письма клиникам от этого не зависят.
    ⭐ Нота могла закрыться ДРУГИМ путём (перевод подтверждён), а карта по её попытке —
    пройти потом: попытка остаётся открытой, и задача зачтёт второй платёж (credit_again)."""
    if not maib.enabled():
        return
    since = (datetime.now(timezone.utc) - max_age).strftime(db.TS)
    with db.connect() as con:
        rows = con.execute("""SELECT a.provider_id, a.payment_id, p.reference, p.clinic_id
                              FROM pay_attempts a JOIN payments p ON p.id = a.payment_id
                              WHERE a.final=0 AND a.created_at>=? ORDER BY a.created_at""",
                           (since,)).fetchall()
    for p in rows:
        try:
            truth = maib.info(p["provider_id"])
        except maib.MaibError as e:
            log.warning("maib про %s не ответил: %s", p["reference"], e)
            rep.skipped.append((p["clinic_id"], f"maib не ответил про {p['reference']}"))
            continue
        try:
            # callback и /pay/ok пишут ту же строку; письмо — после commit
            with payments.outbox() as box, db.connect(immediate=True) as con:
                # попытка могла переехать на другую строку (зачёт повторного платежа) — платёж по ней
                fresh = payments.by_pay_id(con, p["provider_id"])
                outcome = payments.settle(con, fresh, truth, who)
                if outcome == payments.SETTLED_PAID:
                    box.add(payments.notify_paid(con, fresh, who))
                    rep.cards.append((p["clinic_id"], p["reference"]))
        except Exception as e:  # noqa: BLE001 — один платёж не останавливает остальных
            log.error("платёж картой %s: %r", p["reference"], e)
            rep.failed.append((p["clinic_id"], repr(e)))


def sms_daily(rep: Report, now: datetime, send, who: str) -> None:
    """SMS-пакет (S3, sms.md › «Ежедневная задача»): сгорание пакетов (S0), опрос
    статусов без уведомления, сверка имён с sms.md, «Au rămas N SMS» клиникам,
    письма о конце года имени, баланс sms.md против проданного. Каждая часть — своя; сбой одной записывается
    и не останавливает ни остальные, ни письма о подписках."""
    parts: list[str] = []
    try:
        burned = sms.expire(now, who)
        polled = sms.poll(now, who)
        parts.append(f"статусов {polled['checked']}"
                     + (f" (не получено {polled['failed']})" if polled["failed"] else ""))
        if smsmd.enabled():
            try:
                al = sms.sync_aliases(who, send)
                parts.append(f"имён одобрено {al['active']}, отказано {al['rejected']}")
            except (smsmd.Unanswered, smsmd.Refused) as e:
                rep.skipped.append(("_sms", f"имена sms.md не сверены: {e}"))
        low = sms.low_letters(send, who)
        parts.append(f"писем об остатке {len(low)}")
        years = sms.year_letters(now, send, who)
        if years:
            parts.append(f"писем о годе имени {len(years)}")
        fc = sms.float_check(now)
        if fc["error"]:
            rep.skipped.append(("_sms", f"баланс sms.md не получен: {fc['error']}"))
        elif fc["balance"] is not None:
            parts.append(f"баланс sms.md {fc['balance']} MDL против {fc['owed']} сегм. долга"
                         + (" — тревога Олегу" if fc["alarm"] else ""))
        if burned:
            parts.append(f"сгорело {burned} сегм.")
    except Exception as e:  # noqa: BLE001 — SMS-часть не останавливает письма о подписках
        log.error("SMS-часть задачи: %r", e)
        rep.failed.append(("_sms", repr(e)))
    rep.sms = ", ".join(parts)


def purge_audit(con: sqlite3.Connection, now: datetime) -> int:
    """Срок хранения журнала (29.10, план § 2.4 п. 3): строки `audit` старше config.AUDIT_KEEP_DAYS
    снимаются — в них IP заявок, кодов и входов, а политика § 5 обещает, что технические журналы
    стираются сами. Строка `daily` об этом проходе остаётся (её пишет сам проход, после)."""
    edge = (now - timedelta(days=config.AUDIT_KEEP_DAYS)).strftime(db.TS)
    return con.execute("DELETE FROM audit WHERE at < ?", (edge,)).rowcount


def daily(now: datetime | None = None, send=mail.send, who: str = WHO) -> Report:
    """Один проход по всем подпискам. `now` подставляется в тестах; письма — через `send`."""
    now = now or datetime.now(timezone.utc)
    rep = Report(at=now.strftime(db.TS))
    settle_cards(who, rep)     # сперва оплаты: продлённая подписка сегодня писем не ждёт
    sms_daily(rep, now, send, who)
    try:
        with db.connect(immediate=True) as con:
            rep.purged = purge_audit(con, now)
            rep.links = plink.purge(con, now)       # коды ответа пациента: через LINK_KEEP_DAYS после визита
            rep.sessions = pwa.purge(con, now)      # сессии кабинета с истёкшим сроком: кука без строки не пускает
            rep.push_old = push.purge(con, now)
    except Exception as e:  # noqa: BLE001 — срок журнала не останавливает письма о подписках
        log.error("срок журнала: %r", e)
        rep.failed.append(("_audit", repr(e)))
    with db.connect() as con:
        subs = con.execute(_SUBS).fetchall()
    for row in subs:
        try:
            with db.connect(immediate=True) as con:
                letter = _one(con, row, now, who, rep)
            # письмо — после commit: почта думает не под замком записи и не внутри транзакции
            if letter is None:
                continue
            if mail.deliver(letter, via=send):
                rep.failed.append((row["id"], letter.error))
            else:
                rep.sent.append((row["id"], letter.remind[1]))
        except Exception as e:  # noqa: BLE001 — одна клиника не останавливает остальных
            log.error("напоминания клинике %s: %r", row["id"], e)
            rep.failed.append((row["id"], repr(e)))
    try:
        rep.terms = terms_pass(now)
    except Exception as e:  # noqa: BLE001 — уведомление об условиях не останавливает отчёт задачи
        log.error("новые условия: %r", e)
        rep.failed.append(("_terms", repr(e)))
    try:
        rep.tech = tech_pass(now, download.latest())
    except Exception as e:  # noqa: BLE001 — технические уведомления не останавливают отчёт задачи
        log.error("технические уведомления: %r", e)
        rep.failed.append(("_tech", repr(e)))
    _push(rep)
    with db.connect(immediate=True) as con:
        db.audit(con, who, "daily", None, f"на {rep.at}: {rep.line()}")
    return rep


def _push(rep: Report) -> None:
    """Очередь уведомлений — после писем, вне транзакций: досылает и то, что не ушло после запроса
    (процесс умер, служба отвечала 5xx)."""
    try:
        done = push.flush()
    except Exception as e:  # noqa: BLE001 — уведомления не останавливают отчёт задачи
        log.error("уведомления: %r", e)
        rep.failed.append(("_push", repr(e)))
        return
    if done.sent or done.gone or done.retry or done.refused or done.dropped:
        rep.push = done.line()


def cards(who: str = CARDS_WHO) -> Report:
    """Ежечасный проход (02.11): только settle_cards для попыток моложе CARDS_HOURS. Писем о
    сроке, SMS и журнала здесь нет — это daily. Строки «прошёл» в журнал не пишет: 24 строки в
    сутки ничего не говорят, а оплата и так оставляет свои (payment_paid, issue, mail)."""
    rep = Report(at=datetime.now(timezone.utc).strftime(db.TS))
    settle_cards(who, rep, timedelta(hours=CARDS_HOURS))
    _push(rep)
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("daily", help="напоминания по таблице cloud.md за сегодня")
    d.add_argument("--at", help="подставная дата-время YYYY-MM-DDTHH:MM:SSZ (по умолчанию сейчас, UTC)")
    sub.add_parser("cards", help=f"раз в час: оплаты картой моложе {CARDS_HOURS} ч — спросить maib и зачесть")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if a.cmd == "cards":
        db.init()
        rep = cards()
        for cid, ref in rep.cards:
            print(f"оплачено картой {ref} {cid}")
        for cid, why in rep.skipped:
            print(f"пропущено {cid}: {why}")
        for cid, err in rep.failed:
            print(f"ошибка {cid}: {err}")
        if rep.push:
            print(f"уведомления: {rep.push}")
        tail = (f"картой оплачено: {len(rep.cards)}, maib не ответил: {len(rep.skipped)}, ошибок: {len(rep.failed)}"
                if maib.enabled() else "DP_MAIB_* пусты — карт нет, спрашивать некого")
        print(f"{rep.at}: {tail}")
        return 1 if rep.failed else 0
    now = None
    if a.at:
        now = db.parse_ts(a.at)
        if now is None:
            ap.error("--at: ожидается YYYY-MM-DDTHH:MM:SSZ")
    db.init()
    rep = daily(now)
    for cid, ref in rep.cards:
        print(f"оплачено картой {ref} {cid}")
    for cid, kind in rep.sent:
        print(f"отправлено {kind} {cid}")
    for cid, why in rep.skipped:
        print(f"пропущено {cid}: {why}")
    for cid, err in rep.failed:
        print(f"ошибка {cid}: {err}")
    print(f"{rep.at}: {rep.line()}")
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
