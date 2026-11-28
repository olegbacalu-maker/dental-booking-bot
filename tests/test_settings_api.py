"""Настройки: JSON API экранов раздела.

Старые серверные страницы настроек сняты 12.10.2026 — экраны рисует только
React, а данные (`_hub_tiles`, `faq.entries`, `lan.*_html`, `_val_hours`) и
правила сохранения отдаёт сервер. Сверки «как на старой странице» ушли вместе
с ней, а 13.10 (шаг 6) — и ключ `ui.react` с `?ui=legacy`.
"""
import base64
import json
import pathlib
import re
import tempfile
from datetime import datetime

from harness import FIXTURES, Client, Result, Server, _rmtree_settled

BOT = pathlib.Path(__file__).resolve().parents[1] / "bot"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 120
NO_KEY = {"ADMIN_KEY": ""}      # ветка PIN-файла — то, что получает клиника


def _j(r) -> dict:
    return json.loads(r.body)


def _rec(s: Server) -> dict:
    return json.loads((s.dir / "auth.json").read_text(encoding="utf-8"))


def _cfg(s: Server) -> dict:
    return json.loads(s.clinic.read_text(encoding="utf-8"))


def suite_hub(res: Result) -> None:
    """Плитки хаба — данными, с сервера."""
    with Server() as s:
        res.check("без входа — 401", Client(s.url).get("/api/settings/hub").status, 401)
        c = Client(s.url).login()
        d = _j(c.get("/api/settings/hub"))["data"]
        hrefs = [t["href"] for t in d["tiles"]]
        res.check("порядок плиток", hrefs[:6],
                  ["/admin/settings/system", "/admin/settings/clinic",
                   "/admin/settings/theme", "/admin/settings/hours",
                   "/admin/settings/services", "/admin/medici"])
        res.check("справка — последней", hrefs[-1], "/admin/settings/faq")
        res.ok("без dental.env плитки сети нет", "/admin/settings/lan" not in hrefs, f"{hrefs}")
        by = {t["href"]: t for t in d["tiles"]}
        sys_t = by["/admin/settings/system"]
        res.ok("система: иконка и тон именами, версия первым куском",
               sys_t["icon"] == "info" and sys_t["tone"] == "b"
               and sys_t["hint"][0]["t"].startswith("v"), f"{sys_t}")
        res.check("клиника: имя из профиля", by["/admin/settings/clinic"]["hint"],
                  [{"t": "Clinica Test"}])
        th = by["/admin/settings/theme"]["hint"]
        res.ok("тема: подпись стиля, точка цвета и hex",
               th[0]["t"].endswith(" · ") and "dot" in th[1] and th[2]["t"].startswith("#"),
               f"{th}")
        res.ok("часы: «azi 7:00–21:00» (фикстура без выходных)",
               by["/admin/settings/hours"]["hint"] == [{"t": "azi 7:00–21:00"}],
               f"{by['/admin/settings/hours']['hint']}")
        res.ok("услуги: число", by["/admin/settings/services"]["hint"][0]["t"].endswith(" servicii"),
               f"{by['/admin/settings/services']['hint']}")
        res.ok("врачи: активных трое", by["/admin/medici"]["hint"][0]["t"].startswith("3 activi"),
               f"{by['/admin/medici']['hint']}")
        res.ok("шифрование: кусок с иконкой или слово",
               by["/admin/settings/crypt"]["hint"] in ([{"t": "oprită"}],
                                                       [{"icon": "check", "t": "activă"}]),
               f"{by['/admin/settings/crypt']['hint']}")
        # группы (B5, шаг 9): порядок и подписи — с сервера, у каждой плитки
        # группа из этого списка (старая страница хаба снята 12.10)
        keys = [g["key"] for g in d["groups"]]
        res.check("группы в порядке «Параметров»",
                  keys, ["general", "programari", "medici", "date", "securitate", "ajutor"])
        res.ok("у каждой плитки группа из списка",
               all(t["group"] in keys for t in d["tiles"]),
               f"{[(t['href'], t.get('group')) for t in d['tiles']]}")
        res.check("порядок внутри групп — прежний порядок плиток",
                  [t["href"] for t in d["tiles"] if t["group"] == "general"],
                  ["/admin/settings/system", "/admin/settings/clinic", "/admin/settings/theme",
                   # «Stoc» (14.11) и «Registre» (10.11): каталоги разделов — в «General» после темы
                   "/admin/settings/stoc", "/admin/settings/registre"])

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_hub_"))
    env_path = tmp / "dental.env"
    env_path.write_text("TELEGRAM_TOKEN=\n", encoding="utf-8")
    try:
        with Server(env={"DENTART_ENV_FILE": str(env_path)}) as s:
            c = Client(s.url).login()
            by = {t["href"]: t for t in _j(c.get("/api/settings/hub"))["data"]["tiles"]}
            res.check("с dental.env — плитка сети с подписью «выключено»",
                      by.get("/admin/settings/lan", {}).get("hint"),
                      [{"t": "al doilea calculator, telefon — oprit"}])
            res.ok("плитки Telegram нет (бот удалён)", "/admin/settings/telegram" not in by,
                   f"{list(by)}")
    finally:
        _rmtree_settled(tmp)


def suite_lan(res: Result) -> None:
    """Сеть клиники: состояние и проза с сервера, переключение — тот же
    _set_lan, что у формы; брандмауэр в тестах не трогаем (UAC)."""
    with Server() as s0:
        c0 = Client(s0.url).login()
        res.check("без dental.env — 404", c0.get("/api/settings/lan").status, 404)
        res.check("без dental.env и POST — 404",
                  c0.post_json("/api/settings/lan", {"mode": "on"}).status, 404)

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_lanapi_"))
    env_path = tmp / "dental.env"
    env_path.write_text("TELEGRAM_TOKEN=\n", encoding="utf-8")
    try:
        with Server(env={"DENTART_ENV_FILE": str(env_path)}) as s:
            res.check("без входа — 401", Client(s.url).get("/api/settings/lan").status, 401)
            c = Client(s.url).login()
            d = _j(c.get("/api/settings/lan"))["data"]
            res.check("выключен", d["enabled"], False)
            res.ok("порт — число", isinstance(d["port"], int), f"{d['port']!r}")
            res.check("адреса нет, пока выключен", d["url"], "")
            res.ok("проза: предупреждение о второй установке",
                   "Nu instalați programul" in d["blocks"]["intro"], "предупреждения нет")
            res.ok("состояние: «oprit»", "oprit" in d["blocks"]["status"], d["blocks"]["status"][:80])
            res.ok("советов и брандмауэра нет, пока выключен",
                   d["blocks"]["tips"] == "" and d["blocks"]["firewall"] == "", "лишние блоки")

            r = c.post_json("/api/settings/lan", {"mode": "on"})
            res.check("включение — 200", r.status, 200)
            j = _j(r)
            res.check("код ok_set", j["code"], "ok_set")
            res.ok("вне настольного издания перезапуска и текста нет",
                   j["data"]["restart"] is False and j["data"]["text"] == "", f"{j['data']}")
            res.ok("dental.env получил DENTART_LAN=1",
                   "DENTART_LAN=1" in env_path.read_text(encoding="utf-8"), "флага нет")
            d = _j(c.get("/api/settings/lan"))["data"]
            res.check("включён", d["enabled"], True)
            res.ok("состояние: адрес с QR либо «нет сети»",
                   ("Activ" in d["blocks"]["status"] and d["url"].startswith("http://")
                    and "/qr?data=" in d["blocks"]["status"])
                   or "nu pare conectat" in d["blocks"]["status"], d["blocks"]["status"][:120])
            res.ok("советы приехали", "De știut" in d["blocks"]["tips"], "советов нет")
            res.ok("брандмауэр: да / нет / проверить нечем", d["firewall"] in (True, False, None),
                   f"{d['firewall']!r}")
            fw = d["fw"]
            res.ok("вердикт словами и сеть, в которой он получен",
                   fw is None or (fw["verdict"] in ("ok", "missing", "blocked", "shut")
                                  and {"category", "network"} <= set(fw)), f"{fw!r}")
            res.ok("«да / нет» выведено из вердикта",
                   (fw is None and d["firewall"] is None)
                   or (fw is not None and d["firewall"] == (fw["verdict"] == "ok")),
                   f"{fw!r} / {d['firewall']!r}")
            # кнопка лечит отсутствие разрешения и запрет на exe; «закрыты все
            # входящие» — настройка профиля Windows, и кнопка ей не поможет
            res.ok("блок с кнопкой ровно тогда, когда кнопка лечит",
                   bool(d["blocks"]["firewall"])
                   == (fw is not None and fw["verdict"] in ("missing", "blocked")), f"{fw!r}")
            res.ok("проверка связи под адресом",
                   "Verificarea legăturii" in d["blocks"]["status"]
                   or "nu pare conectat" in d["blocks"]["status"], d["blocks"]["status"][-200:])
            res.ok("прогон ходит с петли — из сети не пришёл никто",
                   "Încă niciun dispozitiv" in d["blocks"]["status"]
                   or "nu pare conectat" in d["blocks"]["status"], d["blocks"]["status"][-200:])
            res.ok("совета «сеть обязана быть Private» больше нет — кнопка разрешает и "
                   "публичную", "«Private», nu «Public»" not in d["blocks"]["tips"], "совет остался")

            r = c.post_json("/api/settings/lan", {"mode": "off"})
            res.check("выключение — ok_set", _j(r)["code"], "ok_set")
            res.ok("флаг в файле погашен",
                   "DENTART_LAN=1" not in env_path.read_text(encoding="utf-8"), "не погашен")
            res.ok("соседние ключи env уцелели",
                   "TELEGRAM_TOKEN=" in env_path.read_text(encoding="utf-8"), "затёрты")
            r = c.post_json("/api/settings/lan", {"mode": "sideways"})
            res.ok("неизвестный режим — 422 с полем", r.status == 422 and _j(r).get("field") == "mode",
                   r.body)
            res.check("брандмауэр без входа — 401",
                      Client(s.url).post_json("/api/settings/lan/firewall", {}).status, 401)
    finally:
        _rmtree_settled(tmp)


