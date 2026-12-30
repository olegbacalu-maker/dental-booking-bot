"""Копия для телефонов сотрудников: пометки → карточки → сервер, снятие пометок по квитанции, сверка со списком сервера; включить, выключить."""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .. import db, paths
from .. import engine as eng
from . import app_cards as cards
from . import app_cards_fisa as fisa
from . import app_keys, app_loop
from . import app_wire as wire
from .app_key import ABSENT, KeyProblem, SealError
from .app_cards_fisa import HEAD, index

log = logging.getLogger("app_copy")

POLL = 1.0                          # как часто смотреть, не изменилось ли что
CALM = 2                            # столько проверок подряд без новых правок — пора слать
LONGEST = 10                        # а правки всё идут — не ждать дольше
BATCHES = 3                         # пачек за проход: он держит общий замок с заявками и телефонами
BYTES = 1024 * 1024
PACE = 1.0                          # пауза между пачками и между проходами: при короткой день у стойки открывается в полтора раза дольше
BUILDS = 400                        # собранных карточек на пачку: без предела поток неизменившихся занял бы проход на минуту
PORTION = 50                        # карточек за шаг сверки
REST = 0.1                          # и пауза после него: подряд ожидание базы у стойки удваивается
DROP = 2000                         # номеров в одной просьбе стереть
PAGES = 5                           # страниц списка сервера за проход
PULS = 300.0
LATER = 3600.0                      # отказ, который сам не пройдёт, и карточка, которая не собралась
DAILY = 86400.0
ROWS = 300_000                      # строк в списке сервера: у 20 000 фиш их 40 000, при смене ключей вдвое больше
MOVES = 5                           # раз за час сервер вправе сменить файл
STOP = 2.0                          # остановка: Windows даёт около пяти секунд на всё
RECENT = 500                        # фиш в оглавлении: большой импорт раздул бы его
STARE = "stare"                     # copy_state: PRIMA, пока первая отправка не дошла до конца
KID = "kid"                         # copy_state: ключ клиники, под которым копия на сервере начата
PIERDUT = "chei_pierdute"            # copy_state: файл ключей не прочёлся, его «включена» верить нельзя
INDEX = "idx"                       # copy_state: принятый указатель
VERIF = "verif"                     # copy_state: когда сверка дошла до конца
FISIER = "fisier"                   # copy_state: файл сервера, к которому относятся NAMED: `epoca|cur`
NAMED = "n|"                        # copy_state: номера сборки для оглавления, по строке на карточку
PRIMA, LA_ZI, RAMANE, SE_STERGE, OPRITA = "prima", "la_zi", "ramane", "se_sterge", "oprita"
LISTA, PLAN, MERS = "lista", "plan", "mers"     # сверка: читает список сервера, разбирает его, сравнивает и стирает лишнее
PORNITA, STERGE, KEY_FAIL, OFFLINE = "copie_pornita", "copie_se_sterge", "app_key_fail", "license_request_offline"

_spus: set[str] = set()      # отключённые телефоны, о которых сервер уже знает
# on: None — файл ключей занят или испорчен, спросить ещё раз; owe — сервер ещё не знает, что копию выключили
_run: dict = {"on": False, "owe": False, "stare": "", "why": "", "until": 0.0, "puls": 0.0, "due": False, "go": False, "at": None,
              "read": 0, "seen": None, "keys": None, "link": None, "epoca": "", "cur": 0, "again": False, "prima": False, "verif": 0.0,
              "medici": None, "moves": []}
# srv — что лежит на сервере: номер → отпечаток; живёт, пока идёт сверка, и правится каждой квитанцией
_aud: dict = {"st": "", "srv": None, "dupa": "", "ids": [], "marks": [], "tot": False,     # tot: `_sent` знает всё, что там лежит
              "rest": set()}                    # что сверка должна довезти прежде, чем стирать лишнее
_walk: list = []                    # карточки, которые сверка ещё не сравнила; берёт с конца
_queue: set = set()                 # карточки, которые ждут сборки
_line: list = []                    # очередь по важности
_wait: list[tuple[list[int], set]] = []     # номера пометок и их карточки без квитанции
_sent: dict = {}                    # принято сервером в этом запуске: карточка → (номер сборки, отпечаток)
_bad: dict = {}                     # не собрались или не приняты: карточка → когда пробовать снова
_lost: dict = {}                    # пометки, чей план сорвался: (пометка, значение) → (номера, когда пробовать снова)
_named: dict[str, str] = {}         # строки NAMED, как они лежат в базе
STEARSA = "copie_stearsa"            # schema_meta: когда сервер ответил, что копию стёр; пусто — погасил, а файл ещё лежит
_zis: dict = {"on": None, "acord": None}    # опция и согласие словами последнего забора; None — о них ещё не говорили
_edit: set = set()                  # фиши и деньги, у которых сменилось содержимое, а не ключ или файл сервера
_recent: dict = {}                  # из них принятые за сутки: карточка → когда, мс
_unsure: set = set()                # ответа не было, не собралась или не принята: что из неё на сервере, неизвестно
_task: asyncio.Task | None = None
_steps: asyncio.Task | None = None
_desk = asyncio.Lock()              # берётся после замка `app_loop`, не наоборот


