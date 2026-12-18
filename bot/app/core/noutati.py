"""«Ce e nou»: файл описаний версий `noutati.json` — чтение, текст выпуска на GitHub и его разбор."""
from __future__ import annotations

import json
import logging
import pathlib
import re
import unicodedata

from .. import paths

log = logging.getLogger("noutati")

FILE = "noutati.json"
MAIN_MAX = 90
TITLE_MAX = 40
TEXT_MAX = 120
ITEMS_MAX = 8
# описание выпуска читает и старая версия: у новой потолки могли подрасти, поэтому здесь запас
NOTE_MAIN_MAX = 140
NOTE_LINE_MAX = 200
BODY_MAX = 16 * 1024

_VER = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)")
_BULLET = "- "
_SEP = " — "
# блоки правила test_structure «интерфейс не просит знаки у Windows»: эти знаки рисует система, не Inter
_GLYPH_BLOCKS = ((0x2190, 0x23FF), (0x25A0, 0x27BF), (0x2B00, 0x2BFF), (0x1F000, 0x1FAFF))

_loaded: dict = {}


def ver(text) -> tuple[int, int, int] | None:
    """`X.Y.Z` → (X, Y, Z); всё остальное — None."""
    m = _VER.fullmatch(text) if isinstance(text, str) else None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def plain(text) -> bool:
    """Одна непустая строка простого текста: без разметки, управляющих знаков и знаков Windows."""
    if not isinstance(text, str) or not text.strip():
        return False
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in "<>" or cat[0] == "C" or cat in ("Zl", "Zp"):
            return False
        if any(lo <= ord(ch) <= hi for lo, hi in _GLYPH_BLOCKS):
            return False
    return True


def sentence(text: str) -> str:
    return text if text.endswith((".", "!", "?", "…")) else f"{text}."


def _item(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    out = {k: raw.get(k) for k in ("icon", "title", "text", "where")}
    perm = raw.get("perm")
    if not all(isinstance(v, str) and v for v in out.values()) or not (perm is None or isinstance(perm, str)):
        return None
    return {**out, "perm": perm or None}


def read(path: pathlib.Path | None = None) -> list[dict]:
    """Записи файла, новее выше; негодный пункт или запись пропускаются. Битый JSON — исключение."""
    return parse((path or paths.resource(FILE)).read_text(encoding="utf-8"))


def parse(text: str) -> list[dict]:
    """Записи из текста файла описаний (`read`); release.py разбирает так же файл у тега выпуска."""
    raw = json.loads(text)
    out = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or ver(e.get("version")) is None or not isinstance(e.get("main"), str):
            continue
        items = e.get("items")
        items = [it for it in map(_item, items if isinstance(items, list) else []) if it is not None]
        out.append({"version": e["version"], "date": str(e.get("date") or ""), "main": e["main"],
                    "items": items[:ITEMS_MAX]})
    return sorted(out, key=lambda e: ver(e["version"]), reverse=True)


def entries() -> list[dict]:
    """Записи вшитого файла, прочитанные один раз; не читается — пусто: окно молчит, программа работает."""
    if "all" not in _loaded:
        try:
            _loaded["all"] = read()
        except (OSError, ValueError) as e:
            log.warning("noutati: %s не читается: %r", FILE, e)
            _loaded["all"] = []
    return _loaded["all"]


def entry(version: str, found: list[dict] | None = None) -> dict | None:
    return next((e for e in (entries() if found is None else found) if e["version"] == version), None)


def body(e: dict) -> str:
    """Описание выпуска на GitHub: первый абзац — главное, дальше пункты «- Titlu — text»."""
    lines = [sentence(e["main"]), ""] + [f"{_BULLET}{it['title']}{_SEP}{it['text']}" for it in e["items"]]
    return "\n".join(lines) + "\n"


def parse_body(text) -> dict | None:
    """Главное и пункты из описания выпуска — только простой текст в пределах потолков; иначе None."""
    if not isinstance(text, str) or not text.strip() or len(text) > BODY_MAX:
        return None
    paras = re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n").strip())
    head = " ".join(ln.strip() for ln in paras[0].split("\n") if ln.strip())
    main = head[:-1].rstrip() if head.endswith(".") else head
    if head.startswith(_BULLET) or not plain(main) or len(main) > NOTE_MAIN_MAX:
        return None
    items = []
    for line in (ln.strip() for p in paras[1:] for ln in p.split("\n")):
        title, sep, txt = line[len(_BULLET):].partition(_SEP)
        title, txt = title.strip(), txt.strip()
        if (line.startswith(_BULLET) and sep and plain(title) and plain(txt)
                and len(title) <= NOTE_LINE_MAX and len(txt) <= NOTE_LINE_MAX):
            items.append({"title": title, "text": txt})
    return {"main": main, "items": items[:ITEMS_MAX]}