def suite_system(res: Result) -> None:
    """«Stare sistem»: версия, база, ПУТЬ к папке данных, обновление, вход.

    ⭐ Главное, что стережётся, — ФАКТ вместо описания. Это единственный экран,
    по которому директор сверяет, куда программа пишет; описание раскладки
    словами протухает молча (хвост P1, 21.09: семь фраз уехали клиникам,
    описывая «рядом с exe»), а путь из того же места, куда программа пишет, —
    нет.
    """
    with Server() as s:
        res.check("без входа — 401", Client(s.url).get("/api/settings/system").status, 401)
        c = Client(s.url).login()
        d = _j(c.get("/api/settings/system"))["data"]
        res.ok("версия — три числа", d["version"].count(".") == 2, f"{d['version']!r}")
        res.check("база названа", d["db"], "SQLite (local, data/dental.db)")
        # ⚠️ Прогон идёт ИЗ ИСХОДНИКОВ, а раскладку задаёт лаунчер
        # (`$DENTART_DATA_DIR`): здесь её нет, и строки быть не должно вовсе.
        # Врать «папка рядом с exe» — ровно то, чем кончился хвост P1.
        res.check("без заданной раскладки пути нет", d["folder"]["path"], "")
        res.ok("рядом с путём сказано, что в нём лежит",
               "copiile de rezervă" in d["folder"]["hint"], d["folder"]["hint"])
        res.ok("вход: значок и слово по отдельности",
               d["access"]["icon"] == "lock" and d["access"]["text"],
               f"{d['access']}")
        res.ok("обновление: состояние из перечисления",
               d["update"]["state"] in ("self", "pending", "link", "fresh",
                                        "unknown", "checking"), f"{d['update']}")
        res.ok("у состояния есть слово для человека", bool(d["update"]["text"]),
               f"{d['update']}")
        res.ok("ссылка непуста ТОЛЬКО там, где качать надо руками",
               bool(d["update"]["url"]) == (d["update"]["state"] == "link"),
               f"{d['update']}")
        res.check("канал stable строки не даёт", d["channel"], None)
        res.ok("почта поддержки на месте", "@" in d["feedback"], d["feedback"])
        res.ok("проза о локальности приехала обоими языками",
               "funcționează local" in d["privacy"]
               and "работает локально" in d["privacy"], d["privacy"][:80])
        # Бот удалён 03.11.2026: строки канала нет и поля в модели тоже
        res.ok("строки канала Telegram нет", "telegram" not in d, "поле telegram вернулось")
        # Строка «Notificări Windows» — только под оболочкой: ключ в модели есть
        # всегда (рядом с autostart), вне оболочки он пуст. Состояния и кнопку
        # проверки держит test_notices.suite_windows.
        res.ok("без оболочки строки уведомлений Windows нет: ключ есть и пуст",
               "notices" in d and d["notices"] is None and d["autostart"] is None, repr(d.get("notices")))
        res.check("и кнопки проверки нет — 404",
                  c.post_json("/api/settings/notices/test", {}).status, 404)

        r = c.post_json("/api/settings/system/check", {})
        res.check("проверка обновлений — 200", r.status, 200)
        res.ok("ответ — СВЕЖАЯ модель целиком, а не «проверено»",
               _j(r)["data"]["version"] == d["version"] and "update" in _j(r)["data"],
               f"{_j(r)['data'].keys()}")

    # ⭐ Раскладка задана лаунчером — экран показывает ФАКТ. Это единственное
    # место, по которому директор сверяет, куда программа пишет, поэтому путь
    # ЦЕЛИКОМ: сокращение вроде «%ProgramData%» с адресной строкой Проводника
    # не сверить.
    with Server(env={"DENTART_DATA_DIR": str(FIXTURES)}) as s:
        c = Client(s.url).login()
        d = _j(c.get("/api/settings/system"))["data"]
        res.check("папка данных — та, что задал лаунчер", d["folder"]["path"],
                  str(FIXTURES))

    # ⭐ Канал НЕ stable виден намеренно: на этой машине обновление приходит
    # раньше, чем клиникам, и перепутать её с боевой установкой нельзя.
    with Server(env={"DENTART_CHANNEL": "beta"}) as s:
        c = Client(s.url).login()
        ch = _j(c.get("/api/settings/system"))["data"]["channel"]
        res.ok("beta названа и объяснена",
               ch and "beta" in ch["name"] and "ÎNAINTE" in ch["warn"], f"{ch}")

    s = Server(env=NO_KEY)
    with s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "3333"})
        page = boss.get("/admin/settings/system").body
        res.ok("узел React", 'data-screen="settings_system"' in page, "узла нет")
        res.ok("старой таблицы нет", "Stare sistem</h2>" not in page, "две разметки")
        res.ok("вход по PIN виден как PIN",
               _j(boss.get("/api/settings/system"))["data"]["access"]["text"] == "PIN setat",
               "вход назван не так")
        ana = Client(s.url)
        ana.post("/admin/login", password="3333", next="/admin")
        res.check("регистратуре JSON закрыт", ana.get("/api/settings/system").status, 403)
        res.check("и проверка обновлений закрыта",
                  ana.post_json("/api/settings/system/check", {}).status, 403)


