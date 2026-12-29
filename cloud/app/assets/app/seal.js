// Посылки приложения: HPKE (RFC 9180), P-256 + HKDF-SHA256 + AES-128-GCM, только WebCrypto; вторая сторона — core/app_key.py.
const S = globalThis.crypto.subtle;
const EC = { name: "ECDH", namedCurve: "P-256" };
const PK_LEN = 65, TAG = 16, NONE = new Uint8Array(0);

/** Посылка отвергнута; в тексте только код: ни ключа, ни содержимого. */
export class SealError extends Error {
  constructor(code) { super(code); this.name = "SealError"; this.code = code; }
}

// auth — посылка подтверждает отправителя; step — дополнение пробелами: по длине отмену отличили бы от брони;
// cap — потолок шифровки с меткой, байт
export const KINDS = {
  cerere: { auth: false, step: 512, cap: 1536 }, rezervare: { auth: true, step: 256, cap: 1024 },
  raspuns: { auth: true, step: 256, cap: 1024 }, ore: { auth: true, step: 1024, cap: 64 * 1024 },
  chei: { auth: true, step: 256, cap: 16 * 1024 }, porunca: { auth: true, step: 512, cap: 4096 },
  rasp: { auth: true, step: 512, cap: 4096 },
};
const COUNTED = ["ore", "chei"];        // aad — растущий номер, а не номер посылки
/** Наборы шифров, которые страница умеет открыть. */
export const SETS = [1];

const utf8 = (s) => new TextEncoder().encode(s);
// половина суррогатной пары (обрезанный эмодзи) становится знаком замены: иначе клиника посылку отвергнет
const whole = (s) => new TextDecoder("utf-8", { ignoreBOM: true }).decode(utf8(s));
const isObject = (x) => x !== null && typeof x === "object" && !Array.isArray(x);
const u16 = (n) => new Uint8Array([n >> 8, n & 255]);
function cat(...parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

export function b64(raw) {
  let s = "";
  for (const b of raw) s += String.fromCharCode(b);
  return btoa(s).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}

/** Строгий base64url: лишний знак, `=`, ненулевой хвост или больше `most` байт — отказ. */
export function unb64(text, most) {
  if (typeof text !== "string" || text.length > Math.floor((most * 4 + 2) / 3) || !/^[A-Za-z0-9_-]*$/.test(text)
      || text.length % 4 === 1) throw new SealError("format");
  const raw = Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));
  if (b64(raw) !== text) throw new SealError("format");
  return raw;
}

function point(pk) {
  const raw = unb64(pk, PK_LEN);
  if (raw.length !== PK_LEN || raw[0] !== 4) throw new SealError("key");
  return raw;
}

/** Номер ключа клиники вычисляется из него самого. */
export async function kidOf(pk) {
  const h = new Uint8Array(await S.digest("SHA-256", point(pk)));
  return "k_" + Array.from(h.slice(0, 6), (b) => b.toString(16).padStart(2, "0")).join("");
}

export const newId = () => b64(crypto.getRandomValues(new Uint8Array(16)));

/** Пара телефона: закрытая часть неизвлекаема. `wrap` — извлекаема: её ещё предстоит завернуть (`inel.js`), до того она только в памяти. */
export async function newPair(wrap = false) {
  const p = await S.generateKey(EC, wrap, ["deriveBits"]);
  return { sk: p.privateKey, pk: b64(new Uint8Array(await S.exportKey("raw", p.publicKey))) };
}

const NAME = /^[A-Za-z0-9_-]{1,64}$/, KID = /^k_[0-9a-f]{12}$/, ID = /^[A-Za-z0-9_-]{22}$/;

/** `info` и `aad` посылки: по ним ответ не сойдёт за бронь, а посылка одной клиники — за посылку другой. */
export function bind(kind, { clinic, kid, ref, phone, s = 1 }) {
  const parts = KINDS[kind].auth ? [clinic, kid, phone] : [clinic, kid];
  const good = COUNTED.includes(kind) ? Number.isSafeInteger(ref) && ref >= 0 : typeof ref === "string" && ID.test(ref);
  if (!good || !parts.every((p) => typeof p === "string" && NAME.test(p)) || !KID.test(kid)) throw new SealError("bind");
  if (!SETS.includes(s)) throw new SealError("s");
  return { info: utf8([`DentPilot ${kind} v${s}`, ...parts].join("|")), aad: utf8(String(ref)) };
}

// ---------- HPKE ----------

const V1 = utf8("HPKE-v1"), KEM = cat(utf8("KEM"), u16(0x10)), SUITE = cat(utf8("HPKE"), u16(0x10), u16(1), u16(1));

async function hmac(key, data) {
  // пустая соль HKDF — это 32 нуля, а пустой ключ HMAC WebCrypto не принимает
  const k = await S.importKey("raw", key.length ? key : new Uint8Array(32), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await S.sign("HMAC", k, data));
}
const extract = (suite, salt, label, ikm) => hmac(salt, cat(V1, suite, utf8(label), ikm));
// длина не больше 32 байт — один блок HKDF
const expand = async (suite, prk, label, info, len) =>
  (await hmac(prk, cat(u16(len), V1, suite, utf8(label), info, new Uint8Array([1])))).slice(0, len);

async function dh(sk, pkRaw) {
  try {
    return new Uint8Array(await S.deriveBits({ name: "ECDH", public: await S.importKey("raw", pkRaw, EC, false, []) }, sk, 256));
  } catch { throw new SealError("key"); }
}

