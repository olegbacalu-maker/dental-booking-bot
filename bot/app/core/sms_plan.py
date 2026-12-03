"""Готовые тексты SMS и час отправки (S5) — чистые функции, без проекта, диска и часов.

Контракт — docs/dentpilot-2/sms.md › «События», «Шаблоны и сегменты». Модуль
не импортирует ничего из проекта (как license_renew.py и sms_rule.py): прогон
грузит его по пути и держит на нём «каждый готовый текст — один сегмент» и
пограничные правила часа, а прогон сервера сверяет с ним белый список
подстановок личного текста клиники. Время приходит аргументами.

⭐ Тексты пишем мы, клиника их не правит (Олег 16.10): одна «ă» или «—» от
регистратора удваивает цену каждой SMS, а дописанное «extracție» или имя врача
— уже данные о здоровье. Клиника выбирает вариант на событие и строку с
телефоном для отмены; свой текст — только по заявке, через админку облака
(`CUSTOM`, приезжает в /v1/sms/account).

⛔ Подстановки — только `PLACEHOLDERS`: ни врача, ни услуги, ни имени
пациента. SMS читают с экрана блокировки, и она проходит через двух
обработчиков. Держит `test_structure` («подстановки SMS — белый список»).

⚠️ Румынский — без диакритики и типографских знаков: одна «ă», «—», «„”» или
«’» переводит всю SMS в UCS-2, и она стоит вдвое. Название клиники и телефон
приходят от клиники — их приводит `fold()`. Русский — UCS-2 всегда, 70 знаков
на сегмент: один сегмент держится на названии до `NAME_MAX["ru"]` знаков.
⚠️ В тексте всегда дата, а не только «maine»: оператор пытается доставить
сутки, и SMS, дошедшая после визита, не должна вводить в заблуждение.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta

# ---------- события ----------

DAY_BEFORE, SAME_DAY = "day_before", "same_day"
EVENTS = (DAY_BEFORE, SAME_DAY)
HOURS_X = tuple(range(8, 21))       # час напоминания накануне: 08:00…20:00
LEAD_HOURS = (1, 2, 3)              # «în ziua vizitei» — за 1, 2 или 3 часа
PHONE_LINE_KEY = "phone_line"
# «Rechemări» (30.10): reamintirea controlului periodic — не событие очереди, а
# кнопка в строке списка (Олег 30.10, В1 = А); галочка — можно ли её нажимать.
# Утром 30.10 (В1 → В, «у нас просто ещё нет клиник»): вторая галочка `auto`
# — цикл шлёт сам строки «De sunat», ВЫКЛЮЧЕНА по умолчанию (у клиники с
# историей включённая дала бы десятки SMS в первый день) и не больше
# RECALL_AUTO_DAILY в день: первый тик после включения берёт самых
# просроченных до лимита, остальные — в следующие дни. Кнопка лимитом не
# ограничена; ключ у обеих один — вторую SMS на цикл не даст ни сервер, ни
# `sms_log`.
RECALL = "recall"
RECALL_AUTO_DAILY = 20
# виды SMS мест у сервера: о свободном месте со ссылкой; «programarea a fost mutată» — общий
# вид `changed` (стоп-кран мест его не трогает: перенесённому сообщить нужно всегда)
OFFER_KIND, MOVED_KIND = "offer", "changed"
MOVED_PREFIX = "moved:"

# ---------- настройки клиники: clinic.json › sms ----------

STANDARD, SCURT, OFICIAL, CALD = "standard", "scurt", "oficial", "cald"
# Длинный текст для клиник с SMS (Plus и Premium): честно две части, и экран
# называет их числом из VARIANT_PARTS, а не словами «un SMS».
DETALIAT = "detaliat"
CUSTOM = "propriu"                  # личный текст клиники — по заявке, из админки
VARIANTS = (STANDARD, SCURT, OFICIAL, CALD, DETALIAT)
VARIANT_LABEL = {STANDARD: "Standard", SCURT: "Scurt", OFICIAL: "Oficial", CALD: "Cald",
                 DETALIAT: "Detaliat", CUSTOM: "Textul clinicii"}
# Сколько частей стоит румынский текст в худшем случае (название 30 знаков,
# самое длинное слово дня, строка телефона) — то, что экран обещает клинике и
# что прогон держит равенством (test_sms.suite_plan). Русский текст и личный
# текст клиники считает предпросмотр.
VARIANT_PARTS = {STANDARD: 1, SCURT: 1, OFICIAL: 1, CALD: 1, DETALIAT: 2}

# Ответ пациента ссылкой (Premium): галочка `link.confirm`, по умолчанию выключена —
# включает директор, видя предупреждение «2 SMS». Работает только вместе с правом
# `sms_link` в файле лицензии; ссылка — только у напоминания накануне: в день
# визита ответ спрашивать поздно, а расход удвоился бы дважды.
LINK_KEY = "link"
LINK_EVENT = DAY_BEFORE

# Свободное место SMS-ом (Premium) — те же `link`: `offer` — SMS о месте желающим,
# `offer_auto` — нажатие «Vreau» переносит само (иначе просьба стойке), `offer_daily` —
# потолок SMS о месте в день, `offer_chain` — до какой глубины цепочки место предлагается
# SMS-ом (0 — только первое место; глубже — строкой стойке). `offer_ack` пишет только
# сервер: директор прочёл окно «Am citit și accept» этой редакции — без него `offer_auto`
# не действует, а новая редакция окна просит прочесть заново.
OFFER_DAILY = range(1, 51)
OFFER_CHAIN = range(0, 4)
OFFER_ACK_EDITION = 1
OFFER_PLACE_KEYS = ("offer", "offer_daily", "offer_chain")

# Умолчания — решения Олега 16.10: накануне в 10:00 включено, в день визита
# за 2 часа выключено, строки телефона нет.
DEFAULTS = {DAY_BEFORE: {"on": True, "hour": 10, "variant": STANDARD},
            SAME_DAY: {"on": False, "hours": 2, "variant": STANDARD},
            PHONE_LINE_KEY: False,
            # кнопка «SMS» в Rechemări — включена по умолчанию (Олег 30.10, В5 = А);
            # автоматическая отправка — выключена
            RECALL: {"on": True, "variant": STANDARD, "auto": False},
            # notify — плашка «пациент ответил» на главной у стойки и директора (врачу — его визиты)
            LINK_KEY: {"confirm": False, "notify": True, "offer": False, "offer_auto": False,
                       "offer_daily": 12, "offer_chain": 1, "offer_ack": None}}


def _int_in(value, allowed, default: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value in allowed else default


def settings(raw) -> dict:
    """Переключатели клиники из `clinic.json › sms` — нормализованные: чего нет
    или что кривое, берётся из DEFAULTS. Форма одна на цикл, экран и сохранение:
    {day_before: {on, hour, variant}, same_day: {on, hours, variant}, phone_line}."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for ev in EVENTS:
        d = raw.get(ev) if isinstance(raw.get(ev), dict) else {}
        base = DEFAULTS[ev]
        variant = d.get("variant")
        entry = {"on": bool(d.get("on", base["on"])),
                 "variant": variant if variant in VARIANTS or variant == CUSTOM else base["variant"]}
        if ev == DAY_BEFORE:
            entry["hour"] = _int_in(d.get("hour"), HOURS_X, base["hour"])
        else:
            entry["hours"] = _int_in(d.get("hours"), LEAD_HOURS, base["hours"])
        out[ev] = entry
    out[PHONE_LINE_KEY] = bool(raw.get(PHONE_LINE_KEY, DEFAULTS[PHONE_LINE_KEY]))
    # ⚠️ Ключ, которого здесь нет, экран SMS сотрёт при первом сохранении
    # (форма сохраняется целиком): recall нормализуется, как события
    rc = raw.get(RECALL) if isinstance(raw.get(RECALL), dict) else {}
    variant = rc.get("variant")
    out[RECALL] = {"on": bool(rc.get("on", DEFAULTS[RECALL]["on"])),
                   "variant": variant if variant in RECALL_VARIANTS else DEFAULTS[RECALL]["variant"],
                   "auto": bool(rc.get("auto", DEFAULTS[RECALL]["auto"]))}
    lk = raw.get(LINK_KEY) if isinstance(raw.get(LINK_KEY), dict) else {}
    notify = lk.get("notify")
    base = DEFAULTS[LINK_KEY]
    out[LINK_KEY] = {"confirm": lk.get("confirm") is True,
                     "notify": notify if isinstance(notify, bool) else base["notify"],
                     "offer": lk.get("offer") is True,
                     "offer_auto": lk.get("offer_auto") is True,
                     "offer_daily": _int_in(lk.get("offer_daily"), OFFER_DAILY, base["offer_daily"]),
                     "offer_chain": _int_in(lk.get("offer_chain"), OFFER_CHAIN, base["offer_chain"]),
                     "offer_ack": _ack(lk.get("offer_ack"))}
    return out


