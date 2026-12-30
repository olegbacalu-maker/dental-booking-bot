"""Люди клиники с телефоном: полный список от программы, места по тарифу, метки прав, предел фиш в день."""
# ни имени, ни почты, ни учётки: `om` — случайный номер, рождённый программой, и сервер другого о человеке не знает
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta

from . import auth, db, plicuri, tiers

ROLES = (tiers.DIRECTOR, tiers.RECEPTIE, "medic")       # слово для списка в кабинете; права по нему не решаются
TEL_MAX = 3                     # живых телефонов у человека
ALEGE_FOR = timedelta(days=14)  # людей больше, чем мест: столько работают все, пока директор выбирает
IDLE_FOR = timedelta(seconds=auth.PHONE_TTL)
OM_MAX, T_MAX, TELS_MAX, V_MAX = 200, 200, 50, 40
LIM_MAX = 1_000_000
CHEI_CT = 16 * 1024             # байт связки с меткой
OM_RE = re.compile(r"o_[A-Za-z0-9_-]{12}")
_VID = re.compile(r"[a-z_]{1,32}")
_INT = 2 ** 53 - 1


def om_ok(raw) -> bool:
    return isinstance(raw, str) and OM_RE.fullmatch(raw) is not None


def _nat(raw, most: int = _INT) -> bool:
    return type(raw) is int and 0 <= raw <= most


def _ts(at: datetime) -> str:
    return at.strftime(db.TS)


# ---------- места ----------


def vii(con: sqlite3.Connection, clinic_id: str, kid: str, now: datetime) -> list[sqlite3.Row]:
    """Живые телефоны клиники под её нынешним ключом."""
    return con.execute("SELECT * FROM phones WHERE clinic_id=? AND kid=? AND off_at IS NULL AND mutat_at IS NULL AND seen_at>? "
                       "ORDER BY created_at, rowid", (clinic_id, kid, _ts(now - IDLE_FOR))).fetchall()


def cu_telefon(con: sqlite3.Connection, clinic_id: str, kid: str, now: datetime) -> list[str]:
    """Кто занимает места: люди, у которых есть живой телефон."""
    return list(dict.fromkeys(r["om"] for r in vii(con, clinic_id, kid, now) if r["om"]))


