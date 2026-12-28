// Приложение сотрудника: вход и замок, шапка с часом копии, нижняя панель, реестр экранов, «Pacienți» и «Mai mult».
const D = document.body.dataset, T = JSON.parse(D.t);
const [db, ui, cards, { marks }, pin, leaga] = await Promise.all([D.store, D.ui, D.cards, D.cauta, D.pin, D.leaga].map((x) => import(x)));
const { h, icon, btn, link, big, end, warn, screen, tile, api, say, local, hm, long, short, cap, many, phone, back } = ui;
const DAY_SCREENS = Object.fromEntries(await Promise.all(["zi", "fisa", "scrie", "cer"].map(async (k) => [k, await import(D[k])])));

const POLL = 20000, IDLE = 5 * 60000, AWAY = 60000, WATCH = 5000;
// код сервера → [заголовок, текст]; «стереть» — только своя клиника
const WIPE = { phone_off: ["M6", "M6/2"], opt_off: ["M7", "M7/2"], half_gone: ["P11"] };
const SHUT = { phone_lipsa: ["Z16"], opt_neplatit: ["M8", "M8/2"], license_off: ["M8", "M8/2"], prea_multi: ["M9", "M9/2"], ios_off: ["L15"] };
const RELINK = ["phone_off", "phone_lipsa", "half_gone"];
const BAND = { key_changed: "M10/2", se_verifica: "Z12", depozit_off: "Z12", slow_down: "Z15", prea_multe_fise: "Z19" };
const STATE = { neprimit: "Z18", lipsa: "Z9", se_pregateste: "Z8", noua: "Z10", prea_multe_fise: "Z19", drept: "S17" };

let ses = null;
const root = () => document.getElementById("app");
const zone = () => ses?.copy.clinic()?.fus;
const today = () => local(Date.now(), zone()).zi;
const words = (cod, vid = "") => {
  if (cod === "nu_e") return vid === "zi" ? T.D4 : T.F14;
  if (cod === "lipsa" && vid === "zi") return T.D18;
  if (cod === "departe") return T.D18.split(". ")[0] + ".";
  if (cod === "se_pregateste") return prepares(ses.copy.state);
  return cod ? T[STATE[cod] || BAND[cod] || "Z13"] : "";
};
const prepares = ({ n, total }) => (total ? say(T.Z8, { n: many(n).replace(" de", ""), total: many(total) }) : T.Z8.split(":")[0]);

// ---------- вход ----------

const save = (row) => db.link(row, "");

// половины клиник, открытых с запуска страницы: вернулись к клинике без сети — её PIN всё ещё сверяется
const half = new Map();

async function enter(p) {
  cover(false);
  const list = await linked(), side = list.length > 1 ? back(() => choose(list), T["Z14/4"]) : null;
  for (const [id, h1] of half) if (id !== p.id && pin.stale(h1)) half.delete(id);
  p = list.find((x) => x.id === p.id);
  if (!p) return location.replace(D.home);      // клинику стёрли в соседнем окне
  const got = await pin.enter(p, half.get(p.id), side, async (x) => await db.get("phones", x.id).catch(() => null) || x);
  if (got.code) return refused(p, got.code);
  await open(got.p, got.box, got.held);
}

/** Клиники, у которых PIN заведён до конца. */
const linked = async () => (await db.all("phones")).filter((p) => p.wd).sort((a, b) => (b.last || 0) - (a.last || 0));

const choose = (list) => screen({ title: T.M11 }, h("main", { class: "pg" }, h("ul", { class: "menu" }, list.map((p) => h("li", {},
  h("button", { type: "button", onclick: () => enter(p) }, tile(p.name), h("span", { class: "m" }, h("b", {}, p.name)), icon("go", 20)))))));

function connect(list) {
  leaga.start({ known: list.length > 0, done: async (p) => {
    try {
      const got = await pin.choose(p, { second: list.some((x) => x.clinic !== p.clinic), save });
      if (got.code) return leaga.failed(p, T[WIPE[got.code]?.[0] || "Z13"]);
      history.replaceState(null, "", D.home);
      await open(got.row, got.box, got.held, got.note);
    } catch (e) {
      console.error(e.name);
      await db.forget(p.id).catch(() => {});
      await leaga.failed(p);
    }
  } });
}

