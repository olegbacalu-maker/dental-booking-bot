"""Маршруты облака: снимок (метод, путь, имя) — роутер, не подключённый в main.py, теряет адреса молча."""
import ast
import copy
import re
import sys

from starlette.routing import compile_path

from harness import CLOUD, Result

SNAPSHOT = [
    ("GET", "/openapi.json", "openapi"),
    ("HEAD", "/openapi.json", "openapi"),
    ("GET", "/health", "health"),
    ("GET", "/robots.txt", "robots_txt"),
    ("GET", "/app", "app_home"),
    ("GET", "/app/clinici", "clinics"),
    ("GET", "/app/mea", "mea"),
    ("GET", "/app/mea.css", "static"),
    ("GET", "/app/mea.js", "static"),
    ("GET", "/c/{code}", "clinic"),
    ("GET", "/v1/catalog", "feed"),
    ("POST", "/app/api/scan", "scan"),
    ("GET", "/app/pacient.css", "static"),
    ("GET", "/app/pacient.js", "static"),
    ("GET", "/v1/license", "license_renew"),
    ("GET", "/v1/update", "update_api"),
    ("POST", "/v1/pay-link", "pay_link_api"),
    ("POST", "/v1/cont-link", "cont_link_api"),
    ("GET", "/v1/sms/account", "sms_account"),
    ("POST", "/v1/sms/send", "sms_send"),
    ("POST", "/v1/sms/status", "sms_status"),
    ("POST", "/v1/sms/sender", "sms_sender"),
    ("POST", "/v1/sms/order", "sms_order"),
    ("POST", "/v1/smsmd/dlr/{secret}", "smsmd_dlr"),
    ("GET", "/plata/{pid}", "pay_link_page"),
    ("POST", "/plata/{pid}", "pay_link_submit"),
    ("GET", "/", "root"),
    ("GET", "/admin/login", "login_page"),
    ("POST", "/admin/login", "login"),
    ("POST", "/admin/logout", "logout"),
    ("GET", "/admin", "clinics"),
    ("GET", "/proba", "trial_form"),
    ("POST", "/proba", "trial_submit"),
    ("POST", "/v1/trial", "trial_api"),
    ("POST", "/v1/verify", "trial_verify"),
    ("POST", "/v1/email/code", "email_code_api"),
    ("POST", "/v1/email/change", "email_change_api"),
    ("POST", "/v1/email/confirm", "email_confirm_api"),
    ("GET", "/confirma/{key}", "email_confirm_page"),
    ("POST", "/confirma/{key}", "email_confirm_submit"),
    ("POST", "/admin/clinics/{cid}/decline", "trial_decline"),
    ("POST", "/admin/clinics", "clinic_new"),
    ("GET", "/admin/clinics/{cid}", "clinic_card"),
    ("POST", "/admin/clinics/{cid}/sibling", "clinic_sibling"),
    ("GET", "/admin/fleet", "fleet_page"),
    ("GET", "/admin/api/fleet", "fleet_api"),
    ("GET", "/admin/sms", "sms_admin"),
    ("GET", "/admin/api/sms", "sms_api"),
    ("GET", "/admin/sms/export.xlsx", "sms_export"),
    ("POST", "/admin/sms/sync", "sms_sync"),
    ("POST", "/admin/sms/test", "sms_test"),
    ("POST", "/admin/sms/offer", "sms_offer_stop"),
    ("POST", "/admin/clinics/{cid}/sms", "clinic_sms_action"),
    ("GET", "/admin/clinics/{cid}/sms/cerere.pdf", "clinic_sms_paper"),
    ("GET", "/admin/clinics/{cid}/documente/{rid}.pdf", "clinic_document_file"),
    ("POST", "/admin/jobs/daily", "daily_job"),
    ("GET", "/admin/audit", "audit_log"),
    ("GET", "/admin/payments", "payments_pending"),
    ("POST", "/admin/clinics/{cid}/payments", "payment_new"),
    ("POST", "/admin/payments/{pid}/check", "payment_check"),
    ("POST", "/admin/payments/{pid}/link", "payment_link"),
    ("POST", "/v1/maib/callback", "maib_callback"),
    ("GET", "/pay/semne/{key}", "pay_mark"),
    ("GET", "/pay/ok", "pay_ok"),
    ("GET", "/pay/fail", "pay_fail"),
    ("GET", "/admin/payments/{pid}/cont.pdf", "payment_receipt"),
    ("POST", "/admin/payments/{pid}/confirm", "payment_confirm"),
    ("POST", "/admin/payments/{pid}/repeat", "payment_repeat"),
    ("POST", "/admin/payments/{pid}/inapoi", "payment_returned"),
    ("POST", "/admin/payments/{pid}/mail", "payment_mail"),
    ("POST", "/admin/payments/{pid}/reject", "payment_reject"),
    ("POST", "/admin/clinics/{cid}/edit", "clinic_edit"),
    ("POST", "/admin/clinics/{cid}/card", "clinic_catalog"),
    ("POST", "/admin/clinics/{cid}/issue", "clinic_issue"),
    ("POST", "/admin/clinics/{cid}/revoke", "clinic_revoke"),
    ("POST", "/admin/clinics/{cid}/archive", "clinic_archive"),
    ("POST", "/admin/clinics/{cid}/unarchive", "clinic_unarchive"),
    ("POST", "/admin/clinics/{cid}/delete", "clinic_delete"),
    ("POST", "/admin/clinics/{cid}/restore", "clinic_restore"),
    ("POST", "/admin/clinics/{cid}/renounce", "clinic_renounce"),
    ("POST", "/admin/clinics/{cid}/renounce/undo", "clinic_renounce_undo"),
    ("POST", "/admin/clinics/{cid}/tier", "clinic_tier"),
    ("POST", "/admin/clinics/{cid}/copie", "clinic_copie"),
    ("GET", "/admin/clinics/{cid}/issues/{seq}/license.json", "issue_file"),
    ("POST", "/admin/clinics/{cid}/email", "clinic_email"),
    ("POST", "/admin/accounts/{aid}/detach", "account_detach"),
    ("GET", "/cont", "cont_home"),
    ("GET", "/cont/intra/{lid}", "cont_from_program_page"),
    ("POST", "/cont/intra/{lid}", "cont_from_program"),
    ("GET", "/cont/login", "cont_login"),
    ("POST", "/cont/login/email", "cont_login_email"),
    ("POST", "/cont/login/cod", "cont_login_code"),
    ("GET", "/auth/google", "google_start"),
    ("GET", "/auth/google/callback", "google_callback"),
    ("POST", "/cont/iesire", "cont_logout"),
    # кабинет на телефоне (pwa.py): без входа — манифест, sw.js, значки, «нет сети»
    ("GET", "/manifest.webmanifest", "app_manifest"),
    ("GET", "/sw.js", "app_sw"),
    ("GET", "/aplicatie/icon-{key}.png", "app_icon"),
    ("GET", "/aplicatie/fara-internet", "app_offline"),
    ("POST", "/cont/telefon/aplicatie", "cont_phone_app"),
    ("POST", "/cont/telefon/acord", "cont_copie_acord"),
    ("POST", "/cont/telefon/nota", "cont_copie_note"),
    ("POST", "/cont/telefon/{key}/deconecteaza", "cont_phone_off"),
    ("POST", "/cont/telefon/push", "cont_push_subscribe"),
    ("POST", "/cont/telefon/push/sterge", "cont_push_stop"),
    ("POST", "/cont/telefon/notificari", "cont_push_choose"),
    ("POST", "/cont/telefon/test", "cont_push_test"),
    ("POST", "/cont/acces/{aid}/scoate", "cont_access_remove"),
    ("GET", "/cont/inregistrare", "cont_register"),
    ("POST", "/cont/inregistrare", "cont_register_submit"),
    ("POST", "/cont/inregistrare/cod", "cont_register_code"),
    ("GET", "/cont/bun-venit", "cont_welcome"),
    ("POST", "/cont/date", "cont_edit"),
    ("POST", "/cont/fisa", "cont_card"),
    ("GET", "/cont/qr.pdf", "cont_qr_pdf"),
    ("GET", "/cont/qr.png", "cont_qr_png"),
    ("POST", "/cont/nota", "cont_note"),
    ("GET", "/cont/plati/{number}.pdf", "cont_receipt"),
    ("POST", "/cont/sms/nota", "cont_sms_note"),
    ("POST", "/cont/sms/nume", "cont_sms_name"),
    ("POST", "/cont/sms/cerere.pdf", "cont_sms_form"),
    ("POST", "/cont/sms/cerere", "cont_sms_upload"),
    ("GET", "/cont/sms/ghid", "cont_sms_guide"),
    ("GET", "/cont/sms/ghid/cadru/{key}", "cont_sms_guide_frame"),
    ("GET", "/cont/documente", "cont_documents"),
    ("GET", "/cont/documente/{doc}.pdf", "cont_document_pdf"),
    ("GET", "/cont/modele/{key}", "cont_model"),
    ("GET", "/cont/documente/{rid}/clinica.pdf", "cont_document_mine"),
    ("POST", "/cont/documente/incarca", "cont_document_upload"),
    ("GET", "/cont/clinica-noua", "cont_add_form"),
    ("POST", "/cont/clinica-noua", "cont_add_submit"),
    ("POST", "/cont/cod", "cont_code_new"),
    ("GET", "/cont/nota-comuna", "cont_group"),
    ("POST", "/cont/nota-comuna", "cont_group_submit"),
    ("POST", "/cont/nota-comuna/anuleaza", "cont_group_cancel"),
    ("GET", "/descarca", "descarca"),
    ("POST", "/v1/terms/accept", "terms_accept_api"),
    ("GET", "/cont/acceptari", "cont_terms_list"),
    ("GET", "/cont/acceptari/{aid}", "cont_terms_act"),
    # Premium: ответ пациента ссылкой из SMS (plink.py, plink_page.py)
    ("POST", "/v1/app/key", "app_key"),
    ("POST", "/v1/app/take", "app_take"),
    ("POST", "/v1/app/answer", "app_answer"),
    ("POST", "/v1/app/block", "app_block"),
    ("GET", "/app/cerere/{code}", "cerere"),
    ("GET", "/app/vizita/{code}", "visit_page"),
    ("GET", "/app/vizite.css", "visit_static"),
    ("GET", "/app/vizite.js", "visit_static"),
    ("POST", "/app/vizita/{code}", "visit_answer"),
    ("POST", "/app/api/vizite", "visit_list"),
    ("POST", "/app/api/vizite/tine", "visit_keep"),
    ("POST", "/app/api/vizite/renunta", "visit_drop"),
    ("POST", "/app/api/cerere", "cerere_send"),
    ("GET", "/app/api/cerere/{id}", "cerere_state"),
    # брони: телефон клиники (routes_telefon.py) и программа
    ("POST", "/v1/app/again", "app_again"),
    ("POST", "/v1/app/porunci/sterge", "app_porunci_sterge"),
    ("POST", "/v1/app/link/new", "app_link_new"),
    ("POST", "/v1/app/link/step", "app_link_step"),
    ("POST", "/v1/app/link/end", "app_link_end"),
    ("GET", "/v1/app/link/{lid}", "app_link_look"),
    ("POST", "/v1/app/phone/off", "app_phone_off"),
    ("POST", "/app/api/link/start", "tel_link_start"),
    ("POST", "/app/api/link/key", "tel_link_key"),
    ("POST", "/app/api/link/open", "tel_link_open"),
    ("POST", "/app/api/link/yes", "tel_link_yes"),
    ("GET", "/app/api/link/{lid}", "tel_link_wait"),
    ("POST", "/app/api/porunci", "tel_porunca"),
    ("POST", "/app/api/porunci/stare", "tel_porunci_stare"),
    ("POST", "/app/api/porunci/seen", "tel_porunca_seen"),
    ("POST", "/app/api/phone/push", "tel_push"),
    ("POST", "/app/api/phone/push/off", "tel_push_off"),
    ("POST", "/app/api/phone/off", "tel_off"),
    # копия для телефонов (routes_copie.py)
    ("POST", "/v1/app/copy/put", "copy_put"),
    ("POST", "/v1/app/copy/list", "copy_list"),
    ("POST", "/v1/app/copy/stare", "copy_stare"),
    ("GET", "/app/api/copy/cur", "copy_cur"),
    ("POST", "/app/api/copy/get", "copy_get"),
    # люди с телефоном: список программы, половины PIN, связка ключей
    ("POST", "/v1/app/people", "app_people"),
    ("POST", "/app/api/half/set", "tel_half_set"),
    ("POST", "/app/api/half/open", "tel_half_open"),
    ("POST", "/app/api/half/drop", "tel_half_drop"),
    ("GET", "/app/api/chei", "tel_chei"),
    ("GET", "/app/cerere.css", "static"),
    ("GET", "/app/cerere.js", "static"),
    ("GET", "/app/seal.js", "static"),
    ("GET", "/app/zi", "tel_home"),
    ("GET", "/app/leaga", "tel_home"),
    ("GET", "/app/zi.webmanifest", "tel_manifest"),
    ("GET", "/app/sw-zi.js", "tel_sw"),
    ("GET", "/app/store.js", "tel_file"),
    ("GET", "/app/porunci.js", "tel_file"),
    ("GET", "/app/liber.js", "tel_file"),
    ("GET", "/app/luna.js", "tel_file"),
    ("GET", "/app/tel.css", "tel_file"),
    ("GET", "/app/zi.css", "tel_file"),
    ("GET", "/app/fisa.css", "tel_file"),
    ("GET", "/app/scrie.css", "tel_file"),
    ("GET", "/app/cer.css", "tel_file"),
    ("GET", "/app/tel.js", "tel_file"),
    ("GET", "/app/tel-ui.js", "tel_file"),
    ("GET", "/app/inel.js", "tel_file"),
    ("GET", "/app/cards.js", "tel_file"),
    ("GET", "/app/cauta.js", "tel_file"),
    ("GET", "/app/leaga.js", "tel_file"),
    ("GET", "/app/pin.js", "tel_file"),
    ("GET", "/app/amprenta.js", "tel_file"),
    ("GET", "/app/zi.js", "tel_file"),
    ("GET", "/app/fisa.js", "tel_file"),
    ("GET", "/app/scrie.js", "tel_file"),
    ("GET", "/app/cer.js", "tel_file"),
    ("GET", "/app/notif.js", "tel_file"),
    ("POST", "/admin/cereri", "cereri_stop"),
    ("POST", "/v1/link/new", "link_new"),
    ("GET", "/v1/link/inbox", "link_inbox"),
    ("POST", "/v1/link/set", "link_set"),
    ("POST", "/v1/link/close", "link_close"),
    ("POST", "/v1/link/result", "link_result"),
    ("GET", "/r/{code}", "link_page"),
    ("POST", "/r/{code}", "link_answer"),
    ("GET", "/og/confirm.png", "link_og"),
    ("GET", "/og/vizita.png", "visit_og"),
    ("GET", "/app/proba", "proba_page"),
    ("GET", "/app/proba/manifest.webmanifest", "proba_manifest"),
    ("GET", "/app/proba/proba.js", "proba_script"),
]


