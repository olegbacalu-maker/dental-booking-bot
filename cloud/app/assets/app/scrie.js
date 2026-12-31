// Запись, перенос, действия визита и «Trimise de pe telefon». Всё, что пишет человек, — поручение: до ответа программы оно «așteaptă».
const D = document.body.dataset;
const { h, icon, link, warn, btn, big, tile, local, hm, plain, cap, say, addDays, weekday, phone } = await import(D.ui);
const { waits, semn, NOTA_MAX, NUME_MAX } = await import(D.porunci);
const { starts, withMine, durOk, DURATIONS } = await import(D.liber);
const { monday, capat, fereastra, cinstit, antet, foaie } = await import(D.luna);
const { hours } = await import(D.zi);
const { alege } = await import(D.fisa);

const FEW = 12;                             // часов на экране, пока не попросили весь день
const TICK = 15000, SLOWLY = 20;            // как у дня: шаг, с которым спрашиваем не приехавшее; после отказа сервера — реже
const SOON = ["se_pregateste", "lipsa", "neprimit"];
const TEL_MIN = 6, TEL_MAX = 15;            // цифр в номере: столько берёт программа
const cuvant = (x) => String(x).normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
/** Причина заявки → начало названия услуги; не нашлось — выбирает человек. */
const MOTIV = { consultatie: ["consult"], igienizare: ["igieniz"], control: ["control"], durere: ["urgen", "consult"] };
const TOTAL = 24 * 60, NEAR = 15;           // на сколько минут сдвигаем час, нажатый в дне, до ближайшего свободного

// ---------- слова о поручении ----------

const cand = (la) => `${cap(plain(la.slice(0, 10)))}, ${la.slice(11, 16)}`;
const laOf = (zi, m) => `${zi}T${hm(m)}`;
const doc = (ctx, id) => ctx.clinic?.med?.find((m) => m.id === id);
const docName = (ctx, id) => doc(ctx, id)?.nume || "";
const ST = { waiting: "V2", arrived: "V2/2", done: "V2/3" };

/** Состояние поручения словом; «programată» среди них нет: пока программа не ответила, это неправда. */
export function vorba(t, s) {
  return t[{ in_telefon: "S2", trimis: "S2/2", luat: "por/luat", se_retrage: "S24", intrat: "por/intrat", nu_a_intrat: "por/nu_a_intrat",
    tarziu: s.luat ? "S22" : "por/tarziu", inchis: s.de === "telefon" ? "por/telefon" : "por/inchis" }[s.k]] || "";
}
const KIND = { intrat: "ok", nu_a_intrat: "noshow", tarziu: "noshow", inchis: "" };
const pill = (t, s) => h("span", { class: "pl " + (KIND[s.k] ?? "astept") }, vorba(t, s));

/** Что просили: «Mută · Vineri 15 ian., 16:00 · Dr. Exemplu». */
function ce(ctx, o) {
  const t = ctx.t, what = { programeaza: "", muta: t["V3/3"], anuleaza: t["V3/4"], stare: t[ST[o.nou?.st]], nota: t.V4, suna: t.V3, cerere: [t.M1, t[`cer/${o.nou?.cer}/m`]].filter(Boolean).join(" · ") }[o.op];
  const la = o.nou?.la || o.vezi.la, med = o.nou?.med || o.vezi.med;
  return [what, la && cand(la), docName(ctx, med)].filter(Boolean).join(" · ");
}

// ---------- отказ программы ----------

// код → [заголовок, текст, кнопки]
const REFUZ = {
  ocupat: ["S3", "S3/t", ["ore", "zi", "nu"]], anulat: ["S7", "S7/t", ["nou", "ok"]], inchis_viz: ["S8", "S8/t", ["ok"]], a_venit: ["S8/2", "S8/t", ["suna", "ok"]],
  disparut: ["S9", "S9/t", ["nou", "ok"]], trecut: ["S10", "S10/t", ["zi", "nu"]], nu_azi: ["S11", "S11/t", ["ok"]], inchis_ora: ["S12", "S12/t", ["zi", "nu"]],
  fara_medic: ["S12/2", "S12/2t", ["zi", "nu"]], durata: ["S13", "S13/t", ["zi", "nu"]], serviciu: ["S13/2", "S13/t", ["zi", "nu"]], cerere_alta: ["S14", "S14/t", ["ok"]],
  depinde: ["S15", "S15/t", ["ok"]], mai_nou: ["S16", "S16/t", ["ok"]], fara_drept: ["S17", "S17/t", ["ok"]], expirat: ["S18", "S18/t", ["iar", "nu"]],
  tarziu: ["S18", "S18/t", ["iar", "nu"]], luat: ["S22", "S22/t", ["suna", "ok"]], readonly: ["S19", "S19/t", ["suna", "iar", "ok"]], old_program: ["S20", "S20/t", ["iar", "ok"]],
  eroare: ["S21", "S21/t", ["suna", "iar", "ok"]], necitit: ["S21", "S21/t", ["suna", "iar", "ok"]], deja: ["S25", "S25/t", ["sterge", "ok"]],
  "schimbat/muta": ["S4", "S4/t", ["ora", "cere"]], "schimbat/anuleaza": ["S6", "S6/t", ["ora", "anuleaza"]], "schimbat/nota": ["S5", "S5/t", ["ok", "nota"]],
  "schimbat/suna": ["S6", "S6/2t", ["ok"]], "stare/viz": ["S23", "S23/t", ["ok"]],
};
const MOVES = ["programeaza", "muta"];

