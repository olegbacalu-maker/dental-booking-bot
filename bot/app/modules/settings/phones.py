"""JSON API «Acces de pe telefon»: копия на сервере, люди с телефонами, подключение; порядок держат `core/app_*`."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Request

from ... import db
from ... import engine as eng
from ...core import app_copy, app_keys, app_loop, app_people, app_phones, auth, clinic_log
from ...core import license as lic
from ...core.api import api_body, api_guard, api_require
from ...core.app_key import KeyProblem
from ...core.auth import PERM_USERS, can, client_is_local, current_user, local_only
from ...core.layout import dmy, msg_json, msg_view

log = logging.getLogger("phones")

# без prefix: карта экранов и сторож раскладки читают полный адрес из декоратора
router = APIRouter()

_HTTP = {app_phones.OFFLINE: 503, app_phones.KEY_FAIL: 503}
READY = (app_copy.LA_ZI, app_copy.RAMANE)       # копия на сервере целая: телефону есть что открыть
CALM = (*READY, app_copy.PRIMA, app_copy.SE_STERGE, app_copy.OPRITA)      # состояния, остальное — отказ
WORDS = (app_keys.STALE, "opt_off", "opt_neplatit", "no_acord", "quota")

FISE = ("fisa", "cont")      # к одной фише относятся и лист, и деньги: человек считает фиши, а не карточки
# прочее, что телефон не получил: вид карточки или пометка → слово экрану
LIPSA = {"zi": "zi", "a": "zi", "cereri": "cereri", "q": "cereri", "bani": "bani", "m": "bani", "clinica": "clinica", "profil": "clinica", "idx": "idx"}

ALEGE_DAYS = 14             # столько сервер держит всех, когда людей стало больше, чем мест

# дата текста едет экрану вместе с ним и возвращается отметкой: летопись называет то, что директор видел
ACK_DATE = "28.12.2026"
ACK = ("Telefonul se blochează singur, cu cod, amprentă sau față.", "Îl folosește numai {nume}.",
       "Dacă îl pierde, spune imediat directorului.")
ROLE_SEES = {auth.ROLE_MEDIC: "vede programările sale și toate fișele", auth.ROLE_RECEPTIE: "vede toți medicii",
             auth.ROLE_DIRECTOR: "vede toată clinica"}
NO_DOCTOR = "Legați întâi contul de un medic: Setări › Utilizatori."


def _closed(request: Request):
    """Кому раздела нет: не директору — словами, директору без опции — как у выключенного раздела."""
    if not can(current_user(request), PERM_USERS):
        return msg_json(False, "phone_director", status=403)
    return None if app_phones.shown() else msg_json(False, status=404)


def _citire() -> bool:
    """Режим чтения: закрыть доступ и выключить копию можно, и сервер узнаёт сразу; карточки ждут оплаты."""
    return bool(lic.refuses("/api/settings/phones/copy/keys", "POST"))


def _window() -> dict | None:
    """Окно для экрана; `notice` — почему встало, словами сервера."""
    w = app_phones.window()
    if w is None:
        return None
    offline = w.pop("offline")
    code = app_phones.NO if w["state"] == app_phones.REFUSED else app_phones.OFFLINE if offline else ""
    return {**w, "notice": msg_view(code) if code else None}


def sees(user: dict) -> tuple[list[str], list[str]]:
    """Что увидит и чего не увидит телефон этого человека — из тех же прав, по которым ему дадут ключи."""
    keys = app_keys.drepturi(user)
    every, cont = auth.can(user, auth.PERM_SCHEDULE_ALL), app_keys.CONT in keys
    bani, cereri = app_keys.BANI in keys, app_keys.CERERI in keys
    yes = ["Programările tuturor medicilor" if every else "Doar programările sale",
           "Fișele și datoria pacientului" if cont else "Fișele pacienților", "Scrie, mută și anulează vizite"]
    no = ["IDNP-ul și adresa", "Radiografiile și documentele"]
    return (yes + ["Banii încasați pe zi"] * bani + ["Cererile pacienților"] * cereri,
            ["Banii încasați pe zi"] * (not bani) + ["Datoria pacientului"] * (not cont) + ["Jurnalul altor medici"] * (not every) + no)


def _moment(ms: int | None) -> dict | None:
    if not ms:
        return None
    at = datetime.fromtimestamp(ms / 1000, eng.TZ)
    return {"zi": f"{at:%d.%m.%Y}", "ora": f"{at:%H:%M}", "ms": ms}


def _notice(stare: str) -> dict | None:
    """Отказ, из-за которого копия стоит, словами: что случилось и что сделать."""
    if stare in CALM:
        return None
    return msg_view("copie_key_fail" if stare == app_phones.KEY_FAIL else stare if stare in WORDS else "copie_asteapta")


def _lipsa(kinds: set[str]) -> list[str]:
    """Чего, кроме фиш, телефон не получил, по порядку экрана; незнакомое — «alte», а не молчание."""
    said = {LIPSA.get(k, "alte") for k in kinds.difference(FISE)}
    return [x for x in (*dict.fromkeys(LIPSA.values()), "alte") if x in said]


async def _copy(elsewhere: bool = False) -> dict:
    st = app_copy.status()
    try:
        rekey = any(not x.get("scris") for x in await asyncio.to_thread(app_keys.nedus))
    except OSError:
        rekey = False
    lost = [x.split("|", 1) for x in st["nu_s_au_strans"]]
    e = await app_copy.ecran()
    away, erased = st["stare"] == app_copy.OPRITA, datetime.fromisoformat(e["stearsa"]) if e["stearsa"] else None
    stare = app_copy.SE_STERGE if away and e["stearsa"] == "" else st["stare"]
    if stare == app_copy.SE_STERGE and elsewhere:
        stare = app_copy.OPRITA         # приём у другого компьютера: этот до сервера не дойдёт и ждал бы вечно
    return {"on": st["on"], "stare": stare, "stale": st["stare"] == app_keys.STALE, "notice": _notice(st["stare"]),
            "rekey": st["on"] and rekey and st["stare"] == app_copy.RAMANE, "fise": e["fise"], "total": e["fise_total"],
            "at": _moment(st["at"]), "failed": len({v for k, v in lost if k in FISE}),
            "missing": _lipsa({k for k, _v in lost}),
            # состояние меняет только проход, дошедший до сервера: без связи «la zi» стояло бы на экране днями
            "late": st["on"] and not app_loop.status()["works"], "left": away and e["la_server"] and e["stearsa"] != "",
            "erased": _moment(int(erased.timestamp() * 1000)) if away and erased and not e["la_server"] else None,
            # чего не хватает, чтобы включить: сервер молчал — не знаем и не говорим, решает его ответ на кнопку
            "need": msg_view("opt_off" if e["on"] is False else "no_acord") if away and False in (e["on"], e["acord"]) else None}


async def _data(request: Request) -> dict:
    model, team = await app_phones.data(), await app_people.lista()
    for r in (*model["phones"], *(r for o in team["oameni"] for r in o["phones"])):
        if r["state"] == "off_wait" and app_copy.oprit_pe_server(r["id"]):
            r["state"] = "off"
    users = {u["id"]: u for u in auth.all_users()}
    people = []
    for o in team["oameni"]:
        yes, no = sees(users.get(o["uid"]) or {})
        people.append({**o, "sees": ROLE_SEES.get(o["role"], ""), "vede": yes, "nu_vede": no, "why": "" if o["gata"] else NO_DOCTOR,
                       "ack": [x.format(nume=o["name"]) for x in ACK]})
    known = {r["id"] for o in people for r in o["phones"]}
    since, here = team["peste_la"], client_is_local(request)
    return {"max": team["max"] or model["max"], "people": people,
            "n": sum(any(r["state"] not in ("off", "off_wait") for r in o["phones"]) for o in people),
            "until": dmy((date.fromisoformat(since[:10]) + timedelta(days=ALEGE_DAYS)).isoformat()) if since else "",
            "readonly": _citire(), "others": [r for r in model["phones"] if r["id"] not in known],
            "copy": await _copy(model["elsewhere"]), "ack": ACK_DATE, "elsewhere": msg_view("copie_elsewhere") if model["elsewhere"] else None,
            "account": f"/cont/{lic.pay_ticket()}" if here and lic.cont_available() else None,
            "remote": None if here else msg_view("phone_local")}


async def _reply(request: Request, code: str, ok: bool, field: str = "", status: int = 409):
    return msg_json(ok, code, status=200 if ok else _HTTP.get(code, status), field=field, data=await _data(request))


@router.get("/api/settings/phones")
async def api_phones(request: Request):
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    return msg_json(True, data=await _data(request))


# ---------- копия ----------


@router.post("/api/settings/phones/copy")
async def api_copy_switch(request: Request):
    """Переключатель копии: `{"on": true | false}`."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    on = (await api_body(request) or {}).get("on")
    if not isinstance(on, bool):
        return await _reply(request, "bad_set", False, "on", 422)
    code = await (app_copy.porneste if on else app_copy.opreste)(db._actor_now())
    ok = code in (app_copy.PORNITA, app_copy.STERGE)
    # отказ сервера без своих слов человеку — «не ответил», а не пустая плашка
    return await _reply(request, code if ok or msg_view(code)["text"] else app_phones.OFFLINE, ok)


