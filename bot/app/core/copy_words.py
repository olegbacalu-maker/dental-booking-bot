"""Что лежит в копии на сервере — одними словами для листа пациента, справки и «Stare sistem»."""
from __future__ import annotations

from . import cereri

# (раздела заявок нет, раздел есть); платежи едут всегда
_HOLDS = {
    "ro": ("programărilor, a fișelor și a plăților", "programărilor, a fișelor, a plăților și a cererilor de programare"),
    "ru": ("записей, карт и платежей", "записей, карт, платежей и заявок на приём"),
}


def holds(lang: str) -> str:
    """Перечень в родительном падеже: «o copie criptată a …», «зашифрованная копия …»."""
    return _HOLDS[lang][cereri.shown()]
