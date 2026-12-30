// Лист «Altă zi»: месяц, из которого выбирают день, и недели полосы вокруг него. Общий у записи, переноса и «Ziua».
const { h, icon, cap, weekday, addDays } = await import(document.body.dataset.ui);

const AHEAD = 120, AROUND = 4;              // дни полосы вперёд; недель по обе стороны от дня, который ещё дальше
const ROWS = 6;                             // высота у месяцев одна: иначе стрелка уходила бы из-под пальца

export const monday = (zi) => addDays(zi, -((new Date(zi).getUTCDay() + 6) % 7));
/** Последний день, который можно выбрать: то же число через год. */
export function capat(today) {
  const an = Number(today.slice(0, 4)) + 1;
  return an + (today.endsWith("-02-29") ? "-02-28" : today.slice(4));
}

/** Недели полосы: {from, to}. `was` — нынешние: пока день среди них, полоса стоит на месте. */
export function fereastra(today, zi, back = 0, was = null) {
  if (was?.today === today && zi >= was.from && zi <= was.to) return was;
  const to = addDays(monday(addDays(today, AHEAD)), 6), w = monday(zi), last = addDays(monday(capat(today)), 6), far = addDays(w, 7 * AROUND + 6);
  return zi <= to ? { today, from: monday(addDays(today, -back)), to } : { today, from: addDays(w, -7 * AROUND), to: far < last ? far : last };
}

/** Без сети о пустоте далёкого дня телефон судить не может: таких дней он не держит. */
export const cinstit = (ctx, zi, x) => (x?.cod === "nu_e" && ctx.departe(zi) ? { cod: "lipsa", body: null } : x);

const luni = (t) => t["N15/4"].split(" "), an = (t, luna) => `${luni(t)[Number(luna.slice(5, 7)) - 1]} ${luna.slice(0, 4)}`;
const sari = (luna, n) => { const m = Number(luna.slice(0, 4)) * 12 + Number(luna.slice(5, 7)) - 1 + n; return `${Math.floor(m / 12)}-${String((m % 12) + 1).padStart(2, "0")}`; };
const ultima = (luna) => Number(addDays(sari(luna, 1) + "-01", -1).slice(8));

/** Строка над полосой: месяц недели, которая на экране, и кнопка листа. → {el, pe(strip, zi)} */
export function antet(t, text, act) {
  const luna = h("h2"), el = h("div", { class: "ur cu" }, luna, "showModal" in h("dialog") && h("button", { type: "button", class: "alta", "aria-haspopup": "dialog", onclick: act }, icon("day", 20), t.N15));
  let was = "";
  // только что выбранный день — его месяц: полоса к нему ещё едет
  const pe = (strip, zi) => {
    const days = zi !== was || !strip.clientWidth ? [] : [...(strip.querySelectorAll(".wk")[Math.round(strip.scrollLeft / strip.clientWidth)]?.querySelectorAll(".d") || [])].map((b) => b.dataset.zi);
    was = zi;
    const name = [text, an(t, days.includes(zi) || !days.length ? zi : days[Math.floor(days.length / 2)])].filter(Boolean).join(" · ");
    if (luna.textContent !== name) luna.textContent = name;
  };
  return { el, pe };
}

