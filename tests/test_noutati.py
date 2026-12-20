"""«Ce e nou»: файл описаний, описание выпуска туда и обратно, «увидел» у каждой учётки (ветка PIN-файла)."""
import asyncio
import contextlib
import importlib
import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import types
from datetime import datetime

from harness import BOT, ROOT, Client, Result, Server, TZ

sys.path.insert(0, str(BOT))

from app import engine as eng  # noqa: E402
from app import update as upd  # noqa: E402
from app.core import dbkey, notices, noutati, noutati_seen  # noqa: E402
from app.core.auth import PERMS, ROLE_MEDIC, ROLE_RECEPTIE  # noqa: E402
from app.modules.settings import system  # noqa: E402

NO_KEY = {"ADMIN_KEY": ""}
CUR = eng.APP_VERSION
BODY = "Ecran complet și grupuri de medici.\n\n- Ecran complet — Doar grila zilei.\n- Grupuri — Dintr-un clic."
FAKE = {"DENTART_FAKE_UPDATE_URL": "http://127.0.0.1:9/DentPilot-Setup-9.9.9.zip", "DENTART_FAKE_UPDATE_BODY": BODY}
OLD_BELL = "Gata de instalat. Programul se închide aproximativ 20 de secunde."


def _it(title: str, perm: str | None = None) -> dict:
    return {"icon": "check", "title": title, "text": "x", "where": "/admin", "perm": perm}


def _titles(groups: list) -> list:
    return [(e["version"], [i["title"] for i in e["items"]]) for e in groups]


# ---------- файл и описание выпуска ----------


def suite_file(res: Result) -> None:
    found = noutati.read()
    res.ok("исходники нашлись: файл описаний читается", bool(found), str(noutati.FILE))
    e = noutati.entry(CUR, found)
    res.ok(f"у нынешней версии {CUR} есть запись с главным и пунктами", bool(e and e["main"] and e["items"]), repr(e))
    res.check("записи новее выше", [x["version"] for x in found],
              sorted((x["version"] for x in found), key=noutati.ver, reverse=True))
    for x in found:
        res.check(f"{x['version']}: описание выпуска разбирается в те же главное и пункты",
                  noutati.parse_body(noutati.body(x)),
                  {"main": x["main"], "items": [{"title": i["title"], "text": i["text"]} for i in x["items"]]})
    res.ok("вшитая запись — та же, что читает окно", noutati.entries() == found)
    spec = (ROOT / "Build-Engine.ps1").read_text(encoding="utf-8")
    res.ok("файл едет в собранную программу: строка --add-data", f'\\bot\\app\\{noutati.FILE};app"' in spec)


def suite_parse(res: Result) -> None:
    good = noutati.parse_body("Ziua nouă, «Azi» și medicii.\n\n- Titlu — un rând.\n- Al doilea — încă unul.")
    want = {"main": "Ziua nouă, «Azi» și medicii",
            "items": [{"title": "Titlu", "text": "un rând."}, {"title": "Al doilea", "text": "încă unul."}]}
    res.check("простой текст — главное без точки и пункты", good, want)
    res.check("переводы строк Windows — то же",
              noutati.parse_body("Ziua nouă, «Azi» și medicii.\r\n\r\n- Titlu — un rând.\r\n- Al doilea — încă unul."),
              want)
    res.check("главное в две строки — одна строка", noutati.parse_body("Ziua\nnouă\n\n- A — b")["main"], "Ziua nouă")
    for why, text in (("пусто", ""), ("не строка", None), ("только пробелы", "  \n "),
                      ("HTML", "<b>Nou</b>\n\n- A — b"), ("стрелка Windows", "Nou \u2192 vechi"),
                      ("эмодзи", "Nou \U0001F600"), ("управляющий знак", "Nou\x07"),
                      ("невидимый знак", "No\u200bu"), ("главное длиннее потолка", "a" * (noutati.NOTE_MAIN_MAX + 1)),
                      ("описание больше потолка", "Nou\n\n" + "- a — b\n" * 3000),
                      ("сразу пункты, без главного", "- A — b")):
        res.check(f"{why} — описания нет, строка остаётся прежней", noutati.parse_body(text), None)
    long = "c" * (noutati.NOTE_LINE_MAX + 1)
    got = noutati.parse_body("Nou\n\n- A — b\n- без разделителя\n- <i>x</i> — y\n- B — " + long + "\n"
                             + "\n".join(f"- T{i} — t" for i in range(12)))
    res.check("негодные пункты пропущены, больше восьми — нет", [i["title"] for i in got["items"]],
              ["A"] + [f"T{i}" for i in range(7)])
    res.check("пустое описание старых выпусков — описания нет", noutati.parse_body(""), None)
    res.check("предложение получает точку один раз", (noutati.sentence("a"), noutati.sentence("a.")), ("a.", "a."))
    res.ok("версии сравниваются числами: 2.10.0 новее 2.9.0", noutati.ver("2.10.0") > noutati.ver("2.9.0"))
    for bad in ("2.31.0\n", " 2.31.0", "2.31.0 ", "v2.31.0", "2.31", "2.31.0.1", "\u0662.\u0663\u0661.\u0660", ""):
        res.check(f"не версия: {bad!r}", noutati.ver(bad), None)
    nine = json.dumps([{"version": v, "main": v, "items": [_it(v)]} for v in ("2.9.0", "2.10.0")])
    res.check("записи по номеру: 2.10.0 выше 2.9.0", [e["version"] for e in noutati.parse(nine)], ["2.10.0", "2.9.0"])


