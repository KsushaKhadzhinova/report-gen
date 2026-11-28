import importlib.util
import sys
from pathlib import Path

import pytest
import yaml
from docx import Document

from reportgen.application.prepare_work import prepare_work
from reportgen.domain import language_rules as language
from reportgen.domain.blocks import Block, Kind
from reportgen.domain.lint_rules import check_blocks
from reportgen.domain.report_request import ReportRequest, initials, neighbour_questions, parse_numbers
from reportgen.domain.work_types import WORK_TYPES, resolve_work_type
from reportgen.infrastructure.docx_format import DocxFormatService
from reportgen.infrastructure.request_store import WizardProfileStore, read_request_file
from reportgen.infrastructure.subject_catalog import SubjectCatalog
from reportgen.interface import cli, web
from reportgen.interface.wizard import Prompter, ReportWizard, run_wizard

FULL_NAME = "Хаджинова Ксения Андреевна"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("REPORTGEN_HOME", str(tmp_path / "home"))
    monkeypatch.setenv(cli.NONINTERACTIVE_ENV, "1")


def structure_loader(name):
    from reportgen.infrastructure.settings import read_data

    return yaml.safe_load(read_data(f"{name}.yaml"))


def scripted(answers):
    """Prompter, который отвечает по очереди; пустая строка принимает значение по умолчанию."""
    queue = iter(answers)
    seen = []

    def fake_input(prompt):
        seen.append(prompt)
        return next(queue, "")

    return Prompter(fake_input, lambda text: seen.append(text)), seen


# --- предметная область ---------------------------------------------------
def test_initials_from_full_name_and_short_forms():
    assert initials(FULL_NAME) == "К. А. Хаджинова"
    assert initials("Русак Т.В.") == "Т. В. Русак"
    assert initials("К. А. Хаджинова") == "К. А. Хаджинова"
    assert initials("") == ""


def test_neighbour_questions_wrap_around_the_list():
    assert neighbour_questions(26, 30) == [25, 26, 27]
    assert neighbour_questions(1, 30) == [1, 2, 30]
    assert neighbour_questions(30, 30) == [1, 29, 30]
    assert neighbour_questions(10, 10) == [1, 9, 10]
    with pytest.raises(ValueError):
        neighbour_questions(0, 30)


def test_parse_numbers_accepts_lists_and_ranges():
    assert parse_numbers("25, 26 27") == [25, 26, 27]
    assert parse_numbers("5-7") == [5, 6, 7]
    with pytest.raises(ValueError):
        parse_numbers("пять")


def test_work_types_resolve_by_id_and_russian_name():
    assert resolve_work_type("лабораторная").id == "lab"
    assert resolve_work_type("Практическое занятие").id == "practical"
    assert resolve_work_type("курсовой проект").id == "coursework"
    assert resolve_work_type("дипломный проект").id == "thesis"
    assert resolve_work_type("реферат").id == "essay"
    assert set(WORK_TYPES) == {"lab", "practical", "coursework", "thesis", "essay"}
    with pytest.raises(ValueError):
        resolve_work_type("эссе о погоде")


def test_request_never_keeps_secret_fields_or_full_names():
    request = ReportRequest.from_dict({"student": FULL_NAME, "api_key": "sk-secret", "group": "1", "work_type": "lab", "topic": "t"})
    assert not hasattr(request, "api_key")
    assert request.normalized().student == "К. А. Хаджинова"
    assert "sk-secret" not in str(request.to_dict())


def test_parity_of_list_number():
    assert ReportRequest(list_number=26).parity == "even"
    assert ReportRequest(list_number=27).parity == "odd"
    assert ReportRequest().parity == ""


