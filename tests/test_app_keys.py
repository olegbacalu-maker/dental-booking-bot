"""Ключи копии для телефонов сотрудников: кому какой ключ, файл, номера, поколения, откат файла, перевод приёма, провод."""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile

import test_app_key as tk
import test_cereri as tc
import test_plink as tp
import test_sms as ts
from harness import BOT, PYTHON, Result, _rmtree_settled

MEA, KEYS = tk.MEA, tk.KEYS
PHONE, PK = tk.PHONE, KEYS["phone"]["pk"]
DIRECTOR, RECEPTIE = {"id": "u1", "role": "director"}, {"id": "u2", "role": "receptie"}
KID = KEYS["clinic"]["kid"]
SOURCE = BOT / "app" / "core" / "app_keys.py"


class Stand(tc.AppStand):
    """Двойник сервера, который знает копию: `gen` едет в заборе."""

    def __init__(self):
        super().__init__()
        self.gen: int | None = 0

    def op_take(self, b: dict, dev: str):
        st, body = super().op_take(b, dev)
        if st != 200 or self.gen is None:
            return st, body
        return st, {**body, "copie": {**MEA["wire"]["take_copie"], "gen": self.gen}}


class World(tc.World):
    def __init__(self, d: pathlib.Path):
        super().__init__(d)
        self.stand.close()
        self.stand = Stand()
        tp._license(d, {"url": self.stand.url, "token": ts.TOKEN}, {})
        self.ms = 0

    async def up(self) -> None:
        from app import engine as eng
        from app.core import app_keys
        self.k, self.eng = app_keys, eng
        self.file = self.d / app_keys.NAME
        self.fresh()
        await super().up()
        self.loop._run["copy"] = ""
        self.docs = list(eng.DOCTORS)

    def fresh(self) -> None:
        """Память модуля как у только что запущенной программы."""
        self.k._st, self.k._root, self.k._kid, self.k._last, self.k._gen_srv = None, b"", "", 0, None
        self.k._nou = ""
        self.k._keys.clear()

    def clock(self, ms: int) -> None:
        self.ms = ms
        self.k._ms = lambda: self.ms

    def disk(self) -> dict:
        return json.loads(self.file.read_text(encoding="utf-8"))

    def born(self) -> None:
        """Ключ клиники и копия под ним, забор уже был."""
        self.key = self.ak.create()
        self.k.creeaza(self.key.kid)
        self.k.gen_server(0)

    def refused(self, fn) -> str:
        try:
            fn()
        except (self.ak.KeyProblem, self.ak.SealError) as e:
            return str(e)
        except OSError:
            return "OSError"
        return "принято"

    def open(self, sealed: dict, seen: int = 0) -> dict:
        """Связка глазами телефона: `inel.js` и `seal.js` в node."""
        ask = {"kind": "chei", "me": "phone", "from": self.key.pk, "clinic": self.clinic, "phone": sealed["tel"],
               "ref": sealed["seq"], "seen": seen, **{f: sealed[f] for f in ("s", "enc", "ct")}}
        return tk._node([["open", ask]])[0]

    def read(self, chei: list[dict], name: str, vid: str, predmet: str, card: dict) -> dict:
        """Карточка глазами телефона с ключом `name` из связки."""
        key = next(c for c in chei if c["n"] == name)
        return tk._node([["card", {"key": key, "clinic": self.clinic, "vid": vid, "predmet": predmet, "card": card}]])[0]


# ---------- сцены ----------


async def _s_rights(w: World) -> None:
    """Кому какой ключ: врач — свой журнал и картотека, регистратура — без кассы, директор — всё."""
    await w.up()
    all_days = [f"zi:{d}" for d in w.docs]
    medic = {"id": "u3", "role": "medic", "doctor_id": w.docs[0]}
    w.ok("врачей в профиле больше одного", len(w.docs) > 1)
    w.check("врач", w.k.drepturi(medic), ["fise", f"zi:{w.docs[0]}"])
    w.check("врач без карточки или с чужой — журнала нет",
            [w.k.drepturi({**medic, "doctor_id": d}) for d in ("", "nimeni", None)], [["fise"]] * 3)
    w.check("регистратура: всё, кроме кассы", w.k.drepturi(RECEPTIE), ["fise", *all_days, "cont", "cereri"])
    w.check("директор: всё", w.k.drepturi(DIRECTOR), ["fise", *all_days, "cont", "bani", "cereri"])
    w.check("никто и незнакомая роль — ничего", [w.k.drepturi(u) for u in (None, {}, {"role": "admin"}, {"id": "u9"})], [[]] * 4)
    w.check("имена ключей клиники — ровно у директора", sorted(w.k.nume_chei()), sorted(w.k.drepturi(DIRECTOR)))


