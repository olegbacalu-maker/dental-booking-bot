"""Уведомления у часов и колокольчик: что сказать — решает программа (контракт — tauri-contract.md § 4)."""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .. import db
from .. import engine as eng
from .. import sidecar
from .. import update as upd
from . import backup_loop, cereri, demo
from . import license as lic
from . import noutati, noutati_seen
from . import plink_loop
from . import sms_loop
from . import waitlist as cwait
from .auth import (
    PERM_CERERI, PERM_SCHEDULE_ALL, PERM_SETTINGS, PERM_SMS, PERM_UPDATE, can, client_is_local, schedule_scope,
)

log = logging.getLogger("notices")

V = 1                                     # версия контракта (`v` ответа)
LICENSE_DAYS = (7, 1)                     # за сколько дней до конца
# С какого часа (по `eng.TZ`) напоминать об обновлении. ПК клиники часто не
# выключают на ночь, и оболочка спрашивает раз в 30 минут: смена дня в `id`
# ровно в полночь показала бы уведомление ночью, в пустой клинике, — и утром
# его уже никто не увидит («показано»). С 10:00 приём уже идёт, у ПК человек.
UPDATE_HOUR = 10
# тексты — румынские, с действием и именем экрана, как его видно в Setări: клиника идёт туда глазами
OPEN_UPDATE = "/admin/settings/system"
OPEN_LICENSE = "/admin/license"
OPEN_SMS = "/admin/settings/sms"


def _stamp(dt) -> str:
    """Время в ключе: UTC без двоеточий — `id` разбирать не придётся."""
    return lic.st.fmt(dt).replace("-", "").replace(":", "")


def update_day(now: datetime) -> str | None:
    """День напоминания (`YYYYMMDD` по времени клиники) — часть `id`, чтобы
    оболочка, помнящая показанные `id`, показала обновление снова назавтра.
    До `UPDATE_HOUR` — None: вчерашнее уже показано, сегодняшнее ждёт утра."""
    local = now.astimezone(eng.TZ)
    return None if local.hour < UPDATE_HOUR else local.strftime("%Y%m%d")


def update_item(now: datetime | None = None) -> dict | None:
    """Вышла версия новее, и её можно поставить. Версия, объявленная без
    установщика (`asset_pending` у собранной программы), — ещё не повод: экран
    Stare sistem в этот момент говорит «reverificăm automat». Напоминание —
    раз в сутки после `UPDATE_HOUR`, пока версия новее (`update_day`).
    `now` — для прогона; маршрут зовёт без него."""
    if not upd.newer_available() or (upd.asset_pending() and upd.is_desktop()):
        return None
    day = update_day(now or datetime.now(eng.TZ))
    if day is None:
        return None
    ver = upd.STATE["latest"].lstrip("vV")
    title, body = "Versiune nouă DentPilot", f"DentPilot {ver} este gata — actualizați în Setări › Stare sistem."
    if (main := _news(upd.notes())):
        title, body = f"DentPilot {ver} este gata", f"{main} Actualizați în Setări › Stare sistem."
    return {"id": f"update:{ver}:{day}", "title": title, "body": body, "open": OPEN_UPDATE, "again": True}


def _news(notes: dict | None) -> str:
    """«Nou: …» из описания выпуска; описания нет — пусто, и строка остаётся прежней."""
    return f"Nou: {noutati.sentence(notes['main'])}" if notes else ""


def license_step(left: timedelta) -> int:
    """Порог (7 или 1) для оставшегося срока; 0 — ещё рано."""
    return min((d for d in LICENSE_DAYS if left <= timedelta(days=d)), default=0)


def license_item(now: datetime | None = None) -> dict | None:
    """Лицензия кончается: за 7 и за 1 день до `valid_until`. Продлилась сама
    (новый файл, срок дальше) — порога нет, и уведомление молчит. После конца
    говорит баннер программы (`layout._license_banner`), не часы."""
    if not lic.applies():
        return None
    s = lic.current()
    if s is None or s.state != lic.st.ACTIVE or s.valid_until is None:
        return None
    step = license_step(s.valid_until - s.now)
    if not step:
        return None
    day = s.valid_until.astimezone(eng.TZ).strftime("%d.%m.%Y")
    if s.claim is not None and s.claim.plan == "trial":
        title, body = ("Perioada de probă se termină",
                       f"Perioada de probă DentPilot expiră la {day} — activați "
                       f"abonamentul în Setări › Licența.")
    else:
        title, body = ("Abonamentul se termină",
                       f"Abonamentul DentPilot expiră la {day} — prelungiți-l în "
                       f"Setări › Licența.")
    return {"id": f"license:{_stamp(s.valid_until)}:{step}", "title": title, "body": body,
            "open": OPEN_LICENSE, "again": True}


def sms_item(now: datetime | None = None) -> dict | None:
    """SMS мало — ТО ЖЕ правило, что у пункта меню и экрана SMS (`sms_loop.low`).
    Ключ эпизода пишет цикл SMS; пока его нет (первая минута после смены
    порога), молчим: без ключа уведомление показалось бы дважды."""
    lo = sms_loop.low()
    if lo is None or not lo["since"]:
        return None
    return {"id": f"sms:{lo['limit']}:{lo['since']}", "title": lo["title"], "body": lo["text"],
            "open": OPEN_SMS}


def cant_item(now: datetime | None = None) -> dict | None:
    """«Nu pot veni» у часов — без имени и времени визита (`plink_loop.cant_item`)."""
    return plink_loop.cant_item()


