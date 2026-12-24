(function () {
  "use strict";
  var html = document.documentElement, born = Date.now();

  // закрытое хранилище (частное окно, запрет в настройках) бросает и на чтении
  function get(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }
  function put(key, v) { try { localStorage.setItem(key, v); } catch (e) { /* не запомнится */ } }

  var lang = location.hash === "#ru" || (location.hash !== "#ro" && get("dp-lang") === "ru") ? "ru" : "ro";
  html.setAttribute("data-l", lang);
  html.lang = lang;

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

    var code = document.body.getAttribute("data-scan");
    if (code) {
      put("dp-clinic", code);
      var seen = null;
      try {
        seen = sessionStorage.getItem("dp-scan-" + code);
        sessionStorage.setItem("dp-scan-" + code, "1");
      } catch (e) { /* без памяти вкладки счёт держит предел сервера */ }
      if (!seen && navigator.sendBeacon) navigator.sendBeacon("/app/api/scan", new URLSearchParams({ c: code }));
    }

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
      var mine = get("dp-clinic");
      cards.forEach(function (li) {
        if (li.getAttribute("data-code") === mine) li.querySelector(".mine").hidden = false;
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

    var app = false;
    try { app = matchMedia("(display-mode: standalone)").matches; } catch (e) { /* старый браузер */ }
    if (app && navigator.serviceWorker) navigator.serviceWorker.register("/sw.js").catch(function () { /* без «нет сети» */ });
  });
})();
