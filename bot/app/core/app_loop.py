"""Приложение: ключ клиники на сервере, забор посылок и ответы; что делать с посылкой, решают крючки `attach`."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .. import db
from .. import engine as eng
from . import app_key, app_keys
from . import app_wire as wire
from . import license as lic
from . import rsa_verify

log = logging.getLogger("app_loop")

TICK = 20.0
IDLE = 60.0                         # заявки выключены, телефонов нет, связи нет — спешить некуда
FAR = 3600.0                        # сервер прежнего выпуска: адреса `/v1/app/` у него нет
TICK_ENV = "DENTART_APP_TICK_S"     # стенд: все паузы одним числом секунд
ROUNDS = 5                          # `more: true` — забрать ещё в том же проходе, не больше раз
META_SEEN = "app_seen"              # последнее, что сервер сказал о заявках клиники
META_LOST = "app_lost"              # посылки, оставшиеся под прежним ключом
LOST_DAYS = timedelta(days=30)

# исходы прохода, кроме слов сервера
NONE, WORKS, ELSEWHERE, NO_KEY, BUSY = "none", "ok", "key_elsewhere", "no_key", "key_busy"


@dataclass(frozen=True)
class Link:
    """Связь одного прохода: `call(wire.fn, …)` исполняет запрос в потоке; `body` — ответ последнего забора."""
    base: str
    token: str
    clinic: str
    key: app_key.ClinicKey
    body: dict

    async def call(self, fn, *args, **kw) -> tuple[str, dict]:
        return await _net(fn, self.base, self.token, *args, **kw)


@dataclass(frozen=True)
class Hook:
    """Что делает с посылками один вид: `take(посылка, связь)`, `bad(номер)`, `settled(принятые, стёртые)`, `work(связь)`."""
    # сперва пишет в базу; None — ответ серверу уйдёт из `owed`
    take: Callable[[dict, Link], Awaitable[dict | None]] | None = None
    bad: Callable[[str], dict] | None = None
    owed: Callable[[], Awaitable[list[dict]]] | None = None
    settled: Callable[[list[dict], set], Awaitable[None]] | None = None
    work: Callable[[Link], Awaitable[None]] | None = None
    # ответ каждого удачного забора — и до рождения ключа, когда `work` не зовётся
    seen: Callable[[dict], Awaitable[None]] | None = None
    # пауза короче обычной, пока крючку есть чего ждать; None — обычная
    pace: Callable[[], float | None] | None = None
    # идёт и без связи, и в режиме чтения
    tidy: Callable[[], Awaitable[None]] | None = None
    # True — посылки вида забирать и в режиме чтения: `take` ответит на них отказом
    late: Callable[[], bool] | None = None
    # режим чтения: стереть на сервере и отключить — ничего не присылая
    late_work: Callable[[Link], Awaitable[None]] | None = None
    # True — посылки вида пока не забирать; серверу вид объявлен всё равно
    wait: Callable[[], bool] | None = None


_hooks: dict[str, Hook] = {}
_seen: dict = {"known": False, "visible": False, "on": False}
_lost: dict = {"kid": "", "n": 0, "at": None}
_run: dict = {"outcome": "", "elsewhere": False, "told": None, "wait": IDLE, "copy": ""}
_task: asyncio.Task | None = None
_wake: asyncio.Event | None = None
_lock = asyncio.Lock()


def attach(name: str, hook: Hook) -> None:
    """Крючок вида при старте; имя вида из `app_wire.KINDS` с `take` попадает в `kinds` забора."""
    _hooks[name] = hook


def kinds() -> list[str]:
    return [k for k in wire.KINDS if k in _hooks and _hooks[k].take is not None]


def _now_kinds() -> list[str]:
    return [k for k in kinds() if (wait := _hooks[k].wait) is None or not wait()]


# ---------- куда, можно ли ----------


def target(late: bool = False) -> tuple[str, str, str] | None:
    """(база, токен, клиника) — только при живой лицензии; `late` — и в режиме чтения."""
    s = lic.current() if lic.applies() else None
    t = lic.renew_target()
    if s is None or t is None or s.wall or s.claim is None or not (
            s.state in (lic.st.ACTIVE, lic.st.GRACE) or late and s.state == lic.st.READONLY):
        return None
    base = wire.base_of(t[0])
    return (base, t[1], s.claim.clinic_id) if base and rsa_verify.renew_url_ok(base) else None


async def _net(fn, base: str, token: str, *args, timeout: float = wire.TIMEOUT, **kw) -> tuple[str, dict]:
    return await asyncio.to_thread(fn, base, token, *args, timeout=timeout, agent=f"DentPilot/{eng.APP_VERSION}",
                                   extra=lic.identity(), **kw)


# ---------- ключ ----------


async def _announce(t: tuple, key: app_key.ClinicKey, take_over: bool = False) -> str:
    """Сказать серверу ключ и виды; повторно — только когда что-то из этого сменилось или программа перезапущена."""
    told = (*t, key.kid, tuple(kinds()))
    if _run["told"] == told and not take_over:
        return wire.OK
    outcome, body = await _net(wire.key, t[0], t[1], key.kid, key.pk, kinds(), take_over)
    if outcome != wire.OK:
        return await _denied(outcome, body)
    _run.update(told=told, elsewhere=False)
    if body["lost"]:
        await _lost_put(key.kid, body["lost"])
    return wire.OK


async def _denied(outcome: str, body: dict) -> str:
    """Отказ сервера одним словом; ключ на другом компьютере запоминается для экрана."""
    code = body.get("code", "") if outcome == wire.DENIED else outcome
    if outcome == wire.DENIED:
        _run["told"] = None                 # сервер мог забыть ключ — в следующий раз объявим снова
        _run["elsewhere"] = code == ELSEWHERE
        # удачного забора на этом компьютере могло не быть ни разу, а перевести приём директор может только из раздела
        if code == ELSEWHERE and "cereri" in body:
            await _seen_put(body["cereri"])
        if code == ELSEWHERE and "rez" in body:
            await _each("seen", {"rez": body["rez"]})
    return code


async def _born(state: str, anew: bool = False) -> app_key.ClinicKey | None:
    """Новый ключ клиники; прежний, который на этом компьютере не прочесть, заменяется, а с `anew` — и годный."""
    try:
        key = await asyncio.to_thread(app_key.create, over_lost=state != app_key.ABSENT, anew=anew)
    except (app_key.KeyProblem, OSError):
        return None
    log.warning("app: new clinic key, previous one: %s", wire.word(state))
    # занятый файл копии приёму заявок не помеха: корень досменит ближайший проход
    await _copy_keys(None, key, nou=True)
    return key


async def ready() -> tuple[Link | None, str]:
    """Связь для подключения телефона: (связь, "") или (None, код отказа). Ключа клиники ещё нет — рождается здесь."""
    async with _lock:
        t = target()
        if t is None:
            return None, lic.READONLY_CODE
        try:
            state, key = await asyncio.to_thread(app_key.read)
        except OSError:
            return None, "app_key_fail"
        key = key or await _born(state)
        if key is None:
            return None, "app_key_fail"
        outcome = await _announce(t, key)
        if outcome != wire.OK:
            return None, "app_elsewhere" if outcome == ELSEWHERE else "license_request_offline"
        return Link(t[0], t[1], t[2], key, {}), ""


async def take_over(actor: str, phones: bool = True) -> str:
    """Директор перевёл приём сюда: код ответа для экрана; `phones` — говорить ли о телефонах. Другой двери с `take_over` нет."""
    async with _lock:
        t = target()
        if t is None:
            return lic.READONLY_CODE
        try:
            state, key = await asyncio.to_thread(app_key.read)
        except OSError:
            return "app_key_fail"
        outcome = ELSEWHERE
        if key is not None:
            # приём уже здесь — нажали дважды или ответ потерялся: новая пара стёрла бы ждущие заявки
            _run["told"] = None
            outcome = await _announce(t, key)
        if outcome == ELSEWHERE:
            # всегда новая пара: с лежащей ожили бы прежние ключи копии и телефоны, которых за это время не отключали
            key = await _born(state, anew=True)
            if key is None:
                return "app_key_fail"
            outcome = await _announce(t, key, take_over=True)
        if outcome != wire.OK:
            return "license_request_offline"
        log.warning("app: clinic key moved to this computer")
    await db.log_clinic_event("app", "Acest calculator primește acum cererile" + " și modificările de pe telefoane" * phones, actor=actor)
    wake()
    return "app_here" if phones else "cereri_here"


# ---------- проход ----------


async def _items(items: list[dict], odd: list[dict], link: Link) -> list[dict]:
    """Каждую посылку — своему крючку; сломанная одна не останавливает остальные."""
    out = []
    for it in items:
        hook = _hooks[it["kind"]]
        try:
            got = await hook.take(it, link)
        except Exception as e:  # noqa: BLE001 — в тексте исключения может быть содержимое посылки
            log.warning("app: parcel failed: %s", type(e).__name__)
            continue
        if got is not None:
            out.append({"id": it["id"], **got})
    for o in odd:
        log.warning("app: parcel not understood: %s %s", o["why"], o["kind"])
        hook = _hooks.get(o["kind"])
        if o["id"] and hook is not None and hook.bad is not None:
            out.append({"id": o["id"], **hook.bad(o["id"])})
    return out


async def _each(part: str, *args) -> None:
    """Позвать часть `part` каждого крючка; сломанный один не останавливает остальные."""
    for name, hook in _hooks.items():
        fn = getattr(hook, part)
        if fn is not None:
            try:
                await fn(*args)
            except Exception as e:  # noqa: BLE001
                log.warning("app: %s failed: %s", wire.word(name), type(e).__name__)


async def _work(link: Link) -> None:
    await _each("work", link)


async def _answers(direct: list[dict], link: Link, owed: bool = True) -> set:
    """Отправить ответы крючков и накопленное в базе; номера, которые сервер принял или уже стёр."""
    past: set = set()
    queue = [(None, direct)] + [(h, await h.owed()) for h in _hooks.values() if owed and h.owed is not None]
    for hook, rows in queue:
        for part in wire.batches(rows):
            outcome, body = await link.call(wire.answer, part)
            if outcome != wire.OK:
                if outcome == wire.DENIED:
                    log.warning("app: answers refused: %s", body["code"])
                return past
            past |= body["done"] | body["gone"]
            if hook is not None and hook.settled is not None:
                await hook.settled([a for a in part if a["id"] in body["done"]], body["gone"])
    return past


def _far(outcome: str) -> float:
    """Час — только серверу, который приложения ещё не знал: у знакомого 404 бывает на минуту выкладки."""
    return FAR if outcome == wire.ABSENT and not _seen["known"] else IDLE


async def _late() -> None:
    """Режим чтения: крючкам с `late` — их посылки, с `late_work` — связь для стирания. Ключ здесь не рождается и не объявляется."""
    names, t = [k for k in kinds() if (late := _hooks[k].late) is not None and late()], target(late=True)
    shut = [(k, h.late_work) for k, h in _hooks.items() if h.late_work is not None]
    if not (names or shut) or t is None:
        return
    try:
        _, key = await asyncio.to_thread(app_key.read)
    except OSError:
        return
    if key is None:
        return
    for name, fn in shut:
        try:
            await fn(Link(t[0], t[1], t[2], key, {}))
        except Exception as e:  # noqa: BLE001 — сбой одного не держит чужие посылки
            log.warning("app: %s failed: %s", wire.word(name), type(e).__name__)
    if not names:
        return
    outcome, body = await _net(wire.take, t[0], t[1], key.kid, names)
    if outcome == wire.OK:
        link = Link(t[0], t[1], t[2], key, body)
        await _answers(await _items(body["items"], body["odd"], link), link, owed=False)


async def _copy_keys(copie: dict | None, key: app_key.ClinicKey | None, nou: bool = False) -> None:
    """До крючков: поколение сервера сравнить с файлом ключей копии, а корень прежнего ключа клиники сменить."""
    async def say(fn, *args) -> str:
        try:
            return await asyncio.to_thread(fn, *args)
        except (app_key.KeyProblem, OSError):
            return "copy_keys"
    # порознь: пока корень прежний, `gen_server` отказывает, а сменить корень может только `potriveste`
    why = await say(app_keys.gen_server, copie["gen"]) if copie is not None else ""
    lost = await say(app_keys.potriveste, key.kid, nou) if key is not None else ""
    why = why or lost
    if why and why != _run["copy"]:
        log.warning("app: %s", wire.word(why))
    _run["copy"] = why


async def _pass() -> tuple[str, float]:
    """Один проход: (исход, пауза до следующего)."""
    t = target()
    if t is None:
        await _late()
        return NONE, IDLE
    try:
        state, key = await asyncio.to_thread(app_key.read)
    except OSError:
        return BUSY, TICK                   # файл занят: это не «ключа нет», новый рождать нельзя
    if key is not None and (why := await _announce(t, key)) != wire.OK:
        return why, _far(why)
    for _ in range(ROUNDS):
        outcome, body = await _net(wire.take, t[0], t[1], key.kid if key else "", _now_kinds())
        if outcome != wire.OK:
            return await _denied(outcome, body), _far(outcome)
        _run["elsewhere"] = False
        await _copy_keys(body["copie"], key)
        if body["cereri"] is not None:
            await _seen_put(body["cereri"])
        await _each("seen", body)
        if key is None:
            # без ключа сервер посылок не даёт: ключ нужен, когда заявки включили или телефоны ждут новый
            if not (_seen["on"] or (state != app_key.ABSENT and body["phones"])):
                return WORKS, IDLE
            key = await _born(state)
            if key is None:
                return NO_KEY, IDLE
            if (why := await _announce(t, key)) != wire.OK:
                return why, IDLE
            continue
        link = Link(t[0], t[1], t[2], key, body)
        direct = await _items(body["items"], body["odd"], link)
        await _work(link)
        past = await _answers(direct, link)
        if not body["more"] or not past & {it["id"] for it in body["items"]}:
            break                           # всё забрано или сервер не двинулся
    return WORKS, TICK if _seen["on"] or body["phones"] else IDLE


async def tick() -> str:
    """Уборка и проход; исход пишется в лог, только когда сменился, а сервер без приложения — молча."""
    async with _lock:
        await _each("tidy")
        outcome, _run["wait"] = await _pass()
        if outcome != _run["outcome"]:
            if outcome not in (NONE, wire.ABSENT):
                log.warning("app: %s", outcome)
            _run["outcome"] = outcome
        return outcome


# ---------- память между запусками ----------


async def _seen_put(cer: dict) -> None:
    now = {"known": True, "visible": cer["visible"], "on": cer["on"]}
    if now != _seen:
        _seen.update(now)
        await db.set_meta(META_SEEN, json.dumps({"visible": now["visible"], "on": now["on"]}))


async def _lost_put(kid: str, n: int) -> None:
    """Сколько посылок осталось под прежним ключом: повтор того же объявления число не удваивает."""
    old = _lost["n"] if _lost["kid"] and _lost["kid"] != kid and lost_n() else 0
    _lost.update(kid=kid, n=old + n, at=datetime.now(timezone.utc))
    await db.set_meta(META_LOST, json.dumps({"kid": kid, "n": _lost["n"], "at": _lost["at"].isoformat()}))


def _dict(raw: str | None) -> dict:
    try:
        d = json.loads(raw or "")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


async def startup() -> None:
    seen, lost = _dict(await db.get_meta(META_SEEN)), _dict(await db.get_meta(META_LOST))
    if seen:
        _seen.update(known=True, visible=seen.get("visible") is True, on=seen.get("on") is True)
    at = wire.when(lost.get("at"))
    if at is not None and type(lost.get("n")) is int:
        _lost.update(kid=str(lost.get("kid") or ""), n=lost["n"], at=at)


# ---------- экрану ----------


def lost_n() -> int:
    """«Cereri care nu pot fi citite» — месяц после потери ключа."""
    return _lost["n"] if _lost["at"] is not None and datetime.now(timezone.utc) - _lost["at"] < LOST_DAYS else 0


def status() -> dict:
    """Экранам: {known, visible, on, works, elsewhere, lost}; без `known` сервер приложения не умеет — не показывать ничего."""
    return {**_seen, "works": _run["outcome"] == WORKS, "elsewhere": _run["elsewhere"], "lost": lost_n()}


# ---------- цикл ----------


def _pause() -> float:
    try:
        s = float(os.environ.get(TICK_ENV, "") or 0)
    except ValueError:
        s = 0
    if s > 0:
        return s
    return min([_run["wait"]] + [p for h in _hooks.values() if h.pace is not None and (p := h.pace()) is not None])


async def _loop() -> None:
    global _wake
    _wake = asyncio.Event()
    while True:
        _wake.clear()
        try:
            await tick()
        except Exception as e:  # noqa: BLE001 — фон не имеет права умереть
            log.warning("app: tick failed: %s", type(e).__name__)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=_pause())
        except asyncio.TimeoutError:
            pass


def start_async() -> None:
    """Из хука старта main.py: цикл в фоне, старт его не ждёт."""
    global _task
    if _task is None:
        _task = asyncio.get_running_loop().create_task(_loop())


def wake() -> None:
    """Пройти сейчас: состояние заявки сменилось, телефон подключают."""
    if _wake is not None:
        _wake.set()
