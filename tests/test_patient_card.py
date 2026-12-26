"""Фиша пациента (`/api/patients/{pid}`): цифры, порядок и слова — ожидания руками на пациенте со всеми ветками."""
import io
import json
import re
import sqlite3
import time
import zipfile
from datetime import timedelta

from harness import (BOT, Client, Result, Server, clinic_today, day_model, new_patient,
                     pid_by_phone)

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64
PDF = b"%PDF-1.4 " + b"x" * 64


def _d(offset: int) -> str:
    return (clinic_today() + timedelta(days=offset)).isoformat()


def _dmy(offset: int) -> str:
    return (clinic_today() + timedelta(days=offset)).strftime("%d.%m.%Y")


def _j(r) -> dict:
    return json.loads(r.body)


def _pid(c: Client, phone: str) -> int:
    return pid_by_phone(c, phone)


def _aid(c: Client, day: str) -> int:
    """id последней по времени записи дня — из «Lista zilei» модели дня."""
    return int([r["id"] for r in day_model(c, day)["list"] if not r["is_note"]][-1])


def _seed(c: Client) -> dict:
    """Пациент с каждой веткой фиши: четыре визита (прошлый завершённый с
    дневником, отменённый, прошлый подтверждённый без дневника, будущий),
    план из пяти позиций во всех четырёх статусах с просроченным сроком и
    позицией без цены, платёж и возврат, четыре предупреждения (в шапку
    попадают три), анамнез с галочками и свободным текстом, три документа
    трёх видов (картинка, PDF, чужая программа), два зуба, один из них
    имплант."""
    def visit(day: int, time: str, doc: str, svc: str = "consult") -> int:
        c.post_json("/api/schedule/appointments", {"date": _d(day), "time": time,
                                                  "doctor": doc, "service": svc,
                                                  "name": "Pin Test", "phone": "069000111"})
        return _aid(c, _d(day))

    s = {}
    s["v_done"] = visit(-10, "10:00", "d2")
    c.post_json(f"/api/schedule/appointments/{s['v_done']}/status", {"to": "done"})
    c.post_json(f"/api/visits/{s['v_done']}", {"acuze": "Durere", "diagnostic": "Pulpită 26",
                                              "tratament": "Trat"})
    s["v_canc"] = visit(-3, "11:00", "d3", "hygiene")
    c.post_json(f"/api/schedule/appointments/{s['v_canc']}/status", {"to": "cancelled"})
    s["v_last"] = visit(-1, "12:00", "d2")
    s["v_next"] = visit(2, "09:30", "d2")
    pid = s["pid"] = _pid(c, "069000111")
    c.post_json(f"/api/patients/{pid}/profile", {"name": "Pin Test", "phone": "069000111",
                                                "birth_date": "1985-03-07", "gender": "f",
                                                "idnp": "2000000000001",
                                                "email": "pin@example.com",
                                                "address": "str. Pin 1",
                                                "insurance": "CNAM activă",
                                                "primary_doctor": "Dr. Activ Doi",
                                                "file_no": "D-5", "notes": "nota internă"})
    c.post_json(f"/api/patients/{pid}/teeth/11", {"state": "carie", "note": "distal",
                                                 "doctor": "Dr. Activ Doi", "surfaces": []})
    c.post_json(f"/api/patients/{pid}/teeth/36", {"state": "implant",
                                                 "doctor": "Dr. Activ Doi", "surfaces": []})
    for proc, tooth, price, due in (("Coroană 11", "11", "1200", ""),
                                    ("Detartraj", "", "500", ""),
                                    ("Extracție 48", "48", "700", "2020-01-01"),
                                    ("Consult gratuit", "", "", ""),
                                    ("Implant 36", "36", "9000", "")):
        c.post_json(f"/api/patients/{pid}/plan", {"procedure": proc, "tooth": tooth,
                                                 "price": price, "due_date": due,
                                                 "doctor": "Dr. Activ Doi" if proc == "Coroană 11" else ""})
    # id позиций — в порядке заведения (фиша отдаёт их в порядке плана)
    ids = sorted(it["id"] for it in _card(c, pid)["plan"]["items"])
    s["p_lucru"], s["p_fin"], s["p_due"], s["p_free"], s["p_refuz"] = ids
    c.post_json(f"/api/patients/{pid}/plan/{s['p_lucru']}/status", {"to": "in_lucru"})
    c.post_json(f"/api/patients/{pid}/plan/{s['p_fin']}/status", {"to": "in_lucru"})
    c.post_json(f"/api/patients/{pid}/plan/{s['p_fin']}/status", {"to": "finalizat"})
    c.post_json(f"/api/patients/{pid}/plan/{s['p_refuz']}/status", {"to": "refuzat",
                                                                   "motiv": "refuză implantul"})
    c.post_json(f"/api/patients/{pid}/payments", {"amount": "300", "method": "numerar",
                                                 "note": "avans"})
    c.post_json(f"/api/patients/{pid}/payments", {"amount": "-100", "method": "card",
                                                 "note": "restituire"})
    for kind, text in (("allergy", "Penicilină"), ("medication", "Anticoagulante"),
                       ("warning", "Leșină"), ("info", "Vorbește rusă")):
        c.post_json(f"/api/patients/{pid}/alerts", {"kind": kind, "text": text})
    c.post_json(f"/api/patients/{pid}/anamneza", {"flags": ["diabet", "cardio"],
                                                 "alergii": "latex"})
    c.post_file(f"/api/patients/{pid}/documents", "file", "rx.png", PNG, mime="image/png", category="radiografie")
    c.post_file(f"/api/patients/{pid}/documents", "file", "acord.pdf", PDF, mime="application/pdf", category="acord")
    c.post_file(f"/api/patients/{pid}/documents", "file", "trimitere.docx", b"PK" + b"x" * 64, category="trimitere")
    return s


def _card(c: Client, pid: int, views: bool = False) -> dict:
    r = c.get(f"/api/patients/{pid}" + ("?views=1" if views else ""))
    assert r.status == 200, r.body[:200]
    return _j(r)["data"]


def _feed(c: Client, pid: int) -> list[dict]:
    """Летопись вместе с журналом доступа — лентой отдельно (`/activity`): она
    сама просмотра не пишет, чтение не меняет считаемое."""
    return _j(c.get(f"/api/patients/{pid}/activity?views=1"))["data"]["items"]


def _opens(c: Client, pid: int) -> int:
    """Строк «Fișa deschisă» в журнале доступа."""
    return sum(a["kind"] == "view" for a in _feed(c, pid))


def suite_forms_rule(res: Result) -> None:
    """Правило бланков `core.forms`: три бланка дня × нет / подписан / план изменён после подписи / не нужен."""
    import sys
    from datetime import datetime, timezone
    if str(BOT) not in sys.path:
        sys.path.insert(0, str(BOT))
    from app.core import forms
    from app.modules.patients import card as pcard

    t0 = datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc)
    at = lambda m: t0 + timedelta(minutes=m)  # noqa: E731
    item = lambda st, made, edit=None: {"status": st, "price_mdl": 100,  # noqa: E731
                                        "created_at": at(made), "edited_at": edit and at(edit)}
    doc = lambda i, cat, m: {"id": i, "category": cat, "uploaded_at": at(m)}  # noqa: E731
    act, done = [item("planificat", 0)], [item("finalizat", 0)]
    signed_all = [doc(3, "chestionar", 10), doc(2, "acord_plan", 10), doc(1, "acord195", 10)]
    cases = {
        "нет": ([], act, {"x": 1}),
        "подписан": (signed_all, act, {"x": 1}),
        "план изменён после подписи": (signed_all, [item("planificat", 0, 20)], {"x": 1}),
        "позиция той же секунды, что подпись": (signed_all, [item("in_lucru", 10)], {"x": 1}),
        "согласие к плану не нужно": ([doc(1, "acord195", 10)], done, None),
        "старый скан под новым": ([doc(5, "acord195", 30), doc(4, "acord_plan", 30), doc(2, "acord_plan", 1)],
                                  [item("planificat", 20)], None),
    }
    want = {
        "нет": [("acord195", "none", True), ("acord_plan", "none", True), ("chestionar", "none", True)],
        "подписан": [],
        "план изменён после подписи": [("acord_plan", "stale", True)],
        "позиция той же секунды, что подпись": [("acord_plan", "stale", True)],
        "согласие к плану не нужно": [("chestionar", "none", False)],
        "старый скан под новым": [("chestionar", "none", False)],
    }
    for name, (docs, plan, anam) in cases.items():
        got = forms.marks(docs, plan, anam, pdf_ok=True)
        res.check(f"отметки дня: {name}", [(m["key"], m["state"], m["sign"]) for m in got], want[name])
        # «Documente» на том же входе: нужный бланк без подписи — «nesemnat», со `stale` — «plan modificat»
        view = {f["key"]: f for f in pcard.forms_view({}, docs, plan, anam, pdf_ok=True)}
        tab = [(k, "none" if view[k]["signed"] is None else "stale", view[k]["sign"]) for k in forms.DAY_FORMS
               if forms.needed(k, plan) and (view[k]["signed"] is None or view[k].get("stale"))]
        res.check(f"«Documente» и день врача — один ответ: {name}", tab, want[name])
    res.check("без Edge подписать на экране нельзя ни один бланк",
              [m["sign"] for m in forms.marks([], act, {"x": 1}, pdf_ok=False)], [False, False, False])
    res.check("смета и 043/e на день врача не идут, сколько их ни жди",
              {m["key"] for m in forms.marks([], act, {"x": 1}, True)} & {"deviz", "fisa043"}, set())