def want_item(now: datetime | None = None) -> dict | None:
    """«Vreau» на место у часов — без имени, места и врача (`plink_loop.want_item`)."""
    return plink_loop.want_item()


def late_item(now: datetime | None = None) -> dict | None:
    """«Întârzii» у часов — без имени и врача; `id` — по последнему предупреждению, незакрытому и сегодняшнему."""
    at = _clock(now)
    came = [t for t, _ in _lates["rows"] if at - t < LATE_WINDOW]
    if not came or max(came) < _lates["top"]:
        return None                       # последнее закрыли: о прежних часы уже говорили
    minutes = next(m for t, m in _lates["rows"] if t == max(came))
    return {"id": f"intarzie:{_stamp(max(came))}", "title": "Pacientul întârzie", "open": "/admin",
            "body": f"Un pacient a apăsat „Întârzii”: vine cu ~{minutes} min mai târziu. Îl vedeți în Panoul principal."}


def hold_item(now: datetime | None = None) -> dict | None:
    """Час, забронированный с телефона, — без имени, часа и врача; `id` — по последней броне, у которой час не прошёл."""
    at = _clock(now)
    came = [r["at"] for r in _holds["rows"] if _hold_end(r) > at]
    if came and _holds["top"] and max(came) < _holds["top"]:
        return None                       # позднюю разобрали: об оставшихся часы уже говорили вместе с ней
    return {"id": f"rezervare:{_stamp(max(came))}", "title": "Oră rezervată de pe telefon",
            "body": "Completați pacientul în Panoul principal.", "open": "/admin"} if came else None


def items(now: datetime | None = None) -> dict:
    """Ответ `GET /shell/notices` — только поводы реестра с `clock`, в порядке
    реестра. `now` — для прогона, как у `update_item`."""
    # по имени, а не ссылкой: прогон подменяет функцию модуля, и подмена должна дойти
    found = (globals()[c.clock](now) for c in CAUSES if c.clock)
    return {"v": V, "items": [it for it in found if it is not None]}


# ---------- слово оболочке ----------
# Оболочка спрашивает сама раз в полчаса, и первый её опрос приходит раньше,
# чем движок сходил за версией: без слова уведомление о версии опаздывало бы на
# полчаса после каждого запуска. Сторож сравнивает набор `id` и говорит слово
# `notices` (контракт § 2), когда в наборе появился новый.

WATCH_EVERY_S = 60.0                      # набор меняют и часы: 10:00, порог лицензии

_told: frozenset = frozenset()            # набор `id`, о котором оболочка уже слышала
_task: asyncio.Task | None = None
_loop: asyncio.AbstractEventLoop | None = None
_wake: asyncio.Event | None = None


def announce(now: datetime | None = None) -> bool:
    """Сказать оболочке слово, если в наборе есть `id`, которого не было при
    прошлом вызове. True — слово ушло. Пропавший `id` (обновили, пополнили) —
    не повод: показывать по нему нечего. Набор запоминается и без оболочки —
    серверный запуск просто молчит."""
    global _told
    ids = frozenset(it["id"] for it in items(now)["items"])
    fresh = ids - _told
    _told = ids
    return bool(fresh) and sidecar.say_notices()


async def _watch(every: float) -> None:
    while True:
        # окно свёрнуто — колокольчик не опрашивает, а бронь с телефона нужна у часов как раз тогда
        await _read_holds()
        await _read_lates(_clock(None))
        # снять флаг и посчитать набор — без `await` между ними: крючок проверки
        # версии, пришедший позже, останется взведённым до следующего круга
        _wake.clear()
        try:
            announce()
        except Exception as e:  # noqa: BLE001 — сторож уведомлений программу не роняет
            log.warning("уведомления у часов: набор не посчитан: %r", e)
        try:
            await asyncio.wait_for(_wake.wait(), every)
        except asyncio.TimeoutError:
            pass


def poke() -> None:
    """Пересчитать набор сейчас, не дожидаясь минуты. Зовётся из ЛЮБОГО потока:
    проверка версии живёт в своём (`update.after_check`), а состояние поводов
    читается только в цикле событий — там же, где его читает маршрут."""
    loop, wake = _loop, _wake
    if loop is None or wake is None:
        return
    try:
        loop.call_soon_threadsafe(wake.set)
    except RuntimeError:
        pass                              # цикл уже закрыт: программа останавливается


def watch_async(every: float = WATCH_EVERY_S) -> None:
    """Из хука старта main.py, ДО первой проверки версии: её конец — первый
    повод для слова. Без оболочки (сервер, прогон, демо) сторожа нет: слово
    сказать некому."""
    global _task, _loop, _wake
    if _task is not None or not sidecar.linked():
        return
    _loop = asyncio.get_running_loop()
    _wake = asyncio.Event()
    upd.after_check(poke)
    _task = _loop.create_task(_watch(every))


# ---------- что Windows делает с уведомлением ----------
# Знает это только оболочка: она сообщает коды (`POST /shell/notices/state`,
# контракт § 4), слова для экрана Stare sistem — здесь. «Windows приняла» не
# значит «человек увидел»: при окне во весь экран и в режиме «Nu deranjați»
# баннера нет, и без этой строки программа молчала бы об этом.

STATES = ("on", "off", "quiet", "unknown")
WHY = {"off": ("app", "system", "policy", "no_passport"), "quiet": ("fullscreen", "dnd", "banners")}
RESULTS = ("banner", "quiet", "off", "failed", "lost")
SHOWN_KEPT = 16                           # исходов показа в памяти: оболочка шлёт последние восемь
BODY_MAX = 8192
TEST_WAIT = timedelta(seconds=90)         # дольше Windows с ответом не тянет: показ ~7 с и очередь
TEST_KEPT = timedelta(minutes=10)         # потом ответ кнопки с экрана уходит
TEST_TITLE = "Notificare de test DentPilot"
TEST_BODY = "Dacă vedeți acest mesaj lângă ceas, notificările DentPilot funcționează."

