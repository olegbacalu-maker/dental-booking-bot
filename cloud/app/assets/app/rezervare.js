// «День врача»: занятые часы из снимка, бронь касанием, ответы программы. Всё о дне, часе и враче шифруется здесь;
// ключ клиники — только закреплённый при подключении, присланный сервером не берётся.
const D = document.body.dataset, T = JSON.parse(D.t);
const [db, seal, ui] = await Promise.all([import(D.store), import(D.seal), import(D.ui)]);
const { h, icon, btn, request, say } = ui;

const STEP = 5, LENS = [15, 30, 45, 60, 90], LEN_MAX = 240, AHEAD = 10, ALE_MAX = 50, SNAP_V = 1;
const MIN = 60000, DAY = 86400000, FRESH = 10 * MIN, STALE = DAY, LIVE_FOR = 3 * MIN, WAIT_FOR = 3 * DAY, LOOK_MS = 5 * MIN;
const FAST_MS = 3000, SLOW_MS = 20000, LANDED = 30000;

// ---------- расчёт: часы в пятиминутках от полуночи ----------

/** Свободные промежутки дня не раньше `from`: приёмные часы без занятого. */
export function gaps(day, from) {
  const out = [];
  if (!day) return out;
  const [work, busy] = day;
  for (let i = 0; i < work.length; i += 2) {
    let a = Math.max(work[i], from);
    for (let j = 0; j < busy.length; j += 2) {
      if (busy[j + 1] <= a || busy[j] >= work[i + 1]) continue;
      if (busy[j] > a) out.push([a, busy[j]]);
      a = busy[j + 1];
    }
    if (a < work[i + 1]) out.push([a, work[i + 1]]);
  }
  return out;
}
export const free = (day, from, s, len) => gaps(day, from).some(([a, b]) => s >= a && s + len <= b);

/** Первый час дня; от «сейчас» — с ближайшей четверти, если она влезает. */
export function first(day, from, len) {
  for (const [a, b] of gaps(day, from)) {
    const round = a === from ? Math.ceil(a / 3) * 3 : a;
    if (round + len <= b) return round;
    if (a + len <= b) return a;
  }
  return null;
}

/** Куда встанет блок от касания: четверть часа под пальцем, у края промежутка — вплотную к соседу. */
export function place(day, from, u, len) {
  const gap = gaps(day, from).find(([a, b]) => u >= a && u < b);
  if (!gap || gap[1] - gap[0] < len) return null;
  return Math.min(Math.max(Math.floor(u / 3) * 3, gap[0]), gap[1] - len);
}

// ---------- своя бронь ----------

const OPEN = ["unsure", "unsent", "wait", "lost", "late"], STANDS = ["booked", "moved"];
const start = (r) => ui.moment(r.now ? r.now.zi : r.zi, r.now ? r.now.min : r.min);

/** Что говорят о брони часы клиники: снимок новее ответа — прав он; обрезанный список об отсутствии не говорит. */
export function settle(r, snap) {
  const at = Date.parse(snap.at), row = snap.ale.find((a) => a[0] === r.id);
  if (row && at >= (r.t || 0)) {
    const [, code, day, doc, s, len] = row, zi = ui.addDays(snap.zi0, day), min = s * STEP;
    const said = { booked: "booked", past: "booked", moved: "moved", filled: "filled", freed: "freed", cancelled: "cancelled" }[code];
    if (!said) return r;
    const name = snap.med[doc]?.[1] || "";
    const other = zi !== r.zi || min !== r.min || (name && name !== r.doc);
    return { ...r, st: said, t: at, din: r.st === said ? r.din || r.t : at, now: other ? { zi, min, len: len * STEP, doc: name || r.doc } : null, box: null,
      cancel: ["freed", "cancelled"].includes(said) ? null : r.cancel };
  }
  if (!row && STANDS.includes(r.st) && at > r.t && snap.ale.length < ALE_MAX
      && start(r) >= ui.moment(ui.addDays(ui.local(at).zi, -1), 0)) return { ...r, st: "freed", t: at, cancel: null };
  return r;
}

/** Состояние для экрана на эту минуту. «Не дошло» — только со слов сервера после срока (`dead`): сам телефон этого не знает. */
export function stateOf(r, now) {
  if (r.cancel && STANDS.concat("wait").includes(r.st)) {
    if (r.cancel.st === "wait") return "cancel_wait";
    if (r.cancel.st === "unsure") return "cancel_unsure";
  }
  const over = now >= start(r);
  if (r.st === "wait" && (over || now >= r.at + WAIT_FOR)) return !r.taken && r.dead ? "late" : "lost";
  if (r.st === "wait") return r.taken ? "taken" : "wait";
  if (r.st === "late" && r.taken) return "lost";
  return STANDS.includes(r.st) && over ? "past" : r.st;
}

/** Ответ программы на бронь → что запомнить. */
export function heard(r, body) {
  const t = Date.parse(body.t) || r.at, cod = body.cod;
  if (["booked", "filled", "freed", "cancelled"].includes(cod)) return { ...r, st: cod, t, box: null };
  const alt = (Array.isArray(body.alt) ? body.alt : []).filter((a) => a && /^\d{4}-\d\d-\d\d$/.test(a.zi) && /^\d\d:\d\d$/.test(a.ora)).slice(0, 3)
    .map((a) => ({ zi: a.zi, min: Number(a.ora.slice(0, 2)) * 60 + Number(a.ora.slice(3)) }));
  return { ...r, st: "refused", code: cod === "busy" && !alt.length ? "busy_none" : String(cod), alt, t, box: null };
}

/** Ответ программы на отмену. */
export function heardCancel(r, body) {
  const t = Date.parse(body.t) || r.at;
  if (["cancelled", "freed"].includes(body.cod)) return { ...r, st: "cancelled", t, cancel: null };
  if (body.cod === "cancel_filled" || body.cod === "filled") return { ...r, st: "filled", t, cancel: { st: "refused", code: "cancel_filled" } };
  return { ...r, cancel: { st: "refused", code: String(body.cod) } };
}

// ---------- состояние экрана ----------

const S = { list: [], cur: "", snap: null, recs: [], seen: 0, tel: "", push: false, pushKey: "", sub: false, online: false,
  sel: { med: "", zi: "", len: 45, s: null, mine: false }, upd: false, sent: 0, busy: false, note: "", scroll: true };