def suite_api(res: Result) -> None:
    """`GET /api/patients/{pid}` на засеянном пациенте — значениями, записанными руками, без пересчёта по формуле."""
    with Server() as s:
        res.check("без входа — 401", Client(s.url).get("/api/patients/1").status, 401)
        c = Client(s.url).login()
        res.check("чужая фиша — 404", c.get("/api/patients/777").status, 404)
        sd = _seed(c)
        pid = sd["pid"]
        d = _card(c, pid)
        res.check("состав ответа", sorted(d),
                  sorted(["id", "name", "initials", "archived", "erasure", "profile", "hero",
                          "kpi", "alerts", "anamneza", "ocluzie", "recall", "plan", "finance",
                          "documents", "forms", "todo", "visits", "activity", "appoint",
                          "plan_services", "options"]))
        # «De făcut»: долг первым, потом согласие к плану (три активные, 1 900 MDL);
        # визит впереди есть — «записать» нет; анамнез — плашкой, не строкой
        res.check("De făcut: долг, неподписанное согласие к плану",
                  d["todo"],
                  [{"code": "debt", "tone": "bad", "amount": 300},
                   {"code": "plan_unsigned", "tone": "warn", "n": 3, "amount": 1900}])
        res.check("пилюли: активен, ТРИ первых предупреждения, страховка, долг, импланты",
                  [(pl["tone"], pl["text"]) for pl in d["hero"]["pills"]],
                  [("green", "Pacient activ"), ("orange", "Penicilină"),
                   ("orange", "Anticoagulante"), ("red", "Leșină"), ("green", "CNAM activă"),
                   ("red", "De achitat: 300 MDL"), ("purple", "1 implant")])
        res.ok("пилюли несут имена значков", all(pl["icon"] for pl in d["hero"]["pills"]),
               f"{d['hero']['pills']}")
        res.check("KPI: состоявшиеся визиты, активные, готово, отменённые, давность, "
                  "следующий, последний",
                  (d["kpi"]["visits"], d["kpi"]["active"], d["kpi"]["done"], d["kpi"]["canc"],
                   d["hero"]["days_ago"], d["hero"]["next"]["date"][:5], d["hero"]["next"]["time"],
                   d["hero"]["last"]["date"], d["hero"]["last"]["service"]),
                  (2, 3, 1, 1, 1, _dmy(2)[:5], "09:30", _dmy(-1), "Consultație"))
        pl = d["plan"]
        hidden = pl["items"] and [it["status"] not in d["options"]["tab_states"][pl["default_tab"]]
                                  for it in pl["items"]]
        res.check("порядок плана: в работе, планируемое по сроку, готовое, отказ; закрытые "
                  "спрятаны вкладкой по умолчанию",
                  [(it["status"], it["procedure"], h) for it, h in zip(pl["items"], hidden)],
                  [("in_lucru", "Coroană 11", False), ("planificat", "Extracție 48", False),
                   ("planificat", "Consult gratuit", False), ("finalizat", "Detartraj", True),
                   ("refuzat", "Implant 36", True)])
        res.check("план: суммы, прогресс, счёт, вкладка",
                  (pl["total"], pl["total_done"], pl["n_track"], pl["pct_done"], pl["counts"],
                   pl["default_tab"], pl["n_act"]),
                  (1900, 500, 4, 25, {"planificat": 2, "in_lucru": 1, "finalizat": 1, "refuzat": 1},
                   "act", 3))
        by = {it["procedure"]: it for it in pl["items"]}
        res.check("план: кнопки по статусу — переходы по рёбрам плана",
                  [(it["status"], it["next"], it["refusable"], it["deletable"]) for it in pl["items"]],
                  [("in_lucru", "finalizat", True, False), ("planificat", "in_lucru", True, True),
                   ("planificat", "in_lucru", True, True), ("finalizat", "in_lucru", False, False),
                   ("refuzat", "planificat", False, False)])
        res.check("план: срок просрочен, дата закрытия, причина отказа, подписи",
                  (by["Extracție 48"]["due"], by["Extracție 48"]["overdue"],
                   by["Detartraj"]["done"], by["Implant 36"]["motiv"], by["Coroană 11"]["label"],
                   by["Consult gratuit"]["price"], by["Coroană 11"]["tooth"]),
                  ("01.01.2020", True, _dmy(0), "refuză implantul", "În lucru", None, 11))
        # без визита врач позиции — запланированный, и Detartraj, закрытый
        # кнопкой плана, тоже; выполненная на визите — test_visit.suite_plan
        res.check("план: врач позиции и кого планировали",
                  [(it["procedure"], it["doctor"], it["planned_doctor"]) for it in pl["items"]],
                  [("Coroană 11", "Dr. Activ Doi", "Dr. Activ Doi"), ("Extracție 48", "", ""),
                   ("Consult gratuit", "", ""), ("Detartraj", "", ""), ("Implant 36", "", "")])
        fin = d["finance"]
        res.check("сальдо: начислено, оплачено, долг, плашка",
                  (fin["charged"], fin["paid"], fin["debt"], fin["sold"], fin["can_delete"]),
                  (500, 200, 300, {"kind": "bad", "amount": 300}, True))
        res.check("платежи: свежие первыми, возврат с минусом, кто принял",
                  [(p_["neg"], p_["amount"], p_["method"], p_["note"], p_["taken_by"])
                   for p_ in fin["payments"]],
                  [(True, 100, "card", "restituire", "Director"),
                   (False, 300, "numerar", "avans", "Director")])
        res.check("документы: порядок, дата, размер, чем открывать",
                  [(x["filename"], x["when"], x["size"], x["view"], x["category"])
                   for x in d["documents"]],
                  [("trimitere.docx", _dmy(0), "0 KB", "ext", "trimitere"),
                   ("acord.pdf", _dmy(0), "0 KB", "pdf", "acord"),
                   ("rx.png", _dmy(0), "0 KB", "img", "radiografie")])
        hist = d["visits"]["history"]
        res.check("визиты: строки истории — свежие первыми, отменённый со своим словом",
                  [(f"{v['when']} · {v['status_label']}", v["service"]) for v in hist],
                  [(f"{_dmy(2)} 09:30 · programată", "Consultație"),
                   (f"{_dmy(-1)} 12:00 · programată", "Consultație"),
                   (f"{_dmy(-3)} 11:00 · anulată", "Igienizare"),
                   (f"{_dmy(-10)} 10:00 · finalizată", "Consultație")])
        res.check("визиты: следующий, дневник и приглашение, диагноз, ссылка с возвратом",
                  [(v["is_next"], v["consult"], v["diag"]) for v in hist],
                  [(True, "", ""), (False, "invite", ""), (False, "", ""),
                   (False, "rec", "Pulpită 26")])
        res.check("визиты: адрес дневника — с возвратом в фишу (и у приглашения)",
                  (hist[3]["url"], hist[1]["url"]),
                  (f"/admin/visit/{sd['v_done']}?back=/admin/patient/{pid}",
                   f"/admin/visit/{sd['v_last']}?back=/admin/patient/{pid}"))
        res.check("визиты: живые для списка за цифрой, всего",
                  (len(d["visits"]["live"]), d["visits"]["n_total"]), (3, 4))
        act = d["activity"]
        res.check("летопись: 30 событий без просмотров, свежие первыми; первая строка — откуда фиша",
                  (len(act["items"]), act["items"][0]["text"], act["items"][-1]["text"],
                   any(a["kind"] == "view" for a in act["items"])),
                  (30, "Document încărcat: trimitere.docx",
                   "Fișă creată la programarea din registru", False))
        res.check("летопись: показ 10, без просмотров, автор и час",
                  (act["shown"], act["views"], act["items"][0]["who"],
                   len(act["items"][0]["hhmm"]), act["items"][0]["icon"]),
                  (10, False, "Director", 5, "clip"))
        an = d["anamneza"]
        res.check("анамнез: риски, галочки по порядку словаря, свободный текст, автор",
                  (an["state"], an["n_risk"], an["flags"], an["marked"], an["free"],
                   an["when"], an["author"], an["texts"]["alergii"]),
                  ("risk", 3, ["cardio", "diabet"],
                   ["Boli cardiovasculare / hipertensiune", "Diabet zaharat"],
                   [{"label": "Alergii (medicamente, materiale)", "text": "latex",
                     "short": "Alergii"}],
                   _dmy(0), "Director", "latex"))
        res.check("предупреждения: все четыре, по порядку, словом вида",
                  [(a["kind"], a["label"], a["text"]) for a in d["alerts"]],
                  [("allergy", "Alergie", "Penicilină"), ("medication", "Medicație", "Anticoagulante"),
                   ("warning", "Atenție", "Leșină"), ("info", "Info", "Vorbește rusă")])
        pr = d["profile"]
        res.check("профиль: значения, дата рождения и пол по-человечески",
                  [pr["phone"], pr["birth"], pr["gender_label"], pr["idnp"], pr["email"],
                   pr["address"], pr["insurance"], pr["primary_doctor"], pr["created"]],
                  ["069000111", "07.03.1985", "F", "2000000000001", "pin@example.com",
                   "str. Pin 1", "CNAM activă", "Dr. Activ Doi", _dmy(0)])
        res.check("профиль: пол сырым значением для формы", pr["gender"], "f")
        res.check("профиль: возраст, канал, дело, заметка, язык, год",
                  (pr["age"], pr["channel"], pr["file_no"], pr["notes"], pr["lang"], pr["year"]),
                  (41, "Recepție", "D-5", "nota internă", "ro", _dmy(0)[-4:]))
        res.check("шапка: имя, инициалы, архив, ветка стирания",
                  (d["name"], d["initials"], d["archived"], d["erasure"]),
                  ("Pin Test", "PT", False, "anon"))
        res.check("окно записи: врачи по услуге, медик курант выбран",
                  (d["appoint"]["doctors"], d["appoint"]["primary"],
                   [x["id"] for x in d["appoint"]["services"]], d["appoint"]["today"]),
                  ({"consult": ["d2", "d3", "d4"], "pain": ["d2"], "hygiene": ["d3"],
                    "orphan": [], "long": ["d2"]}, "d2",
                   ["consult", "pain", "hygiene", "orphan", "long"], _d(0)))
        op = d["options"]
        res.check("справочники форм: виды, вопросы, категории, оплата, зубы",
                  (len(op["alert_kinds"]), len(op["anamneza_flags"]), len(op["anamneza_texts"]),
                   [x["id"] for x in op["doc_categories"]], [x["id"] for x in op["pay_methods"]],
                   op["teeth"][:3], op["milk"][:2], op["max_doc_mb"], op["doctors"]),
                  (4, 12, 4, ["radiografie", "acord195", "acord_plan", "deviz", "chestionar", "fisa043",
                              "acord", "trimitere", "alt"],
                   ["numerar", "card", "transfer"], [18, 17, 16], [55, 54], 25,
                   ["Dr. Arhivat Unu", "Dr. Activ Doi", "Dr. Activ Trei", "Dr. Activ Patru"]))

        # журнал доступа (закон 195): каждое открытие фиши пишется
        n_before = len(_card(c, pid, views=True)["activity"]["items"])
        res.ok("?views=1 — в ленте просмотры", any(
            a["kind"] == "view" for a in _card(c, pid, views=True)["activity"]["items"]),
               "просмотров нет")
        res.ok("каждое открытие фиши записано (второй просмотр добавил строку)",
               len(_card(c, pid, views=True)["activity"]["items"]) > n_before, "не пишется")
        r = c.get(f"/api/patients/{pid}/activity?views=1")
        res.ok("лента отдельно — те же строки, без новой записи о просмотре",
               r.status == 200 and _j(r)["data"]["views"] is True
               and len(_j(r)["data"]["items"]) == len(_card(c, pid, views=True)["activity"]["items"]) - 1,
               r.body[:200])

        # одонтограмма — своей моделью: засеянные зубы, остальные здоровы
        odo = _j(c.get(f"/api/patients/{pid}/odontogram"))["data"]
        res.check("модель одонтограммы: кариес 11 и имплант 36, остальные здоровы",
                  {k: v["state"] for k, v in odo["teeth"].items() if v["state"] != "ok"},
                  {"11": "carie", "36": "implant"})

        # пустая фиша — те же пустые состояния
        c.post_json("/api/patients", {"name": "Gol Fără"})
        bare = _pid(c, "Gol")
        d = _card(c, bare)
        res.check("пустая фиша: пилюля одна, KPI нули, план и сальдо пусты, анамнез не собран",
                  ([(pl["tone"], pl["text"]) for pl in d["hero"]["pills"]], d["kpi"],
                   d["hero"]["last"], d["hero"]["next"], d["hero"]["days_ago"],
                   d["plan"]["items"], d["plan"]["default_tab"], d["finance"]["sold"],
                   d["anamneza"]["state"], d["alerts"], d["documents"], d["visits"]["history"],
                   d["profile"]["phone"], d["erasure"]),
                  ([("green", "Pacient activ")],
                   {"visits": 0, "active": 0, "done": 0, "canc": 0}, None, None, None,
                   [], "act", None, "none", [], [], [], "", "delete"))

        # сальдо, архив и план из одних отказов
        res.check("De făcut у пустой фиши — пусто", d["todo"], [])
        r1 = _act(c, bare, "/plan", {"procedure": "Sigilare", "price": "200"})[1]["data"]
        iid = r1["plan"]["items"][0]["id"]
        res.check("De făcut: план без согласия и без записи — две строки",
                  [(t["code"], t.get("n")) for t in r1["todo"]],
                  [("plan_unsigned", 1), ("no_next", 1)])
        _act(c, bare, f"/plan/{iid}/status", {"to": "in_lucru"})
        _act(c, bare, f"/plan/{iid}/status", {"to": "finalizat"})
        d = _act(c, bare, "/payments", {"amount": "200", "method": "card"})[1]["data"]
        res.check("оплачено ровно — «achitat integral», без пилюли долга и аванса",
                  (d["finance"]["sold"], [pl["text"] for pl in d["hero"]["pills"]
                                         if pl["text"].startswith(("De achitat", "Avans"))]),
                  ({"kind": "ok", "amount": 0}, []))
        d = _act(c, bare, "/payments", {"amount": "50", "method": "card"})[1]["data"]
        res.check("переплата — аванс в сальдо и в шапке",
                  (d["finance"]["sold"],
                   ("green", "Avans: 50 MDL") in [(pl["tone"], pl["text"]) for pl in d["hero"]["pills"]]),
                  ({"kind": "plus", "amount": 50}, True))
        d = _act(c, bare, "/archive", {"on": True})[1]["data"]
        pills = [(pl["tone"], pl["text"]) for pl in d["hero"]["pills"]]
        res.check("архив: серая пилюля вместо «активен»",
                  (d["archived"], ("grey", "Arhivat") in pills, ("green", "Pacient activ") in pills),
                  (True, True, False))
        res.check("De făcut в архиве — пусто", d["todo"], [])
        rf = new_patient(c, "Doar Refuz")
        iid = _act(c, rf, "/plan", {"procedure": "Implant", "price": "100"})[1]["data"]["plan"]["items"][0]["id"]
        pl = _act(c, rf, f"/plan/{iid}/status", {"to": "refuzat", "motiv": "nu vrea"})[1]["data"]["plan"]
        res.check("план из одних отказов открывает вкладку Refuzate, прогресс 0/0, план 0 MDL",
                  (pl["default_tab"], pl["n_track"], pl["counts"].get("refuzat"), pl["total"]),
                  ("refuzat", 0, 1, 0))


