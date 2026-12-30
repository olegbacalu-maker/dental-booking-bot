"""JSON API настроек: проверки и слияние профиля — только из routes.py, второй экземпляр разошёлся бы молча."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from ... import db, paths
from ... import engine as eng
from ... import privileged
from ... import update as upd
from ...core import backup_loop, dbkey, notices, noutati, noutati_seen, plink_loop, restore, sms_loop, theme
from ...core import recall as crecall
from ...core import sms_plan as splan
from ...core import sms_rule as srule
from ...core import doctor_groups as dgroups
from ...core import plan_tpl as ptpl
from ...core import prices
from ...core import app_phones, clinic_log
from ...core import tarife as ctarife
from ...core import visit_tpl as vtpl
from ...core import waitlist as cwait
from ...core.api import api_body, api_guard, api_require
from ...core.auth import (CLINIC_LABEL, CLINIC_ROLES, HUB_PERMS, PERM_CLINIC, PERM_PLACES, PERM_SETTINGS,
                          PERM_SMS, PERM_TEMPLATES, PERM_UPDATE, PERM_USERS, PIN_MAX, PIN_MIN_LAN, ROLE_LABEL,
                          UPD_LABEL, UPD_ROLES, _pin_rec, _set_auth_cookie, all_users, can, change_pin, find_user,
                          client_peer, clinic_by, current_user, local_only, pin_min, remember_auth_file,
                          remote_notice, pin_readiness, request_user, set_clinic_by, set_update_by,
                          update_by)
from ...core.layout import (FEEDBACK_EMAIL, HOUR_MAX, HOUR_MIN, SETUP_HINT, SUPPORT_PHONE,
                            _DOW_FULL, _DOW_ORDER, msg_json, msg_text)
from ...core.storage import _data_dir
from ...core.visits import SVC_PALETTE
from ...core import backup as bkp
from . import autostart, crypt, faq, lan, system
from .routes import (CLINIC_BY_NOTE, CLINIC_BY_TITLE, RESTART_NOTE, _PALETTE_RO, _apply_user, _drop_user,
                     _finish_cfg, _hub_tiles, HUB_GROUPS, _lan_available, _last_logins, clinic_grant,
                     _logo_action, _set_lan, _val_clinic, _val_hours,
                     _val_services, _val_theme, restart_text)

# без prefix: карта экранов и сторож раскладки читают полный адрес из декоратора
router = APIRouter()


def _stale(was, now: dict, new: dict) -> bool:
    """Поле, которое экран видел прежним (`was`), уже сменил другой — и не на то же значение."""
    if not isinstance(was, dict):
        raise ValueError("was")
    return any(now.get(k) != v and now.get(k) != new.get(k, v) for k, v in was.items())


# ---------- клиника ----------

def _clinic_data() -> dict:
    cfg = eng.CONFIG
    addr = cfg.get("address") or {}
    return {
        "name": cfg.get("name", ""),
        "phone": cfg.get("phone", ""),
        "address": {"ro": addr.get("ro", ""), "ru": addr.get("ru", "")},
        # юрлицо и IDNO — только для подписываемых бумаг; пусто = как было
        "legal_name": cfg.get("legal_name") or "",
        "idno": cfg.get("idno") or "",
        # профиль ещё шаблонный (демо-данные): экран говорит об этом тем же
        # текстом, что и баннер каркаса, — источник у фразы один
        "template": bool(cfg.get("template")),
        "hint": f"{SETUP_HINT[0]} {SETUP_HINT[1]}{SETUP_HINT[2]}",
    }


@router.get("/api/settings/clinic")
async def api_clinic_get(request: Request):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    return msg_json(True, data=_clinic_data())


@router.post("/api/settings/clinic")
async def api_clinic_save(request: Request):
    """Экран шлёт тронутое и `was` — что видел до правки; тело без `was` — форма целиком (старая вкладка)."""
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_set", status=422)
    addr = body.get("address") if isinstance(body.get("address"), dict) else {}
    try:
        if "was" in body:
            now, was = _clinic_data(), body["was"]
            was_addr = was.get("address", {}) if isinstance(was, dict) else {}
            if (_stale(was_addr, now["address"], addr)
                    or _stale(was, {**now, "address": was_addr}, body)):
                return msg_json(False, "set_stale", status=409)
            addr = {**now["address"], **addr}
            body = {**now, **body}
        cfg = _finish_cfg(**_val_clinic({
            "name": body.get("name", ""), "phone": body.get("phone", ""),
            "address": {"ro": addr.get("ro", ""), "ru": addr.get("ru", "")},
            "legal_name": body.get("legal_name", ""),
            "idno": body.get("idno", "")}))
    except ValueError as e:
        # _val_clinic называет виновное поле («name» / «phone» / «idno») — оно
        # уезжает клиенту, чтобы подсветить именно его; прочие ValueError без поля
        field = str(e) if str(e) in ("name", "phone", "idno") else ""
        return msg_json(False, "bad_set", status=422, field=field)
    except (KeyError, TypeError):
        return msg_json(False, "bad_set", status=422)
    before = eng.CONFIG
    if eng.save_config(cfg) is not None:
        return msg_json(False, "save_err", status=500)
    await clinic_log.chronicle(before, eng.CONFIG)
    return msg_json(True, "ok_set", data=_clinic_data())


# ---------- хаб ----------

@router.get("/api/settings/hub")
async def api_hub(request: Request):
    """Плитки хаба со строкой состояния кусками (текст / иконка / тон /
    точка цвета) — те, на которые у вошедшего есть право."""
    if (deny := api_require(request, *HUB_PERMS)) is not None:
        return deny
    # группы — порядок и подписи одним списком (`HUB_GROUPS`)
    return msg_json(True, data={"tiles": _hub_tiles(),
                                "groups": [{"key": k, "label": v} for k, v in HUB_GROUPS]})


# ---------- сеть клиники ----------

def _lan_data(st: dict | None) -> dict:
    """`st` — `lan.firewall_state()`, посчитанный вызывающим в потоке.
    `fw` — вердикт словами (ok / missing / blocked / shut) и сеть, в которой
    он получен; `firewall` — прежнее «да / нет / проверить нечем»."""
    on = lan.enabled()
    ip, url = lan.address(on)
    st = st if on else None
    short, unknown = pin_readiness()
    return {
        "enabled": on, "ip": ip, "port": lan.port(), "url": url,
        "firewall": lan.firewall_ok(st),
        "fw": ({"verdict": st["verdict"], "category": st["category"],
                "network": st["network"]} if st is not None else None),
        # учётки, с которыми сеть не включится: `blocked` — кнопка закрыта (сервер отказал бы
        # `lan_pins`); держат только короткие PIN, неизвестная длина — подсказка
        "pins": {"min": PIN_MIN_LAN,
                 "short": [u["name"] for u in short],
                 "unknown": [u["name"] for u in unknown],
                 "blocked": not on and bool(short)},
        "blocks": {
            "intro": lan.intro_html(),
            "status": lan.status_html(on, ip, url, st),
            "pins": lan.pins_html(short, unknown, on),
            "firewall": lan.firewall_html(st) if lan.firewall_fixable(st) else "",
            "tips": lan.tips_html(st) if on else "",
        },
    }


@router.get("/api/settings/lan")
async def api_lan_get(request: Request):
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if not _lan_available():
        return msg_json(False, status=404)
    # PowerShell (секунда-две) — в потоке: иначе на это время замер бы журнал
    st = await asyncio.to_thread(lan.firewall_state) if lan.enabled() else None
    return msg_json(True, data=_lan_data(st))


@router.post("/api/settings/lan")
async def api_lan_save(request: Request):
    """Переключить доступ и перезапустить; текст перезапуска едет в JSON, экран показывает его сам."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if not _lan_available():
        return msg_json(False, status=404)
    body = await api_body(request)
    mode = (body or {}).get("mode")
    if mode not in ("on", "off"):
        return msg_json(False, "bad_set", status=422, field="mode")
    if (err := _set_lan(mode)) is not None:
        # lan_pins — спор с состоянием учёток (409), bad_env — сбой файла (500)
        return msg_json(False, err, status=409 if err == "lan_pins" else 500)
    auto = upd.restart_app() is None
    desktop = upd.is_desktop()
    return msg_json(True, "ok_set", data={
        "enabled": mode == "on", "restart": auto,
        "text": restart_text(auto) if desktop else "",
        "note": RESTART_NOTE if desktop else "",
    })


