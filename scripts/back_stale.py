# -*- coding: utf-8 -*-
"""Стенд в Edge: «назад» с отдельной страницы после обновления — экран новой версии; `--pair` — поломки обязаны краснеть."""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

from harness import BOT, Client, Server, _rmtree_settled, new_patient  # noqa: E402
from odo_shots import CDP, Page, login_cookie, start_edge  # noqa: E402

OLD = "0.0.1"
BACK_TRIES = 4
NO_STORE = 'if request.url.path.startswith("/api/") or (page and client_is_local(request) and not demo.on()):'
API_ONLY = 'if request.url.path.startswith("/api/"):'
LAN = NO_STORE.replace("client_is_local(request)", "False")     # соединение стенда — всегда «этот компьютер»
NO_LEAVE = ("app/static/js/bundle.js", 'addEventListener("pagehide",()=>{fetch(', 'addEventListener("dp-off",()=>{fetch(')
SEEN = "document.body.dataset.v + ' ' + location.pathname + location.search"
FIELD = ("[...document.querySelectorAll('.dp-react-root input, .dp-react-root textarea')]"
         ".find((e) => /^(text|textarea)$/.test(e.type) && !e.readOnly && !e.disabled)")
# сеттером и событием, а не вводом CDP: после «назад» headless-окно без фокуса печать не принимает
TYPE = (f"(() => {{ const e = {FIELD}; Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value')"
        ".set.call(e, 'Netrimis'); e.dispatchEvent(new Event('input', { bubbles: true })) })()")
SETTINGS = "[...document.querySelectorAll('a')].find((a) => a.textContent.trim() === 'Setări')"


def tree(home: pathlib.Path, name: str, *edits: tuple[str, str, str]) -> pathlib.Path:
    """Копия `bot` с правками (файл, было, стало); место правки пропало — отказ словами."""
    dst = home / name
    shutil.copytree(BOT, dst, ignore=shutil.ignore_patterns("__pycache__"))
    for rel, was, now in edits:
        text = (dst / rel).read_text(encoding="utf-8")
        if was not in text:
            raise SystemExit(f"{name}: в {rel} нет «{was[:60]}» — стенд ломал бы не то")
        (dst / rel).write_text(text.replace(was, now), encoding="utf-8")
    return dst


def wait(page: Page, expr: str, what: str, timeout: float = 10.0):
    end = time.time() + timeout
    while time.time() < end:
        got = page.js(expr)
        if got:
            return got
        time.sleep(0.1)
    raise SystemExit(f"не дождался: {what}; сейчас {page.js(SEEN)}")


def away_and_back(page: Page, sheet: str) -> str:
    """Уйти документом на отдельную страницу и вернуться «назад»."""
    here = page.js("location.pathname")
    page.js(f"location.href = {json.dumps(sheet)}")
    wait(page, f"location.pathname === {json.dumps(sheet)} && document.readyState === 'complete'", sheet)
    page.js("history.back()")
    wait(page, f"location.pathname === {json.dumps(here)} && !!document.querySelector('.dp-react-root')", f"назад на {here}")
    page.cdp.drain(0.5)
    return page.js(SEEN)


def lost_why(events: list) -> list[str]:
    """Почему браузер не оживил документ — его словами."""
    return sorted({x["reason"] for e in events if e["method"] == "Page.backForwardCacheNotUsed"
                   for x in e["params"]["notRestoredExplanations"]})


