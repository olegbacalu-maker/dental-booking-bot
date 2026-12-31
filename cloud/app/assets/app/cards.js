// Копия картотеки на телефоне: догон порциями, расшифровка, что держать и что стереть. На диск ложатся только шифровки.
const D = document.body.dataset;
const { openChei } = await import(D.seal);
const { ring, cardId, openCard, newer, sealRow, openRow } = await import(D.inel);
const { index } = await import(D.cauta);

export const PORTION = 200;                             // карточек на одну запись и один кадр
export const DAYS_BACK = 7, DAYS_ON = 30;
const DAYS_SENT = 31;                                   // дальше назад программа дней не шлёт
const KEEP_OPEN = 100, KEEP_FOR = 30 * 86400000;        // открытые фиши: сколько и как долго
const HAVE_MAX = 3000;                                  // номеров в запросе: тело — до 128 КиБ
const FRESH = 15 * 60000, LIMIT_HOLDS = 3600000;
const FORM = 1;                                         // форма карточек, которую понимает эта страница
const READY = "la_zi", FIRST = "prima", LIMIT = "prea_multe_fise";
const KEY_OF = { clinica: "fise", idx: "fise", fisa: "fise", cont: "cont", bani: "bani", cereri: "cereri" };

/** Кадр экрану между порциями; у спрятанной страницы кадры стоят, и ждать их одних значило бы замереть. */
export const frame = () => new Promise((ok) => {
  const t = setTimeout(ok, 120);
  if (!document.hidden) requestAnimationFrame(() => { clearTimeout(t); setTimeout(ok, 0); });
});

export const shift = (day, n) => new Date(Date.parse(day) + n * 86400000).toISOString().slice(0, 10);

/** Экран закрыт замком посреди приёма: дописывать нечем и некому. */
export class Closed extends Error {}