# ---------- окно: что не видел, по правам ----------


E = [
    {"version": "2.33.0", "date": "", "main": "viitor", "items": [_it("f")]},
    {"version": "2.31.0", "date": "2026-12-18", "main": "trei",
     "items": [_it("a"), _it("b", "settings"), _it("c"), _it("d")]},
    {"version": "2.30.0", "date": "", "main": "doi", "items": [_it("e"), _it("g"), _it("h"), _it("i")]},
    {"version": "2.29.0", "date": "", "main": "unu", "items": [_it("j")]},
]


def suite_view(res: Result) -> None:
    boss, med = (lambda p: True), (lambda p: False)
    v = noutati_seen.view(E, "2.31.0", "2.29.0", None, boss)
    res.check("через две версии — одно окно, новее выше, не больше пяти пунктов", _titles(v["unseen"]),
              [("2.31.0", ["a", "b", "c", "d"]), ("2.30.0", ["e"])])
    res.check("не влезшее — числом", v["more"], 3)
    nine = noutati.parse(json.dumps([{"version": x, "main": x, "items": [_it(x)]} for x in ("2.9.0", "2.10.0")]))
    res.check("окно числами: отметивший 2.9.0 на 2.10.0 видит 2.10.0",
              _titles(noutati_seen.view(nine, "2.10.0", "2.9.0", "2.9.0", boss)["unseen"]), [("2.10.0", ["2.10.0"])])
    res.check("окно показать", v["show"], True)
    res.ok("версия новее программы в окно не попадает", all(e["version"] != "2.33.0" for e in v["unseen"]))
    res.ok("право пункта клиенту не уезжает",
           all(set(i) == {"icon", "title", "text", "where"} for e in v["unseen"] for i in e["items"]))
    res.ok("без ?all истории нет", "history" not in v)
    res.check("врачу — без пункта директора", _titles(noutati_seen.view(E, "2.31.0", "2.30.0", None, med)["unseen"]),
              [("2.31.0", ["a", "c", "d"])])
    res.check("отметка на нынешней — окна нет", noutati_seen.view(E, "2.31.0", "2.29.0", "2.31.0", boss)["show"], False)
    res.check("своя отметка важнее порога: отметивший 2.29 видит 2.30 и 2.31",
              _titles(noutati_seen.view(E, "2.31.0", "2.31.0", "2.29.0", boss)["unseen"]),
              [("2.31.0", ["a", "b", "c", "d"]), ("2.30.0", ["e"])])
    res.check("отметка новее программы (откат) — окна нет", noutati_seen.view(E, "2.30.0", "2.29.0", "2.31.0", boss)["show"],
              False)
    res.check("отметка между версиями — только новее неё", _titles(noutati_seen.view(E, "2.31.0", "2.29.0", "2.30.0",
                                                                                     boss)["unseen"]),
              [("2.31.0", ["a", "b", "c", "d"])])
    only_boss = [{"version": "2.31.0", "date": "", "main": "m", "items": [_it("z", "settings")]}]
    res.check("человеку не видно ни одного пункта — окна нет", noutati_seen.view(only_boss, "2.31.0", "0.0.0", None, med),
              {"version": "2.31.0", "show": False, "unseen": [], "more": 0})
    h = noutati_seen.view(E, "2.31.0", "2.31.0", None, med, history=True)
    res.check("история — все версии до нынешней, по правам", _titles(h["history"]),
              [("2.31.0", ["a", "c", "d"]), ("2.30.0", ["e", "g", "h", "i"]), ("2.29.0", ["j"])])

    fa = noutati_seen.floor_after
    res.check("чистая установка: учёток нет — порог на нынешней", fa(None, None, "2.31.0", False, E), "2.31.0")
    res.check("первый запуск окна на данных с учётками — новое только нынешняя запись",
              fa(None, None, "2.31.0", True, E), "2.30.0")
    res.check("…а записи ниже нет — показать нынешнюю", fa(None, None, "2.29.0", True, E), noutati_seen.ZERO)
    res.check("обновление: порог — прошлая версия", fa("2.29.0", "2.29.0", "2.31.0", True, E), "2.29.0")
    res.check("тот же запуск — порог прежний", fa("2.31.0", "2.30.0", "2.31.0", True, E), "2.30.0")
    res.check("откат на старую — порог не выше её", fa("2.33.0", "2.33.0", "2.31.0", True, E), "2.31.0")
    res.check("порог не читается — как на нынешней", fa("2.31.0", "x", "2.31.0", True, E), "2.31.0")
    _startups(res)