/** Карточка невошедшего: почему и что с этим сделать. */
export function refuz(ctx, o, s) {
  const t = ctx.t, acum = o.r?.acum || {}, closed = o.op === "stare" && ["anulat", "inchis_viz"].includes(s.cod) && acum.st;
  const cod = s.k === "tarziu" ? (s.luat ? "luat" : "tarziu") : closed ? "stare/viz" : s.cod === "schimbat" ? `schimbat/${o.op}` : s.cod;
  // «перенесли» без нового часа показывать нечем
  const [name, text, acts] = (cod !== "schimbat/muta" && cod !== "schimbat/anuleaza" && cod !== "schimbat/suna") || acum.la ? REFUZ[cod] || ["Z13", "", ["suna", "ok"]] : ["S6", "", ["ok"]];
  const la = acum.la || o.nou?.la || o.vezi.la, med = docName(ctx, acum.med || o.nou?.med || o.vezi.med), said = acum.st || acum.cer || acum.suna || "";
  const vals = { zi: la ? cap(plain(la.slice(0, 10))) : "", ora: la ? la.slice(11, 16) : "", med, stare: t["st/" + said] || t["cer/" + said] || said };
  const off = {}, change = (cu) => ctx.again(o.id, cu), form = () => ctx.go(o.op === "muta" ? "muta" : "scrie", { din: o.id });
  const line = (...x) => h("div", { class: "two" }, x), out = [];
  const make = {
    zi: () => MOVES.includes(o.op) && btn(t.S32, form, "w"), nou: () => btn(t["S32/2"], () => ctx.go("scrie", { pac: o.vezi.p, nume: o.vezi.p ? "" : o.vezi.n }), "w"),
    iar: () => btn(t["S32/3"], () => change({}), "w"), nu: () => btn(t["Z14/3"], () => ctx.close(o.id), "w"), ok: () => btn(t["S32/4"], () => ctx.close(o.id), "w"),
    suna: () => ctx.clinic?.tel && link(t["Z14/2"], "tel:" + ctx.clinic.tel, "w", "call"),
    ora: () => btn(say(t.S31, vals), () => ctx.close(o.id), "w"),
    cere: () => btn(say(t["S31/2"], { ora: o.nou.la.slice(11, 16) }), () => change({ era: { la: acum.la, med: acum.med } }), "w"),
    anuleaza: () => btn(say(t["S31/3"], vals), () => change({ era: { la: acum.la, med: acum.med } }), "r"),
    nota: () => btn(t["S32/3"], async () => change({ era: { nota: await semn(acum.nota || "") } }), "w"),
    sterge: () => s.viz && MOVES.includes(o.op) && btn(t["V3/4"], () => anuleaza(ctx, { viz: s.viz, era: { la: o.nou.la, med: o.nou.med }, cine: "clinica", vezi: o.vezi }, off).then((ok) => ok && ctx.close(o.id)), "r"),
  };
  const ore = acts.includes("ore") && (o.r?.ore || []).slice(0, 3), box = (k, v) => h("div", { class: "cmp" }, h("small", {}, k), h("b", {}, v)), [there, mine] = t.S30.split(" · ");
  if (cod === "schimbat/muta") out.push(line(box(there, vals.ora), box(mine, o.nou.la.slice(11, 16))));
  if (cod === "schimbat/nota") out.push(box(there, acum.nota || "—"), box(mine, o.nou.nota || "—"));
  if (ore?.length) out.push(h("div", { class: "os o3" }, ore.map((x) => h("button", { type: "button", onclick: () => change({ nou: { ...o.nou, la: x.la, med: x.med } }) },
    x.la.slice(0, 10) !== o.nou.la.slice(0, 10) && h("small", {}, plain(x.la.slice(0, 10))), h("b", {}, x.la.slice(11, 16)), x.med !== o.nou.med && h("small", {}, doc(ctx, x.med)?.scurt || "")))));
  const buttons = acts.filter((a) => a !== "ore").map((a) => make[a]()).filter(Boolean);
  if (buttons.length) out.push(h("div", { class: buttons.length === 2 ? "two" : "un" }, buttons));
  return h("section", { class: "card ref", "data-id": o.id }, h("div", { class: "r" }, h("h2", {}, o.vezi.n || ""), vorba(t, s) !== t[name] && pill(t, s)), h("b", {}, t[name]),
    text && h("p", {}, say(t[text], vals)), ...out);
}

/** Строка поручения, о котором спрашивать нечего: ждёт, вошло, закрыто. */
function rand(ctx, { o, s }) {
  const t = ctx.t, off = ["in_telefon", "trimis"].includes(s.k);
  return h("section", { class: "card ref", "data-id": o.id }, h("div", { class: "r" }, h("h2", {}, o.vezi.n || ""), pill(t, s)), h("p", {}, ce(ctx, o)),
    off && h("div", { class: "two" }, btn(t["Z14/3"], () => ctx.drop(o.id), "w"), s.k === "trimis" && ctx.clinic?.tel && link(t["Z14/2"], "tel:" + ctx.clinic.tel, "w", "call")));
}

// ---------- день и час ----------

const wins = (ctx, med, zi) => hours(ctx.clinic?.orar?.[med], zi, ctx.today());
/** Первый день, в который врач работает, начиная с этого. */
function primaZi(ctx, med, zi) {
  for (let i = 0, d = zi, last = capat(ctx.today()); i < 14 && d <= last; i += 1, d = addDays(d, 1)) if (wins(ctx, med, d)?.length) return d;
  return zi;
}

