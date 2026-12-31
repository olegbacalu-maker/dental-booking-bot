"""Телефон сотрудника: страница, манифест, `sw-zi.js` и скрипты, исполненные в node с настоящей криптографией."""
import json
import re
import sys
from urllib.parse import urljoin

from harness import CLOUD, ROOT, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import adresa, catalog_page, config, pwa, tel_page, tel_pwa, tel_text, views  # noqa: E402
from test_branches import DIRECTOR, _enter, _register, _sql  # noqa: E402
from test_catalog import _switched  # noqa: E402
from test_patient import _node  # noqa: E402
from test_phones import KINDS, K1, _post, _prog, link_http, on, optiune_srv, switched  # noqa: E402

PAGES = (tel_page.HOME, tel_page.LEAGA)
SCRIPTS = (tel_page.TEL_JS, *tel_page.JS.values())
ZI = {"Host": "zi.dentpilot.md"}
LINK = json.loads((ROOT / "tests" / "fixtures" / "app_wire.json").read_text(encoding="utf-8"))


def _src(path: str) -> str:
    return catalog_page.asset(path).decode("utf-8")


def _page_data(html: str) -> dict:
    """`data-*` страницы: из них скрипт берёт слова и адреса."""
    import html as h
    return {k: h.unescape(v) for k, v in re.findall(r"data-(\w+)='([^']*)'", re.search(r"<body[^>]*>", html).group(0))}


def suite_pages(res: Result) -> None:
    """Страница: политика, каждый файл открыт на адресе телефона, ни разметки из строк, ни имени в адресе."""
    with switched() as env, Server(env=env, log_level="info") as s:
        anon = Client(s.url)
        got = {p: anon.get(p, ZI) for p in PAGES}
        r = got[tel_page.HOME]
        csp = {k: v for k, _, v in (x.strip().partition(" ") for x in r.headers.get("content-security-policy", "").split(";"))}
        res.check("подключение и работа — одна страница", (r.status, r.body == got[tel_page.LEAGA].body), (200, True))
        res.check("политика: только свои файлы, никакой строки в разметке", csp,
                  {"default-src": "'none'", **dict.fromkeys(("script-src", "style-src", "img-src", "connect-src", "manifest-src", "worker-src"), "'self'"),
                   **dict.fromkeys(("form-action", "base-uri", "frame-ancestors"), "'none'")})
        res.check("строковых скриптов и стилей нет, в кеш не ложится, куки не ставит",
                  (re.findall(r"<script(?![^>]*src=)|<style|\sstyle=|\son\w+=", r.body), r.headers.get("cache-control"), r.headers.get("set-cookie")), ([], "no-store", None))
        res.check("манифест и значок страницы — свои", re.findall(r"rel='manifest' href='([^']+)'", r.body), [tel_page.MANIFEST_PATH])
        urls = {u for u in re.findall(r"'(/[^' ]+\?v=[^']+)'", r.body)}
        res.ok("якорь: файлы страницы нашлись", len(urls) >= 18, str(len(urls)))
        files = {u: anon.get(u, ZI) for u in urls}
        res.check("каждый файл страницы открывается на адресе телефона и хранится вечно",
                  [u for u, f in files.items() if (f.status, "immutable" in f.headers.get("cache-control", "")) != (200, True)], [])
        res.check("манифест и sw-zi.js — без долгого кеша", [(f.status, f.headers.get("cache-control")) for f in (anon.get(p, ZI) for p in (tel_page.MANIFEST_PATH, tel_page.SW_PATH))], [(200, "no-cache")] * 2)
        res.check("значок ведёт на страницу телефона, а манифеста и дверей кабинета на его адресе нет",
                  [json.loads(anon.get(tel_page.MANIFEST_PATH, ZI).body)["start_url"], *(anon.get(p, ZI).status for p in ("/app/zi", pwa.MANIFEST_PATH, "/cont", "/app"))], ["/app/zi", 200, 404, 404, 404])
        res.check("на `cloud` страницы телефона нет", [anon.get(p, {"Host": "cloud.dentpilot.md"}).status for p in PAGES], [404, 404])
        icon = pwa.ICON_PATH.format(key="192")
        res.check("значок открыт на адресе телефона", anon.get(icon, ZI).status, 200)
        res.check("прежнего экрана брони нет", [anon.get(p, ZI).status for p in ("/app/rezervare", "/app/rezervare.js", "/app/rez-ui.js")], [404] * 3)
    js = {p: _src(p) for p in SCRIPTS}
    res.check("ни одной разметки из строк", [p for p, t in js.items() if re.search(r"innerHTML|outerHTML|insertAdjacent|document\.write|eval\(|new Function", t)], [])
    res.check("в адрес страницы и в историю пациент не попадает", {m for t in js.values() for m in re.findall(r"(?:push|replace)State\(([^;]*?)\);", t)},
              {'null, "", location.pathname', 'null, "", D.home', 'null, ""'})
    res.check("в адресах запросов — только номер телефона и номер ключей", {m for t in js.values() for m in re.findall(r"\b(?:ask|api|request)\((?!\"[^\"]*\"[,)])([`\"][^,;]*)", t)},
              {"`chei?tel=${encodeURIComponent(p.id)}&have=${seen}`)", '"copy/cur?tel=" + encodeURIComponent(p.id))', '"link/" + path', '"/app/api/" + path', '"porunci-" + p.id'})
    res.check("в журнал браузера — только имя ошибки", {m for t in js.values() for m in re.findall(r"console\.\w+\(([^;]*?)\);", t)}, {"e.name", 'e.name, e.code || ""'})
    res.check("открытое в память браузера не пишет никто, кроме store.js", [p for p, t in js.items() if re.search(r"localStorage|sessionStorage|indexedDB|caches\b|document\.cookie", t)], ["/app/store.js"])


def suite_words(res: Result) -> None:
    """Каждый ключ словаря, который зовёт скрипт, есть; каждый код отказа назван."""
    src = {p: _src(p) for p in SCRIPTS}
    asked = {(p, a or b) for p, t in src.items() for a, b in re.findall(r"\b(?:ctx\.t|T|t)\.([A-Z]\d+|dosar)\b|\b(?:ctx\.t|T|t)\[\"([^\"]+)\"\]", t)}
    tel = src[tel_page.TEL_JS]
    asked |= {("таблицы tel.js", k) for block in re.findall(r"const (?:WIPE|SHUT|BAND|STATE|NAV) = (.*?);\n", tel, re.S) for k in re.findall(r"\"([A-Z]\d+(?:/\d)?)\"", block)}
    asked |= {("leaga.js", k) for k in re.findall(r"\"([A-Z]\d+)\"", re.search(r"const WORDS = (.*?);", src["/app/leaga.js"])[1])}
    res.ok("якорь: ключи нашлись", len(asked) > 90, str(len(asked)))
    res.check("у каждого ключа есть слово", sorted({k for _, k in asked if k not in tel_text.T}), [])
    res.check("пустых слов нет", [k for k, v in tel_text.T.items() if not v.strip() or v != v.strip()], [])
    res.check("в словах нет ни стрелок, ни эмодзи", [k for k, v in tel_text.T.items() if re.search(r"[\u2190-\u21ff\u2300-\u27bf\U0001f000-\U0001ffff]", v)], [])
    icons = {i for t in src.values() for i in re.findall(r"\b(?:icon|warn|item)\(\"(\w+)\"|\bbig\(\"\w\", \"(\w+)\"", t) for i in i if i} | {"day", "search", "plus", "dots", "x", "lock"}
    res.check("у каждого значка есть рисунок", sorted(icons - set(tel_page._ICONS)), [])


