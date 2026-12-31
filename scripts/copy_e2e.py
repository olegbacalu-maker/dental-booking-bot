# -*- coding: utf-8 -*-
"""Полный круг копии для телефонов: программа, сервер и страница телефона в Edge — настоящие; хранилище рядом и вторым сервером."""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLINIC, SECRET, VECHE = "c_0123456789ab", "test-secret", "v2.34.2"
FELURI = ("alaturi", "serviciu")          # хранилище рядом с сервером, хранилище своей службой
UA = "Mozilla/5.0 (Linux; Android 14; SM-A546B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Mobile Safari/537.36"
OAMENI = (("u1", "director", "Dir Proba", "43219876"), ("u2", "receptie", "Ana Proba", "57193846"))
PIN_TEL = "402917"
MEDIC, SERVICIU = "Dr. Activ Doi", "Consultație"


# ---------- сервер: под питоном облака, команды построчно ----------


def serve(fel: str) -> None:
    sys.path[:0] = [str(ROOT / "cloud" / "tests"), str(ROOT / "cloud")]
    from harness import Server
    from test_depozit_srv import CuDepozit
    from test_phones import switched
    with switched() as env:
        s = (CuDepozit if fel == "serviciu" else Server)(env=dict(env))
        s.extra_env["DP_TEL_URL"] = s.url       # код с чужим адресом программа не показывает
        _comenzi(fel, s)


def _comenzi(fel: str, srv) -> None:
    from app import tools
    from harness import Server
    from test_branches import _sql
    from test_patient import _put
    from test_phones import optiune_srv
    with srv as s:
        _put(s, CLINIC, "ABCDEF")
        optiune_srv(s)
        box = s.dep.box if fel == "serviciu" else s.dir / "depozit"
        base = s.dir / "cloud.db"

        def jos():
            s.proc.terminate()
            s.proc.wait(20)
            s._log.close()

        def pune(copie: str):
            jos()
            for tail in ("", "-wal", "-shm"):
                base.with_name(base.name + tail).unlink(missing_ok=True)
            shutil.copyfile(copie, base)
            Server.__enter__(s)

        def ora():
            subprocess.run([sys.executable, "-m", "app.jobs", "cards"], cwd=str(ROOT / "cloud"), env=s.env, capture_output=True, timeout=120, check=True)
        do = {"sql": lambda q, *a: _sql(s, q, *a), "copie": lambda: str(tools.backup(base, s.dir / "copii-baza")), "pune": pune, "ora": ora,
              "fisiere": lambda: sorted(p.stem for p in box.glob("*.db")) if box.is_dir() else [],
              "langa": lambda: sorted(p.name for p in (s.dir / "aici").glob("*")), "log": s.log,
              "depozit": lambda da: s.dep.start() and None if da else s.dep.stop()}
        print(json.dumps({"url": s.url}), flush=True)
        for line in sys.stdin:
            what, *args = json.loads(line)
            try:
                out = {"ok": do[what](*args)}
            except Exception:  # noqa: BLE001 — причину печатает стенд
                out = {"err": traceback.format_exc()}
            print(json.dumps(out, default=list), flush=True)


class Srv:
    def __init__(self, fel: str):
        from copy_thread import _cloud_python
        self.fel = fel
        self.proc = subprocess.Popen([str(_cloud_python()), "-X", "utf8", str(pathlib.Path(__file__).resolve()), "--serve", fel], cwd=ROOT / "cloud",
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, "DP_SECRET": SECRET})
        self.url = self._line()["url"]

    def _line(self) -> dict:
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("сервер стенда закрылся, причина выше")
        return json.loads(line)

    def __call__(self, *cmd):
        self.proc.stdin.write(json.dumps(cmd) + "\n")
        self.proc.stdin.flush()
        got = self._line()
        if "err" in got:
            raise RuntimeError(got["err"])
        return got["ok"]

    def copie(self) -> list:
        """(состояние, место) копии клиники."""
        return (self("sql", "SELECT stare, loc FROM copii") or [["", ""]])[0]

    def close(self) -> None:
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=40)
        except subprocess.TimeoutExpired:
            self.proc.kill()


# ---------- программа: своим процессом, нажатия — её дверями ----------


