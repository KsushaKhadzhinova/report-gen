"""Языковые правила отчётов: механически проверяемый стоп-список и оформление текста (правила уровня A и B)."""
from __future__ import annotations

import re

_CYR = "а-яёА-ЯЁ"
FORBIDDEN_PRONOUNS_RE = re.compile(rf"(?<![{_CYR}])(я|мы|вы|ты|мой|моя|моё|мои|наш\w*|ваш\w*)(?![{_CYR}])", re.IGNORECASE)
PAST_BE_RE = re.compile(rf"(?<![{_CYR}])(был|была|были|было)(?![{_CYR}])", re.IGNORECASE)
ORDINAL_DIGITS_RE = re.compile(rf"(?<![\w.])\d{{1,3}}-(?:й|я|е|ю|го|му|м|ми|х|ых|ой|ым|ая|ое|ые|ого|ом|ый|ий|ие)(?![{_CYR}])")
LATIN_WORD_RE = re.compile(r"(?<![\w`/.\-])[A-Za-z]{4,}(?![\w`/\-])(?!\.\w)")
CODE_SPAN_RE = re.compile(r"`[^`]*`|\{[^}]*\}|https?://\S+|\[[^\]]*\]\([^)]*\)")

LATIN_ALLOWED = {
    "node", "express", "postgresql", "sequelize", "postman", "swagger", "github", "visual", "studio", "code", "http", "https", "json",
    "html", "javascript", "typescript", "react", "docker", "linux", "windows", "microsoft", "word", "git", "sqlite", "mysql", "redis",
    "openapi", "bpmn", "uml", "python", "java", "yaml", "markdown", "latex",
}


def strip_code(text: str) -> str:
    """Убирает из текста всё, что не является русской прозой: код в обратных кавычках, ссылки, метки."""
    return CODE_SPAN_RE.sub(" ", text)


def find_forbidden_pronouns(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in FORBIDDEN_PRONOUNS_RE.finditer(strip_code(text))})


def find_past_be(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in PAST_BE_RE.finditer(strip_code(text))})


def find_digit_ordinals(text: str) -> list[str]:
    return sorted({m.group(0) for m in ORDINAL_DIGITS_RE.finditer(strip_code(text))})


def find_latin_words(text: str) -> list[str]:
    prose = strip_code(text)
    return sorted({m.group(0) for m in LATIN_WORD_RE.finditer(prose) if m.group(0).lower() not in LATIN_ALLOWED})


def is_all_capitals(title: str) -> bool:
    """Заголовок набран прописными буквами целиком (короткие аббревиатуры не считаются)."""
    letters = [ch for ch in title if ch.isalpha()]
    return len(letters) > 4 and all(ch.isupper() for ch in letters)


def has_empty_lines_run(source: str) -> bool:
    """Две и более пустые строки подряд: в DOCX это пустые абзацы."""
    return re.search(r"\n[ \t]*\n[ \t]*\n[ \t]*\n", source.replace("\r\n", "\n")) is not None
