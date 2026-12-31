"""Заявки пациентов, «De confirmat» и «Notificări» на телефоне сотрудника — в настоящем приложении, в node."""
import re

import test_scrie as ts
import test_telpage as tp
from app import phones, push, tel_page
from harness import Result

A = lambda k: k.ljust(22, "x")      # noqa: E731
_FROM = ts._SCREEN_RUN.partition('S["запись"] = async () => {')[0]

_COMMON = r"""
const POL = ["fise", "cont", "cereri", "zi:ana", "zi:ion"], LUNI = zile(3);
const A = (k) => k.padEnd(22, "x"), CER = (id, more = {}) => ({ id, rev: 1, nume: "Ștefan Probă", tel: "+37360000001", zi: MAI, parte: "dimineata", motiv: "consultatie", fost: true, limba: "ro", src: "app", at: real.now() - 3600e3, st: "noua", fise: [1], ...more });
/** Программа прислала заявки; `n` — номер сборки карточки. */
const cereri = async (c, rand, n = 0, more = {}) => { const had = N.log.length; c.put("cereri", "cereri", "", { rand, ...more }, n); c.pulse("cereri"); await until(() => { N.every[20000](); return N.log.slice(had).some(([p]) => p.startsWith("copy/get")); }, "карточка заявок"); await calm(); };
const mai = async () => { await (await until(() => [...app().walk()].find((e) => e.tag === "button" && clean(e).endsWith(W["Z1/4"])), "«Mai mult»")).fire("click"); await calm(); };
const cerList = async () => { await mai(); await press(W.M1); await calm(); }, cards1 = () => document.querySelectorAll(".cer").map(clean), badge = () => clean(document.querySelector(".tabs")).match(/\d+/)?.[0] || "";
const menuBtn = (id) => [...app().walk()].find((e) => e.a["data-k"] === "p." + id), openMenu = async (id) => { await menuBtn(id).fire("click"); await calm(); }, last = async (c, n) => { const b = await one(c, n); return { ...b }; };
/** Ответ программы, принятый с первого опроса: второй прыжок часов съел бы пять минут, пока телефон верит ответу больше, чем карточке. */
const raspuns = async (c, id, rasp) => { await c.n.ia(); await c.n.spune(id, rasp); const k = c.n.log.length; ahead += 5 * P60 + 1000; await until(() => { N.every[20000](); return c.n.log.slice(k).some(([p]) => p === "porunci/stare"); }, "ответ спрошен"); await calm(); };
const seg = () => document.querySelectorAll(".seg").flatMap((s) => s.querySelectorAll("button")).map((b) => clean(b) + (b.a["aria-pressed"] === "true" ? " *" : "")), fresh1 = 1800000900000;
"""

