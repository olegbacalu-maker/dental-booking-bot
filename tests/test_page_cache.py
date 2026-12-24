"""Страницы программы и кэш браузера: что едет окну с `no-store` и что — браузеру второго ПК (`react-loader.md`)."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

from harness import BOT, FIXTURES, PYTHON, ROOT, Result, _rmtree_settled, clinic_today

sys.path.insert(0, str(ROOT / "scripts"))
import screen_map  # noqa: E402

DESK, SECOND = "127.0.0.1", "192.168.1.50"
KEY = "test1234"


def _worker_pages(tmpdir: str) -> None:
    """Обход GET-маршрутов живого приложения как ASGI: адрес клиента задаём сами."""
    import asyncio
    import re
    import urllib.parse

    base = pathlib.Path(tmpdir)
    os.environ.update({
        "CLINIC_CONFIG": str(base / "clinic.json"),
        "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
        "ADMIN_KEY": KEY, "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off",
    })
    sys.path.insert(0, str(BOT))
    from app import db
    from app import engine as eng
    from app.main import app
    from app.modules.entry import recovery
    cookie = b""

    async def call(method: str, url: str, ip: str = DESK, body: bytes = b"", kind: str = "application/json",
                   host: bytes = b"127.0.0.1:8088"):
        path, _, query = url.partition("?")
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
                 "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": query.encode(),
                 "root_path": "", "client": (ip, 40000), "server": ("127.0.0.1", 8088),
                 "headers": [(b"host", host), (b"cookie", cookie), (b"content-type", kind.encode()),
                             (b"content-length", str(len(body)).encode())]}
        got = {"status": 0, "headers": {}, "body": b""}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                got["status"] = msg["status"]
                got["headers"] = {k.decode().lower(): v.decode("latin-1") for k, v in msg["headers"]}
            elif msg["type"] == "http.response.body":
                got["body"] += msg.get("body", b"")

        await app(scope, receive, send)
        return got

    def seen(got: dict) -> list:
        h = got["headers"]
        return [got["status"], h.get("content-type", "").split(";")[0], h.get("cache-control", "")]

    async def probes() -> dict:
        nonlocal cookie
        out: dict = {}
        r = await call("POST", "/admin/login", body=urllib.parse.urlencode({"password": KEY, "next": "/admin"}).encode(),
                       kind="application/x-www-form-urlencoded")
        cookie = r["headers"]["set-cookie"].split(";")[0].encode()

        async def post(url: str, data: dict) -> dict:
            return json.loads((await call("POST", url, body=json.dumps(data).encode()))["body"])

        await post("/api/schedule/appointments", {"date": clinic_today().isoformat(), "time": "09:00", "doctor": "d2",
                                                 "service": "consult", "name": "Proba Cache", "phone": "069000098"})
        pid = json.loads((await call("GET", "/api/patients?q=Proba"))["body"])["data"]["rows"][0]["id"]
        appt = json.loads((await call("GET", "/api/doctors/d2"))["body"])["data"]["today"][0]["id"]
        ids = {"pid": pid, "dk": "d2", "appt_id": appt, "form": "257", "key": "acord", "px": 192}
        rs, _ = screen_map.routes()
        for path, kind in sorted({(r["path"], r["kind"]) for r in rs if r["method"] == "GET"}):
            if path == "/admin/logout":      # гасит куку обхода
                continue
            url = re.sub(r"\{(\w+)\}", lambda m: str(ids.get(m.group(1), "1")), path)
            out[path] = {"desk": seen(await call("GET", url)), "lan": seen(await call("GET", url, SECOND)),
                         "kind": kind}
        special = {"чужое имя": await call("GET", "/admin", host=b"x.atacator.example"),
                   "лист на POST": await call("POST", "/admin", host=b"x.atacator.example"),
                   "стили": await call("GET", "/static/css/panel.css")}
        os.environ["DENTART_DEMO"] = "1"
        special["демо за шлюзом"] = await call("GET", "/admin/settings/clinic")
        del os.environ["DENTART_DEMO"]
        recovery.enter()
        special["восстановление"] = await call("GET", "/admin/recover")
        eng.CONFIG_BROKEN = "проба"
        special["битый профиль"] = await call("GET", "/admin")
        return {"routes": out, "special": {k: seen(v) for k, v in special.items()}}

    async def main() -> None:
        async with app.router.lifespan_context(app):
            try:
                got = await probes()
            finally:
                await db.close()
        (base / "out.json").write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")

    asyncio.run(main())


# чьего состояния у обхода нет: «Rețea», «Securitate», шифрование, раздвоение, снимок пародонтограммы, установка PIN;
# «Восстановление» проверено ниже, «Cereri» — в `test_cereri_ecran`, телефоны — в `test_app_phones`. Экран сверх списка — сторож ослеп
AWAY = {"/admin/cereri", "/admin/migration", "/admin/patient/{pid}/parodontograma/print", "/admin/recover",
        "/admin/settings/crypt/sheet", "/admin/settings/lan", "/admin/settings/security", "/admin/settings/telefoane",
        "/admin/setup"}
OWN = {"/google/back", "/google/back/medic"}       # свой заголовок маршрута: на странице код входа Google


def suite_pages(res: Result) -> None:
    """Страница окна — `no-store`: «назад» с отдельного документа отдавало экран прежней версии из кэша."""
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_cache_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
        r = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "pages", str(base)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=180)
        if not res.ok("обход прошёл", r.returncode == 0, f"rc={r.returncode}: {(r.stderr or '')[-1500:]}"):
            return
        got = json.loads((base / "out.json").read_text(encoding="utf-8"))
    finally:
        _rmtree_settled(base)
    routes, special = got["routes"], got["special"]
    html = {p: v for p, v in routes.items() if v["desk"][1] == "text/html"}
    opened = [p for p, v in html.items() if v["desk"][0] == 200]
    res.ok("страницы нашлись", len(opened) > 40 and {"/admin", "/admin/license", "/admin/login", "/admin/settings",
                                                     "/admin/patient/{pid}/fisa043"} <= set(opened), f"{len(opened)}: {opened}")
    res.check("каждая страница карты экранов отвечает страницей, кроме известных",
              {p for p, v in routes.items() if v["kind"] == "HTML"} - set(html), AWAY)
    res.check("страница окну — no-store, и отказ тоже",
              {p: v["desk"] for p, v in html.items() if v["desk"][2] != "no-store"}, {})
    res.check("и страницы посредников: чужое имя, восстановление, битый профиль",
              {k: v for k, v in special.items() if k not in ("стили", "лист на POST", "демо за шлюзом")},
              {"чужое имя": [421, "text/html", "no-store"], "восстановление": [200, "text/html", "no-store"],
               "битый профиль": [503, "text/html", "no-store"]})
    # с запретом «назад» на такой лист — ошибка браузера «повторите отправку формы», а не лист
    res.check("лист ответом на POST — без запрета", special["лист на POST"], [421, "text/html", ""])
    # с запретом браузер не держит документ живым: набранное до «назад» на втором ПК пропадало бы
    res.check("браузеру второго ПК страницы без запрета", {p for p, v in html.items() if v["lan"][2]}, OWN)
    # шлюз демо ходит к копии с 127.0.0.1, а браузер посетителя — чужой
    res.check("посетителю демо страница без запрета", special["демо за шлюзом"], [200, "text/html", ""])
    res.check("файлы, значки, манифест и статика под запрет не попали",
              {p: v["desk"] for p, v in {**routes, "стили": {"desk": special["стили"]}}.items()
               if not p.startswith("/api/") and v["desk"][1] != "text/html" and "no-store" in v["desk"][2]}, {})
    res.check("стили нашлись", special["стили"][:2], [200, "text/css"])


if __name__ == "__main__":
    _worker_pages(sys.argv[2])