@dataclass
class Batch:
    gen: int = 0
    cards: list[dict] = field(default_factory=list)
    of: dict = field(default_factory=dict)          # номер карточки → (карточка, номер сборки, отпечаток)
    gone: dict = field(default_factory=dict)        # номер карточки → карточка: предмета больше нет
    drop: list[str] = field(default_factory=list)   # лишнее по сверке и то, что нужно заменить, а не повторить

    def __bool__(self) -> bool:
        return bool(self.cards or self.gone or self.drop)


def _reset(**new) -> None:
    for x in (_queue, _line, _wait, _sent, _bad, _lost, _walk, _edit, _unsure, _named, _recent):
        x.clear()
    index.gol()
    _aud.update(st="", srv=None, dupa="", ids=[], marks=[], tot=False, rest=set())
    _run.update({"why": "", "until": 0.0, "puls": 0.0, "due": False, "go": False, "read": 0, "seen": None, "keys": None, "link": None,
                 "epoca": "", "cur": 0, "again": False, "prima": False, "verif": 0.0, "medici": None, "moves": [], **new})


def _put(items) -> None:
    """В очередь; прежние неудачи этих карточек забыты."""
    _queue.update(items)
    _line.clear()
    for it in items:
        _bad.pop(it, None)


def _ask() -> None:
    """Начать полную сверку: сперва — что лежит на сервере."""
    _walk.clear()
    _aud.update(st=LISTA, srv={}, dupa="", marks=[], tot=False, rest=set())


def _forget() -> None:
    """Файл сервера или ключи уже не те: отправленному верить нельзя."""
    _sent.clear()
    _unsure.clear()
    _run.update(seen=None, again=False, epoca="", cur=0)
    _ask()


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
    whole = fresh.pop((db.COPY_ALL, ""), None)
    for (k, v), ids in fresh.items():
        try:
            items = cards.plan(con, k, v)
        except Exception as e:  # noqa: BLE001 — одна больная пометка не держит остальные
            if (k, v) not in _lost:
                log.warning("copy: mark not planned: %s %s", k, type(e).__name__)
            lost[k, v] = ids, clock + app_loop.IDLE
            continue
        if k == cards.PROFIL:
            items |= {it for it in _sent if cards.fel(it) == cards.AZI}     # отправленное, которого больше нет, план не назовёт
        plans.append((k, v, ids, items))
    if _moved(now[0]):
        return False
    medici = set(eng.DOCTORS)
    if _run["medici"] not in (None, medici) and _aud["st"] in ("", MERS):
        _ask()                          # врач в фише назван ключом, а у снятого из профиля — именем
    _run["medici"] = medici
    if _run["seen"] is not None and _run["seen"][1] != now[1] and index.plin():
        index.rescrie = True            # ночью новая основа никого не ждёт
        _put([HEAD])
    # прочитаны они только теперь: сорвись проход раньше, следующий возьмёт их снова
    _run.update(read=read, seen=now)
    for mark in fresh:
        _lost.pop(mark, None)
    _lost.update(lost)
    if whole is not None:
        _lost.pop((db.COPY_ALL, ""), None)
        _aud["ids"] += whole
        if _aud["st"] in ("", MERS):
            _ask()
    for k, v, ids, items in plans:
        if k == "p":
            index.atinse.add(int(v))
            _edit.update(it for it in items if cards.fel(it) == cards.MULT)
        _put(items)
        if ids:
            _wait.append((ids, set(items)))
    return True


def _compare(con) -> None:
    """Список сервера против картотеки: чего нет — в очередь, что есть — на сравнение; лишнее сотрётся последним."""
    srv = _aud["srv"]
    items = cards.plan(con, db.COPY_ALL, "")
    _aud["marks"] = [x["i"] for x in app_keys.nedus() if not x.get("scris")]
    walk, send = [], []
    for it in items - {HEAD}:
        fp = srv.get(app_keys.id_of(*it))
        if fp != _sent.get(it, (0, fp))[1]:
            _sent.pop(it, None)
        (walk if fp and cards.fel(it) == cards.MULT else send).append(it)
    for it in [i for i in _sent if i not in items and i[1] != HEAD[1]]:
        _sent.pop(it)
    if not _index_there(con, srv):
        for it in [i for i in _sent if i[1] == HEAD[1]]:
            _sent.pop(it)
        index.gol()
    _put([*send, HEAD])
    _walk[:] = sorted(walk, key=cards.rank, reverse=True)
    if _aud["ids"]:
        _wait.append((_aud["ids"], set(items)))
    _aud.update(st=MERS, ids=[], rest={*send, HEAD})


