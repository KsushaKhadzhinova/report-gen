"""DOCX в строгом оформлении (meta.yaml: layout: strict). Правила описаны в reportgen.domain.strict_layout."""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt
from PIL import Image

from reportgen.domain import enterprise_standard as standard
from reportgen.domain import strict_layout as strict
from reportgen.domain.blocks import Block, Kind
from reportgen.domain.title_page import BOTTOM, CENTER, FIELD, SIGNATURE, build_title_page
from reportgen.infrastructure import docx_renderer as base
from reportgen.infrastructure.docx_typography import normalize_document
from reportgen.infrastructure.safe_paths import resolve_inside

GAP_PT = float(standard.LINE_SPACING_PT)
FIGURE_MAX_HEIGHT_CM = 21.0
ROTATED_MAX_WIDTH_CM = 14.2
ROTATED_MAX_HEIGHT_CM = 24.0
ROTATED_CAPTION_CM = 1.4


class _Flow:
    """Поток документа: где нужна пробельная строка и где начинается страница.

    Пробельная строка делается отступом абзаца, а не пустым абзацем, поэтому она не может оказаться первой на странице.
    """

    def __init__(self) -> None:
        self.gap = False
        self.page_break = False

    def place(self, paragraph, own_gap: bool = False) -> None:
        fmt = paragraph.paragraph_format
        if self.page_break:
            fmt.page_break_before = True
            fmt.space_before = Pt(0)
        elif self.gap or own_gap:
            fmt.space_before = Pt(GAP_PT)
        self.gap = False
        self.page_break = False


def _anchor_paragraph(doc, flow: _Flow) -> None:
    """Крошечный абзац, начинающий новую страницу для таблицы (page_break_before у таблицы не работает)."""
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.page_break_before = True
    paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    paragraph.paragraph_format.line_spacing = Pt(1)
    run = paragraph.add_run()
    run.font.size = Pt(1)
    flow.page_break = False
    flow.gap = False


def _heading(doc, block: Block, flow: _Flow, first: bool) -> None:
    if block.level == 1:
        flow.page_break = block.appendix   # страницы заполнены: новая страница только у приложений, разделы идут подряд
    paragraph = doc.add_paragraph(style=f"Heading {block.level}")
    label = f"{block.number} " if block.number else ""
    title = f"Приложение {block.number} (обязательное) {block.text}" if block.appendix else f"{label}{block.text}"
    paragraph.add_run(title).bold = True
    if block.level == 1 and (block.appendix or (not block.numbered and strict.heading_centered(block.text))):
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    else:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        paragraph.paragraph_format.first_line_indent = Cm(standard.PARAGRAPH_INDENT_CM)
    flow.place(paragraph, own_gap=not first)


def _code(doc, block: Block) -> None:
    """Листинг без пустого абзаца после него: отступ задаётся интервалом после последней строки."""
    if block.caption:
        caption = doc.add_paragraph()
        caption.paragraph_format.keep_with_next = True
        caption.add_run(standard.listing_caption(block.number, block.caption))
    last = None
    for line in block.text.splitlines() or [""]:
        last = doc.add_paragraph(line, style=standard.LISTING_STYLE)
    last.paragraph_format.space_after = Pt(standard.LINE_SPACING_PT)


def _body(doc, text: str, flow: _Flow):
    paragraph = base._body(doc, text)
    flow.place(paragraph)
    return paragraph


def _caption(doc, text: str, flow: _Flow, keep: bool = True, center: bool = False):
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.LEFT
    paragraph.paragraph_format.keep_with_next = keep
    paragraph.add_run(text)
    return paragraph


def _set_cant_split(row) -> None:
    properties = row._tr.get_or_add_trPr()
    properties.append(OxmlElement("w:cantSplit"))


def _mark_header(row) -> None:
    properties = row._tr.get_or_add_trPr()
    properties.append(OxmlElement("w:tblHeader"))


def _table(doc, block: Block, flow: _Flow) -> None:
    rows = block.rows
    columns = max(len(r) for r in rows)
    for index, chunk in enumerate(strict.table_chunks(rows, columns)):
        title = standard.table_caption(block.number, block.caption) if index == 0 else strict.continuation_title(block.number)
        if index == 0 and not block.caption:
            title = ""
        if title:
            caption = _caption(doc, title, flow)
            flow.place(caption, own_gap=True)
        table = doc.add_table(rows=len(chunk), cols=columns)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        base._set_cell_borders(table)
        last = len(chunk) - 1
        for r, row in enumerate(chunk):
            _set_cant_split(table.rows[r])
            if r == 0:
                _mark_header(table.rows[r])
            for c in range(columns):
                cell = table.cell(r, c)
                cell.width = Mm(strict.TEXT_WIDTH_MM / columns)
                cell.text = ""
                paragraph = cell.paragraphs[0]
                text = row[c] if c < len(row) else ""
                centered = r == 0 or strict.is_short_cell(text)
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if centered else WD_ALIGN_PARAGRAPH.LEFT
                paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
                paragraph.paragraph_format.keep_with_next = r != last
                run = paragraph.add_run(text)
                run.font.size = Pt(12)
                run.bold = False
        flow.gap = True


def _fit(width_px: int, height_px: int, max_w_cm: float, max_h_cm: float) -> float:
    scale = min(max_w_cm / width_px, max_h_cm / height_px)
    return width_px * scale


