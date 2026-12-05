"""«Scoate» в карточке «Cine are acces la cont» (`account.unlink`, POST /cont/acces/{aid}/scoate): кого можно убрать,
из каких клиник, что уходит вместе с записью, кому уведомление и письма, что говорит кабинет после.

Через сервер облака, как люди: вход кодом на e-mail; кабинет Zambet с филиалом Botanica; клиника Alta — чужой кабинет,
где у бухгалтера свой вход. Связи входов с клиниками кладутся прямо в базу (код на ящик клиники держит test_branches).
"""
import json
import re
import sys

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import db as cdb  # noqa: E402
from app import account, push, views  # noqa: E402
from test_branches import BRANCH, DIRECTOR, MAIN, _add, _enter, _letters, _register, _sql  # noqa: E402
from test_pwa import ENV, OTHER, OTHER_MAIL, _aid  # noqa: E402

RECEPTIE = "receptie@zambet.md"     # вход в обе клиники кабинета Zambet, других нет
CONTABIL = "contabil@birou.md"      # бухгалтер: обе клиники Zambet и клиника Alta из чужого кабинета
BOTANICA = BRANCH["email"]          # вход с почтой филиала; в главную клинику его пустили отдельно


def _link(s: Server, mail: str, cid: str) -> None:
    _sql(s, "INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES(?,?,?)",
         _aid(s, mail), cid, "2026-11-12T08:00:00Z")


def _sub(s: Server, mail: str, sid: str) -> None:
    now = cdb.now_iso()
    _sql(s, "INSERT INTO push_subs(id, account_id, endpoint, p256dh, auth, events, created_at, seen_at) "
            "VALUES(?,?,?,?,?,?,?,?)", sid, _aid(s, mail), f"https://fcm.googleapis.com/fcm/send/{sid}", "p", "a",
         push.DEFAULT, now, now)


def _card(page: str) -> str:
    m = re.search(r"data-pane='licenta'>(.*?)</section>", page, re.S)
    lic = m.group(1) if m else ""
    return lic[lic.find("Cine are acces la cont"):] if "Cine are acces la cont" in lic else ""


def _rows(page: str) -> list:
    """Строки карточки: (почта, бирки, адрес формы «Scoate» или '')."""
    out = []
    for li in re.findall(r"<li>(.*?)</li>", _card(page), re.S):
        mail = re.search(r"<div class='nm'>([^<]+)", li)
        form = re.search(r"<form method='post' action='([^']+)' data-acc='([^']+)'>", li)
        out.append(((mail.group(1).strip() if mail else ""), re.findall(r"<span class='tag \w+'>([^<]+)</span>", li),
                    form.group(1) if form else ""))
    return out


def _banner(page: str) -> tuple[str, str]:
    m = re.search(r"<div class='banner (ok|err)'>([^<]*)</div>", page)
    return (m.group(1), m.group(2)) if m else ("", "")


def _pushed(s: Server) -> dict:
    """Уведомления «Scoate», как их увидит телефон: подписка → [(заголовок, текст, переход)]; строка, склеенная
    в соседнюю (`push.Many`), отдельно не показывается."""
    out: dict = {}
    for sub, payload in _sql(s, "SELECT sub_id, payload FROM push_out WHERE kind='unlink' "
                                "AND coalesce(result, '') NOT LIKE 'merged %' ORDER BY id"):
        n = json.loads(payload)["notification"]
        out.setdefault(sub, []).append((n["title"], n["body"], n["navigate"]))
    return out


def _state(s: Server) -> tuple:
    """Всё, что «Scoate» меняет: связи, записи, строки журнала, уведомления, письма."""
    return (_sql(s, "SELECT count(*) FROM account_clinics")[0][0], _sql(s, "SELECT count(*) FROM accounts")[0][0],
            _sql(s, "SELECT count(*) FROM audit WHERE what='account_unlink'")[0][0], _pushed(s), len(_letters(s)))


def _msg(r) -> str:
    m = re.search(r"[?&]msg=([a-z_]+)", r.location or "")
    return m.group(1) if m else f"{r.status} {r.location}"


