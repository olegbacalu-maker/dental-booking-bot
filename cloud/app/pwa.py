"""Кабинет клиники на телефоне: значок на экране, своё окно, вход на 30 дней с последнего открытия.

Вход в кабинет (Google или код на e-mail) — строка `cont_sessions`, кука `dp_cont` несёт запись и сессию
(`auth.account_cookie`). Кука без живой строки не пускает: так «Ieșire» и «Deconectează» гасят вход на сервере,
а не только у себя в браузере, — потерянный телефон закрывается из кабинета на другом устройстве.

Сессия браузера (`app=0`) живёт `auth.ACCOUNT_TTL` от входа и не продлевается. Окно установленного приложения
на телефоне один раз просит метку (`mark_app`): сервер заводит НОВУЮ сессию `app=1`, и её срок `APP_DAYS`
продлевается каждым открытием кабинета (`slide`). Новая, а не та же: iOS при установке копирует куки Safari в
окно, и продление досталось бы заодно вкладке браузера. Метку получает только телефон или планшет
(`phone_ua`): приложение, поставленное на компьютер, остаётся сессией браузера.

Список «Telefoane conectate» — сессии `app=1` всех записей с входом в клинику: любой директор клиники видит и
отключает телефоны клиники (`phones`, `disconnect`). Отключение уносит и подписки уведомлений этого телефона.

Манифест, `sw.js`, значки и страница «нет сети» — без входа: браузер берёт манифест и `sw.js` без куки.
`sw.js` кэширует ОДНУ страницу — «нет сети»: страницы кабинета с нотами и формами оплаты в кэш не попадают, и
после выхода на телефоне чистить нечего. Ещё он показывает уведомления push (push.py) и по нажатию открывает
кабинет.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from . import auth, catalog, db

APP_DAYS = 30
APP_TTL = APP_DAYS * 24 * 3600
WEB_TTL = auth.ACCOUNT_TTL
# телефонов-приложений на одну учётную запись: каждая установка заводит строку, лишние — самые давние
PHONES_MAX = 10
# кнопка Google на странице входа в окне приложения на iPhone: Google может увести вход в отдельное окно Safari,
# где кука окна приложения не видна; живой телефон решает, оставить её второй или убрать
IOS_GOOGLE = True

ASSETS = pathlib.Path(__file__).resolve().parent / "assets" / "app"
ICONS = {"32": "icon-32.png", "180": "icon-180.png", "192": "icon-192.png", "512": "icon-512.png",
         "maskable-512": "icon-maskable-512.png"}
ICON_PATH = "/aplicatie/icon-{key}.png"
OFFLINE_PATH = "/aplicatie/fara-internet"
MANIFEST_PATH = "/manifest.webmanifest"
SW_PATH = "/sw.js"
COLOR = "#0E9F8A"
HOME = "/app"

MANIFEST = {
    "id": "/cont",
    "name": "DentPilot — contul clinicii",
    "short_name": "DentPilot",
    "start_url": "/cont",
    # вход Google возвращается через /auth/google…: при scope /cont он выводил бы из окна приложения
    "scope": "/",
    "display": "standalone",
    "lang": "ro",
    "dir": "ltr",
    "theme_color": COLOR,
    "background_color": COLOR,
    "icons": [
        {"src": ICON_PATH.format(key="192"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": ICON_PATH.format(key="512"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": ICON_PATH.format(key="maskable-512"), "sizes": "512x512", "type": "image/png",
         "purpose": "maskable"},
    ],
}

# Перехват — только навигации приложения (`_inside`): при обрыве сети вместо ошибки браузера — своя страница из кэша.
# Ничего, кроме неё, в кэш не кладётся (см. шапку модуля).
# Уведомление показывается ВСЕГДА и внутри waitUntil, даже из неразобранного тела: Chrome за push без показа
# выводит своё «обновлено в фоне», Safari после трёх таких снимает подписку, а показ после конца события для
# обоих — тоже «без показа». Нажатие ведёт только в приложение этого сайта, что бы ни пришло в теле.
_SW = """const OFFLINE = "%(offline)s";
const CACHE = "dp-offline-%(ver)s";
const ICON = "%(icon)s";
const FALLBACK = "DentPilot — deschideți contul";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.add(OFFLINE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const r = e.request;
  if (r.mode !== "navigate" || r.method !== "GET") return;
  const u = new URL(r.url);
  if (u.origin !== self.location.origin) return;
  if (%(skip)s) return;
  e.respondWith(fetch(r).catch(() => caches.match(OFFLINE)));
});

