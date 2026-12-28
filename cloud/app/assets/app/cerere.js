// Заявка пациента: поля читаются и шифруются здесь, наружу уходит только шифровка. Телефон помнит номер заявки,
// её состояние, день, часть дня и случайный номер устройства — ни имени, ни телефона, ни причины.
const $ = (id) => document.getElementById(id);
const all = (sel, root = document) => [...root.querySelectorAll(sel)];
const data = document.body.dataset;
const LIST = "dp-cereri", DEV = "dp-dev", KEEP = 10, DAY = 86400000, WAIT_MS = 20000, ASK_MS = 8000, POLL_MS = 30000;
// отказы, до которых сервер сверил номер заявки: такой у него нет
const UNKNOWN_ID = ["cereri_off", "blocked", "one_a_day", "day_limit"];
const LIVE = ["wait", "open"], SHUT = ["booked", "closed", "unread", "expired", "gone"];
const LOCALE = { ro: "ro-RO", ru: "ru-RU" };

const memory = {};
function get(key) { try { return localStorage.getItem(key) ?? memory[key] ?? null; } catch { return memory[key] ?? null; } }
function put(key, v) { memory[key] = v; try { localStorage.setItem(key, v); } catch { /* закрытое хранилище: до закрытия страницы */ } }

function list() {
  try {
    const got = JSON.parse(get(LIST) || "[]");
    return Array.isArray(got) ? got.filter((r) => r && typeof r.id === "string" && typeof r.c === "string") : [];
  } catch { return []; }
}
const mine = () => list().filter((r) => r.c === data.clinica);
const last = () => mine().pop() || null;
function save(rec) { put(LIST, JSON.stringify([...list().filter((r) => r.id !== rec.id), rec].slice(-KEEP))); }
const drop = (id) => put(LIST, JSON.stringify(list().filter((r) => r.id !== id)));

// ---------- состояние ----------

let seal = null, busy = false, timer = 0;
const born = Date.now();

function show(rec, filled) {
  const st = rec.st;
  if ($("forma")) { $("forma").hidden = true; $("secret").hidden = true; }
  if ($("fara")) $("fara").hidden = true;
  $("cap").hidden = true;
  $("stare").hidden = false;
  all("#stare [data-st]").forEach((el) => { el.hidden = !el.dataset.st.split(" ").includes(st); });
  // после перезагрузки причина и имя уже неизвестны: телефон их не хранит
  if (filled !== undefined) all("#stare [data-now]").forEach((el) => { el.hidden = !filled; });
  // записанную предел «одна в сутки» считает: кнопка раньше срока привела бы к отказу
  if ($("noua")) $("noua").hidden = !seal || !((SHUT.includes(st) && st !== "booked") || Date.now() - rec.at > DAY);
  clearTimeout(timer);
  if (LIVE.includes(st)) timer = setTimeout(ask, POLL_MS);
}

/** Состояние с сервера: "" — ответа нет, показанное остаётся. */
async function stateOf(id) {
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), ASK_MS);
  try {
    const r = await fetch("/app/api/cerere/" + id, { cache: "no-store", signal: stop.signal });
    const got = await r.json();
    return r.ok && [...LIVE, ...SHUT].includes(got.st) ? got.st : r.status === 404 && got.code === "gone" ? "gone" : "";
  } catch { return ""; } finally { clearTimeout(t); }
}

/** Закрытую клиника может открыть снова: о ней спрашивают при открытии страницы и возвращении, о живой — ещё и по часам. */
async function ask() {
  const rec = last();
  if (busy || !rec || $("stare").hidden) return;
  if (document.visibilityState === "hidden") return;        // на экран вернут — спросит visibilitychange
  const still = () => !busy && last()?.id === rec.id;       // пока ждали ответа, могла уйти новая заявка
  const st = rec.st === "gone" ? "" : await stateOf(rec.id);
  if (!still()) return;
  // сервер стёр закрытую по сроку: чем она кончилась, телефон знает точнее
  if (st && (st !== "gone" || LIVE.includes(rec.st))) { rec.st = st; save(rec); }
  let top = rec;
  if (SHUT.includes(rec.st)) {
    for (const r of mine().filter((r) => r.id !== rec.id && Date.now() - r.at < DAY)) {
      const was = await stateOf(r.id);
      if (!still()) return;
      if ([...LIVE, "booked"].includes(was)) { top = r; r.st = was; save(r); break; }
    }
  }
  if (!$("stare").hidden) show(top, top === rec ? undefined : false);
}

