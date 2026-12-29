"""Ключи копии для телефонов сотрудников: корень, ключи по правам, поколения, счётчик и отключённые — в `app-copy.json`, не в базе."""
from __future__ import annotations

import copy
import json
import pathlib
import secrets
import threading
import time

from .. import dpapi
from .. import engine as eng
from . import app_key
from . import license as lic
from .app_key import ABSENT, DAMAGED, READY, UNREADABLE, KeyProblem

NAME = "app-copy.json"
FISE, CONT, BANI, CERERI, ZI = "fise", "cont", "bani", "cereri", "zi:"
V = 1                               # версия формы карточки
BLOCK = 1000                        # номера берутся порцией: запись файла на каждую карточку была бы медленной
GEN_FAR = 4_000_000_000             # секунды 2096 года; честный сервер больше не назовёт, а принятое закрыло бы копию навсегда
STALE, FALS = "stale_g", "gen_fals"
STERS_DAYS = 30

_FRESH: dict = {"on": False, "gen": 0, "g0": 0, "g": {}, "n": 0, "oprit": {"tel": [], "om": []}, "nedus": [],
                "sters": {}, "porunca": 0, "again": False}

_lock = threading.RLock()
_st: dict | None = None             # файл, каким его прочли или записали последним
_root = b""
_kid = ""                           # ключ клиники, под которым программа работает сейчас
_last = 0                           # последний выданный номер
_gen_srv: int | None = None         # `gen` из последнего забора; None — после запуска забора ещё не было
_nou = ""                           # ключ клиники, рождённый в этом запуске: под ним ещё ни забора, ни запечатанного
_keys: dict[tuple, app_key.CardKey] = {}


def _ms() -> int:
    return time.time_ns() // 1_000_000


def _path() -> pathlib.Path | None:
    d = lic.folder()
    return None if d is None else d / NAME


def _clinic() -> str:
    s = lic.current()
    if s is None or s.claim is None:
        raise KeyProblem("clinic")
    return s.claim.clinic_id


# ---------- файл ----------


def _good(d: dict) -> bool:
    """Форма файла: кривое поле — «испорчен», иначе поколение или список отключённых пропали бы молча."""
    def num(x) -> bool:
        return type(x) is int and 0 <= x <= app_key.SEQ_MAX

    oprit = d.get("oprit")
    return (all(num(d.get(k)) for k in ("gen", "g0", "n", "porunca")) and all(isinstance(d.get(k), bool) for k in ("on", "again"))
            and isinstance(d.get("kid"), str) and isinstance(d.get("g"), dict) and all(num(x) for x in d["g"].values())
            and isinstance(oprit, dict) and all(isinstance(oprit.get(k), list) for k in ("tel", "om"))
            and isinstance(d.get("nedus"), list) and all(isinstance(x, dict) and num(x.get("i"))
                                                              and isinstance(x.get("chei", []), list) for x in d["nedus"])
            and isinstance(d.get("sters"), dict) and all(num(x) for x in d["sters"].values()))


def _read() -> tuple[str, dict | None, bytes]:
    """Состояние, поля и корень. Занятый файл — OSError наружу: по «нет файла» родился бы новый корень, а копия и телефоны умерли бы."""
    p = _path()
    if p is None:
        return ABSENT, None, b""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ABSENT, None, b""
    except (ValueError, RecursionError):
        return DAMAGED, None, b""
    if not isinstance(d, dict) or not _good(d):
        return DAMAGED, None, b""
    stored = d.get("r")
    # значение без метки dpapi прочлось бы как открытое
    if not isinstance(stored, str) or not stored.startswith(dpapi.PREFIX):
        return DAMAGED, d, b""
    secret = dpapi.unprotect(stored)
    if secret is None:
        return UNREADABLE, d, b""
    try:
        root = app_key.unb64(secret, 32)
    except app_key.SealError:
        return DAMAGED, d, b""
    return (READY, d, root) if len(root) == 32 else (DAMAGED, d, b"")


def _load() -> str:
    """Состояние файла; прочитанный годный дальше живёт в памяти."""
    global _st, _root, _last
    if _st is not None:
        return READY
    state, d, root = _read()
    if state == READY:
        _st, _root, _last = d, root, d["n"]
        _keys.clear()
    return state