def _ack(raw) -> dict | None:
    """Отметка «Am citit și accept»: {ed, by, at} — редакция окна, кто и когда (ISO UTC)."""
    if not isinstance(raw, dict):
        return None
    ed, by, at = raw.get("ed"), raw.get("by"), raw.get("at")
    if not (isinstance(ed, int) and not isinstance(ed, bool) and ed > 0
            and isinstance(by, str) and by.strip() and isinstance(at, str) and at):
        return None
    return {"ed": ed, "by": by.strip()[:80], "at": at[:40]}


def any_on(s: dict) -> bool:
    """Хоть одно СОБЫТИЕ очереди включено (кнопка Rechemări — не событие)."""
    return any(s[ev]["on"] for ev in EVENTS)


def recall_on(s: dict) -> bool:
    """Галочка «Buton SMS în Rechemări»."""
    return bool(s.get(RECALL, {}).get("on"))


def link_confirm(s: dict) -> bool:
    """Галочка «Pacientul răspunde prin link» — действует только вместе с правом `sms_link`."""
    return bool(s.get(LINK_KEY, {}).get("confirm"))


def link_notify(s: dict) -> bool:
    """Галочка «Anunță pe ecran răspunsurile pacienților» — вложена в галочку ссылки."""
    return link_confirm(s) and bool(s.get(LINK_KEY, {}).get("notify"))


