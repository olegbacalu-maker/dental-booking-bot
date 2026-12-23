"""PIN клиники: хранение, переезд старого файла и защита от подбора.

Отдельный файл, потому что все прочие наборы входят по ADMIN_KEY — это ветка
ОБЛАЧНОГО издания, и ветка PIN-файла ими не проверялась вовсе. А именно она
несёт то, что клиника получает на свой компьютер: стойкость хеша и счётчик
попыток. Поэтому сервер здесь поднимается с пустым ADMIN_KEY.
"""
import hashlib
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import time

from harness import PIN as KEY  # ключ облачной ветки (ADMIN_KEY харнесса)
from harness import BOT, Client, Result, Server, _rmtree_settled, day_model, shell_model

NO_KEY = {"ADMIN_KEY": ""}          # без него издание уходит веткой ADMIN_KEY


def _v1_file(server: Server, pin: str) -> None:
    """Положить auth.json СТАРОГО формата — так выглядят установленные клиники."""
    salt = "0123456789abcdef"
    (server.dir / "auth.json").write_text(json.dumps(
        {"salt": salt,
         "hash": hashlib.sha256(f"{salt}:{pin}".encode()).hexdigest()}),
        encoding="utf-8")


def _feed(c: Client) -> str:
    """Лента «Activitate recentă» экрана статистики — тексты из /api/stats."""
    r = c.get("/api/stats")
    if r.status != 200:
        return ""
    return "\n".join(a["text"] for a in json.loads(r.body)["data"]["activity"])


def _rec(server: Server) -> dict:
    return json.loads((server.dir / "auth.json").read_text(encoding="utf-8"))


def suite_store(res: Result) -> None:
    """Что именно ложится на диск при первой установке PIN."""
    with Server(env=NO_KEY) as s:
        c = Client(s.url)
        r = c.get("/admin")
        res.ok("без PIN журнал ведёт на установку",
               r.status == 303 and "/admin/setup" in r.location,
               f"код {r.status}, location {r.location!r}")

        # экраны установки и входа panel.css не подключают: шрифт — заполнитель __FONTS__,
        # забытый ничем себя не выдаёт, страница просто уедет на системный шрифт
        setup_page = c.get("/admin/setup").body
        res.ok("экран установки PIN несёт объявление шрифта",
               "@font-face{" in setup_page and "__FONTS__" not in setup_page,
               "нет @font-face — страница уедет на системный шрифт")

        # вход — ПОСЛЕ установки: без PIN и без ADMIN_KEY /admin/login отвечает редиректом
        c.post("/admin/setup", pin1="4321", pin2="4321")
        login_page = c.get("/admin/login")
        res.ok("экран входа несёт объявление шрифта",
               login_page.status == 200 and "@font-face{" in login_page.body
               and "__FONTS__" not in login_page.body,
               f"код {login_page.status}, @font-face нет — вход уедет на "
               f"системный шрифт")
        # вход ОДНИМ PIN, он уникален на клинику (pin_free); форма `uid` по-прежнему
        # ПРИНИМАЕТ (suite_roles шлёт его): старые вкладки
        res.ok("страница входа без поля id — только PIN",
               "name='uid'" not in login_page.body
               and "name='password'" in login_page.body,
               "на входе снова поле uid — снято 22.10, вход одним PIN")
        rec = _rec(s)
        u = (rec.get("users") or [{}])[0]
        res.check("PIN пишется в формате v2", rec.get("v"), 2)
        res.check("хеш считается pbkdf2", u.get("kdf"), "pbkdf2-sha256")
        res.ok("итераций не меньше 600 000", int(u.get("iter", 0)) >= 600_000,
               f"iter={u.get('iter')!r}")
        # случайные соль и хеш в base64 изредка содержат цифры PIN: блобы вычитаем,
        # любое другое поле с PIN открытым текстом ловится
        blob = json.dumps(rec)
        for rand in [rec.get("cookie_key")] + [
                x for usr in (rec.get("users") or [])
                for x in (usr.get("salt"), usr.get("hash"), usr.get("sid"))]:
            if isinstance(rand, str) and rand:
                blob = blob.replace(rand, "")
        res.ok("сам PIN в файл не попадает", "4321" not in blob,
               "PIN виден в auth.json")
        res.ok("подпись сессии отдельна от хеша PIN",
               bool(rec.get("cookie_key")) and rec["cookie_key"] != u.get("hash"),
               "подпись привязана к хешу — второго пользователя не добавить")
        res.ok("список пользователей, а не один",
               isinstance(rec.get("users"), list), "users не список")
        res.ok("после установки журнал открыт", c.get("/admin").status == 200,
               "не пустил сразу после установки PIN")


def suite_migrate(res: Result) -> None:
    """Клиника, обновившаяся с прошлой версии, входит своим прежним PIN."""
    s = Server(env=NO_KEY)
    _v1_file(s, "4321")
    with s:
        bad = Client(s.url)
        bad.post("/admin/login", password="1111", next="/admin")
        res.ok("неверный PIN не пускает", bad.get("/admin").status == 303,
               "пустил по неверному PIN")
        res.ok("неудачная попытка файл не трогает", "v" not in _rec(s),
               "файл переписан при НЕверном PIN")

        c = Client(s.url)
        c.post("/admin/login", password="4321", next="/admin")
        # главная проверка набора: переезд меняет ключ подписи, и если кука
        # выдана до него — вход «удался» и тут же отваливается на первой странице
        res.ok("прежний PIN пускает, и сессия переживает переезд",
               c.get("/admin").status == 200,
               "клиника с прошлой версии осталась за дверью")
        res.check("файл переехал в v2", _rec(s).get("v"), 2)
        res.check("и на pbkdf2", _rec(s)["users"][0].get("kdf"), "pbkdf2-sha256")
        res.ok("старый одноитерационный хеш с диска убран",
               "0123456789abcdef" not in json.dumps(_rec(s)),
               "прежняя соль осталась в файле")


def suite_throttle(res: Result) -> None:
    """Перебор через форму. Стойкость хеша тут ни при чём — считает счётчик."""
    s = Server(env=NO_KEY)
    _v1_file(s, "4321")
    with s:
        c = Client(s.url)
        t0 = time.time()
        c.post("/admin/login", password="1111", next="/admin")
        spent = time.time() - t0
        res.ok("неудача стоит заметной паузы", spent >= 0.5,
               f"ответ за {spent:.2f} с — скрипт переберёт 10 000 вариантов")

        for _ in range(4):                    # 5 подряд — первая ступень лестницы
            c.post("/admin/login", password="1111", next="/admin")
        r = c.post("/admin/login", password="4321", next="/admin")
        res.ok("после серии неудач не пускает даже ВЕРНЫЙ PIN",
               "err=lock" in r.location, f"location {r.location!r}")
        res.ok("и журнал остаётся закрыт", c.get("/admin").status == 303,
               "пустил в журнал во время блокировки")
        res.ok("счётчик переживает перезагрузку страницы входа",
               "err=lock" in Client(s.url).post(
                   "/admin/login", password="4321", next="/admin").location,
               "новая сессия обходит блокировку")
        lock_page = c.get("/admin/login?err=lock").body
        res.ok("экран объясняет блокировку, а не врёт про неверный PIN",
               "încercări" in lock_page, "нет текста о превышении попыток")
        # вторая фраза — выход: после смены пароля коллегой человек попадает
        # сюда с «верным» по его памяти PIN-ом и не знает, что делать
        res.ok("экран блокировки подсказывает про директора",
               "director" in lock_page,
               "запертый не знает, что PIN может сменить директор")

        # всплеск подбора остаётся в ленте ПОСЛЕ удачного входа, хоть счётчик и обнулён;
        # блокировку снимаем своим файлом состояния — ждать 30 с незачем
        (s.dir / "auth_fail.json").write_text('{"fails": 0, "until": 0}',
                                              encoding="utf-8")
        ok = Client(s.url)
        ok.post("/admin/login", password="4321", next="/admin")
        res.ok("серия неудач записана в ленту клиники",
               "încercări greșite la intrare" in _feed(ok),
               "подбор PIN у стойки не оставил следа")


def suite_roles(res: Result) -> None:
    """Роли: запрет живёт В МАРШРУТЕ, а не в меню — спрятанный пункт не защищает ни адрес, ни POST."""
    with Server(env=NO_KEY) as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        res.check("врач заводится",
                  boss.post_json("/api/settings/users", {"uid": "d2", "name": "Dr. Liviu",
                                                        "role": "medic", "doctor_id": "d2",
                                                        "pin": "2222"}).msg, "ok_user")
        res.check("регистратура заводится",
                  boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R",
                                                        "role": "receptie", "pin": "3333"}).msg, "ok_user")

        # вход возможен по ОДНОМУ паролю, значит одинаковых быть не должно —
        # иначе журнал доступа однажды назовёт не того человека
        res.check("чужой пароль повторить нельзя",
                  boss.post_json("/api/settings/users", {"uid": "x1", "name": "X",
                                                        "role": "medic", "pin": "2222"}).msg, "dup_user")
        res.check("8-значный PIN сотрудника принимается",
                  boss.post_json("/api/settings/users", {"uid": "opt8", "name": "Opt C",
                                                        "role": "receptie",
                                                        "pin": "44445555"}).msg, "ok_user")
        res.check("9 цифр — отбой",
                  boss.post_json("/api/settings/users", {"uid": "n9", "name": "N",
                                                        "role": "receptie",
                                                        "pin": "444455556"}).msg, "bad_user")
        res.check("id только из безопасных символов",
                  boss.post_json("/api/settings/users", {"uid": "Ана!", "name": "X",
                                                        "role": "medic", "pin": "4444"}).msg, "bad_user")
        res.check("новому нужен пароль",
                  boss.post_json("/api/settings/users", {"uid": "x2", "name": "X",
                                                        "role": "medic"}).msg, "bad_user")
        # последний директор запер бы настройки НАВСЕГДА: вернуть право некому
        res.check("последний директор не снимает с себя роль",
                  boss.post_json("/api/settings/users", {"uid": "clinic", "name": "D",
                                                        "role": "medic"}).msg, "last_dir")
        res.check("и не удаляет сам себя",
                  boss.post_json("/api/settings/users/clinic/delete", {}).msg, "self_user")

        # в форме добавления нет id — его выбирает сервер по имени, а
        # вход id не спрашивает: человека находит один PIN (pin_free)
        res.check("новая учётка без id заводится",
                  boss.post_json("/api/settings/users", {"new": True, "name": "Ștefan Țurcanu",
                                                        "role": "receptie", "pin": "6262"}).msg,
                  "ok_user")
        r = Client(s.url).post_json("/api/auth/login", {"pin": "6262"})
        res.ok("новичок входит одним PIN, без id; id — из имени",
               r.status == 200 and json.loads(r.body)["data"]
               == {"uid": "stefan-turcanu", "name": "Ștefan Țurcanu"}, f"{r!r} {r.body[:160]}")
        res.check("и с этим id в необязательном поле входа",
                  Client(s.url).post_json("/api/auth/login",
                                          {"pin": "6262", "uid": "stefan-turcanu"}).status, 200)
        # занятый id в форме добавления молча переписал бы чужую учётку:
        # имя, роль, врача и PIN — здесь директором с новым паролем
        before = next(u for u in _rec(s)["users"] if u["id"] == "ana")
        res.check("занятый id при заведении — uid_taken",
                  boss.post_json("/api/settings/users", {"new": True, "uid": "ana",
                                                        "name": "Impostor", "role": "director",
                                                        "pin": "6363"}).msg, "uid_taken")
        res.ok("и чужая учётка цела до байта",
               next(u for u in _rec(s)["users"] if u["id"] == "ana") == before,
               "заведение под занятым id переписало чужую учётку")
        boss.post_json("/api/settings/users/stefan-turcanu/delete", {})

        med = Client(s.url)
        med.post("/admin/login", password="2222", next="/admin")
        res.ok("врач входит своим паролем", med.get("/admin").status == 200,
               "не пустило по личному паролю")
        for path in ("/admin/all", "/admin/search", "/admin/doctor/d2"):
            res.ok(f"врачу открыто {path}", med.get(path).status == 200,
                   "закрыли лишнее")
        # права врача: вошедший по PIN врач видит в журнале только свой
        # столбец — полный разбор в test_doctor_rights, здесь якорь на ветке PIN
        res.check("врачу в журнале — только его колонка",
                  [x["id"] for x in day_model(med)["doctors"]], ["d2"])
        r = med.get("/admin/doctor/d3")
        res.ok("день чужого врача врачу не открывается",
               r.status in (303, 307) and r.location == "/admin/all", f"{r!r}")
        # каталог врачей врачу закрыт с 1.15.1 (канарейка 1.15.0: врач с
        # телефона открывал ЧУЖИЕ карточки и мог менять фото) — журнал и
        # пациенты открыты, карточки врачей нет
        # /admin/casa — печатный отчёт кассы: это ВЫРУЧКА клиники, дверь та же,
        # что у статистики. Долг отдельного пациента врач по-прежнему видит —
        # он в фише и в списке, и это операционка, а не деньги клиники
        for path in ("/admin/stats", "/admin/casa", "/admin/settings",
                     "/admin/settings/security", "/admin/settings/system",
                     "/admin/settings/faq", "/admin/medici",
                     "/admin/doctor-card/d2"):
            r = med.get(path)
            res.ok(f"врачу закрыто {path}",
                   r.status == 303 and "no_access" in r.location,
                   f"код {r.status}, location {r.location!r}")
        # POST закрыт отдельно: форму отправляют не только из меню
        for path, kw in (("/admin/backup/export", {"parola": "x"}),):
            r = med.post(path, **kw)
            res.ok(f"врачу закрыт POST {path}",
                   r.status == 303 and "no_access" in r.location,
                   f"код {r.status}, location {r.location!r}")
        # настройки, учётки и врачей сохраняет только API
        for path, body in (("/api/doctors/d2/photo/delete", {}),
                           ("/api/doctors/d2", {"name": "Dr. Hack"}),
                           ("/api/settings/clinic", {"name": "Hack"}),
                           ("/api/settings/users", {"uid": "z1", "name": "Z",
                                                    "role": "director", "pin": "9999"})):
            r = med.post_json(path, body)
            res.ok(f"врачу закрыт POST {path}",
                   r.status == 403 and r.msg == "no_access", f"{r!r}")
        res.ok("врач не смог завести себе директора",
               all(u.get("id") != "z1" for u in _rec(s)["users"]),
               "чужой POST создал учётку")

        page = med.get("/admin").body
        res.ok("в меню врача нет денег и настроек",
               "/admin/stats" not in page and "/admin/settings" not in page,
               "закрытый раздел остался в меню")
        res.ok("в меню врача нет раздела Medici",
               "/admin/medici" not in page, "закрытый каталог остался в меню")
        # день врача — React: ссылки на фишу врача он не рисует вовсе,
        # и в его данных её тоже нет — сторож на будущее поле со ссылкой
        res.ok("день врача не зовёт в закрытую фишу",
               "doctor-card" not in med.get("/api/schedule/day?doctor=d2").body,
               "ссылка на фишу врача видна врачу — поведёт в отказ")

        # регистратуре каталог врачей ОСТАВЛЕН: отпуск/часы/услуги — операционка
        rec_c = Client(s.url)
        rec_c.post("/admin/login", password="3333", next="/admin")
        res.ok("регистратуре каталог врачей открыт",
               rec_c.get("/admin/medici").status == 200,
               "у стойки отняли врачей — отпуск теперь только через директора")
        res.ok("регистратуре открыта и карточка врача",
               rec_c.get("/admin/doctor-card/d2").status == 200,
               "карточка врача закрылась и для стойки")
        res.ok("врач подписан в углу", "Dr. Liviu" in page and "Medic" in page,
               "нет имени вошедшего")
        boss_page = boss.get("/admin").body
        res.ok("у директора разделы на месте",
               "/admin/stats" in boss_page and "/admin/settings" in boss_page,
               "директор потерял свои разделы")

        # смена пароля закрывает вкладки ИМЕННО этого человека
        key_before = _rec(s)["cookie_key"]
        boss.post_json("/api/settings/users", {"uid": "d2", "name": "Dr. Liviu",
                                              "role": "medic", "doctor_id": "d2",
                                              "pin": "5555"})
        # замок на политику из карты: правка ЧУЖОЙ учётки не вращает ключ
        # подписи — иначе смена пароля врачу разлогинила бы всю клинику
        res.ok("правка чужой учётки не вращает ключ подписи",
               _rec(s)["cookie_key"] == key_before,
               "cookie_key сменился — правка одной учётки закрыла сессии всех")
        res.ok("после смены пароля старая сессия врача закрыта",
               med.get("/admin").status == 303, "старая кука ещё пускает")
        res.ok("а директора — нет", boss.get("/admin").status == 200,
               "правка чужой учётки выкинула директора")
        med2 = Client(s.url)
        med2.post("/admin/login", password="5555", next="/admin")
        res.ok("новый пароль пускает", med2.get("/admin").status == 200, "не пустило")
        boss.post_json("/api/settings/users/d2/delete", {})
        res.ok("удалённая учётка перестаёт пускать НЕМЕДЛЕННО",
               med2.get("/admin").status == 303, "уволенный остался внутри")

        # uid формой: поля на странице входа нет, но сервер его
        # ПРИНИМАЕТ — старая вкладка, открытая до обновления, шлёт его
        a = Client(s.url)
        a.post("/admin/login", password="3333", uid="ana", next="/admin")
        res.ok("вход с указанием своего id", a.get("/admin").status == 200,
               "не пустило по id+паролю")
        b = Client(s.url)
        b.post("/admin/login", password="3333", uid="clinic", next="/admin")
        res.ok("свой пароль под чужим id не пускает",
               b.get("/admin").status == 303, "пустило под чужим именем")

        # закон 195 спрашивает «кто именно», а не «канал»
        r = a.post_json("/api/patients", {"name": "Pacient Jurnal", "phone": "069000111"})
        pid = json.loads(r.body)["data"]["id"]
        card = json.loads(a.get(f"/api/patients/{pid}").body)["data"]
        res.ok("в летописи стоит имя вошедшего",
               "Ana R" in [x["who"] for x in card["activity"]["items"]],
               "событие подписано каналом, а не человеком")

        # деньги: рецепция ПРИНИМАЕТ платёж (она их физически берёт), но не
        # удаляет и не видит сводных сумм — это директорское
        res.check("рецепция записывает платёж",
                  a.post_json(f"/api/patients/{pid}/payments", {"amount": "200",
                                                               "method": "numerar"}).msg, "ok_pay")
        fin = json.loads(a.get(f"/api/patients/{pid}").body)["data"]["finance"]
        res.check("рецепция видит платёж и аванс на фише",
                  ([p_["amount"] for p_ in fin["payments"]], fin["sold"]),
                  ([200], {"kind": "plus", "amount": 200}))
        res.check("удалять платёж рецепции не предлагается (право — директорское)",
                  fin["can_delete"], False)
        r = a.post_json(f"/api/patients/{pid}/payments/1/delete", {})
        res.ok("удаление платежа рецепции запрещено",
               r.status == 403 and r.msg == "no_access", f"{r!r}")


