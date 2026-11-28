from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

import yaml

from reportgen import __version__
from reportgen.application.build_report import ALL_FORMATS, EmptyReportError, build_report
from reportgen.application.check_report import check_overlap, lint_report, list_open_questions
from reportgen.application.fix_report import ReportFixer
from reportgen.application.learn_style import learn_style
from reportgen.application.prepare_work import prepare_work
from reportgen.application.write_report import WritingContext
from reportgen.domain.fix_options import FixOptions
from reportgen.domain.outline import structure_from_outline
from reportgen.domain.personal import PersonalProfile
from reportgen.domain.structure import Structure
from reportgen.infrastructure import settings
from reportgen.infrastructure.code_inspector import ProjectCodeInspector
from reportgen.infrastructure.docx_format import DocxFormatService
from reportgen.infrastructure.file_project import FileProjectRepository
from reportgen.infrastructure.file_stores import FileStyleStore
from reportgen.infrastructure.latex_compiler import LatexError, XelatexCompiler
from reportgen.infrastructure.llm_client import LLMError, OpenAICompatibleModel
from reportgen.infrastructure.outline_reader import read_outline
from reportgen.infrastructure.page_fill import pdf_fill_issues
from reportgen.infrastructure.pdf_audit import page_fill_issues
from reportgen.infrastructure.profile_vault import EXPORT_FILE, LocalProfileStore, export_encrypted, import_encrypted
from reportgen.infrastructure.prompt_library import load_prompt_catalog
from reportgen.infrastructure.readers import DocumentProseSource, read_paragraphs
from reportgen.infrastructure.request_store import REQUEST_FILE, WizardProfileStore, read_request_file
from reportgen.infrastructure.scaffold import scaffold_prepared_work, scaffold_project
from reportgen.infrastructure.screen_capture import CaptureError, capture_project
from reportgen.infrastructure.secret_store import KeyringSecretStore, SecretStoreUnavailable, migrate_env_file
from reportgen.infrastructure.settings import read_data
from reportgen.infrastructure.standard_store import FileStandardStore
from reportgen.infrastructure.subject_catalog import SubjectCatalog
from reportgen.interface import container, doctor, onboarding
from reportgen.interface.wizard import Prompter, ReportWizard, run_wizard

EXIT_OK, EXIT_PROBLEMS, EXIT_USAGE = 0, 1, 2
SETUP_COMMANDS = {"start", "doctor"}
NONINTERACTIVE_ENV = "REPORTGEN_NONINTERACTIVE"
RATE_LIMIT_HINT = (
    "Похоже, исчерпан лимит бесплатных запросов (у облачных моделей он дневной и поминутный). "
    "Уже написанные разделы сохранены: повторите ту же команду позже, генерация продолжится с места остановки. "
    "Можно переключиться на другого провайдера: report-gen use gemini или report-gen use local."
)


def _mark(ok: bool) -> str:
    return "+" if ok else "-"


def _structure(repository: FileProjectRepository, builtin: str) -> Structure:
    custom = repository.custom_structure_path()
    text = custom.read_text(encoding="utf-8") if custom.is_file() else read_data(f"{builtin}.yaml")
    return Structure.from_dict(yaml.safe_load(text))


def _context(repository: FileProjectRepository, code: str | None, task: str = "") -> WritingContext:
    parts = []
    brief = repository.read_brief()
    if brief:
        parts.append("Сведения от автора:\n" + brief)
    if code:
        parts.append("Анализ проекта:\n" + ProjectCodeInspector().summarize(Path(code))[:3000])
    return WritingContext(facts="\n\n".join(parts), task=task)


def cmd_start(args) -> int:
    onboarding.run()
    return EXIT_OK


def cmd_doctor(args) -> int:
    results = doctor.checks()
    for name, ok, hint in results:
        print(f"[{_mark(ok)}] {name}" + (f"  ({hint})" if not ok and hint else ""))
    return EXIT_PROBLEMS if args.strict and not all(ok for _, ok, _ in results) else EXIT_OK


