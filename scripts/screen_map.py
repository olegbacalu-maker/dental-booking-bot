"""Генератор screen-test-map.md, route-map.md и routes.ts (маршрут → наборы и экран); `--check` — только сверить."""
from __future__ import annotations

import ast
import collections
import json
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # консоль бывает cp1251

ROOT = pathlib.Path(__file__).resolve().parents[1]
BOT = ROOT / "bot" / "app"
TESTS = ROOT / "tests"
DOC = ROOT / "docs" / "dentpilot-2" / "screen-test-map.md"
ROUTE_DOC = ROOT / "docs" / "dentpilot-2" / "route-map.md"
ROUTES_TS = ROOT / "frontend" / "src" / "app" / "routes.ts"

HTTP = ("get", "post", "put", "delete", "patch")
# Адрес закончился: кавычка, знак запроса, решётка или пробел. Нужно, чтобы
# "/admin" не ловился внутри "/admin/week".
END = r'(?:["\'?#]|\s)'


def _consts(tree: ast.Module) -> dict:
    """Строковые константы модуля: адрес маршрута бывает константой, и без них модуль выпал бы из карты молча."""
    out = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            out[node.targets[0].id] = node.value.value
    return out


def _route_path(node: ast.AST, consts: dict) -> str | None:
    """Адрес из аргумента декоратора; None — не разобрали, и вызывающий обязан сказать это вслух."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _route_path(node.left, consts)
        right = _route_path(node.right, consts)
        return None if left is None or right is None else left + right
    return None


def routes() -> tuple[list[dict], list[str]]:
    """Все маршруты приложения разбором ast — не грепом: декоратор бывает
    многострочным, а имя обработчика нужно вместе с телом.

    Возвращает `(маршруты, неразобранные)`. Второй список почти всегда пуст, и
    именно поэтому его нельзя выбрасывать: непустым он станет ровно тогда,
    когда карта начнёт врать.
    """
    out, unresolved = [], []
    for f in sorted(BOT.rglob("*.py")):
        src = f.read_text(encoding="utf-8")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        consts = _consts(tree)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call)
                        and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr in HTTP
                        and dec.args):
                    continue
                rel = str(f.relative_to(ROOT)).replace("\\", "/")
                path_ = _route_path(dec.args[0], consts)
                if path_ is None:
                    unresolved.append(f"{rel}:{node.lineno} {node.name}")
                    continue
                body = ast.get_source_segment(src, node) or ""
                kw = {k.arg: k.value for k in dec.keywords}
                rc = kw.get("response_class")
                rc = rc.id if isinstance(rc, ast.Name) else None
                out.append({
                    "method": dec.func.attr.upper(),
                    "path": path_,
                    "file": rel,
                    "line": node.lineno,
                    "kind": _kind(body, rc),
                    "loc": len(body.splitlines()),
                })
    return out, unresolved


def _kind(body: str, rc: str | None) -> str:
    if rc == "HTMLResponse" or "HTMLResponse" in body:
        return "HTML"
    if any(k in body for k in ("JSONResponse", "msg_json", "_reply(")):
        return "JSON"
    if "FileResponse" in body or "attachment" in body:
        return "FILE"
    if "status_code=303" in body or "RedirectResponse" in body:
        return "303"
    return "other"


def _patterns(path: str) -> list[re.Pattern]:
    """Адрес в тесте — литерал или f-строка: весь путь, хвост после последнего `{…}` или голова до первого."""
    pats = []
    if "{" not in path:
        pats.append(re.escape(path) + END)
    else:
        tail = path.rsplit("}", 1)[1]
        if tail.strip("/"):
            pats.append(re.escape("/" + tail.lstrip("/")) + END)
        # путь кончается плейсхолдером (`/admin/visit/{aid}`): без головы маршрут визита выглядел бы непокрытым
        head = path.split("{")[0]
        if len(head) > 3:
            pats.append(re.escape(head))
    return [re.compile(p) for p in pats] or [re.compile(re.escape(path))]


def link(rs: list[dict]) -> dict[str, int]:
    src = {f.name: f.read_text(encoding="utf-8", errors="replace")
           for f in sorted(TESTS.glob("test_*.py"))}
    checks = {n: len(re.findall(r"res\.(?:ok|check)\(", s)) for n, s in src.items()}
    for r in rs:
        pats = _patterns(r["path"])
        r["suites"] = sorted(n for n, s in src.items()
                             if any(p.search(s) for p in pats))
        r["suite_checks"] = sum(checks[n] for n in r["suites"])
    return checks


# вход, лицензия и статика — одна группа с main.py
MODULES = [("main.py", "Точка входа"), ("modules/entry", "Точка входа"),
           ("modules/license", "Точка входа"), ("modules/assets", "Точка входа"),
           ("schedule", "Журнал"),
           ("patients", "Пациенты"), ("doctors", "Врачи"),
           ("settings", "Настройки"), ("stats", "Статистика"), ("qr", "QR")]
# Группы переноса — §32 спецификации DentPilot 2.0. 0 = не мигрирует.
GROUP = {"Настройки": 1, "Врачи": 1, "Статистика": 1, "QR": 1,
         "Пациенты": 2, "Журнал": 5, "Точка входа": 0, "Прочее": 0}

NOTE = {
    "/admin/update/run": "**самообновление** — спусковой крючок не проверен ничем",
    "/admin/logout": "выход из журнала",
    "/admin/relink": "перепривязка врача",
    "/admin/doctor-photo/{dk}": "отдача фото врача",
    "/admin/settings/backup": "страница бэкапа (экспорт проверен отдельно)",
    "/qr": "картинка QR (адрес программы для сети клиники)",
}


# Адрес → имя React-экрана, источник колонок и routes.ts; с REACT_SCREENS сверяет test_guards в обе стороны.
FLAG = {"/admin/settings/clinic": "settings_clinic",
        "/admin/medici": "doctors_list",
        "/admin/doctor-card/{dk}": "doctor_card",
        "/admin/settings": "settings_hub",
        "/admin/settings/lan": "settings_lan",
        "/admin/settings/faq": "settings_faq",
        "/admin/settings/hours": "settings_hours",
        "/admin/settings/services": "settings_services",
        "/admin/settings/templates": "settings_templates",
        "/admin/settings/theme": "settings_theme",
        "/admin/settings/security": "settings_security",
        "/admin/settings/backup": "settings_backup",
        "/admin/settings/crypt": "settings_crypt",
        "/admin/settings/system": "settings_system",
        "/admin/settings/sms": "settings_sms",
        "/admin/settings/telefoane": "settings_phones",
        "/admin/stats": "stats",
        "/admin/cereri": "cereri",
        "/admin/rechemari": "recall",
        "/admin/locuri": "schedule_places",
        "/admin/google": "gcal",
        "/admin/patients/import": "patients_import",
        "/admin/registre": "registre",
        "/admin/settings/registre": "settings_registre",
        "/admin/lab": "lab",
        "/admin/settings/lab": "settings_lab",
        "/admin/stoc": "stock",
        "/admin/settings/stoc": "settings_stock",
        "/admin/tarife": "tarife",
        "/admin/search": "patients_search",
        "/admin/patient/{pid}": "patient_card",
        "/admin/visit/{appt_id}": "visit",
        "/admin/patient/{pid}/odontograma": "odontogram",
        "/admin/patient/{pid}/parodontograma": "perio",
        "/admin/week": "schedule_week",
        "/admin/all": "schedule_all",
        "/admin/doctor/{dk}": "schedule_doctor",
        "/admin/cabinet": "chair",
        "/admin": "schedule_dash"}
# Сверх имени экрана: параметры узла («?» — бывает и не быть) и загрузчик (что экран просит при монтировании,
# «—» — всё в параметрах). Рядом с FLAG: test_guards требует строку на каждый его ключ.
B2 = {
    "/admin": ("—", "GET /api/schedule/live",
               "живой КАНАЛ, а не разовая загрузка: 204 «не менялось», отпечаток; "
               "день — из АДРЕСА (пусто — сегодня сервера), шапка — эхо канала"),
    "/admin/week": ("date", "GET /api/schedule/week", ""),
    "/admin/all": ("date, f?", "GET /api/schedule/day", "экран DayScreen, общий с днём врача"),
    "/admin/doctor/{dk}": ("date, dk", "GET /api/schedule/day", "тот же DayScreen, отличается dk"),
    "/admin/cabinet": ("doctor?", "GET /api/chair",
                       "экран «у кресла»: врач — из адреса или привязки учётки; "
                       "опрос того же маршрута раз в 15 с (POLL_MS)"),
    "/admin/search": ("q?, med?, st?, ch?, dat?, sort?, page?, per?",
                      "GET /api/patients/summary + GET /api/patients",
                      "ДВА запроса разом (Promise.all) — loader обязан ждать оба"),
    "/admin/patient/{pid}": ("pid, views?", "GET /api/patients/{pid}", ""),
    "/admin/visit/{appt_id}": ("aid, back", "GET /api/visits/{aid}",
                               "⚠️ ключ узла `aid`, а параметр пути `appt_id` — имена РАЗНЫЕ"),
    "/admin/patient/{pid}/odontograma": ("pid, t?", "GET /api/patients/{pid}/odontogram", ""),
    "/admin/patient/{pid}/parodontograma": ("pid, exam?", "GET /api/patients/{pid}/perio", ""),
    "/admin/medici": ("—", "GET /api/doctors", ""),
    "/admin/doctor-card/{dk}": ("dk", "GET /api/doctors/{dk}",
                                "⛔ НЕ путать с /admin/doctor/{dk} — это день врача в журнале"),
    "/admin/settings": ("—", "GET /api/settings/hub", ""),
    "/admin/settings/clinic": ("—", "GET /api/settings/clinic",
                               "⚠️ единственный экран НЕ на useLoad: свой useEffect"),
    "/admin/settings/lan": ("—", "GET /api/settings/lan", ""),
    "/admin/settings/faq": ("—", "GET /api/settings/faq", ""),
    "/admin/settings/hours": ("—", "GET /api/settings/hours", ""),
    "/admin/settings/services": ("—", "GET /api/settings/services", ""),
    "/admin/settings/templates": ("tab?", "GET /api/settings/templates + GET /api/settings/plan-templates",
                                  "обе вкладки одним ответом загрузчика; `?tab=plan` его не перезапускает"),
    "/admin/settings/theme": ("—", "GET /api/settings/theme", ""),
    "/admin/settings/security": ("—", "GET /api/settings/security", ""),
    "/admin/settings/backup": ("—", "GET /api/settings/backup", ""),
    "/admin/settings/crypt": ("—", "GET /api/settings/crypt", ""),
    "/admin/settings/system": ("—", "GET /api/settings/system", ""),
    "/admin/settings/sms": ("—", "GET /api/settings/sms", ""),
    "/admin/settings/telefoane": ("—", "GET /api/settings/phones", "окно подключения опрашивает phones/link раз в секунду"),
    "/admin/stats": ("from, to", "GET /api/stats", ""),
    "/admin/cereri": ("—", "GET /api/cereri", "список перечитывается по отпечатку из опроса колокольчика"),
    "/admin/rechemari": ("—", "GET /api/recall", ""),
    "/admin/locuri": ("days?, doctor?, kind?", "GET /api/schedule/places",
                      "отбор периода, врача и исхода — из адреса"),
    "/admin/google": ("—", "GET /api/gcal", ""),
    "/admin/patients/import": ("—", "GET /api/pimport", ""),
    "/admin/registre": ("v?, r?, m?", "GET /api/registre",
                        "«Azi» и «Istoric» (v=istoric) — один экран; месяц истории — из адреса"),
    "/admin/settings/registre": ("—", "GET /api/settings/registre", ""),
    "/admin/lab": ("f?, q?, lab?", "GET /api/lab", "фильтр, поиск и лаборатория — из адреса"),
    "/admin/settings/lab": ("—", "GET /api/settings/lab", ""),
    "/admin/stoc": ("v?, f?, cat?, q?, doc?", "GET /api/stock", "раздел, фильтр, категория, поиск и документ — из адреса"),
    "/admin/settings/stoc": ("—", "GET /api/settings/stock", ""),
    "/admin/tarife": ("c?", "GET /api/tarife", "вид меню (категория) — из адреса, поиск — на экране"),
}


def react_path(path_: str) -> str:
    """Адрес FastAPI как маршрут React: `{pid}` → `:pid`, остальное без правок — иного адреса сервер не знает (404)."""
    return re.sub(r"\{([a-z_]+)\}", lambda m: ":" + m.group(1), path_)


def _module(path_: str) -> str:
    for key, name in MODULES:
        if key in path_:
            return name
    return "Прочее"


def render(rs: list[dict], checks: dict[str, int],
           unresolved: list[str] | None = None) -> str:
    by = collections.defaultdict(list)
    for r in rs:
        by[_module(r["file"])].append(r)

    L = ["# Карта экранов DentPilot 2.0\n",
         "Сгенерировано разбором исходников (`ast` + сопоставление адресов с текстом\n"
         "наборов). ⚠️ Файл **производный**: правится не он, а генератор.\n"
         "Пересобрать — `python scripts/screen_map.py`.\n",
         f"\nМаршрутов **{len(rs)}** · наборов **{len(checks)}** · мест вызова "
         f"`res.ok`/`res.check` в исходниках — **{sum(checks.values())}**.\n",
         "\n⚠️ Это статические МЕСТА ВЫЗОВА, а живой прогон даёт больше: часть\n"
         "вызовов стоит в циклах. Делить одно на другое нельзя — сколько проверок\n"
         "на самом деле, говорит сам прогон (`.\\dev test`).\n",
         "\n⛔ Адресов, которые сборщик не смог разобрать: "
         f"**{len(unresolved or [])}**"
         + (" — " + ", ".join(unresolved) if unresolved else
            " — маршрут, объявленный через константу, раньше выпадал из карты\n"
            "ЦЕЛИКОМ и молча: число маршрутов не менялось, жалобы не было.")
         + "\n",
         "\n## Маршруты без единой проверки\n",
         "\n| Маршрут | Тип | стр | Замечание |\n|---|---|---|---|"]

    for r in sorted((r for r in rs if not r["suites"]), key=lambda r: r["path"]):
        L.append(f"| `{r['method']} {r['path']}` | {r['kind']} | {r['loc']} | "
                 f"{NOTE.get(r['path'], '—')} |")

    L.append("\n⭐ Находка **не про миграцию**: `POST /admin/update/run` "
             "запускает подмену exe у клиники, а наборы называют его только "
             "отказом в демо (`test_demo`) — сам запуск не покрыт ничем. "
             "Счёт выше лексический: упоминание адреса ещё не проверка.\n")

    for name in ("Настройки", "Врачи", "Статистика", "QR",
                 "Пациенты", "Журнал", "Точка входа", "Прочее"):
        items = by.get(name)
        if not items:
            continue
        g = GROUP.get(name, 0)
        L.append(f"\n## {name} — группа {g}\n" if g
                 else f"\n## {name} — не мигрирует\n")
        if not g:
            L.append("\n⛔ Аварийные и служебные маршруты: остаются серверными (§27).\n")
        L.append("\n| Маршрут | Тип | стр | Наборы | Проверок | Экран React |"
                 "\n|---|---|---|---|---|---|")
        for r in sorted(items, key=lambda r: (r["path"], r["method"])):
            suites = ", ".join(x[5:-3] for x in r["suites"]) or "**—**"
            L.append(f"| `{r['method']} {r['path']}` | {r['kind']} | {r['loc']} | "
                     f"{suites} | {r['suite_checks'] or '—'} | "
                     f"{FLAG.get(r['path'], '—')} |")

    L += ["\n## Колонки-состояния\n",
          "\n`Экран React` — имя РЕАЛИЗОВАННОЙ поверхности; старой страницы у "
          "неё нет (сняты по разделам 12–13.10, `legacy-removal.md`; ключ "
          "`ui.react` и `?ui=legacy` сняты там же). `—` значит «страница "
          "серверная по замыслу» — печать и аварийные экраны.\n",
          "\n## Самые тяжёлые обработчики\n",
          "\n| стр | Маршрут | Наборов |\n|---|---|---|"]
    for r in sorted(rs, key=lambda r: -r["loc"])[:10]:
        L.append(f"| {r['loc']} | `{r['method']} {r['path']}` | {len(r['suites'])} |")
    L.append("")
    return "\n".join(L)


def render_routes() -> str:
    """Карта маршрутов: адрес FastAPI → маршрут React (вычисляется, не набирается) → экран → параметры → загрузчик."""
    rows = sorted(FLAG.items(), key=lambda kv: (kv[0].count("/"), kv[0]))
    L = ["# Карта маршрутов B2\n",
         "Адрес FastAPI → маршрут React → экран → параметры узла → загрузчик.\n",
         "\n⚠️ Файл **производный**: правится не он, а `scripts/screen_map.py`\n"
         "(словари `FLAG` и `B2` лежат там рядом). Пересобрать —\n"
         "`python scripts/screen_map.py`.\n",
         "\n⛔ Колонка «маршрут React» ВЫЧИСЛЯЕТСЯ из адреса сервера, а не\n"
         "набирается: новых адресов вроде `/dashboard` или `/pacienti` на сервере\n"
         "нет, и перезагрузка такой страницы дала бы 404. Бэкенд не переписывается\n"
         "ради роутера.\n",
         f"\nПоверхностей **{len(rows)}**.\n",
         "\n| адрес FastAPI | маршрут React | экран | параметры узла | загрузчик |",
         "|---|---|---|---|---|"]
    notes = []
    for path_, screen in rows:
        params, loader, note = B2.get(path_, ("?", "?", ""))
        L.append(f"| `{path_}` | `{react_path(path_)}` | `{screen}` | {params} | {loader} |")
        if note:
            notes.append(f"- `{path_}` — {note}")
    if notes:
        L += ["\n## Что нельзя потерять при переносе\n"] + notes
    L += ["\n## Чего в этой карте намеренно нет\n",
          "Крошка раздела (`frame.crumbs`) — она в модели ОБОЛОЧКИ, а не в\n"
          "параметрах экрана, и одна на все десять страниц настроек. В\n"
          "конфигурацию маршрута её тянуть незачем: она уже приезжает готовой.\n",
          "\nПрава. Страница зовёт `require(PERM_…)`, её загрузчик — `api_require`.\n"
          "Свести их в одно место — это B3, и до выбора режима роутера трогать\n"
          "нечего. ⚠️ Расхождение прав между страницей и её загрузчиком обязано\n"
          "быть проверено ДО B3, иначе проверка переедет в загрузчик вместе с\n"
          "ошибкой.\n",
          "\n---\nСвязано: [spa-transition.md](spa-transition.md),\n"
          "[screen-test-map.md](screen-test-map.md).\n"]
    return "\n".join(L)


def render_routes_ts() -> str:
    """Таблица маршрутов клиента — из FLAG, как icons.ts: рукописная разошлась бы с сервером молча (держит test_guards)."""
    rows = sorted(FLAG.items(), key=lambda kv: (kv[0].count("/"), kv[0]))
    L = ["// Сгенерировано scripts/screen_map.py из словаря FLAG.",
         "// НЕ ПРАВИТЬ РУКАМИ: правится FLAG, потом `python scripts/screen_map.py`.",
         "// Маршрут — адрес FastAPI, где `{pid}` записан как `:pid`. Новых адресов нет:",
         "// перезагрузка на адресе, которого не знает сервер, дала бы 404.",
         "export const ROUTES = ["]
    for path_, screen in rows:
        L.append(f"  {{ path: {json.dumps(react_path(path_))}, "
                 f"screen: {json.dumps(screen)} }},")
    L += ["] as const", "",
          "export type ScreenName = (typeof ROUTES)[number]['screen']", ""]
    return "\n".join(L)


def main(argv: list[str]) -> int:
    rs, unresolved = routes()
    checks = link(rs)
    text = render(rs, checks, unresolved)
    rtext = render_routes()
    ts = render_routes_ts()
    if "--check" in argv:
        old = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
        rold = ROUTE_DOC.read_text(encoding="utf-8") if ROUTE_DOC.exists() else ""
        tsold = ROUTES_TS.read_text(encoding="utf-8") if ROUTES_TS.exists() else ""
        if old == text and rold == rtext and tsold == ts:
            print(f"карты свежие ({len(rs)} маршрутов, {len(FLAG)} поверхностей)")
            return 0
        stale = ", ".join(n for n, ok in (("экранов", old == text),
                                         ("маршрутов", rold == rtext),
                                         ("routes.ts", tsold == ts)) if not ok)
        print(f"устарело: {stale} — пересобрать: python scripts/screen_map.py")
        return 1
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text(text, encoding="utf-8")
    ROUTE_DOC.write_text(rtext, encoding="utf-8")
    ROUTES_TS.write_text(ts, encoding="utf-8", newline="\n")  # LF, как icons.ts
    print(f"{ROUTE_DOC.relative_to(ROOT)}: поверхностей {len(FLAG)}")
    print(f"{ROUTES_TS.relative_to(ROOT)}: маршрутов клиента {len(FLAG)}")
    uncovered = sum(1 for r in rs if not r["suites"])
    print(f"{DOC.relative_to(ROOT)}: маршрутов {len(rs)}, "
          f"без единой проверки {uncovered}")
    if unresolved:
        # вслух: недосчитанный маршрут делает карту ложно полной — хуже пустой
        print(f"⛔ адрес не разобран у {len(unresolved)} маршрутов — карта "
              f"НЕДОСЧИТЫВАЕТ: {', '.join(unresolved)}")
    if "--json" in argv:
        print(json.dumps(rs, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
