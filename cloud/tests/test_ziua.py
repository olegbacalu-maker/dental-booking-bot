"""День на телефоне: три вида, директор и карточка визита — `zi.js` исполнен в node на образце карточек."""
import json
import re
import sys

from harness import CLOUD, Result

sys.path.insert(0, str(CLOUD))
from app import tel_page, tel_text  # noqa: E402
from test_patient import _node  # noqa: E402
from test_telpage import _APP_RUN, _DOM, _files, _src  # noqa: E402

# четверг 14.01.2027, 10:20 по Кишинёву: врач, начало, минуты, имя, услуга, состояние, звонок
_DAY = [
    ("ana", 540, 45, "Maria Model", "Tratament carie", "done", ""), ("ana", 600, 60, "Ion Schiță", "Tratament canal", "arrived", ""),
    ("ana", 720, 30, "Vera Probă", "Consultație", "confirmed", "ok"), ("ana", 840, 60, "Pavel Machetă", "Coroană, probă", "confirmed", ""),
    ("ana", 900, 45, "Lidia Exemplu", "Tratament carie", "confirmed", ""),
    ("ion", 480, 30, "Corina Machetă", "Consultație", "done", ""), ("ion", 510, 45, "Gabriel Schiță", "Tratament carie", "noshow", ""),
    ("ion", 555, 45, "Tudor Model", "Tratament carie", "done", ""), ("ion", 600, 45, "Elena Probă", "Extracție", "arrived", ""),
    ("ion", 660, 60, "Radu Schiță", "Coroană, probă", "confirmed", "ok"), ("ion", 720, 45, "Nicolae Exemplu", "Tratament canal", "confirmed", ""),
    ("ion", 840, 30, "Sergiu Model", "Control", "confirmed", "noanswer"), ("ion", 870, 75, "Alina Schiță", "Proteză", "confirmed", ""),
    ("ion", 960, 45, "Petru Model", "Tratament carie", "confirmed", "cant"),
    ("vera", 480, 30, "Bianca Model", "Consultație", "done", ""), ("vera", 510, 30, "Liviu Machetă", "Control", "done", ""),
    ("vera", 540, 30, "Felicia Exemplu", "Consultație", "done", ""), ("vera", 570, 45, "Oleg Machetă", "Igienizare", "noshow", ""),
    ("vera", 645, 30, "Sanda Exemplu", "Consultație", "waiting", ""), ("vera", 720, 45, "Cristina Model", "Tratament carie", "confirmed", ""),
    ("vera", 840, 60, "Andrei Probă", "Tratament canal", "confirmed", ""), ("vera", 900, 30, "Emil Machetă", "Control", "confirmed", ""),
]

