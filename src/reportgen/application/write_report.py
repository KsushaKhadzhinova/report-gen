from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Callable

from reportgen.application.ports import LanguageModel, ProjectRepository, ReferenceLibrary, StandardSource, StyleStore
from reportgen.domain import overlap
from reportgen.domain.lint_rules import Issue, check_blocks
from reportgen.domain.prompts import PromptCatalog
from reportgen.domain.structure import Section, Structure
from reportgen.domain.style_profile import style_hints

MAX_REWRITE_PASSES = 2
MAX_REFINE_ROUNDS = 2
FIGURE_TOKEN_RE = re.compile(r"\{fig:([\w\-]+)\}")
FIGURE_LINE_PREFIX = "!["
SECTION_MAX_TOKENS = 6000
REWRITE_TEMPERATURE = 0.9
MARKUP_RE = re.compile(r"^(#+\s*|>\s*)|(\*\*|__)", re.MULTILINE)
LEADING_NUMBER_RE = re.compile(r"^\d+[.)]?\s*")

Progress = Callable[[str], None]


@dataclass(frozen=True)
class WritingContext:
    """Сведения, на которых модель строит текст."""

    facts: str = ""
    task: str = ""


def figure_token(name: str) -> str:
    return "{fig:%s}" % name


def clean_model_output(text: str) -> str:
    without_markup = MARKUP_RE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", without_markup).strip()


def heading_line(section: Section) -> str:
    suffix = " {app}" if section.appendix else "" if section.numbered else " {-}"
    return f"{'#' * section.level} {section.title}{suffix}"


