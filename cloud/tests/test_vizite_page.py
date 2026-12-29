"""Страница визита и раздел «Vizitele mele»: состояния, слова, чужой текст, память телефона — `vizite.js` исполнением."""
import itertools
import json
import re
import sys
from datetime import datetime, timedelta, timezone

from harness import CLOUD, Result

sys.path.insert(0, str(CLOUD))
from app import catalog_page, cereri_page, config, mea_page, vizite_page  # noqa: E402
from test_mea import _MEA, CARDS, NOW, _card  # noqa: E402
from test_patient import _loose, _node, _text, _Tree  # noqa: E402

START = datetime(2027, 1, 13, 12, 0, tzinfo=timezone.utc)      # среда, 14:00 в Кишинёве
AT = "2027-01-12T17:42:00Z"
EVIL = "<img src=x onerror=alert(1)>'\"&"
PRICE = re.compile(r"premium|plus|basic|\blei\b|тариф", re.I)


def ts(at: datetime) -> str:
    return f"{at:%Y-%m-%dT%H:%M:%SZ}"


def view(**over) -> dict:
    """Образец модели `vizite.view`: готовый JSON."""
    return {"cod": "VVVVVV", "lang": "ro", "name": "Zâmbet Dent", "tel": "+373 00 000 012", "clinic": "AAAAAA", "start": ts(START),
            "state": "early", "at": "", "can": False, "late": 0, "can_late": False, "moved": False, "call": "", "way": True, **over}


STATES = {
    "early": view(), "eve": view(call="eve"), "ask": view(state="ask", can=True),
    "ask_day": view(state="ask", can=True, can_late=True), "yes": view(state="yes", at=AT, can=True),
    "yes_day": view(state="yes", at=AT, can=True, can_late=True), "late": view(state="yes", at=AT, can=True, can_late=True, late=20),
    "no": view(state="no", at=AT, can=True), "yes_off": view(state="yes", at=AT, call="eve"), "late_off": view(state="yes", at=AT, late=30),
    "no_off": view(state="no", at=AT), "moved": view(moved=True, call="moved"), "moved_ask": view(state="ask", can=True, moved=True),
    "moved_yes": view(state="yes", at=AT, can=True, moved=True), "past": view(state="past", start=ts(NOW - timedelta(days=1))),
    "closed": view(state="closed", start="", way=False), "far": view(way=False),
}


def _page(v: dict, now: datetime = NOW, lang: str = "ro", **over) -> str:
    return vizite_page.page(v, now, lang, **{"mark": "semn", "crd": CARDS[0], **over})


def _cards(page: str) -> list:
    """Карточки визита, которые человек видит: образец для скрипта спрятан."""
    found = []

    def walk(node):
        if isinstance(node, str) or "hidden" in node[1]:
            return
        if node[0] == "article":
            found.append(node)
        for kid in node[2]:
            walk(kid)
    walk(_Tree(page).root)
    return found


