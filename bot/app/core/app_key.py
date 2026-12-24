"""Ключ клиники и посылки приложения: HPKE (RFC 9180), P-256 + HKDF-SHA256 + AES-128-GCM; вторая сторона — `seal.js`."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import re
import threading
from dataclasses import dataclass, field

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


KINDS = {"cerere": Kind(False, 512, 1536), "rezervare": Kind(True, 256, 1024),
         "raspuns": Kind(True, 256, 1024), "ore": Kind(True, 1, 64 * 1024)}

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
        if type(ref) is not int or ref < 0:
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
        # половина суррогатной пары проходит разбор и роняет запись в базу
        json.dumps(body, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise SealError("json") from None
    if not isinstance(body, dict):
        raise SealError("json")
    return body


def _seal(kind: str, key: ClinicKey, bound: tuple[bytes, bytes], body: dict, phone_pk: str) -> tuple[str, str]:
    info, aad = bound
    k = KINDS[kind]
    plain = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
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
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps({"v": 1, "kid": key.kid, "pk": key.pk, "sk": stored}, indent=2) + "\n",
                       encoding="utf-8")
        os.replace(tmp, p)
        return key
