"""Опция «телефон сотрудника»: право и сроки, число людей, приложение, письмо и стирание, кабинет, админка, шаг схемы 37."""
import hashlib
import json
import pathlib
import re
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from harness import CLOUD, FIX, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import (  # noqa: E402
    config, copii, db, jobs, license, mail, modele, oameni, optiune, payments, phones, revoke, terms, tiers, views)
from test_branches import DIRECTOR, _enter, _letters, _register, _sql  # noqa: E402
from test_catalog import NOW, _clinic, _mem, _msg, _row  # noqa: E402
from test_cereri import K1, KINDS, _post, _prog  # noqa: E402
from test_contracts import _pdf, _upload  # noqa: E402
from test_copii import base, body, card, stare, voie  # noqa: E402
from test_phones import link, om_nou, on, optiune_da, ready, switched  # noqa: E402

DAY = timedelta(days=1)
PDF = "acord-copie-2026-12-27.pdf"
WAY = "/cont/telefon/acord"


def _z(at: datetime) -> str:
    return at.strftime(db.TS)


def _sub(**over) -> dict:
    """Строка подписки для чистых функций `tiers`."""
    return {"plan": "standard", "tier": "premium", "valid_until": _z(NOW + 30 * DAY), "grace_days": 14, "copie": 0, "copie_rest": "[]",
            "copie_gratie": 0, **over}


def _paid(sub: dict, n: int, now: datetime, days: int = 30, **over) -> dict:
    """Подписка после оплаты ещё одного срока с `n` людьми: столбцы опции — от `copie_dupa`, срок — как у `confirm`."""
    end = max(db.parse_ts(sub["valid_until"]), now) + days * DAY
    return {**sub, "plan": "standard", "grace_days": 14, **tiers.copie_dupa(sub, n, now), "valid_until": _z(end), **over}


@contextmanager
def _sign():
    """Ключ подписи этому процессу: выдача файла и смена варианта без него отказывают."""
    was = config.LICENSE_KEY, config.LICENSE_KID, license._key
    config.LICENSE_KEY, config.LICENSE_KID, license._key = str(FIX / "test-key.json"), "test-1", None
    try:
        yield
    finally:
        config.LICENSE_KEY, config.LICENSE_KID, license._key = was


def _when(sub: dict, *days: int) -> list[int]:
    return [tiers.persoane(sub, NOW + d * DAY) for d in days]


@contextmanager
def _acord(name: str = PDF):
    """Приложение выложено поставщиком; даёт папку с ним."""
    was = config.ACORD_COPIE
    with tempfile.TemporaryDirectory(prefix="dp_acord_") as d:
        p = pathlib.Path(d) / name
        p.write_bytes(_pdf("ACORD"))
        config.ACORD_COPIE = str(p)
        try:
            yield p
        finally:
            config.ACORD_COPIE = was


def _st(con, days: float, cid: str = "c1") -> str:
    return optiune.drept(con, _row(con, cid), NOW + days * DAY)["st"]


def suite_drept(res: Result) -> None:
    """Каждая строка права: оплачено, льгота, закрыто, стёрто, опции не было; отзыв, архив, «Вернуть»."""
    with _mem() as con, on():
        _clinic(con)
        res.check("опции не было", optiune.drept(con, _row(con), NOW), {"st": "nu_e", "pana_la": None, "inchis_la": None, "sterge_la": None})
        optiune_da(con, n=5)
        d = optiune.drept(con, _row(con), NOW)
        res.check("оплачена: до конца срока, плюс льгота, плюс 30 дней",
                  (d["st"], d["pana_la"], d["inchis_la"], d["sterge_la"]), ("platita", NOW + 30 * DAY, NOW + 44 * DAY, NOW + 74 * DAY))
        res.check("копию не включали: срок вышел — стирать нечего", [_st(con, d) for d in (0, 29, 30, 43, 44, 90)],
                  ["platita", "platita", "gratie", "gratie", "nu_e", "nu_e"])
        con.execute("INSERT INTO copii(clinic_id, kid, loc, stare) VALUES('c1', 'k', 'x', 'la_zi')")
        optiune.pornita(con, "c1", NOW)
        res.check("включена: после льготы закрыта, а копия лежит", [_st(con, d) for d in (0, 29.9, 30, 43.9, 44, 90)],
                  ["platita", "platita", "gratie", "gratie", "suspendata", "suspendata"])
        res.check("слово двери: `opt_off` — только когда копии нет", [optiune.refuz(con, _row(con), NOW + d * DAY) for d in (0, 40, 44)],
                  ["", "", "opt_neplatit"])
        optiune.pornita(con, "c1", NOW + 5 * DAY)
        res.check("день первого включения не двигается", con.execute("SELECT on_at FROM copie_opt").fetchone()[0], _z(NOW))

        con.execute("UPDATE subscriptions SET valid_until=?", (_z(NOW + 60 * DAY),))
        res.check("заплатили — снова оплачена, ни одной записи об этом не надо", _st(con, 44), "platita")
        con.execute("UPDATE clinics SET revoked_at=?", (_z(NOW + 10 * DAY),))
        d = optiune.drept(con, _row(con), NOW + 10 * DAY)
        res.check("отзыв: закрыта в тот же день, без льготы, 30 дней — от него", (_st(con, 9), d["st"], d["inchis_la"], d["sterge_la"]),
                  ("platita", "suspendata", NOW + 10 * DAY, NOW + 40 * DAY))
        con.execute("UPDATE clinics SET revoked_at=NULL, archived_at=?", (_z(NOW + 10 * DAY),))
        res.check("архив закрывает так же", (_st(con, 9), _st(con, 10)), ("platita", "suspendata"))
        con.execute("UPDATE clinics SET archived_at=NULL")
        res.check("«Вернуть» — всё как было", _st(con, 10), "platita")

        con.execute("UPDATE copii SET loc='', stare=''")
        res.check("копию выключил директор — право осталось", _st(con, 10), "platita")
        res.check("срок вышел, копии уже нет", (_st(con, 80), optiune.refuz(con, _row(con), NOW + 80 * DAY)), ("stearsa", "opt_off"))
        con.execute("UPDATE copii SET loc='x', stare='la_zi'")
        con.execute("UPDATE subscriptions SET copie=0, copie_rest='[]', copie_gratie=0")
        d = optiune.drept(con, _row(con), NOW + 40 * DAY)
        res.check("копия лежит, а срока нет нигде: закрыта, месяц от включения", (d["st"], d["inchis_la"], d["sterge_la"]),
                  ("suspendata", NOW, NOW + 47 * DAY))
        for name, sql in (("дня включения нет", "UPDATE copie_opt SET on_at=NULL"), ("строки опции нет", "DELETE FROM copie_opt")):
            con.execute(sql)
            born = db.parse_ts(_row(con)["created_at"])
            res.check(f"{name}, а копия лежит: закрыта с дня клиники, день не едет за «сейчас»",
                      [optiune.drept(con, _row(con), NOW + d * DAY)["inchis_la"] for d in (0, 40)], [born, born])
        at = max(NOW, born) + 40 * DAY
        con.execute("UPDATE clinics SET email='clinica@exemplu.test'")
        res.ok("и письмо уходит", optiune.scrisoare(con, _row(con), at) is not None and not optiune.e_timpul(con, _row(con), at))
        optiune.anuntat(con, "c1", at)
        res.check("и через неделю после него копию сотрут", [optiune.e_timpul(con, _row(con), at + d * DAY) for d in (6, 7)], [False, True])


