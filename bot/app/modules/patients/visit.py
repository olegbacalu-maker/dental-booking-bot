"""«Consultație» — дневник визита (графы 043/e) данными для JSON API; маршруты и запись — `routes`/`api`."""
from __future__ import annotations

from ...core import visit_tpl as vtpl

# статусы визита, которым консультацию НЕ пишут: приёма не было
NO_FORM_STATUSES = ("cancelled", "noshow")

# что говорит экран вместо формы у отменённого/неявившегося визита
READONLY_NOTE = ("Vizita este anulată sau marcată «neprezentare» — "
                 "consultația nu se completează.")

# (name, подпись, строк textarea, placeholder) — графы живут в core/visit_tpl:
# их подписи нужны и экрану шаблонов в настройках, а сосед соседа не импортирует
_FIELDS = vtpl.FORM

# встроенные заготовки — в core/visit_tpl: экран шаблонов в настройках копирует их,
# а сосед соседа не импортирует
_TEMPLATES = vtpl.GENERAL


def fields() -> list[dict]:
    """Графы дневника данными — для JSON API (DentPilot 2.0): подписи,
    высота и подсказки; порядок — порядок бланка."""
    return [{"id": k, "label": lab, "rows": rows, "placeholder": ph}
            for k, lab, rows, ph in _FIELDS]


def templates() -> list[dict]:
    """Шаблоны-заготовки данными: клиент заполняет ими ТОЛЬКО пустые поля
    (клик не должен стереть вписанное руками); тексты живут здесь, у клиента
    копии нет."""
    return vtpl.general()


def item_text(it: dict) -> str:
    """Позиция плана словами: «dinte 26 · Obturație 26 · 500 MDL» — сырой
    текст, экранирует тот, кто рисует (клиент — React)."""
    parts = []
    if it.get("tooth"):
        parts.append(f"dinte {it['tooth']}")
    parts.append(it["procedure"])
    if it.get("price_mdl"):
        parts.append(f"{it['price_mdl']} MDL")
    return " · ".join(parts)

