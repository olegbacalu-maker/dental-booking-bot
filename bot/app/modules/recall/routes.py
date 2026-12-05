"""«Rechemări»: страница раздела — оболочка React; счётчика в меню нет намеренно, он живёт на главной."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ...core.auth import PERM_RECALL, require
from ...core.layout import react_shell, shell_model

router = APIRouter()


@router.get("/admin/rechemari", response_class=HTMLResponse)
async def admin_recall(request: Request):
    # право проверяется ЗДЕСЬ, а не только в меню: адрес набирается руками
    if (deny := require(request, PERM_RECALL)) is not None:
        return deny
    return react_shell("recall", request.url.path, shell_model("rec", ""))