def _press(node) -> list:
    out = [] if isinstance(node, str) else [node[1]["value"]] if node[1].get("name") == "a" else []
    return out if isinstance(node, str) else out + [x for k in node[2] for x in _press(k)]


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def suite_states(res: Result) -> None:
    pages = {k: _page(v) for k, v in STATES.items()}
    cards = {k: _cards(p) for k, p in pages.items()}
    res.check("на странице один визит, и он первый — выше карточки клиники",
              [k for k, c in cards.items() if len(c) != 1 or pages[k].index("card vz") > pages[k].index("card cl")], [])
    res.check("кнопки ответа — только там, где отвечать можно", {k: _press(c[0]) for k, c in cards.items()},
              {**dict.fromkeys(STATES, []), "ask": ["yes", "no"], "moved_ask": ["yes", "no"], "yes": ["no"], "moved_yes": ["no"], "no": ["yes"],
               "ask_day": ["yes", "no", "late10", "late20", "late30"], "yes_day": ["no", "late10", "late20", "late30"], "late": ["intime", "no"]})
    said = {k: {lng: _flat(_text(c[0], lng)) for lng in ("ro", "ru")} for k, c in cards.items()}
    has = {"early": ("miercuri, 13.01, ora 14:00", "среда, 13.01, 14:00"),
           "eve": ("Nu puteți veni sau întârziați? Sunați la clinică.", "Не сможете прийти или опаздываете? Позвоните в клинику."),
           "ask": ("Veniți la programare?", "Вы придёте на приём?"), "yes": ("Ați răspuns: Vin", "Ваш ответ: приду"),
           "yes_off": ("Ați răspuns: Vinmarți, 12.01, 19:42", "Ваш ответ: придувторник, 12.01, 19:42"),
           "late": ("Întârzii · 20 minRăspunsul ajunge la recepția clinicii.", "Опаздываю · 20 минОтвет получит регистратура клиники."),
           "no": ("Ați răspuns: Nu pot veni", "Ваш ответ: не смогу прийти"),
           "moved": ("Nu puteți veni la ora nouă? Sunați la clinică.", "Не сможете прийти в новый час? Позвоните в клинику."),
           "past": ("Vizita a trecut", "Визит прошёл"), "closed": ("Vizita a fost schimbată sau anulată. Sunați la clinică.", "Визит изменён или отменён. Позвоните в клинику.")}
    res.check("состояние названо на обоих языках", [k for k, (ro, ru) in has.items() if ro not in said[k]["ro"] or ru not in said[k]["ru"]], [])
    res.check("«звоните» — и там, где право есть, а вопроса нет", [k for k in STATES if "sau întârziați" in said[k]["ro"]], ["eve", "yes_off"])
    res.check("после «Întârzii» клинику не называем извещённой", [k for k, p in pages.items() if "Am anunțat" in p or "Мы сообщили" in p], [])
    res.check("плашка переноса — пока на новый час не ответили; прежнего часа сервер не пишет",
              ([k for k in STATES if "a fost mutată" in said[k]["ro"]], [k for k in STATES if "<s>" in pages[k]]), (["moved", "moved_ask"], []))
    res.ok("закрытый визит — без часа, с телефоном клиники",
           not re.search(r"\d\d:\d\d", said["closed"]["ro"]) and "tel:+37300000012" in json.dumps(cards["closed"]), said["closed"])
    for name, args in (("closed", (STATES["early"], "ro")),):
        got = _flat(_text(_cards(getattr(vizite_page, name)(*args))[0]))
        res.ok("closed(): час убран и из живой модели", "14:00" not in got and "anulată" in got, got)
    res.ok("нажатие без ответа не требуется: только что ответил — благодарность, позже — ответ и время",
           "Mulțumim! Vă așteptăm." in _flat(_text(_cards(_page(STATES["yes"], just=True))[0])) and "Mulțumim" not in said["yes"]["ro"])
    days = {n: _flat(_text(_cards(_page(view(), START - timedelta(hours=h)))[0])) for n, h in (("azi", 13), ("mâine", 15), ("", 39))}
    res.check("«azi» и «mâine» — от дня визита по Кишинёву", [next((w for w in ("azi", "mâine") if w in t), "") for t in days.values()], ["azi", "mâine", ""])
    res.check("«Cum ajung» — только с разрешения клиники и с карточкой каталога",
              [_page(v, crd=c).split("model-v")[0].count("google.com/maps") for v, c in ((view(), CARDS[0]), (STATES["far"], CARDS[0]), (view(), None))], [1, 0, 0])
    res.check("про тариф — ни слова", [k for k, p in pages.items() if PRICE.search(_text(_Tree(p).root) + _text(_Tree(p).root, "ru"))], [])


