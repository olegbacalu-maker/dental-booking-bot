"""Web Push (app/push.py): провод — шифрование, VAPID, список служб, стенд службы; очередь и проход,
подписка телефона, проба по кнопке, задачи cron.

Шифрование держит пример RFC 8291 Appendix A байт в байт, а расшифровывает «телефон» этого файла —
своей записью RFC 8188 на HKDF из `cryptography`, независимой от `push._hkdf`. Подпись VAPID проверяет
открытый ключ из самого заголовка. Служба push — стенд в процессе теста (http.server): прод знает
только три хоста из `push.HOSTS`, тесты пускают в список свой адрес переменной DP_PUSH_STAND.
Очередь и проход идут в процессе прогона на своей базе (`_base`); подписка, проба и задачи — через
сервер облака с тем же стендом.
"""
import ast
import contextlib
import http.server
import itertools
import shutil
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from harness import CLOUD, Client, Result, Server, free_port, unb64u

sys.path.insert(0, str(CLOUD))
from app import config  # noqa: E402 — ключ и стенд подставляются на время набора
from app import db as cdb  # noqa: E402 — очередь и проход в процессе прогона (suite_outbox)
from app import push  # noqa: E402 — провод, наборы зовут его прямо
from app import account, archive, download, fleet, jobs, payments, sms, smsmd, terms  # noqa: E402 — места событий
from app import views  # noqa: E402 — карточка «Notificări» без сервера (suite_tech)
from app import tools  # noqa: E402 — команда vapid и строки check без подпроцесса (suite_tools)
from test_branches import DIRECTOR, _enter, _register, _sql, _token_of  # noqa: E402
from test_catalog import _switched  # noqa: E402
from test_contlink import _link, _open  # noqa: E402
from test_patient import _on  # noqa: E402
from test_pwa import ANDROID, ENV, IPHONE, OTHER_MAIL, _aid, _mark, _sid  # noqa: E402

# RFC 8291 Appendix A: ключи, соль, секрет и ожидаемое тело (заголовок + шифротекст)
RFC = {
    "plaintext": "V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24",
    "as_private": "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw",
    "as_public": "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8",
    "ua_private": "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94",
    "ua_public": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
    "salt": "DGv6ra1nlYgDCS1FRnbzlw",
    "auth": "BTBZMqHH6r4Tts7J_aSIgg",
    "header": "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8",
    "ciphertext": "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ",
}
FCM = "https://fcm.googleapis.com/fcm/send/dXJ0aWNsZSBvZiB0aGUgdGVzdA:APA91bHtoken"
APPLE = "https://web.push.apple.com/QGuTj0k1MTdcl4hBsV0lj4HQX1uC6pGrdnVYbXWBsqPP"
MOZILLA = "https://updates.push.services.mozilla.com/wpush/v2/gAAAAABtoken"
# тело по форме Declarative Web Push, как его будут слать события
DWP = json.dumps({"web_push": 8030, "notification": {
    "title": "DentPilot", "body": "Nota de plată este gata.", "lang": "ro", "tag": "invoice",
    "navigate": "https://cloud.dentpilot.md/cont?c=1#plati"}}, ensure_ascii=False).encode("utf-8")


def _b64(raw: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _point(key) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _decrypt(body: bytes, ua_key: ec.EllipticCurvePrivateKey, auth: bytes) -> tuple[bytes, dict]:
    """Телефон: заголовок RFC 8188, ECDH, HKDF, AES-GCM, разделитель последней записи. → (текст, заголовок)."""
    salt, rs, idlen = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    as_public, record = body[21:21 + idlen], body[21 + idlen:]
    ua_public = _point(ua_key.public_key())
    shared = ua_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))

    def hkdf(salt_: bytes, ikm: bytes, info: bytes, n: int) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt_, info=info).derive(ikm)

    ikm = hkdf(auth, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    data = AESGCM(cek).decrypt(nonce, record, None).rstrip(b"\x00")
    if not data.endswith(b"\x02"):
        raise ValueError("нет разделителя последней записи 0x02")
    return data[:-1], {"salt": salt, "rs": rs, "idlen": idlen, "as_public": as_public, "record": len(record)}


def _phone(endpoint: str) -> tuple[ec.EllipticCurvePrivateKey, bytes, dict]:
    key = ec.generate_private_key(ec.SECP256R1())
    auth = os.urandom(16)
    return key, auth, {"endpoint": endpoint, "p256dh": _b64(_point(key.public_key())), "auth": _b64(auth)}


def _jwt(header: str) -> tuple[dict, dict, str, int]:
    """Разбор `vapid t=…, k=…` и проверка подписи ключом k: (шапка, claims, k, длина подписи).
    Подпись не сошлась — InvalidSignature."""
    m = re.fullmatch(r"vapid t=([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+), k=([A-Za-z0-9_-]+)", header)
    if not m:
        raise ValueError(f"не vapid: {header!r}")
    h, c, s, k = m.groups()
    sig = unb64u(s)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64u(k))
    der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
    pub.verify(der, f"{h}.{c}".encode("ascii"), ec.ECDSA(hashes.SHA256()))
    return json.loads(unb64u(h)), json.loads(unb64u(c)), k, len(sig)


@contextlib.contextmanager
def _wire(key: str = "", stand: str = ""):
    """Ключ и стенд на время набора; кэш JWT и таймаут — как были."""
    saved = (config.VAPID_PRIVATE, config.PUSH_STAND, push.TIMEOUT)
    push._jwt.clear()
    config.VAPID_PRIVATE, config.PUSH_STAND = key, stand
    try:
        yield
    finally:
        config.VAPID_PRIVATE, config.PUSH_STAND, push.TIMEOUT = saved
        push._jwt.clear()


