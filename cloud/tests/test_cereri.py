"""Заявки пациентов в облаке: провод `/v1/app/*`, форма и состояние, пределы, сроки, уведомление, кабинет, стоп-кран."""
import base64
import json
import logging
import re
import socket
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from harness import CLOUD, ROOT, Client, Result, Server, load_by_path

sys.path.insert(0, str(CLOUD))
from app import catalog, catalog_page, cereri, cereri_page, db, jobs, plicuri, push, views  # noqa: E402
from test_branches import DIRECTOR, _enter, _register, _sql, _token_of  # noqa: E402
from test_catalog import FORM, HOURS, NOW, _clinic, _fields, _mem, _msg, _row, _switched  # noqa: E402
from test_lock import _quiet, waits  # noqa: E402
from test_patient import _Tree, _dump, _loose, _node, _on, _put, _text  # noqa: E402

WIRE = json.loads((ROOT / "tests" / "fixtures" / "app_wire.json").read_text(encoding="utf-8"))
K1, K2 = WIRE["keys"]["clinic"], WIRE["keys"]["clinic2"]
ENC = K2["pk"]                  # любая точка кривой годится как эфемерный ключ
CT = base64.urlsafe_b64encode(b"\x07" * 528).rstrip(b"=").decode()
PC1, PC2 = "d_" + "a" * 12, "d_" + "b" * 12
IP = "203.0.113.7"
TRACE = ("Ana Exemplu", "+37300000081", "durere")
KINDS = ["cerere", "porunca"]
TELS = ("\u202a+373 69 123 456\u202c", "069\u2011123\u2011456", "069\u00a0123\u202f456", "069\u2212123\u2013456", "069123456x", "\u202a\u202c")


def _id(n: int) -> str:
    return f"{n:022d}"


def _ready(con, cid: str = "c1", key: dict = K1, on: int = 1):
    """Клиника, которая принимает заявки: карточка одобрена, приём включён, ключ объявлен → код."""
    _clinic(con, cid, days=400)
    catalog.save(con, cid, _fields(), True, "a@x.md")
    con.execute("UPDATE clinic_cards SET review='ok', cereri_on=? WHERE clinic_id=?", (on, cid))
    if key:
        plicuri.put_key(con, _row(con, cid), PC1, {"kid": key["kid"], "pk": key["pk"], "kinds": KINDS}, NOW, {})
    return catalog.code(con, cid)


def _body(code: str, n: int = 1, by: int = 1, **over) -> dict:
    return {"clinica": code, "dev": _id(by), "form": cereri.mark(code, NOW), "id": _id(n), "kid": K1["kid"], "enc": ENC,
            "ct": CT, "src": "app", **over}


def _fresh() -> None:
    cereri._sent.clear()
    cereri._tries.clear()


def _send(con, body: dict, now=NOW, ip: str = IP) -> tuple:
    http, got = cereri.early(body, ip, now) or cereri.submit(con, body, ip, now)
    return http, got.get("st") or got["code"]


def _st(con, n: int, now) -> str:
    http, got = cereri.state(con, _id(n), now)
    return got.get("st") or got["code"]


def _take(con, now=NOW, kid: str = K1["kid"], device: str = PC1, cid: str = "c1") -> dict:
    return plicuri.take(con, _row(con, cid), device, {"kid": kid, "kinds": KINDS}, now, cereri.mode(con, _row(con, cid), now))[1]


def _answer(con, n: int, st: str, now=NOW, cid: str = "c1") -> dict:
    return plicuri.answers(con, _row(con, cid), {"items": [{"id": _id(n), "st": st}]}, now)[1]


def suite_wire(res: Result) -> None:
    """Общий файл провода и сторона программы: числа, виды, коды и ключи содержимого — одни."""
    aw = load_by_path("dp_app_wire", ROOT / "bot" / "app" / "core" / "app_wire.py")
    res.check("пределы и виды — как у программы",
              (plicuri.CT_CAP["cerere"], plicuri.ENC_LEN, plicuri.TAKE_MAX, plicuri.ANSWER_MAX, plicuri.BODY_MAX, plicuri.KINDS,
               plicuri.ID_RE.pattern, plicuri.KID_RE.pattern, plicuri.ANSWERS),
              (aw.CT_CAP["cerere"], aw.ENC_LEN, aw.TAKE_MAX, aw.ANSWER_MAX, aw.BODY_MAX, (aw.CERERE, aw.PORUNCA), aw.ID_RE.pattern,
               aw.KID_RE.pattern, aw.CERERE_ST))
    res.check("предел шифровки — из общего файла", plicuri.CT_CAP["cerere"], WIRE["kinds"]["cerere"]["cap"])
    res.check("ключи содержимого формы — из общего файла", (list(cereri_page.PARTI), list(cereri_page.MOTIVE), list(cereri.SRC)),
              (WIRE["cerere"]["parte"], WIRE["cerere"]["motiv"], WIRE["cerere"]["src"]))
    codes = set(WIRE["codes"]["cerere_server"])
    res.check("отказы телефону — только из общего файла", set(cereri.HTTP) - codes - {"gone"}, set())
    # остальные два человек не видит: телефон сам берёт новый ключ, а поля формы в предел влезают всегда
    res.check("у каждого отказа есть слова на странице", codes - set(cereri_page.REFUSALS) - {"key_changed", "too_big"}, set())
    res.check("у каждого состояния есть слова на странице",
              set(WIRE["codes"]["cerere_state"]) - set(cereri_page.STATES) - set(cereri_page.REFUSALS), {"sending"})
    res.ok("ключ: точка кривой и свой номер", plicuri.key_ok(K1["kid"], K1["pk"]))
    off = base64.urlsafe_b64encode(b"\x04" + b"\x01" * 64).rstrip(b"=").decode()
    res.check("ключ: чужой номер, точка вне кривой, не строка — отказ",
              [plicuri.key_ok(K2["kid"], K1["pk"]), plicuri.key_ok(K1["kid"], off), plicuri.key_ok(None, None)], [False] * 3)
    res.check("base64url: хорошее принимается, лишнее — нет",
              ([plicuri.unb64(t, 65) is not None for t in WIRE["b64"]["good"] if t],
               [plicuri.unb64(t, 65) for t in (*WIRE["b64"]["bad"], WIRE["b64"]["over"])]),
              ([True] * sum(map(bool, WIRE["b64"]["good"])), [None] * (len(WIRE["b64"]["bad"]) + 1)))


def suite_schema(res: Result) -> None:
    with _mem(29) as con:
        _clinic(con)
        db.apply_step(con, 31)
        catalog.save(con, "c1", _fields(), True, "a@x.md")
        db.MIGRATIONS[30][0], whole = "CREATE TABLE app_keys(", db.MIGRATIONS[30][0]
        try:
            db.apply_step(con, 30)
            torn = False
        except sqlite3.OperationalError:
            torn = True
        finally:
            db.MIGRATIONS[30][0] = whole
        con.execute("ALTER TABLE clinic_cards ADD COLUMN cereri_push_at TEXT")      # обрыв посреди шага
        db.apply_step(con, 30)
        db.apply_step(con, 30)
        cols = {r[1] for r in con.execute("PRAGMA table_info(clinic_cards)")}
        res.ok("шаг 30 после обрыва и повтора: таблицы и колонки на месте, карточка цела",
               torn and {"cereri_push_at", "cereri_stop_at"} <= cols and catalog.card(con, "c1")["name"] == FORM["name"]
               and all(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0 for t in ("app_keys", "app_in", "app_blocks")))
        # прежний код пишет поимённо: новые колонки ему не мешают
        con.execute("INSERT INTO clinics(id, name, created_at) VALUES('c2', 'B', '2026-01-01T00:00:00Z')")
        con.execute("INSERT INTO clinic_cards(clinic_id, edited_at, edited_by) VALUES('c2', '2026-01-01T00:00:00Z', 'a')")
        res.ok("код прежнего выпуска на новой базе заводит карточку", catalog.card(con, "c2")["cereri_push_at"] is None)


def suite_program(res: Result) -> None:
    """Ключ, забор и ответы без сети: переезд, потеря, повторы, чужие заявки."""
    _fresh()
    with _mem() as con, _on():
        code = _ready(con)
        c1 = _row(con)
        key1, key2 = ({"kid": k["kid"], "pk": k["pk"], "kinds": KINDS} for k in (K1, K2))
        res.check("тот же ключ снова — ничего не потеряно", plicuri.put_key(con, c1, PC1, key1, NOW, {}), (200, {"ok": True, "lost": 0}))
        res.check("другой компьютер со своим ключом без «перенести» — отказ",
                  plicuri.put_key(con, c1, PC2, key2, NOW, {})[1].get("code"), "key_elsewhere")
        res.check("забор с другого компьютера чужим ключом и без ключа — отказ",
                  [plicuri.take(con, c1, PC2, {"kid": k, "kinds": KINDS}, NOW, {})[1].get("code") for k in (K2["kid"], "")],
                  ["key_elsewhere"] * 2)
        mode = {"visible": True, "on": True}
        refusal = (409, {"ok": False, "code": "key_elsewhere", "text": plicuri.CODES["key_elsewhere"][1], "cereri": mode})
        res.check("отказ забора говорит, открыт ли раздел, и ничего больше",
                  plicuri.take(con, c1, PC2, {"kid": "", "kinds": KINDS}, NOW, mode), refusal)
        res.check("отказ ключа говорит то же, что отказ забора", plicuri.put_key(con, c1, PC2, key2, NOW, mode), refusal)
        res.check("тот же компьютер, номер ключа серверу незнаком — объявить снова", _take(con, kid=K2["kid"])["code"], "bad_key")
        _send(con, _body(code, 1))
        _send(con, _body(code, 2, by=2))
        got = _take(con)
        res.check("забор: обе посылки по порядку, раздел открыт, броней нет",
                  ([i["id"] for i in got["items"]], got["more"], got["cereri"], got["rez"], got["phones"]),
                  ([_id(1), _id(2)], False, {"visible": True, "on": True}, {"on": False, "roles": [], "max": 0}, []))
        res.check("в посылке программе — ни устройства, ни клиники", sorted(got["items"][0]),
                  ["at", "ct", "enc", "id", "kid", "kind", "phone", "src", "v"])
        res.check("без ответа та же посылка приходит снова", [i["id"] for i in _take(con)["items"]], [_id(1), _id(2)])
        res.check("пустой ключ — только состояние раздела", [i for i in _take(con, kid="")["items"]], [])
        res.check("ответ «прочитано»", (_answer(con, 1, "open"), _st(con, 1, NOW)), ({"ok": True, "done": [_id(1)], "gone": []}, "open"))
        res.check("после ответа шифровки на сервере нет",
                  tuple(con.execute("SELECT enc, ct FROM app_in WHERE id=?", (_id(1),)).fetchone()), ("", ""))
        _clinic(con, "c2", days=400)
        res.check("чужая клиника: заявки для неё нет, состояние прежнее",
                  (_answer(con, 1, "closed", cid="c2")["gone"], _st(con, 1, NOW)), ([_id(1)], "open"))
        bad = [{"items": [{"id": _id(1), "st": "wait"}]}, {"items": [{"id": "x", "st": "open"}]}, {"items": {}},
               {"items": [{"id": _id(1), "st": "open"}] * 51}]
        res.check("ответ с чужим словом, номером или длиннее предела — весь мимо",
                  [plicuri.answers(con, c1, b, NOW)[1]["code"] for b in bad], ["bad_json"] * 4)
        moved = plicuri.put_key(con, c1, PC2, {**key2, "take_over": True}, NOW, {})
        res.check("переезд: ждавшая под прежним ключом заявка — «не прочитать», прочитанная цела",
                  (moved[1], _st(con, 1, NOW), _st(con, 2, NOW)), ({"ok": True, "lost": 1}, "open", "unread"))
        res.check("прежний компьютер после переезда — отказ, пока не решит человек",
                  (_take(con)["code"], plicuri.put_key(con, c1, PC1, key1, NOW, {})[1]["code"]), ("key_elsewhere", "key_elsewhere"))
        res.check("переезд виден в журнале", con.execute("SELECT count(*) FROM audit WHERE what='app_key'").fetchone()[0], 1)
        con.execute("UPDATE clinics SET archived_at='2026-12-01T00:00:00Z' WHERE id='c1'")
        arch = _row(con)
        res.check("архивная клиника: ни ключа, ни забора",
                  [plicuri.put_key(con, arch, PC2, key2, NOW, {})[1]["code"],
                   plicuri.take(con, arch, PC2, {"kid": "", "kinds": KINDS}, NOW, {})[1]["code"]], ["revoked"] * 2)
    with _mem() as con, _on():
        code = _ready(con)
        for n in range(1, 23):
            con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, enc, ct, at) VALUES(?,'c1','cerere',?,?,?,?)",
                        (_id(n), K1["kid"], ENC, CT, NOW.strftime(db.TS)))
        first, then = _take(con), _take(con)
        res.check("двадцать за раз и знак «есть ещё»; непрочитанные не загораживают следующих",
                  (len(first["items"]), first["more"], [i["id"] for i in then["items"]][:2]), (20, True, [_id(21), _id(22)]))


