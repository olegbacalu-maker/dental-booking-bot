"""Настройки клиники: хаб и страницы раздела, правила записи профиля (зовёт `api.py`), лист, копия."""
from __future__ import annotations

import asyncio
import html
import logging
import os
import pathlib
import re
import shutil
import tempfile
from datetime import datetime

from fastapi import APIRouter, Form, Request
from fastapi.responses import (FileResponse, HTMLResponse, RedirectResponse)
from starlette.background import BackgroundTask

from ... import db
from ... import envfile
from ... import engine as eng
from ... import update as upd
from ...core.auth import (HUB_PERMS, PERM_CLINIC, PERM_SCHEDULE_ALL, PERM_SETTINGS, PERM_SMS,
                          PERM_TEMPLATES, PERM_UPDATE, PERMS, ROLE_DIRECTOR, ROLE_RECEPTIE,
                          ROLE_LABEL, _pin_rec, all_users, can, delete_user, find_user,
                          n_directors, pin_free, pin_len_ok, pin_readiness,
                          local_only, remember_auth_file, request_user, require,
                          save_user)
from ...core.layout import _DOW_ORDER, _ic, react_shell, shell_model, standalone
from ...core import bitlocker, dbkey, demo, theme
from ...core import recall as crecall
from ...core import visit_tpl as vtpl
from ...core import license as lic
from ...core import app_phones, backup_loop, sms_loop
from ...core.storage import _data_dir
from ...core.tarife import WHERE_BOTH
from ...core.visits import SVC_PALETTE
from ...core import backup as bkp
from . import crypt
from . import lan

router = APIRouter()

# id сотрудника: он попадает в подпись куки и в журнал доступа, поэтому только
# безопасные символы — точка в нём разделила бы куку не там, где надо
_UID_RE = re.compile(r"[a-z0-9_-]{2,20}")


_PALETTE_RO = {"green": "verde", "blue": "albastru", "amber": "portocaliu",
               "violet": "violet", "red": "roșu", "teal": "turcoaz"}


# ---------- раздел «Setări»: хаб + страницы-секции ----------


# Навигация раздела — ОДНА на все страницы настроек, и это не совпадение:
# она никуда не ведёт, кроме как вверх. Отсюда и форма в модели (`frame.crumbs`).
_SEC_CRUMBS = [{"href": "/admin/settings", "icon": "chev-l", "label": "Setări"},
               {"href": "/admin", "icon": "home", "label": "Panou"}]


def _sec_react(screen: str, path: str, sub: str, msg: str,
               params: dict | None = None) -> str:
    """Страница-секция настроек на React-оболочке; крошка «Setări › Panou» едет в модели."""
    return react_shell(screen, path,
                       shell_model("set", sub, msg=msg, crumbs=_SEC_CRUMBS),
                       params)


# Группы узла настроек: порядок и подписи — один список, как в «Параметрах» Windows; плитка знает
# группу по адресу. Группа без плиток (нет auth.json — нет «Securitate») не рисуется.
HUB_GROUPS = [("general", "General"), ("programari", "Programări"),
              ("medici", "Medici"), ("date", "Date și rețea"),
              ("securitate", "Securitate"), ("ajutor", "Ajutor")]
HUB_GROUP_OF = {"/admin/settings/system": "general", "/admin/license": "general",
                "/admin/settings/clinic": "general",
                "/admin/settings/theme": "general", "/admin/settings/hours": "programari",
                "/admin/settings/services": "programari",
                "/admin/settings/sms": "programari",
                "/admin/settings/telefoane": "programari",
                "/admin/google": "programari",
                # каталог санитарных регистров 257/e, 502/e, 501/e
                "/admin/settings/registre": "general",
                "/admin/medici": "medici", "/admin/settings/templates": "medici",
                "/admin/settings/lab": "medici",
                "/admin/settings/stoc": "general",
                "/admin/settings/lan": "date", "/admin/settings/crypt": "date",
                "/admin/patients/import": "date",
                "/admin/settings/backup": "date", "/admin/settings/security": "securitate",
                "/admin/settings/faq": "ajutor"}
# Подписи плиток — одним словарём: их читают и хаб, и строка выбора директора
# «Setările clinicii le schimbă», которая перечисляет, что откроется регистратуре.
HUB_LABEL = {"/admin/settings/system": "Stare sistem", "/admin/license": "Licența",
             "/admin/settings/clinic": "Clinica", "/admin/settings/theme": "Aspectul clinicii",
             "/admin/settings/hours": "Program de lucru", "/admin/settings/services": "Servicii",
             "/admin/medici": "Medici", "/admin/settings/templates": "Șabloane",
             "/admin/settings/lab": "Laboratoare", "/admin/settings/stoc": "Stoc",
             "/admin/settings/registre": "Registre sanitare",
             "/admin/settings/lan": "Acces din rețea",
             "/admin/settings/sms": "SMS pentru pacienți", "/admin/google": "Google Calendar",
             "/admin/settings/telefoane": "Telefoane pentru rezervări",
             "/admin/settings/crypt": "Criptarea evidenței",
             "/admin/settings/backup": "Copie de rezervă", "/admin/patients/import": "Import pacienți",
             "/admin/settings/security": "Securitate și utilizatori",
             "/admin/settings/faq": "Întrebări frecvente"}
# Плитки, открытые не правом настроек: остальным хватает `PERM_SETTINGS`.
# Право отсюда обязано стоять в `auth.HUB_PERMS` — иначе владелец плитки не
# войдёт в сам хаб. «Google Calendar» — по праву вкладки: пункта меню до первой
# загрузки нет, и без плитки регистратура, которой подключать можно, не нашла бы вход.
# «Stare sistem» — по праву обновлять: регистратура, которой директор его дал, видит
# на экране только версию и кнопку (`system.data`), остальное ей не отдаётся.
# `PERM_CLINIC` — настройки клиники, которые директор отдаёт регистратуре выбором
# `clinic_by`. Плитки из `HUB_LINKS` — только ссылки на разделы со своим правом (у
# регистратуры оно есть и без выбора): видны вместе с плитками клиники, чтобы хаб не
# выглядел дырявым, но в перечне выбора не называются — их она и так меняет.
HUB_LINKS = frozenset({"/admin/medici", "/admin/patients/import"})
HUB_TILE_PERM = {"/admin/settings/templates": PERM_TEMPLATES,
                 "/admin/google": PERM_SCHEDULE_ALL,
                 "/admin/settings/system": PERM_UPDATE,
                 **dict.fromkeys(("/admin/settings/clinic", "/admin/settings/theme",
                                  "/admin/settings/hours", "/admin/settings/services",
                                  "/admin/medici", "/admin/settings/lab", "/admin/settings/stoc",
                                  "/admin/settings/registre", "/admin/settings/sms",
                                  "/admin/patients/import", "/admin/settings/faq"), PERM_CLINIC)}
