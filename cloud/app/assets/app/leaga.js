// Подключение телефона кодом с компьютера: обязательство, шесть цифр, «да» на обоих экранах. Ключ клиники закрепляется здесь
// и больше с сервера не берётся. Закрытый ключ телефона до PIN живёт только в памяти: перезагрузка — подключать заново.
const D = document.body.dataset, T = JSON.parse(D.t);
const [db, seal, { h, big, end, btn, screen, api, isIos, standalone, back }] = await Promise.all([import(D.store), import(D.seal), import(D.ui)]);
const POLL_MS = 1500;

const te = new TextEncoder();
/** Части склеиваются с длиной впереди: так же считают программа и её проверки. */
export async function digest(tag, lid, ...parts) {
  const raws = [te.encode(tag), te.encode(lid), ...parts.map((p) => seal.unb64(p, 65))], out = [];
  for (const r of raws) out.push(r.length >> 8, r.length & 255, ...r);
  return new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array(out)));
}
export const promise = async (l) => seal.b64(await digest("DentPilot legare v1", l.lid, l.pk, l.pair.pk, l.nt));
export async function digits(l) {
  const d = await digest("DentPilot cod v1", l.lid, l.pk, l.pair.pk, l.nc, l.nt);
  return String(new DataView(d.buffer).getUint32(0) % 1e6).padStart(6, "0");
}

const call = async (path, body, key) => {
  const r = await api("link/" + path, body, body ? {} : { "X-Link-Key": key });
  return r.ok ? r.data : { code: r.code === "depozit_off" ? "unsure" : r.code };
};
const me = () => ({ lid: link.lid, key: link.key });

let link = null, said = "", timer = 0, ready = null, others = false;

/** Назад есть, только когда есть куда: на телефоне уже подключена другая клиника. */
const home = () => back(() => location.replace(D.home), T["Z14/4"]);
// пока идёт попытка, уйти можно только отказом: он снимает её и на компьютере
const page = (...inner) => screen({ title: T.L1, back: link || !others ? null : home() }, h("main", { class: "pg" }, ...inner));

function ask(err = "", code = "") {
  const inp = h("input", { id: "cod", class: "in", autocomplete: "off", autocapitalize: "characters", spellcheck: "false", maxlength: 20,
    enterkeyhint: "go", value: code, "aria-invalid": err ? "true" : null, "aria-describedby": err ? "err" : null });
  const go = btn(T["L3/2"], null, "", "submit"), form = h("form", { class: "ask" },
    h("label", { class: "f", for: "cod" }, T.L3), inp, err && h("p", { class: "err", id: "err", role: "alert" }, err), go);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (go.disabled) return;
    if (!inp.value.trim()) return inp.focus();
    go.disabled = true;
    go.textContent = T.L16;
    await send(inp.value);
  });
  page(h("p", { class: "lead" }, T.L2), form);
  if (err) inp.focus();
}

const WORDS = { bad_code: "L4", slow_down: "Z15", unsure: "Z12", unsent: "P12" };
async function send(code) {
  const got = await call("start", { code, touch: navigator.maxTouchPoints || 0 });
  if (got.code === "ios_off") return closed();
  if (got.code) return ask(T[WORDS[got.code] || "L4"], code);
  // номер ключа считается из самого ключа: не сошлись — это не ключ клиники
  if (await seal.kidOf(got.pk).catch(() => "") !== got.kid) return refused();
  link = { lid: got.lid, key: got.key, clinic: got.clinic, name: got.name, kid: got.kid, pk: got.pk, until: Date.parse(got.until),
    pair: await seal.newPair(true), nt: seal.newId(), nc: "", yes: false };
  waiting(T.L16, "");
  await poll();
}

/** Один проход: каждый шаг можно повторить, сервер принимает только прежние значения. Опоздавший ответ прежней попытки новую не трогает. */
async function step() {
  const l = link, left = () => link !== l;
  if (!l.sent) {
    const got = await call("key", { lid: l.lid, key: l.key, pk: l.pair.pk, com: await promise(l) });
    if (left() || got.code) return got.code;
    l.sent = true;
  }
  const got = await call(l.lid, null, l.key);
  if (left() || got.code) return got.code;
  if (got.step === "refused") return "refused";
  if (l.nc && got.nc !== l.nc) return "refused";      // число программы сменилось: цифры уже показаны по прежнему
  // ключ закрепляет только человек, сверивший цифры здесь: слово сервера «готово» его не заменяет
  if (got.step === "done") return l.yes && l.nc ? finish(got) : "refused";
  if (got.nc && !l.nc) {
    l.nc = got.nc;
  }
  if (l.nc && got.step === "nonce") {
    const open = await call("open", { lid: l.lid, key: l.key, nt: l.nt });
    if (left() || open.code) return open.code;
  }
  if (l.nc && said === "") got.yes && l.yes ? confirmed() : await compare();
  return "";
}