def _app():
    sys.path.insert(0, str(CLOUD))
    from app.main import app  # noqa: E402
    return app


def _routes() -> list:
    """Маршруты app, роутеры раскрыты: FastAPI 0.141 кладёт в `app.routes` подключённый роутер
    одним узлом (`_IncludedRouter`), а не копии маршрутов; обход — тот же, что у openapi."""
    from fastapi.routing import iter_route_contexts
    return [r for r in iter_route_contexts(_app().routes) if r.methods]


def _got() -> list:
    return sorted((m, r.path, r.name) for r in _routes() for m in r.methods)


def _sample(path: str) -> str:
    """Конкретный адрес по шаблону: `{x}` → `x1` (`{doc}.pdf` → `x1.pdf`)."""
    return re.sub(r"\{[^}]+\}", "x1", path)


def suite_snapshot(res: Result) -> None:
    """Тот же набор (метод, путь, имя), и ни один адрес не ловят два маршрута одного метода —
    тогда порядок подключения роутеров не меняет, кто ответит."""
    got = _got()
    want = sorted(SNAPSHOT)
    res.ok("исходники нашлись: маршрутов облака больше девяноста", len(got) > 90, repr(len(got)))
    res.check("маршрутов не стало меньше: каждый из снимка на месте", sorted(set(want) - set(got)), [])
    res.check("маршрутов не прибавилось мимо снимка", sorted(set(got) - set(want)), [])
    res.check("пара: снимок без одной строки — сторож видит пропажу",
              sorted(set(want) - set(want[1:])), [want[0]])
    routes = [(r.path, r.methods, compile_path(r.path)[0]) for r in _routes()]
    twice = []
    for path, methods, _ in routes:
        url = _sample(path)
        for m in methods:
            hit = [p for p, ms, rx in routes if m in ms and rx.match(url)]
            if hit != [path]:
                twice.append((m, url, hit))
    res.check("ни один адрес не ловят два маршрута одного метода (порядок роутеров не важен)", twice, [])


