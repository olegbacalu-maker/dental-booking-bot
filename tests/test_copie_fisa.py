"""Карточки картотеки для телефонов: фиша, деньги, касса дня, указатель — что в них есть и чего в них нет."""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import timedelta

import test_copie as tc

# слово на каждое поле, которого в карточках нет вовсе, и на то, чего нет в фише
NOWHERE = {"idnp": "2009876543210", "address": "strada-interzisa", "email": "posta-interzisa@exemplu.test", "insurance": "polita-interzisa",
           "gender": "gen-interzis", "notes": "nota-fisei-interzisa"}
NOT_IN_FISA = {"comment": "nota-vizitei-interzisa", "document": "scanare-interzisa.pdf", "plata": "nota-platii-interzisa",
               "suma": "7341", "pret": "8452"}


def _chei(x) -> set[str]:
    """Имена всех полей карточки, вложенных тоже."""
    if isinstance(x, dict):
        return set(x).union(*map(_chei, x.values()))
    return set().union(*map(_chei, x)) if isinstance(x, list) else set()


def _are(x, ce: str) -> bool:
    """Есть ли в карточке этот текст или эта сумма; число — целиком: в часах и номерах сборки найдутся любые четыре цифры."""
    if isinstance(x, dict):
        return any(_are(v, ce) for v in x.values())
    if isinstance(x, list):
        return any(_are(v, ce) for v in x)
    return ce in x if isinstance(x, str) and not ce.isdigit() else str(x).lstrip("-") == ce


async def _visits(w, pid: int, count: int, first: int = 1) -> list[int]:
    """`count` прошлых визитов по одному в день, от вчерашнего назад."""
    out = []
    for i in range(count):
        at = f"{w.day(-first - i)}T09:00:00+00:00"
        out.append(await w.db._insert("INSERT INTO appointments(patient_id, starts_at, duration_min, service, doctor, doctor_id, status, "
                                      "created_at, comment) VALUES(?, ?, 30, ?, ?, 'd2', 'done', ?, ?)",
                                      pid, at, f"Lucrare {i}", w.eng.DOCTORS["d2"], at, NOT_IN_FISA["comment"]))
    return out