if not set(HUB_TILE_PERM.values()) <= set(HUB_PERMS):
    raise RuntimeError("право плитки хаба не открывает сам хаб: добавьте его в auth.HUB_PERMS")
if set(HUB_LABEL) != set(HUB_GROUP_OF):
    raise RuntimeError("у плитки хаба нет подписи или группы: HUB_LABEL и HUB_GROUP_OF расходятся")


# Заголовок выбора директора — один: его рисует экран «Securitate și utilizatori» и
# цитирует справка. Строка под выбором — то, что остаётся директору внутри открытых
# плиток (покупки и согласие автопереноса на экране SMS), и где второй выбор.
CLINIC_BY_TITLE = "Setările clinicii le schimbă"
CLINIC_BY_NOTE = ("Comenzile SMS, SMS-ul de test și mutarea automată la apăsarea pacientului "
                  "rămân la director. Cine actualizează programul se alege în Stare sistem. "
                  "Medicul nu schimbă setările.")


def clinic_grant() -> dict:
    """Что меняет выбор «Setările clinicii le schimbă» — подписями плиток, по таблице
    прав: `opens` — откроется регистратуре, `stays` — останется у директора. Права,
    которые у регистратуры уже есть (шаблоны, Google, ссылки `HUB_LINKS`), не называются."""
    own = PERMS[ROLE_RECEPTIE]
    # раздел телефонов называется, только когда его плитка есть
    off = HUB_LINKS if app_phones.shown() else HUB_LINKS | {"/admin/settings/telefoane"}
    perm = {h: HUB_TILE_PERM.get(h, PERM_SETTINGS) for h in HUB_LABEL if h not in off}
    return {"opens": [HUB_LABEL[h] for h in perm if perm[h] == PERM_CLINIC],
            "stays": [HUB_LABEL[h] for h in perm if perm[h] not in own and perm[h] != PERM_CLINIC]}


def _lic_hint(s) -> list[dict]:
    """Строка плитки «Licența»: срок словами страницы лицензии; льгота и чтение — тоном смысла, как баннер."""
    def d(x) -> str:
        return x.astimezone(eng.TZ).strftime("%d.%m.%Y")
    if s.claim is None:
        return [{"t": "neactivată"}]
    if s.state == lic.st.ACTIVE:
        what = "perioadă de probă" if s.claim.plan == "trial" else "activă"
        return [{"icon": "check", "t": f"{what} până la {d(s.valid_until)}"}]
    if s.state == lic.st.GRACE:
        return [{"icon": "sos", "t": f"expirată · funcționează până la {d(s.grace_until)}",
                 "tone": "amber"}]
    return [{"icon": "ban", "t": "regim de citire — Plătește acum", "tone": "red"}]


def _lic_mail_hint() -> list[dict]:
    """E-mail клиники не подтверждён — напоминание янтарным в строке плитки; ничего не запирает."""
    if not lic.email_unconfirmed():
        return []
    return [{"t": " · "}, {"icon": "sos", "t": "e-mail neconfirmat", "tone": "amber"}]


def _tpl_hint(cfg: dict) -> str:
    """Строка плитки «Șabloane»: сколько услуг с шаблоном консультации и
    сколько шаблонов плана; числа после двоеточия — без склонений."""
    n = sum(1 for s in cfg["services"] if s.get("tpl"))
    m = len(eng.PLAN_TEMPLATES)
    if not n and not m:
        return "niciun șablon încă"
    return f"consultație: {n} · plan de tratament: {m}"


def _lan_available() -> bool:
    """Секция сети — только под лаунчером: слушающий адрес он выбирает по
    dental.env, а без файла (прогон, песочница, демо) переключать нечего."""
    return bool(os.environ.get("DENTART_ENV_FILE"))