/** Полоса недель и свободные часы. `f` — {med, dur, zi, m}, правится здесь; `viz` — переносимый визит; `fara` — своё поручение, вместо которого выбирают; `parte()` — {zi, de, la, text}, часть дня, которую просили; `fix` — час выбран человеком, заняли его — соседний не подставлять. */
function orar(ctx, f, { viz = null, fara = "", parte = () => null, fix = false, ales }) {
  const t = ctx.t, strip = h("div", { class: "wks" }), box = h("div", { "aria-live": "polite" }), sus = antet(t, t.Z1, open), el = h("div", {}, sus.el, strip, box);
  let got = null, turn = 0, all = false, dead = false, drawn = "", soft = f.m !== null && !fix, sigur = !fix, weeks1 = null, inchide = null, beat = 0;
  const acum = () => local(Date.now(), ctx.clinic?.fus);

  function drawStrip() {
    const today = ctx.today(), last = capat(today), weeks = [];
    weeks1 = fereastra(today, f.zi, 0, weeks1);
    const key = [today, f.med, weeks1.from].join();
    // воскресенья закрытого врача в полосе нет, пока его не выбрали
    if (![...strip.querySelectorAll(".d")].some((b) => b.dataset.zi === f.zi)) drawn = "";
    if (drawn !== key) {
      for (let w = weeks1.from; w <= weeks1.to; w = addDays(w, 7)) {
        const days = Array.from({ length: 7 }, (_, i) => addDays(w, i)).filter((zi, i) => i < 6 || zi === f.zi || wins(ctx, f.med, zi)?.length > 0);
        weeks.push(h("div", { class: "wk n" + days.length }, days.map((zi) => h("button", { type: "button", "data-zi": zi, disabled: zi < today || zi > last, "aria-label": plain(zi),
          class: ["d", zi === today && "azi", wins(ctx, f.med, zi)?.length === 0 && "inchis"].filter(Boolean).join(" "), onclick: () => pe(zi) },
        h("span", {}, cap(weekday(zi).slice(0, 2))), h("b", {}, String(Number(zi.slice(8))))))));
      }
      strip.replaceChildren(...weeks);
    }
    for (const b of strip.querySelectorAll(".d")) {
      const on = b.dataset.zi === f.zi;
      b.setAttribute("aria-pressed", String(on));
      if (on && drawn !== key) strip.scrollLeft = b.parentElement.offsetLeft - strip.offsetLeft;
    }
    drawn = key;
    sus.pe(strip, f.zi);
  }
  function pe(zi) {
    if (zi === f.zi) return;
    Object.assign(f, { zi, m: null });
    soft = all = false;
    read();
  }
  function open() {
    // не в своём куске: форму прячут, и под спрятанным листом экран остался бы заперт
    inchide = foaie(ctx, document.querySelector("main.sc"), { zi: f.zi, limite: () => [ctx.today(), capat(ctx.today())], inchis: (zi) => wins(ctx, f.med, zi)?.length === 0, ales: (zi) => {
      drawn = "";
      if (zi === f.zi) drawStrip(); else pe(zi);
    } });
  }

  function libere() {
    const day = got.body?.viz || [], own = viz ? day.filter((v) => !(v.id === viz.id && v.c === viz.c)) : day, cab = doc(ctx, f.med)?.cab;
    const mine = ctx.sent.inZi({ zi: f.zi, med: f.med, viz: day, n: got.body?.h?.n || 0 }).noi.filter(({ o }) => o.id !== fara), now = acum();
    return starts({ viz: withMine(own, mine, cab), wins: wins(ctx, f.med, f.zi), cab, dur: f.dur, now: f.zi === now.zi ? now.min : null, move: !!viz });
  }

  function draw() {
    if (dead) return;
    el.hidden = !f.med || !f.dur;
    if (el.hidden) return ales();
    drawStrip();
    box.setAttribute("aria-busy", String(!got));
    if (!got) { box.replaceChildren(); return ales(); }
    const known = got.body || got.cod === "nu_e", w = wins(ctx, f.med, f.zi), list = known ? libere() : [], was = f.m;
    // из дня приходит начало окна, а часы предлагаем с шагом программы
    if (f.m !== null && !list.includes(f.m)) f.m = (soft ? list.find((m) => m >= was && m - was < NEAR) : null) ?? null;
    if (known) soft = false;
    sigur = true;
    const at = ctx.line()?.at, want = parte(), asked = want && want.zi === f.zi ? list.filter((m) => m >= want.de && m < want.la) : [], mine = asked.length > 0 && !all && (f.m === null || asked.includes(f.m));
    const some = mine ? asked : all || list.length <= FEW || list.indexOf(f.m) >= FEW ? list : list.slice(0, FEW);
    const pick = (m) => { f.m = m; draw(); };
    box.replaceChildren(...[!known && warn("clock", "", ctx.word(got.cod, "zi")), known && list.length > 0 && h("h2", { class: "ur" }, mine ? `${t.N3} · ${want.text}` : t.N3),
      known && !list.length && h("p", { class: "card gol", role: "status" }, w?.length === 0 ? cap(t.D5) : say(t.N5, { n: f.dur })),
      list.length > 0 && h("div", { class: "os" }, some.map((m) => h("button", { type: "button", "aria-pressed": String(m === f.m), onclick: () => pick(m) }, h("b", {}, hm(m))))),
      some.length < list.length && btn(t["N3/2"], () => { all = true; draw(); }, "w"),
      list.length > 0 && at && h("p", { class: "fine" }, say(t.N4, { ora: hm(local(at, ctx.clinic?.fus).min) }))].filter(Boolean));
    ales();
  }

  async function read(quiet = false) {
    const n = ++turn;
    if (!f.med || !f.dur) return draw();
    if (!quiet) { got = null; draw(); }
    const x = await ctx.card("zi", f.zi, f.med).catch(() => null);
    if (dead || n !== turn) return;
    got = cinstit(ctx, f.zi, x) || { cod: "neprimit", body: null };
    draw();
  }
  const timer = setInterval(() => {
    const slowly = ++beat % SLOWLY === 0;
    if (!document.hidden && got && !got.body && got.cod !== "nu_e" && (slowly || SOON.includes(got.cod))) read(true);
  }, TICK);
  strip.addEventListener("scroll", () => sus.pe(strip, f.zi), { passive: true });
  // выбранный раньше час до чтения дня не предлагаем: его могли занять
  return { el, read, draw, get sigur() { return sigur; }, update: (what) => { if (what.some((x) => x.vid === "clinica" || (x.vid === "zi" && x.pr === f.zi))) read(true); else if (got && what.some((x) => x.vid === "porunci")) draw(); }, close: () => { dead = true; clearInterval(timer); inchide?.(); } };
}