def suite_crypt(res: Result) -> None:
    """Шифрование картотеки: состояние, проза и заказ.

    ⭐ Раздел до 21.09 не был покрыт НИ ОДНОЙ проверкой, и это самое дорогое
    место продукта: ошибка здесь не роняет программу, а тихо отнимает у
    клиники доступ к картотеке навсегда. Поэтому проверок больше, чем у
    соседних разделов настроек.
    """
    with Server() as s:
        res.check("без входа — 401", Client(s.url).get("/api/settings/crypt").status, 401)
        c = Client(s.url).login()
        d = _j(c.get("/api/settings/crypt"))["data"]
        res.check("состояние: выключено", d["state"], "off")
        res.check("адрес листа — от сервера", d["sheet"], "/admin/settings/crypt/sheet")
        b = d["blocks"]
        # ⭐ Три абзаца «что даёт / чего стоит / чего НЕ делает» — решение Олега
        # 08-09: раздел не уговаривает, он называет цену. Потеряйся один — и
        # экран станет рекламой шифрования, за которым стоит потеря базы.
        res.ok("сказано, что не обязательно", "Nu este obligatorie" in b["status"], b["status"][:80])
        res.ok("сказано, что оно даёт", "Ce face" in b["what"], b["what"][:80])
        res.ok("сказано, чего стоит: лист и потеря без него",
               "foaia de recuperare" in b["cost"] and "nu poate fi reparată" in b["cost"],
               b["cost"][:120])
        res.ok("сказано, чего НЕ делает", "Ce NU face" in b["limit"], b["limit"][:80])
        res.ok("заметки о копиях в выключенном состоянии нет", b["note"] == "", b["note"][:60])

        r = c.post_json("/api/settings/crypt/prepare", {})
        res.check("подготовка — 200", r.status, 200)
        res.check("ответ ведёт на печатный лист", _j(r)["data"]["sheet"],
                  "/admin/settings/crypt/sheet")
        sheet = c.get("/admin/settings/crypt/sheet").body
        res.ok("лист показывает код", "Foaie de recuperare" in sheet, sheet[:120])
        code = re.search(r"class=\"code\">([^<]+)<", sheet)
        res.ok("код на листе нашёлся", code is not None, sheet[:200])
        first = code.group(1).strip() if code else ""

        # ⛔ Второе нажатие НЕ создаёт новый ключ (враждебное ревью 08-09):
        # иначе напечатанный лист перестаёт открывать базу, а человек об этом
        # не узнает до смены ПК.
        res.check("второе нажатие — тоже 200",
                  c.post_json("/api/settings/crypt/prepare", {}).status, 200)
        again = re.search(r"class=\"code\">([^<]+)<",
                          c.get("/admin/settings/crypt/sheet").body)
        res.check("код НЕ сменился", again.group(1).strip() if again else "", first)

        # ⭐ Заказ кладёт ГАЛОЧКА на листе, а не подготовка: закрытая без
        # подтверждения страница не должна оставлять на диске приказ шифровать.
        res.ok("до подтверждения заказа на диске нет",
               not (s.dir / "db-key.pending").exists(), "заказ появился раньше галочки")
        c.post("/admin/settings/crypt/confirm", ack="1")
        res.ok("после галочки заказ лежит на диске",
               (s.dir / "db-key.pending").exists(), "заказа нет")
        d = _j(c.get("/api/settings/crypt"))["data"]
        res.check("состояние: заказано", d["state"], "pending")
        res.ok("в заказанном состоянии проза уговаривания исчезла",
               d["blocks"]["what"] == "" and d["blocks"]["cost"] == "",
               "проза осталась")
        res.ok("сказано, что применится при следующем запуске",
               "la următoarea pornire" in d["blocks"]["status"], d["blocks"]["status"][:80])

        # ⛔ Нажатие при УЖЕ включённом шифровании — отказ, а не новый ключ:
        # заказ на переезд не выполнился бы никогда (база под старым ключом),
        # а лист напечатался бы с ключом, который не открывает ничего.
        (s.dir / "db.key").write_text("x", encoding="utf-8")
        r = c.post_json("/api/settings/crypt/prepare", {})
        res.check("при включённом шифровании подготовка отказывает", r.status, 409)
        res.check("и называет причину словом", _j(r)["code"], "crypt_on")
        (s.dir / "db.key").unlink()

        r = c.post_json("/api/settings/crypt/off", {})
        res.check("выключение — 200", r.status, 200)
        res.check("код ok_set", _j(r)["code"], "ok_set")
        res.ok("вне настольного издания текста перезапуска нет",
               _j(r)["data"]["text"] == "" and _j(r)["data"]["restart"] is False,
               f"{_j(r)['data']}")
        # ⛔ Сам переезд делает ЛАУНЧЕР до старта приложения: подмена файла под
        # открытым соединением с -wal/-shm даёт порчу часами позже.
        res.ok("страница только ЗАКАЗЫВАЕТ расшифровку",
               (s.dir / "db-decrypt.request").exists(), "заказа на расшифровку нет")

    # ---- права: деньги и настройки закрыты не только в меню ----
    s = Server(env=NO_KEY)
    with s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "3333"})
        page = boss.get("/admin/settings/crypt").body
        res.ok("узел React", 'data-screen="settings_crypt"' in page, "узла нет")
        res.ok("старой кнопки нет", "Pregătește criptarea" not in page, "две разметки")
        # ⛔ Лист остаётся серверным: он обязан открываться, когда бандл не
        # загрузился, — иначе код, без которого база не откроется, показать нечем.
        boss.post_json("/api/settings/crypt/prepare", {})
        res.ok("лист восстановления серверный",
               "Foaie de recuperare" in boss.get("/admin/settings/crypt/sheet").body,
               "лист уехал в React")
        ana = Client(s.url)
        ana.post("/admin/login", password="3333", next="/admin")
        res.check("регистратуре JSON закрыт", ana.get("/api/settings/crypt").status, 403)
        res.check("и подготовка закрыта",
                  ana.post_json("/api/settings/crypt/prepare", {}).status, 403)
        res.check("и выключение закрыто",
                  ana.post_json("/api/settings/crypt/off", {}).status, 403)
        res.ok("форма выключения старой страницы снята",
               ana.post("/admin/settings/crypt/off").status in (404, 405), "форма жива")