# --- таблица дисциплин ----------------------------------------------------
def test_catalog_has_itivp_mbp_and_generic_fallback():
    catalog = SubjectCatalog.load()
    assert catalog.find("ИТиВП").id == "itivp"
    assert catalog.find("моделирование бизнес-процессов").id == "mbp"
    assert catalog.find("Неизвестный предмет") is None
    assert catalog.resolve("Неизвестный предмет").id == "generic"
    assert catalog.template_name(catalog.find("МБП"), "lab") == "mbp_lab"
    assert catalog.template_name(catalog.resolve("x"), "lab") == "lab_report"
    assert catalog.total_questions(catalog.find("МБП")) == 10
    assert catalog.total_questions(catalog.find("ИТиВП")) == 30


def test_catalog_is_extended_by_user_file(tmp_path):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "subjects.yaml").write_text(
        yaml.safe_dump({"subjects": [{"id": "ooad", "title": "Объектно-ориентированный анализ", "aliases": ["ООАП"], "templates": {"lab": "mbp_lab"}}]}, allow_unicode=True),
        encoding="utf-8",
    )
    catalog = SubjectCatalog.load()
    assert catalog.find("ООАП").id == "ooad"
    assert catalog.find("МБП") is not None


def test_every_template_in_catalog_exists_and_loads():
    catalog = SubjectCatalog.load()
    names = set(catalog.default_templates.values())
    for subject in catalog.choices():
        names |= set(subject.templates.values())
    for name in names:
        assert structure_loader(name)["sections"]


# --- мастер ---------------------------------------------------------------
def test_wizard_interactive_asks_everything_and_confirms_initials_and_questions():
    prompter, seen = scripted(
        [
            "2",  # вид: практическое занятие
            "1",  # дисциплина: ИТиВП
            "3",  # номер работы
            "Промежуточные обработчики",  # тема
            "Гончаревич А. Л.",  # проверяющий
            FULL_NAME,  # студент
            "",  # подтверждение инициалов (по умолчанию да)
            "",  # подпись «Выполнил»
            "320604",  # группа
            "113",  # вариант
            "26",  # номер в списке
            "",  # нужны ответы (по умолчанию да)
            "",  # вопросов в списке (30)
            "",  # подтвердить n-1, n, n+1
            "н",  # репозиторий
        ]
    )
    wizard = ReportWizard(SubjectCatalog.load(), prompter, lambda work: {})
    request = run_wizard(wizard, {}, True)
    assert request.work_type == "practical" and request.subject == "itivp"
    assert request.student == "К. А. Хаджинова" and request.teacher == "А. Л. Гончаревич"
    assert request.control_questions == [25, 26, 27] and request.control_total == 30
    assert request.variant == "113" and request.list_number == 26
    assert any("Вид работы" in line for line in seen) and any("n-1, n, n+1" in line for line in seen)


def test_wizard_manual_questions_when_auto_rule_is_declined():
    prompter, _ = scripted(["1", "2", "1", "Тема", "Русак Т. В.", "А. Б. Иванова", "", "г", "1", "5", "", "", "н", "5-7", "н"])
    wizard = ReportWizard(SubjectCatalog.load(), prompter, lambda work: {})
    request = wizard.collect({}, True)
    assert request.work_type == "lab" and request.subject == "mbp"
    assert request.control_questions == [5, 6, 7]


def test_noninteractive_uses_flags_and_profile_values_and_reports_missing():
    given = {"work_type": "lab", "subject": "МБП", "student": FULL_NAME, "group": "320604", "topic": "Тема", "list_number": 10}
    wizard = ReportWizard(SubjectCatalog.load(), Prompter(interactive=False), lambda work: {"teacher": "Русак Т. В.", "year": "2026"})
    request = run_wizard(wizard, given, False)
    assert request.control_questions == [1, 9, 10] and request.control_total == 10
    assert request.teacher == "Т. В. Русак" and request.year == "2026"
    with pytest.raises(ValueError, match="группа"):
        run_wizard(wizard, {"work_type": "lab", "topic": "t", "student": "Иванов И. И."}, False)