def _sub(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()


def locuri(con: sqlite3.Connection, clinic_id: str, now: datetime) -> int:
    return tiers.persoane(_sub(con, clinic_id), now)


def rand(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM copii WHERE clinic_id=?", (clinic_id,)).fetchone()


def _alesi(con: sqlite3.Connection, clinic_id: str) -> set[str]:
    return {r["om"] for r in con.execute("SELECT om FROM oameni WHERE clinic_id=? AND ramane=1 AND off_at IS NULL", (clinic_id,))}


def peste(con: sqlite3.Connection, clinic_id: str, kid: str, now: datetime) -> set[str]:
    """Кому места не хватило: срок выбора вышел, а среди оставленных человека нет."""
    who, row = cu_telefon(con, clinic_id, kid, now), rand(con, clinic_id)
    since = db.parse_ts(row["peste_la"]) if row is not None else None
    if since is None or now - since < ALEGE_FOR or len(who) <= locuri(con, clinic_id, now):
        return set()
    return set(who) - _alesi(con, clinic_id)


def numara(con: sqlite3.Connection, clinic_id: str, kid: str, now: datetime) -> dict:
    """{oameni, peste_la, peste}: день, с которого людей больше, чем мест, ставится и снимается здесь."""
    who = cu_telefon(con, clinic_id, kid, now)
    if len(who) <= locuri(con, clinic_id, now):
        con.execute("UPDATE copii SET peste_la=NULL WHERE clinic_id=? AND peste_la IS NOT NULL", (clinic_id,))
        return {"oameni": len(who), "peste_la": None, "peste": []}
    rand_nou(con, clinic_id, kid)
    con.execute("UPDATE copii SET peste_la=COALESCE(peste_la, ?) WHERE clinic_id=?", (_ts(now), clinic_id))
    kept = _alesi(con, clinic_id)
    return {"oameni": len(who), "peste_la": rand(con, clinic_id)["peste_la"], "peste": [om for om in who if om not in kept]}


def loc_nou(con: sqlite3.Connection, clinic_id: str, kid: str, om: str, now: datetime) -> str:
    """Можно ли этому человеку ещё один телефон: '' или код отказа программе."""
    rows = [r["om"] for r in vii(con, clinic_id, kid, now)]
    if rows.count(om) >= TEL_MAX:
        return "prea_multe_telefoane"
    return "prea_multi" if om not in rows and len(set(rows) - {""}) >= locuri(con, clinic_id, now) else ""


# ---------- права ----------


def metki(con: sqlite3.Connection, phone: sqlite3.Row) -> frozenset[str]:
    """Метки прав человека, чей это телефон; человека в списке программы нет — ни одной."""
    row = con.execute("SELECT t FROM oameni WHERE clinic_id=? AND om=? AND off_at IS NULL", (phone["clinic_id"], phone["om"])).fetchone()
    return frozenset(json.loads(row["t"])) if row is not None and phone["om"] else frozenset()


def _azi(now: datetime) -> str:
    return _ts(now)[:10]


def _date(con: sqlite3.Connection, clinic_id: str, om: str, now: datetime) -> int:
    """Сколько фиш человек получил сегодня на все свои телефоны, отключённые тоже."""
    return con.execute("SELECT COALESCE(SUM(fise_n), 0) FROM phones WHERE clinic_id=? AND om=? AND fise_zi=?",
                       (clinic_id, om, _azi(now))).fetchone()[0]


def masoara(con: sqlite3.Connection, phone: sqlite3.Row, cards: list[dict], now: datetime) -> tuple[list[dict], bool]:
    """(карточки, которые можно отдать, упёрся ли в предел дня); отданные фиши посчитаны. `con` — с замком записи."""
    row = con.execute("SELECT t, lim FROM oameni WHERE clinic_id=? AND om=?", (phone["clinic_id"], phone["om"])).fetchone()
    marks = json.loads(row["t"]) if row is not None else []
    # первая метка — право `fise`: так собирает список программа, имён прав сервер не знает
    fise = marks[0] if marks else ""
    left = max(0, (row["lim"] if row is not None else 0) - _date(con, phone["clinic_id"], phone["om"], now))
    out, n = [], 0
    for c in cards:
        if c["fel"] == "c" and c["t"] == fise:
            if n >= left:
                continue
            n += 1
        out.append(c)
    if n:
        con.execute("UPDATE phones SET fise_n=CASE WHEN fise_zi=? THEN fise_n ELSE 0 END + ?, fise_zi=? WHERE id=?",
                    (_azi(now), n, _azi(now), phone["id"]))
    return out, len(out) < len(cards)


def la_limita(con: sqlite3.Connection, clinic_id: str, now: datetime) -> list[dict]:
    """Кто сегодня упёрся в свой предел: [{om, n}]."""
    rows = con.execute("SELECT p.om, SUM(p.fise_n) AS n, o.lim FROM phones p JOIN oameni o ON o.clinic_id=p.clinic_id AND o.om=p.om "
                       "WHERE p.clinic_id=? AND p.fise_zi=? GROUP BY p.om HAVING n>=o.lim ORDER BY p.om", (clinic_id, _azi(now))).fetchall()
    return [{"om": r["om"], "n": r["n"]} for r in rows]


# ---------- список от программы ----------


def rand_nou(con: sqlite3.Connection, clinic_id: str, kid: str) -> None:
    """Строка копии для клиники, которая копию ещё не включала: в ней живут `gen`, `verif` и `peste_la`."""
    con.execute("INSERT OR IGNORE INTO copii(clinic_id, kid, stare) VALUES(?,?,'oprita')", (clinic_id, kid))


def _exact(raw, size: int) -> bool:
    got = plicuri.unb64(raw, size)
    return got is not None and len(got) == size


def _om(o) -> dict | None:
    if not (isinstance(o, dict) and om_ok(o.get("om")) and isinstance(o.get("ramane"), bool) and _nat(o.get("lim"), LIM_MAX)):
        return None
    t, tel = o.get("t"), o.get("tel")
    if not (isinstance(t, list) and len(t) <= T_MAX and all(_exact(x, 6) for x in t)
            and isinstance(tel, list) and len(tel) <= TELS_MAX and all(isinstance(x, str) and x.isascii() and len(x) <= 64 for x in tel)):
        return None
    return {k: o[k] for k in ("om", "t", "tel", "ramane", "lim")}


def _cheie(c) -> dict | None:
    if not (isinstance(c, dict) and isinstance(c.get("tel"), str) and _nat(c.get("seq")) and c["seq"] and _nat(c.get("s"), 1000)):
        return None
    ct = plicuri.unb64(c.get("ct"), CHEI_CT)
    if plicuri.point(c.get("enc")) is None or ct is None or len(ct) <= plicuri.TAG_LEN:
        return None
    return {k: c[k] for k in ("tel", "seq", "s", "enc", "ct")}


def lista(body: dict) -> dict | None:
    """{v, oameni, chei}, если годно всё: по списку, понятому наполовину, погасли бы чужие телефоны."""
    v, raw, keys = body.get("v"), body.get("oameni"), body.get("chei", [])
    if not (isinstance(v, dict) and len(v) <= V_MAX and all(_VID.fullmatch(k) and _nat(n, 1000) for k, n in v.items())
            and isinstance(raw, list) and len(raw) <= OM_MAX and isinstance(keys, list)):
        return None
    people, chei = [_om(o) for o in raw], [_cheie(c) for c in keys]
    if None in people or None in chei or len({o["om"] for o in people}) != len(people):
        return None
    return {"v": v, "oameni": people, "chei": chei}


def scrie(con: sqlite3.Connection, clinic_id: str, kid: str, gen: int, got: dict, now: datetime) -> set[str]:
    """Записать полный список и связки → номера телефонов, которые в нём названы своим человеком; прочие гасит вызывающий."""
    rand_nou(con, clinic_id, kid)
    con.execute("UPDATE copii SET gen=MAX(gen, ?), v=? WHERE clinic_id=?", (gen, json.dumps(got["v"], separators=(",", ":")), clinic_id))
    named = {o["om"]: o for o in got["oameni"]}
    for r in con.execute("SELECT om FROM oameni WHERE clinic_id=? AND off_at IS NULL", (clinic_id,)).fetchall():
        if r["om"] not in named:
            # `lim` остаётся: с нулём каждый отключённый выглядел бы упёршимся в предел фиш
            con.execute("UPDATE oameni SET off_at=?, t='[]', ramane=0 WHERE clinic_id=? AND om=?", (_ts(now), clinic_id, r["om"]))
    con.executemany("INSERT INTO oameni(clinic_id, om, t, ramane, lim, on_at) VALUES(?,?,?,?,?,?) ON CONFLICT(clinic_id, om) DO UPDATE SET "
                    "t=excluded.t, ramane=excluded.ramane, lim=excluded.lim, off_at=NULL",
                    [(clinic_id, o["om"], json.dumps(o["t"]), int(o["ramane"]), o["lim"], _ts(now)) for o in named.values()])
    kept = {r["id"] for r in con.execute("SELECT id, om FROM phones WHERE clinic_id=? AND kid=? AND off_at IS NULL", (clinic_id, kid))
            if r["om"] in named and r["id"] in named[r["om"]]["tel"]}
    con.executemany("UPDATE phones SET chei_seq=?, chei_s=?, chei_enc=?, chei_ct=? WHERE id=? AND chei_seq<?",
                    [(c["seq"], c["s"], c["enc"], c["ct"], c["tel"], c["seq"]) for c in got["chei"] if c["tel"] in kept])
    if con.execute("UPDATE copii SET verif=0 WHERE clinic_id=? AND verif=1", (clinic_id,)).rowcount:
        # час последнего захода в вернувшейся базе старый: программа назвала телефон живым, и месяц считается заново
        con.executemany("UPDATE phones SET seen_at=? WHERE id=?", [(_ts(now), i) for i in kept])
    return kept


def purge(con: sqlite3.Connection, before: datetime) -> int:
    """Стереть номера людей, убранных до `before`, на которых не ссылается ни телефон, ни поручение."""
    return con.execute("DELETE FROM oameni WHERE off_at<=? AND NOT EXISTS(SELECT 1 FROM phones p WHERE p.clinic_id=oameni.clinic_id AND p.om=oameni.om) "
                       "AND NOT EXISTS(SELECT 1 FROM porunci r WHERE r.clinic_id=oameni.clinic_id AND r.om=oameni.om)", (_ts(before),)).rowcount


def se_verifica(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Базу сервера вернули из копии, а полного списка людей ещё нет."""
    row = rand(con, clinic_id)
    return row is not None and bool(row["verif"])