_CER_RUN = _FROM + _COMMON + r"""
S["список"] = async () => {
  const c = await clin({ rights: POL }); const before = badge();
  await cereri(c, [CER(A("a1")), CER(A("a2"), { nume: "Nou Exemplu", tel: "+37369000009", fise: undefined, fost: false, parte: "oricand", motiv: "durere", src: "qr", st: "nu_raspunde", incercari: 2 }), CER(A("a3"), { st: "sunat", nume: "Vera Exemplu", fise: [2], zi: undefined, src: undefined }),
    CER(A("a4"), { st: "programat" }), CER(A("a5"), { st: "refuzat" }), CER(A("a6"), { st: "fals" })], 0, { tot: 9 });
  out["значок считает новые заявки"] = [before, badge()]; await mai(); out["пункт меню — с числом новых"] = [clean(find(W.M1))];
  await press(W.M1); await calm(); const open = cards1(), pos = seg(); out["открытые: три строки, у каждой своё состояние"] = open.map((x) => [x.includes("Ștefan Probă"), x.includes(W.C9), x.includes(W["C9/2"]), x.includes(W.C10), x.includes(W["C10/2"]), /nouă|nu răspunde ×2|am sunat/.exec(x)?.[0]]);
  out["день и часть дня с часами, причина, откуда пришла"] = [/dimineața \(09–12\)/.test(open[0]), open[0].includes("Consultație"), open[0].includes("din aplicație"), open[1].includes("oricând"), open[1].includes("Durere"), open[1].includes("de pe codul QR"), open[0].includes("0600 00 001")];
  out["кнопки «отказать» нет"] = [text().match(/Refuz\p{L}*/gu), buttons().filter((x) => /refuz|respinge/i.test(x))];
  await press(W["C7/2"].split(" ·")[0]); out["закрытые — только читать, отрезанное видно"] = [pos, seg(), cards1().length, has(W.C12), has(W.V3), !!document.querySelector(".pt"), text().includes("3 din 6"), text().includes(W.C13)];
  await cereri(c, []); await press("Deschise"); out["заявок нет — сказано словом, значка нет"] = [text().includes(W.C5), badge()];
};
S["отметка"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"), { rev: 3 })]); await cerList(); await openMenu(A("a1")); const four = document.querySelector(".mk").querySelectorAll("button").map((b) => clean(b.querySelector("b")));
  const b1 = find(W["cer/sunat/m"]); b1.fire("click"); b1.fire("click"); const b = await one(c, 1); await calm(); out["отметка: четыре кнопки; тело — образец; два нажатия — одно поручение"] = [four, like(b, "cerere"), b.ob, b.nou, sentN(c)];
  out["ждёт ответа: слово вместо состояния, кнопок нет, новой уже не считается"] = [cards1()[0].includes(W["S2/2"]), has(W.C12), !!menuBtn(A("a1")), badge()];
  await raspuns(c, b.id, { cod: "ok" }); out["программа ответила, а карточка прежняя — состояние уже новое"] = [cards1()[0].includes(W["cer/sunat"]), cards1()[0].includes(W["cer/noua"]), has(W.C12)];
  await cereri(c, [CER(A("a1"), { rev: 4, st: "sunat" })], fresh1); await openMenu(A("a1")); await press(W["cer/fals/m"]); out["«falsă» переспрашивает"] = [sentN(c), text().includes(W.C15)];
  await press(W["Z14/3"]); const no = sentN(c); await press(W["cer/fals/m"]); await press(W["cer/fals/m"]); const f = await one(c, 2); out["передумал — ничего не ушло; подтвердил — ушло с новой правкой"] = [no, f.ob, f.nou];
  await raspuns(c, f.id, { cod: "cerere_alta", acum: { cer: "programat" } }); await sentList(); await says(W.S14); out["решили в клинике — отказ назван и сказано, что с ней сейчас"] = [text().includes("programat")];
};
S["запись из заявки"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"), { rev: 5 })]); await cerList(); await press(W.C12); await says(W.C1); await calm();
  const band = clean(document.querySelector(".vr")), sub = clean(document.querySelector(".hd")).includes("primită"); await press("Dr. Ana"); await until(() => document.querySelector(".os"), "часы");
  const hours = [...document.querySelector(".os").walk()].filter((e) => e.tag === "button").map(clean); out["окно знает заявку: пациент, день, услуга и только нужные часы"] = [band.startsWith(W.C2.split("{")[0]), band.includes("dimineața (09–12)"), sub, text().includes("Ștefan Probă"), hours[0], hours.at(-1), has(W["N3/2"]), text().includes(W.N3 + " · dimineața")];
  await press("10:30"); const go = await until(() => find("Programează · ")); out["под кнопкой сказано, что заявка закроется"] = [text().includes(W.C3)]; go.fire("click"); go.fire("click"); const b = await one(c, 1); await calm();
  out["запись по заявке — одно поручение: визит и заявка в нём вместе"] = [sentN(c), b.op, b.ob, b.nou.la, b.nou.med]; await cerList(); out["в списке она ждёт, второй раз не записать"] = [cards1()[0].includes(W["S2/2"]), has(W.C12)];
  await raspuns(c, b.id, { cod: "ok", viz: { id: 540, c: "0c11d2e3" } }); out["записано — заявка уже среди закрытых"] = seg();
};
S["начали из заявки и ушли"] = async () => {
  const c = await clin({ rights: POL }), both = [CER(A("a1"), { rev: 5 }), CER(A("b2"), { rev: 2, nume: "Vera Exemplu", fise: [2] })]; await cereri(c, both); const form = async (n) => { await cerList(); const e = document.querySelectorAll(".cer")[n]; await [...e.walk()].find((x) => x.tag === "button" && clean(x).startsWith(W.C12)).fire("click"); await says(W.C1); await calm(); }, nota = () => document.querySelector("textarea");
  const nume = () => ["Ștefan Probă", "Vera Exemplu"].filter((x) => text().includes(x)); await form(0); const prima = nume(); await press("Dr. Ana"); await until(() => document.querySelector(".os"), "часы"); await press("10:30"); await until(nota, "заметка"); nota().value = "sună înainte"; document.querySelector("main.sc").fire("input", { type: "input", target: nota() }); await cereri(c, both, fresh1);
  await press(W["Z1/3"]); await calm(); const tab = [text().includes(W.C1), nota()?.value || ""]; await form(1); const alta = [nume(), nota()?.value || ""]; await form(0); out["начатая из заявки ждёт в ней: ни вкладка, ни соседняя заявка её не берут"] = [prima.length, tab, alta[0].join() !== prima.join(), alta[1], nume().join() === prima.join(), nota()?.value, !!find("Programează · ")];
};
S["вошли не с первого раза"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"), { rev: 5 })]); await cerList(); await press(W.C12); await press("Dr. Ana"); await until(() => document.querySelector(".os")); await press("10:30"); await press("Programează · "); const b = await one(c, 1);
  await raspuns(c, b.id, { cod: "ocupat", ore: [{ la: MAI + "T11:00", med: "ana" }] }); await cereri(c, [CER(A("a1"), { rev: 6, st: "sunat" })]); await sentList(); await press("11:00"); const b2 = await one(c, 2);
  out["час занят — новое поручение несёт ту же заявку"] = [b2.op, b2.ob.cer?.id, b2.in_loc === b.id];
};
S["заявку закрыли раньше записи"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"), { rev: 5 })]); await cerList(); await press(W.C12); await press("Dr. Ana"); await until(() => document.querySelector(".os")); await press("10:30"); await press("Programează · "); const b = await one(c, 1);
  await raspuns(c, b.id, { cod: "cerere_alta", acum: { cer: "refuzat" } }); await says(W.S14); const here = [text().includes(W.S14), text().includes(W["por/intrat"]) || text().includes(W.N11.split("{")[0])]; await sentList(); out["заявку закрыли в программе — отказ, а не «записано»"] = [...here, text().includes(W.S14), text().includes(W["cer/refuzat"]), c.n.rows.size];
};
S["чья фиша"] = async () => {
  const c = await clin({ rights: POL }); c.put("fise", "idx", "", { baza: 8, n: 1, urm: 0, total: 3 }, fresh1); c.put("fise", "idx", "8|0", { rand: [[1, "9f3a11c0", "Ștefan Probă", "+37360000001", 1990, "100", 0], [2, "9f3a11c1", "Vera Exemplu", "+37360000001", 1985, "101", 0], [3, "9f3a11c2", "Arhivat Exemplu", "+37360000003", 1970, "102", 1]] }, fresh1); c.pulse("fise");
  const got = []; for (const [nume, fise] of [["Proba Stefan", [1]], ["Ștefan Probă", [1, 2]], ["Ștefan Probă", [1, 9]], ["Arhivat Exemplu", [3]], ["Radu Probă", [1]], ["Ștefan Probă", [9]]]) {
    await cereri(c, [CER(A("a1"), { nume, fise })], fresh1); await cerList(); await press(W.C12); await calm(); got.push([has(W["N2/8"]) || text().includes(W["N2/8"]), document.querySelectorAll(".alr").map(clean).filter((x) => x.includes(W.C18)).map((x) => x.replace(W.C18, "").trim())]);
  }
  out["фиша выбрана сама — только одна, живая и с тем же именем; иначе выбирает человек"] = got;
};
S["заявки не стало"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"), { rev: 5 })]); await cerList(); await press(W.C12); await press("Dr. Ana"); await until(() => document.querySelector(".os")); await press("10:30"); await press("Programează · "); const b = await one(c, 1);
  await raspuns(c, b.id, { cod: "trecut" }); const again = async () => { await sentList(); await press(W.S32); await until(() => document.querySelector(".os")); await calm(); return [text().includes(W.C19), text().includes(W.S14), text().includes("refuzat")]; };
  await cereri(c, [CER(A("a1"), { rev: 7, st: "refuzat" }), CER(A("a2"))], fresh1); const shut = await again(); await cereri(c, [CER(A("a2"))], fresh1 + 1, { tot: 9 }); const cut = await again(); await cereri(c, [CER(A("a2"))], fresh1 + 2); const gone = await again();
  await press("11:00"); await press("Programează · "); const b2 = await one(c, 2); out["меняют невошедшее, а заявка закрыта, отрезана или стёрта — сказано, номер заявки в поручении цел"] = [shut, cut, gone, b2.ob.cer];
};
S["заявка сменилась под рукой"] = async () => {
  const c = await clin({ rights: POL }), was = CER(A("a1"), { nume: "Nou Exemplu", tel: "+37369000009", fise: undefined }); await cereri(c, [was]); await cerList(); await press(W.C12); await calm(); typeIn(W["N2/8"], "Nou Corectat"); typeIn(W["N2/4"], "069000008"); await press("Dr. Ana"); await until(() => document.querySelector(".os")); await press("10:30");
  const nota = () => document.querySelector("textarea"); nota().value = "sună înainte"; const form = () => [input(W["N2/8"]).value, input(W["N2/4"]).value, nota().value, [...document.querySelector(".os").walk()].filter((e) => e.a["aria-pressed"] === "true").map(clean)];
  await cereri(c, [{ ...was, rev: 2, nume: "Alt Nume", tel: "+37369000007", zi: LUNI, parte: "dupa_amiaza", motiv: "control", st: "sunat", fise: [1] }], fresh1); const f1 = form(); await cereri(c, [], fresh1 + 1); const f2 = form(), said = text().includes(W.C19);
  await press("Programează · "); const b = await one(c, 1); out["заявка сменилась и пропала — имя, номер, час и заметка на месте, так и ушли"] = [f1, f2, said, b.ob, b.nou.la, b.nou.nota];
};
S["обычное окно"] = async () => { const c = await clin({ rights: POL }); await press(W["Z1/3"]); await calm(); await press(W.F6); await calm(); out["обычная запись нового: номер пуст, о заявке ни слова"] = [input(W["N2/8"]).value, input(W["N2/4"]).value, text().includes(W.C3), !!document.querySelector(".vr"), !!document.querySelector(".mk")]; void c; };
S["новый пациент по заявке"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"), { nume: "Nou Exemplu", tel: "+37369000009", fise: undefined, motiv: "altceva", zi: LUNI, parte: "dupa_amiaza" }), CER(A("a2"), { nume: "Radu Probă", fise: [1] })]); await cerList(); await document.querySelectorAll(".cer")[0].querySelectorAll("button").find((x) => clean(x) === W.C12).fire("click"); await calm();
  const got = [input(W["N2/8"]).value, input(W["N2/4"]).value]; await press("Dr. Ana"); await press("Consultație"); await until(() => document.querySelector(".os")); const h1 = [...document.querySelector(".os").walk()].filter((e) => e.tag === "button").map(clean); await press("15:00"); await press("Programează · "); const b = await one(c, 1);
  out["без фиши — имя и номер из заявки, часы после полудня"] = [got, h1[0], b.ob]; await cerList(); const two = document.querySelectorAll(".cer")[1]; two.querySelectorAll("button").find((x) => clean(x) === W.C12).fire("click"); await calm();
  out["номер в чужой фише — она предложена, а не выбрана"] = [text().includes(W.C18), input(W["N2/8"]).value]; await press(W.C18); await calm(); out["выбрали её — нового не заводим"] = [text().includes(W.C18), text().includes(W["N2/8"])];
};
S["отметка из окна записи"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"))]); await cerList(); await press(W.C12); await calm(); await press(W["cer/nu_raspunde/m"]); const b = await one(c, 1); await calm(); out["отметили из окна записи — вернулись к списку"] = [b.nou, seg().length, cards1()[0].includes(W["S2/2"])];
  await cereri(c, [CER(A("a2"))]); await press(W.C12); await calm(); await cereri(c, [CER(A("a2"), { rev: 2, st: "programat" })]); out["заявку закрыли, пока записывали, — сказано"] = [text().includes(W.S14), text().includes(W["cer/refuzat/m"])];
};
S["врач"] = async () => {
  const c = await clin({ rights: ["fise", "zi:ana"], zi: { ana: { [AZI]: [VIZ(7, 1439)] } } }); await mai(); out["врач: раздела нет, карточку не спрашивали, списка звонков нет"] = [has(W.M1), N.log.some(([, b]) => b.includes("cereri"))]; await press(W.Z1); await calm(); out["врач: списка звонков нет"] = [seg()]; void c;
};
S["кому звонить"] = async () => {
  const at = real.now() - 7200e3, ap = (r, v) => ({ r, at, ...(v && { v }) }), p = (id, n) => ({ p: { id, c: "9f3a11c" + id, n, t: "+3736000000" + id } });
  const c = await clin({ rights: POL, zi: { ana: { [MAI]: [VIZ(5, 600, p(1, "Unu Proba")), VIZ(6, 660, { ...p(2, "Doi Proba"), ap: ap("ok") }), VIZ(7, 690, { ...p(3, "Trei Proba"), ap: ap("cant", "sms") }), VIZ(8, 540, { ...p(4, "Patru Proba"), ap: ap("noanswer") })] }, ion: { [MAI]: [VIZ(9, 570, p(5, "Cinci Proba")), VIZ(10, 615, { st: "arrived", ...p(6, "Sase Proba") }), VIZ(11, 720, { tip: "nota", p: undefined, nota: "x" }), VIZ(12, 730, { st: "cancelled", ...p(7, "Sapte Proba") })] } } });
  const d = await until(() => [...app().walk()].find((e) => (e.a["data-zi"] || "") === MAI)); await d.fire("click"); await calm(); const s1 = seg(); await press("De confirmat"); await calm(); const rows = () => document.querySelectorAll(".cf"), names = () => rows().map((e) => /(\w+) Proba/.exec(clean(e))[1]);
  out["кому звонить: порядок программы, только ждущие визиты"] = [s1, seg()[1], names()]; out["почему он наверху — сказано"] = rows().map((e) => { const x = e.querySelector(".atent") || e.querySelector(".bine"); return x ? clean(x) : ""; }).map((x) => x.replace(/\d\d:\d\d/, "HH:MM"));
  const row = (n) => rows().find((e) => clean(e).includes(n + " Proba")), call = row("Unu").querySelector(".sn"); const tel = call.a.href; call.fire("click"); await calm(); out["«Sună» — звонок телефона; ответ спрашивают только после него"] = [tel, sentN(c), clean(row("Unu")).includes(W.D14), rows().filter((e) => clean(e).includes(W.D15)).length];
  const y = row("Unu").querySelectorAll("button").find((x) => clean(x) === W.D15); y.fire("click"); y.fire("click"); const b = await one(c, 1); await calm(); out["ответ: тело — образец, одно поручение"] = [like(b, "suna: ok"), b.ob, b.era, b.nou, sentN(c)];
  out["ждёт программу: строка внизу, счёт меньше"] = [names(), seg()[1], clean(row("Unu")).includes(W["S2/2"])]; await raspuns(c, b.id, { cod: "ok" }); out["карточка дня прежняя — ответ уже виден"] = [names(), clean(row("Unu")).includes(W["por/intrat"])];
  await row("Patru").querySelectorAll("button").find((x) => clean(x) === W["D15/3"]).fire("click"); const b2 = await one(c, 2); out["«Anulează bifa» — пустой ответ"] = [b2.nou, b2.ob.viz.id];
  row("Cinci").querySelector(".sn").fire("click"); await calm(); ahead += 61000; for (const f of on.visibilitychange) { doc.hidden = true; f(); } ahead += 120000; mono += 120000; doc.hidden = false; for (const f of on.visibilitychange) f(); await says(W.P8); const hid = text().includes("Proba"); await typed("402917"); await calm();
  out["звонок дольше минуты: замок, а после PIN вопрос на месте"] = [hid, clean(row("Cinci")).includes(W.D14), seg()[1].endsWith("*")];
  await press("Toate"); out["«Toate» — прежний день"] = [rows().length, !!document.querySelector(".rx")];
};
S["звонить некому"] = async () => {
  const c = await clin({ rights: POL, zi: { ana: { [MAI]: [VIZ(5, 600, { ap: { r: "ok", at: real.now() } })] } } }); const d = await until(() => [...app().walk()].find((e) => (e.a["data-zi"] || "") === MAI)); await d.fire("click"); await calm(); await press("De confirmat"); await calm(); out["всех обзвонили — сказано"] = [text().includes(W.D13), document.querySelectorAll(".cf").length]; void c;
};
S["меню открыто"] = async () => { const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"))]); await mai(); const was = clean(find(W.M1)), tabs = document.querySelector(".tabs"), put = tabs.replaceChildren, seen = [];
  // сразу за сменой значка: следующий опрос подтянул бы число и сам
  tabs.replaceChildren = function (...k) { put.apply(this, k); if (badge() === "2") queueMicrotask(() => seen.push(clean(find(W.M1)))); }; await cereri(c, [CER(A("a1")), CER(A("a2"))]); out["меню открыто — число растёт вместе со значком"] = [was, seen[0], badge()]; };
S["печатают имя"] = async () => {
  const c = await clin({ rights: POL }), nou = CER(A("a1"), { nume: "Nou Exemplu", tel: "+37369000009", fise: undefined }); await cereri(c, [nou]); await cerList(); await press(W.C12); await calm(); typeIn(W["N2/8"], "Nou Exe");
  let el = input(W["N2/8"]), moved1 = 0; while (el && !el.kids.some((k) => clean(k).includes(W["N2/4"]))) el = el.parentElement; const own = el.parentElement, put = own.replaceChildren; own.replaceChildren = function (...k) { moved1 += 1; return put.apply(this, k); };
  await cereri(c, [nou, CER(A("a2"))]); const calm1 = moved1; await cereri(c, [{ ...nou, fise: [1] }]); out["пришла чужая заявка — поле, где печатают, не трогали; нашлась фиша — предложена, набранное цело"] = [calm1, moved1 > 0, text().includes(W.C18), input(W["N2/8"]).value];
};
S["отменили с телефона"] = async () => {
  const c = await clin({ rights: POL, zi: { ana: { [MAI]: [VIZ(5, 600), VIZ(6, 660)] } } }); await openViz(MAI, 5); await press(W["V3/4"]); await says(W.V9); await press(W.V10); const b = await one(c, 1);
  const d = async () => { await press(W.Z1); await calm(); await (await until(() => [...app().walk()].find((e) => (e.a["data-zi"] || "") === MAI))).fire("click"); await calm(); if (!document.querySelector(".cf")) await press("De confirmat"); await calm(); return [document.querySelectorAll(".cf").length, seg()[1]]; };
  const wait1 = await d(); await raspuns(c, b.id, { cod: "ok" }); out["отменён с этого телефона — звонить незачем, хотя карточка дня прежняя"] = [wait1, await d()];
};
S["старая программа"] = async () => {
  const c = await clin({ rights: POL }); await cereri(c, [CER(A("a1"))]); await says1(c, 0); await cerList(); out["программа поручений не понимает — видно, но не нажать"] = [text().includes(W.Z11), has(W.C12), !!menuBtn(A("a1")), !!find(W.V3, "a")];
};
S["карточки ещё нет"] = async () => { const c = await clin({ rights: POL }); await cerList(); out["программа карточки не прислала — не «заявок нет»"] = [text().includes(W.C5), text().includes(W.C4)]; void c; };
""" + 'const says1 = async (c, n) => { c.told = { v: n ? { porunci: n } : { zi: 1 } }; await until(() => { N.every[20000](); return phones()[0].porunci === n; }, "слово программы"); await calm(); };\n' + r"""
S["день словом"] = async () => { for (const k of Object.keys(out)) out[k] = JSON.parse(JSON.stringify(out[k]).replaceAll(MAI, "MÂINE")); };
""" + ts._TAIL

