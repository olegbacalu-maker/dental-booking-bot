// «Pacienți», выбор пациента и фиша: только просмотр. Долг — лишь из карточки `cont`, ключ к ней есть не у всех.
const D = document.body.dataset;
const [{ h, icon, btn, link, tile, warn, local, hm, short, weekday, cap, many, phone, say, back }, { marks }] = await Promise.all([import(D.ui), import(D.cauta)]);

const SHOWN = 20;                                       // недавних на экране
// строка не начинается с точки: рвётся только после неё
const dots = (...parts) => parts.filter(Boolean).join("\u00a0· ");
const facts = (...parts) => dots(...parts.filter(Boolean).map((x) => x.replaceAll(" ", "\u00a0")));
const born = (p) => p.dn || p.an || "";

// ---------- список: недавние, результаты ----------

// набранное помнится, пока открыта копия клиники: её `find` новый после каждого PIN
const typed = new WeakMap();

/** Поле и список под ним. `pick(id)` — что делает нажатие; `mem` помнит набранное. */
function lista(root, ctx, { pick, mem, extra = true }) {
  const t = ctx.t, prefix = () => ctx.clinic?.prefix || "", list = h("div", { class: "found", "aria-live": "polite" });
  const inp = h("input", { id: "cauta", type: "search", autocomplete: "off", autocorrect: "off", spellcheck: "false", enterkeyhint: "search", "aria-label": t.F1, placeholder: t.F1, value: mem.query || "" });
  const clear = h("button", { type: "button", class: "b", "aria-label": t["Z14/5"], onclick: () => { inp.value = ""; show(); inp.focus(); } }, icon("x", 20));
  const row = (r, text) => h("article", { class: "pr" + (r.arh ? " arh" : "") }, tile(r.n),
    h("button", { type: "button", class: "m", onclick: () => pick(r.id) }, h("b", {}, marks(r.n, text).map(([part, hit]) => (hit ? h("mark", {}, part) : part))),
      h("span", {}, facts(phone(r.t, prefix()), r.dn && say(t.an, { n: r.dn.slice(0, 4) }), r.nr && say(t.dosar, { n: r.nr }), r.arh && t.F8))),
    extra && r.t && h("a", { class: "cl", href: "tel:" + r.t, "aria-label": t.V3 }, icon("call", 21)));
  const at = () => { const ms = ctx.line().at, x = ms && local(ms, ctx.clinic?.fus); return x ? (x.zi === ctx.today() ? hm(x.min) : `${short(x.zi, ctx.today())}, ${hm(x.min)}`) : ""; };
  function show() {
    const text = mem.query = inp.value.trim();
    clear.hidden = !text;
    // указатель ещё едет: «не найдено» сейчас было бы неправдой
    if (ctx.whole() === null) return list.replaceChildren(h("p", { class: "cnt" }, ctx.word("se_pregateste")));
    const last = ctx.recent();
    if (!text) return list.replaceChildren(...[last.length > 0 && h("p", { class: "cnt" }, t.F2), ...last.slice(0, SHOWN).map((r) => row(r, ""))].filter(Boolean));
    const got = ctx.find(text, { first: last.map((r) => r.id) });
    const nou = extra && btn(got.n ? t.F6 : say(t["F6/2"], { nume: text }), () => ctx.go("scrie", { nume: text }), got.n ? "w" : "", "button", "plus");
    const foot = at() && h("p", { class: "fine" }, say(t.F5, { n: many(ctx.whole()), ora: at() }));
    if (!got.n) return list.replaceChildren(...[h("div", { class: "card gol" }, icon("search", 28), h("b", {}, t.F4), h("p", {}, t["F4/2"])), nou, extra && h("p", { class: "fine" }, t.F7), foot].filter(Boolean));
    list.replaceChildren(...[h("p", { class: "cnt" }, got.n === 1 ? t["F3/2"] : say(t.F3, { n: many(got.n) })), ...got.rows.map((r) => row(r, text)), nou, foot].filter(Boolean));
  }
  inp.addEventListener("input", show);
  root.append(h("div", { class: "fld" }, icon("search", 20), inp, clear), list);
  show();
  return { inp, update: (what) => { if (what.some((x) => ["idx", "clinica"].includes(x.vid))) show(); } };
}

/** Экран «Pacienți». */
export function pacienti(root, ctx) {
  if (!typed.has(ctx.find)) typed.set(ctx.find, {});
  const { update } = lista(root, ctx, { mem: typed.get(ctx.find), pick: (id) => ctx.go("fisa", id) });
  return { update };
}