def suite_terms(res: Result) -> None:
    """Сроки: 14 дней до программы, 90 у открытой, 30 после итога — на границах, до чистки и после неё."""
    day = timedelta(days=1)
    for swept in (False, True):
        _fresh()
        when = "после чистки" if swept else "до чистки"
        with _mem() as con, _on():
            code = _ready(con)
            for n in (1, 2, 3, 4):
                _send(con, _body(code, n, by=n))
            _answer(con, 2, "open")
            _answer(con, 3, "open")

            def at(n: int, days: float) -> str:
                now = NOW + days * day
                if swept:
                    plicuri.purge(con, now)
                return _st(con, n, now)

            res.check(f"не забрана: 13 дней — ждёт, 14 — не дошла, 43 — ещё сказано, 44 — нет ({when})",
                      [at(1, d) for d in (13.99, 14, 43.99, 44)], ["wait", "expired", "expired", "gone"])
            _answer(con, 3, "closed", NOW + 80 * day)
            res.check(f"открытая: 89 дней — open, 90 — gone ({when})", [at(2, d) for d in (89.99, 90)], ["open", "gone"])
            res.check(f"закрытая на 80-й день видна до 110-го ({when})", [at(3, d) for d in (90, 109.99, 110)], ["closed", "closed", "gone"])
            res.check(f"ответ и «fals» по стёртой — без ошибки и без повтора ({when})",
                      (_answer(con, 2, "booked", NOW + 111 * day),
                       plicuri.block(con, _row(con), {"id": _id(2)}, NOW + 111 * day),
                       con.execute("SELECT count(*) FROM app_blocks").fetchone()[0]),
                      ({"ok": True, "done": [], "gone": [_id(2)]}, (200, {"ok": True}), 0))
            if swept:
                res.check("после сроков в базе ни строки", con.execute("SELECT count(*) FROM app_in").fetchone()[0], 0)
    with _mem() as con, _on():
        _fresh()
        code = _ready(con)
        _send(con, _body(code, 1))
        _answer(con, 1, "closed")
        _answer(con, 1, "closed", NOW + 29 * day)
        res.check("повтор того же ответа срок не продлевает", _st(con, 1, NOW + 30 * day), "gone")


def suite_limits(res: Result) -> None:
    """Против мусора: вид посылки, подпись формы, устройство, адрес, «fals»."""
    _fresh()
    day = timedelta(days=1)
    with _mem() as con, _on():
        code, other = _ready(con), _ready(con, "c2")
        good = _body(code, 1)
        res.check("годная заявка принята", _send(con, good), (200, "wait"))
        res.check("тот же номер снова — та же заявка", (_send(con, good), con.execute("SELECT count(*) FROM app_in").fetchone()[0]),
                  ((200, "wait"), 1))
        _send(con, {**good, "ct": CT[:-4] + "AAAA"})
        res.check("повтор до забора обновляет содержимое", _take(con)["items"][0]["ct"], CT[:-4] + "AAAA")
        _send(con, good)
        res.check("повтор после забора содержимого не меняет", _take(con)["items"][0]["ct"], CT[:-4] + "AAAA")
        _answer(con, 1, "unread")
        res.check("повтор, когда клиника уже ответила, — её ответ, а не «отправлена»", _send(con, good), (200, "unread"))
        con.execute("UPDATE app_in SET st='wait', enc=?, ct=?, answered_at=NULL WHERE id=?", (good["enc"], good["ct"], _id(1)))
        res.check("чужой номер другим устройством — отказ, заявка цела", (_send(con, {**good, "dev": _id(9)}), _st(con, 1, NOW)),
                  ((400, "unknown"), "wait"))
        res.check("вторая заявка в ту же клинику за сутки", _send(con, _body(code, 2)), (429, "one_a_day"))
        for st in ("open", "booked"):
            _answer(con, 1, st)
            res.check(f"{st}: клиника с ней работает — вторая по-прежнему завтра", _send(con, _body(code, 2)), (429, "one_a_day"))
        res.check("через сутки — можно", _send(con, _body(code, 2, form=cereri.mark(code, NOW + day)), NOW + day + timedelta(seconds=1)),
                  (200, "wait"))
        wrong = {"поле-ловушка": {"web": "x"}, "номер": {"id": "x"}, "устройство": {"dev": "x"}, "ключ": {"kid": "k_1"},
                 "точка": {"enc": "AAAA"}, "шифровка": {"ct": "AAAA"}, "клиника": {"clinica": 5},
                 "битый знак": {"clinica": "\ud800ABCDE"}}
        res.check("посылка не того вида — отказ",
                  {k for k, v in wrong.items() if _send(con, _body(code, 3, 3, **v))[1] != "unknown"}, set())
        res.check("шифровка больше предела", _send(con, _body(code, 3, by=3, ct="A" * 2100)), (413, "too_big"))
        res.check("подпись: вчерашняя годится, позавчерашняя, чужой клиники и без неё — нет",
                  [_send(con, _body(code, 30 + n, by=30 + n, form=f))[1] for n, f in enumerate(
                      (cereri.mark(code, NOW - day), cereri.mark(code, NOW - 2 * day), cereri.mark(other, NOW), None))],
                  ["wait", "form_old", "form_old", "form_old"])
        res.check("прежний ключ — ответ с новым", cereri.submit(con, _body(code, 4, by=4, kid=K2["kid"]), IP, NOW)[1],
                  {"ok": False, "code": "key_changed", "kid": K1["kid"], "pk": K1["pk"]})
    _fresh()
    with _mem() as con, _on():
        codes = [_ready(con, f"c{n}") for n in (1, 2, 3, 4)]
        res.check("устройство: три клиники за сутки, четвёртая — завтра",
                  [_send(con, _body(c, n))[1] for n, c in enumerate(codes, 1)], ["wait", "wait", "wait", "day_limit"])
        _answer(con, 1, "closed")
        res.check("отказ клиники дневного предела телефона не снимает", _send(con, _body(codes[0], 8))[1], "day_limit")
        plicuri.answers(con, _row(con), {"items": [{"id": _id(1), "st": "unread"}]}, NOW)
        res.check("не прочитанная клиникой предела не занимает", _send(con, _body(codes[0], 9))[1], "wait")
        _answer(con, 9, "open")
        plicuri.block(con, _row(con), {"id": _id(9)}, NOW)
        res.check("«fals»: этой клинике нельзя 90 дней, другой — можно",
                  [_send(con, _body(codes[n], 10 + n, form=cereri.mark(codes[n], NOW + d * day)), NOW + d * day)[1]
                   for n, d in ((0, 89), (1, 89), (0, 91))], ["blocked", "wait", "wait"])
    _fresh()
    with _mem() as con, _on():
        code = _ready(con)
        _send(con, _body(code, 1))
        _answer(con, 1, "open")
        _answer(con, 1, "closed")
        res.check("клиника закрыла заявку отказом — новая уходит, третья за сутки тоже считается",
                  (_send(con, _body(code, 2))[1], _send(con, _body(code, 3))[1]), ("wait", "one_a_day"))
    _fresh()
    with _mem() as con, _on():
        code = _ready(con)
        got = [_send(con, _body(code, n, by=n))[1] for n in range(1, 12)]
        res.check("с одного адреса — десять принятых в час, другой адрес не задет",
                  (got, _send(con, _body(code, 20, by=20), ip="198.51.100.9")[1]), (["wait"] * 10 + ["slow_down"], "wait"))
        many = [(cereri.early(None, "192.0.2.5", NOW) or (0, {}))[1]["code"] for _ in range(61)]
        res.check("попыток с адреса — шестьдесят в час", (many.count("unknown"), many[-1]), (60, "slow_down"))
    _fresh()


def suite_unblock(res: Result) -> None:
    """«Fals» и его отмена: запрет живёт ровно столько, сколько клиника держит отметку."""
    day = timedelta(days=1)

    def held(con) -> int:
        return con.execute("SELECT count(*) FROM app_blocks").fetchone()[0]

    def block(con, n: int) -> None:
        plicuri.block(con, _row(con), {"id": _id(n)}, NOW)
    _fresh()
    with _mem() as con, _on():
        code = _ready(con)
        again = lambda n, d=2: _send(con, _body(code, n, form=cereri.mark(code, NOW + d * day)), NOW + d * day)[1]   # noqa: E731
        _send(con, _body(code, 1))
        _answer(con, 1, "open")
        block(con, 1)
        res.check("отметили: пациенту — «закрыта», устройство закрыто", (_st(con, 1, NOW), again(2), held(con)), ("closed", "blocked", 1))
        res.check("ответ «closed» следом запрета не снимает", (_answer(con, 1, "closed")["done"], _st(con, 1, NOW), held(con)), ([_id(1)], "closed", 1))
        block(con, 1)
        res.check("повтор запроса — та же одна строка", held(con), 1)
        res.check("открыли заново — запрета нет, заявка открыта", (_answer(con, 1, "open")["done"], _st(con, 1, NOW), held(con)), ([_id(1)], "open", 0))
        _answer(con, 1, "open")
        _answer(con, 1, "closed")
        res.check("обычный отказ после этого запрета не возвращает", (held(con), again(2)), (0, "wait"))
        _answer(con, 2, "open")
        block(con, 1)
        block(con, 2)
        _answer(con, 1, "open")
        res.check("у клиники другая его «fals» — запрет остаётся", (held(con), again(3, 4)), (1, "blocked"))
        _answer(con, 2, "open")
        res.check("сняли и вторую — запрета нет", held(con), 0)
    _fresh()
    with _mem() as con, _on():
        code = _ready(con)
        _send(con, _body(code, 1))
        seen = [(_answer(con, 1, st)["done"], _st(con, 1, NOW))[1] for st in ("closed", "open")]
        res.check("обычный отказ, потом открыли снова: телефон это узнаёт, вторую за сутки сервер не берёт",
                  (seen, _send(con, _body(code, 2))[1]), (["closed", "open"], "one_a_day"))
    _fresh()
    with _mem() as con, _on():
        codes = _ready(con), _ready(con, "c2")
        for n, (cid, c) in enumerate(zip(("c1", "c2"), codes, strict=True), 1):
            _send(con, _body(c, n))
            plicuri.block(con, _row(con, cid), {"id": _id(n)}, NOW)
        _answer(con, 2, "open")
        res.check("чужой клинике чужую отметку не снять", held(con), 2)
        _answer(con, 1, "open")
        res.check("снятая у одной клиники держится у другой", con.execute("SELECT clinic_id FROM app_blocks").fetchall()[0][0], "c2")
    _fresh()
    with _mem() as con, _on():
        code = _ready(con)
        _send(con, _body(code, 1))
        block(con, 1)
        res.check("забранная без ответа и «fals»: шифровки на сервере нет", tuple(con.execute("SELECT enc, ct FROM app_in").fetchone()), ("", ""))
        res.check("закрытая так живёт те же 30 дней", [_st(con, 1, NOW + d * day) for d in (29.99, 30)], ["closed", "gone"])
    _fresh()