// ---------- форма ----------

const chosen = (name) => document.querySelector(`input[name=${name}]:checked`);
/** Поле с выбранным днём: плитка или скрытое поле календаря; у обоих `value` и `data-parti`. */
const dayOf = () => chosen("zi") || ($("departe").value ? $("departe") : null);
const digits = (s) => s.replace(/\D/g, "");

/** Номер одной строкой: «+» впереди и цифры; "" — это не телефон. Невидимые знаки — то же правило, что `app_wire._tel`. */
function phone(raw) {
  const s = raw.replace(/\p{Cf}/gu, "").replace(/\p{Zs}/gu, " ").replace(/[\p{Pd}\u2212]/gu, "-").trim(), n = digits(s);
  return /^[0-9 +()./-]+$/.test(s) && n.length >= 8 && n.length <= 15 ? (s.startsWith("+") ? "+" : "") + n : "";
}
const name = (raw) => raw.replace(/[\p{C}\s]+/gu, " ").trim();

const CHECKS = {
  zi: () => { night(); return dayOf(); }, parte: () => chosen("parte"), motiv: () => chosen("motiv"),
  nume: () => /[\p{L}\p{N}]/u.test(name($("nume").value)), tel: () => phone($("tel").value), acord: () => $("acord").checked,
};

function mark(key, good) {
  $("e-" + key).hidden = good;
  const el = $(key);
  if (el) el.setAttribute("aria-invalid", String(!good));
}

function partsOf() {
  const day = dayOf(), spans = day ? day.dataset.parti.split("|") : [];
  let lost = false;
  all("input[name=parte]").forEach((el, i) => {
    const span = spans[i];
    el.disabled = span === "";
    if (el.disabled && el.checked) { el.checked = false; lost = true; }
    el.parentElement.querySelector("[data-ore]").textContent = span && span !== "*" ? span : "";
  });
  if (lost) mark("parte", true);
  if (lost || chosen("parte")) $("scos").hidden = !lost;
}

// ---------- «Altă zi» ----------

const cells = () => all("#foaie [data-zi]");
const free = (b) => b.getAttribute("aria-disabled") !== "true";
let month = 0, pushed = false;

/** «joi, 11 februarie»: полдень, а не полночь, иначе в другом поясе телефона вышел бы соседний день. */
const inWords = (iso, l) => new Date(iso + "T12:00:00").toLocaleDateString(LOCALE[l], { weekday: "long", day: "numeric", month: "long" });

/** Кнопка под плитками: «Altă zi» или выбранный в календаре день. */
function drawDay() {
  const iso = $("departe").value, [idle, day] = all(".alta-n");
  if (iso) for (const l of ["ro", "ru"]) $("alta-zi").querySelector(`[data-${l}]`).textContent = inWords(iso, l);
  idle.hidden = !!iso;
  day.hidden = !iso;
  $("alta").querySelector("em").hidden = !iso;
  $("alta").classList.toggle("on", !!iso);
  partsOf();
}

/** Страница открыта через полночь клиники: прошедшие дни больше не выбираются. */
function night() {
  const late = Number(data.now) + Date.now() - born - Number($("foaie").dataset.noapte);
  if (!(late >= 0)) return;
  const past = cells().slice(0, Math.floor(late / DAY) + 1).map((b) => {
    b.setAttribute("aria-disabled", "true");
    return b.dataset.zi;
  });
  let lost = past.includes($("departe").value);
  if (lost) $("departe").value = "";
  all("input[name=zi]").forEach((el) => {
    if (!past.includes(el.value)) return;
    lost = lost || el.checked;
    el.checked = false;
    el.disabled = true;
  });
  if (lost) drawDay();
}