async def _s_fisa(w) -> None:
    """Фиша: разделы, их пределы и `tot`; запрещённого нет ни в одной карточке, денег нет вне `cont`."""
    await w.up()
    pid = await w.patient("Proba Unu")
    other = await w.patient("Proba Doi", 2)
    priced = await w.patient("Proba Trei", 2)
    await w.db.add_plan_item(priced, 11, "Coroană", "", 500)
    await w.db._execute("UPDATE patients SET phone = '+37360000001', birth_date = '1990-05-02', file_no = 'F-12', "
                        + ", ".join(f"{k} = ?" for k in NOWHERE) + " WHERE id = ?", *NOWHERE.values(), pid)
    await w.db.add_alert(pid, "allergy", "Penicilină")
    await w.db.save_anamneza(pid, "diabet", {})
    await w.db.set_tooth(pid, 16, "carie", "adâncă", w.eng.DOCTORS["d2"], sfmap={"O": "carie", "M": "obturatie"})
    await w.db.add_bridge(pid, [(24, "s"), (25, "p"), (26, "s")], "zirconiu")
    await w.db.add_plan_item(pid, 16, "Obturație", w.eng.DOCTORS["d2"], int(NOT_IN_FISA["pret"]), "2027-02-01", doctor_id="d2")
    await w.db.add_plan_item(pid, None, "Igienizare", "Dr. Plecat", None)
    ids = await _visits(w, pid, 45)
    for i in ids[:12]:
        await w.db.save_visit_record(i, pid, w.eng.DOCTORS["d2"], {"acuze": f"durere {i}", "diagnostic": "pulpită"})
    await w.db.add_payment(pid, int(NOT_IN_FISA["suma"]), "cash", NOT_IN_FISA["plata"])
    await w.db.add_document(pid, NOT_IN_FISA["document"], "x.pdf", 10, "application/pdf")
    await w.on()

    f = w.body("fise", "fisa", str(pid))
    w.check("шапка", {k: f.get(k) for k in ("id", "n", "t", "dn", "an", "nr", "arh")},
            {"id": pid, "n": "Proba Unu", "t": "+37360000001", "dn": "1990-05-02", "an": None, "nr": "F-12", "arh": None})
    w.check("предупреждения — тем же списком, что в дне", (len(f["al"]), f["al"]), (2, w.zi(1)["viz"][0]["p"]["al"]))
    w.check("зуб", f["dinti"], [{"z": 16, "st": "carie", "nota": "adâncă", "sup": {"M": "obturatie", "O": "carie"}}])
    w.check("мост", [(p["z"], p["mat"]) for p in f["punti"]], [([[24, "s"], [25, "p"], [26, "s"]], "zirconiu")])
    w.check("план без цены; врача нет в профиле — имя", [{k: v for k, v in p.items() if k != "id"} for p in f["plan"]],
            [{"z": 16, "ce": "Obturație", "med": "d2", "st": "planificat", "la": "2027-02-01"},
             {"ce": "Igienizare", "med": "Dr. Plecat", "st": "planificat"}])
    w.check("визиты: будущий и сорок прошлых, свежие первыми", (len(f["viz"]), f["viz"][0]["st"], f["viz"][1]["sn"], f["viz"][-1]["sn"]),
            (41, "confirmed", "Lucrare 0", "Lucrare 39"))
    w.check("консультации: десять, пустых полей нет", (len(f["cons"]), f["cons"][0]), (10, {"viz": ids[0], "acuze": f"durere {ids[0]}", "dg": "pulpită"}))
    w.check("сколько их на самом деле", f["tot"], {"viz": 46, "cons": 12})

    c, money = w.body("cont", "cont", str(pid)), await w.db.patient_finance(pid)
    w.check("долг — как в фише программы", (c["datorie"], money), (-7341, {"charged": 0, "paid": 7341}))
    w.check("оплаты и цены", ([(p["suma"], p["met"]) for p in c["plati"]], [x[1] for x in c["pret"]]), ([(7341, "cash")], [8452]))
    w.check("касса дня", {k: w.body("bani", "bani", w.day(0))[k] for k in ("zi", "total", "met", "n")},
            {"zi": w.day(0), "total": 7341, "met": {"cash": 7341}, "n": 1})
    w.check("признак денег — ровно у тех, у кого есть карточка",
            [(bool(w.body("fise", "fisa", str(p)).get("cont")), w.body("cont", "cont", str(p)) is not None) for p in (pid, other, priced)],
            [(True, True), (False, False), (True, True)])
    w.check("цена без оплат: план не закончен — долга нет", w.body("cont", "cont", str(priced))["datorie"], 0)

    every = {(k, vid, p): w.card(k, vid, p) for k, vid, p in w.copy._sent}
    text = {key: json.dumps(body, ensure_ascii=False) for key, body in every.items()}
    w.check("якорь: все карточки открылись", (len(text) == len(w.stand.lay), None in every.values()), (True, False))
    w.check("запрещённого нет ни в одной", [(k, key[1]) for k, x in NOWHERE.items() for key, t in text.items() if x in t], [])
    w.check("в фише и указателе — ни денег, ни заметок, ни документов",
            [(k, key[1]) for k, x in NOT_IN_FISA.items() for key, body in every.items() if key[1] in ("fisa", "idx") and _are(body, x)], [])
    w.check("якорь: в деньгах сумма, цена и долг находятся", [_are(w.body("cont", "cont", str(pid)), NOT_IN_FISA[k]) for k in ("suma", "pret")], [True, True])
    medic = w.keys.drepturi({"role": "medic", "doctor_id": "d2"})
    seen = {key: body for key, body in every.items() if key[0] in medic}
    words = {k for body in seen.values() for k in _chei(body)}
    w.check("якорь: врач открывает фиши, указатель и свой день", {key[1] for key in seen} >= {"fisa", "idx", "zi"}, True)
    w.check("в том, что открывает врач, нет ни долга, ни сумм, ни цен",
            (words & {"datorie", "plati", "pret", "suma"}, [key[1] for key in seen if any(_are(seen[key], NOT_IN_FISA[k]) for k in ("suma", "pret", "plata"))]),
            (set(), []))
    w.check("в карточках денег — ни заметок, ни документов",
            [(k, key[1]) for k in ("comment", "document", "plata") for key, t in text.items() if key[1] in ("cont", "bani") and NOT_IN_FISA[k] in t], [])
    w.check("фиша без лечения — только шапка и визит", sorted(w.body("fise", "fisa", str(other))), ["c", "h", "id", "n", "viz"])

    cfg = json.loads((w.d / "clinic.json").read_text(encoding="utf-8"))
    kept, full = cfg["doctors"], dict(cfg)
    who = next(d["name"] for d in kept if d["id"] == "d2")
    w.eng.save_config({**full, "doctors": [d for d in kept if d["id"] != "d2"]})
    await w.drain()
    w.check("врача сняли из профиля — в фишах сразу имя, а не ключ", {p["med"] for p in w.body("fise", "fisa", str(pid))["viz"]}, {who})
    w.eng.save_config(full)
    await w.drain()
    w.check("вернули — снова ключ", ({p["med"] for p in w.body("fise", "fisa", str(pid))["viz"]}, await w.diverg()), ({"d2"}, []))

    item = f["plan"][0]["id"]
    await w.db.set_plan_status(item, pid, "in_lucru", w.eng.DOCTORS["d2"])
    await w.db.set_plan_status(item, pid, "finalizat", w.eng.DOCTORS["d2"])
    await w.drain()
    c, money = w.body("cont", "cont", str(pid)), await w.db.patient_finance(pid)
    w.check("работа закончена — долг тот же, что в программе", (c["datorie"], money["charged"] - money["paid"]), (1111, 1111))
    w.check("в плане день окончания", w.body("fise", "fisa", str(pid))["plan"][0]["fin"], w.day(0))
    pay = await w.db._fetchval("SELECT id FROM payments WHERE patient_id = ?", pid)
    await w.db.delete_payment(pay, pid)
    for x in await w.db.plan_items(pid):
        await w.db.delete_plan_item(x["id"], pid)
    await w.drain()
    w.check("денег не осталось — нет ни карточки, ни признака, ни кассы дня",
            (w.body("cont", "cont", str(pid)), w.body("fise", "fisa", str(pid)).get("cont"), w.body("bani", "bani", w.day(0))), (None, None, None))
    w.check("сошлось", await w.diverg(), [])


