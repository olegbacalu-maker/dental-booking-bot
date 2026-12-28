"""Посылки брони с телефона клиники: приём, отказ, ответ программы, показ, сроки; дня, часа и врача сервер не видит."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from . import catalog, copii, db, fleet, phones, plicuri, push

# состояния для телефона: посылка на сервере, у программы, с ответом, отозвана телефоном, срок вышел
WAIT, TAKEN, ANSWERED, DROPPED, LATE = plicuri.WAIT, "taken", "answered", "dropped", "late"
RES = {"ok": "rez_ok", "no": "rez_no", "quiet": ""}     # итог словом программы → уведомление
KEEP_FOR = timedelta(days=3)    # ответ, отзыв и «не дошло» ждут показа
PER_HOUR = 60
OPEN_MAX = 10                   # посылок без ответа: непрочитанные одного телефона не займут весь забор
SEEN_MAX = 100
_sent: dict[str, list[float]] = {}


def state(row: sqlite3.Row, now: datetime) -> str:
    """Состояние посылки на эту минуту; '' — срок строки вышел."""
    st, since = row["st"], db.parse_ts(row["at"])
    if st == WAIT:
        if now - since < plicuri.REZ_FOR:
            return TAKEN if row["taken_at"] else WAIT
        st, since = LATE, since + plicuri.REZ_FOR
    else:
        since = db.parse_ts(row["answered_at"])
    return st if now - since < KEEP_FOR else ""


def _row(con: sqlite3.Connection, where: str, id: str, owner: str) -> sqlite3.Row | None:
    return con.execute(f"SELECT * FROM app_in WHERE id=? AND {where}=? AND kind=?", (id, owner, plicuri.REZERVARE)).fetchone()


# ---------- телефон ----------


def early(body: dict | None) -> tuple[int, dict] | None:
    """Отказ, для которого база не нужна; None — можно принимать."""
    if body is None or not plicuri.id_ok(body.get("id")) or not plicuri.kid_ok(body.get("kid")):
        return phones.refuse("unknown")
    ct = body.get("ct")
    if isinstance(ct, str) and len(ct) > (plicuri.CT_CAP[plicuri.REZERVARE] * 4 + 2) // 3:
        return phones.refuse("too_big")
    return None if plicuri.sealed(plicuri.REZERVARE, body.get("enc"), ct) else phones.refuse("unknown")


def submit(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """Посылка, прошедшая `early`: бронь или отмена — внутри шифровки, сервер их не различает."""
    phone = phones.pick(phones.mine(con, secret, now), body.get("phone"))
    if phone is None:
        return phones.fara(con, body.get("phone"))
    if phones.over(_sent, phone["id"], PER_HOUR):
        return phones.refuse("slow_down")
    phones.note(_sent, phone["id"])
    old = con.execute("SELECT * FROM app_in WHERE id=?", (body["id"],)).fetchone()
    if old is not None:
        return _again(old, phone, body, now)
    why = phones.problem(con, phone, now)
    # с закрытого iPhone сервер верит слову страницы «это отмена»: проверить его он не может
    if why and not (why == "ios_off" and body.get("anulare") is True):
        return phones.refuse(why)
    if body["kid"] != phone["kid"]:
        return phones.refuse("key_changed")
    if con.execute("SELECT count(*) FROM app_in WHERE phone_id=? AND kind=? AND st=?",
                   (phone["id"], plicuri.REZERVARE, WAIT)).fetchone()[0] >= OPEN_MAX:
        return phones.refuse("slow_down")
    con.execute("INSERT INTO app_in(id, clinic_id, kind, v, kid, phone_id, enc, ct, at) VALUES(?,?,?,1,?,?,?,?,?)",
                (body["id"], phone["clinic_id"], plicuri.REZERVARE, body["kid"], phone["id"], body["enc"], body["ct"], phones.ts(now)))
    return 200, {"ok": True, "st": WAIT}


def _again(old: sqlite3.Row, phone: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Повтор того же номера — та же посылка и её состояние; после ответа шифровки нет, сверять уже не с чем."""
    if (old["kind"], old["phone_id"]) != (plicuri.REZERVARE, phone["id"]):
        return phones.refuse("id_taken")
    if old["ct"] and (old["kid"], old["enc"], old["ct"]) != (body["kid"], body["enc"], body["ct"]):
        return phones.refuse("id_taken")
    return 200, {"ok": True, "st": state(old, now) or LATE}