def offer_on(s: dict) -> bool:
    """Галочка «SMS despre locuri eliberate» — действует только вместе с правом `sms_link`."""
    return bool(s.get(LINK_KEY, {}).get("offer"))


def offer_ack_ok(s: dict) -> bool:
    """Директор прочёл окно «Am citit și accept» нынешней редакции."""
    ack = s.get(LINK_KEY, {}).get("offer_ack")
    return isinstance(ack, dict) and ack.get("ed") == OFFER_ACK_EDITION


def offer_auto(s: dict) -> bool:
    """Нажатие пациента переносит само: SMS о месте включены, галочка стоит, окно прочитано."""
    return offer_on(s) and bool(s.get(LINK_KEY, {}).get("offer_auto")) and offer_ack_ok(s)


def recall_auto(s: dict) -> bool:
    """Галочка «Trimite SMS automat…» — действует только вместе с `recall_on`."""
    return recall_on(s) and bool(s.get(RECALL, {}).get("auto"))


# ---------- тексты ----------

PLACEHOLDERS = ("clinica", "ziua", "data", "ora", "telefon")
# без них текст не текст: клинику пациент узнаёт только по названию в теле
# (пока отправитель — общее «DentPilot»), а дата и час — сама суть напоминания
REQUIRED = ("clinica", "data", "ora")
LANGS = ("ro", "ru")

