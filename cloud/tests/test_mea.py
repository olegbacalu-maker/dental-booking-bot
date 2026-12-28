"""«Clinica mea»: страница, память телефона, свои заявки, переключатель, «Scoate clinica de pe telefon» — `mea.js` исполнением."""
import json
import sys
from datetime import datetime, timezone

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import catalog, catalog_page, mea_page  # noqa: E402
from test_catalog import FORM, HOURS, _switched  # noqa: E402
from test_cereri import _RUN  # noqa: E402
from test_patient import _dump, _loose, _node, _put, _text, _Tree  # noqa: E402

NOW = datetime(2027, 1, 11, 10, 0, tzinfo=timezone.utc)       # понедельник, 12:00 в Кишинёве


def _card(code: str, name: str, **over) -> dict:
    return {**{k: FORM.get(k, "") for k in catalog.FIELDS}, "hours": HOURS, "langs": [], "dirs": [], "code": code, "name": name,
            "edited_at": "2026-12-02T10:00:00Z", "cereri": True, **over}


CARDS = [_card("AAAAAA", "Zâmbet Dent"), _card("BBBBBB", "Exemplu Dent", sector="Botanica"),
         _card("CCCCCC", "Exemplu Dent", sector="Ciocana", cereri=False, hours=[None] * 7)]


def suite_page(res: Result) -> None:
    with _switched(True) as env, Server(env=env) as s:
        _put(s, "c1", "AAAAAA", name="Zâmbet Dent")
        _put(s, "c2", "BBBBBB", name="Ascunsa", shown=0)
        before, anon = _dump(s), Client(s.url)
        r, app, stay = anon.get("/app/mea"), anon.get("/app"), anon.get("/app?mai=1")
        nodes = _Tree(r.body).all
        res.check("страница открыта, не хранится, без чужих адресов и строковых скриптов",
                  (r.status, r.headers.get("cache-control"), _loose(r.body)), (200, "no-store", []))
        res.check("карточки приходят скрытыми, снятой с показа среди них нет",
                  ([(n[1]["data-cod"], "hidden" in n[1]) for n in nodes if "data-cod" in n[1]], "Ascunsa" in r.body),
                  ([("AAAAAA", True)] * 2, False))
        tabs = [n for n in nodes if n[0] == "nav" and n[1].get("class") == "tabs"][0]
        res.check("«Clinica mea» — первая вкладка, открыта она; «Mai mult» не уводит обратно",
                  [(k[1]["href"], k[1].get("class", ""), _text(k)) for k in tabs[2]],
                  [("/app/mea", "on", "Clinica mea"), ("/app/clinici", "", "Găsește o clinică"), ("/app?mai=1", "", "Mai mult")])
        res.check("уводит с /app только сам вход, не «Mai mult»", ("/app/mea.js" in app.body, "/app/mea.js" in stay.body), (True, False))
        res.ok("вопрос «убрать» честен: номер устройства остаётся",
               "Numărul aleatoriu al dispozitivului rămâne" in r.body and "Случайный номер устройства остаётся" in r.body)
        res.ok("просмотр ничего не пишет в базу", _dump(s) == before)
    page = _Tree(mea_page.page(CARDS, NOW))
    hours = [_text(n[2][0]) for n in page.all if n[0] == "details" and not n[1].pop("hidden")]
    res.check("часы: сегодня и вся неделя; без часов строки нет", hours, ["Azi 09:00–19:00 · program"] * 2)
    sunday = _Tree(mea_page.page(CARDS[:1], datetime(2027, 1, 10, 10, tzinfo=timezone.utc)))
    res.check("выходной — так и сказано", [_text(n[2][0]) for n in sunday.all if n[0] == "details"], ["Azi închis · program"])
    ask = [n[1]["href"] for n in page.all if n[1].get("class") == "btn yes ask"]
    res.check("заявку зовёт только клиника, которая их принимает", ask, ["/app/cerere/AAAAAA", "/app/cerere/BBBBBB"])