_RUN = r"""
import { dom, idle } from "./dom.mjs";
import { readFileSync } from "node:fs";
process.env.TZ = "America/New_York";
const page = JSON.parse(readFileSync("page.json", "utf8")), T = page.t, out = {}, timers = new Map();
let tn = 0, at = Date.parse("2027-01-14T08:20:00Z");
// часы стенда — и у голого `new Date()`: по настоящим сценарий ночью обрывался бы раньше своей проверки
globalThis.Date = class extends Date { constructor(...a) { super(...(a.length ? a : [at])); } static now() { return at; } };
globalThis.setTimeout = (f, ms) => { timers.set(++tn, [f, ms]); return tn; }; globalThis.clearTimeout = (id) => timers.delete(id);
globalThis.setInterval = (f) => { timers.set(++tn, [f, "tick"]); return tn; }; globalThis.clearInterval = (id) => timers.delete(id);
Object.defineProperty(globalThis, "navigator", { value: { onLine: true, userAgent: "Android" }, configurable: true });
dom({ ui: "./tel-ui.mjs", seal: "./real.mjs", inel: "./inel.mjs", porunci: "./porunci.mjs", liber: "./liber.mjs", luna: "./luna.mjs", zi: "./zi.mjs", fisa: "./fisa.mjs", cauta: "./cauta.mjs" });
const { El } = await import("./dom.mjs");
Object.assign(El.prototype, { offsetTop: 0, clientHeight: 0, replaceWith(x) { const p = this.parentElement; x.parentElement = p; p.kids[p.kids.indexOf(this)] = x; } });
const ui = await import("./tel-ui.mjs"), zi = await import("./zi.mjs"), scrie = await import("./scrie.mjs");
const FARA = { lista: () => [], inZi: () => ({ noi: [], semne: () => [] }), deschise: () => 0 };
const run = (kind) => { for (const [id, [f, ms]] of [...timers]) if ((ms === "tick") === (kind === "tick")) { if (ms !== "tick") timers.delete(id); f(); } };
const flush = async () => { await idle(8); run("soon"); await idle(4); };
const clean = (s) => s.replace(/\u2060/g, "").replace(/\s+/g, " ").trim();

const DAY = "2027-01-14", AZI = [[480, 780], [840, 1140]], week = [AZI, AZI, AZI, AZI, AZI, [[540, 780]], []];
const CLIN = { nume: "Clinica de Probă", valuta: "MDL", fus: "Europe/Chisinau", prefix: "373", cab: [{ id: "c1", nume: "Cabinet 1" }],
  med: [["ana", "Dr. Ana Exemplu", "A. Exemplu"], ["ion", "Dr. Ion Model", "I. Model"], ["vera", "Dr. Vera Schiță", "V. Schiță"]].map(([id, nume, scurt]) => ({ id, nume, scurt, activ: true, cab: ["c1"] })),
  orar: Object.fromEntries(["ana", "ion", "vera"].map((m) => [m, { s: week }])) };
const viz = (id, m, d, more = {}) => ({ id, c: "c" + id, m, d, sn: "Consultație", st: "confirmed", cab: "c1", p: { id: 100 + id, c: "p" + id, n: "Pacient P" + id, t: "+3736000" + String(id).padStart(4, "0") }, ...more });
const model = () => { const o = {}; page.day.forEach(([m, a, d, n, sn, st, r], i) => { (o[m] ||= []).push(viz(i + 1, a, d, { sn, st, p: { id: 101 + i, c: "p" + i, n, t: "+3736000" + String(i).padStart(4, "0") }, ...(r ? { ap: { r, at: Date.parse("2027-01-13T13:40:00Z"), ...(r === "cant" ? { v: "sms" } : {}) } } : {}) })); }); return o; };
const RECEPTIE = ["fise", "cont", "zi:ana", "zi:ion", "zi:vera"];

/** Экран на своём ctx. `src(vid, pr, med)` → {cod, body}. */
function scene({ drept = RECEPTIE, med = "", clinic = CLIN, days = { [DAY]: model() }, cards = {}, src = null, prefs = {}, arg = null, what = zi, find = () => {}, poate = false, sent = FARA, kasa = {} } = {}) {
  const s = { kasa, root: new El("main"), asked: [], went: [], heads: [], prefs, days, closed: false, drept, clinic };
  s.src = src || ((vid, pr, m) => { if (vid !== "zi") return cards[`${vid}|${pr}`] ? { cod: "", body: cards[`${vid}|${pr}`] } : { cod: "nu_e", body: null };
    const v = s.days[pr]?.[m]; return v ? { cod: "", body: { h: { n: s.n || 1 }, viz: v } } : { cod: "nu_e", body: null }; });
  s.ctx = { t: T, arg, find, sent, poate: () => poate, vorba: (x) => scrie.vorba(T, x), fapte: (...a) => scrie.fapte(...a), card: async (vid, pr, m = "") => { s.asked.push(`${vid}|${pr}|${m}`); const got = await s.src(vid, pr, m); if (s.closed) throw new Error("Closed"); return got; },
    bani: async (from, to) => { s.asked.push(`bani|${from}|${to}`); const got = []; for (let d = from; d <= to; d = ui.addDays(d, 1)) got.push([d, s.kasa && (d in s.kasa ? s.kasa[d] : 0)]); return got; },
    get me() { return { om: "o1", med, nume: med ? "Dr. Ana Exemplu" : "", drept: s.drept }; }, get clinic() { return s.clinic; }, today: () => ui.local(at, "Europe/Chisinau").zi,
    word: (cod, vid) => `${cod}!`, departe: (zi) => s.offline && zi > ui.addDays(s.ctx.today(), 30), peste: (off) => { s.over = off; return () => { s.over = null; }; }, head: (x) => { s.heads.push(x); }, go: (...a) => { s.went.push(a); }, back() {}, tine: (k, v) => { if (v !== undefined) s.prefs[k] = v; return s.prefs[k]; } };
  s.view = what.mount(s.root, s.ctx);
  s.text = () => clean(s.root.textContent);
  s.all = (sel) => s.root.querySelectorAll(sel);
  s.ids = () => [...new Set(s.all("button").concat(s.all("div")).map((e) => e.a["data-v"]).filter(Boolean))].sort();
  s.head = () => s.heads.at(-1);
  s.press = async (word, inHead = false) => { const from = inHead ? s.head().right.flatMap((e) => e.querySelectorAll("button")) : s.all("button"), b = from.find((e) => clean(e.textContent) === word || e.a["aria-label"] === word); if (!b) throw new Error("нет кнопки " + word + " в: " + s.text()); await b.fire("click"); await flush(); };
  s.look = (word) => s.press(word, true);
  s.doc = async (id) => { const sel = s.root.querySelector("select"); sel.value = id; await sel.fire("change"); await flush(); };
  s.off = () => { s.closed = true; s.view.close(); };
  return s;
}
const start = async (o) => { const s = scene(o); await flush(); return s; };
const folds = (s) => s.all("summary").map((e) => clean(e.textContent)), pills = (s) => s.all(".pl").map((e) => clean(e.textContent));

// ---------- один день, три вида ----------
{
  const s = await start(), full = Object.entries(s.days[DAY]).flatMap(([m, l]) => l.map((v) => `${m}.${v.id}`)).sort();
  out["список: прошлое и далёкое свёрнуты со своим счётом"] = folds(s);
  out["шапка: день клиники, три вида, открыт список"] = [s.head().title, s.head().sub, s.head().right[0].querySelectorAll("button").map((b) => [clean(b.textContent), b.a["aria-pressed"]])];
  out["в кабинете — первыми, дальше по времени"] = s.all(".rx").filter((e) => e.a["data-v"]).slice(8, 12).map((e) => clean(e.textContent));
  out["ближние окна — врач и минуты"] = s.all(".fr2")[0].kids.map((e) => clean(e.textContent));
  const list = s.ids(); await s.look("Medic");
  const by = {}, seen = [];
  for (const m of ["ana", "ion", "vera"]) { await s.doc(m); by[m] = [s.ids().length, clean(s.root.querySelector(".dsw").querySelector(".m").querySelectorAll("small")[0].textContent)]; seen.push(...s.ids()); }
  await s.look("Grilă"); const grid = s.ids();
  out["три вида — один набор визитов"] = [full.length, list.join() === full.join(), seen.sort().join() === full.join(), grid.join() === full.join()];
  out["«Medic»: счёт у каждого врача"] = by;
  out["длинное окно — часами"] = [59, 60, 61, 120, 195, 300].map((n) => zi.liber(T, n));
  out["сетка: «сейчас» — минута клиники, а не пояса телефона"] = [clean(s.root.querySelector("em")?.textContent || ""), s.root.querySelector("em")?.style.top];
  out["сетка: час под «сейчас» не просвечивает, в узком окне слова нет"] = [s.root.querySelector(".hh").querySelectorAll("span").slice(0, 4).map((e) => clean(e.textContent)), s.all(".gl").map((e) => [parseInt(e.style.height, 10) >= 18, clean(e.textContent)].join()).filter((x, i, l) => l.indexOf(x) === i).sort()];
  out["сетка: место и высота визита"] = (() => { const e = s.all(".gv").find((x) => x.a["aria-label"].includes("Alina")); return [e.style.top, e.style.height, clean(e.textContent), e.a["aria-label"]]; })();
  out["вид запомнен"] = s.prefs.vedere; s.off();
  const again = await start({ prefs: { vedere: "grila" } }); out["открыли снова — тот же вид"] = [again.all(".grila").length, clean(again.head().right[0].querySelectorAll("button").find((b) => b.a["aria-pressed"] === "true").textContent)]; again.off();
}
// ---------- правила ----------
out["«Întârzie» с пятой минуты, только сегодня и только у ждущего записи"] = [[620, 4], [620, 5], [620, 60]].map(([n, k]) => zi.late(viz(1, n - k, 30), n)).concat(
  [zi.late(viz(1, 500, 30), null), zi.late(viz(1, 500, 30, { st: "waiting" }), 620), zi.late(viz(1, 500, 30, { tip: "rez" }), 620), zi.late(viz(1, 500, 30, { ap: { r: "ok" } }), 620)]);
{ const s = await start({ days: { [DAY]: { ana: [viz(1, 616, 30), viz(2, 615, 30)] }, "2027-01-15": { ana: [viz(3, 480, 30)] } } }); const now = pills(s); await s.press("vineri 15 ian."); out["плашка «Întârzie»: сегодня с пяти минут, завтра её нет"] = [now, pills(s), s.ids()];
  s.off(); }
out["часы врача: исключение главнее недели, прошлое не знаем"] = [zi.hours({ s: week, ex: { "2027-01-18": [] } }, "2027-01-18", DAY), zi.hours({ s: week }, "2027-01-17", DAY), zi.hours({ s: week }, "2027-01-16", DAY), zi.hours({ s: week }, "2027-01-13", DAY), zi.hours(undefined, DAY, DAY)];
out["окна: обед режет, законченный час занят не держит, короче четверти часа — не окно"] = zi.free([viz(1, 480, 60), viz(2, 550, 230), viz(3, 840, 60, { st: "cancelled" }), viz(4, 900, 60, { st: "noshow" }), viz(5, 1000, 60)], AZI, ["c1"]);
out["окна: второй кабинет свободен — врач свободен; бронь держит оба; Control не держит"] = [zi.free([viz(1, 480, 300)], [[480, 780]], ["c1", "c2"]), zi.free([viz(1, 480, 300, { tip: "rez" })], [[480, 780]], ["c1", "c2"]), zi.free([viz(1, 480, 300, { cab: "~control" })], [[480, 780]], ["c1"])];
out["окна сегодня — не раньше «сейчас»"] = zi.free([], [[480, 780]], ["c1"], 620);
{ const v = [viz(1, 600, 60), viz(2, 610, 30), viz(3, 640, 30), viz(4, 660, 15), viz(5, 675, 15), viz(6, 720, 30)], l = zi.lanes(v); out["сетка: наложившиеся рядом, ни один не закрыт"] = v.map((x) => l.get(x)); }
{ const s = await start({ prefs: { vedere: "grila" }, days: { [DAY]: { ana: [viz(1, 600, 60), viz(2, 600, 60)] } } }); out["сетка: два визита в один час — две половины колонки"] = s.all(".gv").map((e) => [e.style.left, e.style.right]); s.off(); }
// ---------- права ----------
{
  const s = await start({ drept: ["fise", "zi:ana"], med: "ana" });
  out["врач видит только себя: чужого дня не спрашивали, переключателя нет"] = [s.head().title, s.head().sub, s.head().right.length, [...new Set(s.asked.map((x) => x.split("|")[2]))], s.all(".flt").length, s.all(".dsw").length, s.ids().length];
  s.off(); const two = await start({ drept: ["fise", "zi:ana"], med: "ana", prefs: { vedere: "grila" } }); out["врачу сетка не откроется, даже если её запомнили"] = two.all(".grila").length; two.off();
  const one = await start({ drept: ["fise", "cont", "zi:ion"] }); out["клиника с одним врачом: видов нет"] = [one.head().title, one.head().right.length, one.all(".flt").length, one.all(".dsw").length]; one.off();
  const DIR = [...RECEPTIE, "bani"], kasa = { [DAY]: 8450, "2027-01-11": 1000, "2027-01-10": 500, "2027-01-01": 2000 }, casa = (x) => { const b = x.root.querySelector(".bn"); return b && [clean(b.querySelector("h2").textContent), ...b.querySelector(".c3").kids.map((e) => clean(e.textContent)), ...b.querySelectorAll("p").map((e) => clean(e.textContent))]; };
  const d = await start({ drept: DIR, kasa }), tiles = (x) => x.root.querySelector(".tls")?.kids.map((e) => clean(e.textContent)) ?? null;
  out["директор: цифры дня и чем занят каждый врач"] = [tiles(d), d.all(".dc").map((e) => clean(e.textContent))]; out["деньги: сегодня, с понедельника, с первого числа"] = [casa(d), d.asked.filter((x) => x.startsWith("bani"))];
  d.kasa = { ...kasa, "2027-01-13": 50 }; d.view.update([{ vid: "bani", pr: "2027-01-13", name: "bani" }]); await flush(); const more = casa(d)[2]; d.kasa = { ...kasa, "2027-01-12": 60 }; d.view.update([]); await flush(); out["оплату внесли — суммы новые, и от карточки, и от одного пульса"] = [more, casa(d)[2]]; d.off();
  const r = await start({ kasa }), dr = await start({ kasa, drept: ["fise", "zi:ana"], med: "ana" }); out["регистратуре кассы нет, её и не спрашивали"] = [r, dr].flatMap((x) => [tiles(x), casa(x), x.asked.some((q) => q.startsWith("bani"))]); r.off(); dr.off();
  const part = await start({ drept: DIR, kasa: null, src: (vid, pr, m) => (m === "ion" ? { cod: "neprimit", body: null } : { cod: "", body: { viz: model()[m] } }) }); out["не всё пришло — прочерк, а не неверная сумма"] = [tiles(part), casa(part)]; part.off();
  const gap = async (...lipsa) => { const x = await start({ drept: DIR, kasa: { ...kasa, ...Object.fromEntries(lipsa.map((k) => [k, null])) } }), got = casa(x).slice(1); x.off(); return got; };
  out["дня нет на телефоне: сумма не выдана за полную, дни сосчитаны"] = [await gap("2027-01-05"), await gap("2027-01-12"), await gap("2027-01-12", "2027-01-05", "2027-01-06"), await gap(DAY)];
  const minus = await start({ drept: DIR, kasa: { [DAY]: -1500, "2027-01-02": 1234567 } }); out["вернули больше, чем взяли; семь цифр в месяце"] = casa(minus).slice(1); minus.off();
  const an = (n) => (d) => [d, n]; out["первое число: неделя началась в прошлом месяце и больше месяца"] = zi.perioade(["2027-03-28", "2027-03-29", "2027-03-30", "2027-03-31", "2027-04-01"].map(an(10)), "2027-04-01");
  const nul = await start({ drept: DIR, days: { [DAY]: { ana: [viz(1, 700, 30)] } } }); out["одна: форма слова, касса без оплат — ноль"] = [tiles(nul), casa(nul)]; nul.off();
}
// ---------- слова о пустом дне ----------
{
  const say = async (src, more = {}) => { const s = await start({ src, ...more }), x = clean(s.root.querySelector(".ziua").kids.filter((e) => !["flt", "loc"].includes(e.a.class) && e.a.class !== "fr2").map((e) => e.textContent).join(" | ")); s.off(); return x; };
  const cod = (c) => () => ({ cod: c, body: null });
  out["пусто, не прислано, не на телефоне, слишком давно — четыре разных слова"] = [await say(cod("nu_e")), await say(cod("neprimit")), await say(cod("lipsa")), await say(cod("departe"))];
  out["не ответил один врач — назван он, «записей нет» не говорим"] = await say((v, p, m) => ({ cod: m === "ion" ? "neprimit" : "nu_e", body: null }));
  out["старая карточка: и день, и слово"] = await say((v, p, m) => (m === "ana" ? { cod: "neprimit", body: { viz: [viz(1, 700, 30)] } } : { cod: "nu_e", body: null }));
  { const s = await start({ src: cod("neprimit") }); out["день не приехал — свободных окон не обещаем"] = s.all(".fr2").length; s.off(); }
  const shut = { ...CLIN, orar: Object.fromEntries(["ana", "ion", "vera"].map((m) => [m, { s: week, ex: { [DAY]: [] } }])) };
  out["никто не работает; не работает сам врач"] = [await say(cod("nu_e"), { clinic: shut }), await say(cod("nu_e"), { clinic: shut, drept: ["fise", "zi:ana"], med: "ana" })];
  let free1; const slow = await start({ src: (v, p, m) => (m === "ion" ? new Promise((ok) => { free1 = ok; }) : { cod: "nu_e", body: null }) }), wait = slow.text().includes(T.D4); free1({ cod: "nu_e", body: null }); await flush(); out["пока отвечают не все — «записей нет» не сказано"] = [wait, slow.text().includes(T.D4)]; slow.off();
  const none = await start({ drept: [], clinic: null }); out["ключей ещё нет — экран цел"] = none.text().includes("undefined"); none.off();
}
// ---------- отменённые, заметки, брони ----------
{
  const s = await start({ days: { [DAY]: { ana: [viz(1, 700, 30), viz(2, 700, 30, { st: "cancelled" }), viz(3, 740, 20, { tip: "nota", p: undefined, nota: "Sună laboratorul" }), viz(4, 840, 30, { tip: "rez", p: undefined }), viz(5, 900, 30, { st: "nou_cod" })] } } }), got = {};
  for (const [w, k] of [["Listă", "lista"], ["Medic", "medic"], ["Grilă", "grila"]]) { await s.look(w); got[k] = [s.ids().join(), folds(s).join(), s.text().includes("Notiță"), s.text().includes("Rezervat"), /nou_cod|undefined|false|NaN|null/.test(s.text())]; }
  out["отменённый, заметка и бронь видны во всех видах, кода программы нет"] = got; await s.look("Medic"); out["в счёт визитов они не идут"] = clean(s.root.querySelector(".dsw").querySelector(".m").querySelectorAll("small")[0].textContent); s.off();
}
// ---------- жизнь экрана ----------
{
  const s = await start(), before = s.asked.length; s.view.update([{ name: "zi:ion", vid: "zi", pr: "2027-01-20" }, { name: "fise", vid: "fisa", pr: "7" }]); await flush(); const dayOf = () => s.asked.slice(before).filter((x) => x.includes(DAY)), other = dayOf().length;
  s.days[DAY].ion.push(viz(77, 1000, 30)); s.n = 2; s.view.update([{ name: "zi:ion", vid: "zi", pr: DAY }]); await flush(); out["пришла карточка дня — перечитан только её врач"] = [other, dayOf(), s.ids().includes("ion.77")];
  s.clinic = { ...CLIN, med: CLIN.med.map((m) => (m.id === "ana" ? { ...m, scurt: "A. Nou" } : m)) }; s.view.update([{ name: "fise", vid: "clinica", pr: "" }]); out["сменился профиль — имена новые"] = s.text().includes("A. Nou"); s.off();
  const lags = []; const slow = await start({ src: (vid, pr, m) => (pr === DAY ? new Promise((ok) => { lags.push(() => ok({ cod: "", body: { viz: model()[m] } })); }) : { cod: "", body: { viz: [viz(50, 700, 30)] } }) });
  await slow.press("vineri 15 ian."); lags.forEach((f) => f()); await flush(); out["опоздавший ответ о прежнем дне нового не затирает"] = slow.ids(); slow.off();
  const t = await start({ days: { [DAY]: { ana: [viz(1, 620, 30)] } } }), p0 = pills(t); at += 5 * 60000; run("tick"); await flush(); out["прошло пять минут — «Întârzie» само"] = [p0, pills(t)]; at -= 5 * 60000; t.off();
  let cod = "lipsa"; const back = await start({ src: () => ({ cod, body: cod ? null : { viz: [viz(1, 700, 30)] } }) }); cod = ""; run("tick"); await flush(); out["сеть вернулась — день приехал сам"] = back.ids().length; back.off();
  const night = await start(); at += 14 * 3600000; run("tick"); await flush(); out["полночь: «сегодня» — новый день"] = [night.head().sub, night.asked.at(-1).split("|")[1]]; at -= 14 * 3600000; night.off();
  const shut = await start(), gone = shut.text(); shut.view.update([{ name: "zi:ana", vid: "zi", pr: DAY }]); shut.off(); await flush(); run("tick"); out["замок посреди чтения: ни ошибки, ни рисования, часов больше нет"] = [shut.text() === gone, [...timers.values()].filter(([, ms]) => ms === "tick").length];
}
{
  const find = () => {}, s = await start({ find }); await s.press("vineri 15 ian."); s.days["2027-01-15"] = { ion: [viz(9, 700, 30)] }; s.n = 3; s.view.update([{ name: "zi:ion", vid: "zi", pr: "2027-01-15" }]); await flush(); await s.all("button").find((b) => b.a["data-v"]).fire("click");
  out["нажали на визит — номер, отпечаток, день и врач"] = [...s.went]; s.off(); const b = await start({ days: s.days, find }); out["вернулись из визита — тот же день"] = [b.head().sub, b.ids()]; b.off();
  const c = await start({ find }), e = (await s.all("button").find((x) => x.a["data-v"]).fire("click"), await start()); out["открыли заново или после замка — сегодня"] = [c.head().sub, e.head().sub]; c.off(); e.off();
}
{
  const strip = (s) => s.all(".d").map((b) => b.a["data-zi"]), sundays = (s) => strip(s).filter((zi) => new Date(zi).getUTCDay() === 0), open = (o) => start({ days: {}, ...o });
  const s = await open(), d = strip(s); out["полоса: 31 день назад и 120 вперёд, недели по шесть дней"] = [d.includes("2026-12-14"), d.includes("2027-05-14"), sundays(s), d.length % 6, clean(s.all(".d")[0].textContent), s.all(".azi").map((b) => b.a["data-zi"])]; s.off();
  const orar = Object.fromEntries(["ana", "ion", "vera"].map((m) => [m, { s: week, ex: m === "ion" ? { "2027-01-24": [[540, 780]] } : {} }])), w = await open({ clinic: { ...CLIN, orar } }); out["воскресенье: клиника работает"] = sundays(w); w.off();
  const v = await open({ days: { "2027-01-17": { ion: [viz(1, 600, 30)] } } }); out["воскресенье: есть визит"] = sundays(v); v.off();
  const c = await open({ days: { "2027-01-17": { ion: [viz(1, 600, 30, { st: "cancelled" })] } } }); out["воскресенье: и отменённый визит виден"] = sundays(c); c.off();
  const l = await open({ src: (vid, pr) => ({ cod: pr === "2027-01-17" ? "lipsa" : "nu_e", body: null }) }); out["воскресенье: день есть, но не доехал — показан"] = sundays(l); l.off();
  at += 3 * 864e5; const today = await open(); out["воскресенье: сегодня"] = [sundays(today), today.head().sub]; today.off(); at -= 3 * 864e5;
}
// ---------- «Altă zi»: лист с месяцем ----------
{
  const luna = await import("./luna.mjs"), dlg = (s) => s.all("dialog")[0], cel = (s) => dlg(s).querySelectorAll("button").filter((b) => b.a["data-zi"]), by = (s, d) => cel(s).find((b) => b.a["data-zi"] === d), name = (s) => clean(dlg(s).querySelector("b").textContent), zile = (s) => s.all(".d").map((b) => b.a["data-zi"]);
  const s = await start({ days: { ...{ [DAY]: model() }, "2027-01-17": {} } }), title = () => clean(s.root.querySelector(".ur").querySelector("h2").textContent), open1 = async () => { await s.press("Altă zi"); return dlg(s); };
  const before = [title(), clean(s.root.querySelector(".alta").textContent), s.root.querySelector(".alta").querySelectorAll("svg").length]; await open1();
  out["лист: месяц словом, понедельник первым, шесть строк, фокус на выбранном дне"] = [before, name(s), dlg(s).querySelectorAll("th").map((e) => clean(e.textContent)), dlg(s).querySelectorAll("tr").length - 1, dlg(s).querySelectorAll("tr")[1].querySelectorAll("td").map((e) => clean(e.textContent)), document.activeElement.a["data-zi"], cel(s).filter((b) => b.a.tabindex === "0").length];
  out["лист: день чтецу — имя, месяц, закрыт ли; сегодня и выбранный названы"] = ["2027-01-14", "2027-01-17"].map((d) => [by(s, d).a["aria-label"], by(s, d).a["aria-disabled"] ?? null, by(s, d).a["aria-current"] ?? null, by(s, d).parentElement.a["aria-selected"]]);
  const go = async (w) => { let n = 0; for (;;) { const b = dlg(s).querySelectorAll("button").find((x) => x.a["aria-label"] === w); if (b.disabled || "disabled" in b.a && b.a.disabled !== false) return n; await b.fire("click"); if (++n > 30) return n; } };
  const back = await go("Luna precedentă"), first = cel(s)[0].a["data-zi"], focus = document.activeElement.a["data-zi"], ahead = await go("Luna următoare"), last = cel(s).at(-1).a["data-zi"];
  out["лист: назад 31 день, вперёд — то же число через год, остального не нажать"] = [back, first, focus, ahead, last, clean(dlg(s).querySelectorAll("td").find((e) => clean(e.textContent) === "15").textContent), !!by(s, "2028-01-15")];
  out["предел: 29 февраля — 28-е"] = ["2028-02-29", "2027-03-01"].map(luna.capat);
  const key = async (k) => { let stop = false; await document.activeElement.fire("keydown", { key: k, preventDefault() { stop = true; } }); return [document.activeElement.a["data-zi"], stop]; };
  await dlg(s).querySelectorAll("button").find((b) => b.a["aria-label"] === "Închide").fire("click"); const shut1 = !dlg(s) && !s.over; await open1();
  const seq = []; for (const k of ["ArrowUp", "Home", "End", "ArrowRight", "PageDown", "PageUp", "ArrowLeft", "Enter"]) seq.push(await key(k)); out["стрелки, края недели, месяцы; чужая клавиша — браузеру"] = [shut1, seq];
  for (let i = 0; i < 12; i++) await key("PageDown"); const stay = await key("ArrowDown"); await key("End"); out["край недели доводит до предела, стрелка за предел стоит на месте"] = [stay, document.activeElement.a["data-zi"], await key("ArrowRight")];
  s.over(); out["«Назад» телефона закрывает лист, экран на месте"] = [!!dlg(s), s.over, title(), s.head().sub];
  await open1(); await dlg(s).fire("close"); const esc = [!!dlg(s), s.over]; await open1(); const d1 = dlg(s); await d1.fire("click", { target: d1.querySelector("table") }); const inside = !!dlg(s); await d1.fire("click", { target: d1 }); out["Esc и нажатие мимо закрывают, нажатие внутри — нет"] = [esc, inside, !!dlg(s)];
  await open1(); await by(s, "2027-01-17").fire("click"); await flush(); out["«Ziua»: закрытое воскресенье открывается и встаёт в полосу"] = [!!dlg(s), s.head().sub, zile(s).includes("2027-01-17"), s.all(".d").filter((b) => b.a["aria-pressed"] === "true").map((b) => b.a["data-zi"])];
  const n0 = zile(s).length; await open1(); for (let i = 0; i < 8; i++) await key("PageDown"); await key("ArrowRight"); const far = document.activeElement.a["data-zi"]; await document.activeElement.fire("click"); await flush(); const z = zile(s);
  out["далёкий день: полоса вокруг него, не весь год"] = [far, s.head().sub, title(), z.includes(far), z.length < 70, n0 < 150, z[0], z.at(-1), s.asked.some((x) => x.startsWith(`zi|${far}|`))];
  await open1(); for (let i = 0; i < 8; i++) await key("PageUp"); await document.activeElement.fire("click"); await flush(); out["вернулись к близкому — прежняя полоса"] = [zile(s).includes(DAY), zile(s).includes("2026-12-14")];
  const strip = s.root.querySelector(".wks"); strip.clientWidth = 100; strip.scrollLeft = 1200; await strip.fire("scroll"); out["листают полосу — месяц над ней тот, что на экране"] = title();
  await open1(); at += 864e5; const old = by(s, "2026-12-14"); if (!old) await go("Luna precedentă"); await by(s, "2026-12-14").fire("click"); await flush(); out["полночь при открытом листе: ушедший за край день не берётся"] = [!!dlg(s), s.head().sub !== "luni 14 dec."]; at -= 864e5;
  s.off(); out["экран закрыли — листа и слоя нет"] = [!!dlg(s), s.over];
  const w = await start({ days: {}, clinic: { ...CLIN, orar: { ...CLIN.orar, ion: { s: week, ex: { "2027-01-24": [[540, 780]] } } } } }); await w.press("Altă zi"); out["лист: воскресенье, когда врач работает, закрытым не названо"] = ["2027-01-17", "2027-01-24"].map((d) => by(w, d).a["aria-label"].includes("nu lucrează")); w.off();
  const noModal = El.prototype.showModal; delete El.prototype.showModal; const p = await start({ days: {} }); out["браузер без листа — кнопки нет"] = p.all(".alta").length; p.off(); El.prototype.showModal = noModal;
}
{
  const far = "2027-03-10", s = scene({ days: {}, arg: { zi: far, med: "ana" } }); s.offline = true; await flush(); const oreLibere = (x) => /\d liber|liber[ea]? /i.test(x.text()), off = [s.text().includes("lipsa!"), oreLibere(s)]; s.off();
  const near = scene({ days: {}, arg: { zi: "2027-01-20", med: "ana" } }); near.offline = true; await flush(); const n = near.text().includes("lipsa!"); near.off(); const on = scene({ days: {}, arg: { zi: far, med: "ana" } }); await flush(); out["без сети далёкий день — «нет на телефоне», ничего не свободно; с сетью — пустой"] = [off, n, on.text().includes("lipsa!"), oreLibere(on)]; on.off();
}
// ---------- перерисовка, возврат и сеть ----------
{
  const chip = (s, w) => s.press(w), cl = (s, id) => s.all("button").find((b) => b.a["data-v"] === id).fire("click"), minute = async () => { at += 60000; run("tick"); await flush(); };
  const s = await start(); s.root.querySelector(".flt").scrollLeft = 300; await chip(s, "V. Schiță"); const two = s.root.querySelector(".flt").scrollLeft; await minute(); out["полоса врачей стоит, где её оставили"] = [two, s.root.querySelector(".flt").scrollLeft]; at -= 60000; s.off();
  const orar = { ...CLIN.orar, ion: { s: week, ex: { [DAY]: [] } } }, find = () => {}, o = { clinic: { ...CLIN, orar }, find };
  const a = await start(o); await chip(a, "I. Model"); const one = a.ids(); await cl(a, "ion.10"); a.off(); const b = await start(o); out["врач с визитами в нерабочий день: вернулись — отбор цел"] = [one.length, b.ids().length, [...new Set(b.ids().map((x) => x.split(".")[0]))]]; b.off();
  const g = await start({ find, prefs: { vedere: "grila" } }); g.root.scrollTop = 500; await cl(g, "ion.13"); g.off(); const h1 = scene({ find, prefs: { vedere: "grila" } }); h1.root.scrollTop = 0; await flush(); out["сетка: вернулись туда, где стояли, а не к «сейчас»"] = h1.root.scrollTop; h1.off();
  let quick = true; const wait = [], slow = await start({ src: (vid) => (quick ? { cod: "lipsa", body: null } : new Promise((f) => wait.push(() => f({ cod: "", body: { viz: [viz(1, 700, 30)] } })))) }); quick = false; run("tick"); await flush();
  const n0 = slow.asked.length; run("tick"); await flush(); run("tick"); await flush(); const n1 = slow.asked.length; wait.splice(0).forEach((f) => f()); await flush(); out["медленный ответ: второй раз не спрашиваем, ответ не пропал"] = [n1 - n0, slow.ids().length]; slow.off();
  let broken = true; const f = await start({ src: () => { if (broken) throw new Error("диск"); return { cod: "", body: { viz: [viz(1, 700, 30)] } }; } }); broken = false; run("tick"); await flush(); out["чтение сорвалось — спросили снова"] = f.ids().length; f.off();
  const busy = await start({ src: () => ({ cod: "slow_down", body: null }) }), k0 = busy.asked.length; for (let i = 0; i < 19; i++) { run("tick"); await flush(); } const k1 = busy.asked.length; run("tick"); await flush(); out["сервер просит подождать — не частим"] = [k1 - k0, busy.asked.length - k1]; busy.off();
  const m2 = await start({ prefs: { vedere: "medic" } }), w2 = m2.root.querySelector("select"); at += 50000; await w2.fire("pointerdown"); at += 15000; run("tick"); await flush(); const held = m2.root.querySelector("select") === w2; at += 60000; run("tick"); await flush(); out["открытый список врачей не закрываем, потом рисуем снова"] = [held, m2.root.querySelector("select") === w2]; at -= 125000; m2.off();
  const med = CLIN.med.map((x) => (x.id === "ana" ? { ...x, cab: ["c1", "c2"] } : x)), rooms = await start({ drept: ["fise", "bani", "cont", "zi:ana", "zi:ion"], clinic: { ...CLIN, med, orar: { ana: { s: Array(7).fill([[660, 900]]) }, ion: { s: Array(7).fill([]) } } }, days: { [DAY]: { ana: [viz(1, 660, 60, { cab: "c2" }), viz(2, 840, 60)] } } });
  out["общий час двух кабинетов врача — один"] = clean(rooms.root.querySelector(".tls").textContent).includes("4 ore libere"); rooms.off();
}
// ---------- запись в окно ----------
{
  const s = await start({ poate: true, days: { [DAY]: { ana: [viz(1, 700, 30)] } } }), g = s.all("button").filter((b) => (b.a["aria-label"] || "").startsWith(T.N1)); await g[0].fire("click");
  const off = await start({ days: { [DAY]: { ana: [viz(1, 700, 30)] } } }), old = off.all("button").filter((b) => (b.a["aria-label"] || "").startsWith(T.N1)).length;
  out["окно дня — кнопка записи к этому врачу; программа записей не понимает — просто строка"] = [g.length > 0, s.went.at(-1), old]; s.off(); off.off();
}
// ---------- визит ----------
{
  const day = { ana: [viz(1, 600, 60, { st: "arrived", sn: "Tratament canal", nota: "A cerut pauză\nla 10:30", in: { waiting: Date.parse("2027-01-14T07:55:00Z"), arrived: Date.parse("2027-01-14T08:02:00Z") },
    p: { id: 101, c: "x", n: "Ion Schiță", t: "+37360000012", dn: "1985-03-02", al: [{ ton: "orange", text: "Alergie: penicilină" }, { ton: "amber", text: "Diabet" }] } })] };
  const ms = (x) => Date.parse(x), fisa = { "fisa|101": { viz: [{ id: 40, c: "c40", la: ms("2027-01-21T07:30:00Z"), st: "confirmed", sn: "Viitor", med: "ana" }, { id: 1, c: "c1", la: ms("2027-01-14T08:00:00Z"), st: "arrived" }, { id: 30, c: "c30", la: ms("2027-01-07T08:00:00Z"), st: "done", sn: "Deschidere canal", med: "ion" }, { id: 29, c: "c29", la: ms("2027-01-09T08:00:00Z"), st: "cancelled", sn: "Nu a fost" }] } };
  const arg = { zi: DAY, med: "ana", id: 1, c: "c1", p: 101 }, open = (o = {}) => start({ what: zi.vizita, arg, days: { [DAY]: day }, cards: fisa, ...o });
  const s = await open(); out["визит: кто, что, когда, предупреждения, заметка, прошлый раз"] = [s.head().title, s.head().sub, s.text()]; out["позвонить и фиша работают"] = [s.all("a").map((a) => a.a.href), (await s.press("Fișa"), s.went)];
  const words = ["V2/3", "V3/3", "V3/4", "V4/2", "D15", "D15/2", "D15/3"].map((k) => T[k]); out["кнопок записи нет, даже неживых"] = s.all("button").map((b) => clean(b.textContent)).filter((w) => words.includes(w)); s.off();
  const mine = await open({ drept: ["fise", "zi:ana"], med: "ana" }); out["врачу его имя в визите не пишем"] = mine.text().includes("Dr. Ana"); mine.off();
  const say = async (o) => { const x = await open(o), text = x.text(); x.off(); return text; };
  const other = (st, c = "c1") => ({ "fisa|101": { viz: [{ id: 1, c, la: ms("2027-01-15T07:30:00Z"), st, med: "ion" }] } });
  out["визита в дне нет: перенесён, отменён, стёрт — три слова"] = [await say({ days: {}, cards: other("confirmed") }), await say({ days: {}, cards: other("cancelled") }), await say({ days: {}, cards: {} })];
  out["визита в дне нет, а фиша не доехала — не «стёрт»"] = await say({ src: (vid) => ({ cod: vid === "fisa" ? "lipsa" : "nu_e", body: null }) });
  out["номер достался другому визиту — чужого не показываем"] = await say({ days: { [DAY]: { ana: [viz(1, 700, 30, { c: "altul", p: { id: 5, n: "Alt Pacient" } })] } }, cards: other("confirmed", "altul") });
  out["сеть вернулась — визит открылся сам, прошлый раз не мигает"] = await (async () => { let cod = "lipsa"; const x = await open({ src: (vid) => (cod ? { cod, body: null } : { cod: "", body: vid === "zi" ? { viz: day.ana } : fisa["fisa|101"] }) }), a1 = x.text(); cod = ""; run("tick"); await flush(); const a2 = x.text(); x.src = (vid) => (vid === "zi" ? { cod: "", body: { viz: day.ana } } : new Promise(() => {})); at += 60000; run("tick"); await flush(); at -= 60000; const a3 = x.text(); x.off(); return [a1, a2.includes("Ion Schiță"), a3.includes("Deschidere canal")]; })();
  out["принял другой врач того же дня — визит найден"] = (await say({ days: { [DAY]: { ion: day.ana } } })).includes("Dr. Ion Model · 60 min"); out["день не на телефоне — слово о дне, а не «визита нет»"] = await say({ src: () => ({ cod: "lipsa", body: null }) });
}
console.log(JSON.stringify(out));
"""

