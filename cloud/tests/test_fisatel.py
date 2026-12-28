"""Телефон сотрудника: «Pacienți», выбор пациента и фиша — скрипты исполнены в node."""
import ast
import re

import test_telpage as tp
from harness import CLOUD, Result

ASSETS = CLOUD / "app" / "assets" / "app"
# подключение, PIN и двойник облака — те же, что у набора приложения; сцены свои
_HEAD = tp._APP_RUN.partition("const S = {};\n")[0]
_TAIL = "for (const [name, f] of Object.entries(S))" + tp._APP_RUN.partition("for (const [name, f] of Object.entries(S))")[2]

_UNIT_RUN = r"""
import { dom, idle, El } from "./dom.mjs"; import { readFileSync } from "node:fs";
const page = JSON.parse(readFileSync("page.json", "utf8")), W = JSON.parse(page.t), out = {}, listeners = [];
Object.defineProperty(globalThis, "navigator", { value: { onLine: true, userAgent: "Android", maxTouchPoints: 5 }, configurable: true });
dom({ ...page, ui: "./tel-ui.mjs", cauta: "./cauta.mjs" });
Object.defineProperty(El.prototype, "children", { get() { return this.kids.filter((k) => k instanceof El); } });
Object.defineProperty(El.prototype, "hidden", { set(v) { v ? this.a.hidden = "" : delete this.a.hidden; }, get() { return "hidden" in this.a; } });
Object.defineProperty(El.prototype, "isConnected", { get() { for (let e = this; e; e = e.parentElement) { if (e === document.body) return true; if (!e.parentElement?.kids.includes(e)) return false; } return false; } });
globalThis.addEventListener = (t, f) => { listeners.push([t, f]); }; globalThis.removeEventListener = (t, f) => { const i = listeners.findIndex((x) => x[1] === f); if (i >= 0) listeners.splice(i, 1); };
const pop = () => { let stopped = false; for (const [t, f] of [...listeners]) if (t === "popstate" && !stopped) f({ stopImmediatePropagation() { stopped = true; } }); return stopped; };
history.back = () => { history.backs = (history.backs || 0) + 1; history.popped = pop(); };
const F = await import("./fisa.mjs"), { index } = await import("./cauta.mjs");
const NOW = Date.parse("2027-01-15T10:00:00Z"), DAY = 86400000; Date.now = () => NOW;
const clean = (e) => e.textContent.replace(/\u2060/g, "").replace(/[\s\u00a0]+/g, " ").trim();
const MAIN = new El("main"); MAIN.a.class = "sc"; document.querySelector("#app").append(MAIN);
const CLINIC = { nume: "Clinica de Probă", prefix: "373", fus: "Europe/Chisinau", valuta: "MDL", med: [{ id: "ana", nume: "Dr. Ana Probă" }] };
const BODY = { h: { v: 1, n: 5 }, id: 7, c: "c7", n: "Ion Schiță", t: "+37360000012", an: 1985, nr: "128", al: [{ ton: "red", text: "Penicilină" }, { ton: "amber", text: "Astm" }],
  dinti: [{ z: 26, st: "carie", sup: { M: "carie", O: "carie", D: "obturatie" }, nota: "de urmărit" }, { z: 11, st: "coroana" }, { z: 12, st: "ok" }], punti: [{ id: 1, z: [[14, "stalp"], [15, "corp"], [16, "stalp"]] }],
  plan: [{ id: 1, z: 26, ce: "Tratament carie", med: "ana", st: "finalizat", fin: "2026-12-02" }, { id: 2, z: 36, ce: "Coroană zirconiu", st: "planificat" }],
  viz: [{ id: 3, la: NOW + 6 * DAY, sn: "Control", med: "ana", st: "confirmed" }, { id: 4, la: NOW + 3 * DAY, sn: "Igienizare", med: "Dr. Vechi", st: "cancelled" }, { id: 2, la: NOW - 8 * DAY, sn: "Deschidere canal", med: "ana", st: "done" }],
  cons: [{ viz: 2, acuze: "Durere la rece", dg: "Carie profundă" }], cont: true };
function world(cards, drept = ["fise", "cont"], over = {}) {
  const w = { heads: [], seen: [], asked: [], went: [], idx: index("373"), recent: [], whole: true };
  w.idx.add([[7, "c7", "Ion Schiță", "+37360000012", 1985, "128", false], [8, "c8", "Vera Probă", null, null, null, false], [9, "c9", "Ana Schiță", "+37360000013", "1990-02-03", "129", true]]);
  w.cards = cards;
  w.ctx = { t: W, arg: 7, clinic: CLINIC, me: { drept }, today: () => "2027-01-15", card: async (vid, pr) => { w.asked.push(`${vid}|${pr}`); const c = w.cards[vid]; if (c instanceof Error) throw c; return typeof c === "string" ? { cod: c, body: null } : c?.body ? c : c ? { cod: "", body: c } : { cod: "nu_e", body: null }; },
    word: (cod, vid) => `<${cod}:${vid || ""}>`, head: (x) => w.heads.push([x.title, (x.sub || "").replace(/\u00a0/g, " ")]), go: (...a) => w.went.push(a), back() {}, vazut: (x) => w.seen.push(x), find: w.idx.find, patient: w.idx.get, recent: () => w.recent.map(w.idx.get).filter(Boolean), whole: () => (w.whole ? w.idx.size() : null), line: () => ({ cod: "proaspat", at: NOW }), ...over };
  MAIN.replaceChildren(); w.root = new El("div"); MAIN.append(w.root); w.text = () => clean(w.root);
  return w;
}
const show = async (cards, drept, over) => { const w = world(cards, drept, over); w.view = F.mount(w.root, w.ctx); await idle(5); return w; };
const has = (w, ...x) => x.map((s) => w.text().includes(s));
const tel = (w) => w.root.querySelectorAll("a").map((a) => a.a.href);

{ const w = await show({ fisa: BODY, cont: { datorie: 1450 } }), text = w.text(), at = (s) => text.indexOf(s);
  out["шапка: имя, год рождения, № фиши"] = w.heads.at(-1);
  out["предупреждения — первыми"] = [at("Penicilină") === 0, at("Astm") < at("0600 00 012")];
  out["строка не начинается с точки"] = w.root.textContent.includes(" ·"); out["тон предупреждения: красный и янтарный"] = w.root.querySelectorAll(".al li").map((x) => x.a.class);
  out["звонок и номер по-местному"] = [tel(w), text.includes("0600 00 012")];
  out["следующий визит — ближайший неотменённый, врач по имени"] = [has(w, W.F10 + " Jo 21 ian., 12:00"), has(w, W.N2 + " Dr. Ana Probă")].flat();
  out["зубы словами программы"] = has(w, "26 Obturație D · Carie M, O — de urmărit", "11 Coroană", "14, 15, 16 Punte"); out["здоровый зуб строки не получает"] = w.root.querySelectorAll(".nr").map(clean);
  out["план: состояние и число, без цены"] = has(w, "Tratament carie, 26 02.12.2026 · Dr. Ana Probă Finalizat", "Coroană zirconiu, 36 Planificat");
  out["история: счёт без следующего, отменённый — словом"] = has(w, "Istoric · 2 vizite", "18.01.2027 · Igienizare Dr. Vechi anulată", "07.01.2027 · Deschidere canal Dr. Ana Probă finalizată");
  out["консультация: день визита и графы"] = has(w, "07.01.2027 Acuze Durere la rece Diagnostic Carie profundă");
  out["открытие фиши записано один раз"] = [w.seen, (w.view.update([{ vid: "fisa", pr: "7" }]), await idle(5), w.seen.length)];
  out["долг — из карточки `cont`"] = [has(w, W.F12 + " 1 450 MDL")[0], w.asked.includes("cont|7")]; }
{ const w = await show({ fisa: { ...BODY, datorie: 999 }, cont: { datorie: 1450 } }, ["fise", "zi:ana"]);
  out["у врача ни суммы, ни строки, ни запроса о деньгах"] = [...has(w, W.F12, W["F12/2"], W["F12/3"], "MDL", "999", "1 450", "<"), w.asked.filter((x) => x.startsWith("cont")), w.root.querySelectorAll(".rd").length]; }
{ const row = async (cont, fisa = BODY) => { const w = await show({ fisa, cont }); return w.root.querySelectorAll(".rd").slice(3).map(clean); };
  out["деньги: аванс, оплачено, не дали, старая, нет вовсе"] = [await row({ datorie: -300 }), await row({ datorie: 0 }), await row("neprimit"), await row("nu_e"), await row({ cod: "neprimit", body: { datorie: 20 } }), await row({ datorie: 5 }, { ...BODY, cont: undefined, datorie: 999 })]; }
{ const bare = async (cod) => { const w = await show({ fisa: cod }); return [w.text(), tel(w), w.seen.length]; };
  out["нет фиши: слово — по коду, телефон из указателя, просмотра нет"] = [await bare("lipsa"), await bare("se_pregateste"), await bare("nu_e")];
  const w = await show({ fisa: "nu_e" }, undefined, { arg: 77 }); out["стёртый пациент: ни имени, ни звонка"] = [w.text(), tel(w), w.heads.at(-1)];
  const n = await show({ fisa: "noua" }); out["форма новее страницы — кнопка перезагрузки"] = has(n, W["Z10/2"]); }
{ const w = await show({ fisa: BODY }); w.cards.fisa = "nu_e"; w.idx.add([], [7]); w.view.update([{ vid: "idx", pr: "" }]); await idle(5);
  out["стёрли при открытой фише — с экрана ушло всё"] = [w.text(), tel(w), w.heads.at(-1)];
  const d = await show({ fisa: BODY }); d.idx.add([], [7]); d.view.update([{ vid: "idx", pr: "" }]); await idle(5); out["из указателя пропал, карточка ещё на диске — уже стёрт"] = [d.text(), tel(d)];
  const y = world({ fisa: { ...BODY, id: 70 } }); y.ctx.arg = 70; F.mount(y.root, y.ctx); await idle(5); out["новый пациент, указатель о нём ещё не знает, — фиша показана"] = has(y, "Penicilină");
  const s = await show({ fisa: { cod: "neprimit", body: BODY } }); out["старая фиша показана, но сказано"] = has(s, "<neprimit:fisa>", "Penicilină");
  const c = await show({ fisa: new Error("Closed") }); out["замок посреди чтения — не ошибка"] = [c.text(), c.seen]; }
{ const w = await show({ fisa: { h: {}, id: 7, c: "c7", n: "Ion Schiță" } }); out["пустая фиша: без телефона, визитов и зубов"] = [w.text(), tel(w)];
  const slow = await show({}, undefined, { card: () => new Promise(() => {}) }); out["карточка ещё едет — имя, телефон и звонок уже есть"] = [slow.heads.at(-1), slow.text(), tel(slow), slow.root.querySelector(".fisa").a.class];
  const few = await show({ fisa: { ...BODY, tot: { cons: 14 } } }), none = await show({ fisa: { ...BODY, cons: undefined, tot: { cons: 14 } } }); out["консультации отрезаны — видно, сколько всего"] = [has(few, "Consultații · 1 / 14"), has(none, "Consultații · 0 / 14")].flat();
  const cut = await show({ fisa: { ...BODY, tot: { viz: 57 } } }); out["старые визиты отрезаны — видно, сколько всего"] = has(cut, "Istoric · 2 / 56 de vizite"); }
{ let slow; const w = world({}, undefined, { card: () => new Promise((ok) => { const first = !slow; slow ||= ok; if (!first) ok({ cod: "", body: { ...BODY, n: "Nou" } }); }) }); const v = F.mount(w.root, w.ctx); v.update([{ vid: "fisa", pr: "7" }]); await idle(5);
  slow({ cod: "", body: { ...BODY, n: "Vechi" } }); await idle(5); out["поздний ответ не затирает свежий"] = w.heads.at(-1)[0]; }

// ---------- список и выбор ----------
const names = (r) => r.querySelectorAll(".pr").map((x) => clean(x.querySelector("b"))), type = async (r, q) => { const i = r.querySelector("input"); i.value = q; i.fire("input"); await idle(3); };
{ const w = world({}); w.recent = [9, 77, 7]; const v = F.pacienti(w.root, w.ctx);
  out["недавние: порядок открытия, стёртого нет"] = [names(w.root), has(w, W.F2, "n. 1985", "în arhivă")];
  await type(w.root, "schita"); out["найденное: архив ниже, № и год"] = [names(w.root), has(w, "2 fișe găsite", "dosar 128", "Căutat în 3 fișe · copie de la 12:00")];
  w.root.querySelectorAll(".pr")[0].querySelector("button").fire("click"); await type(w.root, "zzz"); w.root.querySelectorAll("button").at(-1).fire("click");
  out["нажатие открывает фишу, «Pacient nou» несёт набранное"] = [w.went, has(w, W.F4, W.F7)];
  w.whole = false; v.update([{ vid: "idx", pr: "" }]); out["указатель ещё едет — «не найдено» не говорим"] = [has(w, W.F4), w.text().includes("<se_pregateste:>")]; }
{ const x = index(""); x.add([[1, "a", "Țurcan Ștefan", "", "", "", 0], [2, "b", "Țurcan Ștefan", "", "", "", 0], [3, "c", "Țurcan Alexandru", "", "", "", 0], [4, "d", "Rusu Țurcan", "", "", "", 0], [5, "e", "Țurcan Ion", "", "", "", 1]]);
  const ids = (first, most) => x.find("turcan", { first, most }).rows.map((r) => r.id);
  out["порядок: ближе по имени, потом недавние, потом алфавит; архив последним"] = [ids(), ids([2, 4, 5]), ids([2], 1)]; }
const pick = async (act) => { const w = world({}); const form = new El("form"); form.value = "scris"; w.root.append(form); const aside = new El("p"); aside.hidden = true; MAIN.append(aside);
  let got = "încă"; F.alege(w.ctx).then((x) => { got = x; }); await idle(3); const during = [w.root.hidden, got, MAIN.querySelectorAll(".btn").length, MAIN.querySelectorAll("a").length];
  await act(MAIN.children.at(-1), w); await idle(5); return [during, got, w.root.hidden, aside.hidden, MAIN.children.length, form.value, listeners.length, history.popped]; };
out["выбор: вернул номер, экран под ним цел"] = await pick(async (b) => { await type(b, "schita"); b.querySelectorAll(".pr")[0].querySelector("button").fire("click"); });
out["выбор: «Назад» телефона закрывает только его"] = await pick(async () => { history.popped = pop(); });
{ history.backs = 0; const got = await pick(async (b) => { await type(b, "schita"); const x = b.querySelectorAll(".pr")[0].querySelector("button"); x.fire("click"); x.fire("click"); }); out["выбор: двойное нажатие — «Назад» один раз"] = [got[1], history.backs]; }
{ const w = world({}); w.whole = false; w.recent = [7]; F.alege(w.ctx); await idle(3); const box = MAIN.children.at(-1), was = clean(box).includes("<se_pregateste:>"); w.whole = true; await new Promise((r) => setTimeout(r, 700)); out["выбор: указатель доехал — список появился сам"] = [was, clean(box).includes("Ion Schiță")]; pop(); }
{ const w = world({}); let got = "încă"; F.alege(w.ctx).then((x) => { got = x; }); await idle(3); MAIN.replaceChildren(); const stopped = pop(); await idle(3); out["экран закрыл замок — «Назад» уже не перехвачен"] = [stopped, listeners.length, got]; }
process.stdout.write(JSON.stringify(out)); process.exit(0);
"""

