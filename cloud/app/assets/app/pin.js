// PIN телефона: придумать, войти, сменить. Самого PIN нет ни на диске, ни в сети; на сервер уходит доказательство, назад — половина.
const D = document.body.dataset, T = JSON.parse(D.t);
const [inel, { h, icon, btn, link, big, end, warn, screen, api, say, back }] = await Promise.all([import(D.inel), import(D.ui)]);
const finger = D.amprenta ? await import(D.amprenta).catch(() => null) : null;

const SIZE = 6, LOCAL_TRIES = 5, HALF_LIVES = 86400000, PIN = "pin";
const LATER = ["depozit_off", "se_verifica", "slow_down"];      // сервер просит подождать: телефон цел
const who = (p) => ({ clinic: p.clinic, phone: p.id });

/** Отметка времени по двум часам: стенные переводят, а счёт страницы во сне телефона стоит. */
export const mark = () => ({ wall: Date.now(), mono: performance.now() });
/** Сколько прошло: большее из двух; стенные часы пошли назад — считаем, что вышел любой срок. */
export const since = (m) => (Date.now() < m.wall - 60000 ? Infinity : Math.max(Date.now() - m.wall, performance.now() - m.mono));

/** Половины, оставшиеся в памяти после замка. Без связи с сервером живут сутки. */
export const halves = () => ({ keys: {}, at: mark(), fails: 0 });
export const stale = (held) => since(held.at) > HALF_LIVES;
const drop = (held) => { held.keys = {}; held.fails = 0; };

/** Одна цифра шесть раз или шесть подряд. */
export const weak = (pin) => { const step = [...pin].slice(1).map((c, i) => c - pin[i]); return [0, 1, -1].some((d) => step.every((x) => x === d)); };

/** «Назад» открытого экрана PIN: его же зовёт кнопка самого телефона. */
export let quit = null;

let turn = 0;
/** С экрана PIN ушли: начатый `enter` больше ничего не рисует и не отвечает, что бы ни ответила сеть. */
export const leave = () => { turn += 1; };

/** Экран с цифрами → PIN. `left` — кнопка в пустом месте клавиатуры, `extra` — что стоит под ней. */
function pad({ head, title, text = "", err = "", foot = "", extra = null, left = null, side = null }) {
  return new Promise((ok) => {
    let pin = "";
    const dots = h("div", { class: "dots", role: "img", "aria-hidden": "true" }, Array.from({ length: SIZE }, () => h("i")));
    const show = () => [...dots.children].forEach((x, i) => x.setAttribute("class", i < pin.length ? "f" : ""));
    const done = () => { window.removeEventListener("keydown", type); ok(pin); };
    const add = (d) => { if (pin.length < SIZE) { pin += d; show(); if (pin.length === SIZE) setTimeout(done, 90); } };
    const cut = () => { pin = pin.slice(0, -1); show(); };
    const type = (e) => {
      if (!dots.isConnected) return window.removeEventListener("keydown", type);
      if (/^[0-9]$/.test(e.key)) add(e.key); else if (e.key === "Backspace") cut();
    };
    window.addEventListener("keydown", type);
    const key = (d) => h("button", { type: "button", class: "k", onclick: () => add(d) }, d);
    screen({ title: head, back: side }, h("main", { class: "pg pin" }, h("h2", { id: "h" }, title), text && h("p", { class: "ad" }, text),
      err && h("p", { class: "err", role: "alert" }, err), dots,
      h("div", { class: "pad" }, [..."123456789"].map(key), left || h("i"), key("0"),
        h("button", { type: "button", class: "k n", "aria-label": T["P1/2"], onclick: cut }, icon("del", 26))),
      extra, foot && h("p", { class: "fine" }, foot)));
  });
}

/** Тот же экран со стрелкой «Назад» → PIN или null: передумал. */
const padOrQuit = (opts) => new Promise((ok) => {
  const end1 = (got) => { quit = null; ok(got); };
  quit = () => end1(null);
  pad({ ...opts, side: back(quit, T["Z14/4"]) }).then(end1);
});

const busy = (head) => screen({ title: head }, h("main", { class: "pg pin" }, big("w", "clock"), h("p", { role: "status" }, T.L16)));

const later = (code) => (code === "slow_down" ? T.Z15 : LATER.includes(code) ? T.Z12 : T.Z13);
/** Экран с одной кнопкой: ждём, пока человек её нажмёт. */
const wait = (head, code, text = "") => new Promise((ok) => screen({ title: head }, h("main", { class: "pg" }, big("w", "clock"),
  h("p", { class: "lead", role: "alert" }, text || later(code)), end(btn(T.Z14, () => ok())))));

/** Как вернуть доступ: шаги у компьютера клиники. */
const forgot = () => h("section", { class: "uit" }, h("h3", {}, T.P15), h("ol", { class: "card" }, h("li", {}, T.P16), h("li", {}, T["P16/2"]), h("li", {}, T["P16/3"])),
  h("p", { class: "fine" }, T.P17));

