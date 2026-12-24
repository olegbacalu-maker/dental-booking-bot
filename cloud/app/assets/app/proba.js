(function () {
  "use strict";

  const NAME = "dp_proba";
  const EC = "P-256";
  const opened = location.pathname + location.search;
  const params = new URLSearchParams(location.search);
  const lines = {};
  const now = {mark: false, key: ""};
  let busy = false;

  const el = (id) => document.getElementById(id);
  const bytes = (n) => crypto.getRandomValues(new Uint8Array(n));
  const hex = (buf) => Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
  const same = (a, b) => hex(a) === hex(b);
  const why = (e) => (e && e.name ? e.name + ": " + e.message : String(e));
  const two = (n) => String(n).padStart(2, "0");

  function when(ms) {
    const d = new Date(ms);
    return two(d.getDate()) + "." + two(d.getMonth() + 1) + "." + d.getFullYear() + " " + two(d.getHours()) + ":" +
      two(d.getMinutes()) + ":" + two(d.getSeconds());
  }

  function show(id, title, big, kind, more) {
    el(id).textContent = big;
    el(id).dataset.k = kind;
    el(id + "-more").textContent = more || "";
    lines[id] = title + ": " + big + (more ? " | " + more : "");
  }

  // Safari умеет молча не ответить на открытие базы: без предела строка навсегда осталась бы «проверяю»
  function limit(promise, what) {
    let timer;
    const late = new Promise((_, no) => {
      timer = setTimeout(() => no(new Error(what + " не ответила за 8 секунд")), 8000);
    });
    return Promise.race([promise, late]).finally(() => clearTimeout(timer));
  }

  function base(mode, work) {
    return limit(new Promise((ok, no) => {
      const open = indexedDB.open(NAME, 1);
      open.onupgradeneeded = () => open.result.createObjectStore("kv");
      open.onerror = () => no(open.error);
      open.onsuccess = () => {
        const db = open.result;
        let ask;
        const end = (f, v) => { db.close(); f(v); };
        try {
          const tx = db.transaction("kv", mode, {durability: "strict"});
          ask = work(tx.objectStore("kv"));
          tx.oncomplete = () => end(ok, ask.result);
          tx.onabort = () => end(no, tx.error || new Error("запись отменена"));
        } catch (e) {
          end(no, e);
        }
      };
    }), "база телефона");
  }

  const dbGet = (key) => base("readonly", (s) => s.get(key));
  const dbPut = (key, value) => base("readwrite", (s) => s.put(value, key));

  // ---------- вкладка или значок ----------

  const MODES = ["standalone", "fullscreen", "minimal-ui", "browser"];
  const mode = MODES.find((m) => matchMedia("(display-mode: " + m + ")").matches) || "неизвестно";
  const icon = navigator.standalone === true || mode === "standalone" || mode === "fullscreen";
  const place = icon ? "icon" : "tab";
  const WORD = {tab: "вкладка", icon: "значок"};

  // окно Safari внутри другой программы и частное окно надёжно не отличить: о них страница не утверждает ничего
  const ua = navigator.userAgent;
  const apple = /iPhone|iPad|iPod/.test(ua);
  const alien = apple && !icon && (!/Safari\//.test(ua) || /CriOS|FxiOS|EdgiOS|OPiOS|OPT\/|GSA\/|DuckDuckGo|YaBrowser/.test(ua));

  function showPlace() {
    show("place", "Где открыто", icon ? "ЗНАЧОК" : "ВКЛАДКА", "",
      "display-mode: " + mode + ", navigator.standalone: " + String(navigator.standalone) + (alien ? ". Это не Safari" : ""));
    const c = params.get("c");
    show("url", "Адрес", opened, "",
      (c === null ? "Хвоста ?c= нет" : "Хвост ?c= есть: " + c) + ". " +
      (params.has("start") ? "Это адрес из манифеста" : "Это не адрес из манифеста"));
  }

  // ---------- метка: по одной от вкладки и от значка, в двух видах памяти ----------

  const STORES = [
    ["localStorage", async () => JSON.parse(localStorage.getItem(NAME)),
      async (v) => localStorage.setItem(NAME, JSON.stringify(v))],
    ["IndexedDB", () => dbGet("mark"), (v) => dbPut("mark", v)],
  ];

  async function showMark() {
    const said = [];
    const seen = {tab: 0, icon: 0};
    for (const [name, get] of STORES) {
      try {
        const v = (await get()) || {};
        for (const p of ["tab", "icon"]) seen[p] = Math.max(seen[p], v[p] || 0);
        said.push(name + ": " + (["tab", "icon"].filter((p) => v[p]).map((p) => WORD[p] + " " + when(v[p])).join(", ") ||
          "пусто"));
      } catch (e) {
        said.push(name + ": ошибка, " + why(e));
      }
    }
    const got = ["tab", "icon"].filter((p) => seen[p]).map((p) => WORD[p]);
    show("mark", "Метка", got.length ? "ВИДНА, поставила: " + got.join(" и ") : "МЕТКИ НЕТ", got.length ? "ok" : "no",
      said.join("; "));
    now.mark = seen[place] > 0;
  }

  async function setMark() {
    const at = Date.now();
    for (const [, get, put] of STORES) {
      try {
        const v = (await get()) || {};
        v[place] = at;
        await put(v);
      } catch (e) { /* отказ этой памяти покажет showMark */ }
    }
    await showMark();
  }

  // ---------- ключ: подпись — ECDSA, общий секрет — ECDH, как у будущей брони ----------

  const SIGN = {name: "ECDSA", namedCurve: EC};
  const SIGN_SHA = {name: "ECDSA", hash: "SHA-256"};
  const DH = {name: "ECDH", namedCurve: EC};
  const secret = (priv, pub) => crypto.subtle.deriveBits({name: "ECDH", public: pub}, priv, 256);

  async function makeKey() {
    const pair = await crypto.subtle.generateKey(SIGN, false, ["sign", "verify"]);
    const dh = await crypto.subtle.generateKey(DH, false, ["deriveBits"]);
    const at = Date.now();
    await dbPut("key", {sign: pair, dh: dh, at: at, place: place});
    try {
      localStorage.setItem(NAME + "_key", String(at));
    } catch (e) { /* без этой записи не отличить «пропал» от «не создавали» */ }
  }

  async function tryKey(k) {
    const text = bytes(32);
    const sig = await crypto.subtle.sign(SIGN_SHA, k.sign.privateKey, text);
    if (!(await crypto.subtle.verify(SIGN_SHA, k.sign.publicKey, sig, text))) throw new Error("подпись не сошлась");
    const other = await crypto.subtle.generateKey(DH, false, ["deriveBits"]);
    if (!same(await secret(k.dh.privateKey, other.publicKey), await secret(other.privateKey, k.dh.publicKey))) {
      throw new Error("общий секрет не сошёлся");
    }
    for (const priv of [k.sign.privateKey, k.dh.privateKey]) {
      const out = await crypto.subtle.exportKey("jwk", priv).then(() => true, () => false);
      if (out || priv.extractable) throw new Error("закрытый ключ извлекается");
    }
    const raw = await crypto.subtle.exportKey("raw", k.sign.publicKey);
    return hex(await crypto.subtle.digest("SHA-256", raw)).slice(0, 8);
  }

  async function showKey() {
    const button = el("key-make");
    let k;
    try {
      k = await dbGet("key");
    } catch (e) {
      button.hidden = true;
      now.key = "bad";
      show("key", "Ключ", "НЕ ПРОВЕРИТЬ", "no", why(e));
      return;
    }
    if (!k) {
      let was = 0;
      try {
        was = Number(localStorage.getItem(NAME + "_key"));
      } catch (e) { /* память закрыта: останется «ключа нет» */ }
      button.hidden = false;
      now.key = was ? "bad" : "none";
      show("key", "Ключ", was ? "КЛЮЧ ПРОПАЛ" : "КЛЮЧА НЕТ", "no", was ? "Был создан " + when(was) : "Следов нет: не создавали или память стёрта целиком");
      return;
    }
    const born = "Создан " + when(k.at) + " (" + WORD[k.place] + "), прошло дней: " +
      Math.floor((Date.now() - k.at) / 86400000);
    try {
      const mark = await tryKey(k);
      button.hidden = true;
      now.key = "ok";
      show("key", "Ключ", "КЛЮЧ ЦЕЛ", "ok", born + ". Отпечаток " + mark + ". Подпись и общий секрет сошлись, наружу не отдаётся");
    } catch (e) {
      button.hidden = false;
      now.key = "bad";
      show("key", "Ключ", "КЛЮЧ НЕ РАБОТАЕТ", "no", born + ". " + why(e));
    }
  }

  // ---------- память и шифрование ----------

  async function showPersist() {
    const title = "Просьба не стирать память";
    if (!navigator.storage || !navigator.storage.persist) {
      show("persist", title, "БРАУЗЕР НЕ УМЕЕТ", "no", "navigator.storage.persist нет");
      return;
    }
    try {
      const before = await navigator.storage.persisted();
      const got = await limit(navigator.storage.persist(), "просьба");
      show("persist", title, got ? "СОГЛАСИЛСЯ" : "ОТКАЗАЛ", got ? "ok" : "no",
        "persist(): " + got + ", до просьбы: " + before);
    } catch (e) {
      show("persist", title, "ОШИБКА", "no", why(e));
    }
  }

  async function showCrypto() {
    const said = [];
    let bad = 0;
    const step = async (name, work) => {
      try {
        const v = await work();
        said.push(name + ": да");
        return v;
      } catch (e) {
        bad += 1;
        said.push(name + ": НЕТ, " + why(e));
        return null;
      }
    };
    const shared = await step("ECDH P-256", async () => {
      const a = await crypto.subtle.generateKey(DH, false, ["deriveBits"]);
      const b = await crypto.subtle.generateKey(DH, false, ["deriveBits"]);
      const x = await secret(a.privateKey, b.publicKey);
      if (!same(x, await secret(b.privateKey, a.publicKey))) throw new Error("стороны получили разное");
      return x;
    });
    const key = await step("HKDF-SHA-256", async () => {
      const from = await crypto.subtle.importKey("raw", shared || bytes(32), "HKDF", false, ["deriveKey"]);
      return crypto.subtle.deriveKey({name: "HKDF", hash: "SHA-256", salt: bytes(32), info: bytes(8)}, from,
        {name: "AES-GCM", length: 128}, false, ["encrypt", "decrypt"]);
    });
    await step("AES-128-GCM", async () => {
      const use = key || await crypto.subtle.generateKey({name: "AES-GCM", length: 128}, false, ["encrypt", "decrypt"]);
      const how = {name: "AES-GCM", iv: bytes(12), additionalData: bytes(16)};
      const text = bytes(100);
      const sealed = new Uint8Array(await crypto.subtle.encrypt(how, use, text));
      if (!same(await crypto.subtle.decrypt(how, use, sealed), text)) throw new Error("расшифровано не то");
      sealed[0] ^= 1;
      if (await crypto.subtle.decrypt(how, use, sealed).then(() => true, () => false)) throw new Error("подмена не замечена");
    });
    show("crypto", "Шифрование", bad ? "НЕ ВСЁ УМЕЕТ" : "ВСЁ УМЕЕТ", bad ? "no" : "ok", said.join("; "));
  }

  // ---------- журнал открытий и подсказка ----------

  // первый взгляд значка пропал бы после нажатия кнопок, а посторонний человек присылает итог один раз
  function journal() {
    try {
      const all = JSON.parse(localStorage.getItem(NAME + "_log")) || [];
      all.push([place, when(Date.now()) + " " + WORD[place] + " " + opened + ", " + el("mark").textContent + ", " +
        el("key").textContent]);
      localStorage.setItem(NAME + "_log", JSON.stringify(all.slice(-20)));
    } catch (e) { /* память закрыта: журнала не будет, остальное видно */ }
  }

  function log() {
    try {
      return JSON.parse(localStorage.getItem(NAME + "_log")) || [];
    } catch (e) {
      return [];
    }
  }

  const NEXT = {
    safari: ["Это не Safari. Скопируйте адрес страницы и откройте его в Safari.",
      "Acesta nu este Safari. Copiați adresa paginii și deschideți-o în Safari."],
    mark: ["Нажмите «Поставить метку».", "Apăsați „Pune semnul”."],
    key: ["Нажмите «Создать ключ».", "Apăsați „Creează cheia”."],
    icon: ["Добавьте страницу на главный экран. iPhone: «Поделиться», «На экран „Домой“», «Добавить». Android: меню " +
      "браузера, «Добавить на главный экран». Потом откройте новый значок «Проба».",
    "Adăugați pagina pe ecranul principal. iPhone: „Partajați”, „Adăugați la ecranul principal”, „Adăugați”. Android: " +
      "meniul browserului, „Adăugați la ecranul principal”. Apoi deschideți pictograma nouă „Проба”."],
    again: ["Закройте «Пробу» совсем: смахните её из списка открытых программ. Потом откройте значок ещё раз.",
      "Închideți complet „Проба”: glisați-o din lista aplicațiilor deschise. Apoi deschideți pictograma din nou."],
    send: ["Нажмите «Скопировать всё» и отправьте текст тому, кто прислал ссылку. Значок не удаляйте.",
      "Apăsați „Copiază tot” și trimiteți textul celui care v-a trimis linkul. Nu ștergeți pictograma."],
  };

  function showNext() {
    const step = alien ? "safari" : now.key === "bad" ? "send" : !now.mark ? "mark" : now.key === "none" ? "key" : !icon ? "icon" :
      log().filter((x) => x[0] === "icon").length < 2 ? "again" : "send";
    el("next").textContent = NEXT[step][0];
    el("next-more").textContent = NEXT[step][1];
  }

  // ---------- итог ----------

  function report() {
    el("report").value = ["Проба DentPilot, " + when(Date.now())]
      .concat(["place", "url", "mark", "key", "persist", "crypto"].map((k) => lines[k]))
      .concat(["Браузер: " + navigator.userAgent], ["Открытия:"], log().map((x) => x[1])).join("\n");
  }

  async function copy() {
    const box = el("report");
    let done = false;
    try {
      await navigator.clipboard.writeText(box.value);
      done = true;
    } catch (e) {
      box.focus();
      box.select();
      done = document.execCommand("copy");
    }
    el("copy-said").textContent = done ? "Скопировано, вставьте в сообщение. Copiat, lipiți în mesaj." :
      "Не скопировалось: выделите текст ниже и скопируйте. Nu s-a copiat: selectați textul de mai jos și copiați-l.";
  }

  async function run(work) {
    if (busy) return;
    busy = true;
    for (const id of ["mark-set", "key-make", "copy"]) el(id).disabled = true;
    try {
      await work();
    } finally {
      showNext();
      report();
      for (const id of ["mark-set", "key-make", "copy"]) el(id).disabled = false;
      busy = false;
    }
  }

  async function look() {
    showPlace();
    await showMark();
    await showKey();
    await showPersist();
    await showCrypto();
  }

  el("mark-set").addEventListener("click", () => run(setMark));
  el("key-make").addEventListener("click", () => run(async () => {
    try {
      await makeKey();
    } catch (e) {
      now.key = "bad";
      show("key", "Ключ", "НЕ СОЗДАЛСЯ", "no", why(e));
      return;
    }
    await showKey();
  }));
  el("copy").addEventListener("click", copy);
  // свёрнутое приложение телефон возвращает без загрузки страницы: проверка обязана пройти заново
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") run(look);
  });
  run(async () => {
    await look();
    journal();
  });
})();