_FISA = "Ion Schiță"
_UNIT_WANT = {
    "шапка: имя, год рождения, № фиши": [_FISA, "n. 1985 · dosar 128"],
    "предупреждения — первыми": [True, True],
    "строка не начинается с точки": False,
    "тон предупреждения: красный и янтарный": ["r", ""],
    "звонок и номер по-местному": [["tel:+37360000012"], True],
    "следующий визит — ближайший неотменённый, врач по имени": [True, True],
    "зубы словами программы": [True, True, True],
    "здоровый зуб строки не получает": ["26", "11", "14, 15, 16"],
    "план: состояние и число, без цены": [True, True],
    "история: счёт без следующего, отменённый — словом": [True, True, True],
    "консультация: день визита и графы": [True],
    "открытие фиши записано один раз": [[{"id": 7, "c": "c7"}], 1],
    "долг — из карточки `cont`": [True, True],
    "у врача ни суммы, ни строки, ни запроса о деньгах": [False] * 7 + [[], 3],
    "деньги: аванс, оплачено, не дали, старая, нет вовсе": [["Avans 300 MDL"], ["Achitat integral"], ["De achitat <neprimit:cont>"], ["De achitat <neprimit:cont>"],
                                                            ["De achitat 20 MDL <neprimit:cont>"], []],
    "нет фиши: слово — по коду, телефон из указателя, просмотра нет": [[f"0600 00 012 <{c}:fisa> Sună", ["tel:+37360000012"], 0] for c in ("lipsa", "se_pregateste", "nu_e")],
    "стёртый пациент: ни имени, ни звонка": ["<nu_e:fisa>", [], ["Fișa", ""]],
    "форма новее страницы — кнопка перезагрузки": [True],
    "стёрли при открытой фише — с экрана ушло всё": ["<nu_e:fisa>", [], ["Fișa", ""]],
    "старая фиша показана, но сказано": [True, True],
    "замок посреди чтения — не ошибка": ["0600 00 012 Sună", []],
    "из указателя пропал, карточка ещё на диске — уже стёрт": ["<nu_e:fisa>", []],
    "новый пациент, указатель о нём ещё не знает, — фиша показана": [True],
    "карточка ещё едет — имя, телефон и звонок уже есть": [[_FISA, "n. 1985 · dosar 128"], "0600 00 012 Sună", ["tel:+37360000012"], "fisa curand"],
    "консультации отрезаны — видно, сколько всего": [True, True],
    "пустая фиша: без телефона, визитов и зубов": ["Următoarea vizită Nicio vizită viitoare. Dinți Nicio însemnare la dinți. Dinții, planul și plățile se scriu la calculator.", []],
    "старые визиты отрезаны — видно, сколько всего": [True],
    "поздний ответ не затирает свежий": "Nou",
    "недавние: порядок открытия, стёртого нет": [["Ana Schiță", _FISA], [True, True, True]],
    "найденное: архив ниже, № и год": [[_FISA, "Ana Schiță"], [True, True, True]],
    "нажатие открывает фишу, «Pacient nou» несёт набранное": [[["fisa", 7], ["scrie", {"nume": "zzz"}]], [True, True]],
    "указатель ещё едет — «не найдено» не говорим": [[False], True],
    "порядок: ближе по имени, потом недавние, потом алфавит; архив последним": [[3, 1, 2, 4, 5], [2, 3, 1, 4, 5], [2]],
    "выбор: вернул номер, экран под ним цел": [[True, "încă", 0, 0], 7, False, True, 2, "scris", 0, True],
    "выбор: «Назад» телефона закрывает только его": [[True, "încă", 0, 0], None, False, True, 2, "scris", 0, True],
    "выбор: двойное нажатие — «Назад» один раз": [7, 1],
    "выбор: указатель доехал — список появился сам": [True, True],
    "экран закрыл замок — «Назад» уже не перехвачен": [False, 0, "încă"],
}

