"""Поручения с телефона сотрудника: свободные часы, очередь, экраны записи и «Trimise de pe telefon» — в node."""
import ast
import asyncio
import json
import re
from datetime import date, datetime, timedelta, timezone

import test_telpage as tp
from harness import CLOUD, ROOT, Result

ASSETS = CLOUD / "app" / "assets" / "app"
APP = CLOUD.parent / "bot" / "app"
WIRE = json.loads((ROOT / "tests" / "fixtures" / "porunci.json").read_text(encoding="utf-8"))
_HEAD = tp._APP_RUN.partition("const S = {};\n")[0]
_TAIL = "for (const [name, f] of Object.entries(S))" + tp._APP_RUN.partition("for (const [name, f] of Object.entries(S))")[2]


def _play(res: Result, run: str, want: dict, what: str) -> None:
    files = {**tp._files(run), **EXTRA}
    out = tp._node(res, files.pop("run.js"), files)
    if out is None:
        return
    for name, must in want.items():
        res.check(f"{what}: {name}", out.get(name), must)
    res.check(f"{what}: проверка знает каждый ответ скрипта", {k: v for k, v in out.items() if k not in want}, {})


# ---------- свободные часы ----------

def _engine() -> dict:
    """Правило свободных часов программы, исполненное из её же исходника: облако её не импортирует."""
    env = {"datetime": datetime, "timedelta": timedelta, "date": date, "_iso": str, "ROWS": []}

    async def fetch(sql: str, *_a) -> list[dict]:
        live = re.findall(r"'(\w+)'", re.search(r"status IN \(([^)]*)\)", sql)[1])
        return [r for r in env["ROWS"] if r["status"] in live]
    env["_fetch"] = fetch
    for path, names in (("engine.py", ("START_STEP", "OFFER_STEP", "DUR_STEP", "DUR_MAX", "MOVE_FIT", "DURATIONS", "offer_step", "_overlaps", "_free_in", "dur_ok")),
                        ("db/slots.py", ("_ACT_SQL", "CONTROL_LANE", "_lane")), ("db/schedule.py", ("busy_lanes",))):
        tree = ast.parse((APP / path).read_text(encoding="utf-8"))
        body = [n for n in tree.body if getattr(n, "name", "") in names or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in names)]
        exec(compile(ast.Module(body, []), path, "exec"), env)  # noqa: S102
    return env


_CABS = (["c1"], ["c1", "c2"], [])
_WINS = ([[540, 780], [840, 1080]], [[480, 1140]], [[600, 630]], [])
# врач уже занят: минута, длительность, кабинет, вид, состояние
_BUSY = (
    [], [(540, 60, "c1", "", "confirmed"), (840, 45, "c1", "", "waiting")], [(600, 30, "c1", "", "confirmed"), (600, 90, "c2", "", "arrived"), (690, 20, "c2", "", "confirmed")],
    [(540, 120, "", "rez", "confirmed")], [(540, 240, "~control", "", "confirmed"), (900, 30, "c9", "", "confirmed")],
    [(540, 60, "c1", "", "cancelled"), (600, 60, "c1", "", "noshow"), (660, 60, "c1", "", "done"), (855, 0, "c1", "", "confirmed")],
)