_CER_WANT = {
    "значок считает новые заявки": ["", "1"],
    "пункт меню — с числом новых": ["Cereri 1"],
    "открытые: три строки, у каждой своё состояние": [[True, True, False, True, False, "nouă"], [False, False, True, False, True, "nu răspunde ×2"], [False, True, False, True, False, "am sunat"]],
    "день и часть дня с часами, причина, откуда пришла": [True] * 7,
    "кнопки «отказать» нет": [None, []],
    "закрытые — только читать, отрезанное видно": [["Deschise · 3 *", "Închise · 6"], ["Deschise · 3", "Închise · 6 *"], 3, False, False, False, True, True],
    "заявок нет — сказано словом, значка нет": [True, ""],
    "отметка: четыре кнопки; тело — образец; два нажатия — одно поручение": [
        ["Am sunat", "Nu răspunde", "Pacientul a renunțat", "Cerere falsă"], True, {"cer": {"id": A("a1"), "rev": 3}}, {"cer": "sunat"}, 1],
    "ждёт ответа: слово вместо состояния, кнопок нет, новой уже не считается": [True, False, False, ""],
    "программа ответила, а карточка прежняя — состояние уже новое": [True, False, False],
    "«falsă» переспрашивает": [1, True],
    "передумал — ничего не ушло; подтвердил — ушло с новой правкой": [1, {"cer": {"id": A("a1"), "rev": 4}}, {"cer": "fals"}],
    "решили в клинике — отказ назван и сказано, что с ней сейчас": [True],
    "окно знает заявку: пациент, день, услуга и только нужные часы": [True, True, True, True, "09:00", "11:45", True, True],
    "начатая из заявки ждёт в ней: ни вкладка, ни соседняя заявка её не берут": [1, [False, ""], True, "", True, "sună înainte", True],
    "под кнопкой сказано, что заявка закроется": [True],
    "запись по заявке — одно поручение: визит и заявка в нём вместе": [1, "programeaza", {"pac": {"id": 1, "c": "9f3a11c0"}, "cer": {"id": A("a1"), "rev": 5}}, "MÂINET10:30", "ana"],
    "в списке она ждёт, второй раз не записать": [True, False],
    "записано — заявка уже среди закрытых": ["Deschise · 0 *", "Închise · 1"],
    "час занят — новое поручение несёт ту же заявку": ["programeaza", A("a1"), True],
    "заявку закрыли в программе — отказ, а не «записано»": [True, False, True, True, 1],
    "фиша выбрана сама — только одна, живая и с тем же именем; иначе выбирает человек": [
        [False, []], [True, ["Ștefan Probă · dosar 100", "Vera Exemplu · dosar 101"]], [True, ["Ștefan Probă · dosar 100"]], [True, ["Arhivat Exemplu · dosar 102 · în arhivă"]],
        [True, ["Ștefan Probă · dosar 100"]], [True, []]],
    "меняют невошедшее, а заявка закрыта, отрезана или стёрта — сказано, номер заявки в поручении цел": [
        [False, True, True], [False, False, False], [True, False, False], {"id": A("a1"), "rev": 5}],
    "заявка сменилась и пропала — имя, номер, час и заметка на месте, так и ушли": [
        ["Nou Corectat", "069000008", "sună înainte", ["10:30"]], ["Nou Corectat", "069000008", "sună înainte", ["10:30"]], True,
        {"nou_pac": {"nume": "Nou Corectat", "tel": "+37369000008"}, "cer": {"id": A("a1"), "rev": 2}}, "MÂINET10:30", "sună înainte"],
    "обычная запись нового: номер пуст, о заявке ни слова": ["", "", False, False, False],
    "без фиши — имя и номер из заявки, часы после полудня": [["Nou Exemplu", "0690 00 009"], "15:00", {"nou_pac": {"nume": "Nou Exemplu", "tel": "+37369000009"}, "cer": {"id": A("a1"), "rev": 1}}],
    "номер в чужой фише — она предложена, а не выбрана": [True, "Radu Probă"],
    "выбрали её — нового не заводим": [False, False],
    "отметили из окна записи — вернулись к списку": [{"cer": "nu_raspunde"}, 2, True],
    "заявку закрыли, пока записывали, — сказано": [True, False],
    "врач: раздела нет, карточку не спрашивали, списка звонков нет": [False, False],
    "врач: списка звонков нет": [[]],
    "кому звонить: порядок программы, только ждущие визиты": [["Toate · 6 *", "De confirmat · 4"], "De confirmat · 4 *", ["Trei", "Cinci", "Unu", "Patru", "Doi"]],
    "почему он наверху — сказано": ["nu poate veni · SMS", "", "", "nu răspunde · HH:MM", "confirmată · HH:MM"],
    "«Sună» — звонок телефона; ответ спрашивают только после него": ["tel:+37360000001", 0, True, 1],
    "ответ: тело — образец, одно поручение": [True, {"viz": {"id": 5, "c": "77aa01f5"}}, {"la": "MÂINET10:00"}, {"suna": "ok"}, 1],
    "ждёт программу: строка внизу, счёт меньше": [["Trei", "Cinci", "Patru", "Unu", "Doi"], "De confirmat · 3 *", True],
    "карточка дня прежняя — ответ уже виден": [["Trei", "Cinci", "Patru", "Unu", "Doi"], True],
    "«Anulează bifa» — пустой ответ": [{"suna": ""}, 8],
    "звонок дольше минуты: замок, а после PIN вопрос на месте": [False, True, True],
    "«Toate» — прежний день": [0, True],
    "всех обзвонили — сказано": [True, 1],
    "меню открыто — число растёт вместе со значком": ["Cereri 1", "Cereri 2", "2"],
    "пришла чужая заявка — поле, где печатают, не трогали; нашлась фиша — предложена, набранное цело": [0, True, True, "Nou Exe"],
    "отменён с этого телефона — звонить незачем, хотя карточка дня прежняя": [[1, "De confirmat · 1 *"], [1, "De confirmat · 1 *"]],
    "программа поручений не понимает — видно, но не нажать": [True, False, False, True],
    "программа карточки не прислала — не «заявок нет»": [False, True],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}

