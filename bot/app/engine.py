"""Профиль клиники и правила расписания: врачи, услуги, часы работы, рабочие окна и свободные старты."""
from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import shutil
import unicodedata
import zlib
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import db, paths
from .version import APP_VERSION  # noqa: F401 — вызывающие читают eng.APP_VERSION

TZ = ZoneInfo("Europe/Chisinau")

log = logging.getLogger("engine")


def _load_config() -> dict:
    """Профиль клиники: $CLINIC_CONFIG, его .bak, вшитая демо; битый без .bak — CONFIG_BROKEN (data-layer.md)."""
    global CONFIG_BROKEN
    candidates = []
    env_path = os.environ.get("CLINIC_CONFIG")
    if env_path:
        candidates.append(env_path)
        candidates.append(env_path + ".bak")
    broken: list[str] = []
    for i, p in enumerate(candidates):
        try:
            with open(p, encoding="utf-8") as f:
                cfg = json.load(f)
            if i:
                log.warning("clinic config: взят запасной кандидат %s "
                            "(предыдущие нечитаемы)", p)
            return cfg
        except FileNotFoundError:
            continue
        # UnicodeDecodeError — не экзотика: Блокнот сохраняет в ANSI одним кликом, и без него
        # битый файл ронял бы импорт engine — ни .bak, ни экрана CONFIG_BROKEN
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
            log.warning("clinic config: %s не читается (%r) — пробую дальше", p, e)
            broken.append(f"{p}: {e}")
    if broken:
        CONFIG_BROKEN = "; ".join(broken)
        log.error("clinic config: профиль клиники не читается, запасного нет — "
                  "журнал поднимется экраном ошибки, не демо-клиникой (%s)",
                  CONFIG_BROKEN)
    demo = str(paths.resource("clinic.json"))
    try:
        with open(demo, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        raise RuntimeError(f"clinic config not found/invalid: "
                           f"{', '.join([*candidates, demo])} ({e!r})") from e


# все производные конфига заполняет apply_config() — hot-reload без рестарта
CONFIG: dict = {}
# растёт с каждой записью профиля: копия для телефона узнаёт по нему, что карточки пора собрать заново
CLINIC_REV = 0
CLINIC_NAME = ""
CLINIC_PHONE = ""
# Юрлицо подписываемых бумаг (acord 195, шапка 043/e, acord informat); пусто — на листах
# вывесочное имя и жёлтый пропуск под IDNO.
CLINIC_LEGAL = ""      # «Denumirea juridică» (SRL …); пусто = как CLINIC_NAME
CLINIC_IDNO = ""       # 13 цифр или пусто
# Профиль клиники не прочитался, и запасной .bak тоже ('' = конфиг живой).
# Ставит _load_config при старте; main.py по этому флагу НЕ открывает базу и
# поднимает экран ошибки вместо журнала — работать на вшитой демо-клинике
# поверх настоящей картотеки нельзя (чужие врачи, чужой прайс).
CONFIG_BROKEN = ""
# DOCTORS = ВСЕ врачи (в т.ч. выключенные) — чтобы история и журнал показывали
# имя; ACTIVE_DOCTORS = те, кого предлагают формы записи.
DOCTORS: dict[str, str] = {}
ACTIVE_DOCTORS: dict[str, str] = {}
DOCTOR_SPEC: dict[str, str] = {}
DOCTOR_META: dict[str, dict] = {}   # color / phone / room / email / photo / status / active
# activ / concediu (вернётся) / arhivat (ушёл; только без будущих записей); `active` — производное, проверки
# живут на нём. Ни одно состояние не прячет записи: колонка врача держится в дне, где у него есть приёмы.
DOCTOR_STATES = ("activ", "concediu", "arhivat")
# id → имя: справочник `rooms` плюс строка `room` врача без списка (его единственный кабинет)
ROOMS: dict[str, str] = {}
# Кабинеты врача по порядку; первый — по умолчанию.
DOCTOR_ROOMS: dict[str, tuple[str, ...]] = {}
ROOMS_MAX = 3
# Врачи с галочкой «Programări paralele»: у них в колонке узкая дорожка Control
# (`db.CONTROL_LANE`). Нет поля `parallel` в clinic.json — выкл.
DOCTOR_PARALLEL: set[str] = set()
# Длительность, которую окно записи предлагает в дорожке Control.
CONTROL_DUR = 15
# docs = кто выполняет услугу (нет ключа = все)
SERVICES: dict[str, dict] = {}
SERVICE_PRICE: dict[str, int] = {}          # подпись (ro/ru) → средняя цена
SERVICE_PRICE_BY_ID: dict[str, int] = {}    # id услуги → средняя цена
SERVICE_COLOR: dict[str, str] = {}          # id услуги → цвет из конфига
URGENT_LABELS: set[str] = set()
# Шаблоны плана лечения клиники (`clinic.json › plan_templates`) по порядку
# файла: `{id, name, note, rows: [{procedure, service_id, tooth, price}]}`.
# `service_id` пуст у строки свободным текстом, `price` None — цена из прайса
# на день вставки. Данных пациента в шаблоне нет. Правила — `core/plan_tpl`.
PLAN_TEMPLATES: list[dict] = []
# Где показывается услуга (`clinic.json › services[].where`): места
# перечислением. Ключа нет — оба места, так читается любой профиль до прайса.
# Незнакомое значение на диске тоже «оба»: файл правят руками, и опечатка не
# должна прятать услугу ни из журнала, ни из плана.
WHERE_AGENDA = "agenda"
WHERE_PLAN = "plan"
SERVICE_WHERE = (WHERE_AGENDA, WHERE_PLAN)
# Категории прайса (`clinic.json › service_cats`) по порядку файла: `{id, name}`.
# Один уровень; у услуги — ключ `cat`, нет ключа или незнакомый id — «Fără categorie».
SERVICE_CATS: list[dict] = []


def doctor_state(d: dict) -> str:
    """Состояние врача из записи конфига. Старые конфиги знают только
    active=true/false: выключенный превращается в «concediu» — обратимое
    состояние, архивацию админ выбирает осознанно."""
    st = str(d.get("status") or "").strip().lower()
    if st in DOCTOR_STATES:
        return st
    return "activ" if d.get("active", True) else "concediu"


def allowed_doc_items(svc_key: str) -> list[tuple[str, str]]:
    keys = SERVICES.get(svc_key, {}).get("docs") or list(ACTIVE_DOCTORS)
    return [(k, ACTIVE_DOCTORS[k]) for k in keys if k in ACTIVE_DOCTORS]


def service_where(sid: str) -> str:
    """Место услуги: `WHERE_AGENDA`, `WHERE_PLAN` или "" — оба места."""
    return (SERVICES.get(sid) or {}).get("where", "")


def in_agenda(sid: str) -> bool:
    """Показывается ли услуга в агенде: окно записи, смена процедуры визита,
    Google, услуги врача, Rechemări. Незнакомая услуга — нет."""
    return sid in SERVICES and service_where(sid) in ("", WHERE_AGENDA)


def in_plan(sid: str) -> bool:
    """Показывается ли услуга в прайсе плана лечения. Незнакомая — нет."""
    return sid in SERVICES and service_where(sid) in ("", WHERE_PLAN)


def service_cat(sid: str) -> str:
    """Категория услуги — id из `SERVICE_CATS` или "" («Fără categorie»)."""
    return (SERVICES.get(sid) or {}).get("cat", "")


def _read_service_cats(cfg: dict) -> None:
    """Категории прайса в один вид; чтение терпеливое, как у шаблонов плана:
    кривая запись пропускается с записью в лог, старт не падает."""
    SERVICE_CATS.clear()
    raw = cfg.get("service_cats")
    if raw is None:
        return
    if not isinstance(raw, list):
        log.warning("clinic config: service_cats не список — категорий нет")
        return
    seen: set[str] = set()
    for c in raw:
        cid = str(c.get("id") or "") if isinstance(c, dict) else ""
        name = str(c.get("name") or "").strip() if isinstance(c, dict) else ""
        if not cid or not name or cid in seen:
            log.warning("clinic config: запись service_cats пропущена (%r)", c)
            continue
        seen.add(cid)
        SERVICE_CATS.append({"id": cid, "name": name})


# пробел, неразрывный пробел или точка между цифрами перед ровно тремя цифрами —
# разделитель тысяч («1 200», «9.000»), а не граница двух чисел
THOUSANDS = re.compile(r"(?<=\d)[ \u00a0\u202f.](?=\d{3}(?!\d))")
# не деньги: пояснение в скобках, копейки, длительность, проценты
_NOT_PRICE = re.compile(r"\([^)]*\)|(?<=\d)[.,]\d{1,2}(?!\d)|\d+\s*(?:%|(?:min|minute|ore|oră|ora|h|zile|luni|ani)\b)",
                        re.IGNORECASE)


def _price_avg(price) -> int:
    """Средняя цена услуги в MDL из строки прайса ('1200–1800 MDL' → 1500)."""
    if isinstance(price, dict):
        price = price.get("ro", "")
    nums = [int(n) for n in re.findall(r"\d+", _NOT_PRICE.sub(" ", THOUSANDS.sub("", str(price))))]
    return int(sum(nums) / len(nums)) if nums else 0


RO_DOW = ["Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du"]


def room_key(name: str) -> str:
    """Ключ считается из имени — тем же правилом и для строки `room`, прочитанной на лету."""
    flat = unicodedata.normalize("NFKD", str(name or "")).casefold()
    slug = re.sub(r"[^a-z0-9]+", "-", flat).strip("-")
    if not slug:
        text = str(name or "").strip()
        slug = f"x{zlib.crc32(text.encode('utf-8')):08x}" if text else ""
    return f"r-{slug}" if slug else ""


def _read_rooms(cfg: dict) -> None:
    ROOMS.clear()
    DOCTOR_ROOMS.clear()
    DOCTOR_PARALLEL.clear()
    for r in cfg.get("rooms") or []:
        rid, name = str(r.get("id") or ""), str(r.get("name") or "").strip()
        if rid and name:
            ROOMS[rid] = name
    for d in cfg["doctors"]:
        if isinstance(d.get("rooms"), list):
            own = [str(x) for x in d["rooms"] if str(x) in ROOMS]
        else:
            name = str(d.get("room") or "").strip()
            rid = room_key(name)
            if rid:
                ROOMS.setdefault(rid, name)
            own = [rid] if rid else []
        DOCTOR_ROOMS[d["id"]] = tuple(dict.fromkeys(own))[:ROOMS_MAX]
        if d.get("parallel") is True:
            DOCTOR_PARALLEL.add(d["id"])


def doctor_rooms(dk: str | None) -> tuple[str, ...]:
    return DOCTOR_ROOMS.get(dk or "", ())


def doctor_parallel(dk: str | None) -> bool:
    return (dk or "") in DOCTOR_PARALLEL


def room_allowed(dk: str | None, rid: str) -> bool:
    """Кабинет, который окно может прислать для этого врача: свой или его дорожка Control."""
    return rid in doctor_rooms(dk) or (rid == db.CONTROL_LANE and doctor_parallel(dk))


def doctor_lanes(dk: str | None, rows: list | None = None) -> tuple[str, ...]:
    """Дорожки колонки на канве: кабинеты врача и последней — Control. У врача без
    кабинетов основная дорожка — «». Control рисуется и без галочки, если в ней
    стоят записи этого дня: данные не прячутся молча."""
    own = doctor_rooms(dk)
    ctl = doctor_parallel(dk) or any(
        r.get("room_id") == db.CONTROL_LANE and r.get("source") != "note"
        for r in rows or ())
    if not ctl:
        return own
    return (own or ("",)) + (db.CONTROL_LANE,)


def room_name(rid: str | None) -> str:
    if rid == db.CONTROL_LANE:
        return db.CONTROL_NAME
    return ROOMS.get(rid or "", "")


def room_list(dk: str | None) -> list[dict]:
    return [{"id": rid, "name": ROOMS[rid]} for rid in doctor_rooms(dk)]


def lane_list(dk: str | None, rows: list | None = None) -> list[dict]:
    """Дорожки колонки для браузера: кабинеты и Control (`control: true`). У врача без
    кабинетов, но с Control основная дорожка — `id ""` с именем `db.MAIN_NAME`."""
    lanes = doctor_lanes(dk, rows)
    if db.CONTROL_LANE not in lanes:
        return room_list(dk)
    return [{"id": rid, "name": room_name(rid) or db.MAIN_NAME,
             **({"control": True} if rid == db.CONTROL_LANE else {})}
            for rid in lanes]


def room_plan(dk: str | None) -> dict:
    """Кабинеты для проверки занятости: `db` профиля не читает, их приносит вызывающий.
    `own_now` / `control_now` — кабинеты и галочка Control, прочитанные в момент вызова:
    `db._pick_room` берёт их под замком брони."""
    return {"own": doctor_rooms(dk), "names": dict(ROOMS),
            "by_doctor": dict(DOCTOR_ROOMS), "own_now": lambda: doctor_rooms(dk),
            "control_now": lambda: doctor_parallel(dk)}


def appt_room(r) -> str:
    """Кабинет, который запись занимает сейчас; то же правило у `db._lane` — менять парой."""
    own = doctor_rooms(r.get("doctor_id"))
    rid = r.get("room_id") or ""
    if rid == db.CONTROL_LANE:
        return rid
    return rid if rid in own else (own[0] if own else "")


def _read_plan_templates(cfg: dict) -> None:
    """Шаблоны плана из профиля в один вид. Файл правят и руками, поэтому
    чтение терпеливое: кривая запись или строка пропускается с записью в лог,
    а не роняет старт программы. Строгая проверка — у записи, `core/plan_tpl`."""
    PLAN_TEMPLATES.clear()
    raw = cfg.get("plan_templates")
    if raw is None:
        return
    if not isinstance(raw, list):
        log.warning("clinic config: plan_templates не список — шаблонов плана нет")
        return
    seen: set[str] = set()
    for t in raw:
        tid = str(t.get("id") or "") if isinstance(t, dict) else ""
        name = str(t.get("name") or "").strip() if isinstance(t, dict) else ""
        if not tid or not name or tid in seen or not isinstance(t.get("rows"), list):
            log.warning("clinic config: запись plan_templates пропущена (%r)", t)
            continue
        rows = []
        for r in t["rows"]:
            proc = str(r.get("procedure") or "").strip() if isinstance(r, dict) else ""
            if not proc:
                log.warning("clinic config: строка шаблона %s пропущена (%r)", tid, r)
                continue
            price = r.get("price")
            rows.append({"procedure": proc, "service_id": str(r.get("service_id") or ""),
                         "tooth": bool(r.get("tooth", True)),
                         "price": price if type(price) is int and price >= 0 else None})
        seen.add(tid)
        PLAN_TEMPLATES.append({"id": tid, "name": name,
                               "note": str(t.get("note") or "").strip(), "rows": rows})


def apply_config(cfg: dict) -> None:
    """Применяет конфиг клиники на лету: справочники и цены."""
    global CONFIG, CLINIC_NAME, CLINIC_PHONE, CLINIC_LEGAL, CLINIC_IDNO
    CONFIG = cfg
    CLINIC_NAME = cfg["name"]
    CLINIC_PHONE = cfg["phone"]
    CLINIC_LEGAL = str(cfg.get("legal_name") or "").strip() or CLINIC_NAME
    CLINIC_IDNO = str(cfg.get("idno") or "").strip()
    DOCTORS.clear()
    ACTIVE_DOCTORS.clear()
    DOCTOR_SPEC.clear()
    DOCTOR_META.clear()
    _read_rooms(cfg)
    for d in cfg["doctors"]:
        DOCTORS[d["id"]] = d["name"]
        DOCTOR_SPEC[d["id"]] = d.get("spec", "")
        first = doctor_rooms(d["id"])[:1]
        DOCTOR_META[d["id"]] = {"color": d.get("color", ""), "phone": d.get("phone", ""),
                                "room": ROOMS[first[0]] if first else "",
                                "email": d.get("email", ""),
                                "photo": d.get("photo", ""),
                                "status": doctor_state(d),
                                "active": doctor_state(d) == "activ",
                                "work_from": d.get("work_from"),
                                "work_to": d.get("work_to")}
        if doctor_state(d) == "activ":
            ACTIVE_DOCTORS[d["id"]] = d["name"]
    SERVICES.clear()
    SERVICE_PRICE.clear()
    SERVICE_PRICE_BY_ID.clear()
    SERVICE_COLOR.clear()
    URGENT_LABELS.clear()
    _read_service_cats(cfg)
    cats = {c["id"] for c in SERVICE_CATS}
    for svc in cfg["services"]:
        entry = {"ro": svc["ro"], "ru": svc["ru"]}
        if svc.get("urgent"):
            entry["urgent"] = True
            URGENT_LABELS.add(svc["ro"])
            URGENT_LABELS.add(svc["ru"])
        if svc.get("docs"):
            entry["docs"] = svc["docs"]
        if svc.get("color"):
            entry["color"] = svc["color"]
            SERVICE_COLOR[svc["id"]] = svc["color"]
        if svc.get("duration"):
            entry["duration"] = svc["duration"]
        # «Rechemări»: срок отзыва {months, since} — читает core/recall
        if isinstance(svc.get("recall"), dict) and svc["recall"].get("months"):
            entry["recall"] = dict(svc["recall"])
        # шаблон дневника визита — читает core/visit_tpl
        if isinstance(svc.get("tpl"), dict) and svc["tpl"]:
            entry["tpl"] = dict(svc["tpl"])
        if svc.get("where") in SERVICE_WHERE:
            entry["where"] = svc["where"]
        if svc.get("cat") in cats:
            entry["cat"] = svc["cat"]
        SERVICES[svc["id"]] = entry
        avg = _price_avg(svc.get("price", ""))
        SERVICE_PRICE[svc["ro"]] = avg
        SERVICE_PRICE[svc["ru"]] = avg
        SERVICE_PRICE_BY_ID[svc["id"]] = avg
    _read_plan_templates(cfg)


def config_path() -> pathlib.Path:
    """Путь профиля клиники, а с ним её папки (логотип рядом); второй вычислитель этого пути запрещён."""
    if env_path := os.environ.get("CLINIC_CONFIG"):
        return pathlib.Path(env_path)
    # не resource() и не «рядом с exe»: распаковка exe временная, а Program Files — только чтение
    if (root := paths.data_root()) is not None:
        return root / "clinic.json"
    raise RuntimeError(
        "Не задано, где лежит профиль клиники: нет ни $CLINIC_CONFIG, "
        "ни $DENTART_DATA_DIR. Их выставляет лаунчер (bot/desktop.py); "
        "прогон и песочница задают $CLINIC_CONFIG сами.")


def save_config(cfg: dict) -> str | None:
    """Пишет профиль атомарно (tmp + os.replace, прежний — в .bak) и применяет на лету; текст ошибки или None."""
    global CLINIC_REV
    p = config_path()
    path = str(p)
    tmp = p.with_name(p.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())     # без этого замена может опередить данные
        # .bak — только попытка: копия наследует read-only главного файла и иначе
        # навсегда блокировала бы сохранение
        if p.exists():
            try:
                shutil.copy2(p, p.with_name(p.name + ".bak"))
            except OSError as e:
                log.warning("clinic config: копия .bak не сделана (%r)", e)
        os.replace(tmp, p)           # атомарно: старый файл живёт до последнего
    except OSError as e:
        pathlib.Path(tmp).unlink(missing_ok=True)
        return f"nu pot scrie {path}: {e}"
    # карточки телефона собираются в другом потоке: сборка, попавшая на смену профиля, видит разное число
    CLINIC_REV += 1
    try:
        apply_config(cfg)
    finally:
        CLINIC_REV += 1     # осталось бы нечётным — копия ждала бы конца правки вечно
    return None


apply_config(_load_config())


def day_label(d: date) -> str:
    dow = RO_DOW[d.weekday()]
    return f"{dow} {d.strftime('%d.%m')}"


_DOW = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def hours_for(d: date) -> tuple | None:
    """Рабочие часы дня из конфига; None = выходной.
    Формат: [от, до] или [от, до, пауза_от, пауза_до] (обед)."""
    h = CONFIG.get("hours", {}).get(_DOW[d.weekday()])
    return tuple(int(x) for x in h) if h else None


def day_slots(d: date) -> list[datetime]:
    h = hours_for(d)
    if not h:
        return []
    hours = list(range(h[0], h[1]))
    if len(h) >= 4:  # обеденный перерыв выпадает из сетки
        hours = [x for x in hours if not (h[2] <= x < h[3])]
    return [datetime(d.year, d.month, d.day, hour, 0, tzinfo=TZ) for hour in hours]


# ---------- длительности и интервалы ----------

# Свободные часы предлагаются реже шага старта: список с шагом 5 втрое длиннее.
START_STEP = 5
OFFER_STEP = 15

# Сколько дней вперёд искать приём: одно число на «Primul loc liber» и день окна записи.
FREE_DAYS = 10

# Потолок не больше окна `pad`, в котором `db/slots.py` ищет соседей: визит
# длиннее окна проверка занятости не увидит.
DUR_STEP = 5
DUR_MAX = 240

# Быстрые значения выбора; допустимость решает `dur_ok`, а не этот список.
DURATIONS = (5, 10, 15, 20, 30, 45, 60, 90, 120)


def start_ok(dt: datetime) -> bool:
    return dt.minute % START_STEP == 0 and dt.second == 0


def dur_ok(minutes: int) -> bool:
    return DUR_STEP <= minutes <= DUR_MAX and minutes % DUR_STEP == 0


def offer_step(duration: int) -> int:
    return START_STEP if duration < OFFER_STEP else OFFER_STEP


def svc_duration(svc_key: str) -> int:
    """Длительность услуги в минутах (из конфига, дефолт 60)."""
    try:
        return max(DUR_STEP, min(DUR_MAX, int(SERVICES.get(svc_key, {}).get("duration", 60))))
    except (TypeError, ValueError):
        return 60


def doctor_bounds(dk: str, d: date) -> tuple[int, int, int, int] | None:
    """Рабочее окно врача в часах: часы клиники, суженные его work_from/work_to.
    None = день закрыт (для клиники или для врача окно пустое)."""
    h = hours_for(d)
    if not h:
        return None
    f, to = int(h[0]), int(h[1])
    bf, bt = (int(h[2]), int(h[3])) if len(h) >= 4 else (to, to)
    meta = DOCTOR_META.get(dk, {})
    wf, wt = meta.get("work_from"), meta.get("work_to")
    if wf is not None:
        f = max(f, int(wf))
    if wt is not None:
        to = min(to, int(wt))
    if f >= to:
        return None
    return f, to, bf, bt


def doctor_hours(dk: str, d: date) -> set[int]:
    """Часы приёма врача в день — один ответ для всех экранов дня: окно клиники, суженное его часами, минус обед."""
    # выключенному — пусто (запись ответит bad_off, «+» был бы тупиком); не в doctor_bounds:
    # там он выпал бы и из ёмкости (work_minutes), а его прошлые визиты ещё в статистике
    if not DOCTOR_META.get(dk, {}).get("active", True):
        return set()
    b = doctor_bounds(dk, d)
    if not b:
        return set()
    f, to, bf, bt = b
    return {h for h in range(f, to) if not (bf <= h < bt)}


def _windows(dk: str, d: date) -> list[tuple[datetime, datetime]]:
    """Непрерывные рабочие интервалы врача за день (обед разрезает)."""
    b = doctor_bounds(dk, d)
    if not b:
        return []
    f, to, bf, bt = b

    def _dt(hour: int) -> datetime:
        return datetime(d.year, d.month, d.day, hour, 0, tzinfo=TZ)

    if bf < bt and f < bt and bf < to:  # обед пересекает окно врача
        out = []
        if f < bf:
            out.append((_dt(f), _dt(min(bf, to))))
        if max(bt, f) < to:
            out.append((_dt(max(bt, f)), _dt(to)))
        return out
    return [(_dt(f), _dt(to))]


ORAR_DAYS = 120         # на сколько дней вперёд телефону называют исключения из недели


def orar_view(today: date) -> dict[str, dict]:
    """Часы врачей для телефона, минуты дня: `s` — семь дней с понедельника, `ex` — даты, где окна другие."""
    out = {}
    for dk in DOCTORS:
        days = {}
        for n in range(ORAR_DAYS):
            d = today + timedelta(days=n)
            # выключенному врачу записать нельзя — как в `doctor_hours`
            on = DOCTOR_META[dk]["active"]
            days[d] = [[a.hour * 60 + a.minute, b.hour * 60 + b.minute] for a, b in (_windows(dk, d) if on else ())]
        week = []
        for wd in range(7):
            same = [w for d, w in days.items() if d.weekday() == wd]
            week.append(max(same, key=same.count))
        ex = {d.isoformat(): w for d, w in days.items() if w != week[d.weekday()]}
        out[dk] = {"s": week, **({"ex": ex} if ex else {})}
    return out


def locale_view() -> dict[str, str]:
    """Страна клиники — одно место в коде."""
    return {"tara": "MD", "valuta": "MDL", "prefix": "373", "fus": TZ.key}


def _overlaps(start: datetime, dur: int,
              busy: list[tuple[datetime, int]]) -> bool:
    end = start + timedelta(minutes=dur)
    for b_start, b_dur in busy:
        if b_start < end and start < b_start + timedelta(minutes=b_dur):
            return True
    return False


def fits_clinic(start: datetime, duration: int) -> bool:
    """Интервал целиком внутри рабочего окна КЛИНИКИ (обед разрезает)."""
    h = hours_for(start.date())
    if not h:
        return False
    d0 = start.date()
    f, to = int(h[0]), int(h[1])
    bf, bt = (int(h[2]), int(h[3])) if len(h) >= 4 else (to, to)

    def _dt(hour: int) -> datetime:
        return datetime(d0.year, d0.month, d0.day, hour, 0, tzinfo=TZ)

    # разрез тем же условием, что в _windows: обед впритык к открытию или закрытию (f == bf, bt == to)
    # строгое условие схлопывало в одно окно, и запись в перерыв принималась
    if bf < bt and f < bt and bf < to:
        wins = []
        if f < bf:
            wins.append((_dt(f), _dt(min(bf, to))))
        if max(bt, f) < to:
            wins.append((_dt(max(bt, f)), _dt(to)))
    else:
        wins = [(_dt(f), _dt(to))]
    end = start + timedelta(minutes=duration)
    return any(w_s <= start and end <= w_e for w_s, w_e in wins)


def fits_doctor(dk: str, start: datetime, duration: int) -> bool:
    """Интервал целиком внутри рабочего окна ВРАЧА — те самые окна (_windows),
    из которых free_starts предлагает слоты: часы клиники, суженные его
    work_from/work_to, обед разрезает. Занятость сюда не входит — её атомарно
    перепроверяет db при вставке."""
    end = start + timedelta(minutes=duration)
    return any(w_s <= start and end <= w_e
               for w_s, w_e in _windows(dk, start.date()))


def work_minutes(dk: str, d: date) -> int:
    """Рабочие минуты врача за день (для ёмкости в статистике)."""
    return sum(int((e - s).total_seconds()) // 60 for s, e in _windows(dk, d))


def busy_minutes(rows) -> int:
    """Занятые минуты записей — пара к `work_minutes` у каждой загрузки (шапка колонки,
    день, карточка врача, «Statistici»): одно правило, иначе проценты разойдутся.
    Запись в дорожке Control (параллельный короткий приём) кресла не занимает:
    100 % значит «основная колонка полна»."""
    return sum(int(r.get("duration_min") or 60) for r in rows
               if r.get("room_id") != db.CONTROL_LANE)


def day_load(rows, days, dks) -> tuple[int, int]:
    """(занятые, рабочие) минуты врачей `dks` за дни. Записи остальных не в счёт: их минут нет и в ёмкости."""
    rows = list(rows)
    busy = cap = 0
    for dk in dks:
        busy += busy_minutes(r for r in rows if r.get("doctor_id") == dk
                             or (not r.get("doctor_id") and r["doctor"] == DOCTORS.get(dk)))
        cap += sum(work_minutes(dk, d) for d in days)
    return busy, cap


def is_past(dt: datetime) -> bool:
    """Старт уже прошёл. Одна граница на всех: free_starts предлагает только
    t > now, и всё, что принимает выбранный час, обязано отказывать по тому же
    правилу — иначе форма показывает будущее, а POST принимает прошлое."""
    return dt <= datetime.now(TZ)


def is_past_day(d: date) -> bool:
    """День закрыт — граница предупреждения; запрет — мгновенный is_past (schedule.md)."""
    return d < datetime.now(TZ).date()


def open_day(dk: str) -> date:
    """День, с которого записывают к врачу: ближайший, где есть ещё не начавшийся час приёма; не нашёлся — сегодня."""
    today = datetime.now(TZ).date()
    for i in range(FREE_DAYS):
        d = today + timedelta(days=i)
        if any(not is_past(datetime(d.year, d.month, d.day, h, tzinfo=TZ)) for h in doctor_hours(dk, d)):
            return d
    return today


# Сколько минут визита обязано лежать в рабочем окне при переносе: клиника
# принимает и внахлёст с закрытием, такой визит должен остаться переносимым.
MOVE_FIT = 30


def place_refusal(dk: str, start: datetime, minutes: int, *,
                  moving: bool = False) -> str:
    """Можно ли поставить визит врачу: код отказа из `MSG_BANNER` или "". Занятость и
    длительность сюда не входят; `moving` — визит уже стоит (в окне — первые `MOVE_FIT` минут)."""
    if dk not in DOCTORS:
        return "bad"
    if not DOCTOR_META.get(dk, {}).get("active", True):
        return "bad_off"
    if not start_ok(start):
        return "bad_time"
    need = min(minutes, MOVE_FIT) if moving else minutes
    if not fits_clinic(start, need):
        return "outside"
    if (moving or not is_past(start)) and not fits_doctor(dk, start, need):
        return "outside_doc"
    return ""


def _free_in(doc_key: str, d: date, duration: int, lanes: list[list], now: datetime) -> list[datetime]:
    """Старты дня, свободные хоть в одной из дорожек `lanes`."""
    free: set[datetime] = set()
    step = timedelta(minutes=offer_step(duration))
    for w_start, w_end in _windows(doc_key, d):
        t_cur = w_start
        while t_cur + timedelta(minutes=duration) <= w_end:
            if t_cur > now and any(not _overlaps(t_cur, duration, busy)
                                   for busy in lanes):
                free.add(t_cur)
            t_cur += step
    return sorted(free)


async def free_days(doc_key: str, d: date, days: int, duration: int, whole: bool = False) -> dict[date, list[datetime]]:
    """Свободные старты врача по дням, начиная с `d`; занятое — одной выборкой на все дни."""
    start = datetime(d.year, d.month, d.day, tzinfo=TZ)
    lanes = await db.busy_lanes(doc_key, DOCTORS.get(doc_key, ""), start, start + timedelta(days=days),
                                doctor_rooms(doc_key), whole=whole)
    now = datetime.now(TZ)
    return {day: _free_in(doc_key, day, duration, lanes, now) for day in (d + timedelta(days=i) for i in range(days))}


async def free_starts(doc_key: str, d: date, duration: int, whole: bool = False) -> list[datetime]:
    """Свободные старты дня; `whole` — врач свободен целиком: во всех кабинетах и в Control."""
    return (await free_days(doc_key, d, 1, duration, whole))[d]


HOLD_OFFERS = 3


async def hold_starts(doc_key: str, start: datetime, duration: int) -> list[datetime]:
    """Часы взамен занятого: сперва тот же день по близости к `start`, потом следующие по порядку."""
    days = await free_days(doc_key, start.date(), FREE_DAYS, duration, whole=True)
    near = sorted(days.pop(start.date()), key=lambda t: (abs(t - start), t))
    return [*near, *(t for free in days.values() for t in free)][:HOLD_OFFERS]


BUSY_GAP = 10       # просвет короче стольких минут на снимке занят


def day_units(doc_key: str, d: date, busy: list[tuple[datetime, int]]) -> list | int:
    """День врача отрезками по `START_STEP` от полуночи: [приёмные часы, занятое] парами, 0 — не работает; занятое слито."""
    wins = _windows(doc_key, d)
    if not wins:
        return 0
    zero = datetime(d.year, d.month, d.day)

    def minute(t: datetime) -> int:
        return int((t.astimezone(TZ).replace(tzinfo=None) - zero).total_seconds()) // 60

    work = [x for w in wins for x in (minute(w[0]) // START_STEP, minute(w[1]) // START_STEP)]
    out: list[int] = []
    for t, dur in sorted(busy):
        a, b = max(minute(t) // START_STEP, work[0]), min(-(-(minute(t) + dur) // START_STEP), work[-1])
        if a >= b:
            continue
        if out and (a - out[-1]) * START_STEP < BUSY_GAP:
            out[-1] = max(out[-1], b)
        else:
            out += [a, b]
    return [work, out]


def build_seed_rows() -> list[tuple]:
    """Демо-наполнение журнала на первый рабочий день (только при пустой БД)."""
    if not CONFIG.get("seed_demo"):
        return []
    d = datetime.now(TZ).date() + timedelta(days=1)
    for _ in range(7):
        if hours_for(d):
            break
        d += timedelta(days=1)
    usable = day_slots(d)[1:]  # с 2-го слота дня, перерыв уже исключён
    demo_people = [
        ("Maria Exemplu", "060 111 222", 1978), ("Ion Popescu", "069 222 333", 1991),
        ("Ana Balan", "061 333 444", 2001), ("Vasile Rotaru", "068 444 555", 1969),
        ("Elena Cara", "062 555 666", 1985), ("Mihai Donos", "067 666 777", 1996),
    ]
    rows = []
    if not usable:
        return rows
    # сид раскладывается последовательно с учётом длительности услуги,
    # чтобы 90-минутные демо-записи не пересекались со следующими
    cursor = usable[0]
    day_end = usable[-1] + timedelta(hours=1)
    i = 0
    for key, svc in SERVICES.items():
        if i >= len(demo_people):
            break
        dur = svc_duration(key)
        if cursor + timedelta(minutes=dur) > day_end:
            break
        items = allowed_doc_items(key)
        if not items:
            continue  # услугу некому выполнять (врач выключен) — не падаем
        dk, doctor = items[0]
        name, phone, year = demo_people[i]
        i += 1
        # словарём, не кортежем: позиционный ряд молча съезжал при новом параметре вставки
        # (SQLite типов не проверяет), а именованные ломаются громко
        rows.append({"name": name, "phone": phone, "service": svc["ro"],
                     "doctor": doctor, "starts_at": cursor, "birth_year": year,
                     "doctor_id": dk, "service_id": key, "duration_min": dur})
        step = ((dur + 59) // 60) * 60  # следующий сид с чистого часа
        cursor += timedelta(minutes=step)
    return rows
