"""Права пациента на свои данные — то, что спрашивает закон 195/2024.

Проверяется не «страница открылась», а ПОЛНОТА и безопасность выдачи. Копия с
отрезанным хвостом выглядит рабочей и молча нарушает право на доступ, поэтому
пациенту здесь заводится по записи каждого вида, и каждая ищется в архиве.
"""
import io
import json
import os
import re
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import timedelta

from harness import (BOT, PYTHON, Client, Result, Server, _rmtree_settled, add_appt, appt_id,
                     clinic_today, day_model, old_status, pid_by_phone)


def _d(offset: int) -> str:
    return (clinic_today() + timedelta(days=offset)).isoformat()


def _pid(c: Client, phone: str) -> str:
    return str(pid_by_phone(c, phone))


def _card(c: Client, pid, views: bool = False) -> dict:
    """Фиша данными (`GET /api/patients/{pid}`) — то, что рисует экран. Это
    ОТКРЫТИЕ фиши: оно пишется в журнал доступа, как открытие страницы."""
    return json.loads(c.get(f"/api/patients/{pid}" + ("?views=1" if views else "")).body)["data"]


def _feed(c: Client, pid) -> list[str]:
    """Тексты летописи (`GET …/activity` — без записи о просмотре)."""
    r = c.get(f"/api/patients/{pid}/activity")
    return [a["text"] for a in json.loads(r.body)["data"]["items"]]


def _rows(c: Client, q: str = "") -> list[dict]:
    """Строки списка «Pacienți» (`GET /api/patients`)."""
    return json.loads(c.get("/api/patients" + (f"?q={q}" if q else "")).body)["data"]["rows"]


def _tmp_left(s: Server, prefix: str, budget: float = 3.0) -> list[str]:
    """Что осталось в %TEMP% СЕРВЕРА от выдачи спустя budget секунд.

    Архив выгрузки и бэкапа сносит фоновая задача ПОСЛЕ отдачи (~20 мс), а
    лежит в нём у клиники копия личных данных пациента или всей картотеки —
    забытый, он копился бы в %TEMP% с каждой выдачей. Сервер жив: смотрим,
    что прибрал за собой сам продукт, а не харнесс, который его гасит."""
    deadline = time.time() + budget
    while True:
        left = sorted(p.name for p in s.tmp.glob(prefix + "*"))
        if not left or time.time() > deadline:
            return left
        time.sleep(0.05)


def _seed(c: Client) -> str:
    """Пациент со ВСЕМИ видами данных: визит, профиль, зуб, план, алерт, файл."""
    c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "09:00", "doctor": "d2",
                                              "service": "consult", "name": "Export Test",
                                              "phone": "022778899"})
    pid = _pid(c, "022778899")
    c.post_json(f"/api/patients/{pid}/profile", {"name": "Export Test", "phone": "022778899",
                                                "email": "ex@example.com",
                                                "idnp": "2000000000000",
                                                "address": "str. Testului 1",
                                                "birth_date": "1985-03-09"})
    c.post_json(f"/api/patients/{pid}/teeth/11", {"state": "carie", "note": "carie distală",
                                                 "doctor": "d2", "surfaces": []})
    c.post_json(f"/api/patients/{pid}/plan", {"procedure": "Plombă 11", "tooth": "11",
                                             "price": "1200"})
    c.post_json(f"/api/patients/{pid}/payments", {"amount": "500", "method": "numerar",
                                                 "note": "avans plombă"})
    c.post_json(f"/api/patients/{pid}/alerts", {"kind": "allergy",
                                               "text": "Alergie la penicilină"})
    c.post_file(f"/api/patients/{pid}/documents", "file", "radiografie.png", b"\x89PNG\r\n\x1a\n" + b"x" * 64, category="radiografie")
    return pid


def suite_export(res: Result) -> None:
    with Server() as s:
        c = Client(s.url).login()
        pid = _seed(c)

        anon = Client(s.url)
        res.ok("без входа копия данных не отдаётся",
               anon.get(f"/admin/patient/{pid}/export").status == 303,
               "персональные данные ушли без входа в журнал")

        r = c.get(f"/admin/patient/{pid}/export")
        res.check("выгрузка отдаётся", r.status, 200)
        left = _tmp_left(s, "dp_export_")
        res.ok("архив выгрузки не остаётся в %TEMP% сервера", not left,
               f"после выдачи осталось {left}: копия данных пациента "
               f"копилась бы у клиники с каждой выдачей")
        res.ok("отдаётся именно архивом", r.raw[:2] == b"PK",
               f"первые байты {r.raw[:8]!r}")
        res.ok("имя файла узнаваемо",
               "Export_Test" in r.header("Content-Disposition"),
               f"disposition {r.header('Content-Disposition')!r}")

        z = zipfile.ZipFile(io.BytesIO(r.raw))
        names = z.namelist()
        for want in ("CITESTE-MA.txt", "date-pacient.json", "fisa-pacient.html"):
            res.ok(f"в архиве есть {want}", want in names, f"состав: {names}")

        raw_json = z.read("date-pacient.json").decode("utf-8")
        data = json.loads(raw_json)
        res.check("профиль в выгрузке", data["pacient"]["name"], "Export Test")
        res.check("IDNP в выгрузке", data["pacient"]["idnp"], "2000000000000")
        res.check("визит в выгрузке", len(data["programari"]), 1)
        res.check("предупреждение в выгрузке", len(data["atentionari"]), 1)
        res.check("зуб в выгрузке", len(data["dinti"]), 1)
        res.check("план лечения в выгрузке", len(data["plan_tratament"]), 1)
        # деньги — тоже персональные данные: платежи входят в копию
        res.check("платёж в выгрузке", len(data["plati"]), 1)
        res.check("сумма платежа в выгрузке", data["plati"][0]["amount_mdl"], 500)
        res.ok("платёж виден и в читаемой фише",
               "Plăți (1)" in z.read("fisa-pacient.html").decode("utf-8"),
               "HTML-копия без платежей")
        res.check("документ в выгрузке", len(data["documente"]), 1)
        res.ok("история фиши не пуста", len(data["istoric"]) > 0, "летопись пуста")

        res.ok("раскладка диска клиники наружу НЕ уходит",
               "stored_path" not in raw_json,
               "в копию попал путь к файлу на компьютере клиники")

        docs = [n for n in names if n.startswith("documente/")]
        res.check("файл документа лежит в архиве", len(docs), 1)
        res.ok("содержимое файла настоящее",
               z.read(docs[0]).startswith(b"\x89PNG"), "файл пуст или подменён")
        res.check("JSON ссылается на то имя, под которым файл реально лежит",
                  data["documente"][0]["fisier_in_arhiva"], docs[0])

        page = z.read("fisa-pacient.html").decode("utf-8")
        res.ok("читаемая копия называет оператора данных", "Operator" in page,
               "в HTML не сказано, кто оператор")
        # читает копию ЧЕЛОВЕК: дата рождения на том же листе, где визиты в
        # dd.mm.yyyy, обязана быть в том же виде, а не сырым ISO из базы
        res.ok("дата рождения в копии — dd.mm.yyyy",
               "09.03.1985" in page and "1985-03-09" not in page,
               "в читаемой копии сырой ISO")
        # без имени внутри архива строку таблицы не сопоставить с папкой
        res.ok("читаемая копия называет файл в папке архива",
               docs[0] in page, f"нет {docs[0]!r} в таблице документов")
        res.ok("читаемая копия содержит сами данные",
               "Export Test" in page and "penicilină" in page,
               "в HTML нет данных пациента")
        # в базе время в UTC: без перевода в пояс клиники визит на 09:00 печатается
        # как 06:00, и по виду документа этого не понять
        want = (clinic_today() + timedelta(days=1)).strftime("%d.%m.%Y") + " 09:00"
        res.ok("время визита в местном поясе клиники, а не в UTC", want in page,
               f"нет строки {want!r} — пациенту показали чужой час")

        res.ok("выдача копии записана в летопись фиши",
               any("Copie a datelor personale" in t for t in _feed(c, pid)),
               "выдача копии не попала в историю — на проверке спросят именно её")
        res.ok("несуществующий пациент не роняет журнал",
               c.get("/admin/patient/999999/export").status == 303,
               "должно вести на список, а не отдавать пустой архив")


def suite_export_full(res: Result) -> None:
    """Полнота: копия не должна обрезаться на пределе выборки.

    У карточки предел есть и уместен — боковому предпросмотру хватает двадцати
    визитов. У выгрузки его быть не может, и это единственная проверка, которая
    отличит одно от другого: обрезанный архив выглядит совершенно рабочим.
    """
    with Server() as s:
        c = Client(s.url).login()
        c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "09:00",
                                                  "doctor": "d2", "service": "consult",
                                                  "name": "Multi Vizite", "phone": "022445566"})
        pid = _pid(c, "022445566")
        added = 1
        for i in range(2, 32):
            # день может оказаться выходным — считаем ПРИНЯТЫЕ, а не посланные,
            # иначе проверка зависит от того, на какой день недели её запустили
            if c.post_json("/api/schedule/appointments", {"date": _d(i), "time": "09:00",
                                                         "doctor": "d2", "service": "consult",
                                                         "name": "Multi Vizite",
                                                         "phone": "022445566"}).msg in ("ok", "ok_past"):
                added += 1
        res.ok("для проверки набралось больше 20 визитов", added > 20,
               f"принято только {added} — проверка ничего не докажет")

        z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
        data = json.loads(z.read("date-pacient.json"))
        res.check("в выгрузке ВСЕ визиты, а не первые 20",
                  len(data["programari"]), added)