/** Отказ сервера: у части кодов клиника стирается с телефона, у прочих данные остаются, а экран закрыт. */
async function refused(p, code) {
  if (ses) shut();
  const [title, text] = WIPE[code] || SHUT[code] || ["Z13"];
  if (WIPE[code]) { half.delete(p.id); await db.forget(p.id); }
  const others = (await linked().catch(() => [])).some((x) => x.id !== p.id);
  const again = RELINK.includes(code) ? link(T.L1, D.link) : WIPE[code] ? btn(others ? T.M11 : T.L1, () => location.replace(others ? D.home : D.link)) : btn(T.Z14, () => location.reload());
  // сервер телефона не знает, а данные на нём остались: убрать их можно только отсюда
  const lost = code === "phone_lipsa", box = h("div");
  if (lost) box.append(btn(T.M2, () => erase(p, box, () => refused(p, code)), "w"));
  screen({ title: p.name }, h("main", { class: "pg" }, big(WIPE[code] ? "r" : "w", WIPE[code] ? "x" : "lock"),
    h("h2", { role: "alert" }, T[title]), text && h("p", {}, T[text]), end(again, lost && others && btn(T.M11, () => location.replace(D.home), "w"), lost && box, p.tel && link(T["Z14/2"], "tel:" + p.tel, "w", "call"))));
}

// ---------- работа ----------

async function open(p, box, held, note = "") {
  const s = { p: { ...p, last: Date.now() }, held, stack: [], view: null, timers: [], touched: pin.mark(), note, band: "", until: 0, ready: false, turning: false, skip: false };
  s.copy = cards.copy({ p: s.p, box, db: db.copy(p.id), ask: (path, body) => answer(s, api(path, body)), today, changed: (what) => ses === s && s.ready && fresh(what) });
  ses = s;
  half.set(p.id, held);
  try {
    await db.patch(p.id, { last: s.p.last });
    await s.copy.load();
  } catch (e) {
    if (ses !== s) return;             // замок закрыл экран посреди чтения
    console.error(e.name);
    return refused(s.p, "");
  }
  if (ses !== s) return;
  s.ready = true;
  history.replaceState(null, "", D.home);
  frameUp();
  go("zi");
  s.timers.push(setInterval(tick, POLL), setInterval(watch, WATCH));
  tick();
  if (ui.standalone()) keep();
}

/** Не дать браузеру вытеснить копию. Просим только из значка: вкладке Samsung отказывает; отказ ничего не меняет. */
async function keep() {
  try { if (!await navigator.storage.persisted()) await navigator.storage.persist(); } catch { /* не умеет — живём без этого */ }
}

/** Каждый ответ сервера продлевает жизнь половине в памяти. */
async function answer(s, wait) {
  const r = await wait;
  if (!r.net) s.held.at = pin.mark();
  if (r.code === "slow_down") s.until = Date.now() + 1000 * (r.peste || 60);
  return r;
}

async function tick() {
  const s = ses;
  if (!s?.ready || document.hidden || s.running || Date.now() < s.until) return;
  s.running = true;
  try {
    const r = await s.copy.sync();
    if (ses !== s) return;
    if (!r.ok && !r.net && (WIPE[r.code] || SHUT[r.code])) return refused(s.p, r.code);
    s.band = !r.ok && !r.net ? T[BAND[r.code] || "Z13"] : r.ok && s.copy.limited() ? T.Z19 : "";
    const c = s.copy.clinic();
    if (c && (c.tel || "") !== (s.p.tel || "")) { s.p.tel = c.tel || ""; await db.patch(s.p.id, { tel: s.p.tel }); }
  } catch (e) {
    if (ses === s) console.error(e.name, e.code || "");
  } finally {
    s.running = false;
    if (ses === s) paint();
  }
}

// ---------- замок ----------

function shut() {
  const s = ses;
  ses = null;
  s.timers.forEach(clearInterval);
  s.view?.close?.();
  s.copy.close();
  el = {};
  root().replaceChildren();
}

/** Закрыть экран: ключи, карточки и указатель уходят из памяти, половина остаётся. */
function lock() {
  const { p, stack } = ses;
  shut();
  if (stack.length > 1) history.go(1 - stack.length);
  enter(p);
}

const cover = (on) => document.body.setAttribute("class", on ? "ascuns" : "");
let left = null, away = 0;
/** Сроки проверяются до показа: проверка при касании опоздала бы. */
function watch() {
  if (!ses) return;
  if (pin.stale(ses.held) || pin.since(ses.touched) >= IDLE || (left && pin.since(left) >= AWAY)) lock();
}
function visible() {
  clearTimeout(away);
  if (document.hidden) {
    left = pin.mark();
    away = setTimeout(watch, AWAY);
    return cover(true);
  }
  watch();
  left = null;
  cover(false);
  tick();
}

// ---------- шапка, строка копии, панель ----------