def _hub_tiles() -> list[dict]:
    """Плитки хаба: адрес, иконка, тон, подпись и строка состояния КУСКАМИ —
    текст / иконка с текстом (и тоном) / точка цвета. Отдаёт их JSON API;
    состояние считает только сервер."""
    cfg = eng.CONFIG
    # короткое состояние обновления — подробности на странице «Stare sistem»
    if upd.can_self_update() or upd.newer_available():
        up_short = [{"icon": "refresh", "t": f"disponibilă {upd.STATE['latest']}",
                     "tone": "amber"}]
    elif upd.STATE["checked"] and not upd.STATE["error"]:
        up_short = [{"icon": "check", "t": "la zi"}]
    else:
        up_short = [{"t": "stare necunoscută"}]
    today_h = cfg.get("hours", {}).get(_DOW_ORDER[datetime.now(eng.TZ).weekday()])
    hours_short = (f"azi {int(today_h[0])}:00–{int(today_h[1])}:00" if today_h
                   else "azi închis")
    n_docs = sum(1 for d in cfg["doctors"] if eng.doctor_state(d) == "activ")
    _th = theme.current()

    me = request_user()
    bl_tone, _bl_txt = bitlocker.describe(bitlocker.STATE["code"],
                                          bitlocker.STATE["drive"])
    # диск — забота того, кто видит строку BitLocker на экране; остальным флаг ведёт в никуда
    bl_flag = ([] if bl_tone in ("ok", "unknown") or not (me is None or can(me, PERM_SETTINGS))
               else [{"t": " · "}, {"icon": "ban", "t": "disc necriptat", "tone": "red"}]
               if bl_tone == "alarm"
               else [{"t": " · "}, {"icon": "sos", "t": "BitLocker", "tone": "amber"}])

    def tile(href: str, icon: str, tone: str, hint: list) -> dict:
        # подпись и группа — по адресу, из словарей: плитка без них уронит
        # сборку хаба KeyError — громко, а не молча без строки
        return {"href": href, "icon": icon, "tone": tone, "label": HUB_LABEL[href], "hint": hint,
                "group": HUB_GROUP_OF[href]}

    tiles = [tile("/admin/settings/system", "info", "b",
                  [{"t": f"v{eng.APP_VERSION} · "}, *up_short, *bl_flag]),
             tile("/admin/settings/clinic", "clinic", "g",
                  [{"t": cfg["name"]}]),
             tile("/admin/settings/theme", "palette", "v",
                  [{"t": f"{theme.STYLE_LABEL[_th['style']][0]} · "},
                   {"dot": _th["primary"]}, {"t": _th["primary"]}]
                  + ([{"t": " · logo"}] if theme.logo_url() else [])),
             tile("/admin/settings/hours", "clock", "v",
                  [{"t": hours_short}]),
             tile("/admin/settings/services", "tooth", "g",
                  [{"t": f"{len(cfg['services'])} servicii"}]),
             tile("/admin/medici", "med", "b",
                  [{"t": f"{n_docs} activi · se editează în secțiunea Medici"}]),
             # шаблоны клиники: дневника визита по услуге и плана лечения
             tile("/admin/settings/templates", "note", "v",
                  [{"t": _tpl_hint(cfg)}]),
             tile("/admin/settings/lab", "flask", "b",
                  [{"t": "tehnică dentară · zile lucrătoare · fișa de comandă"}]),
             tile("/admin/settings/stoc", "box", "g",
                  [{"t": "furnizori · expiră în curând · nota „comandat”"}]),
             # «Registre»: каталог, из которого регистры делают кнопки
             tile("/admin/settings/registre", "shield", "g",
                  [{"t": "sterilizatoare, lămpi bactericide, încăperi"}])]
    # Licența — только где лицензия применяется: у песочницы, демо и облака срока нет,
    # и плитка обещала бы пустую страницу
    if (ls := lic.current()) is not None and lic.applies():
        tiles.insert(1, tile("/admin/license", "key", "g",
                             _lic_hint(ls) + _lic_mail_hint()))
    if _lan_available():
        # подпись выключенного состояния называет вещи, а не режим: директор
        # ищет на хабе «второй компьютер», а не «сетевой доступ»
        tiles.append(tile("/admin/settings/lan", "wifi", "b",
                          [{"icon": "check", "t": "activ în rețeaua clinicii"}]
                          if lan.enabled()
                          else [{"t": "al doilea calculator, telefon — oprit"}]))
    # SMS-пакет: плитка — только когда сервер предлагает пакет этой клинике
    # (выключатель на сервере, не выпуск программы)
    if sms_loop.offered():
        acc = sms_loop.account() or {}
        tiles.append(tile("/admin/settings/sms", "chat", "v",
                          [{"icon": "check", "t": f"{int(acc.get('balance') or 0)} SMS rămase"}]
                          if sms_loop.active() else [{"icon": "ban", "t": "oprit", "tone": "amber"}]))
    if app_phones.shown():
        tiles.append(tile("/admin/settings/telefoane", "phone", "g",
                          [{"t": "rezervă ore în jurnalul clinicii, fără numele pacientului"}]))
    # Пункт меню появляется только после загрузки календаря; плитка — вход до неё.
    gc = db.gcal_menu()
    tiles.append(tile("/admin/google", "cal", "b",
                      [{"t": f"{gc['todo']} de mutat în jurnal"}] if gc["on"]
                      else [{"t": "mutați programările din calendarul Google"}]))
    _cs = dbkey.state()
    tiles.append(tile("/admin/settings/crypt", "lock", "g",
                      {dbkey.OK: [{"icon": "check", "t": "activă"}],
                       dbkey.UNREADABLE: [{"icon": "ban", "t": "cheia nu se citește",
                                           "tone": "red"}]}.get(_cs, [{"t": "oprită"}])))
    if bkp.available():
        # строка плитки — факт (когда была копия), а не «arhivă criptată AES-256»:
        # слово из IT, не из регистратуры
        bst = backup_loop.state()
        if not bst["enabled"]:
            bkp_short = [{"t": "copia zilnică oprită", "tone": "amber"}]
        elif bst["alert"]:
            bkp_short = [{"icon": "excl", "t": "de verificat", "tone": "amber"}]
        elif bst["last"]["at"]:
            bkp_short = [{"t": f"ultima copie {bst['last']['at']}"}]
        else:
            bkp_short = [{"t": "încă nu s-a făcut o copie"}]
        tiles.append(tile("/admin/settings/backup", "save", "b", bkp_short))
    tiles.append(tile("/admin/patients/import", "upload", "v",
                      [{"t": "lista pacienților din Excel sau CSV"}]))
    if _pin_rec():
        tiles.append(tile("/admin/settings/security", "users", "g",
                          [{"t": f"{len(all_users())} utilizatori"}]))
    # FAQ безусловно и последней: справка в конце списка — привычное место
    tiles.append(tile("/admin/settings/faq", "help", "v",
                      [{"t": "copii de rezervă, rețea, BitLocker, Legea 195, plata, PIN uitat"}]))
    # Демо с сайта (core/demo.py): плитка раздела, который шлюз отклонит,
    # обещала бы экран, которого нет. Тот же список, что у отказа в main.py, —
    # не второй.
    # Плитка — по своему праву (`HUB_TILE_PERM`). Отказ по адресу, набранному
    # руками, выдаёт маршрут секции, не этот отбор.
    return [t for t in tiles if not demo.refuses(t["href"])
            and (me is None or can(me, HUB_TILE_PERM.get(t["href"], PERM_SETTINGS)))]


@router.get("/admin/settings", response_class=HTMLResponse)
async def admin_settings(request: Request, msg: str = ""):
    """Хаб настроек: по плитке на секцию, на каждой — живая строка состояния.
    Открыт тому, у кого есть право хотя бы на одну плитку."""
    if (deny := require(request, *HUB_PERMS)) is not None:
        return deny
    return react_shell("settings_hub", request.url.path,
                       shell_model("set", "setările clinicii · pe secțiuni", msg=msg))


@router.get("/admin/settings/sms", response_class=HTMLResponse)
async def settings_sms(request: Request, msg: str = ""):
    """Setări › SMS: вход по праву SMS (регистратура — да, врач — нет); что только директору — JSON API."""
    if (deny := require(request, PERM_SMS)) is not None:
        return deny
    me = request_user()
    crumbs = (_SEC_CRUMBS if me is None or can(me, HUB_TILE_PERM["/admin/settings/sms"])
              else [{"href": "/admin", "icon": "home", "label": "Panou"}])
    return react_shell("settings_sms", request.url.path,
                       shell_model("sms" if sms_loop.offered() else "set",
                                   "memento-uri SMS pentru pacienți", msg=msg, crumbs=crumbs))


@router.get("/admin/settings/system", response_class=HTMLResponse)
async def settings_system(request: Request, msg: str = ""):
    """Директору — весь экран; тому, у кого только право обновлять, — версия и кнопка
    (что отдать, решает `system.data`). Сюда же ведёт отказ обновления."""
    if (deny := require(request, PERM_SETTINGS, PERM_UPDATE)) is not None:
        return deny
    return _sec_react("settings_system", request.url.path,
                       "setări · stare sistem", msg)