_WANT = {
    "полоса врачей стоит, где её оставили": [300, 300],
    "врач с визитами в нерабочий день: вернулись — отбор цел": [9, 9, ["ion"]],
    "сетка: вернулись туда, где стояли, а не к «сейчас»": 500,
    "медленный ответ: второй раз не спрашиваем, ответ не пропал": [0, 3],
    "чтение сорвалось — спросили снова": 3,
    "сервер просит подождать — не частим": [0, 3],
    "открытый список врачей не закрываем, потом рисуем снова": [True, False],
    "общий час двух кабинетов врача — один": True,
    "сеть вернулась — визит открылся сам, прошлый раз не мигает": ["lipsa!", True, True],
    "список: прошлое и далёкое свёрнуты со своим счётом": ["Până acum · 6 finalizate, 2 nu au venit", "De la 12:00 · 10 vizite"],
    "шапка: день клиники, три вида, открыт список": ["Ziua clinicii", "Joi 14 ian.", [["Listă", "true"], ["Medic", "false"], ["Grilă", "false"]]],
    "в кабинете — первыми, дальше по времени": [
        "10:00 Ion Schiță A. Exemplu · Tratament canal în cabinet", "10:00 Elena Probă I. Model · Extracție în cabinet",
        "10:45 Sanda Exemplu V. Schiță · Consultație a venit", "11:00 Radu Schiță I. Model · Coroană, probă confirmată"],
    "ближние окна — врач и минуты": ["10:20 Liber · 25 min V. Schiță", "10:45 Liber · 15 min I. Model", "11:00 Liber · 60 min A. Exemplu",
                                     "11:15 Liber · 45 min V. Schiță"],
    "три вида — один набор визитов": [22, True, True, True],
    "«Medic»: счёт у каждого врача": {"ana": [5, "5 vizite · 1 finalizată"], "ion": [9, "9 vizite · 2 finalizate"], "vera": [8, "8 vizite · 3 finalizate"]},
    "сетка: «сейчас» — минута клиники, а не пояса телефона": ["10:20", "112px"],
    "сетка: место и высота визита": ["312px", "58px", "A. Schiță Proteză", "14:30, Alina Schiță, Proteză, programată, Dr. Ion Model"],
    "сетка: час под «сейчас» не просвечивает, в узком окне слова нет": [["8:00", "9:00", "", "11:00"], ["false,", "true,Liber"]],
    "длинное окно — часами": ["Liber · 59 min", "Liber · 60 min", "Liber · 1 h 1 min", "Liber · 2 h", "Liber · 3 h 15 min", "Liber · 5 h"],
    "вид запомнен": "grila",
    "открыли снова — тот же вид": [1, "Grilă"],
    "«Întârzie» с пятой минуты, только сегодня и только у ждущего записи": [False, True, True, False, False, False, True],
    "плашка «Întârzie»: сегодня с пяти минут, завтра её нет": [["Întârzie"], [], ["ana.3"]],
    "часы врача: исключение главнее недели, прошлое не знаем": [[], [], [[540, 780]], None, None],
    "окна: обед режет, законченный час занят не держит, короче четверти часа — не окно": [[840, 1000], [1060, 1140]],
    "окна: второй кабинет свободен — врач свободен; бронь держит оба; Control не держит": [[[480, 780]], [], [[480, 780]]],
    "окна сегодня — не раньше «сейчас»": [[620, 780]],
    "сетка: наложившиеся рядом, ни один не закрыт": [[0, 2], [1, 2], [1, 2], [0, 2], [1, 2], [0, 1]],
    "сетка: два визита в один час — две половины колонки": [["calc(0% + 1px)", "calc(50% + 1px)"], ["calc(50% + 1px)", "calc(0% + 1px)"]],
    "врач видит только себя: чужого дня не спрашивали, переключателя нет": ["Ziua mea", "Joi 14 ian. · Dr. Ana Exemplu", 0, ["ana"], 0, 0, 5],
    "врачу сетка не откроется, даже если её запомнили": 0,
    "клиника с одним врачом: видов нет": ["Ziua clinicii", 0, 0, 0],
    "директор: цифры дня и чем занят каждый врач": [
        ["22 vizite azi", "12,5 ore libere", "2 nu au venit"],
        ["Dr. Ana Exemplu 5 vizite Acum: Ion Schiță · Tratament canal", "Dr. Ion Model 9 vizite Acum: Elena Probă · Extracție",
         "Dr. Vera Schiță 8 vizite Acum: liber până la 10:45"]],
    "деньги: сегодня, с понедельника, с первого числа": [["Încasat, MDL", "8 450 azi", "9 450 săptămâna", "11 950 luna"], ["bani|2027-01-01|2027-01-14"]],
    "оплату внесли — суммы новые, и от карточки, и от одного пульса": ["9 500 săptămâna", "9 510 săptămâna"],
    "регистратуре кассы нет, её и не спрашивали": [None, None, False, None, None, False],
    "не всё пришло — прочерк, а не неверная сумма": [["— vizite azi", "— ore libere", "— nu au venit"], ["Încasat, MDL", "— azi", "— săptămâna", "— luna"]],
    "дня нет на телефоне: сумма не выдана за полную, дни сосчитаны": [
        ["8 450 azi", "9 450 săptămâna", "11 950 luna", "Luna nu este completă: lipsește o zi."],
        ["8 450 azi", "9 450 săptămâna", "11 950 luna", "Săptămâna și luna nu sunt complete: lipsește o zi."],
        ["8 450 azi", "9 450 săptămâna", "11 950 luna", "Săptămâna nu este completă: lipsește o zi.", "Luna nu este completă: lipsesc 3 zile."],
        ["— azi", "1 000 săptămâna", "3 500 luna", "Săptămâna și luna nu sunt complete: lipsește o zi."]],
    "вернули больше, чем взяли; семь цифр в месяце": ["-1 500 azi", "-1 500 săptămâna", "1 233 067 luna"],
    "первое число: неделя началась в прошлом месяце и больше месяца": {"azi": {"total": 10, "lipsa": 0}, "sapt": {"total": 40, "lipsa": 0}, "luna": {"total": 10, "lipsa": 0}},
    "одна: форма слова, касса без оплат — ноль": [["1 vizită azi", "22,5 ore libere", "0 nu au venit"], ["Încasat, MDL", "0 azi", "0 săptămâna", "0 luna"]],
    "пусто, не прислано, не на телефоне, слишком давно — четыре разных слова": ["Nicio programare în această zi.", "neprimit!", "lipsa!", "departe!"],
    "не ответил один врач — назван он, «записей нет» не говорим": "I. Model neprimit!",
    "старая карточка: и день, и слово": "Toate · 1 De confirmat · 1 | A. Exemplu neprimit! | 11:40 Pacient P1 A. Exemplu · Consultație",
    "день не приехал — свободных окон не обещаем": 0,
    "никто не работает; не работает сам врач": ["Zi liberă — clinica este închisă", "Nu lucrează"],
    "пока отвечают не все — «записей нет» не сказано": [False, True],
    "ключей ещё нет — экран цел": False,
    "отменённый, заметка и бронь видны во всех видах, кода программы нет": {
        k: ["ana.1,ana.2,ana.3,ana.4,ana.5", "Anulate · 1", True, True, False] for k in ("lista", "medic", "grila")},
    "в счёт визитов они не идут": "2 vizite",
    "пришла карточка дня — перечитан только её врач": [0, ["zi|2027-01-14|ion"], True],
    "сменился профиль — имена новые": True,
    "опоздавший ответ о прежнем дне нового не затирает": ["ana.50", "ion.50", "vera.50"],
    "прошло пять минут — «Întârzie» само": [[], ["Întârzie"]],
    "сеть вернулась — день приехал сам": 3,
    "полночь: «сегодня» — новый день": ["Vineri 15 ian.", "2027-01-15"],
    "замок посреди чтения: ни ошибки, ни рисования, часов больше нет": [True, 0],
    "нажали на визит — номер, отпечаток, день и врач": [["vizita", {"zi": "2027-01-15", "med": "ion", "id": 9, "c": "c9", "p": 109}]],
    "вернулись из визита — тот же день": ["Vineri 15 ian.", ["ion.9"]],
    "открыли заново или после замка — сегодня": ["Joi 14 ian.", "Joi 14 ian."],
    "лист: месяц словом, понедельник первым, шесть строк, фокус на выбранном дне": [["ianuarie 2027", "Altă zi", 1], "Ianuarie 2027", ["Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du"], 6, ["", "", "", "", "1", "2", "3"], "2027-01-14", 1],
    "лист: день чтецу — имя, месяц, закрыт ли; сегодня и выбранный названы": [["joi, 14 ianuarie", None, "date", "true"], ["duminică, 17 ianuarie, nu lucrează", None, None, "false"]],
    "лист: назад 31 день, вперёд — то же число через год, остального не нажать": [1, "2026-12-14", "2026-12-14", 13, "2028-01-14", "15", False],
    "предел: 29 февраля — 28-е": ["2029-02-28", "2028-03-01"],
    "стрелки, края недели, месяцы; чужая клавиша — браузеру": [True, [["2027-01-07", True], ["2027-01-04", True], ["2027-01-10", True], ["2027-01-11", True], ["2027-02-11", True], ["2027-01-11", True], ["2027-01-10", True], ["2027-01-10", False]]],
    "край недели доводит до предела, стрелка за предел стоит на месте": [["2028-01-10", True], "2028-01-14", ["2028-01-14", True]],
    "«Назад» телефона закрывает лист, экран на месте": [False, None, "ianuarie 2027", "Joi 14 ian."],
    "Esc и нажатие мимо закрывают, нажатие внутри — нет": [[False, None], True, False],
    "«Ziua»: закрытое воскресенье открывается и встаёт в полосу": [False, "Duminică 17 ian.", True, ["2027-01-17"]],
    "далёкий день: полоса вокруг него, не весь год": ["2027-09-18", "Sâmbătă 18 sept.", "septembrie 2027", True, True, True, "2027-08-16", "2027-10-16", True],
    "вернулись к близкому — прежняя полоса": [True, True],
    "листают полосу — месяц над ней тот, что на экране": "martie 2027",
    "полночь при открытом листе: ушедший за край день не берётся": [True, True],
    "экран закрыли — листа и слоя нет": [False, None],
    "лист: воскресенье, когда врач работает, закрытым не названо": [True, False],
    "браузер без листа — кнопки нет": 0,
    "без сети далёкий день — «нет на телефоне», ничего не свободно; с сетью — пустой": [[True, False], False, False, True],
    "полоса: 31 день назад и 120 вперёд, недели по шесть дней": [True, True, [], 0, "Lu 14", ["2027-01-14"]],
    "воскресенье: клиника работает": ["2027-01-24"],
    "воскресенье: есть визит": ["2027-01-17"],
    "воскресенье: и отменённый визит виден": ["2027-01-17"],
    "воскресенье: день есть, но не доехал — показан": ["2027-01-17"],
    "воскресенье: сегодня": [["2027-01-17"], "Duminică 17 ian."],
    "визит: кто, что, когда, предупреждения, заметка, прошлый раз": [
        "Vizita", "Joi 14 ian. · 10:00–11:00",
        "IS Ion Schiță n. 1985 · Tratament canal Dr. Ana Exemplu · 60 min Alergie: penicilină Diabet în cabinet a venit · 09:55 în cabinet · 10:02 "
        "Sună Fișa Notița vizitei A cerut pauză la 10:30 Data trecută · joi 7 ian. Deschidere canal Dr. Ion Model"],
    "позвонить и фиша работают": [["tel:+37360000012"], [["fisa", 101]]],
    "кнопок записи нет, даже неживых": [],
    "окно дня — кнопка записи к этому врачу; программа записей не понимает — просто строка": [True, ["scrie", {"zi": "2027-01-14", "med": "ana", "m": 620}], 0],
    "врачу его имя в визите не пишем": False,
    "визита в дне нет: перенесён, отменён, стёрт — три слова": [
        "Vizita a fost mutată la clinică Vineri 15 ian., 09:30, Dr. Ion Model Fișa", "Vizita a fost anulată la clinică Fișa",
        "Vizita sau fișa nu mai este în program Fișa"],
    "визита в дне нет, а фиша не доехала — не «стёрт»": "lipsa!",
    "номер достался другому визиту — чужого не показываем": "Vizita sau fișa nu mai este în program Fișa",
    "принял другой врач того же дня — визит найден": True,
    "день не на телефоне — слово о дне, а не «визита нет»": "lipsa!",
}


