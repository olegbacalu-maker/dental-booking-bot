"""Кабинет клиники на телефоне (pwa.py): значок, окно приложения, вход на телефоне 30 дней с последнего открытия.

Что держит набор:
- шаг схемы 27 переживает повтор, отвязка записи уносит её сессии и подписки каскадом;
- манифест, значки, `sw.js` и «нет сети» — без входа; `sw.js` кэширует одну страницу, «нет сети»;
- голова PWA — на странице входа, в кабинете и на «нет сети»; Google на них не грузится;
- кука кабинета несёт сессию на сервере: старая кука без сессии не пускает, выход и «Deconectează» гасят вход
  на сервере, а не только у себя;
- метка приложения — только телефону или планшету; продлевается только сессия приложения, на 30 дней;
- «Telefoane conectate» — телефоны записей своей клиники, чужой не отключить; у кнопки программы вкладки нет;
- вход в окне приложения на iPhone: код первым, Google — по флагу `pwa.IOS_GOOGLE`.
"""
import hashlib
import hmac
import http.cookiejar
import json
import re
import struct
import sys
import time
from datetime import datetime, timedelta, timezone

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import db as cdb  # noqa: E402
from app import pwa, views  # noqa: E402
from test_branches import BANK_ENV, DIRECTOR, _enter, _register, _sql, _token_of  # noqa: E402
from test_catalog import _switched  # noqa: E402
from test_contlink import _link, _open  # noqa: E402
from test_patient import _on  # noqa: E402

ENV = {**BANK_ENV, "DP_TRIAL_MODE": "auto"}
COOKIE = "dp_cont"
TS = "%Y-%m-%dT%H:%M:%SZ"
ANDROID = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/131.0.0.0 Mobile Safari/537.36")
SAMSUNG = ("Mozilla/5.0 (Linux; Android 14; SM-S921B) AppleWebKit/537.36 (KHTML, like Gecko) "
           "SamsungBrowser/26.0 Chrome/122.0.0.0 Mobile Safari/537.36")
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Version/18.1 Mobile/15E148 Safari/604.1")
MAC = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
       "Version/18.1 Safari/605.1.15")
WINDOWS = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")
OTHER_MAIL = "director@alta.md"
OTHER = dict(name="Clinica Alta", idno="1002600000803", contact_name="Ana Rusu", phone="022123457", consent="1")
APP_TTL = 30 * 24 * 3600


def _cookie_value(c: Client) -> str:
    return next((k.value for k in c.jar if k.name == COOKIE), "")


def _sid(c: Client) -> str:
    """Сессия из куки кабинета: тело `aid|sid`, подпись и срок — с конца."""
    body = _cookie_value(c).rsplit("|", 2)[0]
    return body.split("|")[1] if body.count("|") == 1 else ""


def _signed_exp(c: Client) -> int:
    v = _cookie_value(c)
    return int(v.rsplit("|", 2)[1]) if v.count("|") >= 2 else 0


