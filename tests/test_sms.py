"""SMS-пакет в программе: чистые модули, провод и живой цикл под поддельными часами (контракт — `sms.md`)."""
import ast
import http.server
import importlib.util
import json
import pathlib
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta

from harness import (BOT, FIXTURES, ROOT, Client, Clock, Result, Server, TZ, _rmtree_settled,
                     add_appt, appt_id, day_model, new_patient, panel_live, pid_by_phone,
                     shell_model)
import test_license_renew as lr

FIX = ROOT / "tests" / "fixtures" / "license"
KEY_ENV = {"DENTART_LICENSE_KEYS": str(FIX / "test-key.json")}
WIRE = BOT / "app" / "core" / "sms.py"
PLAN = BOT / "app" / "core" / "sms_plan.py"
WIRE_IMPORTS = {"__future__", "http.client", "json", "urllib.error", "urllib.parse", "urllib.request"}
PLAN_IMPORTS = {"__future__", "re", "unicodedata", "datetime"}
TOKEN = "stand-sms-token-" + "y" * 28
TICK = {"DENTART_SMS_TICK_S": "0.3"}


def _load(name: str, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


wire = _load("sms_wire", WIRE)
plan = _load("sms_plan_pure", PLAN)
rule = _load("sms_rule_pure", BOT / "app" / "core" / "sms_rule.py")


def _pure(res: Result, label: str, path: pathlib.Path, allowed: set) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    res.check(f"{label}: импорты только из разрешённого списка", sorted(imported - allowed), [])
    res.ok(f"{label}: нет относительных импортов проекта",
           not any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(tree)))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    res.ok(f"{label}: ни open, ни __file__, ни environ",
           not ({"open", "__file__"} & names or "environ" in attrs))


# ---------- чистые модули ----------

RO_NAME = "Centrul Stomatologic Zambet Nr"      # ровно 30 знаков — предел правила
RU_NAME = "Зымбет Дент+"                        # 12 знаков — предел для русского
PHONE = "+373 22 123 456"


def suite_plan(res: Result) -> None:
    """Готовые тексты — один сегмент; подстановки — белый список; окно отправки."""
    _pure(res, "провод", WIRE, WIRE_IMPORTS)
    _pure(res, "тексты и окно", PLAN, PLAN_IMPORTS)
    res.check("название клиники для правила — 30 знаков", len(RO_NAME), plan.NAME_MAX["ro"])
    res.check("русское название для правила — 12 знаков", len(RU_NAME), plan.NAME_MAX["ru"])
    # среда (miercuri) — самое длинное слово дня; день отправки за неделю до визита
    starts = datetime(2026, 11, 11, 12, 30, tzinfo=TZ)
    on_day = date(2026, 11, 4)
    res.check("у каждого варианта названо число частей", set(plan.VARIANT_PARTS), set(plan.VARIANTS))
    for v in plan.VARIANTS:
        for line in (False, True):
            t = plan.text("ro", v, clinic=RO_NAME, phone=PHONE, phone_line=line, starts=starts, on_day=on_day)
            enc, units, segs = rule.parts(t)
            want = plan.VARIANT_PARTS[v]
            res.ok(f"RO «{v}»{' + telefon' if line else ''}: ровно {want} сегм. GSM-7 с названием в 30 знаков",
                   enc == rule.GSM7 and segs == want, f"{enc} {units} ед., {segs} сегм.: {t!r}")
            res.ok(f"RO «{v}»: клиника, день, дата и час на месте",
                   RO_NAME in t and "miercuri" in t and "11.11" in t and "12:30" in t, t)
            res.check(f"RO «{v}»: строка отмены {'есть' if line else 'нет'}",
                      t.endswith("\nAnulare: " + PHONE), line)
        t = plan.text("ru", v, clinic=RU_NAME, phone=PHONE, phone_line=False, starts=starts, on_day=on_day)
        enc, units, segs = rule.parts(t)
        res.ok(f"RU «{v}»: ровно {plan.VARIANT_PARTS[v]} сегм. UCS-2 с названием в 12 знаков",
               enc == rule.UCS2 and segs == plan.VARIANT_PARTS[v], f"{enc} {units} ед., {segs} сегм.: {t!r}")
        res.ok(f"RU «{v}»: клиника, день, дата и час на месте",
               RU_NAME in t and "в среду" in t and "11.11" in t and "12:30" in t, t)
    _suite_detaliat_link(res)
    _suite_offer_texts(res, starts, on_day)
    # данные о здоровье в текст не попадают: подстановки — только белый список
    holes = set()
    for lang in plan.LANGS:
        for tpl in list(plan.TEXTS[lang].values()) + [plan.PHONE_LINE[lang], plan.LINK_TEXTS[lang], plan.LINK_LINE[lang],
                                                       plan.VISIT_TEXTS[lang], plan.VISIT_LINE[lang]]:
            holes |= plan.placeholders(tpl)
    res.ok("подстановки готовых текстов — подмножество белого списка",
           holes <= set(plan.PLACEHOLDERS), f"лишние: {sorted(holes - set(plan.PLACEHOLDERS))}")
    res.ok("в белом списке нет врача, услуги и имени",
           not {"medic", "doctor", "serviciu", "nume", "pacient"} & set(plan.PLACEHOLDERS))
    # диакритика и типографика из названия клиники сворачиваются — иначе UCS-2
    t = plan.text("ro", plan.STANDARD, clinic="Zâmbet — „Dent”", phone="022–123", phone_line=True,
                  starts=starts, on_day=on_day)
    res.ok("название с диакритикой и тире — текст остаётся GSM-7",
           rule.parts(t)[0] == rule.GSM7 and 'Zambet - "Dent"' in t, t)
    res.check("fold: ă â î ș ț и кавычки", plan.fold("Ștefan Țărână „x” ’y’ — z"), "Stefan Tarana \"x\" 'y' - z")
    # слово дня — от дня ОТПРАВКИ
    res.check("день: сегодня", plan.day_word("ro", date(2026, 11, 9), date(2026, 11, 9)), "astazi")
    res.check("день: завтра", plan.day_word("ro", date(2026, 11, 7), date(2026, 11, 6)), "maine")
    res.check("день: понедельник при отправке в пятницу", plan.day_word("ro", date(2026, 11, 9), date(2026, 11, 6)), "luni")
    res.check("день RU: в субботу", plan.day_word("ru", date(2026, 11, 7), date(2026, 11, 5)), "в субботу")
    # личный текст клиники — по белому списку и с обязательными подстановками
    res.ok("личный текст: годен с клиникой, датой и часом",
           plan.custom_ok("Clinica {clinica}: {ziua} {data} {ora}") and plan.custom_ok("{clinica} {data} {ora}"))
    res.ok("личный текст: врач, пустота, не строка — негодны",
           not plan.custom_ok("Dr {medic} {clinica} {data} {ora}") and not plan.custom_ok("")
           and not plan.custom_ok(None) and not plan.custom_ok("{clinica} {ziua}"))
    t = plan.text("ro", plan.CUSTOM, clinic="Dentpro", phone="", phone_line=True, starts=starts, on_day=on_day,
                  custom={"ro": "{clinica}: {ziua} {data} la {ora}"})
    res.check("личный текст подставляется, строки отмены у него нет", t, "Clinica Dentpro: miercuri 11.11 la 12:30")
    res.check("подпись клиники: слово добавляется, когда его нет в названии",
              [plan.clinic_label(n, "ro") for n in ("Dentpro", "Clinica Test", "Clinică Dr. Pop", "Dental Clinic", "")],
              ["Clinica Dentpro", "Clinica Test", "Clinică Dr. Pop", "Dental Clinic", ""])
    res.check("подпись клиники RU", plan.clinic_label("Zâmbet", "ru"), "Клиника Zâmbet")
    t = plan.text("ro", plan.CUSTOM, clinic="Dentpro", phone="", phone_line=False, starts=starts, on_day=on_day)
    res.ok("выбран личный, а его нет — стандартный", t.startswith("Buna ziua! Clinica Dentpro"), t)
    res.ok("незнакомый вариант — стандартный",
           plan.text("ro", "xyz", clinic="D", phone="", phone_line=False, starts=starts, on_day=on_day)
           == plan.text("ro", plan.STANDARD, clinic="D", phone="", phone_line=False, starts=starts, on_day=on_day))
    res.check("подстановка одним проходом: скобки в названии не разбираются второй раз",
              plan.render("{clinica} {ora}", {"clinica": "A {ora} B", "ora": "9:00"}), "A {ora} B 9:00")
    res.check("ключ повтора", plan.idem(7, "day_before", "2026-11-09T10:00:00Z"),
              "appt:7:day_before:2026-11-09T10:00:00Z")

    # ---- настройки ----
    s = plan.settings(None)
    res.check("умолчания: накануне в 10:00 включено, в день визита выключено, без телефона",
              (s["day_before"], s["same_day"], s["phone_line"]),
              ({"on": True, "hour": 10, "variant": "standard"}, {"on": False, "hours": 2, "variant": "standard"}, False))
    s = plan.settings({"day_before": {"on": False, "hour": 25, "variant": "cald"},
                       "same_day": {"on": True, "hours": True, "variant": "nope"}, "phone_line": 1})
    res.check("кривые значения — умолчания, годные — как есть",
              (s["day_before"], s["same_day"], s["phone_line"]),
              ({"on": False, "hour": 10, "variant": "cald"}, {"on": True, "hours": 2, "variant": "standard"}, True))
    res.ok("any_on", plan.any_on(plan.settings(None)) and not plan.any_on(
        plan.settings({"day_before": {"on": False}})))
    # ключ, которого нет в settings(), экран SMS сотрёт при сохранении (прайор recall)
    res.check("settings() отдаёт каждый ключ умолчаний", set(plan.settings(None)), set(plan.DEFAULTS))
    res.check("ответ ссылкой: по умолчанию выключен, плашка ответов — включена",
              {k: plan.settings(None)["link"][k] for k in ("confirm", "notify")}, {"confirm": False, "notify": True})
    res.check("ответ ссылкой: галочки переживают нормализацию дважды",
              plan.settings(plan.settings({"link": {"confirm": True, "notify": False}}))["link"],
              {**plan.DEFAULTS["link"], "confirm": True, "notify": False})
    res.check("ответ ссылкой: не bool — умолчание", plan.settings({"link": {"confirm": "1", "notify": 0}})["link"],
              plan.DEFAULTS["link"])
    res.ok("плашка ответов — только вместе со ссылкой",
           not plan.link_notify(plan.settings({"link": {"confirm": False, "notify": True}}))
           and plan.link_notify(plan.settings({"link": {"confirm": True}})))
    res.check("вариант Detaliat сохраняется", plan.settings({"day_before": {"variant": "detaliat"}})
              ["day_before"]["variant"], "detaliat")

    # ---- окно отправки (часы клиники; выходные — сб, вс) ----
    open_ = lambda d: d.weekday() < 5           # noqa: E731
    fri, mon = date(2026, 11, 6), date(2026, 11, 9)
    at = lambda d, h, m=0: datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)   # noqa: E731
    w = plan.window(plan.DAY_BEFORE, at(mon, 8), at(fri, 9), hour=10, is_open=open_)
    res.check("накануне: визит в понедельник 08:00 — пятница с 10:00 до 21:00", w, (at(fri, 10), at(fri, 21)))
    w = plan.window(plan.DAY_BEFORE, at(mon, 12), at(fri, 15), hour=10, is_open=open_)
    res.check("накануне: записан в пятницу в 15:00 — сразу, до 21:00", w, (at(fri, 15), at(fri, 21)))
    sat, sun = date(2026, 11, 7), date(2026, 11, 8)
    res.check("накануне: записан в пятницу в 21:30 — субботним утром 08:00–21:00",
              plan.window(plan.DAY_BEFORE, at(mon, 12), at(fri, 21, 30), hour=10, is_open=open_),
              (at(sat, 8), at(sat, 21)))
    res.check("накануне: клиника с субботой, записан в субботу в 21:30 — воскресным утром",
              plan.window(plan.DAY_BEFORE, at(mon, 12), at(sat, 21, 30), hour=10, is_open=lambda d: d.weekday() < 6),
              (at(sun, 8), at(sun, 21)))
    res.check("накануне: визит «завтра», записан в 21:30 — утром дня визита «maine» нет",
              plan.window(plan.DAY_BEFORE, at(date(2026, 11, 10), 12), at(mon, 21, 30), hour=10, is_open=open_), None)
    res.check("накануне: записан до 08:00 — окно с записи до 21:00, как прежде",
              plan.window(plan.DAY_BEFORE, at(mon, 12), at(sat, 6), hour=10, is_open=open_), (at(sat, 6), at(sat, 21)))
    res.check("слово дня — от дня отправки: суббота → «luni», воскресенье → «maine»",
              (plan.day_word("ro", mon, sat), plan.day_word("ro", mon, sun)), ("luni", "maine"))
    res.check("накануне: записан в день визита — окна нет",
              plan.window(plan.DAY_BEFORE, at(mon, 12), at(mon, 8), hour=10, is_open=open_), None)
    res.check("накануне: клиника без выходных — предыдущий день",
              plan.window(plan.DAY_BEFORE, at(mon, 12), at(fri, 9), hour=9), (at(date(2026, 11, 8), 9), at(date(2026, 11, 8), 21)))
    res.check("накануне: час X 20 — окно 20:00–21:00",
              plan.window(plan.DAY_BEFORE, at(mon, 12), at(fri, 9), hour=20, is_open=open_), (at(fri, 20), at(fri, 21)))
    w = plan.window(plan.SAME_DAY, at(mon, 12), at(fri, 9), hours=2)
    res.check("в день визита: за 2 часа, до получаса перед началом", w, (at(mon, 10), at(mon, 11, 30)))
    res.check("в день визита: 09:00 — за 2 часа попадает до 08:00 → в 08:00 (до визита ≥ 1 ч)",
              plan.window(plan.SAME_DAY, at(mon, 9), at(fri, 9), hours=2), (at(mon, 8), at(mon, 8, 30)))
    res.check("в день визита: 08:30 — до визита меньше часа от 08:00 → не слать",
              plan.window(plan.SAME_DAY, at(mon, 8, 30), at(fri, 9), hours=2), None)
    res.check("в день визита: запись меньше чем за 2 часа — не слать",
              plan.window(plan.SAME_DAY, at(mon, 12), at(mon, 10, 30), hours=2), None)
    res.check("в день визита: запись ровно за 2 часа — слать сразу",
              plan.window(plan.SAME_DAY, at(mon, 12), at(mon, 10), hours=2), (at(mon, 10), at(mon, 11, 30)))
    res.check("в день визита: визит в 21:30 — окно до 21:00",
              plan.window(plan.SAME_DAY, at(mon, 21, 30), at(fri, 9), hours=1), (at(mon, 20, 30), at(mon, 21)))
    res.check("в день визита: за 3 часа", plan.window(plan.SAME_DAY, at(mon, 14), at(fri, 9), hours=3),
              (at(mon, 11), at(mon, 13, 30)))
    res.check("неизвестное событие — окна нет", plan.window("xyz", at(mon, 14), at(fri, 9)), None)
    res.ok("тихие часы: 07:59 и 21:00 — нет, 08:00 и 20:59 — да",
           not plan.awake(at(mon, 7, 59)) and not plan.awake(at(mon, 21)) and plan.awake(at(mon, 8))
           and plan.awake(at(mon, 20, 59)))
    res.check("последний рабочий день перед визитом: отпуск две недели — всё равно вчера",
              plan.send_day(mon, lambda d: False), date(2026, 11, 8))