# `{clinica}` — подпись клиники: «Clinica X», а если название уже содержит
# слово (Clinica Test, Clinică Dr. Pop, Dental Clinic) — как есть, иначе
# «Clinica Clinica Test» (`clinic_label`).
TEXTS = {
    "ro": {
        # образец Олега (15–16.10) — умолчание
        STANDARD: ("Buna ziua! {clinica} va reaminteste ca {ziua}, {data}, "
                   "la ora {ora} aveti o programare la noi. O zi buna!"),
        SCURT: "{clinica}: programare {ziua}, {data}, la ora {ora}.",
        OFICIAL: ("Buna ziua. {clinica} va informeaza: aveti programare "
                  "{ziua}, {data}, ora {ora}."),
        CALD: ("Buna ziua! Va asteptam {ziua}, {data}, la ora {ora}, la {clinica}. "
               "Va dorim o zi frumoasa!"),
        # дата и час своей строкой — их видно на экране блокировки
        DETALIAT: ("Buna ziua! {clinica} va reaminteste de programarea dvs.:\n{ziua}, {data}, ora {ora}.\n"
                   "Va rugam sa veniti cu 10 minute mai devreme. Daca nu puteti veni, anuntati-ne din timp, "
                   "ca sa putem oferi ora altui pacient. Multumim!"),
    },
    "ru": {
        STANDARD: "{clinica}: ждём вас {ziua}, {data}, в {ora}.",
        SCURT: "{clinica}: запись {ziua}, {data}, в {ora}.",
        OFICIAL: "{clinica} напоминает: запись {ziua}, {data}, в {ora}.",
        CALD: "Ждём вас {ziua}, {data}, в {ora}. {clinica}",
        DETALIAT: "{clinica}: вы записаны {ziua}, {data}, в {ora}. Если не сможете прийти, сообщите заранее.",
    },
}
CLINIC_WORD = {"ro": "Clinica", "ru": "Клиника"}
# строка «телефон для отмены» — галочкой клиники, у готовых вариантов
PHONE_LINE = {"ro": "\nAnulare: {telefon}", "ru": "\nОтмена: {telefon}"}

# Текст со ссылкой ответа (Premium): всегда длинный, две части, тело —
# вариант E / R1 с просьбой нажать ссылку. Ссылка — ХВОСТ после подстановки, не
# подстановка: белый список PLACEHOLDERS не меняется, адрес шаблоном не разбирается.
# Строка ссылки стоит ВЫШЕ строки «Anulare»: «linkul de mai jos» в теле указывает на
# неё, а телефон остаётся пациенту без интернета.
LINK_TEXTS = {
    "ro": ("Buna ziua! {clinica} va reaminteste de programarea dvs.:\n{ziua}, {data}, ora {ora}.\n"
           "Va rugam sa veniti cu 10 minute mai devreme si sa confirmati la linkul de mai jos. Multumim!"),
    "ru": "{clinica}: вы записаны {ziua}, {data}, в {ora}.",
}
LINK_LINE = {"ro": "\nConfirmare/anulare: ", "ru": "\nОтветить: "}
LINK_PARTS = 2
# Самый длинный адрес, на котором прогон держит «две части»: `https://v.dentpilot.md/K7Q2MX`
# (29). Схема обязательна: без неё подсветка ссылки зависит от настроек телефона.
# Длиннее адрес из ответа сервера — ссылки нет.
LINK_MAX = 29
_LINK_RE = re.compile(r"^https://[a-z0-9][a-z0-9.-]{0,39}/[A-Z0-9]{4,12}$")


def link_ok(url) -> bool:
    """Адрес ссылки годен для SMS: короткий, только латиница, цифры, точка, дефис и код."""
    return isinstance(url, str) and len(url) <= LINK_MAX and bool(_LINK_RE.match(url))