_MEA = _RUN.split("let focused")[0].replace('import fs from "node:fs";', 'import fs from "node:fs"; process.env.TZ = "Europe/Chisinau";') + r"""
let focused = "", depth = 0;
const later = globalThis.setTimeout, src = ["pacient.js", "mea.js"].map((f) => fs.readFileSync(f, "utf8"));
let chain = 0; const soon = (f) => { chain++; later(() => { chain--; f(); }); };
const wait = async () => { do await new Promise((r) => later(r, 5)); while (chain); };
let noDialog = false;
Object.assign(El.prototype, {
  removeAttribute(k) { delete this.a[k]; },
  cloneNode() { const raw = (e) => typeof e === "string" ? e : [e.tag, {...e.a}, e.kids.map(raw)]; return new El(raw(this), null); },
  replaceChildren(...k) { this.kids = k; k.forEach((x) => { x.up = this; }); },
  show() { return this.hidden || this.a.class === "ru" ? "" : this.kids.map((k) => typeof k === "string" ? k : k.show()).join(""); },
});
Object.defineProperty(El.prototype, "firstElementChild", {get() { return this.kids.find((k) => typeof k !== "string"); }});
const find = El.prototype.querySelectorAll;
El.prototype.querySelectorAll = function (sel) {
  const m = /^#(\w+) > (\w+)$/.exec(sel);
  return m ? this.walk().filter((e) => e.tag === m[2] && e.up.id === m[1]) : find.call(this, sel);
};
const T0 = Date.parse("2027-01-11T10:00:00Z"), time = {now: T0};
class Clock extends Date { constructor(...a) { if (a.length) super(...a); else super(time.now); } static now() { return time.now; } }
async function open(mem, o = {}) {
  const root = new El(structuredClone(D.page), null), html = root.querySelector("html"), ev = {}, win = {}, asked = [], gone = [], swaps = [];
  const store = (m) => ({getItem: (k) => { if (o.closed) throw new Error("closed"); return k in m ? m[k] : null; }, removeItem: (k) => { delete m[k]; },
                         setItem: (k, v) => { if (o.closed) throw new Error("closed"); m[k] = v; }});
  const on = (t, f) => { (ev[t] = ev[t] || []).push(f); }, window = {addEventListener: (t, f) => { win[t] = f; }}, tab = o.tab || {};
  const doc = {documentElement: html, body: root.querySelector("body"), visibilityState: "visible", addEventListener: on,
    getElementById: (id) => root.walk().find((e) => e.id === id) || null, querySelector: (s) => root.querySelector(s), querySelectorAll: (s) => root.querySelectorAll(s)};
  const env = {document: doc, location: {hash: "", pathname: o.path || "/app/mea", search: "", reload() {}, replace: (u) => gone.push(u)},
    localStorage: store(mem), sessionStorage: store(tab), window, Date: Clock, matchMedia: () => ({matches: false}),
    history: {replaceState(...a) { swaps.push(a[2]); }, pushState() { depth++; }, back() { soon(() => { depth--; win.popstate({}); }); }},
    navigator: {maxTouchPoints: 5, standalone: o.standalone}, confirm: () => true,
    fetch: async (u) => { asked.push(u.split("/").pop()); const st = (o.st || {})[asked.at(-1)]; if (o.during) o.during(mem);
      if (!st) throw new TypeError("network"); return {ok: st !== "gone", status: st === "gone" ? 404 : 200, json: async () => st === "gone" ? {code: "gone"} : {st}}; }};
  for (const s of src) new Function(...Object.keys(env), s)(...Object.values(env));
  if (o.path) return gone;
  (ev.DOMContentLoaded || []).forEach((f) => f());
  await wait(); await wait();
  const $ = doc.getElementById, seen = (e) => { for (let x = e; x; x = x.up) if (x.hidden) return false; return true; };
  return {$, mem, asked, win, ev, doc, tab, swaps,
    click: async (id) => { (typeof id === "string" ? $(id) : id).on.click.forEach((f) => f({target: {}})); await wait(); await wait(); },
    card: () => root.querySelectorAll("section[data-cod]").filter(seen).map((e) => e.a["data-cod"]).join(),
    hours: () => root.querySelectorAll("details").filter(seen).map((e) => e.a["data-cod"]).join(),
    chips: () => seen($("alege")) ? $("alege").kids.map((b) => (b.a["aria-pressed"] === "true" ? "+" : "") + b.textContent) : [],
    rows: () => seen($("cereri")) ? $("lista").kids.map((e) => ["h3", "p", "div"].map((t) => e.querySelector(t).hidden ? "" : e.querySelector(t).show()).concat(e.kids.at(-1).show().trim())) : [],
    see: () => ["gol", "lipsa", "scoate", "qr", "ios", "safari"].filter((x) => x === "gol" ? $(x).classList.contains("on") : seen($(x)) && (!["qr", "ios"].includes(x) || $("gol").classList.contains("on"))),
    codes: () => (JSON.parse(mem["dp-clinici"] || "null") || []).map((x) => x.c + ":" + x.n), ids: () => JSON.parse(mem["dp-cereri"] || "[]").map((r) => r.id + ":" + r.st)};
}
Object.defineProperty(El.prototype, "focus", {value() { focused = this.id || this.tag; }});
const H = 3600000, q = (id, c, st, ago, more = {}) => ({id, c, st, at: T0 - ago * H, ...more}), J = JSON.stringify, out = {};
const two = () => ({"dp-clinici": J([{c: "AAAAAA", n: "Vechi"}, {c: "ZZZZZZ", n: "Fosta Dent"}]), "dp-dev": "d", "dp-cereri": J([
  q("old", "AAAAAA", "booked", 48), q("z", "ZZZZZZ", "closed", 480, {zi: "2026-12-24", parte: "oricand"}),
  q("new", "AAAAAA", "wait", 2, {zi: "2027-01-13", parte: "dimineata"})])});
let p = await open({}); out.empty = [p.card(), p.see(), p.chips(), p.rows(), p.asked];
out.icon = (await open({}, {standalone: true})).see(); out.closed = (await open({}, {closed: true})).see();
p = await open({"dp-clinic": "BBBBBB", "dp-cereri": J([q("x", "AAAAAA", "open", 30)])});
out.moved = [p.card(), p.codes(), "dp-clinic" in p.mem, p.see()];
out.home = [await open({"dp-clinic": "AAAAAA"}, {path: "/app"}), await open({}, {path: "/app"}), await open({"dp-clinici": "[]", "dp-clinic": "AAAAAA"}, {path: "/app"})];
p = await open(two(), {st: {new: "open"}, standalone: false}); out.two = [p.card(), p.hours(), p.chips(), p.rows(), p.asked, p.ids(), p.see(), p.codes()];
const other = p.$("alege").kids[0]; await p.click(other); out.other = [p.card(), p.chips(), p.see(), p.$("lipsa").show(), p.rows(), focused];
out.reload = [(await open(p.mem, {tab: p.tab})).chips(), Object.keys({...p.mem, "dp-lang": 1}).sort(), Object.keys(p.tab).length];
await p.click("scoate"); out.ask = [p.$("foaie").open, depth, p.$("foaie-t").show(), p.$("cu").hidden, focused];
p.win.popstate({}); await wait(); out.phoneBack = [p.$("foaie").open, p.codes().length]; depth = 0;
await p.click("scoate"); await p.click("nu"); out.no = [p.$("foaie").open, depth, p.codes().length];
await p.click("scoate"); await p.click("da"); out.yes = [p.$("foaie").open, depth, p.codes(), p.ids(), p.mem["dp-dev"], p.card(), p.chips(), p.$("veste").firstElementChild.hidden, focused];
await p.click("scoate"); await p.click("da"); out.none = [p.codes(), p.ids(), p.see(), p.mem["dp-dev"]];
p = await open({"dp-clinic": "ZZZZZZ"}); out.nameless = p.$("lipsa").show(); await p.click("scoate"); out.namelessAsk = [p.$("foaie-t").show(), p.$("cu").hidden];
p = await open({"dp-clinici": J(["BBBBBB", "CCCCCC"].map((c) => ({c, n: ""})))}); out.twins = [p.chips(), p.hours()];
const one = (r) => ({"dp-clinici": J([{c: r.c, n: ""}]), "dp-cereri": J([r])}), row = async (r, st) => { const x = await open(one(r), {st: {r: st}}); return [x.rows()[0], x.asked.length, x.ids()[0]]; };
out.limits = {day: (await row(q("r", "AAAAAA", "booked", 23)))[0][3], late: (await row(q("r", "AAAAAA", "booked", 25)))[0][3], closed: (await row(q("r", "AAAAAA", "closed", 1)))[0][3], noask: (await row(q("r", "CCCCCC", "open", 1)))[0][3]};
out.bad = (await row(q("r", "AAAAAA", "open", 60, {zi: "<b>", parte: "x"})))[0].slice(0, 2);
out.asks = {gone: await row(q("r", "AAAAAA", "gone", 1), "open"), shut: (await row(q("r", "AAAAAA", "closed", 30), "open"))[1], reopened: (await row(q("r", "AAAAAA", "closed", 3), "open"))[2],
  kept: (await row(q("r", "AAAAAA", "booked", 3), "gone"))[2], lost: (await row(q("r", "AAAAAA", "wait", 400), "gone"))[2]};
out.unsure = [(await row(q("r", "AAAAAA", "unsure", 1), "gone")), (await open(one(q("r", "AAAAAA", "unsure", 25)))).rows()];
p = await open({"dp-cereri": J([q("r", "BBBBBB", "unsure", 1)])}, {st: {r: "wait"}}); out.arrived = [p.card(), p.ids()];
p = await open(one(q("r", "AAAAAA", "wait", 1)), {st: {r: "open"}, during: (m) => { m["dp-cereri"] = "[]"; }}); out.race = p.ids();
time.now = Date.parse("2027-01-11T21:30:00Z"); out.night = (await open(one(q("r", "AAAAAA", "open", -11)))).rows()[0].slice(1); time.now += 2 * H; out.after = (await open(one(q("r", "AAAAAA", "open", -11)))).rows()[0].slice(1);
time.now = T0; noDialog = true; p = await open(two()); await p.click("scoate"); out.oldPhone = p.codes();
console.log(JSON.stringify(out));
"""


