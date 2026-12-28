"""Телефоны сотрудников: подключение кодом с компьютера, чья это кука, кто работает по тарифу, отключение, снимок занятых часов."""
# телефон в журнал клиники пускает программа, а не сервер: ключ телефона она берёт из своей таблицы; сервер носит
# открытые части обмена и умеет телефон только отнять
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import archive, config, db, jumatati, license, oameni, plicuri, pwa, revoke, trial

ON = False                      # брони с телефона открыты; включать не раньше catalog.ON: страницы `/app` под ним
IOS_REZ = False                 # подключение и новая бронь с iPhone и iPad
IOS = ("iPhone", "iPad")        # подписи `pwa.label`

PREFIX = "t_"
PAGE = "/app/leaga#"            # код после `#`: в журнал сервера он не попадает
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LEN = 8
LINK_FOR = timedelta(minutes=10)
LINKS_MAX = 30                  # попыток клиники, чей срок ещё не вышел
TRIES_PER_HOUR = 20             # неверных кодов с одного адреса
IDLE_FOR = oameni.IDLE_FOR
PIN_FOR = timedelta(minutes=10)     # без PIN телефон живёт столько
MUTAT_FOR = timedelta(days=14)      # приём переехал на другой компьютер: половина ждёт, чтобы открыть неотправленное
SNAP_FOR = timedelta(hours=24)
LOOK_FOR = timedelta(minutes=10)
OFF_KEEP = timedelta(days=365)  # строка отключённого: телефон, найденный через полгода, обязан узнать, что отключён
LIST_MAX = 50                   # строк, которые читает программа
SEQ_MAX = 2 ** 53 - 1
SNAP_BODY = 96 * 1024
BODY_MAX = 8 * 1024

WAIT, SENT, NONCE, COMPARE, DONE, REFUSED = "wait", "sent", "nonce", "compare", "done", "refused"
PHONE_ON, PHONE_OVER, PHONE_OFF = "on", "over", "off"

CONT, TELEFON, PIN, VECHI, PROGRAM = "cont", "telefon", "pin", "vechi", "program"     # чем отключён: от этого зависит, менять ли ключи

LINKED, UNLINKED = "rez_phone_on", "rez_phone_off"      # строки журнала

HTTP = {"phone_off": 401, "rez_off": 403, "ios_off": 403, "rez_limit": 403, "license_off": 403, "key_changed": 409,
        "old_program": 409, "id_taken": 409, "already_taken": 409, "too_big": 413, "slow_down": 429, "unknown": 400,
        "bad_code": 404, "bad_step": 409, "seq_old": 409, "gone": 404, "prea_multi": 403, "prea_multe_telefoane": 403,
        "phone_lipsa": 401, "se_verifica": 503, "half_gone": 410, "pin_gresit": 403}
OK = (200, {"ok": True})


