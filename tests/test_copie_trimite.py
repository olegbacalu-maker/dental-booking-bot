"""Отправка копии: обрывы, сверка со списком сервера, возврат базы, прежние ключи, стирание, остановка программы."""
from __future__ import annotations

import asyncio
import itertools
import random
import shutil
import sys
import time
from dataclasses import replace
from datetime import timedelta

import test_copie as tc


class Ucis(BaseException):
    """Процесс убит: мимо всех `except Exception` программы."""


async def _omoara(w, after: int, landed: bool) -> bool:
    """Убить программу на `after`-м запросе копии, до или после записи на сервере; False — запросов оказалось меньше."""
    real, left = w.loop._net, [after]

    async def net(fn, *args, **kw):
        if not fn.__name__.startswith("copy_"):
            return await real(fn, *args, **kw)
        left[0] -= 1
        if left[0]:
            return await real(fn, *args, **kw)
        if landed:
            await real(fn, *args, **kw)
        raise Ucis

    w.loop._net = net
    try:
        await w.drain()
        return False
    except Ucis:
        return True
    finally:
        w.loop._net = real
        w.copy._watching(False)


async def _s_rupt(w) -> None:
    """Двадцать пять раз убита посреди отправки: после последнего старта сервер и картотека одинаковы, оглавление не врёт."""
    rnd = random.Random(20261228)
    await w.up()
    pids = [await w.patient(f"Proba {i}", 1 + i % 4) for i in range(8)]
    w.check("включилась", await w.copy.porneste("Dir Popa"), "copie_pornita")
    killed, wrong = 0, []
    for k in range(25):
        for _ in range(rnd.randint(1, 3)):
            pid, what = rnd.choice(pids), rnd.randrange(5)
            if what == 0:
                await w.db._execute("UPDATE patients SET name = ? WHERE id = ?", f"Proba {k} {rnd.randrange(9)}", pid)
            elif what == 1:
                await w.db.add_payment(pid, 50 + k, "cash", "")
            elif what == 2:
                await w.db.set_tooth(pid, rnd.randint(11, 18), "carie", f"n{k}", "")
            elif what == 3:
                await w.db._execute("DELETE FROM appointments WHERE id = (SELECT MIN(id) FROM appointments WHERE patient_id = ?)", pid)
            else:
                pids.append(await w.patient(f"Proba Nou {k}", rnd.randint(1, 6)))
        if k % 6 == 5:
            await w.db.delete_patient_fully(pids.pop(0))
        killed += await _omoara(w, rnd.randint(1, 6), rnd.random() < .5)
        await w.down()
        await w.up()
        if k % 5 == 4:
            await w.drain()
            wrong += await w.diverg()
    await w.drain()
    w.check("якорь: убита почти каждый раз", killed >= 20, True)
    w.check("расхождение 0 — и по дороге, и в конце", (wrong, await w.diverg()), ([], []))
    w.check("пометок не осталось, на экране «готово»", (await w.dirty(), w.copy.status()["stare"]), ([], "la_zi"))


async def _s_copie_veche(w) -> None:
    """Картотеку вернули из старой копии: после сверки на сервере ровно она, без единой карточки из «будущего»."""
    await w.up()
    keep = await w.patient("Proba Unu", 1)
    await w.db.add_payment(keep, 100, "cash", "")
    await w.on()
    await w.down()
    shutil.copy(w.d / "dental.db", w.d / "veche.db")
    await w.up()
    gone = await w.patient("Proba Viitor", 2)
    await w.db.add_payment(gone, 300, "card", "")
    await w.db._execute("UPDATE patients SET name = 'Proba Alt' WHERE id = ?", keep)
    await w.drain()
    w.check("якорь: на сервере новое", (sorted(w.fise()), await w.diverg()), (["Proba Alt", "Proba Viitor"], []))
    await w.down()
    for x in w.d.glob("dental.db*"):
        x.unlink()
    shutil.move(w.d / "veche.db", w.d / "dental.db")
    n = len(w.stand.states)
    await w.up()
    await w.drain()
    w.check("вернулось прежнее, лишнее стёрто", (sorted(w.fise()), w.names(2), w.body("cont", "cont", str(gone)), await w.diverg()),
            (["Proba Unu"], [], None, []))
    w.check("копию не начинали заново", [s for s in w.stand.states[n:] if s == ("prima", 0, 0)], [])