_NOTIF_RUN = _FROM + _COMMON + r"""
const KEY = seal.b64(new Uint8Array(65).fill(4)), ALT = seal.b64(new Uint8Array(65).fill(5)); page.push = KEY;
/** Браузер с уведомлениями и сервер подписок: адрес у телефона один на все его клиники. */
let B, V;
function phone1({ perm = "default", say1 = "granted" } = {}) {
  B = { asked: 0, sub: null, made: 0, gone: 0 }; V = { subs: new Set(), keep: false, off: "", log: [] };
  globalThis.PushManager = class {}; globalThis.Notification = { permission: perm, requestPermission: async () => { B.asked += 1; return Notification.permission = say1; } };
  const sub = (key) => { B.made += 1; const s = { options: { applicationServerKey: key.buffer }, toJSON: () => ({ endpoint: "https://push.example/" + B.made, keys: { p256dh: "p", auth: "a" } }), unsubscribe: async () => { B.gone += 1; if (B.sub === s) B.sub = null; return true; } }; return s; };
  const reg = { pushManager: { getSubscription: async () => B.sub, subscribe: async ({ applicationServerKey: k, userVisibleOnly }) => { if (!userVisibleOnly) throw new Error("silent"); return B.sub ||= sub(k); } } };
  nav.serviceWorker = { register: async () => reg, ready: Promise.resolve(reg), getRegistration: async () => reg }; B.other = () => { B.sub = sub(seal.unb64(ALT, 65)); };
}
const cloud = globalThis.fetch; globalThis.fetch = async (url, o) => {
  const door = url.replace("/app/api/", ""), body = o.body ? JSON.parse(o.body) : null;
  if (!door.startsWith("phone/push")) { if (door === "phone/off") { V?.subs.delete(body.phone); const r = await cloud(url, o); return { status: r.status, json: async () => ({ ...(await r.json()), keep: V ? V.keep || V.subs.size > 0 : false }) }; } return cloud(url, o); }
  V.log.push([door, body]); if (N.down) throw new TypeError("net"); if (V.off) return say(V.off);
  if (door === "phone/push/off") { V.subs.clear(); return ok({ keep: V.keep }); }
  if (!body.auto) for (const id of Object.keys(N.phones)) V.subs.add(id);
  return ok({ on: V.subs.size > 0 });
};
const notif = async () => { doc.removeEventListener ||= () => {}; await mai(); await press(W["M1/3"]); await calm(); }, sw = () => [...app().walk()].find((e) => e.a.role === "switch"), is = () => [sw().a["aria-checked"], "disabled" in sw().a, clean(sw()).includes(W["M14/2"])], tap = async () => { await sw().fire("click"); await calm(); }, back1 = async () => { for (const f of on.visibilitychange) f(); await calm(); };
S["включил и выключил"] = async () => {
  phone1(); await clin({ rights: POL }); const entry = [B.asked, B.made, V.log.length]; await notif(); out["при входе и на экране разрешения не просят"] = [entry, B.asked, is()];
  await tap(); out["включил: разрешение — в нажатии, подписан сервер, выключатель включён"] = [B.asked, V.log.map(([d, b]) => [d, b.auto, b.phone.startsWith("t_")]), is()];
  await mai(); await notif(); out["открыл снова — включено, второй раз не просят"] = [is(), B.asked, V.log.at(-1)[1].auto]; await tap(); out["выключил: сервер снят, подписка браузера снята"] = [is(), V.log.at(-1)[0], B.gone, V.subs.size, B.sub]; out["отметка в строке телефона — число"] = [phones()[0].notif];
};
S["подписка нужна кабинету"] = async () => { phone1(); await clin({ rights: POL }); V.keep = true; await notif(); await tap(); await tap(); out["кабинет ещё подписан — браузер не трогаем"] = [is()[0], V.subs.size, B.gone, !!B.sub]; };
S["отказал"] = async () => {
  phone1({ say1: "denied" }); await clin({ rights: POL }); await notif(); await tap(); out["отказал: сказано, где включить; нажать больше нельзя"] = [is(), text().includes(W.M16), V.log.length]; await tap(); await mai(); await notif(); out["второй раз не спрашивают"] = [B.asked, is()];
  Notification.permission = "granted"; await back1(); out["разрешил в настройках — можно нажать, само не включилось"] = [is(), text().includes(W.M16), V.subs.size];
};
S["закрыл вопрос"] = async () => { phone1({ say1: "default" }); await clin({ rights: POL }); await notif(); await tap(); out["закрыл вопрос браузера — выключено, нажать можно"] = [is(), text().includes(W["M16/3"]), V.log.length]; };
S["отозвал"] = async () => {
  phone1(); await clin({ rights: POL }); await notif(); await tap(); const was = is()[0]; Notification.permission = "denied"; await back1(); out["отозвал в телефоне — выключатель показывает «выключено»"] = [was, is(), text().includes(W.M16)];
  Notification.permission = "granted"; await back1(); out["вернул разрешение — снова включено без нажатия"] = [is()[0], B.asked];
  V.subs.clear(); await back1(); out["сервер подписку забыл — выключено и сказано"] = [is()[0], text().includes(W.M17)];
};
S["адрес сменился"] = async () => { phone1(); const c = await clin({ rights: POL }); await notif(); await tap(); B.other(); const n = V.log.length; await mai(); await notif(); out["ключ сервера или адрес сменился — подписка новая, сервер знает"] = [B.gone, V.log.length > n, V.log.at(-1)[1].endpoint === B.sub.toJSON().endpoint, is()[0]]; void c; };
S["сервер отказал"] = async () => {
  phone1(); await clin({ rights: POL }); V.off = "unknown"; await notif(); await tap(); out["сервер не взял — не говорим, что включено"] = [is()[0], text().includes(W.Z13), phones()[0].notif ?? 0]; V.off = ""; await tap(); N.down = true; await tap(); out["выключить без связи не вышло — остаётся включено и сказано"] = [is()[0], text().includes(W.P12), phones()[0].notif]; N.down = false;
};
S["вторая клиника"] = async () => {
  phone1(); await clin({ rights: POL }); await notif(); await tap(); await place("c2", "Clinica Doi", "BBBB2222", (c) => { c.grant(["fise", "zi:ana"]); c.pulses(); }); await first("BBBB2222", "135790"); browser(); await calm(); await notif();
  out["вторая клиника на телефоне: сама не включена, выключатель об этом говорит"] = [is()[0], V.subs.size, B.asked]; await tap(); out["включил — приходят обе, браузер не переспрашивали зря"] = [is()[0], V.subs.size, phones().map((p) => p.notif)];
  await mai(); await press(W.M2); await says(W.M3); await press(W.M2); await until(() => phones().length === 1, "стёрта"); await calm(); out["стёрли одну — подписка второй цела"] = [V.subs.size, B.gone, !!B.sub];
};
S["стёрли последнюю"] = async () => { phone1(); await clin({ rights: POL }); await notif(); await tap(); await mai(); await press(W.M2); await says(W.M3); await press(W.M2); await until(() => phones().length === 0, "стёрта"); await calm(); out["стёрли последнюю клинику — подписки браузера нет"] = [B.gone, B.sub]; };
S["браузер не умеет"] = async () => { phone1(); delete globalThis.PushManager; await clin({ rights: POL }); await notif(); out["браузер не умеет — сказано, выключатель закрыт"] = [is(), text().includes(W.M15)]; };
S["сервер занят"] = async () => { phone1(); await clin({ rights: POL }); await notif(); await tap(); const got = []; for (const code of ["depozit_off", "slow_down"]) { V.off = code; await mai(); await notif(); got.push(is()[0], text().includes(W.M17)); } out["сервер занят — включённое не названо выключенным"] = got; };
S["браузер молчит"] = async () => {
  phone1(); await clin({ rights: POL }); await notif(); await tap(); let asked = 0; B.sub.unsubscribe = () => { asked += 1; return new Promise(() => {}); }; const plain1 = globalThis.setTimeout; globalThis.setTimeout = (f, ms) => (ms === 4000 ? real.set(f, 300) : plain1(f, ms));
  await mai(); await press(W.M2); await says(W.M3); await press(W.M2); await until(() => phones().length === 0, "стёрта"); await calm(); globalThis.setTimeout = plain1; out["браузер не ответил на отписку — картотека всё равно стёрта"] = [asked, phones().length];
};
S["ключа сервера нет"] = async () => { phone1(); page.push = ""; await clin({ rights: POL }); await mai(); out["у сервера нет ключа — пункта нет"] = [has(W["M1/3"])]; page.push = KEY; };
S["iPhone"] = async () => {
  phone1(); world(); await place("c1", "Clinica Unu", "AAAA1111"); nav.userAgent = "iPhone"; open(); await calm(); out["iPhone закрыт на сервере — ни приложения, ни уведомлений"] = [text().includes(W.L15), has(W["M1/3"]), B.asked]; page.ios = "1"; nav.standalone = true;
  await clin({ rights: POL }); await notif(); await tap(); const was = is()[0]; B.sub = null; const n = B.made; await mai(); await notif(); out["iPhone открыт: подписка — только из нажатия"] = [was, is()[0], B.made - n, text().includes(W.M17)]; page.ios = "0"; nav.userAgent = "Android"; delete nav.standalone;
};
""" + ts._TAIL