def _act(c: Client, pid: int, path: str, payload: dict | None = None) -> tuple:
    """(код HTTP, конверт) действия фиши."""
    r = c.post_json(f"/api/patients/{pid}{path}", payload or {})
    return r.status, _j(r)


def _gone(c: Client, pid: int, api: str) -> tuple:
    """Удаление того, чего нет: (HTTP, код, есть ли текст, есть ли данные); фиша в ответе — чтение мимо журнала."""
    r = c.post_json(f"/api/patients/{pid}{api}", {})
    j = _j(r)
    return r.status, j["code"], bool(j["text"]), "data" in j


def suite_api_no_store(res: Result) -> None:
    """Ответ JSON API браузер не хранит (`Cache-Control: no-store`).

    Без запрета Chromium и WebView2 при «назад» по истории отдают загрузчику
    экрана ПРЕЖНИЙ ответ из кэша, не спрашивая сервер: позиция, добавленная в
    план до перехода на лист «Deviz», после возврата пропадала до следующего
    перечитывания фиши. Проверяется каждый вид ответа: чтение, команда,
    отказ поля, отказ входа и 404 — у всех один запрет."""
    with Server() as s:
        anon = Client(s.url).get("/api/patients/1")
        c = Client(s.url).login()
        sd = _seed(c)
        pid = sd["pid"]
        replies = {
            "фиша": c.get(f"/api/patients/{pid}"),
            "список пациентов": c.get("/api/patients"),
            "команда плана": c.post_json(f"/api/patients/{pid}/plan",
                                         {"procedure": "Detartraj", "price": "300"}),
            "отказ поля": c.post_json(f"/api/patients/{pid}/plan", {"procedure": ""}),
            "без входа (401)": anon,
            "чужая фиша (404)": c.get("/api/patients/777"),
        }
        res.check("коды ответов, которые проверяются",
                  {k: r.status for k, r in replies.items()},
                  {"фиша": 200, "список пациентов": 200, "команда плана": 200,
                   "отказ поля": 422, "без входа (401)": 401, "чужая фиша (404)": 404})
        res.check("каждый ответ /api/ — no-store",
                  {k: r.header("Cache-Control") for k, r in replies.items()},
                  {k: "no-store" for k in replies})
        css = c.get("/static/css/panel.css")
        res.ok("статика под запрет не попала", css.status == 200
               and "no-store" not in css.header("Cache-Control"),
               f"код {css.status}, Cache-Control {css.header('Cache-Control')!r}")