def _judge(res: Result, out: dict | None, want: dict, what: str) -> None:
    if out is None:
        return
    for name, must in want.items():
        res.check(f"{what}: {name}", out.get(name), must)
    res.check(f"{what}: проверка знает каждый ответ скрипта", {k: v for k, v in out.items() if k not in want}, {})


def suite(res: Result) -> None:
    """Экран дня целиком: счёт, права, слова, жизнь экрана и визит."""
    js = tel_page.JS
    files = {"run.mjs": _RUN, "zi.mjs": _src(js["zi"]), "tel-ui.mjs": _src(js["ui"]), "dom.mjs": _DOM, "real.mjs": _src("/app/seal.js"),
             **{f"{n}.mjs": _src(js[n]) for n in ("inel", "porunci", "liber", "luna", "fisa", "cauta", "scrie")},
             "page.json": json.dumps({"t": tel_text.T, "day": _DAY}), "package.json": '{"type": "commonjs"}'}
    _judge(res, _node(res, 'import("./run.mjs").catch((e) => { console.error(e); process.exitCode = 1; });', files), _WANT, "день")


# настоящие `tel.js` и `zi.js` вместе; `CTX` — то, что каркас даёт экрану
_LIVE = r"""
const zi1 = () => new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Chisinau" }).format(Date.now()), rowOf = () => phones()[0].tine ?? null, lit = () => [...document.querySelector(".tabs").walk()].filter((e) => e.a.class === "on").map((e) => e.textContent.trim());
world(); await place("c1", "Clinica Unu", "AAAA1111", (c) => { c.grant(["fise", "cont", "zi:ana", "zi:ion"]);
  c.put("zi:ion", "zi", zi1(), { zi: zi1(), med: "ion", viz: [{ id: 6, c: "x6", m: 610, d: 45, st: "confirmed", sn: "Consultație", p: { id: 2, c: "p2", n: "Vera Exemplu" } }] }); c.pulses(); });
await first(); await says("Vera Exemplu"); out["первый вид — список, на диске о нём ничего"] = [document.querySelectorAll(".grila").length, rowOf()];
await press(W["D2/3"]); await until(() => rowOf()); out["вид дня лёг в строку телефона"] = rowOf();
CTX.tine("vedere", "Vera Exemplu"); CTX.tine("pacient", "lista"); CTX.tine("constructor", "lista"); await idle(20); out["чужой ключ и чужое слово в открытую строку не попали"] = rowOf(); CTX.tine("vedere", "grila"); await idle(20);
const run = open(); await typed("402917"); await run; const ion6 = await until(() => document.querySelectorAll(".gv").find((e) => e.a["data-v"] === "ion.6"), "визит в сетке"); out["закрыли и открыли — тот же вид"] = text().includes("V. Exemplu");
ion6.fire("click"); await says(W["V3/2"]); out["визит: имя целиком, «Ziua» горит"] = [text().includes("Vera Exemplu"), lit()];
out["визит в адрес и в историю не попал"] = history.log.filter((x) => x !== null && !["/app/zi", "/app/leaga"].includes(x));
await press(W["Z14/4"]); await until(() => document.querySelector(".grila"), "снова сетка"); out["«Назад» — тот же день тем же видом"] = lit();
out["ни false, ни undefined"] = [...dirty]; out["отказов, которых никто не ждал, нет"] = lost;
console.log(JSON.stringify(out)); process.exit(0);
"""
_LIVE_WANT = {
    "первый вид — список, на диске о нём ничего": [0, None],
    "вид дня лёг в строку телефона": {"vedere": "grila"},
    "чужой ключ и чужое слово в открытую строку не попали": {"vedere": "grila"},
    "закрыли и открыли — тот же вид": True,
    "визит: имя целиком, «Ziua» горит": [True, ["Ziua"]],
    "визит в адрес и в историю не попал": [],
    "«Назад» — тот же день тем же видом": ["Ziua"],
    "ни false, ни undefined": [],
    "отказов, которых никто не ждал, нет": [],
}


