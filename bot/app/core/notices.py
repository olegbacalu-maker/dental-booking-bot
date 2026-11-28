"""Уведомления у часов (Tauri, пункт Т8): что сказать — решает программа,
показывает оболочка.

Контракт — docs/dentpilot-2/tauri-contract.md § 4. Три уведомления (Олег
18.10): вышло обновление, лицензия кончается, SMS осталось мало. Четвёртое
(Premium) — пациент ответил «Nu pot veni» ссылкой из SMS: стойке
позвонить; без имени и времени визита — уведомление видно без входа.

⭐ Сервер НЕ помнит, что показано, — помнит оболочка (`shell.json` по учётке
Windows). Поэтому `id` детерминирован: при неизменных данных он тот же на
каждом опросе и меняется ровно тогда, когда событие надо показать СНОВА —
новая версия, новый срок лицензии или следующий порог, новый эпизод «мало
SMS» (после пополнения). Обновление — `update:<версия>:<день>`: раз в сутки
после 10:00 по времени клиники, пока не поставлено (Олег 10.11: «напоминать
в трее… 1 раз в день хотя бы» — пилотная клиника закрыла уведомление и о
версии больше не слышала).
⛔ Без сессии и без данных пациентов: маршрут отвечает оболочке этого ПК, а
не человеку. Состояние читается из памяти процесса (`update.STATE`,
`license.current()`, счёт SMS) — база не трогается, поэтому ответ есть и в
режиме восстановления, где она не открыта.
⛔ Тексты — румынские, с действием и с ИМЕНЕМ экрана, как его видно в Setări:
клиника читает уведомление и идёт туда глазами.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
from datetime import datetime, timedelta

from .. import engine as eng
from .. import sidecar
from .. import update as upd
from . import license as lic
from . import plink_loop
from . import sms_loop
from .auth import client_is_local

log = logging.getLogger("notices")

V = 1                                     # версия контракта (`v` ответа)
LICENSE_DAYS = (7, 1)                     # за сколько дней до конца (Олег 18.10)
# С какого часа (по `eng.TZ`) напоминать об обновлении. ПК клиники часто не
# выключают на ночь, и оболочка спрашивает раз в 30 минут: смена дня в `id`
# ровно в полночь показала бы уведомление ночью, в пустой клинике, — и утром
# его уже никто не увидит («показано»). С 10:00 приём уже идёт, у ПК человек.
UPDATE_HOUR = 10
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
    return {"id": f"update:{ver}:{day}", "title": "Versiune nouă DentPilot",
            "body": f"DentPilot {ver} este gata — actualizați în Setări › Stare sistem.",
            "open": OPEN_UPDATE, "again": True}


def license_step(left: timedelta) -> int:
    """Порог (7 или 1) для оставшегося срока; 0 — ещё рано."""
    return min((d for d in LICENSE_DAYS if left <= timedelta(days=d)), default=0)


def license_item() -> dict | None:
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


def sms_item() -> dict | None:
    """SMS мало — ТО ЖЕ правило, что у пункта меню и экрана SMS (`sms_loop.low`).
    Ключ эпизода пишет цикл SMS; пока его нет (первая минута после смены
    порога), молчим: без ключа уведомление показалось бы дважды."""
    lo = sms_loop.low()
    if lo is None or not lo["since"]:
        return None
    return {"id": f"sms:{lo['limit']}:{lo['since']}", "title": lo["title"], "body": lo["text"],
            "open": OPEN_SMS}


def items(now: datetime | None = None) -> dict:
    """Ответ `GET /shell/notices`. `now` — для прогона, как у `update_item`."""
    found = (update_item(now), license_item(), sms_item(), plink_loop.cant_item(), test_item(now))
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
                 "terminate și răspunsul „Nu pot veni” al pacientului.", False),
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
    """Запрос — от оболочки ЭТОГО ПК: токен запуска задан, пир — loopback, и
    заголовок совпал (постоянное время). Иначе маршрут для всех — 404, как
    будто его нет: без оболочки (браузер второго ПК, телефон, сервер) его и нет.
    ⚠️ Пир, а не заголовки: X-Forwarded-* пишет кто угодно (`client_is_local`).
    ⚠️ Короткий токен — не токен: значение из чужих рук (dental.env пишет любая
    учётка Windows) не должно открывать дверь словом «1»."""
    want = os.environ.get(TOKEN_ENV, "").strip()
    got = request.headers.get(HEADER, "").strip()
    if len(want) < TOKEN_MIN or not client_is_local(request):
        return False
    return hmac.compare_digest(got.encode("utf-8"), want.encode("utf-8"))
