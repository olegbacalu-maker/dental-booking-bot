"""JSON API «Componente terțe»: чужие части программы и тексты их лицензий; собирает всё `scripts/licenses.py`."""
from __future__ import annotations

import json

from fastapi import APIRouter, Request, Response

from ...core.api import api_guard
from ...core.layout import _asset, msg_json

router = APIRouter()

# та же линейка, которой scripts/licenses.py разделяет тексты в файле группы
_RULE = "\n" + "=" * 78 + "\n"


def _groups() -> dict:
    return json.loads(_asset("licenses", "index.json"))["groups"]


@router.get("/api/licenses")
async def licenses_api(request: Request) -> Response:
    if (deny := api_guard(request)) is not None:
        return deny
    return msg_json(True, data={"groups": [{"key": key, "title": g["title"], "parts": g["parts"]}
                                           for key, g in _groups().items()]})


@router.get("/api/licenses/{group}/{n}")
async def license_text_api(request: Request, group: str, n: int) -> Response:
    """Текст лицензии: по одному, все вместе весят больше полумегабайта."""
    if (deny := api_guard(request)) is not None:
        return deny
    # имя группы — только из описи: иначе адрес выбирал бы файл на диске
    texts = _asset("licenses", f"{group}-LICENSE.txt").split(_RULE)[2::2] if group in _groups() else []
    if not 0 <= n < len(texts):
        return msg_json(False, status=404)
    # разрыв страницы из старых текстов на экране был бы пустым квадратом
    return msg_json(True, data={"text": texts[n].strip("\n").replace("\f", "")})