RU_MON = datetime(2026, 11, 9, 12, 30, tzinfo=TZ)     # понедельник — самое длинное слово дня по-русски
LINK_LONG = "https://v.dentpilot.md/K7Q2MX"           # LINK_MAX: настоящий адрес со схемой
LINK_NOW = LINK_LONG                                  # как уходит: хост задаёт сервер, короче не бывает


def _suite_offer_texts(res: Result, starts: datetime, on_day: date) -> None:
    """SMS о свободном месте и «mutata»: части на пределах названия, ссылка хвостом, ключи повтора."""
    # среда — самое длинное слово дня у RO, понедельник — у RU
    cases = [(lang, name, want, st) for lang, name, want in (("ro", RO_NAME, plan.OFFER_PARTS), ("ru", RU_NAME, 2))
             for st in (starts, starts + timedelta(days=5))]
    for lang, name, want, st in cases:
        t = plan.offer_text(lang, clinic=name, slot=st, on_day=on_day, link=LINK_LONG)
        enc, units, segs = rule.parts(t)
        res.ok(f"{lang} место {st:%d.%m}: {want} сегм. с названием на пределе и ссылкой",
               segs == want and enc == (rule.GSM7 if lang == "ro" else rule.UCS2), f"{enc} {units} ед.: {t!r}")
        res.ok(f"{lang} место {st:%d.%m}: ссылка — последней строкой, час и дата места на месте",
               t.endswith(plan.OFFER_LINE + LINK_LONG) and f"{st:%d.%m}" in t and "12:30" in t, repr(t))
        t = plan.moved_text(lang, clinic=name, phone=PHONE, starts=st, on_day=on_day)
        enc, units, segs = rule.parts(t)
        res.ok(f"{lang} mutata {st:%d.%m}: {want} сегм. с телефоном клиники в теле",
               segs == want and PHONE in t and "12:30" in t, f"{enc} {units} ед.: {t!r}")
        t = plan.moved_text(lang, clinic=name, phone=" ", starts=st, on_day=on_day)
        res.ok(f"{lang} mutata {st:%d.%m} без телефона: звонить в клинику, {want} сегм.",
               t.endswith(("sunati la clinica.", "звоните в клинику.")) and rule.parts(t)[2] == want, repr(t))
    t = plan.offer_text("ro", clinic="Zâmbet — „Dent”", slot=starts, on_day=on_day, link=LINK_LONG)
    res.ok("место: диакритика названия сворачивается — GSM-7", rule.parts(t)[0] == rule.GSM7, t)
    res.ok("место: в тексте нет «Anulare» — отменять нечего", "Anulare" not in t and "Confirmare" not in t, t)
    try:
        plan.offer_text("ro", clinic="D", slot=starts, on_day=on_day, link="http://v.dentpilot.md/K7Q2MX")
        res.ok("место: кривой адрес — ошибка вызывающего", False)
    except ValueError:
        res.ok("место: кривой адрес — ошибка вызывающего", True)
    res.check("ключи повтора: одна SMS записи на место, одна «mutata» на приглашение",
              (plan.offer_idem(7, 41), plan.offer_idem("7", "41"), plan.moved_idem(9)),
              ("offer:7:41", "offer:7:41", "moved:9"))
    holes = set()
    for d in (plan.OFFER_TEXTS, plan.MOVED_TEXTS, plan.MOVED_NO_PHONE):
        for tpl in d.values():
            holes |= plan.placeholders(tpl)
    res.ok("место и mutata: подстановки — белый список", holes <= set(plan.PLACEHOLDERS), sorted(holes))


def _suite_detaliat_link(res: Result) -> None:
    """«Detaliat» и текст со ссылкой — ровно две части и в худшем, и в лучшем случае:
    экран обещает «2 SMS», и неправда в любую сторону — неправда клинике."""
    starts = datetime(2026, 11, 11, 12, 30, tzinfo=TZ)   # среда: «miercuri»
    on_day = date(2026, 11, 4)
    res.check("адрес предела — LINK_MAX знаков", len(LINK_LONG), plan.LINK_MAX)
    best = dict(clinic="Ars", phone="", phone_line=False)
    for lang, name, st, od in (("ro", RO_NAME, starts, on_day), ("ru", RU_NAME, RU_MON, date(2026, 11, 2))):
        for line in (False, True):
            t = plan.text(lang, plan.DETALIAT, clinic=name, phone=PHONE, phone_line=line, starts=st, on_day=od)
            res.check(f"{lang} Detaliat{' + telefon' if line else ''}: худший случай — ровно 2 части",
                      rule.parts(t)[2], 2)
            t = plan.text(lang, plan.STANDARD, clinic=name, phone=PHONE, phone_line=line, starts=st, on_day=od,
                          link=LINK_LONG)
            res.check(f"{lang} со ссылкой{' + telefon' if line else ''}: худший случай — ровно LINK_PARTS",
                      rule.parts(t)[2], plan.LINK_PARTS)
            v = plan.text(lang, plan.STANDARD, clinic=name, phone=PHONE, phone_line=line, starts=st, on_day=od,
                          link=LINK_LONG, ask=False)
            res.check(f"{lang} ссылка на визит без вопроса{' + телефон' if line else ''}: худший случай — ровно LINK_PARTS",
                      (rule.parts(v)[2], plan.asks(v), plan.asks(t)), (plan.LINK_PARTS, False, True))
            if line:
                res.ok(f"{lang} со ссылкой: строка ссылки выше строки отмены, отмена последней",
                       t.endswith(plan.LINK_LINE[lang] + LINK_LONG + "\n" + plan.PHONE_LINE[lang][1:].replace(
                           "{telefon}", PHONE)), repr(t))
        t = plan.text(lang, plan.DETALIAT, starts=st, on_day=st.date(), **best)
        res.check(f"{lang} Detaliat: лучший случай (подпись 11, сегодня, без телефона) — тоже 2", rule.parts(t)[2], 2)
        t = plan.text(lang, plan.STANDARD, starts=st, on_day=st.date() - timedelta(days=1), link=LINK_NOW, **best)
        res.check(f"{lang} со ссылкой: лучший случай — тоже 2", rule.parts(t)[2], 2)
    t = plan.text("ro", plan.SCURT, clinic="Dentpro", phone=PHONE, phone_line=False, starts=starts, on_day=on_day,
                  custom={"ro": "{clinica}: {data} {ora}"}, link=LINK_NOW)
    res.check("ссылка: вариант и личный текст не действуют — всегда текст со ссылкой",
              t, plan.text("ro", plan.CUSTOM, clinic="Dentpro", phone=PHONE, phone_line=False, starts=starts,
                           on_day=on_day, link=LINK_NOW))
    res.ok("ссылка: тело — LINK_TEXTS, адрес — хвостом",
           t.startswith("Buna ziua! Clinica Dentpro va reaminteste") and t.endswith("\nConfirmare/anulare: " + LINK_NOW),
           repr(t))
    res.ok("годность адреса: с https — да; без схемы, http, длиннее LINK_MAX, пробел, заглавный хост — нет",
           plan.link_ok(LINK_LONG) and not plan.link_ok("v.dentpilot.md/K7Q2MX")
           and not plan.link_ok("http://v.dentpilot.md/K7Q2MX")
           and not plan.link_ok(LINK_LONG + "A") and not plan.link_ok("https://v.dentpilot.md/K7Q 2X")
           and not plan.link_ok("https://V.Dentpilot.md/K7Q2MX") and not plan.link_ok("") and not plan.link_ok(None))
    try:
        plan.text("ro", plan.STANDARD, clinic="D", phone="", phone_line=False, starts=starts, on_day=on_day,
                  link="javascript:alert(1)")
        res.ok("кривой адрес — ошибка вызывающего, не текст", False)
    except ValueError:
        res.ok("кривой адрес — ошибка вызывающего, не текст", True)
    s = plan.settings({"link": {"page": False, "way": True, "plus": 1}})
    res.check("галочки визитов: умолчания; кривое — умолчание; второй проход настроек их не теряет",
              ([plan.settings(None)["link"][k] for k in ("page", "way", "plus")],
               [plan.settings(s)["link"][k] for k in ("page", "way", "plus")]), ([True, False, False], [False, True, False]))
    s = plan.settings({"day_before": {"on": True, "variant": "scurt"}, "same_day": {"on": True, "variant": "detaliat"}})
    res.check("части события: накануне со ссылкой — 2, без — по варианту; в день визита ссылки нет",
              (plan.parts_of(s, plan.DAY_BEFORE, True), plan.parts_of(s, plan.DAY_BEFORE, False),
               plan.parts_of(s, plan.SAME_DAY, True)), (2, 1, 2))


# ---------- стенд сервера лицензий с SMS ----------


