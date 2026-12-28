"""Конверты приложения `/v1/app/*`: ключ клиники, посылки к программе, её ответы, сроки; прочесть посылку сервер не может."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.asymmetric import ec
from starlette.requests import ClientDisconnect

from . import archive, db, revoke

log = logging.getLogger("cloud.plicuri")

CERERE, REZERVARE = "cerere", "rezervare"
KINDS = (CERERE, REZERVARE)
RASPUNS, ORE = "raspuns", "ore"         # шифрует программа, вскрывает телефон брони
CT_CAP = {CERERE: 1536, REZERVARE: 1024, RASPUNS: 1024, ORE: 65536}     # байт шифровки с меткой
ENC_LEN = 65
TAG_LEN = 16
BODY_MAX = 64 * 1024
TAKE_MAX, ANSWER_MAX = 20, 50
ID_RE = re.compile(r"[A-Za-z0-9_-]{22}")
KID_RE = re.compile(r"k_[0-9a-f]{12}")
_B64 = re.compile(r"[A-Za-z0-9_-]+")

WAIT, OPEN, BOOKED, CLOSED, UNREAD, EXPIRED = "wait", "open", "booked", "closed", "unread", "expired"
FALS = "fals"                   # закрыта и держит запрет устройства; телефону и программе это `closed`
ANSWERS = (OPEN, BOOKED, CLOSED, UNREAD)
SHUT = (BOOKED, CLOSED, UNREAD, EXPIRED, FALS)
WAIT_FOR, OPEN_FOR, SHUT_FOR, BLOCK_FOR = (timedelta(days=n) for n in (14, 90, 30, 90))
REZ_FOR = timedelta(days=3)     # бронь ждёт программу и ответ — показа на телефоне

STOP = "cereri"                 # строка общего крана в `offer_stops`
KEY_MOVED = "app_key"           # строка журнала: ключ заявок сменил компьютер

CODES = {
    "bad_json": (400, "Cererea nu a putut fi citită — actualizați programul."),
    "bad_key": (400, "Cheia clinicii nu este recunoscută."),
    "key_elsewhere": (409, "Cererile vin pe alt calculator al clinicii."),
    "revoked": (403, "Licența clinicii nu este activă."),
    "too_big": (413, "Mesajul este prea mare."),
}


def answer(code: str) -> tuple[int, dict]:
    http, text = CODES[code]
    return http, {"ok": False, "code": code, "text": text}


# ---------- проверки ----------


def unb64(text, most: int) -> bytes | None:
    """Строгий base64url без `=`; лишний знак, ненулевой хвост или больше `most` байт — None."""
    if not isinstance(text, str) or len(text) > (most * 4 + 2) // 3 or not _B64.fullmatch(text) or len(text) % 4 == 1:
        return None
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    return raw if base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") == text else None


def point(text) -> bytes | None:
    raw = unb64(text, ENC_LEN)
    return raw if raw is not None and len(raw) == ENC_LEN and raw[0] == 4 else None


def key_ok(kid, pk) -> bool:
    """Открытый ключ — точка P-256, а его номер вычислен из него самого."""
    raw = point(pk)
    if raw is None or kid != "k_" + hashlib.sha256(raw).hexdigest()[:12]:
        return False
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    except ValueError:
        return False
    return True


def sealed(kind: str, enc, ct) -> bool:
    raw = unb64(ct, CT_CAP[kind])
    return point(enc) is not None and raw is not None and len(raw) > TAG_LEN


def _is(pattern: re.Pattern, raw) -> bool:
    return isinstance(raw, str) and pattern.fullmatch(raw) is not None


def id_ok(raw) -> bool:
    return _is(ID_RE, raw)


def kid_ok(raw) -> bool:
    return _is(KID_RE, raw)


# ---------- сроки ----------


def _ts(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime(db.TS)


def state(row: sqlite3.Row, now: datetime) -> str:
    """Состояние заявки на эту минуту; '' — срок строки вышел, сервер о ней уже не говорит."""
    st, since = row["st"], db.parse_ts(row["at"])
    if st == OPEN:
        return OPEN if now - since < OPEN_FOR else ""
    if st == WAIT:
        if now - since < WAIT_FOR:
            return WAIT
        st, since = EXPIRED, since + WAIT_FOR
    else:
        st, since = CLOSED if st == FALS else st, db.parse_ts(row["answered_at"])
    return st if now - since < SHUT_FOR else ""


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Стереть то, чей срок вышел (в транзакции вызывающего) → сколько строк; те же границы, что у `state`."""
    con.execute("UPDATE app_in SET st=?, enc='', ct='', answered_at=strftime('%Y-%m-%dT%H:%M:%SZ', at, ?) "
                "WHERE kind=? AND st=? AND at<=?",
                (EXPIRED, f"+{WAIT_FOR.days} days", CERERE, WAIT, _ts(now - WAIT_FOR)))
    n = con.execute("DELETE FROM app_in WHERE kind=? AND st=? AND at<=?", (CERERE, OPEN, _ts(now - OPEN_FOR))).rowcount
    n += con.execute(f"DELETE FROM app_in WHERE kind=? AND st IN ({','.join('?' * len(SHUT))}) AND answered_at<=?",
                     (CERERE, *SHUT, _ts(now - SHUT_FOR))).rowcount
    con.execute("DELETE FROM app_blocks WHERE until<=?", (_ts(now),))
    return n