let skew = 0, timer = 0, looked = 0, drawn = "", queue = Promise.resolve();
const now = () => Date.now() + skew;
const cur = () => S.list.find((p) => p.id === S.cur) || null;
const pin = () => cur()?.pin || null;
const today = () => ui.local(now()).zi;
const mine = () => S.recs.filter((r) => r.phone === S.cur);
const ended = (r) => now() >= Math.min(start(r), r.at + WAIT_FOR);
/** Записи о бронях меняет одно действие за раз: опрос и отправка идут вперемешку. */
const inTurn = (act) => { const p = queue.then(act); queue = p.catch(() => {}); return p; };

async function save(r) {
  await db.put("rez", r);
  S.recs = [...S.recs.filter((x) => x.id !== r.id), r];
  return r;
}
const rec = (id) => S.recs.find((r) => r.id === id);

const BLOCKED = ["license_off", "rez_off", "rez_limit", "key_changed", "phone_off", "key_lost"];
const RELINK = { key_changed: "T73", phone_off: "T71", key_lost: "T72" };

/** Клиники телефона: сервер называет их и причину, ключи знает только память; чужой номер ключа — «подключить заново». */
export function merge(rows, pins) {
  const got = rows.map((s) => {
    const p = pins.find((x) => x.id === s.id);
    return { id: s.id, clinic: s.clinic, name: s.name, role: s.role, fresh: s.new, pin: p || null,
      why: !p ? "key_lost" : p.kid !== s.kid || p.clinic !== s.clinic ? "key_changed" : s.why };
  });
  const gone = pins.filter((p) => !rows.some((s) => s.clinic === p.clinic))
    .map((p) => ({ id: p.id, clinic: p.clinic, name: p.name, role: p.role || "receptie", fresh: 0, pin: p, why: "phone_off" }));
  return [...got, ...gone];
}

/** Возраст часов: fresh, stale, old_copy или none. */
export function ageOf(snap, at) {
  const old = snap ? at - snap.ok_at : Infinity;
  return old <= FRESH ? "fresh" : old <= STALE ? "stale" : old <= db.KEEP_SNAP ? "old_copy" : "none";
}
const goodSnap = (b) => b.v === SNAP_V && Array.isArray(b.med) && Array.isArray(b.z) && Array.isArray(b.ale) && typeof b.zi0 === "string";

// ---------- сервер ----------

async function sync() {
  const id = S.cur, have = S.snap?.seq ?? -1;
  const got = await request(`/app/api/rez?tel=${encodeURIComponent(id)}&have=${have}`);
  await inTurn(() => absorb(got, id));
}

async function absorb(got, asked) {
  if (got.code && got.code !== "phone_off") { S.online = false; return; }
  S.online = true;
  const pins = await db.all("phones");
  if (got.now) skew = Date.parse(got.now) - Date.now();
  S.list = merge(got.phones || [], pins);
  for (const p of S.list) if (p.pin && p.role !== p.pin.role) await db.put("phones", { ...p.pin, role: p.role });
  if (!cur()) await choose(S.list[0]?.id || "");
  S.pushKey = got.push_key || "";
  const c = got.cur;
  if (!c || c.id !== S.cur || c.id !== asked || !pin()) return;
  Object.assign(S, { tel: c.tel, seen: Date.parse(c.seen) || 0, push: c.push });
  await hours(c.ore);
  S.recs = await db.all("rez");
  await answers(c.items);
  if (S.snap) for (const r of mine()) {
    const next = settle(r, S.snap.body);
    if (JSON.stringify(next) !== JSON.stringify(r)) await save(next);
  }
}

async function hours(ore) {
  if (!ore || cur().why === "key_changed") return;
  const p = pin();
  let snap = S.snap;
  if (ore.ct) {
    const body = await seal.openOre({ me: p.pair, from: p.pk, clinic: p.clinic, phone: p.id, seq: ore.seq, enc: ore.enc, ct: ore.ct }).catch(() => null);
    if (!body || !goodSnap(body)) return;
    snap = { phone: p.id, seq: ore.seq, body };
  }
  if (!snap || snap.seq !== ore.seq) return;
  const ok = Date.parse(ore.ok_at);
  if (ok !== S.snap?.ok_at) S.upd = false;
  S.snap = { ...snap, ok_at: ok };
  await db.put("snaps", S.snap);
}

async function answers(items) {
  const p = pin(), shown = [];
  const open = (i) => seal.openRaspuns({ me: p.pair, from: p.pk, clinic: p.clinic, phone: p.id, id: i.id, enc: i.enc, ct: i.ct }).catch(() => null);
  // забранная без ответа могла встать в журнал: это не исход, и поздний ответ на неё ещё возможен
  const settled = (i) => ["answered", "dropped", "late"].includes(i.st) && !i.taken;
  for (const r of mine()) {
    const i = items.find((x) => x.id === r.id), c = r.cancel?.id && items.find((x) => x.id === r.cancel.id);
    let next = r;
    if (i && OPEN.includes(r.st)) {
      if (i.st === "answered") {
        const body = await open(i);
        next = { ...(body ? heard(r, body) : { ...r, st: "lost", dead: false, box: null }), nou: true };
      } else if (i.taken) next = { ...r, st: "lost", taken: true, dead: true, box: null, nou: r.st !== "lost" || r.nou };
      else if (i.st === "late" || i.st === "dropped") next = { ...r, st: i.st, box: null, nou: r.st !== i.st };
      else next = { ...r, st: "wait", taken: r.taken || i.st === "taken", ...(ended(r) ? { dead: true } : {}) };
    } else if (!i && r.st === "unsure" && Date.now() - r.tried > LANDED) {
      // ответ сервер хранит три дня: позже пустое место уже не значит «не дошло»
      next = Date.now() - r.tried < WAIT_FOR ? { ...r, st: "unsent" } : { ...r, st: "lost", box: null };
    }
    if (c && c.st === "answered") {
      const body = await open(c);
      next = { ...(body ? heardCancel(next, body) : { ...next, cancel: { st: "refused", code: "unknown" } }), nou: true };
    } else if (c && settled(c)) next = { ...next, cancel: { st: "refused", code: "unknown" }, nou: true };
    else if (c) next = { ...next, cancel: { ...next.cancel, st: "wait", box: null } };
    else if (next.cancel?.st === "unsure" && Date.now() - next.cancel.tried > LANDED) next = { ...next, cancel: null };
    if (JSON.stringify(next) !== JSON.stringify(r)) await save(next);
  }
  for (const i of items) if (settled(i)) shown.push(i.id);
  // сервер стирает ответ только после того, как он записан здесь
  if (shown.length) request("/app/api/rez/seen", { ids: shown });
}

