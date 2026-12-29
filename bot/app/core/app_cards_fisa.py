"""Карточки картотеки для телефонов: фиша, деньги пациента, касса дня и указатель с дописками."""
from __future__ import annotations

import hashlib
import json
import zlib
from collections.abc import Callable
from datetime import date, timedelta

from .. import db, teeth_svg
from .. import engine as eng
from . import app_cards as cards
from .app_cards import FISE

CONT, BANI = "cont", "bani"
VIZ, CONS, PLATI = 40, 10, 20       # последних визитов, консультаций и оплат в карточке
FIT = 60_000                        # байт после сжатия: предел шифровки — 64 КиБ с меткой и дополнением
CHUNK = 256 * 1024 - 1024           # кусок указателя до сжатия, с запасом на шапку
APPENDS = 200
NEAR_BACK, NEAR_ON = 7, 30          # дни, которые телефон держит у себя

# стёртого пациента телефону не показывают: лечение без имени остаётся только в программе
_LIVE = f"NOT ({db.ERASED_SQL})"
_MONEY = ("SELECT patient_id FROM payments UNION ALL SELECT patient_id FROM plan_items WHERE price_mdl IS NOT NULL")

_near: set[str] = set()             # пациенты дней, которые телефон держит у себя


def _rows(con, cols: tuple[str, ...], sql: str, *args) -> list[dict]:
    return [dict(zip(cols, r, strict=True)) for r in con.execute(sql, args)]


def _live(con, pid: int) -> bool:
    return con.execute(f"SELECT 1 FROM patients WHERE id = ? AND {_LIVE}", (pid,)).fetchone() is not None


def has_money(con, pid: int) -> bool:
    """Есть ли у пациента карточка `cont`; этим же решают признак в фише."""
    return con.execute(f"SELECT 1 FROM ({_MONEY}) WHERE patient_id = ? LIMIT 1", (pid,)).fetchone() is not None


def _zi(raw: str | None) -> str | None:
    return cards.local(raw).date().isoformat() if raw else None


def _pid_plan(name: str, vid: str, every: str):
    def plan(con, k: str, v: str) -> list[cards.Item]:
        if k == "p":
            return [(name, vid, v)]
        return [(name, vid, str(pid)) for (pid,) in con.execute(every)] if k == db.COPY_ALL else []
    return plan


# ---------- fisa ----------

_FISA_TABLES = ("patients", "patient_alerts", "anamneza", "teeth", "bridges", "plan_items", "appointments", "visit_records", "payments")


def _med(dk: str | None, name: str | None) -> str | None:
    """Ключ врача, а у старой строки и у врача, которого в профиле уже нет, — имя."""
    return dk if dk in eng.DOCTORS else name


def _teeth(con, pid: int) -> list[dict]:
    rows = _rows(con, ("z", "st", "nota", "sf", "sfst"),
                 "SELECT tooth, state, note, surfaces, surface_states FROM teeth WHERE patient_id = ? ORDER BY tooth", pid)
    return [cards.full({"z": r["z"], "st": r["st"], "nota": r["nota"], "sup": teeth_svg.surface_map(r["st"], r["sf"] or "", r["sfst"] or "")})
            for r in rows]


def _bridges(con, pid: int) -> list[dict]:
    rows = con.execute("SELECT id, teeth, material FROM bridges WHERE patient_id = ? ORDER BY id", (pid,))
    return [cards.full({"id": i, "z": [[int(z), role] for z, _, role in (x.partition(":") for x in (teeth or "").split(",") if x)],
                        "mat": mat}) for i, teeth, mat in rows]


def _plan(con, pid: int) -> list[dict]:
    rows = _rows(con, ("id", "z", "ce", "dk", "doctor", "st", "la", "fin"),
                 "SELECT id, tooth, procedure, doctor_id, doctor, status, due_date, done_at FROM plan_items WHERE patient_id = ? ORDER BY id", pid)
    return [cards.full({"id": r["id"], "z": r["z"], "ce": r["ce"], "med": _med(r["dk"], r["doctor"]), "st": r["st"], "la": r["la"],
                        "fin": _zi(r["fin"])}) for r in rows]