async def _s_file(w: World) -> None:
    """Файл ключей: рождение, защита Windows, занят, испорчен, не прочтён, признак «включена»."""
    from app import dpapi
    await w.up()
    w.check("файла нет: копия выключена, ключей нет",
            (w.k.pornita(), w.refused(lambda: w.k.metka("fise")), w.k.nedus(), w.k.sterse(), w.k.cere_again(0), w.file.exists()),
            (False, "absent", [], [], False, False))
    w.k.potriveste(KID)
    w.ok("ключ клиники сам копию не заводит", not w.file.exists())
    w.born()
    first, text = w.disk(), w.file.read_text(encoding="utf-8")
    root = w.ak.b64(w.k._root)
    w.check("в файле — номер ключа клиники, корень под DPAPI, копия выключена",
            (first["kid"], first["r"][:6], first["on"], first["nedus"]), (w.key.kid, "dpapi:", False, []))
    w.ok("корня открытым текстом нет ни в файле, ни в логе", root not in text and not any(root in x for x in w.log.said))
    w.ok("поколения и отключённые лежат здесь", {"g", "g0", "gen", "n", "oprit", "nedus"} <= set(first))
    src = SOURCE.read_text(encoding="utf-8")
    w.ok("модуль ключей базы не знает", "import db" not in src and "db." not in src.replace("dpapi", ""))
    w.k.creeaza(w.key.kid)
    w.check("второй вызов ничего не меняет", w.file.read_text(encoding="utf-8"), text)
    w.k.pune_pornita(True)
    label, tag = w.k.id_of("fise", "clinica", ""), w.k.metka("fise")
    w.fresh()
    w.check("после перезапуска: включена, номера и метки те же", (w.k.pornita(), w.k.id_of("fise", "clinica", ""), w.k.metka("fise")),
            (True, label, tag))
    w.check("временного файла не осталось", [p.name for p in w.d.glob("*.tmp")], [])

    w.fresh()
    was = pathlib.Path.read_text
    pathlib.Path.read_text = lambda p, *a, **kw: (_ for _ in ()).throw(PermissionError()) if p == w.file else was(p, *a, **kw)
    try:
        w.check("файл занят — ошибка наружу, а не «ключа нет»: новый корень не рождается",
                (w.refused(w.k.pornita), w.refused(lambda: w.k.creeaza(w.key.kid)), w.refused(lambda: w.k.potriveste(w.key.kid))),
                ("OSError",) * 3)
    finally:
        pathlib.Path.read_text = was
    w.check("файл цел", w.k.id_of("fise", "clinica", ""), label)

    w.k.gen_server(0)
    w.k.revoke("o_unu", "", ["fise"])
    held = w.disk()
    for what, broken in (("поле кривое", {**held, "g": {"fise": "x"}}), ("список отключённых пропал", {**held, "oprit": {}}),
                         ("пометка без номера", {**held, "nedus": [{"om": "x"}]}), ("не объект", [1])):
        w.file.write_text(json.dumps(broken), encoding="utf-8")
        w.fresh()
        w.check(f"{what} — damaged", w.refused(lambda: w.k.metka("fise")), "damaged")
    w.file.write_text(json.dumps({**held, "r": root}), encoding="utf-8")
    w.fresh()
    w.check("корень открытым текстом не принимается", w.refused(lambda: w.k.metka("fise")), "damaged")

    w.file.write_text(json.dumps(held), encoding="utf-8")
    w.fresh()
    unprotect, dpapi.unprotect = dpapi.unprotect, lambda s: None
    try:
        w.check("DPAPI не расшифровал — unreadable, копия не включена", (w.refused(lambda: w.k.metka("fise")), w.k.pornita()), ("unreadable", False))
    finally:
        dpapi.unprotect = unprotect
    w.file.write_text(json.dumps({**held, "r": "dpapi:AAAA"}), encoding="utf-8")
    w.fresh()
    w.k.potriveste(w.key.kid)
    now = w.disk()
    w.check("корень не прочёлся: новый, а отключённые, признак и счётчик целы",
            (now["r"] != held["r"], now["oprit"], now["on"], now["n"] >= held["n"], now["gen"] > held["gen"], now["g0"] > held["g"]["fise"]),
            (True, held["oprit"], True, True, True, True))
    w.check("новый корень назван недоведённой сменой", w.k.nedus()[-1].get("tot"), True)
    w.file.write_text("{", encoding="utf-8")
    w.fresh()
    w.check("файл не разобрать: слово для лога, новый корень и пометка о полной смене",
            (w.k.potriveste(w.key.kid), w.k.potriveste(w.key.kid), w.k.nedus()), ("damaged", "", [{"i": 1, "tot": True}]))

    protect, dpapi.protect = dpapi.protect, lambda s: None
    try:
        w.file.unlink()
        w.fresh()
        w.check("без DPAPI корень не рождается", (w.refused(lambda: w.k.creeaza(w.key.kid)), w.file.exists()), ("dpapi", False))
    finally:
        dpapi.protect = protect