def _need() -> dict:
    state = _load()
    if _st is None:
        raise KeyProblem(state)
    if _kid and _st["kid"] != _kid:
        raise KeyProblem("kid")     # новый корень не записался: прежним под новым ключом клиники не шифруем
    return _st


def _save(**new) -> dict:
    """Записать и только потом поверить: оборвалось раньше — в памяти прежнее, как и на диске."""
    global _st
    p = _path()
    if p is None:
        raise KeyProblem("folder")
    d = {**copy.deepcopy(_need()), **new}
    app_key.save(p, d)
    _st = d
    return d


def _new_root(kid: str, old: dict | None, tot: bool) -> None:
    """Новый корень: все ключи и номера карточек другие. Счётчик, поколения и списки прежнего файла не теряются."""
    global _st, _root, _last
    p = _path()
    if p is None:
        raise KeyProblem("folder")
    was = {**copy.deepcopy(_FRESH), **{k: v for k, v in copy.deepcopy(old or {}).items() if k in _FRESH}}
    root = secrets.token_bytes(32)
    stored = dpapi.protect(app_key.b64(root))
    if stored is None or dpapi.unprotect(stored) != app_key.b64(root):
        raise KeyProblem("dpapi")
    marks = [_bare(x) for x in was["nedus"]]
    d = {"v": 1, "kid": kid, "r": stored, **was, "g": {}, "g0": _next(max([was["g0"], *was["g"].values()])),
         "gen": _next(was["gen"]), "nedus": [*marks, *([_mark(marks, tot=True)] if tot else [])]}
    app_key.save(p, d)
    _st, _root, _last = d, root, max(_last, d["n"])
    _keys.clear()


def _next(was: int) -> int:
    """Следующее поколение. Потерянный файл держат часы, отставшие часы — `gen` сервера: новое всегда больше виденного телефоном."""
    clock = _ms() // 1000
    n = max(was + 1, clock if clock <= GEN_FAR else 0, (_gen_srv or 0) + 1)
    if n > app_key.SEQ_MAX:
        raise KeyProblem("gen")
    return n


def _mark(nedus: list, **what) -> dict:
    return {"i": max([x["i"] for x in nedus], default=0) + 1, **what}


def _bare(mark: dict) -> dict:
    return {k: v for k, v in mark.items() if k != "scris"}


def creeaza(kid: str) -> None:
    """`app-copy.json` с новым корнем, если для ключа клиники `kid` его нет; файл прежнего ключа отдаёт списки и счётчик."""
    global _kid
    with _lock:
        _kid, state = kid, _load()
        if state == READY and _st["kid"] == kid:
            return
        _new_root(kid, _st if state == READY else _read()[1], state != ABSENT)


def potriveste(kid: str, nou: bool = False) -> str:
    """Ключ клиники сменился (`nou` — родился только что): копия начинается с нового корня, а без копии — ничего. Отдаёт, чем был негоден файл."""
    global _nou
    with _lock:
        if nou:
            _nou = kid
        state = _load()
        if state == ABSENT:
            return ""
        creeaza(kid)
        return "" if state == READY else state


def pornita() -> bool:
    """Признак «копия включена»; занятый файл — OSError, а не «выключена»."""
    with _lock:
        return _load() == READY and _st["on"]


def pune_pornita(da: bool) -> None:
    with _lock:
        if _need()["on"] is not bool(da):
            _save(on=bool(da))


# ---------- кому что ----------


def nume_chei() -> list[str]:
    """Имена всех ключей клиники сейчас."""
    return [FISE, *(ZI + d for d in eng.DOCTORS), CONT, BANI, CERERI]


def drepturi(user: dict) -> list[str]:
    """Права программы → ключи телефона. Врачу — картотека без денег и только свой журнал."""
    from . import auth      # на уровне модуля тянул бы вход в каждую сборку карточки
    if not user or user.get("role") not in auth.PERMS:
        return []
    mine = auth.schedule_scope(user, eng.DOCTORS)
    out = [FISE]
    if mine is None:
        out += [*(ZI + d for d in eng.DOCTORS), CONT]
    elif mine:
        out.append(ZI + mine)
    return out + [name for perm, name in ((auth.PERM_MONEY, BANI), (auth.PERM_CERERI, CERERI)) if auth.can(user, perm)]