def suite_actions(res: Result) -> None:
    """Действия фиши через JSON: коды MSG_BANNER, отказ проверки 422 с полем,
    спор с состоянием 409, удача — свежая фиша."""
    with Server() as s:
        c = Client(s.url).login()
        c.post_json("/api/patients", {"name": "Act Test", "phone": "069555000"})
        pid = _pid(c, "069555000")
        c.post_json("/api/patients", {"name": "Alt Om", "phone": "069555111"})

        # ---- профиль ----
        st, j = _act(c, pid, "/profile", {"name": " ", "phone": "069555000"})
        res.check("профиль без имени — 422, поле name", (st, j["code"], j.get("field")),
                  (422, "bad_card", "name"))
        st, j = _act(c, pid, "/profile", {"name": "Act Test", "birth_date": "2222-01-01"})
        res.check("дата в будущем — 422 bad_bd, поле", (st, j["code"], j.get("field")),
                  (422, "bad_bd", "birth_date"))
        st, j = _act(c, pid, "/profile", {"name": "Act Test", "idnp": "12"})
        res.check("кривой IDNP — 422 bad_idnp", (st, j["code"], j.get("field")), (422, "bad_idnp", "idnp"))
        st, j = _act(c, pid, "/profile", {"name": "Act Test Nou", "phone": "069555000",
                                          "birth_date": "1990-05-06", "lang": "ru",
                                          "notes": "n", "insurance": "CNAM"})
        # Возраст — от «сегодня» клиники, а не числом: число 36 покраснело бы
        # само в день рождения без единой правки кода
        today = clinic_today()
        age = today.year - 1990 - ((today.month, today.day) < (5, 6))
        res.check("профиль сохранён — ok_card и свежая фиша",
                  (st, j["code"], j["data"]["name"], j["data"]["profile"]["birth"],
                   j["data"]["profile"]["lang"], j["data"]["profile"]["age"],
                   [(pl["tone"], pl["text"]) for pl in j["data"]["hero"]["pills"]]),
                  (200, "ok_card", "Act Test Nou", "06.05.1990", "ru", age,
                   [("green", "Pacient activ"), ("green", "CNAM")]))
        res.check("правка видна и при новом открытии фиши", _card(c, pid)["name"], "Act Test Nou")
        st, j = _act(c, pid, "/profile", {"name": "Act Test Nou", "phone": "069 555 111"})
        res.check("чужой номер — сохранено, но названо вслух (warn)",
                  (st, j["code"], j["tone"]), (200, "ok_tel_dup", "warn"))
        res.check("повторное сохранение того же — тождественно",
                  _act(c, pid, "/profile", {"name": "Act Test Nou", "phone": "069 555 111"})[1]["code"],
                  "ok_tel_dup")

        # ---- медик курант из шапки фиши ----
        # своим маршрутом: /profile пишет ВСЕ поля, отсутствующее стирается — одним полем снёс бы профиль
        _act(c, pid, "/profile", {"name": "Act Test Nou", "phone": "069555000",
                                  "birth_date": "1990-05-06", "insurance": "CNAM",
                                  "notes": "n", "lang": "ru"})
        keep = ("name", "phone", "birth", "insurance", "notes", "lang")
        before = {k: _card(c, pid)["profile"][k] for k in keep}
        doc = _card(c, pid)["options"]["doctors"][1]
        st, j = _act(c, pid, "/doctor", {"doctor": "Dr. Nimeni"})
        res.check("врач не из клиники — 422 bad_card, поле primary_doctor, без фиши",
                  (st, j["code"], j.get("field"), "data" in j), (422, "bad_card", "primary_doctor", False))
        st, j = _act(c, pid, "/doctor", {"doctor": doc})
        res.check("врач сохранён одним полем — ok_card, остальной профиль цел",
                  (st, j["code"], j["data"]["profile"]["primary_doctor"],
                   {k: j["data"]["profile"][k] for k in keep}),
                  (200, "ok_card", doc, before))
        res.check("смена врача — строка летописи со своим текстом",
                  [a["text"] for a in j["data"]["activity"]["items"] if a["kind"] == "profile"][:1],
                  [f"Medic curant: {doc}"])
        st, j = _act(c, pid, "/doctor", {"doctor": ""})
        res.check("пусто — врач снят, остальное цело",
                  (st, j["data"]["profile"]["primary_doctor"], {k: j["data"]["profile"][k] for k in keep}),
                  (200, "", before))
        # врача, которого клиника уже убрала из списка, фиша хранит; повторный
        # выбор того же имени (стоит в шапке первым) не отбивается
        con = sqlite3.connect(str(s.dir / "dental.db"))
        try:
            con.execute("UPDATE patients SET primary_doctor = 'Dr. Plecat' WHERE id = ?", (pid,))
            con.commit()
        finally:
            con.close()
        st, j = _act(c, pid, "/doctor", {"doctor": "Dr. Plecat"})
        res.check("прежний врач не из списка — пересохранение тождественно",
                  (st, j["data"]["profile"]["primary_doctor"]), (200, "Dr. Plecat"))

        # ---- архив ----
        st, j = _act(c, pid, "/archive", {"on": True})
        res.check("в архив — ok_arh, archived", (st, j["code"], j["data"]["archived"]), (200, "ok_arh", True))
        st, j = _act(c, pid, "/archive", {"on": False})
        res.check("из архива — ok_unarh", (st, j["code"], j["data"]["archived"]), (200, "ok_unarh", False))

        # ---- предупреждения ----
        st, j = _act(c, pid, "/alerts", {"kind": "zzz", "text": "x"})
        res.check("чужой вид — 422", (st, j["code"], j.get("field")), (422, "bad_card", "text"))
        st, j = _act(c, pid, "/alerts", {"kind": "allergy", "text": "  Latex  "})
        res.check("предупреждение добавлено, в шапке пилюля",
                  (st, j["code"], [(a["kind"], a["text"]) for a in j["data"]["alerts"]],
                   ("orange", "Latex") in [(pl["tone"], pl["text"]) for pl in j["data"]["hero"]["pills"]]),
                  (200, "ok_card", [("allergy", "Latex")], True))
        aid = j["data"]["alerts"][0]["id"]
        st, j = _act(c, pid, f"/alerts/{aid}/delete")
        res.check("удалено — тихий успех, список пуст", (st, j["code"], j["data"]["alerts"]), (200, "", []))
        # снятие предупреждения — строка летописи (закон 195: кто снял аллергию); удаление
        # по чужому id фишей не отвечает — это было бы чтение мимо журнала доступа
        res.check("снятие — одна строка летописи: текст, имя вошедшего, значок",
                  [(a["text"], a["who"], a["icon"]) for a in j["data"]["activity"]["items"]
                   if a["kind"] == "alert_del"],
                  [("Atenționare ștearsă: Latex", "Director", "trash")])
        feed = _feed(c, pid)
        res.check("уже снятое (вторая вкладка) — 404 alert_gone без фиши",
                  _gone(c, pid, f"/alerts/{aid}/delete"),
                  (404, "alert_gone", True, False))
        c.post_json("/api/patients", {"name": "Alt Alerta", "phone": "069555777"})
        pid_alt = _pid(c, "069555777")
        oid = _act(c, pid_alt, "/alerts", {"kind": "info", "text": "Străin"})[1]["data"]["alerts"][0]["id"]
        res.check("чужое предупреждение через свою фишу — отказ, у владельца осталось",
                  (_gone(c, pid, f"/alerts/{oid}/delete"),
                   [a["text"] for a in _card(c, pid_alt)["alerts"]]),
                  ((404, "alert_gone", True, False), ["Străin"]))
        res.check("отказы не тронули ни летописи, ни журнала доступа", _feed(c, pid), feed)
        st, j = _act(c, pid, "/alerts", {"kind": "allergy", "text": "Iod"})
        aid = j["data"]["alerts"][0]["id"]
        res.check("второе снятие — тоже строкой в летописи, свежие первыми",
                  (c.post_json(f"/api/patients/{pid}/alerts/{aid}/delete", {}).msg,
                   [a["text"] for a in _feed(c, pid) if a["kind"] == "alert_del"]),
                  ("", ["Atenționare ștearsă: Iod", "Atenționare ștearsă: Latex"]))

        # ---- анамнез ----
        st, j = _act(c, pid, "/anamneza", {"flags": [], "boli": "  "})
        res.check("пустой опросник на пустом — 422 bad_anam", (st, j["code"]), (422, "bad_anam"))
        st, j = _act(c, pid, "/anamneza", {"flags": ["hiv", "zzz"], "anestezie": "lipotimie"})
        res.check("анамнез сохранён: чужой флаг отброшен, риски посчитаны",
                  (st, j["code"], j["data"]["anamneza"]["flags"], j["data"]["anamneza"]["n_risk"],
                   j["data"]["anamneza"]["state"]), (200, "ok_anam", ["hiv"], 2, "risk"))
        st, j = _act(c, pid, "/anamneza", {"flags": []})
        res.check("пустое пересохранение существующего — законное снятие, ok_anam",
                  (st, j["code"], j["data"]["anamneza"]["state"]), (200, "ok_anam", "ok"))

        # ---- план ----
        st, j = _act(c, pid, "/plan", {"procedure": "  "})
        res.check("позиция без процедуры — 422, поле", (st, j["code"], j.get("field")),
                  (422, "bad_card", "procedure"))
        st, j = _act(c, pid, "/plan", {"procedure": "Plombă", "tooth": "99", "price": "5000000",
                                       "due_date": "cândva"})
        it = j["data"]["plan"]["items"][0]
        res.check("позиция добавлена: чужой зуб и кривой срок обнулены, цена срезана",
                  (st, j["code"], it["procedure"], it["tooth"], it["price"], it["due"],
                   it["status"], it["next"], it["deletable"], j["data"]["kpi"]["active"]),
                  (200, "ok_card", "Plombă", None, 1000000, "", "planificat", "in_lucru", True, 1))
        iid = it["id"]
        st, j = _act(c, pid, f"/plan/{iid}/status", {"to": "finalizat"})
        res.check("запрещённое ребро — 409 bad_card", (st, j["code"]), (409, "bad_card"))
        st, j = _act(c, pid, f"/plan/{iid}/status", {"to": "in_lucru"})
        res.check("Începe — тихий успех, статус и кнопки обновились",
                  (st, j["code"], j["data"]["plan"]["items"][0]["status"],
                   j["data"]["plan"]["items"][0]["next"]), (200, "", "in_lucru", "finalizat"))
        st, j = _act(c, pid, f"/plan/{iid}/delete")
        res.check("удалить начатую — 409 bad_pdel", (st, j["code"]), (409, "bad_pdel"))
        st, j = _act(c, pid, f"/plan/{iid}/status", {"to": "refuzat", "motiv": "  "})
        res.check("отказ без причины — 422 bad_refuz, поле motiv", (st, j["code"], j.get("field")),
                  (422, "bad_refuz", "motiv"))
        st, j = _act(c, pid, f"/plan/{iid}/status", {"to": "refuzat", "motiv": "nu vrea"})
        res.check("отказ с причиной — ok_refuz, вкладка отказов, прогресс 0/0",
                  (st, j["code"], j["data"]["plan"]["items"][0]["motiv"],
                   j["data"]["plan"]["default_tab"], j["data"]["plan"]["n_track"]),
                  (200, "ok_refuz", "nu vrea", "refuzat", 0))
        st, j = _act(c, pid, "/plan", {"procedure": "Coroană", "price": "700"})
        iid2 = j["data"]["plan"]["items"][0]["id"]
        st, j = _act(c, pid, f"/plan/{iid2}/delete")
        res.check("удалить нетронутую — можно, тихо", (st, j["code"], len(j["data"]["plan"]["items"])),
                  (200, "", 1))
        res.check("уже удалённая позиция — 404 plan_gone без фиши; строка одна",
                  (*_gone(c, pid, f"/plan/{iid2}/delete"),
                   sum(a["text"] == "Plan: - Coroană" for a in _feed(c, pid))),
                  (404, "plan_gone", True, False, 1))
        res.check("чужая позиция — 409", _act(c, pid, "/plan/9999/status", {"to": "in_lucru"})[0], 409)

        # ---- платежи ----
        st, j = _act(c, pid, "/payments", {"amount": "abc"})
        res.check("сумма не числом — 422, поле amount", (st, j["code"], j.get("field")),
                  (422, "bad_pay", "amount"))
        res.check("нулевая — 422", _act(c, pid, "/payments", {"amount": "0"})[1]["code"], "bad_pay")
        res.check("чужой метод — 422",
                  _act(c, pid, "/payments", {"amount": "10", "method": "crypto"})[1]["code"], "bad_pay")
        st, j = _act(c, pid, "/payments", {"amount": "250", "method": "card", "note": "avans"})
        res.check("платёж записан — ok_pay, аванс в сальдо и в шапке",
                  (st, j["code"], j["data"]["finance"]["sold"], j["data"]["finance"]["debt"],
                   j["data"]["finance"]["payments"][0]["amount"],
                   ("green", "Avans: 250 MDL") in [(pl["tone"], pl["text"]) for pl in j["data"]["hero"]["pills"]]),
                  (200, "ok_pay", {"kind": "plus", "amount": 250}, -250, 250, True))
        pay_id = j["data"]["finance"]["payments"][0]["id"]
        st, j = _act(c, pid, f"/payments/{pay_id}/delete")
        res.check("директор удаляет платёж — pay_del, след в летописи",
                  (st, j["code"], j["data"]["finance"]["payments"],
                   any("ștearsă" in a["text"] for a in j["data"]["activity"]["items"])),
                  (200, "pay_del", [], True))
        res.check("уже удалённый платёж — 404 pay_gone, а не «Plata a fost ștearsă»; строка одна",
                  (*_gone(c, pid, f"/payments/{pay_id}/delete"),
                   sum(a["kind"] == "pay_del" for a in _feed(c, pid))),
                  (404, "pay_gone", True, False, 1))

        # ---- документы ----
        r = c.post_file(f"/api/patients/{pid}/documents", "file", "rx.png", PNG, mime="image/png",
                        category="radiografie")
        j = _j(r)
        res.check("документ загружен — ok_doc, картинка у себя",
                  (r.status, j["code"], [(x["filename"], x["view"], x["category"]) for x in j["data"]["documents"]]),
                  (200, "ok_doc", [("rx.png", "img", "radiografie")]))
        doc_id = j["data"]["documents"][0]["id"]
        res.ok("файл отдаётся старым маршрутом", c.get(f"/admin/doc/{doc_id}").status == 200, "нет")
        r = c.post_file(f"/api/patients/{pid}/documents", "file", "gol.txt", b"", category="alt")
        res.check("пустой файл — 422 bad_doc", (r.status, _j(r)["code"], _j(r).get("field")),
                  (422, "bad_doc", "file"))
        r = c.post_file(f"/api/patients/{pid}/documents", "file", "virus.exe", b"MZ" + b"x" * 10)
        exe_id = _j(r)["data"]["documents"][0]["id"]
        j = _j(c.post_json(f"/api/documents/{exe_id}/open", {}))
        res.check("открыть .exe программой нельзя — opened false, причина ext",
                  (j["ok"], j["data"]), (True, {"opened": False, "reason": "ext"}))
        j = _j(c.post_json("/api/documents/9999/open", {}))
        res.check("чужой документ — opened false, missing", j["data"]["reason"], "missing")
        st, j = _act(c, pid, f"/documents/{exe_id}/delete")
        res.check("документ удалён — тихо, остался один", (st, [x["id"] for x in j["data"]["documents"]]),
                  (200, [doc_id]))

        # ---- бланки со статусом: tipărit — из летописи, semnat — скан своей категории ----
        forms = {f["key"]: f for f in j["data"]["forms"]}
        res.check("пять бланков, ни один не печатался и не подписан",
                  (sorted(forms), [f["printed"] for f in forms.values()],
                   [f["signed"] for f in forms.values()]),
                  (["acord195", "acord_plan", "chestionar", "deviz", "fisa043"], [""] * 5, [None] * 5))
        c.get(f"/admin/patient/{pid}/plan-acord")
        forms = {f["key"]: f for f in _j(c.get(f"/api/patients/{pid}"))["data"]["forms"]}
        res.ok("после печати acord informat — дата печати, остальные пусты",
               forms["acord_plan"]["printed"] and not forms["acord195"]["printed"],
               f"{forms['acord_plan']} / {forms['acord195']}")
        r = c.post_file(f"/api/patients/{pid}/documents", "file", "acord-semnat.png", PNG,
                        mime="image/png", category="acord_plan")
        j = _j(r)
        forms = {f["key"]: f for f in j["data"]["forms"]}
        signed_id = j["data"]["documents"][0]["id"]
        res.check("скан категории acord_plan = подписан; план после подписи не менялся",
                  (forms["acord_plan"]["signed"]["doc_id"], forms["acord_plan"]["stale"],
                   j["data"]["documents"][0]["category_label"]),
                  (signed_id, False, "Acord informat la plan — semnat"))
        st, j = _act(c, pid, "/plan", {"tooth": "26", "procedure": "Obturație 26", "price": "900"})
        forms = {f["key"]: f for f in j["data"]["forms"]}
        res.check("позиция, добавленная ПОСЛЕ подписи, — план изменён после подписи",
                  (st, forms["acord_plan"]["stale"], forms["acord_plan"]["n_active"]),
                  (200, True, 1))
        res.ok("опросник: статус — когда введён в фишу (выше в наборе), скана нет",
               forms["chestionar"]["filled"] != "" and forms["chestionar"]["signed"] is None
               and forms["chestionar"]["printed"] == "",
               f"{forms['chestionar']}")
        res.check("уже удалённый документ — 404 doc_gone без фиши; строка одна",
                  (*_gone(c, pid, f"/documents/{exe_id}/delete"),
                   sum(a["text"] == "Document șters: virus.exe" for a in _feed(c, pid))),
                  (404, "doc_gone", True, False, 1))

        # ---- запись ----
        j = _j(c.get(f"/api/patients/{pid}/slots?date={_d(3)}&doctor=d2&service=consult"))
        res.ok("часы врача на дату — список HH:MM", j["ok"] and len(j["data"]["slots"]) > 5
               and re.fullmatch(r"\d\d:\d\d", j["data"]["slots"][0]), f"{j}")
        res.check("свободные старты предлагаются через четверть часа",
                  sorted({t[3:] for t in j["data"]["slots"]}), ["00", "15", "30", "45"])
        st, j = _act(c, pid, "/appoint", {"date": _d(3), "time": "09:07", "doctor": "d2", "service": "consult"})
        res.check("минута не по сетке стартов — 422 bad", (st, j["code"]), (422, "bad"))
        res.check("врач не по услуге — пусто",
                  _j(c.get(f"/api/patients/{pid}/slots?date={_d(3)}&doctor=d3&service=long"))["data"]["slots"], [])
        st, j = _act(c, pid, "/appoint", {"date": "x", "time": "09:00", "doctor": "d2", "service": "consult"})
        res.check("кривая дата — 422 bad", (st, j["code"], j.get("field")), (422, "bad", "time"))
        st, j = _act(c, pid, "/appoint", {"date": _d(-1), "time": "09:00", "doctor": "d2", "service": "consult"})
        res.check("прошедший час — 409 past", (st, j["code"]), (409, "past"))
        st, j = _act(c, pid, "/appoint", {"date": _d(3), "time": "09:00", "doctor": "d1", "service": "consult"})
        res.check("архивный врач — 409 bad_off", (st, j["code"]), (409, "bad_off"))
        st, j = _act(c, pid, "/appoint", {"date": _d(3), "time": "23:00", "doctor": "d2", "service": "consult"})
        res.check("вне часов клиники — 422 outside", (st, j["code"]), (422, "outside"))
        st, j = _act(c, pid, "/appoint", {"date": _d(3), "time": "09:00", "doctor": "d2", "service": "consult"})
        res.check("запись из фиши — ok, визит в истории, а в счёт ещё не идёт",
                  (st, j["code"], j["data"]["visits"]["n_total"], j["data"]["kpi"]["visits"],
                   j["data"]["hero"]["next"]["time"], j["data"]["visits"]["history"][0]["is_next"]),
                  (200, "ok", 1, 0, "09:00", True))
        st, j = _act(c, pid, "/appoint", {"date": _d(3), "time": "09:00", "doctor": "d3", "service": "consult"})
        res.check("тот же час у пациента — 409 dup", (st, j["code"]), (409, "dup"))
        res.ok("визит виден в журнале дня",
               "Act Test Nou" in [r["name"] for r in day_model(c, _d(3))["list"]], "нет")

        # ---- зуб из фиши и журнал доступа ----
        # свежая фиша едет в ответе записи: GET фиши — ОТКРЫТИЕ, ложное «Fișa deschisă» в журнале 195
        c.post_json("/api/patients", {"name": "Dinte Jurnal", "phone": "069555444"})
        pt = _pid(c, "069555444")
        _card(c, pt)
        res.check("фиша открыта один раз — одна строка журнала доступа", _opens(c, pt), 1)
        implant = {"state": "implant", "state0": "ok", "note": "", "doctor": "",
                   "surfaces": {}, "marks": []}
        r = c.post_json(f"/api/patients/{pt}/teeth/36?card=1", implant)
        j = _j(r)
        res.check("зуб из фиши: модель и свежая фиша в одном ответе (пилюля, летопись)",
                  (r.status, j["code"], j["data"]["teeth"]["36"]["state"],
                   [pl["text"] for pl in j["data"].get("card", {}).get("hero", {}).get("pills", [])],
                   j["data"].get("card", {}).get("activity", {}).get("items", [{}])[0].get("text"),
                   j["data"].get("card", {}).get("activity", {}).get("views")),
                  (200, "ok_card", "implant", ["Pacient activ", "1 implant"],
                   "Dinte 36: Implant", False))
        res.check("запись зуба из фиши журнал доступа не тронула", _opens(c, pt), 1)
        j = _j(c.post_json(f"/api/patients/{pt}/teeth/36?card=1&views=1",
                           {**implant, "state0": "implant"}))
        acts = j["data"].get("card", {}).get("activity", {})
        res.check("фиша в ответе — в режиме ленты запроса (?views=1: с просмотрами)",
                  (acts.get("views"), sum(a["kind"] == "view" for a in acts.get("items", [])),
                   _opens(c, pt)), (True, 1, 1))
        j = _j(c.post_json(f"/api/patients/{pt}/teeth/36", {**implant, "state0": "implant"}))
        res.check("без ?card=1 (детальная страница) — только модель, фиши в ответе нет",
                  (j["code"], "card" in j["data"]), ("ok_card", False))
        r = c.post_json(f"/api/patients/{pt}/teeth/99?card=1", implant)
        res.check("отказ записи — 422 без данных, журнал не тронут",
                  (r.status, "data" in _j(r), _opens(c, pt)), (422, False, 1))
        _card(c, pt)
        res.check("настоящее открытие фиши пишется, как прежде", _opens(c, pt), 2)

        # ---- стирание ----
        st, j = _act(c, pid, "/erase", {"confirm": "nu"})
        res.check("без слова — 422 bad_erase, поле confirm", (st, j["code"], j.get("field")),
                  (422, "bad_erase", "confirm"))
        st, j = _act(c, pid, "/erase", {"confirm": "sterg"})
        res.check("фиша с лечением — обезличена, ok_anon",
                  (st, j["code"], j["data"]["profile"]["phone"], j["data"]["profile"]["idnp"]),
                  (200, "ok_anon", "", ""))
        # будущая запись обезличенного висела бы в «De confirmat — sunați» без телефона
        # и держала час врача
        row = next(r for r in day_model(c, _d(3))["list"]
                   if r["time"] == "09:00" and not r["is_note"])
        res.check("будущая запись обезличенного отменена: час свободен, звонить некому",
                  (row["status"], j["data"]["visits"]["live"], j["data"]["hero"]["next"]),
                  ("cancelled", [], None))
        c.post_json("/api/patients", {"name": "Doar Contact", "phone": "069555222"})
        pid2 = _pid(c, "069555222")
        st, j = _act(c, pid2, "/erase", {"confirm": "STERG"})
        res.check("контакт без лечения — удалён, адрес списка",
                  (st, j["code"], j["data"]), (200, "ok_del", {"url": "/admin/search?msg=ok_del"}))
        res.check("фиши больше нет — 404", c.get(f"/api/patients/{pid2}").status, 404)

        # ---- охрана ----
        anon = Client(s.url)
        res.check("без входа действие — 401", anon.post_json(f"/api/patients/{pid}/alerts", {}).status, 401)
        res.check("чужой Origin — 403",
                  c.post_json(f"/api/patients/{pid}/alerts", {"kind": "info", "text": "x"},
                              headers={"Origin": "http://evil.example"}).status, 403)
        c.post_json("/api/patients", {"name": "Nu Json", "phone": "069555224"})
        res.check("не JSON — 422", c.post(f"/api/patients/{_pid(c, '069555224')}/profile", name="X").status, 422)

    # право удалять платёж — только у директора (ветка PIN-файла, как у клиники)
    s = Server(env={"ADMIN_KEY": ""})
    with s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana", "role": "receptie", "pin": "2222"})
        boss.post_json("/api/patients", {"name": "Bani Test", "phone": "069555333"})
        pid = _pid(boss, "069555333")
        rec = Client(s.url)
        rec.post("/admin/login", password="2222", next="/admin")
        st, j = _act(rec, pid, "/payments", {"amount": "100", "method": "numerar"})
        res.check("регистратура записывает платёж", (st, j["code"], j["data"]["finance"]["can_delete"]),
                  (200, "ok_pay", False))
        # автор события — ИМЯ вошедшего и через JSON (main._identify): иначе летопись подписывала бы
        # действия API «recepție», и журнал по 195-му называл бы не того, кто принял деньги
        res.check("летопись подписана именем вошедшего, а не «recepție»",
                  (j["data"]["activity"]["items"][0]["who"],
                   j["data"]["finance"]["payments"][0]["taken_by"]), ("Ana", "Ana"))
        pay_id = j["data"]["finance"]["payments"][0]["id"]
        st, j = _act(rec, pid, f"/payments/{pay_id}/delete")
        res.check("регистратура не удаляет — 403 no_access", (st, j["code"]), (403, "no_access"))
        st, j = _act(boss, pid, f"/payments/{pay_id}/delete")
        res.check("директор удаляет — pay_del", (st, j["code"], j["data"]["finance"]["can_delete"]),
                  (200, "pay_del", True))
        st, j = _act(rec, pid, "/alerts", {"kind": "allergy", "text": "Penicilină"})
        st, j = _act(rec, pid, f"/alerts/{j['data']['alerts'][0]['id']}/delete")
        res.check("снятие предупреждения подписано именем снявшего (ветка PIN, как у клиники)",
                  [(a["text"], a["who"]) for a in j["data"]["activity"]["items"] if a["kind"] == "alert_del"],
                  [("Atenționare ștearsă: Penicilină", "Ana")])
        res.ok("регистратуре фиша открыта", _card(rec, pid)["name"] == "Bani Test", "закрыта")


