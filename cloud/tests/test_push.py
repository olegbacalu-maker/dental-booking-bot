"""Провод Web Push (app/push.py) без базы и без сервера облака: шифрование, VAPID, список служб, стенд службы.

Шифрование держит пример RFC 8291 Appendix A байт в байт, а расшифровывает «телефон» этого файла —
своей записью RFC 8188 на HKDF из `cryptography`, независимой от `push._hkdf`. Подпись VAPID проверяет
открытый ключ из самого заголовка. Служба push — стенд в процессе теста (http.server): прод знает
только три хоста из `push.HOSTS`, тесты пускают в список свой адрес переменной DP_PUSH_STAND.
"""
import contextlib
import http.server
import json
import os
import re
import sys
import threading
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from harness import CLOUD, Result, free_port, unb64u

sys.path.insert(0, str(CLOUD))
from app import config  # noqa: E402 — ключ и стенд подставляются на время набора
from app import push  # noqa: E402 — провод, наборы зовут его прямо
from app import tools  # noqa: E402 — команда vapid и строки check без подпроцесса (suite_tools)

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