def suite_pornita(res: Result) -> None:
    """День включения пишет сама дверь копии — единственная, что её заводит."""
    with _mem() as con, on():
        ready(con)
        res.check("копия заведена — и день включения записан", (stare(con, now=NOW), con.execute(
            "SELECT o.on_at FROM copii k LEFT JOIN copie_opt o ON o.clinic_id=k.clinic_id WHERE k.loc<>''").fetchone()[0]), ("prima", _z(NOW)))
    code = "".join(p.read_text(encoding="utf-8") for p in sorted((CLOUD / "app").glob("*.py")))
    res.check("файл копии заводит одна дверь", len(re.findall(r"INTO copii\([^)]*\bloc\b", code)), 1)


def suite_drept_real(res: Result) -> None:
    """Настоящий отзыв и «Вернуть»: срок в подписке при отзыве — «сейчас», а право возвращается прежним; в файле лицензии опции нет."""
    with base(), on(), _sign(), db.connect(immediate=True) as con:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        _clinic(con)
        optiune_da(con, n=5)
        con.execute("UPDATE clinics SET idno='1234567890122'")
        con.execute("INSERT INTO copii(clinic_id, kid, loc, stare) VALUES('c1', 'k', 'x', 'la_zi')")
        license.issue(con, _row(con), "standard", now + 40 * DAY, now + 54 * DAY, "проба", "olga")
        was = optiune.drept(con, _row(con), now)
        claim = json.dumps(license.features(con.execute("SELECT * FROM subscriptions").fetchone(), now + 54 * DAY, now))
        res.ok("в файле лицензии опции нет", "copie" not in claim and "telefon" not in claim, claim)
        res.check("отозвано", revoke.revoke(con, _row(con), "проба", revoke.CONFIRM_WORD, "olga"), "")
        shut = optiune.drept(con, _row(con), now + timedelta(seconds=30))
        res.check("закрыта сразу", (was["st"], shut["st"], shut["inchis_la"] - now < timedelta(minutes=1)), ("platita", "suspendata", True))
        revoke.restore(con, _row(con), "ошибка", "olga")
        res.check("возвращена — прежние дни", optiune.drept(con, _row(con), now), was)