async def _s_server(w) -> None:
    """Сервер потерял файл, откатился или забыл копию: программа видит это сама, и «готово» возвращается только после неё."""
    await w.up()
    await w.patient("Proba Unu", 1)
    await w.patient("Proba Doi", 2)
    await w.on()
    w.stand.lose("e2")
    n = len(w.stand.states)
    await w.loop.tick()
    await w.drain()
    w.check("файл завели новый — всё уехало снова", (await w.diverg(), len(w.stand.lay)), ([], 8))
    w.check("и снова «готово»: без него сервер так и считал бы, что копия догоняет", (w.stand.states[-1][0], w.stand.stare), ("la_zi", "la_zi"))
    w.check("заново копию не начинали", ("prima", 0, 0) in w.stand.states[n:], False)

    extra = await w.patient("Proba Pierdut", 6)
    await w.db.add_payment(extra, 40, "cash", "")
    put = w.stand.copy_put
    w.stand.copy_put = lambda b: (put(b), (503, None))[1]
    await w.loop.tick()
    w.stand.copy_put = put
    w.check("якорь: пачка легла, а ответа не было", (w.names(6), bool(await w.dirty())), (["Proba Pierdut"], True))
    await w.db.delete_patient_fully(extra)
    await w.drain()
    w.check("стёртое, пока ответа не было, с сервера ушло", (w.names(6), await w.diverg()), ([], []))

    image, cur = (dict(w.stand.lay), dict(w.stand.pulses)), w.stand.cur
    await w.appt("Proba Trei", 3)
    await w.drain()
    w.stand.lay, w.stand.pulses, w.stand.cur = *map(dict, image), cur
    await w.loop.tick()
    await w.drain()
    w.check("вернули вчерашний файл — сошлось", (w.names(3), await w.diverg()), (["Proba Trei"], []))

    for run in ("в работе", "пока программа закрыта"):
        aid = await w.db._fetchval("SELECT id FROM appointments ORDER BY id LIMIT 1")
        image, cur = (dict(w.stand.lay), dict(w.stand.pulses)), w.stand.cur
        for text in ("Proba B", ""):
            await w.db._execute("UPDATE appointments SET comment = ? WHERE id = ?", text, aid)
            await w.drain()
        if run != "в работе":
            await w.down()
        w.stand.lay, w.stand.pulses, w.stand.cur = *map(dict, image), cur
        if run != "в работе":
            await w.up()
        await w.loop.tick()
        await w.drain()
        w.check(f"сервер вернулся к прежнему виду того же дня ({run}) — номер в оглавлении не новее карточки", await w.diverg(), [])

    w.stand.stare = "ramane"
    await w.loop.tick()
    w.check("сервер сам решил, что копия догоняет, а всё на месте — «готово» следующим проходом", w.stand.stare, "la_zi")

    w.stand.open.clear()
    w.stand.lay.clear()
    w.stand.epoca = "e3"
    await w.loop.tick()
    await w.drain()
    w.check("сервер забыл о копии — начата заново, а не выключена", (w.keys.pornita(), w.copy.status()["stare"], await w.diverg()), (True, "la_zi", []))

    real = w.stand.op_take
    w.stand.op_take = lambda b, dev: (lambda st, body: (st, {k: v for k, v in body.items() if k != "copie"}))(*real(b, dev))
    w.stand.open.clear()                # забыл между забором и пачкой: первой это скажет пачка
    await w.appt("Proba Patru", 4)
    await w.drain()
    w.stand.op_take = real
    w.check("то же слово, что у выключенной опции, — спросили, а не выключили", (w.keys.pornita(), w.names(4), await w.diverg()), (True, ["Proba Patru"], []))
    n = w.stand.lists
    await w.loop.tick()
    w.check("сошлось — список больше не читают", w.stand.lists, n)