async function tick() {
  clearTimeout(timer);
  if (document.visibilityState === "hidden") return;
  if (now() - looked > LOOK_MS && pin()) {
    looked = now();
    S.upd = true;
    draw();
    await request("/app/api/rez/look", { phone: S.cur });
  }
  await sync().catch(() => {});       // сбой записи в память не должен останавливать опрос
  if (now() - looked > SLOW_MS + FAST_MS) S.upd = false;
  draw();
  clearTimeout(timer);
  const quick = now() - S.sent < MIN || S.upd;
  timer = setTimeout(tick, quick ? FAST_MS : SLOW_MS);
}

async function send(r) {
  const got = await request("/app/api/rez", { phone: r.phone, id: r.id, ...r.box });
  await inTurn(async () => {
    const was = rec(r.id) || r;
    if (!["unsure", "unsent"].includes(was.st)) return;      // опрос успел раньше ответа
    if (got.ok) await save({ ...was, st: got.st === "late" || got.st === "dropped" ? got.st : "wait", taken: got.st === "taken" || got.st === "answered", box: null });
    else if (got.code === "unsent" || got.code === "unsure") await save({ ...was, st: was.sure === false ? "unsure" : got.code });
    else await save({ ...was, st: "refused", code: got.code, box: null });
  });
}

async function book(med, zi, min, len) {
  if (S.busy) return;
  const open = mine().find((r) => r.st === "unsure");
  if (open) return go({ v: "rez", id: open.id });       // дошла ли прошлая, неизвестно: вторая дала бы две брони
  S.busy = true;
  draw();
  try {
    const p = pin(), id = seal.newId(), at = now(), doc = S.snap.body.med.find((m) => m[0] === med)[1];
    const body = { v: 1, op: "pune", med, zi, ora: ui.hm(min), min: len, t: new Date(at).toISOString().slice(0, 19) + "Z" };
    const box = await seal.sealRezervare({ to: p.pk, me: p.pair, clinic: p.clinic, phone: p.id, id, body });
    await inTurn(async () => {
      for (const r of mine()) if (r.st === "unsent") { await db.del("rez", r.id); S.recs = S.recs.filter((x) => x.id !== r.id); }
      // номер и шифровка запоминаются до отправки: повтор уйдёт ими же, и бронь будет одна
      await save({ id, phone: p.id, med, doc, zi, min, len, at, start: ui.moment(zi, min), st: "unsure", box, tried: Date.now() });
    });
    await send(rec(id));
    S.sent = now();
    S.sel.s = null;
    S.sel.mine = false;
    S.scroll = true;
    go({ v: "rez", id });
  } catch { S.note = T.T61d; } finally { S.busy = false; }
  draw();
  tick();
}

async function again(r) {
  if (S.busy) return;
  S.busy = true;
  draw();
  try {
    if (r.cancel?.st === "unsure") await sendCancel(r);
    else {
      // после «неизвестно» обрыв без сети ничего нового не говорит: прежняя посылка могла дойти
      const next = await inTurn(() => save({ ...r, sure: r.st === "unsure" ? false : undefined, tried: Date.now() }));
      await send(next);
    }
    S.sent = now();
  } finally { S.busy = false; }
  draw();
  tick();
}

async function sendCancel(r) {
  const got = await request("/app/api/rez", { phone: r.phone, id: r.cancel.id, ...r.cancel.box, anulare: true });
  await inTurn(async () => {
    const was = rec(r.id), c = was.cancel;
    if (!c || c.id !== r.cancel.id || c.st !== "unsure") return;
    if (got.ok) return save({ ...was, cancel: { id: c.id, st: "wait" } });
    if (got.code === "unsure" || (got.code === "unsent" && c.sure === false)) return save({ ...was, cancel: { ...c, sure: false } });
    if (got.code === "unsent") { S.note = T.off_app; return save({ ...was, cancel: null }); }
    return save({ ...was, cancel: { st: "refused", code: got.code } });
  });
}

async function cancel(r) {
  if (S.busy) return;
  S.busy = true;
  S.note = "";
  draw();
  try {
    if (r.st === "wait" && !r.taken) {
      const got = await request("/app/api/rez/drop", { id: r.id });
      if (got.ok) return await inTurn(() => save({ ...rec(r.id), st: "dropped", box: null }));
      if (got.code !== "already_taken") { S.note = got.code === "unsent" ? T.off_app : got.code === "unsure" ? T.T69 : T.T61d; return; }
    }
    const p = pin(), id = seal.newId();
    const body = { v: 1, op: "anuleaza", rez: r.id, t: new Date(now()).toISOString().slice(0, 19) + "Z" };
    const box = await seal.sealRezervare({ to: p.pk, me: p.pair, clinic: p.clinic, phone: p.id, id, body });
    await sendCancel(await inTurn(() => save({ ...rec(r.id), cancel: { id, box, st: "unsure", tried: Date.now() } })));
    S.sent = now();
  } catch { S.note = T.T61d; } finally {
    S.busy = false;
    draw();
    tick();
  }
}

// ---------- уведомления ----------

const canPush = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const pushOn = () => S.push && S.sub && canPush() && Notification.permission === "granted";
const worker = async () => { await navigator.serviceWorker.register(D.sw); return navigator.serviceWorker.ready; };
const same = (s) => { const k = s.options?.applicationServerKey; return !k || seal.b64(new Uint8Array(k)) === S.pushKey; };
const tell = (s, auto) => { const { endpoint, keys } = s.toJSON(); return request("/app/api/phone/push", { endpoint, keys, auto }); };
const subscribe = (r) => r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: seal.unb64(S.pushKey, 65) });

