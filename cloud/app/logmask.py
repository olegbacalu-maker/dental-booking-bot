"""Секрет sms.md, код ссылки, номера заявки и подключения телефона, код клиники — мимо журнала доступа uvicorn: меткой до любого обработчика."""
# секрет и коды стоят в ПУТИ, а uvicorn печатает его рядом с IP: код связал бы пациента с визитом или клиникой.
# Фильтр ставится при импорте app.main: uvicorn настраивает логи раньше, и фильтр переживает это
from __future__ import annotations

import logging
import re

ACCESS = "uvicorn.access"
LABEL = "<секрет>"
CODE_LABEL = "<cod>"
# всё до следующего «/», «?», пробела или кавычки — путь в строке журнала стоит в кавычках
_DLR = re.compile(r"(/v1/smsmd/dlr/)[^/?\s\"]+")
_LINK = re.compile(r"(/r/|/c/|/app/cerere/|/app/api/cerere/|/app/vizita/|/app/api/link/|/v1/app/link/)[^/?\s\"]+")
# номер телефона сотрудника едет параметром; у адресов с секретом в пути он уже закрыт выше
_ARGS = re.compile(r"(/app/api/(?!link/|cerere/)[^?\s\"]+\?)[^\s\"]+")


def mask(text: str) -> str:
    text = _ARGS.sub(r"\g<1>" + CODE_LABEL, text)
    return _LINK.sub(r"\g<1>" + CODE_LABEL, _DLR.sub(r"\g<1>" + LABEL, text))


class AccessMask(logging.Filter):
    """Правит запись, а не отбрасывает: строка доступа нужна, секрет в ней — нет.
    uvicorn кладёт путь в `record.args` (формат `%s - "%s %s HTTP/%s" %d`), поэтому
    маскируются и аргументы, и само сообщение."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(mask(a) if isinstance(a, str) else a for a in record.args)
        return True


def install() -> None:
    lg = logging.getLogger(ACCESS)
    if not any(isinstance(f, AccessMask) for f in lg.filters):
        lg.addFilter(AccessMask())