def _index_there(con, srv: dict) -> bool:
    """Нынешний ли указатель лежит на сервере: основа — снимок на прошлую дату, и собрать её заново для сравнения нельзя."""
    if index.nou is not None or index.st is None or index.plin():
        return False
    parts = index.st["fp"].items()
    if any(srv.get(app_keys.id_of(*HEAD[:2], p)) != fp for p, fp in parts) or not index.potrivit(con):
        return False
    for p, fp in parts:
        it = (*HEAD[:2], p)
        if p or _known(it, fp):         # голову под забытым номером проход положит заново
            _sent.setdefault(it, (_known(it, fp), fp))
    return True


def _known(item: cards.Item, fp: str) -> int:
    """Номер сборки принятой карточки, который помнит база; 0 — о такой версии она не знает."""
    n, was, _at = (_named.get(NAMED + "|".join(item)) or "0||").split("|")
    return int(n) if was == fp else 0


def _extra(con) -> list[str]:
    """Чего на сервере быть не должно — по картотеке сейчас, а не когда сверка началась: день мог появиться, пока она шла."""
    now = {app_keys.id_of(*it) for it in cards.plan(con, db.COPY_ALL, "")}
    now |= {app_keys.id_of(*HEAD[:2], p) for p in index.predmete()} | {app_keys.id_of(n, "puls", "") for n in app_keys.nume_chei()}
    return [i for i in _aud["srv"] if i not in now]


def _same(item: cards.Item, number: str, fp: str) -> bool:
    """Лежит ли на сервере то же самое и известен ли номер, под которым оно собрано."""
    if item in _unsure:
        return False
    if item not in _sent and _aud["srv"] and _aud["srv"].get(number) == fp:
        n = _known(item, fp)
        if n or cards.fel(item) == cards.MULT:
            _sent[item] = (n, fp)
    return _sent.get(item, (0, ""))[1] == fp


def _absent(item: cards.Item, number: str) -> bool:
    """Денег у пациента нет, и на сервере их карточки тоже: не стирать её при каждой правке фиши. Дни стирают всегда."""
    if cards.fel(item) != cards.MULT or item in _unsure or item in _sent:
        return False
    return _aud["tot"] or bool(_aud["st"]) and number not in _aud["srv"]


def _twin(item: cards.Item, number: str, fp: str) -> bool:
    """Сервер повтор той же карточки не записывает, и номер в оглавлении оказался бы новее её самой: такую сперва стереть."""
    return item in _unsure or bool(_aud["srv"]) and _aud["srv"].get(number) == fp


def _fail(item: cards.Item, e: Exception) -> None:
    vid = item[1]
    if isinstance(e, SealError):
        log.warning("copy: card not sealed: %s %s", vid, wire.word(e.args[0]))
    else:
        log.warning("copy: card not built: %s %s", vid, type(e).__name__)


def _planned(con) -> None:
    """Разобрать список сервера; план всей картотеки сорвался — через минуту снова."""
    try:
        _compare(con)
    except KeyProblem:
        raise
    except Exception as e:  # noqa: BLE001
        _unplanned(e)


def _unplanned(e: Exception) -> None:
    k = db.COPY_ALL
    log.warning("copy: mark not planned: %s %s", k, type(e).__name__)
    _lost[k, ""] = _aud["ids"], time.monotonic() + app_loop.IDLE
    _aud.update(st="", srv=None, ids=[])
    _run["verif"] = time.monotonic()
    index.gol()                         # сверить указатель не вышло, а дописка к несверенному соврала бы об итоге


def _index(con) -> set:
    """Новые части указателя — в очередь; вернуть голову, если ехать ей рано или уже незачем."""
    failed = set()
    try:
        _put([(*HEAD[:2], p) for p in index.pregateste(con, app_keys.urm_n)])
    except KeyProblem:
        raise
    except Exception as e:  # noqa: BLE001 — указатель не собрался, а дни и фиши едут
        _fail(HEAD, e)
        return {HEAD}
    # часть не прошла — голова ждёт вместе с ней, а не крутит проходы впустую
    if any((*HEAD[:2], p) in _bad for p in index.lipsa()):
        failed.add(HEAD)
    return failed