/** Выбрать пациента поверх своего экрана → его номер или null. Экран под выбором цел: «Назад» телефона закрывает только выбор. */
export function alege(ctx) {
  const main = document.querySelector("main.sc"), under = [...main.children].filter((x) => !x.hidden), box = h("div", { class: "alege" });
  return new Promise((done) => {
    let got = null;
    const over = (e) => {
      window.removeEventListener("popstate", over, true);
      if (!box.isConnected) return;                     // экран закрыл замок: «Назад» уже не наш
      e.stopImmediatePropagation();
      box.remove();
      under.forEach((x) => { x.hidden = false; });
      done(got);
    };
    // «Назад» приложения снял бы весь экран вместе с набранным: наш слушатель стоит раньше
    window.addEventListener("popstate", over, true);
    history.pushState(null, "");
    under.forEach((x) => { x.hidden = true; });
    main.append(box);
    box.append(h("div", { class: "alh" }, back(() => history.back(), ctx.t["Z14/4"]), h("h2", {}, ctx.t["Z1/2"])));
    const { inp, update } = lista(box, ctx, { mem: {}, extra: false, pick: (id) => { if (got === null) { got = id; history.back(); } } });
    // перемены копии получает экран под выбором, а не сам выбор: указатель, который ещё едет, ждём здесь
    const wait = ctx.whole() === null && setInterval(() => {
      if (box.isConnected && ctx.whole() === null) return;
      clearInterval(wait);
      if (box.isConnected) update([{ vid: "idx" }]);
    }, 500);
    inp.focus();
  });
}

// ---------- фиша ----------

const title = (text, more = "") => h("h2", { class: "tit" }, dots(text, more));
const line = (name, ...value) => h("div", { class: "rd" }, h("dt", {}, name), h("dd", {}, ...value));
const PLAN = { finalizat: "check", refuzat: "x" };

/** Зуб словами: «Carie M, O · Obturație D»; состояние, которого нет среди поверхностей, стоит первым. */
function tooth(d, t) {
  const by = new Map();
  for (const [face, st] of Object.entries(d.sup || {})) by.set(st, [...(by.get(st) || []), face]);
  if (d.st && d.st !== "ok" && !by.has(d.st)) by.set(d.st, []);
  const text = [...by].sort((a, b) => a[1].length - b[1].length).map(([st, faces]) => [t["dinte/" + st] || st, faces.join(", ")].filter(Boolean).join(" "));
  return [dots(...text), d.nota].filter(Boolean).join(" — ");
}

