"""Пробная страница `/app/proba` (proba_page.py): без базы и куки, свой манифест, ключ и метка — только в телефоне."""
import ast
import json
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import proba_page, pwa  # noqa: E402

PAGE_PY = CLOUD / "app" / "proba_page.py"
SCRIPT = CLOUD / "app" / "assets" / "app" / "proba.js"
GETS = (proba_page.PATH, proba_page.PATH + "?c=TEST", proba_page.PATH + "?start=1", proba_page.MANIFEST_PATH,
        proba_page.SCRIPT_PATH)
CABINET = ("/", "/cont", "/cont/login", "/cont/telefon/push", "/app", "/app/clinici", "/app/leaga", "/proba",
           "/sw.js", "/manifest.webmanifest", "/auth/google/callback")


def within(scope: str, path: str) -> bool:
    """Правило W3C appmanifest «within scope»: путь адреса начинается путём области, хвосты не в счёт."""
    return path.split("?", 1)[0].startswith(scope)


def captured(scope: str) -> list[str]:
    return [p for p in CABINET if within(scope, p)]


def loose(page: str) -> list[str]:
    """Что политика страницы не пустит или что уведёт наружу: строчный скрипт, обработчик, чужой адрес."""
    out = [m for m in re.findall(r"<script(?![^>]*\ssrc=)[^>]*>", page)]
    out += re.findall(r"\son[a-z]+\s*=", page) + re.findall(r"\sstyle\s*=", page)
    out += [u for u in re.findall(r"(?:src|href|action)='([^']*)'", page) if not re.match(r"/(app/proba|aplicatie)/", u)]
    return out


def suite_page(res: Result) -> None:
    """Страница, манифест и скрипт — без входа; политика не ослаблена; GET ничего не пишет."""
    with Server(log_level="info") as s:
        c = Client(s.url)

        def dump() -> str:
            con = sqlite3.connect(s.dir / "cloud.db")
            try:
                return "\n".join(con.iterdump())
            finally:
                con.close()

        before = dump()
        got = {path: c.get(path) for path in GETS}
        res.check("страница, манифест и скрипт отвечают без входа", [r.status for r in got.values()], [200] * len(GETS))
        res.check("GET ничего не пишет: база до и после — та же", dump() == before and len(before) > 1000, True)
        res.check("сервер не ставит ни одной куки", [p for p, r in got.items() if "set-cookie" in r.headers], [])
        res.ok("noindex — заголовком и метой", all("noindex" in r.headers.get("x-robots-tag", "") for r in got.values())
               and "<meta name='robots' content='noindex,nofollow'>" in got[proba_page.PATH].body)
        page = got[proba_page.PATH]
        res.check("страница одна на все хвосты: `c` сервер не читает",
                  {got[p].body for p in GETS[:3]}, {page.body})
        csp = page.headers.get("content-security-policy", "")
        res.ok("политика: всё закрыто, скрипт только файлом, сети у страницы нет",
               "default-src 'none'" in csp and "script-src 'self';" in csp and "unsafe" not in csp
               and "connect-src" not in csp, csp)
        res.check("строчных скриптов, обработчиков и чужих адресов на странице нет", loose(page.body), [])
        res.check("пара: строчный скрипт и чужой адрес — красный",
                  loose("<script>1</script><a href='https://x.example/'>"), ["<script>", "https://x.example/"])
        res.check("типы ответов", [got[p].headers.get("content-type", "").split(";")[0] for p in GETS[2:]],
                  ["text/html", "application/manifest+json", "text/javascript"])
        res.check("скрипт — тот, что в файле", got[proba_page.SCRIPT_PATH].body, SCRIPT.read_bytes().decode("utf-8"))
        res.ok("посторонний видит, что это проверка и что данных она не собирает; то же — в превью ссылки",
               all(page.body.count(t) == 2 for t in proba_page._ABOUT) and "property='og:title'" in page.body)
        others = [c.get("/cont/login"), c.get("/proba"), c.get("/aplicatie/fara-internet")]
        res.check("ссылок на пробу на страницах облака нет", [proba_page.PATH in r.body for r in others], [False] * 3)
        res.check("манифест кабинета прежний", json.loads(c.get(pwa.MANIFEST_PATH).body)["id"], "/cont")


