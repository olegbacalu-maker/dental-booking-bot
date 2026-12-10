# -*- coding: utf-8 -*-
"""Аудит parity: что ДОКАЗАНО по каждому React-экрану — сервер, ветка флага, тест клиента, живая сцена."""
from __future__ import annotations

import argparse
import ast
import json
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import screen_map  # noqa: E402


def react_screens() -> set[str]:
    """Имена экранов из `layout.REACT_SCREENS` — разбором, без импорта
    приложения: у него в этот момент нет ни конфига, ни базы."""
    tree = ast.parse((ROOT / "bot" / "app" / "core" / "layout.py")
                     .read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if (isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "REACT_SCREENS"
                        for t in n.targets)):
            return {c.value for c in ast.walk(n.value)
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    return set()


def components() -> dict:
    """Экран → компонент, из `App.tsx`: он и есть реестр поверхностей."""
    src = (ROOT / "frontend" / "src" / "app" / "App.tsx").read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"screen === '([a-z_]+)'", src):
        c = re.search(r"<(\w+Screen)", src[m.end():m.end() + 260])
        if c:
            out[m.group(1)] = c.group(1)
    return out


def _scene_urls(src: str) -> list[str]:
    """Адреса, куда сцена ХОДИТ: литералы и f-строки с `/admin` (заполнитель → `{}`); подстрока врёт в обе стороны."""
    out = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return out
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            if n.value.startswith("/admin"):
                out.append(n.value)
        elif isinstance(n, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}"
                           for v in n.values)
            if text.startswith("/admin"):
                out.append(text)
    return out


def _matches(route: str, urls: list[str]) -> bool:
    """Шаблон маршрута против адресов сцены: `{pid}` — это один сегмент."""
    pat = re.compile("^" + re.sub(r"\\{[^}]*\\}", "[^/]+",
                                  re.escape(route)) + "$")
    return any(pat.match(u.split("?")[0]) for u in urls)


def audit() -> list[dict]:
    path_of = {flag: path for path, flag in screen_map.FLAG.items()}
    rs, unresolved = screen_map.routes()
    screen_map.link(rs)
    suites_of: dict[str, set] = {}
    for r in rs:
        if r["method"] == "GET":
            suites_of.setdefault(r["path"], set()).update(r["suites"])

    tests = {f.name: f.read_text(encoding="utf-8", errors="replace")
             for f in (ROOT / "tests").glob("test_*.py")}
    shots = {f.name: _scene_urls(f.read_text(encoding="utf-8", errors="replace"))
             for f in (ROOT / "scripts").glob("*_shots.py")}
    comp_of = components()
    client = {f.name.replace(".test.tsx", "")
              for f in (ROOT / "frontend" / "src").rglob("*.test.tsx")}

    out = []
    for s in sorted(react_screens()):
        path = path_of.get(s, "")
        comp = comp_of.get(s, "")
        out.append({
            "screen": s,
            "path": path,
            "server_suites": sorted(suites_of.get(path, set())),
            # Ветка флага пишется набором, который НАЗЫВАЕТ имя экрана:
            # так устроены все `suite_switch`.
            "flag_suites": sorted(n[5:-3] for n, t in tests.items()
                                  if f'"{s}"' in t or f"'{s}'" in t),
            "component": comp,
            "client_test": bool(comp) and comp in client,
            "scenes": sorted(n[:-9] for n, urls in shots.items()
                             if path and _matches(path, urls)),
            "unresolved_routes": unresolved,
        })
    return out


def holes(rows: list[dict]) -> list[str]:
    out = []
    for r in rows:
        h = []
        if not r["path"]:
            h.append("адреса нет в FLAG генератора карты")
        if not r["server_suites"]:
            h.append("серверных наборов на маршруте НЕТ")
        if not r["flag_suites"]:
            h.append("ветка флага не проверяется")
        if not r["component"]:
            h.append("экран не зарегистрирован в App.tsx")
        elif not r["client_test"]:
            h.append(f"нет теста клиента у {r['component']}")
        if not r["scenes"]:
            # монтаж у всех закрыт mount_sweep.py (список — отсюда же); здесь — сцена поведения,
            # и «живого ничего нет» было бы ложной дырой
            h.append("поведенческой сцены нет (монтаж — mount_sweep.py)")
        if h:
            out.append(f"{r['screen']}: " + "; ".join(h))
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rows = audit()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0

    lvl = {k: sum(1 for r in rows if r[k]) for k in
           ("server_suites", "flag_suites", "client_test", "scenes")}
    n = len(rows)
    print(f"React-экранов: {n}\n")
    print("| Экран | Адрес | Сервер | Флаг | Клиент | Сцена |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print(f"| `{r['screen']}` | `{r['path'] or '—'}` | "
              f"{len(r['server_suites'])} | {len(r['flag_suites'])} | "
              f"{'да' if r['client_test'] else '⛔ НЕТ'} | "
              f"{', '.join(r['scenes']) or '—'} |")
    print(f"\nСервер {lvl['server_suites']}/{n} · флаг {lvl['flag_suites']}/{n} · "
          f"клиент {lvl['client_test']}/{n} · живая сцена {lvl['scenes']}/{n}")
    # нет сцены — дыра, хотя три колонки зелены: они зелены и у несмонтированного экрана,
    # он виден только живым запуском
    bad = holes(rows)
    print("\n## Дыры" if bad else "\nДыр нет.")
    for line in bad:
        print(f"- {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