def suite_unlink(res: Result) -> None:
    """Правила «Scoate»: себя и почту клиники не убрать; вход уходит из всех клиник кабинета и только из них; запись
    без клиник удаляется с сессиями и подписками; уведомление — остальным входам, не убравшему и не убранному; письма
    клиникам (общий ящик — одно) и убранному; журнал; баннер называет почту только тому, кто убрал."""
    with Server(env=ENV) as s:
        pc = _enter(s, DIRECTOR)
        cid = _register(s, pc)
        _add(pc, cid)
        oc = _enter(s, OTHER_MAIL)
        oc.post("/cont/inregistrare", **OTHER)
        bid = (_sql(s, "SELECT id FROM clinics WHERE name=?", BRANCH["name"]) or [("",)])[0][0]
        oid = (_sql(s, "SELECT id FROM clinics WHERE name=?", OTHER["name"]) or [("",)])[0][0]
        rec, acct = _enter(s, RECEPTIE), _enter(s, CONTABIL)
        _enter(s, BOTANICA)
        for mail, c in ((RECEPTIE, cid), (RECEPTIE, bid), (CONTABIL, cid), (CONTABIL, bid), (CONTABIL, oid),
                        (BOTANICA, cid)):
            _link(s, mail, c)
        for mail, sid in ((DIRECTOR, "s_dir"), (RECEPTIE, "s_rec"), (CONTABIL, "s_acct"), (OTHER_MAIL, "s_alta"),
                          (BOTANICA, "s_bot")):
            _sub(s, mail, sid)
        a_dir, a_rec, a_acct, a_bot, a_alta = (_aid(s, m) for m in (DIRECTOR, RECEPTIE, CONTABIL, BOTANICA, OTHER_MAIL))
        res.check("исходники нашлись: кабинет Zambet с филиалом, клиника Alta, пять входов с подписками; почта филиала "
                  "вошла в свой филиал сама (вход по ящику)",
                  (bool(cid and bid and oid), _sql(s, "SELECT count(*) FROM push_subs")[0][0],
                   _sql(s, "SELECT email FROM clinics WHERE id=?", cid)[0][0],
                   sorted(_sql(s, "SELECT clinic_id FROM account_clinics WHERE account_id=?", a_bot))),
                  (True, 5, DIRECTOR, sorted([(bid,), (cid,)])))
        acct.get(f"/cont?c={cid}")                  # открытая клиника бухгалтера — Zambet

        page = pc.get(f"/cont?c={cid}").body
        res.check("карточка директора: у чужих входов «Scoate» с клиникой в адресе; своя строка и почта клиники — "
                  "бирки без кнопки", _rows(page),
                  [(BOTANICA, [views.PWA_T["access_mailbox"]], ""),
                   (CONTABIL, [], f"/cont/acces/{a_acct}/scoate?c={cid}"),
                   (RECEPTIE, [], f"/cont/acces/{a_rec}/scoate?c={cid}"),
                   (DIRECTOR, [views.PWA_T["access_me"], views.PWA_T["access_mailbox"]], "")])
        dlg = re.search(r"<div class='pwa-dlg' id='dlg-acc' hidden data-q='([^']+)'>.*?data-dlg-yes>([^<]+)<", page)
        res.check("подтверждение «Scoate»: вопрос из PWA_T и кнопка; низ карточки — новые слова",
                  ((dlg.group(1), dlg.group(2)) if dlg else None, views.PWA_T["access_foot"] in _card(page)),
                  ((views.esc(views.PWA_T["access_dlg"]), views.PWA_T["access_btn"]), True))
        res.check("карточка у приёмной: «dvs.» у себя, почта клиники у директора и почта филиала — тоже, «Scoate» у "
                  "бухгалтера", [(m, t, bool(f)) for m, t, f in _rows(rec.get(f"/cont?c={cid}").body)],
                  [(BOTANICA, [views.PWA_T["access_mailbox"]], False), (CONTABIL, [], True),
                   (RECEPTIE, [views.PWA_T["access_me"]], False),
                   (DIRECTOR, [views.PWA_T["access_mailbox"]], False)])
        res.check("карточка филиала: почта филиала — бирка «e-mailul clinicii» без кнопки",
                  [(m, t) for m, t, f in _rows(pc.get(f"/cont?c={bid}").body) if m == BOTANICA],
                  [(BOTANICA, [views.PWA_T["access_mailbox"]])])

        before = _state(s)
        res.check("себя не убрать: отказ словами «Ieșire», ничего не тронуто",
                  (_msg(rec.post(f"/cont/acces/{a_rec}/scoate?c={cid}")), _state(s)), ("access_self", before))
        r = rec.post(f"/cont/acces/{a_dir}/scoate?c={cid}")
        res.check("почту клиники не убрать: отказ, ничего не тронуто", (_msg(r), _state(s)), ("access_mailbox", before))
        res.check("почту филиала не убрать и из кабинета главной: отказ",
                  (_msg(pc.post(f"/cont/acces/{a_bot}/scoate?c={cid}")), _state(s)), ("access_mailbox", before))
        res.check("отказ говорит словами CONT_MSG",
                  _banner(rec.get(r.location).body), ("err", views.esc(views.CONT_MSG["access_mailbox"])))
        res.check("вход чужого кабинета и неизвестный — 404; через клинику, где у убирающего входа нет, — отказ формы",
                  ([pc.post(f"/cont/acces/{a}/scoate?c={cid}").status for a in (a_alta, "a_nimeni")],
                   _msg(pc.post(f"/cont/acces/{a_acct}/scoate?c={oid}")), _state(s)), ([404, 404], "pick_clinic", before))
        res.check("чужой Origin — 403; без входа — на вход; ничего не тронуто",
                  (pc.post(f"/cont/acces/{a_rec}/scoate?c={cid}", headers={"Origin": "https://evil.example"}).status,
                   Client(s.url).post(f"/cont/acces/{a_rec}/scoate?c={cid}").location, _state(s)),
                  (403, "/cont/login", before))

        letters = len(_letters(s))
        r = pc.post(f"/cont/acces/{a_acct}/scoate?c={cid}")
        res.check("«Scoate» бухгалтера: 303 в кабинет той же клиники, к карточке",
                  (r.status, r.location), (303, f"/cont?c={cid}&msg=access_removed&scos={a_acct}#licenta"))
        res.check("бухгалтер убран из обеих клиник кабинета, клиника Alta осталась, запись жива; открытая — Alta",
                  (sorted(x[0] for x in _sql(s, "SELECT clinic_id FROM account_clinics WHERE account_id=?", a_acct)),
                   _sql(s, "SELECT clinic_id FROM accounts WHERE id=?", a_acct)),
                  ([oid], [(oid,)]))
        res.check("журнал: account_unlink в каждой клинике — кто убрал и кого",
                  sorted(_sql(s, "SELECT clinic_id, who, detail FROM audit WHERE what='account_unlink'")),
                  sorted([(cid, DIRECTOR, f"{CONTABIL} ({a_acct})"), (bid, DIRECTOR, f"{CONTABIL} ({a_acct})")]))
        got = _pushed(s)
        res.check("уведомление — остальным входам: приёмной одно на обе клиники, филиалу одно; убравшему, убранному "
                  "и чужой клинике — нет",
                  {k: [x[:2] for x in v] for k, v in got.items()},
                  {"s_rec": [push.text("unlink_n", n=2)], "s_bot": [push.text("unlink_n", n=2)]})
        res.ok("в уведомлении нет почты; ведёт к карточке («licenta»)",
               all("@" not in t + b and n.endswith("#licenta") for v in got.values() for t, b, n in v), repr(got))
        new = _letters(s)[letters:]
        by = {to: (subj, body) for to, subj, body, _ in new}
        res.check("письма: ящику главной, ящику филиала и убранному — по одному",
                  sorted(to for to, *_ in new), sorted([DIRECTOR, BOTANICA, CONTABIL]))
        clinic = by.get(DIRECTOR, ("", ""))
        res.ok("письмо клинике называет, кто убрал, кого и откуда",
               clinic[0] == f"DentPilot: acces retras la contul clinicii {MAIN['name']}"
               and f"{DIRECTOR} a scos adresa {CONTABIL} din contul clinicii {MAIN['name']}" in clinic[1], repr(clinic))
        person = by.get(CONTABIL, ("", ""))
        res.ok("письмо убранному — обе клиники, кто убрал; про Alta ни слова",
               f"{DIRECTOR} v-a scos din contul clinicilor {MAIN['name']} și {BRANCH['name']}" in person[1]
               and OTHER["name"] not in person[0] + person[1], repr(person))

        page = pc.get(r.location.split("#")[0]).body
        res.check("после возврата: баннер называет убранную почту, в карточке её нет",
                  (_banner(page), [m for m, _, _ in _rows(page)]),
                  (("ok", views.PWA_T["access_done"].format(CONTABIL)), [BOTANICA, RECEPTIE, DIRECTOR]))
        res.check("чужой scos — общие слова, без почты",
                  _banner(pc.get(f"/cont?c={cid}&msg=access_removed&scos={a_rec}").body),
                  ("ok", views.CONT_MSG["access_removed"]))
        res.check("другой вход по тому же адресу — общие слова, без почты",
                  _banner(rec.get(f"/cont?c={cid}&msg=access_removed&scos={a_acct}").body),
                  ("ok", views.CONT_MSG["access_removed"]))
        res.check("сессия бухгалтера в кабинет Zambet не пускает, Alta открыта",
                  (acct.get(f"/cont?c={cid}").location, MAIN["name"] in acct.get("/cont").body,
                   OTHER["name"] in acct.get("/cont").body), ("/cont", False, True))

        sessions = _sql(s, "SELECT count(*) FROM cont_sessions WHERE account_id=?", a_rec)[0][0]
        r = pc.post(f"/cont/acces/{a_rec}/scoate?c={cid}")
        res.check("приёмная без клиник: записи, её сессий и подписки больше нет",
                  (sessions > 0, _sql(s, "SELECT count(*) FROM accounts WHERE id=?", a_rec)[0][0],
                   _sql(s, "SELECT count(*) FROM cont_sessions WHERE account_id=?", a_rec)[0][0],
                   _sql(s, "SELECT count(*) FROM push_subs WHERE account_id=?", a_rec)[0][0]), (True, 0, 0, 0))
        res.check("её кука больше не пускает", rec.get("/cont").location, "/cont/login")
        res.check("убранный раньше бухгалтер уведомления кабинета Zambet больше не получает; филиал — второе",
                  {k: len(v) for k, v in _pushed(s).items()}, {"s_bot": 2})
        res.check("баннер называет почту и удалённой записи (из журнала)",
                  _banner(pc.get(r.location.split("#")[0]).body),
                  ("ok", views.PWA_T["access_done"].format(RECEPTIE)))


