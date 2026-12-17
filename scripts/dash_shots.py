# -*- coding: utf-8 -*-
"""Стенд в Edge: живое обновление панели дня — приезд записи, тихий день, перенос у A и подпись бланка видны B."""
import argparse
import json
import os
import pathlib
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

from odo_shots import CDP, Page, login_cookie, start_edge  # noqa: E402
from harness import Client, Server, clinic_today  # noqa: E402

WIDE = (1500, 950)
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64
# Свой порт отладки (9337 и 9338 — у соседних стендов): запуск на занятом
# молча подключился бы к ЧУЖОМУ браузеру.
PORT = 9339
# Период опроса клиента (services/live.LIVE_MS) плюс запас на ответ.
TICK = 13.0
# Окно тишины — больше минуты: линия «сейчас» движется только со сменой минуты, и на окне
# короче проверка «линия жива» краснела бы через раз.
QUIET = 95.0
# Клиент сверяет линию с часами раз в 30 с (DashScreen.LINE_MS): на краю графика она отстаёт от часа.
LINE_LAG = 32.0

CHECK_JS = """(() => {
  const blocks = Array.from(document.querySelectorAll('.gridbody [data-appt]'));
  const geom = {};
  for (const b of blocks) geom[b.getAttribute('data-appt')] = b.style.top + '|' + b.style.width;
  return JSON.stringify({
    cols: Array.from(document.querySelectorAll('.gridhead .dcard .nm a'))
      .map(a => a.textContent),
    appts: blocks.map(b => b.getAttribute('data-appt')
      + '@' + (b.querySelector('b') || {}).textContent),
    geom: geom,
    nowlines: document.querySelectorAll('.nowline').length,
    /* Линия «сейчас» есть, только когда час клиники попал в сетку дня; пропала сама
       колонка часов — линию ждём, иначе пустая сетка сошла бы за нерабочий час. */
    hour_in_grid: (() => {
      const tz = (document.getElementById('sf_clock') || {}).dataset;
      const hh = new Intl.DateTimeFormat('en-CA', {
        timeZone: (tz && tz.tz) || undefined, hourCycle: 'h23', hour: '2-digit',
      }).format(new Date());
      const hours = Array.from(document.querySelectorAll('.gcol-time > div'));
      return !hours.length || hours.some(d => d.textContent.slice(0, 2) === hh);
    })(),
    /* Подсветка приехавшего (C26.5.4): пометка живёт 1.8 с, поэтому её
       снимают ТЕМ ЖЕ кадром, каким заметили приезд. */
    marked: Array.from(document.querySelectorAll('.fresh'))
      .map(e => e.getAttribute('data-appt')),
    /* лист бланков после имени: номера блоков, у которых он есть */
    pens: Array.from(document.querySelectorAll('.gridbody [data-appt] > b > .vf-pen'))
      .map(p => p.closest('[data-appt]').getAttribute('data-appt')),
    /* ⚠️ КЛАССЫ, а не только тексты: за окно тишины визит законно уезжает в
       прошлое, и меняется ровно класс строки. Без него «изменилось ничего из
       наблюдаемого» означало бы «я смотрю не туда», а не «день не менялся». */
    cls: Array.from(document.querySelectorAll('.ag-i, .gridbody [data-appt]'))
      .map(e => e.getAttribute('data-appt') + ':' + e.className),
    agenda: Array.from(document.querySelectorAll('.ag-i .ag-t')).map(t => t.textContent),
    agenda_count: (document.querySelector('.ag-h span') || {}).textContent || null,
    /* 01.10: плиток «Azi» нет — цифры дня одной строкой в шапке «La recepție»,
       списки стойки — секциями той же карточки */
    /* 08.10 (макет): цифры дня — в подзаголовке страницы из конверта (дата
       словами · N programări · % ocupare); карточки .desk в тихий день нет */
    tiles: (document.querySelector('.dp-react-root > .sub') || {}).textContent || null,
    occ: Array.from(document.querySelectorAll('.desk .dk-sec summary .dk-st')).map(t => t.firstChild && t.firstChild.textContent),
    desk: !!document.querySelector('.desk'),
    mcal: (document.querySelector('.mcal .mhead b') || {}).textContent || null,
    sparks: document.querySelectorAll('.spark').length,
    react: !!document.getElementById('root'),
    live_wrap: !!document.getElementById('live'),
    muts: window.__dpMut === undefined ? null : window.__dpMut,
    line_moves: window.__dpLine === undefined ? null : window.__dpLine,
    w: document.documentElement.clientWidth,
    h: document.body.scrollHeight,
  });
})()"""

