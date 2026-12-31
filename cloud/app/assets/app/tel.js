// Приложение сотрудника: вход и замок, шапка с часом копии, нижняя панель, реестр экранов, «Pacienți» и «Mai mult».
const D = document.body.dataset, T = JSON.parse(D.t);
let ses = null;
// `oferta` — готовность браузера поставить значок: приходит до PIN и только раз, поэтому слушаем раньше, чем грузим остальное
let oferta = null, tacut = false, pus = false, pastrate;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); oferta = e; ecran(); });
window.addEventListener("appinstalled", () => { oferta = null; pus = true; if (ses) raspuns(ses, "da"); ecran(); keep(); });
const [db, ui, cards, pin, leaga] = await Promise.all([D.store, D.ui, D.cards, D.pin, D.leaga].map((x) => import(x)));
const { h, icon, btn, link, big, end, warn, screen, tile, api, say, local, hm, long, short, cap, many, addDays, back } = ui;
const DAY_SCREENS = Object.fromEntries(await Promise.all(["zi", "fisa", "scrie", "cer"].map(async (k) => [k, await import(D[k])])));
const [{ coada, netrimise }, notif] = await Promise.all([D.porunci, D.notif].map((x) => import(x)));

const POLL = 20000, IDLE = 5 * 60000, AWAY = 60000, WATCH = 5000, LOAD = 30000, TACE = 4000;
// код сервера → [заголовок, текст]; «стереть» — только своя клиника; `sters` — стирает сам человек
const WIPE = { phone_off: ["M6", "M6/2"], opt_off: ["M7", "M7/2"], half_gone: ["P11"], sters: ["M2/2"] };
const SHUT = { phone_lipsa: ["Z16"], opt_neplatit: ["M8", "M8/2"], license_off: ["M8", "M8/2"], prea_multi: ["M9", "M9/2"], ios_off: ["L15"] };
const RELINK = ["phone_off", "phone_lipsa", "half_gone"];
const BAND = { key_changed: "M10/2", se_verifica: "Z12", depozit_off: "Z12", slow_down: "Z15", prea_multe_fise: "Z19" };
const STATE = { neprimit: "Z18", lipsa: "Z9", se_pregateste: "Z8", noua: "Z10", prea_multe_fise: "Z19", drept: "S17" };

const root = () => document.getElementById("app");
const zone = () => ses?.copy.clinic()?.fus;
const today = (at = Date.now()) => local(at, zone()).zi;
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

/** Спросить PIN клиники; просроченные половины прочих уходят из памяти. */
function cere(p, side) {
  for (const [id, h1] of half) if (id !== p.id && pin.stale(h1)) half.delete(id);
  return pin.enter(p, half.get(p.id), side, async (x) => await db.get("phones", x.id).catch(() => null) || x);
}

/** `din` — клиника, из которой шли сюда, когда её закрыл замок: «Назад» ведёт к её PIN, а не к списку. */
async function enter(p, din = null) {
  cover(false);
  const list = await linked().catch(failed);
  if (!list) return refused(p, "");
  const side = list.length > 1 ? back(() => { pin.leave(); if (din) enter(din); else choose(list); }, T["Z14/4"]) : null;
  p = list.find((x) => x.id === p.id);
  if (!p) return location.replace(D.home);      // клинику стёрли в соседнем окне
  const got = await cere(p, side);
  if (got.code) return refused(p, got.code);
  await open(got.p, got.box, got.held);
}

const clock = () => h("main", { class: "pg" }, big("w", "clock"));
const failed = (e) => { console.error(e.name); };

/** Клиники, у которых PIN заведён до конца; недостёртых среди них нет. */
const ready = (rows) => rows.filter((p) => p.wd && !db.due().has(p.id)).sort((a, b) => (b.last || 0) - (a.last || 0));
const linked = async () => ready(await db.all("phones"));

const choose = (list) => screen({ title: T.M11 }, h("main", { class: "pg" }, h("ul", { class: "menu" }, list.map((p) => h("li", {},
  h("button", { type: "button", onclick: () => enter(p) }, tile(p.name), h("span", { class: "m" }, h("b", {}, p.name)), icon("go", 20)))))));