def cmd_models(args) -> int:
    provider = settings.get_provider(args.provider)
    print(f"Провайдер: {provider.name} — {provider.description}\nАдрес: {provider.base_url}")
    for role, models in provider.roles.items():
        print(f"  {role:9} {' → '.join(models)}")
    if args.check:
        print("\nПроверка доступности:")
        for role, model, ok, info in OpenAICompatibleModel(provider).check():
            print(f"  [{_mark(ok)}] {role:9} {model}  {'' if ok else info}")
    return EXIT_OK


def cmd_use(args) -> int:
    settings.set_default_provider(args.provider)
    print(f"Провайдер по умолчанию: {args.provider}")
    return EXIT_OK


def _key_names() -> dict[str, str]:
    """Имена переменных ключей по провайдерам, у которых ключ вообще нужен."""
    providers = settings.load_models_config()["providers"]
    return {name: raw["api_key_env"] for name, raw in providers.items() if raw.get("api_key_env")}


def cmd_key(args) -> int:
    store = KeyringSecretStore()
    if args.action == "import-env":
        names = migrate_env_file(Path.cwd() / settings.ENV_FILE, store)
        print("Перенесено в защищённое хранилище: " + (", ".join(names) if names else "ничего") + ". Значения в .env очищены.")
    elif args.action == "set":
        name = settings.get_provider(args.provider).api_key_env
        if not name:
            print("Этому провайдеру ключ не нужен")
            return EXIT_USAGE
        value = getpass.getpass(f"Ключ {name} (ввод скрыт): ").strip()
        if not value:
            return EXIT_USAGE
        store.set(name, value)
        print(f"Ключ {name} сохранён в защищённом хранилище.")
    elif args.action == "delete":
        store.delete(settings.get_provider(args.provider).api_key_env)
        print("Ключ удалён из хранилища.")
    else:
        for provider, name in _key_names().items():
            print(f"{provider:8} {name:20} {'задан' if settings.get_provider(provider).api_key else 'не задан'}")
    return EXIT_OK


def _saved_profile() -> PersonalProfile | None:
    """Личные данные автора с этого компьютера; без них на титульном листе остаются заглушки."""
    return LocalProfileStore().load()


def _ask_profile() -> PersonalProfile:
    return PersonalProfile(
        student=input("Студент (И.О. Фамилия): ").strip(),
        supervisor=input("Руководитель (И.О. Фамилия): ").strip(),
        faculty=input("Факультет: ").strip(),
        department=input("Кафедра: ").strip(),
    )


def cmd_profile(args) -> int:
    store = LocalProfileStore()
    if args.action == "set":
        store.save(_ask_profile())
        print("Данные сохранены на этом компьютере и в git не попадают.")
    elif args.action == "export":
        profile = store.load()
        if profile is None:
            print("Сначала задайте данные: report-gen profile set")
            return EXIT_USAGE
        password = getpass.getpass("Пароль для выгрузки (не короче 8 символов, ввод скрыт): ")
        export_encrypted(profile, password, Path(EXPORT_FILE))
        print(f"Зашифрованная выгрузка: {EXPORT_FILE}")
    elif args.action == "import":
        profile = import_encrypted(Path(EXPORT_FILE), getpass.getpass("Пароль выгрузки (ввод скрыт): "))
        if profile is None:
            print("Не удалось расшифровать выгрузку")
            return EXIT_USAGE
        store.save(profile)
        print("Данные восстановлены.")
    else:
        profile = store.load()
        print("Данные не заданы: report-gen profile set" if profile is None else yaml.safe_dump(profile.to_dict(), allow_unicode=True))
    return EXIT_OK