def suite_cancel_marks(res: Result) -> None:
    """«Кто отменил и когда» и «когда закрыли» — в выгрузке (JSON и лист); обезличивание стирает первое, второе — нет."""
    with Server() as s:
        c = Client(s.url).login()
        pid = _seed(c)
        add_appt(c, _d(-3), "09:00", "Export Test", "022778899")
        add_appt(c, _d(2), "09:00", "Export Test", "022778899")
        gone = appt_id(c, _d(-3), "Export Test")
        c.post_json(f"/api/schedule/appointments/{gone}/status", {"to": "cancelled", "by": "pacient"})
        add_appt(c, _d(-1), "11:30", "Export Test", "022778899")
        fin = appt_id(c, _d(-1), "Export Test")
        c.post_json(f"/api/schedule/appointments/{fin}/status", {"to": "done"})

        r = c.get(f"/admin/patient/{pid}/export")
        z = zipfile.ZipFile(io.BytesIO(r.raw))
        row = next(v for v in json.loads(z.read("date-pacient.json"))["programari"] if v["id"] == gone)
        res.check("выгрузка: кто отменил и когда — в копии для переноса",
                  (row["status"], row["cancel_by"], bool(row["cancelled_at"])), ("cancelled", "pacient", True))
        page = z.read("fisa-pacient.html").decode("utf-8")
        res.ok("выгрузка: в листе пациенту — словами", "anulată · de pacient, " in page,
               "в листе нет «anulată · de pacient»")
        done = next(v for v in json.loads(z.read("date-pacient.json"))["programari"] if v["id"] == fin)
        res.check("выгрузка: когда закрыли — в копии для переноса", (done["status"], bool(done["done_at"])),
                  ("done", True))
        res.ok("выгрузка: в листе пациенту — «finalizată · дата и час»",
               re.search(r"finalizată · \d\d\.\d\d\.\d{4} \d\d:\d\d<", page) is not None,
               "в листе нет «finalizată · дд.мм.гггг чч:мм»")

        r = c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"})
        res.check("обезличивание прошло", r.msg, "ok_anon")
        con = sqlite3.connect(str(s.dir / "dental.db"), timeout=5)
        try:
            got = {rid: (st, by, at is not None) for rid, st, by, at in con.execute(
                "SELECT id, status, cancel_by, cancelled_at FROM appointments WHERE patient_id = ?", (int(pid),))}
            kept = con.execute("SELECT status, done_at IS NOT NULL FROM appointments WHERE id = ?", (fin,)).fetchone()
        finally:
            con.close()
        res.check("обезличивание: прежняя отмена — без «кто» и «когда»", got.get(gone), ("cancelled", None, False))
        res.check("обезличивание: время закрытия визита остаётся — это работа клиники, не человек",
                  tuple(kept), ("done", 1))
        res.check("обезличивание: будущие визиты отменены клиникой — пациенту в счёт не идут",
                  sorted(v for k, v in got.items() if k not in (gone, fin)),
                  [("cancelled", "clinica", True), ("cancelled", "clinica", True)])


def suite_erase(res: Result) -> None:
    """Право на стирание: ветку выбирает состояние фиши, не рецепция."""
    with Server() as s:
        c = Client(s.url).login()

        # --- ветка 1: контакт без лечения -> физическое удаление ---
        c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "10:00",
                                                  "doctor": "d2", "service": "consult",
                                                  "name": "Doar Contact", "phone": "022111222"})
        pid = _pid(c, "022111222")
        res.check("фиша без лечения предлагает полное удаление", _card(c, pid)["erasure"], "delete")

        r = c.post_json(f"/api/patients/{pid}/erase", {"confirm": "greșit"})
        res.check("без слова подтверждения — отказ", r.msg, "bad_erase")
        res.ok("пациент на месте после отказа",
               c.get(f"/admin/patient/{pid}").status == 200, "удалён без подтверждения")

        r = c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"})
        res.check("с подтверждением — удалён", r.msg, "ok_del")
        res.ok("фиша больше не открывается",
               c.get(f"/admin/patient/{pid}").status == 303, "фиша осталась")
        res.check("из поиска пациент исчез", _rows(c, "Doar+Contact"), [])
        res.ok("вместе с пациентом ушёл и его визит из журнала",
               "Doar Contact" not in [r["name"] for r in day_model(c, _d(1))["list"]],
               "визит-сирота остался в журнале дня")

        # --- ветка 2: пациент с лечением -> обезличивание ---
        pid2 = _seed(c)   # визит + профиль с IDNP + зуб + план + алерт + файл
        res.check("фиша с лечением предлагает только обезличивание",
                  _card(c, pid2)["erasure"], "anon")

        r = c.post_json(f"/api/patients/{pid2}/erase", {"confirm": "sterg"})
        res.check("подтверждение принимается и строчными", r.msg, "ok_anon")
        card = _card(c, pid2)
        flat = json.dumps(card, ensure_ascii=False)
        res.ok("личность стёрта с экрана фиши",
               "Export Test" not in flat and "2000000000000" not in flat
               and "022778899" not in flat,
               "имя, IDNP или телефон видны после обезличивания")
        res.check("фиша живёт под обезличенным именем", card["name"], f"Pacient anonimizat #{pid2}")
        res.ok("клиника осталась: план лечения на месте",
               "Plombă 11" in [it["procedure"] for it in card["plan"]["items"]],
               "медзаписи пропали вместе с личностью")
        res.ok("алерт остался (медицинское)",
               any("penicilină" in a["text"] for a in card["alerts"]), "алерт стёрт")

        z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid2}/export").raw))
        data = json.loads(z.read("date-pacient.json"))
        res.check("в выгрузке после стирания нет телефона",
                  data["pacient"]["phone"], None)
        res.check("нет IDNP", data["pacient"]["idnp"], None)
        res.check("ключ канала обезличен", data["pacient"]["session_key"],
                  f"anon:{pid2}")
        res.ok("событие стирания записано",
               any(e["kind"] == "erase" for e in data["istoric"]),
               "стирание не оставило следа в летописи")
        # деньги переживают обезличивание (касса клиники под номером фиши),
        # но записка платежа — свободный текст рецепции — стёрта
        res.check("платёж остался под анонимной фишей", len(data["plati"]), 1)
        res.check("сумма платежа цела", data["plati"][0]["amount_mdl"], 500)
        res.check("записка платежа стёрта", data["plati"][0]["note"], "")

        # --- ветка 3: платёж БЕЗ лечения тоже запирает полное удаление ---
        # (вычеркнуть деньги = переписать кассу задним числом)
        c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "11:00",
                                                  "doctor": "d3", "service": "consult",
                                                  "name": "Doar Plata", "phone": "022555777"})
        pid3 = _pid(c, "022555777")
        c.post_json(f"/api/patients/{pid3}/payments", {"amount": "300", "method": "card"})
        res.check("фиша с платежом предлагает только обезличивание",
                  _card(c, pid3)["erasure"], "anon")

        # обезличенный скрыт из списков, как архивный
        live = [r["name"] for r in _rows(c)]
        res.ok("обезличенный не показывается в живом списке",
               live and f"Pacient anonimizat #{pid2}" not in live,
               f"обезличенный висит в списке: {live}")


def _scan_marker(work: pathlib.Path, needles: tuple[str, ...]) -> list[str]:
    """Где маркер пережил стирание: ВСЕ таблицы базы (по sqlite_master) плюс
    имена файлов пациентов на диске. Тест-сторона читает базу сырым sqlite3
    (как test_migrate): сервер уже погашен, шифрования в тестах нет."""
    found: list[str] = []
    con = sqlite3.connect(str(work / "dental.db"))
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            for row in con.execute(f'SELECT * FROM "{t}"'):
                blob = " · ".join(str(v) for v in row)
                for n in needles:
                    if n in blob:
                        found.append(f"{t}: {blob[:150]}")
    finally:
        con.close()
    files = work / "files"
    if files.exists():
        for p in files.rglob("*"):
            for n in needles:
                if n in p.name:
                    found.append(f"файл: {p}")
    return found


# маркер-«личность»: буквы вне hex-алфавита, чтобы случайные совпадения с
# отпечатками/токенами были невозможны; телефон длинный по той же причине
_MARK = "Zqmarcaj"
_MARK_PHONE = "07100230045"


