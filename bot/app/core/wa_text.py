"""Текст напоминания о визите, который стойка копирует и вставляет в WhatsApp.

Свой словарь, а не `sms_plan`: у WhatsApp нет цены за знак — румынский идёт с
диакритикой, месяц словом, и есть подстановка «адрес», которой в SMS нет.

Сообщение читают с экрана блокировки и пересылают: в нём только клиника, день,
час, адрес и телефон клиники и адрес страницы визита. Врача, услуги и имени пациента нет — это данные
о здоровье; список `PLACEHOLDERS` включающий, его и тексты держит
`test_structure`.

День всегда днём недели и датой, без «mâine»: сообщение читают и на
следующий день.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .sms_plan import clinic_label, render

PLACEHOLDERS = ("clinica", "ziua", "data", "ora", "ora_noua", "adresa", "telefon", "link")
LANGS = ("ro", "ru")

TEXTS = {
    "ro": "Bună ziua! Vă așteptăm la {clinica} {ziua}, {data}, la ora {ora}.",
    "ru": "Здравствуйте! {clinica} ждёт вас {ziua}, {data}, в {ora}.",
}
# врач опаздывает: новый час «около», а не число минут — точной цифры клиника не знает
LATE_TEXTS = {
    "ro": "Bună ziua! Programarea dvs. de azi la {clinica}, ora {ora}, va începe cu o mică întârziere — "
          "în jurul orei {ora_noua}. Ne cerem scuze!",
    "ru": "Здравствуйте! Ваш приём сегодня в {clinica} в {ora} начнётся немного позже — около {ora_noua}. "
          "Приносим извинения!",
}
# адрес и телефон — своими строками: WhatsApp делает их нажимаемыми
ADDRESS_LINE = {"ro": "\nAdresa: {adresa}", "ru": "\nАдрес: {adresa}"}
PHONE_LINE = {"ro": "\nTelefon: {telefon}", "ru": "\nТелефон: {telefon}"}
VISIT_LINE = {"ro": "\nVizita dvs.: {link}", "ru": "\nВаш визит: {link}"}

WEEKDAY = {
    "ro": ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică"),
    "ru": ("в понедельник", "во вторник", "в среду", "в четверг", "в пятницу",
           "в субботу", "в воскресенье"),
}
MONTH = {
    "ro": ("ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie",
           "august", "septembrie", "octombrie", "noiembrie", "decembrie"),
    "ru": ("января", "февраля", "марта", "апреля", "мая", "июня", "июля",
           "августа", "сентября", "октября", "ноября", "декабря"),
}


def lang_of(value) -> str:
    """Язык сообщения: язык фиши; у визита без фиши и у незнакомого значения — румынский."""
    return value if value in LANGS else "ro"


def day_long(lang: str, start: datetime) -> str:
    """«joi, 10 decembrie» — день недели и дата с месяцем словом."""
    return f"{WEEKDAY[lang][start.weekday()]}, {start.day} {MONTH[lang][start.month - 1]}"


def address_of(address, lang: str) -> str:
    """Адрес клиники на языке сообщения; пустой заменяется адресом на другом
    языке. Поэтому «адреса нет» не зависит от языка пациента: окно визита
    узнаёт об этом из карточки, где языка фиши нет (`has_address`)."""
    a = address if isinstance(address, dict) else {}
    return " ".join(str(a.get(lang) or a.get("ro") or a.get("ru") or "").split())


def has_address(address) -> bool:
    """Заполнен ли у клиники адрес хоть на одном языке."""
    return bool(address_of(address, "ro"))


def message(lang, clinic: str, address, phone: str, start: datetime, link: str = "") -> dict:
    """Готовое сообщение о визите на `start` (время в поясе клиники).

    `no_address` — у клиники не заполнен адрес ни на одном языке: строки
    «Adresa» в тексте нет, и экран говорит об этом до нажатия. Пустой телефон
    клиники просто убирает строку «Telefon», пустой `link` — строку «Vizita dvs.»."""
    lang = lang_of(lang)
    addr, tel = address_of(address, lang), " ".join((phone or "").split())
    template = (TEXTS[lang] + (ADDRESS_LINE[lang] if addr else "") + (PHONE_LINE[lang] if tel else "")
                + (VISIT_LINE[lang] if link else ""))
    text = render(template, {
        "clinica": clinic_label(clinic, lang),
        "ziua": WEEKDAY[lang][start.weekday()],
        "data": f"{start.day} {MONTH[lang][start.month - 1]}",
        "ora": start.strftime("%H:%M"),
        "adresa": addr,
        "telefon": tel,
        "link": link,
    })
    return {"text": text, "lang": lang, "no_address": not addr}


def late_message(lang, clinic: str, phone: str, start: datetime, late: int) -> dict:
    """Сообщение «визит в `start` начнётся около `start` + `late` минут»; адреса нет — человек уже в пути."""
    lang = lang_of(lang)
    tel = " ".join((phone or "").split())
    text = render(LATE_TEXTS[lang] + (PHONE_LINE[lang] if tel else ""), {
        "clinica": clinic_label(clinic, lang),
        "ora": start.strftime("%H:%M"),
        "ora_noua": (start + timedelta(minutes=late)).strftime("%H:%M"),
        "telefon": tel,
    })
    return {"text": text, "lang": lang}

