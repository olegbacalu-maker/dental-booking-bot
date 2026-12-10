"""Шифрование картотеки: состояние раздела и его проза кусками для React-экрана."""
from __future__ import annotations

import pathlib

from ...core import dbkey

# Что показывает раздел. Нечитаемого ключа здесь не бывает: с ним программа стартует
# в режиме восстановления, и /admin туда не пускает
OFF, PENDING, ON = "off", "pending", "on"


def state(data_dir: pathlib.Path | None) -> str:
    """Состояние раздела (off / pending / on) для экрана."""
    # заказ раньше ключа: заказавшая расшифровку ещё зашифрована, и «активна» спрятало бы её «остановить»
    if data_dir and (data_dir / dbkey.PENDING_FILE).exists():
        return PENDING
    return ON if dbkey.state(data_dir) == dbkey.OK else OFF


def pending_html() -> str:
    return ("<div class='banner warn'>Criptarea este pregătită și se aplică "
            "la următoarea pornire a programului.</div>")


def on_html() -> str:
    return ("<div class='banner ok'>Evidența este criptată. Fișierul "
            "<b>dental.db</b> nu poate fi citit pe alt calculator sau de pe "
            "alt cont Windows.</div>")


def on_note_html() -> str:
    """Чем архив отличается от картотеки — вопрос, который директор задаёт
    сразу после включения: «а копии тоже?»."""
    return ("<p class='hint'>Copiile zilnice din <code>data\\backups</code> "
            "sunt și ele criptate. Arhiva de rezervă (Setări › Copie de "
            "rezervă) rămâne independentă: înăuntru baza este necriptată, "
            "protejată de parola arhivei — ca să nu depindă de aceeași "
            "cheie.</p>")


def off_html() -> str:
    """Шифрование — опция, не совет: 195 закрывает BitLocker, а лист восстановления становится обязанностью клиники."""
    return ("<div class='banner ok'>Nu este obligatorie. Cerința Legii 195 "
            "este acoperită de criptarea discului (BitLocker) — starea ei o "
            "verifică programul singur, în <b>Stare sistem</b>. Aceasta este "
            "o măsură în plus, pentru cine o dorește.</div>")


def what_html() -> str:
    return ("<p class='hint'><b>Ce face.</b> Acum <b>data\\dental.db</b> este "
            "o bază SQLite obișnuită: copiată de pe calculator, se deschide "
            "cu orice program. Criptarea o face inutilizabilă în afara "
            "acestui calculator. Are sens mai ales dacă programul stă pe un "
            "laptop care iese din clinică.</p>")


def cost_html() -> str:
    return ("<p class='hint'><b>Ce cere în schimb.</b> Cheia este legată de "
            "contul Windows de pe acest calculator. După reinstalarea Windows "
            "sau la schimbarea calculatorului evidența se deschide "
            "<b>numai</b> cu codul de pe foaia de recuperare — foaia devine "
            "responsabilitatea clinicii, iar pierderea ei nu poate fi "
            "reparată de nimeni, nici de noi. De aceea pasul următor este "
            "tipărirea ei.</p>")


def limit_html() -> str:
    return ("<p class='hint'><b>Ce NU face.</b> Nu vă apără de cineva care "
            "lucrează la acest calculator sub acest cont Windows. Acolo "
            "lucrează PIN-ul de intrare și blocarea ecranului (Win+L).</p>")


def blocks(st: str) -> dict[str, str]:
    """Проза состояния кусками; ключи постоянные, пустая строка — «блока нет»: клиент состав не угадывает."""
    return {
        "status": {PENDING: pending_html(),
                   ON: on_html()}.get(st, off_html()),
        "what": what_html() if st == OFF else "",
        "cost": cost_html() if st == OFF else "",
        "limit": limit_html() if st == OFF else "",
        "note": on_note_html() if st == ON else "",
    }


# ---- заказ шифрования ----

# Ключ, показанный на листе, но ещё не заказанный: заказ — только галочкой «Am tipărit foaia».
# Память процесса — ровно потому, что перезапуск её стирает: не подтверждено = не заказано
_SHEET_KEY: bytes | None = None

# Слова, которыми программа отвечает на выключение (JSON) и на подтверждение
# листа (экран перезапуска) — по одному месту на каждое.
OFF_DONE = "Criptarea va fi oprită"
ON_DONE = "Criptarea a fost activată"


def prepare(data_dir: pathlib.Path | None) -> str | None:
    """Приготовить ключ для листа. Код отказа или None (зовёт JSON API)."""
    global _SHEET_KEY
    if not data_dir:
        return "bad_crypt"
    if dbkey.enabled(data_dir):
        return "crypt_on"
    # второе нажатие ключа не меняет: иначе уже напечатанный лист перестал бы подходить
    # (страница листа в соседней вкладке — обычное дело в регистратуре)
    if dbkey.load_pending(data_dir) is None and _SHEET_KEY is None:
        _SHEET_KEY = dbkey.generate()
    return None


def key_for_sheet(data_dir: pathlib.Path | None) -> tuple[bytes | None, bool]:
    """Что печатать на листе и нужно ли под ним подтверждение.

    Порядок источников: заказ на диске, показанный-но-не-подтверждённый ключ
    процесса, действующий ключ. Подтверждение нужно обоим незавершённым
    состояниям и не нужно листу уже работающего шифрования.
    """
    key = None
    if data_dir and (data_dir / dbkey.PENDING_FILE).exists():
        key = dbkey.load_pending(data_dir)
    if key is None and not dbkey.enabled(data_dir):
        key = _SHEET_KEY
    if key is None:
        key = dbkey.load()
    pending = bool(data_dir and ((data_dir / dbkey.PENDING_FILE).exists()
                                 or (_SHEET_KEY is not None
                                     and not dbkey.enabled(data_dir))))
    return key, pending


def confirm(data_dir: pathlib.Path | None) -> str | None:
    """Галочка «лист напечатан» — единственное место заказа: закрытый без неё лист не оставит старту приказа шифровать."""
    global _SHEET_KEY
    if not data_dir:
        return "bad_crypt"
    if not dbkey.enabled(data_dir) and dbkey.load_pending(data_dir) is None:
        if _SHEET_KEY is None or not dbkey.request_encrypt(data_dir, _SHEET_KEY):
            return "bad_crypt"
    _SHEET_KEY = None
    return None


def turn_off(data_dir: pathlib.Path | None) -> str | None:
    """Заказать расшифровку. Сам переезд делает ЛАУНЧЕР до старта приложения:
    базу нельзя подменять под открытым соединением — подмена файла с
    `-wal`/`-shm` даёт порчу, которая всплывает часами позже."""
    if not data_dir or not dbkey.request_decrypt(data_dir):
        return "bad_crypt"
    return None