# «Rechemări» (30.10, план § 2, Олег: вариант А — без услуги и месяцев):
# клинический текст, «controlul periodic» нейтрален к услуге (гигиена,
# имплант, ортодонтия); телефон клиники ОБЯЗАТЕЛЕН — без него у SMS нет
# действия, поэтому `{telefon}` стоит в самом тексте, а не строкой по галочке.
# ⛔ Подстановки — те же PLACEHOLDERS (держит test_structure, якорь
# RECALL_TEXTS); ни `{serviciu}`, ни `{luni}`: услуга — данные о здоровье,
# число месяцев стоило бы правки белого списка в пяти местах. Цен, скидок и
# акций нет и не будет — это грань заботы и маркетинга (test_sms.suite_plan).
RECALL_VARIANTS = (STANDARD, SCURT)
RECALL_TEXTS = {
    "ro": {
        STANDARD: ("Buna ziua! {clinica} va reaminteste ca a venit timpul pentru "
                   "controlul periodic. Pentru programare: {telefon}. O zi buna!"),
        SCURT: "{clinica}: e timpul pentru controlul periodic. Programari: {telefon}.",
    },
    "ru": {
        STANDARD: "{clinica}: пора на плановый осмотр. Тел. {telefon}",
        SCURT: "{clinica}: плановый осмотр. Тел. {telefon}",
    },
}

# SMS о свободном месте (Premium): одно тело на язык, без выбора варианта у клиники; ссылка —
# хвост своей строкой, как у подтверждения. Строки «Anulare» нет: отменять нечего. Румынский
# держит одну часть на пределах `NAME_MAX` (test_sms.suite_plan), русский — две.
OFFER_TEXTS = {
    "ro": "{clinica}: loc liber mai devreme - {ziua}, {data}, ora {ora}. Va mutam programarea? Raspundeti:",
    "ru": "{clinica}: место раньше — {ziua}, {data}, в {ora}. Перенести запись?",
}
OFFER_LINE = "\n"
OFFER_PARTS = 1
# SMS «programarea a fost mutata» тому, кого перенесли на место: всё, что есть в напоминании,
# и телефон клиники в теле — нажавшему по ошибке без него нечего сделать. Без телефона
# клиники — та же фраза со словом «клиника» вместо номера.
MOVED_TEXTS = {
    "ro": "{clinica}: am mutat programarea dvs. pe {ziua}, {data}, ora {ora}. Daca nu va convine, sunati: {telefon}",
    "ru": "{clinica}: запись перенесена — {ziua}, {data}, в {ora}. Не подходит — звоните {telefon}",
}
MOVED_NO_PHONE = {
    "ro": "{clinica}: am mutat programarea dvs. pe {ziua}, {data}, ora {ora}. Daca nu va convine, sunati la clinica.",
    "ru": "{clinica}: запись перенесена — {ziua}, {data}, в {ora}. Не подходит — звоните в клинику.",
}

TODAY = {"ro": "astazi", "ru": "сегодня"}
TOMORROW = {"ro": "maine", "ru": "завтра"}
# ⚠️ Свой формат дня, а не `eng.day_label`: тот даёт «Sâ» с диакритикой
WEEKDAY = {"ro": ("luni", "marti", "miercuri", "joi", "vineri", "sambata", "duminica"),
           "ru": ("в понедельник", "во вторник", "в среду", "в четверг", "в пятницу",
                  "в субботу", "в воскресенье")}

# Пределы, на которых прогон держит «один сегмент» (test_sms): румынский — на
# названии до 30 знаков, с самым длинным днём и строкой телефона; русский — на
# названии до 12 знаков без строки телефона. Длиннее — предпросмотр в Setări
# называет число сегментов словами, а не молча.
NAME_MAX = {"ro": 30, "ru": 12}
CUSTOM_MAX = 400                    # личный текст длиннее — не текст, а ошибка

_PH = re.compile(r"\{([A-Za-z_]+)\}")
# Знаки, которые люди пишут в названии и телефоне, а GSM-7 не знает
_FOLD = str.maketrans({"ă": "a", "â": "a", "î": "i", "ș": "s", "ş": "s", "ț": "t", "ţ": "t",
                       "Ă": "A", "Â": "A", "Î": "I", "Ș": "S", "Ş": "S", "Ț": "T", "Ţ": "T",
                       "„": '"', "”": '"', "“": '"', "«": '"', "»": '"', "’": "'", "‘": "'",
                       "—": "-", "–": "-", "‐": "-", " ": " ", "…": "..."})