@router.post("/api/settings/lan/firewall")
async def api_lan_firewall(request: Request):
    """Запросить правило брандмауэра (UAC на экране этого ПК). `asked` —
    запрос показан, не «правило создано»: итог видно по следующему чтению."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if not _lan_available():
        return msg_json(False, status=404)
    st = await asyncio.to_thread(lan.firewall_state)
    return msg_json(True, data={"asked": lan.request_firewall_rule(st)})


# ---------- состояние системы ----------

@router.get("/api/settings/system")
async def api_system_get(request: Request):
    """Модель «Stare sistem»: директору — вся; тому, кому директор дал только
    обновление, — версия и кнопка (`system.data`)."""
    if (deny := api_require(request, PERM_SETTINGS, PERM_UPDATE)) is not None:
        return deny
    return msg_json(True, data=system.data(request))


@router.post("/api/settings/system/updaters")
async def api_system_updaters(request: Request):
    """«Cine actualizează programul»: `{"value": режим из auth.UPD_ROLES}`. Пишет
    только тот, кто ведёт учётки: выдача права живёт рядом с ними. Выбор лежит в
    auth.json под сигнализацией — отпечаток обновляется сразу за записью. Ответ —
    свежая модель экрана."""
    if (deny := api_require(request, PERM_USERS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    if not _pin_rec():
        return msg_json(False, status=404)
    body = await api_body(request)
    mode = (body or {}).get("value")
    if not isinstance(mode, str) or mode not in UPD_ROLES:
        return msg_json(False, "bad_set", status=422, field="value")
    if mode != update_by():
        set_update_by(mode)
        await remember_auth_file()
        await db.log_clinic_event(clinic_log.ACCESS, f"Cine actualizează programul: {UPD_LABEL[mode]}",
                                  actor=(request_user() or {}).get("name") or "director")
    return msg_json(True, "ok_set", data=system.data(request))


@router.post("/api/settings/system/check")
def api_system_check(request: Request):
    """Проверить обновления сейчас; синхронный `def` — сетевой запрос уходит в threadpool, не блокируя сервер."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    upd.check_now()
    return msg_json(True, data=system.data(request))


@router.post("/api/settings/system/uninstall-sync")
def api_uninstall_sync(request: Request):
    """Поправить запись «Программ и компонентов» за UAC; синхронный `def` — `ShellExecuteW` ждёт показа окна."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    st = upd.uninstall_entry()
    if not st["found"] or not st["stale"]:
        # Нечего чинить — и окно UAC ради этого не показываем.
        return msg_json(True, data=system.data(request))
    try:
        privileged.request("uninstall-version", eng.APP_VERSION)
    except privileged.Refused:
        # отказ до окна: версия движка не из трёх чисел — дефект сборки, молчать о нём нельзя
        return msg_json(False, "bad_set", data=system.data(request))
    # итог UAC серверу не виден: не «готово», а свежая модель — экран перечитает факт
    return msg_json(True, data=system.data(request))


# ---------- «Ce e nou» ----------

@router.get("/api/noutati")
async def api_noutati(request: Request):
    """Что нового вошедшему: непросмотренное по его правам и `show`; `?all=1` — ещё история версий."""
    if (deny := api_guard(request)) is not None:
        return deny
    data = await noutati_seen.data(request_user(), history=request.query_params.get("all") == "1")
    return msg_json(True, data=data)


@router.post("/api/noutati/seen")
async def api_noutati_seen(request: Request):
    """«Am înțeles»: `{"version": версия из ответа GET}` — отметка вошедшего; ответ — свежая модель."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    v = (body or {}).get("version")
    if noutati.ver(v) is None or noutati.ver(v) > noutati.ver(eng.APP_VERSION):
        return msg_json(False, "bad", status=422, field="version")
    me = request_user()
    await noutati_seen.mark_seen(me, v)
    return msg_json(True, data=await noutati_seen.data(me))


@router.post("/api/settings/autostart")
async def api_autostart(request: Request):
    """Галочка «Pornește odată cu Windows» (Tauri, контракт § 2): значение Run
    в HKCU учётки, под которой работает движок. Ответ — СВЕЖАЯ модель экрана:
    галочка показывает то, что записано в реестре, а не то, что нажали.
    Строки нет (сервер, исходники) — маршрута тоже нет."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if autostart.state() is None:
        return msg_json(False, status=404)
    body = await api_body(request)
    on = (body or {}).get("on")
    if not isinstance(on, bool):
        return msg_json(False, "bad_set", status=422, field="on")
    if not await asyncio.to_thread(autostart.apply, on):
        return msg_json(False, "autostart_fail", text=autostart.FAIL, status=500,
                        data=system.data(request))
    return msg_json(True, "ok_set", data=system.data(request))


# ---------- уведомления у часов (Tauri, контракт § 4) ----------

@router.get("/shell/notices")
async def shell_notices(request: Request):
    """Что сказать у часов — оболочке ЭТОГО ПК, не человеку: без сессии и без
    данных пациентов (`core/notices`). Не `/api/`: охрана здесь не кука, а
    токен запуска оболочки. Чужому — 404 тем же телом, что у несуществующего
    адреса."""
    if not notices.shell_request_ok(request):
        raise HTTPException(status_code=404)
    return JSONResponse(notices.items(), headers={"Cache-Control": "no-store"})


@router.post("/shell/notices/state")
async def shell_notices_state(request: Request):
    """Оболочка говорит, что Windows сделает с уведомлением и чем кончились
    последние показы (контракт § 4). Та же дверь, что у `/shell/notices`;
    тело — только коды, без единого слова для экрана."""
    if not notices.shell_request_ok(request):
        raise HTTPException(status_code=404)
    raw = await request.body()
    try:
        body = json.loads(raw) if len(raw) <= notices.BODY_MAX else None
    except ValueError:
        body = None
    if not notices.state_in(body):
        raise HTTPException(status_code=422)
    # исход пробного уведомления снимает его из набора — пересчитать без ожидания
    notices.poke()
    return JSONResponse({"v": notices.V}, headers={"Cache-Control": "no-store"})


@router.post("/api/settings/notices/test")
async def api_notices_test(request: Request):
    """Кнопка «Trimite o notificare de test» экрана Stare sistem. Ответ —
    свежая модель с «ещё ждём»: был ли баннер, Windows скажет через несколько
    секунд, и экран перечитывает состояние сам. Строки нет (оболочки нет) —
    маршрута тоже нет."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if not notices.shell_expected():
        return msg_json(False, status=404)
    notices.test_start()
    notices.announce()
    return msg_json(True, data=system.data(request))


