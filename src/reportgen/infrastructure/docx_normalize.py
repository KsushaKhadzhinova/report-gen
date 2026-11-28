from __future__ import annotations

from docx.oxml.ns import qn

from reportgen.domain.language_rules import normalize_typography
from reportgen.infrastructure.docx_objects import fix_italics

NBSP = "\u00a0"
REPLACEMENTS = {NBSP: " ", "\u2014": "\u2013", "\u0451": "\u0435", "\u0401": "\u0415"}
HEADING_STYLES = ("Heading 1", "Heading 2", "Heading 3")


def _text_parents(document) -> list:
    parts = [document.element.body]
    for section in document.sections:
        parts += [section.header._element, section.footer._element]
    return parts


normalize_text = normalize_typography


def normalize_document(document, meta: dict | None = None) -> None:
    """Типографика владельца: обычные пробелы, короткое тире, «е» вместо «ё», вся латиница курсивом; заголовки в тексте прописными (стилем)."""
    for parent in _text_parents(document):
        for element in parent.iter(qn("w:t")):
            if element.text:
                element.text = normalize_text(element.text)
    fix_italics(document)
    if (meta or {}).get("work_type"):
        for name in HEADING_STYLES:
            document.styles[name].font.all_caps = True