const NAV = [["zi", "day", "Z1"], ["pacienti", "search", "Z1/2"], ["scrie", "plus", "Z1/3"], ["mai", "dots", "Z1/4"]];
let el = {};
function frameUp() {
  el = { hd: h("header", { class: "hd" }), line: h("p", { class: "line", role: "status" }), band: h("div", { class: "bands" }), main: h("main", { class: "sc" }),
    nav: h("nav", { class: "tabs" }) };
  root().replaceChildren(el.hd, el.line, el.band, el.main, el.nav);
}

/** Кто за телефоном: имя есть у врача, прочих называет только программа. */
function me() {
  const c = ses.copy, own = c.names().filter((n) => n.startsWith("zi:")), med = own.length === 1 && !c.names().includes("cont") ? own[0].slice(3) : "";
  return { om: c.om(), med, nume: c.nume() || c.clinic()?.med?.find((m) => m.id === med)?.nume || "", drept: c.names() };
}

function head(what) {
  const { title, sub = "", back: act = null, right = [] } = el.what = what;
  el.hd.replaceChildren(...[act ? back(act, T["Z14/4"]) : h("i", { class: "pad" }), h("div", { class: "t" }, h("h1", {}, title), sub && h("p", {}, sub)), ...right, tile(me().nume)]);
}

function copyLine() {
  const l = ses.copy.line(), at = l.at ? local(l.at, zone()) : null, ora = at && hm(at.min), near = at && at.zi === today();
  const when = { ora: near ? ora : at && `${short(at.zi, today())}, ${ora}`, zi: at && short(at.zi, today()) };
  if (l.cod === "se_pregateste") return ["w", prepares(l)];
  if (l.cod === "fara_net") return ["w", at ? say(T.Z6, when) : T.P12];
  if (l.cod === "proaspat") return ["ok", l.acum ? T.Z2 : say(T.Z3, when)];
  if (l.cod === "ora") return ["w", say(T.Z17.split(" · ")[0], when)];
  if (l.cod === "se_aduce") return ["w", say(T.Z17, when)];
  return ["r", near ? say(T.Z4, { ora }) : say(T.Z5, { zi: when.zi, ora })];
}

function paint() {
  const [kind, text] = copyLine(), old = ses.copy.line().cod === "vechi";
  el.line.setAttribute("class", "line " + kind);
  el.line.replaceChildren(h("i"), text);
  const list = [];
  if (ses.note) list.push(closable(ses.note, () => { ses.note = ""; }));
  if (ses.band) list.push(warn("clock", "", ses.band));
  if (old && ses.p.z7 !== today()) list.push(closable(T.Z7, () => { ses.p.z7 = today(); db.patch(ses.p.id, { z7: ses.p.z7 }).catch(() => {}); }));
  el.band.replaceChildren(...list);
  const cur = ses.stack.at(-1)?.name;
  el.nav.replaceChildren(...NAV.map(([name, pic, word]) => h("button", { type: "button", class: cur === name || (cur === "fisa" && name === "pacienti") || (cur === "vizita" && name === "zi") ? "on" : "",
    "aria-current": cur === name ? "page" : null, onclick: () => go(name) }, h("i", {}, icon(pic, 22)), T[word])));
}
const closable = (text, act) => h("div", { class: "wa", role: "status" }, icon("clock", 23), h("div", {}, text),
  h("button", { type: "button", class: "b", "aria-label": T["Z14/5"], onclick: () => { act(); paint(); } }, icon("x", 18)));

function fresh(what) {
  const s = ses, may = s.copy.names().join();
  paint();
  if (s.turning) return;
  // права пришли или сменились: экран рисовал себя без них; поиску хватит обновления, в нём печатают
  if (may !== s.may && s.stack.at(-1).name !== "pacienti") return mount();
  if (may !== s.may) head(el.what);
  s.may = may;
  s.view?.update?.(what);
}

// ---------- экраны ----------

const SCREENS = { ...DAY_SCREENS, pacienti: { mount: patients }, mai: { mount: more } };