def suite_tamper(res: Result) -> None:
    """Сигнализация auth.json: подмена или удаление файла вне программы видны.

    Это след, а не замок — у кого файл, у того рядом и база. Стережётся два
    свойства: чужое вмешательство оставляет баннер и строку в ленте, а СВОИ
    записи (setup, смена PIN, учётки) при следующем старте тревогу НЕ дают —
    ложный «взлом» напугал бы клинику сильнее настоящего.
    """
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_tamper_"))
    try:
        marker = "în afara programului"
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url)
            c.post("/admin/setup", pin1="1111", pin2="1111")
            c.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R",
                                               "role": "receptie", "pin": "3333"})
            res.ok("после своих правок баннера нет",
                   marker not in c.get("/admin").body, "тревога на свою запись")
        # рестарт без изменений — тихо (свои записи запомнены отпечатком)
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url).login("1111")
            res.ok("рестарт после своих правок тих",
                   marker not in c.get("/admin").body,
                   "ложная тревога после рестарта")
        # подмена файла руками между запусками
        p = base / "auth.json"
        p.write_text(p.read_text(encoding="utf-8") + " ", encoding="utf-8")
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url).login("1111")
            body = c.get("/admin").body
            res.ok("директор видит предупреждение о подмене",
                   marker in body and "modificat" in body, "баннера нет")
            res.ok("событие попало в ленту аналитики",
                   "auth.json" in _feed(c),
                   "в ленте нет следа")
            a = Client(s.url)
            a.post("/admin/login", password="3333", next="/admin")
            res.ok("регистратуре баннер не показывается",
                   marker not in a.get("/admin").body,
                   "страшилка без кнопки действия")
            r = a.post("/admin/security/ack")
            res.ok("погасить может только директор",
                   r.status == 303 and "no_access" in r.location,
                   f"location {r.location!r}")
            c.post("/admin/security/ack")
            res.ok("после подтверждения баннер снят",
                   marker not in c.get("/admin").body, "баннер остался")
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url).login("1111")
            res.ok("подтверждение переживает рестарт",
                   marker not in c.get("/admin").body,
                   "погашенная тревога вернулась")
        # удаление файла оставляет след, а новый PIN ставится с разрешением администратора
        p.unlink()
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url)
            res.ok("без файла — снова экран установки",
                   "/admin/setup" in c.get("/admin").location, "не увёл на setup")
            if sys.platform == "win32":
                _reset_stamp(str(int(time.time())))
            c.post("/admin/setup", pin1="2222", pin2="2222")
            body = c.get("/admin").body
            res.ok("сброс через удаление файла виден",
                   marker in body and "șters" in body, "тихий сброс остался тихим")
    finally:
        if sys.platform == "win32":
            _reset_stamp(None)
        _rmtree_settled(base)


def suite_broken(res: Result) -> None:
    """Битый auth.json ≠ «PIN не установлен».

    Усечённый обрывом записи файл раньше был неотличим от отсутствующего:
    _pin_rec() давал None, и программа предлагала ПЕРВИЧНУЮ установку PIN
    поверх живых учёток — любой за компьютером становился единственным
    директором. Стережётся: setup закрыт, вход объясняет беду по-румынски,
    и сам файл ни разу не переписан (учётки восстановимы только из копии).
    """
    s = Server(env=NO_KEY)
    # так выглядит auth.json после обрыва питания посреди записи
    broken = '{"v": 2, "cookie_key": "abc", "users": [{"id": "cl'
    (s.dir / "auth.json").write_text(broken, encoding="utf-8")
    with s:
        c = Client(s.url)
        r = c.get("/admin")
        res.ok("битый файл не ведёт на первичную установку",
               r.status == 303 and "/admin/setup" not in r.location,
               f"код {r.status}, location {r.location!r} — установка поверх "
               f"живых учёток")
        res.ok("экран установки PIN закрыт",
               c.get("/admin/setup").status == 303,
               "setup отдал страницу — новый PIN сотрёт все учётки")
        c.post("/admin/setup", pin1="9999", pin2="9999")
        res.check("POST мимо экрана файл не переписывает",
                  (s.dir / "auth.json").read_text(encoding="utf-8"), broken)
        page = c.get("/admin/login")
        res.ok("вход объясняет, что файл повреждён",
               page.status == 200 and "deteriorat" in page.body,
               f"код {page.status}, на входе нет слова о битом файле")
        res.ok("и говорит, откуда восстановить",
               "auth.json" in page.body and "rezerv" in page.body,
               "нет подсказки про копию — клиника не знает, что делать")
        r = c.post("/admin/login", password="9999", next="/admin")
        res.ok("форма входа не врёт про неверный PIN",
               "err=broken" in r.location, f"location {r.location!r}")
        res.check("и после попытки входа файл цел",
                  (s.dir / "auth.json").read_text(encoding="utf-8"), broken)