def cmd_stp(args) -> int:
    store = FileStandardStore()
    if args.action == "ingest":
        index = store.ingest(Path(args.value))
        print(f"Пунктов стандарта в локальном индексе: {len(index.clauses)}. Текст остаётся на этом компьютере.")
        return EXIT_OK
    source = store.source()
    if source is None:
        print("Индекс не создан: report-gen stp ingest <путь к PDF стандарта>")
        return EXIT_USAGE
    for line in source.excerpts(args.value, limit=5):
        print(f"{line}\n")
    return EXIT_OK


def cmd_ui(args) -> int:
    from reportgen.interface import web

    web.serve(args.host, args.port)
    return EXIT_OK


def cmd_init(args) -> int:
    path = scaffold_project(Path(args.directory), lab=args.type == "lab", title=args.title or "")
    print(f"Создана работа: {path}\nЗаполните meta.yaml и brief.md, затем: report-gen make {path} --code <папка проекта>")
    return EXIT_OK


WIZARD_FLAGS = {
    "work_type": "work_type", "subject": "subject", "teacher": "teacher", "student": "student", "group": "group", "variant": "variant",
    "list_number": "list_number", "controls": "controls", "questions": "control_questions", "questions_total": "control_total",
    "work_number": "work_number", "topic": "topic", "repo": "repo_link", "repo_url": "repo_url", "repo_branch": "repo_branch",
    "language": "language", "screenshots": "screenshots", "appendices": "appendices", "listings": "listings", "year": "year",
    "female": "student_female", "city": "city", "faculty": "faculty", "department": "department", "formats": "formats", "ordinals": "ordinal_style",
}


def _structure_loader(name: str) -> dict:
    custom = settings.home() / "structures" / f"{name}.yaml"
    text = custom.read_text(encoding="utf-8") if custom.is_file() else read_data(f"{name}.yaml")
    return yaml.safe_load(text)


def _wizard_given(args) -> dict:
    """Явные ответы: файл профиля, затем флаги (флаги важнее)."""
    given: dict = read_request_file(Path(args.profile)) if getattr(args, "profile", None) else {}
    for flag, key in WIZARD_FLAGS.items():
        value = getattr(args, flag, None)
        if value is not None:
            given[key] = [f.strip() for f in value.split(",") if f.strip()] if key == "formats" else value
    return given


def _run_wizard(args, directory: Path, existing: dict | None = None) -> int:
    forced_off = bool(getattr(args, "yes", False)) or bool(os.environ.get(NONINTERACTIVE_ENV))
    interactive = sys.stdin.isatty() and not forced_off
    store = WizardProfileStore()
    saved = _saved_profile()
    base = {"faculty": saved.faculty if saved else "", "department": saved.department if saved else ""}

    def defaults(work_type: str) -> dict:
        found = {k: v for k, v in base.items() if v}
        found.update(store.defaults_for(work_type))
        if saved and saved.supervisor and not found.get("teacher"):
            found["teacher"] = saved.supervisor
        if saved and saved.student and not found.get("student"):
            found["student"] = saved.student
        found.update(existing or {})
        return found

    catalog = SubjectCatalog.load()
    request = run_wizard(ReportWizard(catalog, Prompter(interactive=interactive), defaults), _wizard_given(args), interactive)
    prepared = prepare_work(request, catalog, _structure_loader)
    scaffold_prepared_work(directory, prepared.meta, prepared.brief, prepared.structure, request.to_dict())
    if not getattr(args, "no_save_profile", False):
        store.save(request)
    print(f"Создана работа: {directory}\nВид: {request.work.title}; разделов в структуре: {len(prepared.structure['sections'])}; вопросы: {request.control_questions or 'нет'}")
    return EXIT_OK


def cmd_new(args) -> int:
    return _run_wizard(args, Path(args.directory))