/** Экран: `export function mount(root, ctx)` → ничего или {update(предметы), close()}. В адрес и в историю браузера номер пациента не попадает. */
function go(name, arg = null, replace = false) {
  const s = ses, was = s.stack.length, tab = NAV.some(([n]) => n === name);
  if (tab) s.stack = name === "zi" ? [] : [{ name: "zi", arg: null }];
  else if (replace || s.stack.at(-1)?.name === name) s.stack.pop();
  s.stack.push({ name, arg });
  // записей в истории столько же, сколько экранов: лишние сделали бы «Назад» пустым нажатием
  const more = s.stack.length - (was || 1);
  if (more > 0) history.pushState(null, "");
  else if (more < 0) { s.skip = true; history.go(more); }
  mount();
}
function mount() {
  const { name, arg } = ses.stack.at(-1), s = ses;
  s.view?.close?.();
  s.view = null;
  el.main.replaceChildren();
  el.main.scrollTop = 0;
  head({ title: s.copy.clinic()?.nume || s.p.name, sub: cap(long(today(), today())) });
  paint();
  s.may = s.copy.names().join();
  s.view = SCREENS[name].mount(el.main, ctx(arg)) || null;
}
function goBack() {
  if (!ses?.ready) return;
  if (ses.skip) { ses.skip = false; return; }
  if (ses.turning) { history.pushState(null, ""); return pin.quit?.(); }
  if (ses.stack.length < 2) return;
  ses.stack.pop();
  mount();
}

SCREENS.vizita = DAY_SCREENS.zi.vizita;

// строка телефона лежит на диске открыто: в неё идут только слова из этого списка
const LOOKS = { vedere: ["lista", "medic", "grila"] };
/** Запомнить вид экрана или прочесть запомненный. */
function look(s, k, v) {
  if (v !== undefined && Object.hasOwn(LOOKS, k) && LOOKS[k].includes(v)) {
    s.p.tine = { ...s.p.tine, [k]: v };
    db.patch(s.p.id, { tine: s.p.tine }).catch(() => {});
  }
  return s.p.tine?.[k];
}

const ctx = (arg) => {
  const s = ses, live = () => { if (ses !== s) throw new cards.Closed(); };
  return { t: T, arg, card: async (...a) => { const got = await s.copy.card(...a); live(); return got; }, find: s.copy.find, patient: s.copy.patient,
    // запись с телефона появится следующей волной: поручения сюда ещё не принимаются
    send: async () => ({ ok: false, code: "unknown" }), vazut: () => {}, get me() { return me(); }, get clinic() { return s.copy.clinic(); }, today, word: words, head, go, back: () => history.back(),
    tine: (k, v) => look(s, k, v) };
};

function patients(box, c) {
  head({ title: T["Z1/2"], sub: ses.copy.clinic()?.nume || ses.p.name });
  const s = ses, prefix = () => s.copy.clinic()?.prefix || "", list = h("div", { class: "found", "aria-live": "polite" });
  const inp = h("input", { id: "cauta", type: "search", autocomplete: "off", autocorrect: "off", spellcheck: "false", enterkeyhint: "search", "aria-label": T.F1, placeholder: T.F1, value: s.query || "" });
  const clear = h("button", { type: "button", class: "b", "aria-label": T["Z14/5"], onclick: () => { inp.value = ""; show(); inp.focus(); } }, icon("x", 20));
  const row = (r, text) => h("article", { class: "pr" + (r.arh ? " arh" : "") }, tile(r.n),
    h("button", { type: "button", class: "m", onclick: () => go("fisa", r.id) }, h("b", {}, marks(r.n, text).map(([part, hit]) => (hit ? h("mark", {}, part) : part))),
      h("span", {}, [phone(r.t, prefix()), r.dn && say(T.an, { n: r.dn.slice(0, 4) }), r.nr && say(T.dosar, { n: r.nr }), r.arh && T.F8].filter(Boolean).map((x) => x.replaceAll(" ", "\u00a0")).join(" ·\u00a0"))),
    r.t && h("a", { class: "cl", href: "tel:" + r.t, "aria-label": T["V3"] }, icon("call", 21)));
  const at = () => { const l = s.copy.line(), t = l.at && local(l.at, zone()); return t ? (t.zi === today() ? hm(t.min) : `${short(t.zi, today())}, ${hm(t.min)}`) : ""; };
  function show() {
    const text = s.query = inp.value.trim(), n = s.copy.size();
    clear.hidden = !text;
    // указатель ещё едет: «не найдено» сейчас было бы неправдой
    if (!s.copy.whole()) return list.replaceChildren(h("p", { class: "cnt" }, prepares(s.copy.state)));
    if (!text) {
      const last = s.copy.recent();
      return list.replaceChildren(...[last.length > 0 && h("p", { class: "cnt" }, T.F2), ...last.slice(0, 20).map((r) => row(r, ""))].filter(Boolean));
    }
    const got = s.copy.find(text), fresh1 = btn(got.n ? T.F6 : say(T["F6/2"], { nume: text }), () => go("scrie", { nume: text }), got.n ? "w" : "", "button", "plus");
    const foot = at() && h("p", { class: "fine" }, say(T.F5, { n: many(n), ora: at() }));
    if (!got.n) return list.replaceChildren(...[h("div", { class: "card gol" }, icon("search", 28), h("b", {}, T.F4), h("p", {}, T["F4/2"])), fresh1, h("p", { class: "fine" }, T.F7), foot].filter(Boolean));
    list.replaceChildren(...[h("p", { class: "cnt" }, got.n === 1 ? T["F3/2"] : say(T.F3, { n: many(got.n) })), ...got.rows.map((r) => row(r, text)), fresh1, foot].filter(Boolean));
  }
  inp.addEventListener("input", show);
  box.append(h("div", { class: "fld" }, icon("search", 20), inp, clear), list);
  show();
  return { update: (what) => { if (what.some((x) => ["idx", "clinica"].includes(x.vid))) show(); } };
}

