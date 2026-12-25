"""Ключ клиники и посылки приложения: HPKE (RFC 9180), P-256 + HKDF-SHA256 + AES-128-GCM; вторая сторона — `seal.js`."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import re
import secrets
import threading
from dataclasses import dataclass, field
from types import MappingProxyType

from .. import dpapi

NAME = "app-key.json"
CURVE = "NIST P-256"
PK_LEN, SK_LEN, TAG = 65, 32, 16

# состояние файла ключа: «не расшифровался» и «пуст или испорчен» — разные беды, обе не «ключа нет»
READY, ABSENT, UNREADABLE, DAMAGED = "ready", "absent", "unreadable", "damaged"


class SealError(ValueError):
    """Посылка отвергнута; в тексте только код: ни ключа, ни содержимого."""


class KeyProblem(RuntimeError):
    """Ключа клиники нет или он не заводится; в тексте только код."""


@dataclass(frozen=True)
class Kind:
    auth: bool      # посылка подтверждает отправителя (RFC 9180 § 5.1.3)
    step: int       # содержимое дополняется пробелами: по длине отмену отличили бы от брони
    cap: int        # потолок шифровки с меткой, байт


KINDS = MappingProxyType({"cerere": Kind(False, 512, 1536), "rezervare": Kind(True, 256, 1024),
                          "raspuns": Kind(True, 256, 1024), "ore": Kind(True, 1024, 64 * 1024)})
SEQ_MAX = 2 ** 53 - 1       # дальше телефон считает неточно

_B64 = re.compile(r"[A-Za-z0-9_-]*")
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_KID = re.compile(r"k_[0-9a-f]{12}")
_ID = re.compile(r"[A-Za-z0-9_-]{22}")


@dataclass(frozen=True)
class ClinicKey:
    kid: str
    pk: str                                             # base64url, как на проводе
    sk: object = field(repr=False, compare=False)       # repr ключа библиотеки печатает закрытую часть


def _ecc():
    from Cryptodome.PublicKey import ECC    # не на уровне модуля: битый .pyd не должен мешать старту программы
    return ECC


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def unb64(text: str, most: int) -> bytes:
    """Строгий base64url: лишний знак, `=`, ненулевой хвост или больше `most` байт — отказ."""
    if not isinstance(text, str) or len(text) > (most * 4 + 2) // 3 or not _B64.fullmatch(text):
        raise SealError("format")
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        raise SealError("format") from None
    if b64(raw) != text:
        raise SealError("format")
    return raw


def kid_of(pk: str) -> str:
    """Номер ключа вычисляется из него самого, поэтому разойтись с ключом не может."""
    return "k_" + hashlib.sha256(_point(pk)).hexdigest()[:12]


def _point(pk: str) -> bytes:
    raw = unb64(pk, PK_LEN)
    if len(raw) != PK_LEN or raw[0] != 4:
        raise SealError("key")
    return raw


def _public(pk: str):
    """Открытый ключ с провода. Не `import_key`: тот берёт и сжатую точку, и DER, и закрытый ключ, и нулевую точку."""
    raw = _point(pk)
    try:
        key = _ecc().construct(curve=CURVE, point_x=int.from_bytes(raw[1:33]), point_y=int.from_bytes(raw[33:]))
    except ValueError:
        raise SealError("key") from None
    if key.pointQ.is_point_at_infinity() or key.export_key(format="raw") != raw:
        raise SealError("key")
    return key


def bind(kind: str, clinic: str, kid: str, ref: str | int, phone: str = "") -> tuple[bytes, bytes]:
    """`info` и `aad` посылки: по ним ответ не сойдёт за бронь, а посылка одной клиники — за посылку другой."""
    parts = [clinic, kid] + ([phone] if KINDS[kind].auth else [])
    if not (all(isinstance(p, str) and _NAME.fullmatch(p) for p in parts) and _KID.fullmatch(kid)):
        raise SealError("bind")
    if kind == "ore":
        if type(ref) is not int or not 0 <= ref <= SEQ_MAX:
            raise SealError("bind")
    elif not (isinstance(ref, str) and _ID.fullmatch(ref)):
        raise SealError("bind")
    return "|".join([f"DentPilot {kind} v1", *parts]).encode("ascii"), str(ref).encode("ascii")


# ---------- посылки ----------

def _cipher(kind: str, receiver, sender, info: bytes, enc: bytes | None = None):
    from Cryptodome.Protocol import HPKE
    # без ключа отправителя библиотека молча переходит в режим base, а там посылку от имени телефона
    # запечатает любой, кто знает открытый ключ клиники
    if KINDS[kind].auth != (sender is not None):
        raise SealError("sender")
    return HPKE.new(receiver_key=receiver, enc=enc, sender_key=sender, info=info, aead_id=HPKE.AEAD.AES128_GCM)


def _pack(body: dict) -> bytes:
    """Содержимое в JSON; NaN, половина суррогатной пары и не объект — отказ: телефон или база на них падают."""
    if not isinstance(body, dict):
        raise SealError("json")
    try:
        return json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (ValueError, RecursionError):
        raise SealError("json") from None


def _open(kind: str, key: ClinicKey, bound: tuple[bytes, bytes], enc: str, ct: str, sender=None) -> dict:
    info, aad = bound
    raw = unb64(ct, KINDS[kind].cap)
    enc_raw = _public(enc).export_key(format="raw")
    try:
        plain = _cipher(kind, key.sk, sender, info, enc_raw).unseal(raw, aad)
    except SealError:
        raise
    except ValueError:
        raise SealError("open") from None
    try:
        body = json.loads(plain.decode("utf-8"))
    except (ValueError, RecursionError):
        raise SealError("json") from None
    _pack(body)
    return body


def _seal(kind: str, key: ClinicKey, bound: tuple[bytes, bytes], body: dict, phone_pk: str) -> tuple[str, str]:
    info, aad = bound
    k = KINDS[kind]
    plain = _pack(body)
    plain += b" " * (-len(plain) % k.step)
    if len(plain) + TAG > k.cap:
        raise SealError("size")
    c = _cipher(kind, _public(phone_pk), key.sk, info)
    ct = c.seal(plain, aad)
    return b64(c.enc), b64(ct)


def open_cerere(key: ClinicKey, clinic: str, id: str, enc: str, ct: str) -> dict:
    """Заявка пациента: отправитель клинике незнаком, подписи у неё нет."""
    return _open("cerere", key, bind("cerere", clinic, key.kid, id), enc, ct)


def open_rezervare(key: ClinicKey, clinic: str, id: str, enc: str, ct: str, *, phone: str, phone_pk: str) -> dict:
    """Бронь или отмена: вскрывается только ключом подключённого телефона `phone_pk`."""
    return _open("rezervare", key, bind("rezervare", clinic, key.kid, id, phone), enc, ct, _public(phone_pk))


def seal_raspuns(key: ClinicKey, clinic: str, id: str, body: dict, *, phone: str, phone_pk: str) -> tuple[str, str]:
    """Ответ на бронь `id` → (enc, ct)."""
    return _seal("raspuns", key, bind("raspuns", clinic, key.kid, id, phone), body, phone_pk)


def seal_ore(key: ClinicKey, clinic: str, seq: int, body: dict, *, phone: str, phone_pk: str) -> tuple[str, str]:
    """Снимок занятых часов номер `seq` → (enc, ct)."""
    return _seal("ore", key, bind("ore", clinic, key.kid, seq, phone), body, phone_pk)


# ---------- ключ клиники ----------

_lock = threading.Lock()


def _path() -> pathlib.Path | None:
    from . import license as lic    # на уровне модуля замкнул бы круг через engine
    d = lic.folder()
    return None if d is None else d / NAME


def _from_secret(secret: str) -> ClinicKey:
    raw = unb64(secret, SK_LEN)
    if len(raw) != SK_LEN:
        raise SealError("key")
    try:
        sk = _ecc().construct(curve=CURVE, d=int.from_bytes(raw))
    except ValueError:
        raise SealError("key") from None
    pk = b64(sk.public_key().export_key(format="raw"))
    return ClinicKey(kid_of(pk), pk, sk)


def read() -> tuple[str, ClinicKey | None]:
    """Состояние и ключ. Занятый файл — OSError наружу, а не «ключа нет»: по «нет» родился бы новый."""
    p = _path()
    if p is None:
        return ABSENT, None
    try:
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ABSENT, None
    except UnicodeDecodeError:
        return DAMAGED, None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return DAMAGED, None
    stored = data.get("sk") if isinstance(data, dict) else None
    # значение без метки dpapi прочлось бы как открытое: ключ под защитой Windows или никакой
    if not isinstance(stored, str) or not stored.startswith(dpapi.PREFIX):
        return DAMAGED, None
    secret = dpapi.unprotect(stored)
    if secret is None:
        return UNREADABLE, None
    try:
        key = _from_secret(secret)
    except SealError:
        return DAMAGED, None
    return (READY, key) if (data.get("kid"), data.get("pk")) == (key.kid, key.pk) else (DAMAGED, None)


def create(*, over_lost: bool = False) -> ClinicKey:
    """Ключ клиники, а если его нет — новый. Поверх нечитаемого — только `over_lost`: телефоны придётся подключать заново."""
    with _lock:
        state, key = read()
        if key is not None:
            return key
        if state != ABSENT and not over_lost:
            raise KeyProblem(state)
        p = _path()
        if p is None:
            raise KeyProblem("folder")
        secret = b64(int(_ecc().generate(curve=CURVE).d).to_bytes(SK_LEN))
        key, stored = _from_secret(secret), dpapi.protect(secret)
        if stored is None or dpapi.unprotect(stored) != secret:
            raise KeyProblem("dpapi")
        tmp = p.with_name(f"{p.name}.{secrets.token_hex(4)}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps({"v": 1, "kid": key.kid, "pk": key.pk, "sk": stored}, indent=2) + "\n")
                f.flush()
                os.fsync(f.fileno())        # без него обрыв питания оставляет на месте ключа пустой файл
            os.replace(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)
        # второй процесс мог записать свой ключ следом: верен тот, что на диске
        state, key = read()
        if key is None:
            raise KeyProblem(state)
        return key


# открытые векторы RFC 9180, приложения A.3.1 и A.3.3: по ним сборка проверяет себя сама
RFC = {
    "base": {
        "info": "4f6465206f6e2061204772656369616e2055726e",
        "aad": "436f756e742d30",
        "pt": "4265617574792069732074727574682c20747275746820626561757479",
        "skRm": "f3ce7fdae57e1a310d87f1ebbde6f328be0a99cdbcadf4d6589cf29de4b8ffd2",
        "enc": "04a92719c6195d5085104f469a8b9814d5838ff72b60501e2c4466e5e67b325ac98536d7b61a1af4b78e5b7f"
               "951c0900be863c403ce65c9bfcb9382657222d18c4",
        "ct": "5ad590bb8baa577f8619db35a36311226a896e7342a6d836d8b7bcd2f20b6c7f9076ac232e3ab2523f395134"
              "34",
    },
    "auth": {
        "info": "4f6465206f6e2061204772656369616e2055726e",
        "aad": "436f756e742d30",
        "pt": "4265617574792069732074727574682c20747275746820626561757479",
        "skRm": "d929ab4be2e59f6954d6bedd93e638f02d4046cef21115b00cdda2acb2a4440e",
        "pkSm": "04a817a0902bf28e036d66add5d544cc3a0457eab150f104285df1e293b5c10eef8651213e43d9cd9086c80b"
                "309df22cf37609f58c1127f7607e85f210b2804f73",
        "skSm": "1120ac99fb1fccc1e8230502d245719d1b217fe20505c7648795139d177f0de9",
        "enc": "042224f3ea800f7ec55c03f29fc9865f6ee27004f818fcbdc6dc68932c1e52e15b79e264a98f2c535ef06745"
               "f3d308624414153b22c7332bc1e691cb4af4d53454",
        "ct": "82ffc8c44760db691a07c5627e5fc2c08e7a86979ee79b494a17cc3405446ac2bdb8f265db4a099ed3289ffe"
              "19",
    },
}


def self_check() -> str:
    """Шифрование внутри собранного движка на векторах RFC: "ok" или имя упавшего шага. Ключа клиники не касается."""
    step = "import"
    try:
        for step, kind in (("base", "cerere"), ("auth", "rezervare")):
            v = {k: bytes.fromhex(x) for k, x in RFC[step].items()}
            me = _from_secret(b64(v["skRm"]))
            sender = _public(b64(v["pkSm"])) if "pkSm" in v else None
            if _cipher(kind, me.sk, sender, v["info"], v["enc"]).unseal(v["ct"], v["aad"]) != v["pt"]:
                return step
        step = "seal"       # запечатывание берёт случайный ключ — часть библиотеки, которой вскрытие не касается
        phone, ref = _from_secret(b64(v["skSm"])), "A" * 22
        enc, ct = seal_raspuns(me, "c_1", ref, {"cod": "ok"}, phone="t_1", phone_pk=phone.pk)
        back = _open("raspuns", phone, bind("raspuns", "c_1", me.kid, ref, "t_1"), enc, ct, _public(me.pk))
        return "ok" if back == {"cod": "ok"} else step
    except Exception:  # noqa: BLE001 — недостающая часть сборки называется шагом, а не роняет проверку
        return step