# ---------- шифрование картотеки ----------

def _crypt_data(request: Request) -> dict:
    """Состояние и проза кусками; адрес листа — от сервера: страницу обслуживает он, браузеру нечем это проверить."""
    st = crypt.state(_data_dir())
    return {"state": st, "blocks": crypt.blocks(st),
            "sheet": "/admin/settings/crypt/sheet",
            "remote": remote_notice(request)}


@router.get("/api/settings/crypt")
async def api_crypt_get(request: Request):
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    return msg_json(True, data=_crypt_data(request))


@router.post("/api/settings/crypt/prepare")
async def api_crypt_prepare(request: Request):
    """Приготовить ключ и вернуть адрес листа (не разметку); заказ на диске кладёт галочка самого листа."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    err = crypt.prepare(_data_dir())
    if err == "crypt_on":
        return msg_json(False, err, status=409)
    if err is not None:
        return msg_json(False, err, status=500)
    return msg_json(True, data={"sheet": "/admin/settings/crypt/sheet"})


@router.post("/api/settings/crypt/off")
async def api_crypt_off(request: Request):
    """Заказать расшифровку и перезапустить; текст перезапуска едет в JSON, экран показывает его сам."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    if (err := crypt.turn_off(_data_dir())) is not None:
        return msg_json(False, err, status=500)
    auto = upd.restart_app() is None
    desktop = upd.is_desktop()
    return msg_json(True, "ok_set", data={
        "restart": auto,
        "text": f"{crypt.OFF_DONE} — {restart_text(auto)}" if desktop else "",
        "note": RESTART_NOTE if desktop else "",
    })


# ---------- справка ----------

@router.get("/api/settings/faq")
async def api_faq(request: Request):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    return msg_json(True, data={"items": faq.entries(), "contact": FEEDBACK_EMAIL})


# ---------- часы работы ----------

def _hours_data() -> dict:
    hours = eng.CONFIG.get("hours", {})
    return {
        "hours": {d: (list(hours[d]) if hours.get(d) else None) for d in _DOW_ORDER},
        "range": {"min": HOUR_MIN, "max": HOUR_MAX},
        "days": [{"key": d, "label": _DOW_FULL[d]} for d in _DOW_ORDER],
    }


@router.get("/api/settings/hours")
async def api_hours_get(request: Request):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    return msg_json(True, data=_hours_data())


@router.post("/api/settings/hours")
async def api_hours_save(request: Request):
    """Тело `{hours: {день: null | [от, до] | [от, до, пауза от, пауза до]}}`; с `was` — только тронутые дни."""
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    body = await api_body(request)
    if body is None or not isinstance(body.get("hours"), dict):
        return msg_json(False, "bad_set", status=422)
    try:
        if "was" in body:
            now = _hours_data()["hours"]
            if _stale(body["was"], now, body["hours"]):
                return msg_json(False, "set_stale", status=409)
            body = {"hours": {**now, **body["hours"]}}
        cfg = _finish_cfg(hours=_val_hours(body))
    except (ValueError, KeyError, TypeError):
        return msg_json(False, "bad_set", status=422)
    before = eng.CONFIG
    if eng.save_config(cfg) is not None:
        return msg_json(False, "save_err", status=500)
    await clinic_log.chronicle(before, eng.CONFIG)
    return msg_json(True, "ok_set", data=_hours_data())


# ---------- услуги ----------

def _services_data() -> dict:
    """Услуги для экрана: цена строкой (двуязычная
    — её RO), длительность числом (60 по умолчанию), цвет ключом палитры или
    пусто, врачи списком id (пусто = все)."""
    cfg = eng.CONFIG
    rows = []
    for s in cfg["services"]:
        price = s.get("price", "")
        if isinstance(price, dict):
            price = price.get("ro", "")
        rows.append({
            "id": s["id"], "ro": s["ro"], "ru": s.get("ru", ""),
            "price": str(price or ""),
            "duration": int(s.get("duration") or 60),
            "color": s.get("color", "") if s.get("color") in SVC_PALETTE else "",
            "urgent": bool(s.get("urgent")),
            "docs": list(s.get("docs") or []),
            # «Rechemări»: срок отзыва в месяцах, 0 — не участвует
            "recall": int((s.get("recall") or {}).get("months") or 0),
            # прайс: где показывается — both / agenda / plan, категория
            "where": ctarife.where_out(s["id"]), "cat": eng.service_cat(s["id"]),
        })
    return {
        "services": rows,
        "palette": dict(_PALETTE_RO),
        "durations": list(eng.DURATIONS),
        "dur_step": eng.DUR_STEP,
        "dur_max": eng.DUR_MAX,
        "recalls": [0, *crecall.MONTHS],
        "doctors": [{"id": d["id"], "name": d["name"]} for d in cfg["doctors"]],
        "cats": [dict(c) for c in eng.SERVICE_CATS],
    }


@router.get("/api/settings/services")
async def api_services_get(request: Request):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    return msg_json(True, data=_services_data())


@router.post("/api/settings/services")
async def api_services_save(request: Request):
    """`services` словарём — тронутое (`_services_merge`), списком — таблица старой вкладки целиком."""
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    body = await api_body(request)
    rows = body.get("services") if body else None
    if isinstance(rows, dict):
        try:
            rows = _services_merge(body)
        except ValueError:
            return msg_json(False, "bad_set", status=422)
        if rows is None:
            return msg_json(False, "set_stale", status=409)
        return await _services_save(rows, eng.WHERE_AGENDA)
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return msg_json(False, "bad_set", status=422)
    return await _services_save(rows, body.get("scope"))


def _services_merge(body: dict) -> list[dict] | None:
    """Строки агенды для `_val_services` из тронутого; None — услугу успел сменить или удалить другой."""
    edits, was = body["services"], body.get("was", {})
    new, removed = body.get("new", []), body.get("removed", [])
    if (not isinstance(was, dict) or not isinstance(new, list) or not isinstance(removed, list)
            or not all(isinstance(x, dict) for x in [*edits.values(), *new])
            or not all(isinstance(x, str) for x in removed)):
        raise ValueError("services")
    now = {s["id"]: s for s in _services_data()["services"] if s["where"] != eng.WHERE_PLAN}
    if any(sid not in now for sid in edits):
        return None
    # удалённую и здесь, и там сравнивать не с чем: желаемое уже достигнуто
    if any(_stale(old, now[sid], edits.get(sid, {})) for sid, old in was.items() if sid in now):
        return None
    out = [{"ro": s["ro"], "ru": s["ru"], **edits.get(sid, {}), "id": sid}
           for sid, s in now.items() if sid not in removed]
    return out + [{**row, "id": ""} for row in new]