def suite_long_history(res: Result) -> None:
    """История визитов едет целиком: старый визит и его консультация открываются из фиши."""
    with Server() as s:
        c = Client(s.url).login()
        for i in range(11):
            c.post_json("/api/schedule/appointments", {
                "date": _d(-7 * (i + 1)), "time": "10:00", "doctor": "d2", "service": "consult",
                "name": "Istoric Lung", "phone": "069000222"})
        v = _card(c, _pid(c, "069000222"))["visits"]
        res.check("одиннадцать визитов — одиннадцать строк, до кнопки видно восемь",
                  (len(v["history"]), v["n_total"], v.get("shown")), (11, 11, 8))
        res.check("последняя строка — самый старый визит", v["history"][-1]["when"], f"{_dmy(-77)} 10:00")


def suite_two_pc(res: Result) -> None:
    """Два ПК: форма со старыми значениями пишет только тронутое; то же поле изменил другой — отказ словами."""
    with Server() as s:
        c = Client(s.url).login()
        c.post_json("/api/patients", {"name": "Doua Pc", "phone": "069555700"})
        pid = _pid(c, "069555700")

        # ---- профиль ----
        base = {"name": "Doua Pc", "phone": "069555700", "notes": "", "address": "", "lang": "ro"}
        _act(c, pid, "/profile", {**base, "address": "str. Alta 2"})
        st, j = _act(c, pid, "/profile", {**base, "notes": "sună seara", "was": {"notes": ""}})
        pr = _card(c, pid)["profile"]
        res.check("профиль: тронута заметка — адрес второго ПК цел",
                  (st, j["code"], pr["address"], pr["notes"]), (200, "ok_card", "str. Alta 2", "sună seara"))
        st, j = _act(c, pid, "/profile", {"address": "str. Mea 1", "notes": "x", "was": {"address": "", "notes": "sună seara"}})
        res.check("профиль: адрес изменил другой — 409, назван с новым значением, фиши в ответе нет",
                  (st, j["code"], j["data"], "Adresă" in j["text"], "str. Alta 2" in j["text"], "Notițe" in j["text"]),
                  (409, "card_stale", {"now": {"address": "str. Alta 2"}}, True, True, False))
        res.check("отказ не записал и соседнее поле", _card(c, pid)["profile"]["notes"], "sună seara")
        st, j = _act(c, pid, "/profile", {"address": "str. Mea 1", "was": {"address": "str. Alta 2"}})
        res.check("со свежим значением — записано", (st, _card(c, pid)["profile"]["address"]), (200, "str. Mea 1"))
        res.check("своё же повторное сохранение — не «устарело»",
                  _act(c, pid, "/profile", {"address": " str. Mea 1", "was": {"address": "str. Alta 2"}})[1]["code"], "ok_card")
        _act(c, pid, "/profile", {"birth_date": "1990-05-06", "lang": "ru", "was": {"birth_date": "", "lang": "ro"}})
        st, j = _act(c, pid, "/profile", {"notes": "", "was": {"notes": "sună seara"}})
        res.check("стёртое поле стирается, дата, возраст и язык целы",
                  [j["data"]["profile"][k] for k in ("notes", "birth", "lang", "address")],
                  ["", "06.05.1990", "ru", "str. Mea 1"])
        st, j = _act(c, pid, "/profile", {"name": "", "was": {"name": "Doua Pc"}})
        res.check("тронутое имя стёрто — прежний отказ", (st, j["code"]), (422, "bad_card"))
        st, j = _act(c, pid, "/profile", {**base})
        res.check("старая вкладка без `was` — форма целиком, как прежде",
                  (st, _card(c, pid)["profile"]["address"]), (200, ""))

        # ---- анамнез ----
        _act(c, pid, "/anamneza", {"flags": ["cardio"], "alergii": "Lidocaină"})
        st, j = _act(c, pid, "/anamneza", {"flags": ["diabet"], "alergii": "", "boli": "ulcer", "was": {"flags": [], "boli": ""}})
        an = _card(c, pid)["anamneza"]
        res.check("анамнез: аллергия и «cardio» второго ПК целы, своё добавлено",
                  (st, sorted(an["flags"]), an["texts"]["alergii"], an["texts"]["boli"]),
                  (200, ["cardio", "diabet"], "Lidocaină", "ulcer"))
        st, j = _act(c, pid, "/anamneza", {"flags": ["diabet"], "alergii": "latex", "was": {"alergii": ""}})
        res.check("анамнез: ту же аллергию изменил другой — 409 с её текстом",
                  (st, j["code"], j["data"], "Lidocaină" in j["text"]),
                  (409, "card_stale", {"now": {"alergii": "Lidocaină"}}, True))
        st, j = _act(c, pid, "/anamneza", {"flags": ["cardio"], "was": {"flags": ["cardio", "diabet"]}})
        res.check("снятый флажок снят", _card(c, pid)["anamneza"]["flags"], ["cardio"])
        st, j = _act(c, pid, "/anamneza", {"flags": ["niciuna"], "was": {"flags": []}})
        res.check("«ничем не болею» поверх чужого «cardio» — 409, запись цела",
                  (st, j["code"], j["data"], "cardiovasculare" in j["text"], _card(c, pid)["anamneza"]["flags"]),
                  (409, "card_stale", {"now": {"flags": ["cardio"]}}, True, ["cardio"]))
        st, j = _act(c, pid, "/anamneza", {"flags": ["niciuna"], "was": {"flags": ["cardio"]}})
        res.check("то же со свежими флажками — записано", _card(c, pid)["anamneza"]["flags"], ["niciuna"])
        st, j = _act(c, pid, "/anamneza", {"flags": ["niciuna", "hiv"], "was": {"flags": ["niciuna"]}})
        res.check("«ничем» вместе со своим флажком — прежний отказ", (st, j["code"]), (422, "bad_anam_none"))

        # ---- прикус ----
        _act(c, pid, "/ocluzie", {"angle_dr": "I", "overjet": "3,5"})
        st, j = _act(c, pid, "/ocluzie", {"nota": "abraziune", "was": {"nota": ""}})
        oc = j["data"]["ocluzie"]["fields"]
        res.check("прикус: запись второго ПК цела", (st, oc["angle_dr"], oc["nota"]), (200, "I", "abraziune"))
        now_mm = oc["overjet"]
        for path in ("/ocluzie", "/ocluzie?odo=1&card=1"):
            st, j = _act(c, pid, path, {"overjet": "5", "was": {"overjet": ""}})
            res.check(f"прикус: то же поле изменил другой — 409 ({path})",
                      (st, j["code"], j["data"]), (409, "card_stale", {"now": {"overjet": now_mm}}))
        st, j = _act(c, pid, "/ocluzie", {"overjet": "3,5", "was": {"overjet": ""}})
        res.check("прикус: то же число другой записью — не «устарело»", st, 200)

        # ---- дневник визита ----
        c.post_json("/api/schedule/appointments", {"date": _d(1), "time": "09:00", "doctor": "d2", "service": "consult",
                                                  "name": "Doua Pc", "phone": "069555700"})
        aid = _aid(c, _d(1))

        def visit(body: dict):
            r = c.post_json(f"/api/visits/{aid}", body)
            return r.status, _j(r)

        def record() -> dict:
            return _j(c.get(f"/api/visits/{aid}"))["data"]["record"]

        visit({"diagnostic": "Pulpită 26", "acuze": "Durere"})
        st, j = visit({"acuze": "", "diagnostic": "", "tratament": "Obturație", "was": {"tratament": ""}})
        res.check("дневник: диагноз второго ПК цел",
                  (st, j["code"], record()["diagnostic"], record()["acuze"], record()["tratament"]),
                  (200, "ok_visit", "Pulpită 26", "Durere", "Obturație"))
        st, j = visit({"diagnostic": "Carie 26", "was": {"diagnostic": ""}})
        res.check("дневник: ту же графу изменил другой — 409, не записано",
                  (st, j["code"], j["data"], "Pulpită 26" in j["text"], record()["diagnostic"]),
                  (409, "card_stale", {"now": {"diagnostic": "Pulpită 26"}}, True, "Pulpită 26"))
        st, j = visit({"acuze": "", "diagnostic": "", "tratament": "", "was": {
            "acuze": "Durere", "diagnostic": "Pulpită 26", "tratament": "Obturație"}})
        res.check("дневник: стёрто всё — прежний отказ", (st, j["code"]), (422, "bad_visit"))