def suite_erase_marker(res: Result) -> None:
    """Стирание по маркеру: после обезличивания маркера нет ни в одной таблице (летопись тоже) и ни в имени файла."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_test_"))
    try:
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "09:00",
                                                      "doctor": "d2", "service": "consult",
                                                      "name": f"Ion {_MARK}",
                                                      "phone": _MARK_PHONE})
            pid = _pid(c, _MARK_PHONE)
            c.post_json(f"/api/patients/{pid}/profile", {"name": f"Ion {_MARK}",
                                                        "phone": _MARK_PHONE,
                                                        "email": f"{_MARK}@exemplu.md",
                                                        "address": f"str. {_MARK} 7",
                                                        "notes": f"vecin cu {_MARK}"})
            # комментарий визита — свободный текст рецепции
            aid = appt_id(c, _d(1))
            c.post_json(f"/api/schedule/appointments/{aid}/comment", {"comment": f"vine cu {_MARK}"})
            # платёж с заметкой: note дублируется летописью («… — {note}»)
            c.post_json(f"/api/patients/{pid}/payments", {"amount": "500", "method": "numerar",
                                                         "note": f"transfer de la {_MARK}"})
            # медзаписи БЕЗ маркера — держат фишу в ветке обезличивания
            c.post_json(f"/api/patients/{pid}/teeth/11", {"state": "carie",
                                                         "note": "carie distală",
                                                         "doctor": "d2", "surfaces": []})
            c.post_json(f"/api/patients/{pid}/plan", {"procedure": "Plombă 11", "tooth": "11",
                                                     "price": "800"})
            c.post_json(f"/api/patients/{pid}/anamneza", {"flags": ["diabet"]})
            # документ с маркером в ИМЕНИ (содержимое — снимок, остаётся)
            c.post_file(f"/api/patients/{pid}/documents", "file", f"radiografie-{_MARK}.png", b"\x89PNG\r\n\x1a\n" + b"x" * 64, category="radiografie")
            r = c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"})
            res.check("фиша с лечением обезличена", r.msg, "ok_anon")
            res.ok("клиника уцелела: план на месте",
                   "Plombă 11" in [it["procedure"] for it in _card(c, pid)["plan"]["items"]],
                   "медзаписи пропали вместе с личностью")
        found = _scan_marker(work, (_MARK, _MARK_PHONE))
        res.ok("маркер не пережил обезличивание нигде",
               not found, f"уцелевшие следы: {found}")
    finally:
        _rmtree_settled(work)


def suite_erase_marker_delete(res: Result) -> None:
    """То же для ветки физического удаления: контакт без лечения, но с
    комментарием визита и заметками — после «șters definitiv» маркер не должен
    находиться ни в одной таблице (включая летопись и журнал доступа)."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_test_"))
    try:
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "10:00",
                                                      "doctor": "d3", "service": "consult",
                                                      "name": f"Doar {_MARK}",
                                                      "phone": _MARK_PHONE})
            pid = _pid(c, _MARK_PHONE)
            c.post_json(f"/api/patients/{pid}/profile", {"name": f"Doar {_MARK}",
                                                        "phone": _MARK_PHONE,
                                                        "notes": f"ruda lui {_MARK}"})
            aid = appt_id(c, _d(1))
            c.post_json(f"/api/schedule/appointments/{aid}/comment", {"comment": f"suna {_MARK}"})
            r = c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"})
            res.check("контакт без лечения удалён физически", r.msg, "ok_del")
        found = _scan_marker(work, (_MARK, _MARK_PHONE))
        res.ok("после полного удаления маркера нет нигде",
               not found, f"уцелевшие следы: {found}")
    finally:
        _rmtree_settled(work)


_BACK = "Popescu Revenit"


def _doors(pid: str, aid: int, tid: int, item: int, exam: int, lab: int, oid: int, stock: int) -> list:
    """Двери, которые пишут в визит и фишу пациента: (слово, адрес, тело) — текст всюду `_BACK`."""
    card, appt = f"/api/patients/{pid}", f"/api/schedule/appointments/{aid}"
    tooth = {"state": "carie", "note": _BACK, "doctor": "d2", "surfaces": []}
    return [
        ("комментарий визита", f"{appt}/comment", {"comment": _BACK}),
        ("дневник визита", f"/api/visits/{tid}", {"acuze": _BACK, "done": []}),
        ("предупреждение", f"{card}/alerts", {"kind": "allergy", "text": _BACK}),
        ("анамнез", f"{card}/anamneza", {"flags": [], "alergii": _BACK}),
        ("прикус", f"{card}/ocluzie", {"angle_dr": "I"}),
        ("позиция плана", f"{card}/plan", {"procedure": _BACK, "tooth": "12", "price": "1"}),
        ("правка плана", f"{card}/plan/{item}/edit", {"procedure": _BACK}),
        ("отказ от плана", f"{card}/plan/{item}/status", {"to": "refuzat", "motiv": _BACK}),
        ("платёж", f"{card}/payments", {"amount": "5", "method": "numerar", "note": _BACK}),
        ("зуб", f"{card}/teeth/12", tooth),
        ("мост", f"{card}/bridges", {"teeth": [[47, "stalp"], [46, "corp"], [45, "stalp"]], "material_alt": _BACK,
                                     "material": _BACK, "doctor": "d2"}),
        ("лист пародонта", f"{card}/perio/exams", {}),
        ("пародонт", f"{card}/perio/{exam}", {"teeth": {}, "note": _BACK, "doctor": ""}),
        ("заказ в лабораторию", "/api/lab/order", {"pid": int(pid), "lab_id": lab, "doctor_id": "d2", "note": _BACK,
                                                 "items": [{"work": "Coroană", "teeth": [26]}]}),
        ("правка заказа", f"/api/lab/order/{oid}", {"note": _BACK}),
        ("расход материала", "/api/stock/out", {"item_id": stock, "qty_milli": 1000, "reason": "pacient",
                                               "pid": int(pid), "note": _BACK}),
        ("запись из фиши", f"{card}/appoint", {"date": _d(3), "time": "10:00", "doctor": "d2", "service": "consult"}),
        ("медик курант", f"{card}/doctor", {"doctor": "Dr. Activ Doi"}),
        ("маркетинг", f"{card}/mkt", {"ok": True}),
        ("без SMS", f"{card}/sms-off", {"on": True}),
        ("из архива", f"{card}/archive", {"on": False}),
        ("профиль", f"{card}/profile", {"name": _BACK, "phone": "022778899", "notes": _BACK}),
    ]