async def _services_save(rows: list[dict], scope: str | None):
    """Проверка, запись и летопись списка услуг — одна на оба вида тела."""
    prepared = []
    for r in rows:
        row = dict(r)
        if isinstance(row.get("docs"), list):
            row["docs"] = " ".join(str(x) for x in row["docs"])
        if "duration" in row:
            dur = row["duration"]
            row["duration"] = "" if dur in (None, "") else str(dur)
        prepared.append(row)
    try:
        services, seq = _val_services({"services": prepared, "scope": scope})
        cfg = _finish_cfg(services=services, seq=seq)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        if isinstance(e, ValueError) and str(e) == "duration":
            return msg_json(False, "bad_dur", status=422, field="duration")
        if isinstance(e, ValueError) and str(e) == "ro":
            return msg_json(False, "svc_name", status=422, field="ro")
        if isinstance(e, ValueError) and str(e) == "agenda":
            return msg_json(False, "svc_agenda_empty", status=422, field="where")
        if isinstance(e, ValueError) and str(e) in ("where", "cat"):
            return msg_json(False, "bad_set", status=422, field=str(e))
        return msg_json(False, "bad_set", status=422)
    before = eng.CONFIG
    if eng.save_config(cfg) is not None:
        return msg_json(False, "save_err", status=500)
    await clinic_log.chronicle(before, eng.CONFIG)
    return msg_json(True, "ok_set", data=_services_data())


# ---------- шаблоны дневника визита ----------

def _templates_data() -> dict:
    """Услуги прайса с шаблоном дневника: пять граф строками (пустые — ""),
    подписи граф, метки подстановки, заглушка «Exemplu» и встроенные
    заготовки для копирования — всё с сервера."""
    return {
        "services": [{"id": s["id"], "label": s["ro"],
                      "tpl": {k: str((s.get("tpl") or {}).get(k) or "") for k in vtpl.FIELDS}}
                     for s in eng.CONFIG["services"]],
        "fields": [{"id": k, "label": lab, "rows": rows} for k, lab, rows, _ in vtpl.FORM],
        "marks": {"tooth": vtpl.TOOTH, "date": vtpl.DATE},
        "example": dict(vtpl.EXAMPLE),
        # «Copiază din șablon general»: встроенные заготовки как отправная точка;
        # их «__» (место зуба) в копии клиники — метка {dinte}, чтобы зуб
        # подставлялся сам. Сами заготовки не меняются.
        "general": [{**g, "values": {k: v.replace(vtpl.NO_TOOTH, vtpl.TOOTH)
                                     for k, v in g["values"].items()}}
                    for g in vtpl.general()],
        "max": vtpl.MAX_LEN,
    }


@router.get("/api/settings/templates")
async def api_templates_get(request: Request):
    if (deny := api_require(request, PERM_TEMPLATES)) is not None:
        return deny
    return msg_json(True, data=_templates_data())


@router.post("/api/settings/templates")
async def api_templates_save(request: Request):
    """Только тронутые услуги и графы: пустая графа стирается, услуга, удалённая из прайса, пропускается."""
    if (deny := api_require(request, PERM_TEMPLATES)) is not None:
        return deny
    body = await api_body(request)
    sent = body.get("templates") if body else None
    if not isinstance(sent, dict):
        return msg_json(False, "bad_set", status=422)
    services = []
    try:
        for s in eng.CONFIG["services"]:
            entry = dict(s)
            if s["id"] in sent:
                tpl = vtpl.merge(s.get("tpl"), sent[s["id"]])
                entry.pop("tpl", None)
                if tpl:
                    entry["tpl"] = tpl
            services.append(entry)
        cfg = _finish_cfg(services=services)
    except (ValueError, KeyError, TypeError):
        return msg_json(False, "bad_set", status=422)
    if eng.save_config(cfg) is not None:
        return msg_json(False, "save_err", status=500)
    return msg_json(True, "ok_set", data=_templates_data())


# ---------- шаблоны плана лечения ----------

def _plan_templates_data(created: list[str] | None = None) -> dict:
    """Шаблоны плана и прайс для выбора процедуры: цена услуги — строкой
    прайса, как её написала клиника (бывает диапазоном). `created` — id только
    что созданных, в порядке тела записи: экран находит по ним свои новые."""
    services = []
    for o in prices.options(eng.WHERE_PLAN):    # строки прайса плана, по категориям
        s = next(x for x in eng.CONFIG["services"] if x["id"] == o["id"])
        price = s.get("price", "")
        if isinstance(price, dict):
            price = price.get("ro", "")
        services.append({"id": s["id"], "label": s["ro"], "price": str(price or ""),
                         "cat": o["cat"], "cat_name": o["cat_name"]})
    return {"templates": ptpl.catalog(), "services": services, "created": created or [],
            "max": {"name": ptpl.NAME_MAX, "note": ptpl.NOTE_MAX, "rows": ptpl.ROWS_MAX,
                    "price": ptpl.PRICE_MAX, "templates": ptpl.TPL_MAX}}


@router.get("/api/settings/plan-templates")
async def api_plan_templates_get(request: Request):
    if (deny := api_require(request, PERM_TEMPLATES)) is not None:
        return deny
    return msg_json(True, data=_plan_templates_data())


