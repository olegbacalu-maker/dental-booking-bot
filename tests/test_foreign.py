"""«Componente terțe»: опись чужих частей и тексты их лицензий — `/api/licenses`; сама опись сверяется в test_structure."""
import json

from harness import Client, Result, Server

PHRASE = {"MIT": "Permission is hereby granted, free of charge", "Apache-2.0": "Apache License",
          "OFL-1.1": "SIL OPEN FONT LICENSE", "PSF-2.0": "PYTHON SOFTWARE FOUNDATION LICENSE", "ISC AND MIT": "ISC License"}


def _get(c: Client, path: str) -> tuple[int, dict]:
    r = c.get(path)
    return r.status, json.loads(r.body)


def suite_api(res: Result) -> None:
    """Опись целиком, текст каждой части, отказ без входа и на чужое имя группы."""
    with Server() as srv:
        stranger = Client(srv.url)
        res.ok("без входа — 401, и опись, и текст",
               [stranger.get(p).status for p in ("/api/licenses", "/api/licenses/ui/0")] == [401, 401],
               "версии частей программы видны в сети клиники до входа")
        c = Client(srv.url).login()
        code, body = _get(c, "/api/licenses")
        groups = {g["key"]: g for g in (body.get("data") or {}).get("groups", [])}
        res.ok("четыре группы с румынскими именами",
               code == 200 and list(groups) == ["ui", "engine", "window", "setup"]
               and all(g["title"] and g["parts"] for g in groups.values()), f"код {code}, группы {list(groups)}")
        texts = {}
        for key, g in groups.items():
            for n in {p["text"] for p in g["parts"]}:
                code, body = _get(c, f"/api/licenses/{key}/{n}")
                texts[key, n] = (body.get("data") or {}).get("text", "") if code == 200 else ""
        art = [p for p in groups["ui"]["parts"] if p.get("commit")] if groups else []
        res.ok("у рисунков — версия набора, коммит отдельным полем",
               bool(art) and all(p["version"].count(".") == 2 and p["commit"] not in p["version"] for p in art),
               f"в колонке версии обрезок коммита: {[p['version'] for p in art]}")
        lost = [p["name"] for key, g in groups.items() for p in g["parts"] if len(texts[key, p["text"]]) < 60]
        res.ok("у каждой части открывается текст", bool(texts) and not lost, f"пусто у: {lost[:5]}")
        wrong = [f"{p['name']} ({p['license']})" for key, g in groups.items() for p in g["parts"]
                 if (want := PHRASE.get(p["license"])) and want.lower() not in
                 " ".join(texts[key, p["text"]].replace("*", " ").replace(">", " ").split()).lower()]
        res.ok("текст — той лицензии, что названа у части", not wrong,
               f"номера текстов разошлись с файлом группы: {wrong[:5]}")
        last = max(p["text"] for p in groups["ui"]["parts"]) if groups else 0
        bad = {p: c.get(p).status for p in (f"/api/licenses/ui/{last + 1}", "/api/licenses/ui/-1", "/api/licenses/nope/0",
                                            "/api/licenses/..%2Fcss%2Fpanel/0")}
        res.ok("чужой номер и чужое имя — 404", set(bad.values()) == {404}, f"коды {bad}")
