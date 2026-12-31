"""Ноты и оплата: reference, продление с якорем, карта maib, общая нота (docs/dentpilot-2/cloud.md › «Оплата»)."""
from __future__ import annotations

import calendar
import contextlib
import json
import logging
import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from . import db, license, maib, mail, optiune, push, receipts, renounce, revoke, sms, tiers

log = logging.getLogger("cloud.payments")

PENDING, PAID, REJECTED = "pending", "paid", "rejected"
TRANSFER, CARD = "transfer", "card"
# Вид платежа (S3): абонемент, пополнение SMS или год своего имени отправителя.
# У пополнения `months` = 0, `sms_units` — сколько начислить при подтверждении; у
# имени `months` = 0 и `sms_units` пуст. Открытый платёж каждого вида у клиники
# один — запросы о «ожидающей ноте» всюду называют вид.
LICENSE, SMS, SMS_NAME = "license", "sms", "sms_name"
# Общая нота кабинета: `months` = 0 и `tier` пуст — срок и вариант у каждой строки.
CABINET = "cabinet"
# Остаток опции «телефон сотрудника» среди срока: `months` = 0, `copie` людей до `copie_to`; `tier` — вариант,
# с которым она куплена: больше людей, чем даёт нынешний, — вместе с переходом на него.
COPIE = "copie"
INVOICE_DAYS = 14         # за столько дней до конца срока выставляется продление: смена ступени идёт уже в нём, без доплаты
REST_TINE = timedelta(days=7)     # столько держится сумма остатка
GROUP_MAX = 10            # клиник в общей ноте: cont de plată со строками — одна страница A4
HELD = "held"             # ValueError: у клиники открытая общая нота — своя не выставляется
# Сроки — как на сайте: месяц или год; год стоит 11 месячных — «o lună gratuită» в карточке цены сайта.
MONTHS = (1, 12)
BILLED = {1: 1, 12: 11}
# основание первой выдачи клиники из «Adaugă clinică» (сразу платной): по нему `_prolong` считает период
# от дня заведения, иначе срок на оплату стал бы бесплатными днями сверх оплаченного
ADVANCE = "clinică nouă în cont: până la plata primei note"
# Исходы settle: подтверждён сейчас · уже не в ожидании · maib ещё ждёт · не прошёл
SETTLED_PAID, SETTLED_ALREADY, SETTLED_WAITING, SETTLED_FAILED = "paid", "already", "waiting", "failed"


