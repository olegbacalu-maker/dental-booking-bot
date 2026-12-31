"""Ежедневная задача (L9): состояние каждой подписки → что сегодня отправить.

Раз в сутки из cron или кнопкой админки — `python -m app.jobs daily` (`--at` — подставное время, UTC); раз в час —
`python -m app.jobs cards`, только оплаты картой моложе суток (cloud.md › «Напоминания»).
"""
from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from . import (cereri, config, copii, db, download, fleet, license, mail, maib, oameni, optiune, paylink, payments, phones, plicuri,
               plink, porunci, push, pwa, sms, smsmd, terms, tiers, vizite)

log = logging.getLogger("cloud.jobs")

INVOICE, EXPIRING, EXPIRED, LAST_WARNING, READONLY = (
    "invoice", "expiring", "expired", "last_warning", "readonly")
KINDS = (INVOICE, EXPIRING, EXPIRED, LAST_WARNING, READONLY)
INVOICE_DAYS = 14      # счёт на следующий период — за 14 дней до конца срока
EXPIRING_DAYS = 3      # «expiră în 3 zile»
READONLY_DAYS = 30     # сколько дней после начала режима чтения письмо о нём ещё уместно
WHO = "daily"


# окна, а не точки: после простоя сервера — письмо той строки, в чьём окне сегодня, а не все пропущенные подряд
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
    sms: str = ""                                                   # итог SMS-части словами
    purged: int = 0                                                 # строк журнала старше срока снято
    links: int = 0                                                  # кодов ссылок ответа старше срока стёрто
    sessions: int = 0                                               # сессий кабинета с истёкшим сроком стёрто
    cereri: int = 0                                                 # посылок и телефонов брони старше срока стёрто
    copii: int = 0                                                  # файлов погашенных и ничьих копий стёрто
    push_old: int = 0                                               # строк очереди уведомлений старше срока стёрто
    push: str = ""                                                  # итог отправки уведомлений словами
    optiune: int = 0                                                # копий, чьё право кончилось, стёрто по сроку
    terms: int = 0                                                  # клиник уведомлено о новой версии условий
    tech: int = 0                                                   # технических уведомлений поставлено

    def line(self) -> str:
        return (f"писем: {len(self.sent)}, пропущено: {len(self.skipped)}, ошибок: {len(self.failed)}, "
                f"картой оплачено: {len(self.cards)}" + (f"; SMS: {self.sms}" if self.sms else "")
                + (f"; журнал: снято {self.purged} строк старше {config.AUDIT_KEEP_DAYS} дн." if self.purged else "")
                + (f"; ссылки ответа: стёрто {self.links}" if self.links else "")
                + (f"; копии по сроку: стёрто {self.optiune}" if self.optiune else "")
                + (f"; новые условия: {self.terms} клиник" if self.terms else "")
                + (f"; технические: {self.tech}" if self.tech else "")
                + (f"; уведомления: {self.push}" if self.push else "")
                + (f"; очередь уведомлений: стёрто {self.push_old}" if self.push_old else ""))


_SUBS = """SELECT c.*, s.plan, s.price, s.tier, s.sms_until, s.valid_until, s.grace_days, s.copie, s.copie_rest, s.copie_gratie
           FROM subscriptions s JOIN clinics c ON c.id = s.clinic_id
           WHERE s.valid_until IS NOT NULL AND s.cancelled_at IS NULL AND c.revoked_at IS NULL AND c.archived_at IS NULL
           ORDER BY c.created_at, c.id"""
# отозванной (revoke.py) и архивной (archive.py) клинике — ни письма о сроке, ни ноты периода: «achitați» звало бы платить за
# лицензию, которую оплата не вернёт


