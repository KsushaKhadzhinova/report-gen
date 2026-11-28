from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields

from reportgen.domain.work_types import WORK_TYPES, resolve_work_type

DEFAULT_CITY = "Минск"
DEFAULT_CONTROL_TOTAL = 30
FORBIDDEN_KEY_PARTS = ("key", "token", "secret", "password", "пароль", "ключ")
NAME_PART_RE = re.compile(r"^[А-ЯЁA-Z][а-яёa-z\-]+$")
INITIAL_RE = re.compile(r"^[А-ЯЁA-Z]\.$")


def initials(name: str) -> str:
    """Имя для титульного листа: «Фамилия Имя Отчество» -> «И. О. Фамилия»; уже сокращённая запись приводится к тому же виду.

    Полное имя нигде не сохраняется: в профиль и в документ попадают только инициалы.
    """
    parts = name.replace(" ", " ").replace(".", ". ").split()
    if not parts:
        return ""
    short = [p for p in parts if INITIAL_RE.match(p)]
    words = [p for p in parts if not INITIAL_RE.match(p)]
    if short and len(words) == 1:
        return f"{' '.join(short)} {words[0]}"
    if len(words) == 1:
        return words[0]
    surname, given = words[0], words[1:]
    return f"{' '.join(g[0].upper() + '.' for g in given)} {surname}"


def parse_numbers(text: str) -> list[int]:
    """«25, 26 27» или «25-27» -> [25, 26, 27]."""
    numbers: list[int] = []
    for part in re.split(r"[,\s;]+", text.strip()):
        if not part:
            continue
        match = re.fullmatch(r"(\d+)\s*[-–]\s*(\d+)", part)
        if match:
            low, high = int(match.group(1)), int(match.group(2))
            numbers += list(range(low, high + 1))
        elif part.isdigit():
            numbers.append(int(part))
        else:
            raise ValueError(f"Не удалось разобрать номера вопросов: «{text}»")
    return sorted(dict.fromkeys(numbers))


def neighbour_questions(list_number: int, total: int) -> list[int]:
    """Вопросы n-1, n, n+1 по номеру в списке; список замкнут в круг (для 1 это последний, 1 и 2)."""
    if list_number < 1 or total < 3:
        raise ValueError("Номер в списке должен быть не меньше 1, вопросов в списке не меньше трёх")
    n = (list_number - 1) % total + 1
    previous = total if n == 1 else n - 1
    following = 1 if n == total else n + 1
    return sorted({previous, n, following})


def parity(number: int | None) -> str:
    if not number:
        return ""
    return "even" if number % 2 == 0 else "odd"


@dataclass
class ReportRequest:
    """Ответы мастера: всё, от чего зависят структура, титульный лист и правила проверки отчёта."""

    work_type: str = ""
    subject: str = "generic"
    subject_title: str = ""
    teacher: str = ""
    student: str = ""
    group: str = ""
    variant: str = ""
    list_number: int = 0
    controls: bool | None = None
    control_questions: list[int] = field(default_factory=list)
    control_total: int = 0
    work_number: str = ""
    topic: str = ""
    repo_link: bool = False
    repo_url: str = ""
    repo_branch: str = ""
    language: str = "ru"
    screenshots: bool = True
    appendices: bool = False
    listings: bool = False
    year: str = ""
    city: str = DEFAULT_CITY
    faculty: str = ""
    department: str = ""
    formats: list[str] = field(default_factory=lambda: ["docx"])
    ordinal_style: str = "words"
    student_female: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "ReportRequest":
        known = {f.name for f in fields(ReportRequest)}
        clean = {k: v for k, v in data.items() if k in known and not any(part in k.lower() for part in FORBIDDEN_KEY_PARTS)}
        return ReportRequest(**clean)

    @property
    def work(self):
        return resolve_work_type(self.work_type)

    @property
    def parity(self) -> str:
        return parity(self.list_number)

    def normalized(self) -> "ReportRequest":
        """Приводит значения к единому виду: вид работы по идентификатору, ФИО в инициалы, номера вопросов по правилу."""
        data = self.to_dict()
        data["work_type"] = resolve_work_type(self.work_type).id
        data["student"] = initials(self.student)
        data["teacher"] = initials(self.teacher)
        if data["language"] not in ("ru", "en"):
            raise ValueError("Язык вывода: ru или en")
        if data["ordinal_style"] not in ("words", "digits"):
            raise ValueError("Порядковые числительные: words (словами) или digits (цифрой с окончанием)")
        if data["controls"] is None:
            data["controls"] = resolve_work_type(data["work_type"]).default_controls
        if data["controls"]:
            total = data["control_total"] or DEFAULT_CONTROL_TOTAL
            data["control_total"] = total
            if not data["control_questions"] and data["list_number"]:
                data["control_questions"] = neighbour_questions(data["list_number"], total)
        else:
            data["control_questions"] = []
        data["formats"] = [f for f in data["formats"] if f in ("docx", "tex", "pdf")] or ["docx"]
        if "docx" not in data["formats"]:
            data["formats"].insert(0, "docx")
        return ReportRequest(**data)

    def missing(self) -> list[str]:
        """Обязательные ответы, без которых нельзя собрать отчёт без заглушек."""
        names = {"work_type": "вид работы", "student": "студент", "group": "группа", "topic": "тема"}
        absent = [label for key, label in names.items() if not getattr(self, key)]
        if self.controls and not self.control_questions:
            absent.append("номера контрольных вопросов (или номер в списке)")
        return absent


def work_type_ids() -> list[str]:
    return list(WORK_TYPES)
