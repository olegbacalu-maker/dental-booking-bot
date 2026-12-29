"""Страницы телефона брони: адреса, `/app`, плитка кабинета и скрипты, исполненные в node."""
import json
import re
import sys

from harness import CLOUD, ROOT, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import auth, catalog_page, rez_page, views  # noqa: E402
from test_branches import DIRECTOR, _enter, _register, _sql  # noqa: E402
from test_patient import _node  # noqa: E402
from test_phones import KINDS, K1, _post, _prog, link_http, on, switched  # noqa: E402

PAGES = (rez_page.LEAGA, rez_page.REZERVARE)
SCRIPTS = (rez_page.STORE_JS, rez_page.UI_JS, rez_page.LEAGA_JS, rez_page.REZ_JS)
LINK = json.loads((ROOT / "tests" / "fixtures" / "app_wire.json").read_text(encoding="utf-8"))


def _src(path: str) -> str:
    return catalog_page.asset(path).decode("utf-8")


def suite_pages(res: Result) -> None:
    """Страницы и файлы: политика, вечный кеш, ни имени пациента, ни разметки из строк, ни адреса с часом."""
    with switched() as env, Server(env=env, log_level="info") as s:
        anon = Client(s.url)
        for p in PAGES:
            r = anon.get(p)
            csp = r.headers.get("content-security-policy", "")
            res.check(f"{p}: открыта без входа, в кеш не ложится, строковых скриптов и стилей нет",
                      (r.status, "no-store" in r.headers.get("cache-control", ""), "unsafe-inline" in csp, "script-src 'self'" in csp,
                       re.findall(r"<script(?![^>]*src=)|<style|\sstyle=|\son\w+=", r.body)), (200, True, False, True, []))
            res.check(f"{p}: куку не ставит", r.headers.get("set-cookie"), None)
            urls = re.findall(r"(?:src|href|data-(?:store|seal|ui))='(/[^'#]+\?v=[^']+)'", r.body)
            res.check(f"{p}: каждый файл отдаётся и хранится вечно",
                      {u.split("?")[0] for u in urls if "immutable" not in anon.get(u).headers.get("cache-control", "")}, set())
            res.ok(f"{p}: файлы страницы нашлись", len(urls) >= 5, str(urls))
        res.check("«назад в кабинет» — только при открытом кабинете",
                  ("data-cont=''" in anon.get(rez_page.REZERVARE).body, "data-cont='/cont'" in _enter(s, DIRECTOR).get(rez_page.REZERVARE).body), (True, True))
    js = {p: _src(p) for p in SCRIPTS}
    res.check("ни одной разметки из строк", [p for p, t in js.items() if re.search(r"innerHTML|outerHTML|insertAdjacent|document\.write|eval\(|new Function", t)], [])
    res.check("поле ввода одно — код с компьютера", [(p, m) for p, t in js.items() for m in re.findall(r"h\(\"(?:input|textarea)\"[^,]*, \{ id: \"(\w+)\"", t)],
              [(rez_page.LEAGA_JS, "cod")])
    res.check("полей ввода без id нет", sum(len(re.findall(r'"(?:input|textarea)"', t)) for t in js.values()), 1)
    asked = {u for t in js.values() for u in re.findall(r"/app/api/[^\"`]*", t)}
    res.check("в адресах запросов — только номер телефона и номер часов", {u for u in asked if "${" in u}, {"/app/api/rez?tel=${encodeURIComponent(id)}&have=${have}"})
    res.check("адрес страницы скрипт меняет только на чистый", {m for t in js.values() for m in re.findall(r"(?:push|replace)State\(([^;]*)\);", t)},
              {'null, "", location.pathname', 'next, ""'})
    res.ok("в журнал браузера не пишет", not any("console." in t for t in js.values()))


