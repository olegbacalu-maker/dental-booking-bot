// Связка ключей телефона сотрудника: PIN и половина с сервера → ключ телефона, ключи прав, номера и вскрытие карточек; вторая сторона — core/app_keys.py.
const { SealError, SETS, b64, unb64 } = await import(document.body.dataset.seal);

const S = globalThis.crypto.subtle;
const EC = { name: "ECDH", namedCurve: "P-256" };
const te = new TextEncoder();
const CARD = "DentPilot card v1", PIN = "DentPilot pin v1";
export const ITER = 600000;
const CARD_CAP = 256 * 1024, RAW_CAP = 1024 * 1024, IV = 12;
const HMAC = { name: "HMAC", hash: "SHA-256" };

const random = (n) => crypto.getRandomValues(new Uint8Array(n));
function cat(...parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

/** Метка из частей: у каждой впереди длина, иначе черта внутри имени врача дала бы чужую метку. */
export function parti(...parts) {
  return cat(...parts.flatMap((p) => {
    const raw = te.encode(String(p));
    if (raw.length > 65535) throw new SealError("bind");
    return [new Uint8Array([raw.length >> 8, raw.length & 255]), raw];
  }));
}

async function hkdf(secret, info, size) {
  const key = await S.importKey("raw", secret, "HKDF", false, ["deriveBits"]);
  return new Uint8Array(await S.deriveBits({ name: "HKDF", hash: "SHA-256", salt: new Uint8Array(0), info }, key, size * 8));
}
const macKey = (raw) => S.importKey("raw", raw, HMAC, false, ["sign"]);
const mac = async (key, data) => new Uint8Array(await S.sign("HMAC", key, data));
function exact(text, size) {
  const raw = unb64(text, size);
  if (raw.length !== size) throw new SealError("format");
  return raw;
}

// ---------- PIN, половина, ключ телефона ----------

export const newSalt = () => b64(random(16));

/** Секрет PIN, 32 байта. Место этого секрета может занять секрет пальца: дальше всё то же. */
export async function pinSecret(pin, salt, iter = ITER) {
  if (!/^[0-9]{6}$/.test(pin)) throw new SealError("pin");
  const key = await S.importKey("raw", te.encode(pin), "PBKDF2", false, ["deriveBits"]);
  return new Uint8Array(await S.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: exact(salt, 16), iterations: iter }, key, 256));
}

/** Доказательство серверу, что PIN набран верно: самого PIN и соли оно не выдаёт. */
export const dovada = async (secret, { clinic, phone }) => b64(await hkdf(secret, parti(PIN, "dovada", clinic, phone), 32));

/** Половина с сервера — неизвлекаемым ключом: из памяти страницы её не вынести и PIN на чужой машине не перебрать. */
export const half = (s) => macKey(exact(s, 32));

async function wrapKeyOf(halfKey, secret, { clinic, phone }, use) {
  const raw = (await mac(halfKey, cat(parti(PIN, "cheie", clinic, phone), secret))).slice(0, 16);
  return S.importKey("raw", raw, "AES-GCM", false, [use]);
}
const aadOf = (what, { clinic, phone }) => parti(PIN, what, clinic, phone);
const gcm = (iv, aad) => ({ name: "AES-GCM", iv, additionalData: aad });

async function wrap(format, key, by, what, who) {
  const iv = random(IV);
  return { iv: b64(iv), ct: b64(new Uint8Array(await S.wrapKey(format, key, by, gcm(iv, aadOf(what, who))))) };
}
async function unwrap(format, box, by, what, who, algo, extractable, uses) {
  const iv = exact(box.iv, IV), ct = unb64(box.ct, 1024);
  try {
    return await S.unwrapKey(format, ct, by, gcm(iv, aadOf(what, who)), algo, extractable, uses);
  } catch { throw new SealError("open"); }
}
const D_USES = ["encrypt", "decrypt", "wrapKey", "unwrapKey"];

/** Первый PIN: ключ телефона рождается и сразу заворачивается, закрытый ключ пары — в него. → {wd, wsk}: только это и ложится на диск. */
export async function wrapNew({ secret, halfKey, clinic, phone, pair }) {
  const who = { clinic, phone }, d = await S.generateKey({ name: "AES-GCM", length: 128 }, true, D_USES);
  return { wd: await wrap("raw", d, await wrapKeyOf(halfKey, secret, who, "wrapKey"), "D", who), wsk: await wrap("pkcs8", pair.sk, d, "sk", who) };
}

/** Вход: ключ телефона и неизвлекаемая пара; неверный PIN — "open". */
export async function unlock({ secret, halfKey, clinic, phone, pk, wd, wsk }) {
  const who = { clinic, phone }, d = await openD({ secret, halfKey, ...who, wd });
  return { d, pair: { pk, sk: await unwrap("pkcs8", wsk, d, "sk", who, EC, false, ["deriveBits"]) } };
}
const openD = async ({ secret, halfKey, clinic, phone, wd }, extractable = false) =>
  unwrap("raw", wd, await wrapKeyOf(halfKey, secret, { clinic, phone }, "unwrapKey"), "D", { clinic, phone }, "AES-GCM", extractable, D_USES);

