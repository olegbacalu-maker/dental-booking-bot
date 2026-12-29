"""Связка ключей телефона: `inel.js` и `seal.js` в node по общим образцам; проверяет вторая библиотека, `cryptography`."""
import base64
import json

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from harness import CLOUD, ROOT, Result
from test_patient import _node

ASSETS = CLOUD / "app" / "assets" / "app"
WIRE = json.loads((ROOT / "tests" / "fixtures" / "app_wire.json").read_text(encoding="utf-8"))
MEA = WIRE["mea"]
PIN, FINGER = MEA["pin"], MEA["deget"]

_HEAD = r"""
import { readFileSync } from "node:fs";
const wire = JSON.parse(readFileSync("wire.json", "utf8")), mea = wire.mea, out = {};
globalThis.document = { body: { dataset: { seal: "./seal.mjs" } } };
const s = await import("./seal.mjs"), k = await import("./inel.mjs");
const code = async (f) => { try { await f(); return "принято"; } catch (e) { return e instanceof s.SealError ? e.code : "чужая ошибка: " + e; } };
const pairOf = async (name) => { const { d, pk } = wire.keys[name], raw = s.unb64(pk, 65);
  return { pk, sk: await crypto.subtle.importKey("jwk", { kty: "EC", crv: "P-256", d, x: s.b64(raw.slice(1, 33)), y: s.b64(raw.slice(33)) },
    { name: "ECDH", namedCurve: "P-256" }, false, ["deriveBits"]) }; };
const drept = (n, g) => mea.drept.find((d) => d.n === n && d.g === g);
const pin = mea.pin, who = { clinic: pin.clinic, phone: pin.phone };
"""
_TAIL = '\nconsole.log(JSON.stringify(out));\n'
_RUN = 'import("./run.mjs").catch((e) => { console.error(e); process.exit(1); });'


def _run(res: Result, code: str) -> dict:
    return _node(res, _RUN, {"run.mjs": _HEAD + code + _TAIL, "wire.json": json.dumps(WIRE, ensure_ascii=False),
                             "seal.mjs": (ASSETS / "seal.js").read_text(encoding="utf-8"),
                             "inel.mjs": (ASSETS / "inel.js").read_text(encoding="utf-8")}) or {}


