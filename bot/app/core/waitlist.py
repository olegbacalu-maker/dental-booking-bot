"""«Vrea mai devreme»: кому подходит освободившееся место — одно правило на стойку, экран
«Locuri eliberate», колокольчик и будущие SMS о месте.

Место освобождают ровно две двери журнала — отмена (`routes._set_status`) и перенос
(`routes._move_appt`); обе зовут `freed`. «Не пришёл», укороченный визит, снятая заметка,
стирание пациента и отмены импорта местом не считаются: шов — тот же `freed`, любая
дверь может позвать его позже.
Нет желающих — нет строки: перетаскивание на 15 минут и отмена у врача без листа
ожидания проходят без следа в таблице мест.

Кандидат (`fits`): запись «programată» (перечислением) с пациентом и галочкой, тот же врач,
начало ПОЗЖЕ места, между местом и записью у пациента нет другого активного визита (иначе
второй визит лечения встал бы перед первым), визит влезает целиком — часы клиники и врача (`eng.place_refusal` без `moving`: `_move_appt`
сам требует только `MOVE_FIT` минут) и занятость (`db.slot_probe`), у пациента в это время
нет другой записи. Очередь — кто раньше попросил. Врач — параметр места, а не вывод из
записи: шов под галочку «oricare medic». Неполученная работа лаборатории кандидата не
снимает: «Mută» стойки можно, она позвонит и спросит, а SMS о месте и автоперенос такому
не положены (`modules/schedule/offer.person_why`, флаг `lab` строки).

Живут здесь, а не в `modules/schedule`, потому что правило зовёт и колокольчик
(`core/notices.py`), а модулю ядро импортировать нельзя. Перенос по месту — в
`modules/schedule/waitlist.py`: он идёт только общим швом `routes._move_appt`.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .. import db
from .. import engine as eng

PEOPLE = 5        # сколько желающих места показывать строками; остальным — счётчик


def _fit_code(code: str) -> str:
    """Отказ часов и графика — словом строки человека: «не влезает», без подробностей окна."""
    return "wl_fit" if code else ""


async def place_free(o) -> bool:
    """Место ещё свободно: врач может принять на весь его интервал. Тот же вопрос, что задаёт
    запись, на сухую — `db.slot_probe` без замка и без записи."""
    got = await db.slot_probe(o["doctor_id"], o["doctor"], o["slot_at"], int(o["slot_min"]),
                              eng.room_plan(o["doctor_id"]))
    return bool(got["free"])


async def fits(o, a) -> str:
    """Подходит ли место записи `a`: «» — да, иначе код отказа из `MSG_BANNER`.
    Одно правило на список кандидатов, пробу «Mută» и сам перенос."""
    if (a is None or a["status"] != "confirmed" or not a.get("patient_id")
            or a.get("source") == "note" or a.get("earlier_at") is None):
        return "wl_gone"
    if (a.get("doctor_id") or "") != o["doctor_id"] or a["starts_at"] <= o["slot_at"]:
        return "wl_gone"
    if a.get("room_id") == db.CONTROL_LANE:
        return "wl_gone"
    dur = int(a.get("duration_min") or 60)
    start = o["slot_at"].astimezone(eng.TZ)
    if code := _fit_code(eng.place_refusal(o["doctor_id"], start, dur)):
        return code
    got = await db.slot_probe(o["doctor_id"], o["doctor"], o["slot_at"], dur,
                              eng.room_plan(o["doctor_id"]), exclude_id=a["id"], pid=a["patient_id"])
    if got["dup"]:
        return "wl_dup"
    if await db.earlier_between(a["patient_id"], a["id"], o["slot_at"], a["starts_at"]):
        return "wl_before"
    return "" if got["free"] else "wl_fit"


async def candidates(o) -> list:
    """Желающие, кому место подходит, в очереди «кто раньше попросил»."""
    out = []
    for a in await db.earlier_rows(o["doctor_id"], o["slot_at"]):
        if not await fits(o, a):
            out.append(a)
    return out


async def freed(doctor_id: str | None, doctor: str, slot_at: datetime, minutes: int,
                room_id: str | None, cause: str, appt_id: int | None = None,
                parent_id: int | None = None) -> int | None:
    """У врача освободилось время: записать место, если есть кому его предложить. Ответ —
    номер места или None (нет желающих, место в прошлом, полоса Control, врач выключен).
    Никогда не роняет отмену или перенос, которые его позвали: это их последствие, а не
    часть самой правки журнала."""
    if not doctor_id or doctor_id not in eng.ACTIVE_DOCTORS or room_id == db.CONTROL_LANE:
        return None
    now = datetime.now(eng.TZ)
    if slot_at <= now:
        return None
    # место, на которое сейчас переносят («Mută» → цепочка), уже занято переносом, но
    # закрывает его `filled` сам перенос, а не уборка как `taken`
    await sweep(now, keep=parent_id)
    o = {"doctor_id": doctor_id, "doctor": doctor, "slot_at": slot_at, "slot_min": int(minutes or 60)}
    if not await place_free(o) or not await candidates(o):
        return None
    return await db.offer_add(doctor_id, doctor, room_id, slot_at, int(minutes or 60), cause,
                              appt_id=appt_id, parent_id=parent_id)


async def sweep(now: datetime, keep: int | None = None) -> None:
    """Закрыть открытые места, которые уже не места: время прошло (`passed`) или его заняли
    иначе (`taken`); старше срока хранения — прочь. Зовётся из записей мест (освобождение,
    «Mută», крестик), а не из GET: чтение живого канала ничего не пишет."""
    await db.waitlist_prune(now)
    for o in await db.offers_open():
        if o["id"] == keep:
            continue
        if o["slot_at"] <= now:
            await db.offer_close(o["id"], db.OFFER_PASSED)
        elif not await place_free(o):
            await db.offer_close(o["id"], db.OFFER_TAKEN, n_want=len(await candidates(o)))


async def open_places(now: datetime, scope: str | None = None) -> list:
    """Открытые места впереди, которые ещё свободны и кому-то подходят: [(место, желающие)].
    `scope` — журнал вошедшего (`visits.my_scope`): врачу только свои места, учётке без
    врача — ничьи. Порядок — по началу места, затем номер."""
    out = []
    for o in await db.offers_open():
        if o["slot_at"] <= now or (scope is not None and o["doctor_id"] != scope):
            continue
        if not await place_free(o):
            continue
        people = await candidates(o)
        if people:
            out.append((o, people))
    return out


async def notice_rows(since: datetime, now: datetime | None = None) -> list[dict]:
    """Места для колокольчика: освободились после `since`, ещё впереди, свободны и кому-то
    подходят. Новые сверху. `at` — когда место записано (не «сейчас»): повод неподвижен при
    неизменных данных. Имён пациентов нет."""
    out = []
    for o, people in await open_places(now or datetime.now(eng.TZ)):
        if o["created_at"] > since:
            out.append({"id": o["id"], "at": o["created_at"], "doctor_id": o["doctor_id"],
                        "doctor": o["doctor"], "starts_at": o["slot_at"], "minutes": int(o["slot_min"]),
                        "n": len(people)})
    out.sort(key=lambda r: (r["at"], r["id"]), reverse=True)
    return out


def place_words(r: dict) -> tuple[str, str]:
    """Заголовок и строка повода колокольчика о месте."""
    from .visits import when_words
    n = r["n"]
    who = "1 pacient vrea" if n == 1 else f"{n} pacienți vor" if n < 20 else f"{n} de pacienți vor"
    return (f"A apărut un loc liber {when_words(r['starts_at'])}",
            f"{who} mai devreme · {r['doctor']}, {r['minutes']} min.")


def want_words(r: dict) -> tuple[str, str]:
    """Заголовок и строка повода «Vreau»: место ждёт «Mută» стойки."""
    from .visits import when_words
    return (f"{r.get('name') or 'Pacientul'} vrea locul de {when_words(r['starts_at'])}",
            f"A cerut prin SMS · {r['doctor']}, {int(r['slot_min'])} min.")


def place_open(r: dict) -> str:
    """Куда ведёт повод: раздел «Locuri eliberate» главной, раскрытым."""
    return PLACES_OPEN


PLACES_OPEN = "/admin#locuri-eliberate"

ACK_DAYS = 30                  # окно строки чисел «Am citit și accept»


def _pacienti(n: int) -> str:
    # румынское «de» после 19: 20 de pacienți, но 101 pacienți
    return f"{n} de pacienți" if n % 100 == 0 or n % 100 >= 20 else f"{n} pacienți"


def ack_line(n: int, m: int, x: int) -> str:
    """Строка чисел окна «Am citit și accept»: сколько просили место SMS-ом за `ACK_DAYS` дней
    (`n`), скольких перенесла стойка (`m`) и через сколько минут в среднем (`x`). Нажатий не было
    — строки нет."""
    if n <= 0:
        return ""
    head = f"În ultimele {ACK_DAYS} de zile: "
    if n == 1:
        return head + ("1 pacient a cerut un loc prin SMS; "
                       + (f"recepția l-a mutat la {x} min după cerere." if m else "recepția nu l-a mutat."))
    tail = {0: "recepția nu a mutat niciunul.", 1: f"recepția a mutat 1 dintre ei, la {x} min după cerere."}
    return (head + f"{_pacienti(n)} au cerut un loc prin SMS; "
            + tail.get(m, f"recepția a mutat {m} dintre ei, în medie la {x} min după cerere."))


def day_start(now: datetime) -> datetime:
    """Начало дня клиники — граница «Mutări azi» и счёта желающих: меняется в полночь."""
    d = now.astimezone(eng.TZ).date()
    return datetime(d.year, d.month, d.day, tzinfo=eng.TZ)


def keep_since(now: datetime) -> datetime:
    return day_start(now) - timedelta(days=db.WAITLIST_KEEP_DAYS)