/** Подписка браузера могла смениться или пропасть: сервер узнаёт новый адрес, выключенное само не включается. */
async function pushSync() {
  if (!canPush() || !S.pushKey) return;
  const r = await worker();
  let s = await r.pushManager.getSubscription();
  if (s && !same(s)) { await s.unsubscribe(); s = null; }
  if (!s && S.push && Notification.permission === "granted" && !ui.isIos()) s = await subscribe(r);
  S.sub = !!s && (!S.push || (await tell(s, true)).on === true);
  draw();
}

async function pushStart() {
  // разрешение спрашивается прямо в нажатии: после ожидания iPhone его не покажет
  if (await Notification.requestPermission() !== "granted") { S.note = T[ui.isIos() ? "notif_denied_ios" : "notif_denied_android"]; return draw(); }
  const r = await worker(), old = await r.pushManager.getSubscription();
  if (old && !same(old)) await old.unsubscribe();
  const got = await tell(await subscribe(r), false);
  S.push = S.sub = got.on === true;
  S.note = S.push ? T.notif_on : T.T69;
  draw();
}
const pushFail = () => { S.note = T.notif_none; draw(); };

async function unsub() {
  if (!canPush()) return;
  const r = await navigator.serviceWorker.getRegistration("/");
  await (await r?.pushManager.getSubscription())?.unsubscribe();
}

async function pushStop() {
  const got = await request("/app/api/phone/push/off", {});
  if (got.code) S.note = T.T69;
  else {
    S.push = false;
    // та же подписка браузера может быть нужна кабинету
    if (!got.keep) await unsub();
  }
  draw();
}

async function leave() {
  const id = S.cur, got = await request("/app/api/phone/off", { phone: id });
  if (got.code && got.code !== "phone_off") { S.note = T.T69; return draw(); }
  await db.forget(id);
  if (got.ok && !got.keep) await unsub().catch(() => {});
  location.replace(got.left ? D.rez : "/app");
}

// ---------- окна ----------

function sheet(title, ...inner) {
  const box = h("dialog", { class: "sheet", "aria-label": title }, h("h2", {}, title), ...inner);
  box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
  box.addEventListener("close", () => box.remove());
  document.body.append(box);
  box.showModal();
  return box;
}

function askLen() {
  const all = Array.from({ length: LEN_MAX / STEP }, (_, i) => (i + 1) * STEP);
  const box = sheet(T.T7, h("p", { class: "fine" }, T.T8), h("div", { class: "lens" }, all.map((n) =>
    h("button", { type: "button", class: "ch sq" + (n === S.sel.len ? " on" : ""), "aria-pressed": String(n === S.sel.len), autofocus: n === S.sel.len,
      onclick: () => { box.close(); setLen(n); } }, n))));
}

function askCancel(r) {
  const at = r.now || r;
  const box = sheet(say(T.T81, { zi: ui.long(at.zi, today()), interval: ui.span(at.min, at.len) }),
    btn(T.T80, () => { box.close(); cancel(r); }, "red"), btn(T.T82, () => box.close(), "w"));
}

function menu() {
  const act = (f) => () => { box.close(); f(); };
  const bell = !canPush() || !S.pushKey ? null : pushOn()
    ? [h("p", { class: "fine" }, T.notif_on), btn(T.notif_stop, act(pushStop), "w")]
    : btn(T.notif_btn, act(() => pushStart().catch(pushFail)), "w", "button", "bell");
  const box = sheet(T.P8, bell, h("a", { class: "btn w", href: D.leaga }, T.P9a), btn(T.A10, act(askLeave), "r"));
}

function askLeave() {
  const box = sheet(T.A11, btn(T.A10, () => { box.close(); leave(); }, "red"), btn(T.L9, () => box.close(), "w"));
}

// ---------- экраны ----------

let view = history.state?.v ? history.state : { v: "zi" };
/** Экран — в истории, а не в адресе: кнопка «назад» телефона работает, а в адрес ничего не попадает. */
function go(next) {
  history.pushState(next, "");
  shift(next);
}
function shift(next) {
  view = next;
  S.note = "";
  drawn = "";
  draw();
  window.scrollTo(0, 0);
  document.querySelector("#titlu")?.focus();
}
const back = () => h("button", { type: "button", class: "b", id: "inapoi", "aria-label": "Înapoi", onclick: () => (history.state?.v && history.length > 1 ? history.back() : shift({ v: "zi" })) },
  icon("back", 24));

function clinics() {
  if (S.list.length < 2) return h("p", {}, cur()?.name || "");
  const pick = h("select", { id: "clinica", class: "cl", "aria-label": T.T19 }, S.list.map((p) =>
    h("option", { value: p.id, selected: p.id === S.cur }, p.name + (p.fresh && p.id !== S.cur ? " •" : ""))));
  pick.addEventListener("change", async () => {
    await inTurn(() => choose(pick.value));
    shift({ v: "zi" });
    looked = 0;
    tick();
  });
  return pick;
}

async function choose(id) {
  S.cur = id;
  Object.assign(S, { snap: null, seen: 0, tel: "", push: false, scroll: true, recs: await db.all("rez") });
  S.sel = { ...S.sel, med: "", zi: "", s: null, mine: false };
  if (!id) return;
  S.snap = await db.get("snaps", id) || null;
  await db.put("meta", { k: "clinica", v: id });
}

const telHref = () => { const n = (S.tel || S.snap?.body.tel || "").replace(/[^\d+]/g, ""); return n ? "tel:" + n : ""; };
const callBtn = (kind = "w") => telHref() && h("a", { class: "btn " + kind, href: telHref() }, icon("call", 20), T.T42);
const note = () => h("p", { class: "nota" + (S.note ? "" : " gol"), role: "status" }, S.note);

function head(title, home) {
  const fresh = mine().some((r) => r.nou);
  const list = h("button", { type: "button", class: "b" + (fresh ? " nou" : ""), id: "lista", "aria-label": T.T4, onclick: () => go({ v: "lista" }) }, icon("list", 24));
  const dots = h("button", { type: "button", class: "b", id: "meniu", "aria-label": T.P8, onclick: menu }, icon("dots", 24));
  const cab = D.cont && h("a", { class: "b", href: D.cont, "aria-label": "Înapoi" }, icon("back", 24));
  return { title, sub: clinics(), back: home ? cab || null : back(), right: [view.v !== "lista" && list, home && pin() && dots] };
}