def _figure(doc, block: Block, base_dir: Path, out_dir: Path, flow: _Flow) -> None:
    path = resolve_inside(base_dir, block.path)
    caption_text = standard.figure_caption(block.number, block.caption)
    if path is None:
        paragraph = doc.add_paragraph(f"[нет файла: {block.path}]")
        flow.place(paragraph, own_gap=True)
        flow.gap = True
        return
    with Image.open(path) as image:
        width, height = image.size
    if strict.is_wide(width, height):
        _rotated_figure(doc, path, width, height, caption_text, out_dir, flow)
        return
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    paragraph.add_run().add_picture(str(path), width=Cm(_fit(width, height, base.FIGURE_MAX_WIDTH_CM, FIGURE_MAX_HEIGHT_CM)))
    flow.place(paragraph, own_gap=True)
    _caption(doc, caption_text, flow, keep=False, center=True)
    flow.gap = True


def _rotated_figure(doc, path: Path, width: int, height: int, caption_text: str, out_dir: Path, flow: _Flow) -> None:
    """Широкий рисунок: отдельная страница, рисунок повёрнут на -90°, подпись справа читается снизу вверх."""
    rotated_dir = out_dir / "rotated"
    rotated_dir.mkdir(parents=True, exist_ok=True)
    target = rotated_dir / f"{path.stem}_r90.png"
    with Image.open(path) as image:
        image.transpose(Image.ROTATE_90).save(target)
    _anchor_paragraph(doc, flow)
    table = doc.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    row = table.rows[0]
    row.height = Cm(ROTATED_MAX_HEIGHT_CM)
    row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    _set_cant_split(row)
    picture_cell, caption_cell = row.cells
    picture_cell.width = Cm(ROTATED_MAX_WIDTH_CM)
    caption_cell.width = Cm(ROTATED_CAPTION_CM)
    picture_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    paragraph = picture_cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rotated_w, rotated_h = height, width
    paragraph.add_run().add_picture(str(target), width=Cm(_fit(rotated_w, rotated_h, ROTATED_MAX_WIDTH_CM, ROTATED_MAX_HEIGHT_CM - 0.5)))
    properties = caption_cell._tc.get_or_add_tcPr()
    direction = OxmlElement("w:textDirection")
    direction.set(qn("w:val"), "btLr")
    properties.append(direction)
    caption_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    caption_paragraph = caption_cell.paragraphs[0]
    caption_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption_paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    caption_paragraph.add_run(caption_text).font.size = Pt(14)
    flow.page_break = True


def _frame_bottom(paragraph, width_mm: float) -> None:
    properties = paragraph._p.get_or_add_pPr()
    frame = OxmlElement("w:framePr")
    frame.set(qn("w:w"), str(int(width_mm / 25.4 * 1440)))
    frame.set(qn("w:hSpace"), "0")
    frame.set(qn("w:wrap"), "around")
    frame.set(qn("w:vAnchor"), "margin")
    frame.set(qn("w:hAnchor"), "margin")
    frame.set(qn("w:yAlign"), "bottom")
    properties.insert(0, frame)


def _title_page(doc, meta: dict, flow: _Flow) -> None:
    text_width = 210 - standard.MARGIN_LEFT_MM - standard.MARGIN_RIGHT_MM
    for line in build_title_page(meta):
        paragraph = doc.add_paragraph()
        if line.kind == BOTTOM:
            _frame_bottom(paragraph, text_width)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.add_run(line.text)
            continue
        paragraph.paragraph_format.keep_together = True
        if line.kind == CENTER:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.add_run(line.text).bold = line.bold
        elif line.kind == FIELD:
            paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(base.TITLE_FIELD_TAB_CM))
            paragraph.add_run(f"{line.label}\t{line.text}" if not line.label.endswith(":") else f"{line.label} {line.text}")
        elif line.kind == SIGNATURE:
            paragraph.paragraph_format.tab_stops.add_tab_stop(Mm(text_width), WD_TAB_ALIGNMENT.RIGHT)
            paragraph.add_run(f"{line.label}\t{line.text}")
    flow.page_break = True


class StrictDocxRenderer:
    def render(self, blocks: list[Block], meta: dict, base_dir: Path, output: Path) -> Path:
        doc = Document()
        base._configure_styles(doc)
        base._configure_listing_style(doc)
        base._configure_page(doc)
        base._page_number_footer(doc)
        flow = _Flow()
        has_title = meta.get("title_page", True)
        if has_title:
            _title_page(doc, meta, flow)
        first = not has_title
        for block in blocks:
            self._render_block(doc, block, base_dir, output.parent, flow, first)
            first = False
        base._request_field_update(doc)
        output.parent.mkdir(parents=True, exist_ok=True)
        normalize_document(doc, meta)
        doc.save(output)
        return output

    @staticmethod
    def _render_block(doc, block: Block, base_dir: Path, out_dir: Path, flow: _Flow, first: bool) -> None:
        if block.kind is Kind.HEADING:
            _heading(doc, block, flow, first)
        elif block.kind is Kind.PARAGRAPH:
            _body(doc, block.text, flow)
        elif block.kind is Kind.LIST:
            for line in standard.list_items(block.items):
                _body(doc, line, flow)
        elif block.kind is Kind.FIGURE:
            _figure(doc, block, base_dir, out_dir, flow)
        elif block.kind is Kind.TABLE:
            _table(doc, block, flow)
        elif block.kind is Kind.CODE:
            _code(doc, block)