def drop(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """Отказаться от посылки, пока её не забрали; забранную отменяет только новая посылка."""
    ids = [r["id"] for r in phones.mine(con, secret, now)]
    if not ids:
        return phones.fara(con, body.get("phone"))
    row = _owned(con, body.get("id"), ids)
    st = state(row, now) if row is not None else ""
    if st in (TAKEN, ANSWERED):
        return phones.refuse("already_taken")
    if st == WAIT:
        _shut(con, row, DROPPED, now)
    return phones.OK


def seen(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """Телефон показал эти исходы: строки больше не нужны."""
    mine, ids = [r["id"] for r in phones.mine(con, secret, now)], body.get("ids")
    if not mine:
        return phones.fara(con, body.get("phone"))
    if not isinstance(ids, list) or len(ids) > SEEN_MAX:
        return phones.refuse("unknown")
    for row in filter(None, (_owned(con, i, mine) for i in ids)):
        if state(row, now) not in (WAIT, TAKEN):
            con.execute("DELETE FROM app_in WHERE seq=?", (row["seq"],))
    return phones.OK


def _owned(con: sqlite3.Connection, id, mine: list[str]) -> sqlite3.Row | None:
    """Посылка одного из телефонов этой куки; чужая и стёртая — одно и то же None."""
    return next((r for p in mine if (r := _row(con, "phone_id", id, p)) is not None), None) if plicuri.id_ok(id) else None


def _shut(con: sqlite3.Connection, row: sqlite3.Row, st: str, since: datetime) -> None:
    con.execute("UPDATE app_in SET st=?, enc='', ct='', answered_at=? WHERE seq=?", (st, phones.ts(since), row["seq"]))


def view(con: sqlite3.Connection, secret: str, pid: str, have: int, now: datetime) -> tuple[int, dict]:
    """Экран телефона: его клиники и, для выбранной, часы новее `have`, связь компьютера и посылки с ответами."""
    rows = phones.mine(con, secret, now)
    if not rows:
        return phones.fara(con, pid)
    row = phones.pick(rows, pid) if pid else rows[0]
    out = {"ok": True, "now": phones.ts(now), "push_key": push.public_key(), "phones": [_brief(con, r, now) for r in rows], "cur": None}
    if row is None:
        return 200, out
    why = next(p["why"] for p in out["phones"] if p["id"] == row["id"])
    snap = phones.snap_of(con, row["id"], now) if why in phones.HOURS else None
    contact = fleet.last_seen(con, row["clinic_id"])
    items = [(r, st) for r in con.execute("SELECT * FROM app_in WHERE phone_id=? AND kind=? ORDER BY seq",
                                          (row["id"], plicuri.REZERVARE)) if (st := state(r, now))]
    out["cur"] = {
        "id": row["id"], "tel": _tel(con, row["clinic_id"]), "seen": phones.ts(contact) if contact else None,
        "push": bool(row["endpoint"]),
        "ore": ({"seq": snap["seq"], "ok_at": snap["ok_at"],
                 **({"enc": snap["enc"], "ct": snap["ct"]} if snap["seq"] != have else {})} if snap is not None else None),
        "items": [{"id": r["id"], "st": st, "at": r["at"], **({"enc": r["a_enc"], "ct": r["a_ct"]} if st == ANSWERED else {}),
                   **({"taken": True} if st == LATE and r["taken_at"] else {})}
                  for r, st in items]}
    return 200, out


def _brief(con: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> dict:
    name = con.execute("SELECT name FROM clinics WHERE id=?", (row["clinic_id"],)).fetchone()["name"]
    fresh = con.execute("SELECT count(*) FROM app_in WHERE phone_id=? AND kind=? AND st=?",
                        (row["id"], plicuri.REZERVARE, ANSWERED)).fetchone()[0]
    return {"id": row["id"], "clinic": row["clinic_id"], "name": name, "role": row["role"], "kid": row["kid"],
            "why": phones.problem(con, row, now), "new": fresh}


def _tel(con: sqlite3.Connection, clinic_id: str) -> str:
    """Телефон клиники для «Sună la recepție»: из карточки, нет её — из реквизитов."""
    crd = catalog.card(con, clinic_id)
    return (crd["phone"] if crd is not None else "") or con.execute("SELECT phone FROM clinics WHERE id=?", (clinic_id,)).fetchone()["phone"]


# ---------- программа ----------


def _elsewhere(con: sqlite3.Connection, clinic: sqlite3.Row, data: dict, now: datetime) -> None:
    """Отказ новому компьютеру говорит и о бронях: иначе у клиники без видимых заявок негде нажать «перенести»."""
    if phones.ON and data.get("code") == "key_elsewhere":
        data["rez"] = phones.mode(con, clinic, now)


def put_key(con: sqlite3.Connection, clinic: sqlite3.Row, device: str, body: dict, now: datetime, cereri: dict) -> tuple[int, dict]:
    """`plicuri.put_key`; с новым ключом телефоны прежнего ждут подключения заново, их посылки никто не прочтёт."""
    got = plicuri.put_key(con, clinic, device, body, now, cereri)
    if got[0] == 200:
        phones.rekey(con, clinic["id"], body["kid"], now)
        for r in con.execute("SELECT * FROM app_in WHERE clinic_id=? AND kind=? AND st=? AND kid<>?",
                             (clinic["id"], plicuri.REZERVARE, WAIT, body["kid"])).fetchall():
            _late(con, r, now)
    _elsewhere(con, clinic, got[1], now)
    return got


def take(con: sqlite3.Connection, clinic: sqlite3.Row, device: str, body: dict, now: datetime, cereri: dict) -> tuple[int, dict]:
    """`plicuri.take` и то, что программа показывает о телефонах: их состояния и что разрешает тариф."""
    status, data = plicuri.take(con, clinic, device, body, now, cereri)
    if status == 200 and phones.ON:
        key = plicuri.key_of(con, clinic["id"], None)
        data["rez"] = phones.mode(con, clinic, now)
        data["phones"] = phones.listed(con, clinic["id"], key["kid"], now) if key is not None else []
        data["copie"] = copii.fata(con, clinic, now)
    _elsewhere(con, clinic, data, now)
    return status, data


def answers(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Ответы программы вперемешку: `res` — брони, `st` — заявки пациентов."""
    items = body.get("items")
    ours = [a for a in items if isinstance(a, dict) and "res" in a] if phones.ON and isinstance(items, list) else []
    if not ours:
        return plicuri.answers(con, clinic, body, now)
    if len(items) > plicuri.ANSWER_MAX or not all(
            plicuri.id_ok(a.get("id")) and isinstance(a["res"], str) and a["res"] in RES
            and plicuri.sealed(plicuri.RASPUNS, a.get("enc"), a.get("ct")) for a in ours):
        return plicuri.answer("bad_json")
    status, data = plicuri.answers(con, clinic, {"items": [a for a in items if a not in ours]}, now)
    if status == 200:
        for a in ours:
            data["done" if _answer(con, clinic, a, now) else "gone"].append(a["id"])
    return status, data


def _answer(con: sqlite3.Connection, clinic: sqlite3.Row, a: dict, now: datetime) -> bool:
    """Ответ на одну посылку; опоздавший после срока тоже нужен: бронь могла встать. Повтор ничего не меняет."""
    row = _row(con, "clinic_id", a["id"], clinic["id"])
    if row is None or not row["taken_at"] or not state(row, now):
        return False
    if row["st"] != ANSWERED:
        con.execute("UPDATE app_in SET st=?, res=?, enc='', ct='', a_enc=?, a_ct=?, answered_at=? WHERE seq=?",
                    (ANSWERED, a["res"], a["enc"], a["ct"], phones.ts(now), row["seq"]))
        if RES[a["res"]]:
            _ring(con, row, RES[a["res"]])
    return True


def _ring(con: sqlite3.Connection, row: sqlite3.Row, case: str) -> None:
    phone = con.execute("SELECT * FROM phones WHERE id=? AND off_at IS NULL", (row["phone_id"],)).fetchone()
    if phone is not None:
        push.ring(con, phone, case, row["id"])


# ---------- сроки ----------


def _late(con: sqlite3.Connection, row: sqlite3.Row, since: datetime) -> None:
    # забранная без ответа могла встать в журнал: «ничего не забронировано» о ней сказать нельзя
    if not row["taken_at"]:
        _ring(con, row, "rez_late")
    _shut(con, row, LATE, since)


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Стереть то, чей срок вышел (в транзакции вызывающего); границы те же, что у `state`."""
    for r in con.execute("SELECT * FROM app_in WHERE kind=? AND st=? AND at<=?",
                         (plicuri.REZERVARE, WAIT, phones.ts(now - plicuri.REZ_FOR))).fetchall():
        _late(con, r, db.parse_ts(r["at"]) + plicuri.REZ_FOR)
    n = con.execute("DELETE FROM app_in WHERE kind=? AND st<>? AND answered_at<=?",
                    (plicuri.REZERVARE, WAIT, phones.ts(now - KEEP_FOR))).rowcount
    return n + phones.purge(con, now)