async function schedule(auth, shared, context, info, use) {
  const secret = await expand(KEM, await extract(KEM, NONE, "eae_prk", shared), "shared_secret", context, 32);
  const ctx = cat(new Uint8Array([auth ? 2 : 0]), await extract(SUITE, NONE, "psk_id_hash", NONE),
    await extract(SUITE, NONE, "info_hash", info));
  const prk = await extract(SUITE, secret, "secret", NONE);
  const key = await S.importKey("raw", await expand(SUITE, prk, "key", ctx, 16), "AES-GCM", false, [use]);
  return { key, iv: await expand(SUITE, prk, "base_nonce", ctx, 12) };
}

/** Одно сообщение HPKE. `from` — пара отправителя: режим auth; без неё — base. `eph` — только для векторов RFC. */
export async function hpkeSeal({ to, from, info, aad, plain, eph }) {
  const e = eph || await newPair();
  const pkR = point(to), enc = point(e.pk);
  const shared = from ? cat(await dh(e.sk, pkR), await dh(from.sk, pkR)) : await dh(e.sk, pkR);
  const { key, iv } = await schedule(!!from, shared, from ? cat(enc, pkR, point(from.pk)) : cat(enc, pkR), info, "encrypt");
  return { enc: b64(enc), ct: new Uint8Array(await S.encrypt({ name: "AES-GCM", iv, additionalData: aad }, key, plain)) };
}

/** Вскрыть сообщение HPKE. `from` — открытый ключ отправителя: режим auth. */
export async function hpkeOpen({ me, from, info, aad, enc, ct }) {
  const e = point(enc), pkR = point(me.pk), pkS = from ? point(from) : null;
  const shared = pkS ? cat(await dh(me.sk, e), await dh(me.sk, pkS)) : await dh(me.sk, e);
  const { key, iv } = await schedule(!!pkS, shared, pkS ? cat(e, pkR, pkS) : cat(e, pkR), info, "decrypt");
  try {
    return new Uint8Array(await S.decrypt({ name: "AES-GCM", iv, additionalData: aad }, key, ct));
  } catch { throw new SealError("open"); }
}

// ---------- посылки ----------

async function sealKind(kind, { to, from, clinic, phone, id, body }) {
  // забытая пара отправителя дала бы режим base молча, а клиника такую бронь не вскроет
  if (KINDS[kind].auth !== !!from) throw new SealError("sender");
  const { step, cap } = KINDS[kind], kid = await kidOf(to);
  if (!isObject(body)) throw new SealError("json");
  const text = utf8(JSON.stringify(body, (_k, v) => (typeof v === "string" ? whole(v) : v)));
  const plain = new Uint8Array(Math.ceil(text.length / step) * step).fill(32);
  plain.set(text);
  if (plain.length + TAG > cap) throw new SealError("size");
  const { enc, ct } = await hpkeSeal({ to, from, ...bind(kind, { clinic, kid, ref: id, phone }), plain });
  return { kid, enc, ct: b64(ct) };
}

async function openKind(kind, { me, from, clinic, phone, ref, enc, ct, s }) {
  if (!from) throw new SealError("sender");
  const bound = bind(kind, { clinic, kid: await kidOf(from), ref, phone, s });
  const plain = await hpkeOpen({ me, from, ...bound, enc, ct: unb64(ct, KINDS[kind].cap) });
  let body;
  try { body = JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(plain)); } catch { throw new SealError("json"); }
  if (!isObject(body)) throw new SealError("json");
  return body;
}

/** Заявка пациента → {kid, enc, ct}. `to` — открытый ключ клиники. */
export const sealCerere = ({ to, clinic, id, body }) => sealKind("cerere", { to, clinic, id, body });

/** Бронь или отмена → {kid, enc, ct}. `me` — пара этого телефона. */
export const sealRezervare = ({ to, me, clinic, phone, id, body }) =>
  sealKind("rezervare", { to, from: me, clinic, phone, id, body });

/** Ответ клиники на посылку `id`. `from` — ключ клиники, закреплённый при подключении. */
export const openRaspuns = ({ me, from, clinic, phone, id, enc, ct }) =>
  openKind("raspuns", { me, from, clinic, phone, ref: id, enc, ct });

/** Снимок занятых часов номер `seq`. */
export const openOre = ({ me, from, clinic, phone, seq, enc, ct }) =>
  openKind("ore", { me, from, clinic, phone, ref: seq, enc, ct });

/** Поручение → {kid, enc, ct}. `me` — пара этого телефона; повтор шлёт прежние байты, а не запечатывает заново. */
export const sealPorunca = ({ to, me, clinic, phone, id, body }) => sealKind("porunca", { to, from: me, clinic, phone, id, body });

/** Ответ программы на поручение `id`. */
export const openRasp = ({ me, from, clinic, phone, id, enc, ct, s }) =>
  openKind("rasp", { me, from, clinic, phone, ref: id, enc, ct, s });

/** Связка ключей номер `seq`; `seen` — наибольший принятый: сам HPKE повтора не ловит, а сервер мог бы вернуть старую. */
export async function openChei({ me, from, clinic, phone, seq, seen, enc, ct, s }) {
  if (!Number.isSafeInteger(seen)) throw new SealError("bind");
  if (seq <= seen) throw new SealError("seq");
  return openKind("chei", { me, from, clinic, phone, ref: seq, enc, ct, s });
}