def open_payment(con: sqlite3.Connection, clinic: sqlite3.Row, who: str = WHO) -> sqlite3.Row:
    """Открытый долг клиники (своя нота или строка общей) — или новая нота на прежний срок; `clinic` — строка _SUBS."""
    p = payments.debt_of(con, clinic["id"])
    if p is not None:
        return p
    # один reference на всю серию писем периода; вариант — текущий (условия § 4.5 «în varianta în curs»,
    # сменить можно на странице оплаты); цены у варианта нет — ValueError('amount') от create
    last = con.execute("SELECT months FROM payments WHERE clinic_id=? AND status=? AND kind=? "
                       "ORDER BY id DESC LIMIT 1", (clinic["id"], payments.PAID, payments.LICENSE)).fetchone()
    months = int(last["months"]) if last and int(last["months"]) in payments.MONTHS else 1
    tier = tiers.current(clinic)
    # столько людей, сколько в подписке; этого числа у варианта больше нет — наибольшее из продаваемых
    copie = payments.pastrat(con, clinic["id"], clinic, tier)
    copie = tiers.copie_sold(tier)[-1] if copie is None else copie
    return payments.create(con, clinic, months, payments.amount_for(clinic, tier, months, copie), who, tier=tier, copie=copie)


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
        # карта — на странице оплаты клиники, кнопкой после галочки условий: ссылка maib
        # живёт минуты (maib.PAY_TTL) и рождается по клику, поэтому письмо несёт НАШУ страницу, не ссылку maib
        page = paylink.for_mail(con, row, who)
        pay = {"reference": p["reference"], "amount": int(p["amount"]), "months": int(p["months"]),
               "url": page if maib.enabled() else None, "page": page, "tier": p["tier"], "copie": int(p["copie"])}
        if p["kind"] == payments.CABINET:
            # общая нота: письмо называет её всю — сумма за все клиники, клиники поимённо
            lines = payments.lines_of(con, p["id"])
            pay["clinics"] = [ln["name"] for ln in lines]
    _push_term(con, row, kind, valid, grace, period)
    subject, body = mail.reminder_letter(kind, row["name"], row["plan"], valid, grace,
                                         int(row["grace_days"]), pay, card_on=maib.enabled(),
                                         phones=payments.trebuie_ales(con, row["id"], row))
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


def copii_pass(rep: Report, now: datetime, send, who: str) -> None:
    """Копии для телефонов: день «людей больше, чем мест», письмо о стирании, стирание. Каждая клиника — своими транзакциями."""
    with db.connect() as con:
        gone = optiune.expirate(con, now)
        live = [r["id"] for r in con.execute("SELECT DISTINCT clinic_id AS id FROM phones WHERE off_at IS NULL ORDER BY clinic_id")]
    for cid in live:
        try:
            with db.connect(immediate=True) as con:
                key = plicuri.key_of(con, cid, None)
                if key is not None:
                    oameni.numara(con, cid, key["kid"], now)
        except Exception as e:  # noqa: BLE001 — одна клиника не останавливает остальных
            log.error("места телефонов %s: %s", cid, type(e).__name__)
            rep.failed.append((cid, type(e).__name__))
    for cid in gone:
        try:
            _copie(rep, cid, now, send, who)
        except Exception as e:  # noqa: BLE001 — одна клиника не останавливает остальных
            log.error("срок копии %s: %s", cid, type(e).__name__)
            rep.failed.append((cid, type(e).__name__))


def _copie(rep: Report, cid: str, now: datetime, send, who: str) -> None:
    with db.connect(immediate=True) as con:
        # оплата могла прийти, пока задача шла: право спрашивается заново в той же транзакции, что и стирает
        clinic = con.execute("SELECT * FROM clinics WHERE id=?", (cid,)).fetchone()
        if clinic is None:
            return
        if optiune.e_timpul(con, clinic, now):
            optiune.sterge(con, cid, now, who)
            rep.optiune += 1
            return
        letter = optiune.scrisoare(con, clinic, now, who)
        if letter is None:
            if optiune.fara_adresa(con, clinic, now):
                rep.skipped.append((cid, "письмо о стирании копии: нет e-mail, копия не стирается"))
            return
    if mail.deliver(letter, via=send):
        rep.failed.append((cid, letter.error))
        return
    with db.connect(immediate=True) as con:
        optiune.anuntat(con, cid, now)
    rep.sent.append((cid, "copie"))


