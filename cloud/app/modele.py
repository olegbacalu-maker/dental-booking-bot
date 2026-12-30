"""Образцы документов закона 195 в кабинете («Modele pentru clinică»): страница браузера, жёлтые поля, Ctrl+P."""
# основания «Informarea pacienților» обязаны совпадать с листом пациента программы (patients/acord.py):
# иначе у клиники два документа, по-разному объясняющие, на каком основании она лечит
from __future__ import annotations

import html
import pathlib
import re
import sqlite3

from . import sms

ASSETS = pathlib.Path(__file__).resolve().parent / "assets" / "modele"
# ключ не равен имени вкладки кабинета (`views.CONT_TABS`) и не собирается в путь: файл берётся
# только из этого словаря
MODELE = {
    "informare": {"file": "informare-pacienti.html", "title": "Informarea pacienților",
                  "what": "se afișează la recepție; aceleași temeiuri ca formularul personal «Informare și acord» "
                          "din program",
                  "version": "27.12.2026"},
    "registru": {"file": "registru-prelucrare.html", "title": "Registrul activităților de prelucrare",
                 "what": "documentul pe care îl cere CNPDCP la un control; se actualizează când se schimbă ceva",
                 "version": "27.12.2026"},
    "bitlocker": {"file": "bitlocker.html", "title": "Criptarea calculatorului (BitLocker)",
                  "what": "instrucțiune de 10 minute și actul de confirmare, de semnat",
                  "version": "31.10.2026"},
    "verificare": {"file": "lista-verificare.html", "title": "Lista de verificare — Legea 195",
                   "what": "ce trebuie să aibă clinica: hârtiile, criptarea, copiile de rezervă; de bifat pe hârtie",
                   "version": "27.12.2026"},
    "impact": {"file": "evaluare-impact.html", "title": "Evaluarea impactului — copia pe server",
               "what": "se completează înainte de a porni „Copia pe serverul DentPilot”; sau actul intern cu motivele "
                       "pentru care clinica nu o face",
               "version": "27.12.2026"},
}
FIELDS = ("name", "idno", "address", "phone")      # колонки clinics, которые лист знает по `data-k`
_FILL = re.compile(r'(<span class="fill" data-k="(' + "|".join(FIELDS) + r')">)«[^<]*»(</span>)')
_TOGGLE = '<input type="checkbox" id="sms-toggle">'


def source(key: str) -> str | None:
    """Текст образца как он лежит в репозитории; None — нет такого ключа или файла."""
    m = MODELE.get(key)
    if m is None:
        return None
    try:
        return (ASSETS / m["file"]).read_text(encoding="utf-8")
    except OSError:
        return None


def sms_on(acc: sqlite3.Row | None) -> bool:
    """Работает ли у клиники SMS-пакет: счёт есть, пакет предложен (`sms.offered`) и не выключен админкой."""
    # без строки sms_accounts — нет: offered(None) при показе всем отвечает «да» любой клинике
    return acc is not None and sms.offered(acc) and bool(acc["enabled"])


def render(key: str, clinic, with_sms: bool = False) -> str | None:
    """Образец с реквизитами клиники: поле `data-k` → значение через html.escape (пустое — остаётся
    «…»); у клиники с SMS-пакетом галочка отмечена. None — нет такого образца."""
    page = source(key)
    if page is None:
        return None

    def fill(m: re.Match) -> str:
        value = (clinic[m.group(2)] or "").strip()
        return m.group(1) + html.escape(value, quote=True) + m.group(3) if value else m.group(0)

    page = _FILL.sub(fill, page)
    if with_sms:
        page = page.replace(_TOGGLE, '<input type="checkbox" id="sms-toggle" checked>', 1)
    return page