WATCH_JS = """(() => {
  window.__dpMut = 0;
  window.__dpLine = 0;
  const isLine = (n) => n && n.nodeType === 1 && n.classList
    && n.classList.contains('nowline');
  /* ⚠️ Линию «сейчас» считаем ОТДЕЛЬНО, а не вместе со всем. Она обязана
     двигаться раз в 30 секунд — это часы, а не опрос, и смешав их, сцена
     краснела бы на правильном поведении. Зато её ноль — тоже находка:
     значит экран замер. */
  window.__dpObs = new MutationObserver(ms => {
    for (const m of ms) {
      const t = m.target.nodeType === 1 ? m.target : m.target.parentElement;
      if (isLine(t)) { window.__dpLine++; continue; }
      const nodes = [...m.addedNodes, ...m.removedNodes];
      if (nodes.length && nodes.every(isLine)) { window.__dpLine++; continue; }
      window.__dpMut++;
    }
  });
  window.__dpObs.observe(document.querySelector('.dash'),
    {childList: true, subtree: true, attributes: true, characterData: true});
  return 1;
})()"""


def _seed(c: Client, day: str) -> None:
    """День с двумя врачами, заметкой стойки и ожидающим пациентом."""
    c.post_json("/api/schedule/appointments", {"date": day, "time": "09:00", "doctor": "d2",
                                              "service": "consult", "name": "Ion Popa",
                                              "phone": "069190190"})
    c.post_json("/api/schedule/appointments", {"date": day, "time": "12:00", "doctor": "d3",
                                              "service": "consult", "name": "Maria Rusu",
                                              "phone": "069190191"})
    c.post_json("/api/schedule/notes", {"date": day, "time": "15:00", "doctor": "d2",
                                       "text": "Livrare materiale pentru cabinetul doi"})


# Где стоит блок — строка `style.top`, а не пиксели: пиксель ячейки зависит от окна,
# а доля ячейки в `calc()` обязана совпасть у обоих клиентов.
WHERE_JS = """(() => {
  const b = document.querySelector('.gridbody [data-appt="%s"]');
  return JSON.stringify({top: b ? b.style.top : null,
                         col: b ? (b.closest('.gcol') || {}).dataset.dk : null});
})()"""


def _second_browser(origin: str, cookie: str) -> tuple:
    """Второе рабочее место — отдельный Edge, не вкладка: скрытая вкладка не опрашивает канал и замрёт."""
    proc2, ws2 = start_edge(os.path.join(os.environ["TEMP"], "dp-edge-dash-b"),
                            port=PORT + 1)
    cdp2 = CDP(ws2)
    for dom in ("Network", "Runtime", "Log", "Page"):
        cdp2.cmd(f"{dom}.enable")
    cdp2.cmd("Network.setCookie", name="admin_auth", value=cookie,
             url=origin + "/")
    return proc2, cdp2, Page(cdp2, origin)


# Клиент ставит визит по ВЕРХУ блока: захват — от нажатия (6 px) до первого сдвига (18 px), курсор
# ведём на линию минуты плюс середину этого разброса, чтобы верх лёг на линию при любом из них.
GRAB_MID = 12