async def _s_vechi(w) -> None:
    """С сервера уходят дни старше месяца, карточки прежнего поколения и прежнего корня; пометка снимается, когда ушли все."""
    await w.up()
    pid = await w.patient("Proba Unu", 1)
    await w.patient("Proba Doi", 2)
    await w.appt("Proba Vechi", -30)
    await w.db._execute("INSERT INTO payments(patient_id, amount_mdl, method, at) VALUES(?, 10, 'cash', ?)", pid, f"{w.day(-30)}T09:00:00+00:00")
    await w.on()
    old = {w.keys.id_of("zi:d2", "zi", w.day(-30)), w.keys.id_of("bani", "bani", w.day(-30))}
    w.check("якорь: день месячной давности на сервере", old <= set(w.stand.lay), True)
    real = w.cards.today
    w.cards.today = lambda: real() + timedelta(days=3)
    try:
        await w.down()
        await w.up()
        await w.drain()
        w.check("старше месяца — стёрты, хотя программу перезапускали", (old & set(w.stand.lay), await w.diverg()), (set(), []))
    finally:
        w.cards.today = real

    for what, change in (("поколение", lambda: w.keys.revoke("", "t_1", w.keys.nume_chei())), ("корень", w.keys.cheile_noi)):
        before = set(w.stand.lay) | set(w.stand.pulses)
        w.copy.DROP, seen, put = 3, [], w.stand.copy_put
        change()
        mine = [x["i"] for x in w.keys.nedus() if not x.get("scris")]

        def spy(b, put=put, seen=seen, mine=mine, before=before):
            out = put(b)
            seen.append((bool(set(mine) & {x["i"] for x in w.keys.nedus()}), len(before & (set(w.stand.lay) | set(w.stand.pulses)))))
            return out

        w.stand.copy_put = spy
        n = len(w.stand.states)
        await w.drain()
        w.stand.copy_put, w.copy.DROP = put, 2000
        w.check(f"{what}: прежних карточек и оглавлений нет", (before & (set(w.stand.lay) | set(w.stand.pulses)), await w.diverg()), (set(), []))
        w.check(f"{what}: пометка стояла, пока на сервере оставалась хоть одна прежняя",
                (bool(mine), [x for x in seen if x[1] and not x[0]], len([x for x in seen if x[1]]) > 2, w.keys.nedus()), (True, [], True, []))
        w.check(f"{what}: сервер на это время — «догоняет», потом «готово»", (w.stand.states[n][0], w.stand.states[-1][0]), ("ramane", "la_zi"))

    before = set(w.stand.lay) | set(w.stand.pulses)
    await w.down()
    (w.d / "app-copy.json").write_text("{", encoding="utf-8")
    await w.up()
    await w.drain()
    w.check("файл ключей испорчен: прежний корень с сервера ушёл, пометки нет",
            (before & (set(w.stand.lay) | set(w.stand.pulses)), w.keys.nedus(), await w.diverg()), (set(), [], []))