@router.post("/api/settings/phones/copy/check")
async def api_copy_check(request: Request):
    """«Verifică copia»."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    ok = app_copy.status()["stare"] in READY and await app_copy.verifica()
    return await _reply(request, "copie_se_verifica" if ok else "copie_nu_verifica", ok)


@router.post("/api/settings/phones/copy/keys")
async def api_copy_keys(request: Request):
    """«Schimbă cheile»: `{"yes": true}` — директор ответил на вопрос; без ответа ключи прежние."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    if (await api_body(request) or {}).get("yes") is not True:
        return await _reply(request, "bad_set", False, "yes", 422)
    if not app_copy.status()["on"]:
        return await _reply(request, "copie_oprita", False)
    try:
        await asyncio.to_thread(app_keys.cheile_noi)
    except (KeyProblem, OSError) as e:
        log.warning("phones: keys not changed: %s", type(e).__name__)
        return await _reply(request, "copie_key_fail", False, status=503)
    await db.log_clinic_event(clinic_log.ACCESS, "Cheile copiei au fost schimbate", actor=db._actor_now())
    app_loop.wake()
    return await _reply(request, "copie_chei", True)


# ---------- подключение ----------


def _too_early() -> str:
    """Почему телефон сейчас не подключить: копии на сервере ещё нет или её нечем открыть; '' — можно."""
    st = app_copy.status()["stare"]
    if st in READY:
        return ""
    if st in (app_copy.PRIMA, app_copy.SE_STERGE, app_copy.OPRITA):
        return "phone_prima"
    return "copie_key_fail" if st == app_phones.KEY_FAIL else st if st in WORDS else app_phones.OFFLINE


