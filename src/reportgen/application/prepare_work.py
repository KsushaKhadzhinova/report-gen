from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Callable

from reportgen.domain.report_request import ReportRequest
from reportgen.domain.structure import Structure
from reportgen.domain.work_types import LEVEL_B, LEVEL_C
from reportgen.infrastructure.subject_catalog import Subject, SubjectCatalog

StructureLoader = Callable[[str], dict]
APPENDIX_TITLE = "Листинги программного кода"


@dataclass(frozen=True)
class PreparedWork:
    meta: dict
    brief: str
    structure: dict


def build_meta(request: ReportRequest, subject: Subject) -> dict:
    work = request.work
    discipline = subject.title if subject.id != "generic" else (request.subject_title or "")
    meta = {
        "document_type": work.document_type,
        "work_kind": work.work_kind_label(request.work_number),
        "title": request.topic,
        "discipline": discipline,
        "student": request.student,
        "supervisor": request.teacher,
        "group": request.group,
        "variant": request.variant,
        "faculty": request.faculty,
        "department": request.department,
        "city": request.city,
        "year": request.year or str(datetime.date.today().year),
        "title_page": True,
        "toc": work.toc,
        "work_type": work.id,
        "subject": subject.id,
        "language": request.language,
        "ordinal_style": request.ordinal_style,
    }
    if work.strict_layout:
        meta["layout"] = "strict"
    if request.student_female:
        meta["student_label"] = "Выполнила:"
    if request.control_questions:
        meta["control_questions"] = request.control_questions
    return meta


def _brief_rules(request: ReportRequest) -> list[str]:
    work = request.work
    lines = [
        "Языковые правила: без «я», «мы», «вы»; без «был», «была», «были», «было»; сухой научно-технический стиль, страдательный залог, короткие причастия;",
        "текст описывает уже выполненную работу, без повелительного наклонения; латиница и английские слова только в идентификаторах кода, именах файлов и командах;",
        "порядковые числительные словами; заголовки не прописными; пустых абзацев нет.",
    ]
    if LEVEL_B in work.levels:
        lines.append("Правила для практических и лабораторных: цель работы нумеруется, итоговый раздел «Заключение», рисунки по тексту: сверху описание, снизу рисунок.")
    if LEVEL_C in work.levels:
        lines.append("Правила для курсового и дипломного проектов: структура по стандарту, введение и заключение не больше двух страниц, список источников 15–20.")
    if request.language == "en":
        lines.append("Output language: English; the Russian language rules above do not apply.")
    return lines


def build_brief(request: ReportRequest, subject: Subject) -> str:
    work = request.work
    parts = ["# Сведения о работе", "", f"Вид работы: {work.title}" + (f" №{request.work_number}" if request.work_number else "") + ".", f"Тема: {request.topic}."]
    parts.append(f"Дисциплина: {subject.title if subject.id != 'generic' else request.subject_title or 'не указана'}.")
    if request.variant:
        parts.append(f"Вариант: {request.variant}.")
    if request.list_number:
        note = subject.parity_notes.get(request.parity, "")
        parts.append(f"Номер в списке группы: {request.list_number} ({'чётный' if request.parity == 'even' else 'нечётный'})." + (f" {note}." if note else ""))
    if request.control_questions:
        numbers = ", ".join(str(n) for n in request.control_questions)
        parts.append(f"Контрольные вопросы: отвечать только на вопросы {numbers} из {request.control_total}. Остальные вопросы не затрагивать.")
    if request.repo_link:
        target = request.repo_url or "<ссылка на репозиторий>"
        parts.append(f"Исходный код размещён в репозитории {target}" + (f", ветка {request.repo_branch}" if request.repo_branch else "") + ". Ссылка приводится в тексте.")
    if request.listings:
        parts.append("Листинги выносятся в приложения; в основном тексте код занимает не больше одной страницы суммарно.")
    if request.appendices and not request.listings:
        parts.append("К отчёту прилагается приложение; на него ссылаются в тексте.")
    if not request.screenshots:
        parts.append("Скриншотов в работе нет: описание обходится без рисунков.")
    parts += ["", "Требования к тексту:", *(f"- {line}" for line in _brief_rules(request)), "", "Дополните этот файл: цель, исходные данные, ход выполнения, результаты.", ""]
    return "\n".join(parts)


def adapt_structure(data: dict, request: ReportRequest) -> dict:
    """Убирает из шаблона то, чего в этой работе нет, и вписывает номера вопросов в указание к разделу ответов."""
    sections = []
    for raw in data["sections"]:
        section = dict(raw)
        if section.get("rules") == "answers":
            if not request.control_questions:
                continue
            numbers = ", ".join(str(n) for n in request.control_questions)
            section["guide"] = f"{section.get('guide', '')} Номера вопросов: {numbers}.".strip()
        if not request.screenshots:
            section.pop("figures", None)
        sections.append(section)
    if request.listings or request.appendices:
        sections.append(
            {"id": "90_appendix_a", "title": APPENDIX_TITLE, "level": 1, "words": 120, "appendix": True,
             "guide": "Листинги, на которые есть ссылки в тексте: перед каждым листингом подпись «Листинг N – Описание»."}
        )
    return {**data, "sections": sections}


def prepare_work(request: ReportRequest, catalog: SubjectCatalog, load_structure: StructureLoader) -> PreparedWork:
    subject = catalog.find(request.subject) or catalog.resolve(request.subject_title)
    name = catalog.template_name(subject, request.work.id)
    structure = adapt_structure(load_structure(name), request)
    Structure.from_dict(structure)
    return PreparedWork(build_meta(request, subject), build_brief(request, subject), structure)