def _startup(meta: dict, people: list, current: str) -> str:
    """Решение старта на словаре вместо schema_meta; ответ — порог этого запуска."""
    marks = {u: meta.get(noutati_seen.META_SEEN + u) for u in people}
    new, writes = noutati_seen.plan(meta.get(noutati_seen.META_RAN), meta.get(noutati_seen.META_FLOOR), current,
                                    people, marks, E)
    meta.update(writes)
    return new


def _broken_start() -> str | None:
    """Старт, у которого база не пишется: ответ — порог после него или текст исключения."""
    async def fail():
        raise OSError("database is locked")

    saved = noutati_seen._startup, noutati_seen._floor["v"]
    try:
        noutati_seen._startup = fail
        asyncio.run(noutati_seen.startup())
        return noutati_seen._floor["v"]
    except Exception as e:  # noqa: BLE001 — исключение и есть ответ набору
        return repr(e)
    finally:
        noutati_seen._startup, noutati_seen._floor["v"] = saved


def _startups(res: Result) -> None:
    boss = lambda p: True  # noqa: E731
    meta: dict = {}
    _startup(meta, ["dir", "ana"], "2.30.0")
    meta[noutati_seen.META_SEEN + "dir"] = "2.30.0"
    floor = _startup(meta, ["dir", "ana"], "2.31.0")

    def seen(uid: str) -> list:
        return _titles(noutati_seen.view(E, "2.31.0", floor, meta.get(noutati_seen.META_SEEN + uid), boss)["unseen"])

    res.check("обновление 2.30 → 2.31: директор закрыл 2.30 — видит 2.31", seen("dir"), [("2.31.0", ["a", "b", "c", "d"])])
    res.check("…регистратура окна 2.30 не открывала — видит 2.31 и 2.30, ничего не пропало", seen("ana"),
              [("2.31.0", ["a", "b", "c", "d"]), ("2.30.0", ["e"])])
    res.check("…новая учётка после обновления — только 2.31", seen("nou"), [("2.31.0", ["a", "b", "c", "d"])])
    _, writes = noutati_seen.plan("2.30.0", noutati_seen.ZERO, "2.31.0", ["dir", "ana"], {"dir": "2.30.0"}, E)
    res.check("запись по порядку: сперва отметка регистратуры, потом порог — обрыв между ними ничего не теряет",
              list(writes), [noutati_seen.META_SEEN + "ana", noutati_seen.META_FLOOR, noutati_seen.META_RAN])
    res.check("база не пишется на старте — старт идёт дальше, окна нет", _broken_start(), eng.APP_VERSION)


# ---------- до обновления: «Nou: …» ----------