class _Quiet(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


class Stand:
    """Служба push в процессе теста: записывает каждый запрос и отвечает кодом, который ставит тест."""

    def __init__(self):
        self.seen: list[tuple[str, str, dict, bytes]] = []    # (метод, путь, заголовки, тело)
        self.status, self.location, self.reply, self.slow = 201, "", b"", 0.0
        stand = self

        class H(http.server.BaseHTTPRequestHandler):
            def _any(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                stand.seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                time.sleep(stand.slow)
                self.send_response(stand.status)
                if stand.location:
                    self.send_header("Location", stand.location)
                self.send_header("Content-Length", str(len(stand.reply)))
                self.end_headers()
                self.wfile.write(stand.reply)

            do_POST = do_GET = _any

            def log_message(self, *a):
                pass

        self.srv = _Quiet(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


def suite_rfc8291(res: Result) -> None:
    """Шифрование aes128gcm: пример RFC 8291 Appendix A байт в байт, телефон расшифровывает, свежие соль и ключ."""
    got = push.encrypt(unb64u(RFC["plaintext"]), RFC["ua_public"], RFC["auth"], salt=unb64u(RFC["salt"]),
                       server_key=push.load_key(RFC["as_private"]))
    want = unb64u(RFC["header"]) + unb64u(RFC["ciphertext"])
    res.check("RFC 8291 Appendix A: заголовок и шифротекст байт в байт (144 байта)", (got, len(got)), (want, 144))
    ua_rfc = ec.derive_private_key(int.from_bytes(unb64u(RFC["ua_private"]), "big"), ec.SECP256R1())
    plain, head = _decrypt(want, ua_rfc, unb64u(RFC["auth"]))
    res.check("телефон теста читает тело RFC его ключами (расшифровщик независим от push.py)",
              plain, b"When I grow up, I want to be a watermelon")
    res.check("заголовок RFC 8188: rs 4096, idlen 65, открытый ключ сервера из примера",
              (head["rs"], head["idlen"], _b64(head["as_public"])), (4096, 65, RFC["as_public"]))

    key, auth, sub = _phone(FCM)
    one = push.encrypt(DWP, sub["p256dh"], sub["auth"])
    two = push.encrypt(DWP, sub["p256dh"], sub["auth"])
    p1, h1 = _decrypt(one, key, auth)
    p2, h2 = _decrypt(two, key, auth)
    res.check("свой телефон: тело DWP расшифровывается тем же", (p1, p2), (DWP, DWP))
    res.ok("соль и ключ сервера — новые на каждое сообщение",
           h1["salt"] != h2["salt"] and h1["as_public"] != h2["as_public"])
    res.check("длина тела: заголовок 86 + текст + разделитель + тег 16",
              len(one), 86 + len(DWP) + 1 + 16)
    biggest = push.encrypt(b"x" * push.PLAIN_MAX, sub["p256dh"], sub["auth"])
    res.ok("предел RFC 8291: 3 993 байта текста — тело ровно 4 096", len(biggest) == 4096, str(len(biggest)))

    def refused(fn) -> bool:
        try:
            fn()
        except ValueError:
            return True
        return False

    res.ok("текст длиннее 3 993 байт — отказ", refused(lambda: push.encrypt(b"x" * (push.PLAIN_MAX + 1),
                                                                         sub["p256dh"], sub["auth"])))
    res.ok("auth не 16 байт — отказ", refused(lambda: push.encrypt(DWP, sub["p256dh"], _b64(os.urandom(15)))))
    res.ok("p256dh — не точка P-256 — отказ",
           refused(lambda: push.encrypt(DWP, _b64(b"\x04" + b"\x00" * 64), sub["auth"])))
    res.ok("p256dh не base64url — отказ", refused(lambda: push.encrypt(DWP, sub["p256dh"] + "+/", sub["auth"])))


def suite_vapid(res: Result) -> None:
    """VAPID: подпись ES256 открытым ключом, aud — origin службы, exp 12 ч (Apple: не дальше суток), sub https,
    JWT на службу не чаще раза в час; ключ — из окружения, кривой или пустой — push выключен."""
    private, public = push.generate()
    with _wire():
        res.ok("ключа нет: push выключен, открытого ключа нет", not push.enabled() and push.public_key() == "")
        try:
            push.vapid(FCM, now=1000)
            res.ok("ключа нет: vapid отказывает", False, "подписал без ключа")
        except ValueError:
            res.ok("ключа нет: vapid отказывает", True)
    with _wire(key="не-ключ"):
        res.ok("кривой ключ: push выключен", not push.enabled())
    with _wire(key=_b64(os.urandom(31))):
        res.ok("ключ 31 байт: push выключен", not push.enabled())
    with _wire(key=private):
        k = unb64u(push.public_key())
        res.ok("ключ есть: открытый — 65 байт несжатой точки той же пары",
               push.enabled() and len(k) == 65 and k[0] == 4 and push.public_key() == public)
        t0 = 1_800_000_000
        head, claims, kk, siglen = _jwt(push.vapid(FCM, now=t0))
        res.check("шапка JWT: ES256", head, {"typ": "JWT", "alg": "ES256"})
        res.check("подпись — сырые r‖s 64 байта, k — открытый ключ сервера", (siglen, kk), (64, public))
        res.check("aud — origin службы, без пути", claims["aud"], "https://fcm.googleapis.com")
        res.ok("exp — через 12 ч, не дальше суток (Apple: BadJwtToken)",
               claims["exp"] - t0 == 12 * 3600 and 0 < claims["exp"] - t0 <= 86400, str(claims["exp"] - t0))
        res.ok("sub — адрес сайта по https, без почты",
               claims["sub"] == config.SITE_URL and claims["sub"].startswith("https://") and "@" not in claims["sub"],
               claims["sub"])
        res.check("три поля claims и ничего лишнего", sorted(claims), ["aud", "exp", "sub"])
        auds = [_jwt(push.vapid(u, now=t0))[1]["aud"] for u in (APPLE, MOZILLA,
                                                                "https://fcm.googleapis.com:443/wp/abc")]
        res.check("aud Apple, Mozilla, FCM с портом 443 — origin без пути и без порта по умолчанию", auds,
                  ["https://web.push.apple.com", "https://updates.push.services.mozilla.com",
                   "https://fcm.googleapis.com"])
        try:
            bad = push.vapid(FCM, now=t0).replace(", k=", "A, k=", 1)
            _jwt(bad)
            res.ok("испорченная подпись не проходит проверку теста", False)
        except (InvalidSignature, ValueError):
            res.ok("испорченная подпись не проходит проверку теста", True)

        first = push.vapid(FCM, now=t0)
        res.check("тот же JWT через полчаса", push.vapid(FCM, now=t0 + 1800), first)
        res.check("тот же JWT, другой путь той же службы (aud — origin)",
                  push.vapid("https://fcm.googleapis.com/wp/other", now=t0 + 1800), first)
        edge = t0 + push.VAPID_EXP - push.VAPID_FRESH
        res.check("тот же JWT, пока до exp час и больше", push.vapid(FCM, now=edge), first)
        fresh = push.vapid(FCM, now=edge + 1)
        res.ok("до exp меньше часа — новый JWT с новым exp",
               fresh != first and _jwt(fresh)[1]["exp"] == edge + 1 + push.VAPID_EXP)
        apple = push.vapid(APPLE, now=t0)
        res.ok("у другой службы — свой JWT со своим aud",
               apple != first and _jwt(apple)[1]["aud"] == "https://web.push.apple.com")
        push._jwt.clear()
        signed, last, gaps = set(), None, []
        for minute in range(24 * 60):
            now = t0 + 60 * minute
            token = push.vapid(APPLE, now=now)
            if token not in signed:
                if last is not None:
                    gaps.append(now - last)
                signed.add(token)
                last = now
        res.ok("сутки запросов раз в минуту: JWT подписан не больше трёх раз, между подписями ≥ часа",
               len(signed) <= 3 and all(g >= 3600 for g in gaps), f"подписей {len(signed)}, промежутки {gaps[:5]}")
    other, other_pub = push.generate()
    with _wire(key=private):
        before = push.vapid(FCM, now=1_800_000_000)
        config.VAPID_PRIVATE = other
        after = push.vapid(FCM, now=1_800_000_000)
        res.ok("ключ сменился — JWT и k новые, старый из памяти не выдан",
               after != before and _jwt(after)[2] == other_pub and _jwt(before)[2] == public)


def suite_allow(res: Result) -> None:
    """Список служб: три хоста (Apple — поддомены), только https:443 без логина; стенд — переменной;
    запрос на чужой адрес не уходит, редирект службы не исполняется."""
    good = [FCM, "https://fcm.googleapis.com/wp/abc", APPLE, "https://api.push.apple.com/x", MOZILLA,
            "https://FCM.googleapis.com/fcm/send/x", "https://fcm.googleapis.com:443/fcm/send/x"]
    res.check("три службы проходят (web.push.apple.com — как поддомен, регистр и порт 443 не мешают)",
              [u for u in good if not push.allowed(u)], [])
    bad = ["https://evil.example/fcm/send/x", "https://fcm.googleapis.com.evil.com/x",
           "https://evilfcm.googleapis.com/x", "https://push.apple.com/x", "https://evilpush.apple.com/x",
           "https://web.push.apple.com.evil.com/x", "http://fcm.googleapis.com/fcm/send/x",
           "https://user@fcm.googleapis.com/x", "https://user:pw@web.push.apple.com/x",
           "https://evil.com@fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x",
           "https://fcm.googleapis.com:99999/x", "https://142.250.185.10/fcm/send/x", "https://[::1]/x",
           "https://localhost/x", "https://127.0.0.1/x", "https://fcm.googleapis.com./x",
           "ftp://fcm.googleapis.com/x", "https://fcm.googleapis.com/x\r\nHost: evil.com",
           "https://fcm.googleapis.com/x y", "https://fcm.googleapis.com/ä", "https://fcm.googleapis.com。evil/x",
           "https://updates.push.services.mozilla.com.evil/x",
           "https://fcm.googleapis.com/" + "a" * push.ENDPOINT_MAX, "", "fcm.googleapis.com/x", None, 42]
    res.check("чужой хост, хвост, http, логин, порт, IP, localhost, точка в конце, пробел, CRLF, не ASCII, длина — отказ",
              [u for u in bad if push.allowed(u)], [])
    res.ok("длина: ровно ENDPOINT_MAX ещё проходит",
           push.allowed("https://fcm.googleapis.com/" + "a" * (push.ENDPOINT_MAX - 27)))

    target, evil = Stand(), Stand()
    private, _ = push.generate()
    try:
        _, _, sub = _phone(target.url + "/push/abc")
        with _wire(key=private):
            res.ok("стенд без DP_PUSH_STAND — не служба", not push.allowed(sub["endpoint"]))
            r = push.post(sub, DWP, push.TTL_SHORT)
            res.ok("post на адрес не из списка — отказ без запроса",
                   r.kind == "refused" and r.status == 0 and not target.seen, f"{r} / {len(target.seen)}")
        with _wire(key=private, stand=target.url):
            res.ok("стенд по DP_PUSH_STAND — служба; другой порт, логин и https на том же хосте — нет",
                   push.allowed(sub["endpoint"]) and not push.allowed(evil.url + "/push/abc")
                   and not push.allowed(target.url.replace("http://", "http://u@") + "/x")
                   and not push.allowed(target.url.replace("http://", "https://") + "/x"))
            target.location = evil.url + "/steal"
            codes = {}
            for code in (301, 302, 303, 307, 308):
                target.status = code
                r = push.post(sub, DWP, push.TTL_SHORT)
                codes[code] = (r.status, r.kind)
            res.check("редирект службы — ответ, не переход: код и refused",
                      codes, {c: (c, "refused") for c in (301, 302, 303, 307, 308)})
            res.ok("редирект со службы на чужой хост — запроса туда нет",
                   not evil.seen and len(target.seen) == 5, f"чужой получил {len(evil.seen)}")
    finally:
        target.close()
        evil.close()


def suite_stand(res: Result) -> None:
    """Служба push в процессе теста: заголовки (TTL > 0, Urgency, Topic, VAPID), телефон расшифровывает
    то же тело; ответы службы → ok / gone / retry / refused; таймаут и мёртвый порт — повтор; кривые
    TTL, Topic, Urgency, размер и пустой ключ — отказ без запроса."""
    stand = Stand()
    private, public = push.generate()
    try:
        key, auth, sub = _phone(stand.url + "/push/SECRET-TOKEN-123")
        with _wire(key=private, stand=stand.url):
            r = push.post(sub, DWP, push.TTL_LONG, topic="invoice")
            method, path, head, body = stand.seen[-1]
            res.check("201 → ok", (r.status, r.kind), (201, "ok"))
            res.check("POST на путь подписки", (method, path), ("POST", "/push/SECRET-TOKEN-123"))
            res.check("Content-Encoding aes128gcm, тип — байты",
                      (head.get("content-encoding"), head.get("content-type")),
                      ("aes128gcm", "application/octet-stream"))
            res.ok("TTL > 0, как заказано (3 дня); без него служба 400, ноль Apple отвергает",
                   head.get("ttl", "").isdigit() and int(head["ttl"]) > 0 and int(head["ttl"]) == push.TTL_LONG,
                   repr(head.get("ttl")))
            res.check("Urgency normal, Topic — ключ события (≤ 32, base64url)",
                      (head.get("urgency"), head.get("topic")), ("normal", "invoice"))
            _, claims, k, _ = _jwt(head.get("authorization", ""))
            res.ok("Authorization: vapid подписан ключом сервера, aud — origin стенда",
                   k == public and claims["aud"] == stand.url, f"{claims} {k[:8]}")
            plain, info = _decrypt(body, key, auth)
            res.check("телефон расшифровал то же тело DWP", json.loads(plain), json.loads(DWP))
            res.check("в теле одна запись rs 4096, ключ сервера 65 байт", (info["rs"], info["idlen"]), (4096, 65))

            r2 = push.post(sub, DWP, push.TTL_SHORT, urgency="high")
            _, _, head2, body2 = stand.seen[-1]
            res.ok("второе сообщение: новая соль, тот же JWT (переподпись не чаще часа), без Topic",
                   body2[:16] != body[:16] and head2.get("authorization") == head.get("authorization")
                   and "topic" not in head2 and r2.kind == "ok")
            res.check("TTL 1 день и Urgency high — как заказано", (head2.get("ttl"), head2.get("urgency")),
                      (str(push.TTL_SHORT), "high"))

            kinds = {}
            for code in (200, 201, 202, 404, 410, 429, 500, 502, 503, 400, 403, 413):
                stand.status = code
                stand.reply = b'{"reason":"BadJwtToken"}' if code == 403 else b"x"
                kinds[code] = push.post(sub, DWP, push.TTL_SHORT).kind
            res.check("ответы службы: 2xx ok; 404, 410 — подписки нет; 429, 5xx — повтор; 400, 403, 413 — отказ",
                      kinds, {200: "ok", 201: "ok", 202: "ok", 404: "gone", 410: "gone", 429: "retry",
                              500: "retry", 502: "retry", 503: "retry", 400: "refused", 403: "refused",
                              413: "refused"})
            stand.status, stand.reply = 403, b'{"reason":"BadJwtToken"}'
            r = push.post(sub, DWP, push.TTL_SHORT)
            res.ok("причина отказа Apple — в заметке, адреса подписки там нет",
                   "BadJwtToken" in r.note and "403" in r.note and "SECRET-TOKEN" not in r.note, r.note)
            stand.status, stand.reply = 201, b""

            push.TIMEOUT, stand.slow = 0.5, 2.0
            t = time.monotonic()
            r = push.post(sub, DWP, push.TTL_SHORT)
            took = time.monotonic() - t
            stand.slow = 0.0
            res.ok("служба думает дольше TIMEOUT — повтор без кода, не ждём её",
                   (r.status, r.kind) == (0, "retry") and took < 1.8 and "SECRET-TOKEN" not in r.note,
                   f"{r} за {took:.1f} с")
        dead = f"http://127.0.0.1:{free_port()}"
        with _wire(key=private, stand=dead):
            r = push.post({**sub, "endpoint": dead + "/push/x"}, DWP, push.TTL_SHORT)
            res.check("служба не отвечает (порт закрыт) — повтор без кода", (r.status, r.kind), (0, "retry"))

        before = len(stand.seen)
        refused = []
        with _wire(key=private, stand=stand.url):
            for label, kw in (("TTL 0", {"ttl": 0}), ("TTL -1", {"ttl": -1}), ("TTL True", {"ttl": True}),
                              ("TTL 1.5", {"ttl": 1.5}), ("TTL строкой", {"ttl": "60"}),
                              ("Urgency urgent", {"ttl": 60, "urgency": "urgent"}),
                              ("Topic с пробелом", {"ttl": 60, "topic": "a b"}),
                              ("Topic 33 знака", {"ttl": 60, "topic": "x" * 33}),
                              ("Topic пустой", {"ttl": 60, "topic": ""}),
                              ("тело больше PAYLOAD_MAX", {"ttl": 60, "body": b"x" * (push.PAYLOAD_MAX + 1)})):
                body = kw.pop("body", DWP)
                try:
                    push.post(sub, body, **kw)
                except ValueError:
                    refused.append(label)
        with _wire(key="", stand=stand.url):
            try:
                push.post(sub, DWP, push.TTL_SHORT)
            except ValueError:
                refused.append("ключа нет")
        res.check("кривые TTL, Urgency, Topic, размер и пустой ключ — отказ", len(refused), 11)
        res.check("…и ни одного запроса к службе", len(stand.seen), before)
        with _wire(key=private, stand=stand.url):
            r = push.post(sub, b"x" * push.PAYLOAD_MAX, push.TTL_SHORT)
            res.ok("ровно PAYLOAD_MAX байт — уходит", r.kind == "ok", str(r))
    finally:
        stand.close()


def suite_tools(res: Result) -> None:
    """Команда `vapid` и строки `check` без подпроцесса (подпроцесс — test_deploy.suite_check): пара один раз,
    при живом ключе отказ без новой пары; пустой ключ — предупреждение; стенд при боевом адресе — не «ok»."""
    code, lines = tools.vapid_new("", force=False)
    private = next((ln.split("=", 1)[1] for ln in lines if ln.startswith("DP_VAPID_PRIVATE=")), "")
    public = next((ln.rsplit(" ", 1)[1] for ln in lines if ln.startswith("открытый ключ")), "")
    res.ok("vapid без ключа: строка DP_VAPID_PRIVATE и открытый ключ той же пары",
           code == 0 and len(private) == 43 and push.public_of(push.load_key(private)) == public, lines)
    code, lines = tools.vapid_new(private, force=False)
    res.ok("vapid при живом ключе — отказ (код 1) без новой пары: она погасила бы подписки телефонов",
           code == 1 and not any(ln.startswith("DP_VAPID_PRIVATE=") for ln in lines)
           and any("гасит подписки" in ln for ln in lines), lines)
    code, lines = tools.vapid_new(private, force=True)
    fresh = next((ln.split("=", 1)[1] for ln in lines if ln.startswith("DP_VAPID_PRIVATE=")), "")
    res.ok("vapid --force — новая пара и то же предупреждение",
           code == 0 and fresh not in ("", private) and any("гасит подписки" in ln for ln in lines), lines)

    live, local = "https://cloud.dentpilot.md", "http://127.0.0.1:8090"
    res.check("check: пустой ключ — предупреждение «push выключен», не препятствие",
              [(lvl, "push выключен" in line) for lvl, line in tools.push_lines("", "", live)], [(tools.WARN, True)])
    res.check("check: ключ есть — ok и первые 8 знаков открытого",
              tools.push_lines(private, "", live), [(tools.OK, f"push: ключ VAPID есть, открытый {public[:8]}…")])
    res.check("check: кривой ключ — препятствие",
              [lvl for lvl, _ in tools.push_lines("не-ключ", "", live)], [tools.BAD])
    stand = tools.push_lines(private, "http://127.0.0.1:9", live + "/")
    res.ok("check: стенд push при боевом адресе — предупреждение, не «ok»",
           any(lvl == tools.WARN and "DP_PUSH_STAND" in line for lvl, line in stand)
           and not any(lvl == tools.OK and "DP_PUSH_STAND" in line for lvl, line in stand), stand)
    res.ok("check: регистр боевого адреса не обходит",
           any("DP_PUSH_STAND" in line for _, line in tools.push_lines("", "http://127.0.0.1:9",
                                                                       "https://Cloud.DentPilot.md")))
    res.check("check: стенд у машины разработчика — без предупреждения о стенде",
              [line for _, line in tools.push_lines(private, "http://127.0.0.1:9", local) if "DP_PUSH_STAND" in line],
              [])


# ---------- очередь, подписка, проба, карточка ----------

TITLE, BODY = "Nota de plată", "Nota pentru luna martie este gata."
ALTA = "Clinica Dentară Alta Centru Medical Botanica Sud"     # 48 знаков: в тексте укорачивается до слова


@contextlib.contextmanager
def _base(path):
    """База облака в процессе прогона: очередь и проход зовутся прямо, как их зовут маршрут и задача."""
    keep = config.DB_PATH
    config.DB_PATH = pathlib.Path(path)
    try:
        yield
    finally:
        config.DB_PATH = keep


def _fixture() -> None:
    """Две клиники и две записи с входом каждая в свою — без сервера, строками схемы."""
    cdb.init()
    now = cdb.now_iso()
    with cdb.connect(immediate=True) as con:
        for cid, name in (("c_main", "Clinica Zâmbet"), ("c_alta", ALTA)):
            con.execute("INSERT INTO clinics(id, name, created_at) VALUES(?,?,?)", (cid, name, now))
        for aid, mail in (("a_dir", DIRECTOR), ("a_alt", OTHER_MAIL)):
            con.execute("INSERT INTO accounts(id, provider, subject, email, created_at) VALUES(?,?,?,?,?)",
                        (aid, "email", mail, mail, now))
        con.executemany("INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES(?,?,?)",
                        (("a_dir", "c_main", now), ("a_alt", "c_alta", now)))


def _here(con, aid: str, sid: str, stand: "Stand", tag: str, auto: bool = False) -> tuple:
    """Телефон подписался (как маршрут подписки) → его ключ, секрет и «записана ли»; путь на стенде — /push/<tag>."""
    key, auth, sub = _phone(f"{stand.url}/push/{tag}")
    on = push.subscribe(con, aid, sid, sub["endpoint"], sub["p256dh"], sub["auth"], "Android · Chrome", auto=auto)
    return key, auth, on


def _got(stand: "Stand", since: int, phones: dict) -> list:
    """Запросы к стенду после `since`: (телефон, заголовки, расшифрованное тело)."""
    out = []
    for _, path, head, body in stand.seen[since:]:
        who = path.rsplit("/", 1)[1]
        key, auth = phones[who][:2]
        plain, _ = _decrypt(body, key, auth)
        out.append((who, head, json.loads(plain)))
    return out


def _row(sql: str, *args):
    with cdb.connect() as con:
        r = con.execute(sql, args).fetchone()
        return tuple(r) if r is not None else None


def _q(cid: str, kind: str, key: str, tab: str = "licenta", body: str = BODY, skip: str = "") -> int:
    with cdb.connect(immediate=True) as con:
        return push.queue(con, cid, kind, key, TITLE, body, tab, skip=skip)


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime(cdb.TS)


def suite_outbox(res: Result) -> None:
    """Очередь и проход без сервера облака: строка на подписку записи с входом в клинику и с галочкой, повтор
    события — без строки, адресаты — по account_clinics в момент отправки, без Topic, TTL по виду, 5xx — повтор,
    отказ — без повторов, 404/410 — подписка снята, пометка прохода, сутки, без ключа — ничего, чистка 30 дней."""
    stand = Stand()
    private, _ = push.generate()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_push_"))
    try:
        with _wire(key=private, stand=stand.url), _base(tmp / "cloud.db"):
            _fixture()
            with cdb.connect(immediate=True) as con:
                phones = {"dir": _here(con, "a_dir", "s_dir", stand, "dir"),
                          "alt": _here(con, "a_alt", "s_alt", stand, "alt")}
            res.ok("исходники нашлись: две подписки заведены, галочки по умолчанию",
                   all(p[2] for p in phones.values())
                   and _row("SELECT count(*) FROM push_subs WHERE events=?", push.fresh()) == (2,))

            n1 = _q("c_main", "invoice", "p_1", "plati")
            n2 = _q("c_main", "invoice", "p_1", "plati")
            res.check("событие клиники — строка подписке её записи; запись чужой клиники — без строки", n1, 1)
            res.check("повтор того же события (вид и ключ) — строки нет", n2, 0)
            since = len(stand.seen)
            done = push.flush()
            got = _got(stand, since, phones)
            res.check("проход: отправлено одно — телефону записи клиники", (done.sent, [g[0] for g in got]),
                      (1, ["dir"]))
            who, head, note = got[0] if got else ("", {}, {})
            res.check("телефон расшифровал: заголовок, текст без имени клиники (клиника одна), переход без ?c=, тег",
                      note, {"web_push": 8030, "notification": {
                          "title": TITLE, "body": BODY, "navigate": push.navigate("c_main", "plati", False),
                          "lang": "ro", "tag": "invoice.c_main"}})
            res.check("⛔ очередь шлёт без Topic: служба видит адрес, время и размер — не вид события",
                      "topic" in head, False)
            res.check("деньги: TTL 3 дня, Urgency normal", (head.get("ttl"), head.get("urgency")),
                      (str(push.TTL_LONG), "normal"))
            res.check("второй проход — ничего: строка отмечена отправленной, подписка — живой",
                      (push.flush().sent, len(stand.seen),
                       _row("SELECT fails, ok_at IS NOT NULL FROM push_subs WHERE session_id='s_dir'")),
                      (0, since + 1, (0, 1)))

            with cdb.connect(immediate=True) as con:
                push.choose(con, "s_dir", [], ["device"])
            off = _q("c_main", "device", "d_1")
            on = _q("c_main", "access", "x_1", "clinica")
            mine = _q("c_main", "terms", "t_1", skip="a_dir")
            res.check("галочка выключена — строки нет; включена — есть; запись, вызвавшая событие, — без строки",
                      (off, on, mine), (0, 1, 0))
            since = len(stand.seen)
            push.flush()
            got = _got(stand, since, phones)
            res.check("не деньги: TTL сутки", [(g[0], g[1].get("ttl")) for g in got], [("dir", str(push.TTL_SHORT))])
            bad = []
            for kind, tab in (("nimic", "plati"), ("invoice", "admin")):
                try:
                    _q("c_main", kind, "k_1", tab)
                except ValueError:
                    bad.append(kind)
            res.check("неизвестное событие или вкладка — ValueError, строки нет", bad, ["nimic", "invoice"])
            res.check("неизвестная клиника — ни строки", _q("c_none", "invoice", "k_2"), 0)

            with cdb.connect(immediate=True) as con:
                con.execute("INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES('a_dir','c_alta',?)",
                            (cdb.now_iso(),))
            body2 = "Abonamentul este plătit până la 31.03.2027."
            res.check("событие второй клиники — обеим записям с входом в неё",
                      _q("c_alta", "paid", "p_2", body=body2), 2)
            since = len(stand.seen)
            push.flush()
            notes = {g[0]: g[2]["notification"] for g in _got(stand, since, phones)}
            res.check("у записи с двумя клиниками — имя клиники в начале (длинное — до слова) и ?c=",
                      (notes.get("dir", {}).get("body"), notes.get("dir", {}).get("navigate")),
                      ("Clinica Dentară Alta Centru Medical…: abonamentul este plătit până la 31.03.2027.",
                       push.navigate("c_alta", "licenta", True)))
            res.check("у записи с одной клиникой — текст как есть, без ?c=",
                      (notes.get("alt", {}).get("body"), notes.get("alt", {}).get("navigate")),
                      (body2, push.navigate("c_alta", "licenta", False)))

            _q("c_alta", "paid", "p_3")
            with cdb.connect(immediate=True) as con:
                con.execute("DELETE FROM account_clinics WHERE account_id='a_dir' AND clinic_id='c_alta'")
            since = len(stand.seen)
            done = push.flush()
            res.check("⛔ запись отвязали от клиники до отправки — её строка не уходит, у второй уходит",
                      ([g[0] for g in _got(stand, since, phones)], done.dropped), (["alt"], 1))

            _q("c_alta", "paid", "p_4")
            with cdb.connect(immediate=True) as con:
                con.execute("DELETE FROM account_clinics WHERE account_id='a_alt'")
            since = len(stand.seen)
            push.flush()
            res.check("⛔ запись без клиник — её подписки стёрты, строка не ушла",
                      (_row("SELECT count(*) FROM push_subs WHERE account_id='a_alt'"), len(stand.seen) - since),
                      ((0,), 0))

            stand.status = 500
            _q("c_main", "access", "x_2", "clinica")
            first = push.flush()
            row = _row("SELECT tries, claimed_at, sent_at FROM push_out WHERE key='x_2'")
            stand.status = 201
            second = push.flush()
            res.check("5xx — повтор: попытка засчитана, пометка снята; следующий проход досылает",
                      (first.retry, row, second.sent), (1, (1, None, None), 1))

            _q("c_main", "access", "x_3", "clinica")
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE push_out SET claimed_at=? WHERE key='x_3'", (cdb.now_iso(),))
            busy = push.flush().sent
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE push_out SET claimed_at=? WHERE key='x_3'", (_ago(push.CLAIM + 60),))
            res.check("помеченная другим проходом строка не уходит; пометка старше 5 минут — уходит",
                      (busy, push.flush().sent), (0, 1))

            _q("c_main", "access", "x_4", "clinica")
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE push_out SET created_at=? WHERE key='x_4'", (_ago(push.FRESH + 60),))
            res.check("строка старше суток не уходит: письмо о том же у клиники уже есть", push.flush().sent, 0)

            stand.status, stand.reply = 400, b'{"reason":"BadJwtToken"}'
            _q("c_main", "access", "x_5", "clinica")
            refused = push.flush()
            stand.status, stand.reply = 201, b""
            since = len(stand.seen)
            res.check("отказ службы (400) — без повторов: попыток TRIES, у подписки счётчик сбоев",
                      (refused.refused, _row("SELECT tries FROM push_out WHERE key='x_5'"),
                       _row("SELECT fails FROM push_subs WHERE session_id='s_dir'"), push.flush().sent,
                       len(stand.seen) - since), (1, (push.TRIES,), (1,), 0, 0))

            with _wire(key="", stand=stand.url):
                _q("c_main", "access", "x_6", "clinica")
                since = len(stand.seen)
                idle = push.flush()
                res.check("без ключа VAPID — проход ничего не шлёт и строку не трогает",
                          (idle, len(stand.seen) - since,
                           _row("SELECT tries, claimed_at FROM push_out WHERE key='x_6'")),
                          (push.Flushed(), 0, (0, None)))
            res.check("ключ появился — строка уходит", push.flush().sent, 1)

            _q("c_main", "access", "x_7", "clinica")
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE push_out SET created_at=? WHERE key='x_1'", (_ago((push.KEEP_DAYS + 1) * 86400),))
                gone = push.purge(con, datetime.now(timezone.utc))
            res.check("чистка: строка старше 30 дней стёрта, свежие на месте",
                      (gone, _row("SELECT count(*) FROM push_out WHERE key='x_1'"),
                       _row("SELECT count(*) FROM push_out WHERE key='x_7'")), (1, (0,), (1,)))

            stand.status = 410
            _q("c_main", "access", "x_8", "clinica")
            since = len(stand.seen)
            lost = push.flush()
            stand.status = 201
            res.check("⛔ 404/410 — подписка снята, её строки ушли каскадом, второго запроса нет",
                      (lost.gone, len(stand.seen) - since,
                       _row("SELECT count(*) FROM push_subs WHERE session_id='s_dir'"),
                       _row("SELECT count(*) FROM push_out WHERE sub_id NOT IN (SELECT id FROM push_subs)")),
                      (1, 1, (0,), (0,)))
            res.ok("⛔ ни один запрос очереди не нёс Topic", not any("topic" in h for _, _, h, _ in stand.seen),
                   repr([h.get("topic") for _, _, h, _ in stand.seen]))
    finally:
        stand.close()


def _own(con, sid: str, field: str):
    """Поле подписки сессии; подписки нет — None (под мутацией набор доходит до своей проверки, а не падает)."""
    row = push.own(con, sid)
    return row[field] if row is not None else None


def suite_subscribe_rules(res: Result) -> None:
    """Подписка без сервера: сверка при открытии кабинета (`auto`) только обновляет известную подписку этой
    записи; «Oprește» обратно не включается; чужая запись адрес сверкой не забирает; новый адрес той же сессии
    наследует галочки; галочки — только показанные; одиннадцатый телефон вытесняет давно не открытый."""
    stand = Stand()
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_push_"))
    try:
        with _on(False):
            res.check("раздел пациентов закрыт — своей галочки новому телефону не даёт", push.fresh(), push.DEFAULT)
        with _base(tmp / "cloud.db"), _on():
            res.check("раздел открыт — новому телефону добавлена одна галочка «Cereri noi»",
                      push.choices_of(push.fresh()) - push.choices_of(push.DEFAULT), {"cereri"})
            _fixture()
            with cdb.connect(immediate=True) as con:
                res.check("сверка без подписки у сессии — не заводит",
                          _here(con, "a_dir", "s_1", stand, "p1", True)[2], False)
                key, auth, sub = _phone(f"{stand.url}/push/p1")
                ep = sub["endpoint"]
                on = push.subscribe(con, "a_dir", "s_1", ep, sub["p256dh"], sub["auth"], "Android · Chrome",
                                    auto=False)
                res.ok("нажатие — заводит, галочки по умолчанию", on and _own(con, "s_1", "events") == push.fresh())
                push.choose(con, "s_1", ["invoice"], ["invoice", "term", "paid"])
                res.check("⛔ галочки: меняются только показанные (скрытая группа SMS осталась)",
                          push.choices_of(_own(con, "s_1", "events")),
                          {"invoice", "cereri", "sms_pack", "sms_name", "device", "access", "license"})
                res.ok("сверка с тем же адресом — обновляет ключи, галочки те же",
                       push.subscribe(con, "a_dir", "s_1", ep, sub["p256dh"], sub["auth"], "x", auto=True)
                       and " term " not in (_own(con, "s_1", "events") or " term "))
                k2, a2, sub2 = _phone(f"{stand.url}/push/p1b")
                res.ok("новый адрес той же сессии (браузер сменил подписку) — галочки переходят, старый адрес стёрт",
                       push.subscribe(con, "a_dir", "s_1", sub2["endpoint"], sub2["p256dh"], sub2["auth"], "x",
                                      auto=True)
                       and " term " not in (_own(con, "s_1", "events") or " term ")
                       and con.execute("SELECT count(*) FROM push_subs WHERE endpoint=?", (ep,)).fetchone()[0] == 0)
                ep = sub2["endpoint"]
                res.ok("новый вход той же записи (другая сессия), сверка того же адреса — подписка переезжает",
                       push.subscribe(con, "a_dir", "s_2", ep, sub2["p256dh"], sub2["auth"], "x", auto=True)
                       and push.own(con, "s_2") is not None and push.own(con, "s_1") is None)
                res.check("⛔ чужая запись адрес сверкой не забирает",
                          (push.subscribe(con, "a_alt", "s_9", ep, sub2["p256dh"], sub2["auth"], "x", auto=True),
                           _own(con, "s_2", "account_id")), (False, "a_dir"))
                push.stop(con, "s_2")
                res.check("⛔ после «Oprește» сверка обратно не включает",
                          (push.subscribe(con, "a_dir", "s_2", ep, sub2["p256dh"], sub2["auth"], "x", auto=True),
                           push.own(con, "s_2")), (False, None))
                res.ok("нажатие снова — заводит с галочками по умолчанию",
                       push.subscribe(con, "a_dir", "s_2", ep, sub2["p256dh"], sub2["auth"], "x", auto=False)
                       and _own(con, "s_2", "events") == push.fresh())
                res.ok("нажатие другой записи на том же телефоне — адрес её, галочки по умолчанию",
                       push.subscribe(con, "a_alt", "s_9", ep, sub2["p256dh"], sub2["auth"], "x", auto=False)
                       and _own(con, "s_9", "account_id") == "a_alt" and push.own(con, "s_2") is None)
                for i in range(push.PHONES_MAX):
                    _here(con, "a_dir", f"m_{i}", stand, f"m{i}")
                con.execute("UPDATE push_subs SET seen_at='2026-01-01T00:00:00Z' WHERE session_id='m_0'")
                _here(con, "a_dir", "m_new", stand, "mnew")
                left = {r[0] for r in con.execute("SELECT session_id FROM push_subs WHERE account_id='a_dir'")}
                res.check("одиннадцатый телефон записи вытесняет давно не открытый",
                          (len(left), "m_0" in left, "m_new" in left), (push.PHONES_MAX, False, True))
            bad = {"p256dh не точка": (_b64(b"\x04" + b"\x00" * 64), sub["auth"]),
                   "p256dh 33 байта": (_b64(b"\x02" + b"\x01" * 32), sub["auth"]),
                   "auth 15 байт": (sub["p256dh"], _b64(b"\x01" * 15)), "не base64url": ("!!", sub["auth"])}
            res.check("ключи браузера: точка P-256 и секрет 16 байт, иначе — нет",
                      {k: push.keys_ok(*v) for k, v in bad.items()} | {"годные": push.keys_ok(sub["p256dh"], sub["auth"])},
                      {k: False for k in bad} | {"годные": True})
    finally:
        stand.close()


def _push_post(c: Client, data, headers: dict | None = None):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    return c._do("/cont/telefon/push", body, {"Content-Type": "application/json", **(headers or {})})


def _sub_json(sub: dict, auto: bool = False) -> dict:
    return {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}, "auto": auto}


def _pane(page: str) -> str:
    m = re.search(r"data-pane='telefon'>(.*?)</section>", page, re.S)
    return m.group(1) if m else ""


def _card(page: str) -> str:
    m = re.search(r"<div class='card pwa-push' id='dp-push'[^>]*>", page)
    return m.group(0) if m else ""


def _whens(page: str) -> list:
    return re.findall(r"<div class='when'>([^<]*)</div>", page)


def suite_subscribe(res: Result) -> None:
    """Маршрут подписки и карточка «Notificări»: только окно приложения на телефоне, вход — до тела, адрес
    службы и ключи проверены, тело не больше 4 КБ; галочки и «Oprește» формами; «pornite/oprite» в списке
    телефонов; без ключа VAPID — 409 и честная строка в карточке."""
    stand = Stand()
    private, public = push.generate()
    try:
        with _on(), _switched(True) as env, Server(env={**env, "DP_VAPID_PRIVATE": private, "DP_PUSH_STAND": stand.url}) as s:
            pc = _enter(s, DIRECTOR)
            _register(s, pc)
            droid = _enter(s, DIRECTOR)
            _mark(droid, ANDROID)
            iph = _enter(s, DIRECTOR)
            _mark(iph, IPHONE)
            key, auth, sub = _phone(stand.url + "/push/droid")

            def rows() -> int:
                return _sql(s, "SELECT count(*) FROM push_subs")[0][0]

            res.check("ПК (вкладка браузера, не приложение) — 403", _push_post(pc, _sub_json(sub)).status, 403)
            res.check("без входа — 401", _push_post(Client(s.url), _sub_json(sub)).status, 401)
            res.check("чужой Origin — 403",
                      _push_post(droid, _sub_json(sub), {"Origin": "https://evil.example"}).status, 403)
            got = {"чужой хост": _push_post(droid, _sub_json({**sub, "endpoint": "https://evil.example/push/x"})),
                   "ключ не точка P-256": _push_post(droid, _sub_json({**sub, "p256dh": _b64(b"\x04" + b"\x00" * 64)})),
                   "auth 15 байт": _push_post(droid, _sub_json({**sub, "auth": _b64(b"\x01" * 15)})),
                   "не JSON": _push_post(droid, b"{nu"),
                   "тело больше 4 КБ": _push_post(droid, {**_sub_json(sub), "pad": "x" * (5 * 1024)})}
            res.check("⛔ подписка: чужой хост и кривые ключи — 400, тело больше 4 КБ — 413",
                      {k: r.status for k, r in got.items()},
                      {"чужой хост": 400, "ключ не точка P-256": 400, "auth 15 байт": 400, "не JSON": 400,
                       "тело больше 4 КБ": 413})
            res.check("…и ни одной строки подписки", rows(), 0)
            r = _push_post(droid, _sub_json(sub))
            res.check("окно приложения на Android — 200, подписка записана", (r.status, json.loads(r.body or "{}")),
                      (200, {"on": True}))
            res.check("строка: сессия телефона, подпись, галочки по умолчанию",
                      _sql(s, "SELECT session_id, label, events FROM push_subs"),
                      [(_sid(droid), "Android · Chrome", push.fresh())])

            page = droid.get("/cont").body
            res.ok("карточка: открытый ключ сервера и «подписан» для скрипта",
                   f"data-key='{public}'" in _card(page) and "data-on='1'" in _card(page), _card(page) or page[:300])
            res.ok("галочки: денег, срока и «нового компьютера» включены; группы SMS нет (пакет не предложен)",
                   all(f"value='{k}' checked>" in page for k in ("invoice", "term", "paid", "device"))
                   and "value='sms_pack'" not in page, _pane(page)[:600])
            res.ok("«Tehnice»: галочки есть и сняты, «SMS nelivrate» нет (пакет не предложен)",
                   all(f"value='{k}'>" in page for k in ("silent", "outdated")) and "value='sms_lost'" not in page,
                   _pane(page)[:600])
            home = pc.get("/cont").body
            res.ok("на ПК та же карточка — «подписки нет» (вариант ставит скрипт телефона)",
                   "data-on='0'" in _card(home), _card(home))
            res.ok("«Telefoane conectate»: у телефона с подпиской «notificări pornite», без — «oprite»",
                   sum(w.endswith("notificări pornite") for w in _whens(home)) == 1
                   and sum(w.endswith("notificări oprite") for w in _whens(home)) == 1, repr(_whens(home)))

            r = droid.post("/cont/telefon/notificari", ev=["invoice"], shown=["invoice", "term", "paid"])
            res.check("галочки сохраняются формой — назад во вкладку словами", r.location,
                      "/cont?msg=push_saved#telefon")
            res.check("⛔ меняются только показанные: срок и оплата выключены, скрытая группа SMS осталась",
                      push.choices_of(_sql(s, "SELECT events FROM push_subs")[0][0]),
                      {"invoice", "cereri", "sms_pack", "sms_name", "device", "access", "license"})
            droid.post("/cont/telefon/notificari", ev=["silent"], shown=["silent", "outdated"])
            res.check("«Tehnice» включается формой; скрытая «SMS nelivrate» и прочие галочки — как были",
                      push.choices_of(_sql(s, "SELECT events FROM push_subs")[0][0]),
                      {"invoice", "cereri", "sms_pack", "sms_name", "device", "access", "license", "silent"})
            res.check("ПК без подписки — «nu sunt pornite», ничего не меняется",
                      pc.post("/cont/telefon/notificari", ev=["term"], shown=["term"]).location,
                      "/cont?msg=push_none#telefon")

            r = _push_post(droid, _sub_json(sub, auto=True))
            res.check("сверка при открытии: та же подписка — 200", (r.status, json.loads(r.body or "{}")),
                      (200, {"on": True}))
            r = droid.post("/cont/telefon/push/sterge")
            res.check("«Oprește pe acest telefon» — подписка стёрта, назад словами",
                      (r.location, rows()), ("/cont?msg=push_off#telefon", 0))
            r = _push_post(droid, _sub_json(sub, auto=True))
            res.check("⛔ сверка после «Oprește» обратно не включает — 404", (r.status, rows()), (404, 0))
            whens = _whens(pc.get("/cont").body)
            res.ok("в списке телефонов — «notificări oprite» у обоих",
                   sum(w.endswith("notificări oprite") for w in whens) == 2, repr(whens))
            r = _push_post(droid, _sub_json(sub))
            res.check("нажатие снова — 200, галочки по умолчанию",
                      (r.status, _sql(s, "SELECT events FROM push_subs")), (200, [(push.fresh(),)]))
            res.check("«Ieșire» на телефоне стирает его подписку", (droid.post("/cont/iesire").status, rows()), (303, 0))
        with Server(env=ENV) as s:
            pc = _enter(s, DIRECTOR)
            _register(s, pc)
            droid = _enter(s, DIRECTOR)
            _mark(droid, ANDROID)
            pane = _pane(droid.get("/cont").body)
            res.ok("без ключа VAPID на сервере: карточка честно «недоступны», ни кнопки, ни галочек",
                   "Notificările nu sunt disponibile deocamdată." in pane and "data-push-on" not in pane
                   and "name='ev'" not in pane, pane[:800])
            key, auth, sub = _phone("https://fcm.googleapis.com/fcm/send/test-no-key")
            r = _push_post(droid, _sub_json(sub))
            res.check("без ключа — подписка 409, строки нет",
                      (r.status, _sql(s, "SELECT count(*) FROM push_subs")[0][0]), (409, 0))
    finally:
        stand.close()


def _wait(cond, seconds: float = 10.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


def suite_after(res: Result) -> None:
    """Проба по кнопке: страница не ждёт службу push (посредник шлёт после ответа), телефон расшифровывает
    пробу; служба отказала — карточка говорит; пять проб в час, шестая — словами; ПК без подписки — словами."""
    stand = Stand()
    private, _ = push.generate()
    try:
        with Server(env={**ENV, "DP_VAPID_PRIVATE": private, "DP_PUSH_STAND": stand.url}) as s:
            pc = _enter(s, DIRECTOR)
            cid = _register(s, pc)
            droid = _enter(s, DIRECTOR)
            _mark(droid, ANDROID)
            key, auth, sub = _phone(stand.url + "/push/droid")
            res.check("исходники нашлись: телефон подписан", _push_post(droid, _sub_json(sub)).status, 200)
            stand.slow = 3.0
            t = time.monotonic()
            r = droid.post("/cont/telefon/test")
            took = time.monotonic() - t
            res.ok("⛔ проба: ответ не ждёт службу push (служба думает 3 с)", r.status == 303 and took < 2.0,
                   f"{r.status} за {took:.1f} с")
            res.check("назад во вкладку словами «a plecat»", r.location, "/cont?msg=push_test#telefon")
            arrived = _wait(lambda: len(stand.seen) >= 1)
            res.ok("…а уведомление уходит после ответа: служба его получила", arrived, s.log()[-1500:])
            if arrived:
                _, path, head, body = stand.seen[0]
                plain, _ = _decrypt(body, key, auth)
                res.check("проба дошла до телефона и расшифрована: слова пробы, переход во вкладку «Telefon»",
                          json.loads(plain), {"web_push": 8030, "notification": {
                              "title": push.TEST_TITLE, "body": push.TEST_BODY,
                              "navigate": push.navigate(cid, "telefon", True), "lang": "ro", "tag": push.TEST}})
                res.check("проба: Urgency high, TTL час, без Topic",
                          (head.get("urgency"), head.get("ttl"), "topic" in head), ("high", str(push.TEST_TTL), False))
            res.ok("строка пробы отмечена отправленной",
                   _wait(lambda: _sql(s, "SELECT sent_at IS NOT NULL FROM push_out")[0][0] == 1, 8))
            stand.slow = 0.0

            stand.status = 400
            droid.post("/cont/telefon/test")
            _wait(lambda: _sql(s, "SELECT count(*) FROM push_out WHERE tries>=?", push.TRIES)[0][0] == 1, 8)
            stand.status = 201
            res.ok("служба отказала пробе — карточка говорит «nu a putut fi trimisă»",
                   "Notificarea nu a putut fi trimisă." in _pane(droid.get("/cont").body))
            codes = [droid.post("/cont/telefon/test").location for _ in range(push.TEST_PER_HOUR - 1)]
            res.check(f"проб в час — {push.TEST_PER_HOUR}; следующая — словами «ați trimis deja»", codes,
                      ["/cont?msg=push_test#telefon"] * (push.TEST_PER_HOUR - 2) + ["/cont?msg=push_test_many#telefon"])
            res.check("ПК без подписки — словами «nu sunt pornite»", pc.post("/cont/telefon/test").location,
                      "/cont?msg=push_none#telefon")
            _wait(lambda: _sql(s, "SELECT count(*) FROM push_out WHERE sent_at IS NULL AND tries<?",
                               push.TRIES)[0][0] == 0)
            res.ok("в журнале сервера ни трейсбека", "Traceback" not in s.log(), s.log()[-1500:])
    finally:
        stand.close()


def _job(s: Server, name: str, env: dict | None = None):
    return subprocess.run([sys.executable, "-m", "app.jobs", name], cwd=str(CLOUD), env=env or s.env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)


def suite_jobs(res: Result) -> None:
    """Задачи cron: ежечасная `cards` досылает очередь, `daily` чистит строки старше 30 дней; без ключа
    задача не падает и не шлёт."""
    stand = Stand()
    private, _ = push.generate()
    try:
        with Server(env={**ENV, "DP_VAPID_PRIVATE": private, "DP_PUSH_STAND": stand.url}) as s:
            pc = _enter(s, DIRECTOR)
            cid = _register(s, pc)
            droid = _enter(s, DIRECTOR)
            _mark(droid, ANDROID)
            key, auth, sub = _phone(stand.url + "/push/droid")
            res.check("исходники нашлись: телефон подписан", _push_post(droid, _sub_json(sub)).status, 200)
            with _base(s.dir / "cloud.db"):
                with cdb.connect(immediate=True) as con:
                    push.queue(con, cid, "device", "d_1", "Calculator nou", "Un calculator nou folosește licența.",
                               "licenta")
            p = _job(s, "cards")
            res.ok("задача по часам досылает очередь: служба получила, строка отмечена, строка в выводе",
                   p.returncode == 0 and len(stand.seen) == 1 and "уведомления: отправлено 1" in p.stdout
                   and _sql(s, "SELECT sent_at IS NOT NULL FROM push_out")[0][0] == 1,
                   p.stdout[-800:] + p.stderr[-800:])
            if stand.seen:
                plain, _ = _decrypt(stand.seen[0][3], key, auth)
                res.check("…и телефон её расшифровал", json.loads(plain)["notification"]["title"], "Calculator nou")
            _sql(s, "UPDATE push_out SET created_at=?", _ago((push.KEEP_DAYS + 1) * 86400))
            p = _job(s, "daily")
            res.ok("ежедневная задача: строка очереди старше 30 дней стёрта — словами в отчёте",
                   "очередь уведомлений: стёрто 1" in p.stdout and _sql(s, "SELECT count(*) FROM push_out")[0][0] == 0,
                   p.stdout[-800:] + p.stderr[-800:])
            with _base(s.dir / "cloud.db"):
                with cdb.connect(immediate=True) as con:
                    push.queue(con, cid, "device", "d_2", "Calculator nou", "Un calculator nou folosește licența.",
                               "licenta")
            p = _job(s, "cards", {k: v for k, v in s.env.items() if k != "DP_VAPID_PRIVATE"})
            res.ok("без ключа задача не падает и ничего не шлёт; строка ждёт",
                   p.returncode == 0 and len(stand.seen) == 1 and "уведомления" not in p.stdout
                   and _sql(s, "SELECT count(*) FROM push_out WHERE sent_at IS NULL")[0][0] == 1,
                   p.stdout[-800:] + p.stderr[-800:])
    finally:
        stand.close()


# ---------- события: где ставится уведомление, тексты, склейка, новые условия, удаление клиники ----------

EV, EV2 = "c_ev", "c_ev2"
SENDER = "ZAMBET"
SENDER_MAX = "ZAMBET DENT"     # имя отправителя бывает до 11 знаков (sms.SENDER_RE): тексты меряются им
DEV_OLD, DEV_NEW = "d_0123456789ab", "d_ba9876543210"


def _at(days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime(cdb.TS)


def _sent_ok(to, subject, body, *files) -> str:
    return "test"


@contextlib.contextmanager
def _sms_on():
    """Модуль SMS на время набора: токен sms.md задан, пакет предложен — как у клиники с Plus."""
    saved = (config.SMSMD_TOKEN, config.SMS_OFFERED)
    config.SMSMD_TOKEN, config.SMS_OFFERED = "t", True
    try:
        yield
    finally:
        config.SMSMD_TOKEN, config.SMS_OFFERED = saved


def _ev_fixture() -> None:
    """Две клиники с подпиской; у первой две записи: у телефона одной все галочки, у телефона другой — ни одной."""
    cdb.init()
    now = cdb.now_iso()
    with cdb.connect(immediate=True) as con:
        for cid, name, mail in ((EV, "Clinica Zâmbet", "dir@zambet.md"), (EV2, ALTA, "alta@zambet.md")):
            con.execute("INSERT INTO clinics(id, name, idno, email, created_at) VALUES(?,?,?,?,?)",
                        (cid, name, "1003600012344" if cid == EV else "", mail, now))
            con.execute("INSERT INTO subscriptions(clinic_id, plan, tier, valid_until, grace_days, updated_at) "
                        "VALUES(?,?,?,?,?,?)", (cid, "standard", "plus", _at(30), 14, now))
        for aid, mail, sub, events in (("a_on", DIRECTOR, "s_on", push.DEFAULT), ("a_off", OTHER_MAIL, "s_off", " ")):
            con.execute("INSERT INTO accounts(id, provider, subject, email, created_at) VALUES(?,?,?,?,?)",
                        (aid, "email", mail, mail, now))
            con.execute("INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES(?,?,?)", (aid, EV, now))
            con.execute("INSERT INTO push_subs(id, account_id, session_id, endpoint, p256dh, auth, events, created_at, "
                        "seen_at) VALUES(?,?,?,?,?,?,?,?,?)",
                        (sub, aid, "x_" + sub, f"https://fcm.googleapis.com/fcm/send/{sub}", "p", "a", events, now, now))


def _waiting(kind: str) -> dict:
    """Неотправленные уведомления вида: подписка → [(заголовок, текст, переход)]."""
    out: dict = {}
    with cdb.connect() as con:
        for r in con.execute("SELECT sub_id, payload FROM push_out WHERE kind=? AND sent_at IS NULL ORDER BY id",
                             (kind,)).fetchall():
            n = json.loads(r["payload"])["notification"]
            out.setdefault(r["sub_id"], []).append((n["title"], n["body"], n["navigate"]))
    return out


def _count(kind: str) -> dict:
    return {k: len(v) for k, v in _waiting(kind).items()}


def _last(kind: str) -> tuple:
    rows = _waiting(kind).get("s_on") or [("", "", "")]
    return rows[-1][:2]


def _sub_row(con, cid: str):
    return next(r for r in con.execute(jobs._SUBS).fetchall() if r["id"] == cid)


def _day_job(cid: str, valid: str, plan: str = "standard", grace: int = 14, later: float = 0) -> None:
    """Подписка в окне письма — и письмо дня собирается тем же `_one`, что у задачи (`later` — дней вперёд)."""
    with cdb.connect(immediate=True) as con:
        con.execute("UPDATE subscriptions SET valid_until=?, plan=?, grace_days=? WHERE clinic_id=?",
                    (valid, plan, grace, cid))
        jobs._one(con, _sub_row(con, cid), datetime.now(timezone.utc) + timedelta(days=later), "test", jobs.Report())


def suite_events(res: Result) -> None:
    """Каждое событие первого набора — в месте, где оно случается, в его транзакции: одно уведомление телефону с
    галочкой, ни одного телефону без неё, повтор события — без второго. Нота, срок, оплата, пакет и год имени SMS,
    остаток SMS, имя одобрено и отклонено, новый компьютер, новый вход, новые условия; «Tehnice» — программа
    молчит (11), вчера не дошли SMS (14), старая версия (15), подробно — suite_tech."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_push_ev_"))
    saved = smsmd.aliases
    try:
        with _wire(), _base(tmp / "cloud.db"), _sms_on():
            _ev_fixture()
            res.check("исходники нашлись: две подписки, у одной все галочки, у другой ни одной",
                      _row("SELECT count(*) FROM push_subs WHERE events=?", push.DEFAULT), (1,))
            one = {"s_on": 1}

            valid = _at(10)
            _day_job(EV, valid)
            res.check("1 нота за 14 дней: одно уведомление телефону с галочкой", _count("invoice"), one)
            res.check("1 нота: текст с датой конца срока", _last("invoice"),
                      push.text("invoice", d=push.day(valid)))
            _day_job(EV, valid)
            res.check("1 нота: та же задача ещё раз (письмо не ушло) — второго уведомления нет", _count("invoice"), one)

            valid = _at(2)
            _day_job(EV, valid)
            res.check("2 срок через 3 дня: одно уведомление", _count("expiring"), one)
            res.check("2 срок через 3 дня: срок и конец льготы", _last("expiring"),
                      push.text("expiring", d=push.day(valid), g=push.day(_at(16))))
            _day_job(EV, _at(2.1), plan="trial")
            res.check("2 пробный — свой заголовок", _last("expiring")[0], push.TEXTS["expiring_trial"][0])
            _day_job(EV, _at(2.2), grace=0)
            res.check("2 льгота 0 — «apoi … regim de citire»", _last("expiring")[1],
                      push.text("expiring_nograce", d=push.day(_at(2.2)))[1])

            # один срок проходит все три окна по дням: ключ различает окно, а не только период
            gone = _at(-1)
            for n, (later, case) in enumerate(((0, "expired"), (12, "last_warning"), (20, "readonly")), 1):
                _day_job(EV, gone, later=later)
                res.check(f"3 {case}: одно уведомление на окно", (_count("expired"), _last("expired")[0]),
                          ({"s_on": n}, push.TEXTS[case][0]))

            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE subscriptions SET valid_until=?, plan='standard', grace_days=14 WHERE clinic_id=?",
                            (_at(40), EV))
                pay = payments.create(con, con.execute("SELECT * FROM clinics WHERE id=?", (EV,)).fetchone(), 1, 520,
                                      "test")
                payments.notify_paid(con, pay, "test")
                payments.notify_paid(con, pay, "test")
            res.check("4 оплата: одно уведомление (и при повторе письма)", _count("paid"), one)
            res.check("4 оплата: новый срок", _last("paid"), push.text("paid", d=push.day(_at(40))))
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE clinics SET revoked_at=? WHERE id=?", (cdb.now_iso(), EV))
                clinic = con.execute("SELECT * FROM clinics WHERE id=?", (EV,)).fetchone()
                payments.notify_paid(con, payments.create(con, clinic, 1, 520, "test"), "test")
                con.execute("UPDATE clinics SET revoked_at=NULL WHERE id=?", (EV,))
            res.check("4 оплата отозванной клиники — срок не продлён, уведомления нет", _count("paid"), one)

            with cdb.connect(immediate=True) as con:
                clinic = con.execute("SELECT * FROM clinics WHERE id=?", (EV,)).fetchone()
                pack = payments.create_pack(con, clinic, 100, 50, "test")
                sms.credit_pack(con, pack, "test")
                payments.notify_paid(con, pack, "test")
            res.check("5 пакет SMS: одно уведомление", _count("sms_pack"), one)
            res.check("5 пакет SMS: штуки и остаток, без суммы", _last("sms_pack"), push.text("sms_pack", u=100, b=100))

            with cdb.connect(immediate=True) as con:
                con.execute("INSERT INTO sms_ledger(clinic_id, delta, reason, at, who) VALUES(?,?,?,?,?)",
                            (EV, -70, "send", cdb.now_iso(), "test"))
            sms.low_letters(send=_sent_ok)
            sms.low_letters(send=_sent_ok)
            res.check("6 SMS кончаются: одно уведомление за пакет", _count("sms_low"), one)
            res.check("6 SMS кончаются: число в заголовке", _last("sms_low"), push.text("sms_low", n=30))

            year = _at(200)
            with cdb.connect(immediate=True) as con:
                sms.ensure(con, EV)
                con.execute("UPDATE sms_accounts SET sender=?, sender_state='submitted', sender_until=? WHERE clinic_id=?",
                            (SENDER, year, EV))
                p = con.execute("INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, "
                                "kind, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                                (EV, 300, "MDL", "transfer", "pending", "DP-EV-NAME", 0, "sms_name", cdb.now_iso()))
                payments.notify_paid(con, con.execute("SELECT * FROM payments WHERE id=?", (p.lastrowid,)).fetchone(),
                                     "test")
            res.check("4·s год имени оплачен, имя ещё ждёт операторов", (_count("sms_name"), _last("sms_name")),
                      (one, push.text("name_paid_wait", s=SENDER)))
            smsmd.aliases = lambda: {SENDER: smsmd.ALIAS_ACTIVE}
            sms.sync_aliases("test", send=_sent_ok)
            res.check("7 имя одобрено (год идёт): уведомление", (_count("sms_name"), _last("sms_name")),
                      ({"s_on": 2}, push.text("name_ok", s=SENDER)))
            smsmd.aliases = lambda: {SENDER: 3}
            sms.sync_aliases("test", send=_sent_ok)
            res.check("7 имя заблокировано у sms.md: уведомление", (_count("sms_name"), _last("sms_name")),
                      ({"s_on": 3}, push.text("name_no", s=SENDER)))
            with cdb.connect(immediate=True) as con:
                con.execute("DELETE FROM push_out WHERE kind='sms_name' AND key LIKE '%:rejected'")
                con.execute("UPDATE sms_accounts SET sender_state='submitted' WHERE clinic_id=?", (EV,))
                sms.sender_step(con, EV, "rejected", "test", "motiv")
            res.check("7 «Отказ»: уведомление", (_count("sms_name"), _last("sms_name")),
                      ({"s_on": 3}, push.text("name_no", s=SENDER)))

            soon = _at(5)
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE sms_accounts SET sender_state='active', sender_live=?, sender_until=?, pilot=1 "
                            "WHERE clinic_id=?", (SENDER, soon, EV))
            sms.year_letters(datetime.now(timezone.utc), send=_sent_ok)
            sms.year_letters(datetime.now(timezone.utc), send=_sent_ok)
            res.check("8 год имени кончается: одно уведомление", (_count("sms_year"), _last("sms_year")),
                      (one, push.text("year_soon", s=SENDER, d=push.day(soon))))

            ident = {"id": DEV_OLD, "version": "2.27.1", "channel": "stable", "os": "Windows 11"}
            with cdb.connect(immediate=True) as con:
                fleet.touch(con, EV, ident)
                fleet.touch(con, EV, ident)
                fleet.touch(con, EV2, dict(ident, id=DEV_NEW))
            res.check("9 новый компьютер: одно уведомление; запросы того же — без; у чужой клиники — не нам",
                      (_count("device"), _last("device")), (one, push.text("device")))
            with cdb.connect(immediate=True) as con:
                fleet.touch(con, EV, dict(ident, id=DEV_NEW))
            res.check("9 компьютер перешёл от другой клиники — «calculator nou» и ей", _count("device"), {"s_on": 2})

            with cdb.connect(immediate=True) as con:
                con.execute("INSERT INTO accounts(id, provider, subject, email, created_at) VALUES(?,?,?,?,?)",
                            ("a_new", "email", "nou@zambet.md", "nou@zambet.md", cdb.now_iso()))
                con.execute("INSERT INTO push_subs(id, account_id, endpoint, p256dh, auth, events, created_at, seen_at) "
                            "VALUES(?,?,?,?,?,?,?,?)", ("s_new", "a_new", "https://fcm.googleapis.com/fcm/send/new",
                                                        "p", "a", push.DEFAULT, cdb.now_iso(), cdb.now_iso()))
                acc = con.execute("SELECT * FROM accounts WHERE id='a_new'").fetchone()
                account.link(con, acc, EV, "test")
                account.link(con, acc, EV, "test")
            res.check("10 новый вход: тем, у кого вход уже был; самому новому — нет; повтор — без второго",
                      (_count("access"), _last("access")), (one, push.text("access")))

            res.ok("12 новые условия: у версии условий названа строка выпуска программы",
                   terms.CURRENT in terms.PROGRAM_AFTER, repr(terms.PROGRAM_AFTER))
            now = datetime.now(timezone.utc)
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE devices SET version=?", (terms.PROGRAM_AFTER[terms.CURRENT],))
            res.check("12 компьютеры клиники на выпуске без новых условий — уведомления нет",
                      (jobs.terms_pass(now), _count("terms")), (0, {}))
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE devices SET version='9.0.0' WHERE id=?", (DEV_OLD,))
                con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id=?", (_at(-30), EV))
            res.check("12 режим чтения — уведомления нет (баннера в программе нет)",
                      (jobs.terms_pass(now), _count("terms")), (0, {}))
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id=?", (_at(30), EV))
                terms.record(con, EV, terms.CURRENT, "Ion", terms.SRC_PROGRAM, "127.0.0.1")
            res.check("12 условия уже приняты — уведомления нет", (jobs.terms_pass(now), _count("terms")), (0, {}))
            with cdb.connect(immediate=True) as con:
                con.execute("DELETE FROM terms_acceptances")
            res.check("12 новые условия: клиника уведомлена (и вошедший в пункте 10), текст с версией",
                      (jobs.terms_pass(now), _count("terms"), _last("terms")),
                      (1, {"s_on": 1, "s_new": 1}, push.text("terms", v=terms.CURRENT)))
            with cdb.connect(immediate=True) as con:
                con.execute("DELETE FROM push_out WHERE kind='terms'")
            res.check("12 раз на версию: и после чистки очереди второго нет",
                      (jobs.terms_pass(now), _count("terms")), (0, {}))

            # «Tehnice» выключены с начала — у этого телефона включены руками
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE push_subs SET events=? WHERE id='s_on'", (push.events_text(push.CHOICE),))
                con.execute("UPDATE devices SET version='2.27.1' WHERE id=?", (DEV_NEW,))
            now = datetime.now(timezone.utc)
            rel = _release("2.28.0", now, 15)
            jobs.tech_pass(now, rel)
            jobs.tech_pass(now, rel)
            res.check("15 компьютер старее выпуска, которому 15 дней: одно уведомление, повтор — без второго",
                      (_count("outdated"), _last("outdated")),
                      (one, push.text("outdated", o="2.27.1", r="2.28.0", z="15 zile")))
            _sms_day(EV, sms.local(now).date() - timedelta(days=1), (sms.UNDELIVERED, sms.FAILED, sms.REJECTED))
            jobs.tech_pass(datetime.now(timezone.utc), None)
            jobs.tech_pass(datetime.now(timezone.utc), None)
            res.check("14 вчера не дошли 3 из 3 SMS: одно уведомление", (_count("sms_lost"), _last("sms_lost")),
                      (one, push.text("sms_lost", n=3, u=3)))
            for dev in (DEV_OLD, DEV_NEW):
                _seen(EV, dev, 4)
            jobs.tech_pass(datetime.now(timezone.utc), None)
            jobs.tech_pass(datetime.now(timezone.utc), None)
            res.check("11 ни один компьютер 4 дня: одно уведомление; SMS клиники шли — «Memento-urile SMS nu pleacă»",
                      (_count("silent"), _last("silent")), (one, push.text("silent_sms", z="4 zile")))
            try:
                with cdb.connect(immediate=True) as con:
                    got = push.event(con, EV, "sms_name", "bad", "name_no", "sms", s="Nume prea lung")
            except ValueError as e:
                got = repr(e)
            res.check("событие с подстановкой не своей формы: уведомления нет, транзакция события живёт", got, 0)
            res.check("ни одного уведомления телефону без галочек",
                      _row("SELECT count(*) FROM push_out WHERE sub_id='s_off'"), (0,))
    finally:
        smsmd.aliases = saved
        _rmtree(tmp)


# ---------- группа «Tehnice»: программа молчит (11), вчера не дошли SMS (14), старая версия (15) ----------

# Ответ GitHub /releases/latest, записанный с живого API; оставлены поля, которые читает облако, и даты выпуска
GITHUB_LATEST = {
    "tag_name": "v2.27.1", "name": "", "draft": False, "prerelease": False,
    "created_at": "2026-11-29T20:06:10Z", "published_at": "2026-11-29T20:06:26Z",
    "html_url": "https://github.com/olegbacalu-maker/dental-booking-bot/releases/tag/v2.27.1",
    "assets": [{"name": "DentPilot-Setup-2.27.1.zip", "state": "uploaded", "size": 28652329,
                "digest": "sha256:89db9f1757d17b63b1e7948de9db572a1281ef69becd05fdb0313d873146015c",
                "created_at": "2026-11-29T20:06:27Z", "updated_at": "2026-11-29T20:06:30Z",
                "browser_download_url": "https://github.com/olegbacalu-maker/dental-booking-bot/releases/download/"
                                        "v2.27.1/DentPilot-Setup-2.27.1.zip"}],
}
TECH_CASES = ("silent", "silent_sms", "sms_lost", "outdated", "outdated_n")
# худшие значения: месяц молчания, сутки SMS клиники, версии с двузначным номером, выпуск, которому год
TECH_WORST = {"z": ("3 zile", "30 de zile", "365 de zile"), "n": ("12", "999"), "u": ("9999",),
              "o": ("2.27.10",), "r": ("2.28.10",)}


def _release(version: str, now: datetime, age: float) -> download.Release:
    return download.Release(f"v{version}", version, f"DentPilot-Setup-{version}.zip",
                            f"https://github.com/x/y/releases/download/v{version}/DentPilot-Setup-{version}.zip",
                            now - timedelta(days=age))


def _seen(cid: str, dev: str, days: float, version: str = "2.27.1") -> None:
    """Компьютер клиники последний раз выходил на связь `days` дней назад."""
    with cdb.connect(immediate=True) as con:
        con.execute("INSERT INTO devices(id, clinic_id, version, channel, os, first_seen_at, last_seen_at) "
                    "VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET clinic_id=excluded.clinic_id, "
                    "version=excluded.version, last_seen_at=excluded.last_seen_at",
                    (dev, cid, version, "stable", "Windows 11", _at(-90), _at(-days)))


def _sms_day(cid: str, d, states, hour: int = 9) -> None:
    """SMS клиники, отправленные в сутки `d` по Кишинёву, — по одной на состояние."""
    with cdb.connect(immediate=True) as con:
        for st in states:
            at = (sms.day_start(d) + timedelta(hours=hour)).strftime(cdb.TS)
            con.execute("INSERT INTO sms_messages(clinic_id, idem, kind, sender, segments, state, sent_at, state_at) "
                        "VALUES(?,?,?,?,?,?,?,?)", (cid, f"t:{os.urandom(6).hex()}", "day_before", "DentPilot", 1, st,
                                                    at, at))


def _tech(rel=None) -> int:
    return jobs.tech_pass(datetime.now(timezone.utc), rel)


class _GitHub:
    """Стенд API GitHub в процессе: отдаёт записанный ответ; кэш download — пустой до и после."""

    def __enter__(self):
        body = json.dumps(GITHUB_LATEST).encode("utf-8")

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = _Quiet(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.saved = (config.RELEASES_API, download._cache)
        config.RELEASES_API = f"http://127.0.0.1:{self.srv.server_address[1]}/releases/latest"
        download._cache = (0.0, None)
        return self

    def __exit__(self, *a):
        config.RELEASES_API, download._cache = self.saved
        self.srv.shutdown()
        self.srv.server_close()


def suite_tech(res: Result) -> None:
    """Группа «Tehnice»: галочки выключены с начала; № 11 — по самому свежему компьютеру, 3–30 дней, раз на эпизод;
    № 14 — вчера по Кишинёву, не меньше 3 штук и 10 %; № 15 — 14+ дней с выпуска, молчащие компьютеры не в счёт;
    отозванной, архивной и в режиме чтения — нет. Дата выпуска — `published_at` записанного ответа GitHub."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_push_tech_"))
    try:
        group = next((g for g in push.CHOICES if g.title == "Tehnice"), None)
        res.check("исходники нашлись: группа «Tehnice» — три галочки событий 11, 14, 15",
                  [c.events for c in group.choices] if group else None, [("silent",), ("sms_lost",), ("outdated",)])
        res.check("галочки «Tehnice» выключены с начала: ни у новой подписки, ни у старой их нет",
                  [c.key for c in group.choices if c.on or f" {c.key} " in push.DEFAULT], [])
        res.check("«SMS nelivrate» видна, только где пакет SMS предложен; у группы есть подпись",
                  ([c.key for c in group.choices if c.sms], bool(group.hint)), (["sms_lost"], True))
        res.ok("подпись «Programul nu se conectează» называет порог флота fleet.CLINIC_SILENT_DAYS",
               push.CHOICE["silent"].hint.endswith(f"de {push.days(fleet.CLINIC_SILENT_DAYS)}"),
               push.CHOICE["silent"].hint)
        long = []
        for case in TECH_CASES:
            keys = sorted(push.slots(case))
            for combo in itertools.product(*(TECH_WORST[k] for k in keys)):
                t, b = push.text(case, **dict(zip(keys, combo)))
                if len(t) > 30 or len(b) > 94 or re.search("[şţŞŢ]", t + b):
                    long.append((case, len(t), len(b), b))
        card = {sms_on: views._pwa_notif({"key": "k", "on": True, "sms": sms_on, "events": push.choices_of(push.DEFAULT),
                                          "test": None}, "") for sms_on in (False, True)}
        shown = {sms_on: [k for k in ("silent", "sms_lost", "outdated") if f"value='{k}'" in html]
                 for sms_on, html in card.items()}
        res.check("карточка «Notificări»: «SMS nelivrate» в «Tehnice» — только с пакетом SMS, без пакета её нет",
                  shown, {False: ["silent", "outdated"], True: ["silent", "sms_lost", "outdated"]})
        under = re.compile(r"<div class='gh'>Tehnice<span class='when'[^>]*>" + re.escape(group.hint) + "</span></div>")
        res.check("карточка «Notificări»: у «Tehnice» подпись под заголовком, галочки сняты",
                  (all(f"value='{k}' checked" not in html for html in card.values() for k in shown[True]),
                   all(under.search(html) is not None for html in card.values())), (True, True))
        res.check("исходники нашлись: пять текстов «Tehnice»", [c for c in TECH_CASES if c not in push.TEXTS], [])
        res.check("тексты «Tehnice» на худших значениях: заголовок ≤ 30, текст ≤ 94, ș и ț с запятой", long, [])
        res.check("число дней по-румынски: 3, 14, 19 — без «de»; 20, 44, 100, 120 — с «de»; 101, 119 — без",
                  [push.days(n) for n in (3, 14, 19, 20, 44, 100, 101, 119, 120)],
                  ["3 zile", "14 zile", "19 zile", "20 de zile", "44 de zile", "100 de zile", "101 zile", "119 zile",
                   "120 de zile"])

        res.check("published_at записанного ответа GitHub — момент выпуска в UTC",
                  download.published(GITHUB_LATEST), datetime(2026, 11, 29, 20, 6, 26, tzinfo=timezone.utc))
        res.check("published_at нет, пусто или не своей формы — None (№ 15 тогда молчит)",
                  [download.published(d) for d in ({}, {"published_at": None}, {"published_at": "29.11.2026"},
                                                   {"published_at": 1764446786})], [None] * 4)
        with _GitHub():
            rel = download.latest()
        res.check("download.latest() со стенда: версия и дата выпуска из записанного ответа",
                  (rel.version, rel.published) if rel else None,
                  ("2.27.1", datetime(2026, 11, 29, 20, 6, 26, tzinfo=timezone.utc)))

        with _wire(), _base(tmp / "cloud.db"):
            _ev_fixture()
            with cdb.connect(immediate=True) as con:
                con.execute("UPDATE push_subs SET events=? WHERE id='s_on'", (push.events_text(push.CHOICE),))
                con.execute("INSERT INTO accounts(id, provider, subject, email, created_at) VALUES(?,?,?,?,?)",
                            ("a_def", "email", "def@zambet.md", "def@zambet.md", cdb.now_iso()))
                con.execute("INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES(?,?,?)",
                            ("a_def", EV, cdb.now_iso()))
                con.execute("INSERT INTO push_subs(id, account_id, session_id, endpoint, p256dh, auth, events, "
                            "created_at, seen_at) VALUES(?,?,?,?,?,?,?,?,?)",
                            ("s_def", "a_def", "x_def", "https://fcm.googleapis.com/fcm/send/def", "p", "a",
                             push.DEFAULT, cdb.now_iso(), cdb.now_iso()))
            one = {"s_on": 1}

            # № 11
            _seen(EV, DEV_OLD, 10)
            _seen(EV, DEV_NEW, 1)
            _tech()
            res.check("11 старый компьютер молчит 10 дней, другой выходил вчера — клиника не молчит (по самому свежему)",
                      _count("silent"), {})
            _seen(EV, DEV_NEW, 2)
            _tech()
            res.check("11 два дня (выходные) — ещё нет", _count("silent"), {})
            _seen(EV, DEV_NEW, 3)
            _tech()
            _tech()
            res.check("11 три дня: одно уведомление телефону с галочкой; подписке по умолчанию и без галочек — нет; "
                      "повтор — без второго", (_count("silent"), _last("silent")),
                      (one, push.text("silent", z="3 zile")))
            _seen(EV, DEV_NEW, 31)
            _seen(EV, DEV_OLD, 40)
            _tech()
            res.check("11 молчит дольше 30 дней — не шлём", _count("silent"), one)
            with _sms_on(), cdb.connect(immediate=True) as con:
                sms.ensure(con, EV)
                con.execute("UPDATE sms_accounts SET sender_live=?, sender_until=? WHERE clinic_id=?",
                            (SENDER, _at(100), EV))
            _sms_day(EV, sms.local(datetime.now(timezone.utc)).date() - timedelta(days=12), (sms.DELIVERED,))
            _seen(EV, DEV_NEW, 5)
            with _sms_on():
                _tech()
            res.check("11 новый эпизод, модуль SMS открыт и SMS шли — второе уведомление, про напоминания",
                      (_count("silent"), _last("silent")), ({"s_on": 2}, push.text("silent_sms", z="5 zile")))

            # № 14 — сутки «вчера» по Кишинёву
            now = datetime.now(timezone.utc)
            yday = sms.local(now).date() - timedelta(days=1)
            _sms_day(EV, yday, (sms.UNDELIVERED, sms.FAILED) + (sms.DELIVERED,) * 8)
            _sms_day(EV, yday + timedelta(days=1), (sms.UNDELIVERED,) * 5, hour=0)
            _sms_day(EV, yday - timedelta(days=1), (sms.UNDELIVERED,) * 5, hour=23)
            _tech()
            res.check("14 вчера 2 из 10 — меньше 3 штук, нет (сегодняшние и позавчерашние не в счёт)",
                      _count("sms_lost"), {})
            _sms_day(EV, yday, (sms.REFUSED,) + (sms.DELIVERED,) * 29 + (sms.RETRY, sms.SENT))
            _tech()
            res.check("14 вчера 3 из 42 (7,1 %) — меньше 10 %, нет", _count("sms_lost"), {})
            with cdb.connect(immediate=True) as con:
                con.execute("DELETE FROM sms_messages WHERE id IN (SELECT id FROM sms_messages WHERE clinic_id=? "
                            "AND state=? AND sent_at>=? AND sent_at<? LIMIT 12)",
                            (EV, sms.DELIVERED, sms.day_start(yday).strftime(cdb.TS),
                             sms.day_start(yday + timedelta(days=1)).strftime(cdb.TS)))
            _tech()
            _tech()
            res.check("14 вчера 3 из 30 (10 %) — одно уведомление; «не сейчас» и «в пути» — не «не дошли»",
                      (_count("sms_lost"), _last("sms_lost")), (one, push.text("sms_lost", n=3, u=30)))

            # № 15
            for dev, ver, days in ((DEV_OLD, "2.25.2", 1), (DEV_NEW, "2.27.1", 1)):
                _seen(EV, dev, days, ver)
            _tech(_release("2.27.1", datetime.now(timezone.utc), 13.5))
            res.check("15: 13 дней с выпуска — ещё нет", _count("outdated"), {})
            _tech(None)
            _tech(download.Release("v2.27.1", "2.27.1", "DentPilot-Setup-2.27.1.zip", "https://x", None))
            res.check("15 выпуска нет или GitHub не назвал дату — нет", _count("outdated"), {})
            _tech(_release("2.27.1", datetime.now(timezone.utc), 14))
            _tech(_release("2.27.1", datetime.now(timezone.utc), 14))
            res.check("15: 14 дней с выпуска, один компьютер старее: одно уведомление, повтор — без второго",
                      (_count("outdated"), _last("outdated")),
                      (one, push.text("outdated", o="2.25.2", r="2.27.1", z="14 zile")))
            _seen(EV, DEV_NEW, 3.5, "2.27.1")
            _tech(_release("2.28.0", datetime.now(timezone.utc), 20))
            res.check("15 новый выпуск: молчащий компьютер не в счёт — один старый, «20 de zile»",
                      (_count("outdated"), _last("outdated")),
                      ({"s_on": 2}, push.text("outdated", o="2.25.2", r="2.28.0", z="20 de zile")))
            _seen(EV, DEV_NEW, 1, "2.27.1")
            _tech(_release("2.28.1", datetime.now(timezone.utc), 15))
            res.check("15 два компьютера старее — одно уведомление с числом",
                      (_count("outdated"), _last("outdated")),
                      ({"s_on": 3}, push.text("outdated_n", n=2, r="2.28.1", z="15 zile")))

            # кому не слать: режим чтения, отзыв, архив
            def fire() -> int:
                """Все три тревоги клиники EV на чистой очереди: 14 и 15 при свежих компьютерах, 11 — когда замолчали."""
                with cdb.connect(immediate=True) as con:
                    con.execute("DELETE FROM push_out WHERE kind IN ('silent', 'sms_lost', 'outdated')")
                _sms_day(EV, sms.local(datetime.now(timezone.utc)).date() - timedelta(days=1), (sms.UNDELIVERED,) * 3)
                for dev in (DEV_OLD, DEV_NEW):
                    _seen(EV, dev, 1, "2.25.2")
                n = _tech(_release("2.29.0", datetime.now(timezone.utc), 30))
                for dev in (DEV_OLD, DEV_NEW):
                    _seen(EV, dev, 4, "2.25.2")
                return n + _tech()

            def clinic(sql: str, *args) -> None:
                with cdb.connect(immediate=True) as con:
                    con.execute(sql, args)

            clinic("UPDATE subscriptions SET valid_until=? WHERE clinic_id=?", _at(-30), EV)
            gone = {"режим чтения": fire()}
            clinic("UPDATE subscriptions SET valid_until=? WHERE clinic_id=?", _at(30), EV)
            clinic("UPDATE clinics SET revoked_at=? WHERE id=?", cdb.now_iso(), EV)
            gone["отозвана"] = fire()
            clinic("UPDATE clinics SET revoked_at=NULL, archived_at=? WHERE id=?", cdb.now_iso(), EV)
            gone["архив"] = fire()
            clinic("UPDATE clinics SET archived_at=NULL WHERE id=?", EV)
            res.check("режим чтения, отозванная, архивная — ни одного технического уведомления",
                      gone, {"режим чтения": 0, "отозвана": 0, "архив": 0})
            res.check("контроль: та же клиника с идущей лицензией — все три",
                      (fire(), [_count(k) for k in ("silent", "sms_lost", "outdated")]), (3, [one] * 3))
            res.check("ни одного технического уведомления телефону без галочек и подписке по умолчанию",
                      _row("SELECT count(*) FROM push_out WHERE sub_id IN ('s_off', 's_def')"), (0,))
    finally:
        _rmtree(tmp)


def suite_merge(res: Result) -> None:
    """Одно событие у нескольких клиник записи за один проход — одно уведомление с числом клиник: нота дня, общая
    нота, новые условия. Ключи строк клиник запомнены: повтор ничего не добавляет."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_push_mg_"))
    try:
        with _wire(), _base(tmp / "cloud.db"):
            _ev_fixture()
            with cdb.connect(immediate=True) as con:
                con.execute("INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES('a_on', ?, ?)",
                            (EV2, cdb.now_iso()))
            res.check("исходники нашлись: у записи две клиники", _row("SELECT count(*) FROM account_clinics "
                                                                      "WHERE account_id='a_on'"), (2,))
            valid = _at(10)
            for cid in (EV, EV2):
                _day_job(cid, valid)
            got = _waiting("invoice").get("s_on", [])
            res.check("нота у двух клиник за проход — одно уведомление «2 clinici», переход без ?c=",
                      got, [(*push.text("invoice_n", n=2), push.navigate("", "plati", False))])
            res.check("строка второй клиники отмечена склеенной, не уходит",
                      _row("SELECT count(*) FROM push_out WHERE kind='invoice' AND result LIKE 'merged %' "
                           "AND sent_at IS NOT NULL"), (1,))
            for cid in (EV, EV2):
                _day_job(cid, valid)
            res.check("повтор задачи — ни строки, ни нового числа", (_count("invoice"), len(_waiting("invoice")["s_on"]),
                      _row("SELECT count(*) FROM push_out WHERE kind='invoice'")), ({"s_on": 1}, 1, (2,)))

            with cdb.connect(immediate=True) as con:
                for cid in (EV, EV2):
                    con.execute("UPDATE subscriptions SET valid_until=? WHERE clinic_id=?", (_at(40), cid))
                p = con.execute("INSERT INTO payments(clinic_id, amount, currency, method, status, reference, months, "
                                "kind, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                                (EV, 1040, "MDL", "transfer", "pending", "DP-EV-COM", 0, "cabinet", cdb.now_iso()))
                for cid in (EV, EV2):
                    con.execute("INSERT INTO payment_lines(payment_id, clinic_id, tier, months, amount) "
                                "VALUES(?,?,?,?,?)", (p.lastrowid, cid, "plus", 1, 520))
                payments.notify_paid(con, con.execute("SELECT * FROM payments WHERE id=?", (p.lastrowid,)).fetchone(),
                                     "test")
            res.check("общая нота — одно «pentru 2 clinici»", [w[:2] for w in _waiting("paid").get("s_on", [])],
                      [push.text("paid_n", n=2)])

            with cdb.connect(immediate=True) as con:
                for cid, dev in ((EV, DEV_OLD), (EV2, DEV_NEW)):
                    fleet.touch(con, cid, {"id": dev, "version": "9.0.0", "channel": "stable", "os": "Windows 11"})
            jobs.terms_pass(datetime.now(timezone.utc))
            res.check("новые условия у двух клиник — одно «fiecărei clinici (2)»",
                      [w[:2] for w in _waiting("terms").get("s_on", [])], [push.text("terms_n", v=terms.CURRENT, n=2)])
    finally:
        _rmtree(tmp)


# что видно на экране блокировки: даты, числа, имя отправителя SMS, версия условий — и ничего денежного
_MONEY = re.compile(r"MDL|lei|€|\$|\bsum[aă]\b|\d+[.,]\d{2}\b(?!\.\d{4})", re.I)
_TIME = re.compile(r"\b\d{1,2}:\d{2}\b")


def _calls(fn_names: tuple[str, ...]) -> list[tuple[str, int, list]]:
    """Вызовы `push.<имя>` во всём app/ кроме push.py: (файл, строка, аргументы)."""
    out = []
    for f in sorted((CLOUD / "app").glob("*.py")):
        if f.name == "push.py":
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in fn_names
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "push"):
                out.append((f.name, node.lineno, node.args))
    return out


def suite_texts(res: Result) -> None:
    """Тексты уведомлений: у каждого случая — форма Declarative Web Push в пределе PAYLOAD_MAX и с переходом в кабинет
    нашего адреса; без сумм, времени, почты и чего-либо сверх белого списка подстановок; событие app/ пишет только
    случаем из TEXTS."""
    sample = {"d": "17.12.2026", "g": "31.12.2026", "v": terms.CURRENT, "n": "3", "u": "500", "b": "612", "s": SENDER_MAX,
              "z": "14 zile", "o": "2.25.2", "r": "2.27.1"}
    long_name = "Clinica Stomatologică Dentară Zâmbet Centru Botanica Sud Nr. 2"
    bad = []
    for case in push.TEXTS:
        title, body = push.text(case, **{k: sample[k] for k in push.slots(case)})
        for lead in (False, True):
            data = push.payload(title, push._lead(long_name, body) if lead else body,
                                push.navigate("c_x", "plati", lead), "invoice.c_x")
            note = json.loads(data)
            n = note.get("notification", {})
            if (set(note) != {"web_push", "notification"} or note["web_push"] != 8030
                    or set(n) != {"title", "body", "navigate", "lang", "tag"}
                    or not n["navigate"].startswith(config.BASE_URL.rstrip("/") + "/cont")
                    or len(data.encode("utf-8")) > push.PAYLOAD_MAX):
                bad.append((case, lead, sorted(note), sorted(n)))
    res.check(f"исходники нашлись: {len(push.TEXTS)} случаев — форма DWP, без mutable и app_badge, ≤ PAYLOAD_MAX",
              (len(push.TEXTS) >= 29, bad), (True, []))
    over = []
    for case in push.TEXTS:
        title, body = push.text(case, **{k: sample[k] for k in push.slots(case)})
        if len(title) > 30 or len(body) > 94 or re.search("[şţŞŢ]", title + body):
            over.append((case, len(title), len(body)))
    res.check("мерка — самое длинное имя, что пропускает sms.SENDER_RE",
              (bool(sms.SENDER_RE.match(SENDER_MAX)), bool(sms.SENDER_RE.match(SENDER_MAX + "X"))), (True, False))
    res.check(f"заголовок ≤ 30, текст ≤ 94 при имени отправителя в {len(SENDER_MAX)} знаков; ș и ț с запятой",
              over, [])
    money = [c for c, (t, b) in push.TEXTS.items() if _MONEY.search(t + " " + b) or _TIME.search(t + " " + b)]
    res.check("в текстах нет сумм, валюты и времени", money, [])
    slots = sorted({s for c in push.TEXTS for s in push.slots(c)} - set(push.FIELDS))
    res.check("каждая подстановка текстов — из белого списка FIELDS", slots, [])
    refused = []
    for case, values in (("paid", {"d": "520 MDL"}), ("sms_pack", {"u": "100", "b": "Ion Rusu"}),
                         ("name_ok", {"s": "dir@zambet.md"}), ("access", {"d": "17.12.2026"}),
                         ("invoice", {}), ("terms", {"v": "03.12.2026 Ion"}), ("silent", {"z": "3 zile, Ion"}),
                         ("outdated", {"o": "2.25.2 Ion", "r": "2.27.1", "z": "14 zile"})):
        try:
            push.text(case, **values)
        except ValueError:
            refused.append(case)
    res.check("подстановка не своей формы, лишняя или недостающая — ValueError",
              refused, ["paid", "sms_pack", "name_ok", "access", "invoice", "terms", "silent", "outdated"])
    events = _calls(("event",))
    res.ok("исходники нашлись: события в app/ зовут push.event", len(events) >= 15, repr(len(events)))
    named = [(f, ln, a[4].value) for f, ln, a in events if len(a) > 4 and isinstance(a[4], ast.Constant)]
    res.check("…случаем из TEXTS", [x for x in named if x[2] not in push.TEXTS], [])
    res.check("в app/ никто не зовёт push.queue мимо текстов (только push.event)",
              [(f, ln) for f, ln, _ in _calls(("queue",))], [])
    tabs = [(f, ln, a[5].value) for f, ln, a in events if len(a) > 5 and isinstance(a[5], ast.Constant)]
    res.check("вкладки событий — из push.TABS", [x for x in tabs if x[2] not in push.TABS], [])


def suite_orphans(res: Result) -> None:
    """Удаление клиники навсегда (archive.delete): подписки телефонов записей, у которых клиник не осталось, стёрты
    в той же транзакции — не следующим проходом; запись с другой клиникой свои подписки сохраняет; отметка
    «уведомили о версии условий» уходит вместе с клиникой."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_push_del_"))
    try:
        with _wire(), _base(tmp / "cloud.db"):
            _ev_fixture()
            with cdb.connect(immediate=True) as con:
                con.execute("INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES('a_on', ?, ?)",
                            (EV2, cdb.now_iso()))
                con.execute("INSERT INTO reminders(subscription_id, kind, period, sent_at) VALUES(?,?,?,?)",
                            (push.MARK + EV, "terms", terms.CURRENT, cdb.now_iso()))
                con.execute("UPDATE clinics SET archived_at=? WHERE id=?", (cdb.now_iso(), EV))
                clinic = con.execute("SELECT * FROM clinics WHERE id=?", (EV,)).fetchone()
                code = archive.delete(con, clinic, "test", archive.CONFIRM_WORD, "test")
                inside = (con.execute("SELECT count(*) FROM push_subs WHERE id='s_off'").fetchone()[0],
                          con.execute("SELECT count(*) FROM push_subs WHERE id='s_on'").fetchone()[0])
            res.check("исходники нашлись: клиника удалена", (code, _row("SELECT count(*) FROM clinics WHERE id=?", EV)),
                      (archive.DELETED, (0,)))
            res.check("⛔ в транзакции удаления: подписки записи без клиник стёрты, записи с другой клиникой — целы",
                      inside, (0, 1))
            res.check("отметка уведомления о версии условий ушла с клиникой",
                      _row("SELECT count(*) FROM reminders WHERE subscription_id=?", push.MARK + EV), (0,))
    finally:
        _rmtree(tmp)