class Prog:
    """Компьютер клиники: папка данных живёт дольше запуска программы."""

    def __init__(self, url: str, dir_: pathlib.Path):
        import test_plink as tp
        import test_sms as ts
        self.d, self.srv, self.env = dir_, None, {**ts.KEY_ENV, "DENTART_APP_TICK_S": "2"}
        if not (dir_ / "clinic.json").exists():
            from app.core import auth
            ts._clinic_weekdays(dir_)
            tp._license(dir_, {"url": url + "/v1/license", "token": ts.TOKEN}, {})
            users = [{"id": uid, "role": role, "name": name, **auth._secret_fields(pin)} for uid, role, name, pin in OAMENI]
            (dir_ / "auth.json").write_text(json.dumps({"v": 2, "cookie_key": "circle" * 11, "users": users}), encoding="utf-8")

    def up(self, bot: pathlib.Path | None = None) -> "Prog":
        from harness import Client, Server
        self.srv = Server(dir_=self.d, env=self.env, bot=bot)
        self.srv.__enter__()
        self.c = Client(self.srv.url).login(OAMENI[0][3])
        return self

    def down(self) -> None:
        if self.srv is not None:
            self.srv.__exit__(None, None, None)
            self.srv = None

    def get(self, path: str = "/api/settings/phones") -> dict:
        return json.loads(self.c.get(path).body or "{}")

    def post(self, path: str, **body) -> tuple[bool, str]:
        r = json.loads(self.c.post_json(path, body).body or "{}")
        return bool(r.get("ok")), r.get("code") or ""

    def copie(self) -> str:
        return ((self.get().get("data") or {}).get("copy") or {}).get("stare", "")

    def vizite(self, name: str) -> list[tuple]:
        """Визиты пациента в базе: (врач, состояние)."""
        con = sqlite3.connect(f"{(self.d / 'dental.db').as_uri()}?mode=ro", uri=True, timeout=10)
        try:
            return con.execute("SELECT a.doctor_id, a.status FROM appointments a JOIN patients p ON p.id = a.patient_id WHERE p.name = ? ORDER BY a.id", (name,)).fetchall()
        finally:
            con.close()


# ---------- телефон: страница в своём браузере ----------


class Telefon:
    def __init__(self):
        from odo_shots import CDP, start_edge
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="dp_edge_"))
        self.proc, ws = start_edge(self.dir, None)
        self.cdp = CDP(ws)
        for what in ("Page", "Runtime", "Network"):
            self.cdp.cmd(what + ".enable")
        self.cdp.cmd("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=1, mobile=True)
        self.cdp.cmd("Emulation.setTouchEmulationEnabled", enabled=True)
        self.cdp.cmd("Emulation.setUserAgentOverride", userAgent=UA, platform="Linux armv8l")

    def ev(self, code: str):
        r = self.cdp.cmd("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description") or r["exceptionDetails"]["text"])
        return r["result"].get("value")

    def text(self) -> str:
        return (self.ev("document.body.innerText") or "").replace("\u2060", "")

    def until(self, code: str, secs: float = 40, what: str = ""):
        end, nudge = time.monotonic() + secs, time.monotonic() + 3
        while True:
            try:
                if got := self.ev(code):
                    return got
            except RuntimeError:
                pass                                # страница как раз перезагружается
            if time.monotonic() > end:
                raise AssertionError(f"телефон не дождался: {what or code}\n--- на экране ---\n{" ".join(self.text().split())[-900:]}")
            if time.monotonic() > nudge:            # опрос страницы — раз в 20 секунд: торопит так же, как вернувшаяся сеть
                self.ev("navigator.onLine && window.dispatchEvent(new Event('online'))")
                nudge = time.monotonic() + 3
            time.sleep(0.15)

    def says(self, *words: str, secs: float = 40) -> str:
        """Дождаться одного из слов → какое."""
        return self.until(f"(() => {{ const t = document.body.innerText.replace(/\\u2060/g, ''); return {json.dumps(words)}.find((w) => t.includes(w)) || ''; }})()",
                          secs, " / ".join(words))

    def click(self, words: str, sel: str = "button,a,summary", starts: bool = False) -> None:
        test = f"w.startsWith({json.dumps(words)})" if starts else f"w === {json.dumps(words)}"
        self.until(f"""(() => {{ const e = [...document.querySelectorAll({json.dumps(sel)})].filter((x) => x.innerText.replace(/\\u2060/g, "").split("\\n").some((l) => {{
            const w = l.trim(); return {test}; }}) || x.getAttribute("aria-label") === {json.dumps(words)}).pop();
            if (!e || e.disabled) return false; e.dispatchEvent(new PointerEvent("pointerdown", {{ bubbles: true }})); e.click(); return true; }})()""", 40, "кнопка " + words)
        time.sleep(0.25)

    def pin(self, digits: str = PIN_TEL) -> None:
        for d in digits:
            self.click(d, "button.k")
        time.sleep(0.3)

    def net(self, da: bool) -> None:
        self.cdp.cmd("Network.emulateNetworkConditions", offline=not da, latency=0, downloadThroughput=-1, uploadThroughput=-1)

    def go(self, url: str) -> None:
        self.cdp.cmd("Page.navigate", url=url)

    def cere(self, url: str) -> list:
        """Запрос со страницы телефона, с его кукой → [статус, код]."""
        return self.ev(f'fetch({json.dumps(url)}).then(async (r) => [r.status, (await r.json()).code || ""])')

    def close(self) -> None:
        from harness import _rmtree_settled
        try:
            self.cdp.cmd("Browser.close")
            self.proc.wait(10)
        except Exception:  # noqa: BLE001 — свой браузер добить в любом случае
            self.proc.kill()
        _rmtree_settled(self.dir)

    def randuri(self) -> int:
        """Сколько баз картотеки лежит на телефоне: стёрто — ни одной."""
        return self.ev("indexedDB.databases().then((l) => l.filter((d) => d.name.startsWith('dentpilot-zi-')).length)")


