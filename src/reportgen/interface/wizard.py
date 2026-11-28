from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Callable

from reportgen.domain.report_request import ReportRequest, initials, neighbour_questions, parse_numbers
from reportgen.domain.work_types import ESSAY, WORK_TYPES, WorkType, resolve_work_type
from reportgen.infrastructure.subject_catalog import GENERIC_ID, SubjectCatalog

YES = ("д", "y", "да", "yes", "1", "true")
NO = ("н", "n", "нет", "no", "0", "false")
REPORT_TYPES = {"lab", "practical"}


class Prompter:
    """Вопросы в терминале. Ввод и вывод подменяются в тестах; без терминала вопросы не задаются."""

    def __init__(self, input_fn: Callable[[str], str] = input, output: Callable[[str], None] = print, interactive: bool = True) -> None:
        self.input_fn, self.output, self.interactive = input_fn, output, interactive

    def ask(self, label: str, default: str = "") -> str:
        if not self.interactive:
            return default
        suffix = f" [{default}]" if default else ""
        try:
            answer = self.input_fn(f"{label}{suffix}: ").strip()
        except EOFError:
            return default
        return answer or default

    def yes_no(self, label: str, default: bool) -> bool:
        if not self.interactive:
            return default
        answer = self.ask(f"{label} (д/н)", "д" if default else "н").lower()
        return answer in YES if answer in YES + NO else default

    def choose(self, label: str, options: list[tuple[str, str]], default: str) -> str:
        """Меню: ответом служит номер пункта или идентификатор; пустой ответ принимает значение по умолчанию."""
        if not self.interactive:
            return default
        self.output(label)
        for number, (key, title) in enumerate(options, 1):
            self.output(f"  {number}. {title}" + (" (по умолчанию)" if key == default else ""))
        answer = self.ask("Номер или название", "")
        if not answer:
            return default
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1][0]
        return answer


@dataclass
class WizardInput:
    """Что уже известно до вопросов: явные значения (флаги, файл профиля) и сохранённые по умолчанию."""

    given: dict
    defaults: dict
    interactive: bool


def _pick(value: object, given: dict, key: str) -> bool:
    return key in given and given[key] not in (None, "")