/** Копия одной клиники. `box` — {d, pair} из памяти; `db` — её база; `ask(путь, тело)` → {ok, code, data}; `today(миг)` — дата клиники. */
export function copy({ p, box, db, ask, today, now = Date.now, changed = () => {}, pause = frame }) {
  const who = { clinic: p.clinic, phone: p.id };
  let keys = {}, bundle = null, idx = index(), loaded = null, built = null, clinic = null, opened = [], meta = {}, shut = false;
  const st = { net: globalThis.navigator?.onLine !== false, heard: false, stare: "", prog: 0, n: 0, total: 0, code: "", limit: 0 };
  const disk = new Map(), vers = new Map(), subjects = new Map(), ids = new Map();
  const pulses = new Map(), ready = new Map(), people = new Map(), money = new Map();
  let lost = new Set(), bad = new Map(), kept = new Set();

  const alive = () => { if (shut) throw new Closed(); };
  const limited = () => now() - st.limit < LIMIT_HOLDS;
  const nameOf = (vid, med) => (vid === "zi" ? "zi:" + med : KEY_OF[vid]);
  const subject = (name, vid, pr = "") => ({ name, vid, pr });
  const label = (s) => `${s.vid}|${s.pr}`;
  const place = (k) => ({ store: k === "chei" ? "chei" : "rows", key: k === "chei" ? p.id : k, ...who });
  const sealed = async (k, body) => ({ k, ...(await sealRow(box.d, place(k), body)) });
  const unsealed = async (k) => { const row = await db.get("rows", k); return row ? openRow(box.d, place(k), row).catch(() => null) : null; };

  let chain = Promise.resolve();
  const inTurn = (f) => { const next = chain.then(f, f); chain = next.catch(() => {}); return next; };

  // ---------- ключи прав ----------

  const tags = () => new Set(Object.values(keys).flat().map((k) => k.t));

  async function setKeys(next) {
    const got = await ring(next.body, next.was.length ? await ring({ chei: next.was }) : {});
    alive();
    bundle = next;
    keys = got;
  }

  /** Карточки, ключа к которым больше нет: право сняли или поколение сменилось. */
  async function purge() {
    const ok = tags(), gone = [...disk].filter(([, c]) => !ok.has(c.t)).map(([id]) => id);
    if (gone.length) await erase(gone, false);
    for (const k of pulses.keys()) if (!Object.hasOwn(keys, k)) { pulses.delete(k); ready.delete(k); }
  }

  async function takeKeys() {
    const seen = bundle?.seq || 0, r = await ask(`chei?tel=${encodeURIComponent(p.id)}&have=${seen}`);
    if (!r.ok || !r.data?.ct) return r;
    const { seq, enc, ct, s } = r.data;
    const body = await openChei({ me: box.pair, from: p.pk, ...who, seq, seen, enc, ct, s }).catch(() => null);
    alive();
    if (!body) return { ok: false, code: "unknown" };
    const had = bundle ? [...bundle.was, ...bundle.body.chei] : [];
    const was = body.chei.map((c) => had.filter((x) => x.n === c.n && x.g < c.g).sort((a, b) => b.g - a.g)[0]).filter(Boolean);
    const next = { seq, body, was };
    await setKeys(next);
    await db.put("rows", await sealed("chei", next));
    await purge();
    return r;
  }

  /** Новое поколение доехало целиком и сюда тоже — прежний ключ уходит с телефона вместе с его карточками. */
  async function dropOld() {
    if (!bundle?.was.length || !bundle.was.every((w) => { const x = pulses.get(w.n); return x?.gata && x.g === keys[w.n][0].g; })) return;
    if (keys.fise && !await indexDone()) return;
    for (const s of await needed()) {
      const [next, ...old] = await idsOf(s);
      if (!disk.has(next) && old.some((id) => disk.has(id)) && (named(s) || pointed(s) || s.vid === "idx" || s.vid === "clinica")) return;
    }
    const next = { ...bundle, was: [] };
    await db.put("rows", await sealed("chei", next));
    const got = await ring(next.body);
    alive();
    bundle = next;
    keys = got;
    await purge();
  }

  // ---------- номера и версии ----------

  async function idOf(key, s) {
    const at = `${key.n}@${key.g}:${label(s)}`;
    if (!ids.has(at)) { const id = await cardId(key, s.vid, s.pr); ids.set(at, id); subjects.set(id, s); }
    return ids.get(at);
  }
  const idsOf = async (s) => { const out = []; for (const k of keys[s.name] || []) out.push(await idOf(k, s)); return out; };
  const heldId = async (s) => (await idsOf(s)).find((id) => disk.has(id));

  /** Карточка с диска; не открылась — просим её заново. */
  async function read(id) {
    const c = await db.get("cards", id), s = subjects.get(id), key = (keys[s?.name] || []).find((k) => k.t === c?.t && k.g === c?.g);
    if (!c || !key) return null;
    try {
      const body = await openCard(key, { clinic: p.clinic, vid: s.vid, predmet: s.pr, card: c });
      vers.set(id, { g: c.g, n: body.h.n });
      return body;
    } catch {
      disk.set(id, { ...disk.get(id), rev: null });
      return null;
    }
  }
  const version = async (id) => { if (!vers.has(id) && disk.has(id)) await read(id); return vers.get(id); };
  const usable = (body) => body && body.h.v <= FORM;

  // ---------- что должно лежать ----------

  /** Что называет `puls` ключа: номер сборки предмета или 0. */
  const named = (s) => pulses.get(s.name)?.r.get(label(s)) || 0;
  const pointed = (s) => !!pulses.get(s.name)?.gata
    && ((s.vid === "fisa" && !!idx.get(+s.pr)) || (s.vid === "cont" && money.get(+s.pr) === true));

  async function needed() {
    const out = [], add = (name, vid, pr) => { if (keys[name]) out.push(subject(name, vid, pr)); };
    const day = today(), pats = new Set(opened.map(([id]) => id));
    add("fise", "clinica"); add("fise", "idx"); add("cereri", "cereri");
    const headId = await heldId(subject("fise", "idx")), head = headId && await read(headId);
    if (usable(head)) {
      for (let i = 0; i < head.n; i++) add("fise", "idx", `${head.baza}|${i}`);
      for (let j = 0; j < head.urm; j++) add("fise", "idx", `${head.baza}|+${j}`);
    }
    // деньги — за всё, что шлёт программа: месяц длиннее недели, которую держит журнал
    for (let i = -DAYS_SENT; i <= 0; i++) add("bani", "bani", shift(day, i));
    let seen = 0;
    for (const name of Object.keys(keys).filter((n) => n.startsWith("zi:"))) {
      for (let i = -DAYS_BACK; i <= DAYS_ON; i++) {
        const s = subject(name, "zi", shift(day, i)), id = await heldId(s);
        out.push(s);
        if (!id) continue;
        if (!people.has(id)) { note(s, id, await read(id)); if (++seen % PORTION === 0) await pause(); alive(); }
        for (const pat of people.get(id) || []) pats.add(pat);
      }
    }
    for (const pat of pats) {
      const s = subject("fise", "fisa", String(pat));
      add(s.name, s.vid, s.pr);
      if (!keys.cont) continue;
      const id = await heldId(s);
      if (id && !money.has(pat)) { note(s, id, await read(id)); if (++seen % PORTION === 0) await pause(); alive(); }
      if (money.get(pat)) add("cont", "cont", String(pat));
    }
    return out;
  }

  /** Что карточка говорит о других: чьи фиши нужны дню и есть ли у фиши деньги. */
  function note(s, id, body) {
    if (s.vid === "zi") people.set(id, usable(body) ? [...new Set((body.viz || []).map((v) => v.p?.id).filter(Boolean))] : []);
    if (s.vid === "fisa" && usable(body)) money.set(+s.pr, body.cont === true);
  }

  // ---------- приём ----------

  async function erase(gone, remember = true) {
    const rows = [];
    if (remember) {
      for (const id of gone) await version(id);
      const old = await unsealed("sterse") || {}, next = { ...old };
      for (const id of gone) if (vers.has(id)) next[id] = [vers.get(id).g, vers.get(id).n];
      rows.push(await sealed("sterse", Object.fromEntries(Object.entries(next).sort((a, b) => b[1][1] - a[1][1]).slice(0, 2000))));
    }
    alive();
    await db.save({ gone, rows });
    for (const id of gone) {
      disk.delete(id); people.delete(id);
      const s = subjects.get(id);
      if (s?.vid === "fisa") money.delete(+s.pr);
    }
  }

  function notePulse(s, g, body) {
    const was = pulses.get(s.name);
    if (was && newer(was, { g, n: body.h.n })) return;
    pulses.set(s.name, { g, n: body.h.n, at: body.at, gata: body.gata === true, r: new Map(body.r || []) });
  }

  async function takePortion(cards) {
    const put = [], fresh = [];
    for (const c of cards) {
      const s = subjects.get(c.id), key = (keys[s?.name] || []).find((k) => k.t === c.t && k.g === c.g);
      if (!key) continue;             // об этом номере не спрашивали или права уже нет
      let body;
      try { body = await openCard(key, { clinic: p.clinic, vid: s.vid, predmet: s.pr, card: c }); } catch { bad.set(c.id, (bad.get(c.id) || 0) + 1); continue; }
      const next = { g: c.g, n: body.h.n }, had = await version(c.id);
      if (had && newer(had, next)) { lost.add(c.id); continue; }
      put.push({ id: c.id, t: c.t, g: c.g, s: c.s, rev: c.rev, iv: c.iv, ct: c.ct });
      fresh.push([s, c, next, body]);
    }
    if (!put.length) return [];
    for (const [s, c, , body] of fresh) if (s.vid === "puls") notePulse(s, c.g, body);
    alive();
    await db.save({ cards: put });
    for (const [s, c, next, body] of fresh) {
      disk.set(c.id, { t: c.t, g: c.g, rev: c.rev });
      vers.set(c.id, next);
      for (const m of [bad, lost, kept]) m.delete(c.id);
      if (s.vid === "clinica" && usable(body)) clinic = body;
      note(s, c.id, body);
    }
    return fresh.map(([s]) => s);
  }

  async function take(data) {
    const isPulse = (c) => subjects.get(c.id)?.vid === "puls";
    const cards = [...data.cards.filter(isPulse), ...data.cards.filter((c) => !isPulse(c))];
    for (let i = 0; i < cards.length; i += PORTION) {
      const got = await takePortion(cards.slice(i, i + PORTION));
      if (got.length) changed(got);
      await pause();
      alive();
    }
    if (st.stare === READY) for (const id of data.gone) if (disk.has(id)) kept.add(id);
    await dropGone();
  }

  /** Сервер сказал «такой нет»: верим, только когда и `puls` её не называет, иначе держим своё. */
  async function dropGone() {
    // куски прежней основы нужны, пока новая не собрана: по ним ищут без сети
    const done = await indexDone();
    const gone = [...kept].filter((id) => { const s = subjects.get(id); return s && !named(s) && !pointed(s) && (done || s.vid !== "idx"); });
    for (const id of gone) kept.delete(id);
    if (gone.length) { const s = gone.map((id) => subjects.get(id)); await erase(gone); changed(s); }
  }

  /** Есть ли у клиники то, чего телефону не отдали: `puls` зовёт новее или на карточку указывает другая. */
  async function missing(s) {
    const ks = keys[s.name];
    if (!ks) return null;
    // пульс говорит о карточках своего поколения: при смене ключей прежняя карточка ещё верна
    const key = ks.find((k) => k.g === pulses.get(s.name)?.g) || ks[0], id = await idOf(key, s);
    if (lost.has(id)) return id;
    if (key !== ks[0] && disk.has(await idOf(ks[0], s))) return null;
    const n = named(s), have = await version(id), part = s.vid === "idx" && s.pr !== "";
    if ((n && (!disk.has(id) || have.n < n)) || (!disk.has(id) && !await heldId(s) && (part || pointed(s)))) return id;
    return null;
  }

  /** Спросить номера, пока ответ не дочитан; → первый ответ или отказ. */
  async function fetchAll(list) {
    let first = null;
    for (let i = 0; i < list.length; i += HAVE_MAX) {
      const part = list.slice(i, i + HAVE_MAX);
      for (;;) {
        const have = [], want = [];
        for (const id of part) { const rev = disk.get(id)?.rev; if (Number.isSafeInteger(rev)) have.push([id, rev]); else want.push(id); }
        const r = await ask("copy/get", { tel: p.id, have, want });
        alive();
        // дневной предел: не приехало то, что под ключом картотеки, — фиши и указатель; прочее уже здесь
        if (r.code === LIMIT) { st.limit = now(); break; }
        if (!r.ok) return r;
        first ||= r;
        await take(r.data);
        if (!r.data.rest) break;
        if (!r.data.cards.length) return { ok: false, code: "unknown" };
      }
    }
    return first || { ok: true, data: {} };
  }

  /** Серия запросов до конца. `all` — всё, что держим; иначе одни пульсы и то, чего они хватились. */
  async function series(all) {
    const asked = new Map();
    let first = null;
    lost = new Set(); bad = new Map();
    if (all) st.limit = 0;
    for (let round = 0; round < 20; round++) {
      const list = [], ask1 = (id, most = 1) => { if ((asked.get(id) || 0) < most) { asked.set(id, (asked.get(id) || 0) + 1); list.push(id); } };
      if (!round) for (const name of Object.keys(keys)) for (const id of await idsOf(subject(name, "puls"))) ask1(id);
      if (round || all) {
        for (const s of await needed()) {
          const held = await heldId(s), now1 = await missing(s);
          if (all) for (const id of held ? [held, await idOf(keys[s.name][0], s)] : await idsOf(s)) ask1(id);
          if (now1) ask1(now1, 2);
          for (const id of await idsOf(s)) if (bad.get(id) === 1) ask1(id, 2);
        }
      }
      if (!list.length) break;
      const r = await fetchAll(list);
      if (!r.ok) return r;
      first ||= r;
      await dropGone();
      await build();
    }
    const still = new Set();
    for (const s of await needed()) { const id = await missing(s); if (id) still.add(id); }
    lost = still;
    await dropOld();
    return first || { ok: true, data: {} };
  }

  /** Указатель собран по той голове, что лежит на диске, и новее её сервер не называл. */
  async function indexDone() {
    const head = await headNow();
    return !!head && !await missing(subject("fise", "idx")) && loaded?.baza === head.baza && loaded.urm === head.urm;
  }

  /** Час копии двигается, когда приехало названное пульсом: у картотеки — весь указатель, иначе «не найдено» сказали бы о новом человеке. */
  async function settle() {
    const done = !keys.fise || (await indexDone() && !await missing(subject("fise", "clinica")));
    for (const [name, x] of pulses) if (x.gata && (done || name !== "fise")) ready.set(name, x.at);
    await db.put("rows", await sealed("gata", Object.fromEntries(ready)));
  }

  /** Стереть то, что телефону держать незачем. */
  async function tidy() {
    const keep = new Set();
    for (const name of Object.keys(keys)) for (const id of await idsOf(subject(name, "puls"))) keep.add(id);
    for (const s of await needed()) { const id = await heldId(s); if (id) keep.add(id); }
    const whole = await heldId(subject("fise", "idx")).then((id) => id && read(id)).then((h) => h?.baza === loaded?.baza);
    const gone = [...disk.keys()].filter((id) => !keep.has(id) && (whole || subjects.get(id)?.vid !== "idx"));
    if (gone.length) await erase(gone);
  }

  // ---------- указатель ----------

  /** Указатель меняется целиком: пока новая основа не дочитана, ищем по прежней — и после перезапуска тоже. */
  async function build() {
    if (!await buildBy(await headNow()) && !loaded && built) await buildBy(built);
  }
  const headNow = async () => { const id = await heldId(subject("fise", "idx")), head = id && await read(id); return usable(head) ? head : null; };

  async function buildBy(head) {
    const read1 = async (pr) => { const id = await heldId(subject("fise", "idx", pr)); return id ? read(id) : null; };
    if (!head) return false;
    const prefix = clinic?.prefix || "";
    let cur = loaded, into = idx;
    if (!cur || cur.baza !== head.baza || cur.prefix !== prefix) {
      into = index(prefix);
      cur = { baza: head.baza, prefix, urm: 0 };
      for (let i = 0; i < head.n; i++) {
        const part = await read1(`${head.baza}|${i}`);
        if (!usable(part)) return false;
        into.add(part.rand, part.sters);
        await pause();
        alive();
      }
    }
    for (; cur.urm < head.urm; cur.urm++) {
      const part = await read1(`${head.baza}|+${cur.urm}`);
      if (!usable(part)) break;
      into.add(part.rand, part.sters);
    }
    alive();
    idx = into;
    loaded = cur;
    if (built?.baza !== cur.baza || built.urm !== cur.urm) {
      built = { baza: cur.baza, n: head.n, urm: cur.urm };
      await db.put("rows", await sealed("idx", built));
    }
    changed([subject("fise", "idx")]);
    return true;
  }

  // ---------- вход, догон, чтение ----------

  /** Поднять копию с диска сразу после PIN: сети не нужно. */
  async function load() {
    for (const c of await db.all("cards")) disk.set(c.id, { t: c.t, g: c.g, rev: c.rev });
    for (const m of await db.all("meta")) meta[m.k] = m.v;
    st.stare = meta.sync?.stare || "";
    st.limit = meta.sync?.limit || 0;
    kept = new Set(meta.sync?.kept || []);
    const row = await unsealed("chei");
    if (row) await setKeys(row);
    alive();
    for (const [id, [g, n]] of Object.entries(await unsealed("sterse") || {})) vers.set(id, { g, n });
    for (const [name, at] of Object.entries(await unsealed("gata") || {})) ready.set(name, at);
    opened = (await unsealed("deschise") || []).filter(([, at]) => now() - at < KEEP_FOR);
    for (const name of Object.keys(keys)) {
      const s = subject(name, "puls");
      for (const key of [...keys[name]].reverse()) { const id = await idOf(key, s), body = disk.has(id) && await read(id); if (usable(body)) notePulse(s, key.g, body); }
    }
    const id = keys.fise && await heldId(subject("fise", "clinica")), body = id && await read(id);
    if (usable(body)) clinic = body;
    built = await unsealed("idx");
    await build();
  }

  const refused = (r) => { Object.assign(st, { net: !r.net, heard: false, code: r.net ? "" : r.code }); return r; };

  /** Один догон: дешёвый вопрос «что изменилось», потом связка, потом карточки. → {ok, code}. */
  async function sync() {
    const r = await ask("copy/cur?tel=" + encodeURIComponent(p.id));
    alive();
    if (!r.ok) return refused(r);
    const c = r.data, was = meta.sync || {};
    Object.assign(st, { net: true, heard: true, code: "", stare: c.stare, prog: Date.parse(c.prog_at || "") || 0, n: c.n || 0, total: c.total || 0 });
    if (c.chei > (bundle?.seq || 0) || !bundle) {
      const k = await takeKeys();
      if (!k.ok) return refused(k);
    }
    if (!bundle) return { ok: true };
    const day = today(), same = (...f) => f.every((x) => was[x] === c[x]);
    const files = same("cur", "epoca", "stare") && was.chei === bundle.seq && was.day === day && (!was.limit || limited());
    if (files && same("puls")) return { ok: true };
    if (was.epoca !== c.epoca || c.cur < was.cur) for (const [id, x] of disk) disk.set(id, { ...x, rev: null });
    const got = await series(!files);
    if (!got.ok) return refused(got);
    await settle();
    if (!files) await tidy();
    // `cur` — из первого ответа серии: что изменилось, пока её дочитывали, приедет в следующий раз
    const sync1 = { cur: files ? c.cur : got.data.cur ?? c.cur, puls: c.puls, epoca: c.epoca, stare: c.stare, chei: bundle.seq, day, limit: st.limit, kept: [...kept] };
    alive();
    await db.put("meta", { k: "sync", v: sync1 });
    meta.sync = sync1;
    changed([]);
    return { ok: true };
  }

  async function open(vid, pr = "", med = "") {
    const s = subject(nameOf(vid, med), vid, String(pr)), out = (cod, body = null) => ({ cod, body });
    if (!keys[s.name]) return out("drept");     // «записей нет» о чужом дне было бы неправдой
    const look = async () => { const id = await heldId(s); return id ? read(id) : null; };
    let body = await look(), no = null;
    if (!body && (named(s) || pointed(s) || !pulses.get(s.name)?.gata || (vid === "fisa" && !loaded))) {
      no = await inTurn(async () => { alive(); return fetchAll(await idsOf(s)); });
      if (no.ok) { no = null; body = await look(); } else refused(no);
    }
    if (body && !usable(body)) return out("noua");
    if (body) {
      if (vid === "fisa") await touch(+pr);
      return out(await missing(s) ? "neprimit" : "", body);
    }
    if (no && !no.net) return out(no.code);
    if (vid === "fisa" && limited()) return out(LIMIT);
    if (named(s) || pointed(s)) return out(no ? "lipsa" : "neprimit");
    if (vid === "zi" && s.pr < shift(today(), -DAYS_SENT)) return out("departe");
    if (pulses.get(s.name)?.gata) return out("nu_e");
    return out(no ? "lipsa" : "se_pregateste");
  }

  /** Касса по дням → [[день, сумма или null]]. Ноль — оплат не было, null — телефон не знает: разное. Сеть не нужна. */
  async function bani(from, to) {
    const out = [], x = pulses.get("bani"), at = x?.gata ? x.at : ready.get("bani"), until = at ? today(at) : "";
    for (let d = from; d <= to; d = shift(d, 1)) {
      const s = subject("bani", "bani", d), id = await heldId(s), body = id && await read(id), n = named(s);
      alive();
      // не названа полной копией — оплату дня удалили; неполная (сверка идёт каждый день) о лежащей карточке не судит
      const gone = !n && d <= until && !(body && (!x?.gata || body.h.at > x.at));
      out.push([d, gone ? 0 : usable(body) && !await missing(s) ? body.total : null]);
    }
    return out;
  }

  /** Последние открытые фиши телефон держит и без визита. */
  async function touch(id) {
    opened = [[id, now()], ...opened.filter(([x]) => x !== id)].slice(0, KEEP_OPEN);
    await db.put("rows", await sealed("deschise", opened));
  }

  /** Строка копии: час берётся только из `puls`; «не отвечает» — лишь когда сервер только что сам это сказал. */
  function line() {
    const at = Object.keys(keys).length && Object.keys(keys).every((k) => ready.has(k)) ? Math.min(...Object.keys(keys).map((k) => ready.get(k))) : 0;
    const age = now() - at, talks = now() - st.prog < FRESH;
    if (!at) return { cod: st.net ? "se_pregateste" : "fara_net", at, n: st.n, total: st.total };
    if (!st.net) return { cod: "fara_net", at };
    if (age < FRESH) return { cod: "proaspat", at, acum: age < 60000 };
    if (limited() || (!st.heard && st.code)) return { cod: "ora", at };
    return { cod: talks || !st.heard ? "se_aduce" : "vechi", at };
  }

  function close() {
    shut = true;
    idx.clear();
    keys = {}; bundle = null; clinic = null; loaded = built = null; opened = []; box = null; idx = index();
    for (const m of [vers, subjects, ids, pulses, ready, people, money]) m.clear();
  }

  return { load, sync: () => inTurn(() => { alive(); return sync(); }), card: open, bani, line, close, find: (q, n) => idx.find(q, n), patient: (id) => idx.get(id),
    recent: () => opened.map(([id]) => idx.get(id)).filter(Boolean), size: () => idx.size(), limited, whole: () => !!loaded, clinic: () => clinic, names: () => Object.keys(keys),
    om: () => bundle?.body.om || "", nume: () => bundle?.body.nume || "", state: st, FIRST };
}