def suite_lines(res: Result) -> None:
    keep, saved = dict(upd.STATE), (upd._schedule, upd._from_server, upd._api, upd.us.ask)
    fake = os.environ.pop("DENTART_FAKE_UPDATE_URL", None)
    t = datetime(2026, 12, 18, 11, 0, tzinfo=TZ)
    try:
        upd._schedule = lambda delay: None
        upd.STATE.update(latest="v9.9.9", setup_url="http://127.0.0.1:9/x.zip", notes=None)
        it = notices.update_item(t)
        res.check("без описания — уведомление прежними словами", (it["title"], it["body"]),
                  ("Versiune nouă DentPilot", "DentPilot 9.9.9 este gata — actualizați în Setări › Stare sistem."))
        res.check("…колокольчик тоже", notices._update_bell(t)["text"], OLD_BELL)
        res.check("…а в «Stare sistem» описания нет", system.update_state()["notes"], None)

        upd.STATE["notes"] = noutati.parse_body(BODY)
        it = notices.update_item(t)
        res.check("с описанием — «Nou: …» в уведомлении", (it["title"], it["body"]),
                  ("DentPilot 9.9.9 este gata",
                   "Nou: Ecran complet și grupuri de medici. Actualizați în Setări › Stare sistem."))
        res.check("id уведомления прежний — оболочка не покажет его второй раз за день", it["id"], "update:9.9.9:20261218")
        res.check("колокольчик — «Nou: …» перед прежними словами", notices._update_bell(t)["text"],
                  f"Nou: Ecran complet și grupuri de medici. {OLD_BELL}")
        res.check("«Stare sistem» — главное и пункты", system.update_state()["notes"], noutati.parse_body(BODY))
        upd.STATE["notes"] = noutati.parse_body("a" * noutati.NOTE_MAIN_MAX)
        body = notices.update_item(t)["body"]
        res.ok("самое длинное главное — один абзац в потолке оболочки (400)", "\n" not in body and len(body) <= 400,
               f"{len(body)} знаков")
        upd.STATE.update(latest=f"v{CUR}")
        res.check("версия не новее — описания нет нигде", (upd.notes(), system.update_state()["notes"]), (None, None))

        rel = {"tag_name": "v9.9.9", "html_url": "https://github.com/x/releases/tag/v9.9.9", "body": BODY,
               "assets": []}
        upd._from_server = lambda ch: None
        upd._api = lambda path: rel
        upd._check()
        res.check("GitHub: описание из body ответа о выпуске", upd.STATE["notes"], noutati.parse_body(BODY))
        for why, text in (("пустое", ""), ("нет поля", None), ("с HTML", "<script>x</script>")):
            rel["body"] = text
            upd._check()
            res.check(f"GitHub: описание {why} — описания нет", upd.STATE["notes"], None)

        upd._from_server = saved[1]
        _wire(res, t)
    finally:
        upd._schedule, upd._from_server, upd._api, upd.us.ask = saved
        upd.STATE.clear()
        upd.STATE.update(keep)
        if fake is not None:
            os.environ["DENTART_FAKE_UPDATE_URL"] = fake


def _wire(res: Result, t: datetime) -> None:
    us, tag, name = upd.us, "v9.9.9", "DentPilot-Setup-9.9.9.zip"
    setup = {"name": name, "url": f"https://github.com/{upd.REPO}/releases/download/{tag}/{name}",
             "sha256": "a" * 64, "size": 10_000_000}
    page = f"https://github.com/{upd.REPO}/releases/tag/{tag}"
    wire = {"ok": True, "tag": tag, "page": page, "prerelease": False, "setup": setup}
    today = {"tag": tag, "version": "9.9.9", "prerelease": False, "page": page, "exe": None, "setup": setup}
    res.check("провод: поля notes нет — ответ прежний, слово в слово", us.check(wire, upd.REPO, CUR), today)
    res.check("провод: notes есть — едет как есть", us.check({**wire, "notes": BODY}, upd.REPO, CUR),
              {**today, "notes": BODY})
    for why, val in (("не строка", ["x"]), ("число", 7), ("null", None), ("длиннее потолка", "a" * (us.MAX_NOTES + 1))):
        res.check(f"провод: notes {why} — ответ прежний", us.check({**wire, "notes": val}, upd.REPO, CUR), today)
    res.check("потолок провода — потолок описания", us.MAX_NOTES, noutati.BODY_MAX)
    for why, sent, want in (("годное", {**wire, "notes": BODY}, noutati.parse_body(BODY)),
                            ("с HTML", {**wire, "notes": "<b>Nou</b>"}, None),
                            ("с управляющим знаком", {**wire, "notes": "Nou\x07"}, None),
                            ("без поля (сегодня)", wire, None)):
        us.ask = lambda *a, _s=sent, **k: (us.NEWER, us.check(_s, upd.REPO, CUR))
        upd._check()
        res.check(f"сервер DentPilot: описание {why} — {'«Nou: …»' if want else 'строки прежние'}",
                  upd.STATE["notes"], want)
    it = notices.update_item(t)
    res.check("сервер без описания: уведомление прежними словами", (it["title"], it["body"]),
              ("Versiune nouă DentPilot", "DentPilot 9.9.9 este gata — actualizați în Setări › Stare sistem."))


# ---------- двери и «увидел» по учётке ----------