_win: dict = {"state": "unknown", "why": "", "centre": True, "at": None}
_shown: dict = {}                         # id -> {"result", "why", "at"}
_test: dict = {"id": "", "at": None, "n": 0}

_CENTRE = ("Notificările ajung doar în centrul de notificări Windows (clopoțelul de lângă ceas), "
           "fără banner pe ecran.")
_NOTHING = "Programul nu poate anunța nimic lângă ceas."
_WIN_PATH = "Setări Windows › Sistem › Notificări"
_QUIET_WHY = {"fullscreen": "fereastra programului este pe tot ecranul",
              "dnd": "în Windows este pornit „Nu deranjați”",
              "banners": "bannerele DentPilot sunt oprite în setările Windows"}
# состояние, причина -> (значок, тон, строка, подстрочник, кнопка «Deschide setările Windows»)
_ROWS = {
    ("on", ""): ("check", "ok", "pornite — notificările apar lângă ceas",
                 "Lângă ceas programul anunță: o versiune nouă, licența care expiră, SMS-urile pe "
                 "terminate, răspunsurile „Nu pot veni” și „Întârzii” ale pacienților și cererile de loc.", False),
    ("off", "app"): ("excl", "warn", "oprite pentru DentPilot în setările Windows",
                     f"{_NOTHING} Porniți-le în {_WIN_PATH} › DentPilot.", True),
    ("off", "system"): ("excl", "warn", "oprite în Windows pentru toate programele",
                        f"{_NOTHING} Porniți-le în {_WIN_PATH}.", True),
    ("off", "policy"): ("excl", "warn", "oprite de administratorul calculatorului",
                        f"{_NOTHING} Notificările sunt oprite printr-o regulă a calculatorului; "
                        "programul nu le poate porni.", False),
    ("off", "no_passport"): ("excl", "warn", "indisponibile — lipsește scurtătura DentPilot din meniul Start",
                             "Windows arată notificări doar programelor instalate. Reinstalați DentPilot "
                             "cu programul de instalare.", False),
    ("quiet", "fullscreen"): ("excl", "warn", f"acum fără banner — {_QUIET_WHY['fullscreen']}",
                              f"{_CENTRE} La fel se întâmplă când în Windows este pornit „Nu deranjați” "
                              "sau sunt oprite bannerele pentru DentPilot.", False),
    ("quiet", "dnd"): ("excl", "warn", f"acum fără banner — {_QUIET_WHY['dnd']}",
                       f"{_CENTRE} Opriți „Nu deranjați” din același clopoțel.", True),
    ("quiet", "banners"): ("excl", "warn", f"fără banner — {_QUIET_WHY['banners']}",
                           f"{_CENTRE} Porniți bannerele în {_WIN_PATH} › DentPilot.", True),
    ("unknown", ""): ("info", "mute", "necunoscut — Windows nu a răspuns",
                      "Programul nu a putut afla dacă notificările sunt pornite. Trimiteți o notificare "
                      "de test și vedeți dacă apare lângă ceas.", False),
}
# обе галочки DentPilot сняты: записи не будет и в центре уведомлений
_ROW_NOWHERE = ("excl", "warn", "nu se văd — bannerele și centrul de notificări sunt oprite pentru DentPilot",
                f"Notificările nu apar nici pe ecran, nici în centrul de notificări. Porniți-le în "
                f"{_WIN_PATH} › DentPilot.", True)
_OFF_WHY = {"app": "notificările DentPilot sunt oprite", "system": "notificările Windows sunt oprite",
            "policy": "notificările sunt oprite de administratorul calculatorului",
            "no_passport": "lipsește scurtătura DentPilot din meniul Start"}


def _clock(now: datetime | None) -> datetime:
    return now or datetime.now(eng.TZ)


def shell_expected() -> bool:
    """Есть ли оболочка, которая может сообщить состояние: тот же признак, что
    открывает ей дверь `/shell/…`, — токен запуска. Без него (сервер, демо,
    браузерный запуск) строки «Notificări Windows» нет вовсе."""
    return len(os.environ.get(TOKEN_ENV, "").strip()) >= TOKEN_MIN


def _pair(state, why) -> tuple[str, str]:
    """Состояние и причина — только из известных; чужое слово — «не знаем»."""
    if state not in STATES:
        return "unknown", ""
    if state in WHY:
        return (state, why) if why in WHY[state] else ("unknown", "")
    return state, ""


def state_in(body, now: datetime | None = None) -> bool:
    """Принять сообщение оболочки (`POST /shell/notices/state`). False — не тот
    формат. Незнакомые коды не роняют: состояние становится «не знаем», исход
    с чужим словом пропускается."""
    if not isinstance(body, dict) or body.get("v") != V:
        return False
    at = _clock(now)
    state, why = _pair(body.get("state"), body.get("why"))
    _win.update(state=state, why=why, centre=body.get("centre") is not False, at=at)
    shown = body.get("shown")
    for it in (shown if isinstance(shown, list) else [])[-SHOWN_KEPT:]:
        if not isinstance(it, dict):
            continue
        sid, result = it.get("id"), it.get("result")
        if not isinstance(sid, str) or not 0 < len(sid) <= 200 or result not in RESULTS:
            continue
        w = it.get("why") if isinstance(it.get("why"), str) else ""
        old = _shown.get(sid)
        if old is None or old["result"] != result or old["why"] != w:
            _shown[sid] = {"result": result, "why": w, "at": at}
    for sid in list(_shown)[:-SHOWN_KEPT]:
        del _shown[sid]
    return True


