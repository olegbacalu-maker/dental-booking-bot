// Заявка пациента: поля читаются и шифруются здесь, наружу уходит только шифровка. Телефон помнит номер заявки,
// её состояние и случайный номер устройства — ни имени, ни телефона, ни причины.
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

function show(rec, filled) {
  const st = rec.st;
  if ($("forma")) { $("forma").hidden = true; $("secret").hidden = true; }
  if ($("fara")) $("fara").hidden = true;
  $("cap").hidden = true;
  $("stare").hidden = false;
  all("#stare [data-st]").forEach((el) => { el.hidden = !el.dataset.st.split(" ").includes(st); });
  // после перезагрузки день, причина и имя уже неизвестны: телефон их не хранит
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
const digits = (s) => s.replace(/\D/g, "");

/** Номер одной строкой: «+» впереди и цифры; "" — это не телефон. Невидимые знаки — то же правило, что `app_wire._tel`. */
function phone(raw) {
  const s = raw.replace(/\p{Cf}/gu, "").replace(/\p{Zs}/gu, " ").replace(/[\p{Pd}\u2212]/gu, "-").trim(), n = digits(s);
  return /^[0-9 +()./-]+$/.test(s) && n.length >= 8 && n.length <= 15 ? (s.startsWith("+") ? "+" : "") + n : "";
}
const name = (raw) => raw.replace(/[\p{C}\s]+/gu, " ").trim();

const CHECKS = {
  zi: () => chosen("zi"), parte: () => chosen("parte"), motiv: () => chosen("motiv"),
  nume: () => /[\p{L}\p{N}]/u.test(name($("nume").value)), tel: () => phone($("tel").value), acord: () => $("acord").checked,
};

function mark(key, good) {
  $("e-" + key).hidden = good;
  const el = $(key);
  if (el) el.setAttribute("aria-invalid", String(!good));
}

function partsOf() {
  const day = chosen("zi"), spans = day ? day.dataset.parti.split("|") : [];
  all("input[name=parte]").forEach((el, i) => {
    const span = spans[i];
    el.disabled = span === "";
    if (el.disabled) el.checked = false;
    el.parentElement.querySelector("[data-ore]").textContent = span && span !== "*" ? span : "";
  });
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
  const day = new Date(body.zi + "T12:00:00"), part = chosen("parte").parentElement, why = chosen("motiv").parentElement;
  for (const l of ["ro", "ru"]) {
    const zi = day.toLocaleDateString(LOCALE[l], { weekday: "long", day: "numeric", month: "long" });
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
  const bad = Object.keys(CHECKS).filter((k) => { const good = !!CHECKS[k](); mark(k, good); return !good; });
  if (bad.length) {
    const first = $(bad[0]) || document.querySelector(`input[name=${bad[0]}]:not(:disabled)`);
    first.focus({ preventScroll: true });
    ($("f-" + bad[0]) || first).scrollIntoView({ block: "center" });
    return;
  }
  sending(true);
  const body = {
    v: 1, nume: name($("nume").value), tel: phone($("tel").value), zi: chosen("zi").value, parte: chosen("parte").value,
    motiv: chosen("motiv").value, a_mai_fost: chosen("fost") ? chosen("fost").value === "da" : null, acord: true,
    limba: document.documentElement.lang === "ru" ? "ru" : "ro", t: new Date(Number(data.now) + performance.now()).toISOString().slice(0, 19) + "Z",
  };
  let dev = get(DEV);
  if (!/^[A-Za-z0-9_-]{22}$/.test(dev || "")) put(DEV, dev = seal.newId());
  // номер запоминается до отправки: оборвалась связь — повтор уйдёт с ним же, и клиника получит одну заявку
  const was = last();
  const again = !!was && was.st === "unsure" && Date.now() - was.at < DAY;
  const rec = again ? was
    : { id: seal.newId(), c: data.clinica, st: "unsure", at: Date.now() };
  save(rec);
  const got = await send(body, rec.id, dev);
  sending(false);
  if (got.ok) {
    rec.st = [...LIVE, ...SHUT].includes(got.st) ? got.st : "wait";
    save(rec);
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
    if (LIVE.includes(st) || (SHUT.includes(st) && st !== "gone")) { rec.st = st; save(rec); }
    else rec = null;
  }
  if (rec) { show(rec, false); ask(); }
  if (!seal) return;
  $("fara").hidden = true;
  if (!rec) form();
  partsOf();
  $("noua").addEventListener("click", async () => {
    $("noua").disabled = true;
    await ask();                // клиника могла открыть прежнюю снова: тогда новую сервер не примет
    $("noua").disabled = false;
    if (!$("noua").hidden) form();
    window.scrollTo(0, 0);
  });
  $("forma").addEventListener("submit", submit);
  $("forma").addEventListener("change", (e) => {
    if (e.target.name === "zi") partsOf();
    const key = e.target.name || e.target.id;
    if (CHECKS[key] && !$("e-" + key).hidden && CHECKS[key]()) mark(key, true);
  });
}
start();