# ---------- программа ----------


def key_of(con: sqlite3.Connection, clinic_id: str, kind: str | None = CERERE) -> sqlite3.Row | None:
    """Ключ, которым сейчас шифруют посылки этого вида; `kind=None` — ключ клиники, что бы программа ни понимала."""
    row = con.execute("SELECT * FROM app_keys WHERE clinic_id=?", (clinic_id,)).fetchone()
    return row if row is not None and (kind is None or kind in row["kinds"].split()) else None


def stops(con: sqlite3.Connection, clinic_id: str) -> tuple[str | None, str | None]:
    """Стоп-кран заявок, время остановки: (общий, клиники); пусто — работает."""
    row = con.execute("SELECT (SELECT at FROM offer_stops WHERE which=?), (SELECT cereri_stop_at FROM clinic_cards "
                      "WHERE clinic_id=?)", (STOP, clinic_id)).fetchone()
    return row[0], row[1]


def set_stop(con: sqlite3.Connection, clinic_id: str | None, on: bool, who: str) -> None:
    """Остановить приём заявок или снова открыть; без клиники — общий кран. Повтор время не сдвигает."""
    if clinic_id is None:
        if on:
            con.execute("INSERT INTO offer_stops(which, at) VALUES(?,?) ON CONFLICT(which) DO NOTHING", (STOP, db.now_iso()))
        else:
            con.execute("DELETE FROM offer_stops WHERE which=?", (STOP,))
    else:
        con.execute("UPDATE clinic_cards SET cereri_stop_at=" + ("COALESCE(cereri_stop_at, ?)" if on else "?")
                    + " WHERE clinic_id=?", (db.now_iso() if on else None, clinic_id))
    db.audit(con, who, "cereri_stop" if on else "cereri_start", clinic_id, "" if clinic_id else "все клиники")


def _off(clinic: sqlite3.Row) -> bool:
    return archive.is_archived(clinic) or revoke.is_revoked(clinic)


def _kinds(raw) -> list[str] | None:
    """Знакомые серверу виды; незнакомое слово новой программы — не ошибка."""
    if not isinstance(raw, list) or len(raw) > 20 or not all(isinstance(k, str) for k in raw):
        return None
    return [k for k in KINDS if k in raw]


def _elsewhere(cereri: dict) -> tuple[int, dict]:
    """Ключ на другом компьютере: по `cereri` этот узнаёт, что раздел открыт, и предлагает принимать заявки у себя."""
    http, data = answer("key_elsewhere")
    return http, {**data, "cereri": cereri}


def put_key(con: sqlite3.Connection, clinic: sqlite3.Row, device: str, body: dict, now: datetime,
            cereri: dict) -> tuple[int, dict]:
    """Ключ клиники живёт на одном компьютере; переезд — только по `take_over`."""
    if _off(clinic):
        return answer("revoked")
    kid, pk, kinds = body.get("kid"), body.get("pk"), _kinds(body.get("kinds"))
    if kinds is None or not key_ok(kid, pk):
        return answer("bad_key")
    cid = clinic["id"]
    old = con.execute("SELECT * FROM app_keys WHERE clinic_id=?", (cid,)).fetchone()
    if old is not None and old["kid"] != kid and old["device"] != device and body.get("take_over") is not True:
        return _elsewhere(cereri)
    if old is not None and old["device"] != device:
        db.audit(con, "program", KEY_MOVED, cid, f"{old['device'] or '—'} → {device or '—'}")
    if old is None or (old["kid"], old["kinds"], old["device"]) != (kid, " ".join(kinds), device):
        con.execute("INSERT INTO app_keys(clinic_id, kid, pk, kinds, device, at) VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(clinic_id) DO UPDATE SET kid=excluded.kid, pk=excluded.pk, kinds=excluded.kinds, "
                    "device=excluded.device, at=excluded.at", (cid, kid, pk, " ".join(kinds), device, _ts(now)))
    lost = con.execute("UPDATE app_in SET st=?, enc='', ct='', answered_at=? WHERE clinic_id=? AND kind=? AND st=? "
                       "AND kid<>? AND at>?",
                       (UNREAD, _ts(now), cid, CERERE, WAIT, kid, _ts(now - WAIT_FOR))).rowcount
    return 200, {"ok": True, "lost": lost}