def test_start(now: datetime | None = None) -> str:
    """Кнопка «Trimite o notificare de test»: пункт `test:<время>` встаёт в
    ответ `/shell/notices`, исход оболочка вернёт в `shown`. Возвращает `id`."""
    at = _clock(now)
    # номер — чтобы вторая проверка в ту же секунду не унаследовала исход первой
    n = _test["n"] + 1
    _test.update(id=f"test:{at.astimezone(eng.TZ).strftime('%Y%m%dT%H%M%S')}-{n}", at=at, n=n)
    return _test["id"]


def test_item(now: datetime | None = None) -> dict | None:
    """Пробное уведомление — пока оболочка не сказала, чем кончилось, и не
    дольше `TEST_WAIT`. Текст — константа: ни клиники, ни пациентов."""
    if not _test["id"] or _test["id"] in _shown or _clock(now) - _test["at"] >= TEST_WAIT:
        return None
    return {"id": _test["id"], "title": TEST_TITLE, "body": TEST_BODY, "open": OPEN_UPDATE}


def _hm(at: datetime) -> str:
    return at.astimezone(eng.TZ).strftime("%H:%M")


def _test_view(now: datetime) -> dict | None:
    """Ответ под кнопкой проверки: исход из пяти и «ещё ждём»."""
    sent = _test["at"]
    if not _test["id"] or now - sent >= TEST_KEPT:
        return None

    def view(state, tone, icon, lead, text, pending=False):
        return {"state": state, "tone": tone, "icon": icon, "lead": lead, "text": text, "pending": pending}

    got = _shown.get(_test["id"])
    if got is None:
        if now - sent < TEST_WAIT:
            return view("wait", "mute", "clock", "Se așteaptă răspunsul Windows…", "", True)
        got = {"result": "lost", "why": "", "at": now}
    result, why = got["result"], got["why"]
    if result == "banner":
        return view(result, "ok", "check", "Windows a afișat notificarea", f"lângă ceas — la {_hm(got['at'])}.")
    if result == "quiet":
        if not _win["centre"]:
            return view(result, "warn", "excl", f"Trimisă la {_hm(sent)}, dar Windows nu a afișat-o nicăieri",
                        "— bannerele și centrul de notificări sunt oprite pentru DentPilot.")
        reason = f"— {_QUIET_WHY[why]}. " if why in _QUIET_WHY else ""
        return view(result, "warn", "excl", f"Trimisă la {_hm(sent)}, dar fără banner",
                    f"{reason}O găsiți în centrul de notificări Windows.")
    if result == "off":
        if why == "no_passport":
            return view(result, "warn", "excl", "Windows nu a primit notificarea", f"— {_OFF_WHY[why]}.")
        return view(result, "warn", "excl", "Windows nu a primit notificarea",
                    f"— {_OFF_WHY.get(why, _OFF_WHY['app'])}. Porniți-le și încercați din nou.")
    if result == "failed":
        return view(result, "warn", "excl", "Notificarea nu a putut fi afișată",
                    "— Windows a răspuns cu o eroare. Încercați din nou.")
    return view("lost", "warn", "excl", "Windows nu a confirmat afișarea",
                "— verificați centrul de notificări Windows și încercați din nou.")


def windows_row(now: datetime | None = None) -> dict | None:
    """Строка «Notificări Windows» экрана Stare sistem. None — оболочки нет."""
    if not shell_expected():
        return None
    at = _clock(now)
    state, why = (_win["state"], _win["why"]) if _win["at"] is not None else ("unknown", "")
    nowhere = state == "quiet" and why == "banners" and not _win["centre"]
    icon, tone, text, sub, settings = _ROW_NOWHERE if nowhere else _ROWS[(state, why)]
    return {"state": state, "why": why, "centre": _win["centre"], "icon": icon, "tone": tone,
            "text": text, "sub": sub, "settings": settings, "test": _test_view(at)}


# ---------- кто спрашивает ----------

TOKEN_ENV = sidecar.TOKEN_ENV             # 32 hex на каждый запуск оболочки (контракт § 2)
HEADER = "X-DentPilot-Shell"
TOKEN_MIN = 32


def shell_request_ok(request) -> bool:
    """Запрос от оболочки этого ПК: токен запуска задан, пир — loopback, заголовок совпал; иначе — 404 всем."""
    # пир, а не заголовки: X-Forwarded-* пишет кто угодно; короткий токен — не токен: dental.env пишет
    # любая учётка Windows, и слово «1» дверь открывать не должно
    want = os.environ.get(TOKEN_ENV, "").strip()
    got = request.headers.get(HEADER, "").strip()
    if len(want) < TOKEN_MIN or not client_is_local(request):
        return False
    return hmac.compare_digest(got.encode("utf-8"), want.encode("utf-8"))


# ---------- колокольчик: реестр поводов ----------
# Один реестр на две двери (разведка уведомлений, вариант Б): `/shell/notices`
# берёт у повода `clock` (у часов, без входа, без базы), колокольчик в шапке
# (`GET /api/notices`) — `bell`, по правам вошедшего. Слова поводов живут только
# здесь: экран и трей печатают их, своих словарей не заводят.
#
# Состояние («копия не делалась», «вышла версия») верно, пока его не исправили, и
# уходит из списка само. Событие (пациент ответил «Nu pot veni») случилось в
# момент и хранится в базе: его читает функция уровня `db` (`Event.fetch`).
# В ответе колокольчика нет «сейчас»: `at` — записанное время «с какого» (у
# события — когда случилось). «azi / ieri» клиент считает сам — иначе отпечаток
# ответа менялся бы на каждом опросе.

