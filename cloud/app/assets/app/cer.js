// Заявки пациентов: список, отметки и то, что окно записи знает о своей заявке. Всё, что нажато, — поручение: до ответа программы оно «așteaptă».
const { h, icon, link, warn, btn, tile, local, hm, plain, short, cap, say, phone } = await import(document.body.dataset.ui);

const OPEN = ["noua", "sunat", "nu_raspunde"], MARKS = ["sunat", "nu_raspunde", "refuzat", "fals"];
const TONE = { noua: "waiting", sunat: "ok", nu_raspunde: "noanswer", programat: "ok", fals: "noanswer" };
const TICK = 15000, SLOWLY = 20, LATE = 5 * 60000;   // шаг, с которым спрашиваем не приехавшее; после отказа сервера — реже; столько ждём карточку после ответа
const SOON = ["se_pregateste", "lipsa", "neprimit", "nu_e"];
/** Части дня в минутах: те же часы обещает форма заявки. */
export const ORE = { dimineata: [540, 720], pranz: [720, 900], dupa_amiaza: [900, 1140] };

const words = (name) => String(name || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().split(/[\s-]+/).filter(Boolean).sort().join(" ");
/** Фиши с номером заявки: тёзка первым. `sigur` — одна, живая и с тем же именем: её и предлагаем. */
export function fise(ctx, r) {
  const same = (p) => words(p.n) === words(r.nume), all = (r.fise || []).map((id) => ctx.patient(id)).filter(Boolean).sort((a, b) => same(b) - same(a));
  return { all, sigur: r.fise?.length === 1 && all.length === 1 && same(all[0]) && !all[0].arh ? all[0] : null };
}
/** Известно ли, что заявка закрыта, — по номерам, без имён; список отрезан — о пропавшей из него судить нельзя. */
export const inchise = (body) => {
  const rows = (body?.rand || []).map((r) => [r.id, OPEN.includes(r.st)]), st = new Map(rows), all = !!body?.rand && !body.tot;
  return (id) => (st.has(id) ? !st.get(id) : all);
};
/** Закрывает ли заявку это поручение. */
export const inchide = (o) => o.op === "programeaza" || (o.op === "cerere" && !OPEN.includes(o.nou.cer));
export const noi = (body) => (body?.rand || []).filter((r) => r.st === "noua").map((r) => r.id);

const nr = (t, p) => p.nr && say(t.dosar, { n: p.nr });
/** Какой день и какую часть дня просили: ["vineri 15 ian.", "dimineața (09–12)"]. */
function vrea(t, r) {
  const o = ORE[r.parte], parte = t["parte/" + r.parte];
  return [r.zi && plain(r.zi), parte && (o ? `${parte} (${hm(o[0]).slice(0, 2)}–${hm(o[1]).slice(0, 2)})` : parte)].filter(Boolean);
}
function primita(ctx, r) {
  const at = r.at && local(r.at, ctx.clinic?.fus);
  return at ? say(ctx.t.C11, { zi: short(at.zi, ctx.today()), ora: hm(at.min) }) : "";
}

/** Своё поручение по заявке: ждёт ответа или исполнено, а карточка ещё прежняя. */
function alMeu(ctx, r, n) {
  return ctx.sent.lista().find(({ o, s, astept }) => o.ob.cer?.id === r.id && (astept || (s.k === "intrat" && o.at + LATE > Date.now() && !(n > o.r.n))));
}
const starea = (r, x) => (x && !x.astept ? (x.o.op === "cerere" ? x.o.nou.cer : "programat") : r.st);
const pill = (t, r, st) => t["cer/" + st] && h("span", { class: "pl " + (TONE[st] || "") }, t["cer/" + st] + (st === "nu_raspunde" && r.st === st && r.incercari ? ` ×${r.incercari}` : ""));

/** Четыре отметки. «Falsă» переспрашивает: она закрывает пациенту дорогу на три месяца. Одно нажатие — одно поручение. */
function marcaje(ctx, paint, gata) {
  const t = ctx.t, err = h("p", { class: "err", role: "alert" });
  let sure = "", busy = false, d = {};
  async function pune(r, st) {
    if (busy) return;
    busy = true;
    const ok = (await ctx.send(Object.assign(d, { op: "cerere", ob: { cer: { id: r.id, rev: r.rev } }, nou: { cer: st }, vezi: { n: r.nume || "", t: r.tel || "", p: null, d: 0 } }))).ok;
    busy = false;
    err.textContent = ok ? "" : t.Z13;
    if (!ok) return;
    sure = "";
    d = {};
    gata();
  }
  return (r) => (sure === r.id
    ? h("div", { class: "ask2" }, h("b", { role: "alert" }, t.C15), btn(t["cer/fals/m"], () => pune(r, "fals"), "red"), btn(t["Z14/3"], () => { sure = ""; paint(); }, "w"), err)
    : h("div", { class: "mk" }, MARKS.map((st) => h("button", { type: "button", class: st === "fals" ? "r" : "", "data-k": `m.${st}.${r.id}`, onclick: () => { if (st === "fals") { sure = r.id; paint(); } else pune(r, st); } },
      h("b", {}, t[`cer/${st}/m`]), h("small", {}, t[`cer/${st}/t`]))), err));
}

// ---------- список ----------

export function mount(root, ctx) {
  const t = ctx.t, box = h("div", { class: "crr", "aria-busy": "true" });
  let got = null, inchise = false, menu = "", dead = false, turn = 0, beat = 0;
  root.append(box);
  ctx.head({ title: t.M1, sub: t.C8, back: ctx.back });
  const marks = marcaje(ctx, draw, () => { menu = ""; draw(); });

  function row(r, x, st) {
    const { all } = fise(ctx, r), p = all[0], fost = r.fost === undefined ? "" : t[r.fost ? "C10" : "C10/2"], tel = phone(r.tel, ctx.clinic?.prefix);
    const small = (...a) => { const text = a.filter(Boolean).join(" · "); return text && h("p", {}, text); }, off = !x && OPEN.includes(st), dus = x && ["in_telefon", "trimis"].includes(x.s.k);
    return h("section", { class: "card cer", "data-id": r.id }, h("div", { class: "r" }, h("h2", {}, r.nume || "—"), x?.astept ? h("span", { class: "pl astept" }, ctx.vorba(x.s)) : pill(t, r, st)),
      small(tel, r.fise?.length ? t.C9 : t["C9/2"], p && nr(t, p)), h("b", {}, vrea(t, r).join(" · ")), small(t["motiv/" + r.motiv], fost), small(primita(ctx, r), t["src/" + r.src]),
      x?.astept && h("p", {}, x.o.op === "cerere" ? `${t.C14}: ${t[`cer/${x.o.nou.cer}/m`]}` : t.C3), dus && btn(t["Z14/3"], () => ctx.drop(x.o.id), "w"),
      off && h("div", { class: "act" }, r.tel && link(t.V3, "tel:" + r.tel, "w", "call"),
        ctx.poate() && btn(t.C12, () => ctx.go("cerere", { cer: r }), "", "button"),
        ctx.poate() && h("button", { type: "button", class: "btn w pt", "data-k": "p." + r.id, "aria-label": `${t.C14}: ${r.nume || ""}`, "aria-expanded": String(menu === r.id), onclick: () => { menu = menu === r.id ? "" : r.id; draw(); } }, icon("dots", 22))),
      off && menu === r.id && ctx.poate() && marks(r));
  }

  function draw() {
    if (dead) return;
    box.setAttribute("aria-busy", String(!got));
    if (!got) return;
    const rows = got.body?.rand, focus = document.activeElement?.dataset?.k, top = root.scrollTop;
    if (!rows) return box.replaceChildren(warn("clock", "", got.cod === "nu_e" ? t.C4 : ctx.word(got.cod, "cereri")));
    const all = rows.map((r) => { const x = alMeu(ctx, r, got.body.h?.n || 0); return { r, x, st: starea(r, x) }; }), open = all.filter(({ st }) => OPEN.includes(st)), shut = all.filter(({ st }) => !OPEN.includes(st));
    const more = (got.body.tot || rows.length) - rows.length, list = inchise ? shut : open, tab = (on, text) => h("button", { type: "button", "data-k": "t" + Number(on), "aria-pressed": String(on === inchise), onclick: () => { inchise = on; menu = ""; draw(); root.scrollTop = 0; } }, text);
    box.replaceChildren(...[got.cod && warn("clock", "", ctx.word(got.cod, "cereri")), !ctx.poate() && warn("clock", "", t.Z11),
      h("div", { class: "seg", role: "group" }, tab(false, say(t.C7, { n: open.length })), tab(true, say(t["C7/2"], { n: shut.length + more }))),
      !list.length && h("div", { class: "card gol", role: "status" }, h("p", {}, inchise ? t.C16 : t.C5)), ...list.map(({ r, x, st }) => row(r, x, st)),
      inchise && more > 0 && h("p", { class: "fine c" }, say(t["D2/5"], { n: shut.length, m: shut.length + more })), h("p", { class: "fine c" }, inchise ? t.C13 : t.C4)].filter(Boolean));
    root.scrollTop = top;
    if (focus) [...box.querySelectorAll("[data-k]")].find((el) => el.dataset.k === focus)?.focus({ preventScroll: true });
  }

  async function read() {
    const n = ++turn, x = await ctx.card("cereri").catch(() => null);
    if (dead || n !== turn) return;
    got = x || got || { cod: "neprimit", body: null };
    draw();
  }
  const timer = setInterval(() => {
    const slowly = ++beat % SLOWLY === 0;
    if (!document.hidden && got?.cod && (slowly || SOON.includes(got.cod))) read();
  }, TICK);
  draw();
  read();
  return { update: (what) => { if (what.some((x) => x.vid === "cereri")) read(); else draw(); }, close: () => { dead = true; got = null; clearInterval(timer); } };
}

// ---------- заявка в окне записи ----------

/** Заявка, из которой записывают: `cer` — её строка из списка или только {id, rev} у невошедшего поручения. `paint()` — строка приехала или сменилась. */
export function cerere(ctx, cer, paint) {
  const t = ctx.t;
  let r = cer.nume === undefined ? null : cer, lipsa = false, dead = false;
  const read = async () => {
    const body = (await ctx.card("cereri").catch(() => null))?.body, now = body?.rand.find((x) => x.id === cer.id);
    // список отрезан — о пропавшей из него ничего не известно
    if (dead || !body || (!now && body.tot)) return;
    lipsa = !now;
    r = now || r;
    paint();
  };
  const marks = marcaje(ctx, () => paint(), () => ctx.back());
  read();
  return {
    get r() { return r; },
    /** Последняя правка, которую видит человек: её программа и сверяет. */
    get ob() { return { id: cer.id, rev: r?.rev ?? cer.rev }; },
    get sub() { return r ? primita(ctx, r) : ""; },
    get parte() { return r && ORE[r.parte] && { zi: r.zi, de: ORE[r.parte][0], la: ORE[r.parte][1], text: t["parte/" + r.parte] }; },
    sus: () => (lipsa ? warn("warn", t.C19, t["C19/2"]) : r && h("section", { class: "card cer" }, h("div", { class: "alr" }, tile(r.nume || ""), h("div", { class: "m" }, h("b", {}, r.nume || "—"), h("small", {}, [phone(r.tel, ctx.clinic?.prefix), t[r.fise?.length ? "C9" : "C9/2"]].join(" · "))),
      r.tel && h("a", { class: "sn", href: "tel:" + r.tel, "aria-label": `${t.V3}: ${r.nume || ""}` }, icon("call", 22))),
      vrea(t, r).length > 0 && h("p", { class: "vr" }, icon("inbox", 20), t.C2.split("{")[0] + vrea(t, r).join(", ")), !OPEN.includes(r.st) && warn("warn", t.S14, say(t.C17, { stare: t["cer/" + r.st] || r.st })))),
    jos: () => (r && !lipsa && OPEN.includes(r.st) && !alMeu(ctx, r, 0)?.astept ? [h("h2", { class: "ur" }, t["C14/2"]), marks(r)] : []),
    /** Фиши с тем же номером: выбрать готовую, а не заводить вторую. */
    fise: () => (r ? fise(ctx, r) : { all: [], sigur: null }),
    motiv: () => r?.motiv || "",
    close: () => { dead = true; }, update: (what) => { if (what.some((x) => x.vid === "cereri")) read(); },
  };
}