async def _s_number(w: World) -> None:
    """Номер `n`: растёт при часах назад, при файле из образа и при обрыве записи."""
    await w.up()
    w.clock(1_800_000_000_000)
    w.born()
    first = [w.k.urm_n() for _ in range(3)]
    w.check("первый — от часов, дальше по одному", first, [1_800_000_000_000, 1_800_000_000_001, 1_800_000_000_002])
    w.ok("на диске потолок уже выше выданного", w.disk()["n"] > first[-1])
    image = w.file.read_bytes()
    w.clock(1_700_000_000_000)
    w.check("часы назад — номер всё равно больше", w.k.urm_n(), first[-1] + 1)
    w.fresh()
    back = w.k.urm_n()
    w.ok("часы назад и перезапуск — больше всех выданных", back > first[-1] + 1, repr(back))
    w.clock(1_800_000_500_000)
    many = [w.k.urm_n() for _ in range(2500)]
    w.ok("порции: подряд без повторов", many == sorted(set(many)) and w.disk()["n"] >= many[-1])
    w.clock(1_800_000_900_000)
    w.file.write_bytes(image)
    w.fresh()
    w.ok("файл ключей вернули из образа — номер всё равно больше", w.k.urm_n() > many[-1])

    card = w.k.seal_card("fise", "clinica", "", {"nume": "a"})
    w.clock(1_600_000_000_000)
    later = w.k.seal_card("fise", "clinica", "", {"nume": "b"})
    chei = w.open(w.k.seal_chei("o_unu", PHONE, PK, ["fise"]))["got"]["chei"]
    heads = [w.read(chei, "fise", "clinica", "", c)["got"]["h"] for c in (card, later)]
    w.check("часы назад: у более поздней карточки `at` меньше, а `n` больше", (heads[1]["at"] < heads[0]["at"], heads[1]["n"] > heads[0]["n"]),
            (True, True))

    save, before = w.ak.save, w.k._last
    w.clock(1_900_000_000_000)
    w.ak.save = lambda p, d: (_ for _ in ()).throw(OSError("диск полон"))
    try:
        w.check("потолок не записался — номер не выдан", (w.refused(w.k.urm_n), w.k._last), ("OSError", before))
    finally:
        w.ak.save = save
    w.check("диск вернулся — номер от часов", w.k.urm_n(), 1_900_000_000_000)
    w.clock(2 ** 53)
    w.check("номер, неточный для телефона, не выдаётся", w.refused(w.k.urm_n), "n")


async def _s_cards(w: World) -> None:
    """Телефон открывает только своё: связка врача, чужой день, долг, касса."""
    await w.up()
    w.born()
    ana, ion = w.docs[:2]
    kinds = {f"zi:{ana}": ("zi", "2027-01-15"), f"zi:{ion}": ("zi", "2027-01-15"), "cont": ("cont", "204"), "bani": ("bani", "2027-01-15"),
             "fise": ("fisa", "204"), "cereri": ("cereri", "")}
    cards = {n: w.k.seal_card(n, vid, p, {"x": n}) for n, (vid, p) in kinds.items()}
    w.check("поля карточки — как на проводе", sorted(cards["fise"]), sorted(MEA["carduri"][0]["card"]))
    w.ok("один и тот же день двух врачей — разные номера", cards[f"zi:{ana}"]["id"] != cards[f"zi:{ion}"]["id"])
    w.check("номер и метка — те же, что по отдельности",
            [(c["id"], c["t"], c["fp"]) for c in cards.values()],
            [(w.k.id_of(n, *kinds[n]), w.k.metka(n), w.k.fp_of(kinds[n][0], {"x": n})) for n in cards])
    medic = w.k.drepturi({"id": "u3", "role": "medic", "doctor_id": ana})
    sealed = w.k.seal_chei("o_ana", PHONE, PK, medic)
    got = w.open(sealed)["got"]
    w.check("связка врача: имена, человек, версия", ([c["n"] for c in got["chei"]], got["om"], got["v"]), (["fise", f"zi:{ana}"], "o_ana", 1))
    w.check("своё открыл", [w.read(got["chei"], n, *kinds[n], cards[n])["got"]["x"] for n in medic], medic)
    foreign = {n: [w.read(got["chei"], mine, *kinds[n], card).get("code")
                   for mine in medic for card in (cards[n], {**cards[n], "t": w.k.metka(mine)})]
               for n in kinds if n not in medic}
    w.check("чужой день, долг, кассу и заявки — ничем, и с переписанной меткой",
            foreign, {n: ["cheie", "id"] * 2 for n in kinds if n not in medic})
    boss = w.open(w.k.seal_chei("o_dir", PHONE, PK, w.k.drepturi(DIRECTOR)))["got"]["chei"]
    w.check("директор открыл всё", [w.read(boss, n, *kinds[n], cards[n])["got"]["x"] for n in kinds], list(kinds))
    w.check("связка с прежним номером не берётся", w.open(sealed, seen=sealed["seq"]).get("code"), "seq")
    w.check("связка с именем, которого в клинике нет, не запечатывается", w.refused(lambda: w.k.seal_chei("o", PHONE, PK, ["zi:nimeni"])), "nume")