STATE, EVENT = "state", "event"
WARN, BRAND = "warn", "brand"
EVENT_DAYS = timedelta(days=7)            # события держатся неделю, прочитаны они или нет
READ_KEPT = timedelta(days=120)           # отметка «прочитано» старше — стирается при старте
OPEN_BACKUP = "/admin/settings/backup"
OPEN_GCAL = "/admin/google"
OPEN_CERERI = "/admin/cereri"
OPEN_TELEFON = "/admin#de-pe-telefon"    # якорь открывает список сразу (`TelInbox.tsx`)
TELL = "Spuneți directorului"
# Кнопка обновления в строке версии — тому, кому директор дал право обновлять, но не
# весь экран «Stare sistem». Маршрут в `auth.LOCAL_ONLY`: с другого устройства кнопки нет.
RUN = {"label": "Actualizează acum", "action": "/admin/update/run"}
RUN_HERE = "Doar pe calculatorul programului"
FOOT_CLOCK = ("Lângă ceas apar doar versiunea, licența, SMS-urile pe terminate, „Nu pot veni”, „Întârzii” "
              "și cererile de loc — fără nume de pacienți.")
FOOT_CLOCK_HOLD = FOOT_CLOCK.replace(" și cererile de loc", ", cererile de loc și rezervările fără pacient")
FOOT_READ = "«Citit» este al fiecărui om: colegii își văd lista lor."


@dataclass(frozen=True)
class Cause:
    """Повод-состояние. `bell(now)` — строка колокольчика (`id`, `title`, `text`,
    `open`, `act`, `at`) или None; `clock` — ИМЯ функции этого модуля для
    `/shell/notices` (пусто — у часов повода нет). `perm` — право из `PERMS`, без
    которого строки нет; None — любой вошедший. `what` — как повод назван в
    подсказке пустого списка."""
    key: str
    icon: str
    tone: str
    perm: str | None
    what: str
    bell: Callable[[datetime], dict | None] | None = None
    clock: str = ""
    shown: Callable[[], bool] | None = None     # False — у клиники такого повода нет вовсе


@dataclass(frozen=True)
class Event:
    """Повод-событие. `fetch(since)` — функция уровня `db`: строки после `since`,
    у каждой `id` (свой в пределах повода) и `at` (UTC). `scoped` — строка режется
    журналом вошедшего (`visits.mine`: врачу — свои визиты), тогда в строке нужны
    `doctor_id` и `doctor`. `words(r)` -> (заголовок, текст), `open(r)` -> путь.
    У часов события не бывает: в нём имя пациента и время визита."""
    key: str
    icon: str
    tone: str
    perm: str | None
    what: str
    fetch: Callable[[datetime], Awaitable[list]]
    words: Callable[[dict], tuple[str, str]]
    open: Callable[[dict], str]
    act: str
    scoped: bool = False


_seen: dict = {}                          # id состояния -> когда программа его впервые увидела
_events: dict = {}                        # ключ события -> строки последнего `refresh`
_holds: dict = {"rows": [], "top": None}  # живые брони без пациента и время самой поздней из виденных
_orders: dict = {"rows": [], "on": None}  # невошедшее с телефонов: чьё и когда, без слов и имён; `on` — `orders_on`
_lates: dict = {"rows": [], "top": None}  # незакрытые «Întârzii» — (когда, минуты), без имён — и последнее из виденных
LATE_WINDOW = timedelta(hours=12)         # после перезапуска часы говорят только о недавнем
_gcal: dict = {"view": None}              # крючок вкладки Google (`attach`): core модулей не знает
_gcal_state: dict = {"state": "", "at": None}


