// День клиники тремя видами («Listă», «Medic», «Grilă») и карточка визита. Правки — поручениями из `scrie.js`.
const { h, icon, link, warn, btn, tile, local, hm, plain, short, cap, say, many, addDays, weekday, phone } = await import(document.body.dataset.ui);
const { withMine } = await import(document.body.dataset.liber);
const { monday, capat, fereastra, cinstit, antet, foaie } = await import(document.body.dataset.luna);

const LATE_AFTER = 5;                       // то же число, что LATE_AFTER_MIN в flow.ts программы
const LEAST = 15;                           // просвет короче — не окно
const FOLD_FROM = 4;                        // меньше визитов сворачивать незачем
const BACK = 31;                            // столько дней назад отдаёт программа
const HOUR = 48, COLORS = 10, SHOWN = 27;   // точек в часе; цветов врачей; минут, которые занимает самый короткий блок сетки
const LABEL = 25;                           // окно ниже — слово в него не влезает
const TICK = 15000, SLOWLY = 20, CONTROL = "~control";   // шаг часов экрана; через сколько шагов снова спросить после отказа сервера
const SOON = ["se_pregateste", "lipsa", "neprimit"], PICKING = 30000;   // день ещё едет; сколько не трогаем открытый список врачей
const ACTIVE = ["confirmed", "waiting", "arrived"], CLOSED = ["done", "noshow"];
const ANSWERS = ["ok", "noanswer", "cant"], GRACE = 5 * 60000;    // сколько верим своему ответу программы, пока карточка дня прежняя
const VIEWS = [["lista", "list", "D2"], ["medic", "doc", "D2/2"], ["grila", "grid", "D2/3"]];

// ---------- правила дня: без экрана ----------

/** «Întârzie»: `now` — минута дня клиники или null, если день не сегодняшний. */
export const late = (v, now) => now !== null && !v.tip && v.st === "confirmed" && now - v.m >= LATE_AFTER;

/** Часы врача: окна в минутах, [] — не работает, null — не знаем: прошлого программа не называет. */
export function hours(orar, day, today) {
  if (!orar || day < today) return null;
  return orar.ex?.[day] ?? orar.s?.[(new Date(day).getUTCDay() + 6) % 7] ?? null;
}

/** Свободные окна [начало, конец] по кабинетам врача: занят один — другой ещё свободен; заметка и бронь держат врача целиком. */
export function free(viz, wins, cab, from = 0) {
  const own = cab?.length ? cab : [""], out = [];
  for (const id of own) {
    const busy = viz.filter((v) => ACTIVE.includes(v.st) && (v.tip || (v.cab !== CONTROL && (own.includes(v.cab) ? v.cab : own[0]) === id)))
      .map((v) => [v.m, v.m + v.d]).sort((a, b) => a[0] - b[0]);
    for (const [a, b] of wins || []) {
      let at = Math.max(a, from);
      for (const [x, y] of [...busy, [b, b]]) {
        const end = Math.min(x, b);
        if (end - at >= LEAST) out.push([at, end]);
        at = Math.max(at, y);
      }
    }
  }
  out.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
  return out.filter(([a, b], i) => !out.slice(0, i).some(([x, y]) => x <= a && b <= y));
}

/** Дорожки сетки: наложившиеся визиты встают рядом, ни один не прячется под другим. → Map(визит, [дорожка, сколько их]) */
export function lanes(viz) {
  const out = new Map();
  let group = [], ends = [], till = -1;
  const close = () => { for (const [v, i] of group) out.set(v, [i, ends.length]); group = []; ends = []; };
  for (const v of [...viz].sort((a, b) => byTime({ v: a }, { v: b }))) {
    const end = v.m + Math.max(v.d, SHOWN);
    if (v.m >= till) close();
    let i = ends.findIndex((x) => x <= v.m);
    if (i < 0) i = ends.length;
    ends[i] = end;
    till = Math.max(group.length ? till : 0, end);
    group.push([v, i]);
  }
  close();
  return out;
}

/** Сколько минут закрывают окна вместе: общий час двух кабинетов врача — один. */
const span = (wins) => { let sum = 0, at = 0; for (const [a, b] of wins) { sum += Math.max(0, b - Math.max(a, at)); at = Math.max(at, b); } return sum; };
const byTime = (a, b) => a.v.m - b.v.m || (a.v.id < b.v.id ? -1 : a.v.id > b.v.id ? 1 : 0);
/** «Ion Vasile Schiță» → «I. V. Schiță»: колонка сетки уже имени. */
const brief = (name) => { const w = name.split(/\s+/).filter(Boolean), last = w.pop() || ""; return [...w.map((x) => x[0] + "."), last].join(" "); };
/** Недели и месяцы — календарные: в первых числах неделя бывает больше месяца. */
export function perioade(zile, today) {
  const from = { azi: today, sapt: monday(today), luna: today.slice(0, 8) + "01" };
  return Object.fromEntries(Object.entries(from).map(([k, zi]) => {
    const all = zile.filter(([d]) => d >= zi && d <= today).map(([, n]) => n), known = all.filter((n) => n !== null);
    return [k, { total: known.length ? known.reduce((a, b) => a + b, 0) : null, lipsa: all.length - known.length }];
  }));
}
const money = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+$)/g, "\u00a0");

// ---------- общее у дня и визита ----------

const mins = (t, n) => say(t.D3.split(" · ")[1], { n });
/** Свободное окно: дольше часа — часами. */
export const liber = (t, n) => (n <= 60 ? say(t.D3, { n }) : say(t[n % 60 ? "D3/3" : "D3/2"], { h: Math.floor(n / 60), n: n % 60 }));
const visits = (t, n) => (n === 1 ? t.D20 : say(t["F9/4"], { n: many(n) }));
const title = (t, v) => (v.tip ? t[v.tip === "rez" ? "D11/2" : "D11"] : v.p?.n || "—");

/** Состояние визита → [вид, слово]; незнакомое — без слова: кода программы человек не видит. Своё неотвеченное (`v.por`) — вместо состояния. */
function state(t, v, now) {
  if (v.por) return ["astept", v.por];
  if (v.tip) return ["", ""];
  if (late(v, now)) return ["late", t["st/late"]];
  const k = v.st === "confirmed" && t["st/" + v.ap?.r] ? v.ap.r : v.st;
  return [k, t["st/" + k] || ""];
}
/** «programată» в дне не пишем: так стоит каждая запись. */
const pill = ([k, word], always = false) => word && (always || k !== "confirmed") && h("span", { class: "pl " + k }, word);

