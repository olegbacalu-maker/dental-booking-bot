// «Notificări»: подписка этого телефона. Включает и выключает только человек; выключатель показывает то, что есть, а не то, что нажимали.
const D = document.body.dataset;
const [{ h, icon, warn, api, isIos, standalone }, db, seal] = await Promise.all([D.ui, D.store, D.seal].map((x) => import(x)));

const LONG = 20000;             // столько ждём службу браузера: его окно и сеть идут своим ходом
/** Без ключа сервера подписываться нечем: пункта в меню нет. */
export const are = () => !!D.push;
const can = () => "serviceWorker" in navigator && "PushManager" in globalThis && "Notification" in globalThis;
const allowed = () => can() && Notification.permission === "granted";
const worker = () => db.soon((async () => { await navigator.serviceWorker.register(D.sw); return navigator.serviceWorker.ready; })(), LONG);
const same = (s) => { const k = s.options?.applicationServerKey; return !k || seal.b64(new Uint8Array(k)) === D.push; };
const subscribe = (r) => db.soon(r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: seal.unb64(D.push, 65) }), LONG);
const tell = (p, s, auto) => { const { endpoint, keys } = s.toJSON(); return api("phone/push", { phone: p.id, endpoint, keys, auto }); };
/** Сервер подписывает телефон целиком, поэтому и отметка — у всех его клиник; подключённая позже её не имеет, пока не включат. */
async function mark(p, notif) {
  p.notif = notif;
  for (const x of await db.all("phones")) await db.patch(x.id, { notif });
}

/** Снять подписку у браузера: сервер её больше не держит ни за одной клиникой и ни за кабинетом. */
export async function scoate() {
  if (!can()) return;
  const r = await navigator.serviceWorker.getRegistration(D.home);
  await (await r?.pushManager.getSubscription())?.unsubscribe();
}

/**
 * Приходят ли уведомления этой клиники на самом деле. Включённое человеком чиним: адрес у браузера сменился — сервер узнаёт новый.
 * iPhone подписывает только из нажатия. Сервер не ответил — верим браузеру: выключенным от этого телефон не стал.
 */
export async function stare(p) {
  if (!are() || !p.notif || !allowed()) return false;
  const r = await worker();
  let s = await r.pushManager.getSubscription();
  if (s && !same(s)) { await s.unsubscribe(); s = null; }
  if (!s && !isIos()) s = await subscribe(r);
  if (!s) return false;
  const got = await tell(p, s, true);
  return got.ok ? got.data?.on === true : got.net;
}

/** → пусто или код. Разрешение спрашивается прямо в нажатии: после ожидания iPhone его не покажет. */
async function porneste(p) {
  if (await Notification.requestPermission() !== "granted") return "refuz";
  const r = await worker(), old = await r.pushManager.getSubscription();
  if (old && !same(old)) await old.unsubscribe();
  const got = await tell(p, await subscribe(r), false);
  if (!got.ok || got.data?.on !== true) return got.net ? "net" : "nu";
  await mark(p, 1);
  return "";
}

async function opreste(p) {
  const got = await api("phone/push/off", { phone: p.id });
  if (!got.ok) return got.net ? "net" : "nu";
  await mark(p, 0);
  if (!got.data?.keep) await scoate().catch(() => {});
  return "";
}

/** Экран: выключатель и слова, что приходит. `p` — строка телефона этой клиники. */
export function mount(root, ctx, p) {
  const t = ctx.t, box = h("div", { class: "ntf" });
  let on = false, busy = true, note = "", dead = false, turn = 0;
  root.append(box);
  ctx.head({ title: t["M1/3"], back: ctx.back });

  /** Нажимать незачем: браузер не умеет или человек уже отказал — второй раз не спрашиваем. */
  const blocat = () => !can() || (Notification.permission === "denied" && !on);
  function why() {
    if (!can()) return t[isIos() && !standalone() ? "M15/2" : "M15"];
    if (Notification.permission === "denied") return t[isIos() ? "M16/2" : "M16"];
    return note || (p.notif && !on && !busy ? t.M17 : "");
  }
  function draw() {
    if (dead) return;
    const text = why(), shut = blocat();
    box.replaceChildren(...[h("ul", { class: "menu" }, h("li", {}, h("button", { type: "button", role: "switch", "aria-checked": String(on), "aria-busy": busy && "true", disabled: shut, onclick: press },
      icon("bell", 22), h("span", { class: "m" }, h("b", {}, t.M14), h("small", {}, busy ? "" : t[on ? "M14/2" : "M14/3"])), h("i", { class: "tgl" })))),
    text && warn(shut ? "warn" : "clock", "", text), h("p", { class: "lead" }, t.M18), h("p", { class: "fine" }, t["M18/2"]), h("p", { class: "fine" }, t["M18/3"])].filter(Boolean));
  }
  async function look() {
    const n = ++turn, now = await stare(p).catch(() => false);
    if (dead || n !== turn) return;
    on = now;
    busy = false;
    draw();
  }
  async function press() {
    if (busy || blocat()) return;
    busy = true;
    note = "";
    turn += 1;
    const next = !on, code = await (next ? porneste(p) : opreste(p)).catch((e) => { console.error(e.name); return "nu"; });
    if (dead) return;
    busy = false;
    if (!code) on = next;
    else note = code === "refuz" ? t["M16/3"] : code === "net" ? t.P12 : t.Z13;
    draw();
    box.querySelector("button")?.focus({ preventScroll: true });
  }
  // разрешение меняют в настройках телефона: вернулись — смотрим заново
  const seen = () => { if (!document.hidden && !busy) look(); };
  document.addEventListener("visibilitychange", seen);
  draw();
  look();
  return { close: () => { dead = true; document.removeEventListener("visibilitychange", seen); } };
}