def _raw(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _parti(*parts) -> bytes:
    """Своя сборка метки: общая с `inel.js` ошибка в ней не спряталась бы."""
    return b"".join(len(p.encode()).to_bytes(2, "big") + p.encode() for p in map(str, parts))


def suite_samples(res: Result) -> None:
    """Образцы программы: метки, ключи прав, номера, карточки и посылки."""
    got = _run(res, r"""
out.parti = mea.parti.map((x) => s.b64(k.parti(...x.parts)));
out.drept = []; for (const d of mea.drept) out.drept.push((await k.cardKey(d)).t);
out.numere = []; for (const x of mea.numere) out.numere.push(await k.cardId(await k.cardKey(drept(x.n, x.g)), x.vid, x.predmet));
out.aad = s.b64(k.parti("DentPilot card v1", mea.aad.clinic, mea.aad.id, mea.aad.t, mea.aad.g, mea.aad.s));
out.carduri = []; for (const x of mea.carduri) out.carduri.push(await k.openCard(await k.cardKey(drept(x.n, x.card.g)), { clinic: mea.root.clinic, vid: x.vid, predmet: x.predmet, card: x.card }));
out.kinds = Object.fromEntries(Object.keys(mea.kinds).map((x) => [x, s.KINDS[x]])); out.sets = s.SETS;
const me = await pairOf("phone"); out.parcels = [];
for (const p of mea.parcels.filter((x) => x.me === "phone")) {
  const a = { me, from: p.from, clinic: p.clinic, phone: p.phone, enc: p.enc, ct: p.ct, s: p.s };
  out.parcels.push(p.kind === "chei" ? await s.openChei({ ...a, seq: p.ref, seen: p.ref - 1 }) : await s.openRasp({ ...a, id: p.ref }));
}
""")
    res.check("метки из частей", got.get("parti"), [x["out"] for x in MEA["parti"]])
    res.check("метки ключей прав", got.get("drept"), [d["t"] for d in MEA["drept"]])
    res.check("номера карточек каждого вида", got.get("numere"), [x["id"] for x in MEA["numere"]])
    res.check("aad карточки", got.get("aad"), MEA["aad"]["out"])
    for x, body in zip(MEA["carduri"], got.get("carduri") or [None] * len(MEA["carduri"]), strict=True):
        res.check(f"карточка «{x['name']}» открыта", body, x["body"])
    res.check("виды посылок и наборы шифров", (got.get("kinds"), got.get("sets")), (MEA["kinds"], [MEA["s"]]))
    res.check("связки и ответы открыты", got.get("parcels"), [p["body"] for p in MEA["parcels"] if p["me"] == "phone"])


def suite_refuse(res: Result) -> None:
    """Обманщики: каждый — своим кодом; незаявленное поле телефон пропускает."""
    got = _run(res, r"""
out.cards = []; for (const x of mea.refuz) out.cards.push(await code(async () => k.openCard(await k.cardKey(drept(x.n, x.g)), x)));
out.parcels = [];
for (const p of mea.refuse.filter((x) => x.kind !== "porunca")) {
  const a = { me: await pairOf(p.me), from: p.from, clinic: p.clinic, phone: p.phone, enc: p.enc, ct: p.ct, s: p.s };
  out.parcels.push(await code(() => p.kind === "chei" ? s.openChei({ ...a, seq: p.ref, seen: p.seen ?? p.ref - 1 }) : s.openRasp({ ...a, id: p.ref })));
}
const c = mea.parcels.find((x) => x.kind === "chei"), a = { me: await pairOf("phone"), from: c.from, clinic: c.clinic, phone: c.phone, seq: c.ref, enc: c.enc, ct: c.ct, s: c.s };
out.unseen = [await code(() => s.openChei(a)), await code(() => s.openChei({ ...a, seen: 0 }))];
""")
    res.ok("обманщиков достаточно", len(MEA["refuz"]) > 20, str(len(MEA["refuz"])))
    for x, r in zip(MEA["refuz"], got.get("cards") or [None] * len(MEA["refuz"]), strict=True):
        res.check(f"карточка, {x['name']}: отказ", r, x["code"])
    theirs = [p for p in MEA["refuse"] if p["kind"] != "porunca"]
    for p, r in zip(theirs, got.get("parcels") or [None] * len(theirs), strict=True):
        res.check(f"{p['name']}: отказ", r, p["code"])
    res.check("без виденного номера связку не берут: забывший его вызывающий принял бы старую", got.get("unseen"), ["bind", "принято"])


def suite_pin(res: Result) -> None:
    """PIN, половина и палец по образцам; смена PIN, неверный PIN, неизвлекаемость."""
    got = _run(res, r"""
const p = await k.pinSecret(pin.pin, pin.salt, pin.iter), h = await k.half(pin.half), f = s.unb64(mea.deget.f, 32), fh = await k.half(mea.deget.half);
out.p = s.b64(p); out.iter = k.ITER; out.dovada = [await k.dovada(p, who), await k.dovada(f, who)];
const at = { ...who, pk: pin.pk, wsk: pin.wsk };
const a = await k.unlock({ secret: p, halfKey: h, ...at, wd: pin.wd }), b = await k.unlock({ secret: f, halfKey: fh, ...at, wd: mea.deget.wd });
const c = mea.parcels.find((x) => x.kind === "chei");
const chei = (me) => s.openChei({ me, from: c.from, clinic: c.clinic, phone: c.phone, seq: c.ref, seen: 0, enc: c.enc, ct: c.ct, s: c.s });
out.same = wire.keys.phone.pk === pin.pk; out.chei = [await chei(a.pair), await chei(b.pair)];
out.closed = [h.extractable, a.d.extractable, a.pair.sk.extractable];
const wrong = await k.pinSecret("402918", pin.salt, 1000), other = await k.half(mea.deget.half);
out.wrong = [await code(() => k.unlock({ secret: wrong, halfKey: h, ...at, wd: pin.wd })), await code(() => k.unlock({ secret: p, halfKey: other, ...at, wd: pin.wd })),
  await code(() => k.unlock({ secret: p, halfKey: h, ...at, phone: "t_altul", wd: pin.wd })), await code(() => k.unlock({ secret: p, halfKey: h, ...at, clinic: "c_alta", wd: pin.wd })),
  await code(() => k.unlock({ secret: p, halfKey: h, ...at, wd: pin.wd, wsk: pin.wd }))];
out.form = []; for (const x of ["40291", "4029170", "40291a", "٤٠٢٩١٧", ""]) out.form.push(await code(() => k.pinSecret(x, pin.salt, 1)));
out.salt = await code(() => k.pinSecret(pin.pin, "AAAA", 1));
const nou = await k.pinSecret("135790", k.newSalt(), 1000), nh = await k.half(s.b64(crypto.getRandomValues(new Uint8Array(32))));
const wd = await k.rewrap({ old: { secret: p, halfKey: h }, now: { secret: nou, halfKey: nh }, ...who, wd: pin.wd });
out.rewrap = [(await chei((await k.unlock({ secret: nou, halfKey: nh, ...at, wd })).pair)).om, await code(() => k.unlock({ secret: p, halfKey: h, ...at, wd })),
  (await chei((await k.unlock({ secret: p, halfKey: h, ...at, wd: pin.wd })).pair)).om];
out.rewrapWrong = await code(() => k.rewrap({ old: { secret: wrong, halfKey: h }, now: { secret: nou, halfKey: nh }, ...who, wd: pin.wd }));
const pair = await s.newPair(true), box = await k.wrapNew({ secret: nou, halfKey: nh, ...who, pair });
const back = await k.unlock({ secret: nou, halfKey: nh, ...who, pk: pair.pk, ...box });
const probe = async (sk) => s.b64(new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: await crypto.subtle.importKey("raw", s.unb64(pin.pk, 65), { name: "ECDH", namedCurve: "P-256" }, true, []) }, sk, 256)));
out.born = [await probe(back.pair.sk) === await probe(pair.sk), back.pair.sk.extractable, Object.keys(box), (await s.newPair()).sk.extractable, pair.sk.extractable];
const place = { ...who, store: "porunci", key: "ID1" }, body = { nota: "Пациент просит — «перенести»" }, row = await k.sealRow(a.d, place, body);
out.row = row; out.rowBack = await k.openRow(a.d, place, row);
out.rowElse = []; for (const x of [{ key: "ID2" }, { store: "vazut" }, { phone: "t_altul" }, { clinic: "c_alta" }]) out.rowElse.push(await code(() => k.openRow(a.d, { ...place, ...x }, row)));
out.rowIv = (await k.sealRow(a.d, place, body)).iv !== row.iv;
const rows = mea.randuri, there = { clinic: rows.clinic, phone: rows.phone };
out.rows = []; for (const x of rows.bune) out.rows.push(await k.openRow(a.d, { ...there, store: x.store, key: x.key }, x.row));
out.rowsBad = []; for (const x of rows.refuz) out.rowsBad.push(await code(() => k.openRow(a.d, x, x.row)));
""")
    res.check("секрет PIN и число шагов", (got.get("p"), got.get("iter")), (PIN["p"], PIN["iter"]))
    res.check("доказательства PIN и пальца", got.get("dovada"), [PIN["dovada"], FINGER["dovada"]])
    first = next(p["body"] for p in MEA["parcels"] if p["kind"] == "chei")
    res.check("и PIN, и палец открыли закрытый ключ: связка читается", (got.get("same"), got.get("chei")), (True, [first, first]))
    res.check("половина, ключ телефона и закрытый ключ неизвлекаемы", got.get("closed"), [False] * 3)
    res.check("неверный PIN, чужая половина, телефон, клиника и обёртка — отказ", got.get("wrong"), ["open"] * 5)
    res.check("PIN — ровно шесть цифр, соль — 16 байт", (got.get("form"), got.get("salt")), (["pin"] * 5, "format"))
    res.check("новый PIN открывает новую обёртку, прежний — только прежнюю", got.get("rewrap"), [first["om"], "open", first["om"]])
    res.check("неверным прежним PIN не сменить", got.get("rewrapWrong"), "open")
    res.check("рождение: ключ пережил обёртку, на диск идут только обёртки", got.get("born"), [True, False, ["wd", "wsk"], False, True])

    rows = MEA["randuri"]
    res.check("записи образца открыты", got.get("rows"), [x["body"] for x in rows["bune"]])
    for x, r in zip(rows["refuz"], got.get("rowsBad") or [None] * len(rows["refuz"]), strict=True):
        res.check(f"{x['name']}: отказ", r, x["code"])
    row = got.get("row") or {"iv": "", "ct": ""}

    def opened(key: str) -> str:
        try:
            return AESGCM(_raw(PIN["d"])).decrypt(_raw(row["iv"]), _raw(row["ct"]),
                                                  _parti("DentPilot pin v1", "porunci", key, PIN["clinic"], PIN["phone"])).decode()
        except (InvalidTag, ValueError):
            return "отказ"
    res.check("запись телефона: метка по спецификации, проверено второй библиотекой",
              (json.loads(opened("ID1")) if opened("ID1") != "отказ" else None, opened("ID2")), ({"nota": "Пациент просит — «перенести»"}, "отказ"))
    res.check("на чужом месте запись не откроется, nonce каждый раз новый",
              (got.get("rowBack"), got.get("rowElse"), got.get("rowIv")), ({"nota": "Пациент просит — «перенести»"}, ["open"] * 4, True))


def suite_ring(res: Result) -> None:
    """Кольцо ключей: врач открывает только своё, два поколения на время смены, имени нет в связке — нет права."""
    got = _run(res, r"""
const chei = mea.parcels.filter((x) => x.kind === "chei").map((x) => x.body), clinic = mea.root.clinic;
const medic = await k.ring(chei[0]), nou = await k.ring(chei[1], medic), boss = await k.ring(chei[2]);
const read = async (inel, x) => { for (const key of (inel[x.n] || [])) if (key.g === x.card.g) return (await k.openCard(key, { clinic, vid: x.vid, predmet: x.predmet, card: x.card })).h.k; return null; };
out.names = Object.keys(medic); out.medic = {}; out.boss = {};
for (const x of mea.carduri) { out.medic[x.name] = await read(medic, x); out.boss[x.name] = await read(boss, x); }
out.any = []; for (const x of mea.carduri) for (const [key] of Object.values(medic)) if (!medic[x.n]) out.any.push(await code(() => k.openCard(key, { clinic, vid: x.vid, predmet: x.predmet, card: { ...x.card, t: key.t } })));
out.gens = Object.fromEntries(Object.entries(nou).map(([n, l]) => [n, l.map((x) => x.g)]));
out.both = []; for (const x of mea.carduri.filter((c) => c.n === "zi:ana" && c.vid === "zi")) out.both.push(await read(nou, x));
out.lost = Object.keys(await k.ring({ chei: chei[2].chei.filter((c) => c.n === "fise") }, boss));
out.third = (await k.ring({ chei: [{ ...chei[1].chei[1], g: chei[1].chei[1].g + 1 }] }, nou))["zi:ana"].map((x) => x.g);
out.bad = []; for (const b of [{}, { chei: [{ n: 1, g: 1, k: "A" }] }, { chei: [{ n: "fise", g: "1", k: "A" }] }, { chei: [{ n: "fise", g: 1, k: "AAAA" }] }]) out.bad.push(await code(() => k.ring(b)));
out.newer = [[{ g: 2, n: 1 }, { g: 1, n: 9 }], [{ g: 1, n: 2, at: 1 }, { g: 1, n: 1, at: 9 }], [{ g: 1, n: 1, at: 9 }, { g: 1, n: 1, at: 1 }], [{ g: 1, n: 9 }, { g: 2, n: 1 }]].map(([a, b]) => k.newer(a, b));
""")
    cards = MEA["carduri"]
    mine = {"fise", "zi:ana"}
    first = MEA["drept"][0]["g"]
    res.check("в кольце врача — картотека и свой день", sorted(got.get("names") or []), sorted(mine))
    res.check("врач открыл своё и ничего больше", got.get("medic"),
              {x["name"]: x["vid"] if x["n"] in mine and x["card"]["g"] == first else None for x in cards})
    foreign = [r for r in got.get("any") or ["пусто"] if r not in ("id", "cheie")]
    res.check("чужое не открыть и с переписанной меткой", foreign, [])
    res.check("директор открыл всё нынешнее", got.get("boss"), {x["name"]: x["vid"] if x["card"]["g"] == first else None for x in cards})
    newest = max(d["g"] for d in MEA["drept"])
    res.check("после смены: два поколения дня, новое первым; картотека одна", got.get("gens"), {"fise": [first], "zi:ana": [newest, first]})
    res.check("и прежняя, и новая карточка дня читаются", got.get("both"), ["zi", "zi"])
    res.check("имени в связке нет — ключа нет", got.get("lost"), ["fise"])
    res.check("дальше двух поколений не копим", got.get("third"), [newest + 1, newest])
    res.check("кривая связка — отказ", got.get("bad"), ["json", "json", "json", "format"])
    res.check("новее — по поколению, потом по номеру; час не в счёт", got.get("newer"), [True, True, False, False])


SUITES = [("Ключи телефона: образцы программы открыты", suite_samples), ("Ключи телефона: обманщики", suite_refuse),
          ("Ключи телефона: PIN, половина, палец, записи", suite_pin), ("Ключи телефона: кольцо, поколения, права", suite_ring)]