def suite_numar(res: Result) -> None:
    """Сколько людей: каждая смена числа — внутри варианта, между ними, из пробного, дважды вниз."""
    res.check("пары «вариант и число» — ровно эти", tiers.LOCURI, {"basic": (1, 5), "plus": (1, 5), "premium": (10,)})
    five, ten = _sub(tier="basic", copie=5), _sub(copie=10)
    res.check("5 → 1 внутри Basic: пятеро до конца срока, потом один", _when(_paid(five, 1, NOW), 0, 29, 30, 59), [5, 5, 1, 1])
    res.check("1 → 5: сразу", _when(_paid(_sub(tier="basic", copie=1), 5, NOW), 0, 30), [5, 5])
    res.check("Premium → Basic на 5: десять до конца срока", _when(_paid(ten, 5, NOW, tier="basic"), 0, 29, 30), [10, 10, 5])
    res.check("Premium → Basic на 1: десять до конца срока", _when(_paid(ten, 1, NOW, tier="basic"), 0, 29, 30), [10, 10, 1])
    res.check("Basic → Plus при той же ступени — столько же", _when(_paid(five, 5, NOW, tier="plus"), 0, 30, 59), [5, 5, 5])
    trial = _sub(plan="trial", tier="plus", grace_days=3)
    res.check("пробный → 1: до конца пробного трое", _when(_paid(trial, 1, NOW, tier="basic"), 0, 29, 30), [3, 3, 1])
    res.check("пробный → 5: пятеро сразу", _when(_paid(trial, 5, NOW, tier="basic"), 0, 30), [5, 5])
    res.check("пробный уже кончился → 1: один сразу", _when(_paid({**trial, "valid_until": _z(NOW - DAY)}, 1, NOW), 0), [1])
    down = _paid(ten, 1, NOW, tier="basic")
    res.check("Premium → 1, среди срока 5: десять живут до своего дня", _when({**down, **tiers.copie_dupa(down, 5, NOW + 3 * DAY)}, 3, 29, 30),
              [10, 10, 5])
    twice = _paid(_paid(five, 1, NOW), 0, NOW)
    res.check("5 → 1 → без опции, всё вперёд: каждому числу — свой оплаченный день", (_when(twice, 0, 29, 30, 59), tiers.copie_pana(twice)),
              ([5, 5, 1, 1], NOW + 60 * DAY))
    gone = _paid(five, 0, NOW)
    res.check("продлили без опции: до конца прежнего срока, льгота прежняя", (tiers.copie_pana(gone), gone["copie_gratie"], _when(gone, 0, 35)),
              (NOW + 30 * DAY, 14, [5, 5]))
    res.check("ещё раз без опции — прежний конец живёт", tiers.copie_pana(_paid(gone, 0, NOW)), NOW + 30 * DAY)
    left = _paid(trial, 0, NOW)
    res.check("из пробного без опции — его три дня льготы, а не четырнадцать", (tiers.copie_pana(left), left["copie_gratie"]), (NOW + 30 * DAY, 3))
    back = _paid({**gone, "valid_until": _z(NOW + 60 * DAY)}, 5, NOW + 50 * DAY)
    res.check("вернулись к опции — остаток и его льгота стёрты", (back["copie"], back["copie_rest"], back["copie_gratie"]), (5, "[]", 0))
    res.check("опции не было и нет", (_paid(_sub(), 0, NOW)["copie_rest"], tiers.persoane(_sub(), NOW), tiers.copie_pana(_sub()), tiers.persoane(None, NOW)),
              ("[]", 0, None, 0))

    # остаток: деньги за дни до чужой даты, а не до конца срока
    far = _sub(tier="basic", valid_until=_z(NOW + 60 * DAY))
    late = {**far, **tiers.copie_dupa(far, 5, NOW, NOW + 20 * DAY)}
    res.check("остаток пришёл, а абонемент продлён без опции: право до его даты, льгота — после неё",
              (late["copie"], [tiers.copie_la(late, NOW + d * DAY) for d in (0, 19, 20, 59)], tiers.copie_pana(late), late["copie_gratie"]),
              (0, [5, 5, 0, 0], NOW + 20 * DAY, 14))
    same = {**_sub(tier="basic", copie=1), **tiers.copie_dupa(_sub(tier="basic", copie=1), 5, NOW, NOW + 30 * DAY)}
    res.check("остаток 1 → 5, срок тот же: пятеро до конца, ступеней нет", (same["copie"], same["copie_rest"]), (5, "[]"))
    mid = {**far, "copie": 1, **tiers.copie_dupa({**far, "copie": 1}, 5, NOW, NOW + 20 * DAY)}
    res.check("остаток 1 → 5, срок продлён на одного: пятеро до даты, потом один, льготы между ними нет",
              ([tiers.copie_la(mid, NOW + d * DAY) for d in (0, 19, 20, 59, 60)], mid["copie_gratie"]), ([5, 5, 1, 1, 0], 0))
    res.check("остаток пришёл после своей даты — прав не прибавил", tiers.copie_dupa(far, 5, NOW, NOW - DAY),
              {"copie": 0, "copie_rest": "[]", "copie_gratie": 0})
    two = {**gone, "valid_until": _z(NOW + 60 * DAY)}
    res.check("остаток короче прежнего права его не отнимает и льготы не меняет",
              (tiers.copie_pana({**two, **tiers.copie_dupa({**two, "copie_gratie": 3}, 5, NOW, NOW + 10 * DAY)}),
               tiers.copie_dupa({**two, "copie_gratie": 3}, 5, NOW, NOW + 10 * DAY)["copie_gratie"]), (NOW + 30 * DAY, 3))
    res.check("оплачено на день: ступени по датам, льгота не в счёт", [tiers.copie_la(twice, NOW + d * DAY) for d in (0, 29, 30, 59, 60)], [5, 5, 1, 1, 0])
    res.check("и у клиники без подписки, и в пробном", (tiers.copie_la(None, NOW), tiers.copie_la(trial, NOW), tiers.copie_la(trial, NOW + 30 * DAY)), (0, 3, 0))

    bad = [_sub(copie_rest=x) for x in ("", "{", "null", "5", "[5]", '[[5]]', '[["x", "y"]]', '[[5, "завтра"], [1, "2027-01-01T00:00:00Z"]]')]

    def read(x: dict):
        try:
            return tiers.copie_rest(x), tiers.persoane(x, NOW), tiers.copie_pana(x)
        except Exception as e:  # noqa: BLE001 — падение и есть предмет проверки
            return repr(e)
    res.check("испорченный остаток — остатка нет, без падения", [read(x) for x in bad],
              [([], 0, None)] * len(bad))
    old = _sub(copie_rest=json.dumps([[10, _z(NOW - 40 * DAY)], [5, _z(NOW - 5 * DAY)]]), copie_gratie=14)
    res.check("прошедшие ступени убраны, последняя у ушедшего держит льготу", json.loads(_paid(old, 0, NOW)["copie_rest"]), [[5, _z(NOW - 5 * DAY)]])
    res.check("а с опцией уходят все", _paid(old, 1, NOW)["copie_rest"], "[]")

    with _mem() as con, on():
        ready(con, tier="basic", days=30)
        con.execute("UPDATE subscriptions SET copie_rest='{'")
        res.check("забор клиники с испорченным остатком отвечает", copii.fata(con, _row(con), NOW)["max"], tiers.persoane(con.execute("SELECT * FROM subscriptions").fetchone(), NOW))

    with _mem() as con, on():
        ready(con, tier="basic", days=30)
        con.execute("UPDATE subscriptions SET copie=5")
        sub = con.execute("SELECT * FROM subscriptions").fetchone()
        for col, v in tiers.copie_dupa(sub, 1, NOW).items():
            con.execute(f"UPDATE subscriptions SET {col}=?", (v,))
        con.execute("UPDATE subscriptions SET valid_until=?", (_z(NOW + 60 * DAY),))
        res.check("двери телефона считают так же: пятеро до дня, потом один",
                  [oameni.locuri(con, "c1", NOW + d * DAY) for d in (0, 29, 30)], [5, 5, 1])
        res.check("промежуточная ступень — не конец права: опция оплачена, льгота не идёт", [_st(con, d) for d in (29, 30, 59)], ["platita"] * 3)


def suite_proba(res: Result) -> None:
    """Пробный: трое, без приложения нельзя, конец, три дня льготы; выключатель; у прошедшего права нет."""
    with _mem() as con, on(), _acord():
        ready(con, days=10)
        con.execute("DELETE FROM copie_opt")
        con.execute("UPDATE subscriptions SET plan='trial', tier='plus', copie=0, grace_days=3")
        res.check("без приложения — `no_acord`, места — три", (stare(con), copii.permis(con, _row(con), NOW)),
                  ("no_acord", {"on": True, "acord": False, "max": 3}))
        res.check("приняли — включается", (optiune.accepta(con, _row(con), "27.12.2026", "Director", "", "x"), stare(con)), ("acord_ok", "prima"))
        res.check("конец, три дня, закрыто", [_st(con, d) for d in (9.9, 10, 12.9, 13)], ["platita", "gratie", "gratie", "suspendata"])
        was, tiers.PROBA_COPIE = tiers.PROBA_COPIE, False
        try:
            con.execute("UPDATE copii SET loc='', stare=''")
            res.check("выключатель пробного: права нет, и включить нельзя", (_st(con, 0), stare(con), copii.permis(con, _row(con), NOW)["on"]),
                      ("nu_e", "opt_off", False))
        finally:
            tiers.PROBA_COPIE = was
        con.execute("UPDATE subscriptions SET plan='standard', valid_until=?", (_z(NOW + 40 * DAY),))
        res.check("пробный прошёл, опции не купили — права нет", (stare(con), copii.permis(con, _row(con), NOW)["on"]), ("opt_off", False))