def suite_atomic(res: Result) -> None:
    """auth.json пишется атомарно: обрыв посреди записи (питание, убитый
    процесс) не должен оставлять усечённый файл. Сервер не нужен — проверяется
    сам модуль: «обрыв» имитируется прямой записью, оборванной на середине."""
    sys.path.insert(0, str(BOT))
    from app.core import auth

    tmp_dir = pathlib.Path(tempfile.mkdtemp(prefix="dp_auth_"))
    p = tmp_dir / "auth.json"
    orig_path, orig_write = auth._auth_path, pathlib.Path.write_text
    try:
        auth._auth_path = lambda: p
        auth._save_users([{"id": "clinic", "role": "director", "kdf": auth.KDF,
                           "iter": 1, "salt": "s", "hash": "h", "sid": "x"}],
                         rotate=True)
        before = json.loads(p.read_text(encoding="utf-8"))
        res.check("файл записан и читается", before.get("v"), 2)

        def cut(self, data, *a, **kw):
            """Обрыв питания: на диск доезжает половина, дальше — тьма."""
            with open(self, "w", encoding="utf-8") as f:
                f.write(data[: len(data) // 2])
            raise OSError("simulated power loss")

        pathlib.Path.write_text = cut
        try:
            auth._save_users(before["users"] + [{"id": "ana"}], rotate=False)
        except OSError:
            pass
        finally:
            pathlib.Path.write_text = orig_write
        try:
            after = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            after = None
        res.ok("обрыв записи не оставляет битый файл", after is not None,
               "auth.json усечён — при следующем старте все учётки пропадут")
        res.ok("в файле либо старое, либо новое содержимое целиком",
               after is not None and len(after.get("users") or []) in (1, 2),
               f"получено {after!r}")
    finally:
        auth._auth_path = orig_path
        pathlib.Path.write_text = orig_write
        _rmtree_settled(tmp_dir)


def suite_change(res: Result) -> None:
    with Server(env=NO_KEY) as s:
        c = Client(s.url)
        c.post("/admin/setup", pin1="4321", pin2="4321")
        key_before = _rec(s)["cookie_key"]

        r = c.post_json("/api/settings/pin", {"old_pin": "9999", "new1": "5678", "new2": "5678"})
        res.check("смена по неверному старому PIN отбита", r.msg, "bad_pin")
        r = c.post_json("/api/settings/pin", {"old_pin": "4321", "new1": "5678", "new2": "5678"})
        res.check("смена по верному PIN принята", r.msg, "ok_pin")
        res.ok("подпись сессии обновлена",
               _rec(s)["cookie_key"] != key_before,
               "чужие открытые вкладки пережили смену PIN")

        old = Client(s.url)
        old.post("/admin/login", password="4321", next="/admin")
        res.ok("старый PIN больше не пускает", old.get("/admin").status == 303,
               "старый PIN всё ещё работает")
        new = Client(s.url)
        new.post("/admin/login", password="5678", next="/admin")
        res.ok("новый PIN пускает", new.get("/admin").status == 200,
               "не пустил по новому PIN")

        # --- журнал входов: вход не бесследен ---
        res.ok("вход записан в ленту клиники",
               "A intrat în registru" in _feed(new),
               "входа нет в «Activitate recentă» — «кто входил вчера вечером» "
               "снова без ответа")
        sec = json.loads(new.get("/api/settings/security").body)["data"]["users"]
        res.ok("у сотрудника виден последний вход",
               any(u.get("last_login") for u in sec),
               "последнего входа нет в данных «Securitate»")

        # --- потолок длины — 8 цифр ---
        r = new.post_json("/api/settings/pin", {"old_pin": "5678", "new1": "123456789",
                                               "new2": "123456789"})
        res.check("9 цифр не принимаются", r.msg, "pin_len")
        r = new.post_json("/api/settings/pin", {"old_pin": "5678", "new1": "87654321",
                                               "new2": "87654321"})
        res.check("8 цифр принимаются", r.msg, "ok_pin")
        eight = Client(s.url)
        eight.post("/admin/login", password="87654321", next="/admin")
        res.ok("вход по 8-значному PIN работает",
               eight.get("/admin").status == 200, "8 цифр не пускают")
        res.ok("форма входа не режет восьмую цифру на вводе",
               "maxlength='8'" in eight.get("/admin/login").body,
               "maxlength остался 6 — восьмая цифра молча не наберётся")
        # дальше суита живёт с PIN 87654321 — вернуть 5678 для читаемости низа
        new = eight
        new.post_json("/api/settings/pin", {"old_pin": "87654321", "new1": "5678",
                                           "new2": "5678"})
        new = Client(s.url)
        new.post("/admin/login", password="5678", next="/admin")

        # Блокировка на форме смены обязана говорить о блокировке. «PIN-ul vechi
        # e greșit» здесь — вранья того же рода, что и погашенный бот: человек
        # начинает перебирать заведомо ВЕРНЫЙ PIN и множит неудачи.
        burn = Client(s.url)
        for _ in range(5):
            burn.post("/admin/login", password="1111", next="/admin")
        r = new.post_json("/api/settings/pin", {"old_pin": "5678", "new1": "4321", "new2": "4321"})
        res.check("во время блокировки форма смены не врёт про старый PIN",
                  r.msg, "lock_pin")


def suite_api_login(res: Result) -> None:
    """JSON-дверь смены человека — ОДНА с формой: отказы, счётчик, след, переезд, Origin; 401 здесь не бывает."""
    login, logout = "/api/auth/login", "/api/auth/logout"
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_apilogin_"))
    try:
        s = Server(env=NO_KEY, dir_=base)
        _v1_file(s, "4321")
        with s:
            c = Client(s.url)
            r = c.post_json(login, {"pin": "1111"})
            res.ok("неверный PIN — 422 login_bad, а не 401",
                   r.status == 422 and r.msg == "login_bad", f"{r!r} {r.body[:120]}")
            res.check("отказ называет поле", json.loads(r.body).get("field"), "pin")
            res.ok("текст отказа — слово формы входа",
                   json.loads(r.body).get("text") == "PIN greșit", r.body[:120])
            res.ok("и журнал закрыт", c.get("/admin").status == 303,
                   "пустил по неверному PIN")
            res.ok("неудача файл v1 не трогает", "v" not in _rec(s),
                   "файл переписан при НЕверном PIN")

            r = c.post_json(login, {"pin": "4321"})
            sc = r.header("Set-Cookie")
            res.ok("верный PIN — 200 с кукой вошедшего",
                   r.status == 200 and "admin_auth=" in sc, f"{r!r} cookie {sc[:60]!r}")
            res.check("ответ называет вошедшего", json.loads(r.body)["data"]["uid"], "clinic")
            res.ok("журнал открыт по куке JSON-входа", c.get("/admin").status == 200,
                   "кука JSON-входа не пускает")
            # как у формы: переезд v1→v2 меняет ключ подписи, и кука,
            # выданная ДО него, отвалилась бы на первой же странице
            res.check("файл переехал в v2 тем же оракулом", _rec(s).get("v"), 2)
            model = shell_model(c.get("/admin").body)
            res.ok("оболочка называет дверь: вход по PIN, потолок из констант",
                   model.get("entry", {}).get("pin") is True
                   and model["entry"].get("pin_max") == 8, f"{model.get('entry')!r}")
            res.ok("фон экрана PIN едет строкой сервера",
                   "dp-bg" in model["entry"].get("backdrop", ""), "нет фона в модели")
            res.ok("логотип карточки входа — в модели", "logo" in model.get("clinic", {}),
                   f"{model.get('clinic')!r}")

            r = c.post_json(logout, {})
            sc = r.header("Set-Cookie")
            res.ok("выход — 200, кука снята",
                   r.status == 200 and "admin_auth=" in sc
                   and ("Max-Age=0" in sc or 'admin_auth=""' in sc), f"{r!r} {sc[:80]!r}")
            res.ok("после выхода журнал закрыт", c.get("/admin").status == 303,
                   "кука пережила выход")
            res.check("выход без куки — 401 (api_guard)", c.post_json(logout, {}).status, 401)

            # явный id: сверка только с ним, без учёта регистра (телефон ставит
            # заглавную) — как у формы
            c.post_json(login, {"pin": "4321"})
            res.check("регистратура заводится",
                      c.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R",
                                                         "role": "receptie", "pin": "3333"}).msg,
                      "ok_user")
            a = Client(s.url)
            r = a.post_json(login, {"pin": "3333", "uid": "clinic"})
            res.ok("свой PIN с чужим id — отказ", r.status == 422 and r.msg == "login_bad", f"{r!r}")
            r = a.post_json(login, {"pin": "3333", "uid": "ANA"})
            res.ok("id — без учёта регистра",
                   r.status == 200 and json.loads(r.body)["data"]["name"] == "Ana R",
                   f"{r!r} {r.body[:120]}")
            res.ok("регистратура вошла в журнал", a.get("/admin").status == 200,
                   "кука регистратуры не пускает")

            # CSRF: чужой сайт в браузере клиники — ни проверки PIN, ни счётчика
            # счётчик устройства «local»: стойка считается отдельно
            fails = lambda: json.loads((s.dir / "auth_fail.json").read_text(encoding="utf-8")).get("peers", {}).get("local", {}).get("fails", 0)  # noqa: E731
            r = Client(s.url).post_json(login, {"pin": "4321"},
                                        headers={"Origin": "http://atacator.example"})
            res.check("чужой Origin — 403", r.status, 403)
            res.check("и счётчик неудач не тронут", fails(), 0)
            r = Client(s.url).post_json(login, {"pin": "1111"},
                                        headers={"Origin": f"http://127.0.0.1:{s.port}"})
            res.ok("свой Origin (окно программы) проходит до оракула",
                   r.status == 422 and fails() == 1, f"{r!r} fails={fails()}")

            # один счётчик на обе двери: неудачи формы и JSON складываются
            bad = Client(s.url)
            for _ in range(3):
                bad.post("/admin/login", password="1111", next="/admin")
            r = bad.post_json(login, {"pin": "1111"})
            res.ok("пятая неудача (через JSON) запирает: 423 lock_pin с секундами",
                   r.status == 423 and r.msg == "lock_pin"
                   and json.loads(r.body).get("data", {}).get("left", 0) > 0,
                   f"{r!r} {r.body[:120]}")
            r = bad.post_json(login, {"pin": "4321"})
            res.ok("верный PIN при блокировке — 423, а не 200",
                   r.status == 423 and r.msg == "lock_pin", f"{r!r}")
            res.ok("форма заперта той же лестницей",
                   "err=lock" in bad.post("/admin/login", password="4321", next="/admin").location,
                   "у формы свой счётчик — лестница разошлась")
            (s.dir / "auth_fail.json").write_text('{"fails": 0, "until": 0}', encoding="utf-8")
            ok = Client(s.url)
            ok.post_json(login, {"pin": "4321"})
            feed = _feed(ok)
            res.ok("вход JSON-ом и всплеск подбора — в ленте клиники",
                   "A intrat în registru" in feed and "încercări greșite la intrare" in feed,
                   "JSON-дверь не оставляет следа")
        # рестарт: свой переезд v1→v2 через JSON-вход запомнен отпечатком
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url)
            c.post_json(login, {"pin": "4321"})
            res.ok("переезд файла через JSON-вход — без ложной тревоги при рестарте",
                   "în afara programului" not in c.get("/admin").body,
                   "ложный «взлом» после JSON-входа")
    finally:
        _rmtree_settled(base)

    # битый auth.json: отказ объясняет беду теми же словами, что и форма,
    # файл не тронут
    s = Server(env=NO_KEY)
    broken = '{"v": 2, "cookie_key": "abc", "users": [{"id": "cl'
    (s.dir / "auth.json").write_text(broken, encoding="utf-8")
    with s:
        r = Client(s.url).post_json(login, {"pin": "9999"})
        res.ok("битый файл — 409 auth_broken",
               r.status == 409 and r.msg == "auth_broken"
               and "deteriorat" in json.loads(r.body).get("text", ""), f"{r!r} {r.body[:120]}")
        res.check("файл цел", (s.dir / "auth.json").read_text(encoding="utf-8"), broken)
        res.ok("форма входа — теми же словами",
               "deteriorat" in Client(s.url).get("/admin/login").body,
               "страница входа разошлась со словарём")

    # облачная ветка (ADMIN_KEY): дверь работает ключом, а в оболочке сказано,
    # что смены человека без перезагрузки здесь нет (демо отдаёт слот на
    # /admin/logout)
    with Server() as s:
        c = Client(s.url)
        res.check("чужой ключ — 422", c.post_json(login, {"pin": "nu"}).status, 422)
        r = c.post_json(login, {"pin": KEY})
        res.ok("ключ облака пускает", r.status == 200 and c.get("/admin").status == 200, f"{r!r}")
        res.ok("оболочка: вход не по PIN-файлу",
               shell_model(c.get("/admin").body).get("entry", {}).get("pin") is False,
               "облако объявило вход по PIN")


def suite_secret(res: Result) -> None:
    """Секреты под DPAPI: модуль отличает «не расшифровалось» (None) от «пусто»; сервер не нужен."""
    sys.path.insert(0, str(BOT))
    from app import dpapi

    if not dpapi.available():
        res.ok("DPAPI доступен", False, "не Windows — проверки неприменимы")
        return
    tok = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw"
    enc = dpapi.protect(tok)
    res.ok("шифротекст помечен префиксом", (enc or "").startswith(dpapi.PREFIX),
           f"получено {enc!r}")
    res.ok("токен в шифротексте не читается", tok not in (enc or ""),
           "токен виден как есть")
    res.check("расшифровка возвращает исходный токен", dpapi.unprotect(enc), tok)
    res.check("открытый токен прежней установки читается как есть",
              dpapi.unprotect(tok), tok)
    res.check("пусто остаётся пустым", dpapi.unprotect(""), "")
    res.ok("шифротекст с чужой машины даёт None, а не пустую строку",
           dpapi.unprotect(dpapi.PREFIX + "bm90LW1pbmU=") is None,
           "«чужая машина» неотличима от «секрета нет» — клиника пойдёт "
           "чинить настройки, которые в порядке")


# ---------- сетевой режим — длина PIN, срок и отзыв сессии ----------

def _hash_user(uid: str, name: str, role: str, pin: str) -> dict:
    """Запись учётки в прежнем формате файла (без `plen`); pbkdf2 — так же, как в `auth._derive`."""
    salt = "a" * 32
    return {"id": uid, "name": name, "role": role, "kdf": "pbkdf2-sha256",
            "iter": 600_000, "salt": salt, "sid": "0" * 16,
            "hash": hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(),
                                        600_000).hex()}


def suite_lan_pin(res: Result) -> None:
    """PIN не короче 6 цифр при «Acces din rețea»: одно правило на все формы; короткие держат включение сети."""
    LAN = {**NO_KEY, "DENTART_LAN": "1"}
    sec = "/api/settings/security"
    with Server(env=LAN) as s:
        c = Client(s.url)
        page = c.get("/admin/setup").body
        res.ok("экран установки при включённой сети просит 6–8 цифр",
               "6–8 cifre" in page and "4–8" not in page,
               "текст экрана не следует за состоянием сети")
        r = c.post("/admin/setup", pin1="4321", pin2="4321")
        res.ok("4 цифры при сети — отказ, файла нет",
               "err=1" in r.location and not (s.dir / "auth.json").exists(),
               f"location {r.location!r}")
        res.ok("отказ называет 6–8", "6–8 cifre" in c.get("/admin/setup?err=1").body,
               "в тексте отказа старый диапазон")
        r = c.post("/admin/setup", pin1="654321", pin2="654321")
        res.ok("6 цифр — принято", r.status == 303 and r.location.endswith("/admin"),
               f"{r!r}")
        res.check("длина PIN записана в учётку", _rec(s)["users"][0].get("plen"), 6)
        d = json.loads(c.get(sec).body)["data"]
        res.check("API учёток называет минимум 6", d["pin"]["min"], 6)
        r = c.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R",
                                                "role": "receptie", "pin": "3333"})
        res.check("учётка с 4 цифрами при сети — bad_user", r.msg, "bad_user")
        r = c.post_json("/api/settings/pin", {"old_pin": "654321", "new1": "4321",
                                              "new2": "4321"})
        res.check("свой PIN на 4 цифры при сети — pin_len", r.msg, "pin_len")
        r = c.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R",
                                                "role": "receptie", "pin": "333333"})
        res.check("6 цифр у учётки проходят", r.msg, "ok_user")
        bad = c.post_json("/api/settings/users", {"uid": "x", "name": "X",
                                                  "role": "medic", "pin": "1"})
        res.ok("отказы не называют диапазон числами (минимум зависит от сети)",
               "4–8" not in json.loads(bad.body).get("text", ""), bad.body[:160])

    with Server(env=NO_KEY) as s:
        c = Client(s.url)
        res.ok("без сети экран установки просит 4–8, как раньше",
               "4–8 cifre" in c.get("/admin/setup").body, "диапазон изменился без сети")
        c.post("/admin/setup", pin1="4321", pin2="4321")
        res.check("без сети 4 цифры принимаются", c.get("/admin").status, 200)
        res.check("и API учёток называет минимум 4",
                  json.loads(c.get(sec).body)["data"]["pin"]["min"], 4)

    # включение сети держат ТОЛЬКО короткие PIN; неизвестная длина — подсказка: коллега,
    # не входившая после обновления, иначе заперла бы «Activează» без слов
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_lanpin_"))
    env_path = tmp / "dental.env"
    env_path.write_text("TELEGRAM_TOKEN=\n", encoding="utf-8")
    try:
        s = Server(env={**NO_KEY, "DENTART_ENV_FILE": str(env_path)})
        _v1_file(s, "4321")
        with s:
            c = Client(s.url)
            c.post("/admin/login", password="4321", next="/admin")
            rec = _rec(s)
            res.check("вход доливает длину PIN в запись прошлой версии",
                      rec["users"][0].get("plen"), 4)
            # коллега, не входившая после обновления: длина неизвестна
            rec["users"].append(_hash_user("ana", "Ana R", "receptie", "777777"))
            (s.dir / "auth.json").write_text(json.dumps(rec), encoding="utf-8")
            d = json.loads(c.get("/api/settings/lan").body)["data"]
            res.check("короткий PIN назван", d["pins"]["short"], ["Director"])
            res.check("неизвестная длина названа отдельно", d["pins"]["unknown"], ["Ana R"])
            res.ok("кнопка включения закрыта коротким PIN, причина — прозой с именами",
                   d["pins"]["blocked"] is True and "Director" in d["blocks"]["pins"]
                   and "Ana R" in d["blocks"]["pins"] and "6 cifre" in d["blocks"]["pins"]
                   and "Activează accesul" in d["blocks"]["pins"],
                   f"{d['pins']!r} {d['blocks']['pins'][:200]}")
            r = c.post_json("/api/settings/lan", {"mode": "on"})
            res.ok("включение — 409 lan_pins", r.status == 409 and r.msg == "lan_pins",
                   f"{r!r}")
            res.ok("отказ называет короткий PIN, а не «неизвестную длину»",
                   "sub 6 cifre" in json.loads(r.body).get("text", "")
                   and "cunoscut" not in json.loads(r.body).get("text", ""), r.body[:200])
            res.ok("dental.env не тронут",
                   "DENTART_LAN=1" not in env_path.read_text(encoding="utf-8"),
                   "сеть включилась вопреки отказу")
            res.ok("выключение не держится учётками",
                   c.post_json("/api/settings/lan", {"mode": "off"}).msg == "ok_set",
                   "mode=off отказан")

            # директор чинит себе за минуту: смена на 6 цифр
            r = c.post_json("/api/settings/pin", {"old_pin": "4321", "new1": "654321",
                                                  "new2": "654321"})
            res.check("свой PIN сменён на 6", r.msg, "ok_pin")
            res.check("длина нового PIN записана",
                      next(u for u in _rec(s)["users"] if u["id"] == "clinic").get("plen"), 6)
            d = json.loads(c.get("/api/settings/lan").body)["data"]
            res.ok("коллега неизвестной длины НЕ держит кнопку — подсказка остаётся",
                   d["pins"]["blocked"] is False and not d["pins"]["short"]
                   and d["pins"]["unknown"] == ["Ana R"] and "Ana R" in d["blocks"]["pins"]
                   and "nu e verificată" in d["blocks"]["pins"]
                   and "se poate porni" in d["blocks"]["pins"], f"{d['pins']!r} {d['blocks']['pins'][:200]}")
            r = c.post_json("/api/settings/lan", {"mode": "on"})
            res.ok("включается с учёткой неизвестной длины", r.status == 200 and r.msg == "ok_set",
                   f"{r!r}")
            res.ok("dental.env получил флаг",
                   "DENTART_LAN=1" in env_path.read_text(encoding="utf-8"), "флага нет")
            res.check("минимум поднялся сразу, без перезапуска",
                      json.loads(c.get(sec).body)["data"]["pin"]["min"], 6)
            d = json.loads(c.get("/api/settings/lan").body)["data"]
            res.ok("при включённой сети подсказка о непроверенной длине остаётся",
                   d["enabled"] is True and "Ana R" in d["blocks"]["pins"]
                   and "nu e verificată" in d["blocks"]["pins"], f"{d['pins']!r}")
            # коллега входит один раз — длина узнана, подсказка гаснет
            ana = Client(s.url)
            r = ana.post("/admin/login", password="777777", next="/admin")
            res.ok("коллега входит своим 6-значным PIN", r.status == 303 and r.location.endswith("/admin"),
                   f"{r!r}")
            res.check("её длина долита при входе",
                      next(u for u in _rec(s)["users"] if u["id"] == "ana").get("plen"), 6)
            d = json.loads(c.get("/api/settings/lan").body)["data"]
            res.ok("все готовы — блока нет",
                   d["blocks"]["pins"] == "" and not d["pins"]["short"] and not d["pins"]["unknown"],
                   f"{d['pins']!r}")
            # включённая сеть с коротким PIN (флаг пережил обновление) — предупреждение
            rec = _rec(s)
            rec["users"].append(_hash_user("ion", "Ion P", "medic", "1234"))
            rec["users"][-1]["plen"] = 4
            (s.dir / "auth.json").write_text(json.dumps(rec), encoding="utf-8")
            d = json.loads(c.get("/api/settings/lan").body)["data"]
            res.ok("включённая сеть и короткий PIN — предупреждение с именем, кнопка выключения открыта",
                   d["pins"]["short"] == ["Ion P"] and d["pins"]["blocked"] is False
                   and "prea scurte" in d["blocks"]["pins"], f"{d['pins']!r}")
    finally:
        _rmtree_settled(tmp)