def suite_faq(res: Result) -> None:
    """Справка: вопросы и ответы данными, с сервера."""
    with Server() as s:
        c = Client(s.url).login()
        d = _j(c.get("/api/settings/faq"))["data"]
        res.ok("вопросов не меньше десяти", len(d["items"]) >= 10, f"{len(d['items'])}")
        res.check("контакт — почта поддержки", d["contact"], "contact@dentpilot.md")
        first = d["items"][0]
        res.ok("первый вопрос — про копии", "copii de rezervă" in first["question"], first["question"])
        res.check("иконка — имя, не разметка", first["icon"], "save")
        res.ok("ответ — HTML с абзацами", "<p" in first["answer"] and "<svg" not in first["question"],
               first["answer"][:60])
        res.ok("ответ про 7-Zip есть",
               any("7-Zip" in it["answer"] for it in d["items"]), "нет")
        res.ok("абзаца про токен бота нет",
               not any("tokenul botului" in it["answer"] for it in d["items"]), "есть")

        # BitLocker (сверка 18.10): справка называет КАЖДУЮ строку, которую
        # «Stare sistem» может показать (`bitlocker._CODES` + «не проверено»),
        # и совет к ней. ⚠️ Список советов в faq.py ВКЛЮЧАЕТ коды: новый код
        # без строки там справка молча не назовёт — поэтому сверка от
        # программы, а не от списка справки. Диск — любой: проверка в фоне
        # могла ещё не вернуться, тогда справка подставляет «C:».
        bl = next((it["answer"] for it in d["items"] if "BitLocker" in it["question"]), "")
        res.ok("есть вопрос про BitLocker", bool(bl), "нет")
        res.ok("BitLocker: первой строкой — этот компьютер",
               "Pe acest calculator, acum:" in bl, bl[:80])
        res.ok("BitLocker: Windows Home — предупреждение во вкладке",
               "Home" in bl and "necriptat" in bl, "про Home ни слова")
        import sys
        bot = str(pathlib.Path(__file__).resolve().parents[1] / "bot")
        if bot not in sys.path:
            sys.path.insert(0, bot)
        from app.core import bitlocker         # без импортов проекта — как лаунчер
        missing = []
        for code, (tone, tpl) in [*bitlocker._CODES.items(),
                                  (None, ("unknown", bitlocker.describe(None)[1]))]:
            said = tpl if tone == "ok" else tpl.split(" — ")[0]
            rx = re.escape(said).replace(re.escape("{d}"), "[A-Z?]:")
            if not re.search(rf"<li><b>{rx}</b> — ", bl):
                missing.append(str(code))
        res.ok("BitLocker: каждая строка «Stare sistem» названа с советом",
               not missing, "без совета: " + ", ".join(missing))

        # Числа правил — из программы, а не литералами в справке
        src = (pathlib.Path(__file__).resolve().parents[1] / "bot" / "app" / "core"
               / "auth.py").read_text(encoding="utf-8")
        pin_lan = re.search(r"^PIN_MIN_LAN = (\d+)", src, re.M)
        ttl_lan = re.search(r"^COOKIE_TTL_LAN = 60 \* 60 \* (\d+)", src, re.M)
        lan = next((it["answer"] for it in d["items"]
                    if "două calculatoare" in it["question"]), "")
        res.ok("правила сети нашлись в auth.py", bool(pin_lan and ttl_lan), "нет")
        if pin_lan and ttl_lan:
            res.ok("про сеть: минимум PIN, с которым откроется кнопка",
                   f"cel puțin {pin_lan.group(1)} cifre" in lan, "не назван")
            res.ok("про сеть: PIN спрашивается снова через срок куки",
                   f"după {ttl_lan.group(1)} ore" in lan, "не назван")
        res.ok("вход называется PIN, как на экране входа",
               any("PIN-ul de intrare" in it["question"] for it in d["items"])
               and not any("parola de intrare" in it["question"] + it["answer"]
                           for it in d["items"]),
               "в справке снова «parola de intrare»")

        # Сверка 02.11: справка называла места, которых на экранах нет, —
        # «Setări › SMS» (меню: SECTION_TITLE["sms"], плитка — иначе) и
        # «jurnalul de acces» (это «Activitate recentă»). Имя раздела и
        # предел автоотправки — из исходников, не литералом.
        everything = " ".join(it["question"] + it["answer"] for it in d["items"])
        res.ok("нет пункта «Setări › SMS», которого нет в меню",
               "Setări › SMS" not in everything, "снова «Setări › SMS»")
        res.ok("нет «jurnalul de acces» — лента зовётся «Activitate recentă»",
               "jurnalul de acces" not in everything and "Activitate recentă" in everything,
               "лента названа не так, как на экране")
        lay = (BOT / "app" / "core" / "layout.py").read_text(encoding="utf-8")
        sms_title = re.search(r'"sms": "([^"]+)"\}', lay)
        daily = re.search(r"^RECALL_AUTO_DAILY = (\d+)",
                          (BOT / "app" / "core" / "sms_plan.py").read_text(encoding="utf-8"), re.M)
        recall = next((it["answer"] for it in d["items"] if "Rechemări" in it["question"]), "")
        res.ok("Rechemări: раздел SMS — именем меню, предел — числом программы",
               bool(sms_title and daily) and f"<b>{sms_title.group(1)}</b>" in recall
               and f"cel mult {daily.group(1)} pe" in recall,
               recall[-700:])
        law = next((it["answer"] for it in d["items"] if "Legea 195" in it["question"]), "")
        res.ok("Legea 195: бумаги — в кабинете, «Documente», а не «scrieți-ne»",
               "fila <b>Documente</b>" in law and "Deschide contul clinicii" in law
               and "modelele informării" not in law, law[-700:])
        asked = [it["question"] for it in d["items"]]
        res.ok("новые вопросы 02.11: окно ×, конец срока, роли",
               any("×" in q for q in asked) and any("perioada de probă" in q for q in asked)
               and any("Cine ce vede" in q for q in asked), repr(asked))
        # Сверка 08.11: срок «Rechemări» — числом recall.LEAD; новые вопросы — условия,
        # новый компьютер, кабинет, филиалы — называют кнопки словами экранов
        lead = re.search(r"^LEAD = (\d+)",
                         (BOT / "app" / "core" / "recall.py").read_text(encoding="utf-8"), re.M)
        res.ok("Rechemări: за сколько дней до срока — числом recall.LEAD",
               bool(lead) and f"cu {lead.group(1)} zile înainte de termen" in recall, recall[:600])
        def _ans(word):
            return next((it["answer"] for it in d["items"] if word in it["question"]), "")
        terms, newpc = _ans("Termenii și condițiile"), _ans("calculator nou")
        cont, branch = _ans("contul clinicii"), _ans("filială")
        res.ok("новые вопросы 08.11: условия, новый компьютер, кабинет, филиалы",
               all((terms, newpc, cont, branch)), repr(asked))
        res.ok("условия: галочка и кнопка баннера, не замок, акт в «Documente»",
               "Am citit și accept" in terms and "<b>Accept</b>" in terms
               and "funcționează și fără acceptare" in terms and "Acceptarea termenilor" in terms,
               terms[:300])
        res.ok("новый компьютер: код из письма и «Nu a venit codul?» — словами формы",
               "Codul din e-mail" in newpc and "Activează programul" in newpc
               and "Nu a venit codul? Trimiteți din nou cererea" in newpc, newpc[:300])
        res.ok("кабинет: вход из программы и вкладки кабинета",
               "Deschide contul clinicii" in cont and "cloud.dentpilot.md/cont" in cont
               and all(t in cont for t in ("Licență și program", "Abonament și plăți", "Documente")),
               cont[:300])
        res.ok("филиалы: «Adaugă clinică» и код компьютера из кабинета",
               "Adaugă clinică" in branch and "Cod de activare pentru un calculator" in branch, branch[:300])
        win = next((it["answer"] for it in d["items"] if "×" in it["question"]), "")
        res.ok("окно ×: названы выход значка и галочка автозапуска",
               "Ieșire din DentPilot" in win and "Pornește DentPilot odată cu Windows" in win, win[:300])
        # lan-guard (2.8.0): вход по сети — имя и PIN; опасное — только с ПК
        # программы, одни слова в ответе о двух ПК и в отдельном вопросе
        net = next((it["answer"] for it in d["items"] if "al doilea calculator" in it["question"]), "")
        res.ok("сеть: вход — имя из списка и PIN, опасное — только с ПК программы",
               "alegeți-vă numele din listă" in lan and "doar pe calculatorul" in lan
               and "copia de rezervă pe stick" in net.lower(), net[:300])
        # Перечень «только с ПК программы» — фактом из auth.LOCAL_ONLY: каждый
        # маршрут списка обязан иметь слово в faq.LOCAL_WORDS (сверка от
        # программы — новый закрытый маршрут без слова справка не назовёт)
        import ast
        def _const(path, name):
            tree = ast.parse((BOT / "app" / path).read_text(encoding="utf-8"))
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(
                        getattr(x, "id", "") == name for x in node.targets):
                    return node.value
            return None
        routes = _const("core/auth.py", "LOCAL_ONLY")
        routes = [e.value for e in routes.args[0].elts] if routes is not None else []
        words = ast.literal_eval(_const("modules/settings/faq.py", "LOCAL_WORDS") or ast.Tuple(elts=[]))
        bare = [r for r in routes if not any(r.startswith(h) for hs, _ in words for h in hs)]
        res.ok("каждый маршрут auth.LOCAL_ONLY назван словом в FAQ",
               bool(routes) and not bare, "без слова: " + ", ".join(bare))
        said = [w for hs, w in words if any(r.startswith(hs) for r in routes)]
        res.ok("абзац двух ПК перечисляет закрытое из сети словами FAQ",
               bool(said) and ", ".join(said) in lan, lan[-500:])
        # Заказы лаунчеру (local-orders): справка цитирует баннер, а не пересказ
        msgs = (BOT / "app" / "core" / "messages.py").read_text(encoding="utf-8")
        banner = {k: v for k, v in re.findall(r'"(ord_\w+)": \("\w+", "([^"]+)"', msgs)}
        rest = next((it["answer"] for it in d["items"] if "restaurez" in it["question"]), "")
        crypt = next((it["answer"] for it in d["items"] if "criptarea evidenței" in it["question"]), "")
        res.ok("восстановление и шифрование цитируют баннеры заказов",
               bool(banner.get("ord_restored")) and banner["ord_restored"] in rest
               and bool(banner.get("ord_rejected")) and banner["ord_rejected"] in crypt
               and bool(banner.get("ord_decrypted")) and banner["ord_decrypted"] in crypt,
               repr(banner))
        term = next((it["answer"] for it in d["items"] if "perioada de probă" in it["question"]), "")
        res.ok("конец срока без лицензии: без строки «этот компьютер»",
               bool(term) and "Pe acest calculator" not in term, term[:200])

    # Конец срока у программы с файлом лицензии: даты и число дней льготы —
    # из самого файла (у пробного и у оплаты они разные), не литералом.
    from test_license_renew import KEY_ENV, _file
    lic_dir = pathlib.Path(tempfile.mkdtemp(prefix="dp_faq_lic_"))
    try:
        text = _file(1, None)
        (lic_dir / "license.json").write_text(text, encoding="utf-8")
        raw = json.loads(text)["payload"]
        claim = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        vu, gu = (datetime.strptime(claim[k], "%Y-%m-%dT%H:%M:%SZ")
                  for k in ("valid_until", "grace_until"))
        with Server(dir_=lic_dir, env=KEY_ENV) as s:
            c = Client(s.url).login()
            items = _j(c.get("/api/settings/faq"))["data"]["items"]
            term = next((it["answer"] for it in items if "perioada de probă" in it["question"]), "")
            res.ok("конец срока: строка этого компьютера, льгота — разностью дат файла",
                   "Pe acest calculator, acum:" in term
                   and f"încă {(gu - vu).days} zile" in term, term[:400])
    finally:
        _rmtree_settled(lic_dir)