def add_months(dt: datetime, n: int, day: int | None = None) -> datetime:
    """Календарные месяцы с концом месяца и временем суток; `day` — число-якорь вместо числа `dt`."""
    month0 = dt.month - 1 + n
    year, month = dt.year + month0 // 12, month0 % 12 + 1
    day = min(day or dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def amount(months: int, price: int) -> int:
    """Сумма по прайсу за срок из MONTHS: год — 11 месячных."""
    return BILLED[months] * price


def anchor_day(valid_until: datetime | None, now: datetime, anchor: int | None) -> int:
    """Число продления: срока нет — сегодняшнее; срок стоит на якоре (с обрезкой концом месяца) — якорь; иначе его."""
    if valid_until is None or valid_until < now:
        return now.day
    last = calendar.monthrange(valid_until.year, valid_until.month)[1]
    return anchor if anchor and valid_until.day == min(anchor, last) else valid_until.day


def extend_from(valid_until: datetime | None, months: int, now: datetime,
                anchor: int | None = None) -> datetime:
    base = now if valid_until is None or valid_until < now else valid_until
    return add_months(base, months, anchor_day(valid_until, now, anchor))


def next_reference(con: sqlite3.Connection, now: datetime) -> str:
    year = now.year
    row = con.execute("SELECT reference FROM payments WHERE reference LIKE ? ORDER BY reference DESC LIMIT 1",
                      (f"DP-{year}-%",)).fetchone()
    last = int(row[0].rsplit("-", 1)[1]) if row else 0
    return f"DP-{year}-{last + 1:06d}"


def create(con: sqlite3.Connection, clinic: sqlite3.Row, months: int, amount: int, who: str,
           tier: str = tiers.PLUS, terms: bool = False, note: str = "", copie: int = 0) -> sqlite3.Row:
    """Нота абонемента, с опцией на `copie` человек; `terms` — условия отмечены (время — в terms_at), `note` — хвост строки журнала."""
    if months not in MONTHS:
        raise ValueError("months")
    if tier not in tiers.TIERS:
        raise ValueError("tier")
    if amount <= 0:
        raise ValueError("amount")
    now = datetime.now(timezone.utc)
    ref = next_reference(con, now)
    con.execute("""INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, tier,
                                        terms_at, created_at, copie)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (clinic["id"], amount, "MDL", TRANSFER, PENDING, ref, months, tier,
                 db.now_iso() if terms else None, db.now_iso(), copie))
    db.audit(con, who, "payment_new", clinic["id"],
             f"{ref}: {amount} MDL за {months} мес., {tiers.NAME[tier]}{_oameni(copie)}, перевод"
             + (", условия приняты" if terms else "") + (f"; {note}" if note else ""))
    return con.execute("SELECT * FROM payments WHERE reference=?", (ref,)).fetchone()


def amount_for(sub: sqlite3.Row | None, tier: str, months: int, copie: int = 0) -> int:
    """Сумма ноты варианта, с опцией на `copie` человек, за срок по прайсу; 0 — вариант или ступень не продаётся."""
    price, more = tiers.price(sub, tier), tiers.copie_price(tier, copie)
    return amount(months, price + more) if months in MONTHS and price and (more or not copie) else 0


CREATED, EXISTS, REPLACED = "created", "exists", "replaced"


def choose(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, months: int, who: str, copie: int | None,
           terms: bool = True) -> tuple[sqlite3.Row, str]:
    """Выбор клиники на странице оплаты или в кабинете → (нота, CREATED | EXISTS | REPLACED); `copie` None — об опции форма не спрашивала."""
    # та же нота — она же (сумму мог выставить админ со скидкой); другая заменяется: долг один, а оплату
    # по прежнему reference зачтёт credit_again
    if months not in MONTHS:
        raise ValueError("months")
    if group_of(con, clinic["id"]) is not None:
        raise ValueError(HELD)
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    if (amount_for(sub, tier, months) if tier in tiers.TIERS else 0) <= 0:
        raise ValueError("tier")
    old = open_of(con, clinic["id"])
    # та же нота — раньше проверки ступени: выставленное с опцией платится и после того, как её сняли с продажи
    same = old is not None and (old["tier"] or tiers.PLUS) == tier and int(old["months"]) == months and copie in (None, int(old["copie"]))
    if not same:
        copie = copie_nota(con, clinic, sub, tier, copie)
        same = old is not None and (old["tier"] or tiers.PLUS) == tier and int(old["months"]) == months and int(old["copie"]) == copie
    if same:
        if terms and not old["terms_at"]:
            con.execute("UPDATE payments SET terms_at=? WHERE id=?", (db.now_iso(), old["id"]))
        return con.execute("SELECT * FROM payments WHERE id=?", (old["id"],)).fetchone(), EXISTS
    if old is not None:
        reject(con, old, f"заменена: клиника выбрала {tiers.NAME[tier]}, {months} мес.{_oameni(copie)}", who)
    p = create(con, clinic, months, amount_for(sub, tier, months, copie), who, tier=tier, terms=terms,
               note=f"взамен {old['reference']}" if old is not None else "", copie=copie)
    _rest_de_prisos(con, clinic["id"], copie, p["reference"], who)
    return p, (REPLACED if old is not None else CREATED)


def create_pack(con: sqlite3.Connection, clinic: sqlite3.Row, units: int, amount: int, who: str,
                terms: bool = False) -> sqlite3.Row:
    """Нота за пакет SMS (kind=sms): тот же reference, тот же путь оплаты; при
    подтверждении начисляется пакет, а не срок (confirm). `terms` — клиника отметила условия,
    заказывая пакет (кабинет): время ложится в terms_at; программа заказывает без галочки."""
    if units <= 0 or amount <= 0:
        raise ValueError("amount")
    ref = next_reference(con, datetime.now(timezone.utc))
    con.execute("""INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, kind,
                                        sms_units, terms_at, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (clinic["id"], amount, "MDL", TRANSFER, PENDING, ref, 0, SMS, units,
                 db.now_iso() if terms else None, db.now_iso()))
    db.audit(con, who, "payment_new", clinic["id"], f"{ref}: {amount} MDL за пакет {units} SMS, перевод"
             + (", условия приняты" if terms else ""))
    return con.execute("SELECT * FROM payments WHERE reference=?", (ref,)).fetchone()


def mark_terms(con: sqlite3.Connection, payment: sqlite3.Row) -> bool:
    """Клиника отметила условия перед оплатой УЖЕ выставленной ноты (карта по `ref`: нота SMS из
    программы, общая нота): время — в terms_at, один раз; отмеченное раньше не переписывается.
    → отмечена ли сейчас (было пусто): по этому кабинет пишет акт один раз на ноту (web.cont_terms)."""
    return con.execute("UPDATE payments SET terms_at=? WHERE id=? AND terms_at IS NULL",
                       (db.now_iso(), payment["id"])).rowcount == 1


def create_name(con: sqlite3.Connection, clinic: sqlite3.Row, amount: int, who: str,
                terms: bool = False) -> sqlite3.Row:
    """Нота за год своего имени отправителя (kind=sms_name); `terms` — как у пакета."""
    if amount <= 0:
        raise ValueError("amount")
    ref = next_reference(con, datetime.now(timezone.utc))
    con.execute("""INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, kind,
                                        terms_at, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (clinic["id"], amount, "MDL", TRANSFER, PENDING, ref, 0, SMS_NAME,
                 db.now_iso() if terms else None, db.now_iso()))
    db.audit(con, who, "payment_new", clinic["id"], f"{ref}: {amount} MDL за год имени отправителя, перевод"
             + (", условия приняты" if terms else ""))
    return con.execute("SELECT * FROM payments WHERE reference=?", (ref,)).fetchone()


def open_of(con: sqlite3.Connection, clinic_id: str, kind: str = LICENSE) -> sqlite3.Row | None:
    """Ожидающая нота клиники этого вида — одна на вид."""
    return con.execute("SELECT * FROM payments WHERE clinic_id=? AND status=? AND kind=? ORDER BY id DESC LIMIT 1",
                       (clinic_id, PENDING, kind)).fetchone()


# ---------- общая нота кабинета ----------


def lines_of(con: sqlite3.Connection, payment_id: int) -> list:
    """Строки общей ноты с названием и адресом клиники — порядок клиник кабинета."""
    return con.execute("SELECT l.*, c.name, c.address FROM payment_lines l JOIN clinics c ON c.id = l.clinic_id "
                       "WHERE l.payment_id=? ORDER BY c.created_at, c.rowid", (payment_id,)).fetchall()


def group_of(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    """Открытая общая нота, в которой есть эта клиника."""
    return con.execute("SELECT p.* FROM payments p JOIN payment_lines l ON l.payment_id = p.id "
                       "WHERE l.clinic_id=? AND p.status=? AND p.kind=? ORDER BY p.id DESC LIMIT 1",
                       (clinic_id, PENDING, CABINET)).fetchone()


def debt_of(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    """Открытый долг клиники за абонемент: своя нота или общая, где она есть (одно из двух)."""
    return open_of(con, clinic_id) or group_of(con, clinic_id)


def of_clinic(con: sqlite3.Connection, clinic_id: str) -> list:
    """Ноты клиники, свои и общие, новые сверху; `luni_c` — срок этой клиники, `inapoi` — деньги за опцию пора вернуть."""
    mark = "EXISTS(SELECT 1 FROM audit a WHERE a.what=? AND a.clinic_id=p.clinic_id AND substr(a.detail,1,length(p.reference)+1)=p.reference||':')"
    return con.execute("SELECT p.*, COALESCE((SELECT l.months FROM payment_lines l WHERE l.payment_id=p.id AND l.clinic_id=?), p.months) AS luni_c, "
                       f"(p.kind=? AND p.status=? AND {mark} AND NOT {mark}) AS inapoi FROM payments p WHERE p.clinic_id=? OR p.id IN "
                       "(SELECT payment_id FROM payment_lines WHERE clinic_id=?) ORDER BY p.id DESC",
                       (clinic_id, COPIE, PAID, FARA_DREPT, INTORS, clinic_id, clinic_id)).fetchall()


def create_group(con: sqlite3.Connection, payer: sqlite3.Row, picks: list, who: str,
                 terms: bool = True) -> tuple[sqlite3.Row, list[str]]:
    """Общая нота `picks` [(клиника, вариант, срок, людей с опцией или None)] у `payer` → (нота, reference заменённых: долг у клиники один)."""
    if not picks:
        raise ValueError("empty")
    if len(picks) > GROUP_MAX:
        raise ValueError("too_many")
    rows = []
    for clinic, tier, months, copie in picks:
        if months not in MONTHS:
            raise ValueError("months")
        sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
        if (amount_for(sub, tier, months) if tier in tiers.TIERS else 0) <= 0:
            raise ValueError("tier")
        copie = copie_nota(con, clinic, sub, tier, copie)
        rows.append((clinic, tier, months, amount_for(sub, tier, months, copie), copie))
    p, replaced = _group(con, payer, rows, who, terms)
    for clinic, *_, copie in rows:
        _rest_de_prisos(con, clinic["id"], copie, p["reference"], who)
    return p, replaced


def _group(con: sqlite3.Connection, payer: sqlite3.Row, rows: list, who: str, terms: bool) -> tuple[sqlite3.Row, list[str]]:
    """Записать общую ноту строками `rows` [(клиника, вариант, срок, сумма, людей с опцией)], уже проверенными."""
    now = datetime.now(timezone.utc)
    ref = next_reference(con, now)
    replaced = []
    olds = {}
    for clinic, *_ in rows:
        for p in (group_of(con, clinic["id"]), open_of(con, clinic["id"])):
            if p is not None:
                olds[p["id"]] = p
    for p in olds.values():
        reject(con, p, f"заменена общей нотой {ref}", who)
        replaced.append(p["reference"])
    total = sum(a for _, _, _, a, _ in rows)
    con.execute("""INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, kind,
                                        terms_at, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (payer["id"], total, "MDL", TRANSFER, PENDING, ref, 0, CABINET,
                 db.now_iso() if terms else None, db.now_iso()))
    p = con.execute("SELECT * FROM payments WHERE reference=?", (ref,)).fetchone()
    for clinic, tier, months, a, copie in rows:
        con.execute("INSERT INTO payment_lines(payment_id, clinic_id, tier, months, amount, copie) VALUES(?,?,?,?,?,?)",
                    (p["id"], clinic["id"], tier, months, a, copie))
    what = "; ".join(f"{c['name']} — {tiers.NAME[t]}, {m} мес.{_oameni(n)}, {a} MDL" for c, t, m, a, n in rows)
    db.audit(con, who, "payment_new", payer["id"],
             f"{ref}: {total} MDL, общая нота ({len(rows)} клиник: {what}), перевод"
             + (", условия приняты" if terms else "") + (f"; взамен {', '.join(replaced)}" if replaced else ""))
    return p, replaced


# ---------- опция «телефон сотрудника» ----------
# Число людей идёт в ноте продления вместе с вариантом, а среди срока покупается остатком: одна дата конца на всё.

# ValueError: почему ноты с опцией нет
OPT_ALEGE, OPT_NU, OPT_ACORD, OPT_REST, OPT_ADD = OPT_CODES = ("opt_alege", "opt_nu", "opt_acord", "opt_rest", "opt_add")
OPT_PROBA, FARA_ACORD = "opt_proba", "без приложения, проба"     # админке: нужна галочка пробы · хвост строки журнала
FARA_DREPT, INTORS = "copie_inapoi", "copie_intors"      # строки журнала: деньги пришли, а права не прибавили · администратор их вернул
GRATIS = "gratis"                                        # исход choose_rest: доплаты нет, дано сразу


def _oameni(n: int) -> str:
    return f", телефон сотрудника до {n} чел." if n else ""


def _deschis() -> bool:
    from . import phones     # phones → trial → payments: наверху файла импорт замкнул бы круг
    return phones.ON


def _cere_acord(con: sqlite3.Connection, clinic_id: str, proba: bool) -> None:
    """Опция — только при принятом приложении; пока раздел закрыт, принять его негде, и администратор отмечает пробу."""
    if optiune.acord(con, clinic_id) is None and (_deschis() or not proba):
        raise ValueError(OPT_ACORD if _deschis() else OPT_PROBA)


def fara_acord(con: sqlite3.Connection, clinic_id: str) -> str:
    """Хвост строки журнала о ноте с опцией, выставленной без приложения; '' — оно принято или раздел открыт."""
    return "" if _deschis() or optiune.acord(con, clinic_id) is not None else FARA_ACORD


def _urca(cur: str, tier: str) -> bool:
    """Даёт ли `tier` больше людей, чем нынешний вариант: тогда опция покупается вместе с переходом на него."""
    return max(tiers.LOCURI[tier]) > max(tiers.LOCURI[cur])


def mai_mult_de_14(sub: sqlite3.Row | None, now: datetime) -> bool:
    """Идёт оплаченный срок, и до продления далеко: опция и большая ступень — только доплатой за остаток."""
    end = db.parse_ts(sub["valid_until"]) if sub is not None and sub["plan"] != "trial" else None
    return end is not None and (end.date() - now.date()).days > INVOICE_DAYS


def _linie(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    """Открытая нота продления клиники: строка общей или своя."""
    return con.execute("SELECT l.copie FROM payments p JOIN payment_lines l ON l.payment_id=p.id WHERE l.clinic_id=? AND p.status=? "
                       "AND p.kind=?", (clinic_id, PENDING, CABINET)).fetchone() or open_of(con, clinic_id)


def pastrat(con: sqlite3.Connection, clinic_id: str, sub: sqlite3.Row | None, tier: str) -> int | None:
    """Сколько людей взять, когда форма об опции не спросила: из открытой ноты, а нет её — из подписки; None — без выбора клиники нельзя."""
    if not _deschis():
        return 0
    trial = sub is None or sub["plan"] == "trial"
    line = _linie(con, clinic_id)
    if line is None and trial:
        return None if trebuie_ales(con, clinic_id, sub) else 0
    n, sold = int(line["copie"]) if line is not None else tiers.copie(sub), tiers.copie_sold(tier)
    if not n or n in sold or n in tiers.LOCURI[tier] or not sold:
        return n if n in sold else 0
    return sold[-1] if n < max(tiers.LOCURI[tier]) else None


def trebuie_ales(con: sqlite3.Connection, clinic_id: str, sub: sqlite3.Row | None) -> bool:
    """Пробный с включённой копией: с телефонами дальше или без — клиника говорит сама, молчание ничего не значит."""
    # нечего купить — нечего и спрашивать: формы выбора тогда не показывают
    return (sub is None or sub["plan"] == "trial") and _deschis() and pornita(con, clinic_id) and any(tiers.copie_sold(t) for t in tiers.offered(sub))


def copie_nota(con: sqlite3.Connection, clinic: sqlite3.Row, sub: sqlite3.Row | None, tier: str, copie: int | None, admin: bool = False,
               proba: bool = False) -> int:
    """Сколько людей войдёт в ноту продления; ValueError(OPT_*) — почему такой ноты нет. `admin` — можно и ступень без цены, и пока раздел закрыт."""
    now = datetime.now(timezone.utc)
    n = pastrat(con, clinic["id"], sub, tier) if copie is None else copie
    if n is None:
        raise ValueError(OPT_ALEGE)
    if not n:
        return 0
    trial = sub is None or sub["plan"] == "trial"
    added = trial or not tiers.copie_la(sub, now) and not tiers.copie(sub)
    if n not in (tiers.LOCURI[tier] if admin else tiers.copie_sold(tier)) or not (admin or _deschis()):
        raise ValueError(OPT_NU)
    if added or not _deschis():
        _cere_acord(con, clinic["id"], proba)
    # новое число действует с оплаты и до конца нового срока: оплаченное заранее, оно дало бы весь идущий срок даром
    if n > tiers.copie(sub) and mai_mult_de_14(sub, now):
        raise ValueError(OPT_REST)
    return n


def trepte(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, public: bool = False) -> list[int]:
    """Какие числа людей форма продления предлагает с этим вариантом; `public` — страница без входа: оставить или снять, добавить нельзя."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    sold, trial = tiers.copie_sold(tier) if _deschis() else [], sub is None or sub["plan"] == "trial"
    if trebuie_ales(con, clinic["id"], sub):
        return sold
    have, line = 0 if trial else tiers.copie(sub), _linie(con, clinic["id"])
    if mai_mult_de_14(sub, datetime.now(timezone.utc)):
        sold = [n for n in sold if n <= have]
    if public:
        base = max(have, int(line["copie"]) if line is not None else 0)
        return [n for n in sold if base and (n <= base or n == min(tiers.LOCURI[tier]))]
    if not have and optiune.acord(con, clinic["id"]) is None:
        return []
    return sold


def forma(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, public: bool = False, scoped: bool = False) -> dict | None:
    """Что формам оплаты сказать об опции; None — ничего: её нет в продаже и у клиники тоже. `scoped` — кабинет из кнопки программы: добавить нельзя."""
    sub, now = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone(), datetime.now(timezone.utc)
    trial, line, note = sub is None or sub["plan"] == "trial", _linie(con, clinic["id"]), open_of(con, clinic["id"], COPIE)
    have = 0 if trial else max(tiers.copie(sub), tiers.persoane(sub, now) if tiers.copie_pana(sub) and now < tiers.copie_pana(sub) else 0)
    sold = any(tiers.copie_sold(t) for t in tiers.offered(sub))
    if not _deschis() or revoke.is_revoked(clinic) or not (sold or have or note is not None or line is not None and line["copie"]):
        return None
    return {"must": trebuie_ales(con, clinic["id"], sub), "trial": trial, "have": have, "early": mai_mult_de_14(sub, now), "sold": sold,
            "acord": optiune.acord(con, clinic["id"]) is not None, "public": public or scoped, "end": db.parse_ts(sub["valid_until"]) if sub is not None else None,
            "grace": int(sub["grace_days"]) if sub is not None else 0, "ales": pastrat(con, clinic["id"], sub, tier) if tier else 0,
            "trepte": {t: trepte(con, clinic, t, public or scoped) for t in tiers.offered(sub)},
            "oferte": [] if public else rest_oferte(con, clinic, now), "nota": note}


def months_left(start: datetime, end: datetime, anchor: int) -> tuple[int, int, int]:
    """Сколько от `start` до `end`: (целые месяцы, дни неполного, сколько дней в нём всего) — отсчётом назад от конца по якорю."""
    k = 0
    while add_months(end, -(k + 1), anchor) >= start:
        k += 1
    top, low = add_months(end, -k, anchor) if k else end, add_months(end, -(k + 1), anchor)
    return k, (top - start).days, (top - low).days


def _suma(parts: list[tuple[int, datetime, datetime]], end: datetime, anchor: int, year: bool) -> int:
    """Цена отрезков [(лей за месяц, с, по)] срока, который кончается `end`: вниз до целого лея одним действием, не меньше нуля."""
    num, den = 0, 1
    for price, start, stop in parts:
        for sign, at in ((1, start), (-1, stop)):
            if at < end:
                k, d, whole = months_left(at, end, anchor)
                num, den = num * whole + sign * price * (k * whole + d) * den, den * whole
    n, m = (BILLED[12], 12) if year else (1, 1)
    return max(0, n * num // (m * den))


def anual(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Последняя оплата абонемента клиники — за год: остаток опции идёт с той же скидкой."""
    row = con.execute("SELECT COALESCE(l.months, p.months) FROM payments p LEFT JOIN payment_lines l ON l.payment_id=p.id AND l.clinic_id=? "
                      "WHERE p.status=? AND (p.kind=? AND p.clinic_id=? OR p.kind=? AND l.clinic_id IS NOT NULL) "
                      "ORDER BY p.paid_at DESC, p.id DESC LIMIT 1", (clinic_id, PAID, LICENSE, clinic_id, CABINET)).fetchone()
    return row is not None and int(row[0]) == 12


@dataclass
class Rest:
    """Доплата среди срока: `copie` людей с вариантом `tier` до `until`; `start` — с какого дня платится."""
    tier: str
    copie: int
    amount: int
    start: datetime
    until: datetime
    months: int
    days: int


def _pachet(sub: sqlite3.Row, at: datetime) -> str:
    """Какой вариант оплачен на этот день: ушедшая раньше срока доживает прежний."""
    cur, doc, module = tiers.current(sub), tiers.gdoc_left(sub), tiers.sms_until(sub)
    if cur not in tiers.GDOC_TIERS and doc is not None and at < doc:
        return tiers.PREMIUM
    return tiers.PLUS if cur not in tiers.SMS_TIERS and module is not None and at < module else cur


def _pret_copie(tier: str, n: int) -> int | None:
    """Во что обошлись `n` человек в месяц; None — это число не продаётся ни с одним вариантом, его дал пробный."""
    if not any(n in x for x in tiers.LOCURI.values()):
        return None if n else 0
    return tiers.copie_price(tier, n) if n in tiers.LOCURI[tier] else max(tiers.copie_price(t, n) for t in tiers.TIERS)


def _margini(sub: sqlite3.Row, now: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Отрезки срока, внутри которых оплаченное не меняется."""
    days = (*(until for _, until in tiers.copie_rest(sub)), tiers.gdoc_left(sub), tiers.sms_until(sub))
    marks = sorted({now, end, *(d for d in days if d is not None and now < d < end)})
    return list(zip(marks, marks[1:]))


def rest(sub: sqlite3.Row | None, tier: str, n: int, now: datetime, year: bool) -> Rest | None:
    """Доплата за `n` человек с вариантом `tier` до конца срока: новое минус уже оплаченное; None — не продаётся или уже оплачено."""
    end = db.parse_ts(sub["valid_until"]) if sub is not None else None
    cur, price = tiers.current(sub), tiers.copie_price(tier, n)
    if end is None or end <= now or not price:
        return None
    parts = []
    for start, stop in _margini(sub, now, end):
        have = tiers.copie_la(sub, start)
        old = _pret_copie(_pachet(sub, start), have)
        if old is None or tier == cur and have >= n:
            continue                        # дни пробного — даром, оплаченное второй раз не продаётся
        old_tier = tiers.price(sub, _pachet(sub, start))
        if have and not old or tier != cur and not (old_tier and tiers.price(sub, tier)):
            return None                     # цены уже оплаченного нет: разницу не посчитать
        parts.append((price - old + (tiers.price(sub, tier) - old_tier if tier != cur else 0), start, stop))
    if not parts:
        return None
    anchor = anchor_day(end, now, sub["anchor_day"])
    k, d, _ = months_left(parts[0][1], end, anchor)
    return Rest(tier, n, _suma(parts, end, anchor, year), parts[0][1], end, k, d)


def rest_oferte(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> list[Rest]:
    """Что клиника может докупить среди срока; пусто — опция идёт в ноте продления или не продаётся."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    if not _deschis() or clinic["revoked_at"] or clinic["archived_at"] or not mai_mult_de_14(sub, now):
        return []
    cur, year = tiers.current(sub), anual(con, clinic["id"])
    pairs = [(t, n) for t in tiers.TIERS if t == cur or _urca(cur, t) for n in tiers.copie_sold(t)]
    return [r for t, n in pairs if (r := rest(sub, t, n, now, year)) is not None]


def rest_proaspat(note: sqlite3.Row, now: datetime) -> bool:
    """Держится ли ещё сумма ноты остатка."""
    made = db.parse_ts(note["created_at"])
    return made is not None and now - made <= REST_TINE


def choose_rest(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, n: int, who: str,
                terms: bool = True) -> tuple[sqlite3.Row | None, str]:
    """Кабинет: опция или большая ступень среди срока → (нота, CREATED | EXISTS | REPLACED) или (None, GRATIS) — доплаты нет."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if optiune.acord(con, clinic["id"]) is None:
        raise ValueError(OPT_ACORD)
    r = next((x for x in rest_oferte(con, clinic, now) if (x.tier, x.copie) == (tier, n)), None)
    if r is None:
        raise ValueError(OPT_NU)
    old, until = open_of(con, clinic["id"], COPIE), r.until.strftime(db.TS)
    if old is not None and (old["tier"], int(old["copie"]), old["copie_to"]) == (tier, n, until) and rest_proaspat(old, now):
        if terms:
            mark_terms(con, old)
        return con.execute("SELECT * FROM payments WHERE id=?", (old["id"],)).fetchone(), EXISTS
    if old is not None:
        reject(con, old, f"заменена: остаток опции — {tiers.NAME[tier]}, до {n} чел., по сегодняшней сумме", who)
    if not r.amount:
        db.audit(con, who, "copie_rest", clinic["id"], f"{tiers.NAME[tier]}, до {n} чел. до {until[:10]}: доплаты нет, прежнее за остаток не дешевле")
        _da_rest(con, clinic, tier, n, r.until, who, now)
        return None, GRATIS
    return _rest_nou(con, clinic, tier, n, r.amount, until, who, terms, old), CREATED if old is None else REPLACED


def _rest_nou(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, n: int, amount: int, until: str, who: str, terms: bool = False,
              old: sqlite3.Row | None = None, note: str = "") -> sqlite3.Row:
    ref = next_reference(con, datetime.now(timezone.utc))
    con.execute("""INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, kind, tier, copie, copie_to,
                                        terms_at, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (clinic["id"], amount, "MDL", TRANSFER, PENDING, ref, 0, COPIE, tier, n, until,
                 db.now_iso() if terms else None, db.now_iso()))
    db.audit(con, who, "payment_new", clinic["id"], f"{ref}: {amount} MDL, остаток опции до {until[:10]}, {tiers.NAME[tier]}{_oameni(n)}, перевод"
             + (", условия приняты" if terms else "") + (f"; взамен {old['reference']}" if old is not None else "") + (f"; {note}" if note else ""))
    return con.execute("SELECT * FROM payments WHERE reference=?", (ref,)).fetchone()


def rest_admin(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, n: int, suma: int | None, who: str, proba: bool = False) -> sqlite3.Row:
    """Админка: нота остатка на любую сумму, None — по прайсу; раздел может быть ещё закрыт. ValueError — код ?msg=."""
    now, sub = datetime.now(timezone.utc).replace(microsecond=0), con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    if sub is None or sub["plan"] == "trial":
        raise ValueError("tier_no_sub" if sub is None else "copie_trial")
    cur, end = tiers.current(sub), db.parse_ts(sub["valid_until"])
    if n not in tiers.LOCURI[tier] or tier != cur and not _urca(cur, tier):
        raise ValueError("copie_pair")
    if end is None or end <= now or tier == cur and _platit_pana(sub, n, now, end):
        raise ValueError("copie_platit")
    _cere_acord(con, clinic["id"], proba)
    if open_of(con, clinic["id"], COPIE) is not None:
        raise ValueError("note_pending")
    if suma is None:
        r = rest(sub, tier, n, now, anual(con, clinic["id"]))
        if r is None:
            raise ValueError("tier_not_sold")
        suma = r.amount
    if suma <= 0:
        raise ValueError("bad_amount")
    return _rest_nou(con, clinic, tier, n, suma, end.strftime(db.TS), who, note=fara_acord(con, clinic["id"]))


def rest_de_platit(con: sqlite3.Connection, clinic: sqlite3.Row, note: sqlite3.Row, who: str) -> tuple[sqlite3.Row | None, str]:
    """Клиника платит ноту остатка: сумма старше REST_TINE заменяется сегодняшней; (None, …) — платить нечего."""
    if rest_proaspat(note, datetime.now(timezone.utc)):
        return note, EXISTS
    try:
        return choose_rest(con, clinic, note["tier"], int(note["copie"]), who, terms=False)
    except ValueError:
        reject(con, note, "сумма остатка устарела, а новой нет: опция — в ноте продления", who)
        return None, REJECTED


def rest_expirate(con: sqlite3.Connection, now: datetime, who: str) -> int:
    """Ноты остатка, чей день прошёл, — отклонить → сколько."""
    rows = con.execute("SELECT * FROM payments WHERE kind=? AND status=? AND copie_to<=?", (COPIE, PENDING, now.strftime(db.TS))).fetchall()
    for p in rows:
        reject(con, p, "срок, за который она выставлена, прошёл", who)
    return len(rows)


def _rest_de_prisos(con: sqlite3.Connection, clinic_id: str, n: int, ref: str, who: str) -> None:
    """Выбрано продление с опцией не меньше остатка: открытая нота остатка просила бы те же деньги ещё раз."""
    p = open_of(con, clinic_id, COPIE)
    if n and p is not None and int(p["copie"]) <= n:
        reject(con, p, f"не нужна: опция вошла в ноту {ref}", who)


def _rest_vechi(con: sqlite3.Connection, clinic_id: str, why: str, who: str) -> None:
    """Подписка сменилась, а сумма открытой ноты остатка посчитана по прежней: отклонить."""
    p = open_of(con, clinic_id, COPIE)
    if p is not None:
        reject(con, p, why, who)


def _platit_pana(sub: sqlite3.Row, n: int, now: datetime, until: datetime) -> bool:
    """Оплачены ли `n` человек уже сейчас на каждый день до `until`."""
    days = [now, *(d for _, d in tiers.copie_rest(sub) if now < d < until)]
    end = db.parse_ts(sub["valid_until"])
    return all(tiers.copie_la(sub, d) >= n for d in (*days, *([end] if end is not None and now < end < until else [])))


def _da_rest(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, n: int, until: datetime, who: str, now: datetime) -> bool:
    """Дать `n` человек до `until`, и вариант, если он выше нынешнего (файл — с тем же сроком) → сменился ли вариант."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    cur = tiers.current(sub)
    up = _urca(cur, tier)
    if not up:
        tier = cur
        n = n if n in tiers.LOCURI[cur] else max(tiers.LOCURI[cur])
    _scrie_copie(con, clinic["id"], tiers.copie_dupa(sub, n, now, until))
    if up:
        con.execute("UPDATE subscriptions SET tier=?, price=?, sms_until=NULL, gdoc_until=NULL WHERE clinic_id=?",
                    (tier, tiers.price(sub, tier), clinic["id"]))
        reissue(con, clinic, f"переход на {tiers.NAME[tier]} среди срока", who)
    _nota_cu_optiune(con, clinic, tier if up else "", n, who)
    return up


def _scrie_copie(con: sqlite3.Connection, clinic_id: str, cols: dict) -> None:
    con.execute("UPDATE subscriptions SET copie=:copie, copie_rest=:copie_rest, copie_gratie=:copie_gratie WHERE clinic_id=:id", {**cols, "id": clinic_id})


def _nota_cu_optiune(con: sqlite3.Connection, clinic: sqlite3.Row, tier: str, n: int, who: str) -> None:
    """Опция куплена остатком, а открытая нота продления — без неё или на меньшее число: заменить её такой же с опцией; `tier` — новый вариант или ''."""
    def nou(p: sqlite3.Row) -> tuple[str, int, int] | None:
        old = p["tier"] if p["tier"] in tiers.TIERS else tiers.PLUS
        t = tier if tier and _urca(old, tier) else old
        k, months = n if n in tiers.LOCURI[t] else max(tiers.LOCURI[t]), int(p["months"])
        if t == old and int(p["copie"]) >= k or not amount_for(None, t, months, k):
            return None
        # скидку, которую администратор поставил суммой ноты, замена сохраняет
        more = amount(months, tiers.copie_price(t, k) - tiers.copie_price(t, int(p["copie"])))
        return t, k, int(p["amount"]) + more if t == old else amount_for(None, t, months, k)

    own, group = open_of(con, clinic["id"]), group_of(con, clinic["id"])
    if own is not None and (new := nou(own)) is not None:
        reject(con, own, f"заменена: опция куплена среди срока, {tiers.NAME[new[0]]}{_oameni(new[1])}", who)
        create(con, clinic, int(own["months"]), new[2], who, tier=new[0], note=f"взамен {own['reference']}", copie=new[1])
    if group is None:
        return
    rows, changed = [], False
    for ln in lines_of(con, group["id"]):
        new = nou(ln) if ln["clinic_id"] == clinic["id"] else None
        t, k, a = new or (ln["tier"], int(ln["copie"]), int(ln["amount"]))
        changed = changed or new is not None
        rows.append((con.execute("SELECT * FROM clinics WHERE id=?", (ln["clinic_id"],)).fetchone(), t, int(ln["months"]), a, k))
    if changed:
        payer = con.execute("SELECT * FROM clinics WHERE id=?", (group["clinic_id"],)).fetchone()
        _group(con, payer, rows, who, terms=False)


def _rest_platit(con: sqlite3.Connection, clinic: sqlite3.Row, payment: sqlite3.Row, who: str) -> None:
    """Деньги по ноте остатка: дать людей до её дня — или, когда давать нечего, оставить администратору строку «вернуть»."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    now, n = datetime.now(timezone.utc).replace(microsecond=0), int(payment["copie"])
    until, end = db.parse_ts(payment["copie_to"]), db.parse_ts(sub["valid_until"]) if sub is not None else None
    up = _urca(tiers.current(sub), payment["tier"])
    if revoke.is_revoked(clinic):
        why = "лицензия отозвана"
        db.audit(con, who, "payment_revoked", clinic["id"], f"{payment['reference']}: {payment['amount']} MDL пришли при отозванной лицензии — опция не дана")
    elif end is None or min(until, end) <= now:
        why = "срок, за который заплачено, уже прошёл"
    elif up and end > until:
        why = "абонемент тем временем продлён с другим вариантом"
    elif not up and _platit_pana(sub, n, now, until):
        why = "эти места уже оплачены"
    else:
        if _da_rest(con, clinic, payment["tier"], n, until, who, now) and payment["tier"] in tiers.GIFT_TIERS:
            sms.premium_bonus(con, clinic["id"], who)
        _rest_vechi(con, clinic["id"], f"опция куплена нотой {payment['reference']}", who)
        return
    db.audit(con, who, FARA_DREPT, clinic["id"], f"{payment['reference']}: {payment['amount']} MDL — {why}; прав не прибавили, вернуть клинике")


def fara_drept(con: sqlite3.Connection, payment: sqlite3.Row) -> bool:
    """Нота остатка оплачена, а права не прибавила."""
    head = f"{payment['reference']}:"
    return con.execute("SELECT 1 FROM audit WHERE what=? AND clinic_id=? AND substr(detail,1,?)=?",
                       (FARA_DREPT, payment["clinic_id"], len(head), head)).fetchone() is not None


def intors(con: sqlite3.Connection, payment: sqlite3.Row, who: str) -> bool:
    """Администратор вернул клинике деньги этой ноты → записано ли сейчас."""
    row = next((p for p in of_clinic(con, payment["clinic_id"]) if p["id"] == payment["id"]), None)
    if row is None or not row["inapoi"]:
        return False
    db.audit(con, who, INTORS, payment["clinic_id"], f"{payment['reference']}: {payment['amount']} MDL возвращены клинике")
    return True


def de_intors(sub: sqlite3.Row, start: datetime, end: datetime, year: bool, all_of_it: bool) -> int:
    """Подсказка администратору: сколько стоят оплаченные и не использованные дни по нынешней цене — опция, а `all_of_it` — вместе с абонементом."""
    # отзыв ставит сроку «сейчас», снятие опции — нулевое число: оплаченное читается по дню, который был до них
    paid = {**{k: sub[k] for k in sub.keys()}, "valid_until": end.strftime(db.TS)}
    if not all_of_it and (left := tiers.copie_rest(sub)):
        paid |= {"copie": left[-1][0], "copie_rest": "[]"}
    parts = [((_pret_copie(_pachet(paid, a), tiers.copie_la(paid, a)) or 0) + (tiers.price(sub, _pachet(paid, a)) if all_of_it else 0), a, b)
             for a, b in _margini(paid, start, end)] if start < end else []
    return _suma(parts, end, anchor_day(end, start, sub["anchor_day"]), year)


def rest_ce(con: sqlite3.Connection, p: sqlite3.Row) -> tuple[str, str]:
    """Нота остатка словами: (опция или переход на вариант выше вместе с ней, «6 luni și 10 zile»)."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (p["clinic_id"],)).fetchone()
    start, until, up = db.parse_ts(p["created_at"]), db.parse_ts(p["copie_to"]), _urca(tiers.current(sub), p["tier"])
    if not up:      # до этого дня столько людей уже оплачено: нота — за дни после него
        start = max([start, *(day for n, day in tiers.copie_rest(sub) if n >= int(p["copie"]) and day < until)])
    k, d, _ = months_left(start, until, anchor_day(until, start, sub["anchor_day"] if sub is not None else None)) if start < until else (0, 0, 1)
    return (f"trecerea la {tiers.NAME[p['tier']]}, cu " if up else "") + mail.OPTIUNEA_COPIA, mail.rest(k, d)


def notify_paid(con: sqlite3.Connection, payment: sqlite3.Row, who: str) -> list[tuple[bool, mail.Letter | str]]:
    """Письма после оплаты — СОБРАТЬ в транзакции оплаты (снимок cont de plată, код ящика —
    записи в базу), отправить после её commit (`send_paid`, `outbox`). По виду: пакет SMS →
    «pachetul a fost activat», абонемент → письмо о лицензии (license.letter_latest).
    Список (плательщик?, письмо или код отказа). Общая нота — письмо о лицензии КАЖДОЙ
    клинике строки на её ящик; cont de plată и строки оплаты — в письме плательщику."""
    clinic = con.execute("SELECT * FROM clinics WHERE id=?", (payment["clinic_id"],)).fetchone()
    fresh = con.execute("SELECT * FROM payments WHERE id=?", (payment["id"],)).fetchone()
    if payment["kind"] == COPIE:
        # вторая оплата той же ноты записана новой строкой (credit_again), и сказать надо о ней: права она не прибавила
        fresh = con.execute("SELECT * FROM payments WHERE clinic_id=? AND kind=? AND status=? ORDER BY paid_at DESC, id DESC LIMIT 1",
                            (payment["clinic_id"], COPIE, PAID)).fetchone() or fresh
    # cont de plată — вложением в то же письмо, что говорит об оплате; строки оплаты
    # в тексте (№, что, сумма, дата, поставщик — требование maib) — из того же снимка
    receipt = receipts.attachment(con, fresh, who)
    row = receipts.get(con, fresh["id"]) if receipt else None
    summary = receipts.summary(row) if row is not None else ""
    if payment["kind"] == CABINET:
        out = []
        for ln in lines_of(con, payment["id"]):
            c = con.execute("SELECT * FROM clinics WHERE id=?", (ln["clinic_id"],)).fetchone()
            payer = c["id"] == payment["clinic_id"]
            if not revoke.is_revoked(c):
                _push_term(con, fresh, c["id"], push.Many("paid_n", prefix=f"{fresh['id']}:"))
            elif not payer:
                continue                # срок не продлён (_prolong) — письма о лицензии нет
            out.append((payer, _cu_optiune(con, ln, license.letter_latest(con, c, who, receipt=receipt if payer else None,
                                                                          summary=summary if payer else ""))))
        return out
    if payment["kind"] in (SMS, SMS_NAME):
        _push_sms(con, fresh)
        return [(True, (sms.letter_pack if payment["kind"] == SMS else sms.letter_name)(
            con, clinic, fresh, who, receipt=receipt, summary=summary))]
    if payment["kind"] == COPIE:
        return [(True, _copie_letter(con, clinic, fresh, who, receipt, summary))]
    if revoke.is_revoked(clinic):
        return []                       # срок не продлён (_prolong): письмо «licența valabilă până la…» солгало бы
    _push_term(con, fresh, clinic["id"])
    return [(True, _cu_optiune(con, fresh, license.letter_latest(con, clinic, who, receipt=receipt, summary=summary)))]


def pornita(con: sqlite3.Connection, clinic_id: str) -> bool:
    return con.execute("SELECT 1 FROM copii WHERE clinic_id=? AND loc<>''", (clinic_id,)).fetchone() is not None


def _cu_optiune(con: sqlite3.Connection, line: sqlite3.Row, letter: mail.Letter | str) -> mail.Letter | str:
    """В письмо о продлении — строка об опции, если она была в ноте."""
    if not line["copie"] or not isinstance(letter, mail.Letter):
        return letter
    sub, n = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (line["clinic_id"],)).fetchone(), int(line["copie"])
    until = sub["valid_until"] if tiers.copie(sub) >= n else max((day.strftime(db.TS) for k, day in tiers.copie_rest(sub) if k >= n), default=sub["valid_until"])
    return replace(letter, body=mail.with_copie(letter.body, until, pornita(con, line["clinic_id"])))


def _copie_letter(con: sqlite3.Connection, clinic: sqlite3.Row, p: sqlite3.Row, who: str, receipt: tuple[str, bytes] | None,
                  summary: str) -> mail.Letter | str:
    """Письмо об оплаченном остатке опции: до какого дня, как включить, новый номер ноты продления — или что деньги вернут."""
    if not clinic["email"]:
        return "bad_email"
    debt = debt_of(con, clinic["id"])
    new = debt["reference"] if debt is not None and debt["created_at"] >= (p["paid_at"] or "") else ""
    wasted = fara_drept(con, p)
    subject, body = mail.copie_paid_letter(clinic["name"], p["copie_to"], "" if wasted else new, wasted,
                                           pornita(con, clinic["id"]))
    if receipt:
        body = mail.with_receipt(body, p["reference"], summary)
    return mail.Letter(clinic["email"], subject, body, clinic["id"], who, f"опция, нота {p['reference']}{' + cont de plată' if receipt else ''}",
                       f"письмо об оплате {p['reference']}", [receipt] if receipt else [])


def _push_term(con: sqlite3.Connection, payment: sqlite3.Row, clinic_id: str, many: push.Many | None = None) -> None:
    """Уведомление «оплата подтверждена» — в транзакции оплаты, с новым сроком подписки. Общая нота — по строке
    на клинику, и у записи с несколькими её клиниками они склеиваются в одно «pentru N clinici»."""
    sub = con.execute("SELECT valid_until FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()
    if sub is None or not sub["valid_until"]:
        return
    push.event(con, clinic_id, "paid", f"{payment['id']}:{clinic_id}", "paid", "plati", many=many,
               d=push.day(sub["valid_until"]))


def _push_sms(con: sqlite3.Connection, payment: sqlite3.Row) -> None:
    """Пакет SMS зачислен или год имени оплачен — уведомление в транзакции оплаты. Сумм в нём нет: штуки
    пакета, остаток и имя отправителя."""
    cid = payment["clinic_id"]
    if payment["kind"] == SMS:
        push.event(con, cid, "sms_pack", str(payment["id"]), "sms_pack", "sms",
                   u=min(int(payment["sms_units"] or 0), 999999), b=min(max(0, sms.balance(con, cid)), 999999))
        return
    acc = sms.account(con, cid)
    if acc is None or not acc["sender"]:
        return
    if acc["sender_state"] == sms.S_ACTIVE and acc["sender_until"]:
        push.event(con, cid, "sms_name", f"{payment['id']}:paid", "name_paid", "sms", s=acc["sender"],
                   d=push.day(acc["sender_until"]))
    else:
        push.event(con, cid, "sms_name", f"{payment['id']}:paid", "name_paid_wait", "sms", s=acc["sender"])


def send_paid(letters: list[tuple[bool, mail.Letter | str]]) -> str:
    """Отправить письма `notify_paid` — только ПОСЛЕ commit оплаты, вне транзакции: SMTP до
    30 с под замком записи валил соседние записи. Код письма плательщика для ?msg= ('' —
    ушло); отказ SMTP — лог, оплата не откатывается."""
    code = ""
    for payer, letter in letters:
        out = mail.deliver(letter) if isinstance(letter, mail.Letter) else letter
        code = out if payer else code
    return code


class Outbox:
    """Письма об оплате, собранные в транзакции; `code` — после выхода из `outbox`."""

    def __init__(self) -> None:
        self.letters: list[tuple[bool, mail.Letter | str]] = []
        self.code = ""

    def add(self, letters: list[tuple[bool, mail.Letter | str]]) -> None:
        self.letters += letters


@contextlib.contextmanager
def outbox():
    """`with payments.outbox() as box, db.connect(immediate=True) as con:` — письма уходят после commit."""
    # порядок именно такой: выходы идут справа налево, connect закрывается раньше outbox — иначе SMTP
    # снова под замком; исключение в транзакции — откат, и письма не уходят
    box = Outbox()
    yield box
    box.code = send_paid(box.letters)


def subject(p: sqlite3.Row, con: sqlite3.Connection | None = None) -> str:
    """Что оплачивается — одной строкой по-румынски (описание у maib, страница возврата).
    Общая нота с `con` — с числом клиник."""
    kind = p["kind"] or LICENSE
    if kind == CABINET:
        n = len(lines_of(con, p["id"])) if con is not None else 0
        return f"abonament DentPilot, notă comună pentru {n} clinici" if n else "abonament DentPilot, notă comună"
    if kind == SMS:
        return f"pachet {p['sms_units']} SMS"
    if kind == SMS_NAME:
        return "nume de expeditor SMS, un an"
    if kind == COPIE:
        return f"{mail.OPTIUNEA} pentru {mail.persoane(int(p['copie']))}, până la {mail.ro_date(p['copie_to'])}"
    more = f", cu {mail.OPTIUNEA}" if "copie" in p.keys() and p["copie"] else ""
    return f"abonament {tiers.NAME.get(p['tier'], tiers.NAME[tiers.PLUS])}{more}, {mail.luni(int(p['months'] or 1))}"


def attempt(con: sqlite3.Connection, pay_id: str | None) -> sqlite3.Row | None:
    """Попытка оплаты картой по payId (pay_attempts, миграция 15)."""
    if not pay_id:
        return None
    return con.execute("SELECT * FROM pay_attempts WHERE provider_id=?", (pay_id,)).fetchone()


def by_pay_id(con: sqlite3.Connection, pay_id: str | None) -> sqlite3.Row | None:
    """Платёж по ЛЮБОМУ своему payId — последнему или прежней попытке (callback, страница
    возврата): клиника могла заплатить во вкладке со старой ссылкой."""
    a = attempt(con, pay_id)
    if a is not None:
        return con.execute("SELECT * FROM payments WHERE id=?", (a["payment_id"],)).fetchone()
    if not pay_id:
        return None
    return con.execute("SELECT * FROM payments WHERE provider_id=?", (pay_id,)).fetchone()


LINK_MARGIN = 60          # секунд: ссылку старше PAY_TTL − запас клинике не отдаём — не успеет заплатить
LINK = "link"             # исход card_record: адрес maib, куда вести браузер
MAIB_FAILED = "maib_failed"   # исход card_record: maib не дал ссылку (нота остаётся как была)


@dataclass
class Card:
    """Ссылка maib в три шага — `card_plan` (снимок) → commit → `card_ask` (maib) → `card_record` (запись)."""
    # сеть вне транзакции: maib думает до maib.TIMEOUT, и под замком записи это время ждали бы все соседи
    payment_id: int
    reference: str
    amount: int
    description: str
    email: str
    client_ip: str
    last: sqlite3.Row | None            # последняя попытка без окончательного ответа maib
    truth: dict | None = None           # ответ maib о ней (maib.info)
    reuse: str = ""                     # её ссылка — ещё жива и молода, отдать снова
    new: tuple[str, str] | None = None  # новая попытка у maib: (payId, адрес)
    error: str = ""                     # maib не дал новую ссылку


def card_plan(con: sqlite3.Connection, payment: sqlite3.Row, clinic: sqlite3.Row,
              client_ip: str = "127.0.0.1") -> Card:
    """Шаг 1, в транзакции вызывающего: всё, что maib нужно знать, — снимком; не в ожидании — ValueError."""
    if payment["status"] != PENDING:
        raise ValueError("not_pending")
    last = attempt(con, payment["provider_id"])
    return Card(payment["id"], payment["reference"], int(payment["amount"]),
                f"DentPilot {payment['reference']}: {subject(payment, con)} — {clinic['name']}",
                clinic["email"] or "", client_ip, last if last is not None and not last["final"] else None)


def card_ask(card: Card, fresh: bool = False) -> Card:
    """Шаг 2, вне транзакции: спросить maib. Кнопка «Plătește cu cardul»: есть живая попытка —
    сперва её статус (OK — запишет settle; ещё идёт и моложе PAY_TTL − запас — та же ссылка,
    вторая вкладка не плодит платежей у maib; maib молчит про неё — та же, если молода),
    иначе новая попытка. `fresh` — «ссылка» админки: всегда новая (взамен не прошедшей).
    Две вкладки разом могут создать у maib две попытки — card_record запишет обе."""
    last = None if fresh else card.last
    if last is not None:
        created = db.parse_ts(last["created_at"])
        young = created is not None and \
            (datetime.now(timezone.utc) - created).total_seconds() < maib.PAY_TTL - LINK_MARGIN
        try:
            card.truth = maib.info(last["provider_id"])
        except maib.MaibError:
            card.truth = None
        if luat(card.truth):
            return card
        if young and (card.truth is None or str(card.truth.get("status") or "").upper() in maib.WAITING):
            card.reuse = last["pay_url"]
            return card
    try:
        card.new = maib.create(card.amount, card.reference, card.description, card.email, card.client_ip)
    except maib.MaibError as e:
        card.error = str(e)
    return card


def luat(truth: dict | None) -> bool:
    """Банк говорит, что деньги взял."""
    return str((truth or {}).get("status") or "").upper() == maib.STATUS_OK


def card_record(con: sqlite3.Connection, card: Card, who: str) -> tuple[str, str, sqlite3.Row]:
    """Шаг 3, под замком записи: перечитать ноту и записать ответ maib → (LINK | SETTLED_* | MAIB_FAILED, адрес, платёж)."""
    # новая попытка — в pay_attempts всегда: payId вслепую не заменяется, прежние остаются узнаваемыми
    p = con.execute("SELECT * FROM payments WHERE id=?", (card.payment_id,)).fetchone()
    if card.truth is not None and card.last is not None:
        # попытка могла переехать на другую строку (зачёт повторного платежа) — платёж по ней
        target = by_pay_id(con, card.last["provider_id"]) or p
        outcome = settle(con, target, card.truth, who)
        if outcome == SETTLED_PAID:
            return SETTLED_PAID, "", target
        p = con.execute("SELECT * FROM payments WHERE id=?", (card.payment_id,)).fetchone()
    if card.new is not None:
        pay_id, pay_url = card.new
        con.execute("INSERT INTO pay_attempts(provider_id, payment_id, pay_url, created_at) VALUES(?,?,?,?)",
                    (pay_id, card.payment_id, pay_url, db.now_iso()))
        if p["status"] == PENDING:
            con.execute("UPDATE payments SET method=?, provider_id=?, pay_url=?, provider_status='' WHERE id=?",
                        (CARD, pay_id, pay_url, p["id"]))
            db.audit(con, who, "card_link", p["clinic_id"], f"{p['reference']}: maib {pay_id}")
            return LINK, pay_url, con.execute("SELECT * FROM payments WHERE id=?", (p["id"],)).fetchone()
    if p["status"] != PENDING:
        return SETTLED_ALREADY, "", p
    if card.reuse:
        return LINK, card.reuse, p
    return MAIB_FAILED, card.error, p


EXPIRED = "TIMEOUT"       # ссылка maib прожила PAY_TTL без оплаты: это не «карта не прошла»


def settle(con: sqlite3.Connection, payment: sqlite3.Row, result: dict, who: str) -> str:
    """Ответ maib о любой попытке платежа → SETTLED_*; единственное место, где статус maib (только OK) становится `paid`."""
    # «не прошёл» оставляет ноту в ожидании: долг стоит, перевод по reference по-прежнему возможен
    pay_id = result.get("payId")
    att = attempt(con, pay_id)
    if pay_id != payment["provider_id"] and (att is None or att["payment_id"] != payment["id"]):
        raise ValueError("foreign")
    status = str(result.get("status") or "").upper()
    detail = " ".join(str(result.get(k) or "") for k in ("status", "statusCode", "statusMessage")).strip()
    if pay_id == payment["provider_id"]:
        con.execute("UPDATE payments SET provider_status=? WHERE id=?", (detail[:120], payment["id"]))
    if att is not None:
        con.execute("UPDATE pay_attempts SET status=?, final=? WHERE provider_id=?",
                    (detail[:120], 0 if status in maib.WAITING else 1, pay_id))
    counted = bool(att["counted"]) if att is not None else payment["paid_via"] == CARD
    if status == maib.STATUS_OK and _mismatch(con, payment, result, who):
        return SETTLED_WAITING
    if payment["status"] != PENDING:
        # нота закрыта ДРУГИМ путём, а ЭТА карта прошла: деньги у нас дважды — зачесть следующим
        # периодом, а не промолчать; уже зачтённые деньги попытки — ничего
        if status == maib.STATUS_OK and not counted:
            credit_again(con, payment, CARD, who, pay_id=pay_id)
            return SETTLED_PAID
        return SETTLED_ALREADY
    if status == maib.STATUS_OK:
        confirm(con, payment, who, via=CARD)
        con.execute("UPDATE payments SET method=? WHERE id=?", (CARD, payment["id"]))
        con.execute("UPDATE pay_attempts SET counted=1 WHERE provider_id=?", (pay_id,))
        return SETTLED_PAID
    if status in maib.WAITING:
        return SETTLED_WAITING
    if status != EXPIRED:
        db.audit(con, who, "card_failed", payment["clinic_id"], f"{payment['reference']}: {detail}")
    return SETTLED_FAILED


def _mismatch(con: sqlite3.Connection, payment: sqlite3.Row, result: dict, who: str) -> bool:
    """maib сказал OK, а сумма или валюта не наши: не подтверждать — деньги разбирает человек по `card_mismatch`."""
    # блокирует только «есть и не совпало»: поля боевого checkout видели лишь на песочнице, и отсутствие
    # поля заморозило бы каждую оплату; строка журнала — одна на попытку, повторный опрос её не пишет
    amount, currency = result.get("amount"), result.get("currency")
    if amount is None or currency is None:
        log.warning("maib: в ответе о %s нет %s — подтверждаю без сверки", payment["reference"],
                    " и ".join(k for k, v in (("суммы", amount), ("валюты", currency)) if v is None))
    try:
        same_amount = amount is None or round(float(amount) * 100) == int(payment["amount"]) * 100
    except (TypeError, ValueError):
        same_amount = False
    same_currency = currency is None or str(currency).upper() == "MDL"
    if same_amount and same_currency:
        return False
    detail = (f"{payment['reference']}: maib {result.get('payId')} — у maib {amount!r} {currency!r}, "
              f"у нас {payment['amount']} MDL")
    log.error("maib: оплата не совпала с нотой, не подтверждаю: %s", detail)
    head = f"{payment['reference']}: maib {result.get('payId')} "
    seen = con.execute("SELECT 1 FROM audit WHERE what='card_mismatch' AND clinic_id IS ? AND substr(detail, 1, ?)=?",
                       (payment["clinic_id"], len(head), head)).fetchone()
    if seen is None:
        db.audit(con, who, "card_mismatch", payment["clinic_id"], detail)
    return True


def _close(con: sqlite3.Connection, payment: sqlite3.Row, who: str, via: str) -> None:
    """pending → paid, один раз. Строка `payment` могла быть прочитана до чужого коммита (другая
    транзакция закрыла ноту): UPDATE тогда ничего не меняет — ValueError('not_pending') ДО продления
    и начисления SMS, а не второй срок по старому снимку."""
    cur = con.execute("UPDATE payments SET status=?, paid_at=?, confirmed_by=?, paid_via=? WHERE id=? AND status=?",
                      (PAID, db.now_iso(), who, via, payment["id"], PENDING))
    if cur.rowcount != 1:
        raise ValueError("not_pending")


def confirm(con: sqlite3.Connection, payment: sqlite3.Row, who: str,
            via: str = TRANSFER) -> tuple[int, str]:
    """Подтвердить поступление (`via` — чем пришли деньги): продлить, выдать файл → (seq, текст); не повторяется."""
    if payment["status"] != PENDING:
        raise ValueError("not_pending")
    clinic = con.execute("SELECT * FROM clinics WHERE id=?", (payment["clinic_id"],)).fetchone()
    if payment["kind"] in (SMS, SMS_NAME):
        # SMS: начисление или год имени вместо продления и файла; один раз — по тому же AND status
        _close(con, payment, who, via)
        what = f"пакет {payment['sms_units']} SMS" if payment["kind"] == SMS else "год имени отправителя"
        db.audit(con, who, "payment_paid", clinic["id"], f"{payment['reference']}: {payment['amount']} MDL, {what}")
        (sms.credit_pack if payment["kind"] == SMS else sms.credit_name)(con, payment, who)
        receipts.create(con, payment["id"], who)
        return 0, ""
    _close(con, payment, who, via)
    if payment["kind"] == COPIE:
        db.audit(con, who, "payment_paid", clinic["id"], f"{payment['reference']}: {payment['amount']} MDL, остаток опции до "
                                                         f"{payment['copie_to'][:10]}, {tiers.NAME[payment['tier']]}{_oameni(int(payment['copie']))}")
        # до выдачи: после неё подписка уже не помнит, с какого дня и сверх чего куплено
        what = rest_ce(con, payment)
        _rest_platit(con, clinic, payment, who)
        receipts.create(con, payment["id"], who, rest=what)
        return 0, ""
    if payment["kind"] == CABINET:
        # общая нота: каждая клиника строки — своим продлением и своим файлом
        first, items = None, []
        for ln in lines_of(con, payment["id"]):
            c = con.execute("SELECT * FROM clinics WHERE id=?", (ln["clinic_id"],)).fetchone()
            issued, period = _prolong(con, c, ln, payment, who, note=" (общая нота)")
            first = first or issued
            items.append(receipts.line_item(c, ln, period))
        receipts.create(con, payment["id"], who, items=items)
        return first or (0, "")
    issued, period = _prolong(con, clinic, payment, payment, who)
    # cont de plată: снимок оплаты с оплаченным сроком — от начала периода до нового конца
    receipts.create(con, payment["id"], who, period=period)
    return issued


def _prolong(con: sqlite3.Connection, clinic: sqlite3.Row, line: sqlite3.Row, payment: sqlite3.Row, who: str,
             note: str = "") -> tuple[tuple[int, str], tuple[datetime, datetime]]:
    """Продление клиники по оплаченной строке (`line` — своя нота или строка общей: вариант,
    срок, сумма): срок от большей из дат с якорем, файл, вариант и цена подписки, модуль SMS.
    → (выдача, (начало периода, новый конец)) — период для cont de plată."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if revoke.is_revoked(clinic):
        # деньги при отзыве записаны (нота paid), но срок и файл — нет: иначе оплата молча сняла бы отзыв;
        # строка в «Ждёт вас» — вернуть деньги или «Вернуть» лицензию
        db.audit(con, who, "payment_revoked", clinic["id"],
                 f"{payment['reference']}{note}: {line['amount']} MDL пришли при отозванной лицензии — срок не продлён")
        return (0, ""), (now, now)
    current = db.parse_ts(sub["valid_until"]) if sub else None
    first = advance_start(con, clinic["id"])
    if first is not None and current is not None and current >= now:
        # первая нота клиники из кабинета оплачена в срок: период — от дня заведения (ADVANCE);
        # опоздала (срок на оплату прошёл) — как любая поздняя оплата, от сегодня
        day = first.day
        valid = add_months(first, int(line["months"]), day)
    else:
        day = anchor_day(current, now, sub["anchor_day"] if sub else None)
        valid = extend_from(current, int(line["months"]), now, day)
    grace = valid + timedelta(days=license.GRACE_DAYS)
    tier, price, sms_until, gdoc_until, switch = tier_after(sub, line, now)
    db.audit(con, who, "payment_paid", clinic["id"],
             f"{payment['reference']}{note}: {line['amount']} MDL, {tiers.NAME[tier]}{_oameni(int(line['copie']))}, срок до {valid.strftime(db.TS)}"
             + (f"; {switch}" if switch else ""))
    # клиника, отмеченная «отказалась», заплатила — новый срок без напоминаний кончился бы молча
    renounce.lift(con, clinic["id"], who, f"оплата {payment['reference']}")
    # вариант едет в саму выдачу: по нему в файл ложатся даты прав, и строку подписки, если её
    # ещё не было, выдача заводит уже с ним; якорь и цена — после, строка к этому времени есть
    issued = license.issue(con, clinic, "standard", valid, grace, f"платёж {payment['reference']}", who,
                           tier=tier, sms_until=sms_until, gdoc_until=gdoc_until)
    con.execute("UPDATE subscriptions SET anchor_day=?, price=? WHERE clinic_id=?",
                (day, price, clinic["id"]))
    # считается по подписке ДО оплаты: прежнее число людей живёт до конца прежнего срока
    before, n, pana = sub, int(line["copie"]), None
    if n > tiers.copie(sub) and mai_mult_de_14(sub, now):
        # нота ждала, а срок тем временем продлила другая: новые места — на купленные месяцы, не на весь срок
        before, pana = {**{k: sub[k] for k in sub.keys()}, "valid_until": valid.strftime(db.TS)}, add_months(now, int(line["months"]), now.day)
    _scrie_copie(con, clinic["id"], tiers.copie_dupa(before, n, now, pana))
    old = open_of(con, clinic["id"], COPIE)
    if old is not None and (_urca(tier, old["tier"]) or tier != tiers.current(sub) or int(line["copie"]) >= int(old["copie"])):
        reject(con, old, f"абонемент продлён нотой {payment['reference']}", who)
    if tier in tiers.GIFT_TIERS:
        # подарки Premium: SMS_PREMIUM_UNITS один раз на клинику — при первой оплате Premium;
        # Premium на год — своё имя отправителя без оплаты года до конца этого года (sms.name_free)
        sms.premium_bonus(con, clinic["id"], who)
        if int(line["months"]) == 12:
            con.execute("UPDATE subscriptions SET name_free_until=? WHERE clinic_id=?",
                        (valid.strftime(db.TS), clinic["id"]))
    start = first if first is not None and current is not None and current >= now else (
        now if current is None or current < now else current)
    return issued, (start, valid)


def advance_start(con: sqlite3.Connection, clinic_id: str) -> datetime | None:
    """Начало срока на оплату первой ноты (ADVANCE) — пока он последняя выдача клиники; иначе None."""
    row = con.execute("SELECT reason, issued_at FROM issues WHERE clinic_id=? ORDER BY seq DESC LIMIT 1",
                      (clinic_id,)).fetchone()
    return db.parse_ts(row["issued_at"]) if row is not None and row["reason"] == ADVANCE else None


def _left(had: bool, has: bool, kept: str | None, sub: sqlite3.Row | None, now: datetime) -> str | None:
    """До какого момента после оплаты работает то, что даёт вариант (модуль SMS, календари врачей):
    новый вариант это даёт — пусто (своё право); прежний давал, новый нет — до конца периода,
    который идёт сейчас (условия § 4.2), а срок прошёл — гаснет сразу; не давал ни тот, ни другой —
    прежний остаток `kept`, оставшийся от более раннего ухода."""
    if has:
        return None
    if not had:
        return kept
    current = db.parse_ts(sub["valid_until"]) if sub is not None else None
    return current.strftime(db.TS) if current is not None and current > now else None


def _change(what: str, had: bool, has: bool, until: str | None, off: str) -> str:
    """Слова журнала о том, что сменилось у одной части варианта; не сменилось — ''."""
    if has and not had:
        return f"{what} сразу"
    if had and not has:
        return f"{what} до {until[:10]}" if until else f"{what} {off}"
    return ""


def tier_after(sub: sqlite3.Row | None, payment: sqlite3.Row,
               now: datetime) -> tuple[str, int, str | None, str | None, str]:
    """Подписка после оплаты ноты абонемента: (вариант, цена месяца, sms_until, gdoc_until, строка
    для журнала).

    Цена — прайс варианта (tiers.price), записью в подписку; прайса нет (вариант сняли с продажи
    после ноты) — цена из суммы ноты. Модуль SMS и календари врачей — одним правилом (§ 4.2, `_left`):
    вариант с ними — сразу; уход с них — до конца периода, который идёт сейчас; переход между
    вариантами без них — прежний остаток."""
    tier = payment["tier"] if payment["tier"] in tiers.TIERS else tiers.PLUS
    months = int(payment["months"] or 1)
    # в сумме ноты с опцией цена варианта не одна: без прайса остаётся прежняя запись
    copie = int(payment["copie"] or 0) if "copie" in payment.keys() else 0
    price = tiers.price(sub, tier) or (int(sub["price"] or 0) if copie and sub is not None else 0) or (
        0 if copie else int(payment["amount"]) // BILLED.get(months, months))
    before = tiers.current(sub)
    sms_had, sms_has = before in tiers.SMS_TIERS, tier in tiers.SMS_TIERS
    doc_had, doc_has = before in tiers.GDOC_TIERS, tier in tiers.GDOC_TIERS
    kept = {k: (sub[k] if sub is not None and k in sub.keys() else None) for k in ("sms_until", "gdoc_until")}
    sms_until = _left(sms_had, sms_has, kept["sms_until"], sub, now)
    gdoc_until = _left(doc_had, doc_has, kept["gdoc_until"], sub, now)
    parts = [x for x in (_change("модуль SMS", sms_had, sms_has, sms_until, "выключен сразу"),
                         _change("календари врачей", doc_had, doc_has, gdoc_until, "выключены сразу")) if x]
    what = "пробный" if sub is not None and sub["plan"] == "trial" else tiers.NAME[before]
    switch = f"переход {what} → {tiers.NAME[tier]}: {'; '.join(parts)}" if parts else ""
    return tier, price, sms_until, gdoc_until, switch


def set_tier(con: sqlite3.Connection, clinic_id: str, tier: str, who: str) -> str:
    """Карточка › «Вариант вручную» — для исключений: вариант сразу, без оплаты. Что вариант
    включает — сразу, чего не включает — гаснет сразу (переход «с конца периода» даёт только
    оплата), поэтому оба остатка (`sms_until`, `gdoc_until`) чистятся. Цена — прайс варианта:
    своей цены у подписки нет, разовая скидка — суммой ноты в «Выставить ноту». Вариант без
    прайса ставится тоже (записью цены 0): так его проверяют до продажи, а кабинет и страница
    оплаты его не предлагают, пока прайса нет (`tiers.offered`). '' или код отказа: tier_bad,
    tier_trial (пробный — всегда Plus, вариант выбирают при оплате), tier_no_sub (подписки
    нет), no_key (нечем подписать файл). Права живут в файле, поэтому смена варианта — новый
    файл с тем же сроком (`reissue`)."""
    if tier not in tiers.TIERS:
        return "tier_bad"
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()
    if sub is None:
        return "tier_no_sub"
    if sub["plan"] == "trial":
        return "tier_trial"
    p = tiers.price(sub, tier)
    if license.key() is None:
        return "no_key"
    before = tiers.current(sub)
    doc = tier in tiers.GDOC_TIERS or before in tiers.GDOC_TIERS or tiers.gdoc_left(sub) is not None
    n = tiers.copie(sub)
    if n:
        # опция включена: число, которое у нового варианта есть, остаётся, иначе — наибольшее его
        fit = n if n in tiers.LOCURI[tier] else max(tiers.LOCURI[tier])
        con.execute("UPDATE subscriptions SET copie=?, copie_rest='[]', copie_gratie=0 WHERE clinic_id=?", (fit, clinic_id))
    con.execute("UPDATE subscriptions SET tier=?, price=?, sms_until=NULL, gdoc_until=NULL, updated_at=? "
                "WHERE clinic_id=?", (tier, p, db.now_iso(), clinic_id))
    _rest_vechi(con, clinic_id, f"вариант поставлен вручную: {tiers.NAME[tier]}", who)
    clinic = con.execute("SELECT * FROM clinics WHERE id=?", (clinic_id,)).fetchone()
    seq = reissue(con, clinic, "вариант вручную", who)
    db.audit(con, who, "tier_set", clinic_id,
             f"вручную: {tiers.NAME[before]} → {tiers.NAME[tier]}, "
             + (f"{p} MDL / мес." if p > 0 else "прайса нет (не продаётся)") + "; модуль SMS "
             + ("работает" if tier in tiers.SMS_TIERS else "выключен сразу")
             + (("; календари врачей " + ("работают" if tier in tiers.GDOC_TIERS else "выключены сразу"))
                if doc else "")
             + (f"; телефон сотрудника: до {fit} чел." if n else "")
             + (f"; файл {seq} с тем же сроком" if seq else "; файл не выдан (срок прошёл или отзыв)"))
    return ""


def set_copie(con: sqlite3.Connection, clinic_id: str, n: int, who: str, why: str = "") -> str:
    """Карточка › «Телефон сотрудника» вручную: `n` людей сразу, 0 — снять сразу и с причиной `why`; ноты и файла нет. '' или код отказа."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()
    if sub is None:
        return "tier_no_sub"
    if sub["plan"] == "trial":
        return "copie_trial"                # пробному число даёт `tiers.PROBA_COPIE`, а не строка подписки
    if n and n not in tiers.LOCURI[tiers.current(sub)]:
        return "copie_pair"
    why = " ".join(why.split())[:200]
    if not n and not why:
        return "copie_reason"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    old, until = tiers.persoane(sub, now), tiers.copie_pana(sub)
    closes = until + timedelta(days=int(sub["grace_days" if tiers.copie(sub) else "copie_gratie"])) if until is not None else now
    if n:
        con.execute("UPDATE subscriptions SET copie=?, copie_rest='[]', copie_gratie=0, updated_at=? WHERE clinic_id=?", (n, db.now_iso(), clinic_id))
    elif closes > now:
        # закрыта с этой минуты и без льготы: дальше тот же месяц до стирания, что у неоплаченной
        con.execute("UPDATE subscriptions SET copie=0, copie_rest=?, copie_gratie=0, updated_at=? WHERE clinic_id=?",
                    (json.dumps([[old, now.strftime(db.TS)]]), db.now_iso(), clinic_id))
    else:
        return "copie_none"
    _rest_vechi(con, clinic_id, f"число людей поставлено вручную: {n}", who)
    paid = f"; было оплачено до {until:%Y-%m-%d}" if not n and until > now else ""
    db.audit(con, who, "copie_set", clinic_id, f"вручную: {old} → {n} чел." + (f"; причина: {why}" if why else "") + paid)
    return ""


def reissue(con: sqlite3.Connection, clinic: sqlite3.Row, why: str, who: str) -> int:
    """Тот же срок новым файлом (seq+1): права в claim — по нынешнему варианту, программа берёт файл
    суточным запросом. → seq или 0, когда файла нет: отзыв (файл выдаёт только «Вернуть»), ни одной
    выдачи, льгота прошла. Срок прошёл, а льгота идёт — срок «сейчас + 2 с»: программа отвергает
    файл, выданный не раньше своего срока."""
    if revoke.is_revoked(clinic):
        return 0
    last = con.execute("SELECT * FROM issues WHERE clinic_id=? ORDER BY seq DESC LIMIT 1",
                       (clinic["id"],)).fetchone()
    if last is None:
        return 0
    soon = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(seconds=revoke.REVOKE_SECONDS)
    valid, grace = db.parse_ts(last["valid_until"]), db.parse_ts(last["grace_until"])
    if grace <= soon:
        return 0
    # срок на оплату первой ноты узнаётся по основанию последней выдачи (advance_start) — его не терять
    reason = ADVANCE if last["reason"] == ADVANCE else why
    seq, _ = license.issue(con, clinic, license.claim_of(last)["plan"], max(valid, soon), grace, reason, who)
    return seq


def credit_again(con: sqlite3.Connection, payment: sqlite3.Row, via: str, who: str,
                 pay_id: str | None = None) -> sqlite3.Row:
    """Второй платёж по закрытой ноте — следующий период новой строкой с новым reference; ожидающую — ValueError."""
    # payId карты и попытка переезжают на новую строку: следующий callback того же платежа найдёт её
    # уже оплаченной и ничего не продлит
    if payment["status"] == PENDING:
        raise ValueError("pending")
    now = datetime.now(timezone.utc)
    ref = next_reference(con, now)
    provider_id = (pay_id or payment["provider_id"]) if via == CARD else None
    att = attempt(con, provider_id)
    pay_url = (att["pay_url"] if att is not None else payment["pay_url"]) if via == CARD else None
    if provider_id and provider_id == payment["provider_id"]:
        con.execute("UPDATE payments SET provider_id=NULL WHERE id=?", (payment["id"],))
    con.execute("""INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months,
                                        provider_id, pay_url, created_at, kind, sms_units, tier, copie, copie_to)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (payment["clinic_id"], payment["amount"], payment["currency"], via, PENDING, ref,
                 payment["months"], provider_id, pay_url, db.now_iso(), payment["kind"], payment["sms_units"],
                 payment["tier"], payment["copie"], payment["copie_to"]))
    new = con.execute("SELECT * FROM payments WHERE reference=?", (ref,)).fetchone()
    # общая нота зачитывается вся, с теми же строками
    con.execute("INSERT INTO payment_lines(payment_id, clinic_id, tier, months, amount, copie) "
                "SELECT ?, clinic_id, tier, months, amount, copie FROM payment_lines WHERE payment_id=?",
                (new["id"], payment["id"]))
    if att is not None:
        con.execute("UPDATE pay_attempts SET payment_id=? WHERE provider_id=?", (new["id"], provider_id))
    db.audit(con, who, "payment_repeat", payment["clinic_id"],
             f"{payment['reference']} ({payment['status']}): второй платёж "
             f"{'картой' if via == CARD else 'переводом'} зачтён как {ref}")
    confirm(con, new, who, via=via)
    if att is not None:
        con.execute("UPDATE pay_attempts SET counted=1, final=1 WHERE provider_id=?", (provider_id,))
    return con.execute("SELECT * FROM payments WHERE id=?", (new["id"],)).fetchone()


def reject(con: sqlite3.Connection, payment: sqlite3.Row, reason: str, who: str) -> None:
    if payment["status"] != PENDING:
        raise ValueError("not_pending")
    con.execute("UPDATE payments SET status=?, confirmed_by=? WHERE id=? AND status=?",
                (REJECTED, who, payment["id"], PENDING))
    db.audit(con, who, "payment_rejected", payment["clinic_id"],
             f"{payment['reference']}: {reason or 'без причины'}")
