"""«Vizitele mele» на сервере: шаг 33, модель визита, ответ, SMS включает вопрос, программа, номера телефонов, двери, уборка."""
import json
import re
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import archive, config, db, logmask, plicuri, plink, routes_patient, vizite  # noqa: E402
from test_account import _sql  # noqa: E402
from test_catalog import NOW, _clinic, _mem, _switched  # noqa: E402
from test_patient import _put  # noqa: E402
from test_paylink import HDR  # noqa: E402
from test_plink import SMS_ENV, _api, _premium  # noqa: E402
from test_sms import DLR_SECRET, FakeSmsMd, Program, _run_daily  # noqa: E402

UTC = timezone.utc
HOST = "v.test.md"
NAME, TEL = "Clinica Exemplu", "+373 22 000 012"
START = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)       # NOW — полдень накануне по Кишинёву; визит в 14:00
DAY = datetime(2026, 12, 25, 6, 0, tzinfo=UTC)          # утро дня визита
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
FIELDS = {"cod", "lang", "name", "tel", "clinic", "start", "state", "at", "can", "late", "can_late", "moved", "call", "way"}
PHONE_COLUMNS = ["nr", "clinic_id", "at", "last_at"]
# настоящую разметку пишет vizite_page.py; здесь важно только то, что дверь в неё передала
STUB = '''
import json
def page(view, now, lang, *, mark, crd=None, just=False, keep=False, ios=False):
    return "PAGE " + json.dumps({"v": view, "lang": lang, "mark": mark, "just": just, "keep": keep, "crd": crd, "ios": ios})
def closed(view, lang, *, crd=None, now=None):
    return "CLOSED " + json.dumps({"v": view, "lang": lang, "crd": crd, "dated": now is not None})
def dead(lang, limited=False):
    return f"DEAD {lang} {limited}"
'''


def _z(at: datetime) -> str:
    return at.strftime(db.TS)


@contextmanager
def _env(now: datetime | None = None, on: bool = True):
    """Окружение сервера с заглушкой страницы; `now` останавливает часы дверей пациента."""
    with _switched(on) as env:
        clock = (f"import datetime\nimport app.routes_vizite\n"
                 f"app.routes_vizite._now = lambda: datetime.datetime.fromisoformat({now.isoformat()!r})\n") if now else ""
        with open(f"{env['PYTHONPATH']}/sitecustomize.py", "a", encoding="utf-8") as f:
            f.write(f"import types\nm = types.ModuleType('app.vizite_page')\nexec({STUB!r}, m.__dict__)\n"
                    f"sys.modules['app.vizite_page'] = app.vizite_page = m\n{clock}")
        yield env


@contextmanager
def _base(tier: str = "premium"):
    with _mem() as con:
        _clinic(con)
        con.execute("UPDATE subscriptions SET tier=?", (tier,))
        yield con


def _tier(con, tier: str) -> None:
    con.execute("UPDATE subscriptions SET tier=?", (tier,))


def _new(con, start: datetime = START, now: datetime = NOW, cid: str = "c1", **item) -> str:
    f = vizite.clean_new({"label": NAME, "phone": TEL, "items": [{"until": _z(start), "lang": "ro", **item}]}, now)
    return vizite.issue(con, cid, f, now)[1]["codes"][0]


def _set(con, code: str, start: datetime = START, now: datetime = NOW, cid: str = "c1", **item) -> dict:
    return vizite.put(con, cid, vizite.clean_set({"items": [{"code": code, "until": _z(start), **item}]}, now), now)


def _v(con, code: str, now: datetime = NOW) -> dict | None:
    row = vizite.find(con, code, now)
    return vizite.view(con, row, now) if row is not None else None


def _say(con, code: str, what: str, now: datetime = NOW, seen: datetime = START) -> bool:
    return vizite.respond(con, code, what, _z(seen), now)[1]


def _col(con, code: str, what: str):
    return con.execute(f"SELECT {what} FROM links WHERE code=?", (code,)).fetchone()[0]


def _nr(con, now: datetime = NOW, **body) -> str:
    return vizite.hold(con, body, now)[1].get("nr", "")


def suite_schema(res: Result) -> None:
    with _mem(32) as con:
        con.execute("INSERT INTO clinics(id, name, created_at) VALUES('c1','C','2026-01-01T00:00:00Z')")
        con.execute("INSERT INTO links(code, clinic_id, kind, lang, until, created_at) "
                    "VALUES('AAAAAA','c1','confirm','ro','2026-12-25T12:00:00Z','2026-12-24T10:00:00Z')")
        # оборванный шаг: часть колонок уже есть, версия ещё прежняя
        con.execute("ALTER TABLE links ADD COLUMN ask_at TEXT NOT NULL DEFAULT ''")
        why = ""
        try:
            db.apply_step(con, 33)
            db.apply_step(con, 33)
        except sqlite3.OperationalError as e:
            why = str(e)
        res.check("шаг 33 переживает обрыв и повтор", why, "")
        res.check("links: состав колонок перечислен", [r[1] for r in con.execute("PRAGMA table_info(links)")], list(plink.LINK_COLUMNS))
        res.check("link_phones: только номер, клиника и два времени",
                  [r[1] for r in con.execute("PRAGMA table_info(link_phones)")], PHONE_COLUMNS)
        res.check("прежний код после шага не изменился", tuple(con.execute(
            "SELECT kind, state, ask_at, way, late, nr, moved FROM links").fetchone()), ("confirm", "open", "", 0, 0, "", 0))
        res.ok("номера телефонов стираются вместе с клиникой", "link_phones" in archive.CLEARED)