def suite_page(res: Result) -> None:
    page = _page(STATES["ask"], keep=True)
    tree = _Tree(page)
    form = next(n for n in tree.all if n[0] == "form")
    fields = {k[1]["name"]: k[1]["value"] for k in form[2] if not isinstance(k, str) and k[0] == "input"}
    res.check("ответ — обычной формой на адрес визита: подпись, язык и час, который видит человек",
              (form[1].get("method"), form[1].get("action"), fields), ("post", "/app/vizita/VVVVVV", {"t": "semn", "l": "ro", "u": "2027-01-13T12:00:00Z"}))
    loose = [x for lng in ("ro", "ru") for x in _loose(_page(STATES["ask"], lang=lng, keep=True)) if "?l=" not in x]
    res.check("ни строковых скриптов и стилей, ни чужих адресов", loose, [])
    res.ok("карта открывается без адреса страницы", all("noreferrer" in n[1].get("rel", "") for n in tree.all if "google.com" in n[1].get("href", "")))
    for lng in ("ro", "ru"):
        p = _page(STATES["ask"], lang=lng, keep=True)
        res.check(f"без скрипта страница на языке кода, второй — адресом ({lng})",
                  (f"<html lang='{lng}' data-l='{lng}'>" in p, "href='?l=ro'" in p, "href='?l=ru'" in p, "href='#r" in p), (True, True, True, False))
    head = page.split("</head>")[0]
    res.check("предпросмотр ссылки: ни клиники, ни часа, ни кода", [w for w in ("Zâmbet", "13.01", "14:00", "VVVVVV") if w in head], [])
    hidden = {n[1].get("id"): "hidden" in n[1] for n in tree.all if n[1].get("id") in ("pas", "nup", "model-v")}
    pics = [n[1] for p in (page, _page(STATES["ask"], lang="ru"), _page(STATES["closed"])) for n in _Tree(p).all
            if n[0] == "meta" and n[1].get("property", "").startswith("og:image")]
    res.check("картинка ссылки — календарь: галочка над чужим сообщением читалась бы как «подтверждено»",
              [(m["property"], m["content"]) for m in pics],
              [("og:image", f"https://{config.LINK_HOST}/og/vizita.png"), ("og:image:width", "1200"), ("og:image:height", "630"), ("og:image:alt", "")] * 3)
    res.check("что делает только скрипт, без него не видно", hidden, {"pas": True, "nup": True, "model-v": True})
    res.check("«хранить» предлагается, только когда сервер разрешил, и не у закрытого",
              ["id='pas'" in p for p in (page, _page(STATES["ask"]), _page(STATES["closed"], keep=True))], [True, False, False])
    offer = _page(STATES["ask"], keep=True)
    res.check("«хранить» не обещает всех новых визитов: второй телефон увидит только свой",
              ["Pe acest telefon pot apărea și vizitele noi la Zâmbet Dent." in offer, "На этом телефоне могут появиться и новые визиты в Zâmbet Dent." in offer], [True, True])
    res.check("iPhone открывает только сервер", [" data-ios" in _page(STATES["ask"], keep=True, ios=x) for x in (False, True)], [False, True])
    evil = _page(view(name=EVIL, tel=EVIL, cod="VVVVVV", state="ask", can=True), mark=EVIL, keep=True, crd=_card("AAAAAA", EVIL, addr_ro=EVIL, addr_ru=EVIL, sector=EVIL))
    nodes = _Tree(evil).all
    res.check("имя, адрес, телефон и подпись — текстом, а не разметкой",
              ([n[0] for n in nodes if n[0] == "img"], [a for n in nodes for a in n[1] if a.startswith("on")], EVIL in _text(_Tree(evil).root)), ([], [], True))
    dead = vizite_page.dead("ru")
    res.check("кода нет: ни клиники, ни кнопок, ни скрипта визитов", (_press(_Tree(dead).root), "tel:" in dead, "vizite.js" in dead, [x for x in _loose(dead) if "?l=" not in x]),
              ([], False, False, []))
    res.ok("кода нет — слова прежней страницы", "Linkul nu mai este valabil" in dead and "Ссылка больше не действует" in dead)
    many = vizite_page.dead("ro", True)
    res.check("предел попыток: «позже или позвоните», о самой ссылке — ни слова ни в одном языке",
              ("Încercați din nou peste o oră sau sunați la clinică." in many, "Попробуйте через час или позвоните в клинику." in many,
               re.findall(r"linkul|ссылк|valabil|expirat|istek|истёк", _text(_Tree(many).root), re.I), "Prea multe" in dead), (True, True, [], False))
    bare = _page(STATES["early"], crd=None)
    res.check("клиники нет в каталоге: визит и звонок есть, карточки и заявки нет",
              ("tel:+37300000012" in bare, "card cl" in bare, "/app/cerere/" in bare), (True, False, False))


