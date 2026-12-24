"""Канва дня обоих экранов («Panoul principal», «Programări»): правила построения, разметки здесь нет."""
from __future__ import annotations

from datetime import date, datetime

from ... import db
from ... import engine as eng
from ...core.labels import FILL_LEGEND
from ...core.layout import LIVE_STATUSES, STATUS_LABEL, _initials
from ...core.visits import HOLD_WORD, _doc_hue, photo_url
from . import day as pday


def row_col(r: dict) -> str:
    """Ключ колонки: стабильный `doctor_id`, у легаси-строк — снимок имени; `n:` и `k:` не сливаются."""
    # переименование врача не двигает его историю, а запись без id не прилипает к однофамильцу
    did = r.get("doctor_id")
    if did and did in eng.DOCTORS:
        return f"k:{did}"
    return f"n:{r['doctor']}"


def bounds(r: dict) -> tuple[int, int]:
    """(начало, конец) визита в минутах от полуночи дня клиники."""
    st = r["starts_at"].astimezone(eng.TZ)
    s_min = st.hour * 60 + st.minute
    return s_min, s_min + int(r.get("duration_min") or 60)


# Ниже этого блок не рисуется, пока под ним свободно: строке с именем нужно место.
FLOOR_MIN = 15


def pos(r: dict, base_min: int, next_min: int | None = None) -> tuple[float, float]:
    """(top, height) блока в долях часа; короткий тянется до `FLOOR_MIN`, но не дальше `next_min`."""
    # base_min — минута первого ОСТАВЛЕННОГО часа: отсчёт от номера часа после среза краёв
    # сдвинул бы блоки на час у клиники со сдвинутым графиком
    s_min, e_min = bounds(r)
    room = FLOOR_MIN if next_min is None else min(FLOOR_MIN, next_min - s_min)
    return (s_min - base_min) / 60, max(e_min - s_min, room) / 60


def next_starts(rows: list) -> dict:
    """Начало ближайшей записи колонки, стоящей ПОСЛЕ конца каждой (по id)."""
    spans = sorted(bounds(r) + (r["id"],) for r in rows)
    out: dict = {}
    for s_min, e_min, rid in spans:
        later = [s for s, _e, _i in spans if s >= e_min and s > s_min]
        out[rid] = min(later) if later else None
    return out


def clusters(rows: list) -> list[list]:
    """Пересекающиеся визиты колонки — группами, которые поделят ширину."""
    # в кластер — по пересечению с ЛЮБОЙ записью группы, не с последней: в цепочке A 09–11,
    # B 09:30–10, C 10:30–11 иначе C встала бы во всю ширину поверх A
    out: list[list] = []
    for r in sorted(rows, key=bounds):
        s_min, e_min = bounds(r)
        if out and any(bounds(x)[0] < e_min and s_min < bounds(x)[1]
                       for x in out[-1]):
            out[-1].append(r)
        else:
            out.append([r])
    return out


