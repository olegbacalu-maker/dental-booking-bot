// Поручения этого телефона: очередь, порядок, ответы программы, отзыв и пачка просмотров. На диск ложатся только шифровки.
const D = document.body.dataset;
const { newId, sealPorunca, openRasp } = await import(D.seal);
const { sealRow, openRow } = await import(D.inel);

const DAY = 86400000, KEEP = 14 * DAY;                  // столько живёт поручение и у сервера, и на экране
const ASK_FOR = 16 * DAY, ASK_MAX = 200;                // спрашиваем дольше: срок сервер считает по своим часам
const SLOW = 5 * 60000;                                 // опрос, когда всё отвечено, и пачка просмотров
const LOT = 50;
export const NOTA_MAX = 300, NUME_MAX = 80;
const DEAD = ["id_taken", "too_big"];                   // сервер этого поручения не возьмёт никогда: за ним стоят остальные
const HUSH = ["renunta", "gata"];                       // служебные: человек видит их действие, а не их самих
/** Отказы, о которых спрашивают и в клинике: закрываются поручением `gata`, прочие — только на телефоне. */
const ASKED = ["programeaza", "muta", "anuleaza", "cerere"];

const hex = async (text, n) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))).slice(0, n), (b) => b.toString(16).padStart(2, "0")).join("");
/** Отпечаток прежней заметки для `era`; заметки не было — пусто. */
export const semn = async (nota) => (nota ? hex(nota, 8) : "");
const amp = (st, luat, ct) => hex(`${st}|${luat ? 1 : 0}|${ct || ""}`, 4);

/** Тело поручения: поля в порядке договора, пустых нет. */
export function corp({ op, nr, prec, ora, ob, era, nou, in_loc }) {
  const body = { v: 1, op, nr, prec, ora, ob, era, nou, in_loc };
  for (const k of Object.keys(body)) if (body[k] === undefined || body[k] === null) delete body[k];
  return body;
}

// ---------- что с поручением ----------

const NOT_IN = ["nu_a_intrat", "tarziu"];
/** Отзыв, который ещё в силе: программа не взяла прежний — отозвать можно снова. */
function retras(all, id) {
  const off = all.filter((x) => x.op === "renunta" && x.ob.por === id).pop(), said = off && stare(off, []);
  return off && (said.cod === "deja" || !NOT_IN.includes(said.k)) ? off : null;
}

/** → {k, cod?, luat?, de?, deja?}: `k` — состояние для экрана. Отозвано и исполнено — только со слов программы. */
export function stare(o, all) {
  if (o.st === "sters") return { k: "sters" };
  const off = retras(all, o.id);
  if (off) {
    const said = stare(off, []);
    if (said.k === "intrat") return { k: "renuntat" };
    if (said.cod === "deja") return { k: "nu_a_intrat", cod: "deja", viz: off.r.viz };
    return { k: "se_retrage" };
  }
  if (o.r) return o.r.cod === "ok" ? { k: "intrat" } : o.r.cod === "inchis" ? { k: "inchis", de: o.r.de } : { k: "nu_a_intrat", cod: o.r.cod };
  if (o.cod) return { k: "nu_a_intrat", cod: o.cod };
  if (o.st === "necitit") return { k: "nu_a_intrat", cod: "necitit" };
  if (o.st === "tarziu") return { k: "tarziu", luat: !!o.luat };
  return { k: !o.acc ? "in_telefon" : o.luat ? "luat" : "trimis" };
}
const WAITS = ["in_telefon", "trimis", "luat", "se_retrage"];
export const waits = (s) => WAITS.includes(s.k);
/** Закрыто человеком: ответил «Rămâne» или послал новое вместо него. */
const shutBy = (o, all) => !!o.inchis || all.some((x) => (x.op === "gata" && x.ob.por === o.id) || x.loc === o.id);

/** Список экрана: {o, s, deschis}; служебных, снятых и стёртых в нём нет. Новые первыми. */
export function lista(all) {
  return all.filter((o) => !HUSH.includes(o.op) && o.st !== "sters").map((o) => { const s = stare(o, all); return { o, s, astept: waits(s), deschis: NOT_IN.includes(s.k) && !shutBy(o, all) }; })
    .filter(({ s }) => s.k !== "renuntat").sort((a, b) => b.o.k - a.o.k);
}