_OFF, _ON = ["false", False, False], ["true", False, True]
_NOTIF_WANT = {
    "при входе и на экране разрешения не просят": [[0, 0, 0], 0, _OFF],
    "включил: разрешение — в нажатии, подписан сервер, выключатель включён": [1, [["phone/push", False, True]], _ON],
    "открыл снова — включено, второй раз не просят": [_ON, 1, True],
    "выключил: сервер снят, подписка браузера снята": [_OFF, "phone/push/off", 1, 0, None],
    "отметка в строке телефона — число": [0],
    "кабинет ещё подписан — браузер не трогаем": ["false", 0, 0, True],
    "отказал: сказано, где включить; нажать больше нельзя": [["false", True, False], True, 0],
    "второй раз не спрашивают": [1, ["false", True, False]],
    "разрешил в настройках — можно нажать, само не включилось": [_OFF, False, 0],
    "закрыл вопрос браузера — выключено, нажать можно": [_OFF, True, 0],
    "отозвал в телефоне — выключатель показывает «выключено»": ["true", ["false", True, False], True],
    "вернул разрешение — снова включено без нажатия": ["true", 1],
    "сервер подписку забыл — выключено и сказано": ["false", True],
    "ключ сервера или адрес сменился — подписка новая, сервер знает": [1, True, True, "true"],
    "сервер не взял — не говорим, что включено": ["false", True, 0],
    "выключить без связи не вышло — остаётся включено и сказано": ["true", True, 1],
    "вторая клиника на телефоне: сама не включена, выключатель об этом говорит": ["false", 1, 1],
    "включил — приходят обе, браузер не переспрашивали зря": ["true", 2, [1, 1]],
    "стёрли одну — подписка второй цела": [1, 0, True],
    "стёрли последнюю клинику — подписки браузера нет": [1, None],
    "браузер не умеет — сказано, выключатель закрыт": [["false", True, False], True],
    "сервер занят — включённое не названо выключенным": ["true", False, "true", False],
    "браузер не ответил на отписку — картотека всё равно стёрта": [1, 0],
    "у сервера нет ключа — пункта нет": [False],
    "iPhone закрыт на сервере — ни приложения, ни уведомлений": [True, False, 0],
    "iPhone открыт: подписка — только из нажатия": ["true", "false", 0, True],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}