def row_hours(live: list) -> set:
    """Часы, занятые записями, по началу И концу визита: иначе хвост длинного ушёл бы за край сетки."""
    hs: set = set()
    for r in live:
        st = r["starts_at"].astimezone(eng.TZ)
        end_min = st.hour * 60 + st.minute + int(r.get("duration_min") or 60)
        hs.add(st.hour)
        hs.add(max(st.hour, (end_min - 1) // 60))
    return hs


def hours_of(d: date, live: list) -> list[int]:
    """Ряды канвы: непрерывный диапазон от первого известного часа до
    последнего. Обед остаётся рядом (он в середине), потому что время на канве
    линейно и выкинутый час сдвинул бы всё, что ниже."""
    known = sorted({x.hour for x in eng.day_slots(d)} | row_hours(live))
    return list(range(known[0], known[-1] + 1)) if known else []


def open_hours(d: date, shown: list) -> set:
    """Часы, открытые хоть у одной показанной колонки, — по тому же признаку, что и штриховка."""
    out: set = set()
    for dk, _name in shown:
        b = eng.doctor_bounds(dk, d)
        if b:
            f_h, to_h, bf_h, bt_h = b
            out |= {h for h in range(f_h, to_h) if not (bf_h <= h < bt_h)}
    return out


def trim_edges(hours: list[int], keep: set) -> tuple[list[int], list[int], list[int]]:
    """Срезать КРАЙНИЕ полностью закрытые часы: (ряды, слева, справа)."""
    # обед в середине и час с записью не срезаются: визит вне графика сетка обязана показать;
    # хотя бы один ряд остаётся всегда
    lead, tail = 0, len(hours)
    while lead < tail - 1 and hours[lead] not in keep:
        lead += 1
    while tail - 1 > lead and hours[tail - 1] not in keep:
        tail -= 1
    return hours[lead:tail], hours[:lead], hours[tail:]


def free_hour(dk: str, d: date, taken: list) -> int | None:
    """Первый рабочий час врача без ПЕРЕСЕЧЕНИЙ с занятым, а не первый час без записи."""
    # двухчасовой визит с 09:00 занимает и 10:00 — иначе стойке предложат час, в котором сервер откажет
    b = eng.doctor_bounds(dk, d)
    if not b:
        return None
    f_h, to_h, bf_h, bt_h = b
    lanes = _lanes(dk, taken)
    for h in range(f_h, to_h):
        if bf_h <= h < bt_h:
            continue
        if any(not any(s < (h + 1) * 60 and h * 60 < e for s, e in spans)
               for spans in lanes):
            return h
    return None


def _lanes(dk: str, taken: list) -> list[list]:
    """Занятые интервалы врача по кабинетам: час свободен, пока свободен хоть один."""
    own = eng.doctor_rooms(dk)
    # дорожка Control свободного часа не даёт: «Liber de la» — по основным дорожкам
    taken = [r for r in taken if r.get("room_id") != db.CONTROL_LANE
             or r["source"] == "note"]
    if len(own) < 2:
        return [[bounds(r) for r in taken]]
    return [[bounds(r) for r in taken
             if r["source"] == "note" or eng.appt_room(r) == rid] for rid in own]


def shown_doctors(by_col: dict) -> list[tuple[str, str]]:
    """Колонки справочника: активные плюс выключенные, у которых есть записи
    этого дня, — иначе их визиты стало бы негде смотреть."""
    return [(dk, name) for dk, name in eng.DOCTORS.items()
            if eng.DOCTOR_META.get(dk, {}).get("active", True)
            or by_col.get(f"k:{dk}")]


# колонок нет вовсе (учётка врача без привязки); любой ключ вне справочника дал бы то же — имя говорит «нарочно»
NOBODY = "-"


def orphan_cols(by_col: dict) -> list[str]:
    """Ключи колонок-сирот: всё, что не принадлежит живому справочнику."""
    return sorted(set(by_col) - {f"k:{dk}" for dk in eng.DOCTORS})


# серый колонки-сироты — цвет смысла «врача в справочнике больше нет», как `--red` у ошибки:
# теме не отдаётся, фирменным он сказал бы, что колонка своя
_ORPHAN_HUE = "#94A3B8"


def _tip(r: dict) -> str:
    """Подсказка блока, собранная сервером: у короткой записи браузер срезает текст, и «кто это» говорит она."""
    st = r["starts_at"].astimezone(eng.TZ)
    dur = int(r.get("duration_min") or 60)
    word = (STATUS_LABEL.get(r["status"], r["status"])
            if r["status"] != "confirmed" else "")
    lane = eng.appt_room(r)
    room = (eng.room_name(lane)
            if lane == db.CONTROL_LANE
            or len(eng.doctor_rooms(r.get("doctor_id"))) > 1 else "")
    return (f"{st.strftime('%H:%M')} · {dur}′ · {r['service']}"
            f" · {r['name'] or '—'}" + (f" · {room}" if room else "")
            + (f" · {word}" if word else ""))


def _next_by_lane(rows: list, own: tuple) -> dict:
    """`next_starts` внутри кабинета: сосед из другого короткому блоку не мешает."""
    if len(own) < 2 or any(r["source"] == "note" for r in rows):
        return next_starts(rows)
    out: dict = {}
    for rid in own:
        out.update(next_starts([r for r in rows if _in_lane(r, rid, own)]))
    return out


def _in_lane(r: dict, rid: str, lanes: tuple) -> bool:
    """Запись в дорожке колонки. Колонка-сирота дорожек не знает — её записи в основной."""
    got = eng.appt_room(r)
    return got == rid or (got not in lanes and rid == lanes[0])


def _lane_places(cluster: list, own: tuple) -> dict | None:
    """Место блока (`col`, `of`) в дорожке кабинета; `None` — прежняя раскладка во всю колонку."""
    if len(own) < 2:
        return None
    # заметка занимает врача целиком — во всю колонку, кроме врача с Control: там клиент читает `col`/`of`
    # только дорожками, и заметка (первая дорожка) иначе встала бы в полосу
    if db.CONTROL_LANE not in own and any(r["source"] == "note" for r in cluster):
        return None
    lanes = [[r for r in cluster if _in_lane(r, rid, own)] for rid in own]
    out: dict = {}
    for i, lane in enumerate(lanes):
        # ширину делят только одновременные записи этой дорожки
        for sub in clusters(lane):
            n = len(sub)
            for j, r in enumerate(sorted(sub,
                                         key=lambda x: x["status"] in LIVE_STATUSES)):
                out[r["id"]] = (i * n + j, len(own) * n)
    return out


def blocks(rows: list, col_dk: str, base_min: int, cards, colors) -> list[dict]:
    """Блоки одной колонки: вид записи `day.appt_view` плюс место в кластере и доля высоты."""
    out: list[dict] = []
    own = eng.doctor_lanes(col_dk, rows)
    nxt = _next_by_lane(rows, own)
    for cluster in clusters(rows):
        place = _lane_places(cluster, own)
        n = len(cluster)
        # неактивные первыми: живая запись ложится поверх отменённой
        for j, r in enumerate(sorted(cluster,
                                     key=lambda x: x["status"] in LIVE_STATUSES)):
            top, height = pos(r, base_min, nxt[r["id"]])
            v = pday.appt_view(r, col_dk, cards, colors)
            col, of = place[r["id"]] if place else (j, n)
            v.update({"top": round(top, 3), "height": round(height, 3),
                      "col": col, "of": of})
            if hold := v.get("hold"):
                v["title"] = (f"Rezervat de pe telefon de {hold['by']}, fără pacient. "
                              "Apăsați pentru a completa pacientul.")
                v["label"] = f"{HOLD_WORD} · {hold['interval']}"
            elif v["kind"] == "note":
                # обе длины — данные: обрезок по мерке браузера при пересохранении через
                # диалог укоротил бы текст в базе
                v["title"] = r["service"][:80]
                v["label"] = r["service"][:40]
            else:
                v["title"] = _tip(r)
                v["wait_since"] = (
                    int(r["waiting_at"].timestamp() * 1000)
                    if r["status"] == "waiting" and r.get("waiting_at") else None)
            out.append(v)
    return out


def _band(hs: list[int]) -> dict | None:
    """Срезанный край одной полоской: с какого часа по какой закрыто."""
    return {"from": f"{hs[0]:02d}:00", "to": f"{hs[-1] + 1:02d}:00"} if hs else None


def _column(d: date, dk: str, name: str, by_col: dict, live: list,
            hours: list[int], base_min: int, cards, colors) -> dict:
    """Колонка живого врача: шапка, приёмные часы и блоки."""
    key = f"k:{dk}"
    meta = eng.DOCTOR_META.get(dk, {})
    mine = [r for r in live if row_col(r) == key and r["source"] != "note"]
    free_h = free_hour(dk, d, by_col.get(key, []))
    # Загрузка кресла: занятые минуты / рабочие минуты врача В ЭТОТ ДЕНЬ.
    # Ёмкость берётся у того же `eng.work_minutes`, что считает «Statistici»,
    # иначе дашборд и статистика показывали бы разный процент про одного врача.
    cap = eng.work_minutes(dk, d)
    busy = eng.busy_minutes(mine)
    work = eng.doctor_hours(dk, d)
    room = ", ".join(x["name"] for x in eng.room_list(dk))
    rooms = eng.lane_list(dk, by_col.get(key, []))
    return {
        "key": key, "id": dk, "name": name, "orphan": False,
        "spec": eng.DOCTOR_SPEC.get(dk, "") or "",
        "off": not meta.get("active", True),
        # один расчёт с аватаром, карточкой врача и `/api/doctors`: цвет по месту среди колонок
        # дня расходился бы с аватаром и менялся ото дня ко дню
        "hue": _doc_hue(dk),
        "photo": photo_url(dk), "initials": _initials(name),
        # кабинет и телефон — отдельными полями, не только в подсказке: на карточку наводятся
        # ради кабинета, а на демо-профиле без кабинетов пропажа незаметна
        "rooms": rooms,
        "room": room, "phone": meta.get("phone", "") or "",
        # «N prog.» — пациенты, без заметок стойки: как «Lista zilei» на том же экране
        "count": len(mine),
        # а «Liber de la» — занятость: заметка занимает час наравне с визитом
        "free": f"{free_h:02d}:00" if free_h is not None else None,
        # без потолка сотней: «130%» — единственный признак перебронированного дня;
        # режется только ширина полосы
        "occupancy": ({"busy": busy, "cap": cap, "pct": round(100 * busy / cap)}
                      if cap else None),
        "title": " · ".join(x for x in [name, room,
                                        meta.get("phone", "")] if x),
        # клик и перетащенный визит час принимает по одному признаку — приёмные часы врача:
        # второй развёл бы экраны в том, куда можно писать
        "cells": [h in work for h in hours],
        "blocks": blocks(by_col.get(key, []), dk, base_min, cards, colors),
        "relink": None,
    }


def _orphan_column(key: str, by_col: dict, live: list, hours: list[int],
                   base_min: int, cards, colors) -> dict:
    """Колонка выпавшего из справочника врача — единственный вход в relink; ни клика, ни переноса."""
    name = key[2:]
    mine = [r for r in live if row_col(r) == key and r["source"] != "note"]
    return {
        "key": key, "id": None, "name": name, "orphan": True,
        "spec": "", "off": True, "hue": _ORPHAN_HUE,
        "photo": "", "initials": _initials(name), "rooms": [],
        "count": len(mine), "free": None, "occupancy": None, "title": "",
        "cells": [False] * len(hours),
        "blocks": blocks(by_col.get(key, []), "", base_min, cards, colors),
        "relink": {"name": name,
                   "options": [{"id": k, "name": n}
                               for k, n in eng.DOCTORS.items()]},
    }


def model(d: date, rows: list, cards: dict | None, colors, only: str = "") -> dict:
    """Канва дня данными: ряды часов, колонки и блоки с геометрией; `only` — день одного врача."""
    live = [r for r in rows if r["status"] != "cancelled"]
    rh = row_hours(live)
    hours = hours_of(d, live)
    if not hours:
        # «Zi liberă» — ни графика, ни записей: сетки нет вовсе
        return {"date": d.isoformat(), "empty": True, "base_min": None,
                "tight": False, "hours": [], "columns": [],
                "bands": {"top": None, "bottom": None}}
    by_col: dict = {}
    for r in live:
        by_col.setdefault(row_col(r), []).append(r)
    if only:
        # колонка есть и у выключенного врача: его день открывают ради записей
        shown = [(only, eng.DOCTORS[only])] if only in eng.DOCTORS else []
    else:
        shown = shown_doctors(by_col)
    hours, band_l, band_r = trim_edges(hours, open_hours(d, shown) | rh)
    base_min = hours[0] * 60
    # подсветка ЧАСА серверная — меняется раз в час, честно; линию «сейчас» и ступени
    # сжатия блока ставит браузер (по минутам и по замеру)
    now = datetime.now(eng.TZ)
    nh = now.hour if d == now.date() else None
    cols = [_column(d, dk, name, by_col, live, hours, base_min, cards, colors)
            for dk, name in shown]
    cols += [_orphan_column(key, by_col, live, hours, base_min, cards, colors)
             for key in orphan_cols(by_col)]
    return {
        "date": d.isoformat(), "empty": False, "base_min": base_min,
        # считается после сирот: они тоже отнимают ширину
        "tight": len(cols) > 4,
        "hours": [{"h": h, "label": f"{h:02d}:00", "now": h == nh} for h in hours],
        "bands": {"top": _band(band_l), "bottom": _band(band_r)},
        "columns": cols,
        # слова легенды «După stare» — из словаря статусов, по порядку стадий
        "fill": FILL_LEGEND,
    }