def suite_view(res: Result) -> None:
    with _base() as con:
        code = _new(con)
        v = _v(con, code)
        res.check("поля модели — ровно те, что в договоре", set(v), FIELDS)
        res.check("до SMS: вопроса нет, канун — строка «звоните»", (v["state"], v["can"], v["call"], v["at"]), ("early", False, "eve", ""))
        res.check("клиника, телефон и час", (v["name"], v["tel"], v["start"], v["lang"]), (NAME, TEL, "2026-12-25T12:00:00Z", "ro"))
        early = _v(con, _new(con, NOW + timedelta(days=5)))
        res.check("за пять дней до визита: ни вопроса, ни «звоните»", (early["state"], early["call"]), ("early", ""))
        res.check("канун считается по Кишинёву, не по UTC",
                  [_v(con, _new(con, datetime(2026, 12, 26, 9, 0, tzinfo=UTC)), datetime(2026, 12, 24, h, 30, tzinfo=UTC))["call"]
                   for h in (21, 22)], ["", "eve"])
        vizite.ask(con, [(code, _z(START))], NOW)
        v = _v(con, code)
        res.check("SMS ушла: вопрос есть, «Întârzii» накануне нет", (v["state"], v["can"], v["can_late"], v["call"]), ("ask", True, False, ""))
        res.check("«Întârzii» — с полуночи дня визита по Кишинёву",
                  [_v(con, code, datetime(2026, 12, 24, h, 0, tzinfo=UTC))["can_late"] for h in (21, 22)], [False, True])
        _say(con, code, "no", DAY)
        res.check("после «Nu pot veni» «Întârzii» не предлагают", (_v(con, code, DAY)["state"], _v(con, code, DAY)["can_late"]), ("no", False))
        _say(con, code, "late20", DAY)
        _say(con, code, "yes", DAY)
        _say(con, code, "late20", DAY)
        v = _v(con, code, DAY)
        res.check("«Vin», потом 20 минут", (v["state"], v["late"], v["at"]), ("yes", 20, _z(DAY)))
        _tier(con, "plus")
        v = _v(con, code, DAY)
        res.check("клиника ушла с Premium: кнопок нет, прежний ответ и минуты видны, звонок есть",
                  (v["can"], v["can_late"], v["state"], v["late"], v["call"]), (False, False, "yes", 20, "eve"))
        two = _new(con)
        vizite.ask(con, [(two, _z(START))], NOW)
        res.check("без права вопроса нет, хотя SMS ушла", (_v(con, two)["state"], _v(con, two)["can"]), ("early", False))
        _tier(con, "premium")
        res.check("право вернулось — вопрос вернулся", (_v(con, two)["state"], _v(con, two)["can"]), ("ask", True))
        con.execute("UPDATE clinics SET revoked_at=?", (_z(NOW),))
        res.check("лицензия отозвана: кнопок нет, новых кодов нет", (_v(con, two)["can"], vizite.refused(con, "c1", NOW)), (False, True))
        res.check("лицензия отозвана: прежний `confirm` ответа не берёт", plink.allowed(con, {"kind": "confirm", "clinic_id": "c1"}, NOW), False)
        con.execute("UPDATE clinics SET revoked_at=NULL")
        res.check("лицензию вернули", (_v(con, two)["can"], vizite.refused(con, "c1", NOW)), (True, False))
        v = _v(con, code, START)
        res.check("визит начался: прошлый, без кнопок", (v["state"], v["can"], v["can_late"], v["late"], v["call"]), ("past", False, False, 0, ""))
        res.ok("прошедший виден три дня, дальше кода нет",
               _v(con, code, START + timedelta(days=config.LINK_KEEP_DAYS, seconds=-1)) is not None
               and _v(con, code, START + timedelta(days=config.LINK_KEEP_DAYS)) is None)
        plink.close(con, "c1", [two])
        v = _v(con, two)
        res.check("закрытый: ни часа, ни кнопок, ни строк", {k: v[k] for k in ("start", "state", "can", "can_late", "late", "moved", "call", "way", "at")},
                  {"start": "", "state": "closed", "can": False, "can_late": False, "late": 0, "moved": False, "call": "", "way": False, "at": ""})
        con.execute("INSERT INTO links(code, clinic_id, kind, lang, until, created_at) "
                    "VALUES('CCCCCC','c1','confirm','ro',?,?)", (_z(START), _z(NOW)))
        res.check("код прежнего вида страницей визита не открывается", _v(con, "CCCCCC"), None)
        res.check("хранить не предлагают на iPhone, у закрытого и прошедшего",
                  [vizite.keep({"state": s}, ua) for s, ua in (("ask", "Android"), ("ask", IPHONE), ("closed", "Android"), ("past", "Android"))],
                  [True, False, False, False])


def suite_way(res: Result) -> None:
    """«Cum ajung» — только из карточки, которую сейчас видят пациенты."""
    with _env() as env, Server(env=env) as s:
        _put(s, "c1", "AAAAAA")
        con = sqlite3.connect(s.dir / "cloud.db")
        con.row_factory = sqlite3.Row
        try:
            now = datetime.now(UTC).replace(microsecond=0)
            code = _new(con, now + timedelta(days=2), now, way=True)
            v = _v(con, code, now)
            res.check("карточка видна: код клиники и дорога", (v["clinic"], v["way"]), ("AAAAAA", True))
            _set(con, code, now + timedelta(days=2), now, way=False)
            res.check("программа сняла дорогу", (_v(con, code, now)["clinic"], _v(con, code, now)["way"]), ("AAAAAA", False))
            _set(con, code, now + timedelta(days=2), now, way=True)
            con.execute("UPDATE clinic_cards SET shown=0")
            v = _v(con, code, now)
            res.check("карточку скрыли: ни кода, ни дороги", (v["clinic"], v["way"]), ("", False))
        finally:
            con.close()


def suite_answer(res: Result) -> None:
    with _base() as con:
        code = _new(con)
        res.check("до SMS ответ не принимается", (_say(con, code, "yes"), _col(con, code, "state")), (False, "open"))
        vizite.ask(con, [(code, _z(START))], NOW)
        res.check("ответ на другой час не записан", (_say(con, code, "yes", seen=START + timedelta(hours=1)), _col(con, code, "state"), _col(con, code, "seq")),
                  (False, "open", 0))
        res.check("чужие слова не записаны", [_say(con, code, w) for w in ("want", "closed", "", "late15", "intime")], [False] * 5)
        res.check("«Întârzii» накануне не записано", (_say(con, code, "late10"), _col(con, code, "state")), (False, "open"))
        _say(con, code, "yes")
        seq = _col(con, code, "seq")
        res.check("«Vin» записан переменой", (_col(con, code, "state"), seq, _col(con, code, "answered_at")), ("yes", 1, _z(NOW)))
        res.check("то же нажатие ещё раз — успех без новой перемены",
                  (_say(con, code, "yes", NOW + timedelta(minutes=1)), _col(con, code, "seq"), _col(con, code, "answered_at")), (True, seq, _z(NOW)))
        _say(con, code, "no")
        res.check("передумал: новая перемена", (_col(con, code, "state"), _col(con, code, "seq")), ("no", 2))
        res.check("после «Nu pot veni» опоздание не принимается", (_say(con, code, "late10", DAY), _col(con, code, "state")), (False, "no"))
        fresh = _new(con)
        vizite.ask(con, [(fresh, _z(START))], NOW)
        _say(con, fresh, "late30", DAY)
        res.check("«Întârzii» без ответа — это «Vin» с минутами", (_col(con, fresh, "state"), _col(con, fresh, "late")), ("yes", 30))
        _say(con, fresh, "intime", DAY)
        res.check("«приду вовремя» снимает минуты", (_col(con, fresh, "state"), _col(con, fresh, "late")), ("yes", 0))
        _say(con, fresh, "late10", DAY)
        _say(con, fresh, "no", DAY)
        res.check("«Nu pot veni» снимает минуты", (_col(con, fresh, "state"), _col(con, fresh, "late")), ("no", 0))
        _tier(con, "plus")
        res.check("без права ответ не принимается", (_say(con, fresh, "yes", DAY), _col(con, fresh, "state")), (False, "no"))
        _tier(con, "premium")
        res.check("визит начался — поздно", (_say(con, fresh, "yes", START), _col(con, fresh, "state")), (False, "no"))
        plink.close(con, "c1", [fresh])
        res.check("закрытый ответа не берёт", (_say(con, fresh, "yes", DAY), _col(con, fresh, "state")), (False, "closed"))
        res.check("незнакомый код", vizite.respond(con, "ZZZZZZ", "yes", _z(START), NOW), (None, False))
        t = vizite.mark(code, NOW)
        res.check("подпись формы: эти сутки и прошлые, не третьи; чужой код, вид и не-ascii — нет",
                  [vizite.mark_ok(code, t, NOW + timedelta(days=d)) for d in (0, 1, 2)]
                  + [vizite.mark_ok(fresh, t, NOW), vizite.mark_ok(code, "ț" + t[1:], NOW), vizite.mark_ok(code, None, NOW)],
                  [True, True, False, False, False, False])


