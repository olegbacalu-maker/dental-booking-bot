"""Баннер кабинета — только своими словами: чужая фраза в `?msg=` молчит, у каждого кода маршрутов слова есть."""
import ast
import importlib
import re
import sys
import urllib.parse

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import payments, sms, views  # noqa: E402
from test_branches import BANK_ENV, DIRECTOR, _enter, _register, _sql  # noqa: E402

ENV = {**BANK_ENV, "DP_TRIAL_MODE": "auto"}
ROUTERS = ("routes_cont", "routes_pay")
PHRASE = "Contul este blocat. Sunati la 000-000-000"
CODE = re.compile(r"[a-z]+(?:_[a-z]+)*")
# каким по счёту аргументом вызов несёт код баннера
CARRIERS = {"_cont_to": 3, "_cont_docs_back": 1, "back": 0, "_push_form": 2, "cont_login_page": 0,
            "cont_email_code_page": 2, "cont_register_page": 1, "cont_code_page": 2, "cont_add_page": 2,
            "cont_activation_page": 6}
# чей ответ маршрут пересылает в баннер не глядя
MAKERS = {"trial": ("clean",), "account": ("clean_edit", "clean_new", "verify", "finish", "unlink"),
          "sms": ("request_sender",), "sms_paper": ("attach",), "contracts": ("attach",),
          "web": ("sms_pack_note", "sms_name_note", "card_go"),
          "routes_cont": ("_cont_paper_save", "_cont_docs_save", "act")}
# ответы этих функций, которые в баннер не идут: вход, 404 и исход ноты
NO_BANNER = {"login", "access_none", payments.CREATED, payments.EXISTS, payments.REPLACED}


def _tree(name: str) -> ast.Module:
    return ast.parse((CLOUD / "app" / f"{name}.py").read_text(encoding="utf-8"))


def _codes(node, mod) -> set[str]:
    """Коды, которыми может стать выражение: литералы и константы модулей; условия и ключи словаря — не они."""
    if isinstance(node, ast.Constant):
        return {node.value} if isinstance(node.value, str) and CODE.fullmatch(node.value) else set()
    if isinstance(node, ast.Name):
        return _codes(ast.Constant(getattr(mod, node.id, None)), mod) if node.id.isupper() else set()
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        owner = getattr(mod, node.value.id, None)
        return _codes(ast.Constant(getattr(owner, node.attr, None)), mod) if node.attr.isupper() else set()
    if isinstance(node, (ast.Compare, ast.Await, ast.Subscript)):
        return set()
    kids = (node.values if isinstance(node, ast.Dict) else (node.body, node.orelse) if isinstance(node, ast.IfExp)
            else ast.iter_child_nodes(node))
    return set().union(*(_codes(k, mod) for k in kids))


def _assigned(tree, mod) -> set[str]:
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(isinstance(x, ast.Name) and x.id in ("code", "said", "why", "done", "msg")
                                             for t in n.targets for x in ast.walk(t)):
            out |= _codes(n.value, mod)
    return out


def _sent() -> set[str]:
    """Коды, которые маршруты кабинета и страницы оплаты шлют в баннер, — из исходников."""
    out = set(sms.CLOSED)
    for name in (*ROUTERS, "main"):
        tree, mod = _tree(name), importlib.import_module(f"app.{name}")
        if name != "main":
            out |= _assigned(tree, mod)
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                out |= set(re.findall(r"[?&]msg=([a-z_]+)", n.value))
            if isinstance(n, ast.JoinedStr):
                for a, b in zip(n.values, n.values[1:]):
                    if isinstance(a, ast.Constant) and a.value.endswith("msg=") and isinstance(b, ast.FormattedValue):
                        out |= _codes(b.value, mod)
            if isinstance(n, ast.Call):
                fn = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                if fn in CARRIERS:
                    out |= set().union(*(_codes(a, mod) for a in n.args[CARRIERS[fn]:CARRIERS[fn] + 1]))
                if fn == "card_go":
                    out |= set().union(*(_codes(k.value, mod) for k in n.keywords))
    for name, funcs in MAKERS.items():
        mod = importlib.import_module(f"app.{name}")
        found = [f for f in ast.walk(_tree(name)) if isinstance(f, ast.FunctionDef) and f.name in funcs]
        assert {f.name for f in found} == set(funcs), f"{name}: {funcs}"
        for f in found:
            out |= _assigned(f, mod) | set().union(*(_codes(d, mod) for d in f.args.defaults))
            out |= set().union(*(_codes(r.value, mod) for r in ast.walk(f) if isinstance(r, ast.Return) and r.value))
    return out - NO_BANNER