/** Два одинаковых PIN подряд; с `padOrQuit` — или null. */
async function twice({ head, text, extra = null, by = pad }) {
  let err = "";
  for (;;) {
    const first = await by({ head, title: T.P1, text, err, foot: T.P6, extra });
    if (!first) return null;
    if (weak(first)) { err = T.P5; continue; }
    const again = await by({ head, title: T.P3, foot: T.P6, extra });
    if (!again) return null;
    if (again === first) return first;
    err = T.P4;
  }
}

function toggle() {
  const el = h("button", { type: "button", class: "optr", role: "switch", "aria-checked": "false",
    onclick: () => el.setAttribute("aria-checked", String(el.getAttribute("aria-checked") !== "true")) },
  icon("finger", 28), h("span", { class: "m" }, h("b", {}, T.P7), h("small", {}, T["P7/2"])), h("i", { class: "tgl" }));
  return el;
}

// `p` — строка телефона с извлекаемой `pair`: до ответа сервера и обёртки ключ живёт только в памяти.
/** Первый PIN; `save(row)` кладёт готовую строку. → {row, box, held, note}; `code` — отказ, подключать заново. */
export async function choose(p, { second = false, save }) {
  const sw = finger && await finger.offered(p) ? toggle() : null;
  const pin = await twice({ head: p.name, text: second ? `${T.P20} ${T.P2}` : T.P2, extra: sw });
  busy(p.name);
  const salt = inel.newSalt(), secret = await inel.pinSecret(pin, salt), dovada = await inel.dovada(secret, who(p));
  let r;
  while (!(r = await api("half/set", { tel: p.id, ce: PIN, dovada })).ok) {
    if (!r.net && !LATER.includes(r.code)) return { code: r.code };
    await wait(p.name, r.code);
    busy(p.name);
  }
  const halfKey = await inel.half(r.data.s), { pair, ...open } = p;
  const box = await inel.wrapNew({ secret, halfKey, ...who(p), pair });
  let row = { ...open, my: pair.pk, salt, iter: inel.ITER, ...box }, note = "";
  await save(row);
  const held = halves();
  held.keys[PIN] = halfKey;
  if (sw?.getAttribute("aria-checked") === "true") ({ row, note } = await addFinger(row, { secret, halfKey }, held, save));
  return { row, box: await inel.unlock({ secret, halfKey, ...who(p), pk: row.my, wd: row.wd, wsk: row.wsk }), held, note };
}

async function addFinger(row, now, held, save) {
  const got = await finger.enable({ p: row, now, inel, api, name: T.Z20 });
  if (got.row) { row = { ...row, ...got.row }; await save(row); }
  if (got.halfKey) held.keys.amprenta = got.halfKey;
  return { row, note: got.code === "fara" ? T.P21 : got.code && got.code !== "inchis" ? T.Z13 : "" };
}

const wrong = (n) => (n === 1 ? T.P10 : say(T.P9, { n }));

/** Нет сети, а половины в памяти нет: цифры спрашивать не о чем. */
const offline = (p, day, side) => new Promise((ok) => screen({ title: p.name, back: side }, h("main", { class: "pg" },
  warn("nonet", T.P12, day ? T.P14 : T.P13), btn(T.Z14, () => ok()), p.tel && link(T["Z14/2"], "tel:" + p.tel, "w", "call"), forgot())));

// есть сеть — PIN сверяет сервер; нет — половина из памяти, и пять неверных её стирают
/** Вход после открытия приложения или замка; `held` — половины из памяти, `fresh(p)` — строка с диска. → {p, box, held} или {code}. */
export async function enter(p, held = halves(), side = null, fresh = async (x) => x) {
  const my = ++turn, live = async (work) => { const got = await work; return my === turn ? got : new Promise(() => {}); };
  let err = "", day = false;
  quit = null;
  for (;;) {
    if (Object.keys(held.keys).length && stale(held)) { drop(held); day = true; }
    if (navigator.onLine === false && !Object.keys(held.keys).length) { await live(offline(p, day, side)); err = ""; continue; }
    const got = await live(ask(p, err, side, fresh));
    busy(p.name);
    if (!got) { err = T.P18; continue; }
    const { ce, secret, wd } = got;
    p = got.p || p;
    const open = (halfKey) => inel.unlock({ secret, halfKey, ...who(p), pk: p.my, wd, wsk: p.wsk });
    const r = await live(api("half/open", { tel: p.id, ce, dovada: await inel.dovada(secret, who(p)) }));
    if (r.ok) {
      const halfKey = await inel.half(r.data.s), box = await live(open(halfKey).catch(() => null));
      // сервер принял, а обёртка от другого PIN: смену оборвало на полпути, открывает прежний
      if (!box) { err = ce === PIN ? T.P19 : T.P18; continue; }
      Object.assign(held, { at: mark(), fails: 0 });
      held.keys[ce] = halfKey;
      return { p, box, held };
    }
    if (r.net) {
      const halfKey = held.keys[ce], box = halfKey && !stale(held) && await live(open(halfKey).catch(() => null));
      if (box) { held.fails = 0; return { p, box, held }; }
      if (!halfKey) { await live(offline(p, day, side)); err = ""; continue; }
      if (++held.fails >= LOCAL_TRIES) { drop(held); await live(offline(p, day, side)); err = ""; } else err = ce === PIN ? wrong(LOCAL_TRIES - held.fails) : T.P18;
    } else if (r.code === "pin_gresit") err = ce === PIN ? `${wrong(r.ramase)}${p.schimb ? " " + T.P19 : ""}` : T.P18;
    else if (LATER.includes(r.code)) err = later(r.code);
    // половины пальца на сервере нет, а телефон может быть цел: это скажет PIN
    else if (ce !== PIN && ["phone_lipsa", "half_gone"].includes(r.code)) err = T.P18;
    else return { code: r.code };
  }
}