def suite_home(res: Result) -> None:
    """`/app` по кукам: кабинет, телефон брони, прочие; плитка кабинета — у телефона этой клиники и у чужого."""
    with switched() as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        _register(s, c)
        _sql(s, "UPDATE subscriptions SET tier='premium'")
        _sql(s, "UPDATE clinics SET renew_token='tok-c1'")
        anon, tel = Client(s.url), Client(s.url)
        _post(anon, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        res.ok("плитка без телефона: подключить, со строкой «сперва»", f"href='{rez_page.LEAGA}'" in (p := c.get("/cont").body) and rez_page.T["T2"] in p)
        pid = link_http(anon, tel)
        go = lambda cl: ((r := cl.get("/app")).status, r.location)      # noqa: E731
        res.check("/app: чужой — экран пациента, телефон брони — день врача, кабинет — кабинет",
                  (go(anon), go(tel), go(c)), ((200, ""), (303, rez_page.REZERVARE), (303, "/cont")))
        res.ok("/app без кук о коде молчит и при открытых бронях", anon.get("/app").body == catalog_page.welcome() and rez_page.LEAGA not in catalog_page.welcome())
        for lang, word in (("", "Leagă-l cu codul din program"), ("?lang=ru", "Подключите его кодом из программы")):
            login = anon.get("/cont/login" + lang).body
            line = re.search(r"<p class='rez-in[^>]*>.*?</p>", login)
            res.check(f"вход кабинета{lang}: код — одной строкой, ниже обоих входов", (login.count(rez_page.LEAGA), line is not None and word in line.group(0),
                      max(login.find("/auth/google"), login.find("/cont/login/email")) < (line.start() if line else 0)), (1, True, True))
        tel.jar.set_cookie(next(k for k in c.jar if k.name == auth.ACCOUNT_COOKIE))
        res.check("кабинет и телефон брони вместе — кабинет", go(tel), (303, "/cont"))
        page = tel.get("/cont").body
        res.ok("плитка подключённого ведёт в день своей клиники", f"href='{rez_page.REZERVARE}#{pid}'" in page and rez_page.T["T2"] not in page)
        res.ok("плитка стоит над вкладками", 0 < page.find("class='rez-tile") < page.find("class='ctabs'"))
        _sql(s, "UPDATE phones SET off_at='2026-12-01T00:00:00Z'")
        tel.jar.clear(domain="127.0.0.1", path="/", name=auth.ACCOUNT_COOKIE)
        res.check("отключённый телефон снова видит экран пациента", go(tel), (200, ""))
    with on():
        res.ok("iPhone закрыт — строка кода на нём скрыта", "no-ios" in views._rez_entry("ro") and "html.pwa-ios .rez-in.no-ios{display:none}" in views._REZ_CSS)
        res.ok("iPhone закрыт — плитка на нём скрыта", "no-ios" in views._rez_tile([]) and "html.pwa-ios .rez-tile.no-ios," in views._REZ_CSS)
    with on(ios=True):
        res.ok("iPhone открыт — плитка и строка кода видны", "no-ios" not in views._rez_tile([]) + views._rez_entry("ro"))


def suite_off(res: Result) -> None:
    """Брони выключены: новых страниц нет, вход и кабинет о них не знают."""
    from test_catalog import _switched
    res.check("плитки нет", views._rez_tile([{"key": "x", "rez": True, "own": True}]), "")
    with _switched(True) as env, Server(env=env) as s:
        anon = Client(s.url)
        nowhere = anon.get("/nu-exista").body
        res.check("страниц и файлов нет", {p for p in (*PAGES, *rez_page.MEDIA) if ((r := anon.get(p)).status, r.body) != (404, nowhere)}, set())
        res.ok("/app — прежний экран", anon.get("/app").body == catalog_page.welcome() and rez_page.LEAGA not in catalog_page.welcome())
        res.check("вход кабинета о коде не знает", [w for w in ("rez-in", rez_page.LEAGA, "codul din program") if w in anon.get("/cont/login").body], [])
        c = _enter(s, DIRECTOR)
        _register(s, c)
        body = c.get("/cont").body
        res.check("в кабинете ни плитки, ни её стилей", [w for w in ("rez-tile", rez_page.LEAGA, rez_page.REZERVARE) if w in body], [])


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
  globalThis.location = { hash, pathname: "/app/pagina", went: [], replace(u) { this.went.push(u); }, reload() {} };
  globalThis.history = { state: null, length: 1, log: [], pushState(s, _, u) { this.state = s; this.log.push(u ?? null); }, replaceState(s, _, u) { this.log.push(u); location.hash = ""; }, back() {} };
  return doc;
}
export const mem = () => { const all = {}; return { KEEP_SNAP: 3 * 864e5, dump: all,
  all: async (s) => structuredClone(Object.values(all[s] || {})), get: async (s, k) => structuredClone(all[s]?.[k]),
  put: async (s, r) => { (all[s] ||= {})[r.id ?? r.k ?? r.lid ?? r.phone] = structuredClone(r); }, del: async (s, k) => { delete all[s]?.[k]; },
  works: async () => true, sweep: async () => {}, forget: async (id) => { delete all.phones[id]; }, link: async (r) => { (all.phones ||= {})[r.id] = r; } }; };
export const idle = async (n = 60) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };
"""

_RUN = r"""
import { dom, mem, idle, El } from "./dom.mjs";
import * as real from "./seal.mjs";
import { readFileSync } from "node:fs";
const page = JSON.parse(readFileSync("page.json", "utf8")), W = JSON.parse(page.t), out = {}, timers = new Map();
let off = 0, tn = 0, n = 0, net = "ok";
const clock = Date.now; Date.now = () => clock() + off;
globalThis.setTimeout = (f, ms) => { timers.set(++tn, [f, ms]); return tn; }; globalThis.clearTimeout = (id) => timers.delete(id);
Object.defineProperty(globalThis, "navigator", { value: { onLine: true, userAgent: "Android", maxTouchPoints: 5 }, configurable: true });
// ящик-двойник: видно, каким ключом закрыто и чьим открывают
globalThis.SEAL = { ...real, sealRezervare: async (o) => ({ kid: o.to, enc: "e", ct: JSON.stringify(o.body) }), openRaspuns: async (o) => { if (o.ct.from !== o.from || o.ct.id !== o.id) throw 0; return o.ct.body; },
  openOre: async (o) => { if (o.ct.from !== o.from || o.ct.phone !== o.phone) throw 0; return o.ct.body; } };