async def _s_revoke(w: World) -> None:
    """Отключение: файл первым, новые ключи, обрыв на каждом шаге, база из старой копии."""
    await w.up()
    w.born()
    day = f"zi:{w.docs[0]}"
    old = {n: (w.k.metka(n), w.k.id_of(n, "puls", "")) for n in w.k.nume_chei()}
    keys_old = w.open(w.k.seal_chei("o_ana", PHONE, PK, ["fise", day]))["got"]["chei"]
    gen, text = w.k.gen(), w.file.read_text(encoding="utf-8")

    save = w.ak.save
    w.ak.save = lambda p, d: (_ for _ in ()).throw(OSError("диск полон"))
    try:
        w.check("файл не записался: ни отключения, ни новых ключей",
                (w.refused(lambda: w.k.revoke("o_ana", PHONE, ["fise", day])), w.k.oprit("", PHONE), w.k.gen(), w.k.metka("fise")),
                ("OSError", False, gen, old["fise"][0]))
    finally:
        w.ak.save = save
    w.check("на диске — прежнее", w.file.read_text(encoding="utf-8"), text)

    new = w.k.revoke("o_ana", PHONE, ["fise", day])
    d = w.disk()
    w.check("одной записью: отключённый, поколения, `gen`, пометка",
            (d["oprit"], sorted(d["g"]), d["gen"], d["nedus"]),
            ({"tel": [PHONE], "om": []}, sorted(["fise", day]), new, [{"i": 1, "om": "o_ana", "tel": PHONE, "chei": sorted(["fise", day])}]))
    w.ok("`gen` вырос", new > gen, f"{new} и {gen}")
    w.check("новые метки и номера — только у ключей этого человека",
            sorted(n for n in old if (w.k.metka(n), w.k.id_of(n, "puls", "")) != old[n] and w.k.metka(n) != old[n][0]), sorted(["fise", day]))
    card = w.k.seal_card("fise", "fisa", "204", {"x": 1})
    w.check("прежним ключом новую карточку не открыть", w.read(keys_old, "fise", "fisa", "204", card).get("code"), "cheie")
    w.check("отключённому телефону связка не запечатывается", w.refused(lambda: w.k.seal_chei("o_ana", PHONE, PK, ["fise"])), "oprit")
    w.ok("другой телефон того же человека живёт", w.k.seal_chei("o_ana", "t_altul", PK, ["fise"])["tel"] == "t_altul")

    w.fresh()
    w.check("программа упала после файла: на старте смена названа", w.k.nedus(), d["nedus"])
    w.k.gen_server(new)
    w.check("поколения переживают перезапуск, базу никто не спрашивал", (w.k.gen(), w.refused(lambda: w.k.seal_chei("o_ana", PHONE, PK, ["fise"]))),
            (new, "oprit"))
    w.k.revoke("o_ion", "", [day])
    w.check("человек отключён целиком: ни одному телефону", w.refused(lambda: w.k.seal_chei("o_ion", "t_nou", PK, ["fise"])), "oprit")
    w.k.revoke("", "", [day])
    w.check("прав стало меньше: ключ новый, отключённых не прибавилось", (w.disk()["oprit"], len(w.k.nedus())), ({"tel": [PHONE], "om": ["o_ion"]}, 3))
    w.k.dus(1)
    w.k.dus(1)
    w.check("доведённая снята, остальные ждут", [x["i"] for x in w.k.nedus()], [2, 3])
    w.k.dus(3)
    w.k.revoke("o_x", "", [])
    w.check("номера пометок не путаются", [x["i"] for x in w.k.nedus()], [2, 3])


async def _s_gen(w: World) -> None:
    """Поколение и сервер: до забора, откат файла, часы позади, потерянный файл, выдуманное число."""
    await w.up()
    w.clock(1_800_000_000_000)
    w.key = w.ak.create()
    w.k.creeaza(w.key.kid)
    w.k.pune_pornita(True)
    image, tag, gen = w.file.read_bytes(), w.k.metka("fise"), w.k.gen()
    w.check("первое поколение — от часов", (w.disk()["g0"], gen), (1_800_000_000, 1_800_000_000))
    w.check("до первого забора смена только записана",
            (w.k.revoke("o_ana", PHONE, ["fise"]), w.k.gen(), w.k.metka("fise"), w.k.oprit("o_ana", PHONE), w.k.nedus()[0].get("scris")),
            (0, gen, tag, True, True))
    w.fresh()
    w.check("пережила перезапуск", (w.k.gen(), w.k.oprit("", PHONE), len(w.k.nedus())), (gen, True, 1))
    w.check("забор пришёл — смена доведена до новых ключей", (w.k.gen_server(gen), w.k.gen() > gen, w.k.metka("fise") != tag, w.k.nedus()),
            ("", True, True, [{"i": 1, "om": "o_ana", "tel": PHONE, "chei": ["fise"]}]))
    now, text = w.k.gen(), w.file.read_text(encoding="utf-8")
    w.k.gen_server(now)
    w.check("второй забор файл не трогает", w.file.read_text(encoding="utf-8"), text)

    w.clock(1_800_000_900_000)
    w.file.write_bytes(image)
    w.fresh()
    w.check("файл откатили — сервер это выдал", (w.k.gen_server(now), w.k.intors()), ("stale_g", True))
    seals = (lambda: w.k.seal_card("fise", "clinica", "", {}), lambda: w.k.seal_chei("o", "t_nou", PK, ["fise"]))
    w.check("ключами откаченного файла не запечатывают", ([w.refused(f) for f in seals], w.k.nedus()), (["stale_g"] * 2, []))
    w.check("частичная смена отказана, номер отключённого записан",
            (w.k.revoke("o_ion", "t_ion", ["cont"]), w.k.gen(), w.k.metka("fise"), w.k.oprit("", "t_ion")), (0, gen, tag, True))
    w.check("следующий забор — то же слово", w.k.gen_server(now), "stale_g")
    tags = {n: w.k.metka(n) for n in w.k.nume_chei()}
    new = w.k.cheile_noi()
    w.check("«Schimbă cheile»: `gen` больше серверного, ключи все другие, отключённый остался",
            (new > now, w.k.gen_server(now), w.k.intors(), [n for n, t in tags.items() if w.k.metka(n) == t], w.k.oprit("", "t_ion"), w.k.pornita()),
            (True, "", False, [], True, True))
    w.check("записанное до смены — без отметки «ждёт», и сама смена названа", [(x.get("scris"), x.get("tot")) for x in w.k.nedus()], [(None, None), (None, True)])

    w.clock(1_500_000_000_000)
    w.k.gen_server(1_800_002_000)
    w.check("часы позади — `gen` и поколения больше серверного", (w.k.cheile_noi(), w.disk()["g0"]), (1_800_002_001,) * 2)
    w.clock(1_800_003_000_000)
    was = w.disk()
    w.file.unlink()
    w.fresh()
    w.k.creeaza(w.key.kid)
    w.ok("файл пропал, ключ клиники жив — поколение больше прежнего", w.disk()["g0"] > was["g0"] and w.disk()["gen"] > was["gen"])

    w.k.gen_server(w.k.gen())
    before = w.k.gen()
    w.check("выдуманное число не слушают", [w.k.gen_server(n) for n in (2 ** 53 - 1, 4_000_000_001, -1, True, None, "5")], ["gen_fals"] * 6)
    w.ok("и `gen` из-за него не прыгает", before < w.k.revoke("o_z", "", ["fise"]) <= 1_800_003_100)
    w.fresh()
    w.check("одно выдуманное после запуска — всё равно что забора не было", (w.k.gen_server(2 ** 53 - 1), w.k.revoke("o_y", "", ["fise"])), ("gen_fals", 0))
    w.check("сервер не даёт сменить ключи уволенного — ими и не запечатывают", [w.refused(f) for f in seals], ["stale_g"] * 2)
    w.k.cheile_noi()
    w.check("«Schimbă cheile» работает и при таком сервере", [w.refused(f) for f in seals], ["принято"] * 2)
    far = 4_000_000_000
    w.check("сервер соврал ровно предел — смена уходит за него, и свой ответ остаётся своим",
            (w.k.gen_server(far), w.k.cheile_noi(), w.k.gen_server(far + 1), w.k.gen_server(far + 2), w.k.revoke("o_w", "", ["fise"])),
            ("stale_g", far + 1, "", "gen_fals", far + 2))


