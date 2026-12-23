"""Аналитика директора ДАННЫМИ: все цифры раздела, без единой строки разметки.

JSON API (`api.py`) отдаёт эту модель React-экрану как есть. Считать цифры
где-то ещё нельзя: второй экземпляр расчётов разошёлся бы с первым молча —
цифры выглядят правдоподобно всегда.

В `db` агрегатов нет: всё собирается из дневных выборок и прайса из
`clinic.json`, поэтому «выручка» — ОЦЕНКА ПО ПРАЙСУ. Настоящие деньги — только
`Încasări`, их пишет регистратура.

Каждый период сравнивается с таким же по длине куском сразу перед ним (у
недели — прошлая неделя, у «сегодня» — вчера): периоды разной длины несравнимы.
Полный календарный месяц — с предыдущим календарным: так его и называют.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ... import db
from ... import engine as eng
from ...core.layout import _initials
from ...core.visits import _doc_hue, photo_url

# Короткие дни недели для подсказок графика (понедельник — 0, как date.weekday).
_WD = ("Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du")
# Способы оплаты на полосе «Încasări»: подпись и цвет доли. Это категории, а не
# смысл, поэтому первая доля — фирменный цвет клиники.
_METHODS = (("numerar", "Numerar", "var(--teal)"), ("card", "Card", "var(--blue)"),
            ("transfer", "Transfer", "var(--violet)"))
# Визит ЗАКРЫТ, когда исход известен: пришёл и отпущен или не пришёл. Явку
# считают только закрытые: незакрытый прошлый визит — забытая отметка, а не
# неявка, и в делителе он давал «0%» при нуле неявок.
CLOSED = ("done", "noshow")
# Длиннее — график переходит с дней на недели: 60 столбиков в ряд уже не читаются.
WEEKLY_FROM = 46

# Границы периода. `<input type=date>` отдаёт и «0012-08-15» — законную
# ISO-дату: без границ это период в 735 000 дней, OverflowError в маршруте и
# страница, которая не отвечает вовсе (под BaseHTTPMiddleware это не 500).
# «1900-01-01» арифметику проходит, но рисует 46 000 точек на спарклайне.
# Верхняя граница — от сегодня: будущим записям хватает года запаса.
FIRST_DAY = date(2000, 1, 1)
MAX_DAYS = 366                    # год — самый длинный осмысленный период


def fmt_mdl(x: int) -> str:
    """Деньги строкой для человека. Разделитель тысяч повторяет
    клиентский `groupThousands`: счётчик переписывает текст на каждом кадре
    и спросить формат у сервера не может."""
    return f"{x:,}".replace(",", " ") + " MDL"


def period_ok(d1: date, d2: date, today: date) -> bool:
    """Годен ли период. Проверка ДО построения списка дней: список на 735 000
    дней собирается раньше, чем падает арифметика, и память он занимает уже
    настоящую."""
    return not (d1 < FIRST_DAY or d2 > today + timedelta(days=MAX_DAYS)
                or (d2 - d1).days + 1 > MAX_DAYS)


def whole_month(d1: date, d2: date) -> bool:
    """Период — ровно один календарный месяц."""
    return d1.day == 1 and (d1 + timedelta(days=32)).replace(day=1) == d2 + timedelta(days=1)


def compare_label(d1: date, d2: date) -> str:
    """Прошлый период — по имени, а не «perioada trecută»: с безымянным
    сравнением непонятно, с чем сравнивают."""
    span = (d2 - d1).days + 1
    if span == 1:
        return "față de ziua precedentă"
    if span == 7:
        return "față de săptămâna trecută"
    if whole_month(d1, d2):
        return "față de luna precedentă"
    return f"față de precedentele {span} zile"


def price(r) -> int:
    """Цена: по стабильному service_id (не зависит от языка/переименований),
    для легаси-строк — по подписи."""
    sid = r.get("service_id")
    if sid and sid in eng.SERVICE_PRICE_BY_ID:
        return eng.SERVICE_PRICE_BY_ID[sid]
    return eng.SERVICE_PRICE.get(r["service"], 0)


def presence(done: int, noshow: int) -> int | None:
    """Явка в процентах по ЗАКРЫТЫМ визитам; `None` — закрытых нет, и
    процента нет вовсе: «0%» читался бы как «никто не пришёл»."""
    return round(100 * done / (done + noshow)) if done + noshow else None


def open_label(n: int) -> str:
    """«1 programare neînchisă», «5 programări neînchise», «20 de …»: в
    румынском от двадцати (кроме хвостов 01–19) между числом и словом «de»;
    правило то же, что у клиентского `utils/plural.roForm`."""
    if n == 1:
        return "1 programare neînchisă"
    de = "de " if n >= 20 and not 1 <= n % 100 <= 19 else ""
    return f"{n} {de}programări neînchise"


def agg(rows: list, now: datetime) -> dict:
    """Все цифры одного периода — из одной выборки, одним проходом.
    `now` отделяет начавшиеся визиты от будущих: будущий визит ещё не мог
    закрыться и в явку не идёт никак."""
    appts = [r for r in rows if r["source"] != "note"]
    act = [r for r in appts if r["status"] != "cancelled"]
    return {
        "total": len(act),
        # «пришли» = завершённые + в кабинете + ждущие в приёмной (waiting):
        # человек физически в клинике, для «Au venit» это уже факт
        "done": sum(1 for r in act if r["status"] in ("done", "arrived", "waiting")),
        "noshow": sum(1 for r in act if r["status"] == "noshow"),
        "finished": sum(1 for r in act if r["status"] == "done"),
        # начались, а исход не отмечен (в том числе сидящие сейчас в приёмной)
        "open": [r for r in act if r["status"] not in CLOSED and r["starts_at"] <= now],
        "cancel": len(appts) - len(act),
        "value": sum(price(r) for r in act if r["status"] != "noshow"),
        "loss": sum(price(r) for r in act if r["status"] == "noshow"),
        "act": act,
    }


def trend(cur: int, prev: int, bad_up: bool, label: str) -> dict:
    """Сравнение с предыдущим периодом той же длины — КУСКАМИ.

    `dir` — НЕ знак числа: рост неявок и отмен плохой, и стрелка вверх у него
    красная. Цвет из знака позеленел бы ровно там, где всё плохо.
    От нуля процентов нет («+∞%» — шум): разница штуками и «(atunci 0)».
    """
    if cur == prev:
        return {"dir": "", "icon": "", "value": "", "label": label, "note": ""}
    if not prev:
        return {"dir": "dn" if bad_up else "up", "icon": "", "value": f"+{cur}",
                "label": label, "note": " (atunci 0)"}
    pct = (cur - prev) * 100 / prev
    up = pct > 0
    return {"dir": ("dn" if bad_up else "up") if up else ("up" if bad_up else "dn"),
            "icon": "caret-u" if up else "caret-d",
            "value": f"{abs(pct):.0f}%", "label": label, "note": ""}


def trend_money(cur: int, prev: int, label: str) -> dict:
    """Деньги сравниваем В ДЕНЬГАХ, не в процентах: директору «+2 550 MDL»
    говорит больше, чем «+100%», а нулевая прошлая неделя не ломает формулу."""
    if cur == prev:
        return {"dir": "", "icon": "", "value": "", "label": label, "note": ""}
    diff = cur - prev
    return {"dir": "up" if diff > 0 else "dn",
            "icon": "caret-u" if diff > 0 else "caret-d",
            "value": ("+" if diff > 0 else "-") + fmt_mdl(abs(diff)),
            "label": label, "note": ""}


# Сравнивать не с чем (у одного из периодов нет закрытых визитов): метки нет.
NO_BADGE = {"dir": "", "icon": "", "text": ""}


def no_trend(label: str) -> dict:
    return {"dir": "", "icon": "", "value": "", "label": label, "note": ""}


def trend_pp(cur: int, prev: int, label: str) -> dict:
    """Доля (присутствие, загрузка) сравнивается в ПРОЦЕНТНЫХ ПУНКТАХ: «92% против
    89%» — это +3 п.п., а «+3%» читалось бы как рост на три процента от 89."""
    if cur == prev:
        return {"dir": "", "icon": "", "value": "", "label": label, "note": ""}
    up = cur > prev
    return {"dir": "up" if up else "dn", "icon": "caret-u" if up else "caret-d",
            "value": f"{'+' if up else '-'}{abs(cur - prev)} p.p.", "label": label, "note": ""}


def badge(cur: int, prev: int, bad_up: bool = False, pp: bool = False) -> dict:
    """Короткая метка в углу карточки: «+14%», «-3 p.p.», «nou». Цвет — из `dir`
    (хорошо/плохо), а не из знака: рост отмен — стрелка вверх, но красная."""
    if cur == prev:
        return {"dir": "", "icon": "", "text": "0%" if not pp else "0 p.p."}
    up = cur > prev
    good = up != bad_up
    # минус — дефис: U+2212 во вшитом Inter нет
    if pp:
        text = f"{'+' if up else '-'}{abs(cur - prev)} p.p."
    elif not prev:
        text = "nou"
    else:
        text = f"{'+' if up else '-'}{abs(cur - prev) * 100 / prev:.0f}%"
    return {"dir": "up" if good else "dn", "icon": "caret-u" if up else "caret-d", "text": text}


def preset_list(today: date) -> list[tuple[str, str, date, date]]:
    """Готовые периоды. `today` — день КЛИНИКИ (`eng.TZ`): по UTC в первые
    часы 1 января «Anul acesta» показал бы ещё прошлый год.
    «Anul trecut» — только январь–март: тогда закрывают прошлый год
    (годовой отчёт — до 10 февраля), позже кнопка лишь теснит шапку."""
    first = today.replace(day=1)
    last_prev = first - timedelta(days=1)
    out = [("azi", "Azi", today, today),
           ("d7", "7 zile", today - timedelta(days=6), today),
           ("luna", "Luna asta", first, today),
           ("luna_trecuta", "Luna trecută", last_prev.replace(day=1), last_prev),
           ("d30", "30 zile", today - timedelta(days=29), today),
           ("anul", "Anul acesta", today.replace(month=1, day=1), today)]
    if today.month <= 3:
        y = today.year - 1
        out.append(("anul_trecut", "Anul trecut", date(y, 1, 1), date(y, 12, 31)))
    return out


def _dm(d: date) -> str:
    return d.strftime("%d.%m")


def _occupancy(rows: list, days: list) -> tuple[int, int, int]:
    """Загрузка активных врачей: (процент, занятые минуты, рабочие минуты).
    Одна формула на текущий и прошлый период — иначе метка сравнения
    сравнивала бы разное."""
    busy_all, cap_all = eng.day_load(rows, days, [dk for dk in eng.DOCTORS
                                                  if eng.DOCTOR_META.get(dk, {}).get("active", True)])
    return (round(100 * busy_all / cap_all) if cap_all else 0), busy_all, cap_all


def _buckets(days: list) -> tuple[list, list, list]:
    """Корзины графика: по дню, а у длинных периодов — по неделе (с понедельника).
    Отдаёт индекс корзины каждого дня, подписи оси и подписи подсказки."""
    if len(days) < WEEKLY_FROM:
        return (list(range(len(days))), [_dm(x) for x in days],
                [f"{_WD[x.weekday()]}, {x.strftime('%d.%m.%Y')}" for x in days])
    idx, labels, hints, starts = [], [], [], {}
    for x in days:
        wk = x - timedelta(days=x.weekday())
        if wk not in starts:
            starts[wk] = len(labels)
            labels.append(_dm(max(wk, days[0])))
            end = min(wk + timedelta(days=6), days[-1])
            hints.append(f"Săptămâna {_dm(max(wk, days[0]))}–{_dm(end)}")
        idx.append(starts[wk])
    return idx, labels, hints


async def build(d1: date, d2: date, now: datetime) -> dict:
    """Модель раздела целиком — то, что отдаёт JSON API. `now` — время
    клиники (`eng.TZ`): от него «сегодня», готовые периоды и граница
    начавшихся визитов."""
    today = now.date()
    days = [d1 + timedelta(days=i) for i in range((d2 - d1).days + 1)]
    span = len(days)

    # период + кусок ПЕРЕД ним (такой же по длине, у полного месяца — прошлый месяц) — одним запросом
    p1 = (d1 - timedelta(days=1)).replace(day=1) if whole_month(d1, d2) else d1 - timedelta(days=span)
    start_all = datetime(p1.year, p1.month, p1.day, tzinfo=eng.TZ)
    end = datetime(d2.year, d2.month, d2.day, tzinfo=eng.TZ) + timedelta(days=1)
    all_rows = await db.day_appointments(start_all, end)
    split = datetime(d1.year, d1.month, d1.day, tzinfo=eng.TZ)
    cur = agg([r for r in all_rows if r["starts_at"] >= split], now)
    prev = agg([r for r in all_rows if r["starts_at"] < split], now)
    plabel = compare_label(d1, d2)

    # ряд записей по дням текущего периода — карточка «Programări»
    idx = {x: i for i, x in enumerate(days)}
    total_by_day = [0] * span
    for r in cur["act"]:
        total_by_day[idx[r["starts_at"].astimezone(eng.TZ).date()]] += 1

    present_pct = presence(cur["finished"], cur["noshow"])

    # ---- загрузка и врачи ----
    doctors = []
    for dk, name in eng.DOCTORS.items():
        mine = [r for r in cur["act"] if r.get("doctor_id") == dk
                or (not r.get("doctor_id") and r["doctor"] == name)]
        off = not eng.DOCTOR_META.get(dk, {}).get("active", True)
        if off and not mine:
            continue   # выключенный врач без записей за период — не мусорим нулями
        came = sum(1 for r in mine if r["status"] in ("done", "arrived", "waiting"))
        fin = sum(1 for r in mine if r["status"] == "done")
        nos = sum(1 for r in mine if r["status"] == "noshow")
        cap = sum(eng.work_minutes(dk, day) for day in days)
        busy = eng.busy_minutes(mine)
        doctors.append({"name": name, "off": off, "n": len(mine), "came": came,
                        # явка врача — та же формула, что у карточки клиники
                        "pres": presence(fin, nos),
                        "pct": round(100 * busy / cap) if cap else 0,
                        # аватар строки врача: цвет, инициалы и фото — как у
                        # серверного _avatar, клиент их не считает
                        "id": dk, "spec": eng.DOCTOR_SPEC.get(dk, ""),
                        "color": _doc_hue(dk), "initials": _initials(name),
                        "photo": photo_url(dk)})
    doctors.sort(key=lambda x: -x["pct"])
    # загрузка клиники — ОДНОЙ функцией с прошлым периодом (метка сравнения)
    occ_pct, busy_min, cap_min = _occupancy(cur["act"], days)

    # ---- деньги ----
    # выручка ЗА СЕГОДНЯ — всегда про сегодня, какой бы период ни был выбран
    t_split = datetime(today.year, today.month, today.day, tzinfo=eng.TZ)
    tv = agg(await db.day_appointments(t_split, t_split + timedelta(days=1)), now)["value"]

    # Încasări — НАСТОЯЩИЕ деньги: оценка по прайсу выше — прогноз, а здесь то,
    # что реально записала регистратура.
    pays = await db.payments_range(start_all, end)
    inc_cur = sum(p["amount_mdl"] for p in pays if p["at"] >= split)
    inc_prev = sum(p["amount_mdl"] for p in pays if p["at"] < split)
    by_m = {m: sum(p["amount_mdl"] for p in pays
                   if p["at"] >= split and p["method"] == m)
            for m in db.PAY_METHODS}
    inc_azi = sum(p["amount_mdl"] for p in await db.payments_range(
        t_split, t_split + timedelta(days=1)))

    # ---- услуги: группировка по service_id, RU и RO — одна строка ----
    svc: dict[str, dict] = {}
    for r in cur["act"]:
        sid = r.get("service_id")
        if sid and sid in eng.SERVICES:
            key, label = sid, eng.SERVICES[sid]["ro"]
        else:
            key, label = "lbl:" + r["service"], r["service"]
        ent = svc.setdefault(key, {"label": label, "cnt": 0, "val": 0})
        ent["cnt"] += 1
        ent["val"] += price(r)
    top = sorted(svc.values(), key=lambda x: -x["cnt"])[:8]
    max_cnt = top[0]["cnt"] if top else 1
    services = [{"label": s["label"], "cnt": s["cnt"],
                 "val": f"cca {fmt_mdl(s['val'])}", "val_n": s["val"],
                 "pct": round(100 * s["cnt"] / max_cnt)} for s in top]

    # ---- последние события картотеки (летопись уже пишет ИМЯ вошедшего) ----
    activity = []
    for a in await db.recent_activity(10):
        at = a["at"].astimezone(eng.TZ) if a["at"] else None
        activity.append({
            "text": a["text"], "name": a["name"] or "—",
            "patient_id": a["patient_id"],
            "who": "bot" if a["actor"] == "bot" else (a["actor"] or "recepție"),
            "at": at.strftime("%d.%m %H:%M") if at else "",
        })

    # ---- раскладка экрана: те же агрегаты, собранные под карточки ----
    # Ни одной новой формулы денег или визитов: всё ниже — из cur/prev/pays выше.
    prev_days = [p1 + timedelta(days=i) for i in range((d1 - p1).days)]
    prev_present = presence(prev["finished"], prev["noshow"])
    # незакрытые визиты периода — числом и ссылкой на ПОСЛЕДНИЙ такой день
    # журнала: там их закрывают, и после закрытия ссылка уходит на предыдущий
    open_days = sorted({r["starts_at"].astimezone(eng.TZ).date() for r in cur["open"]})
    open_link = ({"n": len(cur["open"]), "text": open_label(len(cur["open"])),
                  "href": f"/admin/all?date={open_days[-1].isoformat()}"}
                 if cur["open"] else None)
    prev_occ = _occupancy(prev["act"], prev_days)[0]
    # имя прошлого периода без «față de»: «luna precedentă: 295 850 MDL»
    prev_name = plabel.removeprefix("față de ")
    inc_by_day = [0] * span
    n_pays = 0
    for p in pays:
        if p["at"] >= split:
            dd = p["at"].astimezone(eng.TZ).date()
            if dd in idx:
                inc_by_day[idx[dd]] += p["amount_mdl"]
                n_pays += 1
    bidx, blabels, bhints = _buckets(days)
    appts_b = [0] * len(blabels)
    for r in cur["act"]:
        appts_b[bidx[idx[r["starts_at"].astimezone(eng.TZ).date()]]] += 1
    income_b = [0] * len(blabels)
    for p in pays:
        if p["at"] >= split:
            dd = p["at"].astimezone(eng.TZ).date()
            if dd in idx:
                income_b[bidx[idx[dd]]] += p["amount_mdl"]
    work_days = sum(1 for x in days if eng.hours_for(x))
    best = max(range(len(appts_b)), key=lambda i: appts_b[i]) if appts_b else 0
    parts = [{"key": m, "label": lbl, "value": by_m[m], "text": fmt_mdl(by_m[m]),
              "color": color, "pct": round(100 * by_m[m] / inc_cur) if inc_cur else 0}
             for m, lbl, color in _METHODS]
    board = {
        "prev_name": prev_name,
        "kpis": [
            {"key": "incasari", "label": "Încasări", "icon": "cash",
             "text": fmt_mdl(inc_cur), "value": inc_cur,
             "badge": badge(inc_cur, inc_prev), "trend": trend_money(inc_cur, inc_prev, plabel),
             "prev": fmt_mdl(inc_prev),
             "sub": (f"{n_pays} plăți · medie {fmt_mdl(round(inc_cur / n_pays))}"
                     if n_pays else "nicio plată înregistrată"),
             "series": inc_by_day},
            {"key": "programari", "label": "Programări", "icon": "cal",
             "text": str(cur["total"]), "value": cur["total"],
             "badge": badge(cur["total"], prev["total"]),
             "trend": trend(cur["total"], prev["total"], False, plabel),
             "prev": str(prev["total"]),
             "sub": f"{cur['done']} au venit · {cur['cancel']} anulate",
             "series": total_by_day},
            {"key": "prezenta", "label": "Rata de prezență", "icon": "checkin",
             # нет закрытых визитов — нет и процента: «—», без метки сравнения
             "text": "—" if present_pct is None else f"{present_pct}%",
             "value": present_pct,
             "badge": (badge(present_pct, prev_present, pp=True)
                       if None not in (present_pct, prev_present) else NO_BADGE),
             "trend": (trend_pp(present_pct, prev_present, plabel)
                       if None not in (present_pct, prev_present) else no_trend(plabel)),
             "prev": "—" if prev_present is None else f"{prev_present}%",
             "sub": f"{cur['noshow']} neprezentări · cca {fmt_mdl(cur['loss'])} pierdut",
             "pct": present_pct or 0,
             "open": open_link},
            {"key": "ocupare", "label": "Grad de ocupare", "icon": "clock",
             "text": f"{occ_pct}%", "value": occ_pct,
             "badge": badge(occ_pct, prev_occ, pp=True),
             "trend": trend_pp(occ_pct, prev_occ, plabel),
             "prev": f"{prev_occ}%",
             "sub": (f"{round(busy_min / 60):,} ore ocupate din {round(cap_min / 60):,} "
                     f"ore de lucru").replace(",", " "),
             "pct": occ_pct},
        ],
        "parts": parts,
        "series": {
            "bucket": "week" if len(days) >= WEEKLY_FROM else "day",
            "labels": blabels, "hints": bhints,
            "appts": appts_b, "income": income_b,
            "income_text": [fmt_mdl(v) for v in income_b],
        },
        "summary": {
            "appts": {"total": str(cur["total"]),
                      "avg": f"{cur['total'] / work_days:.1f}".replace(".", ",") if work_days else "0",
                      "best": (f"{bhints[best]} · {appts_b[best]}" if appts_b and appts_b[best] else "—")},
            "income": {"total": fmt_mdl(inc_cur),
                       "avg": fmt_mdl(round(inc_cur / work_days)) if work_days else fmt_mdl(0),
                       "best": (f"{bhints[max(range(len(income_b)), key=lambda i: income_b[i])]}"
                                f" · {fmt_mdl(max(income_b))}" if income_b and max(income_b) else "—")},
            "work_days": work_days,
        },
        "money": {
            "estimated": fmt_mdl(cur["value"]),
            "estimated_trend": trend_money(cur["value"], prev["value"], plabel),
            "cash": fmt_mdl(inc_cur),
            "loss": f"cca {fmt_mdl(cur['loss'])}", "noshow": cur["noshow"],
            "today_cash": fmt_mdl(inc_azi), "today_estimated": fmt_mdl(tv),
            "link": {"href": "/admin/casa", "label": "Raport de casă (azi)", "icon": "print"},
        },
    }

    # ---- периоды ----
    presets = preset_list(today)
    return {
        "period": {"from": d1.isoformat(), "to": d2.isoformat(),
                   "label": f"{d1.strftime('%d.%m.%Y')} — {d2.strftime('%d.%m.%Y')}",
                   "short": f"{_dm(d1)}–{_dm(d2)}", "days": span},
        "presets": [{"key": k, "label": lbl, "from": a.isoformat(), "to": b.isoformat()}
                    for k, lbl, a, b in presets],
        "export_url": f"/admin/export.xlsx?from={d1.isoformat()}&to={d2.isoformat()}",
        "doctors": doctors,
        "services": services,
        "activity": activity,
        "board": board,
        "hint": ("Prețurile sunt medii orientative din lista clinicii; "
                 "neprezentările = venit pierdut estimat. Notițele nu se "
                 "numără. Secțiunea este vizibilă doar directorului."),
    }