def suite_session(res: Result) -> None:
    """Срок и отзыв сессии: срок считает сервер по метке куки, выход отзывает; кука без метки в сети не годится."""
    import hmac as _hmac

    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_sess_"))

    def raw_of(c: Client) -> str:
        return next((k.value for k in c.jar if k.name == "admin_auth"), "")

    def as_(c: Client, raw: str) -> int:
        return c.get("/admin", headers={"Cookie": f"admin_auth={raw}"}).status

    def signed(rec: dict, tok: str) -> str:
        """Кука той же формы, что выдаёт сервер, — чтобы задать метке возраст."""
        u = rec["users"][0]
        head = f"{u['id']}|{u['role']}|{u['sid']}" + (f"|{tok}" if tok else "")
        sig = _hmac.new(rec["cookie_key"].encode(), head.encode(), hashlib.sha256).hexdigest()
        return (f"{u['id']}.{u['role']}.{u['sid']}.{tok}.{sig}" if tok
                else f"{u['id']}.{u['role']}.{u['sid']}.{sig}")

    def tok_at(age_s: int) -> str:
        return f"{int(time.time()) - age_s:x}abcdef01"

    try:
        s = Server(env=NO_KEY, dir_=base)
        _v1_file(s, "4321")
        with s:
            c = Client(s.url)
            r = c.post("/admin/login", password="4321", next="/admin")
            raw = raw_of(c)
            res.ok("кука несёт метку сессии (пять частей)", raw.count(".") == 4, raw[:40])
            res.ok("без сети срок куки у браузера — 30 дней",
                   "Max-Age=2592000" in r.header("Set-Cookie"), r.header("Set-Cookie")[:120])
            res.check("журнал открыт", c.get("/admin").status, 200)
            spy = Client(s.url)
            res.check("подсмотренная кука пускает, пока человек не вышел", as_(spy, raw), 200)
            c.get("/admin/logout")
            res.check("после выхода та же кука не пускает", as_(spy, raw), 303)
            res.ok("отзыв записан рядом с базой", (s.dir / "auth_revoked.json").exists(),
                   "auth_revoked.json нет — отзыв жил бы до перезапуска")
            c2 = Client(s.url)
            c2.post_json("/api/auth/login", {"pin": "4321"})
            raw2 = raw_of(c2)
            res.check("кука JSON-двери пускает", as_(spy, raw2), 200)
            c2.post_json("/api/auth/logout", {})
            res.check("выход JSON-дверью тоже отзывает", as_(spy, raw2), 303)
            # срок считает СЕРВЕР по метке, а не браузер по max_age
            rec = _rec(s)
            res.check("без сети кука 13-часовой давности жива",
                      as_(spy, signed(rec, tok_at(13 * 3600))), 200)
            res.check("а 31-дневной — нет", as_(spy, signed(rec, tok_at(31 * 86400))), 303)
            res.check("без сети кука прежней формы (без метки) принимается",
                      as_(spy, signed(rec, "")), 200)
        # рестарт: отзыв пережил перезапуск
        with Server(env=NO_KEY, dir_=base) as s:
            res.check("отозванная кука не ожила после перезапуска",
                      as_(Client(s.url), raw), 303)
        with Server(env={**NO_KEY, "DENTART_LAN": "1"}, dir_=base) as s:
            c = Client(s.url)
            r = c.post("/admin/login", password="4321", next="/admin")
            res.ok("в сети срок куки у браузера — 12 часов",
                   "Max-Age=43200" in r.header("Set-Cookie"), r.header("Set-Cookie")[:120])
            res.check("свежая кука пускает", c.get("/admin").status, 200)
            rec, spy = _rec(s), Client(s.url)
            res.check("в сети кука часовой давности жива",
                      as_(spy, signed(rec, tok_at(3600))), 200)
            res.check("в сети кука 13-часовой давности не принимается",
                      as_(spy, signed(rec, tok_at(13 * 3600))), 303)
            res.check("в сети кука без метки (до 17.10) не принимается",
                      as_(spy, signed(rec, "")), 303)
    finally:
        _rmtree_settled(base)


def _reset_stamp(value: str | None) -> None:
    """Метка разрешения администратора — как её кладёт `privileged._auth_reset`
    (из исходников обе стороны ходят в HKCU). None — убрать."""
    import winreg
    sys.path.insert(0, str(BOT))
    from app import privileged
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, privileged.RESET_KEY) as k:
        for name in (privileged.RESET_VALUE, privileged.RESET_BY):
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass
        if value is not None:
            winreg.SetValueEx(k, privileged.RESET_VALUE, 0, winreg.REG_SZ, value)
            winreg.SetValueEx(k, privileged.RESET_BY, 0, winreg.REG_SZ, "admin-test")


def suite_reset_gate(res: Result) -> None:
    """Новый первый PIN поверх ИСЧЕЗНУВШЕГО auth.json — только с подтверждением администратора Windows."""
    if sys.platform != "win32":
        res.ok("не Windows — реестр не проверяется", True, "")
        return
    _reset_stamp(None)
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_reset_"))
    try:
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url)
            res.check("первая установка открыта без разрешений", c.get("/admin/setup").status, 200)
            c.post("/admin/setup", pin1="4321", pin2="4321")
            res.check("журнал открыт", c.get("/admin").status, 200)
            (s.dir / "auth.json").unlink()
            res.ok("без файла журнал ведёт на установку",
                   "/admin/setup" in c.get("/admin").location, "не редирект на setup")
            page = c.get("/admin/setup")
            res.ok("экран установки закрыт: нужен администратор Windows",
                   page.status == 403 and "administrator Windows" in page.body,
                   f"код {page.status}")
            r = c.post("/admin/setup", pin1="9999", pin2="9999")
            res.ok("POST установки тоже закрыт, файла нет",
                   r.status == 403 and not (s.dir / "auth.json").exists(), f"{r!r}")
            r = c.post("/admin/setup/ask")
            res.ok("кнопка из исходников: окна нет, страница объясняет",
                   r.status == 303 and "asked=0" in r.location
                   and "doar în programul instalat" in c.get("/admin/setup?asked=0").body,
                   f"{r!r}")
            res.check("чужой Origin на кнопку — 403",
                      c.post("/admin/setup/ask",
                             headers={"Origin": "http://atacator.example"}).status, 403)
            # просроченное разрешение не считается
            _reset_stamp(str(int(time.time()) - 20 * 60))
            res.check("метка старше 15 минут не открывает", c.get("/admin/setup").status, 403)
            # разрешение администратора — так его кладёт сама операция
            sys.path.insert(0, str(BOT))
            from app import privileged
            res.ok("операция без аргументов — отвечает словами",
                   "PIN" in privileged.run_op("auth-reset", [], lambda: None), "")
            res.check("с разрешением экран открыт", c.get("/admin/setup").status, 200)
            r = c.post("/admin/setup", pin1="5555", pin2="5555")
            res.ok("новый PIN принят", r.status == 303 and r.location.endswith("/admin"), f"{r!r}")
            res.check("вход по новому PIN", Client(s.url).post(
                "/admin/login", password="5555", next="/admin").location, "/admin")
            # след — в ленте клиники, с именем подтвердившей учётки (не только
            # баннер отпечатка, который директор может погасить не читая)
            import getpass
            feed = _feed(Client(s.url).login("5555"))
            res.ok("лента: PIN переустановлен с подтверждением администратора, кто",
                   "confirmarea administratorului Windows" in feed and getpass.getuser() in feed,
                   feed[:300])
            # разрешение одноразовое: та же метка второй раз не годится
            (s.dir / "auth.json").unlink()
            res.check("повторное исчезновение — снова закрыто (метка потрачена)",
                      c.get("/admin/setup").status, 403)
        with Server(env=NO_KEY) as s:
            res.check("у новой клиники (файла не было) установка открыта и при чужой метке",
                      Client(s.url).get("/admin/setup").status, 200)
    finally:
        _reset_stamp(None)
        _rmtree_settled(base)


def _fp_meta(base: pathlib.Path, *value) -> str | None:
    """Отпечаток auth.json в базе остановленного сервера; с аргументом — записать (None — убрать)."""
    con = sqlite3.connect(str(base / "dental.db"))
    try:
        if value:
            con.execute("DELETE FROM schema_meta WHERE key = 'auth_fp'")
            if value[0] is not None:
                con.execute("INSERT INTO schema_meta (key, value) VALUES ('auth_fp', ?)", value)
            con.commit()
        row = con.execute("SELECT value FROM schema_meta WHERE key = 'auth_fp'").fetchone()
        return row[0] if row else None
    finally:
        con.close()


def suite_reset_restart(res: Result) -> None:
    """Замок «новый PIN — с администратором Windows» держит и после перезапуска программы."""
    if sys.platform != "win32":
        res.ok("не Windows — реестр не проверяется", True, "")
        return
    _reset_stamp(None)
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_resetre_"))
    f = base / "auth.json"
    try:
        with Server(env=NO_KEY, dir_=base) as s:
            res.check("новая клиника: установка открыта",
                      Client(s.url).get("/admin/setup").status, 200)
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url)
            res.check("новая клиника перезапущена до установки PIN: всё ещё открыта",
                      c.get("/admin/setup").status, 200)
            r = c.post("/admin/setup", pin1="4321", pin2="4321")
            res.ok("первый PIN принят без администратора",
                   r.status == 303 and f.exists() and c.get("/admin").status == 200, f"{r!r}")
        kept = f.read_bytes()
        f.unlink()
        for n in (1, 2):
            with Server(env=NO_KEY, dir_=base) as s:
                c = Client(s.url)
                page = c.get("/admin/setup")
                res.ok(f"файл удалён, перезапуск {n}: экран закрыт",
                       page.status == 403 and "administrator Windows" in page.body,
                       f"код {page.status}")
                r = c.post("/admin/setup", pin1="9999", pin2="9999")
                res.ok(f"файл удалён, перезапуск {n}: чужой PIN не принят",
                       r.status == 403 and not f.exists(), f"{r!r}")
                res.check(f"файл удалён, перезапуск {n}: пациенты закрыты",
                          c.get("/api/patients?q=").status, 401)
        # файл вернули из копии: вход прежними PIN, тревога директору
        f.write_bytes(kept)
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url).login("4321")
            body = c.get("/admin").body
            res.ok("файл вернули — вход прежним PIN, тревога видна",
                   "în afara programului" in body, body[:200])
            c.post("/admin/security/ack")
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url).login("4321")
            res.ok("после подтверждения перезапуск тих",
                   "în afara programului" not in c.get("/admin").body, "ложная тревога")
        f.unlink()
        with Server(env=NO_KEY, dir_=base) as s:
            c = Client(s.url)
            _reset_stamp(str(int(time.time())))
            r = c.post("/admin/setup", pin1="5555", pin2="5555")
            body = c.get("/admin").body
            res.ok("разрешение администратора после перезапуска открывает",
                   r.status == 303 and f.exists(), f"{r!r}")
            res.ok("тревога «файл удалён» жива", "șters" in body, body[:200])
            res.ok("лента: кто подтвердил", "confirmarea administratorului Windows" in _feed(c), "")
        f.unlink()
        with Server(env=NO_KEY, dir_=base) as s:
            res.check("разрешение потрачено: после перезапуска закрыто",
                      Client(s.url).get("/admin/setup").status, 403)
    finally:
        _reset_stamp(None)
        _rmtree_settled(base)