def suite_plan_keys(res: Result) -> None:
    """Позиция плана хранит ключ услуги прайса и врача по id (по ним считаются
    техкарта, лаборатория и % врача): ключ — только у позиции, взятой из прайса
    и не дописанной; свободный текст — NULL; смена статуса ключей не трогает;
    позиции без ключей запуск не дозаполняет догадкой по тексту. Ключи едут в
    ответе фиши, в плане зуба и в выгрузке по 195-му."""
    s1 = Server(keep_dir=True)
    try:
        with s1:
            c = Client(s1.url).login()
            pid = new_patient(c, "Plan Keys", "069555010")

            def add(body: dict) -> dict:
                st, j = _act(c, pid, "/plan", body)
                assert j["code"] == "ok_card", j
                return max(j["data"]["plan"]["items"], key=lambda it: it["id"])

            def keys(it: dict) -> tuple:
                return it["procedure"], it["service_id"], it["doctor_id"], it["doctor"]

            it = add({"procedure": "Igienizare", "service_id": "hygiene", "doctor": "Dr. Activ Doi"})
            res.check("из прайса: ключ услуги и врач по id рядом со снимками", keys(it),
                      ("Igienizare", "hygiene", "d2", "Dr. Activ Doi"))
            picked = it["id"]
            res.check("свободный текст: без ключа услуги; без врача — без id",
                      keys(add({"procedure": "Obturație 26 MO", "tooth": "26"})),
                      ("Obturație 26 MO", None, None, ""))
            res.check("взяли из прайса и дописали — уже свободный текст",
                      keys(add({"procedure": "Igienizare + fluorizare", "service_id": "hygiene",
                                "doctor": "Dr. Activ Trei"})),
                      ("Igienizare + fluorizare", None, "d3", "Dr. Activ Trei"))
            res.check("чужой ключ услуги не пишется",
                      keys(add({"procedure": "Igienizare", "service_id": "zzz"}))[1], None)
            res.check("ключ по русскому имени той же услуги",
                      keys(add({"procedure": "Гигиена", "service_id": "hygiene"}))[1], "hygiene")
            res.check("врач не из списка — снимок есть, id нет",
                      keys(add({"procedure": "Detartraj", "doctor": "Dr. Străin"}))[2:],
                      (None, "Dr. Străin"))
            res.check("выключенный врач — id тоже (DOCTORS, не ACTIVE_DOCTORS)",
                      keys(add({"procedure": "Control", "doctor": "Dr. Arhivat Unu"}))[2], "d1")

            for to, motiv in (("in_lucru", ""), ("finalizat", ""), ("in_lucru", ""),
                              ("refuzat", "nu vrea"), ("planificat", "")):
                st, j = _act(c, pid, f"/plan/{picked}/status", {"to": to, "motiv": motiv})
                assert st == 200, (to, j)
            it = next(x for x in j["data"]["plan"]["items"] if x["id"] == picked)
            res.check("смена статуса по всем рёбрам — ключи целы (поля в теле нет)",
                      (it["status"], it["service_id"], it["doctor_id"]), ("planificat", "hygiene", "d2"))

            r = c.post_json(f"/api/patients/{pid}/plan?odo=1",
                            {"procedure": "Igienizare", "tooth": "16", "service_id": "hygiene",
                             "doctor": "Dr. Activ Doi"})
            m = _j(r)["data"]
            card = _card(c, pid)
            res.check("одонтограмма несёт прайс фиши (подсказки диалога зуба)",
                      m.get("services"), card["plan_services"])
            row = max(card["plan"]["items"], key=lambda x: x["id"])
            res.check("план с зуба пишет те же ключи", (row["tooth"], row["service_id"], row["doctor_id"]),
                      (16, "hygiene", "d2"))

            z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
            plan = json.loads(z.read("date-pacient.json").decode("utf-8"))["plan_tratament"]
            res.check("выгрузка по 195-му: ключи в плане",
                      {(x["service_id"], x["doctor_id"]) for x in plan if x["id"] == picked},
                      {("hygiene", "d2")})

        con = sqlite3.connect(str(s1.dir / "dental.db"))
        try:
            con.execute("INSERT INTO plan_items(patient_id, procedure, doctor, created_at) "
                        "VALUES(?, 'Igienizare', 'Dr. Activ Doi', '2026-01-01T00:00:00+00:00')", (pid,))
            con.commit()
        finally:
            con.close()
        with Server(dir_=s1.dir) as s2:
            c = Client(s2.url).login()
            old = max(_card(c, pid)["plan"]["items"], key=lambda x: x["id"])
            res.check("позиция без ключей после перезапуска так и остаётся без них",
                      (old["procedure"], old["service_id"], old["doctor_id"]),
                      ("Igienizare", None, None))
    finally:
        s1.drop()