@router.post("/api/settings/plan-templates")
async def api_plan_templates_save(request: Request):
    """Тело — только ТРОНУТОЕ: `templates: {id: {name?, note?, rows?}}` —
    правка, `new: [{name, note, rows}]` — новые, `deleted: [id]` — удалить;
    любой ключ можно не слать. Правило, отказы и запись — `core/plan_tpl`."""
    if (deny := api_require(request, PERM_TEMPLATES)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_ptpl", status=422)
    try:
        err, created = ptpl.store(body)
    except ValueError as e:
        if str(e) == "dup":
            return msg_json(False, "dup_ptpl", status=422, field="name")
        field = str(e) if str(e) in ("name", "note", "rows", "price") else ""
        return msg_json(False, "bad_ptpl", status=422, field=field)
    except (KeyError, TypeError, AttributeError):
        return msg_json(False, "bad_ptpl", status=422)
    if err is not None:
        return msg_json(False, "save_err", status=500)
    return msg_json(True, "ok_set", data=_plan_templates_data(created))


def _groups_data(created: list[str] | None = None) -> dict:
    return {"groups": dgroups.catalog(), "created": created or [],
            "max": {"name": dgroups.NAME_MAX, "groups": dgroups.GROUPS_MAX, "doctors": dgroups.DOCS_MIN}}


@router.get("/api/settings/doctor-groups")
async def api_doctor_groups_get(request: Request):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    return msg_json(True, data=_groups_data())


@router.post("/api/settings/doctor-groups")
async def api_doctor_groups_save(request: Request):
    """Тело — только тронутое: `groups: {id: {name?, doctors?}}`, `new: [{name, doctors}]`, `deleted: [id]`."""
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_grp", status=422)
    try:
        err, created = dgroups.store(body)
    except ValueError as e:
        if str(e) == "dup":
            return msg_json(False, "dup_grp", status=422, field="name")
        return msg_json(False, "bad_grp", status=422, field=str(e) if str(e) in ("name", "doctors") else "")
    except (KeyError, TypeError, AttributeError):
        return msg_json(False, "bad_grp", status=422)
    if err is not None:
        return msg_json(False, "save_err", status=500)
    return msg_json(True, "ok_set", data=_groups_data(created))


# ---------- вид клиники ----------

def _theme_data() -> dict:
    """Стиль, цвет, логотип — и всё, что нужно предпросмотру: палитры
    считает СЕРВЕР (core/theme.py) и отдаёт готовыми."""
    th = theme.current()
    preset_hex = [c for c, _ in theme.PRESETS]
    return {
        "style": th["style"], "primary": th["primary"],
        "custom": th["primary"] not in preset_hex,
        "menu": th["menu"], "font": th["font"], "card": th["card"],
        "styles": [{"key": k, "label": theme.STYLE_LABEL[k][0],
                    "hint": theme.STYLE_LABEL[k][1], "vars": dict(v)}
                   for k, v in theme.STYLES.items()],
        # меню и шрифт: переменные и набор семейств — для предпросмотра
        "menus": [{"key": k, "label": theme.MENU_LABEL[k][0],
                   "hint": theme.MENU_LABEL[k][1], "vars": dict(v)}
                  for k, v in theme.MENUS.items()],
        "fonts": [{"key": k, "label": theme.FONT_LABEL[k][0],
                   "hint": theme.FONT_LABEL[k][1], "stack": s}
                  for k, s in theme.FONTS.items()],
        # вид карточки визита: образец рисует клиент, сервер — подписи
        "cards": [{"key": k, "label": v[0], "hint": v[1]}
                  for k, v in theme.CARD_LABEL.items()],
        "presets": [{"hex": h, "name": n} for h, n in theme.PRESETS],
        "palettes": {st: {c: theme.palette(c, st) for c in preset_hex}
                     for st in theme.STYLES},
        "logo": theme.logo_url(), "logo_topbar": th["logo_topbar"],
        "odo_btn": th["odo_btn"],
        "odo_modes": [{"key": k, "label": v[0], "hint": v[1]}
                      for k, v in theme.ODO_LABEL.items()],
        "cols": th["cols"],
        "cols_modes": [{"key": k, "label": v} for k, v in theme.COLS_LABEL.items()],
        "tile_fill": th["tile_fill"],
        "fill_modes": [{"key": k, "label": v[0], "hint": v[1]}
                       for k, v in theme.FILL_LABEL.items()],
        "logo_max_mb": theme.LOGO_MAX // (1024 * 1024),
    }


@router.get("/api/settings/theme")
async def api_theme_get(request: Request):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    return msg_json(True, data=_theme_data())


@router.get("/api/settings/theme/palette")
async def api_theme_palette(request: Request, c: str = "", style: str = ""):
    """Палитра своего цвета для предпросмотра — тот же расчёт, что уедет в
    CSS при сохранении; клиент его не повторяет."""
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    rgb = theme.parse_hex(c)
    if rgb is None:
        return msg_json(False, "bad_set", status=422, field="primary")
    st = style if style in theme.STYLES else theme.DEFAULT_STYLE
    return msg_json(True, data=theme.palette(theme.to_hex(rgb), st))


@router.post("/api/settings/theme")
async def api_theme_save(request: Request):
    """Поля темы (`style`, `primary`/`custom`, `menu`, `font`, `card`, `logo_topbar`, `odo_btn`, `cols`, `tile_fill`) — `_val_theme`."""
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_set", status=422)
    try:
        cfg = _finish_cfg(theme=_val_theme({
            "style": body.get("style", ""), "primary": str(body.get("primary") or ""),
            "custom": str(body.get("custom") or ""),
            "menu": str(body.get("menu") or ""), "font": str(body.get("font") or ""),
            "card": str(body.get("card") or ""),
            "logo_topbar": bool(body.get("logo_topbar")),
            "odo_btn": body.get("odo_btn"), "cols": body.get("cols"), "tile_fill": body.get("tile_fill")}))
    except ValueError as e:
        field = str(e) if str(e) in ("style", "primary", "menu", "font", "card", "odo_btn", "cols",
                                     "tile_fill") else ""
        return msg_json(False, "bad_set", status=422, field=field)
    except (KeyError, TypeError):
        return msg_json(False, "bad_set", status=422)
    if eng.save_config(cfg) is not None:
        return msg_json(False, "save_err", status=500)
    return msg_json(True, "ok_theme", data=_theme_data())


@router.post("/api/settings/theme/logo")
async def api_theme_logo(request: Request, file: UploadFile = File(...)):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    data = await file.read(theme.LOGO_MAX + 1)
    await file.close()
    code = _logo_action(data)
    ok = code == "ok_logo"
    return msg_json(ok, code, data=_theme_data() if ok else None,
                    status=200 if ok else (500 if code == "save_err" else 422))


@router.post("/api/settings/theme/logo/delete")
async def api_theme_logo_delete(request: Request):
    if (deny := api_require(request, PERM_CLINIC)) is not None:
        return deny
    code = _logo_action(None)
    ok = code == "no_logo"
    return msg_json(ok, code, data=_theme_data() if ok else None,
                    status=200 if ok else 500)


# ---------- безопасность: учётки и свой PIN ----------

# Отказ проверки — 422; спор с состоянием клиники (чужой PIN, последний
# директор, своя учётка, блокировка) — 409.
_USER_HTTP = {"bad_user": 422, "bad_pin": 422, "dup_user": 409, "last_dir": 409,
              "self_user": 409, "lock_pin": 409, "uid_taken": 409}


async def _security_data(request: Request) -> dict:
    last = await _last_logins()
    return {
        "users": [{"id": u["id"], "name": u["name"], "role": u["role"],
                   "doctor_id": u.get("doctor_id", ""),
                   "last_login": last.get(u["id"], "")} for u in all_users()],
        "roles": dict(ROLE_LABEL),
        "doctors": [{"id": k, "name": v} for k, v in eng.DOCTORS.items()],
        "me": _me(request),
        # свой PIN меняется и из сети — он требует старый
        "remote": remote_notice(request),
        # минимум — по состоянию сети (6 при включённом доступе), функцией
        "pin": {"min": pin_min(), "max": PIN_MAX},
        "clinic_by": _clinic_by_state(request),
        "changes": await clinic_log.changes() if _can_users() else None,
    }


def _can_users() -> bool:
    """Тот, кто ведёт учётки, — директор при любом выборе: `PERM_USERS` выбором не отдаётся."""
    me = request_user()
    return me is not None and can(me, PERM_USERS)


def _clinic_by_state(request: Request) -> dict | None:
    """Выбор директора «Setările clinicii le schimbă». Варианты — из `auth.CLINIC_ROLES`,
    перечни «откроется / останется» — из таблицы прав плиток (`routes.clinic_grant`).
    None — выбирать не вправе (выдача прав живёт рядом с учётками)."""
    if not _pin_rec() or not _can_users():
        return None
    return {"title": CLINIC_BY_TITLE, "value": clinic_by(),
            "options": [{"value": k, "label": CLINIC_LABEL[k]} for k in CLINIC_ROLES],
            **clinic_grant(), "note": CLINIC_BY_NOTE, "remote": remote_notice(request)}


def _me(request: Request) -> str:
    return str((current_user(request) or {}).get("id") or "")


@router.get("/api/settings/security")
async def api_security(request: Request):
    """Раздел есть только у клиники с PIN-файлом (в облаке людей нет)."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if not _pin_rec():
        return msg_json(False, status=404)
    return msg_json(True, data=await _security_data(request))


@router.post("/api/settings/users")
async def api_user_save(request: Request):
    """Завести или поправить сотрудника — правила `_apply_user`: уникальный
    PIN, последний директор, длина PIN. Форма добавления шлёт `new: true` без
    `uid` — id выбирает сервер; строка сотрудника — его `uid`."""
    if (deny := api_require(request, PERM_USERS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_user", status=422)
    if "was" in body:
        # строка сотрудника шлёт только тронутое: иначе старая вкладка вернула бы снятую роль,
        # а PIN, сохранённый удалённой учётке, завёл бы её заново
        now = next((u for u in all_users() if u["id"] == body.get("uid")), None)
        if not isinstance(body["was"], dict):
            return msg_json(False, "bad_user", status=422)
        if now is None or _stale(body["was"], now, body):
            return msg_json(False, "set_stale", status=409)
        body = {**now, **body}
    s = lambda k: str(body.get(k) or "")  # noqa: E731 — три вызова, не функция
    # до записи: новый PIN меняет `sid`, и кука этого же запроса перестаёт узнаваться
    me, before = _me(request), {u["id"]: u for u in all_users()}
    code = await _apply_user(s("uid"), name=s("name"), role=s("role"),
                             doctor_id=s("doctor_id"), pin=s("pin"),
                             new=body.get("new") is True)
    if code != "ok_user":
        return msg_json(False, code, status=_USER_HTTP.get(code, 422))
    pin = bool(s("pin").strip())
    for u in all_users():
        if u["id"] == s("uid").strip().lower() or u["id"] not in before:
            await _log_access(clinic_log.user_lines(before.get(u["id"]), u, pin))
    await app_phones.swept()
    resp = msg_json(True, code, data={**await _security_data(request), "me": me})
    if pin and me and me == s("uid").strip().lower():
        return _set_auth_cookie(resp, find_user(me))
    return resp


async def _log_access(lines: list[str]) -> None:
    """Права людей — в летопись клиники, её читает «Modificări în setări»."""
    actor = (request_user() or {}).get("name") or "director"
    for line in lines:
        await db.log_clinic_event(clinic_log.ACCESS, line, actor=actor)


@router.post("/api/settings/security/clinic-by")
async def api_security_clinic_by(request: Request):
    """«Setările clinicii le schimbă»: `{"value": режим из auth.CLINIC_ROLES}`. Как выбор
    «кто обновляет»: пишет только тот, кто ведёт учётки, с ПК программы; выбор лежит в
    auth.json под сигнализацией — отпечаток обновляется сразу за записью. Ответ — свежая
    модель экрана."""
    if (deny := api_require(request, PERM_USERS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    if not _pin_rec():
        return msg_json(False, status=404)
    body = await api_body(request)
    mode = (body or {}).get("value")
    if not isinstance(mode, str) or mode not in CLINIC_ROLES:
        return msg_json(False, "bad_set", status=422, field="value")
    if mode != clinic_by():
        set_clinic_by(mode)
        await remember_auth_file()
        await _log_access([f"{CLINIC_BY_TITLE}: {CLINIC_LABEL[mode]}"])
    return msg_json(True, "ok_set", data=await _security_data(request))


@router.post("/api/settings/users/{uid}/delete")
async def api_user_delete(request: Request, uid: str):
    if (deny := api_require(request, PERM_USERS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    gone = next((u for u in all_users() if u["id"] == uid), None)
    code = await _drop_user(_me(request), uid)
    if code != "ok_user_del":
        return msg_json(False, code, status=_USER_HTTP.get(code, 422))
    await _log_access(clinic_log.user_lines(gone, None))
    await app_phones.swept()
    return msg_json(True, code, data=await _security_data(request))


@router.post("/api/settings/pin")
async def api_pin_change(request: Request):
    """Смена СВОЕГО PIN — та же `change_pin`, что у формы. Удача вращает ключ
    подписи, поэтому ответ несёт свежую куку: иначе следующий запрос этой же
    вкладки выкинул бы на вход."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_pin", status=422)
    s = lambda k: str(body.get(k) or "")  # noqa: E731
    code, who = await change_pin(s("old_pin"), s("new1"), s("new2"),
                                 client_peer(request), uid=_me(request))
    if code != "ok_pin":
        return msg_json(False, code, status=_USER_HTTP.get(code, 422))
    return _set_auth_cookie(msg_json(True, code), who)