def _revoke_msg(r) -> str:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.location).query)).get("msg", "")


def suite_admin_events(res: Result) -> None:
    """13 — отзыв и возврат лицензии из админки: уведомление только галочкой формы (у обеих по умолчанию снята).
    Карточка «Cine are acces la cont»: чья почта входит, как и с какого дня; у входа кнопкой программы её нет."""
    with Server(env=ENV) as s:
        pc = _enter(s, DIRECTOR)
        cid = _register(s, pc)
        other = _enter(s, OTHER_MAIL)
        _sql(s, "INSERT INTO account_clinics(account_id, clinic_id, added_at) VALUES(?,?,?)",
             _aid(s, OTHER_MAIL), cid, "2026-11-12T08:00:00Z")
        now = cdb.now_iso()
        _sql(s, "INSERT INTO push_subs(id, account_id, endpoint, p256dh, auth, events, created_at, seen_at) "
                "VALUES(?,?,?,?,?,?,?,?)", "s_dir", _aid(s, DIRECTOR), "https://fcm.googleapis.com/fcm/send/dir",
             "p", "a", push.DEFAULT, now, now)
        res.check("исходники нашлись: у клиники выдан файл, у директора подписка",
                  (_sql(s, "SELECT count(*) FROM issues WHERE clinic_id=?", cid)[0][0] > 0,
                   _sql(s, "SELECT count(*) FROM push_subs")[0][0]), (True, 1))

        def waiting() -> list:
            return [json.loads(r[0])["notification"]["title"]
                    for r in _sql(s, "SELECT payload FROM push_out WHERE kind='revoke' ORDER BY id")]

        admin = Client(s.url).login()
        form = admin.get(f"/admin/clinics/{cid}").body
        res.ok("форма отзыва: галочка письма и уведомления, по умолчанию снята",
               re.search(r"<input type='checkbox' name='send' value='1'> написать клинике письмо на [^<]*"
                         r"и уведомление на её телефоны</label>", form) is not None, form[form.find("/revoke"):][:900])
        reason = {"reason": "IDNO fals", "confirm": "ОТОЗВАТЬ"}
        res.check("отзыв без галочки — без уведомления",
                  (_revoke_msg(admin.post(f"/admin/clinics/{cid}/revoke", **reason)), waiting()), ("revoked", []))
        page = admin.get(f"/admin/clinics/{cid}").body
        back = page[page.find(f"/admin/clinics/{cid}/restore"):][:1200]
        res.ok("форма «Вернуть»: своя галочка уведомления, по умолчанию снята",
               "<input type='checkbox' name='send' value='1'> уведомление на телефоны клиники" in back
               and "checked" not in back, back)
        res.check("возврат без галочки — без уведомления",
                  (_revoke_msg(admin.post(f"/admin/clinics/{cid}/restore", reason="x")), waiting()), ("restored", []))
        _sql(s, "UPDATE push_out SET sent_at=? WHERE kind<>'revoke'", now)
        res.check("отзыв с галочкой — письмо и уведомление «retrasă»",
                  (_revoke_msg(admin.post(f"/admin/clinics/{cid}/revoke", send="1", **reason)), waiting()),
                  ("revoked_mailed", [push.TEXTS["revoked"][0]]))
        res.check("возврат с галочкой — уведомление «restabilită»",
                  (_revoke_msg(admin.post(f"/admin/clinics/{cid}/restore", reason="x", send="1")), waiting()),
                  ("restored", [push.TEXTS["revoked"][0], push.TEXTS["restored"][0]]))

        pane = re.search(r"data-pane='licenta'>(.*?)</section>", pc.get("/cont").body, re.S)
        lic = pane.group(1) if pane else ""
        card = lic[lic.find("Cine are acces la cont"):] if "Cine are acces la cont" in lic else ""
        since = _sql(s, "SELECT added_at FROM account_clinics WHERE account_id=?", _aid(s, DIRECTOR))[0][0]
        rows = re.findall(r"<div class='nm'>([^<\s]+)\s*(?:<span[^>]*>[^<]*</span>\s*)*</div><div class='when'>([^<]+)</div>",
                          card)
        res.check("карточка во вкладке «Licență și program»: почты, как входят и с какого дня — старший вход первым",
                  rows, [(OTHER_MAIL, "cod pe e-mail · din 12.11.2026"),
                         ("director@zambet.md", f"cod pe e-mail · din {push.day(since)}")])
        res.ok("карточка: убрать — кнопкой «Scoate» (кого можно — test_cont_access), «scrieți-ne» больше нет",
               views.PWA_T["access_foot"] in card and "scrieți-ne" not in card
               and f"/cont/acces/{_aid(s, OTHER_MAIL)}/scoate" in card, card[:600])
        res.ok("второй вход видит ту же карточку", "Cine are acces la cont" in other.get(f"/cont?c={cid}").body)
        prog = Client(s.url)
        _r, url = _link(prog, _token_of(s, cid))
        _open(prog, url)
        page = prog.get("/cont")
        res.ok("вход кнопкой программы: кабинет открыт, карточки нет",
               page.status == 200 and "data-pane='licenta'" in page.body and "Cine are acces la cont" not in page.body,
               f"{page.status} {page.body[:200]}")