async def _s_clocks(w: World) -> None:
    """Часы на год назад при потерянном файле и на год вперёд с поправкой: `gen`, поколения и номера не падают."""
    await w.up()
    now, year = 1_800_000_000, 31_536_000
    w.key = w.ak.create()

    def back(server: int | None) -> None:
        w.file.unlink(missing_ok=True)
        w.fresh()
        w.clock((now - year) * 1000)
        if server is not None:
            w.check("файла нет — сравнивать нечего", w.k.gen_server(server), "")
        w.k.creeaza(w.key.kid)
    back(now)
    w.check("часы на год назад, файл потерян, сервер помнит больше — новое выше серверного", (w.k.gen(), w.disk()["g0"]), (now + 1,) * 2)
    w.check("и следующий забор его принимает", (w.k.gen_server(now), w.k.intors()), ("", False))
    back(None)
    w.check("файл родился раньше забора — забор это выдал", (w.k.gen(), w.k.gen_server(now)), (now - year, "stale_g"))
    w.check("«Schimbă cheile» лечит", (w.k.cheile_noi(), w.disk()["g0"], w.k.gen_server(now)), (now + 1, now + 1, ""))

    w.clock((now + year) * 1000)
    ahead, n = w.k.cheile_noi(), w.k.urm_n()
    w.check("часы на год вперёд — счёт ушёл с ними", (ahead, w.k.gen_server(ahead)), (now + year, ""))
    w.clock((now + 100) * 1000)
    w.check("часы поправили — смена продолжает счёт", (w.k.revoke("o_ana", "", ["fise"]), w.disk()["g"]["fise"], w.k.urm_n()),
            (ahead + 1, ahead + 1, n + 1))
    w.fresh()
    w.check("и после перезапуска не падает", (w.k.gen_server(ahead + 1), w.k.gen(), w.k.urm_n() > n + 1), ("", ahead + 1, True))
    w.clock(4_070_908_800_000)
    w.check("часы в 2099 году — `gen` остаётся таким, какому поверят в следующем заборе",
            (w.k.revoke("o_ion", "", ["fise"]), w.k.gen_server(w.k.gen()), w.k.revoke("o_dan", "", ["fise"])), (ahead + 2, "", ahead + 3))