# ---------- копия ----------
# каждый ответ несёт одну модель экрана целиком: второго состояния в клиенте нет

ARCHIVES_SHOWN = 30


def _archives_in(folder: str) -> list[dict]:
    """Архивы в папке назначения, новейшими вперёд: свои (`dentpilot-auto-*`)
    и ручные экспорты, положенные туда рукой."""
    out = []
    if not folder:
        return out
    try:
        d = pathlib.Path(folder)
        files = [p for p in d.glob("*.zip") if p.is_file()] if d.is_dir() else []
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[:ARCHIVES_SHOWN]:
            stt = p.stat()
            made = datetime.fromtimestamp(stt.st_mtime, eng.TZ).strftime("%d.%m.%Y %H:%M")
            out.append({"name": p.name, "size": stt.st_size, "made": made, "day": made[:10]})
    except OSError:
        return out
    return out


def _backup_data(request: Request) -> dict:
    d = _data_dir()
    st = backup_loop.state()
    return {"min_pass": bkp.MIN_PASS, "filename": bkp.archive_name(),
            "auto": st,
            "restore": {"local": restore.local_copies(d) if d else [],
                        "archives": _archives_in(st["folder"]),
                        "staged": restore.summary(d) if d else None,
                        "pending": bool(d and restore.pending(d)),
                        "schema": db.SCHEMA_VERSION},
            "remote": remote_notice(request)}


@router.get("/api/settings/backup")
async def api_backup(request: Request):
    """Модель экрана: порог пароля и имя архива (сама выгрузка остаётся за
    `POST /admin/backup/export`: файл идёт обычной формой, браузер скачивает
    ответ потоком), состояние внешней копии, кандидаты на восстановление."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if not bkp.available():
        return msg_json(False, status=404)
    return msg_json(True, data=_backup_data(request))


def _folder_check(folder: str) -> str | None:
    """Папка назначения: абсолютная, существует, пишется, НЕ внутри папки
    данных (копия на том же месте, что и база, — не копия). Код отказа или None."""
    try:
        p = pathlib.Path(folder)
        if not p.is_absolute() or not p.is_dir():
            return "bad_bkp_folder"
        d = _data_dir()
        for inside in (d, paths.data_root()):
            if inside is not None and (p.resolve() == inside.resolve()
                                       or inside.resolve() in p.resolve().parents):
                return "bad_bkp_inside"
        probe = p / f".dentpilot-write-test-{os.getpid()}"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError:
        return "bad_bkp_folder"
    return None


@router.post("/api/settings/backup/auto")
async def api_backup_auto(request: Request):
    """{enabled?, folder?, password?} — только тронутое: нет ключа = не сообщали, `folder: ""` — выключить."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_set", status=422)
    enabled = bool(body["enabled"]) if "enabled" in body else backup_loop.enabled()
    was = backup_loop.folder()
    touched_folder = "folder" in body
    folder = (str(body.get("folder") or "").strip().strip("\"'") if touched_folder
              else backup_loop.folder())
    pw = str(body.get("password") or "")
    if touched_folder and folder and (err := _folder_check(folder)) is not None:
        return msg_json(False, err, status=422, field="folder")
    if pw and len(pw) < bkp.MIN_PASS:
        return msg_json(False, "bad_bkp_pass", status=422, field="password")
    if touched_folder and folder and not pw and not backup_loop.password():
        return msg_json(False, "bad_bkp_pass", status=422, field="password")
    try:
        cfg = _finish_cfg(backup={"folder": folder, "enabled": enabled})
    except (ValueError, KeyError, TypeError):
        return msg_json(False, "bad_set", status=422)
    if pw:
        try:
            backup_loop.set_password(pw)
        except OSError as ex:
            logging.getLogger("settings").warning("backup pass: %r", ex)
            return msg_json(False, "bad_env", status=500)
    if eng.save_config(cfg) is not None:
        return msg_json(False, "save_err", status=500)
    here = await backup_loop.saved(was)
    if touched_folder:
        code = ("ok_bkp_kept" if here else "ok_bkp_auto") if folder else "ok_bkp_off"
    else:
        code = "ok_bkp_on" if enabled else "ok_bkp_stop"
    logging.getLogger("settings").warning("backup settings: daily %s, folder %r",
                                          "on" if enabled else "OFF", folder)
    return msg_json(True, code, data=_backup_data(request))