def suite_reset_upgrade(res: Result) -> None:
    """База прежней версии (отпечаток пуст или его нет) работающую клинику не запирает."""
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_resetup_"))
    f = base / "auth.json"
    try:
        with Server(env=NO_KEY, dir_=base) as s:
            Client(s.url).post("/admin/setup", pin1="4321", pin2="4321")
        for label, old in (("отпечатка нет", None), ("отпечаток пуст", "")):
            _fp_meta(base, old)
            with Server(env=NO_KEY, dir_=base) as s:
                c = Client(s.url).login("4321")
                res.check(f"{label}, файл на месте: клиника входит своим PIN",
                          c.get("/admin").status, 200)
                res.ok(f"{label}: установка поверх живых учёток закрыта",
                       c.get("/admin/setup").location == "/admin", "")
            res.ok(f"{label}: после старта база помнит файл",
                   len(_fp_meta(base) or "") == 64, repr(_fp_meta(base)))
        f.unlink()
        for label, old in (("отпечатка нет", None), ("отпечаток пуст", "")):
            _fp_meta(base, old)
            with Server(env=NO_KEY, dir_=base) as s:
                res.check(f"{label}, файла нет: установка открыта, как в прежней версии",
                          Client(s.url).get("/admin/setup").status, 200)
    finally:
        _rmtree_settled(base)


# ---------- сеть клиники: опасное — только с этого ПК, вход — с выбором ----------

PHONE, DESK = "192.168.1.23", "127.0.0.1"


def _worker_lan_guard(tmpdir: str) -> None:
    """Живое приложение как ASGI — адрес клиента задаём сами (uvicorn прогона
    слушает только 127.0.0.1, «запрос из сети» через него не предъявить; тот
    же приём, что `test_hardening.worker-*`). Печатает `ключ значение`."""
    import asyncio
    import urllib.parse

    base = pathlib.Path(tmpdir)
    os.environ.update({
        "CLINIC_CONFIG": str(base / "clinic.json"),
        "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
        "ADMIN_KEY": "", "DENTART_NO_RESTART": "1",
        "DENTART_LAN": "1",
    })
    sys.path.insert(0, str(BOT))
    from app import db
    from app.core import auth
    from app.main import app

    async def call(method: str, path: str, ip: str, *, form: dict | None = None,
                   js: dict | None = None, cookie: str = ""):
        hdrs = [(b"host", b"127.0.0.1:8088")]
        body = b""
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
            hdrs.append((b"content-type", b"application/x-www-form-urlencoded"))
        elif js is not None:
            body = json.dumps(js).encode()
            hdrs.append((b"content-type", b"application/json"))
        if body:
            hdrs.append((b"content-length", str(len(body)).encode()))
        if cookie:
            hdrs.append((b"cookie", cookie.encode()))
        p, _, q = path.partition("?")
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": method, "scheme": "http", "path": p, "raw_path": p.encode(),
                 "query_string": q.encode(), "root_path": "", "headers": hdrs,
                 "client": (ip, 40000), "server": ("127.0.0.1", 8088)}
        got: dict = {"body": b"", "headers": {}}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                got["status"] = msg["status"]
                got["headers"] = {k.decode().lower(): v.decode()
                                  for k, v in msg.get("headers", [])}
            elif msg["type"] == "http.response.body":
                got["body"] += msg.get("body", b"")

        await app(scope, receive, send)
        text = got["body"].decode("utf-8", "replace")
        try:
            env = json.loads(text)
        except ValueError:
            env = None
        return got["status"], got["headers"], text, env if isinstance(env, dict) else {}

    def jar(h: dict) -> str:
        return h.get("set-cookie", "").split(";")[0]

    def out(k: str, v) -> None:
        print(k, v, flush=True)

    async def login(ip: str, pin: str, uid: str = ""):
        st, h, _t, env = await call("POST", "/api/auth/login", ip,
                                    js={"pin": pin, "uid": uid})
        return st, jar(h), env

    async def probes() -> None:
        st, _h, _t, _e = await call("POST", "/admin/setup", DESK,
                                    form={"pin1": "246810", "pin2": "246810"})
        out("setup", st)
        _st, boss, _e = await login(DESK, "246810")
        out("desk_login_no_uid", "ok" if boss else "no")
        _st, _h, _t, env = await call("POST", "/api/settings/users", DESK, cookie=boss,
                                      js={"new": True, "name": "Ana Recepție",
                                          "role": "receptie", "pin": "135791"})
        out("desk_user_add", env.get("code"))
        rid = next((u["id"] for u in auth.all_users() if u["role"] == "receptie"), "")

        # --- вход из сети: без человека PIN не сверяется вовсе ---
        for _ in range(7):
            st, _c, env = await login(PHONE, "000000")
        out("phone_no_uid", f"{st} {env.get('code')}")
        people = (env.get("data") or {}).get("people") or []
        out("phone_people", "|".join(p["name"] for p in people))
        out("phone_people_no_role", bool(people) and all(set(p) == {"id", "name"}
                                                         for p in people))
        out("phone_no_uid_counted", auth.fail_count(PHONE))
        st, recv, env = await login(PHONE, "135791", rid)
        out("phone_login", f"{st} {bool(recv)}")
        # чужой PIN под выбранным человеком — неудача, а не вход того, чей он
        _st, _c, env = await login(PHONE, "246810", rid)
        out("phone_wrong_person", env.get("code"))
        st, boss_lan, _e = await login(PHONE, "246810", "clinic")
        out("phone_boss_login", f"{st} {bool(boss_lan)}")

        # --- опасное из сети — отказ словами ---
        bad = []
        for path in sorted(auth.LOCAL_ONLY):
            # номер документа — любой: отказ из сети приходит раньше разбора
            url = path.replace("{uid}", rid).replace("{doc_id}", "1")
            # лист и выгрузки файлом открывает браузер ссылкой — GET
            method = "GET" if path.endswith(("/sheet", ".xlsx")) else "POST"
            if path.startswith("/api/"):
                st, _h, _t, env = await call(method, url, PHONE, cookie=boss_lan, js={})
                ok = st == 403 and env.get("code") == "only_local"
            else:
                st, _h, text, _e = await call(method, url, PHONE, cookie=boss_lan,
                                              form={"parola": "x" * 12, "ack": "1"})
                ok = st == 403 and "calculatorul principal" in text
            if not ok:
                bad.append(f"{path}={st}")
        out("lan_refused", ",".join(bad) or "all")
        st, _h, _t, env = await call("POST", "/api/settings/users", PHONE, cookie=boss_lan,
                                     js={"new": True, "name": "Intrus", "role": "director",
                                         "pin": "999999"})
        out("lan_user_add", f"{st} {env.get('code')}")
        out("lan_user_written", any(u["name"] == "Intrus" for u in auth.all_users()))
        for scr, api in (("backup", "/api/settings/backup"), ("crypt", "/api/settings/crypt"),
                         ("security", "/api/settings/security"),
                         ("patients", "/api/patients"), ("day", "/api/schedule/day"),
                         ("stats", "/api/stats")):
            _st, _h, _t, env = await call("GET", api, PHONE, cookie=boss_lan)
            _st, _h, _t, env2 = await call("GET", api, DESK, cookie=boss)
            far = ((env.get("data") or {}).get("remote") or {}).get("code")
            near = (env2.get("data") or {}).get("remote", "absent")
            out(f"remote_{scr}", f"{far} {near}")
        # с этого ПК охрана сети не мешает: отказ — уже словами самого правила
        _st, _h, _t, env = await call("POST", "/api/settings/backup/restore/stage", DESK,
                                      cookie=boss, js={"kind": "?"})
        out("desk_restore_stage", env.get("code"))
        st, _h, _t, _e = await call("GET", "/admin/settings/crypt/sheet", DESK, cookie=boss)
        out("desk_sheet", st)
        # выгрузки файлом с этого ПК — книга, как раньше
        for url in ("/admin/patients.xlsx", "/admin/export.xlsx"):
            st, h, _t, _e = await call("GET", url, DESK, cookie=boss)
            out(f"desk_{url.rsplit('/', 1)[1]}",
                f"{st} {h.get('content-type', '').startswith('application/vnd.openxml')}")

        # --- смена своего PIN: из сети можно, и только своего ---
        _st, _h, _t, env = await call("POST", "/api/settings/pin", PHONE, cookie=recv,
                                      js={"old_pin": "246810", "new1": "112233",
                                          "new2": "112233"})
        out("pin_change_other", env.get("code"))
        _st, _h, _t, env = await call("POST", "/api/settings/pin", PHONE, cookie=recv,
                                      js={"old_pin": "135791", "new1": "112233",
                                          "new2": "112233"})
        out("pin_change_own", env.get("code"))

        # --- страница входа: из сети список людей, с этого ПК — прежний PIN ---
        _st, _h, text, _e = await call("GET", "/admin/login", PHONE)
        out("page_phone_select", "<select name='uid'" in text and "Ana Recep" in text)
        _st, _h, text, _e = await call("GET", "/admin/login", DESK)
        out("page_desk_select", "<select" in text)
        st, h, _t, _e = await call("POST", "/admin/login", PHONE,
                                   form={"password": "246810", "next": "/admin"})
        out("form_phone_no_uid", f"{st} {h.get('location', '')}")
        st, h, _t, _e = await call("POST", "/admin/login", PHONE,
                                   form={"password": "000001", "uid": "clinic",
                                         "next": "/admin"})
        out("form_phone_retry_keeps", "u=clinic" in h.get("location", ""))

        # --- проверка PIN не держит цикл событий ---
        t0 = time.perf_counter()
        auth._derive("246810", "0" * 32)
        one = time.perf_counter() - t0
        done: dict = {}

        async def slow():
            await login(DESK, "246810")
            done["login"] = time.perf_counter()

        async def quick():
            await asyncio.sleep(0.01)
            await call("GET", "/health", DESK)
            done["health"] = time.perf_counter()

        # в цикле событий /health ждал бы конца PBKDF2 и кончил бы почти
        # вместе со входом; в потоке — задолго до него
        t0 = time.perf_counter()
        await asyncio.gather(slow(), quick())
        out("loop_free", f"{done['health'] < done['login'] - one / 2} "
                         f"health={done['health'] - t0:.3f} "
                         f"login={done['login'] - t0:.3f} derive={one:.3f}")

    async def main() -> None:
        async with app.router.lifespan_context(app):
            try:
                await probes()
            finally:
                await db.close()   # иначе поток aiosqlite держит процесс

    asyncio.run(main())


def suite_lan_guard(res: Result) -> None:
    """Сеть клиники: `auth.LOCAL_ONLY` — только с ПК программы, вход из сети — с выбором человека, PBKDF2 в потоке."""
    import shutil
    import subprocess

    from harness import FIXTURES, PYTHON
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_languard_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
        r = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()),
                            "worker-lan-guard", str(base)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        got = dict(line.split(" ", 1) for line in (r.stdout or "").splitlines()
                   if " " in line)
        if not res.ok("проба поднялась", r.returncode == 0 and "loop_free" in got,
                      f"rc={r.returncode}: {(r.stderr or '')[-1500:]}"):
            return
        res.check("с этого ПК вход по одному PIN — как раньше",
                  got.get("desk_login_no_uid"), "ok")
        res.check("с этого ПК учётка заводится", got.get("desk_user_add"), "ok_user")
        res.check("из сети без человека — просьба выбрать", got.get("phone_no_uid"),
                  "422 login_pick")
        res.ok("и список людей по именам", "Ana Recepție" in (got.get("phone_people") or ""),
               got.get("phone_people", ""))
        res.check("без ролей и секретов", got.get("phone_people_no_role"), "True")
        res.check("попытка без человека — не неудача (ничего не сверялось)",
                  got.get("phone_no_uid_counted"), "0")
        res.check("из сети с выбором — вход", got.get("phone_login"), "200 True")
        res.check("чужой PIN под выбранным — неудача, а не вход владельца PIN",
                  got.get("phone_wrong_person"), "login_bad")
        res.check("директор входит из сети с выбором", got.get("phone_boss_login"),
                  "200 True")
        res.check("каждый маршрут LOCAL_ONLY из сети отбит словами",
                  got.get("lan_refused"), "all")
        res.check("учётка из сети — 403 only_local", got.get("lan_user_add"),
                  "403 only_local")
        res.check("и не записана", got.get("lan_user_written"), "False")
        for scr in ("backup", "crypt", "security", "patients", "day", "stats"):
            res.check(f"экран {scr}: подсказка only_local из сети, с ПК — нет",
                      got.get(f"remote_{scr}"), "only_local None")
        res.check("восстановление с ПК не отбито охраной сети",
                  got.get("desk_restore_stage"), "bad_rst_src")
        res.ok("лист восстановления с ПК не отбит охраной сети",
               got.get("desk_sheet") != "403", f"получено {got.get('desk_sheet')!r}")
        res.check("книга пациентов с ПК — файлом", got.get("desk_patients.xlsx"), "200 True")
        res.check("журнал за период с ПК — файлом", got.get("desk_export.xlsx"), "200 True")
        res.check("смена PIN из сети: чужой старый PIN не подходит",
                  got.get("pin_change_other"), "bad_pin")
        res.check("свой — меняется и из сети", got.get("pin_change_own"), "ok_pin")
        res.check("страница входа из сети — со списком людей",
                  got.get("page_phone_select"), "True")
        res.check("с этого ПК — без списка", got.get("page_desk_select"), "False")
        res.ok("форма из сети без человека — просьба выбрать",
               (got.get("form_phone_no_uid") or "").startswith("303 /admin/login?err=pick"),
               got.get("form_phone_no_uid", ""))
        res.check("после неудачи выбранный человек остаётся выбранным",
                  got.get("form_phone_retry_keeps"), "True")
        res.ok("проверка PIN не держит цикл событий",
               (got.get("loop_free") or "").startswith("True"), got.get("loop_free", ""))
    finally:
        _rmtree_settled(base)