def suite_put(res: Result) -> None:
    """`set`: перенос, туда и обратно, отмена и восстановление, «Vin» на старый час."""
    b = START + timedelta(hours=3)
    with _base() as con:
        code = _new(con)
        _set(con, code, b)
        v = _v(con, code)
        res.check("перенос до SMS: новый час, вопроса нет, «перенесён»", (v["start"], v["state"], v["moved"], v["call"]), (_z(b), "early", True, "moved"))
        vizite.ask(con, [(code, _z(b))], NOW)
        res.check("новая SMS вернула вопрос на новый час", (_v(con, code)["state"], _v(con, code)["moved"], _v(con, code)["call"]), ("ask", True, ""))
        res.check("«Vin» на старый час не записан", (_say(con, code, "yes", seen=START), _col(con, code, "state")), (False, "open"))
        _say(con, code, "yes", seen=b)
        _set(con, code, b)
        res.check("повтор `set` с пустым ask_at: вопрос и ответ на месте", (_v(con, code)["state"], _v(con, code)["can"]), ("yes", True))

        ab = _new(con)
        vizite.ask(con, [(ab, _z(START))], NOW)
        _say(con, ab, "yes")
        _set(con, ab, b)
        v = _v(con, ab)
        res.check("перенос после ответа: ответ стёрт, кнопок нет", (v["state"], v["can"], v["at"], _col(con, ab, "answered_at")), ("early", False, "", None))
        _set(con, ab, START, ask_at=_z(NOW))
        v = _v(con, ab)
        res.check("туда и обратно: вопрос снова есть, «перенесён» нет", (v["start"], v["state"], v["can"], v["moved"]), (_z(START), "ask", True, False))

        back = _new(con)
        vizite.ask(con, [(back, _z(START))], NOW)
        _say(con, back, "no")
        plink.close(con, "c1", [back])
        res.check("отменён", _v(con, back)["state"], "closed")
        _set(con, back)
        v = _v(con, back)
        res.check("восстановлен: тот же код, вопрос прежней SMS, прежнего ответа нет", (v["state"], v["can"], v["at"]), ("ask", True, ""))
        plink.close(con, "c1", [back])
        _set(con, back, NOW - timedelta(hours=1))
        res.check("закрытый перенесён в прошлое — прошедший, не вопрос", (_v(con, back)["state"], _v(con, back)["can"]), ("past", False))
        gone = _new(con)
        plink.close(con, "c1", [gone])
        _set(con, gone, now=START + timedelta(hours=1))
        res.check("прошедший закрытый визит `set` не открывает", _col(con, gone, "state"), "closed")

        soon = _new(con)
        _set(con, soon, ask_at=_z(NOW + timedelta(days=1)))
        res.check("ask_at из будущего прижат к «сейчас»", (_col(con, soon, "ask_at"), _v(con, soon)["can"]), (_z(NOW), True))
        _set(con, soon, ask_at=_z(NOW - timedelta(hours=5)))
        res.check("ask_at уже есть — `set` его не двигает", _col(con, soon, "ask_at"), _z(NOW))
        _clinic(con, "c2")
        res.check("чужой, прежний и незнакомый код — в gone, не тронуты",
                  (_set(con, soon, b, cid="c2"), _col(con, soon, "until")), ({"done": 0, "gone": [soon], "nr_gone": []}, _z(START)))
        con.execute("INSERT INTO links(code, clinic_id, kind, lang, until, created_at) VALUES('CCCCCC','c1','confirm','ro',?,?)",
                    (_z(START), _z(NOW)))
        res.check("`set` код `confirm` не двигает", (_set(con, "CCCCCC", b)["gone"], _col(con, "CCCCCC", "until")), (["CCCCCC"], _z(START)))
        late = _new(con)
        vizite.ask(con, [(late, _z(b))], NOW)
        res.check("начало сменилось, пока SMS шла: вопроса нет", _col(con, late, "ask_at"), "")

        ok = {"until": _z(START), "lang": "ro"}
        who = {"label": NAME, "phone": TEL}
        bad = [{}, {**who, "items": []}, {**who, "items": "x"}, {**who, "items": [ok] * 201}, {**who, "items": [ok, 5]},
               {"label": "", "phone": TEL, "items": [ok]}, {**who, "phone": "abc", "items": [ok]},
               *({**who, "items": [{**ok, **x}]} for x in (
                   {"until": "mâine"}, {"until": _z(NOW)}, {"until": _z(NOW + timedelta(days=401))}, {"lang": "en"},
                   {"ask_at": "ieri"}, {"ask_at": 5}, {"way": 1}, {"nr": "x"}, {"nr": ["a"]}))]
        res.check("new: кривые тела — отказ", [vizite.clean_new(x, NOW) for x in bad], [None] * len(bad))
        res.check("set: кривой код, час и тело — отказ",
                  [vizite.clean_set(x, NOW) for x in ({}, {"items": [ok]}, {"items": [{**ok, "code": "X"}]}, {"items": [{"code": code}]})], [None] * 4)
        extra = vizite.clean_new({**who, "patient": "Ion", "items": [{**ok, "name": "Ion", "doctor": "X"}]}, NOW)
        res.check("лишние поля не читаются", (set(extra), set(extra["items"][0])), ({"label", "phone", "items"}, {"until", "ask_at", "way", "nr", "lang"}))