# ---------- раскладка: роутеры не знают про main ----------


def _imports_main(tree: ast.Module) -> list[int]:
    """Строки, где модуль пакета `app` импортирует `main` (любой формой)."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in ("main", "app.main") or mod.endswith(".main") \
                    or (mod in ("", "app") and any(a.name == "main" for a in node.names)):
                out.append(node.lineno)
        elif isinstance(node, ast.Import) and any(a.name in ("app.main", "main") for a in node.names):
            out.append(node.lineno)
    return out


def _trees() -> dict[str, ast.Module]:
    return {f.name: ast.parse(f.read_text(encoding="utf-8")) for f in sorted((CLOUD / "app").glob("*.py"))}


def main_importers(trees: dict[str, ast.Module]) -> list[str]:
    return [f"{name}:{line}" for name, tree in trees.items() if name != "main.py" for line in _imports_main(tree)]


def suite_layout(res: Result) -> None:
    """Ни один модуль не импортирует main: main подключает роутеры, обратный импорт замкнул бы круг."""
    trees = _trees()
    res.ok("исходники нашлись: main.py и ещё двадцать модулей", "main.py" in trees and len(trees) > 20,
           sorted(trees))
    res.check("ни один модуль cloud/app не импортирует main", main_importers(trees), [])
    for src in ("from . import main", "from .main import app", "from app import main", "import app.main"):
        bad = {**trees, "views.py": copy.deepcopy(trees["views.py"])}
        bad["views.py"].body.insert(0, ast.parse(src).body[0])
        res.ok(f"пара: «{src}» в модуле — красный", main_importers(bad) == ["views.py:1"], repr(main_importers(bad)))


_VERBS = ("get", "post", "put", "patch", "delete", "api_route")


def layout_faults(trees: dict[str, ast.Module]) -> list[str]:
    """Нарушения раскладки: маршрут в main.py (кроме /health), роутер без `router = APIRouter()`
    или не подключённый в main, роутер, импортирующий другой роутер, web.py, знающий роутеры."""
    out = []
    routers = sorted(n[:-3] for n in trees if n.startswith("routes_"))
    for node in ast.walk(trees["main.py"]):
        for d in getattr(node, "decorator_list", []):
            if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in _VERBS
                    and not (d.args and isinstance(d.args[0], ast.Constant) and d.args[0].value == "/health")):
                out.append(f"main.py:{d.lineno} маршрут {node.name} вне роутера")
    included = {c.args[0].value.id for c in ast.walk(trees["main.py"])
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "include_router"
                and c.args and isinstance(c.args[0], ast.Attribute) and isinstance(c.args[0].value, ast.Name)}
    for r in routers:
        if r not in included:
            out.append(f"{r}.py не подключён в main.py")
        if not any(isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "router" for t in n.targets)
                   for n in trees[f"{r}.py"].body):
            out.append(f"{r}.py без router = APIRouter()")
    for name, tree in trees.items():
        if not (name.startswith("routes_") or name == "web.py"):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                mods = [node.module] if node.module else [a.name for a in node.names]
                bad = [m for m in mods if m.startswith("routes_")]
                if bad:
                    out.append(f"{name}:{node.lineno} импортирует {', '.join(bad)}")
    return out


def suite_routers(res: Result) -> None:
    """main.py — только сборка; каждый роутер подключён; роутеры знают web, не друг друга."""
    trees = _trees()
    routers = sorted(n for n in trees if n.startswith("routes_"))
    res.ok("исходники нашлись: шесть роутеров routes_*.py и web.py", len(routers) >= 6 and "web.py" in trees,
           repr(routers))
    res.check("main.py — только сборка; роутеры подключены и не импортируют друг друга", layout_faults(trees), [])
    bad = {**trees, "main.py": copy.deepcopy(trees["main.py"])}
    bad["main.py"].body.append(ast.parse("@app.get('/x')\ndef x():\n    pass").body[0])
    res.ok("пара: маршрут в main.py — красный", any("маршрут x" in f for f in layout_faults(bad)),
           repr(layout_faults(bad)))
    bad = {**trees, "main.py": copy.deepcopy(trees["main.py"])}
    bad["main.py"].body = [n for n in bad["main.py"].body
                           if "routes_pay.router" not in ast.unparse(n)]
    res.ok("пара: роутер не подключён — красный", "routes_pay.py не подключён в main.py" in layout_faults(bad),
           repr(layout_faults(bad)))
    bad = {**trees, "routes_pay.py": copy.deepcopy(trees["routes_pay.py"])}
    bad["routes_pay.py"].body.insert(0, ast.parse("from . import routes_cont").body[0])
    res.ok("пара: роутер импортирует роутер — красный",
           any(f.startswith("routes_pay.py:1 ") for f in layout_faults(bad)), repr(layout_faults(bad)))