def suite_letters(res: Result) -> None:
    """Письма «Scoate» без сервера: общий ящик двух клиник (сравнение `trial.canonical`) — одно письмо на обе, клиника
    без ящика — без письма; убранному — одно, со всеми клиниками."""
    clinics = [{"id": "c1", "name": "Zâmbet Centru", "email": "office@zambet.md"},
               {"id": "c2", "name": "Zâmbet Botanica", "email": "Office@Zambet.md"},
               {"id": "c3", "name": "Zâmbet Ciocana", "email": ""},
               {"id": "c4", "name": "Zâmbet Buiucani", "email": "buiucani@zambet.md"}]
    out = account.unlink_letters(account.Unlinked("a_x", "ana@birou.md", clinics, False), "director@zambet.md")
    res.check("исходники нашлись: письма собраны, ни одно не «плательщику»",
              (len(out) > 0, [paid for paid, _ in out if paid]), (True, []))
    res.check("общий ящик — одно письмо на обе клиники; без ящика — ничего; убранному — одно",
              sorted((x.to, x.subject) for _, x in out),
              sorted([("buiucani@zambet.md", "DentPilot: acces retras la contul clinicii Zâmbet Buiucani"),
                      ("office@zambet.md", "DentPilot: acces retras la contul clinicilor Zâmbet Centru și Zâmbet Botanica"),
                      ("ana@birou.md", "DentPilot: accesul la contul clinicilor Zâmbet Centru, Zâmbet Botanica, "
                                       "Zâmbet Ciocana și Zâmbet Buiucani")]))


SUITES = [
    ("Кабинет «Scoate»: себя и почту клиники нельзя; весь кабинет и только он; запись без клиник — с сессиями и "
     "подписками; уведомления, письма, журнал, баннер", suite_unlink),
    ("Кабинет «Scoate»: письма — общий ящик клиник одним письмом, убранному одно", suite_letters),
]