def suite_numbers(res: Result) -> None:
    """Номер телефона: рождение, один на клинику, отказ не воскресает, уборка."""
    with _base() as con:
        _clinic(con, "c2")
        a, b, other = _new(con), _new(con, START + timedelta(days=1)), _new(con, START + timedelta(hours=1), cid="c2")
        st, got = vizite.hold(con, {"cod": a, "nr": []}, NOW)
        nr = got["nr"]
        res.check("номер: 22 знака, имя клиники, код виден программе как open",
                  (st, plicuri.id_ok(nr), got["nume"], [(i["code"], i["state"], i["nr"]) for i in plink.inbox(con, "c1", 0)["items"]]),
                  (200, True, NAME, [(a, "open", nr)]))
        res.check("второй визит той же клиники — тот же номер", _nr(con, cod=b, nr=[nr]), nr)
        two = _nr(con, cod=other, nr=[nr])
        res.ok("у другой клиники номер свой", plicuri.id_ok(two) and two != nr)
        seq = _col(con, a, "seq")
        _nr(con, cod=a, nr=[nr, two])
        res.check("повтор — без новой перемены", _col(con, a, "seq"), seq)
        listed = vizite.listing(con, [nr, two, "A" * 22], NOW)
        res.check("список: по времени, с номером; незнакомый номер — в gone",
                  ([(v["cod"], v["nr"]) for v in listed["vizite"]], listed["gone"]), ([(a, nr), (other, two), (b, nr)], ["A" * 22]))
        res.check("в списке — модель, номер и подпись", {frozenset(v) for v in listed["vizite"]}, {frozenset(FIELDS | {"nr", "t"})})
        res.check("без кнопок подписи нет", {v["t"] for v in listed["vizite"]}, {""})
        vizite.ask(con, [(a, _z(START))], NOW)
        res.ok("с кнопками подпись годится для ответа", vizite.mark_ok(a, vizite.listing(con, [nr], NOW)["vizite"][0]["t"], NOW))
        plink.close(con, "c1", [a])
        res.check("закрытый в списке остаётся без часа", [(v["state"], v["start"]) for v in vizite.listing(con, [nr], NOW)["vizite"]][0], ("closed", ""))
        res.check("через три дня его в списке нет", [v["cod"] for v in vizite.listing(con, [nr], START + timedelta(days=3))["vizite"]], [b])
        res.check("закрытый и незнакомый код хранить нельзя", [vizite.hold(con, {"cod": c}, NOW)[0] for c in (a, "ZZZZZZ")], [404, 404])
        res.check("начавшийся визит хранить нельзя: по старой ссылке не получить будущие",
                  [vizite.hold(con, {"cod": b, "nr": [nr]}, START + timedelta(days=1, seconds=x))[0] for x in (-1, 0)], [200, 404])
        res.check("кривые тела", [vizite.hold(con, x, NOW)[0] for x in ({}, {"cod": b, "clinica": "AAAAAA"}, {"cod": 5}, {"cod": b, "nr": ["x"]}, {"cod": b, "nr": [nr] * 11})], [400] * 5)

        c1 = _new(con, START + timedelta(days=2), nr=nr)
        res.check("new с номером: код сразу виден программе", (_col(con, c1, "nr"), _col(con, c1, "seq") > 0), (nr, True))
        _set(con, c1, START + timedelta(days=2))
        res.check("пустой nr в `set` номер не стирает", _col(con, c1, "nr"), nr)
        res.check("чужой номер не привязать", (_set(con, c1, START + timedelta(days=2), nr=two)["nr_gone"], _col(con, c1, "nr")), ([two], nr))
        vizite.drop(con, [nr], "c2")
        res.check("чужая клиника номера не сотрёт", _col(con, c1, "nr"), nr)
        vizite.drop(con, [nr])
        res.check("отказ стирает сразу: ни номера, ни связи",
                  (con.execute("SELECT count(*) FROM link_phones WHERE nr=?", (nr,)).fetchone()[0],
                   con.execute("SELECT count(*) FROM links WHERE nr=?", (nr,)).fetchone()[0], vizite.listing(con, [nr], NOW)["gone"]), (0, 0, [nr]))
        put = _set(con, c1, START + timedelta(days=2), nr=nr)
        again = _new(con, START + timedelta(days=4), nr=nr)
        res.check("отказ не воскресает: ни `set`, ни `new` номера не заводят",
                  (put["nr_gone"], _col(con, c1, "nr"), _col(con, again, "nr"), vizite.listing(con, [nr], NOW)["vizite"]), ([nr], "", "", []))
        con.executemany("INSERT INTO link_phones(nr, clinic_id, at, last_at) VALUES(?,'c1',?,?)",
                        [(f"{i:022d}", _z(NOW), _z(NOW)) for i in range(vizite.NR_PER_DAY)])
        res.check("потолок новых номеров клиники за сутки", (vizite.hold(con, {"cod": b}, NOW)[0], vizite.hold(con, {"cod": b}, NOW + timedelta(days=1, seconds=1))[0]), (429, 200))


def suite_purge(res: Result) -> None:
    def tidy(con, at) -> None:
        vizite.purge(con, at)
        plink.purge(con, at)

    with _base() as con:
        code = _new(con)
        nr = _nr(con, cod=code)
        edge = START + timedelta(days=config.LINK_KEEP_DAYS)
        tidy(con, edge - timedelta(seconds=1))
        res.check("код живёт до «начало + 3 дня»", con.execute("SELECT count(*) FROM links").fetchone()[0], 1)
        tidy(con, edge + timedelta(seconds=1))
        res.check("код стёрт, номер остался и помнит последний визит", (con.execute("SELECT count(*) FROM links").fetchone()[0],
                  con.execute("SELECT last_at FROM link_phones WHERE nr=?", (nr,)).fetchone()[0]), (0, _z(START)))
        tidy(con, START + timedelta(days=180))
        res.check("180 дней без визитов ещё не прошли", con.execute("SELECT count(*) FROM link_phones").fetchone()[0], 1)
        far = START + timedelta(days=200)
        ahead = _new(con, far, START + timedelta(days=170), nr=nr)
        tidy(con, START + timedelta(days=181))
        res.check("впереди визит — номер держится", (_col(con, ahead, "nr"), con.execute("SELECT count(*) FROM link_phones").fetchone()[0]), (nr, 1))
        plink.close(con, "c1", [ahead])
        tidy(con, START + timedelta(days=181))
        res.check("отменённый визит номера не держит", (con.execute("SELECT count(*) FROM link_phones").fetchone()[0], _col(con, ahead, "nr")), (0, ""))
        yes, mute = _new(con), _new(con)
        vizite.ask(con, [(yes, _z(START))], NOW)
        _say(con, yes, "yes")
        month = (datetime(2026, 11, 30, 22, 0, tzinfo=UTC), datetime(2026, 12, 31, 22, 0, tzinfo=UTC))
        res.check("итог месяца: ответ на странице визита — подтверждение, молчащий визит — нет", plink.month_stats(con, "c1", *month), {("confirm", "yes"): 1})
        tidy(con, edge + timedelta(seconds=1))
        res.check("после уборки итог тот же", (plink.month_stats(con, "c1", *month), mute), ({("confirm", "yes"): 1}, mute))
        res.check("в счётчике — только ответы, молчащих визитов нет", [tuple(r) for r in con.execute("SELECT kind, state, n FROM link_stats")], [("visit", "yes", 1)])


# ---------- живой сервер ----------


def _post(c: Client, path: str, body, origin: str = "") -> tuple[int, dict]:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    r = c._do(path, raw, {"Content-Type": "application/json", "Origin": origin or c.base})
    return r.status, json.loads(r.body) if r.body.startswith("{") else {}


def _visit(c: Client, tok: str, *starts: str, **item) -> list[str]:
    got = _api(c, "POST", "/v1/link/new", tok, {"kind": "visit", "label": NAME, "phone": TEL,
                                               "items": [{"until": u, "lang": "ro", **item} for u in starts]})[1]
    return got.get("codes") or []


def _asked(s: Server, code: str) -> bool:
    return bool(_sql(s, "SELECT ask_at FROM links WHERE code=?", code)[0][0])