function turn(to) {
  const last = all("#foaie table").length - 1;
  month = Math.min(Math.max(to, 0), last);
  all("#foaie [data-luna]").forEach((el) => { el.hidden = Number(el.dataset.luna) !== month; });
  $("luna-inapoi").disabled = month === 0;
  $("luna-inainte").disabled = month === last;
}

/** Одна кнопка дня в очереди Tab; остальные — стрелками. */
function aim(b, focus) {
  turn(Number(b.closest("table").dataset.luna));
  cells().forEach((x) => { x.tabIndex = x === b ? 0 : -1; });
  if (focus) b.focus();
}

function openSheet() {
  night();
  const now = dayOf(), shut = $("inchis").querySelector(document.documentElement.lang === "ru" ? ".ru" : ".ro").textContent;
  cells().forEach((b) => {
    const on = !!now && now.value === b.dataset.zi;
    b.classList.toggle("on", on);
    b.closest("td").setAttribute("aria-selected", String(on));
    b.setAttribute("aria-label", inWords(b.dataset.zi, document.documentElement.lang === "ru" ? "ru" : "ro")
      + (b.classList.contains("off") ? ", " + shut : ""));
  });
  const to = cells().find((b) => now && now.value === b.dataset.zi) || cells().find(free);
  if (!to) return;
  $("foaie").showModal();
  // запись в истории — чтобы «назад» телефона закрыла лист, а не форму
  history.pushState({ foaie: 1 }, "");
  pushed = true;
  aim(to, true);
}

function take(b) {
  if (!free(b)) return;
  const tile = all("input[name=zi]").find((el) => el.value === b.dataset.zi);
  all("input[name=zi]").forEach((el) => { el.checked = el === tile; });
  $("departe").value = tile ? "" : b.dataset.zi;
  $("departe").dataset.parti = b.dataset.parti;
  drawDay();
  mark("zi", true);
  $("foaie").close();
}

function keys(e) {
  const b = e.target.closest("[data-zi]");
  if (!b) return;
  const row = cells(), i = row.indexOf(b), col = b.closest("td").cellIndex;
  const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7, Home: -col, End: 6 - col }[e.key];
  let to = null;
  if (step !== undefined) to = row[i + step] || (e.key === "Home" ? row[0] : e.key === "End" ? row.at(-1) : b);
  if (e.key === "PageUp" || e.key === "PageDown") {
    const table = all("#foaie table")[month + (e.key === "PageUp" ? -1 : 1)], there = table ? all("[data-zi]", table) : [];
    to = there.find((x) => x.textContent === b.textContent) || (e.key === "PageUp" ? there[0] : there.at(-1)) || b;
  }
  if (!to) return;
  e.preventDefault();
  aim(to, true);
}

function sheet() {
  if (!$("foaie").showModal) { $("alta").hidden = true; return; }
  $("alta").addEventListener("click", openSheet);
  $("inchide").addEventListener("click", () => $("foaie").close());
  for (const [id, step] of [["luna-inapoi", -1], ["luna-inainte", 1]]) $(id).addEventListener("click", () => {
    turn(month + step);
    const there = all("[data-zi]", all("#foaie table")[month]);
    aim(there.find(free) || there[0], $(id).disabled);     // погасшая кнопка теряет фокус: дальше — к дням
  });
  $("foaie").addEventListener("click", (e) => {
    if (e.target === $("foaie")) { $("foaie").close(); return; }
    const b = e.target.closest("[data-zi]");
    if (b) take(b);
  });
  $("foaie").addEventListener("keydown", keys);
  $("foaie").addEventListener("close", () => { if (pushed) { pushed = false; history.back(); } });
  window.addEventListener("popstate", () => { if ($("foaie").open) { pushed = false; $("foaie").close(); } });
}

