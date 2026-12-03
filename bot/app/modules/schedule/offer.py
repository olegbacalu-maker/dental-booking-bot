"""Свободное место SMS-ом (Premium): волны, потолки, пауза и ответ пациента.

Место записывают две двери журнала (`core.waitlist.freed`); здесь — кому и когда о
нём уходит SMS со ссылкой и что делает нажатие. Переноса здесь нет: «Vreau» в режиме «сама»
переносит только `waitlist.move(how=auto)` — тот же шов, что «Mută» стойки, с той же пробой и
летописью (держит `test_structure`).

Свой таймер, а не цикл SMS или ссылок: `sweep` зовут только записи мест, а цикл ссылок ходит
в облако лишь при живых кодах. Таймер зовёт `sweep` перед каждым проходом — «Redeschide» после
SMS и ручная запись на место закрывают место раньше, чем уйдёт следующая волна.

Когда уходит волна: пауза `PAUSE` после освобождения (отмену по ошибке успевают вернуть, а
стойка — позвонить первой; «Trimite acum» её снимает), часы клиники и не тихие, до места не
меньше `LEAD_SMS`, глубина цепочки не больше настройки, потолок клиники в день. Кому: желающие
места (`cw.candidates`) по очереди «кто раньше попросил», кому SMS положена (`person_why`).
Следующая волна — через `WAVE_WAIT` или сразу, когда все в волне ответили «Nu». Почему SMS
нет — словом `hold` у места; когда уйдёт — `send_at`: живой канал читает их сохранёнными.
Отказ сервера или тишина — повтор не раньше `RETRY`: стоп-кран поставщика не долбят раз в минуту.

SMS «mutată» тому, кто получил место по SMS, уходит тем же таймером (`_send_moved`), а не в
момент переноса: нажатие бывает ночью, а сервер — недоступен.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, time, timedelta

from ... import db
from ... import engine as eng
from ...core import plink_loop, sms_loop
from ...core import sms_plan as splan
from ...core import sms_rule as rule
from ...core import waitlist as cw
from ...core.auth import request_user, set_request_user
from . import waitlist as pwait

log = logging.getLogger("offer")

PAUSE = timedelta(minutes=10)
LEAD_SMS = timedelta(hours=3)        # меньше до места — только строка стойке
LEAD_AUTO = timedelta(hours=1)       # меньше до места — нажатие не переносит само
WAVE_SIZE = 3
WAVE_WAIT = timedelta(minutes=60)
WAVES = 2
PER_APPT = 3                         # предложений на одну запись за всё время
SEND_DAYS = 14                       # дальше открытие клиники не ищем: отпуск
RETRY = timedelta(minutes=15)        # после отказа сервера или тишины
RETRY_HOLDS = ("offline", "stop", "balance", "refused")
MOVED_WINDOW = timedelta(days=1)     # «mutată», не ушедшая за сутки, уже не новость
TICK = 60.0
TICK_ENV = "DENTART_OFFER_TICK_S"    # стенд: секунды вместо минуты

SYSTEM = {"id": "sistem", "role": "", "name": "sistem", "doctor_id": ""}
PATIENT = {"id": "pacient", "role": "", "name": "pacient", "doctor_id": ""}
VIA = "sms"

# почему человеку SMS о месте не положена — подсказка строки «Sunați»; `lab` — звонок нужен
# и без пакета: спросить, готов ли он прийти раньше, чем придёт работа
WHY_SMS = {
    "lab": "lucrarea de laborator nu a sosit",
    "sms_off": "nu dorește SMS",
    "sms_phone": "telefon nepotrivit pentru SMS",
    "archived": "fișă arhivată",
    "sms_skip": "fără SMS la această programare",
    "live": "are deja o ofertă la alt loc",
    "today": "a primit azi o ofertă",
    "per_appt": "a primit deja 3 oferte",
}

# почему SMS по месту не идёт (`db.OFFER_HOLDS`) — строка места у стойки
HOLD_WORDS = {
    "": "",
    "lead": "mai puțin de 3 ore până la loc — sunați",
    "quiet": "SMS pleacă în orele clinicii",
    "cap": "limita zilnică de SMS pentru locuri a fost atinsă — sunați",
    "balance": "pachetul SMS s-a terminat",
    "offline": "serverul nu a răspuns",
    "stop": "SMS-urile pentru locuri sunt oprite temporar",
    "chain": "prea multe mutări în lanț — sunați",
    "done": "SMS-urile au plecat la toți",
    "none": "nimeni nu poate primi SMS — sunați",
    "refused": "serverul a refuzat SMS-ul — sunați",
}

# судьба SMS «mutată» в строке переноса; «» — места без SMS о месте («Mută» стойки) она не ждёт
MOVED_SMS_WORDS = {
    "": "",
    "sent": "SMS-ul despre mutare a plecat",
    "delivered": "SMS-ul despre mutare a fost livrat",
    "undelivered": "SMS-ul despre mutare nu a fost livrat",
    "wait": "SMS-ul despre mutare pleacă în orele clinicii",
    "none": "SMS-ul despre mutare nu a plecat",
}
_MOVED_STATE = {db.SMS_QUEUED: "sent", db.SMS_SENT: "sent", db.SMS_DELIVERED: "delivered",
                db.SMS_UNDELIVERED: "undelivered", db.SMS_FAILED: "undelivered", db.SMS_EXPIRED: "undelivered"}

_task: asyncio.Task | None = None
_wake: asyncio.Event | None = None
_lock: asyncio.Lock | None = None
_moved_failed: set = set()           # «mutată», которую сервер отверг навсегда: не повторять до перезапуска


def settings() -> dict:
    return sms_loop.settings()


def on(s: dict | None = None) -> bool:
    """SMS о месте уходят: право Premium, галочка клиники, пакет SMS пускает отправку."""
    s = s if s is not None else settings()
    return plink_loop.allowed() and splan.offer_on(s) and sms_loop.enabled()


def auto_on(s: dict | None = None, cloud_auto: bool = False) -> bool:
    """Нажатие «Vreau» переносит само: SMS о месте работают, директор включил и прочёл окно
    нынешней редакции, стоп-кран поставщика не опущен (`cloud_auto` из забора ответов)."""
    s = s if s is not None else settings()
    return on(s) and splan.offer_auto(s) and cloud_auto


def send_from(at: datetime) -> datetime | None:
    """Первый момент не раньше `at`, когда SMS о месте может уйти: рабочий день клиники, её
    часы и не тихие (08:00–21:00). None — открытия в ближайшие `SEND_DAYS` нет."""
    local = at.astimezone(eng.TZ)
    for i in range(SEND_DAYS):
        d = local.date() + timedelta(days=i)
        h = eng.hours_for(d)
        if not h:
            continue
        start = datetime.combine(d, time(max(h[0], splan.QUIET_END)), tzinfo=eng.TZ)
        end = datetime.combine(d, time(min(h[1], splan.QUIET_START)), tzinfo=eng.TZ)
        if local < end and start < end:
            return max(local, start)
    return None


async def person_why(o, a, since: datetime) -> str:
    """Положена ли желающему `a` SMS о месте `o`: «» — да, иначе код `WHY_SMS`."""
    if a.get("lab"):
        return "lab"
    if a.get("sms_off"):
        return "sms_off"
    if a.get("archived"):
        return "archived"
    if a.get("sms_skip"):
        return "sms_skip"
    if rule.phone(a.get("phone"))[1]:
        return "sms_phone"
    if await db.invite_live_elsewhere(a["id"], o["id"]):
        return "live"
    if await db.invited_since(a["patient_id"], since):
        return "today"
    if await db.invites_of_appt(a["id"]) >= PER_APPT:
        return "per_appt"
    return ""


async def _hold(o, why: str, send_at: datetime | None = None) -> int:
    fields = {"hold": why}
    if send_at is not None:
        fields["send_at"] = send_at
    if o["hold"] != why or (send_at is not None and o["send_at"] != send_at):
        await db.offer_mark(o["id"], **fields)
    return 0


async def _wave_over(o, now: datetime) -> bool:
    """Волна кончилась: прошло `WAVE_WAIT` или все её приглашённые ответили «Nu» / выбыли."""
    if o["wave_at"] is not None and now >= o["wave_at"] + WAVE_WAIT:
        return True
    mine = [i for i in await db.invites_of(o["id"]) if int(i["wave"]) == int(o["wave"])]
    return bool(mine) and all(i["state"] in (db.INVITE_NO, db.INVITE_LOST) for i in mine)


async def step(o, now: datetime, s: dict) -> int:
    """Один шаг места: решить, уходит ли волна, и отправить её. Ответ — сколько SMS ушло."""
    wave = int(o["wave"])
    if wave >= WAVES:
        return await _hold(o, "done") if await _wave_over(o, now) else 0
    if wave > 0 and not await _wave_over(o, now):
        return 0
    if o["slot_at"] - now < LEAD_SMS:
        return await _hold(o, "lead")
    if int(o["depth"]) > s[splan.LINK_KEY]["offer_chain"]:
        return await _hold(o, "chain")
    if o["hold"] in RETRY_HOLDS and o["send_at"] is not None and now < o["send_at"]:
        return 0
    due = o["send_at"]
    if wave == 0 and due is None:
        due = o["created_at"] + PAUSE
        await db.offer_mark(o["id"], send_at=due)
    when = send_from(max(now, due or now))
    # час на стойке не обещает SMS, которой к тому часу уже не положено уйти: ни по сроку до
    # места, ни по потолку того дня
    if when is not None and o["slot_at"] - when < LEAD_SMS:
        return await _hold(o, "lead")
    room = 0
    if when is not None:
        room = s[splan.LINK_KEY]["offer_daily"] - await db.offer_sms_since(cw.day_start(when))
        if room <= 0:
            return await _hold(o, "cap")
    if when is None or when > now:
        return await _hold(o, "quiet" if due is None or due <= now else "", when)
    since = cw.day_start(now)
    asked = {i["appt_id"] for i in await db.invites_of(o["id"])}
    picks = []
    for a in await cw.candidates(o):
        if a["id"] in asked or await person_why(o, a, since):
            continue
        picks.append(a)
        if len(picks) >= min(WAVE_SIZE, room):
            break
    if not picks:
        return await _hold(o, "none" if wave == 0 else "done")
    return await _send_wave(o, wave + 1, picks, now)


async def _send_wave(o, wave: int, picks: list, now: datetime) -> int:
    """Коды одной волны одним запросом, затем SMS каждому; приглашение — только при SMS."""
    outcome, urls = await plink_loop.offer_codes(o, picks)
    if outcome != plink_loop.LINKS:
        word = {plink_loop.STOP: "stop", plink_loop.REFUSED: "refused"}.get(outcome, "offline")
        return await _hold(o, word, now + RETRY)
    sent, hold, unused = 0, "", []
    for a in picks:
        code, url = urls[a["id"]]
        if hold:
            unused.append(code)
            continue
        got = await sms_loop.send_offer(o, a, url)
        if got == sms_loop.OFFER_SENT:
            await db.invite_add(o["id"], a["id"], a["patient_id"], a["starts_at"], db.INVITE_SENT,
                                wave=wave, code=code)
            sent += 1
            continue
        unused.append(code)
        if got in RETRY_HOLDS:
            hold = got
    await db.plink_mark_closed(unused)
    if sent:
        await db.offer_mark(o["id"], wave=wave, wave_at=now, hold=hold)
    else:
        await _hold(o, hold or "refused", now + RETRY)
    log.info("offer: place=%s wave=%d sent=%d", o["id"], wave, sent)
    return sent


async def tick(now: datetime | None = None) -> int:
    """Один проход таймера: уборка мест, затем шаг каждого открытого места."""
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    now = now or datetime.now(eng.TZ)
    async with _lock:
        s = settings()
        await _send_moved(now)
        if not on(s):
            return 0
        # ответы до волны: «Nu» открывает вторую сразу, «stop» снимает человека, первый «Vreau»
        # занимает место раньше, чем SMS уйдёт следующим
        if await db.offers_open():
            await plink_loop.tick()
        await cw.sweep(now)
        sent = 0
        for o in await db.offers_open():
            sent += await step(o, now, s)
        return sent


async def _send_moved(now: datetime) -> int:
    """SMS «mutată» тем, кто получил место по SMS: в часы бодрствования, пока пакет пускает.
    Запись снова сдвинули, отменили, пациент отказался от SMS — не уходит вовсе."""
    if not sms_loop.enabled() or not splan.awake(now.astimezone(eng.TZ)):
        return 0
    sent = 0
    for r in await db.invites_moved_unsent(now - MOVED_WINDOW, splan.MOVED_PREFIX):
        if (r["id"] in _moved_failed or r["status"] != "confirmed" or r["starts_at"] != r["slot_at"]
                or r["sms_off"] or r["archived"]):
            continue
        got = await sms_loop.send_moved(r)
        if got == sms_loop.OFFER_SENT:
            sent += 1
        elif got == "fail":
            _moved_failed.add(r["id"])
        else:
            break                        # уровень клиники или тишина сервера — следующий тик
    return sent


def moved_sms(state: str | None, wave: int, invite_id: int, settled_at: datetime, now: datetime) -> str:
    """Состояние SMS «mutată» переноса по месту (ключ `MOVED_SMS_WORDS`): по строке `sms_log`,
    без неё — ждёт таймера, пока не прошли сутки, потом «не ушла»."""
    if not int(wave or 0):
        return ""
    if state:
        return _MOVED_STATE.get(state, "sent")
    if invite_id in _moved_failed or now - settled_at >= MOVED_WINDOW:
        return "none"
    return "wait"


async def send_now(offer_id: int) -> str:
    """«Trimite acum» стойки: пауза места снимается, таймер будится. Код ответа API."""
    o = await db.offer_get(offer_id)
    if o is None or o["state"] != db.OFFER_OPEN:
        return "wl_closed"
    if int(o["wave"]) > 0:
        return "wl_sent"
    if not on():
        return "wl_no_sms"
    await db.offer_mark(offer_id, send_at=datetime.now(eng.TZ), hold="")
    wake()
    return "ok_wl_send"


# ---------- ответ пациента ----------


async def answer(link: dict, state: str, at: datetime, seq: int, cloud_auto: bool = False) -> bool:
    """Ответ по коду предложения места (`want` / `no` / `stop`) — крючок цикла ссылок; `seq` —
    номер перемены облака (порядок нажатий: в режиме «сама» место получает первый «Vreau»).
    True — приглашение сменилось и стойке есть что показать."""
    inv = await db.invite_by_code(link["code"])
    if inv is None:
        return False
    if state == db.LINK_STOP:
        return await _stop(inv)
    if state not in (db.INVITE_WANT, db.INVITE_NO):
        return False
    if not await db.invite_answer(inv["id"], state, int(seq), at):
        return False
    if state == db.INVITE_NO:
        wake()
        return True
    o = await db.offer_get(inv["offer_id"])
    # работа лаборатории, заказанная уже после SMS, тоже оставляет решение стойке
    if (o is not None and o["state"] == db.OFFER_OPEN and auto_on(cloud_auto=cloud_auto)
            and o["slot_at"] - datetime.now(eng.TZ) >= LEAD_AUTO
            and not await db.lab_waiting(inv["appt_id"])):
        await _auto_move(o, inv, at)
    return True


async def _stop(inv) -> bool:
    """«Nu mai doresc oferte»: галочка «Vrea mai devreme» снята словом пациента."""
    a = await db.earlier_appt(inv["appt_id"])
    if a is None:
        return False
    prev = request_user()
    set_request_user(PATIENT)
    try:
        if await db.earlier_set(inv["appt_id"], False):
            await db.log_event(a["patient_id"], "earlier", db.EARLIER_EVENT["sms"], actor=PATIENT["name"])
            return True
        return False
    finally:
        set_request_user(prev)


async def _auto_move(o, inv, at: datetime) -> str:
    """Перенос по нажатию пациента: подпись переноса — «sistem», отметка «Confirmat · SMS» и
    строка «Loc eliberat: cerut de pacient prin SMS» — «pacient»."""
    prev = request_user()
    set_request_user(SYSTEM)
    try:
        code = await pwait.move(o["id"], inv["appt_id"], how=db.MOVED_AUTO)
    finally:
        set_request_user(prev)
    if code != "ok_wl_move":
        log.info("offer: auto move refused place=%s: %s", o["id"], code)
        return code
    await after_move(o, inv, at)
    return code


async def after_move(o, inv, at: datetime | None = None) -> None:
    """Запись, получившая место по SMS, перенесена (сама или «Mută» стойки): отметка «Confirmat ·
    SMS» и строка летописи, если пациент нажимал «Vreau»; SMS «mutată» — таймером."""
    a = await db.appointment_brief(inv["appt_id"])
    if a is None:
        return
    when = o["slot_at"].astimezone(eng.TZ).strftime("%d.%m %H:%M")
    if at is not None:
        prev = request_user()
        set_request_user(PATIENT)
        try:
            await db.set_appt_call(inv["appt_id"], "ok", via=VIA, actor=PATIENT["name"], at=at)
            await db.log_event(a["patient_id"], "earlier", f"Loc eliberat: cerut de pacient prin SMS ({when})",
                               actor=PATIENT["name"])
        finally:
            set_request_user(prev)
    wake()


# ---------- таймер ----------


def _tick_seconds() -> float:
    try:
        sec = float(os.environ.get(TICK_ENV, "") or 0)
    except ValueError:
        sec = 0
    return sec if sec > 0 else TICK


async def _loop() -> None:
    global _wake
    _wake = asyncio.Event()
    while True:
        try:
            await tick()
        except Exception as e:  # noqa: BLE001 — фон не имеет права умереть
            log.warning("offer: tick failed: %r", e)
        _wake.clear()
        try:
            await asyncio.wait_for(_wake.wait(), timeout=_tick_seconds())
        except asyncio.TimeoutError:
            pass


def start_async() -> None:
    """Из хука старта main.py: таймер в фоне, старт его не ждёт."""
    global _task
    if _task is not None:
        return
    _task = asyncio.get_running_loop().create_task(_loop())


def wake() -> None:
    if _wake is not None:
        _wake.set()