def _soon(days: int = 2, hour: int = 12) -> datetime:
    return (datetime.now(UTC) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def suite_sms(res: Result) -> None:
    """Вопрос включает SMS, которую sms.md принял или на которую не ответил."""
    fake = FakeSmsMd()
    text = "Buna ziua! Va asteptam maine la 12:00. Raspundeti: https://{}/{}"
    n = iter(range(1000))
    try:
        with _env() as env, Server(env={**env, **fake.env(DP_LINK_HOST=HOST)}) as s:
            admin, c = Client(s.url).login(), Client(s.url)
            cid, tok = _premium(s, admin, "Clinica Unu", "7777777777701")
            cid2, tok2 = _premium(s, admin, "Clinica Doi", "7777777777702")
            prog = Program(s.url, tok)
            prog.get("/v1/sms/account")
            until = _z(_soon())

            def give(units: int) -> None:
                _sql(s, "INSERT INTO sms_ledger(clinic_id, delta, reason, at, who) VALUES(?,?,'bonus','2026-10-01T00:00:00Z','t')", cid, units)

            def one(mode: str, host: str = HOST, code: str = "") -> tuple[str, int, str]:
                code, idem = code or _visit(c, tok, until)[0], f"appt:{next(n)}:day_before:x"
                fake.mode = mode
                return code, prog.send(idem, text=text.format(host, code))[0], idem

            code, st, _ = one("ok")
            res.check("остатка нет: SMS не ушла, вопроса нет", (st, _asked(s, code)), (402, False))
            give(30)
            res.check("код выдан, SMS ещё не было — вопроса нет", _asked(s, code), False)
            code, st, _ = one("ok")
            res.check("SMS принята — вопрос включён", (st, _asked(s, code)), (200, True))
            _sql(s, "UPDATE links SET ask_at='2026-01-01T00:00:00Z' WHERE code=?", code)
            one("ok", code=code)
            res.check("вторая SMS времени вопроса не меняет", _sql(s, "SELECT ask_at FROM links WHERE code=?", code), [("2026-01-01T00:00:00Z",)])
            pid = fake.sent[-1]["id"]
            fake.set_status(pid, 9)
            dlr = c.post_raw(f"/v1/smsmd/dlr/{DLR_SECRET}", fake.dlr(pid, 9))
            res.check("не доставлена — вопрос остаётся", (dlr.status, _asked(s, code)), (200, True))
            code, st, idem = one("lost")
            res.check("sms.md принял и промолчал — вопрос включён сразу", (st, _asked(s, code)), (503, True))
            back = _z(datetime.now(UTC) - timedelta(minutes=2))
            _sql(s, "UPDATE sms_messages SET sent_at=?, state_at=? WHERE error='no_answer'", back, back)
            _sql(s, "UPDATE links SET ask_at='' WHERE code=?", code)
            fake.mode, calls = "ok", fake.calls["send"]
            st = prog.send(idem, text=text.format(HOST, code))[0]
            res.check("найдена после молчания — вопрос включён, второй SMS нет", (st, _asked(s, code), fake.calls["send"]), (200, True, calls))
            got = {m: one(m) for m in ("422", "402", "429")}
            res.check("отказ sms.md после вставки строки — вопроса нет", {m: _asked(s, x[0]) for m, x in got.items()}, {m: False for m in got})
            theirs = _visit(c, tok2, until)[0]
            _, st, _ = one("ok", code=theirs)
            res.check("код чужой клиники в тексте — её вопрос не включён", (st, _asked(s, theirs)), (200, False))
            code, st, _ = one("ok", host="v.altul.md")
            res.check("ссылка на другой хост — не наша", (st, _asked(s, code)), (200, False))
            old = _api(c, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": until, "langs": ["ro"], "label": NAME, "phone": TEL})[1]["codes"][0]
            one("ok", code=old)
            res.check("код `confirm` SMS не трогает", _sql(s, "SELECT kind, ask_at, state FROM links WHERE code=?", old), [("confirm", "", "open")])
            _sql(s, "UPDATE sms_accounts SET daily_cap=0 WHERE clinic_id=?", cid)
            code, st, _ = one("ok")
            res.check("суточный потолок — вопроса нет", (st != 200, _asked(s, code)), (True, False))
        with _env() as env, Server(env={**env, **fake.env(DP_LINK_HOST=HOST, DP_SMS_QUIET="0-24")}) as s:
            admin, c = Client(s.url).login(), Client(s.url)
            cid, tok = _premium(s, admin, "Clinica Noapte", "7777777777703")
            code = _visit(c, tok, until)[0]
            st, got = Program(s.url, tok).send("appt:1:day_before:x", text=text.format(HOST, code))
            res.check("SMS не пустили (ночь или остаток) — вопроса нет", (st != 200, _asked(s, code)), (True, False))
    finally:
        fake.close()


def suite_program(res: Result) -> None:
    with _env() as env, Server(env={**env, **SMS_ENV}) as s:
        admin, c = Client(s.url).login(), Client(s.url)
        cid, tok = _premium(s, admin, "Clinica Unu", "7777777777711")
        _, tok2 = _premium(s, admin, "Clinica Doi", "7777777777712")
        u1, u2 = _z(_soon()), _z(_soon(3))
        res.check("ни одного кода визита, пока программа их не просит", _sql(s, "SELECT count(*) FROM links WHERE kind='visit'"), [(0,)])
        st, got = _api(c, "POST", "/v1/link/new", tok, {"kind": "visit", "label": NAME, "phone": TEL, "items": [
            {"until": u2, "lang": "ru"}, {"until": u1, "lang": "ro", "way": True}]})
        codes = got.get("codes") or ["", ""]
        res.check("new: хост, коды по порядку визитов", (st, got.get("host"), got.get("nr_gone"), [_sql(s, "SELECT until, lang, way, seq FROM links WHERE code=?", x) for x in codes]),
                  (200, HOST, [], [[(u2, "ru", 0, 0)], [(u1, "ro", 1, 0)]]))
        res.check("new: кривое — link_bad", _api(c, "POST", "/v1/link/new", tok, {"kind": "visit", "langs": ["ro"], "until": u1, "label": NAME})[1].get("code"), "link_bad")
        many = _visit(c, tok, *[u1] * 200, nr="A" * 22)
        res.check("200 визитов с номером — одним запросом", (len(set(many)), _sql(s, "SELECT count(*) FROM links WHERE nr<>''")), (200, [(0,)]))
        st, got = _api(c, "POST", "/v1/link/set", tok, {"items": [{"code": x, "until": u2, "ask_at": u1, "way": True, "nr": "A" * 22} for x in many]})
        res.check("set на 200 визитов, незнакомый номер назван один раз", (st, got), (200, {"ok": True, "done": 200, "gone": [], "nr_gone": ["A" * 22]}))
        res.check("set чужих кодов — gone", _api(c, "POST", "/v1/link/set", tok2, {"items": [{"code": codes[0], "until": u1}]})[1], {"ok": True, "done": 0, "gone": [codes[0]], "nr_gone": []})
        res.check("set: кривое тело, кривой JSON, без токена", (_api(c, "POST", "/v1/link/set", tok, {"items": []})[1].get("code"),
                  c._do("/v1/link/set", b"{", {**HDR, "Authorization": f"Bearer {tok}"}).status, c._do("/v1/link/set", b"{}", HDR).status), ("link_bad", 400, 401))

        nr = _post(c, "/app/api/vizite/tine", {"cod": codes[1], "nr": []})[1].get("nr", "")
        _sql(s, "UPDATE links SET state='yes', late=20, answered_at=? WHERE code=?", u1, codes[1])
        old = _api(c, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": u1, "langs": ["ro"], "label": NAME, "phone": TEL})[1]["codes"][0]
        _sql(s, "UPDATE links SET state='yes', answered_at=?, seq=9 WHERE code=?", u1, old)
        items = {i["code"]: i for i in _api(c, "GET", "/v1/link/inbox?after=0", tok)[1]["items"]}
        res.check("inbox: у визита ещё час, минуты и номер", {k: items[codes[1]].get(k) for k in ("state", "until", "late", "nr")}, {"state": "yes", "until": u1, "late": 20, "nr": nr})
        res.check("inbox: у `confirm` поля прежние", set(items[old]), {"code", "seq", "state", "at"})
        res.check("close с номером: визит закрыт, номер стёрт", (_api(c, "POST", "/v1/link/close", tok, {"codes": [codes[1]], "nr": [nr]})[1],
                  _sql(s, "SELECT state, nr FROM links WHERE code=?", codes[1]), _sql(s, "SELECT count(*) FROM link_phones")),
                  ({"ok": True, "closed": 1}, [("closed", "")], [(0,)]))
        res.check("close: кривой номер — link_bad", _api(c, "POST", "/v1/link/close", tok, {"codes": [codes[0]], "nr": ["x"]})[1].get("code"), "link_bad")
        res.check("close без nr — как раньше", _api(c, "POST", "/v1/link/close", tok, {"codes": [codes[0]]})[1], {"ok": True, "closed": 1})

        admin.post(f"/admin/clinics/{cid}/tier", tier="plus")
        plus = _visit(c, tok, u1)
        res.check("Plus: визит на странице есть", len(plus), 1)
        res.check("Plus: `confirm` по-прежнему закрыт", _api(c, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": u1, "langs": ["ro"], "label": NAME, "phone": TEL})[1].get("code"), "link_plan")
        _sql(s, "UPDATE subscriptions SET valid_until='2026-01-01T00:00:00Z' WHERE clinic_id=?", cid)
        res.check("подписки нет: new — отказ, set и close работают",
                  (_api(c, "POST", "/v1/link/new", tok, {"kind": "visit", "label": NAME, "phone": TEL, "items": [{"until": u1, "lang": "ro"}]})[1].get("code"),
                   _api(c, "POST", "/v1/link/set", tok, {"items": [{"code": plus[0], "until": u2}]})[1].get("done"),
                   _api(c, "POST", "/v1/link/close", tok, {"codes": plus})[1].get("closed")), ("link_plan", 1, 1))
        con = sqlite3.connect(s.dir / "cloud.db")
        try:
            con.execute("DELETE FROM links")
            cid2 = con.execute("SELECT id FROM clinics WHERE id<>?", (cid,)).fetchone()[0]
            con.executemany("INSERT INTO links(code, clinic_id, kind, lang, until, created_at) VALUES(?,?,'visit','ro',?,?)",
                            [(f"Q{i:05d}", cid2, u1, _z(datetime.now(UTC))) for i in range(config.LINK_DAILY - 1)])
            con.commit()
        finally:
            con.close()
        res.check("суточный потолок кодов общий с прежними видами", (_visit(c, tok2, u1, u1), len(_visit(c, tok2, u1))), ([], 1))


def _seen(r) -> dict:
    return json.loads(r.body.split(" ", 1)[1])


def suite_page(res: Result) -> None:
    """Страница и двери телефона; часы дверей стоят на утре дня визита."""
    start = _soon()
    u = _z(start)
    with _env(start.replace(hour=6)) as env, Server(env={**env, **SMS_ENV}) as s:
        admin, c = Client(s.url).login(), Client(s.url)
        cid, tok = _premium(s, admin, "Clinica Unu", "7777777777721")
        code, mute, shut = _visit(c, tok, u, u, u)
        _sql(s, "UPDATE links SET ask_at='2026-01-01T00:00:00Z' WHERE code IN (?,?)", code, shut)
        _api(c, "POST", "/v1/link/close", tok, {"codes": [shut]})
        path = f"/app/vizita/{code}"
        before = _sql(s, "SELECT * FROM links ORDER BY code")
        r = c.get(path)
        p = _seen(r)
        res.check("GET: страница с моделью, язык кода, подпись, хранение предлагают",
                  (r.status, p["v"]["state"], p["v"]["can_late"], p["lang"], p["just"], p["keep"], bool(p["mark"])), (200, "ask", True, "ro", False, True, True))
        res.ok("GET: no-store, CSP, без cookie", r.headers.get("cache-control") == "no-store" and "content-security-policy" in r.headers and "set-cookie" not in r.headers, r.headers)
        res.check("язык из адреса, чужой язык — язык кода", (_seen(c.get(path + "?l=ru"))["lang"], _seen(c.get(path + "?l=en"))["lang"]), ("ru", "ro"))
        res.check("на iPhone хранить пока не предлагают", _seen(c.get(path, headers={"User-Agent": IPHONE}))["keep"], False)
        res.check("GET ничего не записал", _sql(s, "SELECT * FROM links ORDER BY code"), before)
        r = c.get(f"/app/vizita/{shut}")
        res.check("закрытый — своя страница, без часа", (r.status, r.body.split(" ")[0], _seen(r)["v"]["start"]), (200, "CLOSED", ""))
        r = c.get("/app/vizita/ZZZZZZ?l=ru")
        res.check("нет кода — 404 без клиники", (r.status, r.body), (404, "DEAD ru False"))

        t = p["mark"]
        r = c.post(path, headers={"Origin": "https://altul.example"}, a="yes", t=t, u=u)
        res.check("чужой Origin — 403, не записано", (r.status, _sql(s, "SELECT state FROM links WHERE code=?", code)), (403, [("open",)]))
        r = c.post(path, a="yes", t="", u=u)
        res.check("без подписи — 403, не записано", (r.status, _seen(r)["just"], _sql(s, "SELECT state FROM links WHERE code=?", code)), (403, False, [("open",)]))
        r = c.post(path, a="yes", t=t, u=_z(start - timedelta(hours=1)))
        res.check("ответ на другой час: страница с нынешним, не записано", (r.status, _seen(r)["just"], _seen(r)["v"]["start"], _seen(r)["v"]["state"]), (200, False, u, "ask"))
        r = c.post(path, headers={"Origin": s.url}, a="late20", t=t, u=u, l="ru")
        res.check("«Întârzii 20»: записано, язык формы", (r.status, _seen(r)["just"], _seen(r)["lang"], _seen(r)["v"]["state"], _seen(r)["v"]["late"]), (200, True, "ru", "yes", 20))
        r = c.post(f"/app/vizita/{mute}", a="yes", t=_seen(c.get(f"/app/vizita/{mute}"))["mark"], u=u)
        res.check("SMS не было — ответ не записан", (_seen(r)["just"], _seen(r)["v"]["state"], _seen(r)["v"]["call"]), (False, "early", "eve"))
        res.check("ответ на закрытый — страница закрытого", c.post(f"/app/vizita/{shut}", a="yes", t=t, u=u).body.split(" ")[0], "CLOSED")

        for bad in ("", "?l=ru"):
            r = c.get(f"/r/{code}{bad}")
            res.check(f"короткий адрес ведёт на страницу визита{bad}", (r.status, r.location), (302, f"https://cloud.dentpilot.md/app/vizita/{code}"))

        st, got = _post(c, "/app/api/vizite/tine", {"cod": code, "nr": []})
        nr = got.get("nr", "")
        res.check("хранение: номер, имя; карточки нет — код клиники пуст", (st, set(got), plicuri.id_ok(nr), got.get("clinica"), got.get("nume")), (200, {"ok", "nr", "clinica", "nume"}, True, "", NAME))
        st, got = _post(c, "/app/api/vizite", {"nr": [nr, "B" * 22]})
        v = got["vizite"][0]
        res.check("список по номеру", (st, [x["cod"] for x in got["vizite"]], got["gone"], v["late"]), (200, [code], ["B" * 22], 20))
        r = c.post(path, a="no", t=v["t"], u=v["start"])
        res.check("ответ подписью из списка", (_seen(r)["just"], _seen(r)["v"]["state"]), (True, "no"))
        res.check("отказы дверей: пусто, лишние номера, не JSON, большое тело",
                  [_post(c, "/app/api/vizite", x) for x in ({}, {"nr": [nr] * 11}, b"{", b'{"nr":["' + b"A" * 5000 + b'"]}')], [(400, {"ok": False, "code": "viz_bad"})] * 4)
        res.check("чужой Origin у всех трёх дверей", [_post(c, "/app/api/vizite" + d, {"nr": [nr], "cod": code}, "https://altul.example") for d in ("", "/tine", "/renunta")],
                  [(403, {"ok": False, "code": "origin"})] * 3)
        res.check("код, которого нет, — viz_gone", _post(c, "/app/api/vizite/tine", {"cod": "ZZZZZZ"}), (404, {"ok": False, "code": "viz_gone"}))
        _put(s, "c9", "AAAAAA")
        own = _sql(s, "SELECT clinic_id FROM links WHERE code=?", mute)[0][0]
        res.check("карточки нет — страница без неё", (_seen(c.get(path))["crd"], _seen(c.get(path))["ios"]), (None, False))
        _sql(s, "UPDATE links SET clinic_id='c9' WHERE code IN (?,?)", mute, shut)
        got = [_seen(c.get(f"/app/vizita/{x}")) for x in (mute, shut)]
        res.check("страница получает открытую карточку, закрытый визит — тоже", ([(g["crd"] or {}).get("code") for g in got], got[1]["dated"]), (["AAAAAA"] * 2, True))
        _sql(s, "UPDATE links SET clinic_id=? WHERE code IN (?,?)", own, mute, shut)
        res.check("номер по карточке: программа его ещё не читает — viz_off", _post(c, "/app/api/vizite/tine", {"clinica": "AAAAAA"}), (409, {"ok": False, "code": "viz_off"}))
        res.check("«Renunță»: стёрто; незнакомый номер — тот же ответ",
                  (_post(c, "/app/api/vizite/renunta", {"nr": [nr]}), _post(c, "/app/api/vizite/renunta", {"nr": ["B" * 22]}), _sql(s, "SELECT count(*) FROM link_phones")),
                  ((200, {"ok": True}), (200, {"ok": True}), [(0,)]))

        for _ in range(12):
            r = c.get("/app/vizita/YYYYYY")
        res.check("перебор кодов с адреса — 429, живой код отвечает", (r.status, r.body, c.get(path).status), (429, "DEAD ro True", 200))
        res.check("перебор через «Păstrează» — тот же счёт", _post(c, "/app/api/vizite/tine", {"cod": "YYYYYY"})[0], 429)
        for _ in range(vizite.PER_HOUR["keep"]):
            st, got = _post(c, "/app/api/vizite/tine", {"cod": code})
        res.check("предел двери по адресу", (st, got), (429, {"ok": False, "code": "viz_limit"}))
        res.check("трейсбеков в логе нет", "Traceback" in s.log(), False)
    with _env(on=False) as env, Server(env=env) as s:
        c = Client(s.url)
        res.check("раздел выключен — двери 404", [c.get("/app/vizita/AAAAAA").status, _post(c, "/app/api/vizite", {"nr": ["A" * 22]})[0]], [404, 404])


def suite_hard_limit(res: Result) -> None:
    """Жёсткий предел у дверей визита: 100 промахов в час с адреса — живой код 429 на показ, ответ и хранение."""
    start = _soon()
    u = _z(start)
    with _env(start.replace(hour=6)) as env, Server(env={**env, **SMS_ENV}) as s:
        admin, c = Client(s.url).login(), Client(s.url)
        _, tok = _premium(s, admin, "Clinica Unu", "7777777777723")
        code = _visit(c, tok, u)[0]
        _sql(s, "UPDATE links SET ask_at='2026-01-01T00:00:00Z'")
        t = _seen(c.get(f"/app/vizita/{code}"))["mark"]

        def miss(n: int, ip: str, ua: str = IPHONE) -> None:
            for i in range(n):
                c.get(f"/app/vizita/ZZZZZZ?x={i}", headers={"X-Forwarded-For": ip, "User-Agent": ua})

        def live(ip: str) -> list[int]:
            h = {"X-Forwarded-For": ip}
            keep = c._do("/app/api/vizite/tine", json.dumps({"cod": code}).encode(), {"Content-Type": "application/json", **h})
            return [c.get(f"/app/vizita/{code}", headers=h).status, c.post(f"/app/vizita/{code}", headers=h, a="yes", t=t, u=u).status,
                    keep.status, c.get(f"/r/{code}", headers=h).status]

        miss(99, "203.0.113.7")
        res.check("99 промахов — визит открывается, ответ и хранение работают", live("203.0.113.7"), [200, 200, 200, 302])
        miss(1, "203.0.113.7")
        _sql(s, "UPDATE links SET state='open', nr=''")
        res.check("100 промахов — живой визит 429 на всех дверях", live("203.0.113.7"), [429] * 4)
        res.check("сверх предела ничего не записано", _sql(s, "SELECT state, nr FROM links"), [("open", "")])
        res.check("другой адрес не задет", live("203.0.113.8"), [200, 200, 200, 302])
        miss(100, "203.0.113.9", "Mozilla/5.0 (compatible; Googlebot/2.1)")
        res.check("подпись робота предела не обходит", live("203.0.113.9"), [429] * 4)
        res.check("промахи хранения и короткого адреса — в том же счёте",
                  [[c._do("/app/api/vizite/tine", b'{"cod":"YYYYYY"}', {"Content-Type": "application/json", "X-Forwarded-For": "203.0.113.10"}).status for _ in range(20)][0],
                   [c.get("/r/YYYYYY", headers={"X-Forwarded-For": "203.0.113.10"}).status for _ in range(80)][-1], live("203.0.113.10")[0]], [404, 429, 429])


def suite_offer_keep(res: Result) -> None:
    """Галочка в форме заявки: решает версия программы того компьютера, который забирает заявки."""
    saved = vizite.KEEP_FROM
    with _base() as con:
        dev = [r[1] for r in con.execute("PRAGMA table_info(devices)")]
        if not res.ok("якорь: у компьютера есть версия, у ключа заявок — компьютер",
                      "version" in dev and "device" in [r[1] for r in con.execute("PRAGMA table_info(app_keys)")], dev):
            return
        con.execute("PRAGMA foreign_keys=OFF")

        def device(version: str) -> None:
            for table, row in (("devices", {"id": "d1", "clinic_id": "c1", "version": version}), ("app_keys", {"clinic_id": "c1", "device": "d1"})):
                need = {r[1]: row.get(r[1], "1") for r in con.execute(f"PRAGMA table_info({table})") if r[1] in row or (r[3] and r[4] is None)}
                con.execute(f"INSERT OR REPLACE INTO {table}({','.join(need)}) VALUES({','.join('?' * len(need))})", tuple(need.values()))

        try:
            device("9.9.9")
            res.check("порог не задан — не предлагаем никому", vizite.keep_offer(con, "c1"), False)
            vizite.KEEP_FROM = "2.36.0"
            res.check("порог задан: новая программа", vizite.keep_offer(con, "c1"), True)
            device("2.36.0")
            res.check("ровно порог", vizite.keep_offer(con, "c1"), True)
            device("2.35.9")
            res.check("старая программа номера не прочтёт", vizite.keep_offer(con, "c1"), False)
            res.check("клиника без компьютера", vizite.keep_offer(con, "c2"), False)
        finally:
            vizite.KEEP_FROM = saved


def suite_patient_pages(res: Result) -> None:
    """«Clinica mea» и форма заявки: пока визиты выключены, вызовы страниц прежние; номеров телефона страницам не дают."""
    calls: list[tuple] = []

    @contextmanager
    def base():
        yield None

    def seen(name: str):
        return lambda *a, **k: (calls.append((name, len(a), k)), name)[1]

    crd, to = {"code": "AAAAAA"}, {"clinic": "c1"}
    with (patch.object(routes_patient.db, "connect", base), patch.object(routes_patient.catalog, "visible", lambda con, now: []),
          patch.object(routes_patient.catalog, "by_code", lambda con, code, now: crd), patch.object(routes_patient.cereri, "target", lambda con, code, now: to),
          patch.object(routes_patient.mea_page, "page", seen("mea")), patch.object(routes_patient.cereri_page, "page", seen("cerere"))):
        def both() -> list[tuple]:
            calls.clear()
            routes_patient.mea()
            routes_patient.cerere("AAAAAA")
            return list(calls)

        res.check("визиты выключены: обе страницы зовут как раньше", both(), [("mea", 2, {}), ("cerere", 5, {})])
        with patch.object(vizite, "VISITS", True), patch.object(vizite, "keep_offer", lambda con, cid: cid == "c1"):
            res.check("включены: раздел и галочка, номеров телефона в вызове нет", both(), [("mea", 2, {"visits": True}), ("cerere", 5, {"keep": True, "ios": False})])
            to = None
            res.check("клиника заявок не берёт — галочки нет", both()[1], ("cerere", 5, {}))


def suite_old(res: Result) -> None:
    """Прежние ссылки: `confirm` без права — звонок вместо кнопок; с правом и `offer` — как раньше."""
    with _env() as env, Server(env={**env, **SMS_ENV}) as s:
        admin, c = Client(s.url).login(), Client(s.url)
        cid, tok = _premium(s, admin, "Clinica Unu", "7777777777731")
        body = {"kind": "confirm", "until": _z(_soon()), "langs": ["ro", "ro"], "label": NAME, "phone": TEL}
        quiet, said = _api(c, "POST", "/v1/link/new", tok, body)[1]["codes"]
        t = {x: re.search(r"name='t' value='([^']+)'", c.get(f"/r/{x}").body) for x in (quiet, said)}
        if not res.ok("якорь: с правом кнопки есть", all(t.values()) and "value='yes'" in c.get(f"/r/{quiet}").body):
            return
        c.post(f"/r/{said}", a="yes", t=t[said][1])
        admin.post(f"/admin/clinics/{cid}/tier", tier="plus")
        r = c.get(f"/r/{quiet}")
        res.check("без права: кнопок нет, звонок есть", (r.status, "<button" in r.body, "href='tel:+37322000012'" in r.body), (200, False, True))
        r = c.post(f"/r/{quiet}", a="yes", t=t[quiet][1])
        res.check("без права «Vin» не записан и спасибо не сказано", (_sql(s, "SELECT state, seq FROM links WHERE code=?", quiet), "class='anim'" in r.body), ([("open", 0)], False))
        r = c.get(f"/r/{said}")
        res.check("без права прежний ответ виден, изменить нельзя", ("Ați confirmat deja" in r.body, "<button" in r.body, "href='tel:" in r.body), (True, False, True))
        admin.post(f"/admin/clinics/{cid}/tier", tier="premium")
        res.check("право вернулось — кнопки вернулись", "value='yes'" in c.get(f"/r/{quiet}").body, True)
        con = sqlite3.connect(s.dir / "cloud.db")
        con.row_factory = sqlite3.Row
        try:
            con.execute("UPDATE subscriptions SET tier='plus'")
            row = {"kind": "offer", "clinic_id": cid}
            res.check("право проверяется только у `confirm`", plink.allowed(con, row, datetime.now(UTC)), True)
        finally:
            con.close()


def suite_daily(res: Result) -> None:
    """Ежедневная задача стирает и коды, и номера; удаление клиники уносит всё."""
    with _env() as env, Server(env=env) as s:
        admin, c = Client(s.url).login(), Client(s.url)
        cid, tok = _premium(s, admin, "Clinica Unu", "7777777777741")
        code = _visit(c, tok, _z(_soon()))[0]
        nr = _post(c, "/app/api/vizite/tine", {"cod": code})[1]["nr"]
        old = _z(datetime.now(UTC) - timedelta(days=200))
        for one in ("C" * 22, "D" * 22):
            _sql(s, "INSERT INTO link_phones(nr, clinic_id, at, last_at) VALUES(?,?,?,?)", one, cid, old, old)
        _sql(s, "INSERT INTO links(code, clinic_id, kind, lang, until, created_at, nr) VALUES('DDDDDD',?,'visit','ro',?,?,?)",
             cid, _z(datetime.now(UTC) - timedelta(days=5)), old, "D" * 22)
        rc, out = _run_daily(s)
        res.check("задача: старый номер стёрт, живой остался", (rc, {r[0] for r in _sql(s, "SELECT nr FROM link_phones")}), (0, {nr, "D" * 22}))
        res.check("задача: код визита стёрт через три дня, номер помнит этот визит",
                  _sql(s, "SELECT code FROM links WHERE code='DDDDDD'") + [_sql(s, "SELECT last_at>? FROM link_phones WHERE nr=?", old, "D" * 22)[0]], [(1,)])


def suite_log(res: Result) -> None:
    res.check("маска: код визита в пути", logmask.mask('"GET /app/vizita/K7Q2MX?l=ru HTTP/1.1" 200'), '"GET /app/vizita/<cod>?l=ru HTTP/1.1" 200')
    with _env() as env, Server(env=env, log_level="info") as s:
        admin, c = Client(s.url).login(), Client(s.url)
        _, tok = _premium(s, admin, "Clinica Jurnal", "7777777777751")
        code = _visit(c, tok, _z(_soon()))[0]
        c.get(f"/app/vizita/{code}")
        c.post(f"/app/vizita/{code}", a="yes", t="x", u="x")
        nr = _post(c, "/app/api/vizite/tine", {"cod": code})[1]["nr"]
        _post(c, "/app/api/vizite", {"nr": [nr]})
        time.sleep(0.3)                  # журнал доступа пишется после ответа
        log = s.log()
        res.check("якорь: двери в журнале видны", (log.count("/app/vizita/<cod>"), "/app/api/vizite/tine" in log), (2, True))
        res.check("ни кода, ни номера в журнале", (code in log, nr in log), (False, False))


SUITES = [
    ("Визиты: шаг 33 — колонки, номера телефонов, обрыв и повтор", suite_schema),
    ("Визиты: модель — состояния, канун и день визита по Кишинёву, право", suite_view),
    ("Визиты: «Cum ajung» только из видимой карточки", suite_way),
    ("Визиты: ответ — час, минуты, право, подпись формы", suite_answer),
    ("Визиты: set — перенос, туда и обратно, отмена и восстановление, кривые тела", suite_put),
    ("Визиты: номер телефона — один на клинику, отказ не воскресает", suite_numbers),
    ("Визиты: уборка кодов и номеров, итог месяца", suite_purge),
    ("Визиты: вопрос включает SMS — принята, молчание, отказы, чужой код", suite_sms),
    ("Визиты: программа — new · set · inbox · close, тарифы, потолок", suite_program),
    ("Визиты: страница и двери телефона", suite_page),
    ("Визиты: 100 промахов с адреса — живой визит молчит", suite_hard_limit),
    ("Визиты: хранение в форме заявки — по версии программы", suite_offer_keep),
    ("Визиты: «Clinica mea» и форма заявки — прежние, пока выключено", suite_patient_pages),
    ("Визиты: прежние ссылки без права — звонок", suite_old),
    ("Визиты: ежедневная задача", suite_daily),
    ("Визиты: код и номер мимо журнала доступа", suite_log),
]