# Группа «Tehnice». Сервер видит только «давно не было запроса»: выключен, без интернета, закрыт — одно и то же.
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
    if not fleet.CLINIC_SILENT_DAYS <= n <= SILENT_UNTIL:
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
    old = fleet.outdated(con, cid, rel.version, now - timedelta(days=fleet.CLINIC_SILENT_DAYS))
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
    """Каждая попытка оплаты картой без окончательного ответа maib: спросить статус и применить (payments.settle)."""
    if not maib.enabled():
        return
    # callback мог не дойти — истина у maib; окончательный ответ закрывает попытку, а попытка ноты, закрытой другим
    # путём, остаётся открытой: прошедшая потом карта зачтётся вторым платежом (credit_again)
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
    """SMS-часть задачи (sms.md › «Ежедневная задача»): сбой записывается и не останавливает письма о подписках."""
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
    """Строки `audit` старше config.AUDIT_KEEP_DAYS (IP заявок, кодов, входов): политика § 5 обещает автоудаление."""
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
            payments.rest_expirate(con, now, who)
            vizite.purge(con, now)
            rep.links = plink.purge(con, now)       # коды ответа пациента: через LINK_KEEP_DAYS после визита
            rep.sessions = pwa.purge(con, now)      # сессии кабинета с истёкшим сроком: кука без строки не пускает
            rep.push_old = push.purge(con, now)
    except Exception as e:  # noqa: BLE001 — срок журнала не останавливает письма о подписках
        log.error("срок журнала: %r", e)
        rep.failed.append(("_audit", repr(e)))
    with db.connect() as con:
        subs = con.execute(_SUBS).fetchall()
    # каждая подписка — своя транзакция: отказ почты или ошибка одной клиники не трогает остальных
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
    if phones.ON:
        copii_pass(rep, now, send, who)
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
    """Ежечасный проход: settle_cards моложе CARDS_HOURS и сроки заявок; строки «прошёл» нет — оплата оставляет свои."""
    rep = Report(at=datetime.now(timezone.utc).strftime(db.TS))
    settle_cards(who, rep, timedelta(hours=CARDS_HOURS))
    try:
        with db.connect(immediate=True) as con:
            rep.cereri = cereri.hourly(con, datetime.now(timezone.utc))
    except Exception as e:  # noqa: BLE001 — чистка заявок не должна остановить уведомления об оплате
        # без трассировки и текста: строка базы попала бы в журнал сервера
        log.error("заявки: чистка не удалась (%s)", type(e).__name__)
        rep.failed.append(("cereri", type(e).__name__))
    try:
        with db.connect(immediate=True) as con:
            rep.cereri += porunci.purge(con, datetime.now(timezone.utc))
    except Exception as e:  # noqa: BLE001 — чистка поручений не должна остановить уведомления об оплате
        log.error("поручения: чистка не удалась (%s)", type(e).__name__)
        rep.failed.append(("porunci", type(e).__name__))
    try:
        # файл удалённой или погашенной копии, который не стёрся сразу; папки нет — копий ещё не было
        if config.DEPOZIT_URL or config.DEPOZIT.is_dir():
            rep.copii = copii.curata()
    except Exception as e:  # noqa: BLE001 — хранилище не должно остановить уведомления об оплате
        log.error("копии: уборка не удалась (%s)", type(e).__name__)
        rep.failed.append(("copii", type(e).__name__))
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
        if rep.cereri:
            print(f"заявки: стёрто по сроку {rep.cereri}")
        if rep.copii:
            print(f"копии: стёрто файлов {rep.copii}")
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