# ---------- сцены ----------


class Lume:
    """Одна клиника с сервером; `ok` копит отказы и не роняет круг."""

    def __init__(self, fel: str, out: list):
        import test_sms as ts
        self.fel, self.out = fel, out
        self.srv = Srv(fel)
        self.srv("sql", "UPDATE clinics SET renew_token=? WHERE id=?", ts.TOKEN, CLINIC)
        self.dirs: list[pathlib.Path] = []
        self.progs: list[Prog] = []
        self.tels: list[Telefon] = []

    def calculator(self, din: Prog | None = None) -> Prog:
        """Компьютер клиники; `din` — новый, на который перенесли картотеку: ключи под DPAPI и номер компьютера не едут."""
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_cerc_"))
        self.dirs.append(d)
        for name in ("clinic.json", "license.json", "auth.json", "dental.db") if din is not None else ():
            shutil.copyfile(din.d / name, d / name)
        self.progs.append(Prog(self.srv.url, d))
        return self.progs[-1]

    def telefon(self) -> Telefon:
        self.tels.append(Telefon())
        return self.tels[-1]

    def ok(self, what: str, got, want=True) -> bool:
        good = got == want
        self.out.append((f"{self.fel}: {what}", good))
        print(("  ok   " if good else "  НЕТ  ") + what + ("" if good else f" — {got!r}, ждали {want!r}"), flush=True)
        return good

    def pana(self, what: str, ask, want, secs: float = 60) -> bool:
        """`ok`, дождавшись."""
        end = time.monotonic() + secs
        while (got := ask()) != want and time.monotonic() < end:
            time.sleep(0.5)
        return self.ok(what, got, want)

    def porneste(self, prog: Prog) -> None:
        self.pana("раздел телефонов открыт", lambda: bool(prog.get().get("data")), True)
        self.ok("копия включается", prog.post("/api/settings/phones/copy", on=True)[0])
        self.pana("копия на сервере целая", prog.copie, "la_zi")
        self.ok("сервер: копия целая, файл один и назван ею", (self.srv.copie()[0], self.srv("fisiere")), ("la_zi", [self.srv.copie()[1]]))

    def leaga(self, prog: Prog, tel: Telefon, uid: str = "u2", again: bool = False) -> str:
        """Подключить телефон, как это делают люди, → его номер."""
        from app.modules.settings.phones import ACK_DATE
        def fereastra() -> dict:
            return prog.get("/api/settings/phones/link")["data"]["window"] or {}
        self.ok("подключение начато", prog.post("/api/settings/phones/link", uid=uid, ack=ACK_DATE), (True, ""))
        self.pana("код на экране программы", lambda: bool(fereastra().get("code")), True)
        win = fereastra()
        tel.go("about:blank")
        tel.go(self.srv.url + "/app/leaga#" + win["code"])
        tel.says("Comparați cele șase cifre")
        cifre = "".join(x for x in tel.ev("document.querySelector('.code').innerText") if x.isdigit())
        self.pana("программа показала цифры", lambda: fereastra().get("state"), "compare")
        win = fereastra()
        self.ok("шесть цифр на экране и на телефоне одни", (win["cod"] or "").replace(" ", ""), cifre)
        tel.click("Da, sunt aceleași")
        self.ok("директор подтвердил", prog.post("/api/settings/phones/link/end", id=win["id"], yes=True)[0])
        tel.says("Telefonul este legat.")
        tel.click("Continuă")
        tel.says("Alegeți un PIN")
        tel.pin()
        tel.says("Scrieți PIN-ul încă o dată")
        tel.pin()
        tel.until("!!document.querySelector('nav.tabs')", what="экран дня")
        self.ok("телефон скачал копию", tel.says("Actualizat"), "Actualizat")
        return self.srv("sql", "SELECT id FROM phones WHERE off_at IS NULL ORDER BY created_at DESC, rowid DESC")[0][0]

    def scrie(self, tel: Telefon, name: str, nr: str) -> None:
        """Новая запись с телефона: до экрана «отправлено»."""
        tel.click("Programare", "nav.tabs button")
        tel.click("Pacient nou")
        tel.until(f"""(() => {{ const f = [...document.querySelectorAll("main input")].filter((x) => x.type !== "checkbox"); if (f.length < 2) return false;
            const put = (e, v) => {{ e.focus(); e.value = v; e.dispatchEvent(new Event("input", {{ bubbles: true }})); e.dispatchEvent(new Event("change", {{ bubbles: true }})); }};
            put(f[0], {json.dumps(name)}); put(f.find((x) => x.type === "tel") || f[1], {json.dumps(nr)}); return true; }})()""", what="форма записи")
        tel.click(MEDIC)
        tel.click(SERVICIU)
        # не сегодня: к вечеру свободные часы дня кончаются
        tel.until("(() => { const e = document.querySelector('.wks .d:not(:disabled):not(.azi):not(.inchis)'); if (!e) return false; e.click(); return true; })()", what="следующий рабочий день")
        tel.until("(() => { const e = [...document.querySelectorAll('.os button')].find((x) => !x.disabled); if (!e) return false; e.click(); return true; })()", what="свободный час")
        tel.click("Programează", starts=True)

    def close(self) -> None:
        from harness import _rmtree_settled
        for x in self.tels:
            x.close()
        for p in self.progs:
            p.down()
        self.srv.close()
        for d in self.dirs:
            _rmtree_settled(d)


