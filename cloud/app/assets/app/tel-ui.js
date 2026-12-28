// Общее у экранов телефона сотрудника: разметка только узлами, значки, запрос к серверу, слова о дне и часе.
const WAIT_MS = 20000, SVG = "http://www.w3.org/2000/svg", XLINK = "http://www.w3.org/1999/xlink";

// знак U+2060 после дефиса: «s-a» не рвётся в конце строки
const whole = (k) => typeof k === "string" ? k.replace(/(\p{L}-)(?=\p{L})/gu, "$1\u2060") : k;

/** Элемент; null и false среди детей и атрибутов пропускаются, строки становятся текстом. */
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  el.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false && k !== "").map(whole));
  return el;
}

export function icon(name, size = 22) {
  const svg = document.createElementNS(SVG, "svg"), use = document.createElementNS(SVG, "use");
  for (const [k, v] of Object.entries({ class: "ic", width: size, height: size, viewBox: "0 0 24 24", "aria-hidden": "true" })) svg.setAttribute(k, v);
  use.setAttribute("href", "#i-" + name);
  use.setAttributeNS(XLINK, "xlink:href", "#i-" + name);
  svg.append(use);
  return svg;
}

export const btn = (text, act, kind = "", type = "button", pic = "") =>
  h("button", { type, class: ("btn " + kind).trim(), onclick: act }, pic && icon(pic, 20), text);
export const link = (text, href, kind = "", pic = "") => h("a", { class: ("btn " + kind).trim(), href }, pic && icon(pic, 20), text);
export const big = (kind, name) => h("div", { class: "big " + kind }, icon(name, 32));
export const end = (...inner) => h("div", { class: "end" }, ...inner);
/** Жёлтая карточка: заголовок и что делать. */
export const warn = (pic, title, text) => h("div", { class: "wa", role: "status" }, icon(pic, 23), h("div", {}, title && h("b", {}, title), text));

export const back = (act, label) => h("button", { type: "button", class: "b", id: "inapoi", "aria-label": label, onclick: act }, icon("back", 24));

/** Экран целиком: шапка (назад, заголовок, подпись, кнопки справа) и содержимое. */
export function screen({ title, sub = null, back: left = null, right = [] }, ...inner) {
  const app = document.getElementById("app");
  app.replaceChildren(h("header", { class: "hd" }, left || h("i", { class: "pad" }),
    h("div", { class: "t" }, h("h1", {}, title), sub && h("p", {}, sub)), ...right), ...inner.filter(Boolean));
  return app;
}

export const initials = (name) => (String(name).match(/\p{L}[\p{L}\p{M}'’-]*/gu) || []).filter((w) => !/^(dr|as)$/i.test(w)).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
export const tile = (name) => h("span", { class: "ava", "aria-hidden": "true" }, initials(name) || icon("user", 20));

/** Ответ сервера → {ok, data} или {ok: false, code, net, ramase, peste}; `net` — сервер не ответил вовсе. */
export async function request(path, body, headers = {}) {
  if (navigator.onLine === false) return { ok: false, net: true, code: "unsent" };
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), WAIT_MS);
  try {
    const r = await fetch(path, { method: body ? "POST" : "GET", cache: "no-store", credentials: "same-origin", signal: stop.signal,
      headers: body ? { "Content-Type": "application/json", ...headers } : headers, body: body ? JSON.stringify(body) : undefined });
    if (r.status === 204) return { ok: true, code: "", data: null };
    const got = await r.json().catch(() => null);
    if (r.status < 300 && got) return { ok: true, code: "", data: got };
    const code = typeof got?.code === "string" ? got.code : r.status >= 500 ? "depozit_off" : "unknown";
    return { ok: false, net: false, code, ramase: got?.ramase, peste: got?.peste };
  } catch { return { ok: false, net: true, code: "unsure" }; } finally { clearTimeout(t); }
}
export const api = (path, body, headers) => request("/app/api/" + path, body, headers);

/** iPad называет себя «Macintosh»: его выдаёт касание. */
export const isIos = () => /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (/Macintosh/.test(navigator.userAgent) && (navigator.maxTouchPoints || 0) > 1);
export const standalone = () => navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;

// ---------- день и час ----------

const WEEK = ["duminică", "luni", "marți", "miercuri", "joi", "vineri", "sâmbătă"];
const MONTH = ["ian.", "feb.", "mart.", "apr.", "mai", "iun.", "iul.", "aug.", "sept.", "oct.", "nov.", "dec."];
const DAY = 86400000, pad = (n) => String(n).padStart(2, "0");

const clocks = new Map();
const clock = (zone) => {
  if (!clocks.has(zone)) clocks.set(zone, new Intl.DateTimeFormat("en-GB", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23" }));
  return clocks.get(zone);
};
/** День и минуты от полуночи в клинике: телефон в другом поясе видит часы клиники. */
export function local(ms, zone = "Europe/Chisinau") {
  const p = Object.fromEntries(clock(zone).formatToParts(ms).map((x) => [x.type, x.value]));
  return { zi: `${p.year}-${p.month}-${p.day}`, min: Number(p.hour) * 60 + Number(p.minute) };
}
const utc = (zi) => Date.parse(zi + "T00:00:00Z");
export const addDays = (zi, n) => new Date(utc(zi) + n * DAY).toISOString().slice(0, 10);
export const daysTo = (from, zi) => Math.round((utc(zi) - utc(from)) / DAY);
export const weekday = (zi) => WEEK[new Date(utc(zi)).getUTCDay()];
export const hm = (min) => pad(Math.floor(min / 60)) + ":" + pad(min % 60);
/** «miercuri 9 dec.» */
export const plain = (zi) => `${weekday(zi)} ${Number(zi.slice(8))} ${MONTH[Number(zi.slice(5, 7)) - 1]}`;
const near = (zi, today) => ["azi", "mâine"][daysTo(today, zi)];
/** «mâine, miercuri 9 dec.» */
export const long = (zi, today) => (near(zi, today) ? near(zi, today) + ", " : "") + plain(zi);
export const short = (zi, today) => near(zi, today) || plain(zi);
export const say = (text, v = {}) => text.replace(/\{(\w+)\}/g, (_, k) => v[k]);
export const cap = (s) => s[0].toUpperCase() + s.slice(1);
/** Число перед словом: с двадцати румынский ставит «de». */
export const many = (n) => { const s = String(n).replace(/\B(?=(\d{3})+$)/g, "\u00a0"); return n % 100 >= 1 && n % 100 <= 19 || n === 0 ? s : s + " de"; };
/** «+37360000031» → «0600 00 031»: так номер читают и набирают в клинике. */
export function phone(t, prefix = "") {
  const d = String(t || "").replace(/\D/g, "");
  if (!prefix || !d.startsWith(prefix)) return String(t || "");
  const own = "0" + d.slice(prefix.length);
  return own.length === 9 ? `${own.slice(0, 4)} ${own.slice(4, 6)} ${own.slice(6)}` : own;
}