/** Новый PIN или палец: тот же ключ телефона в новой обёртке; прежнюю затирает вызывающий одной записью. `old`, `now` — {secret, halfKey}. */
export async function rewrap({ old, now, clinic, phone, wd }) {
  const who = { clinic, phone }, d = await openD({ ...old, ...who, wd }, true);
  return wrap("raw", d, await wrapKeyOf(now.halfKey, now.secret, who, "wrapKey"), "D", who);
}

/** Запись телефона под его ключом. `store` и `key` — где она лежит: на чужом месте не откроется. */
export async function sealRow(d, { store, key, clinic, phone }, body) {
  const iv = random(IV), aad = parti(PIN, store, key, clinic, phone);
  return { iv: b64(iv), ct: b64(new Uint8Array(await S.encrypt(gcm(iv, aad), d, te.encode(JSON.stringify(body))))) };
}

export async function openRow(d, { store, key, clinic, phone }, row) {
  try {
    const raw = await S.decrypt(gcm(exact(row.iv, IV), parti(PIN, store, key, clinic, phone)), d, unb64(row.ct, RAW_CAP));
    return JSON.parse(new TextDecoder().decode(raw));
  } catch { throw new SealError("open"); }
}

// ---------- ключи прав ----------

/** Ключ права из связки: `kc` вскрывает карточки, `ki` считает номера, `t` — метка для сервера. */
export async function cardKey({ n, g, k }) {
  const raw = exact(k, 16), ki = await macKey(await hkdf(raw, parti(CARD, "numar"), 32));
  return { n, g, ki, t: b64((await mac(ki, te.encode("drept"))).slice(0, 6)),
    kc: await S.importKey("raw", await hkdf(raw, parti(CARD, "cifru"), 16), "AES-GCM", false, ["decrypt"]) };
}

/** Связка → кольцо {имя: [ключи, новое поколение первым]}. `was` — прежнее кольцо: пока копия перешифровывается, нужны оба поколения; имени нет в связке — нет и права. */
export async function ring(body, was = {}) {
  if (!Array.isArray(body.chei)) throw new SealError("json");
  const out = {};
  for (const c of body.chei) {
    if (typeof c?.n !== "string" || !Number.isSafeInteger(c.g)) throw new SealError("json");
    const old = Object.hasOwn(was, c.n) ? was[c.n].filter((x) => x.g < c.g).slice(0, 1) : [];
    out[c.n] = [await cardKey(c), ...old];
  }
  return out;
}

// ---------- карточки ----------

/** Номер карточки: телефон считает его сам, список с сервера ему не нужен. */
export const cardId = async (key, vid, predmet = "") => b64((await mac(key.ki, te.encode(`${vid}|${predmet}`))).slice(0, 16));

async function inflate(packed) {
  const out = [];
  let size = 0;
  try {
    const reader = new Blob([packed]).stream().pipeThrough(new DecompressionStream("deflate")).getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return cat(...out);
      size += value.length;
      if (size > RAW_CAP) { await reader.cancel(); break; }
      out.push(value);
    }
  } catch { /* повреждённое сжатие и хвост за ним — тот же отказ, что ниже */ }
  throw new SealError("zip");
}

/** Карточка, о которой спрашивали: `vid` и `predmet` — что ждали, иначе сервер подставил бы другую того же права. */
export async function openCard(key, { clinic, vid, predmet = "", card }) {
  if (!SETS.includes(card.s)) throw new SealError("s");
  if (card.t !== key.t || card.g !== key.g) throw new SealError("cheie");
  if (card.id !== await cardId(key, vid, predmet)) throw new SealError("id");
  const iv = exact(card.iv, IV), ct = unb64(card.ct, CARD_CAP);
  let plain;
  try {
    plain = new Uint8Array(await S.decrypt(gcm(iv, parti(CARD, clinic, card.id, card.t, card.g, card.s)), key.kc, ct));
  } catch { throw new SealError("open"); }
  const size = plain.length < 4 ? NaN : new DataView(plain.buffer).getUint32(0);
  if (!(size <= plain.length - 4)) throw new SealError("size");
  const raw = await inflate(plain.subarray(4, 4 + size));
  let body;
  try { body = JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw)); } catch { throw new SealError("json"); }
  if (body?.h?.k !== vid || !Number.isSafeInteger(body.h.n)) throw new SealError("json");
  return body;
}

/** Новее ли карточка: сперва поколение, потом номер сборки. Час `at` не в счёт — часы компьютера переводят. */
export const newer = (a, b) => (a.g === b.g ? a.n > b.n : a.g > b.g);