async def _s_strain(w) -> None:
    """Сервер захвачен: бесконечный список и файл, который меняется в каждом ответе, программу не занимают."""
    await w.up()
    await w.patient("Proba Unu", 1)
    await w.on()
    link, real, seq = w.copy.wire, w.stand.copy_list, itertools.count(1)

    def row(n: int) -> list:
        return [f"{n:022d}", next(iter(w.stand.lay.values()))["fp"], 1]

    fakes = {"пустая страница, а дальше ещё": lambda b: ([], f"{next(seq):022d}"),
             "то же место снова": lambda b: ([row(5)], f"{5:022d}"),
             "продолжение не с последней строки": lambda b: ([row(next(seq))], f"{10 ** 9:022d}"),
             "по порядку и без конца": lambda b: ([row(n) for n in (next(seq), next(seq))], f"{next(seq) - 1:022d}")}
    w.copy.ROWS = 40
    for what, fake in fakes.items():
        w.copy._run.update(until=0.0, verif=-w.copy.DAILY)
        asked = []

        def lie(b, fake=fake, asked=asked):
            asked.append(b["dupa"])
            rand, urm = fake(b)
            return 200, {"ok": True, "rand": rand, "urm": urm}
        w.stand.copy_list = lie
        for _ in range(12):
            await w.loop.tick()
        w.check(f"{what} — бросила и ждёт", (0 < len(asked) < 30, w.copy._aud["srv"], w.copy._run["go"], w.copy.status()["stare"]),
                (True, {}, False, link.OFFLINE))
    w.stand.copy_list = real
    w.copy._run["until"] = 0.0
    await w.drain()
    w.check("настоящий сервер вернулся — сошлось", await w.diverg(), [])

    lists, send = w.stand.lists, w.stand.copy_put

    def turn(b):
        w.stand.epoca = f"{next(seq):032x}"
        return send(b)
    w.stand.copy_put = turn
    for i in range(60):
        w.copy._run["puls"] = -w.copy.PULS
        await w.db._execute("UPDATE patients SET name = ? WHERE id = 1", f"Proba {i}")
        await w.loop.tick()
        while w.copy._walk and not w.copy._steps.done():
            await asyncio.sleep(0.01)
    w.check("файл меняется без конца — после пятого раза пауза", (w.stand.lists - lists <= 7, w.copy._run["until"] > time.monotonic() + 60), (True, True))
    w.stand.copy_put = send
    w.copy._run.update(until=0.0, moves=[])
    await w.drain()
    w.check("и снова сошлось", await w.diverg(), [])


async def _s_verif(w) -> None:
    """Сверка: порции не держат отправку, появившееся за это время не стирается, лишнее уходит, массовое в оглавление не идёт."""
    await w.up()
    pids = [await w.patient(f"Proba {i}", 1 + i % 3) for i in range(9)]
    await w.on()
    w.check("первая отправка: фиш в оглавлении нет", [r[0] for r in w.card("fise", "puls")["r"]], ["clinica|", "idx|"])
    await w.db.set_tooth(pids[0], 11, "carie", "", "")
    await w.drain()
    named = [r[0] for r in w.card("fise", "puls")["r"]]
    w.check("одна правка — одна фиша в оглавлении", named, ["clinica|", f"fisa|{pids[0]}", "idx|"])
    await w.down()
    await w.up()
    await w.drain()
    w.check("после перезапуска — то же", [r[0] for r in w.card("fise", "puls")["r"]], named)

    # на сервере чужое: фиша, которой у клиники нет, день, который вот-вот появится, и старый вид настоящей
    ghost = w.keys.seal_card("zi:d2", "zi", w.day(5), {"zi": w.day(5), "viz": []})
    w.stand.lay[ghost["id"]] = ghost
    alien, k = w.keys.seal_card("fise", "fisa", "999", {"id": 999, "n": "Proba Strain"}), w.keys.id_of("fise", "fisa", str(pids[1]))
    w.stand.lay[alien["id"]] = alien
    w.stand.lay[k] = w.keys.seal_card("fise", "fisa", str(pids[1]), {"id": pids[1], "n": "Proba Veche"})
    del w.stand.lay[w.keys.id_of("fise", "fisa", str(pids[2]))]
    w.stand.page = 4
    w.check("сами по себе они не видны", w.copy.status()["stare"], "la_zi")
    w.copy.PORTION, real, met, stood, past = 2, w.copy._portion, [], [], []
    hook, until = w.loop._hooks["copie"], time.monotonic() + 60

    def slow():
        # последняя порция ждёт конца прохода: на занятой машине сверка успевала кончиться раньше него
        if len(w.copy._walk) <= w.copy.PORTION and not past and time.monotonic() < until:
            return
        t0 = time.monotonic()
        real()
        met.append((t0, time.monotonic()))

    async def work(link):
        n = len(met)
        await hook.work(link)
        stood.append(len(met) - n)

    w.copy._portion = slow
    w.check("сверку просят кнопкой", await w.copy.verifica(), True)
    while w.copy._aud["st"] != "mers":
        await w.loop.tick()
    w.check("якорь: сверка идёт порциями", (bool(w.copy._walk), w.copy._steps.done()), (True, False))
    new = await w.patient("Proba Aparut", 5)      # день и фиша появились, пока сверка шла
    w.loop.attach("copie", replace(hook, work=work))
    await w.loop.tick()
    w.loop.attach("copie", hook)
    w.check("порция не держит проход: правка уехала посреди сверки", (w.names(5), bool(w.copy._walk), stood[0] < 3), (["Proba Aparut"], True, True))
    past.append(True)
    await w.drain()
    w.check("между порциями — пауза", min((b[0] - a[1] for a, b in itertools.pairwise(met)), default=0) > w.copy.REST / 2, True)
    w.check("появившееся на месте, чужое стёрто, старое и пропавшее — новые",
            (w.card("fise", "fisa", str(new))["n"], alien["id"] in w.stand.lay, await w.diverg()), ("Proba Aparut", False, []))
    w.check("страниц у списка было больше одной", w.stand.lists > 4, True)
    w.check("сверка была частями", len(met) >= 4, True)
    w.copy._portion, w.stand.page = real, 1500

    # пропала опора «что лишнее»: план картотеки сорвался
    ids, good = set(w.stand.lay), w.cards.KINDS["zi"]

    def torn(con, k, v):
        if k == "*" and w.copy._aud["st"] == "mers":
            raise ValueError("Proba Rupt")
        return good.plan(con, k, v)

    w.cards.kind("zi", good.build, good.tables, torn, good.rank)
    try:
        await w.copy.verifica()
        await w.drain()
        w.check("план сорвался — не стёрто ничего", (ids - set(w.stand.lay), w.copy.status()["nu_s_au_strans"]), (set(), ["*|"]))
    finally:
        w.cards.KINDS["zi"] = good
    w.copy._lost["*", ""] = ([], 0.0)
    await w.drain()
    w.check("удался — сошлось", (await w.diverg(), w.copy.status()["nu_s_au_strans"]), ([], []))