def suite_closed(res: Result) -> None:
    """Кто заявок не принимает: скрытая, выключенная, без ключа, на стоп-кране; каталог говорит то же."""
    def look(con, code: str) -> tuple:
        _fresh()
        crd = catalog.by_code(con, code, NOW)
        return crd["cereri"] if crd else None, _send(con, _body(code, 1))[1]

    want = {"принимает": (True, "wait")}
    got = {}
    ways = {
        "принимает": lambda con: None,
        "приём выключен": lambda con: con.execute("UPDATE clinic_cards SET cereri_on=0"),
        "ключа нет": lambda con: con.execute("DELETE FROM app_keys"),
        "программа заявок не знает": lambda con: con.execute("UPDATE app_keys SET kinds='porunca'"),
        "общий стоп-кран": lambda con: plicuri.set_stop(con, None, True, "oleg"),
        "стоп-кран клиники": lambda con: plicuri.set_stop(con, "c1", True, "oleg"),
        "карточка скрыта": lambda con: con.execute("UPDATE clinic_cards SET shown=0"),
        "режим чтения": lambda con: con.execute("UPDATE subscriptions SET valid_until='2026-01-01T00:00:00Z'"),
        "в архиве": lambda con: con.execute("UPDATE clinics SET archived_at='2026-12-01T00:00:00Z'"),
    }
    for name, do in ways.items():
        with _mem() as con, _on():
            code = _ready(con)
            do(con)
            got[name] = look(con, code)
            want.setdefault(name, (None if name in ("карточка скрыта", "режим чтения", "в архиве") else False, "cereri_off"))
    res.check("заявку принимает только видимая клиника с ключом, включённым приёмом и без стоп-крана", got, want)
    with _mem() as con, _on():
        code = _ready(con)
        _fresh()
        res.check("свободный код клиники отвечает как скрытая", _send(con, _body("ZZZZZZ", 1))[1], "cereri_off")
        _send(con, _body(code, 1))
        plicuri.set_stop(con, None, True, "oleg")
        first = plicuri.stops(con, "c1")[0]
        plicuri.set_stop(con, None, True, "oleg")
        res.ok("стоп-кран: повтор время не сдвигает", plicuri.stops(con, "c1")[0] == first)
        res.check("стоп-кран: отправленное доезжает, состояние видно", (len(_take(con)["items"]), _st(con, 1, NOW)), (1, "wait"))
        plicuri.set_stop(con, None, False, "oleg")
        res.ok("стоп-кран снят — приём снова открыт", catalog.takes(con, _row(con), NOW))


def _outbox(con, stamp: datetime | None = None) -> list:
    """Тексты уведомлений; `stamp` — перенести последние на часы набора: очередь пишет своё «сейчас»."""
    if stamp:
        con.execute("UPDATE push_out SET created_at=? WHERE id=(SELECT max(id) FROM push_out)", (stamp.strftime(db.TS),))
    return [json.loads(r["payload"])["notification"] for r in con.execute("SELECT payload FROM push_out ORDER BY id")]


