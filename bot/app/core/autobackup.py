"""Копия dental.db в data/backups с хранением по дням — здесь, а не в лаунчере: desktop.py тестами неимпортируем."""
from __future__ import annotations

import os
import pathlib
import re
from datetime import datetime

from . import dbkey

KEEP_DAYS = 14          # по одной копии (новейшей) за столько дней с копиями
KEEP_RECENT = 3         # и столько новейших, какого бы дня они ни были
# Имя копии: dental_<ГГГГММДД>_<ЧЧММСС>_<PID>.db. Чужое имя по маске
# `dental_*.db` ротация не трогает: не её — не ей и удалять.
_NAME = re.compile(r"dental_(\d{8})_\d{6}_\d+\.db")


def doomed(names: list[str]) -> list[str]:
    """Какие копии снять: всё, кроме новейшей копии каждого из KEEP_DAYS
    последних дней и KEEP_RECENT новейших. Имена сортируются как время."""
    ours = sorted(n for n in names if _NAME.fullmatch(n))
    keep = set(ours[-KEEP_RECENT:])
    newest: dict[str, str] = {}
    for n in ours:                       # по возрастанию: последний — новейший дня
        newest[_NAME.fullmatch(n).group(1)] = n
    keep.update(newest[d] for d in sorted(newest)[-KEEP_DAYS:])
    return [n for n in ours if n not in keep]


def make_backup(data_dir: pathlib.Path) -> pathlib.Path | None:
    """Одна копия dental.db в data/backups + ротация по дням (`doomed`).

    Возвращает путь копии; None — базы ещё нет (первый запуск). Любой сбой —
    исключением наверх: решать, блокирует ли он старт, дело вызывающего.
    """
    src = data_dir / "dental.db"
    if not src.exists():
        return None
    import sqlite3
    bdir = data_dir / "backups"
    bdir.mkdir(exist_ok=True)
    # PID в имени: лаунчер и цикл не пишут в один файл; `datetime.now()`, не `time.strftime`:
    # день копии решает ротация, а двигают его поддельные часы прогона (`harness.Clock`)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst_path = bdir / f"dental_{stamp}_{os.getpid()}.db"
    # во временное имя: огрызок упавшей копии неотличим от настоящей, и ротация вытеснила бы им исправные
    tmp_path = dst_path.with_name(dst_path.name + ".tmp")
    key = dbkey.load(data_dir) if dbkey.enabled(data_dir) else None
    if dbkey.enabled(data_dir) and key is None:
        # ключ не читается — копия штатным sqlite3 сделала бы мусорный
        # файл, который выглядит как бэкап. Лучше громко ничего не сделать.
        raise RuntimeError("cheia bazei nu poate fi citită")
    try:
        if key is not None:
            import sqlcipher3.dbapi2 as sqlcipher
            pragma = dbkey.pragma_value(key)
            src_c = sqlcipher.connect(str(src))
            try:
                src_c.execute(f"PRAGMA key = {pragma}")
                src_c.execute(f"ATTACH DATABASE ? AS bk KEY {pragma}",
                              (str(tmp_path),))
                src_c.execute("SELECT sqlcipher_export('bk')")
                src_c.execute("DETACH DATABASE bk")
            finally:
                src_c.close()
        else:
            src_c = sqlite3.connect(str(src))
            dst_c = sqlite3.connect(str(tmp_path))
            try:
                with dst_c:
                    src_c.backup(dst_c)
            finally:
                src_c.close()
                dst_c.close()
        os.replace(tmp_path, dst_path)
    except BaseException:
        # соединения уже закрыты (finally выше) — огрызок можно снять
        tmp_path.unlink(missing_ok=True)
        raise
    for name in doomed([f.name for f in bdir.glob("dental_*.db")]):
        (bdir / name).unlink(missing_ok=True)
    return dst_path