# Начатое из заявки и из невошедшего: пока их не закрыли, смена клиники о нём спрашивает, потом — нет.
_LEFT_RUN = ts._MOVE_RUN.partition('S["одна клиника"] = ')[0] + _COMMON + r"""
/** Нажатие доходит и до экрана: в стенде оно само не поднимается. */
const apasa = async (e) => { e.closest = (q) => { for (let x = e; x; x = x.parentElement) if (q.split(", ").some((k) => (k[0] === "." ? (x.a.class || "").split(" ").includes(k.slice(1)) : x.tag === k))) return x; return null; }; const main = document.querySelector("main.sc"); await e.fire("click"); main.fire("click", { type: "click", target: e }); await calm(); };
const tapOn = async (w) => apasa(await until(() => find(w), "кнопка " + w)), asks = async () => { await list(); await pick("Clinica Doi"); const q = !!sheet(); if (q) await press(W["M20/5"]); else await back(); await calm(); return q; };
const start = async (n = 0) => { const { c } = await two({ c1: { rights: POL } }); await cereri(c, [CER(A("a1"), { rev: 5 })], n); await cerList(); await press(W.C12); await says(W.C1); await calm(); return c; }, hour1 = async () => { await tapOn("Dr. Ana"); await until(() => document.querySelector(".os"), "часы"); await tapOn("10:30"); };

S["отметка"] = async () => { const c = await start(); await apasa(await until(() => [...app().walk()].find((e) => e.a["data-k"] === "m.sunat." + A("a1")), "отметка")); const b = await one(c, 1); await tab("Z1"); await calm(); out["позвонили и отметили из формы — о записи, которой нет, не спрашивают"] = [b.nou.cer, await asks()]; };
S["отметка, а запись начата"] = async () => { const c = await start(); await hour1(); await apasa([...app().walk()].find((e) => e.a["data-k"] === "m.sunat." + A("a1"))); await one(c, 1); await tab("Z1"); await calm(); out["позвонили, а запись начата — она цела"] = await asks(); };
S["отметка закрыла"] = async () => { const c = await start(); await hour1(); await apasa([...app().walk()].find((e) => e.a["data-k"] === "m.fals." + A("a1"))); await tapOn(W["cer/fals/m"]); const b = await one(c, 1); await tab("Z1"); await calm(); out["заявку закрыли из заполненной формы — вопроса нет, хотя список ещё прежний"] = [b.nou.cer, await asks()]; };
S["закрыли в клинике"] = async () => {
  const c = await start(); await hour1(); await tab("Z1"); await calm(); const before = await asks(); await cereri(c, [CER(A("a1"), { rev: 6, st: "sunat" })], fresh1); const sunat = await asks(); await cereri(c, [CER(A("a1"), { rev: 7, st: "refuzat" })], fresh1 + 1); const shut = await asks(); await cereri(c, [], fresh1 + 2); out["начатая из заявки: спрашивают, пока заявка открыта"] = [before, sunat, shut, await asks()];
};
S["список отрезан"] = async () => { const c = await start(); await hour1(); await tab("Z1"); await calm(); await cereri(c, [CER(A("b2"))], fresh1, { tot: 9 }); out["список отрезан, заявки в нём не видно — спрашивают"] = await asks(); };
S["записали из заявки"] = async () => {
  const c = await start(); await hour1(); await tab("Z1"); await calm(); await cerList(); await press(W.C12); await calm(); const go = await until(() => find("Programează · ")); await go.fire("click"); await one(c, 1); await calm(); await tab("Z1"); await calm(); out["из заявки записали — спрашивать не о чем"] = await asks();
};
S["невошедшее"] = async () => {
  const c = await start(); await hour1(); await (await until(() => find("Programează · "))).fire("click"); const b = await one(c, 1); await raspuns(c, b.id, { cod: "ocupat", ore: [] }); await sentList(); await press(W.S32); await says(W.N1); await calm(); await hour1(); await tab("Z1"); await calm(); const before = await asks();
  await sentList(); await press(W.S32); await calm(); const back1 = !!find("Programează · "); await tab("Z1"); await calm(); await sentList(); await press(W["Z14/3"]); await calm(); await tab("Z1"); await calm(); out["начатая из невошедшего ждёт в нём; его закрыли — вопроса нет"] = [before, back1, await asks()];
};
""" + ts._TAIL