def _visits(con, pid: int) -> tuple[list[dict], int]:
    """Все будущие и `VIZ` прошлых, свежие первыми, и сколько их всего."""
    rows = _rows(con, ("id", "c", "la", "sn", "dk", "doctor", "st"),
                 "SELECT id, created_at, starts_at, service, doctor_id, doctor, status FROM appointments WHERE patient_id = ? "
                 "ORDER BY starts_at DESC, id DESC", pid)
    edge = cards.utc(cards.today() + timedelta(days=1))
    ahead = sum(r["la"] >= edge for r in rows)
    return [cards.full({"id": r["id"], "c": cards.created(r["c"]), "la": cards.ms(r["la"]), "sn": r["sn"], "med": _med(r["dk"], r["doctor"]),
                        "st": r["st"]}) for r in rows[:ahead + VIZ]], len(rows)


def _consults(con, pid: int) -> tuple[list[dict], int]:
    rows = _rows(con, ("viz", "acuze", "examen", "dg", "trat", "rec"),
                 "SELECT v.appointment_id, v.acuze, v.examen, v.diagnostic, v.tratament, v.recomandari FROM visit_records v "
                 "JOIN appointments a ON a.id = v.appointment_id WHERE v.patient_id = ? ORDER BY a.starts_at DESC, a.id DESC", pid)
    return [cards.full(r) for r in rows[:CONS]], len(rows)


