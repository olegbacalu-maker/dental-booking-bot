"""«Scanează» во вкладке «Documente»: лист со сканера ПК с программой (WIA через PowerShell) — PDF-ом в фишу."""
from __future__ import annotations

import base64
import io
import os
import re
import subprocess
import tempfile
import threading
import time

# Тип устройства WIA: 1 = сканер (ScannerDeviceType); камера 2, видео 3.
# Свойства листа (WIA_IPS_*): 6146 намерение (2 = оттенки серого),
# 6147/6148 — dpi по осям. BMP — формат, который отдаёт любой драйвер;
# в PDF лист всё равно пересобирается здесь.
_PS_LIST = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$dm = New-Object -ComObject WIA.DeviceManager
$out = @()
foreach ($d in $dm.DeviceInfos) { if ($d.Type -eq 1) { $out += [string]$d.Properties.Item('Name').Value } }
ConvertTo-Json -Compress @($out)
"""

# Значение вне СПИСКА или ДИАПАЗОНА свойства 6147 драйвер отвергает: берётся наименьшее допустимое не ниже
# просимого. Отдельной константой — её исполняет тест на поддельных свойствах, настоящего WIA в прогоне нет
_PS_PICK_DPI = r"""
function Pick-Dpi($p, [int]$want) {
  try {
    if ($p.SubType -eq 2) {
      $vals = @($p.SubTypeValues | ForEach-Object { [int]$_ } | Sort-Object)
      $up = @($vals | Where-Object { $_ -ge $want })
      if ($up.Count -gt 0) { return $up[0] }
      if ($vals.Count -gt 0) { return $vals[-1] }
    } elseif ($p.SubType -eq 1) {
      $min = [int]$p.SubTypeMin
      $max = [int]$p.SubTypeMax
      $step = [int]$p.SubTypeStep
      $v = [Math]::Max($want, $min)
      if ($step -gt 0) { $v = $min + [int][Math]::Ceiling(($v - $min) / $step) * $step }
      return [int][Math]::Min($v, $max)
    }
  } catch {}
  return $want
}
"""

# После установки свойства читаются ОБРАТНО: в PDF идёт то, что драйвер
# принял, — строкой `DPI x y` в конце вывода (`_parse_dpi`).
_PS_SCAN = r"""
$ErrorActionPreference = 'Stop'
""" + _PS_PICK_DPI + r"""
$dm = New-Object -ComObject WIA.DeviceManager
$info = $null
foreach ($d in $dm.DeviceInfos) { if ($d.Type -eq 1) { $info = $d; break } }
if (-not $info) { exit 3 }
$dev = $info.Connect()
$item = $dev.Items.Item(1)
$want = [int]$env:DP_SCAN_DPI
$dpi = $want
foreach ($p in $item.Properties) { if ([int]$p.PropertyID -eq 6147) { $dpi = Pick-Dpi $p $want } }
foreach ($p in $item.Properties) {
  try {
    switch ([int]$p.PropertyID) {
      6146 { $p.Value = 2 }
      6147 { $p.Value = $dpi }
      6148 { $p.Value = $dpi }
    }
  } catch {}
}
$x = 0
$y = 0
foreach ($p in $item.Properties) {
  switch ([int]$p.PropertyID) {
    6147 { $x = [int]$p.Value }
    6148 { $y = [int]$p.Value }
  }
}
$img = $item.Transfer('{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}')
$img.SaveFile($env:DP_SCAN_OUT)
Write-Output "DPI $x $y"
"""

DPI = 200                # не ниже этого; выше — если драйвер иначе не умеет
MIN_SANE_DPI = 50        # меньше — не разрешение, а пустое поле заголовка
NO_SCANNER_EXIT = 3
LIST_TIMEOUT = 20.0
SCAN_TIMEOUT = 180.0
STATUS_TTL = 60.0        # список устройств — секунда-две PowerShell, не чаще
MAX_PAGES = 30
PREVIEW_PX = 240


class ScanError(Exception):
    """`code` — код плашки: scan_none (сканера нет) / scan_err (не вышло)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _fake() -> str:
    return os.environ.get("DENTART_SCAN_FAKE", "")