def suite_off(res: Result) -> None:
    """Без визитов страницы прежние: раздел и галочка приходят только по слову сервера."""
    plain, on = mea_page.page(CARDS, NOW), mea_page.page(CARDS, NOW, True)
    res.check("«Clinica mea» без визитов — ни раздела, ни образцов, ни скрипта",
              [w for w in ("vizite", "vizita", "model-v", "semne", "nup", "nemers") if w in plain], [])
    cut = on
    for piece in (vizite_page.section() + vizite_page.code_form(), vizite_page.tail(), vizite_page.head(), vizite_page.failed(),
                  f" <span id='cu-vizite'>{catalog_page.say('nup_t', words=vizite_page.T)}</span>"):
        res.check("с визитами добавлен кусок — один раз", cut.count(piece), 1)
        cut = cut.replace(piece, "", 1)
    res.ok("остальная «Clinica mea» — байт в байт", cut == plain)
    to = {"clinic": "c1", "kid": "k", "pk": "p"}
    form, more = cereri_page.page(CARDS[0], to, "m", "", NOW), cereri_page.page(CARDS[0], to, "m", "", NOW, keep=True)
    box = cereri_page._keep(False)
    res.ok("форма заявки без галочки — прежняя, с нею — на одну галочку больше", "pastrez" not in form and more.replace(box, "", 1) == form)
    res.ok("галочка пустая и спрятана, пока скрипт не узнал телефон", " checked" not in box and " hidden>" in box and "data-ios" not in box
           and " data-ios" in cereri_page._keep(True))


# ---------- скрипт ----------

_HEAD = _MEA.split("const H = 3600000")[0]
for _was, _now in (('["pacient.js", "mea.js"]', '["pacient.js", "vizite.js", "mea.js"]'),
                   ("win[t] = f; }}, tab", "const w = win[t]; win[t] = w ? (e) => { w(e); f(e); } : f; }}, tab"),
                   ("structuredClone(D.page)", "structuredClone(D[o.page || 'page'])"),
                   ("replace: (u) => gone.push(u)}", "replace: (u) => gone.push(u), assign: (u) => gone.push(u)}"),
                   ("fetch: async (u) => {", "alert: (s) => alerts.push(s), fetch: async (u, q) => { if (q && q.method === 'POST') return o.post(u, JSON.parse(q.body), mem);"),
                   ("asked = [], gone = []", "asked = [], gone = [], alerts = []"),
                   ("return {$, mem,", "return {root, gone, alerts, seen, $, mem,"),
                   ("for (const s of src) new", "for (const s of o.page && o.page !== 'page' ? src.slice(0, 2) : src) new")):
    assert _HEAD.count(_was) == 1, _was
    _HEAD = _HEAD.replace(_was, _now)
