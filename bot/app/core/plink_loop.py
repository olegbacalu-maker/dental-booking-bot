"""Ответ пациента ссылкой из SMS (Premium): коды, забор ответов, закрытие; отметку в журнале ставит крючок `attach`."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

from .. import db
from .. import engine as eng
from . import license as lic
from . import plink as wire
from . import rsa_verify
from . import sms_plan as plan

log = logging.getLogger("plink")

GATE = "sms_link"                           # право в файле лицензии (множество Premium в облаке)
TICK = 20.0                                 # забор ответов, пока есть живые коды
TICK_ENV = "DENTART_PLINK_TICK_S"           # стенд: секунды вместо двадцати
META_SEQ = "plink_seq"                      # последняя принятая перемена сервера
META_HOST = "plink_host"                    # адрес страницы ответа из последней выдачи
DEFAULT_HOST = "v.dentpilot.md"             # только для предпросмотра, пока кодов не выдавали
SAMPLE_CODE = "K7Q2MX"                      # код предпросмотра экрана: настоящий код — только в SMS
LATE = timedelta(hours=1)                   # ответ, нажатый перед самым началом, ещё забираем
CANT_WINDOW = timedelta(hours=12)           # уведомление у часов — про недавний «Nu pot veni»
HOT = timedelta(hours=36)                   # визит ближе — ответы забираем каждый тик
YOUNG = timedelta(hours=1)                  # и пока код новый: пациент как раз выбирает, хранить ли
SLOW = timedelta(minutes=5)                 # иначе коды визитов, живущие месяцами, спрашивали бы сервер зря
FAR = timedelta(days=390)                   # сервер держит визиты до 400 дней вперёд; дальше — отказ всему запросу
SOON = timedelta(minutes=10)                # прошедший по часам сервера визит — тоже отказ всему запросу
ASK_AGAIN = timedelta(hours=1)              # сервер страницы визитов не знает или отказал
PULL_ROUNDS = 5                             # `more: true` — забрать ещё в том же тике, не больше раз

# исходы выдачи кодов для цикла SMS
LINKS = "links"                             # коды есть: текст со ссылкой
PLAIN = "plain"                             # ссылки не будет: обычный текст
WAIT = "wait"                               # сервер молчит: строку не ставить, ждать тика
# и для таймера мест
STOP = "stop"                               # стоп-кран поставщика `link_stop`: SMS о месте нет
REFUSED = "refused"                         # прочий отказ сервера: в эту волну SMS о месте нет
# и для сверки визитов
OK = "ok"
OLD = "old"                                 # сервер страницы визитов не знает
ALL, ONE = "all", "one"                     # что видит телефон: все визиты пациента или один

_hook: dict = {"apply": None, "offer": None}
# стоп-краны поставщика из последнего забора; автоперенос — только по явному `auto: true`;
# `known` — забор был: до него «auto: false» значит «не спрашивали», а не стоп-кран
_offer: dict = {"sms": True, "auto": False, "known": False}
_task: asyncio.Task | None = None
_wake: asyncio.Event | None = None
_lock: asyncio.Lock | None = None
_last: dict = {"at": None, "outcome": "", "error": "", "applied": 0}
_cant: dict = {"seq": 0}                    # последний «Nu pot veni» за CANT_WINDOW — уведомлению у часов
_want: dict = {"seq": 0}                    # последний «Vreau» на место, оставленный стойке, — тоже к часам
# после итога или закрытия — один забор и без живых кодов: «Nu mai doresc oferte», нажатый до
# того, как итог дошёл до сервера, остаётся у него последним словом и иначе не был бы забран
_owed: dict = {"pull": False, "close": False}
# визиты: до какого часа сервер не спрашивать (прежний; отказал) и слать ли при сверке всё целиком
_srv: dict = {"old": None, "deny": None, "full": True}
_pulled: dict = {"at": None}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _agent() -> str:
    return f"DentPilot/{eng.APP_VERSION}"


def attach(*, apply, offer=None) -> None:
    """Крючки журнала при старте: корутина `apply(link, state, at) -> bool` ставит отметку
    визита по ответу на подтверждение; `offer(link, state, at, seq, cloud_auto=…) -> bool` —
    ответ на предложение места. Повторный вызов заменяет; None — ответы только копятся."""
    _hook["apply"] = apply
    _hook["offer"] = offer


def offer_flags() -> dict:
    """Стоп-краны поставщика для мест из последнего забора: `sms`, `auto`."""
    return dict(_offer)


# ---------- куда, можно ли ----------


def target() -> tuple[str, str] | None:
    """(база /v1/link/, токен) из принятого файла лицензии — как у SMS."""
    if not lic.applies():
        return None
    t = lic.renew_target()
    if t is None:
        return None
    base = wire.base_of(t[0])
    return (base, t[1]) if base and rsa_verify.renew_url_ok(base) else None


def allowed() -> bool:
    """Право `sms_link` в принятом файле (в нём уже ACTIVE/GRACE и режим чтения)."""
    return lic.feature_until(GATE) is not None


def right_until() -> str:
    u = lic.feature_until(GATE)
    return u.astimezone(eng.TZ).strftime("%d.%m.%Y") if u is not None else ""


def settings() -> dict:
    return plan.settings((eng.CONFIG or {}).get("sms"))


def link_on(s: dict | None = None) -> bool:
    """Ссылка уходит в напоминание накануне: право есть и галочка клиники стоит."""
    return allowed() and plan.link_confirm(s if s is not None else settings())


def notify_on(s: dict | None = None) -> bool:
    """Плашка «пациент ответил» на главной: ссылка работает и вложенная галочка стоит."""
    s = s if s is not None else settings()
    return link_on(s) and plan.link_notify(s)


def visit_link_on(s: dict | None = None) -> bool:
    """Ссылка на визит без вопроса: права ответа нет, галочка для этого стоит, страница включена."""
    s = s if s is not None else settings()
    return not allowed() and plan.link_plus(s) and plan.visit_page(s)


def _guard() -> asyncio.Lock:
    """Один замок на сверку, выдачу и забор: два прохода выдали бы визиту два кода."""
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


def _lang(r: dict) -> str:
    return r.get("lang") if r.get("lang") in plan.LANGS else "ro"


def _label() -> str:
    """Подпись клиники теми же словами, что в SMS (`{clinica}` румынского текста)."""
    return plan.fold(plan.clinic_label(eng.CLINIC_NAME, "ro"))


def starts_key(starts_at: datetime) -> str:
    """Начало визита строкой ключа повтора SMS (`sms_plan.idem`): к нему привязан код."""
    return starts_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def _host() -> str:
    h = await db.get_meta(META_HOST) or ""
    return h if wire.HOST_RE.match(h) else ""


# ---------- коды для напоминания ----------


async def links(rows: list[dict]) -> tuple[str, dict]:
    """(LINKS, {appt_id: адрес; "" — SMS без ссылки; нет в ответе — ждёт тика}) | (PLAIN, {}) — ссылок не будет | (WAIT, {})."""
    # код и нынешний час у сервера раньше, чем SMS в очереди: иначе вопрос о новом часе стёрла бы поздняя сверка
    s = settings()
    asks = link_on(s)
    t = target()
    if t is None or not (asks or visit_link_on(s)):
        return PLAIN, {}
    ids = [r["id"] for r in rows]
    async with _guard():
        refused = False
        if visits_on(s):
            refused = await _sync(t, s, ids) == REFUSED
        codes = {} if _old() else await db.plink_codes_for(ids, db.LINK_VISIT)
        host = await _host()
        out = {aid: wire.url(host or DEFAULT_HOST, code) for aid, code in codes.items()}
        rest = [r for r in rows if r["id"] not in out]
        if rest and (refused or not visits_on(s)):
            out |= await _confirm(t, rest, host) if asks and not refused else {r["id"]: "" for r in rest}
    bad = [aid for aid, u in out.items() if u and not plan.link_ok(u)]
    if bad:
        log.warning("plink: link address too long or malformed — plain text")
        out |= dict.fromkeys(bad, "")
    if not out:
        return WAIT, {}
    return (LINKS, out) if any(out.values()) or len(out) < len(rows) else (PLAIN, {})


async def _confirm(t: tuple[str, str], rows: list[dict], host: str) -> dict:
    """Коды вида `confirm` — пока страница визитов выключена или сервер её не знает: {appt_id: адрес или пусто}."""
    # адрес страницы забыт (картотека из копии) — живые коды без него не напечатать: новые
    have = await db.plink_codes_for([r["id"] for r in rows]) if host else {}
    out = {aid: wire.url(host, code) for aid, code in have.items()}
    # срок кода — начало СВОЕГО визита: запрос на каждое начало (накануне их десяток-другой)
    groups: dict[str, list] = {}
    for r in rows:
        if r["id"] not in have:
            groups.setdefault(starts_key(r["starts_at"]), []).append(r)
    for until, group in groups.items():
        group = group[:wire.NEW_MAX]
        outcome, body = await asyncio.to_thread(
            wire.new, t[0], t[1], until, [_lang(r) for r in group], wire.page_label(_label()),
            wire.page_phone(eng.CLINIC_PHONE), wire.TIMEOUT, _agent(), lic.identity())
        if outcome == wire.DENIED:
            why = str(body.get("code") or "")
            _last["error"] = why
            log.warning("plink: codes refused: %s", why)
            # отказ одной группе часов: выданное другим группам уходит со ссылкой
            out |= {r["id"]: "" for r in group}
            continue
        if outcome != wire.OK:
            _last["error"] = outcome
            log.warning("plink: codes not issued: %s", outcome)
            break
        await db.set_meta(META_HOST, body["host"])
        for r, code in zip(group, body["codes"]):
            await db.plink_add(code, wire.CONFIRM, r["id"], r["patient_id"], until, r["starts_at"])
            out[r["id"]] = wire.url(body["host"], code)
        log.info("plink: issued %d codes", len(body["codes"]))
    return out


# ---------- визиты на телефоне пациента ----------


def _old() -> bool:
    return _srv["old"] is not None and _now() < _srv["old"]


def visits_on(s: dict | None = None) -> bool:
    """Сообщать ли серверу о визитах: страница включена, и сервер её знает."""
    return plan.visit_page(s if s is not None else settings()) and not _old()


def phone_scope(have: str, new: str) -> str:
    """Телефон `new` при уже известном `have`: ALL — все будущие визиты, ONE — только тот, чью ссылку открыли."""
    return ALL if not have or have == new else ONE


def _refuse(outcome: str, body: dict) -> str:
    """Отказ двери визитов: сервер прежний или не хочет — до следующего часа не спрашивать."""
    if outcome not in (wire.DENIED, wire.OLD):
        _last["error"] = outcome
        return WAIT
    why = str(body.get("code") or wire.OLD)
    _last["error"] = why
    log.warning("plink: visits refused: %s", why)
    old = outcome == wire.OLD or why == "link_bad"
    _srv["old" if old else "deny"] = _now() + ASK_AGAIN
    if old:
        _srv["full"] = True
    return OLD if old else REFUSED


async def _sync(t: tuple[str, str], s: dict, ids: list[int] | None = None, pulled: bool = False) -> str:
    """Разница журнала с принятым сервером: визиты `ids` или все, у чьих пациентов есть номер. Исход: OK | WAIT | OLD | REFUSED."""
    now, way = _now(), plan.visit_way(s)
    far, soon = now + FAR, now + SOON

    async def differs() -> list[dict]:
        rows = await db.visit_rows(now, far, ids)
        # после пуска — всё целиком: сервер могли поднять из копии, а картотеку — из старого архива
        return rows if ids is None and _srv["full"] else [r for r in rows if _differs(r, way)]

    denied = ids is None and _srv["deny"] is not None and now < _srv["deny"]
    if not await differs() and (denied or not await db.visit_fresh(soon, far, 1, ids)):
        if ids is None:
            _srv["full"] = False
        return OK
    # сперва ответы: прежний номер в `set` вытеснил бы только что выбранный
    if not pulled and not (await _pull(t[0], t[1]))[0]:
        return WAIT
    await _close(*t, page=True)
    rows = await differs()
    for i in range(0, len(rows), wire.NEW_MAX):
        part = rows[i:i + wire.NEW_MAX]
        outcome, body = await asyncio.to_thread(wire.visits_set, *t, [_state(r, way) for r in part], wire.TIMEOUT,
                                                _agent(), lic.identity())
        if outcome != wire.OK:
            return _refuse(outcome, body)
        await db.visit_phone_gone(body["nr_gone"])
        await db.visit_gone(body["gone"])
        await db.visit_accept([{**r, "want_nr": "" if r["want_nr"] in body["nr_gone"] else r["want_nr"]}
                               for r in part if r["code"] not in body["gone"]], way)
    if ids is None:
        _srv["full"] = False
    if denied:
        return REFUSED
    return await _issue(t, way, soon, far, ids)


def _differs(r: dict, way: bool) -> bool:
    return (r["starts_key"] != r["want_key"] or r["state"] == db.LINK_CLOSED or bool(r["way"]) != way
            or bool(r["want_ask"]) and not r["ask"] or bool(r["want_nr"]) and r["want_nr"] != r["nr"])


def _state(r: dict, way: bool) -> dict:
    """Тело `set`: номер — только когда меняется, иначе он вытеснил бы выбранный пациентом секунду назад."""
    return {"code": r["code"], "until": r["want_key"], "ask_at": r["want_ask"], "way": way,
            "nr": r["want_nr"] if r["want_nr"] != r["nr"] else ""}


async def _issue(t: tuple[str, str], way: bool, soon: datetime, far: datetime, ids: list[int] | None) -> str:
    rows = await db.visit_fresh(soon, far, wire.NEW_MAX, ids)
    if not rows:
        return OK
    items = [{"until": r["want_key"], "lang": _lang(r), "way": way, "nr": r["want_nr"]} for r in rows]
    outcome, body = await asyncio.to_thread(wire.visits_new, *t, wire.page_label(_label()), wire.page_phone(eng.CLINIC_PHONE),
                                            items, wire.TIMEOUT, _agent(), lic.identity())
    if outcome != wire.OK:
        return _refuse(outcome, body)
    await db.set_meta(META_HOST, body["host"])
    lost, idle = [], []
    for r, code in zip(rows, body["codes"]):
        gone = r["want_nr"] in body["nr_gone"]
        if not await db.visit_add(code, r, way, "" if gone else r["want_nr"]):
            lost.append(code)
        elif gone and ids is None:
            idle.append(code)
    await db.visit_phone_gone(body["nr_gone"])
    # код без причины серверу не нужен: пациента стёрли или телефон от визитов отказался
    await db.plink_close_later(lost)
    await db.visit_undo(idle)
    log.info("plink: issued %d visits", len(body["codes"]))
    return OK


def page_on() -> bool:
    """Есть ли у клиники страница визита: включена, есть кому её показывать, и лицензия не в режиме чтения."""
    return target() is not None and plan.visit_page(settings()) and not lic.refuses("/api/schedule/", "POST")


async def visit_known(appt_id: int) -> str:
    """Адрес визита из уже выданного кода, без сети; пусто — кода с нынешним часом нет или страница выключена."""
    if not page_on() or _old():
        return ""
    code = (await db.plink_codes_for([appt_id], db.LINK_VISIT)).get(appt_id, "")
    return wire.url(await _host() or DEFAULT_HOST, code) if code else ""


async def visit_url(appt_id: int) -> tuple[str, str]:
    """Адрес визита талону и сообщению: (адрес, "") или ("", почему нет) — `off`, `old`, `refused`, `wait`, `gone`."""
    t, s = target(), settings()
    if t is None or not page_on():
        return "", "off"
    # код с нынешним часом у сервера уже есть: повторное нажатие годится и без связи
    if out := await visit_known(appt_id):
        wake()
        return out, ""
    async with _guard():
        if _old():
            return "", OLD
        got = await _sync(t, s, [appt_id])
        out = await visit_known(appt_id)
    if not out:
        return "", got if got != OK else "gone"
    wake()
    return out, ""


async def cerere_booked(cerere_id: str, pid: int, appt_id: int) -> None:
    """Заявку записали визитом: номер телефона из неё закрепляется за пациентом."""
    held = await db.cerere_phone(cerere_id)
    if held is None:
        return
    nr, was = held["nr"], held["pid"]
    if was is not None and was != pid:
        await db.visit_phone_release(was, nr)
    if await db.visit_phone_of(pid) != nr:
        await _give(pid, appt_id, nr)
        await db.cerere_phone_bound(cerere_id, pid)
    wake()


async def _give(pid: int, appt_id: int, nr: str) -> None:
    fn = db.visit_phone_all if phone_scope(await db.visit_phone_of(pid), nr) == ALL else db.visit_phone_one
    await fn(pid, appt_id, nr)


async def _apply_visit(it: dict, now: datetime) -> bool:
    """Перемена у визита: сперва телефон, который выбрал пациент, потом ответ — только на нынешний час."""
    row = await db.visit_get(it["code"])
    if row is None:
        # ответ на выдачу потерялся: у пациента стало бы два визита вместо одного
        await db.plink_close_later([it["code"]])
        _owed["close"] = True
        return False
    if it["nr"] != row["nr"]:
        if it["nr"]:
            await db.visit_nr_seen(row["code"], it["nr"])
            await _give(row["patient_id"], row["appt_id"], it["nr"])
        else:
            await db.visit_phone_gone([row["nr"]])
    at, state = _parse_at(it["at"]), it["state"]
    if state not in wire.CONFIRM_ANSWERS or at is None or it["until"] != row["now_key"]:
        return False
    if row["starts_key"] != row["now_key"]:
        await db.visit_reset(row["code"], row["now_key"], row["starts_at"])
        row = {**row, "starts_key": row["now_key"], "state": db.LINK_OPEN, "answer_at": None}
    if (row["state"], row["answer_at"], row["late"]) == (state, at, it["late"]):
        return False                        # тот же ответ: сменился только телефон
    if not await db.plink_answer(row["code"], state, it["seq"], at):
        return False
    return await _mark(row, state, at, it, it["late"])


# ---------- коды предложения места ----------


async def offer_codes(o: dict, picks: list[dict]) -> tuple[str, dict]:
    """Коды одной волны места `o` для записей `picks`: (LINKS, {appt_id: (code, адрес)}) |
    (STOP | REFUSED | WAIT, {}). Срок кода и `slot` — начало места; `starts_key` — начало
    ЗАПИСИ: перенесли её иначе — уборка устаревших закроет код, как у подтверждения."""
    t = target()
    if t is None or not allowed():
        return REFUSED, {}
    picks = picks[:wire.NEW_MAX]
    slot = starts_key(o["slot_at"])
    langs = [_lang(a) for a in picks]
    outcome, body = await asyncio.to_thread(
        wire.new, t[0], t[1], slot, langs, wire.page_label(_label()), wire.page_phone(eng.CLINIC_PHONE),
        wire.TIMEOUT, _agent(), lic.identity(), kind=wire.OFFER, slot=slot)
    if outcome == wire.DENIED:
        why = str(body.get("code") or "")
        _last["error"] = why
        log.warning("plink: offer codes refused: %s", why)
        return (STOP if why == "link_stop" else REFUSED), {}
    if outcome != wire.OK:
        _last["error"] = outcome
        log.warning("plink: offer codes not issued: %s", outcome)
        return WAIT, {}
    host = body["host"]
    await db.set_meta(META_HOST, host)
    out = {}
    for a, code in zip(picks, body["codes"]):
        await db.plink_add(code, wire.OFFER, a["id"], a["patient_id"], starts_key(a["starts_at"]), o["slot_at"])
        out[a["id"]] = (code, wire.url(host, code))
    if not all(plan.link_ok(u) for _, u in out.values()):
        await db.plink_mark_closed([c for c, _ in out.values()])
        log.warning("plink: offer link address too long or malformed")
        return REFUSED, {}
    wake()                                  # забор ответов начинается с этих кодов
    return LINKS, out


# ---------- забор ответов и закрытие ----------


async def _owed_list(key: str, ok) -> list[str]:
    return [c for c in (await db.get_meta(key) or "").split(",") if ok(c)]


async def _close(base: str, token: str, *, page: bool) -> int:
    """Закрыть на сервере: устаревшие коды живых визитов, коды и номера стёртых пациентов."""
    stale = await db.plink_stale(_now() + FAR, page)
    if stale:
        await db.plink_mark_closed(stale)
    local = await db.plink_unshut(wire.NEW_MAX)
    erased = await _owed_list(db.PLINK_CLOSE_META, wire.code_ok)
    phones = list(dict.fromkeys(await _owed_list(db.VISIT_DROP_META, wire.nr_ok)))[:wire.NEW_MAX]
    send = list(dict.fromkeys(local + erased))[:wire.NEW_MAX]
    _owed["close"] = False
    if not send and not phones:
        return 0
    outcome, body = await asyncio.to_thread(wire.close, base, token, send, wire.TIMEOUT, _agent(),
                                            lic.identity(), nr=phones)
    if outcome not in (wire.OK, wire.DENIED):
        return 0
    if outcome == wire.DENIED:
        # отказ по существу повторять незачем: код умрёт сроком на сервере
        why = str(body.get("code") or "")
        log.warning("plink: close refused: %s", why)
    await db.plink_shut([c for c in local if c in send])
    for key, ok, done in ((db.PLINK_CLOSE_META, wire.code_ok, send), (db.VISIT_DROP_META, wire.nr_ok, phones)):
        if done:
            await db.set_meta(key, ",".join(c for c in await _owed_list(key, ok) if c not in done))
    return len(send) + len(phones)


async def _results(base: str, token: str) -> int:
    """Итог программы по кодам места (`moved` / `taken`) — серверу, пока он его не примет."""
    items = await db.plink_results_unsent(wire.NEW_MAX)
    if not items:
        return 0
    outcome, body = await asyncio.to_thread(wire.result, base, token, items, wire.TIMEOUT, _agent(),
                                            lic.identity())
    if outcome not in (wire.OK, wire.DENIED):
        return 0
    if outcome == wire.DENIED:
        why = str(body.get("code") or "")
        log.warning("plink: result refused: %s", why)
    await db.plink_results_shut([c for c, _ in items])
    return len(items)


def _parse_at(raw: str) -> datetime | None:
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


async def _apply(it: dict) -> bool:
    """Одна перемена сервера → строка кода и (через крючок) отметка журнала. Ответ чужого
    вида (`want` у подтверждения, `yes` у места) не применяется."""
    if "until" in it:
        return await _apply_visit(it, _now())
    row = await db.plink_get(it["code"])
    if row is None:
        return False                        # код стёртого пациента или чужой
    at = _parse_at(it["at"])
    if at is None:
        return False
    state = it["state"]
    if state == db.LINK_CLOSED:
        await db.plink_mark_closed([row["code"]])
        await db.plink_shut([row["code"]])
        return False
    if row["kind"] == wire.OFFER:
        if state not in wire.OFFER_ANSWERS:
            return False
        if state == db.LINK_STOP:
            changed = await db.plink_stop(row["code"], it["seq"], at)
        else:
            changed = await db.plink_answer(row["code"], state, it["seq"], at)
        fn = _hook["offer"]
        if not changed or fn is None:
            return False
        return bool(await fn(row, state, at, it["seq"], cloud_auto=_offer["auto"]))
    if state not in wire.CONFIRM_ANSWERS:
        return False
    if not await db.plink_answer(row["code"], state, it["seq"], at):
        return False
    return await _mark(row, state, at, it)


async def _mark(row: dict, state: str, at: datetime, it: dict, late: int = 0) -> bool:
    fn = _hook["apply"]
    if fn is None or not await fn(row, state, at, late):
        return False
    if state == db.LINK_NO:
        _cant["seq"] = max(_cant["seq"], it["seq"])
    return True


async def _due(now: datetime) -> bool:
    """Пора ли спросить ответы."""
    if allowed() and (_owed["pull"] or await db.plink_live_count(now - LATE)):
        return True
    pace = await db.visit_pace(now - LATE, now + HOT, now - YOUNG)
    return pace == 2 or pace == 1 and (_pulled["at"] is None or abs(now - _pulled["at"]) >= SLOW)


async def _pull(base: str, token: str) -> tuple[bool, int]:
    """Забрать перемены: (сервер ответил, сколько отметок встало)."""
    n = 0
    for _ in range(PULL_ROUNDS):
        after = int(await db.get_meta(META_SEQ) or 0)
        outcome, body = await asyncio.to_thread(wire.inbox, base, token, after, wire.TIMEOUT, _agent(),
                                                lic.identity())
        if outcome != wire.OK:
            _last["error"] = str(body.get("code") or outcome) if outcome == wire.DENIED else outcome
            return False, n
        _offer.update(body["offer"], known=True)
        _owed["pull"] = False
        _pulled["at"] = _now()
        for it in body["items"]:
            if it["seq"] <= after:
                continue
            if await _apply(it):
                n += 1
        if body["seq"] > after:
            await db.set_meta(META_SEQ, str(body["seq"]))
        if not body["more"] or body["seq"] <= after:
            break                           # всё забрано — или сервер не двинулся: не крутиться
    return True, n


async def tick() -> str:
    """Один проход: закрыть устаревшее, забрать ответы, сверить визиты. Исход — слово для лога и экрана."""
    now = _now()
    t = target()
    if t is None:
        _last.update(at=now, outcome="none")
        return "none"
    async with _guard():
        s = settings()
        page = plan.visit_page(s)
        # закрытие — и без права: убрать ссылку пациента можно всегда
        closed = await _close(*t, page=page) + await _results(*t)
        if closed:
            _owed["pull"] = True
        applied, pulled = 0, False
        if allowed():
            _last["error"] = ""
        if await _due(now):
            pulled, applied = await _pull(*t)
        if _owed["close"]:
            closed += await _close(*t, page=page)
        if visits_on(s):
            await _sync(t, s, pulled=pulled)
        outcome = "applied" if applied else ("on" if allowed() else "off")
        _last.update(at=now, outcome=outcome, applied=applied)
        if applied or closed:
            log.warning("plink: tick applied=%d closed=%d", applied, closed)
        return outcome


async def startup() -> None:
    """Последние «Nu pot veni» и «Vreau» за CANT_WINDOW — уведомлениям у часов после перезапуска."""
    _cant["seq"] = await db.plink_last_no(_now() - CANT_WINDOW)
    _want["seq"] = await db.plink_last_want(_now() - CANT_WINDOW)


def wanted(seq: int) -> None:
    """«Vreau» на место ждёт стойку (программа сама не перенесла) — уведомление у часов."""
    _want["seq"] = max(_want["seq"], int(seq))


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
            log.warning("plink: tick failed: %r", e)
        _wake.clear()
        try:
            await asyncio.wait_for(_wake.wait(), timeout=_tick_seconds())
        except asyncio.TimeoutError:
            pass


def start_async() -> None:
    """Из хука старта main.py: цикл в фоне, старт его не ждёт; без файла с `renew` — пустой проход."""
    global _task
    if _task is not None:
        return
    _task = asyncio.get_running_loop().create_task(_loop())


def wake() -> None:
    if _wake is not None:
        _wake.set()


# ---------- экрану и часам ----------


CANT_TITLE = "Pacientul nu poate veni"
CANT_TEXT = ("Un pacient a apăsat „Nu pot veni” în linkul din SMS. Sunați-l — îl vedeți primul "
             "în „De confirmat”, în Panoul principal.")


def cant_item() -> dict | None:
    """Уведомление у часов на «Nu pot veni»: `id` — номер перемены, без имени пациента
    (уведомление видно на экране без входа)."""
    if not _cant["seq"] or not allowed():
        return None
    return {"id": f"plink:no:{_cant['seq']}", "title": CANT_TITLE, "body": CANT_TEXT, "open": "/admin"}


WANT_TITLE = "Un pacient vrea un loc eliberat"
WANT_TEXT = "Deschideți „Locuri eliberate”."


def want_item() -> dict | None:
    """Уведомление у часов на «Vreau» по месту: без имени, места и врача — как `cant_item`. Своё
    начало `id`: по нему оболочка делает метку Windows, с «plink» запись заменила бы «Nu pot veni»."""
    if not _want["seq"] or not allowed():
        return None
    from .waitlist import PLACES_OPEN
    return {"id": f"loc:{_want['seq']}", "title": WANT_TITLE, "body": WANT_TEXT, "open": PLACES_OPEN}


def preview_url() -> str:
    return f"https://{DEFAULT_HOST}/{SAMPLE_CODE}"


def screen() -> dict:
    """Блок «Răspunsul pacientului» экрана SMS: есть ли право, стоит ли галочка, работает ли."""
    s = settings()
    return {"allowed": allowed(), "until": right_until(), "confirm": plan.link_confirm(s),
            "on": link_on(s), "notify": bool(s[plan.LINK_KEY]["notify"]), "notify_on": notify_on(s),
            "event": plan.LINK_EVENT, "variant": plan.DETALIAT,
            "parts": plan.LINK_PARTS,
            "last": {"at": _last["at"].strftime("%Y-%m-%dT%H:%M:%SZ") if _last["at"] else None,
                     "outcome": _last["outcome"], "error": _last["error"]}}