def _drag(page: Page, appt: int, col_i: int, hour: int, minute: int) -> str:
    """Перетащить визит верхом на линию `hour:minute` своей ячейки; Edge не перехватил — событие в странице, вслух."""
    xy = json.loads(page.js(
        "(() => { const c = document.querySelectorAll('.gridbody .gcol')[%d]"
        ".querySelector('.gcell[data-h=\"%d\"]'); const r = c.getBoundingClientRect();"
        " return JSON.stringify([r.left + r.width / 2, r.top + r.height * %d / 60 + %d, r.height]) })()"
        % (col_i, hour, minute, GRAB_MID)))
    print(f"    бросок: час {hour}:{minute:02d}, высота часа {round(xy[2])} px")
    xy = xy[:2]
    src = json.loads(page.js(
        "(() => { const b = document.querySelector('.gridbody [data-appt=\"%d\"]');"
        " const r = b.getBoundingClientRect();"
        " return JSON.stringify([r.left + r.width / 2, r.top + 6]) })()" % appt))
    tx, ty = xy
    sx, sy = src
    m = page.cdp.cmd
    try:
        m("Input.setInterceptDrags", enabled=True)
        m("Input.dispatchMouseEvent", type="mouseMoved", x=sx, y=sy)
        m("Input.dispatchMouseEvent", type="mousePressed", x=sx, y=sy,
          button="left", clickCount=1)
        m("Input.dispatchMouseEvent", type="mouseMoved", x=sx, y=sy + 12,
          button="left", buttons=1)
        m("Input.dispatchMouseEvent", type="mouseMoved", x=tx, y=ty,
          button="left", buttons=1)
        data = None
        for e in list(page.cdp.events):
            if e.get("method") == "Input.dragIntercepted":
                data = e["params"]["data"]
        if data is None and page.cdp.wait_event("Input.dragIntercepted", timeout=2.0):
            for e in list(page.cdp.events):
                if e.get("method") == "Input.dragIntercepted":
                    data = e["params"]["data"]
        if data is not None:
            for t in ("dragEnter", "dragOver", "drop"):
                m("Input.dispatchDragEvent", type=t, x=tx, y=ty, data=data)
            m("Input.dispatchMouseEvent", type="mouseReleased", x=tx, y=ty,
              button="left", clickCount=1)
            m("Input.setInterceptDrags", enabled=False)
            page.cdp.drain(0.5)
            return "браузерный"
        m("Input.dispatchMouseEvent", type="mouseReleased", x=tx, y=ty,
          button="left", clickCount=1)
        m("Input.setInterceptDrags", enabled=False)
    except RuntimeError as e:
        print(f"    ⚠️  Input.dispatchDragEvent недоступен ({e}); собираем событие в странице")
    page.js(
        "(() => { const b = document.querySelector('.gridbody [data-appt=\"%d\"]');"
        " const col = document.querySelectorAll('.gridbody .gcol')[%d];"
        " const dt = new DataTransfer();"
        " const mk = (t, y) => new DragEvent(t, {bubbles: true, cancelable: true,"
        "   clientX: %f, clientY: y, dataTransfer: dt});"
        " b.dispatchEvent(mk('dragstart', %f));"
        " col.dispatchEvent(mk('dragover', %f));"
        " col.dispatchEvent(mk('drop', %f));"
        " b.dispatchEvent(mk('dragend', %f)); return 1 })()"
        % (appt, col_i, tx, sy, ty, ty, ty))
    page.cdp.drain(0.4)
    return "страничный"