def suite_live(res: Result) -> None:
    """День внутри настоящего приложения: память вида, визит в истории, «Назад»."""
    head, mark, _ = _APP_RUN.partition("const S = {};\n")
    if not res.ok("день в приложении: начало сценария `test_telpage` на месте", bool(mark), "в _APP_RUN нет «const S = {};»"):
        return
    spy = {"zi0.mjs": _src(tel_page.JS["zi"]), "zi.mjs": 'import * as zi from "./zi0.mjs";\nexport const { vizita, hours } = zi;\n'
                                                       "export const mount = (root, ctx) => { globalThis.CTX = ctx; return zi.mount(root, ctx); };\n"}
    files = {**_files(head + _LIVE), **spy}
    _judge(res, _node(res, files.pop("run.js"), files), _LIVE_WANT, "день в приложении")


# Образец общий с программой: `tests/test_kasa_tel.py` кладёт те же оплаты в базу и сверяет те же суммы со статистикой.
_KASA_RUN = r"""
const KASA = JSON.parse(readFileSync("kasa.json", "utf8")), clean = (e) => e.textContent.replace(/\u2060/g, "").replace(/\s+/g, " ").trim();
for (const [i, v] of KASA.vederi.entries()) {
  world(); ahead = Date.parse(v.acum) - real.now(); await place("c" + i, "Clinica Unu", "AAAA1111", (c) => { c.now = Date.now(); c.grant(["fise", "zi:ana", "zi:ion", "bani"]);
    for (const [zi, total] of Object.entries(KASA.zile)) if (zi <= v.azi[1]) c.put("bani", "bani", zi, { zi, total, met: {}, n: 1 }); c.pulses(); });
  await first(); const box = await until(() => { const b = document.querySelector(".bn"); return b && !clean(b).includes("—") && b; }, "касса"); out[v.azi[0]] = [...box.querySelector(".c3").kids, ...box.querySelectorAll("p")].map(clean);
}
out["ни false, ни undefined"] = [...dirty]; out["отказов, которых никто не ждал, нет"] = lost;
console.log(JSON.stringify(out)); process.exit(0);
"""


