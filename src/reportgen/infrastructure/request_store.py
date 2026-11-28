from __future__ import annotations

from pathlib import Path

import yaml

from reportgen.domain.report_request import ReportRequest
from reportgen.infrastructure.settings import home

PROFILE_FILE = "wizard-profile.yaml"
REQUEST_FILE = "request.yaml"
TEACHERS_KEY = "teachers"
# Поля, которые не переносятся из прошлой работы: они относятся к одной конкретной работе.
PER_WORK_FIELDS = ("work_number", "topic", "control_questions", "repo_url", "repo_branch", "subject_title")


class WizardProfileStore:
    """Сохранённые ответы мастера. В файле только инициалы и учебные сведения, ключей и паролей нет."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or home() / PROFILE_FILE

    def load(self) -> dict:
        if not self.path.is_file():
            return {}
        return yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}

    def defaults_for(self, work_type: str = "") -> dict:
        data = {k: v for k, v in self.load().items() if k not in PER_WORK_FIELDS and k != TEACHERS_KEY}
        teachers = self.load().get(TEACHERS_KEY, {})
        if work_type and teachers.get(work_type):
            data["teacher"] = teachers[work_type]
        return data

    def save(self, request: ReportRequest) -> None:
        data = {k: v for k, v in request.to_dict().items() if k not in PER_WORK_FIELDS}
        teachers = self.load().get(TEACHERS_KEY, {})
        if request.work_type and request.teacher:
            teachers[request.work_type] = request.teacher
        data[TEACHERS_KEY] = teachers
        data.pop("teacher", None)
        data.pop("work_type", None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def read_request_file(path: Path) -> dict:
    """Файл с ответами (профиль или request.yaml) для запуска без вопросов."""
    if not path.is_file():
        raise FileNotFoundError(f"Не найден файл профиля: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    teachers = data.pop(TEACHERS_KEY, {})
    if teachers and not data.get("teacher"):
        data["teacher"] = teachers.get(data.get("work_type", ""), "") or next(iter(teachers.values()), "")
    return data


def write_request_file(directory: Path, request: ReportRequest) -> Path:
    target = directory / REQUEST_FILE
    target.write_text(yaml.safe_dump(request.to_dict(), allow_unicode=True, sort_keys=False), encoding="utf-8")
    return target