/** Экран, которому нужны часы и услуги клиники: пока их нет или программа поручений не понимает, говорит об этом словом. */
function gata(root, ctx, build) {
  let view = null;
  const word = h("div", { role: "status" }), form = h("div");
  root.append(h("div", {}, word, form));
  const start = () => {
    const off = !ctx.poate() ? ctx.t.Z11 : !ctx.clinic ? ctx.word("se_pregateste", "clinica") : "";
    word.replaceChildren(...(off ? [warn("clock", "", off)] : []));
    // набранное переживает и отнятое право: форму прячем, а не строим заново
    form.hidden = !!off;
    if (!off && !view) view = build(form);
    else if (!off) view.drept?.();
  };
  start();
  return { update: (what) => { if (view) view.update?.(what); else if (what.some((x) => x.vid === "clinica")) start(); }, drept: start, ciorna: () => view?.ciorna?.(), close: () => view?.close?.() };
}

const chips = (list, on, set, dot = false) => h("div", { class: "flt wr" }, list.map((x) => h("button", { type: "button", "aria-pressed": String(x.id === on), onclick: () => set(x.id) }, dot && h("i"), x.nume)));
/** Врачи, к которым этот телефон записывает: врачу — только он сам. */
const medici = (ctx) => (ctx.clinic?.med || []).filter((m) => ctx.me.drept.includes("zi:" + m.id) && m.activ !== false && (!ctx.me.med || m.id === ctx.me.med));

/** «0600 00 063» → «+37360000063»: в поручении номер полный. */
export function numar(text, prefix = "") {
  const d = String(text).replace(/\D/g, "");
  if (/^\s*\+/.test(text)) return "+" + d;
  if (d.startsWith("00")) return "+" + d.slice(2);
  if (!prefix) return d;
  return d.startsWith("0") ? "+" + prefix + d.slice(1) : d.startsWith(prefix) && d.length > 9 ? "+" + d : "+" + prefix + d;
}

// ---------- новая запись ----------