def suite_kasa(res: Result) -> None:
    """Касса на экране директора — те же числа, что в статистике программы за те же дни."""
    kasa, head = json.loads((CLOUD.parent / "tests" / "fixtures" / "kasa_telefon.json").read_text(encoding="utf-8")), _APP_RUN.partition("const S = {};\n")[0]
    files = {**_files(head + _KASA_RUN), "kasa.json": json.dumps(kasa)}
    show = lambda n: f"{n:,}".replace(",", " ")  # noqa: E731
    want = {v["azi"][0]: [f"{show(v[k][2])} {name}" for k, name in (("azi", "azi"), ("sapt", "săptămâna"), ("luna", "luna"))] for v in kasa["vederi"]}
    res.check("касса: якорь — образцов два, неделя и месяц в них разные", [len(want), all(v["sapt"][0] != v["luna"][0] for v in kasa["vederi"])], [2, True])
    _judge(res, _node(res, files.pop("run.js"), files), {**want, "ни false, ни undefined": [], "отказов, которых никто не ждал, нет": []}, "касса")


def suite_styles(res: Result) -> None:
    """Политика страницы закрывает атрибут `style`: место блока ставится свойством, иначе сетка сложилась бы в кучу."""
    src, css = _src(tel_page.JS["zi"]), _src("/app/zi.css")
    res.check("день: атрибута style нет", re.findall(r"\bstyle\s*:|\"style\"", src), [])
    used = set(re.findall(r"COLORS = (\d+)", src))
    res.check("день: цветов в стилях столько, сколько раздаёт скрипт", {str(len(re.findall(r"\.c\d\{--c:", css)))}, used)
    # такое правило весомее цвета выбранного дня: серое число легло бы на фирменный фон
    res.check("день: серым закрытый день пишут, только пока он не выбран",
              [x for x in re.findall(r"(\.d\.inchis[^{}]*)\{[^}]*\bcolor:", css) if ":not([aria-pressed=true])" not in x], [])


SUITES = [
    ("Телефон сотрудника: день тремя видами и визит в node", suite),
    ("Телефон сотрудника: день внутри приложения — память вида, визит, «Назад»", suite_live),
    ("Телефон сотрудника: касса — те же суммы, что в программе", suite_kasa),
    ("Телефон сотрудника: день — место блоков и цвета врачей", suite_styles),
]
