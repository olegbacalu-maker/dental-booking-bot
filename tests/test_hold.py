"""Час врача без пациента: заметка стойки не ложится поверх визита, бронь часа ставится, снимается и получает пациента."""
from __future__ import annotations

import json
from datetime import timedelta

from harness import (Client, Result, Server, add_appt, clinic_today, day_model, set_rooms)


def _d(offset: int) -> str:
    return (clinic_today() + timedelta(days=offset)).isoformat()


def _cmd(c: Client, aid: int, what: str, body: dict, day: str) -> str:
    return c.post_json(f"/api/schedule/appointments/{aid}/{what}?date={day}", body).msg


def _note(c: Client, day: str, time: str, text: str, dk: str = "d2") -> int:
    r = c.post_json(f"/api/schedule/notes?date={day}", {"date": day, "time": time, "doctor": dk, "text": text})
    if r.msg != "ok_note":
        raise AssertionError(f"заметка {text} не поставлена: {r.msg}")
    return next(x["id"] for x in day_model(c, day)["list"] if x["is_note"] and x["service"] == text)


def _row(c: Client, day: str, aid: int) -> dict:
    return next((x for x in day_model(c, day)["list"] if x["id"] == aid), {})


def _at(c: Client, day: str, aid: int) -> tuple:
    r = _row(c, day, aid)
    return r.get("time"), r.get("status")


def suite_note(res: Result) -> None:
    """Перенос и «Restabilește» заметки: час врача занят хоть одним визитом — отказ, как у новой заметки."""
    with Server() as s:
        c = Client(s.url).login()
        r1, r2 = set_rooms(c, "d2", "1", "3")
        day, mv = _d(2), {"date": _d(2), "doctor": "d2"}
        note = _note(c, day, "15:00", "Pauza A")
        other = _d(3)
        back = _note(c, other, "10:00", "Pauza B")
        res.check("заметка сняла свой час", _cmd(c, back, "status", {"to": "cancelled"}, other), "")
        res.check("визит встал на час снятой заметки, первый кабинет свободен",
                  add_appt(c, other, "10:00", "Nota Bis", "022810005", "d2", room=r2).msg, "ok")

        res.check("«Restabilește» заметки, чей час отдан визиту, — отказ",
                  _cmd(c, back, "status", {"to": "confirmed"}, other), "conflict")
        res.check("снятая заметка осталась снятой", _at(c, other, back), ("10:00", "cancelled"))
        res.check("визит поставлен во второй кабинет, первый свободен",
                  add_appt(c, day, "10:00", "Nota Unu", "022810001", "d2", room=r2).msg, "ok")
        res.check("перенос заметки на час визита — отказ, свободный кабинет не помогает",
                  _cmd(c, note, "move", {**mv, "time": "10:00"}, day), "conflict")
        res.check("то же со свободным кабинетом, названным явно",
                  _cmd(c, note, "move", {**mv, "time": "10:00", "room": r1}, day), "conflict")
        res.check("пересечение по минутам — тоже отказ",
                  _cmd(c, note, "move", {**mv, "time": "09:30"}, day), "conflict")
        res.check("заметка осталась на своём часе", _at(c, day, note), ("15:00", "confirmed"))
        res.check("на свободный час заметка переносится",
                  _cmd(c, note, "move", {**mv, "time": "12:00", "room": r2}, day), "ok_move")
        res.check("перенесённая заметка держит врача целиком: оба кабинета закрыты",
                  [add_appt(c, day, "12:00", "Nota Doi", "022810002", "d2", room=x).msg for x in (r1, r2)],
                  ["conflict", "conflict"])
        res.check("прежний час свободен", add_appt(c, day, "15:00", "Nota Trei", "022810003", "d2").msg, "ok")
        res.check("снятая заметка со свободным часом возвращается",
                  [_cmd(c, note, "status", {"to": x}, day) for x in ("cancelled", "confirmed")], ["", ""])

        # визит полосы Control держит заметку так же, как новую
        c.post_json("/api/doctors/d3/parallel", {"on": True})
        ctl = _note(c, day, "15:00", "Pauza C", "d3")
        res.check("визит в полосе Control поставлен",
                  add_appt(c, day, "11:00", "Nota Ctl", "022810004", "d3", room="~control", duration=15).msg, "ok")
        res.check("перенос заметки на час визита Control — отказ",
                  _cmd(c, ctl, "move", {"date": day, "doctor": "d3", "time": "11:00"}, day), "conflict")

        # визиту правило не меняется: второй кабинет по-прежнему годится
        aid = next(x["id"] for x in day_model(c, day)["list"] if x["name"] == "Nota Trei")
        res.check("перенос визита на час с занятым кабинетом — в свободный",
                  _cmd(c, aid, "move", {**mv, "time": "10:00"}, day), "ok_move")
        raw = json.loads(c.get(f"/api/schedule/day?date={day}").body)["data"]
        res.ok("день после отказов отдаётся", len(raw["list"]) >= 4, str(len(raw["list"])))