def _ensure_work(args) -> None:
    """Перед сборкой: у работы без ответов мастера (нет request.yaml) в терминале предлагается пройти мастер; --ask запускает его заново."""
    project = Path(args.project)
    answers = project / REQUEST_FILE
    if os.environ.get(NONINTERACTIVE_ENV) or not sys.stdin.isatty():
        return
    asked = getattr(args, "ask", False)
    if answers.is_file() and not asked:
        return
    if (project / "meta.yaml").is_file() and not answers.is_file() and not asked:
        if not Prompter().yes_no("У работы нет ответов мастера (request.yaml). Пройти мастер и обновить meta.yaml, структуру и сведения?", False):
            return
    existing = yaml.safe_load(answers.read_text(encoding="utf-8")) if answers.is_file() else None
    _run_wizard(argparse.Namespace(profile=None, yes=False), project, existing)


def cmd_style(args) -> int:
    store = FileStyleStore()
    if args.action == "learn":
        if not args.path:
            print("Укажите папку с вашими работами")
            return EXIT_USAGE
        profile = learn_style(DocumentProseSource(), Path(args.path), store)
        print(f"Документов: {len(profile.documents)}, абзацев: {profile.paragraphs}, средняя длина предложения: {profile.avg_sentence_words} слов")
        return EXIT_OK
    profile = store.load()
    print(yaml.safe_dump(profile.to_dict(), allow_unicode=True) if profile else "Профиль стиля ещё не создан: report-gen style learn <папка>")
    return EXIT_OK


def cmd_analyze(args) -> int:
    print(ProjectCodeInspector().summarize(Path(args.code)))
    return EXIT_OK


def cmd_shots(args) -> int:
    results = capture_project(Path(args.project))
    for result in results:
        print(f"[{_mark(result.ok)}] {result.file}" + ("" if result.ok else f"  {result.error}"))
    return EXIT_OK if all(r.ok for r in results) else EXIT_PROBLEMS


def _write(args, builtin: str, task: str = "") -> int:
    repository = FileProjectRepository(Path(args.project))
    writer = container.report_writer(args.reference)
    structure = _structure(repository, builtin)
    context = _context(repository, args.code, task)
    writer.write(structure, repository, context, args.section, args.force)
    if args.rounds > 0 and not args.section:
        print("Проверка и исправление:")
        remaining = writer.refine(structure, repository, context, args.rounds)
        for issue in remaining:
            print(f"  осталось: {issue}")
    return EXIT_OK


def cmd_write(args) -> int:
    return _write(args, "coursework")


def cmd_lab(args) -> int:
    task = "\n".join(read_paragraphs(Path(args.task)))[:5000]
    return _write(args, "lab", task)


