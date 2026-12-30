"""Сторожа на слом в копии дерева: правило `test_structure` краснеет на мутации и молчит на законной правке."""
import pathlib
import re
import shutil
import sys
import tempfile
import time

# консоль раннера GitHub и PowerShell бывают cp1252/cp1251: первая же строка
# отчёта по-русски роняла бы скрипт UnicodeEncodeError
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import test_structure  # noqa: E402
from harness import BOT, ROOT, Result, link_or_copy, rewrite_copy  # noqa: E402

sys.path.insert(0, str(BOT))

from app import db as appdb  # noqa: E402 — только константа, не соединение

# Исходники клиента копируются рядом с bot/ (в `_frontend`): правило про
# ссылки экранов читает их, и мутация обязана уметь его сломать.
FRONTEND_SRC = ROOT / "frontend" / "src"
# Мастер установки — в `_installer`: его читает правило про место данных. Только `*.iss`:
# рядом лежит бутстрэппер WebView2 на 1.6 МБ.
INSTALLER_DIR = ROOT / "installer"

# Версия схемы — константой базы, а не числом: с числом каждый новый шаг миграций
# делал бы мутацию «версия схемы отстала от шагов» протухшей.
_VER = appdb.SCHEMA_VERSION
# Срок доезда приёма в календарь врача — тем же приёмом, из исходника: число в правках поехало бы вслед
# за константой, а модуль сверки здесь не импортировать (он тянет движок и лицензию).
_SYNC_MIN = int(re.search(r"^SYNC_MINUTES = (\d+)$", (BOT / test_structure._GSYNC).read_text(encoding="utf-8"),
                          re.M).group(1))