# стенд в процессе теста: нужны ответы, которых настоящий сервер по заказу не даёт («не сейчас»,
# тишина); что провод и сервер понимают друг друга — `cloud/tests/test_sms_client.py`
class Stand:
    """Сервер лицензий: /v1/license (204 — файл не трогаем) и /v1/sms/*.

    `account` — что отвечает счёт; `account_reply` — отказ вместо него;
    `send_mode` — ok | retry_once | down; сообщения помнит по ключу повтора,
    как настоящий сервер: повтор с тем же ключом получает тот же id.
    `states` — состояния по id для /v1/sms/status. `delay` — секунды сна на
    /v1/sms/account (старт программы не должен его ждать)."""

    def __init__(self):
        self.account = {"offered": True, "enabled": True, "sender": "", "sender_state": "none",
                        "sender_note": "", "sender_until": None, "sender_prepaid": 0, "from": "DentPilot",
                        "balance": 100, "packs": [], "name_price": 0, "name_days": 365,
                        "daily_cap": 500, "used_today": 0, "blocked": "", "custom": {}}
        self.account_reply: tuple[int, dict] | None = None
        self.order_url: str | None = None     # адрес оплаты в ответе заказа; None — страница этого стенда
        self.send_mode = "ok"
        self.delay = 0.0
        self.states: dict[int, str] = {}
        self.requests: list[dict] = []       # все, по порядку
        self.sends: list[dict] = []          # только /v1/sms/send
        self._by_idem: dict[str, int] = {}
        self._retried: set[str] = set()
        self._lock = threading.Lock()
        stand = self

        class H(http.server.BaseHTTPRequestHandler):
            def _reply(self, status: int, data: dict | None) -> None:
                body = json.dumps(data).encode("utf-8") if data is not None else b""
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                if status != 204:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if status != 204:
                    self.wfile.write(body)

            def do_GET(self):
                stand.requests.append({"path": self.path, "auth": self.headers.get("Authorization", ""),
                                       "agent": self.headers.get("User-Agent", "")})
                if self.path.startswith("/v1/license"):
                    self._reply(204, None)
                    return
                if self.path == "/v1/sms/account":
                    if stand.delay:
                        time.sleep(stand.delay)
                    if stand.account_reply is not None:
                        self._reply(*stand.account_reply)
                    else:
                        self._reply(200, {"ok": True, **stand.account})
                    return
                if self.path == "/redir":
                    self.send_response(302)
                    self.send_header("Location", stand.base + "/trap")
                    self.end_headers()
                    return
                self._reply(404, {"ok": False})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    sent = json.loads(raw.decode("utf-8"))
                except ValueError:
                    sent = None
                rec = {"path": self.path, "json": sent, "auth": self.headers.get("Authorization", ""),
                       "agent": self.headers.get("User-Agent", "")}
                stand.requests.append(rec)
                if (self.path in ("/v1/sms/send", "/v1/sms/sender", "/v1/sms/order")
                        and stand.account_reply is not None and stand.account_reply[0] >= 400):
                    self._reply(*stand.account_reply)      # пакет не предложен — как у настоящего сервера
                    return
                if self.path == "/v1/sms/send":
                    stand.sends.append(rec)
                    self._send(sent or {})
                elif self.path == "/v1/sms/status":
                    ids = (sent or {}).get("ids") or []
                    self._reply(200, {"ok": True, "items": [
                        {"id": i, "state": stand.states.get(i, "queued"), "error": ""} for i in ids]})
                elif self.path == "/v1/sms/sender":
                    stand.account["sender"] = str((sent or {}).get("name") or "")
                    stand.account["sender_state"] = "requested"
                    self._reply(200, {"ok": True, **stand.account})
                elif self.path == "/v1/sms/order":
                    name = bool((sent or {}).get("name"))
                    self._reply(200, {"ok": True, "kind": "sms_name" if name else "sms", "reference": "DP-77",
                                      "amount": 200 if name else 150, "units": None if name else int((sent or {}).get("pack") or 0),
                                      "pay_url": stand.order_url or stand.base + "/plata/x", "created": True})
                else:
                    self._reply(404, {"ok": False})

            def _send(self, body: dict) -> None:
                idem = str(body.get("idem") or "")
                mode = stand.send_mode
                if mode == "down":
                    self._reply(500, None)
                    return
                if mode == "balance":
                    self._reply(402, {"ok": False, "code": "sms_balance", "text": "Pachetul SMS s-a terminat"})
                    return
                if mode == "retry_once" and idem not in stand._retried:
                    stand._retried.add(idem)
                    self._reply(503, {"ok": False, "code": "sms_retry", "text": "Operatorul SMS nu a răspuns"})
                    return
                with stand._lock:
                    if idem not in stand._by_idem:
                        stand._by_idem[idem] = len(stand._by_idem) + 1
                        stand.account["balance"] -= 1
                    mid = stand._by_idem[idem]
                self._reply(200, {"ok": True, "id": mid, "segments": 1, "state": "queued",
                                  "balance": stand.account["balance"]})

            def log_message(self, *a):
                pass

        self.srv = lr._Quiet(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.url = self.base + "/v1/license"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


# ---------- провод ----------


def suite_wire(res: Result) -> None:
    """core/sms.py: исход по коду ответа, заголовки, без редиректов, таймаут."""
    res.check("base_of: /v1/sms/ у того же сервера", wire.base_of("https://cloud.dentpilot.md/v1/license"),
              "https://cloud.dentpilot.md/v1/sms/")
    res.check("base_of: мусор — пусто", wire.base_of("not a url"), "")
    stand = Stand()
    base = stand.base + "/v1/sms/"
    try:
        out, body = wire.account(base, TOKEN, timeout=5, agent="DentPilot/9.9", extra={"X-DentPilot-Device": "d_1"})
        res.ok("account: 200 — OK и тело счёта", out == wire.OK and body.get("balance") == 100, repr((out, body)))
        req = stand.requests[-1]
        res.ok("запрос: Bearer, User-Agent, личность машины",
               req["auth"] == f"Bearer {TOKEN}" and req["agent"] == "DentPilot/9.9", repr(req))
        out, body = wire.send(base, TOKEN, "69000111", "Text", "day_before", "appt:1:day_before:x", timeout=5)
        res.ok("send: 200 — OK с id и остатком", out == wire.OK and body.get("id") == 1 and body.get("balance") == 99,
               repr((out, body)))
        res.check("send: тело запроса — номер, текст, вид, ключ", stand.sends[-1]["json"],
                  {"to": "69000111", "text": "Text", "kind": "day_before", "idem": "appt:1:day_before:x"})
        out, body = wire.send(base, TOKEN, "69000111", "Text", "day_before", "appt:1:day_before:x", timeout=5)
        res.ok("send: повтор ключа — тот же id, остаток не списан", out == wire.OK and body.get("id") == 1
               and body.get("balance") == 99, repr(body))
        out, body = wire.status(base, TOKEN, [1, 2], timeout=5)
        res.ok("status: items по id", out == wire.OK and [i["id"] for i in body["items"]] == [1, 2], repr(body))
        stand.send_mode = "balance"
        out, body = wire.send(base, TOKEN, "69000111", "Text", "day_before", "appt:2:day_before:x", timeout=5)
        res.ok("402 sms_balance — DENIED с кодом", out == wire.DENIED and body.get("code") == "sms_balance", repr((out, body)))
        stand.send_mode = "ok"
        stand.account_reply = (503, {"ok": False, "code": "sms_not_offered", "text": "nu"})
        out, body = wire.account(base, TOKEN, timeout=5)
        res.ok("503 sms_not_offered — DENIED, не OFFLINE", out == wire.DENIED and body.get("code") == "sms_not_offered",
               repr((out, body)))
        stand.account_reply = (401, {"ok": False, "code": "token_unknown"})
        res.check("401 token_unknown — REFUSED", wire.account(base, TOKEN, timeout=5), (wire.REFUSED, {}))
        stand.account_reply = (403, {})
        res.check("403 без кода — REFUSED", wire.account(base, TOKEN, timeout=5), (wire.REFUSED, {}))
        stand.account_reply = (500, {"ok": False})
        res.check("500 — OFFLINE", wire.account(base, TOKEN, timeout=5), (wire.OFFLINE, {}))
        stand.account_reply = (200, {"ok": False, "code": "x"})
        res.check("200 без ok — OFFLINE (чужой ответ)", wire.account(base, TOKEN, timeout=5), (wire.OFFLINE, {}))
        stand.account_reply = None
        n = len(stand.requests)
        res.check("редирект — OFFLINE", wire._call(stand.base + "/", "redir", TOKEN, None, 5, "DentPilot", None),
                  (wire.OFFLINE, {}))
        res.ok("за редиректом клиент не идёт: токен не уезжает на чужой адрес",
               len(stand.requests) == n + 1 and not any(r["path"].endswith("/trap") for r in stand.requests))
        stand.delay = 3.0
        t0 = time.time()
        got = wire.account(base, TOKEN, timeout=1.0)
        res.ok("таймаут — OFFLINE раньше, чем ответил бы стенд", got == (wire.OFFLINE, {}) and time.time() - t0 < 2.5,
               f"{got} за {time.time() - t0:.1f} с")
        stand.delay = 0
    finally:
        stand.close()
    res.check("порт закрыт — OFFLINE", wire.account(base, TOKEN, timeout=5), (wire.OFFLINE, {}))


# ---------- живой сервер ----------


def _db(d: pathlib.Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(d / "dental.db"), timeout=5)
    con.row_factory = sqlite3.Row
    return con


def _rows(d: pathlib.Path, sql: str, *args) -> list[dict]:
    con = _db(d)
    try:
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def _sms_log(d: pathlib.Path) -> list[dict]:
    return _rows(d, "SELECT * FROM sms_log ORDER BY id")


def _events(d: pathlib.Path, pid: int) -> list[str]:
    return [r["text"] for r in _rows(d, "SELECT text FROM activity WHERE patient_id = ? AND kind LIKE 'sms%' "
                                        "ORDER BY id", pid)]


def _wait(cond, timeout: float = 12.0, every: float = 0.2):
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = cond()
        if got:
            return got
        time.sleep(every)
    return cond()


def _clinic_weekdays(d: pathlib.Path, sms: dict | None = None) -> None:
    """clinic_test.json с выходными сб и вс — иначе «последний рабочий день» = вчера."""
    cfg = json.loads((FIXTURES / "clinic_test.json").read_text(encoding="utf-8"))
    cfg["hours"]["sat"] = None
    cfg["hours"]["sun"] = None
    if sms is not None:
        cfg["sms"] = sms
    (d / "clinic.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def _at(y, m, dd, h, mi=0, s=0) -> datetime:
    return datetime(y, m, dd, h, mi, s, tzinfo=TZ)


def _log(s: Server) -> str:
    return s.log_text()


def _day_counts(c: Client) -> tuple[int, int]:
    """Цифры экрана «Setări › SMS»: доставлено и «nereușite» сегодня."""
    n = _j(c.get("/api/settings/sms"))["data"]["counts"]
    return n["delivered"], n["failed"]


def suite_live(res: Result) -> None:
    """Накануне в час X, кому нет, без дубля, перенос, повтор, тишина, истечение,
    доставка, летопись, колокольчик; затем «в день визита»; затем «не предлагается»."""
    stand = Stand()
    renew = {"url": stand.url, "token": TOKEN}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms_"))
    env = {**KEY_ENV, **TICK}
    fri, mon = (2026, 11, 6), (2026, 11, 9)         # пятница и понедельник, зимнее время (+2)
    try:
        _clinic_weekdays(d)
        (d / "license.json").write_text(lr._file(5, renew), encoding="utf-8")
        stand.delay = 3.0
        with Clock(_at(*fri, 9, 0)) as clock:
            with Server(dir_=d, env=env) as s:
                c = Client(s.url).login()
                t0 = time.time()
                res.ok("старт не ждёт сервер SMS: журнал отвечает, пока стенд молчит",
                       c.get("/admin").status == 200 and time.time() - t0 < 2.5)
                stand.delay = 0
                # кому: A — да; B — sms_off; C — архив; D — 77…; E — без телефона; F — визит сегодня
                r = add_appt(c, "2026-11-09", "12:00", "Sms Alfa", "069000111")
                res.check("визит A записан", r.msg, "ok")
                add_appt(c, "2026-11-09", "13:00", "Sms Beta", "069000222", doctor="d3")
                add_appt(c, "2026-11-09", "14:00", "Sms Gamma", "069000333", doctor="d4")
                add_appt(c, "2026-11-09", "15:00", "Sms Delta", "077000444", doctor="d3")
                r = add_appt(c, "2026-11-09", "16:00", "Sms Epsilon", "", doctor="d4", nophone=True)
                res.check("визит без телефона записан", r.msg, "ok")
                add_appt(c, "2026-11-06", "15:00", "Sms Zeta", "069000666", doctor="d3")
                a_id = appt_id(c, "2026-11-09", "Sms Alfa")
                a_pid, b_pid, c_pid = (pid_by_phone(c, p) for p in ("069000111", "069000222", "069000333"))
                con = _db(d)
                con.execute("UPDATE patients SET sms_off = 1 WHERE id = ?", (b_pid,))
                con.commit()
                con.close()
                res.check("C в архив", c.post_json(f"/api/patients/{c_pid}/archive", {"on": True}).msg, "ok_arh")
                time.sleep(1.5)
                res.ok("счёт спрошен у сервера при старте",
                       any(r["path"] == "/v1/sms/account" and r["auth"] == f"Bearer {TOKEN}" for r in stand.requests),
                       repr(stand.requests[:3]))
                res.ok("до часа X ничего не ушло и в очереди пусто", stand.sends == [] and _sms_log(d) == [],
                       repr(_sms_log(d)))

                # час X: 10:00 — только A
                clock.set(_at(*fri, 10, 0, 30))
                got = _wait(lambda: len(stand.sends) >= 1)
                res.ok("в 10:00 пятницы ушла SMS накануне", got, repr(stand.sends))
                time.sleep(1.2)
                res.check("ушла ровно одна: sms_off, архив, 77…, без телефона, визит сегодня — мимо",
                          len(stand.sends), 1)
                body = stand.sends[0]["json"] if stand.sends else {}
                res.ok("кому и что: номер A, вид day_before, ключ appt:{id}:day_before:{starts_at}",
                       body.get("to") == "69000111" and body.get("kind") == "day_before"
                       and body.get("idem") == f"appt:{a_id}:day_before:2026-11-09T10:00:00Z", repr(body))
                res.ok("текст: клиника, «luni, 09.11», «12:00», без диакритики, один сегмент",
                       "Clinica Test" in body.get("text", "") and "luni, 09.11" in body.get("text", "")
                       and "12:00" in body.get("text", "") and rule.parts(body.get("text", ""))[2] == 1
                       and rule.parts(body.get("text", ""))[0] == rule.GSM7, repr(body.get("text")))
                res.ok("запрос несёт Bearer из файла и DentPilot в User-Agent",
                       stand.sends[0]["auth"] == f"Bearer {TOKEN}" and stand.sends[0]["agent"].startswith("DentPilot/"))
                rows = _wait(lambda: [r for r in _sms_log(d) if r["state"] == "sent"])
                res.ok("строка sms_log: sent, id сервера, сегменты", rows and rows[0]["cloud_id"] == 1
                       and rows[0]["segments"] == 1 and rows[0]["appt_id"] == a_id, repr(rows))
                res.ok("летопись A: «SMS trimis (cu o zi înainte) — vizita 09.11.2026 12:00»",
                       _wait(lambda: any(t.startswith("SMS trimis (cu o zi înainte) — vizita 09.11.2026 12:00")
                                         for t in _events(d, a_pid))), repr(_events(d, a_pid)))
                lst = {r["name"]: r for r in day_model(c, "2026-11-09")["list"]}
                res.ok("колокольчик дня: у A горит и назван SMS, у B — нет",
                       lst["Sms Alfa"]["reminded"] and lst["Sms Alfa"]["reminded_sms"]
                       and not lst["Sms Beta"]["reminded"], repr({k: (v["reminded"], v["reminded_sms"]) for k, v in lst.items()}))

                # повтор прохода — без дубля
                clock.set(_at(*fri, 10, 5))
                time.sleep(1.2)
                res.check("следующие проходы SMS не повторяют", len(stand.sends), 1)

                # перенос: другое начало — другой ключ, новое напоминание
                r = c.post_json(f"/api/schedule/appointments/{a_id}/move?date=2026-11-09",
                                {"date": "2026-11-09", "time": "17:00", "doctor": "d2"})
                res.check("перенос A на 17:00", r.msg, "ok_move")
                got = _wait(lambda: len(stand.sends) >= 2)
                res.ok("перенос — новая SMS с новым часом", got and stand.sends[1]["json"].get("idem")
                       == f"appt:{a_id}:day_before:2026-11-09T15:00:00Z" and "17:00" in stand.sends[1]["json"]["text"],
                       repr(stand.sends[1:]))
                time.sleep(0.8)
                res.check("прежнее напоминание не дублируется", len(stand.sends), 2)

                # записан после часа X — сразу; сервер «не сейчас» — повтор с тем же ключом, одна SMS
                stand.send_mode = "retry_once"
                add_appt(c, "2026-11-09", "15:30", "Sms Eta", "069000777", doctor="d2")
                e_id = appt_id(c, "2026-11-09", "Sms Eta")
                key = f"appt:{e_id}:day_before:2026-11-09T13:30:00Z"
                got = _wait(lambda: len([x for x in stand.sends if x["json"].get("idem") == key]) >= 2)
                res.ok("запись после 10:00 — SMS сразу; после «не сейчас» повтор с тем же ключом",
                       got, repr([x["json"].get("idem") for x in stand.sends]))
                row = _wait(lambda: next((r for r in _sms_log(d) if r["idem"] == key and r["state"] == "sent"), None))
                res.ok("после повтора строка одна и sent", row is not None
                       and len([r for r in _sms_log(d) if r["idem"] == key]) == 1, repr(_sms_log(d)))
                stand.send_mode = "ok"

                # сервер молчит: строка ждёт в очереди, старт её не теряет; окно прошло — expired
                stand.send_mode = "down"
                add_appt(c, "2026-11-09", "18:00", "Sms Theta", "069000888", doctor="d3")
                h_id = appt_id(c, "2026-11-09", "Sms Theta")
                h_pid = pid_by_phone(c, "069000888")
                hkey = f"appt:{h_id}:day_before:2026-11-09T16:00:00Z"
                row = _wait(lambda: next((r for r in _sms_log(d) if r["idem"] == hkey), None))
                res.ok("сервер молчит — строка в очереди с причиной offline",
                       row is not None and row["state"] == "queued"
                       and _wait(lambda: next((r for r in _sms_log(d) if r["idem"] == hkey), {}).get("error") == "offline"),
                       repr(row))
                n_h = len([x for x in stand.sends if x["json"].get("idem") == hkey])
                time.sleep(1.0)
                res.ok("очередь пробует снова на каждом проходе",
                       len([x for x in stand.sends if x["json"].get("idem") == hkey]) > n_h)
                res.ok("журнал работает, пока сервер SMS молчит", c.get("/admin").status == 200)
                clock.set(_at(*fri, 21, 30))
                row = _wait(lambda: next((r for r in _sms_log(d) if r["idem"] == hkey and r["state"] == "expired"), None))
                res.ok("окно прошло — expired", row is not None, repr(_sms_log(d)))
                res.ok("летопись: «SMS netrimis … serverul nu a răspuns»",
                       _wait(lambda: any(t.startswith("SMS netrimis (cu o zi înainte) — vizita 09.11.2026 18:00: serverul nu a răspuns")
                                         for t in _events(d, h_pid))), repr(_events(d, h_pid)))
                stand.send_mode = "ok"

                # доставка: опрос у сервера, летопись
                stand.states = {1: "delivered", 2: "undelivered"}
                clock.set(_at(*fri, 21, 40))
                # ждать ОБЕ строки: на медленном раннере опрос успевает перевести одну, и ожидание,
                # отпускающее по первой, роняло бы проверку
                rows = _wait(lambda: (lambda xs: xs if len(xs) == 2 else None)(
                    [r for r in _sms_log(d) if r["cloud_id"] in (1, 2) and r["state"] != "sent"]))
                res.ok("опрос доставки: 1 — delivered, 2 — undelivered",
                       rows and {r["cloud_id"]: r["state"] for r in rows} == {1: "delivered", 2: "undelivered"}, repr(rows))
                counts = lambda: _day_counts(c)  # noqa: E731
                res.ok("экран SMS: «nereușite» — и недоставленная, и истёкшая; доставлена одна",
                       _wait(lambda: counts() == (1, 2)), repr(counts()))
                ev = _wait(lambda: [t for t in _events(d, a_pid) if t.startswith(("SMS livrat", "SMS nelivrat"))] or None)
                res.ok("летопись A: «SMS livrat» и «SMS nelivrat»",
                       ev and any(t.startswith("SMS livrat") for t in ev) and any(t.startswith("SMS nelivrat") for t in ev),
                       repr(_events(d, a_pid)))

                # флаги Telegram не тронуты; номера нет в логе сервера
                flags = _rows(d, "SELECT reminded_day, reminded_2h FROM appointments")
                res.ok("флаги Telegram reminded_day/reminded_2h у всех визитов — 0",
                       all(not f["reminded_day"] and not f["reminded_2h"] for f in flags), repr(flags))
                log = _log(s)
                res.ok("в логе сервера нет ни номера, ни текста SMS, ни трейсбека",
                       "000111" not in log and "000888" not in log and "reaminteste" not in log
                       and "Traceback" not in log, log[-600:])
                res.ok("лог: sms: tick added= sent=", "sms: tick added=" in log, log[-400:])
                lst = {r["name"]: r for r in day_model(c, "2026-11-09")["list"]}
                res.ok("колокольчик не горит у недошедшей (undelivered) и у не ушедшей",
                       not lst["Sms Theta"]["reminded"], repr(lst["Sms Theta"]))
                # зарегистрировать визиты для понедельника: L 09:00 (за 2 ч → 08:00), M 08:30 (не слать)
                add_appt(c, "2026-11-09", "09:00", "Sms Lambda", "069000999", doctor="d4")
                add_appt(c, "2026-11-09", "08:30", "Sms Mu", "069000555", doctor="d2")
            n_fri = len(stand.sends)

            # ---- понедельник: «в день визита» за 2 часа, строка телефона, накануне выключено ----
            _clinic_weekdays(d, {"day_before": {"on": False}, "same_day": {"on": True, "hours": 2, "variant": "scurt"},
                                 "phone_line": True})
            clock.set(_at(*mon, 8, 5))
            with Server(dir_=d, env=env) as s:
                c = Client(s.url).login()
                l_id = appt_id(c, "2026-11-09", "Sms Lambda")
                lkey = f"appt:{l_id}:same_day:2026-11-09T07:00:00Z"
                got = _wait(lambda: any(x["json"].get("idem") == lkey for x in stand.sends))
                res.ok("визит 09:00: «за 2 часа» попало до 08:00 — ушло в 08:00", got, repr(stand.sends[n_fri:]))
                txt = next((x["json"]["text"] for x in stand.sends if x["json"].get("idem") == lkey), "")
                res.ok("текст «astazi, 09.11», час 09:00, короткий вариант, строка отмены с телефоном клиники",
                       "astazi, 09.11" in txt and "09:00" in txt and txt.startswith("Clinica Test: programare")
                       and txt.endswith("\nAnulare: +373 60 000 000") and rule.parts(txt)[2] == 1, repr(txt))
                add_appt(c, "2026-11-09", "12:00", "Sms Iota", "069000123", doctor="d3")
                add_appt(c, "2026-11-09", "09:30", "Sms Kappa", "069000321", doctor="d3")
                i_id = appt_id(c, "2026-11-09", "Sms Iota")
                k_id = appt_id(c, "2026-11-09", "Sms Kappa")
                time.sleep(1.2)
                res.check("визит 08:30 (меньше часа от 08:00) и запись меньше чем за 2 часа — не слать",
                          [x["json"]["idem"] for x in stand.sends[n_fri:]], [lkey])
                clock.set(_at(*mon, 10, 0, 30))
                ikey = f"appt:{i_id}:same_day:2026-11-09T10:00:00Z"
                got = _wait(lambda: any(x["json"].get("idem") == ikey for x in stand.sends))
                res.ok("визит 12:00 — SMS в 10:00", got, repr([x["json"]["idem"] for x in stand.sends[n_fri:]]))
                time.sleep(0.8)
                res.ok("визит A в 17:00 ещё ждёт своих 15:00",
                       not any(x["json"].get("idem") == f"appt:{a_id}:same_day:2026-11-09T15:00:00Z" for x in stand.sends))
                clock.set(_at(*mon, 15, 0, 30))
                akey = f"appt:{a_id}:same_day:2026-11-09T15:00:00Z"
                got = _wait(lambda: any(x["json"].get("idem") == akey for x in stand.sends))
                res.ok("визит A 17:00 — SMS в 15:00, прежние напоминания накануне не повторены",
                       got and not any(x["json"].get("idem", "").startswith(f"appt:{a_id}:day_before")
                                       for x in stand.sends[n_fri:]), repr([x["json"]["idem"] for x in stand.sends[n_fri:]]))
                res.ok("записанному меньше чем за 2 часа (Kappa) SMS не было",
                       not any(str(k_id) in x["json"].get("idem", "") for x in stand.sends))
                flags = _rows(d, "SELECT reminded_day, reminded_2h FROM appointments")
                res.ok("флаги Telegram по-прежнему нули", all(not f["reminded_day"] and not f["reminded_2h"] for f in flags))
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_move_day(res: Result) -> None:
    """Перенос на ДРУГОЙ день (и часа внутри дня): ключ напоминания — от нового начала, про
    прежнее пациенту не пишут — ни до отправки, ни из очереди, ни повтором; новое встаёт в
    очередь по правилу окна. Колокольчик дня горит только по напоминанию про нынешнее начало.

    Клиника открыта всю неделю, поэтому окно «накануне» — вчерашний день визита с 10:00.
    """
    stand = Stand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms_mv_"))
    mon, tue, wed, thu = (2026, 11, 9), (2026, 11, 10), (2026, 11, 11), (2026, 11, 12)

    def key(aid: int, utc: str) -> str:
        return f"appt:{aid}:day_before:{utc}"

    def idems() -> list[str]:
        return [x["json"].get("idem", "") for x in stand.sends]

    def text_of(k: str) -> str:
        return next((x["json"]["text"] for x in stand.sends if x["json"].get("idem") == k), "")

    try:
        (d / "license.json").write_text(lr._file(5, {"url": stand.url, "token": TOKEN}), encoding="utf-8")
        with Clock(_at(*mon, 9, 0)) as clock:
            with Server(dir_=d, env={**KEY_ENV, **TICK}) as s:
                c = Client(s.url).login()

                def move(aid: int, screen: str, day: str, hhmm: str) -> str:
                    return c.post_json(f"/api/schedule/appointments/{aid}/move?date={screen}",
                                       {"date": day, "time": hhmm, "doctor": "d2"}).msg

                def bell(day: str, name: str) -> tuple:
                    row = next(r for r in day_model(c, day)["list"] if r["name"] == name)
                    return row["reminded"], row["reminded_sms"]

                add_appt(c, "2026-11-11", "12:00", "Mv Alfa", "069000111")
                add_appt(c, "2026-11-10", "12:00", "Mv Beta", "069000222")
                a_id, b_id = appt_id(c, "2026-11-11", "Mv Alfa"), appt_id(c, "2026-11-10", "Mv Beta")

                # до часа X: напоминания про вторник ещё нет — после переноса его и не будет
                res.check("B со вторника на четверг — до часа X", move(b_id, "2026-11-10", "2026-11-12", "12:00"),
                          "ok_move")
                clock.set(_at(*mon, 10, 0, 30))
                time.sleep(1.5)
                res.ok("в час X про прежний день ничего не ушло и в очереди пусто",
                       stand.sends == [] and _sms_log(d) == [], repr((idems(), _sms_log(d))))

                # напоминание уже ушло — перенос на другой день даёт новое, по новому ключу
                clock.set(_at(*tue, 10, 0, 30))
                a_old = key(a_id, "2026-11-11T10:00:00Z")
                res.ok("A: накануне среды SMS ушла", _wait(lambda: a_old in idems()), repr(idems()))
                res.ok("колокольчик A горит и назван SMS", _wait(lambda: bell("2026-11-11", "Mv Alfa") == (True, True)),
                       repr(bell("2026-11-11", "Mv Alfa")))
                res.check("A со среды на пятницу 13:00", move(a_id, "2026-11-11", "2026-11-13", "13:00"), "ok_move")
                time.sleep(1.2)
                res.check("сразу после переноса новой SMS нет — её окно четверг", idems(), [a_old])
                res.check("колокольчик перенесённой A погас: про новый день пациенту не писали",
                          bell("2026-11-13", "Mv Alfa"), (False, False))

                # напоминание стоит в очереди (сервер молчит) — перенос его снимает
                stand.send_mode = "down"
                add_appt(c, "2026-11-11", "15:00", "Mv Gamma", "069000333", doctor="d3")
                g_id = appt_id(c, "2026-11-11", "Mv Gamma")
                g_old = key(g_id, "2026-11-11T13:00:00Z")
                res.ok("C: записан после часа X — строка в очереди, сервер молчит",
                       _wait(lambda: any(r["idem"] == g_old and r["state"] == "queued" for r in _sms_log(d))),
                       repr(_sms_log(d)))
                res.check("C со среды на четверг 15:00",
                          c.post_json(f"/api/schedule/appointments/{g_id}/move?date=2026-11-11",
                                      {"date": "2026-11-12", "time": "15:00", "doctor": "d3"}).msg, "ok_move")
                # то же с часом внутри дня: D в очереди на 16:00, переносят на 17:30 той же среды
                add_appt(c, "2026-11-11", "16:00", "Mv Delta", "069000444", doctor="d4")
                e_id = appt_id(c, "2026-11-11", "Mv Delta")
                e_old, e_new = key(e_id, "2026-11-11T14:00:00Z"), key(e_id, "2026-11-11T15:30:00Z")
                res.ok("D: строка в очереди на 16:00",
                       _wait(lambda: any(r["idem"] == e_old and r["state"] == "queued" for r in _sms_log(d))),
                       repr(_sms_log(d)))
                res.check("D с 16:00 на 17:30 той же среды",
                          c.post_json(f"/api/schedule/appointments/{e_id}/move?date=2026-11-11",
                                      {"date": "2026-11-11", "time": "17:30", "doctor": "d4"}).msg, "ok_move")
                # новое начало встаёт в очередь по правилу окна: у D окно идёт (накануне, после часа X),
                # у C оно завтра — строки ещё нет
                res.ok("сервер ещё молчит: строка D про новый час уже в очереди, про прежний снята",
                       _wait(lambda: (lambda keys: e_new in keys and e_old not in keys and g_old not in keys)(
                           {r["idem"] for r in _sms_log(d) if r["state"] == "queued"})),
                       repr([(r["idem"], r["state"]) for r in _sms_log(d)]))
                res.ok("у C строки про новый день ещё нет — её окно завтра",
                       not any(r["appt_id"] == g_id for r in _sms_log(d)), repr(_sms_log(d)))
                stand.send_mode = "ok"
                res.ok("сервер ожил: D получает напоминание про 17:30",
                       _wait(lambda: e_new in stand._by_idem) and "17:30" in text_of(e_new), repr(idems()))
                time.sleep(1.0)
                res.ok("напоминания про прежний день C и прежний час D из очереди не ушли",
                       g_old not in stand._by_idem and e_old not in stand._by_idem
                       and not any(r["idem"] in (g_old, e_old) for r in _sms_log(d)),
                       repr(([r["idem"] for r in _sms_log(d)], list(stand._by_idem))))
                res.check("колокольчик: у D горит (про 17:30 написали), у перенесённой C — нет",
                          (bell("2026-11-11", "Mv Delta"), bell("2026-11-12", "Mv Gamma")),
                          ((True, True), (False, False)))

                # среда: накануне четверга — B и C по новым ключам, с новым днём в тексте
                clock.set(_at(*wed, 10, 0, 30))
                b_new, g_new = key(b_id, "2026-11-12T10:00:00Z"), key(g_id, "2026-11-12T13:00:00Z")
                res.ok("B и C: SMS накануне нового дня", _wait(lambda: {b_new, g_new} <= set(stand._by_idem)),
                       repr(idems()))
                res.ok("в тексте новый день и час: «maine, 12.11», 12:00 и 15:00",
                       "maine, 12.11" in text_of(b_new) and "12:00" in text_of(b_new)
                       and "maine, 12.11" in text_of(g_new) and "15:00" in text_of(g_new),
                       repr((text_of(b_new), text_of(g_new))))
                res.ok("про вторник B не писали ни разу",
                       key(b_id, "2026-11-10T10:00:00Z") not in idems(), repr(idems()))

                # четверг: накануне пятницы — A по новому ключу, прежнее не повторено
                clock.set(_at(*thu, 10, 0, 30))
                a_new = key(a_id, "2026-11-13T11:00:00Z")
                res.ok("A: новая SMS накануне пятницы с «maine, 13.11» и 13:00",
                       _wait(lambda: a_new in stand._by_idem) and "maine, 13.11" in text_of(a_new)
                       and "13:00" in text_of(a_new), repr((idems(), text_of(a_new))))
                time.sleep(0.8)
                res.check("прежнее напоминание A ушло один раз", idems().count(a_old), 1)
                res.check("про прежние дни принято сервером только оно",
                          sorted(set(stand._by_idem) - {a_new, b_new, g_new, e_new}), [a_old])
                res.ok("колокольчик A снова горит: написали про пятницу",
                       _wait(lambda: bell("2026-11-13", "Mv Alfa") == (True, True)), repr(bell("2026-11-13", "Mv Alfa")))
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_tail(res: Result) -> None:
    """Окно «накануне», пропущенное вечером последнего рабочего дня: визит в понедельник,
    записанный после 21:00, получает напоминание следующим утром — словом дня отправки;
    визит «завтра», записанный после 21:00, утром дня визита напоминания не получает."""
    stand = Stand()
    renew = {"url": stand.url, "token": TOKEN}
    fri, sat, sun, mon, tue = (2026, 11, 6), (2026, 11, 7), (2026, 11, 8), (2026, 11, 9), (2026, 11, 10)
    dirs = []

    def text_of(name_key: str) -> str:
        return next((x["json"]["text"] for x in stand.sends if x["json"].get("idem") == name_key), "")

    try:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms_tail_"))
        dirs.append(d)
        _clinic_weekdays(d)
        (d / "license.json").write_text(lr._file(5, renew), encoding="utf-8")
        with Clock(_at(*fri, 21, 30)) as clock:
            with Server(dir_=d, env={**KEY_ENV, **TICK}) as s:
                c = Client(s.url).login()
                add_appt(c, "2026-11-09", "12:00", "Tail Alfa", "069000111")
                a_key = f"appt:{appt_id(c, '2026-11-09', 'Tail Alfa')}:day_before:2026-11-09T10:00:00Z"
                time.sleep(1.5)
                res.ok("клиника без субботы, пятница 21:30: вечером ничего не ушло", stand.sends == [],
                       repr(stand.sends))
                clock.set(_at(*sat, 8, 0, 30))
                res.ok("субботним утром ушло «Cu o zi înainte»", _wait(lambda: text_of(a_key)), repr(stand.sends))
                res.ok("слово дня — «luni, 09.11», не «maine»", "luni, 09.11" in text_of(a_key), text_of(a_key))
                clock.set(_at(*mon, 21, 30))
                add_appt(c, "2026-11-10", "12:00", "Tail Beta", "069000222")
                b_key = f"appt:{appt_id(c, '2026-11-10', 'Tail Beta')}:day_before:2026-11-10T10:00:00Z"
                clock.set(_at(*tue, 8, 0, 30))
                time.sleep(1.5)
                res.ok("визит «завтра», записан в 21:30: утром дня визита напоминания нет",
                       not text_of(b_key) and not any(r["idem"] == b_key for r in _sms_log(d)), repr(_sms_log(d)))
        stand.sends.clear()
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms_tail_"))
        dirs.append(d)
        cfg = json.loads((FIXTURES / "clinic_test.json").read_text(encoding="utf-8"))
        cfg["hours"]["sun"] = None
        (d / "clinic.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        (d / "license.json").write_text(lr._file(5, renew), encoding="utf-8")
        with Clock(_at(*sat, 21, 30)) as clock:
            with Server(dir_=d, env={**KEY_ENV, **TICK}) as s:
                c = Client(s.url).login()
                add_appt(c, "2026-11-09", "12:00", "Tail Gamma", "069000333")
                g_key = f"appt:{appt_id(c, '2026-11-09', 'Tail Gamma')}:day_before:2026-11-09T10:00:00Z"
                time.sleep(1.5)
                res.ok("клиника с субботой, суббота 21:30: вечером ничего не ушло", stand.sends == [],
                       repr(stand.sends))
                clock.set(_at(*sun, 8, 0, 30))
                res.ok("воскресным утром ушло «Cu o zi înainte»", _wait(lambda: text_of(g_key)), repr(stand.sends))
                res.ok("слово дня от воскресенья — «maine, 09.11»", "maine, 09.11" in text_of(g_key),
                       text_of(g_key))
    finally:
        stand.close()
        for d in dirs:
            _rmtree_settled(d)


def _license_link(d: pathlib.Path, renew: dict) -> None:
    """Подписанный файл с `renew` и правом Premium `sms_link` на 400 дней."""
    now = datetime.now(TZ).replace(microsecond=0)
    day = timedelta(days=1)
    claim = dict(lr.gen.CLAIMS["valid"], seq=5, issued_at=(now - 40 * day).strftime(lr.TS),
                 valid_until=(now + 400 * day).strftime(lr.TS), grace_until=(now + 414 * day).strftime(lr.TS),
                 renew=renew, features={"sms_link": (now + 400 * day).strftime(lr.TS)})
    payload = lr.gen.claim_bytes(claim)
    (d / "license.json").write_text(lr.gen.envelope(payload, lr.gen.sign(payload, lr.gen.load_key())),
                                    encoding="utf-8")


def _pin(url: str, pin: str) -> Client:
    c = Client(url)
    c.post("/admin/login", password=pin, next="/admin")
    return c


def suite_offer_settings(res: Result) -> None:
    """Места SMS-ом в Setări › SMS: ключи переживают сохранение и кривые значения; SMS о месте,
    потолок и цепочку сохраняет стойка (`places`), автоперенос и «Am citit și accept» — только
    директор, отметку окна пишет сервер; без права Premium места не включаются."""
    stand = Stand()
    renew = {"url": stand.url, "token": TOKEN}
    dirs = []
    env = {**KEY_ENV, **TICK, "ADMIN_KEY": ""}

    def link(c: Client) -> dict:
        return _j(c.get("/api/settings/sms"))["data"]["settings"]["link"]

    def save(c: Client, data: dict, **link_kw):
        body = {**data, "link": {**data["link"], **link_kw}}
        return c.post_json("/api/settings/sms", body)

    def events(d: pathlib.Path) -> list[tuple]:
        return [(r["actor"], r["text"]) for r in _rows(d, "SELECT actor, text FROM activity WHERE kind = 'offer' "
                                                          "AND patient_id IS NULL ORDER BY id")]

    try:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms_offer_"))
        dirs.append(d)
        _clinic_weekdays(d)
        _license_link(d, renew)
        with Clock(_at(2026, 11, 6, 9, 0)):
            with Server(dir_=d, env=env) as s:
                boss = Client(s.url)
                boss.post("/admin/setup", pin1="1111", pin2="1111")
                for body in ({"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"},
                             {"uid": "d2", "name": "Dr. Activ Doi", "role": "medic", "doctor_id": "d2", "pin": "2222"}):
                    boss.post_json("/api/settings/users", body)
                rec, med = _pin(s.url, "4444"), _pin(s.url, "2222")
                data = _j(boss.get("/api/settings/sms"))["data"]
                res.check("умолчания мест: всё выключено, потолок 12, цепочка 1, окна не читали",
                          {k: data["settings"]["link"][k] for k in ("offer", "offer_auto", "offer_daily",
                                                                    "offer_chain", "offer_ack")},
                          {"offer": False, "offer_auto": False, "offer_daily": 12, "offer_chain": 1, "offer_ack": None})
                res.check("директор: права мест и автопереноса, редакция окна",
                          (data["can_places"], data["can_auto"], data["offer_edition"]), (True, True, plan.OFFER_ACK_EDITION))
                rdata = _j(rec.get("/api/settings/sms"))["data"]
                res.check("регистратура: места — да, автоперенос — нет", (rdata["can_places"], rdata["can_auto"]),
                          (True, False))
                res.check("врачу экран SMS закрыт", med.get("/api/settings/sms").status, 403)

                r = save(rec, rdata["settings"], offer=True, offer_daily=20, offer_chain=0, offer_auto=True,
                         offer_ack={"ed": plan.OFFER_ACK_EDITION, "by": "Ana R", "at": "2026-11-06T07:00:00Z"})
                got = _j(r)["data"]["settings"]["link"] if r.status == 200 else {}
                res.check("стойка включила SMS о месте, потолок 20, цепочка 0; автоперенос и отметку окна — нет",
                          (r.msg, {k: got.get(k) for k in ("offer", "offer_daily", "offer_chain", "offer_auto",
                                                            "offer_ack")}),
                          ("ok_sms", {"offer": True, "offer_daily": 20, "offer_chain": 0, "offer_auto": False,
                                      "offer_ack": None}))
                r = rec.post_json("/api/settings/sms", {**_j(r)["data"]["settings"],
                                                        "offer_accept": plan.OFFER_ACK_EDITION})
                res.check("стойке «Am citit și accept» — 403", (r.status, r.msg), (403, "no_access"))
                cur = _j(boss.get("/api/settings/sms"))["data"]["settings"]
                r = save(boss, cur, offer_auto=True)
                res.check("директор: автоперенос без окна — отказ offer_ack", (r.status, r.msg), (409, "offer_ack"))
                r = boss.post_json("/api/settings/sms", {**cur, "link": {**cur["link"], "offer_auto": True},
                                                         "offer_accept": plan.OFFER_ACK_EDITION + 1})
                res.check("директор: чужая редакция окна — отказ offer_ack", r.msg, "offer_ack")
                res.check("отказы ничего не сохранили", link(boss)["offer_auto"], False)
                r = boss.post_json("/api/settings/sms", {**cur, "link": {**cur["link"], "offer_auto": True},
                                                         "offer_accept": plan.OFFER_ACK_EDITION})
                got = link(boss)
                res.ok("директор прочёл окно — автоперенос включён, отметка: редакция, кто, когда",
                       r.msg == "ok_sms" and got["offer_auto"] is True and got["offer_ack"]
                       and got["offer_ack"]["ed"] == plan.OFFER_ACK_EDITION and got["offer_ack"]["by"] == "Director"
                       and got["offer_ack"]["at"], repr((r.msg, got)))
                ack = got["offer_ack"]
                cfg = json.loads((d / "clinic.json").read_text(encoding="utf-8"))
                res.check("clinic.json › sms › link хранит места и отметку", {k: cfg["sms"]["link"].get(k) for k in
                                                                              ("offer", "offer_auto", "offer_ack")},
                          {"offer": True, "offer_auto": True, "offer_ack": ack})
                cur = _j(rec.get("/api/settings/sms"))["data"]["settings"]
                r = save(rec, cur, offer_auto=False, offer_ack={"ed": 9, "by": "x", "at": "y"})
                res.check("стойка не выключает автоперенос и не подменяет отметку",
                          (r.msg, link(boss)["offer_auto"], link(boss)["offer_ack"]), ("ok_sms", True, ack))
                r = save(boss, _j(boss.get("/api/settings/sms"))["data"]["settings"], offer_auto=False)
                res.check("директор выключил автоперенос; отметка окна осталась",
                          (r.msg, link(boss)["offer_auto"], link(boss)["offer_ack"]), ("ok_sms", False, ack))
                r = save(boss, _j(boss.get("/api/settings/sms"))["data"]["settings"], offer_auto=True)
                res.check("снова включить — без окна: эту редакцию уже прочли", (r.msg, link(boss)["offer_auto"]),
                          ("ok_sms", True))
                r = save(boss, _j(boss.get("/api/settings/sms"))["data"]["settings"], offer_daily=0, offer_chain=7)
                res.check("кривые потолок и цепочка — умолчания", (link(boss)["offer_daily"], link(boss)["offer_chain"]),
                          (12, 1))
                r = save(boss, _j(boss.get("/api/settings/sms"))["data"]["settings"], offer_daily="30")
                res.check("потолок строкой — умолчание, не 30", link(boss)["offer_daily"], 12)
                r = boss.post_json("/api/settings/sms", {**_j(boss.get("/api/settings/sms"))["data"]["settings"],
                                                         "day_before": {"on": True, "hour": 11, "variant": "cald"}})
                res.check("сохранение других переключателей места не стирает",
                          {k: link(boss)[k] for k in ("offer", "offer_auto", "offer_ack")},
                          {"offer": True, "offer_auto": True, "offer_ack": ack})
                res.check("летопись клиники: кто и что", events(d),
                          [("Ana R", "SMS despre locurile eliberate: pornite"),
                           ("Director", f"Mutare automată: „Am citit și accept” (ediția {plan.OFFER_ACK_EDITION})"),
                           ("Director", "Mutare automată la apăsarea pacientului: pornită"),
                           ("Director", "Mutare automată la apăsarea pacientului: oprită"),
                           ("Director", "Mutare automată la apăsarea pacientului: pornită")])

        # без права Premium: включить нельзя, выключить — можно
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms_offer_"))
        dirs.append(d)
        _clinic_weekdays(d, {"link": {"offer": True, "offer_auto": True,
                                      "offer_ack": {"ed": plan.OFFER_ACK_EDITION, "by": "Director",
                                                    "at": "2026-11-01T08:00:00Z"}}})
        (d / "license.json").write_text(lr._file(5, renew), encoding="utf-8")
        with Clock(_at(2026, 11, 6, 9, 0)):
            with Server(dir_=d, env={**KEY_ENV, **TICK}) as s:
                c = Client(s.url).login()
                cur = _j(c.get("/api/settings/sms"))["data"]["settings"]
                save(c, cur, offer=False, offer_auto=False)
                res.check("без Premium: выключить места и автоперенос можно",
                          (link(c)["offer"], link(c)["offer_auto"]), (False, False))
                save(c, _j(c.get("/api/settings/sms"))["data"]["settings"], offer=True)
                c.post_json("/api/settings/sms", {**_j(c.get("/api/settings/sms"))["data"]["settings"],
                                                  "link": {**link(c), "offer": True, "offer_auto": True},
                                                  "offer_accept": plan.OFFER_ACK_EDITION})
                res.check("без Premium: снова не включить — ни места, ни автоперенос",
                          (link(c)["offer"], link(c)["offer_auto"]), (False, False))
                # Plus: ссылка на визит — образец без просьбы ответить, по своей галочке и пока страница включена
                full = lambda: _j(c.get("/api/settings/sms"))["data"]  # noqa: E731
                seen = []
                for kw in ({}, {"plus": True}, {"plus": True, "page": False}):
                    save(c, full()["settings"], **{"plus": False, "page": True, **kw})
                    seen.append(full()["visit"]["on"])
                res.check("ссылка на визит без Premium: сама не включена; выключенная страница её гасит", seen, [False, True, False])
                view = full()["visit"]
                texts = [view["preview"][k]["text"] for k in ("ro", "ru")]
                res.ok("предпросмотр: адрес есть, просьбы ответить нет, частей столько, сколько названо",
                       all("https://" in t for t in texts) and "Confirmare" not in texts[0] and "Ответить" not in texts[1]
                       and {view["preview"][k]["segments"] for k in ("ro", "ru")} == {view["parts"]}, repr(view))
                save(c, full()["settings"], way=True)
                save(c, full()["settings"], confirm=False)
                res.check("«Cum ajung» переживает правку соседней галочки", link(c)["way"], True)
    finally:
        stand.close()
        for d in dirs:
            _rmtree_settled(d)


def suite_not_offered(res: Result) -> None:
    """Сервер не предлагает пакет (503 sms_not_offered): ни очереди, ни отправок,
    ни строки в летописи; без файла с renew — цикл спит."""
    stand = Stand()
    stand.account_reply = (503, {"ok": False, "code": "sms_not_offered", "text": "Pachetul SMS nu este disponibil"})
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms2_"))
    env = {**KEY_ENV, **TICK}
    try:
        _clinic_weekdays(d)
        (d / "license.json").write_text(lr._file(5, {"url": stand.url, "token": TOKEN}), encoding="utf-8")
        with Clock(_at(2026, 11, 6, 10, 30)) as clock:
            with Server(dir_=d, env=env) as s:
                c = Client(s.url).login()
                res.check("визит записан", add_appt(c, "2026-11-09", "12:00", "Sms Omega", "069000111").msg, "ok")
                time.sleep(1.5)
                res.ok("счёт спрошен, пакет не предлагается — отправок нет",
                       any(r["path"] == "/v1/sms/account" for r in stand.requests) and stand.sends == [], repr(stand.sends))
                res.check("очередь пуста", _sms_log(d), [])
                res.ok("лог без проходов SMS", "sms: tick" not in _log(s), _log(s)[-300:])
                # сервер передумал: предлагает — очередь оживает без перезапуска (счёт перечитывается)
                stand.account_reply = None
                clock.set(_at(2026, 11, 6, 10, 35))
                time.sleep(1.0)
                res.ok("пока счёт не перечитан (раз в 10 минут по часам), отправок нет", stand.sends == [])
                clock.set(_at(2026, 11, 6, 10, 45))
                got = _wait(lambda: len(stand.sends) >= 1)
                res.ok("после перечитывания счёта напоминание ушло", got, repr(stand.sends))
        # без файла с renew: спрашивать некого
        d2 = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms3_"))
        try:
            _clinic_weekdays(d2)
            shutil.copy(FIX / "valid.json", d2 / "license.json")
            n = len(stand.requests)
            with Clock(_at(2026, 11, 6, 10, 30)):
                with Server(dir_=d2, env=env) as s:
                    c = Client(s.url).login()
                    add_appt(c, "2026-11-09", "12:00", "Sms Psi", "069000111")
                    time.sleep(1.0)
                    res.ok("файл без renew: ни одного запроса к серверу", len(stand.requests) == n)
                    res.check("и ни одной строки очереди", _sms_log(d2), [])
        finally:
            _rmtree_settled(d2)
    finally:
        stand.close()
        _rmtree_settled(d)


# ---------- экраны (S6) ----------


def _j(r) -> dict:
    return json.loads(r.body)


def suite_screen(res: Result) -> None:
    """Setări › SMS и его API, плитка и пункт меню, отказ пациента в фише,
    лист acord по состоянию пакета, баннер остатка; затем «не предлагается»."""
    stand = Stand()
    renew = {"url": stand.url, "token": TOKEN}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms4_"))
    env = {**KEY_ENV, **TICK}
    try:
        _clinic_weekdays(d)
        (d / "license.json").write_text(lr._file(5, renew), encoding="utf-8")
        with Clock(_at(2026, 11, 6, 9, 0)) as clock:
            with Server(dir_=d, env=env) as s:
                c = Client(s.url).login()
                res.check("без входа — 401", Client(s.url).get("/api/settings/sms").status, 401)
                page = c.get("/admin/settings/sms")
                res.ok("страница — React-экран settings_sms", page.status == 200
                       and 'data-screen="settings_sms"' in page.body, page.body[:300])
                data = _wait(lambda: (_j(c.get("/api/settings/sms"))["data"] or {}) if
                             _j(c.get("/api/settings/sms"))["data"].get("offered") else None) or _j(c.get("/api/settings/sms"))["data"]
                res.ok("экран: доступен, предложен, включён, остаток 100, от DentPilot, директору можно заказывать",
                       data["available"] and data["offered"] and data["enabled"] and data["account"]["balance"] == 100
                       and data["account"]["from"] == "DentPilot" and data["can_order"] and data["why"] == "", repr(data)[:600])
                last = (_wait(lambda: _j(c.get("/api/settings/sms"))["data"]["last"] or None
                              if _j(c.get("/api/settings/sms"))["data"]["last"]["at"] else None)
                        or data["last"])
                res.ok("ultima verificare: `at` — UTC для проверок, `when` — час КЛИНИКИ готовой строкой "
                       "(09:00 у клиники = 07:00Z; экран резал ISO и показывал 07:00)",
                       str(last["at"]).startswith("2026-11-06T07:") and str(last.get("when")).startswith("06.11.2026 09:"),
                       repr(last))
                res.check("настройки — умолчания (кнопка Rechemări включена, Олег 30.10)", data["settings"],
                          {"day_before": {"on": True, "hour": 10, "variant": "standard"},
                           "same_day": {"on": False, "hours": 2, "variant": "standard"}, "phone_line": False,
                           "recall": {"on": True, "variant": "standard", "auto": False},
                           "link": plan.DEFAULTS["link"]})
                res.check("блок ответа ссылкой: без права Premium — недоступен и выключен",
                          {k: data["link"][k] for k in ("allowed", "confirm", "on", "notify", "notify_on", "parts",
                                                         "variant", "event")},
                          {"allowed": False, "confirm": False, "on": False, "notify": True, "notify_on": False,
                           "parts": 2, "variant": "detaliat", "event": "day_before"})
                res.ok("предпросмотр текста со ссылкой: RO и RU, ровно 2 части, ссылка-образец",
                       all(data["previews"]["link"][lang]["segments"] == 2 for lang in ("ro", "ru"))
                       and "Confirmare/anulare: https://v.dentpilot.md/K7Q2MX" in data["previews"]["link"]["ro"]["text"],
                       repr(data["previews"].get("link")))
                res.check("лимит автоматических рекламаций в день — число экрану", data["options"]["recall_auto_daily"], 20)
                pr = data["previews"]["recall"]["standard"]
                res.ok("предпросмотр Rechemări: клиника и телефон, без даты и услуги, один сегмент RO и RU",
                       "Clinica Test" in pr["ro"]["text"] and "+373 60 000 000" in pr["ro"]["text"]
                       and "controlul periodic" in pr["ro"]["text"] and pr["ro"]["segments"] == 1
                       and pr["ru"]["segments"] == 1 and "осмотр" in pr["ru"]["text"], repr(pr))
                res.check("варианты Rechemări — Standard и Scurt",
                          [v["key"] for v in data["options"]["recall_variants"]], ["standard", "scurt"])
                pv = data["previews"]["day_before"]["standard"]
                res.ok("предпросмотр накануне: «maine», название клиники, один сегмент, RO и RU",
                       "maine" in pv["ro"]["text"] and "Clinica Test" in pv["ro"]["text"] and pv["ro"]["segments"] == 1
                       and "завтра" in pv["ru"]["text"] and pv["ru"]["segments"] == 1, repr(pv))
                res.ok("предпросмотр в день визита: «astazi»",
                       "astazi" in data["previews"]["same_day"]["scurt"]["ro"]["text"])
                res.ok("варианты и часы — списком, личного текста нет",
                       [(v["key"], v["parts"]) for v in data["options"]["variants"]]
                       == [("standard", 1), ("scurt", 1), ("oficial", 1), ("cald", 1), ("detaliat", 2)]
                       and data["options"]["hours"][0] == 8 and data["options"]["leads"] == [1, 2, 3], repr(data["options"]))
                res.ok("плитка хаба и пункт меню «SMS pacienți»",
                       any(t["href"] == "/admin/settings/sms" and "100 SMS" in t["hint"][0]["t"]
                           for t in _j(c.get("/api/settings/hub"))["data"]["tiles"])
                       and any(i["key"] == "sms" and i["dot"] == "ok" for i in shell_model(c.get("/admin").body)["nav"]["sync"]))
                res.ok("предупреждения у пункта меню нет: 100 SMS — выше порога 30",
                       not any(i.get("alert") for i in shell_model(c.get("/admin").body)["nav"]["sync"]))

                # переключатели — сохраняются сразу, цикл просыпается
                r = c.post_json("/api/settings/sms", {"day_before": {"on": True, "hour": 11, "variant": "cald"},
                                                      "same_day": {"on": True, "hours": 3, "variant": "scurt"},
                                                      "phone_line": True})
                res.ok("сохранение — ok_sms с данными", r.msg == "ok_sms" and _j(r)["data"]["settings"]["same_day"]["on"], r.body[:300])
                cfg = json.loads((d / "clinic.json").read_text(encoding="utf-8"))
                res.check("clinic.json › sms (ключи recall и link — умолчание, не стёрты: прайор 08-16)", cfg.get("sms"),
                          {"day_before": {"on": True, "hour": 11, "variant": "cald"},
                           "same_day": {"on": True, "hours": 3, "variant": "scurt"}, "phone_line": True,
                           "recall": {"on": True, "variant": "standard", "auto": False},
                           "link": plan.DEFAULTS["link"]})
                r = c.post_json("/api/settings/sms", {**_j(r)["data"]["settings"], "link": {"confirm": True}})
                res.check("без права Premium галочку ответа ссылкой не поставить",
                          (r.msg, _j(r)["data"]["settings"]["link"]), ("ok_sms", plan.DEFAULTS["link"]))
                r = c.post_json("/api/settings/sms", {**_j(r)["data"]["settings"], "link": {"confirm": True, "notify": False}})
                res.check("без права: плашку ответов выключить можно — запрет только на ссылку",
                          _j(r)["data"]["settings"]["link"], {**plan.DEFAULTS["link"], "notify": False})
                data = _j(c.get("/api/settings/sms"))["data"]
                res.ok("предпросмотр со строкой телефона клиники",
                       data["previews"]["day_before"]["cald"]["ro"]["text"].endswith("\nAnulare: +373 60 000 000"))
                r = c.post_json("/api/settings/sms", {"day_before": {"on": True, "hour": 99, "variant": "zzz"}})
                res.check("кривые значения — умолчания, не отказ", _j(r)["data"]["settings"]["day_before"],
                          {"on": True, "hour": 10, "variant": "standard"})
                res.check("не JSON — 422 bad_sms", c.post("/api/settings/sms", x="1").msg, "bad_sms")

                # директор: нота, имя, тест
                r = c.post_json("/api/settings/sms/order", {"pack": 100})
                res.ok("пополнение — sms_order_ok с нотой и ссылкой", r.msg == "sms_order_ok"
                       and _j(r)["data"]["reference"] == "DP-77" and _j(r)["data"]["units"] == 100, r.body[:300])
                res.check("стенд получил заказ",
                          next((x["json"] for x in reversed(stand.requests) if x["path"] == "/v1/sms/order"), None),
                          {"pack": 100})
                # ожидающие ноты SMS: блок на экране, пока нота ждёт оплаты
                res.ok("ответ заказа: адрес страницы оплаты своего сервера и свежие данные экрана (`screen`)",
                       _j(r)["data"]["pay_url"] == stand.base + "/plata/x"
                       and _j(r)["data"]["screen"]["account"]["balance"] == 100 and _j(r)["data"]["screen"]["can_order"],
                       r.body[:400])
                res.ok("сервер до 05.11 (нот в счёте нет): `notes` — None, экран открывается как раньше",
                       _j(r)["data"]["screen"]["account"]["notes"] is None
                       and _j(c.get("/api/settings/sms"))["data"]["account"]["notes"] is None)
                stand.order_url = "https://evil.example/plata/x"
                r = c.post_json("/api/settings/sms/order", {"pack": 100})
                res.check("⛔ адрес оплаты не того сервера в ответе заказа — пусто (кнопки карты не будет)",
                          (r.msg, _j(r)["data"]["pay_url"]), ("sms_order_ok", ""))
                stand.order_url = None
                good = {"kind": "sms", "reference": "DP-77", "amount": 150, "units": 100, "pay_url": stand.base + "/plata/x"}
                stand.account["notes"] = [
                    {**good, "extra": "лишнее поле"},
                    {"kind": "sms_name", "reference": "DP-78", "amount": "200", "units": None,
                     "pay_url": "https://evil.example/plata/x"},
                    {"kind": "license", "reference": "DP-79", "amount": 1, "units": None, "pay_url": ""},
                    {"kind": "sms", "reference": "", "amount": 1, "units": 1, "pay_url": ""},
                    {"kind": "sms", "reference": "DP-80", "amount": "много", "units": 1, "pay_url": ""}, "мусор"]
                r = c.post_json("/api/settings/sms/refresh", {})
                res.check("ноты счёта: известные виды и поля; чужой адрес оплаты — пусто; кривые строки пропущены",
                          _j(r)["data"]["account"]["notes"],
                          [good, {"kind": "sms_name", "reference": "DP-78", "amount": 200, "units": None, "pay_url": ""}])
                res.ok("кривые ноты счёт не роняют: остаток и отправка на месте",
                       _j(r)["data"]["account"]["balance"] == 100 and _j(r)["data"]["enabled"])
                stand.account["notes"] = []
                res.check("нота оплачена — сервер шлёт пустой список, блока нет",
                          _j(c.post_json("/api/settings/sms/refresh", {}))["data"]["account"]["notes"], [])
                stand.account["notes"] = "не список"
                res.check("не список — как отсутствие поля (None), не падение",
                          _j(c.post_json("/api/settings/sms/refresh", {}))["data"]["account"]["notes"], None)
                del stand.account["notes"]
                # подарки Premium: добавочные поля облака — до экрана, кривое — None
                acc = _j(c.post_json("/api/settings/sms/refresh", {}))["data"]["account"]
                res.check("облако без подарков: `gifts` — None, `name_year` пусто (строк на экране нет)",
                          (acc["gifts"], acc["name_year"]), (None, ""))
                stand.account["name_year"] = "free"
                stand.account["gifts"] = {"bonus_units": 80, "bonus_at": "2026-11-11T22:30:00Z",
                                          "name_free_until": "2027-11-12T00:00:00Z", "extra": 1}
                acc = _j(c.post_json("/api/settings/sms/refresh", {}))["data"]["account"]
                res.check("подарки Premium: 80 SMS с днём начисления в часах клиники, имя в Premium",
                          (acc["gifts"], acc["name_year"]),
                          ({"bonus_units": 80, "bonus_day": "12.11.2026", "name_free": True}, "free"))
                stand.account["name_year"] = "взлом"
                stand.account["gifts"] = {"bonus_units": "80", "bonus_at": "вчера", "name_free_until": None}
                acc = _j(c.post_json("/api/settings/sms/refresh", {}))["data"]["account"]
                res.check("кривые подарки — без строк: число не число, время не время, имя не оплачено",
                          (acc["gifts"], acc["name_year"]),
                          ({"bonus_units": 0, "bonus_day": "", "name_free": False}, ""))
                stand.account["gifts"] = "не словарь"
                res.check("подарки не словарь — как отсутствие поля",
                          _j(c.post_json("/api/settings/sms/refresh", {}))["data"]["account"]["gifts"], None)
                del stand.account["gifts"], stand.account["name_year"]
                r = c.post_json("/api/settings/sms/sender", {"name": "Clinica Tst"})
                res.ok("заявка на имя — sms_sender_ok, в счёте requested", r.msg == "sms_sender_ok"
                       and _j(r)["data"]["account"]["sender_state"] == "requested", r.body[:300])
                r = c.post_json("/api/settings/sms/test", {"phone": "069000111"})
                res.ok("тестовая SMS — sms_test_ok, ушла стендом видом test", r.msg == "sms_test_ok"
                       and stand.sends[-1]["json"]["kind"] == "test" and stand.sends[-1]["json"]["to"] == "69000111", r.body[:200])
                r = c.post_json("/api/settings/sms/test", {"phone": "12345"})
                res.ok("кривой номер — 409 sms_denied с полем phone и словами",
                       r.status == 409 and r.msg == "sms_denied" and _j(r).get("field") == "phone", r.body[:300])
                stand.send_mode = "balance"
                r = c.post_json("/api/settings/sms/test", {"phone": "069000111"})
                res.ok("отказ сервера — его словами", r.msg == "sms_denied" and "terminat" in _j(r)["text"], r.body[:300])
                stand.send_mode = "ok"

                # фиша: отказ пациента одним полем; лист acord по состоянию пакета
                pid = new_patient(c, "Sms Refuz", "069000777")
                r = c.post_json(f"/api/patients/{pid}/sms-off", {"on": True})
                j = _j(r)
                res.ok("«Fără remindere SMS» — ok_card, профиль sms_off, летопись",
                       r.msg == "ok_card" and j["data"]["profile"]["sms_off"] is True
                       and any(a["kind"] == "sms_off" and a["text"].startswith("Remindere SMS oprite")
                               for a in j["data"]["activity"]["items"]), r.body[:300])
                res.check("остальной профиль цел", j["data"]["profile"]["phone"], "069000777")
                r = c.post_json(f"/api/patients/{pid}/sms-off", {"on": False})
                res.check("снято", _j(r)["data"]["profile"]["sms_off"], False)
                sheet = c.get(f"/admin/patient/{pid}/acord").body
                res.ok("acord при работающем пакете: SMS в основаниях и в разделе хранения",
                       "(prin SMS)" in sheet and "operatorului SMS.MD" in sheet, sheet[-2500:])
                sheet_ru = c.get(f"/admin/patient/{pid}/acord?lang=ru").body
                res.ok("acord RU: то же", "(по SMS)" in sheet_ru and "оператору SMS.MD" in sheet_ru)
                # кнопка «SMS» в Rechemări — тоже SMS: пока её галочка стоит
                # (умолчание), лист говорит про SMS и при выключенных событиях
                c.post_json("/api/settings/sms", {"day_before": {"on": False}, "same_day": {"on": False}})
                sheet = c.get(f"/admin/patient/{pid}/acord").body
                res.ok("события выключены, галочка Rechemări стоит — лист всё ещё с SMS (active по ней)",
                       "(prin SMS)" in sheet and "telefon, e-mail sau SMS" in sheet, sheet[-2500:])
                c.post_json("/api/settings/sms", {"day_before": {"on": False}, "same_day": {"on": False},
                                                  "recall": {"on": False}})
                sheet = c.get(f"/admin/patient/{pid}/acord").body
                res.ok("события и галочка Rechemări выключены — лист прежний, без SMS",
                       "(prin SMS)" not in sheet and "operatorului SMS.MD" not in sheet)
                res.ok("плитка: «oprit», пункт меню с точкой off",
                       any(t["href"] == "/admin/settings/sms" and t["hint"][0]["t"] == "oprit"
                           for t in _j(c.get("/api/settings/hub"))["data"]["tiles"])
                       and any(i["key"] == "sms" and i["dot"] == "off" for i in shell_model(c.get("/admin").body)["nav"]["sync"]))
                c.post_json("/api/settings/sms", {"day_before": {"on": True}})

                # «мало SMS» по штукам: прогноз расхода — справка экрана,
                # порогом он больше не служит; пороги на границах — test_notices
                for i in range(12):
                    r = add_appt(c, "2026-10-30", f"{8 + i % 6:02d}:00", f"Sms Vechi {i}", f"0690001{i:02d}",
                                 doctor="d2" if i < 6 else "d3")
                    res.check(f"визит прошлого месяца {i} записан", r.msg, "ok_past")
                stand.account["balance"] = 1
                clock.set(_at(2026, 11, 6, 9, 30))
                r = c.post_json("/api/settings/sms/refresh", {})
                data = _wait(lambda: (lambda x: x if x["forecast"]["visits"] >= 12 else None)(_j(c.get("/api/settings/sms"))["data"]))
                res.ok("прогноз: 12 визитов за 30 дней, остаток 1 — мало (порог 30)",
                       data and data["forecast"]["month"] == 12 and data["forecast"]["days_left"] == 2
                       and data["low"] and data["low"]["left"] == 1 and data["low"]["limit"] == 30,
                       repr(data and data["forecast"]) + repr(data and data["low"]))
                item = next((i for i in shell_model(c.get("/admin").body)["nav"]["sync"] if i["key"] == "sms"), {})
                res.ok("у пункта меню — предупреждение с остатком, без дней; баннера в оболочке нет",
                       item.get("alert", "").startswith("Pachetul SMS se termină. Au rămas 1 SMS în pachet")
                       and "zile" not in item.get("alert", "")
                       and "sms" not in shell_model(c.get("/admin").body)["signals"], repr(item))

                # модуль выключен в облаке, два кода: тариф Basic и тумблер облака;
                # у тумблера причина без «Plus» — клиника под ним может быть и на Plus
                for code, plus in (("sms_basic", True), ("sms_off", False)):
                    stand.account.update(enabled=False, blocked=code)
                    c.post_json("/api/settings/sms/refresh", {})
                    data = _wait(lambda: (lambda x: x if x.get("blocked") == code else None)(
                        _j(c.get("/api/settings/sms"))["data"])) or _j(c.get("/api/settings/sms"))["data"]
                    res.ok(f"модуль выключен ({code}): offered, не enabled, код с сервера, "
                           f"причина {'называет' if plus else 'не называет'} Plus",
                           data["offered"] and not data["enabled"] and data["blocked"] == code
                           and data["why"].startswith("modulul SMS este oprit")
                           and ("DentPilot Plus și Premium" in data["why"]) == plus, repr(data)[:400])
                src = (BOT / "app" / "core" / "labels.py").read_text(encoding="utf-8")
                want = {k: re.search(rf'^{n} = "([^"]+)"', src, re.M).group(1)
                        for k, n in (("phone", "SUPPORT_PHONE"), ("email", "FEEDBACK_EMAIL"))}
                res.check("контакты для возобновления — те же, что на странице активации", data.get("support"), want)
                stand.account.update(enabled=True, blocked="")
                c.post_json("/api/settings/sms/refresh", {})

                # не предлагается: плитка молчит, пункта нет, экран объясняет
                stand.account_reply = (503, {"ok": False, "code": "sms_not_offered", "text": "nu"})
                c.post_json("/api/settings/sms/refresh", {})
                data = _j(c.get("/api/settings/sms"))["data"]
                res.ok("не предлагается: offered=false, причина словами, счёта нет",
                       data["available"] and not data["offered"] and data["account"] is None
                       and "disponibil" in data["why"], repr(data)[:300])
                res.ok("плитки и пункта меню нет, баннера нет",
                       not any(t["href"] == "/admin/settings/sms" for t in _j(c.get("/api/settings/hub"))["data"]["tiles"])
                       and not any(i["key"] == "sms" for i in shell_model(c.get("/admin").body)["nav"]["sync"]))
                res.check("заказ без пакета — 409 sms_denied", c.post_json("/api/settings/sms/order", {"pack": 100}).status, 409)
        # файл без renew: экран говорит «только в активированном программе»
        d2 = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms5_"))
        try:
            _clinic_weekdays(d2)
            shutil.copy(FIX / "valid.json", d2 / "license.json")
            with Server(dir_=d2, env=env) as s:
                c = Client(s.url).login()
                data = _j(c.get("/api/settings/sms"))["data"]
                res.ok("без renew: available=false, предпросмотров нет", not data["available"] and data["previews"] == {})
                res.check("заказ — 409 sms_unavailable", c.post_json("/api/settings/sms/order", {"pack": 100}).msg, "sms_unavailable")
        finally:
            _rmtree_settled(d2)
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_screen_fresh(res: Result) -> None:
    """Ответ «Verifică acum» и сохранения несёт свежие прогноз и час сверки; год имени — день и «кончился»."""
    stand = Stand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms6_"))
    try:
        _clinic_weekdays(d)
        (d / "license.json").write_text(lr._file(5, {"url": stand.url, "token": TOKEN}), encoding="utf-8")
        # проход раз в 10 минут, как у клиники: свежее может принести только сам ответ
        with Clock(_at(2026, 11, 6, 9, 0)) as clock, Server(dir_=d, env={**KEY_ENV, "DENTART_SMS_TICK_S": "600"}) as s:
            c = Client(s.url).login()
            get = lambda: _j(c.get("/api/settings/sms"))["data"]  # noqa: E731 — три вызова, не функция
            refresh = lambda: _j(c.post_json("/api/settings/sms/refresh", {}))["data"]  # noqa: E731
            _wait(lambda: get()["last"]["at"])
            for i in range(3):
                add_appt(c, "2026-10-30", f"{9 + i:02d}:00", f"Sms Vechi {i}", f"06900010{i}", doctor="d2")
            clock.set(_at(2026, 11, 6, 9, 47))
            data = refresh()
            res.check("«Verifică acum»: прогноз и час сверки — в самом ответе",
                      (data["forecast"]["visits"], data["forecast"]["month"], data["last"]["when"]),
                      (3, 3, "06.11.2026 09:47"))
            data = _j(c.post_json("/api/settings/sms", {**data["settings"], "same_day": {
                "on": True, "hours": 2, "variant": "standard"}}))["data"]
            res.check("включили второе напоминание — прогноз в ответе уже по нему",
                      (data["forecast"]["month"], data["forecast"]["parts"]), (6, {"day_before": 1, "same_day": 1}))
            for until, year, want in (
                    ("2027-10-31T22:30:00Z", "on", ("01.11.2027", False)),
                    ("2026-10-31T22:30:00Z", "over", ("01.11.2026", True)),
                    ("2026-10-31T22:30:00Z", None, ("01.11.2026", True)),      # облако без `name_year`
                    ("2026-10-31T22:30:00Z", "free", ("01.11.2026", False)),
                    ("позавчера", "on", ("", False))):
                stand.account.update(sender="ZambetDent", sender_state="active", sender_until=until, name_year=year)
                acc = refresh()["account"]
                res.check(f"год имени до {until}, у облака «{year}»", (acc["sender_day"], acc["sender_over"]), want)
            stand.account_reply = (503, {"ok": False, "code": "x"})
            was = get()["last"]["when"]
            clock.set(_at(2026, 11, 6, 10, 20))
            res.ok("сервер не ответил — час сверки не двигается сам от нажатия",
                   c.post_json("/api/settings/sms/refresh", {}).status == 503 and was == "06.11.2026 09:47", was)
    finally:
        stand.close()
        _rmtree_settled(d)


def _off(d: pathlib.Path, pid: int) -> int:
    return _rows(d, "SELECT COALESCE(sms_off, 0) AS v FROM patients WHERE id = ?", pid)[0]["v"]


def suite_box(res: Result) -> None:
    """Галочка «SMS reminder» окна записи; ветка PIN-файла, а не ADMIN_KEY: у ADMIN_KEY одна роль — директор."""
    stand = Stand()
    renew = {"url": stand.url, "token": TOKEN}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_sms6_"))
    env = {**KEY_ENV, **TICK, "ADMIN_KEY": ""}
    mon, tue = "2026-11-09", "2026-11-10"
    oprite, pornite = ("Remindere SMS oprite — la cererea pacientului",
                       "Remindere SMS pornite din nou")
    try:
        _clinic_weekdays(d)
        (d / "license.json").write_text(lr._file(5, renew), encoding="utf-8")
        with Clock(_at(2026, 11, 6, 9, 0)):
            with Server(dir_=d, env=env) as s:
                boss = Client(s.url)
                boss.post("/admin/setup", pin1="1111", pin2="1111")
                for uid, role, pin, extra in (("ana", "receptie", "3333", {}),
                                              ("d2", "medic", "2222", {"doctor_id": "d2"})):
                    res.check(f"учётка {role} заведена", boss.post_json(
                        "/api/settings/users", {"uid": uid, "name": uid.title(), "role": role,
                                                "pin": pin, **extra}).msg, "ok_user")
                rec, med = Client(s.url), Client(s.url)
                rec.post("/admin/login", password="3333", next="/admin")
                med.post("/admin/login", password="2222", next="/admin")

                # видимость: пакет и право
                res.ok("пакет заработал — директору галочка в форме дня",
                       _wait(lambda: day_model(boss, mon)["form"]["sms"]) is True)
                res.ok("регистратуре — в форме дня и в форме пустого часа панели",
                       day_model(rec, mon)["form"]["sms"] is True
                       and panel_live(rec, mon)["slotform"]["sms"] is True)
                res.ok("врачу — ни там, ни там (Олег 22.10)",
                       day_model(med, mon)["form"]["sms"] is False
                       and panel_live(med, mon)["slotform"]["sms"] is False)

                # справка окна по номеру
                r = rec.post_json("/api/schedule/sms-of", {"phone": "069000801"})
                res.ok("новый номер — галочка стоит", r.status == 200 and _j(r)["data"] == {"sms": True},
                       r.body[:200])
                r = med.post_json("/api/schedule/sms-of", {"phone": "069000801"})
                res.check("врачу справка закрыта", (r.status, r.msg), (403, "no_access"))

                # новый без поля — SMS включены, летопись молчит
                res.check("A: запись без поля", add_appt(rec, mon, "12:00", "Box Alfa", "069000801").msg, "ok")
                a = pid_by_phone(boss, "069000801")
                res.ok("A: новый пациент — SMS включены, строк SMS в летописи нет",
                       _off(d, a) == 0 and _events(d, a) == [], repr(_events(d, a)))
                # новый со снятой галочкой
                res.check("B: запись со снятой галочкой",
                          add_appt(rec, mon, "13:00", "Box Beta", "069000802", sms=False).msg, "ok")
                b = pid_by_phone(boss, "069000802")
                res.ok("B: sms_off=1 и строка летописи фиши, подписанная вошедшим",
                       _off(d, b) == 1 and _events(d, b) == [oprite]
                       and _rows(d, "SELECT actor FROM activity WHERE patient_id = ? AND kind = 'sms_off'",
                                 b)[0]["actor"] == "Ana", repr(_events(d, b)))
                card = _j(boss.get(f"/api/patients/{b}"))["data"]["profile"]
                res.check("фиша B показывает тот же отказ", card["sms_off"], True)
                r = rec.post_json("/api/schedule/sms-of", {"phone": "069 000-802"})
                res.check("справка по номеру B (те же цифры с пробелами) — не стоит", _j(r)["data"], {"sms": False})

                # без поля — не тронут; то же значение — без второй строки
                res.check("B: вторая запись без поля",
                          add_appt(rec, tue, "12:00", "Box Beta", "069000802").msg, "ok")
                res.ok("B: без поля sms_off не тронут", _off(d, b) == 1 and len(_events(d, b)) == 1)
                res.check("B: третья запись с той же снятой галочкой",
                          add_appt(rec, tue, "13:00", "Box Beta", "069000802", sms=False).msg, "ok")
                res.ok("B: значение не сменилось — второй строки нет", _events(d, b) == [oprite],
                       repr(_events(d, b)))
                res.check("B: запись с поставленной галочкой",
                          add_appt(rec, tue, "14:00", "Box Beta", "069000802", sms=True).msg, "ok")
                res.ok("B: SMS снова включены, строка «pornite din nou»",
                       _off(d, b) == 0 and _events(d, b) == [oprite, pornite], repr(_events(d, b)))

                # не ответ пациента — не запись
                r = add_appt(rec, mon, "12:00", "Box Alfa", "069000801", sms=False)
                res.ok("A: отказ записи (тот же час) — sms_off не тронут",
                       r.msg != "ok" and _off(d, a) == 0, f"{r.msg} {_off(d, a)}")
                res.check("A: поле не bool (0) — «не сообщали»",
                          (add_appt(rec, tue, "15:00", "Box Alfa", "069000801", sms=0).msg, _off(d, a)),
                          ("ok", 0))
                res.check("без телефона: запись со снятой галочкой",
                          add_appt(rec, tue, "16:00", "Box Fara", "", nophone=True, sms=False).msg, "ok")
                res.check("без телефона: sms_off не тронут",
                          _rows(d, "SELECT COALESCE(sms_off, 0) AS v FROM patients WHERE name = 'Box Fara'")[0]["v"], 0)
                res.check("C: врач прислал снятую галочку — запись идёт",
                          add_appt(med, mon, "14:00", "Box Gama", "069000803", sms=False).msg, "ok")
                cc = pid_by_phone(boss, "069000803")
                res.ok("C: у врача права нет — sms_off не тронут", _off(d, cc) == 0 and _events(d, cc) == [])
                # словарь общий с фишей, а летопись хранит готовую строку: фиша обязана писать
                # прежние литералы байт в байт (тире, диакритика)
                rec.post_json(f"/api/patients/{cc}/sms-off", {"on": True})
                rec.post_json(f"/api/patients/{cc}/sms-off", {"on": False})
                res.ok("фиша пишет в летопись прежние строки байт в байт",
                       [t.encode("utf-8") for t in _events(d, cc)]
                       == [b"Remindere SMS oprite \xe2\x80\x94 la cererea pacientului",
                           b"Remindere SMS pornite din nou"], repr(_events(d, cc)))

                # пакет выключен — галочки нет, присланное не пишется. Кнопка «SMS» в
                # Rechemări — тоже SMS: пока её галочка стоит, пакет активен
                boss.post_json("/api/settings/sms", {"day_before": {"on": False}, "same_day": {"on": False}})
                res.ok("события выключены, галочка Rechemări стоит — пакет активен, галочка окна есть",
                       day_model(rec, mon)["form"]["sms"] is True)
                boss.post_json("/api/settings/sms", {"day_before": {"on": False}, "same_day": {"on": False},
                                                     "recall": {"on": False}})
                res.ok("события и галочка Rechemări выключены — галочки нет ни в форме дня, ни у панели",
                       day_model(rec, mon)["form"]["sms"] is False
                       and panel_live(rec, mon)["slotform"]["sms"] is False)
                res.check("A: запись со снятой галочкой при выключенном пакете",
                          add_appt(rec, mon, "15:00", "Box Alfa", "069000801", sms=False).msg, "ok")
                res.ok("A: sms_off не тронут", _off(d, a) == 0 and _events(d, a) == [])
    finally:
        stand.close()
        _rmtree_settled(d)
