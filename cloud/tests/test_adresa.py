"""Адрес приложения и прочие адреса облака: на каждом своё, новый маршрут закрыт, чужая страница карточек не получит."""
import ast
import json
import re
import sys

from starlette.datastructures import Headers

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import adresa, config, phones  # noqa: E402
from test_catalog import ENV  # noqa: E402
from test_phones import switched  # noqa: E402
from test_routes import SNAPSHOT  # noqa: E402

ZI, CLOUD_HOST, SHORT = "zi.dentpilot.md", "cloud.dentpilot.md", "v.dentpilot.md"
TEL = {"/app/amprenta.js", "/app/cards.js", "/app/cauta.js", "/app/cer.css", "/app/cer.js", "/app/fisa.css", "/app/fisa.js", "/app/inel.js",
       "/app/leaga", "/app/leaga.js", "/app/pin.js", "/app/rez-ui.js", "/app/rezervare", "/app/rezervare.css", "/app/rezervare.js",
       "/app/scrie.css", "/app/scrie.js", "/app/store.js", "/app/sw-zi.js", "/app/tel-ui.js", "/app/tel.css", "/app/tel.js", "/app/zi",
       "/app/zi.css", "/app/zi.js", "/app/zi.webmanifest"}
TEL_API = ("/app/api/link/", "/app/api/phone/", "/app/api/copy/", "/app/api/porunci", "/app/api/half/", "/app/api/chei")
PACIENT = {"/app/cerere.js", "/app/cerere.css", "/app/mea.js", "/app/mea.css", "/app/pacient.js", "/app/pacient.css",
           "/app/proba.js", "/app/vizite.js", "/app/vizite.css"}
BOTH = {"/app/seal.js", "/aplicatie/icon-{key}.png"}


def _paths() -> set[str]:
    return {path for _, path, _ in SNAPSHOT}