function inside(to) {
  try {
    const u = new URL(to, self.location.origin);
    if (u.origin === self.location.origin && (%(own)s)) return u.href;
  } catch (err) { /* не адрес */ }
  return new URL("%(home)s", self.location.origin).href;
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
  e.waitUntil(self.registration.showNotification(text(n.title) || FALLBACK, {
    body: text(n.body), tag: tag, renotify: tag !== "", lang: "ro", icon: ICON, data: {navigate: inside(n.navigate)},
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const to = inside(e.notification.data && e.notification.data.navigate);
  e.waitUntil(self.clients.matchAll({type: "window", includeUncontrolled: true}).then((ws) => {
    const w = ws.find((x) => new URL(x.url).origin === self.location.origin);
    if (!w) return self.clients.openWindow(to);
    return w.focus().then((f) => (f || w).navigate(to)).catch(() => self.clients.openWindow(to));
  }));
});
"""


def manifest_json() -> str:
    """`id` прежний и с общим входом `/app`: другой `id` — второе приложение на телефоне и потерянные уведомления."""
    m = {**MANIFEST, "name": "DentPilot", "start_url": HOME} if catalog.ON else MANIFEST
    return json.dumps(m, ensure_ascii=False, indent=1)


def _inside() -> tuple[str, ...]:
    """Разделы, чьи страницы открываются в окне приложения."""
    return ("/cont", HOME) if catalog.ON else ("/cont",)


def sw_js(offline_html: str) -> str:
    """Текст `sw.js`. Имя кэша — от страницы «нет сети»: правка страницы меняет байты `sw.js`, браузер ставит
    новый и забирает новую страницу, старый кэш снимается."""
    ver = hashlib.sha256(offline_html.encode("utf-8")).hexdigest()[:12]
    return _SW % {
        "offline": OFFLINE_PATH, "ver": ver, "icon": ICON_PATH.format(key="192"), "home": _inside()[-1],
        "skip": " && ".join(f'u.pathname !== "{p}" && !u.pathname.startsWith("{p}/")' for p in _inside()),
        "own": " || ".join(f'u.pathname === "{p}" || u.pathname.startsWith("{p}/")' for p in _inside())}


def icon(key: str) -> bytes | None:
    """Значок по ключу словаря — не по адресу: имя файла из запроса на диск не попадает."""
    name = ICONS.get(key)
    return (ASSETS / name).read_bytes() if name else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _key(sid: str) -> str:
    """Имя телефона в разметке и адресе «Deconectează»: сама сессия в страницу не попадает."""
    return hashlib.sha256(sid.encode("utf-8")).hexdigest()[:20]


def open_session(con: sqlite3.Connection, aid: str, app: bool = False, label: str = "") -> tuple[str, int]:
    """Новая сессия кабинета (в транзакции immediate вызывающего) → (sid, срок куки в секундах)."""
    now = _now()
    ttl = APP_TTL if app else WEB_TTL
    sid = secrets.token_urlsafe(24)
    con.execute("INSERT INTO cont_sessions(id, account_id, app, label, created_at, seen_at, expires_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (sid, aid, 1 if app else 0, label[:60], now.strftime(db.TS), now.strftime(db.TS),
                 (now + timedelta(seconds=ttl)).strftime(db.TS)))
    return sid, ttl


def session(con: sqlite3.Connection, aid: str, sid: str) -> sqlite3.Row | None:
    """Учётная запись живой сессии → строка accounts с `sid` и `app`, или None: сессии нет, она чужая,
    срок вышел, запись отвязана (каскад унёс и сессию)."""
    return con.execute("SELECT a.*, s.id AS sid, s.app AS app FROM cont_sessions s "
                       "JOIN accounts a ON a.id = s.account_id "
                       "WHERE s.id=? AND s.account_id=? AND s.expires_at > ?",
                       (sid, aid, db.now_iso())).fetchone()


def is_app(acc) -> bool:
    """Сессия установленного приложения на телефоне. У сессии кнопки программы ключа `app` нет."""
    return acc is not None and "app" in acc.keys() and bool(acc["app"])


def slide(con: sqlite3.Connection, sid: str) -> int:
    """Открытие кабинета в приложении: срок — снова APP_DAYS от сейчас → срок куки. Только `app=1`."""
    now = _now()
    con.execute("UPDATE cont_sessions SET seen_at=?, expires_at=? WHERE id=? AND app=1",
                (now.strftime(db.TS), (now + timedelta(seconds=APP_TTL)).strftime(db.TS), sid))
    return APP_TTL


def mark_app(con: sqlite3.Connection, acc, label: str) -> tuple[str, int]:
    """Окно приложения на телефоне → новая сессия `app=1` той же записи (→ sid, срок куки). Прежняя
    сессия браузера остаётся как была. Сверх PHONES_MAX уходят самые давно открытые — с подписками."""
    sid, ttl = open_session(con, acc["id"], app=True, label=label)
    old = con.execute("SELECT id FROM cont_sessions WHERE account_id=? AND app=1 "
                      "ORDER BY seen_at DESC, created_at DESC LIMIT -1 OFFSET ?",
                      (acc["id"], PHONES_MAX)).fetchall()
    for r in old:
        _drop(con, r["id"])
    return sid, ttl


def _drop(con: sqlite3.Connection, sid: str) -> None:
    con.execute("DELETE FROM push_subs WHERE session_id=?", (sid,))
    con.execute("DELETE FROM cont_sessions WHERE id=?", (sid,))


def close(con: sqlite3.Connection, aid: str, sid: str) -> None:
    """«Ieșire»: сессия и подписки уведомлений этого входа."""
    if con.execute("SELECT 1 FROM cont_sessions WHERE id=? AND account_id=?", (sid, aid)).fetchone():
        _drop(con, sid)


def phones(con: sqlite3.Connection, clinic_id: str, own_sid: str = "") -> list[dict]:
    """Телефоны-приложения записей с входом в клинику, последний открытый первым; `push` — есть ли у телефона
    подписка уведомлений."""
    rows = con.execute("SELECT s.id, s.label, s.created_at, s.seen_at, a.email, "
                       "EXISTS(SELECT 1 FROM push_subs p WHERE p.session_id = s.id) AS push FROM cont_sessions s "
                       "JOIN account_clinics x ON x.account_id = s.account_id "
                       "JOIN accounts a ON a.id = s.account_id "
                       "WHERE x.clinic_id=? AND s.app=1 AND s.expires_at > ? ORDER BY s.seen_at DESC",
                       (clinic_id, db.now_iso())).fetchall()
    return [{"key": _key(r["id"]), "label": r["label"] or "Telefon", "email": r["email"] or "",
             "created_at": r["created_at"], "seen_at": r["seen_at"], "own": bool(own_sid) and r["id"] == own_sid,
             "push": bool(r["push"])}
            for r in rows]


def disconnect(con: sqlite3.Connection, clinic_id: str, key: str) -> str | None:
    """«Deconectează» → sid отключённого телефона или None: такого телефона у записей клиники нет."""
    rows = con.execute("SELECT s.id FROM cont_sessions s JOIN account_clinics x ON x.account_id = s.account_id "
                       "WHERE x.clinic_id=? AND s.app=1", (clinic_id,)).fetchall()
    for r in rows:
        if secrets.compare_digest(_key(r["id"]), key):
            _drop(con, r["id"])
            return r["id"]
    return None


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Ежедневная задача (в транзакции immediate вызывающего): сессии с истёкшим сроком → сколько стёрто.
    Подписки уведомлений остаются: телефон, который месяц не открывали, вход теряет, уведомления — нет."""
    return con.execute("DELETE FROM cont_sessions WHERE expires_at < ?", (now.strftime(db.TS),)).rowcount


_PHONE = re.compile(r"Android|iPhone|iPad|iPod")


def phone_ua(ua: str, touch: int = 0) -> bool:
    """Телефон или планшет. iPad с видом компьютера называет себя «Macintosh» — его выдаёт касание из JS."""
    return bool(_PHONE.search(ua or "")) or ("Macintosh" in (ua or "") and touch > 1)


def label(ua: str, touch: int = 0) -> str:
    """Подпись телефона в списке: система и браузер, без модели и номеров версий."""
    ua = ua or ""
    if "Android" in ua:
        for mark, name in (("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"), ("EdgA", "Edge"),
                           ("OPR", "Opera"), ("Chrome", "Chrome")):
            if mark in ua:
                return f"Android · {name}"
        return "Android"
    if "iPhone" in ua or "iPod" in ua:
        return "iPhone"
    if "iPad" in ua or ("Macintosh" in ua and touch > 1):
        return "iPad"
    return "Telefon"