/** `ctx.arg`: {pac} — пациент из картотеки, {nume} — новый, {med, zi, m} — окно дня, {din} — невошедшее поручение, которое меняют, {cer} — заявка пациента. */
export function mount(root, ctx) {
  const t = ctx.t, sus = (sub) => ctx.head({ title: ctx.arg?.cer ? t.C1 : t.N1, sub, back: ctx.back });
  sus(ctx.me.med ? ctx.me.nume : "");
  return gata(root, ctx, (form) => {
    const arg = ctx.arg || {}, din = arg.din && ctx.sent.get(arg.din), was = din?.nou || {}, today = ctx.today(), from = arg.cer || din?.ob.cer, cer = from ? ctx.cerere(from, drawCer) : null, sigur = arg.cer && cer.fise().sigur;
    const a = arg.cer ? { zi: arg.cer.zi, ...(sigur ? { pac: sigur.id } : { nume: arg.cer.nume, tel: arg.cer.tel }) } : arg;
    let docs = medici(ctx);
    const wanted = was.med || a.med || ctx.me.med, zi0 = was.la?.slice(0, 10) || a.zi || today;
    const f = { pac: din?.ob.pac?.id ?? a.pac ?? null, nou: !!din?.ob.nou_pac || !!a.nume, med: docs.some((m) => m.id === wanted) ? wanted : docs.length === 1 ? docs[0].id : "",
      serv: was.serv || "", dur: was.dur || 0, zi: zi0 < today ? today : zi0, m: was.la ? null : a.m ?? null };
    const vechi = ctx.ciorna(), c = vechi || { d: {} };
    if (vechi) Object.assign(f, c.f, c.f.zi < today && { zi: today, m: null }, !docs.some((m) => m.id === c.f.med) && { med: f.med, m: null });
    else if (!a.zi && !was.la && f.med) f.zi = primaZi(ctx, f.med, f.zi);
    const old = din?.ob.nou_pac || {}, inp = (attrs) => h("input", { class: "in s", autocomplete: "off", ...attrs });
    const nume = inp({ maxlength: NUME_MAX, autocapitalize: "words", value: old.nume || a.nume || "" }), tel = inp({ type: "tel", inputmode: "tel", maxlength: 24, value: phone(old.tel || a.tel, ctx.clinic.prefix) });
    const dn = inp({ type: "date", min: "1900-01-01", max: today, value: old.dn || "" }), nota = h("textarea", { class: "in s", rows: 2, maxlength: NOTA_MAX, "aria-label": t.V4 });
    // не ребёнком: `h` вставляет в текст невидимые знаки переноса, и они уехали бы в журнал
    nota.value = was.nota || "";
    const check = (text, on) => { const box = h("input", { type: "checkbox", checked: on }); return [box, h("label", { class: "ck" }, box, text)]; };
    const [fara, faraEl] = check(t["N2/5"], !!din?.ob.nou_pac && !old.tel), [sms, smsEl] = check(t["N2/7"], was.sms !== false);
    const banda = h("div"), marks = h("div"), who = h("div"), doctors = h("div"), service = h("div"), err = h("p", { class: "err", role: "alert" }), go = h("div", { class: "jos" }), d = c.d;
    let busy = false, dead = false, aleLui = "";
    const field = (text, el) => h("label", { class: "fl" }, h("span", {}, text), el);
    if (vechi) {
      [nume, tel, dn, nota].forEach((x, i) => { x.value = c.scris[i]; });
      [fara, sms].forEach((x, i) => { x.checked = c.bife[i]; });
    }
    const free = () => { tel.disabled = fara.checked; };
    fara.addEventListener("change", free);
    free();

    /** Что просили, чьи фиши с этим номером и четыре отметки: заявка могла смениться, пока записывают. */
    function drawCer() {
      if (dead) return;
      if (arg.cer) sus(cer.sub);
      banda.replaceChildren(...[cer.sus()].filter(Boolean));
      marks.replaceChildren(...(arg.cer ? cer.jos() : []));
      // в форме могут печатать: перерисовка отняла бы клавиатуру
      if (JSON.stringify(cer.fise().all) !== aleLui) drawWho();
      ore.draw();
    }
    const aleFisei = () => (cer && f.pac === null ? cer.fise().all : []).map((p) => h("button", { type: "button", class: "card alr", onclick: () => { Object.assign(f, { pac: p.id, nou: false }); drawWho(); } },
      icon("user", 22), h("div", { class: "m" }, h("small", {}, t.C18), h("b", {}, [p.n, p.nr && say(t.dosar, { n: p.nr }), p.arh && t.F8].filter(Boolean).join(" · "))), icon("go", 18)));

    function drawWho() {
      aleLui = JSON.stringify(cer?.fise().all);
      const p = f.pac !== null && ctx.patient(f.pac);
      if (p) {
        return who.replaceChildren(h("section", { class: "card alr" }, tile(p.n), h("div", { class: "m" }, h("b", {}, p.n), h("small", {}, phone(p.t, ctx.clinic.prefix))),
          h("button", { type: "button", class: "b", "aria-label": t["Z14/3"], onclick: () => { f.pac = null; drawWho(); } }, icon("x", 20))));
      }
      f.pac = null;
      const search = h("button", { type: "button", class: "fld cauta", onclick: async () => {
        const id = await alege(ctx);
        if (id === null || dead) return;
        Object.assign(f, { pac: id, nou: false });
        drawWho();
      } }, icon("search", 20), h("span", {}, t.F1));
      who.replaceChildren(...aleFisei(), ...(f.nou ? [h("h2", { class: "ur" }, t.F6), h("section", { class: "card frm" }, field(t["N2/8"], nume), field(t["N2/4"], tel), h("div", { class: "cks" }, faraEl, !ctx.me.med && smsEl), field(t["N2/6"], dn)), search]
        : [search, btn(t.F6, () => { f.nou = true; drawWho(); nume.focus(); }, "w", "button", "plus")]));
    }
    const servicii = () => (ctx.clinic.serv || []).filter((x) => !x.med || x.med.includes(f.med));
    function drawChoice() {
      const mine = servicii();
      if (!mine.some((x) => x.id === f.serv)) f.serv = "";
      const hit = !f.serv && cer && mine.find((x) => (MOTIV[cer.motiv()] || []).some((w) => cuvant(x.nume).startsWith(w)));
      if (hit) setServ(hit.id, false);
      if (!f.serv && mine.length === 1) setServ(mine[0].id, false);
      doctors.replaceChildren(...(docs.length > 1 ? [h("h2", { class: "ur" }, t.N2), chips(docs, f.med, (id) => { f.med = id; if (!wins(ctx, id, f.zi)?.length) f.zi = primaZi(ctx, id, f.zi); drawChoice(); ore.read(); })] : []));
      const durs = [...new Set([...DURATIONS, f.dur])].filter(durOk).sort((x, y) => x - y), min = (n) => say(t.D3.split(" · ")[1], { n });
      const sel = f.serv && h("select", { "aria-label": t["N2/2"], onchange: (e) => { f.dur = Number(e.target.value); ore.read(true); } }, durs.map((n) => h("option", { value: n, selected: n === f.dur }, min(n))));
      service.replaceChildren(...(f.med ? [h("div", { class: "ur cu" }, h("h2", {}, t["N2/2"]), sel), chips(mine, f.serv, (id) => setServ(id))].filter(Boolean) : []));
    }
    function setServ(id, redraw = true) {
      f.serv = id;
      f.dur = servicii().find((x) => x.id === id)?.dur || 30;
      if (redraw) { drawChoice(); ore.read(true); }
    }
    let shown = "";
    const ore = orar(ctx, f, { fara: arg.din, parte: () => cer?.parte, fix: !!vechi, ales: () => {
      // тот же час: кнопку и заметку под рукой не трогаем
      const now = f.serv && f.m !== null && ore.sigur ? laOf(f.zi, f.m) : "";
      if (now === shown) return;
      shown = now;
      go.replaceChildren(...(now ? [h("h2", { class: "ur" }, t.V4), nota, err, btn(say(t.N7, { zi: plain(f.zi), ora: hm(f.m) }), trimite), cer && h("p", { class: "fine c" }, t.C3)].filter(Boolean) : []));
    } });

    function lipsa() {
      if (f.pac !== null) return "";
      if (!f.nou || !nume.value.trim()) return t.N14;
      const n = numar(tel.value, ctx.clinic.prefix).replace(/\D/g, "").length;
      return !fara.checked && (tel.value.replace(/\D/g, "").length < TEL_MIN || n > TEL_MAX) ? t["N14/2"] : "";
    }
    async function trimite() {
      const bad = lipsa();
      err.textContent = bad;
      if (bad || busy) return;
      busy = true;
      const p = f.pac !== null && ctx.patient(f.pac), name = p ? p.n : nume.value.trim().replace(/\s+/g, " "), number = !p && !fara.checked && numar(tel.value, ctx.clinic.prefix);
      const ob = { ...(p ? { pac: { id: p.id, c: p.c } } : { nou_pac: { nume: name, ...(number && { tel: number }), ...(dn.value && { dn: dn.value }) } }), ...(cer && { cer: cer.ob }) };
      const text = nota.value.trim(), nou = { la: laOf(f.zi, f.m), med: f.med, serv: f.serv, dur: f.dur, ...(text && { nota: text }), ...(!p && !ctx.me.med && { sms: sms.checked }) };
      const vezi = { n: name, p: p ? p.id : null, t: p ? p.t : number || "", sn: servicii().find((x) => x.id === f.serv)?.nume || "", d: f.dur };
      await pleaca(ctx, din, Object.assign(d, { op: "programeaza", ob, nou, vezi }), err, () => { c.dus = true; });
      busy = false;
    }
    form.append(banda, who, doctors, service, ore.el, go, marks);
    drawChoice();
    if (cer) drawCer(); else drawWho();
    ore.read();
    const drept = () => {
      docs = medici(ctx);
      if (!docs.some((m) => m.id === f.med)) Object.assign(f, { med: docs.length === 1 ? docs[0].id : "", m: null });
      drawChoice();
      ore.read(true);
    };
    /** Введённое — для возврата на экран; уже отправленное не возвращается. */
    const ciorna = () => (c.dus ? null : Object.assign(c, { f: { ...f }, scris: [nume, tel, dn, nota].map((x) => x.value), bife: [fara, sms].map((x) => x.checked) }));
    return { drept, ciorna, update: (what) => { if (what.some((x) => x.vid === "clinica")) drawChoice(); ore.update(what); cer?.update(what); }, close: () => { dead = true; cer?.close(); ore.close(); } };
  });
}

