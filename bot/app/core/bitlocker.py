"""BitLocker диска данных глазами программы: акт 195 без проверки — бумага, а новый ПК «зашифрован» без защиты."""
from __future__ import annotations

import logging
import pathlib
import subprocess
import sys
import threading

log = logging.getLogger("bitlocker")

# None в state = ещё не спрашивали или спросить не вышло (не Windows, таймаут)
STATE: dict = {"code": None, "drive": ""}

_OK, _WARN, _ALARM = "ok", "warn", "alarm"

_CODES = {
    1: (_OK, "activ — discul {d} este criptat și protejat"),
    3: (_OK, "criptarea discului {d} este în curs"),
    # совет ведёт в справку, а не в папку бумаг 195: клиника, поставившая программу сама, её не видела;
    # строку до « — » справка показывает в своём списке
    2: (_WARN, "discul {d} NU este criptat — porniți BitLocker "
               "(pașii: Setări › Întrebări frecvente)"),
    5: (_WARN, "protecția discului {d} este SUSPENDATĂ — reporniți-o "
               "(pașii: Setări › Întrebări frecvente)"),
    8: (_ALARM, "discul {d} pare criptat, dar protecția este OPRITĂ și cheia "
                "stă lângă date — activați BitLocker (capcana calculatoarelor "
                "noi; pașii: Setări › Întrebări frecvente)"),
}


def describe(code: int | None, drive: str = "") -> tuple[str, str]:
    """(тон, текст по-румынски) для интерфейса. Неизвестное — честное «не
    удалось проверить», а не тревога: пугать клинику гаданием нельзя."""
    if code is None:
        return ("unknown", "starea BitLocker nu a putut fi verificată")
    tone, txt = _CODES.get(code, ("unknown",
                                  f"stare BitLocker necunoscută (cod {code})"))
    return tone, txt.format(d=drive or "?")


# Shell COM отвечает без прав администратора (manage-bde и WMI их требуют); PowerShell — потому что COM
# из ctypes это страница кода ради разовой проверки; коды сверены вживую: до активации C: давал 8, после — 1
def _probe(drive: str) -> int | None:
    ps = ("(New-Object -ComObject Shell.Application).NameSpace('"
          + drive + "\\').Self.ExtendedProperty("
          "'System.Volume.BitLockerProtection')")
    try:
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        p = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=20, creationflags=no_win)
        out = (p.stdout or "").strip()
        return int(out) if out.lstrip("-").isdigit() else None
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        log.warning("BitLocker probe failed: %r", e)
        return None


def check_async(data_dir: pathlib.Path | None) -> None:
    """Разовая фоновая проверка при старте. Диск берём у ПАПКИ ДАННЫХ: закон
    спрашивает про картотеку, а не про диск, куда поставили программу."""
    if sys.platform != "win32" or data_dir is None:
        return
    drive = pathlib.Path(data_dir).resolve().drive  # 'C:'
    if not drive:
        return

    def _run() -> None:
        STATE.update(code=_probe(drive), drive=drive)
        tone, txt = describe(STATE["code"], drive)
        if tone in (_WARN, _ALARM):
            log.warning("BitLocker: %s", txt)

    threading.Thread(target=_run, daemon=True).start()