class ReportWizard:
    def __init__(self, catalog: SubjectCatalog, prompter: Prompter, profile_for: Callable[[str], dict]) -> None:
        self.catalog, self.prompter, self.profile_for = catalog, prompter, profile_for

    # --- вспомогательное -------------------------------------------------
    def _value(self, data: WizardInput, key: str, fallback: object = "") -> object:
        return data.given.get(key) if _pick(None, data.given, key) else data.defaults.get(key, fallback)

    def _text(self, data: WizardInput, key: str, label: str, fallback: str = "") -> str:
        if _pick(None, data.given, key):
            return str(data.given[key])
        return self.prompter.ask(label, str(data.defaults.get(key, fallback) or ""))

    def _flag(self, data: WizardInput, key: str, label: str, fallback: bool) -> bool:
        if _pick(None, data.given, key):
            return bool(data.given[key])
        return self.prompter.yes_no(label, bool(data.defaults.get(key, fallback)))

    # --- шаги ------------------------------------------------------------
    def _work_type(self, data: WizardInput) -> WorkType:
        if _pick(None, data.given, "work_type"):
            return resolve_work_type(str(data.given["work_type"]))
        options = [(t.id, t.title) for t in WORK_TYPES.values()]
        answer = self.prompter.choose("1. Вид работы:", options, str(data.defaults.get("work_type") or "") or "lab")
        return resolve_work_type(answer)

    def _subject(self, data: WizardInput) -> tuple[str, str]:
        if _pick(None, data.given, "subject"):
            text = str(data.given["subject"])
        else:
            options = [(s.id, s.title) for s in self.catalog.choices() if s.id != GENERIC_ID] + [(GENERIC_ID, "Другая дисциплина")]
            text = self.prompter.choose("2. Дисциплина (от неё зависит структура отчёта):", options, str(data.defaults.get("subject") or GENERIC_ID))
        subject = self.catalog.find(text)
        if subject is not None and subject.id != GENERIC_ID:
            return subject.id, ""
        if subject is None and text:
            return GENERIC_ID, text
        custom = str(data.given.get("subject_title") or "") or self.prompter.ask("   Название дисциплины", str(data.defaults.get("subject_title", "")))
        return GENERIC_ID, custom

    def _student(self, data: WizardInput) -> str:
        if _pick(None, data.given, "student"):
            return initials(str(data.given["student"]))
        raw = self.prompter.ask("5. Студент (ФИО или инициалы; на титульном листе только инициалы)", str(data.defaults.get("student", "")))
        short = initials(raw)
        if raw and short != raw and self.prompter.interactive and not self.prompter.yes_no(f"   На титульном листе будет «{short}». Верно?", True):
            short = initials(self.prompter.ask("   Введите как должно быть (И. О. Фамилия)", short))
        return short

    def _controls(self, data: WizardInput, work: WorkType, list_number: int, total_default: int) -> tuple[bool, int, list[int]]:
        wanted = self._flag(data, "controls", "7. Нужны ответы на контрольные вопросы?", work.default_controls)
        if not wanted:
            return False, 0, []
        total_text = self._text(data, "control_total", "   Сколько вопросов в списке", str(total_default))
        total = int(total_text) if total_text.isdigit() and int(total_text) >= 3 else total_default
        if _pick(None, data.given, "control_questions"):
            raw = data.given["control_questions"]
            return True, total, sorted(raw) if isinstance(raw, list) else parse_numbers(str(raw))
        if list_number:
            auto = neighbour_questions(list_number, total)
            text = ", ".join(map(str, auto))
            if self.prompter.yes_no(f"   По номеру {list_number} в списке нужны вопросы {text} (n-1, n, n+1). Подтвердить?", True):
                return True, total, auto
        answer = self.prompter.ask("   Номера вопросов через запятую или диапазон (например 25-27)", "")
        return True, total, parse_numbers(answer) if answer else []

    def _repo(self, data: WizardInput) -> tuple[bool, str, str]:
        wanted = self._flag(data, "repo_link", "9. Нужна ссылка на репозиторий и ветку?", False)
        if not wanted:
            return False, "", ""
        return True, self._text(data, "repo_url", "   Ссылка на репозиторий"), self._text(data, "repo_branch", "   Ветка")

    # --- сбор ------------------------------------------------------------
    def collect(self, given: dict, interactive: bool | None = None) -> ReportRequest:
        work = self._work_type(WizardInput(given, {}, True))
        defaults = self.profile_for(work.id)
        data = WizardInput(given, defaults, self.prompter.interactive if interactive is None else interactive)
        subject_id, subject_title = self._subject(data)
        subject = self.catalog.find(subject_id) or self.catalog.resolve(subject_title)
        number = self._text(data, "work_number", "3. Номер работы") if work.numbered_kind else ""
        topic = self._text(data, "topic", "4. Тема работы")
        teacher = initials(self._text(data, "teacher", "5. Проверяющий (ФИО или инициалы)"))
        student = self._student(data)
        female = self._flag(data, "student_female", "   Подпись «Выполнила» (женский род)?", False)
        group = self._text(data, "group", "6. Группа")
        variant = self._text(data, "variant", "7. Номер варианта (как на титульном листе)")
        list_number_text = self._text(data, "list_number", "   Номер студента в списке группы")
        list_number = int(list_number_text) if list_number_text.isdigit() else 0
        controls, total, questions = self._controls(data, work, list_number, self.catalog.total_questions(subject))
        repo_link, repo_url, repo_branch = self._repo(data)
        language = self._text(data, "language", "10. Язык отчёта (ru, DOCX на русском)", "ru")
        screenshots = self._flag(data, "screenshots", "11. Скриншоты в работе есть?", work.id != ESSAY)
        listings = self._flag(data, "listings", "    Нужны листинги кода (приложение)?", False)
        appendices = self._flag(data, "appendices", "    Нужны другие приложения?", False)
        year = self._text(data, "year", "12. Год")
        city = self._text(data, "city", "    Город", "Минск")
        faculty = self._text(data, "faculty", "    Факультет")
        department = self._text(data, "department", "    Кафедра")
        formats = data.given.get("formats") or self._formats(data)
        return ReportRequest(
            work_type=work.id, subject=subject_id, subject_title=subject_title, teacher=teacher, student=student, group=group,
            variant=variant, list_number=list_number, controls=controls, control_questions=questions, control_total=total,
            work_number=number, topic=topic, repo_link=repo_link, repo_url=repo_url, repo_branch=repo_branch, language=language,
            screenshots=screenshots, appendices=appendices, listings=listings, year=year, city=city, faculty=faculty,
            department=department, formats=list(formats), ordinal_style=str(self._value(data, "ordinal_style", "words")), student_female=female,
        ).normalized()

    def _formats(self, data: WizardInput) -> list[str]:
        saved = data.defaults.get("formats") or ["docx"]
        text = self.prompter.ask("    Форматы: docx, tex, pdf через запятую", ",".join(saved))
        return [f.strip() for f in text.split(",") if f.strip()]


def run_wizard(wizard: ReportWizard, given: dict, interactive: bool) -> ReportRequest:
    """Собирает ответы; без терминала недостающие обязательные значения вызывают понятную ошибку."""
    request = wizard.collect(given, interactive)
    absent = request.missing()
    if absent:
        raise ValueError("Не заданы обязательные значения: " + ", ".join(absent) + ". Укажите ответы в вопросах, флагами или файлом профиля (--profile).")
    return request


def is_interactive(forced_off: bool = False) -> bool:
    return sys.stdin.isatty() and not forced_off