/** Отправить новое или вместо невошедшего и показать, что с ним. */
async function pleaca(ctx, din, d, err, dus = () => {}) {
  const ok = din ? await ctx.again(din.id, { ob: d.ob, era: d.era, nou: d.nou, vezi: d.vezi }) : (await ctx.send(d)).ok;
  if (ok) { dus(); ctx.go("asteapta", { id: ctx.last }, true); }
  else err.textContent = ctx.t.Z13;
}

// ---------- перенос ----------

/** `ctx.arg`: {zi, med, v} — визит из дня; {din} — невошедший перенос. */
export const muta = { mount(root, ctx) {
  const t = ctx.t;
  ctx.head({ title: t.V7, back: ctx.back });
  return gata(root, ctx, (form) => {
    const a = ctx.arg, din = a.din && ctx.sent.get(a.din), acum = din?.r?.acum, d = {};
    if (a.din && !din) return void ctx.back();
    const era = din ? (acum?.la ? { la: acum.la, med: acum.med } : din.era) : { la: laOf(a.zi, a.v.m), med: a.med };
    const viz = din ? din.ob.viz || { id: null } : { id: a.v.id, c: a.v.c }, ob = din ? din.ob : { viz }, dur = din ? din.vezi.d : a.v.d;
    const vezi = din ? din.vezi : { n: a.v.p?.n || "", p: a.v.p?.id ?? null, t: a.v.p?.t || "", sn: a.v.sn || "", d: dur, s: a.v.s, la: era.la, med: era.med };
    const can = ctx.clinic.serv?.find((x) => x.id === vezi.s)?.med, primesc = () => medici(ctx).filter((m) => m.id === era.med || !can || can.includes(m.id));
    let docs = primesc();
    const today = ctx.today(), zi0 = (din?.nou.la || era.la).slice(0, 10), f = { med: din?.nou.med || era.med, dur, zi: zi0 < today ? today : zi0, m: null };
    const doctors = h("div"), go = h("div", { class: "jos" }), err = h("p", { class: "err", role: "alert" });
    let busy = false;
    const same = () => laOf(f.zi, f.m) === era.la && f.med === era.med;
    const ore = orar(ctx, f, { viz, fara: a.din, ales: () => go.replaceChildren(...(f.m !== null && !same() ? [err, btn(say(t.V8, { zi: plain(f.zi), ora: hm(f.m) }), trimite, "", "button", "move")] : [])) });
    const drawDocs = () => doctors.replaceChildren(...(docs.length > 1 ? [h("h2", { class: "ur" }, t.N2), chips(docs, f.med, (id) => { f.med = id; drawDocs(); ore.read(); })] : []));
    async function trimite() {
      if (busy) return;
      busy = true;
      await pleaca(ctx, din, Object.assign(d, { op: "muta", ob, era, nou: { la: laOf(f.zi, f.m), med: f.med }, vezi }), err);
      busy = false;
    }
    form.append(h("section", { class: "card alr" }, tile(vezi.n), h("div", { class: "m" }, h("b", {}, vezi.n), vezi.sn && h("small", {}, vezi.sn),
      h("small", {}, say(t["V7/2"], { zi: plain(era.la.slice(0, 10)), ora: era.la.slice(11, 16), med: docName(ctx, era.med) })))), doctors, ore.el, go);
    drawDocs();
    ore.read();
    const drept = () => {
      docs = primesc();
      if (!docs.some((m) => m.id === f.med)) Object.assign(f, { med: docs[0]?.id || "", m: null });
      drawDocs();
      ore.read(true);
    };
    return { ...ore, drept };
  });
} };