@router.get("/admin/settings/lan", response_class=HTMLResponse)
async def settings_lan(request: Request, msg: str = ""):
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if not _lan_available():
        return RedirectResponse("/admin/settings", status_code=303)
    return _sec_react("settings_lan", request.url.path,
                       "setări · acces din rețea", msg)


def _set_lan(mode: str) -> str | None:
    """Доступ из сети в dental.env: код отказа (`bad_env`, `lan_pins`) или None; вступит с перезапуском."""
    env_file = os.environ.get("DENTART_ENV_FILE", "")
    val = "1" if mode == "on" else ""
    # включение держит только известно короткий PIN, без обхода «включить всё равно»;
    # неизвестная длина — лишь подсказка (разбор — network.md)
    if val and pin_readiness()[0]:
        return "lan_pins"
    try:
        envfile.set_value(pathlib.Path(env_file), "DENTART_LAN", val)
    except OSError as ex:
        # dental.env не читается/не пишется (придержан, чужая кодировка) —
        # set_value отказывается, а не переписывает файл; говорим честно
        logging.getLogger("settings").warning("env write: %r", ex)
        return "bad_env"
    os.environ["DENTART_LAN"] = val
    logging.getLogger("settings").warning(
        "LAN access %s", "ENABLED" if val else "disabled")
    return None


@router.get("/admin/settings/backup", response_class=HTMLResponse)
async def settings_backup(request: Request, msg: str = ""):
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if not bkp.available():
        return RedirectResponse("/admin/settings", status_code=303)
    return _sec_react("settings_backup", request.url.path,
                       "setări · copie de rezervă", msg)


async def _last_logins() -> dict[str, str]:
    """Последний вход каждого — из meta (пишет /admin/login), НЕ из auth.json:
    файл под сигнализацией отпечатка, и запись «когда входил» при каждом входе
    дёргала бы её на ровном месте. uid → «13.08.2026 14:02» в часах клиники."""
    last: dict[str, str] = {}
    for u in all_users():
        v = await db.get_meta(f"last_login:{u['id']}")
        if v:
            try:
                last[u["id"]] = (datetime.fromisoformat(v).astimezone(eng.TZ)
                                 .strftime("%d.%m.%Y %H:%M"))
            except ValueError:
                pass
    return last


@router.get("/admin/settings/security", response_class=HTMLResponse)
async def settings_security(request: Request, msg: str = ""):
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if not _pin_rec():
        return RedirectResponse("/admin/settings", status_code=303)
    return _sec_react("settings_security", request.url.path,
                       "setări · securitate și utilizatori", msg)


@router.get("/admin/settings/telefoane", response_class=HTMLResponse)
async def settings_phones(request: Request, msg: str = ""):
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if not app_phones.shown():
        return RedirectResponse("/admin/settings", status_code=303)
    return _sec_react("settings_phones", request.url.path, "setări · telefoane pentru rezervări", msg)


@router.get("/admin/settings/faq", response_class=HTMLResponse)
async def settings_faq(request: Request, msg: str = ""):
    # Справка только читается: её видит тот, кому открыты настройки клиники. Темы
    # директорские (бэкап, перенос, закон 195) — регистратура их читает, но не делает.
    if (deny := require(request, PERM_CLINIC)) is not None:
        return deny
    return _sec_react("settings_faq", request.url.path,
                       "setări · întrebări frecvente", msg)


@router.get("/admin/settings/clinic", response_class=HTMLResponse)
async def settings_clinic(request: Request, msg: str = ""):
    if (deny := require(request, PERM_CLINIC)) is not None:
        return deny
    # Та же рамка и та же плашка ответа, а вместо формы — узел для бандла.
    return _sec_react("settings_clinic", request.url.path,
                       "setări · clinica", msg)