async function poll() {
  clearTimeout(timer);
  if (!link) return;
  const now = link, code = await step();
  if (link !== now) return;
  if (code === "gone") return over(T.L13, T["L13/2"]);
  if (["refused", "phone_off", "bad_step", "unknown"].includes(code)) return refused();
  if (code !== "done") timer = setTimeout(poll, POLL_MS);
}

async function compare() {
  said = "compare";
  const cod = await digits(link), yes = btn(T["L7/2"], () => answer(true)), no = btn(T.L7, () => answer(false), "w");
  page(h("h2", { tabindex: "-1", id: "h" }, T.L5), h("p", {}, T.L6), h("div", { class: "card clin" }, link.name),
    h("div", { class: "code", role: "text", "aria-label": cod.split("").join(" ") }, cod.slice(0, 3) + " " + cod.slice(3)),
    h("div", { class: "two" }, no, yes), end(h("p", { class: "fine" }, T.L8)));
  document.getElementById("h").focus();
}

async function answer(yes) {
  document.querySelectorAll(".two button").forEach((b) => { b.disabled = true; });
  const who = me();
  link.yes = yes;
  const got = await call("yes", { ...who, yes });
  if (!yes) return refused();
  if (["unsure", "unsent", "slow_down"].includes(got.code)) {
    document.querySelectorAll(".two button").forEach((b) => { b.disabled = false; });
    document.querySelector(".fine").textContent = got.code === "slow_down" ? T.Z15 : T.Z12;
    return;
  }
  if (got.code) return got.code === "gone" ? over(T.L13, T["L13/2"]) : refused();
  confirmed();
}

function confirmed() {
  said = "wait";
  waiting(T.L10, T["L10/2"]);
}

function waiting(title, text) {
  page(big("w", "clock"), h("h2", {}, title), text && h("p", {}, text), end(btn(T.L9, async () => {
    // директор успел подтвердить: отказываться поздно, ближайший опрос закончит подключение
    if (link && (await call("yes", { ...me(), yes: false })).code === "bad_step" && said === "wait") return;
    refused();
  }, "w")));
}

/** Подключён на сервере и в программе. На диск ничего не легло: строку телефона допишет тот, кто заведёт PIN. */
async function finish(got) {
  const p = { id: got.phone, clinic: link.clinic, name: link.name, kid: link.kid, pk: link.pk, pair: link.pair, at: Date.now() };
  link = null;
  page(big("g", "check"), h("h2", { role: "status" }, T.L11), h("p", {}, T["L11/2"]), end(btn(T["L3/2"], () => ready(p))));
  return "done";
}

/** PIN не завёлся: у клиники не должно остаться телефона, которым никто не войдёт. */
export async function failed(p, why = "") {
  await api("phone/off", { phone: p.id });
  why ? over(T.L12, why) : broken();
}

function over(title, text) {
  clearTimeout(timer);
  link = null;
  said = "";
  page(big("r", "x"), h("h2", { role: "alert" }, title), h("p", {}, text), end(btn(T.Z14, () => ask())));
}
const refused = () => over(T.L12, T["L12/2"]);
const closed = () => page(big("w", "clock"), h("p", { class: "lead" }, T.L15));
const broken = () => page(big("r", "x"), h("p", { class: "lead" }, T.L14));

/** `known` — есть ли на телефоне другие клиники; `done(p)` получает подключённый телефон с ключом в памяти. */
export async function start({ known = false, done }) {
  ready = done;
  others = known;
  // второй QR при открытой странице меняет только хвост адреса, сама она не перечитается
  window.addEventListener("hashchange", () => location.reload());
  const code = location.hash.slice(1).replace(/%20/g, " ").slice(0, 20);
  // код из адреса убирается сразу: в истории браузера ему не место
  if (location.hash) history.replaceState(null, "", location.pathname);
  if (isIos() && D.ios !== "1") return closed();
  if (isIos() && !standalone()) return page(h("p", { class: "lead" }, T.L17));
  if (!await db.works(seal.newPair).catch(() => false)) return broken();
  await db.sweep(Date.now()).catch((e) => { console.error(e.name); });
  ask("", code);
  if (code) document.querySelector("form.ask").requestSubmit();
}