_LIVE_RUN = _HEAD + r"""
const S = {};
S["недавние"] = async () => {
  world(); const c = await place("c1", "Clinica Unu", "AAAA1111", (c) => { c.put("fise", "fisa", "2", { id: 2, c: "c1", n: "Vera Exemplu", t: "+37360000002" }); c.pulse("fise"); }); await first();
  await find1("vera"); await press("Vera"); await says(W.F13); const seen = text().includes("0600 00 002");
  await find1(""); const list = text(); out["открытая фиша — в недавних; фиша открылась"] = [seen, list.includes(W.F2), list.includes("Vera")];
  out["недавние на диске — только шифровкой"] = [idb.rows("dentpilot-zi-" + c.phone, "rows").filter((r) => r.k === "deschise").map((r) => Object.keys(r).sort().join()), idb.text().includes("Vera")];
  await find1("vera"); await idleFor(5 * 60000 + 1); await says(W.P8); const shut = text().includes("Vera"); await typed("402917"); await press(W["Z1/2"]); await idle(5); const i = document.getElementById("cauta");
  out["замок: недавние и набранное ушли с экрана, после PIN недавние вернулись"] = [shut, i.value ?? "", text().includes("Vera")];
  c.put("fise", "idx", "", { baza: 8, n: 1, urm: 0, total: 1 }); c.put("fise", "idx", "8|0", { rand: [[1, "c0", "Ștefan Probă", "+37360000001", 1990, "100", 0]] }); c.gone("fise", "fisa", "2"); c.r.fise.delete("fisa|2"); c.pulse("fise");
  await until(() => ((on.online || []).forEach((f) => f()), !text().includes("Vera")), "стёртый ушёл из недавних"); out["стёрли пациента — из недавних ушёл"] = [text().includes("Vera"), (await find1("vera")).includes(W.F4)];
};
S["год числом"] = async () => {
  world(); await place("c1", "Clinica Unu", "AAAA1111", (c) => { c.put("fise", "idx", "", { baza: 9, n: 1, urm: 0, total: 1 }); c.put("fise", "fisa", "1", { id: 1, c: "c0", n: "Ștefan Probă", an: 1990 }); c.put("fise", "idx", "9|0", { rand: [[1, "c0", "Ștefan Probă", null, 1990, null, false]] }); c.pulse("fise"); }); await first();
  out["известен только год рождения — список цел"] = [(await find1("stefan")).includes("n. 1990")];
  await press("Ștefan"); await says(W.F13); out["он же в шапке фиши и в недавних"] = [text().includes("n. 1990"), (await find1("")).includes("n. 1990")];
};
S["стереть телефон"] = async () => {
  world(); const c = await place("c1", "Clinica Unu", "AAAA1111"); await first(); await find1("stefan"); await press("Ștefan"); await until(() => idb.rows("dentpilot-zi-" + c.phone, "rows").some((r) => r.k === "deschise"), "недавний записан");
  await press(W["Z1/4"]); await press(W.M2); await press(W.M2); await until(() => !idb.disk.has("dentpilot-zi-" + c.phone), "база стёрта"); out["стёрли данные — недавних на диске нет"] = [idb.text().includes("deschise")];
};
""" + _TAIL