def suite_push(res: Result) -> None:
    """«Cerere nouă»: в той же транзакции, не чаще раза в десять минут, без имён; остальное — ежечасно."""
    minute = timedelta(minutes=1)
    _fresh()
    with _mem() as con, _on():
        code = _ready(con)
        con.execute("INSERT INTO accounts(id, provider, subject, email, created_at) VALUES('a1', 'email', 'd@x.md', 'd@x.md', '2026-01-01T00:00:00Z')")
        con.execute("INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES('a1', 'c1', '2026-01-01T00:00:00Z')")
        con.execute("INSERT INTO push_subs(id, account_id, endpoint, p256dh, auth, events, created_at, seen_at) "
                    "VALUES('s1', 'a1', 'https://x', 'p', 'a', ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                    (push.events_text({"cereri"}),))
        _send(con, _body(code, 1))
        res.check("первая заявка — одно уведомление", len(_outbox(con, NOW)), 1)
        for n, m in ((2, 1), (3, 9)):
            _send(con, _body(code, n, by=n), NOW + m * minute)
        res.check("ещё две за десять минут — молчок", len(_outbox(con)), 1)
        cereri.hourly(con, NOW + 60 * minute)
        said = _outbox(con, NOW + 60 * minute)
        res.ok("ежечасный проход называет обе одним числом", len(said) == 2 and "2" in said[1]["title"] + said[1]["body"], said)
        cereri.hourly(con, NOW + 120 * minute)
        res.check("названное второй раз не называется", len(_outbox(con)), 2)
        text = json.dumps(said, ensure_ascii=False)
        res.ok("в тексте ни номера заявки, ни устройства; ведёт в кабинет",
               not any(t in text for t in (_id(1), _id(2), CT[:20])) and all("/cont" in n["navigate"] for n in said), said)
        con.execute("UPDATE push_subs SET events=?", (push.events_text({"plata"}),))
        _send(con, _body(code, 4, by=4), NOW + 300 * minute)
        res.check("галочки нет — уведомления нет", len(_outbox(con)), 2)


# ---------- через сервер ----------


def _post(c: Client, path: str, data, headers: dict | None = None) -> tuple:
    r = c._do(path, data if isinstance(data, bytes) else json.dumps(data).encode(), {"Content-Type": "application/json", **(headers or {})})
    return r.status, json.loads(r.body)


def _prog(device: str = PC1, token: str = "tok-c1") -> dict:
    return {"Authorization": f"Bearer {token}", "X-DentPilot-Device": device, "User-Agent": "DentPilot/2.34.1"}


def _open(s: Server, cid: str = "c1", code: str = "ABCDEF") -> None:
    _put(s, cid, code, cereri_on=1)
    _sql(s, "UPDATE clinics SET renew_token=? WHERE id=?", f"tok-{cid}", cid)


def _cut(s: Server, path: str) -> None:
    """Запрос, у которого после начала тела пропала связь."""
    host, port = s.url.removeprefix("http://").split(":")
    head = "".join(f"{k}: {v}\r\n" for k, v in _prog().items())
    with socket.create_connection((host, int(port)), timeout=5) as c:
        c.sendall(f"POST {path} HTTP/1.1\r\nHost: {host}\r\n{head}Content-Length: 900\r\n\r\n{{".encode())
        time.sleep(0.3)


def suite_server(res: Result) -> None:
    """Весь путь по сети: ключ, страница, заявка, забор, ответ, состояние; что видно в журнале и в базе."""
    with _switched(True) as env, Server(env=env, log_level="info") as s:
        _open(s)
        anon = Client(s.url)
        res.check("ключа нет — страница без формы, с телефоном",
                  ("id='forma'" in (page := anon.get("/app/cerere/ABCDEF").body), "Sună" in page), (False, True))
        res.check("провод без токена и с чужим — отказ",
                  [_post(anon, "/v1/app/take", {}, h)[0] for h in ({}, _prog(token="nu"))], [401, 401])
        res.check("программа объявила ключ", _post(anon, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog()),
                  (200, {"ok": True, "lost": 0}))
        res.check("другой компьютер узнаёт об открытом разделе из любого отказа",
                  [(st, d["code"], d.get("cereri")) for st, d in (
                      _post(anon, f"/v1/app/{op}", {"kid": kid, "pk": K2["pk"], "kinds": KINDS}, _prog(device=PC2))
                      for op, kid in (("key", K2["kid"]), ("take", "")))],
                  [(409, "key_elsewhere", {"visible": True, "on": True})] * 2)
        r = anon.get("/app/cerere/abcdef?s=qr")
        body = next(n for n in _Tree(r.body).all if n[0] == "body")[1]
        res.check("страница: адресат шифровки и источник", (body["data-clinic"], body["data-kid"], body["data-pk"], body["data-src"]),
                  ("c1", K1["kid"], K1["pk"], "qr"))
        res.check("страница проходит свою политику: ни стиля, ни скрипта строкой", _loose(r.body), LINK_OUT)
        res.ok("страница не хранится", "no-store" in r.headers.get("cache-control", ""), r.headers)
        send = _body("ABCDEF", 1, form=body["data-form"], src="qr")
        res.check("заявка принята", _post(anon, "/app/api/cerere", send), (200, {"ok": True, "st": "wait"}))
        res.check("с чужого сайта — отказ", _post(anon, "/app/api/cerere", _body("ABCDEF", 2, by=2, form=body["data-form"]),
                                                  {"Origin": "https://evil.example"})[1].get("code"), "unknown")
        res.check("тело больше предела", _post(anon, "/app/api/cerere", b"{" + b" " * 9000), (413, {"ok": False, "code": "too_big"}))
        res.check("не JSON", _post(anon, "/app/api/cerere", b"\xff\x00")[1]["code"], "unknown")
        with ThreadPoolExecutor(6) as pool:
            same = list(pool.map(lambda _: _post(anon, "/app/api/cerere", _body("ABCDEF", 21, by=21, form=body["data-form"])), range(6)))
            many = list(pool.map(lambda n: _post(anon, "/app/api/cerere", _body("ABCDEF", n, by=22, form=body["data-form"])), range(31, 37)))
        res.check("шесть отправок разом: тот же номер — одна заявка, разные с одного телефона — тоже одна",
                  (same, sorted(h for h, _ in many), _sql(s, "SELECT count(*) FROM app_in WHERE id<>?", _id(1))),
                  ([(200, {"ok": True, "st": "wait"})] * 6, [200] + [429] * 5, [(2,)]))
        _sql(s, "DELETE FROM app_in WHERE id<>?", _id(1))
        res.check("скан сосчитан заявкой", _sql(s, "SELECT scans, cereri FROM qr_stats"), [(0, 1)])
        res.check("состояние — ждёт", json.loads(anon.get(f"/app/api/cerere/{_id(1)}").body), {"ok": True, "st": "wait"})
        items = _post(anon, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, _prog())[1]["items"]
        res.check("программа забрала шифровку как есть", [(i["id"], i["enc"], i["ct"], i["src"]) for i in items], [(_id(1), ENC, CT, "qr")])
        _post(anon, "/v1/app/answer", {"items": [{"id": _id(1), "st": "booked"}]}, _prog())
        res.check("пациент видит итог", json.loads(anon.get(f"/app/api/cerere/{_id(1)}").body)["st"], "booked")
        _sql(s, "UPDATE app_in SET answered_at='2026-01-01T00:00:00Z'")
        same = {n: (r.status, r.body, r.headers.get("cache-control")) for n, r in {
            "стёртый": anon.get(f"/app/api/cerere/{_id(1)}"), "свободный": anon.get(f"/app/api/cerere/{_id(5)}"),
            "не номер": anon.get("/app/api/cerere/x")}.items()}
        res.check("стёртый, свободный и негодный номер отвечают одинаково", (len(set(same.values())), same["стёртый"][0]), (1, 404))
        res.check("«fals» по сети", _post(anon, "/v1/app/block", {"id": _id(1)}, _prog()), (200, {"ok": True}))
        res.check("тело провода больше предела и не JSON",
                  [_post(anon, "/v1/app/answer", b, _prog())[1]["code"] for b in (b"[" * 70000, b"nu")], ["too_big", "bad_json"])
        for path in ("/v1/app/take", "/app/api/cerere"):
            _cut(s, path)
        time.sleep(0.5)
        log, dump = s.log(), _dump(s)
        res.check("связь оборвалась посреди тела — одна строка в журнале, без следа", (log.count("body cut"), "Traceback" in log), (2, False))
        res.ok("журнал доступа пишется, номер заявки в нём закрыт",
               "/app/api/cerere/<cod>" in log and _id(1) not in log and _id(5) not in log, log[-1500:])
        res.ok("в журнале ни шифровки, ни устройства, ни ключа", not any(x in log for x in (CT[:24], send["dev"], K1["pk"][:24])))
        res.ok("после ответа шифровки нет и в базе", CT[:24] not in dump)


# политика конфиденциальности — на сайте: единственный внешний адрес страницы заявки
LINK_OUT = ["a href=https://dentpilot.md/privacy.html#cereri"]


def suite_lock(res: Result) -> None:
    """Каждый из `/v1/app/*` при занятом замке записи ждёт соседа."""
    with _switched(True) as env:
        # сверка токена пишет флот и дождалась бы соседа сама: без неё виден замок самой работы
        with open(f"{env['PYTHONPATH']}/sitecustomize.py", "a", encoding="utf-8") as f:
            f.write("import app.db as d, app.routes_program as p\n"
                    "def _read(request):\n"
                    "    with d.connect() as con:\n"
                    "        return con.execute(\"SELECT * FROM clinics WHERE id='c1'\").fetchone(), None\n"
                    "p._sms_clinic = _read\n")
        with Server(env=env) as s:
            _open(s)
            anon = Client(s.url)
            key = {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}
            _post(anon, "/v1/app/key", key, _prog())
            _sql(s, "INSERT INTO app_in(id, clinic_id, kind, kid, dev, enc, ct, at) VALUES(?,'c1','cerere',?,?,?,?,?)",
                 _id(1), K1["kid"], _id(1), ENC, CT, db.now_iso())
            for op, body in (("take", {"kid": K1["kid"], "kinds": KINDS}), ("answer", {"items": [{"id": _id(1), "st": "open"}]}),
                             ("block", {"id": _id(1)}), ("key", {**key, "kinds": KINDS[:1]})):
                waits(res, s, f"/v1/app/{op}", lambda op=op, body=body: anon._do(
                    f"/v1/app/{op}", json.dumps(body).encode(), {"Content-Type": "application/json", **_prog()}), 200)
            res.check("и каждый записал своё", (_sql(s, "SELECT st, taken_at IS NOT NULL FROM app_in"),
                                                _sql(s, "SELECT count(*) FROM app_blocks"), _sql(s, "SELECT kinds FROM app_keys")),
                      ([("fals", 1)], [(1,)], [("cerere",)]))
            _quiet(res, s)


def suite_off(res: Result) -> None:
    """Раздел закрыт: адреса, как несуществующие; «нет сети», галочки и карточка — прежние."""
    with _switched(False) as env, Server(env=env) as s:
        _open(s)
        anon, admin = Client(s.url), Client(s.url).login()
        nowhere, before = anon.get("/nu-exista"), _dump(s)
        got = [anon.get(p) for p in ("/app/cerere/ABCDEF", f"/app/api/cerere/{_id(1)}", "/app/cerere.js", "/app/cerere.css", "/app/seal.js")]
        got += [anon._do(f"/v1/app/{op}", b"{}", _prog()) for op in ("key", "take", "answer", "block")]
        got.append(anon._do("/app/api/cerere", b"{}", {"Content-Type": "application/json"}))
        res.check("выключен: адреса заявок отвечают как несуществующий", {(r.status, r.body) for r in got}, {(404, nowhere.body)})
        res.ok("выключен: в базу ничего не пишется", _dump(s) == before)
        res.ok("выключен: в админке ни крана, ни чисел", "Стоп-кран заявок" not in admin.get("/admin").body
               and admin.post("/admin/cereri", action="stop").status == 404)
    with _on(False):
        page = views.offline_page()
    res.ok("выключен: «нет сети» — только слова кабинета", "data-off" not in page and views.PWA_T["off_app"][0] not in page)
    with _on():
        page = views.offline_page()
        res.ok("включён: «нет сети» — и слова пациента, на двух языках",
               all(t in page for t in (*views.PWA_T["off_app"], views.PWA_T["off_text"])))


def suite_cabinet(res: Result) -> None:
    """Переключатель кабинета, галочка уведомлений один раз, стоп-кран и числа админки."""
    with _switched(True) as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        page = c.get("/cont").body
        res.ok("заявки ещё не включены, программа старая: сперва версия, а не «vin în program»",
               views.CERERI_FROM in page and "Cererile vin criptate în program" not in page)
        _sql(s, "INSERT INTO push_subs(id, account_id, endpoint, p256dh, auth, events, created_at, seen_at) SELECT 's1', id, "
                "'https://x', 'p', 'a', ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z' FROM accounts LIMIT 1",
             push.events_text({"plata"}))
        events = lambda: _sql(s, "SELECT events FROM push_subs")[0][0].split()     # noqa: E731
        base = {**FORM, "cereri_seen": "1"}
        r = c.post("/cont/fisa", **base, cereri="1")
        res.check("включили при старой программе: «сохранено» и галочка у подписок", (_msg(r), "cereri" in events()), ("card_saved", True))
        page = c.get(r.location).body
        res.ok("программа ещё старая — кабинет говорит, когда появится кнопка", views.CERERI_FROM in page
               and views.CONT_MSG["cereri_on"] not in page)
        _post(Client(s.url), "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog(token=_token_of(s, cid)))
        _sql(s, "UPDATE push_subs SET events=?", push.events_text({"plata"}))
        res.check("выключили", _msg(c.post("/cont/fisa", **base)), "cereri_off")
        res.check("программа объявила ключ — слова о «Cereri»", _msg(c.post("/cont/fisa", **base, cereri="1")), "cereri_on")
        res.ok("включили снова: снятую человеком галочку не возвращаем", "cereri" not in events())
        res.check("страница без переключателя заявки не выключает",
                  (_msg(c.post("/cont/fisa", **FORM)), _sql(s, "SELECT cereri_on FROM clinic_cards")), ("card_saved", [(1,)]))
        admin = Client(s.url).login()
        res.check("стоп-кран: без входа, с чужого сайта, чужое слово, чужая клиника",
                  [Client(s.url).post("/admin/cereri", action="stop").status,
                   admin.post("/admin/cereri", {"Origin": "https://evil.example"}, action="stop").status,
                   admin.post("/admin/cereri", action="x").status, admin.post("/admin/cereri", action="stop", cid="nu").status],
                  [303, 403, 400, 404])
        res.check("отказы крана не сдвинули", _sql(s, "SELECT count(*) FROM offer_stops"), [(0,)])
        admin.post("/admin/cereri", action="stop", cid=cid)
        stop = "Cererile sunt oprite temporar de DentPilot"
        res.ok("стоп-кран клиники: слова в кабинете", stop in c.get("/cont").body)
        admin.post("/admin/cereri", action="start", cid=cid)
        admin.post("/admin/cereri", action="stop")
        res.ok("общий стоп-кран: слова в кабинете и в карточке клиники",
               stop in c.get("/cont").body and "остановлено для всех клиник" in admin.get(f"/admin/clinics/{cid}").body)
        admin.post("/admin/cereri", action="start")
        res.ok("кран снят: слов нет", stop not in c.get("/cont").body)
        now = datetime.now(timezone.utc)
        for n, d in ((1, 0), (2, 3), (3, 40)):
            _sql(s, "INSERT INTO app_in(id, clinic_id, kind, kid, enc, ct, at, dev) VALUES(?,?,'cerere',?,?,?,?,?)", _id(n), cid,
                 K1["kid"], ENC, CT, (now - timedelta(days=d)).strftime(db.TS), _id(90 + n))
        for a, b in (("x", "y"), ("y", "x")):
            _sql(s, "INSERT INTO audit(at, who, what, clinic_id, detail) VALUES(?,'program','app_key',?,?)", now.strftime(db.TS), cid, f"{a} {b}")
        page = admin.get(f"/admin/clinics/{cid}").body
        res.ok("админка: числа и тревоги", "Заявки: сегодня 1, за 30 дней 2, ждут программу 2" in page
               and "Заявки ждут 3 дней: программа клиники не выходит на связь" in page
               and "Ключ заявок меняет компьютер" in page)
        listing = admin.get("/admin").body
        res.ok("список клиник: общий кран и числа за день", "Стоп-кран заявок — все клиники" in listing
               and "<td>1</td><td>2</td><td>2</td>" in listing)
        res.ok("в админке ни номера заявки, ни устройства, ни шифровки",
               not any(x in page + listing for x in (_id(1), _id(91), CT[:24])))


def suite_jobs(res: Result) -> None:
    """Чистка едет ежечасной задачей; её сбой не останавливает остальное и не выносит текста ошибки."""
    real, said = cereri.hourly, []

    class Catch(logging.Handler):
        def emit(self, record):
            said.append(self.format(record))

    def broken(_con, _now):
        raise RuntimeError(" ".join(TRACE))

    with _mem() as con:
        class Same:
            def __enter__(self):
                return con

            def __exit__(self, *_exc):
                return False

        connect, push_all, settle, h = db.connect, jobs._push, jobs.settle_cards, Catch()
        db.connect, jobs._push, jobs.settle_cards = lambda **_kw: Same(), lambda rep: said.append("push"), lambda *a, **k: None
        jobs.log.addHandler(h)
        try:
            _clinic(con)
            con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, enc, ct, at, st) VALUES(?,'c1','cerere','k','e','c',"
                        "'2020-01-01T00:00:00Z','open')", (_id(1),))
            rep = jobs.cards()
            res.check("ежечасная задача стёрла заявку старше срока", (rep.cereri, rep.failed), (1, []))
            cereri.hourly = broken
            said.clear()
            rep = jobs.cards()
            res.ok("сбой чистки: уведомления ушли, задача говорит об ошибке, текста ошибки нет нигде",
                   rep.failed == [("cereri", "RuntimeError")] and "push" in said and not any(t in " ".join(said) for t in TRACE), said)
        finally:
            db.connect, jobs._push, jobs.settle_cards, cereri.hourly = connect, push_all, settle, real
            jobs.log.removeHandler(h)


def _walk(node) -> list:
    return [] if isinstance(node, str) else [node, *(x for k in node[2] for x in _walk(k))]


def suite_page(res: Result) -> None:
    """Страница по часам клиники: плитки дней, части дня, два языка, кнопка на карточке."""
    at = lambda t: datetime.fromisoformat(t).replace(tzinfo=timezone.utc)       # noqa: E731
    got, shut = cereri_page.days(HOURS, at("2026-12-24T10:30"))
    res.check("четверг, 12:30: сегодня без утра и с остатком дня, воскресенье закрыто",
              ([f"{d['day']:%d}" for d in got], got[0]["parts"], got[2]["parts"], shut),
              (["24", "25", "26", "28", "29"], ["", "13–15", "15–19", "13–19"], ["09–12", "12–14", "", "09–14"], [6]))
    res.check("вечером, когда до закрытия меньше часа, — с завтрашнего дня",
              f"{cereri_page.days(HOURS, at('2026-12-24T16:30'))[0][0]['day']:%d}", "25")
    res.check("часы не указаны — пять дней подряд, без часов", (len(cereri_page.days([[]] * 7, at("2026-12-24T10:30"))[0]),
                                                                  cereri_page.days([[]] * 7, at("2026-12-24T10:30"))[0][0]["parts"]), (5, ["*"] * 4))
    lunch = [["09:00", *p, "19:00"] for p in (["11:00", "11:30"], ["12:00", "15:00"], ["11:00", "15:30"], ["13:00", "14:00"], ["13:00", "14:00"])] + [["09:00", "14:00"], []]
    res.check("перерыв: часть дня целиком в нём недоступна, остальные — без его часов",
              [cereri_page._parts(d) for d in (lunch[1], lunch[2], lunch[3])],
              [["09–12", "", "15–19", "09–12, 15–19"], ["09–11", "", "15:30–19", "09–11, 15:30–19"],
               ["09–12", "12–13, 14–15", "15–19", "09–13, 14–19"]])
    res.check("сегодня перед самым перерывом — остаток дня после него", cereri_page.days(lunch, at("2026-12-24T10:30"))[0][0]["parts"],
              ["", "14–15", "15–19", "14–19"])
    ends = lambda t, h=HOURS: [f"{d['day']}" for d in cereri_page.span(h, at(t))][::len(cereri_page.span(h, at(t))) - 1]      # noqa: E731
    res.check("календарь: два месяца, конец короткого месяца, високосный год", [ends(t) for t in ("2027-01-11T10:00", "2026-12-31T10:00", "2027-12-30T10:00")],
              [["2027-01-11", "2027-03-11"], ["2026-12-31", "2027-02-28"], ["2027-12-30", "2028-02-29"]])
    res.check("«сегодня» — по Кишинёву, не по UTC", (ends("2026-12-31T21:59")[0], ends("2026-12-31T22:00")), ("2026-12-31", ["2027-01-01", "2027-03-01"]))

    def sheet(hours, t):
        page_ = _Tree(cereri_page._calendar(hours, at(t))).root
        cells = {x[1]["data-zi"]: x[1] for x in _walk(page_) if x[1].get("data-zi")}
        return page_, cells
    leaf, cells = sheet(HOURS, "2026-12-24T16:30")
    res.check("плитки и календарь — одни часы", [cells[f"{d['day']}"].get("data-parti") for d in cereri_page.days(HOURS, at("2026-12-24T16:30"))[0]],
              ["|".join(d["parts"]) for d in cereri_page.days(HOURS, at("2026-12-24T16:30"))[0]])
    res.check("закрыты: сегодня без часов — без зачёркивания, воскресенья — зачёркнуты",
              (cells["2026-12-24"], {k for k, a in cells.items() if a.get("class") == "off"} == {k for k in cells if datetime.fromisoformat(k).weekday() == 6},
               sum("data-parti" in a for a in cells.values())),
              ({"type": "button", "tabindex": "-1", "data-zi": "2026-12-24", "aria-disabled": "true"}, True, len(cells) - 1 - 9))
    res.check("число стоит под своим днём недели", {datetime.fromisoformat(x[1]["data-zi"]).weekday() - i for tr in _walk(leaf) if tr[0] == "tr"
                                                    for i, td in enumerate(tr[2]) for x in _walk(td) if x[1].get("data-zi")}, {0})
    res.check("у месяцев одна высота листа", {sum(x[0] == "tr" for x in _walk(t)) for t in _walk(sheet(HOURS, "2027-01-11T10:00")[0]) if t[0] == "table"}, {6})
    said = lambda hours, l: _text(next(x for x in _walk(sheet(hours, "2027-01-11T10:00")[0]) if x[1].get("id") == "foaie-d"), l).strip()    # noqa: E731, E741
    res.check("причина и предел — словами", [said(h, l) for h in (HOURS, [*HOURS[:5], [], []], [[]] * 7) for l in ("ro", "ru")],                # noqa: E741
              ["Duminica clinica este închisă. Puteți alege o zi până la 11 martie.", "По воскресеньям клиника закрыта. Можно выбрать день до 11 марта включительно.",
               "Sâmbăta și duminica clinica este închisă. Puteți alege o zi până la 11 martie.",
               "По субботам и воскресеньям клиника закрыта. Можно выбрать день до 11 марта включительно.",
               "Puteți alege o zi până la 11 martie.", "Можно выбрать день до 11 марта включительно."])
    res.check("часов нет — открыты все дни", {a.get("data-parti") for a in sheet([[]] * 7, "2026-12-24T10:30")[1].values()}, {"*|*|*|*"})
    with _mem() as con, _on():
        code = _ready(con)
        crd = catalog.by_code(con, code, NOW)
        to = cereri.target(con, code, NOW)
        page = cereri_page.page({**crd, "name": "<b>X</b>'\""}, to, "m", "", NOW)
        res.ok("имя клиники на странице — текстом", "<b>X</b>'" not in page and "&lt;b&gt;X" in page)
        tree = _Tree(cereri_page.page(crd, to, "m", "", NOW)).root
        ro, ru = _text(tree, "ro"), _text(tree, "ru")
        res.ok("на каждом языке — только свой", not re.search("[а-яё]", re.sub(r"\bRU\b|Русский", "", ro))
               and not re.search("[ăâîșț]", ru.replace("Chișinău", "")), (ro[:300], ru[:300]))
        now = at("2026-12-24T10:30")
        plain, late = (catalog_page.clinic(crd, t, False) for t in (now, at("2026-12-24T20:00")))
        res.ok("карточка: кнопка заявки; закрытой клинике — «оставьте заявку»",
               f"/app/cerere/{code}" in plain and catalog_page.T["ask_t"][0] in plain and catalog_page.T["ask_shut"][0] in late)
        none = catalog_page.clinic({**crd, "cereri": False}, now, False)
        res.ok("заявок не принимает — кнопки нет", "/app/cerere/" not in none and catalog_page.T["phone_only"][0] in none)


_RUN = r"""
import fs from "node:fs";
const D = JSON.parse(fs.readFileSync("in.json", "utf8"));
const ATTR = /\[([\w-]+)(?:="?([^\]"]*)"?)?\]/g;
class El {
  constructor(n, up) {
    [this.tag, this.a] = n; this.up = up; this.on = {};
    this.kids = n[2].map((k) => typeof k === "string" ? k : new El(k, this));
    this.checked = "checked" in this.a; this.disabled = false; this.value = this.a.value || ""; const el = this;
    this.dataset = new Proxy({}, {get: (_, k) => el.a["data-" + k], set: (_, k, v) => { el.a["data-" + k] = String(v); return true; }});
  }
  get id() { return this.a.id || ""; } get name() { return this.a.name || ""; } get parentElement() { return this.up; }
  setAttribute(k, v) { this.a[k] = String(v); } getAttribute(k) { return this.a[k] ?? null; }
  get tabIndex() { return Number(this.a.tabindex); } set tabIndex(v) { this.a.tabindex = String(v); }
  get classList() { const el = this, has = (c) => (el.a.class || "").split(" ").includes(c);
    return {contains: has, toggle(c, on) { el.a.class = (el.a.class || "").split(" ").filter((x) => x && x !== c).concat(on ? [c] : []).join(" "); }}; }
  closest(sel) { for (let x = this; x; x = x.up) if (x.one(sel)) return x; return null; }
  get cellIndex() { return this.up.kids.indexOf(this); }
  get showModal() { return this.tag === "dialog" && !noDialog ? () => { this.open = true; } : undefined; }
  close() { if (this.open) { this.open = false; soon(() => (this.on.close || []).forEach((f) => f())); } }
  get hidden() { return "hidden" in this.a; } set hidden(v) { if (v) this.a.hidden = ""; else delete this.a.hidden; }
  get textContent() { return this.kids.map((k) => typeof k === "string" ? k : k.textContent).join(""); } set textContent(v) { this.kids = [v]; }
  addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f); }
  walk() { return this.kids.flatMap((k) => typeof k === "string" ? [] : [k, ...k.walk()]); }
  one(sel) {
    let s = sel;
    if (s.includes(":not(:disabled)")) { if (this.disabled) return false; s = s.replace(":not(:disabled)", ""); }
    if (s.includes(":checked")) { if (!this.checked) return false; s = s.replace(":checked", ""); }
    for (const [, k, v] of s.matchAll(ATTR)) if (!(k in this.a) || (v !== undefined && this.a[k] !== v)) return false;
    s = s.replace(ATTR, "");
    const m = /^(\w*)(?:#([\w-]+))?(?:\.([\w-]+))?$/.exec(s);
    if (!m) throw new Error("selector " + sel);
    return (!m[1] || m[1] === this.tag) && (!m[2] || m[2] === this.id) && (!m[3] || (this.a.class || "").split(" ").includes(m[3]));
  }
  querySelectorAll(sel) {
    if (sel.startsWith(":scope > ")) return this.kids.filter((k) => typeof k !== "string" && k.one(sel.slice(9)));
    const parts = sel.split(" ");
    if (parts.length === 2) return this.querySelectorAll(parts[0]).flatMap((x) => x.querySelectorAll(parts[1]));
    return this.walk().filter((k) => k.one(sel));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  focus() { focused = this.a["data-zi"] || this.id || this.name || this.tag; } scrollIntoView() {}
}
let focused = "", n = 0, polls = 0, noDialog = false, depth = 0;
const later = globalThis.setTimeout; globalThis.setTimeout = (f, ms) => { if (ms === 30000) polls++; return later(f, ms); };
// закрытие листа и «назад» идут цепочкой: занятая машина исполнила бы ожидание раньше её второго шага
let chain = 0; const soon = (f) => { chain++; later(() => { chain--; f(); }); };
const wait = async () => { do await new Promise((r) => setTimeout(r, 25)); while (chain); };
const tick = async (ok) => { for (let i = 0; i < 80 && !ok(); i++) await wait(); };
async function open(o) {
  const root = new El(structuredClone(D[o.page || "form"]), null), html = root.querySelector("html"), body = root.querySelector("body"), ev = {};
  body.dataset.seal = o.noSeal ? "./nu.mjs" : "./seal.mjs"; html.lang = o.lang || "ro"; focused = "";
  const calls = [], mem = o.mem || {}, replies = o.replies || [];
  const set = (k, v) => Object.defineProperty(globalThis, k, {value: v, configurable: true, writable: true});
  set("document", {documentElement: html, body, visibilityState: "visible", addEventListener: (t, f) => { ev[t] = f; },
    getElementById: (id) => root.walk().find((e) => e.id === id) || null,
    querySelector: (s) => root.querySelector(s), querySelectorAll: (s) => root.querySelectorAll(s)});
  set("localStorage", {getItem(k) { if (o.closed) throw new Error("closed"); return k in mem ? mem[k] : null; },
                       setItem(k, v) { if (o.closed) throw new Error("closed"); mem[k] = v; }});
  set("navigator", {onLine: !o.offline, standalone: o.standalone}); const win = {}; depth = 0;
  const kept = []; const held = []; set("window", {dp: {keep: (c, n) => kept.push([c, n]), works: () => !o.closed, visits: () => o.visits || [], hold: (...a) => held.push(a)}, scrollTo() {}, addEventListener: (t, f) => { win[t] = f; }});
  set("history", {pushState() { depth++; }, back() { soon(() => { depth--; win.popstate({}); }); }});
  set("fetch", async (url, q) => {
    calls.push({url, body: q && q.body ? JSON.parse(q.body) : null});
    const a = replies.shift() || {drop: true};
    if (a.hold) await a.hold;
    if (a.drop) throw new TypeError("network");
    return {ok: (a.status || 200) < 400, status: a.status || 200, json: async () => a.json};
  });
  await import("./cerere.mjs?n=" + n++);
  const $ = (id) => root.walk().find((e) => e.id === id), seen = (e) => { for (let x = e; x; x = x.up) if (x.hidden) return false; return true; };
  const pick = (name, v) => { const all = root.querySelectorAll("input[name=" + name + "]"), el = all.find((x) => v === undefined ? !x.disabled : x.value === v);
    all.forEach((x) => { x.checked = x === el; }); $("forma").on.change.forEach((f) => f({target: el})); };
  await tick(() => !$("stare").hidden || ($("forma") && !$("forma").hidden) || (o.noSeal && ++o.spin > 8));
  const day = (iso) => root.querySelector(`#foaie [data-zi="${iso}"]`), on = (id, t, e) => $(id).on[t].forEach((f) => f(e));
  const cal = {day, open: () => on("alta", "click", {}), tap: async (b) => { on("foaie", "click", {target: b}); await wait(); },
    key: (key) => { on("foaie", "keydown", {key, target: day(focused), preventDefault() {}}); return focused; }, step: (id) => on(id, "click", {}),
    month: () => root.querySelectorAll("#foaie table").filter((e) => !e.hidden).map((e) => e.a["data-luna"]).join(),
    now: () => [!!$("foaie").open, depth, $("departe").value, root.querySelectorAll(".alta-n").filter((e) => !e.hidden).map((e) => e.querySelector(".ro").textContent).join()],
    tiles: () => root.querySelectorAll("input[name=zi]").filter((e) => e.checked).map((e) => e.value).join(),
    parts: () => root.querySelectorAll("input[name=parte]").map((e) => (e.disabled ? "-" : e.checked ? "+" : "") + e.up.querySelector("[data-ore]").textContent)};
  const p = {root, $, mem, kept, held, calls, ev, pick, seen, html, cal,
    fill(v = {}) { if (v.fost) pick("fost", v.fost); pick("zi"); pick("parte", v.parte || "oricand"); pick("motiv", "durere"); $("nume").value = v.nume ?? " Ana  Exemplu "; $("tel").value = v.tel ?? "+373 00 000 081"; $("acord").checked = v.acord ?? true; },
    async send() { const was = calls.length; $("forma").on.submit[0]({preventDefault() {}}); await tick(() => !$("trimite").disabled); return calls.slice(was); },
    word: (l) => root.querySelectorAll("[data-cod]").filter(seen).map((e) => e.a["data-cod"]).join(),
    state: () => root.querySelectorAll(".chip").filter((e) => seen(e) && e.a["data-st"]).map((e) => e.a["data-st"]).join(),
    errors: () => root.querySelectorAll(".err").filter(seen).map((e) => e.id.slice(2))};
  return p;
}
const out = {}, ok = {json: {ok: true, st: "wait"}}, no = (code, status = 409, more = {}) => ({status, json: {ok: false, code, ...more}});
const form = (p) => p.seen(p.$("forma")), list = (p) => JSON.parse(p.mem["dp-cereri"] || "[]");
let p = await open({}), got;
out.start = {form: form(p), fara: p.seen(p.$("fara")), shut: p.root.querySelectorAll("input[name=parte]").filter((e) => e.disabled).length};
got = await p.send(); out.empty = {errors: p.errors(), focused, sent: got.length};
p.fill({tel: "12", nume: "..."}); got = await p.send(); out.bad = {errors: p.errors(), sent: got.length};
p.pick("zi"); out.parts = p.root.querySelectorAll("input[name=parte]").map((e) => [e.disabled, e.up.querySelector("[data-ore]").textContent]);
const K = D.keys, seal = await import("./seal.mjs");
const sk = (k) => { const r = Buffer.from(k.pk, "base64url"), u = (b) => b.toString("base64url");
  return crypto.subtle.importKey("jwk", {kty: "EC", crv: "P-256", x: u(r.subarray(1, 33)), y: u(r.subarray(33)), d: k.d}, {name: "ECDH", namedCurve: "P-256"}, false, ["deriveBits"]); };
async function read(b, k) {
  const {info, aad} = seal.bind("cerere", {clinic: "c1", kid: b.kid, ref: b.id});
  const me = {sk: await sk(k), pk: k.pk};
  return JSON.parse(new TextDecoder().decode(await seal.hpkeOpen({me, info, aad, enc: b.enc, ct: seal.unb64(b.ct, 1536)})));
}
p = await open({replies: [ok, {json: {ok: true, st: "open"}}]}); p.fill(); got = await p.send();
const sent = got[0].body, raw = JSON.stringify(got[0]);
out.sent = {kept: p.kept, n: got.length, url: got[0].url, keys: Object.keys(sent).sort(), body: await read(sent, K.clinic), leak: ["Ana", "00000081", "durere"].filter((x) => raw.includes(x)),
  form: form(p), state: p.state(), done: p.seen(p.root.querySelector(".done")), nume: p.$("s-nume").textContent, tel: p.$("s-tel").textContent,
  motiv: p.$("s-motiv").querySelector(".ro").textContent, zi: p.$("s-zi").querySelector(".ro").textContent, mem: {...p.mem}, id: sent.id, focused};
p.ev.visibilitychange(); await tick(() => p.state() === "open"); out.asked = [p.state(), p.calls.at(-1).url];
const mem = {...p.mem};
p = await open({mem: {...mem}, replies: [{json: {ok: true, st: "booked"}}]}); await tick(() => p.state() === "booked");
out.back = {state: p.state(), form: form(p), now: p.root.querySelectorAll("#stare [data-now]").some(p.seen), again: p.seen(p.$("noua")), st: list(p)[0].st};
const st = (st) => ({json: {ok: true, st}}), had = (...all) => ({"dp-cereri": JSON.stringify(all.map(([id, st, ago]) => ({id, c: "ABCDEF", st, at: Date.now() - (ago || 0)})))});
const view = (p) => [p.state(), form(p), p.seen(p.$("noua"))], back = async (p, ok) => { p.ev.visibilitychange(); await tick(ok); await wait(); };
out.reopen = {};
for (const was of ["closed", "booked", "unread", "expired"]) { p = await open({mem: had([sent.id, was]), replies: [st("open")]}); await tick(() => p.state() === "open");
  out.reopen[was] = [...view(p), p.seen(p.root.querySelector(".done")), list(p)[0].st, p.calls.length]; }
polls = 0; p = await open({mem: had([sent.id, "closed"]), replies: [st("closed"), st("closed"), st("open")]}); await wait();
await back(p, () => p.calls.length === 2); out.quiet = [p.calls.length, polls, ...view(p)];
await back(p, () => p.state() === "open"); out.back2 = [p.calls.length, polls, ...view(p)];
out.kept = [];
for (const was of ["closed", "booked"]) { p = await open({mem: had([sent.id, was]), replies: [no("gone", 404)]}); await wait(); out.kept.push(p.state(), list(p)[0].st); }
p = await open({mem: had([sent.id, "gone"])}); await wait(); out.final = p.calls.length;
out.click = {};
for (const [k, a] of [["open", st("open")], ["closed", st("closed")], ["drop", {drop: true}]]) { p = await open({mem: had([sent.id, "closed"]), replies: [st("closed"), a]}); await wait();
  await p.$("noua").on.click[0]({}); out.click[k] = [p.state(), form(p), p.$("noua").disabled]; }
p = await open({mem: had(["A".repeat(22), "closed", 7200000], ["B".repeat(22), "closed", 3600000]), replies: [st("closed"), st("open")]}); await tick(() => p.state() === "open");
out.older = [...view(p), list(p).at(-1).id[0], p.calls.length];
p = await open({mem: had(["A".repeat(22), "closed", 90000000], ["B".repeat(22), "closed"]), replies: [st("closed")]}); await wait(); out.old_day = p.calls.length;
let free; const hold = new Promise((r) => { free = r; });
p = await open({mem: had([sent.id, "closed"]), replies: [st("closed"), {hold, ...st("open")}, st("closed"), ok]}); await wait();
p.ev.visibilitychange(); await p.$("noua").on.click[0]({}); p.fill(); got = await p.send(); free(); await wait(); await wait();
out.race = [p.state(), list(p).at(-1).id === got[0].body.id, list(p).length];
out.proba = [["form", {}], ["wait", {mem: had([sent.id, "wait"]), replies: [st("wait")]}]];
for (const row of out.proba) { p = await open(row[1]); await wait(); row[1] = [p.root.querySelectorAll(".beta").filter(p.seen).length, p.root.querySelectorAll(".proba").filter(p.seen).length, p.root.querySelectorAll(".silent").filter(p.seen).length]; }
const far = out.far = {};
p = await open({replies: [ok]}); far.idle = p.cal.now(); p.cal.open(); far.open = [...p.cal.now(), focused, p.cal.month()];
await p.cal.tap(p.cal.day("2026-12-27")); far.shut = p.cal.now();
far.keys = ["ArrowLeft", "ArrowRight", "ArrowDown", "End", "Home", "PageDown", "PageDown", "PageDown", "ArrowDown", "ArrowDown", "ArrowDown", "ArrowUp"].map(p.cal.key);
far.tab = p.root.querySelectorAll("#foaie [data-zi]").filter((e) => e.tabIndex === 0).map((e) => e.a["data-zi"]).join(); far.month = p.cal.month();
p.fill({parte: "dupa_amiaza"}); far.name = p.cal.day("2027-02-14").a["aria-label"];
await p.cal.tap(p.cal.day("2027-02-11")); far.took = [...p.cal.now(), p.cal.tiles(), p.cal.parts(), p.seen(p.$("scos"))];
p.cal.open(); far.again = [focused, p.cal.month(), p.root.querySelectorAll("#foaie [aria-selected=true]").length];
await p.cal.tap(p.cal.day("2027-02-13")); far.lost = [p.cal.parts(), p.seen(p.$("scos"))];
await p.send(); far.nopart = [p.errors(), p.seen(p.$("scos")), p.calls.length];
p.pick("parte", "dimineata"); got = await p.send(); far.sent = [(await read(got[0].body, K.clinic)).zi, p.$("s-zi").querySelector(".ro").textContent];
p = await open({}); p.fill(); p.cal.open(); history.back(); await wait(); far.phone = [...p.cal.now(), form(p), p.cal.tiles()];
p.cal.open(); p.cal.step("inchide"); await wait(); far.x = p.cal.now(); p.cal.open(); await p.cal.tap(p.$("foaie")); far.aside = p.cal.now();
p.cal.open(); await p.cal.tap(p.cal.day("2026-12-26")); far.tile = [...p.cal.now(), p.cal.tiles()];
p.cal.open(); await p.cal.tap(p.cal.day("2027-01-04")); far.over = [p.cal.now()[2], p.cal.tiles()]; p.pick("zi", "2026-12-25"); far.tileback = [...p.cal.now(), p.cal.tiles()];
p.cal.open(); p.cal.step("luna-inainte"); p.cal.step("luna-inainte"); far.end = [p.cal.month(), p.$("luna-inainte").disabled, focused]; p.cal.step("luna-inapoi"); far.prev = [p.cal.month(), p.$("luna-inainte").disabled];
const clock = Date.now; far.night = [];
for (const h of [11.4, 11.6, 35.6]) { p = await open({}); p.fill(); Date.now = () => clock() + h * 3600000; await p.send(); p.cal.open(); Date.now = clock;
  far.night.push([p.errors().join(), p.cal.tiles(), focused, p.root.querySelectorAll("input[name=zi]").filter((e) => e.disabled).length]); }
noDialog = true; p = await open({replies: [ok]}); p.fill(); await p.send(); far.old = [p.$("alta").hidden, p.state()]; noDialog = false;
out.noua = {};
for (const [st, ago] of [["booked", 0], ["booked", 90000000], ["closed", 0], ["unread", 0], ["open", 0]]) {
  p = await open({mem: {"dp-cereri": JSON.stringify([{id: sent.id, c: "ABCDEF", st, at: Date.now() - ago}])}, replies: [{json: {ok: true, st}}]});
  out.noua[st + (ago ? "+1" : "")] = p.seen(p.$("noua")); }
p = await open({mem: {...mem}, replies: [no("gone", 404)]}); await tick(() => p.state() === "gone"); out.gone = p.state();
p = await open({mem: {...mem}, page: "off", replies: [{json: {ok: true, st: "open"}}]}); await wait(); out.off = {state: p.state(), noua: !!p.$("noua")};
p = await open({replies: [{drop: true}, ok]}); p.fill(); const one = (await p.send())[0]; out.unsure = {word: p.word(), form: form(p), st: list(p)[0].st, name: p.$("nume").value};
const two = (await p.send())[0]; out.retry = {same: one.body.id === two.body.id, state: p.state(), list: list(p).length};
p = await open({replies: [{drop: true}, {json: {ok: true, st: "unread"}}]}); p.fill(); await p.send(); await p.send(); out.late = p.state();
out.redo = [];
for (const st of ["wait", "open"]) {
  p = await open({replies: [{drop: true}, {json: {ok: true, st}}]}); p.fill({parte: "pranz"}); await p.send(); p.pick("parte", "oricand"); await p.send();
  out.redo.push(list(p)[0].parte);
}
out.lost = [];
p = await open({replies: [{drop: true}, no("slow_down", 429), ok]}); p.fill(); const first = (await p.send())[0].body.id; out.lost.push(p.word());
navigator.onLine = false; await p.send(); out.lost.push(p.word()); navigator.onLine = true; await p.send(); out.lost.push(p.word());
got = await p.send(); out.lost.push(got[0].body.id === first, p.state(), list(p).length);
p = await open({replies: [{drop: true}, no("one_a_day", 429)]}); p.fill(); await p.send(); await p.send(); out.lost.push(p.word(), list(p).length);
out.tels = [];
for (const tel of D.tels) { p = await open({replies: [ok]}); p.fill({tel}); got = await p.send(); out.tels.push(got.length ? (await read(got[0].body, K.clinic)).tel : ""); }
out.fost = [];
for (const fost of ["da", "nu", ""]) { p = await open({replies: [ok]}); p.fill({fost}); got = await p.send();
  out.fost.push([(await read(got[0].body, K.clinic)).a_mai_fost, p.root.querySelectorAll("[data-fost]").filter(p.seen).map((e) => e.a["data-fost"]).join()]); }
p = await open({mem: {"dp-cereri": JSON.stringify([{id: one.body.id, c: "ABCDEF", st: "unsure", at: Date.now()}])}, replies: [{json: {ok: true, st: "wait"}}, {json: {ok: true, st: "wait"}}]});
await tick(() => p.state() === "wait"); out.arrived = p.state(); out.arrivedKept = p.kept.length;
p = await open({offline: true}); p.fill(); got = await p.send(); out.offline = {word: p.word(), sent: got.length, list: list(p).length};
p = await open({replies: [{status: 502, json: {}}]}); p.fill(); await p.send(); out.broken = p.word();
p = await open({replies: [no("key_changed", 409, {kid: K.clinic2.kid, pk: K.clinic2.pk}), ok]}); p.fill(); got = await p.send();
out.key = {n: got.length, same: got[0].body.id === got[1].body.id, kid: got[1].body.kid, nume: (await read(got[1].body, K.clinic2)).nume, state: p.state()};
p = await open({replies: [no("key_changed", 409, {kid: K.clinic2.kid, pk: K.clinic2.pk}), no("key_changed", 409, {kid: K.clinic.kid, pk: K.clinic.pk})]}); p.fill(); got = await p.send();
out.jump = {n: got.length, word: p.word()};
out.words = {};
for (const c of D.codes) { p = await open({replies: [no(c, 429)]}); p.fill(); await p.send(); out.words[c] = [p.word(), form(p), list(p).length]; }
p = await open({closed: true, replies: [ok]}); p.fill(); await p.send(); out.closed = p.state();
p = await open({noSeal: true, spin: 0}); out.old = {form: form(p), fara: p.seen(p.$("fara"))};
p = await open({replies: [ok], lang: "ru"}); p.fill({nume: "Ж".repeat(80), tel: "+" + "1".repeat(15)}); got = await p.send();
out.big = {limba: (await read(got[0].body, K.clinic)).limba, nume: (await read(got[0].body, K.clinic)).nume.length, ct: Buffer.from(got[0].body.ct, "base64url").length};
p = await open({}); p.fill(); p.$("web").value = "spam"; got = await p.send(); out.trap = got[0].body.web;
const NR = "n".repeat(22), tine = {json: {ok: true, nr: NR}}, box = async (replies, on, o = {}) => { p = await open({page: "keep", replies, ...o}); p.fill(); p.$("pastrez").checked = on;
  got = await p.send(); const last = got.filter((x) => x.url === "/app/api/cerere").at(-1);
  return [got.map((x) => x.url.split("/").slice(3).join("/")), last ? (await read(last.body, K.clinic)).nr ?? null : null, p.held, p.state()]; };
p = await open({page: "keep"}); out.box = {seen: p.seen(p.$("f-pastrez")), on: p.$("pastrez").checked};
for (const [k, o] of Object.entries({iphone: {standalone: false}, icon: {standalone: true}, shut: {closed: true}, ios: {standalone: false, page: "ios"}})) { p = await open({page: "keep", ...o}); out.box[k] = p.seen(p.$("f-pastrez")); }
out.box.yes = await box([tine, ok], true, {visits: [{nr: "vechi"}]}); out.box.asked = p.calls[0].body;
out.box.plain = JSON.stringify(p.calls[1]).includes(NR);
out.box.no = await box([ok], false); out.box.net = await box([{drop: true}, ok], true); out.box.refused = await box([no("slow_down", 429), ok], true); out.box.bad = await box([{json: {ok: true}}, ok], true);
out.box.unsure = await box([tine, {drop: true}], true); out.box.turned = await box([tine, no("one_a_day", 429)], true);
console.log(JSON.stringify(out));
process.exit(0);
"""


def suite_script(res: Result) -> None:
    """`cerere.js` и `seal.js` исполняются в node на настоящей странице; посылку вскрывает ключ клиники."""
    with _mem() as con, _on():
        code = _ready(con)
        con.execute("UPDATE card_codes SET code='ABCDEF' WHERE code=?", (code,))
        crd, to = catalog.by_code(con, "ABCDEF", NOW), cereri.target(con, "ABCDEF", NOW)
        now = datetime(2026, 12, 24, 10, 30, tzinfo=timezone.utc)
        pages = {"form": cereri_page.page(crd, to, "semn", "qr", now),
                 "keep": cereri_page.page(crd, to, "semn", "qr", now, keep=True), "ios": cereri_page.page(crd, to, "semn", "qr", now, keep=True, ios=True),
                 "off": cereri_page.page({**crd, "cereri": False}, None, "semn", "", now)}
    asked = ["one_a_day", "day_limit", "blocked", "slow_down", "cereri_off", "form_old", "unknown", "too_big", "altceva"]
    data = {**{k: _Tree(p).root for k, p in pages.items()}, "keys": WIRE["keys"], "codes": asked, "tels": TELS}
    seal = catalog_page.asset(catalog_page.SEAL_JS).decode()
    run = "import('./run.mjs').catch((e) => { console.log(e.stack); process.exit(1); });"
    out = _node(res, run, {"run.mjs": _RUN, "cerere.mjs": catalog_page.asset(catalog_page.CERERE_JS).decode(), "seal.mjs": seal,
                           "in.json": json.dumps(data, ensure_ascii=False)})
    if out is None:
        return
    res.check("форма открыта, слов «браузер не может» нет; дня ещё нет — ни одна часть дня не закрыта", out["start"],
              {"form": True, "fara": False, "shut": 0})
    res.check("пустая форма: шесть подсказок у полей, взгляд на первое, ничего не ушло", out["empty"],
              {"errors": ["zi", "parte", "motiv", "nume", "tel", "acord"], "focused": "zi", "sent": 0})
    res.check("имя без букв и короткий номер — у своих полей", out["bad"], {"errors": ["nume", "tel"], "sent": 0})
    res.check("части дня сегодня: прошедшая закрыта, у остальных — часы", out["parts"],
              [[True, ""], [False, "13–15"], [False, "15–19"], [False, "13–19"]])
    s = out["sent"]
    body = dict(s["body"])
    t = body.pop("t")
    res.check("посылку вскрывает ключ клиники: содержимое — как в проводе", body,
              {"v": 1, "nume": "Ana Exemplu", "tel": "+37300000081", "zi": "2026-12-24", "parte": "oricand", "motiv": "durere",
               "a_mai_fost": None, "acord": True, "limba": "ro"})
    res.check("«ați mai fost»: ответ — каким его дали; не ответили — не выдуман и не показан", out["fost"],
              [[True, "da"], [False, "nu"], [None, ""]])
    res.check("номер, скопированный с невидимыми знаками, — принят, чужие знаки — нет", out["tels"], ["+37369123456", "069123456", "069123456", "069123456", "", ""])
    res.ok("время заявки — от часов сервера", t.startswith("2026-12-24T10:3"), t)
    aw = load_by_path("dp_app_wire", ROOT / "bot" / "app" / "core" / "app_wire.py")
    res.check("программа такое содержимое принимает", aw.cerere(s["body"], NOW)[1], "")
    res.check("программа читает номер тем же правилом", [(aw.cerere({**s["body"], "tel": t}, NOW)[0] or {}).get("tel", "") for t in TELS], out["tels"])
    res.check("наружу — только шифровка: ни имени, ни телефона, ни причины", (s["n"], s["url"], s["leak"], s["keys"]),
              (1, "/app/api/cerere", [], ["clinica", "ct", "dev", "enc", "form", "id", "kid", "src"]))
    res.check("«отправлено»: состояние, имя, телефон и причина на экране",
              (s["form"], s["state"], s["done"], s["nume"], s["tel"], s["motiv"], s["focused"]),
              (False, "wait", True, "Ana Exemplu", "+373 00 000 081", "Durere", "h1"))
    res.ok("день и часть дня словами", s["zi"].startswith("Joi") and s["zi"].endswith("oricând"), s["zi"])
    kept = json.loads(s["mem"]["dp-cereri"])
    res.check("телефон помнит только номер, клинику, состояние, время, день и часть дня", ([sorted(r) for r in kept], kept[0]["id"] == s["id"], sorted(s["mem"])),
              ([["at", "c", "id", "parte", "st", "zi"]], True, ["dp-cereri", "dp-dev"]))
    res.check("заявка отправлена — клиника в «Clinica mea»; день и часть дня — из неё", (s["kept"], kept[0]["zi"], kept[0]["parte"]),
              ([["ABCDEF", FORM["name"]]], "2026-12-24", "oricand"))
    f, none = out["far"], [False, 0, "", "Altă zi"]
    res.check("«Altă zi»: лист открыт на первом свободном дне, в истории — шаг «назад»", (f["idle"], f["open"]),
              (none, [True, 1, "", "Altă zi", "2026-12-24", "0"]))
    res.check("закрытый день не выбирается, лист остаётся; причина — и в имени дня", (f["shut"], f["name"]),
              ([True, 1, "", "Altă zi"], "duminică, 14 februarie, închis"))
    res.check("стрелки, Home, End и страницы: через год и до предела, не дальше", f["keys"],
              ["2026-12-24", "2026-12-25", "2027-01-01", "2027-01-03", "2026-12-28", "2027-01-28", "2027-02-24", "2027-02-24", "2027-02-24",
               "2027-02-24", "2027-02-24", "2027-02-17"])
    res.check("в очереди Tab — один день, месяц — его", (f["tab"], f["month"]), ("2027-02-17", "2"))
    res.check("выбранный день — на кнопке, плитка снята, части — по его часам", f["took"],
              [False, 0, "2027-02-11", "joi, 11 februarie", "", ["09–12", "12–15", "+15–19", "09–19"], False])
    res.check("«Schimbă»: лист открыт на выбранном", f["again"], ["2027-02-11", "2", 1])
    res.check("части в новом дне нет — снята с подсказкой", f["lost"], [["09–12", "12–14", "-", "09–14"], True])
    res.check("отправка без части — одни слова, не двое", f["nopart"], [["parte"], False, 0])
    res.check("далёкий день уехал в посылке и назван на экране", f["sent"], ["2027-02-13", "Sâmbătă, 13 februarie · dimineața"])
    res.check("«назад» телефона закрывает лист, форма и плитка целы", f["phone"], [*none, True, "2026-12-24"])
    res.check("крестик и затемнение закрывают лист и убирают свой шаг истории", (f["x"], f["aside"]), (none, none))
    res.check("ближний день из календаря — его плитка", f["tile"], [*none, "2026-12-26"])
    res.check("выбран один день: календарь снимает плитку, плитка — календарь", (f["over"], f["tileback"]), (["2027-01-04", ""], [*none, "2026-12-25"]))
    res.check("месяцы листаются до края и назад", (f["end"], f["prev"]), (["2", True, "2027-02-01"], ["1", False]))
    res.check("полночь клиники прошла — вчера не выбрать ни плиткой, ни в календаре", f["night"],
              [["", "2026-12-24", "2026-12-24", 0], ["zi", "", "2026-12-25", 1], ["zi", "", "2026-12-26", 2]])
    res.check("браузер без листа — кнопки нет, плитки работают", f["old"], [True, "wait"])
    res.check("вернулся на экран — спросил состояние", out["asked"], ["open", f"/app/api/cerere/{s['id']}"])
    res.check("открыл снова: состояние без имени и дня; записан — новой сегодня не предлагают", out["back"],
              {"state": "booked", "form": False, "now": False, "again": False, "st": "booked"})
    res.check("кнопка новой заявки — там, где сервер её примет", out["noua"],
              {"booked": False, "booked+1": True, "closed": True, "unread": True, "open": False})
    res.check("ответ потерян: номер переживает отказы без сверки, слова не врут; сверенный отказ его забывает", out["lost"],
              ["unsure", "unsure", "slow_down", True, "wait", 1, "one_a_day", 0])
    res.check("клиника открыла снова — при открытии страницы заявка опять отправлена, новой не предлагают", out["reopen"],
              {k: ["open", False, False, True, "open", 1] for k in ("closed", "booked", "unread", "expired")})
    res.check("закрытую спрашивают раз при открытии и раз при возвращении, по часам — нет", out["quiet"], [2, 0, "closed", False, True])
    res.check("вернулся на страницу, а клиника открыла снова — видно, дальше как живая", out["back2"], [3, 1, "open", False, False])
    res.check("сервер стёр закрытую по сроку — итог на телефоне прежний", out["kept"], ["closed", "closed", "booked", "booked"])
    res.check("о стёртой сервер больше не спрашивают", out["final"], 0)
    res.check("«новая заявка» сперва сверяется: открыта снова — её состояние, иначе форма", out["click"],
              {"open": ["open", False, False], "closed": ["", True, False], "drop": ["", True, False]})
    res.check("снова открыли прежнюю из двух за сутки — показана она", out["older"], ["open", False, False, "A", 2])
    res.check("заявку старше суток не спрашивают", out["old_day"], 1)
    res.check("ответ о прежней опоздал — новая заявка остаётся на экране и в памяти", out["race"], ["wait", True, 2])
    res.check("«Beta» и слова о пробе — у формы; рядом с «Nu v-a sunat» их нет", out["proba"], [["form", [1, 1, 0]], ["wait", [0, 0, 1]]])
    res.check("на сервере стёрта — так и сказано", out["gone"], "gone")
    res.check("клиника заявки выключила — состояние прежней видно, новой кнопки нет", out["off"], {"state": "open", "noua": False})
    res.check("связь оборвалась: «неизвестно», поля целы, номер запомнен", out["unsure"],
              {"word": "unsure", "form": True, "st": "unsure", "name": " Ana  Exemplu "})
    res.check("повтор уходит с тем же номером", out["retry"], {"same": True, "state": "wait", "list": 1})
    res.check("повтор: клиника уже ответила — показан её ответ", out["late"], "unread")
    res.check("повтор с другой частью дня: в памяти то, что у клиники, — новое, пока она заявку не открыла", out["redo"], ["oricand", "pranz"])
    res.check("страницу закрыли, а заявка дошла — видно состояние, клиника в телефоне", (out["arrived"], out["arrivedKept"]), ("wait", 1))
    res.check("нет сети: ничего не ушло и не запомнилось", out["offline"], {"word": "unsent", "sent": 0, "list": 0})
    res.check("ошибка сервера — «неизвестно, дошла ли»", out["broken"], "unsure")
    res.check("ключ сменился: телефон сам шифрует заново, номер тот же", out["key"],
              {"n": 2, "same": True, "kid": K2["kid"], "nume": "Ana Exemplu", "state": "wait"})
    res.check("ключ сменился дважды — повтор один, дальше слова", out["jump"], {"n": 2, "word": "unknown"})
    res.check("отказ — своими словами, форма на месте, номер не запомнен", out["words"],
              {c: [c if c in cereri_page.REFUSALS else "unknown", True, 0] for c in asked})
    res.check("закрытое хранилище телефона отправке не мешает", out["closed"], "wait")
    res.check("браузер без шифрования: формы нет, слова и телефон — есть", out["old"], {"form": False, "fara": True})
    res.ok("самое длинное имя кириллицей влезает в предел", out["big"]["limba"] == "ru" and out["big"]["nume"] == 80
           and out["big"]["ct"] <= WIRE["kinds"]["cerere"]["cap"] - 512, out["big"])
    res.check("поле-ловушка едет на сервер", out["trap"], "spam")
    b, nr = out["box"], "n" * 22
    res.check("галочка «хранить визиты» пустая; на iPhone и при закрытой памяти её нет, пока сервер iPhone не открыл",
              [b[k] for k in ("seen", "on", "iphone", "icon", "shut", "ios")], [True, False, False, False, False, True])
    res.check("поставлена — номер телефона внутри шифровки, снаружи его нет", (b["yes"], b["asked"], b["plain"]),
              ([["vizite/tine", "cerere"], nr, [[nr, "ABCDEF", FORM["name"]]], "wait"], {"clinica": "ABCDEF", "nr": ["vechi"]}, False))
    res.check("не поставлена — ни вопроса серверу, ни номера", b["no"], [["cerere"], None, [], "wait"])
    res.check("номер получить не вышло — заявка всё равно ушла, без него", [b[k] for k in ("net", "refused", "bad")],
              [[["vizite/tine", "cerere"], None, [], "wait"]] * 3)
    res.check("заявка могла дойти — номер запомнен; отказана — нет", (b["unsure"][1:3], b["turned"][2]), ([nr, [[nr, "ABCDEF", FORM["name"]]]], []))


SUITES = [
    ("Заявки: провод — общий файл, программа и сервер говорят одно", suite_wire),
    ("Заявки: шаг 30 — обрыв, повтор, база прежнего выпуска", suite_schema),
    ("Заявки: ключ клиники, забор, ответы, переезд", suite_program),
    ("Заявки: сроки 14, 30 и 90 дней на границах", suite_terms),
    ("Заявки: пределы и повтор", suite_limits),
    ("Заявки: «fals» и его отмена", suite_unblock),
    ("Заявки: кто не принимает — один ответ", suite_closed),
    ("Заявки: уведомление «Cerere nouă» — без лица, раз в 10 минут", suite_push),
    ("Заявки: весь путь по сети, журнал и база без прочитанного", suite_server),
    ("Заявки: занятый замок записи — провод ждёт соседа", suite_lock),
    ("Заявки: раздел выключен — адресов нет", suite_off),
    ("Заявки: переключатель кабинета, стоп-кран админки", suite_cabinet),
    ("Заявки: ежечасная чистка", suite_jobs),
    ("Заявки: страница — слова, дни, часы", suite_page),
    ("Заявки: скрипт страницы исполнен, посылка вскрыта", suite_script),
]
