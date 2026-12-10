"""Демо с сайта (`DENTART_DEMO=1`): закрыто то, что меняет машину или учётки; вход — обычным ключом шлюза."""
import os

from .. import paths

BLOCKED = (
    # обновление: GitHub, реестр Windows, перезапуск
    "/admin/settings/system", "/admin/update/", "/api/settings/system",
    # ключ картотеки (DPAPI) и режим восстановления
    "/admin/settings/crypt", "/admin/recover", "/api/settings/crypt",
    # копия и восстановление из копии
    "/admin/settings/backup", "/admin/backup/", "/api/settings/backup",
    # учётки и PIN
    "/admin/settings/security", "/admin/setup",
    "/api/settings/security", "/api/settings/users", "/api/settings/pin",
    # сеть машины и брандмауэр
    "/admin/settings/lan", "/api/settings/lan",
    # лицензия и раздвоение картотеки
    "/admin/license", "/api/license", "/admin/migration",
    # импорт пациентов файлом: слот демо общий на всех посетителей
    "/api/pimport",
    "/admin/patients/import",
    # связь с аккаунтом Google: ключ к календарю под DPAPI машины, у демо её нет
    # (`/google/back` закрывает и возврат врача `/google/back/medic`)
    "/api/gcal/google", "/google/back",
    # календари врачей в их Google — тот же ключ под DPAPI
    "/api/gdoc",
)

# Загрузка файла в демо — до 8 МБ (у клиники 25): копия живёт час, а место на
# демо-сервере общее на всех посетителей.
BODY_CAP = 8 * 1024 * 1024


# из окружения, не из clinic.json: профиль демо посетитель правит сам. Собранной — никогда:
# лаунчер копирует dental.env в окружение, и строка в файле клиники спрятала бы ей обновление и копию
def on() -> bool:
    if paths.is_frozen():
        return False
    return os.environ.get("DENTART_DEMO", "").strip().strip("\"'").lower() in ("1", "true", "yes")


def ttl_text() -> str:
    """Сколько живёт копия — словами шлюза (`DENTART_DEMO_TTL`, demo/words.py):
    срок держит шлюз, программа его не считает, а называет в полосе демо.
    Без шлюза (прогон, песочница) — «o oră»."""
    return os.environ.get("DENTART_DEMO_TTL", "").strip() or "o oră"


def refuses(path: str) -> bool:
    """Адреса нет в демо: сам префикс или что-то под ним («/admin/license»
    закрывает и «/admin/license/request», но не «/admin/licenses»)."""
    if not on():
        return False
    for p in BLOCKED:
        head = p if p.endswith("/") else p + "/"
        if path == p or path.startswith(head):
            return True
    return False
