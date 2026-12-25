"""Варианты абонемента Basic / Plus / Premium — только на сервере: новый план в файле программа сочла бы негодным."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from . import config, db

BASIC, PLUS, PREMIUM = "basic", "plus", "premium"
TIERS = (BASIC, PLUS, PREMIUM)
NAME = {BASIC: "DentPilot Basic", PLUS: "DentPilot Plus", PREMIUM: "DentPilot Premium"}
WHAT = {BASIC: "fără modulul SMS", PLUS: "cu modulul SMS",                       # как в условиях § 4.1
        PREMIUM: "cu modulul SMS, calendarele medicilor în Google, răspunsul pacientului prin link, "
                 "SMS despre locurile eliberate și mutarea automată"}
WHAT_RU = {BASIC: "без модуля SMS", PLUS: "с модулем SMS",                       # админка
           PREMIUM: "с модулем SMS, календарями врачей в Google, ответом пациента по ссылке, "
                    "SMS о свободных местах и автопереносом"}
# что даёт вариант — только этими множествами: сравнение с одним вариантом молча выключило бы Premium
SMS_TIERS = frozenset({PLUS, PREMIUM})       # модуль SMS
GCAL_TIERS = frozenset({PLUS, PREMIUM})      # связь с аккаунтом Google клиники (право gcal)
GDOC_TIERS = frozenset({PREMIUM})            # календари врачей в Google (право gcal_doctor)
LINK_TIERS = frozenset({PREMIUM})            # ответ пациента ссылкой из SMS (право sms_link)
GIFT_TIERS = frozenset({PREMIUM})            # 80 SMS при первой оплате и имя отправителя в годовом периоде
REZ_TIERS = frozenset({BASIC, PLUS, PREMIUM})   # бронь часа с телефона директора
REZ_STAFF_TIERS = frozenset({PLUS, PREMIUM})    # и с телефона регистратуры
REZ_PHONES = {BASIC: 1, PLUS: 3, PREMIUM: 10}   # телефонов брони у клиники
DIRECTOR, RECEPTIE = "director", "receptie"     # виды доступа телефона — слова ролей программы


def list_price(tier: str) -> int:
    """Прайс месяца из cloud.env; 0 — не продаётся."""
    return int(config.PRICES.get(tier) or 0)


def current(sub: sqlite3.Row | None) -> str:
    if sub is None or sub["plan"] == "trial":
        return PLUS
    tier = sub["tier"] if "tier" in sub.keys() else PLUS
    return tier if tier in TIERS else PLUS


def price(sub: sqlite3.Row | None, tier: str) -> int:
    """Цена месяца варианта — прайс cloud.env для любой подписки, своей у неё нет; 0 — не продаётся."""
    return list_price(tier)


def offered(sub: sqlite3.Row | None) -> list[str]:
    """Варианты, которые этой клинике можно оплатить сейчас (по порядку TIERS)."""
    return [t for t in TIERS if price(sub, t) > 0]


def pick(sub: sqlite3.Row | None, asked: str = "") -> str:
    """Вариант формы: названный, если продаётся; иначе текущий, если продаётся; иначе ближайший
    продаваемый ниже текущего — клиника на Premium без прайса видит отмеченным Plus, а не Basic, и не
    теряет модуль SMS ошибкой одного клика; иначе первый продаваемый; ничего не продаётся — ''."""
    sold = offered(sub)
    cur = current(sub)
    for t in (asked, cur):
        if t in sold:
            return t
    below = [t for t in sold if TIERS.index(t) < TIERS.index(cur)]
    return below[-1] if below else (sold[0] if sold else "")


def _column(sub: sqlite3.Row | None, name: str) -> datetime | None:
    if sub is None or name not in sub.keys():
        return None
    return db.parse_ts(sub[name])


def sms_until(sub: sqlite3.Row | None) -> datetime | None:
    """До какого момента модуль SMS работает после ухода с варианта с SMS (колонка подписки)."""
    return _column(sub, "sms_until")


def gdoc_left(sub: sqlite3.Row | None) -> datetime | None:
    """До какого момента календари врачей работают после ухода с Premium (колонка подписки)."""
    return _column(sub, "gdoc_until")


def module_on(sub: sqlite3.Row | None, now: datetime) -> bool:
    """Работает ли модуль SMS по варианту (лицензию и тумблер проверяет sms.blocked)."""
    if current(sub) in SMS_TIERS:
        return True
    until = sms_until(sub)
    return until is not None and now < until


def _right(own: bool, left: datetime | None, end: datetime, now: datetime) -> datetime | None:
    """Дата права для файла до `end`: вариант даёт право — `end`; иначе остаток после ухода,
    но не дальше `end`; прошло или нет — None."""
    until = end if own else left
    if until is None:
        return None
    until = min(until, end)
    return until if until > now else None


def gcal_until(sub: sqlite3.Row | None, end: datetime, now: datetime) -> datetime | None:
    """Дата права gcal для файла, действующего до `end` (льгота включительно): пробный, Plus и
    Premium — `end`; Basic — `sms_until`, но не дальше `end`; права нет — None. `sub` — подписка
    с планом выдаваемого файла: пробный всегда Plus (`current`)."""
    return _right(current(sub) in GCAL_TIERS, sms_until(sub), end, now)


def gdoc_until(sub: sqlite3.Row | None, end: datetime, now: datetime) -> datetime | None:
    """Дата права gcal_doctor для файла до `end`: Premium — `end`; ушедшая с Premium — `gdoc_until`
    подписки, но не дальше `end`; пробный (он Plus) и остальные — None."""
    return _right(current(sub) in GDOC_TIERS, gdoc_left(sub), end, now)


def link_until(sub: sqlite3.Row | None, end: datetime, now: datetime) -> datetime | None:
    """Дата права sms_link для файла до `end`: Premium — `end`; ушедшая с Premium — тот же остаток, что у
    календарей врачей (`gdoc_until`: конец периода, шедшего при уходе), не дальше `end`; остальные — None."""
    return _right(current(sub) in LINK_TIERS, gdoc_left(sub), end, now)


def rez_roles(sub: sqlite3.Row | None) -> tuple[str, ...]:
    """Кому вариант разрешает бронь с телефона; пусто — никому."""
    tier = current(sub)
    return (((DIRECTOR,) if tier in REZ_TIERS else ()) + ((RECEPTIE,) if tier in REZ_STAFF_TIERS else ()))


def rez_phones(sub: sqlite3.Row | None) -> int:
    return REZ_PHONES[current(sub)] if rez_roles(sub) else 0


def label(tier: str | None) -> str:
    return NAME.get(tier or "", "")
