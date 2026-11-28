from __future__ import annotations

from dataclasses import dataclass

from reportgen.application.ports import ProjectRepository, ReferenceLibrary
from reportgen.domain import overlap
from reportgen.domain.language_rules import has_empty_lines_run
from reportgen.domain.lint_rules import Issue, check_blocks
from reportgen.domain.open_questions import Question, open_questions


def lint_report(repository: ProjectRepository) -> list[Issue]:
    """Проверка по правилам стандарта; если у работы задан вид (work_type), добавляются языковые правила и правила его уровня."""
    try:
        meta = repository.read_meta()
    except FileNotFoundError:
        meta = {}
    meta = meta if meta.get("work_type") else None
    issues = check_blocks(repository.load_blocks(), meta)
    content = getattr(repository, "content_dir", None)
    if meta is not None and content is not None:
        for path in sorted(content.glob("*.md")):
            if has_empty_lines_run(path.read_text(encoding="utf-8")):
                issues.append(Issue("error", path.name, "Пустые абзацы: подряд идёт больше одной пустой строки"))
    return issues


def list_open_questions(repository: ProjectRepository) -> list[Question]:
    return open_questions(repository.load_blocks())


@dataclass(frozen=True)
class OverlapReport:
    matches: list[overlap.Match]
    share: float


def check_overlap(paragraphs: list[str], library: ReferenceLibrary, threshold: float = overlap.DEFAULT_THRESHOLD) -> OverlapReport:
    index = library.documents()
    return OverlapReport(overlap.find_matches(paragraphs, index, threshold), overlap.overall_share(paragraphs, index))
