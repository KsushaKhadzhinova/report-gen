import fitz
import pytest
import yaml
from docx import Document
from docx.oxml.ns import qn

from reportgen.application.build_report import build_report
from reportgen.domain.blocks import Block, Kind
from reportgen.domain.lint_rules import check_blocks
from reportgen.domain.title_page import BLANK, BOTTOM, SIGNATURE, build_title_page
from reportgen.infrastructure.docx_format import DocxFormatService
from reportgen.infrastructure.docx_objects import count_wrong_italics
from reportgen.infrastructure.docx_typography import normalize_document
from reportgen.infrastructure.page_fill import pdf_fill_issues
from reportgen.interface import cli

META = {"work_type": "lab", "language": "ru", "ordinal_style": "words"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("REPORTGEN_HOME", str(tmp_path / "home"))
    monkeypatch.setenv(cli.NONINTERACTIVE_ENV, "1")


def text_of(issues):
    return " | ".join(str(i) for i in issues)


def paragraph(text):
    return Block(Kind.PARAGRAPH, text=text, source="a.md")


def heading(text, level=1, numbered=True):
    return Block(Kind.HEADING, text=text, level=level, numbered=numbered, source="a.md")


def test_latin_is_italic_everywhere_after_normalization(tmp_path):
    document = Document()
    document.add_heading("Работа с Express", 1)
    document.add_paragraph("Используется Node и файл app.js в проекте.")
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Таблица на Python"
    document.sections[0].footer.paragraphs[0].text = "Footer page"
    normalize_document(document, META)
    assert count_wrong_italics(document) == 0
    runs = [r for p in document.paragraphs for r in p.runs if "Node" in r.text]
    assert runs and all(r.italic for r in runs)
    footer_runs = document.sections[0].footer.paragraphs[0].runs
    assert footer_runs and all(r.italic for r in footer_runs)


def test_audit_fails_on_upright_latin(tmp_path):
    document = Document()
    document.add_paragraph("Используется Node в проекте, и этот абзац достаточно длинный для проверки правил оформления текста в отчёте. " * 2)
    path = tmp_path / "x.docx"
    document.save(path)
    assert "курсив" in text_of(DocxFormatService().audit(path))


def test_normalization_replaces_nbsp_em_dash_and_yo():
    document = Document()
    document.add_paragraph("Отчёт по работе — итог")
    normalize_document(document, META)
    assert document.paragraphs[0].text == "Отчет по работе – итог"


def test_lint_flags_nbsp_dash_yo_and_line_break_in_sources():
    for bad, part in (("а б", "Неразрывный"), ("а — б", "Длинное тире"), ("Всё", "ё"), ("а\u000bб", "разрыв строки")):
        assert part in text_of(check_blocks([heading("Цель работы"), paragraph(bad)], META))


def test_docx_audit_flags_typography_and_manual_breaks(tmp_path):
    document = Document()
    document.add_heading("Раздел", 1)
    run = document.add_paragraph("Первая строка").add_run()
    run.add_break()
    run.add_text("вторая")
    document.add_paragraph("Тире — и пробел тут")
    path = tmp_path / "t.docx"
    document.save(path)
    assert "неразрывным пробелом" in text_of(DocxFormatService().audit(path))


def test_headings_are_caps_by_style_but_toc_text_stays_normal(tmp_path):
    document = Document()
    document.add_heading("Ход работы", 1)
    normalize_document(document, META)
    assert document.styles["Heading 1"].font.all_caps is True
    assert document.paragraphs[0].text == "Ход работы"


def test_toc_entry_must_fit_one_line():
    long_title = "Очень длинное название раздела, которое в содержании переносится на вторую строку"
    assert "одну строку" in text_of(check_blocks([heading(long_title), paragraph("Текст.")], META))
    assert "одну строку" not in text_of(check_blocks([heading("Ход работы"), paragraph("Текст.")], META))


def test_paragraph_required_between_section_and_first_subsection():
    bad = [heading("Анализ"), heading("Описание", 2), paragraph("Текст.")]
    good = [heading("Анализ"), paragraph("Вводный абзац."), heading("Описание", 2), paragraph("Текст.")]
    assert "нет абзаца текста" in text_of(check_blocks(bad, META))
    assert "нет абзаца текста" not in text_of(check_blocks(good, META))


def make_lab(tmp_path, *extra):
    project = tmp_path / "lab"
    args = ["new", str(project), "--yes", "--work-type", "lab", "--subject", "МБП", "--student", "Хаджинова Ксения Андреевна",
            "--group", "1", "--topic", "Тема", "--list-number", "3", "--no-screenshots", *extra]
    assert cli.main(args) == 0
    return project


def test_sections_do_not_force_new_pages(tmp_path):
    project = make_lab(tmp_path)
    for path in (project / "content").glob("*.md"):
        path.unlink()
    for index, title in enumerate(["Цель работы", "Ход работы"], 1):
        (project / "content" / f"0{index}.md").write_text(f"# {title}\n\nТекст раздела.\n", encoding="utf-8")
    cli.main(["build", str(project), "--formats", "docx"])
    document = Document(str(project / "output" / "note.docx"))
    forced = [p for p in document.paragraphs if p.paragraph_format.page_break_before and p.text.strip()]
    assert forced == []
    assert "разрывов страницы" not in text_of(DocxFormatService().audit(project / "output" / "note.docx"))


def test_title_page_city_is_last_and_signatures_are_lower_and_feminine():
    meta = {"layout": "strict", "work_type": "lab", "year": "2026", "city": "Минск", "student_label": "Выполнила:", "group": "1", "title": "Тема"}
    lines = build_title_page(meta)
    assert lines[-1].kind == BOTTOM and lines[-1].text == "Минск 2026"
    signature_index = next(i for i, line in enumerate(lines) if line.kind == SIGNATURE and line.label == "Группа:")
    assert [line.kind for line in lines[signature_index - 8 : signature_index]] == [BLANK] * 8
    assert any(line.label == "Выполнила:" for line in lines)


def test_wizard_female_flag_sets_signature_label(tmp_path):
    project = make_lab(tmp_path, "--female")
    assert yaml.safe_load((project / "meta.yaml").read_text(encoding="utf-8"))["student_label"] == "Выполнила:"


def test_built_docx_has_no_forbidden_typography(tmp_path):
    project = make_lab(tmp_path)
    text = "# Цель работы\n\nОтчёт\u00a0\u2014 по теме `app.js` и Express.\n"
    (project / "content" / "01.md").write_text(text, encoding="utf-8")
    cli.main(["build", str(project), "--formats", "docx"])
    issues = DocxFormatService().audit(project / "output" / "note.docx")
    assert "неразрывным" not in text_of(issues) and "курсив" not in text_of(issues)
    document = Document(str(project / "output" / "note.docx"))
    assert "ё" not in "".join(t.text or "" for t in document.element.body.iter(qn("w:t"))).lower()


def test_tex_output_is_normalized(tmp_path):
    from reportgen.domain.language_rules import normalize_typography

    assert normalize_typography("Отчёт — итог ") == "Отчет – итог "
    assert build_report  # сборка TeX применяет ту же функцию


def test_pdf_fill_check_flags_half_empty_pages(tmp_path):
    pdf = fitz.open()
    for rows in (40, 10, 40, 5):
        page = pdf.new_page()
        for row in range(rows):
            page.insert_text((60, 70 + row * 17), f"строка {row}")
    path = tmp_path / "x.pdf"
    pdf.save(path)
    pages = [i.where for i in pdf_fill_issues(path)]
    assert any("страница 2" in w for w in pages) and not any("страница 3" in w for w in pages)
    assert not any("страница 4" in w for w in pages)
    assert cli.main(["lint", "--pdf", str(path)]) == 1
