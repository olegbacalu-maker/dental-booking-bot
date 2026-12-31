"""Очередь поручений с телефонов сотрудников: приём, забор программой по порядку, ответ, возврат после копии, сроки."""
# что в поручении, сервер не читает: он знает телефон, время, размер и слово программы, вошло ли
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta

from . import copii, db, fleet, phones, plicuri, poarta, push

FEL, VAZUT = "p", "v"           # поручение; пачка «открыл фишу» — она никого не держит
SETS = (1,)
# состояния для телефона; в базе «без ответа» — пустая строка, `trimis` и `luat` различает `taken_at`
TRIMIS, LUAT, STERS, TARZIU = "trimis", "luat", "sters", "tarziu"
INTRAT, NU, INCHIS, NECITIT = "intrat", "nu_a_intrat", "inchis", "necitit"
RASPUNS = (INTRAT, NU, INCHIS, NECITIT)

LIVE_FOR = timedelta(days=14)
KEEP_FOR = timedelta(days=30)   # номер без шифровки: незнакомый телефон прислал бы заново, и старое стало бы новым
OPRITA_FOR = timedelta(days=1)  # копию выключили: столько программа ещё забирает принятое
PAGE_FOR = timedelta(minutes=10)    # страницы одной серии `again`
QUOTA = {FEL: (60, 50), VAZUT: (12, 20)}    # (в час, без ответа)
FULL_WAIT = 300                 # очередь полна: когда освободится, сервер не знает
STARE_MAX, STARE_BODY = 200, 16 * 1024
AGAIN_MAX = 2000
CERERI_MIN = 10                 # мест в заборе, которые поручения заявкам оставляют
AGE_MAX = 10 ** 9
_sent = poarta.Lista()

# снятое отзывом до первого забора: программе его отдавать нельзя, и «не дошло» о нём не говорят
_HELD = ("(p.taken_at IS NULL AND EXISTS(SELECT 1 FROM porunci r WHERE r.clinic_id=p.clinic_id AND r.phone_id=p.phone_id "
         "AND r.retrage=p.id))")
# отзыв обгоняет очередь, пока отзываемое не исполнено: после возврата базы опоздавший снял бы то, что стоит в журнале
_URGENT = ("(p.retrage<>'' AND NOT EXISTS(SELECT 1 FROM porunci r WHERE r.clinic_id=p.clinic_id AND r.id=p.retrage AND r.phone_id=p.phone_id "
           "AND r.st='intrat'))")


def _since(now: datetime, span: timedelta) -> str:
    return phones.ts(now - span)


def state(row: sqlite3.Row, now: datetime) -> str:
    """Состояние на эту минуту; '' — ответ был, и срок его вышел: телефону верно то, что он уже знает."""
    if row["st"] in (STERS, TARZIU):
        return row["st"]
    old = now - db.parse_ts(row["at"]) >= LIVE_FOR
    if row["st"]:
        return "" if old else row["st"]
    return TARZIU if old else LUAT if row["taken_at"] else TRIMIS


