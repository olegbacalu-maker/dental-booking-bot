"""Заявка пациента: приём шифровки с телефона, пределы против мусора, состояние, уведомление клиники и числа."""
# содержимое заявки сервер не видит и не ищет: в базе, ответах и журнале — только номер, состояние и время
from __future__ import annotations

import hmac
import re
import sqlite3
import time
from datetime import datetime, timedelta

from . import auth, catalog, db, plicuri, plink, push, sms, trial

BODY_MAX = 8 * 1024
MARK = "cerere"                 # вид подписи формы (auth.form_mark)
DAY = timedelta(hours=24)
PER_CLINIC, PER_DAY = 1, 3      # заявок с устройства за сутки: в одну клинику и всего
SENT_PER_HOUR, TRIES_PER_HOUR = 10, 60      # с одного адреса: принятых и любых
PUSH_EVERY = timedelta(minutes=10)
SRC = ("app", "qr", "site")
SWITCHED = {True: "cereri_on", False: "cereri_off"}     # код сообщения кабинета и строка журнала
_DEV = re.compile(r"[A-Za-z0-9_-]{22}")

HTTP = {"cereri_off": 409, "one_a_day": 429, "day_limit": 429, "blocked": 403, "key_changed": 409, "form_old": 409,
        "too_big": 413, "slow_down": 429, "unknown": 400, "gone": 404}


def refuse(code: str, **extra) -> tuple[int, dict]:
    return HTTP[code], {"ok": False, "code": code, **extra}


# ---------- пределы по адресу: только память процесса ----------

_sent: dict[str, list[float]] = {}
_tries: dict[str, list[float]] = {}
_swept = [0.0]


def _over(hits: dict[str, list[float]], ip: str, most: int) -> bool:
    now = time.time()
    if now - _swept[0] > 60:
        for d in (_sent, _tries):
            for k in [k for k, v in list(d.items()) if not v or now - v[-1] >= 3600]:
                d.pop(k, None)
        _swept[0] = now
    return sum(now - t < 3600 for t in hits.get(trial.bucket(ip), ())) >= most


def _note(hits: dict[str, list[float]], ip: str) -> None:
    now, key = time.time(), trial.bucket(ip)
    hits[key] = [*(t for t in hits.get(key, ()) if now - t < 3600), now]


# ---------- форма ----------