const sameVisit = (ob, v) => !!ob.viz && ob.viz.id === v.id && ob.viz.c === v.c;
const minute = (la) => Number(la.slice(11, 13)) * 60 + Number(la.slice(14, 16));
/** Исполнено, но карточка дня старше ответа: визит в ней ещё прежний. */
const early = (o, n) => o.r?.cod === "ok" && o.at + SLOW > Date.now() && !(n > o.r.n);

/** Своё в дне врача: `noi` — записи и переносы сюда, которых в карточке ещё нет; `semne(v)` — чего ждёт стоящий визит. `n` — номер сборки карточки. */
export function inZi(all, { zi, med, viz = [], n = 0 }) {
  const live = lista(all).filter(({ o, s }) => waits(s) || (s.k === "intrat" && early(o, n)));
  const noi = live.filter(({ o }) => ["programeaza", "muta"].includes(o.op) && o.nou.med === med && o.nou.la.slice(0, 10) === zi
    && !viz.some((v) => v.x === o.id || (o.r?.viz && v.id === o.r.viz.id && v.c === o.r.viz.c && v.m === minute(o.nou.la))))
    .map(({ o, s }) => ({ o, s, m: minute(o.nou.la), d: o.vezi.d }));
  return { noi, semne: (v) => live.filter(({ o }) => sameVisit(o.ob, v) || (o.ob.por && v.x === o.ob.por)) };
}

// ---------- очередь ----------

