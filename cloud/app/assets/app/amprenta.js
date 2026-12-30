// Палец или лицо вместо PIN: секрет выдаёт датчик телефона (WebAuthn PRF). Файл вынимается целиком, PIN о нём не знает.
const S = "amprenta", rnd = (n) => crypto.getRandomValues(new Uint8Array(n));
const PK = () => globalThis.PublicKeyCredential;

/** Предлагать ли: датчик есть, и этот телефон ещё не отвечал, что секрета не даёт. */
export async function offered(p) {
  if (p.fara_deget || !PK()) return false;
  return PK().isUserVerifyingPlatformAuthenticatorAvailable().catch(() => false);
}
export const on = (p) => !!p.deget;

const prf = (c) => { const x = c?.getClientExtensionResults?.().prf?.results?.first; return x ? new Uint8Array(x) : null; };

async function ask({ id, intrare }) {
  const got = await navigator.credentials.get({ publicKey: { challenge: rnd(32), userVerification: "required", timeout: 120000,
    allowCredentials: [{ type: "public-key", id, transports: ["internal"] }], extensions: { prf: { eval: { first: intrare } } } } });
  return prf(got);
}

/** Просим телефон убрать ключ, который больше ничего не открывает; не умеет — ключ бесполезен и так. */
async function drop(id) {
  const text = btoa(String.fromCharCode(...new Uint8Array(id))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  await PK()?.signalUnknownCredential?.({ rpId: location.hostname, credentialId: text }).catch(() => {});
}

/** Новый ключ телефона и его секрет → {key, f}; `f` пуст — секрета нет, null — человек закрыл окно. */
async function create(name) {
  const intrare = rnd(32);
  let c;
  try {
    c = await navigator.credentials.create({ publicKey: { rp: { name }, user: { id: rnd(16), name, displayName: name },
      challenge: rnd(32), pubKeyCredParams: [{ type: "public-key", alg: -7 }, { type: "public-key", alg: -257 }], timeout: 120000,
      authenticatorSelection: { authenticatorAttachment: "platform", residentKey: "required", requireResidentKey: true, userVerification: "required" },
      extensions: { prf: { eval: { first: intrare } } } } });
  } catch { return null; }
  if (!c) return null;
  const key = { id: c.rawId, intrare };
  try { return { key, f: prf(c) || await ask(key) }; } catch { await drop(key.id); return null; }
}

// половина и обёртка создаются, только когда секрет уже в руках
/** Включить; `now` — {secret, halfKey} открывшего PIN. → {row, halfKey, code}: "" | "inchis" | "fara" | код сервера. */
export async function enable({ p, now, inel, api, name }) {
  const got = await create(name), who = { clinic: p.clinic, phone: p.id };
  if (!got) return { code: "inchis" };
  if (!got.f) { await drop(got.key.id); return { code: "fara", row: { fara_deget: true } }; }
  // половина прошлой, оборванной попытки не дала бы положить новую
  await api("half/drop", { tel: p.id, ce: S });
  const r = await api("half/set", { tel: p.id, ce: S, dovada: await inel.dovada(got.f, who) });
  if (!r.ok) { await drop(got.key.id); return { code: r.code }; }
  const halfKey = await inel.half(r.data.s);
  return { code: "", halfKey, row: { deget: { ...got.key, wd: await inel.rewrap({ old: now, now: { secret: got.f, halfKey }, ...who, wd: p.wd }) } } };
}

/** Приложить палец → {ce, secret, wd} для входа или null: окно закрыто, ключ удалён, секрета нет. */
export async function read(p) {
  const secret = await ask(p.deget).catch(() => null);
  return secret && { ce: S, secret, wd: p.deget.wd };
}

export async function disable({ p, api }) {
  const r = await api("half/drop", { tel: p.id, ce: S });
  if (r.ok) await drop(p.deget.id);
  return r;
}