def _gather(only: str = "") -> Batch:
    """Следующая пачка из одного снимка базы; в очереди карточка остаётся до квитанции. `only` — дни одной этой даты."""
    out, same, failed, size, built = Batch(gen=app_keys.gen()), set(), set(), 0, 0
    clock, rev = time.monotonic(), eng.CLINIC_REV
    for it in [i for i, at in _bad.items() if at <= clock]:
        _put([it])
    with db.reader() as con:
        if not _marks(con, (rev, cards.today())):
            return Batch()
        if _aud["st"] == PLAN and not only:
            _planned(con)
        if HEAD in _queue and not only and index_ready():
            failed = _index(con)
        # номер взят до сборки: у всех карточек пачки он больше, у всех прежних — меньше
        n = app_keys.urm_n() if _queue else 0
        _line[:] = [i for i in _line if i in _queue] or sorted(_queue, key=cards.rank)
        for item in _line:
            imya, vid, predmet = item
            if item in failed or only and (vid, predmet) != ("zi", only) or item == HEAD and (index.lipsa() or not index_ready()):
                continue
            built += 1
            try:
                body, number = cards.build(con, item), app_keys.id_of(imya, vid, predmet)
                if body is None and _absent(item, number):
                    same.add(item)
                elif body is None:
                    out.gone[number] = item
                elif _same(item, number, fp := app_keys.fp_of(vid, body)):
                    same.add(item)
                else:
                    card = app_keys.seal_card(imya, vid, predmet, body)
                    if _twin(item, number, fp):
                        out.drop.append(number)
                    out.cards.append(card)
                    out.of[card["id"]] = (item, n, fp)
                    size += len(card["ct"])
            except KeyProblem:
                raise
            except Exception as e:  # noqa: BLE001 — одна испорченная карточка не держит остальные
                _fail(item, e)
                failed.add(item)
            if len(out.cards) + len(out.gone) >= wire.CARD_MAX or size >= BYTES or built >= BUILDS:
                break
        # свежие правки сверку не держат: у занятой стойки очередь не пустеет никогда
        if _aud["st"] == MERS and not (_aud["rest"] - same - failed or _walk or only):
            try:
                extra = [i for i in _extra(con) if i not in out.gone][:DROP - len(out.gone) - len(out.drop)]
                out.drop += extra
                _aud["st"] = MERS if extra else ""
            except KeyProblem:
                raise
            except Exception as e:  # noqa: BLE001 — неизвестно, что лишнее, — не стирать ничего
                _unplanned(e)
    if _moved(rev):
        # профиль меняли во время сборки: в карточках могла оказаться половина прежнего
        _run["seen"] = None
        return Batch()
    _bad.update(dict.fromkeys(failed, clock + LATER))
    _unsure.update(failed - {HEAD})
    _leave(failed)
    _done(same)
    return out


def index_ready() -> bool:
    """Указатель на сервере ещё не сверен — неизвестно, дописывать его или собирать заново."""
    return _aud["st"] not in (LISTA, PLAN)


def _behind() -> bool:
    """Есть что отправлять; без плана всей копии её полнота неизвестна."""
    return bool(_queue) or not _whole()


def _whole() -> bool:
    """Картотека на сервере вся; правки, которые ещё едут, не в счёт."""
    return not (_walk or _aud["st"]) and not any(k in (db.COPY_ALL, cards.PROFIL) for k, _v in list(_lost))


def _leave(items) -> None:
    _queue.difference_update(items)
    _aud["rest"].difference_update(items)


def _done(items) -> None:
    _leave(items)
    _edit.difference_update(items)
    for _ids, left in _wait:
        # пометок после импорта тысячи, и каждая ждёт немногого: обходить меньшее
        left.difference_update(items if len(items) < len(left) else [i for i in left if i in items])


async def _release() -> None:
    """Снять пометки, у которых не осталось карточек без квитанции."""
    ids = [i for got, left in _wait if not left for i in got]
    if ids:
        await db.copy_release(ids)
        _wait[:] = [w for w in _wait if w[1]]


# ---------- отправка ----------


