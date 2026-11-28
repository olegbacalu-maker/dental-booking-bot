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
            "open": OPEN_UPDATE}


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
            "open": OPEN_LICENSE}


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
    found = (update_item(now), license_item(), sms_item(), plink_loop.cant_item())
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
