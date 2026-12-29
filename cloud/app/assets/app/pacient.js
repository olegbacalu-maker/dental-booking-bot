(function () {
  "use strict";
  var html = document.documentElement, born = Date.now();

  // закрытое хранилище (частное окно, запрет в настройках) бросает и на чтении
  function get(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function put(key, v) { try { localStorage.setItem(key, v); return true; } catch (e) { return false; } }
  function read(key) {
    try { var v = JSON.parse(get(key)); return Array.isArray(v) ? v.filter(function (x) { return x && typeof x.c === "string"; }) : null; }
    catch (e) { return null; }
  }

  var KEPT = "dp-clinici", SENT = "dp-cereri", VISITS = "dp-vizite";
  function sent() { return (read(SENT) || []).filter(function (r) { return typeof r.id === "string"; }); }
  // клиники этого телефона [{c: код, n: имя}], первой — та, где пациент был последней
  function clinics() {
    var list = read(KEPT);
    if (list) return list;
    // прежде телефон помнил одну отсканированную клинику и заявки
    var codes = [get("dp-clinic")].concat(sent().reverse().map(function (r) { return r.st === "unsure" ? "" : r.c; }));
    return codes.filter(function (c, i) { return c && codes.indexOf(c) === i; }).map(function (c) { return { c: c, n: "" }; });
  }
  function write(list) {
    var ok = put(KEPT, JSON.stringify(list));
    if (ok) localStorage.removeItem("dp-clinic");
    return ok;
  }
  function others(code) { return function (x) { return x.c !== code; }; }
  function text(x) { return typeof x === "string"; }
  function isVisit(v) {
    return !!v && /^[A-HJ-NP-Z2-9]{6}$/.test(v.cod) && text(v.name) && text(v.tel) && text(v.state)
      && (v.state === "closed" || !isNaN(Date.parse(v.start)));
  }
  // визиты, которые пациент сам решил хранить: [{nr: номер для этой клиники, c: её код, n: имя, v: последний список}]
  function visits() {
    return (read(VISITS) || []).filter(function (x) { return text(x.nr) && x.nr; }).map(function (x) {
      return { nr: x.nr, c: x.c, n: text(x.n) ? x.n : "", v: Array.isArray(x.v) ? x.v.filter(isVisit) : [] };
    });
  }
  function hold(list) { return put(VISITS, JSON.stringify(list)); }
  // прежний час знает только телефон: `w` — час до переноса, `b` — визит вернулся на него, говорить не о чем
  function carry(was, v) {
    delete v.w;
    delete v.b;
    // ответ дан на нынешний час: дальше прежним будет он
    if (!was || !was.start || !v.start || v.state === "yes" || v.state === "no") return v;
    var before = was.start === v.start ? was.w : was.w || was.start;
    if (was.start === v.start ? was.b : before === v.start) v.b = true;
    else if (before) v.w = before;
    return v;
  }
  window.dp = {
    clinics: clinics, sent: sent, visits: visits,
    // закрытая память: «хранить» обещало бы неправду
    works: function () { return put("dp-lang", lang); },
    hold: function (nr, code, name) {
      var list = visits(), was = list.filter(function (x) { return x.nr === nr; })[0];
      var rest = list.filter(function (x) { return x.nr !== nr; });
      return hold([{ nr: nr, c: code, n: name, v: was ? was.v : [] }].concat(rest).slice(0, 10));
    },
    seen: function (nr, got) {
      hold(visits().map(function (x) {
        if (x.nr !== nr) return x;
        x.v = got.filter(isVisit).map(function (v) {
          return carry(x.v.filter(function (o) { return o.cod === v.cod; })[0], v);
        });
        return x;
      }));
    },
    drop: function (nrs) { hold(visits().filter(function (x) { return nrs.indexOf(x.nr) < 0; })); },
    keep: function (code, name) {
      var list = clinics(), was = list.filter(function (x) { return x.c === code; })[0];
      return write([{ c: code, n: name || (was && was.n) || "" }].concat(list.filter(others(code))));
    },
    rename: function (names) {
      write(clinics().map(function (x) { return { c: x.c, n: names[x.c] || x.n }; }));
    },
    mark: function (id, st) {
      put(SENT, JSON.stringify(sent().map(function (r) { if (r.id === id) r.st = st; return r; })));
    },
    // номер устройства остаётся: по нему сервер держит суточный предел заявок
    forget: function (code) {
      put(SENT, JSON.stringify(sent().filter(others(code))));
      if (visits().length) hold(visits().filter(others(code)));
      return write(clinics().filter(others(code)));
    }
  };

  var lang = location.hash === "#ru" || (location.hash !== "#ro" && (get("dp-lang") || html.getAttribute("data-l")) === "ru") ? "ru" : "ro";
  html.setAttribute("data-l", lang);
  html.lang = lang;

  var app = false, offer = null;
  try { app = matchMedia("(display-mode: standalone)").matches; } catch (e) { /* старый браузер */ }
  function propose() {
    [].forEach.call(document.querySelectorAll("[data-pune]"), function (el) { el.hidden = !offer; });
  }
  // событие приходит, только когда браузер готов поставить значок, и порой раньше разметки
  window.addEventListener("beforeinstallprompt", function (e) {
    if (app || !/Android/.test(navigator.userAgent)) return;
    e.preventDefault();
    offer = e;
    propose();
  });
  window.addEventListener("appinstalled", function () { offer = null; propose(); });

  document.addEventListener("DOMContentLoaded", function () {
    var $ = function (id) { return document.getElementById(id); };
    var all = function (sel) { return [].slice.call(document.querySelectorAll(sel)); };
    var title = document.querySelector("title"), titleRo = title.textContent;
    var list = $("list"), city = $("city"), q = $("q"), dir = "";

    function speak(to) {
      lang = to;
      html.setAttribute("data-l", to);
      html.lang = to;
      title.textContent = to === "ru" ? title.getAttribute("data-ru") : titleRo;
      all("[data-label-ro]").forEach(function (el) {
        var word = el.getAttribute("data-label-" + to);
        el.setAttribute("aria-label", word);
        if (el === q) el.placeholder = word;
      });
      all("[data-lang]").forEach(function (a) {
        if (a.getAttribute("data-lang") === to) a.setAttribute("aria-current", "true");
        else a.removeAttribute("aria-current");
      });
    }

    all("[data-lang]").forEach(function (a) {
      a.addEventListener("click", function (e) {
        e.preventDefault();
        speak(a.getAttribute("data-lang"));
        put("dp-lang", lang);
        if (location.hash) history.replaceState(null, "", location.pathname + location.search);
      });
    });
    speak(lang);

    var code = document.body.getAttribute("data-scan"), pastr = $("pastr");
    if (pastr) {
      var own = pastr.getAttribute("data-cod"), called = pastr.getAttribute("data-nume");
      var kept = function () {
        var on = clinics().some(function (x) { return x.c === own; });
        $("pastreaza").hidden = on;
        $("pastrata").hidden = !on;
      };
      // телефон ничего не запоминает (частное окно) — кнопка обещала бы неправду
      pastr.hidden = !put("dp-lang", lang);
      $("pastreaza").addEventListener("click", function () {
        window.dp.keep(own, called);
        kept();
        $("pastrata").focus();
      });
      window.addEventListener("pageshow", kept);
    }
    if (code) {
      var seen = null;
      try {
        seen = sessionStorage.getItem("dp-scan-" + code);
        sessionStorage.setItem("dp-scan-" + code, "1");
      } catch (e) { /* без памяти вкладки счёт держит предел сервера */ }
      // «назад» на эту страницу — не новый скан: убранную клинику он не вернёт
      if (!seen) window.dp.keep(own, called);
      if (!seen && navigator.sendBeacon) navigator.sendBeacon("/app/api/scan", new URLSearchParams({ c: code }));
    }
    if (pastr) kept();

    if (list) {
      var cards = all("#list > li"), cnt = $("cnt"), none = $("nocity"), miss = $("nomatch");
      var fold = function (s) { return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); };
      var fill = function (el, name, key, v) {
        ["ro", "ru"].forEach(function (l) {
          el.querySelector("." + l).textContent = cnt.getAttribute("data-" + name + "-" + l).replace("{" + key + "}", v);
        });
      };
      var draw = function () {
        var words = fold(q.value).split(/\s+/).filter(Boolean), here = 0, n = 0;
        cards.forEach(function (li) {
          var inCity = li.getAttribute("data-city") === city.value, text = li.getAttribute("data-find");
          var ok = inCity && (!dir || li.getAttribute("data-dirs").split(" ").indexOf(dir) >= 0)
            && words.every(function (w) { return text.indexOf(w) >= 0; });
          if (inCity) here++;
          if (ok) n++;
          li.hidden = !ok;
        });
        fill(cnt, n === 1 ? "one" : n % 100 === 0 || n % 100 >= 20 ? "many" : "count", "n", n);
        fill(none, "nocity", "oras", city.value);
        cnt.hidden = !n;
        none.hidden = here > 0;
        miss.hidden = !here || n > 0;
      };
      var mine = clinics().map(function (x) { return x.c; });
      cards.forEach(function (li) {
        if (mine.indexOf(li.getAttribute("data-code")) >= 0) li.querySelector(".mine").hidden = false;
      });
      var known = get("dp-city");
      if (known && [].some.call(city.options, function (o) { return o.value === known; })) city.value = known;
      city.addEventListener("change", function () { put("dp-city", city.value); draw(); });
      q.addEventListener("input", draw);
      all("[data-dir]").forEach(function (b) {
        b.addEventListener("click", function () {
          dir = b.getAttribute("data-dir");
          all("[data-dir]").forEach(function (x) {
            x.classList.toggle("on", x === b);
            x.setAttribute("aria-pressed", String(x === b));
          });
          draw();
        });
      });
      draw();
    }

    // приложение возвращают на экран через часы: «открыто сейчас» к тому времени неправда. Перезагрузка — только после
    // ответа сервера: без связи она сменила бы страницу с телефоном клиники на ошибку браузера
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState !== "visible" || Date.now() - born < 300000 || dir || (q && q.value)
          || !document.querySelector(".op")) return;
      fetch(location.pathname + location.search).then(function (r) { if (r.ok) location.reload(); }, function () {});
    });

    all("[data-pune]").forEach(function (el) {
      el.querySelector("button").addEventListener("click", function () {
        var e = offer;
        // второй раз то же событие окна не покажет
        offer = null;
        propose();
        if (e) e.prompt();
      });
    });
    propose();
    // `standalone` есть только у браузеров Apple; у значка он true, и память там своя
    all("[data-iphone]").forEach(function (el) { el.hidden = navigator.standalone !== false || !(navigator.maxTouchPoints > 1); });

    if (app && navigator.serviceWorker) navigator.serviceWorker.register("/sw.js").catch(function () { /* без «нет сети» */ });
  });
})();
