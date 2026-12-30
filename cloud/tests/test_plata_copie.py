"""Деньги опции «телефон сотрудника»: ноты продления и остатка, смена ступени и пакета, поздние и двойные деньги, экраны и двери."""
import contextlib
import json
import pathlib
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import (  # noqa: E402
    config, copii, db, depozit, jobs, license, mail, maib, optiune, payments, pdf, phones, receipts, revoke, sms, tiers, views, web)
from test_contlink import _link, _open as _intra, _token_of  # noqa: E402
from test_branches import DIRECTOR, _add, _enter, _letters, _register, _sql  # noqa: E402
from test_catalog import _msg, _row  # noqa: E402
from test_copii import base  # noqa: E402
from test_maib import BANK_ENV, CLIENT, SECRET, SIGKEY, FakeMaib  # noqa: E402
from test_optiune import PDF, _acord, _sign, _text, _z  # noqa: E402
from test_contracts import _pdf  # noqa: E402
from test_phones import on, optiune_da, switched  # noqa: E402

DAY = timedelta(days=1)
CARD, BANK = payments.CARD, payments.TRANSFER
P1, P5 = tiers.copie_price("plus", 1), tiers.copie_price("plus", 5)
B1, B5 = tiers.copie_price("basic", 1), tiers.copie_price("basic", 5)
X10 = tiers.copie_price("premium", 10)
BASIC, PLUS, PREMIUM = (tiers.list_price(t) for t in tiers.TIERS)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


@contextlib.contextmanager
def _cloud():
    """Настоящая база, ключ подписи, раздел включён, приложение выложено."""
    with base(), on(), _acord(), _sign(), db.connect(immediate=True) as con:
        yield con


def _clinica(con, cid: str = "c1", tier: str = "plus", copie: int = 0, days: float = 60, plan: str = "standard", grace: int = 14,
             acord: bool = True, year: bool = False, file: bool = True):
    """Клиника с оплаченным сроком: файл лицензии, приложение, прежняя оплата — за месяц или за год."""
    now = _now()
    end = now + days * DAY + timedelta(hours=1)      # неполный день в счёт не идёт: час запаса на ход проверки
    con.execute("INSERT INTO clinics(id, name, idno, email, created_at) VALUES(?,?, '1234567890122', ?, ?)",
                (cid, f"Clinica {cid}", f"{cid}@exemplu.test", _z(now - 400 * DAY)))
    if file:
        license.issue(con, _row(con, cid), plan, end if days > 0 else now + DAY, (end if days > 0 else now + DAY) + grace * DAY, "проба", "olga")
    else:
        con.execute("INSERT INTO subscriptions(clinic_id, plan, grace_days, updated_at) VALUES(?,?,?,'x')", (cid, plan, grace))
    if acord:
        optiune_da(con, cid, copie)
    con.execute("UPDATE subscriptions SET plan=?, tier=?, copie=?, valid_until=?, grace_days=?, anchor_day=? WHERE clinic_id=?",
                (plan, tier, copie, _z(end), grace, end.day, cid))
    if plan != "trial":
        con.execute("INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, tier, copie, created_at, paid_at, paid_via) "
                    "VALUES(?,1,'MDL','transfer','paid',?,?,?,?,?,?,'transfer')",
                    (cid, f"DP-2020-{cid[1:]:0>6}", 12 if year else 1, tier, copie, _z(now - 5 * DAY), _z(now - 5 * DAY)))
    return _row(con, cid)


def _copia(con, cid: str = "c1") -> None:
    """Директор включил копию."""
    con.execute("INSERT OR REPLACE INTO copii(clinic_id, kid, loc, stare) VALUES(?, 'k', ?, 'la_zi')", (cid, depozit.new_loc()))


def _s(con, cid: str = "c1"):
    return con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (cid,)).fetchone()


def _p(con, ref: str):
    return con.execute("SELECT * FROM payments WHERE reference=?", (ref,)).fetchone()


def _nota(con, n, tier: str = "plus", months: int = 1, cid: str = "c1"):
    return payments.choose(con, _row(con, cid), tier, months, "kab", copie=n)


def _rest(con, n: int, tier: str = "plus", cid: str = "c1"):
    return payments.choose_rest(con, _row(con, cid), tier, n, "kab")


def _refuz(fn, *a, **kw) -> str:
    try:
        fn(*a, **kw)
    except ValueError as e:
        return str(e)
    return ""


_CARDS = iter(range(1, 10_000))


def _bani(con, ref: str, way: str):
    """Деньги пришли: картой — тем же `settle`, что у callback, перевод — «Подтвердить» или «Пришёл ещё перевод»; → оплаченная строка."""
    p = _p(con, ref)
    if way == BANK:
        if p["status"] == payments.PENDING:
            payments.confirm(con, p, "olga", via=BANK)
            return _p(con, ref)
        return payments.credit_again(con, p, BANK, "olga")
    pay_id = f"pay-{next(_CARDS)}"
    con.execute("INSERT INTO pay_attempts(provider_id, payment_id, pay_url, created_at) VALUES(?,?,'',?)", (pay_id, p["id"], db.now_iso()))
    got = payments.settle(con, p, {"payId": pay_id, "status": maib.STATUS_OK, "amount": p["amount"], "currency": "MDL"}, "maib")
    assert got == payments.SETTLED_PAID, got
    return payments.by_pay_id(con, pay_id)


def _trece(con, days: float) -> None:
    """Прошло `days` дней: все даты базы уезжают назад, а часы остаются настоящими."""
    by = days * DAY

    def back(s):
        return _z(db.parse_ts(s) - by) if s else s
    for table, cols in {"subscriptions": ("valid_until", "sms_until", "gdoc_until"), "clinics": ("revoked_at",),
                        "payments": ("created_at", "paid_at", "copie_to"), "issues": ("issued_at", "valid_until", "grace_until"),
                        "copie_opt": ("on_at", "warned_at", "sters_at"), "audit": ("at",)}.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        assert set(cols) <= have, (table, sorted(set(cols) - have))
        for r in con.execute(f"SELECT rowid AS rid, {', '.join(cols)} FROM {table}").fetchall():
            con.execute(f"UPDATE {table} SET {', '.join(f'{c}=?' for c in cols)} WHERE rowid=?", (*(back(r[c]) for c in cols), r["rid"]))
    for r in con.execute("SELECT clinic_id, copie_rest FROM subscriptions").fetchall():
        rest = [[n, back(u)] for n, u in json.loads(r["copie_rest"])]
        con.execute("UPDATE subscriptions SET copie_rest=? WHERE clinic_id=?", (json.dumps(rest), r["clinic_id"]))


def _la(con, *days: float, cid: str = "c1") -> list[int]:
    """Сколько людей оплачено через столько дней."""
    return [tiers.copie_la(_s(con, cid), _now() + d * DAY) for d in days]


def _st(con, days: float = 0, cid: str = "c1") -> str:
    return optiune.drept(con, _row(con, cid), _now() + days * DAY)["st"]


def _todo(con, cid: str = "c1") -> str:
    """«Ждёт вас» карточки клиники."""
    c, s, now = _row(con, cid), _s(con, cid), datetime.now(timezone.utc)
    issues = con.execute("SELECT * FROM issues WHERE clinic_id=? ORDER BY seq DESC", (cid,)).fetchall()
    return _text(" ".join(views._clinic_todo(c, s, license.state(db.parse_ts(s["valid_until"]), s["grace_days"], now), issues, payments.of_clinic(con, cid), None, now,
                                             copie=optiune.vedere(con, c, now))))


def _de_verificat(price: int, start: datetime, end: datetime, year: bool, anchor: int) -> int:
    """Та же доплата, посчитанная другим способом: помесячно от конца, дробями, вниз — один раз в конце."""
    part, stop, k = Fraction(0), end, 0
    while stop > start:
        k += 1
        low = payments.add_months(end, -k, anchor)
        part += Fraction((stop - max(low, start)).days, (stop - low).days)
        stop = low
    return int(part * price * (Fraction(11, 12) if year else 1))


# ---------- цена ----------