def suite_script(res: Result) -> None:
    files = {f: catalog_page.asset("/app/" + f).decode() for f in ("pacient.js", "mea.js")}
    out = _node(res, "import('./run.mjs').catch((e) => { console.log(e.stack); process.exit(1); });",
                {"run.mjs": _MEA, **files, "in.json": json.dumps({"page": _Tree(mea_page.page(CARDS, NOW)).root}, ensure_ascii=False)})
    if out is None:
        return
    res.check("пусто: приглашение и подсказка про QR, сервер ни о чём не спрошен", out["empty"], ["", ["gol", "qr"], [], [], []])
    res.check("значок на iPhone: вместо QR — про Safari; закрытая память — как пустая", (out["icon"], out["closed"]),
              (["gol", "ios"], ["gol", "qr"]))
    res.check("прежняя память: отсканированная клиника первой, клиника заявки — следом, с именами", out["moved"],
              ["BBBBBB", ["BBBBBB:Exemplu Dent", "AAAAAA:Zâmbet Dent"], False, ["scoate"]])
    res.check("/app ведёт на экран, только если телефон помнит клинику; убранная не возвращается", out["home"], [["/app/mea"], [], []])
    card, hours, chips, rows, asked, ids, see, codes = out["two"]
    res.check("показана первая: карточка, часы, переключатель; имя — нынешнее", (card, hours, chips, codes),
              ("AAAAAA", "AAAAAA", ["Fosta Dent", "+Zâmbet Dent"], ["AAAAAA:Zâmbet Dent", "ZZZZZZ:Fosta Dent"]))
    res.check("заявки клиники: новые сверху, состояние свежее; старая — без дня", rows,
              [["miercuri, 13.01 · dimineața", "trimisă azi, 10:00", "Primită de clinică · așteptați apelul",
                "Cererea nu este încă o programare. O cerere nouă — de mâine, 10:00."],
               ["Cerere de programare", "trimisă sâmbătă, 09.01", "Programată · ora stabilită la telefon", ""]])
    res.check("спрошена только живая, ответ остался в памяти", (asked, ids), (["new"], ["old:booked", "z:closed", "new:open"]))
    res.check("Safari на iPhone: сказано, что браузер забывает", see, ["scoate", "safari"])
    res.check("снята с показа: имя, слова, её заявки и «Scoate» на месте; взгляд — на кнопке", out["other"],
              ["", ["+Fosta Dent", "Zâmbet Dent"], ["lipsa", "scoate", "safari"],
               "Fosta DentClinica nu mai apare în aplicație. Pentru programare, sunați la clinică.",
               [["joi, 24.12 · oricând", "trimisă marți, 22.12", "Închisă", ""]], "button"])
    res.check("после перезагрузки открыта та же; кнопки на местах, лишнего телефон не помнит", out["reload"],
              [["+Fosta Dent", "Zâmbet Dent"], ["dp-cereri", "dp-clinici", "dp-dev", "dp-lang"], 0])
    res.check("вопрос: имя клиники, слова о заявках, шаг в истории, взгляд — на «Renunță»", out["ask"],
              [True, 1, "Scoateți Fosta Dent?", False, "nu"])
    res.check("«назад» телефона и «Renunță» закрывают вопрос, клиники целы", (out["phoneBack"], out["no"]), ([False, 2], [False, 0, 2]))
    res.check("убрана: клиника и её заявки стёрты, чужие целы, номер устройства остался; сказано словами", out["yes"],
              [False, 0, ["AAAAAA:Zâmbet Dent"], ["old:booked", "new:open"], "d", "AAAAAA", [], False, "h1"])
    res.check("убрана последняя — пусто, номер устройства остался", out["none"], [[], [], ["gol", "qr"], "d"])
    res.check("имя неизвестно — слова без него; заявок нет — о них не говорим", (out["nameless"], out["namelessAsk"]),
              ("Clinica dvs.Clinica nu mai apare în aplicație. Pentru programare, sunați la clinică.", ["Scoateți clinica?", True]))
    res.check("филиалы с одним именем различимы; клиника без часов — без строки часов", out["twins"],
              [["+Exemplu Dent · Botanica", "Exemplu Dent · Ciocana"], "BBBBBB"])
    res.check("«новая — с» — там, где сервер откажет: сутки и живая или записанная", out["limits"],
              {"day": "O cerere nouă — de azi, 13:00.", "late": "", "closed": "", "noask": "Cererea nu este încă o programare."})
    res.check("мусор в памяти — заявка без дня", out["bad"], ["Cerere de programare", "trimisă sâmbătă, 09.01"])
    res.check("сервер спрошен о живых и о закрытых за сутки; стёртая закрытая остаётся закрытой", out["asks"],
              {"gone": [["Cerere de programare", "trimisă azi, 11:00", "Nu se mai păstrează", ""], 0, "r:gone"], "shut": 0,
               "reopened": "r:open", "kept": "r:booked", "lost": "r:gone"})
    res.check("неизвестно, дошла ли, — так и сказано; через сутки её нет", out["unsure"],
              [[["Cerere de programare", "trimisă azi, 11:00", "Nu știm dacă a ajuns",
                 "Trimiteți-o din nou: clinica nu o primește de două ori."], 1, "r:unsure"], []])
    res.check("дошла после обрыва — клиника появилась", out["arrived"], ["BBBBBB", ["r:wait"]])
    res.check("убрали, пока сервер отвечал, — заявка не вернулась", out["race"], [])
    res.check("за полночь «mâine» становится «azi», а «azi» — «ieri»", (out["night"], out["after"]),
              (["trimisă azi, 23:00", "Primită de clinică · așteptați apelul", "Cererea nu este încă o programare. O cerere nouă — de mâine, 23:00."],
               ["trimisă ieri, 23:00", "Primită de clinică · așteptați apelul", "Cererea nu este încă o programare. O cerere nouă — de azi, 23:00."]))
    page = mea_page.page([{**CARDS[0], "hours": [["09:00", "13:00", "14:00", "19:00"]] * 7}], NOW)
    res.check("часы с перерывом: «сегодня» и вся неделя", (page.count("Azi 09:00–13:00, 14:00–19:00"),
              page.count("<span class='nb'>09:00–13:00</span>, <span class='nb'>14:00–19:00</span>")), (1, 7))
    res.check("телефон без листов: вопрос — окном браузера", out["oldPhone"], ["ZZZZZZ:Fosta Dent"])


SUITES = [
    ("Clinica mea: страница, вкладки, часы", suite_page),
    ("Clinica mea: память телефона, заявки, «Scoate» — исполнением", suite_script),
]
