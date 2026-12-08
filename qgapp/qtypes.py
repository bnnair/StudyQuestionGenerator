"""Question types the paper can contain. 'lines' means answer lines for written answers,
rows for 'differentiate', and parts to label for diagrams."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QType:
    key: str
    label: str            # shown in the UI and used as the default section heading
    instructions: str
    item_format: str      # JSON shape the model must return for one item
    count: int
    marks: float
    lines: int
    on: bool              # included by default


QTYPES: list[QType] = [
    QType("mcq", "Choose the correct answer (MCQ)", "Tick the correct option.",
          '{"q": "question", "options": ["opt1", "opt2", "opt3", "opt4"], "answer": <0-based index of the correct option>}',
          5, 1, 0, True),
    QType("fill_blank", "Fill in the blanks", "Fill in the blanks with the correct words.",
          '{"q": "sentence with ______ marking each blank", "answers": ["word for blank 1", ...]}',
          5, 1, 0, True),
    QType("true_false", "Write True or False", "Write True or False in the box.",
          '{"q": "statement", "answer": true or false}', 5, 1, 0, True),
    QType("one_word", "Answer in one word", "Answer in one word.",
          '{"q": "question", "answer": "one word"}', 5, 1, 0, False),
    QType("match", "Match the following", "Match column A with column B.",
          '{"left": "item in column A", "right": "its matching item in column B"}', 5, 1, 0, False),
    QType("differentiate", "Differentiate between", "Write the differences.",
          '{"a": "first term", "b": "second term", "points": [["point about first", "contrasting point about second"], ...]}',
          2, 2, 3, True),
    QType("label_diagram", "Label the diagram", "Label the parts of the picture.",
          "(pictures are handled separately)", 1, 3, 5, True),
    QType("short_answer", "Answer in one or two sentences", "Answer the following questions.",
          '{"q": "question", "answer": "model answer"}', 3, 2, 2, True),
    QType("long_answer", "Answer in detail", "Answer the following questions in detail.",
          '{"q": "question", "answer": "model answer"}', 2, 3, 5, False),
]

BY_KEY = {t.key: t for t in QTYPES}
BY_LABEL = {t.label: t for t in QTYPES}
CUSTOM_LABEL = "Custom (write a heading)"
CUSTOM_FORMAT = '{"q": "question", "answer": "model answer"}'

# True / False words for the answer key in each language
TF_WORDS = {
    "Hindi": ("सही", "गलत"),
    "Marathi": ("बरोबर", "चूक"),
}

SUBJECT_LANGUAGE = {"hindi": "Hindi", "marathi": "Marathi"}


def default_language(subject: str) -> str:
    return SUBJECT_LANGUAGE.get(subject.strip().lower(), "English")