def _utc(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _since(nid: str, now: datetime) -> datetime:
    """Записанное «с какого» для состояния без своего времени: когда программа
    увидела его впервые. Не «сейчас»: следующий опрос отдаёт то же время."""
    return _seen.setdefault(nid, now)


def _update_bell(now: datetime) -> dict | None:
    """Версия — сразу, без правила 10:00 (оно для часов, где ночью некому
    смотреть). Только когда её можно поставить, как у часов."""
    if not upd.newer_available() or (upd.asset_pending() and upd.is_desktop()):
        return None
    ver = upd.STATE["latest"].lstrip("vV")
    nid = f"update:{ver}"
    text = "Gata de instalat. Programul se închide aproximativ 20 de secunde."
    return {"id": nid, "title": f"Versiune nouă DentPilot {ver}",
            "text": f"{main} {text}" if (main := _news(upd.notes())) else text,
            "open": OPEN_UPDATE, "act": "Actualizați în Stare sistem", "at": _since(nid, now)}


def _license_bell(now: datetime) -> dict | None:
    """Те же пороги и слова, что у часов; «с какого» — сам порог (7 или 1 день до
    конца срока из файла лицензии)."""
    it = license_item(now)
    if it is None:
        return None
    step = int(it["id"].rsplit(":", 1)[1])
    until = lic.current().valid_until
    # день, а не «peste 7 zile»: 7 — порог, и заголовок стоял бы с ним и за два дня до конца
    return {"id": it["id"], "title": f"{it['title']} la {until.astimezone(eng.TZ):%d.%m.%Y}",
            "text": it["body"], "open": OPEN_LICENSE, "act": "Licența",
            "at": until - timedelta(days=step)}


def _sms_bell(now: datetime) -> dict | None:
    """«Мало SMS» — то же правило и слова, что у часов; «с какого» — начало эпизода."""
    it = sms_item(now)
    if it is None:
        return None
    try:
        at = datetime.strptime(sms_loop.low()["since"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        at = _since(it["id"], now)
    return {"id": it["id"], "title": it["title"], "text": it["body"], "open": OPEN_SMS,
            "act": "SMS pacienți", "at": at}


def _backup_bell(now: datetime) -> dict | None:
    """Копия: те же условия и слова, что у полосы директору (`backup_loop.alert`).
    Эпизод — вид аварии, у старой копии — дата последней удачной."""
    txt = backup_loop.alert()
    if not txt or demo.on():
        return None
    s = backup_loop._s
    if s["local_err"]:
        nid, title, at = "backup:local", "Copia de rezervă zilnică nu s-a făcut", None
    elif s["ext_err"]:
        nid, title, at = "backup:ext", "Copia de rezervă externă nu s-a făcut", None
    else:
        ok = s["ext_ok_at"]
        nid = f"backup:old:{_stamp(ok) if ok else 'none'}"
        title = (f"Copia de rezervă externă nu s-a mai făcut de {backup_loop.STALE_DAYS} zile" if ok
                 else "Copia de rezervă externă încă nu s-a făcut")
        at = ok + timedelta(days=backup_loop.STALE_DAYS) if ok else None
    return {"id": nid, "title": title, "text": f"{txt}.", "open": OPEN_BACKUP,
            "act": "Copie de rezervă", "at": at or _since(nid, now)}


def _gcal_bell(now: datetime) -> dict | None:
    """Связь с Google нужно подключить заново — состояние вкладки Google, прочитанное
    последним `refresh`."""
    if _gcal_state["state"] != "reconnect":
        return None
    return {"id": "gcal:reconnect", "title": "Google Calendar s-a deconectat",
            "text": "Programările nu mai trec în calendarul Google. Reconectați contul.",
            "open": OPEN_GCAL, "act": "Google Calendar", "at": _gcal_state["at"] or _since("gcal:reconnect", now)}


def _cereri_bell(now: datetime) -> dict | None:
    """Новые заявки одной строкой, без имён; `id` — по последней пришедшей: разобранная заявка строку не обновляет."""
    c = cereri.counts()
    n, at = c["noua"], c["newest"]
    if not n or at is None:
        return None
    return {"id": f"cerere:{_stamp(at)}", "text": "Sunați pacientul și stabiliți ora.",
            "title": "Cerere nouă de programare" if n == 1 else f"Cereri noi de programare: {n}",
            "open": OPEN_CERERI, "act": "Deschide Cereri", "at": at}


_WD = ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică")


def order_seen(o: dict, uid: str | None, scope: str | None) -> bool:
    """Кому видно поручение телефона: регистратуре и директору — всякое, врачу — его собственное и о его визитах."""
    from .visits import mine                # отложенный: visits импортирует layout
    return scope is None or scope != "" and (bool(uid) and o["uid"] == uid or o["viz"] is not None and mine(o, scope))


def orders_on() -> bool:
    """Бывают ли здесь поручения; телефонов не было — журнал и колокольчик о них базу не спрашивают."""
    if not _orders["on"]:
        from . import app_phones            # отложенный: телефоны импортируют приложение, а не наоборот
        if app_phones.shown():
            _orders["on"] = True
    return _orders["on"] is not False


def _orders_row(rows: list) -> dict | None:
    """Невошедшее одной строкой, без имён; `id` — по последнему: решённое строку не обновляет."""
    if not rows:
        return None
    at = max(r["at"] for r in rows)
    return {"id": f"telefon:{_stamp(at)}", "title": f"De pe telefon: {len(rows) if len(rows) > 1 else 'una'} de rezolvat",
            "text": "", "open": OPEN_TELEFON, "act": "Panoul principal", "at": at}


def _cant_words(r: dict) -> tuple[str, str]:
    at = r["starts_at"].astimezone(eng.TZ)
    who = f" · {r['doctor']}" if r.get("doctor") else ""
    return (f"{r.get('name') or 'Pacientul'} nu poate veni",
            f"Vizita de {_WD[at.weekday()]} {at:%d.%m}, {at:%H:%M}{who} — a răspuns pacientul.")


def _late_words(r: dict) -> tuple[str, str]:
    at = r["starts_at"].astimezone(eng.TZ)
    who = f" · {r['doctor']}" if r.get("doctor") else ""
    return (f"{r.get('name') or 'Pacientul'} întârzie ~{r['minutes']} min",
            f"Vizita de {_WD[at.weekday()]} {at:%d.%m}, {at:%H:%M}{who} — a anunțat pacientul.")


def _hold_end(r: dict) -> datetime:
    return r["starts_at"] + timedelta(minutes=r["duration_min"])


def _hold_rows(rows: list, now: datetime) -> list[tuple[str, dict]]:
    """Брони без пациента двумя строками: час впереди и час прошёл; `id` — по последней, разобранная строку не обновляет."""
    out = []
    for key, got, tail in (("holds_open", [r for r in rows if _hold_end(r) > now], "Completați pacientul sau eliberați ora."),
                           ("hold_past", [r for r in rows if _hold_end(r) <= now], "Ora a trecut fără pacient.")):
        if not got:
            continue
        first = min(got, key=lambda r: (r["starts_at"], r["id"]))
        at = max(r["at"] if key == "holds_open" else _hold_end(r) for r in got)
        start = first["starts_at"].astimezone(eng.TZ)
        out.append((key, {
            "id": f"{key}:{_stamp(at)}", "at": at,
            "title": "Rezervare fără pacient" if len(got) == 1 else f"Rezervări fără pacient: {len(got)}",
            "text": f"{_WD[start.weekday()]} {start:%d.%m}, {start:%H:%M} · {first['doctor']}. {tail}",
            "open": f"/admin/all?date={start:%Y-%m-%d}#rezervare-{first['id']}", "act": "Deschide rezervarea"}))
    return out


def _cant_open(r: dict) -> str:
    return f"/admin/all?date={r['starts_at'].astimezone(eng.TZ):%Y-%m-%d}#vizita-{r['id']}"


# Порядок — порядок ответа `/shell/notices` (как до реестра). Новое состояние —
# строка здесь; новое событие — строка в `EVENTS` с функцией уровня `db`.
CAUSES = (
    Cause("update", "refresh", BRAND, None, "versiunile noi", _update_bell, "update_item"),
    Cause("license", "key", WARN, PERM_SETTINGS, "licența", _license_bell, "license_item"),
    Cause("sms", "chat", WARN, PERM_SMS, "SMS-urile pe terminate", _sms_bell, "sms_item"),
    Cause("plink", "phone-off", WARN, None, "", None, "cant_item"),
    Cause("plink_want", "chat", BRAND, None, "", None, "want_item"),
    Cause("plink_late", "clock", BRAND, None, "", None, "late_item"),
    Cause("hold", "mobile", BRAND, None, "", None, "hold_item"),
    Cause("test", "check", "", None, "", None, "test_item"),
    Cause("backup", "save", WARN, PERM_SETTINGS, "copiile de rezervă", _backup_bell),
    Cause("gcal", "cal", WARN, PERM_SCHEDULE_ALL, "Google Calendar", _gcal_bell),
    Cause("cerere", "phone", BRAND, PERM_CERERI, "cererile de programare", _cereri_bell, shown=cereri.shown),
)

EVENTS = (
    Event("cant", "phone-off", WARN, None, "răspunsurile pacienților", db.notice_cant_answers,
          _cant_words, _cant_open, "Deschide vizita", scoped=True),
    Event("late", "clock", BRAND, None, "întârzierile anunțate", db.notice_lates,
          _late_words, _cant_open, "Deschide vizita", scoped=True),
    Event("place", "alarm", BRAND, None, "locurile eliberate", db.notice_places,
          cwait.place_words, cwait.place_open, "Deschide locurile", scoped=True),
    Event("want", "chat", BRAND, None, "cererile de loc", db.notice_wants,
          cwait.want_words, cwait.place_open, "Deschide locurile", scoped=True),
)


def attach(*, gcal=None) -> None:
    """Крючок из `main.py`: состояние вкладки Google (`gcal_link.view`) — core модуль
    журнала не импортирует."""
    _gcal["view"] = gcal


class _Here:
    """Вкладка Google спрашивает, с этого ли ПК открыт экран: колокольчику нужна
    связь, а не кнопки."""
    client = type("Peer", (), {"host": "127.0.0.1"})()
    headers: dict = {}


async def _read_lates(now: datetime) -> None:
    if db._CONN is None:
        return
    try:
        _lates["rows"] = [(r["at"], int(r["minutes"])) for r in await db.notice_lates(now - LATE_WINDOW)]
        _lates["top"] = max((t for t in (_lates["top"], *(t for t, _ in _lates["rows"])) if t), default=None)
    except Exception as e:  # noqa: BLE001
        log.warning("колокольчик: опоздания не прочитаны: %s", type(e).__name__)


async def _read_holds() -> None:
    if db._CONN is None:                  # восстановление: базы ещё нет
        return
    try:
        _holds["rows"] = await db.notice_holds()
        _holds["top"] = max((t for t in (_holds["top"], *(r["at"] for r in _holds["rows"])) if t), default=None)
    except Exception as e:  # noqa: BLE001
        log.warning("колокольчик: брони не прочитаны: %s", type(e).__name__)


async def _read_orders(at: datetime) -> None:
    if db._CONN is None:
        return
    try:
        if _orders["on"] is None:           # телефоны могли убрать до перезапуска, а вопросы от них остались
            _orders["on"] = await db.inbox_any()
        _orders["rows"] = await db.notice_orders(at - db.PORUNCI_ASTEAPTA) if orders_on() else []
    except Exception as e:  # noqa: BLE001
        log.warning("колокольчик: поручения не прочитаны: %s", type(e).__name__)


async def refresh(now: datetime | None = None) -> None:
    """Перечитать то, что живёт не в памяти: события из базы и связь с Google.
    Зовут опрос колокольчика и старт; число в модели оболочки берёт последний
    прочитанный набор (`bell` синхронна — модель оболочки собирается без `await`)."""
    at = _clock(now)
    for ev in EVENTS:
        try:
            _events[ev.key] = await ev.fetch(at - EVENT_DAYS)
        except Exception as e:  # noqa: BLE001 — колокольчик программу не роняет
            log.warning("колокольчик: %s не прочитан: %r", ev.key, e)
    await _read_holds()
    await _read_orders(at)
    await _read_lates(at)
    try:
        await cereri.refresh()
    except Exception as e:  # noqa: BLE001
        log.warning("колокольчик: заявки не прочитаны: %s", type(e).__name__)
    view, state = _gcal["view"], _gcal_state["state"]
    if view is not None:
        try:
            state = (view(_Here()) or {}).get("state") or ""
        except Exception as e:  # noqa: BLE001
            log.warning("колокольчик: состояние Google не прочитано: %r", e)
    if state != _gcal_state["state"]:
        _gcal_state.update(state=state, at=at if state else None)


async def startup(now: datetime | None = None) -> None:
    await db.notice_reads_load(_clock(now) - READ_KEPT)
    await noutati_seen.startup()
    await refresh(now)


def _row(kind: str, icon: str, tone: str, it: dict, read: frozenset) -> dict:
    return {"id": it["id"], "kind": kind, "icon": icon, "tone": tone, "title": it["title"],
            "text": it["text"], "at": _utc(it["at"]), "open": it["open"], "act": it["act"],
            "tell": it.get("tell"), "run": it.get("run"), "unread": it["id"] not in read}


def _join(words: list) -> str:
    return words[0] if len(words) < 2 else ", ".join(words[:-1]) + " și " + words[-1]


def bell(me: dict | None, now: datetime | None = None, *, local: bool = True) -> dict:
    """Список колокольчика вошедшего: поводы реестра по его правам, «прочитано» —
    его (`uid`). Непрочитанные сверху, внутри — новее выше. `local` — запрос с ПК
    программы: только там строке версии положена кнопка обновления."""
    at = _clock(now)
    found = [(c, c.bell(at)) for c in CAUSES if c.bell is not None]
    # исправленное состояние забывается: вернётся — с новым «с какого»
    live = {it["id"] for _, it in found if it is not None}
    for nid in [k for k in _seen if k not in live]:
        del _seen[nid]
    if me is None:
        return {"items": [], "unread": 0, "empty": "", "foot": ""}
    read = db.notice_reads(str(me.get("id") or ""))
    rows, what = [], []
    for c, it in found:
        if (c.perm is not None and not can(me, c.perm)) or (c.shown is not None and not c.shown()):
            continue
        what.append(c.what)
        if it is None:
            continue
        if c.key == "update" and not can(me, PERM_SETTINGS):
            # экран настроек этому человеку закрыт: право обновлять (выбор директора) —
            # кнопка прямо в строке, без права — «Spuneți directorului». Ставить нечем
            # (установка копированием, сервер) — тоже директору: файл качают руками.
            if not can(me, PERM_UPDATE) or not upd.can_self_update():
                it = {**it, "open": "", "act": None, "tell": TELL}
            elif local:
                it = {**it, "open": "", "act": None, "run": RUN}
            else:
                it = {**it, "open": "", "act": None, "tell": RUN_HERE}
        rows.append(_row(STATE, c.icon, c.tone, it, read))
    for ev in EVENTS:
        if ev.perm is not None and not can(me, ev.perm):
            continue
        what.append(ev.what)
        scope = None
        if ev.scoped:
            from .visits import mine        # отложенный: visits импортирует layout
            scope = schedule_scope(me, eng.DOCTORS)
        for r in _events.get(ev.key, ()):
            if r["at"] <= at - EVENT_DAYS or (ev.scoped and not mine(r, scope)):
                continue
            title, text = ev.words(r)
            rows.append(_row(EVENT, ev.icon, ev.tone,
                             {"id": f"{ev.key}:{r['id']}:{_stamp(r['at'])}", "title": title, "text": text,
                              "open": ev.open(r), "act": ev.act, "at": r["at"]}, read))
    if _holds["rows"]:
        from .visits import mine            # отложенный, как выше
        scope = schedule_scope(me, eng.DOCTORS)
        what.append("rezervările fără pacient")
        # разобрали последнюю бронь — `id` откатился на прежнюю: прочитавшему позднюю она не новость
        rows += [_row(STATE, "mobile", WARN if key == "hold_past" else BRAND, it,
                      read | {it["id"]} if any(x.startswith(f"{key}:") and x > it["id"] for x in read) else read)
                 for key, it in _hold_rows([r for r in _holds["rows"] if mine(r, scope)], at)]
    if _orders["rows"]:
        scope, uid = schedule_scope(me, eng.DOCTORS), str(me.get("id") or "")
        it = _orders_row([o for o in _orders["rows"] if order_seen(o, uid, scope)])
        if it is not None:
            seen = any(x.startswith("telefon:") and x > it["id"] for x in read)
            rows.append(_row(STATE, "mobile", WARN, it, read | {it["id"]} if seen else read))
    rows.sort(key=lambda x: x["id"])
    rows.sort(key=lambda x: x["at"], reverse=True)
    rows.sort(key=lambda x: not x["unread"])
    foot = f"{FOOT_CLOCK_HOLD if _holds['rows'] else FOOT_CLOCK} {FOOT_READ}" if can(me, PERM_SETTINGS) else FOOT_READ
    return {"items": rows, "unread": sum(1 for x in rows if x["unread"]),
            "empty": f"Aici apar {_join([w for w in what if w])}.", "foot": foot}


def unread(me: dict | None) -> int | None:
    """Число на колокольчик в модели оболочки — с первого кадра страницы. None —
    никто не вошёл."""
    return None if me is None else bell(me)["unread"]


async def mark_read(me: dict, ids, now: datetime | None = None) -> int:
    """«Прочитано» по нажатию: только поводы, которые этот человек сейчас видит
    (чужой `id` из запроса не пишется)."""
    shown = {x["id"] for x in bell(me, now)["items"]}
    return await db.notice_read_mark(str(me.get("id") or ""), [i for i in ids if i in shown], _clock(now))