def cerc(w: Lume) -> None:
    """Включить, записать, выключить, стереть, включить снова; потом другой компьютер."""
    prog, tel = w.calculator().up(), w.telefon()
    w.porneste(prog)
    loc = w.srv.copie()[1]
    w.ok("место копии — своё у каждого вида хранилища", loc[:2], "2-" if w.fel == "serviciu" else "1-")
    if w.fel == "serviciu":
        w.ok("на первом сервере карточек нет", w.srv("langa"), [])
    w.leaga(prog, tel)
    w.scrie(tel, "Proba Cerc Unu", "069000001")
    w.ok("запись с телефона: ответ программы на экране", tel.says("A intrat în jurnal"), "A intrat în jurnal")
    w.ok("запись с телефона: визит в журнале один", prog.vizite("Proba Cerc Unu"), [("d2", "confirmed")])

    if w.fel == "serviciu":
        w.srv("depozit", False)
        w.scrie(tel, "Proba Cerc Pauza", "069000004")
        w.ok("второй сервер молчит: запись всё равно входит", tel.says("A intrat în jurnal"), "A intrat în jurnal")
        w.ok("второй сервер молчит: на телефоне ничего не стёрто", (tel.randuri(), w.srv.copie()[1]), (1, loc))
        w.srv("depozit", True)
        w.pana("вернулся: копия догнала", lambda: (prog.copie(), w.srv.copie()), ("la_zi", ["la_zi", loc]))

    w.ok("копия выключается", prog.post("/api/settings/phones/copy", on=False)[0])
    w.pana("на сервере стёрта: ни строки о месте, ни файла", lambda: (w.srv.copie(), w.srv("fisiere")), (["oprita", ""], []))
    w.ok("телефон: доступ остановила клиника", tel.says("Clinica a oprit accesul de pe telefon", "Telefonul a fost oprit"), "Clinica a oprit accesul de pe telefon")
    w.pana("телефон: картотека с него стёрта", tel.randuri, 0)
    w.ok("в журнале записанное с телефона осталось", prog.vizite("Proba Cerc Unu"), [("d2", "confirmed")])

    w.porneste(prog)
    w.ok("включили снова: файл новый, прежнее имя не вернулось", w.srv.copie()[1] != loc)
    w.leaga(prog, tel)
    w.scrie(tel, "Proba Cerc Doi", "069000002")
    w.ok("снова включена: запись с телефона вошла", (tel.says("A intrat în jurnal"), prog.vizite("Proba Cerc Doi")), ("A intrat în jurnal", [("d2", "confirmed")]))

    print("  — новый компьютер", flush=True)
    loc = w.srv.copie()[1]
    prog.down()
    nou = w.calculator(din=prog).up()
    w.pana("новый компьютер видит, что приём у прежнего", lambda: bool((nou.get().get("data") or {}).get("elsewhere")), True)
    w.ok("до перевода приёма копию не включить", nou.post("/api/settings/phones/copy", on=True)[0], False)
    w.ok("прежняя копия цела", w.srv.copie()[1], loc)
    w.ok("приём переведён сюда", nou.post("/api/settings/app-here")[0])
    w.ok("телефон: карточки остались, сказано подключить заново", (tel.says("Legați telefonul din nou"), tel.randuri()), ("Legați telefonul din nou", 1))
    w.porneste(nou)
    w.ok("прежний файл стёрт, новый под своим именем", loc in w.srv("fisiere"), False)
    w.leaga(nou, tel)
    w.scrie(tel, "Proba Cerc Trei", "069000003")
    w.ok("новый компьютер: запись с телефона вошла", (tel.says("A intrat în jurnal"), nou.vizite("Proba Cerc Trei")), ("A intrat în jurnal", [("d2", "confirmed")]))
    loc = w.srv.copie()[1]
    prog.up()
    w.pana("прежний компьютер включили: он знает, что приём не у него", lambda: bool((prog.get().get("data") or {}).get("elsewhere")), True)
    time.sleep(6)
    w.ok("и копию нового не тронул", (w.srv.copie(), nou.copie(), prog.vizite("Proba Cerc Trei")), (["la_zi", loc], "la_zi", []))


