"""Шифрование приложения: ключ клиники, посылки и карточки (`core/app_key.py`), вторая сторона — `seal.js` и `inel.js` в node; образцы — `app_wire.json`."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

from harness import BOT, FIXTURES, PYTHON, ROOT, Result

sys.path.insert(0, str(BOT))

from app import dpapi  # noqa: E402
from app.core import app_key as ak  # noqa: E402

SEAL = ROOT / "cloud" / "app" / "assets" / "app" / "seal.js"
INEL = SEAL.with_name("inel.js")
WIRE = json.loads((FIXTURES / "app_wire.json").read_text(encoding="utf-8"))
MEA = WIRE["mea"]
KINDS = {**WIRE["kinds"], **MEA["kinds"]}
PARCELS, REFUSE = WIRE["parcels"] + MEA["parcels"], WIRE["refuse"] + MEA["refuse"]
KEYS = WIRE["keys"]
CLINIC, PHONE = "c_0a1b2c3d4e5f", "t_1f2e3d4c5b6a"

# команды одному запуску node: [имя, доводы]; ответ — значение или {code} отказа
_JS = """
import fs from 'node:fs';
const [wire, ops] = JSON.parse(fs.readFileSync(0, 'utf8'));
const s = await import(process.argv[1]);
globalThis.document = { body: { dataset: { seal: process.argv[1] } } };
const inel = await import(process.argv[2]);
const hex = (b) => Buffer.from(b).toString('hex'), un = (h) => Uint8Array.from(Buffer.from(h, 'hex'));
const pairOf = async (d, raw) => ({ pk: s.b64(raw), sk: await crypto.subtle.importKey('jwk', { kty: 'EC', crv: 'P-256', d,
  x: s.b64(raw.slice(1, 33)), y: s.b64(raw.slice(33)) }, { name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits']) });
const pair = (name) => pairOf(wire.keys[name].d, s.unb64(wire.keys[name].pk, 65));
const rfcPair = (v, who) => v['sk' + who] ? pairOf(s.b64(un(v['sk' + who])), un(v['pk' + who])) : null;
const run = {
  async rfc(mode) {
    const v = wire.rfc[mode], o = { info: un(v.info), aad: un(v.aad) }, me = await rfcPair(v, 'Rm'), from = await rfcPair(v, 'Sm');
    const x = await s.hpkeSeal({ ...o, to: me.pk, from, plain: un(v.pt), eph: await rfcPair(v, 'Em') });
    const p = await s.hpkeOpen({ ...o, me, from: from && from.pk, enc: s.b64(un(v.enc)), ct: un(v.ct) });
    return { enc: hex(s.unb64(x.enc, 65)), ct: hex(x.ct), pt: hex(p) };
  },
  async open(p) {
    const a = { me: await pair(p.me), from: p.from, clinic: p.clinic, phone: p.phone, enc: p.enc, ct: p.ct, s: p.s };
    const by = { ore: () => s.openOre({ ...a, seq: p.ref }), raspuns: () => s.openRaspuns({ ...a, id: p.ref }),
      rasp: () => s.openRasp({ ...a, id: p.ref }), chei: () => s.openChei({ ...a, seq: p.ref, seen: p.seen ?? p.ref - 1 }) };
    return by[p.kind]();
  },
  porunca: async (a) => s.sealPorunca({ ...a, me: a.me && await pair(a.me) }),
  card: async ({ key, ...ask }) => inel.openCard(await inel.cardKey(key), ask),
  cerere: (a) => s.sealCerere(a),
  rezervare: async (a) => s.sealRezervare({ ...a, me: a.me && await pair(a.me) }),
  unb64: ([t, most]) => hex(s.unb64(t, most)),
  kid: (pk) => s.kidOf(pk),
  kinds: () => s.KINDS,
  bind: (b) => { const r = s.bind(b.kind, b); return [Buffer.from(r.info).toString(), Buffer.from(r.aad).toString()]; },
  async fresh() {
    const p = await s.newPair();
    let out = 'exported';
    try { await crypto.subtle.exportKey('jwk', p.sk); } catch { out = 'closed'; }
    return { pk: p.pk, out, extractable: p.sk.extractable, id: s.newId() };
  },
};
const out = [];
for (const [name, arg] of ops) {
  try { out.push({ got: await run[name](arg) }); } catch (e) {
    out.push({ code: e instanceof s.SealError ? e.code : 'чужая ошибка: ' + e, text: String(e.message) });
  }
}
console.log(JSON.stringify(out));
"""


def _node(ops: list) -> list[dict]:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("node не найден в PATH")
    p = subprocess.run([node, "--input-type=module", "-e", _JS, "--", SEAL.as_uri(), INEL.as_uri()], input=json.dumps([WIRE, ops]),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if p.returncode:
        raise RuntimeError((p.stdout + p.stderr)[-1500:])
    return json.loads(p.stdout)


def _key(name: str) -> ak.ClinicKey:
    return ak._from_secret(KEYS[name]["d"])


def _open(p: dict) -> dict:
    key, frm = _key(p["me"]), p["from"]
    if p["kind"] == "cerere":
        return ak.open_cerere(key, p["clinic"], p["ref"], p["enc"], p["ct"])
    if p["kind"] == "rezervare":
        return ak.open_rezervare(key, p["clinic"], p["ref"], p["enc"], p["ct"], phone=p["phone"], phone_pk=frm)
    if p["kind"] == "porunca":
        return ak.open_porunca(key, p["clinic"], p["ref"], p["enc"], p["ct"], phone=p["phone"], phone_pk=frm, s=p["s"])
    raise AssertionError(p["kind"])


def _refused(fn) -> tuple[str, bool]:
    """(код отказа, тянет ли исключение за собой чужое — с текстом библиотеки или содержимым)."""
    try:
        fn()
    except ak.SealError as e:
        return str(e), e.__context__ is not None and not e.__suppress_context__
    except Exception as e:  # noqa: BLE001 — чужая ошибка уронила бы забор посылок
        return f"чужая ошибка: {e!r}", True
    return "принято", False


def _hpke_seal(v: dict) -> tuple[str, str]:
    """Сообщение вектора RFC библиотекой программы: одноразовый ключ — из вектора."""
    from Cryptodome.Protocol import HPKE
    b = bytes.fromhex

    def key(who: str):
        return ak._from_secret(ak.b64(b(v["sk" + who]))).sk if "sk" + who in v else None

    class Fixed:
        import_key = staticmethod(HPKE.ECC.import_key)
        generate = staticmethod(lambda curve: key("Em"))

    was, HPKE.ECC = HPKE.ECC, Fixed
    try:
        c = HPKE.new(receiver_key=key("Rm").public_key(), sender_key=key("Sm"), info=b(v["info"]),
                     aead_id=HPKE.AEAD.AES128_GCM)
        return c.enc.hex(), c.seal(b(v["pt"]), b(v["aad"])).hex()
    finally:
        HPKE.ECC = was


def suite_wire(res: Result) -> None:
    """Векторы RFC и готовые посылки: обе стороны видят одни байты."""
    b = bytes.fromhex
    js = _node([["rfc", "base"], ["rfc", "auth"], ["kinds", None], ["kid", KEYS["clinic"]["pk"]]])
    for i, mode in enumerate(("base", "auth")):
        v = WIRE["rfc"][mode]
        res.check(f"RFC 9180 {mode}: программа запечатала байт в байт", _hpke_seal(v), (v["enc"], v["ct"]))
        from Cryptodome.Protocol import HPKE
        sender = ak._public(ak.b64(b(v["pkSm"]))) if mode == "auth" else None
        got = HPKE.new(receiver_key=ak._from_secret(ak.b64(b(v["skRm"]))).sk, enc=b(v["enc"]), sender_key=sender,
                       info=b(v["info"]), aead_id=HPKE.AEAD.AES128_GCM).unseal(b(v["ct"]), b(v["aad"]))
        res.check(f"RFC 9180 {mode}: программа вскрыла", got.hex(), v["pt"])
        res.check(f"RFC 9180 {mode}: seal.js — байт в байт в обе стороны", js[i].get("got"),
                  {"enc": v["enc"], "ct": v["ct"], "pt": v["pt"]})
    kinds = {k: {"auth": v.auth, "step": v.step, "cap": v.cap} for k, v in ak.KINDS.items()}
    res.check("виды посылок программы — как в образцах", kinds, KINDS)
    res.check("виды посылок seal.js — как в образцах", js[2].get("got"), KINDS)
    res.check("номер ключа: программа, seal.js и образец", (_key("clinic").kid, js[3].get("got")),
              (KEYS["clinic"]["kid"],) * 2)

    for x, r in zip(WIRE["bind"], _node([["bind", x] for x in WIRE["bind"]]), strict=True):
        want = [x["info"], x["aad"]]
        got = ak.bind(x["kind"], x["clinic"], x["kid"], x["ref"], x["phone"])
        res.check(f"info и aad вида {x['kind']}: программа и seal.js", ([p.decode() for p in got], r.get("got")),
                  (want, want))

    most = WIRE["b64"]["most"]
    bad = WIRE["b64"]["bad"] + [WIRE["b64"]["over"]]
    js = _node([["unb64", [t, most]] for t in WIRE["b64"]["good"] + bad])
    for t, r in zip(WIRE["b64"]["good"], js):
        res.check(f"base64url {t[:8]!r}: принят одинаково", r.get("got"), ak.unb64(t, most).hex())
    for t, r in zip(bad, js[len(WIRE["b64"]["good"]):], strict=True):
        res.check(f"base64url {t[:8]!r}: отказ с обеих сторон",
                  (_refused(lambda t=t: ak.unb64(t, most))[0], r.get("code")), ("format", "format"))

    ours = [p for p in PARCELS if p["me"] == "clinic"]
    theirs = [p for p in PARCELS if p["me"] == "phone"]
    res.check("образцы: посылка каждого вида есть", {p["kind"] for p in PARCELS}, set(ak.KINDS))
    for p in ours:
        res.check(f"образец «{p['name']}» вскрыт программой", _open(p), p["body"])
    for p, r in zip(theirs, _node([["open", p] for p in theirs]), strict=True):
        res.check(f"образец «{p['name']}» вскрыт seal.js", r.get("got"), p["body"])

    link = WIRE["link"]
    raw = [link["lid"].encode()] + [ak.unb64(KEYS[k]["pk"], 65) for k in ("clinic", "phone")]
    nc, nt = ak.unb64(link["nc"], 16), ak.unb64(link["nt"], 16)

    def digest(*parts: bytes) -> bytes:
        return hashlib.sha256(b"".join(len(x).to_bytes(2) + x for x in parts)).digest()

    res.check("образец кода подключения: обязательство и шесть цифр",
              (ak.b64(digest(b"DentPilot legare v1", *raw, nt)),
               f"{int.from_bytes(digest(b'DentPilot cod v1', *raw, nc, nt)[:4]) % 10**6:06d}"), (link["com"], link["cod"]))


def suite_cross(res: Result) -> None:
    """Живые посылки в обе стороны: телефон — node, программа — Python."""
    key, phone = _key("clinic"), KEYS["phone"]["pk"]
    ids = [p["ref"] for p in WIRE["parcels"] if p["kind"] == "rezervare"]
    body = {"v": 1, "nume": "Ștefan Ţurcanu 🦷 «Иван»", "motiv": "x" * 200}
    to = {"to": key.pk, "clinic": CLINIC}
    rez = {**to, "me": "phone", "phone": PHONE}
    js = _node([["cerere", {**to, "id": ids[0], "body": body}],
                ["rezervare", {**rez, "id": ids[0], "body": {"v": 1, "op": "pune", "med": "d3", "min": 45}}],
                ["rezervare", {**rez, "id": ids[1], "body": {"v": 1, "op": "anuleaza"}}],
                ["rezervare", {**rez, "me": None, "id": ids[0], "body": {"v": 1}}],
                ["cerere", {**to, "id": ids[0], "body": {"nume": "a\ud83d"}}],
                ["cerere", {**to, "id": ids[0], "body": {"nume": "я" * 1000}}],
                ["fresh", None], ["cerere", {**to, "id": ids[0], "body": None}], ["cerere", {**to, "id": ids[0], "body": []}]])
    res.check("не объект seal.js не запечатывает", [r.get("code") for r in js[7:]], ["json", "json"])
    cer, pune, anu = (r.get("got") or {} for r in js[:3])
    res.check("номер ключа едет с посылкой телефона", {x.get("kid") for x in (cer, pune, anu)}, {key.kid})
    res.check("заявка: телефон → программа", ak.open_cerere(key, CLINIC, ids[0], cer["enc"], cer["ct"]), body)
    who = {"phone": PHONE, "phone_pk": phone}
    res.check("бронь: телефон → программа", ak.open_rezervare(key, CLINIC, ids[0], pune["enc"], pune["ct"], **who),
              {"v": 1, "op": "pune", "med": "d3", "min": 45})
    res.check("отмена: телефон → программа", ak.open_rezervare(key, CLINIC, ids[1], anu["enc"], anu["ct"], **who),
              {"v": 1, "op": "anuleaza"})
    res.check("бронь и отмена неотличимы по длине", len(pune["ct"]), len(anu["ct"]))
    res.check("бронь без пары телефона seal.js не запечатывает", js[3].get("code"), "sender")
    cut = js[4]["got"]
    res.check("обрезанный эмодзи в заявке не делает её нечитаемой",
              ak.open_cerere(key, CLINIC, ids[0], cut["enc"], cut["ct"]), {"nume": "a\ufffd"})
    res.check("заявка больше предела: отказ до отправки", js[5].get("code"), "size")
    fresh = js[6]["got"]
    res.check("ключ телефона неизвлекаем", (fresh["out"], fresh["extractable"]), ("closed", False))
    res.ok("номер посылки — по форме провода", bool(re.fullmatch(WIRE["patterns"]["id"], fresh["id"])), fresh["id"])

    ans = {"v": 1, "cod": "busy", "med": "Dr. Țîrdea"}
    ore = {"v": 1, "z": [[i, i + 5] for i in range(4000)]}
    a = ak.seal_raspuns(key, CLINIC, ids[0], ans, **who)
    o = ak.seal_ore(key, CLINIC, 7, ore, **who)
    most = {"v": 1, "z": ""}
    most["z"] = "ț" * ((48 * 1024 - len(json.dumps(most, separators=(",", ":")))) // 2)
    big = ak.seal_ore(key, CLINIC, 8, most, **who)
    p = {"me": "phone", "from": key.pk, "clinic": CLINIC, "phone": PHONE}
    js = _node([["open", {**p, "kind": "raspuns", "ref": ids[0], "enc": a[0], "ct": a[1]}],
                ["open", {**p, "kind": "ore", "ref": 7, "enc": o[0], "ct": o[1]}],
                ["open", {**p, "kind": "ore", "ref": 8, "enc": big[0], "ct": big[1]}]])
    res.check("ответ: программа → телефон", js[0].get("got"), ans)
    res.check("снимок часов: программа → телефон", js[1].get("got"), ore)
    size = len(ak.unb64(big[1], 64 * 1024))
    res.check("самый большой снимок (48 КБ) с дополнением: телефон открыл, предел шифровки и тела запроса не задет",
              (js[2].get("got") == most, size % 1024, size <= 64 * 1024, len(big[1]) + 1024 < 96 * 1024), (True, ak.TAG, True, True))
    day = [[[[108, 156, 168, 228], []], 0]] * 7
    some = [[[[108, 156, 168, 228], [114, 120, 180, 186]], 0], *day[1:]]
    res.check("пустой и слегка занятый снимок — одной длины",
              len({len(ak.seal_ore(key, CLINIC, 9, {"v": 1, "z": z}, **who)[1]) for z in (day, some)}), 1)
    res.check("ответ дополнен до шага", len(ak.unb64(a[1], 1024)) % 256, ak.TAG)
    for label, body in (("NaN", {"z": float("nan")}), ("половину суррогатной пары", {"z": "a\ud83d"}), ("не объект", [1])):
        res.check(f"{label} программа не запечатывает",
                  _refused(lambda b=body: ak.seal_raspuns(key, CLINIC, ids[0], b, **who)), ("json", False))
    res.check("номер снимка сверх точного числа телефона — отказ",
              _refused(lambda: ak.seal_ore(key, CLINIC, 2 ** 53, {}, **who))[0], "bind")
    res.check("снимок больше предела: отказ, а не обрезка",
              _refused(lambda: ak.seal_ore(key, CLINIC, 8, {"z": "x" * 65536}, **who))[0], "size")


def suite_refuse(res: Result) -> None:
    """Отказы образцов: каждый — своим кодом, без содержимого в тексте."""
    ours = [p for p in REFUSE if p["kind"] in ("cerere", "rezervare", "porunca")]
    theirs = [p for p in REFUSE if p not in ours]
    res.ok("seal.js и inel.js не пишут в консоль", not any("console" in f.read_text(encoding="utf-8") for f in (SEAL, INEL)))
    res.ok("отказы есть у обеих сторон", len(ours) > 20 and len(theirs) > 8, f"{len(ours)} и {len(theirs)}")
    for p in ours:
        res.check(f"{p['name']}: отказ, в ошибке только код", _refused(lambda p=p: _open(p)), (p["code"], False))
    for p, r in zip(theirs, _node([["open", p] for p in theirs]), strict=True):
        res.check(f"{p['name']} (seal.js)", (r.get("code"), r.get("text")), (p["code"],) * 2)
    # забытый ключ отправителя: библиотека перешла бы в base молча
    rez = next(p for p in WIRE["refuse"] if p["name"].startswith("бронь в режиме base"))
    key = _key("clinic")
    bound = ak.bind("rezervare", rez["clinic"], key.kid, rez["ref"], rez["phone"])
    res.check("бронь в режиме base не вскрыть и в обход двери",
              _refused(lambda: ak._open("rezervare", key, bound, rez["enc"], rez["ct"]))[0], "sender")
    res.check("заявку с ключом отправителя не вскрывают",
              _refused(lambda: ak._open("cerere", key, bound, rez["enc"], rez["ct"], key.sk.public_key()))[0], "sender")


def suite_orders(res: Result) -> None:
    """Поручение, ответ и связка вживую в обе стороны; предел — вместе с меткой."""
    key, phone = _key("clinic"), KEYS["phone"]["pk"]
    who = {"phone": PHONE, "phone_pk": phone}
    long = next(p for p in MEA["parcels"] if "300 знаков" in p["name"])["body"]
    id = MEA["parcels"][3]["ref"]

    def of(size: int) -> dict:
        body = {"v": 1, "nota": ""}
        return {**body, "nota": "x" * (size - len(json.dumps(body, separators=(",", ":"))))}

    to = {"to": key.pk, "me": "phone", "clinic": CLINIC, "phone": PHONE, "id": id}
    js = _node([["porunca", {**to, "body": long}], ["porunca", {**to, "body": of(3584)}], ["porunca", {**to, "body": of(3585)}],
                ["porunca", {**to, "me": None, "body": long}]])
    got = js[0]["got"]
    res.check("заметка в 300 знаков кириллицей с полным «было»: телефон → программа",
              ak.open_porunca(key, CLINIC, id, got["enc"], got["ct"], **who), long)
    full = js[1].get("got") or {"enc": "", "ct": ""}
    res.check("3584 полезных байта телефон запечатал, программа вскрыла; 3585 — отказ",
              (ak.open_porunca(key, CLINIC, id, full["enc"], full["ct"], **who) == of(3584), js[2].get("code")), (True, "size"))
    res.check("поручение без пары телефона не запечатать", js[3].get("code"), "sender")

    enc, ct = ak.seal_rasp(key, CLINIC, id, of(3584), **who)
    res.check("ответ: 3585 байт — отказ", _refused(lambda: ak.seal_rasp(key, CLINIC, id, of(3585), **who)), ("size", False))
    most = {"v": 1, "om": "o_" + "z" * 14, "chei": [{"n": f"zi:medic-cu-nume-lung-{i}", "g": 1800000000 + i, "k": "A" * 22} for i in range(24)]}
    cenc, cct = ak.seal_chei(key, CLINIC, 1800000000999, most, **who)
    p = {"me": "phone", "from": key.pk, "clinic": CLINIC, "phone": PHONE, "s": 1}
    chei = {**p, "kind": "chei", "ref": 1800000000999, "enc": cenc, "ct": cct}
    js = _node([["open", {**p, "kind": "rasp", "ref": id, "enc": enc, "ct": ct}], ["open", chei],
                ["open", {**chei, "seen": chei["ref"]}], ["open", {**chei, "seen": chei["ref"] + 1}], ["open", {**chei, "s": 2}]])
    res.check("ответ и связка на 24 ключа: программа → телефон", [r.get("got") for r in js[:2]], [of(3584), most])
    res.check("связка виденная, старше виденной и чужого набора — отказ", [r.get("code") for r in js[2:]], ["seq", "seq", "s"])
    res.check("набор шифров, которого нет, программа не принимает",
              [_refused(lambda s=s: ak.bind("porunca", CLINIC, key.kid, id, PHONE, s))[0] for s in (0, 2, True, "1")], ["s"] * 4)


def suite_cards(res: Result) -> None:
    """Карточки: формулы по образцам, запечатанное программой открывает `inel.js`, пределы."""
    root, clinic = ak.unb64(MEA["root"]["r"], 32), MEA["root"]["clinic"]
    for x in MEA["parti"]:
        res.check(f"метка из частей {x['parts']!r:.40}", ak.b64(ak.parti(*x["parts"])), x["out"])
    keys = {}
    for d in MEA["drept"]:
        k = ak.drept(root, clinic, d["n"], d["g"])
        c = keys[d["n"], d["g"]] = ak.card_key(d["n"], d["g"], k)
        res.check(f"ключ «{d['n']}», поколение {d['g']}", [ak.b64(k), ak.b64(c.kc), ak.b64(c.ki), c.t], [d[f] for f in ("k", "kc", "ki", "t")])
    res.ok("ключ карточек в repr не виден", not any(d["kc"] in repr(k) or repr(k.kc) in repr(k) for d, k in zip(MEA["drept"], keys.values())))
    for x in MEA["numere"]:
        res.check(f"номер «{x['stroka']}» ключом «{x['n']}»", ak.card_id(keys[x["n"], x["g"]], x["vid"], x["predmet"]), x["id"])
    kf = ak.print_key(root, clinic)
    res.check("ключ отпечатков", ak.b64(kf), MEA["root"]["kf"])
    for x in MEA["amprente"]:
        moved = {**x["body"], "h": {**x["body"]["h"], "n": 5, "at": 6}}
        res.check(f"отпечаток «{x['name']}» — от содержимого, без номера и часа",
                  (ak.fingerprint(kf, x["body"]), ak.fingerprint(kf, moved)), (x["fp"],) * 2)
    a = MEA["aad"]
    res.check("aad карточки", ak.b64(ak.parti(ak.CARD, a["clinic"], a["id"], a["t"], a["g"], a["s"])), a["out"])
    res.check("шаги, предел и набор — как в образцах",
              ({**ak.CARD_STEP, "*": ak.STEP}, ak.CARD_CAP["idx"], ak.RAW_CAP, ak.IV_LEN, ak.CARD_SET),
              (MEA["card"]["step"], MEA["card"]["cap"], MEA["card"]["raw_cap"], MEA["card"]["iv"], MEA["s"]))

    raw = {(d["n"], d["g"]): {f: d[f] for f in ("n", "g", "k")} for d in MEA["drept"]}
    ops, want = [], []
    for x in MEA["carduri"]:
        at = x["n"], x["card"]["g"]
        mine = ak.seal_card(keys[at], clinic, x["vid"], x["predmet"], x["body"])
        same = {f: x["card"][f] for f in ("id", "t", "g", "s")}
        res.check(f"карточка «{x['name']}»: номер, метка, поколение и длина — как в образце",
                  ({f: mine[f] for f in same}, len(mine["ct"])), (same, len(x["card"]["ct"])))
        res.ok(f"карточка «{x['name']}»: nonce каждый раз новый", mine["iv"] != ak.seal_card(keys[at], clinic, x["vid"], x["predmet"], x["body"])["iv"])
        for card in (mine, x["card"]):
            ops.append(["card", {"key": raw[at], "clinic": clinic, "vid": x["vid"], "predmet": x["predmet"], "card": card}])
            want.append(x["body"])
    for op, w, r in zip(ops, want, _node(ops), strict=True):
        res.check(f"карточка {op[1]['vid']}|{op[1]['predmet']}: inel.js открыл", r.get("got"), w)

    key = keys["fise", 1800000000]
    noise = "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(16000))
    body = lambda vid, n: {"h": {"v": 1, "k": vid, "n": 1, "at": 1}, "x": noise[:n]}  # noqa: E731
    res.check("фиша больше 64 КиБ — отказ, указателю она по размеру",
              (_refused(lambda: ak.seal_card(key, clinic, "fisa", "1", body("fisa", 200_000)))[0],
               _refused(lambda: ak.seal_card(key, clinic, "idx", "", body("idx", 200_000)))[0],
               _refused(lambda: ak.seal_card(key, clinic, "idx", "", body("idx", 800_000)))[0]), ("size", "принято", "size"))
    res.check("сжатое по размеру, а разжатое телефон не откроет — отказ",
              _refused(lambda: ak.seal_card(key, clinic, "idx", "", {**body("idx", 0), "x": "a" * ak.RAW_CAP}))[0], "size")
    res.check("ключ права: чужая форма корня, клиники, имени и поколения — отказ",
              [_refused(lambda a=a: ak.drept(*a))[0] for a in ((root[:31], clinic, "fise", 1), (root, "a|b", "fise", 1), (root, clinic, "", 1),
                                                               (root, clinic, "fise", 0), (root, clinic, "fise", True))], ["bind"] * 5)


class _Log(logging.Handler):
    def __init__(self):
        super().__init__(0)
        self.said: list[str] = []

    def emit(self, record):
        self.said.append(record.getMessage())


def suite_key(res: Result) -> None:
    """Файл ключа: рождение по вызову, защита Windows, «не расшифровался» и «испорчен» — разные состояния."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_appkey_"))
    path, was, unprotect, protect = tmp / ak.NAME, ak._path, dpapi.unprotect, dpapi.protect
    log = _Log()
    logging.getLogger().addHandler(log)
    ak._path = lambda: path
    try:
        res.check("файла нет — ключа нет", ak.read(), (ak.ABSENT, None))
        res.ok("чтение ключа не рождает", not path.exists())
        key = ak.create()
        text = path.read_text(encoding="utf-8")
        saved = json.loads(text)
        secret = ak.b64(int(key.sk.d).to_bytes(32))
        res.check("в файле — номер, открытый ключ и закрытый под DPAPI",
                  (sorted(saved), saved["kid"], saved["pk"], saved["sk"][:6]), (["kid", "pk", "sk", "v"], key.kid, key.pk, "dpapi:"))
        said = [text, repr(key), str(key), *log.said]
        res.ok("закрытого ключа нет ни в файле, ни в repr, ни в логе",
               not any(secret in s or str(int(key.sk.d)) in s for s in said), "нашёлся")
        state, again = ak.read()
        res.check("ключ читается обратно", (state, again), (ak.READY, key))
        res.check("второй вызов отдаёт тот же ключ", (ak.create(over_lost=True).kid, path.read_text("utf-8")),
                  (key.kid, text))
        res.check("временного файла не осталось", [p.name for p in tmp.iterdir()], [ak.NAME])
        clinic = ak.seal_raspuns(key, CLINIC, "A" * 22, {"v": 1}, phone=PHONE, phone_pk=KEYS["phone"]["pk"])
        res.check("рождённым ключом запечатано", len(ak.unb64(clinic[0], 65)), 65)

        newer = ak.create(anew=True)
        res.ok("`anew` заменяет и годный ключ", newer.kid != key.kid and ak.read() == (ak.READY, newer))
        path.write_text(text, encoding="utf-8")

        dpapi.unprotect = lambda s: None
        res.check("DPAPI не расшифровал — unreadable", ak.read(), (ak.UNREADABLE, None))
        try:
            ak.create()
            got = "создан"
        except ak.KeyProblem as e:
            got = str(e)
        res.check("поверх нечитаемого без разрешения — отказ, файл цел", (got, path.read_text("utf-8")),
                  (ak.UNREADABLE, text))
        dpapi.unprotect = unprotect

        for label, broken in (("пустое значение", {**saved, "sk": ""}), ("открытое значение", {**saved, "sk": secret}),
                              ("чужой номер", {**saved, "kid": "k_000000000000"}),
                              ("чужой открытый ключ", {**saved, "pk": KEYS["phone"]["pk"]}),
                              ("нулевой ключ", {**saved, "sk": dpapi.protect(ak.b64(bytes(32)))}),
                              ("не ключ", {**saved, "sk": dpapi.protect("не ключ")}), ("не объект", [1])):
            path.write_text(json.dumps(broken), encoding="utf-8")
            res.check(f"{label} — damaged, а не «ключа нет»", ak.read(), (ak.DAMAGED, None))
        path.write_bytes(b"\xff{")
        res.check("не UTF-8 — damaged", ak.read(), (ak.DAMAGED, None))
        fresh = ak.create(over_lost=True)
        res.ok("с разрешением рождается новый ключ", fresh.kid != key.kid and ak.read() == (ak.READY, fresh))

        path.unlink()
        path.mkdir()
        try:
            got = ak.read()[0]
        except OSError:
            got = "OSError"
        res.check("файл не открывается — ошибка, а не «ключа нет»", got, "OSError")
        path.rmdir()

        dpapi.protect = lambda s: None
        try:
            ak.create()
            got = "создан"
        except ak.KeyProblem as e:
            got = str(e)
        res.check("без DPAPI ключ не рождается и файла нет", (got, path.exists()), ("dpapi", False))
        dpapi.protect = protect

        # место файла — рядом с clinic.json; своим процессом: engine читает профиль при импорте
        (tmp / "clinic.json").write_bytes((BOT / "app" / "clinic.json").read_bytes())
        env = {**os.environ, "CLINIC_CONFIG": str(tmp / "clinic.json"), "DATABASE_URL": f"sqlite:///{(tmp / 'x.db').as_posix()}",
               "DENTART_DATA_DIR": str(tmp), "PYTHONUTF8": "1"}
        code = ("import sys\nfrom app.core import app_key as ak\nassert not any(m.startswith('Cryptodome') for m in sys.modules)\n"
                "k = ak.create()\nassert ak.read() == (ak.READY, k)\nprint(ak._path())")
        p = subprocess.run([str(PYTHON), "-c", code], cwd=BOT, env=env, capture_output=True, text=True, encoding="utf-8",
                           timeout=60)
        res.check("ключ ложится рядом с clinic.json", (p.returncode, pathlib.Path(p.stdout.strip() or "."), path.exists()),
                  (0, path, True))
        res.check("модуль ничего не пишет в лог", log.said, [])
    finally:
        ak._path, dpapi.unprotect, dpapi.protect = was, unprotect, protect
        logging.getLogger().removeHandler(log)
        shutil.rmtree(tmp, ignore_errors=True)


# запуск desktop.py как программы; довод 1 — правка до него, дальше — доводы самой программы
_RUN = """
import runpy, sys
fix, sys.argv = sys.argv[1], ['desktop.py', *sys.argv[2:]]
if fix:
    from app.core import app_key as ak
    exec(fix)
try:
    runpy.run_path('desktop.py', run_name='__main__')
finally:
    print('|', *sorted(m for m in ('app.core.app_key', 'app.db', 'app.engine', 'sqlite3') if m in sys.modules))
"""


def suite_build(res: Result) -> None:
    """`--check-seal`: проверка сборки не касается клиники, видит порчу, прочие запуски не меняет."""
    keys = ("info", "aad", "pt", "skRm", "pkSm", "skSm", "enc", "ct")
    res.check("векторы программы — векторы образцов", ak.RFC,
              {m: {k: v[k] for k in keys if k in v} for m, v in WIRE["rfc"].items()})
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_seal_"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("DENTART_") and k not in ("CLINIC_CONFIG", "DATABASE_URL")}
    env |= {"DENTART_DATA_DIR": str(tmp / "data"), "ProgramData": str(tmp / "pd"), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    (tmp / "data").mkdir()
    (tmp / "pd").mkdir()

    def run(*args: str, fix: str = "") -> tuple[int, str, str, str]:
        p = subprocess.run([str(PYTHON), "-c", _RUN, fix, *args], cwd=BOT, env=env, capture_output=True, text=True,
                           encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        said, _, mods = p.stdout.rpartition("|")
        return p.returncode, said.strip(), mods.strip(), p.stderr

    try:
        code, said, mods, err = run("--check-seal")
        res.check("проверка сборки: ok, код 0", (code, said, err), (0, "ok", ""))
        res.check("она не тянет ни базу, ни профиль клиники", mods, "app.core.app_key")
        for step, fix in (("base", "ak.RFC['base']['ct'] = ak.RFC['base']['ct'][:-2] + '00'"),
                          ("auth", "ak.RFC['auth']['pkSm'] = '04a92719c6195d5085104f469a8b9814d5838ff72b60501e2c4466'"
                                   " 'e5e67b325ac98536d7b61a1af4b78e5b7f951c0900be863c403ce65c9bfcb9382657222d18c4'"),
                          ("base", "ak.RFC['base']['pt'] = '00'"),
                          ("base", "ak._ecc = lambda: 1 / 0"),
                          ("seal", "ak.seal_raspuns = lambda *a, **k: 1 / 0")):
            res.check(f"проверка сборки краснеет: {fix[:36]}…", run("--check-seal", fix=fix)[:2], (1, step))
        plain = run()
        res.ok("обычный запуск без оболочки — прежний отказ, модуля ключа не грузит",
               plain[0] == 2 and not plain[1] and not plain[2] and "motorul programului" in plain[3], repr(plain))
        for args in (("--check-seal", "x"), ("x", "--check-seal"), ("--check-seal", "--check-seal")):
            res.check(f"не единственный довод {args} — обычный запуск", run(*args), plain)
        priv = run("--privileged", "--check-seal")
        res.ok("--privileged остаётся своей дверью", priv[0] == 2 and "отклонено" in priv[3] and not priv[2], repr(priv))
        res.check("в папке данных и ProgramData ничего не появилось", [p.name for d in ("data", "pd") for p in (tmp / d).iterdir()], [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
