from __future__ import annotations

from dataclasses import dataclass

from reportgen.domain.personal import PLACEHOLDERS

DEFAULT_MINISTRY = "Министерство образования Республики Беларусь"
DEFAULT_UNIVERSITY_LINES = (
    "БЕЛОРУССКИЙ ГОСУДАРСТВЕННЫЙ УНИВЕРСИТЕТ",
    "ИНФОРМАТИКИ И РАДИОЭЛЕКТРОНИКИ",
)
DEFAULT_DOCUMENT_TYPE = "ПОЯСНИТЕЛЬНАЯ ЗАПИСКА"
DEFAULT_WORK_KIND = "к курсовому проекту"
DEFAULT_CITY = "Минск"
BLANKS_BEFORE_SIGNATURES = 4
BLANKS_BEFORE_FOOTER = 8

CENTER, FIELD, SIGNATURE, BLANK, BOTTOM = "center", "field", "signature", "blank", "bottom"


@dataclass(frozen=True)
class TitleLine:
    """Строка титульного листа: kind задаёт расположение, label и text — содержимое."""

    kind: str
    text: str = ""
    label: str = ""
    bold: bool = False


def _blank(count: int = 1) -> list[TitleLine]:
    return [TitleLine(BLANK)] * count


def _lab_title_page(meta: dict, value: dict) -> list[TitleLine]:
    """Титульный лист отчёта по лабораторной работе: без темы, подписи «Выполнил» и «Проверил»."""
    lines = [TitleLine(CENTER, meta.get("ministry") or DEFAULT_MINISTRY), *_blank()]
    lines.append(TitleLine(CENTER, "Учреждение образования"))
    lines += [TitleLine(CENTER, line) for line in (meta.get("university_lines") or DEFAULT_UNIVERSITY_LINES)]
    lines += _blank()
    lines += [TitleLine(FIELD, value["faculty"], "Факультет"), *_blank()]
    lines += [TitleLine(FIELD, value["department"], "Кафедра")]
    lines += _blank(BLANKS_BEFORE_SIGNATURES)
    lines.append(TitleLine(CENTER, meta.get("document_type") or "ОТЧЁТ"))
    lines.append(TitleLine(CENTER, meta.get("work_kind") or "по лабораторной работе"))
    if meta.get("discipline"):
        lines.append(TitleLine(CENTER, "по дисциплине"))
        lines.append(TitleLine(CENTER, f"«{meta['discipline']}»"))
    if meta.get("variant"):
        lines.append(TitleLine(CENTER, f"Вариант {meta['variant']}"))
    lines += _blank(BLANKS_BEFORE_SIGNATURES + 1)
    lines.append(TitleLine(SIGNATURE, meta.get("group") or "", meta.get("student_label") or "Выполнил:"))
    lines.append(TitleLine(SIGNATURE, value["student"], ""))
    lines += _blank(2)
    lines.append(TitleLine(SIGNATURE, value["supervisor"], meta.get("supervisor_label") or "Проверил:"))
    lines += _blank(BLANKS_BEFORE_FOOTER - 2)
    lines.append(TitleLine(CENTER, f"{meta.get('city') or DEFAULT_CITY} {meta.get('year') or ''}".strip()))
    return lines


def _strict_title_page(meta: dict, value: dict) -> list[TitleLine]:
    """Строгий титульный лист: «Выполнил» и «Проверил» по центру, город и год в последней строке листа."""
    lines = [TitleLine(CENTER, meta.get("ministry") or DEFAULT_MINISTRY), *_blank()]
    lines.append(TitleLine(CENTER, "Учреждение образования"))
    lines += [TitleLine(CENTER, line) for line in (meta.get("university_lines") or DEFAULT_UNIVERSITY_LINES)]
    lines += _blank(2)
    lines += [TitleLine(FIELD, value["faculty"], "Факультет"), *_blank()]
    lines += [TitleLine(FIELD, value["department"], "Кафедра")]
    lines += _blank(4)
    lines.append(TitleLine(CENTER, meta.get("document_type") or "ОТЧЁТ"))
    lines.append(TitleLine(CENTER, meta.get("work_kind") or "по лабораторной работе"))
    if meta.get("discipline"):
        lines.append(TitleLine(CENTER, "по дисциплине"))
        lines.append(TitleLine(CENTER, f"«{meta['discipline']}»"))
    if meta.get("title"):
        lines += [*_blank(), TitleLine(CENTER, "на тему"), TitleLine(CENTER, meta["title"] if meta.get("work_type") else meta["title"].upper(), bold=True)]
    if meta.get("variant"):
        lines += [*_blank(), TitleLine(CENTER, f"Вариант {meta['variant']}")]
    lines += _blank(6 if meta.get("variant") else 8)   # блок подписей на две строки ниже прежнего
    if meta.get("group"):
        lines += [TitleLine(SIGNATURE, meta["group"], "Группа:"), *_blank()]
    lines.append(TitleLine(SIGNATURE, value["student"], meta.get("student_label") or "Выполнил:"))
    lines += _blank(2)
    lines.append(TitleLine(SIGNATURE, value["supervisor"], meta.get("supervisor_label") or "Проверил:"))
    lines.append(TitleLine(BOTTOM, f"{meta.get('city') or DEFAULT_CITY} {meta.get('year') or ''}".strip()))
    return lines


def build_title_page(meta: dict) -> list[TitleLine]:
    """Состав титульного листа по образцу пояснительных записок БГУИР; личные поля при отсутствии данных заменяются заглушками."""
    value = {key: meta.get(key) or PLACEHOLDERS[key] for key in PLACEHOLDERS}
    if str(meta.get("layout", "")).lower() == "strict":
        return _strict_title_page(meta, value)
    if meta.get("title_style") == "lab":
        return _lab_title_page(meta, value)
    lines = [TitleLine(CENTER, meta.get("ministry") or DEFAULT_MINISTRY), *_blank()]
    lines.append(TitleLine(CENTER, "Учреждение образования"))
    lines += [TitleLine(CENTER, line) for line in (meta.get("university_lines") or DEFAULT_UNIVERSITY_LINES)]
    lines += _blank(2)
    lines += [TitleLine(FIELD, value["faculty"], "Факультет"), *_blank()]
    lines += [TitleLine(FIELD, value["department"], "Кафедра"), *_blank()]
    discipline = meta.get("discipline")
    if discipline:
        lines.append(TitleLine(FIELD, discipline, "Дисциплина:"))
    lines += _blank(2)
    lines.append(TitleLine(CENTER, meta.get("document_type") or DEFAULT_DOCUMENT_TYPE))
    lines.append(TitleLine(CENTER, meta.get("work_kind") or DEFAULT_WORK_KIND))
    lines.append(TitleLine(CENTER, "на тему"))
    lines += [*_blank(), TitleLine(CENTER, (meta.get("title") or "<тема работы>").upper(), bold=True)]
    if meta.get("document_code"):
        lines += [*_blank(), TitleLine(CENTER, meta["document_code"])]
    lines += _blank(BLANKS_BEFORE_SIGNATURES)
    if meta.get("group"):
        lines += [TitleLine(SIGNATURE, meta["group"], "Группа:"), *_blank()]
    lines += [TitleLine(SIGNATURE, value["student"], "Студент:"), *_blank(2)]
    lines.append(TitleLine(SIGNATURE, value["supervisor"], "Руководитель:"))
    lines += _blank(BLANKS_BEFORE_FOOTER)
    lines.append(TitleLine(CENTER, f"{meta.get('city') or DEFAULT_CITY} {meta.get('year') or ''}".strip()))
    return lines