def suite_plan_edit(res: Result) -> None:
    """Правка позиции плана (`POST …/plan/{id}/edit`) и цена из прайса.

    Правка — только пока позиция «planificat», и это правило сервера: начатая,
    выполненная и отказанная отвечают 409 и не меняются. Тело несёт только
    тронутое: ключа нет — поле цело, пустая строка — стереть; непонятное
    значение — отказ с полем, а не молчаливая пустота. Летопись получает одну
    строку «что было › что стало» на правку и ни одной на пересохранение без
    правки. Ключи услуги и врача идут за текстом. Согласие, подписанное до
    правки, перестаёт покрывать план, а день появления позиции не меняется.
    Прайс форм плана: одна сумма — числом, диапазон и слова — подсказкой."""
    s = Server()
    cfg = json.loads(s.clinic.read_text(encoding="utf-8"))
    for svc in cfg["services"]:
        svc["price"] = {"orphan": "1 500 lei", "long": "1200–1800 MDL"}.get(svc["id"], svc["price"])
    s.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    with s:
        c = Client(s.url).login()
        pid = new_patient(c, "Plan Edit", "069555020")
        res.check("прайс форм плана: одна сумма — числом, диапазон и слова — подсказкой",
                  [(x["id"], x["label"], x["price"], x["price_hint"])
                   for x in _card(c, pid)["plan_services"]],
                  [("consult", "Consultație", None, "gratuit"),
                   ("pain", "Durere acută", None, "în aceeași zi"),
                   ("hygiene", "Igienizare", 1000, ""),
                   ("orphan", "Serviciu fără medic", 1500, ""),
                   ("long", "Tratament lung", None, "1200–1800 MDL")])
        m = _j(c.get(f"/api/patients/{pid}/odontogram"))["data"]
        res.check("окно плана с зуба получает тот же прайс с ценами",
                  m["services"], _card(c, pid)["plan_services"])

        def add(body: dict) -> int:
            st, j = _act(c, pid, "/plan", body)
            assert j["code"] == "ok_card", j
            return max(it["id"] for it in j["data"]["plan"]["items"])

        def row(iid: int) -> tuple:
            it = next(x for x in _card(c, pid)["plan"]["items"] if x["id"] == iid)
            return (it["tooth"], it["procedure"], it["doctor"], it["price"], it["due_date"],
                    it["service_id"], it["doctor_id"], it["status"])

        def edits() -> list[str]:
            return [a["text"] for a in _feed(c, pid) if a["kind"] == "plan_edit"]

        def edit(iid: int, body: dict, p: int | None = None) -> tuple:
            st, j = _act(c, p or pid, f"/plan/{iid}/edit", body)
            return st, j.get("code"), j.get("field"), bool(j.get("text")), "data" in j

        iid = add({"procedure": "Igienizare", "service_id": "hygiene", "tooth": "16",
                   "doctor": "Dr. Activ Doi", "price": "1000", "due_date": _d(5)})
        it = next(x for x in _card(c, pid)["plan"]["items"] if x["id"] == iid)
        res.check("позиция «planificat» называет себя правимой и отдаёт срок датой",
                  (it["editable"], it["due_date"], it["due"]), (True, _d(5), _dmy(5)))

        res.check("правка одной цены: удача со свежей фишей", edit(iid, {"price": "1200"}),
                  (200, "ok_pedit", None, True, True))
        res.check("прислана только цена — остальное цело, статус тот же", row(iid),
                  (16, "Igienizare", "Dr. Activ Doi", 1200, _d(5), "hygiene", "d2", "planificat"))
        res.check("летопись: что было и что стало", edits(),
                  ["Plan: Igienizare (dinte 16) — modificat: preț 1000 MDL › 1200 MDL"])

        same = {"tooth": "16", "procedure": "Igienizare", "service_id": "hygiene",
                "doctor": "Dr. Activ Doi", "price": "1200", "due_date": _d(5)}
        res.check("пересохранение без правки и пустое тело — тихий успех",
                  [edit(iid, same)[:2], edit(iid, {})[:2]], [(200, ""), (200, "")])
        res.check("пересохранение без правки строки в летопись не пишет", len(edits()), 1)

        st = edit(iid, {"tooth": "", "procedure": "Igienizare + fluor", "service_id": "hygiene",
                        "doctor": "Dr. Activ Trei", "price": "", "due_date": ""})[0]
        res.check("все поля разом: пустая строка стирает, дописанная процедура теряет ключ услуги, "
                  "врач получает свой id", (st, row(iid)),
                  (200, (None, "Igienizare + fluor", "Dr. Activ Trei", None, "", None, "d3", "planificat")))
        res.check("летопись называет каждое изменённое поле, новая процедура — последней", edits()[0],
                  f"Plan: Igienizare — modificat: dinte 16 › —; preț 1200 MDL › —; termen {_dmy(5)} › —; "
                  "medic Dr. Activ Doi › Dr. Activ Trei; procedură › Igienizare + fluor")
        edit(iid, {"procedure": "Tratament lung", "service_id": "long", "tooth": "36"})
        res.check("процедуру снова взяли из прайса — ключ услуги вернулся", row(iid)[:2] + row(iid)[5:6],
                  (36, "Tratament lung", "long"))
        edit(iid, {"procedure": "Гигиена"})
        res.check("процедура сменилась без ключа в теле — прежний ключ к новому тексту не подходит",
                  row(iid)[5], None)

        before = row(iid)
        res.check("непонятное значение — отказ с полем",
                  [edit(iid, body)[:3] for body in ({"tooth": "99"}, {"price": "abc"}, {"procedure": "  "},
                                                    {"due_date": "mâine"}, {"price": "1", "tooth": "x"})],
                  [(422, "bad_card", "tooth"), (422, "bad_card", "price"), (422, "bad_card", "procedure"),
                   (422, "bad_card", "due_date"), (422, "bad_card", "tooth")])
        res.check("отказ ничего не записал, даже понятное поле рядом с непонятным", row(iid), before)

        old = add({"procedure": "Igienizare", "service_id": "zzz", "price": "900"})
        edit(old, {"price": "950"})
        n = len(edits())
        code = edit(old, {"procedure": "Igienizare", "service_id": "hygiene"})[1]
        res.check("позиция без ключа услуги: правка цены и тот же текст с ключом его не дописывают",
                  (row(old)[3], row(old)[5], code, len(edits())), (950, None, "", n))

        closed = []
        for to, motiv in (("in_lucru", ""), ("finalizat", ""), ("in_lucru", ""), ("refuzat", "nu vrea")):
            assert _act(c, pid, f"/plan/{iid}/status", {"to": to, "motiv": motiv})[0] == 200, to
            flag = next(x["editable"] for x in _card(c, pid)["plan"]["items"] if x["id"] == iid)
            closed.append((to, flag) + edit(iid, {"price": "5"}))
        res.check("начатая, выполненная и отказанная позиция правку не принимает (409 со словами, без фиши)",
                  closed, [(to, False, 409, "bad_pedit", None, True, False)
                           for to in ("in_lucru", "finalizat", "in_lucru", "refuzat")])
        res.check("отбитая правка цену не тронула", row(iid)[3], before[3])
        _act(c, pid, f"/plan/{iid}/status", {"to": "planificat"})
        res.check("после «Reia» позиция снова правится", edit(iid, {"price": "700"})[1], "ok_pedit")

        other = new_patient(c, "Plan Edit Alt", "069555021")
        res.check("чужая и несуществующая позиция — 404 без фиши",
                  [edit(iid, {"price": "1"}, other)[:2] + edit(iid, {"price": "1"}, other)[4:],
                   edit(999999, {"price": "1"})[:2] + edit(999999, {"price": "1"})[4:]],
                  [(404, "plan_gone", False), (404, "plan_gone", False)])
        res.check("чужая позиция не изменилась", row(iid)[3], 700)

        def acord(p: int) -> tuple:
            f = next(x for x in _card(c, p)["forms"] if x["key"] == "acord_plan")
            return bool(f["signed"]), f["stale"]

        def stored(p: int, item: int) -> dict:
            z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{p}/export").raw))
            plan = json.loads(z.read("date-pacient.json").decode("utf-8"))["plan_tratament"]
            return next(x for x in plan if x["id"] == item)

        sp = new_patient(c, "Plan Semnat", "069555022")
        st, j = _act(c, sp, "/plan", {"procedure": "Coroană 26", "tooth": "26", "price": "3000"})
        sid = j["data"]["plan"]["items"][0]["id"]
        born = stored(sp, sid)
        # подпись — позже позиции хотя бы на секунду: даты в секундах, и позиция
        # той же секунды уже считается появившейся после подписи
        time.sleep(1.1)
        c.post_file(f"/api/patients/{sp}/documents", "file", "acord-semnat.pdf", PDF,
                    mime="application/pdf", category="acord_plan")
        res.check("подписанное согласие покрывает план", acord(sp), (True, False))
        edit(sid, {"price": "3000", "tooth": "26"}, sp)
        res.check("пересохранение без правки согласие не трогает", acord(sp), (True, False))
        edit(sid, {"price": "3500"}, sp)
        res.check("правка после подписи: план изменён после подписи", acord(sp), (True, True))
        now = stored(sp, sid)
        res.check("день появления позиции правка не меняет, день правки записан",
                  (now["created_at"] == born["created_at"], born.get("edited_at"), bool(now.get("edited_at"))),
                  (True, None, True))