function refuse(code) {
  const box = $("refuz"), known = box.querySelector(`[data-cod="${code}"]`) || box.querySelector("[data-cod=unknown]");
  all("[data-cod]", box).forEach((el) => { el.hidden = el !== known; });
  box.hidden = false;
  box.scrollIntoView({ block: "nearest" });
}

function sending(on) {
  busy = on;
  const [idle, wait] = $("trimite").querySelectorAll(":scope > span");
  $("trimite").disabled = on;
  idle.hidden = on;
  wait.hidden = !on;
}

/** Ответ сервера {ok, st, code…}; без внятного ответа — "unsent" или "unsure": дошла ли, телефон не знает. */
async function post(body) {
  if (navigator.onLine === false) return { code: "unsent" };
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), WAIT_MS);
  try {
    const r = await fetch("/app/api/cerere", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: stop.signal,
    });
    if (r.status >= 500) return { code: "unsure" };
    const got = await r.json();
    return got.ok === true ? got : { ...got, code: typeof got.code === "string" ? got.code : "unknown" };
  } catch { return { code: "unsure" }; } finally { clearTimeout(t); }
}

let phoneNo = null;
/** Номер телефона для визитов этой клиники; не дали — заявка уходит без него. */
async function visitsNo() {
  if (!$("pastrez") || $("f-pastrez").hidden || !$("pastrez").checked) return null;
  if (phoneNo) return phoneNo;
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), ASK_MS);
  try {
    const nr = window.dp.visits().map((x) => x.nr).slice(0, 10);
    const r = await fetch("/app/api/vizite/tine", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clinica: data.clinica, nr }), signal: stop.signal,
    });
    const got = await r.json();
    return r.ok && got.ok === true && typeof got.nr === "string" && got.nr ? (phoneNo = got.nr) : null;
  } catch { return null; } finally { clearTimeout(t); }
}

async function send(body, id, dev) {
  let to = { kid: data.kid, pk: data.pk }, got = null;
  for (let n = 0; n < 2; n++) {
    let box;
    try { box = await seal.sealCerere({ to: to.pk, clinic: data.clinic, id, body }); } catch { return { code: "no_crypto" }; }
    got = await post({ clinica: data.clinica, dev, form: data.form, id, ...box, src: data.src || undefined, web: $("web").value || undefined });
    if (got.code !== "key_changed" || typeof got.pk !== "string") return got;
    to = { kid: got.kid, pk: got.pk };
    data.pk = got.pk;
  }
  return { code: "unknown" };
}

function fill(body, tel) {
  const part = chosen("parte").parentElement, why = chosen("motiv").parentElement;
  for (const l of ["ro", "ru"]) {
    const zi = inWords(body.zi, l);
    const words = zi[0].toUpperCase() + zi.slice(1), parte = part.querySelector("." + l).textContent;
    $("s-zi").querySelector(`[data-${l}]`).textContent = words + " · " + parte.toLowerCase();
    $("s-motiv").querySelector(`[data-${l}]`).textContent = why.querySelector("." + l).textContent;
  }
  all("[data-fost]").forEach((el) => { el.hidden = (el.dataset.fost === "da") !== body.a_mai_fost; });
  $("s-nume").textContent = body.nume;
  $("s-tel").textContent = tel;
}

