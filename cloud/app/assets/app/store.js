// Память телефона брони: ключ, закреплённые клиники, часы и свои брони. Закрытый ключ лежит как CryptoKey и наружу не выдаётся.
const NAME = "dentpilot-rez", STORES = { phones: "id", snaps: "phone", rez: "id", links: "lid", meta: "k" };
export const KEEP_SNAP = 3 * 86400000, KEEP_REZ = 30 * 86400000;

const done = (req) => new Promise((ok, no) => { req.onsuccess = () => ok(req.result); req.onerror = () => no(req.error); });

let base = null;
function open() {
  base ||= new Promise((ok, no) => {
    const req = indexedDB.open(NAME, 1);
    req.onupgradeneeded = () => { for (const [s, keyPath] of Object.entries(STORES)) req.result.createObjectStore(s, { keyPath }); };
    req.onsuccess = () => { req.result.onversionchange = () => { req.result.close(); base = null; }; ok(req.result); };
    req.onerror = req.onblocked = () => { base = null; no(req.error || new Error("blocked")); };
  });
  return base;
}

/** Одна транзакция; запись считается сделанной, когда закончена вся транзакция. */
async function run(stores, mode, act) {
  const tx = (await open()).transaction(stores, mode);
  const end = new Promise((ok, no) => { tx.oncomplete = ok; tx.onabort = tx.onerror = () => no(tx.error || new Error("abort")); });
  end.catch(() => {});
  const out = await act(...[].concat(stores).map((s) => tx.objectStore(s)));
  await end;
  return out;
}

export const all = (s) => run(s, "readonly", (o) => done(o.getAll()));
export const get = (s, id) => run(s, "readonly", (o) => done(o.get(id)));
export const put = (s, row) => run(s, "readwrite", (o) => done(o.put(row)));
export const del = (s, id) => run(s, "readwrite", (o) => done(o.delete(id)));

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
    for (const p of await done(phones.getAll())) if (p.clinic === row.clinic && p.id !== row.id) await wipe(p.id, phones, snaps, rez);
    await done(phones.put(row));
    await done(links.delete(lid));
  });
}

async function wipe(id, phones, snaps, rez) {
  for (const r of await done(rez.getAll())) if (r.phone === id) await done(rez.delete(r.id));
  await done(snaps.delete(id));
  await done(phones.delete(id));
}

export const forget = (id) => run(["phones", "snaps", "rez"], "readwrite", (...s) => wipe(id, ...s));

/** Стереть то, чей срок вышел: часы старше трёх дней, брони старше месяца, брошенные подключения. */
export function sweep(now) {
  return run(["snaps", "rez", "links"], "readwrite", async (snaps, rez, links) => {
    for (const s of await done(snaps.getAll())) if (now - s.ok_at > KEEP_SNAP) await done(snaps.delete(s.phone));
    for (const r of await done(rez.getAll())) if (now - Math.max(r.at, r.start) > KEEP_REZ) await done(rez.delete(r.id));
    for (const l of await done(links.getAll())) if (now > l.until) await done(links.delete(l.lid));
  });
}
