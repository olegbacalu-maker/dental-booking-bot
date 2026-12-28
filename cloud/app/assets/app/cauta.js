// Указатель картотеки в памяти телефона и поиск по нему: сети не нужно, на диск ничего не кладётся.

/** Буквы без диакритики и регистра; кириллица остаётся собой. */
export const plain = (s) => String(s ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const digits = (s) => String(s ?? "").replace(/\D/g, "");
const words = (s) => plain(s).split(/[^\p{L}\p{N}]+/u).filter(Boolean);

/** Строка указателя → то, что нужно экрану: пустое приходит как null, один год рождения — числом. */
const card = ([id, c, n, t, dn, nr, arh]) => ({ id, c, n: n ?? "", t: t ?? "", dn: String(dn ?? ""), nr: nr ?? "", arh: !!arh });

/** `prefix` — код страны из карточки клиники: человек набирает номер с нуля, а лежит он с кодом. */
export function index(prefix = "") {
  const rows = new Map();
  const local = (t) => { const d = digits(t); return prefix && d.startsWith(prefix) ? "0" + d.slice(prefix.length) : d; };

  function add(list = [], gone = []) {
    for (const id of gone) rows.delete(id);
    for (const r of list) {
      const w = words(r[2]);
      rows.set(r[0], { r, w, by: w.join(" "), full: digits(r[3]), home: local(r[3]), nr: plain(r[5]).trim() });
    }
  }

  /** 0 — не подходит; больше — ближе к началу списка. */
  function fits(x, ask, typed, number) {
    if (number) {
      if (x.nr === typed) return 4;
      if (number.length > 1 && (x.home.includes(number) || x.full.includes(number))) return 2;
      return x.nr.startsWith(typed) ? 1 : 0;
    }
    if (x.nr && x.nr === typed) return 4;
    if (ask.every((a) => x.w.some((w) => w.startsWith(a)))) return x.w[0].startsWith(ask[0]) ? 3 : 2;
    return ask.every((a) => a.length > 2 && x.w.some((w) => w.includes(a))) ? 1 : 0;
  }

  /** Найденное → {n: сколько всего, rows: первые `most`}. `first` — номера недавних: среди одинаково подходящих они выше. */
  function find(text, { most = 50, first = [] } = {}) {
    const ask = words(text), typed = plain(text).trim(), number = /^[\d\s+()./-]+$/.test(typed) ? digits(typed) : "";
    if (!ask.length) return { n: 0, rows: [] };
    const got = [], place = new Map(first.map((id, i) => [id, i - first.length]));
    for (const x of rows.values()) {
      const f = fits(x, ask, typed, number);
      if (f) got.push([f - (x.r[6] ? 10 : 0), x, place.get(x.r[0]) || 0]);
    }
    got.sort((a, b) => b[0] - a[0] || a[2] - b[2] || (a[1].by < b[1].by ? -1 : a[1].by > b[1].by ? 1 : a[1].r[0] - b[1].r[0]));
    return { n: got.length, rows: got.slice(0, most).map(([, x]) => card(x.r)) };
  }

  return { add, find, get: (id) => (rows.has(id) ? card(rows.get(id).r) : null), size: () => rows.size, clear: () => rows.clear() };
}

/** Где в имени найденное: куски [текст, подсвечен]. Меряется по буквам исходной строки, а не упрощённой. */
export function marks(name, text) {
  const ask = words(text), out = [];
  for (const part of String(name).match(/[\p{L}\p{N}\p{M}]+|[^\p{L}\p{N}\p{M}]+/gu) || []) {
    const w = plain(part), hit = ask.filter((a) => w.startsWith(a)).sort((a, b) => b.length - a.length)[0];
    if (!hit) { out.push([part, false]); continue; }
    let n = 0;
    while (plain(part.slice(0, n)).length < hit.length) n += 1;
    while (/\p{M}/u.test(part[n] || "")) n += 1;
    out.push([part.slice(0, n), true]);
    if (n < part.length) out.push([part.slice(n), false]);
  }
  return out;
}