def suite_acord(res: Result) -> None:
    """Приложение: без него копии нет, принять можно только прочитанное, акт — свой и не заменяет условий."""
    with _mem() as con, on():
        ready(con)
        con.execute("DELETE FROM copie_opt")
        con.execute("DELETE FROM terms_acceptances")
        take = lambda v="27.12.2026": optiune.accepta(con, _row(con), v, "Ion Rusu", "203.0.113.7", "d@x.md")      # noqa: E731
        res.check("не выложено — принять нечего", (take(), stare(con)), ("acord_lipsa", "no_acord"))
        with _acord("acord-copie-2026-12-26.pdf"):
            res.check("выложена версия старее нужной — как нет", take("26.12.2026"), "acord_lipsa")
        with _acord() as pdf:
            res.check("на странице стояла другая версия", (take("01.01.2026"), take(""), con.execute("SELECT count(*) FROM terms_acceptances").fetchone()[0]),
                      ("acord_vechi", "acord_vechi", 0))
            res.check("принято", (take(), stare(con)), ("acord_ok", "prima"))
            act = optiune.acord(con, "c1")
            res.check("акт: версия, кто, источник, отпечаток файла", (act["version"], act["actor"], act["ip"], act["source"], act["terms_sha256"]),
                      ("27.12.2026", "Ion Rusu", "203.0.113.7", "copie", hashlib.sha256(pdf.read_bytes()).hexdigest()))
            take()
            res.check("нажали дважды — акт один", con.execute("SELECT count(*) FROM terms_acceptances").fetchone()[0], 1)
            res.check("акт о копии — не принятые условия", terms.latest(con, "c1"), "")
        with _acord("acord-copie-2027-02-01.pdf"):
            res.check("вышла новая версия — прежней достаточно, пока её не подняли", (voie(con), copii.permis(con, _row(con), NOW)["acord"]), ("prima", True))
            was, optiune.ACORD_DIN = optiune.ACORD_DIN, "01.02.2027"
            try:
                res.check("подняли — копия ждёт приложения, но не стёрта",
                          (voie(con), con.execute("SELECT stare FROM copii").fetchone()[0], take("01.02.2027"), voie(con)),
                          ("no_acord", "prima", "acord_ok", "prima"))
            finally:
                optiune.ACORD_DIN = was
        res.check("версий принято две, условий — ни одной", (con.execute("SELECT count(*) FROM terms_acceptances").fetchone()[0], terms.latest(con, "c1")), (2, ""))

        # чужой акт или акт об условиях приложения не заменяет
        con.execute("INSERT INTO terms_acceptances(id, clinic_id, version, at, source) VALUES('a_pay','c1','27.12.2026','2026-12-28T00:00:00Z','pay')")
        con.execute("UPDATE copie_opt SET acord_id='a_pay'")
        res.check("акт об условиях вместо приложения", voie(con), "no_acord")


def suite_usi(res: Result) -> None:
    """Слова программе и телефону по состояниям; закрытый раздел — «ждать», а не «выключено»."""
    with base(), on(), _acord(), db.connect(immediate=True) as con:
        ready(con, days=30)
        pid, _ = link(con)
        stare(con)
        clinic = lambda: _row(con)      # noqa: E731

        def tel(days: float) -> str:
            con.execute("UPDATE phones SET seen_at=?", (_z(NOW + days * DAY),))      # телефоном пользуются: срок простоя — не об этом
            row = con.execute("SELECT * FROM phones WHERE id=?", (pid,)).fetchone()
            return phones.problem(con, row, NOW + days * DAY)

        def new(days: float) -> str:
            return phones.link_new(con, clinic(), {"kid": K1["kid"], "role": "director", "om": om_nou()}, NOW + days * DAY)[1].get("code")
        res.check("льгота: программа пишет, телефон открыт", (voie(con, now=NOW + 40 * DAY), tel(40) in ("", "se_verifica")), ("prima", True))
        # лицензия живёт, опция — нет
        con.execute("UPDATE subscriptions SET valid_until=?, copie=0, copie_rest=?, copie_gratie=14", (_z(NOW + 400 * DAY), json.dumps([[10, _z(NOW + 30 * DAY)]])))
        res.check("ушла с опции: до своего дня и льготы открыто, дальше закрыто", [tel(d) in ("", "se_verifica") for d in (29, 43, 44)], [True, True, False])
        res.check("закрыто: программе и телефону — не оплачено, новый телефон не подключить",
                  (voie(con, now=NOW + 50 * DAY), stare(con, "la_zi", now=NOW + 50 * DAY), tel(50), new(50)), ("opt_neplatit",) * 4)
        res.check("погасить копию можно и закрытой", stare(con, "se_sterge", now=NOW + 50 * DAY), "se_sterge")
        res.check("после этого копии нет: программе — выключено; телефон отключён без смены ключей",
                  (voie(con, now=NOW + 50 * DAY), con.execute("SELECT off_at IS NOT NULL, why FROM phones WHERE id=?", (pid,)).fetchone()[:]),
                  ("opt_off", (1, phones.VECHI)))
        con.execute("UPDATE subscriptions SET copie=10, copie_rest='[]'")
        res.check("включил снова — работает", (stare(con), voie(con)), ("prima", "prima"))
        con.execute("DELETE FROM copie_opt")
        res.check("без приложения: программе — `no_acord`, новому телефону тоже", (voie(con), new(0)), ("no_acord", "no_acord"))
        phones.ON = False
        res.check("раздел закрыт, копия лежит: программе — ждать", (voie(con), stare(con)), ("opt_inchis", "opt_inchis"))
        res.check("и код не из тех, по которым снимают пометки", copii.HTTP["opt_inchis"] >= 500, True)
        phones.ON = True


class _Post:
    """Почта задачи: письма в список, по просьбе — отказ."""

    def __init__(self):
        self.letters, self.fail = [], False

    def __call__(self, to, subject, text, *files):
        if self.fail:
            raise OSError("smtp")
        self.letters.append((to, subject, text))
        return "outbox"