def fold(s: str) -> str:
    """Латиница без диакритики и без типографских знаков — для румынского текста.
    Кириллица и прочее остаются как есть: их честно покажет счёт сегментов."""
    out = []
    for c in (s or "").translate(_FOLD):
        d = unicodedata.normalize("NFKD", c)
        out.append(d[0] if len(d) > 1 and d[0].isascii()
                   and all(unicodedata.combining(x) for x in d[1:]) else c)
    return " ".join("".join(out).split())


def clinic_label(name: str, lang: str) -> str:
    """«Clinica X» для текста; название, в котором слово уже есть («Clinica
    Test», «Clinică Dr. Pop», «Dental Clinic»), — как есть."""
    name = " ".join((name or "").split())
    if not name or "clinic" in fold(name).lower() or "клиник" in name.lower():
        return name
    return f"{CLINIC_WORD.get(lang, CLINIC_WORD['ro'])} {name}"


def placeholders(template: str) -> set[str]:
    return set(_PH.findall(template or ""))


def custom_ok(template) -> bool:
    """Годен ли личный текст клиники: строка, подстановки из белого списка,
    клиника, дата и час на месте. Иначе — готовый вариант (сервер текст
    проверяет до программы, это вторая страховка)."""
    if not isinstance(template, str) or not template.strip() or len(template) > CUSTOM_MAX:
        return False
    ph = placeholders(template)
    return ph <= set(PLACEHOLDERS) and set(REQUIRED) <= ph


def render(template: str, values: dict) -> str:
    """Подстановка ОДНИМ проходом: значение (название клиники) со скобками внутри
    второй раз не разбирается; незнакомое имя остаётся как есть."""
    return _PH.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def day_word(lang: str, visit_day: date, on_day: date) -> str:
    """«astazi» / «maine» / день недели — от дня ОТПРАВКИ: визит в понедельник
    при напоминании в пятницу — «luni», а не «maine»."""
    delta = (visit_day - on_day).days
    if delta == 0:
        return TODAY[lang]
    if delta == 1:
        return TOMORROW[lang]
    return WEEKDAY[lang][visit_day.weekday()]


def template_for(lang: str, variant: str, phone_line: bool, custom: dict | None = None) -> str:
    """Шаблон: личный текст клиники, если выбран и годен на этом языке, иначе
    готовый вариант (неизвестный — стандартный). Строка телефона — только у
    готовых: личный текст решает сам, есть ли в нём {telefon}."""
    lang = lang if lang in LANGS else "ro"
    own = (custom or {}).get(lang) if variant == CUSTOM else None
    if custom_ok(own):
        return own
    tpl = TEXTS[lang].get(variant) or TEXTS[lang][STANDARD]
    return tpl + PHONE_LINE[lang] if phone_line else tpl


def text(lang: str, variant: str, *, clinic: str, phone: str, phone_line: bool,
         starts: datetime, on_day: date, custom: dict | None = None, link: str = "") -> str:
    """Готовая SMS. `starts` — начало визита по часам клиники, `on_day` — день
    отправки. Без телефона клиники строки отмены нет. `link` — адрес ответа
    пациента: при нём текст всегда `LINK_TEXTS` (выбор варианта и личный текст
    не действуют), строка ссылки — перед строкой отмены. Негодный адрес
    (`link_ok`) — ошибка вызывающего: молча убрать ссылку значило бы выдать код,
    которого пациент не увидит."""
    lang = lang if lang in LANGS else "ro"
    with_phone = phone_line and bool((phone or "").strip())
    if link:
        if not link_ok(link):
            raise ValueError("link")
        tpl = LINK_TEXTS[lang]
    else:
        tpl = template_for(lang, variant, with_phone, custom)
    name, tel = clinic_label(clinic, lang), (phone or "").strip()
    if lang == "ro":
        name, tel = fold(name), fold(tel)
    values = {"clinica": name, "ziua": day_word(lang, starts.date(), on_day),
              "data": starts.strftime("%d.%m"), "ora": starts.strftime("%H:%M"), "telefon": tel}
    out = render(tpl, values)
    if link:
        out += LINK_LINE[lang] + link
        if with_phone:
            out += render(PHONE_LINE[lang], values)
    return out