/** Почему бронировать нельзя: слова зависят от того, чей телефон. */
function reason(code) {
  const boss = cur()?.role === "director";
  const key = { past_hour: "T53", closed: "T54", no_doctor: "T55", no_right: "T60", old_program: "T61", bad_dur: "T61a", slow_down: "T61c", ios_off: "T61e",
    rez_off: boss ? "A9b" : "A9", license_off: boss ? "T56" : "A8", readonly: boss ? "T56" : "A8", rez_limit: boss ? "T59" : "A9a", ...RELINK }[code];
  if (code === "too_many_holds") {
    const n = mine().filter((r) => ["booked", "moved", "cancel_wait"].includes(stateOf(r, now()))).length;
    return say(T.T61b, { n: ui.count(Math.max(n, 20)) });
  }
  return T[key || "T61d"];
}
const boss = (code) => ["license_off", "readonly"].includes(code) && cur()?.role === "director";

function blocked(why) {
  const re = RELINK[why];
  return h("main", { class: "pg" }, h("div", { class: "big r" }, icon("x", 32)), h("h2", { id: "titlu", tabindex: "-1" }, re ? T.T70 : T.T52), h("p", {}, reason(why)), note(),
    h("div", { class: "end" }, re && h("a", { class: "btn", href: D.leaga }, T.T74), boss(why) && h("a", { class: "btn", href: "/cont" }, T.T57), callBtn()));
}

// ---------- день ----------

const plan = () => {
  const b = S.snap.body, from0 = ui.daysTo(b.zi0, today()), doc = b.med.findIndex((m) => m[0] === S.sel.med);
  return { b, doc, days: b.z[doc] || [], from0, i: ui.daysTo(b.zi0, S.sel.zi) };
};
/** С какой пятиминутки день ещё можно бронировать: прошедших часов сегодняшнего дня снимок не помечает. */
const since = (zi) => { const d = ui.daysTo(today(), zi); return d > 0 ? 0 : d < 0 ? Infinity : Math.floor(ui.local(now()).min / STEP) + 1; };

/** Ближайший час у врача за 10 дней, начиная с выбранного дня. */
function nearest(p, skip) {
  const len = S.sel.len / STEP, end = Math.min(p.from0 + AHEAD, p.days.length), at = Math.max(p.i, p.from0), order = [];
  for (let i = at; i < end; i++) order.push(i);
  for (let i = p.from0; i < Math.min(at, end); i++) order.push(i);
  for (const i of order) {
    const zi = ui.addDays(p.b.zi0, i), s = skip && i === p.i ? null : first(p.days[i], since(zi), len);
    if (s !== null) return { zi, s };
  }
  return null;
}

function select() {
  const { sel } = S, b = S.snap.body;
  if (!b.med.some((m) => m[0] === sel.med)) Object.assign(sel, { med: b.med[0]?.[0] || "", s: null, mine: false });
  if (!sel.zi || ui.daysTo(today(), sel.zi) < 0) {
    sel.zi = today();
    const got = nearest(plan());
    if (got) sel.zi = got.zi;
    sel.s = null;
    sel.mine = false;
  }
  const p = plan(), day = p.days[p.i] || 0, from = since(sel.zi), len = sel.len / STEP;
  if (sel.s !== null && !free(day, from, sel.s, len)) sel.s = null;
  // час, выбранный пальцем и занятый новым снимком, сам на другой не прыгает: кнопка стояла бы уже под чужим часом
  if (sel.s === null && !sel.mine) sel.s = first(day, from, len);
  return { ...p, day, from, len };
}

function set(change) {
  Object.assign(S.sel, change);
  S.note = "";
  draw();
}
const setLen = (len) => { S.scroll = true; set({ len, mine: false, s: keep(len) }); };
/** При смене длительности час остаётся, если влезает. */
function keep(len) {
  const p = plan();
  return S.sel.s !== null && free(p.days[p.i], since(S.sel.zi), S.sel.s, len / STEP) ? S.sel.s : null;
}

function chips(p) {
  const { sel } = S;
  const docs = h("div", { class: "rowx", id: "medici", role: "group" }, p.b.med.map(([key, name]) => h("button", { type: "button", class: "ch" + (key === sel.med ? " on" : ""),
    id: "m-" + key, "aria-pressed": String(key === sel.med), onclick: () => { S.scroll = true; set({ med: key, s: null, mine: false }); } }, name)));
  const days = h("div", { class: "days", id: "zile", role: "group" }, p.days.slice(p.from0).map((d, n) => {
    const zi = ui.addDays(p.b.zi0, p.from0 + n), on = zi === sel.zi;
    return h("button", { type: "button", class: "dy" + (on ? " on" : "") + (d ? "" : " off"), id: "z-" + n, "aria-pressed": String(on), "aria-label": ui.long(zi, today()),
      onclick: () => { S.scroll = true; set({ zi, s: null, mine: false }); } }, h("span", {}, n ? ui.cap(ui.weekday(zi).slice(0, 2)) : T.T5), h("b", {}, Number(zi.slice(8))));
  }));
  const other = !LENS.includes(sel.len);
  const lens = h("div", { class: "rowx", role: "group", "aria-label": T.T6 }, h("span", { class: "lab" }, T.T6),
    LENS.map((n) => h("button", { type: "button", id: "d-" + n, class: "ch sq" + (n === sel.len ? " on" : ""), "aria-pressed": String(n === sel.len), "aria-label": n + " min",
      onclick: () => setLen(n) }, n === sel.len ? n + " min" : n)),
    h("button", { type: "button", id: "d-alta", class: "ch sq" + (other ? " on" : ""), "aria-label": other ? `${T.T7}: ${sel.len} min` : T.T7, onclick: askLen },
      other ? sel.len + " min" : icon("dots", 18)));
  return [p.b.med.length > 1 && docs, days, lens];
}

function when(ms) {
  const l = ui.local(ms);
  return { zi: ui.short(l.zi, today()), ora: ui.hm(l.min) };
}

function update(age) {
  const at = when(S.snap.ok_at), old = ui.local(S.snap.ok_at).zi !== today();
  return h("div", { class: "upd" }, icon("refresh", 14), h("span", { role: "status" }, S.upd ? T.T11 : say(old ? T.T10 : T.T9, at)), h("i", { class: "k" }), h("span", {}, T.T12));
}