def run(out: pathlib.Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    results = []

    def scene(page, name, expect, extra=""):
        st = json.loads(page.js(CHECK_JS))
        if st["nowlines"] != int(st["hour_in_grid"]):
            page.cdp.drain(LINE_LAG)
            st = json.loads(page.js(CHECK_JS))
        if not st["hour_in_grid"]:
            print(f"    ⚠️  {name}: час вне графика клиники, линии «сейчас» быть не должно")
        expect = {**expect, "nowlines": int(st["hour_in_grid"])}
        fails = []
        for k, v in expect.items():
            if st.get(k) != v:
                fails.append(f"{k}: ожидалось {v!r}, получено {st.get(k)!r}")
        fails += [f"consola: {e}" for e in page.cdp.errors()]
        if extra:
            fails.append(extra)
        page.size(st["w"], min(3200, st["h"] + 40))
        page.png(out / f"{name}.png")
        page.size(*WIDE)
        results.append((name, fails))
        print(("OK  " if not fails else "RED ") + f"{name}: appts={st['appts']} "
              f"nowlines={st['nowlines']} muts={st['muts']} "
              f"line={st['line_moves']}")
        for f in fails:
            print("    ", f)
        return st

    # День именно СЕГОДНЯШНИЙ: линия «сейчас» рисуется только на сегодня, а
    # без неё сцены 1 и 3 проверяли бы не свой предмет.
    day = clinic_today().isoformat()
    s1 = Server(keep_dir=True)
    with s1:
        _seed(Client(s1.url).login(), day)

    profile = os.path.join(os.environ["TEMP"], "dp-edge-dash-shots")
    s2 = Server(dir_=s1.dir)
    proc = proc_b = None
    try:
        with s2:
            origin = s2.url
            cookie = login_cookie(origin)
            # второе рабочее место: обычный HTTP-клиент, как соседний компьютер регистратуры
            other = Client(origin).login()

            proc, ws_url = start_edge(profile, port=PORT)
            cdp = CDP(ws_url)
            for dom in ("Network", "Runtime", "Log", "Page"):
                cdp.cmd(f"{dom}.enable")
            cdp.cmd("Network.setCookie", name="admin_auth", value=cookie, url=origin + "/")
            page = Page(cdp, origin)
            page.size(*WIDE)

            # --- 1. панель из одного конверта ---
            page.go(f"/admin?date={day}")
            cdp.drain(1.5)
            # сканов в засеве нет: лист бланков ждут оба визита, у заметки стойки его нет
            visits = json.loads(page.js("JSON.stringify([...document.querySelectorAll("
                                        "'.gridbody .gappt:not(.gnote)[data-appt]')]"
                                        ".map(b => b.getAttribute('data-appt')))"))
            st = scene(page, "01_panel", {
                "react": True, "live_wrap": False,
                "agenda_count": "2 programări",
                "desk": True, "pens": visits,
            }, "" if len(visits) == 2 else f"визитов на сетке {len(visits)}, ждали 2")
            base_geom = st["geom"]
            before = set(st["appts"])

            # --- 2. второе рабочее место добавляет запись ---
            page.js(WATCH_JS)
            other.post_json("/api/schedule/appointments", {"date": day, "time": "10:00",
                                                          "doctor": "d2", "service": "consult",
                                                          "name": "Vasile Nou",
                                                          "phone": "069190192"})
            t0 = time.time()
            arrived = None
            while time.time() - t0 < TICK:
                cdp.drain(1.0)
                cur = json.loads(page.js(CHECK_JS))
                if len(cur["appts"]) > len(before):
                    arrived = cur
                    break
            st = json.loads(page.js(CHECK_JS))
            fresh = [a for a in st["appts"] if a not in before]
            bad = ""
            if len(fresh) != 1 or "Vasile Nou" not in fresh[0]:
                bad = f"приехало не то: {fresh!r} (ждали одну «Vasile Nou»)"
            # приезд обязан быть подсвечен; пометка живёт 1.8 с — смотрим кадр, КОТОРЫМ заметили приезд
            got = (arrived or st)["marked"]
            new_id = fresh[0].split("@")[0] if fresh else "?"
            if new_id not in got:
                bad += (f" · приехавшая запись НЕ подсвечена: помечено {got!r},"
                        f" ждали номер {new_id}")
            # Геометрия СОСЕДЕЙ обязана остаться прежней: живое обновление —
            # это приезд записи, а не пересборка дня.
            moved = [k for k, v in base_geom.items()
                     if k in st["geom"] and st["geom"][k] != v]
            if moved:
                bad += f" · поехали соседи: {moved!r}"
            scene(page, "02_live_new", {"agenda_count": "3 programări"}, bad)

            # --- 3. неизменный день: ни одной мутации ---
            page.js("(() => { window.__dpMut = 0; window.__dpLine = 0; return 1 })()")
            was_quiet = json.loads(page.js(CHECK_JS))
            cdp.drain(QUIET)
            st = json.loads(page.js(CHECK_JS))
            quiet = ""
            # спрос — «менялся ли день», а не «сколько мутаций»: за 95 с час клиники и визит в прошлое
            # меняются законно; менялся — проверка пропускается ВСЛУХ
            diff = [k for k in ("appts", "geom", "cls", "agenda", "agenda_count",
                                "tiles", "occ", "cols")
                    if was_quiet.get(k) != st.get(k)]
            if st["muts"] and diff:
                print(f"    ⚠️  день изменился за окно тишины законно ({diff}); "
                      f"проверка на {st['muts']} мутаций пропущена")
            elif st["muts"]:
                quiet = (f"на неизменном дне {st['muts']} мутаций DOM — экран "
                         "подменяется на каждый опрос, мигание вернулось")
            # линия обязана ДВИГАТЬСЯ: иначе экран замер, а «ноль мутаций» зеленел бы по неверной причине
            if not was_quiet["hour_in_grid"]:
                print("    ⚠️  час вне графика клиники: проверка «линия движется» пропущена")
            elif not st["line_moves"]:
                quiet += (" · линия «сейчас» не сдвинулась ни разу за "
                          f"{QUIET:.0f} с — экран замер")
            scene(page, "03_quiet", {}, quiet)

            # --- 5. два браузера: перенос у A приезжает к B ---
            # единственная проверка цепочки целиком: vitest не знает геометрии, прогон — браузера
            proc_b, cdp_b, page_b = _second_browser(origin, cookie)
            page_b.size(*WIDE)
            page_b.go(f"/admin?date={day}")
            cdp_b.drain(1.0)
            aid = int(json.loads(page.js(
                "(() => { const b = [...document.querySelectorAll('.gridbody [data-appt]')]"
                ".find(x => (x.querySelector('b') || {}).textContent.includes('Ion Popa'));"
                " return JSON.stringify(b.getAttribute('data-appt')) })()")))
            was_a = json.loads(page.js(WHERE_JS % aid))
            was_b = json.loads(page_b.js(WHERE_JS % aid))
            how = _drag(page, aid, 0, 11, 30)
            # диалог переноса обязателен (перетащить легко случайно); не открылся — сцена КРАСНАЯ,
            # а не падение стенда на исключении
            has_dlg = page.js("!!document.querySelector('dialog .mv-act')")
            if has_dlg:
                page.click("document.querySelectorAll('dialog .mv-act button')[1]")
            # кадры подряд: запрещён любой кадр с докомандным местом ПОСЛЕ переезда, не только итог
            frames, moved_at = [], None
            t0 = time.time()
            while time.time() - t0 < TICK + 4:
                cur = json.loads(page.js(WHERE_JS % aid))["top"]
                frames.append(cur)
                if moved_at is None and cur != was_a["top"]:
                    moved_at = time.time() - t0
                time.sleep(0.25)
            now_a = json.loads(page.js(WHERE_JS % aid))
            # B ничего не делал — он обязан УЗНАТЬ сам, в пределах одного опроса
            t0 = time.time()
            while time.time() - t0 < TICK:
                cdp_b.drain(1.0)
                now_b = json.loads(page_b.js(WHERE_JS % aid))
                if now_b["top"] != was_b["top"]:
                    break
            now_b = json.loads(page_b.js(WHERE_JS % aid))
            # ...и правда — у БАЗЫ
            row = next((r for r in json.loads(
                other.get(f"/api/schedule/day?date={day}").body)["data"]["list"]
                if r["id"] == aid), None)
            bad = f"перенос {how}"
            if not has_dlg:
                bad += " · диалог переноса НЕ открылся"
            if moved_at is None:
                bad += " · блок НЕ переехал у A вовсе"
            if now_a != now_b:
                bad += f" · A и B разошлись: {now_a!r} против {now_b!r}"
            if row is None or row["time"] != "11:30":
                bad += f" · база говорит другое: {row and row['time']!r}"
            # запрещённый кадр: старое место ПОСЛЕ нового
            after = frames[frames.index(now_a["top"]):] if now_a["top"] in frames else []
            if any(f == was_a["top"] for f in after):
                bad += " · был кадр с ДОКОМАНДНЫМ местом после переезда"
            cdp_b.drain(0.2)
            bad += "".join(f" · консоль B: {e}" for e in cdp_b.errors())
            scene(page, "05_two_clients", {}, bad
                  if bad != f"перенос {how}" else "")
            print(f"    перенос {how}; A увидел новое место через "
                  f"{moved_at if moved_at is None else round(moved_at, 2)} с; "
                  f"кадров снято {len(frames)}")
            page_b.png(out / "05_two_clients_B.png")

            # --- 6. подпись в фише со второго места: у B лист бланков уходит следующим опросом, дальше 204 ---
            day_m = json.loads(other.get(f"/api/schedule/day?date={day}").body)["data"]
            mar = next(b for col in day_m["canvas"]["columns"] for b in col["blocks"]
                       if b.get("name") == "Maria Rusu")
            was = json.loads(page_b.js(CHECK_JS))
            bad = "" if str(mar["id"]) in was["pens"] else f"до подписи у B листа бланков нет: {was['pens']!r}"
            cdp_b.events = []
            signed = [other.post_file(f"/api/patients/{mar['pid']}/documents", "file", f"{cat}.png", PNG,
                                      mime="image/png", category=cat).msg for cat in ("acord195", "chestionar")]
            if signed != ["ok_doc", "ok_doc"]:
                bad += f" · сканы не легли: {signed!r}"
            t0, gone_at = time.time(), None
            while time.time() - t0 < TICK:
                cdp_b.drain(1.0)
                if str(mar["id"]) not in json.loads(page_b.js(CHECK_JS))["pens"]:
                    gone_at = time.time() - t0
                    break
            # следующий опрос после подписи ничего не меняет — канал обязан ответить 204
            cdp_b.drain(TICK)
            now_b = json.loads(page_b.js(CHECK_JS))
            codes = [e["params"]["response"]["status"] for e in cdp_b.events
                     if e["method"] == "Network.responseReceived"
                     and "/api/schedule/live" in e["params"]["response"]["url"]]
            if gone_at is None:
                bad += f" · у B лист бланков Maria Rusu не ушёл за {TICK:.0f} с"
            if sorted(set(now_b["pens"]) ^ set(was["pens"])) != [str(mar["id"])]:
                bad += f" · листы бланков B: было {was['pens']!r}, стало {now_b['pens']!r} — ушёл не тот"
            if codes.count(200) != 1 or codes.index(200) == len(codes) - 1 or set(codes[codes.index(200) + 1:]) != {204}:
                bad += f" · коды канала B после подписи: {codes!r} (ждали один 200 и за ним 204)"
            if now_b["geom"] != was["geom"]:
                bad += " · у B поехали блоки"
            scene(page_b, "06_sign_B", {}, bad)
            print(f"    лист бланков ушёл у B через {gone_at if gone_at is None else round(gone_at, 2)} с; "
                  f"коды канала B: {codes}")
    finally:
        for p in (proc, proc_b):
            if p is not None:
                p.terminate()
        s1.drop()

    red = [n for n, f in results if f]
    print("\n" + "=" * 60)
    print(f"{len(results) - len(red)}/{len(results)} сцен зелёные · кадры в {out}")
    if red:
        print("красные: " + ", ".join(red))
    return 1 if red else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "build" / "shots" / "dash"),
                    help="куда класть PNG")
    sys.exit(run(pathlib.Path(ap.parse_args().out)))