def suite_scope(res: Result) -> None:
    """Проба — отдельное приложение: свой `id`, область мимо кабинета; модуль не знает базы и входа."""
    m = proba_page.MANIFEST
    res.check("свой id, не кабинета", (m["id"], pwa.MANIFEST["id"]), ("/app/proba", "/cont"))
    res.ok("страница и start_url внутри области", within(m["scope"], proba_page.PATH) and within(m["scope"], m["start_url"]))
    res.ok("start_url отличается от адреса страницы — видно, чем открыт значок", m["start_url"] != proba_page.PATH)
    res.check("область не захватывает кабинет и будущие страницы /app", captured(m["scope"]), [])
    res.ok("пара: область «/» и «/app» — красный", "/cont" in captured("/") and "/app/leaga" in captured("/app"))
    res.ok("значки пробы — файлы облака", all((pwa.ASSETS / pathlib.PurePosixPath(i["src"]).name).exists()
                                              for i in m["icons"]))
    names = set()
    for node in ast.walk(ast.parse(PAGE_PY.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            names |= {a.name for a in node.names}
    res.check("модуль знает только pwa: ни базы, ни входа", names, {"pwa"})
    js = SCRIPT.read_text(encoding="utf-8")
    res.check("скрипт ничего не шлёт в сеть", sent(js), [])
    res.check("пара: fetch, sendBeacon и cookie — красный",
              sent("fetch('/x'); navigator.sendBeacon('/y'); document.cookie = 'a=1'"),
              ["fetch(", "sendBeacon", "document.cookie"])


def sent(js: str) -> list[str]:
    return re.findall(r"\bfetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|\bimport\(|document\.cookie", js)


# скрипт исполняется в node: шифрование настоящее, подставные — страница, память и база (хранит саму запись)
_RUN = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

function phone() {
  return {kv: new Map(), local: new Map()};
}

async function open(mem, url, opt) {
  opt = opt || {};
  const els = {};
  const node = (id) => els[id] || (els[id] = {id: id, textContent: "", value: "", dataset: {}, hidden: false,
    disabled: false, on: {}, addEventListener(t, f) { this.on[t] = f; }, focus() {}, select() {}});
  const on = {};
  const document = {getElementById: node, visibilityState: "visible", execCommand: () => false,
    addEventListener: (t, f) => { on[t] = f; }};
  const later = (f) => setTimeout(f, 0);
  const indexedDB = {open: () => {
    const req = {result: {createObjectStore() {}, close() {}, transaction: () => {
      const tx = {objectStore: () => ({
        get: (k) => ({result: mem.kv.get(k)}),
        put: (v, k) => { mem.kv.set(k, v); return {result: k}; }})};
      later(() => tx.oncomplete());
      return tx;
    }}};
    later(() => { if (opt.dbError) { req.error = new Error("закрыта"); req.onerror(); } else req.onsuccess(); });
    return req;
  }};
  const localStorage = {getItem: (k) => (mem.local.has(k) ? mem.local.get(k) : null),
                        setItem: (k, v) => { mem.local.set(k, v); }};
  const navigator = {standalone: opt.icon, userAgent: opt.ua || "UA-PROBA", clipboard: {writeText: async (t) => { mem.copied = t; }},
    storage: opt.noPersist ? undefined : {persisted: async () => false, persist: async () => true}};
  const u = new URL("https://cloud.example" + url);
  const matchMedia = (q) => ({matches: q === "(display-mode: " + (opt.icon ? "standalone" : "browser") + ")"});
  new Function("document", "location", "navigator", "indexedDB", "localStorage", "matchMedia", src)(
    document, u, navigator, indexedDB, localStorage, matchMedia);
  const settle = async () => { for (let i = 0; i < 400 && node("copy").disabled !== false; i++) await wait(5); };
  await settle();
  return {
    text: (id) => node(id).textContent + " | " + node(id + "-more").textContent,
    big: (id) => node(id).textContent, node: node,
    press: async (id) => { const p = node(id).on.click(); await p; await settle(); },
    back: async () => { on.visibilitychange(); await settle(); },
  };
}

(async () => {
  const out = {};
  const a = phone();
  let p = await open(a, "/app/proba?c=TEST");
  out.next = [p.text("next")];
  out.first = {place: p.big("place"), url: p.text("url"), mark: p.big("mark"), key: p.big("key"),
               make: p.node("key-make").hidden, persist: p.big("persist"), crypto: p.text("crypto")};
  await p.press("mark-set");
  out.next.push(p.text("next"));
  await p.press("key-make");
  out.next.push(p.text("next"));
  out.made = {mark: p.big("mark"), key: p.text("key"), make: p.node("key-make").hidden,
              extractable: ["sign", "dh"].map((k) => a.kv.get("key")[k].privateKey.extractable)};
  const at = a.kv.get("key").at;
  p = await open(a, "/app/proba?start=1", {icon: true});
  out.icon = {place: p.big("place"), url: p.text("url"), mark: p.big("mark"), key: p.big("key"), kept: a.kv.get("key").at === at};
  await p.press("mark-set");
  out.next.push(p.text("next"));
  p = await open(a, "/app/proba?start=1", {icon: true});
  out.next.push(p.text("next"));
  await p.press("copy");
  out.both = {mark: p.big("mark"), said: p.node("copy-said").textContent, copied: a.copied};
  a.kv.delete("key");
  await p.back();
  out.gone = {next: p.text("next"), key: p.big("key"), make: p.node("key-make").hidden};
  const b = phone();
  p = await open(b, "/app/proba", {icon: true});
  out.apart = {mark: p.big("mark"), key: p.big("key"), why: p.text("key")};
  await p.press("key-make");
  const other = await crypto.subtle.generateKey({name: "ECDSA", namedCurve: "P-256"}, false, ["sign", "verify"]);
  b.kv.get("key").sign = {privateKey: other.privateKey, publicKey: b.kv.get("key").sign.publicKey};
  await p.back();
  out.swapped = p.text("key");
  p = await open(phone(), "/app/proba", {dbError: true, noPersist: true});
  out.nodb = {key: p.text("key"), make: p.node("key-make").hidden, mark: p.text("mark"), persist: p.big("persist")};
  const os = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) ";
  out.apple = {};
  for (const [name, ua, icon] of [["safari", "Version/18.6 Mobile/15E148 Safari/604.1"], ["view", "Mobile/15E148"],
    ["chrome", "CriOS/140.0 Mobile/15E148 Safari/604.1"], ["icon", "Mobile/15E148", true]]) {
    p = await open(phone(), "/app/proba", {ua: os + ua, icon: icon});
    out.apple[name] = p.text("next").includes("Это не Safari") && p.text("place").includes("Это не Safari");
  }
  console.log(JSON.stringify(out));
})();
"""


def _play(js: str) -> tuple[dict, str]:
    with tempfile.TemporaryDirectory(prefix="dp_proba_") as tmp:
        run, src = pathlib.Path(tmp) / "run.js", pathlib.Path(tmp) / "proba.js"
        run.write_text(_RUN, encoding="utf-8")
        src.write_text(js, encoding="utf-8")
        p = subprocess.run([shutil.which("node"), str(run), str(src)], capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
    try:
        return json.loads(p.stdout), ""
    except ValueError:
        return {}, (p.stdout + p.stderr)[-1500:]


def suite_script(res: Result) -> None:
    """Скрипт пробы в node: ключ создан, цел, пропал, подменён; метка вкладки и значка; хвост адреса; итог текстом."""
    res.ok("node есть — скрипт пробы проверяется исполнением", shutil.which("node") is not None, "node не найден в PATH")
    if shutil.which("node") is None:
        return
    js = SCRIPT.read_text(encoding="utf-8")
    out, err = _play(js)
    if not out:
        res.ok("node исполнил proba.js", False, err)
        return
    f = out["first"]
    res.check("первое открытие: вкладка, метки нет, ключа нет, кнопка «Создать ключ» видна",
              (f["place"], f["mark"], f["key"], f["make"], f["persist"]),
              ("ВКЛАДКА", "МЕТКИ НЕТ", "КЛЮЧА НЕТ", False, "СОГЛАСИЛСЯ"))
    res.ok("адрес с хвостом назван, это не адрес из манифеста", f["url"].startswith("/app/proba?c=TEST | ")
           and "Хвост ?c= есть: TEST" in f["url"] and "не адрес из манифеста" in f["url"], f["url"])
    res.ok("ECDH, HKDF и AES-GCM прогнаны по-настоящему", f["crypto"].startswith("ВСЁ УМЕЕТ")
           and all(f"{n}: да" in f["crypto"] for n in ("ECDH P-256", "HKDF-SHA-256", "AES-128-GCM")), f["crypto"])
    m = out["made"]
    res.ok("после кнопок: метка видна, ключ цел, второй раз создать нельзя", m["mark"] == "ВИДНА, поставила: вкладка"
           and m["key"].startswith("КЛЮЧ ЦЕЛ") and "прошло дней: 0" in m["key"] and m["make"] is True, repr(m))
    res.check("закрытые ключи неизвлекаемые", m["extractable"], [False, False])
    i = out["icon"]
    res.check("значок в общей памяти: видит метку вкладки и тот же ключ",
              (i["place"], i["mark"], i["key"], i["kept"]), ("ЗНАЧОК", "ВИДНА, поставила: вкладка", "КЛЮЧ ЦЕЛ", True))
    res.ok("значок открыт адресом из манифеста, хвоста нет", "Хвоста ?c= нет. Это адрес из манифеста" in i["url"], i["url"])
    b = out["both"]
    res.check("метки вкладки и значка живут рядом", b["mark"], "ВИДНА, поставила: вкладка и значок")
    lines = (b.get("copied") or "").split("\n")
    res.check("«Скопировать всё» — строка на каждый вопрос и браузер", [x.split(":")[0].split(",")[0] for x in lines],
              ["Проба DentPilot", "Где открыто", "Адрес", "Метка", "Ключ", "Просьба не стирать память", "Шифрование",
               "Браузер", "Открытия"] + [x.split(":")[0].split(",")[0] for x in lines[9:]])
    res.check("журнал хранит первый взгляд: вкладка без ключа, значок до нажатий, значок после перезапуска",
              [re.sub(r"^\S+ \S+ ", "", x) for x in lines[9:]],
              ["вкладка /app/proba?c=TEST, МЕТКИ НЕТ, КЛЮЧА НЕТ",
               "значок /app/proba?start=1, ВИДНА, поставила: вкладка, КЛЮЧ ЦЕЛ",
               "значок /app/proba?start=1, ВИДНА, поставила: вкладка и значок, КЛЮЧ ЦЕЛ"])
    want = ("Поставить метку", "Создать ключ", "на главный экран", "Закройте", "Скопировать всё")
    ro = ("Pune semnul", "Creează cheia", "ecranul principal", "Închideți", "Copiază tot")
    res.check("подсказка ведёт по шагам до «Скопировать всё», на двух языках",
              [w in n and r in n for w, r, n in zip(want, ro, out["next"], strict=True)], [True] * 5)
    res.ok("ключ пропал — подсказка просит прислать итог, а не создать ключ заново",
           "Скопировать всё" in out["gone"].pop("next"))
    res.check("ключ исчез, запись о нём осталась — «пропал», не «нет»", out["gone"], {"key": "КЛЮЧ ПРОПАЛ", "make": False})
    res.ok("нет и записи о ключе — страница не уверяет, что его не создавали: память могла исчезнуть целиком",
           "память стёрта целиком" in out["apart"]["why"], out["apart"]["why"])
    a = out["apart"]
    res.check("значок с отдельной памятью: ни метки, ни ключа", (a["mark"], a["key"]), ("МЕТКИ НЕТ", "КЛЮЧА НЕТ"))
    res.ok("подменённый закрытый ключ — «не работает», не «цел»", out["swapped"].startswith("КЛЮЧ НЕ РАБОТАЕТ"),
           out["swapped"])
    n = out["nodb"]
    res.ok("база закрыта: «не проверить» словами, без кнопки, что затёрла бы ключ; остальное видно",
           n["key"].startswith("НЕ ПРОВЕРИТЬ") and n["make"] is True and "IndexedDB: ошибка" in n["mark"]
           and n["persist"] == "БРАУЗЕР НЕ УМЕЕТ", repr(n))
    res.check("«это не Safari» — только у чужого браузера и встроенного окна, не у Safari и не у значка", out["apple"],
              {"safari": False, "view": True, "chrome": True, "icon": False})
    _pairs(res, js)


def _pairs(res: Result, js: str) -> None:
    """Слом скрипта обязан быть виден теми же проверками."""
    def broken(was: str, now: str) -> dict:
        return _play(js.replace(was, now))[0] if js.count(was) == 1 else {"место": f"{js.count(was)} раз: {was}"}

    out = broken('generateKey(SIGN, false, ["sign", "verify"])', 'generateKey(SIGN, true, ["sign", "verify"])')
    res.ok("пара: извлекаемый ключ подписи — «не работает»", out.get("made", {}).get("key", "").startswith("КЛЮЧ НЕ РАБОТАЕТ")
           and out["made"]["extractable"] == [True, False], repr(out)[:300])
    out = broken('throw new Error("подпись не сошлась")', "void 0")
    res.ok("пара: проверка подписи снята — подмена ключа проходит за целый",
           out.get("swapped", "").startswith("КЛЮЧ ЦЕЛ"), repr(out)[:300])
    out = broken('was ? "КЛЮЧ ПРОПАЛ" : "КЛЮЧА НЕТ"', '"КЛЮЧА НЕТ"')
    res.check("пара: пропажа не отличается от «не создавали»", out.get("gone", {}).get("key"), "КЛЮЧА НЕТ")