async def _s_oprire(w) -> None:
    """Остановка: сегодняшняя правка уезжает последней пачкой; молчащий сервер держит программу не дольше двух секунд."""
    await w.up()
    today = 0
    aid = await w.appt("Proba Azi", today, 23)
    await w.appt("Proba Maine", 1)
    await w.on()
    await w.db.set_status(aid, "cancelled")
    await w.db._execute("UPDATE patients SET name = 'Proba Alt'")
    n = len(w.stand.puts)
    await w.copy.inchide()
    w.check("одна пачка, и в ней только сегодня", ([(len(p["cards"]), len(p["puls"])) for p in w.stand.puts[n:]], w.zi(0)["viz"][0]["st"], w.names(1)),
            ([(1, 0)], "cancelled", ["Proba Maine"]))
    w.check("пометки остальных ждут старта", bool(await w.dirty()), True)
    await w.down()
    await w.up()
    await w.drain()
    w.check("после старта сошлось", await w.diverg(), [])

    await w.db.set_status(aid, "confirmed")
    real, kept = w.stand.copy_put, await w.dirty()
    w.stand.copy_put = lambda b: (time.sleep(6), real(b))[1]
    t0 = time.monotonic()
    await w.copy.inchide()
    took = time.monotonic() - t0
    w.check("сервер молчит — не дольше двух секунд", 1.0 < took < 2.6, True)
    w.check("пометка цела", (bool(kept), await w.dirty() == kept), (True, True))
    w.stand.copy_put = real
    said = [x for x in w.log.said if "last sending" in x]
    w.check("в логе — слово", (len(said) <= 1, [x for x in said if "Proba" in x]), (True, []))
    await asyncio.sleep(5)              # двойник дочитает прерванный запрос до сноса папки
    w.copy._run["link"] = None
    n = len(w.stand.puts)
    await w.copy.inchide()
    w.check("связи в этом запуске не было — не пробует", len(w.stand.puts), n)