def test_controls_can_be_declined_and_explicit_questions_win():
    wizard = ReportWizard(SubjectCatalog.load(), Prompter(interactive=False), lambda work: {})
    base = {"work_type": "practical", "student": "Иванов И. И.", "group": "1", "topic": "t", "list_number": 26}
    assert wizard.collect({**base, "controls": False}, False).control_questions == []
    assert wizard.collect({**base, "control_questions": "9-11"}, False).control_questions == [9, 10, 11]
    assert wizard.collect({**base, "work_type": "essay"}, False).control_questions == []


def test_profile_store_keeps_teacher_per_work_type_and_skips_per_work_fields(tmp_path):
    store = WizardProfileStore(tmp_path / "p.yaml")
    store.save(ReportRequest(work_type="lab", teacher="Т. В. Русак", student="К. А. Хаджинова", group="1", topic="Тема", control_questions=[1, 2, 3], work_number="2"))
    store.save(ReportRequest(work_type="practical", teacher="А. Л. Гончаревич", student="К. А. Хаджинова", group="1", topic="Другая"))
    assert store.defaults_for("lab")["teacher"] == "Т. В. Русак"
    assert store.defaults_for("practical")["teacher"] == "А. Л. Гончаревич"
    saved = store.load()
    assert "topic" not in saved and "control_questions" not in saved and "work_number" not in saved
    text = (tmp_path / "p.yaml").read_text(encoding="utf-8")
    assert "Ксения" not in text and "sk-" not in text


def test_read_request_file_picks_teacher_for_work_type(tmp_path):
    path = tmp_path / "me.yaml"
    path.write_text(yaml.safe_dump({"work_type": "lab", "teachers": {"lab": "Т. В. Русак", "practical": "А. Л. Гончаревич"}}, allow_unicode=True), encoding="utf-8")
    assert read_request_file(path)["teacher"] == "Т. В. Русак"
    with pytest.raises(FileNotFoundError):
        read_request_file(tmp_path / "none.yaml")


# --- подготовка работы по виду -------------------------------------------
def request_for(work_type, **extra):
    base = dict(work_type=work_type, subject="generic", student=FULL_NAME, group="320604", topic="Тема", list_number=26, year="2026")
    return ReportRequest(**{**base, **extra}).normalized()


@pytest.mark.parametrize("work_type", ["lab", "practical", "coursework", "thesis", "essay"])
def test_prepare_work_for_each_work_type(work_type):
    request = request_for(work_type)
    prepared = prepare_work(request, SubjectCatalog.load(), structure_loader)
    meta, titles = prepared.meta, [s["title"] for s in prepared.structure["sections"]]
    assert meta["work_type"] == work_type and meta["student"] == "К. А. Хаджинова" and meta["year"] == "2026"
    assert meta["document_type"] == WORK_TYPES[work_type].document_type
    if work_type in ("lab", "practical"):
        assert meta["layout"] == "strict" and "Цель работы" in titles and "Заключение" in titles and "Выводы" not in titles
        assert "Ответы на контрольные вопросы" in titles and meta["control_questions"] == [25, 26, 27]
        assert "25, 26, 27" in prepared.brief
    else:
        assert "layout" not in meta and "Ответы на контрольные вопросы" not in titles
    if work_type == "thesis":
        assert titles[0] == "Реферат"
    if work_type == "essay":
        assert meta["document_type"] == "РЕФЕРАТ"


def test_prepare_work_uses_subject_template_and_parity_note():
    request = request_for("practical", subject="itivp", variant="113")
    prepared = prepare_work(request, SubjectCatalog.load(), structure_loader)
    assert "Интернет" in prepared.structure["name"]
    assert "в таблицу базы данных" in prepared.brief
    odd = prepare_work(request_for("practical", subject="itivp", list_number=27), SubjectCatalog.load(), structure_loader)
    assert "в файл" in odd.brief and odd.meta["control_questions"] == [26, 27, 28]


