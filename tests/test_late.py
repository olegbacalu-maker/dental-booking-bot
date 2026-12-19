"""Врач опаздывает: текст «начнётся около …» для WhatsApp, кому он положен, права; часы — четверг 03.12.2026, 09:00."""
import ast
import json
import sys
from datetime import datetime

from harness import BOT, TZ, Client, Clock, Result, Server, new_patient
import test_stock

sys.path.insert(0, str(BOT))
from app.core import wa_text  # noqa: E402

NO_KEY = {"ADMIN_KEY": ""}
NOW = datetime(2026, 12, 3, 9, 0, tzinfo=TZ)        # четверг
TODAY = "2026-12-03"


def _j(r) -> dict:
    return json.loads(r.body)


def _visit(c: Client, day: str, time: str, pid, doctor: str = "d2") -> int:
    """Визит выбранной фише путём клиники; ответ — номер визита."""
    r = c.post_json("/api/schedule/appointments",
                    {"date": day, "time": time, "doctor": doctor, "service": "consult", "name": "",
                     "phone": "", "nophone": False, "birth": "", "pid": pid})
    if r.status != 200:
        raise AssertionError(f"визит {day} {time} не записан: {r.status} {r.body[:200]}")
    cards = _j(c.get(f"/api/schedule/day?date={day}"))["data"]["cards"]
    found = [int(k) for k, v in cards.items() if v["pid"] == pid and v["time"] == time]
    if not found:
        raise AssertionError(f"визит {day} {time} фиши {pid} не найден в дне")
    return found[0]


def _eng(name: str) -> int:
    """Число из `engine.py` разбором исходника: импорт движка в процессе прогона потянул бы базу."""
    tree = ast.parse((BOT / "app" / "engine.py").read_text(encoding="utf-8"))
    return next(n.value.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == name for t in n.targets))


def _late(c: Client, aid: int, late) -> object:
    return c.get(f"/api/schedule/appointments/{aid}/wa?late={late}")


def suite_text(res: Result) -> None:
    """Сборка текста: оба языка, новый час, телефон, ничего о визите, кроме времени; допустимая задержка."""
    when = datetime(2026, 12, 3, 12, 45, tzinfo=TZ)
    m = wa_text.late_message("ro", "Zâmbet Dent", "022 123 456", when, 20)
    res.check("RO: час визита и новый час «около», телефон своей строкой",
              (m["text"], m["lang"]),
              ("Bună ziua! Programarea dvs. de azi la Clinica Zâmbet Dent, ora 12:45, va începe cu o mică "
               "întârziere — în jurul orei 13:05. Ne cerem scuze!\nTelefon: 022 123 456", "ro"))
    m = wa_text.late_message("ru", "Clinica Test", " ", when, 75)
    res.check("RU: новый час через границу часа; пустой телефон — строки нет",
              m["text"], "Здравствуйте! Ваш приём сегодня в Clinica Test в 12:45 начнётся немного позже — "
                         "около 14:00. Приносим извинения!")
    m = wa_text.late_message("de", "Clinica {ora_noua}", "", when, 5)
    res.check("незнакомый язык — румынский; скобки в названии второй раз не разбираются",
              (m["lang"], m["text"].startswith("Bună ziua! Programarea dvs. de azi la Clinica {ora_noua}, ora 12:45")),
              ("ro", True))
    res.check("словарь опоздания — оба языка", sorted(wa_text.LATE_TEXTS), sorted(wa_text.LANGS))


def suite_route(res: Result) -> None:
    """Маршрут `…/wa?late=N`: только сегодняшняя запись «programată» с пациентом, отказ словами, права врача."""
    with Clock(NOW), Server(env=NO_KEY) as s:
        boss, ana, med = test_stock._team(s)
        pid = new_patient(boss, "Petru Lungu", "069111222")
        aid = _visit(boss, TODAY, "12:00", pid)
        if not res.check("якорь: сегодняшняя запись видна в дне со своим пациентом",
                         _j(boss.get(f"/api/schedule/day?date={TODAY}"))["data"]["cards"][str(aid)]["pid"], pid):
            return

        r = _late(boss, aid, 20)
        d = _j(r)["data"]
        res.check("сегодняшняя запись: текст с новым часом", (r.status, d["lang"]), (200, "ro"))
        res.ok("новый час = час визита + задержка", "ora 12:00" in d["text"] and "orei 12:20" in d["text"], d["text"])
        res.ok("в тексте нет ни врача, ни услуги, ни имени пациента",
               not any(w in d["text"] for w in ("Dr.", "Activ", "Consult", "Petru", "Lungu")), d["text"])
        res.ok("без `late` маршрут отдаёт прежнее напоминание",
               _j(boss.get(f"/api/schedule/appointments/{aid}/wa"))["data"]["text"].startswith(
                   "Bună ziua! Vă așteptăm la"), "")

        top, step = _eng("DUR_MAX"), _eng("DUR_STEP")
        res.check("задержка в самый длинный визит (`eng.DUR_MAX`) принимается", _late(boss, aid, top).status, 200)
        bad = {x: (lambda r: (r.status, _j(r)["code"], _j(r).get("field")))(_late(boss, aid, x))
               for x in (step + 2, 0, top + step, "abc", "-5", "1e2")}
        res.check("задержка не по шагу `eng.DUR_STEP` или длиннее `eng.DUR_MAX` — `bad` на поле `late`",
                  set(bad.values()), {(422, "bad", "late")})

        tomorrow = _visit(boss, "2026-12-04", "10:00", pid)
        r = _late(boss, tomorrow, 20)
        res.check("завтрашняя запись — опоздание не объявляют: `wa_closed`", (r.status, _j(r)["code"]),
                  (409, "wa_closed"))
        res.check("завтрашней записи напоминание по-прежнему есть",
                  boss.get(f"/api/schedule/appointments/{tomorrow}/wa").status, 200)

        res.check("регистратура текст получает", _late(ana, aid, 20).status, 200)
        r = _late(med, aid, 20)
        res.check("врач d3: чужая запись — `other_doctor`", (r.status, _j(r)["code"]), (403, "other_doctor"))
        mine = _visit(boss, TODAY, "14:00", pid, doctor="d3")
        res.check("врач d3: своя запись — текст есть", _late(med, mine, 30).status, 200)

        boss.post_json(f"/api/schedule/appointments/{aid}/status?screen=panel", {"to": "waiting"})
        r = _late(boss, aid, 20)
        res.check("пациент уже в клинике — текста нет: `wa_closed`", (r.status, _j(r)["code"]), (409, "wa_closed"))
        boss.post_json(f"/api/schedule/appointments/{mine}/status?screen=panel", {"to": "cancelled"})
        res.check("отменённой записи текста нет", _j(_late(boss, mine, 20))["code"], "wa_closed")
        res.check("несуществующий визит — `mv_gone`", _j(_late(boss, 999999, 20))["code"], "mv_gone")
        res.check("без входа — 401", Client(s.url).get(f"/api/schedule/appointments/{aid}/wa?late=20").status, 401)


if __name__ == "__main__":
    from harness import run
    sys.exit(run([("Опоздание врача: сборка текста", suite_text),
                  ("Опоздание врача: маршрут, кому текст, права", suite_route)]))
