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
    QType("fill_blank", "Fill in the blanks", "Fill in the blanks.",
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

_GENERAL = {t.key: t for t in QTYPES}
_WORKED = ('{"q": "the question", "working": "the full working, step by step, as the child would write it", '
           '"answer": "the final answer, with units if any"}')

# Maths papers follow the school's smart sheets and recaps: mental maths, MCQ, fill in the blanks, match,
# "write as directed" (number names, expanded form, Roman numerals, factors…), sums to solve with working,
# rounding off / estimation, and word problems.
MATH_QTYPES: list[QType] = [
    QType("mental_math", "Mental maths", "Write only the answer.",
          '{"q": "a short question to work out in the head", "answer": "the number or short answer"}',
          10, 0.5, 0, True),
    QType("mcq", "Choose the correct option (MCQ)", "Tick the correct option.",
          _GENERAL["mcq"].item_format, 5, 1, 0, True),
    QType("fill_blank", "Fill in the blanks", "Fill in the blanks.",
          '{"q": "number sentence or statement with ______ marking each blank", "answers": ["answer for blank 1", ...]}',
          5, 1, 0, True),
    QType("match", "Match the following", "Match column A with column B.",
          '{"left": "item in column A, e.g. a sum", "right": "its answer in column B"}', 5, 1, 0, False),
    QType("write_directed", "Write as directed", "Do as directed.",
          '{"q": "a short task, e.g. Write the number name of 4,329 / Write 48 in Roman numerals / '
          'Write the first five multiples of 7", "answer": "the answer"}',
          5, 1, 1, True),
    QType("solve", "Solve (show your working)", "Solve the following. Show your working.",
          _WORKED, 4, 2, 5, True),
    QType("estimate", "Round off and estimate", "Round off the numbers as asked and estimate. "
          "Also find the actual answer if asked.", _WORKED, 2, 3, 5, False),
    QType("word_problem", "Word problems", "Solve the following word problems. Show your working.",
          _WORKED, 2, 4, 6, True),
]

MATH_SUBJECTS = {"math", "maths", "mathematics"}


def is_math(subject: str) -> bool:
    return subject.strip().lower() in MATH_SUBJECTS


def types_for(subject: str) -> list[QType]:
    """The question types used for a subject's papers."""
    return MATH_QTYPES if is_math(subject) else QTYPES


# Keys and labels shared by both lists (mcq, fill_blank, match) take the general definition here;
# use types_for(subject) where the subject is known.
BY_KEY = {t.key: t for t in MATH_QTYPES} | _GENERAL
BY_LABEL = {t.label: t for t in MATH_QTYPES + QTYPES}


def qtype(subject: str, key: str) -> QType | None:
    return next((t for t in types_for(subject) if t.key == key), BY_KEY.get(key))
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