def _msg_pages() -> set[str]:
    """Адреса страниц, которые берут `msg` из адреса."""
    out = set()
    for name in ROUTERS:
        mod = importlib.import_module(f"app.{name}")
        out |= {r.path for r in mod.router.routes if "GET" in r.methods
                and "msg" in {p.name for p in r.dependant.query_params}}
    return out


def suite_codes(res: Result) -> None:
    """Без сервера: неизвестный код молчит — значит, у каждого своего кода обязаны быть слова."""
    codes = _sent()
    res.ok("исходники нашлись: литерал, константа модуля, словарь, чужая функция и страница оплаты",
           len(codes) > 70 and {"pick_clinic", "google_denied", "note_replaced", "too_long", "idno_locked", "maib_failed",
                                "cont_program_only", "sms_basic", "push_test_many"} <= codes, repr(sorted(codes)))
    res.check("у каждого кода, который маршруты шлют в баннер, есть слова",
              sorted(c for c in codes if c not in views.CONT_MSG and c not in views.TRIAL_MSG), [])
    res.check("неизвестный код слов не имеет: ни RO, ни RU",
              [views.cont_text(PHRASE, lang) for lang in ("ro", "ru")], ["", ""])


def _banner(body: str) -> str:
    m = re.search(r"<div class='banner[^']*'>(.*?)</div>", body, re.S)
    return m.group(1) if m else ""


def suite_phrase(res: Result) -> None:
    """Ссылка с чужой фразой в `?msg=` не показывает её ни на одной странице; свой код говорит как прежде."""
    with Server(env=ENV) as s:
        anon, c = Client(s.url), _enter(s, DIRECTOR)
        seen = {}

        def look(who: Client, page: str, path: str = "") -> None:
            at = (path or page) + ("&" if "?" in page else "?") + "msg="
            evil, own = (who.get(at + urllib.parse.quote(x)) for x in (PHRASE, "bad_months"))
            seen[page] = (evil.status, PHRASE in evil.body, _banner(evil.body),
                          views.esc(views.CONT_MSG["bad_months"]) == _banner(own.body))
        look(anon, "/cont/login")
        look(anon, "/cont/login?lang=ru")
        look(c, "/cont/inregistrare")
        cid = _register(s, c)
        _sql(s, "INSERT INTO pay_links(id, clinic_id, created_at, expires_at) VALUES(?,?,?,?)",
             "AbC-_123", cid, "2026-01-01T00:00:00Z", "2099-01-01T00:00:00Z")
        for page in ("/cont", "/cont/documente", "/cont/clinica-noua", "/cont/nota-comuna", "/cont/acceptari"):
            look(c, page)
        look(anon, "/plata/{pid}", "/plata/AbC-_123")
        res.check("проверена каждая страница, которая берёт msg из адреса",
                  sorted(_msg_pages() ^ {p.partition("?")[0] for p in seen}), [])
        res.check("чужая фраза в msg не показана, баннера нет",
                  {p: v[:3] for p, v in seen.items() if v[:3] != (200, False, "")}, {})
        res.check("свой код на тех же страницах говорит своими словами", [p for p, v in seen.items() if not v[3]], [])


if __name__ == "__main__":
    from harness import run
    sys.exit(run([("Баннер кабинета: у кодов есть слова", suite_codes), ("Баннер кабинета: чужая фраза", suite_phrase)]))