/** Кому звонить: визит ещё только записан и человек в нём есть. */
export const deSunat = (v) => v.st === "confirmed" && !v.tip && !v.nou && !!v.p;
/** Порядок обзвона, как в программе: «не может» — первым, потом кому не звонили; отмеченные — ниже, подтверждённые — последними. */
export const rang = (r) => (r === "cant" ? 0 : r === "ok" ? 3 : r === "noanswer" ? 2 : 1);

/** К какому дню вернуть из визита, без единого слова о пациенте; у копии после замка своя память. */
const left = new WeakMap(), came = new WeakSet();
/** Кому звонили только что: пока идёт звонок, приложение запирается, а ответ ждёт нажатия. Живёт в памяти, без имени и номера. */
let apel = null;
const APEL = 15 * 60000;

// ---------- день ----------

export function mount(root, ctx) {
  const t = ctx.t, days = new Map(), asked = new Map(), told = new Map(), failed = new Set(), sunday = new Map();
  // день, названный другим экраном, важнее оставленного; вернулись к нему «Назад» — встаём, где стояли
  const called = ctx.arg?.zi && !came.has(ctx.arg);
  let was = called ? { day: ctx.arg.zi, med: ctx.arg.med, pick: ctx.arg.med } : left.get(ctx.find) || null;
  if (called) came.add(ctx.arg);
  left.delete(ctx.find);
  let today = ctx.today(), day = was?.day || today, minute = -1, dead = false, bani = null, baniN = 0, drawn = false, soon = 0;
  let pick = was?.pick || "", med = was?.med || "", open = new Set(was?.open), x = was?.x || 0, picking = 0, beat = 0, suna = !!was?.suna, called1 = "", busyCall = false, callErr = "";
  if (!called && !was && apel && Date.now() - apel.at < APEL && apel.la === ctx.loc) { day = apel.day; suna = true; called1 = apel.k; }
  apel = null;
  let view = VIEWS.some(([k]) => k === ctx.tine("vedere")) ? ctx.tine("vedere") : "lista";
  const strip = h("div", { class: "wks" }), box = h("div", { class: "ziua", "aria-busy": "true" }), sus = antet(t, "", alta);
  let weeks1 = null, inchide = null;
  root.append(sus.el, strip, box);

  const clock = () => local(Date.now(), ctx.clinic?.fus).min;
  const keys = () => ctx.me.drept.filter((k) => k.startsWith("zi:")).map((k) => k.slice(3));

  /** Врачи этого телефона: сперва те, у кого сегодня приём или записи, порядок — программы. */
  function doctors(now) {
    const c = ctx.clinic, mine = new Set(keys()), list = (c?.med || []).map((m, i) => ({ ...m, i })).filter((m) => mine.delete(m.id));
    for (const id of mine) list.push({ id, nume: "", scurt: "", i: 0, activ: true });
    const all = list.map((m) => {
      const got = days.get(m.id), card = got?.body?.viz || [], own = ctx.sent.inZi({ zi: day, med: m.id, viz: card, n: got?.body?.h?.n || 0 });
      const rows = [...card.map((v) => { const x = own.semne(v)[0]; return { v: x ? { ...v, por: ctx.vorba(x.s) } : v, m }; }),
        ...own.noi.map(({ o, s, m: at, d }) => ({ v: { m: at, d, id: o.id, por: ctx.vorba(s), nou: true, st: "confirmed", sn: o.vezi.sn, p: { n: o.vezi.n } }, m }))].sort(byTime), live = rows.filter(({ v }) => v.st !== "cancelled");
      const wins = hours(c?.orar?.[m.id], day, today);
      return { ...m, cod: got ? got.cod : null, wins, rows: live, off: rows.filter(({ v }) => v.st === "cancelled"), n: live.filter(({ v }) => !v.tip && !v.nou).length,
        // не приехавший день свободным не назовём
        free: !got || (!got.body && got.cod !== "nu_e") ? [] : free(withMine(card, own.noi, m.cab), wins, m.cab, now === null ? 0 : Math.ceil(now / 5) * 5) };
    });
    const on = (d) => d.rows.length || d.off.length || d.wins?.length || (d.cod && d.cod !== "nu_e") || (!d.wins && d.activ !== false);
    const some = all.filter(on), whole1 = [...some, ...all.filter((d) => !on(d) && d.activ !== false)];
    // не работает никто — день всё равно чей-то: сказать об этом надо словом, а не пустым экраном
    return { on: some.length ? some : whole1, all: whole1 };
  }

  // ---------- чтение ----------

  /** Прочесть день врачей; ответ на прежний вопрос не затирает ответа на новый. */
  async function read(ids) {
    const at = day;
    await Promise.all(ids.map(async (id) => {
      const n = (asked.get(id) || 0) + 1;
      asked.set(id, n);
      const got = cinstit(ctx, at, await ctx.card("zi", at, id).catch(() => null));
      if (dead || asked.get(id) !== n) return;
      told.set(id, n);
      if (!got) return void failed.add(id);
      failed.delete(id);
      const old = days.get(id);
      days.set(id, got);
      if (!old || old.cod !== got.cod || old.body?.h?.n !== got.body?.h?.n || !got.body?.h) later();
    }));
  }
  async function readBani() {
    if (!ctx.me.drept.includes("bani")) return;
    const zi = ctx.today(), n = ++baniN, got = await ctx.bani([monday(zi), zi.slice(0, 8) + "01"].sort()[0], zi).catch(() => null);
    if (dead || !got || n !== baniN) return;
    bani = perioade(got, zi);
    later();
  }
  /** Список врачей открыт под пальцем: перерисовка закрыла бы его. */
  const busy = () => Date.now() - picking < PICKING;
  const whole = () => keys().every((id) => days.has(id));
  /** Ответы врачей приходят россыпью: рисуем раз, когда пришли все, а кто задержался — дорисовываем. */
  function later() {
    clearTimeout(soon);
    if (busy()) soon = setTimeout(later, 1000);
    else if (whole()) draw();
    else soon = setTimeout(draw, drawn ? 60 : 250);
  }
  function openDay(next) {
    day = next;
    days.clear();
    failed.clear();
    was = null;
    drawn = false;
    if (![...strip.querySelectorAll(".d")].some((b) => b.dataset.zi === day)) drawStrip();
    draw();
    read(keys());
  }
  /** Здесь открывают и закрытый день: в нём бывают визиты. */
  function alta() {
    inchide = foaie(ctx, root, { zi: day, limite: () => [addDays(ctx.today(), -BACK), capat(ctx.today())], inchis: shutOn, oricum: true, ales: (zi) => { if (zi !== day) openDay(zi); markDay(true); } });
  }

  // ---------- полоса дней ----------

  const shutOn = (zi) => keys().length > 0 && keys().every((id) => hours(ctx.clinic?.orar?.[id], zi, today)?.length === 0);
  /** Воскресенье в полосе: клиника работает, есть визит или это сегодня. */
  const sundayOn = (zi) => zi === today || zi === day || sunday.get(zi) || keys().some((id) => hours(ctx.clinic?.orar?.[id], zi, today)?.length > 0);
  function week(w) {
    const list = Array.from({ length: 7 }, (_, i) => addDays(w, i)).filter((zi, i) => i < 6 || sundayOn(zi));
    return h("div", { class: "wk n" + list.length, "data-w": w }, list.map((zi) => h("button", { type: "button", "data-zi": zi,
      class: ["d", zi === today && "azi", shutOn(zi) && "inchis"].filter(Boolean).join(" "), disabled: zi > capat(today), "aria-label": plain(zi), "aria-pressed": String(zi === day),
      onclick: () => { if (zi !== day) openDay(zi); } }, h("span", {}, cap(weekday(zi).slice(0, 2))), h("b", {}, String(Number(zi.slice(8)))))));
  }
  function drawStrip() {
    const weeks = [];
    weeks1 = fereastra(today, day, BACK, weeks1);
    for (let w = weeks1.from; w <= weeks1.to; w = addDays(w, 7)) weeks.push(week(w));
    strip.replaceChildren(...weeks);
    markDay(true);
    askSunday(monday(day));
  }
  /** О визитах воскресенья спрашиваем только у недели на экране: у далёкой карточка едет с сервера. */
  async function askSunday(w) {
    const zi = addDays(w, 6);
    if (sunday.has(zi) || sundayOn(zi)) return;
    sunday.set(zi, false);
    const got = await Promise.all(keys().map((id) => ctx.card("zi", zi, id).catch(() => null)));
    if (dead) return;
    // «не приехал» — день у программы есть; «ещё готовится» — спросим снова
    if (got.some((x) => !x || x.cod === "se_pregateste")) return void sunday.delete(zi);
    if (!got.some((x) => (x.body ? x.body.viz.length > 0 : ["neprimit", "lipsa"].includes(x.cod)))) return;
    sunday.set(zi, true);
    [...strip.querySelectorAll(".wk")].find((el) => el.dataset.w === w)?.replaceWith(week(w));
  }
  function onStrip() {
    const el = strip.querySelectorAll(".wk")[Math.round(strip.scrollLeft / (strip.clientWidth || 1))];
    if (el) askSunday(el.dataset.w);
    sus.pe(strip, day);
  }
  function markDay(scroll = false) {
    for (const b of strip.querySelectorAll(".d")) {
      const on = b.dataset.zi === day;
      b.setAttribute("aria-pressed", String(on));
      if (on && scroll) strip.scrollLeft = b.parentElement.offsetLeft - strip.offsetLeft;
    }
    sus.pe(strip, day);
  }

  // ---------- куски ----------

  const keep = () => left.set(ctx.find, { day: day === today ? "" : day, pick, med, suna, open: [...open], x, top: root.scrollTop });
  const see = ({ v, m }) => {
    keep();
    if (v.nou) ctx.go("asteapta", { id: v.id }); else ctx.go("vizita", { zi: day, med: m.id, id: v.id, c: v.c, p: v.p?.id });
  };
  /** Запись в это окно; в прошлое программа не запишет, а чего она не понимает, того не предлагаем. */
  const book = (at, m) => (day >= today && ctx.poate() && m.activ !== false ? () => { keep(); ctx.go("scrie", { zi: day, med: m.id, m: at }); } : null);
  const key = ({ v, m }) => `${m.id}.${v.id}`;
  const color = (m) => "c" + (m.i % COLORS);
  const under = (v) => (v.tip ? v.nota : v.sn) || "";

  /** Строка списка. С врачом — где врачей много; у одного врача на этом месте длительность. */
  function row(it, now, many1) {
    const { v, m } = it, st = state(t, v, now), kind = v.nou ? " por" : CLOSED.includes(v.st) || v.st === "cancelled" ? " old" : v.st === "arrived" ? " now" : "";
    return h("button", { type: "button", class: "rx" + kind, "data-v": key(it), onclick: () => see(it) },
      h("span", { class: "h" }, hm(v.m), !many1 && h("small", {}, mins(t, v.d))), many1 && h("i", { class: "c " + color(m) }),
      h("span", { class: "m" }, h("b", {}, title(t, v)), h("small", {}, [many1 && m.scurt, under(v)].filter(Boolean).join(" · "))), pill(st));
  }
  /** Свободное окно: кнопкой, если в него можно записать. */
  const slot = (act, attrs, ...kids) => (act ? h("button", { type: "button", "aria-label": `${t.N1}, ${attrs.at}`, ...attrs, at: null, onclick: act }, kids) : h("div", { ...attrs, at: null }, kids));
  const gap = ([a, b], m) => { const act = book(a, m); return slot(act, { class: "rx gap", at: hm(a) }, h("span", { class: "h" }, hm(a)), h("span", { class: "m" }, liber(t, b - a)), act && icon("plus", 22)); };
  const gaps = (list) => list.length > 0 && h("div", { class: "fr2" }, list.map(([[a, b], m]) => slot(book(a, m), { at: `${hm(a)}, ${m.nume}` }, h("b", {}, hm(a)), " ", h("span", {}, liber(t, b - a)), h("small", {}, m.scurt))));
  function fold(name, text, inner) {
    const el = h("details", { class: "fold" }, h("summary", {}, h("span", {}, text), icon("go", 20)), h("div", {}, inner));
    el.open = open.has(name);
    el.addEventListener("toggle", () => { if (el.open) open.add(name); else open.delete(name); });
    return el;
  }
  const cancelled = (docs, now) => { const list = docs.flatMap((d) => d.off).sort(byTime); return list.length > 0 && fold("off", say(t.D19, { n: list.length }), list.map((it) => row(it, now, docs.length > 1))); };

  /** Чего о дне не знаем — своим словом у каждой причины; «записей нет» говорим, только когда ответили все. */
  function notices(docs) {
    const by = new Map();
    for (const d of docs) if (d.cod && d.cod !== "nu_e") by.set(d.cod, [...(by.get(d.cod) || []), d]);
    const out = [...by].map(([cod, list]) => {
      const el = warn("clock", list.length < docs.length ? list.map((d) => d.scurt || d.nume).filter(Boolean).join(", ") : "", ctx.word(cod, "zi"));
      if (cod === "noua") el.append(btn(t["Z10/2"], () => location.reload(), "w"));
      return el;
    });
    if (out.length || !docs.length || docs.some((d) => d.cod === null || d.rows.length)) return out;
    const off = docs.every((d) => d.wins?.length === 0), text = !off ? t.D4 : docs.length > 1 ? t.D6 : cap(t.D5);
    return [h("div", { class: "card gol", role: "status" }, h("p", {}, text))];
  }

  // ---------- виды ----------

  /** День одного врача: визиты и окна по часам. */
  function oneDay(d, now) {
    const list = [...d.rows.map((it) => [it.v.m, 1, row(it, now, false)]), ...d.free.map((f) => [f[0], 0, gap(f, d)])].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    return [...notices([d]), ...list.map((r) => r[2]), cancelled([d], now)];
  }

  function listAll(docs, now) {
    const all = docs.flatMap((d) => d.rows).sort(byTime), windows = docs.flatMap((d) => d.free.map((f) => [f, d])).sort((a, b) => a[0][0] - b[0][0] || a[1].i - b[1].i);
    if (now === null) return [...notices(docs), ...all.map((it) => row(it, now, true)), gaps(windows), cancelled(docs, now)];
    const gone = ({ v }) => CLOSED.includes(v.st) || (v.tip && v.m + v.d <= now), here = ({ v }) => v.st === "arrived" && !v.tip;
    const past = all.filter(gone), cab = all.filter((it) => !gone(it) && here(it)), next = all.filter((it) => !gone(it) && !here(it));
    // далёкое — с полного часа не раньше чем через час: в 10:20 это 12:00
    let edge = Math.ceil((now + 60) / 60) * 60;
    const count = (list) => list.filter(({ v }) => !v.tip).length;
    if (count(next.filter(({ v }) => v.m >= edge)) < FOLD_FROM) edge = Infinity;
    const near = next.filter(({ v }) => v.m < edge), far = next.filter(({ v }) => v.m >= edge);
    const fin = past.filter(({ v }) => v.st === "done").length, no = past.filter(({ v }) => v.st === "noshow").length;
    const sum = [fin && (fin === 1 ? t["D7/3"] : say(t["D7/2"], { n: many(fin) })), no && (no === 1 ? t["D7/5"] : say(t["D7/4"], { n: many(no) }))].filter(Boolean).join(", ");
    return [...notices(docs), past.length > 0 && fold("past", [t["D7/6"], sum].filter(Boolean).join(" · "), past.map((it) => row(it, now, true))),
      ...cab.map((it) => row(it, now, true)), near.length > 0 && past.length + cab.length > 0 && h("h2", { class: "ur" }, t["D8/2"]), ...near.map((it) => row(it, now, true)),
      gaps(windows.filter(([f]) => f[0] < edge)),
      far.length > 0 && fold("far", say(t.D8, { ora: hm(edge), n: many(count(far)) }), [...far.map((it) => row(it, now, true)), gaps(windows.filter(([f]) => f[0] >= edge))]),
      cancelled(docs, now)];
  }

  function chips(docs) {
    const groups = [...new Set(docs.map((d) => d.gr).filter(Boolean))], one = (id, text, dot) => h("button", { type: "button", "data-k": "p" + id, "aria-pressed": String(pick === id),
      onclick: () => { pick = id; if (id && !id.startsWith("gr:")) med = id; draw(); } }, dot && h("i", { class: dot }), text);
    return docs.length > 1 && h("div", { class: "flt" }, one("", t["D2/4"]), groups.length > 1 && groups.map((g) => one("gr:" + g, g)), docs.map((d) => one(d.id, d.scurt || d.nume, color(d))));
  }

  function medic(list, now) {
    const i = Math.max(0, list.findIndex((d) => d.id === med)), d = list[i], to = (n) => list[(n + list.length) % list.length];
    if (!d) return [];
    med = d.id;
    const set = (id) => { med = id; draw(); }, side = (n, cls) => h("button", { type: "button", class: "b " + cls, "data-k": cls, "aria-label": to(i + n).nume, onclick: () => set(to(i + n).id) }, icon("back", 24));
    const fin = d.rows.filter(({ v }) => v.st === "done").length, off = d.wins?.length === 0;
    const sel = h("select", { "aria-label": t["D2/2"], "data-k": "sel", onpointerdown: () => { picking = Date.now(); }, onblur: () => { picking = 0; }, onchange: (e) => { picking = 0; set(e.target.value); } }, list.map((m) => h("option", { value: m.id, selected: m.id === d.id }, m.nume)));
    const sub = d.cod === null ? "" : [d.n > 0 && visits(t, d.n), fin > 0 && (fin === 1 ? t["D7/3"] : say(t["D7/2"], { n: many(fin) })), off && d.n > 0 && t.D5].filter(Boolean).join(" · ");
    const at = list.length > 7 ? h("p", { class: "pp" }, say(t["D2/5"], { n: i + 1, m: list.length })) : h("p", { class: "pp", "aria-hidden": "true" }, list.map((_, k) => h("i", { class: k === i && "on" })));
    return [list.length > 1 && h("div", { class: "dsw" }, side(-1, "inapoi"), h("div", { class: "m" }, h("b", {}, d.nume, icon("go", 16)), h("small", {}, sub), sel), side(1, "inainte")), list.length > 1 && at, ...oneDay(d, now)];
  }

  function grid(docs, now) {
    const all = docs.flatMap((d) => d.rows.map(({ v }) => v)), wins = docs.flatMap((d) => d.wins || []);
    const from = Math.floor(Math.min(...all.map((v) => v.m), ...wins.map((w) => w[0]), 9 * 60 + (all.length + wins.length ? 1440 : 0)) / 60);
    const to = Math.min(24, Math.ceil(Math.max(...all.map((v) => v.m + Math.max(v.d, SHOWN)), ...wins.map((w) => w[1]), all.length + wins.length ? 0 : 18 * 60) / 60));
    const px = (m) => (m - from * 60) * HOUR / 60, put = (el, a, b) => { el.style.top = px(a) + "px"; el.style.height = Math.max(px(b) - px(a) - 2, 0) + "px"; return el; };
    const cell = (it, [lane, of]) => {
      const { v, m } = it, [kind, word] = state(t, v, now), small = v.d < 40, name = v.tip ? title(t, v) : brief(title(t, v));
      const el = put(h("button", { type: "button", class: `gv ${v.tip ? "tip" : kind}`, "data-v": key(it), "aria-label": [hm(v.m), title(t, v), under(v), word, m.nume].filter(Boolean).join(", "), onclick: () => see(it) },
        h("b", {}, h("span", {}, name), v.st === "noshow" && small && icon("noshow", 14)), !small && h("small", {}, v.st === "noshow" ? word : under(v))), v.m, v.m + Math.max(v.d, SHOWN));
      if (of > 1) { el.style.left = `calc(${100 * lane / of}% + 1px)`; el.style.right = `calc(${100 * (of - 1 - lane) / of}% + 1px)`; }
      return el;
    };
    const col = (d) => {
      const at = lanes(d.rows.map(({ v }) => v)), shut = [];
      if (d.wins) { let a = from * 60; for (const [x1, y1] of [...d.wins, [to * 60, to * 60]]) { if (x1 > a) shut.push(put(h("i", { class: "nu" }), a, x1 + 2.5)); a = Math.max(a, y1); } }
      return h("div", { class: "gc " + color(d), "data-m": d.id }, shut, d.free.map(([a, b]) => put(slot(book(a, d), { class: "gl", at: `${hm(a)}, ${d.nume}` }, b - a >= LABEL && h("small", {}, t.D3.split(" · ")[0])), a, b)), d.rows.map((it) => cell(it, at.get(it.v))));
    };
    const cols = docs.map(col), high = (to - from) * HOUR, body = h("div", { class: "gb", tabindex: "0", role: "group", "aria-label": t["D2/3"] },
      h("div", { class: "hh" }, Array.from({ length: to - from }, (_, i) => h("span", {}, now !== null && now - (from + i) * 60 > -10 && now - (from + i) * 60 < 37 ? "" : (from + i) + ":00")), now !== null && now >= from * 60 && now < to * 60 && nowAt(h("em", {}, hm(now)))), cols);
    function nowAt(el) { el.style.top = px(now) + "px"; return el; }
    if (now !== null && now >= from * 60 && now < to * 60) for (const c of cols) c.append(nowAt(h("u")));
    for (const c of cols) c.style.height = high + "px";
    const heads = h("div", { class: "gh" }, h("i"), docs.map((d) => h("button", { type: "button", class: color(d), "data-k": "g" + d.id, "aria-label": d.nume, onclick: () => { med = d.id; show("medic"); } },
      h("b", {}, d.scurt || d.nume), d.wins?.length === 0 && h("small", {}, t.D5))));
    body.addEventListener("scroll", () => { heads.scrollLeft = x = body.scrollLeft; });
    const el = h("div", { class: "grila n" + Math.min(docs.length, 3) }, heads, body);
    el.ready = (fresh) => {
      // три врача на экране: четвёртого и дальше подкручиваем, чтобы колонка выбранного была видна
      const i = docs.findIndex((d) => d.id === (pick || med));
      if (fresh) x = i > 2 ? cols[i].offsetLeft - cols[0].offsetLeft : 0;
      heads.scrollLeft = body.scrollLeft = x;
      if (fresh && now !== null) root.scrollTop = Math.max(0, el.offsetTop - root.offsetTop + px(now) - root.clientHeight / 2);
    };
    return [...notices(docs), el, cancelled(docs, now)];
  }

  /** Деньги: сегодня, с понедельника, с первого числа. Дня нет на телефоне — неполная сумма так и названа. */
  function casa() {
    const { azi, sapt, luna } = bani || {}, part = (x) => x && x.total !== null && x.lipsa > 0, days = (n) => (n === 1 ? t["D21/7"] : say(t["D21/8"], { n: many(n) }));
    const one = (x, text) => h("div", {}, h("b", {}, x && x.total !== null ? money(x.total) : "—"), h("small", {}, text));
    const same = part(sapt) && part(luna) && sapt.lipsa === luna.lipsa;
    const notes = same ? [[t["D21/6"], sapt]] : [[t["D21/4"], sapt], [t["D21/5"], luna]].filter(([, x]) => part(x));
    return h("section", { class: "bn" }, h("h2", {}, [t["D16/3"], ctx.clinic?.valuta].filter(Boolean).join(", ")),
      h("div", { class: "c3" }, one(azi, t.D21), one(sapt, t["D21/2"]), one(luna, t["D21/3"])), notes.map(([text, x]) => h("p", {}, `${text}: ${days(x.lipsa)}.`)));
  }

  /** Директору сверху — цифры дня и чем занят каждый врач. Не ответил хоть один врач — вместо неверной суммы прочерк. */
  function director(docs, now) {
    const sure = docs.every((d) => d.cod === "" || d.cod === "nu_e"), all = docs.flatMap((d) => d.rows).map(({ v }) => v).filter((v) => !v.tip && !v.nou), n = (st) => all.filter((v) => v.st === st).length;
    const spare = docs.every((d) => d.wins) && Math.floor(docs.reduce((s, d) => s + span(d.free), 0) / 30) / 2;
    const no = n("noshow");
    const box1 = (value, text) => h("div", {}, h("b", {}, value), h("small", {}, text)), or = (ok, value) => (ok ? value : "—");
    const tiles = h("div", { class: "tls" },
      box1(or(sure, String(all.length)), sure && all.length === 1 ? t["D16/5"] : t.D16),
      box1(or(sure && spare !== false, String(spare).replace(".", ",")), sure && spare === 1 ? t["D16/6"] : t["D16/2"]),
      box1(or(sure, String(no)), sure && no === 1 ? t["D16/7"] : t["D16/4"]));
    const ends = docs.flatMap((d) => [...(d.wins || []), ...d.rows.map(({ v }) => [v.m, v.m + v.d])]), a = Math.min(...ends.map((e) => e[0])), b = Math.max(...ends.map((e) => e[1]));
    const bar = (d) => {
      const el = h("div", { class: "bar", "aria-hidden": "true" }), part = (tag, m, len) => { const e = h(tag); e.style.left = 100 * (m - a) / (b - a) + "%"; if (len) e.style.width = 100 * len / (b - a) + "%"; el.append(e); };
      for (const { v } of d.rows) if (v.st !== "noshow") part("i", v.m, v.d);
      if (now >= a && now <= b) part("u", now, 0);
      return el;
    };
    const [who, spareTo] = t.D17.split(" · "), doing = (d) => {
      const cab = d.rows.find(({ v }) => v.st === "arrived" && !v.tip), gap1 = d.free.find((f) => f[0] - now < 5);
      if (cab) return [say(who, { pacient: cab.v.p?.n || "—" }), cab.v.sn].filter(Boolean).join(" · ");
      return d.wins?.length === 0 ? cap(t.D5) : gap1 ? who.split("{")[0] + say(spareTo, { ora: hm(gap1[1]) }) : "";
    };
    const cards = docs.map((d) => h("button", { type: "button", class: "dc", "data-k": "d" + d.id, onclick: () => { med = d.id; show("medic"); } },
      h("span", { class: "r" }, h("b", {}, d.nume), h("small", {}, d.n > 0 && visits(t, d.n))), b > a && bar(d), h("small", {}, doing(d))));
    return [tiles, casa(), ...(docs.length < 2 ? [] : docs.length > FOLD_FROM ? [fold("med", `${t["D2/2"]} · ${docs.length}`, cards)] : cards)];
  }

  // ---------- кому звонить ----------

  /** Обзванивает стойка: врачу список не нужен, а прошедший день обзванивать поздно. */
  const calls = () => !ctx.me.med && ctx.me.drept.includes("cont") && day >= today;
  /** Свой ответ по визиту: ждёт программу или исполнен, а карточка дня ещё прежняя. */
  const answered = ({ v, m }) => ctx.sent.lista().find(({ o, s, astept }) => o.op === "suna" && o.ob.viz.id === v.id && o.ob.viz.c === v.c
    && (astept || (s.k === "intrat" && o.at + GRACE > Date.now() && !((days.get(m.id)?.body?.h?.n || 0) > o.r.n))));
  /** Отменён, перенесён или отмечен с этого телефона: звонить уже незачем, хотя карточка дня прежняя. */
  const gataFara = ({ v, m }) => ctx.sent.inZi({ zi: day, med: m.id, n: days.get(m.id)?.body?.h?.n || 0 }).semne(v).some(({ o }) => ["anuleaza", "muta", "stare"].includes(o.op));
  const confirm = (docs) => docs.flatMap((d) => d.rows).filter((it) => deSunat(it.v) && !gataFara(it)).map((it) => { const x = answered(it), r = x ? x.o.nou.suna : ANSWERS.includes(it.v.ap?.r) ? it.v.ap.r : ""; return { ...it, x, r }; })
    .sort((a, b) => rang(a.r) - rang(b.r) || byTime(a, b));

  const tries = new Map();
  async function answer(it, r) {
    const { v, m } = it, k = key(it) + r, d = tries.get(k) || {};
    if (busyCall) return;
    busyCall = true;
    tries.set(k, d);           // не записалось на диск — следующее нажатие повторяет то же поручение
    const ok = (await ctx.send(Object.assign(d, { op: "suna", ob: { viz: { id: v.id, c: v.c } }, era: { la: `${day}T${hm(v.m)}` }, nou: { suna: r },
      vezi: { n: v.p.n || "", p: v.p.id, t: v.p.t || "", sn: v.sn || "", d: v.d, s: v.s, la: `${day}T${hm(v.m)}`, med: m.id } }))).ok;
    busyCall = false;
    if (dead) return;
    callErr = ok ? "" : t.Z13;
    if (ok) { called1 = ""; apel = null; tries.delete(k); }
    draw();
  }
  /** Строка обзвона. Нажали «Sună» — телефон уходит в звонок, а строка ждёт ответа: чем кончился звонок, знает только человек. */
  function callRow(it) {
    const { v, m, x, r } = it, k = key(it), asks = called1 === k && !x, can = ctx.poate(), hour = v.ap?.at && local(v.ap.at, ctx.clinic?.fus), later1 = hour && (hour.zi === today ? hm(hour.min) : short(hour.zi, today));
    const note = x ? "" : [v.ap && t["st/" + r], r && (v.ap.v === "sms" ? "SMS" : later1)].filter(Boolean).join(" · ");
    return h("div", { class: "cf" + (asks ? " now" : r === "ok" ? " old" : ""), "data-v": k }, h("div", { class: "r" },
      h("button", { type: "button", class: "om1", "data-k": "o" + k, onclick: () => see(it) }, h("span", { class: "h" }, hm(v.m)), h("span", { class: "m" }, h("b", {}, title(t, v)),
        h("small", {}, asks ? t.D14 : [m.scurt || m.nume, phone(v.p.t, ctx.clinic?.prefix)].filter(Boolean).join(" · ")), note && h("small", { class: r === "ok" ? "bine" : "atent" }, note),
        x && h("small", { class: "atent" }, [t["st/" + r] || t["D15/3"], ctx.vorba(x.s)].join(" · ")))),
      v.p.t && h("a", { class: "sn", href: "tel:" + v.p.t, "data-k": "s" + k, "aria-label": `${t.V3}: ${title(t, v)}`, onclick: () => { if (!x && can) { called1 = k; apel = { day, k, la: ctx.loc, at: Date.now() }; setTimeout(draw, 0); } } }, icon("call", 22))),
    !x && can && (asks || (!v.p.t && r !== "ok")) && h("div", { class: "two" }, btn(t.D15, () => answer(it, "ok")), btn(t["D15/2"], () => answer(it, "noanswer"), "w")),
    !x && can && !asks && ["ok", "noanswer"].includes(r) && h("button", { type: "button", class: "lk", "data-k": "a" + k, onclick: () => answer(it, "") }, t["D15/3"]),
    x && ["in_telefon", "trimis"].includes(x.s.k) && h("button", { type: "button", class: "lk", "data-k": "r" + k, onclick: () => ctx.drop(x.o.id) }, t["Z14/3"]));
  }
  /** «Некому звонить» — только когда ответили все врачи. */
  function callList(docs, list) {
    const sure = !docs.some((d) => d.cod && d.cod !== "nu_e"), miss = sure ? [] : notices(docs);
    return [...miss, callErr && h("p", { class: "err", role: "alert" }, callErr), sure && !list.some(({ r }) => r !== "ok") && h("div", { class: "card gol", role: "status" }, h("p", {}, t.D13)), ...list.map(callRow)];
  }
  const twoTabs = (docs, list) => { const all = docs.reduce((s, d) => s + d.n, 0), one = (on, text) => h("button", { type: "button", "data-k": "seg" + Number(on), "aria-pressed": String(suna === on), onclick: () => { suna = on; called1 = ""; apel = null; callErr = ""; draw(true); root.scrollTop = 0; } }, text);
    return h("div", { class: "seg", role: "group" }, one(false, say(t.D12, { n: all })), one(true, say(t["D12/2"], { n: list.filter(({ r }) => r !== "ok").length }))); };

  // ---------- экран ----------

  /** Полоса над днём: сколько ещё ждёт компьютера и сколько не вошло, за любой день; о недошедших говорит строка приложения. */
  function strips() {
    const all = ctx.sent.lista(), n = all.filter((x) => x.astept).length, bad = all.filter((x) => x.deschis && x.s.k !== "tarziu").length, go = () => { keep(); ctx.go("trimise"); };
    return [bad > 0 && h("button", { type: "button", class: "r", "data-k": "por-r", onclick: go }, icon("warn", 20), h("span", {}, `${t["por/nu_a_intrat"]} · ${bad}`), icon("go", 18)),
      n > 0 && h("button", { type: "button", "data-k": "por-w", onclick: go }, icon("clock", 20), h("span", {}, `${t.D9} · ${n}`), icon("go", 18))];
  }

  function show(next) {
    const fresh = next !== view;
    if (next === "medic" && view === "lista" && pick && !pick.startsWith("gr:")) med = pick;
    if (view === "medic" && next === "lista") pick = "";
    view = next;
    suna = false;
    ctx.tine("vedere", view);
    draw(fresh);
    if (view !== "grila") root.scrollTop = 0;
  }

  function draw(fresh = false) {
    clearTimeout(soon);
    if (dead) return;
    const me = ctx.me, now = day === today ? clock() : null, { on, all } = doctors(now), one = !!me.med || keys().length < 2;
    minute = clock();
    // пока ответили не все, врача с визитами в нерабочий день здесь ещё может не быть
    if (whole() && pick && !pick.startsWith("gr:") && !on.some((d) => d.id === pick)) pick = "";
    if (!med || (whole() && !all.some((d) => d.id === med))) med = all[0]?.id || "";
    const kind = one ? "medic" : view, scope = kind === "medic" ? all.filter((d) => d.id === med) : kind === "lista" && pick ? on.filter((d) => d.id === pick || "gr:" + d.gr === pick) : on;
    ctx.head({ title: me.med ? t.D1 : t["D1/2"], sub: [cap(plain(day)), me.med && me.nume].filter(Boolean).join(" · "),
      right: one ? [] : [h("div", { class: "vsw", role: "group" }, VIEWS.map(([k, pic, w]) => h("button", { type: "button", "aria-pressed": String(!suna && k === view), onclick: () => show(k) }, icon(pic, 20), t[w])))] });
    markDay();
    const seg = calls(), list = seg ? confirm(on) : [];
    if (!seg) suna = false;
    const first = !drawn && whole(), focus = document.activeElement?.dataset?.k, top = root.scrollTop, side = box.querySelector(".flt")?.scrollLeft;
    const body = !keys().length || !days.size ? [] : suna ? callList(on, list) : kind === "medic" ? medic(all, now) : kind === "grila" ? grid(all, now)
      : [...(me.drept.includes("bani") && now !== null ? director(on, now) : []), chips(on), ...(pick && scope.length === 1 ? oneDay(scope[0], now) : listAll(scope, now))];
    box.replaceChildren(...[h("div", { class: "loc" }, strips()), seg && (suna || list.length > 0) && twoTabs(on, list), ...body].filter(Boolean));
    box.setAttribute("aria-busy", String(!whole()));
    root.scrollTop = first && was ? was.top : top;
    const flt = box.querySelector(".flt"), chip = side === undefined && [...(flt?.querySelectorAll("button") || [])].find((e) => e.getAttribute("aria-pressed") === "true");
    if (flt) flt.scrollLeft = chip ? chip.offsetLeft - flt.offsetLeft - 16 : side || 0;
    box.querySelector(".grila")?.ready(fresh || (first && !was && !x));
    if (first) was = null;
    if (focus) [...box.querySelectorAll("[data-k]")].find((el) => el.dataset.k === focus)?.focus({ preventScroll: true });
    drawn = drawn || whole();
  }

  /** Раз в четверть минуты: сменилась минута — «сейчас» и «întârzie», сменился день — новый день; не приехавшее спрашиваем снова. */
  function tick() {
    if (dead || document.hidden) return;
    const next = ctx.today();
    if (next !== today) {
      const follow = day === today;
      today = next;
      bani = null;
      drawStrip();
      if (follow) openDay(today); else draw();
      return void readBani();
    }
    // занятому серверу частый повтор только вредит; кого уже спросили, того дожидаемся
    const slowly = ++beat % SLOWLY === 0, again = ({ cod, body }) => cod && cod !== "nu_e" && !body && (slowly || SOON.includes(cod));
    const bad = keys().filter((id) => (failed.has(id) || (days.has(id) && again(days.get(id)))) && asked.get(id) === told.get(id));
    if (bad.length) read(bad);
    if (day === today && clock() !== minute && !busy()) draw();
  }

  const timer = setInterval(tick, TICK);
  strip.addEventListener("scroll", onStrip, { passive: true });
  drawStrip();
  draw();
  read(keys());
  readBani();
  return {
    update(what) {
      const fresh = what.filter((s) => s.vid === "zi" && s.pr === day).map((s) => s.name.slice(3)), mine = keys();
      const bad = mine.filter((id) => { const cod = days.get(id)?.cod; return cod && cod !== "nu_e"; });
      for (const s of what) if (s.vid === "zi" && sunday.get(s.pr) === false) sunday.delete(s.pr);
      if (what.some((s) => s.vid === "clinica")) { drawStrip(); draw(); }
      const ask = [...new Set([...fresh, ...bad])].filter((id) => mine.includes(id));
      if (ask.length) read(ask);
      onStrip();
      // пустой список — догнали копию: день без оплат приходит пульсом, без карточки
      if (!what.length || what.some((s) => s.vid === "bani")) readBani();
      if (what.some((s) => s.vid === "porunci")) later();
    },
    close() {
      dead = true;
      inchide?.();
      clearInterval(timer);
      clearTimeout(soon);
      days.clear();
      bani = null;
    },
  };
}