def suite_hours(res: Result) -> None:
    """Часы работы: тот же payload, что слал скрипт страницы, та же _val_hours."""
    with Server() as s:
        c = Client(s.url).login()
        d = _j(c.get("/api/settings/hours"))["data"]
        res.check("семь дней по порядку", [x["key"] for x in d["days"]], list(DAYS))
        res.check("подписи дней — с сервера", d["days"][0]["label"], "Luni")
        res.check("диапазон часов из констант", d["range"], {"min": 7, "max": 21})
        res.check("часы фикстуры", d["hours"]["mon"], [7, 21])

        body = {"hours": {"mon": [9, 18], "tue": [9, 18], "wed": None, "thu": [9, 18],
                          "fri": [9, 18, 13, 14], "sat": None, "sun": None}}
        r = c.post_json("/api/settings/hours", body)
        res.check("сохранение — 200", r.status, 200)
        j = _j(r)
        res.check("код ok_set", j["code"], "ok_set")
        res.ok("ответ несёт сохранённые часы",
               j["data"]["hours"]["wed"] is None and j["data"]["hours"]["fri"] == [9, 18, 13, 14],
               f"{j['data']['hours']}")
        after = json.loads(s.clinic.read_text(encoding="utf-8"))
        res.ok("файл: среда закрыта, обед пятницы записан",
               after["hours"]["wed"] is None and after["hours"]["fri"] == [9, 18, 13, 14],
               f"{after['hours']}")
        res.ok("соседи профиля целы", after["name"] == "Clinica Test" and len(after["services"]) >= 4
               and len(after["doctors"]) == 4, "затёрты")
        before = s.clinic.read_bytes()
        c.post_json("/api/settings/hours", body)
        res.ok("повторный POST тождествен", s.clinic.read_bytes() == before, "файл изменился")

        r = c.post_json("/api/settings/hours", {"hours": {dd: None for dd in DAYS}})
        res.ok("вся неделя закрыта — 422 bad_set", r.status == 422 and _j(r)["code"] == "bad_set",
               r.body)
        r = c.post_json("/api/settings/hours", {"hours": {"mon": [9, 18, 13, 20]}})
        res.check("обед за пределами дня — 422", r.status, 422)
        r = c.post_json("/api/settings/hours", {"hours": {"mon": "9"}})
        res.check("день не списком — 422", r.status, 422)
        r = c.post_json("/api/settings/hours", {"hours": "x"})
        res.check("часы не объектом — 422", r.status, 422)
        res.ok("отказы файл не тронули",
               json.loads(s.clinic.read_text(encoding="utf-8"))["hours"]["fri"] == [9, 18, 13, 14],
               "тронули")


def suite_services(res: Result) -> None:
    """Услуги: та же _val_services, тело как у старой таблицы (врачи списком
    и длительность числом приводятся на сервере к её виду)."""
    api = "/api/settings/services"
    with Server() as s:
        c = Client(s.url).login()
        res.check("без входа — 401", Client(s.url).get(api).status, 401)
        d = _j(c.get(api))["data"]
        res.check("услуги фикстуры по порядку", [x["id"] for x in d["services"]],
                  ["consult", "pain", "hygiene", "orphan", "long"])
        by = {x["id"]: x for x in d["services"]}
        res.check("двуязычная цена — её RO", by["consult"]["price"], "gratuit")
        res.check("длительность по умолчанию 60", by["consult"]["duration"], 60)
        res.check("своя длительность", by["long"]["duration"], 120)
        res.ok("срочная услуга с врачами списком",
               by["pain"]["urgent"] is True and by["pain"]["docs"] == ["d1", "d2"], f"{by['pain']}")
        res.ok("без врачей — пустой список", by["consult"]["docs"] == [], f"{by['consult']}")
        res.check("палитра — шесть ключей", set(d["palette"]),
                  {"green", "blue", "amber", "violet", "red", "teal"})
        res.check("длительности: быстрые значения и правило «другой»",
                  (d["durations"], d["dur_step"], d["dur_max"]),
                  ([5, 10, 15, 20, 30, 45, 60, 90, 120], 5, 240))
        res.check("врачи для галочек", [x["id"] for x in d["doctors"]], ["d1", "d2", "d3", "d4"])

        rows = d["services"] + [{"id": "", "ro": "Albire", "ru": "Отбеливание",
                                 "price": "1500 MDL", "duration": 90, "color": "violet",
                                 "urgent": False, "docs": ["d2", "d9"]}]
        r = c.post_json(api, {"services": rows})
        res.check("сохранение — 200", r.status, 200)
        j = _j(r)
        res.check("код ok_set", j["code"], "ok_set")
        new = j["data"]["services"][-1]
        res.ok("новая услуга: id по счётчику, поля как прислали, чужой врач отброшен",
               new["id"] == "s1" and new["price"] == "1500 MDL" and new["duration"] == 90
               and new["color"] == "violet" and new["docs"] == ["d2"] and not new["urgent"],
               f"{new}")
        after = _cfg(s)
        res.check("файл: шесть услуг", len(after["services"]), 6)
        res.check("счётчик seq.service", after["seq"]["service"], 1)
        res.ok("файл: цена словаря сплющена в строку (как у старой формы)",
               after["services"][0]["price"] == "gratuit", f"{after['services'][0]}")
        res.ok("врачи и часы целы", len(after["doctors"]) == 4 and after["hours"]["mon"] == [7, 21],
               "затёрты")
        current = _j(c.get(api))["data"]["services"]
        before = s.clinic.read_bytes()
        c.post_json(api, {"services": current})
        res.ok("повторный POST того же тождествен", s.clinic.read_bytes() == before, "изменился")

        dup = current + [{"id": "", "ro": "consultație", "ru": "", "price": "", "duration": 60,
                          "color": "", "urgent": False, "docs": []}]
        r = c.post_json(api, {"services": dup})
        res.ok("дубль подписи RO без учёта регистра — 422 bad_set",
               r.status == 422 and _j(r)["code"] == "bad_set", r.body)
        dup_ru = current + [{"id": "", "ro": "Nou", "ru": "Консультация", "price": "",
                             "duration": 60, "color": "", "urgent": False, "docs": []}]
        res.check("дубль по RU — 422", c.post_json(api, {"services": dup_ru}).status, 422)
        res.check("пустой список — 422", c.post_json(api, {"services": []}).status, 422)
        res.check("не список — 422", c.post_json(api, {"services": "x"}).status, 422)
        res.check("строка не объект — 422", c.post_json(api, {"services": ["x"]}).status, 422)
        res.check("отказы файл не тронули", len(_cfg(s)["services"]), 6)

        # длительность — любая кратная 5 до потолка; не по правилу — отказ с
        # полем, а не молчаливые 60 минут
        def with_dur(minutes) -> list:
            return [{**x, "duration": minutes} if x["id"] == "consult" else x for x in current]

        r = c.post_json(api, {"services": with_dur(25)})
        res.check("длительность 25 сохраняется", (_j(r)["code"], next(
            x.get("duration") for x in _cfg(s)["services"] if x["id"] == "consult")),
            ("ok_set", 25))
        res.check("и возвращается экрану", next(
            x["duration"] for x in _j(r)["data"]["services"] if x["id"] == "consult"), 25)
        for bad in (7, 0, 245, "x"):
            r = c.post_json(api, {"services": with_dur(bad)})
            res.check(f"длительность {bad!r} — 422 bad_dur с полем",
                      (r.status, _j(r)["code"], _j(r).get("field")),
                      (422, "bad_dur", "duration"))
        res.check("отказ длительность в файле не тронул", next(
            x.get("duration") for x in _cfg(s)["services"] if x["id"] == "consult"), 25)
        res.check("вернуть 60 — ключ из файла уходит (умолчание не пишется)",
                  (_j(c.post_json(api, {"services": with_dur(60)}))["code"],
                   "duration" in next(x for x in _cfg(s)["services"] if x["id"] == "consult")),
                  ("ok_set", False))

        r = c.post_json(api, {"services": [x for x in current if x["id"] != "orphan"]})
        res.check("удаление услуги — ok_set", _j(r)["code"], "ok_set")
        res.ok("orphan исчез из файла",
               "orphan" not in [x["id"] for x in _cfg(s)["services"]], "остался")

        # старая форма настроек снята 12.10: сохранять умеет только API
        r = c.post("/admin/settings/save", part="services", payload="{}")
        res.ok("старая форма сохранения снята", r.status in (404, 405), f"{r!r}")


