# -*- coding: utf-8 -*-
"""Паспорт снимка «до»: одну папку берут все сессии волны, если сошлось всё, от чего зависит кадр."""
from __future__ import annotations

import json
import pathlib

import dev

NAME = "meta.json"
# Чем снимают и что засевают: другой засев или стенд — другие кадры при том же коде экранов.
STAND = ("scripts/look_sweep.py", "scripts/grid_seed.py", "scripts/mount_sweep.py", "scripts/odo_shots.py",
         "tests/harness.py")
LABELS = {"clock": "часы", "grid": "врачей в сетке", "styles": "стили", "menu": "меню", "font": "шрифт",
          "only": "экраны"}


def screen_paths() -> list[str]:
    """Pathspec кода, который рисует кадр: содержание выпуска без оболочки и мастера."""
    return [p for p in dev.shipped_pathspecs() if not p.startswith(("shell/", "installer/"))]


def _git(root: pathlib.Path, *args: str) -> str:
    r = dev.git_run(*args, cwd=root)
    if r.returncode != 0:          # промолчать — значит принять ошибку git за «чужих правок нет»
        raise SystemExit(f"паспорт снимка: git {args[0]} не ответил — {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout.strip()


def _knows(root: pathlib.Path, ref: str) -> str:
    """Полный хеш коммита или пусто, если такого здесь нет."""
    r = dev.git_run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=root)
    return r.stdout.strip() if r.returncode == 0 else ""


def _changed(root: pathlib.Path, *rng: str) -> list[str]:
    return _git(root, "diff", "--ignore-cr-at-eol", "--name-only", *rng, "--", *screen_paths()).splitlines()


def _stand(root: pathlib.Path, files: tuple) -> dict:
    own = [root / f for f in STAND if (root / f).is_file()] + [pathlib.Path(f).resolve() for f in files]
    return {p.name: _git(root, "hash-object", str(p)) for p in own}


def passport(root: pathlib.Path, files: tuple = (), **shot) -> dict:
    """Снимок дерева `root` сейчас: коммит, правки, стенд (и его `files`), бандл и условия съёмки `shot`."""
    root = pathlib.Path(root)
    fresh, said = dev.bundle_state(root)
    return {"commit": _git(root, "rev-parse", "HEAD"), "fork": _git(root, "merge-base", "HEAD", "main"),
            "dirty": _changed(root, "HEAD")
            + _git(root, "ls-files", "--others", "--exclude-standard", "--", *screen_paths()).splitlines(),
            "stand": _stand(root, files), "bundle": "" if fresh else said,
            "shot": json.loads(json.dumps(shot))}


def read(folder: pathlib.Path) -> dict | None:
    try:
        got = json.loads((pathlib.Path(folder) / NAME).read_text(encoding="utf-8"))
        return got if {"commit", "fork", "dirty", "stand", "bundle", "shot"} <= set(got) else None
    except (OSError, ValueError, TypeError):
        return None


def write(folder: pathlib.Path, card: dict) -> None:
    """Паспорт кладут ПОСЛЕ съёмки: папка без него — недоснятая, и за «до» её не возьмут."""
    (pathlib.Path(folder) / NAME).write_text(json.dumps(card, ensure_ascii=False, indent=1), encoding="utf-8")


def forget(folder: pathlib.Path) -> None:
    (pathlib.Path(folder) / NAME).unlink(missing_ok=True)


def folders(shots: pathlib.Path) -> list[pathlib.Path]:
    """Папки одного снимка, у которых есть паспорт: он сам или его сетки."""
    return sorted(p.parent for p in pathlib.Path(shots).rglob(NAME) if read(p.parent))


def _names(files: list, n: int = 4) -> str:
    return ", ".join(files[:n]) + (f" и ещё {len(files) - n}" if len(files) > n else "")


def _shot_differs(key: str, was, now) -> str | None:
    """Список — «до» должно покрывать нужное (None — снято всё), остальное — совпасть точно."""
    label = LABELS.get(key, key)
    if was == now or (isinstance(now, list) and was is None):
        return None
    if isinstance(was, list) and isinstance(now, list):
        lack = [str(x) for x in now if x not in was]
        return f"{label}: в «до» нет {_names(lack)}" if lack else None
    return f"{label}: «до» — {'всё' if was is None else was}, здесь — {'всё' if now is None else now}"


def differs(before: dict | None, after: dict, root: pathlib.Path, commit: str = "") -> list[str]:
    """Почему эти два снимка сравнивать нельзя (пусто — можно); `commit` — «до» нарочно с него."""
    if before is None:
        return ["у «до» нет паспорта: съёмка не закончена или снято старым стендом — переснять"]
    why, at = [], before["commit"]
    if before["dirty"]:
        why.append(f"«до» снято с незакоммиченными правками: {_names(before['dirty'])}")
    why += [f"{who}: {card['bundle']}" for who, card in (("«до»", before), ("«после»", after)) if card["bundle"]]
    if not _knows(root, at):
        why.append(f"коммита «до» {at[:8]} в этом репозитории нет")
    elif commit:
        if at != _knows(root, commit):
            why.append(f"«до» снято с {at[:8]}, а не с {commit}")
    elif not _own_step(root, after["fork"], at, after["commit"]):
        files = _changed(root, at, after["fork"])
        if files:
            why.append(f"«до» снято с {at[:8]}, а ветка отходит от main на {after['fork'][:8]}: "
                       f"между ними чужие правки экранов — {_names(files)}")
    stand = sorted(n for n in before["stand"].keys() | after["stand"].keys()
                   if before["stand"].get(n) != after["stand"].get(n))
    if stand:
        why.append(f"стенд или засев другой: {_names(stand)} — переснять «до» кодом основания с файлами стенда ветки")
    for key in {**before["shot"], **after["shot"]}:
        said = _shot_differs(key, before["shot"].get(key), after["shot"].get(key))
        if said:
            why.append(said)
    return why


def _own_step(root: pathlib.Path, fork: str, at: str, tip: str) -> bool:
    """«До» — на самой ветке (или на её основании): всё, что после него, — её же правка."""
    return all(dev.git_run("merge-base", "--is-ancestor", a, b, cwd=root).returncode == 0
               for a, b in ((fork, at), (at, tip)))


def refuse(folder: pathlib.Path, root: pathlib.Path, files: tuple = (), commit: str = "", **shot) -> list[str]:
    """Почему папку `folder` нельзя взять за «до» для дерева `root` с условиями `shot`; пусто — можно."""
    return differs(read(folder), passport(root, files, **shot), root, commit)
