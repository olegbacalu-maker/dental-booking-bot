"""Договор движка со сторожем `DentPilot.exe --watch` (`shell/src/watch.rs`): план, аргументы, слова заставки, потолки."""
from __future__ import annotations

import pathlib
from dataclasses import dataclass, field

FLAG = "--watch"
# Сколько ждать итога установщика: задача планировщика живёт не больше 10 минут
WAIT_S = 9 * 60
# После «ok»/«fail» — пока ПРЕЖНЯЯ оболочка не выйдет: иначе новая застанет
# «первый экземпляр» и отдаст запуск ему
EXIT_WAIT_S = 60.0
NO_RESULT = "-"

# Слова заставки сторожа — те же в `shell/src/watch.rs` (сверяет test_restart)
TEXT_INSTALL = "Se instalează actualizarea…"
TEXT_RESTART = "Se repornește DentPilot…"
TEXT_CLOSING = "Se închide versiunea curentă…"
TEXT_NEW = "Se pornește versiunea nouă…"
TEXT_ROLLBACK = "Actualizarea nu s-a instalat — se pornește versiunea curentă…"


@dataclass
class Plan:
    """Что сторожу делать; пути абсолютные: задача планировщика стартует в system32 без окружения лаунчера."""
    proof: pathlib.Path          # метка «сторож пошёл» — её ждёт `update._spawn_watch`
    task: str                    # имя задачи планировщика — снять за собой
    result: pathlib.Path | None  # итог установщика; None — простой перезапуск
    pid: int                     # оболочка (родитель движка), чей выход ждём; 0 — не ждать
    label: str                   # что написать на заставке: «1.40.2 › 1.40.3»
    primary: str                 # цвет темы клиники (#RRGGBB) — фон заставки
    profile: pathlib.Path        # свой профиль WebView2: профиль программы занят ею же
    launch: list[str] = field(default_factory=list)   # команда запуска программы


def argv_for(plan: Plan) -> list[str]:
    """Аргументы `--watch …` из плана; разбирает их `watch.rs` (`parse`)."""
    return [FLAG, str(plan.proof), plan.task, str(plan.result) if plan.result else NO_RESULT,
            str(plan.pid), plan.label, plan.primary, str(plan.profile), *plan.launch]