def suite_theme(res: Result) -> None:
    """Вид клиники: палитры считает сервер, сохранение — та же _val_theme,
    логотип — тот же _logo_action, что у формы."""
    api = "/api/settings/theme"
    with Server() as s:
        c = Client(s.url).login()
        anon = Client(s.url)
        res.check("без входа — 401", anon.get(api).status, 401)
        d = _j(c.get(api))["data"]
        res.ok("по умолчанию Clar (08.10) и фирменный зелёный",
               d["style"] == "clar" and d["primary"] == "#0E9F8A" and not d["custom"], f"{d}")
        res.check("шесть стилей", [x["key"] for x in d["styles"]],
                  ["modern", "elegant", "calm", "fluent", "clar", "sticla"])
        res.ok("стиль несёт подпись и переменные",
               d["styles"][0]["label"] == "Modern" and "--bg" in d["styles"][0]["vars"],
               f"{d['styles'][0]}")
        res.check("шесть цветов", len(d["presets"]), 6)
        res.ok("палитры посчитаны сервером для каждого стиля и цвета",
               d["palettes"]["modern"]["#0E9F8A"]["--teal"] == "#0E9F8A"
               and set(d["palettes"]) == {"modern", "elegant", "calm", "fluent", "clar", "sticla"}
               and len(d["palettes"]["calm"]) == 6, f"{list(d['palettes'])}")
        res.ok("логотипа нет", d["logo"] is None and d["logo_topbar"] is False, f"{d['logo']}")
        res.check("потолок логотипа 2 МБ", d["logo_max_mb"], 2)

        # меню и шрифт (B5): умолчания, варианты для предпросмотра, сохранение,
        # «не прислали — не трогали», отказ на незнакомом
        res.ok("меню светлое (soft, 08.10) и шрифт Inter по умолчанию, варианты приехали",
               d["menu"] == "soft" and d["font"] == "inter"
               and [m["key"] for m in d["menus"]] == ["brand", "neutral", "soft"]
               and [x["key"] for x in d["fonts"]] == ["inter", "system"]
               and d["menus"][1]["vars"].get("--side-bg") == "var(--bg)"
               and "Segoe" in d["fonts"][1]["stack"],
               f"{d.get('menu')} {d.get('font')} {[m['key'] for m in d.get('menus', [])]}")
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A", "custom": "",
                              "logo_topbar": False, "menu": "neutral", "font": "system"})
        j = _j(r)
        res.ok("меню и шрифт сохраняются",
               r.status == 200 and j["data"]["menu"] == "neutral" and j["data"]["font"] == "system",
               r.body[:160])
        page = c.get("/admin").body
        res.ok("нейтральное меню и системный шрифт в шапке",
               "--side-bg:var(--bg)" in page and "--font:'Segoe UI Variable Text'" in page,
               "не приехали")
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A", "custom": "",
                              "logo_topbar": False})
        j = _j(r)
        res.ok("без полей меню и шрифта прежний выбор цел",
               j["data"]["menu"] == "neutral" and j["data"]["font"] == "system", r.body[:160])
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A", "menu": "розовое"})
        res.ok("незнакомое меню — 422, поле menu",
               r.status == 422 and _j(r).get("field") == "menu", r.body)
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A", "font": "Comic Sans"})
        res.ok("незнакомый шрифт — 422, поле font",
               r.status == 422 and _j(r).get("field") == "font", r.body)

        # вид карточки визита (03.10): то же правило «не прислали — не трогали»
        res.ok("вид карточки «имя впереди» по умолчанию, оба вида с подписями",
               d["card"] == "name"
               and [(x["key"], bool(x["label"]), bool(x["hint"])) for x in d["cards"]]
               == [("name", True, True), ("time", True, True)],
               f"{d.get('card')} {d.get('cards')}")
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A", "card": "time"})
        res.ok("вид карточки сохраняется",
               r.status == 200 and _j(r)["data"]["card"] == "time", r.body[:160])
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A"})
        res.ok("без поля вида прежний выбор цел",
               r.status == 200 and _j(r)["data"]["card"] == "time", r.body[:160])
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A", "card": "zigzag"})
        res.ok("незнакомый вид карточки — 422, поле card",
               r.status == 422 and _j(r).get("field") == "card", r.body)
        r = c.post_json(api, {"style": "fluent", "primary": "#0E9F8A", "card": "name"})
        res.ok("вид карточки возвращается к умолчанию",
               r.status == 200 and _j(r)["data"]["card"] == "name", r.body[:160])

        r = c.post_json(api, {"style": "calm", "primary": "#7C3AED", "custom": "",
                              "logo_topbar": False})
        res.check("сохранение — 200", r.status, 200)
        j = _j(r)
        res.check("код ok_theme", j["code"], "ok_theme")
        res.ok("ответ несёт свежую тему", j["data"]["style"] == "calm"
               and j["data"]["primary"] == "#7C3AED", f"{j['data']['style']}")
        page = c.get("/admin").body
        res.ok("журнал перекрашен: стиль и цвет",
               'data-style="calm"' in page and "--teal:#7C3AED" in page, "не перекрашен")
        after = _cfg(s)
        res.ok("остальной профиль цел", len(after["doctors"]) == 4
               and len(after["services"]) >= 4 and after["hours"]["mon"] == [7, 21], "затёрт")
        before = s.clinic.read_bytes()
        c.post_json(api, {"style": "calm", "primary": "#7C3AED", "custom": "", "logo_topbar": False})
        res.ok("повторный POST тождествен", s.clinic.read_bytes() == before, "изменился")
        r = c.post_json(api, {"style": "modern", "primary": "custom", "custom": "#123456",
                              "logo_topbar": False})
        res.ok("свой цвет", _j(r)["data"]["primary"] == "#123456" and _j(r)["data"]["custom"] is True,
               r.body[:120])
        r = c.post_json(api, {"style": "modern", "primary": "red"})
        res.ok("мусорный цвет — 422, поле primary",
               r.status == 422 and _j(r).get("field") == "primary", r.body)
        r = c.post_json(api, {"style": "хакер", "primary": "#0E9F8A"})
        res.ok("незнакомый стиль — 422, поле style",
               r.status == 422 and _j(r).get("field") == "style", r.body)
        res.check("после отказов тема прежняя", _j(c.get(api))["data"]["primary"], "#123456")
        r = c.get("/api/settings/theme/palette?c=%23123456&style=modern")
        res.ok("предпросмотр своего цвета считает сервер",
               r.status == 200 and _j(r)["data"]["--teal"] == "#123456", r.body[:120])
        res.check("мусор в предпросмотре — 422", c.get("/api/settings/theme/palette?c=red").status, 422)

        r = c.post_file("/api/settings/theme/logo", "file", "logo.png", PNG)
        res.check("PNG — 200", r.status, 200)
        j = _j(r)
        res.ok("код ok_logo и адрес логотипа",
               j["code"] == "ok_logo" and str(j["data"]["logo"]).startswith("/clinic-logo?v="), r.body[:120])
        res.ok("логотип отдаётся без входа", anon.get("/clinic-logo").raw == PNG, "не тот файл")
        r = c.post_json(api, {"style": "modern", "primary": "#0E9F8A", "custom": "", "logo_topbar": False})
        res.ok("логотип пережил смену цвета", _j(r)["data"]["logo"] is not None, "пропал")
        r = c.post_json(api, {"style": "modern", "primary": "#0E9F8A", "custom": "", "logo_topbar": True})
        res.ok("галочка шапки сохраняется",
               _j(r)["data"]["logo_topbar"] is True and _cfg(s)["theme"]["logo_topbar"] is True, r.body[:120])
        r = c.post_file("/api/settings/theme/logo", "file", "x.png", b"MZ not an image at all")
        res.ok("не картинка — 422 bad_logo", r.status == 422 and _j(r)["code"] == "bad_logo", r.body)
        res.check("после отказа прежний логотип цел", anon.get("/clinic-logo").status, 200)
        r = c.post_json("/api/settings/theme/logo/delete", {})
        res.ok("удаление — no_logo, логотипа нет",
               _j(r)["code"] == "no_logo" and _j(r)["data"]["logo"] is None, r.body[:120])
        res.check("файл логотипа удалён — 404", anon.get("/clinic-logo").status, 404)