def suite_termen(res: Result) -> None:
    """Письмо на 23-й день, стирание на 30-й; письмо поздно — 7 дней от него; без письма не стирается; заплатили — цело."""
    def scene(email: str = "clinica@exemplu.test"):
        with db.connect(immediate=True) as con:
            for t in ("copie_opt", "copii", "phone_links", "phones", "app_keys", "oameni", "audit"):
                con.execute(f"DELETE FROM {t}")
            con.execute("DELETE FROM terms_acceptances")
            con.execute("DELETE FROM subscriptions")
            con.execute("DELETE FROM clinics")
            ready(con, days=0)
            con.execute("UPDATE clinics SET email=?", (email,))
            pid, _ = link(con, now=NOW)
            stare(con, now=NOW)
            depot = con.execute("SELECT loc FROM copii").fetchone()[0]
            optiune.pornita(con, "c1", NOW)
            return pid, depot

    def day(n: float, post) -> jobs.Report:
        rep = jobs.Report()
        jobs.copii_pass(rep, NOW + (14 + n) * DAY, post, "daily")
        return rep

    def state(pid: str) -> tuple:
        with db.connect() as con:
            k = con.execute("SELECT loc<>'' AND stare<>'se_sterge' FROM copii").fetchone()[0]
            return bool(k), con.execute("SELECT off_at IS NULL FROM phones WHERE id=?", (pid,)).fetchone()[0] == 1

    with base(), on():
        pid, _ = scene()
        post = _Post()
        for n in (-1, 0, 10, 22.9):
            day(n, post)
        res.check("до 23-го дня писем нет", (post.letters, state(pid)), ([], (True, True)))
        rep = day(23, post)
        res.check("23-й день: письмо с днём стирания", ([(to, s) for to, s, _ in post.letters], rep.sent),
                  ([("clinica@exemplu.test", "Copia de pe server se șterge la " + mail.ro_date(_z(NOW + 44 * DAY)))], [("c1", "copie")]))
        res.ok("в письме — что телефоны вернутся с оплатой, и ни слова о пациентах",
               "fără să fie legate din nou" in post.letters[0][2] and "Datele clinicii rămân întregi în program" in post.letters[0][2], post.letters[0][2])
        for n in (24, 29.9):
            day(n, post)
        res.check("второй раз не пишем и раньше срока не стираем", (len(post.letters), state(pid)), (1, (True, True)))
        rep = day(30, post)
        res.check("30-й день: копии и телефона нет, строка в отчёте", (state(pid), rep.optiune, "копии по сроку: стёрто 1" in rep.line()), ((False, False), 1, True))
        with db.connect() as con:
            res.check("в журнале — строка о стирании", [r[0] for r in con.execute("SELECT what FROM audit WHERE what='copie_stearsa'")], ["copie_stearsa"])
            res.check("дальше — «стёрта», акт цел", (_st(con, 50), optiune.acord(con, "c1") is not None), ("stearsa", True))

        pid, _ = scene()
        post = _Post()
        day(40, post)
        res.check("задача стояла: письмо поздно, день стирания — через неделю от него",
                  ([s for _, s, _ in post.letters], state(pid)), (["Copia de pe server se șterge la " + mail.ro_date(_z(NOW + 61 * DAY))], (True, True)))
        day(46.9, post)
        res.check("неделя не прошла — лежит", state(pid), (True, True))
        day(47, post)
        res.check("прошла — стёрта", state(pid), (False, False))

        pid, _ = scene()
        post = _Post()
        post.fail = True
        rep = day(23, post)
        day(60, post)
        res.check("почта отказала: письма нет — не стёрто, отказ в отчёте", (state(pid), len(rep.failed)), ((True, True), 1))
        post.fail = False
        day(61, post)
        day(67.9, post)
        res.check("ушло на 61-й день — неделя от него", (len(post.letters), state(pid)), (1, (True, True)))
        day(68, post)
        res.check("и стёрто", state(pid), (False, False))

        pid, _ = scene(email="")
        post = _Post()
        rep = day(90, post)
        with db.connect() as con:
            res.check("писать некуда: не стёрто, строка админу", (state(pid), [c for c, _ in rep.skipped], optiune.fara_adresa(con, _row(con), NOW + 104 * DAY)),
                      ((True, True), ["c1"], True))

        pid, _ = scene()
        post = _Post()
        day(23, post)
        with db.connect(immediate=True) as con:
            con.execute("UPDATE subscriptions SET valid_until=?", (_z(NOW + 45 * DAY),))
        day(31, post)
        res.check("заплатили после письма — копия цела", state(pid), (True, True))
        day(31 + 14 + 23, post)
        res.check("снова не заплатили — письмо новое, прежнее не в счёт", (len(post.letters), state(pid)), (2, (True, True)))

        pid, _ = scene()
        with db.connect(immediate=True) as con:
            con.execute("UPDATE clinics SET revoked_at=?", (_z(NOW),))
        post = _Post()
        day(-14 + 23, post)
        res.ok("отозвана: письмо без обещания вернуть оплатой",
               len(post.letters) == 1 and "Dacă plătiți" not in post.letters[0][2] and "împreună cu licența" in post.letters[0][2], repr(post.letters))

        pid, _ = scene()
        phones.ON = False
        rep = jobs.daily(now=NOW + 200 * DAY, send=_Post())
        phones.ON = True
        res.check("раздел закрыт: задача копий не трогает", (state(pid), rep.optiune), ((True, True), 0))