def _signed(body: str) -> str:
    """Кука кабинета, подписанная секретом сервера прогона (harness: DP_SECRET)."""
    exp = int(time.time()) + 3600
    mac = hmac.new(b"test-secret", f"account|{body}|{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{body}|{exp}|{mac}"


def _put(c: Client, value: str) -> None:
    c.jar.set_cookie(http.cookiejar.Cookie(0, COOKIE, value, None, False, "127.0.0.1", False, False, "/", True,
                                           False, None, False, None, None, {}))


def _copy(s: Server, c: Client) -> Client:
    """Второе окно с той же кукой (копия Safari при установке на iPhone, украденная кука)."""
    twin = Client(s.url)
    _put(twin, _cookie_value(c))
    return twin


def _mark(c: Client, ua: str, touch: int = 0):
    return c.post("/cont/telefon/aplicatie", headers={"User-Agent": ua}, touch=str(touch))


def _session(s: Server, sid: str):
    rows = _sql(s, "SELECT app, label, created_at, seen_at, expires_at FROM cont_sessions WHERE id=?", sid)
    return rows[0] if rows else None


def _ts(v: str) -> datetime:
    return datetime.strptime(v, TS).replace(tzinfo=timezone.utc)


def _when(days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime(TS)


def _sub(s: Server, aid: str, sid: str, tag: str) -> None:
    """Строка подписки уведомлений — как её заведёт часть уведомлений: здесь проверяется, что её уносят."""
    now = _when(0)
    _sql(s, "INSERT INTO push_subs(id, account_id, session_id, endpoint, p256dh, auth, events, created_at, seen_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)", f"ps_{tag}", aid, sid, f"https://fcm.googleapis.com/fcm/send/{tag}",
         "p", "a", "[]", now, now)


def _subs(s: Server) -> list:
    return sorted(r[0] for r in _sql(s, "SELECT id FROM push_subs"))


def _aid(s: Server, mail: str) -> str:
    return _sql(s, "SELECT id FROM accounts WHERE email=?", mail)[0][0]


def _phones_card(page: str) -> str:
    """Карточка «Telefoane conectate» вкладки: карточка уведомлений над ней тоже говорит «acest telefon»."""
    pane = re.search(r"data-pane='telefon'>(.*?)</section>", page, re.S)
    tel = pane.group(1) if pane else ""
    return tel[tel.find("<h2>Telefoane conectate</h2>"):] if "<h2>Telefoane conectate</h2>" in tel else ""


def _ihdr(data: bytes) -> tuple[int, int, int]:
    """(ширина, высота, тип цвета) из IHDR PNG; (0, 0, -1) — не PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return 0, 0, -1
    w, h = struct.unpack(">II", data[16:24])
    return w, h, data[25]


def suite_schema(res: Result) -> None:
    """Шаг 27: три таблицы одним шагом, повтор без ошибки; отвязка записи уносит сессии и подписки."""
    import sqlite3
    con = sqlite3.connect(":memory:")
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("CREATE TABLE schema_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        for step in range(1, cdb.SCHEMA_VERSION + 1):
            cdb.apply_step(con, step)
        res.ok("исходники нашлись: шаг 27 есть, версия схемы не ниже", 27 in cdb.MIGRATIONS and cdb.SCHEMA_VERSION >= 27)
        again = ""
        try:
            cdb.apply_step(con, 27)
        except sqlite3.Error as e:
            again = repr(e)
        res.check("⛔ шаг 27 переживает повтор (оборванный шаг повторяется целиком)", again, "")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        res.ok("cont_sessions, push_subs, push_out — одним шагом", {"cont_sessions", "push_subs", "push_out"} <= tables)
        cols = {r[1] for r in con.execute("PRAGMA table_info(cont_sessions)")}
        res.check("колонки сессии", cols, {"id", "account_id", "app", "label", "created_at", "seen_at", "expires_at"})
        con.execute("INSERT INTO accounts(id, provider, subject, email, name, created_at, last_login_at) "
                    "VALUES('a_1','email','x','a@b.md','','t','t')")
        con.execute("INSERT INTO cont_sessions(id, account_id, app, created_at, seen_at, expires_at) "
                    "VALUES('s_1','a_1',1,'t','t','t')")
        con.execute("INSERT INTO push_subs(id, account_id, session_id, endpoint, p256dh, auth, events, created_at, "
                    "seen_at) VALUES('p_1','a_1','s_1','https://x','p','a','[]','t','t')")
        con.execute("DELETE FROM accounts WHERE id='a_1'")
        left = [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("cont_sessions", "push_subs")]
        res.check("удалённая запись уносит сессии и подписки каскадом", left, [0, 0])
    finally:
        con.close()


def suite_icons(res: Result) -> None:
    """Значки — файлы репозитория: размер из IHDR равен ключу; 180 и maskable без прозрачности."""
    res.ok("исходники нашлись: пять значков", len(pwa.ICONS) == 5 and all((pwa.ASSETS / f).is_file()
                                                                          for f in pwa.ICONS.values()))
    sizes = {k: _ihdr((pwa.ASSETS / f).read_bytes()) for k, f in pwa.ICONS.items()}
    res.check("размеры из IHDR — те, что в ключе",
              {k: v[:2] for k, v in sizes.items()},
              {"32": (32, 32), "180": (180, 180), "192": (192, 192), "512": (512, 512), "maskable-512": (512, 512)})
    res.check("⛔ apple-touch-icon 180 и maskable — тип цвета 2 (RGB): iPhone красит прозрачное чёрным",
              (sizes["180"][2], sizes["maskable-512"][2]), (2, 2))
    res.ok("код QR — адрес кабинета, без данных клиники (файл репозитория, svg без скриптов)",
           (pwa.ASSETS / "qr-cont.svg").is_file() and "<script" not in (pwa.ASSETS / "qr-cont.svg").read_text("utf-8"))


def suite_manifest(res: Result) -> None:
    """Манифест, значки, «нет сети» — без входа; значки только по словарю."""
    with _switched(True) as env, Server(env=env) as s:
        anon = Client(s.url)
        r = anon.get("/manifest.webmanifest")
        m = json.loads(r.body) if r.status == 200 else {}
        res.ok("манифест без входа: application/manifest+json",
               r.status == 200 and r.headers.get("content-type", "").startswith("application/manifest+json"),
               f"{r.status} {r.headers.get('content-type')}")
        res.check("поля манифеста",
                  {k: m.get(k) for k in ("id", "start_url", "scope", "display", "lang", "short_name")},
                  {"id": "/cont", "start_url": "/app", "scope": "/", "display": "standalone", "lang": "ro",
                   "short_name": "DentPilot"})
        res.check("имя приложения", m.get("name"), "DentPilot")
        got = []
        for ic in m.get("icons", []):
            with anon.opener.open(s.url + ic["src"], timeout=30) as f:
                raw, ct = f.read(), f.headers.get("Content-Type")
            w, h, _t = _ihdr(raw)
            got.append((ic["sizes"], ic.get("purpose"), ct, f"{w}x{h}"))
        res.check("значки манифеста: 192, 512 и maskable 512 отдаются PNG своего размера", got,
                  [("192x192", "any", "image/png", "192x192"), ("512x512", "any", "image/png", "512x512"),
                   ("512x512", "maskable", "image/png", "512x512")])
        res.check("значок не из словаря — 404", [anon.get(p).status for p in
                                                ("/aplicatie/icon-64.png", "/aplicatie/icon-..%2Fpwa.py.png",
                                                 "/aplicatie/icon-qr-cont.png")], [404, 404, 404])
        off = anon.get("/aplicatie/fara-internet")
        res.ok("«Fără internet» без входа, слова страницы",
               off.status == 200 and "Fără internet" in off.body and "Încearcă din nou" in off.body
               and "doar cu internet" in off.body, off.body[-600:])
        res.ok("ни данных клиники, ни адреса Google на открытых адресах",
               "googletagmanager" not in r.body + off.body and "google" not in r.body.lower())


def suite_sw(res: Result) -> None:
    """`sw.js`: без кэша браузера, перехват только навигаций /cont и /app, в кэше — одна «нет сети»."""
    with _on():
        sw = pwa.sw_js(views.offline_page())
    calls = re.findall(r"\.(add|addAll|put)\(([^)]*)\)", sw)
    res.ok("исходники нашлись: в sw.js есть обработчики install, activate и fetch",
           all(f'addEventListener("{e}"' in sw for e in ("install", "activate", "fetch")))
    res.check("⛔ в кэш кладётся ОДНО — страница «нет сети» (ноты и формы оплаты в кэш не попадают)",
              calls, [("add", "OFFLINE")])
    res.check("адрес «нет сети»", re.search(r'const OFFLINE = "([^"]+)"', sw).group(1), pwa.OFFLINE_PATH)
    res.check("из адресов в sw.js — только «нет сети», кабинет, общий вход и значок уведомления",
              sorted(set(re.findall(r'"(/[^"]*)"', sw))),
              sorted({pwa.OFFLINE_PATH, "/cont", "/cont/", "/app", "/app/", pwa.ICON_PATH.format(key="192")}))
    res.ok("перехват — только навигации GET", 'r.mode !== "navigate" || r.method !== "GET"' in sw)
    res.ok("правка «нет сети» меняет имя кэша (браузер ставит новую службу)",
           pwa.sw_js("a") != pwa.sw_js("b") and pwa.sw_js("a") == pwa.sw_js("a"))
    res.ok("исходники нашлись: обработчики push и notificationclick, запасной текст",
           all(f'addEventListener("{e}"' in sw for e in ("push", "notificationclick"))
           and 'const FALLBACK = "' in sw)
    _sw_events(res, sw)
    with _switched(True) as env, Server(env=env) as s:
        r = Client(s.url).get("/sw.js")
        res.ok("/sw.js без входа: text/javascript, Cache-Control: no-cache",
               r.status == 200 and r.headers.get("content-type", "").startswith("text/javascript")
               and r.headers.get("cache-control") == "no-cache", repr(r.headers))
        res.check("сервер отдаёт тот же текст", r.body, sw)


# sw.js исполняется в node: подставные self, caches, clients; события push и нажатия — как у браузера
_SW_RUN = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const ORIGIN = "https://cloud.example";
const on = {};
const log = [];
const wins = [];
const self = {
  location: new URL(ORIGIN + "/sw.js"),
  addEventListener: (t, f) => { on[t] = f; },
  skipWaiting: () => Promise.resolve(),
  registration: {showNotification: (title, opt) => {
    const p = new Promise((ok) => setTimeout(ok, 5));
    log.push({show: title, opt: opt, p: p});
    return p;
  }},
  clients: {
    matchAll: (o) => { log.push({match: o}); return Promise.resolve(wins.slice()); },
    openWindow: (u) => { log.push({open: u}); return Promise.resolve(null); },
    claim: () => Promise.resolve(),
  },
};
const caches = {open: () => Promise.resolve({add: () => Promise.resolve()}), keys: () => Promise.resolve([]),
                delete: () => Promise.resolve(true), match: () => Promise.resolve(null)};
new Function("self", "caches", "fetch", src)(self, caches, () => Promise.reject(new Error("offline")));

async function fire(type, e) {
  const waits = [];
  const from = log.length;
  e.waitUntil = (p) => waits.push(p);
  let error = "";
  try { on[type](e); } catch (err) { error = String(err); }
  await Promise.all(waits).catch((err) => { error = String(err); });
  const seen = log.slice(from);
  const shows = seen.filter((x) => x.show !== undefined);
  return {error: error, waits: waits.length, inWait: shows.length > 0 && shows.every((x) => waits.includes(x.p)),
          shows: shows.map((x) => ({title: x.show, body: x.opt.body, tag: x.opt.tag, lang: x.opt.lang,
                                    to: x.opt.data && x.opt.data.navigate})),
          opened: seen.filter((x) => x.open !== undefined).map((x) => x.open)};
}

const data = (text) => ({json: () => JSON.parse(text)});
const dwp = (n) => data(JSON.stringify({web_push: 8030, notification: n}));
(async () => {
  const out = {};
  out.full = await fire("push", {data: dwp({title: "T", body: "B", tag: "invoice.c1", lang: "ro",
                                            navigate: ORIGIN + "/cont?c=c1#plati"})});
  out.notjson = await fire("push", {data: data("{nu e json")});
  out.empty = await fire("push", {data: null});
  out.nonote = await fire("push", {data: data(JSON.stringify({web_push: 8030}))});
  out.badtitle = await fire("push", {data: dwp({title: 7, body: {x: 1}, navigate: ORIGIN + "/cont"})});
  const away = {};
  for (const to of ["https://evil.example/cont", "/admin", "javascript:alert(1)", "//evil.example/cont",
                    ORIGIN + "/contx", "http://cloud.example/cont"]) {
    away[to] = (await fire("push", {data: dwp({title: "T", navigate: to})})).shows.map((x) => x.to);
  }
  out.away = away;
  const close = () => { log.push({closed: 1}); };
  const note = (to) => ({notification: {data: {navigate: to}, close: close}});
  out.clickNone = await fire("notificationclick", note(ORIGIN + "/cont#plati"));
  wins.push({url: "https://evil.example/x", focus: () => { log.push({focus: "evil"}); return Promise.resolve(null); },
             navigate: (u) => { log.push({nav: "evil " + u}); return Promise.resolve(null); }});
  out.clickForeign = await fire("notificationclick", note(ORIGIN + "/cont#sms"));
  const navs = [];
  wins.push({url: ORIGIN + "/cont", focus: function () { return Promise.resolve(this); },
             navigate: (u) => { navs.push(u); return Promise.resolve(null); }});
  out.clickOwn = await fire("notificationclick", note(ORIGIN + "/cont?c=c2#licenta"));
  out.clickOwnTo = navs.slice();
  navs.length = 0;
  out.clickEvil = await fire("notificationclick", note("https://evil.example/cont"));
  out.clickEvilTo = navs.slice();
  out.evilWindow = log.filter((x) => x.nav !== undefined || x.focus !== undefined).length;
  console.log(JSON.stringify(out));
})();
"""


def _sw_events(res: Result, sw: str) -> None:
    """Обработчики push и нажатия в node: показ ВСЕГДА и внутри waitUntil (иначе Chrome показывает своё
    «сайт обновлён в фоне», а Safari за пропущенный показ отзывает подписку), запасной текст, нажатие — только
    в кабинет своего адреса. Без node — красное: молча пропущенная проверка не держит ничего."""
    import os
    import shutil
    import subprocess
    import tempfile
    node = shutil.which("node")
    res.ok("node есть — обработчики sw.js проверяются исполнением", node is not None, "node не найден в PATH")
    if node is None:
        return
    with tempfile.TemporaryDirectory(prefix="dp_sw_") as tmp:
        run, src = os.path.join(tmp, "run.js"), os.path.join(tmp, "sw.js")
        for path, text in ((run, _SW_RUN), (src, sw)):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        p = subprocess.run([node, run, src], capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        res.ok("node исполнил sw.js", False, (p.stdout + p.stderr)[-1500:])
        return
    origin, fallback = "https://cloud.example", re.search(r'const FALLBACK = "([^"]+)"', sw).group(1)
    full = out["full"]
    res.check("push: показ — заголовок, текст, тег, язык и переход из тела",
              (full["error"], full["shows"]),
              ("", [{"title": "T", "body": "B", "tag": "invoice.c1", "lang": "ro",
                     "to": origin + "/cont?c=c1#plati"}]))
    res.ok("⛔ push: показ внутри waitUntil (служба не засыпает до показа)",
           full["waits"] == 1 and full["inWait"], repr(full))
    for key, label, to in (("notjson", "тело не JSON", "/app"), ("empty", "тела нет", "/app"),
                           ("nonote", "без notification", "/app"), ("badtitle", "заголовок не строка", "/cont")):
        got = out[key]
        res.ok(f"push, {label}: всё равно показ, запасной текст, переход {to}",
               got["error"] == "" and got["inWait"] and len(got["shows"]) == 1
               and got["shows"][0]["title"] == fallback and got["shows"][0]["to"] == origin + to
               and isinstance(got["shows"][0]["body"], str), repr(got))
    res.check("push: переход на чужой адрес, вне /cont, javascript: и http — на общий вход",
              out["away"], {k: [origin + "/app"] for k in out["away"]})
    res.ok("нажатие без окна: открыть кабинет по адресу уведомления, внутри waitUntil",
           out["clickNone"]["opened"] == [origin + "/cont#plati"] and out["clickNone"]["waits"] == 1,
           repr(out["clickNone"]))
    res.ok("нажатие при чужом окне: чужое не трогается, открывается кабинет",
           out["clickForeign"]["opened"] == [origin + "/cont#sms"] and out["evilWindow"] == 0,
           repr(out["clickForeign"]))
    res.ok("нажатие при окне кабинета: то же окно, переход по адресу уведомления",
           out["clickOwnTo"] == [origin + "/cont?c=c2#licenta"] and out["clickOwn"]["opened"] == [],
           repr(out))
    res.ok("нажатие: чужой адрес в данных уведомления — общий вход",
           out["clickEvilTo"] == [origin + "/app"], repr(out["clickEvilTo"]))


def suite_head(res: Result) -> None:
    """Голова PWA — на входе, в кабинете и на «нет сети»; Google в кабинете не грузится."""
    want = ("<link rel='manifest' href='/manifest.webmanifest'>", "<meta name='theme-color' content='#0E9F8A'>",
            "<link rel='apple-touch-icon' href='/aplicatie/icon-180.png'>",
            "<meta name='apple-mobile-web-app-title' content='DentPilot'>", "viewport-fit=cover")
    with Server(env=ENV) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        pages = {"вход": Client(s.url).get("/cont/login").body, "кабинет": c.get("/cont").body,
                 "нет сети": Client(s.url).get("/aplicatie/fara-internet").body}
        for name, body in pages.items():
            head = body[:body.find("</head>")]
            res.ok(f"{name}: манифест, значок iPhone, цвет, имя, вырез экрана — в голове",
                   all(w in head for w in want), head[:600])
            res.ok(f"{name}: скрипт классов — в голове, до отрисовки", "js-pwa" in head and "<body" not in head)
            res.ok(f"{name}: Google не грузится", "googletagmanager" not in body)
        res.check("значок вкладки и значок iPhone отдаются",
                  [Client(s.url).get(p).status for p in ("/aplicatie/icon-32.png", "/aplicatie/icon-180.png")],
                  [200, 200])


def suite_page(res: Result) -> None:
    """Вкладка «Telefon», полоса, диалог, строка вместо «Descarcă» на телефоне."""
    with Server(env=ENV) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        home = c.get("/cont").body
        pane = re.search(r"<section class='pane' data-pane='telefon'>(.*?)</section>", home, re.S)
        tel = pane.group(1) if pane else ""
        res.ok("вкладка «Telefon» последней", re.findall(r"data-tab='(\w+)'", home)[-1:] == ["telefon"])
        res.ok("ПК: код QR разметкой и слова «DentPilot pe telefon»",
               "<span class='qr'" in tel and "<svg" in tel and "DentPilot pe telefon:" in tel
               and "Fără Google Play și fără App Store." in tel, tel[:1500])
        res.ok("Android: кнопка установки и строка про меню браузера",
               "data-pwa-install" in tel and "Instalează pe telefon" in tel and "cele trei puncte" in tel)
        res.check("iPhone: четыре шага Safari", len(re.findall(r"<span class='nr'>\d</span>", tel)), 4)
        res.ok("iPhone в другом браузере — из Safari", "aplicația se pune din Safari" in tel)
        res.ok("«Telefoane conectate»: пусто — словами, низ — 30 дней",
               "Telefoane conectate" in tel and "Niciun telefon conectat." in tel
               and "30 de zile de la ultima deschidere" in tel)
        res.ok("полоса над вкладками и диалог «Deconectează»",
               home.index("<div class='pwa-strip'>") < home.index("<div class='tabbed'")
               and "id='dlg-phone'" in home and "Renunță" in home)
        res.ok("кабинет в браузере: метки приложения нет, число на значок — из счётчиков",
               "<html lang='ro' data-app='0' data-badge='0'>" in home, home[:200])
        res.ok("на телефоне вместо установщика — строка, «Descarcă» спрятан классом",
               "<p class='small o-phone'>DentPilot se instalează pe calculatorul clinicii" in home
               and "<a class='btn no-phone' href='/descarca'>" in home
               and "html.pwa-phone .no-phone" in views._PWA_CSS)
        res.ok("слова «Telefonul a fost deconectat.» — ответ успеха", views.cont_text("phone_off")
               == "Telefonul a fost deconectat." and "phone_off" in views._CONT_OK)


def suite_legacy(res: Result) -> None:
    """Кука без сессии на сервере не пускает: её не погасить ни выходом, ни «Deconectează»."""
    with Server(env=ENV) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        aid = _aid(s, DIRECTOR)
        res.ok("исходники нашлись: вход завёл сессию, кука несёт её",
               _sid(c) != "" and _session(s, _sid(c)) is not None and c.get("/cont").status == 200)
        same = Client(s.url)
        _put(same, _signed(f"{aid}|{_sid(c)}"))
        res.ok("подпись прогона сходится с сервером: та же сессия своей подписью пускает",
               same.get("/cont").status == 200)
        old = Client(s.url)
        _put(old, _signed(aid))
        res.check("⛔ кука прежнего вида (без сессии) — на вход", old.get("/cont").location, "/cont/login")
        ghost = Client(s.url)
        _put(ghost, _signed(f"{aid}|nu-exista"))
        res.check("подписанная кука с сессией, которой нет, — на вход", ghost.get("/cont").location, "/cont/login")
        alien = Client(s.url)
        _put(alien, _signed(f"a_x|{_sid(c)}"))
        res.check("сессия чужой записи не подходит", alien.get("/cont").location, "/cont/login")


def suite_sliding(res: Result) -> None:
    """Сессия браузера — 7 дней от входа, не продлевается; приложения — 30 дней с каждого открытия."""
    with Server(env=ENV) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        web = _sid(c)
        row = _session(s, web)
        res.ok("вход: сессия браузера на 7 дней", row is not None and row[0] == 0
               and _ts(row[4]) - _ts(row[2]) == timedelta(days=7), repr(row))
        _sql(s, "UPDATE cont_sessions SET expires_at=? WHERE id=?", _when(1), web)
        before = _session(s, web)[4]
        r = c.get("/cont")
        res.ok("⛔ сессия браузера не продлевается открытием: ни строка, ни кука",
               r.status == 200 and _session(s, web)[4] == before and COOKIE not in r.headers.get("set-cookie", ""),
               repr(r.headers.get("set-cookie")))
        r = _mark(c, ANDROID)
        app = _sid(c)
        row = _session(s, app)
        res.ok("окно приложения на Android: новая сессия app=1, кука на 30 дней",
               r.status == 201 and app != web and row is not None and row[0] == 1
               and f"Max-Age={APP_TTL}" in r.headers.get("set-cookie", ""), repr(r.headers.get("set-cookie")))
        res.ok("прежняя сессия браузера осталась как была (копия кук Safari при установке на iPhone)",
               _session(s, web) is not None and _session(s, web)[0] == 0)
        _sql(s, "UPDATE cont_sessions SET expires_at=?, seen_at=? WHERE id=?", _when(1), _when(-20), app)
        r = c.get("/cont")
        row = _session(s, app)
        left = (_ts(row[4]) - datetime.now(timezone.utc)).total_seconds()
        res.ok("открытие приложения: срок снова 30 дней, «ultima deschidere» — сейчас",
               r.status == 200 and APP_TTL - 120 < left <= APP_TTL and _ts(row[3]) > _ts(_when(-1)), repr(row))
        res.ok("кука продлена тоже — и max-age, и подписанный срок",
               f"Max-Age={APP_TTL}" in r.headers.get("set-cookie", "")
               and _signed_exp(c) > time.time() + APP_TTL - 120, repr(r.headers.get("set-cookie")))
        res.ok("страница в окне приложения помечена", "data-app='1'" in r.body[:200])
        _sql(s, "UPDATE cont_sessions SET expires_at=? WHERE id=?", _when(-1 / 86400), app)
        res.check("31-й день без открытия — снова вход", c.get("/cont").location, "/cont/login")
        _sql(s, "UPDATE cont_sessions SET expires_at=? WHERE id=?", _when(-2), web)
        import sqlite3
        con = sqlite3.connect(s.dir / "cloud.db")
        try:
            n = pwa.purge(con, datetime.now(timezone.utc))
            con.commit()
        finally:
            con.close()
        res.ok("ночная уборка стирает истёкшие сессии", n == 2 and _session(s, app) is None and _session(s, web) is None)


def suite_app_mark(res: Result) -> None:
    """Метка приложения — только телефону или планшету; компьютеру и уже приложению — ничего."""
    res.ok("телефоны и планшеты", pwa.phone_ua(ANDROID) and pwa.phone_ua(IPHONE) and pwa.phone_ua(MAC, touch=5))
    res.ok("компьютер — нет (и Mac без касания)", not pwa.phone_ua(WINDOWS) and not pwa.phone_ua(MAC, touch=0)
           and not pwa.phone_ua(""))
    res.check("подписи телефонов",
              [pwa.label(ANDROID), pwa.label(SAMSUNG), pwa.label(IPHONE), pwa.label(MAC, 5), pwa.label("x")],
              ["Android · Chrome", "Android · Samsung Internet", "iPhone", "iPad", "Telefon"])
    with Server(env=ENV) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        web = _sid(c)
        r = _mark(c, WINDOWS, 10)
        res.ok("⛔ приложение на компьютере Windows — 204, сессия браузера, кука прежняя",
               r.status == 204 and _sid(c) == web
               and _sql(s, "SELECT count(*) FROM cont_sessions WHERE app=1")[0][0] == 0, f"{r.status}")
        r = _mark(c, MAC, 0)
        res.check("Mac без касания — 204", r.status, 204)
        r = _mark(c, MAC, 5)
        res.ok("iPad с видом компьютера (Macintosh + касание) — приложение «iPad»",
               r.status == 201 and _session(s, _sid(c))[:2] == (1, "iPad"))
        app = _sid(c)
        r = _mark(c, IPHONE)
        res.ok("уже приложение — 204, новой сессии нет", r.status == 204 and _sid(c) == app)
        res.check("без входа — 401", _mark(Client(s.url), ANDROID).status, 401)
        res.check("чужой Origin — 403", c.post("/cont/telefon/aplicatie",
                                               headers={"User-Agent": ANDROID, "Origin": "http://evil.example",
                                                        "Host": f"127.0.0.1:{s.port}"}).status, 403)


def suite_logout(res: Result) -> None:
    """«Ieșire» гасит сессию на сервере и подписки этого входа; копия куки больше не пускает."""
    with Server(env=ENV) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        _mark(c, ANDROID)
        aid, sid = _aid(s, DIRECTOR), _sid(c)
        twin = _copy(s, c)
        other = _enter(s, DIRECTOR)
        _sub(s, aid, sid, "own")
        _sub(s, aid, _sid(other), "other")
        res.ok("исходники нашлись: копия куки пускает до выхода", twin.get("/cont").status == 200)
        r = c.post("/cont/iesire")
        res.check("выход — на страницу входа", r.location, "/cont/login?msg=logged_out")
        res.ok("сессия и подписки ЭТОГО входа стёрты, чужие целы",
               _session(s, sid) is None and _subs(s) == ["ps_other"], repr(_subs(s)))
        res.check("⛔ копия куки после выхода — на вход", twin.get("/cont").location, "/cont/login")
        res.check("другой вход той же записи остался", other.get("/cont").status, 200)


def suite_phones(res: Result) -> None:
    """«Telefoane conectate»: телефоны записей своей клиники; «Deconectează» гасит вход и подписки; чужой — 404."""
    with Server(env=ENV) as s:
        pc = _enter(s, DIRECTOR)
        _register(s, pc)
        aid = _aid(s, DIRECTOR)
        droid = _enter(s, DIRECTOR)
        _mark(droid, ANDROID)
        iph = _enter(s, DIRECTOR)
        _mark(iph, IPHONE)
        _sub(s, aid, _sid(droid), "droid")
        _sub(s, aid, _sid(iph), "iph")
        page = pc.get("/cont").body
        tel = _phones_card(page)
        keys = re.findall(r"action='/cont/telefon/([0-9a-f]+)/deconecteaza'", tel)
        res.ok("список: два телефона с метками и почтой, «acest telefon» на ПК нет",
               len(keys) == 2 and "Android · Chrome" in tel and "iPhone" in tel and DIRECTOR in tel
               and "acest telefon" not in tel and "Niciun telefon" not in tel, tel[-2500:])
        res.ok("в странице — не сессия, а её отпечаток",
               _sid(droid) not in page and _sid(iph) not in page)
        own = _phones_card(droid.get("/cont").body)
        res.ok("в окне приложения своя строка помечена «acest telefon» и знает, что она своя",
               "acest telefon" in own and "data-own>" in own)

        outsider = _enter(s, OTHER_MAIL)
        r = outsider.post("/cont/inregistrare", **OTHER)
        res.ok("вторая клиника заведена другим ящиком", r.status == 303, f"{r.status} {r.location}")
        r = outsider.post(f"/cont/telefon/{keys[0]}/deconecteaza")
        res.ok("⛔ телефон чужой клиники не отключить — 404, вход цел",
               r.status == 404 and droid.get("/cont").status == 200 and iph.get("/cont").status == 200, f"{r.status}")
        res.check("неизвестный телефон — 404", pc.post("/cont/telefon/" + "0" * 20 + "/deconecteaza").status, 404)

        ikey = next(k for k in keys if k == hashlib.sha256(_sid(iph).encode()).hexdigest()[:20])
        r = pc.post(f"/cont/telefon/{ikey}/deconecteaza")
        res.ok("чужой телефон своей клиники: назад во вкладку словами «deconectat»",
               r.status == 303 and r.location == "/cont?msg=phone_off#telefon", f"{r.status} {r.location}")
        res.ok("его сессия и подписки стёрты, вход на нём — снова вход",
               iph.get("/cont").location == "/cont/login" and _subs(s) == ["ps_droid"], repr(_subs(s)))
        res.ok("ПК и второй телефон на месте", pc.get("/cont").status == 200 and droid.get("/cont").status == 200)

        dkey = hashlib.sha256(_sid(droid).encode()).hexdigest()[:20]
        r = droid.post(f"/cont/telefon/{dkey}/deconecteaza")
        res.ok("свой телефон: на вход словами «Telefonul a fost deconectat», кука снята",
               r.status == 303 and r.location == "/cont/login?msg=phone_off" and _cookie_value(droid) == ""
               and _subs(s) == [], f"{r.status} {r.location} {_subs(s)}")
        res.ok("страница входа говорит это словами",
               "Telefonul a fost deconectat." in droid.get("/cont/login?msg=phone_off").body)


def suite_detach(res: Result) -> None:
    """Отвязка записи из админки уносит её телефоны и подписки."""
    with Server(env=ENV) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        _mark(c, ANDROID)
        aid = _aid(s, DIRECTOR)
        _sub(s, aid, _sid(c), "x")
        admin = Client(s.url).login()
        r = admin.post(f"/admin/accounts/{aid}/detach")
        res.check("отвязка прошла", r.status, 303)
        res.check("сессий и подписок записи нет",
                  (_sql(s, "SELECT count(*) FROM cont_sessions")[0][0], _subs(s)), (0, []))
        res.check("телефон — на вход", c.get("/cont").location, "/cont/login")


def suite_program(res: Result) -> None:
    """Вход кнопкой программы — без приложения: ни вкладки, ни полосы, ни маршрутов /cont/telefon."""
    with Server(env={**ENV, "DP_SMS_OFFERED": "1", "DP_SMSMD_TOKEN": "t"}) as s:
        c = _enter(s, DIRECTOR)
        main = _register(s, c)
        _r, url = _link(Client(s.url), _token_of(s, main))
        b = Client(s.url)
        r = _open(b, url)
        res.ok("исходники нашлись: вошли кнопкой программы", r.status == 303 and b.get("/cont").status == 200)
        home = b.get("/cont").body
        res.ok("ни вкладки «Telefon», ни полосы, ни диалога, ни метки приложения",
               "data-tab='telefon'" not in home and "<div class='pwa-strip'>" not in home and "id='dlg-phone'" not in home
               and "data-app=" not in home[:300])
        r = _mark(b, ANDROID)
        res.ok("⛔ метка приложения закрыта посредником — «doar această clinică»",
               r.status == 303 and r.location.endswith("cont_program_only")
               and _sql(s, "SELECT count(*) FROM cont_sessions WHERE app=1")[0][0] == 0, f"{r.status} {r.location}")


def suite_login_ios(res: Result) -> None:
    """Вход в окне приложения на iPhone: код первым, Google ниже со строкой; флаг убирает Google."""
    page = views.cont_login_page()
    css = views._PWA_CSS
    res.ok("исходники нашлись: вход с Google и кодом", "Continuați cu Google" in page and "l-email" in page)
    res.ok("код на e-mail первым — порядком CSS у окна приложения на iPhone",
           "<div class='entry'>" in page and "html.pwa-ios.pwa-app .entry .e-mail{order:-1" in css
           and "html.pwa-ios.pwa-app .entry .e-or" in css)
    res.ok("строка «cel mai sigur» — только в окне приложения на iPhone",
           "class='only o-ios-app note'" in page and "cel mai sigur" in page and "html.pwa-ios.pwa-app .o-ios-app" in css)

    def lead(html: str, cls: str) -> str:
        m = re.search(rf"<span class='{cls}'>([^<]*)</span>", html)
        return m.group(1) if m else ""

    ios, web = lead(page, "only o-ios-app"), lead(page, "not-ios-app")
    res.ok("подзаголовок в окне приложения на iPhone называет код первым, в браузере — Google первым",
           0 <= ios.find("cod primit pe e-mail") < ios.find("Google")
           and 0 <= web.find("Google") < web.find("cod primit pe e-mail")
           and "html.pwa-ios.pwa-app .not-ios-app{display:none}" in css, f"{ios!r} {web!r}")
    was = pwa.IOS_GOOGLE
    try:
        pwa.IOS_GOOGLE = False
        off = views.cont_login_page()
    finally:
        pwa.IOS_GOOGLE = was
    res.ok("флаг выключен: кнопка Google в окне iPhone скрыта, строки о Google нет",
           "<div class='entry no-ios-g'>" in off and "cel mai sigur" not in off
           and "html.pwa-ios.pwa-app .entry.no-ios-g .e-g" in css)
    res.ok("флаг выключен: подзаголовок в окне iPhone — только код",
           "cod primit pe e-mail" in lead(off, "only o-ios-app") and "Google" not in lead(off, "only o-ios-app"),
           lead(off, "only o-ios-app"))
    res.ok("Google не настроен — строки о Google нет", "cel mai sigur" not in views.cont_login_page(enabled=False))


SUITES = [
    ("Телефон: шаг схемы 27 — повтор и каскад", suite_schema),
    ("Телефон: значки — размеры и без прозрачности", suite_icons),
    ("Телефон: манифест, значки и «нет сети» без входа", suite_manifest),
    ("Телефон: sw.js кэширует только «нет сети»", suite_sw),
    ("Телефон: голова PWA на входе, в кабинете и «нет сети»", suite_head),
    ("Телефон: вкладка Telefon, полоса, строка вместо установщика", suite_page),
    ("Телефон: кука без сессии на сервере не пускает", suite_legacy),
    ("Телефон: вход 7 дней в браузере, 30 дней с открытия в приложении", suite_sliding),
    ("Телефон: метка приложения — только телефону и планшету", suite_app_mark),
    ("Телефон: «Ieșire» гасит вход на сервере и подписки", suite_logout),
    ("Телефон: «Telefoane conectate» и «Deconectează»", suite_phones),
    ("Телефон: отвязка записи уносит телефоны", suite_detach),
    ("Телефон: у кнопки программы приложения нет", suite_program),
    ("Телефон: вход в окне iPhone — код первым", suite_login_ios),
]