def din_copie(w: Lume) -> None:
    """`cloud.db` вернули из копии: отключённый после неё телефон закрыт, поручение после неё дошло."""
    prog, a, b = w.calculator().up(), w.telefon(), w.telefon()
    w.porneste(prog)
    w.leaga(prog, a)
    id_b = w.leaga(prog, b, "u1")
    copie = w.srv("copie")

    b.net(False)
    w.ok("после копии: телефон директора отключён", prog.post(f"/api/settings/phones/{id_b}/off")[0])
    w.pana("сервер об этом знает", lambda: w.srv("sql", "SELECT off_at IS NOT NULL FROM phones WHERE id=?", id_b), [[1]])
    w.scrie(a, "Proba Copie Unu", "069000011")
    w.ok("после копии: запись вошла", a.says("A intrat în jurnal"), "A intrat în jurnal")
    prog.down()
    w.scrie(a, "Proba Copie Doi", "069000012")
    w.ok("программа выключена: запись принята сервером и ждёт", (a.says("Trimis."), w.srv("sql", "SELECT count(*) FROM porunci WHERE st='' AND taken_at IS NULL")), ("Trimis.", [[1]]))

    w.srv("pune", copie)
    w.ok("база из копии: поручений после неё нет, отключённый в ней живой",
         w.srv("sql", "SELECT (SELECT count(*) FROM porunci), (SELECT off_at IS NULL FROM phones WHERE id=?)", id_b), [[0, 1]])
    b.net(True)
    w.ok("пока программа молчит, отключённый телефон закрыт", b.cere("/app/api/copy/cur?tel=" + id_b), [503, "se_verifica"])
    w.ok("на нём сказано ждать", b.says("Serverul DentPilot nu a răspuns"), "Serverul DentPilot nu a răspuns")
    w.ok("и ничего с него не стёрто: сервер ещё не уверен", b.randuri(), 1)
    prog.up()
    w.ok("программа прислала людей: отключённый телефон остановлен", b.says("Telefonul a fost oprit"), "Telefonul a fost oprit")
    w.pana("и стёр картотеку", b.randuri, 0)
    w.ok("пропавшее поручение дошло само", a.says("A intrat în jurnal", secs=90), "A intrat în jurnal")
    w.ok("в журнале обе записи и ни одной лишней", (prog.vizite("Proba Copie Unu"), prog.vizite("Proba Copie Doi")), ([("d2", "confirmed")],) * 2)
    w.pana("копия снова целая", prog.copie, "la_zi")
    w.srv("ora")
    w.ok("ежечасная уборка живую копию не тронула", w.srv("fisiere"), [w.srv.copie()[1]])