def suite_security(res: Result) -> None:
    """Учётки и свой PIN: те же правила, что у форм (_apply_user, _drop_user,
    change_pin), с кодами ответа; смена PIN обновляет куку вошедшего."""
    api = "/api/settings/security"
    users_api = "/api/settings/users"
    pin_api = "/api/settings/pin"
    with Server() as s0:                       # вход по ADMIN_KEY: людей нет
        c0 = Client(s0.url).login()
        res.check("без PIN-файла — 404", c0.get(api).status, 404)

    with Server(env=NO_KEY) as s:
        res.check("без входа — 401", Client(s.url).get(api).status, 401)
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        d = _j(boss.get(api))["data"]
        res.check("один директор", [(u["id"], u["role"]) for u in d["users"]],
                  [("clinic", "director")])
        res.check("подписи ролей — с сервера", d["roles"],
                  {"director": "Director", "receptie": "Recepție", "medic": "Medic"})
        res.check("врачи для привязки", [x["id"] for x in d["doctors"]], ["d1", "d2", "d3", "d4"])
        res.check("это я", d["me"], "clinic")
        res.check("границы PIN из констант", d["pin"], {"min": 4, "max": 8})

        r = boss.post_json(users_api, {"uid": "ana", "name": "Ana R", "role": "receptie",
                                       "doctor_id": "", "pin": "3333"})
        res.ok("новая учётка — 200 ok_user", r.status == 200 and _j(r)["code"] == "ok_user", r.body)
        res.check("ответ несёт список с новой учёткой",
                  [u["id"] for u in _j(r)["data"]["users"]], ["clinic", "ana"])
        r = boss.post_json(users_api, {"uid": "d2", "name": "Dr. Liviu", "role": "medic",
                                       "doctor_id": "d2", "pin": "2222"})
        res.ok("врач с привязкой", _j(r)["code"] == "ok_user"
               and next(u for u in _j(r)["data"]["users"] if u["id"] == "d2")["doctor_id"] == "d2",
               r.body[:160])
        r = boss.post_json(users_api, {"uid": "x1", "name": "X", "role": "medic", "pin": "2222"})
        res.ok("чужой пароль повторить нельзя — 409 dup_user",
               r.status == 409 and _j(r)["code"] == "dup_user", r.body)
        r = boss.post_json(users_api, {"uid": "Ана!", "name": "X", "role": "medic", "pin": "4444"})
        res.ok("id из небезопасных символов — 422 bad_user",
               r.status == 422 and _j(r)["code"] == "bad_user", r.body)
        res.check("новому нужен пароль — 422",
                  boss.post_json(users_api, {"uid": "x2", "name": "X", "role": "medic"}).status, 422)
        res.check("9 цифр — 422",
                  boss.post_json(users_api, {"uid": "n9", "name": "N", "role": "receptie",
                                             "pin": "444455556"}).status, 422)
        res.check("8 цифр — ok_user",
                  _j(boss.post_json(users_api, {"uid": "r8", "name": "R", "role": "receptie",
                                                "pin": "44445555"}))["code"], "ok_user")
        res.check("незнакомая роль — 422",
                  boss.post_json(users_api, {"uid": "z", "name": "Z", "role": "boss", "pin": "9876"}).status, 422)
        r = boss.post_json(users_api, {"uid": "clinic", "name": "D", "role": "medic"})
        res.ok("последний директор не снимает с себя роль — 409 last_dir",
               r.status == 409 and _j(r)["code"] == "last_dir", r.body)
        r = boss.post_json("/api/settings/users/clinic/delete", {})
        res.ok("сам себя не удаляет — 409 self_user",
               r.status == 409 and _j(r)["code"] == "self_user", r.body)
        r = boss.post_json("/api/settings/users/r8/delete", {})
        res.ok("удаление — ok_user, r8 исчез", _j(r)["code"] == "ok_user"
               and "r8" not in [u["id"] for u in _j(r)["data"]["users"]], r.body[:160])

        # 22.10: форма добавления шлёт new без uid — id выбирает сервер по
        # имени (`_new_uid`); занятый присланный id — отказ, а не правка чужой
        def new(**kw):
            return boss.post_json(users_api, {"new": True, "role": "receptie", **kw})

        def ids(r) -> list:
            return [u["id"] for u in _j(r)["data"]["users"]]
        r = new(name="Ștefan Țurcanu", pin="5151")
        res.ok("id из имени: диакритика свёрнута (db.fold)",
               _j(r)["code"] == "ok_user" and "stefan-turcanu" in ids(r), r.body[:200])
        res.ok("тёзка — свободный id с -2", "stefan-turcanu-2" in ids(new(name="Stefan Turcanu",
                                                                          pin="5252")), "")
        res.ok("кириллица — запасной u1", "u1" in ids(new(name="Анна Петрова", pin="5353")), "")
        res.ok("и следующий — u2", "u2" in ids(new(name="Ирина", pin="5454")), "")
        long_ = "Alexandru-Constantin Popescu"
        a, b = ids(new(name=long_, pin="5656"))[-1], ids(new(name=long_, pin="5757"))[-1]
        res.check("длинное имя — 20 знаков, тёзка — тоже с -2",
                  (a, b), ("alexandru-constantin", "alexandru-constant-2"))
        r = new(name="Hack", doctor_id="d1", role="medic", pin="5858")
        doc = next(u for u in _j(r)["data"]["users"] if u["doctor_id"] == "d1")
        res.check("у врача имя из каталога, id — из него, без точки",
                  (doc["id"], doc["name"]),
                  ("dr-arhivat-unu", next(x["name"] for x in d["doctors"] if x["id"] == "d1")))
        res.check("свободный id можно прислать и при заведении",
                  ids(new(uid="mx", name="M X", pin="5959"))[-1], "mx")
        res.ok("все id проходят правило куки",
               all(re.fullmatch(r"[a-z0-9_-]{2,20}", i) for i in ids(boss.get(api))), "")
        before = next(u for u in _j(boss.get(api))["data"]["users"] if u["id"] == "ana")
        r = new(uid="ana", name="Impostor", role="director", pin="6060")
        res.ok("занятый id при заведении — 409 uid_taken со словами",
               r.status == 409 and _j(r)["code"] == "uid_taken" and _j(r)["text"], r.body)
        res.check("и чужая учётка цела",
                  next(u for u in _j(boss.get(api))["data"]["users"] if u["id"] == "ana"), before)
        res.check("без имени заведения нет — 422", new(name=" ", pin="6161").status, 422)
        for uid in ("stefan-turcanu", "stefan-turcanu-2", "u1", "u2", "alexandru-constantin",
                    "alexandru-constant-2", "dr-arhivat-unu", "mx"):
            boss.post_json(f"/api/settings/users/{uid}/delete", {})
        res.check("заведённые для проверки убраны",
                  [u["id"] for u in _j(boss.get(api))["data"]["users"]], ["clinic", "ana", "d2"])

        ana = Client(s.url)
        ana.post("/admin/login", password="3333", next="/admin")
        res.check("регистратуре раздел закрыт — 403", ana.get(api).status, 403)
        res.check("регистратура не заводит учётки — 403",
                  ana.post_json(users_api, {"uid": "q", "name": "Q", "role": "medic", "pin": "1234"}).status,
                  403)
        res.ok("последний вход регистратуры виден директору",
               next(u for u in _j(boss.get(api))["data"]["users"] if u["id"] == "ana")["last_login"] != "",
               "пусто")

        r = ana.post_json(pin_api, {"old_pin": "9999", "new1": "5678", "new2": "5678"})
        res.ok("неверный старый PIN — 422 bad_pin", r.status == 422 and _j(r)["code"] == "bad_pin", r.body)
        res.check("новые не совпали — 422",
                  ana.post_json(pin_api, {"old_pin": "3333", "new1": "5678", "new2": "5679"}).status, 422)
        res.check("короткий — 422",
                  ana.post_json(pin_api, {"old_pin": "3333", "new1": "123", "new2": "123"}).status, 422)
        r = ana.post_json(pin_api, {"old_pin": "3333", "new1": "2222", "new2": "2222"})
        res.ok("чужой PIN — 409 dup_user", r.status == 409 and _j(r)["code"] == "dup_user", r.body)
        key_before = _rec(s)["cookie_key"]
        r = ana.post_json(pin_api, {"old_pin": "3333", "new1": "5678", "new2": "5678"})
        res.ok("смена — 200 ok_pin", r.status == 200 and _j(r)["code"] == "ok_pin", r.body)
        res.ok("ключ подписи повёрнут", _rec(s)["cookie_key"] != key_before, "не повёрнут")
        res.ok("та же вкладка жива: кука обновлена ответом", ana.get("/admin").status == 200,
               "выкинуло на вход")
        old = Client(s.url)
        old.post("/admin/login", password="3333", next="/admin")
        res.ok("старый PIN больше не пускает", old.get("/admin").status == 303, "пустил")
        new = Client(s.url)
        new.post("/admin/login", password="5678", next="/admin")
        res.ok("новый PIN пускает", new.get("/admin").status == 200, "не пустил")