function grid(p) {
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16 || 1, PX = 5.34 * rem;
  if (!p.day) {
    const shut = p.b.z.every((days) => !days[p.i]);
    return h("div", { class: "grid gol", id: "grila" }, h("p", {}, shut ? T.T23 : T.T24));
  }
  const [work, busy] = p.day, a = Math.floor(work[0] / 12) * 12, z = Math.ceil(work.at(-1) / 12) * 12, { sel } = S;
  const put = (el, s, e) => { el.style.top = (s - a) * PX + "px"; el.style.height = (e - s) * PX + "px"; return el; };
  const inner = h("div", { class: "in" });
  inner.style.height = (z - a) * PX + "px";
  // вне приёма и уже прошедшее — фоном: нажать можно, блок туда не встанет
  const shut = [[a, work[0]], ...work.slice(1, -1).reduce((o, v, i, w) => (i % 2 ? o : [...o, [v, w[i + 1]]]), []), [work.at(-1), z], [a, Math.min(p.from, z)]];
  for (const [s, e] of shut) if (e > s) inner.append(put(h("div", { class: "nu" }), s, e));
  for (let u = a; u <= z; u += 6) {
    const line = h("div", { class: u % 12 ? "gl" : "gl h" }, u % 12 === 0 && h("em", {}, ui.hm(u * STEP)));
    line.style.top = (u - a) * PX + "px";
    inner.append(line);
  }
  for (let i = 0; i < busy.length; i += 2) {
    const px = (busy[i + 1] - busy[i]) * PX, tall = px >= 17 * rem;
    inner.append(put(h("div", { class: "bz" + (px >= 30 * rem ? " lat" : ""), "data-s": busy[i], "data-e": busy[i + 1] }, tall && h("span", {}, `${T.T12} · ${ui.span(busy[i] * STEP, (busy[i + 1] - busy[i]) * STEP)}`)), busy[i], busy[i + 1]));
  }
  if (sel.s !== null) inner.append(put(h("div", { class: "pick" + (sel.len < 20 ? " mic" : ""), id: "bloc", role: "slider", tabindex: "0", "aria-label": T.T17, "aria-orientation": "vertical",
    "aria-valuemin": a * STEP, "aria-valuemax": z * STEP, "aria-valuenow": sel.s * STEP, "aria-valuetext": ui.span(sel.s * STEP, sel.len), onkeydown: (e) => key(e, p) },
  icon("check", sel.len < 20 ? 13 : 18), h("span", {}, ui.span(sel.s * STEP, sel.len)), h("small", {}, sel.len + " min")), sel.s, sel.s + p.len));
  inner.addEventListener("click", (e) => {
    const s = place(p.day, p.from, a + Math.floor((e.clientY - inner.getBoundingClientRect().top) / PX), p.len);
    if (s !== null) set({ s, mine: true });
  });
  const box = h("div", { class: "grid", id: "grila" }, inner);
  box.addEventListener("scroll", () => above(box, a, PX), { passive: true });
  return Object.assign(box, { settle() {
    if (S.scroll && sel.s !== null) box.scrollTop = Math.max(0, (sel.s - a - 12) * PX);
    above(box, a, PX);
  } });
}

/** Начало занятого ушло за верх экрана — подпись говорит, до какого часа занято. */
function above(box, a, PX) {
  for (const el of box.querySelectorAll(".bz")) {
    const s = Number(el.dataset.s), e = Number(el.dataset.e), hid = (s - a) * PX < box.scrollTop - 4, text = el.firstChild;
    if (text) text.textContent = hid ? say(T.T13, { ora: ui.hm(e * STEP) }) : `${T.T12} · ${ui.span(s * STEP, (e - s) * STEP)}`;
  }
}

function key(e, p) {
  const to = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1, PageUp: -12, PageDown: 12 }[e.key];
  if (!to) return;
  e.preventDefault();
  const dir = Math.sign(to);
  for (let s = S.sel.s + to; s >= 0 && s < 288; s += dir) if (free(p.day, p.from, s, p.len)) { S.scroll = true; return set({ s, mine: true }); }
}

const sum = (zi, min, len, doc) => h("div", { class: "x" }, h("b", {}, ui.long(zi, today()) + " · ", h("span", { class: "nb" }, ui.span(min, len))),
  h("span", { class: "doc" }, h("i", {}, doc), h("span", { class: "nb" }, `\u00a0· ${len} min`)));

function panel(p, why) {
  const { sel } = S, min = sel.s * STEP;
  if (["old_program", "ios_off"].includes(why)) return h("div", { class: "go" }, h("p", { class: "spun" }, reason(why)), callBtn());
  if (sel.s !== null) {
    const move = (d, text, label) => h("button", { type: "button", class: "st", id: d < 0 ? "minus" : "plus", "aria-label": label, disabled: !free(p.day, p.from, sel.s + d, p.len),
      onclick: () => set({ s: sel.s + d, mine: true }) }, text);
    const doc = p.b.med[p.doc][1];
    return h("div", { class: "go" }, h("div", { class: "sum" }, sum(sel.zi, min, sel.len, doc), move(-1, "–5", T.T14), move(1, "+5", T["T14/"])),
      h("button", { type: "button", class: "btn", id: "rezerva", disabled: S.busy, onclick: () => book(sel.med, sel.zi, min, sel.len) }, S.busy ? T.T18 : T.T17));
  }
  const full = p.day && first(p.day, p.from, p.len) === null, next = nearest(p, full);
  return h("div", { class: "go" }, full && h("p", { class: "spun" }, say(T.T20, { min: sel.len })),
    next ? btn(say(T.T21, { zi: ui.plain(next.zi), ora: ui.hm(next.s * STEP) }), () => { S.scroll = true; set({ ...next, mine: false }); }, "w")
      : h("p", { class: "spun" }, say(T.T22, { min: sel.len })));
}