def suite_home(res: Result) -> None:
    """`/app` по кукам: кабинет, телефон брони, прочие; плитка кабинета — у телефона этой клиники и у чужого."""
    with switched() as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        optiune_srv(s)
        _sql(s, "UPDATE clinics SET renew_token='tok-c1'")
        anon, tel = Client(s.url), Client(s.url)
        _post(anon, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        tile = lambda page: re.findall(r"<a class='rez-tile[^']*' href='([^']*)'", page)      # noqa: E731
        res.check("плитка ведёт на адрес телефона", tile(c.get("/cont").body), [config.TEL_URL])
        link_http(anon, tel)
        go = lambda cl: ((r := cl.get("/app")).status, r.location)      # noqa: E731
        res.check("/app: чужой и телефон сотрудника — экран пациента, кабинет — кабинет", (go(anon), go(tel), go(c)), ((200, ""), (200, ""), (303, "/cont")))
        res.ok("/app без кук о телефоне сотрудника молчит", anon.get("/app").body == catalog_page.welcome() and config.TEL_URL not in catalog_page.welcome())
        for lang, word in (("", "Leagă telefonul cu codul din program"), ("?lang=ru", "Подключите телефон кодом из программы")):
            login = anon.get("/cont/login" + lang).body
            line = re.search(r"<p class='rez-in[^>]*>.*?</p>", login)
            res.check(f"вход кабинета{lang}: код — одной строкой, ниже обоих входов", (login.count(config.TEL_URL), line is not None and word in line.group(0),
                      max(login.find("/auth/google"), login.find("/cont/login/email")) < (line.start() if line else 0)), (1, True, True))
        page = c.get("/cont").body
        res.ok("плитка стоит над вкладками", 0 < page.find("class='rez-tile") < page.find("class='ctabs'"))
    with on():
        res.ok("iPhone закрыт — строка кода на нём скрыта", "no-ios" in views._rez_entry("ro") and "html.pwa-ios .rez-in.no-ios{display:none}" in views._REZ_CSS)
        res.ok("iPhone закрыт — плитка на нём скрыта", "no-ios" in views._rez_tile() and "html.pwa-ios .rez-tile.no-ios," in views._REZ_CSS)
    with on(ios=True):
        res.ok("iPhone открыт — плитка и строка кода видны", "no-ios" not in views._rez_tile() + views._rez_entry("ro"))


_DOM = r"""
const WORD = /^([a-z0-9]*)((?:[#.][\w-]+)*)$/i;
class Node { constructor(t) { this.t = t; } get textContent() { return this.t; } set textContent(v) { this.t = v; } }
export class El {
  constructor(tag) { this.tag = tag; this.a = {}; this.kids = []; this.on = {}; this.style = {}; this.parentElement = null; this.scrollTop = this.scrollLeft = 0;
    this.offsetLeft = this.offsetWidth = this.clientWidth = 0; this.dataset = new Proxy({}, { get: (_, k) => this.a["data-" + k], set: (_, k, v) => { this.a["data-" + k] = String(v); return true; } }); }
  get id() { return this.a.id || ""; } get disabled() { return "disabled" in this.a; } set disabled(v) { v ? this.a.disabled = "" : delete this.a.disabled; }
  get value() { return this.v ?? this.a.value ?? ""; } set value(v) { this.v = v; }
  get firstChild() { return this.kids[0] || null; }
  setAttribute(k, v) { this.a[k] = String(v); } setAttributeNS(_, k, v) { this.a[k] = String(v); } getAttribute(k) { return this.a[k] ?? null; }
  addEventListener(t, f) { (this.on[t] ||= []).push(f); }
  append(...k) { for (const x of k) { const n = x instanceof El ? x : new Node(String(x)); n.parentElement = this; this.kids.push(n); } }
  replaceChildren(...k) { this.kids = []; this.append(...k); }
  remove() { const p = this.parentElement; if (p) p.kids = p.kids.filter((x) => x !== this); }
  get textContent() { return this.kids.map((k) => k.textContent).join(" "); } set textContent(v) { this.kids = [new Node(v)]; }
  // разметка из строки — как в браузере: метка становится узлом, а не текстом
  set innerHTML(v) { this.kids = []; this.insertAdjacentHTML("beforeend", v); }
  insertAdjacentHTML(_, v) { for (const x of String(v).match(/<[^>]*>|[^<]+/g) || []) x[0] !== "<" ? this.append(x) : /^<\w/.test(x) && this.append(new El(/^<(\w+)/.exec(x)[1])); }
  getBoundingClientRect() { return { top: 0, left: 0, width: 0, height: 0 }; }
  focus() { document.activeElement = this; } scrollIntoView() {} showModal() { this.a.open = ""; } close() { this.fire("close"); }
  fire(t, e = {}) { return Promise.all((this.on[t] || []).map((f) => f({ target: this, preventDefault() {}, ...e }))); }
  requestSubmit() { return this.fire("submit"); }
  *walk() { for (const k of this.kids) if (k instanceof El) { yield k; yield* k.walk(); } }
  is(one) { const [, tag, rest] = WORD.exec(one); return (!tag || tag === this.tag) && (rest.match(/[#.][\w-]+/g) || []).every((r) => r[0] === "#" ? this.id === r.slice(1) : (this.a.class || "").split(" ").includes(r.slice(1))); }
  matches(path) { const p = path.trim().split(/\s+/); if (!this.is(p.pop())) return false;
    for (let up = this.parentElement; p.length && up; up = up.parentElement) if (up.is(p.at(-1))) p.pop();
    return !p.length; }
  querySelectorAll(sel) { return [...this.walk()].filter((e) => sel.split(",").some((s) => e.matches(s))); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
export function dom(data, hash = "") {
  const body = new El("body"), app = new El("div");
  app.a.id = "app"; body.append(app); Object.assign(body.dataset, data);
  const doc = globalThis.document = { body, documentElement: new El("html"), activeElement: null, visibilityState: "visible", addEventListener() {}, createElement: (t) => new El(t),
    createElementNS: (_, t) => new El(t), getElementById: (id) => body.querySelector("#" + id), querySelector: (s) => body.querySelector(s), querySelectorAll: (s) => body.querySelectorAll(s) };
  globalThis.window = globalThis; globalThis.addEventListener = () => {}; globalThis.scrollTo = () => {};
  globalThis.getComputedStyle = () => ({ fontSize: "16px" }); globalThis.matchMedia = () => ({ matches: false });
  globalThis.location = { hash, pathname: "/app/pagina", went: [], replace(u) { this.went.push(u); }, assign(u) { this.went.push(u); }, reload() {} };
  globalThis.history = { state: null, length: 1, log: [], pushState(s, _, u) { this.state = s; this.log.push(u ?? null); }, replaceState(s, _, u) { this.log.push(u); location.hash = ""; }, back() {} };
  return doc;
}
export const mem = () => { const all = {}; return { KEEP_SNAP: 3 * 864e5, dump: all,
  all: async (s) => structuredClone(Object.values(all[s] || {})), get: async (s, k) => structuredClone(all[s]?.[k]),
  put: async (s, r) => { (all[s] ||= {})[r.id ?? r.k ?? r.lid ?? r.phone] = structuredClone(r); }, del: async (s, k) => { delete all[s]?.[k]; },
  works: async () => true, sweep: async () => {}, forget: async (id) => { delete all.phones[id]; }, link: async (r) => { (all.phones ||= {})[r.id] = r; } }; };
export const idle = async (n = 60) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };
"""

_SW_RUN = r"""
const src = require("fs").readFileSync("sw.js", "utf8"), O = "https://zi.example", on = {}, shown = [], put = [], gone = [], out = {};
const self = { location: new URL(O + "/app/sw-zi.js"), addEventListener: (t, f) => { on[t] = f; }, skipWaiting() {}, clients: { claim() {} }, registration: { showNotification: (t, o) => { shown.push([t, o.data.navigate, o.body]); return Promise.resolve(); } } };
const caches = { open: async (n) => ({ addAll: async (l) => { put.push(n, l); } }), keys: async () => ["dp-zi-vechi", "dp-1", put[0]], delete: async (n) => { gone.push(n); }, match: async (r) => "cache:" + (r.url || r) };
let net = "ok"; const fetch1 = () => (net === "ok" ? Promise.resolve("net") : net === "cade" ? Promise.resolve({ status: 502 }) : net === "tace" ? new Promise(() => {}) : Promise.reject(new Error("offline")));
new Function("self", "caches", "fetch", "setTimeout", src)(self, caches, fetch1, (f) => setTimeout(f, 5));
(async () => {
  await new Promise((r) => on.install({ waitUntil: (p) => p.then(r) })); await new Promise((r) => on.activate({ waitUntil: (p) => p.then(r) }));
  out.files = put[1]; out.gone = gone;
  const ask = async (p, mode = "navigate", method = "GET") => { let got = null; on.fetch({ request: { mode, method, url: O + p }, respondWith: (r) => { got = r; } }); return got && await got; };
  for (const n of ["ok", "tace", "nu", "cade"]) { net = n; out[n] = [await ask("/app/zi"), await ask("/app/leaga")]; }
  out.other = []; for (const [p, mode, method] of [["/app/api/copy/cur?tel=x", "cors"], ["/app/api/half/open", "cors", "POST"], ["/app/rezervare"], ["/cont"], ["/app/tel.js?v=altul", "no-cors"], ["https://x/"]]) out.other.push(await ask(p, mode, method));
  out.asset = await ask(put[1][1], "no-cors") === "cache:" + O + put[1][1];
  for (const d of ['{"notification":{"title":"T","body":"B","navigate":"/app/zi"}}', '{"notification":{"title":7,"navigate":"https://evil.example/app/zi"}}', "x"]) on.push({ data: { json: () => JSON.parse(d) }, waitUntil() {} });
  out.shown = shown; console.log(JSON.stringify(out));
})();
"""


def suite_icon(res: Result) -> None:
    """Свой значок: манифест, оболочка без сети, чужие запросы не тронуты; у кабинета — ничего нового."""
    m = json.loads(tel_pwa.manifest_json())
    res.check("манифест — свой, не кабинета", (m["id"], m["start_url"], m["scope"], m["short_name"], m["display"]), ("/app/zi", "/app/zi", "/app/", "Ziua", "standalone"))
    zi, cab = "https://zi.dentpilot.md", "https://cloud.dentpilot.md"
    res.ok("оба значка на одном телефоне: у каждого свой адрес, чужого в своей области нет", urljoin(zi, m["id"]) != urljoin(cab, pwa.MANIFEST["id"])
           and urljoin(zi, m["start_url"]).startswith(urljoin(zi, m["scope"])) and not urljoin(zi, m["start_url"]).startswith(urljoin(cab, pwa.MANIFEST["scope"])))
    res.check("манифест кабинета не тронут", (pwa.MANIFEST["id"], pwa.MANIFEST["start_url"]), ("/cont", "/cont"))
    sw = tel_pwa.sw_js()
    out = _node(res, _SW_RUN, {"sw.js": sw})
    if out is None:
        return
    home = tel_page.HOME
    res.check("впрок — страница и каждый файл", out["files"], [home, *tel_page.assets()])
    res.check("прежний кеш телефона снят, чужой цел", out["gone"], ["dp-zi-vechi"])
    res.check("сеть есть — с сервера; молчит, нет её или ответил прокси — своя", [out[k] for k in ("ok", "tace", "nu", "cade")], [["net"] * 2, *[["cache:" + home] * 2] * 3])
    res.check("двери, другие страницы и другой отпечаток — мимо", out["other"], [None] * 6)
    res.ok("файл по своему отпечатку — из кеша", out["asset"])
    res.check("уведомление: чужой адрес — на свою страницу, мусор не роняет", out["shown"],
              [["T", "https://zi.example/app/zi", "B"], [tel_text.T["Z20/2"], "https://zi.example/app/zi", ""], [tel_text.T["Z20/2"], "https://zi.example/app/zi", ""]])
    old = tel_text.T["Z13"]
    try:
        tel_text.T["Z13"] = old + "!"
        res.ok("правка слова меняет sw-zi.js — телефон заберёт новую страницу", tel_pwa.sw_js() != sw)
    finally:
        tel_text.T["Z13"] = old


def suite_off(res: Result) -> None:
    """Выключено: страниц и файлов телефона нет ни на одном адресе, вход и кабинет о нём не знают."""
    res.check("плитки нет", views._rez_tile(), "")
    with _switched(True) as env, Server(env=env) as s:
        anon = Client(s.url)
        paths = (*PAGES, tel_page.MANIFEST_PATH, tel_page.SW_PATH, *tel_page.FILES)
        res.check("страниц и файлов нет", [p for p in paths if anon.get(p).status != 404 or anon.get(p, ZI).status != 404], [])
        res.check("seal.js пациента на месте", anon.get(catalog_page.SEAL_JS).status, 200)
        res.ok("/app — прежний экран", anon.get("/app").body == catalog_page.welcome() and config.TEL_URL not in catalog_page.welcome())
        res.check("вход кабинета о коде не знает", [w for w in ("rez-in", config.TEL_URL, "codul din program") if w in anon.get("/cont/login").body], [])
        c = _enter(s, DIRECTOR)
        _register(s, c)
        body = c.get("/cont").body
        res.check("в кабинете ни плитки, ни её стилей", [w for w in ("rez-tile", config.TEL_URL) if w in body], [])
    res.check("адрес телефона знает каждый файл страницы", [p for p in tel_page.FILES if p not in adresa.PAGES], [])
    res.ok("«Banii» ведут в кабинет, а не в приложение", f"data-cont='{config.BASE_URL}/cont'" in tel_page.page())


_IDB = r"""
// IndexedDB в памяти: ровно то, что зовёт store.js. `dump` — весь диск телефона, `writes` — журнал записей.
export const disk = new Map(), writes = [];
/** Базы закрытых страниц: ответов им больше нет. */
export const closed = new Set();
export const rules = { fail: "" };
const later = (req, make) => { queueMicrotask(() => { try { req.result = make(); req.onsuccess?.(); } catch (e) { req.error = e; req.onerror?.(); } }); return req; };
class Store {
  constructor(tx, db, name, s) { Object.assign(this, { tx, db, name, s }); }
  run(make) { this.tx.open += 1; if (closed.has(this.db)) return {}; const req = later({}, make), t = this.tx; queueMicrotask(() => setImmediate(() => { t.open -= 1; t.check(); })); return req; }
  getAll() { return this.run(() => structuredClone([...this.s.rows.values()])); }
  get(k) { return this.run(() => structuredClone(this.s.rows.get(k))); }
  put(row) { const copy = structuredClone(row);
    return this.run(() => { if (rules.fail && this.db.includes(rules.fail)) throw new Error("quota"); writes.push([this.db, this.name, copy[this.s.key], this.tx.n]); this.s.rows.set(copy[this.s.key], copy); }); }
  delete(k) { return this.run(() => { writes.push([this.db, this.name, k, this.tx.n, "del"]); this.s.rows.delete(k); }); }
  clear() { return this.run(() => { this.s.rows.clear(); }); }
}
let txs = 0;
class Tx {
  constructor(db, stores) { this.db = db; this.open = 0; this.n = ++txs; this.over = false; this.list = [].concat(stores); setImmediate(() => this.check()); }
  objectStore(name) { return new Store(this, this.db, name, closed.has(this.db) ? null : disk.get(this.db).get(name)); }
  check() { if (this.over || this.open) return; setImmediate(() => { if (this.over || this.open) return; this.over = true; this.oncomplete?.(); }); }
}
globalThis.indexedDB = {
  open(name) {
    const fresh = !disk.has(name), req = {};
    if (fresh) disk.set(name, new Map());
    const db = { createObjectStore: (s, { keyPath }) => disk.get(name).set(s, { key: keyPath, rows: new Map() }), transaction: (s) => new Tx(name, s), close() {} };
    queueMicrotask(() => { req.result = db; if (fresh) req.onupgradeneeded?.(); req.onsuccess?.(); });
    return req;
  },
  deleteDatabase(name) { const req = {}; queueMicrotask(() => { disk.delete(name); req.onsuccess?.(); }); return req; },
};
/** Всё, что лежит на диске, одной строкой: искать открытый текст. */
export const text = (skip = []) => JSON.stringify([...disk].map(([n, stores]) => [n, [...stores].map(([s, { rows }]) => [s, [...rows.values()]])]),
  (k, v) => (skip.includes(k) ? undefined : v instanceof CryptoKey ? { ключ: v.type, extractable: v.extractable } : v instanceof ArrayBuffer || ArrayBuffer.isView(v) ? Buffer.from(v.buffer || v).toString("base64") : v));
export const rows = (db, s) => [...(disk.get(db)?.get(s)?.rows.values() || [])];
"""

_CLINIC = r"""
// Клиника и облако вместе: карточки шифруются средствами node:crypto, не кодом телефона.
import { createCipheriv, createHmac, hkdfSync, randomBytes } from "node:crypto";
import { deflateSync } from "node:zlib";
const u = (b) => Buffer.from(b).toString("base64url");
export const parti = (...p) => Buffer.concat(p.flatMap((x) => { const r = Buffer.from(String(x)), n = Buffer.alloc(2); n.writeUInt16BE(r.length); return [n, r]; }));
const CARD = "DentPilot card v1";
export function key(n, g) {
  const k = randomBytes(16), sub = (what, size) => Buffer.from(hkdfSync("sha256", k, Buffer.alloc(0), parti(CARD, what), size)), ki = sub("numar", 32);
  return { n, g, k: u(k), kc: sub("cifru", 16), ki, t: u(createHmac("sha256", ki).update("drept").digest().subarray(0, 6)) };
}
export const numar = (k, vid, pr = "") => u(createHmac("sha256", k.ki).update(`${vid}|${pr}`).digest().subarray(0, 16));

export function clinic(id = "c1", phone = "t1", limit = 1000) {
  let n = 1000, rev = 0, seq = 0;
  const c = { id, phone, limit, keys: {}, store: new Map(), stare: "la_zi", epoca: "e1", prog_at: () => new Date(c.now).toISOString(), now: Date.parse("2027-01-15T10:00:00Z"), calls: [],
    parcel: null, told: {}, code: {}, net: true, hide: new Set(), r: {}, om: "o1", puls: 0 };
  c.grant = (names, g = 1) => { c.keys = Object.fromEntries(names.map((x) => [x, c.keys[x]?.g === g ? c.keys[x] : key(x, g)])); c.bundle(); };
  c.bundle = () => { c.parcel = { seq: ++seq, body: { v: 1, om: c.om, chei: Object.values(c.keys).map(({ n, g, k }) => ({ n, g, k })) } }; };
  /** Положить карточку; `was` — свой номер сборки вместо следующего. */
  c.put = (name, vid, pr, body, was = 0, by = c.keys[name]) => {
    const num = was || ++n, full = { h: { v: body.v || 1, k: vid, n: num, at: c.now }, ...body }, raw = deflateSync(Buffer.from(JSON.stringify(full)));
    const size = Buffer.alloc(4); size.writeUInt32BE(raw.length);
    const iv = randomBytes(12), card = { id: numar(by, vid, pr), t: by.t, g: by.g, s: 1 };
    const x = createCipheriv("aes-128-gcm", by.kc, iv);
    x.setAAD(parti(CARD, id, card.id, card.t, card.g, card.s));
    const ct = Buffer.concat([x.update(Buffer.concat([size, raw, Buffer.alloc(16)])), x.final(), x.getAuthTag()]);
    const row = { ...card, rev: ++rev, iv: u(iv), ct: u(ct) };
    c.store.set(card.id, row);
    if (vid !== "puls") (c.r[name] ||= new Map()).set(`${vid}|${pr}`, num);
    return row;
  };
  c.gone = (name, vid, pr) => { c.store.delete(numar(c.keys[name], vid, pr)); rev += 1; };
  /** Пульс права: что должно лежать. `gata` — копия доехала целиком. */
  c.pulse = (name, gata = true, at = c.now) => { c.puls += 1; return c.put(name, "puls", "", { at, gata, r: [...(c.r[name] || new Map())] }); };
  c.pulses = (gata = true, at = c.now) => Object.keys(c.keys).forEach((x) => c.pulse(x, gata, at));
  c.cur = () => rev;
  c.ask = async (path, body) => {
    c.calls.push([path, body]);
    if (!c.net) return { ok: false, net: true, code: "unsure" };
    const [door] = path.split("?");
    if (c.code[door]) return { ok: false, net: false, code: c.code[door] };
    if (door === "copy/cur") return ok({ cur: rev, puls: c.puls, chei: c.parcel.seq, epoca: c.epoca, stare: c.stare, prog_at: c.prog_at(), v: 1, ...c.told });
    if (door === "chei") { const have = +/have=(\d+)/.exec(path)[1]; return have >= c.parcel.seq ? ok(null) : ok({ ok: true, seq: c.parcel.seq, s: 1, enc: "E", ct: JSON.stringify(c.parcel.body) }); }
    if (door === "copy/get") {
      const have = new Map(body.have), cards = [], gone = [], cur = rev;
      let rest = false;
      for (const x of [...have.keys(), ...body.want]) {
        const row = c.hide.has(x) ? null : c.store.get(x);
        if (!row) gone.push(x);
        else if (row.rev !== have.get(x)) { if (cards.length >= c.limit) rest = true; else cards.push(structuredClone(row)); }
      }
      if (c.lim) {                                       // предел дня: под ключом картотеки едут одни пульсы
        const free = cards.filter((x) => x.t !== c.keys.fise.t || x.id === numar(c.keys.fise, "puls"));
        if (cards.length && !free.length) return { ok: false, net: false, code: "prea_multe_fise" };
        return ok({ ok: true, cards: free, gone, cur, rest: rest || free.length < cards.length });
      }
      return ok({ ok: true, cards, gone, cur, rest });
    }
    throw new Error(path);
  };
  const ok = (data) => ({ ok: true, code: "", data });
  return c;
}
/** Клиника с картотекой: пациенты, два врача, день с визитами. */
export function fill(c, people = 3, day = "2027-01-15") {
  c.put("fise", "clinica", "", { nume: "Clinica de Probă", tel: "+37322000000", prefix: "373", fus: "Europe/Chisinau", med: [{ id: "ana", nume: "Dr. Ana Probă" }, { id: "ion", nume: "Dr. Ion Probă" }] });
  const rand = Array.from({ length: people }, (_, i) => [i + 1, "c" + i, ["Ștefan Probă", "Vera Exemplu", "Проба Два"][i % 3] + (i > 2 ? " " + i : ""), "+3736000" + String(i + 1).padStart(4, "0"), "1990", String(100 + i), 0]);
  const parts = Math.ceil(people / 3500) || 1;
  c.put("fise", "idx", "", { baza: 7, n: parts, urm: 0, total: people });
  for (let i = 0; i < parts; i++) c.put("fise", "idx", `7|${i}`, { rand: rand.slice(i * 3500, (i + 1) * 3500) });
  c.put("fise", "fisa", "1", { id: 1, n: rand[0][2], cont: true });
  c.r.fise.delete("fisa|1");
  if (c.keys["zi:ana"]) { c.put("zi:ana", "zi", day, { zi: day, med: "ana", viz: [{ id: 5, m: 600, d: 30, p: { id: 1, n: rand[0][2] } }] }); c.pulse("zi:ana"); }
  c.pulse("fise");
  return rand;
}
"""

_LINK_RUN = r"""
import { dom, mem, idle } from "./dom.mjs";
import * as real from "./real.mjs";
import { readFileSync } from "node:fs";
const page = JSON.parse(readFileSync("page.json", "utf8")), wire = JSON.parse(readFileSync("wire.json", "utf8")), W = JSON.parse(page.t), out = {}, timers = new Map();
let tn = 0, n = 0, S; const later = globalThis.setTimeout;
globalThis.setTimeout = (f) => { timers.set(++tn, f); return tn; }; globalThis.clearTimeout = (id) => timers.delete(id);
const agent = (ua, touch = 5, standalone = false) => Object.defineProperty(globalThis, "navigator", { value: { onLine: true, userAgent: ua, maxTouchPoints: touch, standalone }, configurable: true });
agent("Android");
const PK = wire.keys.clinic.pk, KID = await real.kidOf(PK), NC = wire.link.nc;
const text = () => document.querySelector("#app").textContent.replace(/\u2060/g, "").replace(/\s+/g, " ").trim();
const reply = (status, body) => ({ status, json: async () => body });
globalThis.fetch = async (url, o) => {
  const p = url.replace("/app/api/", ""), b = o.body ? JSON.parse(o.body) : null;
  S.calls.push([p, b, o.headers["X-Link-Key"] || ""]);
  if (p === "link/start") return S.start ? reply(400, { ok: false, code: S.start }) : reply(200, { ok: true, lid: wire.link.lid, key: "KEY", clinic: "c1", name: "Clinica X", kid: S.kid, pk: S.pk, until: new Date(Date.now() + 6e5).toISOString() });
  if (p === "link/open") S.step = "compare";
  if (p === "link/yes" && S.da) return reply(429, { ok: false, code: S.da });
  if (p === "link/" + wire.link.lid) return S.step === "gone" ? reply(404, { ok: false, code: "gone" }) : reply(200, { ok: true, step: S.step, nc: S.nc, yes: S.yes, phone: "t7", clinic: "c1" });
  return reply(200, { ok: true });
};
async function open(over = {}, hash = "", store = mem()) {
  S = { calls: [], kid: KID, pk: PK, step: "sent", nc: "", yes: false, known: false, got: null, ...over }; S.store = globalThis.STORE = store; timers.clear();
  dom({ ...page, store: `./fake-store.mjs?${++n}`, seal: "./real.mjs", ui: "./tel-ui.mjs", ios: over.ios || "0" }, hash);
  const m = await import(`./leaga.mjs?${n}`); await m.start({ known: S.known, done: (p) => { S.got = p; } }); await idle(); return m;
}
const settled = async () => { for (let i = 0; i < 400; i++) { await new Promise((r) => later(r, 5)); if (timers.size === 1 && [...timers][0][1].name === "poll") return; } };
const says = async (w) => { for (let i = 0; i < 400 && !text().includes(w); i++) await new Promise((r) => later(r, 5)); return text().includes(w); };
const tick = async () => { await settled(); const [id, f] = [...timers].at(-1); timers.delete(id); await f(); await idle(); };
const press = async (w) => { const b = [...document.querySelector("#app").walk()].filter((e) => e.tag === "button" && e.textContent.trim() === w).pop(); await b.fire("click"); await idle(); };
const did = () => S.calls.map((c) => c[0].replace(wire.link.lid, "<lid>")), lay = () => Object.values(S.store.dump).flatMap((x) => Object.keys(x));
const compared = async () => { await settled(); S.step = "nonce"; S.nc = NC; await tick(); await tick(); };
const m = await open(), l = { lid: wire.link.lid, pk: PK, pair: { pk: wire.keys.phone.pk }, nc: wire.link.nc, nt: wire.link.nt };
out["обязательство и цифры — как у программы"] = [await m.promise(l) === wire.link.com, await m.digits(l)];
out["без кода — поле"] = [text().includes(W.L2), did()];
await open({}, "#ABCD1234"); await settled();
out["код из адреса: взят, стёрт, отправлен"] = [S.calls[0][1].code, history.log, did(), location.hash];
await compared(); const shown = document.querySelector(".code").textContent.replace(" ", ""), key = S.calls.find((c) => c[0] === "link/key")[1], nt = S.calls.find((c) => c[0] === "link/open")[1].nt, mine = { lid: wire.link.lid, pk: PK, pair: { pk: key.pk }, nc: NC, nt };
out["цифры — от своих ключей и чисел"] = [shown === await m.digits(mine), key.com === await m.promise(mine)];
await press(W["L7/2"]); const wait = text().includes(W.L10); S.step = "done"; await tick(); const legat = text().includes(W.L11); await press(W["L3/2"]);
out["подключён: ключ клиники закреплён, пара отдана в память, на диске пусто"] = [wait, legat, S.got.pk === PK, S.got.kid === KID, S.got.pair.pk === key.pk, lay()];
await open({ pk: wire.keys.clinic2.pk }, "#ABCD1234"); out["подменённый ключ — отказ"] = [await says(W.L12), did()];
await open({}, "#ABCD1234"); await compared(); S.nc = wire.link.nt; await tick(); out["число программы сменилось — отказ"] = [text().includes(W.L12)];
await open({ known: true }, "#ABCD1234"); await settled(); const hid = !document.getElementById("inapoi"); S.step = "gone"; await tick(); const back = !!document.getElementById("inapoi"); await open(); out["назад: во время попытки и у первой клиники нет, после — есть"] = [hid, back, !document.getElementById("inapoi")];
await open({}, "#ABCD1234"); await settled(); S.step = "done"; await tick(); const early = [!!S.got, text().includes(W.L12)];
await open({}, "#ABCD1234"); await settled(); S.yes = true; await compared(); early.push(!!document.querySelector(".code"), text().includes(W.L10)); S.step = "done"; await tick();
out["«готово» и «да» от сервера без сверки цифр — не подключён"] = [...early, !!S.got, text().includes(W.L12)];
await open({}, "#ABCD1234"); await compared(); await press(W.L7); out["цифры разные — отказ обоим"] = [text().includes(W.L12), S.calls.at(-1)[1].yes];
await open({ da: "slow_down" }, "#ABCD1234"); await compared(); await press(W["L7/2"]); const asteapta = [text().includes(W.Z15), text().includes(W.L12), document.querySelectorAll(".two button").some((b) => b.disabled)]; S.da = ""; if (document.querySelector(".two")) await press(W["L7/2"]); out["много попыток на «да» — просит подождать, цифры и кнопки на месте, второе нажатие проходит"] = [asteapta, text().includes(W.L10)];
await open({ start: "bad_code" }, "#ABCD1234"); out["неверный код"] = [text().includes(W.L4), document.getElementById("cod").value];
await open({ start: "slow_down" }, "#ABCD1234"); out["много попыток"] = [text().includes(W.Z15)];
await open({}, "#ABCD1234"); await settled(); S.step = "gone"; await tick(); out["срок вышел"] = [text().includes(W.L13)];
agent("iPhone"); await open({}, "#ABCD1234"); out["iPhone закрыт: код не тратится"] = [text().includes(W.L15), did()];
await open({ ios: "1" }, "#ABCD1234"); out["iPhone вне значка: код внутри значка"] = [text().includes(W.L17), did()];
agent("iPhone", 5, true); await open({ ios: "1" }); out["iPhone в значке: поле кода"] = [!!document.getElementById("cod")];
agent("Android"); const st = mem(); st.works = async () => false; await open({}, "#ABCD1234", st); out["ключ не держится — сказано до кода"] = [text().includes(W.L14), did()];
console.log(JSON.stringify(out));
"""

_LINK_WANT = {
    "обязательство и цифры — как у программы": [True, '233810'],
    "без кода — поле": [True, []],
    "код из адреса: взят, стёрт, отправлен": ['ABCD1234', ['/app/pagina'], ['link/start', 'link/key', 'link/<lid>'], ''],
    "цифры — от своих ключей и чисел": [True, True],
    "подключён: ключ клиники закреплён, пара отдана в память, на диске пусто": [True, True, True, True, True, []],
    "подменённый ключ — отказ": [True, ['link/start']],
    "число программы сменилось — отказ": [True],
    "назад: во время попытки и у первой клиники нет, после — есть": [True, True, True],
    "«готово» и «да» от сервера без сверки цифр — не подключён": [False, True, True, False, False, True],
    "цифры разные — отказ обоим": [True, False],
    "неверный код": [True, 'ABCD1234'],
    "много попыток": [True],
    "много попыток на «да» — просит подождать, цифры и кнопки на месте, второе нажатие проходит": [[True, False, False], True],
    "срок вышел": [True],
    "iPhone закрыт: код не тратится": [True, []],
    "iPhone вне значка: код внутри значка": [True, []],
    "iPhone в значке: поле кода": [True],
    "ключ не держится — сказано до кода": [True, []],
}

_CARDS_RUN = r"""
import * as idb from "./idb.mjs";
import { clinic, fill, key, numar } from "./clinic.mjs";
globalThis.document = { hidden: false, body: { dataset: { seal: "./seal.mjs", inel: "./inel.mjs", cauta: "./cauta.mjs" } } };
globalThis.requestAnimationFrame = (f) => setImmediate(f);
globalThis.PARCEL = true;
const store = await import("./store.mjs"), inel = await import("./inel.mjs"), { copy, Closed, PORTION } = await import("./cards.mjs"), out = {};
const D = await crypto.subtle.generateKey({ name: "AES-GCM", length: 128 }, false, ["encrypt", "decrypt"]);
const DAY = "2027-01-15";
let day = DAY, frames = 0;
/** Телефон той же клиники: новый объект над тем же диском — «приложение закрыли и открыли». */
function tel(c, over = {}) {
  const p = { id: c.phone, clinic: c.id, pk: "PK" };
  return copy({ p, box: { d: D, pair: {} }, db: store.copy(p.id), ask: c.ask, today: (at) => (at ? new Date(at).toISOString().slice(0, 10) : day), now: () => c.now, pause: async () => { frames += 1; }, ...over });
}
const db = (c) => "dentpilot-zi-" + c.phone, cards = (c) => idb.rows(db(c), "cards");
const fresh = (id, names = ["fise", "zi:ana"], people = 3) => { const c = clinic(id, "t_" + id); c.grant(names); c.rand = fill(c, people); return c; };
const got = async (t, ...a) => { const { cod, body } = await t.card(...a); return [cod, body ? body.h.n > 0 : null]; };
const gets = (c) => c.calls.filter(([p]) => p === "copy/get").length;

// ---------- первый приём, поиск, закрыли и открыли без сети ----------
{
  const c = fresh("a"), t = tel(c);
  await t.load(); const r = await t.sync();
  out["первый приём"] = [r.ok, t.size(), t.line().cod, (await got(t, "zi", DAY, "ana"))[0], (await got(t, "fisa", 1))[0]];
  const seen = idb.writes.filter(([d]) => d === db(c)), first = (s, k) => seen.findIndex((w) => w[1] === s && (!k || w[2] === k));
  out["связка легла раньше карточек, отметка догона — последней"] = [first("rows", "chei") >= 0 && first("rows", "chei") < first("cards"), first("meta", "sync") > seen.findLastIndex((w) => w[1] === "cards")];
  out["поиск: диакритика, телефон, номер, кириллица"] = [t.find("stefan").rows.map((x) => x.id), t.find("PROBA ste").n, t.find("0600 00 002").rows.map((x) => x.id), t.find("102").rows.map((x) => x.id), t.find("проба").n, t.find("zz").n];
  const all = idb.text(), names = ["Ștefan", "Probă", "Vera", "Проба", "0001\"", "+3736", "Dr. Ana", "zi:ana", "fise", c.keys.fise.k, c.keys["zi:ana"].k];
  out["на диске открытого нет"] = names.filter((w) => all.includes(w));
  t.close(); c.net = false;
  const t2 = tel(c); await t2.load();
  out["открыли без сети — ищется то же"] = [t2.size(), t2.find("vera").n, (await t2.sync()).net, t2.line().cod, (await got(t2, "zi", DAY, "ana"))[0]];
  out["ничего не изменилось — за карточками не ходим"] = await (async () => { c.net = true; const n = gets(c); await t2.sync(); const once = gets(c) - n; await t2.sync(); return [once, gets(c) - n - once]; })();
  t2.close();
  out["после замка копия пуста и записи невозможны"] = [t2.size(), t2.names().length, t2.clinic(), await t2.sync().catch((e) => e instanceof Closed), t2.find("vera").n];
}
// ---------- час копии ----------
{
  const c = fresh("ora"), t = tel(c); await t.load(); await t.sync();
  c.now += 40 * 60000; await t.sync();
  const talks = t.line();
  c.prog_at = () => "2027-01-15T10:00:00Z"; await t.sync();
  out["час копии — из пульса, слово сервера час не двигает"] = [talks.cod, talks.at === c.now - 40 * 60000, t.line().cod, t.line().at === c.now - 40 * 60000];
  c.pulse("fise"); await t.sync();
  out["час — самый старый из прав"] = [t.line().at === c.now - 40 * 60000];
  c.pulse("zi:ana"); await t.sync();
  out["оба пульса свежие — копия свежая"] = [t.line().cod, t.line().acum];
}
// ---------- чего не отдали ----------
{
  const c = fresh("lipsa"), t = tel(c);
  c.hide.add(numar(c.keys["zi:ana"], "zi", DAY)); await t.load(); await t.sync();
  out["день назван пульсом, а сервер молчит — не «записей нет»"] = [(await t.card("zi", DAY, "ana")).cod, (await t.card("zi", "2027-01-20", "ana")).cod];
  c.hide.clear(); await t.sync(); const first1 = (await t.card("zi", DAY, "ana")).cod;
  c.put("zi:ana", "zi", DAY, { zi: DAY, med: "ana", viz: [] }); c.hide.add(numar(c.keys["zi:ana"], "zi", DAY)); c.pulse("zi:ana"); await t.sync();
  const kept = await t.card("zi", DAY, "ana"); if (!kept.body) console.error("kept", kept.cod, first1);
  out["сервер потерял новую — держим свою и говорим"] = [kept.cod, kept.body?.viz.length];
  c.hide.clear(); c.gone("zi:ana", "zi", DAY); c.r["zi:ana"].delete("zi|" + DAY); c.pulse("zi:ana"); await t.sync();
  out["пульс больше не называет — стёрта"] = [(await t.card("zi", DAY, "ana")).cod, cards(c).some((x) => x.id === numar(c.keys["zi:ana"], "zi", DAY))];
}
// ---------- откат и повтор старой карточки ----------
{
  const c = fresh("vechi"), t = tel(c), id = numar(c.keys["zi:ana"], "zi", DAY), old = structuredClone(c.store.get(id)); await t.load(); await t.sync();
  c.put("zi:ana", "zi", DAY, { zi: DAY, med: "ana", viz: [] }); c.pulse("zi:ana"); await t.sync();
  c.store.set(id, { ...old, rev: c.cur() + 1 }); c.pulse("zi:ana"); await t.sync();
  const now1 = await t.card("zi", DAY, "ana");
  out["старая карточка новой не заменяет"] = [now1.body.viz.length, now1.cod];
  c.store.set(id, { ...structuredClone(c.store.get(numar(c.keys.fise, "clinica"))), id }); c.pulse("zi:ana"); await t.sync();
  out["чужая карточка под этим номером не принята"] = [(await t.card("zi", DAY, "ana")).body.viz.length];
}
// ---------- поколения ключа ----------
{
  const c = fresh("gen"), t = tel(c); await t.load(); await t.sync();
  const was = c.keys["zi:ana"]; c.keys = { ...c.keys, "zi:ana": key("zi:ana", 2) }; c.bundle(); c.r["zi:ana"] = new Map(); c.pulse("zi:ana", false); await t.sync();
  out["новое поколение ещё едет — день открыт прежним ключом"] = [(await t.card("zi", DAY, "ana")).body?.viz.length, cards(c).some((x) => x.t === was.t)];
  c.put("zi:ana", "zi", DAY, { zi: DAY, med: "ana", viz: [] }); c.pulse("zi:ana"); await t.sync();
  const D1 = { store: "chei", key: c.phone, clinic: c.id, phone: c.phone }, row = await inel.openRow(D, D1, idb.rows(db(c), "rows").find((x) => x.k === "chei"));
  out["доехало — прежнего ключа и его карточек нет"] = [row.was.length, cards(c).some((x) => x.t === was.t), (await t.card("zi", DAY, "ana")).body.viz.length];
  c.grant(["fise"], 1); c.code["copy/get"] = "slow_down"; await t.sync(); const cut = cards(c).every((x) => x.t === c.keys.fise.t); delete c.code["copy/get"]; await t.sync();
  out["право сняли — его карточки ушли сразу, до догона"] = [cut, (await t.card("zi", DAY, "ana")).cod, cards(c).every((x) => x.t === c.keys.fise.t), t.names()];
}
// ---------- обрыв посреди догона ----------
{
  const c = fresh("rupt", ["fise"], 12000); c.limit = 2;
  const t = tel(c); await t.load();
  let left = 2; const ask = c.ask; c.ask = async (p, b) => (p === "copy/get" && left-- <= 0 ? { ok: false, net: true, code: "unsure" } : ask(p, b));
  const t1 = tel(c); t.close(); await t1.load(); const r = await t1.sync(), mid = [r.net, idb.rows(db(c), "meta").length, t1.size()];
  t1.close(); c.ask = ask; const t2 = tel(c); await t2.load(); await t2.sync();
  out["обрыв на «есть ещё»: отметки нет, потом доехало всё"] = [...mid, t2.size(), idb.rows(db(c), "meta").length];
}
// ---------- порции ----------
{
  const c = fresh("mult", ["fise", "zi:ana"]), viz = Array.from({ length: 450 }, (_, i) => ({ id: i + 1, p: { id: i + 1 } }));
  for (const v of viz) { c.put("fise", "fisa", String(v.id), { id: v.id, n: "Proba" }); c.r.fise.delete("fisa|" + v.id); }
  c.put("zi:ana", "zi", DAY, { zi: DAY, med: "ana", viz }); c.pulses();
  const t = tel(c); await t.load(); idb.writes.length = 0; frames = 0; await t.sync();
  const by = {}; for (const [d, s, , n] of idb.writes) if (d === db(c) && s === "cards") by[n] = (by[n] || 0) + 1;
  out["одна запись — не больше двухсот карточек, между ними кадр"] = [Math.max(...Object.values(by)) <= 200, Math.max(...Object.values(by)), frames >= 3, cards(c).length > 450, PORTION];
}
// ---------- пределы и отказы ----------
{
  const c = fresh("limita"), t = tel(c), ask = c.ask; await t.load(); await t.sync();
  c.ask = async (p, b) => (p === "copy/get" && b.want.includes(numar(c.keys.fise, "fisa", "2")) ? { ok: false, net: false, code: "prea_multe_fise" } : ask(p, b));
  const t1 = tel(c); await t1.load();
  out["дневной предел: фиша отвечает словом, копия жива"] = [(await t1.card("fisa", 2)).cod, (await t1.card("fisa", 1)).cod, (await t1.sync()).ok];
  c.ask = ask; c.net = false; const t2 = tel(c); await t2.load();
  out["без сети: своя открыта, чужая — «нет на телефоне», пустой день — «нет записей»"] = [(await t2.card("fisa", 1)).cod, (await t2.card("fisa", 3)).cod, (await t2.card("zi", "2027-01-16", "ana")).cod, (await t2.card("zi", DAY, "ion")).cod];
  c.net = true; c.code["copy/cur"] = "phone_off"; out["отказ сервера назван"] = [await t2.sync()];
}
{
  const c = fresh("forma"), t = tel(c); c.put("zi:ana", "zi", DAY, { v: 2, zi: DAY, viz: [] }); c.pulse("zi:ana"); await t.load(); await t.sync();
  out["форма новее страницы — просим обновить"] = [(await t.card("zi", DAY, "ana")).cod];
}
// ---------- новая основа указателя, добавка, смена эпохи ----------
{
  const c = fresh("idx"), t = tel(c); await t.load(); await t.sync();
  c.put("fise", "idx", "", { baza: 7, n: 1, urm: 1, total: 3 }); c.put("fise", "idx", "7|+0", { rand: [[9, "z", "Nina Adăugată", "", "", "", 0]], sters: [2] }); c.pulse("fise"); await t.sync();
  const add = [t.find("nina").n, t.find("vera").n, t.size()];
  c.put("fise", "idx", "", { baza: 8, n: 2, urm: 0, total: 2 }); c.put("fise", "idx", "8|0", { rand: [[1, "a", "Un Pacient", "", "", "", 0]] }); c.pulse("fise"); await t.sync();
  const half = [t.size(), t.find("nina").n];
  c.put("fise", "idx", "8|1", { rand: [[2, "b", "Doi Pacient", "", "", "", 0]] }); c.pulse("fise"); await t.sync();
  out["добавка применена; полусобранная основа прежнюю не заменяет"] = [add, half, t.size(), t.find("nina").n];
  c.epoca = "e2"; c.pulse("fise"); const n = c.calls.length; await t.sync(); const body = c.calls.slice(n).find(([p]) => p === "copy/get")[1];
  out["сервер начал сначала — всё спрошено заново"] = [body.have.length, body.want.length > 5];
}
// ---------- спрятанная страница догоняет до конца ----------
{
  const c = fresh("ascuns", ["fise"]); document.hidden = true; const raf = globalThis.requestAnimationFrame; globalThis.requestAnimationFrame = () => {};
  const t = copy({ p: { id: c.phone, clinic: c.id, pk: "PK" }, box: { d: D, pair: {} }, db: store.copy(c.phone), ask: c.ask, today: () => day, now: () => c.now });
  await t.load(); out["спрятанная страница догоняет до конца"] = [(await t.sync()).ok, t.size()]; document.hidden = false; globalThis.requestAnimationFrame = raf;
}
// ---------- деньги и окно дней ----------
{
  const c = fresh("bani", ["fise", "zi:ana", "cont", "bani"]); c.put("cont", "cont", "1", { id: 1, datorie: 100 }); c.r.cont.delete("cont|1"); c.pulse("cont"); c.pulse("bani");
  c.put("zi:ana", "zi", "2027-03-01", { zi: "2027-03-01", viz: [] }); c.pulse("zi:ana");
  const t = tel(c); await t.load(); await t.sync();
  out["деньги — к фише дня; дальние дни не держим, но открываем"] = [cards(c).some((x) => x.id === numar(c.keys.cont, "cont", "1")), cards(c).some((x) => x.id === numar(c.keys["zi:ana"], "zi", "2027-03-01")), (await t.card("zi", "2027-03-01", "ana")).cod];
  day = "2027-03-20"; await t.sync();
  out["день сменился — старый день стёрт"] = [cards(c).some((x) => x.id === numar(c.keys["zi:ana"], "zi", DAY)), cards(c).some((x) => x.id === numar(c.keys["zi:ana"], "zi", "2027-03-01"))]; day = DAY;
}
// ---------- касса по дням: ноль и «не знаем» — разное ----------
{
  const c = fresh("casa", ["fise", "zi:ana", "bani"]), put = (zi, total) => c.put("bani", "bani", zi, { zi, total, n: 1 }), names = () => new Set(cards(c).map((x) => x.id)), held = (zi) => names().has(numar(c.keys.bani, "bani", zi));
  put("2026-12-14", 7); put("2026-12-15", 70); put("2027-01-04", 400); put(DAY, 100); c.pulse("bani"); const t = tel(c); await t.load(); await t.sync();
  const by = async (from, to = from) => (await t.bani(from, to)).map(([, n]) => n); out["касса: 31 день назад лежит, дальше — нет"] = [held("2026-12-15"), held("2026-12-14")];
  out["касса: дни подряд, день без оплат — ноль"] = [await t.bani("2027-01-03", "2027-01-05"), await by(DAY)];
  const n = gets(c); await by("2026-12-15", DAY); out["касса: сеть не нужна"] = gets(c) - n;
  c.r.bani.set("bani|2027-01-06", 9999); c.pulse("bani"); await t.sync(); out["касса: день назван, а карточки нет — не знаем"] = await by("2027-01-05", "2027-01-07");
  c.r.bani.set("bani|2027-01-04", 9999); c.pulse("bani"); await t.sync(); out["касса: прежняя сумма дня, когда названа новая, — не знаем"] = await by("2027-01-04"); put("2027-01-04", 400); c.r.bani.delete("bani|2027-01-06");
  c.pulse("bani"); await t.sync(); c.now += 1000; put("2027-01-07", 90); await t.sync(); out["касса: новая карточка до пульса верна"] = await by("2027-01-07");
  c.r.bani.delete("bani|2027-01-07"); c.now += 1000; c.pulse("bani"); await t.sync(); const kept = await by("2027-01-07"); c.gone("bani", "bani", "2027-01-07"); c.now += 1000; c.pulse("bani"); await t.sync(); out["касса: оплату удалили — ноль, даже пока карточка лежит"] = [kept, await by("2027-01-07")];
  day = "2027-01-16"; out["касса: день позже последнего пульса — не знаем, а не ноль"] = await by(DAY, day); day = DAY;
  c.now += 1000; c.r.bani.delete("bani|2027-01-04"); c.r.bani.set("bani|2027-01-08", 9999); c.pulse("bani", false); await t.sync(); out["касса: идёт сверка — известное прежде не забыто: нули, лежащая карточка, а названная новая — не знаем"] = [await by("2027-01-04", "2027-01-05"), await by("2027-01-08")];
  { const g = fresh("prima", ["fise", "zi:ana", "bani"]); g.put("bani", "bani", "2027-01-04", { zi: "2027-01-04", total: 400, n: 1 }); g.pulse("bani", false); const t3 = tel(g); await t3.load(); await t3.sync(); out["касса: копия едет впервые — день без карточки не ноль"] = (await t3.bani("2027-01-04", "2027-01-05")).map(([, x]) => x); t3.close(); }
  t.close(); out["касса: после замка — отказ, а не сумма"] = await by(DAY).catch((e) => e instanceof Closed);
  const f = fresh("fara"), t2 = tel(f); await t2.load(); await t2.sync(); out["касса: права нет — ни одного числа"] = (await t2.bani("2027-01-14", DAY)).map(([, x]) => x); t2.close();
}
{
  const c = fresh("maine"), t = tel(c); await t.load(); await t.sync(); t.close(); day = "2027-03-20"; const t1 = tel(c); await t1.load(); const r = await t1.sync().catch((e) => e.name);
  out["открыли через два месяца — догон прошёл, старый день стёрт"] = [r.ok, t1.size(), cards(c).some((x) => x.id === numar(c.keys["zi:ana"], "zi", DAY))]; day = DAY;
}
// ---------- предел дня, смена ключей и обрыв: указатель и час ----------
const nina = (c) => { c.put("fise", "idx", "", { baza: 7, n: 1, urm: 1, total: 4 }); c.put("fise", "idx", "7|+0", { rand: [[9, "z", "Nina Adăugată", "", "", "", 0]] }); c.pulse("fise"); };
{
  const c = fresh("plafon"), t = tel(c); await t.load(); await t.sync(); const was = c.now;
  c.lim = true; c.now += 60000; nina(c); c.pulse("zi:ana"); const r = await t.sync(), n = gets(c); c.now += 60000; await t.sync();
  out["предел дня: указатель не доехал — час прежний, второй раз не просим"] = [r.ok, t.find("nina").n, t.line().at === was, t.limited(), gets(c) - n];
  c.now += 20 * 60000; const late = t.line().cod; c.lim = false; c.now += 50 * 60000; await t.sync(); const came = t.find("nina").n; c.pulses(); await t.sync();
  out["предел снят — через час всё доехало"] = [late, came, t.line().cod, t.limited()];
}
{
  const c = fresh("schimb"), t = tel(c); await t.load(); await t.sync(); t.close();
  const next = () => { c.keys = { ...c.keys, fise: key("fise", c.keys.fise.g + 1) }; c.bundle(); c.r.fise = new Map(); };
  next(); c.rand = c.rand.map((r) => [...r]);
  c.put("fise", "clinica", "", { nume: "Clinica de Probă", prefix: "373", med: [] }); c.put("fise", "idx", "", { baza: 8, n: 1, urm: 0, total: 3 }); c.put("fise", "idx", "8|0", { rand: c.rand }); c.put("fise", "fisa", "1", { id: 1, n: "Proba" }); c.pulse("fise");
  let left = 1; const ask = c.ask; c.ask = async (p, b) => (p === "copy/get" && left-- <= 0 ? { ok: false, net: true, code: "unsure" } : ask(p, b));
  const t1 = tel(c); await t1.load(); await t1.sync(); t1.close(); const t2 = tel(c); await t2.load(); const cut = [t2.whole(), t2.size()];
  t2.close(); c.ask = ask; const again = tel(c); await again.load(); await again.sync(); again.close(); const t3 = tel(c); await t3.load();
  out["ключи и основа сменились, связь оборвалась — ищем по прежней, потом по новой"] = [...cut, t3.size(), cards(c).every((x) => x.t === c.keys["zi:ana"].t || x.t === c.keys.fise.t)];
  c.put("fise", "idx", "", { baza: 9, n: 1, urm: 0, total: 3 }); c.gone("fise", "idx", "8|0"); c.pulse("fise"); await t3.sync(); t3.close(); const t5 = tel(c); await t5.load();
  out["новая основа не дочитана — и после перезапуска ищем по прежней"] = [t5.whole(), t5.size()];
  next(); c.put("fise", "idx", "", { baza: 9, n: 1, urm: 0, total: 3 }); c.put("fise", "idx", "9|0", { rand: c.rand }); c.pulse("fise"); c.lim = true; await t5.sync(); t5.close(); const t4 = tel(c); await t4.load();
  out["ключи сменились в день предела — указатель на месте"] = [t4.whole(), t4.size()];
}
const half = async (name, what) => {
  const c = fresh(name), t = tel(c); await t.load(); await t.sync(); c.keys = { ...c.keys, fise: key("fise", 2) }; c.bundle(); c.r.fise = new Map();
  c.put("fise", "clinica", "", { nume: "Clinica de Probă", prefix: "373", med: [] }); c.put("fise", "idx", "", { baza: 8, n: 1, urm: 0, total: 3 }); c.put("fise", "idx", "8|0", { rand: c.rand }); c.put("fise", "fisa", "1", { id: 1, n: "Proba" }); c.r.fise.delete("fisa|1"); c.pulse("fise");
  c.hide.add(numar(c.keys.fise, ...what)); await t.sync(); t.close(); const t1 = tel(c); await t1.load();
  const seen = [t1.whole(), t1.size(), (await t1.card("fisa", 1)).cod, !!(await t1.card("fisa", 1)).body];
  c.hide.clear(); c.pulse("fise"); await t1.sync();
  return [...seen, cards(c).filter((x) => x.g === 1).every((x) => x.t === c.keys["zi:ana"].t)];
};
out["новый указатель доехал не весь — прежний на месте"] = await half("ascunse", ["idx", "8|0"]);
out["новое поколение доехало не всё — прежнее на месте"] = await half("ascunse2", ["fisa", "1"]);
{
  const c = fresh("intre"), t = tel(c); await t.load(); await t.sync(); c.keys = { ...c.keys, "zi:ana": key("zi:ana", 2) }; c.bundle(); await t.sync();
  out["ключ сменился, а нового пульса ещё нет — о дне не говорим «сервер не отдал»"] = [await got(t, "zi", DAY, "ana")];
}
{
  const c = fresh("tace"), t = tel(c); await t.load(); await t.sync(); t.close(); c.now += 40 * 60000; const quiet = "2027-01-15T10:00:00Z"; c.prog_at = () => quiet;
  const t1 = tel(c); await t1.load(); const before = t1.line().cod; c.code["copy/cur"] = "depozit_off"; await t1.sync(); const down = t1.line().cod; delete c.code["copy/cur"]; await t1.sync();
  out["«компьютер не отвечает» — только со слов сервера"] = [before, down, t1.line().cod];
  out["день раньше отданного — не «записей нет»"] = [(await t1.card("zi", "2026-12-10", "ana")).cod, (await t1.card("zi", "2026-12-20", "ana")).cod];
}
// ---------- две клиники; чужое место на диске ----------
{
  const a = fresh("x1"), b = fresh("x2"); b.put("fise", "idx", "7|0", { rand: [[1, "a", "Alta Clinica", "", "", "", 0]] }); b.pulse("fise");
  const ta = tel(a), tb = tel(b); await ta.load(); await tb.load(); await ta.sync(); await tb.sync();
  out["две клиники друг друга не видят"] = [ta.find("alta").n, tb.find("alta").n, tb.find("vera").n];
  await store.link({ id: "t_x1", clinic: "x1", wd: 1 }, ""); await store.link({ id: "t_x2", clinic: "x2", wd: 1 }, ""); await store.forget("t_x1");
  out["стёрта одна клиника — вторая цела"] = [idb.disk.has("dentpilot-zi-t_x1"), idb.rows("dentpilot-zi-t_x2", "cards").length > 0, (await store.all("phones")).map((p) => p.id)];
  await store.link({ id: "t_nou", clinic: "x2" }, ""); out["подключили заново — база прежнего номера снята"] = [idb.disk.has("dentpilot-zi-t_x2"), (await store.all("phones")).map((p) => p.id)];
}
process.stdout.write(JSON.stringify(out, null, 1));
"""

_CARDS_WANT = {
    "первый приём": [True, 3, 'proaspat', '', ''],
    "связка легла раньше карточек, отметка догона — последней": [True, True],
    "поиск: диакритика, телефон, номер, кириллица": [[1], 1, [2], [3], 1, 0],
    "на диске открытого нет": [],
    "открыли без сети — ищется то же": [3, 1, True, 'fara_net', ''],
    "ничего не изменилось — за карточками не ходим": [0, 0],
    "после замка копия пуста и записи невозможны": [0, 0, None, True, 0],
    "час копии — из пульса, слово сервера час не двигает": ['se_aduce', True, 'vechi', True],
    "час — самый старый из прав": [True],
    "оба пульса свежие — копия свежая": ['proaspat', True],
    "день назван пульсом, а сервер молчит — не «записей нет»": ['neprimit', 'nu_e'],
    "сервер потерял новую — держим свою и говорим": ['neprimit', 1],
    "пульс больше не называет — стёрта": ['nu_e', False],
    "старая карточка новой не заменяет": [0, 'neprimit'],
    "чужая карточка под этим номером не принята": [0],
    "новое поколение ещё едет — день открыт прежним ключом": [1, True],
    "доехало — прежнего ключа и его карточек нет": [0, False, 0],
    "право сняли — его карточки ушли сразу, до догона": [True, 'drept', True, ['fise']],
    "обрыв на «есть ещё»: отметки нет, потом доехало всё": [True, 0, 0, 12000, 1],
    "одна запись — не больше двухсот карточек, между ними кадр": [True, 200, True, True, 200],
    "дневной предел: фиша отвечает словом, копия жива": ['prea_multe_fise', '', True],
    "без сети: своя открыта, чужая — «нет на телефоне», пустой день — «нет записей»": ['', 'lipsa', 'nu_e', 'drept'],
    "отказ сервера назван": [{'ok': False, 'net': False, 'code': 'phone_off'}],
    "форма новее страницы — просим обновить": ['noua'],
    "добавка применена; полусобранная основа прежнюю не заменяет": [[1, 0, 3], [3, 1], 2, 0],
    "сервер начал сначала — всё спрошено заново": [0, True],
    "спрятанная страница догоняет до конца": [True, 3],
    "деньги — к фише дня; дальние дни не держим, но открываем": [True, False, ''],
    "день сменился — старый день стёрт": [False, False],
    "касса: 31 день назад лежит, дальше — нет": [True, False],
    "касса: дни подряд, день без оплат — ноль": [[["2027-01-03", 0], ["2027-01-04", 400], ["2027-01-05", 0]], [100]],
    "касса: сеть не нужна": 0,
    "касса: день назван, а карточки нет — не знаем": [0, None, 0],
    "касса: прежняя сумма дня, когда названа новая, — не знаем": [None],
    "касса: новая карточка до пульса верна": [90],
    "касса: оплату удалили — ноль, даже пока карточка лежит": [[0], [0]],
    "касса: день позже последнего пульса — не знаем, а не ноль": [100, None],
    "касса: идёт сверка — известное прежде не забыто: нули, лежащая карточка, а названная новая — не знаем": [[400, 0], [None]],
    "касса: копия едет впервые — день без карточки не ноль": [400, None],
    "касса: после замка — отказ, а не сумма": True,
    "касса: права нет — ни одного числа": [None, None],
    "открыли через два месяца — догон прошёл, старый день стёрт": [True, 3, False],
    "предел дня: указатель не доехал — час прежний, второй раз не просим": [True, 0, True, True, 0],
    "предел снят — через час всё доехало": ['ora', 1, 'proaspat', False],
    "ключи и основа сменились, связь оборвалась — ищем по прежней, потом по новой": [True, 3, 3, True],
    "новая основа не дочитана — и после перезапуска ищем по прежней": [True, 3],
    "ключи сменились в день предела — указатель на месте": [True, 3],
    "новый указатель доехал не весь — прежний на месте": [True, 3, '', True, True],
    "новое поколение доехало не всё — прежнее на месте": [True, 3, '', True, True],
    "ключ сменился, а нового пульса ещё нет — о дне не говорим «сервер не отдал»": [['', True]],
    "«компьютер не отвечает» — только со слов сервера": ['se_aduce', 'ora', 'vechi'],
    "день раньше отданного — не «записей нет»": ['departe', 'nu_e'],
    "две клиники друг друга не видят": [0, 1, 0],
    "стёрта одна клиника — вторая цела": [False, True, ['t_x2']],
    "подключили заново — база прежнего номера снята": [False, ['t_nou']],
}

_APP_RUN = r"""
// Приложение целиком: подключение, PIN, замок, смена PIN, палец, отказы. Криптография настоящая, экран — узлами, облако — двойник.
import * as idb from "./idb.mjs"; import { clinic, fill, numar } from "./clinic.mjs"; import { dom, idle, El } from "./dom.mjs"; import { createHash, randomBytes } from "node:crypto"; import { readFileSync } from "node:fs";
import * as seal from "./real.mjs";
const page = JSON.parse(readFileSync("page.json", "utf8")), W = JSON.parse(page.t), out = {}, b64 = (n) => randomBytes(n).toString("base64url");
const say = (code, status = 400, more = {}) => ({ status, json: async () => ({ ok: false, code, ...more }) }), ok = (d = {}) => ({ status: 200, json: async () => ({ ok: true, ...d }) });
const real = { set: globalThis.setTimeout, clear: globalThis.clearTimeout, setI: globalThis.setInterval, clearI: globalThis.clearInterval, now: Date.now };
let ahead = 0, mono = 0, boot = 0; Date.now = () => real.now() + ahead; Object.defineProperty(globalThis, "performance", { value: { now: () => real.now() - 1.7e12 + mono }, configurable: true });
const lost = []; for (const ev of ["unhandledRejection", "uncaughtException"]) process.on(ev, (e) => { lost.push(String(e?.stack || e)); });   // отказ, который никто не ждал, назван проверкой, а не обрывает набор
let N;                                                   // облако и клиника этого сценария
const nav = { onLine: true, userAgent: "Android", maxTouchPoints: 5, asked: [], storage: { persisted: async () => false, persist: async () => { nav.asked.push("persist"); throw new Error("no"); } } };
Object.defineProperty(globalThis, "navigator", { value: nav, configurable: true });
const digest = (tag, lid, ...p) => createHash("sha256").update(Buffer.concat([Buffer.from(tag), Buffer.from(lid), ...p.map((x) => Buffer.from(x, "base64url"))].flatMap((r) => { const n = Buffer.alloc(2); n.writeUInt16BE(r.length); return [n, r]; }))).digest();
globalThis.fetch = async (url, o) => {
  const path = url.replace("/app/api/", ""), body = o.body ? JSON.parse(o.body) : null, [door, q] = path.split("?"), tel = body?.tel || new URLSearchParams(q).get("tel");
  N.log.push([path, o.body || ""]);
  if (N.down) throw new TypeError("net");
  if (N.answer?.[door]) return say(N.answer[door], 400, N.more);
  const l = N.link;
  if (door === "link/start") { const c = N.by[body.code]; if (!c) return say("bad_code"); N.link = { lid: b64(16), key: "K", c, pk: c.pair.pk, step: "sent", nc: "" }; return ok({ lid: N.link.lid, key: "K", clinic: c.id, name: c.name, kid: c.kid, pk: c.pair.pk, until: new Date(Date.now() + 6e5).toISOString() }); }
  if (door === "link/key") { l.phone = body.pk; l.nc = b64(16); l.step = "nonce"; return ok(); }
  if (door === "link/open") { l.nt = body.nt; l.step = "compare"; return ok(); }
  if (door === "link/yes") { l.tel = "t_" + l.c.id + (++boot); l.c.phone = l.tel; N.phones[l.tel] = { c: l.c, pk: l.phone, halves: {} }; l.step = "done"; return ok(); }
  if (door.startsWith("link/")) return ok({ step: l.step, nc: l.nc, yes: false, phone: l.tel, clinic: l.c.id });
  if (door === "phone/off") { delete N.phones[body.phone]; return ok(); }
  const p = N.phones[tel]; if (!p) return idb.closed.has("dentpilot-zi-" + tel) ? new Promise(() => {}) : say("phone_off", 410);
  if (door === "half/set") { const h = p.halves[body.ce]; if (h?.a === body.dovada) return ok({ s: h.s }); if (h && h.a !== body.vechi) return say("pin_gresit", 403, { ramase: 9 }); const n = { a: body.dovada, s: b64(32), left: 10 }; if (h) h.next = n; else p.halves[body.ce] = n; if (N.cut) { N.down = true; throw new TypeError("net"); } return ok({ s: n.s }); }
  if (door === "half/open") { let h = p.halves[body.ce]; if (!h) return say("phone_lipsa", 401); if (h.next?.a === body.dovada) h = p.halves[body.ce] = h.next; if (h.a !== body.dovada) return --h.left ? say("pin_gresit", 403, { ramase: h.left }) : (delete p.halves[body.ce], say("half_gone", 410)); h.left = 10; delete h.next; return ok({ s: h.s }); }
  if (door === "half/drop") { delete p.halves[body.ce]; return ok(); }
  if (door === "chei") { const c = p.c; if (+new URLSearchParams(q).get("have") >= c.parcel.seq) return { status: 204, json: async () => null }; const t = Buffer.from(JSON.stringify(c.parcel.body)), plain = Buffer.alloc(Math.ceil(t.length / 256) * 256, " "); t.copy(plain);
    const x = await seal.hpkeSeal({ to: p.pk, from: c.pair, ...seal.bind("chei", { clinic: c.id, kid: c.kid, phone: tel, ref: c.parcel.seq }), plain }); return ok({ seq: c.parcel.seq, s: 1, enc: x.enc, ct: seal.b64(x.ct) }); }
  const r = await p.c.ask(path, body); return r.ok ? ok(r.data) : say(r.code);
};
async function place(id, name, code, tweak) { const c = clinic(id, ""); c.now = real.now(); c.name = name; c.pair = await seal.newPair(); c.kid = await seal.kidOf(c.pair.pk); c.grant(["fise", "zi:ana"]); fill(c, 3, new Date(c.now).toISOString().slice(0, 10)); tweak?.(c); N.by[code] = c; return c; }
const world = () => { N = { by: {}, phones: {}, log: [], link: null }; ahead = mono = 0; nav.onLine = true; for (const [n, s] of idb.disk) n === "dentpilot-rez" ? s.forEach((x) => x.rows.clear()) : (idb.disk.delete(n), idb.closed.add(n)); };

// ---------- открыть приложение ----------
const on = {}; let timers = [], doc, m = 0;
const app = () => document.querySelector("#app"), dirty = new Set(), text = () => { const t = app().textContent.replace(/\u2060/g, "").replace(/\s+/g, " ").trim(), bad = t.match(/.{0,30}(false|undefined|null|NaN|\[object|\{\w+\}).{0,20}/); if (bad) dirty.add(bad[0]); return t; };
let patience = 1500;                                     // сцена уже упала — остальных ждём меньше: набор обязан успеть назвать красное
const until = async (what, why = "") => { for (let i = 0; i < patience; i++) { const v = what(); if (v) return v; await new Promise((r) => real.set(r, 4)); } throw new Error("не дождались: " + (why || what) + "\nна экране: " + text().slice(0, 700)); };
const says = (w) => until(() => text().includes(w), w);
async function open(path = "/app/zi", hash = "", more = {}) {
  timers.forEach((t) => real.clearI(t)); timers = [];
  doc = dom({ ...page, ...more }, hash); location.pathname = path; doc.hidden = false; for (const k of Object.keys(on)) delete on[k];
  const listen = (t, f) => { (on[t] ||= []).push(f); }; doc.addEventListener = listen; globalThis.addEventListener = listen; globalThis.removeEventListener = () => {};
  globalThis.requestAnimationFrame = (f) => setImmediate(f); globalThis.setInterval = (f, ms) => { const t = real.setI(f, 1e8); timers.push(t); (N.every ||= {})[ms] = f; return t; };
  globalThis.setTimeout = (f, ms) => ms === 4000 && /ecran/.test(f) ? void (N.tace = f) : real.set(f, ms >= 1500 ? (ms === 1500 ? 5 : 1e6) : Math.min(ms, 5)); location.reload = () => { N.reload = true; };
  N.depth = 0; const push = history.pushState.bind(history); history.pushState = (...a) => { N.depth += 1; push(...a); };
  history.go = (n) => { if (N.depth + n < 0) return; N.depth += n; setImmediate(() => (on.popstate || []).forEach((f) => f())); }; history.back = () => history.go(-1);
  Object.defineProperty(El.prototype, "isConnected", { get() { return true; }, configurable: true }); Object.defineProperty(El.prototype, "children", { get() { return this.kids.filter((k) => k instanceof El); }, configurable: true });
  El.prototype.replaceWith = function (x) { const p = this.parentElement; p.kids[p.kids.indexOf(this)] = x; x.parentElement = p; }; Object.defineProperty(El.prototype, "hidden", { set(v) { v ? this.a.hidden = "" : delete this.a.hidden; }, get() { return "hidden" in this.a; }, configurable: true });
  // у страницы, открытой заново, модули начинают с нуля
  const v = ++m, fresh = (x) => `./${x}.mjs?${v}`; Object.assign(doc.body.dataset, { store: "./store.mjs", ui: "./tel-ui.mjs?" + v, seal: "./real.mjs", inel: "./inel.mjs", cards: fresh("cards"), cauta: "./cauta.mjs", leaga: fresh("leaga"), pin: fresh("pin"),
    amprenta: more.amprenta === "" ? "" : fresh("amprenta"), zi: fresh("zi"), fisa: fresh("fisa"), scrie: fresh("scrie"), cer: fresh("cer"), notif: fresh("notif"), porunci: fresh("porunci"), liber: "./liber.mjs", luna: fresh("luna") });
  await import(`./tel.mjs?${v}`).catch((e) => { throw e; });
}
const find = (w, tag = "button") => [...app().walk()].filter((e) => (e.tag === tag || e.tag === "a") && (e.textContent.replace(/\u2060/g, "").replace(/\s+/g, " ").trim().startsWith(w) || e.a["aria-label"] === w)).pop();
const press = async (w, tag) => { const b = await until(() => find(w, tag), "кнопка " + w); b.fire("click"); await idle(5); };
const pin = async (d) => { await until(() => document.querySelector("div.pad"), "клавиатура"); const was = document.querySelector("div.pad"); for (const x of d) [...was.walk()].find((e) => e.a.class === "k" && e.textContent === x).fire("click"); await until(() => document.querySelector("div.pad") !== was, "PIN принят"); };
const working = () => until(() => document.querySelector(".tabs"), "рабочий экран"), typed = async (d) => { await pin(d); await working(); };
const linkIt = async (code, more) => { const run = open("/app/leaga", "#" + code, more); await press(W["L7/2"]); await press(W["L3/2"]); return run; };
const first = async (code = "AAAA1111", d = "402917", more) => { const run = linkIt(code, more); await pin(d); await pin(d); await working(); await run; await synced(); };
const synced = () => until(() => text().includes(W.Z2), "копия свежая");
const phones = () => idb.rows("dentpilot-rez", "phones"), sent = (d) => N.log.filter(([p]) => p.split("?")[0] === d).map(([, b]) => (b ? JSON.parse(b) : null)), find1 = async (q) => { await press(W["Z1/2"]); const i = await until(() => document.getElementById("cauta")); i.value = q; i.fire("input"); await idle(5); return text(); };
const idleFor = async (ms) => { ahead += ms; mono += ms; N.every[5000](); await idle(10); };

const S = {};
S["подключение, PIN, поиск"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); const run = linkIt("AAAA1111"); await says(W.P1);
  out["до PIN ключ телефона на диск не ложится"] = [phones().length, idb.text().includes("privat"), idb.text().includes("BEGIN")];
  await pin("111111"); await says(W.P5); await pin("654321"); await says(W.P5); await pin("402917"); await says(W.P3); await pin("402918"); await says(W.P4);
  out["слабый и несовпавший PIN до сервера не доходят"] = [sent("half/set").length, phones().length];
  await pin("402917"); await pin("402917"); await working(); await run; await synced(); await until(() => "tel" in phones()[0], "строка телефона");
  const p = phones()[0], all = idb.text(), net = JSON.stringify(N.log);
  out["на диске: ни PIN, ни ключа, ни имён; закрытого ключа открытым нет"] = [["402917", "Ștefan", "Vera", "zi:ana", N.by.AAAA1111.keys.fise.k].filter((w) => all.includes(w)), Object.keys(p).sort().join(" ")];
  out["в сеть не ушли ни PIN, ни обёртки, ни соль"] = ["402917", p.wd.ct, p.wsk.ct, p.salt].filter((w) => net.includes(w));
  out["поиск нашёл"] = [(await find1("vera")).includes("Vera Exemplu"), (await find1("nimeni")).includes(W.F4)];
  out["адрес чист"] = [history.log.filter((x) => x !== null && x !== undefined && !["/app/zi", "/app/leaga"].includes(x))];
};
S["замок"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await first(); nav.onLine = false; N.down = true;
  await idleFor(5 * 60000 + 1); await says(W.P8); const wiped = !text().includes("Ștefan") && !document.querySelector(".tabs");
  await pin("402918"); await says(W.P9.replace("{n}", 4)); await typed("402917"); out["замок через 5 минут; без сети PIN сверяет половина в памяти"] = [wiped, (await find1("vera")).includes("Vera")];
  for (const f of on.visibilitychange) { doc.hidden = true; f(); } const covered = document.body.a.class; ahead += 61000; mono += 61000; doc.hidden = false; on.visibilitychange[0](); await says(W.P8);
  out["спрятали на минуту: заслонка сразу, потом PIN"] = [covered, !!document.querySelector("div.pad")];
  for (let i = 4; i > 1; i--) { await pin("111222"); await says(W.P9.replace("{n}", i)); } await pin("111222"); await says(W.P10); await pin("111222"); await says(W.P13);
  out["пять неверных без сети — половина стёрта"] = [text().includes(W.P12)];
  nav.onLine = true; N.down = false; await press(W.Z14); await typed("402917"); await until(() => !N.log.at(-1)[0].startsWith("half")); await idle(20); nav.onLine = false; N.down = true;
  ahead += 86400001; mono += 86400001; N.every[5000](); await says(W.P14); out["сутки без сервера — и половины нет"] = [text().includes(W.P12)];
  nav.onLine = true; N.down = false; await press(W.Z14); await typed("402917"); nav.onLine = false; N.down = true; ahead -= 3 * 3600000; N.every[5000](); await says(W.P14); out["часы перевели назад — срок вышел"] = [true];
};
S["закрыли и открыли"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await first(); nav.onLine = false; N.down = true;
  const run = open(); await says(W.P13); out["закрыто и открыто без сети — просит интернет"] = [text().includes(W.P12), !document.querySelector("div.pad"), text().includes(W.P15)];
  nav.onLine = true; N.down = false; await press(W.Z14); await typed("402917"); await run; out["с сетью — вход и поиск"] = [(await find1("vera")).includes("Vera")];
  const r2 = open(); for (let i = 9; i > 1; i--) { await pin("111222"); await says(W.P9.replace("{n}", i)); } await pin("111222"); await says(W.P10); await pin("111222"); await says(W.P11);
  out["десятый неверный — телефон стёрт"] = [phones().length, [...idb.disk.keys()], !!find(W.L1, "a")]; void r2;
};
S["смена PIN"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await first(); const was = phones()[0];
  const change = async (a, b) => { await press(W["Z1/4"]); await press(W["M1/4"]); await says(W.P19); await pin(a); await says(W.P1); await pin(b); await pin(b); };
  await change("402917", "135790"); await working(); await until(() => sent("half/open").length >= 2); const p = phones()[0];
  out["PIN сменён: новая соль и обёртка, прежний ключ телефона тот же"] = [p.salt !== was.salt, p.wd.ct !== was.wd.ct, p.wsk.ct === was.wsk.ct, p.schimb];
  let r = open(); await pin("402917"); await says(W.P9.replace("{n}", 9)); await typed("135790"); await r; out["входит только новый"] = [true];
  const net = JSON.stringify(N.log); out["при смене в сеть уходят только доказательства"] = [["402917", "135790", was.wd.ct, p.wd.ct, p.wsk.ct, was.salt, p.salt].filter((w) => net.includes(w)), [...new Set(N.log.filter(([d]) => d.startsWith("half/")).flatMap(([, b]) => Object.keys(JSON.parse(b))))].sort()];
  N.cut = true; await press(W["Z1/4"]); await press(W["M1/4"]); await pin("135790"); await says(W.P1).catch(() => {}); await pin("246801"); await pin("246801"); await working(); N.cut = false; N.down = false;
  r = open(); await pin("246801"); await says(W.P19); const hint = text().includes(W.P9.replace("{n}", 9)); await typed("135790"); await r;
  out["смену оборвало после ответа сервера — прежний PIN открывает, и об этом сказано"] = [hint, (await find1("vera")).includes("Vera")];
};
S["передумали менять PIN"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await first(); const was = phones()[0].salt, seen = [];
  for (const leave of [() => press(W["Z14/4"]), async () => { history.back(); await idle(5); }]) for (const pass of [false, true]) {
    await press(W["Z1/4"]); await press(W["M1/4"]); await says(W.P19); if (pass) { await pin("402917"); await says(W.P1); } await leave(); await working(); seen.push(text().includes(W["M1/4"])); }
  out["со смены PIN уходят стрелкой и кнопкой телефона"] = [seen, phones()[0].salt === was, sent("half/set").length];
  await press(W["Z1/2"]); await press(W["Z1/4"]); await press(W["Z1/2"]); const deep = N.depth; history.back(); await idle(10);
  out["вкладки не копят «Назад»"] = [deep, N.depth, !!document.querySelector(".tabs"), !document.getElementById("cauta")];
};
S["два окна"] = async () => {
  world(); const c = await place("c1", "Clinica Unu", "AAAA1111"); await first(); const id = phones()[0].id, store = idb.disk.get("dentpilot-rez").get("phones").rows, snap = () => structuredClone([store.get(id), N.phones[id].halves]);
  const old = snap(); await press(W["Z1/4"]); await press(W["M1/4"]); await pin("402917"); await says(W.P1); await pin("135790"); await pin("135790"); await working(); await until(() => sent("half/open").length >= 2); await idle(20); const now1 = snap();
  const set = ([row, halves]) => { store.set(id, structuredClone(row)); N.phones[id].halves = structuredClone(halves); };
  set(old); const r = open(); await typed("402917"); await r; await synced(); set(now1);
  c.put("fise", "clinica", "", { nume: "Clinica Unu", tel: "+37322111111", prefix: "373", med: [] }); c.pulse("fise"); await until(() => (N.every[20000](), store.get(id).tel === "+37322111111"), "телефон клиники");
  const kept = store.get(id).salt === now1[0].salt; set(old); await idleFor(300001); await says(W.P8); set(now1); await typed("135790");
  out["PIN сменили в соседнем окне — строка цела, новый PIN подходит сразу"] = [kept, N.phones[id].halves.pin.left];
};
S["две клиники, без сети"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await place("c2", "Clinica Doi", "BBBB2222"); await first(); await first("BBBB2222", "135790");
  nav.onLine = false; N.down = true; await idleFor(300001); await says(W.P8); await press(W["Z14/4"]); await says(W.M11); await press("CD Clinica Doi").catch(() => press("Clinica Doi")); await says(W.P8); await typed("135790");
  out["вернулись к списку клиник без сети — своя открывается"] = [(await find1("vera")).includes("Vera")];
  nav.onLine = true; N.down = false; N.answer = { "copy/cur": "opt_off" }; N.every[20000](); await says(W.M7); await press(W.M11); out["опцию выключили — к другой клинике есть выход"] = [phones().length, location.went.at(-1)]; N.answer = null;
};
S["сервер занят при подключении"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); const run = linkIt("AAAA1111"); await until(() => document.querySelector("div.pad")); N.answer = { "half/set": "se_verifica" }; await pin("402917"); await pin("402917"); await says(W.Z12);
  N.answer = null; await press(W.Z14); await working(); await run; out["сервер просит подождать — телефон не отключён"] = [phones().length, sent("phone/off").length];
};
S["первый вход"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await first(); await says("Dr. Ana Probă").catch(() => {});
  out["права пришли после открытия — день показан сам"] = [text().includes("Dr. Ana Probă")];
};
S["две клиники"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await place("c2", "Clinica Doi", "BBBB2222", (c) => { const day = new Date(c.now).toISOString().slice(0, 10); c.put("fise", "idx", "7|0", { rand: [[1, "a", "Alta Persoana", "", "", "", 0]] }); c.pulse("fise"); void day; });
  await first(); await first("BBBB2222", "135790"); const seen = [(await find1("alta")).includes("Persoana"), (await find1("vera")).includes("Exemplu")];
  const r = open(); await says(W.M11); await press("CU Clinica Unu").catch(() => press("Clinica Unu")); await typed("402917"); await r; out["две клиники друг друга не видят, у каждой свой PIN"] = [...seen, (await find1("alta")).includes("Persoana"), (await find1("vera")).includes("Exemplu")];
  await press(W["Z1/4"]); await says(W.M2); await press(W.M2); await says(W.M3); N.answer = { "phone/off": "depozit_off" }; await press(W.M2); await until(() => phones().length === 1); out["стёрли одну при молчащем сервере — вторая цела"] = [phones()[0].clinic, [...idb.disk.keys()].filter((x) => x.includes("zi-")).length, location.went.at(-1)]; delete N.answer;
};
S["вторая клиника из «Mai mult»"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await place("c2", "Clinica Doi", "BBBB2222"); await first(); await until(() => "tel" in phones()[0], "строка телефона");
  const row = () => { const { last, ...r } = phones().find((p) => p.clinic === "c1"); return JSON.stringify(r); }, was = row(), same = () => { const now = JSON.parse(row()), old = JSON.parse(was), bad = [...new Set([...Object.keys(old), ...Object.keys(now)])].filter((k) => JSON.stringify(old[k]) !== JSON.stringify(now[k])); return bad.length ? bad : true; }, field = () => until(() => document.getElementById("cod"), "поле кода");
  const code = async (v) => { (await field()).value = v; await document.querySelector("form.ask").requestSubmit(); };
  nav.onLine = false; await press(W["Z1/4"]); const n = location.went.length; await press(W.M13); out["без сети пункт на месте и говорит, что нужен интернет"] = [text().includes(W.P12), location.went.length - n, !!find(W.M13)];
  nav.onLine = true; await press(W.M13); out["«Leagă și altă clinică» открывает поле кода"] = location.went.slice(n);
  await open("/app/leaga"); await field(); await press(W["Z14/4"]); out["передумал — назад, первая клиника не тронута"] = [location.went.at(-1), phones().length, same()];
  await open("/app/leaga"); await code("ZZZZ0000"); await says(W.L4); out["чужой код ничего не портит"] = [!!(await field()), phones().length, same()];
  code("BBBB2222"); await press(W["L7/2"]); await press(W["L3/2"]); await says(W.P20); await pin("135790"); await pin("135790"); await working(); await synced(); const two = [phones().length, same()];
  open(); await says(W.M11); await press("CU Clinica Unu").catch(() => press("Clinica Unu")); await typed("402917"); out["вторая клиника подключена из «Mai mult»; PIN и данные первой на месте"] = [...two, (await find1("vera")).includes("Exemplu")];
};
S["отказы сервера"] = async () => {
  const codes = {}; world(); await place("c1", "Clinica Unu", "AAAA1111"); await first(); const save = structuredClone([...idb.disk].map(([n, s]) => [n, [...s].map(([k, v]) => [k, v.key, [...v.rows]])]));
  const back = () => { idb.disk.clear(); for (const [n, s] of save) idb.disk.set(n, new Map(s.map(([k, key, rows]) => [k, { key, rows: new Map(structuredClone(rows)) }]))); };
  for (const [code, word] of [["phone_off", "M6"], ["opt_off", "M7"], ["phone_lipsa", "Z16"], ["opt_neplatit", "M8"], ["license_off", "M8"], ["prea_multi", "M9"], ["key_changed", "M10/2"], ["se_verifica", "Z12"], ["depozit_off", "Z12"], ["slow_down", "Z15"], ["ceva_nou", "Z13"]]) {
    back(); N.answer = null; const r = open(); await typed("402917"); await r; await synced(); N.by.AAAA1111.pulse("fise"); N.answer = { "copy/cur": code }; await until(() => { N.every[20000](); return text().includes(W[word]); }, code);
    codes[code] = [phones().length, !!document.querySelector(".tabs")]; }
  N.answer = null; out["отказ → слово, стёрто ли, открыт ли экран"] = codes;
  back(); N.answer = { "copy/cur": "slow_down" }; N.more = { peste: 30 }; const r = open(); await typed("402917"); await r; await says(W.Z15); const n = sent("copy/cur").length; N.every[20000](); await idle(30); const quiet = sent("copy/cur").length - n; ahead += 31000; N.every[20000](); await until(() => sent("copy/cur").length > n); out["«подождите» — ждём, сколько сказано"] = [quiet]; N.answer = null;
  back(); N.answer = null; const r0 = open(); await typed("402917"); await r0; N.answer = { "copy/cur": "phone_lipsa" }; await until(() => { N.every[20000](); return text().includes(W.Z16); });
  await press(W.M2); await says(W.M3); const asked = phones().length; await press(W["Z14/3"]); await says(W.Z16); await press(W.M2); await says(W.M3); await press(W.M2); await until(() => !phones().length, "стёрто"); out["сервер телефона не знает — клинику убирают руками, после вопроса"] = [asked, phones().length, [...idb.disk.keys()].filter((x) => x.startsWith("dentpilot-zi-")).length];
};
// Датчик: секрет зависит от ключа и входа, как у настоящего; `mode`: есть, нет секрета, закрыли окно
function sensor(mode = "da") {
  const made = [], keys = new Map(), F = (id, x) => createHash("sha256").update(keys.get(Buffer.from(id).toString("hex"))).update(Buffer.from(x)).digest();
  const cred = (id, x, now) => ({ rawId: new Uint8Array(id).buffer, getClientExtensionResults: () => ({ prf: mode === "nu" ? { enabled: true } : now ? { enabled: true } : { results: { first: new Uint8Array(F(id, x)).buffer } } }) });
  globalThis.PublicKeyCredential = { isUserVerifyingPlatformAuthenticatorAvailable: async () => true, signalUnknownCredential: async () => {} };
  nav.credentials = { create: async ({ publicKey: k }) => { if (mode === "inchis") throw new Error("NotAllowed"); const id = randomBytes(16); keys.set(id.toString("hex"), randomBytes(32)); made.push(k); return cred(id, k.extensions.prf.eval.first, true); },
    get: async ({ publicKey: k }) => { if (sensor.no) throw new Error("NotAllowed"); return cred(k.allowCredentials[0].id, k.extensions.prf.eval.first, false); } };
  return { made, F };
}
S["палец"] = async () => {
  const dev = sensor(); world(); await place("c1", "Clinica Unu", "AAAA1111"); const run = linkIt("AAAA1111"); await until(() => document.querySelector(".optr")); const flip = () => document.querySelector(".optr").fire("click");
  await pin("402917"); flip(); await pin("402917"); await working(); await run; await synced(); const p = phones()[0], f = dev.F(p.deget.id, p.deget.intrare), net = JSON.stringify(N.log);
  out["палец включён, секрет и вход в сеть и на диск не ушли"] = [!!p.deget, [f.toString("base64url"), f.toString("base64"), Buffer.from(p.deget.intrare).toString("base64url"), Buffer.from(p.deget.id).toString("base64url")].filter((w) => net.includes(w)), idb.text().includes(f.toString("base64"))];
  let r = open(); await until(() => find(W["M1/5"])); await press(W["M1/5"]); await working(); await r; out["вход пальцем"] = [(await find1("vera")).includes("Vera")];
  sensor.no = true; r = open(); await press(W["M1/5"]); await says(W.P18); sensor.no = false; await typed("402917"); await r; out["палец не сработал — PIN"] = [true];
  const kept = Object.values(N.phones)[0].halves, lost = kept.amprenta; delete kept.amprenta; r = open(); await press(W["M1/5"]); await says(W.P18); await typed("402917"); await r; kept.amprenta = lost;
  out["половины пальца на сервере нет — входят по PIN, телефон цел"] = [phones().length];
  nav.onLine = false; N.down = true; await idleFor(300001); await says(W.P8); await press(W["M1/5"]); await says(W.P13); out["без сети — только тем способом, чья половина в памяти"] = [true]; nav.onLine = true; N.down = false;
  const inel = await import("./inel.mjs"), other = { clinic: "c1", phone: "t_copie" }, half = await inel.half(randomBytes(32).toString("base64url"));
  out["тот же секрет без записи этого телефона не открывает ничего"] = [await inel.unlock({ secret: new Uint8Array(f), halfKey: half, ...other, pk: p.my, wd: p.deget.wd, wsk: p.wsk }).then(() => "открыл", (e) => e.code)];
  await press(W.Z14); await typed("402917"); await press(W["Z1/4"]); await press(W["M1/5"]); await until(() => !phones()[0].deget); await working(); await press(W["Z1/4"]); await press(W["M1/5"]); await says(W.P19); await pin("402917"); await until(() => phones()[0].deget);
  out["выключили и включили: два ключа — два пользователя, служба не узнаёт человека"] = [dev.made.length, new Set(dev.made.map((k) => Buffer.from(k.user.id).toString("hex"))).size, dev.made.every((k) => k.user.name === W.Z20 && k.rp.id === undefined)];
  out["с пальцем поля запросов те же"] = [...new Set(N.log.filter(([d]) => d.startsWith("half/")).flatMap(([, b1]) => Object.keys(JSON.parse(b1))))].sort();
};
S["палец без секрета"] = async () => {
  sensor("nu"); world(); await place("c1", "Clinica Unu", "AAAA1111"); const run = linkIt("AAAA1111"); await until(() => document.querySelector(".optr")); await pin("402917"); document.querySelector(".optr").fire("click"); await pin("402917"); await working(); await run;
  out["датчик есть, а секрета нет — не включён и сказано"] = [text().includes(W.P21), phones()[0].deget ?? null, phones()[0].fara_deget, sent("half/set").filter((x) => x.ce === "amprenta").length]; delete globalThis.PublicKeyCredential;
};
S["без пальца"] = async () => {
  sensor(); world(); await place("c1", "Clinica Unu", "AAAA1111"); await first("AAAA1111", "402917", { amprenta: "" }); await press(W["Z1/4"]); await idle(30);
  out["без файла пальца всё работает, переключателя нет"] = [!find(W["M1/5"]), (await find1("vera")).includes("Vera")]; delete globalThis.PublicKeyCredential;
};
S["память и значок"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); nav.asked = []; await first(); const inTab = nav.asked.length; const media = globalThis.matchMedia;
  const r = open(); globalThis.matchMedia = () => ({ matches: true }); await typed("402917"); await r; await synced(); globalThis.matchMedia = media; out["хранить просим только из значка; отказ ничего не ломает"] = [inTab, nav.asked, (await find1("vera")).includes("Vera")];
  world(); await place("c1", "Clinica Unu", "AAAA1111"); const run = linkIt("AAAA1111"); await pin("402917"); const st = idb.disk.get("dentpilot-rez").get("phones"), put = st.rows.set.bind(st.rows); st.rows.set = () => { throw new Error("quota"); }; await pin("402917"); await says(W.L14); st.rows.set = put; void run;
  out["строка не записалась — телефон снят и у клиники"] = [sent("phone/off").length, Object.keys(N.phones).length, phones().length];
};
/** Браузер готов поставить значок; `raspuns` — что ответит человек в его окне. */
const bip = (raspuns) => { const e = { oprit: 0, cerut: 0, preventDefault() { e.oprit += 1; }, prompt() { e.cerut += 1; if (!raspuns) throw new Error("used"); }, userChoice: Promise.resolve({ outcome: raspuns }) }; on.beforeinstallprompt[0](e); return e; };
const locul = (yes, ask = async () => { nav.asked.push("persist"); return false; }) => { nav.asked = []; nav.storage.persisted = typeof yes === "function" ? yes : async () => yes; nav.storage.persist = ask; };
const banda = () => !!document.querySelector(".pune"), acasa = async () => { await press(W.Z1); await idle(20); }, mai = async () => { await press(W["Z1/4"]); await idle(20); }, are = (...k) => k.map((x) => text().includes(W[x]));
S["значок: событие до PIN"] = async () => {
  world(); locul(false); await place("c1", "Clinica Unu", "AAAA1111"); const run = linkIt("AAAA1111"); await says(W.P1); const e = bip("accepted"), early = [e.oprit, text().includes(W.M23)]; await pin("402917"); await pin("402917"); await working(); await run; await synced(); await idle(20);
  const seen = [banda(), ...are("M24", "M24/2")]; await press(W["Z1/2"]); await idle(20); const altul = banda(); await acasa(); if (find(W.M23)) await press(W.M23); await idle(20); out["событие пришло до PIN — сбережено: полоса на дне, на других вкладках её нет, нажатие зовёт окно браузера"] = [early, seen, altul, e.cerut, banda()];
  await mai(); const wait1 = are("M24/4", "M23"); locul(false, async () => { nav.asked.push("persist"); nav.storage.persisted = async () => true; return true; }); (on.appinstalled || []).forEach((f) => f()); await idle(30); out["поставили — сказано открыть с него, браузер спрошен заново, и строка говорит его ответ"] = [wait1, nav.asked, are("M21", "M22", "M23")];
};
S["значок: событие после PIN, отказ"] = async () => {
  world(); locul(false); await place("c1", "Clinica Unu", "AAAA1111"); await place("c2", "Clinica Doi", "BBBB2222"); await first(); await idle(20); const none = banda(); let e = bip("dismissed"); await idle(20); const seen = banda(); await press(W.M23); await idle(20); const dupa = banda(); e = bip("accepted"); await idle(20); const iar = banda(); await mai(); const rind = !!find(W.M23);
  out["отказались — полосы больше нет и с новым событием, пункт в «Mai mult» остался"] = [none, seen, dupa, iar, rind]; void open(); await typed("402917"); await synced(); bip("accepted"); await idle(20); out["открыли заново — не предлагаем"] = banda(); await first("BBBB2222", "718305"); bip("accepted"); await idle(20); out["подключили вторую клинику — отказ помнит телефон, а не клиника"] = banda();
  await mai(); await press(W.M23); await idle(20); out["из «Mai mult» поставить можно и после отказа"] = are("M24/4")[0];
};
S["значок: крестик"] = async () => { world(); locul(false); await place("c1", "Clinica Unu", "AAAA1111"); await first(); const e = bip("accepted"); await idle(20); await document.querySelector(".pune").querySelectorAll("button").at(-1).fire("click"); await idle(20); const shut = banda(); await mai(); out["крестик — тот же отказ: окно браузера не открывалось, пункт остался"] = [shut, e.cerut, !!find(W.M23), phones()[0].ecran]; };
S["значок: браузер молчит"] = async () => {
  world(); locul(false); await place("c1", "Clinica Unu", "AAAA1111"); await first(); await idle(20); const was = banda(); N.tace(); await idle(20); const seen = banda(); if (seen) await press(W.M23); await idle(20); out["события нет — полоса ждёт четыре секунды, нажатие говорит, где это в меню"] = [was, seen, are("M24/3", "M23")]; await mai(); out["в «Mai mult» — та же подсказка"] = are("M22", "M24/3");
  const e = bip("accepted"); await idle(20); const iar = are("M23", "M24/3"); await acasa(); const sus = are("M23", "M24/3"); await press(W.M23); await idle(20); out["событие пришло после подсказки — кнопка вернулась и зовёт окно браузера"] = [iar, sus, e.cerut];
  void open(); await typed("402917"); await synced(); N.tace(); await idle(20); out["уже поставили — вкладка, открытая заново, не предлагает"] = [banda(), phones()[0].ecran];
};
S["значок: окно не открылось"] = async () => { world(); locul(false); await place("c1", "Clinica Unu", "AAAA1111"); await first(); bip(""); await idle(20); await press(W.M23); await idle(20); out["браузер окна не дал — подсказка про меню, а не тишина"] = [banda(), ...are("M24/3")]; };
S["значок: открыто из него"] = async () => {
  world(); locul(false); await place("c1", "Clinica Unu", "AAAA1111"); await first(); const n = sent("link/start").length, media = globalThis.matchMedia; const r = open(); globalThis.matchMedia = () => ({ matches: true }); await until(() => document.querySelector("div.pad"), "PIN из значка"); const pinul = [!!document.querySelector("div.pad"), text().includes(W.L1)]; await typed("402917"); await r; await synced(); bip("accepted"); N.tace(); await idle(20);
  const b = banda(); await mai(); out["из значка — сразу PIN, подключать заново не просят; ставить не предлагают"] = [pinul, sent("link/start").length - n, b, !!find(W.M23)]; out["браузер отказал — сказано и можно попросить снова"] = are("M22/3"); await press(W.M22); await idle(30); const nu = are("M22/4")[0]; locul(true); await press(W.M22); await idle(30); out["снова отказал — сказано; согласился — строка сменилась"] = [nu, are("M21", "M21/2", "M22")]; globalThis.matchMedia = media;
};
S["значок: данные уже сбережены"] = async () => { world(); locul(true); await place("c1", "Clinica Unu", "AAAA1111"); await first(); bip("accepted"); N.tace(); await idle(20); const b = banda(); await mai(); out["сбережены и во вкладке — полосы нет, строка это говорит, пункт установки есть"] = [b, are("M21", "M22"), !!find(W.M23)]; };
S["значок: браузер не говорит"] = async () => { const got = []; for (const f of [async () => { throw new Error("no"); }, async () => undefined]) { world(); locul(f); await place("c1", "Clinica Unu", "AAAA1111"); await first(); await mai(); got.push(are("M22/6", "M21", "M22")); } out["ответа нет — ни «protejate», ни «nu sunt protejate»"] = got; };
S["значок: iPhone"] = async () => {
  world(); locul(false); const ua = nav.userAgent; nav.userAgent = "iPhone"; await place("c1", "Clinica Unu", "AAAA1111"); nav.standalone = true; await first("AAAA1111", "402917", { ios: "1" }); N.tace(); await idle(20); const b = banda(); await mai(); out["iPhone: ни полосы, ни новых строк"] = [b, are("M21", "M22", "M22/6", "M23")]; delete nav.standalone; nav.userAgent = ua;
  locul(async () => false, async () => { nav.asked.push("persist"); throw new Error("no"); });
};
S["поиск открыт раньше карточки клиники"] = async () => {
  world(); const c = await place("c1", "Clinica Unu", "AAAA1111"), id = numar(c.keys.fise, "clinica", ""); c.hide.add(id); const run = linkIt("AAAA1111"); await pin("402917"); await pin("402917"); await working(); await run; await find1("vera"); await says("Vera"); const was = await find1("vera");
  c.hide.clear(); c.pulse("fise"); let k = 0; await until(() => (k++ % 50 || (on.online || []).forEach((f) => f()), /0\d{3} \d\d \d{3}/.test(text())), "телефон по-местному");
  out["строка поиска ломается только после точки-разделителя"] = [...app().walk()].filter((e) => e.tag === "span" && e.textContent.includes("dosar")).map((e) => e.textContent.split(" ").map((x) => x.replace(/\u00a0/g, "_")));
  out["карточка клиники приехала — телефоны в открытом поиске по-местному"] = [was.includes("+373"), text().includes("+373")];
  const { h } = await import("./tel-ui.mjs?cratima"), t = h("p", {}, "Nu s-a salvat, 10-12 ian.").textContent; out["дефис внутри слова строку не рвёт, между цифрами — рвёт"] = t.replace(/\u2060/g, "|");
};
S["смена сцены посреди догона"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111"); await first(); const was = lost.length, wire = globalThis.fetch, seen = []; let free; const gate = new Promise((r) => { free = r; });
  globalThis.fetch = async (url, o) => { seen.push(url); await gate; return wire(url, o); }; N.by.AAAA1111.pulses(); await until(() => { N.every[20000](); return seen.length; }, "догон в пути");
  world(); globalThis.fetch = wire; free(); await new Promise((r) => real.set(r, 100)); out["страница прошлой сцены закрыта: её догон ничего не роняет и не рисует"] = [lost.length - was, !!document.querySelector(".tabs")];
};
for (const [name, f] of Object.entries(S)) { try { await f(); } catch (e) { patience = 60; out["СЦЕНАРИЙ " + name] = [String(e.stack).slice(0, 1500)]; } }
out["ни на одном экране нет false, undefined, null и пустых скобок"] = [...dirty]; out["отказов, которых никто не ждал, нет"] = lost;
process.stdout.write(JSON.stringify(out)); process.exit(0);
"""

_APP_WANT = {
    "до PIN ключ телефона на диск не ложится": [0, False, False],
    "слабый и несовпавший PIN до сервера не доходят": [0, 0],
    "на диске: ни PIN, ни ключа, ни имён; закрытого ключа открытым нет": [[], 'at clinic id iter kid last my name pk salt tel wd wsk'],
    "в сеть не ушли ни PIN, ни обёртки, ни соль": [],
    "поиск нашёл": [True, True],
    "адрес чист": [[]],
    "замок через 5 минут; без сети PIN сверяет половина в памяти": [True, True],
    "спрятали на минуту: заслонка сразу, потом PIN": ['ascuns', True],
    "пять неверных без сети — половина стёрта": [True],
    "сутки без сервера — и половины нет": [True],
    "часы перевели назад — срок вышел": [True],
    "закрыто и открыто без сети — просит интернет": [True, True, True],
    "с сетью — вход и поиск": [True],
    "десятый неверный — телефон стёрт": [0, ['dentpilot-rez'], True],
    "PIN сменён: новая соль и обёртка, прежний ключ телефона тот же": [True, True, True, False],
    "входит только новый": [True],
    "при смене в сеть уходят только доказательства": [[], ['ce', 'dovada', 'tel', 'vechi']],
    "смену оборвало после ответа сервера — прежний PIN открывает, и об этом сказано": [True, True],
    "со смены PIN уходят стрелкой и кнопкой телефона": [[True, True, True, True], True, 1],
    "вкладки не копят «Назад»": [1, 0, True, True],
    "PIN сменили в соседнем окне — строка цела, новый PIN подходит сразу": [True, 10],
    "вернулись к списку клиник без сети — своя открывается": [True],
    "опцию выключили — к другой клинике есть выход": [1, '/app/zi'],
    "сервер просит подождать — телефон не отключён": [1, 0],
    "права пришли после открытия — день показан сам": [True],
    "две клиники друг друга не видят, у каждой свой PIN": [True, False, False, True],
    "стёрли одну при молчащем сервере — вторая цела": ['c2', 1, '/app/zi'],
    "без сети пункт на месте и говорит, что нужен интернет": [True, 0, True],
    "«Leagă și altă clinică» открывает поле кода": ["/app/leaga"],
    "передумал — назад, первая клиника не тронута": ["/app/zi", 1, True],
    "чужой код ничего не портит": [True, 1, True],
    "вторая клиника подключена из «Mai mult»; PIN и данные первой на месте": [2, True, True],
    "отказ → слово, стёрто ли, открыт ли экран": {'phone_off': [0, False], 'opt_off': [0, False], 'phone_lipsa': [1, False], 'opt_neplatit': [1, False], 'license_off': [1, False], 'prea_multi': [1, False], 'key_changed': [1, True], 'se_verifica': [1, True], 'depozit_off': [1, True], 'slow_down': [1, True], 'ceva_nou': [1, True]},
    "«подождите» — ждём, сколько сказано": [0],
    "сервер телефона не знает — клинику убирают руками, после вопроса": [1, 0, 0],
    "палец включён, секрет и вход в сеть и на диск не ушли": [True, [], False],
    "вход пальцем": [True],
    "палец не сработал — PIN": [True],
    "половины пальца на сервере нет — входят по PIN, телефон цел": [1],
    "без сети — только тем способом, чья половина в памяти": [True],
    "тот же секрет без записи этого телефона не открывает ничего": ['open'],
    "выключили и включили: два ключа — два пользователя, служба не узнаёт человека": [2, 2, True],
    "с пальцем поля запросов те же": ['ce', 'dovada', 'tel'],
    "датчик есть, а секрета нет — не включён и сказано": [True, None, True, 0],
    "без файла пальца всё работает, переключателя нет": [True, True],
    "хранить просим только из значка; отказ ничего не ломает": [0, ['persist'], True],
    "событие пришло до PIN — сбережено: полоса на дне, на других вкладках её нет, нажатие зовёт окно браузера": [[1, False], [True, True, True], False, 1, False],
    "поставили — сказано открыть с него, браузер спрошен заново, и строка говорит его ответ": [[True, False], ["persist"], [True, False, False]],
    "отказались — полосы больше нет и с новым событием, пункт в «Mai mult» остался": [False, True, False, False, True],
    "открыли заново — не предлагаем": False,
    "подключили вторую клинику — отказ помнит телефон, а не клиника": False,
    "из «Mai mult» поставить можно и после отказа": True,
    "крестик — тот же отказ: окно браузера не открывалось, пункт остался": [False, 0, True, "nu"],
    "события нет — полоса ждёт четыре секунды, нажатие говорит, где это в меню": [False, True, [True, False]],
    "в «Mai mult» — та же подсказка": [True, True],
    "событие пришло после подсказки — кнопка вернулась и зовёт окно браузера": [[True, False], [True, False], 1],
    "уже поставили — вкладка, открытая заново, не предлагает": [False, "da"],
    "браузер окна не дал — подсказка про меню, а не тишина": [True, True],
    "из значка — сразу PIN, подключать заново не просят; ставить не предлагают": [[True, False], 0, False, False],
    "браузер отказал — сказано и можно попросить снова": [True],
    "снова отказал — сказано; согласился — строка сменилась": [True, [True, True, False]],
    "сбережены и во вкладке — полосы нет, строка это говорит, пункт установки есть": [False, [True, False], True],
    "ответа нет — ни «protejate», ни «nu sunt protejate»": [[True, False, False]] * 2,
    "iPhone: ни полосы, ни новых строк": [False, [False] * 4],
    "строка не записалась — телефон снят и у клиники": [1, 0, 0],
    "строка поиска ломается только после точки-разделителя": [['0600_00_002_·', 'n._1990_·', 'dosar_101']],
    "карточка клиники приехала — телефоны в открытом поиске по-местному": [True, False],
    "дефис внутри слова строку не рвёт, между цифрами — рвёт": "Nu s-|a salvat, 10-12 ian.",
    "страница прошлой сцены закрыта: её догон ничего не роняет и не рисует": [0, True],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}


def _files(run: str) -> dict:
    with on():
        page = _page_data(tel_page.page())
    js = {n: _src(p) for n, p in tel_page.JS.items() if n not in ("ui", "store")}
    return {"run.js": 'import("./run.mjs").catch((e) => { console.error(e); process.exit(1); });', "run.mjs": run, "page.json": json.dumps(page, ensure_ascii=False),
            **{f"{n}.mjs": t for n, t in js.items()}, "tel.mjs": _src(tel_page.TEL_JS), "tel-ui.mjs": _src(tel_page.JS["ui"]), "store.mjs": _src(tel_page.JS["store"]),
            "real.mjs": _src(catalog_page.SEAL_JS), "dom.mjs": _DOM, "idb.mjs": _IDB, "clinic.mjs": _CLINIC, "wire.json": json.dumps(LINK),
            "fake-store.mjs": "const S = globalThis.STORE; export const { all, get, put, del, works, sweep, forget, link } = S;",
            "seal.mjs": 'export * from "./real.mjs";\nexport const openChei = async ({ seq, seen, ct }) => { if (!(seq > seen)) throw new Error("bind"); return JSON.parse(ct); };\n'}


def _play(res: Result, run: str, want: dict, what: str) -> None:
    files = _files(run)
    out = _node(res, files.pop("run.js"), files)
    if out is None:
        return
    for name, must in want.items():
        res.check(f"{what}: {name}", out.get(name), must)
    res.check(f"{what}: проверка знает каждый ответ скрипта", {k: v for k, v in out.items() if k not in want}, {})


def suite_link(res: Result) -> None:
    """Подключение: цифры сходятся с программой, подменённый ключ не принят, до PIN на диске пусто."""
    _play(res, _LINK_RUN, _LINK_WANT, "подключение")


def suite_cards(res: Result) -> None:
    """Копия: приём порциями, потерянное и старое, смена ключа, поиск, две клиники."""
    _play(res, _CARDS_RUN, _CARDS_WANT, "копия")


def suite_app(res: Result) -> None:
    """Приложение целиком: PIN, замок, палец, отказы сервера."""
    _play(res, _APP_RUN, _APP_WANT, "телефон")


# Те же приложение и облако, что в _APP_RUN; память телефона по приказу сцены отказывает или молчит.
_WIPE_SCENES = r"""const S = {}, realOpen = indexedDB.open; let how = "", where = () => true; const mem = new Map(); let closed = false; patience = 400;
Object.defineProperty(globalThis, "localStorage", { configurable: true, value: Object.fromEntries(["getItem", "setItem", "removeItem"].map((k) => [k, (n, v) => {
  if (closed) throw new Error("closed"); return k === "getItem" ? mem.get(n) ?? null : k === "setItem" ? void mem.set(n, String(v)) : void mem.delete(n); }])) });
indexedDB.open = (name) => {
  const req = {}; if (how === "не открывается" && where(name, [], "")) return req;
  const inner = realOpen(name); inner.onupgradeneeded = () => { req.result = inner.result; req.onupgradeneeded?.(); };
  inner.onsuccess = () => { const db = req.result = inner.result, tx = db.transaction;
    db.transaction = (s, mode) => { if (!how || !where(name, [].concat(s), mode)) return tx(s); if (how === "отказ") throw new Error("base"); return { objectStore: () => new Proxy({}, { get: () => () => ({}) }) }; };
    req.onsuccess?.(); };
  return req;
};
const cards = (n) => n.startsWith("dentpilot-zi-"), zi = () => [...idb.disk.keys()].filter(cards).length, broken = (mode, at = () => true) => { how = mode; where = at; N.fast = mode === "молчит" || mode === "не открывается"; };
const start = async (two = false) => { how = ""; closed = false; mem.clear(); world(); nav.onLine = true; await place("c1", "Clinica Unu", "AAAA1111"); if (two) await place("c2", "Clinica Doi", "BBBB2222"); if (two) await first("BBBB2222", "135790"); await first(); await until(() => phones().every((p) => "tel" in p), "строка телефона"); await idle(20); };
const hit = async (code) => { N.answer = { "copy/cur": code }; await until(() => { N.every[20000](); return !document.querySelector(".tabs"); }, "экран закрыт"); await until(() => find(W.L1) || find(W.M11) || find(W.Z14), "кнопка на экране отказа"); };
const lies = () => /(?<!nu )s-au șters/.test(text()), seen = (...w) => w.map((x) => text().includes(W[x]) || !!find(W[x]));
S["стёрлось"] = async () => {
  const got = {}; for (const code of ["phone_off", "opt_off", "half_gone"]) { await start(); await hit(code); got[code] = [phones().length, zi(), mem.size, lies(), !!find(W.M2)]; }
  out["стёрлось — сказано, что стёрто, отметки не осталось"] = got;
};
for (const [mode, tag] of [["отказ", "база отказала"], ["молчит", "база молчит"]]) S[tag] = async () => {
  const got = {}; for (const code of ["phone_off", "opt_off", "half_gone"]) { await start(); broken(mode); await hit(code); got[code] = [phones().length, lies(), ...seen("M2/2", "M2", "L1")]; }
  out[`${tag} — экран и кнопки на месте, «стёрто» не сказано`] = got;
  await press(W.M2); await until(() => find(W.M2), "кнопка снова"); const still = [phones().length, lies(), ...seen("M2")]; broken(""); await press(W.M2); await until(() => !phones().length, "стёрто со второго раза"); await until(() => !find(W.M2), "кнопки больше нет");
  out[`${tag}, потом ответила — стирает кнопка того же экрана`] = [...still, zi(), mem.size, ...seen("P11", "M2/2")];
};
S["следующее открытие"] = async () => {
  for (const [tag, net] of [["без сервера", false], ["с сервером", true]]) {
    await start(); broken("отказ"); await hit("opt_off"); const left = [phones().length, zi()]; broken(""); nav.onLine = net; N.down = !net; const n = N.log.length;
    open(); await until(() => document.getElementById("cod") || document.querySelector("div.pad") || find(W.Z14), "первый экран"); out[`следующее открытие ${tag} — стёрто раньше любого экрана`] = [...left, phones().length, zi(), mem.size, N.log.length - n, !!document.getElementById("cod")]; }
};
S["и при следующем открытии база не отвечает"] = async () => {
  const got = {}; for (const mode of ["отказ", "молчит", "не открывается"]) { await start(); broken("отказ"); await hit("phone_off"); broken(mode); open(); await says(W.M6); got[mode] = [phones().length, lies(), ...seen("M2/2", "M2", "L1")]; broken(""); await press(W.M2); await until(() => !phones().length, "стёрто"); got[mode].push(zi(), mem.size); }
  out["база не отвечает и при следующем открытии — тот же экран с кнопкой"] = got;
};
S["отметку записать негде"] = async () => {
  await start(); closed = true; broken("отказ"); await hit("phone_off"); broken(""); N.answer = null; N.phones = {}; open(); await pin("402917"); await says(W["M6/2"]); out["отметку записать негде — стирает новый отказ сервера"] = [phones().length, zi()];
};
S["вторая клиника"] = async () => {
  await start(true); broken("отказ", (n) => n.includes("t_c1")); await hit("opt_off"); const at = [phones().length, ...seen("M2", "M11")]; await press(W.M11); at.push(location.went.at(-1)); N.answer = null;
  const r = open(); await says("Clinica Doi"); at.push(!!document.querySelector("div.pad"), phones().length); await typed("135790"); await r; at.push((await find1("vera")).includes("Vera")); broken(""); open(); await says("Clinica Doi"); at.push(phones().length, zi());
  out["одна клиника не стирается — другая открывается, а первую стирает каждое открытие"] = at;
};
S["стирают руками"] = async () => {
  for (const mode of ["отказ", "молчит"]) { await start(); await press(W["Z1/4"]); broken(mode); await press(W.M2); await says(W.M3); await press(W.M2); await says(W["M2/2"]); const at = [phones().length, lies(), ...seen("M2")]; broken(""); const n = location.went.length; await press(W.M2); await until(() => location.went.length > n, "ушли на начало");
    out[`стирают руками, база: ${mode}`] = [...at, phones().length, zi(), mem.size, location.went.at(-1)]; }
};
S["замок и открытие"] = async () => {
  const got = {}; for (const mode of ["отказ", "молчит"]) {
    await start(); broken(mode); await idleFor(300001); await says(W.Z13); got["замок, " + mode] = seen("Z14");
    await start(); open(); await until(() => document.querySelector("div.pad"), "PIN"); broken(mode, cards); await pin("402917"); await says(W.Z13); got["чтение копии, " + mode] = seen("Z14");
    await start(); broken(mode); open(); app().append(W.L14); await until(() => !text().includes(W.L14), "заготовка снята"); out["пока база молчит, страница не говорит, что браузер не подходит"] = [true]; await says(W.L14); got["начало, " + mode] = seen("L14");
    await start(); broken(mode, (n, s) => s.includes("links")); open("/app/leaga"); await until(() => document.getElementById("cod"), "поле кода"); got["уборка перед подключением, " + mode] = true; }
  out["замок, открытие и подключение при больной базе — экран есть"] = got;
};
S["обычный опрос"] = async () => {
  const got = {}, c = () => N.by.AAAA1111, zi1 = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Chisinau" }).format(new Date()), polls = () => sent("copy/cur").length, puls = () => { N.every[20000](); return true; };
  for (const mode of ["молчит", "не открывается"]) {
    await start(); if (mode === "не открывается") { const r = open(); await until(() => document.querySelector("div.pad"), "PIN"); await typed("402917"); await r; await synced(); await idle(20); }
    broken(mode, cards); c().put("zi:ana", "zi", zi1, { zi: zi1, med: "ana", viz: [{ id: 91, c: "x", m: 600, d: 30, st: "confirmed", p: { id: 1, n: "Nou Venit" } }] }); c().pulse("zi:ana"); puls(); await until(() => polls() > 0, "опрос пошёл"); await new Promise((r) => real.set(r, 700));
    broken(""); const n = polls(); let k = 0; await until(() => (k++ % 25 || puls()) && polls() > n, "опрос жив"); await says("Nou Venit"); got[mode] = [polls() > n, !!document.querySelector(".tabs"), phones().length, zi()]; }
  out["база молчала посреди опроса — следующий проходит без замка, карточка на экране"] = got;
};
S["смена PIN"] = async () => {
  await start(); await press(W["Z1/4"]); broken("отказ", (n, s, m) => m === "readonly"); await press(W["M1/4"]); await says(W.P19); broken("отказ", (n, s, m) => m === "readwrite"); await pin("402917"); await says(W.P1); await pin("135790"); await pin("135790"); await working();
  out["смена PIN при больной базе — рабочий экран и слова о неудаче"] = [text().includes(W.Z13), phones()[0].schimb ?? false]; broken(""); const r = open(); await typed("402917"); await r; out["PIN остался прежним"] = [true];
};
S["подключают заново"] = async () => {
  await start(); const old = phones()[0].id; broken("отказ", (n) => n.includes(old)); await first("AAAA1111", "135790"); const at = [phones().length, phones()[0].id !== old, idb.disk.has("dentpilot-zi-" + old)]; broken(""); open(); await until(() => document.querySelector("div.pad"), "PIN");
  out["прежняя копия не стирается — подключение проходит, копию стирает следующее открытие"] = [...at, idb.disk.has("dentpilot-zi-" + old), mem.size];
};
"""
_WIPE_WANT = {
    "стёрлось — сказано, что стёрто, отметки не осталось": {"phone_off": [0, 0, 0, True, False], "opt_off": [0, 0, 0, True, False], "half_gone": [0, 0, 0, False, False]},
    **{f"{tag} — экран и кнопки на месте, «стёрто» не сказано": {c: [1, False, True, True, True] for c in ("phone_off", "opt_off", "half_gone")} for tag in ("база отказала", "база молчит")},
    **{f"{tag}, потом ответила — стирает кнопка того же экрана": [1, False, True, 0, 0, True, False] for tag in ("база отказала", "база молчит")},
    **{f"следующее открытие {tag} — стёрто раньше любого экрана": [1, 1, 0, 0, 0, 0, True] for tag in ("без сервера", "с сервером")},
    "база не отвечает и при следующем открытии — тот же экран с кнопкой": {m: [1, False, True, True, True, 0, 0] for m in ("отказ", "молчит", "не открывается")},
    "отметку записать негде — стирает новый отказ сервера": [0, 0],
    "одна клиника не стирается — другая открывается, а первую стирает каждое открытие": [2, True, True, "/app/zi", True, 2, True, 1, 1],
    **{f"стирают руками, база: {m}": [1, False, True, 0, 0, 0, "/app/zi"] for m in ("отказ", "молчит")},
    "замок, открытие и подключение при больной базе — экран есть": {f"{k}, {m}": v for m in ("отказ", "молчит") for k, v in
        (("замок", [True]), ("чтение копии", [True]), ("начало", [True]), ("уборка перед подключением", True))},
    "пока база молчит, страница не говорит, что браузер не подходит": [True],
    "база молчала посреди опроса — следующий проходит без замка, карточка на экране": {m: [True, True, 1, 1] for m in ("молчит", "не открывается")},
    "смена PIN при больной базе — рабочий экран и слова о неудаче": [True, False],
    "PIN остался прежним": [True],
    "прежняя копия не стирается — подключение проходит, копию стирает следующее открытие": [1, True, True, False, 0],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}


def _wipe_run() -> str:
    """Сцены _WIPE_SCENES в мире _APP_RUN: у каждой открытой заново страницы и своя память о базах."""
    head, rest = _APP_RUN.split("const S = {};\n")
    for was, now in (('store: "./store.mjs"', 'store: fresh("store")'), ("(ms === 1500 ? 5 : 1e6)", "(ms === 1500 ? 5 : N.fast && ms <= 30000 ? 60 : 1e6)")):
        assert head.count(was) == 1, was
        head = head.replace(was, now)
    return head + _WIPE_SCENES + rest[rest.index("for (const [name, f] of Object.entries(S))"):]


def suite_wipe(res: Result) -> None:
    """Память телефона отказала или молчит: отказ сервера, стирание, замок и открытие всегда кончаются экраном."""
    _play(res, _wipe_run(), _WIPE_WANT, "больная база")


# Часы здесь — кнопка: `pas()` звонит всеми заведёнными сроками сразу, как телефон, проснувшийся после долгого сна.
_TERM_RUN = r"""
import * as idb from "./idb.mjs";
let bells = new Map(), n = 0, how = "", opens = 0, cut = 0, late = null; const out = {}, turn = () => new Promise((r) => setImmediate(r)), calm = async () => { for (let i = 0; i < 12; i++) await turn(); };
globalThis.setTimeout = (f) => { bells.set(++n, f); return n; }; globalThis.clearTimeout = (t) => { bells.delete(t); };
const pas = async () => { const all = [...bells.values()]; bells = new Map(); all.forEach((f) => f()); await calm(); }, open = indexedDB.open;
indexedDB.open = (name) => { opens += 1; const inner = open(name), req = {}, mode = how; inner.onupgradeneeded = () => { req.result = inner.result; req.onupgradeneeded(); };
  inner.onsuccess = () => { const db = req.result = inner.result, tx = db.transaction; db.transaction = (s) => {
    if (how === "молчит") return { objectStore: () => new Proxy({}, { get: () => () => ({}) }), abort: () => { cut += 1; } };
    const t = tx(s); if (how === "долго") { let done; Object.defineProperty(t, "oncomplete", { set(f) { done = f; }, get: () => () => { late = done; } }); } return t; };
    if (mode === "не открывается") late = () => req.onsuccess(); else req.onsuccess(); }; return req; };
const store = await import("./store.mjs"), c = store.copy("t1"), row = (id) => ({ id, ct: "x" }), said = (p) => { const s = { v: "" }; p.then(() => { s.v = "да"; }, (e) => { s.v = e.message; }); return s; };
const had = (id) => idb.rows("dentpilot-zi-t1", "cards").some((x) => x.id === id);
{ how = "долго"; const seen = []; for (let i = 0; i < 9; i++) { const s = said(c.save({ cards: [row("a" + i)] })); await calm(); for (let k = 0; k < 5; k++) await pas(); const wait = s.v; late(); await calm(); seen.push(wait + s.v); }
  out["первый приём на слабом телефоне: девять порций по пять шагов — все на месте"] = [new Set(seen).size, seen[0], idb.rows("dentpilot-zi-t1", "cards").length, opens]; }
{ how = "молчит"; const s = said(c.put("cards", row("b"))), at = []; await calm(); for (let k = 0; k < 6; k++) { at.push(s.v); await pas(); } how = ""; const was = opens, next = said(c.put("cards", row("c"))); await calm();
  out["база молчит: шесть шагов — и отказ, запись отозвана, следующая — по новому соединению"] = [at.join(""), s.v, cut, next.v, opens - was, had("b"), had("c")]; }
{ const c2 = store.copy("t2"); how = "не открывается"; const s = said(c2.put("cards", row("d"))); await calm(); for (let k = 0; k < 6; k++) await pas(); how = ""; late(); await calm();
  out["база открылась после отказа — в неё уже не пишем"] = [s.v, idb.rows("dentpilot-zi-t2", "cards").length]; }
{ const s = said(store.soon(new Promise(() => {}))); await pas(); out["у общей базы срок прежний, один шаг"] = [s.v]; }
out["после ответа часы сняты"] = bells.size;
process.stdout.write(JSON.stringify(out));
"""
_TERM_WANT = {
    "первый приём на слабом телефоне: девять порций по пять шагов — все на месте": [1, "да", 9, 1],
    "база молчит: шесть шагов — и отказ, запись отозвана, следующая — по новому соединению": ["", "timeout", 1, "да", 1, False, True],
    "база открылась после отказа — в неё уже не пишем": ["timeout", 0],
    "у общей базы срок прежний, один шаг": ["timeout"],
    "после ответа часы сняты": 0,
}


def suite_term(res: Result) -> None:
    """Срок у базы клиники: молчание кончается отказом, долгая работа и сон телефона — нет."""
    _play(res, _TERM_RUN, _TERM_WANT, "срок базы")


SUITES = [
    ("Телефон сотрудника: страница, файлы, политика", suite_pages),
    ("Телефон сотрудника: вход /app по кукам, плитка кабинета", suite_home),
    ("Телефон сотрудника: слова и значки", suite_words),
    ("Телефон сотрудника: значок и работа без сети", suite_icon),
    ("Телефон сотрудника: выключено — его нет", suite_off),
    ("Телефон сотрудника: подключение в node", suite_link),
    ("Телефон сотрудника: копия картотеки в node", suite_cards),
    ("Телефон сотрудника: PIN, замок, палец и отказы в node", suite_app),
    ("Телефон сотрудника: память телефона отказала, в node", suite_wipe),
    ("Телефон сотрудника: память телефона — срок у базы клиники, в node", suite_term),
]