def _fit(body: dict, total: dict[str, int]) -> dict:
    """Убрать старое, пока карточка не влезет; `tot` — сколько строк на самом деле."""
    def heavy() -> bool:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8", "replace")
        return len(raw) > FIT and len(zlib.compress(raw)) > FIT

    for part in ("cons", "viz"):
        while body.get(part) and heavy():
            body[part] = body[part][:len(body[part]) // 2]
    return cards.full({**body, "tot": {k: n for k, n in total.items() if n > len(body.get(k, []))}})


def _fisa(con, _imya: str, predmet: str) -> dict | None:
    pid = int(predmet)
    r = next(iter(_rows(con, ("id", "c", "n", "t", "dn", "an", "nr", "arh"),
                        f"SELECT id, created_at, name, phone, birth_date, birth_year, file_no, archived FROM patients WHERE id = ? AND {_LIVE}",
                        pid)), None)
    if r is None:
        return None
    (viz, n_viz), (cons, n_cons) = _visits(con, pid), _consults(con, pid)
    return _fit({"id": pid, "c": cards.created(r["c"]), "n": r["n"], "t": r["t"], "dn": r["dn"], "an": None if r["dn"] else r["an"],
                 "nr": r["nr"], "arh": True if r["arh"] else None, "al": cards.warnings(con, pid), "dinti": _teeth(con, pid),
                 "punti": _bridges(con, pid), "plan": _plan(con, pid), "viz": viz, "cons": cons,
                 "cont": True if has_money(con, pid) else None}, {"viz": n_viz, "cons": n_cons})


_every_live = _pid_plan(FISE, "fisa", f"SELECT id FROM patients WHERE {_LIVE}")


def _fisa_plan(con, k: str, v: str) -> list[cards.Item]:
    if k == db.COPY_ALL:
        a, b = (cards.utc(cards.today() + timedelta(days=n)) for n in (-NEAR_BACK, NEAR_ON + 1))
        fresh = {str(p) for (p,) in con.execute("SELECT DISTINCT patient_id FROM appointments WHERE starts_at >= ? AND starts_at < ?", (a, b))}
        _near.clear()
        _near.update(fresh)
    return _every_live(con, k, v)


# ---------- cont, bani ----------


def _cont(con, _imya: str, predmet: str) -> dict | None:
    pid = int(predmet)
    if not _live(con, pid) or not has_money(con, pid):
        return None
    charged, paid = con.execute(db.finance.FINANCE_SQL, (pid,)).fetchone()
    plati = _rows(con, ("la", "suma", "met"), "SELECT at, amount_mdl, method FROM payments WHERE patient_id = ? ORDER BY at DESC, id DESC LIMIT ?",
                  pid, PLATI)
    pret = con.execute("SELECT id, price_mdl FROM plan_items WHERE patient_id = ? AND price_mdl IS NOT NULL ORDER BY id", (pid,))
    return cards.full({"id": pid, "datorie": int(charged or 0) - int(paid or 0),
                       "plati": [cards.full({**p, "la": cards.ms(p["la"])}) for p in plati], "pret": [list(p) for p in pret]})


def _bani(con, _imya: str, predmet: str) -> dict | None:
    day = date.fromisoformat(predmet)
    if not cards.first_day() <= day:
        return None
    rows = con.execute("SELECT method, SUM(amount_mdl), COUNT(*) FROM payments WHERE at >= ? AND at < ? GROUP BY method ORDER BY method",
                       (cards.utc(day), cards.utc(day + timedelta(days=1)))).fetchall()
    return {"zi": predmet, "total": sum(s for _m, s, _n in rows), "met": {m: s for m, s, _n in rows}, "n": sum(n for *_, n in rows)} if rows else None


def _bani_plan(con, k: str, v: str) -> list[cards.Item]:
    if k == "m":
        at = [v]
    elif k in (db.COPY_ALL, cards.PROFIL):
        at = [a for (a,) in con.execute("SELECT DISTINCT at FROM payments WHERE at >= ?", (cards.utc(cards.first_day()),))]
    else:
        return []
    days = set()
    for raw in at:
        try:
            days.add(cards.local(raw).date())
        except ValueError:
            continue        # одна кривая строка не вправе остановить кассу остальных дней
    return [(BANI, "bani", d.isoformat()) for d in days if d >= cards.first_day()]


# ---------- указатель ----------

HEAD: cards.Item = (FISE, "idx", "")
_IDX_COLS = f"SELECT id, created_at, name, phone, birth_date, birth_year, file_no, archived FROM patients WHERE {_LIVE}"


def _word(raw) -> str | None:
    """Кривой текст одного пациента не вправе остановить указатель остальных."""
    return str(raw).encode("utf-8", "replace").decode() if raw not in (None, "") else None


def _line(r: tuple) -> list:
    pid, at, name, phone, born, year, nr, arh = r
    return [pid, cards.created(at), _word(name), _word(phone), _word(born) or year, _word(nr), bool(arh)]


def _lines(rows) -> list[list]:
    """Строки указателя; несобравшаяся пропущена — о ней директору скажет её же фиша."""
    out = []
    for r in rows:
        try:
            out.append(_line(r))
        except Exception:  # noqa: BLE001, S112
            continue
    return out


def _size(line: list) -> int:
    return len(json.dumps(line, ensure_ascii=False, separators=(",", ":")).encode()) + 1


def _sign(line: list) -> int:
    return int.from_bytes(hashlib.sha256(json.dumps(line, ensure_ascii=False).encode()).digest()[:8])


def _sum(signs) -> str:
    """Отпечаток всей картотеки: не зависит от порядка, и одна правка меняет его без обхода остальных."""
    total = 0
    for s in signs:
        total ^= s
    return f"{total:016x}"


class Index:
    """Указатель на сервере: основа кусками, дописки и голова. Голова едет, только когда части, которые она называет, приняты."""

    def __init__(self) -> None:
        self.gol()

    def gol(self) -> None:
        """Забыть всё: следующей уйдёт новая основа."""
        self.st: dict | None = None             # принятая голова: baza, n, urm, total, h, bytes, plus, fp
        self.nou: dict | None = None            # собранная, ещё не принятая
        self.parti: dict[str, dict] = {}        # части новой головы: предмет → содержимое
        self.luate: dict[str, str] = {}         # из них приняты: предмет → отпечаток
        self.semne: dict[int, int] = {}         # пациент → отпечаток его строки в указателе
        self.schimb: dict[int, int] = {}        # то же для дописки, ещё не принятой
        self.atinse: set[int] = set()           # пациенты с пометкой, ещё не разобранные
        self.rescrie = False                    # собрать новую основу; прежняя помнится, чтобы её стереть

    def predmete(self) -> set[str]:
        """Всё, что на сервере вправе лежать."""
        return {"", *(self.st["fp"] if self.st else ()), *self.parti}

    def plin(self) -> bool:
        """Дописок накопилось столько, что новая основа дешевле."""
        return self.st is not None and (self.st["urm"] >= APPENDS or self.st["plus"] * 4 > self.st["bytes"])

    def potrivit(self, con) -> bool:
        """Говорит ли принятый указатель то же, что база; заодно вспоминает отпечатки строк."""
        signs = {x[0]: _sign(x) for x in _lines(con.execute(_IDX_COLS))}
        if self.st is None or _sum(signs.values()) != self.st["h"]:
            return False
        self.semne = signs
        return True

    def pregateste(self, con, numar: Callable[[], int]) -> list[str]:
        """Собрать, что изменилось: предметы новых частей; пусто — всё уже сказано или прежнее ещё едет."""
        if self.nou is not None:
            return []
        if self.st is not None and self.atinse and not self.rescrie:
            marks = sorted(self.atinse)
            got = {x[0]: x for n in range(0, len(marks), 500)
                   for x in _lines(con.execute(f"{_IDX_COLS} AND id IN ({','.join('?' * len(marks[n:n + 500]))})", marks[n:n + 500]))}
            if not any(p in self.semne and p not in got for p in marks):
                lines = [x for p, x in got.items() if self.semne.get(p) != _sign(x)]
                self.atinse.clear()
                if lines:
                    self._dopiska(lines)
                return list(self.parti)
        elif self.st is not None and not self.rescrie:
            return []
        # стёртый пациент из прежней основы дописками не уходит: его имя лежало бы на сервере неделями
        self._osnova(con, numar())
        return list(self.parti)

    def _dopiska(self, lines: list[list]) -> None:
        size = sum(map(_size, lines))
        self.schimb = {x[0]: _sign(x) for x in lines}
        signs = {**self.semne, **self.schimb}
        self.parti = {f"{self.st['baza']}|+{self.st['urm']}": {"rand": lines}}
        self.nou = {**self.st, "urm": self.st["urm"] + 1, "total": len(signs), "h": _sum(signs.values()), "plus": self.st["plus"] + size}

    def _osnova(self, con, baza: int) -> None:
        lines = _lines(con.execute(f"{_IDX_COLS} ORDER BY id"))
        parts, cur, size, whole = [], [], 0, 0
        for x in lines:
            n = _size(x)
            if cur and size + n > CHUNK:
                parts.append(cur)
                cur, size = [], 0
            cur.append(x)
            size, whole = size + n, whole + n
        if cur:
            parts.append(cur)
        self.semne, self.schimb = {}, {x[0]: _sign(x) for x in lines}
        self.atinse.clear()
        self.rescrie = False
        self.parti = {f"{baza}|{i}": {"rand": p} for i, p in enumerate(parts)}
        self.nou = {"baza": baza, "n": len(parts), "urm": 0, "total": len(lines), "h": _sum(self.schimb.values()), "bytes": whole, "plus": 0,
                    "fp": {}}

    def lipsa(self) -> set[str]:
        """Части новой головы, которых сервер ещё не принял."""
        return self.parti.keys() - self.luate.keys()

    def corp(self, predmet: str) -> dict | None:
        """Содержимое части или головы; None — часть прежней основы."""
        head = self.nou or self.st
        if not predmet and head:
            return {k: head[k] for k in ("baza", "n", "urm", "total")}
        if predmet in self.parti:
            return self.parti[predmet]
        if self.st and predmet in self.st["fp"]:
            raise LookupError("idx")        # содержимого принятой части у программы уже нет, а стирать её нельзя
        return None

    def confirma(self, predmet: str, fp: str) -> list[str]:
        """Сервер принял часть или голову; с головой — предметы прежней основы, которые пора стереть."""
        if predmet:
            if predmet in self.parti:
                self.luate[predmet] = fp
            return []
        if self.nou is None:
            if self.st:
                self.st["fp"][""] = fp
            return []
        old = self.st["fp"] if self.st else {}
        kept = old if self.st and self.st["baza"] == self.nou["baza"] else {}
        self.st = {**self.nou, "fp": {**kept, **self.luate, "": fp}}
        self.semne |= self.schimb
        self.nou, self.parti, self.luate, self.schimb = None, {}, {}, {}
        return [p for p in old if p not in self.st["fp"]]


index = Index()


def _idx_plan(_con, k: str, _v: str) -> list[cards.Item]:
    return [HEAD] if k in ("p", db.COPY_ALL) else []


cards.kind("idx", lambda _con, _imya, predmet: index.corp(predmet), ("patients",), _idx_plan, lambda p: 3, cards.INDEX)
cards.kind("fisa", _fisa, _FISA_TABLES, _fisa_plan, lambda p: 4 if p in _near else 6, cards.MULT)
cards.kind("cont", _cont, ("patients", "payments", "plan_items"),
           _pid_plan(CONT, "cont", f"SELECT DISTINCT patient_id FROM ({_MONEY}) WHERE patient_id IN (SELECT id FROM patients WHERE {_LIVE})"),
           lambda _p: 5, cards.MULT)
cards.kind("bani", _bani, ("payments",), _bani_plan, lambda _p: 5)
