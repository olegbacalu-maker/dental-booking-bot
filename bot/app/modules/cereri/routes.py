"""«Cereri»: страница раздела — оболочка React; у клиники без раздела адрес закрыт, как у человека без права."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ...core import cereri
from ...core.auth import PERM_CERERI, require
from ...core.layout import react_shell, shell_model

router = APIRouter()

TITLE = "Cereri de programare"
SUB = "Pacienții le trimit din aplicația DentPilot. Sunați, stabiliți ora, apoi apăsați „Programează”. Secțiune nouă, în perioada de probă."


@router.get("/admin/cereri", response_class=HTMLResponse)
async def admin_cereri(request: Request):
    if (deny := require(request, PERM_CERERI)) is not None:
        return deny
    if not cereri.shown():
        return RedirectResponse("/admin?msg=no_access", status_code=303)
    return react_shell("cereri", request.url.path, shell_model("cer", SUB, title=TITLE, tag="Beta"))