export function mount(root, ctx) {
  const id = Number(ctx.arg), t = ctx.t, box = h("div", { class: "fisa" });
  let turn = 0, seen = false, known = !!ctx.patient(id);
  root.append(box);

  const zone = () => ctx.clinic?.fus, name = (med) => ctx.clinic?.med?.find((m) => m.id === med)?.nume || med;
  const dmy = (zi) => `${zi.slice(8)}.${zi.slice(5, 7)}.${zi.slice(0, 4)}`;
  const call = (p) => p?.t && link(t.V3, "tel:" + p.t, "", "call");

  function visits(b) {
    const now = Date.now(), all = (b.viz || []).map((v) => ({ ...v, at: local(v.la, zone()) }));
    const next = all.filter((v) => v.st === "confirmed" && v.la > now).sort((x, y) => x.la - y.la)[0];
    return { all, next, past: all.filter((v) => v !== next), total: (b.tot?.viz || all.length) - (next ? 1 : 0) };
  }

  /** Деньги: сумма только из `cont`. Нет ключа — нет и строки. */
  function money(b) {
    if (!b.cont || !ctx.me.drept.includes("cont")) return null;
    const dt = h("dt", {}, t.F12), dd = h("dd", {}, "…"), mine = turn;
    ctx.card("cont", id).then(({ cod, body }) => {
      if (mine !== turn) return;
      const sum = body?.datorie, unit = ctx.clinic?.valuta || "";
      if (!Number.isFinite(sum)) return void dd.replaceChildren(ctx.word(cod && cod !== "nu_e" ? cod : "neprimit", "cont"));
      if (sum <= 0) dt.textContent = sum ? t["F12/2"] : cap(t["F12/3"]);
      if (sum > 0) dd.setAttribute("class", "dat");
      dd.replaceChildren(...[sum ? `${String(Math.abs(sum)).replace(/\B(?=(\d{3})+$)/g, "\u00a0")}\u00a0${unit}`.trim() : icon("check", 20), cod && h("small", {}, ctx.word(cod, "cont"))].filter(Boolean));
    }).catch(() => {});
    return h("div", { class: "rd" }, dt, dd);
  }

  function whole(b, cod) {
    const v = visits(b), day = ctx.today(), n = v.past.length, date = new Map(v.all.map((x) => [x.id, dmy(x.at.zi)]));
    const teeth = [...(b.dinti || []).map((d) => [d.z, tooth(d, t)]), ...(b.punti || []).map((p) => [p.z.map(([z]) => z).join(", "), t["dinte/punte"]])].filter(([, text]) => text);
    return [
      cod && warn("clock", "", ctx.word(cod, "fisa")),
      b.al?.length > 0 && h("ul", { class: "al", "aria-label": t.V6 }, b.al.map((a) => h("li", { class: ["red", "orange"].includes(a.ton) ? "r" : "" }, icon("warn", 19), h("span", {}, a.text)))),
      h("dl", { class: "card dl" }, b.t && line(t["N2/4"], phone(b.t, ctx.clinic?.prefix)),
        v.next ? [line(t.F10, `${short(v.next.at.zi, day).replace(weekday(v.next.at.zi), (w) => cap(w.slice(0, 2)))}, ${hm(v.next.at.min)}`), v.next.med && line(t.N2, name(v.next.med))] : line(t.F10, t.F11), money(b)),
      call(b),
      title(t.F9),
      teeth.length ? h("ul", { class: "card rows" }, teeth.map(([z, text]) => h("li", {}, h("b", { class: "nr" }, String(z)), h("span", { class: "m" }, text)))) : h("p", { class: "nimic" }, t.F15),
      b.plan?.length > 0 && [title(t["F9/2"]), h("ul", { class: "card rows" }, b.plan.map((p) => h("li", { class: p.st }, icon(PLAN[p.st] || "clock", 20),
        h("span", { class: "m" }, h("b", {}, [p.ce, p.z].filter(Boolean).join(", ")), h("small", {}, dots(p.fin ? dmy(p.fin) : p.la && dmy(p.la), p.med && name(p.med)))), h("em", {}, t["plan/" + p.st] || p.st))))],
      (b.cons?.length > 0 || b.tot?.cons) && [title(t["F9/5"], b.tot?.cons && `${b.cons?.length || 0} / ${b.tot.cons}`), (b.cons || []).map((c) => h("article", { class: "card co" }, date.get(c.viz) && h("p", { class: "cnt" }, date.get(c.viz)),
        ["acuze", "examen", "dg", "trat", "rec"].filter((k) => c[k]).map((k) => h("p", {}, h("b", {}, t["cons/" + k] || ""), " ", c[k]))))],
      n > 0 && [title(t["F9/3"], v.total > 1 && say(t["F9/4"], { n: v.total > n ? `${n} / ${many(v.total)}` : many(n) })), h("ul", { class: "card rows" }, v.past.map((x) => h("li", { class: x.st },
        h("span", { class: "m" }, h("b", {}, dots(dmy(x.at.zi), x.sn)), x.med && h("small", {}, name(x.med))), h("em", {}, t["st/" + x.st] || x.st))))],
      h("p", { class: "fine" }, t.F13)];
  }

  const top = (who) => ctx.head({ title: who?.n || t["V3/2"], sub: who ? facts(born(who) && say(t.an, { n: String(born(who)).slice(0, 4) }), who.nr && say(t.dosar, { n: who.nr }), who.arh && t.F8) : "", back: ctx.back });
  /** Содержимого нет: имя и телефон есть и в указателе. */
  const bare = (p, cod) => box.replaceChildren(...[(p?.t || cod) && h("section", { class: "card gol", role: "status" }, p?.t && h("b", {}, phone(p.t, ctx.clinic?.prefix)), cod && h("p", {}, ctx.word(cod, "fisa"))),
    cod === "noua" && btn(t["Z10/2"], () => location.reload(), "w"), call(p)].filter(Boolean));

  async function draw() {
    const mine = ++turn;
    let got;
    try { got = await ctx.card("fisa", id); } catch { return; }       // экран закрыли замком посреди чтения
    if (mine !== turn) return;
    const p = ctx.patient(id);
    known ||= !!p;
    // из указателя пропал — стёрт; сама карточка может пролежать на диске до следующего пульса
    const { cod, body } = known && !p && ctx.whole() !== null ? { cod: "nu_e", body: null } : got;
    box.setAttribute("class", "fisa");
    top(body || p);
    if (!body) return bare(p, cod);
    box.replaceChildren(...whole(body, cod).flat(2).filter(Boolean));
    if (!seen) { seen = true; ctx.vazut({ id, c: body.c }); }
  }
  // карточка едет с сервера до двадцати секунд; лежащая на телефоне успевает раньше, чем это показано
  top(ctx.patient(id));
  box.setAttribute("class", "fisa curand");
  bare(ctx.patient(id), "");
  draw();
  return { close: () => { turn = -1; }, update: (what) => {
    if (what.some((s) => (["fisa", "cont"].includes(s.vid) && s.pr === String(id)) || (s.vid === "clinica") || (s.vid === "idx" && !s.pr))) draw();
  } };
}
