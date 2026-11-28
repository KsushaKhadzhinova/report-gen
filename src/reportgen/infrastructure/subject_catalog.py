from __future__ import annotations

from dataclasses import dataclass, field

import yaml

from reportgen.infrastructure.settings import home, read_data

SUBJECTS_FILE = "subjects.yaml"
GENERIC_ID = "generic"


@dataclass(frozen=True)
class Subject:
    id: str
    title: str
    aliases: tuple[str, ...] = ()
    templates: dict[str, str] = field(default_factory=dict)
    parity_notes: dict[str, str] = field(default_factory=dict)
    control_total: int = 0

    def matches(self, text: str) -> bool:
        key = text.strip().lower()
        return key in {self.id.lower(), self.title.lower(), *(a.lower() for a in self.aliases)}


class SubjectCatalog:
    """Таблица дисциплин со структурами отчётов; встроенная часть дополняется workspace/subjects.yaml."""

    def __init__(self, data: dict) -> None:
        defaults = data.get("defaults", {})
        self.default_templates: dict[str, str] = defaults.get("templates", {})
        self.default_total: int = int(defaults.get("control_total", 30))
        self.subjects: dict[str, Subject] = {}
        for raw in data.get("subjects", []):
            self.subjects[raw["id"]] = Subject(
                id=raw["id"],
                title=raw["title"],
                aliases=tuple(raw.get("aliases", [])),
                templates=dict(raw.get("templates", {})),
                parity_notes=dict(raw.get("parity_notes", {})),
                control_total=int(raw.get("control_total", 0)),
            )

    @staticmethod
    def load() -> "SubjectCatalog":
        merged = yaml.safe_load(read_data(SUBJECTS_FILE))
        custom_file = home() / SUBJECTS_FILE
        if custom_file.is_file():
            custom = yaml.safe_load(custom_file.read_text(encoding="utf-8")) or {}
            merged["defaults"] = {**merged.get("defaults", {}), **custom.get("defaults", {})}
            merged["defaults"]["templates"] = {
                **merged["defaults"].get("templates", {}),
                **(custom.get("defaults", {}).get("templates") or {}),
            }
            by_id = {s["id"]: s for s in merged.get("subjects", [])}
            by_id.update({s["id"]: s for s in custom.get("subjects", [])})
            merged["subjects"] = list(by_id.values())
        return SubjectCatalog(merged)

    def find(self, text: str) -> Subject | None:
        return next((s for s in self.subjects.values() if s.matches(text)), None)

    def resolve(self, text: str) -> Subject:
        """Дисциплина по названию или сокращению; неизвестная дисциплина получает общую структуру."""
        return self.find(text) or self.subjects.get(GENERIC_ID) or Subject(GENERIC_ID, text or "Другая дисциплина")

    def template_name(self, subject: Subject, work_type: str) -> str:
        return subject.templates.get(work_type) or self.default_templates[work_type]

    def total_questions(self, subject: Subject) -> int:
        return subject.control_total or self.default_total

    def choices(self) -> list[Subject]:
        return list(self.subjects.values())
