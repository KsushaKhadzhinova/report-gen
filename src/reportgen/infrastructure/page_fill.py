from __future__ import annotations

from pathlib import Path

import fitz

from reportgen.domain.lint_rules import Issue

MARGIN_PT = 56.7          # поля сверху и снизу 2 см
MIN_FILL = 0.8            # страница заполнена не меньше чем на 80 % высоты текста


def page_fill_ratios(path: Path) -> list[float]:
    """Доля высоты текстовой области, занятая текстом и рисунками, по каждой странице."""
    ratios = []
    with fitz.open(path) as document:
        for page in document:
            top, bottom = MARGIN_PT, page.rect.height - MARGIN_PT
            ends = [block[3] for block in page.get_text("blocks") if block[4].strip()]
            ends += [item["bbox"][3] for item in page.get_image_info()]
            lowest = max(ends, default=top)
            ratios.append(max(0.0, min(1.0, (lowest - top) / (bottom - top))))
    return ratios


def pdf_fill_issues(path: Path, minimum: float = MIN_FILL) -> list[Issue]:
    """Титульный и последний листы не проверяются: они могут быть неполными."""
    ratios = page_fill_ratios(path)
    return [Issue("error", f"{path.name}, страница {number}", f"заполнена на {ratio:.0%}, нужно не меньше {minimum:.0%}")
            for number, ratio in enumerate(ratios, 1) if 1 < number < len(ratios) and ratio < minimum]
