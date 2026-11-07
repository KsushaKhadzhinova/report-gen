"""LaTeX в строгом оформлении (meta.yaml: layout: strict). Правила описаны в reportgen.domain.strict_layout."""
from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image

from reportgen.domain import enterprise_standard as standard
from reportgen.domain import strict_layout as strict
from reportgen.domain.blocks import Block, Kind
from reportgen.domain.title_page import BLANK, BOTTOM, CENTER, FIELD, build_title_page
from reportgen.infrastructure import tex_renderer as base
from reportgen.infrastructure.safe_paths import resolve_inside

EXTRA = r"""\widowpenalty=10000
\clubpenalty=10000
\displaywidowpenalty=10000
\setlength{\floatsep}{18pt plus 2pt minus 2pt}
\setlength{\textfloatsep}{18pt plus 2pt minus 2pt}
\setlength{\intextsep}{18pt plus 2pt minus 2pt}
\setcounter{topnumber}{3}
\setcounter{bottomnumber}{3}
\setcounter{totalnumber}{5}
\renewcommand{\topfraction}{0.95}
\renewcommand{\bottomfraction}{0.95}
\renewcommand{\textfraction}{0.05}
\renewcommand{\floatpagefraction}{0.7}
\newcommand{\needsp}[1]{\par\ifdim\pagegoal<\maxdimen\dimen0=\pagegoal\advance\dimen0 by -\pagetotal\ifdim\dimen0<#1\relax\vfil\penalty-10000\fi\fi}
\renewcommand{\reportchapter}[2]{\par\addvspace{\baselineskip}\needsp{4\baselineskip}\noindent\hspace{\parindent}\textbf{#1 #2}\par\nobreak\vspace{\baselineskip}\nobreak\addcontentsline{toc}{section}{#1 #2}}
\renewcommand{\reportplain}[1]{\par\addvspace{\baselineskip}\needsp{4\baselineskip}\begin{center}\textbf{#1}\end{center}\nobreak\vspace{\baselineskip}\nobreak\addcontentsline{toc}{section}{#1}}
\newcommand{\reportplainleft}[1]{\par\addvspace{\baselineskip}\needsp{4\baselineskip}\noindent\hspace{\parindent}\textbf{#1}\par\nobreak\vspace{\baselineskip}\nobreak\addcontentsline{toc}{section}{#1}}
\renewcommand{\reportsection}[2]{\par\addvspace{\baselineskip}\needsp{4\baselineskip}\noindent\hspace{\parindent}\textbf{#1 #2}\par\nobreak\vspace{\baselineskip}\nobreak\addcontentsline{toc}{subsection}{#1 #2}}
\renewcommand{\reportsubsection}[2]{\par\addvspace{\baselineskip}\needsp{4\baselineskip}\noindent\hspace{\parindent}\textbf{#1 #2}\par\nobreak\vspace{\baselineskip}\nobreak}
"""


def _preamble() -> str:
    return base._preamble().replace(r"\begin{document}", EXTRA + r"\begin{document}")


def _title_line(line) -> str:
    if line.kind == BLANK:
        return r"\vspace{\baselineskip}"
    text = base.inline(line.text)
    if line.kind == BOTTOM:
        return r"\vfill" + "\n" + text + r"\par"
    if line.kind == CENTER:
        return (r"\textbf{%s}" % text if line.bold else text) + r"\par"
    if line.kind == FIELD:
        return r"\noindent %s\hspace{1em}%s\par" % (base.inline(line.label), text)
    return r"\noindent %s\hfill %s\par" % (base.inline(line.label), text)


def _title_page(meta: dict) -> str:
    body = "\n".join(_title_line(line) for line in build_title_page(meta))
    return "\\begin{titlepage}\n\\centering\n" + body + "\n\\end{titlepage}"


def _heading(block: Block) -> str:
    title = base.escape(block.text)
    if block.appendix:
        return rf"\reportappendix{{{block.number}}}{{{title}}}"
    if block.level == 1 and not block.numbered:
        return rf"\reportplain{{{title}}}" if strict.heading_centered(block.text) else rf"\reportplainleft{{{title}}}"
    command = {1: "reportchapter", 2: "reportsection", 3: "reportsubsection"}[block.level]
    return rf"\{command}{{{block.number}}}{{{title}}}"