/** Поручения одного телефона. `box` — {d, pair} из памяти; `db` — база клиники; `ask(путь, тело)` → {ok, code, net, data}. */
export function coada({ p, box, db, ask, now = Date.now, changed = () => {} }) {
  const who = { clinic: p.clinic, phone: p.id }, all = new Map(), writing = new Map(), saving = new Map(), saved = new Map();
  // предел очереди копии дня не касается: поручения и просмотры ждут каждый свой срок
  const pauza = { p: 0, v: 0 }, later = (fel, r) => { pauza[fel] = now() + 1000 * (r.peste || 60); };
  let shut = false, asked = 0, opened = 0, busy = null, more = false, disk = Promise.resolve(), beat = 0;

  const list = () => [...all.values()].sort((a, b) => a.k - b.k);
  const alive = () => { if (shut) throw new Error("shut"); };
  const unsent = (o) => !o.acc && !o.cod && o.st !== "sters";
  const store = async (s, id, body, more = {}) => db.put(s, { id, ...more, ...(await sealRow(box.d, { store: s, key: id, ...who }, body)) });
  // `t` лежит открыто: сколько пропадёт неотправленного, спрашивают и до PIN
  /** Записи идут одна за другой и берут последнее: обогнавшая старая вернула бы прежнее. */
  function save(o) {
    all.set(o.id, o);
    saved.set(o.id, ++beat);
    saving.set(o.id, (saving.get(o.id) || 0) + 1);
    const job = disk.then(async () => {
      const last = all.get(o.id) || (shut && o);     // замок сразу за нажатием: поручение всё равно ложится на диск
      if (last) await store("porunci", o.id, last, { t: unsent(last) && !HUSH.includes(last.op) ? 1 : 0 });
    }).finally(() => { const n = saving.get(o.id) - 1; if (n) saving.set(o.id, n); else saving.delete(o.id); });
    disk = job.catch(() => {});
    return job;
  }
  const edit = (id, part) => { const o = all.get(id); return o ? save({ ...o, ...part }) : Promise.resolve(); };
  const drop = (id) => { all.delete(id); disk = disk.then(() => db.del("porunci", id)).catch(() => {}); return disk; };
  const read = async (s) => {
    const out = [];
    for (const row of await db.all(s)) { const o = await openRow(box.d, { store: s, key: row.id, ...who }, row).catch(() => null); if (o) out.push(o); }
    return out;
  };

  /** Очередь общая у двух окон приложения: печатает и шлёт одно, перечитав диск. */
  const alone = (f) => (globalThis.navigator?.locks ? navigator.locks.request("porunci-" + p.id, f) : f());

  async function refresh() {
    await disk;
    const from = beat, had = new Set(all.keys()), keep = new Set(saving.keys()), rows = await read("porunci");
    alive();
    const own = (id) => keep.has(id) || saved.get(id) > from, seen = new Set(rows.map((o) => o.id));
    // снятое, пока читали диск, с него не возвращаем
    for (const o of rows) if (!own(o.id) && (all.has(o.id) || !had.has(o.id))) all.set(o.id, o);
    for (const id of had) if (!seen.has(id) && !own(id)) all.delete(id);
  }

  /** Старое — с телефона; у последнего принятого остаётся номер: на него ссылается следующее. */
  async function prune() {
    const rows = list(), last = rows.filter((o) => o.dus).sort((a, b) => b.nr - a.nr)[0];
    const asks = new Set(lista(rows).filter((x) => x.deschis && x.s.k === "tarziu").map((x) => x.o.id));
    for (const o of rows) {
      // без ответа и «не дошло» сами не исчезают; отзыв живёт не меньше отозванного, иначе оно ушло бы
      if (waits(stare(o, rows)) || asks.has(o.id) || (o.op === "renunta" && all.has(o.ob.por))) continue;
      if (now() - Math.max(o.at || o.ora, retras(rows, o.id)?.at || 0) < KEEP) continue;
      if (o !== last) await drop(o.id); else if (o.st !== "sters") await save(bare(o));
    }
  }
  const final = (o) => !!o.r || !!o.cod || ["necitit", "tarziu", "sters"].includes(o.st);
  const bare = ({ id, k, nr, ora, dus, acc, amp: a }) => ({ id, k, nr, ora, dus, acc, amp: a, st: "sters", op: "", ob: {}, vezi: {} });

  async function load() {
    await refresh();
    await prune();
    opened = (await read("vazut")).length ? now() - SLOW : 0;
  }

  /** Новое поручение. Второе нажатие несёт тот же `id` и получает то же поручение. */
  function pune(d) {
    alive();
    d.id ||= newId();
    if (writing.has(d.id)) return writing.get(d.id);
    if (all.has(d.id)) return Promise.resolve(all.get(d.id));
    const o = { id: d.id, k: Math.max(0, ...list().map((x) => x.k)) + 1, op: d.op, ora: now(), ob: d.ob, era: d.era, nou: d.nou, in_loc: d.in_loc, loc: d.loc || d.in_loc, vezi: d.vezi || {} };
    const done = (async () => {
      all.set(o.id, o);
      try { await save(o); } catch (e) { all.delete(o.id); throw e; } finally { writing.delete(o.id); }
      changed();
      return o;
    })();
    writing.set(o.id, done);
    return done;
  }

  // ---------- отправка ----------

  // и когда отзыва не взяли: человек от поручения отказался, само оно не уйдёт
  const parent = (o) => o.op !== "renunta" && list().some((x) => x.op === "renunta" && x.ob.por === o.id);
  /** Следующее к отправке: отзыв — вне очереди, отозванное не шлём вовсе. */
  const next = () => list().filter((o) => unsent(o) && !parent(o) && !writing.has(o.id)).sort((a, b) => (b.op === "renunta") - (a.op === "renunta") || a.k - b.k)[0];

  async function seal(o) {
    const rows = list(), prev = rows.filter((x) => x.dus).sort((a, b) => b.nr - a.nr)[0];
    const nr = Math.max(0, ...rows.map((x) => x.nr || 0)) + 1, body = corp({ ...o, nr, prec: prev?.id });
    const { enc, ct } = await sealPorunca({ to: p.pk, me: box.pair, ...who, id: o.id, body });
    alive();
    if (!all.has(o.id)) return null;     // «Renunță» нажали, пока печатали
    // на диск раньше сети: оборвись ответ, повтор обязан послать те же байты
    await edit(o.id, { nr, plic: { s: 1, enc, ct } });
    alive();
    return all.get(o.id);
  }

  const slow = (r) => r.code === "slow_down";
  async function trimite() {
    for (let o = next(); o; o = next()) {
      // отзыв места в очереди не занимает, он его освобождает
      if (now() < pauza.p && o.op !== "renunta") return { ok: false, code: "slow_down" };
      if (!o.plic) o = await seal(o);
      if (!o) continue;
      const r = await ask("porunci", { tel: p.id, id: o.id, fel: "p", varsta: Math.max(0, Math.floor((now() - o.ora) / 1000)), ...o.plic, ...(o.op === "renunta" ? { retrage: o.ob.por } : {}) });
      alive();
      if (r.ok) await edit(o.id, { acc: true, dus: true, plecat: now(), st: r.data.st, amp: await amp(r.data.st, false, "") });
      else if (DEAD.includes(r.code)) await edit(o.id, { cod: r.code });
      else { if (slow(r)) later("p", r); return r; }
      alive();
      changed();
    }
    return { ok: true };
  }

  /** Ответ программы: содержимое решает само, слово сервера — только без него. Прежний ответ нового не перекроет. */
  async function primit(x) {
    const o = all.get(x.id);
    if (!o) return;
    let r = o.r;
    if (x.ct) {
      const got = await openRasp({ me: box.pair, from: p.pk, ...who, id: o.id, enc: x.enc, ct: x.ct, s: x.s }).catch(() => null);
      if (!got || !Number.isSafeInteger(got.n) || typeof got.cod !== "string") return;
      if (!r || got.n > r.n) r = got;
    }
    alive();
    const part = { st: x.st, luat: !!x.luat, r, at: r !== o.r || (x.st !== o.st && ["necitit", "tarziu"].includes(x.st)) ? now() : o.at, amp: await amp(x.st, x.luat, x.ct) };
    if (x.st === "sters") await save(bare({ ...o, ...part })); else await edit(o.id, part);
  }

  /** Срок у сервера вышел, а ответа нет: он его стёр или потерял само поручение. */
  const mut = (o) => !!o?.acc && !final(o) && now() - (o.plecat || o.ora) >= ASK_FOR;

  async function afla() {
    const am = list().filter((o) => o.acc && (!final(o) || now() - o.ora < ASK_FOR)).sort((a, b) => final(a) - final(b) || b.k - a.k).slice(0, ASK_MAX).map((o) => [o.id, o.amp]);
    if (!am.length) return { ok: true };
    const r = await ask("porunci/stare", { tel: p.id, am });
    alive();
    if (!r.ok) return r;
    asked = now();
    for (const x of r.data.rand || []) { await primit(x); alive(); }
    // могло и войти: `luat` велит проверить журнал, а не говорит «ничего не изменилось»
    const lipsa = (r.data.lipsa || []).map((id) => all.get(id)).filter((o) => o?.plic && o.st !== "tarziu"), silent = am.map(([id]) => all.get(id)).filter(mut), lost = lipsa.filter((o) => !mut(o));
    for (const o of silent) { await edit(o.id, { st: "tarziu", luat: true, at: now() }); alive(); }
    for (const o of lost) { await edit(o.id, { acc: false }); alive(); }
    if (r.data.rand?.length || lost.length || silent.length) changed();
    // отказ уже на экране: уведомление о нём не нужно; не дошло — придёт лишнее, и только
    const came = new Set((r.data.rand || []).map((x) => x.id));
    for (const { o } of lista(list()).filter((x) => x.deschis && came.has(x.o.id))) { await ask("porunci/seen", { tel: p.id, id: o.id }); alive(); }
    return lost.length ? trimite() : { ok: true };
  }

  const open = () => list().some((o) => o.acc && !final(o));

  /** Один проход: отправить, что лежит, и спросить об ответах. → последний отказ сервера или {ok: true}. */
  function bate() {
    if (busy) more = true;               // нажали посреди прохода: он пойдёт ещё раз, не дожидаясь следующего
    busy ||= alone(async () => {
      for (;;) {
        more = false;
        await refresh();
        let r = await trimite();
        if ((r.ok || slow(r)) && (open() || now() - asked >= SLOW)) { const said = await afla(); if (!said.ok) r = said; }
        if (r.ok) r = await pachet();
        if (!(r.ok || slow(r)) || !more) return r;
      }
    }).catch((e) => { if (!shut) throw e; return { ok: true }; }).finally(() => { busy = null; });
    return busy;
  }

  // ---------- просмотры ----------

  /** Открыли фишу. Уходит пачкой; человеку об этом не говорим. */
  async function vazut({ id, c }) {
    const key = newId();
    opened ||= now();
    await store("vazut", key, { key, pac: { id, c, ora: now() } });
  }

  async function pachet() {
    if (!opened || now() - opened < SLOW || now() < pauza.v) return { ok: true };
    opened = 0;                          // фиша, открытая во время отправки, заведёт счёт заново
    for (;;) {
      const rows = await read("vazut"), inLot = new Set(rows.flatMap((x) => x.din || [])), one = rows.filter((x) => x.pac && !inLot.has(x.key)).sort((a, b) => a.pac.ora - b.pac.ora).slice(0, LOT);
      let lot = rows.find((x) => x.plic);
      alive();
      if (!lot && !one.length) break;
      if (!lot) {
        const key = newId(), { enc, ct } = await sealPorunca({ to: p.pk, me: box.pair, ...who, id: key, body: { v: 1, op: "vazut", ob: { pac: one.map((x) => x.pac) } } });
        alive();
        // пачка — раньше, чем уйдут её строки: оборвись здесь, просмотр не потеряется
        await store("vazut", key, lot = { key, ora: one[0].pac.ora, din: one.map((x) => x.key), plic: { s: 1, enc, ct } });
      }
      for (const key of lot.din) await db.del("vazut", key);
      const r = await ask("porunci", { tel: p.id, id: lot.key, fel: "v", varsta: Math.max(0, Math.floor((now() - lot.ora) / 1000)), ...lot.plic });
      alive();
      if (!r.ok && !DEAD.includes(r.code)) { opened = now() - SLOW; if (!slow(r)) return r; later("v", r); return { ok: true }; }
      await db.del("vazut", lot.key);
      alive();
    }
    return { ok: true };
  }

  // ---------- что решает человек ----------

  /** «Renunță»: не печатали — убрать с телефона вместе с тем, что на нём держится; иначе просим программу и ждём её слова. */
  async function retrage(id) {
    const o = all.get(id);
    if (!o) return;
    if (retras(list(), id)) return;
    if (o.plic) return void await pune({ op: "renunta", ob: { por: id } });
    for (const x of list().filter((x1) => x1.ob.por === id && !x1.plic)) await retrage(x.id);
    // отправка могла запечатать его, пока мы ждали
    if (all.get(id)?.plic) return retrage(id);
    const gone = drop(id);
    changed();
    return gone;
  }

  /** «Rămâne», «Am înțeles»: вопрос закрыт. О чём спрашивают и в клинике, то закрываем и там. */
  async function inchide(id) {
    const o = all.get(id);
    if (!o || shutBy(o, list())) return;
    const cod = o.r?.cod || (o.st === "necitit" && "eroare"), inClinic = cod && stare(o, list()).cod !== "deja" && (ASKED.includes(o.op) || cod === "eroare" || (o.op === "stare" && cod === "nu_azi"));
    if (inClinic) await pune({ op: "gata", ob: { por: id }, nou: { gata: "ramane" } });
    else { await edit(id, { inchis: true }); changed(); }
  }

  /** «Trimite din nou» и «Cere iar»: новый номер вместо невошедшего; `cu` — что в нём другое. Программа прежнего не видела — в самом поручении его не называем. */
  async function dinNou(id, cu = {}) {
    const o = all.get(id);
    if (!o) return null;
    const was = list().find((x) => x.loc === id);
    if (was) return was;
    return pune({ op: o.op, ob: o.ob, era: o.era, nou: o.nou, vezi: o.vezi, ...cu, loc: id, in_loc: o.r || o.st === "necitit" ? id : undefined });
  }

  return { load, bate, pune, vazut, retrage, inchide, dinNou, get: (id) => all.get(id), toate: list, lista: () => lista(list()), inZi: (x) => inZi(list(), x),
    deschise: () => lista(list()).filter((x) => x.deschis).length, sta: open, close() { shut = true; all.clear(); disk.then(() => { box = null; }); } };
}

/** Сколько поручений ни разу не ушло: счёт виден и без PIN. */
export const netrimise = async (db) => (await db.all("porunci")).filter((x) => x.t).length;