def _row(con: sqlite3.Connection, clinic_id: str, id: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM porunci WHERE clinic_id=? AND id=?", (clinic_id, id)).fetchone()


# ---------- телефон ----------


def early(body: dict) -> tuple[int, dict] | None:
    """Отказ, для которого база не нужна; None — можно принимать."""
    id, back, ct = body.get("id"), body.get("retrage"), body.get("ct")
    if isinstance(ct, str) and len(ct) > (plicuri.CT_CAP[plicuri.PORUNCA] * 4 + 2) // 3:
        return phones.refuse("too_big")
    good = (plicuri.id_ok(id) and body.get("fel") in (FEL, VAZUT) and type(body.get("varsta")) is int
            and type(body.get("s")) is int and body["s"] in SETS and plicuri.sealed(plicuri.PORUNCA, body.get("enc"), ct)
            and (back is None or plicuri.id_ok(back) and back != id and body["fel"] == FEL))
    return None if good else phones.refuse("unknown")


def _asteapta(con: sqlite3.Connection, phone: sqlite3.Row, body: dict, now: datetime) -> int:
    """Сколько поручений этого вида ждёт, не считая того, что это отзывает: отзыв место освобождает."""
    return con.execute(f"SELECT count(*) FROM porunci p WHERE p.phone_id=? AND p.fel=? AND p.st='' AND p.at>? AND NOT {_HELD} "
                       "AND NOT (p.id=? AND p.taken_at IS NULL)",
                       (phone["id"], body["fel"], _since(now, LIVE_FOR), body.get("retrage") or "")).fetchone()[0]


def refuz(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict] | None:
    """Отказ `primeste` простым чтением; повтор принятого, всё прочее и любой случай сомнения — None: решит она под замком."""
    phone, no = phones.al_lui(con, secret, body.get("tel"), now)
    if phone is None:
        return phones.refuse(no)
    if early(body) is not None or copii.a_lui(con, phone, now)[1] is not None or _row(con, phone["clinic_id"], body["id"]) is not None:
        return None
    hour, most = QUOTA[body["fel"]]
    left = FULL_WAIT if _asteapta(con, phone, body, now) >= most else poarta.left(_sent, phone["id"] + body["fel"], hour, 3600)
    return phones.refuse("slow_down", peste=left) if left else None


def primeste(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """{tel, id, fel, varsta, s, enc, ct, retrage?} → {st, at, retras?}: принять поручение; повтор тех же байтов безвреден."""
    phone, _, no = _telefon(con, secret, body, now)
    if no is None:
        no = early(body)
    if no is not None:
        return no
    old = _row(con, phone["clinic_id"], body["id"])
    if old is not None:
        # у стёртого и просроченного шифровки нет, сверять не с чем
        same = old["phone_id"] == phone["id"] and (not old["ct"] or (old["enc"], old["ct"]) == (body["enc"], body["ct"]))
        return _primit(con, old, now) if same else phones.refuse("id_taken")
    hour, most = QUOTA[body["fel"]]
    back = body.get("retrage") or ""
    if _asteapta(con, phone, body, now) >= most:
        return phones.refuse("slow_down", peste=FULL_WAIT)
    if left := copii.wait(_sent, phone["id"] + body["fel"], hour, 3600):
        return phones.refuse("slow_down", peste=left)
    con.execute("INSERT INTO porunci(clinic_id, id, phone_id, om, kid, fel, varsta, s, enc, ct, at, retrage) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (phone["clinic_id"], body["id"], phone["id"], phone["om"], phone["kid"], body["fel"],
                 max(-AGE_MAX, min(AGE_MAX, body["varsta"])), body["s"], body["enc"], body["ct"], phones.ts(now), back))
    return _primit(con, _row(con, phone["clinic_id"], body["id"]), now)


def _primit(con: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> tuple[int, dict]:
    out = {"ok": True, "st": state(row, now) or row["st"], "at": row["at"]}
    if row["retrage"]:
        old = _row(con, row["clinic_id"], row["retrage"])
        out["retras"] = old is not None and old["phone_id"] == row["phone_id"] and not old["taken_at"]
    return 200, out


def _telefon(con: sqlite3.Connection, secret: str, body: dict, now: datetime):
    tel = body.get("tel")
    return copii.telefon(con, secret, tel if isinstance(tel, str) else "", now)


def amprenta(st: str, luat: bool, ct: str) -> str:
    """По чему телефон и сервер узнают, что знают одно и то же."""
    return hashlib.sha256(f"{st}|{int(luat)}|{ct}".encode("ascii")).hexdigest()[:8]


def stare(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """{tel, am:[[id, amp]]} → {rand, lipsa, prog_at}: только то, чего телефон ещё не знает; ничего не пишет."""
    phone, _, no = _telefon(con, secret, body, now)
    if no is not None:
        return no
    am = body.get("am")
    if not isinstance(am, list) or len(am) > STARE_MAX or not all(
            isinstance(a, list) and len(a) == 2 and plicuri.id_ok(a[0]) and isinstance(a[1], str) for a in am):
        return phones.refuse("unknown")
    rand, lipsa = [], []
    for id, amp in dict(am).items():
        row = _row(con, phone["clinic_id"], id)
        if row is None or row["phone_id"] != phone["id"]:
            lipsa.append(id)
            continue
        st, luat = state(row, now), bool(row["taken_at"])
        if st and amp != amprenta(st, luat, row["res_ct"]):
            rand.append({"id": id, "st": st, "luat": luat,
                         **({"s": row["s"], "enc": row["res_enc"], "ct": row["res_ct"]} if row["res_ct"] else {})})
    contact = fleet.last_seen(con, phone["clinic_id"])
    return 200, {"ok": True, "rand": rand, "lipsa": lipsa, "prog_at": phones.ts(contact) if contact else None}


def aratat(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """{tel, id}: исход показан — уведомление о нём, ещё не ушедшее, не уйдёт."""
    phone, _, no = _telefon(con, secret, body, now)
    if no is not None:
        return no
    if not plicuri.id_ok(body.get("id")):
        return phones.refuse("unknown")
    if con.execute("UPDATE porunci SET seen_at=COALESCE(seen_at, ?) WHERE clinic_id=? AND id=? AND phone_id=?",
                   (phones.ts(now), phone["clinic_id"], body["id"], phone["id"])).rowcount:
        push.unring(con, phone["id"], body["id"])
    return phones.OK


# ---------- программа ----------


def _elsewhere(con: sqlite3.Connection, clinic: sqlite3.Row, data: dict, now: datetime) -> None:
    """Отказ новому компьютеру говорит и о телефонах: иначе у клиники без видимых заявок негде нажать «перенести»."""
    if phones.ON and data.get("code") == "key_elsewhere":
        data["rez"] = phones.mode(con, clinic, now)


def put_key(con: sqlite3.Connection, clinic: sqlite3.Row, device: str, body: dict, now: datetime, cereri: dict) -> tuple[int, dict]:
    """`plicuri.put_key`; телефоны прежнего ключа ждут подключения заново, их поручений уже никто не откроет."""
    got = plicuri.put_key(con, clinic, device, body, now, cereri)
    if got[0] == 200:
        phones.rekey(con, clinic["id"], body["kid"], now)
        for r in con.execute(f"SELECT p.*, {_HELD} AS held FROM porunci p WHERE p.clinic_id=? AND p.st='' AND p.kid<>?",
                             (clinic["id"], body["kid"])).fetchall():
            _tarziu(con, r)
    _elsewhere(con, clinic, got[1], now)
    return got


def _rand(con: sqlite3.Connection, clinic_id: str, kid: str, most: int, now: datetime) -> list[sqlite3.Row]:
    """До `most` посылок: по кругу от каждого телефона, у телефона — отзыв, потом подряд самые ранние; пачки — в хвосте."""
    return con.execute(
        f"WITH u AS (SELECT p.*, {_URGENT} AS sare FROM porunci p WHERE p.clinic_id=?), "
        "q AS (SELECT p.*, ROW_NUMBER() OVER (PARTITION BY p.phone_id, p.fel ORDER BY p.sare DESC, p.seq) AS loc FROM u p "
        f"WHERE p.kid=? AND p.ct<>'' AND p.at>? AND (p.st='' OR p.iar=1) AND NOT {_HELD}) "
        "SELECT q.*, (t.id IS NULL OR t.off_at IS NOT NULL) AS oprit FROM q LEFT JOIN phones t ON t.id=q.phone_id "
        "ORDER BY q.fel, q.loc, q.sare DESC, q.seq LIMIT ?", (clinic_id, kid, _since(now, LIVE_FOR), most)).fetchall()


def take(con: sqlite3.Connection, clinic: sqlite3.Row, device: str, body: dict, now: datetime, cereri: dict) -> tuple[int, dict]:
    """`plicuri.take`, поручения и то, что программа показывает о телефонах: их состояния и что разрешает тариф."""
    rows, room = [], plicuri.TAKE_MAX
    kid, kinds = body.get("kid"), body.get("kinds")
    if phones.ON and plicuri.kid_ok(kid) and isinstance(kinds, list) and plicuri.PORUNCA in kinds:
        rows = _rand(con, clinic["id"], kid, plicuri.TAKE_MAX + 1, now)
        room = max(plicuri.TAKE_MAX - len(rows), CERERI_MIN)
    status, data = plicuri.take(con, clinic, device, body, now, cereri, room)
    if status == 200 and phones.ON:
        key = plicuri.key_of(con, clinic["id"], None)
        data["rez"] = phones.mode(con, clinic, now)
        data["phones"] = phones.listed(con, clinic["id"], key["kid"], now) if key is not None else []
        data["copie"] = copii.fata(con, clinic, now)
        left = plicuri.TAKE_MAX - len(data["items"])
        data["more"] = data["more"] or len(rows) > left
        data["items"] += _dat(con, rows[:left], now)
    _elsewhere(con, clinic, data, now)
    return status, data


def _dat(con: sqlite3.Connection, rows: list[sqlite3.Row], now: datetime) -> list[dict]:
    con.executemany("UPDATE porunci SET taken_at=? WHERE seq=? AND taken_at IS NULL", [(phones.ts(now), r["seq"]) for r in rows])
    return [{"kind": plicuri.PORUNCA, "tel": r["phone_id"], "oprit": bool(r["oprit"]),
             **{k: r[k] for k in ("id", "kid", "fel", "at", "varsta", "s", "enc", "ct")}}
            for r in sorted(rows, key=lambda r: (r["fel"], not r["sare"], r["seq"]))]


def answers(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Ответы программы вперемешку: на поручения — словом из `RASPUNS`, прочие — на заявки пациентов."""
    items = body.get("items")
    ours = [a for a in items if isinstance(a, dict) and a.get("st") in RASPUNS] if phones.ON and isinstance(items, list) else []
    if not ours:
        return plicuri.answers(con, clinic, body, now)
    if len(items) > plicuri.ANSWER_MAX or not all(
            plicuri.id_ok(a.get("id")) and (a["st"] == NECITIT or plicuri.sealed(plicuri.RASP, a.get("enc"), a.get("ct"))) for a in ours):
        return plicuri.answer("bad_json")
    status, data = plicuri.answers(con, clinic, {"items": [a for a in items if a not in ours]}, now)
    if status == 200:
        for a in ours:
            data["done" if _raspuns(con, clinic, a, now) else "gone"].append(a["id"])
    return status, data


def _raspuns(con: sqlite3.Connection, clinic: sqlite3.Row, a: dict, now: datetime) -> bool:
    """Ответ на одно поручение; прежний заменяется. Шифровка поручения остаётся: базу клиники могут вернуть из копии."""
    row = _row(con, clinic["id"], a["id"])
    st = state(row, now) if row is not None else ""
    if st in ("", TARZIU):
        return False
    if st != STERS:
        enc, ct = ("", "") if a["st"] == NECITIT else (a["enc"], a["ct"])
        con.execute("UPDATE porunci SET st=?, res_enc=?, res_ct=?, res_at=?, iar=0, taken_at=COALESCE(taken_at, ?) WHERE seq=?",
                    (a["st"], enc, ct, phones.ts(now), phones.ts(now), row["seq"]))
        if a["st"] in (NU, NECITIT) and row["st"] != a["st"]:
            _suna(con, row, "por_nu")
    return True


def _suna(con: sqlite3.Connection, row: sqlite3.Row, case: str) -> None:
    phone = con.execute("SELECT * FROM phones WHERE id=? AND off_at IS NULL", (row["phone_id"],)).fetchone()
    if phone is not None and row["fel"] == FEL:
        push.ring(con, phone, case, row["id"])


def _numere(body: dict) -> list[str] | None:
    am = body.get("am")
    return am if isinstance(am, list) and len(am) <= AGAIN_MAX and all(map(plicuri.id_ok, am)) else None


def again(con: sqlite3.Connection, clinic: sqlite3.Row | None, body: dict, now: datetime) -> tuple[int, dict]:
    """{kid, am, gata} → {n}: базу клиники вернули из копии; после последней страницы исполненное, которого в ней нет, едет снова."""
    am, gata = _numere(body), body.get("gata")
    if am is None or not isinstance(gata, bool):
        return plicuri.answer("bad_json")
    if (no := copii._owner(con, clinic, body.get("kid"))) is not None:
        return no
    cid = clinic["id"]
    con.executemany("UPDATE porunci SET stie=? WHERE clinic_id=? AND id=?", [(phones.ts(now), cid, i) for i in am])
    if not gata:
        return 200, {"ok": True, "n": 0}
    # отметки оборванной серии, посланной давно, не в счёт: базу могли вернуть ещё раз
    n = con.execute("UPDATE porunci SET iar=1 WHERE clinic_id=? AND kid=? AND st<>'' AND ct<>'' AND at>? AND (stie IS NULL OR stie<=?)",
                    (cid, body["kid"], _since(now, LIVE_FOR), _since(now, PAGE_FOR))).rowcount
    con.execute("UPDATE porunci SET iar=0 WHERE clinic_id=? AND stie>?", (cid, _since(now, PAGE_FOR)))
    con.execute("UPDATE porunci SET stie=NULL WHERE clinic_id=? AND stie IS NOT NULL", (cid,))
    return 200, {"ok": True, "n": n}


def sterge(con: sqlite3.Connection, clinic: sqlite3.Row | None, body: dict, now: datetime) -> tuple[int, dict]:
    """{kid, am} → {done}: стереть шифровку и ответ поручений стёртого пациента; незнакомый номер — тоже сделано."""
    am = _numere(body)
    if am is None:
        return plicuri.answer("bad_json")
    if (no := copii._owner(con, clinic, body.get("kid"))) is not None:
        return no
    con.executemany("UPDATE porunci SET st=?, enc='', ct='', res_enc='', res_ct='', iar=0 WHERE clinic_id=? AND id=?",
                    [(STERS, clinic["id"], i) for i in am])
    db.after_commit(con, db.checkpoint)
    return 200, {"ok": True, "done": list(dict.fromkeys(am))}


# ---------- сроки ----------


def _tarziu(con: sqlite3.Connection, row: sqlite3.Row) -> None:
    # забранное без ответа могло войти в журнал: «не дошло» о нём сказать нельзя
    if not row["taken_at"] and not row["held"] and not row["seen_at"]:
        _suna(con, row, "por_tarziu")
    con.execute("UPDATE porunci SET st=?, enc='', ct='' WHERE seq=?", (TARZIU, row["seq"]))


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Стереть то, чей срок вышел (в транзакции вызывающего): шифровки — через 14 дней, номера — через 30."""
    n = con.execute("DELETE FROM porunci WHERE at<=?", (_since(now, KEEP_FOR),)).rowcount
    for r in con.execute(f"SELECT p.*, {_HELD} AS held FROM porunci p WHERE p.st='' AND p.at<=?", (_since(now, LIVE_FOR),)).fetchall():
        _tarziu(con, r)
    con.execute("UPDATE porunci SET enc='', ct='', res_enc='', res_ct='', iar=0 WHERE ct<>'' AND at<=?", (_since(now, LIVE_FOR),))
    # часа выключения копия не помнит: сутки идут от первого прохода, который её такой застал
    off = "clinic_id IN (SELECT clinic_id FROM copii WHERE stare IN (?,?))"
    stop = (copii.OPRITA, copii.SE_STERGE)
    con.execute(f"UPDATE porunci SET oprit_la=NULL WHERE oprit_la IS NOT NULL AND NOT {off}", stop)
    con.execute(f"UPDATE porunci SET oprit_la=? WHERE oprit_la IS NULL AND ct<>'' AND {off}", (phones.ts(now), *stop))
    con.execute("UPDATE porunci SET st=CASE st WHEN '' THEN ? ELSE st END, enc='', ct='', res_enc='', res_ct='', iar=0 "
                "WHERE ct<>'' AND oprit_la<=?", (TARZIU, _since(now, OPRITA_FOR)))
    return n + phones.purge(con, now)