@router.post("/api/settings/backup/auto/run")
async def api_backup_auto_run(request: Request):
    """«Fă o copie acum»: внешняя копия сейчас, ответ — свежая модель; отказ
    приходит словами цикла (тот же текст, что в ленте и баннере)."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if not backup_loop.folder():
        return msg_json(False, "bad_bkp_unset", status=409)
    try:
        err = await backup_loop.run_external()
    except backup_loop.ExtBusy:
        return msg_json(True, "bkp_busy", data=_backup_data(request))
    if err:
        return msg_json(False, "bad_bkp_auto", status=500, data=_backup_data(request),
                        text=f"{msg_text('bad_bkp_auto')}: {err}")
    return msg_json(True, "ok_bkp_run", data=_backup_data(request))


_stage_lock = asyncio.Lock()


@router.post("/api/settings/backup/restore/stage")
async def api_restore_stage(request: Request):
    """Принять копию и показать, что внутри, ДО подтверждения.
    {kind: local|archive|path, name|path, password}. `local` — копия из
    data\\backups (под ключом картотеки), `archive` — архив из папки
    назначения по имени, `path` — архив по полному пути (флешка)."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    d = _data_dir()
    body = await api_body(request)
    if body is None or d is None:
        return msg_json(False, "bad_rst_src", status=422)
    # папка приёмки одна: вторая проверка разом с первой стёрла бы её файлы посреди записи
    async with _stage_lock:
        return await _stage(request, d, body)


async def _stage(request: Request, d: pathlib.Path, body: dict):
    kind = str(body.get("kind") or "")
    pw = str(body.get("password") or "")
    try:
        if kind == "local":
            key = dbkey.load() if dbkey.enabled() else None
            if dbkey.enabled() and key is None:
                raise restore.RestoreError("bad_rst_file", "cheia bazei nu poate fi citită")
            s = await asyncio.to_thread(restore.stage_local, d, str(body.get("name") or ""), key)
        elif kind in ("archive", "path"):
            if kind == "archive":
                name = str(body.get("name") or "")
                if not backup_loop.folder() or "/" in name or "\\" in name or not name:
                    raise restore.RestoreError("bad_rst_src", f"nume nepermis: {name!r}")
                src = pathlib.Path(backup_loop.folder()) / name
            else:
                src = pathlib.Path(str(body.get("path") or "").strip().strip("\"'"))
                if not src.is_absolute():
                    raise restore.RestoreError("bad_rst_src", f"cale relativă: {src}")
            s = await asyncio.to_thread(restore.stage_archive, d, src, pw)
        else:
            raise restore.RestoreError("bad_rst_src", f"kind={kind!r}")
    except restore.RestoreError as ex:
        logging.getLogger("settings").warning("restore stage: %s (%s)", ex.code, ex.detail)
        return msg_json(False, ex.code, status=422, data=_backup_data(request))
    except OSError as ex:
        logging.getLogger("settings").warning("restore stage: %r", ex)
        return msg_json(False, "bad_rst_file", status=500, data=_backup_data(request))
    if int(s.get("schema") or 0) > db.SCHEMA_VERSION:
        restore.cancel(d)
        return msg_json(False, "bad_rst_newer", status=409, data=_backup_data(request))
    return msg_json(True, "ok_rst_staged", data=_backup_data(request))