def program_vechi(w: Lume, bot: pathlib.Path) -> None:
    """Программа ещё прежняя, телефон уже новый; потом её обновили на той же папке данных."""
    from harness import add_appt, clinic_today
    prog, tel = w.calculator().up(bot), w.telefon()
    add_appt(prog.c, clinic_today().isoformat(), "10:00", "Proba Veche", "069000021")
    time.sleep(8)
    w.ok("прежняя программа копии не заводит", (w.srv("sql", "SELECT count(*) FROM copii"), w.srv("fisiere")), ([[0]], []))
    tel.go(w.srv.url + "/app/leaga#ABCD1234")
    w.ok("новый телефон: код не подошёл, сказано словами", tel.says("Codul este greșit"), "Codul este greșit")
    ok, code = prog.post("/api/settings/phones/link", uid="u2")
    w.ok(f"прежняя программа нового телефона не подключает ({code or 'адреса нет'})", ok, False)
    w.ok("в журнале сервера ни одной ошибки", [x for x in w.srv("log").splitlines() if "Traceback" in x], [])
    prog.down()
    prog.up()
    w.porneste(prog)
    w.leaga(prog, tel)
    w.scrie(tel, "Proba Noua", "069000022")
    w.ok("после обновления: запись с телефона вошла", (tel.says("A intrat în jurnal"), prog.vizite("Proba Noua")), ("A intrat în jurnal", [("d2", "confirmed")]))
    w.ok("прежний визит на месте", len(prog.vizite("Proba Veche")), 1)


SCENE = {"cerc": cerc, "copie": din_copie, "veche": program_vechi}


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if argv[:1] == ["--serve"]:
        serve(argv[1])
        return 0
    if set(argv) - {*FELURI, *SCENE}:
        print(f"copy_e2e.py [{' | '.join(FELURI)}] [{' | '.join(SCENE)}] — без слов оба вида хранилища и все сцены; тяжёлое: через `.\\dev heavy`")
        return 2
    sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "bot"), str(ROOT / "scripts")]
    from harness import _rmtree_settled
    tmp, out, t0 = pathlib.Path(tempfile.mkdtemp(prefix="dp_cerc_")), [], time.monotonic()
    names = [n for n in SCENE if n in argv] or list(SCENE)
    if "veche" in names:
        subprocess.run(["git", "archive", "-o", str(tmp / "v.tar"), VECHE, "bot"], cwd=ROOT, check=True, timeout=60)
        shutil.unpack_archive(tmp / "v.tar", tmp / "veche", filter="data")
    try:
        for fel in [f for f in FELURI if f in argv] or FELURI:
            for name in names:
                print(f"\n=== {name} · хранилище: {'рядом' if fel == 'alaturi' else 'второй сервер'} ===", flush=True)
                w = None
                try:
                    w = Lume(fel, out)
                    SCENE[name](*((w, tmp / "veche" / "bot") if name == "veche" else (w,)))
                    w.ok("в журнале сервера ни одного сбоя", [x for x in w.srv("log").splitlines() if "Traceback" in x], [])
                except Exception:  # noqa: BLE001 — сцена упала: остальные всё равно пройти
                    out.append((f"{fel}: сцена {name} дошла до конца", False))
                    print("  НЕТ  сцена упала\n" + traceback.format_exc(), flush=True)
                    if w is not None:
                        with contextlib.suppress(Exception):    # сервер мог упасть первым
                            print("--- сервер ---\n" + "\n".join(w.srv("log").splitlines()[-15:]))
                finally:
                    if w is not None:
                        w.close()
    finally:
        _rmtree_settled(tmp)
    bad = [n for n, good in out if not good]
    print(f"\n{len(out) - len(bad)} из {len(out)} за {time.monotonic() - t0:.0f} с" + "".join(f"\n  НЕТ  {n}" for n in bad))
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