_VIZ = _HEAD + r"""
const more = El.prototype.querySelectorAll;
El.prototype.querySelectorAll = function (sel) {
  const m = /^(\S+)>(\w+)$/.exec(sel);
  return m ? more.call(this, m[1]).flatMap((e) => e.kids.filter((k) => k.tag === m[2])) : more.call(this, sel);
};
Object.defineProperty(El.prototype, "childNodes", {get() { return this.kids; }});
Object.defineProperty(El.prototype, "tagName", {get() { return this.tag.toUpperCase(); }});
const J = JSON.stringify, out = {}, NR = "n".repeat(22), N2 = "m".repeat(22);
const reply = (json, status = 200) => ({ok: status < 400, status, json: async () => json});
const mem = (v, more = {}) => ({"dp-clinici": J([{c: "AAAAAA", n: "Zâmbet Dent"}]), "dp-vizite": J([{nr: NR, c: "AAAAAA", n: "Zâmbet Dent", v}]), ...more});
const down = async () => { throw new TypeError("network"); };
/** Сервер: список визитов по номеру, журнал запросов. */
const server = (lists, log = [], extra = {}) => { const f = async (u, b) => { log.push([u, b]); const k = u.split("/").pop(); return k in extra ? extra[k](b) : reply(k !== "vizite" ? {ok: true} : {ok: true, gone: b.nr.filter((x) => !(x in lists)), vizite: b.nr.flatMap((x) => (lists[x] || []).map((v) => v && typeof v === "object" ? {...v, nr: x} : v))}); }; f.log = log; return f; };
const vis = (p) => p.root.querySelectorAll("article").filter((e) => p.seen(e) && (e.a.class || "").includes("vz"));
const rows = (p) => p.$("viz").kids.filter((e) => e.tag === "a").map((e) => [e.a.href, e.show()]);
const open_ = (el, p) => el.querySelectorAll("[data-p]").filter((e) => !e.hidden).map((e) => e.a["data-p"]);
const kept = (p) => JSON.parse(p.mem["dp-vizite"] || "[]").map((x) => [x.nr[0], x.c, x.v.length]);
const ru = (e) => e.hidden || e.a.class === "ro" ? "" : e.kids.map((k) => typeof k === "string" ? k : ru(k)).join("");
let p;
out.match = {};
for (const [k, v] of Object.entries(D.states)) {
  p = await open(mem([v]), {post: down}); const el = vis(p)[0];
  out.match[k] = el ? [open_(el, p), el.show(), ru(el), el.querySelector("[data-suna]").a.href, p.seen(el.querySelector("[data-drum]")) ? el.querySelector("[data-drum]").a.href : ""] : null;
}
p = await open(mem([D.states.ask]), {post: down}); const f = vis(p)[0].querySelector("form");
p.doc.documentElement.lang = "ru"; (p.ev.submit || []).forEach((g) => g({target: f}));
out.form = [f.a.action, f.a.method, ...["t", "l", "u"].map((k) => f.querySelector("[name=" + k + "]").value)];
let api = server({[NR]: [D.states.yes, D.second]});
p = await open(mem([D.states.early]), {post: api}); out.fresh = [vis(p).map((e) => open_(e, p)), rows(p), api.log, kept(p)];
p = await open(mem([D.second, D.gone, D.states.past, D.states.closed, D.states.early]), {post: down});
out.order = [vis(p).map((e) => open_(e, p).concat(e.querySelector(".zi").show())), rows(p)];
p = await open(mem([D.stale]), {post: down}); out.stale = [open_(vis(p)[0], p), p.seen(vis(p)[0].querySelector("[data-zi-0]"))];
// перенос: прежний час помнит телефон
const moved = async (steps) => { let m = mem([steps[0]]), q; for (const s of steps.slice(1)) q = await open(m, {post: server({[NR]: [s]})}); const e = vis(q)[0]; return [open_(e, q), q.seen(e.querySelector("s")) ? e.querySelector("s").show() : ""]; };
const at = (start, more = {}) => ({...D.states.early, start, moved: true, ...more}), A = D.states.early.start, B = "2027-01-15T08:30:00Z", C = "2027-01-18T08:30:00Z";
out.moved = {once: await moved([D.states.early, at(B)]), stays: await moved([D.states.early, at(B), at(B)]), back: await moved([D.states.early, at(B), at(A)]),
  backStays: await moved([D.states.early, at(B), at(A), at(A)]), again: await moved([D.states.early, at(B), at(A), at(C)]), unknown: await moved([at(B), at(B)]),
  answered: await moved([D.states.early, at(B, {state: "yes", at: D.states.yes.at}), at(C)])};
// отказ от хранения
const stop = async (post, page) => { const q = await open(mem([D.states.early], {"dp-dev": "d"}), {post, page}); const was = kept(q); await q.click("nup"); const o = [q.$("foaie-v").open, depth]; await q.click("nup-da");
  return {was, o, open: q.$("foaie-v").open, kept: kept(q), words: q.$("foaie-v").querySelectorAll(".nemers>span").filter((e) => !e.hidden).map((e) => e.show()).join(""), nup: q.seen(q.$("nup")), log: post.log, codes: q.codes(), focused}; };
out.stop = {ok: await stop(server({[NR]: [D.states.early]})), net: await stop(server({}, [], {vizite: down, renunta: down})), bad: await stop(server({}, [], {vizite: down, renunta: () => reply({ok: false, code: "slow_down"}, 429)}))};
depth = 0; p = await open(mem([D.states.early]), {post: down}); await p.click("nup"); p.win.popstate({}); await wait(); out.phoneBack = [p.$("foaie-v").open, kept(p).length]; depth = 0;
// «Scoate clinica»: номер уходит с сервера раньше памяти
const leave = async (post, m) => { const q = await open(m || mem([D.states.early]), {post}); await q.click("scoate"); const told = q.seen(q.$("cu-vizite")); await q.click("da"); depth = 0; return [told, q.$("foaie").open, q.codes().length, kept(q).length, q.$("foaie").querySelectorAll(".nemers>span").filter((e) => !e.hidden).length, (post.log || []).map((x) => x[0].split("/").pop())]; };
out.leave = {ok: await leave(server({[NR]: []})), net: await leave(server({}, [], {vizite: down, renunta: down})), none: await leave(server({}), {"dp-clinici": J([{c: "AAAAAA", n: ""}])})};
// заявка, по которой записали
const asked = (st) => ({"dp-cereri": J([{id: "r", c: "AAAAAA", st, at: T0 - 3600000}])});
const reqs = async (v, st) => { const q = await open(mem(v, asked(st)), {post: down, st: {r: st}}); return q.rows().length; };
out.booked = [await reqs([D.states.early], "booked"), await reqs([D.states.past], "booked"), await reqs([], "booked"), await reqs([D.states.early], "open")];
// сервер забыл номер; клиника выбрана другая; мусор
p = await open(mem([D.states.early], asked("booked")), {post: down}); await p.click("scoate"); out.named = [p.seen(p.$("cu")), p.seen(p.$("fara"))]; depth = 0;
p = await open(mem([D.states.early]), {post: server({})}); out.forgot = [kept(p), vis(p).length, p.seen(p.$("vizite"))];
p = await open(mem([D.states.early], {"dp-clinici": J([{c: "BBBBBB", n: ""}, {c: "AAAAAA", n: ""}])}), {post: down}); out.other = [vis(p).length, p.seen(p.$("vizite")), p.card()];
p = await open(mem([{...D.states.moved, w: D.second.start}, D.second]), {post: server({[NR]: [D.second]})}); await p.click("scoate"); depth = 0;
out.away = [kept(p), vis(p).length, vis(p)[0].show().includes("27.01"), /anulat|mutat/.test(p.$("viz").show())];
p = await open(mem([D.states.moved]), {post: server({[NR]: []})}); out.away.push(vis(p).length, p.seen(p.$("nup")), /anulat|mutat/.test(p.$("vizite").show()));
p = await open(mem([]), {post: down}); out.empty = [vis(p).length, p.seen(p.$("nup")), p.$("vizite").classList.contains("on")];
out.junk = [];
for (const bad of D.junk) { p = await open({"dp-clinici": J([{c: "AAAAAA", n: ""}]), "dp-vizite": bad}, {post: server({[NR]: [null, 5, {cod: "x"}, {...D.states.early, start: "ieri"}, {...D.states.early, cod: "../x"}]})}); out.junk.push([p.card(), vis(p).length]); }
p = await open(mem([{...D.states.early, name: D.evil, tel: D.evil + "+1a2"}]), {post: down}); out.evil = [vis(p)[0].querySelector(".nm").textContent === D.evil, vis(p)[0].walk().filter((e) => e.tag === "img").length, vis(p)[0].querySelector("[data-suna]").a.href];
// значок на iPhone
p = await open({}, {post: down}); out.icon = [p.seen(p.$("cod"))]; p = await open({}, {post: down, standalone: true}); out.icon.push(p.seen(p.$("cod")));
for (const v of [" vv2vvv ", "VV0VVV", "../../x", "VVVVV"]) { p.$("semne").value = v; p.$("cod").on.submit[0]({preventDefault() {}}); } out.code = [p.gone, p.$("semne").a["aria-invalid"]];
// страница визита
const one = (more = {}) => ({page: "ask", post: down, ...more}), pas = (q) => !!q.$("pas") && q.seen(q.$("pas"));
p = await open({}, one()); out.swap = p.swaps; out.offer = [pas(p), p.seen(p.$("nup"))]; out.iphone = [pas(await open({}, one({standalone: false}))), pas(await open({}, one({standalone: false, page: "ios"}))), pas(await open({}, one({closed: true})))];
api = server({[NR]: [D.states.ask, D.second]}, [], {tine: () => reply({ok: true, nr: NR, clinica: "AAAAAA", nume: "Zâmbet Dent"})});
p = await open({}, one({post: api})); await p.click("pas-da"); out.keep = [pas(p), p.seen(p.$("nup")), kept(p), p.codes(), rows(p).map((x) => x[0]), api.log.map((x) => [x[0], x[1]]), focused];
p = await open(mem([D.second]), one({post: server({[NR]: [D.second]})})); out.child = [pas(p), p.seen(p.$("nup"))]; out.childNet = pas(await open(mem([D.second]), one()));
p = await open({}, one({post: server({}, [], {tine: down})})); await p.click("pas-da"); out.keepNet = [pas(p), kept(p), p.$("pas").querySelectorAll(".nemers>span").filter((e) => !e.hidden).map((e) => e.show()).join("")];
p = await open({}, one({post: server({[N2]: []}, [], {tine: () => reply({ok: true, nr: N2, clinica: "", nume: "Fără Fișă"})})})); await p.click("pas-da"); out.cardless = [JSON.parse(p.mem["dp-clinici"])[0].c === N2, pas(p)];
p = await open(mem([D.states.ask]), one({page: "moved", post: server({[NR]: [{...D.states.moved, start: B}]})})); out.struck = [p.root.querySelector(".vz .mut").querySelector("s").show(), pas(p)];
console.log(JSON.stringify(out));
"""