async def _s_mare(w) -> None:
    """Карточка больше предела: уходят старые консультации, потом старые визиты, `tot` помнит сколько."""
    import secrets
    await w.up()
    pid = await w.patient("Proba Unu")
    ids = await _visits(w, pid, 40)
    for i in ids[:10]:
        await w.db.save_visit_record(i, pid, w.eng.DOCTORS["d2"], {"tratament": secrets.token_hex(9000)})
    await w.on()
    f = w.body("fise", "fisa", str(pid)) or {"cons": [{"viz": None}], "viz": [], "tot": None}
    w.check("влезла: консультаций меньше, свежие остались, визиты целы", (0 < len(f["cons"]) < 10, f["cons"][0]["viz"], len(f["viz"])), (True, ids[0], 41))
    w.check("`tot` говорит, сколько их", f["tot"], {"cons": 10})
    for i in ids:
        await w.db._execute("UPDATE appointments SET service = ? WHERE id = ?", secrets.token_hex(4000), i)
    await w.drain()
    f = w.body("fise", "fisa", str(pid)) or {"viz": [], "tot": None}
    w.check("и визиты: консультаций нет, старые визиты ушли", ("cons" in f, 1 < len(f["viz"]) < 41, f["tot"]), (False, True, {"viz": 41, "cons": 10}))


