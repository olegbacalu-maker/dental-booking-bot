"""Пределы частоты до базы: чужому — по адресу, узнанному телефону, программе и попытке подключения — по себе; только память процесса."""
# узнанного предел адреса не касается: чужой за тем же роутером иначе закрыл бы вход всей клинике
from __future__ import annotations

import hashlib
import ipaddress
import time

from . import db, trial

KEYS_MAX = 20_000               # имён в списке: сверх — уходят самые старые
MINUTE = 60

STRAIN, STRAIN_NET = 60, 300    # чужих запросов к дверям телефона в минуту: с адреса и с соседних адресов IPv6 вместе
LID, LID_NET, LID_FOR = 600, 3000, 600      # вопросов о чужой или сгоревшей попытке: с адреса, с соседних вместе и за сколько секунд
LINK_NET = 60                   # кодов подключения в минуту с соседних адресов IPv6 вместе
LINK_ALL = 300                  # незнакомых кодов и, отдельно, незнакомых попыток в минуту со всех адресов вместе
LINK_ONE = 120                  # запросов одной начатой попытки в минуту: телефон спрашивает раз в полторы секунды
PHONE, HALF = 120, 20           # запросов одного телефона в минуту: все двери и двери половины PIN
TOKEN = 30                      # запросов программы с неизвестным токеном в минуту с адреса
KNOWN_FOR = 7 * 86400           # сколько помнится узнанный: ночь и выходные телефон молчит


class Lista(dict):
    """{имя: [часы запросов]}; `swept` — когда из неё вымели забытых."""
    swept = 0.0


_strain, _net, _lid, _lid_net, _cod_net, _all, _link, _phone, _half, _token = (Lista() for _ in range(10))
_stiuti = Lista()               # отпечатки узнанных: сами куки и токены в памяти не лежат


def _loc(hits: dict, window: int, now: float) -> None:
    """Место новому имени: забытые уходят раз в минуту, самые старые — когда имён слишком много."""
    if now - getattr(hits, "swept", 0) >= MINUTE:
        if isinstance(hits, Lista):
            hits.swept = now
        for k in [k for k, v in list(hits.items()) if not v or now - v[-1] >= window]:
            hits.pop(k, None)
    if len(hits) >= KEYS_MAX:
        for k in list(hits)[:KEYS_MAX // 10]:
            hits.pop(k, None)


def left(hits: dict, key: str, most: int, window: int) -> int:
    """0 — можно; иначе — через сколько секунд повторить. Не считает."""
    now = time.time()
    fresh = [t for t in hits.get(key, ()) if now - t < window]
    return int(window - (now - fresh[-most])) + 1 if len(fresh) >= most else 0


def note(hits: dict, key: str, window: int) -> None:
    now = time.time()
    if key not in hits:
        _loc(hits, window, now)
    hits[key] = [*(t for t in hits.get(key, ()) if now - t < window), now]


def wait(hits: dict, key: str, most: int, window: int) -> int:
    """`left`, а когда можно — запрос ещё и посчитан."""
    if got := left(hits, key, most, window):
        return got
    note(hits, key, window)
    return 0


# ---------- узнанные ----------


def nume(kind: str, *parts: str) -> str:
    """Отпечаток узнанного: вид и то, чем он назвался."""
    return hashlib.sha256("\n".join((kind, *parts)).encode("utf-8", "surrogatepass")).hexdigest()


def stiut(who: str) -> bool:
    return left(_stiuti, who, 1, KNOWN_FOR) > 0


def tine(who: str, secs: float = KNOWN_FOR) -> None:
    if who not in _stiuti:
        _loc(_stiuti, KNOWN_FOR, time.time())
    _stiuti[who] = [time.time() - KNOWN_FOR + secs]


def uita(who: str) -> None:
    _stiuti.pop(who, None)


# ---------- двери телефона ----------


def _retea(ip: str) -> str:
    """Соседние адреса IPv6 вместе (/48); у IPv4 их нет — ''."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ""
    return str(ipaddress.ip_network(f"{addr}/48", strict=False)) if addr.version == 6 and not addr.scope_id else ""


def _left_net(hits: dict, ip: str, most: int, window: int) -> int:
    return left(hits, net, most, window) if (net := _retea(ip)) else 0


def _note_net(hits: dict, ip: str, window: int) -> None:
    if net := _retea(ip):
        note(hits, net, window)


def strain(ip: str) -> int:
    """Сколько секунд ждать чужому с этого адреса; 0 — можно спрашивать базу."""
    return left(_strain, trial.bucket(ip), STRAIN, MINUTE) or _left_net(_net, ip, STRAIN_NET, MINUTE)


def gresit(ip: str) -> None:
    """Запрос оказался чужим."""
    note(_strain, trial.bucket(ip), MINUTE)
    _note_net(_net, ip, MINUTE)


def telefon(pid: str, half: bool) -> int:
    """Частота узнанного телефона; отказ до двери — попытка PIN не потрачена."""
    return half and wait(_half, pid, HALF, MINUTE) or wait(_phone, pid, PHONE, MINUTE)


# ---------- подключение ----------


def legatura(ip: str, who: str) -> int:
    """Сколько ждать двери попытки: начатой — по ней самой, прочим — по адресу и по всем чужим вместе."""
    if stiut(who):
        return wait(_link, who, LINK_ONE, MINUTE)
    return left(_lid, trial.bucket(ip), LID, LID_FOR) or _left_net(_lid_net, ip, LID_NET, LID_FOR) or left(_all, "lid", LINK_ALL, MINUTE)


def legatura_straina(ip: str) -> None:
    note(_lid, trial.bucket(ip), LID_FOR)
    _note_net(_lid_net, ip, LID_FOR)
    note(_all, "lid", MINUTE)


def cod(ip: str, who: str) -> int:
    """Сколько ждать набравшему код: по своей сети, а с незнакомым кодом — и по всем таким вместе; запрос посчитан."""
    if got := _left_net(_cod_net, ip, LINK_NET, MINUTE):
        return got
    # до общего предела: его отказ выдаёт, что код незнаком, и даром быть не должен
    _note_net(_cod_net, ip, MINUTE)
    # выданный код общего предела не знает: иначе один компьютер закрыл бы подключение всем клиникам
    return 0 if stiut(who) else wait(_all, "cod", LINK_ALL, MINUTE)


# ---------- программа ----------


def program(token: str, ip: str) -> tuple[int, dict] | None:
    """Отказ незнакомой программе простым чтением; None — токен есть, дверь проверит его ещё раз под замком."""
    who, at = nume("program", token), trial.bucket(ip)
    if not stiut(who) and left(_token, at, TOKEN, MINUTE):
        # не 401 и без `code`: по 401 программа считает лицензию непринятой, по чужому `code` молчит час, а это «повторю позже»
        return 429, {"ok": False}
    with db.connect() as con:
        good = con.execute("SELECT 1 FROM clinics WHERE renew_token=? AND renew_token<>''", (token,)).fetchone() is not None
    if good:
        tine(who)
        return None
    uita(who)
    note(_token, at, MINUTE)
    return 401, {"ok": False, "code": "token_unknown"}