_LEFT_WANT = {
    "позвонили и отметили из формы — о записи, которой нет, не спрашивают": ["sunat", False],
    "позвонили, а запись начата — она цела": True,
    "заявку закрыли из заполненной формы — вопроса нет, хотя список ещё прежний": ["fals", False],
    "начатая из заявки: спрашивают, пока заявка открыта": [True, True, False, False],
    "список отрезан, заявки в нём не видно — спрашивают": True,
    "из заявки записали — спрашивать не о чем": False,
    "начатая из невошедшего ждёт в нём; его закрыли — вопроса нет": [True, True, False],
    "ни на одном экране нет false, undefined, null и пустых скобок": [],
    "отказов, которых никто не ждал, нет": [],
}


def suite_left(res: Result) -> None:
    """Вопрос перед сменой клиники называет только ту запись, которую ещё можно открыть."""
    if res.ok("якорь: мир двух клиник на месте", "async function two(" in _LEFT_RUN and "process.stdout.write" in ts._TAIL and 'S["одна клиника"]' not in _LEFT_RUN):
        ts._play(res, _LEFT_RUN, _LEFT_WANT, "начатое из заявки")


def suite_cereri(res: Result) -> None:
    """Каждое нажатие — одно поручение с телом по договору; до ответа программы заявка и визит ждут."""
    if res.ok("якорь: сцены поручений на месте", "async function clin(" in _FROM and "process.stdout.write" in ts._TAIL):
        ts._play(res, _CER_RUN, _CER_WANT, "заявки")