def _lipsa(w) -> list[str]:
    """Пропажа глазами телефона: только по указателю, признаку `cont` и `gata`, без списка сервера."""
    if not (w.card("fise", "puls") or {}).get("gata"):
        return []
    out = []
    for pid, *_ in w.cauta() or []:
        fisa = w.card("fise", "fisa", str(pid))
        if fisa is None:
            out.append(f"fisa {pid}")
        elif fisa.get("cont") and w.card("cont", "cont", str(pid)) is None:
            out.append(f"cont {pid}")
    return out


async def _s_puls(w) -> None:
    """Оглавление не будит телефон без дела, а придержанную карточку телефон видит сам."""
    await w.up()
    pids = [await w.patient(f"Proba {i}", 1 + i % 3) for i in range(4)]
    await w.db.finance.add_payment(pids[0], 100, "cash", "")
    await w.on()

    async def spent(passes: int, step: float) -> tuple[int, int, int]:
        n, cur = len(w.stand.puts), w.stand.cur
        for _ in range(passes):
            w.copy._run["puls"] -= step
            await w.loop.tick()
        new = w.stand.puts[n:]
        return sum(bool(p["puls"]) for p in new), sum(len(p["cards"]) + len(p["del"]) for p in new), w.stand.cur - cur

    w.check("четыре минуты тишины — ни одного запроса", await spent(4, 60.0), (0, 0, 0))
    got = await spent(60, 60.0)
    w.check("час тишины — двенадцать оглавлений, ни одной карточки, счётчик копии стоит", (11 <= got[0] <= 12, *got[1:]), (True, 0, 0))
    w.copy._run["puls"] = time.monotonic()
    await w.db.set_tooth(pids[1], 11, "carie", "", "")
    got = await spent(4, 0.0)
    w.check("одна правка — одно оглавление", (got[0], got[1] > 0, got[2] > 0), (1, True, True))

    w.check("якорь: деньги есть у одного, пропажи нет", ([p for p in pids if w.card("fise", "fisa", str(p)).get("cont")], _lipsa(w)), ([pids[0]], []))
    for what, imya, pid in (("фишу", "fise", pids[2]), ("деньги", "cont", pids[0])):
        i = w.keys.id_of(imya, "fisa" if imya == "fise" else "cont", str(pid))
        held = w.stand.lay.pop(i)
        w.check(f"сервер придержал {what} — видно без его списка", _lipsa(w), [f"{'fisa' if imya == 'fise' else 'cont'} {pid}"])
        w.stand.lay[i] = held


