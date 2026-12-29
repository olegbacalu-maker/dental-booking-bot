"""Телефоны сотрудников: подключение со сверкой шести цифр, список, отключение и потеря права; чей это телефон — `booker`."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import logging
import re
import secrets
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .. import db
from .. import engine as eng
from . import app_key, app_loop, app_people, auth, clinic_log
from . import app_wire as wire
from . import license as lic
from .labels import dmy

log = logging.getLogger("app_phones")

NAME = "phones"                 # имя крючка; посылок у него нет, поэтому в виды забора он не попадает
PACE = 2.0                      # секунд между запросами, пока окно подключения открыто
LEASE = 90.0                    # окно не спрашивало столько — закрыто; свёрнутому браузер даёт таймер раз в минуту
TTL = 600.0                     # срок кода, как на сервере
KEEP = timedelta(days=30)       # убранный телефон виден в списке столько
TIDY_EVERY = timedelta(hours=1)
META_REZ = "app_rez"            # последнее, что сервер сказал о бронях клиники
NONCE = 16
LABEL_MAX = 40

COMMIT, DIGITS = b"DentPilot legare v1", b"DentPilot cod v1"
CODE_RE = re.compile(r"[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{8}")
PID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")

# окно: код показан, телефон прислал ключ, цифры на экране, отказ, срок вышел
CODE, SENT, COMPARE, REFUSED, EXPIRED = "code", "sent", "compare", "refused", "expired"
LIVE = (CODE, SENT, COMPARE)

LINKED, OUT, NO, GONE = "phone_linked", "phone_out", "phone_refused", "phone_gone"
LIMIT, STAFF, PREA_MULTE = "phone_limit", "phone_staff", "phone_prea_multe"
KEY_FAIL = "app_key_fail"
TEL_URL = "https://zi.dentpilot.md"     # QR боевого сервера ведёт только сюда: чужой адрес получил бы карточки клиники
OFFLINE = lic.REQUEST_OFFLINE
SRV_ON, SRV_OVER, SRV_OFF, SRV_REFUSED = "on", "over", "off", "refused"
VECHI, PROGRAM = "vechi", "program"      # чем отключил сервер: месяц не открывали, телефон подключили заново
REFUZ = {"rez_off": STAFF, "rez_limit": LIMIT, "prea_multi": LIMIT, "prea_multe_telefoane": PREA_MULTE}


# ---------- обязательство и шесть цифр ----------


def _hash(tag: bytes, lid: str, *parts: bytes) -> bytes:
    """SHA-256 частей с длиной впереди: границы между ними не сдвинуть."""
    return hashlib.sha256(b"".join(len(x).to_bytes(2) + x for x in (tag, lid.encode("ascii"), *parts))).digest()


def commitment(lid: str, clinic_pk: str, phone_pk: str, nt: bytes) -> str:
    """Обязательство телефона на своё число: пришло раньше нашего, и подобрать под него ключ уже нельзя."""
    return app_key.b64(_hash(COMMIT, lid, app_key.unb64(clinic_pk, 65), app_key.unb64(phone_pk, 65), nt))


def digits(lid: str, clinic_pk: str, phone_pk: str, nc: bytes, nt: bytes) -> str:
    """Шесть цифр, которые человек сравнивает на двух экранах."""
    h = _hash(DIGITS, lid, app_key.unb64(clinic_pk, 65), app_key.unb64(phone_pk, 65), nc, nt)
    return f"{int.from_bytes(h[:4]) % 1_000_000:06d}"


# ---------- провод ----------


def _new(base: str, token: str, kid: str, role: str, om: str, **net):
    return wire.call(base, "link/new", token, {"kid": kid, "role": role, "om": om}, **net)


def _look(base: str, token: str, lid: str, **net):
    return wire.call(base, f"link/{lid}", token, None, **net)


def _step(base: str, token: str, lid: str, nc: str, **net):
    return wire.call(base, "link/step", token, {"lid": lid, "nc": nc}, **net)


def _end(base: str, token: str, lid: str, yes: bool, **net):
    return wire.call(base, "link/end", token, {"lid": lid, "yes": yes is True}, **net)


def _off(base: str, token: str, id: str, **net):
    return wire.call(base, "phone/off", token, {"id": id}, **net)


# ---------- подключение ----------


# repr=False: внутри числа, ключи и код подключения
@dataclass(repr=False)
class _Pair:
    """Одно открытое окно. Живёт только в памяти: перезапуск программы подключение отменяет."""
    id: str
    uid: str
    om: str
    role: str
    name: str
    lid: str
    code: str
    qr: str
    ios: bool
    clinic_pk: str
    kid: str
    ends: float
    asked_at: float
    state: str = CODE
    pk: str = ""
    com: str = ""
    label: str = ""
    nc: bytes = b""
    nc_sent: bool = False
    nt: str = ""
    cod: str = ""
    net: bool = True
    yes: bool = False           # «Da» ушло на сервер, ответа могли не дождаться


_pair: _Pair | None = None
_ended: list[tuple[str, float]] = []        # попытки, о конце которых сервер ещё не знает: (lid, до какого мига)
_rez: dict = {"on": False, "roles": [], "max": 0}
_run: dict = {"active": 0, "listed": None, "tidy": None}
_desk = asyncio.Lock()          # всегда после замка `app_loop`, не наоборот


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _person(uid: str) -> dict | None:
    """Учётка, которой сейчас можно телефон."""
    return next((u for u in auth.phone_people() or () if u["id"] == uid), None)


def _qr(url: str) -> str:
    """QR картинкой в самом ответе: адрес с кодом не попадает ни в журнал запросов, ни в кэш браузера."""
    import qrcode
    buf = io.BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _acasa(base: str) -> tuple[str, str]:
    """Адрес, на который обязан вести QR; у стенда сервер и страница телефона — один адрес."""
    home = urllib.parse.urlsplit(TEL_URL if base == wire.base_of(lic.SERVER_URL) else base)
    return home.scheme, home.netloc


def _opened(got: dict, link: app_loop.Link, who: dict, om: str) -> _Pair | None:
    """Ответ `link/new` окном; None — ответ не той формы или ведёт на чужой адрес."""
    lid, code, url = got.get("lid"), got.get("code"), got.get("url")
    if not (isinstance(lid, str) and PID_RE.fullmatch(lid) and isinstance(code, str) and CODE_RE.fullmatch(code)
            and isinstance(url, str) and len(url) <= 300):
        return None
    to = urllib.parse.urlsplit(url)
    if (to.scheme, to.netloc) != _acasa(link.base) or to.fragment != code:
        return None
    until, left = wire.when(got.get("until")), TTL
    if until is not None and 0 < (until - _now()).total_seconds() < TTL:
        left = (until - _now()).total_seconds()     # часы компьютера могут врать: иначе срок считаем сами
    t = time.monotonic()
    return _Pair(id=secrets.token_urlsafe(12), uid=who["id"], om=om, role=who["role"], name=who["name"], lid=lid, code=code,
                 qr=_qr(url), ios=got.get("ios") is True, clinic_pk=link.key.pk, kid=link.key.kid, ends=t + left, asked_at=t)


def _drop(p: _Pair, state: str, why: str) -> None:
    """Сжечь попытку: код больше не годится, сервер узнает в ближайший проход."""
    global _pair
    p.state, p.code, p.qr, p.cod, p.nc, p.nt = state, "", "", "", b"", ""
    _ended.append((p.lid, p.ends))
    if state == REFUSED and why:
        log.warning("phones: link stopped: %s", why)
    if _pair is p and not why:
        _pair = None


async def start(uid: str) -> str:
    """Открыть окно подключения для учётки: код отказа или пусто."""
    global _pair
    who = _person(uid)
    if who is None:
        return GONE
    if who["role"] not in _rez["roles"]:
        return STAFF if who["role"] != auth.ROLE_DIRECTOR else OFFLINE
    link, code = await app_loop.ready()
    if link is None:
        return code
    async with _desk:
        if _pair is not None and _pair.state in LIVE:
            _drop(_pair, REFUSED, "again")
        _pair = None
        om = await app_people.om_al(uid)
        outcome, got = await link.call(_new, link.key.kid, who["role"], om)
        if outcome == wire.DENIED:
            return REFUZ.get(got["code"], OFFLINE)
        p = _opened(got, link, who, om) if outcome == wire.OK else None
        if p is None:
            return OFFLINE
        _pair = p
    app_loop.wake()
    return ""


def _fits(link: app_loop.Link, pk) -> bool:
    """Ключ телефона — точка кривой, на которую можно запечатать ответ, и не наш собственный ключ."""
    if not isinstance(pk, str) or pk == link.key.pk:
        return False
    try:
        app_key.seal_ore(link.key, link.clinic, 0, {}, phone="p", phone_pk=pk)
        return True
    except app_key.SealError:
        return False


def _bytes(raw, n: int) -> bytes:
    try:
        out = app_key.unb64(raw, n)
    except app_key.SealError:
        return b""
    return out if len(out) == n else b""


def _label(raw) -> str:
    """Подпись телефона приходит с сервера и стоит рядом с шестью цифрами: чужие шесть цифр в ней спутали бы сверку."""
    s = wire._line(raw, LABEL_MAX)
    return s if s and sum(c.isnumeric() for c in s) < 6 else "Telefon"


def _read(p: _Pair, got: dict, link: app_loop.Link) -> str:
    """Что прислал телефон → чем нарушен порядок, или пусто. Порядок держится здесь: серверу и экрану он не доверен."""
    pk, com, nt = got.get("pk"), got.get("com"), got.get("nt")
    if got.get("step") == SRV_REFUSED:
        return "phone"
    if p.state == CODE:
        if not (pk or com or nt):
            return ""
        if nt:
            return "order"              # число раскрыто раньше, чем мы прислали своё
        if not _fits(link, pk) or not _bytes(com, 32):
            return "shape"
        p.pk, p.com, p.label = pk, com, _label(got.get("label"))
        p.state = SENT
        return ""
    if (pk, com) != (p.pk, p.com):
        return "changed"
    if p.state == COMPARE:
        return "" if nt == p.nt else "changed"
    if nt:
        raw = _bytes(nt, NONCE)
        if not raw or not p.nc or not hmac.compare_digest(commitment(p.lid, p.clinic_pk, p.pk, raw), p.com):
            return "commit"
        p.nt, p.cod, p.state = nt, digits(p.lid, p.clinic_pk, p.pk, p.nc, raw), COMPARE
    return ""


async def _advance(link: app_loop.Link) -> None:
    """Один шаг открытого окна."""
    p, t = _pair, time.monotonic()
    if p is None or p.state not in LIVE:
        return
    if t - p.asked_at > LEASE:
        _drop(p, REFUSED, "")
        return
    if t >= p.ends:
        _drop(p, EXPIRED, "time")
        return
    if link.key.kid != p.kid:
        _drop(p, REFUSED, "key")
        return
    outcome, got = await link.call(_look, p.lid)
    if p is not _pair or p.state not in LIVE:
        return
    p.net = outcome in (wire.OK, wire.DENIED)
    if outcome == wire.DENIED:
        _drop(p, EXPIRED, "gone")
    if outcome != wire.OK:
        return
    if why := _read(p, got, link):
        _drop(p, REFUSED, why)
        return
    if p.state == SENT and not p.nc_sent:
        # своё число — одно на попытку и только после обязательства: второе дало бы подбирать цифры
        p.nc = p.nc or secrets.token_bytes(NONCE)
        outcome, _ = await link.call(_step, p.lid, app_key.b64(p.nc))
        p.nc_sent = outcome == wire.OK
        if outcome == wire.DENIED and p is _pair and p.state in LIVE:
            _drop(p, REFUSED, "step")


async def _ends(link: app_loop.Link) -> None:
    """Сказать серверу «нет» о сожжённых попытках; срок вышел — он стёр их сам."""
    for lid, ends in list(_ended):
        outcome = wire.OK if time.monotonic() >= ends else (await link.call(_end, lid, False))[0]
        if outcome in (wire.OK, wire.DENIED):
            _ended.remove((lid, ends))


async def finish(id: str, yes: bool, by: str) -> str:
    """«Da, sunt aceleași» или «Refuză» директора. Другой двери, где телефон попадает в таблицу, нет."""
    global _pair
    p = _pair
    if p is None or p.id != id or p.state not in LIVE:
        return GONE
    if not yes:
        _drop(p, REFUSED, "")
        app_loop.wake()
        return NO
    link, code = await app_loop.ready()
    if link is None:
        return code
    async with _desk:
        if p is not _pair or p.state != COMPARE or time.monotonic() >= p.ends:
            return GONE
        who = _person(p.uid)
        if link.key.kid != p.kid or who is None or who["role"] != p.role:
            _drop(p, REFUSED, "person")
            return GONE
        p.yes = True
        outcome, got = await link.call(_end, p.lid, True)
        if outcome not in (wire.OK, wire.DENIED):
            return OFFLINE              # окно остаётся: «Da» можно нажать ещё раз
        if p is not _pair:
            return GONE
        pid = got.get("phone")
        if outcome == wire.DENIED or not (isinstance(pid, str) and PID_RE.fullmatch(pid)):
            _drop(p, REFUSED, "end")
            return code if (code := REFUZ.get(got.get("code"))) in (LIMIT, PREA_MULTE) else GONE
        # сперва человек: телефон без него ближайшая уборка сочла бы ничьим
        await db.app_people_add(p.om, p.uid)
        if not await db.app_phone_add(pid, uid=p.uid, role=p.role, name=p.name, pk=p.pk, kid=p.kid, label=p.label, by=by, om=p.om):
            _drop(p, REFUSED, "end")
            return GONE
        _pair = None
        await _count()
    await db.log_clinic_event(clinic_log.ACCESS, f"Telefon legat: {p.label} — {p.name}", actor=by)
    app_loop.wake()
    return LINKED


def window() -> dict | None:
    """Открытое окно для экрана; сам вопрос и держит его открытым."""
    p = _pair
    if p is None:
        return None
    p.asked_at = time.monotonic()
    left = p.ends - p.asked_at
    state = EXPIRED if p.state in LIVE and left <= 0 else CODE if p.state == SENT else p.state
    return {"id": p.id, "state": state, "code": p.code, "qr": p.qr, "left": max(0, int(left)), "ios": p.ios,
            "cod": p.cod if state == COMPARE else "", "label": p.label, "name": p.name, "role": p.role,
            "role_label": auth.ROLE_LABEL.get(p.role, p.role),
            "offline": not p.net or not app_loop.status()["works"]}


def _pace() -> float | None:
    p, t = _pair, time.monotonic()
    # срок и брошенное окно закрывает проход, а без связи он сюда не доходит
    return PACE if p is not None and p.state in LIVE and t < p.ends and t - p.asked_at <= LEASE else None


# ---------- телефоны на сервере и у нас ----------


async def _count() -> None:
    _run["active"] = sum(r["off_at"] is None for r in await db.app_phone_rows())


async def _shut(r: dict, by: str, *, chei: bool = True, sent: bool = False) -> bool:
    """Отключить телефон: сперва файл ключей (`chei` — и смена ключей человека), потом база. False — уже отключён или файл занят."""
    # файл мог успеть, а база нет: второй смены ключей это не стоит
    if not await app_people.oprit(r["om"], r["id"]) and not await app_people.revoke(
            r["om"], r["id"], await app_people.chei_lui(r["om"]) if chei else []):
        return False
    if not await db.app_phone_off(r["id"], sent=sent):
        return False
    await db.log_clinic_event(clinic_log.ACCESS, f"Telefon oprit: {r['label']} — {r['name']}", actor=by)
    return True


async def _person_shut(om: str, rows: list[dict], by: str) -> bool:
    """Отключить человека со всеми телефонами `rows`; False — файл занят, и ничего не сделано."""
    if not await app_people.oprit(om, "") and not await app_people.revoke(om, "", await app_people.chei_lui(om)):
        return False
    # строка человека — последней: оборвалось раньше — уборка застанет его живым и доведёт
    for r in rows:
        if r["om"] == om and r["off_at"] is None:
            await _shut(r, by)
    await db.app_people_off(om)
    return True


def _relinked(r: dict, rows: list[dict]) -> bool:
    """Телефон подключили заново тому же человеку: последним после него подключён его же телефон."""
    later = [x for x in rows if x["linked_at"] > r["linked_at"] and x["kid"] == r["kid"]]
    return bool(later) and max(later, key=lambda x: x["linked_at"])["om"] == r["om"]


async def _sync(link: app_loop.Link) -> None:
    """Свести список сервера со своей таблицей: он может телефон только отнять."""
    said_off = {p["id"]: p.get("why", "") for p in link.body.get("phones", ()) if p["state"] == SRV_OFF}
    listed = {p["id"]: p["state"] for p in link.body.get("phones", ())}
    rows = await db.app_phone_rows()
    for r in rows:
        if r["off_at"] is not None or r["kid"] != link.key.kid:
            continue
        said = listed.get(r["id"])
        if said == SRV_OFF:
            why = said_off[r["id"]]
            await _shut(r, "telefon", chei=not (why == VECHI or why == PROGRAM and _relinked(r, rows)), sent=True)
        elif said in (SRV_ON, SRV_OVER):
            if r["ok_at"] is None:
                await db.app_phone_ok(r["id"])
        elif said is None and r["ok_at"] is None and _now() - r["linked_at"] > timedelta(seconds=2 * TTL):
            # на самом телефоне цифры так и не подтвердили, и связки у него не было
            await _shut(r, "telefon", chei=False)
    rows = {r["id"]: r for r in await db.app_phone_rows()}
    drop = [i for i, r in rows.items() if r["off_at"] is not None
            and (not r["off_sent"] or listed.get(i, SRV_OFF) != SRV_OFF)]
    # телефон, которого у нас нет: ответ на «Da» потерялся или строку подложили; пока «Da» могут повторить — ждём
    if not _asteapta():
        drop += [i for i, said in listed.items() if i not in rows and said != SRV_OFF]
    for id in drop:
        outcome, got = await link.call(_off, id)
        if outcome == wire.OK or got.get("code") == "gone":
            await db.app_phone_told(id)
        elif outcome != wire.DENIED:
            break
    _run["listed"] = listed
    await _count()


def _asteapta() -> bool:
    """«Da» ушло, а ответа не было: телефон на сервере уже есть, в таблице — ещё нет."""
    return _pair is not None and _pair.yes and _pair.state in LIVE


async def sweep() -> None:
    """Свести телефоны с учётками и файлом ключей: ушёл человек — отключить, меньше стало прав — сменить ключи."""
    async with _desk:
        await _sweep(db._actor_now())


async def _sweep(by: str) -> None:
    people, rows = await app_people.vii(), await db.app_phone_rows()
    live = [r for r in rows if r["off_at"] is None]
    if await app_people.oprire_inceputa():
        await _all_shut(people, live, by)
        return
    if await app_people.pierdute(people):
        # вместе с файлом пропал список отключённых: кто из этих телефонов жив, уже не узнать. Телефоны прежнего ключа
        # клиники не трогаем: копии у них нет и так, а половина PIN на сервере ещё открывает им неотправленное
        key = (await asyncio.to_thread(app_key.read))[1]
        for r in live:
            if key is not None and r["kid"] == key.kid:
                await _shut(r, by, chei=False)
        for om in people:
            await db.app_people_keys(om, [])
        await _count()
        return
    who = app_people.oameni()
    if who is None:
        return
    for om, p in people.items():
        if p["uid"] not in who or await app_people.oprit(om, ""):
            await _person_shut(om, live, by)
            continue
        mine = [r for r in live if r["om"] == om]
        for r in mine:
            if await app_people.oprit("", r["id"]):
                await _shut(r, by)
        if mine:
            await app_people.drepturi(p, who[p["uid"]][1])
    for r in live:
        if r["om"] not in people:
            await _shut(r, by)
    p = _pair
    if p is not None and p.state in LIVE and (p.uid not in who or who[p.uid][0]["role"] != p.role):
        _drop(p, REFUSED, "person")
    await _count()


async def _all_shut(people: dict[str, dict], live: list[dict], by: str) -> bool:
    """Отключить всех и сменить корень ключей; не вышло — доведёт ближайший проход."""
    for om in people:
        if not await _person_shut(om, live, by):
            return False
    for r in live:
        if r["om"] not in people:
            await _shut(r, by)
    await _count()
    if not await app_people.oprire_gata():
        return False
    await db.log_clinic_event(clinic_log.ACCESS, "Toate telefoanele au fost oprite", actor=by)
    return True


async def swept() -> None:
    """`sweep` после правки учёток: сервер узнаёт сразу, если есть связь."""
    try:
        await sweep()
    except Exception as e:  # noqa: BLE001 — учётка уже записана, а телефоны уберёт ближайший проход
        log.warning("phones: sweep failed: %s", type(e).__name__)
    app_loop.wake()


async def remove(id: str, by: str, lost: bool = False) -> str:
    """«Scoate telefonul»; `lost` — «Pierdut sau furat»: ключи сменятся и у телефона, который уже отключён без смены."""
    async with _desk:
        r = await db.app_phone_get(id)
        if r is None or r["off_at"] is not None and not lost:
            return GONE
        if r["off_at"] is not None:
            if not await app_people.revoke(r["om"], id, await app_people.chei_lui(r["om"])):
                return KEY_FAIL
            await db.log_clinic_event(clinic_log.ACCESS, "Cheile copiei au fost schimbate", actor=by)
        elif not await _shut(r, by):
            return KEY_FAIL
        await _count()
    app_loop.wake()
    return OUT


async def person_off(om: str, by: str) -> str:
    """«Oprește accesul»: человек со всеми телефонами."""
    async with _desk:
        if om not in await app_people.vii():
            return GONE
        if _pair is not None and _pair.om == om and _pair.state in LIVE:
            _drop(_pair, REFUSED, "person")
        if not await _person_shut(om, await db.app_phone_rows(), by):
            return KEY_FAIL
        await _count()
    app_loop.wake()
    return OUT


async def all_off(by: str) -> str:
    """«Oprește toate telefoanele»: каждый человек и новый корень ключей."""
    async with _desk:
        if _pair is not None and _pair.state in LIVE:
            _drop(_pair, REFUSED, "person")
        await app_people.oprire_incepe()
        done = await _all_shut(await app_people.vii(), [r for r in await db.app_phone_rows() if r["off_at"] is None], by)
    app_loop.wake()
    return OUT if done else KEY_FAIL


async def _work(link: app_loop.Link) -> None:
    async with _desk:
        await _ends(link)
        await _advance(link)
        await _sync(link)
        await app_people.fise(link.body.get("copie"))
        # полный список гасит всё, чего в нём нет: ещё не записанный телефон погас бы первым
        if not _asteapta():
            await app_people.trimite(link, await db.app_phone_rows())


async def _seen(body: dict) -> None:
    now = dict(body["rez"])
    if now != _rez:
        _rez.update(now)
        await db.set_meta(META_REZ, json.dumps(now))


async def _tidy() -> None:
    now = _now()
    await sweep()
    if _run["tidy"] is None or now - _run["tidy"] >= TIDY_EVERY:
        _run["tidy"] = now
        await db.app_phones_prune(now - KEEP)
        await db.app_people_prune()


def attach() -> None:
    app_loop.attach(NAME, app_loop.Hook(work=_work, seen=_seen, pace=_pace, tidy=_tidy))


async def startup() -> None:
    app_people.reset()
    try:
        was = json.loads(await db.get_meta(META_REZ) or "")
    except ValueError:
        was = None
    if isinstance(was, dict):
        roles = was.get("roles")
        _rez.update(on=was.get("on") is True, roles=[r for r in roles if isinstance(r, str)] if isinstance(roles, list) else [],
                    max=was["max"] if type(was.get("max")) is int else 0)
    try:
        await _count()
    except db._SQ.Error as e:       # без телефонов журнал работает, без старта — нет
        log.warning("phones: table not read: %s", type(e).__name__)


# ---------- кому можно бронировать ----------


@dataclass(frozen=True)
class Booker:
    """Телефон посылки: `code` — пусто (можно), `no_right` или `later` (учётки сейчас не читаются — не отвечать)."""
    id: str
    pk: str
    uid: str
    name: str
    role: str
    code: str


async def booker(id: str, kid: str) -> Booker | None:
    """Чей это телефон и можно ли ему бронировать сейчас; None — такого под ключом клиники `kid` не подключали."""
    r = await db.app_phone_get(id)
    if r is None or r["kid"] != kid:
        return None
    people = auth.phone_people()
    who = next((u for u in people or () if u["id"] == r["uid"]), None)
    # врачу часы не едут: снимок показывает занятое у всех врачей
    may = who is not None and who["role"] != auth.ROLE_MEDIC
    code = "no_right" if r["off_at"] is not None else "later" if people is None else "" if may else "no_right"
    return Booker(r["id"], r["pk"], r["uid"], who["name"] if who else r["name"], who["role"] if who else r["role"], code)


async def used(id: str) -> None:
    """С телефона поставлена бронь."""
    await db.app_phone_used(id)


async def snap(id: str) -> dict:
    """Последний снимок часов, который сервер принял для телефона: {seq, fp}."""
    return await db.app_phone_snap(id)


async def snapped(id: str, seq: int, fp: str) -> None:
    await db.app_phone_snapped(id, seq, fp)


# ---------- экрану ----------


def shown() -> bool:
    """Есть ли раздел: сервер открыл брони или остались телефоны, которые надо дать убрать."""
    return _rez["on"] or _run["active"] > 0


def active() -> int:
    return _run["active"]


def limit() -> int:
    return _rez["max"]


def _state(r: dict, role: str, kid: str) -> str:
    if r["off_at"] is not None:
        return "off" if r["off_sent"] else "off_wait"
    listed = _run["listed"]
    if (kid and r["kid"] != kid) or (listed is not None and r["ok_at"] is not None and r["id"] not in listed):
        return "relink"
    if _rez["on"] and role not in _rez["roles"]:
        return "staff"
    return "over" if (listed or {}).get(r["id"]) == SRV_OVER else "on"


def _day(at: datetime | None) -> str:
    return dmy(at.astimezone(eng.TZ).date().isoformat()) if at else ""


async def data() -> dict:
    """Модель экрана: телефоны, кому их можно подключить, что разрешает тариф."""
    try:
        _, key = await asyncio.to_thread(app_key.read)
    except OSError:
        key = None
    st, people = app_loop.status(), auth.phone_people() or ()
    roles = {u["id"]: u["role"] for u in people}        # в строке телефона — роль дня подключения
    return {"on": _rez["on"], "max": _rez["max"], "elsewhere": st["elsewhere"],
            "staff": auth.ROLE_RECEPTIE in _rez["roles"],
            "people": [{"id": u["id"], "name": u["name"], "role": u["role"], "role_label": auth.ROLE_LABEL.get(u["role"], u["role"]),
                        "open": u["role"] in _rez["roles"]} for u in people],
            "phones": [{"id": r["id"], "om": r["om"], "label": r["label"], "name": r["name"], "role": (role := roles.get(r["uid"], r["role"])),
                        "state": _state(r, role, key.kid if key else ""), "linked": _day(r["linked_at"]),
                        "used": _day(r["used_at"]), "off": _day(r["off_at"])} for r in await db.app_phone_rows()]}
