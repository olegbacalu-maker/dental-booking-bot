"""Касса на телефоне директора сходится со статистикой программы; экран телефона на тех же днях — `cloud/tests/test_ziua.py`."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta

import harness
import test_copie as tc

KASA = json.loads((harness.FIXTURES / "kasa_telefon.json").read_text(encoding="utf-8"))


async def _s_kasa(w) -> None:
    """Возвраты, оплаты у полуночи, перевод часов, неделя через границу месяца."""
    await w.up()
    from app.modules.stats import model
    vederi = [(datetime.fromisoformat(v["acum"]).astimezone(w.eng.TZ), v) for v in KASA["vederi"]]
    w.cards.today = lambda: vederi[-1][0].date()
    pid = await w.patient("Proba Unu")
    for at, suma, met in KASA["plati"]:
        await w.db._insert("INSERT INTO payments(patient_id, amount_mdl, method, note, taken_by, at) VALUES(?, ?, ?, '', '', ?)", pid, suma, met, at)
    await w.on()
    days = [w.day(-n) for n in range(w.cards.BACK, -1, -1)]
    got = {d: w.body("bani", "bani", d) for d in days}
    w.check("якорь: дней столько, сколько в месяце, и оплаты есть", (len(days), days[0], len(KASA["zile"])), (32, "2027-03-01", 8))
    w.check("карточки дней: возврат вычтен, полночь — по часам клиники, день «взяли и вернули» — ноль, а не пустота",
            {d: b["total"] for d, b in got.items() if b}, KASA["zile"])
    for now, v in vederi:
        for k in ("azi", "sapt", "luna"):
            d1, d2, suma = v[k]
            kpi = next(x for x in (await model.build(date.fromisoformat(d1), date.fromisoformat(d2), now))["board"]["kpis"] if x["key"] == "incasari")
            zile = [str(date.fromisoformat(d1) + timedelta(days=i)) for i in range((date.fromisoformat(d2) - date.fromisoformat(d1)).days + 1)]
            w.check(f"{v['azi'][0]}, {k}: «Încasări» программы, сумма карточек и образец — одно число",
                    (kpi["value"], sum((got[d] or {"total": 0})["total"] for d in zile)), (suma, suma))
    w.check("месяц телефона — тот же период, что «Luna asta» программы",
            [next([str(a), str(b)] for k, _n, a, b in model.preset_list(now.date()) if k == "luna") for now, _ in vederi], [v["luna"][:2] for _, v in vederi])


SCENES = {"kasa": _s_kasa}
suite_kasa = tc._scene("kasa", SCENES, __file__)

if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        tc._worker(sys.argv[2], sys.argv[3], SCENES)
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Copia\"")
        sys.exit(2)
