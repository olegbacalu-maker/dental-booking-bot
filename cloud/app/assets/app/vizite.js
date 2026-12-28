// Визиты в телефоне: раздел на «Clinica mea» и страница визита. Память пишет только `window.dp`; номер телефона для клиники
// уходит серверу в теле запроса, в адресе его нет.
(function () {
  "use strict";
  const dp = window.dp, DAY = 86400000, KEEP_DAYS = 3, WAIT_MS = 8000, TZ = "Europe/Chisinau", LANGS = ["ro", "ru"];
  const LOCALE = { ro: "ro-RO", ru: "ru-RU" };
  const $ = (id) => document.getElementById(id);
  const all = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const lang = () => (document.documentElement.lang === "ru" ? "ru" : "ro");
  let shown = "", held = "", asked = false, asking = false, pushed = false, after = null;

  // ---------- час и состояние ----------

  /** Стенные часы клиники: телефон может стоять в другом поясе. */
  function wall(ms, l) {
    const got = {};
    new Intl.DateTimeFormat(LOCALE[l], { timeZone: TZ, weekday: "long", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(ms).forEach((p) => { got[p.type] = p.value; });
    return got;
  }
  function when(iso, l, hour = true) {
    const d = wall(Date.parse(iso), l);
    return `${d.weekday}, ${d.day}.${d.month}, ${hour && l === "ro" ? "ora " : ""}${d.hour}:${d.minute}`;
  }
  const dayNo = (ms) => { const d = wall(ms, "ro"); return Date.UTC(d.year, d.month - 1, d.day) / DAY; };

  /** Визит, каким он стал с прошлого ответа сервера: без связи «сегодня» не должно пережить сам визит. */
  function fresh(v) {
    const over = v.state === "past" || (v.state !== "closed" && Date.parse(v.start) <= Date.now());
    return over ? { ...v, state: "past", can: false, can_late: false, call: "" } : v;
  }
  /** Визиты клиники: будущие по часу, за ними изменённые и прошедшие. */
  function visitsOf(code) {
    const rank = { closed: 1, past: 2 };
    return dp.visits().filter((x) => x.c === code).flatMap((x) => x.v).map(fresh)
      .filter((v) => !v.start || Date.parse(v.start) + KEEP_DAYS * DAY > Date.now())
      .sort((a, b) => (rank[a.state] || 0) - (rank[b.state] || 0) || Date.parse(a.start || 0) - Date.parse(b.start || 0));
  }
  const isAhead = (v) => v.state !== "closed" && v.state !== "past";

  /** Какие части карточки открыты — то же правило, что `vizite_page.parts`. */
  function parts(v) {
    if (v.state === "past") return ["trecut"];
    if (v.state === "closed") return ["inchis"];
    const out = v.moved && !v.b && ["early", "ask"].includes(v.state) ? ["mut"] : [];
    if (v.state === "ask" && v.can) out.push("ask");
    if (v.state === "yes" && v.late) out.push("late", ...(v.can ? ["timp"] : []));
    else if (v.state === "yes") out.push("vin", ...(v.can ? ["numai"] : []));
    else if (v.state === "no") out.push("nu", ...(v.can ? ["totusi"] : []));
    if (v.can_late && !v.late) out.push("int");
    if (v.call === "eve") out.push("suna");
    if (v.call === "moved") out.push("mut_t");
    return out;
  }

  // ---------- карточка ----------

  const fill = (root, words) => LANGS.forEach((l) => { root.querySelector(`[data-${l}]`).textContent = words(l); });
  const home = (code) => all("section[data-cod]").find((el) => el.dataset.cod === code);
  const letters = (name) => {
    const w = name.split(/\s+/).filter((x) => /^[\p{L}\p{N}]/u.test(x));
    return (w.length > 1 ? w[0][0] + w.at(-1)[0] : name.slice(0, 2)).toUpperCase();
  };
  function before(box, v) {
    const s = box.querySelector("s");
    s.hidden = !v.w;
    if (v.w) fill(s, (l) => when(v.w, l));
  }

  function card(v) {
    const el = $("model-v").querySelector("article").cloneNode(true), own = home(shown), open = parts(v);
    const pick = (sel) => el.querySelector(sel);
    pick(".ava").textContent = letters(v.name);
    pick(".nm").textContent = v.name;
    if (own) pick(".ad").replaceChildren(...own.querySelector(".ad").cloneNode(true).childNodes);
    all("[data-p]", el).forEach((x) => { x.hidden = !open.includes(x.dataset.p); });
    before(pick(".mut"), v);
    pick(".zi").hidden = v.state === "closed";
    if (v.state !== "closed") fill(pick("[data-zi]"), (l) => when(v.start, l));
    if (isAhead(v)) {
      const chip = pick(`[data-zi-${dayNo(Date.parse(v.start)) - dayNo(Date.now())}]`);
      if (chip) chip.hidden = false;
    }
    if (v.at && !isNaN(Date.parse(v.at))) all("[data-at]", el).forEach((x) => fill(x, (l) => when(v.at, l, false)));
    all("[data-min]", el).forEach((x) => { x.textContent = String(Number(v.late) || 0); });
    const form = pick("form");
    form.setAttribute("action", "/app/vizita/" + v.cod);
    for (const [k, x] of [["t", v.t || ""], ["l", lang()], ["u", v.start || ""]]) form.querySelector(`[name=${k}]`).value = x;
    pick("[data-suna]").setAttribute("href", "tel:" + (v.tel.trim().startsWith("+") ? "+" : "") + v.tel.replace(/\D/g, ""));
    // адрес карты собрал сервер в карточке клиники: своего телефон не выдумывает
    const map = v.way && own ? own.querySelector("a[target=_blank]") : null;
    if (map) pick("[data-drum]").setAttribute("href", map.getAttribute("href"));
    pick("[data-drum]").hidden = !map;
    return el;
  }

  function row(v) {
    const el = $("model-v").querySelector(".urm").cloneNode(true), d = wall(Date.parse(v.start), "ro");
    el.setAttribute("href", "/app/vizita/" + v.cod);
    el.querySelector(".d b").textContent = d.day;
    fill(el.querySelector(".d small"), (l) => $("model-v").getAttribute("data-luni-" + l).split("|")[d.month - 1]);
    fill(el.querySelector("[data-zi]"), (l) => when(v.start, l));
    el.querySelector("[data-nume]").textContent = v.name;
    el.querySelector("[data-nume]").hidden = v.state === "past";
    el.querySelector("[data-trecut]").hidden = v.state !== "past";
    return el;
  }
  const asRow = (v) => (v.state === "closed" ? card(v) : row(v));

  // ---------- сервер ----------

  /** Ответ сервера; null — его не было. */
  async function post(url, body) {
    const stop = new AbortController(), t = setTimeout(() => stop.abort(), WAIT_MS);
    try {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: stop.signal });
      const got = await r.json().catch(() => null);
      return r.ok && got && got.ok === true ? got : { ok: false };
    } catch (e) { return null; } finally { clearTimeout(t); }
  }
  const numbers = () => dp.visits().map((x) => x.nr).slice(0, 10);

  async function refresh() {
    const nr = numbers();
    if (asking || !nr.length || document.visibilityState === "hidden") return;
    asking = true;
    const got = await post("/app/api/vizite", { nr });
    asking = false;
    if (!got || !got.ok || !Array.isArray(got.vizite) || !Array.isArray(got.gone)) return;
    for (const x of nr) dp.seen(x, got.vizite.filter((v) => v && v.nr === x));
    // номер, которого сервер не знает, визитов больше не принесёт
    dp.drop(got.gone.filter((x) => nr.includes(x)));
    asked = true;
    redraw();
  }

  function fail(root, got) {
    root.querySelector("[data-net]").hidden = !!got;
    root.querySelector("[data-iar]").hidden = false;
    // телефон без листов: вопрос задавало окно браузера, им же и ответ
    if (root.tagName === "DIALOG" && !root.open) alert(all(".nemers>span", root).filter((x) => !x.hidden).map((x) => x.querySelector("." + lang()).textContent).join(""));
  }
  const calm = (root) => all(".nemers>span", root).forEach((x) => { x.hidden = true; });

  /** Сперва сервер, потом память: иначе номер остался бы на сервере, а телефон его уже забыл. */
  async function leave(code, root) {
    const nr = dp.visits().filter((x) => x.c === code).map((x) => x.nr);
    if (!nr.length) return true;
    calm(root);
    const got = await post("/app/api/vizite/renunta", { nr });
    if (!got || !got.ok) { fail(root, got); return false; }
    dp.drop(nr);
    return true;
  }

  // ---------- вопрос «больше не хранить» ----------

  function sheet() {
    const box = $("foaie-v");
    async function erase() {
      $("nup-da").disabled = true;
      const gone = await leave(shown, box);
      $("nup-da").disabled = false;
      if (!gone) return;
      redraw();
      after = document.querySelector("h1");
      if (box.open) box.close();
    }
    if (!box.showModal) {
      $("nup").addEventListener("click", () => { if (confirm($("foaie-vd").querySelector("." + lang()).textContent)) erase(); });
      return;
    }
    $("nup").addEventListener("click", () => {
      calm(box);
      box.showModal();
      all("[data-nu]", box)[1].focus();
      // запись в истории — чтобы «назад» телефона закрыла вопрос, а не экран
      history.pushState({ foaie: 2 }, "");
      pushed = true;
    });
    $("nup-da").addEventListener("click", erase);
    all("[data-nu]", box).forEach((b) => b.addEventListener("click", () => box.close()));
    box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
    box.addEventListener("close", () => {
      if (after) after.focus();
      after = null;
      if (pushed) { pushed = false; history.back(); }
    });
    window.addEventListener("popstate", () => { if (box.open) { pushed = false; box.close(); } });
  }

  // ---------- «Clinica mea» ----------

  function drawMine(code) {
    shown = code;
    const kept = dp.visits().some((x) => x.c === code), list = kept ? visitsOf(code) : [];
    $("vizite").hidden = !kept;
    $("vizite").classList.toggle("on", !!list.length);
    $("nup").hidden = !kept;
    $("viz").replaceChildren(...list.map((v, i) => (i ? asRow(v) : card(v))));
  }

  function codeForm() {
    const el = $("semne");
    $("cod").hidden = navigator.standalone !== true;
    $("cod").addEventListener("submit", (e) => {
      e.preventDefault();
      const code = el.value.trim().toUpperCase(), good = /^[A-HJ-NP-Z2-9]{6}$/.test(code);
      el.setAttribute("aria-invalid", String(!good));
      if (good) location.assign("/app/vizita/" + code);
      else el.focus();
    });
  }

  // ---------- страница визита ----------

  const body = () => document.body.dataset;
  function drawVisit() {
    const { vizita, clinica } = body(), entry = dp.visits().find((x) => x.v.some((v) => v.cod === vizita) || (clinica && x.c === clinica) || x.nr === held);
    shown = entry ? entry.c : "";
    const list = entry ? visitsOf(entry.c) : [], own = list.find((v) => v.cod === vizita), box = document.querySelector(".vz .mut");
    $("viz").replaceChildren(...list.filter((v) => v.cod !== vizita && isAhead(v)).map(row));
    $("nup").hidden = !entry;
    if (box && own) {
      box.hidden = !!own.b;
      before(box, own);
    }
    // номер клиники в телефоне ещё не значит, что хранится этот визит: он мог быть записан на другого
    const here = !!own || (entry && (entry.nr === held || !asked));
    if ($("pas")) $("pas").hidden = !!here || !mayKeep();
  }
  /** `standalone` есть только у браузеров Apple: там хранить обещаем, лишь когда сервер это открыл. */
  const mayKeep = () => (navigator.standalone === undefined || body().ios !== undefined) && dp.works();

  async function keep() {
    const { vizita } = body(), box = $("pas");
    calm(box);
    $("pas-da").disabled = true;
    const got = await post("/app/api/vizite/tine", { cod: vizita, nr: numbers() });
    $("pas-da").disabled = false;
    if (!got || !got.ok || typeof got.nr !== "string") { fail(box, got); return; }
    const code = got.clinica || got.nr;       // у клиники без карточки кода нет: в памяти её различает номер
    dp.hold(held = got.nr, code, got.nume || "");
    dp.keep(code, got.nume || "");
    redraw();
    document.querySelector("h1").focus();
    refresh();
  }

  function redraw() { if (body().vizita) drawVisit(); else api.redraw(); }

  const api = window.dpv = {
    draw: drawMine, leave, redraw() {},        // раздел перерисовывает `mea.js` вместе с заявками
    ahead: (code) => visitsOf(code).some(isAhead),
    /** Вопрос «убрать клинику» говорит и о визитах, если они хранятся. */
    warn(code) {
      calm($("foaie"));
      $("cu-vizite").hidden = !dp.visits().some((x) => x.c === code);
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    if (!$("model-v")) return;
    sheet();
    if (body().vizita) {
      // страница после ответа — итог отправки формы: перезагрузка отправила бы его ещё раз
      history.replaceState(null, "", location.pathname + location.search);
      drawVisit();
      if ($("pas")) $("pas-da").addEventListener("click", keep);
    } else codeForm();
    document.addEventListener("submit", (e) => { const l = e.target.querySelector("[name=l]"); if (l) l.value = lang(); });
    refresh();
    const back = () => { if (document.visibilityState === "visible" && !$("foaie-v").open) { redraw(); refresh(); } };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("pageshow", (e) => { if (e.persisted) back(); });
  });
})();