def suite_pret(res: Result) -> None:
    """Пять цен из окружения, сумма продления, цена остатка: перебор, целые, вниз."""
    res.check("пары с ценой — ровно те, что продаются с вариантом", sorted(config.PRICES_COPIE), sorted((t, n) for t in tiers.TIERS for n in tiers.LOCURI[t]))
    code = (CLOUD / "app/config.py").read_text(encoding="utf-8")
    res.ok("цены — только из окружения, умолчания нет", all(f'env("DP_PRICE_COPIE_{t.upper()}_{n}")' in code for t, n in config.PRICES_COPIE), code[:0])
    amt = lambda t, m, n: payments.amount_for(None, t, m, n)      # noqa: E731
    res.check("месяц — вариант плюс опция", [amt("basic", 1, 1), amt("basic", 1, 5), amt("plus", 1, 1), amt("plus", 1, 5), amt("premium", 1, 10)],
              [BASIC + B1, BASIC + B5, PLUS + P1, PLUS + P5, PREMIUM + X10])
    res.check("год — одиннадцать месяцев, и у опции", amt("plus", 12, 5), 11 * (PLUS + P5))
    res.check("без опции — как прежде", [amt("plus", 1, 0), amt("basic", 12, 0)], [PLUS, 11 * BASIC])
    res.check("чужой пары нет", [amt("premium", 1, 5), amt("plus", 1, 10), amt("plus", 1, 3)], [0, 0, 0])
    was = dict(config.PRICES_COPIE)
    try:
        config.PRICES_COPIE["plus", 5] = 0
        res.check("ступень без цены не продаётся, остальные — да", (tiers.copie_sold("plus"), tiers.copie_sold("basic"), amt("plus", 1, 5), amt("plus", 1, 1)),
                  ([1], [1, 5], 0, PLUS + P1))
    finally:
        config.PRICES_COPIE.update(was)

    def cost(price, start, end, year, anchor):
        return payments._suma([(price, start, end)], end, anchor, year)
    at = lambda *d: datetime(*d, tzinfo=timezone.utc)      # noqa: E731
    res.check("20 дней тридцатидневного месяца — две трети, вниз", cost(100, at(2027, 4, 11), at(2027, 5, 1), False, 1), 66)
    res.check("год, осталось 6 месяцев и 10 дней (в неполном — 30)", cost(1000, at(2027, 6, 21), at(2028, 1, 1), True, 1), 11 * 1000 * (6 * 30 + 10) // (12 * 30))
    bad, n = [], 0
    for anchor in (1, 15, 29, 30, 31):
        for shift in range(0, 1500, 37):
            start = payments.add_months(at(2027, 1, 1) + shift * DAY, 0, anchor)
            for months, year in ((1, False), (12, True)):
                end, full, prev = payments.add_months(start, months, anchor), 173 if months == 1 else 11 * 173, None
                for i in range(0, (end - start).days, 1 if months == 1 else 13):
                    v, n = cost(173, start + i * DAY, end, year, anchor), n + 1
                    if i == 0 and v != full or v > full or prev is not None and v > prev or v != _de_verificat(173, start + i * DAY, end, year, anchor):
                        bad.append((start, anchor, i, v))
                    prev = v
    res.ok("якорь: перебор не пустой", n > 10_000, str(n))
    res.check("полный срок — полная цена, с каждым днём не дороже, и то же другим счётом", bad[:3], [])


def suite_tools(res: Result) -> None:
    """`tools check` называет ступень без цены."""
    from test_deploy import _tools
    with Server() as s:
        _, out = _tools(s, "check")
        lines = [ln for ln in out.splitlines() if "телефон сотрудника" in ln]
        res.ok("все пять цен названы", len(lines) == 5 and all("ok" in ln for ln in lines), "\n".join(lines))
        _, out = _tools(s, "check", env={**s.env, "DP_PRICE_COPIE_PREMIUM_10": ""})
        lines = [ln for ln in out.splitlines() if "DP_PRICE_COPIE_" in ln]
        res.ok("пустая — предупреждение с её именем, одно", len(lines) == 1 and "DP_PRICE_COPIE_PREMIUM_10" in lines[0], "\n".join(lines))


# ---------- нота продления ----------


def suite_prelungire(res: Result) -> None:
    """Продление с опцией по состояниям клиники: сумма, с какого дня идёт, что даром."""
    with _cloud() as con:
        end = db.parse_ts(_clinica(con, days=10) and _s(con)["valid_until"])
        p, how = _nota(con, 5)
        res.check("до конца срока 10 дней: опция — в продлении", (how, p["amount"], p["copie"], p["kind"], p["months"]), (payments.CREATED, PLUS + P5, 5, "license", 1))
        _bani(con, p["reference"], BANK)
        res.check("работает сразу, дни до прежнего конца даром, конец — от прежнего конца",
                  (_la(con, 0, 9), db.parse_ts(_s(con)["valid_until"])), ([5, 5], payments.add_months(end, 1, end.day)))
        res.check("и открытой ноты больше нет", payments.debt_of(con, "c1"), None)

        for cid, days, word in (("c2", -5, "льгота"), ("c3", -40, "только чтение")):
            _clinica(con, cid, days=days)
            p, _ = _nota(con, 1, cid=cid)
            _bani(con, p["reference"], CARD)
            left = db.parse_ts(_s(con, cid)["valid_until"]) - _now()
            res.check(f"{word}: срок от сегодня, опция на весь новый срок", (27 <= left.days <= 31, _la(con, 0, 26, cid=cid)), (True, [1, 1]))

        _clinica(con, "c4", plan="trial", days=20, grace=3)
        p, _ = _nota(con, 5, cid="c4")
        _bani(con, p["reference"], BANK)
        res.check("пробный: первая нота с опцией, дни пробного даром", (p["amount"], _la(con, 0, 19, 40, cid="c4")), (PLUS + P5, [5, 5, 5]))

        _clinica(con, "c5", acord=False, days=10)
        res.check("без приложения ноты с опцией нет", (_refuz(_nota, con, 5, cid="c5"), payments.debt_of(con, "c5")), ("opt_acord", None))
        res.check("а без опции — обычная", _nota(con, 0, cid="c5")[0]["amount"], PLUS)

        _clinica(con, "c6", days=60)
        res.check("до конца 60 дней: опцию продлением вперёд не купить", _refuz(_nota, con, 5, cid="c6"), "opt_rest")
        for d in (14, 15):
            con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c6'", (_z(_now() + d * DAY),))
            res.check(f"граница: {d} дней", (_refuz(_nota, con, 5, cid="c6"), len(payments.rest_oferte(con, _row(con, "c6"), datetime.now(timezone.utc))) > 0),
                      ("", False) if d == 14 else ("opt_rest", True))
            if d == 14:
                payments.reject(con, payments.open_of(con, "c6"), "проба", "olga")

        _clinica(con, "c9", copie=1)
        public = [payments.trepte(con, _row(con, "c9"), t, public=True) for t in ("plus", "premium")]
        con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c9'", (_z(_now() + 10 * DAY),))
        res.check("страница оплаты: Premium с десятью — только у конца срока, раньше его отвергла бы сама нота",
                  (public, payments.trepte(con, _row(con, "c9"), "premium", public=True)), ([[1], []], [10]))

        p, _ = _nota(con, 5, cid="c1", months=12)
        res.check("год вперёд с той же опцией — можно: числа не прибавилось", p["amount"], 11 * (PLUS + P5))
        res.check("форма об опции не спросила — как в открытой ноте", (_nota(con, None, months=12), _nota(con, None, months=1)[0]["copie"]), ((p, payments.EXISTS), 5))
        p, _ = _nota(con, 0)
        res.check("«без» — это выбор: следующая форма без вопроса его не меняет", (p["copie"], _nota(con, None, months=12)[0]["copie"]), (0, 0))
        payments.reject(con, payments.open_of(con, "c1"), "проба", "olga")
        res.check("открытой ноты нет — как в подписке", _nota(con, None)[0]["copie"], 5)

        was = dict(config.PRICES_COPIE)
        try:
            config.PRICES_COPIE["plus", 5] = 0
            res.check("ступень сняли с продажи: выставленная нота платится как есть", [_refuz(_nota, con, n) or _nota(con, n)[1] for n in (5, None)], [payments.EXISTS] * 2)
            res.check("новой такой нет", _refuz(_nota, con, 5, months=12), "opt_nu")
            res.check("оплаченное работает до конца", _la(con, 0, 20), [5, 5])
        finally:
            config.PRICES_COPIE.update(was)

        # задача ежедневная
        _clinica(con, "c7", tier="basic", copie=5, days=10)
        row = next(r for r in con.execute(jobs._SUBS).fetchall() if r["id"] == "c7")
        p = jobs.open_payment(con, row)
        res.check("нота задачи повторяет опцию подписки", (p["amount"], p["copie"], p["tier"]), (BASIC + B5, 5, "basic"))
        _clinica(con, "c8", days=10)
        row = next(r for r in con.execute(jobs._SUBS).fetchall() if r["id"] == "c8")
        res.check("а без опции — прежняя", (jobs.open_payment(con, row)["amount"], jobs.open_payment(con, row)["copie"]), (PLUS, 0))


def suite_proba(res: Result) -> None:
    """Пробный с включённой копией: без выбора ноты нет, «без» — телефоны до конца пробного и его льгота."""
    with _cloud() as con:
        _clinica(con, plan="trial", days=20, grace=3)
        res.check("копия не включена: молчание — без опции", (_nota(con, None)[0]["copie"], payments.forma(con, _row(con), "plus")["must"]), (0, False))
        payments.reject(con, payments.open_of(con, "c1"), "проба", "olga")
        _copia(con)
        c = _row(con)
        doors = {"кабинет и /plata": lambda: _nota(con, None),
                 "общая нота": lambda: payments.create_group(con, c, [(c, "plus", 1, None)], "kab"),
                 "форма админа": lambda: payments.copie_nota(con, c, _s(con), "plus", None)}
        res.check("выбор не сделан — ноты нет ни на одной двери", {k: _refuz(f) for k, f in doors.items()}, dict.fromkeys(doors, "opt_alege"))
        res.check("и ни одной строки", con.execute("SELECT count(*) FROM payments").fetchone()[0], 1)
        form = views.tier_form(_s(con), "/x", False, datetime.now(timezone.utc), opt=payments.forma(con, c, "plus"))
        tel = form[form.index("class='tel'"):form.index("class='total'")]
        res.ok("якорь: в форме выбор «с» и «без»", tel.count("name='copie'") == 6 and "Fără acces: telefoanele merg până la" in tel
               and f"Cu acces de pe telefon: până la 5 persoane · {P5} MDL pe lună" in tel, tel)
        res.check("заранее не отмечено ничего, и без выбора форма не уйдёт", (tel.count("checked"), tel.count("required")), (0, 6))
        res.ok("что даёт каждый выбор — словами", "pentru cel mult 3 persoane. Cu opțiunea plătită, în DentPilot Plus rămâne o persoană." in tel
               and "în DentPilot Premium pot intra până la 10 persoane." in tel, _text(tel))
        p, _ = _nota(con, 0)
        res.check("«без» выбрано: нота есть, и форма помнит выбор", (p["copie"], _nota(con, None)[1]), (0, payments.EXISTS))
        note = _text(views.pending_note(p, _s(con), "/x", False, datetime.now(timezone.utc), payments.forma(con, c, "plus")))
        res.ok("в открытой ноте без опции — что будет с телефонами", "Fără acces: telefoanele merg până la" in note and "încă 3 zile" in note, note)
        _bani(con, p["reference"], BANK)
        res.check("оплатили без опции: трое до конца пробного, льгота его — 3 дня", ([_st(con, d) for d in (0, 19, 21, 22.9, 23.1)], tiers.persoane(_s(con), _now())),
                  (["platita", "platita", "gratie", "gratie", "suspendata"], 3))

        _clinica(con, "c2", plan="trial", days=20, grace=3)
        _copia(con, "c2")
        p, _ = _nota(con, 1, cid="c2")
        _bani(con, p["reference"], CARD)
        res.check("с опцией на одного: до конца пробного трое, дальше один", _la(con, 0, 19, 21, cid="c2"), [3, 3, 1])

        _clinica(con, "c3", plan="trial", days=20, grace=3)
        _copia(con, "c3")
        was = dict(config.PRICES_COPIE)
        try:
            config.PRICES_COPIE.update(dict.fromkeys(was, 0))
            res.check("ни одна ступень не продаётся: выбора в форме нет, и нота выходит без него",
                      (payments.forma(con, _row(con, "c3"), "plus"), _refuz(_nota, con, None, cid="c3") or _nota(con, None, cid="c3")[0]["amount"]), (None, PLUS))
        finally:
            config.PRICES_COPIE.update(was)

        # счёт первой ноты нового филиала опции не несёт
        import inspect
        from app import account
        res.ok("первая нота, заведённая без формы, — без опции, названо явно", "copie=0" in inspect.getsource(account.start_paid))


# ---------- шесть случаев смены ----------


def suite_trepte(res: Result) -> None:
    """Смена числа людей и варианта: шесть случаев, деньги картой и переводом."""
    for way in (CARD, BANK):
        with _cloud() as con:
            now = _now()
            until = lambda cid: db.parse_ts(_s(con, cid)["valid_until"])      # noqa: E731
            cost = lambda price, cid, year=False: _de_verificat(price, now, until(cid), year, until(cid).day)      # noqa: E731
            say = lambda s: f"{s} [{way}]"      # noqa: E731

            _clinica(con, "c1", copie=1, days=75)
            p, how = _rest(con, 5)
            res.check(say("1 → 5 среди срока: нота за остаток разницы"), (how, p["amount"], p["months"], p["kind"], p["copie_to"]),
                      (payments.CREATED, cost(P5 - P1, "c1"), 0, "copie", _s(con)["valid_until"]))
            res.check(say("до оплаты — по-прежнему один"), _la(con, 0), [1])
            res.check(say("и продлением вперёд пятерых не купить"), _refuz(_nota, con, 5), "opt_rest")
            seq, was = con.execute("SELECT max(seq) FROM issues").fetchone()[0], until("c1")
            _bani(con, p["reference"], way)
            res.check(say("оплата — и сразу пятеро до конца срока, срок прежний"), (_la(con, 0, 74), until("c1")), ([5, 5], was))
            res.check(say("файл лицензии остаток не выдаёт"), con.execute("SELECT max(seq) FROM issues").fetchone()[0], seq)

            _clinica(con, "c2", copie=5, days=75)
            res.check(say("5 → 1: доплаты среди срока нет"), _refuz(_rest, con, 1, cid="c2"), "opt_nu")
            p, _ = _nota(con, 1, cid="c2")
            res.check(say("5 → 1 — ценой одного, в продлении"), p["amount"], PLUS + P1)
            _bani(con, p["reference"], way)
            res.check(say("до конца оплаченного — пятеро, дальше один"), _la(con, 0, 74, 76, cid="c2"), [5, 5, 1])

            _clinica(con, "c3", tier="basic", copie=5, days=10)
            p, _ = _nota(con, None, tier="basic", cid="c3")
            up, _ = _nota(con, None, tier="plus", cid="c3")
            res.check(say("Basic ↔ Plus при той же ступени: цена опции — нового пакета"), (p["amount"], up["amount"], up["copie"]), (BASIC + B5, PLUS + P5, 5))
            _bani(con, up["reference"], way)
            res.check(say("и пятеро остаются"), (_la(con, 0, 30, cid="c3"), _s(con, "c3")["tier"]), ([5, 5], "plus"))
            back, _ = _nota(con, None, tier="basic", cid="c3")
            res.check(say("обратно — ценой Basic"), (back["amount"], back["copie"]), (BASIC + B5, 5))

            _clinica(con, "c4", copie=1, days=75)
            res.check(say("Plus → Premium: предлагается вместе с десятью"),
                      [(r.tier, r.copie) for r in payments.rest_oferte(con, _row(con, "c4"), datetime.now(timezone.utc))], [("plus", 5), ("premium", 10)])
            p, _ = _rest(con, 10, "premium", "c4")
            res.check(say("новое за остаток минус прежнее: и вариант, и опция"), p["amount"], cost(PREMIUM + X10 - PLUS - P1, "c4"))
            _bani(con, p["reference"], way)
            row = con.execute("SELECT * FROM issues WHERE clinic_id='c4' ORDER BY seq DESC LIMIT 1").fetchone()
            res.check(say("сразу Premium и десятеро, срок тот же, файл новый с тем же концом"),
                      (_s(con, "c4")["tier"], _s(con, "c4")["price"], _la(con, 0, 74, cid="c4"), row["seq"], row["valid_until"][:10]),
                      ("premium", PREMIUM, [10, 10], 2, _s(con, "c4")["valid_until"][:10]))
            res.check(say("подарок Premium — один раз"), sms.balance(con, "c4"), config.SMS_PREMIUM_UNITS)

            _clinica(con, "c5", copie=5, days=75)
            was = dict(config.PRICES_COPIE)
            try:
                config.PRICES_COPIE["premium", 10] = 1
                config.PRICES_COPIE["plus", 5] = PREMIUM
                got = _rest(con, 10, "premium", "c5")
                res.check(say("переход дешевле оплаченного: не меньше нуля — сразу и без ноты"),
                          (got, _s(con, "c5")["tier"], _la(con, 0, 74, cid="c5"), payments.open_of(con, "c5", payments.COPIE)),
                          ((None, payments.GRATIS), "premium", [10, 10], None))
            finally:
                config.PRICES_COPIE.update(was)

            _clinica(con, "c6", tier="premium", copie=10, days=10)
            res.check(say("с Premium вниз: молчание ничего не значит"), [_refuz(_nota, con, None, tier=t, cid="c6") for t in ("plus", "basic")], ["opt_alege"] * 2)
            opt = payments.forma(con, _row(con, "c6"), "plus")
            res.check(say("и в форме с Plus ничего не отмечено, а с Premium — десять"),
                      (opt["ales"], views._opt_ales({**opt}, "plus"), views._opt_ales(payments.forma(con, _row(con, "c6"), "premium"), "premium")), (None, None, 10))
            p, _ = _nota(con, 5, cid="c6")
            _bani(con, p["reference"], way)
            res.check(say("выбрали пять: до конца оплаченного десять, дальше пять"), _la(con, 0, 9, 11, cid="c6"), [10, 10, 5])

            _clinica(con, "c7", copie=1, days=12)
            res.check(say("осталось 12 дней: доплаты нет"), (payments.rest_oferte(con, _row(con, "c7"), datetime.now(timezone.utc)), _refuz(_rest, con, 5, cid="c7")),
                      ([], "opt_nu"))
            p, _ = _nota(con, 5, cid="c7")
            _bani(con, p["reference"], way)
            res.check(say("новая ступень — в продлении, места сразу после оплаты"), (p["amount"], _la(con, 0, 11, 30, cid="c7")), (PLUS + P5, [5, 5, 5]))

            _clinica(con, "c8", days=75, year=True)
            res.check(say("оплаченный год: остаток с той же скидкой"), _rest(con, 5, cid="c8")[0]["amount"], cost(P5, "c8", True))


# ---------- нота остатка ----------


def suite_nota_rest(res: Result) -> None:
    """Нота остатка: одна, семь дней, до своего дня; в общую не входит; соседние ноты не трогает."""
    with _cloud() as con:
        _clinica(con, days=75)
        a, _ = _rest(con, 1)
        res.check("та же просьба — та же нота", _rest(con, 1)[0]["reference"], a["reference"])
        b, how = _rest(con, 5)
        res.check("другая ступень — замена, открытая одна", (how, _p(con, a["reference"])["status"], con.execute(
            "SELECT count(*) FROM payments WHERE kind='copie' AND status='pending'").fetchone()[0]), (payments.REPLACED, "rejected", 1))
        res.check("галочка условий — в самой ноте", bool(b["terms_at"]), True)
        lic, _ = _nota(con, 0)
        pack = payments.create_pack(con, _row(con), 100, 7, "kab")
        res.check("рядом с продлением и пакетом SMS", [con.execute("SELECT count(*) FROM payments WHERE status='pending' AND kind=?", (k,)).fetchone()[0]
                                                   for k in ("license", "sms", "copie")], [1, 1, 1])
        g, old = payments.create_group(con, _row(con), [(_row(con), "plus", 1, 0)], "kab")
        res.check("общая нота её не втягивает", (old, _p(con, b["reference"])["status"], [ln["amount"] for ln in payments.lines_of(con, g["id"])]),
                  ([lic["reference"]], "pending", [PLUS]))
        payments.reject(con, g, "проба", "olga")
        payments.reject(con, pack, "проба", "olga")

        _trece(con, 6)
        res.check("шесть дней — сумма держится", payments.rest_de_platit(con, _row(con), _p(con, b["reference"]), "kab")[1], payments.EXISTS)
        _trece(con, 2)
        c, how = payments.rest_de_platit(con, _row(con), _p(con, b["reference"]), "kab")
        res.check("восемь — первое обращение выставляет новую, прежняя отклонена", (how, _p(con, b["reference"])["status"], c["amount"] < b["amount"]),
                  (payments.REPLACED, "rejected", True))
        con.execute("UPDATE payments SET created_at=? WHERE id=?", (_z(_now() - 8 * DAY), c["id"]))
        con.execute("UPDATE subscriptions SET valid_until=?", (_z(_now() + 10 * DAY),))
        res.check("а в последние 14 дней новой нет — опция в продлении", (payments.rest_de_platit(con, _row(con), _p(con, c["reference"]), "kab"),
                  _p(con, c["reference"])["status"]), ((None, payments.REJECTED), "rejected"))

        con.execute("UPDATE subscriptions SET valid_until=?", (_z(_now() + 30 * DAY),))
        d, _ = _rest(con, 5)
        _trece(con, 29)
        res.check("день ноты не прошёл — задача её не трогает", (payments.rest_expirate(con, datetime.now(timezone.utc), "daily"), _p(con, d["reference"])["status"]), (0, "pending"))
        _trece(con, 2)
        res.check("прошёл — отклоняет", (payments.rest_expirate(con, datetime.now(timezone.utc), "daily"), _p(con, d["reference"])["status"]), (1, "rejected"))

        _clinica(con, "c2", acord=False, days=75)
        res.check("без приложения её нет", (_refuz(_rest, con, 5, cid="c2"), payments.open_of(con, "c2", payments.COPIE)), ("opt_acord", None))
        _clinica(con, "c3", plan="trial", days=30)
        con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c3'", (_z(_now() + 30 * DAY),))
        res.check("пробному — тоже: ему первая нота", _refuz(_rest, con, 5, cid="c3"), "opt_nu")

        # опция от пробного ещё идёт: оплаченный остаток — только за дни после него
        _clinica(con, "c4", days=75)
        con.execute("UPDATE subscriptions SET copie_rest=?, copie_gratie=3 WHERE clinic_id='c4'", (json.dumps([[3, _z(_now() + 20 * DAY)]]),))
        end = db.parse_ts(_s(con, "c4")["valid_until"])
        offer = {(o.tier, o.copie): o.amount for o in payments.rest_oferte(con, _row(con, "c4"), datetime.now(timezone.utc))}
        res.check("дни пробного даром: счёт — с их конца", offer.get(("plus", 5)), _de_verificat(P5, _now() + 20 * DAY, end, False, end.day))
        _clinica(con, "c5", copie=5, days=75)
        _bani(con, _nota(con, 0, cid="c5")[0]["reference"], BANK)
        end = db.parse_ts(_s(con, "c5")["valid_until"])
        p, _ = _rest(con, 5, cid="c5")
        res.check("ушла, но до конца прежнего срока оплачено: нота — только за новый", p["amount"], _de_verificat(P5, _now() + 75 * DAY, end, False, end.day))
        _bani(con, p["reference"], BANK)
        res.check("и опция — без дыры до самого конца", _la(con, 0, 74, 76, 100, cid="c5"), [5, 5, 5, 5])


def suite_ambele(res: Result) -> None:
    """Открыты и остаток, и продление: оплачено одно, другое, оба — картой и переводом, своя нота и общая."""
    for way in (CARD, BANK):
        say = lambda s: f"{s} [{way}]"      # noqa: E731,B023
        with _cloud() as con:
            _clinica(con, days=75)
            _copia(con)
            lic, _ = _nota(con, 0)
            r, _ = _rest(con, 5)
            _bani(con, r["reference"], way)
            new = payments.open_of(con, "c1")
            res.check(say("оплачен остаток: продление заменено таким же с опцией"), (_p(con, lic["reference"])["status"], new["amount"], new["copie"], new["months"]),
                      ("rejected", PLUS + P5, 5, 1))
            letter = payments.notify_paid(con, _p(con, r["reference"]), "olga")[0][1]
            res.ok(say("письмо называет новый номер"), f"s-a înlocuit cu {new['reference']}, cu opțiunea inclusă" in letter.body, letter.body)

            before = db.parse_ts(_s(con)["valid_until"])
            _bani(con, lic["reference"], way)
            res.check(say("пришла старая нота без опции: по ней и считаем — опция до прежнего конца"),
                      (_la(con, 0, 74, 76), db.parse_ts(_s(con)["valid_until"]) > before, _st(con, 80)), ([5, 5, 0], True, "gratie"))
            res.check(say("льгота ушедшей — 14 дней"), _s(con)["copie_gratie"], 14)

            _clinica(con, "c2", days=10)
            con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c2'", (_z(_now() + 75 * DAY),))
            r, _ = _rest(con, 5, cid="c2")
            con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c2'", (_z(_now() + 10 * DAY),))
            p, _ = _nota(con, 5, cid="c2")
            res.check(say("выбрали продление с опцией — остаток отклонён"), _p(con, r["reference"])["status"], "rejected")

            # оплачены обе: сперва продление без опции, потом остаток
            _clinica(con, "c3", days=75)
            lic, _ = _nota(con, 0, cid="c3")
            r, _ = _rest(con, 5, cid="c3")
            _bani(con, lic["reference"], way)
            res.check(say("оплачено продление без опции: остаток ждёт дальше"), (_p(con, r["reference"])["status"], _la(con, 0, cid="c3")), ("pending", [0]))
            _bani(con, r["reference"], way)
            res.check(say("а потом и он: опция до своего дня, не дальше"), (_la(con, 0, 74, 76, cid="c3"), _s(con, "c3")["copie_gratie"]), ([5, 5, 0], 14))
            res.ok(say("кабинет предлагает остаток нового срока"),
                   ("plus", 5) in [(o.tier, o.copie) for o in payments.rest_oferte(con, _row(con, "c3"), datetime.now(timezone.utc))])

            # общая нота: заменяется целиком, чужая строка не тронута
            _clinica(con, "c4", days=75)
            _clinica(con, "c5", days=75, tier="basic")
            g, _ = payments.create_group(con, _row(con, "c4"), [(_row(con, "c4"), "plus", 1, 0), (_row(con, "c5"), "basic", 12, 0)], "kab")
            r, _ = _rest(con, 5, cid="c4")
            _bani(con, r["reference"], way)
            g2 = payments.group_of(con, "c4")
            res.check(say("строка общей ноты — с опцией, соседняя прежняя"),
                      (_p(con, g["reference"])["status"], sorted((ln["clinic_id"], ln["copie"], ln["amount"]) for ln in payments.lines_of(con, g2["id"])), g2["amount"]),
                      ("rejected", [("c4", 5, PLUS + P5), ("c5", 0, 11 * BASIC)], PLUS + P5 + 11 * BASIC))
            _bani(con, g2["reference"], way)
            res.check(say("общая оплачена: опция каждой — по её строке"), (_la(con, 0, 90, cid="c4"), _la(con, 0, 90, cid="c5")), ([5, 5], [0, 0]))

            # переход на Premium при открытом продлении Plus
            _clinica(con, "c6", days=75, copie=1)
            lic, _ = _nota(con, 1, cid="c6")
            r, _ = _rest(con, 10, "premium", "c6")
            _bani(con, r["reference"], way)
            new = payments.open_of(con, "c6")
            res.check(say("переход среди срока: продление — уже на Premium с десятью"), (new["tier"], new["copie"], new["amount"]), ("premium", 10, PREMIUM + X10))

            # подписка сменилась — открытая нота остатка со старой суммой не ждёт
            _clinica(con, "c7", days=75)
            a, _ = _rest(con, 5, cid="c7")
            con.execute("UPDATE payments SET created_at=? WHERE id=?", (_z(_now() - 8 * DAY), a["id"]))
            b, how = _rest(con, 5, cid="c7")
            _bani(con, a["reference"], way)
            res.check(say("деньги пришли по заменённой ноте остатка: опция дана, новая нота закрыта"),
                      (how, _la(con, 0, cid="c7"), _p(con, b["reference"])["status"]), (payments.REPLACED, [5], "rejected"))
            _clinica(con, "c8", days=75)
            r, _ = _rest(con, 10, "premium", "c8")
            _bani(con, _nota(con, 0, "premium", cid="c8")[0]["reference"], way)
            res.check(say("продлена на Premium без опции: нота перехода закрыта, разница вариантов дважды не берётся"),
                      (_s(con, "c8")["tier"], _p(con, r["reference"])["status"]), ("premium", "rejected"))
            for cid, word, put in (("c9", "число людей", lambda: payments.set_copie(con, "c9", 5, "olga")), ("c10", "вариант", lambda: payments.set_tier(con, "c10", "premium", "olga"))):
                _clinica(con, cid, days=75)
                r, _ = _rest(con, 5, cid=cid)
                res.check(say(f"{word} — вручную: нота остатка закрыта"), (put(), _p(con, r["reference"])["status"]), ("", "rejected"))


def suite_bani(res: Result) -> None:
    """Поздние и двойные деньги, отзыв, снятие: что с опцией и что видит администратор."""
    for way in (CARD, BANK):
        say = lambda s: f"{s} [{way}]"      # noqa: E731,B023
        with _cloud() as con:
            _clinica(con, days=75)
            r, _ = _rest(con, 5)
            _bani(con, r["reference"], way)
            res.check(say("остаток в срок: опция идёт с абонементом"), (_s(con)["copie"], _s(con)["copie_rest"], "вернуть" in _todo(con)), (5, "[]", False))
            until = _s(con)["valid_until"]
            again = _bani(con, r["reference"], way)
            res.check(say("вторая оплата остатка: срока не прибавила"), (_s(con)["valid_until"], _la(con, 0, 74, 76)), (until, [5, 5, 0]))
            t = _todo(con)
            res.ok(say("администратору — клиника, нота, день и вся сумма"), again["reference"] in t and "Clinica c1" in t and f"{_now():%Y-%m-%d}" in t
                   and f"вернуть клинике всю сумму, {r['amount']} MDL" in t and r["reference"] not in t, t)
            letter = payments.notify_paid(con, _p(con, r["reference"]), "olga")[0][1]
            res.ok(say("клинике — что деньги вернутся"), "Vă întoarcem toată suma în cel mult 14 zile" in letter.body and "este plătită până la" not in letter.body, letter.body)
            res.check(say("«Деньги вернул» — один раз, и строки нет"), (payments.intors(con, again, "olga"), payments.intors(con, again, "olga"), "вернуть" in _todo(con)),
                      (True, False, False))
            res.check(say("ноте, которая права дала, возвращать нечего"), payments.intors(con, _p(con, r["reference"]), "olga"), False)

            # остаток после своего дня
            _clinica(con, "c2", days=20)
            r, _ = _rest(con, 5, cid="c2")
            _bani(con, _nota(con, 0, cid="c2")[0]["reference"], way)
            _trece(con, 21)
            _bani(con, r["reference"], way)
            res.check(say("остаток после copie_to: прав нет"), (_la(con, 0, 5, cid="c2"), "срок, за который заплачено, уже прошёл" in " ".join(
                x[0] for x in con.execute("SELECT detail FROM audit WHERE what='copie_inapoi' AND clinic_id='c2'"))), ([0, 0], True))
            res.ok(say("и строка администратору"), r["reference"] in _todo(con, "c2") and "вернуть клинике всю сумму" in _todo(con, "c2"), _todo(con, "c2"))

            # продление с опцией поздно и дважды
            _clinica(con, "c3", copie=5, days=5)
            p, _ = _nota(con, 5, cid="c3")
            _trece(con, 30)
            _bani(con, p["reference"], way)
            left = (db.parse_ts(_s(con, "c3")["valid_until"]) - _now()).days
            res.check(say("продление с опцией поздно: срок от сегодня, опция на весь"), (27 <= left <= 31, _la(con, 0, 26, cid="c3")), (True, [5, 5]))
            _bani(con, p["reference"], way)
            res.check(say("вторая оплата продления — следующий период с тем же вариантом и опцией"),
                      ((db.parse_ts(_s(con, "c3")["valid_until"]) - _now()).days > 55, _la(con, 0, 55, cid="c3"), _s(con, "c3")["tier"]), (True, [5, 5], "plus"))
            res.check(say("возвращать нечего"), "вернуть" in _todo(con, "c3"), False)

            # у конца срока заказаны две ноты: год без опции и, взамен, месяц с ней; оплачены обе
            for cid, order in (("c5", "сперва год"), ("c6", "сперва месяц")):
                _clinica(con, cid, days=5)
                year, _ = _nota(con, 0, months=12, cid=cid)
                month, _ = _nota(con, 5, cid=cid)
                for p in (year, month) if order == "сперва год" else (month, year):
                    _bani(con, p["reference"], way)
                last = next((d for d in range(400) if not _la(con, d, cid=cid)[0]), 400)
                res.ok(say(f"{order}: опция — на купленный месяц, а не на весь год"), 27 <= last <= 38 and (db.parse_ts(_s(con, cid)["valid_until"]) - _now()).days > 390, f"до дня {last}")
                body = payments.notify_paid(con, _p(con, month["reference"]), "olga")[0][1].body
                res.ok(say(f"{order}: и письмо называет её день"), f"este plătită până la {mail.ro_date(_z(tiers.copie_pana(_s(con, cid))))}" in body, body)

            # отзыв
            _clinica(con, "c4", copie=1, days=75)
            r, _ = _rest(con, 5, cid="c4")
            lic, _ = _nota(con, 1, cid="c4")
            end = db.parse_ts(_s(con, "c4")["valid_until"])
            _copia(con, "c4")
            assert revoke.revoke(con, _row(con, "c4"), "проба", revoke.CONFIRM_WORD, "olga") == ""
            t = _todo(con, "c4")
            hint = _de_verificat(PLUS + P1, _now(), end, False, end.day)
            m = re.search(r"оплачено до (\S+) — вернуть деньги за остаток \(по нынешней цене (\d+) MDL\)", t)
            res.ok(say("отозвана среди срока: день — из файла до отзыва, сумма — абонемент с опцией за остаток"),
                   m is not None and m.group(1) == f"{end:%Y-%m-%d}" and abs(int(m.group(2)) - hint) <= 1, f"{t} · ждали {hint}")
            _bani(con, r["reference"], way)
            _bani(con, lic["reference"], way)
            res.check(say("деньги после отзыва: записаны, прав нет"), (_p(con, r["reference"])["status"], _p(con, lic["reference"])["status"], _st(con, 0.01, "c4"),
                      con.execute("SELECT count(*) FROM audit WHERE what='payment_revoked' AND clinic_id='c4'").fetchone()[0]), ("paid", "paid", "suspendata", 2))
            t = _todo(con, "c4")
            res.ok(say("обе оплаты после отзыва — администратору"), r["reference"] in t and lic["reference"] in t, t)
            res.check(say("письма о действующей лицензии нет"), payments.notify_paid(con, _p(con, lic["reference"]), "olga"), [])
            res.check(say("и доплату отозванной не предлагают"), (payments.rest_oferte(con, _row(con, "c4"), datetime.now(timezone.utc)), payments.forma(con, _row(con, "c4"), "plus")),
                      ([], None))
            con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c4'", (_z(end),))
            res.check(say("даже если срок в подписке остался: доплату отозванной не предлагают"), payments.rest_oferte(con, _row(con, "c4"), datetime.now(timezone.utc)), [])

    with _cloud() as con:
        _clinica(con, "c1", copie=5, plan="trial", days=30)
        revoke.revoke(con, _row(con), "проба", revoke.CONFIRM_WORD, "olga")
        res.check("отозван пробный: возвращать нечего", "вернуть деньги за остаток" in _todo(con), False)
        _clinica(con, "c2", copie=5, days=20)
        _trece(con, 25)
        con.execute("UPDATE issues SET valid_until=? WHERE clinic_id='c2'", (_z(_now() - 5 * DAY),))
        revoke.revoke(con, _row(con, "c2"), "проба", revoke.CONFIRM_WORD, "olga")
        res.check("отозвана после конца срока: тоже", "вернуть деньги за остаток" in _todo(con, "c2"), False)

        _clinica(con, "c3", copie=5, days=75)
        end = db.parse_ts(_s(con, "c3")["valid_until"])
        res.check("сняли только опцию", payments.set_copie(con, "c3", 0, "olga", "просьба клиники"), "")
        t = _todo(con, "c3")
        m = re.search(r"снят вами, а оплачен до (\S+): вернуть деньги за остаток \(по нынешней цене (\d+) MDL\)", t)
        res.ok("строка: до какого дня оплачено и сколько стоит только опция", m is not None and m.group(1) == f"{end:%Y-%m-%d}"
               and abs(int(m.group(2)) - _de_verificat(P5, _now(), end, False, end.day)) <= 1, t)
        res.check("причина — в журнале", "причина: просьба клиники" in con.execute(
            "SELECT detail FROM audit WHERE what='copie_set' AND clinic_id='c3'").fetchone()[0], True)

        # сумма ноты со скидкой администратора — не цена варианта
        _clinica(con, "c4", copie=5, days=5)
        price = _s(con, "c4")["price"]
        was = dict(config.PRICES)
        p = payments.create(con, _row(con, "c4"), 1, 999, "olga", tier="plus", copie=5)
        try:
            config.PRICES["plus"] = 0
            payments.confirm(con, p, "olga")
            res.check("прайса варианта нет, а в ноте опция: цена подписки прежняя, не из суммы", _s(con, "c4")["price"], price)
        finally:
            config.PRICES.update(was)


class _Rupt(Exception):
    pass


def suite_atomic(res: Result) -> None:
    """Обрыв посередине оплаты: либо всё, либо ничего — ни денег без права, ни права без денег."""
    with base(), on(), _acord(), _sign():
        with db.connect(immediate=True) as con:
            _clinica(con, days=75, copie=1)
            _clinica(con, "c2", days=75, copie=1)
            refs = {"остаток": _rest(con, 5)[0]["reference"], "переход": _rest(con, 10, "premium", "c2")[0]["reference"], "продление": _nota(con, 0)[0]["reference"]}

        def shot():
            with db.connect() as con:
                return [tuple(r) for t in ("subscriptions", "payments", "issues", "audit", "receipts") for r in con.execute(f"SELECT * FROM {t} ORDER BY rowid")]
        was, seen = shot(), []
        for word, ref in refs.items():
            for name, where in (("reissue", payments), ("_scrie_copie", payments), ("_nota_cu_optiune", payments), ("create", receipts)):
                real = getattr(where, name)

                def cut(*a, real=real, **kw):
                    real(*a, **kw)
                    raise _Rupt
                setattr(where, name, cut)
                try:
                    with db.connect(immediate=True) as con:
                        payments.confirm(con, _p(con, ref), "olga")
                        raise LookupError
                except LookupError:
                    continue
                except (_Rupt, sqlite3.OperationalError):
                    seen.append((word, name))
                finally:
                    setattr(where, name, real)
                res.check(f"{word}: оборвано на {name} — база прежняя", shot() == was, True)
        res.check("якорь: каждая оплата обрывалась", sorted({w for w, _ in seen}), sorted(refs))
        with db.connect(immediate=True) as con:
            payments.confirm(con, _p(con, refs["остаток"]), "olga")
            res.check("повтор после обрыва проходит", _la(con, 0), [5])


# ---------- письма и cont de plată ----------


def suite_texte(res: Result) -> None:
    """Письма и cont de plată: с опцией — её слова, без неё — прежний текст до последней буквы."""
    was = dict(config.BANK)
    config.BANK.update({k: BANK_ENV["DP_BANK_" + n] for k, n in (("beneficiary", "BENEFICIARY"), ("iban", "IBAN"), ("bank", "NAME"), ("code", "CODE"))})
    try:
        _texte(res)
    finally:
        config.BANK.update(was)


def _jos(con, copie: int) -> float:
    """Нижняя строка cont de plată общей ноты на шесть клиник."""
    ys, real = [], pdf.Document.text

    def text(self, x, y, *a, **kw):
        ys.append(y)
        return real(self, x, y, *a, **kw)
    ids = [f"c{40 + copie * 10 + i}" for i in range(6)]
    for cid in ids:
        _clinica(con, cid, days=10, copie=copie)
        con.execute("UPDATE clinics SET address='str. Independenței 12, Chișinău' WHERE id=?", (cid,))
    g, _ = payments.create_group(con, _row(con, ids[0]), [(_row(con, cid), "plus", 1, copie) for cid in ids], "kab")
    payments.confirm(con, g, "olga")
    pdf.Document.text = text
    try:
        receipts.render(receipts.get(con, g["id"]))
    finally:
        pdf.Document.text = real
    return max(ys)


def _texte(res: Result) -> None:
    subj, body = mail.payment_letter("Clinica T", "DP-2027-000001", 520, 1, tier="plus")
    way = mail.ways_to_pay("DP-2027-000001", 520, None)
    res.check("нота без опции — слово в слово прежняя", (subj, body),
              ("DentPilot: nota de plată DP-2027-000001 pentru Clinica T",
               f"Bună ziua,\n\nPentru abonamentul DentPilot Plus (cu modulul SMS) — Clinica T, 1 lună — vă rugăm să achitați 520 MDL:\n\n{way}\n\n"
               f"{mail.change_note(None)}\n\n{mail.FOOTER}"))
    _, body = mail.payment_letter("Clinica T", "DP-2027-000001", 710, 1, tier="plus", copie=5)
    res.ok("с опцией — её имя, сколько людей и что её можно снять", "cu opțiunea „Acces de pe telefon” (Copia pe serverul DentPilot), până la 5 persoane" in body
           and "O puteți scoate până la plată" in body, body)
    with _cloud() as con:
        now = _now()
        con.execute("DELETE FROM clinics")
        _clinica(con, days=75, copie=0)
        end = _s(con)["valid_until"]
        lic = _nota(con, 0)[0]
        payments.confirm(con, lic, "olga")
        d = json.loads(receipts.get(con, lic["id"])["data"])["item"]
        a, b = (sms.local(x).strftime("%d.%m.%Y") for x in (db.parse_ts(end), db.parse_ts(_s(con)["valid_until"])))
        res.check("cont de plată без опции — прежний", (d["title"], d["detail"]), ("Abonament DentPilot Plus (cu modulul SMS)", f"1 lună, perioada {a} – {b}"))
        letter = payments.notify_paid(con, _p(con, lic["reference"]), "olga")[0][1]
        res.ok("и письмо об оплате без слова о ней", "telefon”" not in letter.body, letter.body)
        res.check("назначение у maib — прежнее", payments.subject(lic), "abonament DentPilot Plus, 1 lună")

        r, _ = _rest(con, 5)
        m = web.copie_note_letter(con, _row(con), r, "kab")
        res.ok("нота остатка: предмет, срок словами, до какого дня, сумма, как платить", f"până la {mail.ro_date(r['copie_to'])} — vă rugăm să achitați {r['amount']} MDL" in m.body
               and "până la 5 persoane" in m.body and re.search(r"\d luni și \d+ (de )?zile|\d luni|\d lună și", m.body) is not None
               and "opțiunea se activează" in m.body and "termenul se prelungește" not in m.body and r["reference"] in m.subject, m.body)
        payments.confirm(con, r, "olga")
        d = json.loads(receipts.get(con, r["id"])["data"])["item"]
        res.ok("cont de plată остатка — опция, люди, срок, день", d["title"].startswith("Opțiunea „Acces de pe telefon”") and "până la 5 persoane" in d["detail"]
               and d["detail"].endswith(f"până la {mail.ro_date(r['copie_to'])}"), repr(d))
        letter = payments.notify_paid(con, _p(con, r["reference"]), "olga")[0][1]
        res.ok("письмо об оплате: до какого дня и что копия сама не включается; cont de plată вложен",
               f"este plătită până la {mail.ro_date(r['copie_to'])}. Copia nu pornește singură" in letter.body and len(letter.files) == 1, letter.body)
        _copia(con)
        letter = payments.notify_paid(con, _p(con, r["reference"]), "olga")[0][1]
        res.ok("копия включена — просьбы включить нет", "este plătită până la" in letter.body and "pornește" not in letter.body, letter.body)
        res.check("назначение у maib — опция", payments.subject(r), f"opțiunea „Acces de pe telefon” pentru până la 5 persoane, până la {mail.ro_date(r['copie_to'])}")

        _clinica(con, "c2", days=10, copie=5)
        p, _ = _nota(con, 5, cid="c2")
        payments.confirm(con, p, "olga")
        d = json.loads(receipts.get(con, p["id"])["data"])["item"]
        res.ok("cont de plată продления называет опцию", d["title"] == "Abonament DentPilot Plus, cu opțiunea „Acces de pe telefon” (Copia pe serverul DentPilot), până la 5 persoane", repr(d))
        letter = payments.notify_paid(con, _p(con, p["reference"]), "olga")[0][1]
        res.ok("письмо о продлении — и об опции", f"Opțiunea „Acces de pe telefon” este plătită până la {mail.ro_date(_s(con, 'c2')['valid_until'])}. Porniți copia" in letter.body, letter.body)

        jos = {n: _jos(con, n) for n in (0, 5)}
        res.ok("общая нота на шесть клиник с опцией — на одном листе и не длиннее, чем без неё", jos[5] <= min(jos[0], pdf.A4[1] - 12), repr(jos))

        # напоминания пробному, у которого телефоны подключены
        end = now + 3 * DAY
        on_, off = (mail.reminder_letter("expiring", "T", "trial", end, end + 3 * DAY, 3, None, phones=x)[1] for x in (True, False))
        res.ok("пробному с телефонами — что с ними будет", f"Telefoanele echipei merg până la {end:%d.%m.%Y} și încă 3 zile." in on_, on_)
        res.ok("без телефонов — ни слова", "Telefoanele" not in off, off)


# ---------- двери ----------


def _tel(html: str) -> str:
    """Раздел опции кабинета."""
    i = html.find("<h2>Acces de pe telefon</h2>")
    return html[i:html.find("<section", i)] if i >= 0 else ""


@contextlib.contextmanager
def _srv(**more):
    with tempfile.TemporaryDirectory(prefix="dp_plata_") as d, switched() as env:
        file = pathlib.Path(d) / PDF
        file.write_bytes(_pdf("ACORD"))
        with Server(env={**env, **BANK_ENV, "DP_ACORD_COPIE": str(file), "DP_TRIAL_MODE": "auto", "DP_TRIAL_NOTIFY": "o@exemplu.test", **more}) as s:
            yield s


def _pe(s: Server, cid: str, days: int, **cols) -> None:
    cols = {"plan": "standard", "valid_until": _z(_now() + days * DAY), "copie": 0, "copie_rest": "[]", **cols}
    _sql(s, f"UPDATE subscriptions SET {', '.join(f'{k}=?' for k in cols)} WHERE clinic_id=?", *cols.values(), cid)


def _open(s: Server, cid: str, kind: str) -> tuple:
    rows = _sql(s, "SELECT reference, amount, copie, method, id FROM payments WHERE clinic_id=? AND status='pending' AND kind=? ORDER BY id DESC", cid, kind)
    return rows[0] if rows else ()


def suite_cabinet(res: Result) -> None:
    """Кабинет по сети: выбор ступени, доплата, замена, общая нота, чужая страница и сессия кнопки программы."""
    way = "/cont/telefon/nota"
    with _srv() as s:
        cab, admin = _enter(s, DIRECTOR), Client(s.url).login()
        cid = _register(s, cab)
        _pe(s, cid, 75)
        end = _sql(s, "SELECT valid_until FROM subscriptions WHERE clinic_id=?", cid)[0][0]
        t = _tel(cab.get("/cont").body)
        res.ok("приложения нет: цены видны, купить нельзя", "până la 5 persoane · " in t and way not in t and "Mai întâi acceptați acordul" in t, t)
        res.check("и дверь закрыта", _msg(cab.post(way, ce="plus:5", terms="1")), "opt_acord")
        cab.post("/cont/telefon/acord", acord="1", versiune="27.12.2026")
        t = _tel(cab.get("/cont").body)
        res.ok("принято: ступени с суммой, до какого дня, нужен ли ещё платёж", f"action='{way}'" in t and "value='plus:1'" in t and "value='plus:5'" in t
               and "value='premium:10'" in t and f"Abonamentul este plătit până la {mail.ro_date(end)}. Pentru opțiune plătiți acum numai restul" in t
               and "intră în nota abonamentului" in t, t)
        res.check("без галочки, мусор, чужая пара", [_msg(cab.post(way, **kw)) for kw in ({"ce": "plus:5"}, {"ce": "x", "terms": "1"}, {"ce": "plus:10", "terms": "1"},
                                                                                         {"ce": "", "terms": "1"})], ["need_terms", "opt_nu", "opt_nu", "opt_nu"])
        res.check("чужая страница, без входа", (cab._do(way, b"ce=plus:5&terms=1", {"Origin": "https://evil.example", "Content-Type": "application/x-www-form-urlencoded"}).status,
                                               Client(s.url).post(way, ce="plus:5", terms="1").location.split("?")[0]), (403, "/cont/login"))
        n, acts = len(_letters(s)), _sql(s, "SELECT count(*) FROM terms_acceptances WHERE source='pay'")[0][0]
        r = cab.post(way, ce="plus:5", terms="1")
        ref, amount, people, *_ = _open(s, cid, "copie")
        res.check("нота выставлена", (_msg(r), r.location.endswith("#plati"), people), ("note_created", True, 5))
        res.ok("письмо с ней — клинике", [x for x in _letters(s)[n:] if ref in x[1] and f"{amount} MDL" in x[2]] != [], repr(_letters(s)[n:])[:900])
        res.check("акт условий — один", _sql(s, "SELECT count(*) FROM terms_acceptances WHERE source='pay'")[0][0], acts + 1)
        r = cab.post(way, ce="plus:5", terms="1")
        res.check("повтор: та же нота, акт прежний", (_msg(r), _open(s, cid, "copie")[0], _sql(s, "SELECT count(*) FROM terms_acceptances WHERE source='pay'")[0][0]),
                  ("note_exists", ref, acts + 1))
        t = _tel(cab.get("/cont").body)
        res.ok("открытая нота — в разделе: номер, сумма, реквизиты", ref in t and "în așteptare" in t and "MD00TEST" in t, t)
        res.check("продлить с опцией, пока до конца далеко, — нельзя", _msg(cab.post("/cont/nota", months="1", tier="plus", terms="1", copie="5")), "opt_rest")
        home = cab.get("/cont").body
        form = home[home.index("action='/cont/nota'"):]
        form = form[:form.index("</form>")]
        res.check("и форма продления выбора не даёт", "name='copie'" in form, False)

        page = admin.get(f"/admin/clinics/{cid}").body
        res.ok("админка: нота словами", "телефоны до 5 чел., Plus, остаток до" in _text(page), "")
        pid = _open(s, cid, "copie")[4]
        res.check("админ: письмо повторить можно", _msg(admin.post(f"/admin/payments/{pid}/mail")), "payment_mailed")
        res.ok("и это письмо об опции", ref in _letters(s)[-1][1] and "Acces de pe telefon" in _letters(s)[-1][1], _letters(s)[-1][1])
        r = admin.post(f"/admin/payments/{pid}/confirm")
        res.check("перевод подтверждён", (_msg(r), _sql(s, "SELECT copie FROM subscriptions WHERE clinic_id=?", cid)), ("payment_confirmed_copie_mailed", [(5,)]))
        t = _tel(cab.get("/cont").body)
        res.ok("кабинет: до какого дня, включить — в программе; дальше — только Premium", f"Plătit până la {mail.ro_date(end)}, dar nepornit" in _text(t)
               and "value='premium:10'" in t and "value='plus:" not in t, _text(t))
        r = admin.post(f"/admin/payments/{pid}/repeat", sure="1")
        back = _sql(s, "SELECT max(id) FROM payments WHERE clinic_id=? AND kind='copie'", cid)[0][0]
        res.check("ещё один перевод: записан, прав нет", (_msg(r), _sql(s, "SELECT copie, valid_until FROM subscriptions WHERE clinic_id=?", cid)), ("payment_confirmed_inapoi", [(5, end)]))
        page = admin.get(f"/admin/clinics/{cid}").body
        res.ok("«Ждёт вас» — с кнопкой", f"action='/admin/payments/{back}/inapoi'" in page and "прав не прибавила" in page, "")
        way2 = f"/admin/payments/{back}/inapoi"
        res.check("«Деньги вернул»: без входа, чужая страница, да, второй раз, чужая нота",
                  (Client(s.url).post(way2).location, admin._do(way2, b"", {"Origin": "https://evil.example"}).status, _msg(admin.post(way2)), _msg(admin.post(way2)),
                   admin.post("/admin/payments/99999/inapoi").status),
                  ("/admin/login", 403, "payment_returned", "payment_not_owed", 404))
        res.check("строки больше нет", "прав не прибавила" in admin.get(f"/admin/clinics/{cid}").body, False)

        # последние 14 дней: выбор — в форме продления
        _pe(s, cid, 10, copie=5)
        home = cab.get("/cont").body
        form = home[home.index("action='/cont/nota'"):]
        form = form[:form.index("</form>")]
        checked = re.findall(r"<input type='radio' name='copie' value='(\d+)'[^>]* checked", form)
        res.check("у платившего отмечена его ступень", checked, ["5"])
        res.ok("сумма — вместе с опцией", views._mdl(PLUS + P5) + " MDL" in form and "cu acces de pe telefon" in form, form)
        res.ok("что будет, если снять или взять меньше", "Fără opțiune telefoanele merg până la" in form and "după aceea — o persoană" in form, _text(form))
        res.check("нота с опцией и смена в открытой", [(_msg(cab.post("/cont/nota", months="1", tier="plus", terms="1", copie=n)), _open(s, cid, "license")[1:3])
                                                     for n in ("5", "0", "", "1")],
                  [("note_created", (PLUS + P5, 5)), ("note_replaced", (PLUS, 0)), ("note_exists", (PLUS, 0)), ("note_replaced", (PLUS + P1, 1))])
        res.check("мусор вместо числа", [_msg(cab.post("/cont/nota", months="12", tier="plus", terms="1", copie=x)) for x in ("abc", "-1", "٥", "9999999", "3")], ["opt_nu"] * 5)
        res.check("нота прежняя", _open(s, cid, "license")[1:3], (PLUS + P1, 1))

        # общая нота: выбор в каждой строке, у филиала без приложения закрыт
        _add(cab, cid)
        bid = _sql(s, "SELECT id FROM clinics WHERE id<>?", cid)[0][0]
        _pe(s, bid, 10)
        page = cab.get("/cont/nota-comuna").body
        res.ok("общая нота: у главной выбор, у филиала — почему нельзя", f"name='p_{cid}'" in page and f"name='p_{bid}'" not in page
               and "Mai întâi acceptați acordul privind copia pe server." in page, page[-4000:])
        f = {f"t_{cid}": "plus", f"m_{cid}": "1", f"t_{bid}": "basic", f"m_{bid}": "1", "terms": "1"}
        res.check("филиалу без приложения опцию не выставить", _msg(cab.post("/cont/nota-comuna", **f, **{f"p_{cid}": "5", f"p_{bid}": "5"})), "opt_acord")
        res.check("главной — можно", _msg(cab.post("/cont/nota-comuna", **f, **{f"p_{cid}": "5"})), "group_replaced")
        res.check("строки: опция только у главной", sorted(_sql(s, "SELECT l.clinic_id=?, l.copie, l.amount FROM payment_lines l JOIN payments p ON p.id=l.payment_id "
                                                                  "WHERE p.status='pending'", cid)), [(0, 0, BASIC), (1, 5, PLUS + P5)])
        page = cab.get("/cont/nota-comuna").body
        res.ok("открытая общая нота называет опцию строки", "cu acces de pe telefon: până la 5 persoane" in page, page[-4000:])
        log = s.log()
        res.ok("в логе ни трейсбека", "Traceback" not in log, log[-2000:])


def suite_plata(res: Result) -> None:
    """Страница оплаты без входа: оставить или снять опцию, добавить нельзя; остаток картой — callback, возврат, повтор."""
    fake = FakeMaib()
    try:
        with _srv(**fake.env) as s:
            cab, admin, anon = _enter(s, DIRECTOR), Client(s.url).login(), Client(s.url)
            cid = _register(s, cab)
            cab.post("/cont/telefon/acord", acord="1", versiune="27.12.2026")
            _pe(s, cid, 10)
            cab.post("/cont/nota", months="1", tier="plus", terms="1", copie="0")
            url = re.search(r"/plata/[\w.\-]+", [x for x in _letters(s) if "/plata/" in x[2]][-1][2]).group(0)
            page = anon.get(url).body
            res.ok("опции не было: выбора нет, сказано где взять", "name='copie'" not in page and "se adaugă din contul clinicii" in page, page[-3000:])
            res.check("и подделанной формой не добавить", (_msg(anon.post(url, months="1", tier="plus", terms="1", copie="5")), _open(s, cid, "license")[2]), ("opt_add", 0))
            cab.post("/cont/nota", months="1", tier="plus", terms="1", copie="1")
            page = anon.get(url).body
            res.check("опция в ноте: оставить или снять, больше — нельзя", (sorted(set(re.findall(r"name='copie' value='(\d+)'", page))),
                      _msg(anon.post(url, months="1", tier="plus", terms="1", copie="5"))), (["0", "1", "10"], "opt_add"))
            res.check("молчание оставляет как в ноте", (_msg(anon.post(url, months="12", tier="plus", terms="1")), _open(s, cid, "license")[1:3]), ("note_replaced", (11 * (PLUS + P1), 1)))
            res.check("сняли", (_msg(anon.post(url, months="1", tier="plus", terms="1", copie="0")), _open(s, cid, "license")[1:3]), ("note_replaced", (PLUS, 0)))

            # пробный с включённой копией: выбор обязателен и здесь
            _sql(s, "UPDATE payments SET status='rejected' WHERE status='pending'")
            _pe(s, cid, 10, plan="trial", grace_days=3)
            _sql(s, "INSERT INTO copii(clinic_id, kid, loc, stare) VALUES(?, 'k', 'x', 'la_zi')", cid)
            doors = {"/plata": lambda **kw: anon.post(url, months="1", tier="plus", terms="1", **kw), "кабинет": lambda **kw: cab.post("/cont/nota", months="1", tier="plus", terms="1", **kw),
                     "общая": lambda **kw: cab.post("/cont/nota-comuna", terms="1", **{f"t_{cid}": "plus", f"m_{cid}": "1"}),
                     "админ": lambda **kw: admin.post(f"/admin/clinics/{cid}/payments", months="1", amount="", send="", tier="plus", **kw)}
            res.check("без выбора ноты нет ни на одной двери", {k: _msg(f()) for k, f in doors.items()}, dict.fromkeys(doors, "opt_alege"))
            res.check("ни одной", _open(s, cid, "license"), ())
            page = anon.get(url).body
            res.ok("страница спрашивает и ничего не отметила", "Telefoanele echipei după perioada de probă" in page
                   and not re.search(r"name='copie'[^>]*checked", page) and "Alegeți mai întâi" in anon.get(url + "?msg=opt_alege").body, page[-3000:])
            res.check("форма админа с опцией: сумма прайса", (_msg(doors["админ"](copie="5")), _open(s, cid, "license")[1:3]), ("payment_created", (PLUS + P5, 5)))
            _sql(s, "UPDATE payments SET status='rejected' WHERE status='pending'")
            _sql(s, "DELETE FROM copii")

            # остаток картой
            _pe(s, cid, 75)
            r = cab.post("/cont/telefon/nota", ce="plus:5", terms="1", method="card")
            ref, amount, _, method, pid = _open(s, cid, "copie")
            pay_id = _sql(s, "SELECT provider_id FROM payments WHERE id=?", pid)[0][0]
            res.check("«картой» ведёт в maib с той же суммой", (r.location.startswith("https://checkout.maib.md/"), method, fake.bodies[-1]["amount"]), (True, "card", float(amount)))
            page = anon.get(url).body
            res.ok("нота остатка — и на странице оплаты, со своими словами", ref in page and "opțiunea „Acces de pe telefon”" in page and "pachetul SMS" not in page, page[-3500:])
            fake.set_status(pay_id, "Completed")
            res.check("callback — оплачена, опция дана", (json.loads(fake.post(anon, pay_id).body)["outcome"], _sql(s, "SELECT copie FROM subscriptions WHERE clinic_id=?", cid)),
                      ("paid", [(5,)]))
            n = _sql(s, "SELECT count(*) FROM audit WHERE what='payment_paid'")[0][0]
            fake.post(anon, pay_id)
            back = _text(anon.get(f"/pay/ok?checkoutId={pay_id}").body)
            res.check("второй callback и возврат браузера — ничего сверх", _sql(s, "SELECT count(*) FROM audit WHERE what='payment_paid'")[0][0], n)
            res.ok("страница возврата: до какого дня и что включить в программе", "Opțiunea este plătită până la" in back and "Porniți copia în program" in back, back)
            res.check("повтор карты к оплаченной ноте", _msg(anon.post(url, ref=ref, terms="1", method="card")), "note_gone")

            # сумма устарела
            _pe(s, cid, 75)
            cab.post("/cont/telefon/nota", ce="plus:5", terms="1")
            ref = _open(s, cid, "copie")[0]
            _sql(s, "UPDATE payments SET created_at=? WHERE reference=?", _z(_now() - 8 * DAY), ref)
            calls = fake.calls["pay"]
            r = anon.post(url, ref=ref, terms="1", method="card")
            res.check("нота старше недели: новая сумма, в банк не увели", (_msg(r), _open(s, cid, "copie")[0] != ref, fake.calls["pay"]), ("opt_nou", True, calls))
            ref = _open(s, cid, "copie")[0]
            _sql(s, "UPDATE payments SET created_at=? WHERE reference=?", _z(_now() - 8 * DAY), ref)
            res.check("в кабинете — так же", (_msg(cab.post("/cont/telefon/nota", ref=ref, terms="1", method="card")), fake.calls["pay"]), ("opt_nou", calls))

            # callback не дошёл: подбирает задача
            cab.post("/cont/telefon/nota", ref=_open(s, cid, "copie")[0], terms="1", method="card")
            ref, *_, pid = _open(s, cid, "copie")
            fake.set_status(_sql(s, "SELECT provider_id FROM payments WHERE id=?", pid)[0][0], "Completed")
            import subprocess
            subprocess.run([sys.executable, "-m", "app.jobs", "cards"], cwd=str(CLOUD), env=s.env, capture_output=True, timeout=60)
            res.check("задача нашла оплату и дала опцию", (_sql(s, "SELECT status FROM payments WHERE reference=?", ref), _sql(s, "SELECT copie FROM subscriptions WHERE clinic_id=?", cid)),
                      ([("paid",)], [(5,)]))
            log = s.log()
            res.ok("в логе ни трейсбека", "Traceback" not in log, log[-2000:])

        # доплата нулевая: нота продления заменяется молча только в базе, клинике — письмо с новой
        with _srv(**fake.env, DP_PRICE_COPIE_PLUS_5="900") as s:
            cab, anon = _enter(s, DIRECTOR), Client(s.url)
            cid = _register(s, cab)
            cab.post("/cont/telefon/acord", acord="1", versiune="27.12.2026")
            for door in ("кабинет", "/plata"):
                _sql(s, "UPDATE payments SET status='rejected' WHERE status='pending'")
                _pe(s, cid, 75, copie=5, tier="plus")
                cab.post("/cont/nota", months="1", tier="plus", terms="1", copie="5")
                old, n = _open(s, cid, "license")[0], len(_letters(s))
                if door == "кабинет":
                    r = cab.post("/cont/telefon/nota", ce="premium:10", terms="1")
                else:
                    url = re.search(r"/plata/[\w.\-]+", [x for x in _letters(s) if "/plata/" in x[2]][-1][2]).group(0)
                    _sql(s, "INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, kind, tier, copie, copie_to, created_at) "
                            "SELECT clinic_id, 1, 'MDL', 'transfer', 'pending', 'DP-2019-000001', 0, 'copie', 'premium', 10, valid_until, ? FROM subscriptions "
                            "WHERE clinic_id=?", _z(_now() - 8 * DAY), cid)
                    r = anon.post(url, ref="DP-2019-000001", terms="1", method="card")
                new = _open(s, cid, "license")
                res.check(f"доплаты нет [{door}]: дано сразу, продление заменено", (_msg(r), new[0] != old, new[2]), ("opt_gratis", True, 10))
                res.ok(f"доплаты нет [{door}]: письмо с новой нотой — клинике", any(new[0] in x[1] for x in _letters(s)[n:]), repr(_letters(s)[n:])[:900])
    finally:
        fake.close()


LUNG = "Centrul Stomatologic „Zâmbet & Sănătate” S.R.L. — filiala Bălți, str. Ștefan cel Mare și Sfânt nr. 128/4, et. 2: Ţară, Îngrijire"


def _la_banca(con, fake: FakeMaib, p) -> str:
    """Описание, которое ушло в банк за этой нотой."""
    card = payments.card_ask(payments.card_plan(con, p, _row(con, p["clinic_id"])), fresh=True)
    return fake.bodies[-1]["orderInfo"]["description"] if card.new else f"банк отказал: {card.error}"


def suite_banca(res: Result) -> None:
    """Что видит банк: описание заказа у каждого вида ноты и назначение перевода по IBAN."""
    fake = FakeMaib()
    names = ("BANK", "MAIB_BASE_URL", "MAIB_CLIENT_ID", "MAIB_CLIENT_SECRET", "MAIB_SIGNATURE_KEY", "BASE_URL")
    was = {k: getattr(config, k) for k in names}
    try:
        config.BANK = {"beneficiary": "Exemplu", "iban": "MD00TEST", "bank": "maib", "code": "1"}
        config.MAIB_BASE_URL, config.MAIB_CLIENT_ID, config.MAIB_CLIENT_SECRET = fake.url, CLIENT, SECRET
        config.MAIB_SIGNATURE_KEY, config.BASE_URL = SIGKEY, "https://cloud.dentpilot.md"
        maib._token.update(value="", until=0.0)
        for word, name in (("длинное имя", LUNG), ("имя кириллицей", "Стоматология «Улыбка» — №1")):
            with _cloud() as con:
                for cid, kw in (("c1", {"days": 10}), ("c2", {}), ("c3", {"copie": 1}), ("c4", {}), ("c5", {"days": 10}), ("c6", {"days": 10})):
                    _clinica(con, cid, **kw)
                con.execute("UPDATE clinics SET name=?", (name,))
                group, _ = payments.create_group(con, _row(con, "c5"), [(_row(con, "c5"), "plus", 1, 5), (_row(con, "c6"), "plus", 12, 1)], "kab")
                notes = {"продление с опцией": (_nota(con, 5, months=12)[0], "abonament DentPilot Plus cu optiunea Acces de pe telefon 12 luni"),
                         "остаток": (_rest(con, 5, cid="c2")[0], "optiunea Acces de pe telefon pentru pana la 5 persoane pana la"),
                         "смена ступени": (_rest(con, 5, cid="c3")[0], "optiunea Acces de pe telefon pentru pana la 5 persoane pana la"),
                         "переход на Premium": (_rest(con, 10, "premium", "c4")[0], "optiunea Acces de pe telefon pentru pana la 10 persoane pana la"),
                         "общая нота": (group, "abonament DentPilot nota comuna pentru 2 clinici")}
                for kind, (p, what) in notes.items():
                    text, ref = _la_banca(con, fake, p), p["reference"]
                    res.ok(f"банку [{kind}, {word}]: только латиница, цифры, пробел и дефис, номер ноты цел",
                           re.fullmatch(r"[A-Za-z0-9 -]{1,125}", text) is not None and text.startswith(f"DentPilot {ref} {what}"), repr(text))
                    body = web.payment_letter(con, _row(con, p["clinic_id"]), p, "kab").body
                    res.check(f"перевод [{kind}, {word}]: в назначении один номер ноты", re.findall(r"Destinația plății: (.*)", body), [ref])
    finally:
        for k, v in was.items():
            setattr(config, k, v)
        maib._token.update(value="", until=0.0)
        fake.close()


def suite_un_leu(res: Result) -> None:
    """Раздел закрыт: администратор выставляет ноту с опцией и остаток на 1 лей, клиника опции не видит и сама не купит."""
    fake = FakeMaib()
    try:
        with Server(env={**BANK_ENV, **fake.env, **{f"DP_PRICE_COPIE_{t.upper()}_{n}": "" for t, ns in tiers.LOCURI.items() for n in ns}}) as s:
            cab, admin, anon = _enter(s, DIRECTOR), Client(s.url).login(), Client(s.url)
            cid = _register(s, cab)
            admin.post(f"/admin/clinics/{cid}/issue", plan="standard", valid_until=f"{_now() + 75 * DAY:%Y-%m-%d}", grace_days="14", reason="проба")
            way = f"/admin/clinics/{cid}/payments"
            nota = lambda **kw: _msg(admin.post(way, **{"months": "copie", "amount": "1", "send": "", "tier": "plus", "copie": "5", **kw}))      # noqa: E731
            copie = lambda: _sql(s, "SELECT tier, copie FROM subscriptions WHERE clinic_id=?", cid)[0]      # noqa: E731
            _pe(s, cid, 75, tier="plus")
            res.check("без галочки пробы ноты без приложения нет", (nota(), nota(months="1"), _open(s, cid, "copie"), _open(s, cid, "license")), ("opt_proba", "opt_proba", (), ()))
            res.ok("галочка в форме есть и не отмечена", re.search(r"name='proba' value='1'>", admin.get(f"/admin/clinics/{cid}").body) is not None, "")
            plain, nota = nota, lambda **kw: plain(**{"proba": "1", **kw})
            res.check("отказы остатка: ноль, минус, не число, без суммы и без цены, чужая пара, вариант ниже",
                      [nota(**kw) for kw in ({"amount": "0"}, {"amount": "-1"}, {"amount": "x"}, {"amount": ""}, {"copie": "10"}, {"copie": ""}, {"tier": "basic"})],
                      ["bad_amount"] * 3 + ["tier_not_sold"] + ["copie_pair"] * 3)
            page = _text(admin.get(f"/admin/clinics/{cid}").body)
            res.ok("форма: остаток срока, ступени без цены, раздел закрыт", "до конца оплаченного срока — только доступ с телефона" in page
                   and "без цены" in page and "раздел закрыт: клиника его не видит" in page, page[-3000:])

            res.check("остаток на 1 лей переводом", (nota(send="1"), _open(s, cid, "copie")[1:4]), ("payment_created_mailed", (1, 5, "transfer")))
            res.check("вторую не выставить", nota(), "note_pending")
            ref, *_, pid = _open(s, cid, "copie")
            line = lambda ref: _sql(s, "SELECT detail FROM audit WHERE what='payment_new' AND detail LIKE ?", ref + ":%")[0][0]      # noqa: E731
            res.ok("в журнале у этой ноты — «без приложения»", line(ref).endswith("; без приложения, проба"), line(ref))
            home = cab.get("/cont").body
            res.check("кабинет клиники опцию не предлагает: видна только строка выставленной ноты",
                      ([w for w in ("<h2>Acces de pe telefon</h2>", "/cont/telefon/nota", "name='copie'") if w in home], ref in home), ([], True))
            res.check("и сама она не купит", (cab.post("/cont/telefon/nota", ce="plus:5", terms="1").status, _msg(cab.post("/cont/nota", months="1", tier="plus", terms="1", copie="5"))),
                      (404, "opt_nu"))
            res.check("перевод подтверждён: опция дана по виду ноты", (_msg(admin.post(f"/admin/payments/{pid}/confirm")), copie()), ("payment_confirmed_copie_mailed", ("plus", 5)))
            res.check("те же места ещё раз — нечего доплачивать", nota(), "copie_platit")
            res.ok("карточка: сколько человек и до какого дня", "до 5 чел. действует" in " ".join(_text(admin.get(f"/admin/clinics/{cid}").body).split()), "")

            res.check("переход на Premium на 1 лей картой", (nota(tier="premium", copie="10", method="card"), _open(s, cid, "copie")[1:4], fake.bodies[-1]["amount"]),
                      ("card_created", (1, 10, "card"), 1.0))
            pay_id = _sql(s, "SELECT provider_id FROM payments WHERE id=?", _open(s, cid, "copie")[4])[0][0]
            fake.set_status(pay_id, "Completed")
            res.check("callback: вариант и десять человек", (json.loads(fake.post(anon, pay_id).body)["outcome"], copie()), ("paid", ("premium", 10)))

            _pe(s, cid, 10, tier="plus")
            res.check("продление с опцией на 1 лей", (nota(months="1", send="1"), _open(s, cid, "license")[1:3]), ("payment_created_mailed", (1, 5)))
            res.ok("и у ноты продления", line(_open(s, cid, "license")[0]).endswith("; без приложения, проба"), line(_open(s, cid, "license")[0]))
            url = re.search(r"/plata/[\w.\-]+", [x for x in _letters(s) if "/plata/" in x[2]][-1][2]).group(0)
            r = anon.post(url, months="1", tier="plus", terms="1", method="card")
            res.check("карта со страницы оплаты: та же нота, тот же лей", (r.location.startswith("https://checkout.maib.md/"), fake.bodies[-1]["amount"]), (True, 1.0))
            pay_id = _sql(s, "SELECT provider_id FROM payments WHERE id=?", _open(s, cid, "license")[4])[0][0]
            fake.set_status(pay_id, "Completed")
            fake.post(anon, pay_id)
            res.check("оплачено: опция на новый срок", copie(), ("plus", 5))
            words = ("acces de pe telefon", "opțiune", "copia pe server", "name='copie'")
            seen = {k: [w for w in words if w in x.lower()] for k, x in (("кабинет", re.sub(r"<tr.*?</tr>", "", cab.get("/cont").body, flags=re.S)), ("/plata", anon.get(url).body))}
            res.check("оплачено, раздел закрыт: ни слова об опции, кроме строк самих нот", seen, {"кабинет": [], "/plata": []})
            res.check("и следующую ноту клиника получает без неё", (_msg(cab.post("/cont/nota", months="1", tier="plus", terms="1")), _open(s, cid, "license")[1:3]), ("note_created", (PLUS, 0)))
            off = f"/admin/clinics/{cid}/copie"
            res.check("после пробы: поставить вручную нельзя, снять можно", (admin.post(off, n="5").status, _msg(admin.post(off, n="0", why="проба")), copie()), (404, "copie_set", ("plus", 0)))
            admin.post(f"/admin/clinics/{cid}/tier", tier="basic")
            day = f"{_now() + 3 * DAY:%Y-%m-%d}"
            code = _msg(admin.post(f"/admin/clinics/{cid}/issue", kind="dates", valid_until=day, grace_days="14", reason="после пробы"))
            res.check("и вариант, и прежний день возвращаются вручную", (code, _sql(s, "SELECT tier, copie, substr(valid_until, 1, 10) FROM subscriptions WHERE clinic_id=?", cid)[0]),
                      ("issued", ("basic", 0, day)))
            _pe(s, cid, 75, plan="trial")
            res.check("пробному остаток не выставить", nota(), "copie_trial")
            log = s.log()
            res.ok("в логе ни трейсбека", "Traceback" not in log, log[-2000:])
    finally:
        fake.close()


def suite_fara_acord(res: Result) -> None:
    """Нота без приложения: проба — только в админке и только при закрытом разделе; копию она не открывает и после открытия."""
    with _cloud() as con:
        now = datetime.now(timezone.utc)
        for cid in ("c1", "c2", "c3"):
            _clinica(con, cid, days=75, acord=False)
        con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c2'", (_z(_now() + 10 * DAY),))
        rest_ = lambda cid, proba: payments.rest_admin(con, _row(con, cid), "plus", 5, 1, "olga", proba)      # noqa: E731
        prel = lambda cid, proba: payments.copie_nota(con, _row(con, cid), _s(con, cid), "plus", 5, admin=True, proba=proba)      # noqa: E731
        res.check("раздел открыт: приложение обязательно и администратору, галочка не помогает",
                  [_refuz(rest_, "c1", x) for x in (False, True)] + [_refuz(prel, "c2", x) for x in (False, True)], ["opt_acord"] * 4)
        phones.ON = False
        try:
            res.check("раздел закрыт: без галочки — отказ, с ней — можно", (_refuz(rest_, "c1", False), _refuz(prel, "c2", False), prel("c2", True)), ("opt_proba", "opt_proba", 5))
            con.execute("UPDATE subscriptions SET copie=5 WHERE clinic_id='c3'")
            con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id='c3'", (_z(_now() + 10 * DAY),))
            res.check("нота клиники после пробы — без опции, цены в прайсе есть",
                      (tiers.copie_sold("plus") != [], payments.pastrat(con, "c3", _s(con, "c3"), "plus")), (True, 0))
            res.check("и выставляется", _nota(con, None, cid="c3")[0]["copie"], 0)
            res.check("клиника и с галочкой не купит", _refuz(payments.copie_nota, con, _row(con, "c2"), _s(con, "c2"), "plus", 5, proba=True), "opt_nu")
            payments.confirm(con, rest_("c1", True), "olga")
            res.check("оплачено, раздел закрыт: люди записаны, копия закрыта", (_la(con, 0), copii._right(con, _row(con), now)), ([5], copii.refuse("opt_inchis")))
        finally:
            phones.ON = True
        res.check("раздел открыли: без приложения копия закрыта", copii._right(con, _row(con), now), copii.refuse("no_acord"))
        page = views._cont_copie(optiune.vedere(con, _row(con), now), "plus", "", False, payments.forma(con, _row(con), "plus"))
        res.ok("кабинет предлагает принять приложение, а не платить ещё раз", "action='/cont/telefon/acord'" in page and "/cont/telefon/nota" not in page
               and "până la 5 persoane ·" not in page, page)
        optiune_da(con, "c1", 5)
        res.check("приняли — открыта", copii._right(con, _row(con), now), None)


def suite_buton(res: Result) -> None:
    """Кабинет из кнопки программы: опцию можно оставить или снять, добавить — только после полного входа."""
    with _srv() as s:
        cab = _enter(s, DIRECTOR)
        cid = _register(s, cab)
        cab.post("/cont/telefon/acord", acord="1", versiune="27.12.2026")
        _pe(s, cid, 10)
        btn = Client(s.url)
        _intra(btn, _link(Client(s.url), _token_of(s, cid))[1])
        nota = lambda c, n: (_msg(c.post("/cont/nota", months="1", tier="plus", terms="1", copie=n)), (_open(s, cid, "license") or (0,) * 3)[2])      # noqa: E731
        page = btn.get("/cont").body
        res.ok("выбора в форме нет, сказано, где взять", "name='copie'" not in page and "după intrarea cu Google" in page, page[-3000:])
        res.check("подделанная форма опцию не добавит", nota(btn, "5"), ("opt_add", 0))
        res.check("полный вход — добавит; кнопка — оставит и снимет", (nota(cab, "5"), nota(btn, "5"), nota(btn, "0")),
                  (("note_created", 5), ("note_exists", 5), ("note_replaced", 0)))


def suite_inchis(res: Result) -> None:
    """Раздел закрыт (`phones.ON`): опция не продаётся, дверей нет, страницы о ней молчат."""
    res.check("якорь: у клиник раздел закрыт", phones.ON, False)
    with Server(env={**BANK_ENV}) as s:
        cab, admin = _enter(s, DIRECTOR), Client(s.url).login()
        cid = _register(s, cab)
        _sql(s, "INSERT INTO subscriptions(clinic_id, plan, tier, valid_until, grace_days, updated_at) VALUES(?,'standard','plus',?,14,'x') ON CONFLICT(clinic_id) DO "
                "UPDATE SET plan='standard', tier='plus', valid_until=excluded.valid_until", cid, _z(_now() + 10 * DAY))
        res.check("дверь остатка закрыта", cab.post("/cont/telefon/nota", ce="plus:5", terms="1").status, 404)
        res.check("с опцией ноту не выставить", (_msg(cab.post("/cont/nota", months="1", tier="plus", terms="1", copie="5")),
                                                _msg(cab.post("/cont/nota-comuna", terms="1", **{f"t_{cid}": "plus", f"m_{cid}": "1", f"p_{cid}": "5"}))), ("opt_nu", "opt_nu"))
        res.check("без неё — как всегда", (_msg(cab.post("/cont/nota", months="1", tier="plus", terms="1")), _open(s, cid, "license")[1:3]), ("note_created", (PLUS, 0)))
        words = ("acces de pe telefon", "name='copie'", "Copia pe server")
        pages = {"кабинет": cab.get("/cont").body, "общая нота": cab.get("/cont/nota-comuna").body, "письмо": _letters(s)[-1][2]}
        res.check("ни слова", {k: [w for w in words if w.lower() in v.lower()] for k, v in pages.items()}, dict.fromkeys(pages, []))
        res.check("в карточке админки — только поле ноты", _text(admin.get(f"/admin/clinics/{cid}").body).count("Доступ с телефона"), 1)


# ---------- весь путь ----------


class _Post:
    def __init__(self):
        self.letters = []

    def __call__(self, to, subject, body, **kw):
        self.letters.append((to, subject, body))
        return "outbox"


def suite_drum(res: Result) -> None:
    """Остаток → продление → уход → письмо → стёрто: опция ровно до оплаченного дня."""
    with base(), on(), _acord(), _sign():
        post = _Post()

        def zi():
            rep = jobs.Report()
            jobs.copii_pass(rep, datetime.now(timezone.utc), post, "daily")
            return rep
        with db.connect(immediate=True) as con:
            _clinica(con, days=60)
            _bani(con, _rest(con, 5)[0]["reference"], BANK)
            _copia(con)
            optiune.pornita(con, "c1", datetime.now(timezone.utc))
            _trece(con, 50)
            row = con.execute(jobs._SUBS).fetchone()
            p = jobs.open_payment(con, row)
            res.check("через 50 дней нота продления — с опцией", (p["amount"], p["copie"]), (PLUS + P5, 5))
            _bani(con, p["reference"], CARD)
            end = (db.parse_ts(_s(con)["valid_until"]) - _now()).days
            _trece(con, end - 5)
            _bani(con, _nota(con, 0)[0]["reference"], BANK)
            res.check("ушла в продлении: до конца оплаченного работает", (_la(con, 0, 4), _st(con)), ([5, 5], "platita"))
            _trece(con, 6)
            res.check("срок опции вышел, абонемент идёт: льгота", (_st(con), _st(con, 12), _la(con, 0)), ("gratie", "gratie", [0]))
            _trece(con, 14)
            res.check("льгота прошла — закрыта, копия лежит", (_st(con), con.execute("SELECT loc<>'' FROM copii").fetchone()[0]), ("suspendata", 1))
        zi()
        res.check("письма рано нет", post.letters, [])
        with db.connect(immediate=True) as con:
            _trece(con, 23)
        zi()
        res.check("письмо о дне стирания", [x[0] for x in post.letters], ["c1@exemplu.test"])
        with db.connect(immediate=True) as con:
            res.check("до стирания копия цела", con.execute("SELECT loc<>'' FROM copii").fetchone()[0], 1)
            _trece(con, 8)
        rep = zi()
        with db.connect() as con:
            res.check("и стёрта", (rep.optiune, con.execute("SELECT loc FROM copii WHERE loc<>''").fetchone(), _st(con)), (1, None, "stearsa"))


SUITES = [
    ("Деньги опции: пять цен, сумма продления, цена остатка перебором", suite_pret),
    ("Деньги опции: tools check называет ступень без цены", suite_tools),
    ("Деньги опции: нота продления по состояниям клиники", suite_prelungire),
    ("Деньги опции: пробный с телефонами выбирает сам", suite_proba),
    ("Деньги опции: шесть случаев смены ступени и пакета", suite_trepte),
    ("Деньги опции: нота остатка — одна, неделя, свой день", suite_nota_rest),
    ("Деньги опции: открыты и остаток, и продление", suite_ambele),
    ("Деньги опции: поздние и двойные деньги, отзыв, снятие", suite_bani),
    ("Деньги опции: обрыв посередине оплаты", suite_atomic),
    ("Деньги опции: письма и cont de plată, без опции — прежние", suite_texte),
    ("Деньги опции: кабинет и админка по сети", suite_cabinet),
    ("Деньги опции: страница оплаты и карта", suite_plata),
    ("Деньги опции: что видит банк", suite_banca),
    ("Деньги опции: проба на 1 лей при закрытом разделе", suite_un_leu),
    ("Деньги опции: нота без приложения", suite_fara_acord),
    ("Деньги опции: кабинет из кнопки программы", suite_buton),
    ("Деньги опции: раздел закрыт", suite_inchis),
    ("Деньги опции: весь путь от остатка до стирания", suite_drum),
]
