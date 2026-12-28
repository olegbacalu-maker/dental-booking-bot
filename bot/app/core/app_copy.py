"""Копия для телефонов сотрудников: пометки → карточки → сервер, снятие пометок по квитанции; включить, выключить, заметить правку."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from .. import db
from .. import engine as eng
from . import app_cards as cards
from . import app_keys, app_loop
from . import app_wire as wire
from .app_key import ABSENT, KeyProblem, SealError

log = logging.getLogger("app_copy")

POLL = 1.0                          # как часто смотреть, не изменилось ли что
CALM = 2                            # столько проверок подряд без новых правок — пора слать
LONGEST = 10                        # а правки всё идут — не ждать дольше
BATCHES = 3                         # пачек за проход: он держит общий замок с заявками и телефонами
BYTES = 1024 * 1024
PACE = 0.2                          # пауза между проходами, пока есть что слать
PULS = 300.0
LATER = 3600.0                      # отказ, который сам не пройдёт, и карточка, которая не собралась
STARE = "stare"                     # copy_state: PRIMA, пока первая отправка не дошла до конца
KID = "kid"                         # copy_state: ключ клиники, под которым копия на сервере начата
PIERDUT = "chei_pierdute"            # copy_state: файл ключей не прочёлся, его «включена» верить нельзя
PRIMA, LA_ZI, SE_STERGE, OPRITA = "prima", "la_zi", "se_sterge", "oprita"
PORNITA, STERGE, KEY_FAIL, OFFLINE = "copie_pornita", "copie_se_sterge", "app_key_fail", "license_request_offline"

# on: None — файл ключей занят или испорчен, спросить ещё раз; owe — сервер ещё не знает, что копию выключили
_run: dict = {"on": False, "owe": False, "stare": "", "why": "", "until": 0.0, "puls": 0.0, "due": False, "go": False, "at": None,
              "read": 0, "seen": None, "keys": None}
_queue: set = set()                 # карточки, которые ждут сборки
_wait: list[tuple[list[int], set]] = []     # номера пометок и их карточки без квитанции
_sent: dict = {}                    # принято сервером в этом запуске: карточка → (номер сборки, отпечаток)
_bad: dict = {}                     # не собрались или не приняты: карточка → когда пробовать снова
_lost: dict = {}                    # пометки, чей план сорвался: (пометка, значение) → (номера, когда пробовать снова)
_task: asyncio.Task | None = None
_desk = asyncio.Lock()              # берётся после замка `app_loop`, не наоборот


@dataclass
class Batch:
    gen: int = 0
    cards: list[dict] = field(default_factory=list)
    of: dict = field(default_factory=dict)          # номер карточки → (карточка, номер сборки, отпечаток)
    gone: dict = field(default_factory=dict)        # номер карточки → карточка: предмета больше нет


def _reset(**new) -> None:
    _queue.clear()
    _wait.clear()
    _sent.clear()
    _bad.clear()
    _lost.clear()
    _run.update({"why": "", "until": 0.0, "puls": 0.0, "due": False, "go": False, "read": 0, "seen": None, "keys": None, **new})


# ---------- сборка, в потоке ----------


def _moved(rev: int) -> bool:
    return bool(rev % 2) or rev != eng.CLINIC_REV


def _marks(con, now: tuple) -> bool:
    """Новые пометки — в очередь; сменился профиль или день — собрать заново всё, что от них зависит. False — профиль меняют, пометки ждут."""
    fresh = db.copy_marks(con, _run["read"])
    read = max([_run["read"], *(i for ids in fresh.values() for i in ids)])
    if _run["seen"] != now:
        fresh[(cards.PROFIL, "")] = []
    clock = time.monotonic()
    for mark, (ids, at) in _lost.items():
        if at <= clock or mark in fresh:
            fresh[mark] = ids + fresh.get(mark, [])
    plans, lost = [], {}
    for (k, v), ids in fresh.items():
        try:
            items = cards.plan(con, k, v)
        except Exception as e:  # noqa: BLE001 — одна больная пометка не держит остальные
            if (k, v) not in _lost:
                log.warning("copy: mark not planned: %s %s", k, type(e).__name__)
            lost[k, v] = ids, clock + app_loop.IDLE
            continue
        if k in (db.COPY_ALL, cards.PROFIL):
            items |= _sent.keys()       # отправленное, которого больше нет, план не назовёт
        plans.append((ids, items))
    if _moved(now[0]):
        return False
    # прочитаны они только теперь: сорвись проход раньше, следующий возьмёт их снова
    _run.update(read=read, seen=now)
    for mark in fresh:
        _lost.pop(mark, None)
    _lost.update(lost)
    for ids, items in plans:
        _queue.update(items)
        for it in items:
            _bad.pop(it, None)
        if ids:
            _wait.append((ids, set(items)))
    return True


def _gather() -> Batch:
    """Следующая пачка из одного снимка базы; в очереди карточка остаётся до квитанции."""
    out, same, failed, size = Batch(gen=app_keys.gen()), set(), set(), 0
    clock, rev = time.monotonic(), eng.CLINIC_REV
    for it in [i for i, at in _bad.items() if at <= clock]:
        del _bad[it]
        _queue.add(it)
    with db.reader() as con:
        if not _marks(con, (rev, cards.today())):
            return Batch()
        # номер взят до сборки: у всех карточек пачки он больше, у всех прежних — меньше
        n = app_keys.urm_n() if _queue else 0
        for item in sorted(_queue, key=cards.rank):
            imya, vid, predmet = item
            try:
                body = cards.build(con, item)
                if body is None:
                    out.gone[app_keys.id_of(imya, vid, predmet)] = item
                elif (fp := app_keys.fp_of(vid, body)) == _sent.get(item, (0, ""))[1]:
                    same.add(item)
                else:
                    card = app_keys.seal_card(imya, vid, predmet, body)
                    out.cards.append(card)
                    out.of[card["id"]] = (item, n, fp)
                    size += len(card["ct"])
            except KeyProblem:
                raise
            except SealError as e:
                log.warning("copy: card not sealed: %s %s", vid, wire.word(e.args[0]))
                failed.add(item)
            except Exception as e:  # noqa: BLE001 — одна испорченная карточка не держит остальные
                log.warning("copy: card not built: %s %s", vid, type(e).__name__)
                failed.add(item)
            if len(out.cards) + len(out.gone) >= wire.CARD_MAX or size >= BYTES:
                break
    if _moved(rev):
        # профиль меняли во время сборки: в карточках могла оказаться половина прежнего
        _run["seen"] = None
        return Batch()
    _bad.update(dict.fromkeys(failed, clock + LATER))
    _queue.difference_update(failed)
    _done(same)
    return out


def _behind() -> bool:
    """Есть что отправлять; без плана всей копии её полнота неизвестна."""
    return bool(_queue) or any(k in (db.COPY_ALL, cards.PROFIL) for k, _v in list(_lost))


def _done(items) -> None:
    _queue.difference_update(items)
    for _ids, left in _wait:
        left.difference_update(items)


async def _release() -> None:
    """Снять пометки, у которых не осталось карточек без квитанции."""
    ids = [i for got, left in _wait if not left for i in got]
    if ids:
        await db.copy_release(ids)
        _wait[:] = [w for w in _wait if w[1]]


# ---------- отправка ----------


async def _post(link: app_loop.Link, b: Batch) -> bool:
    """Отправить пачку и поверить только квитанции; False — на этом проход кончается."""
    outcome, body = await link.call(wire.copy_put, link.key.kid, b.gen, b.cards, list(b.gone))
    if outcome != wire.OK:
        await _refused(outcome, body)
        return False
    ok = set(body["done"])
    for i, (item, n, fp) in b.of.items():
        if i in ok:
            _sent[item] = (n, fp)
    for i, item in b.gone.items():
        if i in ok:
            _sent.pop(item, None)
    _done({b.of[i][0] if i in b.of else b.gone[i] for i in ok})
    for r in body["refuz"]:
        item = b.of[r["id"]][0] if r["id"] in b.of else b.gone[r["id"]]
        log.warning("copy: card refused: %s %s", item[1], r["code"])
        _bad[item] = time.monotonic() + LATER
        _queue.discard(item)
    await _release()
    return bool(ok or body["refuz"])


async def _refused(outcome: str, body: dict) -> None:
    code = body["code"] if outcome == wire.DENIED else outcome
    if code != _run["why"]:
        log.warning("copy: %s", wire.word(code))
    _run["why"] = code
    if code == "opt_off":
        await _off(here=False)
        await db.log_clinic_event("app", "Copia pe server a fost oprită")
    elif outcome in (wire.DENIED, wire.ABSENT):
        # 404 без кода у знакомого сервера бывает на минуту выкладки
        _run["until"] = time.monotonic() + (LATER if outcome == wire.DENIED else app_loop.IDLE)


async def _puls(link: app_loop.Link) -> None:
    """Оглавление каждому ключу — последним, когда пачки уже приняты."""
    rows: dict[str, list] = {n: [] for n in (cards.FISE, *(cards.ZI + d for d in eng.DOCTORS))}
    for (imya, vid, predmet), (n, _fp) in _sent.items():
        rows.setdefault(imya, []).append((vid, predmet, n))
    at, gata = time.time_ns() // 1_000_000, not _behind()

    def seal() -> tuple[int, list[dict]]:
        return app_keys.gen(), [app_keys.seal_card(k, "puls", "", cards.puls(at, gata, r)) for k, r in rows.items()]

    gen, sealed = await asyncio.to_thread(seal)
    outcome, body = await link.call(wire.copy_put, link.key.kid, gen, [], (), sealed)
    if outcome != wire.OK:
        await _refused(outcome, body)
        return
    _run.update(puls=time.monotonic(), due=False, at=at)


async def _tell(link: app_loop.Link) -> None:
    """Первая отправка: сколько уже на сервере, а в конце — «готово»."""
    s = status()
    word = PRIMA if _behind() else LA_ZI
    outcome, body = await link.call(wire.copy_stare, link.key.kid, word, s["n"], s["total"])
    if outcome != wire.OK:
        await _refused(outcome, body)
    elif word == LA_ZI:
        await db.copy_set(STARE, LA_ZI)
        _run["stare"] = LA_ZI


async def _begin(link: app_loop.Link) -> bool:
    """Приём перевели — у нового ключа копии на сервере ещё нет, и пачку без «prima» он отбил бы словом «опции нет»."""
    if await db.copy_get(KID) == link.key.kid:
        return True
    outcome, body = await link.call(wire.copy_stare, link.key.kid, PRIMA)
    if outcome != wire.OK:
        await _refused(outcome, body)
        return False
    await db.copy_set(STARE, PRIMA)
    await db.copy_set(KID, link.key.kid)
    _run["stare"] = PRIMA
    return True


def _gen() -> int:
    if app_keys.intors():
        raise KeyProblem(app_keys.STALE)
    return app_keys.gen()


async def _send(link: app_loop.Link) -> None:
    _run["go"] = False
    keys = (link.key.kid, await asyncio.to_thread(_gen))
    if _run["keys"] != keys:
        # ключи сменились: у каждой карточки другой номер, и отправленное раньше — не она
        _sent.clear()
        _run.update(keys=keys, seen=None, until=0.0)
    if time.monotonic() < _run["until"] or not await _begin(link):
        return
    for _ in range(BATCHES):
        b = await asyncio.to_thread(_gather)
        await _release()
        if not (b.cards or b.gone):
            break
        if not await _post(link, b):
            return
        _run["due"] = True
    _run.update(why="", go=bool(_queue))
    if _run["due"] or time.monotonic() - _run["puls"] >= PULS:
        await _puls(link)
    if _run["on"] and _run["stare"] == PRIMA and not _run["why"]:
        await _tell(link)


async def _erase(link: app_loop.Link) -> None:
    """Копию выключили — сервер стирает свою; не ответил — спросить следующим проходом."""
    # заведённый заново файл приносит прежнее «включена», и следующий старт включил бы копию сам
    if await asyncio.to_thread(app_keys.pornita):
        await asyncio.to_thread(app_keys.pune_pornita, False)
    outcome, body = await link.call(wire.copy_stare, link.key.kid, SE_STERGE)
    if outcome == wire.OK or outcome == wire.DENIED and body["code"] == "opt_off":
        await db.copy_forget(here=False)
        _run["owe"] = False


async def _work(link: app_loop.Link) -> None:
    async with _desk:
        try:
            if _run["on"] is None:
                await _settle()
            if _run["on"]:
                await _send(link)
            elif _run["owe"]:
                await _erase(link)
        except KeyProblem as e:
            # откат файла лечит только смена ключей: экрану он нужен отдельным словом
            code = app_keys.STALE if str(e) == app_keys.STALE else KEY_FAIL
            if _run["why"] != code:
                log.warning("copy: %s", wire.word(code))
            _run.update(why=code, go=False)


# ---------- кто замечает правку ----------


async def _sign() -> tuple:
    return await db.copy_seq(), eng.CLINIC_REV, cards.today()


async def _watch() -> None:
    """Пометку ставит SQL, а цикл приложения спит до минуты: разбудить его через две спокойные секунды."""
    seen, calm, busy = None, 0, 0       # busy — сколько проверок назад увидели первую неотправленную правку
    while True:
        try:
            now = await _sign()
        except Exception:  # noqa: BLE001 — база закрывается или занята: посмотреть через секунду
            now = seen
        if now != seen:
            seen, calm, busy = now, 0, busy + 1
        elif busy:
            calm, busy = calm + 1, busy + 1
        if calm >= CALM or busy >= LONGEST:
            calm = busy = 0
            app_loop.wake()
        await asyncio.sleep(POLL)


def _watching(on: bool) -> None:
    global _task
    if on and (_task is None or _task.done()):
        _task = asyncio.get_running_loop().create_task(_watch())
    elif not on and _task is not None:
        _task.cancel()
        _task = None


# ---------- включить и выключить ----------


async def _off(here: bool) -> None:
    """Выключить на этом компьютере; `here` — на сервере копия осталась, её стирает `_erase`."""
    # сперва признак: упала программа между шагами — старт увидит «выключена, а на сервере лежит»
    await asyncio.to_thread(app_keys.pune_pornita, False)
    _watching(False)
    await db.copy_forget(here)
    _reset(on=False, owe=here, stare="")


async def porneste(actor: str) -> str:
    """Включить копию: код ответа для экрана."""
    link, code = await app_loop.ready()
    if link is None:
        return code
    async with _desk:
        if _run["on"]:
            return PORNITA
        try:
            await asyncio.to_thread(app_keys.creeaza, link.key.kid)
            if await db.copy_get(db.COPY_HERE) is not None:
                # «prima» оставила бы прежнюю копию как есть, вместе с теми, кого за это время стёрли
                _run["owe"] = True
                await _erase(link)
                if _run["owe"]:
                    return OFFLINE
            # сервер спрашивают до первой пометки: без опции или согласия копия не включается
            outcome, body = await link.call(wire.copy_stare, link.key.kid, PRIMA)
            if outcome != wire.OK:
                return body["code"] if outcome == wire.DENIED else OFFLINE
            await db.copy_hook()
            await db.copy_set(STARE, PRIMA)
            await db.copy_set(KID, link.key.kid)
            await asyncio.to_thread(app_keys.pune_pornita, True)
        except (KeyProblem, OSError):
            await db.copy_forget(here=True)
            _run["owe"] = True
            return KEY_FAIL
        _reset(on=True, owe=False, stare=PRIMA, at=None)
        _watching(True)
    await db.log_clinic_event("app", "Copia pe server a fost pornită", actor=actor)
    app_loop.wake()
    return PORNITA


async def opreste(actor: str) -> str:
    """Выключить копию и стереть её на сервере; связи нет — сотрётся, когда появится."""
    async with _desk:
        if _run["on"] is False:
            # файл ключей пропал, и старт решил «выключена», а копия на сервере лежит
            if not _run["owe"] and await db.copy_get(db.COPY_HERE) is not None:
                _run["owe"] = True
                app_loop.wake()
            return STERGE
        try:
            if _run["on"] is None and _run["why"]:
                # признак записать некуда: файл заведёт заново проход, а выключить просят сейчас
                await db.copy_forget(here=True)
                _reset(on=False, owe=True, stare="")
            else:
                await _off(here=True)
        except (KeyProblem, OSError):
            return KEY_FAIL
    await db.log_clinic_event("app", "Copia pe server a fost oprită", actor=actor)
    app_loop.wake()
    return STERGE


async def _settle() -> None:
    """Включена ли копия по файлу ключей; включена — триггеры на место и всё пересобрать."""
    here = await db.copy_get(db.COPY_HERE) is not None
    stare = await db.copy_get(STARE) or "" if here else ""
    lost = bool(here and await db.copy_get(PIERDUT))

    def ask() -> tuple[bool | None, bool]:
        on = app_keys.pornita()
        try:
            app_keys.gen()
        except KeyProblem as e:
            # не прочёлся — это не «выключили», стирать копию на сервере нельзя; решит проход, когда файл заведут заново
            return on or (None if here and str(e) != ABSENT else False), False
        if lost and stare and not on:
            app_keys.pune_pornita(True)     # файл завели заново, и «включена» в нём пропала; база помнит
            on = True
        return on, not on and here

    try:
        on, owe = await asyncio.to_thread(ask)
    except OSError:
        _run["on"] = None
        return
    if on is None:
        if not lost:
            await db.copy_set(PIERDUT, "1")
        code = KEY_FAIL
        if _run["why"] != code:
            log.warning("copy: %s", wire.word(code))
    elif lost:
        await db.copy_set(PIERDUT, "")
    _reset(on=on, owe=owe, stare=stare if on else "", why=KEY_FAIL if on is None else "")
    if on:
        await db.copy_hook()
    _watching(on)


async def startup() -> None:
    """До первого прохода цикла: `db.init` триггеры снял."""
    await _settle()


def _pace() -> float | None:
    return PACE if _run["go"] else None


def attach() -> None:
    app_loop.attach("copie", app_loop.Hook(work=_work, pace=_pace))


def status() -> dict:
    """Экрану: `stare` — состояние или код отказа, `n` из `total` — карточек на сервере, `nu_s_au_strans` — что не собралось: карточка или пометка."""
    on = bool(_run["on"] or _run["on"] is None and _run["why"])
    # `_gather` в своём потоке меняет оба набора: обход живого оборвался бы ошибкой
    queue, bad = set(_queue), list(_bad)
    stare = _run["why"] or _run["stare"] or LA_ZI if on else SE_STERGE if _run["owe"] else OPRITA
    return {"on": on, "stare": stare, "n": len(_sent), "total": len(queue.union(list(_sent), bad)), "at": _run["at"],
            "nu_s_au_strans": sorted([*(f"{vid}|{predmet}" for _k, vid, predmet in bad), *(f"{k}|{v}" for k, v in list(_lost))])}