def _login(url: str, pin: str) -> Client:
    c = Client(url)
    c.post("/admin/login", password=pin, next="/admin")
    return c


def _get(c: Client, history: bool = False) -> dict:
    r = c.get("/api/noutati?all=1" if history else "/api/noutati")
    return json.loads(r.body)["data"] if r.status == 200 else {"status": r.status}


def _meta(folder: pathlib.Path, sql: str, *args) -> None:
    con = sqlite3.connect(folder / "dental.db")
    con.execute(sql, args)
    con.commit()
    con.close()


def suite_api(res: Result) -> None:
    s1 = Server(env={**NO_KEY, **FAKE, "DENTART_UPDATE_CHECK": ""}, keep_dir=True)
    try:
        _api(res, s1)
    finally:
        s1.drop()


def _api(res: Result, s1: Server) -> None:
    e = noutati.entry(CUR)

    def want(role: str) -> tuple[list, int]:
        mine = [i["title"] for i in e["items"] if i["perm"] is None or i["perm"] in PERMS[role]]
        return mine[:noutati_seen.WINDOW_MAX], max(0, len(mine) - noutati_seen.WINDOW_MAX)

    def shown(d: dict) -> tuple[list, int]:
        return [i["title"] for g in d.get("unseen", []) for i in g["items"]], d.get("more")

    with s1 as s:
        res.check("без входа — 401", Client(s.url).get("/api/noutati").status, 401)
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        d = _get(boss)
        res.check("чистая установка: окна нет", (d.get("show"), d.get("unseen")), (False, []))
        h = _get(boss, history=True)
        res.ok("история есть и в чистой установке: меню «Ajutor» не пустое",
               [x["version"] for x in h.get("history", [])][:1] == [CUR], repr(h)[:300])
        for body in ({"uid": "d2", "name": "Dr. Doi", "role": "medic", "doctor_id": "d2", "pin": "2222"},
                     {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"}):
            res.check(f"учётка {body['role']} заведена", boss.post_json("/api/settings/users", body).msg, "ok_user")

        boss.post_json("/api/settings/system/check", {})
        notes = json.loads(boss.get("/api/settings/system").body)["data"]["update"]["notes"]
        res.check("«Stare sistem»: что нового в новой версии — из описания выпуска", notes, noutati.parse_body(BODY))
        bell = json.loads(boss.get("/api/notices").body)["data"]
        row = next((x for x in bell["items"] if x["id"].startswith("update:")), {})
        res.check("колокольчик: «Nou: …» перед прежними словами", row.get("text"),
                  f"Nou: Ecran complet și grupuri de medici. {OLD_BELL}")

    # обновление с версии, где окна не было: на данных с учётками отметок окна ещё нет
    _meta(s1.dir, "DELETE FROM schema_meta WHERE key LIKE 'noutati%'")
    with Server(env=NO_KEY, dir_=s1.dir) as s:
        boss, med, ana = (_login(s.url, p) for p in ("1111", "2222", "4444"))
        d = _get(boss)
        res.check("обновление с версии без окна: директору окно нынешней версии",
                  (d.get("show"), [g["version"] for g in d.get("unseen", [])]), (True, [CUR]))
        res.check("директору — первые пять пунктов, остальное числом", shown(d), want("director"))
        res.check("регистратуре — по её правам", shown(_get(ana)), want(ROLE_RECEPTIE))
        res.check("врачу — по его правам", shown(_get(med)), want(ROLE_MEDIC))
        r = boss.post_json("/api/noutati/seen", {"version": CUR})
        res.check("«Am înțeles» — ответ свежей моделью, окна нет", (r.status, json.loads(r.body)["data"]["show"]),
                  (200, False))
        res.check("…а у регистратуры окно осталось", _get(ana)["show"], True)
        for why, payload in (("версия новее программы", {"version": "99.0.0"}), ("не версия", {"version": "x"}),
                             ("без версии", {}), ("число", {"version": 2}),
                             ("перевод строки в конце", {"version": CUR + "\n"})):
            res.check(f"«увидел»: {why} — 422", boss.post_json("/api/noutati/seen", payload).status, 422)
        res.check("«увидел» без входа — 401", Client(s.url).post_json("/api/noutati/seen", {"version": CUR}).status, 401)
        res.check("отметка только растёт: закрыть старое окно — новое не открывается",
                  json.loads(boss.post_json("/api/noutati/seen", {"version": "0.0.1"}).body)["data"]["show"], False)

    # следующий запуск — уже на новой версии: прошлая записана меньше нынешней, порог — ещё ниже, как у живых данных
    # (первый запуск ставит его по записям файла: со второй записью он выше подставленной версии)
    _meta(s1.dir, "UPDATE schema_meta SET value = '0.0.1' WHERE key = 'noutati_ran'")
    _meta(s1.dir, "UPDATE schema_meta SET value = ? WHERE key = 'noutati_floor'", noutati_seen.ZERO)
    with Server(env=NO_KEY, dir_=s1.dir) as s:
        boss, med, ana = (_login(s.url, p) for p in ("1111", "2222", "4444"))
        res.check("«увидел» переживает перезапуск и обновление: у директора окна нет", _get(boss)["show"], False)
        res.check("у регистратуры и врача — окно нынешней версии", (_get(ana)["show"], _get(med)["show"]), (True, True))
        med.post_json("/api/noutati/seen", {"version": CUR})
        res.check("отметка врача — его: у регистратуры окно осталось", (_get(med)["show"], _get(ana)["show"]),
                  (False, True))
    con = sqlite3.connect(s1.dir / "dental.db")
    rows = dict(con.execute("SELECT key, value FROM schema_meta WHERE key LIKE 'noutati%'").fetchall())
    con.close()
    res.check("порог поднялся до прошлой версии, регистратура сохранила прежний своей отметкой",
              (rows.get(noutati_seen.META_FLOOR), rows.get(noutati_seen.META_SEEN + "ana"),
               sorted(v for k, v in rows.items() if k.startswith(noutati_seen.META_SEEN))),
              ("0.0.1", noutati_seen.ZERO, sorted([CUR, CUR, noutati_seen.ZERO])))


# ---------- ключ картотеки не читается ----------


def _cipher(folder: pathlib.Path, key: bytes, sql: str) -> list:
    import sqlcipher3.dbapi2 as sq
    con = sq.connect(str(folder / "dental.db"))
    try:
        con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
        rows = con.execute(sql).fetchall()
        con.commit()
        return rows
    finally:
        con.close()


def _plain_reads(folder: pathlib.Path) -> bool:
    con = sqlite3.connect(folder / "dental.db")
    try:
        con.execute("SELECT 1 FROM schema_meta").fetchone()
        return True
    except sqlite3.DatabaseError:
        return False
    finally:
        con.close()


def suite_recover(res: Result) -> None:
    s1 = Server(env=NO_KEY, keep_dir=True)
    try:
        _recover(res, s1)
    finally:
        s1.drop()


def _recover(res: Result, s1: Server) -> None:
    key, marks = dbkey.generate(), "SELECT key, value FROM schema_meta WHERE key LIKE 'noutati%'"
    if not res.ok("якорь: ключ картотеки записан", dbkey.store(key, s1.dir)):
        return
    with s1 as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        res.check("учётка регистратуры заведена", boss.post_json(
            "/api/settings/users", {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"}).msg, "ok_user")
    if not res.ok("якорь: картотека зашифрована — штатный sqlite3 её не читает", not _plain_reads(s1.dir)):
        return
    _cipher(s1.dir, key, "DELETE FROM schema_meta WHERE key LIKE 'noutati%'")
    good = (s1.dir / dbkey.KEY_FILE).read_text(encoding="utf-8")
    (s1.dir / dbkey.KEY_FILE).write_text("dpapi:AAAA", encoding="utf-8")
    with Server(env=NO_KEY, dir_=s1.dir) as s:
        c = Client(s.url)
        r = c.get("/admin")
        res.ok("якорь: ключ не читается — режим восстановления", r.status == 303 and "/admin/recover" in r.location,
               f"код {r.status}, {r.location!r}")
        res.check("окно в режиме восстановления — 401, не ошибка", c.get("/api/noutati").status, 401)
        res.check("«увидел» в режиме восстановления — 401", c.post_json("/api/noutati/seen", {"version": CUR}).status, 401)
    (s1.dir / dbkey.KEY_FILE).write_text(good, encoding="utf-8")
    res.check("старт в режиме восстановления меток окна не пишет", _cipher(s1.dir, key, marks), [])
    with Server(env=NO_KEY, dir_=s1.dir) as s:
        seen = [_get(_login(s.url, pin)) for pin in ("1111", "4444")]
        res.check("следующий обычный старт решает как всегда: обновление — окно нынешней версии обоим",
                  [(d.get("show"), [g["version"] for g in d.get("unseen", [])]) for d in seen], [(True, [CUR])] * 2)
    res.check("метки — в зашифрованной картотеке: версия запуска записана",
              dict(_cipher(s1.dir, key, marks)).get(noutati_seen.META_RAN), CUR)


# ---------- выпуск без сети ----------


def _repo(tmp: pathlib.Path):
    """Пустой репозиторий git без чужих настроек: (папка, git, commit)."""
    repo = tmp / "repo"
    repo.mkdir()
    empty = tmp / "empty.gitconfig"
    empty.write_text("", encoding="utf-8")
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty),
           "GIT_AUTHOR_NAME": "dp", "GIT_AUTHOR_EMAIL": "dp@example.invalid",
           "GIT_COMMITTER_NAME": "dp", "GIT_COMMITTER_EMAIL": "dp@example.invalid"}

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(files: dict) -> str:
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "x")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    return repo, git, commit


class _GitHub:
    """Подставной GitHub для `release.py`: выпуск по id, ассеты, описание; запросы записываются."""

    def __init__(self, ver: str, body: str | None) -> None:
        self.ver, self.calls, self.zip = ver, [], f"DentPilot-Setup-{ver}.zip"
        self.rel = None if body is None else {"id": 7, "body": body, "prerelease": True, "draft": False,
                                              "assets": [], "upload_url": "https://uploads.example/x{?name}",
                                              "html_url": "https://github.com/x/releases/tag/v" + ver}

    def nodes(self) -> list:
        return [] if self.rel is None else [{"tagName": f"v{self.ver}", "isDraft": False, "isPrerelease": True,
                                             "isLatest": False, "databaseId": 7}]

    def call(self, url: str, method: str = "GET", body: bytes | None = None, ctype: str = "application/json"):
        payload = json.loads(body) if body is not None and ctype == "application/json" else None
        self.calls.append((method, url.split("/repos/", 1)[-1], payload))
        if url.endswith(f"/git/ref/tags/v{self.ver}"):
            return {}
        if url.endswith("/releases/latest"):
            return {"tag_name": f"v{self.ver}" if not self.rel["prerelease"] else "v0.0.0"}
        if url.startswith("https://uploads.example/"):
            self.rel["assets"] = [{"id": 1, "name": self.zip, "size": len(body), "state": "uploaded"}]
            return {"name": self.zip, "state": "uploaded"}
        if method == "POST" and url.endswith("/releases"):
            self.rel = {**payload, "id": 7, "assets": [], "upload_url": "https://uploads.example/x{?name}",
                        "html_url": "h"}
            return self.rel
        if url.endswith("/releases/7"):
            if method == "PATCH":
                self.rel.update(payload)
            return self.rel
        raise AssertionError(f"неожиданный запрос {method} {url}")


def suite_release(res: Result) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    with contextlib.redirect_stdout(io.StringIO()):
        mod = importlib.import_module("release")
    want = noutati.body(noutati.entry(CUR))
    saved = (mod.call, mod.nodes_by_tag, mod.setup_problems, mod.ci_state, mod.DIST, mod.subprocess, mod.ROOT,
             mod.tag_entries)
    with tempfile.TemporaryDirectory(prefix="dp_noutati_rel_") as t:
        _release(res, mod, want, saved, pathlib.Path(t))


def _release(res: Result, mod, want: str, saved: tuple, tmp: pathlib.Path) -> None:
    try:
        repo, git, commit = _repo(tmp)
        line = '[{"version": "1.0.0", "date": "2026-12-18", "main": "%s", "items": [{"icon": "check", ' \
               '"title": "T", "text": "t", "where": "/admin", "perm": null}]}]'
        commit({"bot/app/noutati.json": line % "La tag"})
        git("tag", "v1.0.0")
        (repo / "bot/app/noutati.json").write_text(line % "Dupa tag", encoding="utf-8")
        mod.ROOT = repo
        res.check("запись берётся у тега — из того, что собрано в exe, не из рабочего дерева",
                  [e["main"] for e in mod.tag_entries("1.0.0")], ["La tag"])
        res.check("тега нет — записей нет", mod.tag_entries("9.9.9"), [])
        mod.ROOT = saved[6]

        mod.tag_entries = lambda v: noutati.read()
        res.check("описание выпуска — из записи файла", mod.notes_for(CUR), want)
        res.check("записи нет — описания нет", mod.notes_for("0.0.1"), None)
        (tmp / mod.setup_zip(CUR)).write_bytes(b"zip")
        mod.DIST, mod.setup_problems, mod.ci_state = tmp, (lambda v: []), (lambda tag: ("green", []))

        def run(gh: _GitHub, fn, *args) -> tuple[int, str]:
            mod.call, mod.nodes_by_tag = gh.call, gh.nodes
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = fn(*args)
            return code, out.getvalue()

        gh = _GitHub(CUR, None)
        code, out = run(gh, mod.cmd_prerelease, CUR)
        made = [p for m, u, p in gh.calls if m == "POST" and u.endswith("/releases")]
        res.check("prerelease: новый выпуск — описание из записи", (code, [p["body"] for p in made]), (0, [want]))
        res.ok("…и итог называет описание", "описание: из noutati.json" in out, out[-400:])
        gh = _GitHub(CUR, "vechi")
        code, _out = run(gh, mod.cmd_prerelease, CUR)
        res.check("prerelease на повторе: описание поправлено из записи",
                  (code, [p["body"] for m, _u, p in gh.calls if m == "PATCH"]), (0, [want]))
        gh = _GitHub(CUR, want)
        code, _out = run(gh, mod.cmd_prerelease, CUR)
        res.check("описание уже то — PATCH не нужен", (code, [m for m, _u, _p in gh.calls if m == "PATCH"]), (0, []))
        gh = _GitHub("0.0.1", None)
        (tmp / mod.setup_zip("0.0.1")).write_bytes(b"zip")
        code, out = run(gh, mod.cmd_prerelease, "0.0.1")
        res.check("нет записи — prerelease не идёт и GitHub не трогает", (code, gh.calls), (1, []))
        res.ok("…и говорит, где писать", "noutati.json" in out and "шаг 2" in out, out)

        for why, body, expect, patched in (("совпадает", want, 0, 1), ("другое", "altceva", 1, 0),
                                           ("пустое", "", 1, 0)):
            gh = _GitHub(CUR, body)
            gh.rel["assets"] = [{"id": 1, "name": gh.zip, "size": 3, "state": "uploaded"}]
            code, out = run(gh, mod.cmd_publish, CUR)
            res.check(f"publish: описание {why} — код {expect}, снятие метки {patched}",
                      (code, len([m for m, _u, _p in gh.calls if m == "PATCH"])), (expect, patched))

        mod.subprocess = types.SimpleNamespace(run=lambda *a, **k: types.SimpleNamespace(returncode=0))
        for why, body, expect in (("совпадает", want, 0), ("пустое", "", 1), ("другое", "altceva", 1),
                                  ("с переводами строк Windows", want.replace("\n", "\r\n"), 0)):
            code, out = run(_GitHub(CUR, body), mod.cmd_check, CUR)
            res.check(f"check: описание {why} — код {expect}", code, expect)
        code, out = run(_GitHub(CUR, None), mod.cmd_check, CUR)
        res.check("check: выпуска нет — код 1", code, 1)
    finally:
        (mod.call, mod.nodes_by_tag, mod.setup_problems, mod.ci_state, mod.DIST, mod.subprocess, mod.ROOT,
         mod.tag_entries) = saved


def suite_dev_check(res: Result) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    res.check("запись нынешней версии есть — [ок]", dev.notes_entry(CUR)[0], True)
    ok, line = dev.notes_entry("0.0.1")
    res.ok("записи нет — [!!] и названо, где писать", not ok and "noutati.json" in line and "шаг 2" in line, line)

    with tempfile.TemporaryDirectory() as tmp:
        repo, _git, commit = _repo(pathlib.Path(tmp))
        base = commit({"bot/app/version.py": 'APP_VERSION = "1.0.0"\n', "bot/app/m.py": "x = 1\n",
                       "bot/app/noutati.json": "[]\n"})
        paper = commit({"bot/app/version.py": 'APP_VERSION = "1.0.1"\n',
                        "bot/app/noutati.json": '[\n  {"version": "1.0.1"}\n]\n'})
        code = commit({"bot/app/m.py": "x = 2\n"})
        real = dev.ROOT
        dev.ROOT = repo
        try:
            stat, _t, bumped, _p = dev.shipped_change(base, paper)
            res.ok("подъём версии и запись «Ce e nou» — выпускать нечего",
                   len(stat) == 2 and bumped == {"bot/app/version.py", dev.NOTES_JSON}, (stat, bumped))
            stat, _t, bumped, _p = dev.shipped_change(paper, code)
            res.ok("правка кода — есть что выпускать", len(stat) == 1 and not bumped, (stat, bumped))
            res.check("отметка всего набора переживает подъём версии с записью, но не правку кода",
                      (dev.bump_only(base, paper), dev.bump_only(paper, code)), (True, False))
        finally:
            dev.ROOT = real