/** Открыть лист в `root`. `limite()` — первый и последний день, `inchis(zi)` — закрытый; его берут, только если `oricum`. → закрыть */
export function foaie(ctx, root, { zi, limite, inchis, oricum = false, ales }) {
  const t = ctx.t, [de, la] = limite(), today = ctx.today(), cells = new Map(), clamp = (d) => (d < de ? de : d > la ? la : d);
  const ok = (d) => { const [a, b] = limite(); return d >= a && d <= b && (oricum || !inchis(d)); };
  const name = h("div", { id: "foaie-l", role: "status" }), grid = h("tbody"), side = (n, key) => h("button", { type: "button", class: "sq", "aria-label": t[key], onclick: () => pas(n) }, icon(n < 0 ? "back" : "go", 22));
  const prev = side(-1, "N15/2"), next = side(1, "N15/3");
  const box = h("dialog", { class: "foaie", "aria-labelledby": "foaie-t" }, h("div", { class: "fo" },
    h("div", { class: "fo-h" }, h("h2", { id: "foaie-t" }, t.N15), h("button", { type: "button", class: "sq x", "aria-label": t["Z14/5"], onclick: () => gata() }, icon("x", 24))),
    h("div", { class: "fo-m" }, prev, name, next),
    h("table", { role: "grid", "aria-labelledby": "foaie-l" }, h("thead", {}, h("tr", {}, Array.from({ length: 7 }, (_, i) => { const w = weekday(addDays(monday(today), i)); return h("th", { scope: "col", abbr: w }, cap(w.slice(0, 2))); }))), grid)));
  let luna = "", viu = true;

  function day(d) {
    const off = inchis(d), b = h("button", { type: "button", tabindex: "-1", "data-zi": d, class: [d === zi && "on", d === today && "azi", off && "off"].filter(Boolean).join(" "),
      "aria-disabled": ok(d) ? null : "true", "aria-current": d === today ? "date" : null, "aria-label": `${weekday(d)}, ${Number(d.slice(8))} ${luni(t)[Number(d.slice(5, 7)) - 1]}${off ? ", " + t.D5 : ""}`,
      onclick: () => { if (ok(d)) { gata(); ales(d); } }, onkeydown: (e) => keys(e, d) }, String(Number(d.slice(8))));
    cells.set(d, b);
    return h("td", { "aria-selected": String(d === zi) }, b);
  }
  function turn(to) {
    if (to === luna) return;
    luna = to;
    cells.clear();
    const lead = (new Date(luna + "-01").getUTCDay() + 6) % 7, n = ultima(luna);
    const all = Array.from({ length: ROWS * 7 }, (_, i) => { const k = i - lead + 1, d = `${luna}-${String(k).padStart(2, "0")}`; return k < 1 || k > n ? h("td") : d < de || d > la ? h("td", {}, h("span", {}, String(k))) : day(d); });
    grid.replaceChildren(...Array.from({ length: ROWS }, (_, r) => h("tr", {}, all.slice(r * 7, r * 7 + 7))));
    name.replaceChildren(h("b", {}, cap(an(t, luna))));
    prev.disabled = luna <= de.slice(0, 7);
    next.disabled = luna >= la.slice(0, 7);
  }
  /** Одна кнопка дня в очереди Tab, остальные — стрелками. */
  function aim(d, focus = true) {
    turn(d.slice(0, 7));
    for (const [x, b] of cells) b.setAttribute("tabindex", x === d ? "0" : "-1");
    if (focus) cells.get(d).focus();
  }
  function pas(n) {
    const to = sari(luna, n), a = clamp(to + "-01");
    turn(to);
    // погасшая кнопка теряет фокус: дальше — к дням
    aim([...cells.keys()].find(ok) || a, (n < 0 ? prev : next).disabled);
  }
  function keys(e, d) {
    const col = (new Date(d).getUTCDay() + 6) % 7, step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7, Home: -col, End: 6 - col }[e.key], page = { PageUp: -1, PageDown: 1 }[e.key];
    let to = step !== undefined && addDays(d, step);
    if (page) { const l = sari(luna, page); to = `${l}-${String(Math.min(Number(d.slice(8)), ultima(l))).padStart(2, "0")}`; }
    if (!to) return;
    e.preventDefault();
    // стрелка за предел стоит на месте, а край недели и месяц доводят до предела
    aim(e.key.startsWith("Arrow") && clamp(to) !== to ? d : clamp(to));
  }
  function gata() {
    if (!viu) return;
    viu = false;
    off();
    box.close();
    box.remove();
  }
  box.addEventListener("close", gata);
  box.addEventListener("click", (e) => { if (e.target === box) gata(); });
  root.append(box);
  box.showModal();
  const off = ctx.peste(gata);
  aim(clamp(zi));
  return gata;
}