// ---------- визит ----------

/** Карточка визита, кнопки её — `ctx.fapte`: `ctx.arg` — {zi, med, id, c, p}. Номер мог достаться другому визиту — сверяем и отпечаток. */
export const vizita = { mount(root, ctx) {
  const t = ctx.t, a = ctx.arg, zone = () => ctx.clinic?.fus, box = h("div", { class: "viz" });
  let dead = false, turn = 0, wait = false, minute = -1, before = null, beat = 0, shown = null;
  const acts = ctx.fapte(ctx, a, () => { if (!dead && shown) facts(...shown); });
  root.append(box);
  ctx.head({ title: t.V1, sub: cap(plain(a.zi)), back: ctx.back });
  const doc = (id) => (ctx.clinic?.med || []).find((m) => m.id === id);
  const same = (v) => v.id === a.id && v.c === a.c;
  const head2 = (text) => h("h2", { class: "ur" }, text);

  function facts(v, med, prev, now) {
    // набирают заметку: новая карточка ждёт, пока её допишут
    const typing = acts.ocupat && box.querySelector("textarea");
    shown = [v, med, prev, now];
    if (typing && document.activeElement === typing) return;
    const st = state(t, v, now), m = doc(med), room = (ctx.clinic?.cab || []).length > 1 && ctx.clinic.cab.find((c) => c.id === v.cab)?.nume, hour = (ms) => hm(local(ms, zone()).min);
    const born = String(v.p?.dn || v.p?.an || "").slice(0, 4), call = v.ap && t["st/" + v.ap.r] && (v.st !== "confirmed" || st[0] === "late") && t["st/" + v.ap.r];
    const line = (...x) => { const text = x.filter(Boolean).join(" · "); return text && h("p", {}, text); };
    ctx.head({ title: t.V1, sub: `${cap(plain(a.zi))} · ${hm(v.m)}–${hm(v.m + v.d)}`, back: ctx.back });
    box.replaceChildren(...[h("section", { class: "card om" },
      h("div", { class: "r" }, !v.tip && tile(v.p?.n || ""), h("div", { class: "m" }, h("h2", {}, title(t, v)), line(born && say(t.an, { n: born }), !v.tip && v.sn), line(!ctx.me.med && m?.nume, room, mins(t, v.d)))),
      (v.p?.al || []).length > 0 && h("ul", { class: "al", "aria-label": t.V6 }, v.p.al.map((x) => h("li", { class: ["red", "orange"].includes(x.ton) ? "r" : "" }, icon("warn", 19), h("span", {}, x.text)))),
      h("div", { class: "sts" }, pill(st, true), call && h("span", {}, call), [["waiting", v.in?.waiting], ["arrived", v.in?.arrived]].map(([k, ms]) => ms && h("span", {}, `${t["st/" + k]} · ${hour(ms)}`)),
        v.ap?.at && ["ok", "noanswer", "cant"].includes(v.ap.r) && st[0] === v.ap.r && h("span", {}, v.ap.v === "sms" ? "SMS" : `${short(local(v.ap.at, zone()).zi, ctx.today())}, ${hour(v.ap.at)}`)),
      acts.stare(v, med), v.p && h("div", { class: "two" }, v.p.t && link(t.V3, "tel:" + v.p.t, "w", "call"), btn(t["V3/2"], () => ctx.go("fisa", v.p.id), "w", "button", "user")), acts.astept(v)),
    ...(acts.nota(v, med) || []),
    prev && head2(say(t.V5, { zi: plain(local(prev.la, zone()).zi) })), prev && h("section", { class: "card nt" }, h("b", {}, prev.sn || t.V1), line(doc(prev.med)?.nume || prev.med)), acts.jos(v, med, now), acts.err].filter(Boolean));
  }

  /** Визита в этом дне уже нет: фиша знает, перенесён он или стёрт. */
  function gone(v) {
    shown = null;
    const at = v && local(v.la, zone()), text = !v ? t.S9 : v.st === "cancelled" ? t.S7 : t.S6;
    box.replaceChildren(...[h("div", { class: "card gol", role: "status" }, h("b", {}, text), at && v.st !== "cancelled" && h("p", {}, [cap(plain(at.zi)), hm(at.min), doc(v.med)?.nume || v.med].filter(Boolean).join(", "))),
      a.p && btn(t["V3/2"], () => ctx.go("fisa", a.p), "w", "button", "user")].filter(Boolean));
  }

  /** Чего нет — своим словом; «ещё едет» спросим снова сами. */
  function missing(cod, what) {
    wait = cod;
    shown = null;
    box.replaceChildren(warn("clock", "", ctx.word(cod, what)));
  }

  async function read() {
    const n = ++turn, live = () => !dead && n === turn, now = () => (a.zi === ctx.today() ? local(Date.now(), zone()).min : null);
    wait = "";
    minute = now();
    let med = a.med, got = await ctx.card("zi", a.zi, med), v = got.body?.viz?.find(same);
    if (!live()) return;
    // приняли к другому врачу того же дня — визит цел, искать его в других днях незачем
    for (const k of v ? [] : ctx.me.drept) {
      if (!k.startsWith("zi:") || k === "zi:" + a.med) continue;
      const other = (await ctx.card("zi", a.zi, k.slice(3))).body?.viz?.find(same);
      if (!live()) return;
      if (other) { v = other; med = k.slice(3); got = await ctx.card("zi", a.zi, med); break; }
    }
    if (!live()) return;
    acts.n = got.body?.h?.n;
    // прошлый раз уже на экране — не гасим его, пока фиша читается снова
    if (v) facts(v, med, before, now());
    else if (got.cod && got.cod !== "nu_e") return missing(got.cod, "zi");
    if (!a.p) return void (v || gone(null));
    const { cod, body: fisa } = await ctx.card("fisa", a.p);
    if (!live()) return;
    // фиша не доехала — куда делся визит, мы не знаем
    if (!v && !fisa && cod !== "nu_e") return missing(cod, "fisa");
    if (!v) return gone(fisa?.viz?.find(same));
    const start = Date.parse(a.zi) + v.m * 60000, prev = (fisa?.viz || []).filter((x) => x.st === "done" && x.id !== v.id && Date.parse(local(x.la, zone()).zi) + local(x.la, zone()).min * 60000 < start).sort((x, y) => y.la - x.la)[0];
    if (fisa || cod === "nu_e") before = prev || null;
    if (before || prev) facts(v, med, before, now());
  }
  const again = () => read().catch(() => { wait ||= SOON[0]; });
  const timer = setInterval(() => {
    if (dead || document.hidden) return;
    const slowly = ++beat % SLOWLY === 0;
    if ((wait && (slowly || SOON.includes(wait))) || (a.zi === ctx.today() && local(Date.now(), zone()).min !== minute)) again();
  }, TICK);
  again();
  return { update: (what) => { if (what.some((s) => (s.vid === "zi" && s.pr === a.zi) || s.vid === "clinica" || (s.vid === "fisa" && s.pr === String(a.p)))) again(); else if (shown && what.some((s) => s.vid === "porunci")) facts(...shown); },
    drept: () => { if (shown) facts(...shown); again(); },
    close: () => { dead = true; clearInterval(timer); } };
} };
