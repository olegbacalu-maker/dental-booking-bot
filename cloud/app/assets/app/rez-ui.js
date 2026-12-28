// Общее у страниц телефона брони: разметка только узлами, шапка, запрос к серверу, слова о дне и часе.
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

/** Экран целиком: шапка (назад, заголовок, подпись, кнопки справа) и содержимое. */
export function screen({ title, sub = null, back = null, right = [] }, ...inner) {
  const app = document.getElementById("app");
  app.replaceChildren(h("header", { class: "hd" }, back || h("i", { class: "pad" }), h("div", { class: "t" }, h("h1", {}, title), sub), ...right), ...inner);
  return app;
}

/** Ответ сервера {ok…} или {code}; "unsent" — запрос точно не ушёл, "unsure" — дошёл ли, телефон не знает. */
export async function request(path, body, headers = {}) {
  if (navigator.onLine === false) return { code: "unsent" };
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), WAIT_MS);
  try {
    const r = await fetch(path, { method: body ? "POST" : "GET", cache: "no-store", credentials: "same-origin", signal: stop.signal,
      headers: body ? { "Content-Type": "application/json", ...headers } : headers, body: body ? JSON.stringify(body) : undefined });
    if (r.status >= 500) return { code: "unsure" };
    const got = await r.json();
    return got.ok === true ? got : { code: typeof got.code === "string" ? got.code : "unknown" };
  } catch { return { code: "unsure" }; } finally { clearTimeout(t); }
}

/** iPad называет себя «Macintosh»: его выдаёт касание. */
export const isIos = () => /iPhone|iPad|iPod/.test(navigator.userAgent)
  || (/Macintosh/.test(navigator.userAgent) && (navigator.maxTouchPoints || 0) > 1);
export const standalone = () => navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;

// ---------- день и час ----------

const WEEK = ["duminică", "luni", "marți", "miercuri", "joi", "vineri", "sâmbătă"];
const MONTH = ["ian.", "feb.", "mart.", "apr.", "mai", "iun.", "iul.", "aug.", "sept.", "oct.", "nov.", "dec."];
const DAY = 86400000, pad = (n) => String(n).padStart(2, "0");
const CLOCK = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Chisinau", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

/** День и минуты от полуночи в клинике: телефон в другом поясе видит часы клиники. */
export function local(ms) {
  const p = Object.fromEntries(CLOCK.formatToParts(ms).map((x) => [x.type, x.value]));
  return { zi: `${p.year}-${p.month}-${p.day}`, min: Number(p.hour) * 60 + Number(p.minute) };
}
const utc = (zi) => Date.parse(zi + "T00:00:00Z");
export const addDays = (zi, n) => new Date(utc(zi) + n * DAY).toISOString().slice(0, 10);
export const daysTo = (from, zi) => Math.round((utc(zi) - utc(from)) / DAY);
export const weekday = (zi) => WEEK[new Date(utc(zi)).getUTCDay()];

/** Момент, когда в клинике наступает этот час: пояс подбирается по самим часам, летнее время учтено. */
export function moment(zi, min) {
  const flat = utc(zi) + min * 60000;
  let at = flat;
  for (let i = 0; i < 2; i++) {
    const l = local(at);
    at += flat - (utc(l.zi) + l.min * 60000);
  }
  return at;
}

export const hm = (min) => pad(Math.floor(min / 60)) + ":" + pad(min % 60);
export const span = (min, len) => hm(min) + "–" + hm(min + len);
/** «miercuri 9 dec.» */
export const plain = (zi) => `${weekday(zi)} ${Number(zi.slice(8))} ${MONTH[Number(zi.slice(5, 7)) - 1]}`;
const near = (zi, today) => ["azi", "mâine"][daysTo(today, zi)];
/** «mâine, miercuri 9 dec.» */
export const long = (zi, today) => (near(zi, today) ? near(zi, today) + ", " : "") + plain(zi);
/** «azi», «mâine» или «miercuri 9 dec.» */
export const short = (zi, today) => near(zi, today) || plain(zi);
export const say = (text, v = {}) => text.replace(/\{(\w+)\}/g, (_, k) => v[k]);
export const cap = (s) => s[0].toUpperCase() + s.slice(1);
export const count = (n) => n === 1 ? "o rezervare" : n % 100 >= 1 && n % 100 <= 19 ? n + " rezervări" : n + " de rezervări";