async def _post(link: app_loop.Link, b: Batch, **net) -> bool:
    """Отправить пачку и поверить только квитанции; False — на этом проход кончается."""
    outcome, body = await link.call(wire.copy_put, link.key.kid, b.gen, b.cards, [*b.gone, *b.drop], **net)
    if outcome != wire.OK:
        if outcome != wire.DENIED:
            _unsure.update(item for item, _n, _fp in b.of.values())
        await _refused(outcome, body)
        return False
    # замену сервер стирает раньше, чем кладёт: «стёрта» и «отказано» приходят об одном номере
    ok = set(body["done"]) - {r["id"] for r in body["refuz"]}
    now, old = time.time_ns() // 1_000_000, []
    for i, (item, n, fp) in b.of.items():
        if i in ok:
            _sent[item] = (n, fp)
            _unsure.discard(item)
            if item in _edit:
                _recent[item] = now
            if item[1] == HEAD[1]:
                old += [(*HEAD[:2], p) for p in index.confirma(item[2], fp)]
            if _aud["srv"] is not None:
                _aud["srv"][i] = fp
    for i, item in b.gone.items():
        if i in ok:
            _sent.pop(item, None)
            _recent.pop(item, None)
            _unsure.discard(item)
    for i in ok - b.of.keys() if _aud["srv"] else ():
        _aud["srv"].pop(i, None)
    if any(i in ok and it == HEAD for i, (it, _n, _fp) in b.of.items()):
        await db.copy_set(INDEX, json.dumps(index.st))
    _done({b.of[i][0] if i in b.of else b.gone[i] for i in ok if i in b.of or i in b.gone})
    _put([*old, *([HEAD] if (index.atinse or index.rescrie) and index.nou is None else ())])
    for r in body["refuz"]:
        if r["id"] not in b.of and r["id"] not in b.gone:
            continue
        item = b.of[r["id"]][0] if r["id"] in b.of else b.gone[r["id"]]
        log.warning("copy: card refused: %s %s", item[1], r["code"])
        _bad[item] = time.monotonic() + LATER
        _unsure.add(item)
        _leave([item])
    await _release()
    if _file(body["epoca"], body["cur"]):
        return False
    return bool(ok or body["refuz"])


def _file(epoca: str, cur: int) -> bool:
    """Тот ли файл у сервера; новый или возвращённый из снимка — начать со сверки."""
    if not epoca:
        return False
    moved = bool(_run["epoca"]) and (epoca != _run["epoca"] or cur < _run["cur"])
    _run.update(epoca=epoca, cur=cur)
    if moved:
        clock = time.monotonic()
        _run.update(again=True, go=True, moves=[t for t in _run["moves"] if clock - t < LATER] + [clock])
        if len(_run["moves"]) > MOVES:
            log.warning("copy: the server keeps changing its file")
            _run["until"] = clock + LATER
        if _run["stare"] == LA_ZI:
            _run["stare"] = RAMANE
    return moved


async def _refused(outcome: str, body: dict) -> None:
    code = body["code"] if outcome == wire.DENIED else outcome
    if code != _run["why"]:
        log.warning("copy: %s", wire.word(code))
    _run["why"] = code
    if code == "opt_off" and not _run["prima"]:
        # то же слово сервер говорит о копии, которую потерял сам: выключена ли опция, ответит на «prima»
        _run.update(prima=True, again=True, go=True)
    elif code == "opt_off":
        await _off(here=False)
        await db.log_clinic_event("app", "Copia pe server a fost oprită")
    elif outcome in (wire.DENIED, wire.ABSENT):
        # 404 без кода у знакомого сервера бывает на минуту выкладки
        _run["until"] = time.monotonic() + (LATER if outcome == wire.DENIED else app_loop.IDLE)


async def _puls(link: app_loop.Link) -> None:
    """Оглавление каждому ключу — последним, когда пачки уже приняты."""
    rows: dict[str, list] = {n: [] for n in (cards.FISE, *(cards.ZI + d for d in eng.DOCTORS), fisa.CONT, fisa.BANI)}
    names, news = await asyncio.to_thread(_names)
    await db.copie.copy_put(news)
    news.pop(FISIER, None)
    for k, v in news.items():
        if v is None:
            del _named[k]
        else:
            _named[k] = v
    for (imya, vid, predmet), n in names.items():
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


def _names() -> tuple[dict, dict]:
    """Что назвать телефону: карточка → номер сборки, и что из этого изменить в базе. Фиши — только сменившие содержимое за сутки."""
    edge = time.time_ns() // 1_000_000 - int(DAILY * 1000)
    fresh: dict[str, list] = {}
    for it, at in sorted(_recent.items(), key=lambda x: -x[1]):
        if at > edge and it in _sent and len(got := fresh.setdefault(it[0], [])) < RECENT:
            got.append(it)
    keep = {it for got in fresh.values() for it in got}
    for it in _recent.keys() - keep:
        if it in _sent:
            del _recent[it]
    out = {it: _sent[it][0] for it in _sent if it in keep or it == HEAD or cards.fel(it) == cards.AZI}
    want = {NAMED + "|".join(it): f"{n}|{_sent[it][1]}|{_recent.get(it, 0)}" for it, n in out.items() if n}
    news = {k: want.get(k) for k in want.keys() | _named.keys() if want.get(k) != _named.get(k)}
    # до конца сверки не всё ещё узнано на сервере, а строка о неузнанной карточке нужна, чтобы её узнать
    if _aud["st"]:
        news = {k: v for k, v in news.items() if v is not None}
    elif _run["epoca"]:
        news[FISIER] = f"{_run['epoca']}|{_run['cur']}"
    return {it: n for it, n in out.items() if n}, news