const anuleaza = async (ctx, { viz, era, cine, vezi }, d = {}) => (await ctx.send(Object.assign(d, { op: "anuleaza", ob: { viz }, era, nou: { cine }, vezi }))).ok;

// ---------- отправленное: одно поручение ----------

/** Что стало с записью или переносом. `ctx.arg` — {id}. */
export const asteapta = { mount(root, ctx) {
  const t = ctx.t, box = h("div", { class: "ast" });
  let dead = false;
  root.append(box);

  /** Чья фиша, если номер уже был в картотеке: программа имени не присылает. */
  const altul = (o) => { const n = (o.vezi.t || "").replace(/\D/g, ""), p = n && ctx.find(n).rows.find((x) => x.t.replace(/\D/g, "") === n); return p ? p.n : phone(o.vezi.t, ctx.clinic?.prefix); };

  function draw() {
    if (dead) return;
    const all = ctx.sent.lista();
    let it = all.find(({ o }) => o.id === ctx.arg.id);
    // послали заново — следим за новым
    for (let x = it; x; x = all.find(({ o }) => o.loc === x.o.id)) it = x;
    if (!it || (!it.deschis && ["nu_a_intrat", "tarziu"].includes(it.s.k))) return ctx.go("zi");
    const { o, s, deschis } = it, neu = o.op === "programeaza", la = o.nou?.la;
    ctx.head({ title: neu ? t.N1 : o.op === "muta" ? t.V7 : t.V1, back: ctx.back });
    if (deschis) return box.replaceChildren(refuz(ctx, o, s));
    const fresh = ctx.line()?.cod === "proaspat", done = s.k === "intrat";
    const text = { in_telefon: t.N10, trimis: fresh ? t.N8 : neu ? t.N9 : t["S2/2"], intrat: la ? say(t.N11, { zi: plain(la.slice(0, 10)), ora: la.slice(11, 16), med: docName(ctx, o.nou.med) }) : t["por/intrat"] }[s.k] || vorba(t, s);
    box.replaceChildren(...[big(done ? "g" : s.k === "in_telefon" || !fresh ? "w" : "", done ? "check" : s.k === "in_telefon" ? "nonet" : "clock"), h("h2", { role: "status" }, text),
      done && o.r?.alt_nume && warn("user", "", say(t.N12, { nume: altul(o) })), done && o.r?.cabinet && warn("warn", "", t.N13),
      h("section", { class: "card alr" }, tile(o.vezi.n), h("div", { class: "m" }, h("b", {}, o.vezi.n), h("small", {}, ce(ctx, o)), o.vezi.sn && h("small", {}, o.vezi.sn)), !done && pill(t, s)),
      ["in_telefon", "trimis"].includes(s.k) && btn(t["Z14/3"], () => ctx.drop(o.id), "r"), btn(t["S32/2"], () => ctx.go("scrie", {}), "w", "button", "plus"),
      la && btn(t.S32, () => ctx.go("zi", { zi: la.slice(0, 10), med: o.nou.med }), "w", "button", "day")].filter(Boolean));
  }
  // уйти на другой экран можно, только когда этот уже встал
  if (ctx.sent.get(ctx.arg.id)) draw(); else setTimeout(() => !dead && ctx.go("zi"));
  return { update: draw, close: () => { dead = true; } };
} };

// ---------- «Trimise de pe telefon» ----------

export const trimise = { mount(root, ctx) {
  const t = ctx.t, box = h("div", { class: "tri" });
  let open = false;
  root.append(box);
  ctx.head({ title: t.S1, sub: ctx.me.nume, back: ctx.back });

  function draw() {
    const all = ctx.sent.lista(), ask = all.filter((x) => x.deschis), wait = all.filter((x) => waits(x.s)), done = all.filter((x) => x.s.k === "intrat"), shut = all.filter((x) => x.s.k === "inchis");
    if (!ask.length && !wait.length && !done.length && !shut.length) return box.replaceChildren(h("div", { class: "card gol", role: "status" }, h("p", {}, t["S1/t"])));
    const fold = done.length > 0 && h("details", { class: "fold", open }, h("summary", {}, h("span", {}, say(t.S33, { n: done.length })), icon("go", 20)), h("div", {}, done.map((x) => rand(ctx, x))));
    if (fold) fold.addEventListener("toggle", () => { open = fold.open; });
    box.replaceChildren(...[...ask.map(({ o, s }) => refuz(ctx, o, s)), ...wait.map((x) => rand(ctx, x)), fold, ...shut.map((x) => rand(ctx, x)), ask.length > 0 && h("p", { class: "fine c" }, t.S34)].filter(Boolean));
  }
  draw();
  return { update: draw };
} };

// ---------- действия визита ----------

