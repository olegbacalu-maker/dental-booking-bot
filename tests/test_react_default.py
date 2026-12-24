# -*- coding: utf-8 -*-
"""Чистая установка открывается на React — контракт: реализованные экраны — React, остальные — серверные."""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import sys
import tempfile
from datetime import date, datetime, time, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))

from app import engine as eng  # noqa: E402
from app.core import auth  # noqa: E402
from harness import (BOT, TZ, Client, Clock, Reply, Result, Server,  # noqa: E402
                     clinic_today)

PIN = "43219876"
MOUNT = 'data-screen="'
# разделы, которых у новой клиники нет, пока сервер их не открыл: экран → куда уводит адрес
CLOSED = {"cereri": "/admin?msg=no_access", "settings_phones": "/admin/settings"}


def _fresh(dir_: pathlib.Path) -> None:
    """Папка так, как её застаёт ПЕРВЫЙ запуск у новой клиники: профиль настоящий, своя фикстура проверяла бы выдумку."""
    shutil.copy(BOT / "app" / "clinic_new.json", dir_ / "clinic.json")
    # Предусловия двух экранов: сеть живёт только у настольного издания,
    # безопасность — только там, где заведён `auth.json`. Без них они уводят
    # на хаб редиректом, и это не дефект (разбор — `scripts/mount_sweep.py`).
    (dir_ / "dental.env").write_text("TELEGRAM_TOKEN=\nADMIN_KEY=\n", encoding="utf-8")
    users = [{"id": "dir", "role": auth.ROLE_DIRECTOR, "name": "Director",
              **auth._secret_fields(PIN)}]
    (dir_ / "auth.json").write_text(
        json.dumps({"v": 2, "cookie_key": "fresh" * 12, "users": users}, indent=1),
        encoding="utf-8")


def _open_day(profile: pathlib.Path) -> date:
    """Ближайший рабочий день с сегодняшнего — по часам профиля сервера: engine прогона держит чужой профиль."""
    hours = json.loads(profile.read_text(encoding="utf-8")).get("hours", {})
    today = clinic_today()
    for i in range(7):
        d = today + timedelta(days=i)
        if hours.get(eng._DOW[d.weekday()]):
            return d
    raise ValueError(f"в {profile.name} нет ни одного рабочего дня")


def _day_off(profile: pathlib.Path) -> date | None:
    """Ближайший ВЫХОДНОЙ клиники, начиная с сегодняшнего, — по тому же
    правилу, что `_open_day` (пусто = выходной). Нет ни одного — None."""
    hours = json.loads(profile.read_text(encoding="utf-8")).get("hours", {})
    today = clinic_today()
    for i in range(7):
        d = today + timedelta(days=i)
        if not hours.get(eng._DOW[d.weekday()]):
            return d
    return None


def _ids(c: Client, day: str) -> tuple[dict, str]:
    """Номера для адресов экранов и код, которым журнал ответил на запись."""
    r = c.post_json("/api/schedule/appointments", {"date": day, "time": "09:00",
                                                  "doctor": "d1", "service": "consult",
                                                  "name": "Proba Noua", "phone": "069000077"})
    rows = json.loads(c.get("/api/patients?q=Proba").body)["data"]["rows"]
    pid = str(rows[0]["id"]) if rows else ""
    # визит — из фиши, а не из «сегодня» врача: день записи не обязательно сегодня, а ветка
    # «если не сегодня» исполнялась бы только по воскресеньям
    visits = (json.loads(c.get(f"/api/patients/{pid}").body)
              ["data"]["visits"]["history"] if pid else [])
    return ({"pid": pid, "dk": "d1",
             "appt_id": str(visits[0]["id"]) if visits else ""}, r.msg)


def _fill(path: str, ids: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: ids.get(m.group(1), ""), path)


def _wrong(screen: str, path: str, got) -> str:
    """Чем ответ экрана не тот, что положен новой клинике; пусто — тот."""
    if screen in CLOSED:
        said = (got.status, got.location)
        return "" if said == (303, CLOSED[screen]) else f"{screen}: раздел не закрыт, {said} на {path}"
    if got.status != 200:
        return f"{screen}: HTTP {got.status} на {path}"
    if f'{MOUNT}{screen}"' not in got.body:
        m = re.search(r'data-screen="([^"]+)"', got.body)
        return f"{screen}: отдана поверхность {m.group(1) if m else 'старая страница'}"
    return ""


