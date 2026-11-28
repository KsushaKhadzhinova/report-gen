"""Строгое оформление отчётов (включается в meta.yaml: layout: strict).

Правила владельца:
- пробельная строка перед подписью таблицы, перед рисунком, перед подпунктом и после таблицы или рисунка;
- пробельная строка не может быть первой на странице (в DOCX это отступ абзаца, в LaTeX \\vspace);
- подпись и таблица не разрываются; большая таблица делится на части с подписью «Продолжение таблицы N»;
- рисунок и подпись не разрываются, широкий рисунок ставится на отдельную страницу повёрнутым на -90°
  с подписью справа снизу вверх;
- названия разделов по левому краю, «ВЫВОДЫ», «ЗАКЛЮЧЕНИЕ» и «СОДЕРЖАНИЕ» по центру.
"""
from __future__ import annotations

import math

STRICT = "strict"
TEXT_WIDTH_MM = 165.0
CHARS_MM = 2.15          # средняя ширина символа Times New Roman 12 пт, мм
CHUNK_LINES = 34         # бюджет строк таблицы на одну часть
WIDE_RATIO = 1.25        # рисунок шире, чем выше в 1.25 раза, ставится повёрнутым
ROTATE_MIN_WIDTH_PX = 1900  # ширина PNG в пикселях; узкие и мелкие рисунки читаются и без поворота
CENTERED_PLAIN = {"ВЫВОДЫ", "ЗАКЛЮЧЕНИЕ", "СОДЕРЖАНИЕ"}


def is_strict(meta: dict) -> bool:
    return str(meta.get("layout", "")).lower() == STRICT


def is_wide(width: float, height: float) -> bool:
    return height > 0 and width / height >= WIDE_RATIO and width >= ROTATE_MIN_WIDTH_PX


def heading_centered(text: str) -> bool:
    return text.strip().upper() in CENTERED_PLAIN


def row_lines(row: list[str], columns: int) -> int:
    per_line = max(6, int(TEXT_WIDTH_MM / columns / CHARS_MM) - 1)
    return max((math.ceil(len(str(cell)) / per_line) if cell else 1) for cell in row) if row else 1


def table_chunks(rows: list[list[str]], columns: int) -> list[list[list[str]]]:
    """Делит строки таблицы на части; заголовок повторяется в каждой части."""
    if not rows:
        return [rows]
    header, body = rows[0], rows[1:]
    head_lines = row_lines(header, columns)
    total = sum(row_lines(r, columns) for r in body)
    parts = max(1, math.ceil((total + head_lines) / CHUNK_LINES))
    target = total / parts            # части делятся поровну, последняя не остаётся из одной строки
    chunks: list[list[list[str]]] = []
    current = [header]
    used = 0.0
    for row in body:
        need = row_lines(row, columns)
        if len(current) > 1 and len(chunks) < parts - 1 and used + need / 2 > target:
            chunks.append(current)
            current = [header]
            used = 0.0
        current.append(row)
        used += need
    chunks.append(current)
    return chunks


def is_short_cell(text: str) -> bool:
    """Отдельные слова, короткие словосочетания и числа в таблицах выравниваются по центру."""
    text = text.strip()
    return len(text.split()) <= 3 and len(text) <= 28


def continuation_title(number: str) -> str:
    return f"Продолжение таблицы {number}"
