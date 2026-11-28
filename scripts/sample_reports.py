"""Образцы отчётов по каждому виду работы: мастер без вопросов, шаблонный текст без модели, проверка и сборка DOCX.

Запуск: python scripts/sample_reports.py [папка для результатов]
Текст образцов шаблонный и нужен только для проверки структуры, оформления и правил линтера.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import yaml

from reportgen.interface import cli

CASES = {
    "lab-mbp": ["--work-type", "lab", "--subject", "МБП", "--work-number", "1", "--topic", "Анализ предметной области", "--group", "320604",
                "--variant", "9", "--list-number", "26", "--teacher", "Русак Т. В.", "--no-screenshots"],
    "pz-itivp": ["--work-type", "practical", "--subject", "ИТиВП", "--work-number", "1", "--topic", "Промежуточные обработчики и шаблоны",
                 "--group", "320604", "--variant", "113", "--list-number", "26", "--teacher", "Гончаревич А. Л.", "--no-screenshots", "--listings",
                 "--repo", "--repo-url", "https://github.com/example/repo", "--repo-branch", "pz21"],
    "course": ["--work-type", "coursework", "--subject", "Другая", "--topic", "Информационная система учета заказов", "--group", "320604",
               "--teacher", "Иванов И. И.", "--no-screenshots", "--no-controls"],
    "thesis": ["--work-type", "thesis", "--subject", "Другая", "--topic", "Система управления складом", "--group", "320604",
               "--teacher", "Петров П. П.", "--no-screenshots", "--no-controls"],
    "essay": ["--work-type", "essay", "--subject", "Другая", "--topic", "Современные подходы к моделированию процессов", "--group", "320604",
              "--teacher", "Сидоров С. С.", "--no-screenshots", "--no-controls"],
}
STUDENT = "Хаджинова Ксения Андреевна"
SOURCES = [
    "ГОСТ 7.32–2017. Отчет о научно-исследовательской работе. Структура и правила оформления. Москва : Стандартинформ, 2017. 32 с.",
    "ГОСТ 19.101–77. Виды программ и программных документов. Москва : Издательство стандартов, 1980. 6 с.",
    "ГОСТ 7.1–2003. Библиографическая запись. Библиографическое описание. Москва : ИПК Издательство стандартов, 2004. 166 с.",
]
TEXT = {
    "goal": "Цель работы заключается в закреплении навыков выполнения задания по теме «{topic}». Достигнутый результат сопоставлен с формулировкой задания.",
    "task": "Задание варианта пересказано в сокращенном виде. Определены исходные данные, подзадачи и порядок их решения. Результат каждой подзадачи проверен по условию.",
    "theory": "Теоретические сведения изложены кратко. Определены основные понятия, принятые при выполнении работы, и порядок их применения.",
    "progress": "Работа выполнена по шагам. Сначала подготовлены исходные данные, затем построен результат и проверена его полнота. Подробные листинги вынесены в приложение А.",
    "answers": "Ответы даны только на вопросы {questions}. Каждый ответ раскрывает понятие и приводит пример из выполненной работы.",
    "conclusion": "Задание выполнено полностью. Получен результат, соответствующий цели работы, и сделаны выводы о применимости принятых решений [1].",
    "introduction": "Тема «{topic}» рассмотрена в соответствии с требованиями стандартов оформления [1], [2]. Определены цель и задачи работы [3].",
    "default": "Раздел описан по переданным сведениям. Принятые решения обоснованы, результаты сопоставлены с требованиями задания.",
}


def _body(rules: str, request: dict) -> str:
    template = TEXT.get(rules, TEXT["default"])
    return template.format(topic=request["topic"], questions=", ".join(map(str, request.get("control_questions", []))))


def fill_content(project: Path) -> None:
    structure = yaml.safe_load((project / "structure.yaml").read_text(encoding="utf-8"))
    request = yaml.safe_load((project / "request.yaml").read_text(encoding="utf-8"))
    content = project / "content"
    content.mkdir(exist_ok=True)
    for section in structure["sections"]:
        hashes = "#" * section.get("level", 1)
        suffix = " {app}" if section.get("appendix") else "" if section.get("numbered", True) else " {-}"
        lines = [f"{hashes} {section['title']}{suffix}", ""]
        if section.get("kind") == "references":
            lines += [f"{entry}\n" for entry in SOURCES]
        elif section.get("appendix"):
            lines += ["Листинг 1 – Фрагмент обработчика запросов", "", "```", "app.use(logRequests);", "```", ""]
        elif section.get("words", 0) > 0:
            lines += [_body(section.get("rules", ""), request), ""]
            if section.get("rules") == "answers":
                lines += [f"Вопрос {number}. Ответ приведен в сокращенном виде.\n" for number in request["control_questions"]]
        (content / f"{section['id']}.md").write_text("\n".join(lines), encoding="utf-8")


def run(out: Path) -> dict[str, tuple[int, int]]:
    os.environ["REPORTGEN_NONINTERACTIVE"] = "1"
    results = {}
    for name, flags in CASES.items():
        project = out / name
        cli.main(["new", str(project), "--yes", "--no-save-profile", "--student", STUDENT, *flags])
        fill_content(project)
        print(f"--- lint {name}")
        problems = cli.main(["lint", str(project)])
        cli.main(["build", str(project), "--formats", "docx"])
        results[name] = (problems, int((project / "output" / "note.docx").is_file()))
    return results


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="reportgen-samples-"))
    os.environ.setdefault("REPORTGEN_HOME", str(target / ".home"))
    print(run(target))