def suite_fresh(res: Result) -> None:
    """Новая клиника видит React везде, где он реализован."""
    import parity_audit
    import screen_map

    # экраны — разбором кода, не списком руками: новый экран иначе молча не проверялся бы
    rows = [r for r in parity_audit.audit() if r["path"]]
    res.ok("аудит дал экраны", len(rows) >= 20,
           f"экранов {len(rows)} — список пуст, проверки ниже ничего не значат")
    res.check("закрытые разделы — среди экранов аудита", set(CLOSED) - {r["screen"] for r in rows}, set())
    # `tests/mutate.py` ломает только правила раскладки, поэтому открывшийся раздел подставляется здесь
    fake = {s: [Reply(200, "", f'{MOUNT}{s}"'), Reply(303, "/admin/login", "")] for s in CLOSED}
    res.check("открывшийся или ушедший не туда раздел — красно",
              [s for s, answers in fake.items() for a in answers if not _wrong(s, "", a)], [])

    with tempfile.TemporaryDirectory(prefix="dp_fresh_") as td:
        dir_ = pathlib.Path(td)
        _fresh(dir_)
        day = _open_day(dir_ / "clinic.json").isoformat()
        with Server(dir_=dir_,
                    env={"DENTART_ENV_FILE": str(dir_ / "dental.env")}) as s:
            c = Client(s.url).login(PIN)
            res.check("вход ПИНом состоялся", c.get("/admin").status, 200)
            ids, booked = _ids(c, day)
            # предусловие — своей проверкой: без номеров экраны ниже ответят 404 и покраснеют
            # не по той причине, а обратная половина молча проверит меньше страниц
            res.ok("пациент и визит для адресов с номером заведены",
                   bool(ids["pid"] and ids["appt_id"]),
                   f"запись на {day} 09:00 ответила {booked!r}")

            bad = [w for r in rows if (w := _wrong(r["screen"], p := _fill(r["path"], ids), c.get(p)))]
            res.ok(f"{len(rows) - len(CLOSED)} поверхностей — React, закрытые разделы ({len(CLOSED)}) уводят, куда положено",
                   not bad, "; ".join(bad[:6]))

            # обратная половина, без которой первая ничего не стоит: экрана нет в React — страница
            # серверная; печатные и аварийные обязаны открываться без бандла
            react_paths = {r["path"] for r in rows}
            checked, wrong = 0, []
            for route in screen_map.routes()[0]:
                if (route["method"] != "GET" or route["kind"] != "HTML"
                        or route["path"] in react_paths):
                    continue
                path = _fill(route["path"], ids)
                if "{" in path or not path.startswith("/admin"):
                    continue
                got = c.get(path)
                if got.status != 200:
                    continue        # 303/404 — своё предусловие, не наш вопрос
                checked += 1
                if MOUNT in got.body:
                    wrong.append(route["path"])
            res.ok("серверные страницы проверены", checked >= 5,
                   f"проверено {checked} — обход ничего не нашёл")
            res.ok("нереализованные экраны остались серверными", not wrong,
                   "узел React там, где экрана нет: " + ", ".join(wrong))


def suite_fresh_day_off(res: Result) -> None:
    """`suite_fresh` целиком — в выходной новой клиники под поддельными часами: иначе ветка выходного шла бы раз в неделю."""
    day = _day_off(BOT / "app" / "clinic_new.json")
    if not res.ok("у новой клиники есть выходной", day is not None,
                  "в clinic_new.json все семь дней рабочие: ветки выходного у "
                  "новой клиники нет, и набор проверял бы будний день дважды"):
        return
    sub = Result()
    try:
        with Clock(datetime.combine(day, time(10, 0), tzinfo=TZ)):
            suite_fresh(sub)
    finally:
        # итог прогона печатает метки без имени набора: без приставки краснота читалась бы будничной
        res.passed += [f"выходной: {label}" for label in sub.passed]
        res.failed += [(f"выходной: {label}", why) for label, why in sub.failed]