def _ps(script: str, env: dict, timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, timeout=timeout, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


_status: dict = {"at": 0.0, "ok": False, "name": ""}
_status_lock = threading.Lock()


def status(force: bool = False) -> dict:
    """{ok, name}: есть ли сканер. Кэш на STATUS_TTL — страница спрашивает
    при каждом открытии вкладки. Звать из потока: PowerShell холодный."""
    if _fake():
        return {"ok": os.path.isfile(_fake()), "name": "Scaner de test"}
    with _status_lock:
        if not force and time.monotonic() - _status["at"] < STATUS_TTL:
            return {"ok": _status["ok"], "name": _status["name"]}
    ok, name = False, ""
    if os.name == "nt":
        try:
            r = _ps(_PS_LIST, dict(os.environ), LIST_TIMEOUT)
            if r.returncode == 0:
                import json
                names = json.loads(r.stdout.decode("utf-8", "replace").strip() or "[]")
                if isinstance(names, str):
                    names = [names]
                names = [str(n) for n in names if n]
                ok, name = bool(names), (names[0] if names else "")
        except (OSError, subprocess.TimeoutExpired, ValueError):
            ok, name = False, ""
    with _status_lock:
        _status.update(at=time.monotonic(), ok=ok, name=name)
    return {"ok": ok, "name": name}


Dpi = tuple[float, float]


def _parse_dpi(out: bytes | None) -> Dpi | None:
    """`DPI x y` из вывода `_PS_SCAN` — разрешение, которое драйвер ПРИНЯЛ.
    Строки нет или там нули — None: тогда разрешение скажет сама картинка
    (`_dpi_of`)."""
    m = re.search(rb"DPI\s+(\d+)\s+(\d+)", out or b"")
    if not m:
        return None
    x, y = int(m.group(1)), int(m.group(2))
    if x < MIN_SANE_DPI or y < MIN_SANE_DPI:
        return None
    return float(x), float(y)


def acquire() -> tuple[bytes, Dpi | None]:
    """Один лист со сканера: байты картинки (BMP у драйвера, что угодно у
    подмены) и разрешение, с которым драйвер его снял (None — неизвестно).
    Блокирует на время сканирования: звать из потока."""
    if _fake():
        try:
            with open(_fake(), "rb") as f:
                return f.read(), None
        except OSError as e:
            raise ScanError("scan_err") from e
    if os.name != "nt":
        raise ScanError("scan_none")
    fd, out = tempfile.mkstemp(prefix="dp_scan_", suffix=".bmp")
    os.close(fd)
    os.unlink(out)                       # WIA отказывается писать поверх файла
    env = dict(os.environ, DP_SCAN_OUT=out, DP_SCAN_DPI=str(DPI))
    try:
        r = _ps(_PS_SCAN, env, SCAN_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        raise ScanError("scan_err") from e
    except OSError as e:
        raise ScanError("scan_err") from e
    if r.returncode == NO_SCANNER_EXIT:
        with _status_lock:
            _status.update(at=time.monotonic(), ok=False, name="")
        raise ScanError("scan_none")
    try:
        if r.returncode != 0 or not os.path.isfile(out):
            raise ScanError("scan_err")
        with open(out, "rb") as f:
            return f.read(), _parse_dpi(r.stdout)
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


# ---------- сессия сканирования: страницы одного документа ----------

# Страница сессии — серый PNG, разрешение и готовое превью, а не сырой BMP драйвера: A4 при 300 dpi —
# 9–27 МБ, и тридцать таких висели бы в памяти до «Salvează»
_sessions: dict[int, list[tuple[bytes, Dpi, str]]] = {}
_sess_lock = threading.Lock()


def _image(data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def _dpi_of(im, given: Dpi | None) -> Dpi:
    """Разрешение листа: сказанное драйвером → записанное в картинке → DPI; не просьба — её драйвер мог не принять."""
    for cand in (given, im.info.get("dpi")):
        try:
            x, y = float(cand[0]), float(cand[1])
        except (TypeError, ValueError, IndexError):
            continue
        if x >= MIN_SANE_DPI and y >= MIN_SANE_DPI:
            return x, y
    return float(DPI), float(DPI)


def _preview_of(im) -> str:
    """Маленький PNG строкой data: — карточке на экране, не файлом."""
    im = im.copy()
    im.thumbnail((PREVIEW_PX, PREVIEW_PX))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _page(data: bytes, dpi: Dpi | None) -> tuple[bytes, Dpi, str]:
    """Лист драйвера → страница сессии (серый PNG, разрешение, превью)."""
    im = _image(data)
    d = _dpi_of(im, dpi)
    gray = im.convert("L")
    buf = io.BytesIO()
    gray.save(buf, "PNG", dpi=d, compress_level=3)
    return buf.getvalue(), d, _preview_of(gray)


def add_page(pid: int, data: bytes, dpi: Dpi | None = None) -> list[str]:
    """Положить лист в сессию пациента; возвращает превью всех страниц.
    Битая картинка — scan_err, лист не кладётся."""
    try:
        page = _page(data, dpi)
    except Exception as e:                   # noqa: BLE001 — не картинка / экзотика
        raise ScanError("scan_err") from e
    with _sess_lock:
        pages_now = _sessions.setdefault(pid, [])
        if len(pages_now) >= MAX_PAGES:
            raise ScanError("scan_err")
        pages_now.append(page)
        return [pv for _, _, pv in pages_now]


def pages(pid: int) -> int:
    with _sess_lock:
        return len(_sessions.get(pid, ()))


def cancel(pid: int) -> None:
    with _sess_lock:
        _sessions.pop(pid, None)


def finish(pid: int) -> bytes | None:
    """Склеить страницы сессии в PDF и закрыть её. None — сессии нет."""
    with _sess_lock:
        pages_now = _sessions.pop(pid, None)
    if not pages_now:
        return None
    return to_pdf([(png, d) for png, d, _ in pages_now])


def to_pdf(pages_in: list) -> bytes:
    """Серый многостраничный PDF; страница — истинный размер листа: пиксели ÷ разрешение, с которым его сняли."""
    from PIL import Image
    items = [p if isinstance(p, tuple) else (p, None) for p in pages_in]
    ims, dpis = [], []
    for data, given in items:
        im = _image(data)
        dpis.append(_dpi_of(im, given))
        ims.append(im.convert("L"))
    # Pillow пишет одно разрешение на файл: страница с другим пересчитывается, иначе соврал бы её размер
    base = dpis[0]
    for i in range(1, len(ims)):
        dx, dy = dpis[i]
        if (dx, dy) != base:
            ims[i] = ims[i].resize((max(1, round(ims[i].width * base[0] / dx)),
                                    max(1, round(ims[i].height * base[1] / dy))),
                                   Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    first, rest = ims[0], ims[1:]
    first.save(buf, "PDF", save_all=bool(rest), append_images=rest,
               dpi=base, quality=80)
    return buf.getvalue()