_LIVE_WANT = {
    "открытая фиша — в недавних; фиша открылась": [True, True, True],
    "недавние на диске — только шифровкой": [["ct,iv,k"], False],
    "замок: недавние и набранное ушли с экрана, после PIN недавние вернулись": [False, "", True],
    "стёрли пациента — из недавних ушёл": [False, True],
    "известен только год рождения — список цел": [True],
    "он же в шапке фиши и в недавних": [True, True],
    "стёрли данные — недавних на диске нет": [False],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
}


def _program(path: str, name: str) -> dict:
    """Словарь программы текстом: облако её не импортирует."""
    src = (CLOUD.parent / "bot" / "app" / path).read_text(encoding="utf-8")
    return next(ast.literal_eval(n.value) for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == name)


def suite_words(res: Result) -> None:
    """Зуб и план названы словами программы; каждый ключ экрана есть в словаре."""
    t = tp.tel_text.T
    for head, path, name in (("dinte/", "teeth_svg.py", "STATE_RO"), ("plan/", "modules/patients/card.py", "PLAN_LABEL")):
        want = {k: v for k, v in _program(path, name).items() if k != "ok"}
        res.ok(f"якорь: {name} прочитан", len(want) > 3, str(want))
        res.check(f"слова телефона — слова программы: {name}", {k: t.get(head + k) for k in want}, want)
    out = (CLOUD.parent / "bot" / "app" / "modules" / "patients" / "export.py").read_text(encoding="utf-8")
    want = {**dict(re.findall(r'\("(acuze|examen|tratament|recomandari)", "([^"]+)"\)', out)), **dict.fromkeys(re.findall(r'"Medic", "(Diagnostic)", "Consemn', out), "")}
    if res.check("якорь: графы консультации в выгрузке нашлись", len(want), 5):
        res.check("слова телефона — слова программы: графы консультации", [t.get("cons/" + k) for k in ("acuze", "examen", "trat", "rec")],
                  [want[k] for k in ("acuze", "examen", "tratament", "recomandari")])
        res.ok("диагноз — слово выгрузки", t.get("cons/dg") in want, str(t.get("cons/dg")))
    src = (ASSETS / "fisa.js").read_text(encoding="utf-8")
    asked = {a or b for a, b in re.findall(r"\bt\.([A-Z]\d+|an|dosar)\b|\bt\[\"([^\"]+[^/])\"\]", src)}
    res.ok("якорь: ключи экрана нашлись", len(asked) > 20, str(len(asked)))
    res.check("у каждого ключа экрана есть слово", sorted(k for k in asked if k not in t), [])


def suite_screen(res: Result) -> None:
    """Фиша, список и выбор пациента на подставном `ctx`: что показано при каждом праве и коде."""
    if res.ok("якорь: экран фиши на месте", "export function mount" in (ASSETS / "fisa.js").read_text(encoding="utf-8")):
        tp._play(res, _UNIT_RUN, _UNIT_WANT, "фиша")


def suite_live(res: Result) -> None:
    """Недавние в настоящем приложении: диск, замок, стёртый пациент, стёртая клиника."""
    if res.ok("якорь: начало и конец набора приложения нашлись", "async function open(" in _HEAD and "process.stdout.write" in _TAIL):
        tp._play(res, _LIVE_RUN, _LIVE_WANT, "недавние")


SUITES = [
    ("Телефон сотрудника: слова фиши", suite_words),
    ("Телефон сотрудника: «Pacienți» и фиша в node", suite_screen),
    ("Телефон сотрудника: недавние пациенты в node", suite_live),
]