function dayView() {
  const c = cur(), top = head(T.T1, true);
  if (BLOCKED.includes(c.why)) return [top, blocked(c.why)];
  const age = ageOf(S.snap, now()), late = S.snap && ui.daysTo(S.snap.body.zi0, today()) >= (S.snap.body.z[0]?.length || 0);
  if (age === "none" || late || !S.snap.body.med.length) return [top, h("main", { class: "pg" }, h("div", { class: "big w" }, icon("clock", 32)),
    h("p", { class: "lead", role: "status" }, S.upd || !S.online ? T.T11 : T.T26), note(), h("div", { class: "end" }, callBtn()))];
  const p = select(), at = when(S.snap.ok_at);
  return [top, h("main", { class: "zi" }, chips(p), update(age), age !== "fresh" && h("p", { class: "band" }, say(T.T25, at)), grid(p), S.note && note(), panel(p, c.why))];
}

// ---------- бронь ----------

const card = (r) => { const at = r.now || r; return h("div", { class: "card dt" }, sum(at.zi, at.min, at.len, at.doc)); };
const pushAsk = () => canPush() && S.pushKey && !pushOn() && !(ui.isIos() && !ui.standalone())
  && h("p", { class: "fine" }, T.T37a + " ", h("button", { type: "button", class: "lk", onclick: () => pushStart().catch(pushFail) }, T.notif_btn));

function steps(r) {
  const live = now() - S.seen < LIVE_FOR, li = (kind, pic, title, small) => h("li", {}, h("span", { class: "o " + kind }, pic && icon(pic, 15)), h("div", { class: kind ? "" : "q" }, title, small && h("small", {}, small)));
  const sent = when(r.at), seen = S.seen ? when(S.seen) : null;
  return h("div", { class: "card" }, h("ul", { class: "sp" }, li("d", "check", T.T33, `${sent.zi}, ${sent.ora}`),
    r.taken || live ? li("n", "clock", h("b", {}, T.T34)) : li("n", "clock", h("b", {}, T.T35), seen && say(T["T35/"], seen)),
    li("", "", T.T36, T[pushOn() ? "T36/" : "T37/"])));
}

const again3 = (r) => h("div", {}, h("h3", {}, say(T.T47, { min: r.len })), r.alt.map((a) => h("div", { class: "op" }, h("div", {}, h("b", {}, ui.span(a.min, r.len)), h("span", {}, ui.long(a.zi, today()))),
  h("button", { type: "button", class: "btn", disabled: S.busy, "aria-label": `${T.T48} ${ui.span(a.min, r.len)}, ${ui.long(a.zi, today())}`, onclick: () => book(r.med, a.zi, a.min, r.len) }, T.T48))));

/** Программа забрала посылку, а к сроку ответа на сервере всё нет. */
const mute = (r, st) => st === "lost" && r.taken && r.dead;

/** Экран одной брони по состоянию: [знак, заголовок, текст, середина, кнопки]. */
function told(r) {
  const st = stateOf(r, now()), other = btn(T.T43, () => toDay(r), "w"), stop = btn(T.T80, () => askCancel(r), "r"), at = r.now || r;
  const no = r.cancel?.st === "refused" && r.cancel.code !== "cancel_filled" && h("p", { class: "band" }, h("b", {}, T.T88), " " + T["T88/"]);
  if (st === "wait" || st === "taken") {
    const end = when(Math.min(start(r), r.at + WAIT_FOR));
    return ["w", "clock", T.T31, [h("b", {}, T.T32), " " + T["T32/"]], [card(r), steps(r), h("p", { class: "fine" }, say(T.T38, end)), pushAsk()], [callBtn(), stop]];
  }
  if (st === "booked") return ["g", "check", T.T39, say(T.T40, when(r.din || r.t)), [no, card(r), h("div", { class: "card warn" }, icon("user"), h("p", {}, h("b", {}, T.T41), " " + T["T41/"])), pushAsk()],
    [callBtn(""), other, stop, h("p", { class: "fine" }, T.T44)]];
  if (st === "moved") return ["m", "clock", T["T93/moved"], say(T.T97, { zi: ui.long(at.zi, today()), interval: ui.span(at.min, at.len), medic: at.doc }), [no, card(r)], [callBtn(), stop]];
  if (st === "past") return ["m", "clock", T.T39, "", [card(r)], [other]];
  if (st === "filled") return ["g", "check", T["T93/filled"], r.cancel ? T.T87 : T.T95, [card(r)], [callBtn(), other]];
  if (st === "freed") return ["m", "x", T["T93/freed"], T.T96, [card(r)], [callBtn(), other]];
  if (st === "cancelled" || st === "dropped") return ["m", "x", T.T83, T[st === "dropped" ? "T84" : "T85"], [card(r)], [other]];
  if (st === "cancel_wait") return ["w", "clock", T.T86, T["T86/"], [card(r)], [callBtn()]];
  if (st === "late") return ["r", "x", T.T62, T.T63, [card(r)], [callBtn(), other]];
  if (st === "lost") return ["w", "clock", mute(r, st) ? T.T35 : T.T66, mute(r, st) ? T.T66a : "", [card(r)], [callBtn()]];
  const retry = h("button", { type: "button", class: "btn", id: "repeta", disabled: S.busy, onclick: () => again(r) }, S.busy ? T.T18 : T.T68);
  if (st === "unsure" || st === "cancel_unsure") return ["w", "clock", T.T66, T.T67, [card(r)], [retry, callBtn()]];
  if (st === "unsent") return ["r", "x", T.T64, T.T65, [card(r)], [retry, other]];
  if (r.code === "busy" || r.code === "busy_none") return ["r", "x", T.T45, [say(T.T46, { zi: ui.cap(ui.long(r.zi, today())), interval: ui.span(r.min, r.len), medic: r.doc }) + " ", h("b", {}, T["T46/"]),
    r.alt.length ? " " + T["T46//"] : ""], [r.alt.length ? again3(r) : h("p", {}, say(T.T50, { min: r.len }))],
  [!r.alt.length && callBtn(), btn(T.T51, () => toDay(r), "w"), r.alt.length > 0 && h("p", { class: "fine" }, T.T49)]];
  if (RELINK[r.code]) return ["r", "x", T.T70, reason(r.code), [card(r)], [h("a", { class: "btn", href: D.leaga }, T.T74), callBtn()]];
  return ["r", "x", T.T52, reason(r.code), [card(r)], [boss(r.code) && h("a", { class: "btn", href: "/cont" }, T.T57), callBtn(), other]];
}

function toDay(r) {
  if (S.snap?.body.med.some((m) => m[0] === r.med)) Object.assign(S.sel, { med: r.med, len: r.len });
  const zi = ui.daysTo(today(), r.zi) >= 0 ? r.zi : "";
  Object.assign(S.sel, { zi, s: null, mine: false });
  S.scroll = true;
  go({ v: "zi" });
}