def _worker_update_rights(tmpdir: str) -> None:
    """«Cine actualizează programul» живым приложением как ASGI: адрес клиента задаём
    сами (с ПК программы и из сети), а самообновление подменяем в процессе — из
    исходников установщика нет, и маршрут иначе не дошёл бы до летописи. Печатает
    `ключ значение`."""
    import asyncio
    import hashlib as _hl
    import sqlite3
    import urllib.parse

    base = pathlib.Path(tmpdir)
    os.environ.update({
        "CLINIC_CONFIG": str(base / "clinic.json"),
        "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
        "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_LAN": "1",
        "DENTART_UPDATE_CHECK": "off",
    })
    sys.path.insert(0, str(BOT))
    from app import db
    from app import engine as eng
    from app import update as upd
    from app.core import auth
    from app.core.layout import msg_text
    from app.main import app

    async def call(method: str, path: str, ip: str, *, form: dict | None = None,
                   js: dict | None = None, cookie: str = ""):
        hdrs = [(b"host", b"127.0.0.1:8088")]
        body = b""
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
            hdrs.append((b"content-type", b"application/x-www-form-urlencoded"))
        elif js is not None:
            body = json.dumps(js).encode()
            hdrs.append((b"content-type", b"application/json"))
        if body:
            hdrs.append((b"content-length", str(len(body)).encode()))
        if cookie:
            hdrs.append((b"cookie", cookie.encode()))
        p, _, q = path.partition("?")
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": method, "scheme": "http", "path": p, "raw_path": p.encode(),
                 "query_string": q.encode(), "root_path": "", "headers": hdrs,
                 "client": (ip, 40000), "server": ("127.0.0.1", 8088)}
        got: dict = {"body": b"", "headers": {}}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                got["status"] = msg["status"]
                got["headers"] = {k.decode().lower(): v.decode() for k, v in msg.get("headers", [])}
            elif msg["type"] == "http.response.body":
                got["body"] += msg.get("body", b"")

        await app(scope, receive, send)
        text = got["body"].decode("utf-8", "replace")
        try:
            env = json.loads(text)
        except ValueError:
            env = None
        return got["status"], got["headers"], text, env if isinstance(env, dict) else {}

    def out(k: str, v) -> None:
        print(k, json.dumps(v, ensure_ascii=False), flush=True)

    async def login(ip: str, pin: str, uid: str = "") -> str:
        _st, h, _t, _e = await call("POST", "/api/auth/login", ip, js={"pin": pin, "uid": uid})
        return h.get("set-cookie", "").split(";")[0]

    async def system(ip: str, who: str):
        st, _h, _t, env = await call("GET", "/api/settings/system", ip, cookie=who)
        return st, env.get("code"), env.get("data") or {}

    async def choose(ip: str, who: str, value):
        st, _h, _t, env = await call("POST", "/api/settings/system/updaters", ip, cookie=who,
                                     js={"value": value})
        return st, env.get("code"), env.get("data") or {}

    async def bell_row(ip: str, who: str) -> dict:
        _st, _h, _t, env = await call("GET", "/api/notices", ip, cookie=who)
        items = (env.get("data") or {}).get("items") or []
        row = next((x for x in items if x["id"].startswith("update:")), {})
        return {k: row.get(k) for k in ("open", "act", "tell", "run")}

    async def run(ip: str, who: str) -> str:
        st, h, text, _e = await call("POST", "/admin/update/run", ip, cookie=who, form={})
        return f"{st} {h.get('location', '')}" if st == 303 else f"{st} {'Se actualizează' in text}"

    def mode() -> str:
        return json.loads((base / "auth.json").read_text(encoding="utf-8")).get("update_by", "-")

    def events() -> list:
        con = sqlite3.connect(base / "dental.db")
        try:
            return [list(r) for r in con.execute(
                "SELECT actor, text FROM activity WHERE patient_id IS NULL AND kind IN ('update', 'access') "
                "ORDER BY id")]
        finally:
            con.close()

    async def probes() -> None:
        await call("POST", "/admin/setup", DESK, form={"pin1": "246810", "pin2": "246810"})
        boss = await login(DESK, "246810")
        for body in ({"new": True, "name": "Ana Recepție", "role": "receptie", "pin": "135791"},
                     {"new": True, "name": "Dr. Doi", "role": "medic", "doctor_id": "d2", "pin": "975310"}):
            await call("POST", "/api/settings/users", DESK, cookie=boss, js=body)
        ids = {u["role"]: u["id"] for u in auth.all_users()}
        ana, med = await login(DESK, "135791"), await login(DESK, "975310")
        ana_lan = await login(PHONE, "135791", ids["receptie"])
        boss_lan = await login(PHONE, "246810", "clinic")
        upd.STATE["latest"] = "v9.9.9"          # версия новее стоящей — строка колокольчика есть
        out("logins", all((boss, ana, med, ana_lan, boss_lan)))

        # --- после выпуска: только директор, как было ---
        out("default_file", mode())
        st, _c, d = await system(DESK, boss)
        out("boss_model", {"scope": d.get("scope"), "updaters": d.get("updaters")})
        out("ana_system_default", (await system(DESK, ana))[:2])
        out("ana_run_default", await run(DESK, ana))
        out("ana_bell_default", await bell_row(DESK, ana))
        out("ana_choose", (await choose(DESK, ana, auth.UPD_RECEPTIE))[:2])
        out("med_choose", (await choose(DESK, med, auth.UPD_RECEPTIE))[:2])
        out("boss_choose_bad", (await choose(DESK, boss, "aprob"))[:2])
        out("boss_choose_lan", (await choose(PHONE, boss_lan, auth.UPD_RECEPTIE))[:2])
        out("boss_model_lan_remote", (((await system(PHONE, boss_lan))[2].get("updaters") or {})
                                      .get("remote") or {}).get("code"))
        out("file_untouched", mode())

        # --- директор выбирает «Recepția, fără aprobare» ---
        st, code, d = await choose(DESK, boss, auth.UPD_RECEPTIE)
        out("boss_choose", [st, code, (d.get("updaters") or {}).get("value")])
        out("file_after", mode())
        fp = _hl.sha256((base / "auth.json").read_bytes()).hexdigest()
        out("fp_remembered", await db.get_meta("auth_fp") == fp)
        st, _c, d = await system(DESK, ana)
        out("ana_system", [st, sorted(d)])
        st, _h, _t, _e = await call("GET", "/admin/settings/system", DESK, cookie=ana)
        out("ana_page", st)
        _st, _h, _t, env = await call("GET", "/api/settings/hub", DESK, cookie=ana)
        out("ana_tile", "/admin/settings/system" in [t["href"] for t in (env.get("data") or {}).get("tiles", [])])
        upd.can_self_update = lambda: False     # ставить нечем (копия папки, сервер)
        out("ana_bell_noself", await bell_row(DESK, ana))
        upd.can_self_update = lambda: True
        out("ana_bell", await bell_row(DESK, ana))
        out("ana_bell_lan", await bell_row(PHONE, ana_lan))
        out("ana_system_lan_remote", ((await system(PHONE, ana_lan))[2].get("remote") or {}).get("code"))
        out("med_system", (await system(DESK, med))[:2])
        out("med_run", await run(DESK, med))
        out("med_bell", await bell_row(DESK, med))

        # --- регистратура жмёт: Windows не дал прав, потом пошло, потом второй клик ---
        upd.self_update = lambda: upd.NO_ADMIN
        before = len(events())
        out("ana_run_denied", await run(DESK, ana))
        out("events_denied", events()[before:])
        out("upd_win_text", msg_text("upd_win"))
        out("app_version", eng.APP_VERSION)
        upd.self_update = lambda: None
        before = len(events())
        out("ana_run_ok", await run(DESK, ana))
        out("events_ok", events()[before:])
        upd.running = lambda: True
        upd.self_update = lambda: upd.BUSY
        before = len(events())
        out("ana_run_busy", await run(DESK, ana))
        out("events_busy", events()[before:])

        # --- перезапись auth.json учётками и своим PIN выбор не стирает ---
        await call("POST", "/api/settings/users", DESK, cookie=boss,
                   js={"uid": ids["receptie"], "name": "Ana Recepție", "role": "receptie", "pin": "135799"})
        out("kept_user_edit", mode())
        await call("POST", "/api/settings/pin", DESK, cookie=boss,
                   js={"old_pin": "246810", "new1": "246811", "new2": "246811"})
        out("kept_own_pin", mode())
        boss = await login(DESK, "246811")
        ana = await login(DESK, "135799")

        # --- незнакомый режим в файле (будущая версия, правка руками) — только директор ---
        rec = json.loads((base / "auth.json").read_text(encoding="utf-8"))
        (base / "auth.json").write_text(json.dumps({**rec, "update_by": "aprob"}), encoding="utf-8")
        out("unknown_ana", (await system(DESK, ana))[:2])
        out("unknown_boss_value", ((await system(DESK, boss))[2].get("updaters") or {}).get("value"))
        (base / "auth.json").write_text(json.dumps(rec), encoding="utf-8")

        # --- обратно «Doar directorul»: право уходит со следующего запроса ---
        out("boss_back", (await choose(DESK, boss, auth.UPD_DIRECTOR))[:2])
        out("ana_after_back", (await system(DESK, ana))[:2])
        out("events_all", [t for _a, t in events()])

    async def main() -> None:
        async with app.router.lifespan_context(app):
            try:
                await probes()
            finally:
                await db.close()

    asyncio.run(main())


def suite_update_rights(res: Result) -> None:
    """«Cine actualizează programul» — выбор директора в Stare sistem. После выпуска у всех
    «Doar directorul», поведение не меняется само; «Recepția, fără aprobare» даёт
    регистратуре кнопку обновления в колокольчике и Stare sistem из версии и кнопки.
    Врачу — никогда. Выбор лежит в auth.json под сигнализацией и переживает любую
    перезапись файла; обновление и выбор — только с ПК программы. Ветка PIN-файла:
    на `ADMIN_KEY` роль одна, и всё здесь было бы зелёным ни о чём."""
    import shutil
    import subprocess

    from harness import FIXTURES, PYTHON
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_updrights_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
        r = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()),
                            "worker-update-rights", str(base)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        got = {}
        for line in (r.stdout or "").splitlines():
            k, _, v = line.partition(" ")
            try:
                got[k] = json.loads(v)
            except ValueError:
                pass                            # чужая строка вывода
        if not res.ok("проба поднялась", r.returncode == 0 and "events_all" in got,
                      f"rc={r.returncode}: {(r.stderr or '')[-1500:]}"):
            return
        res.check("все трое вошли (с ПК и из сети)", got["logins"], True)
        tell = {"open": "", "act": None, "tell": "Spuneți directorului", "run": None}
        run_btn = {"open": "", "act": None, "tell": None,
                   "run": {"label": "Actualizează acum", "action": "/admin/update/run"}}

        res.check("после выпуска в файле выбора нет", got["default_file"], "-")
        res.check("директор видит выбор: «Doar directorul» и два варианта", got["boss_model"],
                  {"scope": "full", "updaters": {
                      "value": "director",
                      "options": [{"value": "director", "label": "Doar directorul"},
                                  {"value": "receptie", "label": "Recepția, fără aprobare"}],
                      "note": got["boss_model"]["updaters"]["note"], "remote": None}})
        res.check("регистратуре Stare sistem закрыт", got["ana_system_default"], [403, "no_access"])
        res.ok("и обновить она не может", "no_access" in got["ana_run_default"], got["ana_run_default"])
        res.check("в колокольчике — «Spuneți directorului»", got["ana_bell_default"], tell)
        res.check("регистратура выбор не пишет", got["ana_choose"], [403, "no_access"])
        res.check("врач выбор не пишет", got["med_choose"], [403, "no_access"])
        res.check("незнакомый режим — отказ (третьего значения в интерфейсе нет)",
                  got["boss_choose_bad"], [422, "bad_set"])
        res.check("выбор из сети — только с ПК программы", got["boss_choose_lan"], [403, "only_local"])
        res.check("из сети выбор показан словами, не переключателем",
                  got["boss_model_lan_remote"], "only_local")
        res.check("отказы файл не тронули", got["file_untouched"], "-")

        res.check("директор выбрал «Recepția, fără aprobare»", got["boss_choose"],
                  [200, "ok_set", "receptie"])
        res.check("выбор лежит в auth.json", got["file_after"], "receptie")
        res.check("отпечаток обновлён сразу за записью — ложной тревоги не будет",
                  got["fp_remembered"], True)
        res.check("регистратуре Stare sistem — только версия и обновление",
                  got["ana_system"], [200, ["remote", "scope", "update", "version"]])
        res.check("страница открывается", got["ana_page"], 200)
        res.check("плитка Stare sistem в Setări у регистратуры", got["ana_tile"], True)
        res.check("ставить нечем (копия папки) — «Spuneți directorului», без кнопки",
                  got["ana_bell_noself"], tell)
        res.check("в колокольчике — кнопка «Actualizează acum»", got["ana_bell"], run_btn)
        res.check("из сети — без кнопки, словами", got["ana_bell_lan"],
                  {**tell, "tell": "Doar pe calculatorul programului"})
        res.check("из сети Stare sistem регистратуры — с подсказкой only_local",
                  got["ana_system_lan_remote"], "only_local")
        res.check("врачу Stare sistem закрыт и при выборе директора", got["med_system"], [403, "no_access"])
        res.ok("врач не обновляет никогда", "no_access" in got["med_run"], got["med_run"])
        res.check("врачу в колокольчике — «Spuneți directorului»", got["med_bell"], tell)

        latest, ver = "9.9.9", got["app_version"]
        res.ok("Windows не дал прав — строка § 3.3, не общее upd_err",
               got["ana_run_denied"].endswith("msg=upd_win"), got["ana_run_denied"])
        res.check("строка называет стоящую версию",
                  got["upd_win_text"], "Windows nu a permis instalarea: este nevoie de drepturi de "
                  f"administrator Windows. Programul rămâne la versiunea {ver}.")
        res.check("летопись: кто запустил и что Windows не пустил", got["events_denied"],
                  [["Ana Recepție", f"A pornit actualizarea programului de la {ver} la {latest}"],
                   ["Ana Recepție", f"Actualizarea la {latest} nu s-a instalat: Windows nu a permis "
                                    f"(drepturi de administrator)"]])
        res.check("пошло — страница «Se actualizează»", got["ana_run_ok"], "200 True")
        res.check("летопись: одна строка — кто и когда запустил", got["events_ok"],
                  [["Ana Recepție", f"A pornit actualizarea programului de la {ver} la {latest}"]])
        res.ok("второй клик — «уже идёт»", got["ana_run_busy"].endswith("msg=upd_busy"), got["ana_run_busy"])
        res.check("и без новой строки летописи", got["events_busy"], [])

        res.check("правка учётки выбор не стирает", got["kept_user_edit"], "receptie")
        res.check("смена своего PIN (новый ключ подписи) — тоже", got["kept_own_pin"], "receptie")
        res.check("незнакомый режим в файле — регистратуре закрыто", got["unknown_ana"], [403, "no_access"])
        res.check("…а директор видит «Doar directorul»", got["unknown_boss_value"], "director")
        res.check("директор вернул «Doar directorul»", got["boss_back"], [200, "ok_set"])
        res.check("право регистратуры ушло со следующего запроса", got["ana_after_back"], [403, "no_access"])
        res.check("летопись называет каждый выбор", [t for t in got["events_all"] if t.startswith("Cine")],
                  ["Cine actualizează programul: Recepția, fără aprobare",
                   "Cine actualizează programul: Doar directorul"])
    finally:
        _rmtree_settled(base)