def take(con: sqlite3.Connection, clinic: sqlite3.Row, device: str, body: dict, now: datetime,
         cereri: dict) -> tuple[int, dict]:
    """Посылки программе; пока ответа нет, посылка приходит снова. `cereri` — включён ли раздел у клиники."""
    if _off(clinic):
        return answer("revoked")
    kid, kinds = body.get("kid"), _kinds(body.get("kinds"))
    if kinds is None or not (kid == "" or kid_ok(kid)):
        return answer("bad_json")
    cid = clinic["id"]
    key = con.execute("SELECT * FROM app_keys WHERE clinic_id=?", (cid,)).fetchone()
    if key is not None and key["kid"] != kid and key["device"] != device:
        return _elsewhere(cereri)
    if kid and (key is None or key["kid"] != kid):
        return answer("bad_key")            # сервер этого ключа не знает: программа объявит его снова
    rows = []
    if kid and kinds:
        # не прочитанная программой посылка не должна загородить собой следующие; но отмена не обгоняет свою бронь
        rows = con.execute(f"SELECT * FROM app_in WHERE clinic_id=? AND kind IN ({','.join('?' * len(kinds))}) AND st=? "
                           "AND kid=? AND at>CASE kind WHEN ? THEN ? ELSE ? END ORDER BY taken_at IS NOT NULL AND NOT (kind=? AND EXISTS(SELECT 1 FROM app_in n "
                           "WHERE n.phone_id=app_in.phone_id AND n.kind=app_in.kind AND n.st=app_in.st AND n.taken_at IS NULL "
                           "AND n.seq>app_in.seq)), seq LIMIT ?",
                           (cid, *kinds, WAIT, kid, REZERVARE, _ts(now - REZ_FOR), _ts(now - WAIT_FOR), REZERVARE,
                            TAKE_MAX + 1)).fetchall()
    more, rows = len(rows) > TAKE_MAX, rows[:TAKE_MAX]
    fresh = [(_ts(now), r["seq"]) for r in rows if r["taken_at"] is None]
    if fresh:
        con.executemany("UPDATE app_in SET taken_at=? WHERE seq=?", fresh)
    return 200, {"ok": True, "more": more, "phones": [], "rez": {"on": False, "roles": [], "max": 0},
                 "cereri": cereri,
                 "items": [{"id": r["id"], "kind": r["kind"], "v": r["v"], "kid": r["kid"], "enc": r["enc"], "ct": r["ct"],
                            "phone": r["phone_id"], "at": r["at"], "src": r["src"]} for r in rows]}


def _own(con: sqlite3.Connection, clinic_id: str, id: str, now: datetime) -> sqlite3.Row | None:
    """Живая заявка этой клиники; чужая, стёртая и та, чей срок вышел, — одно и то же None."""
    row = con.execute("SELECT * FROM app_in WHERE id=? AND clinic_id=? AND kind=?", (id, clinic_id, CERERE)).fetchone()
    return row if row is not None and state(row, now) else None


def answers(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Ответы программы: состояние заявки; шифровка после первого же ответа стирается."""
    items = body.get("items")
    if (not isinstance(items, list) or len(items) > ANSWER_MAX
            or not all(isinstance(a, dict) and id_ok(a.get("id")) and a.get("st") in ANSWERS for a in items)):
        return answer("bad_json")
    done, gone = [], []
    for a in items:
        row = _own(con, clinic["id"], a["id"], now)
        if row is None:
            gone.append(a["id"])
            continue
        # повтор того же ответа срок не продлевает
        if row["st"] != a["st"] and (row["st"], a["st"]) != (FALS, CLOSED):
            con.execute("UPDATE app_in SET st=?, enc='', ct='', answered_at=? WHERE seq=?", (a["st"], _ts(now), row["seq"]))
            if row["st"] == FALS:
                _unblock(con, row)
        done.append(a["id"])
    return 200, {"ok": True, "done": done, "gone": gone}


def _unblock(con: sqlite3.Connection, row: sqlite3.Row) -> None:
    """Отметку «fals» сняли: запрет устройства снимается, если на нём нет другой такой заявки этой клиники."""
    con.execute("DELETE FROM app_blocks WHERE clinic_id=? AND dev=? AND NOT EXISTS(SELECT 1 FROM app_in n "
                "WHERE n.clinic_id=app_blocks.clinic_id AND n.dev=app_blocks.dev AND n.st=?)",
                (row["clinic_id"], row["dev"], FALS))


def block(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """«Fals»: устройство этой заявки закрыто для клиники; заявки уже нет — закрывать нечего, это не ошибка."""
    if not id_ok(body.get("id")):
        return answer("bad_json")
    row = _own(con, clinic["id"], body["id"], now)
    if row is not None and row["dev"]:
        con.execute("INSERT INTO app_blocks(clinic_id, dev, until) VALUES(?,?,?) "
                    "ON CONFLICT(clinic_id, dev) DO UPDATE SET until=excluded.until",
                    (clinic["id"], row["dev"], _ts(now + BLOCK_FOR)))
        con.execute("UPDATE app_in SET st=?, enc='', ct='', answered_at=? WHERE seq=? AND st<>?",
                    (FALS, _ts(now), row["seq"], FALS))
    return 200, {"ok": True}


async def read(request, most: int) -> bytes | None:
    """Тело запроса; больше `most` байт — None, а не обрезка; связь оборвалась — пусто: обрезок не разбирается."""
    raw = b""
    try:
        async for part in request.stream():
            raw += part
            if len(raw) > most:
                return None
    except ClientDisconnect:
        log.warning("body cut: %s", request.url.path)
        return b""
    return raw


def body_of(raw: bytes) -> dict | None:
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return body if isinstance(body, dict) else None