def run(home: pathlib.Path, label: str, new: pathlib.Path, lan: pathlib.Path) -> tuple[list[str], list[str]]:
    """Старая версия открывает адреса документом, новая — роутером; затем лист или лицензия и «назад»."""
    old = tree(home, f"old-{label}", ("app/version.py", 'APP_VERSION = "', f'APP_VERSION = "{OLD}" or "'),
               ("app/main.py", NO_STORE, API_ONLY), NO_LEAVE)
    first = Server(bot=old, keep_dir=True)
    said: list[str] = []
    bad: list[str] = []
    edges: list = []

    def again(bot: pathlib.Path) -> Server:
        s = Server(bot=bot, dir_=first.dir)
        s.port = first.port                 # тот же адрес: иначе у новой версии был бы свой кэш
        return s

    def expect(what: str, got, want) -> None:
        said.append(f"  {'OK ' if got == want else 'RED'} {what}: {got}")
        if got != want:
            bad.append(f"{what}: {got}, ждали {want}")

    def browser() -> Page:
        profile = tempfile.mkdtemp(prefix="dp-edge-back-")
        proc, ws = start_edge(profile, port=None)
        edges.append((proc, profile))
        page = Page(CDP(ws), first.url)
        for dom in ("Page", "Runtime", "Network"):
            page.cdp.cmd(f"{dom}.enable")
        return page

    def login() -> None:
        page.cdp.cmd("Network.setCookie", name="admin_auth", value=login_cookie(first.url), url=first.url + "/")

    try:
        with first:
            pid = new_patient(Client(first.url).login(), "Proba Inapoi", "069000097")
            card = f"/admin/patient/{pid}"
            page = browser()
            login()
            for path in (f"{card}?views=1", "/admin/settings"):
                page.go(path)
                expect("прежняя версия открыта документом", page.js(SEEN), f"{OLD} {path}")
            page.js("localStorage.setItem('dp_stand', 'lista')")
        with again(new) as s:
            ver = json.loads(Client(s.url).get("/health").body)["version"]
            login()
            page.go("/admin")
            page.js(f"{SETTINGS}.click()")
            wait(page, "location.pathname === '/admin/settings'", "переход роутером в «Setări»")
            expect("«назад» с лицензии", away_and_back(page, "/admin/license"), f"{ver} /admin/settings")
            page.go(card)
            wait(page, "!!document.querySelector('.dp-views')", "лента доступа фиши")
            page.js("document.querySelector('.dp-views').click()")
            wait(page, "location.search === '?views=1'", "параметр адреса без смены пути")
            expect("«назад» с листа печати", away_and_back(page, f"{card}/fisa043"), f"{ver} {card}?views=1")
            expect("память окна цела", page.js("localStorage.getItem('dp_stand')"), "lista")
        with again(lan):
            for left in reversed(range(BACK_TRIES)):
                login()
                page.go("/admin/settings/clinic")
                wait(page, f"!!{FIELD}", "поле «Clinica»")
                page.cdp.drain(0.5)
                page.js(TYPE)
                typed = page.js(f"{FIELD}.value")
                page.cdp.events.clear()
                seen, kept = away_and_back(page, "/admin/license"), page.js(f"({FIELD} || {{}}).value")
                why = [] if kept == typed else lost_why(page.cdp.events)
                # изредка документы не оживляет сам Edge, и тогда весь свой запуск — повтор в новом;
                # запрет хранения от страницы — уже поломка, её не повторяем
                if not left or not why or any("NoStore" in w for w in why):
                    break
                said.append(f"  повтор в новом Edge, прежний документ не оживил сам: {', '.join(why)}")
                page = browser()
            expect("второй ПК: поле набрано", typed, "Netrimis")
            expect("второй ПК: «назад»", seen, f"{ver} /admin/settings/clinic")
            expect("второй ПК: набранное на месте", f"{kept} {why or ''}".strip(), "Netrimis")
    finally:
        for proc, profile in edges:
            proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):       # под нагрузкой Edge гаснет дольше
                proc.wait(20)
            _rmtree_settled(pathlib.Path(profile))
        first.drop()
    return said, bad


def main() -> int:
    home = pathlib.Path(tempfile.mkdtemp(prefix="dp_back_", dir=os.environ.get("TEMP")))
    red = []
    try:
        lan = tree(home, "lan", ("app/main.py", NO_STORE, LAN))
        runs = [("дерево", "", BOT, lan)]
        if "--pair" in sys.argv[1:]:
            runs += [("пара: уход не обновляет запись", "«назад» с ", tree(home, "no-leave", NO_LEAVE), lan),
                     ("пара: no-store и второму ПК", "набранное", BOT, BOT)]
        with ThreadPoolExecutor(len(runs)) as pool:
            for (name, word, *_), (said, bad) in zip(
                    runs, pool.map(lambda r: run(home, str(runs.index(r)), r[2], r[3]), runs)):
                print("\n".join([name, *said]), flush=True)
                if not word:
                    red += bad
                elif not any(word in b for b in bad):
                    red.append(f"{name}: не покраснело своим утверждением: {bad}")
    finally:
        _rmtree_settled(home)
    for b in red:
        print(f"RED {b}")
    print("итог: " + (f"красных {len(red)}" if red else "«назад» показывает экран этой версии"))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