# ---------- ключи и карточки ----------


def _g(st: dict, imya: str) -> int:
    return st["g"].get(imya, st["g0"])


def _key(imya: str) -> app_key.CardKey:
    with _lock:
        st, clinic = _need(), _clinic()
        at = (clinic, imya, _g(st, imya))
        if at not in _keys:
            _keys[at] = app_key.card_key(imya, at[2], app_key.drept(_root, clinic, imya, at[2]))
        return _keys[at]


def id_of(imya: str, vid: str, predmet: str) -> str:
    """Номер карточки нынешнего поколения."""
    return app_key.card_id(_key(imya), vid, predmet)


def metka(imya: str) -> str:
    return _key(imya).t


def urm_n() -> int:
    """Следующий номер. Файл держит переведённые назад часы, часы держат файл из старого образа."""
    global _last
    with _lock:
        st = _need()
        n = max(_last + 1, _ms())
        if n > app_key.SEQ_MAX - BLOCK:
            raise KeyProblem("n")
        if n > st["n"]:
            _save(n=n + BLOCK - 1)      # сперва диск: номер, выданный до записи, после обрыва выдали бы снова
        _last = n
        return n


def _head(vid: str) -> dict:
    return {"v": V, "k": vid}


def fp_of(vid: str, body: dict) -> str:
    """Отпечаток содержимого: сравнить с отправленным, не запечатывая."""
    with _lock:
        _need()
        return app_key.fingerprint(app_key.print_key(_root, _clinic()), {**body, "h": _head(vid)})


def seal_card(imya: str, vid: str, predmet: str, body: dict) -> dict:
    """Карточка для `copy/put`: {id, t, g, s, iv, ct, fp}; шапку `h` ставит здесь."""
    with _lock:     # корень, сменившийся посередине, дал бы номер прежнего ключа с отпечатком нового
        _fresh()
        full = {**body, "h": {**_head(vid), "n": urm_n(), "at": _ms()}}
        return {**app_key.seal_card(_key(imya), _clinic(), vid, predmet, full), "fp": fp_of(vid, body)}


def seal_chei(om: str, tel: str, tel_pk: str, imena: list[str]) -> dict:
    """Связка ключей телефону: {tel, seq, s, enc, ct}. Отключённому не запечатывается, что бы ни говорила база."""
    with _lock:
        st, key = _fresh(), app_key.read()[1]
        if key is None or key.kid != st["kid"]:
            raise KeyProblem("kid")
        if oprit(om, tel):
            raise KeyProblem("oprit")
        if set(imena) - set(nume_chei()):
            raise KeyProblem("nume")
        clinic, seq = _clinic(), urm_n()
        chei = [{"n": n, "g": _g(st, n), "k": app_key.b64(app_key.drept(_root, clinic, n, _g(st, n)))} for n in imena]
        enc, ct = app_key.seal_chei(key, clinic, seq, {"v": V, "om": om, "chei": chei}, phone=tel, phone_pk=tel_pk)
    return {"tel": tel, "seq": seq, "s": app_key.CARD_SET, "enc": enc, "ct": ct}


# ---------- смена ключей ----------


def gen() -> int:
    with _lock:
        return _need()["gen"]


def intors() -> bool:
    """Файл ключей откатили: сервер помнит `gen` больше. Лечит только `cheile_noi`."""
    with _lock:
        return _load() == READY and _gen_srv is not None and _st["gen"] < _gen_srv


def _fresh() -> dict:
    global _nou
    st = _need()
    # ключи откаченного файла и записанной, но не доведённой смены знает уволенный
    if intors() or any(x.get("scris") for x in st["nedus"]):
        raise KeyProblem(STALE)
    _nou = ""
    return st