def parts_of(s: dict, event: str, link: bool = False) -> int:
    """Сколько частей стоит напоминание события в худшем случае по-румынски — для
    прогноза расхода и подписи экрана; личный текст клиники считается как Standard."""
    if link and event == LINK_EVENT:
        return LINK_PARTS
    return VARIANT_PARTS.get(s[event]["variant"], 1)


def recall_text(lang: str, variant: str, *, clinic: str, phone: str) -> str:
    """SMS из «Rechemări»: подпись клиники и её телефон, без даты и часа (срока
    у рекламации в тексте нет намеренно — он подсказка стойке, не обещание
    пациенту). Румынский — без диакритики (`fold`)."""
    lang = lang if lang in LANGS else "ro"
    tpl = RECALL_TEXTS[lang].get(variant) or RECALL_TEXTS[lang][STANDARD]
    name, tel = clinic_label(clinic, lang), (phone or "").strip()
    if lang == "ro":
        name, tel = fold(name), fold(tel)
    return render(tpl, {"clinica": name, "telefon": tel})


def _values(lang: str, clinic: str, phone: str, starts: datetime, on_day: date) -> dict:
    name, tel = clinic_label(clinic, lang), (phone or "").strip()
    if lang == "ro":
        name, tel = fold(name), fold(tel)
    return {"clinica": name, "ziua": day_word(lang, starts.date(), on_day),
            "data": starts.strftime("%d.%m"), "ora": starts.strftime("%H:%M"), "telefon": tel}


def offer_text(lang: str, *, clinic: str, slot: datetime, on_day: date, link: str) -> str:
    """SMS о свободном месте: начало МЕСТА (часы клиники) и ссылка ответа хвостом. Негодный
    адрес — ошибка вызывающего, как у подтверждения."""
    lang = lang if lang in LANGS else "ro"
    if not link_ok(link):
        raise ValueError("link")
    return render(OFFER_TEXTS[lang], _values(lang, clinic, "", slot, on_day)) + OFFER_LINE + link


def moved_text(lang: str, *, clinic: str, phone: str, starts: datetime, on_day: date) -> str:
    """SMS «programarea a fost mutata»: новое начало записи, телефон клиники в теле."""
    lang = lang if lang in LANGS else "ro"
    tpl = MOVED_TEXTS[lang] if (phone or "").strip() else MOVED_NO_PHONE[lang]
    return render(tpl, _values(lang, clinic, phone, starts, on_day))


def offer_idem(offer_id: int, appt_id: int) -> str:
    """Ключ повтора SMS о месте: одна SMS записи на место (`offer:<место>:<запись>`)."""
    return f"offer:{int(offer_id)}:{int(appt_id)}"


def moved_idem(invite_id: int) -> str:
    """Ключ повтора SMS «mutata»: одна на приглашение, выигравшее место."""
    return f"{MOVED_PREFIX}{int(invite_id)}"


def recall_idem(patient_id: int, service_id: str, cycle_appt_id: int) -> str:
    """Ключ повтора рекламации: `recall:{pid}:{service_id}:{cycle}` — одна SMS
    на цикл услуги (цикл = последний done-визит пары): второе нажатие, вторая
    вкладка или второй ПК получают первый ответ сервера; новый done — новый
    ключ. Укладывается в `IDEM_RE` сервера (id услуг — `[a-z0-9_]{1,20}`)."""
    return f"recall:{int(patient_id)}:{service_id}:{int(cycle_appt_id)}"