const zi = (d) => new Date(Date.parse(new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Chisinau" })) + d * 864e5).toISOString().slice(0, 10), iso = (ms = Date.now()) => new Date(ms).toISOString().slice(0, 19) + "Z";
const DAY = [[96, 216], [120, 132]];
const ore = (over = {}) => ({ v: 1, seq: 1, at: iso(), zi0: zi(0), clin: "x", tel: "+373 22 00 00 00", med: [["d1", "Dr. Unu"], ["d2", "Dr. Doi"]], z: [Array(14).fill(DAY), Array(14).fill(0)], ale: [], ...over });
const pin = (id, clinic, k = "K1") => ({ id, clinic, name: "Clinica " + clinic, kid: "kid" + k, pk: k, pair: { pk: "P", sk: 1 } });
let srv;
const reset = () => { off = 0; srv = { rows: [{ id: "t1", clinic: "c1", name: "Clinica c1", role: "director", kid: "kidK1", why: "", new: 0 }], snap: { t1: ore() }, from: "K1", items: [], sent: [], calls: [], seen: 0, seenAt: () => iso(), refuse: "" }; net = "ok"; };
const reply = (status, body) => ({ status, json: async () => body });
globalThis.fetch = async (url, o) => {
  const u = new URL(url, "http://x"), b = o.body ? JSON.parse(o.body) : null;
  srv.calls.push(u.pathname);
  if (net === "down" || (!b && net !== "ok")) throw new Error("net");
  if (u.pathname === "/app/api/rez" && !b) {
    if (!srv.rows.length) return reply(401, { ok: false, code: "phone_off" });
    const id = u.searchParams.get("tel") || srv.rows[0].id, s = srv.snap[id];
    return reply(200, { ok: true, now: iso(), push_key: "", phones: srv.rows, cur: { id, tel: "+373 22 00 00 00", seen: srv.seenAt(), push: false, items: srv.items.filter((i) => i.phone === id),
      ore: s ? { seq: s.seq, ok_at: s.ok_at || iso(), enc: "e", ct: { from: srv.from, phone: s.phone || id, body: s } } : null } });
  }
  if (u.pathname === "/app/api/rez") {
    if (srv.refuse) return reply(200, { ok: false, code: srv.refuse });
    if (net === "before") throw new Error("net");
    if (!srv.sent.some((x) => x.id === b.id)) { srv.sent.push(b); srv.items.push({ id: b.id, phone: b.phone, st: "wait", at: iso() }); }
    if (net === "after") throw new Error("net");
    return reply(200, { ok: true, st: "wait" });
  }
  if (u.pathname === "/app/api/rez/drop") { srv.items.find((i) => i.id === b.id).st = "dropped"; return reply(200, { ok: true }); }
  return reply(200, { ok: true });
};
const answer = (id, body) => { const i = srv.items.find((x) => x.id === id) || {}; i.st = "answered"; i.enc = "e"; i.ct = { from: srv.from, id, body: { v: 1, t: iso(), alt: [], ...body } }; };
let store, M;
async function open(pins, hash = "", keep = false) {
  if (!keep) { store = mem(); for (const p of pins) await store.put("phones", p); }
  globalThis.STORE = store; timers.clear();
  dom({ ...page, store: `./store.mjs?${++n}`, seal: "./fake.mjs", ui: "./ui.mjs" }, hash);
  M = await import(`./rezervare.mjs?${n}`);
  await idle();
}
const raw = (s = "#app") => document.querySelector(s)?.textContent.replace(/\s+/g, " ").trim() || "", text = (s) => raw(s).replace(/\u2060/g, "");
const press = async (word, box = "#app") => { const b = [...(document.querySelector(box)?.walk() || [])].filter((e) => ["button", "a"].includes(e.tag) && (e.a.id === word || e.textContent.trim() === word)).pop(); if (!b) return "нет кнопки"; await b.fire("click"); await idle(); return b.disabled ? "disabled" : ""; };
const tick = async () => { const [id, [f]] = [...timers].at(-1); timers.delete(id); await f(); await idle(); };
const has = (w) => text().includes(w);

// ---------- расчёт ----------
reset(); srv.rows = []; await open([]);
out["память пуста — на подключение"] = [location.went, srv.calls];
const day = DAY, g = (d, f) => JSON.stringify(M.gaps(d, f));
out["свободные промежутки"] = [g(day, 0), g(day, 121), g(day, 216), g(0, 0), g([[96, 144, 168, 216], []], 0), g([[96, 216], [96, 216]], 0), g([[96, 216], [90, 100, 98, 110]], 0)];
out["место касания"] = [M.place(day, 0, 97, 9), M.place(day, 0, 119, 9), M.place(day, 0, 125, 9), M.place(day, 0, 133, 9), M.place(day, 0, 215, 90), M.place(day, 101, 101, 3), M.place(day, 101, 98, 3)];
out["первый час"] = [M.first(day, 0, 9), M.first(day, 115, 9), M.first(day, 97, 9), M.first(day, 0, 90), M.first(0, 0, 3)];
const T0 = Date.parse("2027-01-04T10:00:00Z"), R = { id: "r1", st: "booked", zi: "2027-01-06", min: 600, len: 30, doc: "Dr. Unu", t: T0, at: T0 };
const S = (ale, at = T0 + 6e4) => ({ at: iso(at), zi0: "2027-01-04", med: [["d1", "Dr. Unu"], ["d2", "Dr. Doi"]], ale });
const st = (r, s) => { const x = M.settle(r, s); return [x.st, x.now ? [x.now.zi, x.now.min, x.now.len, x.now.doc] : null]; };
out["часы клиники о броне"] = { "перенесли": st(R, S([["r1", "moved", 3, 1, 144, 9]])), "вписали": st(R, S([["r1", "filled", 2, 0, 120, 6]])), "прежний снимок молчит": st(R, S([["r1", "freed", 2, 0, 120, 6]], T0 - 6e4)),
  "нет строки": st(R, S([])), "нет строки, снимок старше": st(R, S([], T0 - 6e4)), "обрезано на 50": st(R, S(Array.from({ length: 50 }, (_, i) => ["x" + i, "booked", 0, 0, 100, 3]))),
  "давно прошла": st({ ...R, zi: "2027-01-02" }, S([])), "ждёт, а в часах уже есть": st({ ...R, st: "wait", t: undefined }, S([["r1", "booked", 2, 0, 120, 6]])), "чужое слово": st(R, S([["r1", "altceva", 2, 0, 120, 6]])) };
{ const a = M.settle({ ...R, st: "wait" }, S([["r1", "booked", 2, 0, 120, 6]])), b = M.settle(a, S([["r1", "booked", 2, 0, 120, 6]], T0 + 6e5)); out["с какого часа держится"] = [a.din - T0, b.din - T0, b.t - T0]; }
const H = 36e5, so = (r, now) => M.stateOf({ ...R, ...r }, now);
out["состояние на минуту"] = [so({ st: "wait" }, T0 + H), so({ st: "wait", at: T0 - 72 * H }, T0), so({ st: "wait" }, T0 + 50 * H), so({ st: "wait", dead: true }, T0 + 50 * H), so({ st: "wait", dead: true, taken: true }, T0 + 50 * H), so({}, T0 + 50 * H), so({ cancel: { st: "wait" } }, T0), so({ st: "filled", cancel: { st: "wait" } }, T0)];
const hd = (b) => { const x = M.heard({ ...R, st: "wait" }, b); return [x.st, x.code || "", (x.alt || []).length]; };
out["ответ программы"] = [hd({ cod: "booked", t: iso() }), hd({ cod: "busy", alt: [{ zi: "2027-01-06", ora: "09:00" }, { zi: "x", ora: "09:00" }, null] }), hd({ cod: "busy" }), hd({ cod: "busy", alt: "x" }), hd({ cod: "closed" }), hd({})];

// ---------- экраны ----------
reset(); await open([pin("t1", "c1")], "#t1");
out["день"] = [has(W.T1), !!document.getElementById("rezerva"), [...history.log], document.querySelectorAll(".dy").length, document.querySelectorAll(".bz").length];
document.getElementById("z-2").fire("click"); await idle(); document.getElementById("d-30").fire("click"); await idle();
await press("rezerva");
let sent = srv.sent[0], body = JSON.parse(sent.ct);
out["посылка"] = [Object.keys(sent).sort(), sent.kid, Object.keys(body).sort(), body.zi === zi(2), body.ora, body.min, history.log.filter((u) => u)];
const h2 = () => text("#titlu");
out["отправлено — не забронировано"] = [h2() === W.T31, has(W.T32), /Rezervat(?! în jurnal)/.test(text()), !!document.querySelector(".big.g")];
srv.seenAt = () => iso(Date.now() - 36e5); await tick();
out["компьютер молчит"] = [has(W.T35), has(W.T34)];
answer(sent.id, { cod: "booked", med: "d1" }); await tick();
out["забронировано"] = [h2() === W.T39, !!document.querySelector(".big.g"), has(W.T41), srv.calls.includes("/app/api/rez/seen")];
srv.items = [];

reset(); await open([pin("t1", "c1")]); document.getElementById("z-2").fire("click"); await idle(); net = "after"; await press("rezerva");
const first = [h2() === W.T66, has(W.T32), !!document.querySelector(".big.g")], saved = Object.values(store.dump.rez).map((r) => r.id);
net = "ok"; await press("repeta");
out["обрыв: повтор той же посылкой"] = [first, srv.sent.length, srv.sent[0].id === saved[0], h2() === W.T31];
reset(); await open([pin("t1", "c1")]); document.getElementById("z-2").fire("click"); await idle(); net = "before"; await press("rezerva"); net = "ok";
const box = JSON.stringify(Object.values(store.dump.rez)[0].box);
await press("inapoi"); await press("rezerva"); out["неизвестная держит вторую"] = [h2() === W.T66, srv.sent.length, Object.keys(store.dump.rez).length];
off = 60000; await tick(); const lost = [h2() === W.T64]; await press("repeta");
out["не дошла — сказано, повтор прежним ящиком"] = [lost, JSON.stringify({ kid: srv.sent[0].kid, enc: srv.sent[0].enc, ct: srv.sent[0].ct }) === box, srv.sent.length];
reset(); await open([pin("t1", "c1")]); document.getElementById("z-9").fire("click"); await idle(); net = "after"; await press("rezerva"); net = "ok"; srv.items = [];
off = 4 * 864e5; await tick(); out["ответ на сервере уже стёрт"] = [Object.values(store.dump.rez)[0].st, h2() === W.T66, has("Nu s-a"), has(W.T42), !!document.getElementById("repeta")];
reset(); await open([pin("t1", "c1")]); document.getElementById("z-9").fire("click"); await idle(); await press("rezerva"); Object.assign(srv.items[0], { st: "late", taken: true }); srv.calls = [];
await tick(); const mute = [Object.values(store.dump.rez)[0].st, h2() === W.T35, has(W.T66a), has("Nu s-a rezervat nimic"), srv.calls.includes("/app/api/rez/seen")]; await press("lista"); mute.push(has(W.T35), has(W.T66)); history.state = null; await press("inapoi"); await press("lista"); await document.querySelector(".rz").fire("click"); await idle(); answer(srv.items[0].id, { cod: "booked" }); await tick();
out["забрана и без ответа: неизвестно, поздний ответ верен"] = [...mute, h2() === W.T39];
reset(); await open([pin("t1", "c1")]); navigator.onLine = false; await press("rezerva"); navigator.onLine = true;
out["без сети"] = [h2() === W.T64, has(W.T65), srv.sent.length];
out["дефис внутри слова не рвётся"] = [raw().includes("s-\u2060a"), /\p{L}-\p{L}/u.test(raw()), /\d-\u2060|\u2060\d/.test(raw())];
const two = [document.getElementById("repeta"), document.getElementById("repeta")]; await Promise.all(two.map((b) => b.fire("click"))); await idle();
out["двойное касание — одна"] = [srv.sent.length];

// отмена
await press(W.T80); await press(W.T80, "dialog"); out["передумал до забора"] = [h2() === W.T83, has(W.T84), srv.sent.length];
reset(); await open([pin("t1", "c1")]); document.getElementById("z-2").fire("click"); await idle(); await press("rezerva"); answer(srv.sent[0].id, { cod: "booked" }); await tick();
await press(W.T80); const asks = text("dialog"); await press(W.T80, "dialog");
out["отмена брони"] = [asks.includes(W.T82), srv.sent.length, !!srv.sent[1]?.anulare, JSON.parse(srv.sent[1]?.ct || "{}").rez === srv.sent[0].id, h2() === W.T86, has(W["T86/"])];
answer(srv.sent[1]?.id, { cod: "cancel_filled" }); await tick(); out["пациента уже вписали"] = [has(W.T87), has(W.T80)];
reset(); await open([pin("t1", "c1")]); document.getElementById("z-2").fire("click"); await idle(); await press("rezerva"); answer(srv.sent[0].id, { cod: "booked" }); await tick(); navigator.onLine = false; await press(W.T80); await press(W.T80, "dialog"); navigator.onLine = true;
out["отмена без сети: бронь стоит"] = [h2() === W.T39, has(W.off_app), has(W.T65)];

// чужой ключ
reset(); srv.rows[0].kid = "kidK9"; srv.from = "K9"; await open([pin("t1", "c1")]);
out["ключ клиники сменился"] = [has(W.T70), has(W.T73), !!document.getElementById("rezerva"), Object.keys(store.dump.snaps || {}).length, store.dump.phones.t1.pk, document.querySelector(".end a").a.href === page.leaga];
reset(); srv.from = "K9"; await open([pin("t1", "c1")]); out["часы чужим ключом не открываются"] = [!!document.getElementById("rezerva"), has(W.T9.split(" {")[0])];
reset(); await open([pin("t1", "c1")]); document.getElementById("z-2").fire("click"); await idle(); await press("rezerva"); srv.from = "K9"; answer(srv.sent[0].id, { cod: "booked" }); srv.snap = {}; await tick();
out["ответ чужим ключом — не бронь"] = [h2() === W.T39, h2() === W.T66];
reset(); await open([{ ...pin("t1", "c1"), clinic: "c9" }]); out["строка другой клиники — не наша"] = [!!document.getElementById("rezerva"), has(W.T70)];
reset(); await open([]); out["ключ стёрт из памяти"] = [has(W.T70), has(W.T72), !!document.getElementById("rezerva")];

// меню
reset(); await open([pin("t1", "c1")]); await press("meniu");
out["ещё одна клиника — из меню"] = document.querySelectorAll("dialog a").map((a) => [a.textContent.trim() === W.P9a, a.a.href === page.leaga]);

// две клиники
reset(); srv.rows.push({ id: "t2", clinic: "c2", name: "Clinica c2", role: "receptie", kid: "kidK1", why: "", new: 0 }); srv.snap.t2 = ore({ med: [["d7", "Dr. Alt"]], z: [Array(14).fill(DAY)] });
await open([pin("t1", "c1"), pin("t2", "c2")]); document.getElementById("z-2").fire("click"); await idle(); await press("rezerva"); await press("inapoi");
const a = [has("Dr. Unu"), has("Dr. Alt")], sel = document.getElementById("clinica"); sel.value = "t2"; await sel.fire("change"); await idle();
const b2 = [has("Dr. Unu"), has("Dr. Alt")]; await press("lista"); out["две клиники не смешиваются"] = [a, b2, has(W.T94)];

// почему нельзя
const why = async (code, role) => { reset(); Object.assign(srv.rows[0], { why: code, role }); await open([pin("t1", "c1")]); return [!!document.getElementById("rezerva"), document.querySelectorAll(".grid").length]; };
out["нельзя: кнопки нет"] = {}; for (const [c, r, w] of [["license_off", "director", "T56"], ["license_off", "receptie", "A8"], ["rez_off", "receptie", "A9"], ["rez_off", "director", "A9b"], ["rez_limit", "director", "T59"], ["rez_limit", "receptie", "A9a"], ["old_program", "director", "T61"], ["ios_off", "director", "T61e"]]) out["нельзя: кнопки нет"][c + " " + r] = [...await why(c, r), has(W[w])];
// возраст часов
const age = async (h) => { reset(); srv.snap.t1.ok_at = iso(Date.now() - h * 36e5); await open([pin("t1", "c1")]); return [document.querySelectorAll(".grid").length, document.querySelectorAll(".band").length]; };
out["возраст часов"] = [await age(0), await age(1), await age(48), await age(80)];
reset(); srv.snap.t1 = ore({ med: [["d1", "<img src=x onerror=alert(1)>"]], z: [Array(14).fill(DAY)] }); await open([pin("t1", "c1")]); out["имя врача — текст"] = [has("<img src=x"), document.querySelectorAll("img").length];
out["слова без подстановок"] = [/\{\w+\}|undefined|NaN/.test(text())];
reset(); await open([pin("t1", "c1")]); net = "down"; await open([], "", true); out["без связи — своя копия"] = [document.querySelectorAll(".grid").length, location.went];
console.log(JSON.stringify(out));
"""

_WANT = {
    "память пуста — на подключение": [["LEAGA"], ["/app/api/rez"]],
    "свободные промежутки": ["[[96,120],[132,216]]", "[[132,216]]", "[]", "[]", "[[96,144],[168,216]]", "[]", "[[110,216]]"],
    "место касания": [96, 111, None, 132, None, 101, None],
    "первый час": [96, 132, 99, None, None],
    "часы клиники о броне": {
        "перенесли": ["moved", ["2027-01-07", 720, 45, "Dr. Doi"]], "вписали": ["filled", None], "прежний снимок молчит": ["booked", None],
        "нет строки": ["freed", None], "нет строки, снимок старше": ["booked", None], "обрезано на 50": ["booked", None], "давно прошла": ["booked", None],
        "ждёт, а в часах уже есть": ["booked", None], "чужое слово": ["booked", None]},
    "с какого часа держится": [6e4, 6e4, 6e5],
    "состояние на минуту": ["wait", "lost", "lost", "late", "lost", "past", "cancel_wait", "filled"],
    "ответ программы": [["booked", "", 0], ["refused", "busy", 1], ["refused", "busy_none", 0], ["refused", "busy_none", 0], ["refused", "closed", 0], ["refused", "undefined", 0]],
    "день": [True, True, ["/app/pagina"], 14, 1],
    "посылка": [["ct", "enc", "id", "kid", "phone"], "K1", ["med", "min", "op", "ora", "t", "v", "zi"], True, "08:00", 30, ["/app/pagina"]],
    "отправлено — не забронировано": [True, True, False, False],
    "компьютер молчит": [True, False],
    "забронировано": [True, True, True, True],
    "обрыв: повтор той же посылкой": [[True, False, False], 1, True, True],
    "неизвестная держит вторую": [True, 0, 1],
    "забрана и без ответа: неизвестно, поздний ответ верен": ["lost", True, True, False, False, True, False, True],
    "ответ на сервере уже стёрт": ["lost", True, False, True, False],
    "не дошла — сказано, повтор прежним ящиком": [[True], True, 1],
    "без сети": [True, True, 0],
    "дефис внутри слова не рвётся": [True, False, False],
    "двойное касание — одна": [1],
    "передумал до забора": [True, True, 1],
    "отмена брони": [True, 2, True, True, True, True],
    "пациента уже вписали": [True, False],
    "отмена без сети: бронь стоит": [True, True, False],
    "ключ клиники сменился": [True, True, False, 0, "K1", True],
    "часы чужим ключом не открываются": [False, False],
    "ответ чужим ключом — не бронь": [False, True],
    "строка другой клиники — не наша": [False, True],
    "ключ стёрт из памяти": [True, True, False],
    "ещё одна клиника — из меню": [[True, True]],
    "две клиники не смешиваются": [[True, False], [False, True], True],
    "нельзя: кнопки нет": {"license_off director": [False, 0, True], "license_off receptie": [False, 0, True], "rez_off receptie": [False, 0, True], "rez_off director": [False, 0, True], "rez_limit director": [False, 0, True],
                           "rez_limit receptie": [False, 0, True], "old_program director": [False, 1, True], "ios_off director": [False, 1, True]},
    "возраст часов": [[1, 0], [1, 1], [1, 1], [0, 0]],
    "имя врача — текст": [True, 0],
    "слова без подстановок": [False],
    "без связи — своя копия": [1, []],
}


def _page_data(html: str) -> dict:
    """`data-*` страницы: из них скрипт берёт слова и адреса."""
    import html as h
    return {k: h.unescape(v) for k, v in re.findall(r"data-(\w+)='([^']*)'", re.search(r"<body[^>]*>", html).group(0))}


def _files(run: str) -> dict:
    with on():
        page = _page_data(rez_page.rezervare(False))
    return {"run.mjs": run, "run.js": 'import("./run.mjs").catch((e) => { console.error(e); process.exit(1); });', "dom.mjs": _DOM, "page.json": json.dumps(page, ensure_ascii=False),
            "seal.mjs": _src("/app/seal.js"), "ui.mjs": _src(rez_page.UI_JS), "rezervare.mjs": _src(rez_page.REZ_JS), "leaga.mjs": _src(rez_page.LEAGA_JS),
            "store.mjs": "const S = globalThis.STORE; export const { KEEP_SNAP, all, get, put, del, works, sweep, forget, link } = S;",
            "fake.mjs": "export const { sealRezervare, openRaspuns, openOre, newPair, newId, kidOf, b64, unb64 } = globalThis.SEAL;"}


def suite_day(res: Result) -> None:
    """«День врача» исполнен: расчёт часов, бронь, обрывы, отмена, чужой ключ, две клиники."""
    files = _files(_RUN)
    out = _node(res, files.pop("run.js"), files)
    if out is None:
        return
    leaga = json.loads(files["page.json"])["leaga"]
    for name, want in _WANT.items():
        res.check(f"день: {name}", json.loads(json.dumps(out.get(name)).replace(json.dumps(leaga), '"LEAGA"')), want)
    res.check("проверка знает каждый ответ скрипта", set(out), set(_WANT))


_LINK_RUN = r"""
import { dom, mem, idle } from "./dom.mjs";
import * as real from "./seal.mjs";
import { readFileSync } from "node:fs";
const page = JSON.parse(readFileSync("page.json", "utf8")), wire = JSON.parse(readFileSync("wire.json", "utf8")), W = JSON.parse(page.t), out = {}, timers = new Map();
let tn = 0, n = 0, S;
globalThis.setTimeout = (f) => { timers.set(++tn, f); return tn; }; globalThis.clearTimeout = (id) => timers.delete(id);
const agent = (ua, touch = 5, standalone = false) => Object.defineProperty(globalThis, "navigator", { value: { onLine: true, userAgent: ua, maxTouchPoints: touch, standalone }, configurable: true });
agent("Android"); globalThis.SEAL = real;
const PK = wire.keys.clinic.pk, KID = await real.kidOf(PK), NC = wire.link.nc;
const text = () => document.querySelector("#app").textContent.replace(/\u2060/g, "").replace(/\s+/g, " ").trim();
const reply = (status, body) => ({ status, json: async () => body });
globalThis.fetch = async (url, o) => {
  const p = url.replace("/app/api/", ""), b = o.body ? JSON.parse(o.body) : null;
  S.calls.push([p, b, o.headers["X-Link-Key"] || ""]);
  if (p === "link/start") return S.start ? reply(400, { ok: false, code: S.start }) : reply(200, { ok: true, lid: wire.link.lid, key: "KEY", clinic: "c1", name: "Clinica X", kid: S.kid, pk: S.pk, until: new Date(Date.now() + 6e5).toISOString() });
  if (p === "link/open") S.step = "compare";
  if (p === "link/" + wire.link.lid) return S.step === "gone" ? reply(404, { ok: false, code: "gone" }) : reply(200, { ok: true, step: S.step, nc: S.nc, yes: S.yes, phone: "t7", clinic: "c1" });
  return reply(200, { ok: true });
};
async function open(over = {}, hash = "", store = mem()) {
  S = { calls: [], kid: KID, pk: PK, step: "sent", nc: "", yes: false, ...over }; globalThis.STORE = store; timers.clear();
  dom({ ...page, store: `./store.mjs?${++n}`, seal: "./fake.mjs", ui: "./ui.mjs", ios: over.ios || "0" }, hash);
  const m = await import(`./leaga.mjs?${n}`); await idle(); return m;
}
const tick = async () => { const [id, f] = [...timers].at(-1); timers.delete(id); await f(); await idle(); };
const press = async (w) => { const b = [...document.querySelector("#app").walk()].filter((e) => e.tag === "button" && e.textContent.trim() === w).pop(); await b.fire("click"); await idle(); };
const did = () => S.calls.map((c) => c[0].replace(wire.link.lid, "<lid>"));
const m = await open(), l = { lid: wire.link.lid, pk: PK, pair: { pk: wire.keys.phone.pk }, nc: wire.link.nc, nt: wire.link.nt };
out["обязательство и цифры — как у программы"] = [await m.promise(l) === wire.link.com, await m.digits(l)];
out["без кода — поле"] = [text().includes(W.A7), did()];
let went = 0; history.back = () => { went++; }; const step = async (from) => { document.referrer = from; await document.getElementById("inapoi").fire("click"); return [went, location.went]; };
location.origin = "https://x"; out["назад: своя страница — к ней, чужая или никакой — на общий вход"] = [structuredClone(await step("https://x/cont/login")), structuredClone(await step("https://x.evil/")), structuredClone(await step(""))];
let st = mem(); await open({}, "#ABCD1234", st);
out["код из адреса: взят, стёрт, отправлен"] = [S.calls[0][1].code, history.log, did(), location.hash];
S.step = "nonce"; S.nc = NC; await tick(); await tick();
const shown = document.querySelector(".code").textContent.replace(" ", ""), k = Object.values(st.dump.links)[0];
out["цифры — от своих ключей и чисел"] = [shown === await m.digits({ ...k, nc: NC }), did().includes("link/open"), S.calls.find((c) => c[0] === "link/key")[1].com === await m.promise(k)];
out["до «да» телефона в памяти нет"] = [Object.keys(st.dump.phones || {}).length];
await press(W["L7/"]); const wait = text().includes(W.L10); S.step = "done"; await tick();
const row = st.dump.phones.t7; out["подключён: ключ закреплён"] = [wait, text().includes(W.L11), row.pk === PK, row.kid === KID, row.pair.sk.extractable, document.querySelector(".end a").a.href === page.rez + "#t7"];
await open({ pk: wire.keys.clinic2.pk }, "#ABCD1234"); out["подменённый ключ — отказ"] = [text().includes(W.L12), did(), Object.keys(STORE.dump.links || {}).length];
await open({}, "#ABCD1234"); S.step = "nonce"; S.nc = NC; await tick(); await tick(); S.nc = wire.link.nt; await tick(); out["число программы сменилось — отказ"] = [text().includes(W.L12)];
await open({}, "#ABCD1234"); const hid = !document.getElementById("inapoi"); S.step = "gone"; await tick(); out["назад: во время попытки нет, после — есть"] = [hid, !!document.getElementById("inapoi")];
st = mem(); await open({}, "#ABCD1234", st); S.step = "done"; await tick(); const early = [Object.keys(st.dump.phones || {}).length, text().includes(W.L12)];
st = mem(); await open({}, "#ABCD1234", st); S.step = "nonce"; S.nc = NC; S.yes = true; await tick(); await tick(); early.push(!!document.querySelector(".code"), text().includes(W.L10)); S.step = "done"; await tick();
out["«готово» и «да» от сервера без сверки цифр — ключ не закреплён"] = [...early, Object.keys(st.dump.phones || {}).length, text().includes(W.L12)];
st = mem(); await open({}, "#ABCD1234", st); S.step = "nonce"; S.nc = NC; await tick(); await tick(); await press(W["L7/"]); await open({ step: "compare", nc: NC, yes: true }, "", st); const kept = text().includes(W.L10); S.step = "done"; await tick();
out["«да» переживает перезагрузку"] = [kept, Object.keys(st.dump.phones || {}).length];
await open({}, "#ABCD1234"); S.step = "nonce"; S.nc = NC; await tick(); await tick(); await press(W.L7); out["цифры разные — отказ обоим"] = [text().includes(W.L12), S.calls.at(-1)[1].yes];
await open({ start: "bad_code" }, "#ABCD1234"); out["неверный код"] = [text().includes(W.L4), document.getElementById("cod").value];
await open({}, "#ABCD1234"); S.step = "gone"; await tick(); out["срок вышел"] = [text().includes(W.L13)];
st = mem(); st.link = async () => { throw new Error("quota"); }; await open({}, "#ABCD1234", st); S.step = "nonce"; S.nc = NC; await tick(); await tick(); await press(W["L7/"]); S.step = "done"; await tick();
out["память не записалась — телефон снят"] = [text().includes(W.L14), did().at(-1)];
agent("iPhone"); await open({}, "#ABCD1234"); out["iPhone закрыт: код не тратится"] = [text().includes(W.T61e), did()];
await open({ ios: "1" }, "#ABCD1234"); out["iPhone вне значка: код внутри значка"] = [text().includes(W.L25a), did()];
agent("iPhone", 5, true); await open({ ios: "1" }); out["iPhone в значке: поле кода"] = [!!document.getElementById("cod")];
agent("Android"); st = mem(); st.works = async () => false; await open({}, "#ABCD1234", st); out["ключ не держится — сказано до кода"] = [text().includes(W.L14), did()];
console.log(JSON.stringify(out));
"""

_LINK_WANT = {
    "обязательство и цифры — как у программы": [True, LINK["link"]["cod"]],
    "без кода — поле": [True, []],
    "назад: своя страница — к ней, чужая или никакой — на общий вход": [[1, []], [1, ["/app"]], [1, ["/app", "/app"]]],
    "назад: во время попытки нет, после — есть": [True, True],
    "код из адреса: взят, стёрт, отправлен": ["ABCD1234", ["/app/pagina"], ["link/start", "link/key", "link/<lid>"], ""],
    "цифры — от своих ключей и чисел": [True, True, True],
    "до «да» телефона в памяти нет": [0],
    "подключён: ключ закреплён": [True, True, True, True, False, True],
    "подменённый ключ — отказ": [True, ["link/start"], 0],
    "число программы сменилось — отказ": [True],
    "«готово» и «да» от сервера без сверки цифр — ключ не закреплён": [0, True, True, False, 0, True],
    "«да» переживает перезагрузку": [True, 1],
    "цифры разные — отказ обоим": [True, False],
    "неверный код": [True, "ABCD1234"],
    "срок вышел": [True],
    "память не записалась — телефон снят": [True, "phone/off"],
    "iPhone закрыт: код не тратится": [True, []],
    "iPhone вне значка: код внутри значка": [True, []],
    "iPhone в значке: поле кода": [True],
    "ключ не держится — сказано до кода": [True, []],
}


def suite_link(res: Result) -> None:
    """Подключение исполнено: цифры сходятся с программой, подменённый ключ не принят, iPhone закрыт до кода."""
    files = {**_files(_LINK_RUN), "wire.json": json.dumps(LINK)}
    out = _node(res, files.pop("run.js"), files)
    if out is None:
        return
    for name, want in _LINK_WANT.items():
        res.check(f"подключение: {name}", out.get(name), want)
    res.check("проверка знает каждый ответ скрипта", set(out), set(_LINK_WANT))


SUITES = [
    ("Телефон брони, страницы: политика, кеш, ни имени, ни часа в адресе", suite_pages),
    ("Телефон брони, страницы: вход /app по кукам, плитка кабинета", suite_home),
    ("Телефон брони, страницы: выключено — их нет", suite_off),
    ("Телефон брони, страницы: «День врача» в node", suite_day),
    ("Телефон брони, страницы: подключение в node", suite_link),
]
