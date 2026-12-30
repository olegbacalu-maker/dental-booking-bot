# -*- coding: utf-8 -*-
"""Живой монтаж всех React-экранов карты в Edge: открылся ли экран у человека — общие утверждения, не E2E."""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sqlite3
import sys
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

from app.core import auth  # noqa: E402
from harness import Client, Server, clinic_today  # noqa: E402
from odo_shots import CDP, Page, start_edge  # noqa: E402
from parity_audit import audit  # noqa: E402

WIDE = (1500, 950)
# PIN лаборатории: с `auth.json` рядом вход по `ADMIN_KEY` не работает — подпись сессии из файла.
PIN = "43219876"
UID = "dir"
# Свой порт отладки (9337–9341 — у соседних стендов): запуск на занятом
# МОЛЧА подключается к чужому браузеру.
PORT = 9342

STUB = "Interfața nouă nu s-a încărcat"
UNKNOWN = "nu există în interfața nouă"
OFFLINE = "Programul nu răspunde"

STATE_JS = """(() => {
  const root = document.getElementById('root');
  const react = document.querySelector('.dp-react-root');
  const txt = react ? react.innerText : '';
  return JSON.stringify({
    root: !!root,
    screen: root ? (root.dataset.screen || '') : '',
    stub: !!(root && root.textContent.includes(%s)),
    react: !!react,
    busy: react ? react.getAttribute('aria-busy') : null,
    nodes: react ? react.querySelectorAll('*').length : 0,
    len: txt.trim().length,
    unknown: txt.includes(%s),
    offline: txt.includes(%s),
    live_wrap: !!document.getElementById('live'),
  });
})()""" % (json.dumps(STUB), json.dumps(UNKNOWN), json.dumps(OFFLINE))


# экран, который выбрал сервер: увод на другую страницу сменит имя, и замер был бы чужим
SCREEN_JS = "(document.getElementById('root') || {dataset: {}}).dataset.screen || ''"


def other_screen(got: str, want: str) -> str:
    """Словами, что открылся не тот экран; пусто — тот."""
    return "" if got == want else f"сервер выбрал не тот экран: {got!r} вместо {want!r}"


def preconditions(dir_: pathlib.Path) -> None:
    """Предусловия «Rețea» (`dental.env`) и «Securitate» (`auth.json`) — до первого старта: иначе тревога подмены."""
    (dir_ / "dental.env").write_text("ADMIN_KEY=\n",
                                     encoding="utf-8")
    users = [{"id": UID, "role": auth.ROLE_DIRECTOR, "name": "Director",
              **auth._secret_fields(PIN)}]
    (dir_ / "auth.json").write_text(
        json.dumps({"v": 2, "cookie_key": "sweep" * 12, "users": users}, indent=1),
        encoding="utf-8")


def pin_cookie(origin: str, pin: str = PIN) -> str:
    """Кука входа ПИНом. `odo_shots.login_cookie` заходит по `ADMIN_KEY`, а он
    здесь уже не действует."""
    import http.client
    import re as _re
    import urllib.parse as _up
    host, port = origin.replace("http://", "").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.request("POST", "/admin/login", _up.urlencode({"password": pin}),
                 {"Content-Type": "application/x-www-form-urlencoded"})
    resp = conn.getresponse()
    got = resp.getheader("Set-Cookie") or ""
    resp.read()
    conn.close()
    m = _re.search(r"admin_auth=([^;]+)", got)
    if not m:
        raise SystemExit(f"вход ПИНом не удался: HTTP {resp.status}, {got!r}")
    noutati_seen(origin, m.group(1))
    return m.group(1)