def suite_manual(res: Result) -> None:
    """Админка: поставить, снять с причиной, чужая пара, пробный; смена варианта подгоняет число; копия сама не включается."""
    with base(), _sign(), db.connect(immediate=True) as con:
        now = datetime.now(timezone.utc)
        _clinic(con, days=0)
        con.execute("UPDATE clinics SET idno='1234567890122'")
        con.execute("UPDATE subscriptions SET tier='basic', valid_until=?", (_z(now + 30 * DAY),))
        sub = lambda: con.execute("SELECT copie, copie_rest, copie_gratie FROM subscriptions").fetchone()[:]      # noqa: E731
        put = lambda n, why="": payments.set_copie(con, "c1", n, "olga", why)      # noqa: E731
        res.check("снимать нечего; чужая пара; без причины", (put(0, "x"), put(10), put(3), put(0)), ("copie_none", "copie_pair", "copie_pair", "copie_reason"))
        res.check("поставлена", (put(5), sub()), ("", (5, "[]", 0)))
        res.check("оплачено — не значит включено", con.execute("SELECT count(*) FROM copii").fetchone()[0], 0)
        res.check("файла и ноты нет", [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("issues", "payments")], [0, 0])
        payments.set_tier(con, "c1", "premium", "olga")
        res.check("вариант вручную на Premium — десять", sub()[0], 10)
        payments.set_tier(con, "c1", "plus", "olga")
        res.check("с Premium вниз — пять, остатка нет", sub()[:2], (5, "[]"))
        payments.set_tier(con, "c1", "basic", "olga")
        res.check("Plus → Basic — столько же", sub()[0], 5)
        res.check("админ ставит одного", (put(1), sub()[0]), ("", 1))
        res.check("снята с причиной: права нет сразу", (put(0, "просьба  клиники"), sub()[0], sub()[2]), ("", 0, 0))
        res.check("и никому не положена", optiune.drept(con, _row(con), datetime.now(timezone.utc) + timedelta(seconds=2))["st"], "nu_e")
        lines = [r[0] for r in con.execute("SELECT detail FROM audit WHERE what='copie_set' ORDER BY id")]
        res.ok("в журнале: число, причина, до какого дня оплачено", len(lines) == 3 and "причина: просьба клиники" in lines[-1]
               and f"было оплачено до {now + 30 * DAY:%Y-%m-%d}" in lines[-1], repr(lines))
        payments.set_tier(con, "c1", "premium", "olga")
        res.check("без опции смена варианта её не даёт", sub()[0], 0)
        con.execute("UPDATE subscriptions SET plan='trial'")
        res.check("пробному руками не ставят", put(5), "copie_trial")
        res.check("клиники без подписки нет", payments.set_copie(con, "c9", 5, "olga"), "tier_no_sub")


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def suite_cabinet(res: Result) -> None:
    """Раздел кабинета по состояниям: слова и дни; карточка админки и «Ждёт вас»."""
    with _mem() as con, on(), _acord():
        ready(con, tier="basic", days=30)
        con.execute("DELETE FROM copie_opt")
        view = lambda days=0.0, scoped=False: _text(views._cont_copie(optiune.vedere(con, _row(con), NOW + days * DAY), "basic", "", scoped))      # noqa: E731
        put = lambda **kw: [con.execute(f"UPDATE subscriptions SET {k}=?", (v,)) for k, v in kw.items()]      # noqa: E731
        day = lambda n: (NOW + n * DAY).astimezone(timezone.utc).strftime("%d.%m.%Y")      # noqa: E731
        put(copie=5)
        t = view()
        res.ok("оплачена, приложения нет: сначала приложение", "oprit" in t and "Mai întâi acceptați acordul" in t and "Înainte de pornire, clinica:" in t
               and terms.COPIE_TICK in t and "până la 5 persoane" in t and "nevoie de Premium" in t, t)
        told = ("afișează la recepție modelul nou „Informarea pacienților”, cu bifa despre copie.",
                "După pornire, la următoarea vizită, clinica dă foaia nouă „Informare și acord” pacienților care au semnat-o pe cea veche.")
        res.check("что сказать пациентам: лист на стойку и новый лист подписавшим старый, и сессии программы", [[x in v for x in told] for v in (t, view(scoped=True))], [[True] * 2] * 2)
        sheet = (CLOUD / "app/assets/modele" / modele.MODELE["informare"]["file"]).read_text(encoding="utf-8")
        res.check("лист зовётся так же, и галочка о копии в нём есть", (modele.MODELE["informare"]["title"], "id=\"copie-toggle\"" in sheet), ("Informarea pacienților", True))
        paper = " ".join(re.sub(r"<[^>]+>", " ", (CLOUD.parent / "docs/dentpilot-2/contract/acord-copie-server.html").read_text(encoding="utf-8")).split())
        res.ok("галочка — теми словами, которые цитирует приложение", f"„{terms.COPIE_TICK}”" in paper, terms.COPIE_TICK)
        res.ok("сессии кнопки программы формы нет", "Am citit și accept" not in view(scoped=True) and "îl acceptă directorul" in view(scoped=True), view(scoped=True))
        optiune.accepta(con, _row(con), "27.12.2026", "Ion", "", "x")
        t = view()
        res.ok("принято, не включена: оплачено до, включите в программе", f"oprit Plătit până la {day(30)}, dar nepornit" in t and "Setări › Acces de pe telefon" in t
               and "este acceptat la" in t and "Am citit și accept" not in t, t)
        stays = lambda v: ([x for x in (told[0], "Înainte de pornire") if x in v], told[1] in v)      # noqa: E731
        res.check("после согласия списка нет, совет о новом листе остался, и у сессии программы", [stays(v) for v in (t, view(scoped=True))], [([], True)] * 2)
        stare(con)
        t = view()
        res.ok("включена", "pornit" in t and "nepornit" not in t and "Înainte de pornire" not in t, t)
        res.check("совет — пока опция действует: включена, в льготу, а закрыта — нет", [stays(view(n)) for n in (0, 35, 50)], [([], True), ([], True), ([], False)])
        put(copie=1, copie_rest=json.dumps([[5, _z(NOW + 10 * DAY)]]))
        t = view()
        res.ok("меньше людей со дня", f"Până la {day(10)} pot intra 5 persoane, după aceea — o persoană." in t, t)
        put(copie=5, copie_rest="[]")
        t = view(35)
        res.ok("льгота: до какого дня работают телефоны", f"neplătit Telefoanele merg până la {day(44)}" in t, t)
        t = view(50)
        res.ok("закрыта: когда сотрём, и что оплата вернёт", f"suspendat Copia se șterge la {day(74)}" in t and "Dacă plătiți până atunci" in t, t)
        con.execute("UPDATE clinics SET revoked_at=?", (_z(NOW),))
        t = view(1)
        res.ok("отозвана: про оплату ни слова", "suspendat" in t and "Dacă plătiți" not in t and "împreună cu licența" in t, t)
        res.check("отозвана: совета о листе нет", stays(t), ([], False))
        con.execute("UPDATE clinics SET revoked_at=NULL")
        put(copie=0, copie_rest=json.dumps([[5, _z(NOW + 20 * DAY)]]), copie_gratie=14)
        t = view()
        res.ok("ушла с опции: оплачена до своего дня", f"plătită până la {day(20)}" in t and "nu se mai oferă" in t, t)
        put(copie=5, copie_rest="[]")
        stare(con, "se_sterge")
        t = view()
        res.ok("выключил директор: можно включить снова без оплаты", "oprit" in t and f"Plătit până la {day(30)}: până atunci o puteți porni din nou" in t, t)
        put(plan="trial", copie=0)
        t = view()
        res.ok("пробный: входит, до трёх", f"Inclus în perioada de probă, până la {day(30)}, pentru cel mult 3 persoane." in t, t)
        res.ok("сумм в разделе нет", not re.search(r"\d+ (MDL|lei)", view()), view())

        # админка
        put(plan="standard", copie=5)
        stare(con)
        con.execute("UPDATE copii SET bytes=3145728")
        t = _text(views._copie_ru(optiune.vedere(con, _row(con), NOW)))
        res.ok("плитка админки: люди, срок, размер копии", "до 5 чел." in t and "оплачен до" in t and "копия 3.0 МБ" in t, t)
        con.execute("INSERT INTO payments(reference, clinic_id, method, months, amount, status, created_at, copie) VALUES('DP-1','c1','transfer',1,1,'paid','2026-12-01T00:00:00Z',5)")
        put(copie=0, copie_rest=json.dumps([[5, _z(NOW)]]), copie_gratie=0)
        res.check("снята при оплаченном остатке — видно админу", optiune.vedere(con, _row(con), NOW + DAY)["scoasa"], True)
        con.execute("INSERT INTO payments(reference, clinic_id, method, months, amount, status, created_at, paid_at, kind) "
                    "VALUES('DP-2','c1','transfer',1,1,'paid',?,?,'license')", (_z(NOW + DAY),) * 2)
        res.check("а продлили без опции — уже решено", optiune.vedere(con, _row(con), NOW + 2 * DAY)["scoasa"], False)
        con.execute("DELETE FROM payments WHERE reference='DP-2'")
        put(copie=0, copie_gratie=14)
        res.check("ушла своим сроком — нет", optiune.vedere(con, _row(con), NOW + DAY)["scoasa"], False)


