"""Варианты абонемента Basic / Plus / Premium — только на сервере: новый план в файле программа сочла бы негодным."""
from __future__ import annotations

import json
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
LOCURI = {BASIC: (1, 5), PLUS: (1, 5), PREMIUM: (10,)}      # сколько людей с телефоном продаётся с вариантом; других пар нет
PROBA_COPIE, PROBA_LOCURI = True, 3                         # пробный даёт копию для телефонов — и скольким людям
DIRECTOR, RECEPTIE = "director", "receptie"     # слова ролей программы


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


def copie_price(tier: str, n: int) -> int:
    """Прайс месяца опции «телефон сотрудника» на `n` человек с этим вариантом; 0 — не продаётся (или 0 человек)."""
    return int(config.PRICES_COPIE.get((tier, n)) or 0) if n in LOCURI.get(tier, ()) else 0


def copie_sold(tier: str) -> list[int]:
    """Ступени опции, которые с этим вариантом можно оплатить сейчас, по возрастанию."""
    return [n for n in LOCURI.get(tier, ()) if copie_price(tier, n) > 0]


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


def copie(sub: sqlite3.Row | None) -> int:
    """Сколько людей с телефоном идёт с нынешним сроком подписки: оплачено или дано пробным; 0 — опции нет."""
    if sub is None:
        return 0
    if sub["plan"] == "trial":
        return PROBA_LOCURI if PROBA_COPIE else 0
    return int(sub["copie"])


def copie_rest(sub: sqlite3.Row | None) -> list[tuple[int, datetime]]:
    """Прежние числа людей, оплаченные дальше нынешнего: [(сколько, до какого дня)], по дням; не прочлось — остатка нет."""
    if sub is None:
        return []
    try:
        rest = [(int(n), db.parse_ts(until)) for n, until in json.loads(sub["copie_rest"])]
        return sorted(rest, key=lambda x: x[1])
    except (ValueError, TypeError):
        # испорченная строка одной клиники не должна ронять её забор
        return []


def copie_la(sub: sqlite3.Row | None, day: datetime) -> int:
    """Сколько людей оплачено (в пробном — дано) на этот момент, льгота не в счёт."""
    end = db.parse_ts(sub["valid_until"]) if sub is not None else None
    return max([copie(sub) if end is not None and day < end else 0, *(n for n, until in copie_rest(sub) if day < until)])


def persoane(sub: sqlite3.Row | None, now: datetime) -> int:
    """Сколько людей клиники держат телефон: нынешнее число или прежнее большее, пока его срок не вышел."""
    rest = copie_rest(sub)
    live = [n for n, until in rest if now < until]
    # опция кончилась, но идёт льгота: работают те же, кто работал в последний оплаченный день
    return max([copie(sub), *live]) or (rest[-1][0] if rest else 0)


def copie_pana(sub: sqlite3.Row | None) -> datetime | None:
    """До какого дня клиника вправе держать копию, без льготы; None — опции не было."""
    if sub is None:
        return None
    end, rest = db.parse_ts(sub["valid_until"]), copie_rest(sub)
    if copie(sub) or end is None:
        return end
    return min(rest[-1][1], end) if rest else None


def copie_dupa(sub: sqlite3.Row | None, n: int, now: datetime, pana: datetime | None = None) -> dict:
    """Столбцы опции после оплаты: новый срок с `n` людьми или, с `pana`, остаток — `n` человек до этого дня; `sub` — подписка до неё."""
    # прежнее большее число оплачено до конца прежнего срока, а остаток, кончившийся раньше срока, дальше ничего не меняет
    old, end = copie(sub), db.parse_ts(sub["valid_until"]) if sub is not None else None
    rest, gratie = copie_rest(sub), int(sub["copie_gratie"]) if sub is not None else 0
    if pana is not None and end is not None and pana < end:
        if pana > now:
            rest.append((n, pana))
            if not any(until > pana for _, until in rest):
                gratie = int(sub["grace_days"] or 0)
        n = old
    elif pana is not None:
        n = max(n, old)
    elif old > n and end is not None and (end > now or not n):
        rest.append((old, end))
        gratie = int(sub["grace_days"] or 0)
    # последнюю прошедшую ступень ушедшего держим: от её дня идут льгота и месяц до стирания
    last = max((until for _, until in rest), default=now)
    rest = [(k, until) for k, until in rest if until > now or until == last]
    if n:
        rest, gratie = [(k, until) for k, until in rest if k > n and until > now], 0
    # меньшее число с более ранним днём ничего не прибавляет
    kept = [(k, until) for i, (k, until) in enumerate(rest)
            if not any((m, u) != (k, until) and m >= k and u >= until or (m, u) == (k, until) and j < i for j, (m, u) in enumerate(rest))]
    return {"copie": n, "copie_rest": json.dumps([[k, until.strftime(db.TS)] for k, until in kept]), "copie_gratie": gratie}


def label(tier: str | None) -> str:
    return NAME.get(tier or "", "")