def suite_backup(res: Result) -> None:
    """Копия: порог пароля с сервера, сама выгрузка — старым маршрутом."""
    with Server() as s:
        res.check("без входа — 401", Client(s.url).get("/api/settings/backup").status, 401)
        c = Client(s.url).login()
        d = _j(c.get("/api/settings/backup"))["data"]
        res.check("порог пароля", d["min_pass"], 10)
        res.ok("имя архива", d["filename"].endswith(".zip"), d["filename"])
        # экран регистратуры (17.10 вечером): выключатель и факт — в модели
        res.ok("модель: выключатель включён по умолчанию, факт «last» есть",
               d["auto"]["enabled"] is True and set(d["auto"]["last"]) == {"at", "where"},
               repr(d["auto"]))
        r = c.post_json("/api/settings/backup/auto", {"enabled": False})
        res.check("выключатель — ok_bkp_stop", r.msg, "ok_bkp_stop")
        res.check("выключатель — тон warn (регистратура видит, что это шаг назад)",
                  json.loads(r.body)["tone"], "warn")
        r = c.post_json("/api/settings/backup/auto", {"enabled": True})
        res.check("включатель — ok_bkp_on", r.msg, "ok_bkp_on")
        res.ok("тексты экрана без слов из IT",
               all(w not in msg for w in ("AES", "DPAPI", "zip") for msg in (
                   json.loads(r.body)["text"],)), json.loads(r.body)["text"])
        r = c.post("/admin/backup/export", parola="scurt")
        res.ok("старый маршрут: короткая парола — назад с bad_bkp_pass",
               r.status == 303 and r.msg == "bad_bkp_pass", f"{r!r}")
        r = c.post("/admin/backup/export", parola="parola-lunga-10")
        res.ok("старый маршрут отдаёт архив",
               r.status == 200 and r.raw[:2] == b"PK" and "zip" in r.header("Content-Type"),
               f"код {r.status}, {r.header('Content-Type')!r}")


def suite_switch(res: Result) -> None:
    """Экраны настроек — только React (старые страницы сняты 12.10): узел в
    той же рамке, старые формы сняты, охрана — та же, что была у страниц."""
    s = Server()
    with s:
        c = Client(s.url).login()
        for path, screen, old in (("/admin/settings", "settings_hub", "class='pl-tile'"),
                                  ("/admin/settings/faq", "settings_faq", "<details class='faq'"),
                                  ("/admin/settings/hours", "settings_hours", "id='hc_mon'"),
                                  ("/admin/settings/services", "settings_services", "id='svc_tb'"),
                                  ("/admin/settings/theme", "settings_theme", "class='th-styles'"),
                                  ("/admin/settings/backup", "settings_backup", "name='parola'"),
                                  ("/admin/settings/system", "settings_system", "Stare sistem</h2>"),
                                  ("/admin/settings/clinic", "settings_clinic", "name='payload'"),
                                  ("/admin/settings/crypt", "settings_crypt", "Pregătește criptarea")):
            page = c.get(path).body
            res.ok(f"{path}: узел React", f'data-screen="{screen}"' in page, "узла нет")
            res.ok(f"{path}: старой разметки нет", old not in page, "две разметки")
            res.ok(f"{path}: бандл подключён", "/static/js/bundle.js?v=" in page, "нет бандла")
        res.ok("хаб: рамка и плашка сервера",
               "setările clinicii" in c.get("/admin/settings").body
               and "dp_toast" in c.get("/admin/settings?msg=ok_set").body, "рамка потеряна")
        res.ok("сеть без dental.env — по-прежнему на хаб",
               c.get("/admin/settings/lan").location == "/admin/settings", "иначе")
        # формы старых страниц сняты — сохраняет только API
        for path, kw in (("/admin/settings/save", {"payload": "{}"}),
                         ("/admin/users/save", {"uid": "z", "name": "Z"}),
                         ("/admin/users/delete", {"uid": "z"}),
                         ("/admin/pin/change", {"old_pin": "1", "new1": "2", "new2": "2"}),
                         ("/admin/lan/save", {"mode": "on"}),
                         ("/admin/lan/firewall", {}),
                         ("/admin/update/check", {}),
                         ("/admin/settings/crypt/prepare", {}),
                         ("/admin/settings/crypt/off", {}),
                         ("/admin/settings/theme/logo", {})):
            r = c.post(path, **kw)
            res.ok(f"форма {path} снята", r.status in (404, 405), f"{r!r}")
        res.ok("палитра старой страницы снята",
               c.get("/admin/settings/theme/palette?c=%23123456").status in (404, 405), "жива")

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_lanflag_"))
    env_path = tmp / "dental.env"
    env_path.write_text("TELEGRAM_TOKEN=\n", encoding="utf-8")
    try:
        s = Server(env={"DENTART_ENV_FILE": str(env_path)})
        with s:
            c = Client(s.url).login()
            page = c.get("/admin/settings/lan").body
            res.ok("сеть: узел React", 'data-screen="settings_lan"' in page, "узла нет")
            res.ok("сеть: старой кнопки нет", "Activează accesul" not in page, "две разметки")
            r = c.post_json("/api/settings/lan", {"mode": "on"})
            res.check("сеть переключается API", r.msg, "ok_set")
    finally:
        _rmtree_settled(tmp)

    s = Server(env={"ADMIN_KEY": ""})
    with s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "3333"})
        page = boss.get("/admin/settings/security").body
        res.ok("учётки: узел React", 'data-screen="settings_security"' in page, "узла нет")
        res.ok("учётки: старой формы нет", "name='old_pin'" not in page, "две разметки")
        r = boss.post_json("/api/settings/pin", {"old_pin": "1111", "new1": "1234", "new2": "1234"})
        res.check("смена PIN — API", r.msg, "ok_pin")
        ana = Client(s.url)
        ana.post("/admin/login", password="3333", next="/admin")
        for path in ("/admin/settings/faq", "/admin/settings/hours", "/admin/settings/security"):
            r = ana.get(path)
            res.ok(f"регистратуре React-страница {path} закрыта",
                   r.status == 303 and r.msg == "no_access", f"{r!r}")
        # хаб открыт тому, у кого есть хоть одна плитка: регистратуре — шаблоны и Google Calendar
        res.check("регистратуре хаб открыт своими плитками",
                  (ana.get("/admin/settings").status,
                   sorted(t["href"] for t in _j(ana.get("/api/settings/hub"))["data"]["tiles"])),
                  (200, ["/admin/google", "/admin/settings/templates"]))