def suite_erased_closed(res: Result) -> None:
    """Обезличенной фише не дописывают ничего: имя, стёртое по закону 195, вернулось бы текстом."""
    with Server() as s:
        c = Client(s.url).login()
        db_ = lambda sql, *a: _db_rows(s, sql, *a)  # noqa: E731
        lab = json.loads(c.post_json("/api/settings/lab/item", {"name": "Lab Test"}).body)["data"]["id"]
        c.post_json("/api/stock/item", {"name": "Ac", "unit": "buc", "category": "alt"})
        stock = db_("SELECT id FROM stock_items")
        if not res.ok("якорь: материал склада заведён", len(stock) == 1, repr(stock)):
            return

        def person(name: str, phone: str, hh: str) -> tuple[str, list]:
            add_appt(c, _d(-1), hh, name, phone)
            aid = appt_id(c, _d(-1), name)
            pid = _pid(c, phone)
            c.post_json(f"/api/patients/{pid}/plan", {"procedure": "Plombă", "tooth": "11", "price": "100"})
            c.post_json(f"/api/patients/{pid}/perio/exams", {})
            c.post_json("/api/lab/order", {"pid": int(pid), "lab_id": lab, "doctor_id": "d2",
                                           "items": [{"work": "Coroană", "teeth": [26]}]})
            one = lambda t: db_(f"SELECT id FROM {t} WHERE patient_id = ? ORDER BY id", int(pid))[0][0]  # noqa: E731
            return pid, _doors(pid, aid, aid, one("plan_items"), one("perio_exams"), lab, one("lab_orders"), stock[0][0])

        live, doors = person("Pacient Viu", "022778801", "09:00")
        refused = [(w, r.status, r.msg) for w, url, body in doors if (r := c.post_json(url, body)).status != 200]
        res.check("якорь: живому пациенту каждая дверь пишет", refused, [])

        pid, doors = person("Popescu Ion", "022778802", "11:00")
        oid = db_("SELECT id FROM lab_orders WHERE patient_id = ?", int(pid))[0][0]
        done = []
        for proc in ("Obturație", "Detartraj"):
            c.post_json(f"/api/patients/{pid}/plan", {"procedure": proc, "tooth": "", "price": "1"})
            done.append(db_("SELECT max(id) FROM plan_items")[0][0])
            for to in ("in_lucru", "finalizat"):
                c.post_json(f"/api/patients/{pid}/plan/{done[-1]}/status", {"to": to})
        lines = {"lines": [{"item_id": stock[0][0], "qty_milli": 1000, "lot": _BACK}]}
        c.post_json(f"/api/stock/plan/{done[0]}/consume", {"lines": [{**lines["lines"][0], "lot": "L1"}]})
        c.post_json("/api/stock/out", {"item_id": stock[0][0], "qty_milli": 1000, "reason": "pacient", "pid": int(pid)})
        c.post_json(f"/api/patients/{pid}/alerts", {"kind": "allergy", "text": _BACK})
        alert = db_("SELECT id FROM patient_alerts WHERE patient_id = ?", int(pid))[0][0]
        spent = db_("SELECT id FROM stock_moves WHERE patient_id = ? AND source = 'manual'", int(pid))
        res.check("якорь: списания и предупреждение до стирания заведены", (len(spent), db_(
            "SELECT count(*) FROM stock_moves WHERE plan_item_id = ?", done[0])[0][0]), (1, 1))
        res.check("якорь: пациент обезличен", c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"}).msg, "ok_anon")
        before = db_("SELECT name, phone, session_key, archived, notes FROM patients WHERE id = ?", int(pid))
        for word, url, body in doors:
            r = c.post_json(url, body)
            res.check(f"обезличенному отказ: {word}", (r.status, r.msg), (409, "pat_erased"))
        r = c.post_file(f"/api/patients/{pid}/documents", "file", f"{_BACK}.png", b"\x89PNG\r\n\x1a\n" + b"x" * 64,
                        category="radiografie")
        res.check("обезличенному отказ: документ", (r.status, r.msg), (409, "pat_erased"))
        r = c.post_json(f"/api/stock/plan/{done[1]}/consume", lines)
        res.check("обезличенному отказ: материалы по карте", (r.status, r.msg), (409, "pat_erased"))
        # заказ и склад живут дальше: шаг проходит, а его текст не хранится
        for word, url, body in (
                ("заказ получен", f"/api/lab/order/{oid}/step", {"to": "primit", "note": _BACK}),
                ("переделка", f"/api/lab/order/{oid}/refacere", {"cause": "alta", "payer": "laborator", "note": _BACK}),
                ("заказ отменён", f"/api/lab/order/{oid}/cancel", {"why": _BACK}),
                ("расход отменён", f"/api/stock/move/{spent[0][0]}/undo", {"why": _BACK}),
                ("материалы по карте возвращены", f"/api/stock/plan/{done[0]}/undo", {"why": _BACK}),
                ("предупреждение убрано", f"/api/patients/{pid}/alerts/{alert}/delete", {})):
            r = c.post_json(url, body)
            res.check(f"обезличенный: {word}", (r.status, r.msg), (200, r.msg))
        res.check("текст шагов не сохранён", [q for q in (
            "SELECT note FROM lab_events", "SELECT note || why || lot FROM stock_moves WHERE patient_id = " + pid)
            if any(_BACK in (x[0] or "") for x in db_(q))], [])
        res.check("фиша осталась обезличенной",
                  db_("SELECT name, phone, session_key, archived, notes FROM patients WHERE id = ?", int(pid)), before)
        res.check("ни строки летописи с именем", db_("SELECT text FROM activity WHERE patient_id = ? AND text LIKE ?",
                                                     int(pid), f"%{_BACK}%"), [])
        visit = json.loads(c.get(doors[1][1]).body)["data"]
        res.check("страница визита открыта только на чтение и говорит почему",
                  (visit["editable"], "au fost șterse" in visit["note"]), (False, True))
        item = db_("SELECT id FROM plan_items WHERE patient_id = ?", int(pid))[0][0]
        res.ok("убрать лишнее и выгрузить копию можно",
               c.post_json(f"/api/patients/{pid}/plan/{item}/delete", {}).status == 200
               and c.get(f"/admin/patient/{pid}/export").raw[:2] == b"PK", "удаление или выгрузка закрыты")


_ROBOTS_CODE = """
import asyncio, json, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, %r)
from app import db
from app import engine as eng
from app.core import book
from app.modules.patients import pimport
from app.modules.schedule import plink, waitlist
from app.core import plink_loop


async def main():
    await db.init()
    pid, past, ahead = %d, %d, %d
    start = book.wall(datetime.now(eng.TZ).date() + timedelta(days=2), datetime(2000, 1, 1, 13).time())
    out = {}
    out["import_visit"] = (await book.book_visit(pid, "d2", start, "consult", comment="Popescu Ion")).code
    rec = {"match": {"id": pid}, "idnp": "2000000000001", "email": "ion@popescu.md", "birth_date": "1980-01-02"}
    out["import_fill"] = await pimport.fill(rec)
    plink_loop.allowed = lambda: True
    a = await db.appointment_brief(past)
    at = datetime.now(timezone.utc)
    out["links"] = len(await db._fetch("SELECT 1 FROM sms_links WHERE patient_id = ?", pid))
    out["answer"] = await plink.apply({"appt_id": ahead, "starts_key": plink_loop.starts_key(
        (await db.appointment_brief(ahead))["starts_at"])}, "yes", at)
    oid = await db.offer_add("d2", eng.DOCTORS["d2"], None, start, 30, "cancel")
    out["auto_move"] = await waitlist.move(oid, ahead, "auto")
    await db.set_birth_year(pid, 1980)
    out["sms"] = [await db.sms_log_sent(pid, "recall", "37322778902", "Popescu Ion", 1, "late-recall", 7),
                  await db.sms_enqueue(past, pid, "day", "37322778902", "Popescu Ion", 1, "late-day", at),
                  len(await db._fetch("SELECT 1 FROM sms_log WHERE patient_id = ?", pid))]
    out["phone"] = (await db.patients_by_phone_keys([db.phone_key("022778902")]), await db._patient_ids_by_digits("022778902"))
    out["pick"] = [r["id"] for r in await db.pick_rows([pid])]
    out["google"] = [r["id"] for r in await db._fetch("SELECT id FROM patients WHERE archived = 0") if r["id"] == pid]
    print(json.dumps(out, default=str))
    await db.close()

asyncio.run(main())
"""


def suite_erased_robots(res: Result) -> None:
    """Двери без человека: импорт, Google, ответ ссылкой, заявка и автоперенос стёртую фишу не пишут и не находят."""
    with Server() as s:
        c = Client(s.url).login()
        phone = "022778902"
        add_appt(c, _d(-1), "11:00", "Popescu Ion", phone)
        add_appt(c, _d(5), "11:00", "Popescu Ion", phone)
        pid = _pid(c, phone)
        past, ahead = appt_id(c, _d(-1), "Popescu Ion"), appt_id(c, _d(5), "Popescu Ion")
        c.post_json(f"/api/patients/{pid}/teeth/11", {"state": "carie", "note": "", "doctor": "d2", "surfaces": []})
        if not res.check("якорь: пациент обезличен", c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"}).msg,
                         "ok_anon"):
            return
        look = lambda: [_db_rows(s, q, int(pid)) for q in (  # noqa: E731
            "SELECT * FROM patients WHERE id = ?", "SELECT * FROM appointments WHERE patient_id = ? ORDER BY id",
            "SELECT * FROM activity WHERE patient_id = ?",
            "SELECT * FROM appt_calls WHERE appointment_id IN (SELECT id FROM appointments WHERE patient_id = ?)")]
        before = look()
        p = subprocess.run([str(PYTHON), "-c", _ROBOTS_CODE % (str(BOT), int(pid), past, ahead)], cwd=str(BOT), text=True,
                           capture_output=True, encoding="utf-8", timeout=60,
                           env={**os.environ, "DATABASE_URL": f"sqlite:///{s.dir / 'dental.db'}", "CLINIC_CONFIG": str(s.clinic)})
        if p.returncode:
            raise AssertionError(p.stderr[-600:])
        got = json.loads(p.stdout.strip().splitlines()[-1])
        res.check("импорт и Google: визит в стёртую фишу не ставится", got["import_visit"], "pick_gone")
        res.check("импорт: пустые поля не дописываются", got["import_fill"], False)
        res.check("ответ ссылкой: кодов нет, поздний ответ не применяется", (got["links"], got["answer"]), (0, False))
        res.ok("автоперенос: отказ", got["auto_move"] != "ok_wl_move", repr(got["auto_move"]))
        res.check("по прежнему номеру, в окне записи и у Google её нет", (got["phone"], got["pick"], got["google"]),
                  ([{}, []], [], []))
        res.check("SMS, ушедшая во время стирания, номера не возвращает", got["sms"], [None, False, 0])
        res.check("фиша, визиты, летопись и отметки звонка те же", look(), before)
        cmd = lambda aid, what, body: c.post_json(f"/api/schedule/appointments/{aid}/{what}", body)  # noqa: E731
        r = cmd(ahead, "status", {"to": "confirmed"})
        res.check("отменённый стиранием будущий визит не возвращают", (r.status, r.msg), (409, "pat_erased"))
        r = cmd(past, "move", {"date": _d(6), "time": "15:00", "doctor": "d2"})
        res.check("прошлый визит на будущий день не переносят", (r.status, r.msg), (409, "pat_erased"))
        res.check("визиты те же", look()[1], before[1])
        r = cmd(past, "status", {"to": "cancelled", "by": "pacient"})
        res.check("исход прошлого визита правят, но не «отменил пациент»", (r.status, _db_rows(
            s, "SELECT status, cancel_by FROM appointments WHERE id = ?", past)), (200, [("cancelled", "clinica")]))
        res.check("и возвращают", cmd(past, "status", {"to": "confirmed"}).status, 200)
        add_appt(c, _d(6), "11:00", "Popescu Ion", phone)
        res.ok("тот же человек с тем же номером — новая фиша", _pid(c, phone) != pid)


_RACE_CODE = """
import asyncio, json, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, %r)
from app import db
from app.core import sms as wire, sms_loop


async def main():
    await db.init()
    (first, a1), (second, a2) = %s
    now, out, sent = datetime.now(timezone.utc), {}, []
    loop = asyncio.get_running_loop()
    eid = await db.perio_new(second)

    def send(base, token, phone, text, kind, idem, *a, **kw):
        # обоих стирают, пока уходит первая SMS прохода
        if not sent:
            for pid in (first, second):
                asyncio.run_coroutine_threadsafe(db.anonymize_patient(pid), loop).result(20)
        sent.append(phone)
        return wire.OK, {"id": 7, "segments": 1}

    wire.send = send
    sms_loop.target = lambda: ("http://x", "t")
    sms_loop.recall_on = lambda: True
    sms_loop.plan.awake = lambda *a: True
    for pid, aid, phone in ((first, a1, "37322778911"), (second, a2, "37322778912")):
        start = sms_loop._starts_key((await db.appointment_brief(aid))["starts_at"])
        key = sms_loop.plan.idem(aid, "day_before", start)
        await db.sms_enqueue(aid, pid, "day_before", phone, "Popescu", 1, key, now + timedelta(days=1))
    out["queued"] = len(await db.sms_queue())
    await sms_loop._send_queued("http://x", "t", now)
    out["one"] = await sms_loop._send_one(second, "offer", "022778912", "Popescu", "k-1", "Loc")
    out["recall"] = (await sms_loop.send_recall(second, "consult", a2, "022778912", "ro", "Consult"))[0] == wire.OK
    out["sent"] = sent
    out["late"] = [await db.set_tooth(second, 12, "carie", "Popescu"), await db.set_teeth(second, [
                       {"tooth": 13, "state": "carie", "note": "Popescu", "doctor": "", "surfaces": None, "sfmap": None,
                        "state0": None, "marks": None,
                        "base": {"state": "ok", "sfst": {}, "marks": [], "doctor": "", "note": ""}}]),
                   await db.add_bridge(second, [(24, "stalp"), (25, "corp"), (26, "stalp")], "Popescu"),
                   await db.perio_save(second, eid, [], set(), note="Popescu"),
                   await db.add_document(second, "popescu.pdf", "x", 1, "application/pdf"),
                   await db.plink_add("cod00001", "confirm", a2, second, "x", now)]
    print(json.dumps(out, default=str))


async def run():
    try:
        await main()
    finally:
        await db.close()

asyncio.run(run())
"""


def suite_erased_race(res: Result) -> None:
    """Начатое до стирания: SMS прохода не уходит, зуб, мост, осмотр, файл и ссылка в фишу не ложатся."""
    with Server() as s:
        c = Client(s.url).login()
        who = []
        for name, phone, hh in (("Popescu Ion", "022778911", "11:00"), ("Popescu Ana", "022778912", "12:00")):
            add_appt(c, _d(3), hh, name, phone)
            who.append((int(_pid(c, phone)), appt_id(c, _d(3), name)))
        p = subprocess.run([str(PYTHON), "-c", _RACE_CODE % (str(BOT), who)], cwd=str(BOT), text=True,
                           capture_output=True, encoding="utf-8", timeout=60,
                           env={**os.environ, "DATABASE_URL": f"sqlite:///{s.dir / 'dental.db'}", "CLINIC_CONFIG": str(s.clinic)})
        if p.returncode:
            raise AssertionError(p.stderr[-500:])
        got = json.loads(p.stdout.strip().splitlines()[-1])
        if not res.check("якорь: в очереди были обе SMS", got["queued"], 2):
            return
        res.check("после стирания ушла только та, что уже была в пути", got["sent"], ["37322778911"])
        res.check("предложение места и рехемарь — отказ до отправки", (got["one"], got["recall"]), ("fail", False))
        res.check("зуб, зубы пачкой, мост, осмотр, файл, ссылка — отказ", got["late"],
                  [False, "erased", "erased", None, False, False])
        for t in ("teeth", "bridges", "documents", "sms_links", "sms_log", "activity"):
            res.check(f"в {t} ничего не вернулось",
                      _db_rows(s, f"SELECT * FROM {t} WHERE patient_id IN (?, ?)", *(pid for pid, _ in who)), [])


def _db_rows(s: Server, sql: str, *args) -> list:
    con = sqlite3.connect(str(s.dir / "dental.db"), timeout=5)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def suite_erase_call_marks(res: Result) -> None:
    """Отметка звонка-подтверждения (`appt_calls`, «De confirmat — sunați»)
    висит на ЗАПИСИ, а не на пациенте: общий шаблон «WHERE patient_id» её не
    видит. Внешний ключ на `appointments` при этом настоящий — с включённым
    `foreign_keys` полное удаление контакта, которому позвонили, упиралось бы
    в него, без включённого оставляло бы отметки-сироты. И выдать копию без
    них нельзя: «кто, когда и что ответил» — обработка его данных."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_test_"))
    try:
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            # --- контакт без лечения: запись на завтра, ему позвонили ---
            add_appt(c, _d(1), "10:00", "Doar Sunat", "022600700", doctor="d3")
            pid = _pid(c, "022600700")
            aid = appt_id(c, _d(1), "Doar Sunat")
            r = c.post_json(f"/api/schedule/desk/call/{aid}", {"result": "ok"})
            res.check("отметка звонка принята", r.status, 200)
            res.check("звонок — не лечение: фиша предлагает полное удаление",
                      _card(c, pid)["erasure"], "delete")

            z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
            data = json.loads(z.read("date-pacient.json"))
            res.check("в копии есть отметка звонка",
                      [(m["appointment_id"], m["result"]) for m in data.get("confirmari_telefonice", [])],
                      [(aid, "ok")])
            page = z.read("fisa-pacient.html").decode("utf-8")
            res.ok("и в читаемой копии — словом, а не кодом",
                   "Confirmări telefonice" in page and "<td>confirmat</td>" in page,
                   "раздела звонков нет или результат показан кодом")

            r = c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"})
            res.check("контакт, которому позвонили, удаляется физически",
                      (r.status, r.msg), (200, "ok_del"))
            res.check("из поиска он исчез", _rows(c, "Doar+Sunat"), [])

            # --- пациент с лечением: обезличивание оставляет отметку под номером ---
            add_appt(c, _d(1), "11:00", "Sunat Tratat", "022600701", doctor="d3")
            pid2 = _pid(c, "022600701")
            aid2 = appt_id(c, _d(1), "Sunat Tratat")
            c.post_json(f"/api/schedule/desk/call/{aid2}", {"result": "noanswer"})
            c.post_json(f"/api/patients/{pid2}/teeth/11", {"state": "carie", "note": "",
                                                          "doctor": "d3", "surfaces": []})
            r = c.post_json(f"/api/patients/{pid2}/erase", {"confirm": "STERG"})
            res.check("фиша с лечением обезличена", r.msg, "ok_anon")
            z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid2}/export").raw))
            data = json.loads(z.read("date-pacient.json"))
            res.check("у обезличенного отметка звонка в копии осталась",
                      [(m["appointment_id"], m["result"]) for m in data.get("confirmari_telefonice", [])],
                      [(aid2, "noanswer")])
        con = sqlite3.connect(str(work / "dental.db"))
        try:
            left = sorted(r_[0] for r_ in con.execute("SELECT appointment_id FROM appt_calls"))
            orphans = con.execute("SELECT COUNT(*) FROM appt_calls WHERE appointment_id "
                                  "NOT IN (SELECT id FROM appointments)").fetchone()[0]
        finally:
            con.close()
        res.check("в базе осталась только отметка обезличенного", left, [aid2])
        res.check("отметок-сирот нет", orphans, 0)
    finally:
        _rmtree_settled(work)


# Таблицы, которые ссылаются на запись пациента, но стираются НЕ удалением
# строк: событие календаря принадлежит календарю клиники, у него гасится
# текст и связь (`db.gcal._gcal_erase_sql`).
_ERASE_BY_OTHER = {"gcal_events": "_gcal_erase_sql"}


def suite_erase_schema(res: Result) -> None:
    """Сторож состава стирания по СХЕМЕ живой базы: каждая таблица с внешним
    ключом на пациента — в `_PATIENT_CHILD_TABLES`, каждая с ключом на такую
    таблицу и без своего `patient_id` — во внуках. Новая таблица без строки в
    списке краснеет здесь, а не через месяц у клиники с «FOREIGN KEY constraint
    failed» на кнопке «Șterge»."""
    sys.path.insert(0, str(BOT))
    from app import db as appdb
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_test_"))
    try:
        with Server(dir_=work):
            pass
        con = sqlite3.connect(str(work / "dental.db"))
        try:
            tables = [r_[0] for r_ in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            # колонка → таблица, на которую она ссылается
            fk_cols = {t: {r_[3]: r_[2] for r_ in con.execute(f'PRAGMA foreign_key_list("{t}")')}
                       for t in tables}
            fks = {t: set(v.values()) for t, v in fk_cols.items()}
            cols = {t: {r_[1] for r_ in con.execute(f'PRAGMA table_info("{t}")')} for t in tables}
        finally:
            con.close()
        res.ok("схема прочитана: ключи на пациента нашлись",
               sum("patients" in v for v in fks.values()) >= 10, f"ключи: {fks}")
        child = set(appdb._PATIENT_CHILD_TABLES)
        grand = {g[0]: g for g in appdb._PATIENT_GRAND_CHILDREN}
        miss_child = sorted(t for t, ref in fks.items() if "patients" in ref and t not in child)
        res.ok("каждая таблица с ключом на пациента — в _PATIENT_CHILD_TABLES",
               not miss_child, f"нет в списке стирания: {miss_child}")
        miss_grand = sorted(
            t for t, ref in fks.items()
            if ref & child and "patient_id" not in cols[t]
            and t not in grand and t not in _ERASE_BY_OTHER)
        res.ok("каждая таблица с ключом на запись пациента — во внуках",
               not miss_grand, f"нет в _PATIENT_GRAND_CHILDREN: {miss_grand}")
        wrong = sorted(t for t, (_, key, parent) in grand.items()
                       if parent not in child or fk_cols.get(t, {}).get(key) != parent)
        res.ok("колонка внука — внешний ключ на родителя из списка", not wrong,
               f"битые строки внуков: {wrong}")
        # внуки и дети стираются ДО родителя: иначе внешний ключ откажет
        order = list(appdb._PATIENT_CHILD_TABLES)
        late = sorted(t for t in child if t in fks and set(order[:order.index(t)]) & fks[t])
        res.ok("ребёнок стоит раньше таблицы, на которую ссылается", not late,
               f"удаляются позже родителя: {late}")
    finally:
        _rmtree_settled(work)


def suite_access_log(res: Result) -> None:
    """Журнал доступа: просмотры пишутся, но ленту фиши не засоряют."""
    with Server() as s:
        c = Client(s.url).login()
        pid = _seed(c)
        _card(c, pid)                              # ещё один просмотр

        card = _card(c, pid)
        res.ok("лента фиши БЕЗ строк «Fișa deschisă»",
               not any(a["text"] == "Fișa deschisă" for a in card["activity"]["items"]),
               "просмотры засоряют ленту — рецепция откроет карту 30 раз в день")

        z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
        data = json.loads(z.read("date-pacient.json"))
        views = [e for e in data["istoric"] if e["kind"] == "view"]
        res.ok("а в выгрузке просмотры ЕСТЬ", len(views) >= 2,
               f"просмотров в копии {len(views)} — журнал доступа не пишется")

        # просмотр документа — отдельное событие
        doc_id = data["documente"][0]["id"]
        c.get(f"/admin/doc/{doc_id}")
        z2 = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
        data2 = json.loads(z2.read("date-pacient.json"))
        res.ok("открытие документа записано",
               any(e["kind"] == "doc_view" for e in data2["istoric"]),
               "скачивание снимка не оставило следа")

        # журнал обязан ПОКАЗЫВАТЬСЯ, а не только писаться: «программа ведёт
        # журнал доступа» без экрана — заявление, которое нечем предъявить
        # (переключатель ленты на экране держит клиент — PatientCardScreen.test)
        acts = [a["text"] for a in _card(c, pid, views=True)["activity"]["items"]]
        res.ok("?views=1 показывает просмотры фиши", "Fișa deschisă" in acts,
               "журнал доступа не виден даже по клику")
        res.ok("и просмотры документов", any(t.startswith("Document deschis") for t in acts),
               "открытия документов не видны в журнале")


def suite_acord(res: Result) -> None:
    """«Informare și acord» из фиши: пустое поле — ВИДИМЫЙ жёлтый пропуск, генерация листа — строка летописи."""
    with Server() as s:
        c = Client(s.url).login()
        c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "10:00",
                                                  "doctor": "d2", "service": "consult",
                                                  "name": "Acord Test", "phone": "022556677"})
        pid = _pid(c, "022556677")
        # профиль с IDNP и адресом, но БЕЗ даты рождения — она должна
        # напечататься жёлтым пропуском
        c.post_json(f"/api/patients/{pid}/profile", {"name": "Acord Test",
                                                    "phone": "022556677",
                                                    "idnp": "2011111111111",
                                                    "address": "str. Acord 5"})

        anon = Client(s.url)
        res.ok("без входа формуляр не отдаётся",
               anon.get(f"/admin/patient/{pid}/acord").status == 303,
               "лист с персональными данными ушёл без входа")

        r = c.get(f"/admin/patient/{pid}/acord")
        res.check("формуляр отдаётся", r.status, 200)
        for want in ("Acord Test", "2011111111111", "str. Acord 5",
                     "Clinica Test", "nr. 195/2024"):
            res.ok(f"в формуляре есть {want!r}", want in r.body,
                   "автозаполнение потеряло поле")
        res.ok("пустая дата рождения — видимый жёлтый пропуск",
               "class='fill'" in r.body, "незаполненное поле не видно на бумаге")
        res.ok("основание — договор и закон, не согласие",
               "contractului de servicii medicale" in r.body
               and "obligație legală" in r.body,
               "формуляр строит лечение на отзываемом согласии")
        res.ok("согласия-галочки только про необязательное",
               "marketing" in r.body, "нет блока опциональных согласий")

        for lang, said, nr in (("ro", ("Declar că am primit", "Semnătura pacientului", "Pentru pacient minor", "marketing", "fotografiile"), "Fișa nr. "),
                               ("ru", ("Заявляю, что", "Подпись пациента", "Для несовершеннолетнего", "маркетинг", "фотографии"), "Карта № ")):
            page = c.get(f"/admin/patient/{pid}/acord?lang={lang}").body
            block, _, foot = page.partition('<div class="semnat">')[2].partition('<p class="foot">')
            res.ok(f"формуляр ({lang}): заявление, подпись, представитель и согласия — один блок, неделимый на печати",
                   ".semnat{break-inside:avoid}" in page and [w for w in said if w not in block] == [], block)
            res.ok(f"формуляр ({lang}): в нижней строке — номер фиши и имя пациента",
                   foot.startswith(nr) and foot.split(" · ")[1] == "Acord Test", foot[:200])

        res.ok("формуляр есть среди бланков фиши (ссылка на лист)",
               "acord" in [f["sheet"] for f in _card(c, pid)["forms"]],
               "к формуляру нет пути с фиши")
        res.ok("генерация формуляра оставила след в летописи",
               any("Formular «Informare și acord»" in t for t in _feed(c, pid)),
               "выдача листа не записана")

        # заполненная дата рождения печатается ТЕМ ЖЕ форматом, что дата
        # подписи внизу листа: два формата на одном подписываемом бланке
        c.post_json(f"/api/patients/{pid}/profile", {"name": "Acord Test",
                                                    "phone": "022556677",
                                                    "idnp": "2011111111111",
                                                    "address": "str. Acord 5",
                                                    "birth_date": "1990-05-06"})
        b = c.get(f"/admin/patient/{pid}/acord").body
        res.ok("дата рождения на формуляре — dd.mm.yyyy",
               "06.05.1990" in b and "1990-05-06" not in b,
               "в шапке формуляра сырой ISO из базы")

        # Оператор данных — ЮРЛИЦО: до заполнения IDNO — жёлтый пропуск под штамп, после — цифры
        # из настроек, так же на 043/e и acord к плану; пустое юрлицо = имя
        res.ok("без IDNO в профиле — жёлтый пропуск «IDNO»",
               "«IDNO»" in b and "class='fill'>«IDNO»" in b, "пропуска IDNO нет")
        r = c.post_json("/api/settings/clinic",
                        {"name": "Clinica Test", "phone": "+373 60 000 000",
                         "address": {"ro": "str. Test 1, Cahul", "ru": ""},
                         "legal_name": "Dent Art SRL", "idno": "1003 6000 12345"})
        res.check("юрлицо и IDNO сохраняются (пробелы в IDNO срезаны)",
                  json.loads(r.body)["data"]["idno"], "1003600012345")
        for path, what in ((f"/admin/patient/{pid}/acord", "acord 195"),
                           (f"/admin/patient/{pid}/fisa043", "043/e"),
                           (f"/admin/patient/{pid}/plan-acord", "acord informat")):
            page = c.get(path).body
            res.ok(f"{what}: IDNO из настроек, пропуска нет",
                   "1003600012345" in page and "«IDNO»" not in page,
                   f"{what} не взял IDNO из профиля")
            res.ok(f"{what}: юрлицо с вывесочным именем рядом",
                   "Dent Art SRL" in page and "(Clinica Test)" in page,
                   f"{what} не называет юрлицо")
        # смета — не бланк: юрлицо и IDNO одной строкой под вывесочным именем,
        # а данных пациента сверх имени и номера фиши на ней нет
        page = c.get(f"/admin/patient/{pid}/deviz").body
        res.ok("deviz: юрлицо и IDNO из настроек",
               "Dent Art SRL · IDNO 1003600012345" in page and "Clinica Test" in page,
               "смета не называет юрлицо")
        res.ok("deviz: ни IDNP, ни адреса пациента",
               "2011111111111" not in page and "str. Acord 5" not in page,
               "смета, которую уносят домой, несёт лишние данные")
        r = c.post_json("/api/settings/clinic",
                        {"name": "Clinica Test", "phone": "+373 60 000 000",
                         "idno": "12345"})
        res.check("IDNO не из 13 цифр — 422 с полем idno",
                  (r.status, json.loads(r.body).get("field")), (422, "idno"))
        res.ok("отказ не тронул профиль",
               json.loads(s.clinic.read_text(encoding="utf-8"))["idno"] == "1003600012345",
               "кривой IDNO записался")


_WORDS_CODE = """
import sqlite3, sys, json
sys.path.insert(0, sys.argv[1])
from app import paths
from app.core import cereri, sms_loop
from app.modules.doctors import gcal_doctor
from app.modules.patients import acord
from app.modules.settings import faq, system
out = {}
con = sqlite3.connect(paths.db_file())
con.execute('CREATE TABLE copy_state(key TEXT PRIMARY KEY, value TEXT)')
con.execute('CREATE TABLE IF NOT EXISTS schema_meta(key TEXT PRIMARY KEY, value TEXT)')
for stare, step in (('oprita', ''), ('lies', "INSERT INTO copy_state VALUES('la_server', '1')"), ('unreadable', 'DROP TABLE copy_state')):
    con.execute(step)
    con.commit()
    said = {}
    for sms, cer in ((a, b) for a in (False, True) for b in (False, True)):
        sms_loop.active, cereri.shown = (lambda on=sms: on), (lambda on=cer: on)
        said.update({f'{lang}{sms:d}{cer:d}': acord.texts(lang)['store'] for lang in ('ro', 'ru')})
        said[f'faq{cer:d}'], said[f'sistem{cer:d}'] = ' '.join(i['answer'] for i in faq.entries()), system.privacy_html()
    out[stare] = said
print('RESULT ' + json.dumps(out))
"""
# слова листа без копии, байт в байт, и слова для клиники с копией: место {} — что в ней лежит
_LOCAL = {
    "ro": "Fișele electronice se păstrează <b>local, pe calculatorul clinicii</b> (programul DentPilot) și nu sunt transmise dezvoltatorului programului. ",
    "ru": "Электронные карты хранятся <b>локально, на компьютере клиники</b> (программа DentPilot) и не передаются разработчику программы. "}
_REST = {"ro": ("Datele pot fi transmise doar instituțiilor abilitate", "În rest, datele pot fi transmise doar instituțiilor abilitate"),
         "ru": ("Данные могут быть переданы только уполномоченным", "В остальном данные могут быть переданы только уполномоченным")}
_ON_SERVER = {
    "ro": "Fișele electronice se păstrează pe calculatorul clinicii (programul DentPilot). O copie criptată a {}, pentru "
          "telefoanele personalului, se păstrează pe serverul dezvoltatorului programului (Oleg Bacalu, antreprenor independent), găzduit de "
          "Contabo GmbH într-un centru de date din Uniunea Europeană; serverul nu poate citi copia stocată. ",
    "ru": "Электронные карты хранятся на компьютере клиники (программа DentPilot). Зашифрованная копия {} — для телефонов "
          "сотрудников — хранится на сервере разработчика программы (Oleg Bacalu, antreprenor independent), который размещён у Contabo GmbH "
          "в центре данных в Европейском союзе; прочитать хранимую копию сервер не может. "}
# раздел заявок виден — копия несёт и их; платежи едут всегда
_IN_COPY = {"ro": ("programărilor, a fișelor și a plăților", "programărilor, a fișelor, a plăților și a cererilor de programare"),
            "ru": ("записей, карт и платежей", "записей, карт, платежей и заявок на приём")}


def suite_copy_words(res: Result) -> None:
    """Копии на сервере нет — слова прежние байт в байт; лежит (и пока база не ответила) — лист, справка и «Stare sistem» её называют."""
    with tempfile.TemporaryDirectory() as d:
        p = subprocess.run([str(PYTHON), "-c", _WORDS_CODE, str(BOT)], cwd=str(BOT), text=True, encoding="utf-8", capture_output=True, timeout=120,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8", "DATABASE_URL": f"sqlite:///{pathlib.Path(d) / 'x.db'}",
                                "DENTART_DATA_DIR": d})
    line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "")
    if not res.ok("якорь: слова собраны", bool(line), p.stderr[-1500:]):
        return
    said = json.loads(line[7:])
    for stare, words in said.items():
        off = stare == "oprita"
        for key in (f"{lang}{sms}{cer}" for lang in ("ro", "ru") for sms in "01" for cer in "01"):
            lang, text, asked = key[:2], words[key], key[3] == "1"
            here, there = _LOCAL[lang], _ON_SERVER[lang].format(_IN_COPY[lang][asked])
            res.check(f"{stare}, лист {key}: где лежат фиши", (text.startswith(here if off else there), (there if off else here) in text), (True, False))
            res.check(f"{stare}, лист {key}: кому передаются", (_REST[lang][0 if off else 1] in text, "{" in text), (True, False))
            res.check(f"{stare}, лист {key}: о заявках — только когда раздел есть", {"ro": "cereri", "ru": "заявк"}[lang] in text, asked)
        for cer in (0, 1):
            faq, sistem = words[f"faq{cer}"], words[f"sistem{cer}"]
            res.check(f"{stare}, справка, заявки {cer}", ("fișele pacienților nu ajung pe serverele noastre" in faq, "Copia pe serverul DentPilot" in faq,
                      f"copie criptată a {_IN_COPY['ro'][cer]} numai dacă" in faq), (off, not off, not off))
            res.check(f"{stare}, «Stare sistem», заявки {cer}", tuple(x in sistem for x in ("nu sunt stocate pe serverele acestuia", "не хранятся на его серверах",
                      "Copia pe serverul DentPilot este activată", "Копия на сервере DentPilot включена")), (off, off, not off, not off))
            res.check(f"{stare}, «Stare sistem», заявки {cer}: что в копии", (f"copie criptată a {_IN_COPY['ro'][cer]}, pentru" in sistem,
                      f"зашифрованная копия {_IN_COPY['ru'][cer]} для" in sistem), (not off, not off))
    every = " ".join(t for w in said.values() for t in w.values()).lower()
    res.check("лишнего не обещаем", [x for x in ("niciodată nu", "никогда не проч", "nu părăsesc ue", "не покинут ес", "nu poate citi nimeni") if x in every], [])


def suite_backup(res: Result) -> None:
    """Зашифрованный бэкап клиники: полнота и круг «закрыл-открыл».

    Проверяется тем же pyzipper, которым архив создан, — но проверка «неверный
    пароль НЕ открывает» от этого не слабеет: она о формате, не о библиотеке.
    """
    sys.path.insert(0, str(BOT))
    try:
        import pyzipper
    except ImportError:
        res.ok("pyzipper установлен в .venv-desktop", False,
               "нет pyzipper — зашифрованный бэкап мёртв и в сборке")
        return

    # папку клиники ($DENTART_DATA_DIR, как у лаунчера) уводим в сторону НАРОЧНО: на стенде data_root,
    # db_dir и config_path().parent совпадают, и «текст называет папку» зеленел бы при любом источнике
    srv = Server()
    root = srv.dir / "clinic-root"
    root.mkdir()
    srv.extra_env["DENTART_DATA_DIR"] = str(root)
    with srv as s:
        c = Client(s.url).login()
        _seed(c)                           # чтобы в базе и файлах что-то было
        res.check("логотип клиники загружен", c.post_file(
            "/api/settings/theme/logo", "file", "logo.png",
            b"\x89PNG\r\n\x1a\n" + b"x" * 64).msg, "ok_logo")

        r = c.post("/admin/backup/export", parola="scurt")
        res.check("короткий пароль отбит", r.msg, "bad_bkp_pass")

        anon = Client(s.url)
        res.ok("без входа бэкап не отдаётся",
               anon.post("/admin/backup/export",
                         parola="parola-foarte-buna").status == 303,
               "вся база клиники ушла без входа")

        r = c.post("/admin/backup/export", parola="parola-foarte-buna")
        res.check("бэкап отдаётся", r.status, 200)
        left = _tmp_left(s, "dp_backup_")
        res.ok("архив бэкапа не остаётся в %TEMP% сервера", not left,
               f"после выдачи осталось {left}: снимок всей картотеки "
               f"копился бы у клиники с каждым бэкапом")
        res.ok("это zip", r.raw[:2] == b"PK", f"байты {r.raw[:4]!r}")

        z = pyzipper.AESZipFile(io.BytesIO(r.raw))
        z.setpassword(b"parola-foarte-buna")
        names = z.namelist()
        for want in ("CITESTE-MA.txt", "data/dental.db", "clinic.json"):
            res.ok(f"в бэкапе есть {want}", want in names, f"состав: {names}")
        res.ok("файлы пациентов в бэкапе",
               any(n.startswith("data/files/") for n in names),
               f"нет data/files/: {names}")
        # логотип лежит рядом с clinic.json, вне data/: «база и файлы на месте» его пропажу
        # не покажет, поэтому проверяется ИМЕННО состав архива
        res.ok("логотип клиники в бэкапе", "clinic-logo.png" in names,
               f"логотип не уехал с клиникой, состав: {names}")

        head = z.read("data/dental.db")[:16]
        res.ok("база читается верным паролем и это SQLite",
               head.startswith(b"SQLite format 3"), f"заголовок {head!r}")

        z2 = pyzipper.AESZipFile(io.BytesIO(r.raw))
        z2.setpassword(b"parola-gresita!!")
        try:
            z2.read("data/dental.db")
            opened = True
        except RuntimeError:
            opened = False
        res.ok("неверный пароль НЕ открывает", not opened,
               "архив читается любым паролем — шифрования нет")

        plain = zipfile.ZipFile(io.BytesIO(r.raw))
        try:
            plain.read("data/dental.db")
            opened = True
        except RuntimeError:
            opened = False
        res.ok("и без пароля стандартный zipfile тоже не читает", not opened,
               "содержимое доступно без пароля")

        # инструкция «чем открыть» читается БЕЗ пароля: Проводник не умеет AES-zip,
        # и запертый readme на чужой машине — тупик
        try:
            note = plain.read("CITESTE-MA.txt").decode("utf-8", "replace")
        except RuntimeError:
            note = ""
        res.ok("CITESTE-MA читается без пароля", "7-Zip" in note,
               "инструкция по открытию заперта внутри шифра — её никто не увидит")

        # строку папки данных читают, когда проверить себя нечем; сверка ЦЕЛИКОМ, а не вхождением:
        # путь папки базы содержит путь клиники префиксом, и подстрока позеленела бы уровнем ниже
        res.ok("инструкция называет настоящую папку данных",
               f"\r\n    {root}\r\n" in note,
               f"в CITESTE-MA.txt нет строки с путём {root}")
        res.ok("названа папка клиники, а не папка базы",
               str(s.dir) not in note.replace(str(root), ""),
               "в инструкцию уехала папка базы (мимо на уровень)")
        # сверка с FAQ: на новом компьютере до кнопки не дойти без PIN и
        # активации (стена активации), а раздел зовётся так, как на экране
        res.ok("инструкция: раздел назван словами экрана",
               "Restaurare din copie" in note and "Restaureaza din copie" not in note,
               "раздел восстановления назван не так, как на экране")
        res.ok("инструкция: сперва PIN и активация",
               "PIN" in note and "activarea" in note,
               "шаг «PIN и активация» пропал — до кнопки на новом ПК не дойти")
        res.ok("инструкция не зовёт восстанавливать в папку программы",
               "folderul programului" not in note,
               "шаг восстановления снова ведёт в папку программы")
        # на НОВОМ компьютере папка может быть другой (портативная раскладка),
        # поэтому путь исходной машины — справка, а авторитет — экран той
        # машины, куда восстанавливают
        res.ok("инструкция отсылает туда, где путь виден",
               "Stare sistem" in note,
               "свериться с настоящей папкой на новом ПК негде")
        # файл читают Блокнотом на чужой машине: без диакритики и одиночных \n; путь клиники
        # приходит извне и на ASCII не проверяется — папка может зваться по-русски
        body = note.replace(str(root), "")
        res.ok("CITESTE-MA остаётся ASCII без диакритики",
               all(ord(ch) < 127 for ch in body),
               "не-ASCII: " + "".join(sorted({c for c in body if ord(c) > 126})))
        res.ok("CITESTE-MA целиком в CRLF",
               note.count("\n") == note.count("\r\n"),
               "есть голые \\n — Блокнот склеит строки в одну")

        # опись: распакованный бэкап — база-кирпич и hex-имена; без описи
        # человек не может проверить, что его данные вообще внутри
        cont = z.read("CONTINUT.txt").decode("utf-8", "replace")
        res.ok("опись называет документ настоящим именем",
               "radiografie.png" in cont, "в описи нет имени документа")
        res.ok("опись связывает документ с пациентом", "Export Test" in cont,
               "в описи нет имени пациента")
        res.ok("опись считает пациентов", "Pacienti: " in cont
               and "Pacienti: ?" not in cont, f"счётчики пусты: {cont[:200]!r}")
        res.ok("опись называет логотип", "clinic-logo.png" in cont,
               "опись молчит о логотипе — клиника не может проверить, уехал ли он")
        try:
            plain.read("CONTINUT.txt")
            cont_open = True
        except RuntimeError:
            cont_open = False
        res.ok("опись (с именами пациентов) БЕЗ пароля не читается",
               not cont_open, "имена пациентов легли в открытую часть архива")

        # имён у логотипа ДВА, на диске лежит одно: зашитое «clinic-logo.png» прошло бы проверку
        # выше и молча обокрало бы клинику с логотипом в JPEG
        res.check("логотип заменён на JPEG", c.post_file(
            "/api/settings/theme/logo", "file", "logo.jpg",
            b"\xff\xd8\xff\xe0" + b"x" * 64).msg, "ok_logo")
        jn = pyzipper.AESZipFile(io.BytesIO(c.post(
            "/admin/backup/export", parola="parola-foarte-buna").raw)).namelist()
        res.ok("в бэкапе JPEG-логотип, а прежнего PNG нет",
               "clinic-logo.jpg" in jn and "clinic-logo.png" not in jn,
               f"состав: {jn}")


def suite_export_names(res: Result) -> None:
    """Имена файлов внутри архива. Имя пришло от пользователя при загрузке,
    значит распаковщик, честно повторяющий путь, может писать мимо папки."""
    sys.path.insert(0, str(BOT))
    from app.modules.patients import export

    used: set[str] = set()
    cases = [
        ("../../../evil.txt", "выход вверх по дереву"),
        ("..\\..\\evil.txt", "то же через обратный слэш (Linux-издание)"),
        ("/etc/passwd", "абсолютный путь"),
        ("..", "только точки"),
        ("", "пустое имя"),
        ("C:\\Windows\\System32\\x.dll", "путь с буквой диска"),
    ]
    for name, why in cases:
        got = export._safe_name(name, used)
        res.ok(f"обезврежено: {why}",
               "/" not in got and "\\" not in got and ".." not in got and got,
               f"{name!r} -> {got!r}")

    dup: set[str] = set()
    a = export._safe_name("radiografie.png", dup)
    b = export._safe_name("radiografie.png", dup)
    res.ok("одинаковые имена разводятся, а не затирают друг друга", a != b,
           f"оба файла легли как {a!r}")

    # «безопасно» не значит «неразличимо»: имя по-русски не сводится к «_.jpg», иначе документ
    # не связать с «Documente» копии; у каждого имени СВОЙ пустой `used` — различие даёт имя
    solo = [export._safe_name(n, set())
            for n in ("снимок.jpg", "рентген.jpg", "согласие.jpg")]
    res.ok("кириллические имена остаются различимыми", len(set(solo)) == 3,
           f"три разных документа легли как {solo}")
    res.ok("и расширение при этом цело",
           all(n.endswith(".jpg") for n in solo), f"{solo}")
    # диакритика по-прежнему снимается: имена уезжают на чужой компьютер
    res.ok("румынская диакритика снята",
           export._safe_name("fișă radiografie.png", set()) == "fisa_radiografie.png",
           export._safe_name("fișă radiografie.png", set()))


def _html_of(c: Client, pid: str) -> str:
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
    return z.read("fisa-pacient.html").decode("utf-8")


def suite_export_words(res: Result) -> None:
    """Копия «в понятной форме»: внутренних кодов базы в ней быть не должно.

    Тот же класс уже был осознан для анамнеза (слаги flags разворачиваются в
    вопросы), но на статусы визитов, позиции плана, источник записи и вид
    предупреждения правило не распространили — и пациент читал «noshow»,
    «manual», «in_lucru», «allergy» в документе, который клиника выдаёт как
    исполнение права на доступ.
    """
    with Server() as s:
        c = Client(s.url).login()
        pid = _seed(c)
        # позиция плана в работе: у «planificat» код и слово совпадают, и
        # проверка на нём ничего бы не доказала
        iid = _card(c, pid)["plan"]["items"][0]["id"]
        c.post_json(f"/api/patients/{pid}/plan/{iid}/status", {"to": "in_lucru"})

        # смотрим ЯЧЕЙКУ целиком: «manual:022778899» — законный идентификатор канала, а «→ in_lucru»
        # в летописи пишет db.log_event, и записанное событие задним числом не переписать
        page = _html_of(c, pid)
        for code, word in (("confirmed", "programată"), ("manual", "recepție"),
                           ("in_lucru", "în lucru"), ("allergy", "Alergie")):
            res.ok(f"вместо кода {code!r} в копии стоит {word!r}",
                   f"<td>{word}</td>" in page and f"<td>{code}</td>" not in page,
                   f"колонка осталась машинной: {code!r}")

        aid = appt_id(c, _d(1))
        old_status(s, aid, "noshow")
        page = _html_of(c, pid)
        res.ok("и «неявка» названа словом журнала",
               "<td>nu a venit</td>" in page and "<td>noshow</td>" not in page,
               "статус визита остался кодом noshow")


def suite_export_lost_doc(res: Result) -> None:
    """Документ, потерянный на диске, обязан быть помечен и в ЧИТАЕМОЙ копии.

    Код это знал и раньше («молчать нельзя»), но HTML собирался ДО обхода
    документов, и пометка доезжала только до машинного JSON — того файла,
    который пациенту как раз и не предлагают открывать.
    """
    with Server() as s:
        c = Client(s.url).login()
        pid = _seed(c)
        gone = 0
        for f in (s.dir / "files" / str(pid)).iterdir():
            f.unlink()
            gone += 1
        res.ok("файл документа удалось убрать с диска", gone == 1,
               f"убрано файлов: {gone}")

        z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
        data = json.loads(z.read("date-pacient.json"))
        res.ok("в машинной копии документ помечен потерянным",
               data["documente"][0].get("eroare")
               and data["documente"][0]["fisier_in_arhiva"] is None,
               f"пометки нет: {data['documente'][0]}")
        res.ok("самого файла в архиве нет",
               not [n for n in z.namelist() if n.startswith("documente/")],
               "потерянный файл всё-таки лёг в архив")
        page = z.read("fisa-pacient.html").decode("utf-8")
        res.ok("и в читаемой копии видно, что выдать его не смогли",
               "lipseste" in page or "lipsește" in page,
               "в HTML документ выглядит выданным")