async def _s_ocupat(w) -> None:
    """Стойка правит без остановки: первая отправка и сверка всё равно доходят до конца, а «готово» не врёт."""
    await w.up()
    pids = [await w.patient(f"Proba {i}", 1 + i % 3) for i in range(6)]
    post, edits, lost = w.copy._post, 0, 0

    async def busy(link, b, **net):
        nonlocal edits, lost
        if lost == 1 and b.cards and b.drop:
            w.stand.put_mode, lost = "lost", 2
        ok = await post(link, b, **net)
        w.stand.put_mode = "ok"
        if lost == 2:
            return ok
        edits += 1
        await w.db.set_tooth(pids[0], 11, "carie" if edits % 2 else "sanatos", str(edits), "")
        return ok

    async def passes(most: int = 25) -> int:
        """Сколько проходов до конца сверки; -1 — не кончилась."""
        for i in range(most):
            await w.loop.tick()
            while w.copy._walk and not w.copy._steps.done():
                await asyncio.sleep(0.01)
            if not w.copy._aud["st"]:
                return i
        return -1

    w.copy.PACE, w.copy._post = 0.0, busy
    w.check("включилась", await w.copy.porneste("Dir Popa"), "copie_pornita")
    got = await passes()
    w.check("первая отправка дошла до конца, хотя правки не кончались", (got >= 0, bool(await w.dirty()), edits > 2), (True, True, True))
    w.check("«готово» сказано, и на сервере все фиши", (w.stand.states[-1][0], len(w.fise())), ("la_zi", len(pids)))

    alien = w.keys.seal_card("fise", "fisa", "999", {"id": 999, "n": "Proba Strain"})
    w.stand.lay[alien["id"]] = alien
    lost = 1
    await w.copy.verifica()
    w.check("сверка дошла до конца", await passes() >= 0, True)
    w.check("и чужое стёрто", alien["id"] in w.stand.lay, False)
    w.copy._post = post
    await w.drain()
    w.check("якорь: терялся ответ на пачку, где и правка, и стирание лишнего", lost, 2)
    w.check("правки кончились — сошлось", await w.diverg(), [])

    w.copy.BUILDS, builds = 1, w.copy.BUILDS
    for pid in pids:
        await w.db.set_tooth(pid, 13, "carie", "", "")
    w.stand.stare = "ramane"
    await w.loop.tick()
    w.check("досылка правок «готово» не держит", (bool(w.copy._queue), w.stand.stare), (True, "la_zi"))
    w.copy.BUILDS = builds
    await w.drain()

    await w.down()
    for pid in pids:                    # сервер вернулся к старому виду фиш
        card = w.keys.seal_card("fise", "fisa", str(pid), {"id": pid, "n": "Proba Veche"})
        w.stand.lay[card["id"]] = card
    await w.up()
    await w.copy.verifica()
    w.copy.BUILDS = 1
    w.check("сверка кончилась (фиши на сервере старые)", await passes(60) >= 0, True)
    left = [int(i[2]) for i in w.copy._queue if i[1] == "fisa"]
    gone = left[0] if left else pids[-1]
    pids.remove(gone)
    await w.db.delete_patient_fully(gone)
    w.copy.BUILDS = builds
    await w.drain()
    w.check("стёрли пациента, чью фишу сверка ещё не довезла, — с сервера ушла", (str(gone) in w.fise(), await w.diverg()), (False, []))

    # фиша изменена и ждёт прохода, когда до неё дошла порция: что лежит на сервере, программа ещё не знает
    for how in ("ждёт прохода", "ждать не пришлось"):
        gone = pids.pop()
        await w.down()
        await w.up()
        await w.copy.verifica()
        w.copy.BUILDS = 1
        if how == "ждёт прохода":
            await w.db.set_tooth(gone, 12, "carie", "", "")
        while w.copy._aud["st"] in ("lista", "plan", "") and not w.copy._walk:
            await w.loop.tick()
        if how != "ждёт прохода":
            await w.db.set_tooth(gone, 12, "carie", "", "")
        w.check(f"сверка кончилась ({how})", await passes(60) >= 0, True)
        await w.db.delete_patient_fully(gone)
        w.copy.BUILDS = builds
        await w.drain()
        w.check(f"стёрли пациента, чья фиша {how}, — с сервера ушла", (str(gone) in w.fise(), await w.diverg()), (False, []))

    async def lasts(pace: float, n: int) -> float:
        """Сколько секунд идёт проход после правки `n` фиш."""
        for pid in pids[:n]:
            await w.db.set_tooth(pid, 14, "carie", str(pace), "")
        w.copy.PACE, at = pace, time.monotonic()
        await w.loop.tick()
        w.copy.PACE, at = 0.0, time.monotonic() - at
        return at

    w.copy.wire.CARD_MAX, most = 1, w.copy.wire.CARD_MAX
    w.check("между пачками — пауза", await lasts(0.7, 2) >= 0.7, True)
    w.copy.wire.CARD_MAX = most
    await w.drain()
    said = dict(w.stand.pulses)
    w.check("одна правка паузы не ждёт", await lasts(5.0, 1) < 4.0, True)
    w.check("и телефон о ней узнал тем же проходом", w.stand.pulses != said, True)


SCENES = {"rupt": _s_rupt, "copie_veche": _s_copie_veche, "server": _s_server, "vechi": _s_vechi, "verif": _s_verif, "oprire": _s_oprire,
          "puls": _s_puls, "strain": _s_strain, "ocupat": _s_ocupat}
suite_rupt, suite_copie_veche, suite_server, suite_vechi, suite_verif, suite_oprire, suite_puls, suite_strain, suite_ocupat = (tc._scene(n, SCENES, __file__) for n in SCENES)

if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        tc._worker(sys.argv[2], sys.argv[3], SCENES)
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Copia\"")
        sys.exit(2)