def gen_server(n: int) -> str:
    """`gen` из забора, до любой смены: "" — сошлось и записанные отключения доведены до новых ключей, иначе STALE или FALS."""
    global _gen_srv, _nou
    with _lock:
        state = _load()
        # свой `gen` мог уйти за предел вслед за сервером, который соврал однажды: свой же ответ не ложь
        if type(n) is not int or not 0 <= n <= max(GEN_FAR, _st["gen"] if state == READY else 0):
            return FALS
        _gen_srv = n
        if intors() and _nou == _st["kid"]:
            # не откат: другой компьютер, у которого часы спешат, назвал `gen` больше, а этих ключей ещё никто не видел
            _new_root(_nou, _st, not any(x.get("tot") for x in _st["nedus"]))
        _nou = ""
        if state != READY:
            return ""
        if intors():
            return STALE
        late = sorted({name for x in _st["nedus"] if x.get("scris") for name in x["chei"]})
        if any(x.get("scris") for x in _st["nedus"]):
            _save(**_newer(_st, late), nedus=[_bare(x) for x in _st["nedus"]])
        return ""


def _newer(st: dict, names: list[str]) -> dict:
    """Поля файла с новым поколением `names`."""
    return {"g": {**st["g"], **{n: _next(_g(st, n)) for n in names}}, "gen": _next(st["gen"])} if names else {}


def oprit(om: str, tel: str) -> bool:
    """Отключён ли человек или телефон: список в файле, база из старой копии его не оживит."""
    with _lock:
        off = _need()["oprit"]
        return tel in off["tel"] or om in off["om"]


def revoke(om: str, tel: str, imena: list[str]) -> int:
    """Одной записью: отключённый, новые поколения `imena`, пометка «не доведено»; отдаёт `gen`, а 0 — только записано."""
    # с `tel` отключён телефон, без него — человек; оба пустые — прав стало меньше, отключать некого
    with _lock:
        st = _need()
        off = copy.deepcopy(st["oprit"])
        what, who = ("tel", tel) if tel else ("om", om)
        if who and who not in off[what]:
            off[what].append(who)
        names = sorted(set(imena))
        mark = _mark(st["nedus"], om=om, tel=tel, chei=names)
        # часы подняли бы `gen` откаченного файла выше серверного, и откат уже ничто бы не выдало
        if _gen_srv is None or intors():
            _save(oprit=off, nedus=[*st["nedus"], {**mark, "scris": True}])
            return 0
        return _save(oprit=off, **_newer(st, names), nedus=[*st["nedus"], mark])["gen"]


def cheile_noi() -> int:
    """«Schimbă cheile»: новый корень, все поколения и `gen` больше прежних и больше серверного."""
    with _lock:
        st = _need()
        _new_root(st["kid"], st, True)
        return gen()


def nedus() -> list[dict]:
    """Недоведённые смены: {i, om, tel, chei} или {i, tot}. Со `scris` — ключи ещё прежние: ждут забора или `cheile_noi`."""
    with _lock:
        return copy.deepcopy(_st["nedus"]) if _load() == READY else []


def dus(i: int) -> None:
    """Смена `i` доведена: старые карточки стёрты, связки розданы."""
    with _lock:
        _save(nedus=[x for x in _need()["nedus"] if x["i"] != i])


# ---------- поручения и возврат базы ----------


def sterse() -> list[str]:
    """Номера поручений стёртых пациентов за 30 дней: `again` не должен вернуть их из сервера."""
    with _lock:
        return sorted(_st["sters"]) if _load() == READY else []


def adauga_sterse(ids: list[str]) -> None:
    with _lock:
        now = _ms() // 1000
        kept = {k: at for k, at in _need()["sters"].items() if now - at < STERS_DAYS * 86400}
        _save(sters={**kept, **{i: now for i in ids}})


def porunca_pusa(n: int) -> None:
    """Наибольший номер строки `phone_orders`: меньше в базе — её вернули из копии."""
    with _lock:
        if n > _need()["porunca"]:
            _save(porunca=n)


def cere_again(n_baza: int) -> bool:
    """Нужен ли `again`: база вернулась из копии сейчас или раньше, и сервер ещё не отдал поручения заново."""
    with _lock:
        if _load() != READY:
            return False
        if n_baza < _need()["porunca"] and not _need()["again"]:
            _save(again=True)
        return _need()["again"]


def again_gata(n_baza: int) -> None:
    with _lock:
        _save(again=False, porunca=n_baza)
