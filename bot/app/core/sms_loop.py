"""Цикл SMS-напоминаний: шлёт сама программа, пока запущена (расписание знает только она), не cron сервера."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from .. import db
from .. import engine as eng
from . import license as lic
from . import plink_loop
from . import rsa_verify
from . import sms as wire
from . import sms_plan as plan
from . import sms_rule as rule

log = logging.getLogger("sms")              # номер и текст в лог не попадают: строки называют id и код

TICK = 60.0                                  # секунд между проходами
TICK_ENV = "DENTART_SMS_TICK_S"              # стенд: секунды вместо минуты
ACCOUNT_EVERY = timedelta(minutes=10)        # счёт перечитывается не чаще
STATUS_EVERY = timedelta(minutes=5)          # опрос доставки
MOVED_WINDOW = timedelta(days=1)             # «mutată», не ушедшая за сутки, уже не новость
STATUS_UNTIL = timedelta(hours=30)           # 24 ч попыток оператора плюс запас и сутки сервера
HORIZON = timedelta(days=plan.SEND_DAY_BACK + 1)   # визиты, у которых окно может быть сегодня
QUEUE_BATCH = 50                             # строк очереди за проход
QUEUE_ALL = 10_000
META_ACCOUNT = "sms_account"                 # schema_meta: последний принятый счёт (JSON)
FORECAST_DAYS = 30                           # прогноз расхода — по визитам последних 30 дней
# пробный порог свой: пробных SMS всего 30 — порог платного сработал бы с первой
LOW_PAID = 30
LOW_TRIAL = 10
META_LOW = "sms_low"                         # schema_meta: с какого времени остаток у порога

# Отказы сервера, после которых строка больше не уйдёт никогда (своя вина:
# номер, текст, ключ) — `failed`. Остальные коды — уровня клиники или сервера:
# строка ждёт следующего тика, пока не истечёт окно.
ROW_FINAL = frozenset({"sms_phone", "sms_text", "sms_kind", "sms_idem", "sms_refused", "bad_json"})
# Коды, после которых счёт перечитывается сразу: остаток или состояние
# клиники на сервере изменились, и экран должен это показать.
RECHECK = frozenset({"sms_balance", "sms_off", "sms_basic", "sms_not_offered", "sms_plan",
                     "sms_sender", "sms_unconfigured", "sms_cap"})

# Причина для летописи и экрана — по-румынски, коротко; код сервера без строки
# здесь печатается как есть (новый код сервера виден, а не спрятан).
WHY = {
    "offline": "serverul nu a răspuns",
    "refused": "licența nu a fost recunoscută de server",
    "sms_balance": "pachetul SMS s-a terminat",
    "sms_cap": "limita zilnică de SMS a fost atinsă",
    "sms_basic": "modulul SMS este oprit (face parte din DentPilot Plus și Premium)",
    "sms_off": "modulul SMS este oprit",
    "sms_not_offered": "modulul SMS nu este disponibil",
    "sms_unconfigured": "modulul SMS nu este disponibil pe server",
    "sms_plan": "abonamentul nu este activ",
    "sms_sender": "numele expeditorului nu este aprobat",
    "sms_retry": "operatorul SMS nu a răspuns",
    db.SMS_SILENT: "operatorul SMS nu a răspuns, mesajul poate a ajuns",
    "sms_refused": "operatorul SMS a refuzat mesajul",
    "sms_phone": "numărul nu este un mobil din Moldova",
    "sms_text": "textul nu a fost acceptat",
    "sms_quiet": "ore de liniște",
    "program_off": "programul era oprit",
}

# Летопись по состоянию строки: вид события (значок — card.ACT_ICON) и слово.
EVENT = {db.SMS_SENT: ("sms", "SMS trimis"), db.SMS_DELIVERED: ("sms_ok", "SMS livrat"),
         db.SMS_UNDELIVERED: ("sms_fail", "SMS nelivrat"), db.SMS_FAILED: ("sms_fail", "SMS eșuat"),
         db.SMS_EXPIRED: ("sms_fail", "SMS netrimis")}
# состояние сервера (cloud/app/sms.py) → наше; прочие («в пути») ждут опроса
CLOUD_FINAL = {"delivered": db.SMS_DELIVERED, "undelivered": db.SMS_UNDELIVERED,
               "failed": db.SMS_FAILED, "rejected": db.SMS_FAILED, "refused": db.SMS_FAILED}
KIND_LABEL = {plan.DAY_BEFORE: "cu o zi înainte", plan.SAME_DAY: "în ziua vizitei",
              plan.RECALL: "rechemare", plan.OFFER_KIND: "loc liber", plan.MOVED_KIND: "programare mutată"}

_task: asyncio.Task | None = None
_wake: asyncio.Event | None = None
_lock: asyncio.Lock | None = None
_account: dict | None = None                 # последний ПРИНЯТЫЙ счёт сервера
_account_at: datetime | None = None
_status_at: datetime | None = None
_forecast: dict = {"visits": 0, "month": 0, "daily": 0.0, "parts": {}}
_counts: dict = {"queued": 0, "today": 0, "delivered": 0, "failed": 0}   # цифры экрана, с тика
moved_failed: set = set()                    # «mutată», которую сервер отверг навсегда: не повторять до перезапуска
# последний проход: когда, чем кончился, последний отказ (код) — экрану и логу
_last: dict = {"at": None, "outcome": "", "error": "", "sent": 0}
# Эпизод «мало SMS»: когда остаток впервые опустился до порога ('' — выше).
# Ключ уведомления у часов (`core/notices`): после пополнения сбрасывается,
# и следующее падение до порога — новое уведомление, а не забытое старое.
_low_since: str = ""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _agent() -> str:
    return f"DentPilot/{eng.APP_VERSION}"


# ---------- куда и чем ----------


def target() -> tuple[str, str] | None:
    """(база /v1/sms/, токен) из принятого файла лицензии — или None: файла с
    `renew` нет (исходники, exe без ключей, демо), и SMS взять неоткуда."""
    if not lic.applies():
        return None
    t = lic.renew_target()
    if t is None:
        return None
    base = wire.base_of(t[0])
    return (base, t[1]) if base and rsa_verify.renew_url_ok(base) else None


def available() -> bool:
    return target() is not None


def settings() -> dict:
    return plan.settings((eng.CONFIG or {}).get("sms"))


def account() -> dict | None:
    """Счёт, как его видел сервер в последний раз (копия)."""
    return dict(_account) if _account is not None else None


def offered() -> bool:
    """Показывать ли пакет: решает сервер (`offered`), программа лишь помнит ответ."""
    return bool(_account and _account.get("offered"))


def enabled() -> bool:
    """Сервер пустит отправку: предлагается, включён, не заблокирован планом или именем."""
    return offered() and bool(_account.get("enabled")) and not _account.get("blocked")


def active() -> bool:
    """Пакет работает: сервер пускает и включено событие или кнопка Rechemări; это же решает лист acord, меню, окно записи."""
    s = settings()
    return enabled() and (plan.any_on(s) or plan.recall_on(s))


def recall_on() -> bool:
    """Кнопка «SMS» в Rechemări: `enabled()`, а не `offered()` (у Basic он тоже true), и галочка `sms.recall.on`."""
    return enabled() and plan.recall_on(settings())


def recall_auto_on() -> bool:
    """Цикл шлёт рекламации сам: гейт кнопки и вторая галочка `sms.recall.auto`."""
    return enabled() and plan.recall_auto(settings())


def custom_texts() -> dict:
    """Личный текст клиники по языкам — из счёта сервера, годный по белому списку."""
    raw = (_account or {}).get("custom") or {}
    return {k: v for k, v in raw.items() if k in plan.LANGS and plan.custom_ok(v)} \
        if isinstance(raw, dict) else {}


def forecast() -> dict:
    """Прогноз расхода: визитов за месяц, SMS в месяц при текущих событиях, в день."""
    return dict(_forecast)


def trial() -> bool:
    """Пробный период — по плану принятой лицензии: ровно при нём облако
    начисляет пробные SMS (cloud/app/sms.py › trial_bonus). Счёт сервера
    пробного остатка от платного не отличает."""
    s = lic.current()
    return bool(s is not None and s.claim is not None and s.claim.plan == "trial")


def low_limit(balance: int, is_trial: bool) -> int:
    """Единственное сравнение «мало SMS»: порог, до которого опустился остаток, или 0 — остаток выше."""
    limit = LOW_TRIAL if is_trial else LOW_PAID
    return limit if balance <= limit else 0


LOW_TITLE = "Pachetul SMS se termină"


def low_text(left: int, is_trial: bool) -> str:
    """Слова «мало SMS» — одни на меню, экран и часы; без «дней»: порог — штуки, прогноз не обещается."""
    if left <= 0:
        return ("Pachetul SMS s-a terminat — memento-urile nu mai pleacă. "
                "Comandați un pachet nou în Setări › SMS.")
    what = "din perioada de probă" if is_trial else "în pachet"
    return (f"Au rămas {left} SMS {what}; când se termină, memento-urile nu mai "
            f"pleacă. Comandați un pachet nou în Setări › SMS.")


def low() -> dict | None:
    """«Мало SMS» — ОДНО состояние на три места: подсказка у пункта меню
    (`layout._sms_alert`), баннер экрана Setări › SMS (`screen`) и уведомление
    у часов (`core/notices`). None — пакет не работает или остатка хватает.
    `since` — ключ эпизода (пусто, пока цикл его не записал)."""
    if not active():
        return None
    is_trial = trial()
    left = int(_account.get("balance") or 0)
    limit = low_limit(left, is_trial)
    if not limit:
        return None
    return {"left": max(0, left), "limit": limit, "trial": is_trial, "since": _low_since,
            "title": LOW_TITLE, "text": low_text(left, is_trial)}


def _track_low() -> bool:
    """Отметить начало или конец эпизода «мало SMS» по принятому счёту. True —
    отметка сменилась (её надо записать). Пакет не пускает — эпизод не
    трогаем: остаток 0 у отказа «не предлагается» — не падение."""
    global _low_since
    if not enabled():
        return False
    hit = low_limit(int(_account.get("balance") or 0), trial())
    if hit and not _low_since:
        _low_since = _now().strftime("%Y%m%dT%H%M%SZ")
        return True
    if not hit and _low_since:
        _low_since = ""                      # пополнили: следующее падение — новый эпизод
        return True
    return False


async def _save_low() -> None:
    if not _track_low():
        return
    try:
        await db.set_meta(META_LOW, _low_since)
    except Exception as e:  # noqa: BLE001 — память эпизода не роняет цикл
        log.warning("sms: low mark not saved: %r", e)


def last() -> dict:
    return dict(_last)


def wake() -> None:
    """Разбудить цикл: настройки сохранены, кнопка нажата — не ждать минуту."""
    if _wake is not None:
        _wake.set()


# ---------- счёт ----------


async def startup() -> None:
    """До первого тика: счёт из прошлого запуска, чтобы страницы знали, есть
    ли пакет, пока сервер ещё не отвечал (или не ответит вовсе)."""
    global _account, _low_since
    raw = await db.get_meta(META_ACCOUNT)
    if raw:
        try:
            data = json.loads(raw)
            _account = data if isinstance(data, dict) else None
        except ValueError:
            _account = None
    _low_since = (await db.get_meta(META_LOW) or "")[:20]


async def _remember(acc: dict | None) -> None:
    global _account, _account_at
    _account, _account_at = acc, _now()
    try:
        await db.set_meta(META_ACCOUNT, json.dumps(acc, ensure_ascii=False) if acc else "")
    except Exception as e:  # noqa: BLE001 — память счёта не роняет цикл
        log.warning("sms: account not saved: %r", e)
    await _save_low()


NOTE_KINDS = ("sms", "sms_name")              # ноты SMS: пакет и год своего имени отправителя
NOTES_MAX = 4                                 # открытая нота каждого вида одна; больше — мусор


def _pay_url(raw, base: str) -> str:
    """Адрес оплаты ноты из ответа сервера — только страница оплаты ТОГО ЖЕ сервера, что отдал
    счёт (правило «Plătește acum», `lic.pay_page_ok`); всё иное — пусто: блок ноты без кнопки карты."""
    return raw if lic.pay_page_ok(raw, base) else ""


def _notes(raw, base: str) -> list[dict] | None:
    """Ноты SMS из счёта, только известные виды и поля; None — поля нет; кривая нота пропускается, счёт не роняет."""
    if not isinstance(raw, list):
        return None
    out = []
    for n in raw[:NOTES_MAX]:
        if not isinstance(n, dict) or n.get("kind") not in NOTE_KINDS:
            continue
        ref = n.get("reference")
        if not isinstance(ref, str) or not ref or len(ref) > 40:
            continue
        try:
            amount = int(n.get("amount"))
            units = int(n["units"]) if n.get("units") is not None else None
        except (TypeError, ValueError):
            continue
        out.append({"kind": n["kind"], "reference": ref, "amount": amount, "units": units,
                    "pay_url": _pay_url(n.get("pay_url"), base)})
    return out


NAME_YEARS = ("unpaid", "prepaid", "on", "over", "free")   # состояния года имени у облака (`sms.name_year`)
GIFT_UNITS_MAX = 10_000                       # подарок SMS больше этого — мусор, не число


def _utc(raw) -> str | None:
    """Время облака `…Z` как есть, если оно разбирается; иначе None."""
    if not isinstance(raw, str) or len(raw) > 40:
        return None
    try:
        datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None
    return raw


def _gifts(raw) -> dict | None:
    """Подарки Premium из счёта облака (SMS при первой оплате, имя без оплаты года); нет поля или оно кривое — None."""
    if not isinstance(raw, dict):
        return None
    units = raw.get("bonus_units")
    if not isinstance(units, int) or isinstance(units, bool) or not 0 <= units <= GIFT_UNITS_MAX:
        units = 0
    return {"bonus_units": units, "bonus_at": _utc(raw.get("bonus_at")),
            "name_free_until": _utc(raw.get("name_free_until"))}


def _when(raw) -> datetime | None:
    s = _utc(raw)
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if s else None


def _day(at: datetime | None) -> str:
    """День в часах клиники готовой строкой: браузер дат не считает."""
    return at.astimezone(eng.TZ).strftime("%d.%m.%Y") if at else ""


def _sender_year(acc: dict) -> dict:
    """Год имени отправителя: день конца и кончился ли он (имя у облака при этом остаётся `active`)."""
    until, year = _when(acc.get("sender_until")), acc.get("name_year")
    over = year == "over" or (not year and until is not None and until <= _now())
    return {"sender_day": _day(until), "sender_over": over and acc.get("sender_state") == "active"}


def _gifts_view(g: dict | None) -> dict | None:
    if not g:
        return None
    return {"bonus_units": g.get("bonus_units") or 0, "bonus_day": _day(_when(g.get("bonus_at"))),
            "name_free": bool(g.get("name_free_until"))}


async def refresh_account(force: bool = False) -> str:
    """Перечитать счёт у сервера. Исход — wire.*; OFFLINE/REFUSED оставляют
    прежний счёт (программа живёт по тому, что знала)."""
    t = target()
    if t is None:
        return wire.OFFLINE
    if not force and _account_at is not None and _now() - _account_at < ACCOUNT_EVERY:
        return wire.OK
    outcome, body = await asyncio.to_thread(wire.account, t[0], t[1], wire.TIMEOUT, _agent(),
                                            lic.identity())
    if outcome == wire.OK:
        await _remember({**{k: body.get(k) for k in (
            "offered", "enabled", "sender", "sender_state", "sender_note", "sender_until",
            "from", "balance", "packs", "name_price", "name_days", "daily_cap", "used_today",
            "blocked", "custom")}, "notes": _notes(body.get("notes"), t[0]),
            # подарки Premium: добавочные поля облака, старое облако их не шлёт
            "name_year": body.get("name_year") if body.get("name_year") in NAME_YEARS else "",
            "gifts": _gifts(body.get("gifts"))})
    elif outcome == wire.DENIED:
        code = body.get("code") or ""
        if code in ("sms_not_offered", "sms_unconfigured"):
            # сервер знает клинику, но пакета ей нет: плитка молчит, очереди нет
            await _remember({"offered": False, "enabled": False, "blocked": code, "balance": 0})
        _last["error"] = code
    else:
        _last["error"] = outcome
    return outcome


# ---------- очередь ----------


def _starts_key(starts_at: datetime) -> str:
    return starts_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stale(row: dict) -> bool:
    """Строка очереди про ПРЕЖНЕЕ начало визита. Запись перенесли, пока строка ждала
    (сервер молчал, кончился остаток, ночь): её текст называет день и час, которых
    больше нет, а новому началу цикл поставит свою строку по своему ключу."""
    visit = row.get("visit_at")
    if visit is None or not row.get("appt_id"):
        return False
    return row["idem"] != plan.idem(row["appt_id"], row["kind"], _starts_key(visit))


def _moved_says(r: dict, ev: str, win: tuple, now: datetime) -> bool:
    """День и час визита, вставшего на место по SMS, уже назвала (или вот-вот назовёт) «mutată» — напоминание лишнее."""
    if r["moved_id"] is None or r["moved_sms"] in (db.SMS_UNDELIVERED, db.SMS_FAILED, db.SMS_EXPIRED):
        return False
    if r["moved_sms_at"] is None:
        return r["moved_id"] not in moved_failed and now - r["settled_at"] < MOVED_WINDOW
    at = r["moved_sms_at"].astimezone(eng.TZ)
    return at >= win[0] or (ev == plan.DAY_BEFORE and at.date() == win[0].date())


async def _enqueue_due(now: datetime, s: dict) -> int:
    """Визиты окна → строки очереди для событий, чьё окно наступило. Напоминанию
    накануне при ответе ссылкой (Premium) код нужен ДО постановки: текст
    собирается здесь. Нет кода — нет строки (визит ждёт следующего тика)."""
    horizon = now + HORIZON
    rows = await db.sms_candidates(now, horizon, plan.MOVED_PREFIX)
    if not rows:
        return 0
    known = await db.sms_known_idems(now, horizon)
    local_now = now.astimezone(eng.TZ)
    custom = custom_texts()
    due = []
    for r in rows:
        number, why = rule.phone(r["phone"])
        if why:
            continue
        starts = r["starts_at"].astimezone(eng.TZ)
        created = r["created_at"].astimezone(eng.TZ)
        starts_utc = _starts_key(r["starts_at"])
        for ev in plan.EVENTS:
            if not s[ev]["on"]:
                continue
            key = plan.idem(r["id"], ev, starts_utc)
            if key in known:
                continue
            win = plan.window(ev, starts, created, hour=s[ev].get("hour", 10),
                              hours=s[ev].get("hours", 2), is_open=lambda d: bool(eng.hours_for(d)))
            if win is None or not (win[0] <= local_now < win[1]) or _moved_says(r, ev, win, now):
                continue
            due.append((r, ev, number, starts, key, win))
    linked = [r for r, ev, *_ in due if ev == plan.LINK_EVENT]
    asks = plink_loop.link_on(s)
    how, urls = (await plink_loop.links(linked)) if linked and (asks or plink_loop.visit_link_on(s)) else (plink_loop.PLAIN, {})
    added = late = 0
    for r, ev, number, starts, key, win in due:
        link, variant = "", s[ev]["variant"]
        if ev == plan.LINK_EVENT and how != plink_loop.PLAIN:
            link = urls.get(r["id"])
            if link is None:
                link = ""
                if local_now < win[1] - plan.LINK_LAST_HOUR:
                    continue                # кода нет — строки нет: следующий тик спросит снова
                # последний час окна: текст «накануне» заперт на Detaliat — он и уходит, без
                # ссылки; строка встаёт в очередь, и кода этому визиту больше не просят
                variant = plan.DETALIAT
                late += 1
        text = plan.text(r["lang"] or "ro", variant, clinic=eng.CLINIC_NAME,
                         phone=eng.CLINIC_PHONE, phone_line=s[plan.PHONE_LINE_KEY],
                         starts=starts, on_day=local_now.date(), custom=custom, link=link, ask=asks)
        _, _, segs = rule.parts(text)
        if await db.sms_enqueue(r["id"], r["patient_id"], ev, number, text, segs, key, win[1]):
            known.add(key)
            added += 1
    if late:
        log.warning("sms: answer link not issued by the last hour, sent without it: %d", late)
    return added


def _asks_in_vain(row: dict) -> bool:
    """Просьба ответить в очереди, а права на ответ уже нет: «Nu pot veni» никто бы не забрал."""
    # промолчавшую SMS сервер ищет у оператора по тексту: другой текст ушёл бы второй SMS
    return (row["kind"] == plan.LINK_EVENT and plan.asks(row["text"]) and row["error"] != db.SMS_SILENT
            and not plink_loop.allowed())


async def _log(row: dict, state: str, code: str = "", *, actor: str | None = "sistem",
               label: str = "") -> None:
    """Строка летописи готовой строкой. `actor=None` — вошедший (кнопка в
    Rechemări: SMS послал человек, не цикл); `label` — слово вида вместо
    `KIND_LABEL` («rechemare Igienizare» — услуга в летописи, не в SMS)."""
    kind, word = EVENT[state] if code != db.SMS_SILENT else (EVENT[state][0], "SMS neconfirmat")
    visit = row.get("visit_at")
    when = visit.astimezone(eng.TZ).strftime("%d.%m.%Y %H:%M") if visit else ""
    text = f"{word} ({label or KIND_LABEL.get(row['kind'], row['kind'])})" + (f" — vizita {when}" if when else "")
    if code:
        text += f": {WHY.get(code, code)}"
    if actor is None:
        await db.log_event(row["patient_id"], kind, text)
    else:
        await db.log_event(row["patient_id"], kind, text, actor=actor)


async def _expire(now: datetime) -> int:
    n = 0
    for r in await db.sms_overdue(now):
        if _stale(r):
            await db.sms_delete(r["id"])    # про прежний день летопись молчит: его не обещали
            continue
        await db.sms_set(r["id"], state=db.SMS_EXPIRED)
        await _log(r, db.SMS_EXPIRED, r.get("error") or "program_off")
        n += 1
    return n


async def _drop_vain() -> None:
    for r in await db.sms_queue(QUEUE_ALL):
        if _asks_in_vain(r):
            await db.sms_delete(r["id"])    # постановка этого же прохода соберёт текст заново


async def _send_queued(base: str, token: str, now: datetime) -> int:
    """Проход по очереди. Возвращает число принятых сервером. Отказ уровня
    клиники или тишина сервера прерывают проход: следующий тик попробует снова."""
    sent = 0
    for q in await db.sms_queue(QUEUE_BATCH):
        # проход длится десятки запросов: визит могли отменить, а пациента стереть, пока уходили прежние SMS
        r = next(iter(await db.sms_queue(1, only=q["id"])), None)
        if r is None:
            continue
        if r["until_at"] <= now:
            continue                        # истечёт следующим проходом _expire
        if r["appt_status"] != "confirmed" or r["sms_off"] or r["archived"] or r["cant"] or _stale(r) or _asks_in_vain(r):
            await db.sms_delete(r["id"])    # отменён, перенесён, пациент отказался от SMS или от визита — тихо
            continue
        outcome, body = await asyncio.to_thread(wire.send, base, token, r["phone"], r["text"],
                                                r["kind"], r["idem"], wire.TIMEOUT, _agent(),
                                                lic.identity())
        if outcome == wire.OK:
            kept = await db.sms_set(r["id"], state=db.SMS_SENT, cloud_id=int(body.get("id") or 0) or None,
                                    error="", segments=int(body.get("segments") or r["segments"]))
            if _account is not None and isinstance(body.get("balance"), int):
                _account["balance"] = body["balance"]
            if kept:
                await _log(r, db.SMS_SENT)
            log.info("sms: sent row=%s cloud=%s", r["id"], body.get("id"))
            sent += 1
            continue
        if outcome == wire.DENIED:
            code = str(body.get("code") or "sms_refused")
            if code in ROW_FINAL:
                if await db.sms_set(r["id"], state=db.SMS_FAILED, error=code[:80]):
                    await _log(r, db.SMS_FAILED, code)
                log.warning("sms: row=%s failed: %s", r["id"], code)
                continue
            # отказ на время несёт причину оператора, молчание — нет: такая SMS могла уйти
            await db.sms_set(r["id"], error=db.SMS_SILENT if code == "sms_retry" and not body.get("error") else code[:80])
            _last["error"] = code
            log.warning("sms: paused: %s", code)
            if code in RECHECK:
                await refresh_account(force=True)
            break
        for_rest = outcome                  # REFUSED / OFFLINE: ждём, сервера нет
        if r["error"] != db.SMS_SILENT:
            await db.sms_set(r["id"], error=for_rest)
        _last["error"] = for_rest
        log.warning("sms: paused: %s", for_rest)
        break
    return sent


async def _poll_status(base: str, token: str, now: datetime) -> None:
    global _status_at
    if _status_at is not None and now - _status_at < STATUS_EVERY:
        return
    rows = await db.sms_pending(now - STATUS_UNTIL)
    _status_at = now
    if not rows:
        return
    outcome, body = await asyncio.to_thread(wire.status, base, token, [r["cloud_id"] for r in rows],
                                            wire.TIMEOUT, _agent(), lic.identity())
    if outcome != wire.OK:
        return
    by_id = {it.get("id"): it for it in body.get("items") or [] if isinstance(it, dict)}
    for r in rows:
        it = by_id.get(r["cloud_id"])
        new = CLOUD_FINAL.get((it or {}).get("state"))
        if new is None:
            continue
        if await db.sms_set(r["id"], state=new, error=str(it.get("error") or "")[:80]):
            await _log(r, new, "" if new == db.SMS_DELIVERED else str(it.get("error") or ""))


async def _refresh_forecast(now: datetime, s: dict) -> None:
    visits = await db.sms_visits_month(now - timedelta(days=FORECAST_DAYS), now)
    # «Detaliat» и текст со ссылкой — две части: прогноз считает части, а не визиты
    link = plink_loop.link_on(s) or plink_loop.visit_link_on(s)
    parts = {ev: (plan.parts_of(s, ev, link) if s[ev]["on"] else 0) for ev in plan.EVENTS}
    per_visit = sum(parts.values())
    _forecast.update(visits=visits, month=visits * per_visit,
                     daily=visits * per_visit / FORECAST_DAYS, parts=parts)
    local = now.astimezone(eng.TZ)
    _counts.update(await db.sms_counts(local.replace(hour=0, minute=0, second=0, microsecond=0)))


async def recount(checked: bool = False) -> None:
    """Прогноз и счётчики — к ответу команды экрана; `checked` — человек только что сверил счёт у сервера."""
    now = _now()
    await _refresh_forecast(now, settings())
    if checked:
        _last["at"] = now
        # отказ связи прошлого прохода рядом со свежим часом сверки был бы неправдой
        if _last["error"] in (wire.OFFLINE, wire.REFUSED):
            _last["error"] = ""


# ---------- проход ----------


async def tick() -> str:
    """Один проход: счёт, снятие выключенных событий, истёкшие, постановка,
    отправка, опрос. Исход — слово для лога и экрана."""
    global _lock
    now = _now()
    t = target()
    if t is None:
        _last.update(at=now, outcome="none")
        return "none"
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        base, token = t
        s = settings()
        await refresh_account()
        await _save_low()                    # план лицензии мог смениться без нового счёта
        for ev in plan.EVENTS:
            if not s[ev]["on"]:
                await db.sms_drop_kind(ev)
        await _refresh_forecast(now, s)
        expired = await _expire(now)
        added = sent = 0
        if enabled():
            if not plink_loop.allowed():
                await _drop_vain()
            added = await _enqueue_due(now, s)
            if plan.awake(now.astimezone(eng.TZ)):
                _last["error"] = ""
                sent = await _send_queued(base, token, now)
                sent += await _send_recall_auto(now)
            await _poll_status(base, token, now)
        outcome = "sent" if sent else ("queued" if added else ("idle" if offered() else "off"))
        _last.update(at=now, outcome=outcome, sent=sent)
        if added or sent or expired:
            # ASCII: строку читает тест в логе сервера на Windows
            log.warning("sms: tick added=%d sent=%d expired=%d", added, sent, expired)
        return outcome


def _tick_seconds() -> float:
    try:
        s = float(os.environ.get(TICK_ENV, "") or 0)
    except ValueError:
        s = 0
    return s if s > 0 else TICK


async def _loop() -> None:
    global _wake
    _wake = asyncio.Event()
    while True:
        try:
            await tick()
        except Exception as e:  # noqa: BLE001 — фон не имеет права умереть
            log.warning("sms: tick failed: %r", e)
        _wake.clear()
        try:
            await asyncio.wait_for(_wake.wait(), timeout=_tick_seconds())
        except asyncio.TimeoutError:
            pass


def sms_async() -> None:
    """Из хука старта main.py, после `startup()`: цикл в фоне — тот же приём,
    что `lic.renew_async`: старт не ждёт, таймаут есть, отказ молчит в лог."""
    global _task
    if _task is not None:
        return
    _task = asyncio.get_running_loop().create_task(_loop())


# ---------- команды экрана ----------


async def _command(fn, *args) -> tuple[str, dict]:
    t = target()
    if t is None:
        return wire.OFFLINE, {}
    outcome, body = await asyncio.to_thread(fn, t[0], t[1], *args, wire.TIMEOUT, _agent(),
                                            lic.identity())
    if outcome == wire.OK:
        await refresh_account(force=True)
    return outcome, body


async def request_sender(name: str) -> tuple[str, dict]:
    return await _command(wire.sender, name)


async def order(pack: int = 0, name: bool = False) -> tuple[str, dict]:
    """Нота у сервера; адрес оплаты из ответа — тем же правилом, что у нот счёта (`_pay_url`)."""
    t = target()
    outcome, body = await _command(wire.order, pack, name)
    if outcome == wire.OK and t is not None:
        body = {**body, "pay_url": _pay_url(body.get("pay_url"), t[0])}
    return outcome, body


async def send_test(phone: str) -> tuple[str, dict]:
    """Тестовая SMS на номер директора — мимо очереди, из пакета клиники."""
    number, why = rule.phone(phone)
    if why:
        return wire.DENIED, {"code": "sms_phone", "reason": why}
    now = datetime.now(eng.TZ)
    text = plan.text("ro", plan.STANDARD, clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE,
                     phone_line=False, starts=now, on_day=now.date())
    return await _command(wire.send, number, text, "test", f"test:{now.strftime('%Y%m%dT%H%M%S')}")


# ---------- «Rechemări»: SMS по кнопке ----------

# отказы ДО сервера — коды ответа API (MSG_BANNER), не коды сервера
RECALL_NO_PHONE = "recall_no_phone"          # у клиники нет телефона: тексту нечего обещать
RECALL_BAD_PHONE = "recall_sms_phone"        # номер пациента — не мобильный РМ
RECALL_QUIET = "recall_sms_quiet"            # 21:00–08:00 по часам клиники
RECALL_DUP = "recall_sms_dup"                # строка с этим ключом уже есть
RECALL_OFF = "recall_sms_off"                # гейт recall_on() закрыт


def recall_preview(lang: str) -> tuple[str, int]:
    """Текст и число сегментов для кнопки — тем же правилом, что уйдёт серверу."""
    text = plan.recall_text(lang, settings()[plan.RECALL]["variant"],
                            clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE)
    return text, rule.parts(text)[2]


AUTO_ACTOR = "sistem"                        # подпись отметки и летописи у автоматической SMS
AUTO_WORD = "automat"                        # пометка в летописи: «SMS trimis (rechemare X, automat)»


async def send_recall(patient_id: int, service_id: str, cycle_appt_id: int, phone_raw: str,
                      lang: str, label: str, *, auto: bool = False) -> tuple[str, dict]:
    """Одна SMS из списка «Rechemări» — синхронно, мимо очереди (как `send_test`),
    но С ЗАПИСЬЮ: строка `sms_log` (`kind recall`, `appt_id NULL` — колокольчик
    прошлого визита её не зажжёт), летопись от имени вошедшего, остаток из
    ответа. Доставку дальше опрашивает штатный цикл (`_poll_status`).
    Исход — `wire.*`; у DENIED в теле `code`: свой (`RECALL_*`) или сервера.
    При любом отказе ни строки, ни отметки — отмечать нечего."""
    if not recall_on():
        return wire.DENIED, {"code": RECALL_OFF}
    t = target()
    if t is None:
        return wire.OFFLINE, {}
    if not (eng.CLINIC_PHONE or "").strip():
        return wire.DENIED, {"code": RECALL_NO_PHONE}
    number, why = rule.phone(phone_raw)
    if why:
        return wire.DENIED, {"code": RECALL_BAD_PHONE, "reason": why}
    if not plan.awake(datetime.now(eng.TZ)):
        return wire.DENIED, {"code": RECALL_QUIET}
    key = plan.recall_idem(patient_id, service_id, cycle_appt_id)
    if await db.sms_by_idem(key) is not None:
        return wire.DENIED, {"code": RECALL_DUP}
    # список собран раньше: пока уходили прежние SMS, фишу могли стереть
    if await db.patient_gone(patient_id):
        return wire.DENIED, {"code": RECALL_BAD_PHONE}
    text, segs = recall_preview(lang)
    outcome, body = await asyncio.to_thread(wire.send, t[0], t[1], number, text, plan.RECALL, key,
                                            wire.TIMEOUT, _agent(), lic.identity())
    if outcome == wire.OK:
        segs = int(body.get("segments") or segs)
        row_id = await db.sms_log_sent(patient_id, plan.RECALL, number, text, segs, key,
                                       int(body.get("id") or 0) or None)
        if row_id is None:
            return wire.DENIED, {"code": RECALL_DUP}       # гонка двух нажатий: первая записала
        if _account is not None and isinstance(body.get("balance"), int):
            _account["balance"] = body["balance"]
            await _save_low()
        word = f"{KIND_LABEL[plan.RECALL]} {label}".strip() + (f", {AUTO_WORD}" if auto else "")
        await _log({"patient_id": patient_id, "kind": plan.RECALL}, db.SMS_SENT,
                   actor=AUTO_ACTOR if auto else None, label=word)
        log.info("sms: recall sent row=%s cloud=%s auto=%s", row_id, body.get("id"), auto)
        return wire.OK, {"state": db.SMS_SENT, "balance": _account.get("balance") if _account else None,
                         "segments": segs}
    if outcome == wire.DENIED:
        code = str(body.get("code") or "sms_refused")
        _last["error"] = code
        if code in RECHECK:
            await refresh_account(force=True)
        return wire.DENIED, {"code": code, "text": str(body.get("text") or "")}
    _last["error"] = outcome
    return outcome, {}


# ---------- места (Premium): SMS о свободном месте и «mutată» ----------

OFFER_SENT = "sent"
# отказ сервера по SMS места → слово места (`db.OFFER_HOLDS`); прочие уровня клиники — `refused`
OFFER_HOLD = {"sms_stop": "stop", "sms_balance": "balance"}


async def _send_one(patient_id: int, kind: str, phone_raw: str, text: str, key: str, label: str) -> str:
    """Одна SMS места — мимо очереди, с записью `sms_log` и летописью, как «Rechemări»: её
    время решает таймер мест, а не окно визита. → `OFFER_SENT`; `fail` — эта SMS не уйдёт
    никогда (номер, текст, повтор ключа); иначе слово места: `offline`, `stop`, `balance`,
    `refused`."""
    t = target()
    if t is None:
        return "offline"
    number, why = rule.phone(phone_raw)
    if why or await db.sms_by_idem(key) is not None or await db.patient_gone(patient_id):
        return "fail"
    segs = rule.parts(text)[2]
    outcome, body = await asyncio.to_thread(wire.send, t[0], t[1], number, text, kind, key,
                                            wire.TIMEOUT, _agent(), lic.identity())
    if outcome == wire.OK:
        row_id = await db.sms_log_sent(patient_id, kind, number, text, int(body.get("segments") or segs), key,
                                       int(body.get("id") or 0) or None)
        if row_id is None:
            return "fail"
        if _account is not None and isinstance(body.get("balance"), int):
            _account["balance"] = body["balance"]
            await _save_low()
        await _log({"patient_id": patient_id, "kind": kind}, db.SMS_SENT, label=label)
        log.info("sms: %s sent row=%s cloud=%s", kind, row_id, body.get("id"))
        return OFFER_SENT
    if outcome == wire.DENIED:
        code = str(body.get("code") or "sms_refused")
        _last["error"] = code
        if code in RECHECK:
            await refresh_account(force=True)
        log.warning("sms: %s refused: %s", kind, code)
        return "fail" if code in ROW_FINAL else OFFER_HOLD.get(code, "refused")
    _last["error"] = outcome
    return "offline"


async def send_offer(o: dict, a: dict, url: str) -> str:
    """SMS о свободном месте `o` желающему `a` (строка `db.earlier_rows`) со ссылкой ответа."""
    slot = o["slot_at"].astimezone(eng.TZ)
    text = plan.offer_text(a.get("lang") or "ro", clinic=eng.CLINIC_NAME, slot=slot,
                           on_day=datetime.now(eng.TZ).date(), link=url)
    label = f"{KIND_LABEL[plan.OFFER_KIND]} {slot.strftime('%d.%m %H:%M')}"
    return await _send_one(a["patient_id"], plan.OFFER_KIND, a.get("phone") or "", text,
                           plan.offer_idem(o["id"], a["id"]), label)


async def send_moved(r: dict) -> str:
    """SMS «programarea a fost mutată» тому, кого перенесли на место (строка
    `db.invites_moved_unsent`): новое начало записи и телефон клиники в теле."""
    starts = r["starts_at"].astimezone(eng.TZ)
    text = plan.moved_text(r.get("lang") or "ro", clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE,
                           starts=starts, on_day=datetime.now(eng.TZ).date())
    label = f"{KIND_LABEL[plan.MOVED_KIND]} {starts.strftime('%d.%m %H:%M')}"
    got = await _send_one(r["patient_id"], plan.MOVED_KIND, r.get("phone") or "", text,
                          plan.moved_idem(r["id"]), label)
    if got == "fail":
        moved_failed.add(r["id"])
    return got


async def _send_recall_auto(now: datetime) -> int:
    """Рекламация циклом: «De sunat» с живой кнопкой, самые просроченные первыми, до дневного потолка (ручные не в счёт)."""
    if not recall_auto_on():
        return 0
    from . import recall                     # отложенно: recall импортирует этот модуль
    local = now.astimezone(eng.TZ)
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    quota = plan.RECALL_AUTO_DAILY - await db.recall_auto_sent(day_start.isoformat(timespec="seconds"), AUTO_ACTOR)
    if quota <= 0:
        return 0
    rows = [r for r in (await recall.model(local.date()))["rows"]
            if r["tab"] == "due" and r.get("sms") and r["sms"].get("can")]
    sent = 0
    for r in rows[:quota]:
        cycle = await recall.cycle_of(r["pid"], r["service_id"])
        if cycle is None:
            continue
        outcome, body = await send_recall(r["pid"], r["service_id"], cycle, r["phone"], r["lang"],
                                          r["service"], auto=True)
        if outcome == wire.OK:
            await db.add_recall_mark(r["pid"], r["service_id"], cycle, "sms", actor=AUTO_ACTOR)
            sent += 1
            continue
        if outcome == wire.DENIED and str(body.get("code") or "") in (RECALL_DUP, RECALL_BAD_PHONE):
            continue                         # эта строка — дальше; остальные пробуем
        break                                # отказ уровня клиники или тишина сервера — следующий тик
    return sent


def _previews(s: dict) -> dict:
    """Предпросмотры: событие → вариант → язык → {text, segments} с названием
    и телефоном клиники; накануне — «maine», в день визита — «astazi»."""
    now = datetime.now(eng.TZ)
    custom = custom_texts()
    variants = list(plan.VARIANTS) + ([plan.CUSTOM] if custom else [])
    out = {}
    for ev in plan.EVENTS:
        starts = (now + timedelta(days=1 if ev == plan.DAY_BEFORE else 0)).replace(hour=12, minute=0)
        out[ev] = {}
        for v in variants:
            out[ev][v] = {}
            for lang in plan.LANGS:
                if v == plan.CUSTOM and lang not in custom:
                    continue
                text = plan.text(lang, v, clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE,
                                 phone_line=s[plan.PHONE_LINE_KEY], starts=starts, on_day=now.date(),
                                 custom=custom)
                out[ev][v][lang] = {"text": text, "segments": rule.parts(text)[2]}
    # текст со ссылкой ответа (Premium): только накануне, всегда «Detaliat»; адрес — образец,
    # настоящий код уходит только в SMS
    starts = (now + timedelta(days=1)).replace(hour=12, minute=0)
    out[plan.LINK_KEY] = {}
    for lang in plan.LANGS:
        text = plan.text(lang, plan.DETALIAT, clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE,
                         phone_line=s[plan.PHONE_LINE_KEY], starts=starts, on_day=now.date(),
                         link=plink_loop.preview_url())
        out[plan.LINK_KEY][lang] = {"text": text, "segments": rule.parts(text)[2]}
    # места SMS-ом (Premium): SMS о месте и «mutată» на завтра 14:00, адрес — образец
    slot = (now + timedelta(days=1)).replace(hour=14, minute=0, second=0, microsecond=0)
    out[plan.OFFER_KIND], out[plan.MOVED_KIND] = {}, {}
    for lang in plan.LANGS:
        for kind, text in ((plan.OFFER_KIND, plan.offer_text(lang, clinic=eng.CLINIC_NAME, slot=slot, on_day=now.date(),
                                                              link=plink_loop.preview_url())),
                           (plan.MOVED_KIND, plan.moved_text(lang, clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE,
                                                             starts=slot, on_day=now.date()))):
            out[kind][lang] = {"text": text, "segments": rule.parts(text)[2]}
    # «Rechemări»: вариант → язык, без события и часа
    out[plan.RECALL] = {}
    for v in plan.RECALL_VARIANTS:
        out[plan.RECALL][v] = {}
        for lang in plan.LANGS:
            text = plan.recall_text(lang, v, clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE)
            out[plan.RECALL][v][lang] = {"text": text, "segments": rule.parts(text)[2]}
    return out


def _low_view() -> dict | None:
    """`low()` для экрана и проверок: без ключа эпизода — он нужен только часам."""
    lo = low()
    return {k: lo[k] for k in ("left", "limit", "trial", "title", "text")} if lo else None


def screen() -> dict:
    """Данные экрана Setări › SMS (modules/settings/api.py добавляет `can_order`)."""
    s = settings()
    acc = account()
    fc = forecast()
    custom = custom_texts()
    blocked = (acc or {}).get("blocked") or ""
    why = WHY.get(blocked, blocked) if blocked else (WHY.get(_last["error"], _last["error"])
                                                     if _last["error"] in ("offline", "refused") else "")
    daily = fc["daily"]
    return {
        "available": available(), "offered": offered(), "enabled": enabled(), "active": active(),
        "why": "" if not available() else why,
        # код сервера — экран различает «выключено по желанию клиники» и прочие отказы
        "blocked": blocked if available() else "",
        # `notes` — ожидающие ноты SMS: список — блок ноты на экране, None — сервер их не шлёт
        "account": ({k: acc.get(k) for k in ("balance", "from", "sender", "sender_state", "sender_note",
                                            "sender_until", "packs", "name_price", "name_days", "daily_cap",
                                            "used_today", "notes", "name_year")}
                     | _sender_year(acc)
                     # `gifts` — подарки Premium для «Starea pachetului»; None — облако их не шлёт
                     | {"gifts": _gifts_view(acc.get("gifts"))} if acc and offered() else None),
        "settings": s,
        "options": {"hours": list(plan.HOURS_X), "leads": list(plan.LEAD_HOURS),
                    # `parts` — сколько SMS обещает вариант (румынский, худший случай)
                    "variants": [{"key": v, "label": plan.VARIANT_LABEL[v], "parts": plan.VARIANT_PARTS[v]}
                                 for v in plan.VARIANTS]
                    + ([{"key": plan.CUSTOM, "label": plan.VARIANT_LABEL[plan.CUSTOM], "parts": None}]
                       if custom else []),
                    "recall_variants": [{"key": v, "label": plan.VARIANT_LABEL[v]} for v in plan.RECALL_VARIANTS],
                    "recall_auto_daily": plan.RECALL_AUTO_DAILY,
                    "offer_daily": [plan.OFFER_DAILY.start, plan.OFFER_DAILY.stop - 1],
                    "offer_chain": plan.OFFER_CHAIN.stop - 1},
        "previews": _previews(s) if available() else {},
        "forecast": {**fc, "days_left": (int(int((acc or {}).get("balance") or 0) // daily)
                                         if acc and daily > 0 else None)},
        # «мало SMS» — то же состояние, что у пункта меню и у часов (`low`)
        "low": _low_view(), "counts": _counts, "last": status()["last"],
        "clinic": {"name": eng.CLINIC_NAME, "phone": eng.CLINIC_PHONE},
        # ответ пациента ссылкой (Premium): право, галочка, работает ли, сколько частей
        "link": plink_loop.screen(),
    }


def status() -> dict:
    """Состояние для экрана Setări › SMS и проверок (без номеров и текстов)."""
    return {"available": available(), "offered": offered(), "enabled": enabled(),
            "active": active(), "account": account(), "settings": settings(),
            "forecast": forecast(), "low": _low_view(), "last": {
                "at": _last["at"].strftime("%Y-%m-%dT%H:%M:%SZ") if _last["at"] else None,
                # экрану — час клиники готовой строкой: база и цикл живут в UTC
                "when": _last["at"].astimezone(eng.TZ).strftime("%d.%m.%Y %H:%M") if _last["at"] else "",
                "outcome": _last["outcome"], "error": _last["error"],
                "error_text": WHY.get(_last["error"], _last["error"])}}