def mark(code: str, now: datetime) -> str:
    return auth.form_mark(MARK, code, int(now.timestamp() // 86400))


def mark_ok(code: str, given, now: datetime) -> bool:
    """Подпись этих суток или прошлых: страницу открыли до полуночи, отправили после."""
    return (isinstance(given, str) and given.isascii()
            and any(hmac.compare_digest(given, mark(code, now - timedelta(days=d))) for d in (0, 1)))


def target(con: sqlite3.Connection, code: str, now: datetime) -> dict | None:
    """Клиника, которой можно отправить заявку: {clinic, name, kid, pk}; None — не принимает, причину не называем."""
    row = catalog.row_of(con, code)
    if row is None or not catalog.takes(con, row, now):
        return None
    key = plicuri.key_of(con, row["id"])
    return {"clinic": row["id"], "name": row["name"], "kid": key["kid"], "pk": key["pk"]}


# ---------- приём ----------


def early(body: dict | None, ip: str, now: datetime) -> tuple[int, dict] | None:
    """Отказ, для которого база не нужна: вид посылки, подпись формы, частота; None — можно принимать."""
    if _over(_tries, ip, TRIES_PER_HOUR):
        return refuse("slow_down")
    _note(_tries, ip)
    if body is None:
        return refuse("unknown")
    dev, ct = body.get("dev"), body.get("ct")
    # `web` — поле-ловушка: человек его не видит
    if body.get("web") or not (isinstance(body.get("clinica"), str) and body["clinica"].isascii()
                               and isinstance(dev, str) and _DEV.fullmatch(dev) and plicuri.id_ok(body.get("id")) and plicuri.kid_ok(body.get("kid"))):
        return refuse("unknown")
    if isinstance(ct, str) and len(ct) > (plicuri.CT_CAP[plicuri.CERERE] * 4 + 2) // 3:
        return refuse("too_big")
    if not plicuri.sealed(plicuri.CERERE, body.get("enc"), ct):
        return refuse("unknown")
    return None if mark_ok(plink.norm(body["clinica"]), body.get("form"), now) else refuse("form_old")


def submit(con: sqlite3.Connection, body: dict, ip: str, now: datetime) -> tuple[int, dict]:
    """Заявка, прошедшая `early` (в транзакции immediate вызывающего) → (HTTP, ответ)."""
    dev, id, kid = body["dev"], body["id"], body["kid"]
    to = target(con, body["clinica"], now)
    old = con.execute("SELECT * FROM app_in WHERE id=?", (id,)).fetchone()
    if old is not None:
        return _again(con, old, to, dev, body, now)
    if to is None:
        return refuse("cereri_off")
    if con.execute("SELECT 1 FROM app_blocks WHERE clinic_id=? AND dev=? AND until>?",
                   (to["clinic"], dev, now.strftime(db.TS))).fetchone():
        return refuse("blocked")
    if to["kid"] != kid:
        return refuse("key_changed", kid=to["kid"], pk=to["pk"])
    # непрочитанную просят отправить заново, по закрытой отказом клиника не позвонит: её предела они не занимают
    here, total = con.execute(
        "SELECT count(CASE WHEN clinic_id=? AND st<>? THEN 1 END), count(*) FROM app_in WHERE dev=? AND kind=? AND at>? AND st<>?",
        (to["clinic"], plicuri.CLOSED, dev, plicuri.CERERE, (now - DAY).strftime(db.TS), plicuri.UNREAD)).fetchone()
    if here >= PER_CLINIC:
        return refuse("one_a_day")
    if total >= PER_DAY:
        return refuse("day_limit")
    if _over(_sent, ip, SENT_PER_HOUR):
        return refuse("slow_down")
    src = body.get("src") if body.get("src") in SRC else SRC[0]
    con.execute("INSERT INTO app_in(id, clinic_id, kind, v, kid, dev, src, enc, ct, at) VALUES(?,?,?,1,?,?,?,?,?,?)",
                (id, to["clinic"], plicuri.CERERE, kid, dev, src, body["enc"], body["ct"], now.strftime(db.TS)))
    _note(_sent, ip)
    if src == "qr":
        con.execute("INSERT INTO qr_stats(clinic_id, month, cereri) VALUES(?,?,1) "
                    "ON CONFLICT(clinic_id, month) DO UPDATE SET cereri=cereri+1",
                    (to["clinic"], f"{sms.local(now):%Y-%m}"))
    announce(con, to["clinic"], now)
    return 200, {"ok": True, "st": plicuri.WAIT}


def _again(con: sqlite3.Connection, old: sqlite3.Row, to: dict | None, dev: str, body: dict, now: datetime) -> tuple[int, dict]:
    """Повтор с тем же номером — та же заявка и её состояние; поля можно поправить, пока программа её не забрала."""
    if (old["dev"], old["kind"]) != (dev, plicuri.CERERE) or (to is not None and old["clinic_id"] != to["clinic"]):
        return refuse("unknown")
    if (to is not None and old["st"] == plicuri.WAIT and old["taken_at"] is None and old["kid"] == to["kid"] == body["kid"]):
        con.execute("UPDATE app_in SET enc=?, ct=? WHERE seq=?", (body["enc"], body["ct"], old["seq"]))
    return state(con, old["id"], now)


def state(con: sqlite3.Connection, id: str, now: datetime) -> tuple[int, dict]:
    """Состояние для телефона пациента; чужой, стёртый и свободный номер отвечают одинаково."""
    row = (con.execute("SELECT * FROM app_in WHERE id=? AND kind=?", (id, plicuri.CERERE)).fetchone()
           if plicuri.id_ok(id) else None)
    st = plicuri.state(row, now) if row is not None else ""
    return (200, {"ok": True, "st": st}) if st else refuse("gone")


# ---------- клиника ----------


def switch(con: sqlite3.Connection, clinic_id: str, on: bool, who: str) -> str:
    """Переключатель кабинета → код сообщения; '' — сказать нечего. Галочка уведомлений — только в первый раз."""
    crd = catalog.card(con, clinic_id)
    if crd is None or bool(crd["cereri_on"]) == on:
        return ""
    con.execute("UPDATE clinic_cards SET cereri_on=? WHERE clinic_id=?", (int(on), clinic_id))
    if on and not crd["cereri_push_at"]:
        push.add_choice(con, clinic_id, "cereri")
        con.execute("UPDATE clinic_cards SET cereri_push_at=? WHERE clinic_id=?", (db.now_iso(), clinic_id))
    code = SWITCHED[on]
    db.audit(con, who, code, clinic_id, "")
    # без ключа программа прежняя: экрана «Cereri», который просит проверить сообщение, в ней нет
    return code if not on or plicuri.key_of(con, clinic_id) is not None else ""


def mode(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict:
    """Программе: открыт ли раздел (карточка видна пациентам) и включила ли клиника заявки."""
    crd = catalog.card(con, clinic["id"])
    return {"visible": not catalog.hidden(con, clinic, now), "on": crd is not None and bool(crd["cereri_on"])}


def announce(con: sqlite3.Connection, clinic_id: str, now: datetime, late: bool = False) -> int:
    """«Cerere nouă» телефонам кабинета, не чаще раза в PUSH_EVERY; `late` — ежечасный проход о пришедших следом."""
    last = con.execute("SELECT max(CAST(key AS INTEGER)) AS seq, max(created_at) AS at FROM push_out "
                       "WHERE clinic_id=? AND kind=?", (clinic_id, plicuri.CERERE)).fetchone()
    if last["at"] is None:
        if late:
            return 0
    elif now - db.parse_ts(last["at"]) < PUSH_EVERY:
        return 0
    top, n = con.execute("SELECT max(seq), count(*) FROM app_in WHERE clinic_id=? AND kind=? AND st IN (?,?) AND seq>?",
                         (clinic_id, plicuri.CERERE, plicuri.WAIT, plicuri.OPEN, last["seq"] or 0)).fetchone()
    if not n:
        return 0
    if n == 1 or last["at"] is None:        # первое уведомление о прежних заявках не говорит
        return push.event(con, clinic_id, plicuri.CERERE, str(top), "cerere", "clinica")
    return push.event(con, clinic_id, plicuri.CERERE, str(top), "cerere_n", "clinica", n=n)


def hourly(con: sqlite3.Connection, now: datetime) -> int:
    """Чистка по срокам и уведомления о заявках, пришедших следом (в транзакции вызывающего) → сколько строк стёрто."""
    n = plicuri.purge(con, now)
    for (cid,) in con.execute("SELECT DISTINCT clinic_id FROM app_in WHERE kind=? AND st IN (?,?) AND at>?",
                              (plicuri.CERERE, plicuri.WAIT, plicuri.OPEN, (now - DAY).strftime(db.TS))).fetchall():
        announce(con, cid, now, late=True)
    return n


def numbers(con: sqlite3.Connection, now: datetime, clinic_id: str = "") -> list[dict]:
    """Админке — только числа: сегодня по Кишинёву, за 30 дней, ждут программу и сколько дней ждёт самая старая."""
    day = sms.local(now).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(now.tzinfo)
    rows = con.execute(
        "SELECT clinic_id, count(CASE WHEN at>=? THEN 1 END) AS today, count(*) AS month, "
        "count(CASE WHEN st=? AND at>? THEN 1 END) AS waits, min(CASE WHEN st=? AND at>? THEN at END) AS oldest "
        "FROM app_in WHERE kind=? AND at>=?" + (" AND clinic_id=?" if clinic_id else "") + " GROUP BY clinic_id",
        (day.strftime(db.TS), plicuri.WAIT, (now - plicuri.WAIT_FOR).strftime(db.TS), plicuri.WAIT,
         (now - plicuri.WAIT_FOR).strftime(db.TS), plicuri.CERERE, (now - timedelta(days=30)).strftime(db.TS),
         *([clinic_id] if clinic_id else []))).fetchall()
    return [{"clinic_id": r["clinic_id"], "today": r["today"], "month": r["month"], "waits": r["waits"],
             "days": (now - db.parse_ts(r["oldest"])).days if r["oldest"] else 0} for r in rows]


def board(con: sqlite3.Connection, now: datetime) -> dict | None:
    """Стоп-кран и числа по клиникам для списка клиник; раздел закрыт — None."""
    if not catalog.ON:
        return None
    names = dict(con.execute("SELECT id, name FROM clinics").fetchall())
    rows = sorted(numbers(con, now), key=lambda r: (-r["today"], -r["month"], names.get(r["clinic_id"], "")))
    at = con.execute("SELECT at FROM offer_stops WHERE which=?", (plicuri.STOP,)).fetchone()
    return {"stop": at["at"] if at else None, "rows": [{**r, "name": names.get(r["clinic_id"], "")} for r in rows]}


def moves(con: sqlite3.Connection, clinic_id: str, now: datetime) -> int:
    """Сколько раз за неделю ключ заявок сменил компьютер."""
    return con.execute("SELECT count(*) FROM audit WHERE clinic_id=? AND what=? AND at>?",
                       (clinic_id, plicuri.KEY_MOVED, (now - timedelta(days=7)).strftime(db.TS))).fetchone()[0]