def _rmtree(path: pathlib.Path) -> None:
    for _ in range(10):
        try:
            shutil.rmtree(path)
            return
        except OSError:
            time.sleep(0.3)


# Скрипт карточки «Notificări» (views._PUSH_JS) исполняется в node: подставные document, navigator, Notification,
# fetch и location; состояние карточки — класс push-… на <html>, действия — журнал
_CLIENT_RUN = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const KEY = process.argv[3];
const tick = () => new Promise((ok) => setTimeout(ok, 15));

function list(init) {
  const a = init.slice();
  a.contains = (k) => a.includes(k);
  a.add = (k) => { if (!a.includes(k)) a.push(k); };
  a.remove = (k) => { const i = a.indexOf(k); if (i >= 0) a.splice(i, 1); };
  return a;
}

function el(tag, attrs, log) {
  return {tag: tag, attrs: attrs, ev: {}, disabled: false,
          addEventListener(t, f) { this.ev[t] = f; },
          getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
          hasAttribute(k) { return k in this.attrs; },
          submit() { log.push("submit " + this.attrs.action); }};
}

function match(e, sel) {
  return sel.split(",").some((one) => {
    const m = /^(\w*)\[([\w-]+)(?:='([^']*)')?\]$/.exec(one.trim());
    if (!m) throw new Error("селектор " + one);
    return (!m[1] || e.tag === m[1]) && e.hasAttribute(m[2]) && (m[3] === undefined || e.getAttribute(m[2]) === m[3]);
  });
}