def noutati_seen(origin: str, cookie: str) -> None:
    """Окно «Ce e nou» закрыто, как закрыл бы его человек."""
    # учётки в `auth.json` до первого старта — для программы обновление: окно встало бы поверх экранов стенда
    import http.client
    host, port = origin.replace("http://", "").split(":")
    head = {"Cookie": f"admin_auth={cookie}", "Origin": origin}
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.request("GET", "/api/noutati", headers=head)
    model = json.loads(conn.getresponse().read())["data"]
    conn.request("POST", "/api/noutati/seen", json.dumps({"version": model["version"]}),
                 {**head, "Content-Type": "application/json"})
    resp = conn.getresponse()
    shown = json.loads(resp.read()).get("data", {}).get("show")
    conn.close()
    if resp.status != 200 or shown:
        raise SystemExit(f"окно «Ce e nou» не закрылось: HTTP {resp.status}, show={shown}")


def seed(c: Client, day: str) -> dict:
    """Минимум, без которого параметрические адреса некуда направить."""
    c.post_json("/api/schedule/appointments", {"date": day, "time": "09:00", "doctor": "d2",
                                              "service": "consult", "name": "Proba Mount",
                                              "phone": "069000099"})
    rows = json.loads(c.get("/api/patients?q=Proba").body)["data"]["rows"]
    today = json.loads(c.get("/api/doctors/d2").body)["data"]["today"]
    if not rows or not today:
        raise SystemExit(f"засев не удался: пациентов {len(rows)}, визитов {len(today)}")
    return {"pid": str(rows[0]["id"]), "dk": "d2", "appt_id": str(today[0]["id"])}


def open_sections(dir_: pathlib.Path) -> None:
    """Разделы, закрытые до слова сервера («Cereri», «Telefoane»), открыты; звать между запусками программы."""
    from app.core import app_loop
    con = sqlite3.connect(dir_ / "dental.db")
    try:
        con.execute("INSERT OR REPLACE INTO schema_meta(key, value) VALUES(?, ?)",
                    (app_loop.META_SEEN, json.dumps({"visible": True, "on": True})))
        # телефон без живого человека уборка отключает на первом же проходе, и раздел закрылся бы снова
        now = datetime.now(timezone.utc).isoformat()
        con.execute("INSERT OR REPLACE INTO app_people(om, uid, on_at) VALUES('o_mount', ?, ?)", (UID, now))
        con.execute("INSERT OR REPLACE INTO app_phones(id, uid, role, name, pk, kid, linked_at, om) VALUES('t_mount', ?, ?, 'Proba', '', '', ?, 'o_mount')",
                    (UID, auth.ROLE_DIRECTOR, now))
        con.commit()
    finally:
        con.close()


def fill(path: str, ids: dict) -> str:
    """`/admin/patient/{pid}` → реальный адрес. Незнакомый параметр — ошибка
    ГРОМКАЯ: молча подставленная пустая строка дала бы 404, и проход обвинил бы
    экран в том, чего тот не делал."""
    def sub(m):
        name = m.group(1)
        if name not in ids:
            raise SystemExit(f"{path}: параметр {{{name}}} нечем заполнить — "
                             f"допишите его в seed(); известны {sorted(ids)}")
        return ids[name]
    return re.sub(r"\{(\w+)\}", sub, path)


def http_failures(events: list) -> list[str]:
    """Ответы 4xx/5xx страницы и её запросов: отказ, проглоченный экраном, в консоль не попадает."""
    bad = []
    for e in events:
        if e.get("method") != "Network.responseReceived":
            continue
        r = e["params"]["response"]
        if r.get("status", 0) >= 400:
            url = r.get("url", "")
            if "/admin" in url or "/api/" in url or "/static/" in url:
                bad.append(f"{r['status']} {url.split('?')[0]}")
    return bad


def screens(only: set[str] | None) -> list[dict]:
    """Экраны прохода из аудита исходников; пусто — отказ словами."""
    rows = [r for r in audit() if r["path"] and (not only or r["screen"] in only)]
    if not rows:
        raise SystemExit("нечего открывать: аудит не дал ни одного экрана с адресом")
    return rows