@router.get("/api/settings/phones/link")
async def api_phone_window(request: Request):
    """Открытое окно подключения; `null` — окна нет."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    return msg_json(True, data={"window": _window()})


@router.post("/api/settings/phones/link")
async def api_phone_link(request: Request):
    """Начать подключение: `{"uid": чей телефон, "ack": дата текста отмеченных условий}`."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    body = await api_body(request) or {}
    uid = body.get("uid")
    if body.get("ack") != ACK_DATE:
        return await _reply(request, "phone_ack", False, "ack", 422)
    if early := _too_early():
        return await _reply(request, early, False)
    code = await app_phones.start(uid) if isinstance(uid, str) else app_phones.GONE
    if code:
        return await _reply(request, code, False)
    name = (auth.find_user(uid) or {}).get("name", "")
    await db.log_clinic_event(clinic_log.ACCESS, f"Condițiile pentru telefon, confirmate: {name} (textul din {ACK_DATE})", actor=db._actor_now())
    return msg_json(True, data={"window": _window()})


@router.post("/api/settings/phones/link/end")
async def api_phone_link_end(request: Request):
    """Решение директора: `{"id": окно, "yes": true | false}`."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    body = await api_body(request) or {}
    if not isinstance(body.get("id"), str) or not isinstance(body.get("yes"), bool):
        return await _reply(request, app_phones.GONE, False)
    code = await app_phones.finish(body["id"], body["yes"], db._actor_now())
    return await _reply(request, code, code in (app_phones.LINKED, app_phones.NO))


# ---------- отключение ----------


@router.post("/api/settings/phones/{pid}/off")
async def api_phone_off(request: Request, pid: str):
    """«Oprește telefonul»."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    code = await app_phones.remove(pid, db._actor_now())
    return await _reply(request, code, code == app_phones.OUT)


@router.post("/api/settings/phones/{pid}/lost")
async def api_phone_lost(request: Request, pid: str):
    """«Pierdut sau furat»: ключи меняются и у телефона, который уже отключён."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    code = await app_people.pierdut(pid, db._actor_now())
    return await _reply(request, code, code == app_phones.OUT)


@router.post("/api/settings/phones/person/{om}/off")
async def api_person_off(request: Request, om: str):
    """«Oprește accesul»: человек со всеми телефонами."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    code = await app_people.opreste(om, db._actor_now())
    ok = code == app_phones.OUT
    return await _reply(request, "phone_person_out" if ok else code, ok)


@router.post("/api/settings/phones/all-off")
async def api_phones_all_off(request: Request):
    """«Oprește toate telefoanele»."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    code = await app_people.opreste_tot(db._actor_now())
    ok = code == app_phones.OUT
    return await _reply(request, "phone_all_out" if ok else code, ok)


@router.post("/api/settings/phones/keep")
async def api_phones_keep(request: Request):
    """Кто остаётся, когда мест стало меньше: `{"om": [номера людей]}`."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    om = (await api_body(request) or {}).get("om")
    ok = isinstance(om, list) and all(isinstance(x, str) for x in om) and await app_people.alege(om)
    return await _reply(request, "ok_set" if ok else "phone_keep_bad", ok, "" if ok else "om")


@router.post("/api/settings/app-here")
async def api_app_here(request: Request):
    """Заявки, телефоны и копию ведёт этот компьютер."""
    if (deny := api_require(request, PERM_USERS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    code = await app_loop.take_over(db._actor_now(), app_phones.shown())
    ok = code in ("app_here", "cereri_here")
    return msg_json(ok, code, status=200 if ok else _HTTP.get(code, 409))