async function run(sc) {
  const log = [];
  const timers = [];
  const keyBytes = Buffer.from(sc.subKey || KEY, "base64url");
  let browser = null;
  const mk = (bytes, endpoint) => ({endpoint: endpoint, options: {applicationServerKey: new Uint8Array(bytes).buffer},
    toJSON() { return {endpoint: this.endpoint, keys: {p256dh: "P", auth: "A"}}; },
    unsubscribe() { log.push("unsubscribe"); browser = null; return Promise.resolve(true); }});
  if (sc.sub) browser = mk(keyBytes, "https://fcm.googleapis.com/fcm/send/old");
  const reg = {pushManager: {
    getSubscription: () => Promise.resolve(browser),
    subscribe: (o) => {
      log.push("subscribe " + (o.userVisibleOnly === true) + " " + Buffer.from(o.applicationServerKey).toString("base64url"));
      browser = mk(o.applicationServerKey, "https://fcm.googleapis.com/fcm/send/new");
      return Promise.resolve(browser);
    }}};
  const navigator = sc.sw === false ? {} : {serviceWorker: {
    register: () => Promise.resolve(reg), ready: Promise.resolve(reg),
    getRegistration: () => (sc.hang ? new Promise(() => {}) : Promise.resolve(reg))}};
  const Notification = {permission: sc.perm || "default", requestPermission: () => {
    log.push("ask");
    Notification.permission = sc.answer || "granted";
    return Promise.resolve(Notification.permission);
  }};
  const window = {};
  if (sc.pm !== false) window.PushManager = function () {};
  if (sc.pm !== false) window.Notification = Notification;
  const fetch = (u, o) => {
    const b = JSON.parse(o.body);
    log.push("fetch " + u + " auto=" + b.auto + " " + b.endpoint + " " + o.credentials);
    const status = sc.reply || 200;
    return Promise.resolve({ok: status === 200, status: status});
  };
  const location = {pathname: "/cont", search: "", reload() { log.push("reload"); }};
  Object.defineProperty(location, "href", {set(v) { log.push("go " + v); }, get() { return "x"; }});
  const all = [el("form", {action: "/cont/iesire"}, log),
               el("form", {action: "/cont/telefon/push/sterge", "data-push-stop": ""}, log),
               el("button", {"data-push-on": ""}, log)];
  const card = el("div", {"data-key": KEY, "data-on": sc.on ? "1" : "0", "data-back": "/cont?msg="}, log);
  const document = {documentElement: {classList: list(sc.classes)},
                    getElementById: (id) => (id === "dp-push" && sc.card !== false ? card : null),
                    querySelectorAll: (sel) => all.filter((e) => match(e, sel))};
  let error = "";
  try {
    new Function("document", "navigator", "window", "Notification", "fetch", "location", "setTimeout", src)(
      document, navigator, window, Notification, fetch, location, (f) => timers.push(f));
  } catch (err) { error = String(err); }
  for (let i = 0; i < 4; i++) await tick();
  const ev = {preventDefault() { log.push("prevent"); }};
  // форма без обработчика уходит сама, как в браузере, — мимо отписки
  const send = (f) => (f.ev.submit ? f.ev.submit(ev) : log.push("submit " + f.attrs.action));
  if (sc.act === "logout") send(all[0]);
  if (sc.act === "stop") send(all[1]);
  if (sc.act === "click" && all[2].ev.click) all[2].ev.click();
  for (let i = 0; i < 4; i++) await tick();
  if (sc.timers) { timers.forEach((f) => f()); timers.forEach((f) => f()); }
  return {error: error, state: document.documentElement.classList.filter((k) => k.startsWith("push-")),
          log: log, off: typeof window.dpPushOff};
}