def test_prepare_work_options_drop_and_add_sections():
    request = request_for("lab", controls=False, screenshots=False, listings=True, repo_link=True, repo_url="https://example.org/r", repo_branch="lab1")
    prepared = prepare_work(request, SubjectCatalog.load(), structure_loader)
    assert not any(s.get("rules") == "answers" for s in prepared.structure["sections"])
    assert all("figures" not in s for s in prepared.structure["sections"])
    assert prepared.structure["sections"][-1]["appendix"] is True
    assert "https://example.org/r" in prepared.brief and "lab1" in prepared.brief and "control_questions" not in prepared.meta


# --- команда new и сборка ------------------------------------------------
def run_new(tmp_path, *flags):
    project = tmp_path / "work"
    code = cli.main(["new", str(project), "--yes", *flags])
    return code, project


def test_new_noninteractive_writes_files_and_saves_profile(tmp_path):
    code, project = run_new(
        tmp_path, "--work-type", "лабораторная", "--subject", "МБП", "--student", FULL_NAME, "--teacher", "Русак Т. В.",
        "--group", "320604", "--variant", "9", "--list-number", "26", "--topic", "Анализ", "--work-number", "1",
    )
    assert code == 0
    for name in ("meta.yaml", "brief.md", "structure.yaml", "request.yaml", "sources.txt"):
        assert (project / name).is_file()
    meta = yaml.safe_load((project / "meta.yaml").read_text(encoding="utf-8"))
    assert meta["student"] == "К. А. Хаджинова" and meta["variant"] == "9" and meta["work_kind"] == "по лабораторной работе №1"
    assert yaml.safe_load((project / "request.yaml").read_text(encoding="utf-8"))["control_questions"] == [5, 6, 7]
    assert WizardProfileStore().defaults_for("lab")["teacher"] == "Т. В. Русак"


def test_new_from_profile_file_and_flags_override(tmp_path):
    profile = tmp_path / "me.yaml"
    profile.write_text(
        yaml.safe_dump({"work_type": "practical", "subject": "itivp", "student": FULL_NAME, "group": "320604", "topic": "Из файла", "list_number": 26}, allow_unicode=True),
        encoding="utf-8",
    )
    code, project = run_new(tmp_path, "--profile", str(profile), "--topic", "Из флага", "--no-save-profile")
    assert code == 0
    assert yaml.safe_load((project / "meta.yaml").read_text(encoding="utf-8"))["title"] == "Из флага"
    assert WizardProfileStore().load() == {}


def test_new_without_required_values_fails_cleanly(tmp_path, capsys):
    code, _ = run_new(tmp_path, "--work-type", "lab")
    assert code == 1 and "Не заданы обязательные значения" in capsys.readouterr().err


def test_web_form_builds_wizard_arguments(tmp_path, monkeypatch):
    monkeypatch.setenv(web.PROJECTS_ENV, str(tmp_path / "projects"))
    argv = web.build_arguments({"action": "init", "name": "pz1", "type": "practical", "title": "Тема", "student": FULL_NAME, "group": "1", "list_number": "26"})
    assert argv[0] == "new" and "--yes" in argv and argv[argv.index("--work-type") + 1] == "practical"
    assert argv[argv.index("--list-number") + 1] == "26"
    legacy = web.build_arguments({"action": "init", "name": "k1", "type": "coursework", "title": "Тема"})
    assert legacy[0] == "init"


# --- языковые правила и линтер ------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [("Мы выполнили работу", ["мы"]), ("Вы видите результат", ["вы"]), ("Я проверил", ["я"]), ("Выполнено в срок", [])],
)
def test_forbidden_pronouns(text, expected):
    assert language.find_forbidden_pronouns(text) == expected


def test_past_be_ordinals_latin_and_code_are_distinguished():
    assert language.find_past_be("Работа была выполнена, результаты были получены") == ["была", "были"]
    assert language.find_past_be("Выполнялось быстро; в `было` кода") == []
    assert language.find_digit_ordinals("в 2-м разделе и 1-го пункта") == ["1-го", "2-м"]
    assert language.find_latin_words("Использован middleware и `middleware.js`, Express") == ["middleware"]
    assert language.is_all_capitals("ХОД РАБОТЫ") and not language.is_all_capitals("Ход работы") and not language.is_all_capitals("ЭВМ")
    assert language.has_empty_lines_run("а\n\n\n\nб") and not language.has_empty_lines_run("а\n\nб")