def _table(block: Block) -> str:
    rows = block.rows
    columns = max(len(r) for r in rows)
    out = []
    for index, chunk in enumerate(strict.table_chunks(rows, columns)):
        title = standard.table_caption(block.number, block.caption) if index == 0 else strict.continuation_title(block.number)
        if index == 0 and not block.caption:
            title = ""
        wexpr = r"\dimexpr(\textwidth-%.1fpt)/%d-8pt\relax" % ((columns + 1) * 0.4, columns)
        spec = "|" + "|".join([r">{\raggedright\arraybackslash}p{" + wexpr + "}"] * columns) + "|"
        out.append(r"\begin{table}[htbp]")
        out.append(r"\noindent\begin{minipage}{\textwidth}\setlength{\tabcolsep}{4pt}")
        if title:
            out.append(r"\noindent " + base.escape(title) + r"\par\nopagebreak\vspace{2pt}")
        out.append(r"{\small\noindent\begin{tabular}{%s}" % spec)
        out.append(r"\hline")
        for r, row in enumerate(chunk):
            cells = []
            for c in range(columns):
                text = row[c] if c < len(row) else ""
                tex = base.inline(text)
                if r == 0 or strict.is_short_cell(text):
                    bar = "|" if c == 0 else ""
                    tex = r"\multicolumn{1}{%s>{\centering\arraybackslash}p{%s}|}{%s}" % (bar, wexpr, tex)
                cells.append(tex)
            out.append(" & ".join(cells) + r" \\ \hline")
        out.append(r"\end{tabular}}")
        out.append(r"\end{minipage}")
        out.append(r"\end{table}")
    return "\n".join(out)


def _figure(block: Block, build_dir: Path, base_dir: Path, counter: int) -> str:
    source = resolve_inside(base_dir, block.path)
    if source is None:
        return rf"\noindent\textit{{[нет файла: {base.escape(block.path)}]}}\par"
    target_dir = build_dir / "figures"
    target_dir.mkdir(parents=True, exist_ok=True)
    caption = base.escape(standard.figure_caption(block.number, block.caption))
    with Image.open(source) as image:
        width, height = image.size
        wide = strict.is_wide(width, height)
        if wide:
            target = target_dir / f"fig{counter}.png"
            image.transpose(Image.ROTATE_90).save(target)
    if wide:
        return (
            "\\begin{figure}[p]\n"
            "\\noindent\\hfill\\begin{minipage}[c][0.88\\textheight][c]{0.86\\textwidth}\\centering"
            f"\\includegraphics[width=\\linewidth,height=0.88\\textheight,keepaspectratio]{{figures/{target.name}}}"
            "\\end{minipage}\\hspace{4mm}%\n"
            "\\begin{minipage}[c][0.88\\textheight][c]{12mm}\\centering"
            f"\\rotatebox{{90}}{{\\parbox{{0.88\\textheight}}{{\\centering {caption}}}}}"
            "\\end{minipage}\\hfill\\null\n"
            "\\end{figure}"
        )
    target = target_dir / f"fig{counter}{source.suffix.lower()}"
    shutil.copyfile(source, target)
    return (
        "\\begin{figure}[htbp]\n"
        "\\noindent\\begin{minipage}{\\textwidth}\\centering\n"
        f"\\includegraphics[width=\\textwidth,height=0.80\\textheight,keepaspectratio]{{figures/{target.name}}}\\par\n"
        f"{caption}\n"
        "\\end{minipage}\n"
        "\\end{figure}"
    )


class StrictTexRenderer:
    def render(self, blocks: list[Block], meta: dict, base_dir: Path, output: Path) -> Path:
        build_dir = output.parent
        build_dir.mkdir(parents=True, exist_ok=True)
        parts = [_preamble()]
        if meta.get("title_page", True):
            parts.append(_title_page(meta))
        figure_count = listing_count = 0
        for block in blocks:
            if block.kind is Kind.FIGURE:
                figure_count += 1
                parts.append(_figure(block, build_dir, base_dir, figure_count))
            elif block.kind is Kind.CODE:
                listing_count += 1
                parts.append(base._code(block, build_dir, listing_count))
            elif block.kind is Kind.HEADING:
                parts.append(_heading(block))
            elif block.kind is Kind.TABLE:
                parts.append(_table(block))
            else:
                parts.append(base.TexRenderer._render_block(block))
        parts.append(r"\end{document}")
        output.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        return output
