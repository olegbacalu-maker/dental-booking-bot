// Память телефона: общий список клиник и своя база у каждой — карточки лежат шифровками, как пришли, прочее под ключом телефона.
const NAME = "dentpilot-rez", STORES = { phones: "id", snaps: "phone", rez: "id", links: "lid", meta: "k" };
export const KEEP_SNAP = 3 * 86400000, KEEP_REZ = 30 * 86400000;

const WAIT = 4000;
/** Дождаться базы не дольше срока: браузер может не ответить вовсе, ни успехом, ни отказом. */
export const soon = (work, ms = WAIT) => {
  let t;
  return Promise.race([work, new Promise((_, no) => { t = setTimeout(() => no(new Error("timeout")), ms); })]).finally(() => clearTimeout(t));
};

const done = (req) => new Promise((ok, no) => { req.onsuccess = () => ok(req.result); req.onerror = () => no(req.error); });

// `porunci` и `vazut` заведены сразу: новое хранилище потребовало бы смены версии базы у каждой клиники
const COPY = "dentpilot-zi-", COPY_STORES = { cards: "id", rows: "k", meta: "k", porunci: "id", vazut: "id" };

const bases = new Map();
function open(name, stores) {
  if (!bases.has(name)) bases.set(name, new Promise((ok, no) => {
    const req = indexedDB.open(name, 1);
    req.onupgradeneeded = () => { for (const [s, keyPath] of Object.entries(stores)) req.result.createObjectStore(s, { keyPath }); };
    req.onsuccess = () => { req.result.onversionchange = () => { req.result.close(); bases.delete(name); }; ok(req.result); };
    req.onerror = req.onblocked = () => { bases.delete(name); no(req.error || new Error("blocked")); };
  }));
  return bases.get(name);
}

/** Одна транзакция; запись считается сделанной, когда закончена вся транзакция. */
async function runIn(db, stores, mode, act) {
  const tx = (await db).transaction(stores, mode);
  const end = new Promise((ok, no) => { tx.oncomplete = ok; tx.onabort = tx.onerror = () => no(tx.error || new Error("abort")); });
  end.catch(() => {});
  const out = await act(...[].concat(stores).map((s) => tx.objectStore(s)));
  await end;
  return out;
}
/** Работа со сроком. Не удалась — базу `name` в следующий раз открываем заново: прежнее соединение могло повиснуть. */
const tried = (name, work) => soon(work).catch((e) => { bases.delete(name); throw e; });
const run = (stores, mode, act) => tried(NAME, runIn(open(NAME, STORES), stores, mode, act));

export const all = (s) => run(s, "readonly", (o) => done(o.getAll()));
export const get = (s, id) => run(s, "readonly", (o) => done(o.get(id)));
export const put = (s, row) => run(s, "readwrite", (o) => done(o.put(row)));
export const del = (s, id) => run(s, "readwrite", (o) => done(o.delete(id)));

/** Поменять у клиники названные поля: строку целиком мог уже переписать соседний экран. → строка или пусто, если клиники нет. */
export const patch = (id, part) => run("phones", "readwrite", async (o) => {
  const row = await done(o.get(id));
  if (row) await done(o.put({ ...row, ...part }));
  return row && { ...row, ...part };
});

/** Держит ли телефон ключ: пара записана, прочитана обратно и не выдаёт закрытую часть. */
export async function works(newPair) {
  try {
    await put("meta", { k: "proba", v: await newPair() });
    const { v } = await get("meta", "proba");
    await del("meta", "proba");
    return v.sk instanceof CryptoKey && v.sk.extractable === false;
  } catch { return false; }
}

/** Телефон подключён: новая строка вместо прежней этой же клиники, вместе с её часами и бронями. */
export function link(row, lid) {
  return run(["phones", "snaps", "rez", "links"], "readwrite", async (phones, snaps, rez, links) => {
    const old = (await done(phones.getAll())).filter((p) => p.clinic === row.clinic && p.id !== row.id).map((p) => p.id);
    for (const id of old) await wipe(id, phones, snaps, rez);
    await done(phones.put(row));
    await done(links.delete(lid));
    return old;
  }).then(async (old) => { for (const id of old) await forget(id).catch(() => {}); });
}

async function wipe(id, phones, snaps, rez) {
  for (const r of await done(rez.getAll())) if (r.phone === id) await done(rez.delete(r.id));
  await done(snaps.delete(id));
  await done(phones.delete(id));
}

// отметка лежит вне базы: стирание срывается как раз тогда, когда база не отвечает
const DUE = "dp-zi-sters";
/** Клиники, чьё стирание начато и не закончено: номер телефона → почему стирали. */
export function due() {
  try { return new Map(JSON.parse(localStorage.getItem(DUE)) || []); } catch { return new Map(); }
}
function mark(id, why) {
  const now = due();
  why === null ? now.delete(id) : now.set(id, why);
  try { now.size ? localStorage.setItem(DUE, JSON.stringify([...now])) : localStorage.removeItem(DUE); } catch { /* негде: повторит новый отказ сервера */ }
}

/** Стереть клинику с телефона: сперва её карточки, потом строку, без которой их уже никто не нашёл бы. Сорвалось — отметка остаётся. */
export async function forget(id, why = "") {
  mark(id, why);
  await tried(COPY + id, drop(id));
  await run(["phones", "snaps", "rez"], "readwrite", (...s) => wipe(id, ...s));
  mark(id, null);
}

/** База клиники снимается целиком. Держит другая вкладка — её хранилища пустеют сейчас, а сама база уйдёт следом. */
async function drop(id) {
  const name = COPY + id;
  await runIn(open(name, COPY_STORES), Object.keys(COPY_STORES), "readwrite", async (...s) => { for (const o of s) await done(o.clear()); });
  (await open(name, COPY_STORES)).close();
  bases.delete(name);
  await new Promise((ok) => { const req = indexedDB.deleteDatabase(name); req.onsuccess = req.onerror = req.onblocked = () => ok(); });
}

/** База одной клиники на телефоне. `save` — одна порция одной транзакцией. */
export function copy(id) {
  const at = (stores, mode, act) => runIn(open(COPY + id, COPY_STORES), stores, mode, act);
  return {
    all: (s) => at(s, "readonly", (o) => done(o.getAll())),
    get: (s, k) => at(s, "readonly", (o) => done(o.get(k))),
    put: (s, row) => at(s, "readwrite", (o) => done(o.put(row))),
    del: (s, k) => at(s, "readwrite", (o) => done(o.delete(k))),
    save: ({ cards = [], gone = [], rows = [], meta = [] }) => at(["cards", "rows", "meta"], "readwrite", async (c, r, m) => {
      for (const x of cards) c.put(x);
      for (const k of gone) c.delete(k);
      for (const x of rows) r.put(x);
      for (const x of meta) m.put(x);
    }),
  };
}

/** Стереть то, чей срок вышел: часы старше трёх дней, брони старше месяца, брошенные подключения. */
export function sweep(now) {
  return run(["snaps", "rez", "links"], "readwrite", async (snaps, rez, links) => {
    for (const s of await done(snaps.getAll())) if (now - s.ok_at > KEEP_SNAP) await done(snaps.delete(s.phone));
    for (const r of await done(rez.getAll())) if (now - Math.max(r.at, r.start) > KEEP_REZ) await done(rez.delete(r.id));
    for (const l of await done(links.getAll())) if (now > l.until) await done(links.delete(l.lid));
  });
}
