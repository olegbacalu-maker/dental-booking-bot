"""Копия клиники для телефонов: где лежит, в каком состоянии, сколько весит; что из неё получает телефон, решает `metki`."""
# сами шифровки — в depozit.py; его зовут только вне `db.connect`: долгое хранилище держало бы замок записи всего облака
from __future__ import annotations

import base64
import json
import logging
import re
import sqlite3
import time
from datetime import datetime

from . import db, depozit, fleet, oameni, optiune, phones, plicuri

log = logging.getLogger("cloud.copii")

OPRITA, PRIMA, LA_ZI, RAMANE, SE_STERGE = "oprita", "prima", "la_zi", "ramane", "se_sterge"
LIVE = (PRIMA, LA_ZI, RAMANE)

CARDS_MAX, DROP_MAX = 200, 2000     # карточек и стираний в пачке
PUT_BODY = 2 * 1024 * 1024          # меньше нельзя и в Caddyfile
GET_BODY = 128 * 1024
REPLY_MAX = 1024 * 1024
CT_MAX = 256 * 1024                 # байт шифровки с меткой: вида карточки сервер не знает, предел один
COPY_MAX = 200 * 1024 * 1024        # байт на клинику
ROWS_MAX = 1500                     # строк списка: ответ длиннее 128 КБ программа не читает
PUTS, HOUR = 1500, 3600
ASKS, MINUTE = 60, 60
_INT = 4_000_000_000                # `g` и `gen` — секунды; больше не назовёт и программа, а запомненное закрыло бы копию навсегда
_TEL = re.compile(re.escape(phones.PREFIX) + r"[0-9a-f]{16}")

HTTP = {"opt_off": 403, "opt_neplatit": 403, "no_acord": 403, "opt_inchis": 503, "prea_multi": 403, "depozit_off": 503, "quota": 413, "stale_g": 409,
        "phone_off": 401, "phone_lipsa": 401, "license_off": 403, "ios_off": 403, "key_changed": 409, "slow_down": 429,
        "too_big": 413, "unknown": 400, "se_verifica": 503, "prea_multe_fise": 429}
_WHY = {"rez_off": "opt_off", "rez_limit": "prea_multi", "old_program": ""}     # отказ брони → отказ копии

_puts: dict[str, list[float]] = {}
_asks: dict[str, list[float]] = {}


def refuse(code: str, **extra) -> tuple[int, dict]:
    return HTTP[code], {"ok": False, "code": code, **extra}


def wait(hits: dict[str, list[float]], key: str, most: int, window: int) -> int:
    """0 — можно, и запрос посчитан; иначе — через сколько секунд повторить."""
    now = time.time()
    if len(hits) > 1000:
        for k in [k for k, v in list(hits.items()) if now - v[-1] >= window]:
            hits.pop(k, None)
    fresh = [t for t in hits.get(key, ()) if now - t < window]
    if len(fresh) >= most:
        return int(window - (now - fresh[0])) + 1
    hits[key] = [*fresh, now]
    return 0


def slow_put(clinic_id: str) -> int:
    return wait(_puts, clinic_id, PUTS, HOUR)


# ---------- право и состояние ----------


