"""Карточка заявок для телефонов: та же, что список программы; кому дан ключ; что её пересобирает."""
from __future__ import annotations

import ast
import json
import secrets
import sys
from datetime import timedelta
from pathlib import Path

import test_cereri as cer
import test_copie as tc

APP = Path(__file__).resolve().parents[1] / "bot" / "app"
CER = ("cereri", "cereri")
FIELDS = {"id", "rev", "nume", "tel", "zi", "parte", "motiv", "fost", "limba", "src", "at", "st", "incercari", "fise"}


def _id() -> str:
    return secrets.token_urlsafe(16)


async def _add(w, nume: str = "Proba Cerere", tel: str = "+37360000001", ago: int = 0, **kw) -> str:
    """Заявка, как её кладёт забор, `ago` минут назад."""
    id = _id()
    r = {"nume": nume, "tel": tel, "zi": w.day(3), "parte": "dimineata", "motiv": "igienizare", "a_mai_fost": False, "limba": "ru", "src": "qr", **kw}
    if not await w.db.cerere_add(id, r, w.db.phone_key(tel), cer._now() - timedelta(minutes=ago)):
        raise AssertionError("заявка не записана")
    return id


async def _mark(w, id: str, state: str) -> None:
    if await w.cereri.mark(id, (await w.db.cerere_get(id))["rev"], state, "Ana") != "ok_recall":
        raise AssertionError(state)


async def _program(w) -> list[dict]:
    """Список программы, обе вкладки, в полях карточки."""
    rows = (await w.cereri.lista())["rows"] + (await w.cereri.lista(True))["rows"]
    keep = {"id": "id", "rev": "rev", "nume": "nume", "tel": "tel", "zi": "zi", "parte": "parte", "motiv": "motiv", "a_mai_fost": "fost", "limba": "limba",
            "src": "src", "state": "st", "tries": "incercari"}
    return [w.cards.full({**{to: r[k] for k, to in keep.items()}, "at": w.cards.ms(r["at"].replace("Z", "+00:00")), "fise": sorted(p["id"] for p in r["in_fisa"])})
            for r in rows]


def _shared() -> tuple:
    """Общие запросы, которые зовёт карточка, которые зовёт список программы, и запросы, написанные в самой карточке."""
    card, own = (ast.parse((APP / p).read_text(encoding="utf-8")) for p in ("core/app_cards_cereri.py", "db/cereri.py"))
    calls = [n for f in ast.walk(own) if isinstance(f, ast.AsyncFunctionDef) and f.name in ("cereri_rows", "patients_by_phone_keys") for n in ast.walk(f)]
    return ({ast.unparse(n) for n in ast.walk(card) if isinstance(n, ast.Attribute) and ast.unparse(n.value) == "db" and n.attr.endswith("_SQL")},
            {n.id for n in calls if isinstance(n, ast.Name) and n.id.endswith("_SQL")},
            sorted(n.value for n in ast.walk(card) if isinstance(n, ast.Constant) and isinstance(n.value, str) and "SELECT" in n.value))


def _seen(w) -> list[dict]:
    return [{**r, **({"fise": sorted(r["fise"])} if "fise" in r else {})} for r in w.body(*CER)["rand"]]


async def _s_card(w) -> None:
    """Карточка — список программы строка в строку; заявок нет — пустая, а не пропавшая."""
    await w.up()
    p1 = await w.patient("Proba Unu")
    await w.on()
    w.check("заявок нет — карточка есть и пуста", (w.body(*CER)["rand"], [r[0] for r in w.body("cereri", "puls")["r"]]), ([], ["cereri|"]))
    await w.db._execute("UPDATE patients SET phone = '060000001' WHERE id = ?", p1)
    a = await _add(w)
    b = await _add(w, "Proba Alta", "+37360000002", 30, zi="", parte="oricand", motiv="", a_mai_fost=None, limba="ro", src="app")
    c, d = await _add(w, "Proba Trei", ago=90), await _add(w, "Proba Patru", "+37360000004", 60)
    await _mark(w, b, "nu_raspunde")
    await _mark(w, b, "nu_raspunde")
    await _mark(w, c, "refuzat")
    await _mark(w, d, "fals")
    await w.db._execute("UPDATE cereri SET shut_at = ? WHERE id = ?", w.db._iso(cer._now() - timedelta(days=2)), d)
    await w.drain()
    rows = _seen(w)
    w.check("строка в строку со списком программы, порядок тоже", rows, await _program(w))
    w.check("якорь: открытые, потом закрытые", [r["id"] for r in rows], [a, b, c, d])
    w.check("новая: коды, а не слова", {k: v for k, v in rows[0].items() if k not in ("id", "at", "zi")},
            {"rev": 0, "nume": "Proba Cerere", "tel": "+37360000001", "parte": "dimineata", "motiv": "igienizare", "fost": False, "limba": "ru", "src": "qr",
             "st": "noua", "incercari": 0, "fise": [p1]})
    w.check("пустого нет, «не ответил» дважды", ({"zi", "motiv", "fost", "fise"} & rows[1].keys(), rows[1]["incercari"]), (set(), 2))
    w.check("лишних полей нет", sorted({k for r in rows for k in r} - FIELDS), [])
    w.check("карточка и список программы читают одни и те же запросы", _shared(), (
        {"db.CERERI_ROWS_SQL", "db.PHONE_FISE_SQL"}, {"CERERI_ROWS_SQL", "PHONE_FISE_SQL"}, ["SELECT 1 FROM cereri LIMIT 1", "SELECT tel_key FROM cereri WHERE tel_key <> ''"]))
    w.check("сошлось", await w.diverg(), [])