async function submit(e) {
  e.preventDefault();
  if (busy) return;
  $("refuz").hidden = true;
  $("scos").hidden = true;
  const bad = Object.keys(CHECKS).filter((k) => { const good = !!CHECKS[k](); mark(k, good); return !good; });
  if (bad.length) {
    const first = $(bad[0]) || document.querySelector(`input[name=${bad[0]}]:not(:disabled)`) || $("alta");
    first.focus({ preventScroll: true });
    ($("f-" + bad[0]) || first).scrollIntoView({ block: "center" });
    return;
  }
  sending(true);
  const body = {
    v: 1, nume: name($("nume").value), tel: phone($("tel").value), zi: dayOf().value, parte: chosen("parte").value,
    motiv: chosen("motiv").value, a_mai_fost: chosen("fost") ? chosen("fost").value === "da" : null, acord: true,
    limba: document.documentElement.lang === "ru" ? "ru" : "ro", t: new Date(Number(data.now) + performance.now()).toISOString().slice(0, 19) + "Z",
  };
  let dev = get(DEV);
  if (!/^[A-Za-z0-9_-]{22}$/.test(dev || "")) put(DEV, dev = seal.newId());
  // номер запоминается до отправки: оборвалась связь — повтор уйдёт с ним же, и клиника получит одну заявку
  const was = last();
  const again = !!was && was.st === "unsure" && Date.now() - was.at < DAY;
  const rec = again ? was
    : { id: seal.newId(), c: data.clinica, st: "unsure", at: Date.now(), zi: body.zi, parte: body.parte };
  save(rec);
  const nr = await visitsNo();
  if (nr) body.nr = nr;
  const got = await send(body, rec.id, dev);
  sending(false);
  // без внятного ответа заявка могла дойти: номер в ней уже у клиники
  if (nr && (got.ok || got.code === "unsure")) window.dp.hold(nr, data.clinica, data.nume);
  if (got.ok) {
    rec.st = [...LIVE, ...SHUT].includes(got.st) ? got.st : "wait";
    // повтор правит заявку, только пока клиника её не открыла: дальше у клиники прежний день
    if (rec.st === "wait") Object.assign(rec, { zi: body.zi, parte: body.parte });
    save(rec);
    window.dp.keep(data.clinica, data.nume);
    fill(body, $("tel").value.trim());
    show(rec, true);
    window.scrollTo(0, 0);
    all("#stare h1").find((h) => !h.hidden && !h.parentElement.hidden).focus();
    return;
  }
  // прежняя попытка с этим номером могла дойти: забыть его можно, только если сервер его сверил
  if (got.code !== "unsure" && (!again || UNKNOWN_ID.includes(got.code))) drop(rec.id);
  refuse(again && got.code === "unsent" ? "unsure" : got.code);
}

function form() {
  clearTimeout(timer);
  $("stare").hidden = true;
  $("cap").hidden = false;
  $("forma").hidden = false;
  $("secret").hidden = false;
}

async function start() {
  if ($("forma")) {
    try {
      seal = await import(data.seal);
      await seal.kidOf(data.pk);
    } catch { seal = null; }
  }
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") ask(); });
  let rec = last();
  if (rec && rec.st === "unsure") {
    const st = await stateOf(rec.id);
    // стёртая и не дошедшая отвечают одинаково: через сутки прежний номер уже ни к чему
    if (LIVE.includes(st) || (SHUT.includes(st) && st !== "gone")) { rec.st = st; save(rec); window.dp.keep(data.clinica, data.nume); }
    else rec = null;
  }
  if (rec) { show(rec, false); ask(); }
  if (!seal) return;
  $("fara").hidden = true;
  if (!rec) form();
  sheet();
  drawDay();
  // `standalone` есть только у браузеров Apple
  if ($("pastrez")) $("f-pastrez").hidden = !(navigator.standalone === undefined || $("f-pastrez").dataset.ios !== undefined) || !window.dp.works();
  $("noua").addEventListener("click", async () => {
    $("noua").disabled = true;
    await ask();                // клиника могла открыть прежнюю снова: тогда новую сервер не примет
    $("noua").disabled = false;
    if (!$("noua").hidden) form();
    window.scrollTo(0, 0);
  });
  $("forma").addEventListener("submit", submit);
  $("forma").addEventListener("change", (e) => {
    if (e.target.name === "zi") { $("departe").value = ""; drawDay(); }
    if (e.target.name === "parte") $("scos").hidden = true;
    const key = e.target.name || e.target.id;
    if (CHECKS[key] && !$("e-" + key).hidden && CHECKS[key]()) mark(key, true);
  });
}
start();
