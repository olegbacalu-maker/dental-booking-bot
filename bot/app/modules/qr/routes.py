"""Картинка QR-кода `/qr?data=…`: адрес программы для экрана «Acces din rețea»."""
from __future__ import annotations

import io

import qrcode
from fastapi import APIRouter
from fastapi.responses import Response

router = APIRouter()


@router.get("/qr")
async def qr(data: str) -> Response:
    img = qrcode.make(data[:500])
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")
