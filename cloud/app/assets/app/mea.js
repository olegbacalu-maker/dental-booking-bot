// «Clinica mea» собирается из памяти телефона; серверу уходит только вопрос о состоянии заявки, как со страницы заявки.
(function () {
  "use strict";
  const dp = window.dp, dpv = window.dpv, DAY = 86400000, ASK_MS = 8000;
  if (location.pathname === "/app") {
    if (dp.clinics().length) location.replace("/app/mea");
    return;
  }
  const LIVE = ["wait", "open"], KNOWN = [...LIVE, "booked", "closed", "unread", "expired", "gone"];
  // эти заявки сервер считает в пределе «одна в сутки»
  const COUNTED = [...LIVE, "booked"];
  const LOCALE = { ro: "ro-RO", ru: "ru-RU" }, LANGS = ["ro", "ru"];
  const $ = (id) => document.getElementById(id);
  const all = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const two = (n) => String(n).padStart(2, "0");

  let shown = "", asking = false, pushed = false, after = null;

  const card = () => all("section[data-cod]").find((el) => el.dataset.cod === shown);
  const nameOf = (x) => { const el = all("section[data-cod]").find((s) => s.dataset.cod === x.c); return el ? el.dataset.nume : x.n; };
  /** Заявки клиники, новые сверху; неотправленная старше суток — уже ничья: повторить её с тем же номером нельзя. */
  const known = (code) => dp.sent().filter((r) => r.c === code && (r.st !== "unsure" || Date.now() - r.at < DAY)).reverse();
  /** На экране: записанная заявка уже стоит выше визитом. */
  const mine = (code) => known(code).filter((r) => !(r.st === "booked" && dpv && dpv.ahead(code)));

  const daysTo = (d) => Math.round((new Date(d).setHours(12, 0, 0, 0) - new Date().setHours(12, 0, 0, 0)) / DAY);
  /** «azi, 10:12», «mâine, 10:12», а дальше суток — «sâmbătă, 09.01». */
  function when(ms, l, sep = ", ") {
    const d = new Date(ms), n = daysTo(d);
    const near = new Intl.RelativeTimeFormat(LOCALE[l], { numeric: "auto" }).format(n, "day");
    return Math.abs(n) < 2 ? `${near}${sep}${two(d.getHours())}:${two(d.getMinutes())}` : dated(d, l);
  }
  const dated = (d, l) => `${d.toLocaleDateString(LOCALE[l], { weekday: "long" })}, ${two(d.getDate())}.${two(d.getMonth() + 1)}`;

  function paint(el, r) {
    all("[data-st]", el).forEach((x) => { x.hidden = !x.dataset.st.split(" ").includes(r.st); });
    // полдень, а не полночь: в другом поясе телефона вышел бы соседний день
    const day = new Date((/^\d{4}-\d\d-\d\d$/.test(r.zi) ? r.zi : "") + "T12:00:00"), dayOk = !isNaN(day);
    el.querySelector("[data-zi]").hidden = !dayOk;
    el.querySelector("[data-fara]").hidden = dayOk;
    all("[data-parte]", el).forEach((x) => { x.hidden = x.dataset.parte !== r.parte; });
    const at = Number(r.at) || 0, again = Math.ceil((at + DAY) / 60000) * 60000, own = card();
    el.querySelector("[data-at]").hidden = !at;
    el.querySelector("[data-noua]").hidden = !COUNTED.includes(r.st) || again <= Date.now() || !own || !own.querySelector(".ask");
    for (const l of LANGS) {
      if (dayOk) el.querySelector(`[data-${l}]`).textContent = dated(day, l);
      el.querySelector(`[data-at-${l}]`).textContent = when(at, l);
      el.querySelector(`[data-noua-${l}]`).textContent = when(again, l, l === "ru" ? " с " : ", ");
    }
  }

  function chips(clinics) {
    // выбранная становится первой в памяти, а кнопки стоят на месте — по алфавиту
    const list = clinics.slice().sort((a, b) => nameOf(a).localeCompare(nameOf(b), "ro") || (a.c < b.c ? -1 : 1)), names = list.map(nameOf);
    $("alege").hidden = list.length < 2;
    $("alege").replaceChildren(...list.map((x, i) => {
      const b = $("model").querySelector("button").cloneNode(true), el = all("section[data-cod]").find((s) => s.dataset.cod === x.c);
      const twin = names.filter((n) => n === names[i]).length > 1;      // филиалы носят одно имя
      b.textContent = (names[i] || x.c) + (twin && el ? " · " + el.dataset.loc : "");
      b.classList.toggle("on", x.c === shown);
      b.setAttribute("aria-pressed", String(x.c === shown));
      b.addEventListener("click", () => {
        shown = x.c;
        dp.keep(x.c, "");
        $("veste").firstElementChild.hidden = true;
        draw();
        $("alege").querySelector(".on").focus();
      });
      return b;
    }));
    const on = $("alege").querySelector(".on");
    if (on) $("alege").scrollLeft = on.offsetLeft - $("alege").offsetLeft - 16;      // ряд длиннее экрана: выбранная видна
  }

  function draw() {
    const list = dp.clinics();
    if (!list.some((x) => x.c === shown)) shown = list.length ? list[0].c : "";
    all("[data-cod]").forEach((el) => { el.hidden = el.dataset.cod !== shown; });
    $("gol").classList.toggle("on", !shown);
    $("lipsa").hidden = !shown || !!card();
    if (!$("lipsa").hidden) name($("lipsa"), "");
    if (dpv) dpv.draw(shown);
    chips(list);
    const rows = shown ? mine(shown) : [];
    $("cereri").hidden = !rows.length;
    $("lista").replaceChildren(...rows.map((r) => {
      const el = $("model").querySelector("article").cloneNode(true);
      el.setAttribute("data-id", r.id);
      paint(el, r);
      return el;
    }));
    $("scoate").hidden = !shown;
    $("pune").hidden = !shown;
    const onIphone = navigator.maxTouchPoints > 1;
    $("qr").hidden = navigator.standalone === true;     // камера открывает Safari, а у значка память своя
    $("ios").hidden = navigator.standalone !== true;
    $("safari").hidden = !shown || navigator.standalone !== false || !onIphone;
  }

  /** Имя показанной клиники в обе языковые версии слов `root`. */
  function name(root, slot) {
    const own = dp.clinics().find((x) => x.c === shown), called = own ? nameOf(own) : "";
    for (const l of LANGS) root.querySelector(`[data-${slot}${l}]`).textContent = called || root.getAttribute("data-fara-" + l);
  }

  // ---------- состояние заявок ----------

  /** "" — ответа нет, показанное остаётся. */
  async function stateOf(id) {
    const stop = new AbortController(), t = setTimeout(() => stop.abort(), ASK_MS);
    try {
      const r = await fetch("/app/api/cerere/" + id, { cache: "no-store", signal: stop.signal }), got = await r.json();
      return r.ok && KNOWN.includes(got.st) ? got.st : r.status === 404 && got.code === "gone" ? "gone" : "";
    } catch (e) { return ""; } finally { clearTimeout(t); }
  }

  async function ask() {
    if (asking || document.visibilityState === "hidden") return;
    asking = true;
    for (const r of dp.sent()) {
      // закрытую клиника может открыть снова: сутки спрашиваем и о ней
      if (r.st === "gone" || !(LIVE.includes(r.st) || Date.now() - r.at < DAY)) continue;
      const st = await stateOf(r.id);
      if (!st || st === r.st || (st === "gone" && !LIVE.includes(r.st)) || !dp.sent().some((x) => x.id === r.id)) continue;
      dp.mark(r.id, st);
      const el = all("#lista > article").find((x) => x.getAttribute("data-id") === r.id);
      if (el) paint(el, Object.assign(r, { st }));
      else if (r.st === "unsure") {       // связь оборвалась при отправке, а заявка дошла
        if (!dp.clinics().some((x) => x.c === r.c)) dp.keep(r.c, "");
        draw();
      }
    }
    asking = false;
  }

  // ---------- «Scoate clinica de pe telefon» ----------

  function openSheet() {
    name($("foaie"), "nume-");
    $("cu").hidden = !known(shown).length;
    $("fara").hidden = !$("cu").hidden;
    if (dpv) dpv.warn(shown);
    $("foaie").showModal();
    $("nu").focus();
    // запись в истории — чтобы «назад» телефона закрыла вопрос, а не экран
    history.pushState({ foaie: 1 }, "");
    pushed = true;
  }

  async function remove() {
    const code = shown;
    $("da").disabled = true;
    const free = !dpv || await dpv.leave(code, $("foaie"));
    $("da").disabled = false;
    if (!free) return;
    dp.forget(code);
    draw();
    $("veste").firstElementChild.hidden = false;
    after = document.querySelector("h1");       // кнопки, открывшей вопрос, может уже не быть
    if ($("foaie").open) $("foaie").close();
  }

  document.addEventListener("DOMContentLoaded", () => {
    const names = {};
    all("section[data-cod]").forEach((el) => { names[el.dataset.cod] = el.dataset.nume; });
    if (dp.clinics().length) dp.rename(names);
    if (dpv) dpv.redraw = draw;
    draw();
    ask();
    const back = () => { if (document.visibilityState === "visible" && !$("foaie").open) { draw(); ask(); } };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("pageshow", (e) => { if (e.persisted) back(); });
    if (!$("foaie").showModal) {
      $("scoate").addEventListener("click", () => { name($("foaie"), "nume-"); if (confirm($("foaie-t").querySelector("." + document.documentElement.lang).textContent)) remove(); });
      return;
    }
    $("scoate").addEventListener("click", openSheet);
    $("da").addEventListener("click", remove);
    for (const id of ["nu", "inchide"]) $(id).addEventListener("click", () => $("foaie").close());
    $("foaie").addEventListener("click", (e) => { if (e.target === $("foaie")) $("foaie").close(); });
    $("foaie").addEventListener("close", () => {
      if (after) after.focus();
      after = null;
      if (pushed) { pushed = false; history.back(); }
    });
    window.addEventListener("popstate", () => { if ($("foaie").open) { pushed = false; $("foaie").close(); } });
  });
})();