/** PIN с экрана или палец → {ce, secret, wd}; палец не сработал — null. */
async function ask(p, err, side, fresh) {
  let touch = null;
  const byFinger = finger?.on(p) && new Promise((ok) => { touch = h("button", { type: "button", class: "k n", "aria-label": T["M1/5"],
    onclick: async () => ok(await finger.read(p)) }, icon("finger", 30)); });
  const help = h("details", {}, h("summary", {}, T.P15), forgot());
  const byPin = pad({ head: p.name, title: T.P8, err, left: touch, extra: help, side })
    // PIN могли сменить в соседнем окне, пока этот экран стоял: с прежней солью верный PIN был бы неверным
    .then(async (pin) => { const q = await fresh(p); return { p: q, ce: PIN, secret: await inel.pinSecret(pin, q.salt, q.iter), wd: q.wd }; });
  return Promise.race([byPin, byFinger].filter(Boolean));
}

/** Спросить нынешний PIN у открытого приложения → {secret, dovada, halfKey}, {code} или null — передумал. */
async function current(p, held) {
  let err = "";
  for (;;) {
    const pin = await padOrQuit({ head: p.name, title: T.P19, err });
    if (!pin) return null;
    busy(p.name);
    const secret = await inel.pinSecret(pin, p.salt, p.iter), dovada = await inel.dovada(secret, who(p));
    const r = await api("half/open", { tel: p.id, ce: PIN, dovada });
    if (r.ok) { held.at = mark(); return { secret, dovada, halfKey: await inel.half(r.data.s) }; }
    if (r.code === "pin_gresit") err = wrong(r.ramase);
    else if (r.net || LATER.includes(r.code)) err = r.net ? T.P12 : later(r.code);
    else return { code: r.code };
  }
}

/** Смена PIN: новая соль, новая половина рядом с прежней, обёртка меняется одной записью, вход новым стирает прежнюю. → {row}, {code} или null. */
export async function change(p, held, save) {
  const old = await current(p, held);
  if (!old || old.code) return old;
  const pin = await twice({ head: p.name, text: T.P2, by: padOrQuit });
  if (!pin) return null;
  busy(p.name);
  const salt = inel.newSalt(), secret = await inel.pinSecret(pin, salt), dovada = await inel.dovada(secret, who(p));
  await save({ ...p, schimb: true });
  const r = await api("half/set", { tel: p.id, ce: PIN, dovada, vechi: old.dovada });
  if (!r.ok) return r.net || LATER.includes(r.code) ? { row: p, note: r.net ? T.P12 : later(r.code) } : { code: r.code };
  const halfKey = await inel.half(r.data.s), wd = await inel.rewrap({ old, now: { secret, halfKey }, ...who(p), wd: p.wd });
  const row = { ...p, salt, iter: inel.ITER, wd, schimb: false };
  await save(row);
  held.keys[PIN] = halfKey;
  await api("half/open", { tel: p.id, ce: PIN, dovada });
  return { row, note: "" };
}

export const canFinger = async (p) => !!finger && (finger.on(p) || await finger.offered(p));
export const hasFinger = (p) => !!finger?.on(p);

/** Выключатель пальца из «Mai mult»: включить — через PIN, выключить — сразу. */
export async function switchFinger(p, held, save) {
  if (finger.on(p)) {
    const r = await finger.disable({ p, api });
    if (!r.ok) return { row: p, note: r.net ? T.P12 : T.Z13 };
    const { deget, ...row } = p;
    delete held.keys.amprenta;
    await save(row);
    return { row, note: "" };
  }
  const old = await current(p, held);
  if (!old || old.code) return old;
  busy(p.name);
  return addFinger(p, old, held, save);
}