def suite_notif(res: Result) -> None:
    """Выключатель показывает то, что есть; разрешение спрашивают только в нажатии и один раз."""
    if res.ok("якорь: сцены поручений на месте", "async function clin(" in _FROM and "process.stdout.write" in ts._TAIL):
        ts._play(res, _NOTIF_RUN, _NOTIF_WANT, "уведомления")


def _find(d: dict, key: str) -> list:
    """Список допустимых значений поля в договоре поручений."""
    return next(v[key] for v in d.values() if isinstance(v, dict) and isinstance(v.get(key), list))


def suite_words(res: Result) -> None:
    """Слова есть у каждого ключа, в том числе собранного на ходу; разметки нет; выключенная опция ничего не добавляет."""
    t, src = tp.tel_text.T, {n: tp._src(tel_page.JS[n]) for n in ("cer", "notif", "zi")}
    keys = {a or b for s in (src["cer"], src["notif"]) for a, b in re.findall(r"\bt\.([A-Z]\d+)\b|\"([A-Z]\d+(?:/\d)?)\"", s)}
    res.ok("якорь: ключи нашлись", len(keys) > 25, str(len(keys)))
    res.check("у каждого ключа есть слово", sorted(keys - set(t)), [])
    marks = _find(ts.WIRE, "cer")
    need = {f"cer/{s}" for s in ("noua", "programat", *marks)} | {f"cer/{s}/{x}" for s in marks for x in "mt"}
    need |= {"parte/" + x for x in ("dimineata", "pranz", "dupa_amiaza", "oricand")} | {"motiv/" + x for x in ("consultatie", "durere", "igienizare", "control", "altceva")}
    need |= {"src/app", "src/qr", "src/site"}
    res.check("слова состояний, отметок, частей дня и причин есть", sorted(need - set(t)), [])
    res.check("разметка только узлами", [n for n, s in src.items() if re.search(r"innerHTML|insertAdjacent|outerHTML", s)], [])
    res.check("разрешение просит одно место, и оно в нажатии", [(n, s.count("requestPermission")) for n, s in src.items() if "requestPermission" in s], [("notif", 1)])
    page = tp._page_data(tel_page.page())
    res.check("страница несёт открытый ключ подписки", page["push"], push.public_key())
    res.check("в коде телефон сотрудника выключен", phones.ON, False)


SUITES = [
    ("Телефон сотрудника: заявки и кому звонить в node", suite_cereri),
    ("Телефон сотрудника: начатая из заявки запись и смена клиники", suite_left),
    ("Телефон сотрудника: уведомления в node", suite_notif),
    ("Телефон сотрудника: слова заявок и уведомлений", suite_words),
]