function rezView(r) {
  const [kind, pic, title, text, mid, end] = told(r);
  return [head(T.T30), h("main", { class: "pg sus" }, h("div", { class: "corp", id: "corp" }, h("div", { class: "big " + kind }, icon(pic, 32)), h("h2", { id: "titlu", tabindex: "-1", role: "status" }, title), text && h("p", {}, text), mid), note(),
    h("div", { class: "end" }, end))];
}

// ---------- список ----------

const TAG = { wait: ["w", "T93/wait"], taken: ["w", "T93/wait"], booked: ["g", "T39"], past: ["g", "T39"], cancel_wait: ["g", "T39"], cancel_unsure: ["g", "T39"], refused: ["r", "T93/refused"],
  late: ["r", "T62"], lost: ["w", "T66"], unsure: ["w", "T66"], unsent: ["r", "T64"], cancelled: ["", "T83"], dropped: ["", "T83"], moved: ["", "T93/moved"], freed: ["", "T93/freed"], filled: ["g", "T93/filled"] };

function row(r) {
  const st = stateOf(r, now()), [kind, word] = mute(r, st) ? ["w", "T35"] : TAG[st], gone = ["freed", "cancelled", "dropped", "moved"].includes(st), at = st === "moved" ? r : r.now || r, n = r.now || r;
  const more = { filled: T.T95, freed: T.T96, cancel_wait: T.T86, moved: say(T.T97, { zi: ui.long(n.zi, today()), interval: ui.span(n.min, n.len), medic: n.doc }) }[st];
  return h("button", { type: "button", class: "rz" + (now() >= start(r) ? " old" : ""), id: "r-" + r.id, onclick: () => go({ v: "rez", id: r.id }) }, h("span", { class: "a" }, ui.long(at.zi, today()), h("span", { class: "tg " + kind }, T[word])),
    h("span", { class: "b" }, h(gone ? "s" : "span", { class: "nb" }, ui.span(at.min, at.len)), h("span", { class: "d" }, " · " + at.doc)), more && h("span", { class: "n" }, more));
}

function listView() {
  const all = mine().sort((a, b) => start(a) - start(b)), next = all.filter((r) => start(r) > now()), past = all.filter((r) => start(r) <= now()).reverse();
  const group = (word, rows) => rows.length > 0 && h("section", {}, h("h2", { class: "gh" }, word), rows.map(row));
  return [head(T.T4), h("main", { class: "lst", id: "corp" }, all.length ? [group(T.T91, next), group(T.T92, past)] : h("p", { class: "lead gol" }, T.T94))];
}

// ---------- показ ----------

function draw() {
  if (!cur()) return;
  const shown = view.v === "rez" ? rec(view.id) : null;
  if (view.v === "rez" && !shown) view = { v: "zi" };
  // перерисовка обрывает прокрутку и касание: экран собирается заново, только когда на нём что-то изменилось
  const sig = JSON.stringify([view, S.list.map((p) => ({ ...p, pin: !!p.pin })), S.cur, S.snap && [S.snap.seq, S.snap.ok_at], S.recs, S.sel, Math.floor(now() / (STEP * MIN)), S.upd, S.online, S.busy, S.note, pushOn(), S.tel, S.pushKey,
    view.v === "rez" && [S.seen, now() - S.seen < LIVE_FOR]]);
  if (sig === drawn) return;
  const kept = ["grila", "corp", "zile", "medici"].map((id) => [id, document.getElementById(id)]).filter(([, el]) => el).map(([id, el]) => [id, el.scrollTop, el.scrollLeft]);
  const focus = document.activeElement?.id, same = drawn !== "";
  const [top, ...inner] = view.v === "rez" ? rezView(shown) : view.v === "lista" ? listView() : dayView();
  ui.screen(top, ...inner);
  if (same) for (const [id, y, x] of kept) { const el = document.getElementById(id); if (el) { el.scrollTop = y; el.scrollLeft = x; } }
  if (!same) S.scroll = true;
  document.getElementById("grila")?.settle?.();
  if (S.scroll) for (const el of document.querySelectorAll("#zile .on, #medici .on")) {
    const box = el.parentElement;
    box.scrollLeft = el.offsetLeft - box.offsetLeft - (box.clientWidth - el.offsetWidth) / 2;
  }
  if (document.getElementById("grila")) S.scroll = false;
  if (same && focus) document.getElementById(focus)?.focus({ preventScroll: true });
  drawn = sig;
  read(shown);
}

/** Исход показан — точка у списка гаснет. */
function read(r) {
  const rows = view.v === "lista" ? mine().filter((x) => x.nou) : r?.nou ? [r] : [];
  if (rows.length) inTurn(async () => { for (const x of rows) await save({ ...rec(x.id), nou: false }); }).then(draw);
}

async function begin() {
  if (!crypto.subtle || !await db.works(seal.newPair).catch(() => false)) return;     // слова об этом уже на странице
  await db.sweep(Date.now());
  const pins = await db.all("phones"), asked = location.hash.slice(1);
  if (location.hash) history.replaceState(null, "", location.pathname);
  S.list = pins.map((p) => ({ id: p.id, clinic: p.clinic, name: p.name, role: p.role || "receptie", fresh: 0, pin: p, why: "" }));
  const last = asked || (await db.get("meta", "clinica"))?.v, known = (id) => S.list.some((p) => p.id === id);
  if (S.list.length) await choose(known(last) ? last : S.list[0].id);
  draw();
  await sync();
  // уведомление о брони клинику не называет: открывается та, где есть новый ответ
  const other = !asked && !cur()?.fresh && S.list.find((p) => p.fresh);
  if (other) { await inTurn(() => choose(other.id)); await sync(); }
  if (!S.list.length) return S.online ? location.replace(D.leaga) : ui.screen({ title: T.T1 }, h("main", { class: "pg" }, h("p", { class: "lead" }, T.off_app), btn(T.T68, () => location.reload())));
  draw();
  window.addEventListener("popstate", () => shift(history.state?.v ? history.state : { v: "zi" }));
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") tick(); });
  tick();
  pushSync().catch(() => {});
}
await begin();