# (кусок названия проверки, файл от bot/ или None — пустое дерево, правка — `_apply`);
# дописанное не исполняется: правила разбирают синтаксис, звать можно и неимпортированное.
MUTATIONS = [
    # поручения с телефонов сотрудников
    ("вскрывает их только ключ телефона", "app/core/app_phones.py",
     ('"A" * 22, {}, phone="p"', '"A" * 22, {"cod": "ok"}, phone="p"')),
    ("вскрывает их только ключ телефона", "app/modules/schedule/tel_orders.py",
     ('phone=b.id, phone_pk=b.pk, s=it["s"])', 'phone=it["tel"], phone_pk=b.pk, s=it["s"])')),
    ("вскрывает их только ключ телефона", "app/core/cereri.py",
     "\ndef _mut(k, i, e, c):\n    return app_key.open_porunca(k, '', i, e, c, phone='', phone_pk='')\n"),
    ("журнал меняют только его двери", "app/modules/schedule/tel_orders.py",
     ('await routes._set_status(r["id"], to, at=o.pressed)', 'await db.set_status(r["id"], to, eng.room_plan(None))')),
    ("журнал меняют только его двери", "app/modules/schedule/tel_orders.py",
     ('"doctor_id": r["doctor_id"], "status": "confirmed"}', '"doctor_id": r["doctor_id"]}')),
    ("журнал меняют только его двери", "app/modules/schedule/tel_orders.py",
     ('med, was=_was(r))', 'med)')),
    ("стёртую фишу спрашивают внутри транзакции", "app/modules/schedule/tel_orders.py",
     ('    if r["patient_id"] and await db.patient_gone(r["patient_id"]):\n        return None, Said(DISPARUT)\n', '')),
    ("журнал меняют только его двери", "app/modules/schedule/tel_orders.py",
     ('user is None or not seen and (b.code or it["oprit"] or await app_people.oprit(b.om, b.id))', 'user is None')),
    ("журнал меняют только его двери", "app/modules/schedule/tel_orders.py",
     ('if mute and op != "vazut":', 'if mute and op not in FREE:')),
    ("стёртую фишу спрашивают внутри транзакции", "app/modules/schedule/tel_orders.py",
     ('(db.DESPRE_VIU, None) if said.cod == OK else await db.porunca_despre(body.get("ob"))', '(db.DESPRE_VIU, None)')),
    ("стёртую фишу спрашивают внутри транзакции", "app/modules/schedule/tel_orders.py",
     "\nasync def _mut(o, h):\n    return await DO[o.op](o, h)\n"),
    ("подтверждает её только она сама", "app/modules/schedule/tel_orders.py",
     ('_held(o) as held, db.order_tx() as tx:', 'db.order_tx() as tx, _held(o) as held:')),
    ("подтверждает её только она сама", "app/modules/schedule/tel_orders.py",
     ('                await tx.undo()\n', '')),
    ("подтверждает её только она сама", "app/db/conn.py",
     ('        if order_now() is None:\n            await super().commit()', '        await super().commit()')),
    ("подтверждает её только она сама", "app/db/conn.py",
     (' and asyncio.current_task() is o.task else None', ' else None')),
    ("подтверждает её только она сама", "app/db/conn.py",
     ('        return order_now() is not None\n', '        return False\n')),
    ("подтверждает её только она сама", "app/db/slots.py",
     ('    if order_now() is not None:', '    if False:')),
    ("подтверждает её только она сама", "app/db/erasure.py",
     "\nasync def _mut(i):\n    await _execute('DELETE FROM phone_orders WHERE id = ?', i)\n"),
    ("поручения: в лог уходят только слова", "app/modules/schedule/tel_orders.py",
     ('log.warning("orders: failed: %s", type(e).__name__)', 'log.warning("orders: failed: %s", e)')),
    ("поручения: в лог уходят только слова", "app/db/porunci.py",
     "\ndef _mut(r):\n    print(r)\n"),
    ("сперва прежние, потом новые", "app/modules/schedule/tel_orders.py",
     ('wait=lambda: _again["need"] or not _again["known"]', 'wait=None')),
    ("сперва прежние, потом новые", "app/modules/schedule/tel_orders.py",
     ('        await asyncio.to_thread(app_keys.adauga_sterse, ids)\n', '')),
    ("сперва прежние, потом новые", "app/main.py",
     ('    schedule_tel.attach()\n', '')),
    ("внутри чужой транзакции", "app/db/conn.py",
     "\nasync def _mut(sql):\n    await db._CONN.executescript(sql)\n"),
    ("имеет три триггера", "app/core/app_cards.py",
     ('FROM phone_orders o', 'FROM sms_log o')),
    # обход без файлов обязан краснеть здесь, а не зеленить остальные правила разом
    ("исходники нашлись", None, None),
    ("__file__", test_structure._DB_STATE,
     "\n_mut = __file__\n"),
    ("$DATABASE_URL разбирает только", "app/core/storage.py",
     "\n_mut = 'sqlite:///x'.split('///', 1)[1]\n"),
    ("__package__", "app/engine.py",
     "\n_mut = __package__ + '.sidecar'\n"),
    ("бронь ли это, отвечает один is_hold", "app/modules/schedule/panel.py",
     "\ndef _mut(r):\n    return bool(r.get('rez_id'))\n"),
    ("бронь ли это, отвечает один is_hold", "app/core/visits.py",
     ('    return r["source"] == "note" and bool(r.get("rez_id"))', '    return bool(r.get("rez_id"))')),
    ("брони колокольчика режет журнал вошедшего", "app/core/notices.py",
     ("_hold_rows([r for r in _holds[\"rows\"] if mine(r, scope)], at)", "_hold_rows(_holds[\"rows\"], at)")),
    ("пациента вписывают в бронь под условием", "app/db/slots.py",
     (" WHERE id = ? AND {_HOLD_LIVE}", " WHERE id = ?")),
    ("пациента вписывают в бронь под условием", "app/db/slots.py",
     ("rez_id IS NOT NULL AND status = 'confirmed'\"", "rez_id IS NOT NULL\"")),
    ("пациента вписывают в бронь под условием", "app/db/slots.py",
     ("starts_at, duration_min, exclude_id=hold):", "starts_at, duration_min):")),
    ("пациента вписывают в бронь под условием", "app/db/slots.py",
     ("rooms, room, exclude_id=hold)", "rooms, room)")),
    ("пациента вписывают в бронь под условием", "app/db/schedule.py",
     ("exclude_id=hold, rooms=rooms, room=room):", "rooms=rooms, room=room):")),
    ("пациента вписывают в бронь под условием", "app/db/slots.py",
     ('"appt_moved" if db.appt_changed(r, was) == "moved" else ""', '""')),
    ("пациента вписывают в бронь под условием", "app/db/slots.py",
     ("_hold_refusal(hold, was)", "_hold_refusal(hold)")),
    ("пациента вписывают в бронь под условием", "app/db/schedule.py",
     ("_hold_refusal(hold, was)", "_hold_refusal(hold)")),
    ("роль не сравнивается", "app/modules/stats/routes.py",
     "\ndef _mut(u):\n    return u.get('role') == 'director'\n"),
    # четвёртая роль в PERMS: сравнение роли по месту правило ищет по списку имён,
    # и новая роль выключила бы его для себя молча
    ("список ролей совпадает с PERMS", "app/core/auth.py",
     ("    ROLE_MEDIC: set(),", "    ROLE_MEDIC: set(),\n    \"asistent\": set(),")),
    # Право обновлять у врача: прямо в таблице прав, режимом выбора директора, и
    # переименованная таблица режимов (якорь: правило искало бы то, чего нет).
    ("право обновлять — никогда не у врача", "app/core/auth.py",
     ("    ROLE_MEDIC: set(),", "    ROLE_MEDIC: {PERM_UPDATE},")),
    ("право обновлять — никогда не у врача", "app/core/auth.py",
     ("UPD_RECEPTIE: frozenset({ROLE_RECEPTIE})}", "UPD_RECEPTIE: frozenset({ROLE_RECEPTIE, ROLE_MEDIC})}")),
    ("право обновлять — никогда не у врача", "app/core/auth.py",
     ("UPD_ROLES = {", "UPD_WHO = {")),
    # якорь: `save_user` переименован — правило искало бы имя, которого нет
    ("не протух", "app/core/auth.py",
     ("def save_user(", "def store_user(")),
    ("отпечаток", "app/modules/schedule/routes.py",
     "\nasync def _mut(uid):\n    save_user(uid, name='x', role='medic')\n"),
    # тот же отпечаток, вызов через модуль — преобладающий стиль дерева:
    # `ast.Attribute` мимо `.id` правило бы не увидело
    ("отпечаток", "app/modules/patients/routes.py",
     "\nasync def _mut_attr(uid):\n    auth.save_user(uid, name='x', role='medic')\n"),
    # выбор директора «кто обновляет» тоже переписывает auth.json
    ("отпечаток", "app/modules/settings/system.py",
     "\nasync def _mut_upd():\n    auth.set_update_by('director')\n"),
    # и выбор «кто меняет настройки клиники»
    ("отпечаток", "app/modules/settings/api.py",
     "\nasync def _mut_clinic():\n    set_clinic_by('director')\n"),
    ("paths/dpapi/envfile", "app/paths.py",
     "\nfrom . import db  # noqa\n"),
    ("paths/dpapi/envfile", "app/version.py",
     "\nfrom . import db  # noqa\n"),
    ("модули копий импортируемы лаунчером", "app/core/restore.py",
     "\nfrom .. import db  # noqa\n"),
    # Пароль копии снова открытым при отказе DPAPI — тот самый откат, при живом `available()`.
    ("секрет под DPAPI не ложится в файл открытым", "app/core/backup_loop.py",
     ("    stored = dpapi.protect(pw) if pw and dpapi.available() else pw\n",
      "    stored = (dpapi.protect(pw) or pw) if pw and dpapi.available() else pw\n")),
    ("секрет под DPAPI не ложится в файл открытым", "app/core/gdoc.py",
     "\ndef _mut(t):\n    return dpapi.protect(t) or t\n"),
    ("секрет под DPAPI не ложится в файл открытым", "app/core/orders.py",
     "\ndef _mut(t):\n    return protect(t) or ''\n"),
    ("секрет под DPAPI не ложится в файл открытым", "app/core/backup_loop.py",
     ("    stored = dpapi.protect(pw) if pw and dpapi.available() else pw\n", "    stored = pw\n")),
    ("секрет под DPAPI не ложится в файл открытым", "app/core/backup_loop.py",
     ("def set_password(", "def store_password(")),
    # Провод Google: вход не знает даже ics; чтение не знает базы, соседа-провода и движка —
    # и в теле функции тоже.
    ("провод Google знает из проекта только ics", "app/core/gauth.py",
     "\nfrom . import ics  # noqa\n"),
    ("провод Google знает из проекта только ics", "app/core/gapi.py",
     "\nfrom .. import db  # noqa\n"),
    ("провод Google знает из проекта только ics", "app/core/gapi.py",
     "\ndef _mut():\n    from . import gauth  # noqa\n    return gauth\n"),
    ("провод Google знает из проекта только ics", "app/core/gapi.py",
     "\nimport app.engine  # noqa\n"),
    # Константа клиента по строке: PyInstaller её не увидит. Обе формы, и importlib рядом со статическим.
    ("статический импорт gclient_build", "app/core/gclient.py",
     ("    from . import gclient_build\n",
      "    import importlib\n    gclient_build = importlib.import_module('app.core.gclient_build')\n")),
    ("статический импорт gclient_build", "app/core/gclient.py",
     ("    from . import gclient_build\n", "    gclient_build = __import__('app.core.gclient_build')\n")),
    ("статический импорт gclient_build", "app/core/gclient.py",
     "\nfrom importlib import import_module  # noqa\n"),
    # Связь с Google: подключение, возврат, выбор, проход и тик без вопроса о праве; вопрос после
    # сети; право, запомненное в имени модуля.
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     ('    if lic.feature_until("gcal") is None:\n        return _gate_code(), ""\n', "")),
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     ('if lic.feature_until("gcal") is None:\n        return _gate_code(), 409',
      'if False:\n        return _gate_code(), 409')),
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     ('    if lic.feature_until("gcal") is None:\n        return _gate_code(), None\n'
      '    async with _lockd():\n        link = _read()\n        if link is None:\n'
      '            return "gc_g_gone", None\n        cal = next(',
      '    async with _lockd():\n        link = _read()\n        if link is None:\n'
      '            return "gc_g_gone", None\n        cal = next(')),
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     ('    if lic.feature_until("gcal") is None:\n        return _gate_code(), None\n'
      '    async with _lockd():\n        link = _read()\n        if link is None:\n'
      '            return "gc_g_gone", None\n        refresh_token',
      '    async with _lockd():\n        link = _read()\n        if link is None:\n'
      '            return "gc_g_gone", None\n        refresh_token')),
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     ('    if lic.feature_until("gcal") is None:\n        return "off"\n', "")),
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     ('    if lic.feature_until("gcal") is None:\n        return _gate_code(), ""\n'
      '    me = request_user() or {}\n',
      '    me = request_user() or {}\n    _probe = gauth.consent_url(client, "", "", "")\n'
      '    if lic.feature_until("gcal") is None:\n        return _gate_code(), ""\n')),
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     '\n_GATE = lic.feature_until("gcal")\n'),
    # Возврат: без проверки пира, без сверки state, адрес возврата ≠ маршрут, маршрут мимо проверки.
    ("проверяет state и локальность", "app/modules/schedule/gcal_link.py",
     ('    if not client_is_local(request):\n        return "gc_g_back_local", 403\n', "")),
    ("проверяет state и локальность", "app/modules/schedule/gcal_link.py",
     ("    back = gauth.back(query, state)\n", "    back = gauth.Back(gauth.OK, auth_code=state)\n")),
    ("проверяет state и локальность", "app/modules/schedule/gcal_link.py",
     ('BACK_PATH = "/google/back"', 'BACK_PATH = "/google/return"')),
    ("проверяет state и локальность", "app/modules/schedule/gcal_api.py",
     ("    code, status = await gcal_link.finish(request)\n", '    code, status = "gc_g_back_ok", 200\n')),
    # Токен в лог, токен в базу, файл связи в составе копии.
    ("не в базе, не в логе и не в копиях", "app/modules/schedule/gcal_link.py",
     '\ndef _mut(refresh_token):\n    log.info("gcal: %s", refresh_token)\n'),
    ("не в базе, не в логе и не в копиях", "app/modules/schedule/gcal_link.py",
     '\nasync def _mut(r):\n    await db.set_meta("gcal_access", r.grant.access)\n'),
    ("не в базе, не в логе и не в копиях", "app/core/backup.py",
     '\n_mut = "google.json"\n'),
    # Календари врачей: токен врача в лог и в базу, файл связи врачей в копию, якорь пропал.
    ("не в базе, не в логе и не в копиях", "app/core/gdoc.py",
     '\ndef _mut(token):\n    log.info("gdoc: %s", token)\n'),
    ("не в базе, не в логе и не в копиях", "app/core/gdoc.py",
     '\nasync def _mut(a):\n    await db.set_meta("gdoc_tok", a.token)\n'),
    ("не в базе, не в логе и не в копиях", "app/core/backup.py",
     '\n_mut = "google-medici.json"\n'),
    ("не в базе, не в логе и не в копиях", "app/core/gdoc.py",
     ('FILE_NAME = "google-medici.json"', 'FILE_NAME_OLD = "google-medici.json"')),
    # Провод записи не знает проекта вовсе.
    ("провод Google знает из проекта только ics", "app/core/gwrite.py",
     "\nfrom .. import db  # noqa\n"),
    # Тело события: поле записи сверх списка, ключ сверх него, ключ в самом списке, лишнее частное
    # свойство, дописывание тела после сборки.
    ("тело события врача — белым списком", "app/core/gwrite.py",
     ('    service: str = ""', '    phone: str = ""\n    service: str = ""')),
    ("тело события врача — белым списком", "app/core/gwrite.py",
     ('        "visibility": "private",\n', '        "visibility": "private",\n        "location": a.room,\n')),
    ("тело события врача — белым списком", "app/core/gwrite.py",
     ('"transparency", "visibility", "extendedProperties")',
      '"transparency", "visibility", "extendedProperties", "location")')),
    ("тело события врача — белым списком", "app/core/gwrite.py",
     ('{"dp": tag, "dp_appt": str(a.id)}', '{"dp": tag, "dp_appt": str(a.id), "dp_name": a.patient}')),
    ("тело события врача — белым списком", "app/core/gwrite.py",
     ('    end = start + timedelta(minutes=a.minutes)\n',
      '    end = start + timedelta(minutes=a.minutes)\n    extra = {}\n    extra["phone"] = a.patient\n')),
    # Дверь без вопроса о праве, сеть раньше вопроса, право в имени модуля, якорь на чужое право,
    # вопрос о праве связи клиники вместо права врачей.
    ("дверь к Google врача спрашивает право gcal_doctor", "app/core/gdoc.py",
     ("    if not leave and lic.feature_until(SYNC_GATE) is None:\n        return Access(A_GATE)\n", "")),
    ("дверь к Google врача спрашивает право gcal_doctor", "app/core/gdoc.py",
     ("    if not leave and lic.feature_until(SYNC_GATE) is None:\n",
      "    _probe = await _open(c, dk, {}, force=False)\n"
      "    if not leave and lic.feature_until(SYNC_GATE) is None:\n")),
    ("дверь к Google врача спрашивает право gcal_doctor", "app/core/gdoc.py",
     "\n_GATE = lic.feature_until(SYNC_GATE)\n"),
    ("дверь к Google врача спрашивает право gcal_doctor", "app/core/gdoc.py",
     ('SYNC_GATE = "gcal_doctor"', 'SYNC_GATE = "gcal"')),
    ("дверь к Google врача спрашивает право gcal_doctor", "app/core/gdoc.py",
     ("    if not leave and lic.feature_until(SYNC_GATE) is None:\n",
      '    if not leave and lic.feature_until("gcal") is None:\n')),
    # Отзыв у Google в двери — вызовом и адресом.
    ("уход врача — без отзыва у Google", "app/core/gdoc.py",
     "\nasync def _mut(t):\n    return await asyncio.to_thread(gauth.revoke, t)\n"),
    ("уход врача — без отзыва у Google", "app/core/gdoc.py",
     '\n_mut = "https://oauth2.googleapis.com/revoke"\n'),
    # Мимо двери: пишущий в календари врачей с DPAPI и клиентом сборки, с входом Google, файл связи
    # врачей по имени, внутренности двери.
    ("к Google врача — только через дверь gdoc", "app/modules/schedule/gcal_link.py",
     "\nfrom ...core import gwrite  # noqa\n"),
    ("к Google врача — только через дверь gdoc", "app/modules/doctors/api.py",
     "\nfrom ...core import gauth, gwrite  # noqa\n"),
    ("к Google врача — только через дверь gdoc", "app/modules/doctors/api.py",
     '\n_mut = "google-medici.json"\n'),
    ("к Google врача — только через дверь gdoc", "app/modules/doctors/api.py",
     "\ndef _mut(gdoc):\n    return gdoc._load()\n"),
    # Уход без замка врача; запись файла связи мимо замка.
    ("один замок врача", "app/core/gdoc.py",
     ("    async with lock(dk):\n        e = _entry(dk)\n        if e is None:\n            return L_NONE\n",
      "    if True:\n        e = _entry(dk)\n        if e is None:\n            return L_NONE\n")),
    ("один замок врача", "app/core/gdoc.py",
     "\ndef _mut(dk):\n    _put(dk, None)\n"),
    # Подключение врача: вход и возврат без вопроса о праве; сеть и привязка календаря раньше вопроса.
    ("дверь к Google врача спрашивает право gcal_doctor", "app/modules/doctors/gcal_doctor.py",
     ('    if lic.feature_until(gdoc.SYNC_GATE) is None:\n        return _gate_code(), ""\n', "")),
    ("дверь к Google врача спрашивает право gcal_doctor", "app/modules/doctors/gcal_doctor.py",
     ("    if lic.feature_until(gdoc.SYNC_GATE) is None:\n        return _gate_code(), 409\n", "")),
    ("дверь к Google врача спрашивает право gcal_doctor", "app/modules/doctors/gcal_doctor.py",
     ('    if lic.feature_until(gdoc.SYNC_GATE) is None:\n        return _gate_code(), ""\n',
      '    _probe = gauth.consent_url(client, "", "", "")\n'
      '    if lic.feature_until(gdoc.SYNC_GATE) is None:\n        return _gate_code(), ""\n')),
    ("дверь к Google врача спрашивает право gcal_doctor", "app/modules/doctors/gcal_doctor.py",
     ("    if lic.feature_until(gdoc.SYNC_GATE) is None:\n        return _gate_code(), 409\n",
      '    _probe = await _bind(dk, None, "")\n'
      "    if lic.feature_until(gdoc.SYNC_GATE) is None:\n        return _gate_code(), 409\n")),
    # Подключение врача: отзыв у Google, токен в лог и в базу, DPAPI мимо двери, связь и уход мимо замка.
    ("уход врача — без отзыва у Google", "app/modules/doctors/gcal_doctor.py",
     "\nasync def _mut(t):\n    return await asyncio.to_thread(gauth.revoke, t)\n"),
    ("не в базе, не в логе и не в копиях", "app/modules/doctors/gcal_doctor.py",
     '\ndef _mut(grant):\n    log.info("gdoc: %s", grant.refresh)\n'),
    ("не в базе, не в логе и не в копиях", "app/modules/doctors/gcal_doctor.py",
     '\nasync def _mut(entry):\n    await db.set_meta("gdoc_v", entry["verifier"])\n'),
    ("к Google врача — только через дверь gdoc", "app/modules/doctors/gcal_doctor.py",
     "\nfrom ... import dpapi  # noqa\n"),
    ("один замок врача", "app/modules/doctors/gcal_doctor.py",
     ("    async with gdoc.lock(dk):\n        out = await gdoc.leave(", "    if True:\n        out = await gdoc.leave(")),
    ("один замок врача", "app/modules/doctors/gcal_doctor.py",
     ("    async with gdoc.lock(dk):\n        code = await _bind(", "    if True:\n        code = await _bind(")),
    # Возврат врача: без проверки пира, без сверки state, адрес возврата ≠ маршрут, маршрут мимо проверки.
    ("возврат врача", "app/modules/doctors/gcal_doctor.py",
     ('    if not client_is_local(request):\n        return "gc_g_back_local", 403\n', "")),
    ("возврат врача", "app/modules/doctors/gcal_doctor.py",
     ("    back = gauth.back(query, state)\n", "    back = gauth.Back(gauth.OK, auth_code=state)\n")),
    ("возврат врача", "app/modules/doctors/gcal_doctor.py",
     ('BACK_PATH = "/google/back/medic"', 'BACK_PATH = "/google/back/doctor"')),
    ("возврат врача", "app/modules/doctors/api.py",
     ("    code, status = await gcal_doctor.finish(request)\n", '    code, status = "gd_back_ok", 200\n')),
    # Срок доезда до календаря врача: другое число словами, другое число в константе, якорь пропал.
    ("срок доезда до календаря врача", "app/modules/doctors/gcal_doctor.py",
     '\n_mut = "Programările ajung în cel mult 7 minute."\n'),
    ("срок доезда до календаря врача", "app/modules/doctors/gcal_doctor.py",
     ("SYNC_MINUTES = 5\n", "SYNC_MINUTES = 6\n")),
    ("срок доезда до календаря врача", "app/modules/doctors/gcal_doctor.py",
     ("SYNC_MINUTES = 5\n", "SYNC_MINUTES_OLD = 5\nSYNC_MINUTES = SYNC_MINUTES_OLD\n")),
    # Подключение врача из сети: маршрут из LOCAL_ONLY без отказа сети.
    ("опасное из сети — только с этого ПК", "app/modules/doctors/api.py",
     ("    if (deny := local_only(request)) is not None:\n        return deny\n    if dk not in eng.DOCTORS:\n"
      "        return msg_json(False, status=404)\n    code, url = await gcal_doctor.start(request, dk)\n",
      "    if dk not in eng.DOCTORS:\n        return msg_json(False, status=404)\n"
      "    code, url = await gcal_doctor.start(request, dk)\n")),
    # ---- сверка журнала с календарями врачей ----
    # Проход цикла без вопроса о праве; сеть раньше вопроса.
    ("дверь к Google врача спрашивает право gcal_doctor", test_structure._GSYNC,
     ("    allowed = lic.feature_until(gdoc.SYNC_GATE) is not None\n", "    allowed = True\n")),
    ("дверь к Google врача спрашивает право gcal_doctor", test_structure._GSYNC,
     ("    allowed = lic.feature_until(gdoc.SYNC_GATE) is not None\n",
      "    _mut = gwrite.events_ours\n    allowed = lic.feature_until(gdoc.SYNC_GATE) is not None\n")),
    ("уход врача — без отзыва у Google", test_structure._GSYNC,
     '\n_mut = "https://oauth2.googleapis.com/revoke"\n'),
    ("не в базе, не в логе и не в копиях", test_structure._GSYNC,
     '\ndef _mut(run):\n    log.warning("gdoc: %s", run.a.token)\n'),
    ("не в базе, не в логе и не в копиях", test_structure._GSYNC,
     '\nasync def _mut(run):\n    await db.set_meta("gdoc_tok", run.a.token)\n'),
    ("к Google врача — только через дверь gdoc", test_structure._GSYNC,
     "\nfrom ... import dpapi  # noqa\n"),
    ("к Google врача — только через дверь gdoc", test_structure._GSYNC,
     "\ndef _mut():\n    return gdoc._load()\n"),
    # Проход врача без его замка: «Deconectează» и вход писали бы файл посреди прохода.
    ("один замок врача", test_structure._GSYNC,
     ("    async with gdoc.lock(dk):\n        st = _st(dk)\n",
      "    async with _mut_free(dk):\n        st = _st(dk)\n")),
    # Отправленное в календари врачей: ключ на запись, строки в списках стирания, стирание мимо gpush.
    ("отправленное в календари врачей переживает запись пациента", "app/db/schema.py",
     ("  appt_id INTEGER NOT NULL,\n  event_id TEXT NOT NULL,",
      "  appt_id INTEGER NOT NULL REFERENCES appointments(id),\n  event_id TEXT NOT NULL,")),
    ("отправленное в календари врачей переживает запись пациента", "app/db/erasure.py",
     ('"slot_invites", "appointments")', '"slot_invites", "gdoc_sent", "appointments")')),
    ("отправленное в календари врачей переживает запись пациента", "app/db/erasure.py",
     ('("stock_plan_marks", "plan_item_id", "plan_items"))',
      '("stock_plan_marks", "plan_item_id", "plan_items"),\n                           '
      '("gdoc_sent", "appt_id", "appointments"))')),
    ("отправленное в календари врачей переживает запись пациента", "app/db/erasure.py",
     "\nasync def _mut(pid):\n    await _execute(\"DELETE FROM gdoc_sent WHERE appt_id IN "
     "(SELECT id FROM appointments WHERE patient_id = ?)\", pid)\n"),
    ("отправленное в календари врачей переживает запись пациента", "app/db/schema.py",
     ("GDOC_DDL = [", "GDOC_TABLES = [")),
    ("отправленное в календари врачей переживает запись пациента", "app/db/erasure.py",
     ("_PATIENT_GRAND_CHILDREN = (", "_PATIENT_GRANDS = (")),
    # ---- заказы лаунчеру подписаны ----
    # Исполнитель без подписи: тот же вызов, но уже не проверка.
    ("исполняется только по подписи", "app/core/restore.py",
     ("orders.check(order, orders.RESTORE,", "dict(order=order, kind=orders.RESTORE,")),
    # Пустой маркер — его положит и чужая учётка.
    ("пишется подписанным", "app/modules/settings/crypt.py",
     "\ndef _mut(d):\n    (d / dbkey.DECRYPT_FILE).write_text('', encoding='utf-8')\n"),
    ("не импортирует main", "app/core/visits.py",
     "\nfrom app import main  # noqa\n"),
    # ---- переприсваиваемое имя по значению ----
    # имя под `global` (его переприсваивает apply_config) — модуль показывал бы прежнее имя клиники
    ("переприсваиваемое имя не импортируется", "app/modules/qr/routes.py",
     "\nfrom ...engine import CLINIC_NAME  # noqa\n"),
    # Имя, которому присваивают СНАРУЖИ (`db.ACTOR_HOOK = …` в старте): у
    # db самого `global` нет, и ветка разбора присваиваний — отдельная.
    ("переприсваиваемое имя не импортируется", "app/modules/qr/routes.py",
     "\nfrom ...db import ACTOR_HOOK  # noqa\n"),
    # подмодуль db, взявший соединение по значению, — `None` до init() навсегда
    ("переприсваиваемое имя не импортируется", "app/db/teeth.py",
     "\nfrom . import _SQ  # noqa\n"),
    # Подмодуль db завёл своё переприсваиваемое — реэкспорт останется прежним.
    ("не держит переприсваиваемого состояния", "app/db/teeth.py",
     "\n_MUT_CACHE = None\n\n\ndef _mut():\n    global _MUT_CACHE\n    _MUT_CACHE = 1\n"),
    # Подмена функции пакета db снаружи: вызов из подмодуля её не увидит.
    # Две строки — обе формы: присваивание атрибуту и setattr.
    ("снаружи присваивают только состояние", "app/main.py",
     "\ndef _mut_hook():\n    db.log_event = None\n"),
    ("снаружи присваивают только состояние", "app/core/visits.py",
     "\nfrom .. import db as _mdb  # noqa\n\n\ndef _mut_set():\n    setattr(_mdb, 'get_meta', None)\n"),
    # Ровно тот случай, ради которого правило: флаг восстановления по
    # значению — `False` навсегда, шлюз не сработал бы никогда.
    ("переприсваиваемое имя не импортируется", "app/main.py",
     "\nfrom .modules.entry.recovery import _active  # noqa\n"),
    # страница со своей вёрсткой без заполнителя шрифта: разметка цела, шрифт не тот —
    # запрос этого не отличит
    ("объявляет шрифт", "app/modules/qr/routes.py",
     "\n_MUT = \"\"\"<style>body{font-family:'Inter',sans-serif}</style>\"\"\"\n"),
    # кнопка входа вернулась на светлый фирменный с белым — 3:1 у зелёного по умолчанию
    ("фирменная кнопка страницы без panel.css", "app/modules/entry/pages.py",
     ("button{background:__ACCENT_D__;color:__ON_D__;", "button{background:__ACCENT__;color:__ON__;")),
    ("на тёмной заливке страницы текст __ON_D__", "app/core/license_pages.py",
     ("background:__ACCENT_D__;color:__ON_D__;", "background:__ACCENT_D__;color:__ON__;")),
    ("фирменная кнопка страницы без panel.css", "app/modules/entry/pages.py",
     ("button:hover{background:__ACCENT_DD__}", "button:hover{background-color:__ACCENT__}")),
    # body светлым текстом поверх подложки standalone(): свой фон body её не перекрывает
    ("текст страницы на подложке standalone()", "app/modules/entry/pages.py",
     ("color:#162033;display:flex;flex-direction:column;", "color:__ON__;display:flex;flex-direction:column;")),
    # не body и белым литералом: ссылка «Înapoi» экрана перезапуска
    ("текст страницы на подложке standalone()", "app/modules/settings/routes.py",
     ("a{{color:__ACCENT_D__;font-weight:600", "a{{color:#fff;font-weight:600")),
    ("текст цветом клиники — __ACCENT_D__", "app/modules/stats/casa.py",
     (".noprint a{align-self:center;color:__ACCENT_D__;", ".noprint a{align-self:center;color:__ACCENT__;")),
    ("у фирменной кнопки страницы наведение", "app/modules/stats/casa.py",
     (" .noprint button:hover{background:__ACCENT_DD__}", "")),
    # вторая часть списка селекторов: наведение есть у button, но не у a.pay
    ("у фирменной кнопки страницы наведение", "app/core/license_pages.py",
     (",a.pay:hover{background:__ACCENT_DD__}", "{background:__ACCENT_DD__}")),
    # строкой интерфейса, не комментарием — комментарии правило пропускает; в main.py, чтобы
    # область правила, суженная до modules/ и core/, краснела здесь
    ("не просит знаки у Windows", "app/main.py",
     "\n_MUT_GLYPH = \"<button>\\U0001f5a8 Printeaza</button>\"\n"),
    # тот же сторож знаком не-эмодзи, минус U+2212: без своей мутации блок
    # математических операторов выпал бы из диапазона правила молча
    ("не просит знаки у Windows", test_structure._DB_TEXTS,
     "\n_MUT_MINUS = \"Plan: \\u2212 procedura\"\n"),
    # `_ic` без импорта падает в ветке, которой демо не исполняет; ломается удалением импорта:
    # `_ic` импортирует почти каждый модуль, и дописанный вызов нарушением не был бы
    ("_ic — тот его импортирует", "app/modules/settings/lan.py",
     ("from ...core.layout import _ic\n", "from ...core.layout import dmy\n")),
    # заголовок обычной строкой вместо f-строки — дописыванием: нарушение и есть литерал
    ("_ic не остаётся текстом", "app/modules/qr/routes.py",
     "\n_MUT_RAW = \"<h2>{_ic('wifi')} Titlu</h2>\"\n"),
    ("данные пациентов не уходят на сервер", "app/modules/settings/system.py",
     ('("Fișele pacienților nu sunt transmise', '("Datele personale ale pacienților nu sunt transmise')),
    # Ровно тот текст, что разошёлся с раскладкой и уехал клиникам: экран
    # обещает данные в папке программы, а программа пишет в другую.
    ("не обещает данные в папке программы", "app/modules/settings/faq.py",
     "\n_MUT_FOLDER = \"Totul e în folderul programului\"\n"),
    # вторая формулировка, из баннера фото врача: правило, знавшее одну фразу, её не видело
    ("не обещает данные в папке программы", "app/core/layout.py",
     "\n_MUT_NEAR = \"Fotografia a fost salvată — rămâne local, lângă program\"\n"),
    # Фраза, разорванная переносом строки: так подсказка документов старой
    # фиши пережила правило, искавшее подстроку.
    ("не обещает данные в папке программы", "app/modules/patients/routes.py",
     "\n_MUT_WRAP = \"\"\"Fișierele rămân local, în folderul\nprogramului.\"\"\"\n"),
    # клиент: подсказку документов фиши рисует React — правило смотрит и туда. Строка в кавычках…
    ("не обещает данные в папке программы",
     "_frontend/features/patients/card/DocumentsCard.tsx",
     "\nconst _MUT = 'Fișierele rămân local, în folderul programului.'\n"),
    # …и текст JSX между тегами, с переносом между словами: тоже экран, хотя
    # строкой не является, — правило, читающее только кавычки, его пропустит.
    ("не обещает данные в папке программы", "_frontend/features/doctors/DoctorPhoto.tsx",
     "\nexport const _Mut = () => <p>Rămâne local, lângă\n  program</p>\n"),
    # мастер установки, страница выбора папки; замена, а не дописывание: в конце файла
    # лежит [Code], и строка сообщения там была бы кодом, а не текстом
    ("не обещает данные в папке программы", "_installer/DentPilot.iss",
     ("SelectDirLabel3=",
      "SelectDirLabel3=Baza de date a clinicii se păstrează chiar lângă program. ")),
    # Строка в [Code]: MsgBox — тоже экран мастера.
    ("не обещает данные в папке программы", "_installer/DentPilot.iss",
     "\nprocedure MutNote;\nbegin\n"
     "  MsgBox('Datele rămân în folderul programului.', mbInformation, MB_OK);\n"
     "end;\n"),
    # ЯКОРЬ прощения: карточку старой установки переименовали — прощение
    # осталось на кусок, которого больше нет, и правило обязано это назвать.
    ("не обещает данные в папке программы", "app/modules/migration/routes.py",
     ('"Fișa de lângă program"', '"Fișa găsită"')),
    # модуль собирает баннер из словаря сам: сообщение уйдёт строкой в поток, внизу страницы его не видно
    ("строит только core/messages", "app/modules/qr/routes.py",
     "\n_MUT_BANNER = MSG_BANNER\n"),
    # Модель страницы уехала в атрибут без экранирования: `</script>` и кавычка в
    # имени врача закрывают атрибут, дальше — разметка в сессии директора.
    ("JSON рядом с <script>", test_structure._LAY_SHELL,
     ('{e(json.dumps(model, ensure_ascii=False), quote=True)}',
      '{json.dumps(model, ensure_ascii=False)}')),
    # То же без `quote=True`: кавычка атрибута остаётся сырой.
    ("JSON рядом с <script>", test_structure._LAY_SHELL,
     ('{e(json.dumps(params, ensure_ascii=False), quote=True)}',
      '{e(json.dumps(params, ensure_ascii=False))}')),
    # Сосед стал печатать <script> с данными мимо экранирования.
    ("JSON рядом с <script>", "app/core/pages.py",
     "\ndef _mut_page(d):\n    return f'<script>var d={json.dumps(d)}</script>'\n"),
    # Сосед импортирует layout на уровне модуля: так и выглядит круг, который
    # проявляется только при неудачном порядке импорта. Обе формы импорта.
    ("соседи layout не импортируют", test_structure._LAY_ICONS,
     "\nfrom .layout import shell_model\n"),
    ("соседи layout не импортируют", test_structure._LAY_LICENSE,
     "\nfrom . import layout\n"),
    ("соседи layout не импортируют", "app/core/labels.py",
     "\nif True:\n    from .layout import standalone\n"),
    # соседи layout: фасад и файл рядом с допущенными не допущены — `_MSG_READERS`
    # держит ровно те файлы, что читают словарь
    ("строит только core/messages", test_structure._LAY_SHELL,
     "\n_MUT_BANNER = MSG_BANNER\n"),
    ("строит только core/messages", "app/core/pages.py",
     "\nfrom .messages import MSG_BANNER\n"),
    # Допущенный файл перестал читать словарь, а в списке остался: список шире
    # нужного молча простил бы новое чтение там.
    ("строит только core/messages", test_structure._LAY_BANNERS,
     [("from .messages import MSG_BANNER\n", ""),
      ('MSG_BANNER.get(code, ("err", code))[1]', "code")]),
    # откуда пациент: копия правила по префиксу ключа, второй SQL на ключ, ветка без подписи,
    # словарь переименован (якорь) и второй словарь подписей
    ("ORIGIN_SQL и ORIGIN_LABEL", "app/modules/patients/card.py",
     '\ndef _mut(p):\n    return "tg" if p["session_key"].startswith("tg:") else "manual"\n'),
    ("ORIGIN_SQL и ORIGIN_LABEL", "app/modules/patients/routes.py",
     '\n_MUT = "SELECT COUNT(*) FROM patients WHERE substr(session_key, 1, 3) = \'tg:\'"\n'),
    ("ORIGIN_SQL и ORIGIN_LABEL", test_structure._DB_ORIGIN,
     ("ELSE 'web' END", "WHEN p.id < 0 THEN 'mut' ELSE 'web' END")),
    ("ORIGIN_SQL и ORIGIN_LABEL", test_structure._LAY_LABELS,
     ("ORIGIN_LABEL = {", "ORIGIN_NAMES = {")),
    ("ORIGIN_SQL и ORIGIN_LABEL", "app/modules/patients/api.py",
     '\nORIGIN_LABEL = {"manual": "recepție"}\n'),
    # экран, вернувшийся к серому окну браузера: `window.confirm` и голый `confirm(`
    ("подтверждение — своим окном", "_frontend/features/patients/card/AlertsCard.tsx",
     "\nconst _mut = () => window.confirm('Ștergeți?')\n"),
    ("подтверждение — своим окном", "_frontend/features/doctors/DoctorPhoto.tsx",
     "\nconst _mut2 = () => confirm('Ștergeți?')\n"),
    # ЯКОРЬ: хост сняли с корня — все вопросы молча ушли бы в окно браузера.
    ("подтверждение — своим окном", "_frontend/app/App.tsx",
     ("<ConfirmHost />", "<></>")),
    # Раздел с меню слева без загрузчика маршрута: пустое меню первым кадром, таблица — следующим.
    ("меню слева берёт данные загрузчиком", "_frontend/app/App.tsx",
     ("  lab: loadLabList,\n", "")),
    # Блок внутри вкладки фиши со своей загрузкой — тот же прыжок, только ниже по странице.
    ("меню слева берёт данные загрузчиком", "_frontend/features/lab/PatientLab.tsx",
     "\nconst _mut = () => useLoad(load)\n"),
    # ЯКОРЬ: раздел перестал звать SideMenu — правило искало бы среди одного.
    ("меню слева берёт данные загрузчиком", "_frontend/features/lab/LabListScreen.tsx",
     ("import { SideMenu, type SideItem } from '../../components/SideMenu'\n", "")),
    # Тот же якорь у склада: «не меньше двух» разделов пропажу одного из трёх не заметил бы.
    ("меню слева берёт данные загрузчиком", "_frontend/features/stock/StockScreen.tsx",
     ("import { SideMenu, type SideItem } from '../../components/SideMenu'\n", "")),
    ("меню слева берёт данные загрузчиком", "_frontend/app/App.tsx",
     ("  stock: loadStock,\n", "")),
    # Экран без меню слева на своей загрузке: «Registre» вставал пустой карточкой, плитки — кадром позже.
    ("каждый экран берёт данные загрузчиком", "_frontend/app/App.tsx",
     ("  registre: loadRegistre,\n", "")),
    ("каждый экран берёт данные загрузчиком", "_frontend/features/registre/RegistreSettingsScreen.tsx",
     "\nconst _mut = () => useLoad(load)\n"),
    # ЯКОРЬ: разбор SCREENS сломан — экранов ноль, нарушителей ноль.
    ("каждый экран берёт данные загрузчиком", "_frontend/app/App.tsx",
     ("export const SCREENS", "export const SCREENZ")),
    # шаг есть в словарях миграций, а версия отстала: _migrate до шага не доходит, а «missing
    # migration step» ловит отсутствующие шаги, не лишние
    ("последнему шагу миграций", test_structure._DB_SCHEMA,
     (f"SCHEMA_VERSION = {_VER}", f"SCHEMA_VERSION = {_VER - 1}")),
    # диапазон PIN числами: минимум зависит от сети, текст берёт его у `auth.pin_range_text`;
    # числа пережили бы смену потолка и отговаривали от разрешённого
    ("диапазон PIN", "app/modules/entry/pages.py",
     ("registrul clinicii (__PIN_RANGE__)", "registrul clinicii (4–8 cifre)")),
    # слотовый уникальный индекс в базовой схеме: executescript идёт ДО миграций, и база с
    # двойной бронью не открылась бы; дописыванием — нарушение и есть литерал
    ("один владелец", test_structure._DB_SLOTS,
     "\n_MUT_UQ = \"CREATE UNIQUE INDEX uq_doc_room_slot ON appointments(x)\"\n"),
    # свой литерал минут
    ("у dur_ok", "app/modules/settings/routes.py",
     "\ndef _mut_dur(n):\n    return n in (15, 30, 45, 60, 90, 120)\n"),
    # сверка со списком быстрых значений
    ("у dur_ok", "app/modules/schedule/api.py",
     "\ndef _mut_dur(n):\n    return n not in eng.DURATIONS\n"),
    # вход не спрашивает правило
    ("у dur_ok", "app/modules/settings/routes.py",
     ("not eng.dur_ok(int(dur_raw))", "int(dur_raw) > 999")),
    # окно записи журнала перестало спрашивать место
    ("спрашивают in_agenda", "app/modules/schedule/day.py",
     ("for k, v in eng.SERVICES.items() if eng.in_agenda(k)]", "for k, v in eng.SERVICES.items()]")),
    # запись на услугу только прайса больше не отказывает
    ("спрашивают in_agenda", "app/modules/schedule/routes.py",
     ("    if not eng.in_agenda(aservice):\n        return \"svc_not_agenda\", None", "")),
    # читатель переименован — список устарел
    ("спрашивают in_agenda", "app/core/recall.py", ("def services() -> list[dict]:",
                                                    "def services_all() -> list[dict]:")),
    # потолок выше окна
    ("окно поиска соседей", "app/engine.py",
     ("DUR_MAX = 240", "DUR_MAX = 480")),
    # окно уже потолка
    ("окно поиска соседей", test_structure._DB_SLOTS,
     ("pad = timedelta(minutes=240)", "pad = timedelta(minutes=120)")),
    # Индекс врача без кабинета в ключе: вторая запись врача на тот же час в другом
    # кабинете отбивается базой — регистратура видит «conflict» на свободном кабинете.
    ("кабинет в ключе", test_structure._DB_SLOTS,
     ("ON appointments(doctor_id, COALESCE(room_id, ''), starts_at)",
      "ON appointments(doctor_id, starts_at)")),
    # Новый путь брони, взявший процессный замок напрямую, мимо общей точки
    # входа: сегодня неотличим от правильного, а замена замка его не заденет.
    ("через _slot_lock", test_structure._DB_SLOTS,
     "\nasync def _mut_lock():\n    async with _BOOK_LOCK:\n        pass\n"),
    # та же гонка без with: прямой acquire() не виден правилу, смотрящему только на with-узлы
    ("через _slot_lock", test_structure._DB_SLOTS,
     "\nasync def _mut_acquire():\n    await _BOOK_LOCK.acquire()\n"),
    # Вторая мутация — на ЯКОРЬ: обёртку переименовали, и правило, ищущее её
    # по имени, без этой строки позеленело бы навсегда.
    ("через _slot_lock", test_structure._DB_SLOTS,
     ("async def _slot_lock():", "async def _slot_guard_lock():")),
    ("schema_meta создаётся", test_structure._DB_SCHEMA,
     ("CREATE TABLE IF NOT EXISTS schema_meta(",
      "CREATE TABLE IF NOT EXISTS schema_meta_gone(")),
    # JSON API под HTML-охраной: с живой кукой неотличим, а с истёкшей сессией fetch
    # получит 303, форму входа как 200 и пустой экран
    ("охраняет api_guard", "app/modules/settings/api.py",
     '\n@router.get("/api/mut")\nasync def _mut(request):\n'
     '    if (deny := require(request, PERM_SETTINGS)) is not None:\n'
     '        return deny\n'),
    # JSON-вход без сверки Origin: чужой сайт в браузере клиники перебирал бы PIN
    # и накручивал счётчик до блокировки
    ("дверь /api/auth/login", "app/modules/entry/api.py",
     ("    if not same_origin_post(request):\n        return msg_json(False, status=403)\n",
      "")),
    # Команда к визиту без вопроса «чей он»: врач адресом тронул бы чужой визит,
    # ответ «успех», экран цел — так жила бы следующая команда журнала.
    ("команда к визиту журнала спрашивает", "app/modules/schedule/api.py",
     ("    if (deny := await api_own_appt(appt_id)) is not None:\n"
      "        return deny\n"
      "    body = await api_body(request)\n"
      "    if body is None:\n"
      '        return msg_json(False, "bad", field="comment", status=422)\n',
      "    body = await api_body(request)\n"
      "    if body is None:\n"
      '        return msg_json(False, "bad", field="comment", status=422)\n')),
    # крестик на опоздании: врач закрыл бы предупреждение о чужом визите
    ("команда к визиту журнала спрашивает", "app/modules/schedule/api.py",
     ("    if (deny := await api_own_appt(aid)) is not None:\n"
      "        return deny\n"
      "    body = await api_body(request)\n"
      "    minutes = ",
      "    body = await api_body(request)\n"
      "    minutes = ")),
    # у часов опоздание с именем: повод пошёл за строками в базу сам
    ("у часов — только поводы из закрытого списка", "app/core/notices.py",
     ('    came = [t for t, _ in _lates["rows"] if at - t < LATE_WINDOW]\n',
      '    came = [t for t, _ in db.notice_lates(at) if at - t < LATE_WINDOW]\n')),
    # обрезок под именем целого: живой канал не заметил бы правки за 60-м знаком
    # (204 «день не менялся»), а диалог записал бы обрезок
    ("обрезок не носит имени", "app/modules/schedule/canvas.py",
     '\n_MUT_CUT = {"comment": _s[:60]}\n'),
    # ЯКОРЬ на форму в СЛОВАРЕ: срез заменили вызовом, правило ищет `[:ЧИСЛО]`,
    # не находит ни одного и зеленеет навсегда.
    ("обрезок не носит имени", "app/modules/schedule/day.py",
     ('"comment_cut": (r["comment"] or "")[:60],',
      '"comment_cut": _cut(r["comment"], 60),')),
    # ЯКОРЬ на вторую форму — присваивание по ключу: правило, знающее только
    # словари-литералы, прошло бы мимо половины мест
    ("обрезок не носит имени", "app/modules/schedule/canvas.py",
     ('v["title"] = r["service"][:80]', 'v["title"] = _cut(r["service"], 80)')),
    # поверхность пропала из набора: клиент шлёт `screen=med`, а сервер вместо кода
    # без состояния отвечает полной моделью дня с кодом 200
    ("поверхность, которую шлёт клиент", "app/modules/schedule/api.py",
     ('_NO_STATE = {"panel", "med", "new_appt"}', '_NO_STATE = {"panel", "new_appt"}')),
    # вторая сторона договора — имя в наборе, которого не шлёт никто: включающий
    # список сам не краснеет никогда
    ("в _NO_STATE нет имени", "app/modules/schedule/api.py",
     ('_NO_STATE = {"panel", "med", "new_appt"}', '_NO_STATE = {"panel", "med", "new_appt", "nimeni"}')),
    # иконка поправлена на сервере, а icons.ts не пересобран; замена: словарь — литерал
    ("icons.ts свежий", test_structure._LAY_ICONS,
     ("\"home\": \"<path d='M3 10.5 12 3l9 7.5M5.5 9.5V21h13V9.5'/>\",",
      "\"home\": \"<path d='M3 10 12 3l9 7'/>\",")),
    # один значок у двух разделов; нет залитой пары; имена разные, а рисунок один
    ("не бывает одного значка", test_structure._LAY_SHELL, ('"icon": "nav-stoc"', '"icon": "nav-lab"')),
    ("не бывает одного значка", test_structure._LAY_ICONS, ('"nav-stoc-on": ', '"nav-stoc-off": ')),
    ("не бывает одного значка", test_structure._LAY_ICONS,
     [('    "nav-lab": ', '    "nav-lab": "<path d=\'M0 0\'/>",\n    "nav-lab-x": '),
      ('    "nav-stoc": ', '    "nav-stoc": "<path d=\'M0 0\'/>",\n    "nav-stoc-x": ')]),
    ("едут с лицензией Phosphor", "app/static/licenses/Phosphor-Icons-LICENSE.txt",
     ("Copyright (c) 2023 Phosphor Icons", "")),
    # новый пакет движка, новая версия пакета клиента, новый крейт окна — а тексты прежние
    ("текст её лицензии", "_build/bot/requirements-desktop.lock", "newlib==1.0 \\\n    --hash=sha256:00\n"),
    ("текст её лицензии", "_build/frontend/package-lock.json",
     ('"node_modules/react": {\n      "version": "', '"node_modules/react": {\n      "version": "9')),
    ("текст её лицензии", "_build/shell/Cargo.lock", '\n[[package]]\nname = "newcrate"\nversion = "1.0.0"\n'),
    # шрифт подменили под тем же именем; часть показывает на пустое место; лицензия не из разрешённых
    ("текст её лицензии", "app/static/licenses/index.json",
     ('"static/fonts/inter-latin.woff2": "', '"static/fonts/inter-latin.woff2": "0')),
    ("текст её лицензии", "app/static/licenses/index.json", ('"text": 0', '"text": 999')),
    ("текст её лицензии", "app/static/licenses/index.json", ('"license": "OFL-1.1"', '"license": "CC-BY-NC-4.0"')),
    # текст чужой или пропал; в разрешённом тексте появились строгие условия
    ("текст её лицензии", "app/static/licenses/ui-LICENSE.txt", ("SIL OPEN FONT LICENSE Version", "LICENSE Version")),
    ("текст её лицензии", "app/static/licenses/ui-LICENSE.txt",
     ("SIL OPEN FONT LICENSE Version", "for non-commercial use only. SIL OPEN FONT LICENSE Version")),
    # ссылка экрана откатилась к `<a href>`: переход перезагрузит документ, окно мигнёт;
    # ссылку «к фише» рисует рабочий стол одонтограммы, а не экран
    ("ссылки экранов — AppLink", "_frontend/features/clinical/OdontogramWorkbench.tsx",
     ('<AppLink className="dp-odo-lnk" href={`${base}?tab=odonto`}',
      '<a className="dp-odo-lnk" href={`${base}?tab=odonto`}')),
    # экран взял палитру напрямую — вторая формула цвета; дописыванием: вне visits.py ссылок на неё нет
    ("цвет врача считает один", "app/modules/schedule/canvas.py",
     "\n_MUT_HUE = _DOC_HUES[0]\n"),
    # ЯКОРЬ: палитру переименовали; замена объявления, а не упоминания — `_doc_hue` её
    # называет, и проверка «имя встречается в модуле» переименование проспала бы
    ("цвет врача считает один", "app/core/visits.py",
     ("_DOC_HUES = [", "_DOC_PALETTE = [")),
    # фиша завела своё правило бланков рядом с общим; дописыванием
    ("правило бланков определено только", "app/modules/patients/card.py",
     "\nPLAN_FORMS = (\"acord_plan\",)\n"),
    # ЯКОРЬ: общее правило переименовали — проверка искала бы несуществующее
    ("правило бланков определено только", "app/core/forms.py",
     ("\ndef can_sign(", "\ndef may_sign(")),
    # выборка дня без тай-брейка; дописыванием: нарушение — сама сортировка с неразрешённой ничьей
    ("выборка дня упорядочена полностью", test_structure._DB_DAY,
     "\n_MUT_SQL = \"SELECT a.id FROM appointments a"
     " ORDER BY a.starts_at, a.doctor\"\n"),
    # Вторая — на ЯКОРЬ: колонку переименовали, правило ищет строку, которой
    # больше нет, находит ноль нарушителей и зеленеет навсегда.
    ("выборка дня упорядочена полностью", test_structure._DB_DAY,
     ("ORDER BY a.starts_at, a.doctor, a.id",
      "ORDER BY a.starts_at, a.medic, a.id")),
    # ---- вход в журнал против подтверждения источника ----
    # экран раздвоения зовёт проверку входа против чужого корня — нарушение и есть вызов
    ("оракул входа не зовётся вне входа", "app/relocate.py",
     "\n_mut = verify_pin(\"1234\")\n"),
    # Вторая, про счётчик: он пишется в папку, В КОТОРОЙ ИДЁТ ПРОГРАММА, и
    # против источника непригоден так же, как сама проверка.
    ("оракул входа не зовётся вне входа", "app/relocate.py",
     "\n_mut = note_fail()\n"),
    # Запись в источнике: одна строка внутри verify_source_pin — и copy-only
    # сломан. Замена, а не дописывание: нарушение обязано лечь ВНУТРЬ функции.
    ("подтверждение источника ничего не пишет", "app/core/auth.py",
     ("            attempts.clear()", "            p.write_text(\"x\")\n"
      "            attempts.clear()")),
    # якорь: функцию переименовали — оба правила выше искали бы имена, которых нет
    ("имена обоих оракулов не протухли", "app/core/auth.py",
     ("async def verify_source_pin(", "async def confirm_source(")),
    # Вторая формула хеша PIN — самый вероятный обход запрета звать verify_pin:
    # «просто прочитаю json и посчитаю сам».
    ("PIN проверяет один модуль", "app/relocate.py",
     "\n_mut = _derive(\"1234\", \"salt\")\n"),
    # оформление: число там, где положена ступень; подскок — в app.css: правило
    # обязано читать оба файла
    ("радиус берётся ступенью", "app/static/css/panel.css",
     "\n.mut{border-radius:9px}\n"),
    ("подскок при наведении", "_frontend/app/app.css",
     "\n.mut:hover{transform:translateY(-1px)}\n"),
    ("кольцо фокуса", "app/static/css/panel.css",
     "\n.mut:focus{box-shadow:0 0 0 3px var(--teal-ring)}\n"),
    # кнопка окна визита без своей семьи — общая фирменная заливка; так стоял «+ Control în paralel»
    ("кнопка окна визита — своей семьёй", "_frontend/features/schedule/CardDialog.tsx",
     ("<button type=\"button\" onClick={onClose}",
      "<button type=\"button\" className=\"dp-card-mut\" onClick={onClose}")),
    # правило семьи списка действий снято с `.dlg-form` — специфичность общей заливки выше
    ("кнопка окна визита — своей семьёй", "_frontend/app/app.css",
     (".dp-react-root .dlg-form .dp-card-act, .dp-react-root .dlg-form .dp-card-act:hover,",
      ".dp-react-root .dp-card-act, .dp-react-root .dp-card-act:hover,")),
    # пилюля числом и hex по месту — в app.css: оба правила обязаны читать клиентский файл
    ("радиус берётся ступенью", "_frontend/app/app.css",
     "\n.mut { border-radius: 999px; }\n"),
    ("цвет берётся переменной", "_frontend/app/app.css",
     "\n.mut { color: #123456; }\n"),
    ("цвет берётся переменной", "_frontend/app/app.css",
     "\n.mut { color: color-mix(in srgb, #123456 70%, #000); }\n"),
    # образцы темы ушли на переменную — исключение осталось и прощало бы чужой hex с тем же селектором
    ("якоря исключений hex", "app/static/css/panel.css",
     (".th-c .pick{background:conic-gradient(#EF4444,#F59E0B,#10B981,#3B82F6,#7C3AED,#EF4444);",
      ".th-c .pick{background:var(--teal);")),
    # Кегль числом — в app.css: правило обязано читать и клиентский файл.
    ("кегль берётся ступенью", "_frontend/app/app.css",
     "\n.mut{font-size:13px}\n"),
    ("белый на сплошной заливке держит", "app/static/css/panel.css",
     (".chip.urg{background:var(--red-t);", ".chip.urg{background:var(--red);")),
    ("белый на сплошной заливке держит", "_frontend/app/app.css",
     ("background: var(--red-t); color: var(--on-solid); font-size: var(--fs-s); font-weight: 700;",
      "background: var(--red); color: var(--on-solid); font-size: var(--fs-s); font-weight: 700;")),
    ("белый на сплошной заливке держит", "_frontend/app/app.css",
     "\n.mut { background: var(--paint); color: var(--on-solid); }\n"),
    ("белый на сплошной заливке держит", "_frontend/app/app.css",
     "\n.mut { background: var(--green); color: white; }\n"),
    ("наведение не осветляет заливку", "_frontend/app/app.css",
     "\n.mut:focus-visible { filter: brightness(1.1); }\n"),
    # Заливка исхода без своего текста: белый ей даёт `.act button` / `.bstat` другим правилом.
    ("светлый цвет смысла заливкой", "app/static/css/panel.css",
     (".b-noshow{background:var(--red-t)}", ".b-noshow{background:var(--red)}")),
    # Точка сменила заливку — запись списка прощала бы чужую светлую заливку с тем же селектором.
    ("якоря заливок без текста", "app/static/css/panel.css",
     (".pdot.on{background:var(--red);", ".pdot.on{background:var(--red-t);")),
    ("наведение не осветляет заливку", "app/static/css/panel.css",
     ("filter:brightness(.92)", "filter:brightness(1.08)")),
    # Якорь исключения: поле поиска шапки переименовали — 16px прощался бы
    # селектору, которого нет.
    ("якоря кеглей не протухли", "app/static/css/panel.css",
     (".top form.searchf input{font-size:16px}", ".top form.searchf .q{font-size:16px}")),
    ("длительность перехода", "app/static/css/panel.css",
     "\n.mut{transition:color .2s ease}\n"),
    # Отклик на действие под выключателем входных анимаций: у стойки он не
    # сыграл бы ни разу (класс снят первым изменением дня).
    ("под .anim только входные анимации", "app/static/css/panel.css",
     "\n.anim .toastbox .banner{animation:dp-toast .3s ease both}\n"),
    # Размытие числом — в app.css: правило обязано читать и клиентский файл.
    ("размытие берётся ступенью", "_frontend/app/app.css",
     "\n.mut{backdrop-filter:blur(8px)}\n"),
    # Размытие у карточки в потоке — ступенью, но не из списка «над прокруткой».
    ("размытие только над прокруткой", "app/static/css/panel.css",
     "\n.pcard{backdrop-filter:var(--glass-blur)}\n"),
    # Якорь списка: сняли размытие с шапки — список сторожил бы пустоту.
    ("якоря размытия не протухли", "app/static/css/panel.css",
     ("   .top{background:var(--top-live);\n     -webkit-backdrop-filter:var(--top-blur);\n"
      "     backdrop-filter:var(--top-blur)}",
      "   .top{background:var(--top-live)}")),
    # ---- ворота лицензии ----
    # шлюз перестал звать refuses: запись в readonly прошла бы везде
    ("ворота лицензии стоят в шлюзе", "app/main.py",
     ("lic.refuses(", "lic.refuses_nowhere(")),
    # ---- шлюз — внешний посредник ----
    # Посредник, дописанный ПОД шлюзом, исполняется раньше него.
    ("шлюз — внешний посредник", "app/main.py",
     "\n@app.middleware(\"http\")\nasync def _mut_mw(request, call_next):\n"
     "    return await call_next(request)\n"),
    # Та же поломка вызовом, а не декоратором.
    ("шлюз — внешний посредник", "app/main.py",
     "\napp.add_middleware(_MutMiddleware)\n"),
    # Маршрут решил про readonly сам — второй вычислитель рядом с белым списком.
    ("ворота лицензии стоят в шлюзе", "app/modules/settings/routes.py",
     "\n_mut = \"license_readonly\"\n"),
    # ---- договор ----
    # Программа стала давать обновившейся клинике 13 дней, а сайт обещает 14.
    ("договор согласован с программой", "app/core/license_state.py",
     ("NO_FILE_GRACE = timedelta(days=14)", "NO_FILE_GRACE = timedelta(days=13)")),
    # Баннер режима чтения сказал клинике меньше, чем обещает договор.
    ("договор согласован с программой", test_structure._LAY_MSG,
     ('"expirat. Datele se pot consulta, tipări și exporta; "',
      '"expirat. Datele se pot consulta și tipări; "')),
    # галочка активации принимает версию условий, которой на сайте нет; дописыванием:
    # замена по дате протухала бы с каждой правкой условий
    ("договор согласован с программой", "app/core/license.py",
     '\nTERMS_VERSION = "01.01.2000"\n'),
    # Программа стала спрашивать сервер по заявке реже, чем обещает политика.
    ("договор согласован с программой", "app/core/license.py",
     "\nPENDING_EVERY = timedelta(minutes=5)\n"),
    # Программа стала проверять обновления реже, чем обещают политика,
    # декларация и Anexa 2 договора.
    ("договор согласован с программой", "app/update.py",
     ("else 3600)", "else 2 * 3600)")),
    # Счёт SMS читается реже, чем сказано клинике.
    ("договор согласован с программой", "app/core/sms_loop.py",
     "\nACCOUNT_EVERY = timedelta(minutes=15)\n"),
    # Уведомление связи с Google называет частоту опроса числом, а не константой опроса.
    ("договор согласован с программой", "app/modules/schedule/gcal_link.py",
     ('f"înainte, din {POLL_MINUTES} în {POLL_MINUTES} minute', '"înainte, din 10 în 10 minute')),
    # Календари врачей: FAQ говорит о них (формула Premium в «Cum plătesc abonamentul?») — срок пропал; срок не
    # тот; якорь числа пропал. Ломается сама фраза: абзац, дописанный рядом с верной, правило по присутствию не видит.
    ("договор согласован с программой", "app/modules/settings/faq.py",
     (f"ajunge în calendarul medicului în cel mult {_SYNC_MIN} minute, ", "ajunge în calendarul medicului, ")),
    ("договор согласован с программой", "app/modules/settings/faq.py",
     (f"ajunge în calendarul medicului în cel mult {_SYNC_MIN} minute, ",
      f"ajunge în calendarul medicului în cel mult {_SYNC_MIN + 2} minute, ")),
    # Документ, уже называющий срок, абзацем без срока не ломается: без срока заговорил тот, что молчал.
    ("договор согласован с программой", "_build/docs/dentpilot-2/contract/dpa.html",
     "\n<p>Programările se copiază în <b>calendarele\n medicilor</b>.</p>\n"),
    ("договор согласован с программой", "_build/docs/dentpilot-2/contract/anexa-2.html",
     (f"— în cel mult {_SYNC_MIN} minute,", f"— în cel mult {_SYNC_MIN + 2} minute,")),
    ("договор согласован с программой", test_structure._GSYNC,
     (f"SYNC_MINUTES = {_SYNC_MIN}\n", f"SYNC_EVERY = {_SYNC_MIN}\n")),
    # Уход календаря врача: экран или описание календаря снова обещают, что прошлое осталось.
    ("уход календаря врача", test_structure._GDOC_LINK,
     ('"gd_paused": "Programul a scos din calendarul medicului toate programările',
      '"gd_paused": "Programul a scos din calendarul medicului programările viitoare')),
    ("уход календаря врача", test_structure._GSYNC,
     '\n_mut = "Programările viitoare au fost scoase din calendar."\n'),
    # ---- текст перед скачиванием (закон 195) ----
    # Кнопку фиши переименовали в клиенте — сайт отправляет искать старую.
    ("текст перед скачиванием", "_frontend/features/patients/card/ProfileCard.tsx",
     ("export: 'Descarcă datele pacientului',", "export: 'Exportă datele pacientului',")),
    # ссылку журнала переименовали: «accesările» осталось в комментарии и внутри другой
    # надписи — правило по подстроке или по комментариям пропажи не увидит
    ("текст перед скачиванием", "_frontend/features/patients/card/ActivityCard.tsx",
     ("views: 'accesările',", "views: 'vizualizări',")),
    # Плитку настроек переименовали — путь «Setări › Copie de rezervă» ведёт в никуда.
    ("текст перед скачиванием", "app/modules/settings/routes.py",
     ('"/admin/settings/backup": "Copie de rezervă",', '"/admin/settings/backup": "Arhivă de rezervă",')),
    # ---- баннер в модели оболочки ----
    # функция баннера лицензии есть, а в модель React-оболочки его не положили
    ("каждый баннер каркаса — сигнал оболочки", test_structure._LAY_SHELL,
     ('"signals": {"license": _sig(_license_banner() + _mail_banner() + _terms_banner()),', '"signals": {')),
    # Новый баннер рядом с остальными и в соседнем файле `core/`: правило, смотрящее
    # в один файл, увидело бы только первый случай.
    ("каждый баннер каркаса — сигнал оболочки", test_structure._LAY_BANNERS,
     "\ndef _ghost_banner():\n    return ''\n"),
    ("каждый баннер каркаса — сигнал оболочки", "app/core/pages.py",
     "\ndef _ghost_hint():\n    return ''\n"),
    # Сервер сигнал отдаёт, а оболочка его не рисует — вторая половина той же дыры.
    ("каждый баннер каркаса — сигнал оболочки", "_frontend/layouts/AppShell.tsx",
     ("sig.demo, sig.license, sig.tamper,", "sig.demo, sig.tamper,")),
    # ---- демо-отказы (демо с сайта) ----
    # Маршрут переименовали, строка списка осталась — закрывает пустоту.
    ("список демо-отказов не протух", "app/core/demo.py",
     ('"/admin/settings/system",', '"/admin/settings/sistem",')),
    # Шлюз перестал спрашивать список: демо открыло бы обновление и ключи.
    ("список демо-отказов не протух", "app/main.py",
     ("demo.refuses(", "demo.refuses_nowhere(")),
    # Хаб перестал прятать плитки — экран обещает то, что шлюз отклонит.
    ("список демо-отказов не протух", "app/modules/settings/routes.py",
     ("demo.refuses(", "demo.refuses_nowhere(")),
    # ---- опасное из сети — только с этого ПК ----
    # Экспорт картотеки без проверки, откуда запрос.
    ("опасное из сети — только с этого ПК", "app/modules/settings/routes.py",
     ("    if (deny := local_only(request, page=True)) is not None:\n        return deny\n"
      "    d = _data_dir()\n    if d is None or not bkp.available():",
      "    d = _data_dir()\n    if d is None or not bkp.available():")),
    # Проверка есть, но ПОСЛЕ работы: учётка уже удалена, отказ — для вида.
    ("опасное из сети — только с этого ПК", "app/modules/settings/api.py",
     ("    if (deny := local_only(request)) is not None:\n        return deny\n"
      "    gone = next((u for u in all_users() if u[\"id\"] == uid), None)\n"
      "    code = await _drop_user(_me(request), uid)\n",
      "    gone = next((u for u in all_users() if u[\"id\"] == uid), None)\n"
      "    code = await _drop_user(_me(request), uid)\n"
      "    if (deny := local_only(request)) is not None:\n        return deny\n")),
    # выгрузка картотеки файлом без проверки сети: книга пациентов уйдёт на любой телефон с кукой
    ("опасное из сети — только с этого ПК", "app/modules/patients/routes.py",
     ("    if (deny := local_only(request, page=True)) is not None:\n        return deny\n"
      "    now = datetime.now(eng.TZ)\n    rows = await db.patients_rows(",
      "    now = datetime.now(eng.TZ)\n    rows = await db.patients_rows(")),
    # Маршрут переименовали, строка списка осталась — охраняет пустоту.
    ("опасное из сети — только с этого ПК", "app/core/auth.py",
     ('"/api/settings/crypt/off",', '"/api/settings/crypt/stop",')),
    # Новый опасный маршрут зовёт проверку, а в список не попал: экраны и
    # наборы, читающие список, о нём не знают.
    ("опасное из сети — только с этого ПК", "app/core/auth.py",
     ('    "/api/settings/users/{uid}/delete",\n', "")),
    # ---- настройки клиники регистратуре — никогда не директорское ----
    # Ключ картотеки под правом, которое директор отдаёт регистратуре вместе с часами работы.
    ("настройки клиники регистратуре", "app/modules/settings/api.py",
     ("    if (deny := api_require(request, PERM_SETTINGS)) is not None:\n        return deny\n"
      "    if (deny := local_only(request)) is not None:\n        return deny\n"
      "    err = crypt.prepare(",
      "    if (deny := api_require(request, PERM_CLINIC)) is not None:\n        return deny\n"
      "    if (deny := local_only(request)) is not None:\n        return deny\n"
      "    err = crypt.prepare(")),
    # Маршрут из LOCAL_ONLY вне списка начал адресов: подробность календарей врачей.
    ("настройки клиники регистратуре", "app/modules/doctors/api.py",
     ("    if (deny := api_require(request, PERM_SETTINGS)) is not None:\n        return deny\n"
      "    if (deny := local_only(request)) is not None:\n        return deny\n"
      "    body = await api_body(request)\n    if body is None:\n"
      "        return msg_json(False, \"gd_level_bad\"",
      "    if (deny := api_require(request, PERM_CLINIC)) is not None:\n        return deny\n"
      "    if (deny := local_only(request)) is not None:\n        return deny\n"
      "    body = await api_body(request)\n    if body is None:\n"
      "        return msg_json(False, \"gd_level_bad\"")),
    # «Am citit și accept» автопереноса внутри общего маршрута экрана SMS.
    ("настройки клиники регистратуре", "app/modules/settings/api.py",
     ("    boss = me is None or can(me, PERM_SETTINGS)\n", "    boss = me is None or can(me, PERM_CLINIC)\n")),
    # Плитка копий в хабе под правом регистратуры.
    ("настройки клиники регистратуре", "app/modules/settings/routes.py",
     ('"/admin/patients/import", "/admin/settings/faq"), PERM_CLINIC)}',
      '"/admin/patients/import", "/admin/settings/faq", "/admin/settings/backup"), PERM_CLINIC)}')),
    # Врачу — право прямо в таблице прав и режимом выбора директора.
    ("настройки клиники регистратуре", "app/core/auth.py",
     ("    ROLE_MEDIC: set(),", "    ROLE_MEDIC: {PERM_CLINIC},")),
    ("настройки клиники регистратуре", "app/core/auth.py",
     ("CLINIC_RECEPTIE: frozenset({ROLE_RECEPTIE})}", "CLINIC_RECEPTIE: frozenset({ROLE_RECEPTIE, ROLE_MEDIC})}")),
    # Якоря: таблица режимов переименована; маршрут тревоги и помощник окна согласия —
    # тоже: правило искало бы то, чего нет, и молчало.
    ("настройки клиники регистратуре", "app/core/auth.py",
     ("CLINIC_ROLES = {", "CLINIC_WHO = {")),
    ("настройки клиники регистратуре", "app/modules/entry/routes.py",
     ('"/admin/security/ack"', '"/admin/alerta/ack"')),
    ("настройки клиники регистратуре", "app/modules/settings/api.py",
     ("def _offer_link(", "def _offer_links(")),
    # ---- правка шапки, часов и услуг — строкой летописи после записи ----
    # Часы сохраняются молча: регистратура меняет график, и не видно кто.
    ("правка шапки, часов и услуг", "app/modules/settings/api.py",
     ("    await clinic_log.chronicle(before, eng.CONFIG)\n    return msg_json(True, \"ok_set\", data=_hours_data())",
      "    return msg_json(True, \"ok_set\", data=_hours_data())")),
    # Импорт прайса без строки.
    ("правка шапки, часов и услуг", "app/modules/tarife/api.py",
     ("    await clinic_log.chronicle(before, eng.CONFIG)\n    return msg_json(True, \"ok_tarife_import\"",
      "    return msg_json(True, \"ok_tarife_import\"")),
    # Строка до записи: отказ записи оставил бы в журнале правку, которой нет.
    ("правка шапки, часов и услуг", "app/modules/tarife/api.py",
     ("    before = eng.CONFIG\n    try:\n        err, created = ct.store(body)",
      "    before = eng.CONFIG\n    await clinic_log.chronicle(before, eng.CONFIG)\n    try:\n"
      "        err, created = ct.store(body)")),
    # Якоря: валидатор часов и сама летопись переименованы — правило искало бы то, чего нет.
    ("правка шапки, часов и услуг", "app/modules/settings/routes.py",
     ("def _val_hours(", "def _val_hour(")),
    ("правка шапки, часов и услуг", "app/core/clinic_log.py",
     ("async def chronicle(", "async def chronicles(")),
    # ---- файлы сборки клиента: образ демо и оба игнора ----
    # модели зубов в конфиге и обоих игнорах, а в образе демо нет — 3D строил бы коронки-формулы
    ("файл сборки клиента", "_build/demo/Dockerfile",
     ("COPY --from=client /src/bot/app/static/js/teeth.js "
      "/srv/bot/app/static/js/teeth.js\n", "")),
    # Закомментированная копия — не копия; поиск подстроки засчитал бы и её.
    ("файл сборки клиента", "_build/demo/Dockerfile",
     ("COPY --from=client /src/bot/app/static/js/teeth.js",
      "# COPY --from=client /src/bot/app/static/js/teeth.js")),
    # Копия мимо папки: файл в образе есть, а /static/js/teeth.js отвечает 404.
    ("файл сборки клиента", "_build/demo/Dockerfile",
     ("/srv/bot/app/static/js/teeth.js", "/srv/bot/app/static/teeth.js")),
    # Строку игнора закомментировали: артефакт виден git, а локальная копия
    # едет в образ через `COPY bot/app` и прячет пропавшую строку Dockerfile.
    ("файл сборки клиента", "_build/.gitignore",
     ("bot/app/static/js/teeth.js", "# bot/app/static/js/teeth.js")),
    ("файл сборки клиента", "_build/.dockerignore",
     ("bot/app/static/js/teeth.js", "# bot/app/static/js/teeth.js")),
    # новый файл сборки только в конфиге: имена правило берёт из конфига, а не из своего
    # списка — мутации выше прошёл бы и сторож с вшитыми именами
    ("файл сборки клиента", "_build/frontend/vite.config.ts",
     "\nfunction copyPerio() {\n"
     "  writeFileSync(resolve(THREE_OUT_DIR, 'perio.js'), '')\n}\n"),
    # ЯКОРЬ: имя бандла перестало быть литералом — разбор его не видит, и сверка
    # шла бы без главного файла: пропажу его строки в образе правило проспало бы.
    ("файл сборки клиента", "_build/frontend/vite.config.ts",
     ("entryFileNames: 'js/bundle.js'", "entryFileNames: 'js/[name].js'")),
    # ЯКОРЬ: копию переписали через переменную — разбор не видит teeth.js, и
    # пропажа его строки в образе прошла бы молча.
    ("файл сборки клиента", "_build/frontend/vite.config.ts",
     ("writeFileSync(resolve(THREE_OUT_DIR, 'teeth.js'), ",
      "const out = resolve(THREE_OUT_DIR, 'teeth.js')\n      writeFileSync(out, ")),
    # Врач в готовом тексте SMS — данные о здоровье мимо белого списка.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ("la ora {ora} aveti o programare la noi.", "la ora {ora} la {medic} aveti o programare la noi.")),
    # Текст, дописанный МИМО словаря, — тот же текст.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     "\nTEXTS[\"ro\"][\"mut\"] = \"{clinica}: {serviciu} {data} {ora}\"\n"),
    # Услуга в тексте Rechemări — тот же белый список, второй словарь.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ("controlul periodic. Pentru programare: {telefon}. O zi buna!",
      "controlul periodic ({serviciu}). Pentru programare: {telefon}. O zi buna!")),
    # ЯКОРЬ: словарь переименовали — правило перестало бы его читать.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ("RECALL_TEXTS = {", "RECALL_TEXTS_ = {")),
    # Список расширили врачом — первое правило довольно, второе краснеет.
    ("белый список SMS без врача", "app/core/sms_plan.py",
     ('PLACEHOLDERS = ("clinica", "ziua", "data", "ora", "telefon")',
      'PLACEHOLDERS = ("clinica", "ziua", "data", "ora", "telefon", "medic")')),
    # Врач в тексте для WhatsApp — данные о здоровье мимо белого списка.
    ("подстановки текста WhatsApp — белый список", "app/core/wa_text.py",
     ('"ro": "Bună ziua! Vă așteptăm la {clinica} {ziua}, {data}, la ora {ora}."',
      '"ro": "Bună ziua! {medic} vă așteaptă la {clinica} {ziua}, {data}, la ora {ora}."')),
    # Услуга строкой рядом с адресом — тот же белый список, второй словарь.
    ("подстановки текста WhatsApp — белый список", "app/core/wa_text.py",
     ('"ro": "\\nAdresa: {adresa}"', '"ro": "\\nAdresa: {adresa}\\nProcedura: {serviciu}"')),
    # ЯКОРЬ: словарь переименовали — правило перестало бы его читать.
    ("подстановки текста WhatsApp — белый список", "app/core/wa_text.py",
     ("\nTEXTS = {", "\nTEXTS_ = {")),
    # Список расширили именем пациента — первое правило довольно, второе краснеет.
    ("белый список WhatsApp без врача", "app/core/wa_text.py",
     ('PLACEHOLDERS = ("clinica", "ziua", "data", "ora", "ora_noua", "adresa", "telefon", "link")',
      'PLACEHOLDERS = ("clinica", "ziua", "data", "ora", "ora_noua", "adresa", "telefon", "link", "nume")')),
    # Врач дописан строкой мимо словаря: сборке пришлось бы его принять.
    ("сборка текста WhatsApp знает о визите только время", "app/core/wa_text.py",
     ("def message(lang, clinic: str, address, phone: str, start: datetime, link: str = \"\") -> dict:",
      "def message(lang, clinic: str, address, phone: str, start: datetime, link: str = \"\", doctor: str = \"\") -> dict:")),
    # Врач в тексте опоздания — тот же белый список, свой словарь.
    ("подстановки текста WhatsApp — белый список", "app/core/wa_text.py",
     ('"în jurul orei {ora_noua}. Ne cerem scuze!"', '"în jurul orei {ora_noua}. {medic} își cere scuze!"')),
    # ЯКОРЬ: словарь опоздания переименовали — текст ушёл бы из-под правила.
    ("подстановки текста WhatsApp — белый список", "app/core/wa_text.py",
     ("\nLATE_TEXTS = {", "\nLATE_TEXTS_ = {")),
    # Услуга пришла в сборку опоздания аргументом.
    ("сборка текста WhatsApp знает о визите только время", "app/core/wa_text.py",
     ("def late_message(lang, clinic: str, phone: str, start: datetime, late: int) -> dict:",
      "def late_message(lang, clinic: str, phone: str, start: datetime, late: int, service=\"\") -> dict:")),
    # ЯКОРЬ: сборку опоздания переименовали — правило перестало бы её видеть.
    ("сборка текста WhatsApp знает о визите только время", "app/core/wa_text.py",
     ("def late_message(", "def late_message_(")),
    # Услуга строкой со ссылкой — тот же белый список, словарь ссылки.
    ("подстановки текста WhatsApp — белый список", "app/core/wa_text.py",
     ('"ro": "\\nVizita dvs.: {link}"', '"ro": "\\nVizita dvs. ({serviciu}): {link}"')),
    # Врача дописали талону: в список, в аргументы и в маршрут.
    ("талон визита знает о визите только время", "app/modules/schedule/talon.py",
     ('FIELDS = ("clinic", "address", "phone", "start", "link")', 'FIELDS = ("clinic", "address", "phone", "start", "link", "doctor")')),
    ("талон визита знает о визите только время", "app/modules/schedule/talon.py",
     ("def render(lang, data: dict, back: str, missed: bool = False) -> str:",
      "def render(lang, data: dict, back: str, missed: bool = False, name: str = \"\") -> str:")),
    ("талон визита знает о визите только время", "app/modules/schedule/routes.py",
     ('"phone": eng.CLINIC_PHONE,\n            "start"', '"phone": eng.CLINIC_PHONE, "doctor": cur["doctor"],\n            "start"')),
    # Лист сам просит код: он родился бы от обновления страницы, а не от нажатия.
    ("код визита рождает только нажатие", "app/modules/schedule/routes.py",
     ('link = "" if fara else await plink_loop.visit_known(appt_id)', 'link = "" if fara else (await plink_loop.visit_url(appt_id))[0]')),
    # Открытие окна просит код вместе с текстом.
    ("код визита рождает только нажатие", "app/modules/schedule/api.py",
     ('"page": plink_loop.page_on()})', '"page": bool((await plink_loop.visit_url(appt_id))[0])})')),
    # подсказка меню решает «мало SMS» сама, своим порогом
    ("«мало SMS» — одно правило", test_structure._LAY_BANNERS,
     ("    lo = sms_loop.low()\n",
      "    acc = sms_loop.account() or {}\n"
      "    lo = acc if int(acc.get(\"balance\") or 0) <= 50 else None\n")),
    # Порог прочитан мимо low_limit — второе место, где живёт число.
    ("«мало SMS» — одно правило", "app/core/notices.py",
     "\n_mut = sms_loop.LOW_PAID + 1\n"),
    # Дверь оболочки снята: уведомления отдаются любому в сети клиники.
    ("маршруты /shell/ охраняет", "app/modules/settings/api.py",
     ("    if not notices.shell_request_ok(request):\n", "    if False:\n")),
    # Новое открытие файла мимо shellopen: Word снова в задании оболочки.
    ("файл открывает только core/shellopen", "app/modules/settings/routes.py",
     "\ndef _mut(p):\n    os.startfile(p)\n"),
    # Колонтитулы: бланк касы без правила листа — дата и адрес снова на бумаге.
    ("печатный лист без колонтитулов браузера", "app/modules/stats/casa.py",
     ("{theme.PRINT_PAGE_CSS}", "")),
    # Листы React: panel.css вернул поле листа — колонтитулам снова есть куда лечь.
    ("печатный лист без колонтитулов браузера", "app/static/css/panel.css",
     ("@page{margin:0 10mm}", "@page{margin:10mm}")),
    # Якорь: константу переименовали — правило искало бы имя, которого нет.
    ("печатный лист без колонтитулов браузера", "app/core/theme.py",
     ("PRINT_PAGE_CSS = (", "PRINT_PAGE = (")),
    # «Registre»: правка строки журнала мимо db/registre.py — «поправить
    # время цикла на месте»; и внутри него — UPDATE без замка IS NULL.
    ("журналы san_* только дописываются", "app/modules/registre/api.py",
     "\nasync def _mut(db, i):\n    await db._execute('UPDATE san_cycles SET started_at = ? WHERE id = ?', 'x', i)\n"),
    ("журналы san_* только дописываются", test_structure._DB_SAN,
     ("f\"WHERE id = ? AND {lock} IS NULL AND deleted_at IS NULL\"", "f\"WHERE id = ?\"")),
    # Заказы в лабораторию: «поправить дату шага на месте» и «удалить ошибочный заказ».
    ("заказ в лабораторию не удаляется, история только дописывается", "app/modules/lab/api.py",
     "\nasync def _mut(db, i):\n    await db._execute('UPDATE lab_events SET on_date = ? WHERE id = ?', 'x', i)\n"),
    ("заказ в лабораторию не удаляется, история только дописывается", test_structure._DB_LAB,
     "\nasync def _mut(i):\n    await _execute('DELETE FROM lab_orders WHERE id = ?', i)\n"),
    # Склад: «поправить количество строки на месте», «стереть ошибочное списание»,
    # «записать движение прямо из импорта» и переименованный якорь.
    ("журнал склада только дописывается", "app/core/stock.py",
     "\nasync def _mut(db, i):\n    await db._execute('UPDATE stock_moves SET qty_milli = 0 WHERE id = ?', i)\n"),
    ("журнал склада только дописывается", test_structure._DB_STOCK,
     "\nasync def _mut(i):\n    await _execute('DELETE FROM stock_moves WHERE id = ?', i)\n"),
    ("журнал склада только дописывается", "app/core/stock_import.py",
     "\nasync def _mut(db, i):\n    await db._execute('INSERT INTO stock_moves(item_id) VALUES(?)', i)\n"),
    ("журнал склада только дописывается", test_structure._DB_STOCK,
     ("async def _stock_move_insert(", "async def _stock_move_put(")),
    # Склад, техкарта: галочка «Consultație» без крючка и кнопка плана без него.
    ("статус позиции плана — вместе с крючком склада", "app/modules/patients/routes.py",
     ('tc.append(await stock_tc.on_plan_status(request_user(), iid, cur, "finalizat"))', 'tc.append("")')),
    ("статус позиции плана — вместе с крючком склада", "app/modules/patients/routes.py",
     ("tc = await stock_tc.on_plan_status(request_user(), item_id, cur, to)", 'tc = ""')),
    # Профиль клиники: новый писатель мимо списка, писатель через модуль-объект
    # в чужом разделе, имя из списка, переставшее писать, и переименованный якорь.
    ("писатели clinic.json перечислены", "app/modules/settings/api.py",
     "\ndef _mut(cfg):\n    return eng.save_config(cfg)\n"),
    ("писатели clinic.json перечислены", "app/core/stock.py",
     "\ndef _mut(engine, cfg):\n    return engine.save_config({**cfg, 'stock': 1})\n"),
    ("писатели clinic.json перечислены", "app/modules/doctors/routes.py",
     ("    return eng.save_config(cfg)", "    return eng.apply_config(cfg)")),
    ("писатели clinic.json перечислены", "app/engine.py",
     ("def save_config(cfg: dict)", "def write_config(cfg: dict)")),
    # Визит фише по номеру: свой писатель рядом с Google, правило, переставшее звать базу, и
    # переименованный якорь.
    ("визит фише по номеру — только через book_visit", "app/modules/schedule/gcal.py",
     "\nasync def _mut(pid, dt):\n    return await db.add_visit_for_patient(pid, 'x', 'y', dt)\n"),
    ("визит фише по номеру — только через book_visit", "app/core/book.py",
     ("r = await db.add_visit_for_patient(", "r = await db._book(")),
    ("визит фише по номеру — только через book_visit", "app/db/schedule.py",
     ("async def add_visit_for_patient(", "async def add_visit_by_id(")),
    # Импорт с записями: запись в журнал мимо book (своей функцией базы, своим SQL), импорт,
    # переставший звать запись или пробу, и переименованный якорь в book.
    ("импорт ставит визиты только через book", "app/modules/patients/pimport_api.py",
     "\nasync def _mut(pid, dt):\n    return await db.admin_add('x', '069000000', 'c', 'd', dt)\n"),
    ("импорт ставит визиты только через book", "app/modules/patients/pimport.py",
     "\nasync def _mut(db, i):\n    await db._execute('INSERT INTO appointments(patient_id) VALUES(?)', i)\n"),
    ("импорт ставит визиты только через book", "app/modules/patients/pimport_api.py",
     ("b = await book.book_visit(", "b = await book.probe(")),
    ("импорт ставит визиты только через book", "app/modules/patients/pimport.py",
     ("await book.probe(pid", "await book.refusal(pid")),
    ("импорт ставит визиты только через book", "app/core/book.py",
     ("async def book_visit(", "async def place_visit(")),
    # перенос из Google пачкой и автоматом: подпись фонового прохода, замок, право и режим
    # лицензии, отмена только нетронутых
    ("автоперенос подписан «sistem»", "app/modules/schedule/gcal_auto.py",
     ("    set_request_user(SYSTEM)\n", "    set_request_user(prev)\n")),
    ("автоперенос подписан «sistem»", "app/modules/schedule/gcal_auto.py",
     ('"name": "sistem", "doctor_id"', '"name": "recepție", "doctor_id"')),
    ("автоперенос подписан «sistem»", "app/modules/schedule/gcal_auto.py",
     ("    finally:\n        set_request_user(prev)\n", "    finally:\n        prev = None\n")),
    ("один замок на перенос по одному", "app/modules/schedule/gcal.py",
     ("    async with move_lock():\n        return await _move_one(eid, body)\n",
      "    return await _move_one(eid, body)\n")),
    ("один замок на перенос по одному", "app/modules/schedule/gcal_auto.py",
     "\nasync def _mut(p):\n    return await _apply(p, 'auto', 'consult', False)\n"),
    ("один замок на перенос по одному", "app/modules/schedule/gcal.py",
     "\nasync def _mut(eid, aid):\n    await db.gcal_mark_moved(eid, aid, 'x')\n"),
    ("автоперенос спрашивает гейт и режим чтения", "app/modules/schedule/gcal_auto.py",
     ('    return lic.feature_until("gcal") is not None and s is not None',
      "    return s is not None")),
    ("автоперенос спрашивает гейт и режим чтения", "app/modules/schedule/gcal_auto.py",
     (" and s is not None and s.state in (lst.ACTIVE, lst.GRACE)", "")),
    ("автоперенос спрашивает гейт и режим чтения", "app/modules/schedule/gcal_auto.py",
     ("    if not allowed():\n        return None\n    prev = request_user()", "    prev = request_user()")),
    ("отмена снимает только нетронутые", "app/db/gcal.py",
     ("   AND appt_sig = (SELECT {_APPT_SIG} FROM appointments WHERE id = {aid})\n", "")),
    ("отмена снимает только нетронутые", "app/db/gcal.py",
     ("   AND {free};", "   ;")),
    ("отмена снимает только нетронутые", "app/modules/schedule/gcal_auto.py",
     ("await db.delete_untouched(pid)", "await db.erase_patient(pid)")),
    ("отмена снимает только нетронутые", "app/modules/schedule/gcal_auto.py",
     "\nasync def _mut(db, i):\n    await db._execute('DELETE FROM appointments WHERE id = ?', i)\n"),
    # Подпись брони из вкладки: строка брони перестала её читать; бронь пачки вышла из-под booked_by.
    ("перенос из Google подписывает запись тем, кто перенёс", "app/db/events.py",
     ('actor=_BOOKER.get() or ("bot" if source == "bot" else "recepție"))',
      'actor="bot" if source == "bot" else "recepție")')),
    ("перенос из Google подписывает запись тем, кто перенёс", "app/modules/schedule/gcal_auto.py",
     ("        with db.booked_by(actor):\n            code, aid = await gcal._journal_add(body, pk.pid)\n",
      "        code, aid = await gcal._journal_add(body, pk.pid)\n")),
    # Ответ пациента ссылкой: код в лог — страница ответа открыта всякому, кто прочтёт лог.
    ("код и адрес ссылки ответа не попадают в лог", "app/core/plink_loop.py",
     ('        log.info("plink: issued %d codes", len(body["codes"]))',
      '        log.info("plink: issued %s", body["codes"])')),
    ("код и адрес ссылки ответа не попадают в лог", "app/core/plink_loop.py",
     ('        log.info("plink: issued %d codes", len(body["codes"]))',
      '        log.info(f"plink: issued {host}")')),
    # Писатель без права: в режиме чтения и после ухода с Premium отметки ставились бы дальше.
    ("ответ пациента в журнал: право, подпись и finally", "app/modules/schedule/plink.py",
     ("    if not plink_loop.allowed():\n        return False\n    if state not in RESULT:",
      "    if state not in RESULT:")),
    # Подпись фона не возвращена — следующий фоновый писатель подписался бы «pacient».
    ("ответ пациента в журнал: право, подпись и finally", "app/modules/schedule/plink.py",
     ("    finally:\n        set_request_user(prev)\n", "    finally:\n        pass\n")),
    # Без подписи — летопись подписал бы канал «recepție».
    ("ответ пациента в журнал: право, подпись и finally", "app/modules/schedule/plink.py",
     ("    set_request_user(PATIENT)\n    try:", "    try:")),
    # «Nu pot veni» — и программа сама отменила визит.
    ("ответ пациента ничего не отменяет и не переносит", "app/modules/schedule/plink.py",
     ("        await db.set_appt_call(aid, RESULT[state], via=VIA, actor=PATIENT[\"name\"], at=at)\n",
      "        await db.set_appt_call(aid, RESULT[state], via=VIA, actor=PATIENT[\"name\"], at=at)\n"
      "        await db.set_status(aid, \"cancelled\")\n")),
    ("ответ пациента ничего не отменяет и не переносит", "app/modules/schedule/plink.py",
     "\nasync def _shift(aid, when):\n    await db.move_appointment(aid, '', '', when)\n"),
    # Таблица ответов ушла из стирания — ответы стёртого пациента пережили бы его.
    ("таблица пациента без внешнего ключа — в стирании и выгрузке", "app/db/erasure.py",
     ('"sms_log", "sms_links",', '"sms_log",')),
    # … и из выгрузки по 195-му.
    ("таблица пациента без внешнего ключа — в стирании и выгрузке", "app/modules/patients/export.py",
     ('        "raspunsuri_link": await db.plink_patient_rows(pid),\n', '')),
    # Текст со ссылкой с врачом — тот же белый список, третий словарь.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ('    "ru": "{clinica}: вы записаны {ziua}, {data}, в {ora}.",',
      '    "ru": "{clinica}: вы записаны {ziua}, {data}, в {ora}, {medic}.",')),
    # ЯКОРЬ: словарь текста со ссылкой переименовали.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ("LINK_TEXTS = {", "LINK_TEXTS_ = {")),
    # Текст о свободном месте с услугой — тот же белый список.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ('    "ru": "{clinica}: место раньше — {ziua}, {data}, в {ora}. Перенести запись?",',
      '    "ru": "{clinica}: место раньше — {ziua}, {data}, в {ora}, {serviciu}. Перенести запись?",')),
    # Текст «mutata» с врачом.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ('    "ru": "{clinica}: запись перенесена — {ziua}, {data}, в {ora}. Не подходит — звоните {telefon}",',
      '    "ru": "{clinica}: запись перенесена — {ziua}, {data}, в {ora}, {medic}. Не подходит — звоните {telefon}",')),
    # ЯКОРЬ: словарь текста о месте переименовали.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ("OFFER_TEXTS = {", "OFFER_TEXTS_ = {")),
    # Час отказа от ссылки — числом в цикле: сдвинь окно — запасной текст поедет мимо.
    ("последний час окна — Detaliat без ссылки, час константой", "app/core/sms_loop.py",
     ("if local_now < win[1] - plan.LINK_LAST_HOUR:", "if local_now < win[1] - timedelta(hours=1):")),
    # Запасной текст — выбранный вариант, а не тот, на котором заперт текст со ссылкой.
    ("последний час окна — Detaliat без ссылки, час константой", "app/core/sms_loop.py",
     ("                variant = plan.DETALIAT\n", "                variant = s[ev][\"variant\"]\n")),
    # Телефон профиля как есть — сервер ответит link_bad, и ссылок не будет ни у кого.
    ("телефон и подпись клиники — серверу ссылок по его правилу", "app/core/plink_loop.py",
     ("wire.page_phone(eng.CLINIC_PHONE)", "(eng.CLINIC_PHONE or \"\").strip()")),
    ("телефон и подпись клиники — серверу ссылок по его правилу", "app/core/plink_loop.py",
     ("wire.page_label(_label())", "_label()")),
    ("телефон и подпись клиники — серверу ссылок по его правилу", "app/core/plink_loop.py",
     ("wire.visits_new, *t, wire.page_label(_label()),", "wire.visits_new, *t, _label(),")),
    # QR у стойки и проход SMS разом: у визита два кода.
    ("визиты с сервером сверяют под одним замком", "app/core/plink_loop.py",
     ("    async with _guard():\n        if _old():", "    if True:\n        if _old():")),
    ("визиты с сервером сверяют под одним замком", "app/core/plink_loop.py",
     ("async def _sync(", "async def _syncs(")),
    # врач поехал на сервер
    ("о визите серверу — только поля договора", "app/core/plink.py",
     ('"way": x["way"], "nr": x["nr"]} for x in items]}', '"way": x["way"], "nr": x["nr"], "medic": x.get("doctor")} for x in items]}')),
    ("о визите серверу — только поля договора", "app/core/plink.py",
     ('for k in ("code", "until", "ask_at", "way", "nr")}', 'for k in ("code", "until", "ask_at", "way", "nr", "name")}')),
    ("о визите серверу — только поля договора", "app/core/plink.py",
     ('{"until": x["until"], "lang": x["lang"], "ask_at": "",', '{**x, "until": x["until"], "lang": x["lang"], "ask_at": "",')),
    # стёртого пациента по-прежнему открывает номер в его телефоне
    ("стирание называет серверу номера телефонов", "app/db/erasure.py", ("    phones = await visit_forget_sql(", "    phones = await _nothing(")),
    ("стирание называет серверу номера телефонов", "app/db/erasure.py", ("    await visit_forget(pid,", "    await _nothing(pid,")),
    # поручение, вошедшее посреди стирания, пережило бы пациента
    ("пациента стирают под замком часов", "app/db/erasure.py", ("    async with _slot_lock():\n        await _delete(", "    if True:\n        await _delete(")),
    ("пациента стирают под замком часов", "app/db/erasure.py", ("    async with _slot_lock():\n        await _anonymize(", "    if True:\n        await _anonymize(")),
    # вид спрошен раньше замка: визит, состоявшийся между ними, стёрся бы вместе с фишей
    ("пациента стирают под замком часов", "app/db/erasure.py",
     ("    async with _slot_lock():\n        if await erasure_kind(pid) == ", "    kind = await erasure_kind(pid)\n    async with _slot_lock():\n        if kind == ")),
    # платёж со второго компьютера замка часов не берёт
    ("пациента стирают под замком часов", "app/db/erasure.py", ("await _delete(pid, _treated_sql(pid)):", "await _delete(pid):")),
    ("пациента стирают под замком часов", "app/db/erasure.py", ("_delete(pid, _treated_sql(pid), _touched_sql(pid))", "_delete(pid)")),
    ("пациента стирают под замком часов", "app/db/erasure.py", (" or not await import_untouched(pid)", "")),
    ("пациента стирают под замком часов", "app/modules/patients/pimport_api.py", ("await db.delete_untouched(pid)", "await db.delete_patient_fully(pid) or 1")),
    ("пациента стирают под замком часов", "app/modules/patients/routes.py", "\nasync def _mut(pid):\n    await db._delete(pid)\n"),
    # Текст ссылки на Plus с услугой, и словарь под другим именем.
    ("подстановки SMS — белый список", "app/core/sms_plan.py",
     ('"Daca nu puteti veni, anuntati-ne din timp. Multumim!"),\n    "ru"', '"Daca nu puteti veni, {serviciu}. Multumim!"),\n    "ru"')),
    ("подстановки SMS — белый список", "app/core/sms_plan.py", ("VISIT_TEXTS = {", "VISIT_TEXTS_ = {")),
    # Адрес без схемы: подсветка ссылки — на усмотрение телефона пациента.
    ("адрес ответа в SMS — со схемой https", "app/core/plink.py",
     ('return f"https://{host}/{code}" if', 'return f"{host}/{code}" if')),
    ("адрес ответа в SMS — со схемой https", "app/core/sms_plan.py",
     ('_LINK_RE = re.compile(r"^https://', '_LINK_RE = re.compile(r"^(https://)?')),
    ("адрес ответа в SMS — со схемой https", "app/core/plink_loop.py",
     ('return f"https://{DEFAULT_HOST}/{SAMPLE_CODE}"', 'return f"{DEFAULT_HOST}/{SAMPLE_CODE}"')),
    # Колокольчик: копия пошла к часам мимо закрытого списка.
    ("у часов — только поводы из закрытого списка", "app/core/notices.py",
     ('"copiile de rezervă", _backup_bell),', '"copiile de rezervă", _backup_bell, "_backup_bell"),')),
    # повод у часов полез в базу
    ("у часов — только поводы из закрытого списка", "app/core/notices.py",
     ("    lo = sms_loop.low()\n", "    lo = sms_loop.low() or db.notice_reads('x')\n")),
    # дверь часов собрана из событий
    ("у часов — только поводы из закрытого списка", "app/core/notices.py",
     ("for c in CAUSES if c.clock)", "for c in CAUSES + EVENTS if c.clock)")),
    # «Vrea mai devreme»: перенос перестал освобождать место — желающие его не увидят.
    ("место освобождают только отмена и перенос", "app/modules/schedule/routes.py",
     ('        await _freed(cur, "chain" if chain else "move", chain)\n', '        pass\n')),
    # Третья дверь мимо двух швов — место от «не пришёл».
    ("место освобождают только отмена и перенос", "app/modules/schedule/routes.py",
     "\nasync def _noshow_freed(cur):\n    await _freed(cur, 'noshow')\n"),
    ("место освобождают только отмена и перенос", "app/modules/schedule/desk.py",
     "\nasync def _wl(cur):\n    from ...core import waitlist\n    await waitlist.freed('d', '', None, 30, None, 'x')\n"),
    # Перенос по месту прямой правкой журнала — мимо проверок `_move_appt`.
    ("перенос по месту — только общим швом _move_appt", "app/modules/schedule/waitlist.py",
     "\nasync def _shift(aid, when):\n    await db.move_appointment(aid, '', '', when)\n"),
    # Второй перенос — в обход `move`.
    ("перенос по месту — только общим швом _move_appt", "app/modules/schedule/waitlist.py",
     "\nasync def _auto(aid):\n    from . import routes\n    await routes._move_appt(aid, '', '', '')\n"),
    # Волны SMS о месте переносят сами — мимо пробы и летописи `waitlist.move`.
    ("перенос по месту — только общим швом _move_appt", "app/modules/schedule/offer.py",
     "\nasync def _go(aid):\n    from . import routes\n    await routes._move_appt(aid, '', '', '')\n"),
    ("перенос по месту — только общим швом _move_appt", "app/modules/schedule/offer.py",
     "\nasync def _shift(aid, when):\n    await db.move_appointment(aid, '', '', when)\n"),
    # Автоперенос пропал из волн — якорь «переносит только pwait.move» молчал бы.
    ("перенос по месту — только общим швом _move_appt", "app/modules/schedule/offer.py",
     ('        code = await pwait.move(o["id"], inv["appt_id"], how=db.MOVED_AUTO)',
      '        code = await _move(o["id"], inv["appt_id"])')),
    # Напоминание взяло бы код предложения места: «хочу место» стало бы «приду».
    ("код подтверждения — только kind confirm, живые состояния — одним перечислением", "app/db/plink.py",
     ("AND l.kind = ? AND l.state IN", "AND l.state IN")),
    # код места прошёл бы под видом кода визита
    ("код подтверждения — только kind confirm, живые состояния — одним перечислением", "app/db/plink.py",
     ("if kind not in (LINK_CONFIRM, LINK_VISIT):\n        raise ValueError(kind)", "if not kind:\n        raise RuntimeError")),
    ("код подтверждения — только kind confirm, живые состояния — одним перечислением", "app/db/plink.py",
     ("_ANSWER_KINDS_SQL = \"('confirm','visit')\"", "_ANSWER_KINDS_SQL = \"('confirm','visit','offer')\"")),
    # «Nu, rămân» на предложение места — уведомление «пациент не придёт».
    ("код подтверждения — только kind confirm, живые состояния — одним перечислением", "app/db/plink.py",
     ("WHERE kind IN {_ANSWER_KINDS_SQL} AND state = 'no' AND", "WHERE state = 'no' AND")),
    # Живое состояние дописано в кортеж, но не в строку SQL.
    ("код подтверждения — только kind confirm, живые состояния — одним перечислением", "app/db/plink.py",
     ("LINK_LIVE = (LINK_OPEN, LINK_YES, LINK_NO, LINK_WANT)",
      "LINK_LIVE = (LINK_OPEN, LINK_YES, LINK_NO, LINK_WANT, LINK_STOP)")),
    ("код подтверждения — только kind confirm, живые состояния — одним перечислением", "app/db/waitlist.py",
     ("_INVITE_LIVE_SQL = \"('sent','want','no')\"", "_INVITE_LIVE_SQL = \"('sent','want')\"")),
    # «Всё, кроме отменённых» — «nu a venit» и «finalizată» стали бы желающими.
    ("кандидат на место — статус перечислением", "app/db/waitlist.py",
     ("WHERE a.doctor_id = ? AND a.status = 'confirmed' AND", "WHERE a.doctor_id = ? AND a.status <> 'cancelled' AND")),
    # Приглашения ушли из стирания — перенос стёртого пациента пережил бы его.
    ("таблица пациента без внешнего ключа — в стирании и выгрузке", "app/db/erasure.py",
     ('"slot_invites", "appointments")', '"appointments")')),
    # … и из выгрузки по 195-му.
    ("таблица пациента без внешнего ключа — в стирании и выгрузке", "app/modules/patients/export.py",
     ('        "locuri_eliberate": await db.waitlist_patient_rows(pid),\n', '')),
    # Путь стендов экрана переехал — правка там прошла бы посадку с `--no-stands`.
    ("стенды экрана: один список путей", "_build/scripts/dev.py",
     ('"bot/app/static/", "bot/app/core/layout*", ', '"bot/app/statik/", "bot/app/core/layout*", ')),
    ("стенды экрана: один список путей", "_build/scripts/dev.py",
     ('"bot/app/core/theme.py",', '"bot/app/core/theme_old.py",')),
    # Список переименован — правило сверяло бы пустоту.
    ("стенды экрана: один список путей", "_build/scripts/dev.py", ("STAND_SEEN = (", "STAND_PATHS = (")),
    # Посадка сверяет правку со своей копией путей, а не со списком.
    ("стенды экрана: один список путей", "_build/scripts/dev.py",
     ('"--", *STAND_SEEN, cwd=cwd)', '"--", "frontend/", "shell/", cwd=cwd)')),
    # Edge стенда снова с прокси системы — смена сети Windows держит его запросы до 2 с.
    ("Edge стендов — без прокси", "_build/scripts/odo_shots.py", ('        "--no-proxy-server",\n', '')),
    ("Edge стендов — без прокси", "_build/scripts/glass_shots.py", ('"--no-proxy-server", ', '')),
    # Новый пускач Edge без флага: списка файлов у правила нет, оно обязано увидеть его само.
    ("Edge стендов — без прокси", "_build/scripts/perm_gate.py",
     '\ndef _mut_edge(edge):\n    return [edge, "--headless=new", "about:blank"]\n'),
    # Флаг headless ушёл в имя — правило не нашло бы ни одного запуска и позеленело.
    ("Edge стендов — без прокси", "_build/scripts/odo_shots.py",
     ('edge, "--headless=new", f"--remote', 'edge, HEADLESS, f"--remote')),
    # «Ce e nou»: значок, право и адрес пункта — из программы, а не придуманы; текст — простой, в потолках.
    ("«Ce e nou»: запись", "app/noutati.json", ('"icon": "full-in"', '"icon": "fullscreen"')),
    ("«Ce e nou»: запись", "app/noutati.json", ('"perm": "schedule_all"', '"perm": "schedule-all"')),
    ("«Ce e nou»: запись", "app/noutati.json", ('"where": "/admin/medici"', '"where": "/admin/doctori"')),
    ("«Ce e nou»: запись", "app/noutati.json", ('"title": "Ecran complet"', '"title": "Ecran complet \u2192"')),
    ("«Ce e nou»: запись", "app/noutati.json", ('"title": "Medici pe ecran"', '"title": "<b>Medici</b> pe ecran"')),
    ("«Ce e nou»: запись", "app/noutati.json", ('în «Programări»"', 'în «Programări»."')),
    ("«Ce e nou»: запись", "app/noutati.json", ('"date": "2026-12-18"', '"date": "18.12.2026"')),
    ("«Ce e nou»: запись", "app/noutati.json", ('"version": "2.31.0"', '"version": "2.31"')),
    ("«Ce e nou»: запись", "app/noutati.json", ('"perm": null', '"perm": null, "extra": 1')),
    ("«Ce e nou»: запись", "app/noutati.json", "\n,"),
    # потолки читаются из noutati.py: тот же предел, что у окна и описания выпуска
    ("«Ce e nou»: запись", "app/core/noutati.py", ("TITLE_MAX = 40", "TITLE_MAX = 12")),
    ("«Ce e nou»: запись", "app/core/noutati.py", ("ITEMS_MAX = 8", "ITEMS_MAX = 7")),
    # якоря: карта экранов и словарь значков пропали — правило не позеленеет над пустотой
    ("«Ce e nou»: запись", "_build/scripts/screen_map.py", ("FLAG = {", "FLAGS = {")),
    ("«Ce e nou»: запись", "app/core/icons.py", ("_I = {", "_ICONS = {")),
    # Шифрование приложения: каждая из этих правок открывает поручение чужой посылке или выносит ключ наружу.
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     ('"chei": Kind(True, 256, 16 * 1024)', '"chei": Kind(False, 256, 16 * 1024)')),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     ('    if KINDS[kind].auth != (sender is not None):\n        raise SealError("sender")\n', "")),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py", ("sender_key=sender, ", "")),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     ("ct: str, *, phone: str, phone_pk: str, s: int = 1) -> dict:", 'ct: str, *, phone: str, phone_pk: str = "", s: int = 1) -> dict:')),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     "\ndef _mut(k, enc, ct):\n    from Cryptodome.Protocol import HPKE\n"
     "    return HPKE.new(receiver_key=k, enc=enc, aead_id=1).unseal(ct)\n"),
    ("поручение вскрывается только ключом телефона", "app/core/plink.py", "\nfrom Cryptodome.Protocol import HPKE as _h\n"),
    ("поручение вскрывается только ключом телефона", "app/core/app_keys.py", "\nfrom Cryptodome.Protocol import HPKE as _h\n"),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     ('bind("porunca", clinic, key.kid, id, phone, s), enc, ct, _public(phone_pk))', 'bind("porunca", clinic, key.kid, id, phone, s), enc, ct)')),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     ('"porunca": Kind(True, 512, 4096)', '"porunca": Kind(False, 512, 4096)')),
    ("поручение вскрывается только ключом телефона", "app/core/plink_loop.py",
     "\ndef _mut(app_key, k, b, e, c):\n    return app_key._open('cerere', k, b, e, c)\n"),
    ("поручение вскрывается только ключом телефона", "app/core/plink_loop.py",
     "\nfrom . import app_key as _ak\ndef _mut(k, b, e, c):\n    return _ak._open('cerere', k, b, e, c)\n"),
    ("поручение вскрывается только ключом телефона", "app/core/plink.py", "\nfrom Cryptodome.Protocol.HPKE import new as _n\n"),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     ("_cipher(kind, key.sk, sender, info, enc_raw)", '_cipher("cerere", key.sk, None, info, enc_raw)')),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py",
     ("    return HPKE.new(receiver_key=receiver", "    sender = None\n    return HPKE.new(receiver_key=receiver")),
    ("поручение вскрывается только ключом телефона", "app/core/plink_loop.py", "\nfrom .app_key import _open as _o\n"),
    ("ключ и содержимое не выходят в лог", "app/core/app_key.py", "\nimport logging\n"),
    ("ключ и содержимое не выходят в лог", "app/core/app_key.py", "\nfrom logging import getLogger as _g\n"),
    ("ключ и содержимое не выходят в лог", "app/core/app_key.py",
     ('raise SealError("json") from None', "raise SealError(plain) from None")),
    ("ключ и содержимое не выходят в лог", "app/core/app_key.py",
     ("field(repr=False, compare=False)", "field(compare=False)")),
    # якоря: модуль или дверь поручения переименованы — правило не зеленеет над пустотой
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py", ("def open_porunca(", "def open_order(")),
    ("поручение вскрывается только ключом телефона", "app/core/app_key.py", ("KINDS = Mapp", "SORTS = Mapp")),
    # заявки пациентов из приложения
    ("заявки: в лог уходят только слова", "app/core/app_loop.py",
     ('log.warning("app: parcel failed: %s", type(e).__name__)', 'log.warning("app: parcel failed: %r", e)')),
    ("заявки: в лог уходят только слова", "app/core/cereri.py",
     ('log.warning("cereri: request not accepted: %s", wire.word(why))', 'log.warning("cereri: %s", body)')),
    ("заявки: в лог уходят только слова", "app/core/cereri.py",
     ('log.warning("cereri: request not opened")', 'log.exception("cereri: request not opened")')),
    ("заявки: в лог уходят только слова", "app/core/app_wire.py", "\ndef _mut(body):\n    raise ValueError(body)\n"),
    ("заявки: в лог уходят только слова", "app/db/cereri.py", "\ndef _mut(r):\n    print(r)\n"),
    ("заявки видят директор и регистратура", "app/core/auth.py", ("ROLE_MEDIC: set(),", "ROLE_MEDIC: {PERM_CERERI},")),
    ("заявки видят директор и регистратура", "app/core/auth.py", ("PERM_PLACES, PERM_CERERI}", "PERM_PLACES}")),
    ("таблицу заявок пишет db/cereri.py", "app/modules/schedule/tel_orders.py",
     ("            async with cereri._desk:\n                yield None\n", "            yield None\n")),
    ("таблицу заявок пишет db/cereri.py", "app/db/erasure.py",
     "\nasync def _mut():\n    await _execute('DELETE FROM cereri')\n"),
    ("таблицу заявок пишет db/cereri.py", "app/core/notices.py",
     "\nasync def _mut(i):\n    await db.cerere_set(i, 0, 'refuzat', '')\n"),
    ("таблицу заявок пишет db/cereri.py", "app/db/cereri.py", ("async def cerere_bind(", "async def cerere_tie(")),
    ("заявка сперва в базе, потом ответ", "app/core/cereri.py",
     ("    return None\n\n\ndef _bad(", "    return {'st': wire.ST_OPEN}\n\n\ndef _bad(")),
    ("заявка сперва в базе, потом ответ", "app/core/app_loop.py",
     ("        await _work(link)\n        past = await _answers(direct, link)\n",
      "        past = await _answers(direct, link)\n        await _work(link)\n")),
    ("заявка сперва в базе, потом ответ", "app/core/cereri.py",
     "\nasync def _mut(link, i):\n    await link.call(wire.answer, [{'id': i, 'st': 'open'}])\n"),
    ("ключ приложения на другой компьютер", "app/core/app_loop.py",
     ("(why := await _announce(t, key)) != wire.OK:\n        return why, _far(why)", "(why := await _announce(t, key, take_over=True)) != wire.OK:\n        return why, _far(why)")),
    ("ключ приложения на другой компьютер", "app/core/app_loop.py",
     ("        outcome, _run[\"wait\"] = await _pass()\n", "        outcome, _run[\"wait\"] = await _pass()\n        await take_over('')\n")),
    ("ключ приложения на другой компьютер", "app/core/cereri.py",
     "\nasync def _mut(link, k):\n    await link.call(wire.key, k.kid, k.pk, [], take_over=True)\n"),
    ("новый компьютер узнаёт о разделе заявок", "app/core/app_loop.py",
     ('            await _seen_put(body["cereri"])\n        if code', '            pass\n        if code')),
    ("новый компьютер узнаёт о разделе заявок", "app/core/app_loop.py",
     ('            await _each("seen", {"rez": body["rez"]})\n    return code', '            pass\n    return code')),
    ("новый компьютер узнаёт о разделе заявок", "app/core/app_loop.py",
     ("return await _denied(outcome, body), _far(outcome)", "return outcome, _far(outcome)")),
    ("новый компьютер узнаёт о разделе заявок", "app/core/app_wire.py",
     (', **({"cereri": cer} if cer else {})', "")),
    ("приём заявок не стартует в режиме восстановления", "app/main.py",
     ("    seed_rows = _seed_rows()\n", "    app_loop.start_async()\n    seed_rows = _seed_rows()\n")),
    ("приём заявок не стартует в режиме восстановления", "app/main.py", ("    app_loop.start_async()\n", "")),
    # экран заявок
    ("маршруты заявок закрыты правом", "app/modules/cereri/routes.py", ("require(request, PERM_CERERI)", "require(request)")),
    ("маршруты заявок закрыты правом", "app/modules/cereri/api.py",
     ("api_require(request, PERM_CERERI)) is not None:\n        return deny\n    d = ", "api_require(request, PERM_SETTINGS)) is not None:\n        return deny\n    d = ")),
    ("маршруты заявок закрыты правом", "app/modules/cereri/api.py",
     ("api_require(request, PERM_CERERI)) is not None:\n        return deny\n    b = ", "api_require(request)) is not None:\n        return deny\n    b = ")),
    ("маршруты заявок закрыты правом", "app/modules/cereri/api.py",
     ("api_require(request, PERM_CERERI)) is not None:\n        return deny\n    if (rev", "api_require(request)) is not None:\n        return deny\n    if (rev")),
    ("маршруты заявок закрыты правом", "app/modules/schedule/api.py",
     ("api_require(request, PERM_CERERI)) is not None:\n        return deny\n    r = await cereri.una", "api_guard(request)) is not None:\n        return deny\n    r = await cereri.una")),
    ("маршруты заявок закрыты правом", "app/modules/schedule/api.py",
     ("            if (deny := api_require(request, PERM_CERERI)) is not None:\n                return deny\n            code, stands = await _record_cerere", "            code, stands = await _record_cerere")),
    ("визит из заявки создаётся только внутри", "app/modules/schedule/api.py",
     ("    async with cereri.booking(c[\"id\"], c[\"rev\"]) as b:\n", "    await _record(body, hold)\n    async with cereri.booking(c[\"id\"], c[\"rev\"]) as b:\n")),
    ("кнопка перевода приёма видна там же", "app/modules/cereri/api.py", (" and client_is_local(request)\n", "\n")),
    ("кнопка перевода приёма видна там же", "app/modules/cereri/api.py", ("can(me, PERM_USERS)", "can(me, PERM_CERERI)")),
    ("кнопка перевода приёма видна там же", "app/modules/cereri/api.py",
     "\n@router.post('/api/settings/app-here')\nasync def _mut(request):\n    return api_require(request, PERM_USERS)\n"),
    ("визит из заявки создаётся только внутри", "app/modules/schedule/api.py", ("    async with cereri.booking(", "    async with cereri.held(")),
    ("заявку подписывает вошедший", "app/modules/cereri/api.py",
     ("(request_user() or {}).get(\"name\", \"\")", "str(b.get(\"by\") or \"\")")),
    ("заявку подписывает вошедший", "app/modules/schedule/api.py",
     ("appt_id, (request_user() or {}).get(\"name\", \"\")", "appt_id, _s(body, \"by\")")),
    ("второй визит по той же заявке", "app/modules/schedule/api.py",
     ('        stands = await cereri.visit(c["id"])\n', "        stands = None\n")),
    ("слова о бронях при переводе приёма", "app/modules/settings/phones.py", ("db._actor_now(), app_phones.shown())", "db._actor_now())")),
    ("запрос запрета телефона записан в базу", "app/core/cereri.py", ("        await db.cerere_blocking(id)\n", "")),
    # «Acces de pe telefon»
    ("код, числа и ключи не выходят в лог", "app/core/app_phones.py", ('log.warning("phones: link stopped: %s", why)', 'log.warning("phones: %s", p.code)')),
    ("код, числа и ключи не выходят в лог", "app/core/app_phones.py", ("@dataclass(repr=False)", "@dataclass")),
    ("код, числа и ключи не выходят в лог", "app/core/app_phones.py", ('_drop(p, REFUSED, "step")', "_drop(p, REFUSED, p.pk)")),
    ("код, числа и ключи не выходят в лог", "app/modules/settings/phones.py", "\ndef _mut(b):\n    print(b)\n"),
    ("своё число одно и после обязательства", "app/core/app_phones.py",
     ("if p.state == SENT and not p.nc_sent:", "if not p.nc_sent:")),
    ("своё число одно и после обязательства", "app/core/app_phones.py",
     ("p.nc = p.nc or secrets.token_bytes(NONCE)", "p.nc = secrets.token_bytes(NONCE)")),
    ("своё число одно и после обязательства", "app/core/app_phones.py",
     ("not hmac.compare_digest(commitment(p.lid, p.clinic_pk, p.pk, raw), p.com)", "not p.com")),
    ("своё число одно и после обязательства", "app/core/app_phones.py",
     "\nasync def _mut(link):\n    await db.app_phone_add('t', uid='', role='', name='', pk='', kid='', label='', by='')\n"),
    ("своё число одно и после обязательства", "app/core/app_phones.py", "\ndef _mut(p, got):\n    p.pk = got['pk']\n"),
    ("врачу долгов не дают", "app/core/app_keys.py", ("        out.append(ZI + mine)\n", "        out += [ZI + mine, CONT]\n")),
    ("врачу — только свой журнал", "app/core/app_keys.py", ("        out.append(ZI + mine)\n", "        out += [ZI + d for d in eng.DOCTORS]\n")),
    ("врач без карточки — без журналов", "app/core/app_keys.py", ("    if mine is None:\n        out +=", "    if not mine:\n        out +=")),
    ("касса — только с правом на деньги", "app/core/app_keys.py",
     ("if auth.can(user, perm)]", "if perm == auth.PERM_MONEY or auth.can(user, perm)]")),
    ("заявки — только со своим правом", "app/core/app_keys.py",
     ("if auth.can(user, perm)]", "if perm == auth.PERM_CERERI or auth.can(user, perm)]")),
    ("сперва файл ключей, потом база", "app/core/app_phones.py",
     ("    if not await db.app_phone_off(r[\"id\"], sent=sent):\n        return False\n", "    return True\n")),
    ("сперва файл ключей, потом база", "app/core/app_phones.py",
     ('    if not await app_people.oprit(om, "") and not await', '    await db.app_people_off(om)\n    if not await app_people.oprit(om, "") and not await')),
    ("людей с телефоном пишет db/app_people.py", "app/db/erasure.py", "\nasync def _mut():\n    await _execute('DELETE FROM app_people')\n"),
    ("людей с телефоном пишет db/app_people.py", "app/core/cereri.py", "\nasync def _mut(i):\n    await db.app_people_off(i)\n"),
    ("людей с телефоном пишет db/app_people.py", "app/core/app_people.py", "\nasync def _mut(i):\n    await db.app_people_add(i, i)\n"),
    ("список уходит из одного места", "app/core/app_phones.py", ("        if not _asteapta():\n", "        if True:\n")),
    ("список уходит из одного места", "app/core/app_phones.py", "\nasync def _mut(link):\n    await app_people.trimite(link, [])\n"),
    ("список уходит из одного места", "app/core/app_phones.py", ("in auth.phone_people() or () if u[\"id\"] == uid", "in auth.rez_people() or () if u[\"id\"] == uid")),
    ("таблицу телефонов пишет db/app_phones.py", "app/db/app_phones.py", ("ON CONFLICT(id) DO NOTHING", "ON CONFLICT(id) DO UPDATE SET pk = excluded.pk")),
    ("таблицу телефонов пишет db/app_phones.py", "app/db/app_phones.py",
     "\nasync def _mut(i, k):\n    await _execute('UPDATE app_phones SET pk = ? WHERE id = ?', k, i)\n"),
    ("таблицу телефонов пишет db/app_phones.py", "app/db/erasure.py", "\nasync def _mut():\n    await _execute('DELETE FROM app_phones')\n"),
    ("таблицу телефонов пишет db/app_phones.py", "app/core/cereri.py", "\nasync def _mut(i):\n    await db.app_phone_off(i)\n"),
    ("врач — только со своей карточкой", "app/core/auth.py",
     ('u["role"] == ROLE_MEDIC and schedule_scope(u, eng.DOCTORS)]', 'u["role"] == ROLE_MEDIC]')),
    ("врач — только со своей карточкой", "app/core/auth.py", "\nPERM_REZ = 'rez'\n"),
    ("условия — до кода", "app/modules/settings/phones.py",
     ('    if body.get("ack") != ACK_DATE:\n        return await _reply(request, "phone_ack", False, "ack", 422)\n', "")),
    ("условия — до кода", "app/modules/settings/phones.py",
     ('    if (await api_body(request) or {}).get("yes") is not True:\n        return await _reply(request, "bad_set", False, "yes", 422)\n', "")),
    ("каждый адрес — директору", "app/modules/settings/phones.py",
     ("if not can(current_user(request), PERM_USERS):", "if not can(current_user(request), auth.PERM_CERERI):")),
    ("каждый адрес — директору", "app/modules/settings/phones.py",
     ('    if (deny := local_only(request, words="phone_local")) is not None:\n        return deny\n    if (deny := _closed(request)) is not None:\n'
      '        return deny\n    on = ', "    if (deny := _closed(request)) is not None:\n        return deny\n    on = ")),
    ("каждый адрес — директору", "app/modules/settings/phones.py",
     ('    if (deny := _closed(request)) is not None:\n        return deny\n    return msg_json(True, data=await _data(request))',
      "    return msg_json(True, data=await _data(request))")),
    ("каждый адрес — директору", "app/modules/settings/phones.py",
     ('    if (deny := local_only(request, words="phone_local")) is not None:\n        return deny\n    if (deny := _closed(request)) is not None:\n'
      '        return deny\n    code = await app_phones.remove', "    if (deny := _closed(request)) is not None:\n        return deny\n"
      "    code = await app_phones.remove")),
    ("в режиме чтения закрыть доступ можно", "app/core/license_state.py", (' "/api/settings/phones/{pid}/lost",', "")),
    ("в режиме чтения закрыть доступ можно", "app/core/license_state.py",
     ('"/api/settings/phones/copy", ', '"/api/settings/phones/copy", "/api/settings/phones/copy/keys", ')),
    ("в режиме чтения закрыть доступ можно", "app/core/app_copy.py",
     ("    link, code = await app_loop.ready()\n", "    link, code = (_run[\"link\"], \"\") if _run[\"link\"] else await app_loop.ready()\n")),
    ("каждый адрес — директору", "app/modules/settings/phones.py", ('"/api/settings/phones/keep"', '"/api/settings/telefoane/keep"')),
    # копия для телефонов сотрудников
    ("имеет три триггера", "app/db/copie.py",
     ('    "anamneza": (("p", "{r}.patient_id"),),\n', '')),
    ("имеет три триггера", "app/db/copie.py",
     ('    "appt_calls": (("a", ', '    "appt_call": (("a", ')),
    ("имеет три триггера", "app/db/copie.py",
     ('"upd": "UPDATE", ', '')),
    ("имеет три триггера", "app/core/app_cards.py",
     "\n\ndef _mut(con):\n    return con.execute('SELECT state FROM perio WHERE patient_id = 1')\n"),
    ("имеет три триггера", "app/core/app_cards.py",
     '\n\nasync def _mut(pid):\n    return await db.get_patient(pid)\n'),
    ("`INSERT OR REPLACE` в таблицу карточки", "app/db/records.py",
     "\n\nasync def _mut(pid):\n    await _execute('INSERT OR REPLACE INTO anamneza(patient_id) VALUES(?)', pid)\n"),
    ("`INSERT OR REPLACE` в таблицу карточки", "app/db/teeth.py",
     "\n\nasync def _mut(pid):\n    await _execute('REPLACE INTO teeth(patient_id, tooth) VALUES(?, 11)', pid)\n"),
    ("пометка снимается только по квитанции", "app/core/app_copy.py",
     ('if not left for i in got]', 'for i in got]')),
    ("пометка снимается только по квитанции", "app/core/app_copy.py",
     ('    _done({b.of[i][0] if i in b.of else b.gone[i] for i in ok if i in b.of or i in b.gone})\n',
      '    _done({x[0] for x in b.of.values()} | set(b.gone.values()))\n')),
    ("пометка снимается только по квитанции", "app/core/app_copy.py",
     ('    _leave(failed)\n', '    _leave(failed)\n    _done(failed)\n')),
    ("пометка снимается только по квитанции", "app/core/app_copy.py",
     ('async def _post(link: app_loop.Link, b: Batch, **net) -> bool:\n',
      'async def _post(link: app_loop.Link, b: Batch, **net) -> bool:\n    await db.copy_release([1])\n')),
    ("пометка снимается только по квитанции", "app/core/app_copy.py",
     "\n\nasync def _mut():\n    await db._execute('DELETE FROM copy_dirty')\n"),
    ("нет IDNP, адреса", "app/core/app_cards.py",
     ('"p.name, p.phone, p.birth_date, p.birth_year FROM', '"p.name, p.phone, p.idnp, p.birth_date, p.birth_year FROM')),
    ("нет IDNP, адреса", "app/core/app_cards.py",
     ('"p.name, p.phone, p.birth_date, p.birth_year FROM', '"p.name, p.phone, p.address, p.birth_date, p.birth_year FROM')),
    ("нет IDNP, адреса", "app/core/app_cards.py",
     "\n\ndef _mut(con):\n    return con.execute('SELECT * FROM patients')\n"),
    ("правку замечают за две секунды", "app/core/app_copy.py",
     ('        if calm >= CALM or busy >= LONGEST:\n            calm = busy = 0\n            app_loop.wake()\n', '        if calm >= CALM or busy >= LONGEST:\n            calm = busy = 0\n')),
    ("правку замечают за две секунды", "app/core/app_copy.py",
     ('CALM = 2', 'CALM = 60')),
    ("правку замечают за две секунды", "app/core/app_copy.py",
     ('        _reset(on=True, owe=False, stare=PRIMA, at=None)\n        _ask()\n        _watching(True)\n', '        _reset(on=True, owe=False, stare=PRIMA, at=None)\n        _ask()\n')),
    ("правку замечают за две секунды", "app/engine.py",
     ('    CLINIC_REV += 1\n    try:\n        apply_config(cfg)\n', '    try:\n        apply_config(cfg)\n')),
    ("правку замечают за две секунды", "app/engine.py",
     ('    try:\n        apply_config(cfg)\n    finally:\n        CLINIC_REV += 1', '    apply_config(cfg)\n    CLINIC_REV += 1')),
    ("откат ключей — своим словом", "app/core/app_copy.py", ("predmet in bad)", "predmet in _bad)")),
    ("откат ключей — своим словом", "app/core/app_copy.py", ("queue, bad = set(_queue).union(list(_walk)), list(_bad)", "queue, bad = _queue.union(list(_walk)), list(_bad)")),
    ("откат ключей — своим словом", "app/core/app_copy.py", ('for k, v in list(_lost))])}', 'for k, v in _lost)])}')),
    ("откат ключей — своим словом", "app/core/app_copy.py",
     ("code = app_keys.STALE if str(e) == app_keys.STALE else KEY_FAIL", "code = KEY_FAIL")),
    ("откат ключей — своим словом", "app/core/app_copy.py",
     ("    if app_keys.intors():\n        raise KeyProblem(app_keys.STALE)\n", "")),
    ("день без визитов стирается", "app/core/app_cards.py",
     ('"viz": viz} if viz else None', '"viz": viz}')),
    ("день без визитов стирается", "app/core/app_copy.py",
     ('            _sent.pop(item, None)\n            _recent', '            _recent')),
    ("триггеры сняты до шагов схемы", "app/db/schema.py",
     ('    await copy_unhook()\n', '')),
    ("триггеры сняты до шагов схемы", "app/db/schema.py",
     ('    await copy_unhook()\n    await db._CONN.executescript(SQLITE_SCHEMA)\n', '    await db._CONN.executescript(SQLITE_SCHEMA)\n    await copy_unhook()\n')),
    ("триггеры сняты до шагов схемы", "app/core/app_copy.py",
     ('        await _remember()\n        await db.copy_hook()\n', '        await _remember()\n    await db.copy_hook()\n')),
    ("в лог уходят вид и слово", "app/core/app_copy.py",
     ('log.warning("copy: card not built: %s %s", vid, type(e).__name__)', 'log.warning("copy: card not built: %s %s", vid, e)')),
    ("в лог уходят вид и слово", "app/core/app_copy.py",
     ('mark not planned: %s %s", k, type(e).__name__)', 'mark not planned: %s %s", (k, v), type(e).__name__)')),
    ("в лог уходят вид и слово", "app/core/app_copy.py",
     ('log.warning("copy: card refused: %s %s", item[1], r["code"])', 'log.warning("copy: card refused: %s %s", item, r["code"])')),
    ("в лог уходят вид и слово", "app/core/app_cards.py",
     '\n\ndef _mut(row):\n    print(row)\n'),
    ("в лог уходят вид и слово", "app/core/app_copy.py", ("vid, wire.word(e.args[0]))", "vid, body)")),
    ("долг — тем же запросом, что в фише", "app/core/app_cards_fisa.py",
     ("con.execute(db.finance.FINANCE_SQL, (pid,))", 'con.execute("SELECT SUM(price_mdl), 0 FROM plan_items WHERE patient_id = ?", (pid,))')),
    ("долг — тем же запросом, что в фише", "app/db/finance.py", ("await _fetch(FINANCE_SQL, pid)", 'await _fetch("SELECT 0 AS charged, 0 AS paid")')),
    ("долг — тем же запросом, что в фише", "app/core/app_cards_fisa.py",
     ('"cont": True if has_money(con, pid) else None}', '"cont": True}')),
    ("долг — тем же запросом, что в фише", "app/core/app_cards_fisa.py",
     ('"cont": True if has_money(con, pid) else None}', '"cont": True if has_money(con, pid) else None, "datorie": 0}')),
    ("имеет три триггера", "app/core/app_cards_fisa.py", "\n\nasync def _mut(pid):\n    return await db.finance.payments(pid)\n"),
    ("не ждёт сети дольше двух секунд", "app/core/app_copy.py", ("STOP = 2.0", "STOP = 20.0")),
    ("лежит ли она на сервере", "app/core/app_copy.py",
     ('type(e).__name__)\n        return True\n\n\nasync def ecran', 'type(e).__name__)\n        return False\n\n\nasync def ecran')),
    ("лежит ли она на сервере", "app/core/app_copy.py",
     ("            return con.execute(\"SELECT 1 FROM copy_state WHERE key = ? UNION ALL SELECT 1 FROM schema_meta WHERE key = ? AND value = ''\",\n"
      "                               (db.COPY_HERE, STEARSA)).fetchone() is not None\n",
      "            return bool(_run[\"on\"] or _run[\"owe\"] or db.COPY_HERE is None)\n")),
    ("лежит ли она на сервере", "app/modules/patients/acord.py", ("app_copy.la_server()", "app_copy.status()[\"on\"]")),
    ("опцию и согласие помнят", "app/core/app_copy.py",
     ("    if said is not None:\n        _zis.update(", "    if said is None or not _run[\"on\"]:\n        return\n    if said is not None:\n        _zis.update(")),
    ("стёрта — после ответа сервера", "app/core/app_copy.py",
     ("_acum() if outcome == wire.OK and body[\"stare\"] == OPRITA else \"\"", "_acum()")),
    ("стёрта — после ответа сервера", "app/core/app_copy.py", ("        if said[\"stare\"] == OPRITA and _run[\"on\"] is False", "        if _run[\"on\"] is False")),
    ("стёрта — после ответа сервера", "app/core/app_copy.py", ("            await db.del_meta(STEARSA)\n", "")),
    ("не ждёт сети дольше двух секунд", "app/core/app_copy.py",
     ("await asyncio.wait_for(_last(link, cards.today().isoformat()), STOP)", "await _last(link, cards.today().isoformat())")),
    ("не ждёт сети дольше двух секунд", "app/core/app_copy.py", ("await _post(link, b, timeout=STOP)", "await _post(link, b)")),
    ("не ждёт сети дольше двух секунд", "app/main.py", ("    await app_copy.inchide()\n", "")),
    # Отметка места после переноса — рассылка между двумя записями шлёт напоминание о часе, который назовёт «mutată».
    ("«занял место» — одной записью", "app/modules/schedule/waitlist.py", ('won={"offer": offer_id', 'done={"offer": offer_id')),
    ("«занял место» — одной записью", "app/modules/schedule/routes.py", ("minutes=minutes, won=won,", "minutes=minutes, won=None,")),
    ("«занял место» — одной записью", "app/modules/schedule/offer.py",
     "\nasync def _mut(won, a):\n    await db._script(db.invite_won_sql(won, a['id'], a['patient_id'], a['starts_at']))\n"),
    # Дверь, потерявшая «было», молча перебивает правку другого компьютера.
    ("несут «было» до базы", "app/modules/schedule/api.py", ("warn_past=True, was=_was(body))", "warn_past=True)")),
    ("несут «было» до базы", "app/modules/schedule/routes.py",
     ('was={**(was or {}), "status": cur["status"]})', "was=None)")),
    ("несут «было» до базы", "app/modules/schedule/waitlist.py",
     ('was={"starts_at": a["starts_at"], "doctor_id": a["doctor_id"]},', "")),
    # Новая дверь фиши и прежняя, вернувшаяся к `_owned`: обе вернули бы имя стёртому пациенту.
    ("обезличенной фише не дописывают", "app/modules/patients/api.py",
     "\n@router.post('/api/patients/{pid}/mut')\nasync def api_mut(request: Request, pid: int):\n    return await _owned(pid)\n"),
    ("обезличенной фише не дописывают", "app/modules/patients/api.py",
     ("async def _writable(pid: int):", "async def _writeable(pid: int):")),
    # Импорт, Google и окно записи сводятся к одной двери базы; новая дверь заказа или склада без вопроса — та же дыра.
    ("двери вне фиши спрашивают базу", "app/db/slots.py",
     ('f"SELECT 1 FROM patients WHERE id = ? AND {ERASED_SQL}"', '"SELECT 1 FROM patients WHERE id = ? AND 0"')),
    ("двери вне фиши спрашивают базу", "app/db/pimport.py", (" AND NOT {ERASED_SQL}", "")),
    ("двери вне фиши спрашивают базу", "app/db/pimport.py",
     "\nasync def _mut(pid, v):\n    await _execute('UPDATE patients SET notes = ? WHERE id = ?', v, pid)\n"),
    ("двери вне фиши спрашивают базу", "app/core/lab.py",
     "\nasync def _mut(pid, body):\n    await db.log_event(pid, 'lab', body['note'])\n"),
    ("двери вне фиши спрашивают базу", "app/modules/schedule/gcal.py",
     ('    if db.is_erased(await db.get_patient(a["patient_id"])):\n        return "gc_patient"\n', "")),
    # Своя транзакция на соединении журнала подтвердила бы чужую, внутри которой зовут перенос.
    ("внутри чужой транзакции", "app/db/conn.py", ('raw.execute("SAVEPOINT dp_script")', 'raw.execute("BEGIN IMMEDIATE")')),
    ("внутри чужой транзакции", "app/db/schedule.py",
     "\nasync def _mut(sql):\n    await db._CONN.executescript(sql)\n"),
    ("двери вне фиши спрашивают базу", "app/db/patients.py",
     ('birth_year = ? WHERE id = ? AND NOT {ERASED_SQL}"', 'birth_year = ? WHERE id = ?"')),
    # Сохранение, ждавшее замка стирания, и SMS из уже прочитанной очереди вернули бы стёртое.
    ("двери вне фиши спрашивают базу", "app/db/docs.py", ("if await patient_gone(pid):", "if False:")),
    ("двери вне фиши спрашивают базу", "app/core/sms_loop.py",
     ("is not None or await db.patient_gone(patient_id):", "is not None:")),
    ("двери вне фиши спрашивают базу", "app/db/plink.py", (" AND NOT {ERASED_SQL}", "")),
    ("исход дня — не раньше дня визита", "app/modules/schedule/routes.py", ("day_end=day_end,", "")),
    ("исход дня — не раньше дня визита", "app/db/schedule.py", ("status in DAY_STATUSES and", "status in ('done',) and")),
    ("экраны журнала шлют «было»", "_frontend/features/schedule/chair.ts", ("{ to, was }", "{ to }")),
    ("экраны журнала шлют «было»", "_frontend/features/schedule/dash.ts",
     ("{ ...body, was })),", "{ ...body })),")),
    # Второе соединение рядом с картотекой: курсор между заданиями и индекс, которого не прочтёт копия.
    ("одно задание потока базы", "app/db/conn.py",
     ("    return [_rowdict(r) for r in await _run(sql, args, lambda cur: cur.fetchall(), commit=False)]",
      "    cur = await db._CONN.execute(sql, args)\n    return [_rowdict(r) for r in await cur.fetchall()]")),
    ("одно задание потока базы", "app/db/conn.py",
     ("async def _run(", "async def _run(sql, args, take, commit=True):\n    return await db._CONN.execute(sql, args)\n\n\nasync def _run_old(")),
    ("курсор читает только conn.py", "app/db/stock.py",
     ('            if (await _fetch(_TC_LIVE, plan_item_id))[0]["n"]:',
      '            if (await (await db._CONN.execute(_TC_LIVE, (plan_item_id,))).fetchone())[0]:')),
    ("в индексах нет своих функций базы", "app/db/schema.py",
     ("ix_patients_tel ON patients(tel_key)", "ix_patients_tel ON patients(dp_phone(phone))")),
    ("режим чтения: забираются только поручения", "app/core/app_loop.py", ("    t = target()\n    if t is None:\n        await _late()", "    t = target(late=True)\n    if t is None:\n        await _late()")),
    ("режим чтения: забираются только поручения", "app/core/app_loop.py", ("link, owed=False)", "link)")),
]

# Законные правки, формат MUTATIONS: правило обязано остаться зелёным — красное на ровном
# месте читают как поломку правила и отключают его целиком, вместе с настоящей проверкой.
LEGAL = [
    # новая кнопка окна визита в семье, у которой правило уже есть
    ("кнопка окна визита — своей семьёй", "_frontend/features/schedule/CardDialog.tsx",
     ("<button type=\"button\" onClick={onClose}",
      "<button type=\"button\" className=\"dp-card-quiet dp-card-x\" onClick={onClose}")),
    # цвет клиники рамкой и контуром — не текст
    ("текст цветом клиники — __ACCENT_D__", "app/modules/stats/casa.py",
     (" .noprint{display:flex;", " .noprint{border-bottom:1px solid __ACCENT__;outline-color:__ACCENT__;display:flex;")),
    # белый текст на своей сплошной заливке поверх подложки
    ("текст страницы на подложке standalone()", "app/modules/entry/pages.py",
     (" p{max-width:520px;line-height:1.55}", " p{max-width:520px;line-height:1.55}\n .tag{background:#B91C1C;color:#fff}")),
    # адрес пункта с параметрами экрана — тот же экран карты
    ("«Ce e nou»: запись", "app/noutati.json", ('"where": "/admin/medici"', '"where": "/admin/medici?tab=grupuri"')),
    # внутренняя функция, которую зовёт только дверь под замком, — тот же замок
    ("один замок на перенос по одному", "app/modules/schedule/gcal_auto.py",
     "\nasync def _mut2(p):\n    async with gcal.move_lock():\n        return await _apply(p, 'batch', 'consult', False)\n"),
    # имя из ics — тот же разрешённый модуль
    ("провод Google знает из проекта только ics", "app/core/gapi.py",
     "\nfrom .ics import Occurrence  # noqa\n"),
    # имя из сгенерированного модуля — тот же статический импорт
    ("статический импорт gclient_build", "app/core/gclient.py",
     "\nfrom .gclient_build import CLIENT as _c  # noqa\n"),
    # право через имя внутри функции — тот же вопрос, не кэш
    ("спрашивают гейт", "app/modules/schedule/gcal_link.py",
     ('    if lic.feature_until("gcal") is None:\n        return _gate_code(), ""\n',
      '    until = lic.feature_until("gcal")\n    if until is None:\n        return _gate_code(), ""\n')),
    # слово «token» в тексте строки лога и код ответа Google — не сам токен
    ("не в базе, не в логе и не в копиях", "app/modules/schedule/gcal_link.py",
     '\ndef _mut(r):\n    log.warning("gcal: token refresh refused: %s %s", r.code, r.reason)\n'),
    # право врачей литералом вместо имени — тот же вопрос
    ("дверь к Google врача спрашивает право gcal_doctor", "app/core/gdoc.py",
     ("    if not leave and lic.feature_until(SYNC_GATE) is None:\n",
      '    if not leave and lic.feature_until("gcal_doctor") is None:\n')),
    # модуль, знающий провод записи и дверь, но не ключи, — так строятся подключение и сверка
    ("к Google врача — только через дверь gdoc", "app/modules/doctors/api.py",
     "\nfrom ...core import gdoc, gwrite  # noqa\n\ndef _mut():\n    return gdoc.SYNC_GATE, gwrite.LEVELS\n"),
    # запись файла связи внутренней функцией под тем же замком
    ("один замок врача", "app/core/gdoc.py",
     "\nasync def _mut(dk):\n    async with lock(dk):\n        _put(dk, None)\n"),
    # право подключения врача через имя внутри функции — тот же вопрос, не кэш
    ("дверь к Google врача спрашивает право gcal_doctor", "app/modules/doctors/gcal_doctor.py",
     ('    if lic.feature_until(gdoc.SYNC_GATE) is None:\n        return _gate_code(), ""\n',
      '    until = lic.feature_until(gdoc.SYNC_GATE)\n    if until is None:\n        return _gate_code(), ""\n')),
    # слово «revocare» в тексте — не отзыв
    ("уход врача — без отзыва у Google", "app/core/gdoc.py",
     '\n_mut = "fără revocarea accesului"\n'),
    # чтение отправленного вне gpush — не правка; календарь врача со сроком из SYNC_MINUTES
    ("отправленное в календари врачей переживает запись пациента", "app/db/gcal.py",
     '\n_mut = "SELECT COUNT(*) FROM gdoc_sent WHERE doctor_id = ?"\n'),
    ("договор согласован с программой", "app/modules/settings/faq.py",
     f'\n_mut = "Programarea ajunge în calendarul medicului în cel mult {_SYNC_MIN} minute."\n'),
    ("договор согласован с программой", "_build/docs/site/termeni.html",
     f"\n<p>Programarea apare în calendarul Google al medicului în cel mult {_SYNC_MIN} minute.</p>\n"),
    # чтение журнала импортом — не запись: отчёт и отмена спрашивают визиты своим SELECT в db
    ("импорт ставит визиты только через book", "app/modules/patients/pimport.py",
     "\nasync def _mut(db, i):\n    return await db._fetch('SELECT id FROM appointments WHERE id = ?', i)\n"),
    # внутри пакета db зовут друг друга свободно: правило про модули, не про базу
    ("визит фише по номеру — только через book_visit", "app/db/schedule.py",
     "\nasync def _mut(pid, dt):\n    return await add_visit_for_patient(pid, 'x', 'y', dt)\n"),
    # список чисел про другое (месяцы отзыва) длительностью не считается
    ("у dur_ok", "app/modules/settings/routes.py",
     "\ndef _mut_months(n):\n    return n in (3, 6, 12, 24)\n"),
    # отложенный импорт ВНУТРИ функции — так dbkey берёт storage; правило
    # смотрит только шапку, иначе краснело бы на том, что уже работает
    ("модули копий импортируемы лаунчером", "app/core/restore.py",
     "\ndef _mut():\n    from .storage import _data_dir  # noqa\n    return _data_dir\n"),
    # «как есть» без DPAPI вовсе, по available(), — как `orders._seal`; и `or` после расшифровки
    ("секрет под DPAPI не ложится в файл открытым", "app/core/gdoc.py",
     "\ndef _mut(t):\n    return dpapi.protect(t) if dpapi.available() else t\n"),
    ("секрет под DPAPI не ложится в файл открытым", "app/core/gdoc.py",
     "\ndef _mut2(t):\n    return dpapi.unprotect(t) or ''\n"),
    # экран раздвоения зовёт отдельный оракул и заводит счётчик в назначении; `all_users`
    # похоже на `_users`, но это показ учёток, а не арифметика PIN
    ("оракул входа не зовётся вне входа", "app/modules/settings/routes.py",
     "\n_mut = verify_source_pin(_src, _pin, destination_attempts())\n"),
    ("PIN проверяет один модуль", "app/modules/settings/routes.py",
     "\n_mut = [u for u in all_users()]\n"),
    # ссылка в КОММЕНТАРИИ — не разметка: правило про <a href> обязано молчать
    ("ссылки экранов — AppLink", "_frontend/features/clinical/OdontogramWorkbench.tsx",
     '\n/* пример для чтения: <a href="/admin/week">săptămâna</a> */\n'),
    # Слово в комментарии — не вызов; `useLoad` у экрана без меню слева («Registre») правило не трогает.
    ("меню слева берёт данные загрузчиком", "_frontend/features/lab/LabListScreen.tsx",
     "\n/* пример: useLoad(load) */\n"),
    # Слово в комментарии — не загрузка экрана.
    ("каждый экран берёт данные загрузчиком", "_frontend/features/registre/RegistreScreen.tsx",
     "\n/* пример: useLoad(load) */\n"),
    # свойство `a.confirm` (серверный текст вопроса) и слово в комментарии — не вызов окна браузера
    ("подтверждение — своим окном", "_frontend/features/schedule/CardMenu.tsx",
     "\n/* до 01.10 тут был window.confirm(a.confirm) */\nconst _ok = (a: { confirm: string }) => a.confirm\n"),
    # Форма, а не ступень: планка до 4px, пилюля, круг, половинки дуги двумя
    # значениями и число в КОММЕНТАРИИ — правило про радиус обязано молчать.
    ("радиус берётся ступенью", "app/static/css/panel.css",
     "\n/* border-radius:9px */.m1{border-radius:4px}.m2{border-radius:var(--r-pill)}"
     ".m3{border-radius:50%}.m4{border-radius:6px 6px 0 0}\n"),
    # Затемнение чёрным в color-mix, hex в :root и в комментарии — не цвет по месту.
    ("цвет берётся переменной", "app/static/css/panel.css",
     "\n/* #123456 */.m6{color:color-mix(in srgb,var(--red) 70%,#000)}:root{--mut:#123456}\n"),
    # Подскок ступенью, возврат в :active и подъём зуба через calc — законны.
    ("подскок при наведении", "app/static/css/panel.css",
     "\n.m5:hover{transform:translateY(var(--lift))}.m5:active{transform:translateY(0)}"
     ".m6:hover{transform:translateY(calc(var(--arc,0px) - 3px))}\n"),
    # Тёмный текст на светлом цвете смысла и белый на ступени -t — законны.
    ("белый на сплошной заливке держит", "_frontend/app/app.css",
     "\n.m1 { background: var(--amber); color: var(--text); }\n.m2 { background: var(--red-t); color: var(--on-solid); }\n"),
    ("светлый цвет смысла заливкой", "_frontend/app/app.css",
     "\n.m1 { background: var(--amber); color: var(--text); }\n"),
    ("наведение не осветляет заливку", "app/static/css/panel.css",
     "\n.m3:hover{filter:brightness(.9)}\n"),
    # Кегль ступенью, наследованием и в em — законны; число в комментарии — тоже.
    ("кегль берётся ступенью", "app/static/css/panel.css",
     "\n/* font-size:13px */.m7{font-size:var(--fs-m)}.m8{font-size:inherit}.m9{font-size:1.2em}\n"),
    # Переход ступенью и анимация появления числом — законны.
    ("длительность перехода", "app/static/css/panel.css",
     "\n.m10{transition:color var(--dur) ease,transform var(--dur-fast)}"
     ".m11{animation:dp-in .3s ease}\n"),
    # Ещё одна ступень задержки входной лесенки и отклик ВНЕ .anim — законны.
    ("под .anim только входные анимации", "app/static/css/panel.css",
     "\n.anim .ag-i:nth-child(7){animation-delay:.24s}.m13 .anim-x{animation:dp-in .3s ease}\n"),
    # Размытие ступенью у висящего над прокруткой и blur(…) у обычного filter
    # (не backdrop) — законны.
    ("размытие берётся ступенью", "app/static/css/panel.css",
     "\n.ppanel{backdrop-filter:var(--glass-blur)}.m12{filter:blur(2px)}\n"),
    # функцию из engine импортировать по имени можно — её никто не подменяет
    ("переприсваиваемое имя не импортируется", "app/modules/qr/routes.py",
     "\nfrom ...engine import apply_config, is_past  # noqa\n"),
    # новый посредник выше шлюза — исполнится после него
    ("шлюз — внешний посредник", "app/main.py",
     ('@app.middleware("http")\nasync def _limit_body_size',
      '@app.middleware("http")\nasync def _mut_mw(request, call_next):\n'
      '    return await call_next(request)\n\n\n'
      '@app.middleware("http")\nasync def _limit_body_size')),
    # ещё один маршрут в белом списке ворот: список — самого правила, а не второй вычислитель
    ("ворота лицензии стоят в шлюзе", "app/core/license_state.py",
     ('    "/admin/login", "/admin/setup",', '    "/admin/login", "/admin/setup", "/api/license/renew",')),
    # ещё один код баннера рядом с лицензионными — договор про него ничего не обещает
    ("договор согласован с программой", test_structure._LAY_MSG,
     ('    "license_ok": ("ok", "Licența a fost activată"),',
      '    "license_ok": ("ok", "Licența a fost activată"),\n    "license_note": ("ok", "Notă"),')),
    # подсказка у кнопки переписана, надпись та же — сайт прав
    ("текст перед скачиванием", "_frontend/features/patients/card/ProfileCard.tsx",
     ("exportTitle: 'Copie completă a datelor — pentru cererea pacientului (Legea 195)',",
      "exportTitle: 'Copia datelor, la cererea pacientului',")),
    # порядок баннеров в оболочке — оформление, а не пропажа
    ("каждый баннер каркаса — сигнал оболочки", "_frontend/layouts/AppShell.tsx",
     ("[sig.demo, sig.license, sig.tamper, sig.split, sig.slot, sig.setup, sig.backup]",
      "[sig.tamper, sig.split, sig.slot, sig.setup, sig.backup, sig.license, sig.demo]")),
    # проверка сети раньше охраны входа — тоже «раньше любой работы»: порядок охран правило не судит
    ("опасное из сети — только с этого ПК", "app/modules/settings/api.py",
     ("    if (deny := api_require(request, PERM_USERS)) is not None:\n        return deny\n"
      "    if (deny := local_only(request)) is not None:\n        return deny\n"
      "    gone = next((u for u in all_users() if u[\"id\"] == uid), None)\n"
      "    code = await _drop_user(",
      "    if (deny := local_only(request)) is not None:\n        return deny\n"
      "    if (deny := api_require(request, PERM_USERS)) is not None:\n        return deny\n"
      "    gone = next((u for u in all_users() if u[\"id\"] == uid), None)\n"
      "    code = await _drop_user(")),
    # JSON в файле без `<script` — обычный ответ API, правило не про него
    ("JSON рядом с <script>", "app/modules/qr/routes.py",
     "\ndef _mut_json(d):\n    return json.dumps(d)\n"),
    # отложенный импорт внутри функции — так берут слова `db` и `auth`
    ("соседи layout не импортируют", "app/core/pages.py",
     "\ndef _mut_lazy():\n    from . import layout\n    return layout\n"),
    # ещё один живой адрес в списке демо — правило сверяет строки с маршрутами, а не судит, что закрывать
    ("список демо-отказов не протух", "app/core/demo.py",
     ('"/admin/license", "/api/license", "/admin/migration",',
      '"/admin/license", "/api/license", "/admin/migration", "/admin/settings/faq",')),
    # фраза в комментарии клиента на экран не едет: правило, читающее файл целиком,
    # краснело бы на любом пояснении
    ("не обещает данные в папке программы",
     "_frontend/features/patients/card/DocumentsCard.tsx",
     "\n/* до 27.09 тут было «în folderul programului» */\n"
     "// и «lângă program» — неправда с P1\n"),
    # комментарии мастера — `;` в секциях, `//` и `{ }` в [Code]
    ("не обещает данные в папке программы", "_installer/DentPilot.iss", [
        ("[Messages]\n", "[Messages]\n; было: «…chiar lângă program»\n"),
        ("function NoLegacyFound",
         "// было: «datele lângă program»\n{ și «în folderul programului» }\n"
         "function NoLegacyFound"),
    ]),
    # «lângă programare» — рядом с записью, «programul de lucru» — часы работы:
    # слова журнала, а не адрес данных, «program» — целым словом
    ("не обещает данные в папке программы", "app/modules/schedule/routes.py",
     "\n_MUT_OK = \"Nota apare lângă programare; orele — lângă programul de lucru\"\n"),
    # порядок строк образа — оформление, а не пропажа
    ("файл сборки клиента", "_build/demo/Dockerfile",
     ("COPY --from=client /src/bot/app/static/js/bundle.js /srv/bot/app/static/js/bundle.js\n"
      "COPY --from=client /src/bot/app/static/css/bundle.css /srv/bot/app/static/css/bundle.css\n",
      "COPY --from=client /src/bot/app/static/css/bundle.css /srv/bot/app/static/css/bundle.css\n"
      "COPY --from=client /src/bot/app/static/js/bundle.js /srv/bot/app/static/js/bundle.js\n")),
    # две копии одной строкой — с переносом и папкой назначения
    ("файл сборки клиента", "_build/demo/Dockerfile",
     ("COPY --from=client /src/bot/app/static/js/three.js /srv/bot/app/static/js/three.js\n"
      "COPY --from=client /src/bot/app/static/js/three-core.js "
      "/srv/bot/app/static/js/three-core.js\n",
      "COPY --from=client /src/bot/app/static/js/three.js "
      "/src/bot/app/static/js/three-core.js \\\n    /srv/bot/app/static/js/\n")),
    # имя в комментарии конфига файлом сборки не становится — ни литералом rollup, ни записью плагина
    ("файл сборки клиента", "_build/frontend/vite.config.ts",
     "\n// до 2.0 бандл звался 'js/main.js', а стиль — 'css/app.css'\n"
     "/* копия моделей: writeFileSync(resolve(THREE_OUT_DIR, 'old-teeth.js')) */\n"),
    # ещё один потребитель берёт состояние у `low()`, а остаток показывает числом
    # без сравнения (как плитка хаба «N SMS rămase»)
    ("«мало SMS» — одно правило", "app/core/notices.py",
     "\ndef _mut_hint():\n"
     "    lo = sms_loop.low()\n"
     "    left = int((sms_loop.account() or {}).get(\"balance\") or 0)\n"
     "    return f\"{left} SMS\" if lo else \"\"\n"),
    # обновили средство сборки: клинике оно не едет, тексты прежние
    ("текст её лицензии", "_build/frontend/package-lock.json",
     ('"node_modules/vitest": {\n      "version": "', '"node_modules/vitest": {\n      "version": "9')),
    # Законно: ещё один путь, который в репозитории есть, и второй читатель списка.
    ("стенды экрана: один список путей", "_build/scripts/dev.py",
     ('STAND_SEEN = ("frontend/", ', 'STAND_SEEN = ("frontend/", "frontend/models/", ')),
    ("стенды экрана: один список путей", "_build/scripts/dev.py",
     "\ndef _mut_seen():\n    return ', '.join(STAND_SEEN)\n"),
    # Законно: ещё один пускач Edge — с флагом.
    ("Edge стендов — без прокси", "_build/scripts/perm_gate.py",
     '\ndef _mut_edge(edge):\n    return [edge, "--headless=new", "--no-proxy-server", "about:blank"]\n'),
]


def _apply(text: str, patch, rel: str, label: str, bad: list) -> str:
    """Строка — ДОПИСАТЬ в конец; пара (или список пар) — ЗАМЕНИТЬ первое
    вхождение каждой. Список — для правки, которая по устройству трогает
    файл в нескольких местах."""
    if isinstance(patch, str):
        return text + patch
    for was, now in (patch if isinstance(patch, list) else [patch]):
        if was not in text:
            # правка описывает код, которого уже нет: сама протухла
            bad.append(f"«{label}»: в {rel} нет {was!r}")
        text = text.replace(was, now, 1)
    return text


def _run(bot: pathlib.Path) -> Result:
    """Прогнать набор по указанному дереву исходников (клиент — в `_frontend`)."""
    test_structure.BOT = bot
    test_structure.FRONTEND = bot / "_frontend"
    test_structure.INSTALLER = bot / "_installer"
    test_structure.BUILD = bot / "_build"
    res = Result()
    test_structure.suite(res)
    return res


def _copy(dst: pathlib.Path) -> pathlib.Path:
    shutil.copytree(BOT, dst, ignore=shutil.ignore_patterns("__pycache__"),
                    copy_function=link_or_copy)
    shutil.copytree(FRONTEND_SRC, dst / "_frontend", copy_function=link_or_copy)
    (dst / "_installer").mkdir()
    for iss in INSTALLER_DIR.glob("*.iss"):
        link_or_copy(iss, dst / "_installer" / iss.name)
    # Файлы сборки, документы клиники, dev.py и скрипты стендов — в `_build`, с раскладкой
    # от корня репозитория: копируются ровно те, что читают правила, не корень.
    scripts = (p.relative_to(ROOT).as_posix() for p in ROOT.glob(test_structure._STAND_SCRIPTS))
    for rel in dict.fromkeys((*test_structure.BUILD_FILES, *test_structure._GDOC_DOCS, test_structure._DEV_SCRIPT,
                              *test_structure.LICENSE_INPUTS, *scripts)):
        (dst / "_build" / rel).parent.mkdir(parents=True, exist_ok=True)
        link_or_copy(ROOT / rel, dst / "_build" / rel)
    return dst


def jobs() -> list[tuple[str, str, object, object]]:
    """Все прогоны мутации по порядку: (ключ, кусок названия, файл, правка).

    Ключ — `M<i>` для MUTATIONS и `L<i>` для LEGAL: по нему `.\\dev mutate -j`
    сверяет, что каждая правка прошла ровно в одной части. Номер, а не
    название: у одной проверки бывает несколько мутаций."""
    return ([(f"M{i}", *m) for i, m in enumerate(MUTATIONS)]
            + [(f"L{i}", *m) for i, m in enumerate(LEGAL)])


# Кроме мишени правки, мутацию читают сами сторожа, их копия дерева и числа, вписанные в правки (`_VER`,
# `_SYNC_MIN`): тронут любой из них — посадка гонит мутацию целиком.
INPUTS = ("tests/test_structure.py", "tests/mutate.py", "tests/harness.py", f"bot/{test_structure._DB_SCHEMA}",
          f"bot/{test_structure._GSYNC}")


def repo_path(rel: str | None) -> str | None:
    """Путь мишени от корня репозитория: копия кладёт клиент в `_frontend`, мастер — в `_installer`, сборку — в `_build`."""
    if rel is None:
        return None
    for copy, real in (("_frontend/", "frontend/src/"), ("_installer/", "installer/"), ("_build/", "")):
        if rel.startswith(copy):
            return real + rel[len(copy):]
    return f"bot/{rel}"


def part(items: list, k: int, n: int) -> list:
    """Часть `k` из `n` (с единицы): прогоны с номером i, где i % n == k - 1.

    Как `run_tests.part`: по кругу, а не кусками подряд — объединение частей —
    все прогоны при любом их числе, новая мутация попадает в часть сама, и
    списка, который можно забыть дополнить, нет. Держит «Рутина: части
    мутации — каждая правка ровно по разу»."""
    if not 1 <= k <= n:
        raise ValueError(f"часть {k}/{n}: нужно 1 <= k <= n")
    return [s for i, s in enumerate(items) if i % n == k - 1]


def _args(argv: list) -> dict:
    """`[--keys K,…] [--part k/N] [--report путь] [--list [--parts N | --targets]]`."""
    opts = {"part": None, "report": None, "list": False, "parts": None, "keys": None, "targets": False}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--part", "--report", "--parts", "--keys") and i + 1 < len(argv):
            v = argv[i + 1]
            if a == "--keys":
                opts["keys"] = [k for k in v.split(",") if k]
            elif a == "--part":
                k, _, n = v.partition("/")
                try:
                    opts["part"] = (int(k), int(n))
                except ValueError:
                    raise ValueError(f"--part {v!r}: нужно k/N. Пример: --part 2/3")
            elif a == "--parts":
                if not v.isdigit() or int(v) < 1:
                    raise ValueError(f"--parts {v!r}: нужно целое число от 1")
                opts["parts"] = int(v)
            else:
                opts["report"] = v
            i += 2
            continue
        if a in ("--list", "--targets"):
            opts[a[2:]] = True
        else:
            raise ValueError(f"не знаю аргумента {a!r}: "
                             "[--keys K,…] [--part k/N] [--report путь] [--list [--parts N | --targets]]")
        i += 1
    if opts["part"]:
        part([], *opts["part"])            # 0/3, 4/3 — отказ до работы
    return opts


def main(argv: list | None = None) -> int:
    try:
        opts = _args(sys.argv[1:] if argv is None else argv)
    except ValueError as e:
        print(e)
        return 2
    every = jobs()
    if opts["keys"] is not None:
        unknown = sorted(set(opts["keys"]) - {key for key, *_ in every})
        if unknown:
            print(f"--keys: нет прогонов {', '.join(unknown)}")
            return 2
        every = [j for j in every if j[0] in opts["keys"]]
    if opts["list"] and opts["targets"]:
        # выбор посадки: мишень каждого прогона от корня репозитория и входы всей мутации
        import json
        print(json.dumps({"inputs": INPUTS, "jobs": [[key, expect, repo_path(rel)] for key, expect, rel, _ in every]},
                         ensure_ascii=False))
        return 0
    if opts["list"]:
        # для `.\dev mutate -j` и сторожа частей: ключи всех прогонов, а с
        # `--parts N` — ключи каждой из N частей тем же делением, что у прогона
        import json
        keys = [key for key, *_ in every]
        if opts["parts"]:
            n = opts["parts"]
            keys = [[key for key, *_ in part(every, k, n)] for k in range(1, n + 1)]
        print(json.dumps(keys, ensure_ascii=False))
        return 0
    chosen = part(every, *opts["part"]) if opts["part"] else every
    if opts["part"]:
        k, n = opts["part"]
        print(f"Часть {k}/{n}: {len(chosen)} прогонов из {len(every)}\n")
    t0 = time.monotonic()
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_mut_"))
    bad: list[str] = []
    ran: list[str] = []
    live: list[str] = []
    try:
        # 1. Дерево без правок зелёное — в КАЖДОЙ части: в CI часть идёт на своей машине,
        #    и её «красное» значит что-то, только если там же зелено без правок.
        clean = _run(_copy(base / "clean"))
        shutil.rmtree(base / "clean", ignore_errors=True)
        live = [label for label, _ in clean.failed]
        print(f"{'дерево без правок':<34} {live or 'зелено'}")
        if live:
            bad.append("набор красный ДО мутаций — сначала почини правило")

        # 2. Списки мутаций и проверок совпадают в обе стороны, тоже в каждой части: проверка без
        #    мутации — непроверенный сторож, мутация без проверки — хвост переименованного правила.
        labels = clean.passed
        for label in labels:
            if not any(exp in label for exp, _, _ in MUTATIONS):
                bad.append(f"нет мутации для проверки «{label}»")
        for exp, _, _ in MUTATIONS:
            if not any(exp in label for label in labels):
                bad.append(f"мутация «{exp}» не совпала ни с одной проверкой")

        # 3. Мутация краснеет, законная правка (`L…`) остаётся зелёной. Копия удаляется сразу:
        #    при частях разом диск держал бы все копии всех частей.
        for key, expect, rel, patch in chosen:
            legal = key.startswith("L")
            work = base / key
            if rel is None:
                work.mkdir()                    # особый случай: пустое дерево
            else:
                f = _copy(work) / rel
                what = "законная правка" if legal else "мутация"
                rewrite_copy(f, _apply(f.read_text(encoding="utf-8"), patch, rel,
                                       f"{what} {expect}", bad))
            hit = [label for label, _ in _run(work).failed if expect in label]
            shutil.rmtree(work, ignore_errors=True)
            ran.append(key)
            if legal:
                print(f"{'  законно: ' + expect:<34} "
                      f"{'КРАСНОЕ НА РОВНОМ МЕСТЕ — ' + hit[0] if hit else 'зелено'}")
                if hit:
                    bad.append(f"правило «{expect}» краснеет на законной правке")
            else:
                print(f"{'  сломано: ' + expect:<34} "
                      f"{'красное — ' + hit[0] if hit else 'ЗЕЛЁНОЕ (сторож молчит)'}")
                if not hit:
                    bad.append(f"правило «{expect}» не заметило нарушения")
    finally:
        shutil.rmtree(base, ignore_errors=True)
        test_structure.BOT = BOT                # вернуть на настоящее дерево
        test_structure.FRONTEND = FRONTEND_SRC
        test_structure.INSTALLER = INSTALLER_DIR
        test_structure.BUILD = ROOT
        if opts["report"]:
            # для `.\dev mutate -j`: что прошло и что не так; пишется и при
            # падении посреди части — недостающие ключи сводка назовёт сама
            import json
            pathlib.Path(opts["report"]).write_text(json.dumps(
                {"part": opts["part"], "ran": ran, "bad": bad, "clean": live,
                 "secs": round(time.monotonic() - t0, 1)}, ensure_ascii=False),
                encoding="utf-8")

    print()
    for line in bad:
        print(f"  ✗ {line}")
    print("все сторожа краснеют" if not bad else
          f"неисправных сторожей: {len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