async def _tell(link: app_loop.Link) -> None:
    """Сколько уже на сервере, а в конце — «готово»: из «догоняет» копию переводит только программа."""
    s = status()
    word = LA_ZI if _whole() else _run["stare"]
    outcome, body = await link.call(wire.copy_stare, link.key.kid, word, s["n"], s["total"])
    if outcome != wire.OK:
        await _refused(outcome, body)
    elif word == LA_ZI:
        await db.copy_set(STARE, LA_ZI)
        _run["stare"] = LA_ZI


async def _begin(link: app_loop.Link) -> bool:
    """Копии у нынешнего ключа на сервере ещё нет — без «prima» он отбил бы пачку словом «опции нет»; ключи меняются — «догоняет»."""
    if _run["prima"] or await db.copy_get(KID) != link.key.kid:
        word = PRIMA
    elif _run["stare"] == LA_ZI and _aud["st"] and any(not x.get("scris") for x in app_keys.nedus()):
        word = RAMANE
    else:
        return True
    outcome, body = await link.call(wire.copy_stare, link.key.kid, word)
    if outcome != wire.OK:
        await _refused(outcome, body)
        return False
    await db.copy_set(STARE, word)
    await db.copy_set(KID, link.key.kid)
    _run.update(stare=word, prima=False)
    return True


async def _list(link: app_loop.Link) -> bool:
    """Прочитать, что лежит на сервере, страницами; пока список не дочитан, ничего не отправляется — он не устаревает."""
    for _ in range(PAGES):
        outcome, body = await link.call(wire.copy_list, link.key.kid, _aud["dupa"])
        if outcome != wire.OK:
            await _refused(outcome, body)
            return False
        ids = [_aud["dupa"], *(i for i, _fp, _g in body["rand"])]
        if any(a >= b for a, b in itertools.pairwise(ids)) or body["urm"] not in ("", *ids[1:][-1:]) or len(_aud["srv"]) + len(ids) > ROWS:
            # такой список не кончился бы никогда: сервер неисправен или захвачен
            log.warning("copy: the server's list makes no sense")
            _ask()
            _run.update(why=wire.OFFLINE, until=time.monotonic() + LATER)
            return False
        _aud["srv"].update((i, fp) for i, fp, _g in body["rand"])
        _aud["dupa"] = body["urm"]
        if not body["urm"]:
            _aud["st"] = PLAN
            return True
    _run["go"] = True
    return False