@router.post("/api/settings/backup/restore/confirm")
async def api_restore_confirm(request: Request):
    """Заказать восстановление принятой копии лаунчеру и перезапустить
    программу — как выключение шифрования (`api_crypt_off`): подмену базы
    делает только лаунчер до старта приложения."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    d = _data_dir()
    if d is None or not restore.request(d):
        return msg_json(False, "bad_rst_none", status=409, data=_backup_data(request))
    logging.getLogger("settings").warning("restore ordered: %s", restore.summary(d))
    auto = upd.restart_app() is None
    desktop = upd.is_desktop()
    return msg_json(True, "ok_rst_ordered", data={
        **_backup_data(request), "restart": auto,
        "text": f"{msg_text('ok_rst_ordered')} — {restart_text(auto)}" if desktop else "",
        "note": RESTART_NOTE if desktop else "",
    })


@router.post("/api/settings/backup/restore/cancel")
async def api_restore_cancel(request: Request):
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    d = _data_dir()
    if d is not None:
        restore.cancel(d)
    return msg_json(True, "ok_rst_cancel", data=_backup_data(request))


# ---------- SMS-пакет: Setări › SMS ----------
# чтение и переключатели — по праву экрана SMS; «Comandă» и тестовая SMS — только директору

_SMS_OUTCOME = {sms_loop.wire.OFFLINE: ("sms_offline", 503), sms_loop.wire.REFUSED: ("sms_token", 503)}


async def _sms_data() -> dict:
    me = request_user()
    return {**sms_loop.screen(), "can_order": me is None or can(me, PERM_SETTINGS),
            "can_places": me is None or can(me, PERM_PLACES), "can_auto": me is None or can(me, PERM_SETTINGS),
            "offer_edition": splan.OFFER_ACK_EDITION, **await _offer_view(),
            "visit": _visit_view(),
            "support": {"phone": SUPPORT_PHONE, "email": FEEDBACK_EMAIL}}


def _visit_view() -> dict:
    """Ссылка на визит без вопроса (Plus): уходит ли она и как выглядит SMS на завтра; адрес — образец."""
    now = datetime.now(eng.TZ)
    starts = (now + timedelta(days=1)).replace(hour=12, minute=0)
    out = {}
    for lang in splan.LANGS if sms_loop.available() else ():
        text = splan.text(lang, splan.STANDARD, clinic=eng.CLINIC_NAME, phone=eng.CLINIC_PHONE,
                          phone_line=sms_loop.settings()[splan.PHONE_LINE_KEY], starts=starts, on_day=now.date(),
                          link=plink_loop.preview_url(), ask=False)
        out[lang] = {"text": text, "segments": srule.parts(text)[2]}
    return {"on": plink_loop.visit_link_on(), "parts": splan.LINK_PARTS, "preview": out}


async def _offer_view() -> dict:
    """Блок «Locuri eliberate» экрана SMS: стоп-краны поставщика (`offer_stop`; SMS — и по месту,
    вставшему на стоп-кран при выдаче кодов) и строка чисел окна «Am citit și accept»
    (`offer_stats`, пусто — нажатий не было). Без права Premium — ничего."""
    if not plink_loop.allowed():
        return {"offer_stop": {"sms": False, "auto": False}, "offer_stats": ""}
    flags = plink_loop.offer_flags()
    s = sms_loop.settings()
    n, m, x = await db.offer_ack_stats(datetime.now(timezone.utc) - timedelta(days=cwait.ACK_DAYS))
    return {"offer_stop": {"sms": not flags["sms"] or await db.offers_on_hold("stop") > 0,
                           "auto": splan.offer_auto(s) and flags["known"] and not flags["auto"]},
            "offer_stats": cwait.ack_line(n, m, x)}


# летопись клиники о местах SMS-ом: ключ → слова «включено» / «выключено»
_OFFER_EVENT = {"offer": ("SMS despre locurile eliberate: pornite", "SMS despre locurile eliberate: oprite"),
                "offer_auto": ("Mutare automată la apăsarea pacientului: pornită",
                               "Mutare automată la apăsarea pacientului: oprită")}


def _offer_link(body: dict, new: dict, was: dict) -> tuple[dict | None, list[str], str]:
    """Ключи мест в `link` после прав: (link, строки летописи, код отказа). Форма уходит
    целиком, поэтому чего вошедший не вправе менять, остаётся сохранённым, а не отказом.
    `offer_ack` пишет только сервер — по `offer_accept` директора, номером нынешней редакции."""
    me = request_user()
    lk = dict(new)
    if not (me is None or can(me, PERM_PLACES)):
        lk.update({k: was[k] for k in splan.OFFER_PLACE_KEYS})
    boss = me is None or can(me, PERM_SETTINGS)
    if not boss:
        lk["offer_auto"] = was["offer_auto"]
    lk["offer_ack"] = was["offer_ack"]
    # без права Premium места SMS-ом не включаются (выключить можно всегда) — как ссылка
    if not plink_loop.allowed():
        lk["offer"] = lk["offer"] and was["offer"]
        lk["offer_auto"] = lk["offer_auto"] and was["offer_auto"]
    who = db._actor_now()
    lines = []
    accept = body.get("offer_accept")
    if accept is not None:
        if not boss:
            return None, [], "no_access"
        if accept != splan.OFFER_ACK_EDITION:
            return None, [], "offer_ack"
        lk["offer_ack"] = {"ed": splan.OFFER_ACK_EDITION, "by": who,
                           "at": db._utcnow_iso()}
        lines.append(f"Mutare automată: „Am citit și accept” (ediția {splan.OFFER_ACK_EDITION})")
    if lk["offer_auto"] and not was["offer_auto"] and not splan.offer_ack_ok({splan.LINK_KEY: lk}):
        return None, [], "offer_ack"
    for key, (on, off) in _OFFER_EVENT.items():
        if lk[key] != was[key]:
            lines.append(on if lk[key] else off)
    return lk, lines, ""


def _sms_fail(outcome: str, body: dict, *, field: str = ""):
    if outcome == sms_loop.wire.DENIED:
        return msg_json(False, "sms_denied", status=409, field=field,
                        text=str(body.get("text") or ""), data={"reason": body.get("code") or ""})
    code, status = _SMS_OUTCOME.get(outcome, ("sms_offline", 503))
    return msg_json(False, code, status=status)


@router.get("/api/settings/sms")
async def api_sms_get(request: Request):
    # экран SMS — директору и регистратуре, врачу нет; то же право, что у галочки окна записи
    # и у страницы экрана
    if (deny := api_require(request, PERM_SMS)) is not None:
        return deny
    return msg_json(True, data=await _sms_data())


@router.post("/api/settings/sms")
async def api_sms_save(request: Request):
    """Переключатели целиком ({day_before, same_day, phone_line}): кривое —
    умолчание (`sms_plan.settings`); цикл будится сразу — включённое событие
    может быть «уже пора»."""
    if (deny := api_require(request, PERM_SMS)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_sms", status=422)
    try:
        new = splan.settings(body)
        old = sms_loop.settings()
        # ответ ссылкой без права Premium не включается (выключить можно всегда):
        # иначе галочка, поставленная на Plus, заработала бы сама при переходе на
        # Premium — без предупреждения «2 SMS» перед глазами директора
        if not plink_loop.allowed() and not splan.link_confirm(old):
            new[splan.LINK_KEY] = {**new[splan.LINK_KEY], "confirm": False}
        lk, lines, refusal = _offer_link(body, new[splan.LINK_KEY], old[splan.LINK_KEY])
        if refusal:
            return msg_json(False, refusal, status=403 if refusal == "no_access" else 409, data=await _sms_data())
        new[splan.LINK_KEY] = lk
        cfg = _finish_cfg(sms=new)
    except (ValueError, KeyError, TypeError):
        return msg_json(False, "bad_sms", status=422)
    if eng.save_config(cfg) is not None:
        return msg_json(False, "save_err", status=500)
    for line in lines:
        await db.log_clinic_event("offer", line, db._actor_now())
    sms_loop.wake()
    await sms_loop.recount()
    return msg_json(True, "ok_sms", data=await _sms_data())


@router.post("/api/settings/sms/refresh")
async def api_sms_refresh(request: Request):
    """«Verifică acum»: счёт перечитывается у сервера, очередь — следующим тиком."""
    if (deny := api_require(request, PERM_SMS)) is not None:
        return deny
    if not sms_loop.available():
        return msg_json(False, "sms_unavailable", status=409)
    outcome = await sms_loop.refresh_account(force=True)
    sms_loop.wake()
    await sms_loop.recount(checked=outcome == sms_loop.wire.OK)
    if outcome in (sms_loop.wire.OK, sms_loop.wire.DENIED):
        return msg_json(True, data=await _sms_data())
    return _sms_fail(outcome, {})


@router.post("/api/settings/sms/order")
async def api_sms_order(request: Request):
    """{pack: N} — пополнение, {name: 1} — год своего имени; директору. Нота и
    страница оплаты — ответом сервера, письмо — на e-mail клиники. `screen` — свежие
    данные экрана: счёт перечитан после заказа, и блок ожидающей ноты встаёт сразу."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_sms", status=422)
    if not sms_loop.available():
        return msg_json(False, "sms_unavailable", status=409)
    try:
        pack = int(body.get("pack") or 0)
    except (TypeError, ValueError):
        pack = 0
    outcome, data = await sms_loop.order(pack=pack, name=bool(body.get("name")))
    if outcome != sms_loop.wire.OK:
        return _sms_fail(outcome, data)
    return msg_json(True, "sms_order_ok",
                    data={**{k: data.get(k) for k in ("kind", "reference", "amount", "units", "pay_url", "created")},
                          "screen": await _sms_data()})


@router.post("/api/settings/sms/sender")
async def api_sms_sender(request: Request):
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_sms", status=422)
    if not sms_loop.available():
        return msg_json(False, "sms_unavailable", status=409)
    outcome, data = await sms_loop.request_sender(str(body.get("name") or ""))
    if outcome != sms_loop.wire.OK:
        return _sms_fail(outcome, data, field="name")
    return msg_json(True, "sms_sender_ok", data=await _sms_data())


@router.post("/api/settings/sms/test")
async def api_sms_test(request: Request):
    """Тестовая SMS на номер директора — из пакета клиники, мимо очереди."""
    if (deny := api_require(request, PERM_SETTINGS)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_sms", status=422)
    if not sms_loop.available():
        return msg_json(False, "sms_unavailable", status=409)
    outcome, data = await sms_loop.send_test(str(body.get("phone") or ""))
    if outcome != sms_loop.wire.OK:
        return _sms_fail(outcome, data, field="phone")
    return msg_json(True, "sms_test_ok", data=await _sms_data())
