"""Группы врачей клиники (`clinic.json › doctor_groups`): правит экран «Medici», читает выбор врачей «Programări»."""
from __future__ import annotations

import re

from .. import engine as eng

NAME_MAX = 24
GROUPS_MAX = 12
DOCS_MIN = 2
SEQ = "doctor_group"
_ID_RE = re.compile(r"g(\d+)")


def _stored() -> list[dict]:
    """Группы, как лежат в профиле: файл правят и руками, кривая запись пропускается."""
    raw = eng.CONFIG.get("doctor_groups")
    out, seen = [], set()
    for g in raw if isinstance(raw, list) else []:
        if not isinstance(g, dict):
            continue
        gid, name, docs = g.get("id"), g.get("name"), g.get("doctors")
        if (not isinstance(gid, str) or not _ID_RE.fullmatch(gid) or gid in seen
                or not isinstance(name, str) or not name.strip() or not isinstance(docs, list)):
            continue
        seen.add(gid)
        out.append({"id": gid, "name": name.strip(),
                    "doctors": [d for d in dict.fromkeys(docs) if isinstance(d, str)]})
    return out


def _editable(dk: str) -> bool:
    return dk in eng.DOCTORS and eng.DOCTOR_META.get(dk, {}).get("status") != "arhivat"


def _ordered(keys) -> list[str]:
    return [dk for dk in eng.DOCTORS if dk in keys]


def catalog() -> list[dict]:
    """Группы для экрана правки: врачи справочника без архивных, в порядке клиники."""
    return [{**g, "doctors": _ordered({d for d in g["doctors"] if _editable(d)})} for g in _stored()]


def live() -> list[dict]:
    """Группы для выбора врачей: только работающие врачи; группа без них не показывается."""
    out = []
    for g in _stored():
        docs = _ordered(set(g["doctors"]) & set(eng.ACTIVE_DOCTORS))
        if docs:
            out.append({**g, "doctors": docs})
    return out


def _name(raw) -> str:
    if not isinstance(raw, str) or not (name := " ".join(raw.split())[:NAME_MAX]):
        raise ValueError("name")
    return name


def _docs(raw, kept: list[str]) -> list[str]:
    """Отмеченные врачи плюс архивные из прежнего состава: их на экране нет, значит, о них не сообщали."""
    if not isinstance(raw, list):
        raise ValueError("doctors")
    picked = {d for d in raw if isinstance(d, str) and _editable(d)}
    if len(picked) < DOCS_MIN:
        raise ValueError("doctors")
    return _ordered(picked | {d for d in kept if d in eng.DOCTORS and not _editable(d)})


def _seqs() -> dict:
    raw = eng.CONFIG.get("seq")
    return dict(raw) if isinstance(raw, dict) else {}


def _next_seq() -> int:
    """Номер только растёт: компьютер, помнящий удалённую группу, не должен показать под ним новую."""
    n = _seqs().get(SEQ)
    n = n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0
    for g in _stored():
        n = max(n, int(_ID_RE.fullmatch(g["id"]).group(1)))
    return n


def apply(body: dict) -> tuple[list[dict], dict, list[str]]:
    """`{groups: {id: тронутое}, new, deleted}` → (`doctor_groups`, `seq`, id созданных); отказ — ValueError."""
    edits, new, gone = body.get("groups", {}), body.get("new", []), body.get("deleted", [])
    if not isinstance(edits, dict) or not isinstance(new, list) or not isinstance(gone, list):
        raise ValueError("")
    out = []
    for g in _stored():
        if g["id"] in gone:
            continue
        e = edits.get(g["id"])
        if e is None:
            out.append(g)
            continue
        if not isinstance(e, dict):
            raise ValueError("")
        out.append({"id": g["id"], "name": _name(e["name"]) if "name" in e else g["name"],
                    "doctors": _docs(e["doctors"], g["doctors"]) if "doctors" in e else g["doctors"]})
    seqs = _seqs()
    n = _next_seq()
    created = []
    for raw in new:
        if not isinstance(raw, dict):
            raise ValueError("")
        n += 1
        created.append(f"g{n}")
        out.append({"id": created[-1], "name": _name(raw.get("name")), "doctors": _docs(raw.get("doctors"), [])})
    if n:
        seqs[SEQ] = n
    if len(out) > GROUPS_MAX:
        raise ValueError("")
    names = [g["name"].casefold() for g in out]
    if len(set(names)) != len(names):
        raise ValueError("dup")
    return out, seqs, created


def store(body: dict) -> tuple[str | None, list[str]]:
    """Записать правку групп в профиль: (текст ошибки записи или None, id созданных)."""
    groups, seqs, created = apply(body)
    cfg = dict(eng.CONFIG)
    cfg["doctor_groups"] = groups
    # номер группы, заведённой руками, переживает её удаление
    if seqs != _seqs():
        cfg["seq"] = seqs
    return eng.save_config(cfg), created