def idem(appt_id: int, kind: str, starts_utc: str) -> str:
    """Ключ повтора: `appt:{id}:{kind}:{starts_at}`. Перенос — другое начало и
    другой ключ: новое напоминание без дубля прежнего; вторая копия программы
    той же клиники (старый ПК) даёт тот же ключ — сервер второй SMS не пошлёт."""
    return f"appt:{int(appt_id)}:{kind}:{starts_utc}"


# ---------- час отправки ----------

QUIET_START, QUIET_END = 21, 8      # шлём только 08:00–21:00 по часам клиники
SAME_DAY_FLOOR = timedelta(hours=1)  # «за N часов» в тихие часы → в 08:00, если до визита ≥ 1 ч
SAME_DAY_LATE = timedelta(minutes=30)  # позже, чем за полчаса до начала, — уже не напоминание
# Ответ ссылкой: сервер ссылок не дал код до последнего часа окна «накануне» (окно кончается
# в QUIET_START) — напоминание уходит «Detaliat» без ссылки: напоминание важнее ссылки
LINK_LAST_HOUR = timedelta(hours=1)
SEND_DAY_BACK = 14                  # дальше рабочий день не ищем: клиника в отпуске


def awake(now: datetime) -> bool:
    """Не тихие часы: 08:00 ≤ час < 21:00 (часы клиники)."""
    return QUIET_END <= now.hour < QUIET_START


def send_day(visit_day: date, is_open) -> date:
    """Последний рабочий день клиники перед визитом (`is_open(день)` — часы из
    clinic.json): визит в понедельник — пятница, а не воскресенье, когда
    клиника закрыта и программа выключена."""
    d = visit_day - timedelta(days=1)
    for _ in range(SEND_DAY_BACK):
        if is_open(d):
            return d
        d -= timedelta(days=1)
    return visit_day - timedelta(days=1)


def window(event: str, starts: datetime, created: datetime, *, hour: int = 10,
           hours: int = 2, is_open=lambda d: True) -> tuple[datetime, datetime] | None:
    """Окно отправки [с, до) или None — «не слать». Все моменты — по часам
    клиники (aware). Тихие часы внутри окна ждёт цикл (`awake`).

    Накануне: в последний рабочий день перед визитом, с часа X. Запись сделана
    позже — сразу при записи, если до 21:00 того же дня; позже 21:00 — следующим
    утром 08:00–21:00, если это ещё не день визита (визит в понедельник, записанный
    в пятницу вечером, получает «luni» в субботу); записан в день визита — накануне
    не бывает. Окно кончается в 21:00, а слово дня — от дня отправки: утром дня
    перед визитом это «maine», и только визит «завтра» после 21:00 остаётся без SMS.

    В день визита: за N часов. Попадает до 08:00 — в 08:00, если до визита ещё
    ≥ 1 ч, иначе не слать; запись меньше чем за N часов до визита — не слать;
    позже, чем за полчаса до начала, — тоже нет."""
    tz = starts.tzinfo
    visit_day = starts.date()
    if event == DAY_BEFORE:
        start = datetime.combine(send_day(visit_day, is_open), time(hour), tzinfo=tz)
        if created > start:
            start = created
        end = datetime.combine(start.date(), time(QUIET_START), tzinfo=tz)
        if start >= end:
            start = datetime.combine(start.date() + timedelta(days=1), time(QUIET_END), tzinfo=tz)
            end = datetime.combine(start.date(), time(QUIET_START), tzinfo=tz)
        if start.date() >= visit_day:
            return None
        return start, end
    if event == SAME_DAY:
        due = starts - timedelta(hours=hours)
        if created > due:
            return None
        first = datetime.combine(visit_day, time(QUIET_END), tzinfo=tz)
        if due < first:
            if starts - first < SAME_DAY_FLOOR:
                return None
            due = first
        end = min(starts - SAME_DAY_LATE, datetime.combine(visit_day, time(QUIET_START), tzinfo=tz))
        return (due, end) if due < end else None
    return None
