// «Pacienți» и фиша: пока имя, телефон и слово о состоянии. Экран фиши встаёт на то же место с тем же `mount`.
const D = document.body.dataset;
const [{ h, icon, btn, link, tile, local, hm, short, many, phone, say }, { marks }] = await Promise.all([import(D.ui), import(D.cauta)]);

const SHOWN = 20;                                       // недавних на экране
const facts = (...parts) => parts.filter(Boolean).map((x) => x.replaceAll(" ", "\u00a0")).join(" ·\u00a0");

// ---------- список: недавние, результаты ----------

// набранное помнится, пока открыта копия клиники: её `find` новый после каждого PIN
const typed = new WeakMap();

/** Поле и список под ним. `pick(id)` — что делает нажатие; `mem` помнит набранное. */
function lista(root, ctx, { pick, mem }) {
  const t = ctx.t, prefix = () => ctx.clinic?.prefix || "", list = h("div", { class: "found", "aria-live": "polite" });
  const inp = h("input", { id: "cauta", type: "search", autocomplete: "off", autocorrect: "off", spellcheck: "false", enterkeyhint: "search", "aria-label": t.F1, placeholder: t.F1, value: mem.query || "" });
  const clear = h("button", { type: "button", class: "b", "aria-label": t["Z14/5"], onclick: () => { inp.value = ""; show(); inp.focus(); } }, icon("x", 20));
  const row = (r, text) => h("article", { class: "pr" + (r.arh ? " arh" : "") }, tile(r.n),
    h("button", { type: "button", class: "m", onclick: () => pick(r.id) }, h("b", {}, marks(r.n, text).map(([part, hit]) => (hit ? h("mark", {}, part) : part))),
      h("span", {}, facts(phone(r.t, prefix()), r.dn && say(t.an, { n: r.dn.slice(0, 4) }), r.nr && say(t.dosar, { n: r.nr }), r.arh && t.F8))),
    r.t && h("a", { class: "cl", href: "tel:" + r.t, "aria-label": t.V3 }, icon("call", 21)));
  const at = () => { const ms = ctx.line().at, x = ms && local(ms, ctx.clinic?.fus); return x ? (x.zi === ctx.today() ? hm(x.min) : `${short(x.zi, ctx.today())}, ${hm(x.min)}`) : ""; };
  function show() {
    const text = mem.query = inp.value.trim();
    clear.hidden = !text;
    // указатель ещё едет: «не найдено» сейчас было бы неправдой
    if (ctx.whole() === null) return list.replaceChildren(h("p", { class: "cnt" }, ctx.word("se_pregateste")));
    const last = ctx.recent();
    if (!text) return list.replaceChildren(...[last.length > 0 && h("p", { class: "cnt" }, t.F2), ...last.slice(0, SHOWN).map((r) => row(r, ""))].filter(Boolean));
    const got = ctx.find(text);
    const nou = btn(got.n ? t.F6 : say(t["F6/2"], { nume: text }), () => ctx.go("scrie", { nume: text }), got.n ? "w" : "", "button", "plus");
    const foot = at() && h("p", { class: "fine" }, say(t.F5, { n: many(ctx.whole()), ora: at() }));
    if (!got.n) return list.replaceChildren(...[h("div", { class: "card gol" }, icon("search", 28), h("b", {}, t.F4), h("p", {}, t["F4/2"])), nou, h("p", { class: "fine" }, t.F7), foot].filter(Boolean));
    list.replaceChildren(...[h("p", { class: "cnt" }, got.n === 1 ? t["F3/2"] : say(t.F3, { n: many(got.n) })), ...got.rows.map((r) => row(r, text)), nou, foot].filter(Boolean));
  }
  inp.addEventListener("input", show);
  root.append(h("div", { class: "fld" }, icon("search", 20), inp, clear), list);
  show();
  return { update: (what) => { if (what.some((x) => ["idx", "clinica"].includes(x.vid))) show(); } };
}

/** Экран «Pacienți». */
export function pacienti(root, ctx) {
  if (!typed.has(ctx.find)) typed.set(ctx.find, {});
  const { update } = lista(root, ctx, { mem: typed.get(ctx.find), pick: (id) => ctx.go("fisa", id) });
  return { update };
}

export function mount(root, ctx) {
  const p = ctx.patient(ctx.arg), t = ctx.t;
  ctx.head({ title: p?.n || t["V3/2"], sub: p?.nr ? say(t.dosar, { n: p.nr }) : "", back: ctx.back });
  const word = h("p", { role: "status" });
  root.append(h("section", { class: "card gol" }, p?.t && h("b", {}, phone(p.t, ctx.clinic?.prefix)), word), p?.t && link(t.V3, "tel:" + p.t, "", "call"));
  const draw = () => ctx.card("fisa", ctx.arg).then(({ cod }) => { word.textContent = ctx.word(cod, "fisa"); }).catch(() => {});
  draw();
  return { update: (what) => { if (what.some((s) => s.vid === "fisa" && s.pr === String(ctx.arg))) draw(); } };
}
