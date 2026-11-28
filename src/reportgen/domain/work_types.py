from __future__ import annotations

from dataclasses import dataclass

LAB, PRACTICAL, COURSEWORK, THESIS, ESSAY = "lab", "practical", "coursework", "thesis", "essay"

LEVEL_A, LEVEL_B, LEVEL_C = "A", "B", "C"


@dataclass(frozen=True)
class WorkType:
    """Вид работы: название, надписи титульного листа и набор правил (уровни A, B, C)."""

    id: str
    title: str
    document_type: str
    work_kind: str
    numbered_kind: bool
    strict_layout: bool
    levels: tuple[str, ...]
    toc: bool = True
    default_controls: bool = False

    @property
    def is_report(self) -> bool:
        """Отчёт по лабораторной или практическому занятию: действуют правила уровня B."""
        return LEVEL_B in self.levels

    @property
    def is_coursework(self) -> bool:
        return LEVEL_C in self.levels

    def work_kind_label(self, number: str = "") -> str:
        if not self.numbered_kind:
            return self.work_kind
        return f"{self.work_kind} №{number}" if number else self.work_kind


WORK_TYPES: dict[str, WorkType] = {
    LAB: WorkType(LAB, "Лабораторная работа", "ОТЧЁТ", "по лабораторной работе", True, True, (LEVEL_A, LEVEL_B), default_controls=True),
    PRACTICAL: WorkType(PRACTICAL, "Практическое занятие", "ОТЧЁТ", "по практическому занятию", True, True, (LEVEL_A, LEVEL_B), default_controls=True),
    COURSEWORK: WorkType(COURSEWORK, "Курсовой проект", "ПОЯСНИТЕЛЬНАЯ ЗАПИСКА", "к курсовому проекту", False, False, (LEVEL_A, LEVEL_C)),
    THESIS: WorkType(THESIS, "Дипломный проект", "ПОЯСНИТЕЛЬНАЯ ЗАПИСКА", "к дипломному проекту", False, False, (LEVEL_A, LEVEL_C)),
    ESSAY: WorkType(ESSAY, "Реферат, прочее", "РЕФЕРАТ", "по дисциплине", False, False, (LEVEL_A,)),
}

ALIASES = {
    "лабораторная": LAB,
    "лаба": LAB,
    "лр": LAB,
    "практическое занятие": PRACTICAL,
    "практическая": PRACTICAL,
    "пз": PRACTICAL,
    "курсовой проект": COURSEWORK,
    "курсовая": COURSEWORK,
    "курсовой": COURSEWORK,
    "дипломный проект": THESIS,
    "диплом": THESIS,
    "дипломный": THESIS,
    "реферат": ESSAY,
    "прочее": ESSAY,
}


def resolve_work_type(value: str) -> WorkType:
    """Находит вид работы по идентификатору или русскому названию."""
    key = (value or "").strip().lower()
    if key in WORK_TYPES:
        return WORK_TYPES[key]
    for alias, type_id in ALIASES.items():
        if key == alias or (len(key) > 3 and key.startswith(alias[:6])):
            return WORK_TYPES[type_id]
    raise ValueError(f"Неизвестный вид работы «{value}». Допустимо: " + ", ".join(f"{t.id} ({t.title})" for t in WORK_TYPES.values()))