def run(out: pathlib.Path, only: set[str] | None) -> int:
    rows = screens(only)
    out.mkdir(parents=True, exist_ok=True)

    day = clinic_today().isoformat()
    s1 = Server(keep_dir=True)
    preconditions(s1.dir)
    s1.extra_env["DENTART_ENV_FILE"] = str(s1.dir / "dental.env")
    with s1:
        ids = seed(Client(s1.url).login(PIN), day)
    cfg = json.loads(s1.clinic.read_text(encoding="utf-8"))
    # пин наборов снимается, а не заменяется своим списком: открывается то, что клиника увидит по умолчанию
    cfg.pop("ui", None)
    cfg.pop("_ui_comment", None)
    s1.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    open_sections(s1.dir)

    profile = os.path.join(os.environ["TEMP"], "dp-edge-mount-sweep")
    results, proc = [], None
    s2 = Server(dir_=s1.dir, env={"DENTART_ENV_FILE": str(s1.dir / "dental.env")})
    try:
        with s2:
            origin = s2.url
            cookie = pin_cookie(origin)
            proc, ws_url = start_edge(profile, port=PORT)
            cdp = CDP(ws_url)
            for dom in ("Network", "Runtime", "Log", "Page"):
                cdp.cmd(f"{dom}.enable")
            cdp.cmd("Network.setCookie", name="admin_auth", value=cookie,
                    url=origin + "/")
            page = Page(cdp, origin)
            page.size(*WIDE)

            for r in rows:
                name, path = r["screen"], fill(r["path"], ids)
                cdp.events.clear()          # своя история на каждый экран
                fails = []
                page.go(path)
                cdp.drain(1.2)
                net = http_failures(cdp.events)
                st = json.loads(page.js(STATE_JS))
                errs = cdp.errors()

                if net:
                    fails.append("HTTP: " + "; ".join(sorted(set(net))[:4]))
                if not st["root"]:
                    fails.append("узла #root нет — сервер отдал старую страницу")
                elif other := other_screen(st["screen"], name):
                    fails.append(other)
                if st["stub"]:
                    fails.append("бандл не выполнился: внутри узла заглушка")
                if not st["react"]:
                    fails.append("нет .dp-react-root — экран не смонтировался")
                if st["unknown"]:
                    fails.append("App.tsx не знает этого имени — UnknownScreen")
                if st["offline"]:
                    fails.append("экран показывает отказ загрузки")
                if st["busy"] == "true":
                    fails.append("данные так и не пришли: остался aria-busy")
                if st["react"] and (st["len"] < 20 or st["nodes"] < 3):
                    fails.append(f"экран пуст: {st['len']} симв., {st['nodes']} узлов")
                if st["live_wrap"] and st["react"]:
                    # правило карты: узел React никогда не внутри #live
                    fails.append("живая обёртка вокруг смонтированного узла")
                fails += [f"консоль: {e}" for e in errs]

                page.png(out / f"{name}.png")
                results.append((name, path, fails))
                print(("OK  " if not fails else "RED ") + f"{name:<18} {path}")
                for f in fails:
                    print("     ·", f)
    finally:
        if proc:
            proc.kill()
        s1.drop()

    bad = [n for n, _p, f in results if f]
    print(f"\n{len(results) - len(bad)}/{len(results)} экранов смонтировались; "
          f"кадры: {out}")
    if bad:
        print("красные: " + ", ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "build" / "shots" / "mount"))
    ap.add_argument("--only", default="", help="через запятую, для разбора красного")
    ap.add_argument("--ready", action="store_true", help="только сверить список экранов, без браузера")
    a = ap.parse_args()
    only = {s.strip() for s in a.only.split(",") if s.strip()} or None
    if a.ready:
        print(f"условия стенда сошлись: экранов {len(screens(only))}")
        sys.exit(0)
    sys.exit(run(pathlib.Path(a.out), only))