/** Кнопки карточки визита. Живут, пока открыт визит: набранная заметка и открытый вопрос переживают перерисовку. `paint()` — перерисовать. */
export function fapte(ctx, a, paint) {
  const t = ctx.t, drafts = new Map(), area = h("textarea", { class: "in s", rows: 3, maxlength: NOTA_MAX, "aria-label": t.V4 }), err = h("p", { class: "err", role: "alert" });
  let writes = null, asks = false, busy = false, build = 0;

  /** Одно нажатие — одно поручение: пока прежнее такое же ждёт, второе не рождается. */
  const one = async (key, make) => {
    if (busy) return;
    if (!ctx.poate()) return void (err.textContent = t.Z11);
    busy = true;
    let d = drafts.get(key);
    if (!d || d.id) drafts.set(key, d = {});
    const ok = (await ctx.send(Object.assign(d, make))).ok;
    busy = false;
    err.textContent = ok ? "" : t.Z13;
    if (ok) { asks = false; writes = null; }
    paint();
  };
  const semne = (v) => ctx.sent.inZi({ zi: a.zi, med: a.med, viz: [v], n: build }).semne(v), last = (list, op) => list.find(({ o }) => o.op === op)?.o;
  const vezi = (v, med) => ({ n: v.p?.n || "", p: v.p?.id ?? null, t: v.p?.t || "", sn: v.sn || "", d: v.d, s: v.s, la: laOf(a.zi, v.m), med });
  const ob = (v) => ({ viz: { id: v.id, c: v.c } });
  const can = (v) => !v.tip && v.st !== "cancelled" && ctx.poate();

  return {
    /** Человек пишет заметку или отвечает на вопрос: карточку под ним не перерисовывать. */
    get ocupat() { return writes !== null; },
    /** Номер сборки карточки дня: по нему видно, учла ли она уже ответ программы. */
    set n(x) { build = x || 0; },
    /** Своё, что ещё ждёт по этому визиту. */
    astept: (v) => { const list = semne(v); return list.length > 0 && h("div", { class: "asl" }, list.map((x) => h("div", { class: "asr" }, icon("clock", 18), h("div", { class: "m" }, h("b", {}, x.o.op === "muta" ? ce(ctx, x.o) : ce(ctx, { ...x.o, vezi: {} })), h("small", {}, vorba(t, x.s))),
      ["in_telefon", "trimis"].includes(x.s.k) && h("button", { type: "button", class: "lk", onclick: () => ctx.drop(x.o.id) }, t["Z14/3"])))); },

    stare(v, med) {
      if (!can(v) || a.zi !== ctx.today()) return null;
      const list = semne(v), at = last(list, "stare")?.nou.st || v.st, order = ["waiting", "arrived", "done"], i = order.indexOf(at);
      if (!["confirmed", "waiting", "arrived"].includes(v.st) || last(list, "anuleaza") || at === "done") return null;
      return h("div", { class: "st3" }, order.map((st, k) => k >= i && h("button", { type: "button", "aria-pressed": String(k === i), disabled: k === i,
        onclick: () => one("stare", { op: "stare", ob: ob(v), nou: { st }, vezi: vezi(v, med) }) }, t[ST[st]])));
    },

    nota(v, med) {
      const mine = last(semne(v), "nota"), text = mine ? mine.nou.nota : v.nota || "";
      const edit = () => { writes = { was: text }; area.value = text; paint(); area.focus(); };
      if (!writes && (!can(v) || text.length > NOTA_MAX)) return text && [h("h2", { class: "ur" }, t.V4), h("section", { class: "card nt" }, text)];
      if (writes) {
        return [h("h2", { class: "ur" }, t.V4), h("section", { class: "card frm" }, area, err, h("div", { class: "two" }, btn(t["Z14/3"], () => { writes = null; err.textContent = ""; paint(); }, "w"), btn(t["V4/2"], async () => {
          const nota = area.value.trim(), was = writes.was;
          if (nota === was) { writes = null; return paint(); }
          one("nota", { op: "nota", ob: ob(v), era: { nota: await semn(was) }, nou: { nota }, vezi: vezi(v, med) });
        })))];
      }
      return [h("h2", { class: "ur" }, t.V4), h("button", { type: "button", class: "card nt ed" + (text ? "" : " gol0"), "aria-label": [t.V4, text].filter(Boolean).join(": "), onclick: edit }, text || icon("plus", 20))];
    },

    jos(v, med, now) {
      if (!can(v)) return null;
      const list = semne(v), today = ctx.today();
      if (["waiting", "arrived"].includes(v.st)) return a.zi === today ? h("p", { class: "fine" }, t.V11) : null;
      if (v.st !== "confirmed" || !(a.zi > today || (a.zi === today && v.m > (now ?? TOTAL))) || last(list, "muta") || last(list, "anuleaza") || last(list, "stare")) return null;
      const era = { la: laOf(a.zi, v.m), med }, cine = (who) => one("anuleaza", { op: "anuleaza", ob: ob(v), era, nou: { cine: who }, vezi: vezi(v, med) });
      if (asks) return h("section", { class: "card ask2" }, h("b", { role: "alert" }, t.V9), btn(t.V10, () => cine("pacient"), "r"), btn(t["V10/2"], () => cine("clinica"), "r"), btn(t["Z14/3"], () => { asks = false; paint(); }, "w"));
      return h("div", { class: "two" }, btn(t["V3/3"], () => ctx.go("muta", { zi: a.zi, med, v }), "w", "button", "move"), btn(t["V3/4"], () => { asks = true; paint(); }, "r"));
    },
    err,
  };
}