function more(box, c) {
  head({ title: T["Z1/4"], sub: ses.copy.clinic()?.nume || ses.p.name });
  const s = ses, item = (pic, text, act, sub = "", kind = "") => h("li", {}, h("button", { type: "button", class: kind, onclick: act }, icon(pic, 22), h("span", { class: "m" }, h("b", {}, text), sub && h("small", {}, sub)), icon("go", 18)));
  const keepRow = async (row) => { await db.put("phones", row); s.p = row; };
  // PIN спрашивается на весь экран, поэтому после него каркас строится заново
  const turn = async (what) => {
    s.turning = true;
    const got = await what(await db.get("phones", s.p.id) || s.p, s.held, keepRow).finally(() => { s.turning = false; });
    if (ses !== s) return;
    if (got?.code) return refused(s.p, got.code);
    s.note = got?.note || "";
    s.touched = pin.mark();
    frameUp();
    mount();
  };
  const fingers = h("li");
  box.append(...[h("ul", { class: "menu" },
    c.me.drept.includes("cereri") && DAY_SCREENS.cer.ready && item("inbox", T.M1, () => go("cer")),
    item("key", T["M1/4"], () => turn(pin.change)), fingers,
    item("lock", T["M1/6"], lock)),
  c.me.drept.includes("bani") && h("ul", { class: "menu" }, h("li", {}, h("a", { href: D.cont, target: "_blank", rel: "noopener" }, icon("building", 22), h("span", { class: "m" }, h("b", {}, T.M12), h("small", {}, T["M12/2"])), icon("go", 18)))),
  h("ul", { class: "menu" }, item("trash", T.M2, () => erase(s.p, box, () => mount()), "", "r")), h("p", { class: "fine" }, T.M5)].filter(Boolean));
  pin.canFinger(s.p).then((yes) => yes && fingers.replaceWith(h("li", {}, h("button", { type: "button", role: "switch", "aria-checked": String(pin.hasFinger(s.p)), onclick: () => turn(pin.switchFinger) },
    icon("finger", 22), h("span", { class: "m" }, h("b", {}, T["M1/5"])), h("i", { class: "tgl" })))));
}

/** Стереть клинику с телефона. Сервер не ответил — данные уходят всё равно: ради них и нажато. */
async function erase(p, box, stay) {
  const s = ses, lostN = (await db.copy(p.id).all("porunci")).length;
  const go1 = btn(T.M2, async () => {
    go1.disabled = true;
    await api("phone/off", { phone: p.id });
    if (ses !== s) return;
    if (s) shut();
    half.delete(p.id);
    await db.forget(p.id);
    location.replace(D.home);
  }, "red");
  box.replaceChildren(h("div", { class: "card ask2" }, h("p", {}, T.M3), lostN > 0 && h("p", { class: "err" }, say(T.M4, { n: many(lostN) })), go1, btn(T["Z14/3"], stay, "w")));
}

// ---------- начало ----------

async function begin() {
  navigator.serviceWorker?.register(D.sw).catch(() => {});
  document.addEventListener("visibilitychange", visible);
  window.addEventListener("popstate", goBack);
  for (const on of ["online", "offline"]) window.addEventListener(on, () => { if (ses?.ready) { Object.assign(ses.copy.state, { net: navigator.onLine !== false, heard: false }); paint(); tick(); } });
  for (const kind of ["pointerdown", "keydown"]) window.addEventListener(kind, () => { if (ses) ses.touched = pin.mark(); }, { capture: true, passive: true });
  if (ui.isIos() && D.ios !== "1") return leaga.start({ done: () => {} });
  const list = await linked().catch(() => []);
  if (!list.length || location.pathname === D.link) return connect(list);
  if (list.length > 1) return choose(list);
  await enter(list[0]);
}
await begin();