def blocks(*items):
    return [Block(Kind.HEADING, text=t, level=1, numbered=n, source="a.md") if k == "h" else Block(Kind.PARAGRAPH, text=t, source="a.md") for k, t, n in items]


def messages(issues):
    return " | ".join(str(i) for i in issues)


def test_lint_applies_language_rules_to_reports():
    lab = {"work_type": "lab", "language": "ru", "ordinal_style": "words"}
    doc = blocks(("h", "ХОД РАБОТЫ", True), ("p", "Мы выполнили работу, она была сложной. В 2-м разделе показан middleware.", None), ("h", "Выводы", False))
    text = messages(check_blocks(doc, lab))
    assert "«я», «мы», «вы»" in text and "«был», «была»" in text and "прописными" in text
    assert "2-м" in text and "Латиница" in text and "Заключение" in text


def test_lint_levels_differ_by_work_type():
    doc = blocks(("h", "ВВЕДЕНИЕ", False), ("p", "Рассмотрена тема.", None))
    assert "прописными" in messages(check_blocks(doc, {"work_type": "essay", "language": "ru"}))
    assert "прописными" not in messages(check_blocks(doc, {"work_type": "coursework", "language": "ru"}))
    assert "прописными" not in messages(check_blocks(doc, None))
    digits = blocks(("p", "В 2-м разделе показан результат.", None))
    assert "2-м" not in messages(check_blocks(digits, {"work_type": "lab", "language": "ru", "ordinal_style": "digits"}))
    english = blocks(("p", "We checked the result, it was fine.", None))
    assert "мы" not in messages(check_blocks(english, {"work_type": "lab", "language": "en"})).lower()


def test_lint_goal_must_be_numbered_in_reports():
    doc = blocks(("h", "Цель работы", False), ("p", "Текст.", None))
    assert "нумеруется («" in messages(check_blocks(doc, {"work_type": "practical", "language": "ru"}))
    assert "нумеруется («" not in messages(check_blocks(doc, {"work_type": "coursework", "language": "ru"}))


def test_project_lint_flags_empty_paragraphs_in_source(tmp_path):
    code, project = run_new(tmp_path, "--work-type", "lab", "--student", "Иванов И. И.", "--group", "1", "--topic", "Т", "--controls", "--list-number", "2")
    assert code == 0
    (project / "content" / "01_goal.md").write_text("# Цель работы\n\n\n\nТекст.\n", encoding="utf-8")
    assert cli.main(["lint", str(project)]) == 1


def test_docx_audit_reports_stop_words_empty_paragraphs_and_capitals(tmp_path):
    document = Document()
    document.add_heading("ХОД РАБОТЫ", 1)
    document.add_paragraph("Мы проверили результат, он был верным, и все проверки выполнены в полном объёме по заданию варианта. " * 3)
    document.add_paragraph("")
    path = tmp_path / "bad.docx"
    document.save(path)
    text = messages(DocxFormatService().audit(path))
    assert "«я», «мы», «вы»" in text and "пустых абзацев" in text and "прописными" in text


# --- образцы по каждому виду работы -------------------------------------
def load_sample_script():
    path = Path(__file__).resolve().parents[1] / "scripts" / "sample_reports.py"
    spec = importlib.util.spec_from_file_location("sample_reports", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["sample_reports"] = module
    spec.loader.exec_module(module)
    return module


def test_sample_reports_for_every_work_type_pass_lint_and_build(tmp_path):
    results = load_sample_script().run(tmp_path / "samples")
    assert set(results) == {"lab-mbp", "pz-itivp", "course", "thesis", "essay"}
    assert all(problems == 0 and built == 1 for problems, built in results.values())
    docx = tmp_path / "samples" / "pz-itivp" / "output" / "note.docx"
    assert not [i for i in DocxFormatService().audit(docx) if i.is_error]