def _row(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM copii WHERE clinic_id=?", (clinic_id,)).fetchone()


def _live(row: sqlite3.Row | None, kid: str) -> bool:
    """Копия включена и собрана нынешним ключом: у нового компьютера клиники — новая копия."""
    return row is not None and row["stare"] in LIVE and row["kid"] == kid


def permis(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict:
    """Поле программе: открыто ли право на копию, принято ли приложение, скольким людям положены телефоны."""
    on = phones.ON and phones.licensed(con, clinic, now) and not optiune.refuz(con, clinic, now)
    return {"on": on, "acord": optiune.acord(con, clinic["id"]) is not None, "max": phones.mode(con, clinic, now)["max"]}


def metki(con: sqlite3.Connection, phone: sqlite3.Row) -> frozenset[str]:
    """Метки прав, карточки которых отдают этому телефону: по человеку, а не по слову роли."""
    return oameni.metki(con, phone)


def fata(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict:
    """Поле `copie` в ответе `take`; хранилища не касается, `con` — с замком записи: день «мест не хватает» ставится здесь."""
    key = plicuri.key_of(con, clinic["id"], None)
    seats = oameni.numara(con, clinic["id"], key["kid"], now) if key is not None else {"oameni": 0, "peste_la": None}
    row = _row(con, clinic["id"])
    ours = row if row is not None and key is not None and row["kid"] == key["kid"] else None
    seen = {k: ours[k] for k in ("stare", "cur", "epoca")} if ours is not None else {"stare": OPRITA, "cur": 0, "epoca": ""}
    # `gen` — клиники, а не ключа: компьютер, поднятый из старого образа, узнаёт по нему, что его ключи откатили
    return {**permis(con, clinic, now), **seen, "gen": row["gen"] if row is not None else 0,
            "oameni": seats["oameni"], "peste_la": seats["peste_la"], "fise": oameni.la_limita(con, clinic["id"], now)}


def oameni_noi(con: sqlite3.Connection, clinic: sqlite3.Row | None, body: dict, now: datetime) -> tuple[int, dict]:
    """{kid, gen, v, oameni, chei} → {max, peste, peste_la}: список полный, телефон вне него гаснет."""
    if (no := _owner(con, clinic, body.get("kid")) or _right(con, clinic, now)) is not None:
        return no
    got, gen, cid, kid = oameni.lista(body), body.get("gen"), clinic["id"], body["kid"]
    if got is None or not _int(gen):
        return plicuri.answer("bad_json")
    row = _row(con, cid)
    if row is not None and gen < row["gen"]:
        return refuse("stale_g")
    phones.doar(con, cid, kid, oameni.scrie(con, cid, kid, gen, got, now), now)
    seats = oameni.numara(con, cid, kid, now)
    return 200, {"ok": True, "max": oameni.locuri(con, cid, now), "peste": seats["peste"], "peste_la": seats["peste_la"]}


def _owner(con: sqlite3.Connection, clinic: sqlite3.Row | None, kid) -> tuple[int, dict] | None:
    """Говорит ли это тот компьютер, чей ключ признан; клинику могли удалить, пока ехало тело запроса."""
    if clinic is None:
        return 401, {"ok": False, "code": "token_unknown"}
    if not plicuri.kid_ok(kid):
        return plicuri.answer("bad_json")
    key = plicuri.key_of(con, clinic["id"], None)
    if key is None:
        return plicuri.answer("bad_key")
    return None if key["kid"] == kid else plicuri.answer("key_elsewhere")


def _right(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> tuple[int, dict] | None:
    if phones.closed(clinic):
        return plicuri.answer("revoked")
    if not phones.ON:
        return refuse("opt_inchis")         # не `opt_off`: по нему программа сняла бы пометки, а копия лежит
    if not phones.licensed(con, clinic, now):
        return refuse("opt_neplatit")
    if why := optiune.refuz(con, clinic, now):
        return refuse(why)
    return None if optiune.acord(con, clinic["id"]) is not None else refuse("no_acord")


def voie(con: sqlite3.Connection, clinic: sqlite3.Row | None, kid, now: datetime, gen: int | None = None) -> tuple[sqlite3.Row | None, tuple[int, dict] | None]:
    """(строка копии, None), если программе можно к её карточкам, иначе (None, отказ)."""
    if (no := _owner(con, clinic, kid) or _right(con, clinic, now)) is not None:
        return None, no
    row = _row(con, clinic["id"])
    # выключенную копию пачка не заводит: опоздавшая воскресила бы стёртое
    if not _live(row, kid):
        return None, refuse("opt_off")
    if gen is not None and gen < row["gen"]:
        return None, refuse("stale_g")
    return row, None


def stare(con: sqlite3.Connection, clinic: sqlite3.Row | None, body: dict, now: datetime) -> tuple[int, dict]:
    """{kid, stare, n, total} → {stare}: `prima` заводит копию, `se_sterge` её гасит; файл стирает `curata` после COMMIT."""
    want, n, total = body.get("stare"), body.get("n", 0), body.get("total", 0)
    if want not in (*LIVE, SE_STERGE) or not _int(n) or not _int(total):
        return plicuri.answer("bad_json")
    if (no := _owner(con, clinic, body.get("kid"))) is not None:
        return no
    if want == SE_STERGE:
        if not sterge(con, clinic["id"]):
            return 200, {"ok": True, "stare": OPRITA}
        # смены ключей это не стоит: шифровки, которые ими открывались, стираются
        phones.opreste_tot(con, clinic["id"], now, "program", phones.VECHI)
        return 200, {"ok": True, "stare": SE_STERGE}
    if (no := _right(con, clinic, now)) is not None:
        return no
    row, cid, kid = _row(con, clinic["id"]), clinic["id"], body["kid"]
    if not _live(row, kid):
        if want != PRIMA:
            return refuse("opt_off")
        # `gen` переживает и стирание, и смену ключа: иначе откат файла ключей стал бы не виден
        con.execute("INSERT INTO copii(clinic_id, loc, kid, stare) VALUES(?,?,?,?) ON CONFLICT(clinic_id) DO UPDATE SET "
                    "loc=excluded.loc, kid=excluded.kid, stare=excluded.stare, "
                    "v='{}', bytes=0, cur=0, epoca='', puls=0, put_at=NULL, gata_at=NULL", (cid, depozit.new_loc(), kid, PRIMA))
        optiune.pornita(con, cid, now)
    con.execute("UPDATE copii SET stare=?, n=?, total=?, gata_at=CASE WHEN ?=? THEN COALESCE(gata_at, ?) ELSE gata_at END WHERE clinic_id=?",
                (want, n, total, want, LA_ZI, phones.ts(now), cid))
    return 200, {"ok": True, "stare": want}


def sterge(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Погасить копию клиники в транзакции вызывающего → было ли что стирать; следом, после COMMIT, — `curata()`."""
    con.execute("UPDATE copii SET stare=? WHERE clinic_id=? AND loc<>''", (SE_STERGE, clinic_id))
    row = _row(con, clinic_id)
    return row is not None and row["stare"] == SE_STERGE


def curata() -> int:
    """Стереть файлы погашенных копий, копий прежнего ключа и тех, кого не называет ни одна строка; звать вне транзакции → сколько."""
    mute = None
    # папка читается раньше базы: имя попадает в строку до того, как появляется файл
    try:
        there = depozit.files()
    except depozit.Oprit as e:      # второй сервер молчит: своё стирается сейчас, сбой — после
        there, mute = depozit.files.aici(), e
    with db.connect(immediate=True) as con:
        # приём перевели на другой компьютер: прежнюю копию не прочтёт никто, а вернись её ключ — она ожила бы
        con.execute("UPDATE copii SET stare=? WHERE loc<>'' AND EXISTS(SELECT 1 FROM app_keys k WHERE k.clinic_id=copii.clinic_id "
                    "AND k.kid<>copii.kid)", (SE_STERGE,))
        named = {r["loc"]: r["stare"] for r in con.execute("SELECT loc, stare FROM copii WHERE loc<>''")}
    gone = []
    for loc in sorted(there - set(named) | {loc for loc, st in named.items() if st == SE_STERGE}):
        if mute and loc.startswith(f"{depozit.DEPARTE}-"):
            continue            # каждая ждала бы молчащий сервер заново
        try:
            depozit.erase(loc)
        except depozit.Oprit:
            continue            # останется `se_sterge` и попадёт в следующий проход
        gone.append(loc)
    if gone:
        with db.connect(immediate=True) as con:
            con.executemany("UPDATE copii SET stare=?, loc='', v='{}', n=0, total=0, bytes=0, cur=0, epoca='', puls=0, put_at=NULL, "
                            "gata_at=NULL WHERE loc=? AND stare=?", [(OPRITA, loc, SE_STERGE) for loc in gone])
        db.checkpoint()
    if mute:
        raise mute
    return len(gone)


def alt_loc(con: sqlite3.Connection, clinic_id: str, loc: str) -> None:
    """Файл `loc` испорчен: копия продолжится в новом, а этот станет ничьим, и его сотрёт `curata`."""
    con.execute("UPDATE copii SET loc=? WHERE clinic_id=? AND loc=? AND stare<>?", (depozit.new_loc(), clinic_id, loc, SE_STERGE))


def acum(con: sqlite3.Connection, clinic_id: str) -> str:
    row = _row(con, clinic_id)
    return row["stare"] if row is not None else OPRITA


# ---------- пачка от программы ----------


def _int(raw) -> bool:
    return type(raw) is int and 0 <= raw <= _INT


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _exact(raw, size: int) -> bytes | None:
    got = plicuri.unb64(raw, size)
    return got if got is not None and len(got) == size else None


def _card(c, fel: str) -> tuple | str:
    """Строка для хранилища или код отказа этой карточке."""
    if not isinstance(c, dict) or not plicuri.id_ok(c.get("id")):
        return "bad_json"
    ct = c.get("ct")
    if isinstance(ct, str) and len(ct) > (CT_MAX * 4 + 2) // 3:
        return "too_big"
    iv, raw = _exact(c.get("iv"), 12), plicuri.unb64(ct, CT_MAX)
    if (iv is None or raw is None or len(raw) <= plicuri.TAG_LEN or _exact(c.get("t"), 6) is None or _exact(c.get("fp"), 16) is None
            or not _int(c.get("g")) or not _int(c.get("s"))):
        return "bad_json"
    return fel, c["id"], c["t"], c["g"], c["s"], iv, raw, c["fp"]


def pachet(body: dict) -> tuple[dict | None, tuple[int, dict] | None]:
    """({gen, drop, cards, refuz}, None) или (None, отказ всей пачке); базы не касается."""
    cards, puls, drop = (body.get(k, []) for k in ("cards", "puls", "del"))
    if not all(isinstance(x, list) for x in (cards, puls, drop)) or not _int(body.get("gen")) or not all(map(plicuri.id_ok, drop)):
        return None, plicuri.answer("bad_json")
    if len(cards) + len(puls) > CARDS_MAX or len(drop) > DROP_MAX:
        return None, plicuri.answer("too_big")
    good, refuz = [], []
    for c, fel in [(c, depozit.CARD) for c in cards] + [(c, depozit.PULS) for c in puls]:
        got = _card(c, fel)
        if isinstance(got, str):
            id = c.get("id") if isinstance(c, dict) else None
            refuz.append({"id": id if plicuri.id_ok(id) else "", "code": got})
        else:
            good.append(got)
    return {"gen": body["gen"], "drop": drop, "cards": good, "refuz": refuz}, None


def stiut(row: sqlite3.Row) -> tuple[str, int, int]:
    """Что облако помнит о файле: по этому хранилище узнаёт подменённый и откатанный."""
    return row["epoca"], row["cur"], row["puls"]


def primit(con: sqlite3.Connection, clinic_id: str, loc: str, gen: int, got: dict, now: datetime) -> bool:
    """Записать итог пачки; False — копию за это время погасили, и файл `loc` больше ничей."""
    # новый файл пуст, а `gone` у готовой копии велит телефону стирать: до сверки она не «готова»
    return con.execute(
        "UPDATE copii SET gen=MAX(gen, ?), stare=CASE WHEN stare=? AND epoca NOT IN ('', ?) THEN ? ELSE stare END, "
        "cur=CASE WHEN epoca=? THEN MAX(cur, ?) ELSE ? END, puls=CASE WHEN epoca=? THEN MAX(puls, ?) ELSE ? END, "
        "epoca=?, bytes=?, put_at=? WHERE clinic_id=? AND loc=? AND stare<>?",
        (gen, LA_ZI, got["epoca"], RAMANE, got["epoca"], got["cur"], got["cur"], got["epoca"], got["puls"], got["puls"],
         got["epoca"], got["bytes"], phones.ts(now), clinic_id, loc, SE_STERGE)).rowcount == 1


def chitanta(pack: dict, got: dict) -> tuple[int, dict]:
    """Квитанция: `done` — уже на диске; ни одной и всё из-за места — отказ всей пачке."""
    refuz = [*pack["refuz"], *({"id": i, "code": "quota"} for i in got["full"]), *({"id": i, "code": "bad_json"} for i in got["alien"])]
    seen = {k: got[k] for k in ("cur", "epoca")}
    if got["full"] and not got["done"]:
        return refuse("quota", refuz=refuz, **seen)
    return 200, {"ok": True, "done": got["done"], "refuz": refuz, **seen}


# ---------- телефон ----------


def telefon(con: sqlite3.Connection, secret: str, tel: str, now: datetime) -> tuple[sqlite3.Row | None, sqlite3.Row | None, tuple[int, dict] | None]:
    """(телефон, копия его клиники, None) или отказ; `tel` без своей куки — как несуществующий."""
    phone, no = phones.al_lui(con, secret, tel, now) if _TEL.fullmatch(tel) else (None, "phone_lipsa")
    if phone is None:
        return None, None, refuse(no)
    # считается узнанный телефон: по присланному снаружи список рос бы от чужих запросов
    if left := wait(_asks, phone["id"], ASKS, MINUTE):
        return None, None, refuse("slow_down", peste=left)
    why = phones.problem(con, phone, now)
    # «программа старая» мешает только брони, а `problem` называет её раньше закрытого iPhone
    if why == "old_program" and phone["label"] in phones.IOS and not phones.IOS_REZ:
        why = "ios_off"
    if why := _WHY.get(why, why):
        return None, None, refuse(why)
    # до PIN на телефоне нечем закрыть скачанное: ни связки, ни карточек
    if not phone["pin_at"]:
        return None, None, refuse("phone_lipsa")
    row = _row(con, phone["clinic_id"])
    if not _live(row, phone["kid"]):
        return None, None, refuse("opt_off")
    return phone, row, None


def cur(con: sqlite3.Connection, secret: str, tel: str, now: datetime) -> tuple[int, dict]:
    """Что изменилось: счётчики и час связи программы; хранилища не касается, ничего не пишет."""
    phone, row, no = telefon(con, secret, tel, now)
    if no is not None:
        return no
    contact = fleet.last_seen(con, phone["clinic_id"])
    return 200, {"ok": True, "cur": row["cur"], "puls": row["puls"], "chei": phone["chei_seq"], "epoca": row["epoca"], "stare": row["stare"],
                 "prog_at": phones.ts(contact) if contact else None, "v": json.loads(row["v"])}


def chei(con: sqlite3.Connection, secret: str, tel: str, have: int, now: datetime) -> tuple[int, dict]:
    """Связка ключей телефона новее `have`; 204 — такой нет."""
    phone, _, no = telefon(con, secret, tel, now)
    if no is not None:
        return no
    if not phone["chei_ct"] or phone["chei_seq"] <= have:
        return 204, {}
    return 200, {"ok": True, **{k: phone["chei_" + k] for k in ("seq", "s", "enc", "ct")}}


def cerut(body: dict) -> dict[str, int | None] | None:
    """{have:[[id, rev]], want:[id]} → {номер: `rev`, который уже есть}; кривое — None."""
    have, want = body.get("have", []), body.get("want", [])
    if not isinstance(have, list) or not isinstance(want, list) or not all(map(plicuri.id_ok, want)):
        return None
    if not all(isinstance(h, list) and len(h) == 2 and plicuri.id_ok(h[0]) and type(h[1]) is int for h in have):
        return None
    return {**dict.fromkeys(want), **{id: rev for id, rev in have}}


def masoara(con: sqlite3.Connection, phone: sqlite3.Row, got: dict, now: datetime) -> tuple[dict, tuple[int, dict] | None]:
    """Предел фиш в день: лишние фиши не едут, прочие карточки едут; ехать больше нечему — отказ."""
    cards, over = oameni.masoara(con, phone, got["cards"], now)
    if over and not cards:
        return got, refuse("prea_multe_fise")
    return {**got, "cards": cards, "rest": got["rest"] or over}, None


def raspuns(got: dict, stare: str) -> tuple[int, dict]:
    """`gone` — только у готовой копии: пока она едет, «нет» значит «ещё не дошла», а телефон по `gone` стирает."""
    cards = [{**{k: c[k] for k in ("id", "t", "g", "s", "rev")}, "iv": _b64(c["iv"]), "ct": _b64(c["ct"])} for c in got["cards"]]
    return 200, {"ok": True, "cards": cards, "gone": got["gone"] if stare == LA_ZI else [], "cur": got["cur"], "rest": got["rest"]}