def suite_server(res: Result) -> None:
    """Весь путь по сети: админ поставил, директор принял, программа видит и включает; снял — закрыто; файл лицензии прежний."""
    with tempfile.TemporaryDirectory(prefix="dp_opt_") as d, switched() as env:
        pdf = pathlib.Path(d) / PDF
        pdf.write_bytes(_pdf("ACORD"))
        with Server(env={**env, "DP_ACORD_COPIE": str(pdf)}, log_level="info") as s:
            admin, cab = Client(s.url).login(), _enter(s, DIRECTOR)
            cid = _register(s, cab)
            _sql(s, "UPDATE clinics SET renew_token=? WHERE id=?", f"tok-{cid}", cid)
            prog, tok = Client(s.url), _prog(token=f"tok-{cid}")
            _sql(s, "UPDATE subscriptions SET plan='standard', tier='plus'")
            res.check("ключ программы принят", _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, tok)[0], 200)
            take = lambda: _post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, tok)[1]["copie"]      # noqa: E731
            say = lambda w: _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": w, "n": 0, "total": 1}, tok)      # noqa: E731
            res.check("опции нет", (take()["on"], say("prima")[1]["code"]), (False, "opt_off"))
            home = cab.get("/cont").body
            res.ok("раздел предлагает опцию: приложение, цены, ни слова об оплаченном", f"action='{WAY}'" in home and "până la 5 persoane · " in home
                   and "Plătit până la" not in home and "/cont/documente/copie.pdf" in home, home[-3000:])
            seq = _sql(s, "SELECT max(seq) FROM issues")
            way = f"/admin/clinics/{cid}/copie"
            res.check("без входа админа — нет", Client(s.url).post(way, n="5").location, "/admin/login")
            res.check("чужая пара, мусор, без причины", [_msg(admin.post(way, n=n)) for n in ("10", "2", "x", "", "0")],
                      ["copie_pair", "copie_pair", "copie_pair", "copie_pair", "copie_reason"])
            res.check("админ поставил", _msg(admin.post(way, n="5")), "copie_set")
            res.check("ближайший забор: право есть, приложения нет", (take()["on"], take()["acord"], say("prima")[1]["code"]), (True, False, "no_acord"))
            res.check("номер последнего файла лицензии прежний", _sql(s, "SELECT max(seq) FROM issues"), seq)
            home = cab.get("/cont").body
            res.ok("раздел появился с формой", f"action='{WAY}'" in home and "name='versiune' value='27.12.2026'" in home, home[-3000:])
            res.check("PDF открывается", cab.get("/cont/documente/copie.pdf").status, 200)

            res.check("без входа приложение не принять", Client(s.url).post(WAY, acord="1", versiune="27.12.2026").status in (303, 403)
                      and take()["acord"], False)
            res.check("чужая страница не примет", cab._do(WAY, b"acord=1&versiune=27.12.2026", {"Origin": "https://evil.example",
                                                                                                   "Content-Type": "application/x-www-form-urlencoded"}).status, 403)
            res.check("без галочки, с другой версией", [_msg(cab.post(WAY, **kw)) for kw in ({"versiune": "27.12.2026"}, {"acord": "1", "versiune": "1"})],
                      ["acord_bifa", "acord_vechi"])
            r = cab.post(WAY, acord="1", versiune="27.12.2026")
            res.check("приняли", (_msg(r), r.location.endswith("#plati"), take()["acord"]), ("acord_ok", True, True))
            aid = _sql(s, "SELECT acord_id FROM copie_opt")[0][0]
            page = cab.get(f"/cont/acceptari/{aid}")
            res.ok("печатный акт — о приложении", page.status == 200 and "copia pe server" in page.body, page.body[-2500:])
            res.check("программа включила копию", say("prima")[1], {"ok": True, "stare": "prima"})
            res.check("карточка легла", _post(prog, "/v1/app/copy/put", body(card(1)), tok)[0], 200)
            page = admin.get(f"/admin/clinics/{cid}").body
            res.ok("карточка админки: плитка, форма, журнал словами", "Доступ с телефона" in page and "до 5 чел." in page and f"action='{way}'" in page
                   and "телефон сотрудника вручную" in page, page[-3000:])
            res.check("«Oprește» в программе — копия стёрта, право осталось, включается снова",
                      (say("se_sterge")[1]["stare"], take()["on"], say("prima")[1]["stare"]), ("oprita", True, "prima"))
            _post(prog, "/v1/app/copy/put", body(card(1)), tok)
            res.check("админ снял с причиной", _msg(admin.post(way, n="0", why="просьба клиники")), "copie_set")
            res.check("закрыто сразу, копия лежит", (take()["on"], say("la_zi")[1]["code"], _sql(s, "SELECT loc<>'' FROM copii")[0][0]), (False, "opt_neplatit", 1))
            home = cab.get("/cont").body
            res.ok("кабинет: приостановлено и день стирания", "suspendat" in home and "Copia se șterge la" in home, home[-3000:])
            up = _upload(cab, _pdf("SEMNAT"), doc="copie")
            res.check("подписанный экземпляр приложения принимается", (up.status, _sql(s, "SELECT doc FROM clinic_contracts")), (303, [("copie",)]))
            res.check("нет такой клиники", admin.post("/admin/clinics/c_x/copie", n="5").status, 404)
            log = s.log()
            res.ok("в логе ни трейсбека", "Traceback" not in log, log[-2000:])


def suite_inchis(res: Result) -> None:
    """`phones.ON` закрыт: кабинет, документы, админка и письма — без единого слова об опции."""
    with tempfile.TemporaryDirectory(prefix="dp_opt_") as d:
        pdf = pathlib.Path(d) / PDF
        pdf.write_bytes(_pdf("ACORD"))
        with Server(env={"DP_ACORD_COPIE": str(pdf)}) as s:
            admin, cab = Client(s.url).login(), _enter(s, DIRECTOR)
            cid = _register(s, cab)
            until = _z(datetime.now(timezone.utc) + 200 * DAY)
            _sql(s, "INSERT INTO subscriptions(clinic_id, plan, tier, valid_until, grace_days, copie, updated_at) VALUES(?,'standard','plus',?,14,5,'x') "
                    "ON CONFLICT(clinic_id) DO UPDATE SET plan='standard', tier='plus', copie=5, valid_until=excluded.valid_until", cid, until)
            res.check("якорь: опция у клиники есть", _sql(s, "SELECT copie FROM subscriptions"), [(5,)])
            home = cab.get("/cont").body
            words = ("Acces de pe telefon", "acces de pe telefon", "copia pe server", "copie.pdf", "value='copie'", "modele/impact", "telefonul echipei")
            res.check("кабинет о ней молчит", [w for w in words if w in home], [])
            page = admin.get(f"/admin/clinics/{cid}").body
            res.check("в карточке админки вручную — только снять, а поле ноты говорит, что раздел закрыт",
                      ([w for w in ("Поставить</button>", "copie.pdf") if w in page], "Снять сейчас" in page, "раздел закрыт: клиника его не видит" in page), ([], True, True))
            res.check("двери закрыты", (cab.post(WAY, acord="1", versiune="27.12.2026").status, admin.post(f"/admin/clinics/{cid}/copie", n="5").status,
                                        cab.get("/cont/documente/copie.pdf").status), (404, 404, 404))
            res.check("и загрузить под неё нечего", _sql(s, "SELECT count(*) FROM clinic_contracts") if _upload(cab, _pdf("X"), doc="copie") else None, [(0,)])
            res.check("писем об опции нет", [x[1] for x in _letters(s) if "telefon" in x[2].lower() and "Acces" in x[2]], [])