async def _s_move(w: World) -> None:
    """Перевод приёма А → Б → А — третий ключ клиники и новый корень; цикл сравнивает поколение до крючков."""
    await w.ready()
    a = w.stand.key["kid"]
    w.k.creeaza(a)
    w.k.pune_pornita(True)
    root, tag = w.disk()["r"], w.k.metka("fise")
    w.k.revoke("o_ana", PHONE, ["fise"])
    w.stand.key = {**w.stand.key, "kid": "k_bbbbbbbbbbbb", "dev": "alt-pc"}
    w.check("ключ увели", await w.loop.tick(), "key_elsewhere")
    w.check("вернули на прежний компьютер", await w.loop.take_over("Dir"), "app_here")
    third = w.stand.key["kid"]
    w.check("ключ клиники третий, корень новый, копия включена, отключённый не ожил",
            (len({a, "k_bbbbbbbbbbbb", third}), w.disk()["kid"], w.disk()["r"] != root, w.k.metka("fise") != tag, w.k.pornita(), w.k.oprit("", PHONE)),
            (3, third, True, True, True, True))
    root = w.disk()["r"]
    w.check("приём уже здесь — повтор ни ключа, ни корня не меняет", (await w.loop.take_over("Dir"), w.stand.key["kid"], w.disk()["r"]),
            ("app_here", third, root))

    before = w.disk()
    w.ak.create(anew=True)
    await w.down()
    await w.up()
    w.check("программа упала между парой клиники и корнем копии", w.disk()["kid"], before["kid"])
    w.stand.key = {}
    await w.loop.tick()
    w.check("первый же проход досменил корень", (w.disk()["kid"], w.disk()["r"] != before["r"]), (w.stand.key["kid"], True))

    save = w.ak.save

    def busy(p, d) -> None:
        if p.name == w.k.NAME:
            raise PermissionError
        save(p, d)
    w.fresh()
    w.k.revoke("o_dan", "", ["cont"])
    w.stand.key = {**w.stand.key, "kid": "k_bbbbbbbbbbbb", "dev": "alt-pc"}
    w.ak.save, before = busy, w.disk()
    try:
        moved = await w.loop.take_over("Dir")
    except OSError:
        moved = "OSError"
    finally:
        w.ak.save = save
    w.check("файл копии занят — приём всё равно переведён", (moved, w.disk() == before), ("app_here", True))
    await w.loop.tick()
    w.check("освободился — первый же проход сменил корень, записанное отключение доведено",
            (w.disk()["kid"], w.disk()["r"] != before["r"], [x for x in w.k.nedus() if "scris" in x]), (w.stand.key["kid"], True, []))

    calls: list = []
    w.loop.attach("proba", w.loop.Hook(seen=_seen(w, calls)))
    w.stand.gen = w.k.gen()
    await w.loop.tick()
    w.ok("крючок с отключением идёт после сравнения: ключи сменились сразу", calls and calls[0] > w.stand.gen, repr(calls))
    w.stand.gen = w.k.gen() + 50
    for _ in range(3):
        await w.loop.tick()
    w.check("файл откатили: в крючке смены нет, в логе одна строка", (calls[1:], sum("stale_g" in x for x in w.log.said)), ([0] * 3, 1))
    w.stand.gen = 2 ** 53 - 1
    for _ in range(2):
        await w.loop.tick()
    w.check("выдуманное число — слово в логе, один раз", sum("gen_fals" in x for x in w.log.said), 1)
    w.stand.gen = 2 ** 80
    w.check("и число больше точного для телефона — то же, проход цел", (await w.loop.tick(), w.k.intors()), ("ok", True))


async def _s_ahead(w: World) -> None:
    """А → Б → А, а часы Б спешат: корень, рождённый вместе с парой, поднимается над `gen` Б, откаченный файл — нет."""
    await w.ready()
    w.k.creeaza(w.stand.key["kid"])
    w.k.pune_pornita(True)
    w.stand.gen = w.k.gen()
    await w.loop.tick()
    w.k.revoke("o_ana", PHONE, ["fise"])
    seal, tot = lambda: w.k.seal_card("fise", "clinica", "", {}), lambda: [x.get("tot") for x in w.k.nedus()]

    async def moved() -> tuple[dict, int]:
        """Приём ушёл на Б и вернулся; Б назвал `gen` на час вперёд."""
        w.stand.key = {**w.stand.key, "kid": "k_bbbbbbbbbbbb", "dev": "alt-pc"}
        await w.loop.take_over("Dir")
        w.stand.gen = w.k.gen() + 3600
        return w.disk(), w.stand.gen

    born, far = await moved()
    image = w.file.read_bytes()
    w.check("якорь: корень уже под новой парой, `gen` ниже серверного", (born["kid"], born["gen"] < far), (w.stand.key["kid"], True))
    await w.loop.tick()
    now = w.disk()
    w.check("первый забор: корень рождён ещё раз, выше Б", (now["r"] != born["r"], now["kid"], now["gen"] > far, now["g0"] > far, w.k.intors()),
            (True, born["kid"], True, True, False))
    w.check("копия включена, отключённый и пометка «все» те же, второй нет", (now["on"], now["oprit"], tot()),
            (True, born["oprit"], [None, True]))
    w.stand.gen = now["gen"]
    await w.loop.tick()
    w.check("второй забор корня не меняет", w.disk()["r"], now["r"])
    w.stand.gen = now["gen"] + 3600
    await w.loop.tick()
    w.check("и названное позже больше своего — уже откат", (w.disk()["r"], w.refused(seal)), (now["r"], "stale_g"))
    w.k.cheile_noi()

    w.file.write_bytes(image)
    w.fresh()
    await w.loop.tick()
    w.check("файл из образа с той же парой после запуска — `stale_g`", (w.disk()["r"], w.refused(seal)), (born["r"], "stale_g"))
    w.k.cheile_noi()

    for what, act in (("карточка", seal), ("связка", lambda: w.k.seal_chei("o", "t_nou", PK, ["fise"]))):
        born, _ = await moved()
        act()
        await w.loop.tick()
        w.check(f"под корнем уже запечатана {what} — сам он не меняется", (w.disk()["r"], w.refused(seal)), (born["r"], "stale_g"))
        w.k.cheile_noi()

    born, far = await moved()
    w.stand.gen = 2 ** 53 - 1
    await w.loop.tick()
    w.check("выдуманное число корня не меняет", (w.disk()["r"], w.k.intors()), (born["r"], False))
    w.stand.gen = far
    w.k.revoke("", "", ["cont"])
    for x in w.k.nedus():
        if x.get("tot"):
            w.k.dus(x["i"])
    await w.loop.tick()
    w.check("пометку «все» успели снять — второе рождение ставит её снова", (w.disk()["r"] != born["r"], tot().count(True), w.refused(seal)),
            (True, 1, "принято"))

    w.stand.key = {**w.stand.key, "kid": "k_bbbbbbbbbbbb", "dev": "alt-pc"}
    w.file.unlink()
    w.fresh()
    await w.loop.take_over("Dir")
    w.k.creeaza(w.stand.key["kid"])
    w.stand.gen = far = w.k.gen() + 3600
    await w.loop.tick()
    w.check("новый компьютер завёл копию до первого забора — тоже поднимается", (w.k.gen() > far, w.k.intors()), (True, False))