def _program_starts(env: dict, wins: list, busy: tuple, cab: list, dur: int, now: int) -> list[int]:
    zero = datetime(2027, 1, 14, tzinfo=timezone.utc)
    at = lambda m: zero + timedelta(minutes=m)      # noqa: E731
    env["_windows"] = lambda _dk, _d: [(at(a), at(b)) for a, b in wins]
    env["ROWS"] = [{"starts_at": at(m), "duration_min": d, "room_id": c, "source": "note" if tip else "admin", "status": st} for m, d, c, tip, st in busy]
    lanes = asyncio.run(env["busy_lanes"]("ana", "Dr. Ana", zero, at(1440), tuple(cab)))
    return [int((t - zero).total_seconds()) // 60 for t in env["_free_in"]("ana", zero.date(), dur, lanes, at(now))]


_FREE_RUN = r"""
import { readFileSync } from "node:fs";
const L = await import("./liber.mjs"), q = JSON.parse(readFileSync("free.json", "utf8")), v = (rows) => rows.map(([m, d, cab, tip, st]) => ({ m, d, cab, st, ...(tip && { tip }) }));
const out = { starts: q.map(([wins, busy, cab, dur, now]) => L.starts({ viz: v(busy), wins, cab, dur, now })), max: L.DUR_MAX, few: L.DURATIONS, ok: [...Array(260).keys()].filter(L.durOk) };
const day = [[540, 780]], one = [[600, 60, "c1", "", "confirmed"]];
out.muta = [L.starts({ viz: [], wins: day, cab: ["c1"], dur: 90, move: true }).at(-1), L.starts({ viz: [], wins: day, cab: ["c1"], dur: 90 }).at(-1), L.starts({ viz: v(one), wins: day, cab: ["c1"], dur: 60, move: true })];
out.mine = [L.starts({ viz: L.withMine(v(one), [{ m: 660, d: 30 }], ["c1"]), wins: day, cab: ["c1"], dur: 30 }), L.starts({ viz: L.withMine(v(one), [{ m: 600, d: 60 }], ["c1", "c2"]), wins: day, cab: ["c1", "c2"], dur: 60 })];
process.stdout.write(JSON.stringify(out));
"""


def suite_free(res: Result) -> None:
    """`liber.js` отвечает то же, что `free_starts` программы, на каждом образце дня."""
    env = _engine()
    asks = [(w, b, c, d, n) for w in _WINS for b in _BUSY for c in _CABS for d in (10, 15, 30, 45, 60, 90, 240) for n in (-1, 607)]
    want = [_program_starts(env, *a) for a in asks]
    res.ok("якорь: образцы разные и не пустые", len({tuple(x) for x in want}) > 60, str(len({tuple(x) for x in want})))
    out = tp._node(res, 'import("./run.mjs").catch((e) => { console.error(e); process.exit(1); });',
                   {"run.mjs": _FREE_RUN, "liber.mjs": tp._src("/app/liber.js"), "free.json": json.dumps(asks)})
    if out is None:
        return
    diff = [(a, x, y) for a, x, y in zip(asks, out["starts"], want, strict=True) if x != y]
    res.check(f"часы телефона — часы программы ({len(asks)} образцов)", diff[:2], [])
    res.check("длительности те же, что у программы", (out["max"], out["few"], out["ok"]), (env["DUR_MAX"], list(env["DURATIONS"]), [n for n in range(260) if env["dur_ok"](n)]))
    res.check("перенос: в приёме обязаны лежать первые полчаса; без переноса — весь визит; своё место занято", out["muta"],
              [780 - env["MOVE_FIT"], 690, [540, 660, 675, 690, 705, 720, 735, 750]])
    res.check("ждущая запись занимает час: один кабинет — занят, второй свободен — встаёт в него", out["mine"],
              [[540, 555, 570, 690, 705, 720, 735, 750], [540, 660, 675, 690, 705, 720]])


# ---------- очередь ----------

# Облако и программа клиники для поручений: сервер содержимого не видит, программа открывает его настоящим ключом
_NOROD = r"""
import { createHash } from "node:crypto";
import * as seal from "./real.mjs";
const te = new TextEncoder(), sha = (t) => createHash("sha256").update(t).digest("hex");
export async function norod({ clinic, pair, phone }) {
  const n = { rows: new Map(), log: [], down: false, lose: 0, code: "", kid: await seal.kidOf(pair.pk), clinic, count: 1800000000000, body: new Map() };
  const amp = (r) => sha(`${r.st}|${r.luat ? 1 : 0}|${r.ct || ""}`).slice(0, 8), ok = (data) => ({ ok: true, code: "", data }), no = (code) => ({ ok: false, net: false, code, data: {} }), net = () => ({ ok: false, net: true, code: "unsure", data: {} });
  n.amp = amp;
  n.ask = async (path, body) => {
    n.log.push([path, structuredClone(body)]);
    if (n.down) return net();
    const bad = typeof n.code === "function" ? n.code(path, body) : n.code;
    return bad ? no(bad) : n.serve(path, body);
  };
  n.serve = (path, body) => {
    if (path === "porunci") {
      const was = n.rows.get(body.id), bytes = `${body.enc}|${body.ct}`;
      if (was && was.bytes !== bytes) return no("id_taken");
      if (!was) n.rows.set(body.id, { id: body.id, fel: body.fel, st: "trimis", luat: false, enc0: body.enc, ct0: body.ct, bytes, retrage: body.retrage });
      if (n.lose > 0) { n.lose -= 1; return net(); }
      return ok({ st: n.rows.get(body.id).st, at: 1, ...(body.retrage && { retras: true }) });
    }
    if (path === "porunci/seen") return ok({});
    const rand = [], lipsa = [];
    for (const [id, a] of body.am) { const r = n.rows.get(id); if (!r) lipsa.push(id); else if (!r.mut && amp(r) !== a) rand.push({ id, st: r.st, luat: r.luat ? 1 : 0, s: 1, enc: r.enc, ct: r.ct }); }
    return ok({ rand, lipsa, prog_at: 1 });
  };
  /** Программа забрала всё, что лежит, и прочла: тела по порядку прихода. */
  n.ia = async () => {
    const out = [];
    for (const r of n.rows.values()) {
      if (!n.body.has(r.id)) n.body.set(r.id, JSON.parse(new TextDecoder().decode(await seal.hpkeOpen({ me: pair, from: phone.pk, ...seal.bind("porunca", { clinic, kid: n.kid, phone: phone.id, ref: r.id }), enc: r.enc0, ct: seal.unb64(r.ct0, 4096) }))));
      r.luat = true;
      out.push({ id: r.id, ...n.body.get(r.id) });
    }
    return out;
  };
  n.spune = async (id, rasp, { de = pair, ca = id, la = id } = {}) => {
    const t = te.encode(JSON.stringify({ v: 1, n: ++n.count, id, ...rasp })), plain = new Uint8Array(Math.ceil((t.length + 16) / 512) * 512 - 16).fill(32); plain.set(t);
    const { enc, ct } = await seal.hpkeSeal({ to: phone.pk, from: de, ...seal.bind("rasp", { clinic, kid: n.kid, phone: phone.id, ref: ca }), plain });
    Object.assign(n.rows.get(la), { st: rasp.cod === "ok" ? "facut" : "refuzat", luat: true, enc, ct: seal.b64(ct) });
  };
  n.trimise = (fel = "p") => n.log.filter(([p, b]) => p === "porunci" && b.fel === fel).map(([, b]) => b);
  return n;
}
"""
EXTRA = {"porunci.json": json.dumps(WIRE, ensure_ascii=False), "norod.mjs": _NOROD}

_QUEUE_RUN = r"""
import { dom } from "./dom.mjs"; import { readFileSync } from "node:fs"; import { norod } from "./norod.mjs"; import * as seal from "./real.mjs";
dom({ seal: "./real.mjs", inel: "./inel.mjs" });
let lock = Promise.resolve(); const locks = { request: (_, f) => { const run = lock.then(f); lock = run.catch(() => {}); return run; } };
Object.defineProperty(globalThis, "navigator", { value: { onLine: true, locks }, configurable: true });
const P = await import("./porunci.mjs"), WIRE = JSON.parse(readFileSync("porunci.json", "utf8")), out = {}, S = {}, real = Date.now, MIN = 60000, DAY = 86400000;
const disk = () => { const s = { porunci: new Map(), vazut: new Map() }, log = []; return { s, log, all: async (k) => structuredClone([...s[k].values()]), get: async (k, id) => structuredClone(s[k].get(id)), put: async (k, r) => { log.push(["put", k, r.id]); if (S.full) throw new Error("quota"); s[k].set(r.id, structuredClone(r)); }, del: async (k, id) => { log.push(["del", k, id]); s[k].delete(id); }, text: () => JSON.stringify([...s.porunci.values(), ...s.vazut.values()]) }; };
/** Телефон со своим диском и свой народ на той стороне. `alt()` — приложение открыли заново на том же диске. */
async function lume() {
  const w = { ahead: 0, db: disk(), changed: 0 }, pair = await seal.newPair(), phone = await seal.newPair(), d = await crypto.subtle.generateKey({ name: "AES-GCM", length: 128 }, false, ["encrypt", "decrypt"]);
  w.pair = pair; w.n = await norod({ clinic: "c1", pair, phone: { id: "t_1", pk: phone.pk } });
  w.alt = async (ask = w.n.ask) => { const q = P.coada({ p: { id: "t_1", clinic: "c1", pk: pair.pk }, box: { d, pair: phone }, db: w.db, ask, now: () => real() + w.ahead, changed: () => { w.changed += 1; } }); await q.load(); return q; };
  w.q = await w.alt(); w.st = (id) => { const x = w.q.lista().find(({ o }) => o.id === id); return x && [x.s.k, x.s.cod].filter(Boolean).join(":"); };
  return w;
}
const nou = (m = "10:30", more = {}) => ({ op: "programeaza", ob: { pac: { id: 204, c: "9f3a11c0" } }, nou: { la: "2027-01-15T" + m, med: "ana", serv: "consultatie", dur: 30 }, vezi: { n: "Pavel Machetă", t: "+37360000099", d: 30 }, ...more });

S["тела"] = async () => {
  const w = await lume(), bad = [], p = WIRE.porunci.filter((x) => x.body.op !== "vazut");
  for (const { id, body: { op, ob, era, nou, in_loc } } of p) await w.q.pune({ id, op, ob, era, nou, in_loc, vezi: { n: "Pavel Machetă" } });
  await w.q.bate(); const got = await w.n.ia(), off = got.filter((x) => x.op === "renunta").map((x) => x.id), sent = p.filter(({ id, body }) => body.op === "renunta" || !p.some((x) => x.body.op === "renunta" && x.body.ob.por === id));
  let nr = 0, prec; const order = [...sent].sort((a, b) => (b.body.op === "renunta") - (a.body.op === "renunta"));
  for (const [i, { id, name, body }] of order.entries()) { const { id: gid, ...g } = got[i], want = { ...body, nr: ++nr, ...(prec ? { prec } : {}), ora: g.ora }; if (!prec) delete want.prec; const line = Object.fromEntries(["v", "op", "nr", "prec", "ora", "ob", "era", "nou", "in_loc"].filter((k) => k in want).map((k) => [k, want[k]])); prec = id; if (gid !== id || JSON.stringify(g) !== JSON.stringify(line)) bad.push([name, g, line]); }
  out["тело каждого поручения — образец договора, номера подряд, каждое помнит прежнее"] = [bad.slice(0, 2), got.length, off.length, p.length - sent.length];
  out["`ora` — часы телефона, `varsta` — секунды"] = [got.every((x) => Math.abs(x.ora - real()) < 60000), w.n.trimise().every((x) => x.varsta >= 0 && x.varsta < 60)];
  out["в открытых полях — только номер, вид, возраст и шифровка"] = [...new Set(w.n.trimise().map((x) => Object.keys(x).join()))].sort();
};
S["двойное нажатие"] = async () => {
  const w = await lume(), d = nou(), [a, b] = await Promise.all([w.q.pune(d), w.q.pune(d)]), c = await w.q.pune(d); await Promise.all([w.q.bate(), w.q.bate()]);
  out["двойное нажатие — одно поручение"] = [a.id === b.id && b.id === c.id, w.q.lista().length, w.n.trimise().length];
};
S["повтор"] = async () => {
  const w = await lume(), { id } = await w.q.pune(nou()); w.n.lose = 1; await w.q.bate(); const mid = w.st(id); w.q.close(); w.q = await w.alt(); await w.q.bate(); const [a, b] = w.n.trimise();
  out["ответ потерялся, приложение открыли заново — повтор теми же байтами"] = [mid, a.enc === b?.enc && a.ct === b?.ct && a.id === b?.id, w.st(id), w.n.rows.size];
  const w2 = await lume(); let sentAt = null; const q = await w2.alt(async (path, body) => { sentAt = w2.db.log.filter((x) => x[1] === "porunci" && x[2] === body.id).length; return new Promise(() => {}); }); const o = await q.pune(nou()); q.bate(); for (let i = 0; i < 200 && sentAt === null; i++) await new Promise((r) => setTimeout(r, 5));
  const again = await w2.alt(); lock = Promise.resolve(); await again.bate(); out["шифровка легла на диск раньше сети"] = [sentAt, w2.n.trimise().length, again.get(o.id).nr]; w2.q.close();
};
S["сервер не знает номера"] = async () => {
  const w = await lume(), { id } = await w.q.pune(nou()); await w.q.bate(); w.n.rows.clear(); await w.q.bate(); const [a, b] = w.n.trimise();
  out["сервер потерял поручение — послано ещё раз теми же байтами"] = [w.n.trimise().length, a.ct === b?.ct, w.n.rows.has(id), w.st(id)];
};
S["отзыв"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()); const child = await w.q.pune({ op: "anuleaza", ob: { por: a.id }, era: {}, nou: { cine: "pacient" }, vezi: {} }); await w.q.retrage(a.id); await w.q.bate();
  out["не печатали — убрано с телефона вместе с тем, что на нём держится; в сеть ничего"] = [w.q.toate().length, w.n.log.length, !w.q.get(child.id)];
  const b = await w.q.pune(nou("11:00")); await w.q.bate(); const c = await w.q.pune(nou("11:30")); await w.q.retrage(b.id); await w.q.retrage(b.id); await w.q.bate(); const s = w.n.trimise();
  out["отзыв ушёл один, вне очереди и назвал своё поручение"] = [s.map((x) => (x.retrage ? "renunta" : "alt")), s[1].retrage === b.id, s[2].id === c.id];
  const mid = w.st(b.id); await w.q.bate(); const mid2 = w.st(b.id); await w.n.ia(); const off = w.q.toate().find((x) => x.op === "renunta"); await w.n.spune(off.id, { cod: "ok" }); await w.q.bate();
  out["сервер сказал «снято» — ещё ждём; программа сказала — ушло из списка"] = [mid, mid2, w.st(b.id) ?? null];
  await w.n.spune(c.id, { cod: "ok", viz: { id: 530, c: "0c11d2e3" } }); await w.q.retrage(c.id); await w.q.bate(); const off2 = w.q.toate().find((x) => x.op === "renunta" && x.ob.por === c.id); await w.n.spune(off2.id, { cod: "deja", viz: { id: 530, c: "0c11d2e3" } }); await w.q.bate(); const x = w.q.lista().find(({ o }) => o.id === c.id);
  out["опоздали с отзывом — сказано, какой визит отменять"] = [x.s, x.deschis]; await w.q.inchide(c.id); out["«Am înțeles» на это закрывает вопрос только на телефоне"] = [w.q.deschise(), w.q.toate().filter((y) => y.op === "gata").length];
};
S["отзыв не взяли"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()); await w.q.bate(); await w.n.ia(); await w.q.retrage(a.id); await w.q.bate(); const offs = () => w.q.toate().filter((x) => x.op === "renunta"), was = w.st(a.id); await w.n.spune(offs()[0].id, { cod: "eroare" }); await w.q.bate(); const mid = w.st(a.id);
  await w.q.retrage(a.id); await w.q.bate(); const again = w.st(a.id); await w.n.ia(); await w.n.spune(offs().at(-1).id, { cod: "ok" }); await w.q.bate(); out["программа отзыв не взяла — отозвать можно снова"] = [was, mid, again, offs().length, w.st(a.id) ?? null];
  const b = await w.q.pune(nou("11:00")); w.n.down = true; await w.q.bate(); w.n.down = false; await w.q.retrage(b.id); await w.q.bate(); await w.n.ia(); await w.n.spune(offs().at(-1).id, { cod: "eroare" }); await w.q.bate(); await w.q.bate(); out["отзыва не взяли, а само поручение не уходило — не уйдёт и теперь"] = [offs().at(-1).ob.por === b.id, w.n.rows.has(b.id)];
  w.ahead += 15 * DAY; w.q.close(); w.q = await w.alt(); await w.q.bate(); out["и через две недели: отзыв с телефона раньше отозванного не уходит"] = [offs().filter((x) => x.ob.por === b.id).length, w.n.rows.has(b.id)];
};
S["долго молчали"] = async () => {
  const w = await lume(), ids = []; for (const m of ["09:00", "10:00", "11:00"]) ids.push((await w.q.pune(nou(m))).id); const [a, b, c] = ids; await w.q.bate(); w.ahead += 40 * DAY; w.q.close(); w.q = await w.alt(); const kept = w.q.lista().length;
  w.n.rows.get(a).st = "tarziu"; w.n.rows.get(b).mut = true; w.n.rows.delete(c); const n = w.n.trimise().length; await w.q.bate(); const s = (id) => { const x = w.q.lista().find(({ o }) => o.id === id); return [x?.s.k, x?.s.luat, x?.deschis]; };
  out["приложения не открывали 40 дней — поручение не пропало молча: не дошло или неизвестно"] = [kept, s(a), s(b), s(c), w.n.trimise().length - n];
  w.ahead += 15 * DAY; w.q.close(); w.q = await w.alt(); const still = w.q.deschise(); for (const id of ids) await w.q.inchide(id); w.q.close(); w.q = await w.alt(); out["вопрос ждёт человека, закрытый уходит"] = [still, w.q.lista().length];
};
S["очередь полна"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()); await w.q.bate(); await w.n.ia(); await w.n.spune(a.id, { cod: "ok" }); const b = await w.q.pune(nou("11:00")); w.n.code = (path, body) => (path === "porunci" && !body.retrage ? "slow_down" : ""); const r = await w.q.bate(), n = w.n.trimise().length; w.n.code = ""; await w.q.bate();
  out["очередь полна: об ответах спрашиваем, лишнего не шлём"] = [r.code, w.st(a.id), w.st(b.id), w.n.trimise().length - n]; w.ahead += 2 * MIN; await w.q.bate(); out["срок вышел — ушло само"] = w.st(b.id);
  await w.q.vazut({ id: 1, c: "9f3a11c0" }); w.ahead += 6 * MIN; w.n.code = (path, body) => (body.fel === "v" ? "slow_down" : ""); const v = await w.q.bate(), c = await w.q.pune(nou("12:00")); await w.q.bate(); out["просмотры не берут — поручениям это не мешает"] = [v.ok, w.st(c.id), w.n.trimise("v").length];
};
S["много отвеченных"] = async () => {
  const w = await lume(), first = await w.q.pune(nou()); await w.q.bate(); for (let i = 0; i < 205; i++) await w.q.pune(nou()); await w.q.bate(); for (const r of w.n.rows.values()) if (r.id !== first.id) r.st = "tarziu"; await w.q.bate(); w.ahead += 6 * MIN; await w.q.bate(); w.n.log.length = 0; w.ahead += 6 * MIN; await w.q.bate();
  const am = w.n.log.find(([p]) => p === "porunci/stare")[1].am; out["отвеченных больше предела — о самом старом без ответа всё равно спрашиваем"] = [am.length, am[0][0] === first.id];
};
S["ответы"] = async () => {
  const w = await lume(), { id } = await w.q.pune(nou()), seen = [w.st(id)]; await w.q.bate(); seen.push(w.st(id)); await w.n.ia(); await w.q.bate(); seen.push(w.st(id)); await w.n.spune(id, { cod: "ok", viz: { id: 530, c: "0c11d2e3" } }); await w.q.bate(); seen.push(w.st(id));
  out["путь поручения: на телефоне, у облака, у программы, в журнале"] = seen;
  const late = w.n.count; await w.n.spune(id, { cod: "ocupat", n: late - 5 }); await w.q.bate(); w.ahead += 6 * MIN; await w.q.bate(); out["ответ с меньшим `n` прежнего не перекрывает"] = [w.st(id), w.q.get(id).r.cod];
  const b = await w.q.pune(nou("12:00")); await w.q.bate(); const alien = await seal.newPair(); await w.n.spune(b.id, { cod: "ok" }, { de: alien }); await w.q.bate(); const one = w.st(b.id); await w.n.spune(b.id, { cod: "ok" }, { ca: id }); await w.q.bate();
  out["ответ чужим ключом или на другое поручение — не ответ"] = [one, w.st(b.id)]; await w.n.spune(b.id, { cod: "ocupat", ore: [] }); await w.q.bate(); out["настоящий ответ после него принят"] = [w.st(b.id), w.q.deschise()];
  await w.q.bate(); out["отказ показан — сервер об этом знает, один раз; о вошедшем не говорим"] = w.n.log.filter(([p]) => p === "porunci/seen").map(([, x]) => x.id === b.id);
  const c = await w.q.pune(nou("13:00")); await w.q.bate(); w.n.rows.get(c.id).st = "tarziu"; await w.q.bate(); const c1 = w.q.lista().find((x) => x.o.id === c.id).s; w.n.rows.get(c.id).luat = true; await w.q.bate(); w.ahead += 6 * MIN; await w.q.bate();
  out["срок вышел: программа не забирала и забирала — разное"] = [c1, w.q.lista().find((x) => x.o.id === c.id).s];
};
S["отказ сервера"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()), b = await w.q.pune(nou("11:00")); w.n.code = (path, body) => (body.id === a.id ? "too_big" : ""); await w.q.bate(); out["поручение не взяли никогда — сказано, следующее ушло"] = [w.st(a.id), w.st(b.id)];
  const c = await w.q.pune(nou("12:00")); w.n.code = "opt_off"; const r = await w.q.bate(); w.n.code = ""; const mid = w.st(c.id); await w.q.bate(); out["опция выключена — ждёт на телефоне, потом уходит само"] = [r.code, mid, w.st(c.id)];
  const d = await w.q.pune(nou("13:00")), sentD = () => w.n.trimise().filter((x) => x.id === d.id); w.n.code = "key_changed"; const k = await w.q.bate(); await w.q.bate(); out["ключ клиники сменился — поручение ждёт, другим ключом не закрыто"] = [k.code, w.st(d.id), w.n.rows.has(d.id), new Set(sentD().map((x) => x.ct)).size];
};
S["закрыть и повторить"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()); await w.q.bate(); await w.n.ia(); await w.n.spune(a.id, { cod: "ocupat", ore: [{ la: "2027-01-15T11:30", med: "ana" }] }); await w.q.bate(); const n0 = w.q.deschise();
  const [x, y] = await Promise.all([w.q.dinNou(a.id, { nou: { ...a.nou, la: "2027-01-15T11:30" } }), w.q.dinNou(a.id)]); await w.q.bate(); const body = (await w.n.ia()).at(-1);
  out["другой час — новое поручение называет прежнее, вопрос закрыт"] = [n0, x.id === y.id, body.in_loc === a.id, body.nou.la, w.q.deschise(), w.n.trimise().length];
  await w.n.spune(x.id, { cod: "trecut" }); await w.q.bate(); await w.q.inchide(x.id); await w.q.inchide(x.id); await w.q.bate(); const last = (await w.n.ia()).at(-1); out["«Renunță» под отказом — закрыто и в клинике, один раз"] = [last.op, last.ob.por === x.id, last.nou, w.q.deschise(), w.q.toate().filter((o) => o.op === "gata").length];
  const s = await w.q.pune({ op: "nota", ob: { viz: { id: 5, c: "77aa01fe" } }, era: { nota: "" }, nou: { nota: "x" }, vezi: {} }); await w.q.bate(); await w.n.spune(s.id, { cod: "schimbat", acum: { nota: "y" } }); await w.q.bate(); const before = w.n.trimise().length; await w.q.inchide(s.id); await w.q.bate(); out["о заметке в клинике не спрашивают — закрыто только на телефоне"] = [w.q.deschise(), w.n.trimise().length - before];
  const t = await w.q.pune(nou("13:00")); await w.q.bate(); w.n.rows.get(t.id).st = "tarziu"; await w.q.bate(); const t2 = await w.q.dinNou(t.id); await w.q.bate(); out["программа прежнего не видела — в новом оно не названо"] = [(await w.n.ia()).at(-1).in_loc ?? null, w.st(t2.id)];
};
S["просмотры"] = async () => {
  const w = await lume(); for (let i = 0; i < 53; i++) await w.q.vazut({ id: i, c: "9f3a11c0" }); await w.q.bate(); const early = w.n.trimise("v").length; w.ahead += 6 * MIN; w.n.lose = 1; await w.q.bate(); w.q.close(); w.q = await w.alt(); await w.q.bate();
  const v = w.n.trimise("v"), got = (await w.n.ia()).filter((x) => x.op === "vazut"), ids = got.flatMap((x) => x.ob.pac.map((p) => p.id)).sort((a, b) => a - b), ex = WIRE.porunci.find((x) => x.body.op === "vazut").body;
  out["просмотры: пачкой через пять минут, не больше пятидесяти, ни один не потерян и не удвоен"] = [early, got.map((x) => x.ob.pac.length), ids.length, new Set(ids).size, v[0].ct === v[1].ct, w.db.s.vazut.size];
  out["тело пачки — образец договора; своё состояние у неё не спрашивают"] = [Object.keys(got[0]).filter((k) => k !== "id").join() === Object.keys(ex).join(), Object.keys(got[0].ob.pac[0]).join() === Object.keys(ex.ob.pac[0]).join(), w.q.lista().length];
};
S["диск"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()); await w.q.vazut({ id: 204, c: "9f3a11c0" }); const n1 = await P.netrimise(w.db), t = w.db.text(); await w.q.bate(); await w.q.retrage(a.id); const n2 = await P.netrimise(w.db);
  out["на диске ни имени, ни телефона, ни часа; неотправленное сосчитано и без ключа"] = [["Machet", "60000099", "2027-01", "programeaza", "9f3a11c0"].filter((x) => t.includes(x)), n1, n2];
  S.full = true; const w2 = await lume().catch(() => null), e = await w.q.pune(nou("12:00")).then(() => "принято", (x) => x.message); S.full = false; out["места на диске нет — поручение не принято"] = [e, w.q.lista().length, !!w2];
};
S["два окна"] = async () => {
  const w = await lume(), b = await w.alt(); const x = await w.q.pune(nou()), y = await b.pune(nou("11:00")); await Promise.all([w.q.bate(), b.bate()]); await w.q.bate(); const got = await w.n.ia();
  out["два окна одного телефона: каждое поручение ушло раз, номера разные, оба видят оба"] = [w.n.trimise().length, got.map((g) => g.nr).sort(), w.q.lista().length, b.lista().length, !!w.q.get(y.id) && !!x];
};
S["старое"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()); await w.q.bate(); await w.n.ia(); await w.n.spune(a.id, { cod: "ok" }); await w.q.bate(); w.ahead += 15 * DAY; w.q = await w.alt(); const left = w.q.lista().length, b = await w.q.pune(nou("11:00")); await w.q.bate(); const g = (await w.n.ia()).at(-1);
  out["через две недели поручение ушло с телефона, а номер и ссылка на него — нет"] = [left, g.nr, g.prec === a.id, w.db.text().includes("Machet")];
};
S["закрыли посреди"] = async () => {
  const w = await lume(); await w.q.pune(nou()); const p = w.q.bate(); w.q.close(); out["экран закрыт замком посреди отправки — без ошибки"] = [await p.then((r) => r.ok, (e) => e.message)]; w.q = await w.alt(); await w.q.bate(); out["поручение после этого дошло"] = [w.n.rows.size, w.q.lista().length];
};
S["в дне"] = async () => {
  const w = await lume(), a = await w.q.pune(nou()), day = { zi: "2027-01-15", med: "ana" }, v = { id: 5, c: "77aa01fe", m: 600 }; const m = await w.q.pune({ op: "muta", ob: { viz: { id: 5, c: "77aa01fe" } }, era: { la: "2027-01-15T10:00", med: "ana" }, nou: { la: "2027-01-15T16:00", med: "ana" }, vezi: { n: "Vera", d: 45 } });
  const x = w.q.inZi({ ...day, viz: [v], n: 1 }); out["в дне: своё стоит на новом месте, визит помечен"] = [x.noi.map((y) => [y.m, y.d]), x.semne(v).map((y) => y.o.op), x.semne({ id: 6, c: "0" }).length, w.q.inZi({ zi: "2027-01-16", med: "ana" }).noi.length, w.q.inZi({ ...day, med: "ion" }).noi.length];
  await w.q.bate(); await w.n.ia(); await w.n.spune(a.id, { cod: "ok", viz: { id: 530, c: "0c11d2e3" }, n: 50 }); await w.n.spune(m.id, { cod: "ocupat" }); await w.q.bate();
  out["вошло, а карточка старая — ещё видно; карточка новее ответа — рисует она; отказ с дня ушёл"] = [w.q.inZi({ ...day, viz: [v], n: 40 }).noi.map((y) => y.m), w.q.inZi({ ...day, viz: [v], n: 51 }).noi.length, w.q.inZi({ ...day, viz: [v, { id: 530, c: "0c11d2e3", m: 630 }], n: 40 }).noi.length, w.q.inZi({ ...day, viz: [v], n: 40 }).semne(v).length];
};
S["состояния"] = async () => {
  const all = []; for (const { body } of WIRE.raspunsuri) all.push([body.cod, P.stare({ id: "a", op: "programeaza", acc: true, r: body }, []).k]); out["каждый ответ образцов имеет состояние"] = [...new Set(all.map((x) => x.join(" ")))].sort();
  out["заметка: отпечаток прежней — первые 16 знаков SHA-256, не было — пусто"] = [await P.semn("password"), await P.semn("")]; out["пределы — как в договоре"] = [P.NOTA_MAX === WIRE.limite.nota, P.NUME_MAX === WIRE.limite.nume];
};
delete S.full;
for (const [name, f] of Object.entries(S)) { if (typeof f !== "function") continue; try { await f(); } catch (e) { out["СЦЕНА " + name] = [String(e.stack).slice(0, 900)]; } }
process.stdout.write(JSON.stringify(out)); process.exit(0);
"""

_QUEUE_WANT = {
    "тело каждого поручения — образец договора, номера подряд, каждое помнит прежнее": [[], 17, 1, 1],
    "`ora` — часы телефона, `varsta` — секунды": [True, True],
    "в открытых полях — только номер, вид, возраст и шифровка": ["tel,id,fel,varsta,s,enc,ct", "tel,id,fel,varsta,s,enc,ct,retrage"],
    "двойное нажатие — одно поручение": [True, 1, 1],
    "ответ потерялся, приложение открыли заново — повтор теми же байтами": ["in_telefon", True, "trimis", 1],
    "шифровка легла на диск раньше сети": [2, 1, 1],
    "сервер потерял поручение — послано ещё раз теми же байтами": [2, True, True, "trimis"],
    "не печатали — убрано с телефона вместе с тем, что на нём держится; в сеть ничего": [0, 0, True],
    "отзыв ушёл один, вне очереди и назвал своё поручение": [["alt", "renunta", "alt"], True, True],
    "сервер сказал «снято» — ещё ждём; программа сказала — ушло из списка": ["se_retrage", "se_retrage", None],
    "программа отзыв не взяла — отозвать можно снова": ["se_retrage", "luat", "se_retrage", 2, None],
    "отзыва не взяли, а само поручение не уходило — не уйдёт и теперь": [True, False],
    "и через две недели: отзыв с телефона раньше отозванного не уходит": [1, False],
    "приложения не открывали 40 дней — поручение не пропало молча: не дошло или неизвестно": [3, ["tarziu", False, True], ["tarziu", True, True], ["tarziu", True, True], 0],
    "вопрос ждёт человека, закрытый уходит": [3, 0],
    "очередь полна: об ответах спрашиваем, лишнего не шлём": ["slow_down", "intrat", "in_telefon", 0],
    "срок вышел — ушло само": "trimis",
    "просмотры не берут — поручениям это не мешает": [True, "trimis", 1],
    "отвеченных больше предела — о самом старом без ответа всё равно спрашиваем": [200, True],
    "опоздали с отзывом — сказано, какой визит отменять": [{"k": "nu_a_intrat", "cod": "deja", "viz": {"id": 530, "c": "0c11d2e3"}}, True],
    "«Am înțeles» на это закрывает вопрос только на телефоне": [0, 0],
    "путь поручения: на телефоне, у облака, у программы, в журнале": ["in_telefon", "trimis", "luat", "intrat"],
    "ответ с меньшим `n` прежнего не перекрывает": ["intrat", "ok"],
    "ответ чужим ключом или на другое поручение — не ответ": ["trimis", "trimis"],
    "отказ показан — сервер об этом знает, один раз; о вошедшем не говорим": [True],
    "настоящий ответ после него принят": ["nu_a_intrat:ocupat", 1],
    "срок вышел: программа не забирала и забирала — разное": [{"k": "tarziu", "luat": False}, {"k": "tarziu", "luat": True}],
    "поручение не взяли никогда — сказано, следующее ушло": ["nu_a_intrat:too_big", "trimis"],
    "опция выключена — ждёт на телефоне, потом уходит само": ["opt_off", "in_telefon", "trimis"],
    "ключ клиники сменился — поручение ждёт, другим ключом не закрыто": ["key_changed", "in_telefon", False, 1],
    "другой час — новое поручение называет прежнее, вопрос закрыт": [1, True, True, "2027-01-15T11:30", 0, 2],
    "«Renunță» под отказом — закрыто и в клинике, один раз": ["gata", True, {"gata": "ramane"}, 0, 1],
    "о заметке в клинике не спрашивают — закрыто только на телефоне": [0, 0],
    "программа прежнего не видела — в новом оно не названо": [None, "trimis"],
    "просмотры: пачкой через пять минут, не больше пятидесяти, ни один не потерян и не удвоен": [0, [50, 3], 53, 53, True, 0],
    "тело пачки — образец договора; своё состояние у неё не спрашивают": [True, True, 0],
    "на диске ни имени, ни телефона, ни часа; неотправленное сосчитано и без ключа": [[], 1, 0],
    "места на диске нет — поручение не принято": ["quota", 1, True],
    "два окна одного телефона: каждое поручение ушло раз, номера разные, оба видят оба": [2, [1, 2], 2, 2, True],
    "через две недели поручение ушло с телефона, а номер и ссылка на него — нет": [0, 2, True, False],
    "экран закрыт замком посреди отправки — без ошибки": [True],
    "поручение после этого дошло": [1, 1],
    "в дне: своё стоит на новом месте, визит помечен": [[[960, 45], [630, 30]], ["muta"], 0, 0, 0],
    "вошло, а карточка старая — ещё видно; карточка новее ответа — рисует она; отказ с дня ушёл": [[630], 0, 0, 0],
    "каждый ответ образцов имеет состояние": ["a_venit nu_a_intrat", "anulat nu_a_intrat", "cerere_alta nu_a_intrat", "deja nu_a_intrat", "inchis inchis", "mai_nou nu_a_intrat", "ocupat nu_a_intrat", "ok intrat", "schimbat nu_a_intrat"],
    "заметка: отпечаток прежней — первые 16 знаков SHA-256, не было — пусто": ["5e884898da280471", ""],
    "пределы — как в договоре": [True, True],
}


def suite_queue(res: Result) -> None:
    """Очередь: одно нажатие — одно поручение, те же байты, свой порядок, ответ и отзыв только со слов программы."""
    _play(res, _QUEUE_RUN, _QUEUE_WANT, "очередь")



# ---------- экраны ----------

_SCREEN_RUN = _HEAD + r"""
import { norod } from "./norod.mjs";
const WIRE = JSON.parse(readFileSync("porunci.json", "utf8")), P60 = 60000, S = {};
/** Экран затих: расшифровка и короткие таймеры кончились. Счёт кругов вместо этого врёт на медленной машине. */
let busy = 0, began = 0; for (const k of ["digest", "encrypt", "decrypt", "importKey", "exportKey", "generateKey", "deriveBits", "deriveKey", "wrapKey", "unwrapKey", "sign", "verify"]) { const f = crypto.subtle[k].bind(crypto.subtle);
  Object.defineProperty(crypto.subtle, k, { value: async (...a) => { if (N.tine && k === (N.ce || "encrypt")) await N.tine; busy += 1; began += 1; try { return await f(...a); } finally { busy -= 1; } } }); }
const calm = async () => { for (let i = 0, still = 0; still < 2; i++) { if (i > 1000) throw new Error("экран не затих"); const was = began; await idle(10); await new Promise((r) => real.set(r, 6)); still = busy || began !== was ? 0 : still + 1; } };
const zile = (n) => { const d = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Chisinau" }).format(real.now()); return new Date(Date.parse(d) + n * 864e5).toISOString().slice(0, 10); };
const AZI = zile(0), MAI = zile(1), WEEK = Array(7).fill([[540, 780], [840, 1080]]), fill1 = (w, v) => W[w].replace(/\{(\w+)\}/g, (_, k) => v[k]);
const VIZ = (id, m, more = {}) => ({ id, c: "77aa01f" + id, m, d: 30, s: "consult", sn: "Consultație", st: "confirmed", cab: "c1", p: { id: 1, c: "9f3a11c0", n: "Ștefan Probă", t: "+37360000001" }, ...more });
/** Клиника с настоящими поручениями: два врача, приём каждый день, завтра в 10:00 визит у Анны. */
async function clin({ rights = ["fise", "cont", "zi:ana", "zi:ion"], zi = {}, rau = "" } = {}) {
  // прошлая сцена досылает своё: без сети она закончит раньше, чем сотрут её диск
  if (N) { timers.forEach((t) => real.clearI(t)); N.down = true; await calm(); }
  world(); const c = await place("c1", "Clinica Unu", "AAAA1111", (c) => {
    c.told = { v: { porunci: 1 } }; c.grant(rights);
    c.put("fise", "clinica", "", { nume: "Clinica Unu", tel: "+37322000000", prefix: "373", fus: "Europe/Chisinau", cab: [{ id: "c1", nume: "Cabinet 1" }],
      med: [["ana", "Dr. Ana Exemplu" + rau, "A. Exemplu" + rau], ["ion", "Dr. Ion Model", "I. Model"]].map(([id, nume, scurt]) => ({ id, nume, scurt, activ: true, cab: ["c1"] })),
      serv: [{ id: "consult", nume: "Consultație", dur: 30 }, { id: "canal", nume: "Tratament canal", dur: 90, med: ["ion"] }], orar: { ana: { s: WEEK }, ion: { s: WEEK } } });
    c.put("fise", "idx", "7|0", { rand: [[1, "9f3a11c0", "Ștefan Probă", "+37360000001", 1990, "100", 0], [2, "9f3a11c1", "Vera Exemplu", "+37360000002", 1985, "101", 0]] });
    c.put("fise", "fisa", "1", { id: 1, c: "9f3a11c0", n: "Ștefan Probă", t: "+37360000001", viz: [] }); c.r.fise.delete("fisa|1");
    c.zi = (m, day, viz) => { if (c.keys["zi:" + m]) c.put("zi:" + m, "zi", day, { zi: day, med: m, viz }); };
    for (const m of ["ana", "ion"]) for (const day of [AZI, MAI]) c.zi(m, day, zi[m]?.[day] || []);
    c.pulses();
  });
  const base = c.ask; c.ask = async (path, body) => { if (!path.startsWith("porunci")) return base(path, body); if (!c.n) c.n = await norod({ clinic: c.id, pair: c.pair, phone: { id: c.phone, pk: N.phones[c.phone].pk } }); return c.n.ask(path, body); };
  await first(); browser(); await calm(); return c;
}
/** «Назад» и снятые узлы — как в браузере: выбор пациента ловит «Назад» раньше приложения. */
function browser() {
  globalThis.addEventListener = (t, f, early) => { (on[t] ||= [])[early ? "unshift" : "push"](f); }; globalThis.removeEventListener = (t, f) => { on[t] = (on[t] || []).filter((x) => x !== f); };
  // место назначения известно сразу, а приходит туда браузер позже: запись, добавленная между ними, пропадает
  history.go = (n) => { const to = N.depth + n; if (to < 0) return; setImmediate(() => { N.depth = to; let stop = false; for (const f of [...(on.popstate || [])]) if (!stop) f({ stopImmediatePropagation() { stop = true; } }); }); };
  Object.defineProperty(El.prototype, "isConnected", { get() { for (let e = this; e; e = e.parentElement) { if (e === document.body) return true; if (!e.parentElement?.kids.includes(e)) return false; } return false; }, configurable: true });
  Object.defineProperty(El.prototype, "checked", { get() { return this.on1 ?? "checked" in this.a; }, set(v) { this.on1 = v; }, configurable: true });
}
const beat = async () => { N.every[20000](); await calm(); }, sentN = (c) => c.n?.trimise().length || 0, clean = (e) => e.textContent.replace(/\u2060/g, "").replace(/\s+/g, " ").trim();
const arrived = (c, n) => until(() => sentN(c) >= n, `у сервера ${n} поручений`), one = async (c, n) => { await arrived(c, n); return (await c.n.ia()).filter((x) => x.op !== "vazut").at(-1); };
const answer = async (c, id, rasp) => { await c.n.ia(); await c.n.spune(id, rasp); let k = c.n.log.length; ahead += 5 * P60 + 1000; const amp = c.n.amp(c.n.rows.get(id));
  // ответ принят, когда телефон в следующий раз спрашивает уже с его отпечатком
  await until(() => { const asks = c.n.log.slice(k).filter(([p]) => p === "porunci/stare"); if (asks.some(([, b]) => b.am.some(([x, a]) => x === id && a === amp))) return true; if (asks.length) { k = c.n.log.length; ahead += 5 * P60 + 1000; } N.every[20000](); return false; }, "ответ принят"); await calm(); };
const buttons = () => [...app().walk()].filter((e) => e.tag === "button" && !("disabled" in e.a)).map((e) => e.a["aria-label"] || clean(e)), has = (w) => buttons().some((x) => x.startsWith(w));
const input = (label) => [...app().walk()].filter((e) => e.tag === "label").find((l) => clean(l).startsWith(label)).querySelector("input"), typeIn = (label, v) => { const i = input(label); i.value = v; i.fire("input"); };
const day = async (zi) => { const b = await until(() => [...app().walk()].find((e) => e.a["data-zi"] === zi), "день " + zi); await b.fire("click"); await until(() => document.querySelector(".os") || document.querySelector(".gol"), "часы дня"); };
const sentList = async () => { await (await until(() => [...app().walk()].find((e) => e.tag === "button" && clean(e).endsWith(W["Z1/4"])), "«Mai mult»")).fire("click"); await press(W["M1/2"]); };
const openViz = async (zi, id, sign = W.V4) => { await press(W.Z1); await calm(); const d = [...app().walk()].find((e) => e.tag === "button" && [e.a["data-zi"], e.a["data-k"], e.a["data-d"]].some((x) => x && x.endsWith(zi))); await d.fire("click"); await (await until(() => [...app().walk()].find((e) => (e.a["data-v"] || "").endsWith("." + id)), "визит " + id)).fire("click"); await says(sign); };
/** Форма тела: имена полей и вид значения; по ней тело с экрана сверяется с образцом договора. */
const shape = (x) => (Array.isArray(x) ? [shape(x[0])] : x && typeof x === "object" ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, shape(v)])) : typeof x === "string" ? Object.entries(WIRE.patterns).find(([k, re]) => k !== "nota" && new RegExp(re).test(x))?.[0] || "text" : typeof x);
const like = (body, name) => { const { id, ...b } = body, ex = structuredClone(WIRE.porunci.find((x) => x.name === name).body), cut = ({ nr, prec, ora, in_loc, ...r }) => JSON.stringify(shape(r)); if (b.nou.sms === undefined) delete ex.nou.sms; return cut(b) === cut(ex) || [cut(b), cut(ex)]; };

S["запись"] = async () => {
  const c = await clin(); await press(W["Z1/3"]); await says(W.F6); await press(W.F1); await until(() => document.getElementById("cauta")); const i = document.getElementById("cauta"); i.value = "stefan"; i.fire("input"); await calm(); await press("Ștefan"); await says("Ștefan Probă");
  const empty = text().includes(W["N2/2"]); await press("Dr. Ana"); await press("Consultație"); await day(MAI); const hours = [...document.querySelector(".os").walk()].filter((e) => e.tag === "button").map(clean);
  await press("10:30"); const area = await until(() => document.querySelector("textarea")); area.value = "  durere 36 "; const go = await until(() => find(W.N7.split(" · ")[0] + " · ")); go.fire("click"); go.fire("click"); const b = await one(c, 1); await says(W.N8);
  out["запись пациента: тело — образец, два нажатия — одно поручение"] = [like(b, "programeaza: pacient din cartotecă"), b.ob, b.nou, sentN(c), c.n.rows.size];
  out["услуги спрашивают после врача; часы — с начала приёма, по четверти часа, не больше дюжины"] = [empty, hours[0], hours[1], hours.length];
  const before = text(); out["до ответа программы нигде не сказано, что записано"] = [/programat|în jurnal: /i.test(before.replace(W.N1, "").replace(W["S32/2"], "")), before.includes(W["S2/2"])];
  await press(W.S32); await until(() => text().includes("Ștefan")); const row = [...app().walk()].find((e) => (e.a["data-v"] || "").endsWith("." + b.id)); out["в дне своё стоит на месте и ждёт"] = [clean(row).includes("10:30"), clean(row).includes(W["S2/2"]), text().includes(W.D9 + " · 1")];
  await row.fire("click"); await calm(); await answer(c, b.id, { cod: "ok", viz: { id: 530, c: "0c11d2e3" }, cabinet: true }); await says("A intrat în jurnal: "); out["программа записала — час, врач и занятый кабинет"] = [text().includes("10:30, Dr. Ana Exemplu"), text().includes(W.N13)];
};
S["новый пациент"] = async () => {
  const c = await clin(); await press(W["Z1/3"]); await press(W.F6); typeIn(W["N2/8"], "  Proba   Unu "); await press("Dr. Ion"); const list = buttons().filter((x) => ["Consultație", "Tratament canal"].includes(x)); await press("Tratament canal"); await day(MAI); await press("09:00"); const go = () => press(W.N7.split(" · ")[0] + " · ");
  await go(); const e1 = clean(document.querySelector(".err")); typeIn(W["N2/8"], ""); await go(); const e2 = clean(document.querySelector(".err")); typeIn(W["N2/8"], "  Proba   Unu "); typeIn(W["N2/4"], "0600 00 077"); typeIn(W["N2/6"], "1990-05-02"); await go(); const b = await one(c, 1);
  out["новый пациент: без имени и с коротким номером не уходит; номер полный, услуга врача, её минуты"] = [e1 === W["N14/2"], e2 === W.N14, list, b.ob, b.nou];
  await answer(c, b.id, { cod: "ok", viz: { id: 531, c: "0c11d2e4" }, alt_nume: true }); await says(W.N12.split("„")[0].trim()); out["номер уже был у другого — сказано"] = [text().includes("0600 00 077")];
  await press(W["S32/2"]); await press(W.F6); typeIn(W["N2/8"], "Proba Doi"); const ck = [...app().walk()].filter((e) => e.a.type === "checkbox")[0]; ck.checked = true; ck.fire("change"); await press("Dr. Ana"); await press("Consultație"); await day(MAI); await press("11:00"); await go(); const b2 = await one(c, 2); out["без телефона: номера в теле нет"] = [b2.ob];
};
S["врач"] = async () => {
  const c = await clin({ rights: ["fise", "zi:ana"] }); await press(W["Z1/3"]); await press(W.F6); await says("Consultație"); out["врач пишет только к себе: врачей не выбирают, про SMS не спрашивают, чужих услуг нет"] = [has("Dr. Ion"), text().includes(W["N2/7"]), has("Tratament canal")]; void c;
};
S["перенос"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600), VIZ(6, 660, { p: { id: 2, c: "9f3a11c1", n: "Vera Exemplu" } })] } } }); await openViz(MAI, 5); await press(W["V3/3"]); await says(W.V7); await until(() => document.querySelector(".os")); const hours = [...document.querySelector(".os").walk()].filter((e) => e.tag === "button").map(clean);
  await press("10:00"); const same = has(W.V8.split(" · ")[0] + " · "); await press("10:30"); const go = await until(() => find("Mută · ")); go.fire("click"); go.fire("click"); const b = await one(c, 1);
  out["перенос: своё место свободно, чужое нет; тот же час не предлагают; тело — образец"] = [hours.slice(3, 9), same, like(b, "muta: cere iar, închide ID12"), b.era, b.nou, sentN(c)];
  await press(W.S32); await calm(); await openViz(MAI, 5); out["перенос ждёт: визит говорит об этом, второй раз не переносят и не отменяют"] = [text().includes("Mută · "), has(W["V3/3"]), has(W["V3/4"]), has(W["Z14/3"])];
  await answer(c, b.id, { cod: "schimbat", acum: { la: MAI + "T12:00", med: "ana" } }); await sentList(); await says(W.S4); out["перенесли и в клинике — показаны оба часа"] = [text().includes("12:00"), has("Rămâne 12:00"), has("Cere iar 10:30")];
  await press("Cere iar"); const b2 = await one(c, 2); out["«Cere iar» несёт новое «было» и называет прежнее"] = [b2.era, b2.nou, b2.in_loc === b.id];
};
S["отмена, статус, заметка"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600, { nota: "password" }), VIZ(6, 660)], [AZI]: [VIZ(7, 600), VIZ(8, 5, { st: "waiting" })] } } }); await openViz(MAI, 5);
  await press(W["V3/4"]); await says(W.V9); out["отмену переспрашивают: кто отменил"] = [sentN(c), has(W.V10), has(W["V10/2"])]; await press(W.V10); const b = await one(c, 1); out["отмена: тело — образец"] = [like(b, "anuleaza: clinica"), b.nou, b.era]; await press(W["Z14/3"]); const off = await one(c, 2); out["«Renunță» просит программу, а не убирает само"] = [off.op, off.ob.por === b.id, text().includes(W.S24)];
  await openViz(MAI, 6); await press(W.V4); const area = await until(() => document.querySelector("textarea")); area.value = "aduce radiografia"; await press(W["V4/2"]); const n1 = await one(c, 3); out["заметка: первая — «прежней не было»"] = [like(n1, "nota: prima"), n1.era, n1.nou];
  await openViz(MAI, 5); await press("password"); const area2 = await until(() => document.querySelector("textarea")); const shown = area2.value; area2.value = ""; await press(W["V4/2"]); const n2 = await one(c, 4); out["заметку стёрли: пустая строка и отпечаток прежней"] = [shown, n2.era, n2.nou];
  await openViz(AZI, 7); await press(W["V2/2"]); const s1 = await one(c, 5); out["статус: тело — образец; отмеченное назад не ставят"] = [like(s1, "stare: arrived"), s1.nou, has(W.V2), has(W["V2/3"])]; await openViz(AZI, 8); out["пришёл — перенести и отменить нельзя, сказано почему"] = [has(W["V3/3"]), has(W["V3/4"]), text().includes(W.V11)];
  await openViz(MAI, 6); out["статус — только в день визита"] = [has(W["V2/2"])];
  await openViz(AZI, 8); await press(W["V2/3"]); await one(c, 6); const st3 = [...app().walk()].filter((e) => e.a?.class === "st3").length; out["последний статус отправлен — кнопки нет, есть строка ожидания"] = [st3, has(W["Z14/3"])];
};
S["отказ и список"] = async () => {
  const c = await clin(); const book = async (hour) => { await press(W["Z1/3"]); if (!text().includes(W["N2/5"])) await press(W.F6); typeIn(W["N2/8"], "Proba Trei"); typeIn(W["N2/4"], "060000078"); await press("Dr. Ana"); await press("Consultație"); await day(MAI); await press(hour); await press("Programează · "); };
  await book("10:00"); const a = await one(c, 1); await book("10:30"); await one(c, 2); await answer(c, a.id, { cod: "ocupat", ore: [{ la: MAI + "T11:00", med: "ana" }, { la: MAI + "T09:30", med: "ion" }] });
  await press(W.Z1); await calm(); const strip = text().includes(W["por/nu_a_intrat"] + " · 1"), dot = clean(document.querySelector(".nr")); await sentList(); await says(W.S3); const t = text();
  out["отказ виден в дне, на «Mai mult» и в списке; ждущее ждёт"] = [strip, dot, t.includes("10:00 la Dr. Ana Exemplu"), t.includes(W["por/luat"]), t.includes(W.S34)]; out["соседние часы — кнопками, чужой врач назван"] = [has("11:00"), t.includes("09:30 I. Model")];
  await press("11:00"); const b = await one(c, 3); out["час нажали — новое поручение вместо прежнего"] = [b.nou.la, b.in_loc === a.id, b.ob, text().includes(W.S3)]; await answer(c, b.id, { cod: "ok", viz: { id: 540, c: "0c11d2e5" } }); await sentList(); await says(W.S33.split("{")[0].trim()); out["вошедшие свёрнуты со счётом"] = [text().includes("Au intrat în jurnal · 1"), !!document.querySelector(".nr")];
};
S["отказ при открытом ожидании"] = async () => {
  const c = await clin(), POI = zile(2); c.zi("ana", POI, []); c.pulses(); await beat(); await (await until(() => [...app().walk()].find((e) => e.tag === "button" && [e.a["data-zi"], e.a["data-k"], e.a["data-d"]].some((x) => x && x.endsWith(MAI))), "завтра")).fire("click");
  await (await until(() => [...app().walk()].find((e) => (e.a["aria-label"] || "").startsWith(W.N1 + ", ")), "окно дня")).fire("click"); await press(W.F6); typeIn(W["N2/8"], "Proba Cinci"); typeIn(W["N2/4"], "060000079"); if (has("Dr. Ana")) await press("Dr. Ana"); if (!document.querySelector(".os")) await press("Consultație"); await day(POI); await press("10:00"); await press("Programează · ");
  const a = await one(c, 1); await answer(c, a.id, { cod: "ocupat", ore: [{ la: POI + "T11:00", med: "ana" }] }); await says(W.S3); await press("11:00"); await one(c, 2); await calm(); out["отказ при открытом ожидании: выбрали час — экран ждёт уже новое"] = [text().includes(W["por/nu_a_intrat"]), text().includes("11:00"), sentN(c)];
  await press(W.S32); await until(() => text().includes("Proba Cinci"), "день записи"); out["«Vezi toată ziua» — день записи, а не тот, откуда ушли"] = text().includes("Proba Cinci");
};
S["каждый отказ"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600)] } } }); await openViz(MAI, 5); await press(W["V3/3"]); await until(() => document.querySelector(".os")); await press("11:00"); await press("Mută · "); const { id } = await one(c, 1), seen = {}; await sentList();
  for (const cod of [...WIRE.coduri.filter((x) => !["ok", "inchis", "deja"].includes(x)), "cod_nou"]) { await answer(c, id, { cod, acum: { la: MAI + "T12:00", med: "ana", st: "waiting" } }); const box = await until(() => document.querySelector(".ref")); seen[cod] = [clean(box.kids[1]), [...box.walk()].filter((e) => ["button", "a"].includes(e.tag)).length > 0, /\{\w+\}/.test(clean(box))]; }
  out["каждый код договора и незнакомый — словом и с выходом"] = [Object.entries(seen).filter(([, x]) => !x[0] || !x[1] || x[2]), new Set(Object.values(seen).map((x) => x[0])).size, seen.cod_nou[0] === W.Z13];
};
S["без сети"] = async () => {
  const c = await clin(); nav.onLine = false; N.down = true; await press(W["Z1/3"]); await press(W.F6); typeIn(W["N2/8"], "Proba Patru"); typeIn(W["N2/4"], "060000079"); await press("Dr. Ana"); await press("Consultație"); await day(MAI); await press("10:00"); await press("Programează · "); await says(W.N10); const off = has(W["Z14/3"]);
  await press(W["Z1/4"]); await press(W.M2); await says(W.M4.split("}")[1].trim().slice(0, 12)); out["без сети: ждёт на телефоне, отозвать можно, стереть — предупредят о потере"] = [off, text().includes(W.M4.replace("{n}", "1").slice(0, 12))]; await press(W["Z14/3"]); await press(W["M1/2"]); out["состояние сказано"] = [text().includes(W.S2)];
  nav.onLine = true; N.down = false; await beat(); await arrived(c, 1); await says(W["S2/2"]); out["сеть вернулась — ушло само"] = [sentN(c)]; out["на диске поручение только шифровкой"] = [idb.text().includes("Patru"), idb.text().includes("60000079")];
};
S["отмена без сети"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600)] } } }); await openViz(MAI, 5); nav.onLine = false; N.down = true; await press(W["V3/4"]); await says(W.V9); await press(W.V10); await calm(); await openViz(MAI, 5); const t = text();
  out["отмена без сети: визит стоит и ждёт, отменённым не назван"] = [t.includes("Vizita"), t.includes(W["st/cancelled"]), has(W["V3/4"]), has(W["Z14/3"]), sentN(c)]; nav.onLine = true; N.down = false; await beat(); const b = await one(c, 1); out["сеть вернулась — отмена ушла сама"] = b.op;
};
S["имя с разметкой"] = async () => {
  const RAU = "<img src=x onerror=alert(1)>", p = { id: 1, c: "9f3a11c0", n: "Vera " + RAU, t: "+37360000001" }, seen = [], look = () => { const t = text(); seen.push([t.includes("Vera " + RAU), t.includes("Exemplu" + RAU), document.querySelectorAll("img").length]); };
  const c = await clin({ rau: RAU, zi: { ana: { [MAI]: [VIZ(5, 600, { p, sn: "Proba " + RAU, nota: "Nota " + RAU })] } } }); await openViz(MAI, 5, W["V3/2"]); look(); const nota = text().includes("Nota " + RAU); await press(W["Z14/4"]);
  for (const v of ["D2", "D2/2", "D2/3"]) { await press(W[v]); await until(() => document.querySelector(".ziua")?.a["aria-busy"] === "false", "день прочитан"); look(); }
  await openViz(MAI, 5, W["V3/2"]); await press(W["V3/3"]); await until(() => document.querySelector(".os")); await press("11:00"); await press("Mută · "); const { id } = await one(c, 1); await sentList(); look();
  await answer(c, id, { cod: "ocupat", ore: [{ la: MAI + "T12:00", med: "ana" }] }); await until(() => document.querySelector(".ref h2")); look(); out["имя с разметкой — текст: визит, день тремя видами, список ждущих и отказов"] = [seen, nota];
};
S["старая программа"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600)] } } }); c.told = { v: { zi: 1 } }; await beat(); await openViz(MAI, 5, W["V3/2"]); const acts = [has(W["V3/3"]), has(W["V3/4"]), has(W.V4)]; await press(W["Z1/3"]); out["программа поручений не понимает — кнопок нет, сказано обновить"] = [...acts, text().includes(W.Z11), has(W.F6)];
};
S["программа поумнела"] = async () => {
  const c = await clin(); c.told = { v: { zi: 1 } }; await beat(); const row = phones()[0].porunci; c.net = false; const run = open(); await typed("402917"); await run; browser(); await calm(); await press(W["Z1/3"]); await says(W.Z11.slice(0, 20));
  out["программа поручений не понимает: открыли заново без ответа копии — кнопок нет"] = [row, has(W.F6)]; c.net = true; c.told = { v: { porunci: 1 } }; await beat();
  out["программа обновилась — кнопки на том же экране с первым ответом"] = [has(W.F6), text().includes(W.Z11), phones()[0].porunci];
};
S["не дошло"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600)] } } }); await openViz(MAI, 5); await press(W["V3/3"]); await until(() => document.querySelector(".os")); await press("11:00"); await press("Mută · "); await arrived(c, 1); await press(W.Z1); await calm(); const was = text().includes(W.S18), r = [...c.n.rows.values()][0];
  Object.assign(r, { st: "tarziu", luat: false }); await beat(); await says(W.S18); const day1 = [was, !!document.querySelector(".ref"), buttons().filter((x) => x === W["M1/2"]).length]; await press(W["M1/2"]); await until(() => document.querySelector(".ref"));
  out["не дошло за 14 дней — строкой на экране дня, оттуда в список, где сказано почему"] = [...day1, text().includes(W["S18/t"])]; await press(W["Z14/3"]); await press(W.Z1); await calm(); out["вопрос закрыт — строки больше нет"] = [text().includes(W.S18)];
};
S["не дошло: раз на экран"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600)] } } }); await openViz(MAI, 5); await press(W["V3/3"]); await until(() => document.querySelector(".os")); await press("11:00"); await press("Mută · "); await arrived(c, 1);
  const r = [...c.n.rows.values()][0], n = () => text().split(W.S18).length - 1; Object.assign(r, { st: "tarziu", luat: false }); await beat(); await says(W.S18); const wait = n(); await press(W.Z1); await says(W.S18); const zi = [n(), text().includes(W["por/nu_a_intrat"])];
  await press(W["M1/2"]); await until(() => document.querySelector(".ref")); out["не дошло — по разу на экран: ожидание, день без «Nu a intrat», список"] = [wait, ...zi, n()];
};
/** Права сменились: программа прислала другие ключи. */
const rights = async (c, list) => { const n = N.log.length, had = (d) => N.log.slice(n).some(([x]) => x.startsWith(d)); c.grant(list); c.pulses(); await until(() => { N.every[20000](); return had("chei") && had("copy/get"); }, "права приехали"); await calm(); };
const says1 = async (c, n) => { c.told = { v: n ? { porunci: n } : { zi: 1 } }; await until(() => { N.every[20000](); return phones()[0].porunci === n; }, "слово программы"); await calm(); };
const picker = async (q) => { await press(W.F1); const i = await until(() => document.getElementById("cauta")); i.value = q; i.fire("input"); await calm(); }, where = () => clean(document.querySelector("h1"));
S["права сменились под рукой"] = async () => {
  let c = await clin({ rights: ["fise", "cont", "zi:ana"] }); await press(W["Z1/3"]); await says(W.F6); await picker("stefan"); await rights(c, ["fise", "cont", "zi:ana", "zi:ion"]); const open = !!document.getElementById("cauta"); await press("Ștefan"); await calm();
  out["права пришли при открытом выборе — пациент выбран, экран тот же"] = [open, where(), text().includes("Ștefan Probă"), has("Dr. Ion"), N.depth];
  history.back(); await calm(); out["после выбора «Назад» закрывает форму с первого раза"] = [where() !== W.N1, N.depth];
  c = await clin({ rights: ["fise", "cont", "zi:ana"] }); await press(W["Z1/3"]); await press(W.F6); typeIn(W["N2/8"], "Pavel Machetă"); typeIn(W["N2/4"], "0600 00 077"); await press("Consultație"); await day(MAI); await press("11:00"); const area = () => [...app().walk()].find((e) => e.tag === "textarea"); area().value = "de sunat"; const same = area(), send = find("Programează · ");
  c.zi("ana", MAI, [VIZ(9, 900)]); await rights(c, ["fise", "cont", "zi:ana"]); out["день обновился — поле заметки и кнопка под рукой те же"] = [area() === same, find("Programează · ") === send];
  await rights(c, ["fise", "cont", "zi:ana", "zi:ion"]); const full = () => { const i = [...app().walk()].find((e) => e.tag === "input"); return [i?.value, area()?.value, !!find("Programează · ")]; }; out["права пришли при заполненной форме — набранное цело, врач добавился"] = [...full(), has("Dr. Ion")];
  await says1(c, 0); const shown = [text().includes(W.Z11), !!document.querySelector("form,.frm")?.parentElement && [...app().walk()].some((e) => e.a.hidden !== undefined && [...e.walk()].some((x) => x.tag === "textarea"))]; await says1(c, 1); out["записывать больше нельзя — сказано словами; снова можно — набранное на месте"] = [...shown, ...full(), text().includes(W.Z11)];
  await rights(c, ["fise", "cont", "zi:ion"]); out["врача отняли — кнопки записи нет, имя цело"] = [full()[0], !!find("Programează · ")];
  await press("Consultație"); await day(MAI); await press("11:00"); const back1 = !!find("Programează · "); await rights(c, ["fise", "cont"]); out["отняли всех врачей — кнопки записи нет, имя цело"] = [back1, full()[0], !!find("Programează · ")];
  await press(W["Z1/4"]); await says(W.M13); const cont = [text().includes(W.M12)]; await rights(c, ["fise", "cont", "bani"]); cont.push(text().includes(W.M12)); await rights(c, ["fise", "cont"]); out["«Mai mult» открыт: право дало пункт, отняли — пункта нет"] = [...cont, text().includes(W.M12)];
  c = await clin({ rights: ["fise", "cont", "zi:ana"], zi: { ana: { [MAI]: [VIZ(5, 600)] } } }); await openViz(MAI, 5); await press(W.V4); await until(area); area().value = "alergie la latex"; await rights(c, ["fise", "cont", "zi:ana", "zi:ion"]); out["права пришли, пока пишут заметку визита, — текст цел"] = [area()?.value];
  await says1(c, 0); const n = sentN(c); await press(W["V4/2"]); out["право отняли, пока пишут заметку, — сказано, ничего не ушло, текст цел"] = [text().includes(W.Z11), sentN(c) - n, area()?.value];
};
const foaia = () => document.querySelector("dialog"), inFoaie = (f) => [...foaia().walk()].find(f), luna1 = async (zi) => { for (let i = 0; i < 13 && !inFoaie((e) => e.a["data-zi"] === zi); i++) await inFoaie((e) => e.a["aria-label"] === W["N15/3"]).fire("click"); return inFoaie((e) => e.a["data-zi"] === zi); };
S["любая дата"] = async () => {
  const c = await clin(), D = zile(200), LAST = (() => { const a = AZI.slice(5) === "02-29" ? "02-28" : AZI.slice(5); return `${+AZI.slice(0, 4) + 1}-${a}`; })(), after = new Date(Date.parse(LAST) + 864e5).toISOString().slice(0, 10), IERI = zile(-1);
  await press(W["Z1/3"]); await press(W.F6); typeIn(W["N2/8"], "Proba Departe"); typeIn(W["N2/4"], "060000078"); await press("Dr. Ana"); await press("Consultație"); const deep = N.depth; await press(W.N15); await until(foaia, "лист"); const mid = N.depth;
  history.back(); await calm(); out["лист: «Назад» закрывает его, а не форму"] = [mid - deep, N.depth - deep, !!foaia(), where(), input(W["N2/8"]).value];
  await press(W.N15); const past = IERI.slice(0, 7) === AZI.slice(0, 7) ? !!inFoaie((e) => e.a["data-zi"] === IERI) : false; await (await luna1(D)).fire("click"); await until(() => document.querySelector(".os"), "часы далёкого дня"); await calm(); const strip = [...app().walk()].filter((e) => (e.a.class || "").split(" ")[0] === "d");
  out["запись: далёкий день выбран, полоса у него, лист закрыт, прошлого дня в листе нет"] = [past, !!foaia(), N.depth - deep, strip.length < 70, strip.filter((e) => e.a["aria-pressed"] === "true").map((e) => e.a["data-zi"] === D)];
  await press("10:00"); await press("Programează · "); const b = await one(c, 1); out["запись на далёкий день уходит с этим днём и часом"] = b.nou.la === D + "T10:00";
  await press(W.Z1); await press(W["Z1/3"]); await press(W.F6); await press("Dr. Ana"); await press("Consultație"); await press(W.N15); const l = await luna1(LAST), no = await luna1(after); out["запись: последний день — через год, дальше кнопки нет"] = [!!l, !!no]; await l.fire("click"); await until(() => document.querySelector(".os")); out["последний день: после него в полосе не нажать"] = [...app().walk()].filter((e) => (e.a.class || "").split(" ")[0] === "d" && e.a["data-zi"] > LAST).every((e) => "disabled" in e.a);
};
S["закрытый день в листе"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600)] } } }), D = zile(3), SUN = (() => { let n = 8; while (new Date(zile(n)).getUTCDay() !== 0) n += 1; return zile(n); })(), shut = Array(7).fill([[540, 780], [840, 1080]]); shut[6] = [];
  c.put("fise", "clinica", "", { nume: "Clinica Unu", tel: "+37322000000", prefix: "373", fus: "Europe/Chisinau", cab: [{ id: "c1", nume: "Cabinet 1" }], med: [["ana", "Dr. Ana Exemplu", "A. Exemplu"], ["ion", "Dr. Ion Model", "I. Model"]].map(([id, nume, scurt]) => ({ id, nume, scurt, activ: true, cab: ["c1"] })), serv: [{ id: "consult", nume: "Consultație", dur: 30 }], orar: { ana: { s: shut, ex: { [D]: [] } }, ion: { s: WEEK } } }); c.pulses(); await beat(); await beat();
  await openViz(MAI, 5); await press(W["V3/3"]); await until(() => document.querySelector(".os")); await press(W.N15); const d = await luna1(D), s = await luna1(SUN); const st = [d.a["aria-disabled"], d.a["aria-label"].endsWith(W.D5), s.a["aria-disabled"]]; await d.fire("click"); await s.fire("click"); out["перенос: нерабочий день и закрытое воскресенье видны, но не берутся"] = [...st, !!foaia()];
  const F = (() => { let n = 160; while (new Date(zile(n)).getUTCDay() !== 3) n += 1; return zile(n); })(); await (await luna1(F)).fire("click"); await until(() => document.querySelector(".os")); await press("09:00"); await press("Mută · "); const b = await one(c, 1); out["перенос на далёкий день"] = [b.op, b.nou.la === F + "T09:00"];
  await press(W.Z1); await press(W["Z1/3"]); await press(W.F6); await press("Dr. Ion"); await press("Consultație"); await press(W.N15); out["у другого врача те же дни открыты"] = [(await luna1(D)).a["aria-disabled"] ?? null, (await luna1(SUN)).a["aria-disabled"] ?? null];
  await idleFor(300001); await says(W.P8); await calm(); out["замок при открытом листе — ни листа, ни записи в истории"] = [!!foaia(), N.depth];
};
S["далёкий день без сети"] = async () => {
  const c = await clin(), D = zile(60); await press(W["Z1/3"]); await press(W.F6); await press("Dr. Ana"); await press("Consultație"); await day(MAI); nav.onLine = false; N.down = true; await beat(); await press(W.N15); await (await luna1(D)).fire("click"); await says(W.D18); await calm();
  out["без сети далёкий день: сказано, что его нет на телефоне, часов не предлагаем"] = [!!document.querySelector(".os"), !!document.querySelector(".gol"), has("Programează · ")]; nav.onLine = true; N.down = false; await beat(); N.every[15000]?.(); await until(() => document.querySelector(".os"), "часы после сети"); out["сеть вернулась — часы появились сами"] = text().includes(W.D18);
};
S["быстрый переход"] = async () => {
  const c = await clin({ zi: { ana: { [MAI]: [VIZ(5, 600)] } } }), tap = (w) => find(w).fire("click"); await openViz(MAI, 5); await press(W["V3/3"]); await until(() => document.querySelector(".os")); const deep = N.depth;
  tap(W["Z1/3"]); tap(W.F1); await calm(); const open = !!document.getElementById("cauta"); out["с глубины сразу в новую запись и в выбор — выбор открыт, записей столько же, сколько экранов"] = [deep, open, N.depth];
  history.back(); await calm(); const one1 = [!!document.getElementById("cauta"), where(), N.depth]; history.back(); await calm(); out["«Назад» закрывает сперва выбор, потом форму"] = [...one1, where() !== W.N1, N.depth];
  await press(W["Z1/3"]); await picker("stefan"); await press(W.Z1); await calm(); const left1 = N.depth; await press(W["Z1/3"]); await picker("stefan"); tap(W["Z1/3"]); await calm(); out["ушли вкладкой при открытом выборе — лишней записи нет"] = [left1, N.depth, !!document.getElementById("cauta")];
  await picker("stefan"); await idleFor(300001); await says(W.P8); await calm(); const locked = N.depth; await typed("402917"); await calm(); out["замок при открытом выборе — в истории ничего не осталось"] = [locked, N.depth, !!document.getElementById("cauta")];
};
S["просмотр"] = async () => {
  const c = await clin(); await find1("stefan"); await press("Ștefan"); await says(W.F13); await press(W["Z1/2"]); ahead += 5 * P60 + 5000; N.every[20000](); await until(() => c.n?.trimise("v").length, "просмотр у сервера"); const v = (await c.n.ia()).find((x) => x.op === "vazut"); out["открытая фиша ушла просмотром"] = [v.ob.pac.map(({ id, c: k }) => [id, k])];
};
S["день словом"] = async () => { for (const k of Object.keys(out)) out[k] = JSON.parse(JSON.stringify(out[k]).replaceAll(MAI, "MÂINE")); };
""" + _TAIL

_SCREEN_WANT = {
    "запись пациента: тело — образец, два нажатия — одно поручение": [True, {"pac": {"id": 1, "c": "9f3a11c0"}}, {"la": "MÂINET10:30", "med": "ana", "serv": "consult", "dur": 30, "nota": "durere 36"}, 1, 1],
    "услуги спрашивают после врача; часы — с начала приёма, по четверти часа, не больше дюжины": [False, "09:00", "09:15", 12],
    "до ответа программы нигде не сказано, что записано": [False, True],
    "в дне своё стоит на месте и ждёт": [True, True, True],
    "отказ при открытом ожидании: выбрали час — экран ждёт уже новое": [False, True, 2],
    "«Vezi toată ziua» — день записи, а не тот, откуда ушли": True,
    "программа записала — час, врач и занятый кабинет": [True, True],
    "новый пациент: без имени и с коротким номером не уходит; номер полный, услуга врача, её минуты": [True, True, ["Consultație", "Tratament canal"], {"nou_pac": {"nume": "Proba Unu", "tel": "+37360000077", "dn": "1990-05-02"}}, {"la": "MÂINET09:00", "med": "ion", "serv": "canal", "dur": 90, "sms": True}],
    "номер уже был у другого — сказано": [True],
    "без телефона: номера в теле нет": [{"nou_pac": {"nume": "Proba Doi"}}],
    "врач пишет только к себе: врачей не выбирают, про SMS не спрашивают, чужих услуг нет": [False, False, False],
    "перенос: своё место свободно, чужое нет; тот же час не предлагают; тело — образец": [["09:45", "10:00", "10:15", "10:30", "11:30", "11:45"], False, True, {"la": "MÂINET10:00", "med": "ana"}, {"la": "MÂINET10:30", "med": "ana"}, 1],
    "перенос ждёт: визит говорит об этом, второй раз не переносят и не отменяют": [True, False, False, True],
    "перенесли и в клинике — показаны оба часа": [True, True, True],
    "«Cere iar» несёт новое «было» и называет прежнее": [{"la": "MÂINET12:00", "med": "ana"}, {"la": "MÂINET10:30", "med": "ana"}, True],
    "отмену переспрашивают: кто отменил": [0, True, True],
    # в сетке имя пациента сокращено, целиком там только врач
    "имя с разметкой — текст: визит, день тремя видами, список ждущих и отказов": [[[True, True, 0]] * 3 + [[False, True, 0]] + [[True, True, 0]] * 2, True],
    "отмена без сети: визит стоит и ждёт, отменённым не назван": [True, False, False, True, 0],
    "сеть вернулась — отмена ушла сама": "anuleaza",
    "отмена: тело — образец": [True, {"cine": "pacient"}, {"la": "MÂINET10:00", "med": "ana"}],
    "«Renunță» просит программу, а не убирает само": ["renunta", True, True],
    "заметка: первая — «прежней не было»": [True, {"nota": ""}, {"nota": "aduce radiografia"}],
    "заметку стёрли: пустая строка и отпечаток прежней": ["password", {"nota": "5e884898da280471"}, {"nota": ""}],
    "статус: тело — образец; отмеченное назад не ставят": [True, {"st": "arrived"}, False, True],
    "пришёл — перенести и отменить нельзя, сказано почему": [False, False, True],
    "статус — только в день визита": [False],
    "последний статус отправлен — кнопки нет, есть строка ожидания": [0, True],
    "отказ виден в дне, на «Mai mult» и в списке; ждущее ждёт": [True, "1", True, True, True],
    "соседние часы — кнопками, чужой врач назван": [True, True],
    "час нажали — новое поручение вместо прежнего": ["MÂINET11:00", True, {"nou_pac": {"nume": "Proba Trei", "tel": "+37360000078"}}, False],
    "вошедшие свёрнуты со счётом": [True, False],
    "каждый код договора и незнакомый — словом и с выходом": [[], 21, True],
    "без сети: ждёт на телефоне, отозвать можно, стереть — предупредят о потере": [True, True],
    "состояние сказано": [True],
    "сеть вернулась — ушло само": [1],
    "на диске поручение только шифровкой": [False, False],
    "программа поручений не понимает — кнопок нет, сказано обновить": [False, False, False, True, False],
    "программа поручений не понимает: открыли заново без ответа копии — кнопок нет": [0, False],
    "программа обновилась — кнопки на том же экране с первым ответом": [True, False, 1],
    "не дошло за 14 дней — строкой на экране дня, оттуда в список, где сказано почему": [False, False, 1, True],
    "вопрос закрыт — строки больше нет": [False],
    "права пришли при открытом выборе — пациент выбран, экран тот же": [True, "Programare nouă", True, True, 1],
    "после выбора «Назад» закрывает форму с первого раза": [True, 0],
    "день обновился — поле заметки и кнопка под рукой те же": [True, True],
    "права пришли при заполненной форме — набранное цело, врач добавился": ["Pavel Machetă", "de sunat", True, True],
    "записывать больше нельзя — сказано словами; снова можно — набранное на месте": [True, True, "Pavel Machetă", "de sunat", True, False],
    "врача отняли — кнопки записи нет, имя цело": ["Pavel Machetă", False],
    "отняли всех врачей — кнопки записи нет, имя цело": [True, "Pavel Machetă", False],
    "«Mai mult» открыт: право дало пункт, отняли — пункта нет": [False, True, False],
    "права пришли, пока пишут заметку визита, — текст цел": ["alergie la latex"],
    "право отняли, пока пишут заметку, — сказано, ничего не ушло, текст цел": [True, 0, "alergie la latex"],
    "лист: «Назад» закрывает его, а не форму": [1, 0, False, "Programare nouă", "Proba Departe"],
    "запись: далёкий день выбран, полоса у него, лист закрыт, прошлого дня в листе нет": [False, False, 0, True, [True]],
    "запись на далёкий день уходит с этим днём и часом": True,
    "запись: последний день — через год, дальше кнопки нет": [True, False],
    "последний день: после него в полосе не нажать": True,
    "перенос: нерабочий день и закрытое воскресенье видны, но не берутся": ["true", True, "true", True],
    "перенос на далёкий день": ["muta", True],
    "у другого врача те же дни открыты": [None, None],
    "замок при открытом листе — ни листа, ни записи в истории": [False, 0],
    "без сети далёкий день: сказано, что его нет на телефоне, часов не предлагаем": [False, False, False],
    "сеть вернулась — часы появились сами": False,
    "с глубины сразу в новую запись и в выбор — выбор открыт, записей столько же, сколько экранов": [2, True, 2],
    "«Назад» закрывает сперва выбор, потом форму": [False, "Programare nouă", 1, True, 0],
    "ушли вкладкой при открытом выборе — лишней записи нет": [0, 1, False],
    "замок при открытом выборе — в истории ничего не осталось": [0, 0, False],
    "не дошло — по разу на экран: ожидание, день без «Nu a intrat», список": [1, 1, False, 1],
    "открытая фиша ушла просмотром": [[[1, "9f3a11c0"]]],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}


def suite_screens(res: Result) -> None:
    """Экраны в настоящем приложении: каждое нажатие — одно поручение с телом по договору, до ответа — «așteaptă»."""
    if res.ok("якорь: начало и конец набора приложения нашлись", "async function open(" in _HEAD and "process.stdout.write" in _TAIL):
        _play(res, _SCREEN_RUN, _SCREEN_WANT, "экраны")


def suite_words(res: Result) -> None:
    """Каждый ключ экранов есть в словаре, каждый код договора — в таблице отказов."""
    t, src = tp.tel_text.T, (ASSETS / "scrie.js").read_text(encoding="utf-8")
    table = re.search(r"const REFUZ = \{(.*?)\n\};", src, re.S)[1]
    keys = {a or b for a, b in re.findall(r"\bt\.([A-Z]\d+)\b|\bt\[\"([^\"]+[^/])\"\]", src)} | set(re.findall(r"\"([A-Z]\d+(?:/\w+)?|por/\w+)\"", src))
    res.ok("якорь: ключи экранов нашлись", len(keys) > 70, str(len(keys)))
    res.check("у каждого ключа экрана есть слово", sorted(k for k in keys if k not in t), [])
    codes = set(re.findall(r"[ {](\w+): \[", table)) | {x.split("/")[0] for x in re.findall(r"\"(\w+/\w+)\": \[", table)}
    res.check("у каждого отказа договора есть своя карточка", sorted(set(WIRE["coduri"]) - codes - {"ok", "inchis"}), [])

# Мир экранов записи, клиник на телефоне две; у второй свои врачи и пациенты.
_MOVE_RUN = _SCREEN_RUN.partition('S["запись"] = ')[0] + r"""
const UNU = "402917", DOI = "135790", strip = () => { const e = document.querySelector(".cnm"); return e && !e.hidden ? clean(e) : ""; }, sheet = () => document.querySelector("dialog.foaie"), rows = () => (sheet()?.querySelectorAll("li") || []).map(clean);
const row = (name) => sheet().querySelectorAll("li").find((x) => clean(x).includes(name)).querySelector("button"), list = async () => { await document.querySelector(".cnm").querySelector("button").fire("click"); await until(sheet, "лист клиник"); await calm(); }, pick = async (name) => { await row(name).fire("click"); await calm(); };
const tap = (e) => [e, document.querySelector("main.sc")].forEach((x) => x.fire("click", { type: "click", target: e })), put = (label, v) => { const i = input(label); i.value = v; i.fire("input"); document.querySelector("main.sc").fire("input", { type: "input", target: i }); };
const back = async () => { history.back(); await calm(); }, layers = () => N.depth, tab = (k) => press(W[k]), padOf = (name) => !!document.querySelector("div.pad") && text().includes(name), saved = (w) => idb.text().includes(w);
/** Две клиники, открыта первая. */
async function two({ name = "Clinica Doi", c1 = {} } = {}) {
  const c = await clin(c1), d = await place("c2", name, "BBBB2222", (x) => { x.put("fise", "clinica", "", { nume: name, tel: "+37322000001", prefix: "373", fus: "Europe/Chisinau", cab: [], med: [{ id: "ana", nume: "Dr. Doina Alta", scurt: "D. Alta", activ: true }], serv: [], orar: {} }); x.pulses(); });
  await first("BBBB2222", DOI); open(); await says(W.M11); await press("CU " + c.name); await typed(UNU); browser(); await synced(); await calm(); return { c, d };
}
const input1 = (label) => [...app().walk()].filter((e) => e.tag === "label").find((l) => clean(l).startsWith(label));
const form = async () => { await tab("Z1/3"); await press(W.F6); put(W["N2/8"], "Proba Schimb"); await calm(); };

S["одна клиника"] = async () => {
  await clin(); const seen = []; for (const k of ["Z1", "Z1/2", "Z1/3", "Z1/4"]) { await tab(k); seen.push(strip()); } out["одна клиника: ни имени над шапкой, ни строки в «Mai mult»"] = [seen, has(W.M19)];
};
S["имя и список"] = async () => {
  const { c } = await two(), seen = []; for (const k of ["Z1", "Z1/2", "Z1/3", "Z1/4"]) { await tab(k); seen.push(strip()); }
  out["две клиники: имя открытой — на каждой вкладке, строка — в «Mai mult»"] = [seen, has(W.M19)];
  await press(W.M19); await until(sheet, "лист"); await calm(); out["лист: открытая отмечена, обе на месте"] = [rows(), row(c.name).a["aria-current"], row("Clinica Doi").a["aria-current"] ?? null, layers()];
  await back(); out["«Назад» закрывает лист, экран прежний"] = [!!sheet(), has(W.M19), layers()];
  await list(); await pick(c.name); out["своя клиника — лист закрыт, PIN не спрошен"] = [!!sheet(), !!document.querySelector("div.pad"), layers()];
};
S["переход"] = async () => {
  const { c, d } = await two(), alive = () => timers.filter((t) => !t._destroyed).length; await tab("Z1"); await calm(); const clocks = alive(); await tab("Z1/2"); await until(() => document.getElementById("cauta")); await list(); await pick("Clinica Doi");
  const n = c.calls.length, asked = padOf("Clinica Doi"), clear = !text().includes("Ștefan") && !strip(); await pin("111222"); await says(W.P9.replace("{n}", 9)); const wrong = [padOf("Clinica Doi"), c.calls.length - n];
  out["другая клиника: её PIN, на экране ничего от прежней; неверный не пускает"] = [asked, clear, wrong];
  await typed(DOI); await synced(); await calm(); out["верный PIN — открыта другая, от прежней ничего"] = [strip(), text().includes("Dr. Ana Exemplu"), text().includes("A. Exemplu"), layers()];
  const k = c.calls.length; await beat(); await beat(); out["прежняя закрыта: её сервер больше не спрашивают, её часы стоят"] = [c.calls.length - k, d.calls.length > 0, alive() - clocks];
  await list(); await pick(c.name); const again = padOf(c.name); await typed(UNU); await synced(); out["обратно — снова PIN"] = [again, strip()];
};
S["«Назад» с PIN"] = async () => {
  const { c } = await two(); await tab("Z1/4"); await list(); await pick("Clinica Doi"); const deep = layers(); await back(); out["«Назад» телефона с PIN — прежняя клиника без PIN"] = [deep, strip(), !!document.querySelector("div.pad"), layers()];
  await tab("Z1/2"); await calm(); const lung = [document.querySelector("main.sc"), document.querySelector("main.sc").querySelector("div")]; lung[0].scrollTop = 340; lung[1].scrollLeft = 55; await list(); await pick("Clinica Doi"); lung[0].scrollTop = lung[1].scrollLeft = 0; await back(); out["вернулись на то же место списка"] = [lung[0].scrollTop, lung[1].scrollLeft]; await tab("Z1/4");
  await list(); await pick("Clinica Doi"); await press(W["Z14/4"]); await calm(); c.zi("ana", AZI, [VIZ(77, 700, { p: { id: 9, c: "9f3a11c9", n: "Nou Venit" } })]); c.pulses(); await beat(); await tab("Z1"); await calm(); out["кнопка на экране — то же; копия дальше живёт"] = [strip(), text().includes("Nou Venit"), layers()];
  await list(); await pick("Clinica Doi"); c.zi("ana", AZI, [VIZ(78, 700, { p: { id: 9, c: "9f3a11ca", n: "Pe Ascuns" } })]); c.pulses(); await beat(); const hid = text().includes("Pe Ascuns"); await back(); await calm(); out["визит пришёл, пока стоял PIN, — виден после возврата, не раньше"] = [hid, text().includes("Pe Ascuns")];
};
S["«Назад» сразу за шестой цифрой"] = async () => {
  await two(); await tab("Z1/4"); await list(); await pick("Clinica Doi"); const pad = document.querySelector("div.pad"), six = async (d) => { for (const x of d) [...document.querySelector("div.pad").walk()].find((e) => e.a.class === "k" && e.textContent === x).fire("click"); };
  await six("111222"); await back(); await calm(); const one = [strip(), document.querySelector("div.pad") === pad]; if (!strip()) { await until(() => document.querySelector("div.pad"), "PIN снова"); await back(); } await calm(); out["«Назад» сразу за шестой цифрой — прежняя клиника, а не вечное ожидание"] = [one[1], strip(), !!document.querySelector(".tabs"), layers()];
  await list(); await pick("Clinica Doi"); let go; N.ce = "deriveBits"; N.tine = new Promise((r) => { go = r; }); await six(DOI); await calm(); await back(); const now = strip(); N.tine = N.ce = null; go(); await calm(); await beat(); out["верный PIN ещё считался, а человек ушёл: чужая клиника не открылась и ничего не нарисовала"] = [now, strip(), padOf("Clinica Doi"), layers()];
};
S["сеть пропала на PIN"] = async () => {
  const { d } = await two(), arrow = () => find(W["Z14/4"]), here = () => [strip(), !!document.querySelector(".tabs"), !!document.querySelector("div.pad"), text().includes(W.P12), layers()]; await tab("Z1/4");
  const stuck = async () => { await list(); await pick("Clinica Doi"); N.down = true; await pin(DOI); await says(W.P12); }; await stuck(); const has1 = !!arrow(); await arrow().fire("click"); await calm(); out["сеть пропала на чужом PIN: стрелка ведёт в прежнюю клинику"] = [has1, here()];
  N.down = false; await stuck(); await back(); await calm(); out["кнопка «назад» телефона — туда же"] = here();
  N.down = false; const n = d.calls.length, asks = N.log.filter(([x]) => x === "half/open").length; await beat(); await beat(); await idle(30); await calm(); out["сеть вернулась — брошенный вход молчит"] = [here(), d.calls.length - n, N.log.filter(([x]) => x === "half/open").length - asks];
  await stuck(); nav.onLine = false; await press(W.Z14); await calm(); const two2 = [text().includes(W.P12), !!arrow()]; await arrow().fire("click"); await calm(); out["без сети до самого PIN: стрелка есть и ведёт туда же"] = [two2, here()]; nav.onLine = true; N.down = false;
  await list(); await pick("Clinica Doi"); await typed(DOI); await synced(); await list(); await pick("Clinica Unu"); await typed(UNU); await synced(); await tab("Z1/4"); await list(); await pick("Clinica Doi"); N.down = true; for (let k = 0; k < 5; k += 1) await pin("111222"); await says(W.P12); const five = !!arrow(); await arrow().fire("click"); await calm(); out["пять неверных без сети: стрелка есть и ведёт туда же"] = [five, here()]; N.down = false;
};
S["одна клиника без сети"] = async () => {
  await clin(); nav.onLine = false; N.down = true; open(); await says(W.P12); await calm(); const a = !!find(W["Z14/4"]); nav.onLine = true; await press(W.Z14); await pin("402917"); await says(W.P12); out["одна клиника: на экране без сети стрелки нет, возвращаться некуда"] = [a, !!find(W["Z14/4"])]; N.down = false;
};
S["поручение дописалось позже"] = async () => {
  const { c } = await two(); N.answer = { "porunci/pune": "slow_down", "porunci/trimite": "slow_down", porunci: "slow_down" };
  const slow = async (ora) => { await form(); await press("Dr. Ana"); await press("Consultație"); await day(MAI); await press(ora); typeIn(W["N2/4"], "060000078"); let go; N.tine = new Promise((r) => { go = r; }); find("Programează · ").fire("click"); await calm(); return async () => { N.tine = null; go(); await calm(); }; };
  let end = await slow("10:00"); await list(); const was = !!sheet(); await end(); out["поручение дописалось, пока открыт список: листа без «Назад» не остаётся"] = [was, !!sheet(), strip(), layers()];
  end = await slow("12:00"); await list(); await pick("Clinica Doi"); await press(W["M20/6"]); await calm(); const asked = padOf("Clinica Doi"); await end(); const still = padOf("Clinica Doi"); await back(); out["поручение дописалось под PIN: «Назад» ведёт в прежнюю клинику"] = [asked, still, strip(), !!document.querySelector("div.pad")]; void c;
};
S["поиск без выбора"] = async () => {
  await two(); await tab("Z1/3"); const main = document.querySelector("main.sc"); main.querySelector("button.cauta").fire("click"); const i = await until(() => main.querySelector("div.alege")?.querySelector("input"), "поиск"); i.value = "un"; i.fire("input"); main.fire("input", { type: "input", target: i }); await calm(); await back();
  await list(); await pick("Clinica Doi"); out["искали пациента и передумали — вопроса нет"] = padOf("Clinica Doi");
};
S["имя из поиска под чужим PIN"] = async () => {
  await two(); await tab("Z1/2"); const i = await until(() => document.getElementById("cauta")); i.value = "Proba Secret"; i.fire("input"); await calm(); await press(W["F6/2"].replace("{nume}", "Proba Secret")); await calm(); const deep = layers(); await list(); await pick("Clinica Doi"); await back();
  const forma = input(W["N2/8"]).value; await tab("Z1/2"); await calm(); out["вернулись с чужого PIN — имя из поиска на месте и в форме, и в поиске"] = [forma, layers(), deep, document.getElementById("cauta").value];
};
S["права под PIN"] = async () => {
  const { c } = await two(); await list(); await pick("Clinica Doi"); c.grant(["fise", "cont", "zi:ana"]); c.pulses(); await beat(); const still = padOf("Clinica Doi"); await back(); await calm(); out["права сменились, пока стоял PIN: PIN на месте, экран новый после возврата"] = [still, !!document.querySelector("div.pad"), strip(), !!document.querySelector("main.sc").querySelector(".rx") || text().includes(W.D4)];
};
S["начатая запись"] = async () => {
  const { c } = await two(); await tab("Z1/3"); await list(); await pick("Clinica Doi"); out["форма открыта и не тронута — вопроса нет"] = padOf("Clinica Doi"); await back();
  await form(); await list(); await pick("Clinica Doi"); out["набрано — сперва вопрос, PIN не спрошен"] = [clean(sheet().querySelector("h2")) === W.M20, clean(sheet()).includes("Clinica Doi"), !!document.querySelector("div.pad")];
  await press(W["M20/5"]); await calm(); out["«Rămâi aici» — форма цела"] = [!!sheet(), input(W["N2/8"]).value, layers()];
  await list(); await pick("Clinica Doi"); await back(); out["«Назад» на вопросе — тоже остались"] = [!!sheet(), input(W["N2/8"]).value];
  await list(); await pick("Clinica Doi"); await press(W["M20/6"]); await calm(); const ask = padOf("Clinica Doi"); await back(); out["«Treci» ведёт к PIN; с PIN вернулись — форма цела"] = [ask, input(W["N2/8"]).value];
  await list(); await pick("Clinica Doi"); await press(W["M20/6"]); await calm(); await typed(DOI); await synced(); await tab("Z1/3"); await calm(); out["в другой клинике ни набранного, ни вопроса о нём"] = [text().includes("Proba Schimb"), saved("Proba Schimb"), sentN(c)];
  await list(); await pick(c.name); out["там не набирали — вопроса нет"] = padOf(c.name);
};
S["вкладка сменилась"] = async () => { const { c } = await two(); await form(); await tab("Z1"); await calm(); await list(); await pick("Clinica Doi"); const ask = [clean(sheet().querySelector("h2")) === W.M20, padOf("Clinica Doi")]; await press(W["M20/6"]); await calm(); await typed(DOI); await synced(); await tab("Z1/3"); await calm(); const there = text().includes("Proba Schimb"); await list(); await pick(c.name); await typed(UNU); await synced(); await tab("Z1/3"); await calm(); out["начатая запись лежит на другой вкладке — вопрос есть; после «Treci» её нет нигде"] = [ask, there, !!input1(W["N2/8"])]; };
S["перенос и заметка"] = async () => {
  await two({ c1: { zi: { ana: { [MAI]: [VIZ(5, 600)] } } } }); await openViz(MAI, 5); await press(W.V4); const area = await until(() => document.querySelector("textarea")); area.value = "x"; document.querySelector("main.sc").fire("input", { type: "input", target: area }); await list(); await pick("Clinica Doi"); const note = clean(sheet().querySelector("h2")) === W["M20/3"]; await press(W["M20/5"]); await calm();
  await press(W["V4/2"]); await calm(); await list(); await pick("Clinica Doi"); out["заметку сохранили — вопроса нет"] = [!!sheet(), padOf("Clinica Doi")]; await back();
  await tab("Z1"); await openViz(MAI, 5); await press(W["V3/3"]); await until(() => document.querySelector(".os"), "часы"); const hour = [...document.querySelector(".os").walk()].find((e) => clean(e) === "11:00"); hour.closest = (q) => (q === "button" ? hour : null); tap(hour); await calm(); await list(); await pick("Clinica Doi"); out["заметка и перенос названы своими словами"] = [note, clean(sheet().querySelector("h2")) === W["M20/2"]];
};
S["неотправленное"] = async () => {
  const { c } = await two(); await form(); await press("Dr. Ana"); await press("Consultație"); await day(MAI); await press("10:00"); typeIn(W["N2/4"], "060000078"); N.answer = { "porunci/pune": "slow_down", "porunci/trimite": "slow_down", porunci: "slow_down" }; nav.onLine = false; N.down = true; await press("Programează · "); await calm();
  await list(); const own = rows().find((x) => x.includes(c.name)).includes(W["M19/5"]); await pick("Clinica Doi"); out["без сети: другую не открыть, сказано почему, прежняя на месте"] = [own, text().includes(W.P12), strip(), !!document.querySelector("div.pad"), layers()];
  nav.onLine = true; await list(); await pick("Clinica Doi"); if (sheet()) { await press(W["M20/6"]); await calm(); } N.down = false; N.answer = null; await typed(DOI); await synced(); const before = sentN(c); await list(); out["ушли с неотправленным: лист другой клиники это говорит, само оно не ушло"] = [rows().find((x) => x.includes(c.name)).includes(W["M19/3"]), before];
  await pick(c.name); await typed(UNU); await arrived(c, 1); out["открыли снова — поручение ушло"] = (await c.n.ia()).at(-1).nou.la === MAI + "T10:00";
};
S["замок на PIN"] = async () => {
  const { c } = await two(); await tab("Z1"); await list(); await pick("Clinica Doi"); const n = c.calls.length; await idleFor(300001); await says(W.P8); await calm(); await back(); await calm(); out["пять минут на PIN другой — прежняя заперта, «Назад» в неё не ведёт"] = [padOf("Clinica Doi"), strip(), text().includes("Ștefan")];
  N.every[20000](); await calm(); out["запертую не опрашивают"] = c.calls.length - n; await typed(DOI); await calm(); out["PIN другой после замка открывает её"] = [strip(), layers()];
};
S["срок под чужим PIN"] = async () => {
  const touch = () => (on.pointerdown || []).forEach((f) => f({ type: "pointerdown" })), skip = (ms) => { ahead += ms; mono += ms; }, seen = () => [padOf("Clinica Unu"), strip(), text().includes("Ștefan"), layers()];
  await two(); await tab("Z1"); await calm(); touch(); await list(); await pick("Clinica Doi"); skip(200000); touch(); await back(); await calm(); const early = [strip(), !!document.querySelector(".tabs")]; skip(100001); N.every[5000](); await calm(); out["вернулись вовремя — открыта, но касания на чужом PIN срока не прибавили"] = [early, seen()];
  await typed(UNU); await calm(); touch(); await list(); await pick("Clinica Doi"); skip(299999); touch(); skip(2); await back(); await calm(); out["срок вышел под чужим PIN: «назад» телефона — на PIN прежней, а не в её день"] = seen();
  await typed(UNU); await calm(); touch(); await list(); await pick("Clinica Doi"); skip(300001); touch(); await press(W["Z14/4"]); await calm(); out["то же стрелкой"] = seen();
  await typed(UNU); await calm(); touch(); await list(); await pick("Clinica Doi"); await idleFor(300001); await says(W.P8); await calm(); const doi = padOf("Clinica Doi"); await press(W["Z14/4"]); await calm(); out["замок уже сработал: стрелка с чужого PIN — на PIN прежней"] = [doi, seen()];
};
S["телефон другой клиники отключён"] = async () => {
  const { d } = await two(); await list(); await pick("Clinica Doi"); delete N.phones[d.phone]; await pin(DOI); await until(() => find(W.M11), "экран отказа"); await calm(); out["другую отключили: стёрта она одна, сказано о ней"] = [phones().map((p) => p.name), text().includes("Clinica Doi"), has(W.M11)];
};
S["одинаковые имена"] = async () => {
  const { c } = await two({ name: "Clinica Unu" }); await until(() => phones().every((p) => p.tel), "телефоны клиник"); await list(); out["филиалы с одним именем различимы по телефону"] = rows().map((x) => [x.includes("+37322000000"), x.includes("+37322000001")]); void c;
};
S["звонок и филиал с тем же именем"] = async () => {
  const p = { id: 1, c: "9f3a11c1", n: "Unu Proba", t: "+37360000001" }; await two({ name: "Clinica Unu", c1: { zi: { ana: { [MAI]: [VIZ(5, 600, { p })] } } } });
  const go = async (zi) => { await (await until(() => [...app().walk()].find((e) => (e.a["data-zi"] || "") === zi), "день")).fire("click"); await calm(); }, head = () => clean(document.querySelector(".hd"));
  await go(MAI); await press("De confirmat"); await calm(); document.querySelector(".cf").querySelector(".sn").fire("click"); await calm(); await list(); await row("37322000001").fire("click"); await calm(); await typed(DOI); await calm(); const h1 = head(); await go(AZI);
  out["позвонили в одной — вторая с тем же именем открывает свой сегодняшний день"] = [h1 === head(), document.querySelectorAll(".cf").length];
};
""" + _TAIL

_MOVE_WANT = {
    "вернулись с чужого PIN — имя из поиска на месте и в форме, и в поиске": ["Proba Secret", 1, 1, "Proba Secret"],
    "одна клиника: ни имени над шапкой, ни строки в «Mai mult»": [["", "", "", ""], False],
    "две клиники: имя открытой — на каждой вкладке, строка — в «Mai mult»": [["Clinica Unu"] * 4, True],
    "лист: открытая отмечена, обе на месте": [["CU Clinica Unu deschisă acum", "CD Clinica Doi"], "true", None, 2],
    "«Назад» закрывает лист, экран прежний": [False, True, 1],
    "своя клиника — лист закрыт, PIN не спрошен": [False, False, 1],
    "другая клиника: её PIN, на экране ничего от прежней; неверный не пускает": [True, True, [True, 0]],
    "верный PIN — открыта другая, от прежней ничего": ["Clinica Doi", False, False, 0],
    "прежняя закрыта: её сервер больше не спрашивают, её часы стоят": [0, True, 0],
    "обратно — снова PIN": [True, "Clinica Unu"],
    "«Назад» телефона с PIN — прежняя клиника без PIN": [2, "Clinica Unu", False, 1],
    "вернулись на то же место списка": [340, 55],
    "кнопка на экране — то же; копия дальше живёт": ["Clinica Unu", True, 0],
    "визит пришёл, пока стоял PIN, — виден после возврата, не раньше": [False, True],
    "«Назад» сразу за шестой цифрой — прежняя клиника, а не вечное ожидание": [False, "Clinica Unu", True, 1],
    "верный PIN ещё считался, а человек ушёл: чужая клиника не открылась и ничего не нарисовала": ["Clinica Unu", "Clinica Unu", False, 1],
    "сеть пропала на чужом PIN: стрелка ведёт в прежнюю клинику": [True, ["Clinica Unu", True, False, False, 1]],
    "кнопка «назад» телефона — туда же": ["Clinica Unu", True, False, False, 1],
    "сеть вернулась — брошенный вход молчит": [["Clinica Unu", True, False, False, 1], 0, 0],
    "без сети до самого PIN: стрелка есть и ведёт туда же": [[True, True], ["Clinica Unu", True, False, False, 1]],
    "пять неверных без сети: стрелка есть и ведёт туда же": [True, ["Clinica Unu", True, False, False, 1]],
    "одна клиника: на экране без сети стрелки нет, возвращаться некуда": [False, False],
    "поручение дописалось, пока открыт список: листа без «Назад» не остаётся": [True, False, "Clinica Unu", 1],
    "поручение дописалось под PIN: «Назад» ведёт в прежнюю клинику": [True, True, "Clinica Unu", False],
    "искали пациента и передумали — вопроса нет": True,
    "права сменились, пока стоял PIN: PIN на месте, экран новый после возврата": [True, False, "Clinica Unu", True],
    "форма открыта и не тронута — вопроса нет": True,
    "набрано — сперва вопрос, PIN не спрошен": [True, True, False],
    "«Rămâi aici» — форма цела": [False, "Proba Schimb", 1],
    "«Назад» на вопросе — тоже остались": [False, "Proba Schimb"],
    "«Treci» ведёт к PIN; с PIN вернулись — форма цела": [True, "Proba Schimb"],
    "в другой клинике ни набранного, ни вопроса о нём": [False, False, 0],
    "там не набирали — вопроса нет": True,
    "начатая запись лежит на другой вкладке — вопрос есть; после «Treci» её нет нигде": [[True, False], False, False],
    "заметка и перенос названы своими словами": [True, True],
    "заметку сохранили — вопроса нет": [False, True],
    "без сети: другую не открыть, сказано почему, прежняя на месте": [True, True, "Clinica Unu", False, 1],
    "ушли с неотправленным: лист другой клиники это говорит, само оно не ушло": [True, 0],
    "открыли снова — поручение ушло": True,
    "пять минут на PIN другой — прежняя заперта, «Назад» в неё не ведёт": [True, "", False],
    "запертую не опрашивают": 0,
    "PIN другой после замка открывает её": ["Clinica Doi", 0],
    "вернулись вовремя — открыта, но касания на чужом PIN срока не прибавили": [["Clinica Unu", True], [True, "", False, 0]],
    "срок вышел под чужим PIN: «назад» телефона — на PIN прежней, а не в её день": [True, "", False, 0],
    "то же стрелкой": [True, "", False, 0],
    "замок уже сработал: стрелка с чужого PIN — на PIN прежней": [True, [True, "", False, 0]],
    "другую отключили: стёрта она одна, сказано о ней": [["Clinica Unu"], True, True],
    "филиалы с одним именем различимы по телефону": [[True, False], [False, True]],
    "позвонили в одной — вторая с тем же именем открывает свой сегодняшний день": [True, 0],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}


def suite_move(res: Result) -> None:
    """Из клиники в клинику: чужой PIN, начатая запись, неотправленное, замок."""
    if res.ok("якорь: мир экранов нашёлся", "async function clin(" in _MOVE_RUN and "process.stdout.write" in _MOVE_RUN and 'S["запись"]' not in _MOVE_RUN):
        _play(res, _MOVE_RUN, _MOVE_WANT, "переход")


# Начатая запись и другие вкладки: введённое живёт в памяти открытого приложения.
_DRAFT_RUN = _MOVE_RUN.partition('S["одна клиника"] = ')[0] + r"""
const change = (e, type) => document.querySelector("main.sc").fire(type, { type, target: e }), hour = async (h1) => { await press(h1); const b = document.createElement("button"); b.closest = (q) => (q === "button" ? b : null); change(b, "click"); };
const gol = () => !input1(W["N2/8"]) && !text().includes("Consultație") && !document.querySelector(".jos")?.kids.length, on1 = () => [...app().walk()].filter((e) => e.tag === "button" && e.a["aria-pressed"] === "true").map((e) => e.a["data-zi"] || clean(e));
const stare = () => [input1(W["N2/8"]) ? input(W["N2/8"]).value : null, input1(W["N2/4"]) ? input(W["N2/4"]).value : null, on1(), document.querySelector("textarea")?.value ?? null], send = () => press(W.N7.split(" · ")[0] + " · ");
const full = async (nume = "Proba Cioarna", la = "10:00", zi = MAI) => { await tab("Z1/3"); if (!input1(W["N2/8"])) await press(W.F6); put(W["N2/8"], nume); put(W["N2/4"], "060000078"); await press("Dr. Ana"); await press("Consultație"); await day(zi); await hour(la); const a = await until(() => document.querySelector("textarea")); a.value = "durere mare"; change(a, "input"); await calm(); };
const PLIN = ["Proba Cioarna", "060000078", ["Dr. Ana Exemplu", "Consultație", MAI, "10:00"], "durere mare"], inel1 = (e) => (e.a["aria-label"] || "").startsWith(W.N1 + ", ");

S["вкладки"] = async () => {
  const c = await clin(); await full(); const was = stare(), got = []; for (const k of ["Z1/2", "Z1", "Z1/4"]) { await tab(k); await calm(); await tab("Z1/3"); await calm(); got.push(JSON.stringify(stare()) === JSON.stringify(was)); }
  await beat(); await tab("Z1"); await calm(); out["имя, номер, врач, услуга, день, час и заметка на месте после каждой вкладки"] = [was, got]; out["на диск и на сервер введённое не попало"] = [["Proba Cioarna", "060000078", "durere mare"].map((x) => idb.text().includes(x) || JSON.stringify(N.log).includes(x)), sentN(c), c.n?.rows.size || 0];
  await tab("Z1/3"); await calm(); await send(); const b = await one(c, 1); out["уходит то, что ввели"] = [b.ob, b.nou];
};
S["форму только открыли"] = async () => { await clin(); await tab("Z1/3"); await calm(); await tab("Z1"); await calm(); await tab("Z1/3"); await calm(); out["ничего не ввели — и хранить нечего"] = gol(); };
S["замок"] = async () => {
  const c = await clin(); await full(); await tab("Z1/4"); await press(W["M1/6"]); await typed("402917"); await calm(); await tab("Z1/3"); await calm(); const a = gol(); await full(); await idleFor(300001); await typed("402917"); await calm(); await tab("Z1/3"); await calm(); const b = gol(); out["замок рукой и по времени: после PIN форма пустая"] = [a, b];
  await full(); await tab("Z1"); open(); await typed("402917"); browser(); await calm(); await tab("Z1/3"); await calm(); out["страницу закрыли — форма пустая"] = [gol(), sentN(c)];
};
/** Сессию страница наружу не отдаёт: ловим её на записи `arg`, которого нет в начальном наборе полей. */
const prinde = () => { const x = { s: null }; Object.defineProperty(Object.prototype, "arg", { configurable: true, set(v) { x.s = this; Object.defineProperty(this, "arg", { value: v, writable: true, enumerable: true, configurable: true }); } }); return x; };
const cauta = async (nume) => { await tab("Z1/2"); const i = await until(() => document.getElementById("cauta")); i.value = nume; i.fire("input"); await calm(); await press(W["F6/2"].replace("{nume}", nume)); await calm(); };
S["имя из поиска после замка"] = async () => {
  const x = prinde(); await clin(); await cauta("Proba Secret"); const s = x.s, are = () => [s.stack, s.arg, s.cautat].map((v) => JSON.stringify(v ?? null).includes("Proba Secret")), inainte = are(); await tab("Z1/2"); await calm(); inainte.push(document.getElementById("cauta").value); await press("Proba Secret").catch(() => press(W["F6/2"].replace("{nume}", "Proba Secret"))); await calm();
  await idleFor(5 * 60000 + 1); await until(() => document.querySelector("div.pad"), "PIN"); delete Object.prototype.arg; out["имя из поиска: замок стёр его из экранов, из формы и из поиска"] = [inainte, are()];
  await typed("402917"); await calm(); await tab("Z1/2"); const i = await until(() => document.getElementById("cauta")); out["после PIN поиск пуст, а вкладки работают"] = [i.value, !!document.querySelector(".tabs")];
};
S["отправили"] = async () => {
  const c = await clin(); await full(); await tab("Z1/2"); await calm(); await tab("Z1/3"); await calm(); await send(); await one(c, 1); await calm(); await tab("Z1"); await calm(); await tab("Z1/3"); await calm(); out["отправили — форма пустая, запись одна"] = [gol(), has(W.N7.split(" · ")[0] + " · "), sentN(c)];
  await full("Proba Doi", "12:00"); let go; N.tine = new Promise((r) => { go = r; }); find(W.N7.split(" · ")[0] + " · ").fire("click"); await calm(); await tab("Z1/2"); await calm(); await tab("Z1/3"); await calm(); const seen = stare()[0]; await hour("11:00"); const b2 = !!find(W.N7.split(" · ")[0] + " · "); await send(); await calm(); N.tine = null; go(); await arrived(c, 2); await beat(); await tab("Z1"); await calm(); await tab("Z1/3"); await calm(); out["ушли, пока запись ложилась, вернулись и нажали снова — запись одна, форма пустая"] = [seen, b2, sentN(c), gol()];
  await full("Proba Trei", "14:00"); N.tine = new Promise((r) => { go = r; }); await send(); await calm(); await tab("Z1/2"); await calm(); N.tine = null; go(); await arrived(c, 3); await calm(); await tab("Z1/3"); await calm(); out["запись легла, пока были на другой вкладке, — форма пустая"] = [sentN(c), gol()];
};
S["час"] = async () => {
  const c = await clin(); await full(); await tab("Z1/2"); c.zi("ana", MAI, [VIZ(9, 600, { p: { id: 9, c: "9f3a11c9", n: "Alt Om" } })]); c.pulses(); await beat(); await tab("Z1/3"); await calm(); const list = [...document.querySelector(".os").walk()].filter((e) => e.tag === "button").map(clean);
  out["час заняли: его нет, соседний сам не выбран, отправить нечего, прочее на месте"] = [list.includes("10:00"), list.includes("10:15") || list.includes("10:30"), stare().slice(0, 3), has(W.N7.split(" · ")[0] + " · ")];
};
S["час короткого визита"] = async () => {
  const c = await clin(); await full(); const sel = document.querySelector("select"); sel.value = "10"; sel.fire("change", { target: sel }); await calm(); await hour("10:00"); await calm(); const was = stare()[2].at(-1); await tab("Z1/2"); c.zi("ana", MAI, [VIZ(9, 600, { d: 10, p: { id: 9, c: "9f3a11c9", n: "Alt Om" } })]); c.pulses(); await beat(); await tab("Z1/3"); await calm();
  out["короткий визит: час заняли, до соседнего десять минут — сам он не выбран"] = [was, !!find("10:10"), on1().some((x) => /^\d\d:\d\d$/.test(x)), has(W.N7.split(" · ")[0] + " · ")];
};
S["день ещё читается"] = async () => {
  const c = await clin(); await full(); await tab("Z1/2"); c.zi("ana", MAI, [VIZ(9, 600, { p: { id: 9, c: "9f3a11c9", n: "Alt Om" } })]); c.pulses(); await beat(); let go; N.ce = "decrypt"; N.tine = new Promise((r) => { go = r; }); await tab("Z1/3"); await idle(20); const early = [has(W.N7.split(" · ")[0] + " · "), stare()[0]]; N.tine = N.ce = null; go(); await calm(); out["пока день читается, прежний час отправить нельзя"] = [early, has(W.N7.split(" · ")[0] + " · "), sentN(c)];
};
S["«Programare nouă»"] = async () => {
  const c = await clin(); await full(); await tab("Z1"); await calm(); await (await until(() => [...app().walk()].find((e) => e.a["data-zi"] === MAI), "завтра")).fire("click"); await calm(); await (await until(() => [...app().walk()].find(inel1), "окно дня")).fire("click"); await calm();
  await press(W.F6); put(W["N2/8"], "Proba Doi"); put(W["N2/4"], "060000055"); if (has("Dr. Ana")) await press("Dr. Ana"); await press("Consultație"); await day(MAI); await hour("11:00"); await send(); await one(c, 1); await press(W["S32/2"]); await calm(); const noua = [!!input1(W["N2/8"]), text().includes("Proba Cioarna")]; await tab("Z1/3"); await calm(); out["«Programare nouă» — форма новая, а начатая ждёт на вкладке"] = [noua, JSON.stringify(stare()) === JSON.stringify(PLIN)];
};
S["час прошёл"] = async () => {
  await clin(); const now = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Chisinau", hour: "2-digit", hourCycle: "h23" }).format(new Date(Date.now()))); ahead += (32 - now) * 3600000 - (now < 8 ? 24 * 3600000 : 0); await beat(); const zi = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Chisinau" }).format(new Date(Date.now()));
  await full("Proba Tarziu", "10:00", zi); const was = stare()[2]; await tab("Z1/2"); await calm(); ahead += 3 * 3600000; await tab("Z1/3"); await calm(); out["час прошёл: его больше нет и отправить нечего"] = [was.at(-1), on1().includes("10:00"), has(W.N7.split(" · ")[0] + " · "), stare()[0]];
  await full("Proba Tarziu", "14:00", zi); await tab("Z1/2"); await calm(); ahead += 24 * 3600000; await tab("Z1/3"); await calm(); out["прошёл весь день: стоит сегодняшний, часа нет"] = [on1().includes(zi), on1().some((x) => /^\d\d:\d\d$/.test(x)), stare()[0]];
};
S["из дня и из поиска"] = async () => {
  const c = await clin(); await full(); await tab("Z1"); await calm(); await (await until(() => [...app().walk()].find((e) => e.a["data-zi"] === MAI), "завтра")).fire("click"); await calm(); const g = await until(() => [...app().walk()].find(inel1), "окно дня"); await g.fire("click"); await calm();
  const dinZi = [input1(W["N2/8"]) ? "форма прежняя" : "новая", document.querySelector("textarea")?.value ?? null]; await tab("Z1/2"); await calm(); await tab("Z1/3"); await calm(); out["с часа дня — форма новая, а начатая ждёт на своей вкладке"] = [dinZi, JSON.stringify(stare()) === JSON.stringify(PLIN)];
  await tab("Z1/2"); const i = await until(() => document.getElementById("cauta")); i.value = "Zoe Noua"; i.fire("input"); await calm(); await press("Zoe Noua").catch(() => press(W["F6/2"].split("{")[0])); await calm(); const noua = input(W["N2/8"]).value; put(W["N2/4"], "060000055"); await calm(); await tab("Z1"); await calm(); await tab("Z1/3"); await calm(); const intai = stare().slice(0, 2);
  await press("Dr. Ana"); await press("Consultație"); await day(MAI); await hour("11:00"); await send(); await one(c, 1); await calm(); await tab("Z1/3"); await calm(); out["из поиска — новый пациент; начаты две — ни одна не пропала: сперва последняя, после отправки прежняя"] = [noua, intai, JSON.stringify(stare()) === JSON.stringify(PLIN)];
};
S["день словом"] = async () => { for (const k of Object.keys(out)) out[k] = JSON.parse(JSON.stringify(out[k]).replaceAll(MAI, "MÂINE")); };
""" + _TAIL

_DRAFT_WANT = {
    "имя из поиска: замок стёр его из экранов, из формы и из поиска": [[True, True, True, "Proba Secret"], [False] * 3],
    "после PIN поиск пуст, а вкладки работают": ["", True],
    "имя, номер, врач, услуга, день, час и заметка на месте после каждой вкладки": [["Proba Cioarna", "060000078", ["Dr. Ana Exemplu", "Consultație", "MÂINE", "10:00"], "durere mare"], [True] * 3],
    "на диск и на сервер введённое не попало": [[False] * 3, 0, 0],
    "уходит то, что ввели": [{"nou_pac": {"nume": "Proba Cioarna", "tel": "+37360000078"}}, {"la": "MÂINET10:00", "med": "ana", "serv": "consult", "dur": 30, "nota": "durere mare", "sms": True}],
    "ничего не ввели — и хранить нечего": True,
    "замок рукой и по времени: после PIN форма пустая": [True, True],
    "страницу закрыли — форма пустая": [True, 0],
    "отправили — форма пустая, запись одна": [True, False, 1],
    "ушли, пока запись ложилась, вернулись и нажали снова — запись одна, форма пустая": ["Proba Doi", True, 2, True],
    "запись легла, пока были на другой вкладке, — форма пустая": [3, True],
    "час заняли: его нет, соседний сам не выбран, отправить нечего, прочее на месте": [False, True, ["Proba Cioarna", "060000078", ["Dr. Ana Exemplu", "Consultație", "MÂINE"]], False],
    "короткий визит: час заняли, до соседнего десять минут — сам он не выбран": ["10:00", True, False, False],
    "пока день читается, прежний час отправить нельзя": [[False, "Proba Cioarna"], False, 0],
    "«Programare nouă» — форма новая, а начатая ждёт на вкладке": [[False, False], True],
    "час прошёл: его больше нет и отправить нечего": ["10:00", False, False, "Proba Tarziu"],
    "прошёл весь день: стоит сегодняшний, часа нет": [False, False, "Proba Tarziu"],
    "с часа дня — форма новая, а начатая ждёт на своей вкладке": [["новая", ""], True],
    "из поиска — новый пациент; начаты две — ни одна не пропала: сперва последняя, после отправки прежняя": ["Zoe Noua", ["Zoe Noua", "060000055"], True],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}


def suite_draft(res: Result) -> None:
    """Начатая запись переживает смену вкладки и не переживает замок, клинику и страницу."""
    if res.ok("якорь: мир экранов нашёлся", "const form = async" in _DRAFT_RUN and "process.stdout.write" in _DRAFT_RUN and 'S["одна клиника"]' not in _DRAFT_RUN):
        _play(res, _DRAFT_RUN, _DRAFT_WANT, "черновик")



SUITES = [
    ("Поручения с телефона: свободные часы как у программы", suite_free),
    ("Поручения с телефона: очередь в node", suite_queue),
    ("Поручения с телефона: слова экранов", suite_words),
    ("Поручения с телефона: экраны в приложении", suite_screens),
    ("Поручения с телефона: переход между клиниками", suite_move),
    ("Поручения с телефона: начатая запись ждёт на своей вкладке", suite_draft),
]