class _Cut(sqlite3.Connection):
    """Соединение, которое рвётся на операторе номер `at` внутри шага 37."""
    at, n = 0, 0

    def execute(self, sql, *a):
        head = sql.lstrip().split(None, 1)[0].upper()
        if head in ("ALTER", "CREATE", "INSERT", "DROP", "UPDATE", "DELETE"):
            _Cut.n += 1
            if _Cut.n == _Cut.at:
                raise RuntimeError("cut")
        return super().execute(sql, *a)


def suite_pas(res: Result) -> None:
    """Шаг 37 прерван после каждого оператора: следующий старт доводит; акты и экземпляры договоров целы, номера файлов не повторяются."""
    acts = [(3, "a_1", "c1", "27.10.2026", "Ion Rusu", "2026-10-29T12:00:00Z", "10.0.0.1", "d_1", "2.4.0", "trial", "a" * 64),
            (9, "a_5", "c1", "03.12.2026", "Șef «Țurcan» 'x'", "2026-12-05T08:00:00Z", "::1", "d_3", "2.30.0", "card", "")]
    docs = [(2, "c1", "contract", "29.10.2026", "c1/2.pdf", "b" * 64, 10, "2026-11-01T00:00:00Z", "ana"),
            (7, "c1", "dpa", "29.10.2026", "c1/7.pdf", "c" * 64, 11, "2026-11-02T00:00:00Z", "ana")]
    real, path, last = sqlite3.connect, config.DB_PATH, db.SCHEMA_VERSION

    def ask(sql: str, *a) -> list:
        con = real(config.DB_PATH)
        try:
            got = con.execute(sql, a).fetchall()
            con.commit()
            return got
        finally:
            con.close()

    def look() -> tuple:
        return ask("SELECT rowid, * FROM terms_acceptances ORDER BY rowid"), ask("SELECT * FROM clinic_contracts ORDER BY id"), \
            ask("SELECT value FROM schema_meta WHERE key='version'")[0][0]

    def fresh(d: str) -> None:
        config.DB_PATH, db.SCHEMA_VERSION = pathlib.Path(d, "cloud.db"), 36
        db.init()
        ask("INSERT INTO clinics(id, name, created_at) VALUES('c1', 'C', '2026-01-01T00:00:00Z')")
        ask("INSERT INTO subscriptions(clinic_id, plan, tier, valid_until, updated_at) VALUES('c1','standard','premium','2027-05-01T00:00:00Z','x')")
        for a in acts:
            ask(f"INSERT INTO terms_acceptances(rowid, id, clinic_id, version, actor, at, ip, device, app_version, source, terms_sha256) VALUES({','.join('?' * 11)})", *a)
        for a in docs:
            ask(f"INSERT INTO clinic_contracts(id, clinic_id, doc, version, file, sha256, size, uploaded_at, who) VALUES({','.join('?' * 9)})", *a)

    want, bad, at = (acts, docs, "37"), [], 0
    try:
        while at < 60:
            at += 1
            with tempfile.TemporaryDirectory(prefix="dp_pas_", ignore_cleanup_errors=True) as d:
                fresh(d)
                db.SCHEMA_VERSION = last
                _Cut.at, _Cut.n = at, 0
                db.sqlite3.connect = lambda *a, **k: real(*a, **{"factory": _Cut, **k})
                cut = False
                try:
                    db.init()
                except RuntimeError:
                    cut = True
                finally:
                    db.sqlite3.connect = real
                if cut:
                    if look()[:2] != (acts, docs):
                        bad.append((at, "потеряно"))
                    db.init()
                if look() != want:
                    bad.append((at, "не доведено"))
                if not cut:
                    break
        res.ok("обрыв на каждом операторе: акты и договоры целы, повтор доводит", at > 12 and not bad, repr((at, bad)))
        with tempfile.TemporaryDirectory(prefix="dp_pas_", ignore_cleanup_errors=True) as d:
            fresh(d)
            db.SCHEMA_VERSION = last
            db.init()
            db.init()
            res.check("новые столбцы: опции ни у кого нет", ask("SELECT copie, copie_rest, copie_gratie FROM subscriptions"), [(0, "[]", 0)])
            ask("INSERT INTO terms_acceptances(id, clinic_id, version, at, source) VALUES('a_k','c1','v','t','copie')")
            ask("INSERT INTO clinic_contracts(clinic_id, doc, file, sha256, uploaded_at, who) VALUES('c1','copie','f','s','t','w')")
            res.check("акт и экземпляр приложения принимаются, номер файла — следующий", ask("SELECT max(id) FROM clinic_contracts"), [(8,)])
            res.check("индексы на месте", sorted(r[0] for r in ask("SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'ix_%' "
                                                                    "AND tbl_name IN ('terms_acceptances','clinic_contracts')")),
                      ["ix_clinic_contracts_clinic", "ix_terms_acceptances_clinic"])
    finally:
        db.sqlite3.connect, config.DB_PATH, db.SCHEMA_VERSION = real, path, last


SUITES = [
    ("Опция телефона: право по дням, отзыв, архив", suite_drept),
    ("Опция телефона: настоящий отзыв и «Вернуть», файл лицензии", suite_drept_real),
    ("Опция телефона: день включения", suite_pornita),
    ("Опция телефона: сколько людей при каждой смене", suite_numar),
    ("Опция телефона: пробный", suite_proba),
    ("Опция телефона: приложение о копии", suite_acord),
    ("Опция телефона: слова программе и телефону", suite_usi),
    ("Опция телефона: письмо и стирание по сроку", suite_termen),
    ("Опция телефона: вручную из админки", suite_manual),
    ("Опция телефона: раздел кабинета и карточка", suite_cabinet),
    ("Опция телефона: весь путь по сети", suite_server),
    ("Опция телефона: раздел закрыт — ни слова", suite_inchis),
    ("Опция телефона: шаг схемы 37 и обрыв", suite_pas),
]