def _seen(w: World, calls: list):
    async def seen(_body: dict) -> None:
        calls.append(w.k.revoke("", "", ["cont"]))
    return seen


async def _s_orders(w: World) -> None:
    """Стёртые поручения и возврат базы из копии: память — в файле ключей."""
    await w.up()
    w.clock(1_800_000_000_000)
    w.born()
    w.k.adauga_sterse(["A" * 22, "B" * 22])
    w.clock(1_800_000_000_000 + 20 * 86_400_000)
    w.k.adauga_sterse(["C" * 22])
    w.fresh()
    w.check("номера стёртых — в файле", w.k.sterse(), ["A" * 22, "B" * 22, "C" * 22])
    w.clock(1_800_000_000_000 + 31 * 86_400_000)
    w.k.adauga_sterse([])
    w.check("через 30 дней уходят", w.k.sterse(), ["C" * 22])
    w.k.porunca_pusa(7)
    w.k.porunca_pusa(5)
    w.check("база не отставала", (w.k.cere_again(7), w.k.cere_again(9)), (False, False))
    w.check("в базе номер меньше — её вернули, нужен `again`", w.k.cere_again(3), True)
    w.fresh()
    w.check("и после перезапуска, даже если строк прибавилось", w.k.cere_again(12), True)
    w.k.again_gata(12)
    w.check("прошёл — больше не просим", (w.k.cere_again(12), w.k.cere_again(11)), (False, True))


SCENES = {"rights": _s_rights, "file": _s_file, "number": _s_number, "cards": _s_cards, "revoke": _s_revoke, "gen": _s_gen,
          "clocks": _s_clocks, "move": _s_move, "ahead": _s_ahead, "orders": _s_orders}


def _worker(name: str, d: str) -> None:
    base = pathlib.Path(d)
    ts._clinic_weekdays(base)
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
    sys.path.insert(0, str(BOT))
    w = World(base)
    w.ok = lambda label, good, detail="": w.out.append([label, bool(good), str(detail)])

    async def go() -> None:
        try:
            await SCENES[name](w)
        finally:
            await w.down()
    try:
        asyncio.run(go())
    finally:
        w.stand.close()
        print("RESULT " + json.dumps(w.out, ensure_ascii=False))
        sys.stdout.flush()


def _scene(name: str):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_app_keys_"))
        try:
            p = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", name, str(d)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=180, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "RESULT []")
            out = json.loads(line[7:])
            for label, ok, detail in out:
                res.ok(label, ok, detail)
            res.ok(f"сцена дошла до конца ({len(out)})", p.returncode == 0 and bool(out), p.stderr[-2500:])
        finally:
            _rmtree_settled(d)
    suite.__doc__ = SCENES[name].__doc__
    return suite


# ---------- провод ----------