def _real(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x1", path)


def _json(r) -> tuple:
    try:
        return r.status, json.loads(r.body)
    except ValueError:
        return r.status, r.body[:60]


def suite_lists(res: Result) -> None:
    """Каждый маршрут облака — на своём адресе; список телефона включающий."""
    phone = {p for p in _paths() if p in TEL or p.startswith(TEL_API)}
    res.ok("якорь: маршруты телефона в снимке есть", TEL <= phone and len(phone) > 20, str(len(phone)))
    res.check("на адресе телефона открыты только его страницы и двери", {p for p in _paths() if adresa.open_at(ZI, _real(p))}, phone | BOTH)
    res.check("на `cloud` телефона нет, остальное на месте", {p for p in _paths() if not adresa.open_at(CLOUD_HOST, _real(p))}, phone)
    own = {f"/app/{p.name}" for p in (CLOUD / "app" / "assets" / "app").iterdir() if p.suffix in (".js", ".css")} - PACIENT
    res.ok("якорь: скрипты телефона в папке есть", TEL - {"/app/zi", "/app/leaga", "/app/rezervare", "/app/zi.webmanifest", "/app/sw-zi.js"} <= own, str(sorted(own)))
    res.check("скрипт из папки — либо пациента, либо открыт на адресе телефона", [p for p in sorted(own) if not adresa.open_at(ZI, p)], [])
    keys = [f"/app/{n}.js" for n in ("inel", "pin", "cards", "porunci", "liber")]
    res.check("скрипты ключей и карточек: на адресе телефона открыты, на `cloud` закрыты", [(adresa.open_at(ZI, p), adresa.open_at(CLOUD_HOST, p)) for p in keys], [(True, False)] * 5)
    new = ["/", "/app", "/app/nou", "/app/zi/x", "/app/api/nou", "/app/api/scan", "/app/api/copy2/cur", "/nou", "/cont", "/admin", "/health", "/v1/app/copy/put", "/app/tel.js.map", "//app/zi"]
    res.check("новый маршрут на адресе телефона закрыт", [p for p in new if adresa.open_at(ZI, p)], [])
    res.check("хост: регистр, порт, точка в конце — тот же адрес", [adresa.open_at(h, "/cont") for h in (ZI.upper(), ZI + ":443", ZI + ".")], [False] * 3)
    res.check("непонятный хост — как `cloud`, без телефона", [(adresa.open_at(h, "/cont"), adresa.open_at(h, "/app/api/copy/cur")) for h in ("", SHORT, "zi.dentpilot.md.evil.md", "[", "10.0.0.5", "zi.dentpilot.md@x")],
              [(True, False)] * 6)
    res.check("перевод строки в конце адреса ворот не обходит", [adresa.open_at(h, p + "\n") for h in (ZI, CLOUD_HOST) for p in ("/app/rezervare", "/app/api/porunci", "/app/api/copy/cur")], [False] * 6)
    res.check("свой компьютер видит всё", [adresa.open_at(h, p) for h in ("127.0.0.1:8000", "localhost") for p in ("/cont", "/app/api/copy/cur")], [True] * 4)


def suite_own(res: Result) -> None:
    """Источник запроса телефона: своя страница — да, соседний поддомен, чужой сайт и молчание — нет."""
    def own(method: str, host: str = ZI, **head) -> bool:
        return adresa.own(method, Headers({"host": host, **{k.replace("_", "-"): v for k, v in head.items()}}))
    home, near = config.TEL_URL, "https://" + CLOUD_HOST
    res.check("запись: только со своей страницы", [own("POST", origin=o) for o in (home, near, "https://evil.example", "null", "", home + ".evil.md", "http://" + ZI)], [True] + [False] * 6)
    res.check("запись без `Origin` — отказ", [own(m) for m in ("POST", "PUT", "DELETE", "OPTIONS")], [False] * 4)
    res.check("чтение: страница кабинета и чужой сайт — отказ", [own("GET", sec_fetch_site=x) for x in ("same-origin", "same-site", "cross-site", "none")], [True, False, False, False])
    res.check("чтение: старый браузер без заголовка — да, с чужим `Origin` — нет", (own("GET"), own("GET", origin=near), own("GET", origin=home)), (True, False, True))
    here = "127.0.0.1:8099"
    res.check("свой компьютер: `Origin` — он сам или нет вовсе", [own("POST", here), own("POST", here, origin="http://" + here), own("POST", here, origin=home), own("POST", here, origin="http://127.0.0.1:1")],
              [True, True, False, False])


def suite_server(res: Result) -> None:
    """Живой сервер под тремя именами."""
    zi, cloud = {"Host": ZI}, {"Host": CLOUD_HOST}
    with switched() as env, Server(env=env) as s:
        c = Client(s.url)
        none = _json(c.get("/nimic"))
        r = c._do("/", None, zi)
        res.check("корень адреса телефона ведёт в приложение", (r.status, r.location), (303, adresa.HOME))
        shut = [c.get(p, zi) for p in ("/cont", "/admin", "/health", "/v1/license?seq=0", "/app", "/proba", "/descarca")]
        res.check("на адресе телефона облака нет — как несуществующий адрес", [_json(r) for r in shut], [none] * len(shut))
        res.check("запрет поисковикам — и на закрытом адресе", {r.headers.get("x-robots-tag", "")[:7] for r in shut}, {"noindex"})
        res.check("на `cloud` страниц и дверей телефона нет", [_json(c.get(p, cloud)) for p in ("/app/leaga", "/app/rezervare", "/app/store.js", "/app/api/porunci", "/app/api/copy/cur")], [none] * 5)
        res.check("на `cloud` прочее на месте, на `zi` — страницы телефона", [c.get(p, h).status for p, h in (("/health", cloud), ("/app", cloud), ("/app/seal.js", cloud), ("/app/leaga", zi), ("/app/seal.js", zi))], [200] * 5)
        ask = lambda **h: _json(c._do("/app/api/copy/get", b'{"tel": "x", "want": []}', {**zi, "Content-Type": "application/json", **h}))      # noqa: E731
        no = phones.refuse("unknown")
        res.check("POST без `Origin` телефону — отказ, с чужим — отказ", [ask(), ask(Origin="https://" + CLOUD_HOST)], [no, no])
        res.check("якорь: POST со своей страницы доходит до двери", ask(Origin=config.TEL_URL)[0], 401)
        res.check("GET со страницы кабинета — отказ", _json(c.get("/app/api/copy/cur?tel=x", {**zi, "Sec-Fetch-Site": "same-site"})), no)
        r = c.get("/app/api/copy/cur?tel=x", {**zi, "Sec-Fetch-Site": "same-origin", "Origin": config.TEL_URL})
        res.check("со своей страницы запрос доходит до двери", _json(r), (401, {"ok": False, "code": "phone_lipsa"}))
        res.check("чужому источнику чтения не разрешаем", [k for k in r.headers if k.startswith("access-control")], [])
    with Server(env=ENV) as s:
        c = Client(s.url)
        gone = [_json(c.get(p, h)) for h in (zi, cloud, None) for p in ("/app/leaga", "/app/api/copy/cur?tel=x")]
        res.check("раздел выключен: телефона нет ни на одном адресе", gone, [none] * 6)


def suite_order(res: Result) -> None:
    """Порядок посредников и единственный источник адреса."""
    tree = ast.parse((CLOUD / "app" / "main.py").read_text(encoding="utf-8"))
    added = [n.args[0].attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "add_middleware"]
    res.check("адрес — выше прочих посредников, ниже запрета поисковикам", added[-2:], ["Adresa", "NoIndex"])


SUITES = [
    ("Адрес телефона: списки", suite_lists),
    ("Адрес телефона: источник запроса", suite_own),
    ("Адрес телефона: живой сервер", suite_server),
    ("Адрес телефона: посредники", suite_order),
]

if __name__ == "__main__":
    from harness import run
    sys.exit(run(SUITES))