def suite_switch(res: Result) -> None:
    """Фиша — узел React: номер фиши и режим ленты в рамке, плашка сервера по `?msg=`, право и на странице."""
    with Server() as s:
        c = Client(s.url).login()
        pid = new_patient(c, "Flag Card", "069777000")
        res.ok("без флага — тоже React (старой фиши нет)",
               '<div id="root" data-screen="patient_card"' in c.get(f"/admin/patient/{pid}").body,
               "узла нет")

    s = Server()
    with s:
        c = Client(s.url).login()
        pid = new_patient(c, "Flag Card", "069777000")
        page = c.get(f"/admin/patient/{pid}").body
        # подпись раздела печатает сам экран — сервер отдаёт пустую
        res.ok("узел React в рамке фиши",
               '<div id="root" data-screen="patient_card"' in page
               and f"fișa pacientului · #{pid}" not in page and "/static/js/bundle.js?v=" in page,
               "узла нет")
        params = json.loads(page.split("data-params=\"", 1)[1].split("\"", 1)[0]
                            .replace("&quot;", '"'))
        res.check("номер фиши — параметром узла, без режима ленты", params, {"pid": str(pid)})
        page_v = c.get(f"/admin/patient/{pid}?views=1").body
        params = json.loads(page_v.split("data-params=\"", 1)[1].split("\"", 1)[0]
                            .replace("&quot;", '"'))
        res.check("?views=1 — режим ленты параметром", params, {"pid": str(pid), "views": "1"})
        res.ok("старой разметки нет", "class='hero'" not in page and "id='plan'" not in page
               and "apptdlg" not in page, "две разметки")
        res.ok("не внутри #live", 'id="live"' not in page, "живой кусок")
        res.ok("?msg= на React-странице — плашка сервера",
               "dp_toast" in c.get(f"/admin/patient/{pid}?msg=ok_card").body, "плашки нет")
        res.check("чужая фиша — на список", c.get("/admin/patient/9999").status, 303)
        r = c.post_json(f"/api/patients/{pid}/teeth/11", {"state": "carie", "doctor": "Dr. Activ Doi",
                                                         "surfaces": []})
        res.ok("запись зуба через API доехала до модели одонтограммы",
               r.status == 200
               and _j(c.get(f"/api/patients/{pid}/odontogram"))["data"]["teeth"]["11"]["state"] == "carie",
               f"{r!r}")
        res.check("профиль правится через API",
                  _act(c, pid, "/profile", {"name": "Flag Card", "phone": "069777000"})[0], 200)
        res.check("без входа React-страница закрыта", Client(s.url).get(f"/admin/patient/{pid}").status, 303)

    s = Server(env={"ADMIN_KEY": ""})
    with s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana", "role": "receptie", "pin": "2222"})
        pid = new_patient(boss, "Flag Pin", "069777111")
        rec = Client(s.url)
        rec.post("/admin/login", password="2222", next="/admin")
        res.ok("регистратуре фиша открыта и по PIN",
               'data-screen="patient_card"' in rec.get(f"/admin/patient/{pid}").body, "закрыта")


def suite_doc_outlives_shell(res: Result) -> None:
    """Документ из фиши переживает закрытие задания движка; контроль — `os.startfile` в задании обязан погибнуть."""
    import sys
    import tempfile
    import time
    from pathlib import Path

    import jobstand
    from harness import _rmtree_settled

    if sys.platform != "win32":
        res.ok("не Windows — задания оболочки нет", True, "")
        return
    if (why := jobstand.doc_stand_missing()):
        # ВСЛУХ: зелёная строка без стенда читалась бы как «проверено»
        res.ok(f"ПРОПУЩЕНО: стенд документа — {why}", True, "")
        return
    root = Path(__file__).resolve().parents[1]
    try:
        limits = jobstand.shell_limits(root / "shell" / "src" / "engine.rs")
    except (OSError, ValueError) as e:
        res.ok("пределы задания оболочки читаются из engine.rs", False, str(e))
        return
    breakaway = jobstand.LIMITS["JOB_OBJECT_LIMIT_BREAKAWAY_OK"]
    python = getattr(sys, "_base_executable", sys.executable)
    passes = (
        ("пределы оболочки", limits, "shellopen", True),
        ("задание без права выхода", limits & ~breakaway, "shellopen", True),
        ("контроль: прежний os.startfile", limits, "startfile", False),
    )
    td = Path(tempfile.mkdtemp(prefix="dp_docjob_"))
    try:
        engine_py = td / "engine.py"
        engine_py.write_text(jobstand.OPEN_ENGINE, encoding="utf-8")
        for i, (name, flags, how, survives) in enumerate(passes):
            lab = td / str(i)
            lab.mkdir()
            # .vbs — классическая программа, как Word; запятая без пробелов — ловушка explorer
            doc = lab / "Radiografie,12.10.vbs"
            doc.write_text(jobstand.DOC_VBS.format(dir=lab), encoding="utf-16")
            said = lab / "said.txt"
            job = jobstand.Job(flags)
            engine = None
            try:
                engine = jobstand.start([python, str(engine_py), str(root / "bot"), how,
                                         str(doc), str(said)], suspended=True)
                job.add(engine)            # в задании до первой инструкции, как у `Engine::start`
                engine.resume()
                end = time.monotonic() + 20
                while not jobstand.beats(lab) and time.monotonic() < end:
                    time.sleep(0.05)
                text = said.read_text(encoding="utf-8") if said.exists() else "—"
                if not res.ok(f"{name}: документ открылся", jobstand.beats(lab) > 0,
                              f"обработчик не стучит 20 с; движок: {text}"):
                    continue
                if how != "startfile":
                    res.check(f"{name}: открытие без ошибки", text, "opened")
                job.close()                # оболочка закрылась
                res.ok(f"{name}: движок погашен вместе с заданием", engine.wait(5),
                       "задание не гасит — стенд ничего не доказал")
                time.sleep(0.6)
                before = jobstand.beats(lab)
                time.sleep(1.0)
                alive = jobstand.beats(lab) > before
                if survives:
                    res.ok(f"{name}: документ пережил закрытие DentPilot", alive,
                           "обработчик замолчал вместе с заданием — Word погиб бы "
                           "с несохранённой правкой")
                else:
                    res.ok("контроль: os.startfile гибнет вместе с заданием — стенд видит болезнь",
                           not alive, "обработчик os.startfile пережил задание: стенд "
                           "не отличает исправное от сломанного")
            finally:
                job.close()
                if engine is not None:
                    engine.kill()
                    engine.close()
                (lab / "stop").write_text("", encoding="ascii")
                # выживший уходит сам по `stop`; его папку не снести, пока он жив
                end = time.monotonic() + 5
                while jobstand.beats(lab) and not (lab / "done").exists() and time.monotonic() < end:
                    time.sleep(0.05)
    finally:
        _rmtree_settled(td, budget=10.0)