def refuse(code: str, **extra) -> tuple[int, dict]:
    return HTTP[code], {"ok": False, "code": code, **extra}


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def ts(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime(db.TS)


# ---------- частота: только память процесса ----------

_misses: dict[str, list[float]] = {}


def over(hits: dict[str, list[float]], key: str, most: int) -> bool:
    now = time.time()
    if len(hits) > 1000:
        for k in [k for k, v in list(hits.items()) if now - v[-1] >= 3600]:
            hits.pop(k, None)
    return sum(now - t < 3600 for t in hits.get(key, ())) >= most


def note(hits: dict[str, list[float]], key: str) -> None:
    now = time.time()
    hits[key] = [*(t for t in hits.get(key, ()) if now - t < 3600), now]


# ---------- что разрешено клинике ----------


def _sub(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()


def closed(clinic: sqlite3.Row) -> bool:
    return archive.is_archived(clinic) or revoke.is_revoked(clinic)


def licensed(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> bool:
    if closed(clinic):
        return False
    sub = _sub(con, clinic["id"])
    return sub is not None and license.state(db.parse_ts(sub["valid_until"]), sub["grace_days"] or 0, now) in ("active", "grace")


def mode(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict:
    """Программе: открыт ли раздел, слова ролей и сколько людей могут держать телефон."""
    on = ON and licensed(con, clinic, now)
    return {"on": on, "roles": list(oameni.ROLES) if on else [], "max": oameni.locuri(con, clinic["id"], now) if on else 0}


def _dead(row: sqlite3.Row, now: datetime) -> bool:
    return bool(row["off_at"]) or now - db.parse_ts(row["seen_at"]) >= IDLE_FOR


def _live(con: sqlite3.Connection, clinic_id: str, now: datetime) -> list[sqlite3.Row]:
    return [r for r in con.execute("SELECT * FROM phones WHERE clinic_id=? AND off_at IS NULL ORDER BY created_at, rowid",
                                   (clinic_id,)) if not _dead(r, now)]


def places(con: sqlite3.Connection, clinic_id: str, kid: str, now: datetime) -> dict[str, str]:
    """Телефоны под нынешним ключом клиники: {номер: ''} — работает, `rez_limit` — человеку не хватило места, `rez_off` — ничей."""
    # не хранится: тариф вернулся — телефоны ожили сами
    over = oameni.peste(con, clinic_id, kid, now)
    return {r["id"]: "rez_off" if not r["om"] else "rez_limit" if r["om"] in over else "" for r in oameni.vii(con, clinic_id, kid, now)}


def listed(con: sqlite3.Connection, clinic_id: str, kid: str, now: datetime) -> list[dict]:
    """Строки `take.phones`: работающие и лишние, следом недавно отключённые."""
    got, wait = places(con, clinic_id, kid, now), oameni.se_verifica(con, clinic_id)
    rows = con.execute("SELECT * FROM phones WHERE clinic_id=? AND kid=? ORDER BY off_at IS NOT NULL, off_at DESC, created_at, rowid",
                       (clinic_id, kid)).fetchall()
    if wait:        # часы захода вернувшейся базы старые: по слову «vechi» программа отключила бы живой телефон насовсем
        got = {**{r["id"]: "" for r in rows if not r["off_at"]}, **got}
    out = [{"id": r["id"], "state": PHONE_OFF if r["id"] not in got else PHONE_OVER if got[r["id"]] else PHONE_ON,
            "want": r["id"] in got and not got[r["id"]] and r["look_at"] is not None and now - db.parse_ts(r["look_at"]) < LOOK_FOR,
            **({"why": r["why"] or VECHI} if r["id"] not in got else {})} for r in rows]
    return sorted(out, key=lambda p: p["state"] == PHONE_OFF)[:LIST_MAX]


# ---------- подключение: программа ----------


def _key_problem(con: sqlite3.Connection, clinic: sqlite3.Row, kid) -> tuple[int, dict] | None:
    if closed(clinic):
        return plicuri.answer("revoked")
    key = plicuri.key_of(con, clinic["id"], None)
    return None if key is not None and key["kid"] == kid else plicuri.answer("bad_key")


def _unfinished(con: sqlite3.Connection, where: str, value: str) -> None:
    con.execute(f"UPDATE phone_links SET step=?, code_hash='' WHERE {where}=? AND step<>?", (REFUSED, value, DONE))


def link_new(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Код подключения: один телефон, одна попытка, десять минут; прежняя незаконченная попытка клиники сгорает."""
    if (no := _key_problem(con, clinic, body.get("kid"))) is not None:
        return no
    cid, role, om = clinic["id"], body.get("role"), body.get("om")
    if role not in mode(con, clinic, now)["roles"]:
        return refuse("rez_off")
    if not oameni.om_ok(om):
        return plicuri.answer("bad_json")
    if why := oameni.loc_nou(con, cid, body["kid"], om, now):
        return refuse(why)
    con.execute("DELETE FROM phone_links WHERE until<=?", (ts(now),))
    if con.execute("SELECT count(*) FROM phone_links WHERE clinic_id=?", (cid,)).fetchone()[0] >= LINKS_MAX:
        return refuse("slow_down")
    _unfinished(con, "clinic_id", cid)
    lid, code, until = secrets.token_urlsafe(16), "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN)), ts(now + LINK_FOR)
    con.execute("INSERT INTO phone_links(lid, clinic_id, code_hash, role, kid, step, until, om) VALUES(?,?,?,?,?,?,?,?)",
                (lid, cid, _hash(code), role, body["kid"], WAIT, until, om))
    return 200, {"ok": True, "lid": lid, "code": code, "url": config.TEL_URL.rstrip("/") + PAGE + code, "until": until,
                 "ios": IOS_REZ}


def _link(con: sqlite3.Connection, lid, now: datetime) -> sqlite3.Row | None:
    if not isinstance(lid, str) or not lid.isascii():
        return None
    return con.execute("SELECT * FROM phone_links WHERE lid=? AND until>?", (lid, ts(now))).fetchone()


def _link_of(con: sqlite3.Connection, clinic: sqlite3.Row, lid, now: datetime) -> sqlite3.Row | None:
    row = _link(con, lid, now)
    return row if row is not None and row["clinic_id"] == clinic["id"] else None


def link_look(con: sqlite3.Connection, clinic: sqlite3.Row, lid: str, now: datetime) -> tuple[int, dict]:
    """Что уже прислал телефон; чужая, неизвестная и просроченная попытка — один ответ."""
    row = _link_of(con, clinic, lid, now)
    if row is None:
        return refuse("gone")
    return 200, {"ok": True, **{k: row[k] for k in ("step", "label", "pk", "com", "nt")}}


def link_step(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Число программы: только после обязательства телефона и только одно."""
    row, nc = _link_of(con, clinic, body.get("lid"), now), body.get("nc")
    if row is None:
        return refuse("gone")
    if not _bytes(nc, 16):
        return plicuri.answer("bad_json")
    if row["step"] == SENT:
        con.execute("UPDATE phone_links SET step=?, nc=? WHERE lid=?", (NONCE, nc, row["lid"]))
        return OK
    return OK if row["step"] in (NONCE, COMPARE, DONE) and row["nc"] == nc else refuse("bad_step")


def link_end(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Решение директора; повтор «да» отдаёт тот же номер, «нет» после «да» телефон отнимает."""
    row, yes = _link_of(con, clinic, body.get("lid"), now), body.get("yes")
    if row is None:
        return refuse("gone")
    if yes is not True:
        if yes is not False:
            return plicuri.answer("bad_json")
        if row["phone_id"]:
            phone_off(con, clinic, {"id": row["phone_id"]}, now)
        _unfinished(con, "lid", row["lid"])
        return OK
    if row["step"] not in (COMPARE, DONE):
        return refuse("bad_step")
    if row["phone_id"]:
        return 200, {"ok": True, "phone": row["phone_id"]}
    if (no := _key_problem(con, clinic, row["kid"])) is not None:
        return no
    if not mode(con, clinic, now)["on"]:
        return refuse("rez_off")
    if why := oameni.loc_nou(con, clinic["id"], row["kid"], row["om"], now):
        return refuse(why)
    pid = PREFIX + secrets.token_hex(8)
    con.execute("UPDATE phone_links SET phone_id=? WHERE lid=?", (pid, row["lid"]))
    if row["yes_phone"]:
        _join(con, _link(con, row["lid"], now), now)
    return 200, {"ok": True, "phone": pid}


def _join(con: sqlite3.Connection, link: sqlite3.Row, now: datetime) -> None:
    """«Да» с обеих сторон: строка телефона; прежняя строка этого же телефона в этой клинике гаснет."""
    # у телефона другой клиники остаётся прежняя кука: одна кука, строка на каждую клинику
    secret = link["cookie_hash"] or link["key_hash"]
    for old in con.execute("SELECT * FROM phones WHERE clinic_id=? AND secret_hash=?", (link["clinic_id"], secret)).fetchall():
        drop(con, old, now, "program", PROGRAM)
    con.execute("INSERT INTO phones(id, clinic_id, secret_hash, role, label, kid, pk, created_at, seen_at, om) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (link["phone_id"], link["clinic_id"], secret, link["role"], link["label"], link["kid"], link["pk"], ts(now), ts(now), link["om"]))
    jumatati.creste(con)
    con.execute("UPDATE phone_links SET step=? WHERE lid=?", (DONE, link["lid"]))
    db.audit(con, "program", LINKED, link["clinic_id"], f"{link['label']}, {link['role']}")


def drop(con: sqlite3.Connection, row: sqlite3.Row, now: datetime, who: str, why: str) -> None:
    """Отключить телефон: вход, половина PIN, связка, ключ, снимок, посылки и подписка стираются; остаётся номер, по нему узнают программа и сам телефон."""
    if row["off_at"]:
        return
    con.execute("UPDATE phones SET off_at=?, secret_hash='', pk='', look_at=NULL, endpoint=NULL, p256dh=NULL, auth=NULL, "
                "why=?, chei_enc='', chei_ct='' WHERE id=?", (ts(now), why, row["id"]))
    jumatati.sterge([row["id"]])
    jumatati.creste(con)
    con.execute("DELETE FROM phone_snaps WHERE phone_id=?", (row["id"],))
    con.execute("DELETE FROM phone_out WHERE phone_id=?", (row["id"],))
    con.execute("DELETE FROM app_in WHERE phone_id=? AND kind=?", (row["id"], plicuri.REZERVARE))
    con.execute("UPDATE phone_links SET step=? WHERE phone_id=?", (REFUSED, row["id"]))
    db.audit(con, who, UNLINKED, row["clinic_id"], f"{row['label']}, {row['role']}")


def phone_off(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Программа отключает телефон; повтор, чужой и неизвестный номер — тот же успех."""
    pid = body.get("id")
    if not isinstance(pid, str) or not pid.isascii():
        return plicuri.answer("bad_json")
    row = con.execute("SELECT * FROM phones WHERE id=? AND clinic_id=?", (pid, clinic["id"])).fetchone()
    if row is not None:
        drop(con, row, now, "program", PROGRAM)
        db.after_commit(con, db.checkpoint)
    # «да» директора уже было, а телефон своего ещё не сказал: строки нет, но попытка жива
    con.execute("UPDATE phone_links SET step=? WHERE phone_id=? AND clinic_id=?", (REFUSED, pid, clinic["id"]))
    return OK


def rekey(con: sqlite3.Connection, clinic_id: str, kid: str, now: datetime) -> None:
    """Ключ клиники сменился: открытые попытки сгорают, снимки и связки прежнего ключа стираются; телефоны ждут подключения заново."""
    con.execute("UPDATE phones SET mutat_at=?, chei_enc='', chei_ct='' WHERE clinic_id=? AND kid<>? AND off_at IS NULL AND mutat_at IS NULL",
                (ts(now), clinic_id, kid))
    con.execute("UPDATE phone_links SET step=?, code_hash='' WHERE clinic_id=? AND kid<>? AND step<>?",
                (REFUSED, clinic_id, kid, DONE))
    con.execute("DELETE FROM phone_snaps WHERE clinic_id=? AND phone_id IN (SELECT id FROM phones WHERE kid<>?)", (clinic_id, kid))


# ---------- подключение: телефон ----------


def _bytes(text, n: int) -> bool:
    raw = plicuri.unb64(text, n)
    return raw is not None and len(raw) == n


def _curve(pk) -> bool:
    raw = plicuri.point(pk)
    return raw is not None and plicuri.key_ok("k_" + hashlib.sha256(raw).hexdigest()[:12], pk)


def ios(ua: str, touch) -> bool:
    return pwa.label(ua, touch if type(touch) is int else 0) in IOS


def link_start(con: sqlite3.Connection, body: dict, ua: str, cookie: str, ip: str, now: datetime) -> tuple[int, dict]:
    """Код → попытка и её секрет; неверный, истёкший и использованный код — один ответ."""
    touch, code = body.get("touch"), body.get("code")
    if not IOS_REZ and ios(ua, touch):
        return refuse("ios_off")                # до кода: им ещё подключат другой телефон
    at = trial.bucket(ip)
    if over(_misses, at, TRIES_PER_HOUR):
        return refuse("slow_down")
    code = re.sub(r"[\s-]", "", code).upper() if isinstance(code, str) and len(code) <= 40 else ""
    row = con.execute("SELECT * FROM phone_links WHERE code_hash=? AND step=? AND until>?", (_hash(code), WAIT, ts(now))).fetchone()
    clinic = con.execute("SELECT * FROM clinics WHERE id=?", (row["clinic_id"],)).fetchone() if row is not None else None
    if clinic is None or row["role"] not in mode(con, clinic, now)["roles"] or _key_problem(con, clinic, row["kid"]) is not None:
        note(_misses, at)
        return refuse("bad_code")
    key = secrets.token_urlsafe(32)
    kept = _hash(cookie) if cookie and mine(con, cookie, now) else ""
    con.execute("UPDATE phone_links SET code_hash='', key_hash=?, cookie_hash=?, label=? WHERE lid=?",
                (_hash(key), kept, pwa.label(ua, touch if type(touch) is int else 0), row["lid"]))
    ours = plicuri.key_of(con, clinic["id"], None)
    return 200, {"ok": True, "lid": row["lid"], "key": key, "clinic": clinic["id"], "name": clinic["name"], "kid": ours["kid"],
                 "pk": ours["pk"], "until": row["until"]}


def _held(con: sqlite3.Connection, lid, key, now: datetime) -> sqlite3.Row | None:
    """Попытка, начатая этим телефоном: номер без секрета ничего не открывает."""
    row = _link(con, lid, now)
    good = row is not None and row["key_hash"] and isinstance(key, str) and hmac.compare_digest(row["key_hash"], _hash(key))
    return row if good else None


def link_key(con: sqlite3.Connection, body: dict, now: datetime) -> tuple[int, dict]:
    """Открытый ключ телефона и обязательство на его число; второй раз — только те же."""
    row, pk, com = _held(con, body.get("lid"), body.get("key"), now), body.get("pk"), body.get("com")
    if row is None:
        return refuse("gone")
    if not _curve(pk) or not _bytes(com, 32):
        return refuse("unknown")
    if row["step"] == WAIT:
        con.execute("UPDATE phone_links SET step=?, pk=?, com=? WHERE lid=?", (SENT, pk, com, row["lid"]))
        return OK
    return OK if row["step"] != REFUSED and (row["pk"], row["com"]) == (pk, com) else refuse("bad_step")


def link_open(con: sqlite3.Connection, body: dict, now: datetime) -> tuple[int, dict]:
    """Число телефона: только после числа программы."""
    row, nt = _held(con, body.get("lid"), body.get("key"), now), body.get("nt")
    if row is None:
        return refuse("gone")
    if not _bytes(nt, 16):
        return refuse("unknown")
    if row["step"] == NONCE:
        con.execute("UPDATE phone_links SET step=?, nt=? WHERE lid=?", (COMPARE, nt, row["lid"]))
        return OK
    return OK if row["step"] in (COMPARE, DONE) and row["nt"] == nt else refuse("bad_step")


def link_yes(con: sqlite3.Connection, body: dict, now: datetime) -> tuple[int, dict]:
    """Решение человека на телефоне; строка телефона появляется со вторым «да»."""
    row, yes = _held(con, body.get("lid"), body.get("key"), now), body.get("yes")
    if row is None:
        return refuse("gone")
    if yes is not True:
        if row["step"] == DONE or yes is not False:
            return refuse("bad_step" if yes is False else "unknown")
        _unfinished(con, "lid", row["lid"])
        return OK
    if row["step"] == COMPARE and not row["yes_phone"]:
        con.execute("UPDATE phone_links SET yes_phone=1 WHERE lid=?", (row["lid"],))
        if row["phone_id"]:
            _join(con, row, now)
        return OK
    return OK if row["step"] in (COMPARE, DONE) else refuse("bad_step")


def link_wait(con: sqlite3.Connection, lid: str, key: str, cookie: str, now: datetime) -> tuple[int, dict, str]:
    """Телефон ждёт числа программы и решения директора → (HTTP, ответ, секрет для куки или '')."""
    row = _held(con, lid, key, now)
    if row is None:
        return *refuse("gone"), ""
    data = {"ok": True, "step": row["step"], "nc": row["nc"], "yes": bool(row["yes_phone"]), "phone": "", "clinic": row["clinic_id"]}
    if row["step"] != DONE:
        return 200, data, ""
    phone = con.execute("SELECT * FROM phones WHERE id=? AND off_at IS NULL", (row["phone_id"],)).fetchone()
    secret = next((s for s in (cookie, key) if phone is not None and s and _hash(s) == phone["secret_hash"]), "")
    if not secret:
        return *refuse("phone_off"), ""
    return 200, {**data, "phone": phone["id"]}, secret


# ---------- вход телефона ----------


def mine(con: sqlite3.Connection, secret: str, now: datetime) -> list[sqlite3.Row]:
    """Живые строки этого телефона, по одной на клинику."""
    if not secret:
        return []
    rows = con.execute("SELECT * FROM phones WHERE secret_hash=? AND off_at IS NULL ORDER BY created_at, rowid",
                       (_hash(secret),)).fetchall()
    return [r for r in rows if not _dead(r, now)]


def pick(rows: list[sqlite3.Row], pid) -> sqlite3.Row | None:
    """Строка клиники, о которой говорит телефон; не назвал — единственная."""
    if pid in (None, ""):
        return rows[0] if len(rows) == 1 else None
    return next((r for r in rows if r["id"] == pid), None)


def al_lui(con: sqlite3.Connection, secret: str, tel, now: datetime) -> tuple[sqlite3.Row | None, str]:
    """(строка телефона, '') по его куке или (None, код). `phone_off` велит телефону стирать — только по строке, которая есть и отключена."""
    row = con.execute("SELECT * FROM phones WHERE id=?", (tel,)).fetchone() if isinstance(tel, str) and tel.isascii() else None
    if row is None:
        return None, "phone_lipsa"
    if row["off_at"]:
        return None, "phone_off"
    if oameni.se_verifica(con, row["clinic_id"]):
        return None, "se_verifica"
    if _dead(row, now):
        return None, "phone_off"
    return (row, "") if secret and hmac.compare_digest(row["secret_hash"], _hash(secret)) else (None, "phone_lipsa")


def fara(con: sqlite3.Connection, tel) -> tuple[int, dict]:
    """Отказ запросу, чья кука никого не назвала: «отключён» — только если строка `tel` и правда отключена."""
    code = al_lui(con, "", tel, datetime.now(timezone.utc))[1]
    return refuse("phone_off" if code == "phone_off" else "phone_lipsa")


def problem(con: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> str:
    """Почему телефон сейчас не бронирует — первая причина по порядку; '' — можно."""
    clinic = con.execute("SELECT * FROM clinics WHERE id=?", (row["clinic_id"],)).fetchone()
    if not licensed(con, clinic, now):
        return "license_off"
    key = plicuri.key_of(con, row["clinic_id"], None)
    if key is None or key["kid"] != row["kid"] or row["mutat_at"]:
        return "key_changed"
    if oameni.se_verifica(con, row["clinic_id"]):
        return "se_verifica"
    if why := places(con, row["clinic_id"], row["kid"], now)[row["id"]]:
        return why
    if plicuri.REZERVARE not in key["kinds"].split():
        return "old_program"
    return "ios_off" if row["label"] in IOS and not IOS_REZ else ""


HOURS = ("", "old_program", "ios_off")      # причины, при которых часы телефон видит


def look(con: sqlite3.Connection, secret: str, pid, now: datetime) -> tuple[int, dict]:
    """«Экран открыт»: вход продлён, программа в ближайший такт пришлёт свежие часы."""
    rows = mine(con, secret, now)
    row = pick(rows, pid)
    if row is None:
        return fara(con, pid)
    con.execute("UPDATE phones SET seen_at=? WHERE secret_hash=? AND off_at IS NULL", (ts(now), row["secret_hash"]))
    con.execute("UPDATE phones SET look_at=? WHERE id=?", (ts(now), row["id"]))
    return OK


def leave(con: sqlite3.Connection, secret: str, pid, now: datetime) -> tuple[int, dict]:
    """«Отключить этот телефон» — в одной клинике; `left` — сколько клиник у телефона осталось."""
    rows = mine(con, secret, now)
    row = pick(rows, pid)
    if row is None:
        return fara(con, pid)
    drop(con, row, now, "phone", TELEFON)
    db.after_commit(con, db.checkpoint)
    return 200, {"ok": True, "left": len(rows) - 1}


# ---------- снимок занятых часов ----------


def snap_put(con: sqlite3.Connection, clinic: sqlite3.Row, body: dict, now: datetime) -> tuple[int, dict]:
    """Снимок программы для одного телефона или «не изменилось» (без шифровки): тогда только время."""
    if closed(clinic):
        return plicuri.answer("revoked")
    pid, seq, enc, ct = (body.get(k) for k in ("phone", "seq", "enc", "ct"))
    if not isinstance(pid, str) or type(seq) is not int or not 0 <= seq <= SEQ_MAX:
        return plicuri.answer("bad_json")
    whole = "enc" in body or "ct" in body
    if whole and isinstance(ct, str) and len(ct) > (plicuri.CT_CAP[plicuri.ORE] * 4 + 2) // 3:
        return plicuri.answer("too_big")
    if whole and not plicuri.sealed(plicuri.ORE, enc, ct):
        return plicuri.answer("bad_json")
    key = plicuri.key_of(con, clinic["id"], None)
    got = places(con, clinic["id"], key["kid"], now) if key is not None else {}
    if pid not in got:
        return refuse("gone")
    if got[pid]:
        return refuse(got[pid])
    old = snap_of(con, pid, now)
    if old is not None and (seq < old["seq"] or whole and seq == old["seq"] and (enc, ct) != (old["enc"], old["ct"])):
        return refuse("seq_old", seq=old["seq"])
    if not whole:
        if old is None or seq != old["seq"]:
            return refuse("seq_old", seq=old["seq"] if old is not None else -1)
        con.execute("UPDATE phone_snaps SET ok_at=? WHERE phone_id=?", (ts(now), pid))
        return OK
    con.execute("INSERT INTO phone_snaps(phone_id, clinic_id, seq, enc, ct, ok_at) VALUES(?,?,?,?,?,?) ON CONFLICT(phone_id) "
                "DO UPDATE SET seq=excluded.seq, enc=excluded.enc, ct=excluded.ct, ok_at=excluded.ok_at",
                (pid, clinic["id"], seq, enc, ct, ts(now)))
    return OK


def snap_of(con: sqlite3.Connection, pid: str, now: datetime) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM phone_snaps WHERE phone_id=? AND ok_at>?", (pid, ts(now - SNAP_FOR))).fetchone()


# ---------- подписка на уведомления ----------


def subscribe(con: sqlite3.Connection, secret: str, endpoint: str, p256dh: str, key: str, now: datetime,
              known: bool = False) -> bool:
    """Адрес подписки телефона — всем его клиникам; `known` — только тем, где уведомления уже включены."""
    ids = [r["id"] for r in mine(con, secret, now) if not known or r["endpoint"]]
    con.executemany("UPDATE phones SET endpoint=?, p256dh=?, auth=?, fails=0 WHERE id=?",
                    [(endpoint, p256dh, key, i) for i in ids])
    return bool(ids)


def unsubscribe(con: sqlite3.Connection, secret: str) -> None:
    if secret:
        con.execute("UPDATE phones SET endpoint=NULL, p256dh=NULL, auth=NULL WHERE secret_hash=?", (_hash(secret),))


def endpoint(con: sqlite3.Connection, secret: str, now: datetime) -> str:
    return next((r["endpoint"] for r in mine(con, secret, now) if r["endpoint"]), "")


def subscribed(con: sqlite3.Connection, secret: str, now: datetime) -> bool:
    """Нужна ли подписка браузера брони: у кабинета и брони она одна, и снимает её только последний."""
    return ON and bool(endpoint(con, secret, now))


# ---------- кабинет ----------


def cabinet(con: sqlite3.Connection, clinic_id: str, secret: str, now: datetime) -> list[dict]:
    """Телефоны брони для списка «Telefoane conectate»; почты у них нет."""
    if not ON:
        return []
    own = {r["id"] for r in mine(con, secret, now)}
    return [{"key": r["id"], "label": r["label"] or "Telefon", "email": "", "rez": True, "created_at": r["created_at"],
             "seen_at": r["seen_at"], "own": r["id"] in own, "push": bool(r["endpoint"])}
            for r in sorted(_live(con, clinic_id, now), key=lambda r: r["seen_at"], reverse=True)]


def disconnect(con: sqlite3.Connection, clinic_id: str, key: str, who: str, now: datetime) -> bool:
    row = (con.execute("SELECT * FROM phones WHERE id=? AND clinic_id=? AND off_at IS NULL", (key, clinic_id)).fetchone()
           if ON else None)
    if row is not None:
        drop(con, row, now, who, CONT)
        db.after_commit(con, db.checkpoint)
    return row is not None


def doar(con: sqlite3.Connection, clinic_id: str, kid: str, kept: set[str], now: datetime) -> int:
    """Погасить телефоны клиники, которых программа не назвала в полном списке."""
    rows = [r for r in con.execute("SELECT * FROM phones WHERE clinic_id=? AND kid=? AND off_at IS NULL", (clinic_id, kid)) if r["id"] not in kept]
    for r in rows:
        drop(con, r, now, "program", PROGRAM)
    if rows:
        db.after_commit(con, db.checkpoint)
    return len(rows)


def opreste_tot(con: sqlite3.Connection, clinic_id: str | None, now: datetime) -> int:
    """Отключить все телефоны одной клиники или всех: после взлома сервера половины и куки считаются украденными."""
    rows = con.execute("SELECT * FROM phones WHERE off_at IS NULL AND (? IS NULL OR clinic_id=?)", (clinic_id, clinic_id)).fetchall()
    for r in rows:
        drop(con, r, now, "tools", CONT)
    if rows:
        db.after_commit(con, db.checkpoint)
    return len(rows)


# ---------- половина PIN и связка ключей ----------


def _dovada(raw) -> bytes | None:
    got = plicuri.unb64(raw, jumatati.SIZE)
    return got if got is not None and len(got) == jumatati.SIZE else None


def _half(con: sqlite3.Connection, row: sqlite3.Row, got: tuple[str, bytes | None, int], ce: str, now: datetime) -> tuple[int, dict]:
    code, half, left = got
    if code == jumatati.OK:
        return 200, {"ok": True, "s": base64.urlsafe_b64encode(half).rstrip(b"=").decode("ascii")}
    if code == jumatati.GRESIT or code == jumatati.GONE and ce != jumatati.PIN:
        return refuse("pin_gresit", ramase=left)
    if code == jumatati.GONE:
        drop(con, row, now, "phone", PIN)
        db.after_commit(con, db.checkpoint)
    return refuse(code)


def half_set(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """{tel, ce, dovada, vechi?} → {s}: новая половина; поверх прежней — только с её доказательством."""
    ce, dovada, vechi = body.get("ce"), _dovada(body.get("dovada")), _dovada(body.get("vechi"))
    if ce not in jumatati.CE or dovada is None or vechi is None and body.get("vechi") is not None:
        return refuse("unknown")
    row, no = al_lui(con, secret, body.get("tel"), now)
    if row is None:
        return refuse(no)
    if ce == jumatati.PIN and not row["pin_at"]:
        if now - db.parse_ts(row["created_at"]) >= PIN_FOR:
            drop(con, row, now, "phone", VECHI)
            return refuse("phone_off")
    elif not jumatati.are(row["id"]) and not (ce == jumatati.PIN and jumatati.stins(row["id"])):
        return refuse("phone_lipsa")            # половину потерял сервер: новую без прежней не кладём, телефон подключают заново
    got = jumatati.pune(row["id"], ce, dovada, vechi)
    if got[0] == jumatati.OK:
        jumatati.creste(con)
        if not row["pin_at"]:
            con.execute("UPDATE phones SET pin_at=? WHERE id=?", (ts(now), row["id"]))
    return _half(con, row, got, ce, now)


def half_open(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """{tel, ce, dovada} → {s}: вход по PIN или пальцу; десятая ошибка PIN стирает половину и отключает телефон."""
    ce, dovada = body.get("ce"), _dovada(body.get("dovada"))
    if ce not in jumatati.CE or dovada is None:
        return refuse("unknown")
    row, no = al_lui(con, secret, body.get("tel"), now)
    if row is None:
        return refuse(no)
    got = jumatati.deschide(row["id"], ce, dovada)
    if got[0] == jumatati.OK:
        con.execute("UPDATE phones SET seen_at=? WHERE id=?", (ts(now), row["id"]))
    return _half(con, row, got, ce, now)


def half_drop(con: sqlite3.Connection, secret: str, body: dict, now: datetime) -> tuple[int, dict]:
    """{tel, ce}: убрать палец; PIN так не снять."""
    if body.get("ce") != jumatati.AMPRENTA:
        return refuse("unknown")
    row, no = al_lui(con, secret, body.get("tel"), now)
    if row is None:
        return refuse(no)
    jumatati.sterge([row["id"]], jumatati.AMPRENTA)
    jumatati.creste(con)
    return OK

# ---------- сроки ----------


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Стереть то, чей срок вышел (в транзакции вызывающего): попытки, снимки, забытые и давно отключённые телефоны."""
    n = con.execute("DELETE FROM phone_links WHERE until<=?", (ts(now),)).rowcount
    n += con.execute("DELETE FROM phone_snaps WHERE ok_at<=?", (ts(now - SNAP_FOR),)).rowcount
    # база вернулась из копии — час последнего захода в ней старый: сперва полный список
    for r in con.execute("SELECT * FROM phones WHERE off_at IS NULL AND (seen_at<=? OR mutat_at<=? OR pin_at IS NULL AND om<>'' AND created_at<=?) "
                         "AND clinic_id NOT IN (SELECT clinic_id FROM copii WHERE verif=1)",
                         (ts(now - IDLE_FOR), ts(now - MUTAT_FOR), ts(now - PIN_FOR))).fetchall():
        drop(con, r, now, "cards", VECHI)
        n += 1
    return n + con.execute("DELETE FROM phones WHERE off_at<=?", (ts(now - OFF_KEEP),)).rowcount
