"""Значок телефона сотрудника: свой манифест и свой `sw-zi.js` — оболочка без сети и уведомления."""
# отдельно от `pwa.py`: у кабинета другой адрес, другое хранилище и свой `id` манифеста
from __future__ import annotations

import hashlib
import json

from . import pwa, tel_page, tel_text

MANIFEST = {
    "id": tel_page.HOME,
    "name": tel_text.T["Z20/2"],
    "short_name": tel_text.T["Z20"],
    "start_url": tel_page.HOME,
    "scope": "/app/",
    "display": "standalone",
    "lang": "ro",
    "dir": "ltr",
    "theme_color": "#ffffff",
    "background_color": "#ffffff",
    "icons": pwa.MANIFEST["icons"],
}

# Сеть — первой: оболочка с сервера новее. Не ответила за три секунды — своя: в подвале без связи телефон открывается сразу.
_SW = """const HOME = "%(home)s", LINK = "%(link)s", FILES = %(files)s;
const CACHE = "dp-zi-%(ver)s", ICON = "%(icon)s", NAME = "%(name)s";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll([HOME, ...FILES])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith("dp-zi-") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function shell(r) {
  const live = fetch(r);
  // сервер перезапускают, и отвечает прокси: пустая страница вместо своей оболочки
  const good = live.then((x) => (x.status >= 500 ? Promise.reject(x) : x));
  const late = new Promise((_, no) => setTimeout(no, 3000));
  return Promise.race([good, late]).catch(() => caches.match(HOME).then((c) => c || live));
}

self.addEventListener("fetch", (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== self.location.origin) return;
  if (r.mode === "navigate" && (u.pathname === HOME || u.pathname === LINK)) return e.respondWith(shell(r));
  if (FILES.includes(u.pathname + u.search)) e.respondWith(caches.match(r).then((c) => c || fetch(r)));
});

function inside(to) {
  try {
    const u = new URL(to, self.location.origin);
    if (u.origin === self.location.origin && u.pathname === HOME) return u.href;
  } catch (err) { /* не адрес */ }
  return new URL(HOME, self.location.origin).href;
}

function text(v) {
  return typeof v === "string" ? v : "";
}

self.addEventListener("push", (e) => {
  let n = {};
  try {
    n = (e.data && e.data.json().notification) || {};
  } catch (err) {
    n = {};
  }
  const tag = text(n.tag);
  e.waitUntil(self.registration.showNotification(text(n.title) || NAME, {
    body: text(n.body), tag: tag, renotify: tag !== "", lang: "ro", icon: ICON, data: {navigate: inside(n.navigate)},
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const to = inside(e.notification.data && e.notification.data.navigate);
  e.waitUntil(self.clients.matchAll({type: "window", includeUncontrolled: true}).then((ws) => {
    const w = ws.find((x) => new URL(x.url).pathname === HOME);
    return w ? w.focus().catch(() => self.clients.openWindow(to)) : self.clients.openWindow(to);
  }));
});
"""


def manifest_json() -> str:
    return json.dumps(MANIFEST, ensure_ascii=False, indent=1)


def sw_js() -> str:
    """Имя кэша — от страницы и файлов: правка любого меняет байты `sw-zi.js`, и телефон забирает всё заново."""
    files, icon = tel_page.assets(), pwa.ICON_PATH.format(key="192")
    ver = hashlib.sha256((tel_page.page() + "".join(files)).encode()).hexdigest()[:12]
    return _SW % {"home": tel_page.HOME, "link": tel_page.LEAGA, "files": json.dumps(files), "ver": ver, "icon": icon, "name": tel_text.T["Z20/2"]}