def suite_script(res: Result) -> None:
    second = view(cod="WWWWWW", start="2027-01-27T07:30:00Z")
    junk = ["", "{", "null", "5", '"x"', "[null,1,[]]", '[{"c":"AAAAAA"}]', '[{"nr":5,"c":"AAAAAA","v":[]}]', '[{"nr":"n","c":"AAAAAA","v":{"a":1}}]',
            '[{"nr":"nnnnnnnnnnnnnnnnnnnnnn","c":"AAAAAA","v":[null,3,{},{"cod":"VVVVVV"},{"cod":"<b>","name":"a","tel":"1","state":"early","start":"2027-01-13T12:00:00Z"}]}]']
    data = {"page": _Tree(mea_page.page(CARDS, NOW, True)).root, "ask": _Tree(_page(STATES["ask"], keep=True)).root,
            "ios": _Tree(_page(STATES["ask"], keep=True, ios=True)).root, "moved": _Tree(_page(view(moved=True, call="moved", start="2027-01-15T08:30:00Z"), keep=True)).root,
            "states": {k: {**v, "t": "semn" if v["can"] else ""} for k, v in STATES.items()}, "second": second, "evil": EVIL, "junk": junk,
            "gone": view(cod="GGGGGG", state="past", start=ts(NOW - timedelta(days=3, minutes=1))),
            "stale": view(state="ask", can=True, can_late=True, start=ts(NOW - timedelta(minutes=1)))}
    files = {f: catalog_page.asset("/app/" + f).decode() for f in ("pacient.js", "vizite.js", "mea.js")}
    out = _node(res, "import('./run.mjs').catch((e) => { console.log(e.stack); process.exit(1); });",
                {"run.mjs": _VIZ, **files, "in.json": json.dumps(data, ensure_ascii=False)})
    if out is None:
        return
    want = {}
    for k, v in STATES.items():
        card = _cards(_page(v))[0]
        links = [n[1] for n in _Tree(_page(v).split("<div id='viz'>")[0]).all if n[0] == "a" and "btn sm" in n[1].get("class", "")]
        want[k] = [vizite_page.parts(v), *(_flat(_text(card, lng)) for lng in ("ro", "ru")), links[0]["href"], links[1].get("href", "")]
    got = {k: v and [v[0], _flat(v[1].replace("\u00a0", " ")), _flat(v[2].replace("\u00a0", " ")), v[3], v[4]] for k, v in out["match"].items()}
    res.check("карточка из памяти телефона — слово в слово серверная, во всех состояниях и на двух языках", {k: v for k, v in got.items() if v != want[k]}, {})
    combos = list(itertools.product(("early", "ask", "yes", "no", "past", "closed"), (0, 20), *[(False, True)] * 3, ("", "eve", "moved")))
    res.ok("правило частей проходит всю модель", all(vizite_page.parts(view(state=s, late=l, can=c, can_late=d, moved=m, call=a)) is not None for s, l, c, d, m, a in combos))
    res.check("ответ с «Clinica mea» — той же формой; язык — нынешний", out["form"], ["/app/vizita/VVVVVV", "post", "semn", "ru", "2027-01-13T12:00:00Z"])
    res.check("сперва последнее, потом свежее с сервера: первый — карточкой, следующий — строкой", out["fresh"],
              [[["vin", "numai"]], [["/app/vizita/WWWWWW", "27ianmiercuri, 27.01, ora 09:30Zâmbet Dent"]],
               [["/app/api/vizite", {"nr": ["n" * 22]}]], [["n", "AAAAAA", 2]]])
    res.check("порядок: будущие по часу, изменённый, прошедший; старше трёх дней нет", out["order"],
              [[["miercuri, 13.01, ora 14:00"], ["inchis", ""]],
               [["/app/vizita/WWWWWW", "27ianmiercuri, 27.01, ora 09:30Zâmbet Dent"], ["/app/vizita/VVVVVV", "10ianduminică, 10.01, ora 12:00Vizita a trecut"]]])
    res.check("без связи начавшийся визит — уже прошедший, отвечать нечем", out["stale"], [["trecut"], False])
    old, plate = "miercuri, 13.01, ora 14:00", ["mut"]
    res.check("прежний час зачёркнут, пока визит на новом; вернулся — ни часа, ни плашки; не знали — плашка без часа", out["moved"],
              {"once": [plate, old], "stays": [plate, old], "back": [[], ""], "backStays": [[], ""], "again": [plate, old], "unknown": [plate, ""],
               "answered": [plate, "vineri, 15.01, ora 10:30"]})
    s = out["stop"]
    res.check("«больше не хранить»: вопрос, ответ сервера, потом память; клиника остаётся",
              (s["ok"]["o"], s["ok"]["open"], s["ok"]["kept"], s["ok"]["nup"], s["ok"]["log"][-1], s["ok"]["codes"], s["ok"]["focused"]),
              ([True, 1], False, [], False, ["/app/api/vizite/renunta", {"nr": ["n" * 22]}], ["AAAAAA:Zâmbet Dent"], "h1"))
    res.check("нет связи — ничего не стёрто, и сказано об этом", (s["net"]["kept"], s["net"]["open"], s["net"]["words"]),
              (s["net"]["was"], True, "Nu este internet. Nu am șters nimic, încercați din nou."))
    res.check("сервер отказал — ничего не стёрто, про интернет не врём", (s["bad"]["kept"], s["bad"]["words"]), (s["bad"]["was"], "Nu am șters nimic, încercați din nou."))
    res.check("«назад» телефона закрывает вопрос", out["phoneBack"], [False, 1])
    res.check("«Scoate clinica»: сперва номер на сервере; нет связи — клиника и визиты на месте; визитов нет — сервер не спрошен", out["leave"],
              {"ok": [True, False, 0, 0, 0, ["vizite", "renunta"]], "net": [True, True, 1, 1, 2, ["vizite", "renunta"]], "none": [False, False, 0, 0, 0, []]})
    res.check("записанная заявка не повторяет будущий визит; прошёл или визитов нет — видна; живая видна всегда", out["booked"], [0, 1, 1, 1])
    res.check("«Scoate clinica»: спрятанная за визитом заявка тоже названа — она сотрётся", out["named"], [True, False])
    res.check("сервер номера не знает — телефон его забыл, раздела нет", out["forgot"], [[], 0, False])
    res.check("визит ушёл на другой телефон: исчез молча — ни «отменён», ни «перенесён», остальные на месте, номер цел",
              out["away"], [[["n", "AAAAAA", 1]], 1, True, False, 0, True, False])
    res.check("визиты — только показанной клиники", out["other"], [0, False, "BBBBBB"])
    res.check("визитов ещё нет — есть только «больше не хранить»", out["empty"], [0, True, False])
    res.check("мусор в памяти и в ответе страницу не ломает", out["junk"], [["AAAAAA", 0]] * len(junk))
    res.check("чужое имя — текстом, звонок — только цифры", out["evil"], [True, 0, "tel:112"])
    res.check("шесть знаков — только у значка на iPhone; негодный код никуда не ведёт", (out["icon"], out["code"]), ([False, True], [["/app/vizita/VV2VVV"], "true"]))
    res.check("страница визита предлагает хранить; Safari на iPhone — по слову сервера, закрытая память — нет", (out["offer"], out["iphone"]),
              ([True, False], [False, True, False]))
    res.check("«хранить здесь»: номер, клиника и список в телефоне, предложение ушло", out["keep"],
              [False, True, [["n", "AAAAAA", 2]], ["AAAAAA:Zâmbet Dent"], ["/app/vizita/WWWWWW"],
               [["/app/api/vizite/tine", {"cod": "VVVVVV", "nr": []}], ["/app/api/vizite", {"nr": ["n" * 22]}]], "h1"])
    res.check("номер клиники есть, а этот визит на другого — хранить предложено, когда сервер это подтвердил", (out["child"], out["childNet"]), ([True, True], False))
    res.check("страница после ответа перезагружается обычным GET: адрес в истории заменён на свой", out["swap"], ["/app/mea"])
    res.check("«хранить» без связи: ничего не записано, сказано словами", out["keepNet"], [True, [], "Nu este internet. Încercați din nou."])
    res.check("клиника без карточки каталога тоже хранится", out["cardless"], [True, False])
    res.check("страница визита: прежний час дописан из памяти телефона", out["struck"], ["miercuri, 13.01, ora 14:00", False])


SUITES = [
    ("Страница визита: состояния и слова", suite_states),
    ("Страница визита: форма, языки, предпросмотр, чужой текст", suite_page),
    ("Vizitele mele: без визитов страницы прежние", suite_off),
    ("Vizitele mele: память телефона, перенос, отказ — исполнением", suite_script),
]