async def _s_idx(w) -> None:
    """Указатель: основа кусками, дописка на правку, новая основа на стирание и когда дописок много."""
    from app.core import app_cards_fisa as fisa
    fisa.CHUNK = 400
    await w.up()
    pids = [await w.patient(f"Proba Numar {i}", 1 + i % 3) for i in range(12)]
    await w.on()

    def head() -> tuple:
        h = w.body("fise", "idx")
        return h["n"], h["urm"], h["total"]

    async def names() -> tuple[list, list]:
        rows = await w.db._fetch("SELECT name FROM patients WHERE session_key NOT LIKE 'anon:%' ORDER BY id")
        return [r[2] for r in w.cauta()], [r["name"] for r in rows]

    w.check("основа в нескольких кусках", (head()[0] > 1, head()[1:]), (True, (0, 12)))
    w.check("строка: номер, отпечаток, имя, телефон, рождение, фиша, архив", (len(w.cauta()[0]), w.cauta()[0][0], w.cauta()[0][-1]), (7, pids[0], False))
    baza = w.body("fise", "idx")["baza"]
    await w.db._execute("UPDATE patients SET name = 'Proba Schimbat' WHERE id = ?", pids[3])
    await w.drain()
    w.check("имя сменилось — дописка", (head()[1:], w.body("fise", "idx")["baza"] == baza), ((1, 12), True))
    w.check("и поиск видит новое", len(set(map(tuple, await names()))), 1)
    n = head()
    await w.db.set_tooth(pids[3], 11, "carie", "", "")
    await w.drain()
    w.check("правка мимо строки указателя дописки не даёт", (head(), len(w.body("fise", "fisa", str(pids[3]))["dinti"])), (n, 1))
    await w.db._execute("UPDATE patients SET archived = 1 WHERE id = ?", pids[4])
    await w.patient("Proba Nou", 2)
    await w.drain()
    w.check("архив и новый — ещё одной допиской", (head()[1:], w.cauta()[4][-1], w.cauta()[-1][2]), ((2, 13), True, "Proba Nou"))

    old = set(w.stand.lay)
    await w.db.delete_patient_fully(pids[5])
    await w.loop.tick()
    w.check("стёрли — в том же проходе новая основа, прежней нет", (head()[1:], w.body("fise", "idx")["baza"] > baza, w.cauta() is not None), ((0, 12), True, True))
    w.check("фиши стёртого нет, лишнего на сервере нет", (w.body("fise", "fisa", str(pids[5])), await w.diverg()), (None, []))
    left = [json.dumps(w.card(*it), ensure_ascii=False) for it in list(w.copy._sent)]
    w.check("имени нет нигде", ([t for t in left if "Proba Numar 5" in t], len(old - set(w.stand.lay)) > 3), ([], True))
    baza = w.body("fise", "idx")["baza"]
    await w.db.set_tooth(pids[6], 12, "carie", "", "")
    await w.db.anonymize_patient(pids[6])
    await w.loop.tick()
    w.check("обезличили — то же, хотя строка в базе осталась", (head()[1:], w.body("fise", "idx")["baza"] > baza, w.body("fise", "fisa", str(pids[6])),
                                                        await w.diverg()), ((0, 11), True, None, []))
    left = [json.dumps(w.card(*it), ensure_ascii=False) for it in list(w.copy._sent)]
    w.check("и имени нет нигде", [t for t in left if "Proba Numar 6" in t], [])

    fisa.APPENDS, baza = 2, w.body("fise", "idx")["baza"]
    for name in ("Proba Alfa", "Proba Beta"):
        await w.db._execute("UPDATE patients SET name = ? WHERE id = ?", name, pids[0])
        await w.drain()
    w.check("дописок набралось — днём основа прежняя", (head()[1:], w.body("fise", "idx")["baza"]), ((2, 11), baza))
    real = w.cards.today
    w.cards.today = lambda: real() + timedelta(days=1)
    try:
        await w.drain()
        w.check("ночью — новая, прежней на сервере нет", (head()[1:], w.body("fise", "idx")["baza"] > baza, await w.diverg()), ((0, 11), True, []))
    finally:
        w.cards.today = real

    await w.down()
    await w.up()
    n, baza = len(w.stand.puts), w.body("fise", "idx")["baza"]
    await w.drain()
    w.check("перезапуск без правок: указатель не пересобран, карточки не едут",
            (w.body("fise", "idx")["baza"] == baza, sum(len(p["cards"]) for p in w.stand.puts[n:])), (True, 0))
    await w.down()
    con = sqlite3.connect(w.d / "dental.db")      # правка, о которой копия не узнала: триггеров в этот миг нет
    con.execute("UPDATE patients SET name = 'Proba Tacut' WHERE id = ?", (pids[7],))
    con.commit()
    con.close()
    await w.up()
    await w.drain()
    w.check("картотека разошлась с указателем — новая основа", (w.body("fise", "idx")["baza"] > baza, await w.diverg()), (True, []))