def suite_wire(res: Result) -> None:
    """Запросы копии, людей и поручений: тела — по образцам, кривой ответ сервера разобран без исключения."""
    wire, W = tc.wire, MEA["wire"]
    stand = tc.AppStand()
    sent: list = []

    def says(op: str, status: int, reply) -> None:
        setattr(stand, "op_" + op, lambda b, _dev: (sent.append(b), (status, reply))[1])

    try:
        base = wire.base_of(stand.url)
        put, lst, st, ppl, ag, ster = (W[k][0] for k in ("put", "list", "stare", "people", "again", "sterge"))
        ids = [c["id"] for c in put["cards"]] + put["del"] + [c["id"] for c in put["puls"]]
        for name, op, call, want in (
                ("copy/put", "put", lambda: wire.copy_put(base, "t", put["kid"], put["gen"], put["cards"], put["del"], put["puls"]),
                 {"done": ids, "refuz": [], "cur": 7, "epoca": "e_proba"}),
                ("copy/list", "list", lambda: wire.copy_list(base, "t", lst["kid"], lst["dupa"]),
                 {"rand": [tuple(r) for r in W["list"][1]["rand"]], "urm": ""}),
                ("copy/stare", "stare", lambda: wire.copy_stare(base, "t", st["kid"], st["stare"], st["n"], st["total"]), {"stare": "prima"}),
                ("people", "people", lambda: wire.people(base, "t", ppl["kid"], ppl["gen"], ppl["v"], ppl["oameni"], ppl["chei"]),
                 {"max": 3, "peste": [], "peste_la": None}),
                ("again", "again", lambda: wire.again(base, "t", ag["kid"], ag["am"], ag["gata"]), {"n": 1}),
                ("porunci/sterge", "sterge", lambda: wire.porunci_sterge(base, "t", ster["kid"], ster["am"]), {"done": ster["am"]})):
            key = {"put": "put", "list": "list", "stare": "stare", "people": "people", "again": "again", "sterge": "sterge"}[op]
            says(op, 200, W[key][1])
            sent.clear()
            got = call()
            res.check(f"{name}: тело — как в образце", sent[:1], [W[key][0]])
            res.check(f"{name}: ответ", got, (wire.OK, want))
            says(op, 200, {"ok": True, "done": {"a": 1}, "refuz": 5, "rand": [], "urm": "", "cur": -1, "epoca": ["x"], "peste": "da", "n": "1"})
            res.check(f"{name}: кривой ответ разобран", call()[0], wire.OK)
            says(op, 409, {"ok": False, "code": "stale_g"})
            res.check(f"{name}: отказ — словом", call(), (wire.DENIED, {"code": "stale_g"}))
        says("put", 200, {"ok": True, "done": [ids[0], "Z" * 22, 5], "refuz": [{"id": ids[1], "code": "quota"}, {"id": "Z" * 22, "code": "x"}, 7]})
        _, body = wire.copy_put(base, "t", put["kid"], put["gen"], put["cards"], put["del"], put["puls"])
        res.check("квитанция только о посланном: чужой номер пометку не снимет", (body["done"], body["refuz"]),
                  ([ids[0]], [{"id": ids[1], "code": "quota"}]))
        for label, reply in (("номер кривой", {"rand": [["x", "y", 1]], "urm": ""}), ("строка короче", {"rand": [[ids[0], ids[1]]], "urm": ""}),
                             ("поколение — true", {"rand": [[ids[0], ids[1], True]], "urm": ""}), ("нет следующей", {"rand": []})):
            says("list", 200, {"ok": True, **reply})
            res.check(f"список: {label} — страница не принята", wire.copy_list(base, "t", put["kid"])[0], wire.OFFLINE)
        rows = [[f"{i:022d}", f"{i:022d}", 1_800_000_000] for i in range(2000)]
        res.ok("2000 строк списка помещаются в ответ, который программа читает", len(json.dumps({"ok": True, "rand": rows, "urm": "0" * 22},
               separators=(",", ":"))) < wire.MAX_REPLY)

        good = W["take_porunca"]
        it, why = wire._item({**good, "nume": "лишнее"}, [wire.PORUNCA])
        res.check("поручение: поля поимённо", (why, sorted(it), it["varsta"], it["oprit"]),
                  ("", sorted(["kind", "id", "tel", "kid", "fel", "at", "varsta", "s", "enc", "ct", "oprit"]), 12, False))
        bad = [{"fel": "x"}, {"varsta": "12"}, {"varsta": True}, {"varsta": 10 ** 12}, {"s": 2}, {"s": True}, {"tel": "a b"}, {"tel": None},
               {"kid": "k_XYZ"}, {"enc": "B" * 88}, {"ct": "B" * 5463}, {"ct": "="}]
        res.check("кривое поручение — словом", [wire._item({**good, **b}, [wire.PORUNCA]) for b in bad], [(None, "shape")] * len(bad))
        res.ok("поручение наибольшего размера принято", wire._item({**good, "ct": "B" * 5462}, [wire.PORUNCA])[1] == "")
        res.check("без крючка поручение незнакомо", wire._item(good, ["cerere"])[1], "kind")
        res.check("раздел копии — как в образце", wire._copie(W["take_copie"]), W["take_copie"])
        res.check("раздела нет или он кривой — «не сказал»", [wire._copie(x) for x in (None, [], {}, {"on": 1})], [None] * 4)
        odd = wire._copie({"on": True, "max": "3", "gen": "x", "epoca": "a b", "peste_la": 5, "fise": [{"om": "a b"}, 7], "stare": NAME})
        res.check("кривые поля раздела", {k: odd[k] for k in ("max", "gen", "epoca", "peste_la", "fise", "stare")},
                  {"max": 0, "gen": -1, "epoca": "", "peste_la": None, "fise": [], "stare": "other"})
        res.check("почему телефон отключён", wire._phones([W["take_phone"], {**W["take_phone"], "why": "Ștefan"}]),
                  [W["take_phone"], {k: v for k, v in W["take_phone"].items() if k != "why"}])
    finally:
        stand.close()


NAME = tc.NAME
SUITES = [("Ключи копии: кому какой ключ", _scene("rights")), ("Ключи копии: файл — DPAPI, занят, испорчен", _scene("file")),
          ("Ключи копии: номер n — часы назад, файл из образа, обрыв", _scene("number")),
          ("Ключи копии: врач открывает только своё", _scene("cards")), ("Ключи копии: отключение и обрыв на каждом шаге", _scene("revoke")),
          ("Ключи копии: поколение, откат файла, сервер врёт", _scene("gen")), ("Ключи копии: часы на год назад и вперёд", _scene("clocks")),
          ("Ключи копии: перевод приёма А — Б — А", _scene("move")),
          ("Ключи копии: А — Б — А, часы Б спешат", _scene("ahead")),
          ("Ключи копии: стёртые поручения и возврат базы", _scene("orders")), ("Ключи копии: провод по образцам", suite_wire)]


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        _worker(sys.argv[2], sys.argv[3])
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Ключи копии\"")
        sys.exit(2)