class ReportWriter:
    def __init__(
        self,
        model: LanguageModel,
        style_store: StyleStore,
        prompts: PromptCatalog,
        references: ReferenceLibrary | None = None,
        standard: StandardSource | None = None,
    ) -> None:
        self.model = model
        self.style_store = style_store
        self.prompts = prompts
        self.references = references
        self.standard = standard

    def write(
        self,
        structure: Structure,
        repository: ProjectRepository,
        context: WritingContext,
        only: str | None = None,
        force: bool = False,
        progress: Progress = print,
    ) -> dict[str, str]:
        figures = repository.figure_captions()
        status: dict[str, str] = {}
        for section in structure.sections:
            if only and only != section.id:
                continue
            status[section.id] = self._write_one(section, repository, context, figures, force)
            progress(f"  {section.id}: {status[section.id]}")
        return status

    def refine(
        self,
        structure: Structure,
        repository: ProjectRepository,
        context: WritingContext,
        rounds: int = MAX_REFINE_ROUNDS,
        progress: Progress = print,
    ) -> list[Issue]:
        """Проверяет текст и просит модель исправить только разделы с замечаниями; возвращает оставшиеся замечания."""
        sections = {section.id: section for section in structure.sections}
        for round_number in range(1, rounds + 1):
            by_section = self._issues_by_section(check_blocks(repository.load_blocks()), sections)
            if not by_section:
                break
            for section_id, messages in by_section.items():
                progress(f"  исправление {section_id} (раунд {round_number}): замечаний {len(messages)}")
                self._revise(sections[section_id], repository, context, messages)
        return check_blocks(repository.load_blocks())

    @staticmethod
    def _issues_by_section(issues: list[Issue], sections: dict[str, Section]) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = {}
        for issue in issues:
            section_id = issue.where.removesuffix(".md")
            if section_id in sections and not sections[section_id].is_references:
                grouped.setdefault(section_id, []).append(issue.message)
        return grouped

    def _revise(self, section: Section, repository: ProjectRepository, context: WritingContext, messages: list[str]) -> None:
        lines = repository.read_section(section.id).splitlines()
        figure_lines = [line for line in lines if line.startswith(FIGURE_LINE_PREFIX)]
        body = "\n".join(line for line in lines[1:] if not line.startswith(FIGURE_LINE_PREFIX)).strip()
        try:
            reply = self.model.complete(
                "writer", self._system_prompt(), self.prompts.revise_prompt(section.title, messages, body, context.facts), max_tokens=SECTION_MAX_TOKENS
            )
        except RuntimeError:  # модель недоступна: прежний текст остаётся, ошибка видна в оставшихся замечаниях проверки
            return
        revised = self._ensure_figure_references(clean_model_output(reply), FIGURE_TOKEN_RE.findall(body))
        parts = [heading_line(section), "", revised] + ([""] + ["\n\n".join(figure_lines)] if figure_lines else [])
        repository.save_section(section.id, "\n".join(parts) + "\n")

    def _system_prompt(self) -> str:
        return self.prompts.system_prompt(style_hints(self.style_store.load()))

    def _write_one(
        self,
        section: Section,
        repository: ProjectRepository,
        context: WritingContext,
        figures: dict[str, str],
        force: bool,
    ) -> str:
        fingerprint = self._fingerprint(section, context, figures)
        if not force and repository.section_exists(section.id) and repository.cached_fingerprint(section.id) == fingerprint:
            return "без изменений"
        markdown, rewritten = self._compose(section, repository, context, figures)
        repository.save_section(section.id, markdown)
        repository.store_fingerprint(section.id, fingerprint)
        return "готово" + (f", переписано абзацев: {rewritten}" if rewritten else "")

    def _compose(
        self,
        section: Section,
        repository: ProjectRepository,
        context: WritingContext,
        figures: dict[str, str],
    ) -> tuple[str, int]:
        if section.is_references:
            return self._references_markdown(section, repository.read_sources()), 0
        if section.is_container:
            return heading_line(section) + "\n", 0

        available = [name for name in section.figures if name in figures]
        body = clean_model_output(self._ask_for_body(section, context, figures, available))
        body, rewritten = self._remove_overlaps(body)
        body = self._ensure_figure_references(body, available)
        figure_lines = [f"![{figures[name]}](screenshots/{name}.png)" for name in available]
        parts = [heading_line(section), "", body] + ([""] + ["\n\n".join(figure_lines)] if figure_lines else [])
        return "\n".join(parts) + "\n", rewritten

    def _ask_for_body(self, section: Section, context: WritingContext, figures: dict[str, str], available: list[str]) -> str:
        prompt = self.prompts.section_prompt(
            section, context.facts, context.task, self._figure_rule(figures, available), self._standard_excerpts(section)
        )
        return self.model.complete("writer", self._system_prompt(), prompt, max_tokens=SECTION_MAX_TOKENS)

    def _standard_excerpts(self, section: Section) -> str:
        if self.standard is None:
            return ""
        query = f"{section.title} {section.guide} {self.prompts.section_rules.get(section.rules, '')}"
        return "\n".join(self.standard.excerpts(query))

    @staticmethod
    def _figure_rule(figures: dict[str, str], available: list[str]) -> str:
        if not available:
            return ""
        listing = "; ".join(f"{figure_token(name)} — {figures[name]}" for name in available)
        return (
            "В тексте обязательно сошлись на каждый рисунок оборотом вида «на рисунке {fig:имя} показано…», "
            f"сохраняя метки в фигурных скобках без изменений. Рисунки: {listing}."
        )

    def _remove_overlaps(self, body: str) -> tuple[str, int]:
        if self.references is None:
            return body, 0
        index = self.references.documents()
        paragraphs = [p for p in body.split("\n\n") if p.strip()]
        rewritten = 0
        for _ in range(MAX_REWRITE_PASSES):
            flagged = {m.text for m in overlap.find_matches(paragraphs, index)}
            if not flagged:
                break
            paragraphs = [self._rephrase(p) if p in flagged else p for p in paragraphs]
            rewritten += len(flagged)
        return "\n\n".join(paragraphs), rewritten

    def _rephrase(self, paragraph: str) -> str:
        reply = self.model.complete(
            "rewriter",
            self._system_prompt(),
            self.prompts.rewrite_prompt(paragraph),
            temperature=REWRITE_TEMPERATURE,
        )
        return clean_model_output(reply)

    @staticmethod
    def _ensure_figure_references(body: str, available: list[str]) -> str:
        for name in available:
            if figure_token(name) not in body:
                body += f"\n\nВнешний вид показан на рисунке {figure_token(name)}."
        return body

    @staticmethod
    def _references_markdown(section: Section, sources: list[str] | None) -> str:
        lines = [heading_line(section), ""]
        if not sources:
            return "\n".join(lines + ["[УТОЧНИТЬ: добавьте источники в файл sources.txt, по одному в строке]", ""])
        for number, entry in enumerate(sources, 1):
            lines += [f"{number} {LEADING_NUMBER_RE.sub('', entry)}", ""]
        return "\n".join(lines)

    def _fingerprint(self, section: Section, context: WritingContext, figures: dict[str, str]) -> str:
        payload = json.dumps(
            {
                "section": section.__dict__,
                "facts": context.facts,
                "task": context.task,
                "figures": figures,
                "prompt": self._system_prompt(),
                "template": self.prompts.section,
                "standard": self._standard_excerpts(section),
                "model": self.model.identity,
            },
            ensure_ascii=False,
            sort_keys=True,
            default=list,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