def cmd_from_sample(args) -> int:
    sample = Path(args.sample)
    structure = structure_from_outline(read_outline(sample))
    container.register_reference(sample)
    target = FileProjectRepository(Path(args.project)).custom_structure_path()
    target.write_text(yaml.safe_dump(structure.to_dict(), allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"Структура извлечена: {len(structure.sections)} разделов → {target}")
    return EXIT_OK


def cmd_lint(args) -> int:
    if args.pdf:
        issues = page_fill_issues(Path(args.pdf)) + pdf_fill_issues(Path(args.pdf))
    elif args.docx:
        issues = DocxFormatService().audit(Path(args.docx))
    else:
        issues = lint_report(FileProjectRepository(Path(args.project)))
    for issue in issues:
        print(issue)
    errors = sum(issue.is_error for issue in issues)
    print(f"\nОшибок: {errors}, предупреждений: {len(issues) - errors}")
    return EXIT_PROBLEMS if errors else EXIT_OK


def cmd_questions(args) -> int:
    questions = list_open_questions(FileProjectRepository(Path(args.project)))
    for number, question in enumerate(questions, 1):
        print(f"{number}. {question}")
    print(f"\nВопросов автору: {len(questions)}")
    return EXIT_OK


def cmd_overlap(args) -> int:
    library = container.reference_library(args.reference)
    if library is None:
        print("Укажите эталонные работы: --reference <папка>")
        return EXIT_USAGE
    target = Path(args.target)
    paragraphs = [text for _, text in DocumentProseSource(60).paragraphs(target)] if target.is_dir() else read_paragraphs(target)
    report = check_overlap(paragraphs, library, args.threshold)
    for match in report.matches:
        print(f"{match.score:.0%}  {match.source}\n    {match.text[:160]}…")
    print(f"\nСовпадающих абзацев: {len(report.matches)}. Общая доля совпавших фрагментов: {report.share:.1%}")
    return EXIT_PROBLEMS if report.matches else EXIT_OK


def _read_notes(paths: list[str]) -> dict[str, str]:
    """Абзацы после таблиц и рисунков: JSON со списком записей {key, text} или словарём ключ: текст."""
    notes: dict[str, str] = {}
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        entries = data.items() if isinstance(data, dict) else ((entry["key"], entry.get("text", "")) for entry in data)
        notes.update({key: text for key, text in entries if text.strip()})
    return notes


def cmd_notes(args) -> int:
    entries = DocxFormatService().notes_template(Path(args.file), Path(args.images_dir) if args.images_dir else None)
    Path(args.output).write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Таблиц и рисунков без абзаца после них: {len(entries)}. Данные: {args.output}")
    return EXIT_OK


def cmd_fix(args) -> int:
    source = Path(args.file)
    output = Path(args.output) if args.output else source.with_name(f"{source.stem}.fixed.docx")
    library = container.reference_library(args.reference) if args.reference else None
    remarks = Path(args.remarks).read_text(encoding="utf-8") if args.remarks else ""
    model = OpenAICompatibleModel() if (library or remarks) else None
    result = ReportFixer(DocxFormatService(), load_prompt_catalog(), model, FileStyleStore(), library).fix(
        source,
        output,
        remarks,
        FixOptions(tuple(args.drop_source), args.citation_offset, tuple(args.drop_citation), args.practice, _read_notes(args.notes)),
    )
    if result.review:
        output.with_suffix(".review.md").write_text(result.review, encoding="utf-8")
    summary = {k: v for k, v in result.__dict__.items() if k != "review"}
    print(yaml.safe_dump(summary, allow_unicode=True, sort_keys=False))
    print(f"Результат: {output}")
    return EXIT_OK


def cmd_build(args) -> int:
    formats = tuple(f.strip() for f in args.formats.split(","))
    repository = FileProjectRepository(Path(args.project))
    profile = _saved_profile()
    for fmt, path in build_report(repository, container.renderers(), XelatexCompiler(), formats, profile).items():
        print(f"{fmt:5} {path}")
    return EXIT_OK


def cmd_make(args) -> int:
    _ensure_work(args)
    screens = Path(args.project) / "screens.yaml"
    if screens.is_file() and (yaml.safe_load(screens.read_text(encoding="utf-8")) or {}).get("items"):
        print("Скриншоты:")
        cmd_shots(args)
    print("Текст:")
    cmd_write(args)
    print("Проверка:")
    cmd_lint(argparse.Namespace(docx=None, project=args.project))
    print("Сборка:")
    return cmd_build(argparse.Namespace(project=args.project, formats=args.formats))


def _add_wizard_options(parser: argparse.ArgumentParser) -> None:
    toggle = argparse.BooleanOptionalAction
    parser.add_argument("--profile", help="файл с ответами (yaml); недостающее спросит мастер, а без терминала будет ошибка")
    parser.add_argument("--yes", action="store_true", help="не задавать вопросов: брать флаги, файл профиля и сохранённые значения")
    parser.add_argument("--no-save-profile", action="store_true", help="не сохранять ответы как значения по умолчанию")
    parser.add_argument("--work-type", dest="work_type", help="lab, practical, coursework, thesis, essay или русское название")
    parser.add_argument("--subject", help="дисциплина: ИТиВП, МБП или своё название")
    parser.add_argument("--teacher", help="проверяющий: ФИО или инициалы")
    parser.add_argument("--student", help="студент: ФИО или инициалы (в документ попадают инициалы)")
    parser.add_argument("--group")
    parser.add_argument("--female", action=toggle, default=None, help="подпись «Выполнила»")
    parser.add_argument("--variant", help="номер варианта как на титульном листе")
    parser.add_argument("--list-number", dest="list_number", type=int, help="номер студента в списке группы")
    parser.add_argument("--controls", action=toggle, default=None, help="ответы на контрольные вопросы")
    parser.add_argument("--questions", help="номера вопросов: 25,26,27 или 25-27; без флага по правилу n-1, n, n+1")
    parser.add_argument("--questions-total", dest="questions_total", type=int, help="сколько всего вопросов в списке")
    parser.add_argument("--work-number", dest="work_number")
    parser.add_argument("--topic")
    parser.add_argument("--repo", action=toggle, default=None, help="ссылка на репозиторий и ветку")
    parser.add_argument("--repo-url", dest="repo_url")
    parser.add_argument("--repo-branch", dest="repo_branch")
    parser.add_argument("--language", choices=["ru", "en"])
    parser.add_argument("--screenshots", action=toggle, default=None)
    parser.add_argument("--appendices", action=toggle, default=None)
    parser.add_argument("--listings", action=toggle, default=None)
    parser.add_argument("--year")
    parser.add_argument("--city")
    parser.add_argument("--faculty")
    parser.add_argument("--department")
    parser.add_argument("--formats", help="docx, tex, pdf через запятую")
    parser.add_argument("--ordinals", choices=["words", "digits"], help="порядковые числительные: словами или цифрой с окончанием")


def _add_work_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("project")
    parser.add_argument("--code")
    parser.add_argument("--section")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--reference")
    parser.add_argument("--rounds", type=int, default=2, help="раундов автоисправления по замечаниям проверки (0 отключает)")


def build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="report-gen", description="Генератор записок и отчётов по СТП БГУИР")
    root.add_argument("--version", action="version", version=__version__)
    commands = root.add_subparsers(dest="command")

    def add(name: str, handler, help_text: str) -> argparse.ArgumentParser:
        parser = commands.add_parser(name, help=help_text)
        parser.set_defaults(handler=handler)
        return parser

    add("start", cmd_start, "Знакомство с программой и первая настройка")
    add("doctor", cmd_doctor, "Проверить окружение").add_argument("--strict", action="store_true")
    models = add("models", cmd_models, "Показать модели по ролям")
    models.add_argument("--provider")
    models.add_argument("--check", action="store_true", help="проверить доступность моделей")
    add("use", cmd_use, "Переключить провайдера: cloud, local или custom").add_argument("provider")
    key = add("key", cmd_key, "Ключи доступа: хранятся зашифрованными в хранилище системы")
    key.add_argument("action", choices=["import-env", "set", "status", "delete"])
    key.add_argument("provider", nargs="?")
    profile = add("profile", cmd_profile, "Личные данные для титульного листа (хранятся только на этом компьютере)")
    profile.add_argument("action", choices=["set", "show", "export", "import"])
    stp = add("stp", cmd_stp, "Индекс вашего стандарта: ingest <pdf> или ask <вопрос>")
    stp.add_argument("action", choices=["ingest", "ask"])
    stp.add_argument("value")
    ui = add("ui", cmd_ui, "Веб-интерфейс с кнопками на этом компьютере")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8765)
    new = add("new", cmd_new, "Мастер: вопросы о работе, затем папка с шаблоном под вид работы и дисциплину")
    new.add_argument("directory")
    _add_wizard_options(new)
    init = add("init", cmd_init, "Создать папку работы")
    init.add_argument("directory")
    init.add_argument("--type", choices=["coursework", "lab"], default="coursework")
    init.add_argument("--title")
    style = add("style", cmd_style, "Профиль стиля по вашим работам")
    style.add_argument("action", choices=["learn", "show"])
    style.add_argument("path", nargs="?")
    add("analyze", cmd_analyze, "Разобрать код проекта").add_argument("code")
    add("shots", cmd_shots, "Снять скриншоты по screens.yaml").add_argument("project")
    _add_work_options(add("write", cmd_write, "Написать разделы курсовой"))
    lab = add("lab", cmd_lab, "Написать отчёт по заданию лабораторной")
    _add_work_options(lab)
    lab.add_argument("--task", required=True, help="файл задания: docx, pdf, tex, md, txt")
    sample = add("from-sample", cmd_from_sample, "Взять структуру из образца отчёта")
    sample.add_argument("project")
    sample.add_argument("--sample", required=True)
    lint = add("lint", cmd_lint, "Проверить соответствие СТП")
    lint.add_argument("project", nargs="?")
    lint.add_argument("--docx")
    lint.add_argument("--pdf", help="проверить заполнение страниц готового PDF: не менее 11 строк текста")
    questions = add("questions", cmd_questions, "Вопросы автору по меткам [УТОЧНИТЬ]")
    questions.add_argument("project")
    overlap = add("overlap", cmd_overlap, "Найти совпадения с эталонными работами")
    overlap.add_argument("target")
    overlap.add_argument("--reference")
    overlap.add_argument("--threshold", type=float, default=0.25)
    fix = add("fix", cmd_fix, "Исправить готовый DOCX")
    fix.add_argument("file")
    fix.add_argument("--output")
    fix.add_argument("--remarks")
    fix.add_argument("--drop-source", action="append", default=[], help="регулярное выражение: записи источников, которые нужно убрать (можно несколько раз)")
    fix.add_argument("--citation-offset", type=int, default=0, help="на сколько номера ссылок в тексте больше позиции записи в списке (если часть списка отсутствует)")
    fix.add_argument("--drop-citation", type=int, action="append", default=[], help="номер ссылки, которую нужно убрать из текста (можно несколько раз)")
    fix.add_argument("--reference")
    fix.add_argument("--practice", action="store_true", help="оформление отчёта по практическому занятию: разделы с новой страницы, содержание, пункты через тире, листинги в приложения, рамки у скриншотов")
    fix.add_argument("--notes", action="append", default=[], help="JSON с абзацами, которые ставятся после таблиц и рисунков (можно несколько раз)")
    notes = add("notes", cmd_notes, "Выгрузить таблицы и рисунки, после которых нужен абзац текста")
    notes.add_argument("file")
    notes.add_argument("--output", required=True)
    notes.add_argument("--images-dir")
    build = add("build", cmd_build, "Собрать DOCX, TEX и PDF")
    build.add_argument("project")
    build.add_argument("--formats", default=",".join(ALL_FORMATS))
    make = add("make", cmd_make, "Скриншоты, текст, проверка и сборка за один запуск")
    _add_work_options(make)
    make.add_argument("--ask", action="store_true", help="заново пройти мастер перед сборкой")
    make.add_argument("--formats", default=",".join(ALL_FORMATS))
    return root


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    settings.load_env()
    parser = build_parser()
    args = parser.parse_args(argv)
    interactive = sys.stdin.isatty() and not os.environ.get(NONINTERACTIVE_ENV)
    if not args.command:
        if onboarding.is_first_run():
            onboarding.run()
        else:
            parser.print_help()
        return EXIT_OK
    if interactive and onboarding.is_first_run() and args.command not in SETUP_COMMANDS:
        onboarding.run()
    try:
        return args.handler(args)
    except (LLMError, LatexError, CaptureError, EmptyReportError, FileNotFoundError, ValueError, SecretStoreUnavailable) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        if "429" in str(error):
            print(RATE_LIMIT_HINT, file=sys.stderr)
        return EXIT_PROBLEMS
