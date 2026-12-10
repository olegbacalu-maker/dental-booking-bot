"""Ротация `data\\dentpilot.log` без потерь на файле, который держит второй запуск (`docs/dentpilot-2/sidecar.md`)."""
# штатный RotatingFileHandler на занятом файле теряет запись, отсюда свой сдвиг через временное имя;
# предзагрузочный слой: desktop.py зовёт его до сборки приложения
from __future__ import annotations

import logging.handlers
import os
import pathlib
import time

LIMIT = 2 * 1024 * 1024        # 2 МБ: месяц работы клиники — сотни КБ
KEEP = 2                       # dentpilot.log.1, dentpilot.log.2
RETRY_S = 60.0


def roll(path, keep: int = KEEP) -> bool:
    """Сдвинуть `path` → `.1` → `.2` …; False — файл держит другой процесс
    (или его нет), и ничего не тронуто."""
    path = pathlib.Path(path)
    hold = path.with_name(path.name + ".rolling")
    try:
        os.replace(path, hold)
    except OSError:
        return False
    for i in range(keep - 1, 0, -1):
        older = path.with_name(f"{path.name}.{i}")
        if older.exists():
            try:
                os.replace(older, path.with_name(f"{path.name}.{i + 1}"))
            except OSError:
                pass
    try:
        os.replace(hold, path.with_name(f"{path.name}.1"))
    except OSError:
        pass
    return True


def roll_if_big(path, limit: int = LIMIT) -> bool:
    """Для файлов, которые открываются один раз на запуск (`dentpilot.err.log`)."""
    try:
        if pathlib.Path(path).stat().st_size < limit:
            return False
    except OSError:
        return False
    return roll(path)


class Handler(logging.handlers.RotatingFileHandler):
    """`RotatingFileHandler`, который не теряет записей на занятом файле."""

    retry_s = RETRY_S

    def __init__(self, filename, limit: int = LIMIT, keep: int = KEEP) -> None:
        # utf-8 явно: в ANSI машины (cp1250 у клиники) русские строки лога выбрасываются целиком
        super().__init__(filename, maxBytes=limit, backupCount=keep, encoding="utf-8")
        self._next_try = 0.0

    def shouldRollover(self, record) -> bool:
        if time.monotonic() < self._next_try:
            return False
        return bool(super().shouldRollover(record))

    def doRollover(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None
        if not roll(self.baseFilename, self.backupCount):
            self._next_try = time.monotonic() + self.retry_s
        self.stream = self._open()


def handler(path) -> Handler:
    return Handler(str(path))