def _worker_clinic_rights(tmpdir: str) -> None:
    """«Setările clinicii le schimbă» живым приложением как ASGI: адрес клиента задаём
    сами (с ПК программы и из сети). Печатает `ключ значение`."""
    import asyncio
    import hashlib as _hl
    import sqlite3
    import urllib.parse

    base = pathlib.Path(tmpdir)
    os.environ.update({
        "CLINIC_CONFIG": str(base / "clinic.json"),
        "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
        "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_LAN": "1",
        "DENTART_UPDATE_CHECK": "off",
    })
    sys.path.insert(0, str(BOT))
    from app import db
    from app.core import auth
    from app.main import app

    async def call(method: str, path: str, ip: str, *, form: dict | None = None,
                   js: dict | None = None, cookie: str = ""):
        hdrs = [(b"host", b"127.0.0.1:8088")]
        body = b""
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
            hdrs.append((b"content-type", b"application/x-www-form-urlencoded"))
        elif js is not None:
            body = json.dumps(js).encode()
            hdrs.append((b"content-type", b"application/json"))
        if body:
            hdrs.append((b"content-length", str(len(body)).encode()))
        if cookie:
            hdrs.append((b"cookie", cookie.encode()))
        p, _, q = path.partition("?")
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": method, "scheme": "http", "path": p, "raw_path": p.encode(),
                 "query_string": q.encode(), "root_path": "", "headers": hdrs,
                 "client": (ip, 40000), "server": ("127.0.0.1", 8088)}
        got: dict = {"body": b"", "headers": {}}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                got["status"] = msg["status"]
                got["headers"] = {k.decode().lower(): v.decode() for k, v in msg.get("headers", [])}
            elif msg["type"] == "http.response.body":
                got["body"] += msg.get("body", b"")

        await app(scope, receive, send)
        text = got["body"].decode("utf-8", "replace")
        try:
            env = json.loads(text)
        except ValueError:
            env = None
        return got["status"], got["headers"], text, env if isinstance(env, dict) else {}

    def out(k: str, v) -> None:
        print(k, json.dumps(v, ensure_ascii=False), flush=True)

    async def login(ip: str, pin: str, uid: str = "") -> str:
        _st, h, _t, _e = await call("POST", "/api/auth/login", ip, js={"pin": pin, "uid": uid})
        return h.get("set-cookie", "").split(";")[0]

    async def hit(who: str, method: str, path: str, js: dict | None = None, ip: str = DESK) -> list:
        st, h, _t, env = await call(method, path, ip, cookie=who, js=js if method == "POST" else None)
        if path.startswith("/admin/"):
            return [st, h.get("location", "")]
        return [st, env.get("code")]

    async def sweep(who: str, routes) -> dict:
        return {f"{m} {p}": await hit(who, m, p, b) for m, p, b in routes}

    async def tiles(who: str) -> list:
        _st, _h, _t, env = await call("GET", "/api/settings/hub", DESK, cookie=who)
        return [t["label"] for t in (env.get("data") or {}).get("tiles", [])]

    async def security(who: str, ip: str = DESK):
        st, _h, _t, env = await call("GET", "/api/settings/security", ip, cookie=who)
        return st, (env.get("data") or {}).get("clinic_by")

    async def choose(who: str, value, ip: str = DESK):
        st, _h, _t, env = await call("POST", "/api/settings/security/clinic-by", ip, cookie=who,
                                     js={"value": value})
        return st, env.get("code"), ((env.get("data") or {}).get("clinic_by") or {}).get("value")

    async def can_clinic(who: str):
        _st, _h, text, _e = await call("GET", "/admin", DESK, cookie=who)
        return (shell_model(text).get("identity") or {}).get("can", {}).get("clinic")

    def mode() -> str:
        return json.loads((base / "auth.json").read_text(encoding="utf-8")).get(auth.CLINIC_KEY, "-")

    def events(kind: str = "access") -> list:
        con = sqlite3.connect(base / "dental.db")
        try:
            return [list(r) for r in con.execute(
                "SELECT actor, text FROM activity WHERE patient_id IS NULL AND kind = ? ORDER BY id", (kind,))]
        finally:
            con.close()

    async def data(who: str, path: str) -> dict:
        _st, _h, _t, env = await call("GET", path, DESK, cookie=who)
        return env.get("data") or {}

    # что директор отдаёт выбором: страницы и чтение — все, запись — без тела (отказ
    # права стоит до разбора тела; пустое тело у открытого — свой отказ, не no_access)
    clinic_routes = (
        ("GET", "/admin/settings/clinic", None), ("GET", "/admin/settings/theme", None),
        ("GET", "/admin/settings/hours", None), ("GET", "/admin/settings/services", None),
        ("GET", "/admin/settings/registre", None), ("GET", "/admin/settings/faq", None),
        ("GET", "/api/settings/clinic", None), ("GET", "/api/settings/theme", None),
        ("GET", "/api/settings/theme/palette?c=%23336699", None),
        ("GET", "/api/settings/hours", None), ("GET", "/api/settings/services", None),
        ("GET", "/api/settings/faq", None), ("GET", "/api/settings/registre", None),
        ("POST", "/api/settings/clinic", {}), ("POST", "/api/settings/theme", {}),
        ("POST", "/api/settings/theme/logo/delete", {}),
        ("POST", "/api/settings/hours", {}), ("POST", "/api/settings/services", {}),
        ("POST", "/api/settings/registre/item", {}), ("POST", "/api/settings/registre/lamp/1/new", {}),
        ("POST", "/api/settings/lab/prefs", {}), ("POST", "/api/stock/prefs", {}),
    )
    # что остаётся директору при любом выборе
    boss_routes = (
        ("GET", "/admin/settings/system", None), ("GET", "/admin/settings/security", None),
        ("GET", "/admin/settings/crypt", None), ("GET", "/admin/settings/backup", None),
        ("GET", "/admin/settings/lan", None),
        ("GET", "/api/settings/system", None), ("GET", "/api/settings/security", None),
        ("GET", "/api/settings/crypt", None), ("GET", "/api/settings/backup", None),
        ("GET", "/api/settings/lan", None),
        ("POST", "/api/settings/users", {}), ("POST", "/api/settings/lan", {}),
        ("POST", "/api/settings/autostart", {}), ("POST", "/api/settings/notices/test", {}),
        ("POST", "/api/settings/system/updaters", {"value": "receptie"}),
        ("POST", "/api/settings/security/clinic-by", {"value": "receptie"}),
        ("POST", "/api/license/terms", {}),
        ("POST", "/api/settings/sms/order", {}), ("POST", "/api/settings/sms/sender", {}),
        ("POST", "/api/settings/sms/test", {}),
        ("POST", "/api/gcal/clear", {}), ("POST", "/api/gdoc/level", {}),
        ("POST", "/api/registre/sterilizare/1/delete", {}),
    )

    async def probes() -> None:
        await call("POST", "/admin/setup", DESK, form={"pin1": "246810", "pin2": "246810"})
        boss = await login(DESK, "246810")
        for body in ({"new": True, "name": "Ana Recepție", "role": "receptie", "pin": "135791"},
                     {"new": True, "name": "Dr. Doi", "role": "medic", "doctor_id": "d2", "pin": "975310"}):
            await call("POST", "/api/settings/users", DESK, cookie=boss, js=body)
        ids = {u["role"]: u["id"] for u in auth.all_users()}
        ana, med = await login(DESK, "135791"), await login(DESK, "975310")
        boss_lan = await login(PHONE, "246810", "clinic")
        out("logins", all((boss, ana, med, boss_lan)))

        # --- после выпуска: всё, как было ---
        out("default_file", mode())
        out("boss_model", (await security(boss))[1])
        out("ana_clinic_default", await sweep(ana, clinic_routes))
        out("ana_tiles_default", await tiles(ana))
        out("ana_can_default", await can_clinic(ana))
        out("ana_choose", list((await choose(ana, auth.CLINIC_RECEPTIE))[:2]))
        out("med_choose", list((await choose(med, auth.CLINIC_RECEPTIE))[:2]))
        out("boss_choose_bad", list((await choose(boss, "toti"))[:2]))
        out("boss_choose_medic", list((await choose(boss, "medic"))[:2]))
        out("boss_choose_lan", list((await choose(boss_lan, auth.CLINIC_RECEPTIE, PHONE))[:2]))
        out("boss_model_lan_remote", (((await security(boss_lan, PHONE))[1] or {}).get("remote") or {})
            .get("code"))
        out("file_untouched", mode())

        # --- директор выбирает «Directorul și recepția» ---
        out("boss_choose", list(await choose(boss, auth.CLINIC_RECEPTIE)))
        out("file_after", mode())
        fp = _hl.sha256((base / "auth.json").read_bytes()).hexdigest()
        out("fp_remembered", await db.get_meta("auth_fp") == fp)
        out("ana_clinic", await sweep(ana, clinic_routes))
        out("ana_tiles", await tiles(ana))
        out("ana_can", await can_clinic(ana))
        out("ana_boss_routes", await sweep(ana, boss_routes))
        out("med_clinic", await sweep(med, clinic_routes))
        out("med_can", await can_clinic(med))
        _st, _h, _t, env = await call("GET", "/api/settings/hours", DESK, cookie=ana)
        hours = (env.get("data") or {}).get("hours")
        out("ana_hours_save", (await hit(ana, "POST", "/api/settings/hours", {"hours": hours})))
        _st, _h, _t, env = await call("GET", "/api/settings/services", DESK, cookie=ana)
        rows = (env.get("data") or {}).get("services")
        out("ana_services_save", (await hit(ana, "POST", "/api/settings/services", {"services": rows})))
        out("ana_stock_prefs", (await hit(ana, "POST", "/api/stock/prefs", {"exp_days": 45})))
        out("ana_lab_prefs", (await hit(ana, "POST", "/api/settings/lab/prefs", {"late_gata": True})))

        # --- летопись правки профиля: кто и что; пересохранение без правки строк не даёт ---
        out("log_identity", events("settings"))
        c = await data(ana, "/api/settings/clinic")
        same = {k: c.get(k) for k in ("name", "phone", "address", "legal_name", "idno")}
        out("ana_clinic_same", await hit(ana, "POST", "/api/settings/clinic", same))
        out("ana_tarife_empty", await hit(ana, "POST", "/api/tarife", {}))
        out("log_identity_more", events("settings"))
        hours = (await data(ana, "/api/settings/hours")).get("hours")
        out("ana_hours_edit", await hit(ana, "POST", "/api/settings/hours",
                                        {"hours": {**hours, "mon": [9, 18, 13, 14]}}))
        rows = (await data(ana, "/api/settings/services")).get("services") or []
        rows = [{**r, "price": "1100 MDL"} if r["id"] == "hygiene" else r for r in rows] + [
            {"ro": "Albire", "ru": "", "price": "1200 MDL", "duration": 60, "color": "", "urgent": False,
             "docs": [], "recall": 0, "where": "agenda"}]
        out("ana_services_edit", (await hit(ana, "POST", "/api/settings/services", {"services": rows}))[:1])
        out("ana_clinic_edit", await hit(ana, "POST", "/api/settings/clinic",
                                         {**same, "idno": "1003600012345",
                                          "address": {**same["address"], "ro": "str. Ștefan cel Mare 1"}}))
        out("ana_tarife_edit", await hit(ana, "POST", "/api/tarife", {"services": {"long": {"price": "2100 MDL"}}}))
        out("boss_clinic_edit", await hit(boss, "POST", "/api/settings/clinic",
                                          {**same, "idno": "1003600012345", "phone": "+373 60 111 222",
                                           "address": {**same["address"], "ro": "str. Ștefan cel Mare 1"}}))
        out("log_lines", events("settings"))
        out("boss_name", next(u["name"] for u in auth.all_users() if u["role"] == auth.ROLE_DIRECTOR))
        out("stats_feed", [a["text"] for a in (await data(boss, "/api/stats")).get("activity") or []])
        # «Modificări în setări» живёт в модели «Securitate și utilizatori»: регистратуре и врачу
        # закрыто и при «Directorul și recepția»
        out("ana_changes", await hit(ana, "GET", "/api/settings/security"))
        out("med_changes", await hit(med, "GET", "/api/settings/security"))
        from app.core import clinic_log
        many = {"services": [{"id": f"x{i}", "ro": f"Serviciu {i}"} for i in range(clinic_log.BULK + 1)]}
        out("log_bulk", clinic_log.services_lines({"services": []}, many))
        long = {"ro": "Consultație", "price": "1" * 60, "ru": "Я" * 60}
        out("log_long", clinic_log.services_lines(
            {"services": [{"id": "a", **long}]},
            {"services": [{"id": "a", **long, "price": "2" * 60, "ru": "Ж" * 60, "duration": 90}]}))

        # --- перезапись auth.json учётками и своим PIN выбор не стирает ---
        await call("POST", "/api/settings/users", DESK, cookie=boss,
                   js={"uid": ids["receptie"], "name": "Ana Recepție", "role": "receptie", "pin": "135799"})
        out("kept_user_edit", mode())
        await call("POST", "/api/settings/pin", DESK, cookie=boss,
                   js={"old_pin": "246810", "new1": "246811", "new2": "246811"})
        out("kept_own_pin", mode())
        boss = await login(DESK, "246811")
        ana, med = await login(DESK, "135799"), await login(DESK, "975310")

        # --- руками в файле: незнакомый режим и «medic» — никому не открывают ---
        rec = json.loads((base / "auth.json").read_text(encoding="utf-8"))
        for odd in ("toti", "medic"):
            (base / "auth.json").write_text(json.dumps({**rec, auth.CLINIC_KEY: odd}), encoding="utf-8")
            out(f"odd_{odd}_ana", await hit(ana, "GET", "/api/settings/clinic"))
            out(f"odd_{odd}_med", await hit(med, "GET", "/api/settings/clinic"))
            out(f"odd_{odd}_boss_value", ((await security(boss))[1] or {}).get("value"))
        (base / "auth.json").write_text(json.dumps(rec), encoding="utf-8")

        # --- обратно «Doar directorul»: право уходит со следующего запроса ---
        out("boss_back", list((await choose(boss, auth.CLINIC_DIRECTOR))[:2]))
        out("ana_after_back", await hit(ana, "GET", "/api/settings/clinic"))
        out("ana_tiles_back", await tiles(ana))
        out("events_all", [t for _a, t in events()])

        # --- «Modificări în setări»: директору; 90 дней; события фиш и клиники мимо ---
        from datetime import datetime, timedelta, timezone
        from zoneinfo import ZoneInfo

        from app.core import clinic_log
        _st, _h, _t, env = await call("POST", "/api/patients", DESK, cookie=boss,
                                      js={"name": "Pacient Test", "phone": "069111222"})
        pid = (env.get("data") or {}).get("id")
        now = datetime.now(timezone.utc)

        def ago(days: int) -> str:
            return (now - timedelta(days=days)).isoformat(timespec="seconds")

        def seed(rows: list) -> None:
            con = sqlite3.connect(base / "dental.db")
            try:
                con.executemany("INSERT INTO activity(patient_id, at, actor, kind, text) VALUES(?, ?, ?, ?, ?)", rows)
                con.commit()
            finally:
                con.close()

        seed([
            (None, ago(91), "Ana Recepție", "settings", "Clinica, Nume: „Vechi” (înainte: „Mai vechi”)"),
            (None, ago(95), "Director", "access", "Cine actualizează programul: Recepția, fără aprobare"),
            (None, ago(89), "Ana Recepție", "settings", "Program de lucru, Marți: închis (înainte: 9:00–18:00)"),
            (pid, ago(1), "Ana Recepție", "appt_new", "Programare: Consultație · Dr. Doi · 05.12.2026 10:00"),
            (pid, ago(1), "Ana Recepție", "pay", "Plată 500 MDL (numerar)"),
            # строка фиши с видом настроек: отсекает её пациент, а не вид
            (pid, ago(1), "Ana Recepție", "settings", "Fișa: rând cu tipul settings"),
            (None, ago(2), "sistem", "update", "A pornit actualizarea programului de la 2.26.0 la 2.27.0"),
        ])
        out("seeded_pid", pid)
        out("seeded_89_at", (now - timedelta(days=89)).astimezone(ZoneInfo("Europe/Chisinau"))
            .strftime("%d.%m.%Y %H:%M"))
        out("boss_changes", (await data(boss, "/api/settings/security")).get("changes"))
        boss_lan = await login(PHONE, "246811", "clinic")
        _st, _h, _t, env = await call("GET", "/api/settings/security", PHONE, cookie=boss_lan)
        out("boss_lan_changes", len(((env.get("data") or {}).get("changes") or {}).get("rows") or []))
        out("ana_changes_back", await hit(ana, "GET", "/api/settings/security"))
        seed([(None, ago(10), "Ana Recepție", "settings", f"Servicii: șters „S{i}”")
              for i in range(clinic_log.LIST_MAX)])
        many = (await data(boss, "/api/settings/security")).get("changes") or {}
        out("boss_changes_cut", [many.get("cut"), len(many.get("rows") or []),
                                 (many.get("rows") or [{}])[0].get("text"), clinic_log.LIST_MAX])

    async def main() -> None:
        async with app.router.lifespan_context(app):
            try:
                await probes()
            finally:
                await db.close()

    asyncio.run(main())