async def _s_marcaj(w) -> None:
    """Что её пересобирает: заявка, фиша с этим номером, срок, стирание; посторонняя правка — нет."""
    await w.up()
    p1, p2 = await w.patient("Proba Unu"), await w.patient("Proba Doi", 2)
    await w.on()
    await w.db._execute("DELETE FROM copy_dirty")
    a = await _add(w)
    w.check("новая заявка — пометка", await w.dirty(), [("q", "")])
    await w.drain()
    n = w.body(*CER)["h"]["n"]
    await w.db._execute("UPDATE patients SET notes = 'x' WHERE id = ?", p2)
    await w.drain()
    w.check("фиша не с этим номером — карточка прежняя", (w.body(*CER)["h"]["n"], await w.dirty()), (n, []))
    await w.db._execute("UPDATE patients SET phone = '060000001' WHERE id = ?", p1)
    await w.drain()
    w.check("номер появился в фише", w.body(*CER)["rand"][0].get("fise"), [p1])
    await w.db._execute("UPDATE patients SET phone = '060000009' WHERE id = ?", p1)
    await w.drain()
    w.check("номер сменили — фиша ушла", "fise" in w.body(*CER)["rand"][0], False)
    await _mark(w, a, "sunat")
    await w.drain()
    w.check("отметка стойки", [(r["st"], r["rev"]) for r in w.body(*CER)["rand"]], [("sunat", 1)])
    b = await _add(w, "Proba Alta", "+37360000002")
    await _mark(w, b, "refuzat")
    await w.db._execute("UPDATE cereri SET shut_at = ? WHERE id = ?", w.db._iso(cer._now() - timedelta(days=31)), b)
    await w.drain()
    await w.db.cereri_prune(cer._now() - w.cereri.KEEP)
    await w.drain()
    w.check("закрытую тридцать дней назад стёрли — ушла и отсюда", [r["id"] for r in w.body(*CER)["rand"]], [a])
    p3 = await w.patient("Proba Cerere", 3)
    await w.db._execute("UPDATE patients SET phone = '060000001' WHERE id = ?", p3)
    await w.drain()
    w.check("якорь: заявка стёртого пациента на сервере есть", w.body(*CER)["rand"][0]["fise"], [p3])
    await w.db.delete_patient_fully(p3)
    await w.drain()
    w.check("пациента стёрли — его заявки в карточке нет", (w.body(*CER)["rand"], await w.diverg()), ([], []))


async def _s_drept(w) -> None:
    """Ключ `cereri` — у регистратуры и директора; врач карточку не открывает и строк заявки нигде больше не видит."""
    await w.up()
    await _add(w, "Numeinterzis Proba")
    await w.on()
    roles = {"director": {"role": "director"}, "receptie": {"role": "receptie"}, "medic": {"role": "medic", "doctor_id": "d2"}, "": {}}
    got = {r: "cereri" in w.keys.drepturi(u) for r, u in roles.items()}
    w.check("ключ `cereri` только с правом `cereri`", got, {"director": True, "receptie": True, "medic": False, "": False})
    medic = w.keys.drepturi(roles["medic"])
    every = {(k, vid, p): w.card(k, vid, p) for k, vid, p in w.copy._sent}
    has = sorted({k for (k, _v, _p), body in every.items() if "Numeinterzis" in json.dumps(body, ensure_ascii=False)})
    w.check("имя из заявки — только под этим ключом", (has, bool(medic), "cereri" in medic), (["cereri"], True, False))


async def _s_mult(w) -> None:
    """Заявок больше предела: режутся давно закрытые, открытые целы, `tot` помнит сколько."""
    await w.up()
    rows = [(_id(), secrets.token_urlsafe(40), f"+3736{i:07d}", f"06{i:07d}", "noua" if i < 40 else "refuzat", None if i < 40 else w.day(-1) + f"T08:00:{i % 60:02d}+00:00")
            for i in range(1500)]
    await w.db._script([("INSERT INTO cereri(id, nume, tel, tel_key, state, shut_at, at, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                         (*r, w.day(-2) + "T08:00:00+00:00", w.day(-2) + "T08:00:00+00:00")) for r in rows])
    await w.on()
    b = w.body(*CER)
    w.check("открытые целы, порезаны закрытые", (sum(r["st"] == "noua" for r in b["rand"]), 40 < len(b["rand"]) < 1500, b.get("tot")), (40, True, 1500))
    w.check("копия готова", (w.copy.status()["stare"], w.copy.status()["nu_s_au_strans"]), ("la_zi", []))


async def _s_oprit(w) -> None:
    """Копию не включали: на таблице заявок ни триггера, ни пометки, ни запроса."""
    await w.up()
    await _mark(w, await _add(w), "sunat")
    await w.loop.tick()
    w.check("ни триггеров, ни пометок, ни карточек", (await w.triggers(), await w.dirty(), w.stand.puts, w.stand.states), ([], [], [], []))
    await w.on()
    w.check("включили — три триггера на заявках", sorted(t for t in await w.triggers() if "cereri" in t), ["copy_cereri_del", "copy_cereri_ins", "copy_cereri_upd"])
    w.check("выключили — сняты", (await w.copy.opreste("Dir Popa"), await w.triggers())[1], [])


SCENES = {"card": _s_card, "marcaj": _s_marcaj, "drept": _s_drept, "mult": _s_mult, "oprit": _s_oprit}
suite_card, suite_marcaj, suite_drept, suite_mult, suite_oprit = (tc._scene(n, SCENES, __file__) for n in SCENES)

if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        tc._worker(sys.argv[2], sys.argv[3], SCENES)
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Copia\"")
        sys.exit(2)