function connect(list) {
  leaga.start({ known: list.length > 0, done: async (p) => {
    try {
      if (!await agreed(p, list)) return;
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

/** Сколько поручений не ушло; база не ответила — считать нечего. */
const unsent = (id) => db.soon(netrimise(db.copy(id))).catch(() => 0);

/** Та же клиника подключается заново — прежняя база уйдёт вместе с неотправленным: сперва спросить. */
async function agreed(p, list) {
  const old = list.filter((x) => x.clinic === p.clinic && x.id !== p.id), n = (await Promise.all(old.map((x) => unsent(x.id)))).reduce((a, b) => a + b, 0);
  if (!n) return true;
  const yes = await new Promise((ok) => screen({ title: p.name }, h("main", { class: "pg" }, big("w", "warn"), h("h2", { role: "alert" }, say(T.M4, { n: many(n) })),
    end(btn(T["L3/2"], () => ok(true)), btn(T["Z14/3"], () => ok(false), "w")))));
  if (yes) return true;
  await api("phone/off", { phone: p.id });
  location.replace(D.home);
  return false;
}

/** Стереть клинику → стёрта ли. */
const wiped = (id, code) => db.forget(id, code).then(() => true, (e) => { failed(e); return false; });

/** Отказ сервера: у части кодов клиника стирается с телефона, у прочих данные остаются, а экран закрыт. */
async function refused(p, code) {
  if (ses) shut();
  if (WIPE[code]) half.delete(p.id);
  screen({ title: p.name }, clock());
  const [gone, list] = await Promise.all([!WIPE[code] || wiped(p.id, code), linked().catch(() => [])]);
  if (gone && code === "sters") return location.replace(D.home);
  stopped(p, code, gone, list.some((x) => x.id !== p.id));
}

/** Экран отказа. `gone` — нет: стереть не удалось, и «данные стёрты» он не говорит. */
function stopped(p, code, gone, others) {
  const [title, sure] = WIPE[code] || SHUT[code] || ["Z13"], text = gone ? sure : title !== "M2/2" && "M2/2", kind = gone ? "" : "w";
  const again = RELINK.includes(code) ? link(T.L1, D.link, kind) : WIPE[code] ? btn(others ? T.M11 : T.L1, () => location.replace(others ? D.home : D.link), kind) : btn(T.Z14, () => location.reload());
  // сервер телефона не знает, а данные на нём остались: убрать их можно только отсюда
  const lost = code === "phone_lipsa", box = h("div");
  if (lost) box.append(btn(T.M2, () => erase(p, box, () => refused(p, code)), "w"));
  screen({ title: p.name }, h("main", { class: "pg" }, big(WIPE[code] ? "r" : "w", WIPE[code] ? "x" : "lock"),
    h("h2", { role: "alert" }, T[title]), text && h("p", {}, T[text]), end(!gone && btn(T.M2, () => refused(p, code), "red"), again, RELINK.includes(code) && others && btn(T.M11, () => location.replace(D.home), "w"), lost && box, p.tel && link(T["Z14/2"], "tel:" + p.tel, "w", "call"))));
}

// ---------- работа ----------

async function open(p, box, held, note = "", deep = 0) {
  const s = { p: { ...p, last: Date.now() }, held, stack: [], view: null, timers: [], touched: pin.mark(), note, band: "", until: 0, ready: false, turning: false, skip: false, deep, peste: null, alte: [], incolo: null, sub: null, scris: "", ciorne: [], cautat: {}, ratat: [] };
  s.copy = cards.copy({ p: s.p, box, db: db.copy(p.id), ask: (path, body) => answer(s, api(path, body)), today, changed: (what) => ses === s && s.ready && fresh(what) });
  s.coada = coada({ p: s.p, box, db: db.copy(p.id), ask: (path, body) => answer(s, api(path, body), false), changed: () => ses === s && s.ready && moved() });
  ses = s;
  half.set(p.id, held);
  try {
    await db.patch(p.id, { last: s.p.last });
    await db.soon(s.copy.load().then(() => s.coada.load()), LOAD);
    s.alte = (await linked().catch(() => [])).filter((x) => x.id !== p.id);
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
  else verifica();
  numara(s);
  // адрес подписки у браузера меняется сам: сервер узнаёт новый, выключенное не включается
  notif.stare(s.p).catch(() => {});
}

/** Не дать браузеру вытеснить копию. Просим из значка и когда его поставили: вкладке Samsung отказывает; отказ ничего не меняет. */
async function keep() {
  try { if (!await navigator.storage.persisted()) await navigator.storage.persist(); } catch { /* не умеет — живём без этого */ }
  await verifica();
}
/** Сбережёт ли браузер данные — его словами: да, нет или null, когда он не говорит. */
async function verifica() {
  const got = await db.soon((async () => navigator.storage.persisted())()).catch(() => null);
  pastrate = typeof got === "boolean" ? got : null;
  ecran();
}

// ---------- значок на экране телефона ----------

/** Сменилось что-то о значке или о сбережении: полоса и «Mai mult». */
function ecran() {
  if (!ses?.ready) return;
  paint();
  if (!ses.turning && ses.stack.at(-1)?.name === "mai") ses.view?.update?.();
}
/** Поставить значок; браузер окна не дал — сказать, где это в его меню. Отказ запоминает телефон, а не клиника. */
async function instaleaza() {
  const s = ses, e = oferta;
  oferta = null;
  if (!e) { s.sfat = true; return ecran(); }
  const got = await (async () => { await e.prompt(); return (await e.userChoice).outcome; })().catch(() => "");
  if (got === "accepted") pus = true;
  if (got) raspuns(s, pus ? "da" : "nu");
  else s.sfat = true;
  if (ses === s) ecran();
}
/** Поставили или отказались: и после того и после другого сами больше не предлагаем. */
function raspuns(s, ecran) {
  s.p.ecran = ecran;
  db.patch(s.p.id, { ecran }).catch(() => {});
}
/** Предлагаем во вкладке, где данные не сбережены, и пока не ответили. */
const propune = (s) => !ui.isIos() && !ui.standalone() && !pus && (pastrate === false || pastrate === null) && (oferta || tacut || s.sfat) && ![s.p, ...s.alte].some((x) => x.ecran);
const banda = (s) => h("div", { class: "wa pune", role: "status" }, icon("plus", 23), h("div", {}, h("b", {}, T.M24), T[s.sfat && !oferta ? "M24/3" : "M24/2"], (oferta || !s.sfat) && btn(T.M23, instaleaza)),
  h("button", { type: "button", class: "b", "aria-label": T["Z14/5"], onclick: () => { raspuns(s, "nu"); paint(); } }, icon("x", 18)));

/** Строки «Mai mult»: сбережены ли данные и что сделать, если нет. */
function pastrare(s) {
  if (ui.isIos() || pastrate === undefined) return [];
  const icoana = ui.standalone(), text = pastrate ? T["M21/2"] : pastrate === null ? !icoana && T["M22/5"] : T[!icoana ? "M22/2" : s.refuz ? "M22/4" : "M22/3"];
  const stare = [icon(pastrate ? "check" : "warn", 22), h("span", { class: "m" }, h("b", {}, T[pastrate ? "M21" : pastrate === null ? "M22/6" : "M22"]), text && h("small", {}, text))];
  // из значка второй раз просит сам человек
  const din = icoana && pastrate === false ? h("button", { type: "button", onclick: async () => { await keep(); s.refuz = !pastrate; if (ses === s) ecran(); } }, stare) : h("div", { class: "st" }, stare);
  const sfat = pus ? T["M24/4"] : s.sfat && !oferta && T["M24/3"];
  return [h("li", {}, din), !icoana && h("li", {}, sfat ? h("div", { class: "st" }, icon("plus", 22), h("span", { class: "m", role: "status" }, h("small", {}, sfat)))
    : h("button", { type: "button", onclick: instaleaza }, icon("plus", 22), h("span", { class: "m" }, h("b", {}, T.M23))))].filter(Boolean);
}

/** Новые заявки: в памяти только их номера, число на значке считается заново при каждой смене. */
async function numara(s) {
  const got = s.copy.names().includes("cereri") ? await s.copy.card("cereri").catch(() => null) : null;
  if (ses !== s) return;
  s.noi = DAY_SCREENS.cer.noi(got?.body);
  s.cerInchisa = DAY_SCREENS.cer.inchise(got?.body);
  paint();
  if (s.stack.at(-1)?.name === "mai") s.view?.update?.();
}
/** Отмеченная с этого телефона новой уже не считается. */
const cereri = (s) => (s.noi || []).filter((id) => !s.coada.lista().some((x) => x.o.ob.cer?.id === id && (x.astept || x.s.k === "intrat"))).length;

/** Понимает ли программа клиники поручения. Пока она не сказала ни разу — считаем, что да: без связи иначе не записать. */
const poate = (s) => s.p.porunci === undefined || s.p.porunci >= 1;
/** Последнее её слово лежит в строке телефона и переживает перезапуск. */
async function told(s, n) {
  if (s.p.porunci === n) return;
  const was = poate(s);
  s.p.porunci = n;
  await db.patch(s.p.id, { porunci: n }).catch(() => {});
  if (ses === s && s.ready && was !== poate(s)) fresh([]);
}

/** Каждый ответ сервера продлевает жизнь половине в памяти. */
async function answer(s, wait, all = true) {
  const r = await wait;
  if (!r.net) s.held.at = pin.mark();
  if (r.ok && r.data?.v && typeof r.data.v === "object") await told(s, Number(r.data.v.porunci) || 0);
  if (all && r.code === "slow_down") s.until = Date.now() + 1000 * (r.peste || 60);
  return r;
}

async function tick() {
  const s = ses;
  if (!s?.ready || document.hidden || s.running || Date.now() < s.until) return;
  s.running = true;
  try {
    const got = await s.copy.sync();
    if (ses !== s) return;
    const sent = got.ok ? await s.coada.bate() : got, r = sent.ok || sent.net ? got : sent;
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

/** Отправить сразу, не дожидаясь шага: нажатие уже лежит на диске. */
async function sendNow(s) {
  if (Date.now() < s.until) return;
  const r = await s.coada.bate().catch(() => ({ ok: true }));
  if (ses !== s || r.ok || r.net) return;
  if (WIPE[r.code] || SHUT[r.code]) return refused(s.p, r.code);
  s.band = T[BAND[r.code] || "Z13"];
  paint();
}
/** У поручения сменилось состояние: число на «Mai mult» и открытый экран. */
function moved() {
  paint();
  if (!ses.turning) ses.view?.update?.([{ vid: "porunci", pr: "", name: "" }]);
}

// ---------- замок ----------

function shut() {
  const s = ses;
  ses = null;
  pin.leave();
  s.timers.forEach(clearInterval);
  s.view?.close?.();
  // клавиатура PIN слушает и после замка, а с ней жива и сессия: снятый экран с пациентами в ней не остаётся
  s.view = s.sub = s.arg = s.peste = s.cautat = null;
  s.stack = [];
  s.ciorne = [];
  s.copy.close();
  s.coada.close();
  el = {};
  root().replaceChildren();
}

/** Закрыть экран: ключи, карточки и указатель уходят из памяти, половина остаётся. */
function lock() {
  const { p, deep, incolo } = ses;
  shut();
  if (deep > 0) history.go(-deep);
  enter(incolo || p, incolo && p);
}

// ---------- переход в другую клинику ----------

/** На каких экранах набирают и что сказать о неотправленном. */
const SCRIU = { scrie: "M20", cerere: "M20", muta: "M20/2", vizita: "M20/3" };
const incepe = (e) => {
  const name = ses?.stack.at(-1)?.name, note = name === "vizita";
  // поиск пациента поверх формы — ещё не запись: выбранный закрывает его раньше, чем нажатие дойдёт сюда
  if (ses?.peste) return;
  // отметка заявки — не запись: форма после неё закрывается сама
  const b = e.type === "click" && e.target.closest?.("button");
  if (SCRIU[name] && (note ? e.type === "input" : e.type !== "click" || (b && !b.closest(".mk, .ask2")))) ses.scris = T[SCRIU[name]];
};

/** Начатые записи ждут только в памяти и уходят с сессией. Отправленное и то, чью заявку или поручение уже закрыли, не в счёт: открыть его негде. */
const ciorne = (s) => s.ciorne.filter(({ dus, arg }) => {
  const sent = s.coada.lista(), cer = arg?.cer?.id;
  if (dus || (arg?.din && !sent.some((x) => x.o.id === arg.din && x.deschis))) return false;
  return !cer || !(s.cerInchisa?.(cer) || sent.some((x) => x.o.ob.cer?.id === cer && (x.astept || x.s.k === "intrat") && DAY_SCREENS.cer.inchide(x.o)));
});
function pune(s) {
  const c = s.scris && s.view?.ciorna?.();
  if (c) s.ciorne.push(Object.assign(c, { arg: s.arg }));
}
/** Введённое для этого экрана. Вкладка «Programare» берёт последнее; у заявки и у невошедшего поручения — только своё; из фиши и с часа дня форма новая. */
function ia(s, arg) {
  const own = (x) => x.arg?.cer?.id || x.arg?.din || "", key = own({ arg });
  const c = ciorne(s).filter((x) => (arg ? x.arg === arg || (key && own(x) === key) : !own(x))).at(-1);
  if (!c) return null;
  s.ciorne = s.ciorne.filter((x) => x !== c);
  s.scris = T.M20;
  return c;
}

/** Список клиник поверх экрана. */
async function clinici() {
  const s = ses, off = s.peste;
  if (s.incolo || el.foaie) return;
  // слой экрана под листом закрывается сам, как от «Назад»
  if (off) { s.peste = null; off(); }
  const list = await linked().catch(() => null);
  if (ses !== s || el.foaie) return;
  if (list) s.alte = list.filter((x) => x.id !== s.p.id);
  numele();
  if (!s.alte.length) return settle(s);
  const inner = h("div", { class: "fo" }), box = h("dialog", { class: "foaie", "aria-labelledby": "foaie-c" }, inner), twice = new Set([s.p, ...s.alte].map((x) => x.name)).size <= s.alte.length;
  const gata = () => { if (el.foaie !== box) return; el.foaie = null; jos(); box.close(); box.remove(); };
  const titlu = (text) => h("div", { class: "fo-h" }, h("h2", { id: "foaie-c" }, text), h("button", { type: "button", class: "sq x", "aria-label": T["Z14/5"], onclick: gata }, icon("x", 24)));
  const rand = (x, act) => {
    const own = x === s.p, small = h("small", { role: "status" }), first = [own && T["M19/2"], twice && x.tel].filter(Boolean).join(" · ");
    small.textContent = first;
    unsent(x.id).then((n) => { if (n) small.textContent = [first, n === 1 ? T[own ? "M19/5" : "M19/3"] : say(T[own ? "M19/6" : "M19/4"], { n: many(n) })].filter(Boolean).join(" · "); });
    return h("li", {}, h("button", { type: "button", "aria-current": own ? "true" : null, onclick: act }, tile(x.name), h("span", { class: "m" }, h("b", {}, x.name), small), icon(own ? "check" : "go", 20)));
  };
  // заметку сохранили или закрыли — экран визита прежний, а терять нечего; начатая запись могла остаться на другой вкладке
  const nescris = () => (s.stack.at(-1)?.name !== "vizita" || el.main.querySelector("textarea") ? s.scris : "") || (ciorne(s).length ? T.M20 : "");
  const pleaca = (x) => { gata(); treci(s, x); };
  const intreaba = (x) => inner.replaceChildren(titlu(nescris()), h("p", {}, say(T["M20/4"], { nume: x.name })), h("div", { class: "ask2" }, btn(T["M20/5"], gata), btn(T["M20/6"], () => pleaca(x), "r")));
  inner.replaceChildren(titlu(T.M19), h("ul", { class: "menu" }, rand(s.p, gata), s.alte.map((x) => rand(x, () => (nescris() ? intreaba(x) : pleaca(x))))));
  box.addEventListener("close", gata);
  box.addEventListener("click", (e) => { if (e.target === box) gata(); });
  el.foaie = box;
  root().append(box);
  const jos = peste(s, gata);
  box.showModal();
}

/** PIN другой клиники поверх открытой: до верного PIN прежняя цела, «Назад» возвращает в неё без PIN. */
async function treci(s, p) {
  if (ses !== s || s.turning) return;
  const side = back(() => inapoi(), T["Z14/4"]), was = half.get(p.id);
  // без сети и без половины в памяти PIN сверить не с чем
  if (navigator.onLine === false && (!Object.keys(was?.keys || {}).length || pin.stale(was))) { s.note = T.P12; return paint(); }
  // снятые со страницы узлы забывают прокрутку
  s.sub = { node: [...root().children], scrolls: [el.main, ...el.main.querySelectorAll("div")].map((e) => [e, e.scrollLeft, e.scrollTop]).filter(([, x, y]) => x || y) };
  Object.assign(s, { turning: true, incolo: p });
  const inapoi = () => {
    if (ses !== s || s.incolo !== p) return;
    // срок вышел, а шаг часов ещё не прошёл: открытый день вместо PIN показать нельзя
    if (expired()) { s.incolo = null; return lock(); }
    pin.leave();
    jos();
    Object.assign(s, { turning: false, incolo: null });
    const { node, scrolls } = s.sub;
    s.sub = null;
    root().replaceChildren(...node);
    for (const [e, x, y] of scrolls) Object.assign(e, { scrollLeft: x, scrollTop: y });
    fresh([...s.ratat.splice(0), ...["porunci", "bani"].map((vid) => ({ vid, pr: "", name: "" }))]);
  };
  const jos = peste(s, inapoi);
  const got = await cere(p, side), deep = s.deep;
  // замок закрыл прежнюю клинику между ответом и этой строкой: PIN спрашивает уже он
  if (ses !== s || s.incolo !== p) return;
  if (got.code) return refused(p, got.code);
  shut();
  await open(got.p, got.box, got.held, "", deep);
}

const cover = (on) => document.body.setAttribute("class", on ? "ascuns" : "");
let left = null, away = 0;
const expired = () => pin.stale(ses.held) || pin.since(ses.touched) >= IDLE || (left && pin.since(left) >= AWAY);
/** Сроки проверяются до показа: проверка при касании опоздала бы. */
function watch() {
  if (ses && expired()) lock();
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
  el = { cl: h("div", { class: "cnm", hidden: true }), hd: h("header", { class: "hd" }), line: h("p", { class: "line", role: "status" }), band: h("div", { class: "bands" }), main: h("main", { class: "sc" }),
    nav: h("nav", { class: "tabs" }) };
  for (const on of ["input", "change", "click"]) el.main.addEventListener(on, incepe);
  root().replaceChildren(el.cl, el.hd, el.line, el.band, el.main, el.nav);
  numele();
}

/** Имя клиники над шапкой: только когда клиник больше одной. */
function numele() {
  el.cl.hidden = !ses.alte.length;
  el.cl.replaceChildren(...(ses.alte.length ? [h("button", { type: "button", "aria-haspopup": "dialog", "aria-label": `${T.M19}: ${ses.p.name}`, onclick: clinici }, h("span", {}, ses.p.name), icon("go", 16))] : []));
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
  const { name: top, arg } = ses.stack.at(-1) || {};
  // о поручении на своём экране ожидания уже сказано
  const lost = ses.coada.lista().filter((x) => x.deschis && x.s.k === "tarziu" && !(top === "asteapta" && x.o.id === arg.id));
  if (lost.length && top !== "trimise") list.push(h("div", { class: "wa", role: "status" }, icon("warn", 23), h("div", {}, h("b", {}, T[lost.some((x) => x.s.luat) ? "S22" : "S18"]),
    btn(T["M1/2"], () => go("trimise"), "w"))));
  if (top === "zi" && !list.length && propune(ses)) list.push(banda(ses));
  el.band.replaceChildren(...list);
  const cur = { fisa: "pacienti", vizita: "zi", muta: "zi", asteapta: "zi", trimise: "mai", cer: "mai", cerere: "mai", notif: "mai" }[top] || top, open1 = ses.coada.deschise() + cereri(ses);
  el.nav.replaceChildren(...NAV.map(([name, pic, word]) => h("button", { type: "button", class: cur === name ? "on" : "",
    "aria-current": top === name ? "page" : null, onclick: () => go(name) }, h("i", {}, icon(pic, 22), name === "mai" && open1 > 0 && h("em", { class: "nr" }, String(open1))), T[word])));
}
const closable = (text, act) => h("div", { class: "wa", role: "status" }, icon("clock", 23), h("div", {}, text),
  h("button", { type: "button", class: "b", "aria-label": T["Z14/5"], onclick: () => { act(); paint(); } }, icon("x", 18)));

const rights = (s) => s.copy.names().join() + poate(s);
function fresh(what) {
  const s = ses, may = rights(s);
  if (may !== s.may || what.some((x) => x.vid === "cereri")) numara(s);
  paint();
  if (s.turning) { s.ratat.push(...what); return; }
  // права пришли или сменились, программа обновилась: экран рисовал себя без них; поиску хватит обновления, в нём печатают
  if (may !== s.may) {
    s.may = may;
    head(el.what);
    if (s.view?.drept) s.view.drept();
    else if (s.stack.at(-1).name !== "pacienti") return mount();
  }
  s.view?.update?.(what);
}

// ---------- экраны ----------

const SCREENS = { ...DAY_SCREENS, pacienti: { mount: (box, c) => { head({ title: T["Z1/2"], sub: ses.copy.clinic()?.nume || ses.p.name }); return DAY_SCREENS.fisa.pacienti(box, c); } }, mai: { mount: more } };

/** Экран: `export function mount(root, ctx)` → ничего или {update(предметы), close()}. В адрес и в историю браузера номер пациента не попадает. */
function go(name, arg = null, replace = false) {
  const s = ses, tab = NAV.some(([n]) => n === name);
  el.foaie?.close();
  if (tab) s.stack = name === "zi" ? [] : [{ name: "zi", arg: null }];
  else if (replace || s.stack.at(-1)?.name === name) s.stack.pop();
  s.stack.push({ name, arg });
  // поручение дописалось, когда уже спрашивают чужой PIN: слой «Назад» остаётся за ним
  if (s.incolo) { mount(); return settle(s); }
  s.peste = null;
  mount();
  settle(s);
}
/** Записей в истории столько же, сколько экранов: лишние сделали бы «Назад» пустым нажатием. */
function settle(s) {
  // браузер возвращается не сразу, и запись, добавленная до его прихода, пропала бы
  if (s.skip) return;
  const want = s.stack.length - 1 + (s.peste ? 1 : 0);
  for (; s.deep < want; s.deep += 1) history.pushState(null, "");
  if (s.deep === want) return;
  s.skip = true;
  history.go(want - s.deep);
  s.deep = want;
}
/** Слой поверх экрана: «Назад» зовёт `off` и закрывает только его. Ответ — снять слой самому. */
function peste(s, off) {
  s.peste = off;
  settle(s);
  return () => { if (ses === s && s.peste === off) { s.peste = null; settle(s); } };
}
function mount() {
  const { name, arg } = ses.stack.at(-1), s = ses;
  pune(s);
  s.view?.close?.();
  s.view = null;
  s.scris = "";
  s.ratat = [];
  el.main.replaceChildren();
  el.main.scrollTop = 0;
  head({ title: s.copy.clinic()?.nume || s.p.name, sub: cap(long(today(), today())) });
  paint();
  s.may = rights(s);
  s.arg = arg;
  s.view = SCREENS[name].mount(el.main, ctx(arg)) || null;
}
function goBack() {
  if (ses && !ses.ready) ses.deep = Math.max(0, ses.deep - 1);
  if (!ses?.ready) return;
  const s = ses, off = s.peste;
  if (s.skip) { s.skip = false; return settle(s); }
  s.deep = Math.max(0, s.deep - 1);
  s.peste = null;
  if (off) return off();
  if (s.turning) { settle(s); return pin.quit?.(); }
  if (s.stack.length < 2) return;
  s.stack.pop();
  mount();
}

SCREENS.vizita = DAY_SCREENS.zi.vizita;
for (const k of ["muta", "asteapta", "trimise"]) SCREENS[k] = DAY_SCREENS.scrie[k];
SCREENS.notif = { mount: (box, c) => notif.mount(box, c, ses.p) };
// запись из заявки — то же окно; её вернёт «Назад» к списку
SCREENS.cerere = DAY_SCREENS.scrie;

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
    // `whole` — сколько фиш в собранном указателе; null, пока он не собран
    recent: s.copy.recent, whole: () => (s.copy.whole() ? s.copy.size() : null), line: s.copy.line,
    /** Поручение ложится на диск и уходит само; одно и то же `d` дважды — одно поручение. */
    send: async (d) => {
      try { await s.coada.pune(d); } catch { return { ok: false, code: "unknown" }; }
      if (ses !== s) return { ok: false, code: "" };
      s.ultim = d.id;
      sendNow(s);
      return { ok: true, id: d.id };
    },
    again: async (id, cu) => { const o = await s.coada.dinNou(id, cu).catch(() => null); if (ses !== s) return false; if (o) { s.ultim = o.id; sendNow(s); } return !!o; },
    drop: async (id) => { await s.coada.retrage(id).catch(() => {}); if (ses === s) sendNow(s); },
    close: async (id) => { await s.coada.inchide(id).catch(() => {}); if (ses === s) sendNow(s); },
    bani: async (...a) => { const got = await s.copy.bani(...a); live(); return got; }, loc: s.p.id, sent: s.coada, get last() { return s.ultim; }, set last(v) { s.ultim = v; }, poate: () => poate(s), fapte: (...a) => DAY_SCREENS.scrie.fapte(...a), vorba: (x) => DAY_SCREENS.scrie.vorba(T, x), cerere(...a) { return DAY_SCREENS.cer.cerere(this, ...a); },
    ciorna: () => ia(s, arg), get cautat() { return s.cautat; },
    vazut: (x) => { s.coada.vazut(x).catch(() => {}); }, get me() { return me(); }, get clinic() { return s.copy.clinic(); }, today, word: words, head,
    /** Без сети: дальше этих дней телефон ничего не держит. */
    departe: (zi) => !s.copy.state.net && zi > addDays(today(), cards.DAYS_ON), go, back: () => history.back(), peste: (off) => peste(s, off),
    tine: (k, v) => look(s, k, v) };
};

function more(box, c) {
  head({ title: T["Z1/4"], sub: ses.copy.clinic()?.nume || ses.p.name });
  const s = ses, item = (pic, text, act, sub = "", kind = "") => h("li", {}, h("button", { type: "button", class: kind, onclick: act }, icon(pic, 22), h("span", { class: "m" }, h("b", {}, text), sub && h("small", {}, sub)), icon("go", 18)));
  const keepRow = async (row) => { await db.put("phones", row); s.p = row; };
  // PIN спрашивается на весь экран, поэтому после него каркас строится заново
  const turn = async (what) => {
    s.turning = true;
    const row = await db.get("phones", s.p.id).catch(failed) || s.p;
    const got = await what(row, s.held, keepRow).catch((e) => { failed(e); return { note: T.Z13 }; }).finally(() => { s.turning = false; });
    if (ses !== s) return;
    if (got?.code) return refused(s.p, got.code);
    s.note = got?.note || "";
    s.touched = pin.mark();
    frameUp();
    mount();
  };
  // подключение — отдельная страница: эта клиника на его время закрыта, вернуться в неё можно только с PIN
  const another = () => {
    if (navigator.onLine !== false) return location.assign(D.link);
    s.note = T.P12;
    paint();
  };
  const fingers = h("li"), sent = item("list", T["M1/2"], () => go("trimise")), cer = c.me.drept.includes("cereri") && item("inbox", T.M1, () => go("cer"));
  const badge = (el, n) => { el.querySelector(".nr")?.remove(); if (n) el.querySelector(".m").append(h("em", { class: "nr" }, String(n))); };
  const loc = h("ul", { class: "menu" });
  const count = () => { badge(sent, s.coada.deschise()); if (cer) badge(cer, cereri(s)); loc.replaceChildren(...pastrare(s)); loc.hidden = !loc.firstChild; };
  count();
  box.append(...[h("ul", { class: "menu" },
    cer, notif.are() && item("bell", T["M1/3"], () => go("notif")), s.alte.length > 0 && item("move", T.M19, clinici), item("plus", T.M13, another), sent,
    item("key", T["M1/4"], () => turn(pin.change)), fingers,
    item("lock", T["M1/6"], lock)),
  c.me.drept.includes("bani") && h("ul", { class: "menu" }, h("li", {}, h("a", { href: D.cont, target: "_blank", rel: "noopener" }, icon("building", 22), h("span", { class: "m" }, h("b", {}, T.M12), h("small", {}, T["M12/2"])), icon("go", 18)))),
  loc, h("ul", { class: "menu" }, item("trash", T.M2, () => erase(s.p, box, () => mount()), "", "r")), h("p", { class: "fine" }, T.M5)].filter(Boolean));
  pin.canFinger(s.p).then((yes) => yes && fingers.replaceWith(h("li", {}, h("button", { type: "button", role: "switch", "aria-checked": String(pin.hasFinger(s.p)), onclick: () => turn(pin.switchFinger) },
    icon("finger", 22), h("span", { class: "m" }, h("b", {}, T["M1/5"])), h("i", { class: "tgl" })))));
  verifica();
  return { update: count };
}

/** Стереть клинику с телефона. Сервер не ответил — данные уходят всё равно: ради них и нажато. */
async function erase(p, box, stay) {
  const s = ses, lostN = await unsent(p.id);
  const go1 = btn(T.M2, async () => {
    go1.disabled = true;
    const off = await api("phone/off", { phone: p.id });
    if (off.ok && !off.data?.keep) await notif.scoate().catch(() => {});
    if (ses === s) await refused(p, "sters");
  }, "red");
  box.replaceChildren(h("div", { class: "card ask2" }, h("p", {}, T.M3), lostN > 0 && h("p", { class: "err" }, say(T.M4, { n: many(lostN) })), go1, btn(T["Z14/3"], stay, "w")));
}

// ---------- начало ----------

async function begin() {
  navigator.serviceWorker?.register(D.sw).catch(() => {});
  document.addEventListener("visibilitychange", visible);
  window.addEventListener("popstate", goBack);
  setTimeout(() => { tacut = true; ecran(); }, TACE);
  for (const on of ["online", "offline"]) window.addEventListener(on, () => { if (ses?.ready) { Object.assign(ses.copy.state, { net: navigator.onLine !== false, heard: false }); paint(); tick(); } });
  // касания на чужом PIN открытую клинику не продлевают
  for (const kind of ["pointerdown", "keydown"]) window.addEventListener(kind, () => { if (ses && !ses.incolo) ses.touched = pin.mark(); }, { capture: true, passive: true });
  if (ui.isIos() && D.ios !== "1") return leaga.start({ done: () => {} });
  // под заготовкой страницы стоят слова «браузер не подходит»: медленная база довела бы до них
  const wait = clock();
  wait.setAttribute("class", "pg late");
  root().replaceChildren(wait);
  // сорванное стирание доделывается раньше любого экрана: сервер для него не нужен
  await Promise.all([...db.due()].map(([id, why]) => wiped(id, why)));
  const rows = await db.all("phones").catch(failed), list = ready(rows || []), left = db.due();
  const stuck = (rows || [...left.keys()].map((id) => ({ id, name: T.Z20 }))).find((x) => left.has(x.id));
  if (stuck && !list.length && location.pathname !== D.link) return stopped(stuck, left.get(stuck.id) || "sters", false, false);
  if (!list.length || location.pathname === D.link) return connect(list);
  if (list.length > 1) return choose(list);
  await enter(list[0]);
}
await begin();