def suite_clinic_rights(res: Result) -> None:
    """«Setările clinicii le schimbă» — выбор директора в «Securitate și utilizatori». После
    выпуска у всех «Doar directorul», поведение не меняется само; «Directorul și recepția»
    открывает регистратуре плитки клиники и всё под ними, кроме закрытого списка (состояние
    системы, лицензия, учётки, шифрование, копии, сеть, деньги, сам выбор). Врачу — никогда.
    Выбор лежит в auth.json под сигнализацией и переживает перезапись файла; пишется только
    с ПК программы. Ветка PIN-файла: на `ADMIN_KEY` роль одна."""
    import shutil
    import subprocess

    from harness import FIXTURES, PYTHON
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_clinicrights_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
        r = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()),
                            "worker-clinic-rights", str(base)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        got = {}
        for line in (r.stdout or "").splitlines():
            k, _, v = line.partition(" ")
            try:
                got[k] = json.loads(v)
            except ValueError:
                pass                            # чужая строка вывода
        if not res.ok("проба поднялась", r.returncode == 0 and "events_all" in got,
                      f"rc={r.returncode}: {(r.stderr or '')[-1500:]}"):
            return
        res.check("все вошли (с ПК и из сети)", got["logins"], True)
        opens = ["Clinica", "Aspectul clinicii", "Program de lucru", "Servicii", "Laboratoare", "Stoc",
                 "Registre sanitare", "SMS pentru pacienți", "Întrebări frecvente"]
        stays = ["Stare sistem", "Licența", "Acces din rețea", "Criptarea evidenței", "Copie de rezervă",
                 "Securitate și utilizatori"]
        no_page, no_api = [303, "/admin?msg=no_access"], [403, "no_access"]

        def closed(sweep: dict) -> dict:
            """Что из обхода НЕ закрыто правом — должно быть пусто."""
            return {k: v for k, v in sweep.items() if v not in (no_page, no_api)}

        def opened(sweep: dict) -> dict:
            """Что из обхода закрыто правом — должно быть пусто."""
            return {k: v for k, v in sweep.items() if v in (no_page, no_api)}

        res.check("после выпуска в файле выбора нет", got["default_file"], "-")
        boss = got["boss_model"] or {}
        res.check("директор видит выбор: «Doar directorul» и два варианта",
                  {k: boss.get(k) for k in ("title", "value", "options", "remote")},
                  {"title": "Setările clinicii le schimbă", "value": "director",
                   "options": [{"value": "director", "label": "Doar directorul"},
                               {"value": "receptie", "label": "Directorul și recepția"}],
                   "remote": None})
        res.check("перечень «открывается» — плитки клиники", boss.get("opens"), opens)
        res.check("перечень «остаётся директору»", boss.get("stays"), stays)
        res.check("регистратуре настройки клиники закрыты", closed(got["ana_clinic_default"]), {})
        res.ok("обход не пустой", len(got["ana_clinic_default"]) >= 20, len(got["ana_clinic_default"]))
        res.check("в хабе регистратуры плиток клиники нет",
                  sorted(set(got["ana_tiles_default"]) & set(opens)), [])
        res.check("клиенту — can.clinic ложь", got["ana_can_default"], False)
        res.check("регистратура выбор не пишет", got["ana_choose"], no_api)
        res.check("врач выбор не пишет", got["med_choose"], no_api)
        res.check("незнакомый режим — отказ", got["boss_choose_bad"], [422, "bad_set"])
        res.check("режима «врач» нет", got["boss_choose_medic"], [422, "bad_set"])
        res.check("выбор из сети — только с ПК программы", got["boss_choose_lan"], [403, "only_local"])
        res.check("из сети выбор показан словами", got["boss_model_lan_remote"], "only_local")
        res.check("отказы файл не тронули", got["file_untouched"], "-")

        res.check("директор выбрал «Directorul și recepția»", got["boss_choose"],
                  [200, "ok_set", "receptie"])
        res.check("выбор лежит в auth.json", got["file_after"], "receptie")
        res.check("отпечаток обновлён сразу за записью — ложной тревоги не будет",
                  got["fp_remembered"], True)
        res.check("регистратуре настройки клиники открыты", opened(got["ana_clinic"]), {})
        # плитку SMS хаб показывает, только когда сервер предлагает пакет — в прогоне его нет
        res.check("в хабе регистратуры — плитки клиники и ссылки Medici, Import",
                  sorted(set(got["ana_tiles"]) - set(got["ana_tiles_default"])),
                  sorted([t for t in opens if t != "SMS pentru pacienți"] + ["Medici", "Import pacienți"]))
        res.check("плиток директора у неё нет", sorted(set(got["ana_tiles"]) & set(stays)), [])
        res.check("клиенту — can.clinic", got["ana_can"], True)
        res.check("закрытый список — директору и при выборе", closed(got["ana_boss_routes"]), {})
        res.ok("закрытый список обойдён", len(got["ana_boss_routes"]) >= 20, len(got["ana_boss_routes"]))
        res.check("врачу настройки клиники закрыты и при выборе", closed(got["med_clinic"]), {})
        res.check("врачу — can.clinic ложь", got["med_can"], False)
        res.check("регистратура сохранила часы", got["ana_hours_save"], [200, "ok_set"])
        res.check("…и услуги", got["ana_services_save"][0], 200)
        res.check("…и сроки склада", got["ana_stock_prefs"], [200, "ok_stock_prefs"])
        res.check("…и лабораторию", got["ana_lab_prefs"], [200, "ok_lab_prefs"])

        # летопись правки профиля (сохранения выше — без правки: часы и услуги как пришли)
        res.check("пересохранение часов и услуг без правки строк не дало", got["log_identity"], [])
        res.check("профиль без правки сохранён", got["ana_clinic_same"], [200, "ok_set"])
        res.check("пустой прайс принят", got["ana_tarife_empty"], [200, "ok_tarife"])
        res.check("…и тоже без строк", got["log_identity_more"], [])
        res.check("регистратура сохранила правки",
                  [got["ana_hours_edit"], got["ana_services_edit"], got["ana_clinic_edit"], got["ana_tarife_edit"]],
                  [[200, "ok_set"], [200], [200, "ok_set"], [200, "ok_tarife"]])
        res.check("директор — тоже", got["boss_clinic_edit"], [200, "ok_set"])
        ana_name, boss_name = "Ana Recepție", got["boss_name"]
        res.check("летопись: кто и что, «было — стало»", got["log_lines"], [
            [ana_name, "Program de lucru, Luni: 9:00–18:00, pauză 13:00–14:00 (înainte: 7:00–21:00)"],
            [ana_name, "Servicii: adăugat „Albire”, preț: „1200 MDL”, durată: 60 min"],
            [ana_name, "Servicii, „Igienizare”: preț: „1100 MDL” (înainte: „1000 MDL”)"],
            [ana_name, "Clinica, IDNO: „1003600012345” (înainte: necompletat)"],
            [ana_name, "Clinica, Adresa (RO): „str. Ștefan cel Mare 1” (înainte: „str. Test 1, Cahul”)"],
            [ana_name, "Servicii, „Tratament lung”: preț: „2100 MDL” (înainte: „2000 MDL”)"],
            [boss_name, "Clinica, Telefon: „+373 60 111 222” (înainte: „+373 60 000 000”)"],
        ])
        res.ok("строки — в «Activitate recentă»",
               {t for _a, t in got["log_lines"]} <= set(got["stats_feed"]), got["stats_feed"])
        res.check("массовая правка (импорт прайса) — одна строка-итог", got["log_bulk"], ["Servicii: adăugate: 9"])
        res.check("длинная строка — только какие поля", got["log_long"],
                  ["Servicii, „Consultație”: modificat denumire RU, preț, durată"])

        res.check("правка учётки выбор не стирает", got["kept_user_edit"], "receptie")
        res.check("смена своего PIN (новый ключ подписи) — тоже", got["kept_own_pin"], "receptie")
        for odd in ("toti", "medic"):
            res.check(f"«{odd}» в файле руками — регистратуре закрыто", got[f"odd_{odd}_ana"], no_api)
            res.check(f"«{odd}» в файле руками — врачу закрыто", got[f"odd_{odd}_med"], no_api)
            res.check(f"«{odd}» в файле — директор видит «Doar directorul»",
                      got[f"odd_{odd}_boss_value"], "director")
        res.check("директор вернул «Doar directorul»", got["boss_back"], [200, "ok_set"])
        res.check("право регистратуры ушло со следующего запроса", got["ana_after_back"], no_api)
        res.check("и плитки ушли", got["ana_tiles_back"], got["ana_tiles_default"])
        res.check("летопись называет каждый выбор",
                  [t for t in got["events_all"] if t.startswith("Setările clinicii")],
                  ["Setările clinicii le schimbă: Directorul și recepția",
                   "Setările clinicii le schimbă: Doar directorul"])

        # «Modificări în setări»
        res.check("регистратуре список правок закрыт и при «Directorul și recepția»", got["ana_changes"], no_api)
        res.check("врачу — тоже", got["med_changes"], no_api)
        res.check("…и после «Doar directorul»", got["ana_changes_back"], no_api)
        res.ok("пациент для чужих событий заведён", isinstance(got["seeded_pid"], int), got["seeded_pid"])
        ch = got["boss_changes"] or {}
        res.check("директор видит список за 90 дней, целиком", [ch.get("days"), ch.get("cut")], [90, False])
        rows = ch.get("rows") or []
        res.check("список: правки, выборы и люди, свежие первыми; 89 дней — в нём, 91 и 95 — нет; "
                  "визиты, оплаты, обновление, входы и строки фиш — мимо",
                  [[r.get("who"), r.get("text")] for r in rows],
                  [[boss_name, "Setările clinicii le schimbă: Doar directorul"],
                   [boss_name, f"Utilizator „{ana_name}”: PIN schimbat"]]
                  + [list(x) for x in reversed(got["log_lines"])]
                  + [[boss_name, "Setările clinicii le schimbă: Directorul și recepția"],
                     [boss_name, "Utilizator nou: „Dr. Activ Doi”, rol: Medic, medic: „Dr. Activ Doi”"],
                     [boss_name, f"Utilizator nou: „{ana_name}”, rol: Recepție"],
                     [ana_name, "Program de lucru, Marți: închis (înainte: 9:00–18:00)"]])
        res.check("время строки — по часам клиники", rows[-1].get("at") if rows else None, got["seeded_89_at"])
        from datetime import datetime

        def stamped(v) -> bool:
            try:
                datetime.strptime(v, "%d.%m.%Y %H:%M")
                return True
            except (TypeError, ValueError):
                return False

        res.ok("у каждой строки дата и время", rows and all(stamped(r.get("at")) for r in rows),
               [r.get("at") for r in rows])
        res.check("директор из сети список видит (в нём нет данных пациентов)",
                  got["boss_lan_changes"], len(rows))
        res.check("строк больше потолка — старые не показаны, и список это говорит",
                  got["boss_changes_cut"][:3],
                  [True, got["boss_changes_cut"][3], "Setările clinicii le schimbă: Doar directorul"])
    finally:
        _rmtree_settled(base)


_WORKERS = {"worker-lan-guard": _worker_lan_guard, "worker-update-rights": _worker_update_rights,
            "worker-clinic-rights": _worker_clinic_rights}

if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] in _WORKERS:
        _WORKERS[sys.argv[1]](sys.argv[2])
