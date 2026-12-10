"""Переезд картотеки, шаги 1–3 (Detect, Fingerprint, Decide): ни одного записанного байта (`migration-contract.md`)."""
# предзагрузочный слой (из проекта — только модули слоя); источник не открывается никаким драйвером:
# закрытие сделало бы checkpoint и потратило снимаемый отпечаток
from __future__ import annotations

import hashlib
import os
import pathlib

from . import legacy, migstate, paths

# Заголовок незашифрованной базы. SQLCipher шифрует ПЕРВУЮ страницу целиком,
# поэтому отличить одно от другого можно не открывая файл.
SQLITE_MAGIC = b"SQLite format 3\x00"

# Раскладка ЛЮБОГО корня — здесь, и только здесь. Внутри работающей программы
# то же место считает `paths.db_dir()` от `$DATABASE_URL`; для ЧУЖОГО корня
# такого ответа нет и быть не может — его никто не запускал. Значит знание
# «в корне есть data\» обязано жить в одном месте, иначе второй вычислитель
# однажды заглянет мимо и доложит «картотеки нет» про живую картотеку.
DATA_REL = "data"
DB_REL = os.path.join(DATA_REL, "dental.db")

# приказы шифрования — причина отказа: переезд поверх незавершённого приказа разошёлся бы
# с листом восстановления, уже отданным клинике
ORDERS = (os.path.join("data", "db-key.pending"),
          os.path.join("data", "db-decrypt.request"))


def _stat(p: pathlib.Path) -> tuple[int, float] | None:
    try:
        st = p.stat()
    except OSError:
        return None
    return st.st_size, st.st_mtime


def _sha256(p: pathlib.Path) -> str | None:
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def fingerprint(root: pathlib.Path, digest: bool = False) -> dict:
    """Что известно о корне БЕЗ его открытия.

    `digest=False` по умолчанию, и это не экономия ради экономии: решение
    шага 3 хеша не требует, а считается он по всей базе. Снимать его на каждом
    запуске значило бы платить чтением всей картотеки за вопрос, на который
    отвечают размер и дата. Хеш нужен шагу 5 (Verify) — там и просить.

    Возвращает словарь, пригодный и для решения, и для показа человеку:
    `has_db`, `db_size`, `db_mtime`, `encrypted`, `wal`, `markers`, `orders`.
    """
    root = pathlib.Path(root)
    db = root / DB_REL
    st = _stat(db)
    wal = _stat(root / (DB_REL + "-wal"))
    head = b""
    if st is not None:
        try:
            with open(db, "rb") as f:
                head = f.read(len(SQLITE_MAGIC))
        except OSError:
            head = b""
    out = {
        "root": root,
        "has_db": st is not None,
        "db_size": st[0] if st else 0,
        "db_mtime": st[1] if st else None,
        # None, а не False, когда базы нет: «не зашифрована» и «её нет» — разные ответы
        "encrypted": None if st is None else not head.startswith(SQLITE_MAGIC),
        "wal": wal[0] if wal else 0,
        "markers": legacy.confirm(root),
        "orders": [o for o in ORDERS if (root / o).exists()],
        "sha256": None,
    }
    if digest and st is not None:
        out["sha256"] = _sha256(db)
    return out


def carries_records(fp: dict) -> bool:
    """Есть ли в корне картотека — по любому маркеру данных: неделя работы не в том корне — тоже картотека."""
    return legacy.carries_data(fp["markers"])


def decide(det: dict, anchor: pathlib.Path, source_fp: dict | None = None,
           anchor_fp: dict | None = None) -> dict:
    """Шаг 3: один из четырёх исходов, без догадок; `blockers` останавливают и `unique` (`migration-contract.md`)."""
    anchor = pathlib.Path(anchor)
    a_fp = anchor_fp if anchor_fp is not None else fingerprint(anchor)
    blockers = [str(anchor / o) for o in a_fp["orders"]]

    if not det.get("found"):
        # `unconfirmed` — источник назвал и не подтвердилось; остальное — «мы не знаем», точная
        # причина едет в `reason`
        outcome = "unconfirmed" if det.get("reason") == "unconfirmed" else "no-origin"
        return {"outcome": outcome, "action": "stop", "source": None,
                "anchor": a_fp, "blockers": blockers, "reason": det.get("reason"),
                "why": "источник ничего не подтвердил"}

    s_fp = source_fp if source_fp is not None else fingerprint(det["path"])
    blockers += [str(det["path"] / o) for o in s_fp["orders"]]

    if carries_records(a_fp):
        return {"outcome": "split", "action": "stop", "source": s_fp,
                "anchor": a_fp, "blockers": blockers, "reason": det.get("reason"),
                "why": "картотека в обоих корнях — выбирает человек"}

    return {"outcome": "unique",
            "action": "stop" if blockers else "migrate",
            "source": s_fp, "anchor": a_fp, "blockers": blockers,
            "reason": det.get("reason"),
            "why": "незавершённый приказ шифрования" if blockers
                   else "один корень, назначение пусто"}


def root_for(anchor: pathlib.Path,
             self_root: pathlib.Path | None = None,
             shortcuts: list[pathlib.Path] | None = None) -> tuple[pathlib.Path, dict]:
    """(корень этого запуска, вердикт): `unique` — старый корень, остальное — назначение (`migration-contract.md`)."""
    verdict = survey(anchor=anchor, self_root=self_root, shortcuts=shortcuts)
    if verdict["outcome"] == "unique":
        return verdict["source"]["root"], verdict
    return pathlib.Path(anchor), verdict


def survey(named: str | pathlib.Path | None = None,
           anchor: pathlib.Path | None = None,
           self_root: pathlib.Path | None = None,
           shortcuts: list[pathlib.Path] | None = None) -> dict:
    """Шаги 1–3 одним вызовом; без корня назначения — `no-anchor`; `shortcuts` — шов тестов от настоящих ярлыков машины."""
    root = pathlib.Path(anchor) if anchor is not None else None
    if root is None:
        roots = legacy.anchor_roots()
        if not roots:
            return {"outcome": "no-anchor", "action": "stop", "source": None,
                    "anchor": None, "blockers": [], "reason": None,
                    "why": "папка назначения не названа — переезжать некуда"}
        root = roots[0]
    det = legacy.detect(shortcuts, named=named, exclude=[root],
                        self_root=self_root)
    return decide(det, root)


# вердикт лаунчера едет в приложение этой переменной; ставит и снимает её лаунчер до слияния
# dental.env (почему — правило карты `migration-p2.md`)
SPLIT_ENV = "DENTART_SPLIT_SOURCE"


def split_source() -> pathlib.Path | None:
    """Источник, названный лаунчером при раздвоении, перепроверенный тем же признаком, что у решения; `None` — нет."""
    raw = os.environ.get(SPLIT_ENV, "").strip().strip("\"'")
    if not raw:
        return None
    root = pathlib.Path(raw)
    return root if carries_records(fingerprint(root)) else None


def split_pending(anchor: pathlib.Path | None = None) -> pathlib.Path | None:
    """Ждёт ли машина ответа о раздвоении: найдено и не отвечено, иначе экран возвращался бы каждый запуск."""
    # дешёвое вперёд: зовётся с каждой страницы, и здоровая машина платит одним чтением окружения
    if not os.environ.get(SPLIT_ENV, "").strip():
        return None
    # без корня назначения ответ записывать некуда — вопроса нет (облако, прогон, dev up)
    if (paths.data_root() if anchor is None else pathlib.Path(anchor)) is None:
        return None
    if migstate.settled(anchor):
        return None
    return split_source()