@router.get("/admin/settings/crypt", response_class=HTMLResponse)
async def settings_crypt(request: Request, msg: str = ""):
    """Шифрование картотеки; включение — в два шага через лист восстановления: его прочтут только сейчас."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    return _sec_react("settings_crypt", request.url.path,
                       "setări · criptare", msg)


@router.get("/admin/settings/crypt/sheet", response_class=HTMLResponse)
async def settings_crypt_sheet(request: Request):
    """Лист восстановления видом листа BitLocker; серверный — обязан открыться и без бандла."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request, page=True)) is not None:
        return deny
    key, pending = crypt.key_for_sheet(_data_dir())
    if key is None:
        return RedirectResponse("/admin/settings/crypt?msg=bad_crypt", status_code=303)
    e = html.escape
    confirm = ("""
<form class='noprint' method='post' action='/admin/settings/crypt/confirm'>
  <label class='ack'><input type='checkbox' name='ack' value='1' required>
  Am tipărit foaia și am pus-o în mapa clinicii</label>
  <button class='savebtn'>Activează criptarea</button>
</form>""" if pending else "")
    return HTMLResponse(f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<title>{e(eng.CLINIC_NAME)} — foaie de recuperare</title><style>
 body{{font-family:'Segoe UI',system-ui,sans-serif;color:#111;max-width:170mm;
      margin:0 auto;padding:12mm}}
 h1{{font-size:19pt;margin:0 0 2mm}}
 .sub{{color:#555;font-size:10pt;margin-bottom:6mm}}
 .code{{font-family:ui-monospace,Consolas,monospace;font-size:15pt;line-height:1.9;
       letter-spacing:.06em;border:2px solid #111;border-radius:3mm;padding:6mm;
       word-break:break-all;text-align:center;margin-bottom:6mm}}
 .box{{border:1px solid #999;border-radius:2mm;padding:5mm;font-size:10.5pt;
      line-height:1.6;margin-bottom:5mm}}
 .warn{{border-color:#B45309;background:#FFFBEB}}
 .sign{{margin-top:10mm;display:flex;justify-content:space-between;font-size:10pt}}
 .noprint{{margin:8mm 0;display:flex;gap:10px;align-items:center;flex-wrap:wrap}}
 .ack{{display:flex;gap:8px;align-items:center;font-size:11pt}}
 button{{background:#0E9F8A;color:#fff;border:none;border-radius:8px;
        padding:10px 22px;font-size:14px;cursor:pointer;font-family:inherit}}
 @media print{{.noprint{{display:none}}body{{padding:0}}}}
 {theme.PRINT_PAGE_CSS}
</style></head><body>
<div class="noprint"><button onclick="window.print()">{_ic('print')} Tipărește</button>
<a href="/admin/settings/crypt">{_ic('chev-l')} Înapoi</a></div>
<h1>Foaie de recuperare — evidența clinicii</h1>
<div class="sub">{e(eng.CLINIC_NAME)} · DentPilot · generată {datetime.now(eng.TZ).strftime('%d.%m.%Y')}</div>
<div class="code">{e(dbkey.format_recovery(key))}</div>
<div class="box warn"><b>Fără acest cod evidența nu poate fi deschisă de nimeni —
nici de furnizorul programului.</b> Nu există copie de rezervă a lui: codul
există doar pe această foaie.</div>
<div class="box">
<b>Când este nevoie de el:</b> după reinstalarea Windows, la mutarea programului
pe alt calculator, la schimbarea contului Windows sau a discului.<br>
<b>Când NU este nevoie:</b> niciodată în lucrul obișnuit — nici la pornire, nici
la actualizare. Programul îl cere doar în situațiile de mai sus.<br><br>
<b>Unde se păstrează:</b> în mapa „Legea 195” a clinicii, lângă cheia de recuperare BitLocker — adică nu
în calculator. O copie poate fi ținută în alt loc (seif, altă adresă).
</div>
<div class="box">Litera „O” din cod este întotdeauna literă: cifrele 0, 1, 8 și 9
nu apar în el. Codul poate fi introdus cu litere mici și cu spații.</div>
<div class="sign"><span>Predat: ____________________</span>
<span>Data: ____________</span></div>
{confirm}
</body></html>""")


@router.post("/admin/settings/crypt/confirm")
async def settings_crypt_confirm(request: Request, ack: str = Form("")):
    """Подтверждение и перезапуск. Сам переезд делает ЛАУНЧЕР до старта
    приложения: базу нельзя подменять под открытым соединением."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request, page=True)) is not None:
        return deny
    if ack != "1":
        return RedirectResponse("/admin/settings/crypt/sheet", status_code=303)
    if (err := crypt.confirm(_data_dir())) is not None:
        return RedirectResponse(f"/admin/settings/crypt?msg={err}", status_code=303)
    return _restart_now(crypt.ON_DONE, "/admin/settings/crypt")


# Образцы карточки визита для выбора вида — те же, что рисует React-экран
# (ThemeSettingsScreen › CardSample).
_CARD_SAMPLE = {
    "name": "<span class='cv'><b>Ana Popescu</b><small>09:00 · 60′ · Control</small></span>",
    "time": "<span class='cv'><em>09:00–10:00</em><b>Ana Popescu</b><small>Control</small></span>",
}


@router.get("/admin/settings/theme", response_class=HTMLResponse)
async def settings_theme(request: Request, msg: str = ""):
    """Как клиника выглядит: стиль, фирменный цвет, логотип; выбор нарочно короткий — не конструктор CSS."""
    if (deny := require(request, PERM_CLINIC)) is not None:
        return deny
    return _sec_react("settings_theme", request.url.path,
                       "setări · aspectul clinicii", msg)


def _logo_action(data: bytes | None) -> str:
    """Логотип клиники: `data` — новый файл, None — убрать. Код ответа:
    ok_logo / no_logo / bad_logo / save_err. Зовёт JSON API (`api.py`)."""
    th = theme.current()
    if data is None:
        theme.clear_logo()
        name, msg = None, "no_logo"
    else:
        try:
            name = theme.save_logo(data)
        except (ValueError, OSError):
            return "bad_logo"
        msg = "ok_logo"
    # тему переносим целиком: _finish_cfg заменяет секцию, и забытый выбор
    # (цвет, меню, шрифт, вид карточки, галочки) молча сбросился бы
    cfg = _finish_cfg(theme={**th, "logo": name})
    if eng.save_config(cfg) is not None:
        return "save_err"
    return msg


@router.get("/admin/settings/hours", response_class=HTMLResponse)
async def settings_hours(request: Request, msg: str = ""):
    if (deny := require(request, PERM_CLINIC)) is not None:
        return deny
    return _sec_react("settings_hours", request.url.path,
                       "setări · program de lucru", msg)


@router.get("/admin/settings/services", response_class=HTMLResponse)
async def settings_services(request: Request, msg: str = ""):
    if (deny := require(request, PERM_CLINIC)) is not None:
        return deny
    return _sec_react("settings_services", request.url.path,
                       "setări · servicii", msg)


@router.get("/admin/settings/templates", response_class=HTMLResponse)
async def settings_templates(request: Request, msg: str = ""):
    if (deny := require(request, PERM_TEMPLATES)) is not None:
        return deny
    return _sec_react("settings_templates", request.url.path,
                       "setări · șabloane", msg)


# Валидаторы по секциям: каждая страница присылает свой кусок, и проверяется
# ровно он. Слияние с остальным конфигом делает _finish_cfg — нетронутые
# секции переезжают КАК ЕСТЬ, без повторного разбора: прогон услуг через
# разбор формы превратил бы двуязычную цену {"ro","ru"} из демо-профиля в
# строку-огрызок.

def _val_clinic(data: dict) -> dict:
    name = str(data.get("name", "")).strip()[:80]
    phone = str(data.get("phone", "")).strip()[:30]
    # текст ошибки — ИМЯ виновного поля: JSON API подсвечивает его на экране;
    # форме всё равно, она ловит ValueError целиком
    if not name:
        raise ValueError("name")
    if not phone:
        raise ValueError("phone")
    addr_ro = str(data.get("address", {}).get("ro", "")).strip()[:120]
    addr_ru = str(data.get("address", {}).get("ru", "")).strip()[:120]
    # юрлицо и IDNO — для подписываемых бумаг; оба необязательны (пустое =
    # вывесочное имя и жёлтый пропуск на листе), но набранный IDNO обязан
    # быть 13 цифрами: ошибка в нём уехала бы на acord и 043/e молча
    legal = str(data.get("legal_name", "")).strip()[:120]
    idno = re.sub(r"[\s.-]", "", str(data.get("idno", "")))
    if idno and not re.fullmatch(r"\d{13}", idno):
        raise ValueError("idno")
    return {"name": name, "phone": phone,
            "address": {"ro": addr_ro, "ru": addr_ru},
            "legal_name": legal, "idno": idno}


def _val_theme(data: dict) -> dict:
    """Стиль и фирменный цвет. Логотип сюда не приходит — он меняется своим
    маршрутом, но обязан ПЕРЕЖИТЬ сохранение цвета, поэтому переносится из
    текущего профиля: `_finish_cfg` кладёт секцию целиком, и забытое поле
    означало бы «поменял цвет — пропал логотип»."""
    style = data.get("style")
    if style not in theme.STYLES:
        raise ValueError("style")
    choice = str(data.get("primary", ""))
    rgb = theme.parse_hex(str(data.get("custom", "")) if choice == "custom"
                          else choice)
    if rgb is None:
        raise ValueError("primary")
    cur = eng.CONFIG.get("theme") or {}
    keep = cur.get("logo")
    # меню и шрифт: нет поля — «не сообщали», прежний выбор остаётся;
    # есть, но незнакомое — отказ, как у стиля
    menu = data.get("menu") or cur.get("menu") or theme.DEFAULT_MENU
    if menu not in theme.MENUS:
        raise ValueError("menu")
    font = data.get("font") or cur.get("font") or theme.DEFAULT_FONT
    if font not in theme.FONTS:
        raise ValueError("font")
    # вид карточки визита — по тому же правилу, что меню и шрифт
    card = data.get("card") or cur.get("card") or theme.DEFAULT_CARD
    if card not in theme.CARD_LABEL:
        raise ValueError("card")
    odo = data.get("odo_btn")
    odo = theme.current()["odo_btn"] if odo is None else theme.odo_mode(odo)
    if odo is None:
        raise ValueError("odo_btn")
    cols = data.get("cols")
    cols = theme.current()["cols"] if cols is None else theme.cols_mode(cols)
    if cols is None:
        raise ValueError("cols")
    fill = data.get("tile_fill")
    fill = theme.current()["tile_fill"] if fill is None else theme.fill_mode(fill)
    if fill is None:
        raise ValueError("tile_fill")
    # галочка «логотип в шапке» приходит ИЗ ФОРМЫ каждый раз (флажок на
    # странице всегда нарисован, когда есть логотип): нет поля = снята
    return {"style": style, "primary": theme.to_hex(rgb),
            "menu": menu, "font": font, "card": card,
            "logo": keep if keep in theme.LOGO_NAMES.values() else None,
            "logo_topbar": bool(data.get("logo_topbar")), "odo_btn": odo, "cols": cols, "tile_fill": fill}


def _val_hours(data: dict) -> dict:
    hours = {}
    for day in _DOW_ORDER:
        h = data.get("hours", {}).get(day)
        if h is None:
            hours[day] = None
            continue
        vals = [int(x) for x in h]
        if len(vals) == 2:
            f, t = vals
            if not (0 <= f < t <= 24):
                raise ValueError("hours")
            hours[day] = [f, t]
        elif len(vals) == 4:
            f, t, bf, bt = vals
            if not (0 <= f < t <= 24 and f <= bf < bt <= t):
                raise ValueError("break")
            if bf <= f and bt >= t:
                raise ValueError("break=whole day")
            hours[day] = [f, t, bf, bt]
        else:
            raise ValueError("hours format")
    if all(v is None for v in hours.values()):
        raise ValueError("all closed")
    return hours


# вид экрана «Setări › Servicii» в теле записи: только типы записи агенды
SCOPE_AGENDA = eng.WHERE_AGENDA


def _val_services(data: dict) -> tuple[list, dict]:
    # счётчики id хранятся в профиле и только растут: первый свободный номер отдал бы
    # новому врачу id удалённого вместе с его историей
    seq = dict(eng.CONFIG.get("seq") or {})
    seq_d = int(seq.get("doctor", 0))
    seq_s = int(seq.get("service", 0))
    for d in eng.CONFIG.get("doctors", []):
        mnum = re.fullmatch(r"d(\d+)", str(d.get("id", "")))
        if mnum:
            seq_d = max(seq_d, int(mnum.group(1)))
    for s in eng.CONFIG.get("services", []):
        mnum = re.fullmatch(r"s(\d+)", str(s.get("id", "")))
        if mnum:
            seq_s = max(seq_s, int(mnum.group(1)))

    # вид экрана: нет ключа — тело есть весь список (старые вкладки и наборы); вид агенды —
    # только её строки, строки прайса вне тела переезжают как есть
    scope = data.get("scope")
    if scope not in (None, SCOPE_AGENDA):
        raise ValueError("scope")
    doc_ids = {d["id"] for d in eng.CONFIG.get("doctors", [])}
    cat_ids = {c["id"] for c in eng.SERVICE_CATS}
    prev_by_id = {x.get("id"): x for x in eng.CONFIG.get("services", [])}
    # одинаковые подписи услуг ломали бы бэкфилл service_id и отчёты
    labels_seen: set[str] = set()

    def _label_free(ro: str, ru: str) -> None:
        if ro.casefold() in labels_seen or (ru.casefold() != ro.casefold()
                                            and ru.casefold() in labels_seen):
            raise ValueError("duplicate service label")
        labels_seen.add(ro.casefold())
        labels_seen.add(ru.casefold())

    services = []
    sused: set[str] = set()
    for s in data.get("services", []):
        ro = str(s.get("ro", "")).strip()[:60]
        ru = str(s.get("ru", "")).strip()
        named = prev_by_id.get(str(s.get("id", "")).strip(), {})
        # русское имя не писали — в файле стоит копия румынского, она едет за ним
        if ru == named.get("ro") and (named.get("ru") or ru) == ru:
            ru = ""
        ru = ru[:60] or ro
        if not ro:
            # пустая строка, которую только что добавили; у остальных стёртое имя — не удаление
            if not s.get("id") and not ru and not str(s.get("price", "")).strip():
                continue
            raise ValueError("ro")
        _label_free(ro, ru)
        sid = str(s.get("id", "")).strip()
        if not re.fullmatch(r"[a-z0-9_]{1,20}", sid) or sid in sused:
            seq_s += 1
            sid = f"s{seq_s}"
        sused.add(sid)
        # нет поля в строке — «не сообщали»: агенда не шлёт цену и категорию, прайс —
        # длительность и врачей; берётся из текущего конфига по id
        prev = prev_by_id.get(sid, {})
        entry: dict = {"id": sid, "ro": ro, "ru": ru}
        # цена без ключа — как лежит (у старых профилей бывает двуязычной)
        price = str(s.get("price", "")).strip()[:60] if "price" in s else prev.get("price")
        if price:
            entry["price"] = price
        if "duration" in s:
            dur_raw = str(s.get("duration", "") or "").strip()
            if dur_raw:
                if not dur_raw.isdecimal() or not eng.dur_ok(int(dur_raw)):
                    raise ValueError("duration")
                if int(dur_raw) != 60:
                    entry["duration"] = int(dur_raw)  # 60 = дефолт, не пишем
        elif prev.get("duration"):
            entry["duration"] = prev["duration"]
        color_s = str(s.get("color", "")).strip() if "color" in s else str(prev.get("color", ""))
        if color_s in SVC_PALETTE:
            entry["color"] = color_s
        if s.get("urgent") if "urgent" in s else prev.get("urgent"):
            entry["urgent"] = True
        if "docs" in s:
            docs = [tok for tok in re.split(r"[,\s]+", str(s.get("docs", "")))
                    if tok in doc_ids]
        else:
            docs = [tok for tok in prev.get("docs") or [] if tok in doc_ids]
        if docs:
            entry["docs"] = docs
        # «Rechemări»: срок отзыва {months, since}; нет ключа — из конфига по id, since ставит
        # сервер при появлении срока, число вне списка — отказ (правило — recall.md)
        prev_rc = prev.get("recall") or {}
        if "recall" in s:
            raw = s.get("recall")
            months = int(raw) if str(raw).strip().isdecimal() else -1
            if months and months not in crecall.MONTHS:
                raise ValueError("recall")
        else:
            months = int(prev_rc.get("months") or 0)
        if months:
            entry["recall"] = {"months": months,
                               "since": str(prev_rc.get("since")
                                            or datetime.now(eng.TZ).date().isoformat())}
        # шаблон дневника правит свой экран, таблица услуг его не шлёт: нет ключа — из
        # конфига по id, иначе каждое сохранение прайса стирало бы тексты клиники
        tpl = vtpl.clean(s["tpl"]) if "tpl" in s else vtpl.clean(prev.get("tpl") or {})
        if tpl:
            entry["tpl"] = tpl
        # Место (агенда / план) и категория прайса — перечислением; нет ключа —
        # прежнее значение, у новой строки — оба места и «Fără categorie».
        where = s.get("where") if "where" in s else (prev.get("where") or "")
        if where in ("", WHERE_BOTH):
            pass
        elif where in eng.SERVICE_WHERE:
            entry["where"] = where
        elif "where" in s:
            raise ValueError("where")
        cat = s.get("cat") if "cat" in s else prev.get("cat", "")
        if cat:
            if cat in cat_ids:
                entry["cat"] = cat
            elif "cat" in s:
                raise ValueError("cat")
        services.append(entry)
    if not services:
        raise ValueError("services")
    if scope == SCOPE_AGENDA:
        # Строка, которой нет в теле вида агенды: только прайса — переезжает
        # как есть; «оба» — уходит из агенды и остаётся в прайсе; «doar agendă»
        # — удаляется (снято последнее место).
        for x in eng.CONFIG.get("services", []):
            if x.get("id") in sused:
                continue
            w = x.get("where")
            if w == eng.WHERE_AGENDA:
                continue
            kept = dict(x)
            if w != eng.WHERE_PLAN:
                kept["where"] = eng.WHERE_PLAN
            _label_free(kept["ro"], kept.get("ru") or kept["ro"])
            services.append(kept)
    if not any(e.get("where") != eng.WHERE_PLAN for e in services):
        raise ValueError("agenda")
    # прочие счётчики (шаблоны плана, категории) переезжают как есть: `_finish_cfg`
    # кладёт `seq` целиком, и забытый счётчик начал бы выдавать id заново
    return services, {**seq, "doctor": seq_d, "service": seq_s}


def _finish_cfg(**updates) -> dict:
    """Слить проверенный кусок с текущим конфигом; врачи переезжают как есть — их правят только в «Medici»."""
    cfg = dict(eng.CONFIG)
    cfg.pop("template", None)      # клинику заполнили — подсказка больше не нужна
    cfg.pop("_comment", None)
    cfg.update(updates)
    if not cfg.get("doctors"):
        raise ValueError("doctors")
    return cfg


@router.post("/admin/update/run", response_class=HTMLResponse)
async def admin_update_run(request: Request):
    """Одним кликом: скачать установщик выпуска, проверить его и запустить за
    UAC; программа закроется сама, сторож поднимет новую (`update.self_update`).
    Скачивание блокирует — оно идёт в потоке.

    Строка летописи пишется ДО запуска: при удаче программа сразу закрывается, и
    запись после неё могла бы не успеть. Не встала версия — вторая строка с причиной."""
    if (deny := require(request, PERM_UPDATE)) is not None:
        return deny
    if (deny := local_only(request, page=True)) is not None:
        return deny
    latest = upd.STATE["latest"].lstrip("vV")
    who = (request_user() or {}).get("name") or "director"
    noted = upd.can_self_update() and not upd.running()
    if noted:
        await db.log_clinic_event(
            "update", f"A pornit actualizarea programului de la {eng.APP_VERSION} la {latest}", actor=who)
    err = await asyncio.to_thread(upd.self_update)
    if err == upd.BUSY:
        # второй клик, пока первый качает: не вторая закачка и не второе окно
        # UAC, а слово «уже идёт»
        return RedirectResponse("/admin/settings/system?msg=upd_busy", status_code=303)
    if err:
        denied = err == upd.NO_ADMIN
        if noted:
            await db.log_clinic_event(
                "update", f"Actualizarea la {latest} nu s-a instalat"
                + (": Windows nu a permis (drepturi de administrator)" if denied else ""), actor=who)
        return RedirectResponse(f"/admin/settings/system?msg={'upd_win' if denied else 'upd_err'}",
                                status_code=303)
    # цвет текста — тёмный фирменный, не __ON__: standalone() кладёт под страницу светлую
    # подложку цвета клиники с !important, и белый «on-teal» на ней почти не виден
    return standalone(f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="18;url=/admin/settings/system">
<title>Actualizare…</title><style>__FONTS__
 body{{font-family:'Inter','Segoe UI',system-ui,sans-serif;display:flex;flex-direction:column;
      align-items:center;justify-content:center;height:100vh;margin:0;background:__BG__;
      color:__ACCENT_D__;text-align:center;padding:16px;box-sizing:border-box}}
 h1{{color:__ACCENT_D__;font-size:26px;margin:14px 0 8px}}
 p{{color:#3b4a55;line-height:1.55;max-width:520px}}
 .sp{{font-size:44px;color:__ACCENT_D__;animation:r 1.2s linear infinite;display:inline-block}}
 .sp svg{{width:44px;height:44px}}
 @keyframes r{{to{{transform:rotate(360deg)}}}}
</style></head><body>
<div class="sp">{_ic('refresh')}</div>
<h1>Se actualizează la {html.escape(upd.STATE['latest'])}…</h1>
<p>Programul se închide și repornește singur.<br>
Această pagină se va reîncărca automat în ~18 secunde.</p>
</body></html>""")


def _new_uid(name: str) -> str:
    """id новой учётки из имени: латиница и цифры через «-» после db.fold, занятый — «-2»…, кириллица — u1…"""
    taken = {u["id"] for u in all_users()}
    base = "-".join(re.findall(r"[a-z0-9]+", db.fold(name)))[:20].rstrip("-")
    if len(base) < 2:
        n = 1
        while f"u{n}" in taken:
            n += 1
        return f"u{n}"
    uid, n = base, 1
    while uid in taken:
        n += 1
        uid = f"{base[:19 - len(str(n))].rstrip('-')}-{n}"
    return uid


async def _apply_user(uid: str, *, name: str, role: str, doctor_id: str,
                      pin: str, new: bool = False) -> str:
    """Правила учётки (зовёт JSON API): bad_user / uid_taken / dup_user / last_dir / ok_user."""
    uid, name, pin = uid.strip().lower()[:20], name.strip()[:60], pin.strip()
    doctor_id = doctor_id if doctor_id in eng.DOCTORS else ""
    if new or not uid:
        if doctor_id:
            # человек = врач: под другим именем летопись подписала бы записи
            # врача не тем, кого видит журнал
            name = str(eng.DOCTORS[doctor_id])[:60]
        if not name:
            return "bad_user"
        if uid and find_user(uid):
            return "uid_taken"
        uid, existing = uid or _new_uid(name), None
    else:
        existing = find_user(uid)
    if not _UID_RE.fullmatch(uid) or role not in ROLE_LABEL:
        return "bad_user"
    if not existing and not pin:
        return "bad_user"                       # новому нужен пароль
    if pin and not pin_len_ok(pin):
        return "bad_user"
    # до записи: вход по одному паролю, два одинаковых — журнал доступа назовёт не того;
    # PBKDF2 по всем учёткам — в потоке, иначе замер бы журнал (как вход)
    if pin and not await asyncio.to_thread(pin_free, pin, uid):
        return "dup_user"
    # директор, снимающий с себя роль последним, запирает настройки НАВСЕГДА:
    # вернуть право станет некому
    if (existing and (existing.get("role") or ROLE_DIRECTOR) == ROLE_DIRECTOR
            and role != ROLE_DIRECTOR and n_directors(excluding=uid) == 0):
        return "last_dir"
    save_user(uid, name=name or (existing or {}).get("name") or uid, role=role,
              doctor_id=doctor_id, pin=pin or None)
    await remember_auth_file()      # своя запись — не «взлом» при след. старте
    return "ok_user"


async def _drop_user(me_id: str, uid: str) -> str:
    """Удаление учётки (зовёт JSON API): self_user / last_dir / ok_user_del."""
    if me_id and me_id == uid:
        return "self_user"
    if n_directors(excluding=uid) == 0:
        return "last_dir"
    delete_user(uid)
    await remember_auth_file()
    return "ok_user_del"


@router.post("/admin/backup/export")
async def admin_backup_export(request: Request, parola: str = Form(...)):
    """Зашифрованный архив клиники — целиком, для флешки или переезда.

    Пишется во временную папку и отдаётся файлом; временное подчищает фоновая
    задача после отдачи (как у выгрузки данных пациента). minlength в форме —
    вежливость, настоящая проверка тут: форму можно послать и без браузера.
    """
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request, page=True)) is not None:
        return deny
    d = _data_dir()
    if d is None or not bkp.available():
        return RedirectResponse("/admin/settings", status_code=303)
    if len(parola) < bkp.MIN_PASS:
        return RedirectResponse("/admin/settings/backup?msg=bad_bkp_pass",
                                status_code=303)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_backup_"))
    dest = tmp / "backup.zip"
    clinic = os.environ.get("CLINIC_CONFIG", "")
    # не только OSError: снимок бросает RuntimeError (ключ не читается), у драйвера свои классы (db._SQ);
    # finally прибирает папку при любом исходе без архива
    ok = False
    try:
        n = bkp.write_encrypted(d, pathlib.Path(clinic) if clinic else None,
                                parola, dest)
        ok = True
    except (OSError, RuntimeError, db._SQ.Error if db._SQ else ()) as ex:
        logging.getLogger("settings").warning("backup export: %r", ex)
        return RedirectResponse("/admin/settings/backup?msg=bad_bkp", status_code=303)
    finally:
        if not ok:
            shutil.rmtree(tmp, ignore_errors=True)
    logging.getLogger("settings").warning("encrypted backup exported (%d files)", n)
    return FileResponse(
        dest, filename=bkp.archive_name(), media_type="application/zip",
        background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True))


# Что сказать человеку, когда настройка применится только после перезапуска.
# Пара (жирная часть, хвост): страница выделяет первую <b>, JSON API отдаёт
# сплошным текстом; фраза одна, чтобы React не завёл свою.
RESTART_AUTO = ("Programul se închide acum și pornește din nou",
                " — setarea se aplică la pornire.")
RESTART_MANUAL = ("Închideți programul și porniți-l din nou",
                  " — setarea se aplică la pornire.")
RESTART_NOTE = ("Dacă fereastra nu revine în câteva secunde, deschideți DentPilot "
                "de pe scurtătura de pe desktop. Datele clinicii nu sunt afectate: "
                "oprirea programului nu șterge nimic.")


def restart_text(auto: bool) -> str:
    return "".join(RESTART_AUTO if auto else RESTART_MANUAL)


def _restart_now(done: str, back_url: str,
                 fallback: str = "") -> HTMLResponse | RedirectResponse:
    """Настройка лаунчера сохранена — перезапуск; единственная точка запуска, страница лишь говорит исход."""
    err = upd.restart_app()
    # отказ планировщика на настольной — страница «закройте и откройте сами» (auto=False);
    # fallback — исходники и облако: закрывать нечего, а «сохранено» сказать надо
    if err is not None and fallback and not upd.is_desktop():
        return RedirectResponse(f"{back_url}?msg={fallback}", status_code=303)
    return HTMLResponse(_restart_page(done, back_url, auto=err is None))


def _restart_page(done: str, back_url: str, auto: bool) -> str:
    """Экран «настройка применится при запуске»; текст правдив и без перезапуска: ход — ярлык."""
    return standalone(f"""<!doctype html><html lang="ro"><head><meta charset="utf-8">
<title>Repornire…</title><style>
 body{{font-family:system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;
      justify-content:center;height:100vh;margin:0;background:__BG__;color:#162033;text-align:center}}
 h1{{color:__ACCENT_D__}}
 p{{max-width:520px;line-height:1.55;font-size:15px}}
 a{{color:__ACCENT_D__;font-weight:600;font-size:14px;margin-top:18px;display:inline-block}}
</style></head><body>
<h1>{_ic('check')} {done}</h1>
<p><b>{(RESTART_AUTO if auto else RESTART_MANUAL)[0]}</b>{(RESTART_AUTO if auto else RESTART_MANUAL)[1]}</p>
<p style="opacity:.85;font-size:13.5px">{RESTART_NOTE}</p>
<a href="{back_url}">{_ic('chev-l')} Înapoi în setări</a>
</body></html>""")