async def _finish() -> None:
    """Сверка дошла до конца: лишнего на сервере нет, значит и смены ключей доведены."""
    _aud.update(srv=None, tot=True)
    for i in _aud["marks"]:
        await asyncio.to_thread(app_keys.dus, i)
    _aud["marks"] = []
    await db.copy_set(VERIF, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    _run.update(verif=time.monotonic(), due=True)


def _gen() -> int:
    if app_keys.intors():
        raise KeyProblem(app_keys.STALE)
    return app_keys.gen()


async def _send(link: app_loop.Link) -> None:
    _run["go"] = False
    keys = (link.key.kid, await asyncio.to_thread(_gen))
    if _run["again"]:
        # у возвращённого файла то же содержимое может лежать под номером старше записанного
        _named.update(dict.fromkeys(_named, "0||"))
    if _run["keys"] != keys:
        # ключи сменились: у каждой карточки другой номер, и отправленное раньше — не она
        _forget()
        _run.update(keys=keys, until=0.0)
    if _run["again"]:
        _forget()
    elif not _aud["st"] and (time.monotonic() - _run["verif"] >= DAILY or any(not x.get("scris") for x in app_keys.nedus())):
        _ask()
    if time.monotonic() < _run["until"] or not await _begin(link):
        return
    _run["link"] = link
    if _aud["st"] == LISTA and not await _list(link):
        return
    for i in range(BATCHES):
        if i:
            await asyncio.sleep(PACE if _queue else 0)      # очередь пуста — телефону пора узнать о правке, а не ждать
        b = await asyncio.to_thread(_gather)
        await _release()
        if not b:
            break
        if not await _post(link, b):
            return
        _run["due"] = True
    if not _aud["st"] and _aud["srv"] is not None:
        await _finish()
    _run.update(why="", go=bool(_queue) or bool(_aud["st"]) and not _walk)
    _walking()
    if _run["due"] or time.monotonic() - _run["puls"] >= PULS:
        await _puls(link)
    if _run["on"] and _run["stare"] != LA_ZI and not _run["why"]:
        await _tell(link)


def _acum() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def _erase(link: app_loop.Link) -> None:
    """Копию выключили — сервер стирает свою; не ответил — спросить следующим проходом."""
    # заведённый заново файл приносит прежнее «включена», и следующий старт включил бы копию сам
    if await asyncio.to_thread(app_keys.pornita):
        await asyncio.to_thread(app_keys.pune_pornita, False)
    outcome, body = await link.call(wire.copy_stare, link.key.kid, SE_STERGE)
    if outcome == wire.OK or outcome == wire.DENIED and body["code"] == "opt_off":
        # 200 приходит и тогда, когда файл сотрёт только ежечасная задача сервера: о конце скажет забор
        await db.set_meta(STEARSA, _acum() if outcome == wire.OK and body["stare"] == OPRITA else "")
        await db.copy_forget(here=False)
        _run["owe"] = False


def _phone_off(base: str, token: str, id: str, **net):
    return wire.call(base, "phone/off", token, {"id": id}, **net)


async def _late(link: app_loop.Link) -> None:
    """Режим чтения: карточки не едут, а стереть копию и отключить телефон директор вправе и без оплаты."""
    for r in await db.app_phone_rows():
        # не сказать сейчас — потерянный телефон ожил бы с оплатой, пока компьютер клиники выключен
        if r["off_at"] is not None and not r["off_sent"] and r["id"] not in _spus and (await link.call(_phone_off, r["id"]))[0] == wire.OK:
            _spus.add(r["id"])      # в базу это запишет обычный проход: сервер повтор принимает
    async with _desk:
        # забора с «стёрта» здесь нет: пока сервер не ответит, что копии нет, его спрашивают ещё раз
        if _run["owe"] or _run["on"] is False and await db.get_meta(STEARSA) == "":
            await _erase(link)


def oprit_pe_server(id: str) -> bool:
    """Сервер знает, что телефон отключён, а база узнает это только после режима чтения."""
    return id in _spus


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


# ---------- сверка порциями ----------


def _portion() -> None:
    """Собрать и сравнить следующие карточки; другая — в очередь: её заново соберёт проход."""
    part = [_walk.pop() for _ in range(min(PORTION, len(_walk)))]
    same, other, failed = set(), [], set()
    try:
        with db.reader() as con:
            for item in part:
                if item in _queue:
                    _aud["rest"].add(item)          # её соберёт проход, а до тех пор неизвестно, что от неё на сервере
                    continue
                try:
                    body, number = cards.build(con, item), app_keys.id_of(*item)
                    fp = body and app_keys.fp_of(item[1], body)
                except KeyProblem:
                    raise
                except Exception as e:  # noqa: BLE001 — на сервере остаётся её прежний, годный вид
                    _fail(item, e)
                    failed.add(item)
                    continue
                if body is not None and _aud["srv"].get(number) == fp:
                    _sent[item] = (_sent.get(item) or (_known(item, fp), fp))[0], fp
                    same.add(item)
                else:
                    other.append(item)
    except Exception:
        _walk.extend(reversed(part))
        raise
    _bad.update(dict.fromkeys(failed, time.monotonic() + LATER))
    _unsure.update(failed)
    _done(same)
    _edit.update(other)
    _aud["rest"].update(other)
    _put(other)


async def _walked() -> None:
    while True:
        async with _desk:
            if not _walk or not _run["on"]:
                break
            try:
                await asyncio.to_thread(_portion)
                await _release()
            except Exception as e:  # noqa: BLE001 — база занята или ключи меняют: продолжит следующий проход
                log.warning("copy: check stopped: %s", type(e).__name__)
                return
        await asyncio.sleep(REST)
    app_loop.wake()


def _walking() -> None:
    global _steps
    if _walk and (_steps is None or _steps.done()):
        _steps = asyncio.get_running_loop().create_task(_walked())


async def verifica() -> bool:
    """«Verifică copia»: полная сверка ближайшим проходом; False — копия выключена."""
    if not _run["on"]:
        return False
    _run["verif"] = -DAILY              # замка не ждать: проход держит его, пока отвечает сеть
    app_loop.wake()
    return True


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
    global _task, _steps
    if on and (_task is None or _task.done()):
        _task = asyncio.get_running_loop().create_task(_watch())
    elif not on and _task is not None:
        _task.cancel()
        _task = None
        if _steps is not None:
            _steps.cancel()
            _steps = None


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
            await db.del_meta(STEARSA)
            await db.copy_hook()
            await db.copy_set(STARE, PRIMA)
            await db.copy_set(KID, link.key.kid)
            await asyncio.to_thread(app_keys.pune_pornita, True)
        except (KeyProblem, OSError):
            await db.copy_forget(here=True)
            _run["owe"] = True
            return KEY_FAIL
        _reset(on=True, owe=False, stare=PRIMA, at=None)
        _ask()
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
        await _remember()
        await db.copy_hook()
    _watching(on)


async def _remember() -> None:
    """Что база помнит о принятом сервером; верить ему можно только вместе со списком сервера."""
    _named.update(await db.copie.copy_rows(NAMED))
    for key, value in _named.items():
        item, at = tuple(key.removeprefix(NAMED).split("|", 2)), int(value.rsplit("|", 1)[1])
        if at:
            _recent[item] = at
    if at := await db.copy_get(FISIER):
        epoca, cur = at.rsplit("|", 1)
        _run.update(epoca=epoca, cur=int(cur))
    raw = await db.copy_get(INDEX)
    index.st = json.loads(raw) if raw else None
    _ask()


async def _last(link: app_loop.Link, day: str) -> None:
    async with _desk:
        b = await asyncio.to_thread(_gather, day)
        if b:
            await _post(link, b, timeout=STOP)


async def inchide() -> None:
    """Программу закрывают: одна попытка отправить сегодняшние дни; не успели — пометки в базе, дошлёт следующий старт."""
    link = _run["link"]
    try:
        if _run["on"] and link is not None and not _run["why"] and index_ready() and app_loop.target() is not None:
            await asyncio.wait_for(_last(link, cards.today().isoformat()), STOP)
    except Exception as e:  # noqa: BLE001 — остановка обязана дойти до конца
        log.warning("copy: last sending failed: %s", type(e).__name__)
    finally:
        _watching(False)


async def _seen(body: dict) -> None:
    """Что сервер сказал о копии в заборе: стёрта, догоняет, другой файл."""
    said = body.get("copie")
    if said is not None:
        _zis.update(on=said["on"], acord=said["acord"])
        if said["stare"] == OPRITA and _run["on"] is False and not _run["owe"]:
            async with _desk:
                if _run["on"] is False and await db.get_meta(STEARSA) == "":
                    await db.set_meta(STEARSA, _acum())
    if said is None or not _run["on"] or not _run["stare"]:
        return
    if said["stare"] == OPRITA:
        _run.update(prima=True, again=True)
    elif said["stare"] == RAMANE and _run["stare"] == LA_ZI:
        _run["stare"] = RAMANE
    _file(said["epoca"], said["cur"])


async def startup() -> None:
    """До первого прохода цикла: `db.init` триггеры снял."""
    await _settle()


def _pace() -> float | None:
    return PACE if _run["go"] else None


def attach() -> None:
    app_loop.attach("copie", app_loop.Hook(work=_work, pace=_pace, seen=_seen, late_work=_late))


def status() -> dict:
    """Экрану: `stare` — состояние или код отказа, `n` из `total` — карточек на сервере, `nu_s_au_strans` — что не собралось: карточка или пометка."""
    on = bool(_run["on"] or _run["on"] is None and _run["why"])
    # `_gather` в своём потоке меняет оба набора: обход живого оборвался бы ошибкой
    queue, bad = set(_queue).union(list(_walk)), list(_bad)
    stare = _run["why"] or _run["stare"] or LA_ZI if on else SE_STERGE if _run["owe"] else OPRITA
    return {"on": on, "stare": stare, "n": len(_sent), "total": len(queue.union(list(_sent), bad)), "at": _run["at"],
            "nu_s_au_strans": sorted([*(f"{vid}|{predmet}" for _k, vid, predmet in bad), *(f"{k}|{v}" for k, v in list(_lost))])}


def la_server() -> bool:
    """Лежит ли на сервере копия — по самой базе, а не по памяти: это слово печатают пациенту; не прочлось — «лежит»."""
    try:
        file = paths.db_file()
        if file is None or not file.exists():       # иначе драйвер завёл бы пустой файл
            return True
        with db.reader() as con:
            return con.execute("SELECT 1 FROM copy_state WHERE key = ? UNION ALL SELECT 1 FROM schema_meta WHERE key = ? AND value = ''",
                               (db.COPY_HERE, STEARSA)).fetchone() is not None
    except Exception as e:  # noqa: BLE001 — занятая база не повод сказать «копии нет»
        log.warning("copy: state not read: %s", type(e).__name__)
        return True


async def ecran() -> dict:
    """То, чего нет в `status()`: `fise` из `fise_total` — принятые сервером фиши (None — ещё сверяется), `on` и `acord` — слова забора."""
    n = sum(vid == "fisa" for _k, vid, _predmet in list(_sent))
    rows = await db._fetch(f"SELECT COUNT(*) AS n FROM patients WHERE {fisa._LIVE}")
    return {"la_server": await asyncio.to_thread(la_server), "fise": n if _aud["tot"] or _run["stare"] == PRIMA else None,
            "fise_total": rows[0]["n"], "stearsa": await db.get_meta(STEARSA), **_zis}