async def _s_stricat(w) -> None:
    """Одна фиша не собирается: дни, соседние фиши и указатель на месте, директор видит строку, прежний её вид не стёрт."""
    await w.up()
    bad, good = await w.patient("Proba Unu"), await w.patient("Proba Doi", 2)
    await w.on()
    await w.db._execute("INSERT INTO bridges(patient_id, teeth, material, created_at) VALUES(?, 'stricat', 'x', ?)", bad, f"{w.day(0)}T08:00:00+00:00")
    await w.db._execute("UPDATE patients SET name = 'Proba Trei' WHERE id IN (?, ?)", bad, good)
    await w.drain()
    s = w.copy.status()
    w.check("копия готова, фиша названа", (s["stare"], s["nu_s_au_strans"]), ("la_zi", [f"fisa|{bad}"]))
    w.check("дни и сосед — новые", (w.names(1), w.names(2), w.body("fise", "fisa", str(good))["n"]), (["Proba Trei"], ["Proba Trei"], "Proba Trei"))
    w.check("поиск её находит, на сервере прежний вид", (len(w.cauta()), w.body("fise", "fisa", str(bad))["n"]), (2, "Proba Unu"))
    await w.copy.verifica()
    await w.drain()
    w.check("сверка не собравшуюся не стирает", (w.body("fise", "fisa", str(bad))["n"], w.copy.status()["nu_s_au_strans"]), ("Proba Unu", [f"fisa|{bad}"]))
    lost, mute = await w.patient("Proba Patru", 3), await w.patient("Proba Cinci", 4)
    await w.drain()
    await w.db._execute("INSERT INTO bridges(patient_id, teeth, material, created_at) VALUES(?, 'stricat', 'x', ?)", lost, f"{w.day(0)}T08:00:00+00:00")
    await w.down()
    con = sqlite3.connect(w.d / "dental.db")      # испорчено без пометки: об этой фише скажет только сверка
    con.execute("INSERT INTO bridges(patient_id, teeth, material, created_at) VALUES(?, 'stricat', 'x', ?)", (mute, f"{w.day(0)}T08:00:00+00:00"))
    con.commit()
    marks = con.execute("SELECT v FROM copy_dirty WHERE k = 'p'").fetchall()
    con.execute("DELETE FROM copy_dirty WHERE k = 'p' AND v = ?", (str(mute),))
    con.commit()
    con.close()
    await w.up()
    builds, w.copy.BUILDS = w.copy.BUILDS, 1      # очередь длиннее сверки: помеченную сверка пропустит
    await w.drain()
    w.copy.BUILDS = builds
    w.check("якорь: после перезапуска прежний вид на сервере", ([w.body("fise", "fisa", str(p))["n"] for p in (lost, mute)], bool(marks)),
            (["Proba Patru", "Proba Cinci"], True))
    for p, how in ((lost, "по пометке"), (mute, "по сверке")):
        await w.db.delete_patient_fully(p)
        await w.loop.tick()
        w.check(f"стёрли того, чья фиша не собиралась ({how}), — ушла в том же проходе", w.body("fise", "fisa", str(p)), None)
    await w.db._execute("DELETE FROM bridges")
    await w.drain()
    w.check("починили — ушла", (w.body("fise", "fisa", str(bad))["n"], w.copy.status()["nu_s_au_strans"], await w.diverg()), ("Proba Trei", [], []))


SCENES = {"fisa": _s_fisa, "mare": _s_mare, "idx": _s_idx, "stricat": _s_stricat}
suite_fisa, suite_mare, suite_idx, suite_stricat = (tc._scene(n, SCENES, __file__) for n in SCENES)

if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        tc._worker(sys.argv[2], sys.argv[3], SCENES)
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Copia\"")
        sys.exit(2)