const PHONE = ["js-pwa", "pwa-phone"], APP = ["js-pwa", "pwa-phone", "pwa-app"];
const IOS = ["js-pwa", "pwa-phone", "pwa-app", "pwa-ios"];
const OTHER = "BDd3_hVL9fZi9Ybo2UUzA284WG5FZR30_95YeZJsiApwXKpNcF1rRPF3foIiBHXRdJI2Qhumhf6_LFTeZaNndIo";
(async () => {
  const out = {
    pc: await run({classes: ["js-pwa"]}),
    tab: await run({classes: PHONE}),
    iostab: await run({classes: PHONE.concat(["pwa-ios"])}),
    none: await run({classes: APP, pm: false}),
    old: await run({classes: IOS, pm: false}),
    denied: await run({classes: APP, perm: "denied"}),
    synced: await run({classes: APP, on: true, sub: true, perm: "granted"}),
    unknown: await run({classes: APP, on: false, sub: true, perm: "granted", reply: 404}),
    rekey: await run({classes: APP, on: true, sub: true, subKey: OTHER, perm: "granted"}),
    lostIos: await run({classes: IOS, on: true, perm: "granted"}),
    lostDroid: await run({classes: APP, on: true, perm: "granted"}),
    click: await run({classes: APP, act: "click"}),
    clickNo: await run({classes: APP, act: "click", answer: "denied"}),
    logout: await run({classes: APP, on: true, sub: true, perm: "granted", act: "logout"}),
    stop: await run({classes: APP, on: true, sub: true, perm: "granted", act: "stop"}),
    hang: await run({classes: APP, on: true, sub: true, perm: "granted", act: "logout", hang: true, timers: true}),
    pcLogout: await run({classes: ["js-pwa"], act: "logout", sw: false, card: false}),
  };
  console.log(JSON.stringify(out));
})();
"""


def suite_client(res: Result) -> None:
    """Скрипт карточки в node: вариант карточки по телефону, разрешению и подписке; кнопка подписывает ключом
    сервера; сверка шлёт `auto`; «Ieșire» и «Oprește» сперва снимают подписку браузера, потом отправляют форму
    (и через 2 с, если браузер молчит); на «Fără internet» — строка про закрытое приложение."""
    import shutil
    from app import views
    res.check("«Fără internet»: строка про уведомления при закрытом приложении",
              "Notificările vin și când aplicația este închisă." in views.offline_page(), True)
    node = shutil.which("node")
    res.ok("node есть — скрипт карточки проверяется исполнением", node is not None, "node не найден в PATH")
    if node is None:
        return
    _, public = push.generate()
    with tempfile.TemporaryDirectory(prefix="dp_push_js_") as tmp:
        run, src = os.path.join(tmp, "run.js"), os.path.join(tmp, "push.js")
        for path, text in ((run, _CLIENT_RUN), (src, views._PUSH_JS)):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        p = subprocess.run([node, run, src, public], capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        out = json.loads(p.stdout)
    except ValueError:
        res.ok("node исполнил скрипт карточки", False, (p.stdout + p.stderr)[-1500:])
        return
    res.check("исходники нашлись: ни одной ошибки исполнения, dpPushOff для диалога «Deconectează»",
              {k: (v["error"], v["off"]) for k, v in out.items()}, {k: ("", "function") for k in out})
    res.check("вариант карточки: ПК, вкладка Android, вкладка iPhone, без PushManager, старый iOS, запрет",
              {k: out[k]["state"] for k in ("pc", "tab", "iostab", "none", "old", "denied")},
              {"pc": ["push-pc"], "tab": ["push-tab"], "iostab": ["push-iostab"], "none": ["push-none"],
               "old": ["push-old"], "denied": ["push-denied"]})
    sync = "fetch /cont/telefon/push auto=true https://fcm.googleapis.com/fcm/send/"
    res.check("подписка браузера есть — сверка с сервером (auto, своя кука), «pornite»",
              (out["synced"]["state"], out["synced"]["log"]), (["push-on"], [sync + "old same-origin"]))
    res.check("сервер подписку не знает (выключили на нём) — сверка 404, кнопка «Activează»",
              out["unknown"]["state"], ["push-off"])
    res.check("подписка под чужим ключом — снята, Android подписывается заново ключом сервера",
              (out["rekey"]["state"], out["rekey"]["log"]),
              (["push-on"], ["unsubscribe", f"subscribe true {public}", sync + "new same-origin"]))
    res.check("сервер «pornite», подписки нет: iPhone — «s-au oprit» без запросов, Android — молча заново",
              ((out["lostIos"]["state"], out["lostIos"]["log"]), (out["lostDroid"]["state"], out["lostDroid"]["log"])),
              ((["push-lost"], []), (["push-on"], [f"subscribe true {public}", sync + "new same-origin"])))
    res.check("кнопка: разрешение, подписка ключом сервера (userVisibleOnly), сервер, назад словами",
              out["click"]["log"], ["ask", f"subscribe true {public}",
                                    "fetch /cont/telefon/push auto=false https://fcm.googleapis.com/fcm/send/new "
                                    "same-origin", "go /cont?msg=push_on#telefon"])
    res.check("кнопка, телефон запретил — «denied», ни подписки, ни запроса",
              (out["clickNo"]["state"], out["clickNo"]["log"]), (["push-denied"], ["ask"]))
    res.check("⛔ «Ieșire»: сперва подписка браузера снята, потом форма", out["logout"]["log"],
              [sync + "old same-origin", "prevent", "unsubscribe", "submit /cont/iesire"])
    res.check("⛔ «Oprește pe acest telefon»: сперва подписка браузера снята, потом форма", out["stop"]["log"],
              [sync + "old same-origin", "prevent", "unsubscribe", "submit /cont/telefon/push/sterge"])
    res.check("браузер молчит — форма уходит по таймеру, и один раз",
              [x for x in out["hang"]["log"] if x.startswith("submit")], ["submit /cont/iesire"])
    res.check("ПК без service worker — «Ieșire» уходит сразу", out["pcLogout"]["log"], ["prevent", "submit /cont/iesire"])
